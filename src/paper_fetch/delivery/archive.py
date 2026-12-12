"""Selection and file ownership for retained paper deliveries."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from threading import Lock

from ..arxiv_id import arxiv_base_id, arxiv_id_from_doi, canonical_arxiv_doi
from ..manifest import (
    ManifestBuilderDependencies,
    ManifestRecord,
    parse_manifest_record,
)
from ..publisher_identity import doi_matches_expected, normalize_doi
from ..workflow.acceptance import (
    FetchAcceptanceReport,
    IdentityAcceptanceStatus,
    OverallAcceptanceStatus,
)
from ._scoped_fs import _scoped_file, read_scoped_file
from .batch_resume import verify_artifact, verify_record_outputs
from .lookup import (
    accepted_reading,
    original_acquisition_time,
    reading_candidates,
)
from .receipts import reading_body_artifact, target_satisfied


class ArchiveIndex:
    """One output root. Refresh filesystem facts before each candidate selection."""

    def __init__(self, root: Path):
        self.root = root
        self._lock = Lock()
        self._states: dict[Path, tuple[int, ...]] = {}
        self._records: dict[Path, ManifestRecord] = {}
        self._dois: dict[str, set[Path]] = {}
        self._names: dict[str, set[Path]] = {}

    def _keys(
        self, record: ManifestRecord
    ) -> Iterator[tuple[dict[str, set[Path]], str]]:
        doi = normalize_doi(record.acceptance.identity.doi)
        if doi:
            yield self._dois, doi
            base = canonical_arxiv_doi(arxiv_base_id(arxiv_id_from_doi(doi)))
            if base and base != doi and doi_matches_expected(base, doi):
                yield self._dois, base
        for artifact in record.output_artifacts:
            if (
                artifact.kind.startswith("primary_")
                or artifact.kind == "saved_markdown"
            ):
                yield self._names, Path(artifact.path).name

    def _remove(self, path: Path) -> None:
        self._states.pop(path, None)
        if record := self._records.pop(path, None):
            for index, key in self._keys(record):
                index[key].discard(path)

    def _update(self, path: Path) -> None:
        try:
            st = path.stat(follow_symlinks=False)
        except OSError:
            self._remove(path)
            return
        state = st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns
        if self._states.get(path) == state:
            return
        self._remove(path)
        manifest = read_scoped_file(self.root, str(path))
        if not manifest:
            return
        self._states[path] = state
        try:
            data = json.loads(manifest[1])
            if not isinstance(data, dict):
                return
            record = parse_manifest_record(data)
        except ValueError:
            return
        self._records[path] = record
        for index, key in self._keys(record):
            index.setdefault(key, set()).add(path)

    def committed(self, path: Path) -> None:
        with self._lock:
            if scoped := _scoped_file(self.root, str(path)):
                self._update(scoped)

    def candidates(
        self, *, doi: str | None = None, name: str = ""
    ) -> list[tuple[ManifestRecord, Path]]:
        with self._lock:
            paths = [
                path
                for file in (self.root / ".paper-fetch-results").glob(
                    "*/*/manifest.json"
                )
                if (path := _scoped_file(self.root, str(file)))
            ]
            for stale in self._states.keys() - set(paths):
                self._remove(stale)
            for path in paths:
                self._update(path)
            matches = self._dois.get(doi) if doi else self._names.get(name)
            return [(self._records[p], p) for p in paths if matches and p in matches]


def _readings(
    root: Path, doi: str, index: ArchiveIndex | None
) -> Iterator[tuple[ManifestRecord, Path]]:
    if index is None:
        for record, _, path in reading_candidates({doi}, root):
            yield record, path
        return
    for record, path in index.candidates(doi=doi):
        identity = record.acceptance.identity
        actual = normalize_doi(identity.doi)
        if (
            accepted_reading(record)
            and doi_matches_expected(doi, actual)
            and (
                not identity.expected_doi
                or doi_matches_expected(normalize_doi(identity.expected_doi), actual)
            )
        ):
            yield record, path


def paper_grade(acceptance: FetchAcceptanceReport) -> int:
    if not acceptance.content.has_fulltext:
        return 0
    if acceptance.overall == OverallAcceptanceStatus.COMPLETE:
        return 2
    return 1


def find_archive_paper(
    root: Path,
    doi: str,
    parameters: dict,
    *,
    above_grade: int,
    deps: ManifestBuilderDependencies,
    index: ArchiveIndex | None = None,
) -> tuple[ManifestRecord, Path] | None:
    candidates = []
    for record, path in _readings(root, normalize_doi(doi), index):
        grade = paper_grade(record.acceptance)
        previous = record.request.parameters
        if (
            grade <= above_grade
            or not target_satisfied(record)
            or any(
                previous.get(key) != parameters[key]
                for key in ("format", "render", "artifact_mode")
            )
            or record.acceptance.asset.profile
            != parameters["strategy"]["asset_profile"]
        ):
            continue
        if reading_body_artifact(record) is not None:
            candidates.append((grade, original_acquisition_time(record), record, path))
    for _, _, record, path in sorted(
        candidates, key=lambda candidate: candidate[:2], reverse=True
    ):
        if verified := verify_record_outputs(root, record, parameters, deps):
            return verified, path
    return None


def owns_primary_file(
    root: Path,
    path: Path,
    doi: str,
    deps: ManifestBuilderDependencies,
    index: ArchiveIndex | None = None,
) -> bool:
    """Called with the destination's artifact file lock held."""
    for record, manifest in (index or ArchiveIndex(root)).candidates(name=path.name):
        # Under the destination lock, re-read the authority for replacement.
        current = read_scoped_file(root, str(manifest))
        if not current:
            continue
        try:
            data = json.loads(current[1])
            if not isinstance(data, dict):
                continue
            record = parse_manifest_record(data)
        except ValueError:
            continue
        identity = record.acceptance.identity
        if (
            record.reused_from_manifest is not None
            or record.archive_fallback is not None
            or record.acceptance.target != "paper"
            or identity.status != IdentityAcceptanceStatus.RESOLVED
            or normalize_doi(identity.doi) != doi
        ):
            continue
        for artifact in record.output_artifacts:
            if (
                (
                    artifact.kind.startswith("primary_")
                    or artifact.kind == "saved_markdown"
                )
                and Path(artifact.path).name == path.name
                and verify_artifact(root, artifact, deps) == path
            ):
                return True
    return False

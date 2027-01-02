"""Selection and file ownership for retained paper deliveries."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from .._scoped_fs import _scoped_file_stat, read_scoped_file
from ..manifest import (
    ManifestBuilderDependencies,
    ManifestRecord,
)
from ..publisher_identity import normalize_doi
from ..workflow.acceptance import (
    FetchAcceptanceReport,
    IdentityAcceptanceStatus,
    OverallAcceptanceStatus,
)
from .archive_index import manifest_paths, reading_dois
from .archive_reader import bound_record
from .batch_resume import (
    evaluate_reuse_eligibility,
    verify_artifact,
    verify_record_outputs,
)
from .lookup import (
    accepted_reading,
    reading_candidates,
)
from .receipts import reading_body_artifact


def _decode_manifest(root: Path, path: Path, payload: bytes) -> ManifestRecord | None:
    try:
        data = json.loads(payload)
        return bound_record(root, path, data) if isinstance(data, dict) else None
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


@dataclass(frozen=True)
class _ArchiveEntry:
    state: tuple[int, ...]
    record: ManifestRecord | None
    dois: frozenset[str]
    names: frozenset[str]


class ArchiveIndex:
    """One output root. Refresh filesystem facts before each candidate selection."""

    def __init__(self, root: Path):
        self.root = root
        self._lock = Lock()
        self._entries: dict[Path, _ArchiveEntry] = {}

    def _update(self, path: Path, st: os.stat_result) -> _ArchiveEntry | None:
        from ..models.schema import EXTRACTION_REVISION

        state = (
            EXTRACTION_REVISION,
            st.st_dev,
            st.st_ino,
            st.st_size,
            st.st_mtime_ns,
            st.st_ctime_ns,
        )
        entry = self._entries.get(path)
        if entry and entry.state == state:
            return entry
        manifest = read_scoped_file(self.root, str(path))
        if not manifest:
            self._entries.pop(path, None)
            return None
        record = _decode_manifest(self.root, path, manifest[1])
        entry = _ArchiveEntry(
            state,
            record,
            frozenset(reading_dois(normalize_doi(record.acceptance.identity.doi)))
            if record
            else frozenset(),
            frozenset(
                Path(a.path).name
                for a in record.output_artifacts
                if a.kind.startswith("primary_") or a.kind == "saved_markdown"
            )
            if record
            else frozenset(),
        )
        self._entries[path] = entry
        return entry

    def candidates(
        self, *, doi: str | None = None, name: str = ""
    ) -> list[tuple[ManifestRecord, Path]]:
        with self._lock:
            seen: set[Path] = set()
            candidates = []
            for file in manifest_paths(
                self.root, dois={doi} if doi else None, name=name
            ):
                scoped = _scoped_file_stat(self.root, str(file))
                if scoped is None:
                    continue
                path, info = scoped
                seen.add(path)
                entry = self._update(path, info)
                if (
                    entry
                    and entry.record
                    and (doi in entry.dois if doi else name in entry.names)
                ):
                    candidates.append((entry.record, path))
            for stale in self._entries.keys() - seen:
                if not stale.exists():
                    del self._entries[stale]
            return candidates


def _readings(
    root: Path, doi: str, index: ArchiveIndex | None
) -> Iterator[tuple[ManifestRecord, Path]]:
    if index is None:
        for record, _, path in reading_candidates({doi}, root):
            yield record, path
        return
    for record, path in index.candidates(doi=doi):
        if accepted_reading(record):
            yield record, path


def paper_grade(acceptance: FetchAcceptanceReport) -> int:
    if not acceptance.content.has_fulltext or acceptance.fidelity.status == "degraded":
        return 0
    if acceptance.overall == OverallAcceptanceStatus.COMPLETE:
        return 2
    return 1


def reuse_order(record: ManifestRecord) -> tuple[int, float, int, str]:
    return (
        -paper_grade(record.acceptance),
        -record.acquired_at.timestamp(),
        -(record.extraction_revision or 0),
        str(record.record_id),
    )


def find_archive_paper(
    root: Path,
    doi: str,
    parameters: dict,
    *,
    above_grade: int,
    output_format: str = "markdown",
    deps: ManifestBuilderDependencies,
    index: ArchiveIndex | None = None,
) -> tuple[ManifestRecord, Path] | None:
    candidates = []
    for record, path in _readings(root, normalize_doi(doi), index):
        candidate = evaluate_reuse_eligibility(
            record, parameters, output_format=output_format
        )
        if candidate is None:
            continue
        record = candidate
        grade = paper_grade(record.acceptance)
        if grade <= above_grade:
            continue
        if reading_body_artifact(record) is not None:
            candidates.append((record, path))
    for record, path in sorted(
        candidates, key=lambda candidate: reuse_order(candidate[0])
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
    for _, manifest in (index or ArchiveIndex(root)).candidates(name=path.name):
        # Under the destination lock, re-read the authority for replacement.
        current = read_scoped_file(root, str(manifest))
        if not current:
            continue
        record = _decode_manifest(root, manifest, current[1])
        if record is None:
            continue
        identity = record.acceptance.identity
        if (
            record.resumed_from is not None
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

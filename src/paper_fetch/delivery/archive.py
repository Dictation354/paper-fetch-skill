"""Selection and file ownership for retained paper deliveries."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from ..manifest import (
    ManifestBuilderDependencies,
    ManifestRecord,
    parse_manifest_record,
)
from ..publisher_identity import normalize_doi
from ..workflow.acceptance import (
    FetchAcceptanceReport,
    IdentityAcceptanceStatus,
    OverallAcceptanceStatus,
)
from ._scoped_fs import _scoped_file_stat, read_scoped_file
from .batch_resume import verify_artifact, verify_record_outputs
from .lookup import (
    accepted_reading,
    original_acquisition_time,
    reading_candidates,
    reading_dois,
)
from .receipts import reading_body_artifact, target_satisfied


def _decode_manifest(payload: bytes) -> ManifestRecord | None:
    try:
        data = json.loads(payload)
        return parse_manifest_record(data) if isinstance(data, dict) else None
    except ValueError:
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
        state = st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns
        entry = self._entries.get(path)
        if entry and entry.state == state:
            return entry
        manifest = read_scoped_file(self.root, str(path))
        if not manifest:
            self._entries.pop(path, None)
            return None
        record = _decode_manifest(manifest[1])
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
            for file in (self.root / ".paper-fetch-results").glob("*/*/manifest.json"):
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
    for _, manifest in (index or ArchiveIndex(root)).candidates(name=path.name):
        # Under the destination lock, re-read the authority for replacement.
        current = read_scoped_file(root, str(manifest))
        if not current:
            continue
        record = _decode_manifest(current[1])
        if record is None:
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

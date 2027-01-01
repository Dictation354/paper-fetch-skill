"""Discardable DOI and filename filters. Only a manifest can authorize a read."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Iterator
from contextlib import suppress
from pathlib import Path
from typing import Any

from .._scoped_fs import read_scoped_file
from ..artifacts import ArtifactStore
from ..arxiv_id import arxiv_base_id, arxiv_id_from_doi, canonical_arxiv_doi
from ..manifest import ManifestRecord
from ..publisher_identity import doi_matches_expected, normalize_doi
from .archive_reader import RESULTS, bound_record

RUN_INDEX = "run-index.json"
ARCHIVE_INDEX = "archive-index.json"


def reading_dois(doi: str) -> set[str]:
    base = canonical_arxiv_doi(arxiv_base_id(arxiv_id_from_doi(doi)))
    return {
        query for query in (doi, base) if query and doi_matches_expected(query, doi)
    }


def _entry(path: Path, record: ManifestRecord) -> list[Any]:
    stat = path.stat()
    identity = record.acceptance.identity
    dois = reading_dois(normalize_doi(identity.doi)) | reading_dois(
        normalize_doi(identity.expected_doi)
    )
    names = {
        Path(a.path).name
        for a in record.output_artifacts
        if a.scope == "archive"
        and (a.kind.startswith("primary_") or a.kind == "saved_markdown")
    }
    return [stat.st_size, stat.st_mtime_ns, sorted(dois), sorted(names)]


def _digest(runs: dict) -> str:
    return hashlib.sha256(
        json.dumps(
            runs, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


def _write(path: Path, runs: dict) -> Path:
    return ArtifactStore.from_download_dir(path.parent).write_text_file(
        path,
        json.dumps(
            {"schema_version": 1, "runs": runs, "sha256": _digest(runs)},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + "\n",
    )


def publish_run_index(run: Path, records: Iterable[ManifestRecord]) -> None:
    """A single writer publishes this run only, after all of its manifests."""
    with suppress(OSError):
        entries = {
            str(record.index): _entry(run / str(record.index) / "manifest.json", record)
            for record in records
        }
        _write(run / RUN_INDEX, {run.name: entries})


def _load(root: Path, path: Path) -> dict:
    opened = read_scoped_file(root, str(path))
    if opened:
        try:
            data = json.loads(opened[1])
            runs = data["runs"]
            if (
                data["schema_version"] == 1
                and isinstance(runs, dict)
                and _digest(runs) == data["sha256"]
            ):
                return runs
        except (ValueError, TypeError, KeyError):
            pass
    return {}


def _runs(root: Path) -> Iterator[Path]:
    results = root / RESULTS
    if not results.is_symlink():
        for path in results.glob("*"):
            if not path.is_symlink() and path.is_dir():
                yield path


def rebuild_archive_index(root: Path) -> Path:
    """Explicit rebuild from authoritative files. Concurrent new runs remain discoverable."""
    root = root.expanduser().absolute()
    if (root / RESULTS).is_symlink():
        raise ValueError("Cannot publish through an archive symlink")
    runs = {}
    for run in _runs(root):
        entries = {}
        for path in run.glob("*/manifest.json"):
            if not (opened := read_scoped_file(root, str(path))):
                continue
            try:
                record = bound_record(root, path, json.loads(opened[1]))
                entries[str(record.index)] = _entry(path, record)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                continue
        if entries:
            runs[run.name] = entries
    return _write(root / RESULTS / ARCHIVE_INDEX, runs)


def manifest_paths(
    root: Path, *, dois: set[str] | None = None, name: str = ""
) -> Iterator[Path]:
    """Never repair on read. Stale and unindexed entries go through full validation."""
    root = root.absolute()
    covered = _load(root, root / RESULTS / ARCHIVE_INDEX)
    for run in _runs(root):
        entries = covered.get(run.name)
        if not isinstance(entries, dict):
            entries = _load(root, run / RUN_INDEX).get(run.name)
        if not isinstance(entries, dict):
            yield from run.glob("*/manifest.json")
            continue
        for folder in run.iterdir():
            if not folder.name.isdecimal() or folder.is_symlink():
                continue
            path = folder / "manifest.json"
            entry = entries.get(folder.name)
            if isinstance(entry, list) and len(entry) == 4:
                size, mtime, keys, names = entry
                if (
                    isinstance(keys, list)
                    and isinstance(names, list)
                    and (
                        (dois is not None and not any(k in keys for k in dois))
                        or (name and name not in names)
                    )
                ):
                    try:
                        stat = path.lstat()
                    except OSError:
                        continue
                    if stat.st_size == size and stat.st_mtime_ns == mtime:
                        continue
            yield path

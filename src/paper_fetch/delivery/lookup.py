"""Read completed paper receipts from a project's retained reading artifacts."""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from ..manifest import ManifestRecord
from ..models.tokens import TRUNCATION_WARNING
from ..provider_catalog import accepts_attached_supplementary
from ..publisher_identity import doi_matches_expected, normalize_doi
from ..workflow.acceptance import IdentityAcceptanceStatus, OverallAcceptanceStatus
from ..workflow.batch_routing import expected_doi_from_query
from ._scoped_fs import _scoped_file, read_scoped_file
from .archive_index import manifest_paths, reading_dois
from .archive_reader import (
    asset_file_evidence,
    bound_record,
    load_manifest,
    owner_directory,
    read_artifact,
    verified_json,
)
from .receipts import (
    CLI_RECEIPT_SCHEMA_VERSION,
    reading_body_artifact,
    receipt_from_record,
    section_index_artifact,
)


def _manifest_files(
    root: Path, dois: set[str] | None = None
) -> Iterator[tuple[Path, dict[str, Any]]]:
    for path in manifest_paths(root, dois=dois):
        manifest = read_scoped_file(root, str(path))
        if manifest is None:
            continue
        try:
            data = json.loads(manifest[1])
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
        if isinstance(data, dict):
            yield manifest[0], data


def _accepted_record(
    root: Path, path: Path, data: dict[str, Any]
) -> ManifestRecord | None:
    try:
        record = bound_record(root, path, data)
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
    return accepted_reading(record)


def accepted_reading(
    record: ManifestRecord, *, pinned: bool = False
) -> ManifestRecord | None:
    identity = record.acceptance.identity
    if (
        (
            pinned
            or (
                record.reused_from_manifest is None
                and record.archive_fallback is None
                and record.resumed_from is None
            )
        )
        and record.acceptance.target == "paper"
        and identity.status == IdentityAcceptanceStatus.RESOLVED
        and (
            not identity.expected_doi
            or doi_matches_expected(
                normalize_doi(identity.expected_doi), normalize_doi(identity.doi)
            )
        )
        and record.acceptance.overall
        in {OverallAcceptanceStatus.COMPLETE, OverallAcceptanceStatus.DEGRADED}
        and record.acceptance.content.has_fulltext
        and record.error is None
        and TRUNCATION_WARNING not in record.warnings
    ):
        return record
    return None


def reading_candidates(
    dois: set[str], root: Path, *, seen: set[str] | None = None
) -> Iterator[tuple[ManifestRecord, set[str], Path]]:
    for path, data in _manifest_files(root, dois):
        acceptance = data.get("acceptance")
        identity = acceptance.get("identity") if isinstance(acceptance, dict) else None
        raw_doi = identity.get("doi") if isinstance(identity, dict) else None
        if seen is not None and isinstance(identity, dict):
            expected = identity.get("expected_doi")
            if isinstance(expected, str):
                seen.update(reading_dois(normalize_doi(expected)) & dois)
        if not isinstance(raw_doi, str):
            continue
        matches = reading_dois(normalize_doi(raw_doi)) & dois
        if seen is not None:
            seen.update(matches)
        if matches and (record := _accepted_record(root, path, data)) is not None:
            yield record, matches, path


def original_acquisition_time(record: ManifestRecord) -> datetime:
    return record.acquired_at


def _find_verified_reading_records(
    dois: Sequence[str], output_dirs: Sequence[Path], *, seen: set[str] | None = None
) -> dict[str, tuple[ManifestRecord, Path]]:
    unresolved = set(dois)
    if not unresolved:
        return {}
    roots = dict.fromkeys(
        directory.expanduser().absolute() for directory in output_dirs
    )
    candidates = [
        (record, matches, path, root)
        for root in roots
        for record, matches, path in reading_candidates(unresolved, root, seen=seen)
    ]
    priority = {root: i for i, root in enumerate(roots)}
    origins = {
        r.record_id: r.reextracted_from.record_id
        for r, *_ in candidates
        if r.reextracted_from
    }
    groups: dict[Any, list] = {}
    for candidate in candidates:
        owner = candidate[0].record_id
        visited = set()
        while owner in origins and owner not in visited:
            visited.add(owner)
            owner = origins[owner]
        groups.setdefault(owner, []).append(candidate)

    def reading_key(candidate, complete_source):
        record, _, _, root = candidate
        demoted = complete_source and record.acceptance.overall != "complete"
        return (
            demoted,
            -(record.extraction_revision or 0),
            priority[root],
            str(record.record_id),
        )

    # Only revisions of the same source compete on revision number.
    ordered = []
    for owner, versions in groups.items():
        # A second replay of an already downgraded result still competes with
        # the original acquisition, even if the intermediate was degraded.
        complete_source = any(
            (r.record_id == owner and r.acceptance.overall == "complete")
            or (r.reextracted_from and r.reextracted_from.overall == "complete")
            for r, *_ in versions
        )
        versions.sort(key=lambda row: reading_key(row, complete_source))
        for position, (record, matches, path, root) in enumerate(versions):
            ordered.append(
                (
                    (
                        -record.acquired_at.timestamp(),
                        position,
                        priority[root],
                        str(record.record_id),
                    ),
                    record,
                    matches,
                    path,
                    root,
                )
            )
    results = {}
    for _, record, matches, path, root in sorted(ordered, key=lambda row: row[0]):
        matches = matches & unresolved
        if not matches:
            continue
        body = reading_body_artifact(record)
        sections = section_index_artifact(record)
        if all(
            artifact is not None
            and read_artifact(root, artifact, verify_only=True) is not None
            for artifact in (body, sections)
        ):
            for query in matches:
                results[query] = (record, path)
            unresolved.difference_update(matches)

    return results


def _verified_receipt(record: ManifestRecord, path: Path) -> dict[str, Any]:
    receipt = receipt_from_record(record, path, include_external=False)
    if not receipt["target_satisfied"]:
        lookup: dict[str, Any] = {"fulltext_verified": True}
        acceptance = record.acceptance
        if (
            acceptance.asset.profile == "all"
            and accepts_attached_supplementary(acceptance.provenance.source)
            and acceptance.asset.supplementary is None
        ):
            lookup["target_reason"] = "supplementary_evidence_missing"
        receipt["lookup"] = lookup
    return receipt


def lookup_receipts(
    dois: Sequence[str], output_dirs: Sequence[Path], *, seen: set[str] | None = None
) -> dict[str, dict[str, Any]]:
    return {
        doi: _verified_receipt(record, path)
        for doi, (record, path) in _find_verified_reading_records(
            dois, output_dirs, seen=seen
        ).items()
    }


def _asset_checks(root: Path, record: ManifestRecord) -> list[dict[str, Any]]:
    index = next((a for a in record.output_artifacts if a.kind == "object_index"), None)
    if not index:
        return [{"status": "unverified"}]
    data = verified_json(root, record, index)
    bindings = {m["media_id"]: m for m in data["media_files"]}
    expected = {
        rep["media_id"]
        for obj in data["objects"]
        for rep in obj["representations"]
        if rep["acquisition_status"] == "available"
    }
    evidence = asset_file_evidence(record, data)
    checks: list[dict[str, Any]] = []
    for path_text, (size, digest) in evidence.items():
        path = _scoped_file(root, path_text)
        status = "unverified"
        if path is None:
            status = "missing"
        elif digest:
            status = (
                "verified"
                if read_scoped_file(
                    root,
                    path_text,
                    expected_size=size,
                    expected_sha256=digest,
                    verify_only=True,
                )
                else "corrupt"
            )
        checks.append({"path": str(root / path_text), "status": status})
    for mid in expected:
        media = bindings.get(mid)
        if (
            not media
            or media["verification_status"] != "verified"
            or evidence.get(media["path"]) != (media["byte_count"], media["sha256"])
        ):
            checks.append({"media_id": mid, "status": "unverified"})
    return checks


def verified_snapshot(
    doi: str | None, path: Path
) -> tuple[ManifestRecord, Path] | None:
    """Bind retained body and sections to this exact manifest and canonical location."""
    try:
        root, record = load_manifest(path)
        expected = expected_doi_from_query(record.request.query)
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
    observed = normalize_doi(record.acceptance.identity.doi)
    if (
        accepted_reading(record, pinned=True) is None
        or not observed
        or (doi is not None and not doi_matches_expected(doi, observed))
        or (expected and not doi_matches_expected(expected, observed))
    ):
        return None
    body = reading_body_artifact(record)
    sections = section_index_artifact(record)
    if body is None or sections is None:
        return None
    if any(read_artifact(root, a, verify_only=True) is None for a in (body, sections)):
        return None
    return record, root / owner_directory(record) / "manifest.json"


def verify_manifest(
    doi: str, path: Path, *, verify_assets: bool, evidence_dirs: Sequence[Path] = ()
) -> dict[str, Any]:
    """Check only the requested snapshot, including original files reused by this run."""
    path = path.expanduser().absolute()
    failure: dict[str, Any] = {
        "schema_version": CLI_RECEIPT_SCHEMA_VERSION,
        "contract": "paper-fetch/receipt",
        "status": "not_found",
        "doi": doi,
        "manifest_path": str(path),
        "lookup": {"fulltext_verified": False, "miss_reason": "verification_failed"},
    }
    try:
        root, record = load_manifest(path)
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        if "Unsupported manifest" in str(exc):
            failure["lookup"]["miss_reason"] = "unsupported_manifest_version"
        return failure
    if record.acceptance.target == "supplementary":
        if (
            not doi_matches_expected(doi, record.acceptance.identity.doi or "")
            or record.error
        ):
            return failure
        receipt = receipt_from_record(record, path)
        receipt["lookup"] = {"fulltext_verified": False, "supplementary_verified": True}
        if verify_assets:
            checks = _asset_checks(root, record)
            receipt["lookup"].update(
                assets=checks,
                supplementary_verified=all(c["status"] == "verified" for c in checks),
            )
        return receipt
    result = verified_snapshot(doi, path)
    if result is None:
        return failure
    record, path = result
    root = path.parents[3]
    receipt = _verified_receipt(record, path)
    lookup = receipt.setdefault("lookup", {})
    lookup["fulltext_verified"] = True
    if verify_assets:
        from .asset_audit import audit_assets

        lookup["assets"] = _asset_checks(root, record)
        lookup["asset_audit"] = audit_assets(
            record, path, evidence_dirs, checks=lookup["assets"]
        ).report
    return receipt


__all__ = ["lookup_receipts", "verify_manifest"]

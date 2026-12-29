"""Read completed paper receipts from a project's retained reading artifacts."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from ..arxiv_id import arxiv_base_id, arxiv_id_from_doi, canonical_arxiv_doi
from ..manifest import ArtifactVerificationStatus, ManifestRecord, parse_manifest_record
from ..models.tokens import TRUNCATION_WARNING
from ..provider_catalog import accepts_attached_supplementary
from ..publisher_identity import doi_matches_expected, normalize_doi
from ..workflow.acceptance import IdentityAcceptanceStatus, OverallAcceptanceStatus
from ..workflow.batch_routing import expected_doi_from_query
from ._scoped_fs import _scoped_file, read_scoped_file
from .batch_resume import legacy_asset_evidence
from .receipts import (
    CLI_RECEIPT_SCHEMA_VERSION,
    reading_body_artifact,
    receipt_from_record,
    run_receipt_directory,
    section_index_artifact,
)


def _manifest_files(root: Path) -> Iterator[tuple[Path, dict[str, Any]]]:
    for path in (root / ".paper-fetch-results").glob("*/*/manifest.json"):
        manifest = read_scoped_file(root, str(path))
        if manifest is None:
            continue
        try:
            data = json.loads(manifest[1])
        except ValueError:
            continue
        if isinstance(data, dict):
            yield manifest[0], data


def _accepted_record(data: dict[str, Any]) -> ManifestRecord | None:
    try:
        record = parse_manifest_record(data)
    except ValueError:
        return None
    return accepted_reading(record)


def reading_dois(doi: str) -> set[str]:
    base = canonical_arxiv_doi(arxiv_base_id(arxiv_id_from_doi(doi)))
    return {
        query for query in (doi, base) if query and doi_matches_expected(query, doi)
    }


def accepted_reading(
    record: ManifestRecord, *, pinned: bool = False
) -> ManifestRecord | None:
    identity = record.acceptance.identity
    if (
        (
            pinned
            or (record.reused_from_manifest is None and record.archive_fallback is None)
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
    for path, data in _manifest_files(root):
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
        if matches and (record := _accepted_record(data)) is not None:
            yield record, matches, path


def original_acquisition_time(record: ManifestRecord) -> datetime:
    if record.archive_fallback is not None:
        return record.archive_fallback.acquired_at
    if record.resumed_from is not None and (body := reading_body_artifact(record)):
        return body.completed_at
    return record.completed_at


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
        (original_acquisition_time(record), record, matches, path, root)
        for root in roots
        for record, matches, path in reading_candidates(unresolved, root, seen=seen)
    ]
    results = {}
    for _, record, matches, path, root in sorted(
        candidates, key=lambda item: item[0], reverse=True
    ):
        matches = matches & unresolved
        if not matches:
            continue
        body = reading_body_artifact(record)
        sections = section_index_artifact(record)
        if all(
            artifact is not None
            and artifact.verification_status == ArtifactVerificationStatus.VERIFIED
            and read_scoped_file(
                root,
                artifact.path,
                expected_size=artifact.size,
                expected_sha256=artifact.sha256,
            )
            is not None
            for artifact in (body, sections)
        ):
            for query in matches:
                results[query] = (record, path)
            unresolved.difference_update(matches)

    return results


def _verified_receipt(record: ManifestRecord, path: Path) -> dict[str, Any]:
    receipt = receipt_from_record(record, path)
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
    evidence = {
        a.path: (
            a.size,
            a.sha256
            if a.verification_status == ArtifactVerificationStatus.VERIFIED
            else None,
        )
        for a in record.output_artifacts
        if a.kind == "local_asset"
    }
    asset = record.acceptance.asset
    expected = asset.local + (asset.supplementary.local if asset.supplementary else 0)
    if not evidence or len(evidence) < expected:
        try:
            paths, audits = legacy_asset_evidence(root, record)
        except (ValueError, TypeError, AttributeError, KeyError):
            paths, audits = set(), {}
            if not evidence:
                return [{"status": "unverified"}]
        for path_text in sorted(paths):
            if path_text in evidence:
                continue
            audit = audits.get(path_text, {})
            evidence[path_text] = (
                audit.get(
                    "byte_count", audit.get("downloaded_bytes", audit.get("size"))
                ),
                audit.get("sha256"),
            )
    checks: list[dict[str, Any]] = []
    for path_text, (size, digest) in evidence.items():
        path = _scoped_file(root, path_text)
        status = "unverified"
        if path is None:
            status = "missing"
        elif digest:
            try:
                with path.open("rb") as stream:
                    valid = (
                        size is None or path.stat().st_size == size
                    ) and hashlib.file_digest(stream, "sha256").hexdigest() == digest
                status = "verified" if valid else "corrupt"
            except OSError:
                status = "missing"
        checks.append({"path": path_text, "status": status})
    if expected > len(checks):
        checks.append({"status": "unverified", "count": expected - len(checks)})
    return checks


def verified_snapshot(doi: str | None, path: Path) -> ManifestRecord | None:
    """Bind retained body and sections to this exact manifest."""
    archive = path.parent.parent.parent
    if (
        archive.name != ".paper-fetch-results"
        or path.name != "manifest.json"
        or ".." in path.parts
    ):
        return None
    root = archive.parent
    opened = read_scoped_file(root, str(path))
    if opened is None:
        return None
    try:
        record = parse_manifest_record(json.loads(opened[1]))
        expected = expected_doi_from_query(record.request.query)
    except ValueError:
        return None
    observed = normalize_doi(record.acceptance.identity.doi)
    if (
        path.parent != run_receipt_directory(root, record.run_id) / str(record.index)
        or accepted_reading(record, pinned=True) is None
        or not observed
        or (doi is not None and not doi_matches_expected(doi, observed))
        or (expected and not doi_matches_expected(expected, observed))
    ):
        return None
    body = reading_body_artifact(record)
    sections = section_index_artifact(record)
    if body is None or sections is None:
        return None
    owner = Path(body.path).parent
    if record.archive_fallback:
        source = record.archive_fallback
        if owner / "manifest.json" != Path(
            source.source_manifest_path
        ) or owner.parent.name != str(source.source_run_id):
            return None
    elif record.reused_from_manifest:
        if owner / "manifest.json" != Path(record.reused_from_manifest):
            return None
    elif not record.resumed_from and owner != opened[0].parent:
        return None
    if owner.parent.parent != opened[0].parents[2]:
        return None
    for artifact, name in ((body, "body.md"), (sections, "sections.json")):
        if (
            Path(artifact.path) != owner / name
            or artifact.verification_status != ArtifactVerificationStatus.VERIFIED
            or read_scoped_file(
                root,
                artifact.path,
                expected_size=artifact.size,
                expected_sha256=artifact.sha256,
            )
            is None
        ):
            return None
    return record


def verify_manifest(
    doi: str, path: Path, *, verify_assets: bool, evidence_dirs: Sequence[Path] = ()
) -> dict[str, Any]:
    """Check only the requested snapshot, including original files reused by this run."""
    path = path.expanduser().absolute()
    failure = {
        "schema_version": CLI_RECEIPT_SCHEMA_VERSION,
        "contract": "paper-fetch/receipt",
        "status": "not_found",
        "doi": doi,
        "manifest_path": str(path),
        "lookup": {"fulltext_verified": False, "miss_reason": "verification_failed"},
    }
    record = verified_snapshot(doi, path)
    if record is None:
        return failure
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

"""Read completed paper receipts from a project's retained reading artifacts."""

from __future__ import annotations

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
from ._scoped_fs import read_scoped_file
from .receipts import (
    reading_body_artifact,
    receipt_from_record,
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


def accepted_reading(record: ManifestRecord) -> ManifestRecord | None:
    identity = record.acceptance.identity
    if (
        record.reused_from_manifest is None
        and record.archive_fallback is None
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
        if (
            body is not None
            and sections is not None
            and body.verification_status == ArtifactVerificationStatus.VERIFIED
            and sections.verification_status == ArtifactVerificationStatus.VERIFIED
            and read_scoped_file(
                root, body.path, expected_size=body.size, expected_sha256=body.sha256
            )
            is not None
            and read_scoped_file(
                root,
                sections.path,
                expected_size=sections.size,
                expected_sha256=sections.sha256,
            )
            is not None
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


def lookup_receipt(doi: str, output_dirs: Sequence[Path]) -> dict[str, Any] | None:
    return lookup_receipts((doi,), output_dirs).get(doi)


__all__ = ["lookup_receipt", "lookup_receipts"]

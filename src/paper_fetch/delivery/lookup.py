"""Read completed paper receipts from a project's retained reading artifacts."""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from ..manifest import ArtifactVerificationStatus, ManifestRecord, parse_manifest_record
from ..models import TRUNCATION_WARNING
from ..publisher_identity import normalize_doi
from ..workflow.acceptance import OverallAcceptanceStatus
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
    if (
        record.acceptance.target == "paper"
        and record.acceptance.overall
        in {OverallAcceptanceStatus.COMPLETE, OverallAcceptanceStatus.DEGRADED}
        and record.acceptance.content.has_fulltext
        and TRUNCATION_WARNING not in record.warnings
    ):
        return record
    return None


def lookup_receipts(
    dois: Sequence[str], output_dirs: Sequence[Path]
) -> dict[str, dict[str, Any]]:
    unresolved = set(dois)
    if not unresolved:
        return {}
    roots = dict.fromkeys(
        directory.expanduser().absolute() for directory in output_dirs
    )
    candidates = []
    for root in roots:
        for path, data in _manifest_files(root):
            acceptance = data.get("acceptance")
            identity = (
                acceptance.get("identity") if isinstance(acceptance, dict) else None
            )
            raw_doi = identity.get("doi") if isinstance(identity, dict) else None
            if (
                not isinstance(raw_doi, str)
                or (doi := normalize_doi(raw_doi)) not in unresolved
            ):
                continue
            record = _accepted_record(data)
            if record is not None:
                candidates.append((record, doi, path, root))
    results = {}
    for record, doi, path, root in sorted(
        candidates, key=lambda item: item[0].completed_at, reverse=True
    ):
        if doi not in unresolved:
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
            results[doi] = receipt_from_record(record, path)
            unresolved.remove(doi)

    return results


def lookup_receipt(doi: str, output_dirs: Sequence[Path]) -> dict[str, Any] | None:
    return lookup_receipts((doi,), output_dirs).get(doi)


__all__ = ["lookup_receipt", "lookup_receipts"]

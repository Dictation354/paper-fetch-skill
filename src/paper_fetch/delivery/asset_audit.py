"""Read-only reconciliation of a pinned paper and explicitly supplied deliveries."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .._scoped_fs import _scoped_file, read_scoped_file
from ..manifest import ManifestRecord
from ..models.objects import missing_table_body
from ..provider_catalog import accepts_attached_supplementary, provider_for_source
from ..publisher_identity import normalize_doi
from ..quality.assets import is_full_size, preview_asset_is_accepted
from ..quality.media import verified_media
from ..targeted_assets import AssetContext, context_from_index
from ..workflow.batch_routing import expected_doi_from_query
from .archive_reader import (
    asset_checks,
    bound_record,
    read_artifact,
    reading_owner,
    rejected_bindings,
    verified_json,
)
from .lookup import _manifest_files
from .receipts import public_diagnostics, reading_body_artifact, run_receipt_directory
from .supplementary_reuse import SupplementaryArchive, supplementary_items


@dataclass
class AssetAudit:
    report: dict[str, Any]
    context: AssetContext | None
    pending: list[str]
    reuse: list[SupplementaryArchive]


def verified_image_context(record, path, root):
    body = reading_body_artifact(record)
    if body is None:
        return None
    owner = Path(body.path).parent
    indexes = [a for a in record.output_artifacts if a.kind == "object_index"]
    if len(indexes) != 1:
        return None
    index = indexes[0]
    if (
        Path(index.path) != owner / "objects.json"
        or index.verification_status != "verified"
        or not index.sha256
        or not index.size
    ):
        return None
    opened = read_artifact(root, index)
    if not opened:
        return None
    try:
        state = context_from_index(
            path,
            record.acceptance.identity.doi,
            opened[1],
        )
        origin = reading_owner(root, record)
        state.source_identity = {
            "run_id": str(origin.run_id),
            "record_id": str(origin.record_id),
            "index": origin.index,
            "object_index_sha256": index.sha256,
        }
        from .archive_reader import asset_file_evidence

        state.archive_root = root
        inventory = json.loads(opened[1])
        rejected = rejected_bindings(root, record, inventory)
        state.archive_files = {
            str(root / name): (size, digest)
            for name, (size, digest) in asset_file_evidence(record, inventory).items()
            if digest
        }
        for item in state.assets:
            if item["object_id"] in rejected:
                item["binding_status"] = "rejected"
                item.pop("path", None)
            elif item.get("scope") == "external":
                item.pop("path", None)
            elif item.get("path"):
                item["path"] = str(root / item["path"])
        provider = provider_for_source(record.acceptance.provenance.source)
        if provider and state.provider != provider:
            return None
        if any(
            a.get("path") is not None and not isinstance(a["path"], str)
            for a in state.assets
        ):
            return None
        if len({a["asset_id"] for a in state.assets}) != len(state.assets):
            return None
        return state
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def _file_status(root, item):
    if (
        not isinstance(item.get("path"), str)
        or not item["path"]
        or item.get("scope") == "external"
        or (
            Path(item["path"]).is_absolute()
            and not Path(item["path"]).is_relative_to(root)
        )
    ):
        return "unverified"
    size, digest = item.get("size"), item.get("sha256")
    if (
        type(size) is not int
        or size <= 0
        or not isinstance(digest, str)
        or not re.fullmatch("[0-9a-f]{64}", digest)
    ):
        return "unverified"
    path = _scoped_file(root, item["path"])
    if path is None:
        return "missing"
    if not verified_media(root, {**item, "downloaded_bytes": size}):
        return "corrupt"
    return "verified"


def _image_evidence(root, state):
    for path in root.glob("*.json"):
        opened = read_scoped_file(root, str(path))
        if not opened:
            continue
        try:
            data = json.loads(opened[1])
        except ValueError:
            continue
        if (
            not isinstance(data, dict)
            or data.get("doi") != state.doi
            or not state.source_identity
            or data.get("source_identity") != state.source_identity
        ):
            continue
        compact = (
            data.get("contract") == "paper-fetch/asset-receipt"
            and data.get("schema_version") == 2
        )
        details = (
            data.get("provider") == state.provider
            and data.get("source_url")
            in (state.source_url, public_diagnostics(state.source_url))
            and data.get("temporary") is False
        )
        if (
            not (compact or details)
            or not isinstance(data.get("results"), list)
            or data.get("status") not in {"ok", "partial"}
        ):
            continue
        for item in data["results"]:
            if (
                isinstance(item, dict)
                and item.get("status") == "ok"
                and isinstance(item.get("object_id"), str)
                and item.get("object_id") == item.get("asset_id")
            ):
                yield item


def _inventory(root, record):
    facet = record.acceptance.asset.supplementary
    if not facet or not facet.identity_verified:
        return None
    for artifact in record.output_artifacts:
        if artifact.kind != "object_index":
            continue
        try:
            data = verified_json(root, record, artifact)
            inv = data["supplementary"]
            items = list(
                supplementary_items(
                    data, rejected=rejected_bindings(root, record, data)
                )
            )
            if (
                inv.get("identity_verified") is not True
                or inv.get("operation") != facet.operation
                or inv["discovery_status"] != facet.discovery_status
                or len(items) != facet.discovered
                or not all(isinstance(i, dict) for i in items)
            ):
                return None
            return items
        except (ValueError, KeyError, TypeError, AttributeError):
            return None
    return None


def _supplements(record, root, roots, requested):
    doi = normalize_doi(record.acceptance.identity.doi)
    source = record.acceptance.provenance.source
    provider = provider_for_source(source) or source
    evidence = [(root, record)]
    for directory in roots:
        for path, data in _manifest_files(directory):
            try:
                other = bound_record(directory, path, data)
            except ValueError:
                continue
            identity = other.acceptance.identity
            origin = other.acceptance.provenance.source
            expected = expected_doi_from_query(other.request.query)
            if (
                other.acceptance.target == "supplementary"
                and identity.status == "resolved"
                and normalize_doi(identity.doi) == doi
                and (not expected or expected == doi)
                and (
                    not identity.expected_doi
                    or normalize_doi(identity.expected_doi) == doi
                )
                and (provider_for_source(origin) or origin) == provider
                and path.parent
                == run_receipt_directory(directory, other.run_id) / str(other.index)
            ):
                evidence.append((directory, other))

    complete = False
    conflict = False
    keys: set[str] = set()
    results: dict[str, dict[str, Any]] = {}
    reuse: dict[Path, dict[str, dict]] = defaultdict(dict)
    for directory, snapshot in evidence:
        items = _inventory(directory, snapshot)
        if items is None:
            continue
        facet = snapshot.acceptance.asset.supplementary
        identifiers = [item.get("object_id") for item in items]
        if not all(
            isinstance(key, str) and re.fullmatch("obj_[0-9a-f]{24}", key)
            for key in identifiers
        ):
            conflict = True
            continue
        ids = set(identifiers)
        if len(ids) != len(items):
            conflict = True
            continue
        if (complete and not ids <= keys) or (
            facet.discovery_complete and not keys <= ids
        ):
            conflict = True
            continue
        keys.update(ids)
        complete |= facet.discovery_complete
        local = {
            a.path: a
            for a in snapshot.output_artifacts
            if a.kind == "local_asset"
            and a.scope == "archive"
            and a.verification_status == "verified"
        }
        for item in items:
            key = item["object_id"]
            row = results.setdefault(
                key,
                {
                    "object_id": key,
                    "source_url_sha256": item["source_url_sha256"],
                    "name": item.get("name"),
                    "status": "missing" if requested else "not_requested",
                },
            )
            if item.get("status") != "verified":
                if item.get("status") == "unverified" and row["status"] == "missing":
                    row["status"] = "unverified"
                if item.get("reason") and row["status"] != "verified":
                    row["reason"] = item["reason"]
                continue
            file = local.get(item.get("path"))
            if not file or (
                file.sha256 != item.get("sha256") or file.size != item.get("size")
            ):
                conflict = True
                continue
            status = _file_status(directory, item)
            if status == "verified":
                if row["status"] == "verified" and row["sha256"] != item["sha256"]:
                    conflict = True
                    continue
                row.pop("reason", None)
                row.update(
                    status=status,
                    path=str(directory / item["path"]),
                    sha256=item["sha256"],
                )
                reuse[directory][item["source_url_sha256"]] = item
            elif row["status"] != "verified":
                row.update(status=status)
    if conflict:
        for row in results.values():
            row.update(status="unverified", reason="inventory_conflict")
        reuse.clear()
    return (
        list(results.values()),
        complete and not conflict,
        [SupplementaryArchive(d, f) for d, f in reuse.items()],
        conflict,
    )


def _group(items, requested, complete):
    counts = Counter(i["status"] for i in items)
    return {
        "requested": requested,
        "discovery_status": "complete"
        if complete
        else "unknown"
        if requested
        else "not_requested",
        "discovered": len(items) if complete or items else None,
        **{
            k: counts[k]
            for k in ("verified", "missing", "corrupt", "unverified", "not_requested")
        },
        "satisfied": not requested
        or (complete and counts["verified"] + counts["not_requested"] == len(items)),
        "items": items,
    }


def audit_assets(
    record: ManifestRecord,
    path: Path,
    evidence_dirs: Sequence[Path],
    *,
    profile: str | None = None,
    checks=None,
) -> AssetAudit:
    root = path.parents[3]
    roots = []
    for directory in evidence_dirs:
        directory = directory.expanduser().resolve()
        roots.append(directory)
        roots.extend(
            p
            for p in directory.glob(".paper-fetch-repairs/*/*")
            if p.is_dir() and p.resolve() == p
        )
    roots = list(dict.fromkeys(roots))
    asset = record.acceptance.asset
    download = profile is not None or (
        asset.requested and record.request.supplementary_operation == "download"
    )
    scope = profile or asset.profile
    images = download and scope in {"body", "all"}
    materials = (
        download
        and scope == "all"
        and accepts_attached_supplementary(record.acceptance.provenance.source)
    )
    state = verified_image_context(record, path, root)
    groups: dict[str, list[dict[str, Any]]] = {
        kind: [] for kind in ("figure", "table", "formula")
    }
    pending = []
    if state:
        if checks is None:
            checks = asset_checks(root, record)
        verified = {c["path"]: c["status"] for c in checks if c.get("path")}
        extra = defaultdict(list)
        for directory in roots:
            for item in _image_evidence(directory, state):
                extra[item["asset_id"]].append((directory, item))
        for image in state.assets:
            if (
                image.get("no_binary_required")
                or missing_table_body(image)
                or image.get("section") == "supplementary"
            ):
                continue
            key = image["asset_id"]
            requested = images and (
                scope == "all"
                or image.get("section") not in {"supplementary", "appendix"}
            )
            row = {
                "asset_id": key,
                "status": "missing" if requested else "not_requested",
            }
            if image.get("path"):
                row.update(
                    path=image["path"], status=verified.get(image["path"], "unverified")
                )
            if requested and (
                image.get("binding_status") == "rejected"
                or image.get("suspected_reasons")
                or (
                    image.get("path")
                    and image.get("binding_status") != "verified"
                    and image["kind"] != "pdf_extracted_image"
                )
            ):
                row.update(status="unverified", reason="object_binding_unverified")
                groups.setdefault(
                    {"figure_panel": "figure", "table_graphic": "table"}.get(
                        image["kind"], image["kind"]
                    ),
                    [],
                ).append(row)
                continue
            evidence = image
            for directory, item in extra[key]:
                if image["kind"] in {
                    "figure",
                    "figure_panel",
                    "table",
                    "table_graphic",
                }:
                    from ..extraction.html.assets.media import image_binding, image_tier

                    transfer = dict(
                        image,
                        download_url=item.get("download_url"),
                        source_url=item.get("source_url"),
                        binding_status=item.get("binding_status"),
                    )
                    if (
                        item.get("suspected_reasons")
                        or (
                            item.get("anchor_key")
                            and item["anchor_key"] != image.get("anchor_key")
                        )
                        or image_binding(transfer, state.doi or "") != "verified"
                    ):
                        continue
                    requested_url = transfer["download_url"] or transfer["source_url"]
                    item = dict(
                        item,
                        download_tier=image_tier(
                            transfer,
                            requested_url,
                            transfer["source_url"] or requested_url,
                        ),
                    )
                if row["status"] == "verified" and (
                    not asset.require_full_size_body_assets
                    or is_full_size(
                        row.get("download_tier", image.get("download_tier"))
                    )
                ):
                    break
                status = _file_status(directory, item)
                if status == "unverified":
                    continue
                if status == "verified" or row["status"] in {
                    "missing",
                    "not_requested",
                }:
                    evidence = item
                    row.update(
                        path=str(directory / item["path"]),
                        status=status,
                        download_tier=item.get("download_tier"),
                    )
            if (
                row["status"] == "verified"
                and evidence.get("download_tier") == "preview"
            ):
                row.update(
                    download_tier="preview",
                    preview_accepted=preview_asset_is_accepted(evidence),
                )
            if (
                requested
                and row["status"] == "verified"
                and asset.require_full_size_body_assets
                and not is_full_size(
                    row.get("download_tier", image.get("download_tier"))
                )
            ):
                row.update(status="unverified", reason="full_size_required")
            if requested and (
                row["status"] in {"missing", "corrupt"}
                or (
                    row.get("reason") == "full_size_required"
                    and (image.get("full_size_url") or image.get("figure_page_url"))
                )
            ):
                pending.append(key)
            if row["status"] != "verified" and image.get("failures"):
                row.setdefault("reason", image["failures"][-1].get("reason"))
            if not requested and images:
                row["status"] = "not_requested"
            kind = {"figure_panel": "figure", "table_graphic": "table"}.get(
                image["kind"], image["kind"]
            )
            groups.setdefault(kind, []).append(row)
    report = {
        kind: _group(items, images, bool(state and state.discovery_complete))
        for kind, items in groups.items()
    }
    rows, complete, reuse, conflict = _supplements(record, root, roots, materials)
    report["supplementary"] = _group(rows, materials, complete)
    if conflict:
        report["supplementary"]["reason"] = "inventory_conflict"
    report["satisfied"] = all(group["satisfied"] for group in report.values())
    if (
        profile is None
        and asset.requested
        and (scope == "unknown" or record.request.supplementary_operation is None)
    ):
        report.update(satisfied=False, reason="download_intent_unknown")
    report["profile"] = scope
    return AssetAudit(report, state, pending, reuse)

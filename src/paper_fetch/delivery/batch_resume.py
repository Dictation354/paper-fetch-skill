"""Verify the per-input files retained by a previous batch."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID

from .._scoped_fs import read_scoped_file
from ..manifest import (
    ManifestBuilderDependencies,
    ManifestOutputArtifact,
    ManifestRecord,
    ManifestRequest,
    build_manifest_request_fingerprint,
    eligible_record,
    update_delivery,
)
from ..quality.assets import is_full_size
from ..workflow.acceptance import OverallAcceptanceStatus
from ..workflow.acceptance.delivery_fidelity import check_reassessment
from ..workflow.acceptance.evaluate import reassess_body_requirements
from ..workflow.acceptance.fidelity import Checks
from .archive_reader import (
    asset_checks,
    bound_record,
    read_artifact,
    verified_json,
)
from .receipts import (
    evaluate_request_satisfaction,
    run_receipt_directory,
    target_satisfied,
)


def load_resumable_record(
    root: Path,
    run_id: UUID,
    index: int,
    fingerprint: str,
    deps: ManifestBuilderDependencies,
    *,
    delivery: dict | None = None,
) -> ManifestRecord | None:
    manifest = run_receipt_directory(root, run_id) / str(index) / "manifest.json"
    opened = read_scoped_file(root, str(manifest))
    if opened is None:
        return None
    try:
        record = bound_record(root, manifest, json.loads(opened[1]))
        if (
            record.run_id != run_id
            or record.index != index
            or record.request_fingerprint != fingerprint
            or not eligible_record(record)
            or (
                delivery is not None
                and any(
                    record.delivery_binding.get(k) != v for k, v in delivery.items()
                )
            )
            or record.acceptance.overall == OverallAcceptanceStatus.ACTION_REQUIRED
            or not target_satisfied(record)
        ):
            return None

        return verify_record_outputs(root, record, record.request.parameters, deps)
    except (ValueError, TypeError, AttributeError, KeyError):
        return None


def verify_artifact(
    root: Path,
    artifact: ManifestOutputArtifact,
    deps: ManifestBuilderDependencies,
) -> Path | None:
    result = read_artifact(root, artifact, verify_only=True)
    return result[0] if result else None


def evaluate_reuse_eligibility(
    record: ManifestRecord, parameters: dict, *, output_format: str = "markdown"
) -> ManifestRecord | None:
    """Re-evaluate a paper before ranking it. File verification is still required."""
    if not eligible_record(record):
        return None
    # A reading snapshot can deliver Markdown. Structured exports require the file.
    if output_format != "markdown" and not any(
        a.scope == "archive" and a.kind == f"primary_{output_format}"
        for a in record.output_artifacts
    ):
        return None
    strategy = parameters["strategy"]
    request = ManifestRequest(query=record.request.query, parameters=parameters)
    if (
        record.request.parameters.get("render") != parameters["render"]
        or record.acceptance.asset.profile != strategy["asset_profile"]
        or record.request.supplementary_operation != request.supplementary_operation
        or (
            parameters.get("save_source_snapshot")
            and not record.request.parameters.get("save_source_snapshot")
        )
        or not evaluate_request_satisfaction(record, request)
    ):
        return None
    report = reassess_body_requirements(
        record.acceptance,
        require_local=strategy["require_local_body_assets"],
        require_full_size=strategy["require_full_size_body_assets"],
    )
    checks = Checks()
    check_reassessment(checks, old=record.acceptance.fidelity, current=report.fidelity)
    if (
        checks.issues
        or not report.asset.local_body_assets_satisfied
        or not report.asset.full_size_body_assets_satisfied
    ):
        return None
    return update_delivery(
        record,
        request=request,
        request_fingerprint=build_manifest_request_fingerprint(request),
        acceptance=report,
    )


def verify_record_outputs(
    root: Path,
    record: ManifestRecord,
    parameters: dict,
    deps: ManifestBuilderDependencies,
) -> ManifestRecord | None:
    try:
        asset = record.acceptance.asset
        if (
            parameters.get("save_source_snapshot")
            or record.acceptance.fidelity.snapshot_status == "replayable"
        ):
            from .source_snapshot import read_source_snapshot

            read_source_snapshot(root, record)
        if (
            not asset.local_body_assets_satisfied
            or not asset.full_size_body_assets_satisfied
        ):
            return None
        required = (
            {"supplementary_index", "object_index"}
            if record.acceptance.target == "supplementary"
            else {
                "reading_markdown",
                "section_index",
                "object_index",
            }
        )
        required.update(
            a.kind
            for a in record.output_artifacts
            if a.scope == "archive"
            and (
                a.kind.startswith("primary_")
                or a.kind in {"saved_markdown", "saved_output"}
            )
        )
        local_assets = [
            a
            for a in record.output_artifacts
            if a.kind == "local_asset" and a.scope == "archive"
        ]
        if record.acceptance.target == "paper" and asset.supplementary is not None:
            required.add("supplementary_index")
        if record.fidelity_binding is not None:
            required.add("diagnostic")
        index = next(
            (a for a in record.output_artifacts if a.kind == "object_index"), None
        )
        if index is None:
            return None
        inventory = verified_json(root, record, index)
        checks = asset_checks(root, record, inventory=inventory)
        if (
            asset.media_files != len(checks)
            or {row.get("path") for row in checks}
            != {str(root / a.path) for a in local_assets}
            or any(row["status"] != "verified" for row in checks)
        ):
            return None
        kinds = {
            artifact.kind
            for artifact in record.output_artifacts
            if artifact.scope == "archive"
        }
        snapshot_deps = deps.for_snapshot()
        verify_kinds = required - {"object_index"}
        if not required <= kinds or any(
            verify_artifact(root, artifact, snapshot_deps) is None
            for artifact in record.output_artifacts
            if artifact.scope == "archive" and artifact.kind in verify_kinds
        ):
            return None
        from ..models.objects import descriptors
        from .supplementary_reuse import supplementary_items

        if any(
            item.get("status") == "unverified"
            for item in supplementary_items(inventory)
        ):
            return None
        entries = list(descriptors(inventory))
        if any(
            i.get("path")
            and i["kind"] != "pdf_extracted_image"
            and (i["binding_status"] != "verified" or i["suspected_reasons"])
            for i in entries
        ):
            return None
        if asset.require_full_size_body_assets:
            files = {a.path for a in local_assets}

            images = [
                i
                for i in entries
                if i.get("path")
                and i.get("section") != "supplementary"
                and i["kind"] != "pdf_extracted_image"
            ]
            if len(images) < asset.body_assets.discovered or any(
                not is_full_size(i.get("download_tier")) or i["path"] not in files
                for i in images
            ):
                return None
        if all(a.scope == "archive" for a in record.output_artifacts):
            return record
        return update_delivery(
            record,
            output_artifacts=tuple(
                a for a in record.output_artifacts if a.scope == "archive"
            ),
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None

"""Verify the per-input files retained by a previous batch."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from ..manifest import (
    ManifestBuilderDependencies,
    ManifestOutputArtifact,
    ManifestRecord,
    ManifestRequest,
    build_manifest_request_fingerprint,
)
from ..quality.assets import is_full_size
from ..workflow.acceptance import OverallAcceptanceStatus
from ..workflow.acceptance.evaluate import reassess_body_requirements
from ._scoped_fs import inspect_scoped_file, read_scoped_file
from .archive_reader import (
    bound_record,
    legacy_asset_evidence,
    read_artifact,
    verified_json,
)
from .receipts import (
    evaluate_request_satisfaction,
    run_receipt_directory,
    target_satisfied,
)

_ASSET_JSON_KINDS = {"primary_json", "primary_both", "image_index"}


def _legacy_asset_snapshots(
    root: Path, record: ManifestRecord, deps: ManifestBuilderDependencies
) -> tuple[ManifestOutputArtifact, ...] | None:
    paths, audits = legacy_asset_evidence(root, record)
    if len(paths) < record.acceptance.asset.local:
        return None
    snapshots = []
    for path_text in sorted(paths):
        audit = audits.get(path_text)
        if audit is None:
            return None
        checked = inspect_scoped_file(
            root,
            path_text,
            expected_size=audit["size"],
            expected_sha256=audit["sha256"],
        )
        if checked is None:
            return None
        snapshots.append(
            ManifestOutputArtifact(
                path=path_text,
                kind="local_asset",
                scope="archive",
                completed_at=deps.clock(),
                size=checked.stat.st_size,
                sha256=checked.sha256,
                mtime=datetime.fromtimestamp(checked.stat.st_mtime, tz=UTC),
                verification_status="verified",
            )
        )
    return tuple(snapshots)


def load_resumable_record(
    root: Path,
    run_id: UUID,
    index: int,
    fingerprint: str,
    deps: ManifestBuilderDependencies,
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
            or record.reused_from_manifest is not None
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
    if (
        not report.asset.local_body_assets_satisfied
        or not report.asset.full_size_body_assets_satisfied
    ):
        return None
    return record.model_copy(
        update={
            "request": request,
            "request_fingerprint": build_manifest_request_fingerprint(request),
            "acceptance": report,
        }
    )


def verify_record_outputs(
    root: Path,
    record: ManifestRecord,
    parameters: dict,
    deps: ManifestBuilderDependencies,
) -> ManifestRecord | None:
    try:
        asset = record.acceptance.asset
        if parameters.get("save_source_snapshot"):
            from .source_snapshot import read_source_snapshot

            read_source_snapshot(root, record)
        if (
            not asset.local_body_assets_satisfied
            or not asset.full_size_body_assets_satisfied
        ):
            return None
        required = {
            "reading_markdown",
            "section_index",
            "image_index",
        }
        required.update(
            a.kind
            for a in record.output_artifacts
            if a.scope == "archive"
            and (a.kind.startswith("primary_") or a.kind == "saved_markdown")
        )
        local_assets = [
            a
            for a in record.output_artifacts
            if a.kind == "local_asset" and a.scope == "archive"
        ]
        if record.acceptance.target == "paper" and asset.supplementary is not None:
            required.add("supplementary_index")
            if asset.supplementary.local:
                diagnostics = next(
                    (
                        a
                        for a in record.output_artifacts
                        if a.kind == "diagnostic"
                        and Path(a.path).name == "diagnostics.json"
                    ),
                    None,
                )
                if not diagnostics:
                    return None
                files = (
                    verified_json(root, record, diagnostics)
                    .get("diagnostics", {})
                    .get("supplementary_files", [])
                )
                local_hashes = {a.path: a.sha256 for a in local_assets}
                if len(files) != asset.supplementary.local or any(
                    not f.get("source_url_sha256")
                    or not f.get("sha256")
                    or local_hashes.get(f["path"]) != f["sha256"]
                    for f in files
                ):
                    return None
        # Older manifests can list paths only in their JSON outputs, even
        # when the aggregate local count is zero.
        recover = not local_assets and (
            asset.requested
            or asset.profile != "none"
            or asset.local > 0
            or asset.supplementary is not None
            or record.acceptance.target == "supplementary"
        )
        kinds = {
            artifact.kind
            for artifact in record.output_artifacts
            if artifact.scope == "archive"
        }
        snapshot_deps = deps.for_snapshot()
        verify_kinds = required | {"local_asset"}
        if recover:
            # read_scoped_file verifies these during recovery.
            verify_kinds -= _ASSET_JSON_KINDS
        if not required <= kinds or any(
            verify_artifact(root, artifact, snapshot_deps) is None
            for artifact in record.output_artifacts
            if artifact.scope == "archive" and artifact.kind in verify_kinds
        ):
            return None
        if recover:
            snapshots = _legacy_asset_snapshots(root, record, deps)
            if snapshots is None:
                return None
            if snapshots:
                local_assets = list(snapshots)
                record = record.model_copy(
                    update={"output_artifacts": (*record.output_artifacts, *snapshots)}
                )
        if asset.require_full_size_body_assets:
            index = next(a for a in record.output_artifacts if a.kind == "image_index")
            files = {a.path for a in local_assets}
            images = [
                i for i in verified_json(root, record, index)["assets"] if i.get("path")
            ]
            if len(images) < asset.body_assets.discovered or any(
                not is_full_size(i.get("download_tier")) or i["path"] not in files
                for i in images
            ):
                return None
        if len(local_assets) < asset.local:
            return None
        if all(a.scope == "archive" for a in record.output_artifacts):
            return record
        return record.model_copy(
            update={
                "output_artifacts": tuple(
                    a for a in record.output_artifacts if a.scope == "archive"
                )
            }
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None

"""Verify the per-input files retained by a previous batch."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID

from ..manifest import (
    ArtifactVerificationStatus,
    ManifestBuilderDependencies,
    ManifestOutputArtifact,
    ManifestOutputArtifactSpec,
    ManifestRecord,
    parse_manifest_record,
    snapshot_output_artifact,
)
from ..workflow.acceptance import OverallAcceptanceStatus
from ._scoped_fs import _scoped_file, read_scoped_file
from .receipts import run_receipt_directory, target_satisfied

_ASSET_JSON_KINDS = {"primary_json", "primary_both", "image_index"}


def _verified_json(root: Path, artifact: ManifestOutputArtifact) -> dict:
    if artifact.verification_status != ArtifactVerificationStatus.VERIFIED:
        raise ValueError("Unverified JSON artifact")
    opened = read_scoped_file(
        root,
        artifact.path,
        expected_size=artifact.size,
        expected_sha256=artifact.sha256,
    )
    if opened is None:
        raise ValueError("Unverified JSON artifact")
    payload = json.loads(opened[1])
    return payload if isinstance(payload, dict) else {}


def legacy_asset_evidence(
    root: Path, record: ManifestRecord
) -> tuple[set[str], dict[str, dict]]:
    paths: set[str] = set()
    audits: dict[str, dict] = {}
    for artifact in record.output_artifacts:
        if artifact.kind in {"primary_json", "primary_both"}:
            payload = _verified_json(root, artifact)
            if record.acceptance.target == "supplementary":
                materials = payload.get("supplementary", {}).get("assets", [])
                paths.update(asset["path"] for asset in materials if asset.get("path"))
                audits.update(
                    (asset["path"], asset)
                    for asset in materials
                    if asset.get("path") and asset.get("sha256")
                )
            else:
                article = payload.get("article", payload)
                paths.update(
                    asset["path"]
                    for asset in article.get("assets", [])
                    if asset.get("path")
                )
                audits.update(
                    (asset["path"], asset)
                    for asset in article.get("quality", {})
                    .get("asset_summary", {})
                    .get("diagnostics", [])
                    if asset.get("path") and asset.get("sha256")
                )
        elif artifact.kind == "image_index":
            paths.update(
                asset["path"]
                for asset in _verified_json(root, artifact).get("assets", [])
                if asset.get("path")
            )
        elif (
            artifact.kind == "diagnostic"
            and Path(artifact.path).name == "diagnostics.json"
        ):
            for asset in (
                _verified_json(root, artifact)
                .get("diagnostics", {})
                .get("supplementary_files", [])
            ):
                if asset.get("path") and asset.get("sha256"):
                    paths.add(asset["path"])
                    audits.setdefault(asset["path"], asset)

    return paths, audits


def _legacy_asset_snapshots(
    root: Path, record: ManifestRecord, deps: ManifestBuilderDependencies
) -> tuple[ManifestOutputArtifact, ...] | None:
    paths, audits = legacy_asset_evidence(root, record)
    if len(paths) < record.acceptance.asset.local:
        return None
    snapshots = []
    for path_text in sorted(paths):
        audit = audits.get(path_text)
        path = _scoped_file(root, path_text)
        if audit is None or path is None:
            return None
        snapshot = snapshot_output_artifact(
            ManifestOutputArtifactSpec(path=path, kind="local_asset"),
            completed_at=deps.clock(),
            deps=deps,
        )
        size = audit.get("byte_count", audit.get("downloaded_bytes"))
        if snapshot.sha256 != audit["sha256"] or (
            size is not None and size != snapshot.size
        ):
            return None
        snapshots.append(snapshot)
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
        record = parse_manifest_record(json.loads(opened[1]))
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
    except ValueError:
        return None


def verify_artifact(
    root: Path,
    artifact: ManifestOutputArtifact,
    deps: ManifestBuilderDependencies,
) -> Path | None:
    if artifact.verification_status != ArtifactVerificationStatus.VERIFIED:
        return None
    try:
        path = _scoped_file(root, artifact.path)
        if (
            path is not None
            and deps.stat(path).st_size == artifact.size
            and deps.sha256(path) == artifact.sha256
        ):
            return path
    except OSError:
        pass
    return None


def verify_record_outputs(
    root: Path,
    record: ManifestRecord,
    parameters: dict,
    deps: ManifestBuilderDependencies,
) -> ManifestRecord | None:
    try:
        asset = record.acceptance.asset
        strategy = parameters["strategy"]
        if (
            not asset.local_body_assets_satisfied
            or not asset.full_size_body_assets_satisfied
            or (
                asset.requested
                and (
                    (
                        strategy.get("require_local_body_assets")
                        and not asset.body_assets.all_local
                    )
                    or (
                        strategy.get("require_full_size_body_assets")
                        and not asset.body_assets.all_full_size
                    )
                )
            )
        ):
            return None
        required = {
            "reading_markdown",
            "section_index",
            "image_index",
            f"primary_{parameters['format']}",
        }
        if parameters["save_markdown"]:
            required.add("saved_markdown")
        local_assets = [a for a in record.output_artifacts if a.kind == "local_asset"]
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
                    _verified_json(root, diagnostics)
                    .get("diagnostics", {})
                    .get("supplementary_files", [])
                )
                local_hashes = {
                    str(Path(a.path).absolute()): a.sha256 for a in local_assets
                }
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
        kinds = {artifact.kind for artifact in record.output_artifacts}
        snapshot_deps = deps.for_snapshot()
        verify_kinds = required | {"local_asset"}
        if recover:
            # read_scoped_file verifies these during recovery.
            verify_kinds -= _ASSET_JSON_KINDS
        if not required <= kinds or any(
            verify_artifact(root, artifact, snapshot_deps) is None
            for artifact in record.output_artifacts
            if artifact.kind in verify_kinds
        ):
            return None
        if recover:
            snapshots = _legacy_asset_snapshots(root, record, deps)
            if snapshots is None:
                return None
            if snapshots:
                return record.model_copy(
                    update={"output_artifacts": (*record.output_artifacts, *snapshots)}
                )
        if len(local_assets) < asset.local:
            return None
        return record
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None

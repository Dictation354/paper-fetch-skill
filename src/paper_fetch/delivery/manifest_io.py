"""Freeze and verify each destination before publishing the authoritative manifest."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import UUID

from ..acquisition import is_pdf_article
from ..archive_paths import stored_path
from ..artifacts import ArtifactStore
from ..delivery.lookup import original_acquisition_time
from ..delivery.receipts import (
    public_diagnostics,
    receipt_from_record,
    run_receipt_directory,
    save_reading_artifacts,
)
from ..http import RequestCancelledError
from ..manifest import (
    ArtifactVerificationStatus,
    ManifestArchiveFallback,
    ManifestBuilderDependencies,
    ManifestOutputArtifactSpec,
    ManifestRecord,
    ManifestReextractedFrom,
    ManifestRequest,
    build_manifest_record,
    snapshot_outputs,
    update_delivery,
)
from ..manifest_writer import write_manifest_record
from ..models.schema import FetchEnvelope
from ..providers.base import ProviderFailure
from ..reason_codes import ERROR, OUTPUT_CONFLICT
from ..source_snapshot import snapshot_status
from ..workflow.acceptance.delivery_fidelity import (
    DeliveryInput,
    check_delivery,
    check_export,
)
from ..workflow.acceptance.fidelity import (
    Checks,
    SnapshotStatus,
    source_evidence,
)
from ..workflow.acceptance.source_coverage import has_private_text
from ..workflow.batch_routing import expected_doi_from_query
from ..workflow.types import PaperFetchFailure
from .contracts import (
    FetchExecutionOptions,
    FetchOutputConflict,
    ManifestTargetConflict,
    ManifestWriteError,
    OutputDirectoryError,
    OutputOverwriteRequired,
    compute_output_modes,
)
from .output import (
    FrozenExport,
    _archive_after_fetch_failure,
    freeze_exports,
    lock_outputs,
    output_conflict,
    retained_targets,
    select_primary,
)
from .output import SingleFetchResult as SingleFetchResult
from .output import _formatted_output_filename as _formatted_output_filename
from .output import _manifest_request_parameters as _manifest_request_parameters


@dataclass(frozen=True, slots=True)
class CliManifestBuildContext:
    """Shared immutable inputs for one CLI manifest record."""

    options: FetchExecutionOptions
    output_dir: Path
    run_id: UUID
    tool_version: str
    deps: ManifestBuilderDependencies
    emit_receipt: Callable[[str], None] | None = None
    batch: bool = False


@dataclass(frozen=True, slots=True)
class CliManifestAttempt:
    """Identity and timing facts for one CLI manifest attempt."""

    index: int
    query: str
    started_at: datetime
    completed_at: datetime
    attempt: int = 1
    record_id: UUID | None = None


def prepare_output_dir(output_dir: Path) -> None:
    if output_dir.exists() and not output_dir.is_dir():
        raise OutputDirectoryError(
            f"output directory path exists but is not a directory: {output_dir}"
        )
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise OutputDirectoryError(
            f"could not create output directory {output_dir}: {exc}"
        ) from exc
    if not output_dir.is_dir():
        raise OutputDirectoryError(
            f"output directory path exists but is not a directory: {output_dir}"
        )
    if not os.access(output_dir, os.W_OK | os.X_OK):
        raise OutputDirectoryError(f"output directory is not writable: {output_dir}")


def _error_payload(error: Exception) -> dict[str, Any]:
    if isinstance(error, FetchOutputConflict):
        return {
            "status": OUTPUT_CONFLICT,
            "reason": public_diagnostics(str(error)),
            "stage": "writing",
        }
    if isinstance(error, (PaperFetchFailure, ProviderFailure)):
        if isinstance(error, PaperFetchFailure):
            payload: dict[str, Any] = {
                "status": error.status,
                "reason": error.reason,
                **({"doi": error.doi} if error.doi else {}),
                "candidates": error.candidates or None,
            }
        else:
            payload = {"status": error.code, "reason": error.message}
        return public_diagnostics(
            {
                **payload,
                "provider": error.diagnostics.provider,
                "route": error.diagnostics.route,
                "stage": error.diagnostics.stage,
                "http_status": error.diagnostics.http_status,
                "error_category": error.diagnostics.error_category,
                "retryable": error.diagnostics.retryable,
                "retry_after_seconds": error.retry_after_seconds,
                "details": error.diagnostics.details,
                "warnings": error.warnings,
                "events": [asdict(event) for event in error.trace],
            }
        )
    return {"status": ERROR, "reason": public_diagnostics(str(error))}


def _aborted_error_payload(
    *,
    reason: str,
    code: str,
    retry_after_seconds: float | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "status": "aborted",
        "reason": reason,
        "code": code,
    }
    if retry_after_seconds is not None:
        payload["retry_after_seconds"] = retry_after_seconds
    return payload


def delivery_binding(
    options: FetchExecutionOptions,
    output_dir: Path,
) -> dict[str, Any]:
    plan = options.output_plan
    output: dict[str, Any] = {}
    if plan.output_is_explicit and plan.output != "-":
        path, scope = stored_path(output_dir, plan.output)
        output.update(output=path, scope=scope)
    return {
        **output,
        "modes": sorted(compute_output_modes(plan)),
        "format": plan.output_format,
        "artifact_mode": options.artifact_mode,
        "save_markdown": plan.save_markdown_to_disk,
        "primary_output_to_output_dir": plan.primary_output_to_output_dir,
        "save_output_copy": plan.save_output_copy,
    }


def _diagnostic_specs(
    items: Sequence[Mapping[str, Any]],
) -> tuple[ManifestOutputArtifactSpec, ...]:
    return tuple(
        ManifestOutputArtifactSpec(
            path=path,
            kind="diagnostic",
            route=str(item.get("route") or "") or None,
            failure_code=str(item.get("failure_code") or "") or None,
        )
        for item in items
        if (path := str(item.get("path") or "").strip())
    )


def _require_public(payload: bytes) -> None:
    # A degraded scientific result may be published. A leaked secret cannot.
    if has_private_text(payload.decode()):
        raise OutputDirectoryError("Publication rejected due to unsafe content.")


def _freeze_reading(
    stage: Path,
    directory: Path,
    context: CliManifestBuildContext,
    request: DeliveryInput | None,
    error: Mapping[str, Any] | None,
    checks: Checks,
    *,
    envelope: FetchEnvelope | None,
) -> tuple[dict[Path, bytes], list[ManifestOutputArtifactSpec], SnapshotStatus]:
    """Read the exact staged files, including any snapshot, before publication."""
    root = context.output_dir
    options = context.options
    artifacts = save_reading_artifacts(
        stage,
        destination=directory,
        envelope=envelope,
        error=error,
        artifact_mode=options.artifact_mode,
        asset_profile=options.asset_profile,
        output_dir=root,
        checks=checks,
    )
    status: SnapshotStatus = "not_requested"
    if options.save_source_snapshot:
        bundle = getattr(envelope, "_source_snapshot", None)
        if bundle and bundle.digest() != getattr(envelope, "_snapshot_digest", None):
            checks.issue(
                "projection", "snapshot_redaction_mismatch", "snapshot", "staging"
            )
            bundle = None
        status = snapshot_status(
            bundle, supplementary_requested=options.asset_profile == "all"
        )
        if bundle and envelope:
            from .source_snapshot import save_source_snapshot

            artifacts.extend(save_source_snapshot(stage, root, bundle, envelope))
    files = {}
    specs = []
    for spec in artifacts:
        source = Path(spec.path)
        path = directory / source.relative_to(stage)
        payload = source.read_bytes()
        if request and path.parent == directory and path.name != "diagnostics.json":
            _require_public(payload)
        if spec.expected_sha256 and sha256(payload).hexdigest() != spec.expected_sha256:
            raise OutputDirectoryError("Snapshot changed during staging")
        files[path] = payload
        specs.append(spec.model_copy(update={"path": str(path)}))
    if (
        not request
        and options.target == "supplementary"
        and status in {"unavailable", "partial"}
    ):
        checks.issue(
            "projection", "requested_snapshot_unavailable", "request", "snapshot"
        )
    if request:
        check_delivery(
            checks,
            request=request,
            root=root,
            destination=directory,
            snapshot_status=status,
            artifacts={k.name: v for k, v in files.items() if k.parent == directory},
        )
    return files, specs, status


def _freeze_exports(
    stage: Path,
    exports: list[FrozenExport],
    request: DeliveryInput | None,
    checks: Checks,
) -> None:
    for n, export in enumerate(exports):
        if request:
            _require_public(export.body)
        path = stage / f"export-{n}"
        path.write_bytes(export.body)
        payload = path.read_bytes()
        if payload != export.body:
            raise OutputDirectoryError("Export changed during staging")
        if request:
            check_export(
                checks,
                request=request,
                payload=payload,
                output_format=export.output_format,
                target=export.kind,
                target_path=export.path,
                archive_root=export.root,
            )


def _record_evidence(
    files: dict[Path, bytes],
    path: Path,
    envelope: FetchEnvelope,
    checks: Checks,
    error: Mapping[str, Any] | None,
) -> None:
    diagnostics = json.loads(files[path])
    if error:
        diagnostics["error"] = public_diagnostics(dict(error))
    diagnostics["fidelity"] = public_diagnostics(
        {
            "source": source_evidence(envelope),
            "delivery": checks.summary(),
        }
    )
    files[path] = json.dumps(diagnostics, ensure_ascii=False, indent=2).encode()


def _commit(
    record: ManifestRecord,
    context: CliManifestBuildContext,
    directory: Path,
    files: dict[Path, bytes],
    specs: list[ManifestOutputArtifactSpec],
    *,
    archive_source: tuple[ManifestRecord, Path] | None,
    requested_manifest: str | None,
) -> ManifestRecord:
    """Publish frozen bytes under the held destination locks. Publish the receipt last."""
    root = context.output_dir
    options = context.options
    plan = options.output_plan
    store = ArtifactStore.from_download_dir(root)
    undo: dict[Path, bytes | None] = {}

    def preserve(path: Path) -> None:
        if path not in undo:
            if path.is_symlink():
                raise OutputDirectoryError(f"Cannot replace symbolic link: {path}")
            undo[path] = path.read_bytes() if path.is_file() else None

    try:
        for path, body in files.items():
            preserve(path)
            if undo[path] != body:
                store.write_bytes_file(path, body)
        artifacts = snapshot_outputs(
            specs,
            completed_at=record.completed_at,
            deps=context.deps,
            archive_root=root,
        )
        if any(
            spec.expected_sha256
            and artifact.verification_status != ArtifactVerificationStatus.VERIFIED
            for spec, artifact in zip(specs, artifacts, strict=True)
        ):
            raise OutputDirectoryError(
                "Published artifact digest differs from its verified bytes"
            )
        record = update_delivery(record, output_artifacts=artifacts)
        if archive_source is not None:
            source, source_manifest = archive_source
            attempt = directory / "attempt.json"
            preserve(attempt)
            write_manifest_record(attempt, record)
            record = update_delivery(
                record,
                record_status=source.record_status,
                delivery_binding=delivery_binding(options, root),
                acceptance=source.acceptance,
                fidelity_binding=source.fidelity_binding,
                acquired_at=source.acquired_at,
                extraction_revision=source.extraction_revision,
                trace=source.trace,
                warnings=source.warnings,
                error=None,
                output_artifacts=source.output_artifacts,
                archive_fallback=ManifestArchiveFallback(
                    source_manifest_path=stored_path(root, source_manifest)[0],
                    source_run_id=source.run_id,
                    source_record_id=source.record_id,
                    acquired_at=original_acquisition_time(source),
                    attempt_manifest_path=stored_path(root, attempt)[0],
                    attempt_content_kind=record.acceptance.content.status,
                    attempt_overall=record.acceptance.overall,
                    attempt_error=record.error,
                ),
            )
        if requested_manifest:
            target = Path(requested_manifest)
            preserve(target)
            exported = record
            if target.absolute().parent != root.absolute():
                wire, scope = stored_path(root, requested_manifest)
                location = (
                    {"manifest_path": wire}
                    if scope == "archive"
                    else {"output_dir": str(root.absolute())}
                )
                exported = record.model_copy(
                    update={"delivery_binding": {**record.delivery_binding, **location}}
                )
            _write_single_cli_manifest(
                requested_manifest, exported, overwrite=plan.overwrite
            )
        preserve(directory / "manifest.json")
        preserve(directory / "receipt.json")
        if not context.batch:
            from .archive_index import RUN_INDEX

            preserve(directory.parent / RUN_INDEX)
        _write_cli_receipt(
            record,
            directory,
            emit=None
            if plan.output_is_explicit and plan.output == "-"
            else context.emit_receipt,
            batch=context.batch,
        )
    except BaseException:
        for path, previous in reversed(undo.items()):
            if previous is None:
                if not path.is_dir():
                    path.unlink(missing_ok=True)
            elif not path.exists() or path.read_bytes() != previous:
                store.write_bytes_file(path, previous)
        raise
    return record


def _build_cli_manifest_record(
    context: CliManifestBuildContext,
    attempt: CliManifestAttempt,
    *,
    result: SingleFetchResult | None = None,
    error: Exception | None = None,
    error_payload: Mapping[str, Any] | None = None,
    diagnostic_artifacts: Sequence[Mapping[str, Any]] = (),
    aborted: bool = False,
    requested_manifest: str | None = None,
    archive_source: tuple[ManifestRecord, Path] | None = None,
    reextracted_from: ManifestReextractedFrom | None = None,
    acquired_at: datetime | None = None,
) -> ManifestRecord:
    """Adapt CLI attempt facts to the sole PF-004 record builder."""

    options = context.options
    plan = options.output_plan
    if result is not None:
        envelope = result.envelope
        manifest_error = _error_payload(result.conflict) if result.conflict else None
        warnings: Sequence[str] | None = None
        trace = None
        candidate_count = 0
        artifacts = _diagnostic_specs(result.envelope.diagnostic_artifacts)
        local_paths = dict.fromkeys(
            [
                *(
                    (asset.path for asset in envelope.article.assets)
                    if envelope.article
                    else ()
                ),
                *(
                    (asset.get("path") for asset in envelope.supplementary.assets)
                    if envelope.supplementary
                    else ()
                ),
            ]
        )
        if envelope.target == "supplementary" and envelope.supplementary:
            registry = envelope.supplementary.object_registry
            if registry:
                # Embedded files do not have separate supplementary control rows.
                local_paths.update(
                    dict.fromkeys(f.path for f in registry.media_files.values())
                )
        artifacts += tuple(
            ManifestOutputArtifactSpec(path=str(path), kind="local_asset")
            for path in local_paths
            if path
        )
    else:
        envelope = None
        if error_payload is not None:
            manifest_error = public_diagnostics(dict(error_payload))
        elif error is not None:
            manifest_error = _error_payload(error)
        else:
            manifest_error = {"status": ERROR, "reason": "Unknown CLI failure."}
        if aborted and manifest_error.get("status") != "aborted":
            code = (
                "request_cancelled"
                if isinstance(error, RequestCancelledError)
                else str(manifest_error.get("code") or manifest_error["status"])
            )
            manifest_error = {
                **manifest_error,
                **_aborted_error_payload(
                    reason=str(manifest_error["reason"]),
                    code=code,
                ),
            }
        if isinstance(error, (PaperFetchFailure, ProviderFailure)):
            warnings = tuple(str(item) for item in error.warnings)
            trace = error.trace or None
        else:
            warnings = ()
            trace = None
        candidate_count = (
            len(error.candidates) if isinstance(error, PaperFetchFailure) else 0
        )
        artifacts = _diagnostic_specs(diagnostic_artifacts)

    root = context.output_dir
    directory = run_receipt_directory(root, context.run_id) / str(attempt.index)
    directory.mkdir(parents=True, exist_ok=True)
    parameters = _manifest_request_parameters(options, output_dir=root)
    operation = ManifestRequest(
        query=attempt.query, parameters=parameters
    ).supplementary_operation
    record_id = attempt.record_id or context.deps.uuid_factory()
    output_dir = directory / "output" if result and result.reextract else root
    original: list[FrozenExport] | None = None

    def evaluate(
        envelope: FetchEnvelope | None,
        checks: Checks,
        status: SnapshotStatus,
        manifest_error: Mapping[str, Any] | None,
    ) -> ManifestRecord:
        binding = delivery_binding(options, root)
        if manifest_error is None:
            for export in exports:
                if export.path is None:
                    binding["stdout"] = {
                        "size": len(export.body),
                        "sha256": sha256(export.body).hexdigest(),
                    }
        return build_manifest_record(
            tool_version=context.tool_version,
            run_id=context.run_id,
            record_id=record_id,
            index=attempt.index,
            attempt=attempt.attempt,
            query=attempt.query,
            request_parameters=parameters,
            archive_root=root,
            delivery_binding=binding,
            **acceptance_request(parameters, attempt.query, options),
            delivery_checks=checks,
            snapshot_status=status,
            envelope=envelope,
            error=manifest_error,
            aborted=aborted,
            candidate_count=candidate_count,
            trace=trace,
            warnings=warnings,
            started_at=attempt.started_at,
            completed_at=attempt.completed_at,
            deps=context.deps,
        )

    while True:
        exports: list[FrozenExport] = []
        if result:
            envelope, exports = freeze_exports(
                result, options, query=attempt.query, root=root, directory=output_dir
            )
        request = None
        if envelope and (
            envelope.target == "supplementary"
            or (
                envelope.article
                and envelope.quality.has_fulltext
                and not is_pdf_article(envelope.article)
            )
        ):
            request = DeliveryInput(
                envelope, options.render, operation, options.save_source_snapshot
            )
        checks = Checks()
        with TemporaryDirectory(prefix=".staging-", dir=directory) as tmp:
            stage = Path(tmp)
            files, readings, status = _freeze_reading(
                stage,
                directory,
                context,
                request,
                manifest_error,
                checks,
                envelope=envelope,
            )
            _freeze_exports(stage, exports, request, checks)

        record = evaluate(envelope, checks, status, manifest_error)
        if reextracted_from is not None:
            from ..models.schema import EXTRACTION_REVISION

            record = update_delivery(
                record,
                acquired_at=acquired_at,
                reextracted_from=reextracted_from,
                extraction_revision=EXTRACTION_REVISION,
            )
        # A changed target may have changed relative links. Lock the first
        # destination as well and check its latest owner before committing.
        additional = {e.path.resolve() for e in original or () if e.path}
        if archive_source:
            additional.update(retained_targets(root, archive_source[0]))
        with lock_outputs(exports, requested_manifest, additional=additional) as locked:
            if result and result.emit is not None:
                if not result.reextract:
                    archive_source, redirect = select_primary(
                        record, result, options, root, context.deps, original or exports
                    )
                    if redirect != (original is not None):
                        original = exports if redirect else None
                        output_dir = directory / "attempt-output" if redirect else root
                        continue
                result.conflict = output_conflict(
                    record, options, root, context.deps, exports
                )
                if result.conflict:
                    manifest_error = _error_payload(result.conflict)
                    checks.issue(
                        "delivery", "artifact_semantics_mismatch", "output", "conflict"
                    )
                    record = evaluate(envelope, checks, status, manifest_error)
                    archive_source = None
                    requested_manifest = None
                    exports.clear()
            elif archive_source and error:
                archive_source = _archive_after_fetch_failure(
                    options,
                    root,
                    archive_source[0].acceptance.identity.doi,
                    error,
                    context.deps,
                )
            if (
                archive_source
                and not retained_targets(root, archive_source[0]) <= locked
            ):
                continue
            if envelope and (request or manifest_error):
                _record_evidence(
                    files,
                    directory / "diagnostics.json",
                    envelope,
                    checks,
                    manifest_error,
                )
                if request:
                    _require_public(files[directory / "diagnostics.json"])
            specs = []
            stdout = None
            for export in exports:
                if export.path is None:
                    stdout = export.body
                    continue
                if result and result.emit is not None:
                    if export.path in files and files[export.path] != export.body:
                        raise OutputDirectoryError(
                            "Output path is also a required reading artifact"
                        )
                    files[export.path] = export.body
                specs.append(
                    ManifestOutputArtifactSpec(
                        path=str(export.path),
                        kind=export.kind,
                        expected_sha256=sha256(export.body).hexdigest(),
                    )
                )
            specs.extend(artifacts)
            specs.extend(
                spec.model_copy(
                    update={
                        "expected_sha256": sha256(files[Path(spec.path)]).hexdigest()
                    }
                )
                for spec in readings
            )
            reserved = {
                (directory / name).resolve()
                for name in ("manifest.json", "receipt.json", "attempt.json")
            }
            if any(path.resolve() in reserved for path in files):
                raise ManifestTargetConflict("Output path is a reserved delivery file.")
            if requested_manifest and (
                Path(requested_manifest).resolve() in reserved
                or any(
                    path.resolve() == Path(requested_manifest).resolve()
                    for path in files
                )
            ):
                # Preserve the established explicit-output contract. Never let a
                # manifest replace the user's primary Markdown or JSON.
                for export in exports:
                    if (
                        export.path
                        and export.path.resolve() == Path(requested_manifest).resolve()
                    ):
                        ArtifactStore.from_download_dir(root).write_bytes_file(
                            export.path, export.body, overwrite=plan.overwrite
                        )
                        break
                raise ManifestTargetConflict(
                    "--manifest must not overwrite the primary output or saved Markdown."
                )
            record = _commit(
                record,
                context,
                directory,
                files,
                specs,
                archive_source=archive_source,
                requested_manifest=requested_manifest,
            )
            if stdout is not None and result and result.emit:
                result.emit(stdout.decode())
            return record


def _write_cli_receipt(
    record: ManifestRecord,
    delivery_dir: Path,
    *,
    emit: Callable[[str], None] | None = None,
    batch: bool = False,
) -> None:
    path = delivery_dir / "manifest.json"
    write_manifest_record(path, record, overwrite=True)
    receipt_line = (
        json.dumps(receipt_from_record(record, path), ensure_ascii=False) + "\n"
    )
    ArtifactStore.from_download_dir(delivery_dir).write_text_file(
        delivery_dir / "receipt.json", receipt_line
    )
    if not batch:
        from .archive_index import publish_run_index

        publish_run_index(delivery_dir.parent, [record])
    if emit:
        emit(receipt_line)


def _write_single_cli_manifest(
    path: str,
    record: ManifestRecord,
    *,
    overwrite: bool,
) -> None:
    try:
        write_manifest_record(Path(path), record, overwrite=overwrite)
    except FileExistsError as exc:
        raise OutputOverwriteRequired(
            f"single-paper manifest already exists at {path}; use --overwrite after reviewing it"
        ) from exc
    except OSError as exc:
        raise ManifestWriteError(
            f"could not write single-paper manifest {path}: {exc}"
        ) from exc


def acceptance_request(
    parameters: Mapping[str, Any], query: str, options: FetchExecutionOptions
) -> dict[str, Any]:
    strategy = parameters["strategy"]
    return dict(
        expected_doi=expected_doi_from_query(query),
        asset_profile=strategy["asset_profile"],
        requested_outputs=compute_output_modes(options.output_plan),
        require_local_body_assets=strategy["require_local_body_assets"],
        require_full_size_body_assets=strategy["require_full_size_body_assets"],
    )

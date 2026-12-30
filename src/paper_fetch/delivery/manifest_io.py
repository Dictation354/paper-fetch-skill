"""Envelope serialization, output writing, and CLI manifest construction."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import UUID

from ..archive_paths import map_file_fields, stored_path
from ..artifacts import ArtifactStore
from ..delivery.lookup import original_acquisition_time
from ..delivery.receipts import (
    receipt_from_record,
    run_receipt_directory,
    save_reading_artifacts,
)
from ..http import RequestCancelledError
from ..manifest import (
    ManifestArchiveFallback,
    ManifestBuilderDependencies,
    ManifestOutputArtifactSpec,
    ManifestRecord,
    ManifestReextractedFrom,
    build_manifest_record,
)
from ..manifest_writer import write_manifest_record
from ..models.schema import FetchEnvelope
from ..providers.base import ProviderFailure
from ..publication_dates import citation_date
from ..reason_codes import ERROR, OUTPUT_CONFLICT
from ..utils import _extract_year, format_paper_stem, normalize_text
from ..workflow.acceptance import FetchAcceptanceReport
from ..workflow.batch_routing import expected_doi_from_query
from ..workflow.rendering import rewrite_markdown_asset_links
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


@dataclass(frozen=True, slots=True)
class SingleFetchResult:
    """Completed single-paper envelope and written artifact paths."""

    envelope: FetchEnvelope
    output_path: Path | None = None
    saved_markdown_path: Path | None = None
    conflict: FetchOutputConflict | None = None
    output_hashes: Mapping[Path, str] | None = None
    archive_source: tuple[ManifestRecord, Path] | None = None
    preflight: FetchAcceptanceReport | None = None
    acceptance_key: tuple[object, ...] | None = None


def acceptance_key(
    envelope: FetchEnvelope, query: str, parameters: dict[str, Any]
) -> tuple[object, ...] | None:
    article = envelope.article
    if (
        envelope.target != "paper"
        or envelope.supplementary is not None
        or article is None
        or any(asset.path for asset in article.assets)
        or parameters["strategy"]["require_local_body_assets"]
        or parameters["strategy"]["require_full_size_body_assets"]
    ):
        return None
    return (
        query,
        parameters,
        envelope.doi,
        article.doi,
        envelope.source,
        article.metadata.title,
        tuple(envelope.trace),
    )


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


def serialize_envelope(
    envelope: FetchEnvelope,
    *,
    output_format: str,
    markdown_override: str | None = None,
    archive_root: Path | None = None,
) -> str:
    def dump(payload: dict[str, Any]) -> str:
        if archive_root:
            payload = map_file_fields(payload, root=archive_root)
        return json.dumps(payload, ensure_ascii=False, indent=2)

    if output_format == "markdown":
        return (
            markdown_override
            if markdown_override is not None
            else envelope.markdown or ""
        )
    if envelope.target == "supplementary":
        assert envelope.supplementary is not None
        payload = envelope.to_dict()
        payload["status"] = envelope.supplementary.status
        if output_format == "both" and markdown_override is not None:
            payload["markdown"] = markdown_override
        return dump(payload)
    if output_format == "json":
        if envelope.article is None:
            raise ValueError("CLI json output requires the article payload.")
        return dump(envelope.article.to_dict())
    if envelope.article is None:
        raise ValueError("CLI both output requires the article payload.")
    markdown = markdown_override if markdown_override is not None else envelope.markdown
    return dump({"article": envelope.article.to_dict(), "markdown": markdown})


def write_output(
    serialized: str,
    output: str,
    *,
    emit: Callable[[str], object],
    overwrite: bool = True,
    commit_guard: Callable[[], None] | None = None,
) -> None:
    if commit_guard is not None:
        commit_guard()
    if output == "-":
        emit(serialized if serialized.endswith("\n") else serialized + "\n")
        return
    target = Path(output)
    if not target.parent.is_dir():
        # Preserve the legacy failure contract for an absent explicit parent.
        target.write_text(serialized, encoding="utf-8")
        return
    ArtifactStore.from_download_dir(
        target.parent,
        commit_guard=commit_guard,
    ).write_text_file(
        target,
        serialized,
        encoding="utf-8",
        overwrite=overwrite,
    )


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


def _formatted_output_filename(
    envelope: FetchEnvelope,
    *,
    output_format: str,
    fallback_query: str | None = None,
) -> str:
    meta = (
        envelope.article.metadata if envelope.article is not None else envelope.metadata
    )
    authors = list(meta.authors) if meta and meta.authors else None
    year = _extract_year(citation_date(meta.publication_dates if meta else []))
    title = meta.title if meta else None
    doi = envelope.doi or (
        expected_doi_from_query(fallback_query) if fallback_query else None
    )
    normalized_query = normalize_text(fallback_query)
    if not title and not doi and normalized_query:
        query_digest = sha256(normalized_query.encode("utf-8")).hexdigest()[:16]
        title = f"article_{query_digest}"
    stem = format_paper_stem(authors, year, title, doi=doi)
    if envelope.target == "supplementary":
        stem += "_supplementary"
    suffix = {
        "markdown": ".md",
        "json": ".json",
        "both": ".both.json",
    }[output_format]
    return f"{stem}{suffix}"


def _same_output_path(left: Path | None, right: Path) -> bool:
    return left is not None and left.resolve(strict=False) == right.resolve(
        strict=False
    )


def save_formatted_output_copy(
    envelope: FetchEnvelope,
    *,
    target: Path,
    output_format: str,
    archive_root: Path | None = None,
    overwrite: bool = True,
    commit_guard: Callable[[], None] | None = None,
    write_text: Callable[..., Path] | None = None,
) -> Path:
    markdown_override = (
        rewrite_markdown_asset_links(
            envelope.markdown or "",
            envelope,
            target_path=target,
            archive_root=archive_root,
        )
        if output_format in {"markdown", "both"}
        else None
    )
    serialized = serialize_envelope(
        envelope,
        output_format=output_format,
        markdown_override=markdown_override,
        archive_root=archive_root,
    )
    writer = (
        write_text
        or ArtifactStore.from_download_dir(
            target.parent,
            commit_guard=commit_guard,
        ).write_text_file
    )
    return writer(
        target,
        serialized,
        encoding="utf-8",
        overwrite=overwrite,
        commit_guard=commit_guard,
    )


def _error_payload(error: Exception) -> dict[str, Any]:
    if isinstance(error, FetchOutputConflict):
        return {"status": OUTPUT_CONFLICT, "reason": str(error), "stage": "writing"}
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
        return {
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
    return {"status": ERROR, "reason": str(error)}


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


def _manifest_request_parameters(
    options: FetchExecutionOptions,
    *,
    output_dir: Path,
) -> dict[str, Any]:
    """Return the CLI request semantics covered by the shared fingerprint."""

    strategy = options.strategy
    return {
        "target": options.target,
        "supplementary_operation": (
            None
            if options.target == "paper" and options.asset_profile == "none"
            else "index"
            if options.artifact_mode == "none" or options.asset_profile == "none"
            else "download"
        ),
        "save_source_snapshot": options.save_source_snapshot,
        "strategy": {
            "allow_metadata_only_fallback": strategy.allow_metadata_only_fallback,
            "asset_profile": strategy.asset_profile,
            "require_local_body_assets": strategy.require_local_body_assets,
            "require_full_size_body_assets": strategy.require_full_size_body_assets,
        },
        "render": {
            "include_refs": options.include_refs,
            "max_tokens": options.max_tokens,
        },
    }


def delivery_binding(
    options: FetchExecutionOptions,
    output_dir: Path,
    *,
    source: ManifestRecord | None = None,
) -> dict[str, Any]:
    plan = options.output_plan
    output = {}
    if source and "legacy_root" in source.delivery_binding:
        output["legacy_root"] = source.delivery_binding["legacy_root"]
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


def _manifest_output_artifacts(
    options: FetchExecutionOptions,
    result: SingleFetchResult,
) -> tuple[ManifestOutputArtifactSpec, ...]:
    artifacts: list[ManifestOutputArtifactSpec] = []
    hashes = result.output_hashes or {}
    if result.output_path is not None:
        artifacts.append(
            ManifestOutputArtifactSpec(
                path=str(result.output_path),
                kind={
                    "markdown": "primary_markdown",
                    "json": "primary_json",
                    "both": "primary_both",
                }[options.output_plan.output_format],
                expected_sha256=hashes.get(result.output_path),
            )
        )
    if result.saved_markdown_path is not None:
        artifacts.append(
            ManifestOutputArtifactSpec(
                path=str(result.saved_markdown_path),
                kind="saved_markdown",
                expected_sha256=hashes.get(result.saved_markdown_path),
            )
        )
    return tuple(artifacts) + _diagnostic_specs(result.envelope.diagnostic_artifacts)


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
        archive_source = result.archive_source
        envelope = result.envelope
        manifest_error = _error_payload(result.conflict) if result.conflict else None
        warnings: Sequence[str] | None = None
        trace = None
        candidate_count = 0
        artifacts = _manifest_output_artifacts(options, result)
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
        artifacts += tuple(
            ManifestOutputArtifactSpec(path=str(path), kind="local_asset")
            for path in local_paths
            if path
        )
    else:
        envelope = None
        if error_payload is not None:
            manifest_error = dict(error_payload)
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

    delivery_dir = run_receipt_directory(context.output_dir, context.run_id) / str(
        attempt.index
    )
    artifacts = (
        *artifacts,
        *save_reading_artifacts(
            delivery_dir,
            envelope=envelope,
            error=manifest_error,
            artifact_mode=options.artifact_mode,
            asset_profile=options.asset_profile,
            output_dir=context.output_dir,
        ),
    )

    if (
        envelope is not None
        and options.save_source_snapshot
        and (bundle := getattr(envelope, "_source_snapshot", None))
    ):
        from .source_snapshot import save_source_snapshot

        artifacts += save_source_snapshot(
            delivery_dir, context.output_dir, bundle, envelope
        )
    parameters = _manifest_request_parameters(options, output_dir=context.output_dir)
    preflight = None
    if (
        result
        and result.preflight is not None
        and result.acceptance_key is not None
        and not result.conflict
        and result.acceptance_key
        == acceptance_key(result.envelope, attempt.query, parameters)
    ):
        preflight = result.preflight
    record = build_manifest_record(
        tool_version=context.tool_version,
        run_id=context.run_id,
        record_id=attempt.record_id,
        index=attempt.index,
        attempt=attempt.attempt,
        query=attempt.query,
        request_parameters=parameters,
        archive_root=context.output_dir,
        delivery_binding=delivery_binding(options, context.output_dir),
        **acceptance_request(parameters, attempt.query, options),
        preflight=preflight,
        envelope=envelope,
        error=manifest_error,
        aborted=aborted,
        candidate_count=candidate_count,
        output_artifacts=artifacts,
        trace=trace,
        warnings=warnings,
        started_at=attempt.started_at,
        completed_at=attempt.completed_at,
        deps=context.deps,
    )
    if reextracted_from is not None:
        from ..models.schema import EXTRACTION_REVISION

        record = record.model_copy(
            update={
                "acquired_at": acquired_at,
                "reextracted_from": reextracted_from,
                "extraction_revision": EXTRACTION_REVISION,
            }
        )
    if archive_source is not None:
        source, source_manifest = archive_source
        attempt_manifest = delivery_dir / "attempt.json"
        write_manifest_record(attempt_manifest, record)
        record = record.model_copy(
            update={
                "record_status": source.record_status,
                "delivery_binding": delivery_binding(
                    options, context.output_dir, source=source
                ),
                "acceptance": source.acceptance,
                "acquired_at": source.acquired_at,
                "extraction_revision": source.extraction_revision,
                "trace": source.trace,
                "warnings": source.warnings,
                "error": None,
                "output_artifacts": source.output_artifacts,
                "archive_fallback": ManifestArchiveFallback(
                    source_manifest_path=stored_path(
                        context.output_dir, source_manifest
                    )[0],
                    source_run_id=source.run_id,
                    source_record_id=source.record_id,
                    acquired_at=original_acquisition_time(source),
                    attempt_manifest_path=stored_path(
                        context.output_dir, attempt_manifest
                    )[0],
                    attempt_content_kind=record.acceptance.content.status,
                    attempt_overall=record.acceptance.overall,
                    attempt_error=record.error,
                ),
            }
        )
    if requested_manifest:
        exported = record
        if Path(requested_manifest).absolute().parent != context.output_dir.absolute():
            path, scope = stored_path(context.output_dir, requested_manifest)
            location = (
                {"manifest_path": path}
                if scope == "archive"
                else {"output_dir": str(context.output_dir.absolute())}
            )
            exported = record.model_copy(
                update={"delivery_binding": {**record.delivery_binding, **location}}
            )
        _write_single_cli_manifest(
            requested_manifest,
            exported,
            overwrite=plan.overwrite,
        )
    _write_cli_receipt(
        record,
        delivery_dir,
        emit=None
        if plan.output_is_explicit and plan.output == "-"
        else context.emit_receipt,
        batch=context.batch,
    )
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


def _validate_single_manifest_target(path: str, result: SingleFetchResult) -> None:
    manifest_target = Path(path).resolve(strict=False)
    output_targets = {
        candidate.resolve(strict=False)
        for candidate in (result.output_path, result.saved_markdown_path)
        if candidate is not None
    }
    if manifest_target in output_targets:
        raise ManifestTargetConflict(
            "--manifest must not overwrite the primary output or saved Markdown."
        )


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

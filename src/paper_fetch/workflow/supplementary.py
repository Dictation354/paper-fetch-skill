"""Independent supplementary task using the normal resolution and provider routing."""

from __future__ import annotations

from ..failure import FailureDiagnostics
from ..models.builders import build_metadata
from ..models.schema import FetchEnvelope
from ..providers.base import ProviderFailure
from ..reason_codes import NOT_SUPPORTED
from ..tracing import (
    merge_trace,
    resolve_event,
    trace_event,
)
from .acceptance.source_audit import audit_supplementary
from .fulltext import _ranked_fulltext_provider_candidates
from .metadata import fetch_metadata_for_resolved_query
from .resolution import resolve_query_with_session_cache
from .types import PaperFetchFailure


def render_supplementary_index(
    result,
    *,
    target_path=None,
    archive_root=None,
    spans: list[tuple[int, int, int]] | None = None,
) -> str:
    """Record each inventory row's exact character range including its newline."""
    from .rendering import relative_asset_link

    lines = []
    offset = 0
    for source_order, asset in enumerate(result.assets):
        name = str(
            asset.get("heading")
            or asset.get("filename_hint")
            or "Supplementary Material"
        )
        name = name.replace("\n", " ").replace("[", "\\[").replace("]", "\\]")
        url = (
            asset.get("download_url")
            or asset.get("original_url")
            or asset.get("url")
            or asset.get("link")
            or asset.get("source_url")
        )
        line = f"- [{name}](<{url}>)" if url else f"- {name}"
        if asset.get("path"):
            local = (
                relative_asset_link(
                    asset["path"], target_path=target_path, archive_root=archive_root
                )
                if target_path
                else asset["path"]
            )
            if local:
                line += f" — [local](<{local}>)"
        line += "\n"
        lines.append(line)
        if spans is not None:
            spans.append((source_order, offset, offset + len(line)))
            offset += len(line)
    # A file named by its publisher without a target is not a downloadable object.
    for failure in result.discovery_failures:
        if failure.get("reason") == "unsupported_media" and failure.get(
            "filename_hint"
        ):
            label = " — ".join(
                filter(None, (failure["filename_hint"], failure.get("caption")))
            )
            label = label.replace("\n", " ").replace("[", "\\[").replace("]", "\\]")
            lines.append(f"- {label} (unsupported_media)\n")
    return "".join(lines)


def fetch_supplementary(query, *, strategy, context, modes):
    context.report_progress("stage", stage="identity")
    resolved = resolve_query_with_session_cache(query, context=context)
    resolution_event = resolve_event(
        resolved.query_kind, duration_ms=getattr(resolved, "duration_ms", None)
    )
    if resolved.candidates and not resolved.doi:
        raise PaperFetchFailure(
            "ambiguous",
            "Query resolution is ambiguous; choose one DOI.",
            candidates=resolved.candidates,
        )
    try:
        if (access_failure := getattr(resolved, "access_failure", None)) is not None:
            raise access_failure
        clients = context.get_clients()
        metadata, selected, metadata_trail = fetch_metadata_for_resolved_query(
            resolved,
            strategy=strategy,
            context=context,
        )
    except (ProviderFailure, PaperFetchFailure) as exc:
        error = (
            PaperFetchFailure.from_provider_failure(exc)
            if isinstance(exc, ProviderFailure)
            else exc
        )
        raise PaperFetchFailure(
            error.status,
            error.reason,
            doi=error.doi or resolved.doi,
            candidates=error.candidates,
            warnings=error.warnings,
            trace=merge_trace([resolution_event], error.trace),
            retry_after_seconds=error.retry_after_seconds,
            missing_env=error.missing_env,
            diagnostics=error.diagnostics.with_updates(
                provider=error.diagnostics.provider or resolved.provider_hint,
                stage=error.diagnostics.stage or "supplementary",
                retryable=False
                if error.status == NOT_SUPPORTED
                else error.diagnostics.retryable,
            ),
        ) from exc
    doi = str(metadata.get("doi") or resolved.doi or metadata.get("arxiv_id") or "")
    trace = merge_trace([resolution_event], metadata_trail)
    last_failure = None

    def failure(exc=None, *, provider=None):
        diagnostics = exc.diagnostics if exc is not None else FailureDiagnostics()
        return PaperFetchFailure(
            exc.code if exc is not None else NOT_SUPPORTED,
            exc.message
            if exc is not None
            else "This source does not support supplementary retrieval.",
            doi=doi or None,
            trace=trace,
            warnings=getattr(exc, "warnings", None),
            missing_env=getattr(exc, "missing_env", None),
            retry_after_seconds=getattr(exc, "retry_after_seconds", None),
            diagnostics=diagnostics.with_updates(
                provider=diagnostics.provider or provider,
                stage=diagnostics.stage or "supplementary",
                retryable=False
                if exc is None or exc.code == NOT_SUPPORTED
                else diagnostics.retryable,
            ),
        )

    for candidate in _ranked_fulltext_provider_candidates(
        resolved=resolved,
        metadata=metadata,
        selected_provider=selected,
        strategy=strategy,
    ):
        context.raise_if_cancelled()
        context.report_progress("stage", stage="fetching")
        name = candidate.provider
        client = clients.get(name)
        if client is None:
            continue
        try:
            output_dir = (
                context.artifact_store.asset_download_dir
                if strategy.asset_profile != "none"
                else None
            )
            result, acquisition = client.fetch_supplementary(
                doi,
                metadata,
                output_dir,
                context=context,
            )
        except ProviderFailure as exc:
            trace = merge_trace(
                trace,
                [
                    trace_event(
                        "supplementary",
                        name,
                        "fail",
                        code=exc.code,
                        message=exc.message,
                        provider=name,
                        route=exc.diagnostics.route,
                    )
                ],
                exc.trace,
            )
            if exc.code != NOT_SUPPORTED:
                raise failure(exc, provider=name) from exc
            last_failure = name, exc
            continue
        result.source_evidence = audit_supplementary(result, name)
        trace.append(trace_event("supplementary", name, "success", code=result.status))
        return FetchEnvelope(
            doi=doi or None,
            source=name,
            target="supplementary",
            supplementary=result,
            metadata=build_metadata(metadata),
            acquisition=acquisition,
            markdown=render_supplementary_index(result)
            if "markdown" in modes
            else None,
            trace=trace,
        )
    if last_failure:
        name, provider_error = last_failure
        raise failure(provider_error, provider=name)
    raise failure(provider=selected or resolved.provider_hint)

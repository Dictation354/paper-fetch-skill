"""Full-text stage orchestrating providers and metadata fallback."""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from ..artifacts import ArtifactStore
from ..failure import FailureDiagnostics
from ..http import RequestFailure
from ..logging_utils import emit_structured_log
from ..models.builders import metadata_only_article
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..models.schema import ArticleModel, AssetProfile
from ..pdf_file import PdfFile
from ..provider_catalog import (
    acquisition_for_provider_route,
    default_asset_profile_for_provider,
    is_official_provider,
    provider_emits_html_managed_marker,
    provider_managed_abstract_only_names,
)
from ..providers._registry import provider_bundle
from ..providers.base import (
    ProviderFailure,
    ProviderFetchResult,
    map_request_failure,
    restricted_provider_result,
)
from ..providers.protocols import FulltextProvider
from ..publisher_identity import (
    ProviderIdentityCandidate,
    normalize_doi,
    validate_extracted_identity,
)
from ..quality.access_boundary import (
    CONFIRMED_PAYWALL,
    confirmed_paywall,
)
from ..reason_codes import (
    ABSTRACT_ONLY,
    ERROR,
    FULLTEXT,
    IDENTITY_MISMATCH,
    METADATA_ONLY,
    NO_ACCESS,
    NO_RESULT,
    NOT_CONFIGURED,
    PDF_FALLBACK,
    RATE_LIMITED,
)
from ..runtime import RuntimeContext
from ..tracing import (
    TraceEvent,
    acquisition_fallback_used,
    extend_trace,
    fallback_event,
    fulltext_event,
    merge_trace,
    metadata_event,
    resolve_event,
    route_event,
)
from ..utils import (
    extend_unique,
    safe_text,
)
from .metadata import fetch_metadata_for_resolved_query, metadata_from_resolution
from .rendering import finalize_article
from .resolution import resolve_query_with_session_cache
from .routing import (
    build_official_provider_candidate_evidence,
    provider_allowed,
)
from .shared import events_for_failure
from .types import FetchStrategy, PaperFetchFailure

logger = logging.getLogger("paper_fetch.service")


def build_metadata_only_result(
    metadata: Mapping[str, Any],
    *,
    resolved,
    warnings: list[str] | None = None,
    events: list[TraceEvent] | None = None,
    trace: list[TraceEvent] | None = None,
) -> ArticleModel:
    effective_trace = merge_trace(events, trace)
    article = metadata_only_article(
        source="crossref_meta",
        metadata=metadata,
        doi=normalize_doi(safe_text(metadata.get("doi") or resolved.doi)) or None,
        warnings=list(warnings or []),
        trace=effective_trace,
    )
    article.acquisition = acquisition_for_provider_route(
        "crossref",
        "metadata",
        fallback_used=acquisition_fallback_used(effective_trace),
    )
    return article


def _apply_article_acquisition(
    article: ArticleModel,
    *,
    provider_name: str,
    content: object | None,
    trace: Sequence[TraceEvent],
    events: Sequence[TraceEvent],
) -> None:
    route_name = safe_text(getattr(content, "route_name", "")) or None
    acquisition = acquisition_for_provider_route(
        provider_name,
        route_name,
        fallback_used=acquisition_fallback_used([*(trace), *(events)]),
    )

    if (
        acquisition is not None
        or safe_text(getattr(content, "route_kind", "")) != PDF_FALLBACK
    ):
        article.acquisition = acquisition
        if acquisition:
            article.route_kind = acquisition.representation


@dataclass
class _ProviderAttemptOutputs:
    warnings: list[str] = field(default_factory=list)
    events: list[TraceEvent] = field(default_factory=list)
    trace: list[TraceEvent] = field(default_factory=list)
    failures: list[ProviderFailure] = field(default_factory=list)


def _try_official_provider(
    *,
    doi: str | None,
    metadata: Mapping[str, Any],
    provider_name: str,
    strategy: FetchStrategy,
    artifact_store: ArtifactStore,
    context: RuntimeContext,
    outputs: _ProviderAttemptOutputs,
) -> ArticleModel | None:
    events = outputs.events
    if not doi:
        return None

    provider_client = context.get_clients().get(provider_name)
    if not isinstance(provider_client, FulltextProvider):
        return None
    resolved_asset_profile = (
        strategy.asset_profile or default_asset_profile_for_provider(provider_name)
    )

    extend_trace(events, [fulltext_event(provider_name, "attempt")])
    attempt_started_at = time.monotonic()
    emit_structured_log(
        logger,
        logging.DEBUG,
        "official_provider_attempt",
        provider=provider_name,
        url=safe_text(metadata.get("landing_page_url")) or None,
        status="attempt",
        elapsed_ms=0.0,
        attempt=1,
    )
    try:
        snapshot_metadata = None
        if context.retain_source_snapshot:
            from ..source_snapshot import source_metadata

            snapshot_metadata = source_metadata(metadata)
            context.viewer_pages.clear()
        provider_result = provider_client.fetch_result(
            doi,
            metadata,
            artifact_store.asset_download_dir,
            artifact_store=artifact_store,
            asset_profile=resolved_asset_profile,
            context=context,
        )
        _validate_provider_result(
            provider_result, provider_name, doi, metadata, strategy
        )
        _save_provider_result(
            provider_result,
            provider_name,
            doi,
            metadata,
            artifact_store,
            resolved_asset_profile,
            outputs,
        )
        article = _choose_provider_content(
            provider_result, provider_name, strategy, attempt_started_at, outputs
        )
        if (
            snapshot_metadata is not None
            and article is not None
            and article.quality.has_fulltext
            and provider_result.content is not None
        ):
            from ..source_snapshot import SourceSnapshotBundle
            from .acceptance.source_coverage import bind_snapshot

            snapshot = SourceSnapshotBundle.capture(
                provider_name,
                doi,
                snapshot_metadata,
                provider_result.content,
                viewer_pages=context.viewer_pages,
            ).with_recovered_images(provider_result.artifacts.assets)
            bind_snapshot(
                provider_result.content,
                snapshot,
                target=article,
                evidence=article.source_evidence,
            )
    except (ProviderFailure, RequestFailure) as error:
        article = _handle_provider_failure(
            error,
            provider_name,
            doi,
            metadata,
            strategy,
            artifact_store,
            attempt_started_at,
            outputs,
        )
    if article is None:
        return None
    events.append(route_event(f"provider_candidate_{provider_name}_accepted"))
    return finalize_article(
        article, warnings=outputs.warnings, trace=merge_trace(events, outputs.trace)
    )


def _validate_provider_result(
    provider_result: ProviderFetchResult,
    provider_name: str,
    doi: str,
    metadata: Mapping[str, Any],
    strategy: FetchStrategy,
) -> None:
    if any(event.code == CONFIRMED_PAYWALL for event in provider_result.article.trace):
        if not strategy.allow_metadata_only_fallback:
            raise PaperFetchFailure(
                NO_ACCESS,
                "The publisher restricts this article and metadata-only fallback is disabled.",
                trace=provider_result.article.trace,
                warnings=provider_result.warnings,
                doi=doi,
                diagnostics=FailureDiagnostics(
                    provider=provider_name,
                    retryable=False,
                    details=dict(provider_result.content.diagnostics)
                    if provider_result.content is not None
                    else {},
                ),
            )
    observed_article = provider_result.article
    identity = validate_extracted_identity(
        {"doi": doi, "title": metadata.get("title")},
        None,
        {
            "doi": observed_article.doi,
            "title": observed_article.metadata.title,
        },
    )
    if identity.mismatch:
        raise ProviderFailure(
            IDENTITY_MISMATCH,
            identity.reason or "Provider article identity mismatch.",
            diagnostics=FailureDiagnostics(
                provider=provider_name,
                route=safe_text(getattr(provider_result.content, "route_kind", ""))
                or None,
                details={"identity": identity.to_dict()},
            ),
        )
    if provider_result.content is not None:
        diagnostics = dict(provider_result.content.diagnostics)
        if isinstance(extraction := diagnostics.get("extraction"), Mapping):
            # These are already bound to the article. Keep the diagnostic facts only.
            diagnostics["extraction"] = {
                k: v
                for k, v in extraction.items()
                if k
                not in {
                    "abstract_sections",
                    "body_sections",
                    "references",
                    "assets",
                    "markdown_text",
                }
            }
        observed_article.diagnostics = {
            **diagnostics,
            **{
                key: value
                for key, value in observed_article.diagnostics.items()
                if key
                in {
                    "object_index",
                    "image_discovery_complete",
                    "image_source_url",
                    "image_provider",
                    "attached_supplementary",
                }
            },
        }


def _save_provider_result(
    provider_result: ProviderFetchResult,
    provider_name: str,
    doi: str,
    metadata: Mapping[str, Any],
    artifact_store: ArtifactStore,
    resolved_asset_profile: AssetProfile,
    outputs: _ProviderAttemptOutputs,
) -> None:
    warnings, events, workflow_trace = outputs.warnings, outputs.events, outputs.trace
    extend_trace(workflow_trace, provider_result.trace)
    extend_unique(warnings, provider_result.warnings)
    download_warnings, download_trail = artifact_store.save_provider_payload(
        provider_result.provider or provider_name,
        content=provider_result.content,
        doi=doi,
        metadata=metadata,
    )
    extend_unique(warnings, download_warnings)
    extend_trace(events, download_trail)
    html_download_warnings, html_download_trail = (
        artifact_store.save_provider_html_payload(
            provider_result.provider or provider_name,
            content=provider_result.content,
            doi=doi,
            metadata=metadata,
        )
    )
    extend_unique(warnings, html_download_warnings)
    extend_trace(events, html_download_trail)
    artifact_store.apply_provider_artifacts(
        provider_name=provider_name,
        artifacts=provider_result.artifacts,
        asset_profile=resolved_asset_profile,
        warnings=warnings,
        events=events,
    )
    article = provider_result.article
    _apply_article_acquisition(
        article,
        provider_name=provider_result.provider or provider_name,
        content=provider_result.content,
        trace=workflow_trace,
        events=events,
    )
    artifact_store.audit_article_assets(
        article,
        asset_profile=resolved_asset_profile,
        asset_failures=provider_result.artifacts.asset_failures,
        archive_enabled=(
            artifact_store.asset_download_dir is not None
            and provider_result.artifacts.allow_related_assets
            and not provider_result.artifacts.text_only
        ),
    )
    if provider_result.content and article.route_kind in {"html", "xml"}:
        from .acceptance.source_audit import verify_article_sources

        verify_article_sources(provider_result.content, article)
    extend_trace(events, article.trace)


def _choose_provider_content(
    provider_result: ProviderFetchResult,
    provider_name: str,
    strategy: FetchStrategy,
    attempt_started_at: float,
    outputs: _ProviderAttemptOutputs,
) -> ArticleModel | None:
    warnings, events = outputs.warnings, outputs.events
    article = provider_result.article
    if any(event.code == CONFIRMED_PAYWALL for event in article.trace):
        return article
    elapsed_ms = round((time.monotonic() - attempt_started_at) * 1000, 3)
    if article.quality.content_kind == FULLTEXT:
        emit_structured_log(
            logger,
            logging.DEBUG,
            "official_provider_result",
            provider=provider_name,
            url=provider_result.content.source_url
            if provider_result.content is not None
            else None,
            status="success",
            elapsed_ms=elapsed_ms,
            attempt=1,
        )
        extend_trace(
            events,
            [fulltext_event(provider_name, "article_ok", duration_ms=elapsed_ms)],
        )
        return article
    if QUALITY_FLAG_RETAINED_SOURCE_SECTIONS in article.quality.flags:
        if strategy.allow_metadata_only_fallback:
            return article
        return None
    if article.quality.content_kind == ABSTRACT_ONLY:
        emit_structured_log(
            logger,
            logging.DEBUG,
            "official_provider_result",
            provider=provider_name,
            url=provider_result.content.source_url
            if provider_result.content is not None
            else None,
            status=ABSTRACT_ONLY,
            elapsed_ms=elapsed_ms,
            attempt=1,
        )
        extend_trace(
            events,
            [fulltext_event(provider_name, ABSTRACT_ONLY, duration_ms=elapsed_ms)],
        )
        if provider_name in provider_managed_abstract_only_names():
            warnings.append(
                "Official full text only contained abstract-level content; returning abstract-only provider result."
            )
            return article
        warnings.append(
            "Official full text only contained abstract-level content; continuing to metadata-only fallback."
        )
    else:
        content = provider_result.content
        route = safe_text(getattr(content, "route_kind", "")).lower()
        body = content.body_source if content is not None else b""
        if isinstance(body, PdfFile):
            body = body.prefix(5)
        if (
            route == PDF_FALLBACK
            and isinstance(body, (bytes, bytearray))
            and bytes(body).startswith(b"%PDF-")
        ):
            warnings.append(
                "Official provider downloaded a PDF, but Markdown full text was not available; returning PDF-only provider result."
            )
            emit_structured_log(
                logger,
                logging.DEBUG,
                "official_provider_result",
                provider=provider_name,
                url=provider_result.content.source_url
                if provider_result.content is not None
                else None,
                status="pdf_only",
                elapsed_ms=elapsed_ms,
                attempt=1,
            )
            extend_trace(
                events,
                [
                    fulltext_event(
                        provider_name,
                        "ok",
                        route=PDF_FALLBACK,
                        duration_ms=elapsed_ms,
                    )
                ],
            )
            return article
        emit_structured_log(
            logger,
            logging.DEBUG,
            "official_provider_result",
            provider=provider_name,
            url=provider_result.content.source_url
            if provider_result.content is not None
            else None,
            status="not_usable",
            elapsed_ms=elapsed_ms,
            attempt=1,
        )
        extend_trace(
            events,
            [fulltext_event(provider_name, "not_usable", duration_ms=elapsed_ms)],
        )
    extend_unique(warnings, article.quality.warnings)
    return None


def _handle_provider_failure(
    error: ProviderFailure | RequestFailure,
    provider_name: str,
    doi: str,
    metadata: Mapping[str, Any],
    strategy: FetchStrategy,
    artifact_store: ArtifactStore,
    attempt_started_at: float,
    outputs: _ProviderAttemptOutputs,
) -> ArticleModel | None:
    warnings, events, workflow_trace = outputs.warnings, outputs.events, outputs.trace
    exc = (
        map_request_failure(error, provider=provider_name, stage="fulltext")
        if isinstance(error, RequestFailure)
        else error
    )
    if exc.diagnostics.error_category and not exc.diagnostics.stage:
        exc = exc.with_updates(
            provider=exc.diagnostics.provider or provider_name, stage="fulltext"
        )
    bundle = provider_bundle(provider_name)
    if bundle.propagate_failure and bundle.propagate_failure(exc):
        raise PaperFetchFailure.from_provider_failure(exc, doi=doi) from error
    if (
        bundle.terminal_error_category
        and exc.diagnostics.error_category == bundle.terminal_error_category
    ):
        raise PaperFetchFailure.from_provider_failure(
            exc.with_updates(
                trace=merge_trace(events, workflow_trace, exc.trace),
                warnings=[*warnings, *exc.warnings],
            ),
            doi=doi,
        ) from error
    if confirmed_paywall(exc):
        result = restricted_provider_result(
            provider_name, {**metadata, "doi": doi}, exc
        )
        if not strategy.allow_metadata_only_fallback:
            raise PaperFetchFailure.from_provider_failure(
                exc.with_updates(
                    trace=merge_trace(events, workflow_trace, result.article.trace)
                ),
                doi=doi,
            ) from error
        artifact_store.save_provider_html_payload(
            provider_name, content=result.content, doi=doi, metadata=metadata
        )
        extend_unique(warnings, result.warnings)
        extend_trace(events, result.article.trace)
        extend_trace(workflow_trace, result.trace)
        return result.article
    outputs.failures.append(exc)
    extend_unique(warnings, exc.warnings)
    extend_trace(events, exc.trace)
    emit_structured_log(
        logger,
        logging.DEBUG,
        "official_provider_result",
        provider=provider_name,
        url=safe_text(metadata.get("landing_page_url")) or None,
        status=exc.code,
        elapsed_ms=round((time.monotonic() - attempt_started_at) * 1000, 3),
        attempt=1,
    )
    warnings.append(exc.message)
    extend_trace(events, [events_for_failure("fulltext", provider_name, exc)])
    return None


def _ranked_fulltext_provider_candidates(
    *,
    resolved: object,
    metadata: Mapping[str, Any],
    selected_provider: str | None,
    strategy: FetchStrategy,
) -> list[ProviderIdentityCandidate]:
    """Return deduplicated, evidence-ranked official full-text candidates."""

    evidence = build_official_provider_candidate_evidence(
        resolved,
        routing_metadata=metadata,
        strategy=strategy,
    )
    if (
        selected_provider
        and is_official_provider(selected_provider)
        and provider_allowed(selected_provider, strategy)
    ):
        strength = "weak"
        for index, candidate in enumerate(evidence):
            if candidate.provider == selected_provider:
                strength = evidence.pop(index).strength
                break
        evidence.insert(
            0,
            ProviderIdentityCandidate(selected_provider, "metadata_selected", strength),
        )
    return evidence


def _primary_provider_failure(
    failures: Sequence[ProviderFailure],
) -> ProviderFailure | None:
    if not failures:
        return None
    priority = {
        NO_ACCESS: 50,
        RATE_LIMITED: 40,
        IDENTITY_MISMATCH: 30,
        NOT_CONFIGURED: 20,
        ERROR: 10,
    }
    return max(
        enumerate(failures),
        key=lambda item: (priority.get(item[1].code, 0), item[0]),
    )[1]


def _fallback_to_metadata_only(
    *,
    metadata: Mapping[str, Any],
    resolved,
    strategy: FetchStrategy,
    warnings: list[str],
    events: list[TraceEvent],
    trace: list[TraceEvent] | None = None,
    provider_failure: ProviderFailure | None = None,
) -> ArticleModel:
    if not metadata:
        raise PaperFetchFailure(
            ERROR, "Unable to resolve metadata or full text for the requested paper."
        )
    if not strategy.allow_metadata_only_fallback:
        if provider_failure is not None:
            raise PaperFetchFailure.from_provider_failure(
                provider_failure.with_updates(trace=merge_trace(events, trace))
            )
        raise PaperFetchFailure(
            ERROR, "Full text was not available and metadata-only fallback is disabled."
        )
    if metadata_event("resolution_only") in events and not safe_text(resolved.title):
        raise PaperFetchFailure(
            NO_RESULT,
            "Full text was unavailable and no source confirmed the paper's bibliographic identity.",
            warnings=warnings,
            trace=merge_trace(events, trace),
            diagnostics=FailureDiagnostics(
                stage="identity", error_category="bibliographic_identity_unverified"
            ),
        )
    warnings.append(
        "Full text was not available; returning metadata and abstract only."
    )
    extend_trace(events, [fallback_event(METADATA_ONLY)])
    return build_metadata_only_result(
        metadata,
        resolved=resolved,
        warnings=warnings,
        events=events,
        trace=trace,
    )


def fetch_article(
    query: str,
    *,
    strategy: FetchStrategy,
    context: RuntimeContext,
) -> ArticleModel:
    runtime = context
    assert runtime.env is not None
    assert runtime.transport is not None
    assert runtime.artifact_store is not None
    runtime.raise_if_cancelled()
    runtime.report_progress("stage", stage="identity")
    resolved = resolve_query_with_session_cache(query, context=runtime)
    events: list[TraceEvent] = [
        resolve_event(
            resolved.query_kind, duration_ms=getattr(resolved, "duration_ms", None)
        )
    ]
    if resolved.doi:
        events.append(resolve_event("doi_selected"))
    if resolved.candidates and not resolved.doi:
        raise PaperFetchFailure(
            "ambiguous",
            "Query resolution is ambiguous; choose one of the DOI candidates.",
            candidates=resolved.candidates,
        )
    if (access_failure := getattr(resolved, "access_failure", None)) is not None:
        if not strategy.allow_metadata_only_fallback:
            raise PaperFetchFailure.from_provider_failure(
                access_failure
            ) from access_failure
        provider = access_failure.diagnostics.provider or resolved.provider_hint
        assert provider is not None
        metadata = metadata_from_resolution(resolved)
        result = restricted_provider_result(provider, metadata, access_failure)
        runtime.artifact_store.save_provider_html_payload(
            provider, content=result.content, doi=resolved.doi, metadata=metadata
        )
        return finalize_article(
            result.article,
            warnings=result.warnings,
            trace=merge_trace(events, result.article.trace),
        )

    runtime.raise_if_cancelled()
    runtime.report_progress("stage", stage="fetching")
    metadata, provider_name, metadata_trail = fetch_metadata_for_resolved_query(
        resolved,
        strategy=strategy,
        context=runtime,
    )
    extend_trace(events, metadata_trail)

    doi = normalize_doi(safe_text(metadata.get("doi") or resolved.doi)) or None
    warnings: list[str] = []
    trace: list[TraceEvent] = []

    provider_failures: list[ProviderFailure] = []
    provider_candidates = _ranked_fulltext_provider_candidates(
        resolved=resolved,
        metadata=metadata,
        selected_provider=provider_name,
        strategy=strategy,
    )
    for rank, candidate in enumerate(
        provider_candidates,
        start=1,
    ):
        provider_name = candidate.provider
        events.append(
            route_event(
                f"provider_candidate_{provider_name}_{candidate.signal}_rank_{rank}"
            )
        )
        events.append(
            route_event(
                f"provider_candidate_{provider_name}_identity_{candidate.strength}"
            )
        )
        attempt_outputs = _ProviderAttemptOutputs(
            warnings=warnings,
            events=events,
            trace=trace,
        )
        article = _try_official_provider(
            doi=doi,
            metadata=metadata,
            provider_name=provider_name,
            strategy=strategy,
            artifact_store=runtime.artifact_store,
            context=runtime,
            outputs=attempt_outputs,
        )
        provider_failures.extend(attempt_outputs.failures)
        if article is not None:
            return article
        events.append(route_event(f"provider_candidate_{provider_name}_rejected"))
        if candidate.strength == "strong" and any(
            failure.code == NO_ACCESS for failure in attempt_outputs.failures
        ):
            events.append(
                route_event(f"provider_candidate_{provider_name}_access_boundary_stop")
            )
            break
        if any(failure.code == NO_ACCESS for failure in attempt_outputs.failures):
            events.append(
                route_event(
                    f"provider_candidate_{provider_name}_access_boundary_weak_continue"
                )
            )

    if provider_emits_html_managed_marker(provider_name):
        extend_trace(
            events,
            [fallback_event(f"{provider_name}_html_managed_by_provider")],
        )

    return _fallback_to_metadata_only(
        metadata=metadata,
        resolved=resolved,
        strategy=strategy,
        warnings=warnings,
        events=events,
        trace=trace,
        provider_failure=_primary_provider_failure(provider_failures),
    )

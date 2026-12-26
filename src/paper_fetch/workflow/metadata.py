"""Metadata fetching and merge stage."""

from __future__ import annotations

from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from contextvars import copy_context
from dataclasses import replace
from time import perf_counter
from typing import Any, cast

from ..http import PDF_MIME_TYPE, RequestFailure
from ..metadata.types import ProviderMetadata, merge_primary_secondary_metadata
from ..provider_catalog import (
    provider_metadata_probe_short_circuit,
    provider_supports_metadata_api_probe,
)
from ..providers.base import ProviderFailure, map_request_failure
from ..providers.protocols import MetadataProvider
from ..rsc_url import is_rsc_journal_url
from ..runtime import RuntimeContext
from ..tracing import TraceEvent, extend_trace, metadata_event, route_event
from ..utils import (
    choose_public_landing_page_url,
    extend_unique,
    normalize_text,
    safe_text,
)
from .routing import (
    build_official_provider_candidate_evidence,
    classify_probe_state,
    crossref_allowed_as_source,
    fetch_crossref_metadata_with_session_cache,
    get_cached_landing_page_citation_pdf_probe,
    probe_official_provider,
    provider_allowed,
    route_signal_events,
    select_route_probe,
)
from .shared import events_for_failure
from .types import FetchStrategy, RouteProbeResult


def metadata_from_resolution(resolved) -> ProviderMetadata:
    provider_identifiers = dict(getattr(resolved, "provider_identifiers", {}) or {})
    metadata: ProviderMetadata = {
        "doi": resolved.doi,
        "title": resolved.title,
        "journal_title": None,
        "publication_dates": [],
        "landing_page_url": resolved.landing_url,
        "authors": [],
        "keywords": [],
        "license_urls": [],
        "references": [],
        "fulltext_links": [],
    }
    if provider_identifiers:
        metadata["provider_identifiers"] = provider_identifiers
        if "pii" in provider_identifiers:
            metadata["pii"] = provider_identifiers["pii"]
    return metadata


def provider_metadata_query_from_resolution(resolved) -> dict[str, str | None]:
    query: dict[str, str | None] = {"doi": resolved.doi}
    provider_identifiers = getattr(resolved, "provider_identifiers", {}) or {}
    if isinstance(provider_identifiers, Mapping):
        for key, value in provider_identifiers.items():
            normalized_key = normalize_text(key)
            normalized_value = normalize_text(value)
            if normalized_key and normalized_value:
                query[normalized_key] = normalized_value
    return query


def _citation_pdf_link(url: str) -> dict[str, Any]:
    return {
        "url": url,
        "content_type": PDF_MIME_TYPE,
        "content_version": None,
        "intended_application": "full_text",
    }


def _merge_cached_landing_probe_links(
    metadata: ProviderMetadata,
    resolved,
    *,
    context: RuntimeContext,
) -> ProviderMetadata:
    landing_urls = [
        choose_public_landing_page_url(resolved.landing_url),
        choose_public_landing_page_url(safe_text(metadata.get("landing_page_url"))),
    ]
    citation_pdf_urls: list[str] = []
    for landing_url in landing_urls:
        probe = get_cached_landing_page_citation_pdf_probe(landing_url, context=context)
        if probe is None:
            continue
        extend_unique(citation_pdf_urls, probe.citation_pdf_urls)
    if not citation_pdf_urls:
        return metadata

    merged = dict(metadata)
    fulltext_links = list(cast(list[Any], merged.get("fulltext_links") or []))
    seen_urls = {
        normalize_text(item.get("url"))
        for item in fulltext_links
        if isinstance(item, Mapping) and normalize_text(item.get("url"))
    }
    for url in citation_pdf_urls:
        normalized_url = normalize_text(url)
        if normalized_url and normalized_url not in seen_urls:
            seen_urls.add(normalized_url)
            fulltext_links.append(_citation_pdf_link(normalized_url))
    merged["fulltext_links"] = fulltext_links
    return cast(ProviderMetadata, merged)


def fetch_metadata_for_resolved_query(
    resolved,
    *,
    strategy: FetchStrategy,
    context: RuntimeContext,
) -> tuple[ProviderMetadata, str | None, list[TraceEvent]]:
    official_metadata: ProviderMetadata | None = None
    crossref_metadata: ProviderMetadata | None = None
    events: list[TraceEvent] = []
    provider_name: str | None = None
    routing_metadata: ProviderMetadata | None = None
    crossref_is_public_source = crossref_allowed_as_source(strategy)
    clients = context.get_clients()
    crossref_client = clients.get("crossref")

    initial_probe_candidates = (
        build_official_provider_candidate_evidence(
            resolved, routing_metadata=None, strategy=strategy
        )
        if resolved.doi
        else []
    )
    crossref_result: ProviderMetadata | None = None
    crossref_failure: ProviderFailure | None = None
    crossref_duration_ms: float | None = None
    initial_probe_results: dict[str, RouteProbeResult] = {}

    def fetch_crossref_metadata() -> ProviderMetadata | None:
        nonlocal crossref_duration_ms
        started = perf_counter()
        try:
            return fetch_crossref_metadata_with_session_cache(
                resolved.doi,
                context=context,
            )
        except RequestFailure as exc:
            raise map_request_failure(
                exc, provider="crossref", stage="metadata"
            ) from exc
        finally:
            crossref_duration_ms = round((perf_counter() - started) * 1000, 3)

    def run_probe(
        candidate_provider: str,
    ) -> tuple[RouteProbeResult, TraceEvent | None]:
        assert resolved.doi is not None
        try:
            probe = probe_official_provider(
                candidate_provider, doi=resolved.doi, context=context
            )
            return probe, (
                events_for_failure("metadata", candidate_provider, probe.failure)
                if probe.failure is not None
                else None
            )
        except (ProviderFailure, RequestFailure) as exc:
            failure = (
                map_request_failure(exc, provider=candidate_provider, stage="metadata")
                if isinstance(exc, RequestFailure)
                else exc
            )
            return (
                RouteProbeResult(
                    provider=candidate_provider, state=classify_probe_state(failure)
                ),
                events_for_failure("metadata", candidate_provider, failure),
            )

    if resolved.doi:
        use_crossref = isinstance(crossref_client, MetadataProvider)
        blocking = [
            c.provider
            for c in initial_probe_candidates
            if provider_supports_metadata_api_probe(c.provider)
            and provider_metadata_probe_short_circuit(c.provider) is None
            and isinstance(clients.get(c.provider), MetadataProvider)
        ]
        workers = len(blocking) + int(use_crossref)
        with (
            ThreadPoolExecutor(max_workers=workers)
            if workers > 1
            else nullcontext() as executor
        ):
            futures = (
                {
                    name: executor.submit(copy_context().run, run_probe, name)
                    for name in blocking
                }
                if executor
                else {}
            )
            if use_crossref:
                try:
                    crossref_result = fetch_crossref_metadata()
                except ProviderFailure as exc:
                    crossref_failure = exc
            for candidate in initial_probe_candidates:
                name = candidate.provider
                if name in futures:
                    probe, failure_event = futures[name].result()
                elif (
                    name in blocking
                    or provider_metadata_probe_short_circuit(name) is not None
                ):
                    probe, failure_event = run_probe(name)
                else:
                    probe, failure_event = (
                        RouteProbeResult(provider=name, state="unknown"),
                        None,
                    )
                initial_probe_results[name] = probe
                if failure_event is not None:
                    events.append(failure_event)

    if crossref_result:
        routing_metadata = crossref_result
        crossref_metadata = routing_metadata
        event = (
            metadata_event("crossref", "ok")
            if crossref_is_public_source
            else route_event("crossref_signal", "ok")
        )
        events.append(replace(event, duration_ms=crossref_duration_ms))
    elif crossref_failure is not None and crossref_is_public_source:
        event = events_for_failure("metadata", "crossref", crossref_failure)
        events.append(replace(event, duration_ms=crossref_duration_ms))

    extend_trace(
        events,
        route_signal_events(
            landing_urls=[
                resolved.landing_url,
                safe_text((routing_metadata or {}).get("landing_page_url")),
            ],
            publishers=[safe_text((routing_metadata or {}).get("publisher"))],
            doi=resolved.doi,
        ),
    )

    probes = []
    if resolved.doi:
        for candidate in build_official_provider_candidate_evidence(
            resolved,
            routing_metadata=routing_metadata,
            strategy=strategy,
        ):
            candidate_provider = candidate.provider
            probe_result = initial_probe_results.get(candidate_provider)
            if probe_result is None:
                probe_result, failure_event = run_probe(candidate_provider)
                if failure_event is not None:
                    events.append(failure_event)
            probes.append(probe_result)
            events.append(route_event(f"probe_{candidate_provider}", probe_result.state))
            if probe_result.state == "positive":
                break

    selected_probe = select_route_probe(probes)
    if selected_probe is not None:
        provider_name = selected_probe.provider
        official_metadata = cast(ProviderMetadata | None, selected_probe.metadata)
        events.append(route_event(f"provider_selected_{provider_name}"))
    elif crossref_metadata:
        provider_name = "crossref"
    elif resolved.provider_hint and provider_allowed(resolved.provider_hint, strategy):
        provider_name = resolved.provider_hint
        events.append(route_event(f"provider_selected_{provider_name}"))

    provider_identifiers = getattr(resolved, "provider_identifiers", {}) or {}
    provider_metadata_client = clients.get(provider_name) if provider_name else None
    if (
        official_metadata is None
        and crossref_metadata is None
        and not resolved.doi
        and provider_name
        and provider_identifiers
        and isinstance(provider_metadata_client, MetadataProvider)
    ):
        try:
            official_metadata = cast(
                ProviderMetadata,
                provider_metadata_client.fetch_metadata(
                    provider_metadata_query_from_resolution(resolved)
                ),
            )
            events.append(metadata_event(provider_name, "ok"))
        except (ProviderFailure, RequestFailure) as exc:
            failure = (
                map_request_failure(exc, provider=provider_name, stage="metadata")
                if isinstance(exc, RequestFailure)
                else exc
            )
            events.append(events_for_failure("metadata", provider_name, failure))

    if official_metadata or crossref_metadata:
        if (
            official_metadata
            and metadata_event(provider_name or "provider", "ok") not in events
        ):
            events.append(metadata_event(provider_name or "provider", "ok"))
        metadata = merge_primary_secondary_metadata(
            official_metadata, crossref_metadata
        )
        source_metadata = official_metadata or crossref_metadata or {}
        provider_value = source_metadata.get("provider")
        official_provider_value = source_metadata.get("official_provider")
        if isinstance(provider_value, str):
            metadata["provider"] = provider_value
        if isinstance(official_provider_value, bool):
            metadata["official_provider"] = official_provider_value
        if not metadata.get("landing_page_url"):
            metadata["landing_page_url"] = resolved.landing_url
        if (
            resolved.provider_hint == "rsc"
            and resolved.landing_url
            and is_rsc_journal_url(resolved.landing_url)
        ):
            metadata["source_url"] = resolved.landing_url
        metadata = _merge_cached_landing_probe_links(
            metadata, resolved, context=context
        )
        return metadata, provider_name, events

    events.append(metadata_event("resolution_only"))
    metadata = _merge_cached_landing_probe_links(
        metadata_from_resolution(resolved), resolved, context=context
    )
    return metadata, provider_name, events

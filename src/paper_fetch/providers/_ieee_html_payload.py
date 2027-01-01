"""Shared IEEE Xplore HTML validation and payload construction."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from ..extraction.html._metadata import include_licenses
from ..http.headers import header_value
from ..quality.html_availability import availability_failure_message
from ..reason_codes import NO_RESULT
from ..runtime import RuntimeContext
from ..tracing import fulltext_event
from ._ieee_html import IeeeHtmlExtraction, _extract_ieee_html
from ._ieee_metadata import IeeeLandingAttempt, landing_input
from ._payloads import build_provider_payload
from .base import ProviderFailure, RawFulltextPayload
from .browser_runtime.types import BrowserRuntimeFailure


def apply_multimedia(payload: RawFulltextPayload, assets: list[dict[str, Any]]) -> None:
    inputs = payload.content.source_inputs
    if inputs and (registry := inputs.sources.registry):
        registry.declare(assets)
        rows = registry.asset_rows()
    else:
        rows = [*payload.content.extracted_assets, *assets]
    payload.content = replace(payload.content, extracted_assets=rows)


def _retain_partial_html(
    extraction: IeeeHtmlExtraction,
    attempt: IeeeLandingAttempt,
    source_url: str,
    route_name: str,
    diagnostics: Mapping[str, Any],
) -> None:
    if diagnostics.get("reason") not in {
        "abstract_only",
        "insufficient_body",
    } or diagnostics.get("blocking_fallback_signals"):
        return
    attempt.partial_html.append(
        build_provider_payload(
            provider="ieee",
            route_kind="abstract_only",
            route_name=route_name,
            source_url=source_url,
            content_type="text/html",
            body=extraction.html_text.encode(),
            source_inputs=replace(extraction.source_inputs),
            markdown_text=extraction.markdown_text,
            body_sections=extraction.body_sections,
            merged_metadata=attempt.merged_metadata,
            extracted_assets=extraction.extracted_assets,
            diagnostics={
                "availability_diagnostics": dict(diagnostics),
                "extraction": {
                    "abstract_sections": extraction.abstract_sections,
                    "semantic_losses": extraction.semantic_losses,
                },
            },
            reason="Retained source sections after insufficient IEEE main text.",
        )
    )


def build_ieee_html_payload(
    *,
    provider_name: str,
    landing_attempt: IeeeLandingAttempt,
    context: RuntimeContext | None,
    source_bytes: bytes | None = None,
    html_text: str,
    source_url: str,
    requested_url: str,
    response_status: int | None,
    response_headers: Mapping[str, str] | None,
    browser_context_seed: Mapping[str, Any],
    reason: str,
    browser_diagnostics: Mapping[str, Any] | None = None,
) -> RawFulltextPayload:
    if context is not None:
        context.raise_if_cancelled()
    route = "browser_html" if browser_diagnostics is not None else "rest_html"
    metadata = landing_attempt.merged_metadata
    from ..extraction.source_ledger import DocumentSources
    from ..source_snapshot import SourceInputs

    inputs = landing_attempt.source_inputs or SourceInputs()
    # A rejected REST page and its browser retry have different original documents.
    if "primary" in inputs.sources.resources:
        inputs.sources = DocumentSources()
    if "landing.json" not in inputs.resources and landing_attempt.landing_metadata:
        inputs.add_json("landing.json", landing_input(landing_attempt.landing_metadata))
    inputs.primary = source_bytes if source_bytes is not None else html_text.encode()
    inputs.parameters["requested_url"] = requested_url
    extraction = _extract_ieee_html(
        html_text,
        source_url,
        metadata=metadata,
        context=context,
        inputs=inputs,
        route=route,
        response_status=response_status,
    )
    availability = extraction.availability
    assert availability is not None
    diagnostics = availability.to_dict()
    if not availability.accepted:
        _retain_partial_html(
            extraction, landing_attempt, source_url, route, diagnostics
        )
        message = availability_failure_message(availability)
        if browser_diagnostics is None:
            raise ProviderFailure(NO_RESULT, message)
        raise BrowserRuntimeFailure(
            "browser_html_quality_failed",
            message,
            details={"stage": "quality", "availability_diagnostics": diagnostics},
        )

    if browser_diagnostics is None:
        route_details = {"landing": dict(landing_attempt.diagnostics)}
        trace = []
    else:
        metadata = dict(metadata)
        include_licenses(metadata, inputs.sources.roots["primary"], {}, provider_name)
        route_details = {"browser_html": dict(browser_diagnostics)}
        trace = [
            fulltext_event(provider_name, "fail", route="html"),
            fulltext_event(provider_name, "ok", route=route),
        ]
    trace.append(fulltext_event(provider_name, "ok", route="html"))
    return build_provider_payload(
        provider=provider_name,
        route_kind="html",
        route_name=route,
        source_url=source_url,
        content_type=header_value(response_headers, "content-type", "text/html"),
        body=extraction.html_text.encode("utf-8"),
        markdown_text=extraction.markdown_text,
        body_sections=extraction.body_sections,
        merged_metadata=metadata,
        diagnostics={
            "availability_diagnostics": diagnostics,
            "extraction": {
                "abstract_sections": extraction.abstract_sections,
                "semantic_losses": extraction.semantic_losses,
                "marker_counts": extraction.marker_counts,
            },
            **route_details,
        },
        reason=reason,
        browser_context_seed=browser_context_seed,
        extracted_assets=extraction.extracted_assets,
        source_inputs=inputs,
        trace_events=trace,
    )

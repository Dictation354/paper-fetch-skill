"""Springer HTML."""

from __future__ import annotations

import math
from collections.abc import Mapping
from contextlib import nullcontext
from time import monotonic, perf_counter
from typing import TYPE_CHECKING, Any, cast

from ..extraction.html._runtime import decode_html
from ..extraction.html.assets.requester import (
    build_cookie_seeded_opener,
    request_with_opener,
)
from ..extraction.html.landing import (
    LandingHtmlFetchResult,
    fetch_landing_response,
    landing_response_url,
)
from ..extraction.html.signals import summarize_html
from ..failure import FailureDiagnostics
from ..http import (
    DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
    HttpRequestPolicy,
    HttpTransport,
    RequestFailure,
)
from ..http.body import DEFAULT_MAX_RESPONSE_BYTES, FULLTEXT_MAX_RESPONSE_BYTES
from ..models.schema import AssetProfile
from ..page_diagnostics import PageDiagnosticRequest, capture_page_diagnostic
from ..publisher_identity import validate_extracted_identity
from ..quality.access_boundary import raise_for_paywall
from ..quality.html_availability import (
    assess_html_fulltext_availability,
    availability_failure_message,
)
from ..reason_codes import (
    ERROR,
    IDENTITY_MISMATCH,
    NO_RESULT,
)
from ..runtime import RuntimeContext
from ..source_snapshot import SourceInputs, SourceSnapshotBundle
from ..tracing import (
    TraceEvent,
    merge_trace,
    trace_event,
)
from . import _springer_dom
from ._springer_attempt import (
    MARKDOWN_TEXT_KEY,
    SpringerHtmlAttempt,
    _cached_springer_html_payload,
    _decoded_springer_html,
    _raise_for_springer_paywall,
    _springer_html_failure_code,
    _springer_html_timing,
    _springer_response_content_type,
    springer_cookie_error,
    springer_site_family_profile,
)
from .base import (
    ProviderFailure,
    map_request_failure,
)

if TYPE_CHECKING:
    from .springer import SpringerClient


def _headers(self) -> dict[str, str]:
    return {
        "Accept": "text/html,application/xhtml+xml",
        "User-Agent": self.user_agent,
    }


def _html_failure(
    self: SpringerClient,
    attempt: SpringerHtmlAttempt,
    *,
    context: RuntimeContext,
    quality_message: str | None = None,
) -> ProviderFailure:
    if quality_message is None:
        failure_code = attempt.diagnostics.reason
        code = _springer_html_failure_code(failure_code)
        message = availability_failure_message(attempt.diagnostics)
        stage = "availability"
    else:
        code = failure_code = NO_RESULT
        message = quality_message
        stage = "quality"
    availability = (
        attempt.diagnostics.to_dict() if attempt.diagnostics is not None else {}
    )
    status_value = attempt.response.get("status_code")
    try:
        response_status = int(status_value) if status_value is not None else None
    except (TypeError, ValueError):
        response_status = None
    page = capture_page_diagnostic(
        context,
        PageDiagnosticRequest(
            provider=self.name,
            route="html",
            attempt=1,
            failure_code=failure_code,
            stage=stage,
            html_text=attempt.html_text,
            doi=attempt.normalized_doi,
            target_url=attempt.landing_url,
            final_url=attempt.response_url,
            backend="http_cookie_opener",
            response_status=response_status,
            title=str(attempt.merged_metadata.get("title") or ""),
            summary=summarize_html(attempt.html_text),
            details={"availability_diagnostics": availability},
        ),
    )
    details: dict[str, Any] = {
        "failure_code": failure_code,
        "availability_diagnostics": availability,
        "page_diagnostic": page,
    }
    if page.get("diagnostic_path"):
        details["diagnostic_path"] = page["diagnostic_path"]
    return ProviderFailure(
        code,
        message,
        warnings=attempt.warnings,
        trace=attempt.trace,
        diagnostics=FailureDiagnostics(
            provider=self.name,
            route="html",
            stage=stage,
            http_status=response_status,
            details=details,
        ),
    )


def _fetch_html_landing(
    self: SpringerClient,
    landing_url: str,
    *,
    context: RuntimeContext,
    trace: list[TraceEvent] | None = None,
) -> LandingHtmlFetchResult:
    started = perf_counter()
    try:
        response, final_url = self._fetch_html_response(landing_url, context=context)
    except ProviderFailure as exc:
        raise exc.with_updates(
            trace=merge_trace(
                exc.trace,
                [_springer_html_timing("springer_html_http", started, "fail")],
            )
        ) from exc
    if trace is not None:
        trace.append(_springer_html_timing("springer_html_http", started, "ok"))

    started = perf_counter()
    html_text = _decoded_springer_html(
        context,
        response["body"],
        final_url,
        _springer_response_content_type(response) or "text/html",
    )
    metadata = _springer_dom.parse_html_metadata(html_text, final_url)
    if trace is not None:
        trace.append(_springer_html_timing("springer_html_parse", started, "ok"))
    return LandingHtmlFetchResult(
        response=response,
        final_url=final_url,
        html_text=html_text,
        metadata=metadata,
        status_code=int(response.get("status_code") or 0),
        headers=response.get("headers") or {},
    )


def _fetch_html_response(
    self: SpringerClient,
    landing_url: str,
    *,
    context: RuntimeContext,
    discovery_deadline: float | None = None,
    table_page: bool = False,
) -> tuple[Mapping[str, Any], str]:
    if discovery_deadline is None:
        context.initialize_deadline(DEFAULT_FULLTEXT_TIMEOUT_SECONDS)
    try:
        for attempt in range(2):
            remaining = context.remaining_seconds(
                DEFAULT_FULLTEXT_TIMEOUT_SECONDS
                if discovery_deadline is None
                else discovery_deadline - monotonic()
            )
            if table_page and remaining <= 0:
                raise TimeoutError
            timeout = remaining if table_page else max(1, math.ceil(remaining))
            # Explicitly injected transports retain the deterministic request seam.
            if type(self.transport) is not HttpTransport:
                response, request_url = fetch_landing_response(
                    landing_url,
                    transport=self.transport,
                    headers=self._headers(),
                    timeout=timeout,
                    max_redirects=5,
                    request_policy=HttpRequestPolicy(
                        timeout_seconds=timeout,
                        retry_on_transient=True,
                        max_response_bytes=None
                        if table_page
                        else FULLTEXT_MAX_RESPONSE_BYTES,
                    ),
                    retry_on_transient=True,
                )
            else:
                opener = build_cookie_seeded_opener(cancel_check=context.cancel_check)
                with (
                    self.transport.host_slot(landing_url)
                    if table_page
                    else nullcontext()
                ):
                    if table_page:
                        timeout = context.remaining_seconds(
                            DEFAULT_FULLTEXT_TIMEOUT_SECONDS
                        )
                        if timeout <= 0:
                            raise TimeoutError
                    response = request_with_opener(
                        opener,
                        landing_url,
                        headers=self._headers(),
                        timeout=timeout,
                        failure_label="Springer landing page",
                        max_response_bytes=DEFAULT_MAX_RESPONSE_BYTES
                        if table_page
                        else FULLTEXT_MAX_RESPONSE_BYTES,
                        cancel_check=context.cancel_check,
                    )
                request_url = landing_url
            final_url = landing_response_url(response, request_url)
            if (
                attempt == 1
                or not springer_cookie_error(final_url)
                or (
                    discovery_deadline is None
                    and type(self.transport) is not HttpTransport
                )
                or (
                    discovery_deadline is not None and monotonic() >= discovery_deadline
                )
            ):
                return response, final_url
            if discovery_deadline is not None:
                continue
            _raise_for_springer_paywall(
                decode_html(
                    response["body"],
                    content_type=_springer_response_content_type(response),
                ),
                source_url=final_url,
                provider=self.name,
            )
        raise AssertionError("Springer landing retry did not return a response.")
    except TimeoutError as exc:
        raise ProviderFailure(
            ERROR,
            "Springer direct HTML retrieval exhausted the request deadline.",
        ) from exc
    except RequestFailure as exc:
        if discovery_deadline is not None:
            raise
        _raise_for_springer_paywall(
            exc.body, source_url=str(exc.url or landing_url), provider=self.name
        )
        if type(self.transport) is not HttpTransport:
            raise map_request_failure(exc) from exc
        raise map_request_failure(
            exc, provider=self.name, stage="fulltext"
        ).with_updates(route="direct_html") from exc


def _prepare_html_attempt(
    self: SpringerClient,
    normalized_doi: str,
    metadata: Mapping[str, Any],
    *,
    landing_url: str,
    context: RuntimeContext,
    asset_profile: AssetProfile = "all",
) -> SpringerHtmlAttempt:
    trace: list[TraceEvent] = []
    landing = self._fetch_html_landing(landing_url, context=context, trace=trace)
    inputs = (
        SourceInputs(parameters={"landing_url": landing_url})
        if context.retain_source_snapshot
        else None
    )
    merged, evidence, access_html = _validate_landing(
        self, normalized_doi, metadata, landing, trace
    )
    tables = self._prepare_html_with_inline_tables(
        landing.html_text,
        landing.final_url,
        context=context,
        asset_profile=asset_profile,
        trace=trace,
        inputs=inputs,
    )
    return _extract_attempt(
        self,
        normalized_doi,
        landing_url,
        landing,
        merged,
        evidence,
        access_html,
        tables,
        context,
        trace,
        inputs,
    )


def replay_springer_html(
    self: SpringerClient, bundle: SourceSnapshotBundle, context: RuntimeContext
):
    from ._springer_attempt import _springer_html_payload_from_attempt
    from ._springer_tables import (
        TableResponse,
        apply_table_responses,
        discover_table_requests,
    )
    from .springer import _html_assets

    info = bundle.info
    url = info["source_url"]
    parameters = info["parameters"]
    doi = info["doi"]
    content_type = info["content_type"] + "; charset=" + info["charset"]
    headers = {"content-type": content_type}
    assert bundle.primary is not None
    text = _decoded_springer_html(context, bundle.primary, url, content_type)
    landing = LandingHtmlFetchResult(
        response={"body": bundle.primary, "headers": headers, "status_code": 200},
        final_url=url,
        html_text=text,
        metadata=_springer_dom.parse_html_metadata(text, url),
        status_code=200,
        headers=headers,
    )
    trace: list[TraceEvent] = []
    merged, evidence, access_html = _validate_landing(
        self, doi, bundle.metadata, landing, trace
    )
    responses: dict[str, TableResponse] = {}
    profile = cast(AssetProfile, context.asset_profile)
    for page in parameters.get("tables", ()):
        if page["status"] == "failed":
            responses[page["url"]] = ProviderFailure(
                page["code"], "Table was unavailable during acquisition."
            )
        elif page["status"] == "acquired":
            responses[page["url"]] = (
                {
                    "body": bundle.resources[page["name"]],
                    "headers": {"content-type": page["content_type"]},
                },
                page["final_url"],
            )
    soup, requests, _ = discover_table_requests(text, url, profile)
    tables = (
        apply_table_responses(self, soup, url, requests, responses)
        if soup is not None
        else (text, [], [])
    )
    attempt = _extract_attempt(
        self,
        doi,
        parameters.get("landing_url", url),
        landing,
        merged,
        evidence,
        access_html,
        tables,
        context,
        trace,
        None,
    )
    return _springer_html_payload_from_attempt(
        attempt,
        trace_events=[],
        reason="Re-extracted the retained Springer HTML.",
        extracted_assets=_html_assets(attempt, context, profile),
    )


def _validate_landing(
    self: SpringerClient,
    normalized_doi: str,
    metadata: Mapping[str, Any],
    landing: LandingHtmlFetchResult,
    trace: list[TraceEvent],
):
    response_url = landing.final_url
    html_text = landing.html_text
    html_metadata = landing.metadata
    evidence = {
        "doi": html_metadata.get("doi"),
        "title": html_metadata.get("title"),
    }
    expected_identity = {**metadata, "doi": normalized_doi}
    identity = validate_extracted_identity(expected_identity, None, evidence)
    if identity.mismatch:
        raise ProviderFailure(
            IDENTITY_MISMATCH,
            identity.reason or "Springer HTML response identity mismatch.",
            diagnostics=FailureDiagnostics(details={"identity": identity.to_dict()}),
            trace=[
                *trace,
                trace_event("identity", self.name, "fail", code=IDENTITY_MISMATCH),
            ],
        )
    access_html = _springer_dom.access_check_html(html_text)
    try:
        raise_for_paywall(
            access_html,
            metadata=expected_identity,
            source_url=response_url,
            provider=self.name,
        )
    except ProviderFailure as exc:
        raise exc.with_updates(trace=merge_trace(trace, exc.trace)) from exc
    merged_metadata = _springer_dom.merge_html_metadata(metadata, html_metadata)
    if not merged_metadata.get("doi"):
        merged_metadata["doi"] = normalized_doi
    return merged_metadata, evidence, access_html


def _extract_attempt(
    self: SpringerClient,
    normalized_doi: str,
    landing_url: str,
    landing: LandingHtmlFetchResult,
    merged_metadata: Mapping[str, Any],
    evidence: dict[str, str | None],
    access_html: str,
    tables: tuple[str, list[str], list[dict[str, Any]]],
    context: RuntimeContext,
    trace: list[TraceEvent],
    inputs: SourceInputs | None,
) -> SpringerHtmlAttempt:
    response = landing.response
    response_url = landing.final_url
    html_text = landing.html_text
    prepared_html, table_warnings, table_assets = tables
    started = perf_counter()
    extraction_payload = _cached_springer_html_payload(
        context,
        prepared_html,
        response_url,
    )
    asset_body_html, asset_supplementary_html, asset_source_data_html = (
        extraction_payload.get("asset_scopes", ("", "", ""))
    )
    structured = {
        a["anchor_key"]: a for a in table_assets if a.get("no_binary_required")
    }
    if structured:
        from bs4 import BeautifulSoup

        from ..extraction.html.parsing import choose_parser

        # Count only the same media nodes as ordered_image_scope, after scope selection.
        scope = BeautifulSoup(asset_body_html, choose_parser())
        order = 0
        for node in scope.select(
            "img, math, [data-altimg], [data-paper-fetch-table-url]"
        ):
            if url := node.get("data-paper-fetch-table-url"):
                structured[url]["before_image"] = order
            else:
                order += 1
    body_sections = extraction_payload.get("body_sections")
    markdown_text = extraction_payload[MARKDOWN_TEXT_KEY]
    abstract_sections = list(extraction_payload["abstract_sections"])
    section_hints = list(extraction_payload["section_hints"])
    body_markdown = extraction_payload.get("body_markdown")
    assessment_metadata = merged_metadata
    if abstract_sections:
        assessment_metadata = {
            **merged_metadata,
            "abstract": abstract_sections[0]["text"],
        }
    diagnostics = assess_html_fulltext_availability(
        markdown_text if body_markdown is None else body_markdown,
        assessment_metadata,
        provider=self.name,
        structure_html_text=extraction_payload.get("body_html"),
        confirmed_body_sections=extraction_payload.get("confirmed_body_sections"),
        html_text=access_html,
        title=str(merged_metadata.get("title") or ""),
        requested_url=landing_url,
        final_url=response_url,
        response_status=int(response.get("status_code") or 0) or None,
        section_hints=(
            [hint for hint in section_hints if hint["kind"] == "body"]
            if body_sections is not None
            else section_hints
        ),
    )
    if body_sections is not None:
        title = str(merged_metadata.get("title") or "")
        if title:
            markdown_text = f"# {title}\n\n{markdown_text}".strip()
    trace.append(_springer_html_timing("springer_html_extract", started, "ok"))
    return SpringerHtmlAttempt(
        normalized_doi=normalized_doi,
        landing_url=landing_url,
        response=response,
        response_url=response_url,
        html_text=html_text,
        merged_metadata=dict(merged_metadata),
        warnings=list(table_warnings),
        markdown_text=markdown_text,
        body_markdown=body_markdown,
        body_sections=body_sections,
        abstract_sections=abstract_sections,
        section_hints=section_hints,
        attribution=extraction_payload.get("attribution", {}),
        extracted_authors=list(extraction_payload.get("extracted_authors") or []),
        extracted_references=list(extraction_payload.get("references") or []),
        inline_table_assets=table_assets,
        diagnostics=diagnostics,
        site_family=springer_site_family_profile(
            response_url,
            normalized_doi,
        ).name,
        asset_body_html=asset_body_html,
        asset_supplementary_html=asset_supplementary_html,
        asset_source_data_html=asset_source_data_html,
        identity_evidence=evidence,
        trace=trace,
        landing=landing,
        source_inputs=inputs,
    )

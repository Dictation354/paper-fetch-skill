"""Springer HTML."""

from __future__ import annotations

import math
from collections.abc import Mapping
from contextlib import nullcontext
from time import monotonic, perf_counter
from typing import TYPE_CHECKING, Any, cast

from bs4 import BeautifulSoup

from ..extraction.html.assets.requester import (
    build_cookie_seeded_opener,
    request_with_opener,
)
from ..extraction.html.landing import (
    LandingHtmlFetchResult,
    fetch_landing_response,
    landing_response_url,
)
from ..extraction.html.parsing import choose_parser, decode_html
from ..extraction.html.signals import summarize_html
from ..extraction.source_ledger import Resource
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
) -> tuple[LandingHtmlFetchResult, BeautifulSoup]:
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
    result = _read_landing(response, final_url, context)
    if trace is not None:
        trace.append(_springer_html_timing("springer_html_parse", started, "ok"))
    return result


def _read_landing(
    response: Mapping[str, Any], final_url: str, context: RuntimeContext
) -> tuple[LandingHtmlFetchResult, BeautifulSoup]:
    html_text = _decoded_springer_html(
        context,
        response["body"],
        final_url,
        _springer_response_content_type(response) or "text/html",
    )
    original = BeautifulSoup(html_text, choose_parser())
    return LandingHtmlFetchResult(
        response=response,
        final_url=final_url,
        html_text=html_text,
        metadata=_springer_dom.parse_html_metadata(html_text, final_url, original),
        status_code=int(response.get("status_code") or 0),
        headers=response.get("headers") or {},
    ), original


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
    landing, original = self._fetch_html_landing(
        landing_url, context=context, trace=trace
    )
    merged, evidence, access_html = _validate_landing(
        self, normalized_doi, metadata, landing, trace, original, context
    )
    inputs = SourceInputs(
        primary=landing.response["body"], parameters={"landing_url": landing_url}
    )
    inputs.sources.remember_metadata(metadata)
    inputs.sources.add(
        Resource("primary", "html", landing.response["body"], landing.final_url),
        root=original,
    )
    with inputs.sources.extract(self.name, normalized_doi, "direct_html"):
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
            trace,
            inputs,
            context,
        )


def replay_springer_html(
    self: SpringerClient, bundle: SourceSnapshotBundle, context: RuntimeContext
):
    from ._springer_attempt import _springer_html_payload_from_attempt
    from ._springer_downloads import _filter_springer_assets_for_profile
    from ._springer_tables import (
        TableResponse,
        apply_table_responses,
        discover_table_requests,
    )

    info = bundle.info
    url = info["source_url"]
    parameters = dict(info["parameters"])
    doi = info["doi"]
    content_type = info["content_type"] + "; charset=" + info["charset"]
    headers = {"content-type": content_type}
    assert bundle.primary is not None
    landing, original = _read_landing(
        {"body": bundle.primary, "headers": headers, "status_code": 200}, url, context
    )
    trace: list[TraceEvent] = []
    merged, evidence, access_html = _validate_landing(
        self, doi, bundle.metadata, landing, trace, original, context
    )
    inputs = SourceInputs(
        primary=bundle.primary, parameters=parameters, resources=bundle.resources
    )
    inputs.sources.remember_metadata(bundle.metadata)
    inputs.sources.add(Resource("primary", "html", bundle.primary, url), root=original)
    responses: dict[str, TableResponse] = {}
    profile = cast(AssetProfile, context.asset_profile)
    for page in parameters.get("tables", ()):
        if page["status"] == "failed":
            responses[page["url"]] = ProviderFailure(
                page["code"], "Table was unavailable during acquisition."
            )
        elif page["status"] == "acquired" and page["name"] in bundle.resources:
            responses[page["url"]] = (
                {
                    "body": bundle.resources[page["name"]],
                    "headers": {"content-type": page["content_type"]},
                },
                page["final_url"],
            )
    with inputs.sources.extract(self.name, doi, "direct_html"):
        soup, requests = discover_table_requests(landing.html_text, url, profile)
        # A legacy archive may never have listed a viewer present in the
        # original page. Carry the missing dependency into the new snapshot.
        known = {page["url"] for page in parameters.get("tables", ())}
        absent = {
            request.url for request in requests if request.requested and request.url
        } - known
        if absent:
            parameters["tables"] = [
                *parameters.get("tables", ()),
                *(
                    {"url": target, "status": "unavailable"}
                    for target in sorted(absent)
                ),
            ]
        tables = apply_table_responses(self, soup, requests, responses, inputs=inputs)
        attempt = _extract_attempt(
            self,
            doi,
            parameters.get("landing_url", url),
            landing,
            merged,
            evidence,
            access_html,
            tables,
            trace,
            inputs,
            context,
        )
    return _springer_html_payload_from_attempt(
        attempt,
        trace_events=[],
        reason="Re-extracted the retained Springer HTML.",
        extracted_assets=_filter_springer_assets_for_profile(
            attempt.extracted_assets, asset_profile=profile
        ),
    )


def _validate_landing(
    self: SpringerClient,
    normalized_doi: str,
    metadata: Mapping[str, Any],
    landing: LandingHtmlFetchResult,
    trace: list[TraceEvent],
    original: BeautifulSoup,
    context: RuntimeContext,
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
    access_html = _springer_dom.access_check_html(html_text, original)
    try:
        raise_for_paywall(
            access_html,
            metadata=expected_identity,
            source_url=response_url,
            provider=self.name,
            context=context,
        )
    except ProviderFailure as exc:
        raise exc.with_updates(trace=merge_trace(trace, exc.trace)) from exc
    merged_metadata = _springer_dom.merge_html_metadata(metadata, html_metadata)
    if (
        not metadata.get("title")
        and (heading := original.select_one("article h1.c-article-title"))
        and (visible := " ".join(heading.get_text().split()))
        and str(merged_metadata.get("title") or "").startswith(visible + " | ")
        and original.title
        and original.title.get_text(strip=True) == merged_metadata["title"]
    ):
        merged_metadata["title"] = visible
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
    tables: tuple[BeautifulSoup, list[str], list[dict[str, Any]]],
    trace: list[TraceEvent],
    inputs: SourceInputs,
    context: RuntimeContext,
) -> SpringerHtmlAttempt:
    response = landing.response
    response_url = landing.final_url
    html_text = landing.html_text
    prepared_html, table_warnings, table_assets = tables
    started = perf_counter()
    from ._attribution import published_title
    from ._springer_markdown import extract_html_payload

    extraction_payload = extract_html_payload(
        html_text, response_url, prepared=prepared_html, tables=table_assets
    )
    assert inputs.sources.registry is not None
    article_url = inputs.sources.registry.source_url
    if article_url != response_url:
        merged_metadata = {**merged_metadata, "landing_page_url": article_url}
    original = inputs.sources.roots["primary"]
    attribution = extraction_payload.setdefault("attribution", {})
    attribution.update(
        published_title(
            original,
            original.select_one(
                'article h1.c-article-title, h1[data-test="article-title"]'
            ),
            inputs.sources.resolver_metadata,
        )
    )
    materials = extraction_payload["materials"]
    body_sections = extraction_payload["body_sections"]
    markdown_text = extraction_payload[MARKDOWN_TEXT_KEY]
    abstract_sections = list(extraction_payload["abstract_sections"])
    assessment_metadata = merged_metadata
    if abstract_sections:
        assessment_metadata = {
            **merged_metadata,
            "abstract": abstract_sections[0].text,
        }
    diagnostics = assess_html_fulltext_availability(
        markdown_text,
        assessment_metadata,
        provider=self.name,
        context=context,
        structure_dom=extraction_payload.pop("structure_dom", None),
        confirmed_body_sections=extraction_payload.get("confirmed_body_sections"),
        html_text=access_html,
        title=str(merged_metadata.get("title") or ""),
        requested_url=landing_url,
        final_url=response_url,
        response_status=int(response.get("status_code") or 0) or None,
    )
    if title := str(merged_metadata.get("title") or ""):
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
        body_sections=body_sections,
        abstract_sections=abstract_sections,
        attribution=attribution,
        semantic_losses=extraction_payload.get("semantic_losses", {}),
        extracted_authors=list(extraction_payload.get("extracted_authors") or []),
        extracted_references=list(extraction_payload.get("references") or []),
        inline_table_assets=table_assets,
        diagnostics=diagnostics,
        site_family=springer_site_family_profile(
            response_url,
            normalized_doi,
        ).name,
        extracted_assets=extraction_payload["extracted_assets"],
        materials=materials,
        identity_evidence=evidence,
        trace=trace,
        landing=landing,
        source_inputs=inputs,
    )

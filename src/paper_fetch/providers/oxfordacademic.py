"""Oxford Academic provider client."""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, quote, urljoin, urlparse

from ..config import (
    build_publisher_user_agent,
    resolve_asset_download_concurrency,
)
from ..extraction.html.assets import (
    FIGURE_KIND,
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    download_assets,
    filter_assets_for_profile,
    html_asset_identity_key,
    split_body_and_supplementary_assets,
)
from ..extraction.html.assets.dom import supplementary_response_block_reason
from ..extraction.html.assets.streaming import browser_asset_request
from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.landing import REDIRECT_STATUS_CODES, fetch_landing_html
from ..extraction.html.provider_rules import (
    ProviderAssetRules,
    ProviderCleanupRules,
    ProviderHtmlRules,
)
from ..extraction.html.shared import html_title_snippet
from ..http import (
    DEFAULT_SAFE_REMOTE_URL_POLICY,
    PDF_MIME_TYPE,
    HttpRequestPolicy,
    HttpTransport,
    RequestFailure,
    SafeRemoteUrlPolicy,
)
from ..http.headers import header_value
from ..http.provider_policy import provider_request_policy
from ..models import (
    AssetProfile,
    Section,
    SourceKind,
    article_from_markdown,
    metadata_only_article,
)
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..models.render import rewrite_markdown_asset_links
from ..pdf_limits import pdf_max_bytes
from ..publisher_identity import normalize_doi
from ..quality.access_boundary import propagate_paywall, raise_for_paywall
from ..quality.html_availability import (
    HtmlQualityAssessor,
    availability_failure_message,
)
from ..reason_codes import ABSTRACT_ONLY, INSUFFICIENT_BODY, NO_RESULT, OK, PDF_FALLBACK
from ..runtime import RuntimeContext
from ..tracing import TraceEvent, download_event, fulltext_event
from ..utils import empty_asset_results, extend_unique, normalize_text
from . import _oxfordacademic_html as oxford_html
from ._definitions import PROVIDER_DEFINITIONS
from ._payloads import build_provider_payload
from ._pdf_common import (
    PdfFetchFailure,
    default_pdf_headers,
    pdf_asset_output_dir,
    pdf_asset_profile_from_context,
    pdf_fetch_result_assets,
    pdf_fetch_result_from_response,
    pdf_fetch_result_warnings,
)
from ._registry import ProviderBundle
from ._waterfall import (
    DEFAULT_WATERFALL_CONTINUE_CODES,
    ProviderWaterfallState,
    ProviderWaterfallStep,
    run_provider_waterfall,
)
from .base import (
    ProviderArtifacts,
    ProviderClient,
    ProviderFailure,
    ProviderStatusResult,
    RawFulltextPayload,
    build_provider_status_check,
    combine_provider_failures,
    map_request_failure,
    summarize_capability_status,
)
from .browser_runtime.api import load_runtime_config
from .browser_runtime.context import open_browser_context
from .browser_runtime.navigation import context_get

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["oxfordacademic"]
_ASSET_HOSTS = ("academic.oup.com", "oup.silverchair-cdn.com")


def _oxford_asset_recovery_allowed(
    status: int | None, headers: Mapping[str, Any] | None, body: bytes
) -> bool:
    if status == 401 or header_value(headers, "www-authenticate"):
        return False
    prefix = body[:8192].lower()
    if b"<code>accessdenied</code>" in prefix or prefix.strip() in {
        b"access denied",
        b"forbidden",
    }:
        return False
    if status == 403 and html_title_snippet(prefix).strip() in {
        "forbidden",
        "403 forbidden",
    }:
        return False
    return (
        supplementary_response_block_reason(
            header_value(headers, "content-type"), prefix
        )
        != "login_or_access_html"
    )


class _OxfordBrowserAssetFetcher:
    """Fetch an extracted URL in the publisher's native browser session."""

    requires_caller_thread = True

    def __init__(
        self, context: RuntimeContext, doi: str, url_policy: SafeRemoteUrlPolicy
    ) -> None:
        self.context = context
        self.doi = doi
        self.url_policy = url_policy
        self.browser_backend = ""
        self.failures: dict[str, dict[str, Any]] = {}

    def failure_for(self, source_url: str) -> dict[str, Any] | None:
        return self.failures.get(source_url)

    def __call__(self, source_url: str, _asset: Mapping[str, Any]):
        self.failures.pop(source_url, None)
        try:
            return self._fetch(source_url)
        except RequestFailure as exc:
            self.failures[source_url] = {
                "reason": str(exc),
                "status": exc.status_code,
                "browser_backend": self.browser_backend,
                "error_category": str(exc.error_category or ""),
            }
            return None

    def _fetch(self, source_url: str) -> dict[str, Any]:
        url = self.url_policy.validate(source_url, allowed_hosts=_ASSET_HOSTS).url
        config = load_runtime_config(
            self.context.env or {}, provider="oxfordacademic", doi=self.doi
        )
        self.browser_backend = config.backend
        _, browser = open_browser_context(config, runtime_context=self.context)
        request = browser_asset_request.get()
        assert request is not None
        deadline = time.monotonic() + 20
        for _ in range(OxfordAcademicClient.landing_max_redirects + 1):
            remaining_ms = int((deadline - time.monotonic()) * 1000)
            if remaining_ms <= 0:
                raise TimeoutError("Oxford Academic browser asset deadline exceeded.")
            response = context_get(
                browser,
                url,
                headers={"Referer": "https://academic.oup.com/"},
                max_redirects=0,
                recover_challenge=False,
                timeout=self.context.browser_remaining_timeout_ms(
                    self.context.remaining_timeout_ms(remaining_ms)
                ),
            )
            try:
                status = response.status
                headers = response.headers
                location = header_value(headers, "location")
                if status in REDIRECT_STATUS_CODES and location:
                    url = self.url_policy.validate(
                        urljoin(url, location),
                        previous_url=url,
                        allowed_hosts=_ASSET_HOSTS,
                    ).url
                    continue
                if status != 200:
                    raise RequestFailure(
                        status, f"Oxford Academic browser asset HTTP {status}"
                    )
                with request.asset_budget.reserve() as reservation:
                    length = header_value(headers, "content-length")
                    reservation.declare_content_length(
                        int(length) if length.isdecimal() else None
                    )
                    body = response.body()
                    reservation.consume(len(body))
                self.context.raise_if_cancelled()
                if not _oxford_asset_recovery_allowed(status, headers, body):
                    raise RequestFailure(
                        status, "Oxford Academic browser asset access denied"
                    )
                return {
                    "status_code": status,
                    "headers": headers,
                    "body": body,
                    "url": url,
                }
            finally:
                dispose = getattr(response, "dispose", None)
                if dispose is not None:
                    dispose()
        raise RequestFailure(
            None, "Oxford Academic browser asset redirect limit exceeded"
        )


@dataclass(frozen=True)
class OxfordAcademicArticleAttempt:
    doi: str
    requested_url: str
    final_url: str
    html_text: str
    response_status: int | None
    response_headers: Mapping[str, str]
    metadata: dict[str, Any]


def _oxford_asset_identity(asset: Mapping[str, Any]) -> object:
    # A viewer page can contain several subpanels. Their explicit binary
    # objects remain separate, including when they share that viewer URL.
    identity = (
        normalize_text(
            str(
                asset.get("original_url")
                or asset.get("full_size_url")
                or asset.get("url")
                or ""
            )
        )
        if asset.get("kind") == "figure"
        else ""
    ) or html_asset_identity_key(asset)
    parsed = urlparse(identity)
    # Only compare identities here: every request/provenance URL retains its
    # original signature. Preserve the full path/rendition and other parameters.
    if asset.get("kind") == "figure" and parsed.hostname == "oup.silverchair-cdn.com":
        query = tuple(
            (key, value)
            for key, value in parse_qsl(parsed.query, keep_blank_values=True)
            if key.lower() not in {"expires", "signature", "key-pair-id", "policy"}
        )
        return (parsed.scheme, parsed.netloc, parsed.path, query)
    return identity


def _merge_oxford_assets(
    extracted_assets: Sequence[Mapping[str, Any]],
    downloaded_assets: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    merged = [dict(item) for item in extracted_assets]
    for downloaded in downloaded_assets:
        anchor = downloaded.get("anchor_key")
        matches = [
            asset
            for asset in merged
            if (anchor and anchor == asset.get("anchor_key"))
            or (
                not anchor
                and _oxford_asset_identity(asset) == _oxford_asset_identity(downloaded)
            )
        ]
        if matches:
            for asset in matches:
                asset.update(downloaded)
        else:
            merged.append(dict(downloaded))

    return merged


class OxfordAcademicClient(ProviderClient):
    name = "oxfordacademic"
    landing_max_redirects = 8

    def __init__(self, transport: HttpTransport, env: Mapping[str, str]) -> None:
        self.transport = transport
        self.env = dict(env)
        self.user_agent = build_publisher_user_agent(env)

    def probe_status(self) -> ProviderStatusResult:
        return summarize_capability_status(
            self.name,
            official_provider=self.official_provider,
            checks=[
                build_provider_status_check(
                    "article_html",
                    OK,
                    "Oxford Academic public article HTML is available through DOI or academic.oup.com landing routes.",
                    details={"mode": "direct_http_html"},
                ),
                build_provider_status_check(
                    PDF_FALLBACK,
                    OK,
                    "Oxford Academic PDF fallback accepts only validated PDF responses; body/all asset requests can save exported PDF images when artifacts are enabled.",
                    details={"mode": "direct_http_pdf"},
                ),
            ],
        )

    def _html_headers(self) -> dict[str, str]:
        return {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "User-Agent": self.user_agent,
        }

    def _asset_headers(self) -> dict[str, str]:
        return {
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            "Referer": "https://academic.oup.com/",
            "User-Agent": self.user_agent,
        }

    def html_candidates(self, doi: str, metadata: Mapping[str, Any]) -> list[str]:
        normalized_doi = normalize_doi(doi)
        candidates: list[str] = []
        for key in ("landing_page_url", "source_url", "url"):
            value = normalize_text(str(metadata.get(key) or ""))
            if (
                oxford_html.is_oxfordacademic_url(value)
                and "/article-pdf/" not in value.lower()
            ):
                extend_unique(candidates, [value])
        if normalized_doi:
            extend_unique(
                candidates, [f"https://doi.org/{quote(normalized_doi, safe='/')}"]
            )
        return candidates

    def pdf_candidates(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        html_text: str | None = None,
        source_url: str | None = None,
    ) -> list[str]:
        return oxford_html.pdf_candidate_urls(
            metadata,
            html_text=html_text,
            source_url=source_url,
            doi=doi,
        )

    def _fetch_article_attempt(
        self,
        doi: str,
        metadata: Mapping[str, Any],
    ) -> OxfordAcademicArticleAttempt:
        candidates = self.html_candidates(doi, metadata)
        last_failure: ProviderFailure | None = None
        for requested_url in candidates:
            try:
                landing = fetch_landing_html(
                    requested_url,
                    transport=self.transport,
                    headers=self._html_headers(),
                    max_redirects=self.landing_max_redirects,
                    request_policy=provider_request_policy(
                        self.name,
                        "direct_html",
                        base=HttpRequestPolicy(follow_redirects=False),
                    ),
                )
            except RequestFailure as exc:
                raise_for_paywall(
                    exc.body,
                    metadata={**metadata, "doi": doi},
                    source_url=str(exc.url or requested_url),
                    provider=self.name,
                )
                last_failure = map_request_failure(exc)
                continue
            content_type = header_value(landing.headers, "content-type", "text/html")
            if "html" not in normalize_text(content_type).lower():
                last_failure = ProviderFailure(
                    NO_RESULT,
                    f"Oxford Academic HTML candidate returned non-HTML content: {content_type or 'unknown'}.",
                )
                continue
            merged_metadata = oxford_html.merge_metadata_with_html(
                metadata,
                landing.html_text,
                landing.final_url,
                doi=doi,
            )
            return OxfordAcademicArticleAttempt(
                doi=normalize_doi(doi),
                requested_url=requested_url,
                final_url=landing.final_url,
                html_text=landing.html_text,
                response_status=landing.status_code or None,
                response_headers=landing.headers,
                metadata=merged_metadata,
            )

        raise last_failure or ProviderFailure(
            NO_RESULT,
            "No Oxford Academic HTML candidates were available.",
        )

    def _fetch_article_html_payload(
        self,
        attempt: OxfordAcademicArticleAttempt,
        *,
        asset_profile: AssetProfile,
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        del context
        raise_for_paywall(
            attempt.html_text,
            metadata=attempt.metadata,
            source_url=attempt.final_url,
            provider=self.name,
        )
        extraction = oxford_html.extract_markdown(
            attempt.html_text,
            attempt.final_url,
            metadata=attempt.metadata,
            asset_profile=asset_profile,
            metadata_already_merged=True,
        )
        diagnostics = HtmlQualityAssessor(self.name).assess(
            extraction.markdown_text,
            extraction.metadata,
            html_text=attempt.html_text,
            structure_html_text=extraction.html_text,
            confirmed_body_sections=extraction.confirmed_body_sections,
            title=str(extraction.metadata.get("title") or ""),
            requested_url=attempt.requested_url,
            final_url=attempt.final_url,
            response_status=attempt.response_status,
            section_hints=extraction.section_hints,
        )
        if not diagnostics.accepted and (
            diagnostics.reason not in {ABSTRACT_ONLY, INSUFFICIENT_BODY}
            or diagnostics.blocking_fallback_signals
            or not (
                extraction.abstract_sections
                or extraction.body_sections
                or extraction.metadata.get("abstract")
                or extraction.metadata.get("references")
            )
        ):
            raise ProviderFailure(NO_RESULT, availability_failure_message(diagnostics))

        content_type = header_value(
            attempt.response_headers, "content-type", "text/html"
        )
        return build_provider_payload(
            provider=self.name,
            route_kind="html" if diagnostics.accepted else ABSTRACT_ONLY,
            route_name="direct_html",
            source_url=attempt.final_url,
            content_type=content_type,
            body=attempt.html_text.encode("utf-8"),
            body_sections=[Section(**s) for s in extraction.body_sections],
            markdown_text=extraction.markdown_text,
            merged_metadata=extraction.metadata,
            diagnostics={
                "availability_diagnostics": diagnostics.to_dict(),
                "extraction": {
                    "abstract_sections": extraction.abstract_sections,
                    "section_hints": extraction.section_hints,
                    "source_mathml_error_count": extraction.source_mathml_error_count,
                },
            },
            reason="Downloaded full text from the Oxford Academic public article HTML route."
            if diagnostics.accepted
            else availability_failure_message(diagnostics),
            extracted_assets=extraction.extracted_assets,
        )

    def _request_pdf_candidate(
        self, url: str, *, referer: str | None = None
    ) -> Mapping[str, Any]:
        headers = default_pdf_headers(self.user_agent, referer=referer)
        maximum_pdf_bytes = pdf_max_bytes()
        current_url = url
        response: Mapping[str, Any] = {}
        request_policy = provider_request_policy(
            self.name,
            "direct_pdf",
            base=HttpRequestPolicy(
                follow_redirects=False,
                max_response_bytes=maximum_pdf_bytes,
                max_compressed_response_bytes=maximum_pdf_bytes,
            ),
        )
        for redirect_count in range(self.landing_max_redirects + 1):
            response = self.transport.request(
                "GET",
                current_url,
                headers=headers,
                request_policy=request_policy,
            )
            response = dict(response)
            response["url"] = urljoin(
                current_url, str(response.get("url") or "").strip() or current_url
            )
            status_code = int(response.get("status_code") or 200)
            location = header_value(response.get("headers"), "location")
            if status_code in REDIRECT_STATUS_CODES and location:
                if redirect_count >= self.landing_max_redirects:
                    break
                current_url = urljoin(str(response["url"]), location)
                continue
            return response
        return response

    def _fetch_pdf_payload(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        source_url: str,
        html_text: str | None,
        html_failure_message: str,
        html_trace_events: Sequence[TraceEvent],
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        candidates = self.pdf_candidates(
            doi,
            metadata,
            html_text=html_text,
            source_url=source_url,
        )
        last_failure: PdfFetchFailure | None = None
        effective_asset_profile = pdf_asset_profile_from_context(context)
        for candidate in candidates:
            try:
                response = self._request_pdf_candidate(candidate, referer=source_url)
                pdf_result = pdf_fetch_result_from_response(
                    response,
                    artifact_dir=None,
                    asset_profile=effective_asset_profile,
                    asset_output_dir=pdf_asset_output_dir(
                        context, asset_profile=effective_asset_profile, doi=doi
                    ),
                    source_url=candidate,
                    final_url=str(response.get("url") or candidate),
                    not_pdf_message=(
                        "Oxford Academic PDF fallback candidate returned an HTML wrapper or other non-PDF content."
                    ),
                    allow_pdf_only=True,
                    expected_identity={
                        "doi": doi,
                        "title": metadata.get("title"),
                    },
                )
            except RequestFailure as exc:
                last_failure = PdfFetchFailure(
                    "pdf_download_failed",
                    f"Failed to download Oxford Academic PDF candidate: {exc}",
                    details={"candidate_url": candidate, "status": exc.status_code},
                )
                continue
            except PdfFetchFailure as exc:
                propagate_paywall(exc)
                last_failure = exc
                continue

            merged_metadata = dict(metadata or {})
            if not merged_metadata.get("doi"):
                merged_metadata["doi"] = normalize_doi(doi)
            return build_provider_payload(
                provider=self.name,
                route_kind=PDF_FALLBACK,
                route_name="direct_pdf",
                source_url=pdf_result.final_url,
                content_type=PDF_MIME_TYPE,
                body=pdf_result.pdf_bytes,
                markdown_text=pdf_result.markdown_text,
                merged_metadata=merged_metadata,
                diagnostics={
                    PDF_FALLBACK: {
                        "candidates": candidates,
                        "source_url": candidate,
                        "final_url": pdf_result.final_url,
                        "html_failure_message": html_failure_message,
                    },
                },
                reason="Downloaded full text from the Oxford Academic public PDF fallback route.",
                suggested_filename=pdf_result.suggested_filename,
                extracted_assets=pdf_fetch_result_assets(pdf_result),
                html_failure_message=html_failure_message,
                needs_local_copy=True,
                warnings=[
                    *pdf_fetch_result_warnings(pdf_result),
                    "Full text was extracted from Oxford Academic PDF fallback after the HTML route was not usable.",
                ],
                trace_events=[
                    *list(html_trace_events),
                    fulltext_event(self.name, "ok", route=PDF_FALLBACK),
                ],
            )

        raise ProviderFailure(
            NO_RESULT,
            (
                last_failure.message
                if last_failure is not None
                else "No Oxford Academic PDF fallback candidates were attempted."
            ),
            warnings=["Oxford Academic PDF fallback was not usable."],
        )

    def fetch_raw_fulltext(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        runtime_context = self._runtime_context(context)
        normalized_doi = normalize_doi(doi)
        article_attempt: OxfordAcademicArticleAttempt | None = None
        article_fetch_failure: ProviderFailure | None = None
        try:
            article_attempt = self._fetch_article_attempt(normalized_doi, metadata)
        except ProviderFailure as exc:
            propagate_paywall(exc)
            article_fetch_failure = exc

        partial_html: list[RawFulltextPayload] = []

        def run_article_html(_state: ProviderWaterfallState) -> RawFulltextPayload:
            if article_fetch_failure is not None:
                raise article_fetch_failure
            assert article_attempt is not None
            payload = self._fetch_article_html_payload(
                article_attempt,
                asset_profile="all",
                context=runtime_context,
            )

            if payload.content.route_kind == ABSTRACT_ONLY:
                partial_html.append(payload)
                raise ProviderFailure(
                    NO_RESULT,
                    payload.content.reason
                    or "Insufficient Oxford Academic article body.",
                )
            return payload

        def run_pdf_fallback(state: ProviderWaterfallState) -> RawFulltextPayload:
            html_failure = state.failure("article_html")
            source_metadata = dict(metadata)
            source_url = ""
            html_text = None
            if article_attempt is not None:
                source_metadata = dict(article_attempt.metadata)
                source_url = article_attempt.final_url
                html_text = article_attempt.html_text
            else:
                for key in ("landing_page_url", "source_url", "url"):
                    candidate = normalize_text(str(source_metadata.get(key) or ""))
                    if candidate:
                        source_url = candidate
                        break
            if not source_metadata.get("doi"):
                source_metadata["doi"] = normalized_doi
            html_failure_message = (
                html_failure.message
                if html_failure is not None
                else "Oxford Academic HTML route failed."
            )
            return self._fetch_pdf_payload(
                normalized_doi,
                source_metadata,
                source_url=source_url,
                html_text=html_text,
                html_failure_message=html_failure_message,
                html_trace_events=state.events,
                context=runtime_context,
            )

        def final_failure(state: ProviderWaterfallState) -> ProviderFailure:
            failures = [
                (
                    "article_html",
                    state.failure("article_html")
                    or ProviderFailure(NO_RESULT, "Oxford Academic HTML route failed."),
                ),
                (
                    "pdf_fallback",
                    state.failure("pdf_fallback")
                    or ProviderFailure(
                        NO_RESULT, "Oxford Academic PDF fallback failed."
                    ),
                ),
            ]
            combined = combine_provider_failures(failures)
            return ProviderFailure(
                combined.code,
                "Oxford Academic full text could not be retrieved. " + combined.message,
                warnings=state.warnings,
                trace=state.events,
            )

        return run_provider_waterfall(
            [
                ProviderWaterfallStep(
                    label="article_html",
                    route_name="direct_html",
                    run=run_article_html,
                    failure_event=fulltext_event(self.name, "fail", route="html"),
                    success_events=(fulltext_event(self.name, "ok", route="html"),),
                    continue_codes=DEFAULT_WATERFALL_CONTINUE_CODES,
                    failure_warning=lambda failure, _state: (
                        f"Oxford Academic HTML route was not usable ({failure.message}); attempting PDF fallback."
                    ),
                ),
                ProviderWaterfallStep(
                    label="pdf_fallback",
                    route_name="direct_pdf",
                    run=run_pdf_fallback,
                    failure_event=fulltext_event(self.name, "fail", route=PDF_FALLBACK),
                    success_events=(
                        fulltext_event(self.name, "ok", route=PDF_FALLBACK),
                    ),
                    continue_codes=DEFAULT_WATERFALL_CONTINUE_CODES,
                ),
                ProviderWaterfallStep(
                    label="retained_html",
                    route_name="direct_html",
                    condition=lambda _state: bool(partial_html),
                    run=lambda _state: partial_html[0],
                    success_events=(fulltext_event(self.name, ABSTRACT_ONLY),),
                ),
            ],
            doi=doi,
            metadata=metadata,
            context=context,
            client=self,
            final_failure_factory=final_failure,
        )

    def html_to_markdown(
        self,
        html_text: str,
        source_url: str,
        *,
        metadata: Mapping[str, Any],
        context: RuntimeContext,
    ) -> tuple[str, Mapping[str, Any]]:
        merged = oxford_html.merge_metadata_with_html(metadata, html_text, source_url)
        payload = self._fetch_article_html_payload(
            OxfordAcademicArticleAttempt(
                str(merged.get("doi") or ""),
                source_url,
                source_url,
                html_text,
                None,
                {},
                merged,
            ),
            asset_profile="all",
            context=context,
        )
        content = payload.content
        return str(content.markdown_text or ""), {
            **content.diagnostics["extraction"],
            "body_sections": [asdict(s) for s in content.body_sections or []],
            "merged_metadata": content.merged_metadata,
            "availability_diagnostics": content.diagnostics["availability_diagnostics"],
            "extracted_assets": content.extracted_assets,
        }

    def to_article_model(
        self,
        metadata: Mapping[str, Any],
        raw_payload: RawFulltextPayload,
        *,
        downloaded_assets: list[Mapping[str, Any]] | None = None,
        asset_failures: list[Mapping[str, Any]] | None = None,
        context: RuntimeContext | None = None,
    ):
        content = self.ensure_html_markdown(
            raw_payload, metadata, context=self._runtime_context(context)
        ).content
        route = normalize_text(
            content.route_kind if content is not None else ""
        ).lower()
        source: SourceKind = (
            "oxfordacademic_pdf" if route == PDF_FALLBACK else "oxfordacademic_html"
        )
        merged_metadata = dict(
            (content.merged_metadata if content is not None else None)
            or raw_payload.content.merged_metadata
            or metadata
            or {}
        )
        markdown_text = str(
            (content.markdown_text if content is not None else "") or ""
        )
        if not markdown_text:
            return metadata_only_article(
                source=source,
                metadata=merged_metadata,
                doi=normalize_doi(str(merged_metadata.get("doi") or "")) or None,
                warnings=list(raw_payload.warnings),
                trace=raw_payload.trace,
            )
        diagnostics = dict(content.diagnostics if content is not None else {})
        extraction_candidate = diagnostics.get("extraction")
        extraction: Mapping[str, Any] = (
            extraction_candidate if isinstance(extraction_candidate, Mapping) else {}
        )
        availability = diagnostics.get("availability_diagnostics")
        assets = _merge_oxford_assets(
            list(content.extracted_assets or extraction.get("extracted_assets") or []),
            list(downloaded_assets or []),
        )
        abstract_sections = list(extraction.get("abstract_sections") or [])
        body_sections = content.body_sections
        if body_sections is None and isinstance(extraction.get("body_sections"), list):
            body_sections = [Section(**item) for item in extraction["body_sections"]]
        if source == "oxfordacademic_html" and body_sections is None:
            markdown_text = rewrite_markdown_asset_links(markdown_text, assets)
        if isinstance(extraction.get("merged_metadata"), Mapping):
            merged_metadata.update(extraction["merged_metadata"])
        article = article_from_markdown(
            source=source,
            metadata=merged_metadata,
            doi=normalize_doi(str(merged_metadata.get("doi") or "")) or None,
            markdown_text=markdown_text,
            abstract_sections=abstract_sections,
            body_sections=body_sections,
            quality_flags=[QUALITY_FLAG_RETAINED_SOURCE_SECTIONS]
            if route == ABSTRACT_ONLY
            or (
                isinstance(availability, Mapping)
                and availability.get("reason") in {ABSTRACT_ONLY, INSUFFICIENT_BODY}
                and body_sections is not None
            )
            else None,
            section_hints=list(extraction.get("section_hints") or []),
            assets=assets,
            warnings=[
                *list(raw_payload.warnings),
                *oxford_html.source_mathml_warnings(
                    int(extraction.get("source_mathml_error_count") or 0)
                ),
            ],
            trace=raw_payload.trace,
            availability_diagnostics=availability
            if isinstance(availability, Mapping)
            else None,
            allow_downgrade_from_diagnostics=True,
        )
        if asset_failures:
            article.quality.asset_failures = [dict(item) for item in asset_failures]
        return article

    def download_related_assets(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        raw_payload: RawFulltextPayload,
        output_dir: Path | None,
        *,
        asset_profile: AssetProfile = "all",
        context: RuntimeContext | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        if output_dir is None or asset_profile == "none":
            return empty_asset_results()
        if context is None:
            with self._runtime_context(None, output_dir=output_dir) as owned:
                return self.download_related_assets(
                    doi,
                    metadata,
                    raw_payload,
                    output_dir,
                    asset_profile=asset_profile,
                    context=owned,
                )
        content = raw_payload.content
        route = normalize_text(
            content.route_kind if content is not None else ""
        ).lower()
        if route == PDF_FALLBACK:
            return empty_asset_results()
        extracted_assets = filter_assets_for_profile(
            list(content.extracted_assets if content is not None else []),
            asset_profile=asset_profile,
        )
        if not extracted_assets:
            return empty_asset_results()
        body_assets, supplementary_assets = split_body_and_supplementary_assets(
            extracted_assets
        )
        body_images = [
            dict(item)
            for item in body_assets
            if normalize_text(
                str(item.get("kind") or item.get("asset_type") or "")
            ).lower()
            in {"figure", "formula", "table"}
        ]
        merged_metadata = content.merged_metadata if content is not None else None
        article_id = (
            normalize_doi(str((merged_metadata or {}).get("doi") or doi or ""))
            or normalize_text(str(metadata.get("title") or ""))
            or raw_payload.content.source_url
        )
        concurrency = resolve_asset_download_concurrency(context.env)
        options = AssetDownloadOptions(
            headers=self._asset_headers(),
            asset_download_concurrency=concurrency,
            fetch_policy="direct_then_browser",
            document_fetcher=_OxfordBrowserAssetFetcher(
                context,
                doi,
                getattr(
                    self.transport, "remote_url_policy", DEFAULT_SAFE_REMOTE_URL_POLICY
                ),
            ),
            browser_recovery_filter=_oxford_asset_recovery_allowed,
            batch_browser_recovery=True,
            provider_name=self.name,
            runtime_context=context,
        )
        body_result = (
            download_assets(
                FIGURE_KIND,
                self.transport,
                article_id=article_id,
                assets=body_images,
                output_dir=output_dir,
                user_agent=self.user_agent,
                asset_profile=asset_profile,
                options=options,
            )
            if body_images
            else empty_asset_results()
        )
        for asset in body_result["assets"]:
            if (
                asset.get("kind") == "figure"
                and asset.get("download_tier") == "preview"
            ):
                asset["preview_accepted"] = False
                asset["recovery_attempts"] = [
                    *list(asset.get("recovery_attempts") or []),
                    {
                        "provider": self.name,
                        "stage": "preview_fallback",
                        "outcome": "ok",
                        "reason": "full_size_unavailable",
                    },
                ]
        supplementary_result = (
            download_assets(
                SUPPLEMENTARY_KIND,
                self.transport,
                article_id=article_id,
                assets=supplementary_assets,
                output_dir=output_dir,
                user_agent=self.user_agent,
                asset_profile=asset_profile,
                options=options,
            )
            if supplementary_assets and asset_profile == "all"
            else empty_asset_results()
        )
        return {
            "assets": [
                *list(body_result.get("assets") or []),
                *list(supplementary_result.get("assets") or []),
            ],
            "asset_failures": [
                *list(body_result.get("asset_failures") or []),
                *list(supplementary_result.get("asset_failures") or []),
            ],
        }

    def describe_artifacts(
        self,
        raw_payload: RawFulltextPayload,
        *,
        downloaded_assets: list[Mapping[str, Any]] | None = None,
        asset_failures: list[Mapping[str, Any]] | None = None,
    ) -> ProviderArtifacts:
        content = raw_payload.content
        text_only = (
            normalize_text(content.route_kind if content is not None else "").lower()
            == PDF_FALLBACK
        )
        pdf_assets = list(
            content.extracted_assets if content is not None and text_only else []
        )
        return ProviderArtifacts(
            assets=[
                dict(item) for item in [*pdf_assets, *list(downloaded_assets or [])]
            ],
            asset_failures=[dict(item) for item in (asset_failures or [])],
            allow_related_assets=not text_only,
            text_only=text_only and not pdf_assets,
            skip_trace=[download_event("oxfordacademic_assets_skipped_text_only")]
            if text_only and not pdf_assets
            else [],
        )


__all__ = ["OxfordAcademicClient"]


PROVIDER_BUNDLE = ProviderBundle(
    client_factory=OxfordAcademicClient,
    catalog=_PROVIDER_DEFINITION.catalog,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        noise_profile=_PROVIDER_DEFINITION.noise_profile,
        cleanup=ProviderCleanupRules(
            extraction_cleanup_selectors=oxford_html.OXFORDACADEMIC_EXTRACTION_CLEANUP_SELECTORS,
        ),
        assets=ProviderAssetRules(
            supplementary_text_tokens=oxford_html.OXFORDACADEMIC_SUPPLEMENTARY_TEXT_TOKENS,
        ),
        availability=AvailabilityPolicy(
            name="oxfordacademic",
            site_rule_overrides=oxford_html.OXFORDACADEMIC_SITE_RULE_OVERRIDES,
        ),
    ),
    sources=_PROVIDER_DEFINITION.sources,
)

"""Springer HTML provider client."""

from __future__ import annotations

import math
import re
import urllib.parse
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from contextvars import copy_context
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from time import monotonic, perf_counter
from typing import Any, Literal, cast

from bs4 import BeautifulSoup, Tag

from ..common_patterns import (
    EXTENDED_DATA_TABLE_PREFIX_PATTERN,
    TABLE_LABEL_PREFIX_PATTERN,
    table_label_prefix_for_match,
)
from ..config import build_publisher_user_agent
from ..extraction.html.assets import html_asset_identity_key
from ..extraction.html.assets.identity import html_asset_is_supplementary
from ..extraction.html.assets.requester import (
    build_cookie_seeded_opener,
    request_with_opener,
)
from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.figure_links import rewrite_inline_figure_links
from ..extraction.html.landing import (
    LandingHtmlFetchResult,
    fetch_landing_response,
    landing_response_url,
)
from ..extraction.html.parsing import choose_parser
from ..extraction.html.provider_rules import (
    SPRINGER_NATURE_DISPLAY_FORMULA_SELECTORS,
    SPRINGER_NATURE_FORMULA_CONTAINER_TOKENS,
    SPRINGER_NATURE_MARKDOWN_PROMO_TOKENS,
    SPRINGER_NATURE_SUPPLEMENTARY_TEXT_TOKENS,
    ProviderAssetRules,
    ProviderCleanupRules,
    ProviderFormulaRules,
    ProviderHeadingRules,
    ProviderHtmlRules,
)
from ..extraction.html.shared import short_text
from ..extraction.html.signals import summarize_html
from ..extraction.html.tables import (
    render_table_markdown,
)
from ..failure import FailureDiagnostics
from ..http import (
    DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
    PDF_MIME_TYPE,
    HttpTransport,
    RequestErrorCategory,
    RequestFailure,
    redact_url_for_diagnostics,
)
from ..http.transport import request_cancel_check, request_timeout_limit
from ..markdown.images import render_markdown_image
from ..metadata.types import ProviderMetadata
from ..models import AssetProfile, article_from_markdown, metadata_only_article
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..models.schema import Section, SupplementaryResult
from ..page_diagnostics import PageDiagnosticRequest, capture_page_diagnostic
from ..publisher_identity import normalize_doi, validate_extracted_identity
from ..quality.access_boundary import propagate_paywall, raise_for_paywall
from ..quality.html_availability import (
    HtmlQualityAssessor,
    availability_failure_message,
)
from ..quality.html_signals import SPRINGER_AVAILABILITY_OVERRIDES
from ..reason_codes import (
    ABSTRACT_ONLY,
    AWS_WAF_CHALLENGE,
    CLOUDFLARE_CHALLENGE,
    ERROR,
    FULLTEXT,
    IDENTITY_MISMATCH,
    NO_ACCESS,
    NO_RESULT,
    NOT_SUPPORTED,
    OK,
    PDF_FALLBACK,
    PUBLISHER_ACCESS_DENIED,
    PUBLISHER_PAYWALL,
    REDIRECTED_TO_ABSTRACT,
)
from ..runtime import RuntimeContext
from ..timeouts import DEFAULT_ARTICLE_AUXILIARY_TIMEOUT_SECONDS
from ..tracing import (
    TraceContext,
    TraceEvent,
    download_event,
    extend_trace,
    fulltext_event,
    merge_trace,
    trace_event,
)
from ..utils import (
    choose_public_landing_page_url,
    dedupe_authors,
    empty_asset_results,
    extend_unique,
    normalize_text,
)
from . import _springer_assets, _springer_authors, _springer_dom, _springer_markdown
from ._asset_retry import (
    AssetRetryPolicy,
    is_retryable_asset_failure,
    merge_asset_retry_results,
)
from ._definitions import PROVIDER_DEFINITIONS
from ._payloads import build_provider_payload
from ._pdf_candidates import build_springer_pdf_candidates
from ._pdf_common import (
    pdf_asset_output_dir,
    pdf_asset_profile_from_context,
    pdf_fetch_result_assets,
    pdf_fetch_result_timings,
    pdf_fetch_result_warnings,
)
from ._pdf_fallback import PdfFallbackStrategy, PdfFetchFailure, fetch_pdf_over_http
from ._registry import ProviderBundle
from ._springer_dom import promote_springer_media_url_to_full_size
from ._springer_sections import (
    article_asset_sections,
    article_content_roots,
    mark_article_sources,
    prepare_article_scope,
)
from ._waterfall import (
    DEFAULT_WATERFALL_CONTINUE_CODES,
    ProviderWaterfallState,
    ProviderWaterfallStep,
    run_provider_waterfall,
)
from .base import (
    PreparedFetchResultPayload,
    ProviderArtifacts,
    ProviderClient,
    ProviderContent,
    ProviderFailure,
    ProviderStatusResult,
    RawFulltextPayload,
    build_provider_status_check,
    combine_provider_failures,
    map_request_failure,
    summarize_capability_status,
)
from .supplementary import (
    finalize_supplementary_archive,
    inspect_springer_landing,
    supplementary_result_from_index,
)

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["springer"]

MARKDOWN_TEXT_KEY = "markdown_text"
SPRINGER_FETCH_RESULT_WARNINGS_KEY = "springer_fetch_result_warnings"
SPRINGER_ACCESS_BOUNDARY_REASON_CODES = frozenset(
    {
        AWS_WAF_CHALLENGE,
        CLOUDFLARE_CHALLENGE,
        PUBLISHER_ACCESS_DENIED,
        PUBLISHER_PAYWALL,
        REDIRECTED_TO_ABSTRACT,
    }
)
# Springer table pages include normal and Extended Data labels. The regex stays
# provider-owned because it uses named captures consumed by table-page fallback.
SPRINGER_TABLE_LABEL_PATTERN = re.compile(
    rf"\b(?P<prefix>{EXTENDED_DATA_TABLE_PREFIX_PATTERN}|{TABLE_LABEL_PREFIX_PATTERN})"
    r"\.?\s*(?P<number>\d+[A-Za-z]?)\b",
    flags=re.IGNORECASE,
)
SPRINGER_IMAGE_URL_PATTERN = re.compile(
    r"\.(?:avif|gif|jpe?g|png|tiff?|webp)(?:[?#]|$)", flags=re.IGNORECASE
)
SPRINGER_INLINE_TABLE_SELECTORS = (
    "[data-test='inline-table']",
    ".c-article-table",
)
SPRINGER_TABLE_LINK_SELECTORS = (
    "a[data-test='table-link']",
    "a[href*='/tables/']",
)
SPRINGER_TABLE_CAPTION_SELECTORS = (
    "[data-test='table-caption'], [data-paper-fetch-table-caption]",
    ".c-article-table__figcaption",
    ".c-article-satellite-title",
    "figcaption",
)


@dataclass
class SpringerHtmlAttempt:
    normalized_doi: str
    landing_url: str
    response: Mapping[str, Any]
    response_url: str
    html_text: str
    merged_metadata: dict[str, Any]
    warnings: list[str]
    markdown_text: str
    abstract_sections: list[dict[str, Any]]
    section_hints: list[dict[str, Any]]
    extracted_authors: list[str]
    extracted_references: list[dict[str, Any]]
    inline_table_assets: list[dict[str, Any]]
    diagnostics: Any
    site_family: str
    body_sections: list[Section] | None = None
    body_markdown: str | None = None
    asset_body_html: str = ""
    asset_supplementary_html: str = ""
    asset_source_data_html: str = ""
    identity_evidence: dict[str, str | None] = field(default_factory=dict)
    trace: list[TraceEvent] = field(default_factory=list)
    landing: LandingHtmlFetchResult | None = None


@dataclass(frozen=True)
class SpringerSiteFamilyProfile:
    """Internal site-family routing without changing provider identity."""

    name: str
    domains: tuple[str, ...]
    doi_prefixes: tuple[str, ...]


def _raise_for_springer_paywall(html_text, **kwargs):
    if isinstance(html_text, bytes):
        html_text = html_text.decode("utf-8", errors="replace")
    return raise_for_paywall(_springer_dom.access_check_html(html_text), **kwargs)


def springer_cookie_error(url: str) -> bool:
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    return "cookies_not_supported" in query.get("error", [])


def _springer_html_failure_code(reason: str | None) -> str:
    return NO_ACCESS if reason in SPRINGER_ACCESS_BOUNDARY_REASON_CODES else NO_RESULT


SPRINGER_SITE_FAMILY_PROFILES = (
    SpringerSiteFamilyProfile(
        name="nature",
        domains=("nature.com",),
        doi_prefixes=("10.1038/",),
    ),
    SpringerSiteFamilyProfile(
        name="springerlink",
        domains=("link.springer.com", "springer.com"),
        doi_prefixes=("10.1007/",),
    ),
    SpringerSiteFamilyProfile(
        name="bmc",
        domains=("biomedcentral.com",),
        doi_prefixes=("10.1186/",),
    ),
)
UNKNOWN_SPRINGER_SITE_FAMILY = SpringerSiteFamilyProfile(
    name="unknown",
    domains=(),
    doi_prefixes=(),
)


def springer_site_family_profile(
    source_url: str | None,
    doi: str | None = None,
) -> SpringerSiteFamilyProfile:
    host = normalize_text(urllib.parse.urlparse(source_url or "").hostname).lower()
    normalized_doi = normalize_doi(doi or "")
    for profile in SPRINGER_SITE_FAMILY_PROFILES:
        if any(
            host == domain or host.endswith(f".{domain}") for domain in profile.domains
        ):
            return profile
    for profile in SPRINGER_SITE_FAMILY_PROFILES:
        if any(normalized_doi.startswith(prefix) for prefix in profile.doi_prefixes):
            return profile
    return UNKNOWN_SPRINGER_SITE_FAMILY


def _springer_asset_retry_key(asset: Mapping[str, Any]) -> tuple[Any, ...]:
    if asset.get("anchor_key"):
        return (asset.get("kind"), asset["anchor_key"])
    identity = normalize_text(html_asset_identity_key(asset))
    canonical_identity = promote_springer_media_url_to_full_size(identity)
    return (normalize_text(canonical_identity or identity),)


SPRINGER_ASSET_RETRY_POLICY = AssetRetryPolicy(
    name="springer",
    key_fn=_springer_asset_retry_key,
    retryable_failure=is_retryable_asset_failure,
)


def _filter_springer_assets_for_profile(
    assets: Sequence[Mapping[str, Any]] | None,
    *,
    asset_profile: AssetProfile,
) -> list[dict[str, Any]]:
    if asset_profile == "none":
        return []

    filtered: list[dict[str, Any]] = []
    for item in assets or []:
        asset = dict(item)
        if asset_profile != "all":
            kind = normalize_text(str(asset.get("kind") or "")).lower()
            section = normalize_text(str(asset.get("section") or "")).lower()
            if kind == "supplementary" or section in {"supplementary", "appendix"}:
                continue
        filtered.append(asset)
    return filtered


def _springer_extraction_diagnostics_payload(
    attempt: SpringerHtmlAttempt,
) -> dict[str, Any]:
    return {
        "site_family": attempt.site_family,
        "identity_evidence": attempt.identity_evidence,
        "route_profile": {
            "provider": "springer",
            "site_family": attempt.site_family,
            "route": "html",
        },
        "availability_diagnostics": attempt.diagnostics.to_dict(),
        "extraction": {
            "abstract_text": normalize_text(attempt.abstract_sections[0]["text"])
            if attempt.abstract_sections
            else None,
            **(
                {"body_markdown": attempt.body_markdown}
                if attempt.body_markdown is not None and attempt.body_sections is None
                else {}
            ),
            "abstract_sections": list(attempt.abstract_sections),
            "section_hints": list(attempt.section_hints),
            "extracted_authors": list(attempt.extracted_authors),
            "references": list(attempt.extracted_references),
            "inline_table_assets": list(attempt.inline_table_assets),
        },
    }


def _cached_springer_html_payload(
    context: RuntimeContext,
    html_text: str,
    source_url: str,
) -> dict[str, Any]:
    key = context.build_parse_cache_key(
        provider="springer",
        role="html_payload",
        source=source_url,
        body=html_text,
        parser=f"BeautifulSoup:{choose_parser()}",
    )
    return context.get_or_set_parse_cache(
        key,
        lambda: _springer_markdown.extract_html_payload(
            html_text,
            source_url=source_url,
        ),
        copy_value=True,
    )


def _cached_springer_scoped_assets(
    context: RuntimeContext,
    body_html: str,
    source_url: str,
    *,
    supplementary_html_text: str | None,
    source_data_html_text: str | None,
    asset_profile: AssetProfile,
) -> list[dict[str, Any]]:
    cache_body = "\n<!-- scope -->\n".join(
        [body_html, supplementary_html_text or "", source_data_html_text or ""]
    )
    key = context.build_parse_cache_key(
        provider="springer",
        role="html_assets",
        source=source_url,
        body=cache_body,
        parser=f"BeautifulSoup:{choose_parser()}",
        config={"asset_profile": asset_profile},
    )
    return context.get_or_set_parse_cache(
        key,
        lambda: _springer_assets.extract_scoped_html_assets(
            body_html,
            source_url,
            asset_profile=asset_profile,
            supplementary_html_text=supplementary_html_text,
            source_data_html_text=source_data_html_text,
        ),
        copy_value=True,
    )


def _springer_html_payload_from_attempt(
    attempt: SpringerHtmlAttempt,
    *,
    trace_events: list[TraceEvent],
    reason: str,
    extracted_assets: list[dict[str, Any]] | None = None,
    supplementary: SupplementaryResult | None = None,
) -> RawFulltextPayload:
    content_type = _springer_response_content_type(attempt.response) or "text/html"
    return build_provider_payload(
        provider="springer",
        route_kind="html",
        route_name="direct_html",
        source_url=attempt.response_url,
        content_type=content_type,
        body=attempt.response["body"],
        markdown_text=attempt.markdown_text,
        body_sections=attempt.body_sections,
        merged_metadata=attempt.merged_metadata,
        diagnostics={
            **_springer_extraction_diagnostics_payload(attempt),
            **(
                {"springer_supplementary": asdict(supplementary)}
                if supplementary is not None
                else {}
            ),
        },
        reason=reason,
        extracted_assets=extracted_assets,
        warnings=list(attempt.warnings),
        trace_events=[*attempt.trace, *trace_events],
        needs_local_copy=False,
    )


def _springer_html_unusable_warning(failure: ProviderFailure) -> str:
    return f"Springer HTML route was not usable ({failure.message}); attempting PDF fallback."


def _springer_fulltext_failure_message(*, html_message: str, pdf_message: str) -> str:
    return (
        "Springer full text could not be retrieved via HTML or PDF fallback. "
        f"HTML failure: {html_message} PDF failure: {pdf_message}"
    )


def _springer_fetch_result_recovery_warnings(
    prepared: PreparedFetchResultPayload,
    html_failure: ProviderFailure,
) -> list[str]:
    warnings = list(prepared.context.get(SPRINGER_FETCH_RESULT_WARNINGS_KEY) or [])
    extend_unique(warnings, html_failure.warnings)
    extend_unique(warnings, [_springer_html_unusable_warning(html_failure)])
    return warnings


def _springer_accepted_html_not_fulltext_message(content_kind: str) -> str:
    if content_kind == ABSTRACT_ONLY:
        return "Springer HTML route only exposed abstract-level content after markdown extraction."
    return "Springer HTML route did not produce usable full text after markdown extraction."


def _springer_fallback_attempt(
    *,
    normalized_doi: str,
    landing_url: str,
    response_url: str,
    html_text: str,
    merged_metadata: Mapping[str, Any],
    attempt: SpringerHtmlAttempt | None = None,
) -> SpringerHtmlAttempt:
    if attempt is not None:
        return attempt
    return SpringerHtmlAttempt(
        normalized_doi=normalized_doi,
        landing_url=landing_url,
        response={"headers": {}, "body": html_text.encode("utf-8")},
        response_url=response_url,
        html_text=html_text,
        merged_metadata=dict(merged_metadata),
        warnings=[],
        markdown_text="",
        abstract_sections=[],
        section_hints=[],
        extracted_authors=[],
        extracted_references=[],
        inline_table_assets=[],
        diagnostics=None,
        site_family=springer_site_family_profile(
            response_url,
            normalized_doi,
        ).name,
        asset_source_data_html="",
    )


def _finalize_springer_abstract_only_article(
    article, *, warnings: list[str] | None = None
):
    extend_trace(
        article.trace,
        [fulltext_event("springer", ABSTRACT_ONLY)],
    )
    extend_unique(article.quality.warnings, list(warnings or []))
    return article


def _springer_strip_table_label(text: str, label: str) -> str:
    label_text = normalize_text(label).rstrip(".")
    if not label_text:
        return normalize_text(text)
    stripped = re.sub(rf"^{re.escape(label_text)}\.?\s*", "", text, flags=re.IGNORECASE)
    return normalize_text(stripped).lstrip(".:;,-) ]")


def _springer_table_label(node: Tag | BeautifulSoup, *, fallback: str = "Table") -> str:
    for selector in SPRINGER_TABLE_CAPTION_SELECTORS:
        candidate = node.select_one(selector)
        if isinstance(candidate, Tag):
            text = short_text(candidate)
            match = SPRINGER_TABLE_LABEL_PATTERN.search(text)
            if match:
                return f"{table_label_prefix_for_match(match.group('prefix'))} {match.group('number')}."
    if isinstance(node, BeautifulSoup) and isinstance(node.title, Tag):
        match = SPRINGER_TABLE_LABEL_PATTERN.search(short_text(node.title))
        if match:
            return f"{table_label_prefix_for_match(match.group('prefix'))} {match.group('number')}."
    match = SPRINGER_TABLE_LABEL_PATTERN.search(short_text(node))
    if match:
        return f"{table_label_prefix_for_match(match.group('prefix'))} {match.group('number')}."
    return fallback


def _springer_table_caption(node: Tag | BeautifulSoup, label: str) -> str:
    for selector in SPRINGER_TABLE_CAPTION_SELECTORS:
        candidate = node.select_one(selector)
        if isinstance(candidate, Tag):
            text = _springer_strip_table_label(short_text(candidate), label)
            if text:
                return text
    if isinstance(node, BeautifulSoup) and isinstance(node.title, Tag):
        text = _springer_strip_table_label(short_text(node.title), label)
        if text:
            return text
    return ""


def _springer_table_label_heading(label: str) -> str:
    return normalize_text(label).rstrip(".") or "Table"


def _springer_extended_data_table_number(label: str) -> str:
    normalized_label = normalize_text(label).lower().rstrip(".")
    match = re.match(
        rf"^{EXTENDED_DATA_TABLE_PREFIX_PATTERN}\s+(\d+[a-z]?)\b", normalized_label
    )
    return match.group(1) if match else ""


def _springer_table_page_number(table_url: str) -> str:
    path = urllib.parse.urlparse(table_url).path
    match = re.search(r"/tables/(\d+[A-Za-z]?)(?:/)?$", path)
    return match.group(1).lower() if match else ""


def _springer_allows_extended_data_table_image_fallback(
    label: str, table_url: str
) -> bool:
    label_number = _springer_extended_data_table_number(label)
    table_page_number = _springer_table_page_number(table_url)
    # The URL numbers pages, while the label numbers Extended Data tables.
    return bool(label_number and table_page_number)


def _springer_response_content_type(response: Mapping[str, Any]) -> str:
    headers = response.get("headers") or {}
    if not isinstance(headers, Mapping):
        return ""
    return normalize_text(
        str(headers.get("content-type") or headers.get("Content-Type") or "")
    )


def _decoded_springer_html(
    context: RuntimeContext, body: bytes, source_url: str, content_type: str
) -> str:
    key = context.build_parse_cache_key(
        provider="springer",
        role="decoded_html",
        source=source_url,
        body=body,
        parser="decode_html",
        config={"content_type": content_type},
    )
    return context.get_or_set_parse_cache(
        key, lambda: _springer_dom.decode_html(body, content_type=content_type)
    )


def _springer_html_timing(component: str, started: float, outcome: str) -> TraceEvent:
    return trace_event(
        "fulltext",
        component,
        outcome,
        context=TraceContext(
            provider="springer",
            route="direct_html",
            duration_ms=round((perf_counter() - started) * 1000, 3),
        ),
    )


def _springer_looks_like_image_response(
    response: Mapping[str, Any], response_url: str
) -> bool:
    content_type = _springer_response_content_type(response).lower()
    if content_type.startswith("image/"):
        return True
    return bool(SPRINGER_IMAGE_URL_PATTERN.search(normalize_text(response_url)))


def _springer_table_image_asset(
    *,
    label: str,
    caption: str,
    image_url: str,
    page_url: str,
) -> dict[str, Any]:
    heading = _springer_table_label_heading(label)
    asset = {
        "kind": "table",
        "heading": heading,
        "caption": normalize_text(caption),
        "url": image_url,
        "section": "supplementary"
        if _springer_extended_data_table_number(label)
        else "body",
    }
    if image_url:
        asset["full_size_url"] = image_url
    if page_url and page_url != image_url:
        asset["figure_page_url"] = page_url
    return asset


def _springer_table_image_markdown(asset: Mapping[str, Any], *, label: str) -> str:
    heading = normalize_text(
        str(asset.get("heading") or "")
    ) or _springer_table_label_heading(label)
    image_url = normalize_text(
        str(asset.get("url") or asset.get("full_size_url") or "")
    )
    caption = normalize_text(str(asset.get("caption") or ""))
    if not image_url:
        return ""
    lines = [render_markdown_image("table", heading, image_url)]
    label_text = normalize_text(label) or f"{heading}."
    caption_line = f"**{label_text}** {caption}".strip()
    if caption_line:
        lines.extend(["", caption_line])
    return "\n".join(lines)


def _springer_degraded_table_placeholder(
    label: str, reason: str, caption: str, table_url: str
) -> str:
    label_text = normalize_text(label) or "Table"
    source = " ".join(filter(None, (caption, f"[Full table]({table_url})")))
    return (
        f"**{label_text}** {source} [Table body unavailable: {normalize_text(reason)}]"
    )


def _springer_inline_table_nodes(soup: Tag) -> list[Tag]:
    selector = ", ".join(SPRINGER_INLINE_TABLE_SELECTORS)
    nodes = list(soup.select(selector))
    if soup.css.match(selector):
        nodes.insert(0, soup)
    return nodes


def _springer_table_article(url: str) -> tuple[str, str]:
    page = urllib.parse.urlsplit(url)
    path = urllib.parse.unquote(page.path.rsplit("/tables/", 1)[0]).rstrip("/")
    host = page.netloc.lower()
    if host in {"nature.com", "www.nature.com"}:
        host = "www.nature.com"
        path = path.replace("/articles/10.1038/", "/articles/", 1)
    return host, path


def _springer_inline_table_url(node: Tag, source_url: str) -> str:
    article = _springer_table_article(source_url)
    for selector in SPRINGER_TABLE_LINK_SELECTORS:
        for link in node.select(selector):
            href = str(link.get("href") or "").strip()
            url, _fragment = urllib.parse.urldefrag(
                urllib.parse.urljoin(source_url, href)
            )
            if (
                urllib.parse.urlsplit(url).scheme in {"http", "https"}
                and _springer_table_article(url) == article
                and _springer_table_page_number(url)
            ):
                return url
    return ""


class SpringerClient(ProviderClient):
    name = "springer"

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
                    "html_route",
                    OK,
                    "Springer direct HTML route is available.",
                    details={"mode": "direct_html"},
                ),
            ],
        )

    def _headers(self) -> dict[str, str]:
        return {
            "Accept": "text/html,application/xhtml+xml",
            "User-Agent": self.user_agent,
        }

    def _html_failure_diagnostics(
        self,
        attempt: SpringerHtmlAttempt,
        *,
        context: RuntimeContext,
        failure_code: str,
        stage: str,
    ) -> FailureDiagnostics:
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
        return FailureDiagnostics(
            provider=self.name,
            route="html",
            stage=stage,
            http_status=response_status,
            details=details,
        )

    def _fetch_html_landing(
        self,
        landing_url: str,
        *,
        context: RuntimeContext,
        trace: list[TraceEvent] | None = None,
    ) -> LandingHtmlFetchResult:
        started = perf_counter()
        try:
            response, final_url = self._fetch_html_response(
                landing_url, context=context
            )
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
        self,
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
                        retry_on_transient=True,
                    )
                else:
                    opener = build_cookie_seeded_opener(
                        [],
                        headers=self._headers(),
                        timeout=timeout,
                        cancel_check=context.cancel_check,
                        force=True,
                    )
                    if opener is None:  # pragma: no cover - force=True is invariant.
                        raise RuntimeError(
                            "Springer cookie-aware opener was not created."
                        )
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
                        discovery_deadline is not None
                        and monotonic() >= discovery_deadline
                    )
                ):
                    return response, final_url
                if discovery_deadline is not None:
                    continue
                _raise_for_springer_paywall(
                    _springer_dom.decode_html(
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

    def _fetch_table_page(
        self, table_url: str, context: RuntimeContext
    ) -> tuple[tuple[Mapping[str, Any], str] | ProviderFailure, TraceEvent]:
        started = perf_counter()
        cancel_token = request_cancel_check.set(context.cancel_check)
        timeout_token = request_timeout_limit.set(context.remaining_seconds)
        try:
            try:
                result = self._fetch_html_response(
                    table_url, context=context, table_page=True
                )
            except ProviderFailure as exc:
                return exc, _springer_html_timing(
                    "springer_table_page", started, "fail"
                )
            return result, _springer_html_timing("springer_table_page", started, "ok")
        finally:
            request_timeout_limit.reset(timeout_token)
            request_cancel_check.reset(cancel_token)

    def _render_table_page_markdown(
        self,
        table_url: str,
        *,
        fallback_label: str,
        fallback_caption: str,
        allow_image_asset: bool,
        fetched: tuple[Mapping[str, Any], str] | ProviderFailure,
    ) -> tuple[str, str | None, dict[str, Any] | None]:
        if isinstance(fetched, ProviderFailure):
            propagate_paywall(fetched)
            reason = f"Springer inline table supplement for {fallback_label} could not be fetched ({fetched.code}: {fetched.message})."
            return (
                _springer_degraded_table_placeholder(
                    fallback_label, reason, fallback_caption, table_url
                ),
                reason,
                None,
            )
        response, response_url = fetched

        if allow_image_asset and _springer_looks_like_image_response(
            response, response_url
        ):
            asset = _springer_table_image_asset(
                label=fallback_label,
                caption=fallback_caption,
                image_url=response_url,
                page_url=table_url,
            )
            return (
                _springer_table_image_markdown(asset, label=fallback_label),
                None,
                asset,
            )

        table_html = _springer_dom.decode_html(
            response["body"],
            content_type=_springer_response_content_type(response),
        )
        _raise_for_springer_paywall(
            table_html, source_url=response_url, provider=self.name
        )
        if _springer_table_article(response_url) != _springer_table_article(
            table_url
        ) or _springer_table_page_number(response_url) != _springer_table_page_number(
            table_url
        ):
            reason = f"Springer inline table supplement for {fallback_label} did not return the requested table page."
            return (
                _springer_degraded_table_placeholder(
                    fallback_label, reason, fallback_caption, table_url
                ),
                reason,
                None,
            )
        soup = BeautifulSoup(table_html, choose_parser())
        from ..extraction.html.object_links import prepare_retained_object_links

        prepare_retained_object_links(soup, response_url)
        from ._html_section_markdown import render_retained_text_from_html

        footers = soup.select(
            ".c-article-table-footer, .c-article-table__footer, .c-article-table-footnote, .c-article-table__footnote"
        )
        notes = "".join(
            "\n\n" + render_retained_text_from_html(footer, source_url=response_url)
            for footer in footers
            if not any(parent in footers for parent in footer.parents)
        )
        table = soup.select_one(".c-article-table-container table, table")
        if isinstance(table, Tag):
            container = table.find_parent("figure")
            if not isinstance(container, Tag):
                container = table.find_parent(
                    "div", attrs={"data-container-section": "table"}
                )
            label = _springer_table_label(container or soup, fallback=fallback_label)
            caption = (
                _springer_table_caption(container or soup, label) or fallback_caption
            )
            markdown = render_table_markdown(table, label=label, caption=caption)
            if not normalize_text(markdown):
                reason = f"Springer inline table supplement for {label} did not produce Markdown content."
                return (
                    _springer_degraded_table_placeholder(
                        label, reason, caption, table_url
                    ),
                    reason,
                    None,
                )
            return markdown + notes, None, None

        if allow_image_asset:
            image_url = _springer_assets.extract_springer_table_image_url(
                table_html,
                response_url,
                label=fallback_label,
                table_url=table_url,
            )
            if image_url:
                asset = _springer_table_image_asset(
                    label=fallback_label,
                    caption=(
                        _springer_table_caption(soup, fallback_label)
                        or fallback_caption
                    ),
                    image_url=image_url,
                    page_url=response_url,
                )
                return (
                    _springer_table_image_markdown(asset, label=fallback_label) + notes,
                    None,
                    asset,
                )

        reason = f"Springer inline table supplement for {fallback_label} did not include a table element."
        return (
            _springer_degraded_table_placeholder(
                fallback_label, reason, fallback_caption, table_url
            ),
            reason,
            None,
        )

    def _prepare_html_with_inline_tables(
        self,
        html_text: str,
        source_url: str,
        *,
        context: RuntimeContext,
        asset_profile: AssetProfile = "all",
        trace: list[TraceEvent] | None = None,
    ) -> tuple[str, list[str], list[dict[str, Any]]]:
        soup = BeautifulSoup(html_text, choose_parser())
        roots = _springer_dom.structured_article_roots(soup, source_url)
        if roots is None:
            return html_text, [], []
        article, _main = roots
        mark_article_sources(article)
        scope = prepare_article_scope(article)
        warnings: list[str] = []
        table_assets: list[dict[str, Any]] = []
        content_roots = article_content_roots(article, scope)
        supplementary_sections, source_data_sections = article_asset_sections(
            content_roots
        )
        tables: list[tuple[Tag, str, bool, str, str]] = []
        for node in (
            n for root in content_roots for n in _springer_inline_table_nodes(root)
        ):
            label = _springer_table_label(node)
            supplementary = bool(_springer_extended_data_table_number(label)) or any(
                node is section
                or _springer_dom._springer_is_descendant_of(node, section)
                for section in [*supplementary_sections, *source_data_sections]
            )
            if supplementary and asset_profile != "all":
                # Preserve the caption and official entry without downloading
                # excluded supplementary content. Nature may place it outside
                # main-content, so mark it for the provider renderer as well.
                node["data-paper-fetch-table-mention"] = "true"
                continue
            if node.find("table") is not None:
                continue
            caption = _springer_table_caption(node, label)
            tables.append(
                (
                    node,
                    label,
                    supplementary,
                    caption,
                    _springer_inline_table_url(node, source_url),
                )
            )

        table_urls = iter(dict.fromkeys(url for _, _, _, _, url in tables if url))
        parsed_urls: set[str] = set()
        executor = ThreadPoolExecutor(max_workers=2)
        fetched_pages = {}

        def schedule_next() -> None:
            if (url := next(table_urls, None)) is not None:
                fetched_pages[url] = executor.submit(
                    copy_context().run, self._fetch_table_page, url, context
                )

        try:
            context.initialize_deadline(DEFAULT_FULLTEXT_TIMEOUT_SECONDS)
            schedule_next()
            schedule_next()
            for node, label, supplementary, caption, table_url in tables:
                if not table_url:
                    warning = f"Springer inline table supplement for {label} was skipped because no table page link was found."
                    warnings.append(warning)
                    if supplementary:
                        table_assets.append(
                            {
                                "kind": "table",
                                "section": "supplementary",
                                "heading": _springer_table_label_heading(label),
                                "caption": caption,
                                "source_url": source_url,
                            }
                        )
                    continue

                allow_image_fallback = (
                    _springer_allows_extended_data_table_image_fallback(
                        label, table_url
                    )
                )
                context.raise_if_cancelled()
                fetched, timing = fetched_pages[table_url].result()
                first_use = table_url not in parsed_urls
                if first_use and trace is not None:
                    trace.append(timing)
                rendered_page_markdown, page_warning, asset = (
                    self._render_table_page_markdown(
                        table_url,
                        fallback_label=label,
                        fallback_caption=caption,
                        allow_image_asset=allow_image_fallback,
                        fetched=fetched,
                    )
                )
                if first_use:
                    parsed_urls.add(table_url)
                    schedule_next()
                if page_warning:
                    warnings.append(page_warning)
                    if supplementary and asset is None:
                        table_assets.append(
                            {
                                "kind": "table",
                                "section": "supplementary",
                                "heading": _springer_table_label_heading(label),
                                "caption": caption,
                                "source_url": table_url,
                                "figure_page_url": table_url,
                            }
                        )

                if asset is not None:
                    asset["render_state"] = "inline"
                    if supplementary:
                        asset["section"] = "supplementary"
                    table_assets.append(asset)
                block = soup.new_tag("p")
                block.string = rendered_page_markdown
                block["data-paper-fetch-markdown"] = "1"
                if supplementary:
                    block["data-paper-fetch-supplementary"] = "1"
                    if _springer_extended_data_table_number(label):
                        block["data-paper-fetch-table-mention"] = "true"
                        block["data-paper-fetch-source"] = node[
                            "data-paper-fetch-source"
                        ]
                # Only the object caption and its viewer control are replaced.
                # Independent notes and scientific siblings stay in DOM order.
                caption_node = node.select_one(
                    "[data-test='table-caption'], [data-paper-fetch-table-caption]"
                ) or node.select_one("figcaption")
                if caption_node and (wrapper := caption_node.find_parent("figcaption")):
                    wrapper.name = "div"
                if caption_node:
                    caption_node.replace_with(block)
                else:
                    node.insert(0, block)
                for control in node.select("a[data-test='table-link']"):
                    control.decompose()
        finally:
            executor.shutdown(cancel_futures=True)

        return str(soup), warnings, table_assets

    def fetch_metadata(self, query: Mapping[str, str | None]) -> ProviderMetadata:
        raise ProviderFailure(
            NOT_SUPPORTED,
            "Springer publisher metadata is taken from Crossref; the runtime does not use Springer publisher endpoints.",
        )

    def _prepare_html_attempt(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        context: RuntimeContext,
        asset_profile: AssetProfile = "all",
    ) -> SpringerHtmlAttempt:
        normalized_doi = normalize_doi(doi)
        if not normalized_doi:
            raise ProviderFailure(
                NOT_SUPPORTED, "Springer direct HTML retrieval requires a DOI."
            )

        landing_url = (
            choose_public_landing_page_url(
                metadata.get("landing_page_url"),
                f"https://doi.org/{urllib.parse.quote(normalized_doi, safe='')}",
            )
            or f"https://doi.org/{urllib.parse.quote(normalized_doi, safe='')}"
        )
        trace: list[TraceEvent] = []
        landing = self._fetch_html_landing(landing_url, context=context, trace=trace)
        response = landing.response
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
                diagnostics=FailureDiagnostics(
                    details={"identity": identity.to_dict()}
                ),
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
        prepared_html, table_warnings, table_assets = (
            self._prepare_html_with_inline_tables(
                html_text,
                response_url,
                context=context,
                asset_profile=asset_profile,
                trace=trace,
            )
        )
        started = perf_counter()
        extraction_payload = _cached_springer_html_payload(
            context,
            prepared_html,
            response_url,
        )
        asset_body_html, asset_supplementary_html, asset_source_data_html = (
            extraction_payload.get("asset_scopes", ("", "", ""))
        )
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
        diagnostics = HtmlQualityAssessor(self.name).assess(
            markdown_text if body_markdown is None else body_markdown,
            assessment_metadata,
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
        )

    def _fetch_pdf_payload_from_html_attempt(
        self,
        attempt: SpringerHtmlAttempt,
        *,
        html_failure_message: str,
        warnings: list[str],
        asset_profile: AssetProfile = "none",
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        pdf_candidates = build_springer_pdf_candidates(
            attempt.normalized_doi,
            attempt.merged_metadata,
            html_text=attempt.html_text,
            source_url=attempt.response_url,
        )
        effective_asset_profile = asset_profile or pdf_asset_profile_from_context(
            context
        )
        pdf_result = PdfFallbackStrategy(
            transport=self.transport,
            provider_name="springer",
            headers={
                "User-Agent": self.user_agent,
                "Referer": attempt.response_url,
            },
            timeout=DEFAULT_ARTICLE_AUXILIARY_TIMEOUT_SECONDS,
            seed_urls=[attempt.response_url] if attempt.response_url else None,
            asset_profile=effective_asset_profile,
            asset_output_dir=pdf_asset_output_dir(
                context,
                asset_profile=effective_asset_profile,
                doi=attempt.normalized_doi,
            ),
            expected_identity={
                "doi": attempt.normalized_doi,
                "title": attempt.merged_metadata.get("title"),
            },
            context=context,
            fetcher=fetch_pdf_over_http,
        ).fetch(pdf_candidates)
        supplementary = (
            self._supplementary_from_attempt(attempt, context)
            if effective_asset_profile == "all" and context is not None
            else None
        )
        timings = pdf_fetch_result_timings(pdf_result)
        pdf_diagnostics = getattr(pdf_result, "diagnostics", None)
        if (
            isinstance(pdf_diagnostics, Mapping)
            and "candidate_transfers" in pdf_diagnostics
        ):
            timings["candidate_transfers"] = pdf_diagnostics["candidate_transfers"]
        return build_provider_payload(
            provider="springer",
            route_kind=PDF_FALLBACK,
            route_name="direct_pdf",
            source_url=pdf_result.final_url,
            content_type=PDF_MIME_TYPE,
            body=pdf_result.pdf_bytes,
            markdown_text=pdf_result.markdown_text,
            merged_metadata=attempt.merged_metadata,
            diagnostics={
                "pdf_timings": timings,
                **(
                    {"springer_supplementary": asdict(supplementary)}
                    if supplementary is not None
                    else {}
                ),
                "site_family": attempt.site_family,
                "route_profile": {
                    "provider": "springer",
                    "site_family": attempt.site_family,
                    "route": PDF_FALLBACK,
                },
            },
            reason="Downloaded full text from the Springer direct PDF fallback route.",
            suggested_filename=pdf_result.suggested_filename,
            extracted_assets=pdf_fetch_result_assets(pdf_result),
            html_failure_message=html_failure_message,
            needs_local_copy=True,
            warnings=[
                *warnings,
                *pdf_fetch_result_warnings(pdf_result),
                "Full text was extracted from PDF fallback after the Springer HTML path was not usable.",
            ],
            trace_events=[
                fulltext_event("springer", "fail", route="html"),
                fulltext_event("springer", "ok", route=PDF_FALLBACK),
            ],
        )

    def _supplementary_from_attempt(
        self,
        attempt: SpringerHtmlAttempt,
        context: RuntimeContext,
        *,
        html_assets: Sequence[Mapping[str, Any]] | None = None,
    ) -> SupplementaryResult:
        context.raise_if_cancelled()
        started = perf_counter()
        context.report_progress("stage", stage="supplementary_discovery")
        assert context.artifact_store is not None
        operation: Literal["index", "download"] = (
            "download" if context.artifact_store.asset_download_dir else "index"
        )
        try:
            if attempt.landing is None:
                raise ProviderFailure(
                    NO_RESULT,
                    "No Springer landing page was available for material discovery.",
                )
            index = inspect_springer_landing(
                self,
                {**attempt.merged_metadata, "doi": attempt.normalized_doi},
                attempt.landing,
                context,
            )
            result = supplementary_result_from_index(index)

            if html_assets is not None:
                # Use the prepared HTML's validated visual assets alongside the
                # publisher's file controls in their discovered order.
                visual_assets = {
                    html_asset_identity_key(asset): {
                        **asset,
                        "source_page_url": attempt.response_url,
                    }
                    for asset in html_assets
                    if asset.get("kind") != "supplementary"
                    and html_asset_is_supplementary(asset)
                }
                materials = []
                for asset in result.assets:
                    if asset.get("kind") == "supplementary":
                        materials.append(asset)
                    elif visual := visual_assets.pop(
                        html_asset_identity_key(asset), None
                    ):
                        materials.append(visual)
                result.assets = [*materials, *visual_assets.values()]
                if result.discovery_complete:
                    if result.assets:
                        result.discovery_status = "complete"
                    elif result.discovery_status == "complete":
                        result.discovery_status = "empty"
            if result.discovery_status == "empty" and html_assets is None:
                # An abstract-only page can omit the material inventory.
                result.discovery_complete = False
                result.discovery_status = "incomplete"
        except ProviderFailure as exc:
            result = SupplementaryResult(
                discovery_status="incomplete",
                discovery_failures=[{"reason": exc.code, "message": exc.message}],
                source_urls=[redact_url_for_diagnostics(attempt.response_url)],
            )
        result.operation = operation
        result.discovery_ms = round((perf_counter() - started) * 1000, 3)
        finalize_supplementary_archive(result, {})
        return result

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
        context = self._runtime_context(context, output_dir=output_dir)
        if output_dir is None or asset_profile == "none":
            return empty_asset_results()
        content = raw_payload.content
        pdf = content.route_kind == PDF_FALLBACK
        inventory = content.diagnostics.get("springer_supplementary")
        supplementary = (
            SupplementaryResult(**inventory)
            if inventory is not None and asset_profile == "all"
            else None
        )
        if pdf and supplementary is None:
            return empty_asset_results()
        article_assets = (
            []
            if pdf
            else _filter_springer_assets_for_profile(
                list(content.extracted_assets if content is not None else []),
                asset_profile=asset_profile,
            )
        )
        if not article_assets and not pdf:
            html_text = _decoded_springer_html(
                context,
                content.body,
                content.source_url,
                content.content_type,
            )
            asset_body_html, asset_supplementary_html, asset_source_data_html = (
                _cached_springer_html_payload(
                    context,
                    html_text,
                    raw_payload.content.source_url,
                )["asset_scopes"]
            )
            article_assets = _filter_springer_assets_for_profile(
                _cached_springer_scoped_assets(
                    context,
                    asset_body_html,
                    raw_payload.content.source_url,
                    asset_profile="all",
                    supplementary_html_text=asset_supplementary_html,
                    source_data_html_text=asset_source_data_html,
                ),
                asset_profile=asset_profile,
            )
        if supplementary is not None:
            existing = {html_asset_identity_key(asset) for asset in article_assets}
            article_assets.extend(
                asset
                for asset in supplementary.assets
                if html_asset_identity_key(asset) not in existing
            )
        if not article_assets:
            return empty_asset_results()
        merged_metadata = (
            content.merged_metadata
            if content is not None
            else raw_payload.content.merged_metadata
        )
        article_id = (
            normalize_doi(str((merged_metadata or {}).get("doi") or doi or ""))
            or normalize_doi(doi)
            or normalize_doi(str(metadata.get("doi") or ""))
            or normalize_text(str(metadata.get("title") or ""))
            or raw_payload.content.source_url
        )
        result = _springer_assets.download_assets_for_springer(
            self.transport,
            article_id=article_id,
            assets=article_assets,
            output_dir=output_dir,
            user_agent=self.user_agent,
            asset_profile=asset_profile,
            runtime_context=context,
            **(
                {"transfer_diagnostics": supplementary.transfers}
                if supplementary is not None
                else {}
            ),
        )
        if supplementary is not None:
            material_results = (
                {
                    key: [
                        item
                        for item in result[key]
                        if html_asset_is_supplementary(item)
                    ]
                    for key in ("assets", "asset_failures")
                }
                if not pdf
                else result
            )
            finalize_supplementary_archive(supplementary, material_results)
            content.diagnostics["springer_supplementary"] = asdict(supplementary)
        return (
            result
            if not pdf
            else {"assets": [], "asset_failures": result["asset_failures"]}
        )

    def fetch_raw_fulltext(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        runtime_context = self._runtime_context(context)
        asset_profile = cast(AssetProfile, runtime_context.asset_profile or "all")
        normalized_doi = normalize_doi(doi)
        if not normalized_doi:
            raise ProviderFailure(
                NOT_SUPPORTED, "Springer direct HTML retrieval requires a DOI."
            )

        landing_url = (
            choose_public_landing_page_url(
                metadata.get("landing_page_url"),
                f"https://doi.org/{urllib.parse.quote(normalized_doi, safe='')}",
            )
            or f"https://doi.org/{urllib.parse.quote(normalized_doi, safe='')}"
        )
        attempt_context: dict[str, Any] = {
            "landing_url": landing_url,
            "response_url": landing_url,
            "html_text": "",
            "merged_metadata": dict(metadata),
            "attempt": None,
        }

        def run_html(_state: ProviderWaterfallState) -> RawFulltextPayload:
            attempt = self._prepare_html_attempt(
                doi,
                metadata,
                context=runtime_context,
                asset_profile=asset_profile,
            )
            attempt_context["attempt"] = attempt
            attempt_context["response_url"] = attempt.response_url
            attempt_context["html_text"] = attempt.html_text
            attempt_context["merged_metadata"] = dict(attempt.merged_metadata)
            if attempt.diagnostics.accepted:
                extracted_assets = _filter_springer_assets_for_profile(
                    [
                        *_cached_springer_scoped_assets(
                            runtime_context,
                            attempt.asset_body_html,
                            attempt.response_url,
                            asset_profile="all",
                            supplementary_html_text=attempt.asset_supplementary_html,
                            source_data_html_text=attempt.asset_source_data_html,
                        ),
                        *[dict(item) for item in attempt.inline_table_assets],
                    ],
                    asset_profile=asset_profile,
                )
                return _springer_html_payload_from_attempt(
                    attempt,
                    trace_events=[fulltext_event("springer", "ok", route="html")],
                    reason="Downloaded full text from the Springer landing page HTML.",
                    extracted_assets=extracted_assets,
                    supplementary=self._supplementary_from_attempt(
                        attempt, runtime_context, html_assets=extracted_assets
                    )
                    if asset_profile == "all"
                    else None,
                )
            raise ProviderFailure(
                _springer_html_failure_code(attempt.diagnostics.reason),
                availability_failure_message(attempt.diagnostics),
                warnings=attempt.warnings,
                trace=attempt.trace,
                diagnostics=self._html_failure_diagnostics(
                    attempt,
                    context=runtime_context,
                    failure_code=attempt.diagnostics.reason,
                    stage="availability",
                ),
            )

        def run_pdf(state: ProviderWaterfallState) -> RawFulltextPayload:
            html_failure = state.last_failure() or ProviderFailure(
                NO_RESULT, "Springer HTML route failed."
            )
            attempt = _springer_fallback_attempt(
                normalized_doi=normalized_doi,
                landing_url=landing_url,
                response_url=str(attempt_context.get("response_url") or landing_url),
                html_text=str(attempt_context.get("html_text") or ""),
                merged_metadata=dict(
                    attempt_context.get("merged_metadata") or metadata
                ),
                attempt=attempt_context["attempt"]
                if isinstance(attempt_context["attempt"], SpringerHtmlAttempt)
                else None,
            )
            try:
                return self._fetch_pdf_payload_from_html_attempt(
                    attempt,
                    html_failure_message=html_failure.message,
                    warnings=[],
                    asset_profile=pdf_asset_profile_from_context(runtime_context),
                    context=runtime_context,
                )
            except PdfFetchFailure as exc:
                propagate_paywall(exc)
                raise ProviderFailure(
                    NO_RESULT,
                    _springer_fulltext_failure_message(
                        html_message=html_failure.message,
                        pdf_message=exc.message,
                    ),
                    diagnostics=FailureDiagnostics(
                        provider="springer", route="direct_pdf", details=exc.details
                    ),
                ) from exc

        return run_provider_waterfall(
            [
                ProviderWaterfallStep(
                    label="html",
                    route_name="direct_html",
                    run=run_html,
                    failure_event=fulltext_event("springer", "fail", route="html"),
                    failure_warning=lambda failure, _state: (
                        _springer_html_unusable_warning(failure)
                    ),
                ),
                ProviderWaterfallStep(
                    label="pdf",
                    route_name="direct_pdf",
                    run=run_pdf,
                    success_events=(
                        fulltext_event("springer", "ok", route=PDF_FALLBACK),
                    ),
                ),
            ],
        )

    def html_to_markdown(
        self,
        html_text: str,
        source_url: str,
        *,
        metadata: Mapping[str, Any],
        context: RuntimeContext,
    ) -> tuple[str, Mapping[str, Any]]:
        extraction_payload = _cached_springer_html_payload(
            context,
            html_text,
            source_url,
        )
        return str(extraction_payload.get(MARKDOWN_TEXT_KEY) or ""), extraction_payload

    def prepare_fetch_result_payload(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        asset_profile: AssetProfile = "none",
        context: RuntimeContext | None = None,
    ) -> PreparedFetchResultPayload:
        context = self._runtime_context(context)
        normalized_doi = normalize_doi(doi)
        if not normalized_doi:
            raise ProviderFailure(
                NOT_SUPPORTED, "Springer direct HTML retrieval requires a DOI."
            )

        landing_url = (
            choose_public_landing_page_url(
                metadata.get("landing_page_url"),
                f"https://doi.org/{urllib.parse.quote(normalized_doi, safe='')}",
            )
            or f"https://doi.org/{urllib.parse.quote(normalized_doi, safe='')}"
        )
        attempt_context: dict[str, Any] = {
            "response_url": landing_url,
            "html_text": "",
            "merged_metadata": dict(metadata),
            "attempt": None,
            "provisional_payload": None,
            "provisional_article": None,
        }

        def run_html(_state: ProviderWaterfallState) -> RawFulltextPayload:
            attempt = self._prepare_html_attempt(
                doi,
                metadata,
                context=context,
                asset_profile=asset_profile,
            )
            attempt_context["attempt"] = attempt
            attempt_context["response_url"] = attempt.response_url
            attempt_context["html_text"] = attempt.html_text
            attempt_context["merged_metadata"] = dict(attempt.merged_metadata)
            extracted_assets = _filter_springer_assets_for_profile(
                [
                    *_cached_springer_scoped_assets(
                        context,
                        attempt.asset_body_html,
                        attempt.response_url,
                        asset_profile="all",
                        supplementary_html_text=attempt.asset_supplementary_html,
                        source_data_html_text=attempt.asset_source_data_html,
                    ),
                    *[dict(item) for item in attempt.inline_table_assets],
                ],
                asset_profile=asset_profile,
            )
            if attempt.diagnostics.accepted:
                html_payload = _springer_html_payload_from_attempt(
                    attempt,
                    trace_events=[fulltext_event("springer", "ok", route="html")],
                    reason="Downloaded full text from the Springer landing page HTML.",
                    extracted_assets=extracted_assets,
                    supplementary=self._supplementary_from_attempt(
                        attempt, context, html_assets=extracted_assets
                    )
                    if asset_profile == "all"
                    else None,
                )
                provisional_article = self.to_article_model(
                    metadata,
                    html_payload,
                    context=context,
                )
                if provisional_article.quality.content_kind == FULLTEXT:
                    return html_payload
                fallback_payload = _springer_html_payload_from_attempt(
                    attempt,
                    trace_events=[fulltext_event("springer", "fail", route="html")],
                    reason=_springer_accepted_html_not_fulltext_message(
                        provisional_article.quality.content_kind
                    ),
                    extracted_assets=extracted_assets,
                )
                attempt_context["provisional_payload"] = fallback_payload
                attempt_context["provisional_article"] = self.to_article_model(
                    metadata,
                    fallback_payload,
                    context=context,
                )
                raise ProviderFailure(
                    NO_RESULT,
                    _springer_accepted_html_not_fulltext_message(
                        provisional_article.quality.content_kind
                    ),
                    warnings=attempt.warnings,
                    trace=attempt.trace,
                    diagnostics=self._html_failure_diagnostics(
                        attempt,
                        context=context,
                        failure_code=NO_RESULT,
                        stage="quality",
                    ),
                )

            failure_code = _springer_html_failure_code(attempt.diagnostics.reason)
            if failure_code != NO_ACCESS:
                provisional_payload = _springer_html_payload_from_attempt(
                    attempt,
                    trace_events=[fulltext_event("springer", "fail", route="html")],
                    reason=availability_failure_message(attempt.diagnostics),
                    extracted_assets=extracted_assets,
                )
                attempt_context["provisional_payload"] = provisional_payload
                attempt_context["provisional_article"] = self.to_article_model(
                    metadata,
                    provisional_payload,
                    context=context,
                )
            raise ProviderFailure(
                failure_code,
                availability_failure_message(attempt.diagnostics),
                warnings=attempt.warnings,
                trace=attempt.trace,
                diagnostics=self._html_failure_diagnostics(
                    attempt,
                    context=context,
                    failure_code=attempt.diagnostics.reason,
                    stage="availability",
                ),
            )

        def final_html_failure(state: ProviderWaterfallState) -> ProviderFailure:
            return (
                state.failure("html")
                or state.last_failure()
                or ProviderFailure(NO_RESULT, "Springer HTML route failed.")
            )

        try:
            raw_payload = run_provider_waterfall(
                [
                    ProviderWaterfallStep(
                        label="html",
                        route_name="direct_html",
                        run=run_html,
                        failure_event=fulltext_event("springer", "fail", route="html"),
                        success_events=(
                            fulltext_event("springer", "ok", route="html"),
                        ),
                        continue_codes=DEFAULT_WATERFALL_CONTINUE_CODES,
                    ),
                ],
                doi=doi,
                metadata=metadata,
                context=context,
                client=self,
                final_failure_factory=final_html_failure,
            )
            return PreparedFetchResultPayload(raw_payload=raw_payload)
        except ProviderFailure as exc:
            propagate_paywall(exc)
            html_failure = exc

        details = html_failure.diagnostics.details
        html_failure_event = trace_event(
            "fulltext",
            "springer_html",
            "fail",
            code=details.get("failure_code") or html_failure.code,
            message=html_failure.message,
            context=TraceContext(
                provider="springer",
                route="html",
                http_status=html_failure.diagnostics.http_status,
                error_category=html_failure.diagnostics.error_category,
                retryable=html_failure.diagnostics.retryable,
                target=details.get("diagnostic_path"),
            ),
        )
        html_failure.trace = [
            replace(
                event,
                code=html_failure_event.code,
                message=html_failure_event.message,
                http_status=html_failure_event.http_status,
                error_category=html_failure_event.error_category,
                retryable=html_failure_event.retryable,
                target=html_failure_event.target,
            )
            if (event.stage, event.component, event.outcome)
            == (
                html_failure_event.stage,
                html_failure_event.component,
                html_failure_event.outcome,
            )
            else event
            for event in html_failure.trace
        ]
        if not any(
            (event.stage, event.component, event.outcome)
            == (
                html_failure_event.stage,
                html_failure_event.component,
                html_failure_event.outcome,
            )
            for event in html_failure.trace
        ):
            html_failure.trace.append(html_failure_event)

        fallback_attempt = _springer_fallback_attempt(
            normalized_doi=normalized_doi,
            landing_url=landing_url,
            response_url=str(attempt_context.get("response_url") or landing_url),
            html_text=str(attempt_context.get("html_text") or ""),
            merged_metadata=dict(attempt_context.get("merged_metadata") or metadata),
            attempt=attempt_context["attempt"]
            if isinstance(attempt_context["attempt"], SpringerHtmlAttempt)
            else None,
        )
        response_url = fallback_attempt.response_url
        html_text = fallback_attempt.html_text
        merged_metadata = dict(fallback_attempt.merged_metadata)
        provisional_payload = attempt_context.get("provisional_payload")
        if isinstance(provisional_payload, RawFulltextPayload):
            provisional_payload.trace = list(html_failure.trace)
        return PreparedFetchResultPayload(
            raw_payload=provisional_payload
            or RawFulltextPayload(
                provider="springer",
                content=ProviderContent(
                    route_kind="html",
                    source_url=response_url,
                    content_type="text/html",
                    body=html_text.encode("utf-8"),
                    route_name="direct_html",
                    merged_metadata=dict(merged_metadata),
                    reason="Springer HTML route was not usable.",
                ),
                trace=list(html_failure.trace),
            ),
            provisional_article=attempt_context.get("provisional_article"),
            context={
                "html_failure": html_failure,
                SPRINGER_FETCH_RESULT_WARNINGS_KEY: list(html_failure.warnings),
                "pdf_attempt": fallback_attempt,
            },
        )

    def maybe_recover_fetch_result_payload(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        prepared: PreparedFetchResultPayload,
        *,
        asset_profile: AssetProfile = "none",
        context: RuntimeContext | None = None,
    ) -> PreparedFetchResultPayload:
        context = self._runtime_context(context)
        html_failure = prepared.context.get("html_failure")
        if not isinstance(html_failure, ProviderFailure):
            return prepared

        warnings = _springer_fetch_result_recovery_warnings(prepared, html_failure)
        pdf_attempt = prepared.context.get("pdf_attempt")
        if not isinstance(pdf_attempt, SpringerHtmlAttempt):
            return prepared

        def run_pdf(_state: ProviderWaterfallState) -> RawFulltextPayload:
            try:
                return self._fetch_pdf_payload_from_html_attempt(
                    pdf_attempt,
                    html_failure_message=html_failure.message,
                    warnings=[],
                    asset_profile=asset_profile,
                    context=context,
                )
            except PdfFetchFailure as exc:
                propagate_paywall(exc)
                raise ProviderFailure(
                    NO_RESULT,
                    _springer_fulltext_failure_message(
                        html_message=html_failure.message,
                        pdf_message=exc.message,
                    ),
                    diagnostics=FailureDiagnostics(
                        provider="springer", route="direct_pdf", details=exc.details
                    ),
                    trace=[
                        trace_event(
                            "fulltext",
                            "springer_pdf_transport",
                            "fail",
                            code=exc.kind,
                            message=exc.message,
                        )
                    ],
                ) from exc

        def final_pdf_failure(state: ProviderWaterfallState) -> ProviderFailure:
            failure = state.failure("pdf") or state.last_failure()
            if failure is None:
                return ProviderFailure(
                    NO_RESULT,
                    "Springer PDF fallback did not run.",
                    warnings=state.warnings,
                )
            return ProviderFailure(
                failure.code,
                failure.message,
                retry_after_seconds=failure.retry_after_seconds,
                missing_env=failure.missing_env,
                warnings=state.warnings,
                trace=state.events,
                diagnostics=failure.diagnostics,
            )

        html_events = list(html_failure.trace)

        try:
            recovered_payload = run_provider_waterfall(
                [
                    ProviderWaterfallStep(
                        label="pdf",
                        route_name="direct_pdf",
                        run=run_pdf,
                        success_events=(
                            fulltext_event("springer", "ok", route=PDF_FALLBACK),
                        ),
                    ),
                ],
                doi=doi,
                metadata=metadata,
                context=context,
                client=self,
                initial_warnings=warnings,
                initial_events=html_events,
                final_failure_factory=final_pdf_failure,
            )
        except ProviderFailure as exc:
            propagate_paywall(exc)
            warnings = list(exc.warnings or warnings)
            extend_unique(warnings, [exc.message])
            if prepared.provisional_article is not None:
                provisional_article = prepared.provisional_article
                if exc.diagnostics.details:
                    provisional_article.diagnostics["pdf_failure"] = (
                        exc.diagnostics.details
                    )
                if provisional_article.quality.content_kind == ABSTRACT_ONLY:
                    provisional_article = _finalize_springer_abstract_only_article(
                        provisional_article,
                        warnings=[
                            *warnings,
                            (
                                "Springer HTML had insufficient main-body evidence, "
                                "and PDF fallback did not return usable full text; returning abstract-only content."
                            ),
                        ],
                    )
                else:
                    extend_unique(provisional_article.quality.warnings, warnings)
                return PreparedFetchResultPayload(
                    raw_payload=prepared.raw_payload,
                    provisional_article=provisional_article,
                    result_warnings=list(provisional_article.quality.warnings),
                    result_trace=merge_trace(
                        prepared.raw_payload.trace,
                        exc.trace,
                        [
                            fulltext_event(
                                "springer", provisional_article.quality.content_kind
                            )
                        ],
                    ),
                )
            combined = combine_provider_failures([("html", html_failure), ("pdf", exc)])
            if (
                exc.code == NO_RESULT
                and html_failure.diagnostics.error_category
                == RequestErrorCategory.CONNECTION_CLOSED
            ):
                combined = combined.with_updates(
                    code=html_failure.code, diagnostics=html_failure.diagnostics
                )
            raise combined from exc

        recovered_payload.trace = merge_trace(
            html_failure.trace,
            [
                event
                for event in recovered_payload.trace
                if event not in html_failure.trace
            ],
        )
        if recovered_payload.content is not None:
            recovered_payload.content.diagnostics["html_failure"] = dict(
                html_failure.diagnostics.details
            )
        return PreparedFetchResultPayload(raw_payload=recovered_payload)

    def should_download_related_assets_for_result(
        self,
        raw_payload: RawFulltextPayload,
        *,
        provisional_article=None,
    ) -> bool:
        return (
            provisional_article is None
            or provisional_article.quality.content_kind == FULLTEXT
        )

    def finalize_fetch_result_article(
        self,
        article,
        *,
        raw_payload,
        provisional_article=None,
        finalize_warnings=None,
    ):
        for key in ("springer_supplementary", "pdf_timings"):
            if key in raw_payload.content.diagnostics:
                article.diagnostics[key] = raw_payload.content.diagnostics[key]
        return article

    def asset_download_failure_warning(
        self, exc: ProviderFailure | RequestFailure | OSError
    ) -> str:
        message = exc.message if isinstance(exc, ProviderFailure) else str(exc)
        return f"Springer related assets could not be downloaded: {message}"

    def to_article_model(
        self,
        metadata: Mapping[str, Any],
        raw_payload: RawFulltextPayload,
        *,
        downloaded_assets: list[Mapping[str, Any]] | None = None,
        asset_failures: list[Mapping[str, Any]] | None = None,
        context: RuntimeContext | None = None,
    ):
        context = self._runtime_context(context)
        content = raw_payload.content
        merged_metadata = (
            content.merged_metadata
            if content is not None
            else raw_payload.content.merged_metadata
        )
        article_metadata = (
            merged_metadata if isinstance(merged_metadata, Mapping) else metadata
        )
        doi = normalize_doi(article_metadata.get("doi") or metadata.get("doi"))
        markdown_text = str(
            (content.markdown_text if content is not None else "") or ""
        )
        route = normalize_text(
            content.route_kind if content is not None else ""
        ).lower()
        warnings = list(raw_payload.warnings)
        trace = list(
            raw_payload.trace or [fulltext_event("springer", "ok", route="html")]
        )
        extracted_assets = list(content.extracted_assets if content is not None else [])
        assets = merge_asset_retry_results(
            extracted_assets,
            list(downloaded_assets or []),
            policy=SPRINGER_ASSET_RETRY_POLICY,
        )
        extraction_payload = (
            content.diagnostics.get("extraction") if content is not None else None
        )
        if (
            not isinstance(extraction_payload, Mapping)
            and "html" in normalize_text(raw_payload.content.content_type).lower()
        ):
            html_text = _decoded_springer_html(
                context,
                content.body,
                content.source_url,
                content.content_type,
            )
            extraction_payload = _cached_springer_html_payload(
                context,
                html_text,
                raw_payload.content.source_url,
            )
            if not markdown_text:
                markdown_text = str(
                    extraction_payload.get(MARKDOWN_TEXT_KEY) or ""
                ).strip()
        if isinstance(extraction_payload, Mapping) and extraction_payload.get(
            "body_markdown"
        ):
            # The explicit abstract blocks below retain their own headings and prose.
            # Parse body sections from the same DOM scope used for HTML acceptance.
            markdown_text = str(extraction_payload["body_markdown"])
        abstract_sections = (
            list(extraction_payload.get("abstract_sections") or [])
            if isinstance(extraction_payload, Mapping)
            else []
        )
        section_hints = (
            list(extraction_payload.get("section_hints") or [])
            if isinstance(extraction_payload, Mapping)
            else []
        )
        extracted_references = (
            list(extraction_payload.get("references") or [])
            if isinstance(extraction_payload, Mapping)
            else []
        )
        if extracted_references:
            article_metadata = dict(article_metadata)
            article_metadata["references"] = extracted_references
        extracted_authors = (
            [
                normalize_text(str(item))
                for item in (extraction_payload.get("extracted_authors") or [])
                if normalize_text(str(item))
            ]
            if isinstance(extraction_payload, Mapping)
            else []
        )
        extracted_authors = _springer_authors.normalize_display_authors(
            extracted_authors
        )
        if (
            not extracted_authors
            and "html" in normalize_text(raw_payload.content.content_type).lower()
        ):
            html_text = _decoded_springer_html(
                context,
                content.body,
                content.source_url,
                content.content_type,
            )
            extracted_authors = _springer_authors.extract_authors(html_text)
        if extracted_authors:
            existing_authors = [
                normalize_text(str(item))
                for item in (article_metadata.get("authors") or [])
                if normalize_text(str(item))
            ]
            article_metadata = dict(article_metadata)
            article_metadata["authors"] = dedupe_authors(
                [*extracted_authors, *existing_authors]
            )
        body_sections = content.body_sections
        if body_sections is None and isinstance(extraction_payload, Mapping):
            body_sections = extraction_payload.get("body_sections")
        if not markdown_text and body_sections is None:
            warnings.append(
                "Springer PDF fallback did not produce usable Markdown."
                if route == PDF_FALLBACK
                else "Springer HTML retrieval did not produce usable Markdown."
            )
            return metadata_only_article(
                source="springer_pdf" if route == PDF_FALLBACK else "springer_html",
                metadata=article_metadata,
                doi=doi or None,
                warnings=warnings,
                trace=trace,
            )
        if asset_failures:
            warnings.append(
                f"Springer related assets were only partially downloaded ({len(asset_failures)} failed)."
            )
        if route != PDF_FALLBACK and markdown_text and body_sections is None:
            inline_figure_assets = [
                dict(item)
                for item in (downloaded_assets or [])
                if normalize_text(item.get("kind")).lower() == "figure"
                and normalize_text(item.get("section")).lower() != "supplementary"
                and normalize_text(item.get("section")).lower() != "appendix"
                and normalize_text(item.get("path"))
            ]
            if inline_figure_assets:
                markdown_text = rewrite_inline_figure_links(
                    markdown_text,
                    figure_assets=inline_figure_assets,
                    clean_markdown_fn=lambda value: value,
                )
        availability_diagnostics = (
            dict(content.diagnostics.get("availability_diagnostics") or {})
            if content is not None
            and isinstance(content.diagnostics.get("availability_diagnostics"), Mapping)
            else None
        )
        retained_partial = bool(
            body_sections is not None
            and (body_sections or (abstract_sections and assets))
            and availability_diagnostics
            and availability_diagnostics.get("accepted") is False
            and availability_diagnostics.get("reason")
            in {ABSTRACT_ONLY, "insufficient_body"}
            and not availability_diagnostics.get("confirmed_article_paywall")
            and (
                not availability_diagnostics.get("blocking_fallback_signals")
                or (
                    _springer_dom.is_springerlink_url(content.source_url)
                    and not any(s.kind == "body" and s.text for s in body_sections)
                )
            )
            and not availability_diagnostics.get("hard_negative_signals")
        )
        return article_from_markdown(
            source="springer_pdf" if route == PDF_FALLBACK else "springer_html",
            metadata=article_metadata,
            doi=doi or None,
            markdown_text=markdown_text,
            abstract_sections=abstract_sections,
            section_hints=section_hints,
            body_sections=body_sections,
            assets=assets,
            warnings=warnings,
            trace=trace,
            availability_diagnostics=availability_diagnostics,
            quality_flags=[QUALITY_FLAG_RETAINED_SOURCE_SECTIONS]
            if retained_partial
            else [],
            allow_downgrade_from_diagnostics=True,
        )

    def describe_artifacts(
        self,
        raw_payload: RawFulltextPayload,
        *,
        downloaded_assets: list[Mapping[str, Any]] | None = None,
        asset_failures: list[Mapping[str, Any]] | None = None,
    ) -> ProviderArtifacts:
        artifacts = super().describe_artifacts(
            raw_payload,
            downloaded_assets=downloaded_assets,
            asset_failures=asset_failures,
        )
        content = raw_payload.content
        if (
            normalize_text(content.route_kind if content is not None else "").lower()
            != PDF_FALLBACK
        ):
            return artifacts
        pdf_assets = list(content.extracted_assets if content is not None else [])
        return ProviderArtifacts(
            assets=[*list(artifacts.assets), *pdf_assets],
            asset_failures=list(artifacts.asset_failures),
            allow_related_assets="springer_supplementary" in content.diagnostics,
            text_only=not pdf_assets
            and "springer_supplementary" not in content.diagnostics,
            skip_trace=[download_event("springer_assets_skipped_text_only")]
            if not pdf_assets
            else [],
        )


PROVIDER_BUNDLE = ProviderBundle(
    client_factory=SpringerClient,
    catalog=_PROVIDER_DEFINITION.catalog,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        aliases=_PROVIDER_DEFINITION.rules_aliases,
        noise_profile=_PROVIDER_DEFINITION.noise_profile,
        cleanup=ProviderCleanupRules(
            markdown_promo_tokens=SPRINGER_NATURE_MARKDOWN_PROMO_TOKENS,
        ),
        formula=ProviderFormulaRules(
            container_tokens=SPRINGER_NATURE_FORMULA_CONTAINER_TOKENS,
            display_selectors=SPRINGER_NATURE_DISPLAY_FORMULA_SELECTORS,
        ),
        assets=ProviderAssetRules(
            supplementary_text_tokens=SPRINGER_NATURE_SUPPLEMENTARY_TEXT_TOKENS,
        ),
        heading=ProviderHeadingRules(normalizations={"online methods": "Methods"}),
        availability=AvailabilityPolicy(
            paywall_gate_selectors=(
                ".c-article-paywall, .c-article-access-provider, "
                ".c-notes:has(.c-preview-message__link)"
            ),
            name="springer_nature",
            overrides=SPRINGER_AVAILABILITY_OVERRIDES,
        ),
    ),
    sources=_PROVIDER_DEFINITION.sources,
)

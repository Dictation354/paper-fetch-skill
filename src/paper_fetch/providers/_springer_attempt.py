"""Springer attempt."""

from __future__ import annotations

import urllib.parse
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from time import perf_counter
from typing import Any

from ..extraction.html.landing import (
    LandingHtmlFetchResult,
)
from ..extraction.html.parsing import decode_html
from ..models.schema import Section, SupplementaryResult
from ..publisher_identity import normalize_doi
from ..quality.access_boundary import raise_for_paywall
from ..reason_codes import (
    ABSTRACT_ONLY,
    AWS_WAF_CHALLENGE,
    CLOUDFLARE_CHALLENGE,
    NO_ACCESS,
    NO_RESULT,
    PUBLISHER_ACCESS_DENIED,
    PUBLISHER_PAYWALL,
    REDIRECTED_TO_ABSTRACT,
)
from ..runtime import RuntimeContext
from ..source_snapshot import SourceInputs
from ..tracing import (
    TraceEvent,
    trace_event,
)
from ..utils import (
    normalize_text,
)
from . import _springer_dom
from ._payloads import build_provider_payload
from .base import (
    ProviderFailure,
    RawFulltextPayload,
)

MARKDOWN_TEXT_KEY = "markdown_text"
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
    abstract_sections: list[Section]
    extracted_authors: list[str]
    extracted_references: list[dict[str, Any]]
    inline_table_assets: list[dict[str, Any]]
    diagnostics: Any
    site_family: str
    attribution: dict[str, Any] = field(default_factory=dict)
    semantic_losses: dict[str, Any] = field(default_factory=dict)
    body_sections: list[Section] | None = None
    extracted_assets: list[dict[str, Any]] = field(default_factory=list)
    materials: list[dict[str, Any]] = field(default_factory=list)
    identity_evidence: dict[str, str | None] = field(default_factory=dict)
    trace: list[TraceEvent] = field(default_factory=list)
    landing: LandingHtmlFetchResult | None = None
    source_inputs: SourceInputs | None = None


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
            "abstract_text": normalize_text(attempt.abstract_sections[0].text)
            if attempt.abstract_sections
            else None,
            "abstract_sections": list(attempt.abstract_sections),
            "semantic_losses": attempt.semantic_losses,
            "extracted_authors": list(attempt.extracted_authors),
            "attribution": attempt.attribution,
            "references": list(attempt.extracted_references),
            "inline_table_assets": list(attempt.inline_table_assets),
        },
    }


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
        source_inputs=attempt.source_inputs,
        markdown_text=attempt.markdown_text,
        body_sections=attempt.body_sections,
        merged_metadata=attempt.merged_metadata,
        diagnostics={
            **_springer_extraction_diagnostics_payload(attempt),
            **(
                {"attached_supplementary": asdict(supplementary)}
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


def _springer_accepted_html_not_fulltext_message(content_kind: str) -> str:
    if content_kind == ABSTRACT_ONLY:
        return "Springer HTML route only exposed abstract-level content after markdown extraction."
    return "Springer HTML route did not produce usable full text after markdown extraction."


def _springer_fallback_attempt(
    *,
    normalized_doi: str,
    landing_url: str,
    metadata: Mapping[str, Any],
) -> SpringerHtmlAttempt:
    return SpringerHtmlAttempt(
        normalized_doi=normalized_doi,
        landing_url=landing_url,
        response={"headers": {}, "body": b""},
        response_url=landing_url,
        html_text="",
        merged_metadata=dict(metadata),
        warnings=[],
        markdown_text="",
        abstract_sections=[],
        extracted_authors=[],
        extracted_references=[],
        inline_table_assets=[],
        diagnostics=None,
        site_family=springer_site_family_profile(landing_url, normalized_doi).name,
    )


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
        key, lambda: decode_html(body, content_type=content_type)
    )


def _springer_html_timing(component: str, started: float, outcome: str) -> TraceEvent:
    return trace_event(
        "fulltext",
        component,
        outcome,
        provider="springer",
        route="direct_html",
        duration_ms=round((perf_counter() - started) * 1000, 3),
    )

"""AIP Publishing provider client."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlparse

from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import (
    ProviderAssetRules,
    ProviderCleanupRules,
    ProviderHtmlRules,
)
from ..provider_catalog import (
    host_matches_domain,
)
from ..publisher_identity import normalize_doi
from ..quality.html_signals import AvailabilityOverrides, SelectorBlockingRule
from ..utils import extend_unique, normalize_text
from . import _aip_html, browser_workflow
from ._definitions import PROVIDER_DEFINITIONS
from ._registry import BrowserAssetPolicy, ProviderBundle

# SITE_UI_COPY_REGRESSION_MARKER: AIP article navigation/action labels owned by provider cleanup policy.
# STRUCTURAL_UI_COPY_HOOK: provider cleanup removes these only from AIP article chrome.

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["aip"]

AIP_SITE_RULE_OVERRIDES = {
    "candidate_selectors": [
        ".article-body",
        ".widget-ArticleFulltext",
        "#itemFullTextId",
        "#html_fulltext",
        ".hlFld-Fulltext",
        ".article-fulltext",
        ".article-content",
        "article",
    ],
    "remove_selectors": [
        ".article-metrics",
        ".article-tools",
        ".article-navigation",
        ".citationTools",
        ".rightsLink",
        ".relatedContent",
    ],
}
AIP_SUPPLEMENTARY_TEXT_TOKENS = (
    "supplementary material",
    "supplemental material",
    "supporting information",
)

_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog

AIP_BROWSER_PROFILE = browser_workflow.make_atypon_browser_profile(
    "aip",
    catalog=_PROVIDER_SPEC,
    fallback_author_extractor=_aip_html.extract_authors,
    policy=browser_workflow.BrowserWorkflowPolicy(
        fast_html_attempt=False,
        html_readiness_budget_seconds=90.0,
    ),
)


class AipClient(browser_workflow.BrowserWorkflowClient):
    name = AIP_BROWSER_PROFILE.name
    profile = AIP_BROWSER_PROFILE

    def html_candidates(self, doi: str, metadata: Mapping[str, Any]) -> list[str]:
        normalized_doi = normalize_doi(doi)
        candidates: list[str] = []
        landing = normalize_text(str(metadata.get("landing_page_url") or ""))
        if _is_aip_url(landing):
            extend_unique(candidates, [landing])
        extend_unique(candidates, super().html_candidates(normalized_doi, metadata))
        return candidates


def _is_aip_url(value: str | None) -> bool:
    hostname = urlparse(normalize_text(value)).hostname
    return any(
        host_matches_domain(hostname, domain) for domain in _PROVIDER_SPEC.domains
    )


__all__ = ["AipClient"]


PROVIDER_BUNDLE = ProviderBundle(
    browser_asset_policy=BrowserAssetPolicy(
        click_supplements=True, supplement_added_query_parameter="_gl"
    ),
    client_factory=AipClient,
    catalog=_PROVIDER_SPEC,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        cleanup=ProviderCleanupRules(
            extraction_cleanup_selectors=tuple(
                AIP_SITE_RULE_OVERRIDES["remove_selectors"]
            ),
        ),
        assets=ProviderAssetRules(
            supplementary_text_tokens=AIP_SUPPLEMENTARY_TEXT_TOKENS,
        ),
        availability=AvailabilityPolicy(
            name="aip",
            site_rule_overrides=AIP_SITE_RULE_OVERRIDES,
            overrides=AvailabilityOverrides(
                selector_blocking_rules=(
                    SelectorBlockingRule(
                        ".widget-ArticleFulltext .pdf-notice",
                        "aip_pdf_only_notice",
                        require_structure_field_false="body_paragraph_count",
                    ),
                )
            ),
        ),
    ),
    sources=_PROVIDER_DEFINITION.sources,
)

"""AIP Publishing provider client."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import (
    ProviderAssetRules,
    ProviderCleanupRules,
    ProviderHtmlRules,
)
from ..provider_catalog import provider_domain_matches
from ..publisher_identity import normalize_doi
from ..quality.html_signals import AvailabilityOverrides, SelectorBlockingRule
from ..utils import extend_unique, normalize_text
from . import _aip_html
from ._definitions import PROVIDER_DEFINITIONS
from ._registry import BrowserAssetPolicy, BrowserPagePolicy, ProviderBundle
from .browser_workflow.client import BrowserWorkflowClient
from .browser_workflow.profile import BrowserWorkflowPolicy, ProviderBrowserProfile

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

AIP_BROWSER_PROFILE = ProviderBrowserProfile(
    catalog=_PROVIDER_SPEC,
    fallback_author_extractor=_aip_html.extract_authors,
    policy=BrowserWorkflowPolicy(
        supplementary_index_wait_seconds=90.0,
    ),
)


class AipClient(BrowserWorkflowClient):
    name = _PROVIDER_SPEC.name
    profile = AIP_BROWSER_PROFILE

    def html_candidates(self, doi: str, metadata: Mapping[str, Any]) -> list[str]:
        normalized_doi = normalize_doi(doi)
        candidates: list[str] = []
        landing = normalize_text(str(metadata.get("landing_page_url") or ""))
        if provider_domain_matches(self.name, urlsplit(landing).hostname):
            extend_unique(candidates, [landing])
        extend_unique(candidates, super().html_candidates(normalized_doi, metadata))
        return candidates


__all__ = ["AipClient"]


def _clicked_request_matches(url: str, target: str) -> bool:
    actual, expected = urlsplit(url), urlsplit(target)
    query = parse_qsl(actual.query, keep_blank_values=True)
    remaining = [(key, value) for key, value in query if key != "_gl"]
    return (
        len(query) == len(remaining) + 1
        and actual._replace(query="") == expected._replace(query="")
        and remaining == parse_qsl(expected.query, keep_blank_values=True)
    )


PROVIDER_BUNDLE = ProviderBundle(
    browser_page_policy=BrowserPagePolicy(
        extract_source_markdown=_aip_html.extract_source_markdown,
        extract_asset_html_scopes=_aip_html.extract_asset_html_scopes,
        scoped_asset_extractor=_aip_html.scoped_asset_extractor,
        body_selectors=(
            ".article-body .widget-ArticleFulltext",
            ".widget-ArticleFulltext",
            ".article-body",
        ),
        body_probe="""
  if (location.hostname === "pubs.aip.org"
      && location.pathname.replace(/\\/$/, "") === "/crawlprevention/governor") {
    const evidence = normalize(document.title + " " + (document.body?.innerText || "")).toLowerCase();
    if (evidence.includes("validate user") || evidence.includes("not a robot")
        || evidence.includes("不是机器人")) {
      return { ready: false, blockingReason: "cloudflare_challenge" };
    }
  }
""",
    ),
    browser_asset_policy=BrowserAssetPolicy(
        click_supplements="during_body", request_matches=_clicked_request_matches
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
)

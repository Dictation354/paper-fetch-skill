"""AIP Publishing provider client."""

from __future__ import annotations

from urllib.parse import parse_qsl, urlsplit

from ..extraction.html.assets.silverchair import viewer_match, viewer_targets
from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import ProviderHtmlRules
from ..quality.html_signals import AvailabilityOverrides, SelectorBlockingRule
from . import _aip_html, _silverchair_attachments
from ._definitions import PROVIDER_DEFINITIONS
from ._registry import BrowserAssetPolicy, BrowserPagePolicy, ProviderBundle
from .browser_workflow.client import BrowserWorkflowClient
from .browser_workflow.profile import ProviderBrowserProfile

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

_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog

AIP_BROWSER_PROFILE = ProviderBrowserProfile(
    catalog=_PROVIDER_SPEC,
    prefer_trusted_landing=True,
    supplementary_index_wait_seconds=90.0,
)


class AipClient(BrowserWorkflowClient):
    name = _PROVIDER_SPEC.name
    profile = AIP_BROWSER_PROFILE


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


class _AipAssetPolicy(BrowserAssetPolicy):
    time_figure_transfers = True

    accepts_request_alias = staticmethod(_clicked_request_matches)


PROVIDER_BUNDLE = ProviderBundle(
    browser_page_policy=BrowserPagePolicy(
        extract_source_markdown=_aip_html.extract_source_markdown,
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
    browser_asset_policy=_AipAssetPolicy(
        viewer_targets=viewer_targets,
        viewer_match=viewer_match,
        click_supplements="during_body",
    ),
    client_factory=AipClient,
    attachment_role=_silverchair_attachments.attachment_role,
    attachment_alias=_silverchair_attachments.attachment_alias,
    material_fields=_aip_html.material_fields,
    catalog=_PROVIDER_SPEC,
    html_rules=ProviderHtmlRules(
        figure_captions="figcaption, .fig-caption, .caption",
        license_scope=(
            ".permissionstatement-section-wrapper .copyright, "
            ".permissionstatement-section-wrapper > .license.license-creative-commons"
        ),
        name=_PROVIDER_DEFINITION.rules_name,
        availability=AvailabilityPolicy(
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

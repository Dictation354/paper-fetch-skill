"""American Chemical Society provider client."""

from __future__ import annotations

from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import (
    ATYPON_FRONT_MATTER_CONTAINS_TOKENS,
    ATYPON_FRONT_MATTER_EXACT_TEXTS,
    ProviderFrontMatterRules,
    ProviderHtmlRules,
)
from . import _acs_html, browser_workflow
from ._definitions import PROVIDER_DEFINITIONS
from ._registry import BrowserAssetPolicy, ProviderBundle

# SITE_UI_COPY_REGRESSION_MARKER: ACS Publications site UI copy owned by the
# provider cleanup policy; rerun extraction-rules validation when this list changes.

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["acs"]

ACS_FRONT_MATTER_EXACT_TEXTS = (
    *ATYPON_FRONT_MATTER_EXACT_TEXTS,
    "acs publications",
    "american chemical society",
)
ACS_FRONT_MATTER_PUBLICATION_KEYWORDS = ("acs", "acs omega")
ACS_SITE_RULE_OVERRIDES = {
    "candidate_selectors": [
        ".article_content",
        ".hlFld-Fulltext",
        ".article-body",
        "#articleBody",
    ],
    "remove_selectors": [
        ".articleMetrics",
        ".article-tools",
        ".citationTools",
        ".rightsLink",
        ".article_content-leftRail",
        ".article_content-rightRail",
    ],
    "drop_keywords": {"article-metrics", "rightslink"},
    "drop_text": {"Download Citation", "Get e-Alerts"},
}

_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog

ACS_BROWSER_PROFILE = browser_workflow.make_atypon_browser_profile(
    "acs",
    catalog=_PROVIDER_SPEC,
    fallback_author_extractor=_acs_html.extract_authors,
    policy=browser_workflow.BrowserWorkflowPolicy(
        blocked_resource_types=("image", "font", "media"),
        figure_page_discovery=False,
    ),
)


class AcsClient(browser_workflow.BrowserWorkflowClient):
    name = ACS_BROWSER_PROFILE.name
    profile = ACS_BROWSER_PROFILE


PROVIDER_BUNDLE = ProviderBundle(
    browser_asset_policy=BrowserAssetPolicy(click_supplements=True),
    client_factory=AcsClient,
    catalog=_PROVIDER_SPEC,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        availability=AvailabilityPolicy(
            name="acs",
            site_rule_overrides=ACS_SITE_RULE_OVERRIDES,
        ),
        front_matter=ProviderFrontMatterRules(
            exact_texts=ACS_FRONT_MATTER_EXACT_TEXTS,
            contains_tokens=ATYPON_FRONT_MATTER_CONTAINS_TOKENS,
            publication_keywords=ACS_FRONT_MATTER_PUBLICATION_KEYWORDS,
        ),
    ),
    sources=_PROVIDER_DEFINITION.sources,
)

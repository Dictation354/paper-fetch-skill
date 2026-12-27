"""American Chemical Society provider client."""

from __future__ import annotations

from functools import partial

from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import (
    ATYPON_FRONT_MATTER_EXACT_TEXTS,
    ProviderFrontMatterRules,
    ProviderHtmlRules,
)
from . import _acs_html
from ._definitions import PROVIDER_DEFINITIONS
from ._registry import BrowserAssetPolicy, BrowserPagePolicy, ProviderBundle
from .atypon_browser_workflow.asset_scopes import (
    extract_browser_workflow_asset_html_scopes,
)
from .browser_workflow.client import BrowserWorkflowClient
from .browser_workflow.profile import ProviderBrowserProfile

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

ACS_BROWSER_PROFILE = ProviderBrowserProfile(
    catalog=_PROVIDER_SPEC,
    fallback_author_extractor=_acs_html.extract_authors,
    blocked_resource_types=("image", "font", "media"),
)


class AcsClient(BrowserWorkflowClient):
    extract_asset_html_scopes = staticmethod(
        partial(
            extract_browser_workflow_asset_html_scopes,
            publisher=_PROVIDER_SPEC.name,
            select_scopes=_acs_html.extract_asset_html_scopes,
            refine=_acs_html.refine_selected_container,
        )
    )
    name = _PROVIDER_SPEC.name
    profile = ACS_BROWSER_PROFILE
    reuse_asset_inventory = True


PROVIDER_BUNDLE = ProviderBundle(
    browser_page_policy=BrowserPagePolicy(
        extract_source_markdown=_acs_html.extract_source_markdown,
        scoped_asset_extractor=_acs_html.scoped_asset_extractor,
        body_selectors=(".article-body", ".widget-ArticleFulltext"),
    ),
    browser_asset_policy=BrowserAssetPolicy(
        figure_page_discovery=False, click_supplements="during_body"
    ),
    client_factory=AcsClient,
    catalog=_PROVIDER_SPEC,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        availability=AvailabilityPolicy(
            site_rule_overrides=ACS_SITE_RULE_OVERRIDES,
        ),
        front_matter=ProviderFrontMatterRules(
            exact_texts=ACS_FRONT_MATTER_EXACT_TEXTS,
            publication_keywords=ACS_FRONT_MATTER_PUBLICATION_KEYWORDS,
        ),
    ),
)

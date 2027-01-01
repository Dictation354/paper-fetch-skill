"""Science provider client."""

from __future__ import annotations

from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import (
    ATYPON_FRONT_MATTER_EXACT_TEXTS,
    ProviderFrontMatterRules,
    ProviderHtmlRules,
)
from ..failure import FailureDiagnostics
from ..quality.html_signals import (
    SCIENCE_AVAILABILITY_OVERRIDES,
    SCIENCE_SIGNAL_SET,
)
from ..reason_codes import BROWSER_PROFILE_EXTERNAL_OCCUPANCY
from . import _science_html
from ._definitions import PROVIDER_DEFINITIONS
from ._registry import BrowserAssetPolicy, BrowserPagePolicy, ProviderBundle
from .atypon_browser_workflow.attachments import atypon_attachment_role
from .atypon_browser_workflow.markdown import prepare_collateral_links
from .browser_workflow.client import BrowserWorkflowClient
from .browser_workflow.fetchers.click import verified_supplement_filename
from .browser_workflow.profile import ProviderBrowserProfile

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["science"]

_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog

SCIENCE_SITE_RULE_OVERRIDES = {
    "candidate_selectors": [
        "article[typeof='ScholarlyArticle'] section#bodymatter[data-extent='bodymatter'][property='articleBody']",
        "article[typeof='ScholarlyArticle'] [data-extent='bodymatter']",
        "[data-extent='bodymatter']",
        "[property='articleBody']",
        "#bodymatter",
        ".article__fulltext",
        ".article-view",
    ],
    "remove_selectors": [
        "header .social-share",
        ".jump-to-nav",
        ".article-access-info",
        ".references-tab",
        ".permissions",
        ".issue-item__citation",
        ".article-header__access",
        "#article_collateral_menu",
        "#core-collateral-fulltext-options",
        "#core-collateral-metrics",
        "#core-collateral-share",
        "#core-collateral-media",
        "#core-collateral-figures",
        "#core-collateral-tables",
    ],
    "drop_keywords": {"advert", "tab-nav", "jump-to"},
    "drop_text": {"Permissions"},
}

SCIENCE_MASTHEAD_TEXTS = ("science",)
SCIENCE_FRONT_MATTER_PUBLICATION_KEYWORDS = SCIENCE_MASTHEAD_TEXTS
SCIENCE_FRONT_MATTER_EXACT_TEXTS = (
    *ATYPON_FRONT_MATTER_EXACT_TEXTS,
    *SCIENCE_MASTHEAD_TEXTS,
)

SCIENCE_BROWSER_PROFILE = ProviderBrowserProfile(
    catalog=_PROVIDER_SPEC,
    blocked_resource_types=("image", "font", "media"),
    supplementary_index_wait_seconds=60.0,
)


class ScienceClient(BrowserWorkflowClient):
    name = _PROVIDER_SPEC.name
    profile = SCIENCE_BROWSER_PROFILE

    def pdf_http_only_failure(self, bootstrap) -> FailureDiagnostics | None:
        if (
            bootstrap.runtime is None
            or bootstrap.html_failure_reason != BROWSER_PROFILE_EXTERNAL_OCCUPANCY
        ):
            return None
        return FailureDiagnostics(
            stage="browser_context_create",
            route="browser_html",
            error_category=BROWSER_PROFILE_EXTERNAL_OCCUPANCY,
            details=dict(bootstrap.html_failure_diagnostics or {}),
        )


PROVIDER_BUNDLE = ProviderBundle(
    attachment_role=atypon_attachment_role,
    allow_missing_trailing_cell=True,
    terminal_error_category=BROWSER_PROFILE_EXTERNAL_OCCUPANCY,
    browser_asset_policy=BrowserAssetPolicy(
        click_supplements="during_body",
        download_filename=verified_supplement_filename,
    ),
    browser_page_policy=BrowserPagePolicy(
        prepare_article_links=prepare_collateral_links,
        extract_source_markdown=_science_html.extract_source_markdown,
        prepare_browser_page=_science_html.prepare_browser_page,
        body_selectors=(
            "[data-extent='bodymatter']",
            "[property='articleBody']",
            "#bodymatter",
            ".article__fulltext",
            ".article-view",
        ),
        snapshot="main",
        document_hosts=("science.org", "www.science.org"),
    ),
    client_factory=ScienceClient,
    catalog=_PROVIDER_SPEC,
    html_rules=ProviderHtmlRules(
        license_scope="#tab-information .core-copyright",
        name=_PROVIDER_DEFINITION.rules_name,
        aliases=_PROVIDER_DEFINITION.rules_aliases,
        availability=AvailabilityPolicy(
            paywall_gate_selectors="#bodymatter > .core-container > .denial-block",
            paywall_gate_pattern=r"view all access options to continue reading this article",
            paywall_paragraph_selector="p, [role='paragraph']",
            paywall_entitlement_signals=("aaas_page_type_denial",),
            site_rule_overrides=SCIENCE_SITE_RULE_OVERRIDES,
            datalayer_signal_set=SCIENCE_SIGNAL_SET,
            overrides=SCIENCE_AVAILABILITY_OVERRIDES,
        ),
        front_matter=ProviderFrontMatterRules(
            exact_texts=SCIENCE_FRONT_MATTER_EXACT_TEXTS,
            publication_keywords=SCIENCE_FRONT_MATTER_PUBLICATION_KEYWORDS,
        ),
    ),
)

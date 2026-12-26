"""Science provider client."""

from __future__ import annotations

from functools import partial

from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import (
    SCIENCE_FRONT_MATTER_EXACT_TEXTS,
    SCIENCE_FRONT_MATTER_PUBLICATION_KEYWORDS,
    SCIENCE_SITE_RULE_OVERRIDES,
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
from .atypon_browser_workflow.asset_scopes import (
    extract_browser_workflow_asset_html_scopes,
    extract_scoped_html_assets,
)
from .browser_workflow.client import BrowserWorkflowClient
from .browser_workflow.fetchers.click import verified_supplement_filename
from .browser_workflow.profile import ProviderBrowserProfile

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["science"]

_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog

SCIENCE_BROWSER_PROFILE = ProviderBrowserProfile(
    catalog=_PROVIDER_SPEC,
    fallback_author_extractor=_science_html.extract_authors,
    blocked_resource_types=("image", "font", "media"),
    supplementary_index_wait_seconds=60.0,
)


class ScienceClient(BrowserWorkflowClient):
    extract_asset_html_scopes = staticmethod(
        partial(
            extract_browser_workflow_asset_html_scopes,
            publisher=_PROVIDER_SPEC.name,
            select_scopes=_science_html.extract_asset_html_scopes,
        )
    )
    name = _PROVIDER_SPEC.name
    profile = SCIENCE_BROWSER_PROFILE
    asset_rescan = "html"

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
    terminal_error_category=BROWSER_PROFILE_EXTERNAL_OCCUPANCY,
    browser_asset_policy=BrowserAssetPolicy(
        click_supplements="during_body",
        download_filename=verified_supplement_filename,
    ),
    browser_page_policy=BrowserPagePolicy(
        extract_source_markdown=_science_html.extract_source_markdown,
        prepare_browser_page=_science_html.prepare_browser_page,
        scoped_asset_extractor=extract_scoped_html_assets,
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

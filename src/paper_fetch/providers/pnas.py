"""PNAS provider client."""

from __future__ import annotations

from urllib.parse import urlsplit

from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import (
    ATYPON_FRONT_MATTER_CONTAINS_TOKENS,
    PNAS_FRONT_MATTER_EXACT_TEXTS,
    PNAS_FRONT_MATTER_PUBLICATION_KEYWORDS,
    PNAS_MARKDOWN_PROMO_TOKENS,
    PNAS_SITE_RULE_OVERRIDES,
    DomHooks,
    MarkdownHooks,
    ProviderCleanupRules,
    ProviderFrontMatterRules,
    ProviderHtmlRules,
)
from ..publisher_identity import normalize_doi
from ..quality.html_signals import PNAS_SIGNAL_SET
from . import _pnas_html, browser_workflow
from ._definitions import PROVIDER_DEFINITIONS
from ._registry import BrowserAssetPolicy, BrowserPagePolicy, ProviderBundle
from .browser_runtime import BrowserHtmlReadiness

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["pnas"]

_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog


def _is_sidebar_metrics_url(url: str) -> bool:
    parsed = urlsplit(url)
    return (
        parsed.hostname == "www.pnas.org"
        and parsed.path == "/pb/widgets/fullSideBarMetric/getResponse"
    )


PNAS_BROWSER_PROFILE = browser_workflow.make_atypon_browser_profile(
    "pnas",
    catalog=_PROVIDER_SPEC,
    fallback_author_extractor=_pnas_html.extract_authors,
    html_readiness=BrowserHtmlReadiness(wait_for_article_body=True),
    policy=browser_workflow.BrowserWorkflowPolicy(
        fast_html_attempt=False,
        preview_fallback=False,
        html_readiness_budget_seconds=8.0,
        blocked_resource_types=("image", "font", "media"),
    ),
)


class PnasClient(browser_workflow.BrowserWorkflowClient):
    name = PNAS_BROWSER_PROFILE.name
    profile = PNAS_BROWSER_PROFILE

    def html_candidates(self, doi: str, metadata) -> list[str]:
        del metadata
        normalized_doi = normalize_doi(doi)
        if not normalized_doi:
            return []
        return [
            f"https://www.pnas.org/doi/full/{normalized_doi}",
            f"https://www.pnas.org/doi/{normalized_doi}",
            f"https://doi.org/{normalized_doi}",
        ]


def _activate_attachment(page, link, remaining_ms):
    if (link.get_attribute("target", timeout=remaining_ms()) or "").lower() == "_blank":
        # Firefox requires user activation to open an attachment in a new tab.
        link.click(no_wait_after=True, timeout=remaining_ms())
    else:
        # Firefox can keep the renderer call pending while a same-tab PDF
        # downloads. Return to the armed download listeners before activation.
        link.evaluate(
            "node => { setTimeout(() => node.click(), 0) }", timeout=remaining_ms()
        )


PROVIDER_BUNDLE = ProviderBundle(
    browser_asset_policy=BrowserAssetPolicy(
        click_supplements=True,
        supplement_download_query_fallback=True,
        supplement_exact_href=True,
        supplement_activate=_activate_attachment,
        target_match_kinds=("*",),
        context_request_first=True,
    ),
    browser_page_policy=BrowserPagePolicy(
        empty_request=_is_sidebar_metrics_url,
        readiness_per_candidate=True,
        document_hosts=("pnas.org", "www.pnas.org"),
    ),
    client_factory=PnasClient,
    catalog=_PROVIDER_SPEC,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        noise_profile=_PROVIDER_DEFINITION.noise_profile,
        cleanup=ProviderCleanupRules(
            markdown_promo_tokens=PNAS_MARKDOWN_PROMO_TOKENS,
            extraction_drop_keywords=("signup-alert-ad", "tab-nav"),
        ),
        availability=AvailabilityPolicy(
            paywall_gate_selectors="#bodymatter > .core-container > .denial-block",
            paywall_gate_pattern=r"view all access options to continue reading this article",
            paywall_paragraph_selector="p, [role='paragraph']",
            paywall_entitlement_signals=("pnas_paywall_no_access",),
            name="pnas",
            site_rule_overrides=PNAS_SITE_RULE_OVERRIDES,
            datalayer_signal_set=PNAS_SIGNAL_SET,
        ),
        front_matter=ProviderFrontMatterRules(
            exact_texts=PNAS_FRONT_MATTER_EXACT_TEXTS,
            contains_tokens=ATYPON_FRONT_MATTER_CONTAINS_TOKENS,
            publication_keywords=PNAS_FRONT_MATTER_PUBLICATION_KEYWORDS,
        ),
        dom_hooks=DomHooks(
            before_block_normalization=_pnas_html.pnas_before_block_normalization,
        ),
        markdown_hooks=MarkdownHooks(
            suppress_missing_abstract=_pnas_html.pnas_suppress_missing_abstract,
        ),
    ),
    sources=_PROVIDER_DEFINITION.sources,
)

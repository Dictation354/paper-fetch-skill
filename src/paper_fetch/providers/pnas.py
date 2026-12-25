"""PNAS provider client."""

from __future__ import annotations

from functools import partial
from urllib.parse import urlsplit

from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import (
    PNAS_SITE_RULE_OVERRIDES,
    ProviderHtmlRules,
)
from ..publisher_identity import normalize_doi
from ..quality.html_signals import PNAS_SIGNAL_SET
from . import _pnas_html
from ._definitions import PROVIDER_DEFINITIONS
from ._registry import BrowserAssetPolicy, BrowserPagePolicy, ProviderBundle
from .browser_runtime.types import BrowserHtmlReadiness
from .browser_workflow.client import BrowserWorkflowClient
from .browser_workflow.fetchers.click import (
    page_link,
    verified_supplement_filename,
)
from .browser_workflow.profile import BrowserWorkflowPolicy, ProviderBrowserProfile

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["pnas"]

_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog


def _is_sidebar_metrics_url(url: str) -> bool:
    parsed = urlsplit(url)
    return (
        parsed.hostname == "www.pnas.org"
        and parsed.path == "/pb/widgets/fullSideBarMetric/getResponse"
    )


PNAS_BROWSER_PROFILE = ProviderBrowserProfile(
    catalog=_PROVIDER_SPEC,
    fallback_author_extractor=_pnas_html.extract_authors,
    html_readiness=BrowserHtmlReadiness(wait_for_article_body=True),
    policy=BrowserWorkflowPolicy(
        preview_fallback=False,
        supplementary_index_wait_seconds=8.0,
        blocked_resource_types=("image", "font", "media"),
    ),
)


class PnasClient(BrowserWorkflowClient):
    name = _PROVIDER_SPEC.name
    profile = PNAS_BROWSER_PROFILE
    asset_rescan = "html"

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


def _load_image(request, article, fetch):
    return request() or article() or fetch()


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
        supplement_budget_ms=180_000,
        click_supplements="during_body",
        download_filename=verified_supplement_filename,
        supplement_link=partial(page_link, exact_href=True),
        supplement_activate=_activate_attachment,
        target_match_kinds=("*",),
        load_image=_load_image,
        small_formula_images=True,
    ),
    browser_page_policy=BrowserPagePolicy(
        extract_source_markdown=_pnas_html.extract_source_markdown,
        extract_asset_html_scopes=_pnas_html.extract_asset_html_scopes,
        scoped_asset_extractor=_pnas_html.scoped_asset_extractor,
        body_selectors=(
            "#bodymatter [data-extent='bodymatter'][property='articleBody']",
            "#bodymatter [property='articleBody']",
            "#bodymatter [data-extent='bodymatter']",
            "#bodymatter",
        ),
        snapshot="main",
        body_probe="""readText = node => node.textContent; paragraphs = "p, [role='paragraph']";""",
        empty_request=_is_sidebar_metrics_url,
        readiness_per_candidate=True,
        document_hosts=("pnas.org", "www.pnas.org"),
    ),
    client_factory=PnasClient,
    catalog=_PROVIDER_SPEC,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        noise_profile=_PROVIDER_DEFINITION.noise_profile,
        availability=AvailabilityPolicy(
            paywall_gate_selectors="#bodymatter > .core-container > .denial-block",
            paywall_gate_pattern=r"view all access options to continue reading this article",
            paywall_paragraph_selector="p, [role='paragraph']",
            paywall_entitlement_signals=("pnas_paywall_no_access",),
            name="pnas",
            site_rule_overrides=PNAS_SITE_RULE_OVERRIDES,
            datalayer_signal_set=PNAS_SIGNAL_SET,
        ),
    ),
)

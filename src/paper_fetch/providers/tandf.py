"""Taylor & Francis Online provider client."""

from __future__ import annotations

from functools import partial

from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import (
    ProviderAssetRules,
    ProviderHtmlRules,
)
from . import _tandf_dom, _tandf_html, _tandf_page
from ._definitions import PROVIDER_DEFINITIONS
from ._registry import BrowserAssetPolicy, BrowserPagePolicy, ProviderBundle
from .atypon_browser_workflow.asset_scopes import (
    extract_browser_workflow_asset_html_scopes,
)
from .browser_workflow.client import BrowserWorkflowClient
from .browser_workflow.profile import ProviderBrowserProfile

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["tandf"]

_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog

TANDF_BROWSER_PROFILE = ProviderBrowserProfile(
    catalog=_PROVIDER_SPEC,
    prefer_trusted_landing=True,
    fallback_author_extractor=_tandf_html.extract_authors,
    blocked_resource_types=("image", "font", "media"),
)


class TandfClient(BrowserWorkflowClient):
    extract_asset_html_scopes = staticmethod(
        partial(
            extract_browser_workflow_asset_html_scopes,
            publisher=_PROVIDER_SPEC.name,
            select_scopes=_tandf_html.extract_asset_html_scopes,
            refine=_tandf_dom.refine_selected_container,
        )
    )
    name = _PROVIDER_SPEC.name
    supplementary_extractor = staticmethod(
        _tandf_html._extract_tandf_supplementary_assets
    )
    profile = TANDF_BROWSER_PROFILE


__all__ = ["TandfClient"]


PROVIDER_BUNDLE = ProviderBundle(
    browser_page_policy=BrowserPagePolicy(
        extract_source_markdown=_tandf_html.extract_source_markdown,
        prepare_browser_page=_tandf_page.prepare_browser_page,
        scoped_asset_extractor=_tandf_html.scoped_asset_extractor,
        body_selectors=(
            "#itemFullTextId",
            "#html_fulltext",
            ".hlFld-Fulltext",
            ".articleSection",
            ".article-body",
        ),
    ),
    browser_asset_policy=BrowserAssetPolicy(
        click_supplements="serial", image_navigation="commit"
    ),
    client_factory=TandfClient,
    catalog=_PROVIDER_SPEC,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        assets=ProviderAssetRules(
            supplementary_text_tokens=(_tandf_html.TANDF_SUPPLEMENTARY_TEXT_TOKENS),
        ),
        availability=AvailabilityPolicy(
            site_rule_overrides=_tandf_html.TANDF_SITE_RULE_OVERRIDES,
        ),
    ),
)

"""Taylor & Francis Online provider client."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import (
    ProviderAssetRules,
    ProviderHtmlRules,
)
from ..provider_catalog import provider_domain_matches
from ..publisher_identity import normalize_doi
from ..utils import extend_unique, normalize_text
from . import _tandf_dom, _tandf_html, _tandf_page
from ._definitions import PROVIDER_DEFINITIONS
from ._registry import BrowserAssetPolicy, BrowserPagePolicy, ProviderBundle
from .browser_workflow.client import BrowserWorkflowClient
from .browser_workflow.profile import ProviderBrowserProfile

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["tandf"]

_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog

TANDF_BROWSER_PROFILE = ProviderBrowserProfile(
    catalog=_PROVIDER_SPEC,
    fallback_author_extractor=_tandf_html.extract_authors,
    blocked_resource_types=("image", "font", "media"),
)


class TandfClient(BrowserWorkflowClient):
    name = _PROVIDER_SPEC.name
    supplementary_extractor = staticmethod(
        _tandf_html._extract_tandf_supplementary_assets
    )
    profile = TANDF_BROWSER_PROFILE

    def html_candidates(self, doi: str, metadata: Mapping[str, Any]) -> list[str]:
        normalized_doi = normalize_doi(doi)
        candidates: list[str] = []
        landing = normalize_text(str(metadata.get("landing_page_url") or ""))
        if provider_domain_matches(self.name, urlsplit(landing).hostname):
            extend_unique(candidates, [landing])
        extend_unique(candidates, super().html_candidates(normalized_doi, metadata))
        return candidates


__all__ = ["TandfClient"]


PROVIDER_BUNDLE = ProviderBundle(
    browser_page_policy=BrowserPagePolicy(
        extract_source_markdown=_tandf_html.extract_source_markdown,
        prepare_browser_page=_tandf_page.prepare_browser_page,
        refine_selected_container=_tandf_dom.refine_selected_container,
        extract_asset_html_scopes=_tandf_html.extract_asset_html_scopes,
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

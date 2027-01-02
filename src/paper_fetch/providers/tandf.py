"""Taylor & Francis Online provider client."""

from __future__ import annotations

from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import ProviderHtmlRules
from . import _tandf_html, _tandf_page, _tandf_tables
from ._definitions import PROVIDER_DEFINITIONS
from ._registry import BrowserAssetPolicy, BrowserPagePolicy, ProviderBundle
from .browser_workflow.client import BrowserWorkflowClient
from .browser_workflow.profile import ProviderBrowserProfile

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["tandf"]

_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog

TANDF_BROWSER_PROFILE = ProviderBrowserProfile(
    catalog=_PROVIDER_SPEC,
    prefer_trusted_landing=True,
    blocked_resource_types=("image", "font", "media"),
)


class TandfClient(BrowserWorkflowClient):
    name = _PROVIDER_SPEC.name
    profile = TANDF_BROWSER_PROFILE


__all__ = ["TandfClient"]


PROVIDER_BUNDLE = ProviderBundle(
    required_resources=lambda params, _: list(params.get("table_csv", {}).values()),
    snapshot_parameters=("table_csv",),
    browser_page_policy=BrowserPagePolicy(
        extract_source_markdown=_tandf_html.extract_source_markdown,
        prepare_browser_page=_tandf_page.prepare_browser_page,
        register_article_inputs=_tandf_tables.register_table_csv,
        public_article_fields=_tandf_tables.public_article_fields,
        replay_article_html=_tandf_tables.replay_article_html,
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
    attachment_role=_tandf_html.attachment_role,
    material_fields=_tandf_html.material_fields,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        availability=AvailabilityPolicy(
            site_rule_overrides=_tandf_html.TANDF_SITE_RULE_OVERRIDES,
        ),
    ),
)

"""Cambridge Core journal articles through the managed browser."""

from __future__ import annotations

from collections.abc import Mapping
from functools import partial
from typing import Any
from urllib.parse import quote

from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import ProviderHtmlRules
from ..metadata.types import ProviderMetadata
from ..publisher_identity import normalize_doi
from ..runtime import RuntimeContext
from . import _cambridge_html
from ._definitions import PROVIDER_DEFINITIONS
from ._registry import BrowserAssetPolicy, BrowserPagePolicy, ProviderBundle
from .base import RawFulltextPayload
from .browser_runtime.types import BrowserHtmlReadiness
from .browser_workflow.client import BrowserWorkflowClient
from .browser_workflow.fetchers.click import page_link
from .browser_workflow.profile import ProviderBrowserProfile

_DEFINITION = PROVIDER_DEFINITIONS["cambridge"]


class CambridgeClient(BrowserWorkflowClient):
    name = _DEFINITION.catalog.name
    profile = ProviderBrowserProfile(
        catalog=_DEFINITION.catalog,
        html_readiness=BrowserHtmlReadiness(
            wait_for_article_body=False,
            selector=f"{_cambridge_html.BODY} p, #article-tab .article-abstract .no-content",
        ),
        blocked_resource_types=("image", "font", "media"),
    )

    def fetch_raw_fulltext(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        return super().fetch_raw_fulltext(
            doi, {**metadata, "doi": normalize_doi(doi)}, context=context
        )

    def html_candidates(self, doi: str, metadata: Mapping[str, Any]) -> list[str]:
        candidates = []
        for key in ("source_url", "landing_page_url"):
            url = str(metadata.get(key) or "").strip()
            if _cambridge_html.is_journal_landing(url):
                candidates.append(url)
        if doi:
            candidates.append(f"https://doi.org/{quote(normalize_doi(doi), safe='/')}")
        return list(dict.fromkeys(candidates))

    def pdf_candidates(self, doi: str, metadata: ProviderMetadata) -> list[str]:
        # Cambridge's Crossref similarity-checking link is not an article PDF.
        return []

    pdf_candidates_from_html = staticmethod(_cambridge_html.pdf_candidates_from_html)
    extract_markdown = staticmethod(_cambridge_html.extract_markdown)


def _show_materials(capture, link, raw_href):
    if not link.is_visible():
        capture.page.locator(
            'a[role="tab"][aria-controls="supplementary-materials-tab"]'
        ).click(timeout=capture.remaining_ms())
        link.wait_for(state="visible", timeout=capture.remaining_ms())
    return link


PROVIDER_BUNDLE = ProviderBundle(
    catalog=_DEFINITION.catalog,
    client_factory=CambridgeClient,
    owns_attachment_inventory=True,
    attachment_role=_cambridge_html.attachment_role,
    material_fields=_cambridge_html.material_fields,
    browser_pdf_mode="browser",
    browser_page_policy=BrowserPagePolicy(
        capture_document=_cambridge_html.capture_document,
        include_article_details=_cambridge_html.include_details,
    ),
    browser_asset_policy=BrowserAssetPolicy(
        click_supplements="serial",
        supplement_link=partial(page_link, scope="#supplementary-materials-tab"),
        prepare_control=_show_materials,
    ),
    html_rules=ProviderHtmlRules(
        name=_DEFINITION.rules_name,
        license_scope="#article-tab .article-details .creative-commons__description",
        availability=AvailabilityPolicy(
            site_rule_overrides={"candidate_selectors": [_cambridge_html.BODY]},
            paywall_abstract_selector=(
                ".article-abstract .abstract:is([data-abstract-type=normal], "
                "[data-abstract-type=online-only])"
            ),
            paywall_body_selector=_cambridge_html.BODY,
            paywall_paragraph_selector="p:not(.caption p, .table-wrap-foot p)",
            paywall_hosts=_DEFINITION.catalog.domains,
        ),
    ),
)

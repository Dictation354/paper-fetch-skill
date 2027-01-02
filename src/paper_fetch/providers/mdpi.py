"""MDPI provider client."""

from __future__ import annotations

from collections.abc import Mapping
from functools import partial
from typing import Any

from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import ProviderHtmlRules
from ..mdpi_url import is_mdpi_url, mdpi_landing_url_from_doi
from ..publisher_identity import normalize_doi
from ..reason_codes import (
    EMPTY_ARTICLE_SHELL,
    INSUFFICIENT_BODY,
    STRUCTURED_ARTICLE_NOT_FULLTEXT,
    STRUCTURED_MISSING_BODY_SECTIONS,
)
from ..utils import normalize_text
from . import _mdpi_assets, _mdpi_dom, _mdpi_markdown, _mdpi_snapshot
from ._definitions import PROVIDER_DEFINITIONS
from ._pdf_candidates import extract_pdf_url_from_crossref
from ._registry import (
    BrowserAssetPolicy,
    BrowserPagePolicy,
    ProviderBundle,
)
from .browser_runtime.types import BrowserHtmlReadiness
from .browser_workflow.client import BrowserWorkflowClient
from .browser_workflow.fetchers.click import page_link, reveal_control
from .browser_workflow.profile import ProviderBrowserProfile
from .browser_workflow.shared import normalize_browser_url

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["mdpi"]

_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog

MDPI_BROWSER_PROFILE = ProviderBrowserProfile(
    catalog=_PROVIDER_SPEC,
    html_readiness=BrowserHtmlReadiness(wait_for_article_body=True),
    blocked_resource_types=("image", "font", "media"),
)


def _finish_html_review(candidates, result, *, accepted, reason):
    if not accepted and reason in {
        EMPTY_ARTICLE_SHELL,
        INSUFFICIENT_BODY,
        STRUCTURED_ARTICLE_NOT_FULLTEXT,
        STRUCTURED_MISSING_BODY_SECTIONS,
        "article_container_not_found",
    }:
        source = normalize_browser_url(result.source_url)
        for index, candidate in enumerate(candidates):
            if normalize_browser_url(candidate) == source:
                return result, candidates[index + 1 :]
    return result, []


def _mdpi_landing_url(
    metadata: Mapping[str, Any], doi: str | None = None
) -> str | None:
    landing = normalize_text(str(metadata.get("landing_page_url") or ""))
    if is_mdpi_url(landing):
        return landing
    derived = mdpi_landing_url_from_doi(doi or str(metadata.get("doi") or ""))
    if derived:
        return derived
    return None


def _metadata_pdf_urls(metadata: Mapping[str, Any]) -> list[str]:
    urls: list[str] = []
    for item in metadata.get("fulltext_links") or ():
        if not isinstance(item, Mapping):
            continue
        content_type = normalize_text(str(item.get("content_type") or "")).lower()
        url = normalize_text(str(item.get("url") or ""))
        if url and ("pdf" in content_type or url.rstrip("/").endswith("/pdf")):
            urls.append(url)
    crossref_pdf = extract_pdf_url_from_crossref(metadata)
    if crossref_pdf:
        urls.append(crossref_pdf)
    return list(dict.fromkeys(urls))


class MdpiClient(BrowserWorkflowClient):
    name = _PROVIDER_SPEC.name
    profile = MDPI_BROWSER_PROFILE
    article_asset_failure_warning = False

    def html_candidates(self, doi: str, metadata: Mapping[str, Any]) -> list[str]:
        normalized_doi = normalize_doi(doi)
        candidates: list[str] = []
        landing = _mdpi_landing_url(metadata, normalized_doi)
        if landing:
            candidates.append(landing)
        if normalized_doi:
            candidates.append(f"https://doi.org/{normalized_doi}")
        return list(dict.fromkeys(candidate for candidate in candidates if candidate))

    def pdf_candidates(self, doi: str, metadata: Mapping[str, Any]) -> list[str]:
        normalized_doi = normalize_doi(doi)
        candidates: list[str] = []
        landing = _mdpi_landing_url(
            metadata,
            str(metadata.get("doi") or normalized_doi or ""),
        )
        pdf_from_landing = _mdpi_assets.mdpi_pdf_url_from_landing_url(landing)
        if pdf_from_landing:
            candidates.append(pdf_from_landing)
        candidates.extend(_metadata_pdf_urls(metadata))
        return list(dict.fromkeys(candidate for candidate in candidates if candidate))

    def extract_markdown(
        self,
        html_text: str,
        final_url: str,
        *,
        metadata: Mapping[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        return _mdpi_markdown.extract_markdown(
            html_text,
            final_url,
            metadata=metadata,
        )


def reveal_supplement(page, link, visible_link, remaining_ms):
    if link.is_visible():
        return
    modal = link.locator("xpath=ancestor::*[@id='supplementaryModal']")
    if modal.count():
        controls = page.locator("[data-reveal-id='supplementaryModal']")
        for index in range(controls.count()):
            if controls.nth(index).is_visible():
                controls.nth(index).click(timeout=remaining_ms())
                break
        visible_link.wait_for(state="visible", timeout=remaining_ms())


class _MdpiAssetPolicy(BrowserAssetPolicy):
    def image_locator(self, host, path, query, rendition):
        from ..mdpi_url import mdpi_image_locator

        host, ignored = mdpi_image_locator(host, path, query)
        return host, path, ignored


PROVIDER_BUNDLE = ProviderBundle(
    attachment_role=_mdpi_assets.attachment_role,
    attachment_alias=_mdpi_assets.attachment_alias,
    material_fields=_mdpi_assets.material_fields,
    browser_page_policy=BrowserPagePolicy(
        public_article_fields=_mdpi_snapshot.public_article_fields,
        register_article_inputs=_mdpi_snapshot.register_article_inputs,
        finish_http_review=_finish_html_review,
        body_selectors=(".html-article-content", "#article-contents", ".prose-article"),
    ),
    browser_asset_policy=_MdpiAssetPolicy(
        supplement_link=partial(page_link, prefer_visible=True),
        prepare_control=partial(reveal_control, reveal=reveal_supplement),
        click_supplements="serial",
    ),
    client_factory=MdpiClient,
    catalog=_PROVIDER_SPEC,
    html_rules=ProviderHtmlRules(
        license_scope="#html-copyright",
        prefer_stated_license=True,
        name=_PROVIDER_DEFINITION.rules_name,
        noise_profile=_PROVIDER_DEFINITION.noise_profile,
        availability=AvailabilityPolicy(
            site_rule_overrides=_mdpi_dom.MDPI_SITE_RULE_OVERRIDES,
        ),
    ),
)

"""Annual Reviews provider client."""

from __future__ import annotations

from collections.abc import Mapping
from functools import partial
from typing import Any
from urllib.parse import quote, urlparse

from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import (
    ProviderHtmlRules,
)
from ..provider_catalog import (
    host_matches_domain,
)
from ..publisher_identity import normalize_doi
from ..runtime import RuntimeContext
from ..utils import extend_unique, normalize_text
from . import _annualreviews_html
from ._annualreviews_supplement_click import activate_supplement, reveal_supplement
from ._definitions import PROVIDER_DEFINITIONS
from ._pdf_candidates import build_direct_pdf_candidates
from ._registry import BrowserAssetPolicy, BrowserPagePolicy, ProviderBundle
from .base import RawFulltextPayload
from .browser_workflow.client import BrowserWorkflowClient
from .browser_workflow.fetchers.click import reveal_control
from .browser_workflow.profile import BrowserWorkflowPolicy, ProviderBrowserProfile

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["annualreviews"]

_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog

ANNUALREVIEWS_BROWSER_PROFILE = ProviderBrowserProfile(
    catalog=_PROVIDER_SPEC,
    fallback_author_extractor=_annualreviews_html.extract_authors,
    policy=BrowserWorkflowPolicy(
        blocked_resource_types=("image", "font", "media"),
        direct_figure_page_fallback=True,
    ),
)


def _is_annualreviews_url(value: str | None) -> bool:
    hostname = urlparse(normalize_text(value)).hostname
    return any(
        host_matches_domain(hostname, domain) for domain in _PROVIDER_SPEC.domains
    )


class AnnualreviewsClient(BrowserWorkflowClient):
    name = _PROVIDER_SPEC.name
    profile = ANNUALREVIEWS_BROWSER_PROFILE

    def html_candidates(self, doi: str, metadata: Mapping[str, Any]) -> list[str]:
        normalized_doi = normalize_doi(doi)
        candidates: list[str] = []
        landing = normalize_text(str(metadata.get("landing_page_url") or ""))
        if _is_annualreviews_url(landing):
            extend_unique(candidates, [landing])
        if normalized_doi:
            quoted = quote(normalized_doi, safe="/")
            extend_unique(
                candidates,
                [
                    f"https://www.annualreviews.org/content/journals/{quoted}",
                    f"https://www.annualreviews.org/doi/{quoted}",
                    f"https://doi.org/{quoted}",
                ],
            )
        return candidates

    def pdf_candidates(self, doi: str, metadata: Mapping[str, Any]) -> list[str]:
        normalized_doi = normalize_doi(doi)
        if not normalized_doi:
            return []
        source_url = normalize_text(
            str(metadata.get("landing_page_url") or "")
        ) or _annualreviews_html.direct_article_url(normalized_doi)
        return build_direct_pdf_candidates(
            metadata,
            source_url=source_url,
            direct_pdf_url=_annualreviews_html.direct_pdf_url(normalized_doi),
        )

    def extract_markdown(
        self,
        html_text: str,
        final_url: str,
        *,
        metadata: Mapping[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        return _annualreviews_html.extract_markdown(
            html_text,
            final_url,
            metadata=metadata,
        )

    def to_article_model(
        self,
        metadata: Mapping[str, Any],
        raw_payload: RawFulltextPayload,
        *,
        downloaded_assets: list[Mapping[str, Any]] | None = None,
        asset_failures: list[Mapping[str, Any]] | None = None,
        context: RuntimeContext | None = None,
    ):
        effective_metadata = dict(metadata)
        content = raw_payload.content
        extraction = content.diagnostics.get("extraction")
        title = (
            normalize_text(str(extraction.get("title") or ""))
            if isinstance(extraction, Mapping)
            else ""
        )
        doi = normalize_doi(str(effective_metadata.get("doi") or ""))
        current_title = normalize_text(str(effective_metadata.get("title") or ""))
        if title and (
            not current_title or (doi and normalize_doi(current_title) == doi)
        ):
            effective_metadata["title"] = title
        if content.route_kind == "html":
            downloaded_assets = [
                dict(asset, render_state="inline")
                if asset.get("kind") == "figure"
                else asset
                for asset in (downloaded_assets or [])
            ]
        return super().to_article_model(
            effective_metadata,
            raw_payload,
            downloaded_assets=downloaded_assets,
            asset_failures=asset_failures,
            context=context,
        )

    page_asset_extractor = staticmethod(_annualreviews_html.extract_scoped_html_assets)


__all__ = ["AnnualreviewsClient"]


PROVIDER_BUNDLE = ProviderBundle(
    browser_page_policy=BrowserPagePolicy(
        body_selectors=("#itemFullTextId", "#html_fulltext", ".articleSection"),
    ),
    browser_asset_policy=BrowserAssetPolicy(
        supplement_budget_ms=180_000,
        prepare_control=partial(reveal_control, reveal=reveal_supplement),
        supplement_activate=activate_supplement,
        click_supplements="during_body",
        figure_page_ready_selector="img.content-image[src], img.content-image[data-src]",
        figure_page_requires_caller_thread=True,
    ),
    client_factory=AnnualreviewsClient,
    catalog=_PROVIDER_SPEC,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        noise_profile=_PROVIDER_DEFINITION.noise_profile,
        availability=AvailabilityPolicy(
            paywall_gate_selectors=".js-launch-price-overlay",
            name="annualreviews",
        ),
    ),
)

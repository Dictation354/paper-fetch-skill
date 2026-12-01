"""American Meteorological Society provider client."""

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Mapping
from typing import Any

from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import (
    AMS_SITE_RULE_OVERRIDES,
    ProviderFormulaRules,
    ProviderHtmlRules,
)
from ..publisher_identity import normalize_doi
from ..quality.html_signals import AMS_TEXT_MARKER_SIGNAL_SET
from ..utils import extend_unique, normalize_text
from . import _ams_authors, browser_workflow
from ._definitions import PROVIDER_DEFINITIONS
from ._registry import BrowserAssetPolicy, ProviderBundle

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["ams"]

_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog

AMS_BROWSER_PROFILE = browser_workflow.make_atypon_browser_profile(
    "ams",
    catalog=_PROVIDER_SPEC,
    fallback_author_extractor=_ams_authors.extract_authors,
    policy=browser_workflow.BrowserWorkflowPolicy(
        blocked_resource_types=("image", "font", "media"),
    ),
)
AMS_SICI_DOI_PATTERN = re.compile(
    r"^10\.1175/[0-9]{4}-[0-9]{4}\(\d{4}\)\d{3}<[^>]+>2\.0\.co;2$",
    flags=re.IGNORECASE,
)


def _ams_old_style_doi_url(doi: str) -> str | None:
    normalized = normalize_text(doi)
    if not AMS_SICI_DOI_PATTERN.match(normalized):
        return None
    return f"https://doi.org/{urllib.parse.quote(normalized, safe='/')}"


def _ams_pdf_candidate_urls_from_landing_url(
    landing_page_url: str | None, *, derive_from_article_url: bool
) -> list[str]:
    url = normalize_text(landing_page_url)
    if not url:
        return []
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return []

    candidates: list[str] = []

    def append_path(path: str, query: str = "") -> None:
        candidate = urllib.parse.urlunparse(
            (parsed.scheme, parsed.netloc, path, "", query, "")
        )
        extend_unique(candidates, [candidate])

    path = parsed.path
    lowered_path = path.lower()
    if "/downloadpdf/" in lowered_path or lowered_path.endswith(".pdf"):
        append_path(path, parsed.query)
        return candidates

    if not derive_from_article_url or not path.startswith("/view/"):
        return candidates

    suffix = path.removeprefix("/view")
    for prefix in ("/downloadpdf", "/downloadpdf/view"):
        append_path(f"{prefix}{suffix}")
        if suffix.lower().endswith(".xml"):
            append_path(f"{prefix}{suffix[:-4]}.pdf")
    return candidates


class AmsClient(browser_workflow.BrowserWorkflowClient):
    name = AMS_BROWSER_PROFILE.name
    profile = AMS_BROWSER_PROFILE

    def fetch_raw_fulltext(self, doi, metadata, *, context=None):
        from ..auth import require_ams_auth

        require_ams_auth(self.env, provider=self.name)
        return super().fetch_raw_fulltext(doi, metadata, context=context)

    def _download_browser_backed_related_assets(
        self, doi, metadata, raw_payload, output_dir, *, asset_profile="all", **kwargs
    ):
        from ..auth import require_ams_auth

        if output_dir is not None and asset_profile != "none":
            require_ams_auth(self.env, provider=self.name)
        return super()._download_browser_backed_related_assets(
            doi,
            metadata,
            raw_payload,
            output_dir,
            asset_profile=asset_profile,
            **kwargs,
        )

    def html_candidates(self, doi: str, metadata: Mapping[str, Any]) -> list[str]:
        candidates: list[str] = []
        extend_unique(candidates, super().html_candidates(doi, metadata))
        old_style_doi_url = _ams_old_style_doi_url(doi)
        if old_style_doi_url:
            extend_unique(candidates, [old_style_doi_url])
        return candidates

    def pdf_candidates(self, doi: str, metadata: Mapping[str, Any]) -> list[str]:
        candidates: list[str] = []
        normalized_doi = normalize_doi(doi) or normalize_text(doi)
        old_style_doi = bool(AMS_SICI_DOI_PATTERN.match(normalized_doi))
        crossref_pdf_url = browser_workflow.extract_pdf_url_from_crossref(metadata)
        if crossref_pdf_url:
            extend_unique(candidates, [crossref_pdf_url])
        for key in ("landing_page_url", "source_url"):
            extend_unique(
                candidates,
                _ams_pdf_candidate_urls_from_landing_url(
                    str(metadata.get(key) or "") or None,
                    derive_from_article_url=not old_style_doi,
                ),
            )
        return candidates


PROVIDER_BUNDLE = ProviderBundle(
    browser_asset_policy=BrowserAssetPolicy(click_supplements=True),
    client_factory=AmsClient,
    catalog=_PROVIDER_SPEC,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        availability=AvailabilityPolicy(
            paywall_gate_selectors="button[data-popover-anchor]",
            paywall_gate_pattern=r"purchase article",
            paywall_gate_text="Purchase article",
            paywall_body_selector="#articleBody",
            name="ams",
            site_rule_overrides=AMS_SITE_RULE_OVERRIDES,
            text_marker_signal_set=AMS_TEXT_MARKER_SIGNAL_SET,
        ),
        formula=ProviderFormulaRules(
            container_tokens=("formula",),
            display_selectors=("div.formula",),
        ),
    ),
    sources=_PROVIDER_DEFINITION.sources,
)

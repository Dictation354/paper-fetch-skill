"""American Meteorological Society provider client."""

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Mapping
from typing import Any

from ..browser_runtime_policy import selected_backend
from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import (
    ProviderFormulaRules,
    ProviderHtmlRules,
)
from ..http import diagnostic_url_payload
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..provider_catalog import provider_domain_matches
from ..publisher_identity import normalize_doi
from ..quality.access_boundary import confirmed_paywall
from ..quality.html_signals import AMS_TEXT_MARKER_SIGNAL_SET
from ..reason_codes import (
    AUTH_REQUIRED,
    NO_ACCESS,
    NO_RESULT,
    NOT_CONFIGURED,
    PUBLISHER_PAYWALL,
)
from ..utils import extend_unique, normalize_text
from . import _ams_assets, _ams_markdown, _ams_snapshot
from ._definitions import PROVIDER_DEFINITIONS
from ._pdf_candidates import extract_pdf_url_from_crossref
from ._registry import BrowserAssetPolicy, BrowserPagePolicy, ProviderBundle
from .base import ProviderFailure
from .browser_workflow.client import BrowserWorkflowClient
from .browser_workflow.profile import ProviderBrowserProfile

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["ams"]

_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog

AMS_SITE_RULE_OVERRIDES: dict[str, Any] = {
    "candidate_selectors": [
        "#articleBody",
        "#contentRoot",
        ".component-content-item.component-container.container-fulltext-display",
        ".component-content-item.component-content-html",
        ".article__fulltext",
        ".articleFullText",
        ".NLM_article",
        ".NLM_body",
        "#bodymatter",
    ],
    "remove_selectors": [".article__toolbar", ".article__metrics", ".core-collateral"],
    "drop_keywords": {"citation"},
}

AMS_BROWSER_PROFILE = ProviderBrowserProfile(
    catalog=_PROVIDER_SPEC,
    blocked_resource_types=("image", "font", "media"),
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


class AmsClient(BrowserWorkflowClient):
    name = _PROVIDER_SPEC.name

    def supplementary_index(self, doi, metadata, context, *, download):
        from ..auth import require_ams_auth

        require_ams_auth(self.env, provider=self.name)
        return super().supplementary_index(doi, metadata, context, download=download)

    profile = AMS_BROWSER_PROFILE

    def to_article_model(self, metadata, raw_payload, *, asset_failures=None, **kwargs):
        article = super().to_article_model(
            metadata, raw_payload, asset_failures=asset_failures, **kwargs
        )
        if (
            asset_failures
            and normalize_text(raw_payload.content.route_kind).lower() == "html"
            and article.quality.asset_failures
        ):
            _ams_markdown.mark_unavailable_formulas(article, asset_failures)
        return article

    def _direct_http_asset_mode(self, seed):
        return (
            normalize_text(str(seed.get("paper_fetch_html_fetcher") or ""))
            == "direct_http"
        )

    def fetch_raw_fulltext(self, doi, metadata, *, context=None):
        try:
            payload = super().fetch_raw_fulltext(doi, metadata, context=context)
        except ProviderFailure as exc:
            self._raise_for_site_auth(doi, metadata, exc)
            raise
        extraction = payload.content.diagnostics.get("extraction") or {}
        if QUALITY_FLAG_RETAINED_SOURCE_SECTIONS in extraction.get("quality_flags", []):
            self._raise_for_site_auth(
                doi,
                metadata,
                ProviderFailure(
                    NO_RESULT, "AMS returned only public sections.", trace=payload.trace
                ),
            )
        return payload

    def _raise_for_site_auth(self, doi, metadata, failure: ProviderFailure) -> None:
        reason = (
            PUBLISHER_PAYWALL
            if confirmed_paywall(failure)
            else next(
                (
                    code
                    for code in (failure.code, *(event.code for event in failure.trace))
                    if self._html_failure_code(code) == NO_ACCESS
                ),
                None,
            )
        )
        if reason is None:
            return
        landing_url = str(metadata.get("landing_page_url") or "")
        parsed_url = urllib.parse.urlparse(landing_url)
        if (
            parsed_url.scheme in {"http", "https"}
            and parsed_url.hostname
            and provider_domain_matches(self.name, parsed_url.hostname)
            and not _ams_pdf_candidate_urls_from_landing_url(
                landing_url, derive_from_article_url=False
            )
        ):
            auth_url = diagnostic_url_payload(landing_url)["url"]
        else:
            auth_url = f"https://doi.org/{urllib.parse.quote(doi, safe='/')}"
        details = dict(failure.diagnostics.details)
        details.pop("received_html", None)
        raise failure.with_updates(
            code=AUTH_REQUIRED,
            message=f"AMS requires authentication ({reason}); run `paper-fetch auth ams`.",
            provider=self.name,
            stage=failure.diagnostics.stage or "fulltext",
            retryable=False,
            details={
                "auth_url": auth_url,
                "challenge_reason": reason,
                "site_failure": details,
            },
        ) from failure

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
        crossref_pdf_url = extract_pdf_url_from_crossref(metadata)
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


def _propagate_failure(exc: ProviderFailure) -> bool:
    return exc.code == AUTH_REQUIRED or (
        exc.code == NOT_CONFIGURED and selected_backend(provider="ams") == "byparr"
    )


class _AmsAssetPolicy(BrowserAssetPolicy):
    def original_image_match(self, asset, url):
        original = urllib.parse.urlsplit(url)
        directory, _, filename = original.path.rpartition("/")
        stem, _, extension = filename.rpartition(".")
        if original.hostname != "journals.ametsoc.org" or extension.lower() not in {
            "tif",
            "tiff",
            "eps",
        }:
            return None
        matched = False
        for key in ("full_size_url", "preview_url", "url", "original_url"):
            if not asset.get(key):
                continue
            ref = urllib.parse.urlsplit(asset[key])
            folder, _, name = ref.path.rpartition("/")
            rendition = re.fullmatch(r"(?:full|inline)-(.+)\.jpg", name)
            if not rendition:
                continue
            if ref[:2] != original[:2] or folder != directory or rendition[1] != stem:
                return False
            matched = True
        if not matched:
            return None
        if asset.get("source_filename") and asset["source_filename"] != filename:
            return False
        anchor = asset.get("dom_id") or asset.get("anchor_key") or ""
        number = re.fullmatch(r"#?(?:fig(?:ure)?|f)[-_]?0*(\d+)([a-z]?)", anchor, re.I)
        figure = re.search(r"-f(\d+)([a-z]?)$", stem, re.I)
        if number and figure:
            return int(number[1]) == int(figure[1]) and (
                not number[2] or number[2].lower() == figure[2].lower()
            )
        return True

    def record_candidate_failure(self, asset, failed_attempt, previous):
        if asset.get("kind") != "formula":
            return
        assert failed_attempt.failure is not None
        diagnostic = failed_attempt.failure.diagnostic
        diagnostic["formula_urls"] = asset.get("formula_urls") or [asset["url"]]
        if previous and previous.failure:
            prior = previous.failure.diagnostic
            diagnostic["candidate_failures"] = [
                *prior.get("candidate_failures", []),
                {
                    k: prior[k]
                    for k in ("source_url", "reason", "status", "recovery_attempts")
                    if k in prior
                },
            ]


PROVIDER_BUNDLE = ProviderBundle(
    attachment_role=_ams_assets.attachment_role,
    attachment_alias=_ams_assets.attachment_alias,
    material_fields=_ams_assets.material_fields,
    browser_page_policy=BrowserPagePolicy(
        public_article_fields=_ams_snapshot.public_article_fields,
        register_article_inputs=_ams_snapshot.register_article_inputs,
        extract_source_markdown=_ams_markdown.extract_source_markdown,
        body_selectors=(
            "#articleBody",
            "#bodymatter",
            ".articleFullText",
            ".NLM_body",
            ".component-content-html",
            ".article__fulltext",
        ),
    ),
    propagate_failure=_propagate_failure,
    browser_asset_policy=_AmsAssetPolicy(click_supplements="during_body"),
    client_factory=AmsClient,
    catalog=_PROVIDER_SPEC,
    html_rules=ProviderHtmlRules(
        license_scope=".contributor-note contributor-notes p, .accessIcon .license-link",
        name=_PROVIDER_DEFINITION.rules_name,
        availability=AvailabilityPolicy(
            paywall_gate_selectors="button[data-popover-anchor]",
            paywall_gate_pattern=r"purchase article",
            paywall_gate_text="Purchase article",
            paywall_body_selector="#articleBody",
            site_rule_overrides=AMS_SITE_RULE_OVERRIDES,
            text_marker_signal_set=AMS_TEXT_MARKER_SIGNAL_SET,
        ),
        formula=ProviderFormulaRules(
            container_tokens=("formula",),
        ),
    ),
)

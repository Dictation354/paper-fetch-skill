"""Supplementary asset discovery and scoped asset extraction helpers."""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

from bs4 import BeautifulSoup, Tag

from ....models.schema import AssetProfile
from ....utils import normalize_text
from ..parsing import choose_parser
from ..provider_rules import provider_supplementary_text_tokens
from ..shared import source_selector
from .figures import extract_figure_assets
from .formulas import extract_formula_assets

GENERIC_SUPPLEMENTARY_TEXT_TOKENS = (
    "supplementary",
    "supplemental",
    "supporting information",
    "supporting material",
)


GENERIC_SUPPLEMENTARY_FILE_SUFFIXES = (
    ".pdf",
    ".csv",
    ".xlsx",
    ".xls",
    ".docx",
    ".doc",
    ".zip",
    ".txt",
    ".json",
    ".xml",
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".tif",
    ".tiff",
)


def supplementary_text_tokens_for_profile(
    noise_profile: str | None = None,
) -> tuple[str, ...]:
    return (
        *GENERIC_SUPPLEMENTARY_TEXT_TOKENS,
        *(provider_supplementary_text_tokens(noise_profile) if noise_profile else ()),
    )


def supplementary_file_suffixes(
    *, extra_suffixes: tuple[str, ...] = ()
) -> tuple[str, ...]:
    return tuple(dict.fromkeys([*GENERIC_SUPPLEMENTARY_FILE_SUFFIXES, *extra_suffixes]))


def has_supplementary_file_suffix(
    url: str, *, extra_suffixes: tuple[str, ...] = ()
) -> bool:
    lowered_url = normalize_text(str(url or "")).lower()
    return any(
        token in lowered_url
        for token in supplementary_file_suffixes(extra_suffixes=extra_suffixes)
    )


def _supplementary_anchor_is_supported(
    anchor: Any, *, noise_profile: str | None = None
) -> bool:
    if not isinstance(anchor, Tag):
        return False

    href = normalize_text(str(anchor.get("href") or ""))
    if not href or href.lower().startswith(("#", "javascript:")):
        return False
    text = normalize_text(anchor.get_text(" ", strip=True)).lower()
    if any(
        token in text for token in supplementary_text_tokens_for_profile(noise_profile)
    ):
        return True
    lowered_href = href.lower()
    if "/article-supplement/" in lowered_href:
        return True
    return has_supplementary_file_suffix(lowered_href)


def _supplementary_asset_from_anchor(
    anchor: Any,
    source_url: str,
    *,
    noise_profile: str | None = None,
) -> dict[str, str] | None:
    if not isinstance(anchor, Tag):
        return None
    if not _supplementary_anchor_is_supported(anchor, noise_profile=noise_profile):
        return None

    href = normalize_text(str(anchor.get("href") or ""))
    heading = (
        normalize_text(anchor.get_text(" ", strip=True)) or "Supplementary Material"
    )
    heading = re.sub(
        r"\s*\(\s*download\s+pdf\s*\)\s*$", "", heading, flags=re.IGNORECASE
    )
    absolute_href = urllib.parse.urljoin(source_url, href)
    return {
        "kind": "supplementary",
        "heading": heading,
        "caption": "",
        "section": "supplementary",
        "url": absolute_href,
        "source_href": href,
        "anchor_key": source_selector(anchor),
        **(
            {"source_control_selector": anchor["data-paper-fetch-source"]}
            if anchor.get("data-paper-fetch-source")
            else {}
        ),
        "source_page_url": source_url,
    }


def extract_supplementary_assets(
    html_text: str,
    source_url: str,
    *,
    noise_profile: str | None = None,
    source_objects: bool = False,
) -> list[dict[str, str]]:
    soup = BeautifulSoup(html_text, choose_parser())
    assets: dict[str, dict[str, str]] = {}
    for anchor in soup.find_all("a", href=True):
        asset = _supplementary_asset_from_anchor(
            anchor, source_url, noise_profile=noise_profile
        )
        if asset:
            key = asset["anchor_key"] if source_objects else asset["url"]
            if not source_objects:
                asset.pop("anchor_key")
                asset.pop("source_control_selector", None)
            assets.setdefault(key, asset)
    return list(assets.values())


def extract_html_assets(
    html_text: str,
    source_url: str,
    *,
    asset_profile: AssetProfile,
    noise_profile: str | None = None,
) -> list[dict[str, str]]:
    return extract_scoped_html_assets(
        html_text,
        source_url,
        asset_profile=asset_profile,
        supplementary_html_text=html_text,
        noise_profile=noise_profile,
    )


def extract_scoped_html_assets(
    body_html_text: str,
    source_url: str,
    *,
    asset_profile: AssetProfile,
    supplementary_html_text: str | None = None,
    noise_profile: str | None = None,
) -> list[dict[str, str]]:
    formula_assets = extract_formula_assets(
        body_html_text,
        source_url,
        noise_profile=noise_profile,
    )
    assets = extract_figure_assets(body_html_text, source_url)
    assets.extend(formula_assets)
    if asset_profile == "all":
        supplementary_scope = (
            body_html_text
            if supplementary_html_text is None
            else supplementary_html_text
        )
        assets.extend(
            extract_supplementary_assets(
                supplementary_scope,
                source_url,
                noise_profile=noise_profile,
            )
        )
    return assets


__all__ = [
    "GENERIC_SUPPLEMENTARY_FILE_SUFFIXES",
    "GENERIC_SUPPLEMENTARY_TEXT_TOKENS",
    "extract_html_assets",
    "extract_scoped_html_assets",
    "extract_supplementary_assets",
    "has_supplementary_file_suffix",
    "supplementary_file_suffixes",
    "supplementary_text_tokens_for_profile",
]

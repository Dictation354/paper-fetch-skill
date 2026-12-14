"""MDPI asset extraction helpers."""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

from bs4 import BeautifulSoup, Tag

from ..extraction.html.assets import (
    extract_figure_assets,
    extract_formula_assets,
    supplementary_file_suffixes,
)
from ..extraction.html.parsing import choose_parser
from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.markdown_render.sections import source_selector
from ..mdpi_url import is_mdpi_url
from ..models.markdown import (
    image_reference_candidates,
    image_references_match,
    iter_markdown_images,
)
from ..utils import extend_unique, normalize_text
from ._mdpi_dom import (
    MDPI_NOISE_PROFILE,
    _mark_article_regions,
    _merge_gallery_copies,
    _normalize_mdpi_dom,
    _select_article_container,
)
from ._mdpi_math import _restore_mdpi_lazy_math


def mark_inline_assets(markdown_text: str, assets: list[Any], source: str) -> None:
    if source != "mdpi_html" or not markdown_text or not assets:
        return
    inline_candidates = [
        image_reference_candidates(image.url)
        for image in iter_markdown_images(markdown_text)
        if image_reference_candidates(image.url)
    ]
    if not inline_candidates:
        return

    for asset in assets:
        kind = normalize_text(getattr(asset, "kind", None)).lower()
        if kind not in {"figure", "table", "formula", "equation"}:
            continue
        if normalize_text(getattr(asset, "section", None)).lower() in {
            "appendix",
            "supplementary",
        }:
            continue
        asset_candidates: set[str] = set()
        for field in (
            "path",
            "url",
            "original_url",
            "download_url",
            "source_url",
            "source_path",
            "source_href",
        ):
            asset_candidates |= image_reference_candidates(getattr(asset, field, None))
        if asset_candidates and any(
            image_references_match(asset_candidates, inline_candidate)
            for inline_candidate in inline_candidates
        ):
            asset.render_state = "inline"


def extract_pdf_urls(html_text: str, source_url: str | None = None) -> list[str]:
    soup = BeautifulSoup(html_text, choose_parser())
    urls: list[str] = []
    for selector, attr in (
        ("meta[name='citation_pdf_url']", "content"),
        ("link[type='application/pdf']", "href"),
        ("a[href$='/pdf']", "href"),
        ("a[href*='/pdf?']", "href"),
    ):
        for node in soup.select(selector):
            value = normalize_text(str(node.get(attr) or ""))
            if value:
                extend_unique(urls, [urllib.parse.urljoin(source_url or "", value)])
    return urls


def mdpi_pdf_url_from_landing_url(url: str | None) -> str | None:
    candidate = normalize_text(url)
    if not candidate:
        return None
    parsed = urllib.parse.urlparse(candidate)
    if not is_mdpi_url(candidate):
        return None
    path = parsed.path.rstrip("/")
    if not path:
        return None
    if path.endswith("/pdf") or "/pdf/" in path:
        return candidate
    if re.fullmatch(r"/[0-9]{4}-[0-9Xx]{3,4}/[0-9]+/[0-9]+/[0-9]+", path):
        return urllib.parse.urlunparse(parsed._replace(path=f"{path}/pdf", query=""))
    return None


def _supplementary_assets(soup: Tag, source_url: str) -> list[dict[str, str]]:
    assets = []
    supplement_selector = '[data-paper-fetch-section-kind="supplementary"]'
    for link in soup.select(
        supplement_selector + " a[href], #supplementaryModal a[href]"
    ):
        href = str(link["href"])
        url = urllib.parse.urljoin(source_url, href)
        path = urllib.parse.urlsplit(url).path.lower()
        if href.startswith("#") or not (
            (is_mdpi_url(url) and re.search(r"/s[0-9]+$", path))
            or path.endswith(supplementary_file_suffixes())
            or link.has_attr("download")
        ):
            continue
        parent = link.find_parent(["p", "div", "section"])
        assets.append(
            {
                "kind": "supplementary",
                "heading": link.get_text(" ", strip=True) or "Supplementary Material",
                "caption": parent.get_text(" ", strip=True) if parent else "",
                "url": url,
                "section": "supplementary",
                "anchor_key": source_selector(link),
                "source_href": href,
                "source_page_url": source_url,
            }
        )
    return assets


def extract_supplementary_index(
    html_text: str, source_url: str
) -> list[dict[str, str]]:
    soup = BeautifulSoup(html_text, choose_parser())
    _mark_article_regions(soup)
    assets = _supplementary_assets(soup, source_url)
    _bind_supplementary_modal_links(html_text, source_url, assets)
    return assets


def extract_scoped_html_assets(
    html_text: str,
    source_url: str,
    *,
    asset_profile,
) -> list[dict[str, str]]:
    soup = BeautifulSoup(html_text, choose_parser())
    container = _select_article_container(soup)
    if container is None:
        raise HtmlExtractionFailure(
            "article_container_not_found",
            "Could not identify the MDPI article container for assets.",
        )
    _restore_mdpi_lazy_math(soup, container)
    _merge_gallery_copies(container)
    _mark_article_regions(container)
    supplementary = (
        _supplementary_assets(soup, source_url) if asset_profile == "all" else []
    )
    for region in container.select(
        '[data-paper-fetch-section-kind="supplementary"], .html-fig_show, .html-table_show'
    ):
        region.decompose()
    # Normalize controls without relocating the source figure from its owner.
    container.name = "div"
    _normalize_mdpi_dom(container)
    assets = []
    for figure in container.select("figure"):
        key = source_selector(figure)
        for asset in extract_figure_assets(str(figure), source_url):
            asset["anchor_key"] = key
            assets.append(asset)
    assets.extend(
        extract_formula_assets(
            str(container), source_url, noise_profile=MDPI_NOISE_PROFILE
        )
    )
    _bind_explicit_cdn_download_urls(html_text, assets)
    if supplementary:
        _bind_supplementary_modal_links(html_text, source_url, supplementary)
    return [*assets, *supplementary]


def _bind_supplementary_modal_links(
    html_text: str, source_url: str, assets: list[dict[str, str]]
) -> None:
    """Retain the explicit versioned modal link for a DOI-form attachment."""
    soup = BeautifulSoup(html_text, choose_parser())
    article = urllib.parse.urlsplit(source_url)
    modal_links = soup.select("#supplementaryModal a[href]")
    modal_keys = {source_selector(link) for link in modal_links}
    for asset in assets:
        if asset.get("kind") != "supplementary":
            continue
        target = urllib.parse.urlsplit(asset.get("url") or "")
        suffix = target.path.rsplit("/", 1)[-1]
        if not re.fullmatch(r"s[0-9]+", suffix):
            continue
        candidates = []
        for anchor in modal_links:
            href = str(anchor.get("href") or "")
            candidate = urllib.parse.urlsplit(urllib.parse.urljoin(source_url, href))
            if (
                candidate.netloc == article.netloc
                and candidate.path == article.path.rstrip("/") + "/" + suffix
            ):
                candidates.append(href)
        if len(set(candidates)) == 1:
            asset["source_href"] = candidates[0]
            asset["source_page_url"] = source_url

    # The appendix's DOI-form alias and the modal may both be in scope.
    # Keep the appendix record when both activate the exact same modal URL.
    aliases = {
        urllib.parse.urljoin(source_url, asset["source_href"])
        for asset in assets
        if asset.get("kind") == "supplementary"
        and asset.get("source_href")
        and asset["url"] != urllib.parse.urljoin(source_url, asset["source_href"])
    }
    assets[:] = [
        asset
        for asset in assets
        if asset.get("anchor_key") not in modal_keys or asset.get("url") not in aliases
    ]


def _bind_explicit_cdn_download_urls(
    html_text: str, assets: list[dict[str, str]]
) -> None:
    """Bind relative body images to same-path CDN links in the figure gallery.

    Keep the body URL for inline matching. Only URLs actually present in this
    article are candidates; do not invent a CDN host or strip its query string.
    """
    soup = BeautifulSoup(html_text, choose_parser())
    by_path: dict[str, str] = {}
    for node in soup.select("a[href], img[src]"):
        value = normalize_text(str(node.get("href") or node.get("src") or ""))
        parsed = urllib.parse.urlparse(value)
        if (
            parsed.scheme == "https"
            and parsed.hostname == "pub.mdpi-res.com"
            and "/article_deploy/html/images/" in parsed.path
        ):
            by_path.setdefault(parsed.path, value)
    for asset in assets:
        original = asset.get("full_size_url") or asset.get("url") or ""
        if not is_mdpi_url(original):
            continue
        candidate = by_path.get(urllib.parse.urlparse(original).path)
        if candidate:
            asset.setdefault("download_url", candidate)


__all__ = [
    "extract_pdf_urls",
    "extract_scoped_html_assets",
    "mark_inline_assets",
    "mdpi_pdf_url_from_landing_url",
]

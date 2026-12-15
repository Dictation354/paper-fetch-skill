"""AMS asset extraction helpers."""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

from bs4 import BeautifulSoup, Tag

from ..common_patterns import TABLE_LABEL_PATTERN
from ..extraction.html.assets import extract_formula_assets
from ..extraction.html.parsing import choose_parser
from ..extraction.html.shared import mark_asset_sources
from ..image_tools import source_image_format_from_payload
from ..utils import normalize_text
from ._ams_dom import (
    _ams_full_image_src,
    _ams_gallery_href,
    _ams_inline_image,
    _finish_ams_dom,
    _normalize_ams_dom,
    _prepare_ams_dom,
    _render_ams_inline_text,
)
from ._ams_markdown import _normalize_ams_label_text

AMS_SOURCE_FIGURE_FORMATS = {"eps", "tiff"}


def _normalize_ams_asset_html(html_text: str) -> str:
    soup = BeautifulSoup(html_text, choose_parser())
    _normalize_ams_dom(soup)
    return str(soup)


def _table_label_text(node: Any) -> str:
    if not isinstance(node, Tag):
        return "Table"
    for selector in (".tableWrapLabel", ".label"):
        candidate = node.select_one(selector)
        if isinstance(candidate, Tag):
            text = _normalize_ams_label_text(
                candidate.get_text(" ", strip=True), kind="table"
            )
            if text:
                return text
    title = _normalize_ams_label_text(str(node.get("title") or ""), kind="table")
    match = TABLE_LABEL_PATTERN.search(title)
    if match:
        return f"Table {match.group(1)}."
    text = _normalize_ams_label_text(node.get_text(" ", strip=True), kind="table")
    match = TABLE_LABEL_PATTERN.search(text)
    if match:
        return f"Table {match.group(1)}."
    return "Table"


def _table_caption_text(node: Any, label: str) -> str:
    if not isinstance(node, Tag):
        return ""
    candidates: list[str] = []
    for selector in (".tableWrapCaption", ".caption", "figcaption", "caption"):
        caption_node = node.select_one(selector)
        if isinstance(caption_node, Tag):
            text = _render_ams_inline_text(caption_node)
            if text:
                candidates.append(text)
    title = normalize_text(str(node.get("title") or ""))
    if title:
        candidates.append(title)
    label_text = normalize_text(label).rstrip(".")
    for text in candidates:
        if label_text:
            text = re.sub(
                rf"^{re.escape(label_text)}\.?\s*", "", text, flags=re.IGNORECASE
            )
        text = normalize_text(text).lstrip(".:;,-) ]")
        if text:
            return text
    return ""


def _absolute_url(source_url: str, value: str) -> str:
    return urllib.parse.urljoin(source_url, normalize_text(value))


def _bind_figure_downloads(scope: Tag, source_url: str) -> None:
    for figure in scope.select("figure"):
        for anchor in figure.select("li.download-figure a[href], a[download][href]"):
            href = str(anchor["href"])
            if href == "#" or "export-figure-ppt" in anchor.get("class", []):
                continue
            filename = str(anchor.get("download") or "")
            source_format = next(
                (
                    fmt
                    for value in (href, filename)
                    if (fmt := source_image_format_from_payload(b"", source_url=value))
                    in AMS_SOURCE_FIGURE_FORMATS
                ),
                None,
            )
            if source_format:
                figure["data-ams-download-url"] = _absolute_url(source_url, href)
                figure["data-ams-source-format"] = source_format
                if filename:
                    figure["data-ams-source-filename"] = filename
                break


def _extract_ams_table_assets(html_text: str, source_url: str) -> list[dict[str, str]]:
    soup = BeautifulSoup(html_text, choose_parser())
    assets: list[dict[str, str]] = []
    for node in soup.select(".tableWrap"):
        if not isinstance(node, Tag):
            continue
        image = _ams_inline_image(node)
        full_size_url = _ams_gallery_href(node) or _ams_full_image_src(node)
        preview_url = ""
        if isinstance(image, Tag):
            preview_url = normalize_text(
                str(
                    image.get("data-src")
                    or image.get("data-image-src")
                    or image.get("src")
                    or ""
                )
            )
            full_size_url = (
                normalize_text(str(image.get("data-full-size") or "")) or full_size_url
            )
        url = full_size_url or preview_url
        if not url:
            continue
        absolute = _absolute_url(source_url, url)
        label = _table_label_text(node)
        caption = _table_caption_text(node, label)
        asset: dict[str, str] = {
            "kind": "table",
            "render_state": "inline",
            "heading": label or "Table",
            "caption": caption,
            "url": absolute,
            "section": "body",
        }
        dom_id = normalize_text(str(node.get("id") or ""))
        if dom_id:
            asset["dom_id"] = dom_id
            asset["anchor_key"] = dom_id
        if preview_url:
            asset["preview_url"] = _absolute_url(source_url, preview_url)
        if full_size_url:
            asset["full_size_url"] = _absolute_url(source_url, full_size_url)
        assets.append(asset)
    return assets


def _extract_ams_figure_assets(html_text: str, source_url: str) -> list[dict[str, str]]:
    from ..extraction.html.assets import extract_figure_assets

    soup = BeautifulSoup(html_text, choose_parser())
    figures = []
    for figure in soup.find_all("figure"):
        owner = figure.find_parent(class_="figure")
        dom_id = figure.get("id") or (owner.get("id") if owner else "")
        extracted = extract_figure_assets(str(figure), source_url)
        primary = _ams_inline_image(figure)
        primary_url = (
            _absolute_url(
                source_url,
                primary.get("data-full-size")
                or primary.get("data-image-src")
                or primary.get("data-src")
                or primary.get("src"),
            )
            if primary
            else ""
        )
        for asset in extracted:
            if primary and asset["url"] == primary_url:
                asset["render_state"] = "inline"
                if primary.has_attr("data-paper-fetch-order"):
                    asset["source_order"] = primary["data-paper-fetch-order"]
            if dom_id:
                asset["dom_id"] = str(dom_id)
                if len(extracted) == 1:
                    asset["anchor_key"] = str(dom_id)
            if len(extracted) == 1 or asset["url"] == primary_url:
                for attribute, field in (
                    ("data-ams-download-url", "download_url"),
                    ("data-ams-source-format", "source_asset_format"),
                    ("data-ams-source-filename", "source_filename"),
                ):
                    if figure.has_attr(attribute):
                        asset[field] = str(figure[attribute])
            figures.append(asset)
    return figures


def _extract_ams_formula_assets(
    html_text: str, source_url: str
) -> list[dict[str, str]]:
    assets = extract_formula_assets(html_text, source_url, noise_profile="ams")
    if "data-ams-formula-urls" in html_text:
        from ..extraction.html.shared import source_selector

        soup = BeautifulSoup(html_text, choose_parser())
        candidates = {
            source_selector(img): img["data-ams-formula-urls"].split()
            for img in soup.select("img[data-ams-formula-urls]")
        }
        for asset in assets:
            urls = candidates.get(asset["anchor_key"])
            if urls and len(urls) > 1:
                asset["full_size_url"] = urls[0]
                asset["preview_url"] = urls[-1]
                asset["formula_urls"] = urls
    return assets


def _is_ams_article_supplement(url: str, source_url: str) -> bool:
    parsed = urllib.parse.urlparse(urllib.parse.urljoin(source_url, url))
    source = urllib.parse.urlparse(source_url)
    article_path = source.path.removeprefix("/view/").strip("/")
    path = re.sub(r"/+", "/", parsed.path)
    return (
        parsed.scheme in {"http", "https"}
        and parsed.hostname == source.hostname == "journals.ametsoc.org"
        and article_path.endswith(".xml")
        and path.startswith(f"/supplemental/{article_path}/")
        and bool(path.rsplit("/", 1)[-1])
    )


def _extract_ams_supplementary_assets(
    html_text: str, source_url: str
) -> list[dict[str, str]]:
    from ..extraction.html.assets import extract_supplementary_assets
    from .atypon_browser_workflow.asset_scopes import (
        _atypon_browser_workflow_supplementary_asset_is_supported,
    )

    assets: dict[str, dict[str, str]] = {}
    for asset in extract_supplementary_assets(html_text, source_url):
        url = asset["url"]
        key = url
        if _is_ams_article_supplement(url, source_url):
            parsed = urllib.parse.urlsplit(url)
            key = re.sub(r"/+", "/", parsed.path)
            # Prefer the stable article link to its session-specific alias.
            if key in assets and parsed.query:
                continue
        elif not _atypon_browser_workflow_supplementary_asset_is_supported(asset):
            continue
        assets[key] = asset
    return list(assets.values())


def extract_asset_html_scopes(scope: Tag, *, source_url: str) -> tuple[str, str]:
    selector = "#contentRoot, #articleBody, .component-content-html"
    body = scope if scope.css.match(selector) else scope.select_one(selector)
    if body is None:
        body = scope
    supplementary = list(
        scope.select(".widget-ArticleDataSupplements, #supplementary-materials")
    )
    supplementary.extend(
        a
        for a in scope.select("a[href]")
        if _is_ams_article_supplement(a["href"], source_url)
    )
    return str(body), "\n".join(map(str, supplementary))


def scoped_asset_extractor(
    body_html_text: str,
    source_url: str,
    *,
    asset_profile,
    supplementary_html_text: str | None = None,
) -> list[dict[str, str]]:
    from ._html_asset_engine import (
        HtmlAssetExtractionPolicy,
        extract_scoped_assets_with_policy,
    )

    # This entry also accepts a full saved landing. Gallery tabs contain
    # explicit copies of the same article objects under different wrappers.
    soup = BeautifulSoup(body_html_text, choose_parser())
    source = (
        soup.select_one(".container-fulltext-display")
        or soup.select_one("#contentRoot")
        or soup.select_one("#articleBody")
        or soup
    )
    _bind_figure_downloads(source, source_url)
    mark_asset_sources(source)
    _prepare_ams_dom(source, source_url)
    # Caption normalization consumes the inline nodes. Discover their media
    # on the prepared source, before building the separate figure/table DOM.
    formulas = _extract_ams_formula_assets(str(source), source_url)
    _finish_ams_dom(source, source_sections=False, source_url=source_url)
    normalized_body_html = str(source)
    table_assets = _extract_ams_table_assets(normalized_body_html, source_url)
    body = BeautifulSoup(normalized_body_html, choose_parser())
    # A table screenshot is consumed only at its own .tableWrap source node.
    for table in body.select(".tableWrap"):
        for image in table.select("img"):
            image.decompose()
    assets = extract_scoped_assets_with_policy(
        str(body),
        source_url,
        asset_profile=asset_profile,
        supplementary_html_text=(
            _normalize_ams_asset_html(supplementary_html_text)
            if supplementary_html_text is not None
            else None
        ),
        policy=HtmlAssetExtractionPolicy(
            figure_extractor=_extract_ams_figure_assets,
            formula_extractor=lambda *_: formulas,
            supplementary_extractor=_extract_ams_supplementary_assets,
        ),
    )
    assets.extend(table_assets)
    return assets


__all__ = [
    "extract_asset_html_scopes",
    "scoped_asset_extractor",
]

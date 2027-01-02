"""Silverchair-specific image URL helpers shared by provider extractors."""

from __future__ import annotations

import re
import urllib.parse
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

from bs4 import Tag

from ....utils import normalize_text
from ..formula_rules import formula_image_url_from_node, looks_like_formula_image
from ..shared import source_selector
from .dom import (
    FIGURE_PAGE_HINTS,
    FULL_SIZE_IMAGE_ATTRS,
    PREVIEW_IMAGE_ATTRS,
    _collect_tag_attr_urls,
    _soup_attr_url,
    clean_noisy_image_alt_text,
    looks_like_full_size_asset_url,
)


def silverchair_image_basename(value: str | None) -> str:
    """Return a stable basename for matching preview and original images."""

    basename = PurePosixPath(urlparse(normalize_text(value)).path).name.lower()
    stem = basename.rsplit(".", 1)[0] if "." in basename else basename
    return stem.removeprefix("m_")


def silverchair_download_image_url(
    node: Any,
    source_url: str,
    *,
    expected_image_basename: str = "",
) -> str:
    """Unwrap a signed Silverchair ``DownloadImage.aspx`` figure URL safely."""

    if not isinstance(node, Tag):
        return ""
    expected = silverchair_image_basename(expected_image_basename)
    for anchor in node.find_all("a", href=True):
        href = normalize_text(str(anchor.get("href") or ""))
        if not href:
            continue
        wrapper_url = urljoin(source_url, href)
        parsed_wrapper = urlparse(wrapper_url)
        if not parsed_wrapper.path.lower().endswith("/downloadfile/downloadimage.aspx"):
            continue

        # The nested image URL is not percent-encoded as a whole, so preserve
        # its query string while separating Silverchair's outer parameters.
        image_value = ""
        outer_signature_segments: dict[str, str] = {}
        for segment in parsed_wrapper.query.split("&"):
            key, separator, value = segment.partition("=")
            if not separator:
                continue
            normalized_key = unquote(key).strip().lower()
            if normalized_key == "image" and not image_value:
                image_value = value
            elif normalized_key in {"expires", "signature", "key-pair-id"}:
                outer_signature_segments.setdefault(normalized_key, segment)
        if not image_value:
            continue

        image_url = urljoin(source_url, unquote(image_value))
        parsed_image = urlparse(image_url)
        image_host = normalize_text(parsed_image.hostname or "").lower()
        if (
            parsed_image.scheme not in {"http", "https"}
            or not image_host
            or (
                image_host != "silverchair-cdn.com"
                and not image_host.endswith(".silverchair-cdn.com")
            )
        ):
            continue
        if expected and silverchair_image_basename(image_url) != expected:
            continue

        nested_keys = {
            unquote(segment.partition("=")[0]).strip().lower()
            for segment in parsed_image.query.split("&")
            if segment
        }
        missing_signature_segments = [
            segment
            for key, segment in outer_signature_segments.items()
            if key not in nested_keys
        ]
        if missing_signature_segments:
            separator = "&" if parsed_image.query else "?"
            image_url = f"{image_url}{separator}{'&'.join(missing_signature_segments)}"
        return image_url
    return ""


__all__ = [
    "silverchair_download_image_url",
    "silverchair_image_basename",
]


def silverchair_image(host: str) -> bool:
    return host.endswith(".silverchair-cdn.com")


def rendition_path(host: str, path: str) -> str:
    if silverchair_image(host):
        folder, _, name = path.rpartition("/")
        return folder + "/" + name.removeprefix("m_")
    return path


def viewer_targets(soup):
    return soup.select(".figure-wrapper .fig-section .graphic-wrap") or soup.select(
        "figure, .fig-section .graphic-wrap, .figure-viewer, .fig-viewer"
    )


def viewer_match(page_url, image_url, target, asset, expected):
    page_path = urllib.parse.urlsplit(page_url).path
    parsed = urllib.parse.urlsplit(image_url)
    host = parsed.hostname or ""
    name = unquote(parsed.path).rsplit("/", 1)[-1]
    if "/view-large/figure/" not in page_path or not silverchair_image(host):
        return None
    viewer = page_path.rsplit("/", 1)[-1]
    if "." in viewer and viewer.rsplit(".", 1)[0] != name.rsplit(".", 1)[0]:
        return False
    if not expected:
        return (
            target.css.match(".figure-wrapper .fig-section .graphic-wrap")
            and viewer == name
            and asset.get("parent_role") != "panel"
        )
    return None


SILVERCHAIR_FIGURE_LABEL_SELECTORS = (
    ".fig-label",
    ".figcaption .title",
    ".label.title-label",
)
SILVERCHAIR_FIGURE_CAPTION_SELECTORS = (
    ".fig-caption",
    ".caption",
)
FIGURE_BASENAME_NUMBER_PATTERN = re.compile(
    r"(?:^|[-_/])(?:m_)?[A-Za-z0-9]+f(\d+[A-Za-z]?)\.(?:jpe?g|png|gif|webp|tiff?|svg)(?:[?#]|$)",
    flags=re.IGNORECASE,
)


def _caption_for_image_index(captions: list[str], image_index: int) -> str:
    if not captions:
        return ""
    if len(captions) == 1:
        return captions[0]
    if image_index < len(captions):
        return captions[image_index]
    return captions[-1]


def _silverchair_figure_heading_texts_from_soup(node: Any) -> list[str]:
    if not isinstance(node, Tag):
        return []
    headings: list[str] = []
    for selector in SILVERCHAIR_FIGURE_LABEL_SELECTORS:
        for label in node.select(selector):
            if not isinstance(label, Tag):
                continue
            heading = normalize_text(label.get_text(" ", strip=True))
            if heading and heading not in headings:
                headings.append(heading)
    return headings


def _silverchair_figure_caption_texts_from_soup(node: Any) -> list[str]:
    if not isinstance(node, Tag):
        return []
    captions: list[str] = []
    for selector in SILVERCHAIR_FIGURE_CAPTION_SELECTORS:
        for caption_node in node.select(selector):
            if not isinstance(caption_node, Tag):
                continue
            caption = normalize_text(caption_node.get_text(" ", strip=True))
            if caption and caption not in captions:
                captions.append(caption)
    return captions


def _figure_heading_from_image_url(url: str) -> str:
    match = FIGURE_BASENAME_NUMBER_PATTERN.search(normalize_text(url))
    if match is None:
        return ""
    return f"Figure {match.group(1)}"


def _is_source_fragment(href: str, source_url: str) -> bool:
    target = urllib.parse.urlsplit(urllib.parse.urljoin(source_url, href))
    source = urllib.parse.urlsplit(source_url)
    return (target.scheme, target.netloc, target.path, target.query) == (
        source.scheme,
        source.netloc,
        source.path,
        source.query,
    )


def _figure_links(node: Tag):
    if node.name == "a" and node.get("href"):
        yield node
    yield from node.find_all("a", href=True)


def _figure_page_url_from_soup(node: Any, source_url: str) -> str:
    if not isinstance(node, Tag):
        return ""

    for anchor in _figure_links(node):
        href = normalize_text(str(anchor.get("href") or ""))
        text = normalize_text(anchor.get_text(" ", strip=True)).lower()
        hint_blob = " ".join(
            [
                text,
                normalize_text(str(anchor.get("aria-label") or "")).lower(),
                normalize_text(str(anchor.get("title") or "")).lower(),
            ]
        )
        if (
            any(token in hint_blob for token in FIGURE_PAGE_HINTS)
            and href
            and not _is_source_fragment(href, source_url)
        ):
            return urllib.parse.urljoin(source_url, href)
    return ""


def _figure_full_size_url_from_soup(node: Any, source_url: str) -> str:
    if not isinstance(node, Tag):
        return ""

    for tag in [node, *node.find_all(True)]:
        for candidate in _collect_tag_attr_urls(
            tag, source_url, *FULL_SIZE_IMAGE_ATTRS
        ):
            if looks_like_full_size_asset_url(candidate):
                return candidate

    for anchor in _figure_links(node):
        href = normalize_text(str(anchor.get("href") or ""))
        if _is_source_fragment(href, source_url):
            continue
        absolute_href = urllib.parse.urljoin(source_url, href)
        hint_blob = " ".join(
            [
                normalize_text(anchor.get_text(" ", strip=True)).lower(),
                normalize_text(str(anchor.get("aria-label") or "")).lower(),
                normalize_text(str(anchor.get("title") or "")).lower(),
            ]
        )
        if looks_like_full_size_asset_url(absolute_href) or any(
            token in hint_blob for token in FIGURE_PAGE_HINTS
        ):
            return absolute_href
    return ""


def _image_source_candidate(image: Any) -> Any:
    if not isinstance(image, Tag):
        return None
    picture = image.find_parent("picture")
    if isinstance(picture, Tag):
        source = picture.find("source")
        if isinstance(source, Tag):
            return source
    return None


def _image_anchor_url(image: Any, node: Any, source_url: str) -> str:
    if not isinstance(image, Tag):
        return ""
    anchor = image.find_parent("a", href=True)
    if not isinstance(anchor, Tag):
        return ""
    current: Any = anchor
    while isinstance(current, Tag):
        if current is node:
            href = normalize_text(str(anchor.get("href") or ""))
            if href and not _is_source_fragment(href, source_url):
                return urllib.parse.urljoin(source_url, href)
            return ""
        current = getattr(current, "parent", None)
    return ""


def _image_full_size_url_from_soup(
    image: Any, node: Any, source_url: str, *, single_image: bool
) -> str:
    if not isinstance(image, Tag):
        return ""
    full_size_url = _soup_attr_url(image, *FULL_SIZE_IMAGE_ATTRS)
    source = _image_source_candidate(image)
    if not full_size_url and isinstance(source, Tag):
        full_size_url = _soup_attr_url(source, *FULL_SIZE_IMAGE_ATTRS)
    if full_size_url:
        return urllib.parse.urljoin(source_url, full_size_url)

    anchor_url = _image_anchor_url(image, node, source_url)
    if anchor_url and looks_like_full_size_asset_url(anchor_url):
        return anchor_url

    expected_image = normalize_text(
        str(
            image.get("path-from-xml")
            or image.get("data-path-from-xml")
            or _image_preview_url_from_soup(image, source_url)
            or ""
        )
    )
    silverchair_url = silverchair_download_image_url(
        node,
        source_url,
        expected_image_basename=expected_image,
    )
    if silverchair_url:
        return silverchair_url

    if single_image:
        return _figure_full_size_url_from_soup(node, source_url)
    return ""


def _image_preview_url_from_soup(image: Any, source_url: str) -> str:
    if not isinstance(image, Tag):
        return ""
    source = _image_source_candidate(image)
    preview_url = _soup_attr_url(image, *PREVIEW_IMAGE_ATTRS)
    if not preview_url and isinstance(source, Tag):
        preview_url = _soup_attr_url(source, "srcset", "data-srcset")
    return urllib.parse.urljoin(source_url, preview_url) if preview_url else ""


def _image_is_formula_asset(image: Any) -> bool:
    if not isinstance(image, Tag):
        return False
    return looks_like_formula_image(
        image,
        formula_image_url_from_node(image),
    )


def _figure_caption_texts_from_soup(node: Any) -> list[str]:
    if not isinstance(node, Tag):
        return []
    captions: list[str] = []
    for figcaption in node.find_all("figcaption"):
        if not isinstance(figcaption, Tag):
            continue
        caption = normalize_text(figcaption.get_text(" ", strip=True))
        if caption:
            captions.append(caption)
    if captions:
        return captions
    captions.extend(_silverchair_figure_caption_texts_from_soup(node))
    return captions


def _figure_assets_from_soup_node(
    node: Any,
    source_url: str,
) -> list[dict[str, str]]:

    figure_page_url = _figure_page_url_from_soup(node, source_url)
    dom_id = normalize_text(str(node.get("id") or ""))
    if not dom_id:
        dom_id = normalize_text(
            str(node.get("data-content-id") or node.get("data-id") or "")
        )
    figure_headings = _silverchair_figure_heading_texts_from_soup(node)
    captions = _figure_caption_texts_from_soup(node)
    images = [image for image in node.find_all("img") if isinstance(image, Tag)]
    images = [
        image
        for image in images
        if not image.find_parent("figcaption") and not _image_is_formula_asset(image)
    ]
    if not images:
        return []

    single_image = len(images) == 1
    assets: list[dict[str, str]] = []
    for index, image in enumerate(images):
        absolute_preview_url = _image_preview_url_from_soup(image, source_url)
        absolute_full_size_url = _image_full_size_url_from_soup(
            image,
            node,
            source_url,
            single_image=single_image,
        )
        page_url = figure_page_url if single_image else ""
        if not single_image and (anchor := image.find_parent("a", href=True)):
            page_url = _figure_page_url_from_soup(anchor, source_url)
        if (
            absolute_full_size_url
            and page_url
            and absolute_full_size_url == page_url
            and not looks_like_full_size_asset_url(absolute_full_size_url)
        ):
            absolute_full_size_url = ""
        if not absolute_full_size_url and looks_like_full_size_asset_url(
            absolute_preview_url
        ):
            absolute_full_size_url = absolute_preview_url

        caption = _caption_for_image_index(captions, index)
        alt_text = clean_noisy_image_alt_text(str(image.get("alt") or ""))
        heading = (
            _caption_for_image_index(figure_headings, index)
            or caption[:80]
            or alt_text
            or _figure_heading_from_image_url(
                absolute_full_size_url or absolute_preview_url
            )
            or "Figure"
        )
        if not caption and alt_text:
            caption = alt_text

        if not absolute_preview_url and not absolute_full_size_url and not caption:
            continue

        asset: dict[str, str] = {
            "kind": "figure",
            "heading": heading,
            "caption": caption,
            "url": absolute_full_size_url or absolute_preview_url,
            "section": "body",
            "asset_order": str(index),
            "anchor_key": source_selector(
                node if single_image and not image.get("id") else image
            ),
        }
        image_id = normalize_text(str(image.get("id") or ""))
        if dom_id:
            asset["dom_id"] = dom_id
        if image.has_attr("data-paper-fetch-order"):
            asset["source_order"] = image["data-paper-fetch-order"]
        if image_id:
            asset["image_id"] = image_id
        if absolute_preview_url:
            asset["preview_url"] = absolute_preview_url
        if absolute_full_size_url:
            asset["full_size_url"] = absolute_full_size_url
        if page_url:
            asset["figure_page_url"] = page_url
        assets.append(asset)
    return assets

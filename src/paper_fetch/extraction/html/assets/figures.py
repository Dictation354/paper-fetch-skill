"""Figure asset discovery helpers."""

from __future__ import annotations

import copy
import re
import urllib.parse
from collections.abc import Callable, Mapping
from html.parser import HTMLParser
from typing import Any

from bs4 import BeautifulSoup, Tag

from ....http import DEFAULT_FULLTEXT_TIMEOUT_SECONDS, HttpTransport, RequestFailure
from ....http.headers import header_value
from ....utils import dedupe_normalized, normalize_text
from .._runtime import decode_html
from ..formula_rules import (
    formula_image_url_from_node,
    looks_like_formula_image,
)
from ..parsing import choose_parser
from ..shared import class_tokens as _tag_class_tokens
from ..shared import source_selector
from .dom import (
    FIGURE_PAGE_HINTS,
    FULL_SIZE_IMAGE_ATTRS,
    PREVIEW_IMAGE_ATTRS,
    _collect_tag_attr_urls,
    _soup_attr_url,
    looks_like_full_size_asset_url,
)
from .media import (
    limited_image,
    media_article,
    media_conflict,
    same_locator,
    same_media,
)
from .silverchair import silverchair_download_image_url

FigurePageFetcher = Callable[[str], tuple[str, str] | None]
NOISY_IMAGE_ALT_TEXTS = frozenset({"refer to caption"})
SILVERCHAIR_FIGURE_CONTAINER_SELECTORS = (
    ".fig.fig-section",
    ".js-fig-section",
    "[data-content-id*='-f']",
    ".graphic-wrap",
)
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


def clean_noisy_image_alt_text(value: str | None) -> str:
    normalized = normalize_text(str(value or ""))
    return "" if normalized.lower() in NOISY_IMAGE_ALT_TEXTS else normalized


class _FigureParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.assets: list[dict[str, str]] = []
        self._in_figure = False
        self._in_figcaption = False
        self._current_images: list[dict[str, str]] = []
        self._current_id = ""
        self._current_caption_parts: list[str] = []
        self._caption_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key.lower(): (value or "") for key, value in attrs}
        lowered_tag = tag.lower()
        if lowered_tag == "figure":
            self._in_figure = True
            self._current_images = []
            self._current_id = attributes.get("id", "").strip()
            self._current_caption_parts = []
            self._caption_parts = []
        elif self._in_figure and lowered_tag == "img":
            self._current_images.append(
                {
                    "src": attributes.get("src", "").strip(),
                    "image_id": attributes.get("id", "").strip(),
                    "alt": attributes.get("alt", "").strip(),
                }
            )
        elif self._in_figure and lowered_tag == "figcaption":
            self._in_figcaption = True
            self._current_caption_parts = []

    def handle_endtag(self, tag: str) -> None:
        lowered_tag = tag.lower()
        if lowered_tag == "figcaption":
            caption = normalize_text(" ".join(self._current_caption_parts))
            if caption:
                self._caption_parts.append(caption)
            self._in_figcaption = False
        elif lowered_tag == "figure":
            captions = [
                normalize_text(caption)
                for caption in self._caption_parts
                if normalize_text(caption)
            ]
            images = list(self._current_images)
            if not images and captions:
                images = [{"src": "", "image_id": "", "alt": ""}]
            for index, image in enumerate(images):
                caption = _caption_for_image_index(captions, index)
                alt_text = clean_noisy_image_alt_text(image.get("alt", ""))
                self.assets.append(
                    {
                        "kind": "figure",
                        "heading": caption[:80] or alt_text or "Figure",
                        "caption": caption,
                        "url": image.get("src", ""),
                        "dom_id": self._current_id,
                        "image_id": image.get("image_id", ""),
                        "asset_order": str(index),
                    }
                )
            self._in_figure = False
            self._in_figcaption = False
            self._current_images = []
            self._current_id = ""
            self._current_caption_parts = []
            self._caption_parts = []

    def handle_data(self, data: str) -> None:
        if self._in_figcaption and data.strip():
            self._current_caption_parts.append(data)


def _caption_for_image_index(captions: list[str], image_index: int) -> str:
    if not captions:
        return ""
    if len(captions) == 1:
        return captions[0]
    if image_index < len(captions):
        return captions[image_index]
    return captions[-1]


def _figure_caption_from_soup(node: Any, soup: Any) -> str:
    if not isinstance(node, Tag):
        return ""

    figcaption = node.find("figcaption")
    if isinstance(figcaption, Tag):
        caption = normalize_text(figcaption.get_text(" ", strip=True))
        if caption:
            return caption

    image = node.find("img")
    if isinstance(image, Tag):
        described_by = normalize_text(str(image.get("aria-describedby") or ""))
        if described_by:
            described_node = soup.find(id=described_by)
            if isinstance(described_node, Tag):
                caption = normalize_text(described_node.get_text(" ", strip=True))
                if caption:
                    return caption
    return ""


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


def _is_silverchair_figure_node(node: Any) -> bool:
    if not isinstance(node, Tag):
        return False
    classes = _tag_class_tokens(node)
    if {"fig", "fig-section"} <= classes or "js-fig-section" in classes:
        return True
    if "graphic-wrap" in classes:
        return True
    data_content_id = normalize_text(str(node.get("data-content-id") or ""))
    return "-f" in data_content_id.lower()


def _append_candidate_node(
    candidates: list[Any], seen_nodes: set[int], node: Any
) -> None:
    if not isinstance(node, Tag):
        return
    current = node.parent if isinstance(getattr(node, "parent", None), Tag) else None
    while isinstance(current, Tag):
        if id(current) in seen_nodes:
            return
        current = (
            current.parent
            if isinstance(getattr(current, "parent", None), Tag)
            else None
        )
    node_id = id(node)
    if node_id not in seen_nodes:
        seen_nodes.add(node_id)
        candidates.append(node)


def _is_source_fragment(href: str, source_url: str) -> bool:
    target = urllib.parse.urlsplit(urllib.parse.urljoin(source_url, href))
    source = urllib.parse.urlsplit(source_url)
    return (target.scheme, target.netloc, target.path, target.query) == (
        source.scheme,
        source.netloc,
        source.path,
        source.query,
    )


def _direct_image_link(url: str) -> bool:
    return (
        urllib.parse.urlsplit(url)
        .path.lower()
        .endswith((".gif", ".png", ".jpeg", ".jpg", ".tif", ".tiff", ".webp", ".svg"))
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
    soup: Any,
    source_url: str,
    controls: Mapping[str, list[Tag]] | None = None,
) -> list[dict[str, str]]:
    if not isinstance(node, Tag):
        return []

    controls = controls or {}
    figure_page_url = _figure_page_url_from_soup(node, source_url)
    dom_id = normalize_text(str(node.get("id") or ""))
    if not dom_id:
        dom_id = normalize_text(
            str(node.get("data-content-id") or node.get("data-id") or "")
        )
    figure_headings = _silverchair_figure_heading_texts_from_soup(node)
    captions = _figure_caption_texts_from_soup(node)
    images = [image for image in node.find_all("img") if isinstance(image, Tag)]
    if not images:
        caption = _figure_caption_from_soup(node, soup)
        if not caption:
            return []
        heading = (
            _caption_for_image_index(figure_headings, 0) or caption[:80] or "Figure"
        )
        return [
            {
                "kind": "figure",
                "heading": heading,
                "caption": caption,
                "url": "",
                "section": "body",
                "anchor_key": source_selector(node),
                **({"dom_id": dom_id} if dom_id else {}),
            }
        ]

    raw_images = list(images)
    images = [
        image
        for image in raw_images
        if not image.find_parent("figcaption") and not _image_is_formula_asset(image)
    ]
    if not images and raw_images:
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
        linked_controls = [*controls.get(str(image.get("id") or ""), [])]
        if single_image:
            linked_controls.extend(controls.get(dom_id, []))
        page_url = figure_page_url if single_image else ""
        if not single_image and (anchor := image.find_parent("a", href=True)):
            page_url = _figure_page_url_from_soup(anchor, source_url)
        for control in linked_controls:
            full = _figure_full_size_url_from_soup(control, source_url)
            if full and (
                looks_like_full_size_asset_url(full)
                or (
                    _direct_image_link(full)
                    and "/view-large/" not in urllib.parse.urlsplit(full).path
                )
            ):
                absolute_full_size_url = absolute_full_size_url or full
            else:
                page_url = page_url or _figure_page_url_from_soup(control, source_url)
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


def _extract_figure_assets_with_soup(
    html_text: str, source_url: str
) -> tuple[list[dict[str, str]], bool]:

    soup = BeautifulSoup(html_text, choose_parser())
    candidates: list[Any] = []
    seen_nodes: set[int] = set()

    nested = soup.select_one("figure figure") is not None
    if nested:
        for index, media in enumerate(soup.select("figure, figure img")):
            media["data-paper-fetch-source"] = source_selector(media)
            if not media.has_attr("data-paper-fetch-order"):
                media["data-paper-fetch-order"] = str(index)

    controls: dict[str, list[Tag]] = {}
    for control in soup.select("a[href][aria-controls]"):
        for target in str(control["aria-controls"]).split():
            controls.setdefault(target, []).append(control)

    for node in soup.find_all("figure"):
        candidates.append(node)
        seen_nodes.add(id(node))
    for selector in SILVERCHAIR_FIGURE_CONTAINER_SELECTORS:
        for node in soup.select(selector):
            if not _is_silverchair_figure_node(node) or node.find("figure"):
                continue
            _append_candidate_node(candidates, seen_nodes, node)

    assets: list[dict[str, str]] = []
    for node in candidates:
        if nested and node.find("figure"):
            node = copy.deepcopy(node)
            for panel in node.select("figure"):
                panel.extract()
            if not node.find("img"):
                continue
        assets.extend(_figure_assets_from_soup_node(node, soup, source_url, controls))
    if nested:
        assets.sort(key=lambda asset: int(asset.get("source_order", len(html_text))))
    return assets, bool(candidates)


def extract_figure_assets(html_text: str, source_url: str) -> list[dict[str, str]]:
    assets, saw_soup_candidates = _extract_figure_assets_with_soup(
        html_text, source_url
    )
    if assets or saw_soup_candidates:
        return assets

    parser = _FigureParser()
    parser.feed(html_text)
    parser.close()
    fallback_assets: list[dict[str, str]] = []
    for item in parser.assets:
        url = item.get("url", "").strip()
        fallback_assets.append(
            {
                "kind": "figure",
                "heading": item.get("heading", "Figure"),
                "caption": item.get("caption", ""),
                "url": urllib.parse.urljoin(source_url, url) if url else "",
                "section": "body",
                "dom_id": item.get("dom_id", ""),
                "image_id": item.get("image_id", ""),
                "asset_order": item.get("asset_order", ""),
            }
        )
    return fallback_assets


def extract_full_size_figure_image_url(
    html_text: str,
    source_url: str,
    *,
    asset: Mapping[str, Any] | None = None,
    promote: Callable[[str], str | None] | None = None,
) -> str | None:
    """A viewer link identifies a page, not every image on that page."""
    asset = asset or {}
    requested = str(asset.get("figure_page_url") or source_url)
    if not same_locator(requested, source_url):
        return None
    final = urllib.parse.urlsplit(source_url)
    soup = BeautifulSoup(html_text, choose_parser())
    article = asset.get("doi") or media_article(requested)
    if article and any(
        str(meta["content"]).strip().lower() != article.lower()
        for meta in soup.select('meta[name="citation_doi"][content]')
    ):
        return None
    targets = soup.select(
        ".figure-wrapper .fig-section .graphic-wrap, .c-article-section__figure-picture, .c-article-table-image"
    )
    if not targets:
        targets = soup.select(
            "figure, .fig-section .graphic-wrap, .figure-viewer, .fig-viewer"
        )
    expected = [
        str(asset[k])
        for k in ("url", "preview_url", "full_size_url", "original_url")
        if asset.get(k)
    ]
    dom_id = asset.get("dom_id")
    candidates: set[str] = set()
    for target in targets:
        for tag in target.select("img") or target.select("source"):
            value = _soup_attr_url(
                tag,
                *FULL_SIZE_IMAGE_ATTRS,
                "data-src",
                "src",
                "data-lazy-src",
                "srcset",
                "data-srcset",
            )
            if not value:
                continue
            url = urllib.parse.urljoin(source_url, value)
            path = urllib.parse.unquote(urllib.parse.urlsplit(url).path)
            name = path.rsplit("/", 1)[-1]
            if media_conflict(asset, url, article):
                continue
            owner = tag.find_parent(["figure", "div"], attrs={"data-id": True})
            figure_node = tag.find_parent("figure", id=True)
            if dom_id and (
                (owner and owner.get("data-id") != dom_id)
                or (figure_node and figure_node.get("id") != dom_id)
            ):
                continue
            if (
                asset.get("image_id")
                and tag.get("id")
                and tag.get("id") != asset["image_id"]
            ):
                continue
            silverchair = "/view-large/figure/" in final.path and (
                urllib.parse.urlsplit(url).hostname or ""
            ).endswith(".silverchair-cdn.com")
            if silverchair:
                viewer_name = final.path.rsplit("/", 1)[-1]
                if (
                    "." in viewer_name
                    and viewer_name.rsplit(".", 1)[0] != name.rsplit(".", 1)[0]
                ):
                    continue
            matched = any(same_media(url, ref) for ref in expected)
            if not expected and silverchair:
                matched = (
                    target.css.match(".figure-wrapper .fig-section .graphic-wrap")
                    and viewer_name == name
                    and asset.get("parent_role") != "panel"
                )
            if matched:
                candidates.add(url)
    if len(candidates) != 1:
        return None
    selected = candidates.pop()
    original = (promote(selected) if promote else None) or selected
    if limited_image(original) or (
        same_locator(original, asset.get("preview_url") or "")
        and not looks_like_full_size_asset_url(original)
    ):
        return None
    return original


def figure_download_candidates(
    transport: HttpTransport,
    *,
    asset: Mapping[str, Any],
    user_agent: str,
    figure_page_fetcher: FigurePageFetcher | None = None,
) -> list[str]:
    download_url = normalize_text(str(asset.get("download_url") or ""))
    direct_full_size_url = normalize_text(str(asset.get("full_size_url") or ""))
    primary_url = normalize_text(
        str(asset.get("url") or asset.get("original_url") or asset.get("link") or "")
    )
    preview_url = normalize_text(str(asset.get("preview_url") or "")) or primary_url
    candidates: list[str] = []

    if download_url:
        candidates.append(download_url)
    if direct_full_size_url:
        candidates.append(direct_full_size_url)
    if primary_url and looks_like_full_size_asset_url(primary_url):
        candidates.append(primary_url)

    figure_page_url = normalize_text(str(asset.get("figure_page_url") or ""))
    if figure_page_url:
        try:
            if figure_page_fetcher is not None:
                page_result = figure_page_fetcher(figure_page_url)
                if page_result is None:
                    raise RequestFailure(
                        None,
                        f"Missing figure-page HTML for {figure_page_url}",
                        url=figure_page_url,
                    )
                page_html, page_url = page_result
            else:
                response = transport.request(
                    "GET",
                    figure_page_url,
                    headers={
                        "User-Agent": user_agent,
                        "Accept": "text/html,application/xhtml+xml",
                    },
                    timeout=DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
                    retry_on_rate_limit=True,
                    retry_on_transient=True,
                )
                page_html = decode_html(
                    response["body"],
                    content_type=header_value(response.get("headers"), "content-type"),
                )
                page_url = str(response["url"] or figure_page_url)
            full_size_url = extract_full_size_figure_image_url(
                page_html, page_url, asset=asset
            )
            if full_size_url:
                candidates.append(full_size_url)
        except RequestFailure:
            pass

    if preview_url:
        candidates.append(preview_url)

    return dedupe_normalized(candidates)


__all__ = [
    "NOISY_IMAGE_ALT_TEXTS",
    "FigurePageFetcher",
    "clean_noisy_image_alt_text",
    "extract_figure_assets",
    "extract_full_size_figure_image_url",
    "figure_download_candidates",
]

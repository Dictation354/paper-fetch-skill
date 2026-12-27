"""Figure rendering helpers."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from copy import deepcopy
from typing import Any

from bs4 import Tag

from ...common_patterns import FIGURE_LABEL_CORE_PATTERN
from ...markdown.images import render_markdown_image
from ...utils import normalize_text
from ._ir import MarkdownFigure

FIGURE_LABEL_PATTERN = re.compile(
    rf"^\s*{FIGURE_LABEL_CORE_PATTERN}\s*[:.]?\s*(.*)$",
    flags=re.IGNORECASE,
)
FIGURE_ID_PATTERN = re.compile(
    r"(?:^|[-_ ])figure[-_ ]?(\d+[A-Za-z]?)$", flags=re.IGNORECASE
)
SILVERCHAIR_FIGURE_ID_PATTERN = re.compile(
    r"(?:^|[-_])f(\d+[A-Za-z]?)(?:$|[-_ ])",
    flags=re.IGNORECASE,
)
SILVERCHAIR_FIGURE_BASENAME_PATTERN = re.compile(
    r"(?:^|[-_/])(?:m_)?[A-Za-z0-9]+f(\d+[A-Za-z]?)\.(?:jpe?g|png|gif|webp|tiff?|svg)(?:[?#]|$)",
    flags=re.IGNORECASE,
)
FIGURE_DESCRIPTION_SELECTORS = (
    "figcaption",
    ".c-article-section__figure-description",
    ".figure__caption-text",
    ".fig-caption",
    ".caption",
)
INLINE_FIGURE_SRC_ATTR = "data-paper-fetch-inline-src"
INLINE_FIGURE_ALT_ATTR = "data-paper-fetch-inline-alt"
FIGURE_IMAGE_SRC_ATTRS = (
    INLINE_FIGURE_SRC_ATTR,
    "data-lg-src",
    "data-full-src",
    "data-src",
    "data-lazy-src",
    "src",
)
FIGURE_IMAGE_ALT_ATTRS = (
    INLINE_FIGURE_ALT_ATTR,
    "alt",
    "title",
    "aria-label",
)


def render_figure(figure: MarkdownFigure) -> list[str]:
    alt = normalize_text(figure.alt or figure.label or "Figure") or "Figure"
    lines = [render_markdown_image("figure", alt, figure.asset_url), ""]
    caption = normalize_text(figure.caption)
    if caption:
        lines.extend([caption, ""])
    return lines


def figure_from_entry(entry: Mapping[str, str]) -> MarkdownFigure:
    heading = normalize_text(str(entry.get("heading") or "Figure")) or "Figure"
    return MarkdownFigure(
        label=heading,
        caption=normalize_text(str(entry.get("caption") or "")),
        asset_url=normalize_text(str(entry.get("link") or "")),
        alt=heading,
    )


def render_figure_block(entry: Mapping[str, str]) -> list[str]:
    return render_figure(figure_from_entry(entry))


def add_figure_once(
    lines: list[str], entry: Mapping[str, str] | None, used_figure_keys: set[str]
) -> None:
    if not entry:
        return
    key = entry["key"]
    if key in used_figure_keys:
        return
    used_figure_keys.add(key)
    lines.extend(render_figure_block(entry))


def html_node_attr_text(node: Any) -> str:
    if not isinstance(node, Tag):
        return ""
    attrs = getattr(node, "attrs", None) or {}
    parts = [normalize_text(node.name or "")]
    for key in (
        "id",
        "class",
        "data-test",
        "data-container-section",
        "data-content-id",
        "data-id",
    ):
        value = attrs.get(key)
        if isinstance(value, (list, tuple, set)):
            parts.extend(normalize_text(str(item)) for item in value)
        else:
            parts.append(normalize_text(str(value or "")))
    return " ".join(part.lower() for part in parts if part)


def html_figure_label_from_text(text: str) -> tuple[str, str]:
    normalized = normalize_text(text)
    wrapper = ""
    styled_label = re.match(r"^\*\*(.*?)\*\*\s*(.*)$", normalized)
    if styled_label:
        label_match = FIGURE_LABEL_PATTERN.fullmatch(styled_label[1])
        if label_match is not None and not label_match[2].strip():
            normalized = styled_label[1] + " " + styled_label[2]
    if normalized.startswith("**") and normalized.endswith("**"):
        wrapper = "**"
        normalized = normalized[2:-2]
    match = FIGURE_LABEL_PATTERN.match(normalized)
    if match is None:
        return "", normalized
    remainder = normalize_text(match.group(2))
    return f"Figure {match.group(1)}.", (
        wrapper + remainder + wrapper if wrapper and remainder else remainder
    )


def html_figure_label_from_node(node: Any) -> str:
    if not isinstance(node, Tag):
        return ""
    label_node = node.select_one(".fig-label, .figcaption .title, .label.title-label")
    if isinstance(label_node, Tag):
        label = normalize_text(label_node.get_text(" ", strip=True))
        if label:
            return label
    current: Tag | None = node
    while isinstance(current, Tag):
        identity = html_node_attr_text(current)
        match = FIGURE_ID_PATTERN.search(identity)
        if match is not None:
            return f"Figure {match.group(1)}."
        match = SILVERCHAIR_FIGURE_ID_PATTERN.search(identity)
        if match is not None:
            return f"Figure {match.group(1)}."
        current = (
            current.parent
            if isinstance(getattr(current, "parent", None), Tag)
            else None
        )
    image = node.find("img")
    if isinstance(image, Tag):
        for attr in FIGURE_IMAGE_SRC_ATTRS:
            src = normalize_text(str(image.get(attr) or ""))
            match = SILVERCHAIR_FIGURE_BASENAME_PATTERN.search(src)
            if match is not None:
                return f"Figure {match.group(1)}."
    return ""


def render_html_figure_markdown(
    node: Any,
    lines: list[str],
    *,
    render_container_markdown: Callable[..., None],
    render_clean_text: Callable[[Any], str],
    render_table_cell: Callable[[Any], str] | None = None,
) -> None:
    if not isinstance(node, Tag):
        return

    from ..html.formula_rules import looks_like_formula_image

    figure = deepcopy(node)
    kind = str(figure.get("data-paper-fetch-object-kind") or "figure")
    fallback = html_figure_label_from_node(node)
    captions = [
        caption
        for caption in figure.select(", ".join(FIGURE_DESCRIPTION_SELECTORS))
        if caption.find_parent("figure") is figure
    ]
    caption_ids = {id(node) for node in captions}
    labels: list[str] = []
    for caption in captions:
        if not any(id(parent) in caption_ids for parent in caption.parents):
            label, text = html_figure_label_from_text(render_clean_text(caption))
            active_label = label or (fallback if not labels else "")
            labels.append(active_label)
            caption.name = "div"
            caption["data-paper-fetch-markdown"] = "1"
            caption.string = (
                f"**{active_label}** {text}".strip() if active_label else text
            )

    images = [
        image
        for image in figure.find_all("img")
        if image.find_parent("figure") is figure
        and not looks_like_formula_image(image)
        and (
            image.get(INLINE_FIGURE_SRC_ATTR)
            or not image.find_parent(["p", "li", "td", "th"])
        )
    ]
    for index, image in enumerate(images):
        src = next(
            (str(image[attr]) for attr in FIGURE_IMAGE_SRC_ATTRS if image.get(attr)), ""
        )
        if not src:
            continue
        alt = next(
            (str(image[attr]) for attr in FIGURE_IMAGE_ALT_ATTRS if image.get(attr)), ""
        )
        label = labels[index] if index < len(labels) else fallback
        image.name = "div"
        image["data-paper-fetch-markdown"] = "1"
        image.string = render_markdown_image(kind, label or alt, src)
    render_container_markdown(
        figure, lines, level=3, render_table_cell=render_table_cell
    )

"""Title, caption, table, and abstract rendering for browser articles."""

from __future__ import annotations

import copy
import os
import re
import urllib.parse
from typing import Any

from bs4 import Tag

from ...common_patterns import (
    FIGURE_BASENAME_PATTERN,
    FIGURE_LABEL_PATTERN,
    HEADING_TAG_PATTERN,
    SHORT_FIGURE_BASENAME_PATTERN,
    TABLE_LABEL_PATTERN,
)
from ...extraction.html.inline import render_html_inline_node
from ...extraction.html.semantics import normalize_heading
from ...extraction.html.shared import (
    short_text as _short_text,
)
from ...extraction.html.shared import (
    soup_root as _soup_root,
)
from ...extraction.html.tables import (
    render_table_inline_text,
    render_table_markdown,
)
from ...markdown.citations import numeric_citation_payload_from_html_node
from ...markdown.images import render_markdown_image
from ...utils import normalize_text
from .formulas import (
    _formula_image_markdown,
    _looks_like_formula_image_node,
)
from .profile import _abstract_nodes


def _numeric_citation_payload_from_inline_node(node: Any) -> str | None:
    if isinstance(node, Tag) and any(
        str(parent.get("id") or "") in {"acknowledgments", "acknowledgements"}
        or set(parent.get("class", []))
        & {
            "notes",
            "table-wrap-foot",
            "html-table_foot",
            "data-availability",
            "code-availability",
        }
        for parent in node.parents
        if isinstance(parent, Tag)
    ):
        return None
    return numeric_citation_payload_from_html_node(
        node,
        wrapper_tags=("sup", "i", "em"),
    )


def _render_non_table_inline_node(node: Any, *, text_style: str | None = None) -> str:
    return render_html_inline_node(
        node,
        policy="body",
        text_style=text_style,
        citation_payload_from_node=_numeric_citation_payload_from_inline_node,
        raw_markdown_from_node=_non_table_raw_markdown_from_node,
    )


def _non_table_raw_markdown_from_node(node: Any) -> str | None:
    if (
        isinstance(node, Tag)
        and node.name == "a"
        and node.get("href")
        and not str(node["href"]).startswith("javascript:")
    ):
        content = copy.deepcopy(node)
        content.name = "span"
        label = _render_non_table_inline_node(content)
        return (
            label
            if not label.strip() or node["href"] == "#"
            else f"[{label}]({node['href']})"
        )
    if (
        isinstance(node, Tag)
        and normalize_text(node.name or "").lower() == "img"
        and _looks_like_formula_image_node(node)
    ):
        return _formula_image_markdown(node)
    if isinstance(node, Tag) and node.name == "img" and node.get("src"):
        return render_markdown_image(
            "image", str(node.get("alt") or "Image"), str(node["src"])
        )
    return None


def _render_caption_text(node: Tag) -> str:
    node = copy.deepcopy(node)
    for block in node.find_all(["div", "p"]):
        block.insert_before(" ")
        block.insert_after(" ")
    return _render_non_table_inline_node(node)


def _normalize_abstract_blocks(container: Tag) -> None:
    soup = _soup_root(container)
    if soup is None:
        return
    for node in _abstract_nodes(container):
        if node.name not in {"section", "div"}:
            node.name = "section"
        heading = node.find(HEADING_TAG_PATTERN)
        if isinstance(heading, Tag):
            heading.name = "h2"
            if not normalize_heading(_short_text(heading)):
                heading.string = "Abstract"
            continue
        heading = soup.new_tag("h2")
        heading.string = "Abstract"
        node.insert(0, heading)


def _figure_identifier_values(node: Tag) -> list[str]:
    values: list[str] = []

    def append(value: Any) -> None:
        if isinstance(value, list):
            for item in value:
                append(item)
            return
        normalized = normalize_text(str(value or ""))
        if normalized and normalized not in values:
            values.append(normalized)

    for attr in ("id", "data-content-id", "data-id"):
        append(node.get(attr))

    for image in node.find_all("img"):
        if not isinstance(image, Tag):
            continue
        for attr in (
            "id",
            "src",
            "data-src",
            "data-lg-src",
            "data-full-size",
            "data-fullsize",
            "data-image-full",
            "data-image-src",
            "data-download-url",
        ):
            append(image.get(attr))
        anchor = image.find_parent("a", href=True)
        current: Any = anchor
        while isinstance(current, Tag):
            if current is node:
                append(anchor.get("href") if isinstance(anchor, Tag) else "")
                break
            current = current.parent if isinstance(current.parent, Tag) else None
        picture = image.find_parent("picture")
        if not isinstance(picture, Tag):
            continue
        for source in picture.find_all("source"):
            if not isinstance(source, Tag):
                continue
            for attr in ("srcset", "data-srcset"):
                raw_srcset = source.get(attr)
                if not raw_srcset:
                    continue
                for part in str(raw_srcset).split(","):
                    append(part.strip().split(None, 1)[0])
    return values


def _figure_label_from_identifier(value: str) -> str:
    raw_value = normalize_text(value)
    if not raw_value:
        return ""
    parsed_path = urllib.parse.urlparse(raw_value).path or raw_value
    basename = normalize_text(
        os.path.basename(urllib.parse.unquote(parsed_path))
    ).lower()
    match = FIGURE_BASENAME_PATTERN.search(
        basename
    ) or SHORT_FIGURE_BASENAME_PATTERN.search(basename)
    if match:
        return f"Figure {match.group(1)}."
    return ""


def _figure_label_from_node_identifier(node: Tag) -> str:
    for value in _figure_identifier_values(node):
        label = _figure_label_from_identifier(value)
        if label:
            return label
    return ""


def _caption_label(node: Tag, *, kind: str) -> str:
    label_pattern = FIGURE_LABEL_PATTERN if kind == "Figure" else TABLE_LABEL_PATTERN
    selectors: tuple[str, ...] = (
        ".figure__title",
        "header .label",
        ".label",
        "figcaption .heading",
        ".caption .heading",
        "figcaption .label",
        "caption .label",
    )
    if kind == "Table":
        selectors = (".tableWrapLabel", *selectors)
    for candidate in (node.select_one(selector) for selector in selectors):
        if isinstance(candidate, Tag):
            text = _short_text(candidate)
            if kind == "Table" and re.fullmatch(r"TABLE\s+[IVXLCDM]+\.?", text, re.I):
                return text
            match = label_pattern.search(text)
            if match:
                return f"{kind} {match.group(1)}."
    if kind == "Figure":
        label = _figure_label_from_node_identifier(node)
        if label:
            return label
    caption_text = _caption_text(node)
    match = label_pattern.match(caption_text)
    if match:
        return f"{kind} {match.group(1)}."
    fallback_text = re.sub(
        r"^\s*open\s+in\s+viewer\s+",
        "",
        _short_text(node),
        flags=re.IGNORECASE,
    )
    match = label_pattern.match(fallback_text)
    if match:
        return f"{kind} {match.group(1)}."
    return kind


def _caption_text(node: Tag) -> str:
    for selector in (
        ".figure__caption-text",
        "figcaption",
        ".figure__caption",
        "[role='doc-caption']",
        ".caption",
    ):
        candidate = node.select_one(selector)
        if isinstance(candidate, Tag):
            text = _render_caption_text(candidate)
            if text:
                return text
    return ""


def _strip_caption_label(text: str, label: str) -> str:
    label_text = normalize_text(label).rstrip(".")
    if not label_text:
        return text
    variants = [label_text]
    if label_text.lower().startswith("figure "):
        variants.append(f"Fig. {label_text.split(' ', 1)[1]}")
    for variant in variants:
        text = re.sub(rf"^{re.escape(variant)}\.?\s*", "", text, flags=re.IGNORECASE)
    return normalize_text(text).lstrip(".:;,-) ]")


def _table_caption_text(node: Tag, label: str) -> str:
    for selector in (
        ".boxout > p:first-child",
        ".tableCaption .captionText",
        ".tableWrapCaption",
        ".article-table-caption",
        ".caption",
        "figcaption",
        "caption",
        "header",
    ):
        candidate = node.select_one(selector)
        if isinstance(candidate, Tag):
            text = _strip_caption_label(_render_caption_text(candidate), label)
            if text:
                return text
    return ""


def _render_table_markdown(table_node: Tag, *, label: str, caption: str) -> str:
    return render_table_markdown(
        table_node,
        label=label,
        caption=caption,
        render_inline_text=render_table_inline_text,
    )

"""JATS block conversion helpers for article Markdown rendering."""

from __future__ import annotations

import urllib.parse
import xml.etree.ElementTree as ET
from typing import Any

from ..extraction.xml_nodes import graphic_fields
from ..utils import normalize_text
from ._article_markdown_common import (
    XLINK_HREF,
    child_text,
    iter_children,
    xml_local_name,
)


def _attribute_text(element: ET.Element | None, *names: str) -> str:
    if element is None:
        return ""
    for name in names:
        value = normalize_text(str(element.get(name) or ""))
        if value:
            return value
    return ""


def _element_id(element: ET.Element | None) -> str:
    return _attribute_text(element, "id", "{http://www.w3.org/XML/1998/namespace}id")


def _href(element: ET.Element | None) -> str:
    return _attribute_text(element, XLINK_HREF, "href")


def _urljoin(base_url: str, value: str | None) -> str:
    normalized = normalize_text(value)
    if not normalized:
        return ""
    if normalized.startswith("info:doi/"):
        return "https://doi.org/" + normalized.removeprefix("info:doi/")
    return urllib.parse.urljoin(base_url, normalized)


_GRAPHICS = {"graphic", "inline-graphic", "media"}


def _graphic_nodes(representation: ET.Element) -> list[ET.Element]:
    if xml_local_name(representation.tag) == "alternatives":
        return [
            n
            for n in iter_children(representation)
            if xml_local_name(n.tag) in _GRAPHICS
        ]
    return [representation] if xml_local_name(representation.tag) in _GRAPHICS else []


def _representation_key(owner_key: str, node: ET.Element, index: int) -> str:
    if index == 1:
        return owner_key
    return (
        _element_id(node)
        or next((_element_id(n) for n in _graphic_nodes(node) if _element_id(n)), "")
        or f"{owner_key}:panel:{index}"
    )


def _figure_entries(
    figure: ET.Element, source_url: str, *, fallback_key: str
) -> dict[ET.Element | None, dict[str, Any]]:
    parts = [child for child in iter_children(figure) if _graphic_nodes(child)]
    owner_key = _element_id(figure) or fallback_key
    label = normalize_text(child_text(figure, "label")) or "Figure"
    entries = {}
    for index, part in enumerate(parts or [None], 1):
        key = (
            _representation_key(owner_key, part, index)
            if part is not None
            else owner_key
        )
        entry: dict[str, Any] = dict(
            kind="figure",
            key=key,
            anchor_key=key,
            heading=label,
            caption="",
            section="body",
            render_state="inline",
        )
        alternatives = [
            image
            for number, node in enumerate(
                _graphic_nodes(part) if part is not None else [], 1
            )
            if (image := graphic_fields(node, source_url, number))
        ]
        if alternatives:
            image = alternatives[0]
            entry.update(
                url=image["url"],
                link=image["url"],
                original_url=image["original_url"],
                alternatives=alternatives,
            )
        entries[part] = entry
    return entries

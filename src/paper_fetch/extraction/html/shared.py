"""Provider-neutral HTML helper utilities."""

from __future__ import annotations

import html as html_lib
import re
from collections.abc import Callable
from typing import Any

from bs4 import BeautifulSoup, Tag

from ...utils import normalize_text
from ..image_payloads import image_mime_type_from_bytes

ContainerScoreKey = Callable[[Tag], tuple[int, float]]
ContainerRefiner = Callable[[Tag, ContainerScoreKey], Tag]


def direct_child_tags(node: Tag) -> list[Tag]:
    return [child for child in node.find_all(recursive=False) if isinstance(child, Tag)]


def class_tokens(node: Any) -> set[str]:
    if not isinstance(node, Tag):
        return set()
    raw_value = (getattr(node, "attrs", None) or {}).get("class") or []
    if isinstance(raw_value, str):
        return {
            normalize_text(item).lower()
            for item in raw_value.split()
            if normalize_text(item)
        }
    return {
        normalize_text(str(item)).lower()
        for item in raw_value
        if normalize_text(str(item))
    }


def attr_text(value: Any) -> str:
    if isinstance(value, (list, tuple, set)):
        return normalize_text(" ".join(str(item) for item in value if item is not None))
    return normalize_text(str(value or ""))


def short_text(node: Tag | None) -> str:
    if node is None:
        return ""
    return normalize_text(node.get_text(" ", strip=True))


def soup_root(node: Tag | None) -> BeautifulSoup | None:
    node_types = tuple(item for item in (Tag, BeautifulSoup) if item is not None)
    current: Any = node
    while current is not None:
        if isinstance(current, BeautifulSoup):
            return current
        parent = getattr(current, "parent", None)
        current = parent if node_types and isinstance(parent, node_types) else None
    return None


def image_magic_type(body: bytes | bytearray | None) -> str:
    return image_mime_type_from_bytes(body)


def html_text_snippet(body: bytes | bytearray | None, *, limit: int = 240) -> str:
    if not isinstance(body, (bytes, bytearray)) or not body:
        return ""
    try:
        decoded = bytes(body[:4096]).decode("utf-8", errors="replace")
    except Exception:
        return ""
    text = re.sub(r"<[^>]+>", " ", decoded)
    return normalize_text(html_lib.unescape(text))[:limit]


def html_title_snippet(body: bytes | bytearray | None, *, limit: int = 160) -> str:
    if not isinstance(body, (bytes, bytearray)) or not body:
        return ""
    try:
        decoded = bytes(body[:8192]).decode("utf-8", errors="replace")
    except Exception:
        return ""
    match = re.search(
        r"<title\b[^>]*>(.*?)</title>", decoded, flags=re.IGNORECASE | re.DOTALL
    )
    if not match:
        return ""
    return normalize_text(html_lib.unescape(re.sub(r"<[^>]+>", " ", match.group(1))))[
        :limit
    ]


def source_selector(node: Tag) -> str:
    """Address a node before the provider moves or normalizes it."""
    if selector := node.get("data-paper-fetch-source"):
        return str(selector)
    if node.get("id"):
        return "#" + node.css.escape(str(node["id"]))
    if node.parent is None or isinstance(node.parent, BeautifulSoup):
        return node.name
    index = 1 + len(node.find_previous_siblings(node.name))
    return f"{source_selector(node.parent)} > {node.name}:nth-of-type({index})"

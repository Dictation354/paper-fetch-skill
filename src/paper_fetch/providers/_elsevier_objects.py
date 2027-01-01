"""Elsevier object-resource indexing and formula locator helpers."""

from __future__ import annotations

import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from ..extraction.source_ledger import local_name
from ..utils import normalize_text
from ._elsevier_xml_rules import (
    ELSEVIER_IMAGE_ASSET_TYPES,
    infer_elsevier_asset_group_key,
)

XLINK_HREF = "{http://www.w3.org/1999/xlink}href"


def elsevier_asset_priority(
    asset_kind: str,
    asset_type: str,
    category: str | None = None,
) -> int:
    """Rank official object variants from full-size to thumbnail."""

    normalized_type = asset_type.strip().upper()
    normalized_category = (category or "").strip().lower()
    if asset_kind not in ELSEVIER_IMAGE_ASSET_TYPES:
        return 0
    if normalized_type == "IMAGE-HIGH-RES":
        return 0
    if normalized_type == "IMAGE-DOWNSAMPLED":
        return 1
    if normalized_type == "IMAGE-THUMBNAIL" or normalized_category == "thumbnail":
        return 3
    return 2


def _normalized_locator(value: str | None) -> str:
    normalized = normalize_text(value)
    if not normalized:
        return ""
    return normalize_text(infer_elsevier_asset_group_key(normalized))


def resolve_elsevier_formula_locator(formula: ET.Element) -> str:
    """Resolve a formula link locator, falling back to an href basename."""

    for node in formula.iter():
        if local_name(node) != "link":
            continue
        locator = _normalized_locator(node.get("locator")) or _normalized_locator(
            node.get(XLINK_HREF) or node.get("href")
        )
        if locator:
            return locator
    return ""


def iter_elsevier_objects(root: ET.Element) -> Iterator[dict[str, Any]]:
    """Read the original declarations before ranking objects and attachments together."""

    for element in root.iter():
        if not isinstance(element.tag, str) or local_name(element) != "object":
            continue

        source_url = normalize_text(element.text)
        if not source_url:
            continue
        object_type = normalize_text(element.get("type"))
        category = normalize_text(element.get("category"))
        object_mimetype = normalize_text(element.get("mimetype"))
        ref = normalize_text(element.get("ref")) or source_url
        yield {
            "source_kind": "object",
            "source_ref": ref,
            "source_url": source_url,
            "content_type": object_mimetype or None,
            "filename_hint": Path(urllib.parse.urlparse(source_url).path).name or ref,
            "object_type": object_type or None,
            "category": category or None,
        }


def build_elsevier_object_index(
    references: Iterable[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Index selected object resources by exact ref and semantic group key."""

    index: dict[str, dict[str, Any]] = {}
    for reference in references:
        source_ref = normalize_text(str(reference.get("source_ref") or ""))
        group_key = _normalized_locator(source_ref)
        if source_ref:
            index[source_ref] = reference
        if group_key:
            index[group_key] = reference
    return index

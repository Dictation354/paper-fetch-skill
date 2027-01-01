"""Elsevier XML element semantics and asset classification rules.

These rules are grounded in Elsevier's Journal Article / CEP DTD family and
the Tag-by-Tag documentation. The goal is to keep Markdown rendering driven by
element semantics instead of ad-hoc paper-specific checks.
"""

from __future__ import annotations

import re

from ..utils import normalize_text


def combine_elsevier_section_title(label: str, title: str) -> str:
    """Use only the source label, without repeating a numbered title."""
    label, title = normalize_text(label), normalize_text(title)
    if not label or not title:
        return title
    counter = label.rstrip(".")
    if re.match(rf"^{re.escape(counter)}(?:\.(?!\d)|\s|$)", title):
        return title
    return f"{label} {title}"


ELSEVIER_DECLARATION_ELEMENTS = frozenset(
    {
        "data-availability",
        "conflict-of-interest",
        "acknowledgment",
    }
)


ELSEVIER_IMAGE_ASSET_TYPES = frozenset(
    {
        "image",
        "appendix_image",
        "graphical_abstract",
    }
)

_SUPPLEMENTARY_ASSET_PATTERN = re.compile(r"(?:mmc|si|sup|am)\d+", re.IGNORECASE)

# Lettered figures have independent locators. Only the image size and file
# extension vary between the high-resolution, standard and thumbnail copies.
_ASSET_GROUP_PATTERN = re.compile(
    r"(?P<image>gr\d+[a-z]?)"
    r"|(?P<appendix_image>fx\d+)"
    r"|(?P<graphical_abstract>ga\d+)"
    r"|(?P<table_asset>tbl\d+)"
    rf"|(?P<supplementary>{_SUPPLEMENTARY_ASSET_PATTERN.pattern})"
)


def infer_elsevier_asset_group_key(value: str) -> str:
    normalized = value.strip().lower()
    filename = (
        re.split(r"[?#]", normalized, maxsplit=1)[0].rsplit("/", 1)[-1] or normalized
    )
    if re.fullmatch(r"(?:1-s2\.0-[a-z0-9]+-)?am(?:\.pdf)?", filename):
        return "am"
    match = _ASSET_GROUP_PATTERN.search(filename)
    if match:
        return match.group()
    return filename


def classify_elsevier_asset_kind(
    ref: str,
    asset_type: str | None = None,
    category: str | None = None,
) -> str:
    group_key = infer_elsevier_asset_group_key(ref)
    normalized_type = (asset_type or "").strip().upper()
    normalized_category = (category or "").strip().lower()

    match = _ASSET_GROUP_PATTERN.fullmatch(group_key)
    if match and match.lastgroup:
        return match.lastgroup
    if normalized_type.startswith("IMAGE-") or normalized_category == "thumbnail":
        return "image"
    return "supplementary"

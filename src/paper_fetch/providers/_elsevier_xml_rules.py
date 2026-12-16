"""Elsevier XML element semantics and asset classification rules.

These rules are grounded in Elsevier's Journal Article / CEP DTD family and
the Tag-by-Tag documentation. The goal is to keep Markdown rendering driven by
element semantics instead of ad-hoc paper-specific checks.
"""

from __future__ import annotations

import re

from ..reason_codes import METADATA_ONLY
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


def complete_elsevier_reference_doi(raw: str, doi: str) -> str:
    """Append an evidenced DOI once, keeping a source annotation last."""
    if not doi or doi.casefold() in raw.casefold():
        return raw
    annotation = re.search(r" \[[^\]\n]+\]$", raw)
    suffix = annotation[0] if annotation else ""
    body = raw[: annotation.start()] if annotation else raw
    return body.rstrip(". ") + ". " + doi + suffix


def format_elsevier_reference(
    index: int,
    body: str,
    label: str = "",
    *,
    doi: str = "",
    keys=(),
) -> str:
    counter = normalize_text(label).strip("[](). ")
    numeric = bool(re.fullmatch(r"\d+[A-Za-z]?", counter)) and not bool(
        re.fullmatch(r"(?:18|19|20|21)\d{2}", counter)
    )
    from ._elsevier_navigation import anchor_markup

    body = complete_elsevier_reference_doi(body, doi)
    anchors = "".join(anchor_markup(key) for key in dict.fromkeys(keys) if key)
    raw = f"{index}. {anchors}{body}"
    if label and not numeric:
        raw += f" [{label}]"
    return raw


ELSEVIER_ELEMENT_HANDLERS = {
    "conflict-of-interest": "section",
    "acknowledgment": "section",
    "sections": "container",
    "section": "section",
    "appendices": "container",
    "appendix": "container",
    "abstract-sec": "section",
    "data-availability": "section",
    "para": "paragraph",
    "simple-para": "paragraph",
    "display": "display",
    "figure": "figure",
    "table": "table",
    "e-component": "supplementary",
    "formula": "formula",
    "inline-formula": "inline_formula",
    "math": "math",
    "tex-math": "tex_math",
    "cross-ref": "inline_reference",
    "cross-refs": "inline_reference",
    "section-title": "inline_text",
    "caption": "inline_text",
    "label": "inline_text",
    "link": METADATA_ONLY,
    "alt-text": METADATA_ONLY,
}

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

ELSEVIER_ASSET_PREFIX_BY_KIND = {
    "body_image": ("gr",),
    "appendix_image": ("fx",),
    "graphical_abstract": ("ga",),
    "table_asset": ("tbl",),
    "supplementary": ("mmc", "si", "sup", "am"),
}


def _elsevier_asset_prefix_pattern(
    prefixes: tuple[str, ...], *, fullmatch: bool
) -> re.Pattern[str]:
    body = "|".join(f"{re.escape(prefix)}\\d+" for prefix in prefixes)
    suffix = r"\Z" if fullmatch else ""
    return re.compile(rf"({body}){suffix}", flags=re.IGNORECASE)


_ALL_ELSEVIER_ASSET_PREFIXES = tuple(
    prefix for prefixes in ELSEVIER_ASSET_PREFIX_BY_KIND.values() for prefix in prefixes
)
_ASSET_GROUP_PATTERN = _elsevier_asset_prefix_pattern(
    _ALL_ELSEVIER_ASSET_PREFIXES, fullmatch=False
)
_BODY_IMAGE_PATTERN = _elsevier_asset_prefix_pattern(
    ELSEVIER_ASSET_PREFIX_BY_KIND["body_image"], fullmatch=True
)
_APPENDIX_IMAGE_PATTERN = _elsevier_asset_prefix_pattern(
    ELSEVIER_ASSET_PREFIX_BY_KIND["appendix_image"],
    fullmatch=True,
)
_GRAPHICAL_ABSTRACT_PATTERN = _elsevier_asset_prefix_pattern(
    ELSEVIER_ASSET_PREFIX_BY_KIND["graphical_abstract"],
    fullmatch=True,
)
_TABLE_ASSET_PATTERN = _elsevier_asset_prefix_pattern(
    ELSEVIER_ASSET_PREFIX_BY_KIND["table_asset"], fullmatch=True
)
_SUPPLEMENTARY_ASSET_PATTERN = _elsevier_asset_prefix_pattern(
    ELSEVIER_ASSET_PREFIX_BY_KIND["supplementary"],
    fullmatch=True,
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
        return match.group(1).lower()
    return filename


def classify_elsevier_asset_kind(
    ref: str,
    asset_type: str | None = None,
    category: str | None = None,
) -> str:
    group_key = infer_elsevier_asset_group_key(ref)
    normalized_type = (asset_type or "").strip().upper()
    normalized_category = (category or "").strip().lower()

    if _GRAPHICAL_ABSTRACT_PATTERN.fullmatch(group_key):
        return "graphical_abstract"
    if _APPENDIX_IMAGE_PATTERN.fullmatch(group_key):
        return "appendix_image"
    if _TABLE_ASSET_PATTERN.fullmatch(group_key):
        return "table_asset"
    if _BODY_IMAGE_PATTERN.fullmatch(group_key):
        return "image"
    if _SUPPLEMENTARY_ASSET_PATTERN.fullmatch(group_key):
        return "supplementary"
    if normalized_type.startswith("IMAGE-") or normalized_category == "thumbnail":
        return "image"
    return "supplementary"

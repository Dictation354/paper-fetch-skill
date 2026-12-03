"""HTML reference extraction helpers for numbered end-reference lists."""

from __future__ import annotations

import copy
import re
from typing import Any
from urllib.parse import unquote

from bs4 import BeautifulSoup, Tag

from ..extraction.html.parsing import choose_parser
from ..utils import normalize_text
from ._reference_doi import reference_doi

YEAR_PATTERN = re.compile(r"\((?P<year>(?:18|19|20)\d{2})\)")
NUMBERED_BIBLIOGRAPHY_SELECTORS = (
    ".ref-list .js-splitview-ref-item",
    ".ref-list .ref",
    "#bibliography .biblioentry",
    "section[role='doc-bibliography'] [role='listitem'][data-has='label']",
    "#bibliography [role='listitem'][data-has='label']",
    "#bibliography .citations:has(.citation-content)",
    "section[data-title='References'] li[data-counter]",
    "section[data-title='References'] ol > li",
    "section[data-title='References and Notes'] ol > li",
    "section.article-section__references li[data-bib-id]",
    "li[data-bib-id]",
)
REFERENCE_CONTENT_SELECTORS = (
    ".c-article-references__text",
    ".citation-content",
    ".mixed-citation",
    ".citation",
    ".citations",
    ".ref-content",
    ".reference",
    "p",
)
SPRINGER_REFERENCE_CONTROLS = (
    ".c-article-references__links > a[href][data-track='click_references']"
    "[data-track-action][aria-label]"
)
REFERENCE_NOISE_SELECTORS = (
    SPRINGER_REFERENCE_CONTROLS,
    ".citation-links",
    ".extra-links",
    ".getFTR",
    ".citedBySection",
    ".related-links",
    ".reference-links",
    ".article__reference-links",
    ".refLink-parent",
    ".google-scholar-ref-link",
    ".google-preview-ref-link",
    ".crossref-ref-link",
    ".crossref-doi",
    ".adsDoiReference",
    ".pubmed-ref-link",
    ".xslopenurl",
    ".openurl",
    "script",
    "noscript",
    "[aria-hidden='true']",
    ".visually-hidden",
    ".sr-only",
)
REFERENCE_CONTENT_CLASS_TOKENS = frozenset(
    {
        "c-article-references__text",
        "citation-content",
        "mixed-citation",
        "citation",
        "ref-content",
        "reference",
    }
)


def citation_meta_fields(value: str) -> list[tuple[str, str]]:
    """Silverchair citation_reference stores ordered, repeatable key=value fields."""
    value = value.strip().removesuffix(";")
    # A plain citation may itself contain an equals sign, for example in a URL.
    if not re.match(r"(?:citation_\w+|author|title|journal|year|doi)\s*=", value, re.I):
        return []
    next_key = r"citation_\w+" if value.lower().startswith("citation_") else r"[\w-]+"
    fields = []
    for part in re.split(rf";\s*(?={next_key}\s*=)", value, flags=re.I):
        key, separator, text = part.partition("=")
        if separator and text.strip():
            fields.append(
                (key.strip().lower().removeprefix("citation_"), normalize_text(text))
            )
    return fields


def _normalized_label(value: Any) -> str:
    return normalize_text(value).rstrip()


def _reference_label(node: Any, *, fallback_index: int) -> str | None:
    if not isinstance(node, Tag):
        return None

    explicit_label = _normalized_label(node.get("data-counter"))
    if explicit_label:
        return explicit_label

    label_node = node.select_one(".label, .ref-label")
    label_text = _normalized_label(
        label_node.get_text(" ", strip=True) if isinstance(label_node, Tag) else ""
    )
    if label_text:
        return label_text

    parent = node.parent if isinstance(getattr(node, "parent", None), Tag) else None
    if isinstance(parent, Tag) and normalize_text(parent.name).lower() == "ol":
        return f"{fallback_index}."
    if normalize_text(str(node.get("data-bib-id") or "")):
        return f"{fallback_index}."
    class_values = getattr(node, "attrs", {}).get("class") or []
    if isinstance(class_values, str):
        classes = {item.lower() for item in class_values.split()}
    else:
        classes = {normalize_text(str(item)).lower() for item in class_values}
    if classes & {"js-splitview-ref-item", "ref"}:
        return f"{fallback_index}."
    return None


def _node_matches_reference_content(node: Tag) -> bool:
    class_values = getattr(node, "attrs", {}).get("class") or []
    if isinstance(class_values, str):
        classes = {
            normalize_text(item).lower()
            for item in class_values.split()
            if normalize_text(item)
        }
    else:
        classes = {
            normalize_text(str(item)).lower()
            for item in class_values
            if normalize_text(str(item))
        }
    return bool(classes & REFERENCE_CONTENT_CLASS_TOKENS)


def _reference_content_node(node: Any) -> Any:
    if not isinstance(node, Tag):
        return None
    if _node_matches_reference_content(node):
        return node
    for selector in REFERENCE_CONTENT_SELECTORS:
        match = node.select_one(selector)
        if isinstance(match, Tag):
            return match
    return node


def _clean_reference_text(text: str) -> str:
    text = re.sub(r"\s+([,.;:])", r"\1", text)
    text = re.sub(r"([(\[])\s+", r"\1", text)
    text = re.sub(r"\s+([)\]])", r"\1", text)
    text = re.sub(r"\s+([–-])\s+", r"\1", text)
    return normalize_text(text)


def _reference_text(node: Any, *, content_selector: str | None = None) -> str:
    content_node = node.select_one(content_selector) if content_selector else None
    if content_node is None:
        content_node = _reference_content_node(node)
    return _reference_content_text(content_node)


def _reference_content_text(content_node: Tag) -> str:
    if not isinstance(content_node, Tag):
        return ""
    clone = copy.deepcopy(content_node)
    for selector in REFERENCE_NOISE_SELECTORS:
        for match in clone.select(selector):
            match.decompose()
    from ..extraction.html.inline import render_html_inline_node

    text = normalize_text(render_html_inline_node(clone))
    return _clean_reference_text(text)


def _reference_doi(node: Any, *, include_text: bool = True) -> str | None:
    if not isinstance(node, Tag):
        return None
    for anchor in node.find_all("a", href=True):
        href = unquote(normalize_text(anchor.get("href")))
        match = re.search(r"https?://(?:dx\.)?doi\.org/(.+)", href, re.I)
        if match is not None and (doi := reference_doi(match.group(1))):
            return doi
    return reference_doi(_reference_text(node)) if include_text else None


def _reference_year(node: Any, text: str) -> str | None:
    if isinstance(node, Tag):
        year_node = node.select_one(".year")
        if isinstance(year_node, Tag):
            year_match = re.search(
                r"\b((?:18|19|20)\d{2})\b",
                normalize_text(year_node.get_text(" ", strip=True)),
            )
            if year_match is not None:
                return year_match.group(1)
    matches = list(YEAR_PATTERN.finditer(text))
    if not matches:
        return None
    return matches[-1].group("year")


def _candidate_reference_nodes(soup: Any) -> list[Any]:
    if soup is None:
        return []

    for selector in NUMBERED_BIBLIOGRAPHY_SELECTORS:
        try:
            matches = [node for node in soup.select(selector) if isinstance(node, Tag)]
        except Exception:
            matches = []
        if matches:
            return matches
    return []


def extract_numbered_references_from_html(
    html_text: str,
) -> list[dict[str, str | None]]:
    if not normalize_text(html_text):
        return []

    soup = BeautifulSoup(html_text, choose_parser())
    return extract_numbered_references_from_soup(soup)


def extract_numbered_references_from_soup(
    soup: Any, *, content_selector: str | None = None
) -> list[dict[str, str | None]]:
    references: list[dict[str, str | None]] = []
    seen: set[tuple[str, str]] = set()

    for index, node in enumerate(_candidate_reference_nodes(soup), start=1):
        label = _reference_label(node, fallback_index=index)
        raw = _reference_text(node, content_selector=content_selector)
        if not raw:
            continue
        key = (label or "", raw)
        if key in seen:
            continue
        seen.add(key)
        references.append(
            {
                "label": label or None,
                "raw": raw,
                "doi": _reference_doi(node),
                "year": _reference_year(node, raw),
            }
        )

    return references

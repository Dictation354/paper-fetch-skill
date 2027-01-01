"""HTML reference extraction helpers for numbered end-reference lists."""

from __future__ import annotations

import copy
import re
from typing import Any
from urllib.parse import unquote

from bs4 import Tag

from ..extraction.html.shared import class_tokens
from ..utils import normalize_text
from ._reference_doi import reference_doi, reference_doi_match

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
    ".citation-content",
    ".mixed-citation",
    ".citation",
    ".citations",
    ".ref-content",
    ".reference",
    "p",
)
REFERENCE_NOISE_SELECTORS = (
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
    classes = class_tokens(node)
    if classes & {"js-splitview-ref-item", "ref"}:
        return f"{fallback_index}."
    return None


def _node_matches_reference_content(node: Tag) -> bool:
    classes = class_tokens(node)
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


def _reference_text(node: Tag) -> str:
    content_node = _reference_content_node(node)
    if not isinstance(content_node, Tag):
        return ""
    clone = copy.deepcopy(content_node)
    for selector in REFERENCE_NOISE_SELECTORS:
        for match in clone.select(selector):
            match.decompose()
    from ..extraction.html.inline import render_html_inline_node

    text = normalize_text(render_html_inline_node(clone))
    return _clean_reference_text(text)


def meta_references(soup: Tag) -> list[dict[str, Any]]:
    from ..extraction.references import reference_entry
    from ..extraction.rich_text import source_ref
    from ..models.segments import Paragraph, Text

    references = []
    for node in soup.select("meta[name=citation_reference]"):
        if raw := normalize_text(str(node.get("content") or "")):
            source = source_ref(node, "reference")
            references.append(
                reference_entry(
                    (Paragraph(source, (Text(source, raw),)),), source=source
                )
            )
    return references


def citation_identifier(
    identifiers: Tag, raw: str | None = None
) -> tuple[str | None, str | None]:
    for link in identifiers.select("a[href]"):
        href = str(link["href"])
        if re.match(r"https?://(?:dx\.)?doi\.org/", href, re.I):
            if doi := reference_doi(href, structured=True):
                return href, doi
    if raw and (doi := reference_doi(raw, structured=True)):
        return raw, doi
    return None, None


def html_citation(
    items: list[Tag],
    *,
    source_url: str,
    label: str | None,
    identifiers: Tag,
    controls: str = "",
    raw_identifier: str | None = None,
    identifier_fallback: tuple[str, str] | None = None,
) -> dict[str, Any] | None:
    """Read the visible citation from its own nodes and DOI from the same entry."""
    from ..extraction.references import reference_entry
    from ..extraction.rich_text import read_blocks, source_ref

    identifier, doi = citation_identifier(identifiers, raw_identifier)
    if not identifier and identifier_fallback:
        identifier, doi = identifier_fallback
    if controls:
        for item in items:
            for control in item.select(controls):
                control.decompose()
    blocks = tuple(
        block
        for item in items
        for block in read_blocks(
            item, source_ref(item, "reference"), source_url=source_url
        )
    )
    if not blocks:
        return None
    plain = items[0].get_text(" ", strip=True)
    if not doi and (matched := reference_doi_match(plain)):
        identifier = matched[0]
        doi = reference_doi(plain)
    return reference_entry(
        blocks,
        source=source_ref(items[0], "reference"),
        label=label or "",
        doi=doi,
        raw_identifier=identifier,
        year=_reference_year(items[0], plain),
    )


def _reference_doi(node: Any, *, include_text: bool = True) -> str | None:
    if not isinstance(node, Tag):
        return None
    for anchor in node.find_all("a", href=True):
        href = unquote(normalize_text(anchor.get("href")))
        match = re.search(r"https?://(?:dx\.)?doi\.org/(.+)", href, re.I)
        if match is not None and (doi := reference_doi(href, structured=True)):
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

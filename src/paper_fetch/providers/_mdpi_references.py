"""MDPI reference and keyword extraction helpers."""

from __future__ import annotations

import re
from typing import Any

from bs4 import NavigableString, Tag

from ..models.markdown import NUMBERED_REFERENCE_PATTERN
from ..utils import extend_unique, normalize_text
from ._html_references import html_citation, meta_references
from ._reference_doi import reference_doi

REFERENCE_ENTRIES = (
    "#html-references_list ol.html-xxx > li, #html-references_list > ol > li, "
    "ol#html-references_list > li"
)


def _remove_reference_controls(entry: Tag) -> None:
    for link in entry.select("a[href]"):
        before, after = link.previous_sibling, link.next_sibling
        bracketed = (
            isinstance(before, NavigableString)
            and str(before).rstrip().endswith("[")
            and isinstance(after, NavigableString)
            and str(after).lstrip().startswith("]")
        )
        classes = set(link.get("class", []))
        label = link.get_text(strip=True)
        if not (
            (
                classes & {"google-scholar", "cross-ref", "pub_med", "pubmed"}
                and label in {"Google Scholar", "CrossRef", "PubMed", "Scilit"}
            )
            or (bracketed and label == "Green Version")
        ):
            continue
        if bracketed:
            before.replace_with(str(before).rstrip()[:-1].rstrip())
            after.replace_with(str(after).lstrip()[1:])
        link.decompose()


def _reference_label_from_node(node: Tag) -> str:
    label = normalize_text(str(node.get("data-content") or "")).strip()
    if not label:
        return ""
    if label.isdigit():
        return f"{label}."
    if NUMBERED_REFERENCE_PATTERN.match(f"{label} "):
        return label
    return ""


def extract_references(soup: Tag, source_url: str) -> list[dict[str, Any]]:
    references = []
    for node in soup.select(REFERENCE_ENTRIES):
        raw_identifier = next(
            (
                str(anchor["href"])
                for anchor in node.select("a.cross-ref[href]")
                if reference_doi(str(anchor["href"]), structured=True)
            ),
            None,
        )
        _remove_reference_controls(node)
        if citation := html_citation(
            [node],
            source_url=source_url,
            label=_reference_label_from_node(node),
            identifiers=node,
            raw_identifier=raw_identifier,
        ):
            references.append(citation)
            node.decompose()
    return references or meta_references(soup)


def keyword_groups(panel: Tag) -> list[Tag]:
    groups = panel.select(":scope > .html-gwd-group")
    if not groups:
        return [panel]
    return [
        group
        for group in groups
        if (label := group.select_one(":scope > #html-keywords-title")) is not None
        and label.get_text(strip=True).rstrip(":").casefold() == "keywords"
    ]


def take_keywords(container: Tag) -> list[str]:
    keywords: list[str] = []
    for panel in container.select("#html-keywords"):
        for group in keyword_groups(panel):
            for label in group.select(":scope > #html-keywords-title"):
                label.decompose()
            links = group.select(
                ":scope > a.html-keywords-link, :scope > a[href^='/search?q=']"
            )
            if links:
                for link in links:
                    extend_unique(keywords, [normalize_text(link.get_text())])
                    link.decompose()
                for separator in list(group.children):
                    if (
                        isinstance(separator, NavigableString)
                        and separator.strip() == ";"
                    ):
                        separator.extract()
            elif group.find(True) is None:
                text = normalize_text(group.get_text())
                text = re.sub(r"^Keywords\s*:?\s*", "", text, flags=re.IGNORECASE)
                extend_unique(keywords, re.split(r"\s*;\s*", text))
                group.clear()
    return keywords


__all__ = [
    "extract_references",
    "take_keywords",
]

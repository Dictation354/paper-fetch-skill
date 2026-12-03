"""MDPI reference and keyword extraction helpers."""

from __future__ import annotations

import re
from urllib.parse import quote

from bs4 import BeautifulSoup, NavigableString, Tag

from ..extraction.html.inline import render_html_inline_node
from ..extraction.html.parsing import choose_parser
from ..models.markdown import NUMBERED_REFERENCE_PATTERN
from ..utils import extend_unique, normalize_text
from ._html_references import _reference_doi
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


def _prepend_reference_label(text: str, label: str) -> str:
    if not text or not label or NUMBERED_REFERENCE_PATTERN.match(text):
        return text
    return f"{label} {text}"


def _reference_link(node: Tag) -> str | None:
    if node.name != "a" or not node.get("href"):
        return None
    href = str(node["href"])
    label = render_html_inline_node(node)
    destination = quote(href, safe="/:#?=&%+@;,~!$*'[]")
    return label if href == label else f"[{label}]({destination})"


def extract_references(soup: Tag) -> list[dict[str, str | None]]:
    references: list[dict[str, str | None]] = []
    for node in soup.select(REFERENCE_ENTRIES):
        doi = next(
            (
                value
                for anchor in node.select("a.cross-ref[href]")
                if (value := reference_doi(str(anchor.get("href") or "")))
            ),
            None,
        ) or _reference_doi(node)
        _remove_reference_controls(node)
        text = normalize_text(
            render_html_inline_node(node, raw_markdown_from_node=_reference_link)
        )
        text = _prepend_reference_label(text, _reference_label_from_node(node))
        if text:
            references.append({"raw": text, "doi": doi})
        node.decompose()
    return references or [
        {"raw": text}
        for node in soup.select("meta[name='citation_reference']")
        if (text := normalize_text(str(node.get("content") or "")))
    ]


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


def extract_keywords(html_text: str) -> list[str]:
    return take_keywords(BeautifulSoup(html_text, choose_parser()))


__all__ = [
    "extract_keywords",
    "extract_references",
]

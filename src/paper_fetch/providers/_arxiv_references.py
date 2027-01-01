"""arXiv and ar5iv reference extraction."""

from __future__ import annotations

import copy
import re
from typing import Any
from urllib.parse import urlsplit

from bs4 import NavigableString, Tag

from ..extraction.references import reference_entry
from ..extraction.rich_text import read_blocks, source_ref
from ..utils import normalize_text
from ._arxiv_html import (
    _arxiv_ar5iv_selectors,
    _arxiv_select,
    _arxiv_select_one,
)
from ._reference_doi import reference_doi, reference_doi_match

_REFERENCE_YEAR_PATTERN = re.compile(r"\b((?:18|19|20)\d{2})\b")


def _identifier(node: Tag) -> tuple[str | None, str | None]:
    # Prefer the resolver; a JSTOR stable item can also carry a complete DOI.
    from ._html_references import citation_identifier

    href, doi = citation_identifier(node)
    if doi:
        return href, doi
    for link in node.select("a[href]"):
        source = str(link["href"])
        url = urlsplit(source)
        if url.hostname in {"jstor.org", "www.jstor.org"} and url.path.startswith(
            "/stable/10."
        ):
            if doi := reference_doi(url.path[len("/stable/") :], structured=True):
                return source, doi
    text = node.get_text(" ", strip=True)
    if match := reference_doi_match(text):
        return match[0], reference_doi(text)
    return None, None


def _extract_reference_year(text: str, node: Any) -> str | None:
    if isinstance(node, Tag):
        for selector in (".ltx_bib_year", ".ltx_bib_author-year"):
            year_node = node.select_one(selector)
            if year_node is not None:
                match = re.search(
                    r"\b((?:18|19|20)\d{2})[a-z]?\b",
                    year_node.get_text(" ", strip=True),
                )
                if match:
                    return match[1]
    matches = list(_REFERENCE_YEAR_PATTERN.finditer(text))
    return matches[-1].group(1) if matches else None


def _extract_reference_title(node: Any) -> str | None:
    if not isinstance(node, Tag):
        return None
    title_node = _arxiv_select_one(node, "reference_title")
    title = normalize_text(
        title_node.get_text(" ", strip=True) if isinstance(title_node, Tag) else ""
    )
    return title or None


def _clean_arxiv_reference_node(node: Any) -> Any:
    if not isinstance(node, Tag):
        return None
    clone = copy.deepcopy(node)
    if not isinstance(clone, Tag):
        return None

    for links in clone.select(".ltx_bib_links"):
        label = links.previous_sibling
        if (
            links.parent
            and "ltx_bibblock" in links.parent.get("class", [])
            and isinstance(label, NavigableString)
            and label.strip().casefold() == "external links:"
        ):
            label.extract()
    for selector in _arxiv_ar5iv_selectors("reference_noise"):
        for match in clone.select(selector):
            match.decompose()
    for link in clone.select(
        ".ltx_bib_links a[href], a.ltx_bib_external[href], .ltx_bib_external a[href]"
    ):
        if not link.get_text(strip=True):
            image = link.select_one("img[alt]")
            label = (
                link.get("aria-label")
                or (image.get("alt") if image else None)
                or link.get("title")
                or link["href"]
            )
            link.append(" " + str(label))
    return clone


def _extract_arxiv_html_references(
    article: Tag, source_url: str
) -> list[dict[str, Any]]:
    references = []
    for original in _arxiv_select(article, "bibliography_items"):
        node = _clean_arxiv_reference_node(original)
        identifier, doi = _identifier(node)
        year = _extract_reference_year(node.get_text(" ", strip=True), node)
        marker = node.select_one(".ltx_tag_bibitem")
        label = marker.get_text(strip=True) if marker else ""
        if marker:
            marker.decompose()
        if blocks := read_blocks(node, source_url=source_url):
            references.append(
                reference_entry(
                    blocks,
                    source=source_ref(original, "reference"),
                    label=label,
                    doi=doi,
                    raw_identifier=identifier,
                    title=_extract_reference_title(node),
                    year=year,
                )
            )
    return references

"""Springer Markdown extraction helpers."""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from ..extraction.html.object_links import prepare_retained_object_links
from ..extraction.html.parsing import choose_parser
from ..extraction.markdown_render.sections import render_retained_text_from_html
from ._html_references import (
    SPRINGER_REFERENCE_CONTROLS,
    _candidate_reference_nodes,
    _clean_reference_text,
    _reference_content_node,
    _reference_doi,
    _reference_label,
    _reference_year,
)
from ._reference_doi import reference_doi
from ._springer_authors import extract_authors
from ._springer_sections import (
    article_content_roots,
    extract_structured_sections,
    mark_article_sources,
    prepare_article_scope,
)
from .html_springer_nature import structured_article_roots


def _extract_references(reference_soup: Tag, source_url: str) -> list[dict]:
    for anchor in reference_soup.select("a[href]"):
        href = str(anchor["href"])
        if href.startswith(("/", "./", "../")):
            anchor["href"] = urljoin(source_url, href)
    items = reference_soup.select(".c-article-references__item")
    if not items:
        items = _candidate_reference_nodes(reference_soup) or reference_soup.select(
            ".c-article-references > li, :scope:is(ol,ul) > li, :scope > :is(ol,ul) > li"
        )
    references = []
    consumed_lists = {}
    for index, item in enumerate(items, start=1):
        content = _reference_content_node(item)
        doi = _reference_doi(item, include_text=False)
        for control in item.select(SPRINGER_REFERENCE_CONTROLS):
            control.decompose()
        raw = _clean_reference_text(
            render_retained_text_from_html(content, source_url=source_url)
        )
        if not raw:
            continue
        label = _reference_label(item, fallback_index=index)
        references.append(
            {
                "label": label,
                "raw": raw,
                "doi": doi or reference_doi(raw),
                "year": _reference_year(item, raw),
            }
        )
        if item.name == "li" and item.parent.name in {"ol", "ul"}:
            consumed_lists[id(item.parent)] = item.parent
        content.decompose()
        if content is not item and item.name == "li":
            item.unwrap()
    # Once citation items are delivered separately, residual notes can be
    # direct children of the list. Keep those nodes in their source order.
    for listing in consumed_lists.values():
        listing.name = "div"
    for control in reference_soup.select(
        ".c-article-references__download > a[data-track-action='download citation references'][href]"
    ):
        control.decompose()
    return references


def extract_html_payload(
    html_text: str,
    source_url: str,
) -> dict[str, Any]:
    parsed_url = urlsplit(source_url)
    if (
        parsed_url.hostname in {"nature.com", "www.nature.com"}
        and "error=cookies_not_supported" in parsed_url.query
    ):
        canonical = BeautifulSoup(html_text, choose_parser()).select_one(
            "link[rel~=canonical][href]"
        )
        if canonical:
            target = urlsplit(urljoin(source_url, str(canonical["href"])))
            if (
                target.hostname == parsed_url.hostname
                and target.path == parsed_url.path
            ):
                source_url = target.geturl()
    soup = BeautifulSoup(html_text, choose_parser())
    from ._attribution import html_attribution

    roots = structured_article_roots(soup, source_url)
    attribution = html_attribution(roots[0], source_url) if roots else {}
    if roots:
        article, main = roots
        mark_article_sources(article)
        prepare_retained_object_links(article, source_url)
        for image in article.select("img[src]"):
            image["src"] = urljoin(source_url, image["src"])
        scope = prepare_article_scope(article)
        extracted_references = []
        bibliography = "section[role=doc-bibliography], [data-paper-fetch-bibliography]"
        containers = "[data-container-section=references], .c-article-references, .c-article-references__container"
        selector = f"{bibliography}, {containers}"
        for root in article_content_roots(article, scope):
            for section in root.select("section") + (
                [root] if root.name == "section" else []
            ):
                heading = section.find(["h2", "h3"], recursive=False)
                if not (
                    section.get("data-title", "").casefold() == "references"
                    or (
                        heading
                        and heading.get_text(" ", strip=True).casefold() == "references"
                        and heading is section.find(recursive=False)
                        and (listing := heading.find_next_sibling()) is not None
                        and listing.name in {"ol", "ul"}
                    )
                ):
                    continue
                in_main = main is not None and any(
                    p is main for p in (section, *section.parents)
                )
                if not in_main or section.select_one(
                    f"{containers}, .c-article-references__item, li[data-bib-id]"
                ):
                    section["data-paper-fetch-bibliography"] = "1"
            regions = [root] if root.css.match(selector) else root.select(selector)
            region_ids = {id(region) for region in regions}
            top_regions = [
                r for r in regions if not any(id(p) in region_ids for p in r.parents)
            ]
            for region in top_regions:
                owner = (
                    region
                    if region.css.match(bibliography)
                    else region.find_parent("section")
                )
                references = _extract_references(region, source_url)
                extracted_references.extend(references)
                if references and owner and owner.css.match(bibliography):
                    heading = (
                        owner.find(id=owner["aria-labelledby"])
                        if owner.has_attr("aria-labelledby")
                        else owner.find(["h2", "h3"], recursive=False)
                    )
                    if (
                        heading
                        and owner.get_text(strip=True) == heading.get_text(strip=True)
                        and not owner.select_one("img,table,math,figure,a[href]")
                    ):
                        heading.decompose()
        payload = extract_structured_sections(soup, source_url, article, main)
    else:
        extracted_references = []
        payload = {
            "markdown_text": "",
            "body_html": "",
            "body_markdown": "",
            "confirmed_body_sections": [],
            "asset_scopes": ("", "", ""),
            "abstract_sections": [],
            "section_hints": [],
        }
    extracted_authors = extract_authors(html_text)
    return {
        **payload,
        "extracted_authors": extracted_authors,
        "attribution": attribution,
        "references": extracted_references,
    }


__all__ = ["extract_html_payload"]

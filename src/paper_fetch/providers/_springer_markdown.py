"""Springer Markdown extraction helpers."""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from ..extraction.html._runtime import clean_markdown
from ..extraction.html.object_links import prepare_retained_object_links
from ..extraction.html.parsing import choose_parser
from ._html_references import (
    SPRINGER_REFERENCE_CONTROLS,
    _candidate_reference_nodes,
    _reference_content_node,
    _reference_content_text,
    _reference_doi,
    _reference_label,
    _reference_year,
)
from ._springer_authors import extract_authors
from ._springer_dom import (
    _remove_springer_ai_alt_disclaimers as _remove_springer_ai_alt_disclaimers,
)
from ._springer_sections import (
    article_content_roots,
    extract_structured_sections,
    mark_article_sources,
    prepare_article_scope,
)
from .html_springer_nature import structured_article_roots


def extract_article_markdown(cleaned_html: str, source_url: str) -> str:
    return extract_html_payload(cleaned_html, source_url)["markdown_text"]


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
    seen = set()
    consumed_lists = {}
    for index, item in enumerate(items, start=1):
        content = _reference_content_node(item)
        raw = _reference_content_text(content)
        if not raw:
            continue
        label = _reference_label(item, fallback_index=index)
        if label is None or (label, raw) not in seen:
            references.append(
                {
                    "label": label,
                    "raw": raw,
                    "doi": _reference_doi(item),
                    "year": _reference_year(item, raw),
                }
            )
            seen.add((label, raw))
        if item.name == "li" and item.parent.name in {"ol", "ul"}:
            consumed_lists[id(item.parent)] = item.parent
        content.decompose()
        if content is not item:
            for control in item.select(SPRINGER_REFERENCE_CONTROLS):
                control.decompose()
            if item.name == "li":
                item.unwrap()
    # Once citation items are delivered separately, residual notes can be
    # direct children of the list. Keep those nodes in their source order.
    for listing in consumed_lists.values():
        listing.name = "div"
    for control in reference_soup.select(".c-article-references__download a[href]"):
        control.decompose()
    return references


def extract_html_payload(
    html_text: str,
    source_url: str,
    *,
    title: str | None = None,
    resolve_relative_images: bool = True,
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
    roots = structured_article_roots(soup, source_url)
    if roots:
        article, main = roots
        mark_article_sources(article)
        prepare_retained_object_links(article, source_url)
        # The standalone Markdown renderer also accepts HTML with local asset paths.
        image_selector = "img[src]" if resolve_relative_images else "img[src^='//']"
        for image in article.select(image_selector):
            image["src"] = urljoin(source_url, image["src"])
        scope = prepare_article_scope(article)
        extracted_references = []
        bibliography = "section[data-title='References' i], section[role=doc-bibliography], [data-paper-fetch-bibliography]"
        selector = f"{bibliography}, [data-container-section=references], .c-article-references, .c-article-references__container"
        for root in article_content_roots(article, scope):
            for heading in root.select(
                "section:not([data-title], [role]) > :is(h2,h3):first-child:has(+ :is(ol,ul))"
            ):
                if heading.get_text(" ", strip=True).casefold() == "references":
                    heading.parent["data-paper-fetch-bibliography"] = "1"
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
            "cleaned_html": "",
        }
    extracted_authors = extract_authors(html_text)
    return {
        **payload,
        "extracted_authors": extracted_authors,
        "references": extracted_references,
    }


__all__ = [
    "_remove_springer_ai_alt_disclaimers",
    "clean_markdown",
    "extract_article_markdown",
    "extract_html_payload",
]

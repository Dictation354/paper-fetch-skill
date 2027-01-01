"""Springer Markdown extraction helpers."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from ..extraction.html.object_links import prepare_retained_object_links
from ..extraction.source_ledger import html_document
from ..models.segments import Inline
from ._html_references import (
    _candidate_reference_nodes,
    _reference_content_node,
    _reference_label,
    html_citation,
)
from ._reference_doi import reference_doi
from ._springer_attempt import springer_cookie_error
from ._springer_authors import extract_authors, springer_attribution
from ._springer_sections import (
    article_content_roots,
    extract_structured_sections,
)
from .html_springer_nature import structured_article_roots

SPRINGER_REFERENCE_CONTROLS = (
    ".c-article-references__links > a[href][data-track='click_references']"
    "[data-track-action][aria-label]"
)


def _article_reference(item: Tag) -> tuple[str, str] | None:
    """Only the article control in the citation's own link panel identifies it."""
    for link in item.select(
        ".c-article-references__links a[href][data-track-action='article reference']"
    ):
        href = str(link["href"])
        target = urlsplit(href)
        if target.hostname == "link.springer.com":
            match = re.fullmatch(
                r"/(?:article|doi)/(10\.\d{4,9}/.+)", unquote(target.path)
            )
            if match and (doi := reference_doi(match[1], structured=True)):
                return href, doi
    return None


def _extract_references(reference_soup: Tag, source_url: str) -> list[dict]:
    items = reference_soup.select(".c-article-references__item")
    if not items:
        items = _candidate_reference_nodes(reference_soup) or reference_soup.select(
            ".c-article-references > li, :scope:is(ol,ul) > li, :scope > :is(ol,ul) > li"
        )
    references = []
    consumed_lists = {}
    for index, item in enumerate(items, start=1):
        content = item.select_one(
            ".c-article-references__text"
        ) or _reference_content_node(item)
        entry = html_citation(
            [content],
            source_url=source_url,
            identifiers=item,
            identifier_fallback=_article_reference(item),
            label=_reference_label(item, fallback_index=index),
            controls=SPRINGER_REFERENCE_CONTROLS,
        )
        if not entry:
            continue
        references.append(entry)
        for control in item.select(SPRINGER_REFERENCE_CONTROLS):
            control.decompose()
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
    *,
    prepared: BeautifulSoup | None = None,
    tables: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    with html_document(
        "springer", html_text, source_url, route="direct_html"
    ) as source:
        if prepared is None:
            from ._springer_tables import discover_table_requests, install_table

            prepared, requests = discover_table_requests(html_text, source_url, "none")
            tables = [request.declaration for request in requests]
            for request in requests:
                row = {**request.declaration, "rich_title": request.rich_title}
                source.objects.append(row)
                install_table(prepared, request, row)
        return _extract_document(source, prepared, html_text, source_url, tables)


def _extract_document(source, soup, html_text, source_url, tables):
    parsed_url = urlsplit(source_url)
    if parsed_url.hostname in {
        "nature.com",
        "www.nature.com",
    } and springer_cookie_error(source_url):
        canonical = soup.select_one("link[rel~=canonical][href]")
        if canonical:
            target = urlsplit(urljoin(source_url, str(canonical["href"])))
            if (
                target[:3] == parsed_url[:3]
                and not target.query
                and not target.fragment
            ):
                # Keep the actual HTTP response URL in the source ledger. Only
                # the canonical article URL can identify same-document links.
                source_url = target.geturl()
                source.registry.source_url = source_url

    roots = structured_article_roots(soup, source_url)
    from ._springer_assets import project_material_fields, springer_material_assets

    headings: dict[str, tuple[Inline, ...]] = {}
    materials = springer_material_assets(
        source.attachments["primary"],
        source_url,
        tables=tables or (),
        headings=headings,
    )
    # Viewer-backed tables are declared at their body anchors with their full IR.
    files = [row for row in materials if row["kind"] != "table"]
    assert source.registry is not None
    source.registry.declare(files)
    source.objects.extend(files)
    original = structured_article_roots(source.roots["primary"], source_url)
    attribution = springer_attribution(original[0], source_url) if original else {}
    if roots:
        article, main = roots
        scope = (
            article.select_one(".c-article-body, [data-test=article-body]") or article
        )
        prepare_retained_object_links(article, source_url)
        for image in article.select("img[src]"):
            image["src"] = urljoin(source_url, image["src"])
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
        payload = extract_structured_sections(
            soup, source_url, article, main, headings=headings
        )
    else:
        extracted_references = []
        payload = {
            "markdown_text": "",
            "body_sections": [],
            "confirmed_body_sections": [],
            "abstract_sections": [],
        }
    extracted_authors = attribution.get("authors") or extract_authors(html_text)
    # Keep native supplementary media even when there is no file download control.
    rows = source.ordered_asset_rows()
    project_material_fields(materials, rows)
    official = {row["object_id"] for row in materials}
    return {
        **payload,
        "extracted_authors": extracted_authors,
        "attribution": attribution,
        "materials": materials,
        "extracted_assets": [
            row
            for row in rows
            if row["object_id"] not in official
            and row["kind"] in {"figure", "formula", "table"}
            and not row.get("no_binary_required")
        ]
        + [row for row in materials if not row.get("no_binary_required")],
        "references": extracted_references,
    }


__all__ = ["extract_html_payload"]

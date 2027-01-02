"""Native template signatures. They are evaluated on the unselected resource."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from bs4 import Tag

from paper_fetch.extraction.source_ledger import Resource

_SCALED_GRID = (
    ":is(figure.ltx_table:has(.ltx_tag_table,.ltx_tag_block), section > .ltx_para > p.ltx_p) "
    ".ltx_transformed_inner span.ltx_tabular:not(.ltx_tabular *,svg *)"
    ":has(> span.ltx_tr, > span.ltx_tbody)"
)


def latexml_grid(node: Tag) -> bool:
    return (
        node.name == "span"
        and "ltx_tabular" in node.get("class", ())
        and node.css.match(_SCALED_GRID)
    )


def latexml_cell_lines(grid: Tag) -> list[Tag]:
    """Unlabelled, single-column typesetting within a physical LaTeXML cell."""
    if "ltx_tabular" not in grid.get("class", ()):
        return []
    if grid.name == "table" and grid.parent.css.match(
        "td, th.ltx_th_column, th.ltx_th_row"
    ):
        owner = grid.select_one(":scope > tbody:only-child")
        cell = "tr.ltx_tr > td.ltx_td:only-child"
        if not owner or grid.select_one(
            "table, caption, th, [colspan], [rowspan], [headers], [scope]"
        ):
            return []
        if grid.parent.css.match("th.ltx_th_row"):
            labels = owner.select(":scope > tr > td > span.ltx_text:only-child")
            if not (
                len(labels) == len(owner.find_all("tr")) == 2
                and ["ltx_font_bold" in label.get("class", ()) for label in labels]
                == [True, False]
            ):
                return []
    elif grid.name == "span" and (
        grid.find_parent("td")
        or grid.find_parent("th", class_="ltx_th_column")
        or grid.find_parent("span", class_="ltx_td")
    ):
        owner = grid
        cell = "span.ltx_tr > span.ltx_td:only-child"
    else:
        return []
    result = owner.select(":scope > " + cell)
    return result if len(result) == len(owner.find_all(recursive=False)) else []


@dataclass(frozen=True, slots=True)
class Template:
    provider: str
    route: str
    name: str
    resource_id: str
    selector: str
    version: str | None = "1"


# A signature identifies a source vocabulary, never an exclusion boundary.
_HTML = {
    "science": (
        "atypon-science",
        "#bodymatter, [data-core-wrapper=content] .core-container:not(.related):not(.related > .core-container)",
    ),
    "pnas": ("atypon-pnas", "#bodymatter, [data-core-wrapper=content] .core-container"),
    "oxfordacademic": (
        "silverchair-oup",
        ".article-body .chapter-para, .widget-items .chapter-para",
    ),
    "aip": ("silverchair-aip", ".article-section-wrapper"),
    "acs": ("silverchair-acs", ".article-section-wrapper"),
    "royalsocietypublishing": ("silverchair-royal", ".article-section-wrapper"),
    "rsc": ("silverchair-rsc", ".article-section-wrapper"),
    "annualreviews": ("annual-reviews", ".articleSection"),
    "wiley": ("wiley", ".article-section__content, .article-section__full"),
    "mdpi": ("mdpi", ".prose-article, .html-body"),
    "tandf": ("taylor-francis", ".hlFld-Fulltext .NLM_sec"),
    "arxiv": ("latexml", "article.ltx_document"),
    "elsevier": ("sciencedirect", "#body"),
    "ieee": ("xplore", "#BodyWrapper, #article .section"),
    "ams": ("ams", ".section.border-bottom"),
    "iop": ("iop", ".wd-jnl-art-full-text, .article-text"),
    "cambridge": ("cambridge-core", ".body .sec"),
    "innovation": ("innovation", "section.section1, section.section2"),
}
_ROUTES = {
    "springer": ("direct_html",),
    "oxfordacademic": ("direct_html",),
    "ieee": ("rest_html", "browser_html"),
    "innovation": ("official_html",),
    "elsevier": ("browser_html", "xml_api"),
    "frontiers": ("xml",),
    "copernicus": ("xml",),
    "plos": ("xml",),
}
SUPPORTED = frozenset(
    (p, route)
    for p in _HTML.keys() | _ROUTES.keys()
    for route in _ROUTES.get(p, ("browser_html",))
)


def identify(
    resource: Resource, root: Any, provider: str, route: str
) -> tuple[Template, ...]:
    matches = []

    def add(name: str, selector: str) -> None:
        matches.append(Template(provider, route, name, resource.resource_id, selector))

    if (provider, route) in SUPPORTED:
        if resource.kind == "xml" and route in {"xml", "xml_api"}:
            tags = {e.tag.split("}")[-1] for e in root.iter()}
            if provider == "elsevier" and "sections" in tags:
                add("elsevier-xml", "sections")
            elif provider != "elsevier" and "article" in tags and "body" in tags:
                add(provider + "-jats", "body")
            if matches:
                for tag in (
                    "floats-group",
                    "tgroup",
                    "citation-alternatives",
                    "table-wrap",
                ):
                    if tag in tags:
                        add(tag, tag)
        elif isinstance(root, Tag) and route.endswith("_html"):
            if (
                resource.resource_id == "subresources/main-document.html"
                and provider in {"cambridge", "wiley"}
            ):
                selector = (
                    ".article-section__full" if provider == "wiley" else ".body .sec"
                )
                if root.select_one(selector):
                    add(provider + "-document", selector)
            elif (
                provider == "arxiv"
                and resource.resource_id == "subresources/arxiv-abstract.html"
            ):
                if root.select_one("#abs .arxividv a[href]") and root.select_one(
                    "#abs h1.title"
                ):
                    add("arxiv-abstract", "#abs")
            elif (
                provider == "arxiv"
                and resource.resource_id == "subresources/arxiv-files.html"
            ):
                if root.select_one("#content h2 a[href]"):
                    add("arxiv-ancillary", "#content")
            elif provider == "innovation" and resource.resource_id == "landing.html":
                # The saved landing page drops hidden form fields. Its citation
                # DOI and the target of the document request remain observable.
                if root.select_one("#FullText") and root.select_one(
                    '#articleDoi[value], meta[name="citation_doi"][content]'
                ):
                    add("innovation-landing", "#FullText")
            elif provider == "springer":
                if (
                    root.select_one(
                        ".c-article-table-container, .c-table-scroll-wrapper"
                    )
                    and resource.resource_id != "primary"
                ):
                    add(
                        "springer-table",
                        ".c-article-table-container, .c-table-scroll-wrapper",
                    )
                elif root.select_one(
                    "article .c-article-body, article [data-test=article-body], article .main-content"
                ):
                    link = (
                        urlsplit(resource.url).hostname == "link.springer.com"
                        or root.select_one("article#main .c-article-body") is not None
                    )
                    add(
                        "springer-link" if link else "nature",
                        "article .c-article-body, article [data-test=article-body], article .main-content",
                    )
            elif provider == "tandf" and resource.resource_id != "primary":
                fragment = re.fullmatch(
                    r"subresources/(table|figure)-([A-Za-z0-9_-]+)\.html",
                    resource.resource_id,
                )
                if fragment and resource.parent and resource.parent.role == "link":
                    kind, identity = fragment.groups()
                    selector = (
                        f'div[id="table-content-{identity}"] > table.topbot'
                        if kind == "table"
                        else f'div[class~="figure-content-{identity}"] > img[src]'
                    )
                    if root.select_one(selector):
                        add("tandf-" + kind, selector)
            else:
                name, selector = _HTML[provider]
                if root.select_one(selector):
                    add(name, selector)
            if matches:
                for key, selector in (
                    ("extended-data", "[data-test=extended-data], #extended-data"),
                    ("source-data", "[data-test=source-data], #source-data"),
                    ("structured-abstract", "#structured-abstract"),
                    ("silverchair-modal", ".table-modal table"),
                    ("equation-layout", "table.ltx_eqn_table"),
                    ("list-layout", "table.listgroup"),
                    (
                        "inline-tables",
                        "table.ltx_tabular, table:not(.ltx_eqn_table):has(.ltx_img_square), "
                        + _SCALED_GRID
                        if provider == "arxiv"
                        else ".html-table_show, figure.table, .table-overflow > table",
                    ),
                ):
                    if root.select_one(selector):
                        add(key, selector)
    return tuple(matches) or (
        Template(provider, route, "unknown", resource.resource_id, "", None),
    )

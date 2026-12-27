"""arXiv reference extraction and semantic block rendering."""

from __future__ import annotations

import copy
import re
from typing import Any

from bs4 import NavigableString

from ..extraction.html.shared import class_tokens
from ..extraction.html.tables import render_table_markdown
from ..extraction.markdown_render.figures import (
    INLINE_FIGURE_ALT_ATTR,
    INLINE_FIGURE_SRC_ATTR,
)
from ..extraction.markdown_render.sections import (
    render_clean_text_from_html,
    render_container_markdown,
)
from ..models.markdown import normalize_markdown_text
from ..utils import normalize_text
from ._arxiv_html import (
    ArxivSemanticPreparation,
    Tag,
    _arxiv_ar5iv_selectors,
    _arxiv_node_has_class,
    _arxiv_select,
    _arxiv_select_one,
)
from ._reference_doi import reference_doi_match as _reference_doi_match

_REFERENCE_YEAR_PATTERN = re.compile(r"\b((?:18|19|20)\d{2})\b")


def _extract_reference_doi(node: Any) -> str | None:
    if not isinstance(node, Tag):
        return None
    for anchor in node.find_all("a", href=True):
        href = normalize_text(str(anchor.get("href") or ""))
        match = _reference_doi_match(href)
        if match is not None:
            return normalize_text(match.group(0).rstrip(").,;"))
    text = normalize_text(node.get_text(" ", strip=True))
    match = _reference_doi_match(text)
    if match is None:
        return None
    return normalize_text(match.group(0).rstrip(").,;"))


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


def _normalize_reference_text(text: str) -> str:
    normalized = normalize_text(text)
    normalized = re.sub(r"\s+([,.;:)])", r"\1", normalized)
    normalized = re.sub(r"([(])\s+", r"\1", normalized)
    return normalize_text(normalized)


def _arxiv_reference_text(node: Any) -> str:
    clone = _clean_arxiv_reference_node(node)
    if not isinstance(clone, Tag):
        return ""
    from ..markdown.citations import normalize_inline_citation_markdown

    return _normalize_reference_text(
        normalize_inline_citation_markdown(render_clean_text_from_html(clone))
    )


def _candidate_arxiv_bibitems(root: Any) -> list[Any]:
    if not isinstance(root, Tag):
        return []
    return [
        item
        for item in _arxiv_select(root, "bibliography_items")
        if isinstance(item, Tag)
    ]


def _extract_arxiv_html_references(root: Any) -> list[dict[str, str | None]]:
    references: list[dict[str, str | None]] = []
    for node in _candidate_arxiv_bibitems(root):
        raw = _arxiv_reference_text(node)
        if not raw:
            continue
        references.append(
            {
                "raw": raw,
                "doi": _extract_reference_doi(node),
                "title": _extract_reference_title(node),
                "year": _extract_reference_year(raw, node),
            }
        )
    return references


def _is_arxiv_table_figure(node: Any) -> bool:
    return (
        isinstance(node, Tag)
        and node.name == "figure"
        and node.find("table") is not None
        and (
            _arxiv_node_has_class(node, "ltx_table")
            or node.select_one(":scope > figcaption .ltx_tag_table") is not None
        )
    )


def _is_arxiv_tabular_table(node: Any) -> bool:
    return (
        isinstance(node, Tag)
        and node.name == "table"
        and _arxiv_node_has_class(node, "ltx_tabular")
    )


def _is_arxiv_listing_node(node: Any) -> bool:
    return (
        isinstance(node, Tag)
        and node.name == "div"
        and _arxiv_node_has_class(node, "ltx_listing")
    )


def _is_arxiv_algorithm_figure(node: Any) -> bool:
    if not isinstance(node, Tag) or node.name != "figure":
        return False
    classes = class_tokens(node)
    if "ltx_algorithm" not in classes and "ltx_float" not in classes:
        return False
    return _arxiv_select_one(node, "algorithm_listing") is not None


def _is_arxiv_inline_figure_container(node: Any) -> bool:
    if not isinstance(node, Tag) or node.name != "figure":
        return False
    classes = class_tokens(node)
    if classes.intersection(
        {"ltx_table", "ltx_algorithm", "ltx_equation", "ltx_listing"}
    ):
        return False
    return not _is_arxiv_table_figure(node) and not _is_arxiv_algorithm_figure(node)


def _arxiv_table_markdown_has_body(markdown_text: str) -> bool:
    normalized = normalize_text(markdown_text)
    if not normalized:
        return False
    lines = [
        line.strip() for line in markdown_text.splitlines() if normalize_text(line)
    ]
    return any(line.startswith("|") for line in lines) or any(
        line.startswith("- ") for line in lines
    )


def _arxiv_table_markdown_is_key_value_fallback(markdown_text: str) -> bool:
    lines = [
        line.strip() for line in markdown_text.splitlines() if normalize_text(line)
    ]
    return any(line.startswith("- ") for line in lines) and not any(
        line.startswith("|") for line in lines
    )


def _render_arxiv_table_cell(node: Any) -> str:
    from ..markdown.images import render_markdown_image

    cell = copy.deepcopy(node)
    for bold in cell.select(".ltx_font_bold:not(.ltx_text)"):
        bold.name = "strong"
    for image in cell.find_all("img"):
        url = str(image.get(INLINE_FIGURE_SRC_ATTR) or image.get("src") or "")
        if url:
            raw = Tag(name="span", attrs={"data-paper-fetch-markdown": "1"})
            raw.string = render_markdown_image(
                "figure", image.get(INLINE_FIGURE_ALT_ATTR) or image.get("alt"), url
            )
            image.replace_with(raw)
    return render_clean_text_from_html(cell)


def _render_arxiv_table_block(node: Any) -> tuple[str, bool, bool]:
    if not isinstance(node, Tag):
        return "", False, False
    markdown = render_table_markdown(
        node,
        label="",
        caption="",
        render_inline_text=_render_arxiv_table_cell,
    )
    rendered = _arxiv_table_markdown_has_body(markdown)
    return (
        normalize_markdown_text(markdown),
        rendered,
        _arxiv_table_markdown_is_key_value_fallback(markdown),
    )


def _render_arxiv_listing_block(node: Any) -> tuple[str, bool]:
    if not isinstance(node, Tag):
        return "", False
    listing = copy.deepcopy(node)
    for line in listing.select(".ltx_listingline"):
        for marker in _arxiv_select(line, "listing_noise"):
            marker.decompose()
        line.name = "div"
    lines: list[str] = []
    render_container_markdown(listing, lines, level=2)
    markdown = normalize_markdown_text("\n".join(lines))
    return markdown, bool(markdown)


def _prepare_arxiv_semantic_blocks(article: Any, soup: Any) -> ArxivSemanticPreparation:
    if not isinstance(article, Tag):
        return ArxivSemanticPreparation(diagnostics={}, warnings=[])

    warnings: list[str] = []
    table_total = 0
    listing_total = 0
    table_rendered = 0
    listing_rendered = 0
    table_key_value_fallback = 0
    semantic_loss_count = 0

    for node in article.select("table, div.ltx_listing"):
        if node.find_parent("table") or node.find_parent("div", class_="ltx_listing"):
            continue
        key_value_fallback = False
        if _is_arxiv_tabular_table(node) or (
            node.name == "table" and _is_arxiv_table_figure(node.find_parent("figure"))
        ):
            kind = "table"
            table_total += 1
            markdown, rendered, key_value_fallback = _render_arxiv_table_block(node)
        elif _is_arxiv_listing_node(node):
            kind = "listing"
            listing_total += 1
            markdown, rendered = _render_arxiv_listing_block(node)
        else:
            continue
        if not rendered:
            semantic_loss_count += 1
            warnings.append(
                f"arXiv HTML {kind} block could not be rendered with semantic content."
            )
            continue

        if kind == "table":
            table_rendered += 1
            if key_value_fallback:
                table_key_value_fallback += 1
        else:
            listing_rendered += 1
        block = soup.new_tag("div", attrs={"data-paper-fetch-markdown": "1"})
        block.string = markdown
        node.replace_with(block)

    diagnostics = {
        "table_block_count": table_total,
        "table_block_rendered_count": table_rendered,
        "table_key_value_fallback_count": table_key_value_fallback,
        "listing_block_count": listing_total,
        "listing_block_rendered_count": listing_rendered,
        "semantic_block_count": table_total + listing_total,
        "semantic_block_rendered_count": table_rendered + listing_rendered,
        "semantic_block_loss_count": semantic_loss_count,
    }
    return ArxivSemanticPreparation(diagnostics=diagnostics, warnings=warnings)

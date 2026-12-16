"""arXiv official HTML parsing orchestration and shared DOM helpers."""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from ..common_patterns import WORD_TOKEN_PATTERN
from ..extraction.markdown_render.sections import (
    INLINE_FIGURE_ALT_ATTR,
    INLINE_FIGURE_SRC_ATTR,
    mark_source_selectors,
    render_clean_text_from_html,
    render_retained_text_from_html,
    render_source_sections,
    source_section_payload,
    source_selector,
)
from ..formula.validation import formula_diagnostics, formula_document
from ..metadata.types import ProviderMetadata
from ..models.markdown import normalize_markdown_text
from ..models.schema import Section
from ..quality.html_availability import assess_html_fulltext_availability
from ..reason_codes import NO_RESULT
from ..utils import normalize_text
from ._arxiv_parsing import ARXIV_HTML_PARSER
from .base import ProviderFailure

MIN_HTML_MARKDOWN_WORDS = 500
_WORD_PATTERN = WORD_TOKEN_PATTERN
_ARXIV_BASE_CHROME_SELECTORS = ("script", "style")
_ARXIV_AR5IV_SELECTORS: Mapping[str, tuple[str, ...]] = {
    "watermark": ("#watermark-tr", ".ltx_page_header", ".ltx_page_footer"),
    "frontmatter_noise": (
        *_ARXIV_BASE_CHROME_SELECTORS,
        ".ltx_note",
        ".ltx_contact",
        ".ltx_author_notes",
        ".ltx_pubnotes",
        ".ltx_role_email",
        ".ltx_role_orcid",
        ".ltx_role_affiliation",
        "a[href^='mailto:']",
    ),
    "author_creators": (".ltx_creator.ltx_role_author",),
    "author_person_names": (".ltx_personname",),
    "document_title": ("h1.ltx_title_document",),
    "abstract": (".ltx_abstract",),
    "abstract_heading": (".ltx_title_abstract", "h1", "h2", "h3", "h4", "h5", "h6"),
    "bibliography_items": (
        ".ltx_bibliography .ltx_bibitem, .ltx_biblist .ltx_bibitem, section#bib .ltx_bibitem",
    ),
    "reference_noise": (
        *_ARXIV_BASE_CHROME_SELECTORS,
        ".ltx_bib_cited",
    ),
    "reference_title": (".ltx_bib_title",),
    "algorithm_listing": ("div.ltx_listing",),
    "latexml_error_nodes": (".ltx_ERROR", ".undefined"),
    "math_nodes": ("math.ltx_Math, math.ltx_math_unparsed",),
    "note_nodes": ("span.ltx_note",),
    "note_markers": (".ltx_note_mark", ".ltx_tag_note"),
    "note_content": (".ltx_note_content",),
    "listing_noise": (".ltx_rule", ".ltx_linenumber"),
    "article_chrome": (
        *_ARXIV_BASE_CHROME_SELECTORS,
        "nav",
        ".ltx_page_header, .ltx_page_footer",
        "h1.ltx_title_document",
        "div.ltx_authors",
        "span.ltx_note_frontmatter.ltx_role_submissionid",
        ".ltx_pubnotes_meta > .ltx_pubnotes_content > .ltx_role_submissionid",
        ".ltx_pagination",
    ),
}


@dataclass(frozen=True)
class ArxivHtmlExtraction:
    markdown_text: str
    merged_metadata: ProviderMetadata
    extracted_assets: list[dict[str, Any]]
    body_sections: list[Section]
    section_hints: list[dict[str, Any]]
    diagnostics: dict[str, Any]
    warnings: list[str]
    body_image_urls: set[str]


@dataclass(frozen=True)
class ArxivSemanticPreparation:
    diagnostics: dict[str, Any]
    warnings: list[str]


def _arxiv_ar5iv_selectors(name: str) -> tuple[str, ...]:
    return _ARXIV_AR5IV_SELECTORS.get(name, ())


def _arxiv_select(node: Any, selector_group: str) -> list[Any]:
    if not isinstance(node, Tag):
        return []
    matches: list[Any] = []
    for selector in _arxiv_ar5iv_selectors(selector_group):
        matches.extend(node.select(selector))
    return matches


def _arxiv_select_one(node: Any, selector_group: str) -> Any:
    if not isinstance(node, Tag):
        return None
    for selector in _arxiv_ar5iv_selectors(selector_group):
        match = node.select_one(selector)
        if isinstance(match, Tag):
            return match
    return None


def _clean_arxiv_frontmatter_text(node: Any) -> str:
    if not isinstance(node, Tag):
        return ""
    clone = copy.deepcopy(node)
    if not isinstance(clone, Tag):
        return ""
    for selector in _arxiv_ar5iv_selectors("frontmatter_noise"):
        for match in clone.select(selector):
            match.decompose()
    text = render_clean_text_from_html(clone).replace("\u200b", " ")
    text = text.replace("\u2005", " ").replace("\u200a", " ").replace("\u2003", " ")
    text = re.sub(r"\s*\n\s*", " ", text)
    return normalize_text(text)


def _arxiv_node_classes(node: Any) -> set[str]:
    if not isinstance(node, Tag):
        return set()
    raw_classes = (getattr(node, "attrs", None) or {}).get("class") or []
    if isinstance(raw_classes, str):
        return {
            normalize_text(item).lower()
            for item in raw_classes.split()
            if normalize_text(item)
        }
    return {
        normalize_text(str(item)).lower()
        for item in raw_classes
        if normalize_text(str(item))
    }


def _arxiv_node_has_class(node: Any, class_name: str) -> bool:
    return normalize_text(class_name).lower() in _arxiv_node_classes(node)


def _looks_like_html(content_type: str | None, body: bytes) -> bool:
    normalized = normalize_text(content_type).lower()
    if "html" in normalized or "xhtml" in normalized:
        return True
    prefix = body[:512].lstrip().lower()
    return prefix.startswith((b"<!doctype html", b"<html"))


def _markdown_word_count(markdown_text: str) -> int:
    return len(_WORD_PATTERN.findall(normalize_text(markdown_text)))


def _prepare_arxiv_text_styles(article: Tag) -> None:
    def style_run(node: Tag, tag: str, reset: str) -> None:
        # A caption can reset its font weight immediately after the figure label.
        run = None
        for child in list(node.contents):
            if isinstance(child, Tag) and reset in child.get("class", []):
                run = None
            elif isinstance(child, Tag) and child.find(class_=reset):
                style_run(child, tag, reset)
                run = None
            elif run is None:
                run = Tag(name=tag)
                child.wrap(run)
            else:
                run.append(child.extract())

    for font, reset, tag in (
        ("ltx_font_bold", "ltx_font_medium", "strong"),
        ("ltx_font_italic", "ltx_font_upright", "em"),
    ):
        for node in article.select(f".ltx_text.{font}"):
            if node.name == "span" and not node.find(class_=reset):
                node.name = tag
            elif node.name != tag:
                style_run(node, tag, reset)


def _prepare_article_figures(
    article: Tag, soup: BeautifulSoup, source_url: str
) -> None:
    """Keep every panel, label and caption at its original position."""
    from ..extraction.markdown_render.figures import html_figure_label_from_text
    from ..markdown.images import render_markdown_image
    from ._arxiv_figures import _arxiv_figure_label_from_dom_id

    for figure in article.select("figure"):
        images = [
            im for im in figure.select("img") if im.find_parent("figure") is figure
        ]
        captions = [
            cap
            for cap in figure.select("figcaption")
            if cap.find_parent("figure") is figure
        ]
        for index, image in enumerate(images):
            url = image.get(INLINE_FIGURE_SRC_ATTR) or image.get("src")
            if not url:
                continue
            cap = (
                captions[index]
                if len(captions) == len(images)
                else captions[0]
                if len(captions) == 1
                else None
            )
            label = cap.select_one(".ltx_tag_figure") if cap else None
            alt = (
                (
                    html_figure_label_from_text(label.get_text(" ", strip=True))[0]
                    if label
                    else ""
                )
                or _arxiv_figure_label_from_dom_id(figure.get("id"))
                or image.get(INLINE_FIGURE_ALT_ATTR)
                or image.get("alt")
                or "Figure"
            )
            block = soup.new_tag("span", attrs={"data-paper-fetch-markdown": "1"})
            block.string = render_markdown_image(
                "figure", alt, urljoin(source_url, url)
            )
            image.replace_with(block)
        # The scoped walker renders nested figures, their captions and adjacent
        # paragraphs in DOM order, including semantically rendered child tables.
        figure.name = "div"
        figure["data-paper-fetch-nonprose"] = "1"
    for caption in article.select("figcaption"):
        label = caption.select_one(".ltx_tag_figure, .ltx_tag_table, .ltx_tag_float")
        if label is not None:
            raw_label = normalize_text(label.get_text(" ", strip=True))
            heading = html_figure_label_from_text(raw_label)[0] or raw_label
            if re.fullmatch(r"(?:Table|Algorithm)\s+\d+[a-zA-Z]?\s*[.:]?", heading):
                heading = heading.rstrip(".:").rstrip() + "."
            label.extract()
            text = render_retained_text_from_html(caption, source_url=source_url)
            text = f"**{heading}** {text}".strip() if heading else text
        else:
            text = render_retained_text_from_html(caption, source_url=source_url)
            text = re.sub(
                r"^(Table|Algorithm) (\d+[A-Za-z]?)[.:]?\s+", r"**\1 \2.** ", text
            )
        caption.name = "div"
        caption["data-paper-fetch-markdown"] = "1"
        caption.string = text


@formula_document(new_document=True)
def _extract_arxiv_html_markdown(
    html_text: str,
    source_url: str,
    *,
    metadata: Mapping[str, Any],
    recovered_images: Sequence[Mapping[str, Any]] = (),
) -> ArxivHtmlExtraction:
    soup = BeautifulSoup(html_text, ARXIV_HTML_PARSER)
    article = soup.select_one("article.ltx_document")
    if not isinstance(article, Tag):
        raise ProviderFailure(
            NO_RESULT, "arXiv official HTML did not expose a LaTeXML article body."
        )

    if any(
        "an error in the conversion from latex to xml has occurred"
        in normalize_text(node.get_text(" ", strip=True)).casefold()
        for node in article.select(".ltx_ERROR")
    ):
        raise ProviderFailure(
            NO_RESULT, "arXiv official HTML was not classified as usable full text."
        )
    from ..extraction.html.object_links import prepare_retained_object_links
    from ._arxiv_authors import _clean_official_html_latexml_noise
    from ._arxiv_figures import _extract_arxiv_html_assets
    from ._arxiv_inline_images import (
        _annotate_arxiv_inline_figure_images,
        arxiv_body_image_urls,
    )
    from ._arxiv_metadata import (
        _extract_arxiv_html_frontmatter,
        _merge_arxiv_metadata_layers,
    )
    from ._arxiv_references import (
        _extract_arxiv_html_references,
        _prepare_arxiv_semantic_blocks,
    )

    note_selector = (
        ".ltx_role_thanks .ltx_note_content, .ltx_authors .ltx_author_notes, "
        "h1.ltx_title_document .ltx_pubnote.ltx_role_thanks"
    )
    for node in article.select(
        note_selector + ", span.ltx_note, .ltx_abstract, .ltx_classification"
    ):
        node["data-paper-fetch-source"] = source_selector(node)
    mark_source_selectors(article)
    body_image_urls = arxiv_body_image_urls(article, source_url)
    prepare_retained_object_links(article, source_url)
    for link in article.select("a[href]"):
        href = str(link["href"])
        if not href.startswith(("#", "javascript:")):
            link["href"] = urljoin(source_url, href)
    html_frontmatter = _extract_arxiv_html_frontmatter(
        soup,
        article,
        source_url,
        metadata=metadata,
    )
    from ._arxiv_graphics import prepare_arxiv_graphics

    document_title = article.select_one("h1.ltx_title_document")
    if document_title:
        for paragraph in document_title.find_previous_siblings(class_="ltx_para"):
            paragraph["data-paper-fetch-section-kind"] = "back_matter"
    for node in article.select(".ltx_abstract"):
        node["data-paper-fetch-section-kind"] = "abstract"
        if heading := node.select_one(".ltx_title_abstract"):
            heading.name = "h2"
    for node in article.select(
        ".ltx_appendix, .ltx_bibliography, section#bib, .ltx_acknowledgements, .ltx_acknowledgments"
    ):
        node["data-paper-fetch-section-kind"] = "back_matter"
    for field in article.select(
        "span.ltx_note_frontmatter:is(.ltx_role_journal,.ltx_role_ccs), "
        ".ltx_pubnotes_meta > .ltx_pubnotes_content > :is(.ltx_role_journal,.ltx_role_ccs), "
        "div.ltx_dates"
    ):
        selector = source_selector(field)
        for marker in field.select(".ltx_note_mark, .ltx_note_name, .ltx_note_type"):
            marker.decompose()
        value = normalize_text(field.get_text(" ", strip=True))
        if "ltx_role_ccs" in field.get("class", []):
            if value:
                html_frontmatter.setdefault("keywords", []).append(value)
            field.decompose()
        else:
            field.name = "div"
            field["data-paper-fetch-section-kind"] = "back_matter"
            field["data-paper-fetch-source"] = selector
            if "ltx_role_journal" in field.get("class", []):
                field.insert(0, "Journal: ")
    for classification in article.select(".ltx_classification"):
        label = classification.select_one(".ltx_title_classification")
        if label is None:
            continue
        kind = label.get_text(strip=True).casefold()
        if kind in {"keywords", "pacs"}:
            label.decompose()
            value = normalize_text(classification.get_text(" ", strip=True))
            if kind == "keywords":
                html_frontmatter.setdefault("keywords", []).extend(
                    word.strip() for word in value.split(",") if word.strip()
                )
            else:
                classification.string = "PACS: " + value
                classification["data-paper-fetch-section-kind"] = "back_matter"
            if kind == "keywords":
                classification.decompose()
    abstract = article.select_one(".ltx_abstract")
    if (
        abstract
        and (sibling := abstract.find_next_sibling())
        and (sibling.name == "figure" or "ltx_para" in sibling.get("class", []))
    ):
        # A headingless article starts its body immediately after the abstract.
        body_heading = soup.new_tag("h2")
        body_heading["data-paper-fetch-source"] = source_selector(sibling)
        body_heading.string = "Full text"
        sibling.insert_before(body_heading)
    for field in article.select(
        ".ltx_creator.ltx_role_author > .ltx_annotated_personname > .ltx_role_orcid:has(a[href])"
    ):
        creator = field.parent.parent
        link = field.select_one("a[href]")
        if not link.get_text(strip=True):
            link.string = link.get("title") or link["href"]
        notes = creator.select_one(":scope > .ltx_author_notes")
        if notes is None:
            notes = soup.new_tag(
                "span",
                attrs={
                    "class": "ltx_author_notes",
                    "data-paper-fetch-source": source_selector(field),
                },
            )
            creator.append(notes)
        notes.insert(0, field.extract())
    for note in article.select(note_selector):
        selector = source_selector(note)
        text_owner = note.find_parent(class_="ltx_creator")
        for marker in note.select(".ltx_note_type, .ltx_note_mark, .ltx_tag_note"):
            marker.decompose()
        wrapper = soup.new_tag(
            "section",
            attrs={
                "data-paper-fetch-section-kind": "back_matter",
                "data-paper-fetch-source": selector,
            },
        )
        heading = soup.new_tag("h2", attrs={"data-paper-fetch-source": selector})
        heading.string = "Author notes"
        wrapper.append(heading)
        if text_owner and (name := text_owner.select_one(".ltx_personname")):
            if name.select_one("sup, sub"):
                wrapper.append(deepcopy(name))
                wrapper.append(": ")
            else:
                wrapper.append(name.get_text(" ", strip=True) + ": ")
        outer = (
            note.find_parent(class_="ltx_authors")
            or note.find_parent("h1")
            or note.find_parent(class_="ltx_role_thanks")
            or note
        )
        outer.insert_before(wrapper)
        for country in note.select(
            ".ltx_role_affiliation > .ltx_affiliation_institution + .ltx_affiliation_country"
        ):
            if isinstance(country.previous_sibling, Tag):
                country.insert_before(" ")
        for field in note.select(".ltx_contact"):
            field.name = "p"
        wrapper.extend(list(note.contents))
        if outer is not note and "ltx_role_thanks" in outer.get("class", []):
            outer.decompose()
        else:
            note.decompose()
    for name in article.select(".ltx_authors .ltx_personname:has(br.ltx_break)"):
        owner = name.find_parent(class_="ltx_authors")
        selector = source_selector(name)
        block = soup.new_tag(
            "section",
            attrs={
                "data-paper-fetch-section-kind": "front_matter",
                "data-paper-fetch-source": selector,
            },
        )
        owner.insert_before(block)
        block.append(name.extract())
    prepare_arxiv_graphics(article, source_url)
    _prepare_arxiv_text_styles(article)
    noise_diagnostics = _clean_official_html_latexml_noise(article)
    extracted_references = _extract_arxiv_html_references(article)
    for item in _arxiv_select(article, "bibliography_items"):
        item.decompose()
    for bib in article.select(".ltx_bibliography, section#bib"):
        for heading in bib.select(":scope > .ltx_title_bibliography, :scope > h2"):
            if "ltx_title_bibliography" in heading.get(
                "class", []
            ) or heading.find_next_sibling(class_="ltx_biblist"):
                heading.decompose()
    extracted_assets = _extract_arxiv_html_assets(str(article), source_url)
    inline_figure_diagnostics = _annotate_arxiv_inline_figure_images(
        article, extracted_assets, source_url
    )
    missing_sources = bool(
        article.select_one("figure img:not([src]), figure img[src='']")
    )
    if recovered_images:
        _annotate_arxiv_inline_figure_images(article, recovered_images, source_url)
    semantic_preparation = _prepare_arxiv_semantic_blocks(article, soup)

    for selector in _arxiv_ar5iv_selectors("article_chrome"):
        for node in article.select(selector):
            node.decompose()

    _prepare_article_figures(article, soup, source_url)
    evidence: list[Section] = []
    sections = render_source_sections(article, source_url=source_url, evidence=evidence)
    for section in sections:
        section.text = normalize_markdown_text(section.text)
    markdown_text, payload = source_section_payload(sections, title=None)
    section_hints = payload["section_hints"]
    merged_metadata = _merge_arxiv_metadata_layers(
        metadata, html_metadata=html_frontmatter, references=extracted_references
    )
    if payload["abstract_text"]:
        merged_metadata["abstract"] = payload["abstract_text"]
    diagnostics = assess_html_fulltext_availability(
        markdown_text,
        merged_metadata,
        title=merged_metadata.get("title"),
        confirmed_body_sections=evidence,
        provider="arxiv",
        container_tag="article",
        final_url=source_url,
    ).to_dict()
    words = sum(_markdown_word_count(s.text) for s in evidence)
    if words < MIN_HTML_MARKDOWN_WORDS:
        diagnostics.update(
            accepted=False,
            content_kind="abstract_only"
            if merged_metadata.get("abstract")
            else "metadata_only",
            reason="insufficient_body",
        )
    diagnostics.setdefault("extraction", {})
    diagnostics["extraction"] = {
        **dict(diagnostics.get("extraction") or {}),
        "parser": "latexml_html",
        "source_url": source_url,
        "word_count": _markdown_word_count(markdown_text),
        "formula_block_count": markdown_text.count("$$") // 2,
        "reference_count": len(extracted_references),
        "asset_count": len(extracted_assets),
        "section_hints": section_hints,
        "abstract_sections": payload["abstract_sections"],
        "main_word_count": words,
        "missing_figure_sources": missing_sources,
        **noise_diagnostics,
        **inline_figure_diagnostics,
        **semantic_preparation.diagnostics,
        "semantic_block_inserted_count": semantic_preparation.diagnostics[
            "semantic_block_rendered_count"
        ],
        "semantic_block_appended_count": 0,
    }
    semantic_loss_count = int(
        semantic_preparation.diagnostics.get("semantic_block_loss_count") or 0
    )
    diagnostics["semantic_losses"] = {
        "table_fallback_count": semantic_loss_count,
        "table_semantic_loss_count": semantic_loss_count,
        "formula_diagnostics": formula_diagnostics(),
        "formula_fallback_count": sum(
            bool(item["source_tex"]) and (bool(item["backend"]) or not item["valid"])
            for item in formula_diagnostics()
        ),
    }
    return ArxivHtmlExtraction(
        markdown_text=markdown_text,
        merged_metadata=merged_metadata,
        extracted_assets=extracted_assets,
        body_sections=[s for s in sections if s.kind != "abstract"],
        section_hints=section_hints,
        diagnostics=diagnostics,
        warnings=semantic_preparation.warnings,
        body_image_urls=body_image_urls,
    )

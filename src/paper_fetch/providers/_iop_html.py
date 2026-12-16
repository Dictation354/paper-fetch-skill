"""IOP Publishing provider-owned HTML helpers."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import asdict, replace
from typing import Any
from urllib.parse import quote, unquote, urljoin, urlparse

from bs4 import BeautifulSoup, NavigableString, Tag

from ..extraction.html._metadata import parse_html_metadata, raw_html_meta_values
from ..extraction.html.assets.figures import _figure_assets_from_soup_node
from ..extraction.html.formula_rules import (
    is_display_formula_node,
    is_tex_formula_script_node,
)
from ..extraction.html.parsing import choose_parser
from ..extraction.html.provider_rules import COMMON_ACCESS_BLOCK_TOKENS
from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.markdown_render.formulas import (
    html_formula_latex_from_node,
)
from ..extraction.markdown_render.sections import (
    mark_source_selectors,
    render_clean_text_from_html,
    render_source_sections,
    render_source_table_cell,
    source_section_payload,
    source_selector,
)
from ..formula.validation import capture_formula_diagnostics
from ..markdown.math import render_inline_latex_markdown
from ..models.schema import Section, SemanticLosses
from ..provider_catalog import host_matches_domain
from ..publisher_identity import normalize_doi
from ..quality.html_availability import (
    assess_html_fulltext_availability,
    require_source_html_fulltext,
)
from ..quality.html_signals import TextMarkerRule, TextMarkerSignalSet
from ..utils import extend_unique, normalize_text
from ._html_references import (
    _reference_doi,
    _reference_year,
)
from .atypon_browser_workflow.formulas import (
    _normalize_display_formula_blocks,
    _normalize_inline_formula_image_nodes,
    _structured_latex_from_math_node,
)

# SITE_UI_COPY_REGRESSION_MARKER: IOPScience article chrome selectors and labels.
IOP_SITE_RULE_OVERRIDES: dict[str, object] = {
    "candidate_selectors": [
        "#article",
        "#article-content",
        "#article-full-text",
        "#fulltext",
        "#full-text",
        ".article-content",
        ".article-body",
        ".article-full-text",
        ".article-page",
        ".article-text",
        "[property='articleBody']",
        "[itemprop='articleBody']",
    ],
    "remove_selectors": [
        ".article-tools",
        ".article-metrics",
        ".metrics",
        ".right-rail",
        ".related-content",
        ".recommended-articles",
        ".toc",
        ".download-options",
        ".citation-tools",
        ".share",
        ".cookie-banner",
        ".access-widget",
        ".iopscience-nav",
        ".js-article-toolbar",
    ],
}

IOP_EXTRACTION_CLEANUP_SELECTORS = (
    ".article-abstract > #articleId.hide",
    ".article-abstract > .export-options",
    ".linked-articles--issue-nav",
    ".article-content > .wd-jnl-art-license > img.jnl-art-license__logo",
    ".references .article-references__title > button.reveal-trigger.article-references[aria-controls='references-wrapper']",
    "#references-wrapper > .loading-icon",
    ".panzoom-container > .zoom-tools",
    ".article-tools",
    ".article-metrics",
    ".js-article-toolbar",
    ".access-widget",
    ".wd-jnl-art-turn-away-panel",
    "#wd-jnl-art-turn-away-panel",
    ".iopscience-nav",
    ".right-rail",
    ".recommended-articles",
    ".related-content",
    "figure .fig-dwnld-std-img",
    "figure .fig-dwnld-hi-img",
)
# inline-eqn / display-eqn and the display selector are shared defaults.
IOP_FORMULA_CONTAINER_TOKENS = ("tex",)
IOP_ACCEPTED_FIGURE_PREVIEW_URL_TOKENS = ("_online.",)
IOP_HIGH_RESOLUTION_FIGURE_URL_PATTERN = re.compile(
    r"(?P<stem>.+)_(?:lr|online)(?P<suffix>\.(?:jpe?g|png|gif|webp))(?:[?#].*)?$",
    re.IGNORECASE,
)
IOP_SUPPLEMENTARY_ATTACHMENT_ID_PATTERN = re.compile(r"^(?:SM|supp)\d+$", re.IGNORECASE)
IOP_SUPPLEMENTARY_TEXT_TOKENS = (
    "supplementary material",
    "supporting information",
    "supplementary data",
)
IOP_ACCESS_BLOCK_TEXT_TOKENS = (
    *COMMON_ACCESS_BLOCK_TOKENS,
    "radware bot manager",
    "perfdrive",
    "we apologize for the inconvenience",
    "confirm you are a human",
    "h-captcha",
)

IOP_TEXT_MARKER_SIGNAL_SET = TextMarkerSignalSet(
    blocking_rules=(
        TextMarkerRule("radware bot manager", "iop_radware_challenge"),
        TextMarkerRule("perfdrive", "iop_radware_challenge"),
        TextMarkerRule("confirm you are a human", "iop_captcha_challenge"),
        TextMarkerRule("h-captcha", "iop_captcha_challenge"),
    ),
    strong_rules=(
        TextMarkerRule("iopscience", "iopscience_page"),
        TextMarkerRule("articlebody", "iop_article_body_marker"),
    ),
    soft_rules=(
        TextMarkerRule("citation_pdf_url", "iop_pdf_meta"),
        TextMarkerRule("/article/10.1088/", "iop_article_url"),
    ),
)

IOP_HOSTS = {"iopscience.iop.org"}


def is_iop_url(value: str | None) -> bool:
    hostname = urlparse(normalize_text(value)).hostname
    return any(host_matches_domain(hostname, known) for known in IOP_HOSTS)


def direct_article_url(doi: str) -> str:
    normalized_doi = normalize_doi(doi)
    return f"https://iopscience.iop.org/article/{quote(normalized_doi, safe='/')}"


def direct_pdf_url(doi: str) -> str:
    return f"{direct_article_url(doi)}/pdf"


def iop_pdf_url_from_article_url(url: str | None) -> str | None:
    value = normalize_text(url)
    if not is_iop_url(value):
        return None
    parsed = urlparse(value)
    path = normalize_text(parsed.path)
    if not path.startswith("/article/") or path.endswith("/pdf"):
        return None
    return f"{parsed.scheme or 'https'}://{parsed.netloc}{path.rstrip('/')}/pdf"


def extract_pdf_candidate_urls_from_html(
    html_text: str,
    source_url: str,
) -> list[str]:
    soup = BeautifulSoup(html_text, choose_parser())
    return _extract_pdf_candidate_urls_from_soup(soup, source_url)


def _extract_pdf_candidate_urls_from_soup(
    soup: BeautifulSoup,
    source_url: str,
) -> list[str]:
    candidates: list[str] = []
    for selector, attribute in (
        ("meta[name='citation_pdf_url']", "content"),
        ("meta[property='citation_pdf_url']", "content"),
        ("a[href*='/pdf']", "href"),
        ("a[href*='download']", "href"),
    ):
        for node in soup.select(selector):
            attrs = getattr(node, "attrs", None) or {}
            value = normalize_text(str(attrs.get(attribute) or ""))
            if not value:
                continue
            if selector.startswith("a") and "pdf" not in value.lower():
                continue
            extend_unique(candidates, [urljoin(source_url, value)])
    return candidates


def pdf_candidate_urls(
    metadata: Mapping[str, Any],
    *,
    source_url: str | None = None,
    html_text: str | None = None,
    doi: str | None = None,
) -> list[str]:
    candidates: list[str] = []
    base_url = normalize_text(source_url) or normalize_text(
        str(metadata.get("landing_page_url") or "")
    )
    for value in raw_html_meta_values(metadata, "citation_pdf_url"):
        extend_unique(
            candidates, [urljoin(base_url or direct_article_url(doi or ""), value)]
        )
    for item in metadata.get("fulltext_links") or ():
        if not isinstance(item, Mapping):
            continue
        url = normalize_text(str(item.get("url") or ""))
        content_type = normalize_text(str(item.get("content_type") or "")).lower()
        if url and ("pdf" in content_type or url.rstrip("/").endswith("/pdf")):
            extend_unique(candidates, [urljoin(base_url, url)])
    metadata_pdf_url = normalize_text(str(metadata.get("pdf_url") or ""))
    if metadata_pdf_url:
        extend_unique(candidates, [metadata_pdf_url])
    article_pdf_url = iop_pdf_url_from_article_url(base_url)
    if article_pdf_url:
        extend_unique(candidates, [article_pdf_url])
    if html_text:
        extend_unique(
            candidates, extract_pdf_candidate_urls_from_html(html_text, base_url)
        )
    normalized_doi = normalize_doi(str(doi or metadata.get("doi") or ""))
    if normalized_doi:
        extend_unique(candidates, [direct_pdf_url(normalized_doi)])
    return candidates


def extract_authors(html_text: str) -> list[str]:
    return list(parse_html_metadata(html_text, "").get("authors") or [])


def _extract_references_from_metadata(
    metadata: Mapping[str, Any],
) -> list[dict[str, str | None]]:
    parsed: list[dict[str, str | None]] = []
    raw_meta = metadata.get("raw_meta")
    values = []
    if isinstance(raw_meta, Mapping):
        raw_values = raw_meta.get("citation_reference") or []
        values = raw_values if isinstance(raw_values, list) else [raw_values]
    for index, value in enumerate(values, 1):
        reference = _parse_citation_reference_meta(value)
        raw = normalize_text(reference.get("raw"))
        if not raw:
            continue
        reference["label"] = f"{index}."
        parsed.append(reference)
    return parsed


def _parse_citation_reference_meta(value: Any) -> dict[str, str | None]:
    fields: dict[str, list[str]] = {}
    for chunk in str(value or "").split(";"):
        key, separator, raw_value = chunk.partition("=")
        if not separator:
            continue
        normalized_key = normalize_text(key).lower()
        normalized_value = normalize_text(raw_value)
        if normalized_key and normalized_value:
            fields.setdefault(normalized_key, []).append(normalized_value)

    authors = fields.get("citation_author") or []
    title = normalize_text((fields.get("citation_title") or [""])[0])
    journal = normalize_text((fields.get("citation_journal_title") or [""])[0])
    publisher = normalize_text((fields.get("citation_publisher") or [""])[0])
    conference = normalize_text((fields.get("citation_conference_title") or [""])[0])
    institution = normalize_text(
        (fields.get("citation_dissertation_institution") or [""])[0]
    )
    year = normalize_text((fields.get("citation_publication_date") or [""])[0])
    volume = normalize_text((fields.get("citation_volume") or [""])[0])
    first_page = normalize_text((fields.get("citation_firstpage") or [""])[0])
    last_page = normalize_text((fields.get("citation_lastpage") or [""])[0])
    doi = normalize_text((fields.get("citation_doi") or [""])[0]) or None
    pages = "-".join(part for part in (first_page, last_page) if part)
    parts = [
        ", ".join(authors),
        year,
        title,
        journal,
        publisher,
        conference,
        institution,
        volume,
        pages,
        f"doi:{doi}" if doi else "",
    ]
    return {
        "label": None,
        "raw": normalize_text(" ".join(part for part in parts if part)),
        "doi": doi,
        "title": title or None,
        "year": year or None,
    }


_BODY = (
    "[itemprop='articleBody'], [property='articleBody'], .wd-jnl-art-full-text, "
    ".article-body, #article-full-text, .article-full-text, #fulltext, #full-text"
)
_ABSTRACT = ".article-abstract, [role='doc-abstract'], section.abstract, #abstracts, .wd-jnl-art-abstract"
_REFERENCE_PANEL = (
    "[role='doc-bibliography'], #references-wrapper, #bibliography, "
    ".ref-list, .references:has(#references-wrapper), section.article-references"
)


def _reading_column(soup: BeautifulSoup) -> Tag | None:
    main = soup.select_one(_BODY)
    if main is not None:
        return (
            main.find_parent(class_="article-content")
            or main.find_parent("article")
            or main
        )
    return soup.select_one(
        ".article-content, #article-content, article, #article"
    ) or soup.select_one(_ABSTRACT)


def _take_references(
    soup: BeautifulSoup, column: Tag, source_url: str
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for panel in column.select(
        f"{_REFERENCE_PANEL}, .references, section[data-title='References' i]"
    ):
        if panel.css.match(_REFERENCE_PANEL):
            panel["data-paper-fetch-section-kind"] = "back_matter"
            records = panel.select(
                ":scope > ol > li, :scope > ul > li, .ref-list > ol > li, .ref-list > ul > li, .reference, .ref"
            )
        else:
            # A data-title also labels ordinary research sections. Only a
            # marked bibliographic record can leave such a section.
            records = panel.select(
                ".reference, .ref, li:has(.reference-links, .ref-links, .citation-links)"
            )
        for node in records:
            if node.parent is None or node.find_parent(["li"]) is not None:
                continue
            for control in node.select(".reference-links, .ref-links, .citation-links"):
                control.decompose()
            for link in node.select("a[href]"):
                link["href"] = urljoin(source_url, str(link["href"]))
            raw = render_clean_text_from_html(node)
            if raw:
                entries.append(
                    {
                        "raw": raw,
                        "label": str(
                            node.get("data-counter") or f"{len(entries) + 1}."
                        ),
                        "doi": _reference_doi(node),
                        "year": _reference_year(node, raw),
                    }
                )
            node.decompose()
        for heading in panel.select(":scope > h2"):
            if (
                panel.css.match(_REFERENCE_PANEL)
                and heading.get_text(strip=True).casefold() == "references"
                and panel.select_one("ol, ul")
            ):
                heading.decompose()
    if entries:
        return entries
    return _extract_references_from_metadata(
        {
            "raw_meta": {
                "citation_reference": [
                    str(n.get("content") or "")
                    for n in soup.select("meta[name='citation_reference']")
                ]
            }
        }
    )


def _mark_regions(column: Tag, soup: BeautifulSoup) -> None:
    abstracts = [column] if column.css.match(_ABSTRACT) else column.select(_ABSTRACT)
    for abstract in abstracts:
        if abstract.get("id") == "abstracts" and abstract.select_one(_ABSTRACT):
            continue
        if abstract.css.match(".wd-jnl-art-abstract") and abstract.find_parent(
            class_="article-abstract"
        ):
            continue
        abstract["data-paper-fetch-section-kind"] = "abstract"
        if not abstract.get("lang"):
            declaration = soup.select_one("meta[name='citation_language'][content]")
            language_owner = abstract.find_parent(lang=True)
            if language_owner or declaration:
                abstract["lang"] = (
                    language_owner["lang"] if language_owner else declaration["content"]
                )
    for fragment in column.select("#supplDataLink"):
        link = (
            fragment
            if fragment.css.match("a[href]")
            else fragment.find_parent("a", href=True)
        )
        if link:
            wrapper = soup.new_tag(
                "section",
                attrs={
                    "data-paper-fetch-section-kind": "supplementary",
                    "data-paper-fetch-source": source_selector(link),
                },
            )
            link.wrap(wrapper)
            if fragment is not link:
                fragment.name = "span"
    for node in column.select(
        "[role=doc-appendix], section.appendix, section[data-title='Appendix' i]"
    ):
        node["data-paper-fetch-section-kind"] = "back_matter"
    acknowledgments = {
        "Acknowledgment",
        "Acknowledgments",
        "Acknowledgement",
        "Acknowledgements",
    }
    author_tail = {
        id(sibling)
        for ack in column.select(".wd-jnl-art-full-text > h2.header-anchor[id]")
        if ack["id"] in acknowledgments
        for sibling in ack.find_next_siblings("h2", class_="header-anchor")
    }
    for heading in column.select("h2.header-anchor"):
        following = heading.find_next_sibling()
        if following is None or not following.css.match(".article-text"):
            continue
        owner_id = str(heading.get("id") or "")
        title = heading.get_text(" ", strip=True).casefold()
        if owner_id in acknowledgments or (
            id(heading) in author_tail
            and following.has_attr("data-mobile-collapse")
            and title in {"contributions", "funding"}
        ):
            role = "back_matter"
        elif following.has_attr("data-mobile-collapse") and title in {
            "data availability",
            "data availability statement",
        }:
            role = "data_availability"
        elif owner_id.lower().startswith("appendix") and title.startswith("appendix"):
            role = "back_matter"
        else:
            continue
        wrapper = soup.new_tag(
            "section",
            attrs={
                "data-paper-fetch-section-kind": role,
                "data-paper-fetch-source": source_selector(heading),
            },
        )
        heading.wrap(wrapper)
        wrapper.append(following.extract())


def _author_sections(soup: BeautifulSoup, source_url: str) -> list[Section]:
    # The same definition list is offered in both the desktop and mobile toolbar.
    authors = soup.select_one(
        "#page-content .article-head #nav-dropdown-authors dl"
    ) or soup.select_one(
        "#page-content .article-head [data-toolbar-container='authors']"
    )
    if authors is None:
        return []
    sections = []
    for name in authors.select("dt.author-list__name"):
        details = name.find_next_sibling()
        if details is None or details.name != "dd":
            continue
        for label in details.select("h2.author-list__heading"):
            label.name = "p"
        for icon in details.select("a[data-ga-event='orcid--text'] svg"):
            icon.decompose()
        for section in render_source_sections(
            details, kind="front_matter", source_url=source_url
        ):
            sections.append(
                replace(
                    section,
                    heading=name.get_text(" ", strip=True),
                    level=3,
                    source_selector=source_selector(details),
                )
            )
    return sections


def extract_source_markdown(soup, source_url, *, title, metadata, html_text):
    column = _reading_column(soup)
    if column is None:
        diagnostics = assess_html_fulltext_availability(
            "",
            metadata,
            provider="iop",
            html_text=html_text,
            title=title,
            final_url=source_url,
            confirmed_body_sections=[],
        )
        if diagnostics.hard_negative_signals or diagnostics.blocking_fallback_signals:
            require_source_html_fulltext(diagnostics, "", {})
        raise HtmlExtractionFailure(
            "article_container_not_found", "The IOP article column was absent."
        )
    source_metadata = parse_html_metadata(html_text, source_url)
    title = str(source_metadata.get("title") or title or "")
    meta = {**(metadata or {}), "title": title}
    mark_source_selectors(column)
    _mark_object_sources(column)
    for region in column.select(f"{_ABSTRACT}, {_REFERENCE_PANEL}"):
        region["data-paper-fetch-source"] = source_selector(region)
    _mark_regions(column, soup)
    if heading := column.select_one(":scope > h1"):
        if heading.get_text(" ", strip=True) == title:
            heading.decompose()
    _remove_iop_article_chrome(column)
    references = _take_references(soup, column, source_url)
    assets = _source_formula_images(column, source_url)
    losses = SemanticLosses()
    _normalize_display_formula_blocks(column, losses)
    iop_before_inline_formula_normalization(column)
    _normalize_inline_formula_image_nodes(column, losses)
    assets.extend(_figure_assets(column, source_url))
    for owner in column.select(".boxout[id]"):
        table = owner.select_one(':scope > table[data-toolbar-type="table"]')
        if table is None or owner["id"] != table.get("data-toolbar-link"):
            continue
        owner["data-paper-fetch-nonprose"] = "1"
        caption = table.find_previous_sibling("p")
        assets.append(
            dict(
                kind="table",
                section="body",
                render_state="inline",
                anchor_key=source_selector(owner),
                heading=table.get("data-toolbar-title") or "Table",
                caption=render_clean_text_from_html(caption) if caption else "",
            )
        )
    evidence: list[Section] = []
    sections = []
    for notice in soup.select(
        "#page-content .article-head > .linked-articles:not(.linked-articles--issue-nav) > p:has(a[href])"
    ):
        sections.extend(
            render_source_sections(notice, kind="front_matter", source_url=source_url)
        )
    sections.extend(_author_sections(soup, source_url))
    sections.extend(
        render_source_sections(
            column,
            evidence=evidence,
            source_url=source_url,
            render_table_cell=render_source_table_cell,
        )
    )
    markdown, payload = source_section_payload(sections, title=title)
    if references:
        markdown += "\n\n## References\n\n" + "\n\n".join(
            f"{ref['label']} {ref['raw']}" for ref in references
        )
    if payload["abstract_text"]:
        meta["abstract"] = payload["abstract_text"]
    diagnostics = assess_html_fulltext_availability(
        markdown,
        meta,
        provider="iop",
        confirmed_body_sections=evidence,
        html_text=html_text,
        title=title,
        final_url=source_url,
        container_tag=column.name,
        section_hints=payload["section_hints"],
    )
    capture_formula_diagnostics(losses, count_fallbacks=True)
    pdfs = pdf_candidate_urls(metadata or {}, source_url=source_url)
    extend_unique(pdfs, _extract_pdf_candidate_urls_from_soup(soup, source_url))
    payload.update(
        references=references,
        extracted_assets=assets,
        extracted_authors=source_metadata.get("authors") or [],
        keywords=source_metadata.get("keywords") or [],
        pdf_candidates=pdfs,
        semantic_losses=asdict(losses),
        availability_diagnostics=diagnostics.to_dict(),
        container_selector=source_selector(column),
        container_tag=column.name,
        container_scope="article",
        container_synthetic=False,
        container_text_length=len(column.get_text(" ", strip=True)),
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload


def _iop_figure_preview_is_accepted(asset: Mapping[str, Any]) -> bool:
    if normalize_text(str(asset.get("kind") or "")).lower() != "figure":
        return False
    urls = [
        normalize_text(str(asset.get(field) or "")).lower()
        for field in ("url", "preview_url", "full_size_url", "original_url")
    ]
    return any(
        token in url for url in urls for token in IOP_ACCEPTED_FIGURE_PREVIEW_URL_TOKENS
    )


def _iop_high_resolution_figure_url(value: str | None) -> str:
    url = normalize_text(value)
    if not url:
        return ""
    parsed = urlparse(url)
    host = normalize_text(parsed.hostname or "").lower()
    if not (host == "content.cld.iop.org" or host.endswith(".content.cld.iop.org")):
        return ""
    match = IOP_HIGH_RESOLUTION_FIGURE_URL_PATTERN.match(url)
    if match is None:
        return ""
    return f"{match.group('stem')}_hr{match.group('suffix')}"


def _augment_iop_figure_resolution_candidates(
    asset: Mapping[str, Any],
) -> dict[str, Any]:
    item = dict(asset)
    if normalize_text(str(item.get("kind") or "")).lower() != "figure":
        return item
    if normalize_text(str(item.get("full_size_url") or "")):
        return item

    for field in ("preview_url", "url", "original_url", "source_url"):
        high_resolution_url = _iop_high_resolution_figure_url(
            str(item.get(field) or "")
        )
        if high_resolution_url:
            item["full_size_url"] = high_resolution_url
            break
    return item


def _mark_iop_accepted_figure_previews(
    assets: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    marked: list[dict[str, Any]] = []
    for asset in assets:
        item = _augment_iop_figure_resolution_candidates(asset)
        if _iop_figure_preview_is_accepted(item):
            item["preview_accepted"] = True
        marked.append(item)
    return marked


def _iop_supplementary_index_url_matches(url: str, doi: str) -> bool:
    normalized_doi = normalize_doi(doi)
    if not normalized_doi or not is_iop_url(url):
        return False
    path = unquote(urlparse(url).path).rstrip("/").lower()
    expected_prefix = f"/article/{normalized_doi}/data".lower()
    if not path.startswith(expected_prefix):
        return False
    suffix = path[len(expected_prefix) :]
    return not suffix or suffix.isdigit()


def extract_supplementary_index_urls(
    html_text: str,
    source_url: str,
    *,
    doi: str,
) -> list[str]:
    """Return bounded IOP `/data` index URLs declared by an article page."""

    normalized_doi = normalize_doi(doi)
    if not normalized_doi:
        return []
    soup = BeautifulSoup(html_text, choose_parser())
    candidates: list[str] = []
    seen: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        href = normalize_text(str(anchor.get("href") or ""))
        absolute_url = urljoin(source_url, href)
        if not _iop_supplementary_index_url_matches(absolute_url, normalized_doi):
            continue
        marker = anchor.find(id=re.compile(r"^supplDataLink$", re.IGNORECASE))
        anchor_id = normalize_text(str(anchor.get("id") or ""))
        text = normalize_text(anchor.get_text(" ", strip=True)).lower()
        structurally_declared = bool(marker) or anchor_id.lower() == "suppldatalink"
        semantically_declared = any(
            token in text for token in IOP_SUPPLEMENTARY_TEXT_TOKENS
        )
        if not structurally_declared and not semantically_declared:
            continue
        key = absolute_url.lower()
        if key in seen:
            continue
        seen.add(key)
        candidates.append(absolute_url)
    return candidates


def _iop_supplementary_filename(anchor: Tag, attachment_url: str) -> str:
    download_name = normalize_text(str(anchor.get("download") or ""))
    if download_name:
        return download_name
    path = unquote(urlparse(attachment_url).path).rstrip("/")
    return normalize_text(path.rsplit("/", 1)[-1] if path else "")


def _iop_supplementary_page_doi(
    soup: BeautifulSoup,
    html_text: str,
    source_url: str,
) -> str:
    metadata_doi = normalize_doi(
        str(parse_html_metadata(html_text, source_url).get("doi") or "")
    )
    if metadata_doi:
        return metadata_doi
    doi_node = soup.select_one("#doi")
    if isinstance(doi_node, Tag):
        return normalize_doi(doi_node.get_text(" ", strip=True))
    return ""


def extract_supplementary_data_assets(
    html_text: str,
    source_url: str,
    *,
    expected_doi: str | None = None,
) -> list[dict[str, Any]]:
    """Extract real `SM####` / `supp####` attachments from an IOP supplementary data page."""

    soup = BeautifulSoup(html_text, choose_parser())
    scope = soup.select_one("#supplementarydata")
    if not isinstance(scope, Tag):
        page_summary = normalize_text(soup.get_text(" ", strip=True)).lower()[:4000]
        title = normalize_text(
            soup.title.get_text(" ", strip=True) if soup.title else ""
        )
        challenge_text = f"{title} {page_summary}".lower()
        if any(token in challenge_text for token in IOP_ACCESS_BLOCK_TEXT_TOKENS):
            raise HtmlExtractionFailure(
                "iop_supplementary_index_blocked",
                "IOP supplementary data index returned a challenge or access-block page.",
            )
        raise HtmlExtractionFailure(
            "iop_supplementary_index_scope_missing",
            "IOP supplementary data index did not expose its attachment scope.",
        )

    normalized_expected_doi = normalize_doi(expected_doi)
    if normalized_expected_doi:
        page_doi = _iop_supplementary_page_doi(soup, html_text, source_url)
        if not page_doi:
            raise HtmlExtractionFailure(
                "iop_supplementary_index_identity_missing",
                "IOP supplementary data index did not identify its parent article DOI.",
            )
        if page_doi != normalized_expected_doi:
            raise HtmlExtractionFailure(
                "iop_supplementary_index_doi_mismatch",
                "IOP supplementary data index belongs to a different article DOI.",
            )

    assets: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for anchor in scope.find_all("a", href=True):
        source_ref = normalize_text(str(anchor.get("id") or ""))
        if not IOP_SUPPLEMENTARY_ATTACHMENT_ID_PATTERN.fullmatch(source_ref):
            continue
        href = normalize_text(str(anchor.get("href") or ""))
        attachment_url = urljoin(source_url, href)
        parsed = urlparse(attachment_url)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            continue
        key = (source_ref.lower(), attachment_url)
        if key in seen:
            continue
        seen.add(key)

        heading = (
            normalize_text(anchor.get_text(" ", strip=True)) or "Supplementary data"
        )
        parent_text = normalize_text(
            anchor.parent.get_text(" ", strip=True)
            if isinstance(anchor.parent, Tag)
            else ""
        )
        caption = parent_text
        if caption.lower().startswith(heading.lower()):
            caption = normalize_text(caption[len(heading) :])
        asset: dict[str, Any] = {
            "kind": "supplementary",
            "heading": heading,
            "caption": caption,
            "section": "supplementary",
            "url": attachment_url,
            "source_ref": source_ref,
            "anchor_key": source_ref,
            "source_href": href,
            "source_kind": "iop_supplementary_data_page",
            "source_page_url": source_url,
            "referer_url": source_url,
        }
        filename_hint = _iop_supplementary_filename(anchor, attachment_url)
        if filename_hint:
            asset["filename_hint"] = filename_hint
        assets.append(asset)

    if not assets:
        raise HtmlExtractionFailure(
            "iop_supplementary_index_empty",
            "IOP supplementary data index declared no SM- or supp-numbered attachments.",
        )
    return assets


def _mark_object_sources(column: Tag) -> None:
    for node in column.select(
        "figure, .article-figure, .figure, .inline-eqn img, .display-eqn img"
    ):
        node["data-paper-fetch-source"] = source_selector(node)


def _source_formula_images(column: Tag, source_url: str) -> list[dict[str, Any]]:
    assets = []
    for owner in column.select(".inline-eqn, .display-eqn"):
        if (
            owner.find("math") is not None
            or owner.find(is_tex_formula_script_node) is not None
        ):
            continue
        for image in owner.select(".texImage img, img[role=math]"):
            raw = image.get("data-src") or image.get("src")
            if not raw:
                continue
            url = urljoin(source_url, str(raw))
            image["src"] = image["data-src"] = url
            assets.append(
                dict(
                    kind="formula",
                    heading=image.get("alt") or "Formula",
                    url=url,
                    anchor_key=source_selector(image),
                    section="body",
                    render_state="inline",
                )
            )
    return assets


def _figure_assets(column: Tag, source_url: str) -> list[dict[str, Any]]:
    assets = []
    for node in column.select("figure, .article-figure, .figure"):
        # In IOP's pan/zoom markup an unnumbered inner figure shares its single
        # image and caption with the outer source object (data-toolbar-link).
        owner = node.find_parent("figure")
        if (
            owner is not None
            and owner.has_attr("data-toolbar-link")
            and not node.get("id")
        ):
            continue
        if node.find("figure", id=True):
            continue
        figure_assets = _figure_assets_from_soup_node(node, column, source_url)
        for index, asset in enumerate(figure_assets):
            if len(figure_assets) == 1 and (
                href := node.get("data-iop-full-size-href")
            ):
                asset["full_size_url"] = urljoin(source_url, str(href))
            if title := node.get("data-toolbar-title"):
                asset["heading"] = str(title)
            if caption := node.select_one("figcaption, .figure-caption, .caption"):
                asset["caption"] = render_clean_text_from_html(caption)
            asset["anchor_key"] = f"{source_selector(node)}:image-{index + 1}"
            asset["render_state"] = "inline"
            assets.append(asset)
        for image in node.select(".panzoom-parent img, :scope > img"):
            url = str(image.get("data-src") or image.get("src") or "")
            if url:
                image["data-paper-fetch-inline-src"] = urljoin(source_url, url)
                label = node.get("data-toolbar-title") or image.get("alt") or "Figure"
                image["data-paper-fetch-inline-alt"] = str(label).rstrip(".")
    return _mark_iop_accepted_figure_previews(assets)


def extract_scoped_html_assets(
    body_html_text: str,
    source_url: str,
    *,
    asset_profile: str,
    supplementary_html_text: str | None = None,
    noise_profile: str | None = None,
) -> list[dict[str, Any]]:
    soup = BeautifulSoup(body_html_text, choose_parser())
    column = _reading_column(soup)
    assets = []
    if column is not None and asset_profile != "none":
        _mark_object_sources(column)
        _remove_iop_article_chrome(column)
        assets = _source_formula_images(column, source_url)
        iop_before_inline_formula_normalization(column)
        assets.extend(_figure_assets(column, source_url))
    if asset_profile == "all" and supplementary_html_text:
        assets.extend(
            extract_supplementary_data_assets(supplementary_html_text, source_url)
        )
    return assets


def _remove_iop_figure_download_controls(container: Tag) -> None:
    for caption in container.select(
        "figure figcaption, .figure .caption, .article-figure .caption"
    ):
        for controls in caption.select(".btn-multi-block.print-hide"):
            if not controls.select_one("a.fig-dwnld-std-img, a.fig-dwnld-hi-img"):
                continue
            high_resolution = controls.select_one("a.fig-dwnld-hi-img[href]")
            owner = caption.find_parent("figure")
            if high_resolution is not None and owner is not None:
                owner["data-iop-full-size-href"] = high_resolution["href"]
            prompt = controls.find_previous_sibling()
            if (
                prompt
                and prompt.css.match("p.print-hide")
                and prompt.get_text(strip=True).casefold() == "download figure:"
            ):
                prompt.decompose()
            for link in controls.select("a.fig-dwnld-std-img, a.fig-dwnld-hi-img"):
                link.decompose()


def _remove_iop_article_chrome(container: Tag) -> None:
    _remove_iop_figure_download_controls(container)
    attribution = (
        "Any further distribution of this work must maintain attribution to the author(s) "
        "and the title of the work, journal citation and DOI."
    )
    for panel in container.select(".article-content > .wd-jnl-art-license"):
        panel["data-paper-fetch-section-kind"] = "back_matter"
        for p in panel.select(":scope > .media-body > p"):
            if p.string and p.string.parent is p and p.string.strip() == attribution:
                p.string.extract()
                continue
            link = p.select_one(":scope > a.webref[href]")
            if link is None:
                continue
            before, after = link.previous_sibling, link.next_sibling
            if (
                isinstance(before, NavigableString)
                and before.strip()
                == "Original content from this work may be used under the terms of the"
                and re.fullmatch(
                    r"https?://creativecommons\.org/licenses/by/[34]\.0/", link["href"]
                )
                and re.fullmatch(
                    r"Creative Commons Attribution [34]\.0 licen[cs]e",
                    link.get_text(strip=True),
                )
                and isinstance(after, NavigableString)
                and after.startswith(".")
            ):
                before.extract()
                link.decompose()
                after.replace_with(after[1:].removeprefix(" " + attribution))
    for node in container.select(", ".join(IOP_EXTRACTION_CLEANUP_SELECTORS)):
        if node.parent is not None:
            node.decompose()


def iop_before_inline_formula_normalization(container: Tag) -> None:
    from .atypon_browser_workflow.formulas import _raw_markdown_node
    from .atypon_browser_workflow.profile import _dedupe_top_level_nodes

    nodes = _dedupe_top_level_nodes(
        [node for node in container.select(".inline-eqn") if isinstance(node, Tag)]
    )
    for node in nodes:
        if not isinstance(node, Tag) or node.parent is None:
            continue
        if is_display_formula_node(node):
            continue
        latex = ""
        for script in node.find_all("script"):
            if not isinstance(script, Tag) or not is_tex_formula_script_node(script):
                continue
            latex = html_formula_latex_from_node(script)
            if latex:
                break
        if not latex and node.find("math") is not None:
            latex = _structured_latex_from_math_node(node, display_mode=False)
        markdown = render_inline_latex_markdown(latex)
        if markdown:
            node.replace_with(_raw_markdown_node(node, markdown))

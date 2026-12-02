"""Oxford Academic HTML extraction helpers."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlparse

from bs4 import BeautifulSoup, NavigableString, Tag

from ..extraction.html import assets as html_assets
from ..extraction.html._metadata import merge_html_metadata, parse_html_metadata
from ..extraction.html.inline import render_html_inline_node
from ..extraction.html.parsing import choose_parser
from ..extraction.html.tables import render_table_markdown
from ..metadata.types import ReferenceMetadata
from ..models import AssetProfile, Section
from ..provider_catalog import host_matches_domain
from ..publisher_identity import normalize_doi
from ..utils import extend_unique, normalize_text
from ._html_references import (
    _reference_doi,
    _reference_label,
    _reference_year,
)
from ._html_section_markdown import (
    mark_source_selectors,
    render_clean_text_from_html,
    render_heading_text_from_html,
    render_source_sections,
    render_source_table_cell,
    source_section_payload,
    source_selector,
)
from ._oxfordacademic_assets import extract_formula_images, extract_inline_figures
from ._pdf_candidates import (
    extract_pdf_candidate_urls_from_html,
    extract_pdf_url_from_metadata_links,
)
from ._silverchair_authors import author_card_sections
from ._silverchair_tables import reconcile_table_viewers

OXFORDACADEMIC_EXTRACTION_CLEANUP_SELECTORS = (
    "#Toolbar",
    ".toolbar-wrap",
    ".toolbar-outer-wrap",
    ".toolbar-inner-wrap",
    "#getCitation",
    ".js-citation-modal",
    "#ShareDrop",
    ".article-metadata-panel",
    ".article-tools",
    ".article-view-links",
    ".ref-list .citation-links",
    ".content-metadata",
    ".fig .fig-view-orig, figure .fig-view-orig, .table-wrap .fig-view-orig",
    ".info-card-author",
    ".info-card-search",
    ".js-article-page-toolbar",
    ".al-author-info-wrap",
    ".ref-list .refLink-parent",
    ".recommendedArticles",
    ".relatedContent",
    ".social-share",
    ".graphic-wrap > .figure-button-wrap",
    ".original-slide.ajax-articleAbstract-exclude-regex",
    ".table-open-button-wrap > .js-view-large",
    ".widget-ArticleDataSupplements .section-jump-link",
    ".widget-SolrResourceMetadata",
    ".widget-RelatedTags",
    ".downloadImagesppt",
    "#ContentTab > .comments",
    ".widget-items > .copyright-statement",
    ".widget-items > .license",
    "nav",
    ".toolbar",
    ".widget-ArticleTools",
)
OXFORDACADEMIC_SITE_RULE_OVERRIDES: dict[str, Any] = {
    "candidate_selectors": [
        ".article-body",
        ".widget-ArticleFulltext",
        "article",
        "[role='main']",
    ],
    "remove_selectors": list(OXFORDACADEMIC_EXTRACTION_CLEANUP_SELECTORS),
}
OXFORDACADEMIC_SUPPLEMENTARY_TEXT_TOKENS = (
    "Supplementary data",
    "Supplementary material",
    "Supplementary materials",
    "Supporting information",
)
OXFORD_CITATION_FIELD_PATTERN = re.compile(
    r"(?P<key>citation_[A-Za-z0-9_]+)\s*=\s*(?P<value>[^;]*)"
)


@dataclass(frozen=True)
class OxfordAcademicExtraction:
    markdown_text: str
    metadata: dict[str, Any]
    html_text: str
    abstract_sections: list[Any]
    body_sections: list[dict[str, Any]]
    confirmed_body_sections: list[Section]
    section_hints: list[Any]
    extracted_assets: list[dict[str, Any]]
    source_mathml_error_count: int = 0


def source_mathml_warnings(count: int) -> list[str]:
    return (
        [
            f"Source MathML contains {count} merror node(s); readable children were preserved, not corrected."
        ]
        if count
        else []
    )


def is_oxfordacademic_url(value: str | None) -> bool:
    hostname = urlparse(normalize_text(value)).hostname
    return host_matches_domain(hostname, "academic.oup.com")


def citation_reference_metadata(
    metadata: Mapping[str, Any],
) -> list[ReferenceMetadata]:
    raw_meta = (
        metadata.get("raw_meta")
        if isinstance(metadata.get("raw_meta"), Mapping)
        else {}
    )
    raw_values = (
        raw_meta.get("citation_reference") if isinstance(raw_meta, Mapping) else []
    )
    if isinstance(raw_values, str):
        raw_values = [raw_values]
    references: list[ReferenceMetadata] = []
    for value in raw_values or []:
        raw = normalize_text(str(value))
        if not raw:
            continue
        cleaned = _clean_citation_reference_metadata(raw)
        if not cleaned:
            continue
        references.append(cleaned)
    return references


def _first_citation_field(fields: Mapping[str, list[str]], key: str) -> str:
    values = fields.get(key) or []
    return normalize_text(values[0]) if values else ""


def _append_reference_part(parts: list[str], value: str) -> None:
    normalized = normalize_text(value).rstrip(" ,;.")
    if normalized:
        parts.append(normalized)


def _clean_reference_sentence(value: str) -> str:
    normalized = normalize_text(value)
    normalized = re.sub(r"\s+([,.;:])", r"\1", normalized)
    normalized = re.sub(r"([(\[])\s+", r"\1", normalized)
    normalized = re.sub(r"\s+([)\]])", r"\1", normalized)
    normalized = re.sub(r"\s+([–-])\s+", r"\1", normalized)
    normalized = re.sub(r"\s*;\s*", "; ", normalized)
    return normalize_text(normalized)


def _clean_citation_reference_metadata(raw: str) -> ReferenceMetadata:
    fields: dict[str, list[str]] = {}
    for match in OXFORD_CITATION_FIELD_PATTERN.finditer(raw):
        key = normalize_text(match.group("key")).lower()
        value = normalize_text(match.group("value"))
        if key and value:
            fields.setdefault(key, []).append(value)
    if not fields:
        cleaned_raw = _clean_reference_sentence(raw)
        return (
            {"raw": cleaned_raw, "doi": None, "title": None, "year": None}
            if cleaned_raw
            else {}
        )

    authors = fields.get("citation_author") or []
    author_text = ", ".join(
        normalize_text(author).rstrip(" ,;")
        for author in authors
        if normalize_text(author)
    )
    year = _first_citation_field(fields, "citation_year")
    title = _first_citation_field(fields, "citation_title")
    journal = _first_citation_field(fields, "citation_journal_title")
    publisher = _first_citation_field(fields, "citation_publisher")
    volume = _first_citation_field(fields, "citation_volume")
    pages = _first_citation_field(fields, "citation_pages")
    doi = _first_citation_field(fields, "citation_doi") or None

    parts: list[str] = []
    lead = author_text
    if year:
        lead = f"{lead} ({year})" if lead else f"({year})"
    if title:
        lead = f"{lead}. {title}" if lead else title
    _append_reference_part(parts, lead)

    publication_parts = [item for item in (journal, volume, pages) if item]
    _append_reference_part(parts, ", ".join(publication_parts))
    _append_reference_part(parts, publisher)
    cleaned_raw = _clean_reference_sentence(". ".join(parts) or raw)
    return {
        "raw": cleaned_raw,
        "doi": doi,
        "title": title or None,
        "year": year or None,
    }


def merge_metadata_with_html(
    metadata: Mapping[str, Any],
    html_text: str,
    source_url: str,
    *,
    doi: str | None = None,
) -> dict[str, Any]:
    merged = merge_html_metadata(
        dict(metadata or {}),
        parse_html_metadata(html_text, source_url),
    )
    normalized_doi = normalize_doi(str(merged.get("doi") or doi or ""))
    if normalized_doi and not merged.get("doi"):
        merged["doi"] = normalized_doi
    soup = BeautifulSoup(html_text, choose_parser())
    references: list[ReferenceMetadata] = []
    for index, ref in enumerate(soup.select(".ref-list .ref"), 1):
        content = (
            ref.select_one(".mixed-citation, .citation")
            or ref.select_one(".ref-content")
            or ref
        )
        reference_doi = _reference_doi(ref)
        for tool in content.select(
            ".citation-links, .refLink-parent, script, noscript, style"
        ):
            tool.decompose()
        for link in content.select("a[href]"):
            href = urljoin(source_url, str(link["href"]))
            doi_link = re.fullmatch(
                r"https?://(?:dx\.)?doi\.org/(10\..+)", unquote(href), re.I
            )
            label = link.get_text(strip=True)
            if doi_link and unquote(label).casefold() == doi_link[1].casefold():
                # OUP sometimes appends a pub-id mirror immediately after a
                # printed DOI (including a line-wrap space inside its prefix).
                wrapper = (
                    link.parent if "pub-id" in link.parent.get("class", []) else link
                )
                previous = wrapper.previous_sibling
                if isinstance(previous, NavigableString):
                    pattern = re.compile(
                        r"(?<![\w/])"
                        + r"\s*".join(map(re.escape, doi_link[1]))
                        + r"([.,;]?\s*)$",
                        re.I,
                    )
                    if match := pattern.search(str(previous)):
                        previous.replace_with(
                            str(previous)[: match.start()] + doi_link[1] + match[1]
                        )
                        link.clear()
            elif href.startswith(("http://", "https://")) and label and label != href:
                link["href"] = href
                rendered = render_clean_text_from_html(link)
                link.string = rendered
                link["data-paper-fetch-markdown"] = "1"
        raw = render_html_inline_node(content)
        if raw:
            title = content.select_one(".article-title")
            references.append(
                {
                    "label": _reference_label(ref, fallback_index=index),
                    "raw": _clean_reference_sentence(raw),
                    "title": title.get_text(" ", strip=True) if title else None,
                    # Some Crossref widgets link a journal's ISSN DOI.
                    "doi": reference_doi
                    if "(issn)" not in (reference_doi or "").casefold()
                    else None,
                    "year": _reference_year(ref, raw),
                }
            )
    if references or (references := citation_reference_metadata(merged)):
        merged["references"] = references
    return dict(merged)


def _attachment_identity(url: str) -> tuple[str, str, str, str]:
    parsed = urlparse(url)
    query = parsed.query
    if (
        parsed.hostname == "oup.silverchair-cdn.com"
        and "/oup/backfile/" in parsed.path.lower()
    ):
        query = urlencode(
            [
                (key, value)
                for key, value in parse_qsl(query, keep_blank_values=True)
                if key.lower() not in {"expires", "signature", "key-pair-id", "policy"}
            ]
        )
    return parsed.scheme, parsed.netloc, parsed.path, query


def _supplementary_assets(soup: BeautifulSoup, source_url: str) -> list[dict[str, str]]:
    # Prefer the attachment widget's current signed URL over inline references.
    panel_links = soup.select(".dataSuppLink a[href]")
    panel_ids = {id(anchor) for anchor in panel_links}
    links = [
        *panel_links,
        *(a for a in soup.select("a[href]") if id(a) not in panel_ids),
    ]
    known_files = set()
    assets = []
    for anchor in links:
        url = urljoin(source_url, str(anchor.get("href") or ""))
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            continue
        path = parsed.path.lower()
        if "/article-pdf/" in path or re.search(r"/doi/(?:e?pdf)/", path):
            continue
        cdn_attachment = (
            parsed.hostname == "oup.silverchair-cdn.com" and "/oup/backfile/" in path
        )
        local_attachment = parsed.hostname == "academic.oup.com" and any(
            token in path
            for token in (
                "/suppl_file/",
                "/article-supplement/",
                "/article/supplement/",
            )
        )
        if id(anchor) not in panel_ids and not (cdn_attachment or local_attachment):
            continue
        identity = _attachment_identity(url)
        if id(anchor) not in panel_ids:
            if identity in known_files or not html_assets.extract_supplementary_assets(
                str(anchor), source_url
            ):
                continue
        known_files.add(identity)
        assets.append(
            {
                "kind": "supplementary",
                "section": "supplementary",
                "heading": normalize_text(anchor.get_text(" ", strip=True))
                or "Supplementary Material",
                "url": url,
                "source_href": str(anchor["href"]),
                "anchor_key": source_selector(anchor),
            }
        )
    return assets


def _normalize_oxford_body_for_rendering(body: Tag) -> None:
    for node in body.select("div.block-child-p"):
        node.name = "p"
    for node in body.select(".inline-formula, .tex-math"):
        # These are text-bearing OUP TeX nodes. MathML and bitmap formulas
        # continue through their existing renderers.
        text = node.get_text("", strip=True).strip("\u2060\u200b\ufeff")
        if text.startswith(("|$", "$", r"\(", r"\[")) and not node.find(
            ["math", "img"]
        ):
            node["class"] = [*(node.get("class") or []), "mathjax-tex"]


def _retain_author_footnotes(soup: BeautifulSoup, body: Tag) -> None:
    names_by_target: dict[str, list[str]] = defaultdict(list)
    for name_node in soup.select(".info-card-name, .al-author-name"):
        name_copy = deepcopy(name_node)
        for marker in name_copy.select(
            ".info-card-footnote, sup, .xrefLink, .link-ref"
        ):
            marker.decompose()
        name = render_clean_text_from_html(name_copy)
        if not name:
            continue
        for anchor in name_node.select("a"):
            href = str(anchor.get("href") or "")
            target = str(
                anchor.get("data-open")
                or anchor.get("reveal-id")
                or (href[1:] if href.startswith("#") else "")
            )
            if target and name not in names_by_target[target]:
                names_by_target[target].append(name)
    cleanup_ids = {
        id(node)
        for node in soup.select(", ".join(OXFORDACADEMIC_EXTRACTION_CLEANUP_SELECTORS))
    }
    for target, names in names_by_target.items():
        seen: set[int] = set()
        retained = False
        note_text = ""
        for note in soup.find_all(attrs={"content-id": target}) + soup.find_all(
            id=target
        ):
            if id(note) in seen:
                continue
            seen.add(id(note))
            content = note.select_one(".footnote-content")
            if content is None:
                continue
            text = render_clean_text_from_html(content, collapse_prose_line_breaks=True)
            note_text = f"{', '.join(names)}: {text}"
            parents = list(note.parents)
            if not any(parent is body for parent in parents) or any(
                id(parent) in cleanup_ids for parent in parents
            ):
                continue
            content.clear()
            content.append(note_text)
            content["data-paper-fetch-markdown"] = "1"
            retained = True
        if note_text and not retained:
            note = soup.new_tag("p")
            note.string = note_text
            note["data-paper-fetch-markdown"] = "1"
            body.append(note)


def _mark_article_regions(
    body: Tag, soup: BeautifulSoup, merged_metadata: dict[str, Any]
) -> None:
    for editors in body.select(".widget-EditorInformation"):
        editors["data-paper-fetch-section-kind"] = "back_matter"
    for item in body.select(".ref-list .ref"):
        citation = item.select_one(".mixed-citation, .citation") or item.select_one(
            ".ref-content"
        )
        if citation:
            citation.decompose()
            for label in item.select(":scope > .label, :scope > .ref-content > .label"):
                label.decompose()
        else:
            # Older lists place the bibliographic text directly inside .ref.
            item.decompose()
    for heading in body.select(".backreferences-title"):
        if heading.find_next_sibling() and heading.find_next_sibling().css.match(
            ".ref-list"
        ):
            heading.decompose()
    for n in body.select(".ref-list, .footnote"):
        if not n.find_parent(class_="table-wrap"):
            n["data-paper-fetch-section-kind"] = "back_matter"
        n["data-paper-fetch-nonprose"] = "1"
    for heading in body.select(".figure-title"):
        if not heading.get_text(strip=True):
            heading.decompose()
    for group in body.select(".kwd-group"):
        terms = [term.get_text(" ", strip=True) for term in group.select(".kwd-part")]
        if terms:
            merged_metadata["keywords"] = list(
                dict.fromkeys([*(merged_metadata.get("keywords") or []), *terms])
            )
            for term in group.select(".kwd-part"):
                term.decompose()
            if not group.get_text(strip=True).strip(",; "):
                group.decompose()
    for panel in body.select(
        ".widget-ArticleDataSupplements, .dataSuppLink, .widget-ArticleDataRepositories"
    ):
        panel["data-paper-fetch-section-kind"] = "supplementary"
    for heading in body.select(
        ".backsection-title, .backacknowledgements-title, .authorNotes-section-title, .dataavailabilitystatement-title"
    ):
        role = (
            "data_availability"
            if "dataavailabilitystatement-title" in heading.get("class", [])
            else "back_matter"
        )
        if "backsection-title" in heading.get("class", []):
            role = {
                "code availability": "code_availability",
                "data availability": "data_availability",
            }.get(normalize_text(heading.get_text(" ", strip=True)).casefold(), role)
        region = soup.new_tag("section")
        region["data-paper-fetch-section-kind"] = role
        region["data-paper-fetch-source"] = source_selector(heading)
        level = int(heading.name[1]) if re.fullmatch("h[1-6]", heading.name) else 2
        for sibling in list(heading.next_siblings):
            if (
                isinstance(sibling, Tag)
                and re.fullmatch("h[1-6]", sibling.name)
                and int(sibling.name[1]) <= level
            ):
                break
            region.append(sibling.extract())
        heading.replace_with(region)
        region.insert(0, heading)
    for abstract in body.select("section.abstract, [role=doc-abstract]"):
        abstract["data-paper-fetch-section-kind"] = "abstract"
        heading = abstract.find_previous_sibling()
        if heading and "abstract-title" in heading.get("class", []):
            abstract.insert(0, heading.extract())
        elif not abstract.find(["h1", "h2", "h3"], recursive=False):
            heading = soup.new_tag("h2")
            heading.string = str(abstract.get("data-title") or "Abstract")
            heading["data-paper-fetch-source"] = source_selector(abstract)
            abstract.insert(0, heading)
        for subheading in abstract.select(":scope > .sec > .title"):
            subheading.string = "### " + render_heading_text_from_html(subheading)
            subheading.name = "p"
            subheading["data-paper-fetch-markdown"] = "1"


def _prepare_tables(body: Tag, source_url: str) -> None:
    # Drop the viewer's copy only when the same table wrapper owns an inline rendering.
    for wrapper in body.select(".table-wrap"):
        wrapper["data-paper-fetch-nonprose"] = "1"
        for label in wrapper.select(".fn-label"):
            paragraph = label.find_next_sibling()
            if paragraph and paragraph.name == "p":
                paragraph.insert(0, " ")
                paragraph.insert(0, label.extract())
        for punctuation in wrapper.select('th > span[aria-hidden="true"]'):
            if punctuation.get_text(strip=True) == "." and "display:none" in str(
                punctuation.get("style", "")
            ).replace(" ", ""):
                punctuation.decompose()
    reconcile_table_viewers(body, source_url)


def _render_tables(body: Tag) -> None:
    # Keep each table in place. Adjacent notes, labels and unknown siblings
    # remain independently traversable and cannot be swallowed by its wrapper.
    for wrapper in body.select(".table-wrap"):
        table = wrapper.find("table")
        if table is None:
            continue
        label = wrapper.select_one(".table-wrap-title .label, :scope > .label")
        caption = wrapper.select_one(".table-wrap-title .caption, :scope > .caption")
        inner = table.find("caption", recursive=False)
        captions = [
            render_clean_text_from_html(node) for node in (caption, inner) if node
        ]
        rendered = render_table_markdown(
            table,
            label=render_clean_text_from_html(label),
            caption="\n\n".join(captions),
            render_inline_text=render_source_table_cell,
        )
        for node in (label, caption):
            if node is not None:
                node.decompose()
        table.name = "div"
        table["data-paper-fetch-markdown"] = "1"
        table.string = rendered


def extract_markdown(
    html_text: str,
    source_url: str,
    *,
    metadata: Mapping[str, Any],
    asset_profile: AssetProfile = "all",
    metadata_already_merged: bool = False,
) -> OxfordAcademicExtraction:
    merged_metadata = (
        dict(metadata)
        if metadata_already_merged
        else merge_metadata_with_html(
            metadata, html_text, source_url, doi=str(metadata.get("doi") or "")
        )
    )
    soup = BeautifulSoup(html_text, choose_parser())
    for anchor in soup.select("a[href]"):
        href = str(anchor["href"])
        if not href.startswith(("#", "javascript:", "mailto:")):
            anchor["href"] = urljoin(source_url, href)
    from ..extraction.html.object_links import prepare_retained_object_links

    aliases = {
        str(node["id"]).removeprefix("jumplink-"): str(node["id"])
        for node in soup.select(".disp-formula[id^=jumplink-]")
    }
    for note in soup.select(".footnote[content-id]"):
        anchor = note.find_previous_sibling()
        if anchor is not None and anchor.get("id"):
            aliases[str(note["content-id"])] = str(anchor["id"])
    prepare_retained_object_links(soup, source_url, aliases=aliases)
    for encoded in soup.select("[data-cfemail]"):
        try:
            data = bytes.fromhex(str(encoded["data-cfemail"]))
            email = bytes(value ^ data[0] for value in data[1:]).decode("utf-8")
        except (ValueError, UnicodeDecodeError, IndexError):
            continue
        encoded.string = email
        if encoded.name == "a":
            encoded["href"] = "mailto:" + email
    supplementary_assets = (
        _supplementary_assets(soup, source_url) if asset_profile == "all" else []
    )
    body = (
        soup.select_one(".article-body")
        or soup.select_one(".widget-ArticleFulltext")
        or soup.find("article")
    )
    if body is None:
        body = soup.new_tag("div")
        for abstract in soup.select("section.abstract, [role=doc-abstract]"):
            abstract["data-paper-fetch-source"] = source_selector(abstract)
            body.append(abstract.extract())
    # Older fragments carry article widgets beside the full-text container.
    for panel in soup.select(
        ".widget-EditorInformation, .widget-ArticleDataSupplements, .dataSuppLink"
    ):
        if (
            not any(parent is body for parent in panel.parents)
            and panel.find_parent(class_="widget-ArticleDataSupplements") is None
        ):
            panel["data-paper-fetch-source"] = source_selector(panel)
            body.append(panel.extract())
    mark_source_selectors(body)
    for region in body.select(
        ".ref-list, .footnote, .widget-EditorInformation, .widget-ArticleDataSupplements, .dataSuppLink, .widget-ArticleDataRepositories, [role=doc-abstract]"
    ):
        region["data-paper-fetch-source"] = source_selector(region)
    sections = author_card_sections(soup, source_url)
    _retain_author_footnotes(soup, body)
    figures = extract_inline_figures(body, source_url)
    for node in body.select(", ".join(OXFORDACADEMIC_EXTRACTION_CLEANUP_SELECTORS)):
        node.decompose()
    # The rendition targets have been captured on their owning figures.
    for anchor in body.select(".fig a[href], figure a[href], .table-wrap a[href]"):
        url = urlparse(str(anchor["href"]))
        if (
            is_oxfordacademic_url(url.geturl())
            and url.path.lower() == "/downloadfile/downloadimage.aspx"
        ):
            anchor.decompose()
    _normalize_oxford_body_for_rendering(body)
    _prepare_tables(body, source_url)
    source_mathml_error_count = len(body.select("math merror"))
    for figure in body.select(".fig, figure"):
        figure["data-paper-fetch-nonprose"] = "1"
    formulas = extract_formula_images(body, source_url)
    _render_tables(body)
    _mark_article_regions(body, soup, merged_metadata)
    evidence: list[Section] = []
    sections.extend(
        render_source_sections(
            body,
            source_url=source_url,
            evidence=evidence,
            render_table_cell=render_source_table_cell,
        )
    )
    markdown, payload = source_section_payload(sections, title=None)
    if payload["abstract_text"]:
        merged_metadata["abstract"] = payload["abstract_text"]
    return OxfordAcademicExtraction(
        markdown_text=markdown,
        metadata=merged_metadata,
        html_text=str(body),
        abstract_sections=payload["abstract_sections"],
        body_sections=payload["body_sections"],
        section_hints=payload["section_hints"],
        confirmed_body_sections=evidence,
        extracted_assets=[*figures, *formulas, *supplementary_assets],
        source_mathml_error_count=source_mathml_error_count,
    )


def pdf_candidate_urls(
    metadata: Mapping[str, Any],
    *,
    html_text: str | None = None,
    source_url: str | None = None,
    doi: str | None = None,
) -> list[str]:
    candidates: list[str] = []
    metadata_pdf_url = extract_pdf_url_from_metadata_links(metadata)
    if metadata_pdf_url:
        extend_unique(candidates, [metadata_pdf_url])
    for value in (
        source_url,
        str(metadata.get("source_url") or ""),
        str(metadata.get("landing_page_url") or ""),
    ):
        normalized = normalize_text(value)
        if normalized and (
            "/article-pdf/" in normalized.lower() or normalized.lower().endswith(".pdf")
        ):
            extend_unique(candidates, [normalized])
    if html_text and source_url:
        extend_unique(
            candidates, extract_pdf_candidate_urls_from_html(html_text, source_url)
        )
    normalized_doi = normalize_doi(str(doi or metadata.get("doi") or ""))
    if normalized_doi:
        extend_unique(
            candidates,
            [
                f"https://academic.oup.com/doi/pdf/{normalized_doi}",
                f"https://academic.oup.com/doi/epdf/{normalized_doi}",
            ],
        )
    return candidates


__all__ = [
    "OXFORDACADEMIC_EXTRACTION_CLEANUP_SELECTORS",
    "OXFORDACADEMIC_SITE_RULE_OVERRIDES",
    "OXFORDACADEMIC_SUPPLEMENTARY_TEXT_TOKENS",
    "OxfordAcademicExtraction",
    "citation_reference_metadata",
    "extract_markdown",
    "is_oxfordacademic_url",
    "merge_metadata_with_html",
    "pdf_candidate_urls",
]

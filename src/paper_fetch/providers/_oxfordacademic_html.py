"""Oxford Academic HTML extraction helpers."""

from __future__ import annotations

import re
from collections import defaultdict, deque
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from ..extraction.html import assets as html_assets
from ..extraction.html._metadata import merge_html_metadata, parse_html_metadata
from ..extraction.html.language import collect_html_abstract_blocks
from ..extraction.html.parsing import choose_parser
from ..extraction.html.renderer import clean_rendered_markdown
from ..extraction.html.semantics import collect_html_section_hints
from ..extraction.html.tables import render_table_markdown
from ..models import AssetProfile
from ..provider_catalog import host_matches_domain
from ..publisher_identity import normalize_doi
from ..utils import extend_unique, normalize_text
from ._html_references import extract_numbered_references_from_html
from ._html_section_markdown import (
    render_clean_text_from_html,
    render_container_markdown,
    render_heading_text_from_html,
    render_retained_text_from_html,
)
from ._oxfordacademic_assets import extract_inline_figures
from ._pdf_candidates import (
    extract_pdf_candidate_urls_from_html,
    extract_pdf_url_from_metadata_links,
)

OXFORDACADEMIC_NOISE_PROFILE = "oxfordacademic"
# SITE_UI_COPY_REGRESSION_MARKER: Oxford Academic action and metrics labels;
# rerun extraction rules when article toolbar copy changes.
# ProviderBundle wires this tuple into ProviderCleanupRules / CleanupPolicy.
OXFORDACADEMIC_MARKDOWN_PROMO_TOKENS = (
    "Download PDF",
    "Download Citation",
    "Download slide",
    "Download all slides",
    "Article metrics",
    "Article Metrics",
)
OXFORDACADEMIC_FRONT_MATTER_EXACT_TEXTS = (
    "Oxford Academic",
    "Published by Oxford University Press",
)
OXFORDACADEMIC_FRONT_MATTER_CONTAINS_TOKENS = (
    "Discover the most relevant content quickly",
    "Download all slides",
    "Search for other works by this author",
)
OXFORDACADEMIC_FRONT_MATTER_PUBLICATION_KEYWORDS = (
    "oxford academic",
    "oxford university press",
    "bioinformatics",
)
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
    ".citation-links",
    ".content-metadata",
    ".fig-view-orig",
    ".info-card-author",
    ".info-card-search",
    ".js-article-page-toolbar",
    ".al-author-info-wrap",
    ".refLink-parent",
    ".recommendedArticles",
    ".relatedContent",
    ".social-share",
    ".table-modal",
    ".toolbar",
    ".widget-ArticleTools",
    ".widget-EditorInformation",
)
OXFORDACADEMIC_SITE_RULE_OVERRIDES: dict[str, Any] = {
    "candidate_selectors": [
        ".article-body",
        ".widget-ArticleFulltext",
        "article",
        "[role='main']",
    ],
    "remove_selectors": list(OXFORDACADEMIC_EXTRACTION_CLEANUP_SELECTORS),
    "drop_keywords": {
        "article-tools",
        "article-metrics",
        "citation",
        "recommended",
        "related",
        "social-share",
        "toolbar",
    },
    "drop_text": {
        "Article metrics",
        "Article Metrics",
        "Download PDF",
        "Download Citation",
        "Download slide",
        "Download all slides",
        "Google Scholar",
    },
}
OXFORDACADEMIC_SUPPLEMENTARY_TEXT_TOKENS = (
    "Supplementary data",
    "Supplementary material",
    "Supplementary materials",
    "Supporting information",
)
OXFORDACADEMIC_MARKDOWN_NOISE_LINES = frozenset(
    {
        "Download slide",
        "Download all slides",
    }
)
OXFORDACADEMIC_SUPPLEMENTARY_LINK_SELECTORS = (".dataSuppLink",)
OXFORDACADEMIC_PARAGRAPH_BLOCK_CLASS = "block-child-p"
OXFORD_CITATION_FIELD_PATTERN = re.compile(
    r"(?P<key>citation_[A-Za-z0-9_]+)\s*=\s*(?P<value>[^;]*)"
)


@dataclass(frozen=True)
class OxfordAcademicExtraction:
    markdown_text: str
    metadata: dict[str, Any]
    html_text: str
    abstract_sections: list[Any]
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


def _nodes_with_class(
    root: BeautifulSoup | Tag,
    class_name: str,
    *,
    tag_name: str | None = None,
) -> list[Tag]:
    nodes = (
        root.find_all(tag_name, class_=class_name)
        if tag_name
        else root.find_all(class_=class_name)
    )
    return [node for node in nodes if isinstance(node, Tag)]


def _first_with_class(
    root: BeautifulSoup | Tag,
    class_name: str,
    *,
    tag_name: str | None = None,
) -> Tag | None:
    node = (
        root.find(tag_name, class_=class_name)
        if tag_name
        else root.find(class_=class_name)
    )
    return node if isinstance(node, Tag) else None


def _selector_class_name(selector: str) -> str | None:
    if not selector.startswith("."):
        return None
    class_name = selector[1:]
    if not class_name or any(char.isspace() for char in class_name):
        return None
    return class_name


def citation_reference_metadata(
    metadata: Mapping[str, Any],
) -> list[dict[str, str | None]]:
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
    references: list[dict[str, str | None]] = []
    seen: set[str] = set()
    for value in raw_values or []:
        raw = normalize_text(str(value))
        if not raw or raw in seen:
            continue
        seen.add(raw)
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
    normalized = re.sub(r"\bcitation_[A-Za-z0-9_]+\s*=\s*", "", normalized)
    return normalize_text(normalized)


def _clean_citation_reference_metadata(raw: str) -> dict[str, str | None]:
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
    references = extract_numbered_references_from_html(
        html_text
    ) or citation_reference_metadata(merged)
    if references:
        _normalize_reference_doi_texts(references, html_text)
        # Some OUP Crossref widgets link the journal's ISSN DOI, not the
        # cited article (e.g. btaa161's Youden reference). Keep the visible
        # citation, but do not report this journal identifier as its DOI.
        for reference in references:
            if "(issn)" in str(reference.get("doi") or "").casefold():
                reference["doi"] = None
        merged_payload: dict[str, Any] = dict(merged)
        merged_payload["references"] = references
        return merged_payload
    return dict(merged)


def _normalize_reference_doi_texts(
    references: list[dict[str, Any]], html_text: str
) -> None:
    soup = BeautifulSoup(html_text, choose_parser())
    nodes_by_label = {
        normalize_text(label.get_text())
        if (label := node.select_one(".label")) is not None
        else f"{index}.": node
        for index, node in enumerate(soup.select(".ref-list .ref"), 1)
    }
    for reference in references:
        label = str(reference.get("label") or "")
        node = nodes_by_label.get(label)
        if node is None:
            continue
        dois: list[str] = []
        for anchor in node.select("a[href]"):
            match = re.fullmatch(
                r"https?://(?:dx\.)?doi\.org/(10\..+)",
                unquote(str(anchor["href"])),
                re.I,
            )
            if match and match[1].casefold() not in {doi.casefold() for doi in dois}:
                dois.append(match[1])
        text = str(reference.get("raw") or "")
        for doi in dois:
            pattern = re.compile(
                r"(?<![\w/])(?:https?://(?:dx\.)?doi\.org/|doi:\s*)?"
                + r"\s*".join(re.escape(char) for char in doi)
                + r"(?![\w/])",
                re.I,
            )
            seen = False

            def replace(match: re.Match[str], canonical_doi: str = doi) -> str:
                nonlocal seen
                if seen:
                    return ""
                seen = True
                return (
                    "doi: " if match[0].lower().startswith("doi:") else ""
                ) + canonical_doi

            text = pattern.sub(replace, text)
        reference["raw"] = _clean_reference_sentence(text)


def _supplementary_lines(soup: BeautifulSoup, source_url: str) -> list[str]:
    lines: list[str] = []
    seen: set[str] = set()
    for selector in OXFORDACADEMIC_SUPPLEMENTARY_LINK_SELECTORS:
        class_name = _selector_class_name(selector)
        nodes = (
            _nodes_with_class(soup, class_name) if class_name else soup.select(selector)
        )
        for node in nodes:
            text = render_retained_text_from_html(node, source_url=source_url)
            if not text:
                continue
            normalized = normalize_text(text)
            lowered = normalized.lower()
            if (
                "supplementary" not in lowered
                and "/oup/backfile/" not in str(node).lower()
            ):
                continue
            if normalized in seen:
                continue
            seen.add(normalized)
            lines.append(f"- {text}")
    return lines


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
    links = [*panel_links, *soup.select("a[href]")]
    panel_ids = {id(anchor) for anchor in panel_links}
    assets: dict[tuple[str, str, str, str], dict[str, str]] = {}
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
        candidates = html_assets.extract_supplementary_assets(str(anchor), source_url)
        if not candidates:
            continue
        identity = _attachment_identity(url)
        assets.setdefault(identity, candidates[0])
    return list(assets.values())


def _article_body(soup: BeautifulSoup) -> Any:
    return (
        _first_with_class(soup, "article-body")
        or _first_with_class(soup, "widget-ArticleFulltext")
        or soup.find("article")
        or soup.body
        or soup
    )


def _normalize_oxford_body_for_rendering(body: Any) -> None:
    if not isinstance(body, Tag):
        return
    for node in _nodes_with_class(
        body,
        OXFORDACADEMIC_PARAGRAPH_BLOCK_CLASS,
        tag_name="div",
    ):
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
    title = str(merged_metadata.get("title") or merged_metadata.get("doi") or "")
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
    supplementary_lines = _supplementary_lines(soup, source_url)
    supplementary_assets = (
        _supplementary_assets(soup, source_url) if asset_profile == "all" else []
    )
    body = _article_body(soup)
    # Download controls carry the original figure URL. Discover owned assets
    # before removing those controls from the reader's prose.
    formula_assets = html_assets.extract_formula_assets(str(body), source_url)
    body_assets = [*extract_inline_figures(body, source_url), *formula_assets]
    _retain_author_footnotes(soup, body)
    for chrome in list(body.select(".copyright, .copyright-statement, .license")):
        chrome.decompose()
    structured_title = body.select_one("section.abstract > .sec > .title")
    structured = structured_title.find_parent("section") if structured_title else None
    panel_targets = {
        _attachment_identity(urljoin(source_url, str(link["href"])))
        for link in soup.select(".dataSuppLink a[href]")
    }
    for link in body.select("a[href]"):
        if structured is not None and any(
            parent is structured for parent in link.parents
        ):
            continue
        if not link.find_parent(class_="widget-ArticleDataSupplements") and (
            _attachment_identity(urljoin(source_url, str(link["href"])))
            in panel_targets
        ):
            # Keep the author's callout at its original position. The widget
            # supplies the single download entry and its current signature.
            link.unwrap()
    for anchor in list(body.select("a[href]")):
        if anchor.get_text(strip=True) in OXFORDACADEMIC_MARKDOWN_PROMO_TOKENS:
            anchor.decompose()
    # The attachment widget is rendered once below with its descriptions.
    # Keeping the same source widget in the body duplicates each download.
    for widget in list(body.select(".widget-ArticleDataSupplements")):
        widget.decompose()
    source_mathml_error_count = len(body.select("math merror"))
    _normalize_oxford_body_for_rendering(body)
    for selector in OXFORDACADEMIC_EXTRACTION_CLEANUP_SELECTORS:
        class_name = _selector_class_name(selector)
        nodes = (
            _nodes_with_class(body, class_name) if class_name else body.select(selector)
        )
        for node in list(nodes):
            node.decompose()

    table_replacements: dict[str, str] = {}
    for index, wrapper in enumerate(
        list(_nodes_with_class(body, "table-wrap")), start=1
    ):
        overflow = _first_with_class(wrapper, "table-overflow")
        table = overflow.find("table") if overflow is not None else None
        table = table or wrapper.find("table")
        if table is None:
            continue
        label = render_clean_text_from_html(_first_with_class(wrapper, "label"))
        caption = render_clean_text_from_html(
            _first_with_class(wrapper, "caption"),
            collapse_prose_line_breaks=True,
        )
        rendered_table = render_table_markdown(table, label=label, caption=caption)
        if not normalize_text(rendered_table):
            continue
        for foot in _nodes_with_class(wrapper, "table-wrap-foot"):
            for label_node in foot.select(".fn-label"):
                if label_node.find_next_sibling("p") is not None:
                    label_node.insert_after(" ")
            for anchor in foot.select("a[href]"):
                if (
                    normalize_text(anchor.get_text())
                    in OXFORDACADEMIC_MARKDOWN_PROMO_TOKENS
                ):
                    anchor.decompose()
            notes = render_retained_text_from_html(foot, source_url=source_url)
            if notes:
                rendered_table += "\n\n" + notes
        marker = f"PAPER_FETCH_OXFORDACADEMIC_TABLE_{index:04d}"
        table_replacements[marker] = rendered_table
        marker_node = soup.new_tag("p")
        marker_node.string = marker
        marker_node["data-paper-fetch-markdown"] = "1"
        wrapper.replace_with(marker_node)

    body_html = str(body)
    # Silverchair places the source heading just outside its abstract section.
    for abstract in body.select("h2.abstract-title + section.abstract"):
        abstract["data-title"] = render_heading_text_from_html(
            abstract.find_previous_sibling()
        )
    structured_heading = "Abstract"
    structured_text = ""
    if structured is not None:
        structured_heading = str(structured.get("data-title") or "Abstract")
        for heading in structured.select(":scope > .sec > .title"):
            heading.name = "h3"
        abstract_lines: list[str] = []
        render_container_markdown(
            structured, abstract_lines, level=3, preserve_heading_levels=True
        )
        structured_text = clean_rendered_markdown(
            "\n".join(abstract_lines), noise_profile=OXFORDACADEMIC_NOISE_PROFILE
        )
        heading = structured.find_previous_sibling()
        if (
            heading
            and heading.name == "h2"
            and heading.get_text(strip=True) == structured_heading
        ):
            heading.extract()
        structured.extract()
    section_hints = collect_html_section_hints(body, title=title)
    # The model's body kind is the existing retained-back-matter rendering
    # category; the default reference classifier would hide these paragraphs.
    for hint in section_hints:
        if str(hint.get("heading") or "").casefold() in {
            "acknowledgements",
            "acknowledgments",
            "funding",
            "authors’ roles",
            "authors' roles",
        }:
            hint["kind"] = "body"
    abstract_sections = (
        [{"heading": structured_heading, "kind": "abstract", "text": structured_text}]
        if structured_text
        else [
            block
            for block in collect_html_abstract_blocks(
                body,
                text_renderer=lambda node: render_clean_text_from_html(
                    node, collapse_prose_line_breaks=True
                ),
            )
            if normalize_text(str(block.get("text") or "")).casefold() != "abstract"
            and "ajax-articleAbstract-exclude-regex"
            not in str(block.get("source_selector") or "")
        ]
    )
    if (
        normalize_text(str(merged_metadata.get("abstract") or "")).casefold()
        == "abstract"
    ):
        merged_metadata["abstract"] = None
    lines: list[str] = []
    render_container_markdown(body, lines, level=2)
    markdown = clean_rendered_markdown(
        "\n".join(lines), noise_profile=OXFORDACADEMIC_NOISE_PROFILE
    )
    # Silverchair uses sibling h2/h3/h4 nodes rather than nested sections.
    # The shared container renderer emits its supplied level for each sibling;
    # restore the DOM levels before assembly so empty parent headings survive.
    heading_levels: dict[str, deque[int]] = defaultdict(deque)
    for node in body.find_all(re.compile(r"^h[2-6]$")):
        heading_levels[normalize_text(render_heading_text_from_html(node))].append(
            int(node.name[1])
        )

    def restore_heading_level(match: re.Match[str]) -> str:
        levels = heading_levels.get(normalize_text(match[1]))
        if not levels:
            return match[0]
        return "#" * levels.popleft() + " " + match[1]

    markdown = re.sub(
        r"(?m)^#{2,6} (.+)$",
        restore_heading_level,
        markdown,
    )
    for marker, rendered_table in table_replacements.items():
        markdown = markdown.replace(marker, rendered_table)
    markdown = clean_rendered_markdown(
        markdown, noise_profile=OXFORDACADEMIC_NOISE_PROFILE
    )
    markdown = "\n".join(
        line
        for line in markdown.splitlines()
        if normalize_text(line) not in OXFORDACADEMIC_MARKDOWN_NOISE_LINES
    )
    if supplementary_lines:
        markdown = clean_rendered_markdown(
            markdown
            + "\n\n## Supplementary Files\n\n"
            + "\n".join(supplementary_lines),
            noise_profile=OXFORDACADEMIC_NOISE_PROFILE,
        )
    if structured_text:
        markdown = f"## {structured_heading}\n\n{structured_text}\n\n{markdown}"
    return OxfordAcademicExtraction(
        markdown_text=markdown,
        metadata=merged_metadata,
        html_text=body_html,
        abstract_sections=abstract_sections,
        section_hints=section_hints,
        extracted_assets=body_assets + supplementary_assets,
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
    "OXFORDACADEMIC_FRONT_MATTER_CONTAINS_TOKENS",
    "OXFORDACADEMIC_FRONT_MATTER_EXACT_TEXTS",
    "OXFORDACADEMIC_FRONT_MATTER_PUBLICATION_KEYWORDS",
    "OXFORDACADEMIC_MARKDOWN_PROMO_TOKENS",
    "OXFORDACADEMIC_NOISE_PROFILE",
    "OXFORDACADEMIC_SITE_RULE_OVERRIDES",
    "OXFORDACADEMIC_SUPPLEMENTARY_TEXT_TOKENS",
    "OxfordAcademicExtraction",
    "citation_reference_metadata",
    "extract_markdown",
    "is_oxfordacademic_url",
    "merge_metadata_with_html",
    "pdf_candidate_urls",
]

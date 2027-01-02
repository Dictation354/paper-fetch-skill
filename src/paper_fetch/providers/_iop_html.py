"""IOP Publishing provider-owned HTML helpers."""

from __future__ import annotations

import re
from collections.abc import Mapping
from html.entities import html5
from typing import Any
from urllib.parse import SplitResult, quote, unquote, urljoin, urlparse, urlsplit

from bs4 import BeautifulSoup, NavigableString, Tag

from ..extraction.attachment_ledger import MATERIAL_HEADINGS, discover_attachments
from ..extraction.html._metadata import parse_html_metadata, raw_html_meta_values
from ..extraction.html.assets.supplementary import attachment_assets
from ..extraction.html.parsing import choose_parser
from ..extraction.html.provider_rules import COMMON_ACCESS_BLOCK_TOKENS
from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.markdown_render.sections import (
    BodyEvidence,
    mark_source_selectors,
    render_source_sections,
    source_section_payload,
    source_selector,
)
from ..extraction.source_objects import prepare_table
from ..http import redact_url_for_cache
from ..models.attribution import (
    AffiliationRecord,
    AuthorNoteRecord,
    AuthorRecord,
    ContributionRecord,
    FundingRecord,
)
from ..models.schema import Section
from ..provider_catalog import host_matches_domain
from ..publisher_identity import normalize_doi
from ..quality.html_availability import (
    assess_html_fulltext_availability,
    require_source_html_fulltext,
)
from ..quality.html_signals import TextMarkerRule, TextMarkerSignalSet
from ..utils import extend_unique, normalize_text
from ._attribution import append_statement, byline_payload
from ._html_references import citation_meta_fields, html_citation
from ._silverchair_references import meta_reference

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


def _parse_citation_reference_meta(value: Any) -> dict[str, str | None]:
    fields: dict[str, list[str]] = {}
    for key, text in citation_meta_fields(str(value or "")):
        fields.setdefault(key, []).append(text)

    authors = fields.get("author") or []
    title = normalize_text((fields.get("title") or [""])[0])
    journal = normalize_text((fields.get("journal_title") or [""])[0])
    publisher = normalize_text((fields.get("publisher") or [""])[0])
    conference = normalize_text((fields.get("conference_title") or [""])[0])
    institution = normalize_text((fields.get("dissertation_institution") or [""])[0])
    year = normalize_text((fields.get("publication_date") or [""])[0])
    volume = normalize_text((fields.get("volume") or [""])[0])
    first_page = normalize_text((fields.get("firstpage") or [""])[0])
    last_page = normalize_text((fields.get("lastpage") or [""])[0])
    doi = normalize_text((fields.get("doi") or [""])[0]) or None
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
            label = node.get("data-counter")
            if not label and node.name == "li" and node.parent.name == "ol":
                label = node.get("value") or len(entries) + 1
            if record := html_citation(
                [node],
                source_url=source_url,
                label=str(label or ""),
                identifiers=node,
                controls=".reference-links, .ref-links, .citation-links",
            ):
                entries.append(record)
            node.decompose()
        for heading in panel.select(":scope > h2"):
            if (
                panel.css.match(_REFERENCE_PANEL)
                and heading.get_text(strip=True).casefold() == "references"
                and panel.select_one("ol, ul")
            ):
                heading.decompose()
    if not entries:
        # The browser can leave only the metadata slots and citation links.
        # Empty slots still consume their original number.
        numbered = {
            int(match[1])
            for anchor in column.select("a[href]")
            if (link := urlparse(urljoin(source_url, str(anchor["href"]))))
            and link[:3] == urlparse(source_url)[:3]
            and (match := re.search(r"bib(\d+)$", link.fragment))
            and anchor.get_text(strip=True) == match[1]
        }
        for index, meta in enumerate(soup.select("meta[name='citation_reference']"), 1):
            fields = _parse_citation_reference_meta(meta.get("content"))
            if fields["raw"]:
                if index in numbered:
                    fields["label"] = str(index)
                entries.append(meta_reference(meta, fields))
    return entries


def _mark_regions(column: Tag, soup: BeautifulSoup, source_url: str) -> dict:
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
    for notice in column.select(
        ":scope > .wd-jnl-art-info-bottom.article-text:has(+ .wd-jnl-art-full-text)"
    ):
        notice["data-paper-fetch-section-kind"] = "front_matter"
        notice["data-paper-fetch-source"] = source_selector(notice)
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
                    "data-paper-fetch-path": link["data-paper-fetch-path"],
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
    contributions: list[ContributionRecord] = []
    funding: list[FundingRecord] = []
    regions = []
    for heading in column.select("h2.header-anchor"):
        following = heading.find_next_sibling()
        if following is None or not following.css.match(".article-text"):
            continue
        owner_id = str(heading.get("id") or "")
        title = heading.get_text(" ", strip=True).casefold()
        author_statement = id(heading) in author_tail and following.has_attr(
            "data-mobile-collapse"
        )
        if owner_id in acknowledgments or (
            author_statement
            and title in {"competing interests", "conflict of interest"}
        ):
            role = "back_matter"
        elif author_statement and title in {
            "author contributions",
            "author contributions statement",
            "contributions",
            "funding",
        }:
            role = "back_matter"
            for paragraph in following.find_all("p", recursive=False):
                append_statement(
                    "funding" if title == "funding" else "contribution",
                    paragraph,
                    source_url=source_url,
                    contributions=contributions,
                    funding=funding,
                )
        elif author_statement and title == "code availability":
            role = "code_availability"
        elif following.has_attr("data-mobile-collapse") and title in {
            "data availability",
            "data availability statement",
        }:
            role = "data_availability"
        elif owner_id.lower().startswith("appendix") and title.startswith("appendix"):
            role = "back_matter"
        else:
            continue
        regions.append((heading, following, role))
    # Preserve the original selectors until all statements have been recorded.
    for heading, following, role in regions:
        wrapper = soup.new_tag(
            "section",
            attrs={
                "data-paper-fetch-section-kind": role,
                "data-paper-fetch-source": source_selector(heading),
            },
        )
        heading.wrap(wrapper)
        wrapper.append(following.extract())
    return byline_payload([], [], contributions=contributions, funding=funding)


def _author_fields(soup: BeautifulSoup, source_url: str) -> tuple[dict, list[Section]]:
    # Desktop and mobile toolbars expose the same dt/dd pairs. A contact
    # address alone does not make the person a corresponding author.
    directory = soup.select_one(
        "#page-content .article-head #nav-dropdown-authors dl"
    ) or soup.select_one(
        "#page-content .article-head [data-toolbar-container='authors']"
    )
    if not directory:
        return {}, []
    authors: list[AuthorRecord] = []
    affiliations = []
    notes = []
    statements = []
    for name in directory.select("dt.author-list__name"):
        author = AuthorRecord(
            f"author-{len(authors) + 1}",
            name.get_text(" ", strip=True),
            len(authors),
            source_selector=source_selector(name),
        )
        authors.append(author)
        details = name.find_next_sibling()
        if not details or details.name != "dd":
            continue
        author.identifiers = [
            link["href"]
            for link in details.select(":scope > p > a[href]")
            if urlparse(link["href"]).hostname in {"orcid.org", "www.orcid.org"}
        ]
        for heading in details.select(":scope > .author-list__heading"):
            group = heading.find_next_sibling()
            if not group or group.name != "div":
                continue
            field = heading.get_text(strip=True).casefold()
            for paragraph in group.find_all("p", recursive=False):
                text = paragraph.get_text(" ", strip=True)
                key = source_selector(paragraph)
                links = [
                    urljoin(source_url, a["href"]) for a in paragraph.select("a[href]")
                ]
                if field in {"author notes", "affiliations"} and re.fullmatch(
                    r"\*?\s*Authors? to whom any correspondence should be addressed\.",
                    text,
                ):
                    role = "correspondence"
                    author.corresponding = True
                elif field == "affiliations":
                    affiliations.append(AffiliationRecord(key, None, text, key))
                    author.affiliation_ids.append(key)
                    continue
                elif field == "email":
                    role = "contact"
                else:
                    role = "author_note"
                    statements.extend(
                        render_source_sections(
                            paragraph, kind="front_matter", source_url=source_url
                        )
                    )
                author.note_ids.append(key)
                notes.append(
                    AuthorNoteRecord(key, role, [author.author_id], text, links, key)
                )
    payload = byline_payload(authors, affiliations, notes)
    if authors:
        payload["authors"] = [author.display_name for author in authors]
    return payload, statements


def _mark_algorithm_indent(owner: Tag, table: Tag) -> None:
    # The single column after a proclamation carries the line number and
    # nesting depth in one text node, before the first keyword or formula.
    title = owner.find_previous_sibling()
    if (
        not title
        or title.name != "p"
        or not title.select_one(
            ":scope > strong:has(> a.proclaim-title[name]) + span.proclaim"
        )
    ):
        return
    rows = table.select(":scope > tbody > tr")
    if not rows or not all(row.select_one(":scope > td:only-child") for row in rows):
        return
    for row in rows:
        cell = row.td
        first = cell.contents[0] if cell.contents else None
        if isinstance(first, NavigableString) and re.fullmatch(
            r"\xa0+\d+:\xa0+", first
        ):
            cell["data-paper-fetch-indent"] = "true"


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
    for region in column.select(
        f"{_ABSTRACT}, {_REFERENCE_PANEL}, .article-content > .wd-jnl-art-license"
    ):
        region["data-paper-fetch-source"] = source_selector(region)
    statements = _mark_regions(column, soup, source_url)
    if heading := column.select_one(":scope > h1"):
        if heading.get_text(" ", strip=True) == title:
            heading.decompose()
    _remove_iop_article_chrome(column)
    # A baseline entity glyph supplies two independently named HTML entities.
    # Keep the marked source path and the original src on the working node.
    for image in column.select('img[align="baseline"][src][alt]'):
        url = urlparse(urljoin(source_url, str(image["src"])))
        glyph = re.fullmatch(r"/Entities/(\w+)\.gif", url.path)
        if url.hostname == "cdn.images.iop.org" and glyph:
            value = html5.get(glyph[1] + ";")
            if value and value == html5.get(str(image["alt"]) + ";"):
                image.name = "span"
                image.string = value
    references = _take_references(soup, column, source_url)
    _prepare_figures(column, source_url)
    for marker in column.select("li.indices-list > .indices-id:first-child"):
        if marker.find_next_sibling(class_="indices-content"):
            marker.parent["data-list-item-label"] = marker.get_text(strip=True)
            marker.decompose()
    for owner in column.select(".boxout[id]"):
        table = owner.select_one(':scope > table[data-toolbar-type="table"]')
        if table is None or owner["id"] != table.get("data-toolbar-link"):
            continue
        _mark_algorithm_indent(owner, table)
        owner["data-paper-fetch-nonprose"] = "1"
        caption = table.find_previous_sibling("p")
        label = caption.find("b", id=owner["id"] + "-label") if caption else None
        if label:
            caption.insert_before(label.extract())
        prepare_table(
            owner,
            source_url,
            label=label,
            captions=[caption] if caption else [],
            notes=[],
            asset={"anchor_key": source_selector(owner)},
        )
    evidence: list[BodyEvidence] = []
    sections = []
    for notice in soup.select(
        "#page-content .article-head > .linked-articles:not(.linked-articles--issue-nav) > p:has(a[href])"
    ):
        sections.extend(
            render_source_sections(notice, kind="front_matter", source_url=source_url)
        )
    byline, author_notes = _author_fields(soup, source_url)
    byline.update(statements)
    sections.extend(author_notes)
    sections.extend(
        render_source_sections(
            column,
            evidence=evidence,
            source_url=source_url,
        )
    )
    markdown, payload = source_section_payload(sections, title=title)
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
    )
    pdfs = pdf_candidate_urls(metadata or {}, source_url=source_url)
    extend_unique(pdfs, _extract_pdf_candidate_urls_from_soup(soup, source_url))
    payload.update(
        references=references,
        attribution=byline,
        metadata=source_metadata,
        extracted_authors=source_metadata.get("authors") or [],
        pdf_candidates=pdfs,
        availability_diagnostics=diagnostics.to_dict(),
        container_selector=source_selector(column),
        container_tag=column.name,
        container_scope="article",
        container_synthetic=False,
        container_text_length=len(column.get_text(" ", strip=True)),
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload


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


def _prefixed_file_matches(link: Tag, source_url: str, target: SplitResult) -> bool:
    """Match IOP's article-prefixed identifiers to the declared journal file."""
    page = link.find_parent("html")
    if not page or not page.head:
        return False
    fields = {
        node["name"]: node["content"]
        for node in page.head.select('meta[name^="citation_"][content]')
    }
    doi = normalize_doi(fields.get("citation_doi"))
    if not _iop_supplementary_index_url_matches(source_url, doi):
        return False
    identifier = str(link["id"])
    suffix = re.escape(doi.rsplit("/", 1)[-1])
    if not re.fullmatch(rf"[a-z]+{suffix}supp\d+", identifier, re.I):
        return False
    location = [
        fields.get("citation_" + field)
        for field in ("issn", "volume", "issue", "firstpage")
    ]
    parts = unquote(target.path).split("/")
    return bool(
        target.scheme == "https"
        and target.netloc
        == "cfn-live-content-bucket-iop-org.s3.eu-west-1.amazonaws.com"
        and parts[:-2] == ["", "journals", *location]
        and re.fullmatch(r"revision\d+", parts[-2])
        and parts[-1].rpartition(".")[0] == identifier
    )


def attachment_role(link: Tag, source_url: str) -> tuple[str, str] | None:
    href = str(link.get("href") or "").strip()
    target = urlsplit(urljoin(source_url, href))
    identifier = str(link.get("id") or "")
    if link.find_parent(id="supplementarydata"):
        if re.fullmatch(r"(?:SM|supp)\d+", identifier, re.I):
            return "attachment", "iop.file"
        if re.fullmatch(r"[a-z0-9]+supp\d+", identifier, re.I) and link.css.match(
            "#supplementarydata > .reveal-content > p > a"
        ):
            if _prefixed_file_matches(link, source_url, target):
                return "attachment", "iop.file"
            return "attachment", "iop.unresolved"
        return None
    if href and not re.fullmatch(r"/article/.+/data\d*", unquote(target.path)):
        return None
    if (
        identifier == "supplDataLink"
        or link.find(id="supplDataLink")
        or (href and link.get_text(" ", strip=True).casefold() in MATERIAL_HEADINGS)
    ):
        return "index", "iop.index"
    return None


def attachment_identity(link: Tag, absolute: str, rule: str) -> tuple[str, str] | None:
    if rule == "iop.file":
        return str(link["id"]).casefold(), redact_url_for_cache(absolute)
    return None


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
    sources=None,
) -> list[str]:
    """Only follow index controls that identify this IOP article."""
    if sources and "primary" in sources.resources:
        entries = sources.attachment_entries("iop")
    else:
        entries = discover_attachments(
            BeautifulSoup(html_text, choose_parser()),
            provider="iop",
            source_url=source_url,
        )
    return list(
        dict.fromkeys(
            e.targets[0]
            for e in entries
            if e.source.role == "index"
            and e.targets
            and _iop_supplementary_index_url_matches(e.targets[0], doi)
        )
    )


def _iop_supplementary_filename(anchor: Tag, attachment_url: str) -> str:
    download_name = normalize_text(str(anchor.get("download") or ""))
    if download_name:
        return download_name
    path = unquote(urlparse(attachment_url).path).rstrip("/")
    return normalize_text(path.rsplit("/", 1)[-1] if path else "")


def _iop_supplementary_caption(anchor: Tag, heading: str, filename: str) -> str:
    row = anchor.parent
    caption = normalize_text(row.get_text(" ", strip=True))
    if caption.casefold().startswith(heading.casefold()):
        caption = normalize_text(caption[len(heading) :])
    # The newer panel prints size, format and description in a separate
    # text-only row. Citation and licence controls follow in their own blocks.
    if not caption and anchor.css.match(
        "#supplementarydata > .reveal-content > p > a:only-child"
    ):
        following = row.find_next_sibling()
        if following and following.name == "div" and not following.find():
            text = normalize_text(following.get_text(" ", strip=True))
            size = re.match(r"^\(\d+(?:\.\d+)? MB (\w+)\)(?: |$)", text)
            if size and filename.casefold().endswith("." + size[1].casefold()):
                return text
    return caption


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
    inputs=None,
    name=None,
    request_url="",
    failures: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Bind the numbered file controls to this article's supplementary page."""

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

    if inputs is not None:
        from .iop import _retain_data_page

        entries = _retain_data_page(
            inputs, source_url, html_text, name=name, request_url=request_url, root=soup
        )
    else:
        entries = discover_attachments(soup, provider="iop", source_url=source_url)
    files = [entry for entry in entries if entry.rule == "iop.file" and entry.targets]
    unresolved = [
        entry
        for entry in entries
        if entry.source.role == "attachment"
        and (not entry.targets or entry.rule == "iop.unresolved")
    ]
    if unresolved and failures is not None:
        failures.extend(
            {
                "kind": "supplementary",
                "source_url": source_url,
                "source_anchor": entry.source.node_path,
                "reason": "supplementary_url_unresolved",
            }
            for entry in unresolved
        )
    assets = attachment_assets(files, source_url)
    controls = {e.source.node_path: e.control for e in entries}
    for asset in assets:
        anchor = controls[asset["origins"][0]["source"]["node_path"]]
        assert isinstance(anchor, Tag)
        source_ref = str(anchor["id"])
        heading = (
            normalize_text(anchor.get_text(" ", strip=True)) or "Supplementary data"
        )
        filename = _iop_supplementary_filename(anchor, asset["url"])
        asset.update(
            heading=heading,
            caption=_iop_supplementary_caption(anchor, heading, filename),
            source_ref=source_ref,
            anchor_key=source_ref,
            source_kind="iop_supplementary_data_page",
            referer_url=source_url,
        )
        if filename:
            asset["filename_hint"] = filename
    if not assets and not (unresolved and failures is not None):
        raise HtmlExtractionFailure(
            "iop_supplementary_index_empty",
            "IOP supplementary data index declared no SM- or supp-numbered attachments.",
        )
    return assets


def _prepare_figures(column: Tag, source_url: str) -> None:
    # IOP's nested pan/zoom figure is a view of the outer identified object.
    for node in column.select("figure[data-toolbar-link] > figure:not([id])"):
        if href := node.get("data-iop-full-size-href"):
            node.parent["data-iop-full-size-href"] = href
        node.unwrap()
    for owner in column.select("figure, .article-figure, .figure"):
        owner.name = "figure"
        if title := owner.get("data-toolbar-title"):
            owner["data-paper-fetch-label"] = title
        for caption in owner.select(".figure-caption"):
            caption.name = "figcaption"
        for controls in owner.select(".panzoom-container > .zoom-tools"):
            controls.decompose()
        images = owner.select(".panzoom-parent img, :scope > img")
        for image in images:
            raw = image.get("data-src") or image.get("src")
            if not raw:
                continue
            preview = urljoin(source_url, str(raw))
            image["data-paper-fetch-inline-src"] = preview
            image["data-paper-fetch-preview-url"] = preview
            if any(
                token in preview.lower()
                for token in IOP_ACCEPTED_FIGURE_PREVIEW_URL_TOKENS
            ):
                image["data-paper-fetch-preview-accepted"] = "true"
            if len(images) == 1 and (href := owner.get("data-iop-full-size-href")):
                image["data-paper-fetch-full-size-url"] = urljoin(source_url, str(href))
            elif full := _iop_high_resolution_figure_url(preview):
                image["data-paper-fetch-full-size-url"] = full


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
    # Older abstracts have the same two export buttons without an outer class.
    for panel in container.select(".article-abstract > p"):
        links = panel.select(":scope > .btn-multi-block > a[href]")
        if (
            panel.get_text(" ", strip=True) == "Export citation and abstract BibTeX RIS"
            and len(links) == 2
            and links[0].css.match(".wd-btn-cit-abs-bib")
            and links[1].css.match(".wd-btn-cit-abs-ris")
            and all(urlparse(a["href"]).path == "/export" for a in links)
        ):
            panel.decompose()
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
            license_url = re.fullmatch(
                r"https?://creativecommons\.org/licenses/by/([34]\.0)/?", link["href"]
            )
            license_label = re.fullmatch(
                r"Creative Commons Attribution ([34]\.0) licen[cs]e",
                link.get_text(strip=True),
            )
            before, after = link.previous_sibling, link.next_sibling
            if (
                isinstance(before, NavigableString)
                and before.strip()
                == "Original content from this work may be used under the terms of the"
                and license_url
                and license_label
                and license_url[1] == license_label[1]
                and isinstance(after, NavigableString)
                and after.startswith(".")
            ):
                before.extract()
                link.decompose()
                after.replace_with(after[1:].removeprefix(" " + attribution))
    for node in container.select(", ".join(IOP_EXTRACTION_CLEANUP_SELECTORS)):
        if node.parent is not None:
            node.decompose()

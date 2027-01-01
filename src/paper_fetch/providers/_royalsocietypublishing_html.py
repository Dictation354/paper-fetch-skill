"""Royal Society Publishing HTML extraction helpers."""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import Any
from urllib.parse import quote, urljoin, urlparse, urlsplit

from bs4 import BeautifulSoup, Tag

from ..extraction.html._metadata import (
    merge_html_metadata,
    parse_html_metadata,
)
from ..extraction.html.assets.silverchair import silverchair_download_image_url
from ..extraction.html.object_links import prepare_retained_object_links
from ..extraction.markdown_render.sections import (
    BodyEvidence,
    mark_source_selectors,
    render_source_sections,
    source_section_payload,
    source_selector,
)
from ..extraction.source_ledger import (
    current_sources,
    editable_html,
    html_document,
)
from ..models.schema import AssetProfile, Section, SemanticLosses
from ..publisher_identity import extract_doi, normalize_doi
from ..utils import normalize_text
from ._html_references import citation_meta_fields
from ._silverchair_authors import author_card_sections
from ._silverchair_figures import prepare_figures, reconcile_figure_viewers
from ._silverchair_references import citation_entry, citation_identifier, meta_reference
from ._silverchair_tables import (
    prepare_silverchair_tables,
    reconcile_table_viewers,
)

_ROYAL_FIGURE_BASENAME_RE = re.compile(
    r"^(?:m_)?([a-z0-9._-]+f\d+[a-z]?)(?:\.[a-z0-9]+)?$",
    flags=re.IGNORECASE,
)
ARTICLE_BODY_SELECTORS = (
    ".article-body",
    ".widget-ArticleFulltext .article-body",
    ".widget-ArticleFulltext",
)
# Silverchair emits hidden labels for the viewer buttons, a licensing widget,
# and a resource metadata facet panel beside the full text.
ROYAL_SOCIETY_EXTRACTION_CLEANUP_SELECTORS = (
    "#sr-fig-viewer-action",
    "#sr-table-viewer-action",
    ".permissionstatement-section-wrapper > .copyright",
    ".permissionstatement-section-wrapper > .license",
    ".figshare-wrapper > iframe",
    ".fig-section a.fig-view-orig",
    ".fig-section a.download-slide",
    ".table-wrap .graphic-wrap > a.js-view-large",
    ".fig-modal > .close-reveal-modal",
    ".article-body > .toolbar",
    ".widget-ArticleFulltext .widget-items > .pdf-notice",
    "#ContentTab > .article-top-info-user-restricted-options",
    ".widget-ArticleFulltext > input[type=hidden]",
)


@dataclass(frozen=True)
class RoyalSocietyHtmlExtraction:
    extracted_authors: list[str]
    markdown_text: str
    metadata: dict[str, Any]
    abstract_sections: list[Section]
    body_sections: list[Section]
    body_evidence: list[BodyEvidence]
    extracted_assets: list[dict[str, Any]]
    semantic_losses: SemanticLosses = dataclass_field(default_factory=SemanticLosses)


def direct_article_url(doi: str) -> str:
    normalized_doi = normalize_doi(doi)
    return f"https://royalsocietypublishing.org/doi/{quote(normalized_doi, safe='/')}"


def direct_pdf_url(doi: str) -> str:
    normalized_doi = normalize_doi(doi)
    return (
        f"https://royalsocietypublishing.org/doi/pdf/{quote(normalized_doi, safe='/')}"
    )


def _royal_rendition(owner: Tag, fields: dict[str, str], source_url: str) -> None:
    """Grouped slide controls can point to a different image than this viewer."""
    preview = fields.get("preview_url", "")
    if viewer := owner.select_one('a[href*="/view-large/figure/"]'):
        fields["figure_page_url"] = urljoin(source_url, str(viewer["href"]))
    basename = urlsplit(fields.get("figure_page_url") or preview).path.rsplit("/", 1)[
        -1
    ]
    match = _ROYAL_FIGURE_BASENAME_RE.match(basename)
    full = silverchair_download_image_url(
        owner, source_url, expected_image_basename=match[1] if match else basename
    )
    fields["url"] = full or preview
    if full:
        fields["full_size_url"] = full
    else:
        fields.pop("full_size_url", None)


def _first_article_body(soup: BeautifulSoup) -> Tag | None:
    for selector in ARTICLE_BODY_SELECTORS:
        node = soup.select_one(selector)
        if isinstance(node, Tag):
            return node
    return None


def _remove_noise_nodes(container: Tag, source_url: str) -> None:
    for node in container.select(", ".join(ROYAL_SOCIETY_EXTRACTION_CLEANUP_SELECTORS)):
        if node.parent is not None:
            node.decompose()
    reconcile_table_viewers(container, source_url)
    for anchor in container.select('a[href="javascript:;"], a[href="javascript:"]'):
        anchor.unwrap()


def _normalize_silverchair_dom(container: Tag) -> None:
    for marker in container.select("li > span.label.title-label:first-child"):
        marker.parent["data-list-item-label"] = marker.get_text(strip=True)
        marker.decompose()
    for paragraph in list(container.select("div.block-child-p")):
        if (
            isinstance(paragraph, Tag)
            and paragraph.find(["ul", "ol", "div", "table"]) is None
        ):
            paragraph.name = "p"

    for wrapper in container.select(".formula-wrap, .table-wrap"):
        wrapper["data-paper-fetch-nonprose"] = "1"


def _resolve_section_links(soup: Tag, source_url: str) -> None:
    source = urlparse(source_url)
    if source.scheme in {"http", "https"} and source.netloc:
        section_targets: dict[str, str] = {}
        headings = soup.select("h1[id], h2[id], h3[id], h4[id], h5[id], h6[id]")
        for heading in headings:
            target_id = str(heading["id"])
            legacy_id = str(heading.get("data-legacyid") or "")
            if target_id and legacy_id:
                section_targets.setdefault(legacy_id, target_id)
        # Actual DOM IDs take precedence over Silverchair's legacy aliases.
        section_targets.update(
            (str(heading["id"]), str(heading["id"]))
            for heading in headings
            if heading["id"]
        )
        for anchor in soup.select('a[href^="#"]'):
            resolved_target_id = section_targets.get(str(anchor["href"])[1:])
            if resolved_target_id:
                # Markdown drops heading IDs; retain the source page's target.
                anchor["href"] = urljoin(source_url, f"#{quote(resolved_target_id)}")


def _parse_citation_reference(value: str) -> dict[str, Any] | None:
    fields = citation_meta_fields(value)
    if not fields:
        raw = normalize_text(value)
        return {"raw": raw} if raw else None

    first: dict[str, str] = {}
    for key, text in fields:
        first.setdefault(key, text)
    doi = first.get("doi") or extract_doi(value)
    parts = [text for key, text in fields if key != "doi"]
    if doi:
        parts.append(f"doi:{doi}")
    raw = " ".join(
        item if item.endswith(".") or i == len(parts) - 1 else item + "."
        for i, item in enumerate(parts)
    )
    return {
        "raw": raw or normalize_text(value),
        "title": first.get("title"),
        "year": first.get("year"),
        "doi": doi,
    }


def _citation_meta_references(soup: BeautifulSoup) -> list[dict[str, Any]]:
    references: list[dict[str, Any]] = []
    for index, meta in enumerate(soup.select('meta[name="citation_reference" i]'), 1):
        reference = _parse_citation_reference(str(meta.get("content", "")))
        if reference is not None:
            references.append(meta_reference(meta, dict(reference, label=str(index))))
    return references


def html_references_from_ref_list_soup(
    soup: Tag, source_url: str
) -> list[dict[str, Any]]:
    references: list[dict[str, Any]] = []
    for node in soup.select(".ref-list .ref"):
        content = node.select_one(":scope > .ref-content") or node
        label = content.select_one(":scope > .label")
        owner = content.select_one(":scope > .ref-body") or content
        raw_id = citation_identifier(owner)
        ref = copy.deepcopy(owner)
        for item in ref.select(
            ":scope > .label, .ref-content > .label, .citation-links, .ref-links, .cit-extra"
        ):
            item.decompose()
        entry = citation_entry(
            ref,
            source_url,
            raw_id=raw_id,
            label=label.get_text(strip=True) if label else "",
        )
        if entry:
            references.append(entry)
    return references


def _merge_metadata_with_parsed_html(
    base_metadata: Mapping[str, Any] | None,
    html_metadata: Mapping[str, Any],
    *,
    references: list[dict[str, Any]] | None,
    soup: BeautifulSoup,
) -> dict[str, Any]:
    merged = merge_html_metadata(base_metadata, html_metadata)
    html_title = normalize_text(str(html_metadata.get("title") or ""))
    current_title = normalize_text(str(merged.get("title") or ""))
    doi_value = normalize_doi(str(merged.get("doi") or html_metadata.get("doi") or ""))
    if html_title and doi_value and normalize_doi(current_title) == doi_value:
        merged["title"] = html_title
    # With no article container, a search page can offer just DOI stubs.
    if references is None and merged.get("references"):
        return dict(merged)
    references = references or _citation_meta_references(soup)
    if references:
        merged_payload: dict[str, Any] = dict(merged)
        merged_payload["references"] = references
        return merged_payload
    return dict(merged)


def _group_formal_statements(body: Tag) -> set[str]:
    """Only the statement's own wrapper belongs under its flat h4 heading."""
    groups = set()
    for statement in body.select(
        "h4.formalstatement-title[id] + div > "
        ".article-section-wrapper[data-section-parent-id]:first-child > .statement"
    ):
        content = statement.parent
        heading = content.parent.find_previous_sibling()
        parent = heading.find_previous_sibling(["h2", "h3"])
        group = heading.find_previous_sibling("h2")
        if (
            group
            and group.get("id")
            and parent
            and parent.css.match("h3.section-title[id]")
            and content.get("id") == f"{heading['id']}-content"
            and content["data-section-parent-id"] == parent["id"]
        ):
            content.name = "section"
            content.insert(0, heading.extract())
            groups.add(group["id"])
    return groups


def _group_flat_sections(body: Tag, soup: BeautifulSoup) -> None:
    statement_groups = _group_formal_statements(body)
    for heading in body.select(
        "h3.section-title[id], .abstract-title, .backsection-title, "
        ".backacknowledgements-title, "
        ".dataavailabilitystatement-title, .backappendixgroup-title, "
        ".backfootnotegroup-title, .backreferences-title, .supplementary-data-section-title"
    ):
        if heading.name not in {"h2", "h3", "h4", "h5", "h6"}:
            continue
        statement_parent = heading.css.match("h3.section-title")
        if statement_parent:
            # Keep all peers in this group attached to the same h2 after a
            # nested statement closes and the enclosing h3 resumes.
            group = heading.find_previous_sibling("h2")
            if not group or group.get("id") not in statement_groups:
                continue
        siblings = []
        for sibling in heading.next_siblings:
            if (
                isinstance(sibling, Tag)
                and sibling.name
                in {
                    "h1",
                    "h2",
                    "h3",
                    "h4",
                    "h5",
                    "h6",
                }
                and sibling.name <= heading.name
            ):
                break
            siblings.append(sibling)
        classes = heading.get("class", [])
        role = "back_matter"
        if statement_parent:
            role = "body"
        elif "abstract-title" in classes:
            role = "abstract"
        elif "supplementary-data-section-title" in classes:
            role = "supplementary"
        elif "backappendixgroup-title" in classes:
            role = "appendix"
        elif "dataavailabilitystatement-title" in classes or (
            "backsection-title" in classes
            and heading.get_text(strip=True).casefold() == "data accessibility"
        ):
            role = "data_availability"
        if role == "abstract":
            # Silverchair's flat header labels the actual section.abstract.
            # Metadata or other siblings alongside that section have their own roles.
            following = heading.find_next_sibling()
            abstract = None
            if following:
                abstract = (
                    following
                    if following.css.match("section.abstract")
                    else following.select_one("section.abstract")
                )
            if abstract is not None:
                abstract["data-paper-fetch-section-kind"] = role
                if not abstract.get("lang") and heading.get("lang"):
                    abstract["lang"] = heading["lang"]
                abstract.insert(0, heading.extract())
                continue
        wrapper = soup.new_tag("section")
        wrapper["data-paper-fetch-source"] = source_selector(heading)
        wrapper["data-paper-fetch-section-kind"] = role
        if heading.get("lang"):
            wrapper["lang"] = heading["lang"]
        heading.wrap(wrapper)
        for sibling in siblings:
            wrapper.append(sibling.extract())
        if role == "appendix":
            for owner in wrapper.select(".fig-section, p > img.content-image"):
                owner["data-paper-fetch-object-region"] = role
        if "backreferences-title" in classes:
            heading.decompose()
    for abstract in body.select("section.abstract, [role=doc-abstract]"):
        abstract["data-paper-fetch-section-kind"] = "abstract"


def extract_markdown(
    html_text: str,
    source_url: str,
    *,
    metadata: Mapping[str, Any] | None = None,
    asset_profile: AssetProfile = "body",
) -> RoyalSocietyHtmlExtraction:
    with html_document(
        "royalsocietypublishing",
        html_text,
        source_url,
        article_id=str((metadata or {}).get("doi") or ""),
        route="browser_html",
    ):
        return _extract(
            html_text, source_url, metadata=metadata, asset_profile=asset_profile
        )


def _extract(
    html_text: str,
    source_url: str,
    *,
    metadata: Mapping[str, Any] | None = None,
    asset_profile: AssetProfile = "body",
) -> RoyalSocietyHtmlExtraction:
    soup = editable_html(html_text)
    body = _first_article_body(soup)
    page_metadata = parse_html_metadata(html_text, source_url)
    authors = list(page_metadata.get("authors") or [])
    merged = _merge_metadata_with_parsed_html(
        metadata,
        page_metadata,
        references=html_references_from_ref_list_soup(body, source_url)
        if body
        else None,
        soup=soup,
    )
    if body is None:
        return RoyalSocietyHtmlExtraction(authors, "", merged, [], [], [], [])
    mark_source_selectors(body)
    prepare_retained_object_links(soup, source_url)
    sections, attribution = author_card_sections(soup, source_url)
    _resolve_section_links(body, source_url)
    keywords = [
        n.get_text(" ", strip=True)
        for n in body.select(".content-metadata-keywords a.content-metadata--item")
    ]
    for group in body.select(".widget-SolrResourceMetadata .content-metadata-keywords"):
        group["data-paper-fetch-section-kind"] = "front_matter"
        terms = group.select(":scope > a.content-metadata--item")
        for term in terms:
            separator = term.find_next_sibling()
            if separator and separator.name == "span" and separator.string == ",":
                separator.decompose()
            term.decompose()
        label = group.select_one(":scope > .content-metadata-keywords-title")
        if terms and label and label.get_text(strip=True).casefold() == "keywords:":
            label.decompose()
    for group in body.select(".widget-SolrResourceMetadata .content-metadata-subjects"):
        group["data-paper-fetch-section-kind"] = "front_matter"
        title = group.select_one(":scope > .content-metadata-subjects-title")
        if title and title.string and isinstance(title.next_sibling, str):
            if title.next_sibling[:1].isspace():
                title.string.replace_with(title.string.rstrip())
    if keywords:
        merged["keywords"] = list(
            dict.fromkeys([*keywords, *page_metadata.get("keywords", ())])
        )
    for ref in body.select(".ref-list .ref"):
        content = ref.select_one(":scope > .ref-content") or ref
        bib = content.select_one(":scope > .ref-body")
        if bib:
            bib.decompose()
            if label := content.select_one(":scope > .label"):
                label.decompose()
        else:
            content.decompose()
    reconcile_figure_viewers(body)
    _group_flat_sections(body, soup)
    prepare_figures(body, source_url, single_rendition=_royal_rendition)
    _remove_noise_nodes(body, source_url)
    _normalize_silverchair_dom(body)
    prepare_silverchair_tables(body, source_url)

    notes = soup.select_one(".widget-ArticleTopInfo .wi-footnotes")
    if notes is not None and notes.get_text(strip=True):
        notes["data-paper-fetch-source"] = source_selector(notes)
        notes["data-paper-fetch-section-kind"] = "front_matter"
        body.insert(0, notes.extract())
    evidence: list[BodyEvidence] = []
    sections.extend(
        render_source_sections(
            body,
            source_url=source_url,
            evidence=evidence,
        )
    )
    title = str(merged.get("title") or "")
    markdown, payload = source_section_payload(sections, title=title)
    sources = current_sources.get()
    assert sources and sources.registry
    merged.update(attribution)
    return RoyalSocietyHtmlExtraction(
        extracted_authors=authors,
        markdown_text=markdown,
        metadata=merged,
        body_sections=[s for s in sections if s.kind != "abstract"],
        body_evidence=evidence,
        abstract_sections=payload["abstract_sections"],
        extracted_assets=[
            a
            for a in sources.ordered_asset_rows()
            if asset_profile == "all" or a["kind"] != "supplementary"
        ],
        semantic_losses=SemanticLosses(**payload["semantic_losses"]),
    )

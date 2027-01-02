"""Taylor & Francis Online provider-owned Atypon extraction rules."""

from __future__ import annotations

from copy import deepcopy
from typing import Any
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from ..extraction.attachment_ledger import AttachmentEntry, attachment_scope
from ..extraction.html.inline import render_html_inline_node
from ..extraction.html.object_links import prepare_retained_object_links
from ..extraction.html.parsing import choose_parser
from ..extraction.html.signals import HtmlExtractionFailure, detect_html_block
from ..extraction.markdown_render.sections import (
    BodyEvidence,
    mark_source_selectors,
    render_retained_text_from_html,
    render_source_sections,
    source_section_payload,
    source_selector,
)
from ..extraction.rich_text import read_blocks, read_inline, source_ref
from ..extraction.source_ledger import DocumentSources, current_sources
from ..extraction.source_objects import mark_component
from ..models.attribution import (
    AffiliationRecord,
    AuthorNoteRecord,
    AuthorRecord,
    ContributionRecord,
    FundingRecord,
)
from ..models.schema import Section
from ..models.segments import Paragraph
from ..quality.html_availability import (
    assess_html_fulltext_availability,
    require_source_html_fulltext,
)
from ._attribution import (
    append_statement,
    byline_payload,
    cited_article_title,
    published_title,
)
from ._html_authors import (
    meta_jsonld_author_pipeline,
)
from ._html_references import html_citation
from ._reference_doi import reference_doi
from ._tandf_dom import (
    TANDF_DOM_CHROME_SELECTORS,
    _normalize_tandf_reference_controls,
    tandf_before_block_normalization,
)
from ._tandf_page import _hydrate_tandf_figure_originals
from ._tandf_tables import (
    _hydrate_tandf_embedded_tables,
    _tandf_viewer_payload,
    prepare_tables,
)
from .atypon_browser_workflow.attachments import supporting_filename

TANDF_JSONLD_ARTICLE_TYPES = frozenset({"article", "scholarlyarticle"})
# SITE_UI_COPY_REGRESSION_MARKER: Taylor & Francis article chrome selectors are
# owned by the provider cleanup policy and locked by provider fixture tests.
# STRUCTURAL_UI_COPY_HOOK: cleanup applies only inside T&F article HTML.
TANDF_SITE_RULE_OVERRIDES = {
    "candidate_selectors": [
        "#itemFullTextId",
        "#html_fulltext",
        ".hlFld-Fulltext",
        ".articleSection",
        ".article-body",
        ".article-content",
        "article",
    ],
    "remove_selectors": list(TANDF_DOM_CHROME_SELECTORS),
}


_AUTHOR_PIPELINE = meta_jsonld_author_pipeline(TANDF_JSONLD_ARTICLE_TYPES)


def attachment_role(link: Tag, source_url: str) -> tuple[str, str] | None:
    href = str(link.get("href") or "").strip()
    if not href:
        return None
    path = unquote(urlsplit(urljoin(source_url, href)).path)
    if path.casefold() == "/action/downloadsupplement" and (
        link.find_parent(class_=["supplement-box", "supplemental-material-container"])
        or attachment_scope(link)
    ):
        return "attachment", "tandf.supporting"
    return None


def material_fields(entry: AttachmentEntry, asset: dict[str, Any]) -> None:
    """Read the publisher's title and description from this file's original box."""
    if name := supporting_filename(asset["url"]):
        asset["filename_hint"] = name
    link = entry.control
    assert isinstance(link, Tag)
    if box := link.find_parent(class_="supplement-box"):
        if heading := box.find(["h3", "h4"], recursive=False):
            asset["heading"] = render_html_inline_node(heading)
        if caption := box.select_one(":scope > .captionText"):
            asset["caption"] = render_html_inline_node(caption)


def _bind_file_boxes(root: Tag, inputs: DocumentSources) -> None:
    """Use the original file control even after its box moves in the working DOM."""
    assert inputs.registry is not None
    controls = {
        obj.origins[0].source.node_path: obj
        for obj in inputs.registry.objects.values()
        if obj.kind in {"attachment", "source_data"}
    }
    for link in root.select(".supplement-box a[data-paper-fetch-path]"):
        material = controls.get(link["data-paper-fetch-path"])
        if material is None:
            continue
        box = link.find_parent(class_="supplement-box")
        if (
            box
            and link.parent is box
            and (heading := box.find(["h3", "h4"], recursive=False))
        ):
            # The publisher repeats the title in bold after the download control.
            duplicate = link.find_next_sibling()
            if (
                duplicate
                and duplicate.name == "b"
                and not duplicate.find(True)
                and duplicate.get_text(" ", strip=True)
                == heading.get_text(" ", strip=True)
            ):
                duplicate.decompose()
            link.clear()
            for child in list(heading.contents):
                link.append(child.extract())
            heading.replace_with(link.extract())
        inputs.objects.append(
            {"anchor_key": material.source_anchor, "object_id": material.object_id}
        )
        link.name = "div"
        mark_component(link, material.source_anchor, "attachment")


def extract_authors(html_text: str) -> list[str]:
    """Extract T&F authors without scraping visible affiliation/contribution UI."""

    return _AUTHOR_PIPELINE(html_text)


def _references(root: Tag, source_url: str) -> list[dict[str, str | None]]:
    references = []
    for index, node in enumerate(
        root.select(
            "#references-Section1 ul.references.numeric-ordered-list > li, "
            "ul.references.numeric-ordered-list > li:has(.citation_source-journal, .getFTR[data-target]), "
            "#references-Section1 .summation-section > div[id^=FN]"
        ),
        1,
    ):
        candidates = [
            str(n["data-target"]) for n in node.select(".getFTR[data-target]")
        ]
        for anchor in node.select(".extra-links a[href]"):
            query = parse_qs(urlsplit(str(anchor["href"])).query)
            for key in ("refDoi", "doiOfLink"):
                candidates.extend(query.get(key, []))
        raw_identifier = next(
            (value for value in candidates if reference_doi(value, structured=True)),
            None,
        )
        if citation := html_citation(
            [node],
            source_url=source_url,
            identifiers=node,
            raw_identifier=raw_identifier,
            label=f"{index}." if node.name == "li" else None,
            controls=".extra-links",
        ):
            references.append(citation)
            node.decompose()
    return references


def extract_source_markdown(soup, source_url, *, title, metadata, html_text):
    body = soup.select_one(
        ".hlFld-Fulltext, #itemFullTextId, #html_fulltext, .article-body, .article-content, .articleSection"
    )
    if body is None:
        body = soup.select_one(
            "article:has(.hlFld-Abstract), article:has(.NLM_sec), .hlFld-Abstract"
        )
    if body is None:
        block = detect_html_block(
            soup.title.get_text(strip=True) if soup.title else "",
            soup.get_text(" ", strip=True),
            None,
            include_paywall_text=False,
            html_text=html_text,
        )
        if block:
            raise block
        raise HtmlExtractionFailure(
            "article_container_not_found",
            "Taylor & Francis article container is missing.",
        )
    root = body.find_parent("article") or body
    title_spelling = {}
    if heading := soup.select_one("h1 > .NLM_article-title.hlFld-title"):
        for badge in heading.select(".open_science_badges"):
            badge.decompose()
        title = render_retained_text_from_html(heading, source_url=source_url)
        title_spelling = published_title(soup, heading, metadata, formatted=title)
        if root in heading.parents:
            heading.decompose()
    else:
        # The browser title includes the site's article type without the byline header.
        title = cited_article_title(soup) or title
    if "hlFld-Abstract" in (root.get("class") or ()):
        root["data-paper-fetch-section-kind"] = "abstract"
    structure_dom = BeautifulSoup("", choose_parser())
    structure_dom.append(deepcopy(body))
    for node in root.select(
        ".NLM_sec, .hlFld-Abstract, .figureView, figure, .summation-section, .NLM_disp-formula, .NLM_disp-formula-image, .supplemental-material-container, .data-availability"
    ):
        node["data-paper-fetch-source"] = source_selector(node)
    mark_source_selectors(root)
    viewer = _tandf_viewer_payload(soup)
    if _hydrate_tandf_embedded_tables(body, viewer.get("tables", [])):
        prepare_retained_object_links(root, source_url)
    _hydrate_tandf_figure_originals(body, viewer.get("figures", []))
    keywords = [
        a.get_text(" ", strip=True) for a in root.select(".hlFld-KeywordText a.kwd-btn")
    ]
    for widget in root.select(".abstractKeywords .hlFld-KeywordText"):
        widget["data-paper-fetch-section-kind"] = "front_matter"
        widget["data-paper-fetch-source"] = source_selector(widget)
        for keyword in widget.select("a.kwd-btn"):
            owner = keyword.find_parent("ul")
            if owner and (label_id := owner.get("aria-labelledby")):
                label = widget.find(id=label_id, class_="kwd-title")
                if label:
                    label.decompose()
            item = keyword.find_parent("li")
            keyword.decompose()
            if (
                item
                and not item.get_text(strip=True)
                and not item.find(["img", "math"])
            ):
                item.decompose()
    for node in root.select(".NLM_sec"):
        node.name = "section"
    roles = {
        "abstract": ".hlFld-Abstract",
        "front_matter": ".hlFld-Fulltext > .article-relations:has(> ul.related-list[aria-labelledby])",
        "back_matter": "#ack, #coi-statement, #infos-holder, #references-Section1",
        "supplementary": ".supplemental-material-container",
        "data_availability": "#data-availability, .data-availability",
    }
    for kind, selector in roles.items():
        for node in root.select(selector):
            node["data-paper-fetch-section-kind"] = kind
    # This layout separates the body and declarations with its second ad slot.
    zones = body.select(":scope > .pb-dropzone")
    if len(zones) >= 2:
        for section in zones[-1].find_next_siblings("section"):
            heading = section.find(["h2", "h3"], recursive=False)
            if heading and heading.get_text(" ", strip=True).casefold() in {
                "data availability statement",
                "data availability",
            }:
                section["data-paper-fetch-section-kind"] = "data_availability"
            elif heading and heading.get_text(" ", strip=True).casefold() in {
                "supplemental material",
                "supplementary material",
            }:
                section["data-paper-fetch-section-kind"] = "supplementary"
    for notes in root.select("#inline_frontnotes + .summation-section"):
        heading = notes.find_previous_sibling()
        notes["data-paper-fetch-section-kind"] = "back_matter"
        notes.insert(0, heading.extract())
    references = _references(root, source_url)
    for region in root.select("#references-Section1"):
        for listing in region.select("ul.references.numeric-ordered-list"):
            heading = listing.find_previous_sibling()
            if (
                heading
                and heading.name in {"h2", "h3"}
                and heading.get_text(" ", strip=True).casefold() == "references"
            ):
                heading.decompose()
    _normalize_tandf_reference_controls(root, source_url)
    tandf_before_block_normalization(root, source_url)
    inputs = current_sources.get()
    assert inputs is not None and inputs.registry is not None
    _bind_file_boxes(root, inputs)
    prepare_tables(root, source_url)
    for controls in root.select(".tableView .tableDownloadOption"):
        controls.decompose()
    evidence: list[BodyEvidence] = []
    sections = render_source_sections(
        root,
        source_url=source_url,
        evidence=evidence,
    )
    author_sections = []
    authors: list[AuthorRecord] = []
    affiliations = []
    notes = []
    contributions: list[ContributionRecord] = []
    funding: list[FundingRecord] = []
    for statement in root.select("#infos-holder > .funding-statement"):
        append_statement(
            "funding",
            statement,
            source_url=source_url,
            contributions=contributions,
            funding=funding,
        )
    for entry in soup.select(".literatumAuthors .NLM_contrib-group .entryAuthor"):
        name = entry.select_one(":scope > a.author")
        overlay = entry.select_one(":scope > .overlay")
        if name is None or overlay is None:
            continue
        person = AuthorRecord(
            f"author-{len(authors) + 1}",
            name.get_text(" ", strip=True),
            len(authors),
            identifiers=[
                str(a["href"]) for a in overlay.select("a.orcid-author[href]")
            ],
            source_selector=source_selector(entry),
        )
        authors.append(person)
        address = " ".join(
            s.strip()
            for s in overlay.find_all(string=True, recursive=False)
            if s.strip()
        )
        if address:
            key = source_selector(overlay)
            affiliations.append(AffiliationRecord(key, None, address, key))
            person.affiliation_ids.append(key)
        for group in overlay.select(":scope > .corr-sec"):
            if group.select_one(".contrib-roles"):
                append_statement(
                    "contribution",
                    group,
                    source_url=source_url,
                    contributions=contributions,
                    funding=funding,
                    owners=[person],
                )
            elif group.select_one(".corr-email"):
                key = source_selector(group)
                value = group.get_text(" ", strip=True)
                links = [str(a["href"]) for a in group.select("a[href]")]
                notes.append(
                    AuthorNoteRecord(
                        key, "correspondence", [person.author_id], value, links, key
                    )
                )
                person.note_ids.append(key)
                person.corresponding = True
        details = deepcopy(overlay)
        details.name = "div"
        for control in details.select(
            "a.author-extra-info[data-behaviour=scroll], a.orcid-author > img[title='ORCID Icon']"
        ):
            control.decompose()
        for group in details.select(":scope > .corr-sec"):
            group.name = "div"
            for label in group.select(":scope > .heading"):
                label.append(" ")
        for link in details.select(":scope > a.orcid-author"):
            row = soup.new_tag("div")
            row["data-paper-fetch-path"] = source_ref(link, "author").node_path
            link.wrap(row)
        fields = read_blocks(
            details, source_ref(details, "author"), source_url=source_url
        )
        if fields:
            identity = Paragraph(
                source_ref(name, "author"), read_inline(name, source_url=source_url)
            )
            author_sections.append(
                Section(
                    "",
                    2,
                    "front_matter",
                    None,
                    source_selector(entry),
                    segments=(identity, *fields),
                )
            )
    sections[:0] = author_sections
    for translated in reversed(
        soup.select(".literatumPublicationTitle .NLM_trans-title-group[lang] > h1")
    ):
        sections.insert(
            0,
            Section(
                "",
                2,
                "front_matter",
                None,
                source_selector(translated),
                str(translated.parent["lang"]),
                segments=read_blocks(
                    translated, source_ref(translated, "title"), source_url=source_url
                ),
            ),
        )
    markdown, payload = source_section_payload(sections, title=title)
    quality_metadata = dict(metadata or {})
    if payload["abstract_text"]:
        quality_metadata["abstract"] = payload["abstract_text"]
    diagnostics = assess_html_fulltext_availability(
        markdown,
        quality_metadata,
        provider="tandf",
        title=title,
        final_url=source_url,
        html_text=html_text,
        structure_dom=structure_dom,
        container_tag=root.name,
        confirmed_body_sections=evidence,
    )
    assert inputs.registry is not None
    payload["semantic_losses"]["formula_fallback_count"] += sum(
        obj.kind == "formula" for obj in inputs.registry.objects.values()
    )
    payload["semantic_losses"]["formula_missing_count"] = markdown.count(
        "[Formula unavailable]"
    )
    payload.update(
        extracted_authors=extract_authors(html_text),
        attribution={
            **byline_payload(authors, affiliations, notes, contributions, funding),
            **title_spelling,
        },
        references=references,
        keywords=keywords,
        container_scope="article",
        container_selector=source_selector(body),
        container_tag=root.name,
        container_synthetic=False,
        container_text_length=len(root.get_text(" ", strip=True)),
        availability_diagnostics=diagnostics.to_dict(),
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload

"""Taylor & Francis Online provider-owned Atypon extraction rules."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict
from functools import partial
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from ..extraction.html import assets as html_assets
from ..extraction.html.assets.figures import _figure_assets_from_soup_node
from ..extraction.html.assets.supplementary import _supplementary_asset_from_anchor
from ..extraction.html.object_links import prepare_retained_object_links
from ..extraction.html.parsing import choose_parser
from ..extraction.html.signals import HtmlExtractionFailure, detect_html_block
from ..extraction.markdown_render.sections import (
    mark_source_selectors,
    render_retained_text_from_html,
    render_source_sections,
    render_source_table_cell,
    source_section_payload,
    source_selector,
)
from ..formula.validation import capture_formula_diagnostics
from ..models import Section, SemanticLosses, normalize_markdown_text
from ..provider_catalog import host_matches_domain
from ..quality.html_availability import (
    HtmlQualityAssessor,
    require_source_html_fulltext,
)
from ..reason_codes import OFFICIAL_FULL_SIZE_NOT_EXPOSED
from ..utils import normalize_text
from ._html_authors import (
    AuthorExtractionPipeline,
    AuthorStep,
    extract_jsonld_authors,
    extract_meta_authors,
)
from ._html_references import _clean_reference_text, _reference_doi, _reference_year
from ._reference_doi import reference_doi
from ._tandf_dom import TANDF_DOM_CHROME_SELECTORS as TANDF_DOM_CHROME_SELECTORS
from ._tandf_dom import _drop_tandf_formula_previews as _drop_tandf_formula_previews
from ._tandf_dom import (
    _normalize_tandf_reference_controls as _normalize_tandf_reference_controls,
)
from ._tandf_dom import prepare_source_images as prepare_source_images
from ._tandf_dom import refine_selected_container as refine_selected_container
from ._tandf_dom import tandf_asset_body_container as tandf_asset_body_container
from ._tandf_dom import (
    tandf_before_block_normalization as tandf_before_block_normalization,
)
from ._tandf_page import (
    _hydrate_tandf_figure_originals as _hydrate_tandf_figure_originals,
)
from ._tandf_page import prepare_browser_page as prepare_browser_page
from ._tandf_tables import (
    _TANDF_FETCH_TABLE_CSV_BATCH_SCRIPT as _TANDF_FETCH_TABLE_CSV_BATCH_SCRIPT,
)
from ._tandf_tables import (
    _TANDF_INJECT_TABLE_BATCH_SCRIPT as _TANDF_INJECT_TABLE_BATCH_SCRIPT,
)
from ._tandf_tables import _TANDF_MAX_TABLE_CSV_CHARS as _TANDF_MAX_TABLE_CSV_CHARS
from ._tandf_tables import (
    _TANDF_READ_EMBEDDED_TABLES_SCRIPT as _TANDF_READ_EMBEDDED_TABLES_SCRIPT,
)
from ._tandf_tables import _TANDF_TABLE_BATCH_SIZE as _TANDF_TABLE_BATCH_SIZE
from ._tandf_tables import (
    _TANDF_TABLE_DOWNLOAD_SELECTOR as _TANDF_TABLE_DOWNLOAD_SELECTOR,
)
from ._tandf_tables import _apply_tandf_table_batch as _apply_tandf_table_batch
from ._tandf_tables import (
    _collect_tandf_csv_table_entries as _collect_tandf_csv_table_entries,
)
from ._tandf_tables import _fetch_tandf_csv_table_batch as _fetch_tandf_csv_table_batch
from ._tandf_tables import (
    _hydrate_tandf_csv_table_batch as _hydrate_tandf_csv_table_batch,
)
from ._tandf_tables import (
    _hydrate_tandf_embedded_tables as _hydrate_tandf_embedded_tables,
)
from ._tandf_tables import (
    _hydrate_tandf_embedded_tables_from_page as _hydrate_tandf_embedded_tables_from_page,
)
from ._tandf_tables import _tandf_document_root as _tandf_document_root
from ._tandf_tables import _tandf_table_deadline as _tandf_table_deadline
from ._tandf_tables import _tandf_viewer_payload as _tandf_viewer_payload
from .atypon_browser_workflow.formulas import (
    _normalize_display_formula_blocks,
    _normalize_inline_formula_image_nodes,
    _normalize_inline_math_nodes,
)

TANDF_JSONLD_ARTICLE_TYPES = frozenset({"article", "scholarlyarticle"})
# SITE_UI_COPY_REGRESSION_MARKER: Taylor & Francis article chrome selectors are
# owned by the provider cleanup policy and locked by provider fixture tests.
# STRUCTURAL_UI_COPY_HOOK: cleanup applies only inside T&F article HTML.
TANDF_SUPPLEMENTARY_TEXT_TOKENS = (
    "supplementary material",
    "supplemental material",
    "supplementary data",
    "supplemental data",
    "supporting information",
)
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


def _extract_jsonld_authors(html_text: str) -> list[str]:
    return extract_jsonld_authors(
        html_text,
        article_types=TANDF_JSONLD_ARTICLE_TYPES,
    )


_AUTHOR_PIPELINE = AuthorExtractionPipeline(
    AuthorStep(
        "meta",
        partial(extract_meta_authors, keys={"citation_author", "dc.creator"}),
    ),
    AuthorStep("jsonld", _extract_jsonld_authors),
)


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
            query = parse_qs(urlparse(str(anchor["href"])).query)
            for key in ("refDoi", "doiOfLink"):
                candidates.extend(query.get(key, []))
        for tools in node.select(".extra-links"):
            tools.decompose()
        text = _clean_reference_text(
            render_retained_text_from_html(node, source_url=source_url)
        )
        if text:
            doi = _reference_doi(node, include_text=False) or next(
                (
                    value
                    for candidate in candidates
                    if (value := reference_doi(candidate))
                ),
                None,
            )
            references.append(
                dict(
                    label=f"{index}.",
                    raw=text,
                    doi=doi or reference_doi(text),
                    year=_reference_year(node, text),
                )
            )
            node.decompose()
    return references


def _render_source_formulas(root: Tag, losses: SemanticLosses) -> None:
    _normalize_display_formula_blocks(root, losses)
    _normalize_inline_math_nodes(root, losses)
    _normalize_inline_formula_image_nodes(root, losses)
    # Normalized literals retain the publisher wrapper around converted inline
    # math. A table cell must use the literal, including its image fallback.
    for wrapper in root.select(".inline-formula:has([data-paper-fetch-markdown])"):
        if not wrapper.select_one("math, img"):
            wrapper.unwrap()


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
    _mark_tandf_supplementary_sources(root)
    if heading := soup.select_one("h1 > .NLM_article-title.hlFld-title"):
        for badge in heading.select(".open_science_badges"):
            badge.decompose()
        title = render_retained_text_from_html(heading, source_url=source_url)
        if root in heading.parents:
            heading.decompose()
    if "hlFld-Abstract" in (root.get("class") or ()):
        root["data-paper-fetch-section-kind"] = "abstract"
    structure_html = str(body)
    for node in root.select(
        ".NLM_sec, .hlFld-Abstract, .figureView, figure, .summation-section, .NLM_disp-formula, .NLM_disp-formula-image, .supplemental-material-container, .data-availability"
    ):
        node["data-paper-fetch-source"] = source_selector(node)
    mark_source_selectors(root)
    if _hydrate_tandf_embedded_tables(body, soup):
        prepare_retained_object_links(root, source_url)
    # Compare paired captions before citation controls and links are rewritten.
    for table in body.select(".tableView"):
        caption = table.select_one(
            ":scope > table[data-paper-fetch-hydrated-table] > caption"
        )
        external = table.select_one(":scope > .tableCaption .captionText")
        if caption is not None and external is not None:
            copy = caption.select_one(".captionText") or caption
            if render_retained_text_from_html(
                copy, source_url=source_url
            ) == render_retained_text_from_html(external, source_url=source_url) and [
                n["data-rid"] for n in copy.select("[data-rid]")
            ] == [n["data-rid"] for n in external.select("[data-rid]")]:
                copy.decompose()
    _hydrate_tandf_figure_originals(body, soup)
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
    prepare_source_images(root, source_url)
    supplements = _extract_tandf_supplementary_assets(
        "".join(map(str, root.select(".supplemental-material-container"))), source_url
    )
    tandf_before_block_normalization(root)
    assets = _body_assets(root, source_url)
    for table in root.select(".tableView"):
        table["data-paper-fetch-nonprose"] = "1"
        external = table.select_one(":scope > .tableCaption .captionText")
        if external:
            for label in external.select(".captionLabel"):
                label.name = "strong"
    for foot in root.select(".NLM_table-wrap-foot"):
        foot["data-paper-fetch-nonprose"] = "1"
    losses = SemanticLosses()
    _render_source_formulas(root, losses)
    evidence: list[Section] = []
    sections = render_source_sections(
        root,
        source_url=source_url,
        evidence=evidence,
        render_table_cell=render_source_table_cell,
    )
    author_sections = []
    for entry in soup.select(".literatumAuthors .NLM_contrib-group .entryAuthor"):
        name = entry.select_one(":scope > a.author")
        overlay = entry.select_one(":scope > .overlay")
        if name is None or overlay is None:
            continue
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
            link.wrap(soup.new_tag("div"))
        if text := render_retained_text_from_html(details, source_url=source_url):
            author_sections.append(
                Section(
                    "",
                    2,
                    "front_matter",
                    normalize_text(name.get_text(" ", strip=True)) + "\n\n" + text,
                    source_selector(entry),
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
                render_retained_text_from_html(translated, source_url=source_url),
                source_selector(translated),
                str(translated.parent["lang"]),
            ),
        )
    for section in sections:
        section.text = normalize_markdown_text(section.text.replace("\u2063", ""))
    markdown, payload = source_section_payload(sections, title=title)
    quality_metadata = dict(metadata or {})
    if payload["abstract_text"]:
        quality_metadata["abstract"] = payload["abstract_text"]
    diagnostics = HtmlQualityAssessor("tandf").assess(
        markdown,
        quality_metadata,
        title=title,
        final_url=source_url,
        html_text=html_text,
        structure_html_text=structure_html,
        container_tag=root.name,
        confirmed_body_sections=evidence,
    )
    capture_formula_diagnostics(losses, count_fallbacks=True)
    payload.update(
        extracted_authors=extract_authors(html_text),
        extracted_assets=_mark_tandf_accepted_figure_previews(assets) + supplements,
        references=references,
        keywords=keywords,
        container_scope="article",
        container_selector=source_selector(body),
        container_tag=root.name,
        container_synthetic=False,
        container_text_length=len(root.get_text(" ", strip=True)),
        availability_diagnostics=diagnostics.to_dict(),
        semantic_losses=asdict(losses),
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload


def _body_assets(root: Tag, source_url: str) -> list[dict[str, Any]]:
    assets = []
    for figure in root.select("figure"):
        for image in figure.select("img[src]"):
            image["src"] = urljoin(source_url, str(image["src"]))
        for index, asset in enumerate(
            _figure_assets_from_soup_node(figure, root, source_url), 1
        ):
            asset["anchor_key"] = f"{source_selector(figure)}:image-{index}"
            if preview := asset.get("preview_url"):
                asset["source_href"] = preview
            asset["render_state"] = "inline"
            if descriptions := figure.select(".long-desc-content"):
                asset["caption"] = "\n".join(
                    [
                        asset.get("caption", ""),
                        *(
                            render_retained_text_from_html(desc, source_url=source_url)
                            for desc in descriptions
                        ),
                    ]
                ).strip()
            assets.append(asset)
    for formula in root.select(".NLM_disp-formula, .NLM_disp-formula-image"):
        if formula.select_one("img[src]"):
            for asset in html_assets.extract_formula_assets(str(formula), source_url):
                asset["anchor_key"] = source_selector(formula)
                asset["render_state"] = "inline"
                assets.append(asset)
    return assets


def extract_asset_html_scopes(body: Tag, *, source_url: str) -> tuple[str, str]:
    _mark_tandf_supplementary_sources(body)
    for node in body.select(".figureView, .NLM_disp-formula, .NLM_disp-formula-image"):
        node["data-paper-fetch-source"] = source_selector(node)
    prepare_source_images(body, source_url)
    _drop_tandf_formula_previews(body)
    tandf_asset_body_container(body)
    supplementary_html = "\n".join(
        str(n) for n in body.select(".supplemental-material-container")
    )
    for node in list(body.select(".supplemental-material-container")):
        node.decompose()
    return str(body), supplementary_html


def _mark_tandf_supplementary_sources(root: Tag) -> None:
    for anchor in root.select(".supplemental-material-container a[href]"):
        anchor["data-paper-fetch-source"] = source_selector(anchor)


def _extract_tandf_supplementary_assets(
    html_text: str, source_url: str
) -> list[dict[str, str]]:
    soup = BeautifulSoup(html_text, choose_parser())
    assets = []
    for anchor in soup.select("a[href]"):
        if (
            urlparse(str(anchor["href"])).path.casefold()
            != "/action/downloadsupplement"
        ):
            continue
        asset = _supplementary_asset_from_anchor(anchor, source_url)
        if asset is None:
            continue
        asset["anchor_key"] = source_selector(anchor)
        filenames = parse_qs(urlparse(asset["url"]).query).get("file", [])
        if len(filenames) == 1 and normalize_text(filenames[0]):
            asset["filename_hint"] = filenames[0]
        if box := anchor.find_parent(class_="supplement-box"):
            heading = box.find(["h3", "h4"], recursive=False)
            caption = box.select_one(":scope > .captionText")
            if heading:
                asset["heading"] = render_retained_text_from_html(
                    heading, source_url=source_url
                )
            if caption:
                asset["caption"] = render_retained_text_from_html(
                    caption, source_url=source_url
                )
        assets.append(asset)
    return assets


def _mark_tandf_accepted_figure_previews(
    assets: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    marked: list[dict[str, Any]] = []
    for asset in assets:
        item: dict[str, Any] = dict(asset)
        preview_url = normalize_text(item.get("preview_url"))
        parsed = urlparse(preview_url)
        if (
            normalize_text(item.get("kind")).lower() == "figure"
            and host_matches_domain(parsed.hostname, "tandfonline.com")
            and parsed.path.lower().startswith("/cms/asset/")
        ):
            item["preview_accepted"] = "true"
            if not normalize_text(
                str(item.get("full_size_url") or item.get("download_url") or "")
            ):
                item["provenance"] = [OFFICIAL_FULL_SIZE_NOT_EXPOSED]
        marked.append(item)
    return marked


def scoped_asset_extractor(
    body_html_text: str,
    source_url: str,
    *,
    asset_profile,
    supplementary_html_text: str | None = None,
) -> list[dict[str, Any]]:
    root = BeautifulSoup(body_html_text, choose_parser())
    assets = _body_assets(root, source_url)
    if asset_profile == "all" and supplementary_html_text:
        assets.extend(
            _extract_tandf_supplementary_assets(supplementary_html_text, source_url)
        )
    return _mark_tandf_accepted_figure_previews(assets)

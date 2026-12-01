"""Royal Society Publishing HTML extraction helpers."""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import Any
from urllib.parse import quote, urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from ..extraction.html._metadata import (
    merge_html_metadata,
    parse_html_metadata,
    raw_html_meta_values,
)
from ..extraction.html.assets import extract_scoped_html_assets
from ..extraction.html.assets.silverchair import (
    promote_silverchair_srcset_originals,
    silverchair_download_image_url,
    supplementary_file_controls,
)
from ..extraction.html.object_links import prepare_retained_object_links
from ..extraction.html.parsing import choose_parser
from ..extraction.markdown_render.formulas import (
    normalize_tex_formula_text,
    render_html_formula_container,
    render_html_mathml_node,
    render_inline_latex_markdown,
)
from ..formula.convert import normalize_latex
from ..formula.validation import capture_formula_diagnostics, formula_document
from ..models import AssetProfile, Section, SemanticLosses
from ..publisher_identity import extract_doi, normalize_doi
from ..utils import normalize_text
from ._html_references import _reference_doi
from ._html_section_markdown import (
    mark_source_selectors,
    render_clean_text_from_html,
    render_retained_text_from_html,
    render_source_sections,
    render_source_table_cell,
    source_section_payload,
    source_selector,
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
    ".widget-SolrResourceMetadata .content-metadata-keywords",
    ".widget-SolrResourceMetadata .content-metadata-subjects",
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
ROYAL_SOCIETY_SUPPLEMENTARY_TEXT_TOKENS = (
    "supplementary data",
    "supplementary material",
)
_REFERENCE_FIELD_PATTERN = re.compile(r"\s*([^=;]+)\s*=\s*([^;]*)")
_ROYAL_FIGURE_BASENAME_RE = re.compile(
    r"^(?:m_)?([a-z0-9._-]+f\d+[a-z]?)(?:\.[a-z0-9]+)?$",
    flags=re.IGNORECASE,
)


@dataclass(frozen=True)
class RoyalSocietyHtmlExtraction:
    html_text: str
    markdown_text: str
    metadata: dict[str, Any]
    abstract_sections: list[dict[str, Any]]
    body_sections: list[Section]
    body_evidence: list[Section]
    section_hints: list[dict[str, Any]]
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


def _first_article_body(soup: BeautifulSoup) -> Tag | None:
    for selector in ARTICLE_BODY_SELECTORS:
        node = soup.select_one(selector)
        if isinstance(node, Tag):
            return node
    return None


def _remove_noise_nodes(container: Tag) -> None:
    for node in container.select(", ".join(ROYAL_SOCIETY_EXTRACTION_CLEANUP_SELECTORS)):
        if node.parent is not None:
            node.decompose()
    for wrap in container.select(".table-wrap"):
        if wrap.select_one(":scope > .table-overflow table") is not None:
            for copy_node in wrap.select(
                ":scope > .table-modal > table[aria-hidden=true]"
            ):
                copy_node.decompose()
    for anchor in container.select('a[href="javascript:;"], a[href="javascript:"]'):
        anchor.unwrap()


def _normalize_silverchair_dom(container: Tag) -> None:
    for paragraph in list(container.select("div.block-child-p")):
        if (
            isinstance(paragraph, Tag)
            and paragraph.find(["ul", "ol", "div", "table"]) is None
        ):
            paragraph.name = "p"

    _normalize_table_captions(container)

    for formula_wrap in list(container.select(".formula-wrap")):
        if not isinstance(formula_wrap, Tag):
            continue
        if _replace_display_formula(formula_wrap, formula_wrap.select_one(".label")):
            continue

    for formula in list(container.select(".disp-formula")):
        if isinstance(formula, Tag):
            _replace_display_formula(formula, None)

    for formula in list(container.select(".inline-formula")):
        if not isinstance(formula, Tag):
            continue
        rendered = render_html_formula_container(formula).strip()
        text = rendered or normalize_text(formula.get_text(" ", strip=True))
        if text:
            formula.name = "span"
            formula.clear()
            formula["data-paper-fetch-markdown"] = "1"
            formula.string = text

    for math_node in list(container.find_all("math")):
        if not isinstance(math_node, Tag):
            continue
        rendered = render_html_mathml_node(math_node).strip()
        if rendered:
            math_node.name = "span"
            math_node.clear()
            math_node["data-paper-fetch-markdown"] = "1"
            math_node.string = rendered


def _normalize_table_captions(container: Tag) -> None:
    for table_wrap in list(container.select(".table-wrap")):
        if not isinstance(table_wrap, Tag):
            continue
        if table_wrap.select_one(".paper-fetch-table-title") is not None:
            continue
        title_node = table_wrap.select_one(".table-wrap-title")
        label = (
            render_clean_text_from_html(title_node.select_one(".label"))
            if isinstance(title_node, Tag)
            else ""
        )
        caption = (
            render_clean_text_from_html(title_node.select_one(".caption"))
            if isinstance(title_node, Tag)
            else ""
        )
        text = normalize_text(": ".join(item for item in (label, caption) if item))
        if not text:
            continue
        caption_node = Tag(
            name="p",
            attrs={
                "class": "paper-fetch-table-title",
                "data-paper-fetch-markdown": "1",
            },
        )
        caption_node.string = text
        if isinstance(title_node, Tag):
            if title_node.get("id"):
                caption_node["id"] = title_node["id"]
            title_node.replace_with(caption_node)
        else:
            table_wrap.insert(0, caption_node)


def _replace_display_formula(node: Tag, label_node: Tag | None) -> bool:
    formula_node = node.select_one(".disp-formula")
    formula = formula_node if isinstance(formula_node, Tag) else node
    math_text = render_html_formula_container(formula).strip()
    math_node = formula.select_one(".math")
    if not math_text and isinstance(math_node, Tag):
        math_text = normalize_tex_formula_text(math_node.get_text("", strip=False))
    if not math_text:
        return False
    label = _node_text(label_node)
    prefix = f"Equation {label}: " if label else "Equation: "
    node.name = "p"
    node.clear()
    node["data-paper-fetch-markdown"] = "1"
    node.string = f"{prefix}{_inline_formula_markdown(math_text)}"
    return True


def _inline_formula_markdown(markdown_text: str) -> str:
    return render_inline_latex_markdown(normalize_latex(markdown_text))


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
    fields: dict[str, list[str]] = {}
    for match in _REFERENCE_FIELD_PATTERN.finditer(value):
        key = normalize_text(match.group(1)).lower()
        field_value = normalize_text(match.group(2))
        if key and field_value:
            fields.setdefault(key, []).append(field_value)
    if not fields:
        raw = normalize_text(value)
        return {"raw": raw} if raw else None

    title = (fields.get("citation_title") or fields.get("title") or [""])[0]
    journal = (fields.get("citation_journal_title") or fields.get("journal") or [""])[0]
    year = (fields.get("citation_year") or fields.get("year") or [""])[0]
    doi = normalize_doi(
        (fields.get("citation_doi") or fields.get("doi") or [""])[0]
    ) or extract_doi(value)
    authors = fields.get("citation_author") or fields.get("author") or []
    parts: list[str] = []
    if authors:
        parts.append(", ".join(authors))
    if title:
        parts.append(title)
    if journal:
        parts.append(journal)
    if year:
        parts.append(year)
    if doi:
        parts.append(f"doi:{doi}")
    raw = ". ".join(part for part in parts if part)
    if not raw:
        raw = normalize_text(value)
    if not raw:
        return None
    return {
        "raw": raw,
        "title": title or None,
        "year": year or None,
        "doi": doi or None,
    }


def _number_reference(reference: Mapping[str, Any], index: int | str) -> dict[str, Any]:
    numbered = dict(reference)
    raw = normalize_text(str(numbered.get("raw") or ""))
    numbered["raw"] = f"{index}. {raw}" if raw else ""
    return numbered


def citation_references_from_metadata(
    metadata: Mapping[str, Any],
) -> list[dict[str, Any]]:
    references: list[dict[str, Any]] = []
    for value in raw_html_meta_values(metadata, "citation_reference"):
        reference = _parse_citation_reference(value)
        if reference is None:
            continue
        references.append(_number_reference(reference, len(references) + 1))
    return references


def _parse_html_reference_node(node: Tag, source_url: str) -> dict[str, Any] | None:
    cloned = copy.deepcopy(node)
    ref = cloned.select_one(".ref") or cloned
    for selector in (
        ":scope > .label",
        ".ref-content > .label",
        ".citation-links",
        ".ref-links",
        ".cit-extra",
    ):
        for item in list(ref.select(selector)):
            item.decompose()

    # The published citation uses CSS inline fields in divs. Keep its source
    # punctuation (including adjacent page ranges) and the retained links.
    for field in ref.select(".citation div, div.citation"):
        field.name = "span"
    raw = " ".join(render_retained_text_from_html(ref, source_url=source_url).split())
    if not raw:
        return None
    title_node = ref.select_one(".article-title, .source")
    year_node = ref.select_one(".year")

    doi = _reference_doi(node) or extract_doi(ref.get_text(" ", strip=True))
    return {
        "raw": raw,
        "title": _node_text(title_node) or None,
        "year": _node_text(year_node) or None,
        "doi": doi or None,
    }


def html_references_from_ref_list_soup(
    soup: Tag, source_url: str
) -> list[dict[str, Any]]:
    references: list[dict[str, Any]] = []
    for node in soup.select(".ref-list .ref"):
        if not isinstance(node, Tag):
            continue
        content = node.select_one(":scope > .ref-content") or node
        label = content.select_one(":scope > .label")
        owner = content.select_one(":scope > .ref-body") or content
        reference = _parse_html_reference_node(owner, source_url)
        if reference is not None:
            references.append(
                _number_reference(
                    reference,
                    label.get_text(strip=True).rstrip(".")
                    if label
                    else len(references) + 1,
                )
            )
    return references


def _merge_metadata_with_parsed_html(
    base_metadata: Mapping[str, Any] | None,
    html_metadata: Mapping[str, Any],
    *,
    references: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    merged = merge_html_metadata(base_metadata, html_metadata)
    html_title = normalize_text(str(html_metadata.get("title") or ""))
    current_title = normalize_text(str(merged.get("title") or ""))
    doi_value = normalize_doi(str(merged.get("doi") or html_metadata.get("doi") or ""))
    if html_title and doi_value and normalize_doi(current_title) == doi_value:
        merged["title"] = html_title
    if not references and merged.get("references"):
        return dict(merged)
    references = references or citation_references_from_metadata(merged)
    if references:
        merged_payload: dict[str, Any] = dict(merged)
        merged_payload["references"] = references
        return merged_payload
    return dict(merged)


def extract_authors(html_text: str) -> list[str]:
    metadata = parse_html_metadata(html_text, "")
    return list(metadata.get("authors") or [])


def _node_text(node: Tag | None) -> str:
    if not isinstance(node, Tag):
        return ""
    return normalize_text(node.get_text(" ", strip=True))


def _figure_page_url(node: Tag, source_url: str) -> str:
    for anchor in node.find_all("a", href=True):
        href = normalize_text(str(anchor.get("href") or ""))
        if not href or href.startswith("#"):
            continue
        absolute = urljoin(source_url, href)
        if "/view-large/figure/" in absolute.lower():
            return absolute
    return ""


def _figure_preview_url(node: Tag, source_url: str) -> str:
    image = node.find("img")
    if isinstance(image, Tag):
        for attr in ("data-src", "src", "data-original", "data-lazy-src"):
            candidate = normalize_text(str(image.get(attr) or ""))
            if candidate:
                return urljoin(source_url, candidate)
    return ""


def _royal_figure_basename(value: str) -> str:
    basename = urlparse(value).path.rsplit("/", 1)[-1]
    match = _ROYAL_FIGURE_BASENAME_RE.match(basename)
    return match.group(1).lower() if match is not None else ""


def _figure_asset(node: Tag, source_url: str) -> dict[str, str] | None:
    label = _node_text(node.select_one(".fig-label")) or "Figure"
    label = label.rstrip(".")

    caption_node = node.select_one(".fig-caption")
    caption = (
        render_clean_text_from_html(caption_node) if caption_node is not None else ""
    )
    if not caption:
        image = node.find("img")
        if isinstance(image, Tag):
            caption = normalize_text(str(image.get("alt") or ""))
    figure_page_url = _figure_page_url(node, source_url)
    preview_url = _figure_preview_url(node, source_url)
    expected_figure_basename = _royal_figure_basename(figure_page_url or preview_url)
    full_size_url = silverchair_download_image_url(
        node,
        source_url,
        expected_image_basename=expected_figure_basename,
    )
    primary_url = full_size_url or preview_url
    if not caption and not (primary_url or figure_page_url):
        return None
    asset: dict[str, str] = {
        "kind": "figure",
        "heading": label or "Figure",
        "caption": caption,
        "section": "body",
        "render_state": "inline",
    }
    if primary_url:
        asset["url"] = primary_url
    if full_size_url:
        asset["full_size_url"] = full_size_url
    if figure_page_url:
        asset["figure_page_url"] = figure_page_url
    if preview_url:
        asset["preview_url"] = preview_url
    dom_id = normalize_text(str(node.get("data-id") or node.get("id") or ""))
    if dom_id:
        asset["dom_id"] = dom_id
    asset["anchor_key"] = dom_id or source_selector(node)
    return asset


def _prepare_figures(body: Tag, source_url: str) -> list[dict[str, Any]]:
    assets: list[dict[str, Any]] = []
    dialogs = {
        str(n.get("content-id") or n["id"]): n
        for n in body.select(".fig-modal[id], .fig-modal[content-id]")
    }
    for node in body.select(".fig-section"):
        dialog = dialogs.get(str(node.get("data-id")))
        if dialog is not None:
            # A dialog has the same object ID as its visible rendition. Keep
            # a caption or image when the dialog is its only representation.
            for selector in (".fig-caption", ".graphic-wrap"):
                displayed = node.select_one(selector)
                if displayed is None and (component := dialog.select_one(selector)):
                    (node.find("figure") or node).append(component.extract())
            dialog.decompose()
        asset = _figure_asset(node, source_url)
        if not asset:
            continue
        assets.append(asset)
        image = node.select_one(".graphic-wrap img") or node.find("img")
        if image and asset.get("url"):
            asset["source_href"] = asset["url"]
            image["src"] = asset["url"]
            image["alt"] = asset["heading"]
            image["data-paper-fetch-inline-src"] = asset["url"]
            image["data-paper-fetch-inline-alt"] = asset["heading"]
            if image.parent.name == "a":
                image.parent.unwrap()
        if node.find("figure") is None:
            node.name = "figure"
        label = node.select_one(".fig-label")
        caption = node.select_one(".fig-caption")
        if label is not None and caption is not None:
            label.extract()
            label.name = "strong"
            label.string = asset["heading"] + "."
            caption.insert(0, " ")
            caption.insert(0, label)
            caption.name = "figcaption"
        node["data-paper-fetch-nonprose"] = "1"
    return assets


def _group_flat_sections(body: Tag, soup: BeautifulSoup) -> None:
    for heading in body.select(
        ".abstract-title, .backsection-title, .backacknowledgements-title, "
        ".backfootnotegroup-title, .backreferences-title, .supplementary-data-section-title"
    ):
        if heading.name not in {"h2", "h3", "h4", "h5", "h6"}:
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
        if "abstract-title" in classes:
            role = "abstract"
        elif "supplementary-data-section-title" in classes:
            role = "supplementary"
        elif (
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
        if "backreferences-title" in classes:
            heading.decompose()
    for abstract in body.select("section.abstract, [role=doc-abstract]"):
        abstract["data-paper-fetch-section-kind"] = "abstract"


@formula_document(new_document=True)
def extract_markdown(
    html_text: str,
    source_url: str,
    *,
    metadata: Mapping[str, Any] | None = None,
    asset_profile: AssetProfile = "body",
) -> RoyalSocietyHtmlExtraction:
    soup = BeautifulSoup(html_text, choose_parser())
    body = _first_article_body(soup)
    merged = _merge_metadata_with_parsed_html(
        metadata,
        parse_html_metadata(html_text, source_url),
        references=html_references_from_ref_list_soup(body, source_url) if body else [],
    )
    if body is None:
        return RoyalSocietyHtmlExtraction("", "", merged, [], [], [], [], [])
    mark_source_selectors(body)
    file_controls = body.select(".widget-ArticleDataSupplements .dataSuppLink a[href]")
    files = []
    for link in file_controls if asset_profile == "all" else ():
        href = str(link["href"])
        if href.startswith("#") or urlparse(href).scheme.lower() not in {
            "",
            "http",
            "https",
        }:
            continue
        files.append(
            {
                "kind": "supplementary",
                "section": "supplementary",
                "heading": link.get_text(" ", strip=True),
                "caption": "",
                "url": urljoin(source_url, href),
                "source_href": href,
                "source_page_url": source_url,
                "anchor_key": source_selector(link),
            }
        )
    prepare_retained_object_links(soup, source_url)
    _resolve_section_links(body, source_url)
    keywords = [
        n.get_text(" ", strip=True)
        for n in body.select(".content-metadata-keywords a.content-metadata--item")
    ]
    if keywords:
        merged["keywords"] = keywords
    for ref in body.select(".ref-list .ref"):
        content = ref.select_one(":scope > .ref-content") or ref
        bib = content.select_one(":scope > .ref-body")
        if bib:
            bib.decompose()
            if label := content.select_one(":scope > .label"):
                label.decompose()
        else:
            content.decompose()
    figures = _prepare_figures(body, source_url)
    _remove_noise_nodes(body)
    _normalize_silverchair_dom(body)
    _group_flat_sections(body, soup)

    notes = soup.select_one(".widget-ArticleTopInfo .wi-footnotes")
    if notes is not None and notes.get_text(strip=True):
        notes["data-paper-fetch-source"] = source_selector(notes)
        notes["data-paper-fetch-section-kind"] = "front_matter"
        body.insert(0, notes.extract())
    evidence: list[Section] = []
    sections = render_source_sections(
        body,
        source_url=source_url,
        evidence=evidence,
        render_table_cell=render_source_table_cell,
    )
    title = str(merged.get("title") or "")
    markdown, payload = source_section_payload(sections, title=title)
    asset_body = copy.deepcopy(body)
    for figure in asset_body.select(".fig-section"):
        # The source object already owns its renditions. Keep caption contents
        # available for the generic formula extractor without re-listing it.
        for caption in figure.select("figcaption, .fig-caption"):
            caption.name = "div"
            caption.attrs.pop("class", None)
            figure.insert_before(caption.extract())
        figure.decompose()
    other_assets = extract_scoped_html_assets(
        promote_silverchair_srcset_originals(str(asset_body)),
        source_url,
        asset_profile=asset_profile,
        supplementary_html_text=""
        if file_controls
        else supplementary_file_controls(html_text),
        noise_profile="royalsocietypublishing",
    )
    losses = SemanticLosses()
    capture_formula_diagnostics(losses, count_fallbacks=True)
    return RoyalSocietyHtmlExtraction(
        html_text=str(body),
        markdown_text=markdown,
        metadata=merged,
        body_sections=[s for s in sections if s.kind != "abstract"],
        body_evidence=evidence,
        abstract_sections=payload["abstract_sections"],
        section_hints=payload["section_hints"],
        extracted_assets=[*figures, *other_assets, *files],
        semantic_losses=losses,
    )

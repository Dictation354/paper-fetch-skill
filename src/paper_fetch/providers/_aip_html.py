"""AIP Publishing structured article extraction."""

from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import asdict
from functools import partial
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from ..extraction.html.assets.figures import _figure_assets_from_soup_node
from ..extraction.html.assets.formulas import extract_formula_assets
from ..extraction.html.assets.silverchair import promote_silverchair_srcset_originals
from ..extraction.html.parsing import choose_parser
from ..extraction.html.signals import HtmlExtractionFailure, detect_html_block
from ..formula.validation import capture_formula_diagnostics
from ..models import Section, SemanticLosses
from ..models.markdown import normalize_markdown_text
from ..publisher_identity import DOI_CORE_PATTERN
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
from ._html_references import (
    _clean_reference_text,
    _reference_doi,
    _reference_label,
    _reference_year,
)
from ._html_section_markdown import (
    mark_source_selectors,
    render_retained_text_from_html,
    render_source_sections,
    render_source_table_cell,
    source_section_payload,
    source_selector,
)
from ._silverchair_authors import author_card_sections
from ._silverchair_figures import reconcile_figure_viewers
from ._silverchair_tables import reconcile_table_viewers
from .atypon_browser_workflow.asset_scopes import extract_supplementary_assets
from .atypon_browser_workflow.formulas import (
    _normalize_display_formula_blocks,
    _normalize_inline_formula_image_nodes,
    _normalize_inline_math_nodes,
)

AIP_JSONLD_ARTICLE_TYPES = frozenset({"article", "scholarlyarticle"})
AIP_REFERENCE_META_SPLIT = re.compile(r"\s*;\s*")
AIP_REFERENCE_FIELD_RE = re.compile(r"citation_([a-z_]+)=([^;]+)")
AIP_REFERENCE_DOI_RE = re.compile(DOI_CORE_PATTERN, flags=re.IGNORECASE)
AIP_REFERENCE_YEAR_RE = re.compile(r"\b((?:18|19|20)\d{2})\b")

# SITE_UI_COPY_REGRESSION_MARKER: AIP article tools and Silverchair action controls.
# STRUCTURAL_UI_COPY_HOOK: controls are removed only inside an identified AIP article.
AIP_CONTROLS = (
    "#sr-fig-viewer-action, #sr-table-viewer-action, .article-metrics, .article-tools, "
    ".articleTool, .article-toolbar, .article-nav, .articleNav, .article-navigation, "
    ".citationTools, .download-citation, .relatedContent, .recommendations, .rightsLink, "
    ".share-tools, .toc-widget, .widget-ArticleFulltext .pdf-notice, .widget-FirstPagePreview, "
    "#articlefulltext_figshare > iframe, #articlefulltext_figshare figshare-widget, "
    ".permissionstatement-section-wrapper > .copyright, .permissionstatement-section-wrapper > .license, "
    ".fig-orig > a.fig-view-orig, .fig-orig > a.download-slide, .fig-modal > .close-reveal-modal, "
    ".table-wrap > .graphic-wrap > a.fig-view-orig"
)
ARTICLE_ROOTS = ".article-body, .widget-ArticleFulltext, #itemFullTextId, #html_fulltext, .hlFld-Fulltext, .article-fulltext, .article-content"


def _extract_jsonld_authors(html_text: str) -> list[str]:
    return extract_jsonld_authors(
        html_text,
        article_types=AIP_JSONLD_ARTICLE_TYPES,
    )


_AUTHOR_PIPELINE = AuthorExtractionPipeline(
    AuthorStep(
        "meta",
        partial(extract_meta_authors, keys={"citation_author", "dc.creator"}),
    ),
    AuthorStep("jsonld", _extract_jsonld_authors),
)


def extract_authors(html_text: str) -> list[str]:
    return _AUTHOR_PIPELINE(html_text)


def _meta_content_values(html_text: str, name: str) -> list[str]:
    soup = BeautifulSoup(html_text, choose_parser())
    values: list[str] = []
    for node in soup.find_all("meta"):
        if not isinstance(node, Tag):
            continue
        node_name = normalize_text(str(node.get("name") or "")).lower()
        if node_name != name:
            continue
        content = normalize_text(str(node.get("content") or ""))
        if content:
            values.append(content)
    return values


def _reference_from_citation_meta(
    value: str, *, index: int
) -> dict[str, str | None] | None:
    fields: dict[str, list[str]] = {}
    for part in AIP_REFERENCE_META_SPLIT.split(value):
        match = AIP_REFERENCE_FIELD_RE.match(part.strip())
        if match is None:
            continue
        key = match.group(1)
        fields.setdefault(key, []).append(normalize_text(match.group(2)))
    if not fields:
        return None

    authors = fields.get("author") or []
    journal = fields.get("journal_title") or fields.get("title") or []
    year_values = fields.get("year") or []
    volume_values = fields.get("volume") or []
    page_values = fields.get("pages") or []
    doi_values = fields.get("doi") or []
    year = year_values[0] if year_values else None
    volume = volume_values[0] if volume_values else None
    pages = page_values[0] if page_values else None
    doi = doi_values[0] if doi_values else None
    raw_parts = [", ".join(authors), *(journal[:1]), year, volume, pages]
    raw = normalize_text(
        ", ".join(str(part) for part in raw_parts if part and normalize_text(part))
    )
    if not raw:
        raw = normalize_text(value)
    if doi is None:
        doi_match = AIP_REFERENCE_DOI_RE.search(value)
        doi = normalize_text(doi_match.group(0)) if doi_match else None
    if year is None:
        year_match = AIP_REFERENCE_YEAR_RE.search(value)
        year = year_match.group(1) if year_match else None
    return {
        "label": f"{index}.",
        "raw": raw,
        "doi": doi,
        "year": year,
    }


def _remove_controls(root: Tag, selector: str) -> None:
    for node in root.select(selector):
        if node.parent is not None:
            node.decompose()


def _remove_viewer_copies(root: Tag, source_url: str) -> None:
    reconcile_figure_viewers(root)
    reconcile_table_viewers(root, source_url)


def _extract_references(root: Tag, html_text: str, source_url: str):
    references: list[dict[str, str | None]] = []
    for item in root.select(".ref-list .ref, ol.references > li"):
        citation = item.select_one(".mixed-citation, .citation, .ref-body") or item
        doi = _reference_doi(citation)
        _remove_controls(citation, ".citation-links, .refLink-parent")
        label = _reference_label(item, fallback_index=len(references) + 1)
        year = citation.select_one(".year")
        title = citation.select_one(".article-title")
        for link_field in citation.select(".pub-id-doi"):
            link_field.insert_before(" ")
        for field in citation.select("div"):
            field.name = "span"
        raw = _clean_reference_text(
            render_retained_text_from_html(citation, source_url=source_url)
        )
        if raw:
            references.append(
                dict(
                    raw=raw,
                    label=label,
                    doi=doi,
                    year=year.get_text(strip=True)
                    if year
                    else _reference_year(citation, raw),
                    title=title.get_text(" ", strip=True) if title else None,
                )
            )
        _remove_controls(item, ":scope > .ref-content > .label, :scope > .label")
        citation.decompose()
    if references:
        return references
    return [
        ref
        for i, value in enumerate(
            _meta_content_values(html_text, "citation_reference"), 1
        )
        if (ref := _reference_from_citation_meta(value, index=i)) is not None
    ]


def _retain_figshare_records(body: Tag) -> None:
    """Keep the exposed file and item links before discarding the embedded UI."""
    for viewer in body.select("#articlefulltext_figshare figshare-widget"):
        nav = viewer.select_one('nav[aria-label="Figshare"]')
        if nav is None:
            continue
        title = viewer.select_one(
            "header p.frontend-filesViewer-inlineMode-header-module__title--WcAab"
        )
        filename = viewer.select_one(
            "header span.frontend-filesViewer-inlineMode-header-module__fileName--l1HGx"
        )
        item = nav.select_one('a[aria-label="Open in figshare"][href]')
        download = nav.select_one('a[aria-label="Download"][href]')
        if not (title or filename or item or download):
            continue
        region = Tag(
            name="section",
            attrs={
                "data-paper-fetch-section-kind": "supplementary",
                "data-paper-fetch-source": source_selector(viewer),
            },
        )
        if item:
            item.extract()
            item.string = title.get_text(" ", strip=True) if title else "Figshare"
            region.append(item)
        elif title:
            region.append(title.extract())
        if download or filename:
            record = Tag(name="p")
            if download:
                download.extract()
                download.string = (
                    filename.get_text(" ", strip=True)
                    if filename
                    else "Supplemental file"
                )
                record.append(download)
            else:
                record.append(filename.extract())
            region.append(record)
        viewer.replace_with(region)


def _mark_article_regions(root: Tag) -> None:
    for wrapper in root.select(".widget-items > .paywall.js-paywall"):
        wrapper.unwrap()
    # AIP publishes the supplement notice as an ordinary numbered section.
    # Match its ownership link to the article's supplement or Figshare collection.
    for region in root.select(".article-section-wrapper[data-section-parent-id]"):
        heading = root.find("h2", id=region["data-section-parent-id"])
        if not heading or not heading.css.match(
            'h2.section-title[data-section-title="SUPPLEMENTARY MATERIAL" i]'
        ):
            continue
        targets = region.select("a[href]")
        if region.select_one(
            'a.supplementary-material-link[data-open="all-supplement-materials-popup"]'
        ) or any(
            re.fullmatch(
                r"https?://doi\.org/10\.60893/figshare\.[a-z]+\.c\.\d+/?",
                str(link["href"]),
                re.I,
            )
            for link in targets
        ):
            heading["data-paper-fetch-section-kind"] = "supplementary"
    for heading in root.select(
        'h2[data-paper-fetch-section-kind="supplementary"], '
        "h2.backsection-title, h2.backacknowledgements-title, h2.dataavailabilitystatement-title, h2.backreferences-title"
    ):
        role = (
            "data_availability"
            if heading.css.match(".dataavailabilitystatement-title")
            else "back_matter"
        )
        if heading.get("data-paper-fetch-section-kind") == "supplementary":
            del heading["data-paper-fetch-section-kind"]
            role = "supplementary"
        siblings = []
        for node in heading.next_siblings:
            if isinstance(node, Tag) and (
                node.name in {"h1", "h2"}
                or node.css.match(".widget-ArticleDataSupplements")
            ):
                break
            siblings.append(node)
        wrapper = Tag(
            name="section",
            attrs={
                "data-paper-fetch-section-kind": role,
                "data-paper-fetch-source": source_selector(heading),
            },
        )
        heading.wrap(wrapper)
        for node in siblings:
            wrapper.append(node.extract())
        if heading.css.match(".backreferences-title") and wrapper.select_one(
            ".ref-list"
        ):
            heading.decompose()
    for abstract in root.select(
        "section.abstract, [role=doc-abstract], .abstractInFull"
    ):
        abstract["data-paper-fetch-section-kind"] = "abstract"
        if abstract.find(["h2", "h3", "h4"]) is None:
            heading = Tag(
                name="h2", attrs={"data-paper-fetch-source": source_selector(abstract)}
            )
            heading.string = "Abstract"
            abstract.insert(0, heading)
    for zone in root.select(".widget-ArticleDataSupplements"):
        zone["data-paper-fetch-section-kind"] = "supplementary"


def extract_asset_html_scopes(root: Tag, *, source_url: str) -> tuple[str, str]:
    _remove_viewer_copies(root, source_url)
    supplements = [
        str(n) for n in root.select(".widget-ArticleDataSupplements .dataSuppLink")
    ]
    _remove_controls(
        root,
        ".widget-ArticleDataSupplements, #articlefulltext_figshare figshare-widget",
    )
    return str(root), "\n".join(supplements)


def scoped_asset_extractor(
    body_html_text: str, source_url: str, *, asset_profile, supplementary_html_text=None
):
    if asset_profile == "none":
        return []
    if supplementary_html_text is None:
        page = BeautifulSoup(body_html_text, choose_parser())
        if root := page.select_one(".article-body") or page.select_one(ARTICLE_ROOTS):
            body_html_text, supplementary_html_text = extract_asset_html_scopes(
                root, source_url=source_url
            )
    soup = BeautifulSoup(
        promote_silverchair_srcset_originals(body_html_text), choose_parser()
    )
    assets = []
    for owner in soup.select(".fig-section, .fig-modal, figure"):
        if owner.name == "figure" and owner.find_parent(
            class_=["fig-section", "fig-modal"]
        ):
            continue
        for fields in _figure_assets_from_soup_node(owner, soup, source_url):
            asset: dict[str, Any] = dict(fields)
            ordinal = int(asset.get("asset_order", 0))
            identity = (
                owner.get("data-id")
                or owner.get("content-id")
                or source_selector(owner)
            )
            asset["anchor_key"] = f"{identity}:image-{ordinal + 1}"
            asset["render_state"] = "inline"
            if asset.get("preview_url"):
                asset["source_href"] = asset["preview_url"]
            if not asset.get("full_size_url") and not asset.get("download_url"):
                asset["provenance"] = [OFFICIAL_FULL_SIZE_NOT_EXPOSED]
            assets.append(asset)
    assets.extend(extract_formula_assets(str(soup), source_url))
    if asset_profile == "all":
        supplements = BeautifulSoup(
            supplementary_html_text
            if supplementary_html_text is not None
            else body_html_text,
            choose_parser(),
        )
        for anchor in supplements.select("a[href]"):
            for asset in extract_supplementary_assets(str(anchor), source_url):
                asset["anchor_key"] = source_selector(anchor)
                parsed = urlparse(asset["url"])
                if parsed.hostname == "pubs.aip.org" and re.search(
                    r"/article-supplement/.+/zip/", parsed.path
                ):
                    filename = parsed.path.rstrip("/").rsplit("/", 1)[-1]
                    asset["filename_hint"] = (
                        filename
                        if filename.lower().endswith(".zip")
                        else f"{filename}.zip"
                    )
                assets.append(asset)
    return assets


def extract_source_markdown(soup, source_url, *, title, metadata, html_text):
    body = (
        soup.select_one(".article-body")
        or soup.select_one(ARTICLE_ROOTS)
        or soup.select_one("article:not(figshare-widget article)")
    )
    if body is None:
        block = detect_html_block(
            soup.title.get_text(strip=True) if soup.title else "",
            soup.get_text(" ", strip=True),
            None,
            html_text=html_text,
        )
        if block:
            raise block
        raise HtmlExtractionFailure(
            "article_container_not_found", "AIP article container is missing."
        )
    mark_source_selectors(body)
    if h1 := soup.select_one(
        ".widget-ArticleTopInfo .wi-article-title"
    ) or body.select_one(":scope > h1"):
        _remove_controls(
            h1,
            "img.custom-icon-img, [data-resource-id-access] > .js-access-icon-placeholder",
        )
        title = render_retained_text_from_html(h1, source_url=source_url)
        if body in h1.parents:
            h1.decompose()
    sections = author_card_sections(soup, source_url)
    if top := body.find_parent(class_="content-inner-wrap"):
        for note in top.select(":scope > .widget-ArticleTopInfo .wi-footnotes"):
            mark_source_selectors(note)
            sections.extend(
                render_source_sections(note, kind="front_matter", source_url=source_url)
            )
    _remove_viewer_copies(body, source_url)
    asset_body, asset_supplement = extract_asset_html_scopes(
        deepcopy(body), source_url=source_url
    )
    assets = scoped_asset_extractor(
        asset_body,
        source_url,
        asset_profile="all",
        supplementary_html_text=asset_supplement,
    )
    references = _extract_references(body, html_text, source_url)
    keywords: list[str] = []
    for topics in body.select(
        ".article-metadata-taxonomies > .content-metadata:has(> .article-metadata-taxonomies-title)"
    ):
        topics["data-paper-fetch-section-kind"] = "front_matter"
        for topic in topics.select(":scope > a[href]"):
            url = urlparse(urljoin(source_url, topic["href"]))
            if url.hostname == urlparse(source_url).hostname and (
                url.path.startswith("/taxonomies/")
                or (
                    url.path.endswith("/search-results")
                    and parse_qs(url.query).get("tax")
                )
            ):
                keywords.append(topic.get_text(" ", strip=True))
                separator = topic.find_next_sibling()
                if separator and separator.name == "span" and separator.string == ",":
                    separator.decompose()
                topic.decompose()
        _remove_controls(topics, ":scope > .article-metadata-taxonomies-title")
    _retain_figshare_records(body)
    _remove_controls(body, AIP_CONTROLS)
    _mark_article_regions(body)
    losses = SemanticLosses()
    _normalize_display_formula_blocks(body, losses)
    _normalize_inline_math_nodes(body, losses)
    _normalize_inline_formula_image_nodes(body, losses)
    # Silverchair leaves its empty MathJax slot around the converted literal.
    # Table cells must see that literal directly rather than retry an empty formula.
    for formula in body.select(
        ".table-wrap .inline-formula:has(> [data-paper-fetch-markdown])"
    ):
        if not formula.select_one("math, mjx-container, .mathFormula:not(:empty)"):
            formula.unwrap()
    for fig in body.select(".fig-section, .fig-modal"):
        fig["data-paper-fetch-nonprose"] = "1"
        label = fig.select_one(".fig-label")
        caption = fig.select_one(".fig-caption")
        if label and caption:
            label.extract()
            label.name = "strong"
            caption.insert(0, " ")
            caption.insert(0, label)
        for img in fig.select(".graphic-wrap img"):
            img["data-paper-fetch-inline-src"] = urljoin(
                source_url, str(img.get("data-src") or img.get("src") or "")
            )
            img["data-paper-fetch-inline-alt"] = (
                label.get_text(" ", strip=True) if label else "Figure"
            )
    for table in body.select(".table-wrap"):
        table["data-paper-fetch-nonprose"] = "1"
        if label := table.select_one(":scope > .table-wrap-title .label"):
            label.name = "strong"
    evidence: list[Section] = []
    sections.extend(
        render_source_sections(
            body,
            source_url=source_url,
            evidence=evidence,
            render_table_cell=render_source_table_cell,
        )
    )
    for section in sections:
        section.text = normalize_markdown_text(section.text)
    markdown, payload = source_section_payload(sections, title=title)
    quality = dict(metadata or {})
    if payload["abstract_text"]:
        quality["abstract"] = payload["abstract_text"]
    diagnostics = HtmlQualityAssessor("aip").assess(
        markdown,
        quality,
        title=title,
        final_url=source_url,
        html_text=html_text,
        confirmed_body_sections=evidence,
    )
    capture_formula_diagnostics(losses, count_fallbacks=True)
    payload.update(
        references=references,
        keywords=keywords,
        extracted_authors=extract_authors(html_text),
        extracted_assets=assets,
        availability_diagnostics=diagnostics.to_dict(),
        semantic_losses=asdict(losses),
        container_tag=body.name,
        container_scope="article",
        container_selector=source_selector(body),
        container_synthetic=False,
        container_text_length=len(body.get_text(" ", strip=True)),
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload

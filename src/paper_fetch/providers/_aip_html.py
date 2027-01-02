"""AIP Publishing structured article extraction."""

from __future__ import annotations

import re
from copy import deepcopy
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from ..extraction.attachment_ledger import AttachmentEntry
from ..extraction.html.signals import HtmlExtractionFailure, detect_html_block
from ..extraction.html.viewers import _comparison_copy
from ..extraction.markdown_render.sections import (
    BodyEvidence,
    mark_source_selectors,
    prepend_generated_heading,
    render_retained_text_from_html,
    render_source_sections,
    source_section_payload,
    source_selector,
)
from ..extraction.rich_text import source_ref
from ..extraction.source_ledger import current_sources
from ..models.objects import ObjectOrigin
from ..publisher_identity import DOI_CORE_PATTERN
from ..quality.html_availability import (
    assess_html_fulltext_availability,
    require_source_html_fulltext,
)
from ..utils import normalize_text
from ._attribution import published_title
from ._html_authors import (
    meta_jsonld_author_pipeline,
)
from ._html_references import (
    _reference_label,
    citation_meta_fields,
)
from ._silverchair_authors import author_card_sections
from ._silverchair_figures import prepare_figures, reconcile_figure_viewers
from ._silverchair_references import citation_entry, citation_identifier, meta_reference
from ._silverchair_tables import (
    _field_signature,
    prepare_silverchair_tables,
    reconcile_table_viewers,
)

AIP_JSONLD_ARTICLE_TYPES = frozenset({"article", "scholarlyarticle"})
AIP_REFERENCE_DOI_RE = re.compile(DOI_CORE_PATTERN, flags=re.IGNORECASE)
AIP_REFERENCE_YEAR_RE = re.compile(r"\b((?:18|19|20)\d{2})\b")

# SITE_UI_COPY_REGRESSION_MARKER: AIP article tools and Silverchair action controls.
# STRUCTURAL_UI_COPY_HOOK: controls are removed only inside an identified AIP article.
AIP_CONTROLS = (
    "#sr-fig-viewer-action, #sr-table-viewer-action, "
    "nav.article-navigation, article > div.article-navigation:not(:has(*)), "
    ".widget-ArticleFulltext .pdf-notice, .widget-FirstPagePreview, "
    "#articlefulltext_figshare > iframe, #articlefulltext_figshare figshare-widget, "
    ".permissionstatement-section-wrapper > .copyright, .permissionstatement-section-wrapper > .license, "
    ".fig-modal > .close-reveal-modal, "
    ".video.video-modal > a.close-reveal-modal:not([href]), "
    ".table-wrap > .graphic-wrap > a.fig-view-orig"
)
ARTICLE_ROOTS = ".article-body, .widget-ArticleFulltext, #itemFullTextId, #html_fulltext, .hlFld-Fulltext, .article-fulltext, .article-content"


_AUTHOR_PIPELINE = meta_jsonld_author_pipeline(AIP_JSONLD_ARTICLE_TYPES)


def material_fields(_entry: AttachmentEntry, asset: dict[str, Any]) -> None:
    """AIP names its archive in the last segment of the ZIP endpoint."""
    url = urlparse(asset["url"])
    if url.hostname == "pubs.aip.org" and re.search(
        r"/article-supplement/.+/zip/", url.path
    ):
        name = url.path.rstrip("/").rsplit("/", 1)[-1]
        asset["filename_hint"] = (
            name if name.lower().endswith(".zip") else name + ".zip"
        )


def extract_authors(html_text: str) -> list[str]:
    return _AUTHOR_PIPELINE(html_text)


def _reference_from_citation_meta(
    value: str, *, index: int
) -> dict[str, str | None] | None:
    fields = citation_meta_fields(value)
    first: dict[str, str] = {}
    for key, field in fields:
        first.setdefault(key, field)
    raw = ", ".join(field for key, field in fields if key != "doi") or normalize_text(
        value
    )
    if not raw:
        return None
    doi = first.get("doi")
    year = first.get("year")
    if doi is None:
        doi_match = AIP_REFERENCE_DOI_RE.search(value)
        doi = normalize_text(doi_match.group(0)) if doi_match else None
    if year is None:
        year_match = AIP_REFERENCE_YEAR_RE.search(value)
        year = year_match.group(1) if year_match else None
    return {
        "label": f"{index}.",
        "raw": raw,
        **({"title": first["title"]} if "title" in first else {}),
        "doi": doi,
        "year": year,
    }


def _remove_controls(root: Tag, selector: str) -> None:
    for node in root.select(selector):
        if node.parent is not None:
            node.decompose()


def _caption_key(node):
    """The viewer sizes glyphs in CSS while the main figure uses MathJax sizes."""
    copy = _comparison_copy(node)
    if not isinstance(copy, Tag):
        return copy
    for display in copy.select("mjx-container.MathJax"):
        if not display.select_one(":scope > mjx-assistive-mml > math"):
            continue
        for glyph in display.select(
            ':scope > mjx-math[aria-hidden="true"] :is(mjx-mn,mjx-mo,mjx-mrow)'
        ):
            if glyph.get("size") == "s":
                del glyph["size"]
            if re.fullmatch(
                r"font-size:\s*\d+(?:\.\d+)?%;?", str(glyph.get("style", "")).strip()
            ):
                del glyph["style"]
    return copy


def _viewer_cell_key(cell: Tag, source_url: str) -> tuple[str, tuple[str, ...]]:
    """The XML viewer wraps an upright unit inside an otherwise plain header."""
    if (
        cell.name == "th"
        and cell.attrs.keys() <= {"data-paper-fetch-path"}
        and cell.find("roman", recursive=False)
    ):
        cell = deepcopy(cell)
        for unit in cell.find_all("roman", recursive=False):
            if not unit.find(True) and unit.attrs.keys() <= {"data-paper-fetch-path"}:
                unit.unwrap()
        cell.smooth()
    return _field_signature(cell, source_url)


def _declare_video_placeholders(body: Tag) -> None:
    """The Cadmore slot names a video even when no media URL is published."""

    def placeholder(container: Tag) -> Tag | None:
        slot = container.select_one(
            ":scope > figure > .video-wrap > .js-cadmore-embed-placeholder[data-cadmoreid]"
        )
        if not slot or slot.select_one(":scope > .cmpl_iframe_div:empty"):
            return slot
        delayed = slot.select_one(
            ':scope > .cmpl_picture_pop.embed-template[data-delayed="true"]:empty'
        )
        if delayed and delayed.get("data-altid") == slot["data-cadmoreid"]:
            return slot
        return None

    rows = []
    for video in body.select(
        ".article-section-wrapper > .video.video-section[data-id]"
    ):
        slot = placeholder(video)
        if not slot:
            continue
        key = video["data-id"]
        origins = [
            ObjectOrigin(
                source_ref(video, "video_placeholder"), "body", None, "definition"
            )
        ]
        modal = video.find_next_sibling()
        if (
            modal
            and modal.css.match(".video.video-modal")
            and modal.get("content-id") == key
            and (copy := placeholder(modal))
            and copy["data-cadmoreid"] == slot["data-cadmoreid"]
        ):
            origins.append(
                ObjectOrigin(source_ref(modal, "reference"), "body", None, "reference")
            )
        rows.append(
            dict(kind="video", anchor_key=key, reference_targets=[key], origins=origins)
        )
    if rows:
        sources = current_sources.get()
        assert sources and sources.registry
        sources.registry.declare(rows)


def _plain_license_urls(body: Tag) -> list[str]:
    """Some article copyright statements print a CC address without an anchor."""
    urls = []
    for statement in body.select(
        ".permissionstatement-section-wrapper > .copyright-statement"
    ):
        linked = {
            str(a["href"]).partition("://")[2].rstrip("/")
            for a in statement.parent.select(
                ":scope > .license.license-creative-commons a[href]"
            )
        }
        for line in statement.find_all(string=True, recursive=False):
            if match := re.search(
                r"\blicense\s*\((https?://creativecommons\.org/licenses/[a-z-]+/\d+\.\d+/?)\)",
                line,
            ):
                if match[1].partition("://")[2].rstrip("/") not in linked:
                    urls.append(match[1])
    return urls


def _extract_references(root: Tag, soup: BeautifulSoup, source_url: str):
    references: list[dict[str, str | None]] = []
    for item in root.select(
        ".ref-list .ref, :is(.ref-list, [role=doc-bibliography]) ol.references > li, "
        ".backreferences-title + ol.references > li, "
        "ol.references > li:has(.mixed-citation, .citation, .ref-body)"
    ):
        citation = item.select_one(".mixed-citation, .citation, .ref-body") or item
        label = _reference_label(item, fallback_index=len(references) + 1)
        # Some AIP dataset links print the complete resolver URL but point
        # only at its home page. Keep every non-empty destination intact.
        for anchor in citation.select(
            '.mixed-citation > a.link.link-doi[href="https://doi.org/"]'
        ):
            printed = anchor.get_text(strip=True)
            if (
                printed.startswith(anchor["href"])
                and "?" not in printed
                and "#" not in printed
                and AIP_REFERENCE_DOI_RE.fullmatch(printed.removeprefix(anchor["href"]))
            ):
                anchor["href"] = printed
        raw_id = citation_identifier(citation)
        _remove_controls(citation, ".citation-links, .refLink-parent")
        for link_field in citation.select(".pub-id-doi"):
            link_field.insert_before(" ")
        if entry := citation_entry(citation, source_url, raw_id=raw_id, label=label):
            references.append(entry)
        _remove_controls(item, ":scope > .ref-content > .label, :scope > .label")
        citation.decompose()
    if references:
        return references
    return [
        meta_reference(meta, ref)
        for i, meta in enumerate(soup.select('meta[name="citation_reference" i]'), 1)
        if (ref := _reference_from_citation_meta(str(meta.get("content", "")), index=i))
        is not None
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
                "data-paper-fetch-path": viewer["data-paper-fetch-path"],
                "data-paper-fetch-independent": "",
            },
        )
        if item:
            item.clear()
            if title:
                title.name = "span"
                item.append(title.extract())
            else:
                item.string = item["aria-label"]
            region.append(item.extract())
        elif title:
            region.append(title.extract())
        if download or filename:
            record = Tag(
                name="p",
                attrs={
                    "data-paper-fetch-path": (download or filename)[
                        "data-paper-fetch-path"
                    ]
                },
            )
            if download:
                download.clear()
                download.append(
                    filename.extract() if filename else download["aria-label"]
                )
                record.append(download.extract())
            else:
                record.append(filename.extract())
            region.append(record)
        viewer.replace_with(region)


def _article_supplement(heading: Tag, region: Tag) -> bool:
    if region.select_one(
        'a.supplementary-material-link[data-open="all-supplement-materials-popup"]'
    ):
        return True
    if links := region.select("a[href]"):
        return any(
            re.fullmatch(
                r"https?://doi\.org/10\.60893/figshare\.[a-z]+\.c\.\d+/?",
                str(link["href"]),
                re.I,
            )
            for link in links
        )
    # Chaos puts the notice at the end of the body and the actual file in the
    # immediately following widget. A similarly named research section can
    # occur elsewhere in the article.
    next_heading = heading.find_next_sibling("h2")
    fulltext = heading.find_parent(class_="widget-ArticleFulltext")
    files = fulltext.find_next_sibling() if fulltext else None
    return bool(
        next_heading
        and next_heading.css.match(".backacknowledgements-title")
        and files
        and files.css.match(".widget-ArticleDataSupplements")
        and files.select_one(
            ":scope > h2.supplementary-data-section-title "
            '~ .dataSuppLink > a[data-doctype="dataSupplementDoc"][href]'
        )
    )


def _mark_article_regions(root: Tag) -> None:
    for wrapper in root.select(".widget-items > .paywall.js-paywall"):
        wrapper.unwrap()
    titles = {
        h["id"]: h
        for h in root.select(
            'h2.section-title[id][data-section-title="SUPPLEMENTARY MATERIAL" i]'
        )
    }
    for region in root.select(".article-section-wrapper[data-section-parent-id]"):
        heading = titles.get(region["data-section-parent-id"])
        if heading and _article_supplement(heading, region):
            heading["data-paper-fetch-section-kind"] = "supplementary"
    for heading in root.select(
        'h2[data-paper-fetch-section-kind="supplementary"], '
        "h3.appendix-title[id], "
        "h2.backsection-title, h2.backacknowledgements-title, h2.dataavailabilitystatement-title, h2.backreferences-title"
    ):
        if heading.css.match("h3.appendix-title"):
            role = "appendix"
        elif heading.css.match(".dataavailabilitystatement-title"):
            role = "data_availability"
        else:
            role = heading.attrs.pop("data-paper-fetch-section-kind", "back_matter")
        siblings = []
        for node in heading.next_siblings:
            if isinstance(node, Tag) and (
                node.name in {"h1", "h2"}
                or node.css.match(
                    "h3.appendix-title[id], .widget-ArticleDataSupplements"
                )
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
        if role == "appendix":
            for owner in wrapper.select(".fig-section, .table-wrap"):
                owner["data-paper-fetch-object-region"] = role
        if heading.css.match(".backreferences-title") and wrapper.select_one(
            ".ref-list"
        ):
            heading.decompose()
    for abstract in root.select(
        "section.abstract, [role=doc-abstract], .abstractInFull"
    ):
        abstract["data-paper-fetch-section-kind"] = "abstract"
        if abstract.find(["h2", "h3", "h4"]) is None:
            prepend_generated_heading(abstract, abstract, "Abstract")
    for zone in root.select(".widget-ArticleDataSupplements"):
        zone["data-paper-fetch-section-kind"] = "supplementary"


def _article_root(soup: BeautifulSoup) -> Tag | None:
    return (
        soup.select_one(".article-body")
        or soup.select_one(ARTICLE_ROOTS)
        or soup.select_one("article:not(figshare-widget article)")
    )


def extract_source_markdown(soup, source_url, *, title, metadata, html_text):
    body = _article_root(soup)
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
            "article_container_not_found", "AIP article container is missing."
        )
    mark_source_selectors(body)
    title_spelling = {}
    if h1 := soup.select_one(
        ".widget-ArticleTopInfo .wi-article-title"
    ) or body.select_one(":scope > h1"):
        _remove_controls(
            h1,
            "img.custom-icon-img, [data-resource-id-access] > .js-access-icon-placeholder",
        )
        for icon in h1.select(":scope > i.icon-availability_open[title]"):
            text = icon.select_one(":scope > span.screenreader-text")
            if (
                text
                and icon.get_text(strip=True)
                == text.get_text(strip=True)
                == icon["title"]
            ):
                icon.decompose()
        title = render_retained_text_from_html(h1, source_url=source_url)
        title_spelling = published_title(soup, h1, metadata, formatted=title)
        if body in h1.parents:
            h1.decompose()
    sections, attribution = author_card_sections(soup, source_url)
    attribution.update(title_spelling)
    if licenses := _plain_license_urls(body):
        attribution["license_urls"] = list(
            dict.fromkeys([*((metadata or {}).get("license_urls") or []), *licenses])
        )
    if top := body.find_parent(class_="content-inner-wrap"):
        for note in top.select(":scope > .widget-ArticleTopInfo .wi-footnotes"):
            mark_source_selectors(note)
            sections.extend(
                render_source_sections(note, kind="front_matter", source_url=source_url)
            )
    reconcile_figure_viewers(body, caption_key=_caption_key)
    reconcile_table_viewers(body, source_url, viewer_cell_key=_viewer_cell_key)
    references = _extract_references(body, soup, source_url)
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
    _declare_video_placeholders(body)
    _remove_controls(body, AIP_CONTROLS)
    _mark_article_regions(body)
    prepare_figures(body, source_url, report_missing_full_size=True)
    _remove_controls(body, ".fig-orig > a.fig-view-orig, .fig-orig > a.download-slide")
    prepare_silverchair_tables(body, source_url)
    evidence: list[BodyEvidence] = []
    sections.extend(
        render_source_sections(
            body,
            source_url=source_url,
            evidence=evidence,
        )
    )
    markdown, payload = source_section_payload(sections, title=title)
    quality = dict(metadata or {})
    if payload["abstract_text"]:
        quality["abstract"] = payload["abstract_text"]
    diagnostics = assess_html_fulltext_availability(
        markdown,
        quality,
        provider="aip",
        title=title,
        final_url=source_url,
        html_text=html_text,
        confirmed_body_sections=evidence,
    )
    payload.update(
        references=references,
        attribution=attribution,
        keywords=keywords,
        extracted_authors=extract_authors(html_text),
        availability_diagnostics=diagnostics.to_dict(),
        container_tag=body.name,
        container_scope="article",
        container_selector=source_selector(body),
        container_synthetic=False,
        container_text_length=len(body.get_text(" ", strip=True)),
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload

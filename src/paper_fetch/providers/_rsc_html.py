"""Silverchair article, reference, and asset scopes for RSC journals."""

from __future__ import annotations

import re
from collections.abc import Mapping
from copy import deepcopy
from typing import Any
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, NavigableString, Tag

from ..extraction.html._metadata import parse_html_metadata, raw_html_meta_values
from ..extraction.html.assets.figures import _figure_assets_from_soup_node
from ..extraction.html.assets.silverchair import silverchair_download_image_url
from ..extraction.html.inline import render_html_inline_node
from ..extraction.html.object_links import prepare_retained_object_links
from ..extraction.html.parsing import choose_parser
from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.html.tables import render_table_markdown
from ..markdown.images import render_markdown_image
from ..models import AssetProfile, Section
from ..publisher_identity import extract_doi, extract_doi_from_url, normalize_doi
from ..quality.html_availability import (
    HtmlQualityAssessor,
    require_source_html_fulltext,
)
from ..reason_codes import IDENTITY_MISMATCH
from ..rsc_url import is_rsc_main_pdf, is_rsc_silverchair_article, rsc_legacy_doi
from ._html_references import _clean_reference_text, _reference_doi, _reference_year
from ._html_section_markdown import (
    mark_source_selectors,
    render_retained_text_from_html,
    render_source_sections,
    source_section_payload,
    source_selector,
)
from .browser_runtime.types import BrowserFetchedHtml

FULLTEXT_SELECTOR = ".article-body .widget-ArticleFulltext"
ABSTRACT_SELECTOR = "section.abstract, .abstractSection, .article-abstract"
SUPPLEMENT_SELECTOR = ".article-body .widget-ArticleDataSupplements"
BODY_PARAGRAPH_SELECTOR = ".article-section-wrapper > p"
_CONTROLS = (
    ".widget-items > #sr-fig-viewer-action[hidden], "
    ".graphic-wrap > .original-slide > :is(a.download-slide, a.fig-view-orig), "
    ".fig-modal > a.close-reveal-modal, "
    ".table-wrap > .graphic-wrap > a.js-view-large, "
    " .permissionstatement-section-wrapper > .copyright, "
    ".permissionstatement-section-wrapper > .license > .license-p, "
    ".permissionstatement-section-wrapper > .license.license-creative-commons, "
    ".fig-section > span.hidden[id=viewTranscriptId_]:empty"
)
_TABLE_IMAGES = ".table-wrap .table-overflow img.content-image[src]"
_INLINE_FORMULA_FILENAME = re.compile(r"-t\d+\.", re.I)


def citation_doi(metadata: Mapping[str, Any]) -> str | None:
    dois = {
        doi
        for value in raw_html_meta_values(metadata, "citation_doi")
        if (doi := extract_doi(value))
    }
    if len(dois) == 1:
        doi = next(iter(dois))
        if doi.startswith("10.1039/"):
            return doi
    return None


def article_matches(metadata: Mapping[str, Any], source_url: str, doi: str) -> bool:
    legacy_doi = rsc_legacy_doi(source_url)
    if not legacy_doi and not is_rsc_silverchair_article(source_url):
        return False
    if raw_html_meta_values(metadata, "citation_doi"):
        return citation_doi(metadata) == doi and legacy_doi in {None, doi}
    observed_doi = normalize_doi(metadata.get("doi"))
    return (observed_doi or legacy_doi) == doi and legacy_doi in {None, doi}


def pdf_candidates_from_html(html_text: str, source_url: str, *, doi: str) -> list[str]:
    metadata = parse_html_metadata(html_text, source_url)
    if not article_matches(metadata, source_url, doi):
        return []
    return list(
        dict.fromkeys(
            url
            for value in raw_html_meta_values(metadata, "citation_pdf_url")
            if is_rsc_main_pdf(url := urljoin(source_url, value), doi)
        )
    )


def remaining_html_candidates(
    candidates: list[str], page: BrowserFetchedHtml
) -> list[str]:
    doi = extract_doi_from_url(candidates[-1]) if candidates else None
    if doi and pdf_candidates_from_html(page.html, page.final_url, doi=doi):
        return []
    if page.source_url in candidates:
        return candidates[candidates.index(page.source_url) + 1 :]
    return []


def _table_cells(table: Tag) -> list[tuple]:
    """Compare RSC's HTML cells with the XML-like cells in the paired viewer."""
    cells = []
    for row in table.find_all("tr"):
        items = []
        for source_cell in row.find_all(["th", "td"], recursive=False):
            cell = deepcopy(source_cell)
            for image in cell.select("inline-graphic, img"):
                image.replace_with(
                    str(
                        image.get("path-from-xml")
                        or image.get("href")
                        or image.get("src")
                        or ""
                    )
                )
            for link in cell.select("xref, a"):
                link.append(
                    str(
                        link.get("rid")
                        or link.get("data-open")
                        or link.get("href")
                        or ""
                    )
                )
            for script in cell.select("sup, sub"):
                script.insert_before(script.name)
            items.append(
                (
                    cell.name,
                    cell.get("colspan"),
                    cell.get("rowspan"),
                    cell.get_text(" ", strip=True),
                )
            )
        cells.append(tuple(items))
    return cells


def _prepare_objects(body: Tag, source_url: str) -> None:
    for obj in body.select(".fig-section, figure, img.content-image"):
        obj["data-paper-fetch-source"] = source_selector(obj)
    for figure in body.select(".fig-section"):
        image = figure.select_one("img.content-image")
        if image is not None:
            preview = str(image.get("data-src") or image.get("src") or "")
            if original := silverchair_download_image_url(
                figure, source_url, expected_image_basename=preview
            ):
                image["data-hi-res-src"] = original
    for element in body.select(_CONTROLS):
        if element.parent is not None:
            element.decompose()
    # RSC marks two displays of each figure with a common object ID.
    figures = {str(f["data-id"]): f for f in body.select(".fig-section[data-id]")}
    for modal in body.select(".fig-modal[content-id]"):
        original_figure = figures.get(str(modal["content-id"]))
        if original_figure is None:
            continue
        for nested in [original_figure, modal]:
            for inner in nested.select(":scope > figure"):
                inner.unwrap()
        for selector in [":scope > .fig-label", ":scope > .fig-caption"]:
            original = original_figure.select_one(selector)
            for duplicate in modal.select(selector):
                if original and render_retained_text_from_html(
                    duplicate, source_url=source_url
                ) == render_retained_text_from_html(original, source_url=source_url):
                    duplicate.decompose()
        paths = {
            str(image.get("path-from-xml") or _content_image_url(image, source_url))
            for image in original_figure.select(":scope > .graphic-wrap img")
        }
        for image in modal.select(":scope > .graphic-wrap img"):
            identity = str(
                image.get("path-from-xml") or _content_image_url(image, source_url)
            )
            if identity and identity in paths:
                image.decompose()
    for wrapper in body.select(".table-wrap"):
        original_table = wrapper.select_one(":scope > .table-overflow > table")
        if original_table is None:
            continue
        for duplicate in wrapper.select(
            ":scope > .table-modal > table[aria-hidden=true]"
        ):
            if _table_cells(duplicate) == _table_cells(original_table):
                original_caption = original_table.find("caption", recursive=False)
                for caption in duplicate.find_all("caption", recursive=False):
                    if original_caption and render_retained_text_from_html(
                        original_caption, source_url=source_url
                    ) == render_retained_text_from_html(caption, source_url=source_url):
                        caption.decompose()
                    else:
                        caption.name = "div"
                for row in duplicate.find_all("tr"):
                    row.decompose()
                duplicate.name = "div"
    for image in body.select("img.content-image"):
        if url := _content_image_url(image, source_url):
            image["src"] = url
        if (
            image.parent.name == "p" or "block-child-p" in image.parent.get("class", [])
        ) and _INLINE_FORMULA_FILENAME.search(str(image.get("path-from-xml") or "")):
            image["class"].append("inline-formula")


def _prepare_links(soup: BeautifulSoup, source_url: str) -> None:
    for link in soup.select(f"{SUPPLEMENT_SELECTOR} .dataSuppLink a[href]"):
        link["data-paper-fetch-href"] = link["href"]
        link["data-paper-fetch-source"] = source_selector(link)
    prepare_retained_object_links(soup, source_url)


def extract_asset_html_scopes(html_text: str, source_url: str) -> tuple[str, str]:
    soup = BeautifulSoup(html_text, choose_parser())
    _prepare_links(soup, source_url)
    body = soup.select_one(FULLTEXT_SELECTOR)
    if body:
        _prepare_objects(body, source_url)
    return str(body or ""), str(soup.select_one(SUPPLEMENT_SELECTOR) or "")


def _content_image_url(image: Tag, source_url: str) -> str:
    candidate = image.get("data-src") or image.get("src")
    if not candidate:
        return ""
    url = urljoin(source_url, str(candidate))
    parts = urlsplit(url)
    if parts.scheme in {"http", "https"} and not parts.path.endswith("/preloader.gif"):
        return url
    return ""


def extract_scoped_assets(
    body_html: str,
    source_url: str,
    *,
    asset_profile: AssetProfile,
    supplementary_html_text: str,
) -> list[dict[str, Any]]:
    soup = BeautifulSoup(body_html, choose_parser())
    assets: list[dict[str, Any]] = []
    for figure in soup.select(".fig-section, .fig-modal, figure"):
        if figure.css.match(".fig-modal") and not figure.select_one("img"):
            continue
        if figure.name == "figure" and figure.find_parent(
            class_=["fig-section", "fig-modal"]
        ):
            continue
        for asset in _figure_assets_from_soup_node(figure, soup, source_url):
            index = int(asset.get("asset_order") or 0)
            images = figure.select("img")
            asset["anchor_key"] = source_selector(
                images[index] if index < len(images) else figure
            )
            asset["render_state"] = "inline"
            if asset.get("full_size_url"):
                asset["original_url"] = asset["full_size_url"]
            assets.append(asset)
    for image in soup.select(
        _TABLE_IMAGES + ", .disp-formula img.content-image, img.inline-formula"
    ):
        url = _content_image_url(image, source_url)
        if not url:
            continue
        table = image.find_parent(class_="table-wrap")
        label = table.select_one(".table-wrap-title .label") if table else None
        kind = "table" if table else "formula"
        assets.append(
            dict(
                kind=kind,
                heading=label.get_text(strip=True) if label else kind.title(),
                url=url,
                preview_url=url,
                preview_accepted="true",
                section="body",
                anchor_key=source_selector(image),
                render_state="inline",
            )
        )
    if asset_profile == "all":
        supplements = BeautifulSoup(supplementary_html_text, choose_parser())
        for link in supplements.select(
            ".dataSuppLink a[href], a[data-doctype=dataSupplementDoc][href]"
        ):
            assets.append(
                dict(
                    kind="supplementary",
                    heading=link.get_text(" ", strip=True),
                    caption="",
                    section="supplementary",
                    url=urljoin(source_url, link["href"]),
                    source_href=link.get("data-paper-fetch-href", link["href"]),
                    source_page_url=source_url,
                    anchor_key=source_selector(link),
                )
            )
    return assets


def _table_cell_html(cell: Tag) -> str:
    clone = deepcopy(cell)
    for child in clone.find_all(True):
        if child.name == "img" and str(child.get("src", "")).startswith(
            ("https://", "http://")
        ):
            child.attrs = {"src": child["src"], "alt": "Chemical structure"}
        elif child.name == "a" and child.get("href", "").startswith(
            ("http://", "https://")
        ):
            child.attrs = {"href": child["href"]}
        elif child.name in {"sub", "sup", "em", "strong", "i", "b", "br"}:
            child.attrs = {}
        else:
            child.unwrap()
    return re.sub(r"\s*[\r\n]\s*", " ", clone.decode_contents())


def _replace_with_markdown(body: BeautifulSoup, node: Tag, markdown: str) -> None:
    replacement = body.new_tag("div", attrs={"data-paper-fetch-markdown": "true"})
    replacement.string = markdown
    node.replace_with(replacement)


def _render_tables(body: Tag, soup: BeautifulSoup, source_url: str) -> None:
    for wrapper in body.select(".table-wrap"):
        table = wrapper.select_one(".table-overflow > table")
        if table is None:
            continue
        inner_caption = table.find("caption", recursive=False)
        if inner_caption is not None:
            inner_caption.name = "div"
            table.insert_before(inner_caption.extract())
        label = wrapper.select_one(".table-wrap-title .label")
        caption = wrapper.select_one(".table-wrap-title .caption")
        markdown = render_table_markdown(
            table,
            label=label.get_text(strip=True) if label else "",
            caption=render_retained_text_from_html(caption, source_url=source_url)
            if caption
            else "",
            render_inline_html=_table_cell_html,
        )
        _replace_with_markdown(soup, table, markdown)
        for node in [label, caption]:
            if node is not None:
                node.decompose()
        for note in wrapper.select(".table-wrap-foot .fn"):
            _replace_with_markdown(
                soup, note, render_html_inline_node(note, render_text_styles=True)
            )


def _render_display_formulas(body: Tag, soup: BeautifulSoup, source_url: str) -> None:
    for wrapper in body.select(".formula-wrap"):
        formula = wrapper.select_one(".disp-formula")
        if formula is None:
            continue
        label = wrapper.select_one(":scope > .label")
        number = label.get_text(strip=True) if label else ""
        image = formula.select_one("img.content-image[src]")
        if image is not None and (url := _content_image_url(image, source_url)):
            rendered = render_markdown_image("formula", number, url)
        elif formula.find(["math", "tex-math", "script"]):
            continue
        else:
            rendered = render_html_inline_node(
                formula, render_text_styles=True, break_render="<br>"
            )
        if rendered:
            _replace_with_markdown(
                soup, formula, " ".join(filter(None, (rendered, number)))
            )
            if label is not None:
                label.decompose()


def _extract_references(body: Tag, source_url: str) -> list[dict[str, Any]]:
    references: list[dict[str, Any]] = []
    intros = {}
    for group in body.select(".js-splitview-ref-list > .ref-list"):
        first = group.select_one(".ref")
        if first is None:
            continue
        # Only paragraphs before the first record introduce this group.
        first_record = first
        while first_record.parent is not group:
            first_record = first_record.parent
        intros[id(first)] = (
            group,
            list(reversed(first_record.find_previous_siblings("p"))),
        )
    for entry in body.select(".js-splitview-ref-list .ref"):
        citation = entry.select_one(":scope > .ref-content > .ref-body")
        if citation is None:
            continue
        label = entry.select_one(":scope > .ref-content > .label")
        doi = _reference_doi(citation)
        for ctl in citation.select(".citation-links"):
            ctl.decompose()
        for note in citation.select(":scope > .ref-note"):
            note.insert_before(" ")
            note.insert_after(" ")
        # Silverchair stores individual bibliographic fields as inline-styled divs.
        for field in citation.select("div"):
            field.name = "span"
        raw = _clean_reference_text(
            render_retained_text_from_html(citation, source_url=source_url)
        )
        if raw:
            intro = None
            if id(entry) in intros:
                group, paragraphs = intros[id(entry)]
                intro = (
                    "\n\n".join(
                        render_retained_text_from_html(p, source_url=source_url)
                        for p in paragraphs
                    )
                    or None
                )
                for p in paragraphs:
                    p.decompose()
                group_label = group.select_one(":scope > .label.title-label")
                if group_label and label:
                    number = group_label.get_text(strip=True).removesuffix(".")
                    if number.isdigit() and re.fullmatch(
                        rf"{number}[a-z]?\.", label.get_text(strip=True), re.I
                    ):
                        group_label.decompose()
            references.append(
                dict(
                    label="".join(label.stripped_strings) if label else None,
                    raw=raw,
                    doi=doi,
                    year=_reference_year(citation, raw),
                    group_intro=intro,
                )
            )
            citation.decompose()
            if label:
                label.decompose()
    return references


def _prepare_sections(body: Tag, soup: BeautifulSoup) -> None:
    for selector, role in [
        (ABSTRACT_SELECTOR + ", .graphical-abstract", "abstract"),
        (
            ".footnote-section-wrapper, .permissionstatement-section-wrapper, .js-splitview-ref-list",
            "back_matter",
        ),
        (
            ".widget-items > .article-metadata-panel + .article-section-wrapper > .boxed-text",
            "front_matter",
        ),
        (".appendix, [role=doc-appendix]", "back_matter"),
        (".supplementary-material", "supplementary"),
    ]:
        for node in ([body] if body.css.match(selector) else []) + body.select(
            selector
        ):
            node["data-paper-fetch-section-kind"] = role
    mark_source_selectors(body)
    for node in ([body] if body.css.match(ABSTRACT_SELECTOR) else []) + body.select(
        ABSTRACT_SELECTOR
    ):
        if node.find(["h2", "h3", "h4"]) is None:
            heading = soup.new_tag(
                "h2", attrs={"data-paper-fetch-source": source_selector(node)}
            )
            heading.string = "Abstract"
            node.insert(0, heading)
    # The Silverchair article uses flat sibling headings followed by paragraph
    # wrappers linked to their source owner via data-section-parent-id.
    for parent in body.select(".widget-items[data-widgetname=ArticleFulltext]") or [
        body
    ]:
        for heading in parent.select(".jumplink-heading"):
            ancestor = heading.parent
            while (
                ancestor is not parent
                and ancestor.name in {"div", "span"}
                and not (
                    ancestor.has_attr("data-section-parent-id")
                    or ancestor.has_attr("data-paper-fetch-section-kind")
                )
            ):
                next_ancestor = ancestor.parent
                ancestor.unwrap()
                ancestor = next_ancestor
        headings = parent.select(":scope > .jumplink-heading")
        roles = {}
        for h in headings:
            if h.css.match(".dataavailabilitystatement-title"):
                roles[id(h)] = "data_availability"
                preceding = list(reversed(h.find_previous_siblings("h2")[:2]))
                if [x.get("data-section-title", "").casefold() for x in preceding] == [
                    "author contributions",
                    "conflicts of interest",
                ] and all(
                    x.css.match(".section-title.jumplink-heading") for x in preceding
                ):
                    roles.update({id(x): "back_matter" for x in preceding})
            elif h.css.match(
                ".backacknowledgements-title, .backsection-title, .backreferences-title"
            ):
                roles[id(h)] = "back_matter"
        stack: list[tuple[int, Tag, Tag]] = []
        for node in list(parent.children):
            if not isinstance(node, Tag):
                continue
            if node.name in {"h2", "h3", "h4", "h5", "h6"}:
                level = int(node.name[1])
                while stack and stack[-1][0] >= level:
                    stack.pop()
                scope = soup.new_tag(
                    "section", attrs={"data-paper-fetch-source": source_selector(node)}
                )
                if section_role := roles.get(id(node)):
                    scope["data-paper-fetch-section-kind"] = section_role
                node.wrap(scope)
                if stack:
                    stack[-1][2].append(scope.extract())
                stack.append((level, node, scope))
                if node.css.match(".backreferences-title"):
                    node.extract()
                continue
            if not stack:
                continue
            if node.css.match(
                ".footnote-section-wrapper, .permissionstatement-section-wrapper"
            ):
                stack.clear()
                continue
            owners = {
                n.get("data-section-parent-id")
                for n in [node, *node.find_all(recursive=False)]
                if n.has_attr("data-section-parent-id")
            }
            if len(owners) == 1 and "0" not in owners:
                for i, (_, heading, _) in enumerate(stack):
                    if heading.get("id") in owners:
                        del stack[i + 1 :]
                        break
            stack[-1][2].append(node.extract())


def _render_figures(body: Tag, soup: BeautifulSoup, source_url: str) -> None:
    for figure in body.select(".fig-section, .fig-modal"):
        figure["data-paper-fetch-nonprose"] = "1"
        for nested in figure.select(":scope > figure"):
            nested.unwrap()
        label = figure.select_one(":scope > .fig-label")
        heading = label.get_text(" ", strip=True) if label else ""
        if label:
            label.name = "strong"
        for graphic in figure.select(":scope > .graphic-wrap img.content-image"):
            if url := _content_image_url(graphic, source_url):
                anchor = graphic.find_parent("a", class_="fig-link")
                if anchor:
                    anchor.unwrap()
                _replace_with_markdown(
                    soup, graphic, render_markdown_image("figure", heading, url)
                )


def extract_markdown(
    html_text: str, source_url: str, *, metadata: Mapping[str, Any]
) -> tuple[str, dict[str, Any]]:
    html_metadata = parse_html_metadata(html_text, source_url)
    doi = normalize_doi(metadata.get("doi")) or citation_doi(html_metadata)
    if not doi or not article_matches(html_metadata, source_url, doi):
        raise HtmlExtractionFailure(
            IDENTITY_MISMATCH, "The RSC article page does not match the requested DOI."
        )
    soup = BeautifulSoup(html_text, choose_parser())
    _prepare_links(soup, source_url)
    body = soup.select_one(FULLTEXT_SELECTOR)
    if body is None:
        body = soup.select_one(
            ".article-body section.abstract, .article-body .abstractSection, .article-body .article-abstract"
        )
    supplements = soup.select_one(SUPPLEMENT_SELECTOR)
    notes = soup.select(".widget-ArticleTopInfo .wi-footnotes .article-footnote")
    if body is None and supplements is None and not notes:
        raise HtmlExtractionFailure(
            "article_container_not_found",
            "The RSC page does not expose an article region.",
        )
    references = []
    assets: list[dict[str, Any]] = []
    evidence: list[Section] = []
    sections: list[Section] = []
    for note in notes:
        sections.extend(
            render_source_sections(note, kind="front_matter", source_url=source_url)
        )
    if body is not None:
        mark_source_selectors(body)
        _prepare_objects(body, source_url)
        _prepare_sections(body, soup)
        assets = extract_scoped_assets(
            str(body), source_url, asset_profile="body", supplementary_html_text=""
        )
        references = _extract_references(body, source_url)
        for link in body.select("a[href]"):
            link["href"] = urljoin(source_url, str(link["href"]))
        _render_tables(body, soup, source_url)
        _render_display_formulas(body, soup, source_url)
        _render_figures(body, soup, source_url)
        sections.extend(
            render_source_sections(body, source_url=source_url, evidence=evidence)
        )
    if supplements is not None:
        assets.extend(
            extract_scoped_assets(
                "",
                source_url,
                asset_profile="all",
                supplementary_html_text=str(supplements),
            )
        )
        mark_source_selectors(supplements)
        for link in supplements.select(".dataSuppLink a[href]"):
            # Silverchair appends a generated file-type badge to its download control.
            after = link.next_sibling
            if (
                isinstance(after, NavigableString)
                and (
                    mime := re.fullmatch(r"\s*-\s*(pdf|cif) file\s*", str(after), re.I)
                )
                and f"/{mime[1].lower()}/" in urlsplit(link["href"]).path.lower()
            ):
                after.extract()
            for block in link.select("div"):
                block.name = "span"
        sections.extend(
            render_source_sections(
                supplements, kind="supplementary", source_url=source_url
            )
        )
    title = str(html_metadata.get("title") or metadata.get("title") or "")
    markdown, payload = source_section_payload(sections, title=title)
    diagnostics = HtmlQualityAssessor("rsc").assess(
        markdown,
        {
            **metadata,
            "title": title,
            "abstract": payload["abstract_text"] or metadata.get("abstract"),
        },
        html_text=html_text,
        title=title,
        final_url=source_url,
        confirmed_body_sections=evidence,
    )
    payload.update(
        extracted_authors=html_metadata.get("authors") or [],
        references=references,
        extracted_assets=assets,
        availability_diagnostics=diagnostics.to_dict(),
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload

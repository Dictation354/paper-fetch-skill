"""ACS provider-owned browser-workflow rules."""

from __future__ import annotations

import copy
import re
from dataclasses import asdict
from functools import partial
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from ..extraction.html.assets.figures import (
    _figure_assets_from_soup_node,
    _image_is_formula_asset,
)
from ..extraction.html.assets.formulas import extract_formula_assets
from ..extraction.html.assets.silverchair import promote_silverchair_srcset_originals
from ..extraction.html.parsing import choose_parser
from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.html.tables import (
    _table_rows_to_ir,
    render_table_markdown,
    table_header_row_count,
    table_rows,
)
from ..extraction.html.viewers import merge_viewer_children
from ..extraction.markdown_render.tables import render_grouped_table_block
from ..extraction.table_grid import normalize_table
from ..formula.validation import capture_formula_diagnostics
from ..models import Section, SemanticLosses
from ..models.markdown import normalize_markdown_text
from ..quality.html_availability import (
    HtmlQualityAssessor,
    require_source_html_fulltext,
)
from ..utils import normalize_text
from ._html_authors import (
    AuthorExtractionPipeline,
    AuthorStep,
    extract_jsonld_authors,
    extract_meta_authors,
)
from ._html_references import _clean_reference_text as normalize_reference
from ._html_references import _reference_doi, _reference_label, _reference_year
from ._html_section_markdown import (
    mark_source_selectors,
    render_retained_text_from_html,
    render_source_sections,
    render_source_table_cell,
    source_section_payload,
    source_selector,
)
from ._silverchair_authors import author_card_sections
from ._silverchair_tables import has_duplicate_viewer_grid, reconcile_table_viewers
from .atypon_browser_workflow.asset_scopes import extract_supplementary_assets
from .atypon_browser_workflow.formulas import (
    _normalize_display_formula_blocks,
    _normalize_inline_formula_image_nodes,
    _normalize_inline_math_nodes,
)

ACS_JSONLD_ARTICLE_TYPES = frozenset({"article", "scholarlyarticle", "newsarticle"})

# SITE_UI_COPY_REGRESSION_MARKER: ACS Publications controls within article roots.
# STRUCTURAL_UI_COPY_HOOK: Only publishers' dedicated UI components are removed.
ARTICLE_CONTROLS = (
    ".article__copy, .articleMetrics, .article-tools, .citationTools, "
    ".article_content-leftRail, .article_content-rightRail, .articleCitedByDropzone, "
    ".TermsAndConditionsDropzone3, #sr-fig-viewer-action, .widget-FirstPagePreview, "
    "nav, [role=navigation], .articleHeaderHistoryDropzone, "
    ".widget-ArticleFulltext .pdf-notice, .widget-ArticleDataSupplements .figshare-wrapper, "
    ".widget-ArticleDataSupplements figshare-widget, .fig-orig > .fig-view-orig, "
    ".fig-orig > a.download-slide, .fig-modal > .close-reveal-modal, "
    ".table-wrap > .graphic-wrap > a.fig-view-orig, "
    ".permissionstatement-section-wrapper > .acs-combined-copyright-license, "
    ".permissionstatement-section-wrapper > .copyright-statement, "
    ".permissionstatement-section-wrapper > .license, .article__cc-license"
)
REFERENCE_CONTROLS = (
    ".casAbstract, .casContent, .casRecord, .links-group, .NLM_ref-label, "
    ".refLabel, .referenceLinks, .references__suffix, .citation-links, "
    ".crossref-doi, .adsDoiReference, .xslopenurl, .google-scholar-ref-link"
)


def _extract_jsonld_authors(html_text: str) -> list[str]:
    return extract_jsonld_authors(
        html_text,
        article_types=ACS_JSONLD_ARTICLE_TYPES,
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


def _drop(container, selector):
    for node in container.select(selector):
        if node.parent is not None:
            node.decompose()


def _normalize_math_spacing(container: Tag) -> None:
    # In this Silverchair MathML operator the invisible separator and rspace
    # together encode an explicit math space.
    for operator in container.find_all(lambda node: node.name in {"mo", "mml:mo"}):
        if operator.get_text() == "⁣" and operator.get("rspace"):
            width = operator["rspace"]
            operator.name = (
                "mml:mspace" if operator.name.startswith("mml:") else "mspace"
            )
            operator.clear()
            operator.attrs = {"width": width}


def render_acs_table(node: Tag, *, label: str, caption: str) -> str | None:
    """Group visible source segments and lift coefficient-group expressions once."""
    tables = (
        [node]
        if node.name == "table"
        else [
            table
            for table in node.find_all("table")
            if not has_duplicate_viewer_grid(table)
        ]
    )
    if not tables or (len(tables) == 1 and not tables[0].select("thead [colspan]")):
        return None
    groups = []
    for original in tables:
        table = copy.deepcopy(original)
        prefixes = []
        for cell in table.select("thead [colspan]"):
            if int(cell.get("colspan") or 1) <= 1:
                continue
            expression = render_source_table_cell(cell)
            if not expression:
                continue
            # The header's source span still assigns its short child columns;
            # lift only its repeated text, preserving every column and row.
            prefixes.append(expression)
            cell.clear()
        rows = table_rows(table, render_inline_text=render_source_table_cell)
        headers = table_header_row_count(table, rows)
        normalized = normalize_table(
            _table_rows_to_ir(rows),
            header_row_indices=tuple(range(headers)),
            lift_leading_full_width_groups=False,
        )
        groups.append(
            {
                "headers": list(normalized.headers),
                "rows": [list(row) for row in normalized.rows],
                "_table_prefix_rows": prefixes,
                "table_render_kind": "structured"
                if normalized.is_rectangular
                else "structured_list",
            }
        )
    return "\n".join(
        render_grouped_table_block(
            {
                "heading": f"**{label}**" if label else "",
                "caption": caption,
                "_table_groups": groups,
            }
        )
    ).rstrip()


def _remove_object_copies(body: Tag, source_url: str) -> None:
    # Newer pages wrap each rendition in an extra semantic figure. Both
    # templates bind the two components through the outer Silverchair ID.
    for nested in body.select(".fig-section > figure, .fig-modal > figure"):
        nested.unwrap()
    figures = {str(f["data-id"]): f for f in body.select(".fig-section[data-id]")}
    for modal in body.select(".fig-modal"):
        figure = figures.get(str(modal.get("content-id") or modal.get("id")))
        if figure is None:
            continue
        for selector in (
            ":scope > .fig-label",
            ":scope > .graphic-wrap",
            ":scope > .graphic-bottom",
        ):
            for component in modal.select(selector):
                original = figure.select_one(selector)
                if original is None:
                    figure.append(component.extract())
                    continue
                if component != original:
                    # The graphic-bottom wrapper contains its label and a nested
                    # caption. An extra paragraph can precede a repeated one.
                    caption = original.select_one(":scope > .caption")
                    alternate = component.select_one(":scope > .caption")
                    if caption is not None and alternate is not None:
                        merge_viewer_children(caption, alternate)
                        alternate.replace_with(copy.deepcopy(caption))
                    merge_viewer_children(original, component)
                component.decompose()
        _drop(modal, ":scope > .close-reveal-modal")
        # A paragraph alongside the duplicated components can be an original note.
        modal.unwrap()
    reconcile_table_viewers(body, source_url)
    for modal in body.select(".table-wrap > .table-modal"):
        owner = modal.parent
        for image in modal.select("img[path-from-xml]"):
            if any(
                other.get("path-from-xml") == image["path-from-xml"]
                for other in owner.select(":scope > .fig-graphic img")
            ):
                image.decompose()


def extract_asset_html_scopes(body: Tag, *, source_url: str) -> tuple[str, str]:
    _remove_object_copies(body, source_url)
    supplements: list[str] = []
    for zone in body.select(".widget-ArticleDataSupplements"):
        supplements.extend(
            str(link)
            for link in zone.select(
                ".dataSuppLink a[href], :scope > a.js-download-file-gtm-datalayer-event[href]"
            )
        )
        zone.decompose()
    for visual in body.select(".graphical-abstract"):
        for graphic in visual.select(".fig-graphic"):
            graphic.name = "figure"
            caption = Tag(name="figcaption")
            label = visual.select_one(".graphical-abstract-label")
            caption.string = (
                label.get_text(" ", strip=True) if label else "Visual Abstract"
            )
            graphic.append(caption)
    return str(body), "\n".join(supplements)


def _bibliography(body, source_url):
    references: list[dict[str, Any]] = []
    for node in body.select(".ref-list .ref, ol#references > li"):
        citations = node.select(".mixed-citation, .NLM_citation") or node.select(
            ".ref-body"
        )
        for citation in citations:
            label = _reference_label(node, fallback_index=len(references) + 1)
            _drop(citation, REFERENCE_CONTROLS)
            doi = str(citation.get("data-doi") or "") or _reference_doi(citation)
            for field in citation.select("div"):
                field.name = "span"
            raw = normalize_reference(
                render_retained_text_from_html(citation, source_url=source_url)
            )
            if raw:
                year = citation.select_one(".NLM_year, .year")
                references.append(
                    dict(
                        label=label,
                        raw=raw,
                        doi=doi,
                        year=year.get_text(strip=True)
                        if year
                        else _reference_year(citation, raw),
                    )
                )
            citation.decompose()
        if citations:
            _drop(
                node,
                ":scope > .ref-content > .label, :scope > .ref-content > .ref-label, :scope > .label",
            )
            if node.name == "li" and not node.get_text(strip=True):
                node.decompose()
    return references


def _regions(body: Tag):
    for abstract in body.select(
        ".abstract, .graphical-abstract, .NLM_abstract, [role=doc-abstract]"
    ):
        if not abstract.find_parent(class_="graphical-abstract"):
            abstract["data-paper-fetch-section-kind"] = "abstract"
    for visual in body.select(".graphical-abstract"):
        # Silverchair's nested section is the image area of the labelled abstract.
        inner = visual.select_one(":scope > section.graphicalAbstract")
        if inner is not None:
            inner.name = "div"
            if inner.get("lang") and not visual.get("lang"):
                visual["lang"] = inner["lang"]
    for heading in body.select("h2.abstract-title"):
        sibling = heading.find_next_sibling()
        target = sibling.select_one(".abstract") if sibling else None
        if sibling and sibling.css.match(".abstract"):
            target = sibling
        if target is not None:
            target.insert(0, heading.extract())
    for heading in body.select(
        ":is(h2,h3,h4,h5,h6):is(.backnotes-title,.backreferences-title,.backacknowledgements-title,.backsection-title)"
    ):
        role = "back_matter"
        peers = []
        for peer in heading.next_siblings:
            if isinstance(peer, Tag) and (
                (
                    peer.name in {"h1", "h2", "h3", "h4", "h5", "h6"}
                    and peer.name <= heading.name
                )
                or peer.css.match(".permissionstatement-section-wrapper")
            ):
                break
            peers.append(peer)
        if heading.css.match(".backnotes-title") and any(
            isinstance(p, Tag) and p.select_one("a.supplementary-material-link")
            for p in peers
        ):
            role = "supplementary"
        wrapper = Tag(
            name="section",
            attrs={
                "data-paper-fetch-section-kind": role,
                "data-paper-fetch-source": source_selector(heading),
            },
        )
        heading.wrap(wrapper)
        for peer in peers:
            wrapper.append(peer.extract())
        if heading.css.match(".backreferences-title"):
            heading.decompose()
    for section in body.select(".NLM_sec"):
        section.name = "section"
    for selector, role in (
        (".widget-ArticleDataSupplements", "supplementary"),
        (".NLM_back, .ref-list, ol#references", "back_matter"),
        (".article-metadata-panel", "front_matter"),
    ):
        for zone in body.select(selector):
            zone["data-paper-fetch-section-kind"] = role


def _objects(body, source_url, losses):
    _remove_object_copies(body, source_url)
    _drop(body, ARTICLE_CONTROLS)
    _normalize_math_spacing(body)
    _normalize_display_formula_blocks(body, losses)
    for label in body.select(".formula-wrap > .label"):
        formula = label.find_previous_sibling()
        if formula is not None and formula.has_attr("data-paper-fetch-markdown"):
            # The generated heading already includes this formula's own label.
            number = label.get_text(strip=True).removeprefix("(").removesuffix(")")
            if next(formula.stripped_strings, "") == f"**Equation {number}.**":
                label.decompose()
    _normalize_inline_math_nodes(body, losses)
    _normalize_inline_formula_image_nodes(body, losses)
    for figure in body.select(".fig-section, .fig-modal"):
        # Both renditions use one figure label in the toolbar and another by the caption.
        caption = figure.select_one(".graphic-bottom")
        label = figure.select_one(":scope > .fig-label")
        img = figure.select_one(".graphic-wrap img")
        if img:
            img["alt"] = (
                label.get_text(" ", strip=True) if label else img.get("alt") or "Figure"
            )
            img["data-paper-fetch-inline-alt"] = img["alt"]
            img["data-paper-fetch-inline-src"] = urljoin(
                source_url, str(img.get("data-src") or img.get("src") or "")
            )
        if caption:
            caption.name = "figcaption"
            if lbl := caption.select_one(".fig-label"):
                if label is not None:
                    label.decompose()
                lbl.name = "strong"
                lbl.insert_after(" ")
        figure.name = "figure"
    for graphic in body.select(
        ".graphical-abstract .fig-graphic img, .table-wrap .fig-graphic img"
    ):
        visual = graphic.find_parent(class_="graphical-abstract")
        label = (
            visual.select_one(".graphical-abstract-label")
            if visual
            else graphic.find_parent(class_="table-wrap").select_one(
                ".table-wrap-title .label"
            )
        )
        graphic["alt"] = (
            label.get_text(" ", strip=True).rstrip(".")
            if label
            else graphic.get("alt", "")
        )
        graphic["data-paper-fetch-inline-alt"] = graphic["alt"]
        graphic["data-paper-fetch-inline-src"] = urljoin(
            source_url, str(graphic.get("data-src") or graphic.get("src") or "")
        )
    for wrapper in body.select(".table-wrap"):
        title = wrapper.select_one(":scope > .table-wrap-title")
        label = (
            render_retained_text_from_html(
                title.select_one(".label"), source_url=source_url
            )
            if title
            else ""
        )
        caption = (
            render_retained_text_from_html(
                title.select_one(".caption"), source_url=source_url
            )
            if title
            else ""
        )
        tables = wrapper.find_all("table")
        if tables:
            block = render_acs_table(wrapper, label=label, caption=caption)
            if not block:
                block = render_table_markdown(
                    tables[0],
                    label=label,
                    caption=caption,
                    render_inline_text=render_source_table_cell,
                )
            rendered = Tag(name="p", attrs={"data-paper-fetch-markdown": "1"})
            rendered.string = block
            tables[0].replace_with(rendered)
            for table in tables[1:]:
                table.decompose()
            if title:
                title.decompose()
        elif title:
            title.name = "p"
            title["data-paper-fetch-markdown"] = "1"
            title.string = " ".join(
                filter(None, (f"**{label}**" if label else "", caption))
            )
        for note in wrapper.select(".table-wrap-foot > .fn"):
            text = render_retained_text_from_html(note, source_url=source_url)
            note.name = "p"
            note["data-paper-fetch-markdown"] = "1"
            note.string = text


def _article_root(soup):
    current = soup.select_one(".article-body")
    if current is not None:
        return current
    legacy = soup.select_one(
        '[property="articleBody"], #articleBody, .hlFld-Fulltext, .article_content'
    )
    if legacy is not None:
        return legacy.find_parent("article") or legacy
    return soup.select_one("article:not(figshare-widget article)")


def refine_selected_container(node, **_kwargs):
    root = node
    while root.parent is not None:
        root = root.parent
    return _article_root(root) or node


def extract_source_markdown(soup, source_url, *, title, metadata, html_text):
    body = _article_root(soup)
    if body is None:
        raise HtmlExtractionFailure(
            "article_container_not_found", "ACS article container is missing."
        )
    mark_source_selectors(body)
    if heading := body.select_one("h1"):
        _drop(heading, ".article__copy")
        if (metadata or {}).get("title") is None:
            title = " ".join(heading.stripped_strings)
        if normalize_text(heading.get_text(" ", strip=True)) == title:
            heading.decompose()
    if not (metadata or {}).get("title") and (
        heading := soup.select_one("article > h1:has(.article__copy)")
    ):
        _drop(heading, ".article__copy")
        title = normalize_text(heading.get_text(" ", strip=True))
    for link in body.select("a[href]"):
        if not str(link["href"]).startswith(("#", "javascript:")):
            link["href"] = urljoin(source_url, str(link["href"]))
    sections = author_card_sections(soup, source_url)
    top = body.find_parent(class_="content-inner-wrap")
    if top:
        for foot in top.select(":scope > .widget-ArticleTopInfo .wi-footnotes"):
            mark_source_selectors(foot)
            sections.extend(
                render_source_sections(foot, kind="front_matter", source_url=source_url)
            )
    asset_body, asset_supplement = extract_asset_html_scopes(
        copy.deepcopy(body), source_url=source_url
    )
    assets = scoped_asset_extractor(
        asset_body,
        source_url,
        asset_profile="all",
        supplementary_html_text=asset_supplement,
    )
    for link in body.select("a.xref-bibr[ref-data-modal-source-id]"):
        ids = link["ref-data-modal-source-id"].split()
        if len(ids) < 2:
            continue
        targets = {}
        for identity in ids:
            owner = body.find(attrs={"data-content-id": identity}) or body.find(
                id=identity
            )
            label = (
                owner.select_one(".ref-label, .ref-content > .label") if owner else None
            )
            if label and (
                number := re.fullmatch(r"\(?([0-9]+)\)?\.?", label.get_text(strip=True))
            ):
                targets[number[1]] = owner.get("id") or identity
        for string in list(link.strings):
            for piece in re.split(r"(\d+)", str(string)):
                if piece in targets:
                    anchor = Tag(
                        name="a",
                        attrs={"href": urljoin(source_url, "#" + targets[piece])},
                    )
                    anchor.string = piece
                    string.insert_before(anchor)
                elif piece:
                    string.insert_before(piece)
            string.extract()
        link.unwrap()
    references = _bibliography(body, source_url)
    _drop(
        body,
        ".refs-header-label:has(+ ol#references) > h2, .refs-header-label:has(+ ol#references) > .references-count",
    )
    _regions(body)
    losses = SemanticLosses()
    _objects(body, source_url, losses)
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
    diagnostics = HtmlQualityAssessor("acs").assess(
        markdown,
        dict(metadata or {}),
        title=title,
        final_url=source_url,
        html_text=html_text,
        confirmed_body_sections=evidence,
    )
    capture_formula_diagnostics(losses, count_fallbacks=True)
    payload.update(
        references=references,
        extracted_assets=assets,
        extracted_authors=extract_authors(html_text),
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


def scoped_asset_extractor(
    body_html_text: str,
    source_url: str,
    **kwargs: Any,
) -> list[dict[str, str]]:
    # Silverchair also embeds chemical graphics in table wrappers, outside
    # .fig-section. Expose those nodes only in the asset-discovery copy; the
    # article's table markup and signed image URLs remain unchanged.
    soup = BeautifulSoup(body_html_text, choose_parser())
    table_graphics: dict[str, tuple[str, str]] = {}
    for graphic in soup.select(".table-wrap .fig-graphic[id]"):
        if graphic.find_parent(class_="table-modal") is None:
            wrapper = graphic.find_parent(class_="table-wrap")
            label = wrapper.select_one(".table-wrap-title .label")
            caption = wrapper.select_one(".table-wrap-title .caption")
            heading = label.get_text(" ", strip=True).rstrip(".") if label else ""
            if not heading or len(wrapper.select(".fig-graphic[id]")) > 1:
                heading = f"{heading or 'Table graphic'} ({graphic['id']})"
            table_graphics[str(graphic["id"])] = (
                heading,
                caption.get_text(" ", strip=True) if caption else heading,
            )
            graphic.name = "figure"

    # Extract within each source object. Two figures may use the same
    # rendition URL, while the label and caption belong to each one's owner.
    soup = BeautifulSoup(
        promote_silverchair_srcset_originals(str(soup)), choose_parser()
    )
    assets = []
    for owner in soup.select(".fig-section, .fig-modal, figure, .js-fig-section"):
        if owner.find_parent(["figure"]) or owner.find_parent(class_="fig-section"):
            continue
        owner_id = owner.get("data-id") or owner.get("id") or source_selector(owner)
        images = [
            image for image in owner.select("img") if not _image_is_formula_asset(image)
        ]
        for i, asset in enumerate(
            _figure_assets_from_soup_node(owner, soup, source_url), 1
        ):
            asset["anchor_key"] = f"acs:figure:{owner_id}:{i}"
            if images and (src := images[int(asset["asset_order"])].get("src")):
                asset["source_href"] = str(src)
                asset["source_page_url"] = source_url
            if info := table_graphics.get(asset.get("dom_id", "")):
                asset["heading"], asset["caption"] = info
            assets.append(asset)
    assets.extend(extract_formula_assets(str(soup), source_url))
    if kwargs.get("asset_profile") == "all":
        supplements = BeautifulSoup(
            kwargs.get("supplementary_html_text") or "", choose_parser()
        )
        for link in supplements.select("a[href]"):
            for asset in extract_supplementary_assets(str(link), source_url):
                asset["anchor_key"] = "acs:supplement:" + source_selector(link)
                assets.append(asset)
    return assets

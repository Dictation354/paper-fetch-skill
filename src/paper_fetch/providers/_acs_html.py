"""ACS provider-owned browser-workflow rules."""

from __future__ import annotations

import copy
import re
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import Tag

from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.html.viewers import merge_viewer_children
from ..extraction.markdown_render.sections import (
    BodyEvidence,
    mark_source_selectors,
    render_source_sections,
    source_section_payload,
    source_selector,
)
from ..quality.html_availability import (
    assess_html_fulltext_availability,
    require_source_html_fulltext,
)
from ._html_authors import (
    meta_jsonld_author_pipeline,
)
from ._html_references import _reference_label
from ._silverchair_authors import author_card_sections
from ._silverchair_figures import mark_viewer, prepare_figures
from ._silverchair_references import citation_entry, citation_identifier
from ._silverchair_tables import (
    prepare_silverchair_tables,
    reconcile_table_viewers,
)

ACS_JSONLD_ARTICLE_TYPES = frozenset({"article", "scholarlyarticle", "newsarticle"})

# SITE_UI_COPY_REGRESSION_MARKER: ACS Publications controls within article roots.
# STRUCTURAL_UI_COPY_HOOK: Only publishers' dedicated UI components are removed.
ARTICLE_CONTROLS = (
    ".article-tools > button, "
    ".article_content-leftRail, .article_content-rightRail, .articleCitedByDropzone, "
    ".TermsAndConditionsDropzone3, #sr-fig-viewer-action, .widget-FirstPagePreview, "
    "nav, [role=navigation], .articleHeaderHistoryDropzone, "
    ".widget-ArticleFulltext .pdf-notice, .widget-ArticleDataSupplements .figshare-wrapper, "
    ".widget-ArticleDataSupplements figshare-widget, .fig-modal > .close-reveal-modal, "
    ".table-wrap > .graphic-wrap > a.fig-view-orig, "
    ".permissionstatement-section-wrapper > .acs-combined-copyright-license, "
    ".permissionstatement-section-wrapper > .copyright-statement, "
    ".permissionstatement-section-wrapper > .license, .article__cc-license"
)
REFERENCE_CONTROLS = (
    ".casAbstract, .casContent, .casRecord, .links-group, .NLM_ref-label, "
    ".refLabel, .referenceLinks, .references__suffix, .citation-links, "
    ".google-scholar-ref-link"
)


_AUTHOR_PIPELINE = meta_jsonld_author_pipeline(ACS_JSONLD_ARTICLE_TYPES)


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


def _viewer_citation_spans(body: Tag):
    for table in body.select(".table-wrap > .table-modal > table"):
        for link in table.select(
            'xref[ref-type=bibr][specific-use="ref-style=base-text"]'
        ):
            yield link, link
        # A cell listing several citations has one pair of parentheses for
        # the whole list. Independent base-text citations each have their own.
        for cell in table.select("td:has(> xref)"):
            links = cell.select(":scope > xref[ref-type=bibr][rid]:not([specific-use])")
            if len(links) > 1 and cell.get_text(strip=True) == ",".join(
                link.get_text(strip=True) for link in links
            ):
                yield links[0], links[-1]


def _remove_object_copies(body: Tag, source_url: str) -> None:
    # Newer pages wrap each rendition in an extra semantic figure. Both
    # templates bind the two components through the outer Silverchair ID.
    figures = {str(f["data-id"]): f for f in body.select(".fig-section[data-id]")}
    for modal in body.select(".fig-modal"):
        figure = figures.get(str(modal.get("content-id") or modal.get("id")))
        if figure is None:
            continue
        mark_viewer(figure, modal)
        figure = figure.find("figure", recursive=False) or figure
        for nested in modal.select(":scope > figure"):
            nested.unwrap()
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
    # The inline ACS grid prints parentheses outside a citation link. Its
    # viewer encodes them in the style of an XML xref. Compare that display
    # form only, keeping the source text if the viewer has a distinct grid.
    punctuation = []
    for first, last in _viewer_citation_spans(body):
        punctuation.extend(first.insert_before("("))
        punctuation.extend(last.insert_after(")"))
    reconcile_table_viewers(body, source_url)
    for mark in punctuation:
        if not mark.decomposed:
            mark.extract()
    for modal in body.select(".table-wrap > .table-modal"):
        owner = modal.parent
        for image in modal.select("img[path-from-xml], img[src]"):
            field = "path-from-xml" if image.get("path-from-xml") else "src"
            if any(
                image.get(field) and other.get(field) == image[field]
                for other in owner.select(":scope > .fig-graphic img")
            ):
                image.decompose()


def _remove_citation_tools(citation: Tag) -> None:
    # Some legacy lookups target the issue. Keep the publication's printed
    # article DOI and any sibling text, even when a lookup points elsewhere.
    if not citation.select_one(":scope > .pub-id-doi > a[href]"):
        return
    for control in citation.select(
        ":scope > .crossref-doi > a:not([href]), :scope > .crossref-doi.js-ref-link > a[href]"
    ):
        if control.get_text(strip=True) == "Crossref" and (
            not control.has_attr("href")
            or urlsplit(control["href"]).hostname == "dx.doi.org"
        ):
            control.decompose()
    for control in citation.select(":scope > .adsDoiReference.hide > a[href]"):
        target = urlsplit(control["href"])
        if (
            target.hostname == "adsabs.harvard.edu"
            and "qsearch" in parse_qs(target.query)
            and control.get_text(strip=True) == "Search ADS"
        ):
            control.decompose()
    for control in citation.select(
        ":scope > .xslopenurl.empty-target .inst-open-url-holders > a[href]"
    ):
        if (
            "rft_id" in parse_qs(urlsplit(control["href"]).query)
            and control.get_text(strip=True) == "OpenURL"
        ):
            control.decompose()


def _bibliography(body, source_url):
    references: list[dict[str, Any]] = []
    for node in body.select(".ref-list .ref"):
        citations = node.select(".mixed-citation") or node.select(".ref-body")
        for citation in citations:
            label = _reference_label(node, fallback_index=len(references) + 1)
            raw_id = citation_identifier(citation)
            _remove_citation_tools(citation)
            _drop(citation, REFERENCE_CONTROLS)
            if entry := citation_entry(
                citation, source_url, raw_id=raw_id, label=label
            ):
                references.append(entry)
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
    for abstract in body.select(".abstract, .graphical-abstract, [role=doc-abstract]"):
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
    for selector, role in (
        (".widget-ArticleDataSupplements", "supplementary"),
        (".ref-list", "back_matter"),
        (".article-metadata-panel", "front_matter"),
    ):
        for zone in body.select(selector):
            zone["data-paper-fetch-section-kind"] = role


def _objects(body, source_url):
    _remove_object_copies(body, source_url)
    _drop(body, ARTICLE_CONTROLS)
    _normalize_math_spacing(body)
    graphics = {}

    def bind_table_graphic(owner: Tag, image: Tag, asset: dict[str, Any]) -> bool:
        if not owner.css.match(".table-wrap > .fig-graphic"):
            return False
        wrapper = owner.parent
        if (
            not wrapper.select_one(":scope > .table-overflow > table")
            or len(wrapper.select(":scope > .fig-graphic")) != 1
        ):
            return False
        # A reaction scheme belongs to the table alongside its data grid.
        # Keep the image locator, but let the table supply the object identity.
        asset.pop("anchor_key", None)
        graphics[id(wrapper)] = image, asset
        return True

    prepare_figures(
        body,
        source_url,
        figure_key=lambda key, ordinal: f"acs:figure:{key}:{ordinal}",
        bind_table_graphic=bind_table_graphic,
    )
    _drop(body, ".fig-orig > .fig-view-orig, .fig-orig > a.download-slide")
    prepare_silverchair_tables(body, source_url, graphics=graphics)


def prepare_citation_links(soup: Tag, source_url: str) -> None:
    from ..extraction.html.object_links import prepare_retained_object_links

    aliases = {}
    for citation in soup.select(".ref-list [data-content-id] .mixed-citation[id]"):
        owner = citation.find_parent(attrs={"data-content-id": True})
        aliases[str(owner["data-content-id"])] = str(citation["id"])
    prepare_retained_object_links(soup, source_url, aliases=aliases)


def _equal_contribution_note(text: str) -> bool:
    # Initials describe the type of note. Only the card links identify its authors.
    return bool(
        re.match(
            r"(?:(?:[A-Z]\.)+, )+and (?:[A-Z]\.)+ contributed equally"
            r"(?:\.$| to this work\.(?: |$))",
            text,
        )
    )


def extract_source_markdown(soup, source_url, *, title, metadata, html_text):
    body = soup.select_one(".article-body")
    if body is None:
        raise HtmlExtractionFailure(
            "article_container_not_found", "ACS article container is missing."
        )
    mark_source_selectors(body)
    for link in body.select("a[href]"):
        if not str(link["href"]).startswith(("#", "javascript:")):
            link["href"] = urljoin(source_url, str(link["href"]))
    sections, attribution = author_card_sections(
        soup, source_url, extra_equal_note=_equal_contribution_note
    )
    top = body.find_parent(class_="content-inner-wrap")
    if top:
        for foot in top.select(":scope > .widget-ArticleTopInfo .wi-footnotes"):
            mark_source_selectors(foot)
            sections.extend(
                render_source_sections(foot, kind="front_matter", source_url=source_url)
            )
    references = _bibliography(body, source_url)
    _regions(body)
    _objects(body, source_url)
    evidence: list[BodyEvidence] = []
    sections.extend(
        render_source_sections(
            body,
            source_url=source_url,
            evidence=evidence,
        )
    )
    markdown, payload = source_section_payload(sections, title=title)
    diagnostics = assess_html_fulltext_availability(
        markdown,
        dict(metadata or {}),
        provider="acs",
        title=title,
        final_url=source_url,
        html_text=html_text,
        confirmed_body_sections=evidence,
    )
    payload.update(
        references=references,
        attribution=attribution,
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

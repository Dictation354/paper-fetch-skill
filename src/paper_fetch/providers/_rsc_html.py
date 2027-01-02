"""Silverchair article, reference, and asset scopes for RSC journals."""

from __future__ import annotations

import re
from collections.abc import Mapping
from copy import deepcopy
from typing import Any
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, NavigableString, Tag

from ..extraction.html._metadata import parse_html_metadata, raw_html_meta_values
from ..extraction.html.assets.silverchair import silverchair_download_image_url
from ..extraction.html.object_links import prepare_retained_object_links
from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.html.viewers import merge_viewer_children
from ..extraction.markdown_render.sections import (
    BodyEvidence,
    mark_source_selectors,
    prepend_generated_heading,
    render_retained_text_from_html,
    render_source_sections,
    source_section_payload,
    source_selector,
)
from ..extraction.rich_text import read_blocks, source_ref
from ..extraction.source_ledger import (
    current_sources,
    editable_html,
    html_document,
)
from ..models.attribution import AffiliationRecord, AuthorRecord
from ..models.segments import segment_text
from ..publisher_identity import extract_doi, extract_doi_from_url, normalize_doi
from ..quality.html_availability import (
    assess_html_fulltext_availability,
    require_source_html_fulltext,
)
from ..reason_codes import (
    ABSTRACT_ONLY,
    IDENTITY_MISMATCH,
    INSUFFICIENT_BODY,
    METADATA_ONLY,
)
from ..rsc_url import is_rsc_main_pdf, is_rsc_silverchair_article, rsc_legacy_doi
from ._attribution import byline_payload, published_title
from ._silverchair_authors import author_card_sections
from ._silverchair_figures import mark_viewer, prepare_figures
from ._silverchair_references import citation_entry, citation_identifier
from ._silverchair_tables import (
    _field_signature,
    prepare_silverchair_tables,
    reconcile_table_viewers,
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
_FORMULA_FILENAME = re.compile(r"-(t\d+)\.", re.I)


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


def finish_html_review(
    candidates: list[str], page: BrowserFetchedHtml, *, accepted: bool, reason: str
) -> tuple[BrowserFetchedHtml, list[str]]:
    if accepted:
        return page, []
    doi = extract_doi_from_url(candidates[-1]) if candidates else None
    if doi and pdf_candidates_from_html(page.html, page.final_url, doi=doi):
        return page, []
    if page.source_url in candidates:
        return page, candidates[candidates.index(page.source_url) + 1 :]
    return page, []


def _owns_section_content(heading: Tag) -> bool:
    panel = heading.find_next_sibling()
    return bool(
        heading.get("id")
        and panel
        and any(
            node.get("data-section-parent-id") == heading["id"]
            for node in panel.select(":scope > .article-section-wrapper")
        )
    )


def _missing_article_tail(soup: BeautifulSoup, body: Tag) -> bool:
    """The article outline names the missing final sections and bibliography."""
    if body.select_one(
        ".permissionstatement-section-wrapper, .footnote-section-wrapper"
    ):
        return False
    citations = soup.select("head meta[name=citation_reference]")
    links = body.select("a.xref-bibr[data-modal-source-id]")
    if not citations or not links:
        return False
    if body.select_one(".js-splitview-ref-list .ref"):
        # Some browser snapshots stop inside the bibliography. Require an
        # exact prefix of the IDs actually cited, plus an absent title note.
        listed = [
            item["data-content-id"]
            for item in body.select(".js-splitview-ref-list [data-content-id]")
        ]
        cited = {key for link in links for key in link["data-modal-source-id"].split()}
        expected = [f"cit{i}" for i in range(1, len(citations) + 1)]
        return (
            0 < len(listed) < len(expected)
            and listed == expected[: len(listed)]
            and cited == set(expected)
            and any(
                note["data-open"] == note["reveal-id"]
                and not body.find(id=note["data-open"])
                for note in soup.select(
                    "h1.wi-article-title sup > a.xref-fn[data-open][reveal-id]"
                )
            )
        )
    headings = {node["id"] for node in body.select(".jumplink-heading[id]")}
    for outline in soup.select(".widget-ArticleJumpLinks .jumplink-list"):
        links = [
            link
            for link in outline.select(
                ":scope > .section-jump-link > .section-jump-link__link-wrap "
                "> a.jumplink.scrollTo[href]"
            )
            if re.fullmatch(r"#\d+", link["href"])
        ]
        if not links or not links[-1].parent.parent.css.match(
            ".backreferences-section-jumplink"
        ):
            continue
        matched = [link["href"][1:] in headings for link in links]
        if not matched[0] or matched[-1]:
            continue
        first_missing = matched.index(False)
        item = links[first_missing].parent.parent
        if item.css.match(".section-section-jumplink") and not any(
            matched[first_missing:]
        ):
            return True
    return False


def _reconcile_tables(body: Tag, source_url: str) -> None:
    # A viewer can use an anchored XML graphic where the corresponding HTML
    # cell has a jumplink containing an image. Compare copies only, so any
    # differing cell retains the entire original viewer grid.
    paired = {}
    for viewer in body.select(
        ".table-wrap > .table-overflow + .table-modal > table:has(graphic, inline-graphic)"
    ):
        primary = viewer.parent.find_previous_sibling().find("table", recursive=False)
        if not primary:
            continue
        for cell, mirror in zip(
            primary.select("th,td"), viewer.select("th,td"), strict=False
        ):
            if cell.name == mirror.name == "td" and mirror.find("inline-graphic"):
                images = cell.select(":scope > img.content-image[path-from-xml]")
                equivalents = mirror.select(":scope > inline-graphic[id][href]")
                if len(images) == len(equivalents):
                    for image, alt_image in zip(images, equivalents, strict=True):
                        filename = image["path-from-xml"]
                        if (
                            (formula := _FORMULA_FILENAME.search(filename))
                            and alt_image["id"] == "ug" + formula[1]
                            and alt_image["href"] == filename
                            and (
                                label := alt_image.select_one(
                                    ":scope > alt-text:only-child"
                                )
                            )
                            and not label.find(True)
                            and alt_image.get_text(strip=True)
                            == label.get_text(strip=True)
                            == image.get("alt")
                        ):
                            image["class"].append("inline-formula")
                continue
            image = cell.select_one(
                ":scope > .fig-graphic[id] > a.jumplink-placeholder[data-filename] "
                "> img.content-image[path-from-xml]"
            )
            graphic = mirror.select_one(
                ":scope > graphic[position=anchor][id][href]:only-child"
            )
            if (
                image
                and graphic
                and graphic["id"] == image.parent.parent["id"]
                and graphic["href"]
                == image.parent["data-filename"]
                == image["path-from-xml"]
                and (alt := graphic.select_one(":scope > alt-text:only-child"))
                and not alt.find(True)
                and graphic.get_text(strip=True)
                == alt.get_text(strip=True)
                == image.get("alt")
            ):
                comparison = deepcopy(mirror)
                comparison.graphic.replace_with(deepcopy(image))
                paired[id(mirror)] = comparison
    reconcile_table_viewers(
        body,
        source_url,
        viewer_cell_key=lambda cell, url: _field_signature(
            paired.get(id(cell), cell), url
        ),
    )


def _prepare_objects(body: Tag, source_url: str) -> None:
    # The same empty slot precedes native MathML and its rendered MathJax form.
    for slot in body.select(".article-section-wrapper span.mathFormula"):
        following = slot.next_sibling
        if (
            slot.contents
            or slot.get("class") != ["mathFormula"]
            or slot.attrs.keys() - {"class", "data-paper-fetch-path"}
            or not isinstance(following, Tag)
        ):
            continue
        if following.name == "math":
            symbol = following.select_one(
                ":scope > mi:only-child, :scope > mrow:only-child > mover[accent=true]:only-child "
                "> mrow:has(> mtext) + mo"
            )
        elif following.css.match("mjx-container.MathJax"):
            symbol = following.select_one(
                ":scope > mjx-math[aria-hidden=true] + mjx-assistive-mml > math"
            )
            # A literal base character in the hidden layout would otherwise
            # be read as prose immediately before the accented expression.
            glyphs = following.select(
                ":scope > mjx-math[aria-hidden=true] mjx-mover mjx-mtext > mjx-utext"
            )
            bases = symbol.select("mover[accent=true] mtext") if symbol else []
            if (
                len(glyphs) == len(bases) == 1
                and not glyphs[0].find(True)
                and glyphs[0].string
                and glyphs[0].string == bases[0].string
            ):
                glyphs[0].decompose()
        else:
            continue
        if symbol and symbol.get_text(strip=True):
            slot.decompose()
    for formula in body.select(".formula-wrap[content-id] > .disp-formula[id]"):
        identity = str(formula.parent["content-id"])
        if formula["id"] == f"jumplink-{identity}":
            formula["data-paper-fetch-reference-targets"] = (
                f"{identity} {formula['id']}"
            )
    # Images already have immutable source paths. A second CSS address on a
    # caption image would turn equivalent primary and modal captions into two.
    for obj in body.select(".fig-section, figure"):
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
        mark_viewer(original_figure, modal)
        for nested in [original_figure, modal]:
            for inner in nested.select(":scope > figure"):
                inner.unwrap()
        for selector in [":scope > .fig-label", ":scope > .fig-caption"]:
            primary, alternate = (
                original_figure.select(selector),
                modal.select(selector),
            )
            if len(primary) == len(alternate) == 1:
                merge_viewer_children(primary[0], alternate[0])
                alternate[0].decompose()
        paths = {
            str(image.get("path-from-xml") or _content_image_url(image, source_url))
            for image in original_figure.select(":scope > .graphic-wrap img")
        }
        for image in modal.select(":scope > .graphic-wrap img"):
            identity = str(
                image.get("path-from-xml") or _content_image_url(image, source_url)
            )
            if identity and identity in paths:
                link = image.parent
                image.decompose()
                if (
                    link.css.match("a.fig-link")
                    and not link.find(True)
                    and not link.get_text(strip=True)
                ):
                    link.decompose()
    _reconcile_tables(body, source_url)
    for image in body.select("img.content-image"):
        if url := _content_image_url(image, source_url):
            image["src"] = url
        filename = str(image.get("path-from-xml") or "")
        if not (formula := _FORMULA_FILENAME.search(filename)):
            continue
        parent = image.parent
        if parent.css.match("p, .block-child-p") or (
            parent.css.match("h4.section-title") and _owns_section_content(parent)
        ):
            image["class"].append("inline-formula")
        elif (
            image.css.match(
                ".article-section-wrapper > p + .fig-graphic[id] > "
                "a.jumplink-placeholder[data-sectionid] > img.js-graphic-position-anchor"
            )
            and parent["data-sectionid"] + "-content" == parent.parent.parent.get("id")
            and parent.get("data-filename") == filename
            and parent.parent["id"] == "ug" + formula[1]
        ):
            # An unnumbered display retains the same graphic and source IDs as
            # a numbered equation, but has no surrounding .formula-wrap.
            image["class"].append("disp-formula")


def _prepare_links(soup: BeautifulSoup, source_url: str) -> None:
    for link in soup.select(f"{SUPPLEMENT_SELECTOR} .dataSuppLink a[href]"):
        link["data-paper-fetch-href"] = link["href"]
        link["data-paper-fetch-source"] = source_selector(link)
    for caption in soup.select(
        f"{SUPPLEMENT_SELECTOR} .dataSuppLink a[href] > div.caption, "
        ".table-wrap-foot .fn a[href] > div.caption"
    ):
        caption.name = "span"
        for title in caption.select(":scope > div.title"):
            title.name = "span"
        for wrapper in (caption.parent, caption):
            for space in wrapper.find_all(string=True, recursive=False):
                if not space.strip() and (
                    space.previous_sibling is None or space.next_sibling is None
                ):
                    space.extract()
    prepare_retained_object_links(soup, source_url)


def _content_image_url(image: Tag, source_url: str) -> str:
    candidate = image.get("data-src") or image.get("src")
    if not candidate:
        return ""
    url = urljoin(source_url, str(candidate))
    parts = urlsplit(url)
    if parts.scheme in {"http", "https"} and not parts.path.endswith("/preloader.gif"):
        return url
    return ""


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
        raw_id = citation_identifier(citation)
        for link in citation.select(
            ".citation-links > :is(.google-scholar-ref-link, .crossref-doi, "
            ".adsDoiReference, .ref-web-of-science, .pub-id) > a[href]"
        ):
            if link.get_text(strip=True) in {
                "Google Scholar",
                "Crossref",
                "Search ADS",
                "Web of Science",
                "PubMed",
            }:
                link.decompose()
        for note in citation.select(":scope > .ref-note"):
            note.insert_before(" ")
            note.insert_after(" ")
        item = citation_entry(
            citation,
            source_url,
            raw_id=raw_id,
            label="".join(label.stripped_strings) if label else "",
        )
        if item:
            intro = None
            if id(entry) in intros:
                group, paragraphs = intros[id(entry)]
                intro = (
                    "\n\n".join(
                        segment_text(block)
                        for p in paragraphs
                        for block in read_blocks(p, source_url=source_url)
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
            item["group_intro"] = intro
            references.append(item)
            citation.decompose()
            if label:
                label.decompose()
    return references


def _prepare_profiles(body: Tag) -> None:
    # Portraits and biographies share the acknowledgements panel but have
    # their own paired parent IDs and no heading.
    for panel in body.select(".backacknowledgements-title[id] + div"):
        heading = panel.find_previous_sibling()
        boundary = panel.find_next_sibling()
        if not (
            _owns_section_content(heading)
            and boundary
            and boundary.css.match(".backreferences-title")
        ):
            continue
        for card in panel.select(
            ":scope > .article-section-wrapper[data-section-parent-id]"
        ):
            key = card["data-section-parent-id"]
            bio = card.find_next_sibling()
            portrait = card.select_one(
                ":scope > .fig-graphic[id] > a.jumplink-placeholder[data-sectionid][data-filename] "
                "> img.content-image[path-from-xml]"
            )
            caption = card.select_one(
                ":scope > .fig-graphic + .caption.graphic-caption"
            )
            if (
                key not in {"", "0", heading["id"]}
                and bio
                and bio.css.match(".article-section-wrapper")
                and bio.get("data-section-parent-id") == key
                and bio.select_one(":scope > p")
                and portrait
                and portrait.parent["data-sectionid"] + "-content" == card.get("id")
                and portrait.parent["data-filename"] == portrait["path-from-xml"]
                and caption
                and caption.find("p", recursive=False)
            ):
                figure = portrait.parent.parent
                figure.name = "figure"
                figure["data-paper-fetch-object-region"] = "back_matter"
                figure.append(caption.extract())
                card["data-paper-fetch-section-kind"] = "back_matter"
                card["data-paper-fetch-independent"] = "1"
                card.append(bio.extract())


def _prepare_sections(body: Tag, soup: BeautifulSoup) -> None:
    _prepare_profiles(body)
    # A communication can start with an untitled section. Its source parent
    # ends before the next top-level section, which is a sibling.
    for first in body.select(
        ".widget-items > .article-metadata-panel + .article-section-wrapper[data-section-parent-id]"
    ):
        key = first["data-section-parent-id"]
        if (
            key in {"", "0"}
            or not first.find("p", recursive=False)
            or body.find(id=key)
        ):
            continue
        group = []
        for sibling in first.find_next_siblings():
            if (
                sibling.css.match(".article-section-wrapper")
                and sibling.get("data-section-parent-id") == key
            ) or sibling.css.match(".text-break:empty"):
                group.append(sibling)
                continue
            if sibling.css.match(
                "h2.section-title.jumplink-heading"
            ) and _owns_section_content(sibling):
                scope = soup.new_tag(
                    "section", attrs={"data-paper-fetch-source": source_selector(first)}
                )
                first.wrap(scope)
                scope.extend(group)
            break
    # A single Footnotes heading can be followed by one wrapper per note.
    for panel in body.select(".footnote-section-wrapper + .footnote-section-wrapper"):
        preceding = panel.find_previous_sibling()
        if (
            preceding.select_one(":scope > h2.footNotes-section-title")
            and panel.select_one(":scope > .fn[content-id]")
            and not panel.find(["h2", "h3", "h4", "h5", "h6"])
        ):
            preceding.extend(list(panel.contents))
            panel.decompose()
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
            prepend_generated_heading(node, node, "Abstract")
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
            elif h.css.match(
                ".backacknowledgements-title, .backsection-title, .backreferences-title"
            ):
                roles[id(h)] = "back_matter"
            if h.css.match(
                ".dataavailabilitystatement-title, .backacknowledgements-title"
            ):
                # The older template can omit contributions or data availability.
                boundary = h
                for label in ("conflicts of interest", "author contributions"):
                    panel = boundary.find_previous_sibling()
                    title = panel and panel.find_previous_sibling()
                    if not (
                        title
                        and title.css.match("h2.section-title.jumplink-heading")
                        and title.get("data-section-title", "").casefold() == label
                        and _owns_section_content(title)
                    ):
                        break
                    roles[id(title)] = "back_matter"
                    boundary = title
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


def _citation_byline(page: Tag) -> dict:
    """In the cardless edition each citation_author precedes its own institutions."""
    people: list[AuthorRecord] = []
    units = []
    for name in page.select("head > meta[name=citation_author][content]"):
        key = source_ref(name, "author").node_path
        person = AuthorRecord(key, name["content"], len(people), source_selector=key)
        people.append(person)
        unit = name.find_next_sibling()
        while unit and unit.css.match(
            "meta[name=citation_author_institution][content]"
        ):
            address = source_ref(unit, "affiliation").node_path
            units.append(AffiliationRecord(address, None, unit["content"], address))
            person.affiliation_ids.append(address)
            unit = unit.find_next_sibling()
    return byline_payload(people, units)


def extract_markdown(
    html_text: str, source_url: str, *, metadata: Mapping[str, Any]
) -> tuple[str, dict[str, Any]]:
    with html_document(
        "rsc",
        html_text,
        source_url,
        article_id=str((metadata or {}).get("doi") or ""),
        route="browser_html",
    ):
        return _extract(html_text, source_url, metadata=metadata)


def _extract(
    html_text: str, source_url: str, *, metadata: Mapping[str, Any]
) -> tuple[str, dict[str, Any]]:
    html_metadata = parse_html_metadata(html_text, source_url)
    doi = normalize_doi(metadata.get("doi")) or citation_doi(html_metadata)
    if not doi or not article_matches(html_metadata, source_url, doi):
        raise HtmlExtractionFailure(
            IDENTITY_MISMATCH, "The RSC article page does not match the requested DOI."
        )
    soup = editable_html(html_text)
    body = soup.select_one(FULLTEXT_SELECTOR)
    missing_tail = body is not None and _missing_article_tail(soup, body)
    _prepare_links(soup, source_url)
    if body is None:
        body = soup.select_one(
            ".article-body section.abstract, .article-body .abstractSection, .article-body .article-abstract"
        )
    supplements = soup.select_one(SUPPLEMENT_SELECTOR)
    for item in soup.select(".metadata-funding .award-group-info > ul > li"):
        codes = item.select(":scope > div.award-id")
        if len(codes) > 1 and all(
            str(code.previous_sibling).strip() == "," for code in codes[1:]
        ):
            for code in codes:
                code.name = "span"
    sections, attribution = author_card_sections(soup, source_url)
    if original := soup.select_one(
        ".widget-ArticleTopInfo h1.wi-article-title[id]:has(sub, sup)"
    ):
        heading = deepcopy(original)
        for icon in heading.select(
            ":scope > span[data-resource-id-access] > .js-access-icon-placeholder"
        ):
            icon.decompose()
        for note in heading.select(":scope > sup > a.xref-fn[data-open][reveal-id]"):
            if note["data-open"] == note["reveal-id"]:
                note.decompose()
        formatted = render_retained_text_from_html(
            heading, source_url=source_url
        ).strip()
        attribution.update(
            published_title(soup, heading, metadata, formatted=formatted)
        )
    if not attribution.get("author_records"):
        attribution.update(_citation_byline(soup))
    notes = soup.select(".widget-ArticleTopInfo .wi-footnotes .article-footnote")
    if body is None and supplements is None and not notes:
        raise HtmlExtractionFailure(
            "article_container_not_found",
            "The RSC page does not expose an article region.",
        )
    references = []
    sources = current_sources.get()
    assert sources and sources.registry
    evidence: list[BodyEvidence] = []
    for note in notes:
        sections.extend(
            render_source_sections(note, kind="front_matter", source_url=source_url)
        )
    if body is not None:
        mark_source_selectors(body)
        _prepare_objects(body, source_url)
        _prepare_sections(body, soup)
        references = _extract_references(body, source_url)
        for link in body.select("a[href]"):
            link["href"] = urljoin(source_url, str(link["href"]))
        prepare_figures(body, source_url)
        prepare_silverchair_tables(body, source_url)
        sections.extend(
            render_source_sections(body, source_url=source_url, evidence=evidence)
        )
    if supplements is not None:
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
        sections.extend(
            render_source_sections(
                supplements, kind="supplementary", source_url=source_url
            )
        )
    title = str(html_metadata.get("title") or metadata.get("title") or "")
    markdown, payload = source_section_payload(sections, title=title)
    diagnostics = assess_html_fulltext_availability(
        markdown,
        {
            **metadata,
            "title": title,
            "abstract": payload["abstract_text"] or metadata.get("abstract"),
        },
        provider="rsc",
        html_text=html_text,
        title=title,
        final_url=source_url,
        confirmed_body_sections=evidence,
    )
    if diagnostics.accepted and missing_tail:
        diagnostics.accepted = False
        diagnostics.reason = INSUFFICIENT_BODY
        diagnostics.content_kind = (
            ABSTRACT_ONLY if payload["abstract_sections"] else METADATA_ONLY
        )
    payload.update(
        metadata=html_metadata,
        extracted_authors=html_metadata.get("authors") or [],
        references=references,
        extracted_assets=sources.ordered_asset_rows(),
        attribution=attribution,
        availability_diagnostics=diagnostics.to_dict(),
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload

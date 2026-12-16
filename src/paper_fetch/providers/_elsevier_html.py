"""ScienceDirect article DOM extraction; shared renderers own math and tables."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from copy import deepcopy
from dataclasses import asdict
from itertools import pairwise
from typing import Any
from urllib.parse import urldefrag, urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from ..elsevier_identifiers import extract_elsevier_pii_from_url
from ..extraction.html._metadata import parse_html_metadata
from ..extraction.html.inline import render_html_inline_node
from ..extraction.html.parsing import choose_parser
from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.markdown_render.sections import (
    mark_source_selectors,
    render_clean_text_from_html,
    render_container_markdown,
    render_source_sections,
    render_source_table_cell,
    source_selector,
)
from ..formula.validation import capture_formula_diagnostics, formula_document
from ..markdown.images import render_markdown_image
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..models.render import render_section
from ..models.schema import Section, SemanticLosses
from ..publisher_identity import normalize_doi
from ..quality.access_boundary import raise_for_paywall
from ..quality.html_availability import (
    assess_html_fulltext_availability,
    availability_failure_message,
)
from ..quality.html_signals import DatalayerSchema, load_provider_datalayer
from ..utils import dedupe_authors, normalize_text
from ._article_markdown_elsevier_document import author_group_note
from ._elsevier_navigation import anchor_id, anchor_markup, finalize_markdown
from ._elsevier_xml_rules import (
    combine_elsevier_section_title,
    format_elsevier_reference,
)
from ._html_references import _reference_doi, _reference_year
from ._reference_doi import reference_doi
from .browser_workflow.mathjax import prepare_browser_page as prepare_browser_page
from .browser_workflow.mathjax import restore_runtime_mathml

BODY_SELECTOR = "#body"
SUPPLEMENT_SELECTOR = ".e-component, .supplementary-material, #supplementary-material"
REFERENCE_ITEMS = (
    "#references .references > li, .References .bib-reference, "
    ".references .bib-reference, #bibliography .bib-reference"
)
_ARTICLE_CONTENT = (
    ":is(#body, #abstracts, .abstracts, .Tail, .tail, #references, #bibliography)"
)
NOISE_SELECTOR = (
    "style, noscript, "
    f"nav:not({_ARTICLE_CONTENT}, :has(#body, #abstracts)), "
    ":is(.RecommendedArticles, .recommended-articles, .related-content, "
    ".reading-assistant, .ReaderAssistant, .PdfEmbed)"
    f":not({_ARTICLE_CONTENT}, {_ARTICLE_CONTENT} *, :has(#body, #abstracts))"
)
_AUTHOR_STATE = DatalayerSchema(
    provider="elsevier",
    pattern=re.compile(r"^\s*window\.__PRELOADED_STATE__\s*="),
    fields={
        "doi": (("article", "doi"),),
        "pii": (("article", "pii"),),
        "groups": (("authors", "content"),),
    },
    required_fields=("groups",),
)


def _author_state_element(entry, allowed_fields=None):
    """Read the XOCS fields used by the visible author panel."""
    if not isinstance(entry, dict) or not isinstance(name := entry.get("#name"), str):
        return None
    if allowed_fields is not None and name not in allowed_fields:
        return None
    node = ET.Element(name)
    attrs = entry.get("$")
    if isinstance(attrs, dict):
        for key in ("id", "refid", "orcid"):
            if isinstance(value := attrs.get(key), str):
                node.set(key, value)
    if isinstance(value := entry.get("_"), str):
        node.text = value
    fields = {
        "author": {
            "given-name",
            "surname",
            "suffix",
            "indexed-name",
            "collaboration",
            "cross-ref",
        },
        "affiliation": {"label", "textfn", "source-text"},
        "correspondence": {"label", "text"},
    }.get(name)
    parts = entry.get("$$")
    if isinstance(parts, list):
        for part in parts:
            child = _author_state_element(part, fields)
            if child is None:
                continue
            if child.tag != "__text__":
                node.append(child)
            elif len(node):
                node[-1].tail = (node[-1].tail or "") + (child.text or "")
            else:
                node.text = (node.text or "") + (child.text or "")
    return node


def _author_panel_sections(soup, doi, source_url):
    pii = extract_elsevier_pii_from_url(source_url)
    if not doi or not pii:
        return []
    for script in soup.find_all("script", string=_AUTHOR_STATE.pattern):
        state = load_provider_datalayer(script.string, _AUTHOR_STATE)
        if (
            state is None
            or not isinstance(state.value("doi"), str)
            or normalize_doi(state.value("doi")) != normalize_doi(doi)
            or state.value("pii") != pii
            or not isinstance(state.value("groups"), list)
        ):
            continue
        sections = []
        for index, data in enumerate(state.value("groups")):
            if not isinstance(data, dict) or data.get("#name") != "author-group":
                continue
            entries = data.get("$$")
            if not isinstance(entries, list):
                continue
            group = ET.Element("author-group")
            notes = []
            for position, entry in enumerate(entries):
                node = _author_state_element(
                    entry, {"author", "affiliation", "correspondence"}
                )
                if node is None:
                    continue
                group.append(node)
                if node.tag != "author" or node.get("orcid"):
                    notes.append((position, node))
            for position, node in notes:
                heading, text = author_group_note(group, node)
                if text:
                    selector = f"window.__PRELOADED_STATE__.authors.content[{index}].$$[{position}]"
                    sections.append(Section(heading, 2, "front_matter", text, selector))
        return sections
    return []


def main_document_matches(
    response_url: str, final_url: str, html: str, doi: str
) -> bool:
    if urldefrag(response_url)[0] != urldefrag(final_url)[0]:
        return False
    pii = extract_elsevier_pii_from_url(final_url)
    if not pii or extract_elsevier_pii_from_url(response_url) != pii:
        return False
    observed = normalize_doi(parse_html_metadata(html, final_url).get("doi"))
    return bool(observed and observed == normalize_doi(doi))


def extract_authors(html_text: str) -> list[str]:
    soup = BeautifulSoup(html_text, choose_parser())
    authors = []
    for node in soup.select(
        ".author-group .react-xocs-alternative-link, #author-group .author, .author-group .author"
    ):
        given, surname = node.select_one(".given-name"), node.select_one(".surname")
        if surname is not None:
            authors.append(
                normalize_text(
                    " ".join(
                        n.get_text(" ", strip=True)
                        for n in (given, surname)
                        if n is not None
                    )
                )
            )
        else:
            name = node.select_one(".author-name")
            if name is not None:
                authors.append(normalize_text(name.get_text(" ", strip=True)))
    return dedupe_authors(
        authors or parse_html_metadata(html_text, "").get("authors") or []
    )


def extract_pdf_candidate_urls_from_html(
    html_text: str, source_url: str, *, expected_doi: str | None = None
) -> list[str]:
    """Only the current PII's download controls, never cited/recommended papers."""
    soup = BeautifulSoup(html_text, choose_parser())
    observed_doi = normalize_doi(parse_html_metadata(html_text, source_url).get("doi"))
    if expected_doi and observed_doi and observed_doi != normalize_doi(expected_doi):
        return []
    pii = extract_elsevier_pii_from_url(source_url)
    if not pii:
        return []
    result = []
    for node in soup.select('meta[name="citation_pdf_url"], a[href]'):
        if any(
            isinstance(parent, Tag)
            and (
                parent.get("id") in {"bibliography", "references", "recommendations"}
                or set(parent.get("class", []))
                & {
                    "References",
                    "references",
                    "RecommendedArticles",
                    "recommended-articles",
                    "related-content",
                }
            )
            for parent in node.parents
        ):
            continue
        url = urljoin(source_url, str(node.get("href") or node.get("content") or ""))
        if (
            urlsplit(url).hostname in {"www.sciencedirect.com", "sciencedirect.com"}
            and extract_elsevier_pii_from_url(url) == pii
            and any(token in urlsplit(url).path.lower() for token in ("/pdfft", "/pdf"))
            and url not in result
        ):
            result.append(url)
    return result


def browser_pdf_candidates(html_text, source_url, *, expected_doi):
    observed = normalize_doi(parse_html_metadata(html_text, source_url).get("doi"))
    if observed and observed != normalize_doi(expected_doi):
        return []
    candidates = extract_pdf_candidate_urls_from_html(
        html_text, source_url, expected_doi=expected_doi
    )
    pii = extract_elsevier_pii_from_url(source_url)
    if pii:
        fallback = f"https://www.sciencedirect.com/science/article/pii/{pii}/pdfft?isDTMRedir=true&download=true"
        if fallback not in candidates:
            candidates.append(fallback)
    return candidates


def _top_nodes(root, selector):
    nodes = root.select(selector)
    ids = {id(node) for node in nodes}
    return [
        node for node in nodes if not any(id(parent) in ids for parent in node.parents)
    ]


def prepare_source_images(container, source_url):
    for figure in container.select("figure, .figure"):
        preferred = None
        # The publisher puts image controls next to the image. A download
        # link inside its caption can instead point to an authored resource.
        controls = figure.select(
            ":scope > a.download-link[href], "
            ":scope > span > img ~ ol > li > a.download-link[download][href], "
            ":scope > img ~ ol > li > a.download-link[download][href]"
        )
        for link in controls:
            label = normalize_text(link.get_text(" ", strip=True)).lower()
            if preferred is None and (
                "high-res" in label
                or "high resolution" in label
                or "high-res" in link.get("class", [])
            ):
                preferred = urljoin(source_url, str(link["href"]))
            if link.select_one(".download-link-title") or (
                link.parent is figure
                and label.startswith("download ")
                and label.endswith(" image")
            ):
                item = link.parent
                link.decompose()
                if item.name == "li" and not item.contents:
                    item.decompose()
        images = [
            img
            for img in figure.select("img")
            if img.find_parent("figcaption") is None
            and img.find_parent(class_="captions") is None
        ]
        for image in images:
            value = image.get("data-src") or image.get("src")
            full_size = preferred if len(images) == 1 else None
            if full_size or value:
                image["src"] = full_size or urljoin(source_url, str(value))
                if full_size:
                    image["data-full-size"] = full_size


def _prepare_dom(soup, source_url, losses=None):
    for heading in soup.select("h1, h2, h3, h4, h5, h6"):
        label = heading.select_one(":scope > .label, :scope > .section-label")
        if label is None:
            sibling = heading.find_previous_sibling()
            if sibling is not None and set(sibling.get("class", [])) & {
                "label",
                "section-label",
            }:
                label = sibling
        if label is not None:
            counter = label.get_text(" ", strip=True)
            if re.fullmatch(r"\d+(?:\.\d+)*\.?", counter):
                label.extract()
                title = heading.get_text(" ", strip=True)
                if combine_elsevier_section_title(counter, title) != title:
                    heading.insert(0, counter + " ")
    restore_runtime_mathml(soup)
    for script in list(soup.select("script")):
        if str(script.get("type") or "").lower() not in {
            "math/tex",
            "math/tex; mode=display",
            "math/mml",
            "application/mathml+xml",
        }:
            script.decompose()
    prepare_source_images(soup, source_url)
    for control in soup.select(
        '.body-area > ul.issue-navigation[data-aa-region="issue-navigation"] '
        "> li > a[href]:has(> svg.icon-navigate-left, > svg.icon-navigate-right)"
    ):
        item = control.parent
        control.decompose()
        if not item.get_text(strip=True) and not item.find():
            item.decompose()
    for node in list(soup.select(NOISE_SELECTOR)):
        node.decompose()
    for node in soup.select(
        "td > span.screen-reader-only, th > span.screen-reader-only"
    ):
        if (
            node.string == "Empty Cell"
            and list(node.parent.stripped_strings) == ["Empty Cell"]
            and not node.parent.select_one("img, math, a, table")
        ):
            node.decompose()
    for node in soup.select("button .sr-only, button .u-screen-reader-only"):
        node.decompose()
    for node in list(soup.select(".MathJax_Preview")):
        node.decompose()
    for link in list(soup.select("a[href]")):
        target = urlsplit(urljoin(source_url, str(link["href"])))
        if (
            "topic-link" in link.get("class", [])
            and target.hostname in {"www.sciencedirect.com", "sciencedirect.com"}
            and target.path.startswith("/topics/")
        ):
            link.unwrap()
            continue
        if not str(link["href"]).startswith("#"):
            link["href"] = urljoin(source_url, str(link["href"]))
    # Source .para wrappers are paragraphs. Do not flatten their inline children.
    for node in soup.select("u"):
        node.unwrap()
    for label in soup.select(".list-label"):
        text = label.get_text("", strip=True)
        if re.fullmatch(r"\d+[.)]", text):
            # A source label inside a bullet must remain visible text, rather
            # than opening a second CommonMark ordered list.
            label.clear()
            label.append(text[:-1] + "\\" + text[-1])
    for node in soup.select("div.para, div[id^=para], div[id^=spara], div[id]"):
        if not (
            set(node.get("class", [])) & {"para"}
            or re.fullmatch(r"(?:p|para|spara|spar)\d+", str(node.get("id") or ""))
        ):
            continue
        if node.find(["p", "div", "table", "figure", "section"]) is None:
            node.name = "p"
    # Table captions/footnotes stay adjacent to the source table; the shared
    # renderer handles rowspan/colspan without converting tables into figures.
    for node in soup.select("figure .captions"):
        node.name = "figcaption"
    for node in soup.select(".tables, .table"):
        if node.find("table") is not None:
            node.name = "div"
    from .atypon_browser_workflow.formulas import _display_formula_replacement

    for node in _top_nodes(soup, ".display, .equation"):
        # .display wraps figures/tables/attachments as well as equations.
        if (
            node.name in {"figure", "table"}
            or set(node.get("class", [])) & {"figure", "tables", "e-component"}
            or node.select_one("figure, .figure, table, .e-component") is not None
        ):
            continue
        formulas = _top_nodes(
            node,
            ".formula, .math:has(math, mjx-container), [data-paper-fetch-mathml], "
            "mjx-container, math, tex-math, script[type^='math/'], img",
        )
        for formula in formulas:
            # Work on a copy so an unconverted representation and its label
            # stay in place. The converter reads TeX scripts and images as children.
            source = soup.new_tag("span")
            source.append(deepcopy(formula))
            label = formula.select_one(".label")
            if label is not None:
                source["data-equation-label"] = normalize_text(
                    label.get_text(" ", strip=True)
                )
            else:
                source["data-no-equation-label"] = "true"
            replacement = _display_formula_replacement(source, soup, losses)
            if replacement is None:
                continue
            for target in formula.select("[id]") + [formula]:
                if target.get("id"):
                    replacement.insert(0, anchor_markup(target["id"]))
            formula.replace_with(replacement)
        if formulas:
            node.name = "div"


def _raw_node(soup, markdown, *, inline=False):
    node = soup.new_tag(
        "span" if inline else "div", attrs={"data-paper-fetch-markdown": "1"}
    )
    node.string = markdown
    return node


def _prepare_navigation(container, soup, refs):
    aliases = {}
    for ref in refs:
        keys = ref["_bibliography"]["keys"]
        if keys:
            for key in keys:
                aliases[key] = keys[0]
                aliases["ref-id-" + key] = keys[0]
    # Only IDs in selected article content get targets; omitted front matter
    # and reference controls cannot accidentally produce dangling navigation.
    linked_keys = {str(link["href"])[1:] for link in container.select('a[href^="#"]')}
    for node in list(container.select("[id]")):
        key = str(node["id"])
        semantic_target = (
            node.name in {"section", "figure", "table"}
            or re.fullmatch(r"h[1-6]", node.name)
            or bool(set(node.get("class", [])) & {"tables", "figure"})
            or node.find(re.compile(r"^h[1-6]$"), recursive=False) is not None
        )
        if key not in linked_keys and not semantic_target:
            continue
        marker = _raw_node(soup, anchor_markup(key), inline=True)
        heading = (
            node
            if re.fullmatch(r"h[1-6]", node.name)
            else node.find(re.compile(r"^h[1-6]$"), recursive=False)
        )
        if heading is not None:
            heading.insert_after(marker)
        elif node.name == "table":
            node.insert_before(marker)
        elif node.name not in {"img", "br", "math"}:
            node.insert(0, marker)
        else:
            node.insert_before(marker)
    for link in list(container.select('a[href^="#"]')):
        key = str(link["href"])[1:]
        target = aliases.get(key, key)
        # Render the link directly to keep source superscripts and citation
        # text from being converted into positional numeric citation guesses.
        content = deepcopy(link)
        content.name = "span"
        content.attrs.pop("href", None)
        for generated in content.select("[data-paper-fetch-markdown]"):
            if generated.get_text().startswith('<a id="elsevier-'):
                generated.decompose()
        label = render_clean_text_from_html(content)
        own_target = anchor_markup(str(link["id"])) if link.get("id") else ""
        link.replace_with(
            _raw_node(
                soup, own_target + f"[{label}](#{anchor_id(target)})", inline=True
            )
        )


def _prepare_figures(container, soup):
    for figure in _top_nodes(container, "figure, .figure"):
        anchors = []
        for marker in figure.select("[data-paper-fetch-markdown]"):
            if re.fullmatch(r'<a id="elsevier-[^"<>]+"></a>', marker.get_text()):
                anchors.append(marker.extract())
        caption = figure.select_one("figcaption, .captions")
        images = [
            img
            for img in figure.select("img[src]")
            if img.find_parent("figcaption") is None
            and img.find_parent(class_="captions") is None
        ]
        # ScienceDirect's anonymous image placeholder repeats the image alt as
        # the complete caption. A real caption remains independent.
        anonymous_caption = (
            len(images) == 1
            and images[0].get("alt") == "Unlabelled Image"
            and caption
            and caption.get_text(strip=True) == "Unlabelled Image"
            and not caption.select_one("a, img, math")
        )
        caption_label = figure.select_one(
            "figcaption .label, .captions .label, figcaption .captions strong, figcaption b"
        )
        for image in images:
            alt = str(image.get("alt") or "Figure")
            if caption_label:
                alt = caption_label.get_text(" ", strip=True)
            elif alt == "Unlabelled Image":
                alt = "Figure"
            elif re.fullmatch(
                r"(?:fig(?:ure)?|f)\d+[A-Za-z]?", str(figure.get("id") or ""), re.I
            ):
                alt = re.sub(
                    r"^(?:fig(?:ure)?|f)", "Figure ", str(figure["id"]), flags=re.I
                )
            image.replace_with(
                _raw_node(soup, render_markdown_image("figure", alt, str(image["src"])))
            )
        if anonymous_caption:
            caption.decompose()
            caption = None
        for part in figure.select("figcaption, .captions"):
            part.name = "div"
            for paragraph in part.select(".u-margin-s-bottom"):
                if not paragraph.find(["p", "div", "table", "figure"]):
                    paragraph.name = "p"
        figure.name = "div"
        figure["data-paper-fetch-nonprose"] = "1"
        lines: list[str] = []
        render_container_markdown(
            figure,
            lines,
            level=3,
            retained=True,
            render_table_cell=render_source_table_cell,
        )
        if anchors:
            marker = "".join(node.get_text() for node in anchors)
            placement = next(
                (
                    i
                    for i, line in enumerate(lines)
                    if line.strip() and not line.startswith("![")
                ),
                0,
            )
            if lines:
                separator = "\n\n" if lines[placement].startswith("![") else ""
                lines[placement] = marker + separator + lines[placement]
        figure.replace_with(_raw_node(soup, "\n".join(lines).strip()))
    for link in container.select(
        ".e-component a.download-link[href]:has(.download-link-title)"
    ):
        # Keep the attachment's source type/size and actual URL once.
        label = normalize_text(
            link.select_one(".download-link-title").get_text(" ", strip=True)
        )
        if link.has_attr("download") and link.find("svg"):
            label = label.removeprefix("Download ")
        if label:
            link.clear()
            link.append(label)


def _take_article_notes(soup):
    sections = []
    for group in _top_nodes(
        _article_scope(soup),
        "#footnotes:has(> .footnote), .footnotes:has(> dl.footnote)",
    ):
        if group.find_parent("table") or group.find_parent(class_="tables"):
            continue
        selector = source_selector(group)
        for label in group.select(":scope > .footnote > .footnote-label"):
            detail = label.find_next_sibling()
            if detail is None or "footnote-detail" not in detail.get("class", []):
                continue
            content: list[str] = []
            render_container_markdown(
                detail,
                content,
                level=3,
                retained=True,
                render_table_cell=render_source_table_cell,
            )
            text = "\n".join(content).strip()
            if text:
                prefix = normalize_text(label.get_text(" ", strip=True))
                label.replace_with(
                    _raw_node(soup, (prefix + " " if prefix else "") + text)
                )
                detail.decompose()
        lines: list[str] = []
        render_container_markdown(
            group.extract(),
            lines,
            level=3,
            retained=True,
            render_table_cell=render_source_table_cell,
        )
        if text := "\n".join(lines).strip():
            sections.append(Section("Article notes", 2, "back_matter", text, selector))
    return sections


def _article_scope(soup):
    body = soup.select_one(BODY_SELECTOR)
    if body is None:
        abstract = soup.select_one("#abstracts")
        return (
            (abstract.find_parent(class_="body-area") or abstract.parent)
            if abstract
            else soup
        )
    return (
        body.find_parent(class_="body-area")
        or body.find_parent("article")
        or body.parent
    )


def _content_nodes(soup):
    body = soup.select_one(BODY_SELECTOR)
    scope = _article_scope(soup)
    # The body-area is the publisher's article column. Within it prose can
    # be directly adjacent to #body, with or without a section heading.
    candidates = scope.select(
        "#abstracts, .abstracts, #body, .Tail, .tail, #references, #bibliography"
    )
    for sibling in body.parent.find_all(recursive=False) if body else ():
        if sibling.name == "aside" and not scope.css.match(".body-area, article"):
            # The page itself can be the fallback scope for an unwrapped
            # #body. A page sidebar has no established article owner there.
            continue
        if sibling.name not in {
            "aside",
            "section",
            "div",
            "p",
            "ul",
            "ol",
            "blockquote",
            "figure",
            "table",
        }:
            continue
        if set(sibling.get("class", [])) & {
            "author-group",
        }:
            continue
        candidates.append(sibling)
    ids = {id(node) for node in candidates}
    return [
        node
        for node in scope.descendants
        if isinstance(node, Tag)
        and id(node) in ids
        and not any(id(parent) in ids for parent in node.parents)
    ]


def _reference_notes(container):
    entries = _top_nodes(container, REFERENCE_ITEMS)
    groups = set()
    for region in container.select("#references, #bibliography"):
        region["data-paper-fetch-section-kind"] = "back_matter"
        for item in entries:
            if any(parent is region for parent in item.parents):
                # Only the bibliography label at the start of each enclosing
                # citation group is supplied by the independent reference path.
                for group in item.parents:
                    if id(group) not in groups and (
                        group is region
                        or set(group.get("class", []))
                        & {
                            "bibliography",
                            "bibliography-sec",
                            "further-reading",
                            "further-reading-sec",
                        }
                    ):
                        groups.add(id(group))
                        head = group.find(recursive=False)
                        if head and head.name in {"h2", "h3", "h4", "h5", "h6"}:
                            head.decompose()
                    if group is region:
                        break
                item.decompose()
        for listing in region.select("ol.references, ul.references"):
            if not listing.get_text(strip=True):
                listing.decompose()
        for part in reversed(region.select("section, div")):
            if not part.get_text(strip=True) and not part.select_one(
                "figure, table, img, math"
            ):
                part.decompose()
        if not region.get_text(strip=True) and not region.select_one(
            "figure, table, img, math"
        ):
            region.decompose()


def _references(soup):
    refs: list[dict[str, Any]] = []
    noise_ids = {id(node) for node in soup.select(NOISE_SELECTOR)}
    for node in _top_nodes(
        _article_scope(soup),
        REFERENCE_ITEMS,
    ):
        if any(id(parent) in noise_ids for parent in node.parents):
            continue
        label_node = node.select_one(".label")
        label = (
            normalize_text(label_node.get_text(" ", strip=True)) if label_node else None
        )
        clone = deepcopy(node)
        for label_copy in clone.select(":scope > .label"):
            label_copy.decompose()
        doi = _reference_doi(node, include_text=False)
        for noise in clone.select(
            ".ReferenceLinks, [data-aa-region='reference-links'], svg.arrow-external-link"
        ):
            noise.decompose()
        for styled in clone.select(
            ":is(.title, .other-ref) :is(i, em, b, strong, sup, sub)"
        ):
            # Keep nested links available to the citation-link pass below.
            tag = {"i": "em", "b": "strong"}.get(styled.name, styled.name)
            styled.insert_before(f"<{tag}>")
            styled.insert_after(f"</{tag}>")
            styled.unwrap()
        for link in clone.select("a[href]"):
            url = str(link["href"])
            visible = normalize_text(link.get_text("", strip=False))
            if "link" in link.get("class", []) and urlsplit(url).hostname in {
                "scholar.google.com",
                "www.scopus.com",
            }:
                link.decompose()
            elif (
                visible
                and not url.startswith("#")
                and visible != url
                and urlsplit(url).hostname not in {"doi.org", "dx.doi.org"}
            ):
                link.replace_with(f"[{visible}]({url})")
        for block in clone.select("div, p, li"):
            block.insert_before(" ")
            block.insert_after(" ")
        raw = " ".join(clone.get_text("", strip=False).split())
        if raw:
            title = node.select_one(".title")
            authors = node.select_one(".authors")
            host = node.select_one(".host")
            host_text = host.get_text(" ", strip=True) if host else ""
            volume = re.search(
                r",\s*(\d+)\s*(?:\([^()]*\)\s*)?\((?:18|19|20)\d{2}\)", host_text
            )
            page = re.search(r"\bpp?\.\s*([\w]+)", host_text)
            keys = [
                str(n.get("id"))
                for n in [node, *node.select(".reference[id]")]
                if n.get("id")
            ]
            keys.extend(
                str(n["id"])[len("ref-id-") :]
                for n in node.select('.label a[id^="ref-id-"]')
            )
            refs.append(
                {
                    "label": label,
                    "raw": format_elsevier_reference(
                        len(refs) + 1,
                        raw,
                        label or "",
                        doi=doi or reference_doi(raw) or "",
                        keys=keys[:1],
                    ),
                    "doi": doi or reference_doi(raw),
                    "year": _reference_year(node, raw),
                    "title": title.get_text(" ", strip=True) if title else None,
                    "_bibliography": {
                        "keys": keys,
                        "first_author": authors.get_text(" ", strip=True).split(",", 1)[
                            0
                        ]
                        if authors
                        else "",
                        "volume": volume.group(1) if volume else "",
                        "first_page": page.group(1) if page else "",
                    },
                }
            )
    return refs


def extract_title(soup, *, page_metadata=None, metadata=None):
    if isinstance(soup, str):
        soup = BeautifulSoup(soup, choose_parser())
    page_metadata = page_metadata or {}
    metadata = metadata or {}
    title_node = next(
        (
            node
            for selector in ("h1 .title-text", "h1.title-text", "h1")
            if (node := soup.select_one(selector)) is not None
        ),
        None,
    )
    return normalize_text(
        render_html_inline_node(title_node, render_text_styles=True)
        if title_node
        else page_metadata.get("title") or metadata.get("title")
    )


@formula_document(new_document=True)
def extract_markdown(html_text: str, source_url: str, *, metadata=None):
    metadata = dict(metadata or {})
    raise_for_paywall(
        html_text, metadata=metadata, source_url=source_url, provider="elsevier"
    )
    soup = BeautifulSoup(html_text, choose_parser())
    body = soup.select_one(BODY_SELECTOR)
    if body is None and soup.select_one("#abstracts .abstract") is None:
        raise HtmlExtractionFailure(
            "article_container_not_found", "ScienceDirect #body was not present."
        )
    page_metadata = parse_html_metadata(html_text, source_url)
    title = extract_title(soup, page_metadata=page_metadata, metadata=metadata)
    authors = extract_authors(html_text)
    author_notes = _author_panel_sections(soup, page_metadata.get("doi"), source_url)
    refs = _references(soup)
    keywords = []
    scope = _article_scope(soup)
    for group in scope.select(
        ".Keywords:has(> .keyword), .keywords-section:has(> .keyword)"
    ):
        if body is not None and (
            group is body or any(p is body for p in group.parents)
        ):
            continue
        heading = group.select_one(":scope > .section-title:first-child")
        for node in group.find_all(recursive=False):
            if "keyword" in node.get("class", []):
                keywords.append(normalize_text(node.get_text("", strip=False)))
            elif not (
                node is heading
                or (
                    node.name == "span"
                    and node.string is not None
                    and node.string.strip() == ";"
                )
            ):
                continue
            node.decompose()
    losses = SemanticLosses()
    _prepare_dom(soup, source_url, losses)
    notes = _take_article_notes(soup)
    container = BeautifulSoup("<article></article>", choose_parser()).article
    for node in scope.select(".Appendices, .appendices"):
        node["data-paper-fetch-section-kind"] = "back_matter"
    for node in scope.select("[data-testid='data-availability']"):
        node["data-paper-fetch-section-kind"] = "data_availability"
    # In the captured body template, the research section group is followed
    # by sibling declaration sections (COI, funding and acknowledgments).
    for group in (
        body.select(":scope > div:not([class]):has(> section)") if body else ()
    ):
        for declaration in group.find_next_siblings("section"):
            heading = declaration.find(["h2", "h3"], recursive=False)
            declaration["data-paper-fetch-section-kind"] = (
                "data_availability"
                if heading
                and heading.get_text(strip=True).casefold() == "data availability"
                else "back_matter"
            )
        siblings = group.find_all("section", recursive=False)
        for item, credit in pairwise(siblings):
            heading = item.find("h2", recursive=False)
            credit_heading = credit.find("h2", recursive=False)
            if (
                heading
                and heading.get_text(strip=True).casefold() == "code availability"
                and credit_heading
                and credit_heading.get_text(strip=True).casefold()
                == "credit authorship contribution statement"
            ):
                item["data-paper-fetch-section-kind"] = "code_availability"
    if body is not None:
        for sibling in body.find_previous_siblings():
            if set(sibling.get("class", [])) & {"Highlights", "highlights"}:
                sibling["data-paper-fetch-section-kind"] = "front_matter"
    for abstract in scope.select("#abstracts .abstract, .abstracts .abstract"):
        if not abstract.get("lang"):
            language_owner = abstract.find_parent(attrs={"lang": True})
            if language_owner:
                abstract["lang"] = language_owner["lang"]
        abstract["data-paper-fetch-source"] = source_selector(abstract)
    for node in _content_nodes(soup):
        node["data-paper-fetch-source"] = source_selector(node)
        if node.get("id") != "body":
            node["data-paper-fetch-nonprose"] = "1"
        mark_source_selectors(node)
        container.append(deepcopy(node))
    _reference_notes(container)
    _prepare_navigation(container, soup, refs)
    _prepare_figures(container, soup)
    for heading in container.select("h1, h2, h3, h4, h5, h6"):
        if heading.name == "h1":
            heading.name = "h2"
    for node in _top_nodes(
        container, "#abstracts .abstract, .abstracts .abstract, .Abstracts"
    ):
        if "author-highlights" in node.get("class", []):
            node["data-paper-fetch-section-kind"] = "front_matter"
            continue
        text_node = deepcopy(node)
        heading_owner = text_node
        children = text_node.find_all(recursive=False)
        if len(children) == 1 and "abstract" in children[0].get("class", []):
            heading_owner = children[0]
        outer_heading = heading_owner.find(re.compile(r"^h[1-6]$"), recursive=False)
        heading = (
            normalize_text(outer_heading.get_text(" ", strip=True))
            if outer_heading
            else "Abstract"
        )
        level = int(outer_heading.name[1]) if outer_heading else 2
        if outer_heading is not None:
            outer_heading.decompose()
        abstract_lines: list[str] = []
        render_container_markdown(
            text_node,
            abstract_lines,
            level=3,
            preserve_heading_levels=True,
            retained=True,
            render_table_cell=render_source_table_cell,
        )
        text = "\n".join(abstract_lines).strip()
        if not text:
            node.decompose()
            continue
        # Keep the abstract at its DOM position. Structured abstracts retain
        # their own internal subheadings in a single, language-tagged block.
        node.clear()
        node["data-paper-fetch-section-kind"] = "abstract"
        heading_node = Tag(name=f"h{level}")
        heading_node["data-paper-fetch-source"] = source_selector(node)
        heading_node.string = heading
        node.append(heading_node)
        block = Tag(name="div", attrs={"data-paper-fetch-markdown": "1"})
        block.string = text
        node.append(block)
    evidence: list[Section] = []
    sections = render_source_sections(
        container, render_table_cell=render_source_table_cell, evidence=evidence
    )
    sections[:0] = author_notes
    for field in reversed(
        soup.select(
            "h1.content-title > .article-dochead, h1.content-title > .article-alt-title"
        )
    ):
        sections.insert(
            0,
            Section(
                "Article category"
                if "article-dochead" in field.get("class", [])
                else "Translated title",
                2,
                "front_matter",
                render_html_inline_node(field, render_text_styles=True),
                source_selector(field),
                field.get("lang"),
            ),
        )
    sections.extend(notes)
    abstract_sections = [
        dict(asdict(s), order=i) for i, s in enumerate(sections) if s.kind == "abstract"
    ]
    body_sections = [s for s in sections if s.kind != "abstract"]
    title_prefix = f"# {title}\n\n" if title else ""
    references_markdown = (
        "\n## References\n\n" + "\n\n".join(ref["raw"] for ref in refs) + "\n"
        if refs
        else ""
    )

    markdown = finalize_markdown(
        title_prefix
        + "\n\n".join(render_section(s) for s in sections)
        + "\n"
        + references_markdown
    )
    diagnostics = assess_html_fulltext_availability(
        markdown,
        {
            **metadata,
            **({"abstract": abstract_sections[0]["text"]} if abstract_sections else {}),
        },
        provider="elsevier",
        html_text=html_text,
        structure_dom=BeautifulSoup(str(container), choose_parser()),
        title=title,
        final_url=source_url,
        confirmed_body_sections=evidence,
    )
    capture_formula_diagnostics(losses, count_fallbacks=True)
    extraction = {
        "title": title,
        "page_doi": normalize_doi(page_metadata.get("doi")),
        "extracted_authors": authors,
        "references": refs,
        "keywords": keywords,
        "abstract_sections": abstract_sections,
        "abstract_text": abstract_sections[0]["text"] if abstract_sections else None,
        "body_sections": [asdict(section) for section in body_sections],
        "semantic_losses": asdict(losses),
        "availability_diagnostics": diagnostics.to_dict(),
    }
    if not diagnostics.accepted:
        failure = HtmlExtractionFailure(
            diagnostics.reason, availability_failure_message(diagnostics)
        )
        if (
            (abstract_sections or body_sections or refs)
            and not diagnostics.hard_negative_signals
            and not diagnostics.blocking_fallback_signals
        ):
            extraction["quality_flags"] = [QUALITY_FLAG_RETAINED_SOURCE_SECTIONS]
            failure.partial_extraction = markdown, extraction
        raise failure
    return markdown, extraction


def extract_assets(html_text, source_url, *, asset_profile):
    from ..extraction.html.assets import extract_scoped_html_assets

    if asset_profile == "none":
        return []
    soup = BeautifulSoup(html_text, choose_parser())
    _prepare_dom(soup, source_url)
    supplementary = BeautifulSoup("<div></div>", choose_parser()).div
    for node in _top_nodes(soup, SUPPLEMENT_SELECTOR):
        supplementary.append(node.extract())
    body = BeautifulSoup("<article></article>", choose_parser()).article
    for node in _top_nodes(soup, "#body, .graphical, .graphical-abstract"):
        body.append(deepcopy(node))
    assets = extract_scoped_html_assets(
        str(body),
        source_url,
        asset_profile=asset_profile,
        supplementary_html_text=str(supplementary),
    )
    abstract_urls = {
        str(image.get("src"))
        for image in soup.select(".graphical img, .graphical-abstract img")
    }
    appendix_urls = {
        str(image.get("src"))
        for image in soup.select(".Appendices img, .appendices img")
    }
    for asset in assets:
        if asset.get("url") in abstract_urls:
            asset["section"] = "abstract"
        elif asset.get("url") in appendix_urls:
            asset["section"] = "appendix"
    return assets

"""ScienceDirect article DOM extraction; shared renderers own math and tables."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from copy import deepcopy
from dataclasses import replace
from itertools import pairwise
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from ..elsevier_identifiers import extract_elsevier_pii_from_url
from ..extraction.html._metadata import parse_html_metadata
from ..extraction.html.parsing import choose_parser
from ..extraction.html.signals import HtmlExtractionFailure
from ..extraction.markdown_render.sections import (
    BodyEvidence,
    mark_source_selectors,
    render_source_sections,
    source_section_diagnostics,
    source_selector,
)
from ..extraction.references import reference_entry
from ..extraction.rich_text import read_blocks, read_inline, source_ref
from ..extraction.source_ledger import editable_html, html_document, walk_fields
from ..extraction.source_objects import prepare_table
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..models.render import render_provider_preview
from ..models.schema import Reference, Section
from ..models.segments import Link, Paragraph, Segment, Text, inline_text, walk_content
from ..publisher_identity import normalize_doi
from ..quality.access_boundary import raise_for_paywall
from ..quality.html_availability import (
    assess_html_fulltext_availability,
    availability_failure_message,
)
from ..quality.html_signals import DatalayerSchema, load_provider_datalayer
from ..source_snapshot import SourceInputs
from ..utils import dedupe_authors, normalize_text
from ._article_markdown_elsevier_document import read_front
from ._elsevier_navigation import anchor_id
from ._elsevier_xml_rules import (
    combine_elsevier_section_title,
)
from ._html_references import _reference_year, citation_identifier
from ._reference_doi import reference_doi, reference_doi_match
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


def attachment_role(link: Tag, _source_url: str) -> tuple[str, str] | None:
    """The same download controls occur on figures and on appendix files."""
    if link.get("ref-type") == "supplementary-material":
        return "attachment", "elsevier.material"
    if (
        link.has_attr("download") or "download-link" in link.get("class", ())
    ) and link.css.match(f":is({SUPPLEMENT_SELECTOR}) a"):
        return "attachment", "elsevier.component"
    return None


_AUTHOR_FIELDS = {
    "author-group": {"author", "affiliation", "correspondence", "footnote"},
    "author": {
        "given-name",
        "surname",
        "suffix",
        "indexed-name",
        "collaboration",
        "cross-ref",
        "contributor-role",
    },
    "footnote": {"label", "note-para"},
    "affiliation": {"label", "textfn", "source-text"},
    "correspondence": {"label", "text"},
}

_AUTHOR_FILE = "author-panel.json"
_AUTHOR_ATTRS = ("id", "refid", "orcid", "role")


def _author_state_element(entry, path, paths, allowed_fields=None):
    """Read the XOCS fields used by the visible author panel."""
    if not isinstance(entry, dict) or not isinstance(name := entry.get("#name"), str):
        return None
    if allowed_fields is not None and name not in allowed_fields:
        return None
    node = ET.Element(name)
    paths[node] = path
    attrs = entry.get("$")
    if isinstance(attrs, dict):
        for key in _AUTHOR_ATTRS:
            if isinstance(value := attrs.get(key), str):
                node.set(key, value)
    if isinstance(value := entry.get("_"), str):
        node.text = value
    fields = _AUTHOR_FIELDS.get(name)
    parts = entry.get("$$")
    if isinstance(parts, list):
        for n, part in enumerate(parts):
            child = _author_state_element(part, f"{path}/$$/{n}", paths, fields)
            if child is None:
                continue
            if child.tag != "__text__":
                node.append(child)
            elif len(node):
                node[-1].tail = (node[-1].tail or "") + (child.text or "")
            else:
                node.text = (node.text or "") + (child.text or "")
    return node


def _author_state(soup, doi, source_url):
    pii = extract_elsevier_pii_from_url(source_url)
    if not doi or not pii:
        return None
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
        return {
            "doi": normalize_doi(doi),
            "pii": pii,
            "origin": source_ref(script, "author").node_path + "#/authors/content",
            "groups": state.value("groups"),
        }
    return None


def _public_author_node(entry, allowed):
    # Keep array positions for the original XOCS paths, including skipped fields.
    if (
        not isinstance(entry, dict)
        or not isinstance(name := entry.get("#name"), str)
        or name not in allowed
    ):
        return None
    node: dict = {"#name": name}
    if isinstance(attrs := entry.get("$"), dict):
        node["$"] = {
            k: attrs[k] for k in _AUTHOR_ATTRS if isinstance(attrs.get(k), str)
        }
    if name not in _AUTHOR_FIELDS and isinstance(entry.get("_"), str):
        node["_"] = entry["_"]
    if isinstance(parts := entry.get("$$"), list):
        children = _AUTHOR_FIELDS.get(
            name, {"__text__", "sup", "sub", "italic", "bold"}
        )
        node["$$"] = [_public_author_node(part, children) for part in parts]
    return node


def public_article_fields(root: Tag, source_url: str) -> dict:
    doi = root.select_one('meta[name="citation_doi"][content]')
    if not doi or not (panel := _author_state(root, doi["content"], source_url)):
        return {}
    panel["groups"] = [
        _public_author_node(group, {"author-group"}) for group in panel["groups"]
    ]
    return {_AUTHOR_FILE: panel}


def register_article_inputs(inputs: SourceInputs) -> None:
    if not (raw := inputs.resources.get(_AUTHOR_FILE)):
        return
    panel = json.loads(raw)
    url = inputs.sources.resources["primary"].url
    doi = inputs.sources.roots["primary"].select_one(
        'meta[name="citation_doi"][content]'
    )
    if (
        not doi
        or not re.fullmatch(
            r"(?:/[\w-]+\[\d+\])+/script\[\d+\]#/authors/content", panel["origin"]
        )
        or panel["doi"] != normalize_doi(doi["content"])
        or panel["pii"] != extract_elsevier_pii_from_url(url)
    ):
        raise ValueError("ScienceDirect author panel does not match the article")
    inputs.add_resource(_AUTHOR_FILE, raw, url, "json", root=panel)
    inputs.sources.projected_script_paths.update(
        panel["origin"] + path
        for path, node in walk_fields(panel["groups"])
        if isinstance(node, dict) and "#name" in node
    )


def _author_panel_sections(soup, doi, source_url, sources):
    panel = _author_state(soup, doi, source_url) or sources.roots.get(
        "subresources/" + _AUTHOR_FILE
    )
    if not panel:
        return [], {}
    origin = panel["origin"]
    article = ET.Element("article")
    visible_notes = set()
    for index, data in enumerate(panel["groups"]):
        if (
            not isinstance(data, dict)
            or data.get("#name") != "author-group"
            or not isinstance(data.get("$$"), list)
        ):
            continue
        group = ET.SubElement(article, "author-group")
        for position, entry in enumerate(data["$$"]):
            path = f"{origin}/{index}/$$/{position}"
            node = _author_state_element(
                entry,
                path,
                sources.xml_paths,
                _AUTHOR_FIELDS["author-group"],
            )
            if node is None:
                continue
            group.append(node)
            if node.tag == "footnote":
                note = node.find("note-para")
                if note is None or not note.get("id"):
                    continue
                original = soup.find(id=note.get("id"))
                if (
                    original
                    and original.find_parent(class_="footnote-detail")
                    and normalize_text(original.get_text())
                    == normalize_text("".join(note.itertext()))
                ):
                    visible_notes.add(path)
    front, attribution, _ = read_front(article, source_url)
    return [
        s
        for group in article
        for s in front[group]
        if s.source_selector not in visible_notes
    ], attribution


def main_document_matches(final_url: str, html: str, doi: str) -> bool:
    if not extract_elsevier_pii_from_url(final_url):
        return False
    observed = normalize_doi(parse_html_metadata(html, final_url).get("doi"))
    return bool(observed and observed == normalize_doi(doi))


def _article_authors(soup: BeautifulSoup, page_metadata) -> list[str]:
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
    return dedupe_authors(authors or page_metadata.get("authors") or [])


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
                    image["data-paper-fetch-full-size-url"] = full_size
                    if value:
                        image["data-paper-fetch-preview-url"] = urljoin(
                            source_url, str(value)
                        )


def _prepare_dom(soup, source_url):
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
            and len(node.parent.find_all(True)) == 1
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
    for label in soup.select("li > .list-label"):
        marker = " ".join(label.get_text().split())
        if marker and marker != "•":
            label.parent["data-list-item-label"] = marker
        label.decompose()
    for content in soup.select("li > .list-content"):
        content.name = "div"
    for node in soup.select("div.para, div[id^=para], div[id^=spara], div[id]"):
        if not (
            set(node.get("class", [])) & {"para"}
            or re.fullmatch(r"(?:p|para|spara|spar)\d+", str(node.get("id") or ""))
        ):
            continue
        if node.find(["p", "div", "table", "figure", "section"]) is None:
            node.name = "p"
    for node in soup.select("figure .captions"):
        node.name = "figcaption"
    for node in soup.select(".tables, .table"):
        if node.find("table") is not None:
            node.name = "div"
    for node in _top_nodes(soup, ".display, .equation"):
        if node.name in {"figure", "table"} or node.select_one(
            "figure, .figure, table, .e-component"
        ):
            continue
        for formula in _top_nodes(
            node,
            ".formula, .math:has(math, mjx-container), [data-paper-fetch-mathml], mjx-container, math, tex-math, script[type^='math/']",
        ):
            formula["class"] = [*formula.get("class", ()), "display-formula"]
            node.name = "div"


def _prepare_navigation(container, soup, refs):
    aliases = {}
    for ref in refs:
        for item in walk_content(ref["segments"]):
            if isinstance(item, Link) and item.source.role == "anchor":
                for key in item.target_ids:
                    aliases[key] = item.target_ids[0]
                    aliases["ref-id-" + key] = item.target_ids[0]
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
        marker = soup.new_tag(
            "a",
            attrs={
                "data-paper-fetch-anchor": anchor_id(key),
                "data-paper-fetch-path": node["data-paper-fetch-path"],
            },
        )
        heading = (
            node
            if re.fullmatch(r"h[1-6]", node.name)
            else node.find(re.compile(r"^h[1-6]$"), recursive=False)
        )
        if heading is not None:
            heading.insert_after(marker)
        elif node.name in {
            "figure",
            "table",
            "img",
            "br",
            "math",
        } or "figure" in node.get("class", ()):
            node.insert_before(marker)
        else:
            node.insert(0, marker)
    for link in container.select('a[href^="#"]'):
        key = str(link["href"])[1:]
        link["data-paper-fetch-target-id"] = key
        link["href"] = "#" + anchor_id(aliases.get(key, key))


def _prepare_tables(container, source_url):
    # One ScienceDirect number can head several native grids. Keep its label
    # in the original caption sentence and its linked note markers with each note.
    for table in container.select(".tables"):
        if not table.select_one(":scope > .groups > table"):
            continue
        if table.find_parent(class_=["Appendices", "appendices"]):
            table["data-paper-fetch-object-region"] = "appendix"
        for marker in table.select(":scope > dl.footnotes > dt"):
            note = marker.find_next_sibling()
            if note is None or note.name != "dd":
                continue
            lead = note.find(["p", "div"], recursive=False) or note
            marker.name = "span"
            lead.insert(0, " ")
            lead.insert(0, marker.extract())
        prepare_table(
            table,
            source_url,
            label=table.select_one(":scope > .captions p > .label:first-child"),
            captions=table.select(":scope > .captions"),
            notes=table.select(":scope > .legend, :scope > dl.footnotes > dd"),
        )


def _prepare_figures(container):
    for figure in _top_nodes(container, "figure, .figure"):
        figure.name = "figure"
        if figure.find_parent(class_=["Appendices", "appendices"]):
            figure["data-paper-fetch-object-region"] = "appendix"
        elif figure.find_parent(class_=["abstract", "Abstracts", "graphical"]):
            figure["data-paper-fetch-object-region"] = "abstract"
        caption = figure.select_one("figcaption, .captions")
        if not caption:
            continue
        caption.name = "figcaption"
        for paragraph in caption.select(".u-margin-s-bottom"):
            if not paragraph.find(["p", "div", "table", "figure"]):
                paragraph.name = "p"
        images = figure.select("img[src]")
        if (
            len(images) == 1
            and images[0].get("alt") == "Unlabelled Image"
            and caption.get_text(strip=True) == "Unlabelled Image"
            and not caption.find(["a", "img", "math"])
        ):
            caption.decompose()
            images[0]["alt"] = "Figure"
        elif label := caption.select_one(".label"):
            # The publisher's full stop follows this span in the same sentence.
            figure["data-paper-fetch-label"] = " ".join(label.get_text().split())
            if label.name == "span":
                label.name = "strong"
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


def _take_article_notes(soup, source_url):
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
            label.name = "span"
            detail.name = "div"
            lead = detail.find(["p", "div"], recursive=False) or detail
            lead.insert(0, " ")
            lead.insert(0, label.extract())
            detail.parent.name = "div"
        _prepare_navigation(group, soup, [])
        blocks = read_blocks(group, source_url=source_url)
        group.decompose()
        if blocks:
            sections.append(
                Section(
                    "Article notes",
                    2,
                    "back_matter",
                    source_selector=selector,
                    segments=blocks,
                )
            )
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


def _references(soup, source_url=""):
    refs = []
    noise_ids = {id(n) for n in soup.select(NOISE_SELECTOR)}
    for node in _top_nodes(_article_scope(soup), REFERENCE_ITEMS):
        if any(id(p) in noise_ids for p in node.parents):
            continue
        label_node = node.select_one(":scope > .label")
        label = (
            normalize_text(label_node.get_text(" ", strip=True)) if label_node else ""
        )
        keys = [
            str(n["id"]) for n in (node, *node.select(".reference[id]")) if n.get("id")
        ]
        keys.extend(
            str(n["id"]).removeprefix("ref-id-")
            for n in node.select('.label a[id^="ref-id-"]')
        )
        identifier, doi = citation_identifier(node)
        content = deepcopy(node)
        for control in content.select(
            ":scope > .label, .ReferenceLinks, [data-aa-region='reference-links'], svg.arrow-external-link"
        ):
            control.decompose()
        for link in content.select("a.link[href]"):
            if urlsplit(link["href"]).hostname in {
                "scholar.google.com",
                "www.scopus.com",
            }:
                link.decompose()
        source = source_ref(node, "reference")
        parts = read_blocks(content, source, source_url=source_url)
        title = None
        title_node = content.select_one(".title")
        # ScienceDirect's authors, contribution title, hosts and comments
        # are fields of one citation. Native paragraphs keep their boundaries.
        fields = {
            source_ref(n, "reference").node_path
            for n in content.select(
                "div.authors, div.title, div.host, div.comment, div.other-ref"
            )
        }
        segments: list[Segment] = []
        for part in parts:
            if isinstance(part, Paragraph) and part.source.node_path in fields:
                if (
                    title_node
                    and part.source.node_path
                    == source_ref(title_node, "title").node_path
                ):
                    title = inline_text(part.content)
                if (
                    segments
                    and isinstance(prev := segments[-1], Paragraph)
                    and prev.source.node_path in fields
                ):
                    segments[-1] = replace(
                        prev,
                        content=(*prev.content, Text(part.source, " "), *part.content),
                    )
                    continue
            segments.append(part)
        if not segments:
            segments.append(
                Paragraph(source, (Text(source, "[Reference text unavailable]"),))
            )
        if keys and isinstance(first := segments[0], Paragraph):
            anchor = Link(
                replace(source, role="anchor"),
                "#" + anchor_id(keys[0]),
                (),
                target_ids=tuple(dict.fromkeys(keys)),
            )
            segments[0] = replace(first, content=(anchor, *first.content))
        plain = content.get_text(" ", strip=True)
        if not doi and (matched := reference_doi_match(plain)):
            identifier = matched[0]
            doi = reference_doi(plain)
        numeric = re.fullmatch(
            r"\d+[A-Za-z]?", label.strip("[](). ")
        ) and not re.fullmatch(r"(?:18|19|20|21)\d{2}", label)
        if label and not numeric and isinstance(last := segments[-1], Paragraph):
            marker = Text(replace(source, role="reference_label"), " [" + label + "]")
            segments[-1] = replace(last, content=(*last.content, marker))
        record = reference_entry(
            tuple(segments),
            source=source,
            label=label if numeric else "",
            doi=doi,
            raw_identifier=identifier,
            title=title,
            year=_reference_year(content, plain),
        )
        record["label"] = label or None
        refs.append(record)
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
        inline_text(read_inline(title_node))
        if title_node
        else page_metadata.get("title") or metadata.get("title")
    )


def extract_markdown(html_text: str, source_url: str, *, metadata=None):
    metadata = dict(metadata or {})
    with html_document(
        "elsevier", html_text, source_url, article_id=str(metadata.get("doi") or "")
    ) as sources:
        return _extract_document(html_text, source_url, metadata, sources)


def _extract_document(html_text, source_url, metadata, sources):
    raise_for_paywall(
        html_text, metadata=metadata, source_url=source_url, provider="elsevier"
    )
    soup = editable_html(html_text)
    body = soup.select_one(BODY_SELECTOR)
    if body is None and soup.select_one("#abstracts .abstract") is None:
        raise HtmlExtractionFailure(
            "article_container_not_found", "ScienceDirect #body was not present."
        )
    page_metadata = parse_html_metadata(html_text, source_url)
    title = extract_title(soup, page_metadata=page_metadata, metadata=metadata)
    author_notes, attribution = _author_panel_sections(
        soup, page_metadata.get("doi"), source_url, sources
    )
    authors = attribution.get("authors") or _article_authors(soup, page_metadata)
    refs = _references(soup, source_url)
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
    _prepare_dom(soup, source_url)
    notes = _take_article_notes(soup, source_url)
    structure_dom = BeautifulSoup("<article></article>", choose_parser())
    container = structure_dom.article
    for node in scope.select(".Appendices, .appendices"):
        node["data-paper-fetch-section-kind"] = "appendix"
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
    _prepare_tables(container, source_url)
    _prepare_figures(container)
    for heading in container.select("h1, h2, h3, h4, h5, h6"):
        if heading.name == "h1":
            heading.name = "h2"
    for node in _top_nodes(
        container, "#abstracts .abstract, .abstracts .abstract, .Abstracts"
    ):
        if "author-highlights" in node.get("class", []):
            node["data-paper-fetch-section-kind"] = "front_matter"
            continue
        node["data-paper-fetch-section-kind"] = "abstract"
        if not node.find(re.compile(r"^h[1-6]$")):
            heading = Tag(
                name="h2",
                attrs={"data-paper-fetch-path": node["data-paper-fetch-path"]},
            )
            heading.string = "Abstract"
            node.insert(0, heading)
    # Without the runtime MathML, CHTML only supplies flattened display text.
    typeset_only = container.select(
        '.math > mjx-container[jax="CHTML"]:has(> mjx-math):not(:has(math))'
    )
    evidence: list[BodyEvidence] = []
    sections = render_source_sections(
        container, source_url=source_url, evidence=evidence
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
                source_selector=source_selector(field),
                language=field.get("lang"),
                segments=(
                    Paragraph(
                        source_ref(field, "paragraph"),
                        read_inline(field, source_url=source_url),
                    ),
                ),
            ),
        )
    sections.extend(notes)
    fields = source_section_diagnostics(sections, title=title)
    fields["semantic_losses"]["formula_fallback_count"] += len(typeset_only)
    markdown = (
        render_provider_preview(
            sections,
            title=title,
            references=[Reference(**ref) for ref in refs],
            resolve=sources.registry.render,
        )
        + "\n"
    )
    diagnostics = assess_html_fulltext_availability(
        markdown,
        {
            **metadata,
            **(
                {"abstract": fields["abstract_text"]} if fields["abstract_text"] else {}
            ),
        },
        provider="elsevier",
        html_text=html_text,
        structure_dom=structure_dom,
        title=title,
        final_url=source_url,
        confirmed_body_sections=evidence,
    )
    extraction = {
        "metadata": page_metadata,
        "page_doi": normalize_doi(page_metadata.get("doi")),
        "extracted_authors": authors,
        "attribution": attribution,
        "references": refs,
        "keywords": keywords,
        **fields,
        "extracted_assets": sources.ordered_asset_rows(),
        "availability_diagnostics": diagnostics.to_dict(),
    }
    if not diagnostics.accepted:
        failure = HtmlExtractionFailure(
            diagnostics.reason, availability_failure_message(diagnostics)
        )
        if (
            (sections or refs)
            and not diagnostics.hard_negative_signals
            and not diagnostics.blocking_fallback_signals
        ):
            extraction["quality_flags"] = [QUALITY_FLAG_RETAINED_SOURCE_SECTIONS]
            failure.partial_extraction = markdown, extraction
        raise failure
    return markdown, extraction

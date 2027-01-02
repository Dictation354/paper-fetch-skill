"""Compare ordered source and model facts without building an expected document."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from html import unescape
from html.entities import html5
from itertools import zip_longest
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeAlias
from urllib.parse import parse_qs, unquote, urljoin, urlsplit
from xml.etree.ElementTree import Element

from bs4 import Comment, NavigableString, Tag
from markdown_it import MarkdownIt
from markdown_it.rules_inline.state_inline import StateInline

from paper_fetch.models.markdown import (
    _find_balanced_markdown_delimiter,
    _split_markdown_image_destination,
)
from paper_fetch.models.segments import (
    CodeBlock,
    ColoredText,
    Inline,
    Link,
    ListBlock,
    MathInline,
    ObjectEmbed,
    Paragraph,
    Segment,
    SourceRef,
    Styled,
    Text,
    walk_content,
)
from paper_fetch.workflow.acceptance.source_coverage import (
    _ACCESS_LABEL,
    has_private_text,
    public_field,
    security_edit_matches,
)

from .fidelity import Checks
from .fidelity_templates import latexml_cell_lines
from .formula_fidelity import check_formula, formula_script, is_source_display
from .mdpi_facts import lazy_equations, preview_for_script
from .source_coverage import tandf_bitmap, wiley_manuscript_badge

if TYPE_CHECKING:
    from paper_fetch.models.objects import ObjectRegistry, Representation

Node: TypeAlias = Tag | Element
Event: TypeAlias = tuple[str, Any]

_STYLES = {
    "sup": "sup",
    "superscript": "sup",
    "sub": "sub",
    "subscript": "sub",
    "inf": "sub",
    "i": "em",
    "italic": "em",
    "em": "em",
    "b": "strong",
    "bold": "strong",
    "strong": "strong",
    "monospace": "code",
    "code": "code",
}
_CLASSES = {
    "monospace": "code",
    "italic": "em",
    "reference-italic": "em",
    "jp-sup": "sup",
    "jp-sub": "sub",
    "jp-italic": "em",
    "jp-bold": "strong",
    "html-italic": "em",
    "html-bold": "strong",
    "ltx_font_bold": "strong",
    "ltx_font_italic": "em",
}
_BLOCKS = {
    "p": "p",
    "para": "p",
    "simple-para": "p",
    "note-para": "p",
    "li": "li",
    "list-item": "li",
    "ul": "ul",
    "itemized-list": "ul",
    "ordered-list": "ol",
    "ol": "ol",
    "dl": "dl",
    "dt": "dt",
    "dd": "dd",
    "table": "table",
    "tr": "tr",
    "td": "td",
    "th": "th",
}


def _name(node: Node) -> str:
    if isinstance(node, Tag):
        return node.name
    return (
        node.tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1]
        if isinstance(node.tag, str)
        else ""
    )


def _attr(node: Node, key: str) -> str | None:
    value = node.get(key)
    if isinstance(value, list):
        return " ".join(value)
    return value


def _items(node: Node, *, typewriter: bool = False) -> Iterator[Node | str]:
    if isinstance(node, Tag):
        for item in node.children:
            if isinstance(item, Tag):
                yield item
            elif isinstance(item, NavigableString) and not isinstance(item, Comment):
                text = str(item)
                if "\n" in text and (
                    typewriter
                    or node.name == "span"
                    and node.find_parent("span", class_="ltx_font_typewriter")
                ):
                    # HTML layout whitespace is separate from an explicit br.
                    if item.next_sibling is None:
                        text = text.rstrip("\n")
                    text = re.sub(r"[ \t]*\n[ \t]*", " ", text)
                yield text
        return
    if node.text:
        yield node.text
    for child in node:
        if _name(child):
            yield child
        if child.tail:
            yield child.tail


def _target(node: Node, base: str) -> str:
    # A same-article ID and an outbound URL have distinct comparison scopes.
    href = (
        _attr(node, "href") or _attr(node, "{http://www.w3.org/1999/xlink}href") or ""
    )
    if _name(node) in {"xref", "cross-ref", "cross-refs"}:
        rid = _attr(node, "rid") or _attr(node, "refid")
        if rid:
            if _attr(node, "ref-type") == "table-fn" and len(rid.split()) == 1:
                return unquote(urljoin(base, href or ("#" + rid.strip())))
            return "#" + rid
    if href.lower().startswith("javascript:") or href == "#":
        return ""
    if isinstance(node, Tag) and "topic-link" in node.get("class", ()):
        address = urlsplit(urljoin(base, href))
        if address.hostname in {
            "sciencedirect.com",
            "www.sciencedirect.com",
        } and address.path.startswith("/topics/"):
            return ""
    if href.startswith("info:doi/"):
        return "https://doi.org/" + href.removeprefix("info:doi/")
    if (
        isinstance(node, Tag)
        and urlsplit(href).scheme == "ttps"
        and urlsplit(href).hostname == "doi.org"
    ):
        citation = node.find_parent(class_="citation")
        if citation:
            for ref in citation.select(".core-xlink-crossref a[href]"):
                target = urlsplit(ref["href"])
                if target.scheme == "https" and target[1:] == urlsplit(href)[1:]:
                    return unquote(ref["href"])
    # Percent-encoded delimiters belong to a value until its field has been
    # checked. Decoding a whole URL first can turn "%26" into a second key.
    return urljoin(base, href) if href and not href.startswith("#") else unquote(href)


def arxiv_list_label(printed: Tag, ordered: bool) -> str:
    # Read the visible characters from the untouched label. In MathML the
    # annotation is metadata even when it contains a second spelling of a mark.
    label = "".join(
        text.strip() for text in printed.strings if not text.find_parent("annotation")
    )
    if not ordered and (
        label in {"•", "◦", "—", "–", "-", "▪"}
        or (label in {"∙", "∘"} and printed.find("mo"))
    ):
        return ""
    return label


def _list_marker(node: Node) -> str:
    if isinstance(node, Tag):
        if printed := node.select_one(":scope > span.label.title-label:first-child"):
            return printed.get_text(strip=True)
        if block := node.select_one(":scope > .ltx_tag_item"):
            return arxiv_list_label(block, node.parent.name == "ol")
        if marker := _attr(node, "data-list-item-label"):
            return marker
        value = _attr(node, "value")
        return value + "." if value else ""
    for child in node:
        if _name(child) == "label":
            return "".join(child.itertext()).strip()
    return ""


@dataclass(frozen=True, slots=True)
class XmlTargets:
    objects: dict[str, Element | None]
    labels: dict[str, str]
    doi: str
    popup_anchors: dict[str, str]
    note_markers: dict[Element, str]
    visible_equations: set[tuple[Tag, Tag]]
    lazy_math: dict[str, Tag]
    canonical: str
    preview_scripts: dict[int, tuple[str, Tag, Tag]]
    projected_frames: dict[int, Tag]
    panel_labels: dict[str, str]


@dataclass(frozen=True, slots=True)
class _Popup:
    ids: tuple[str, ...]
    anchor: str
    href: str

    def matches(self, actual: Link, base: str) -> bool:
        if self.ids != actual.target_ids:
            return False
        if not actual.destination:
            return not self.href and not self.anchor
        if not self.href and len(self.ids) != 1:
            return False
        expected = urljoin(base, self.href or "#" + (self.anchor or self.ids[0]))
        if has_private_text(expected):
            return security_edit_matches(
                expected, urljoin(public_field(base), actual.destination)
            )
        return unquote(urljoin(base, actual.destination)) == unquote(expected)


def _popup(node: Tag, targets: XmlTargets | None, base: str) -> _Popup | None:
    # Viewer commands identify a control. Only the original image or table
    # owning that control proves the final fragment.
    if targets and (viewer := _attr(node, "data-target")):
        if owner := targets.popup_anchors.get("viewer:" + viewer.lstrip("#")):
            return _Popup((owner,), owner, "")
    if _attr(node, "data-popup-event-type") and targets and node.name == "button":
        key = f"{node.get('data-popup-event-type')}:{node.get('data-id')}"
        if identity := targets.popup_anchors.get(key):
            return _Popup((identity,), identity, "")
    rid = _attr(node, "data-xml-rid")
    if _attr(node, "data-label") in {"reference", "footnote", "equation"}:
        rid = _attr(node, "data-rid")
    if not rid:
        rid = (
            _attr(node, "data-modal-source-id")
            or _attr(node, "ref-data-modal-source-id")
            or _attr(node, "reveal-id")
        )
        if not rid and not _attr(node, "data-target"):
            rid = _attr(node, "data-open")
    ids = (rid or "").split()
    href = (_attr(node, "href") or "").strip()
    if not ids:
        if (
            targets
            and href.startswith("#")
            and (alias := targets.popup_anchors.get(href[1:].casefold()))
        ):
            if alias != href[1:]:
                return _Popup((alias,), alias, "")
            source = urlsplit(base)
            if (
                targets.canonical
                and source.hostname in {"nature.com", "www.nature.com"}
                and parse_qs(source.query).get("error") == ["cookies_not_supported"]
                and (article := urlsplit(urljoin(base, targets.canonical)))[:3]
                == source[:3]
                and not article.query
                and not article.fragment
            ):
                return _Popup((alias,), alias, urljoin(article.geturl(), href))
        if (
            targets
            and href.startswith("#")
            and len(href) > 1
            and urlsplit(base).hostname
            not in {"sciencedirect.com", "www.sciencedirect.com"}
        ):
            return _Popup((href[1:],), href[1:], href)
        return None
    if href.lower().startswith("javascript:") or href == "#":
        href = ""
    if href and urlsplit(urljoin(base, href))[:3] != urlsplit(base)[:3]:
        return None
    key = ids[0].casefold()
    anchor = targets.popup_anchors.get(key, "") if len(ids) == 1 and targets else ""
    if anchor and _attr(node, "data-xml-rid") and href == "#core-collateral-" + ids[0]:
        href = "#" + anchor
    return _Popup(tuple(ids), anchor, href)


def xml_targets(nodes: Mapping[str, Node]) -> XmlTargets:
    """Index source labels and explicit popup ownership without resolving production links."""
    objects: dict[str, Element | None] = {}
    labels: dict[str, str] = {}
    doi = ""
    popup_anchors: dict[str, str] = {}
    dialogs: set[str] = set()
    openers: dict[str, set[str]] = {}
    visible_equations: set[tuple[Tag, Tag]] = set()
    canonical = ""
    nuxt = None
    sections: dict[str, Tag] = {}
    preview_scripts: dict[int, tuple[str, Tag, Tag]] = {}
    for path, node in nodes.items():
        if isinstance(node, Tag):
            if node.name == "script" and node.get("id") == "__NUXT_DATA__":
                nuxt = node
            if node.name == "script" and (preview := preview_for_script(node)):
                preview_scripts[id(node)] = (path, node, preview)
            if node.name == "link" and "canonical" in node.get("rel", ()):
                canonical = str(node.get("href", ""))
            if node.name in {"mjx-lazy", "mjx-math"}:
                owner = node.find_parent(id=bool)
                if owner:
                    sections[str(owner["id"])] = owner
            if (
                "NLM_disp-formula" in node.get("class", ())
                and "disp-formula" in node.get("class", ())
                and not node.find_parent(class_="hidden")
                and (picture := node.find_previous_sibling())
                and "NLM_disp-formula-image" in picture.get("class", ())
            ):
                visible_equations.add((picture, node))
            if node.name != "a" and (viewer := _attr(node, "data-target")):
                owner = node.find_parent(["figure", "table"], id=True)
                if not owner and (wrapper := node.find_parent(class_="figure-wrap")):
                    owner = wrapper.find(["figure", "table"], id=True, recursive=False)
                if owner:
                    popup_anchors["viewer:" + viewer.lstrip("#")] = str(owner["id"])
            classes = node.get("class", ())
            if node.get("id") and (
                "html-table_show" in classes or "html-fig_show" in classes
            ):
                dialogs.add(str(node["id"]))
            if node.get("href", "").startswith("#") and (
                "html-tablepopup-link" in classes
                or "html-figpopup-link" in classes
                or (
                    node.name == "a"
                    and node.parent
                    and (
                        "html-table-wrap" in node.parent.get("class", ())
                        or "html-fig-wrap" in node.parent.get("class", ())
                    )
                )
            ):
                owner = node.find_parent(
                    class_=["html-fig-wrap", "html-table-wrap"], id=True
                )
                if owner:
                    target = unquote(str(node["href"])[1:])
                    openers.setdefault(target, set()).add(str(owner["id"]))
            if node.name == "a" and (control := _attr(node, "data-id")):
                if node.find_parent(class_="figureView") and (
                    image := node.find("img", id=True)
                ):
                    popup_anchors["fig:" + control] = str(image["id"])
                elif _attr(node, "data-popup-event-type") == "table" and (
                    table := node.find_parent(class_="tableDownloadOption", id=True)
                ):
                    popup_anchors["table:" + control] = str(table["id"])
            identity = _attr(node, "id") or _attr(node, "name")
            # The Oxford bibliography uses the data ID for popup commands
            # and an independent, browser-addressable ID on the same record.
            if (
                identity
                and "ref-content" in classes
                and node.find_parent(class_="ref-list")
                and (citation := _attr(node, "data-id"))
            ):
                popup_anchors[citation.casefold()] = identity
            if not identity and (key := _attr(node, "data-content-id")):
                references = node.select(":scope > .ref .mixed-citation[id]")
                if len(references) == 1:
                    identity = str(references[0]["id"])
                else:
                    popup_anchors.setdefault(key.casefold(), key)
            if (
                not identity
                and "footnote" in classes
                and node.find_parent(class_="table-wrap-foot")
                and (sibling := node.find_previous_sibling())
                and sibling.name == "span"
            ):
                identity = _attr(sibling, "id")
            if identity:
                for attr in (
                    "id",
                    "content-id",
                    "data-content-id",
                    "data-legacyid",
                    "data-legacy-id",
                    "data-bib-id",
                ):
                    if alias := (_attr(node, attr) or "").casefold():
                        previous = popup_anchors.get(alias)
                        if (
                            previous
                            and previous != identity
                            and previous.casefold() != alias
                        ):
                            popup_anchors[alias] = ""
                        else:
                            popup_anchors[alias] = identity
                if (
                    identity.startswith("jumplink-")
                    and "disp-formula" in (_attr(node, "class") or "").split()
                ):
                    popup_anchors.setdefault(
                        identity.removeprefix("jumplink-").casefold(), identity
                    )
        if not isinstance(node, Element):
            continue
        name = _name(node)
        if (
            name == "article-id"
            and node.get("pub-id-type") == "doi"
            and "/article-meta[" in path
        ):
            doi = "".join(node.itertext()).strip().casefold()
        if (
            name in {"table-wrap", "fig", "disp-formula", "sec", "app"}
            or (
                name == "mlabeledtr" and "/disp-formula[" in path and "/mtable[" in path
            )
        ) and (key := node.get("id")):
            objects[key] = node if key not in objects else None
        if name not in {"ref", "table-wrap", "fig", "disp-formula", "sec"} or not (
            key := node.get("id")
        ):
            continue
        labels[key] = (
            ""
            if key in labels
            else next(
                (
                    " ".join("".join(c.itertext()).split())
                    for c in node
                    if _name(c) == "label"
                ),
                "",
            )
        )
    # A visible object and its media_ gallery copy may open the same dialog.
    # A link in a caption is not a control for its enclosing object.
    for dialog in dialogs & openers.keys():
        candidates = openers[dialog]
        main = {
            key
            for key in candidates
            if not (key.startswith("media_") and key[6:] in candidates)
        }
        if len(main) == 1:
            popup_anchors[dialog.casefold()] = next(iter(main))
    lazy = (
        lazy_equations(nuxt, canonical, sections)
        if nuxt and canonical and sections
        else {}
    )
    return XmlTargets(
        objects,
        labels,
        doi,
        popup_anchors,
        {},
        visible_equations,
        lazy,
        canonical,
        preview_scripts,
        {},
        {},
    )


def bind_lazy_displays(
    checks: Checks, nodes: Mapping[str, Node], targets: XmlTargets
) -> None:
    """A lazy MDPI display has its own block address and an inline data witness."""
    if not targets.lazy_math:
        return
    for node in nodes.values():
        if (
            isinstance(node, Tag)
            and node.name == "mjx-container"
            and is_source_display(node)
        ):
            if lazy := node.find("mjx-lazy", recursive=False):
                key = _attr(lazy, "data-mjx-lazy") or ""
                if key in targets.lazy_math:
                    checks.recovered_math[id(node)] = targets.lazy_math[key]


def _citation_label(witness: str, actual: str) -> bool:
    # Only the parenthesized year ends the short natbib label. A group
    # author can include a campaign year in its name.
    date = re.search(r"\(\d{4}[a-z]?\)", witness)
    facts = re.findall(r"\w+", witness[: date.end()] if date else witness)
    return bool(facts) and re.findall(r"\w+", actual) == facts


def _publisher_ref(link: str, doi: str, key: str) -> bool:
    target = urlsplit(link)
    return (
        target.scheme == "https"
        and target.netloc == "journals.plos.org"
        and target.path.endswith("/article")
        and target.fragment == key
        and parse_qs(target.query).get("id") == [doi]
    )


def _empty_jats_ref(
    node: Element, targets: XmlTargets, source_url: str
) -> Iterator[Event]:
    keys = node.get("rid", "").split()
    if node.get("ref-type") == "bibr":
        parens = node.get("id", "").startswith("paren.")
        if parens:
            yield "text", "("
        for child in node:
            if child.get("content-type") == "pre":
                yield from source_events(child, source_url, targets=targets)
        for i, key in enumerate(keys):
            if i:
                yield "text", ";"
            yield "a", "#" + key
            yield "citation", targets.labels.get(key, "")
            yield "/a", ""
        for child in node:
            if child.get("content-type") == "post":
                yield "text", ", "
                yield from source_events(child, source_url, targets=targets)
        if parens:
            yield "text", ")"
    else:
        yield "a", "#" + " ".join(keys)
        # Empty Copernicus pointers use a unique, typed target. Unnumbered
        # figures may have only a caption, leaving the XML id as their label.
        labels = []
        kind = node.get("ref-type")
        for key in keys:
            obj = targets.objects.get(key)
            if (
                obj is not None
                and kind == "disp-formula"
                and _name(obj) == "mlabeledtr"
            ):
                cells = [c for c in obj if _name(c) == "mtd"]
                labels.append(
                    (" ".join("".join(cells[0].itertext()).split()) or key)
                    if len(cells) > 1
                    else ""
                )
                continue
            if obj is None or not (
                _name(obj) == kind
                or (kind == "table" and _name(obj) == "table-wrap")
                or (kind == "sec" and _name(obj) == "app")
            ):
                labels.append("")
                continue
            fields = {
                _name(c): " ".join("".join(c.itertext()).split())
                for c in obj
                if _name(c) in {"title", "label"}
            }
            labels.append(
                fields.get("label")
                or targets.panel_labels.get(key)
                or fields.get("title")
                or key
            )
        yield "object_label", tuple(labels)
        yield "/a", ""


_FONT_RESET = {
    "strong": "ltx_font_medium",
    "em": "ltx_font_upright",
    "code": "ltx_font_serif",
}


def _latexml_highlight(item: Tag, color: str) -> bool:
    cell = item.parent
    if (
        not cell.css.match("figure.ltx_table > table.ltx_tabular > tbody > tr > td")
        or not cell.find_parent("figure").select_one(
            ":scope > figcaption .ltx_tag_table"
        )
        or cell.get("style") != f"--ltx-bg-color:{color};"
        or not cell.parent.find("td", style=False, recursive=False)
    ):
        return False
    # Read the coloured column numbers independently for each physical row.
    # Reject a fixed highlight that never switches to another column.
    selected = []
    cells = cell.parent.find_all("td", recursive=False)
    column = next(i for i, value in enumerate(cells) if value is cell)
    for row in cell.parent.parent.find_all("tr", recursive=False):
        peers = row.find_all("td", recursive=False)
        if len(peers) != len(cells) or row.select_one("[rowspan],[colspan]"):
            continue
        indices = {
            i
            for i, peer in enumerate(peers)
            if peer.get("style") == cell["style"]
            and (child := peer.select_one(":scope > span.ltx_text:only-child"))
            and child.get("class") == ["ltx_text"]
            and not child.find(True)
            and child.get_text(strip=True) == peer.get_text(strip=True) != ""
            and str(child.get("style", "")).endswith(cell["style"])
        }
        if indices and len(indices) < len(cells):
            selected.append(indices)
    return bool(
        any(column not in group for group in selected)
        and any(column in group for group in selected)
        and any(x - y and y - x for x in selected for y in selected)
    )


def _latexml_category(item: Tag, color: str) -> bool:
    page = item.find_parent("article", class_="ltx_document")
    if not page or not item.find_parent(["p", "figcaption", "th"]) or item.find(True):
        return False

    def colors(node: Tag, font: str) -> set[str]:
        return {
            match[1]
            for span in node.find_all("span", class_=font, style=True)
            if not span.find(True)
            and "ltx_text" in span["class"]
            and (
                match := re.search(r"--ltx-fg-color:(#[0-9a-fA-F]{6});$", span["style"])
            )
        }

    keys = [
        colors(caption, "ltx_font_bold")
        for caption in page.select(
            "figure.ltx_figure > figcaption:has(.ltx_tag_figure)"
        )
    ]
    for block in page.select("p.ltx_p:has(span.ltx_font_italic[style])"):
        names, examples = (
            colors(block, "ltx_font_bold"),
            colors(block, "ltx_font_italic"),
        )
        if (
            len(names) == len(examples) == 2
            and names in keys
            and (
                "ltx_font_bold" in item["class"]
                and color in names
                or "ltx_font_italic" in item["class"]
                and color in examples
            )
        ):
            return True
    return False


def _legend_mark(item: Tag) -> Event | None:
    """Read the native LaTeXML key on the untouched owner."""
    classes = item.get("class", ())
    if "ltx_text" not in classes:
        return None
    single = "ltx_underline" in classes
    if raw := item.get("style"):
        bg = re.search(r"--ltx-bg-color:(#[a-fA-F0-9]{6});$", str(raw))
        if bg and classes == ["ltx_text"] and _latexml_highlight(item, bg[1]):
            return "mark", "background-color:" + bg[1]
        fg = re.search(r"--ltx-fg-color:(#[a-fA-F0-9]{6});$", str(raw))
        if (
            fg
            and set(classes) & {"ltx_font_bold", "ltx_font_italic"}
            and _latexml_category(item, fg[1])
        ):
            return "span", "color:" + fg[1]
        color = re.fullmatch(r"--ltx-fg-color:(#[a-fA-F0-9]{6});", str(raw))
        if color and (table := item.find_parent("figure", class_="ltx_table")):
            caption = table.find("figcaption", recursive=False)
            if caption and caption.find(class_="ltx_tag_table"):
                key = {s["style"] for s in caption.find_all("span", style=True)}
                values = {
                    s["style"]
                    for s in table.select("td .ltx_text[style]")
                    if str(s["style"]).startswith("--ltx-fg-color:")
                }
                if raw in key and len(values) > 1 and values <= key:
                    return "u" if single else "span", "color:" + color[1]
    if single or "ltx_ulem_uuline" in classes:
        if single and (owner := item.find_parent("figure", class_="ltx_table")):
            key = owner.find("figcaption", recursive=False)
            cell = item.parent
            if (
                key
                and key.find(class_="ltx_tag_table")
                and (
                    item.find_parent("figcaption") is key
                    or cell.css.match("td, th, span.ltx_td")
                    and len(cell.find_all(recursive=False)) == 1
                    and cell.get_text(strip=True) == item.get_text(strip=True)
                    or key.select_one(".ltx_underline.ltx_font_bold")
                    and "ltx_font_bold" in classes
                    and item.css.match(
                        "td > .ltx_inline-block:only-child > .ltx_p:only-child > :only-child"
                    )
                    and item.find_parent("td").get_text(strip=True)
                    == item.get_text(strip=True)
                )
            ):
                return "u", ""
        section = item.find_parent("section")
        if single and section and section.css.match("section.ltx_subsubsection"):
            paragraphs = section.select(":scope > div.ltx_para > p.ltx_p")
            if (
                paragraphs
                and any(item.parent is p for p in paragraphs)
                and paragraphs[0].select_one(":scope > span.ltx_text.ltx_underline")
                and any(
                    p.select_one(":scope > span.ltx_text.ltx_underline")
                    for p in paragraphs[1:]
                )
            ):
                return "u", ""
        if section and any(
            p.find(class_="ltx_underline") and p.find(class_="ltx_ulem_uuline")
            for p in section.select(":scope > .ltx_para > p.ltx_p")
        ):
            return "u", "" if single else "text-decoration-style:double"
    return None


def source_events(
    node: Node,
    source_url: str = "",
    *,
    rendered: bool = False,
    omit: Node | tuple[Tag, ...] | None = None,
    targets: XmlTargets | None = None,
    inherited_font: str = "",
    slots: dict[int, str] | None = None,
) -> Iterator[Event]:
    """Read only boundaries, text, explicit marks and targets of this source node."""
    active = False
    for item in _items(node, typewriter=inherited_font == "code"):
        if slots and id(item) in slots:
            yield "object_slot", slots[id(item)]
            continue
        if item is omit or isinstance(omit, tuple) and any(item is n for n in omit):
            continue
        if inherited_font:
            # LaTeXML may reset one font property inside an otherwise styled run.
            reset = _FONT_RESET[inherited_font]
            nested = (
                isinstance(item, Tag)
                and "ltx_note" not in item.get("class", ())
                and item.find(class_=reset) is not None
            )
            styled = not nested and not (
                isinstance(item, Tag)
                and (
                    reset in item.get("class", ())
                    or inherited_font == "code"
                    and item.name == "math"
                )
            )
            if styled != active:
                yield inherited_font if styled else "/" + inherited_font, ""
                active = styled
            if (
                nested
                and isinstance(item, Tag)
                and (item.name == "span" or item.css.match("cite.ltx_cite"))
            ):
                yield from source_events(
                    item, source_url, targets=targets, inherited_font=inherited_font
                )
                continue
        if isinstance(item, str):
            if (
                not rendered
                and isinstance(node, Tag)
                and node.name == "a"
                and node.get("download")
                and len(node.contents) == 1
                and item.strip() == "Download"
                and urlsplit(source_url).hostname in {"pnas.org", "www.pnas.org"}
                and node.css.match(
                    "#supplementary-materials > .core-supplementary-material "
                    "> .core-link > ul > li > a[download][href]"
                )
                and unquote(urlsplit(str(node["href"])).path.rsplit("/", 1)[-1])
                == node["download"]
            ):
                # These list controls display the native download filename.
                item = str(node["download"])
            if (
                not rendered
                and isinstance(node, Tag)
                and node.name == "p"
                and (urlsplit(source_url).hostname or "").endswith(".tandfonline.com")
            ):
                item = re.sub(r"(?<= )\u2063\u2063(?=[A-Za-z])", "", item)
            if (
                not rendered
                and "$" in item
                and isinstance(node, Tag)
                and node.name == "p"
                and urlsplit(source_url).hostname == "www.the-innovation.org"
                and node.find_parent("section", class_=["section1", "section2"])
            ):
                # The official htmlContent field has no child tag for inline TeX.
                for i, piece in enumerate(
                    re.split(r"(?<![\\$])\$([^$\n]+)\$(?![\w$])", item)
                ):
                    if i % 2:
                        formula = Tag(name="tex-math")
                        formula.string = piece
                        yield "math", formula
                    else:
                        yield "text", piece
                continue
            if rendered and _name(node) not in {"pre", "code"}:
                for i, piece in enumerate(
                    re.split(r"(?<!\\)\$((?:\\.|[^$\\])+)\$", item)
                ):
                    yield ("math" if i % 2 else "text"), piece
            else:
                yield "text", item
            continue
        name = _name(item)
        classes = (_attr(item, "class") or "").split()
        if isinstance(item, Tag) and rendered and name in {"span", "u", "mark"}:
            yield name, item.get("style", "")
            yield from source_events(item, source_url, rendered=True)
            yield "/" + name, ""
            continue
        if isinstance(item, Tag) and not rendered:
            if (
                name == "span"
                and {"ltx_ERROR", "undefined"} <= set(classes)
                and item.find_parent("article", class_="ltx_document")
                and not item.find_parent("math")
                and not item.find(True)
                and re.fullmatch(r"\\[A-Za-z@]+\*?", item.get_text(strip=True))
            ):
                continue
            if "ltx_tabular" in classes and (lines := latexml_cell_lines(item)):
                for index, line in enumerate(lines):
                    if index:
                        yield "br", ""
                    yield from source_events(line, source_url, targets=targets)
                continue
            if (
                name == "span"
                and {"ltx_text", "ltx_font_typewriter"} <= set(classes)
                # Note and bibliography checks use detached source subtrees.
                and item.find_parent(
                    class_=["ltx_document", "ltx_note_content", "ltx_bibitem"]
                )
                and not item.find_parent(["svg", "math", "pre", "code"])
                and not item.find_parent(class_="ltx_listing")
            ):
                # The text run carries its own font, independently of a link
                # around it. A nested serif reset leaves its weight intact.
                bold = "ltx_font_bold" in classes
                if bold:
                    yield "strong", ""
                yield from source_events(
                    item,
                    source_url,
                    targets=targets,
                    inherited_font="code",
                    omit=omit,
                    slots=slots,
                )
                if bold:
                    yield "/strong", ""
                continue
            if name == "span" and (legend := _legend_mark(item)):
                yield legend
                yield from source_events(
                    item,
                    source_url,
                    targets=targets,
                    inherited_font=(
                        "strong"
                        if "ltx_font_bold" in classes
                        else "em"
                        if "ltx_font_italic" in classes
                        else ""
                    ),
                )
                yield "/" + legend[0], ""
                continue
            if name == "span" and {
                "ltx_text",
                "ltx_font_bold",
                "ltx_font_italic",
            } <= set(classes):
                # A weight reset inside italic text affects only the bold run.
                outer, inner = (
                    ("em", "strong")
                    if item.find(class_="ltx_font_medium")
                    else ("strong", "em")
                )
                yield outer, ""
                yield from source_events(
                    item, source_url, targets=targets, inherited_font=inner
                )
                yield "/" + outer, ""
                continue
            if (
                name == "span"
                and classes == ["mathFormula"]
                and urlsplit(source_url).hostname == "pubs.rsc.org"
                and item.find_parent(class_="article-section-wrapper")
                and set(item.attrs) == {"class"}
                and not item.contents
                and isinstance(following := item.next_sibling, Tag)
                and (
                    following.name == "math"
                    and (
                        symbol := following.select_one(
                            ":scope > mi:only-child, "
                            ":scope > mrow:only-child > mover[accent=true]:only-child "
                            "> mrow:has(> mtext) + mo"
                        )
                    )
                    or following.css.match("mjx-container.MathJax")
                    and (
                        symbol := following.select_one(
                            ":scope > mjx-math[aria-hidden=true] + mjx-assistive-mml > math"
                        )
                    )
                )
                and symbol.get_text(strip=True)
            ):
                # The immediately following MathML is checked in its own place.
                continue
            if (
                "MathJax_Processed" in classes
                and "MathJax" in classes
                and targets
                and item.select_one(':scope > nobr > span.math[id^="MathJax-Span-"]')
                and not item.find(["img", "a", "math", "table"])
            ):
                preview = targets.projected_frames.get(id(item))
                if (
                    (script := item.find_next_sibling())
                    and (pair := targets.preview_scripts.get(id(script)))
                    and item.get("id") == script["id"] + "-Frame"
                ):
                    preview = pair[2]
                if preview and item.get_text(strip=True) == preview.get_text(
                    strip=True
                ):
                    continue
            if name == "script" and formula_script(item):
                if not targets or id(item) not in targets.preview_scripts:
                    yield "math", item
                continue
            if name == "figcaption" and item.find_parent("figcaption"):
                # The child figure owns and independently verifies the text.
                yield "caption", id(item)
                continue
            if (
                name == "span"
                and "__cf_email__" in classes
                and item.css.match(
                    ":is(.chapter-para,.info-author-correspondence [content-id])"
                    " > a[href^='/cdn-cgi/l/email-protection'] > span:only-child"
                )
                and (field := _attr(item, "data-cfemail"))
                and re.fullmatch(r"(?:[0-9a-fA-F]{2}){2,}", field)
            ):
                yield "contact", bytes.fromhex(field)
                continue
            if (
                (
                    name == "mjx-math"
                    or name == "mjx-lazy"
                    and item.css.match(
                        ".fallback__mathEquation[data-altimg] + mjx-container > mjx-lazy"
                    )
                )
                and item.get("aria-hidden") == "true"
                and isinstance(item.parent, Tag)
                and item.parent.name == "mjx-container"
                and item.parent.select_one(":scope > mjx-assistive-mml > math")
            ):
                # The visual MathJax layer may contain individual mjx-utext
                # glyphs. Its sibling owns the complete MathML expression.
                continue
            if (
                name == "p"
                and not item.get_text(strip=True)
                and not item.find(lambda el: el.name != "content")
            ):
                continue
            if name == "iframe" and item.find_parent(id="supplementary_data_contents"):
                player = urlsplit(_attr(item, "src"))
                if player.hostname in {
                    "www.youtube-nocookie.com",
                    "www.youtube.com",
                } and player.path.startswith("/embed/"):
                    yield "a", unquote(player.geturl())
                    yield "text", _attr(item, "title") or "Supplemental video"
                    yield "/a", ""
                    continue
        # A publisher's otherwise empty math span owns its sole MathJax
        # rendition. The captured MathML inside it still supplies all symbols.
        if (
            isinstance(item, Tag)
            and name == "span"
            and "math" in classes
            and item.select_one(
                ":scope > mjx-container[data-paper-fetch-mathml]:only-child"
            )
            and not item.find(string=lambda s: s.strip(), recursive=False)
        ):
            yield "math", item
            continue
        if (
            isinstance(item, Tag)
            and name == "mjx-container"
            and item.get("data-paper-fetch-mathml")
        ):
            yield "math", item
            continue
        if (
            name == "mjx-container"
            and targets
            and isinstance(item, Tag)
            and (key := _attr(item, "ctxtmenu_counter"))
            and key in targets.lazy_math
            and item.find("mjx-math", recursive=False)
        ):
            yield "math", targets.lazy_math[key]
            continue
        if name == "mjx-lazy" and targets and isinstance(item, Tag):
            yield (
                "math",
                targets.lazy_math.get(_attr(item, "data-mjx-lazy") or "", item),
            )
            continue
        if (
            "hidden" in classes
            and isinstance(item, Tag)
            and targets
            and targets.visible_equations
            and (rid := item.get("id"))
            and (ref := item.find_previous_sibling())
            and ref.find("a", attrs={"data-label": "equation", "data-rid": rid})
            and tuple(_items(item)) in targets.visible_equations
        ):
            # A popup is a copy only if the whole image and formula pair is identical.
            continue
        if (
            isinstance(item, Tag)
            and "ltx_note" in classes
            and {"ltx_role_footnote", "ltx_role_endnote"}.intersection(classes)
            and item.select_one(".ltx_note_content")
        ):
            # The popup is delivered once after the owning paragraph. Check
            # the original callout here and its distinct text in the template.
            if callout := item.select_one(":scope > .ltx_note_mark"):
                yield "sup", ""
                yield from source_events(callout, source_url, targets=targets)
                yield "/sup", ""
            continue
        if "ltx_tag_item" in classes and _name(node) == "li":
            if isinstance(item, Tag) and item.select_one(".ltx_graphics"):
                yield from source_events(item, source_url, targets=targets)
            continue
        if (
            _name(node) == "li"
            and isinstance(item, Tag)
            and item.css.match("span.label.title-label:first-child")
        ):
            continue
        if (
            name == "fn"
            and isinstance(item, Element)
            and targets
            and item in targets.note_markers
        ):
            # The adjacent Copernicus xref already supplied the marker and
            # target. Its definition is independently checked in Notes.
            if (
                isinstance(node, Element)
                and item.get("id")
                and (position := list(node).index(item))
                and _name(ref := node[position - 1]) == "xref"
                and ref.get("ref-type") == "fn"
                and ref.get("rid") == item.get("id")
                and not (ref.tail or "").strip()
                and (ref.findtext("{*}sup") or "").strip() == targets.note_markers[item]
            ):
                continue
            yield "sup", ""
            yield "text", targets.note_markers[item]
            yield "/sup", ""
            continue
        if (
            isinstance(item, Tag)
            and is_source_display(item)
            and not item.find_parent(["table", "figure"])
        ):
            if item.css.match(
                "li > div > .NLM_disp-formula.disp-formula"
            ) and item.select_one(
                ":scope > img[data-formula-source]:first-child + math:last-child"
            ):
                # The T&F display occupies a separate paragraph inside the
                # item. Compare its MathML here, including its position.
                yield "p", ""
                yield "math", item
                yield "/p", ""
                continue
            yield "display", str(item.get("id", ""))
            continue
        if isinstance(item, Tag) and (
            ("inline-eqn" in classes and item.select_one("img[role=math][alt]"))
            or ("inline-equation" in classes and item.find("img") is not None)
            or (
                name == "img"
                and "content-image" in classes
                and urlsplit(source_url).hostname == "pubs.rsc.org"
                and re.search(r"-t\d+\.", str(item.get("path-from-xml", "")), re.I)
            )
        ):
            yield "math", item
            continue
        if name == "xref" and isinstance(item, Element) and targets and item.get("rid"):
            if (
                item.get("ref-type")
                in {"bibr", "fig", "table", "disp-formula", "sec", "app"}
                and not (item.text or "").strip()
                and all(
                    _name(c) == "named-content"
                    and c.get("content-type") in {"pre", "post"}
                    and not (c.tail or "").strip()
                    for c in item
                )
                and (urlsplit(source_url).hostname or "").endswith(".copernicus.org")
            ):
                yield from _empty_jats_ref(item, targets, source_url)
                continue
        if (
            name == "inline-formula"
            and isinstance(item, Element)
            and targets
            and targets.doi.startswith("10.1371/journal.")
            and len(item)
            and all(
                not run.strip()
                if isinstance(run, str)
                else _name(run) == "underline"
                and not len(run)
                and (run.text or "").strip()
                for run in _items(item)
            )
        ):
            for run in _items(item):
                if isinstance(run, str):
                    yield "text", run
                else:
                    yield "u", ""
                    yield "text", run.text
                    yield "/u", ""
            continue
        if name in {
            "inline-formula",
            "formula",
            "disp-formula",
            "math",
            "tex-math",
            "inline-equation",
            "display-equation",
        } or (
            "mathjax-tex" in classes
            or "core-math" in classes
            or "mathFormula" in classes
            or (
                isinstance(item, Tag)
                and set(classes)
                & {
                    "inline-eqn",
                    "display-eqn",
                    "inlineFormula",
                    "inline-formula",
                    "disp-formula",
                }
                and item.select_one(
                    'script[type^="math/tex"], .tex-math, .alternatives > img.mathjax-alternative'
                )
            )
            or (
                "inline-formula" in classes
                and isinstance(item, Tag)
                and (
                    item.find(["math", "tex-math"])
                    or name == "img"
                    or (
                        urlsplit(source_url).hostname == "academic.oup.com"
                        and item.select_one(
                            ':scope > img[alt="formula"][src][data-path-from-xml]:only-child'
                        )
                        and not item.get_text(strip=True).strip("\u2060")
                    )
                    or item.get_text(strip=True)
                    .lstrip("\u2060\u200b\ufeff")
                    .startswith("|$")
                )
            )
        ):
            yield "math", item
            continue
        if isinstance(item, Element) and item.tag == "{urn:paper-fetch:xml}instruction":
            if item.get("target") == "xmltex" and any(
                command in item.get("data", "")
                for command in (
                    r"\hack{\hfill\break}",
                    r"\hack{\newline}",
                    r"\hack{\\}",
                )
            ):
                yield "br", ""
            continue
        if isinstance(item, Element) and name in {"hsp", "space"}:
            yield "text", " "
            continue
        if (
            isinstance(item, Element)
            and name == "etal"
            and not "".join(item.itertext()).strip()
        ):
            following = (item.tail or "").lstrip()
            if (
                not following
                and isinstance(node, Element)
                and _name(node) == "person-group"
                and node[-1] is item
                and (node.tail or "").startswith(".")
            ):
                # The original citation owns this punctuation, outside the group.
                yield "text", "et al"
                return
            yield "text", "et al" if following.startswith(".") else "et al."
            continue
        if name in {"br", "break", "line-break"}:
            yield "br", ""
            continue
        if (
            name == "svg"
            and isinstance(item, Tag)
            and (
                item.css.match(
                    "article.ltx_document figure > figcaption svg.ltx_picture"
                )
                or item.css.match(
                    "article.ltx_document figure.ltx_table td > .ltx_inline-block > svg.ltx_picture"
                )
                and item.find("foreignobject")
            )
        ):
            # Each vector occupies one inline position, including a legend
            # symbol before a separate MathML expression.
            yield "image", item
            continue
        if (
            name == "object"
            and isinstance(item, Tag)
            and "ltx_graphics" in classes
            and item.get("type") == "image/svg+xml"
            and item.get("data")
            and item.find_parent("article", class_="ltx_document")
        ):
            yield "image", urljoin(source_url, str(item["data"]))
            continue
        if name in {"img", "graphic", "inline-graphic"}:
            if isinstance(item, Tag):
                image = urlsplit(urljoin(source_url, _attr(item, "src") or ""))
                if wiley_manuscript_badge(item):
                    continue
                if (
                    image.hostname == "cdn.images.iop.org"
                    and item.get("align") == "baseline"
                    and (glyph := re.fullmatch(r"/Entities/(\w+)\.gif", image.path))
                ):
                    from html.entities import html5

                    reference = html5.get(str(item.get("alt", "")) + ";")
                    if reference and html5.get(glyph[1] + ";") == reference:
                        yield "text", reference
                        continue
                if (image.hostname or "").endswith(
                    ".wiley.com"
                ) and image.path.startswith("/cms/asset/"):
                    urn = str(item.get("alt", "")).split(":")
                    if (
                        len(urn) == 6
                        and urn[:2] == ["urn", "x-wiley"]
                        and urn[3] == "media"
                        and re.fullmatch(re.escape(urn[4]) + r"-math-\d+", urn[5])
                        and image.path.rsplit("/", 1)[-1].rsplit(".", 1)[0] == urn[5]
                    ):
                        yield "math", item
                        continue
                if (
                    not rendered
                    and image.hostname == "media.springernature.com"
                    and re.search(
                        r"/springer-static/image/art:10\.\d+/[^/]+/MediaObjects/[^/]+_IEq\d+_HTML\.(?:gif|png|jpg)$",
                        unquote(image.path),
                        re.I,
                    )
                ):
                    yield "math", item
                    continue
            if (
                isinstance(node, Tag)
                and "NLM_disp-formula" in node.get("class", [])
                and _attr(item, "src") == "//:0"
                and node.find("math")
            ):
                continue
            yield "image", _attr(item, "src") or _target(item, source_url)
            continue
        if (
            name == "table"
            and isinstance(item, Tag)
            and "ltx_eqn_table" in classes
            and item.find_parent("li")
        ):
            # Rows in a LaTeXML list are display blocks, checked (including
            # the exact number and location) by the equation-layout template.
            for row in item.find_all("tr"):
                if row.find("math") or row.get_text(strip=True):
                    yield "p", ""
                    if row.find("math"):
                        for cell in row.find_all(["td", "th"], recursive=False):
                            phrase = cell.select_one(".ltx_markedasmath:has(math)")
                            if phrase:
                                yield from source_events(
                                    phrase, source_url, targets=targets
                                )
                            else:
                                for math in cell.find_all("math"):
                                    yield "math", math
                        for label in row.select(".ltx_eqn_eqno .ltx_tag"):
                            yield "text", label.get_text(strip=True)
                    else:
                        yield from source_events(row, source_url, targets=targets)
                    yield "/p", ""
            continue
        if name == "table":
            yield "table", item
            continue
        if name == "label" and _name(node) == "list-item":
            continue
        if isinstance(item, Tag):
            if (
                name == "a"
                and set(classes) & {"open-figure-link", "ppt-figure-link"}
                and "figure-extra" in (_attr(node, "class") or "").split()
                and item.find_parent("figcaption")
            ):
                continue
            if (
                name == "span"
                and item.get("aria-hidden") == "true"
                and item.get("style") == "display: none;"
                and item.get_text(strip=True) == "."
                and item.find_parent(class_="table-overflow")
            ):
                continue
            if "off-screen" in classes and (
                item.find_parent(class_="ref-lnk")
                or item.find_parent(
                    "a", attrs={"data-label": ["reference", "footnote", "equation"]}
                )
            ):
                continue
            if (
                "NLM_disp-formula-image" in classes
                and (native := item.find_next_sibling())
                and "NLM_disp-formula" in native.get("class", ())
                and (native.find("math") or tandf_bitmap(native))
            ):
                continue
            if "NLM_disp-formula" in classes and tandf_bitmap(item):
                yield "math", item
                continue
        style = _STYLES.get(name) or next(
            (_CLASSES[c] for c in classes if c in _CLASSES), None
        )
        if (
            not rendered
            and name == "sup"
            and isinstance(item, Tag)
            and item.css.match(".bodyCssRoot sup > a[href] > sup:only-child")
            and item.parent.parent.get_text(strip=True) == item.get_text(strip=True)
        ):
            # AMS wraps the same note number both inside and outside its link.
            style = None
        block = _BLOCKS.get(name)
        if (
            name == "p"
            and isinstance(item, Tag)
            and item.select_one(":scope > content:only-child > p")
            and item.css.match("#supplementary_data_contents li > p")
            and not any(s.strip() for s in item.find_all(string=True, recursive=False))
        ):
            # The outer Annual Reviews wrapper contains a complete block list.
            # Its child paragraphs each retain their own boundary.
            block = None
        if (
            name in {"title", "p"}
            and isinstance(node, Element)
            and _name(node) == "caption"
        ):
            # Empty title or p elements in PLOS captions carry no paragraph.
            if not len(item) and not (item.text or "").strip():
                continue
            block = "p"
        if (
            name == "label"
            and _name(node) in {"fn", "table-footnote"}
            and isinstance(item, Element)
            and "".join(item.itertext()).strip()
        ):
            block = "p"
        if name == "dl" and (
            rendered
            or {"html-bullet", "html-simple", "html-order", "html-disc"}.intersection(
                classes
            )
        ):
            labels = (
                item.find_all("dt", recursive=False) if isinstance(item, Tag) else []
            )
            # In a rendered cell a dl carries the explicitly labelled items of
            # an unordered list. Even a numeric dt is part of the item label.
            if rendered and isinstance(item, Tag) and item.find_parent(["td", "th"]):
                block = "ul"
            else:
                block = (
                    "ol"
                    if labels
                    and all(
                        re.fullmatch(r"\(?\d+\)?[.)]?", n.get_text(strip=True))
                        for n in labels
                    )
                    else "ul"
                )
        if name == "list":
            block = "ol" if _attr(item, "list-type") in {"order", "ordered"} else "ul"
        if name in {"pre", "preformat"}:
            block = "pre"
        if (
            isinstance(item, Tag)
            and name == "div"
            and set(classes)
            & {"c-article-equation__content", "c-article-equation__number"}
            and "c-article-equation" in item.parent.get("class", ())
            and item.find_parent("li")
            and not item.find("p")
        ):
            block = "p"
        if (
            name == "div"
            and isinstance(item, Tag)
            and item.find_parent(class_="list-content")
            and (
                "para" in classes
                or re.fullmatch(r"(?:p|para|spara|spar)\d+", item.get("id", ""))
            )
            and not item.find(["p", "div", "section", "table", "figure"])
        ):
            block = "p"
        if (
            name == "div"
            and "html-p" in classes
            and not (
                isinstance(item, Tag)
                and item.select_one(
                    ":scope > :is(dl.html-bullet,dl.html-simple,dl.html-order,dl.html-disc,ul.html-order):only-child"
                )
                and not any(
                    str(v).strip() for v in item.find_all(string=True, recursive=False)
                )
            )
        ):
            block = "p"
        if (
            isinstance(item, Tag)
            and name == "div"
            and item.parent
            and "html-disp-formula-info" in item.parent.get("class", ())
        ):
            if (
                {"l", "html-formula-number"}.intersection(classes)
                and not item.get_text(strip=True)
                and not item.find(["math", "a", "img"])
            ):
                continue
            if (
                {"l", "html-formula-number"}.intersection(classes)
                or "f" in classes
                and not item.find(is_source_display)
            ):
                block = "p"
        if (
            name == "span"
            and "label" in classes
            and isinstance(item, Tag)
            and item.css.match(".formula-wrap > .label")
            and item.get_text(strip=True)
        ):
            block = "p"
        marker = style or block
        if (
            isinstance(item, Tag)
            and item.name == "span"
            and "ltx_text" in classes
            and style in _FONT_RESET
            and item.find(class_=_FONT_RESET[style])
        ):
            yield from source_events(
                item, source_url, targets=targets, inherited_font=style
            )
            continue
        arg = _list_marker(item) if block == "li" else ""
        if (
            isinstance(item, Tag)
            and _name(node) == "dl"
            and (
                rendered
                or {
                    "html-bullet",
                    "html-simple",
                    "html-order",
                    "html-disc",
                }.intersection((_attr(node, "class") or "").split())
            )
        ):
            if (
                name == "dt"
                and (pair := item.find_next_sibling())
                and pair.name == "dd"
            ):
                continue
            if (
                name == "dd"
                and (label := item.find_previous_sibling())
                and label.name == "dt"
            ):
                marker, arg = "li", label.get_text(strip=True)
        if name in {
            "a",
            "button",
            "ext-link",
            "inline-supplementary-material",
            "inter-ref",
            "uri",
            "email",
            "xref",
            "cross-ref",
            "cross-refs",
        } or (name == "link" and isinstance(item, Element)):
            if (
                isinstance(item, Tag)
                and not rendered
                and (popup := _popup(item, targets, source_url))
            ):
                yield "a", popup
                yield from source_events(item, source_url, targets=targets, omit=omit)
                yield "/a", ""
                continue
            if target := _target(item, source_url):
                marker, arg = "a", unquote(target) if rendered else target
                if (
                    name == "xref"
                    and targets
                    and targets.doi.startswith("10.1371/")
                    and _attr(item, "ref-type") == "bibr"
                    and target[1:] in targets.labels
                ):
                    yield "a", (target, targets.doi)
                    yield from source_events(item, source_url, targets=targets)
                    yield "/a", ""
                    continue
        if isinstance(item, Tag):
            if name in {"h1", "h2", "h3", "h4", "h5", "h6"} and item.find_parent("li"):
                marker = "p"
            if (
                marker in {"em", "strong", "sup", "sub"}
                and not item.get_text(strip=True)
                and not item.find(["img", "math"])
            ):
                marker = ""
        if marker:
            yield marker, arg
        yield from source_events(
            item, source_url, rendered=rendered, targets=targets, omit=omit, slots=slots
        )
        if marker:
            yield "/" + marker, ""
        if (
            "u-mr-8" in classes
            and isinstance(item, Tag)
            and item.css.match("figcaption .figure__caption > span")
            and item.find_next_sibling("span")
        ):
            yield "text", " "
    if active:
        yield "/" + inherited_font, ""


def model_events(
    items: Iterable[Inline | Segment],
    *,
    rendered: bool = False,
    retain_links: bool = False,
) -> Iterator[Event]:
    """Read the actual model in order. Object contents are checked at their definition."""
    for item in items:
        if isinstance(item, Text):
            if item.source.role == "formula":
                if rendered:
                    # A line feed within a flattened glyph run is a character,
                    # not a separate source break element.
                    yield "text", item.value
                    continue
                if item.value.startswith("[Formula unavailable"):
                    yield "math", item
                    continue
            for index, part in enumerate(item.value.split("\n")):
                if index:
                    yield "br", ""
                if part:
                    yield "text", part
        elif isinstance(item, MathInline):
            yield "math", item
        elif isinstance(item, Styled):
            tag = "u" if item.style == "double_underline" else item.style
            css = (
                "text-decoration-style:double"
                if item.style == "double_underline"
                else ""
            )
            if isinstance(item, ColoredText):
                css = ("background-color:" if tag == "mark" else "color:") + item.color
            yield tag, css
            if item.style == "code" and all(
                isinstance(t, Text) and t.source.role != "br" for t in item.children
            ):
                yield (
                    "text",
                    "".join(t.value for t in item.children if isinstance(t, Text)),
                )
            else:
                yield from model_events(
                    item.children, rendered=rendered, retain_links=retain_links
                )
            yield "/" + tag, ""
        elif isinstance(item, Link):
            if item.source.role == "anchor" and not item.children:
                if rendered:
                    yield "anchor", item.destination.removeprefix("#")
                continue
            if rendered and not item.children:
                continue
            value = unquote(item.destination) if rendered else item.destination
            opening = bool(value or (not rendered and item.target_ids))
            if opening:
                yield (
                    "a",
                    item
                    if retain_links or (item.target_ids and not rendered)
                    else value,
                )
            yield from model_events(
                item.children, rendered=rendered, retain_links=retain_links
            )
            if opening:
                yield "/a", ""
        elif isinstance(item, ObjectEmbed):
            key = {"formula": "math", "table_body": "table"}.get(item.role, item.role)
            yield key, item
        elif isinstance(item, Paragraph):
            standalone = item.source.role not in {"table_cell_text", "list_item_text"}
            if standalone:
                yield "p", ""
            yield from model_events(
                item.content, rendered=rendered, retain_links=retain_links
            )
            if standalone:
                yield "/p", ""
        elif isinstance(item, CodeBlock):
            yield "pre", ""
            yield "code", ""
            yield "text", item.text
            yield "/code", ""
            yield "/pre", ""
        elif isinstance(item, ListBlock):
            yield from list_events(
                item,
                lambda children: model_events(
                    children, rendered=rendered, retain_links=retain_links
                ),
            )


def list_events(block: ListBlock, child_events) -> Iterator[Event]:
    tag = "ol" if block.ordered else "ul"
    yield tag, ""
    for index, children in enumerate(block.items):
        label = block.explicit_markers[index] if block.explicit_markers else None
        yield "li", label or ""
        yield from child_events(children)
        yield "/li", ""
    yield "/" + tag, ""


def source_link_destination(url: str) -> str:
    """Inspect resolver paths separately from visible labels and other URLs."""
    outer = urlsplit(url)
    hosts = {"doi.org", "dx.doi.org"}
    if outer.hostname not in hosts:
        return url
    original_path = outer.path
    while outer.path.endswith("%20"):
        outer = outer._replace(path=outer.path[:-3])
    nested = urlsplit(outer.path.removeprefix("/"))
    if nested.scheme == "doi" or nested.hostname in hosts:
        identifier = nested.path.lstrip("/")
        if re.match(r"10\.\d{4,9}/", identifier):
            return outer._replace(
                scheme="https", netloc="doi.org", path="/" + identifier
            ).geturl()
    # geturl() drops an empty fragment delimiter, including the trailing
    # hash printed in some SICI references. Preserve an unmodified link.
    return url if outer.path == original_path else outer.geturl()


def attachment_origin(
    item: Link | ObjectEmbed, registry: ObjectRegistry | None
) -> tuple[str, Representation] | None:
    """Resolve the original control, independent of the link role used to render it."""
    if registry is None:
        return None
    key = item.object_id if isinstance(item, ObjectEmbed) else item.target_object_id
    obj = registry.objects.get(key or "")
    if obj is None:
        return None
    rep = next(
        (r for r in obj.representations if r.selected and r.role == "attachment_file"),
        None,
    )
    if rep is None:
        return None
    if isinstance(item, ObjectEmbed) and item.role == "attachment":
        return "definition", rep
    for origin in obj.origins:
        if (origin.source.resource_id, origin.source.node_path) == (
            item.source.resource_id,
            item.source.node_path,
        ) and origin.role in {"definition", "reference"}:
            return origin.role, rep
    if isinstance(item, Link) and item.target_ids:
        address = urlsplit(urljoin(registry.source_url, item.destination))
        if address[:4] == urlsplit(registry.source_url)[:4]:
            aliases = set(item.target_ids)
            owners = {
                obj.object_id
                for obj in registry.objects.values()
                if any(key.lstrip("#") in aliases for key in obj.reference_targets)
            }
            if owners == {item.target_object_id}:
                return "reference", rep
    return None


def attachment_url(
    registry: ObjectRegistry, rep: Representation, target_path: Path | None
) -> str:
    file = registry.media_files.get(rep.media_id or "")
    if file:
        return (
            Path(os.path.relpath(file.path, target_path.parent)).as_posix()
            if target_path
            else Path(file.path).as_posix()
        )
    return unquote(
        rep.source_locator.get("url")
        or rep.source_locator.get("source_url")
        or rep.source_locator.get("source_href")
        or ""
    )


def table_vector_label(
    registry: ObjectRegistry, item: ObjectEmbed
) -> tuple[str, str] | None:
    """Unfiled table vectors expose their foreground text and source background."""
    obj = registry.objects.get(item.object_id)
    if obj and obj.kind == "table_graphic" and obj.source_alt:
        for rep in obj.representations:
            if rep.role != "image" or not rep.selected:
                continue
            color = rep.source_locator.get("background_color")
            if (
                color
                and rep.media_id not in registry.media_files
                and rep.source_locator.get("url", "").startswith(
                    "data:image/svg+xml;base64,"
                )
            ):
                return color, obj.source_alt
    return None


def rendered_events(
    items: Iterable[Inline | Segment],
    registry: ObjectRegistry | None = None,
    target_path: Path | None = None,
    anchors: set[str] | None = None,
) -> Iterator[Event]:
    """Use original link labels even if their destination is a downloaded file."""
    omitted_link = False
    for kind, item in model_events(items, rendered=True, retain_links=True):
        if (
            registry
            and kind == "image"
            and isinstance(item, ObjectEmbed)
            and (label := table_vector_label(registry, item))
        ):
            yield "span", "background-color:" + label[0]
            yield "text", label[1]
            yield "/span", ""
            continue
        if kind == "table" and registry and item.source.role == "table_title":
            owner = registry.objects.get(item.object_id)
            if owner:
                yield from rendered_events(
                    owner.rich_title, registry, target_path, anchors
                )
                continue
        if kind == "/a" and omitted_link:
            omitted_link = False
            continue
        if (
            kind in {"attachment", "a"}
            and registry
            and (binding := attachment_origin(item, registry))
        ):
            rep = binding[1]
            url = attachment_url(registry, rep, target_path)
            yield "a", url
            if kind == "attachment":
                obj = registry.objects[item.object_id]
                yield "text", obj.label or "Supplementary material"
                yield "/a", ""
            continue
        if kind == "a":
            item = unquote(source_link_destination(item.destination))
            if (
                anchors is not None
                and item.startswith("#elsevier-")
                and item[1:] not in anchors
            ):
                omitted_link = True
                continue
        yield ("image" if kind == "figure" else kind), item


_READER = MarkdownIt()
_MARKDOWN_INLINE = re.compile(
    r"(?P<escape>\\[\\`*_$|{}\[\]<>])"
    r"|(?P<math>(?P<dollars>\$+)(?!\$).*?(?<![\\$])(?P=dollars)(?!\$))"
    r'|<a id="(?P<anchor>[^"<>]+)"></a>'
    r'|<a href="(?P<href>[^"<>]+)">|</a>'
    r'|<(?P<mark>u|span|mark) style="(?P<css>(?:background-)?color:#[0-9a-fA-F]{6}|text-decoration-style:double)">'
    r"|(?P<tag></?(?:sup|sub|strong|em|code|br|u|span|mark)\s*/?>)"
    r"|(?P<link>!?\[)"
    r"|(?P<star>\*+)"
    r"|(?P<code>(?P<tick>`+)(?!`).*?(?<!`)(?P=tick)(?!`))",
    flags=re.DOTALL,
)


def markdown_characters(text: str) -> str:
    """Markdown requires the whole character reference, including the semicolon."""
    return re.sub(
        r"&(#(?:[xX][0-9a-fA-F]{1,6}|[0-9]{1,7});|[a-zA-Z][a-zA-Z0-9]+;)",
        lambda m: unescape(m[0]) if m[1].startswith("#") else html5.get(m[1], m[0]),
        text,
    )


def markdown_events(
    text: str,
    *,
    pipe: bool = False,
    formula_spans: list[tuple[int, int]] | None = None,
    offset_base: int = 0,
) -> Iterator[Event]:
    """Read inline facts in a delivered Markdown fragment, excluding block structure."""
    offset = 0
    marks: list[int] = []
    delimiters = StateInline(text, _READER, {}, []) if "*" in text else None
    while match := _MARKDOWN_INLINE.search(text, offset):
        if offset < match.start():
            yield "text", markdown_characters(text[offset : match.start()])
        offset = match.end()
        value = match[0]
        if match["escape"]:
            yield "text", value[1:]
        elif match["anchor"]:
            yield "anchor", unescape(match["anchor"])
        elif match["href"]:
            yield "a", unquote(unescape(match["href"]))
        elif value == "</a>":
            yield "/a", ""
        elif match["mark"]:
            yield match["mark"], match["css"]
        elif match["tag"]:
            yield value[1:-1].strip().rstrip("/").strip(), ""
        elif match["math"]:
            if formula_spans is not None:
                formula_spans.append(
                    (offset_base + match.start(), offset_base + match.end())
                )
            width = len(match["dollars"])
            value = value[width:-width]
            if pipe:
                value = value.replace(r"\|", "|")
            if width > 1 and value.startswith("\n") and value.endswith("\n"):
                yield "math_display", value[1:-1]
            else:
                # A literal edge dollar requires a space on both sides of
                # the payload to keep it separate from the outer fence.
                if (
                    width > 1
                    and value.startswith(" ")
                    and value.endswith(" ")
                    and (value.startswith(" $") or value.endswith("$ "))
                ):
                    value = value[1:-1]
                yield "math", value
        elif match["link"]:
            end = _find_balanced_markdown_delimiter(text, offset - 1, "[", "]")
            if end < 0 or not text.startswith("(", end + 1):
                yield "text", value
                continue
            close = _find_balanced_markdown_delimiter(text, end + 1, "(", ")")
            if close < 0:
                yield "text", value
                continue
            href, _ = _split_markdown_image_destination(text[end + 2 : close])
            url = unquote(markdown_characters(href))
            if value == "![":
                yield "image", url
            else:
                yield "a", url
                yield from markdown_events(
                    text[offset:end],
                    pipe=pipe,
                    formula_spans=formula_spans,
                    offset_base=offset_base + offset,
                )
                yield "/a", ""
            offset = close + 1
        elif match["code"]:
            width = len(match["tick"])
            body = value[width:-width]
            if body.startswith(" ") and body.endswith(" ") and body.strip(" "):
                body = body[1:-1]
            yield "code", ""
            yield "text", body.replace(r"\|", "|") if pipe else body
            yield "/code", ""
        else:
            # Use CommonMark flanking rules. Literal stars such as those in
            # 12**:**30 must not satisfy a source emphasis requirement.
            assert delimiters is not None
            run = delimiters.scanDelims(match.start(), True)
            if not (run.can_open or (marks and run.can_close)):
                yield "text", value
                continue
            count = len(value)
            if (
                count == 3
                and not marks
                and re.match(r"[^*]+\*{3}(?!\*)", text[offset:])
            ):
                # CommonMark pairs the two inner stars first in ***value***.
                marks.extend((1, 2))
                yield "em", ""
                yield "strong", ""
                continue
            while count:
                if marks and run.can_close and count >= marks[-1]:
                    size = marks.pop()
                    yield "/strong" if size == 2 else "/em", ""
                else:
                    size = min(2, count)
                    marks.append(size)
                    yield "strong" if size == 2 else "em", ""
                count -= size
    if offset < len(text):
        yield "text", markdown_characters(text[offset:])


def normalized(
    events: Iterable[Event], *, rendered: bool = False, preserve_spaces: bool = False
) -> tuple[Event, ...]:
    """Normalize source layout only where whitespace is not itself charged."""
    tokens: list[Event] = []
    for key, value in events:
        if key == "text" and tokens and tokens[-1][0] == "text":
            value = tokens.pop()[1] + value
        tokens.append((key, value))
    exact = False
    result = []
    for index, (key, value) in enumerate(tokens):
        if key in {"code", "/code"}:
            exact = key == "code"
        if key == "text" and not exact:
            left = tokens[index - 1][0] if index else ""
            right = tokens[index + 1][0] if index + 1 < len(tokens) else ""
            if not preserve_spaces:
                value = re.sub(r"\s+", " ", value)
                if not rendered or left in {"", "br", "p", "li"}:
                    value = value.lstrip()
                if not rendered or right in {"", "br", "/p", "/li"}:
                    value = value.rstrip()
            # A separator between two adjacent math delimiters prevents
            # their being mistaken for the start of a display equation.
            if not value or (
                value == " "
                and left == right == "math"
                and not isinstance(tokens[index - 1][1], ObjectEmbed)
                and not isinstance(tokens[index + 1][1], ObjectEmbed)
            ):
                continue
        result.append((key, value))
    if (
        result
        and result[0][0] == "p"
        and result[-1][0] == "/p"
        and result.count(("p", "")) == 1
    ):
        result = result[1:-1]
    return tuple(result)


def _script_spacing(expected: tuple[Event, ...], actual: tuple[Event, ...]):
    """A compact science or author script can close a gap, never add one."""
    position = 0
    for i, (key, value) in enumerate(expected):
        if (
            key == "text"
            and value.endswith(" ")
            and i + 2 < len(expected)
            and expected[i + 1][0] in {"sup", "sub"}
            and expected[i + 2][0] == "text"
            and not re.search(r"\s", expected[i + 2][1])
            and position < len(actual)
        ):
            if value == " " and actual[position] == expected[i + 1]:
                continue
            if actual[position] == ("text", value[:-1]):
                value = value[:-1]
        yield key, value
        position += 1


def inside_source(source: SourceRef, items: Iterable[Inline | Segment]) -> bool:
    """Every fragment must belong to the specified original element or its subtree."""
    prefix = source.node_path + "/"
    return all(
        item.source.resource_id == source.resource_id
        and (
            item.source.node_path == source.node_path
            or item.source.node_path.startswith(prefix)
        )
        for item in walk_content(items)
    )


def check_content(
    checks: Checks,
    source: str,
    target: str,
    expected: Iterable[Event],
    actual: Iterable[Event],
    *,
    rendered: bool = False,
    cell: bool = False,
    source_url: str = "",
    preserve_spaces: bool = False,
) -> None:
    """Compare source to IR, or checked IR to independently scanned bytes."""
    before = normalized(expected, rendered=rendered, preserve_spaces=preserve_spaces)
    after = normalized(actual, rendered=rendered, preserve_spaces=preserve_spaces)
    if rendered:
        before = tuple(_script_spacing(before, after))
    boundaries = {"p", "/p", "ul", "ol", "li", "/li", "dt", "dd", "br", "pre", "table"}
    checks.check(
        "G4",
        [(i, k) for i, (k, _) in enumerate(before) if k in boundaries]
        == [(i, k) for i, (k, _) in enumerate(after) if k in boundaries],
        "cell_boundary_lost" if cell else "block_boundary_lost",
        source,
        target,
    )
    same = True
    access_label = ""
    for (kind, left), (other, right) in zip_longest(
        before, after, fillvalue=("", None)
    ):
        if kind == "a" or other == "a":
            if isinstance(left, _Popup):
                bound = (
                    kind == other
                    and isinstance(right, Link)
                    and left.matches(right, source_url)
                )
                checks.check("G4", bound, "reference_target_mismatch", source, target)
                same &= bound
                continue
            if isinstance(right, Link):
                value = unquote(right.destination) if rendered else right.destination
                right = (
                    "#" + " ".join(right.target_ids)
                    if not value
                    or len(right.target_ids) > 1
                    or value.startswith("#elsevier-")
                    else value
                )
            bound = kind == other and left == right
            if kind == other and isinstance(left, str) and isinstance(right, str):
                if not rendered and has_private_text(left):
                    bound = security_edit_matches(left, right)
                elif not bound and not rendered:
                    bound = unquote(left) == unquote(right)
            if kind == other and isinstance(left, tuple) and isinstance(right, str):
                rid, doi = left
                value = unquote(right)
                bound = value == rid or _publisher_ref(value, doi, rid[1:])
            if (
                not bound
                and kind == other
                and not rendered
                and source_url
                and isinstance(left, str)
                and left.startswith("#")
                and isinstance(right, str)
            ):
                bound = unquote(urljoin(source_url, left)) == unquote(right)
            checks.check("G4", bound, "reference_target_mismatch", source, target)
            same &= bound
        elif kind == "contact":
            # Compare the existing model label in its original wire format.
            # The URI itself is checked separately by the surrounding link.
            same &= (
                other == "text"
                and isinstance(right, str)
                and isinstance(left, bytes)
                and bytes(b ^ left[0] for b in right.encode()) == left[1:]
            )
        elif kind == "citation":
            bound = (
                other == "text"
                and isinstance(left, str)
                and isinstance(right, str)
                and _citation_label(left, right)
            )
            checks.check("G4", bound, "reference_target_mismatch", source, target)
            same &= bound
        elif kind == "object_label":
            observed = (
                right.split(", ") if other == "text" and isinstance(right, str) else []
            )
            bound = (
                isinstance(left, tuple)
                and len(observed) == len(left)
                and all(
                    bool(raw)
                    and shown in (raw, re.sub(r"^(?:Figure|Fig\.?|Table)\s+", "", raw))
                    for raw, shown in zip(left, observed, strict=True)
                )
            )
            checks.check("G4", bound, "reference_target_mismatch", source, target)
            same &= bound
        elif kind == "math" and not rendered:
            match = right if other == "math" else None
            same &= check_formula(checks, left, match, source=source, target=target)
            if (
                cell
                and isinstance(match, MathInline)
                and isinstance(left, (Tag, Element))
                and _name(left) != "script"
            ):
                display = (
                    _name(left) in {"disp-formula", "formula", "display-equation"}
                    or left.get("display") == "block"
                    or isinstance(left, Tag)
                    and bool(
                        {"display-formula", "disp-formula", "display-eqn"}.intersection(
                            left.get("class", ())
                        )
                    )
                )
                checks.check(
                    "G2",
                    match.display == display,
                    "inline_semantics_lost",
                    source,
                    target,
                )
                same &= match.display == display
        elif kind == "math" and isinstance(left, MathInline):
            # Outer delimiter padding is inert in inline TeX. A trailing
            # backslash-space, however, is a TeX command and must survive.
            value = left.latex
            if not left.display and not value.rstrip().endswith("\\"):
                value = value.strip()
            same &= other == (
                "math_display" if left.display and not cell else "math"
            ) and right in (left.latex, value)
        elif rendered and isinstance(left, ObjectEmbed):
            # G3/G5 binds the target of this individual occurrence to the object.
            same &= (
                (other == "image" and bool(right)) if kind == "math" else other == kind
            )
        elif kind in {"image", "table"} and not rendered:
            same &= kind == other and isinstance(right, ObjectEmbed)
        elif (
            not rendered
            and kind == other == "text"
            and isinstance(left, str)
            and isinstance(right, str)
        ):
            if access_label or has_private_text(left):
                same &= security_edit_matches(
                    access_label + left, access_label + right, presentation=True
                )
            else:
                same &= left == right
            # Emphasis may separate the credential label and its value. The
            # label, formatting and surrounding scientific words still matter.
            cue = (
                _ACCESS_LABEL.search(left)
                if left.endswith((":", "Bearer", "bearer"))
                else None
            )
            access_label = cue[0] + " " if cue and left == right else ""
        else:
            same &= kind == other and left == right
    checks.check("G2", same, "inline_semantics_lost", source, target)
    if not same:
        if cell:
            checks.issue("G4", "table_column_mapping_unresolved", source, target)
        if rendered:
            checks.issue("G5", "artifact_semantics_mismatch", source, target)


def check_abstract(
    checks: Checks,
    value: str | None,
    fields: Iterable[tuple[str, tuple[Inline, ...]]],
    *,
    registry: ObjectRegistry | None = None,
) -> None:
    """Read the metadata field against one source version, in source block order."""
    target = "metadata.abstract"
    parts = iter(value.split("\n\n") if value else ())
    for source, contents in fields:
        # Metadata excludes images. Displayed math and link text remain obligatory.
        expected = [
            (kind, item)
            for kind, item in rendered_events(contents, registry)
            if not (isinstance(item, ObjectEmbed) and kind in {"image", "math"})
        ]
        if not normalized(expected, rendered=True):
            continue
        observed = next(parts, "")
        unit = Checks()
        check_content(
            unit, source, target, expected, markdown_events(observed), rendered=True
        )
        checks.check("G2", not unit.issues, "metadata_mismatch", source, target)
        for code in unit.codes("G4"):
            checks.issue("G4", code, source, target)
    checks.check(
        "G2", next(parts, None) is None, "metadata_mismatch", "primary", target
    )

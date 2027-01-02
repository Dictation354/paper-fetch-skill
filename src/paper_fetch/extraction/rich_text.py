"""Read mixed source content directly into the document's immutable segments."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import replace
from typing import Literal, NamedTuple, TypeAlias
from urllib.parse import urljoin, urlsplit
from xml.etree.ElementTree import Element

from bs4 import Comment, NavigableString, Tag

from ..models.segments import (
    CodeBlock,
    CodeColor,
    ColoredCodeBlock,
    ColoredText,
    Inline,
    Link,
    ListBlock,
    MathInline,
    Paragraph,
    Segment,
    SourceRef,
    Styled,
    Text,
    walk_content,
)
from .html.formula_rules import (
    formula_image_url_from_node,
    is_display_formula_node,
    is_formula_container,
    is_formula_script_node,
    mathml_element_from_html_node,
)
from .html.html_tags import HTML_DROP_TAGS
from .html.semantics import HTML_BLOCK_TAGS
from .markdown_render.formulas import html_formula_selection, is_mathjax_tex_node
from .source_ledger import child_elements, current_sources, local_name
from .xml_formulas import (
    XLINK_HREF,
    labelled_formula_rows,
    read_xml_formula,
)

Node: TypeAlias = Tag | Element
XmlBlock: TypeAlias = Callable[[Element, list[Segment]], None]


class AfterProse(NamedTuple):
    """Emit an anchored block after its text run, before the next block."""

    emit: XmlBlock


XmlBlocks: TypeAlias = Mapping[str, XmlBlock | AfterProse]
Boundary: TypeAlias = Callable[
    [Tag, list[Segment], Literal["enter", "leave", "heading"]], None
]
_STYLE = {
    "i": "em",
    "em": "em",
    "italic": "em",
    "jp-italic": "em",
    "html-italic": "em",
    "b": "strong",
    "strong": "strong",
    "bold": "strong",
    "jp-bold": "strong",
    "html-bold": "strong",
    "sup": "sup",
    "superscript": "sup",
    "jp-sup": "sup",
    "sub": "sub",
    "subscript": "sub",
    "inf": "sub",
    "jp-sub": "sub",
    "code": "code",
    "monospace": "code",
}
_PARAGRAPHS = {"p", "para", "simple-para"}
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_BLOCKS = (
    HTML_BLOCK_TAGS
    | _PARAGRAPHS
    | _HEADINGS
    | {
        "title",
        "fn",
        "note-para",
        "caption",
        "legend",
        "table-wrap-foot",
        "table-footnote",
        "table-wrap",
        "figure",
        "list",
        "list-item",
        "display",
        "sections",
        "abstract-sec",
        "bibliography-sec",
        "disp-formula",
        "display-equation",
        "preformat",
        "verse-group",
        "verse-line",
        "boxed-text",
        "sec",
        "itemized-list",
        "ordered-list",
        "def-list",
        "def-item",
        "def",
        "term",
        "disp-quote",
        "fig",
        "supplementary-material",
    }
)
_FORMULAS = {
    "tex-math",
    "math",
    "inline-formula",
    "inline-equation",
    "disp-formula",
    "display-equation",
    "formula",
    "inline-formula-group",
}
_LINKS = {
    "a",
    "xref",
    "cross-ref",
    "cross-refs",
    "ext-link",
    "inline-supplementary-material",
    "inter-ref",
    "uri",
    "email",
    "link",
}


_XML_ELEMENTS = _BLOCKS | _LINKS | _FORMULAS | _STYLE.keys()


def attr(node: Node, key: str) -> str:
    value = node.get(key)
    return " ".join(value) if isinstance(value, list) else str(value or "")


def source_ref(node: Node, role: str, resource_id: str = "primary") -> SourceRef:
    if isinstance(node, Tag):
        path = attr(node, "data-paper-fetch-path")
        if not path:
            chain = []
            current: Tag | None = node
            while current and current.name != "[document]":
                chain.append(
                    f"/{current.name}[{1 + len(current.find_previous_siblings(current.name))}]"
                )
                current = current.parent
            path = "".join(reversed(chain))
    else:
        inputs = current_sources.get()
        path = inputs.xml_paths.get(node, "") if inputs else ""
        if not path:
            path = f"/{local_name(node)}[1]"
    return SourceRef(resource_id, path, role)


def mixed_children(
    node: Node, source: SourceRef
) -> Iterator[tuple[Node | str, SourceRef]]:
    """Use original sibling ordinals, even for discarded wrappers and XML tails."""
    elements = child_elements(node, source.node_path, marked=True)
    text_index = 0
    if isinstance(node, Element) and node.text:
        yield node.text, replace(source, role="text")
    children = node.children if isinstance(node, Tag) else node
    for index, child in enumerate(children):
        if isinstance(child, Comment):
            continue
        if isinstance(child, NavigableString):
            yield str(child), replace(source, role="text", ordinal=text_index)
            text_index += 1
            continue
        if not (name := local_name(child)):
            if child.tail:
                yield child.tail, replace(source, role="tail", ordinal=text_index)
                text_index += 1
            continue
        path, _ = next(elements)
        if isinstance(child, Element) and (inputs := current_sources.get()):
            path = inputs.xml_paths.get(child, path)
        # One XML field can supply several inlines, e.g. a space-separated
        # list of bibliography ids. They share its original source location.
        projected = isinstance(child, Element) and path == source.node_path
        position = SourceRef(source.resource_id, path, name, index if projected else 0)
        yield child, position
        if isinstance(child, Element) and child.tail:
            # Some publisher URLs wrap out of the link into its immediate tail.
            suffix = _url_suffix(child)
            tail = child.tail.lstrip()[len(suffix) :] if suffix else child.tail
            if tail:
                # Ordinal zero identifies the original XML element's own
                # tail. Separators between projected children need distinct refs.
                yield (
                    tail,
                    replace(
                        position, role="tail", ordinal=index + 1 if projected else 0
                    ),
                )


def _url_suffix(node: Element) -> str:
    if local_name(node) != "ext-link" or not node.tail:
        return ""
    label = "".join(node.itertext()).strip()
    href = attr(node, XLINK_HREF) or attr(node, "href")
    if label.startswith(("https://", "http://")) and href.startswith(label):
        suffix = href[len(label) :]
        if node.tail.lstrip().startswith(suffix):
            return suffix
    return ""


def _text(node: Node) -> str:
    return (
        node.get_text("", strip=False)
        if isinstance(node, Tag)
        else "".join(node.itertext())
    )


def _code_block(node: Node, position: SourceRef, language: str | None) -> CodeBlock:
    source = replace(position, role="code")
    text = _text(node)
    if isinstance(node, Tag) and node.select_one(
        ":scope > span[data-paper-fetch-color]"
    ):
        colors = []
        cursor = 0
        for part, ref in mixed_children(node, source):
            end = cursor + len(part if isinstance(part, str) else _text(part))
            if (
                end > cursor
                and isinstance(part, Tag)
                and part.name == "span"
                and (color := attr(part, "data-paper-fetch-color"))
            ):
                colors.append(CodeColor(ref, cursor, end, color))
            cursor = end
        if colors:
            return ColoredCodeBlock(source, text, language, colors=tuple(colors))
    return CodeBlock(source, text, language)


def _trim(items: list[Inline]) -> tuple[Inline, ...]:
    for idx, strip in ((0, str.lstrip), (-1, str.rstrip)):
        while items and isinstance(item := items[idx], Text):
            if value := strip(item.value, " "):
                items[idx] = replace(item, value=value)
                break
            items.pop(idx)
    return tuple(items)


def _destination(node: Node, base: str) -> tuple[str, tuple[str, ...]]:
    href = (
        attr(node, "href") or attr(node, XLINK_HREF) or attr(node, "xlink:href")
    ).strip()
    rid = attr(node, "rid") or attr(node, "refid")
    if attr(node, "data-label") in {"reference", "footnote", "equation"}:
        rid = attr(node, "data-rid") or rid
    if href == "#" or href.lower().startswith("javascript:"):
        href = ""
    if isinstance(node, Tag) and (
        not href or urlsplit(urljoin(base, href))[:3] == urlsplit(base)[:3]
    ):
        rid = (
            attr(node, "data-xml-rid")
            or attr(node, "data-modal-source-id")
            or attr(node, "ref-data-modal-source-id")
            or attr(node, "reveal-id")
            or (attr(node, "data-open") if not attr(node, "data-target") else "")
            or rid
        )
    if rid:
        ids = tuple(rid.split())
        if (
            isinstance(node, Element)
            and len(ids) == 1
            and attr(node, "ref-type") == "table-fn"
            and not href
        ):
            return urljoin(base, "#" + ids[0]), ids
        if (
            isinstance(node, Element)
            and len(ids) == 1
            and local_name(node) == "cross-ref"
            and (sources := current_sources.get())
            and sources.xml_cross_ref_prefix
        ):
            return sources.xml_cross_ref_prefix + ids[0], ids
        return (urljoin(base, href) if href else ""), ids
    if href.startswith("info:doi/"):
        href = "https://doi.org/" + href.removeprefix("info:doi/")
    if not href or urlsplit(href).scheme.lower() not in {
        "",
        "https",
        "http",
        "mailto",
        "ftp",
        "doi",
    }:
        return "", ()
    if href.startswith("#"):
        return href, (attr(node, "data-paper-fetch-target-id") or href[1:],)
    target = urljoin(base, href)
    parts = urlsplit(target)
    ids = (
        (parts.fragment,) if parts.fragment and parts[:3] == urlsplit(base)[:3] else ()
    )
    return target, ids


def _image(
    node: Node, source: SourceRef, base: str, *, url: str = "", formula: bool = False
) -> Inline:
    url = url or next(
        (
            attr(node, k)
            for k in (
                "data-paper-fetch-inline-src",
                "data-full-src",
                "data-src",
                "data-lazy-src",
                "src",
                XLINK_HREF,
                "href",
                "data",
            )
            if attr(node, k)
        ),
        "",
    )
    alt = attr(node, "data-paper-fetch-inline-alt") or attr(node, "alt")
    embedded_svg = attr(
        node, "data-paper-fetch-embedded-svg"
    ) == "true" and url.startswith("data:image/svg+xml;base64,")
    if not url or (
        not embedded_svg and urlsplit(url).scheme.lower() not in {"", "https", "http"}
    ):
        return Text(source, alt)
    from .source_objects import declare_image

    return declare_image(node, source, urljoin(base, url), alt, formula=formula)


def _is_formula(node: Node) -> bool:
    if local_name(node) in _FORMULAS:
        return True
    return isinstance(node, Tag) and (
        is_formula_script_node(node)
        or is_mathjax_tex_node(node)
        or is_formula_container(node)
        or bool(
            {"core-math", "mathFormula", "NLM_disp-formula"}
            & set(node.get("class", ()))
        )
    )


def _math(node: Node, source: SourceRef, base: str) -> tuple[Inline, ...]:
    name = local_name(node)
    ref = replace(source, role="formula")
    if isinstance(node, Tag):
        display = is_display_formula_node(node)
        selected = html_formula_selection(node)
        latex = selected.final_latex if selected else ""
        if not latex and (element := mathml_element_from_html_node(node)) is not None:
            if name == "script" and element.get("display") == "block":
                display = True
            latex = read_xml_formula(element, display_mode=display).expression or ""
        image = formula_image_url_from_node(node) if not latex else ""
        label_node = node.select_one(
            ".equation-label, .inline-equation__label, .eqn-num, .eq-no, .label, label"
        )
        label = label_node.get_text(strip=True) if label_node else ""
        degraded = not latex or bool(selected and selected.degraded)
    else:
        display = (
            name in {"disp-formula", "display-equation", "formula"}
            or attr(node, "display") == "block"
        )
        result = read_xml_formula(node, display_mode=display, source_url=base)
        if result.status != "ok" and (inputs := current_sources.get()):
            inputs.formula_diagnostics.append((result.status, result.note))
        label = result.label or ""
        image = result.image_url or ""
        latex = result.expression or ""
        degraded = result.status != "ok"
    expressions: tuple[Inline, ...]
    if image:
        expressions = (_image(node, ref, base, url=image, formula=True),)
    elif latex.startswith("[Formula unavailable"):
        return (Text(ref, latex),)
    elif latex:
        oid = None
        if isinstance(node, Tag):
            pair = (
                node
                if node.has_attr("data-paper-fetch-alternate-path")
                else node.select_one("math[data-paper-fetch-alternate-path]")
            )
            if pair:
                from .source_objects import declare_formula_alternative

                alternate = SourceRef(
                    ref.resource_id,
                    attr(pair, "data-paper-fetch-alternate-path"),
                    "image",
                )
                target = attr(pair, "data-altimg")
                oid = declare_formula_alternative(
                    ref,
                    alternate,
                    urljoin(base, target) if target else None,
                    source_href=attr(pair, "data-paper-fetch-source-href"),
                    expression_path=attr(pair, "data-paper-fetch-expression-path"),
                )
        expressions = (
            MathInline(
                ref, latex, display=display, degraded=degraded, formula_object_id=oid
            ),
        )
    elif isinstance(node, Tag) and (
        node.find(["em", "i", "strong", "b", "sup", "sub", "br"])
        or node.find(attrs={"data-paper-fetch-markdown": "1"})
    ):
        # Some publisher expressions are typeset directly in HTML. Keep
        # their scripts, styles and line breaks at their original locations.
        expressions = _trim(
            [
                value
                for child, child_ref in mixed_children(node, ref)
                if child is not label_node
                and (isinstance(child, str) or not _skip(child))
                for value in _inline(child, child_ref, base)
            ]
        ) or (Text(ref, "[Formula unavailable]"),)
    else:
        if isinstance(node, Tag) and label_node:
            value = "".join(
                t for t in node.strings if label_node not in t.parents
            ).strip()
        else:
            value = _text(node).strip()
        expressions = (Text(ref, value or "[Formula unavailable]"),)
    if label:
        return *expressions, Text(
            replace(ref, role="formula_label"), (" " if not display else "\n\n") + label
        )
    return expressions


def _skip(node: Node) -> bool:
    if not isinstance(node, Tag):
        return False
    if node.name in HTML_DROP_TAGS:
        return not is_formula_script_node(node)
    classes = node.get("class", ())
    if "off-screen" in classes and node.find_parent(class_="ref-lnk"):
        return True
    return bool(
        node.name == "span"
        and node.get("aria-hidden") == "true"
        and node.get("style") == "display: none;"
        and node.get_text(strip=True) == "."
        and node.find_parent(class_="table-overflow")
    )


def _first_line(source: SourceRef, text: str) -> Text:
    """Keep the declared indentation while normalizing the prose after it."""
    tail = text.lstrip("\u2002\u2003\u200a")
    return Text(source, text[: len(text) - len(tail)] + re.sub(r"\s+", " ", tail))


def _inline(
    node: Node | str,
    source: SourceRef,
    base: str,
    skip_children: set[str] | None = None,
    *,
    in_code: bool = False,
) -> tuple[Inline, ...]:
    if isinstance(node, str):
        return (Text(source, node if in_code else re.sub(r"\s+", " ", node)),)
    name = local_name(node)
    if name == "a" and (anchor := attr(node, "data-paper-fetch-anchor")):
        return (Link(replace(source, role="anchor"), "#" + anchor, ()),)
    if name in {"br", "break", "line-break"}:
        return (Text(source, "\n"),)
    if name in {"hsp", "space"}:
        return (Text(source, " "),)
    if name in {"img", "graphic", "inline-graphic", "object"}:
        return (
            _image(
                node,
                source,
                base,
                formula=_is_formula(node),
            ),
        )
    if _is_formula(node):
        return _math(node, source, base)
    if name in {"code", "monospace"}:
        if not (node.find(True) if isinstance(node, Tag) else len(node)):
            return (Styled(source, "code", (Text(source, _text(node)),)),)
        in_code = True
    if name == "etal" and not _text(node).strip():
        return (
            Text(
                source,
                "et al"
                if isinstance(node, Element)
                and (node.tail or "").lstrip().startswith(".")
                else "et al.",
            ),
        )
    items: list[Inline] = []
    previous = ""
    for child, ref in mixed_children(node, source):
        if not isinstance(child, str) and _skip(child):
            continue
        if (
            not items
            and isinstance(child, str)
            and isinstance(node, Tag)
            and name == "span"
            and node.get("data-paper-fetch-indent") == "true"
        ):
            items.append(_first_line(ref, child))
            continue
        if isinstance(child, Element):
            field = local_name(child)
            if skip_children and field in skip_children:
                continue
            if previous in {"name", "string-name"} and field in {
                "name",
                "string-name",
                "etal",
            }:
                if (
                    items
                    and isinstance(items[-1], Text)
                    and not items[-1].value.strip()
                ):
                    # Keep the original space with its XML tail.
                    items.insert(-1, Text(ref, ","))
                else:
                    items.append(Text(ref, ", "))
            elif (
                name
                in {
                    "string-name",
                    "name",
                    "person-group",
                    "element-citation",
                    "institution-wrap",
                    "award-group",
                    "contract-sponsor",
                }
                and previous
                and items
                and not (isinstance(items[-1], Text) and items[-1].value.endswith(" "))
            ):
                items.append(Text(ref, " "))
            # In mixed citations the printed full stop can follow the entire
            # author group. Keep that tail and discard only XML indentation.
            if (
                name == "person-group"
                and field == "etal"
                and child is node[-1]
                and not _text(child).strip()
                and not (child.tail or "").strip()
                and (node.tail or "").startswith(".")
            ):
                items.append(Text(ref, "et al"))
                break
            previous = field
        elif isinstance(child, str) and child.strip():
            previous = ""
        child_items = _inline(child, ref, base, in_code=in_code)
        # Indentation and an explicit spacing element can describe the same gap.
        if (
            not in_code
            and items
            and isinstance(items[-1], Text)
            and items[-1].value.endswith(" ")
            and child_items
            and isinstance(head := child_items[0], Text)
            and head.value.startswith(" ")
        ):
            if len(head.value) > 1:
                items.append(replace(head, value=head.value[1:]))
            items.extend(child_items[1:])
        else:
            items.extend(child_items)
    if name in _LINKS:
        href, ids = _destination(node, base)
        if href or ids:
            # XML line indentation around nested labels is layout outside the
            # label, never a word gap inside the link.
            if not in_code and isinstance(node, Element) and len(node):
                if (
                    items
                    and isinstance(items[0], Text)
                    and items[0].value == " "
                    and "\n" in (node.text or "")
                ):
                    items.pop(0)
                if (
                    items
                    and isinstance(items[-1], Text)
                    and items[-1].value == " "
                    and "\n" in (node[-1].tail or "")
                ):
                    items.pop()
            if isinstance(node, Element) and (suffix := _url_suffix(node)):
                items.append(Text(replace(source, role="tail"), suffix))
            # Only generated cross-references depend on a rendered anchor.
            # An unmatched source fragment remains a link, even without a base.
            if href.startswith("#") and (
                attr(node, "data-paper-fetch-target-id")
                or (
                    isinstance(node, Element)
                    and name == "cross-ref"
                    and (sources := current_sources.get())
                    and sources.xml_cross_ref_prefix
                )
            ):
                source = replace(source, role="document_link")
            return (Link(source, href, tuple(items), target_ids=ids),)
    style = _STYLE.get(name)
    if name == "underline" and isinstance(node, Element):
        if (inputs := current_sources.get()) and node in inputs.xml_underlines:
            style = "u"
    if not style and (classes := attr(node, "class").split()):
        inputs = current_sources.get()
        rules = inputs.html_rules if inputs and isinstance(node, Tag) else None
        for token in classes:
            style = _STYLE.get(token) or (
                rules.inline_styles.get(token) if rules else None
            )
            if style:
                break
    if style and items and in_code:
        return (Styled(source, style, tuple(items)),)  # type: ignore[arg-type]
    if style and items:
        leading = isinstance(items[0], Text) and items[0].value.startswith(" ")
        trailing = isinstance(items[-1], Text) and items[-1].value.endswith(" ")
        content = _trim(items)
        pieces: list[Inline] = [Text(source, " ")] if leading else []
        if content:
            pieces.append(Styled(source, style, content))  # type: ignore[arg-type]
            if trailing:
                pieces.append(Text(source, " "))
        items = pieces
    if isinstance(node, Tag) and name == "span" and items:
        if background := attr(node, "data-paper-fetch-background-color"):
            return (ColoredText(source, "mark", tuple(items), background),)
        line = node.get("data-paper-fetch-underline")
        if color := attr(node, "data-paper-fetch-color"):
            return (
                ColoredText(
                    source, "u" if line == "true" else "span", tuple(items), color
                ),
            )
        if line in {"true", "double"}:
            return (
                Styled(
                    source, "u" if line == "true" else "double_underline", tuple(items)
                ),
            )
    return tuple(items)


def read_inline(
    node: Node,
    source: SourceRef | None = None,
    *,
    source_url: str = "",
    skip_children: set[str] | None = None,
) -> tuple[Inline, ...]:
    return _trim(
        list(
            _inline(
                node, source or source_ref(node, "inline"), source_url, skip_children
            )
        )
    )


def read_heading(node: Node, *, source_url: str = "") -> tuple[Inline, ...]:
    ref = source_ref(node, "heading")
    if isinstance(node, Tag) and node.has_attr("data-paper-fetch-generated-heading"):
        return (
            Text(replace(ref, role="generated_heading"), node.get_text(strip=True)),
        )
    items: list[Inline] = []
    for child, source in mixed_children(node, ref):
        if not isinstance(child, str) and _skip(child):
            continue
        items.extend(_inline(child, source, source_url))
        if (
            isinstance(child, Tag)
            and child.name == "span"
            and re.fullmatch(r"\d+(?:\.\d+)*\.?", child.get_text(strip=True))
            and child.next_sibling is not None
            and not child.get_text()[-1:].isspace()
            and not str(child.next_sibling)[:1].isspace()
        ):
            items.append(Text(source, " "))
    return _trim(items)


def _container_items(
    node: Node,
    ref: SourceRef,
    xml_blocks: XmlBlocks | None,
    components: dict[str, tuple[Segment, ...]] | None = None,
) -> Iterator[tuple[Node | str, SourceRef]]:
    """An unmarked XML wrapper around blocks does not end its last text run."""
    for child, source in mixed_children(node, ref):
        if (
            ref.role == "list"
            and isinstance(child, Tag)
            and child.name not in {"li", "ol", "ul"}
            and child.get("role") != "listitem"
            and child.find("li")
        ):
            # The same list may wrap several of its children in a group.
            yield from _container_items(child, replace(source, role="list"), xml_blocks)
            continue
        if isinstance(child, Element):
            tag = local_name(child)
            if (
                tag not in _XML_ELEMENTS
                and not (components and source.node_path in components)
                and not (xml_blocks and tag in xml_blocks)
                and any(
                    local_name(inner) in _BLOCKS
                    or (xml_blocks and local_name(inner) in xml_blocks)
                    for inner in child.iter()
                    if inner is not child
                )
            ):
                yield from _container_items(child, source, xml_blocks, components)
                continue
        yield child, source


def _read_list(
    node: Node, source: SourceRef, base: str, record, xml_blocks: XmlBlocks | None
) -> Iterator[Segment]:
    ordered = local_name(node) in {"ol", "ordered-list"} or attr(node, "list-type") in {
        "order",
        "ordered",
    }
    items: list[tuple[Segment, ...]] = []
    markers: list[str | None] = []
    marker = None
    number = (
        int(attr(node, "start"))
        if ordered and attr(node, "start").lstrip("-").isdigit()
        else None
    )
    ordinal = 0
    for child, ref in _container_items(node, replace(source, role="list"), xml_blocks):
        if isinstance(child, str):
            if child.strip():
                items.append((Paragraph(ref, _inline(child, ref, base)),))
                markers.append(None)
            continue
        if _skip(child) or (
            isinstance(child, Element) and local_name(child) == "title"
        ):
            continue
        if (
            isinstance(child, Tag)
            and child.name == "p"
            and local_name(node) in {"ul", "ol"}
        ):
            # An independent paragraph between sibling entries interrupts the list.
            if items:
                yield ListBlock(
                    replace(source, role="list", ordinal=ordinal),
                    ordered,
                    tuple(items),
                    tuple(markers),
                )
                ordinal += 1
                items.clear()
                markers.clear()
            yield from read_blocks(child, ref, source_url=base, record_paragraph=record)
            continue
        if local_name(child) == "dt":
            marker = _text(child).strip()
            continue
        if attr(child, "data-list-item-label"):
            marker = attr(child, "data-list-item-label")
        elif isinstance(child, Tag) and attr(child, "value").lstrip("-").isdigit():
            number = int(attr(child, "value"))
        if number is not None and local_name(child) == "li":
            marker = marker or str(number) + "."
            number += 1
        if isinstance(child, Element):
            marker = next(
                (_text(el).strip() for el in child if local_name(el) == "label"), None
            )
        parts = read_blocks(
            child,
            replace(ref, role="list_item"),
            source_url=base,
            record_paragraph=record,
            xml_blocks=xml_blocks,
        )
        if parts or marker:
            items.append(parts)
            markers.append(marker)
        marker = None
    if items:
        yield ListBlock(
            replace(source, role="list", ordinal=ordinal),
            ordered,
            tuple(items),
            tuple(markers),
        )


def read_container(
    node: Node,
    blocks: list[Segment],
    *,
    source: SourceRef | None = None,
    source_url: str = "",
    section_boundary: Boundary | None = None,
    components: dict[str, tuple[Segment, ...]] | None = None,
    record_paragraph: Callable[[str], None] | None = None,
    xml_blocks: XmlBlocks | None = None,
) -> None:
    """Consume a source's immediate children once. Events delimit publisher sections."""
    ref = source or source_ref(node, "container")
    in_cell = ref.role in {"table_cell", "table_cell_text"}
    if isinstance(node, Tag) and node.has_attr("data-paper-fetch-nonprose"):
        record_paragraph = None
    after_prose: list[Segment] = []
    pending: list[Inline] = []
    ordinal = 0

    def flush() -> None:
        nonlocal ordinal
        content = _trim(pending)
        pending.clear()
        if content:
            role = "table_cell_text" if in_cell else "paragraph"
            if ref.role == "list_item":
                role = "list_item_text"
            if isinstance(node, Tag) and (
                node.name == "blockquote" or node.find_parent("blockquote")
            ):
                role = "quote"
            blocks.append(Paragraph(replace(ref, role=role, ordinal=ordinal), content))
            ordinal += 1
            if record_paragraph:
                prose = "".join(
                    t.value
                    for t in walk_content(content)
                    if isinstance(t, Text)
                    and "/inline-supplementary-material[" not in t.source.node_path
                ).strip()
                if prose:
                    record_paragraph(prose)
        if after_prose:
            blocks.extend(after_prose)
            after_prose.clear()

    for child, position in _container_items(node, ref, xml_blocks, components):
        if isinstance(child, str):
            if (
                not pending
                and isinstance(node, Tag)
                and node.name in {"p", "td"}
                and node.get("data-paper-fetch-indent") == "true"
                and position.ordinal == 0
            ):
                # A marked cell starts with a whole step number and its
                # indentation. A paragraph starts with indented prose.
                pending.append(
                    Text(position, child)
                    if node.name == "td"
                    else _first_line(position, child)
                )
                continue
            pending.extend(_inline(child, position, source_url))
            continue
        if _skip(child):
            continue
        name = local_name(child)
        if components and position.node_path in components:
            flush()
            blocks.extend(components[position.node_path])
            continue
        if (
            name in {"tbody", "tr"}
            and isinstance(child, Tag)
            and (document := current_sources.get())
            and document.html_equation
            and (equation := document.html_equation(child, source_url))
        ):
            flush()
            blocks.append(equation)
            continue
        if name == "label" and ref.role == "list_item":
            continue
        if isinstance(child, Element) and xml_blocks and name in xml_blocks:
            handler = xml_blocks[name]
            if isinstance(handler, AfterProse):
                handler.emit(child, after_prose)
                continue
            flush()
            handler(child, blocks)
            continue
        classes = attr(child, "class").split()
        is_section = isinstance(child, Tag) and (
            name == "section" or child.has_attr("data-paper-fetch-section-kind")
        )
        is_list = (
            name in {"ol", "ul", "list", "ordered-list", "itemized-list"}
            or attr(child, "role") == "list"
            or (name == "dl" and "html-bullet" in classes)
        )
        if isinstance(child, Tag) and (
            key := attr(child, "data-paper-fetch-table-key")
            or attr(child, "data-paper-fetch-object-key")
        ):
            from .source_objects import object_at

            flush()
            blocks.extend(object_at(key, attr(child, "data-paper-fetch-object-role")))
            continue
        if name in {"table", "table-wrap", "entrytbl"} and isinstance(child, Element):
            from .xml_tables import read_xml_table

            flush()
            blocks.extend(read_xml_table(child, source_url=source_url))
            continue
        if name in {"table", "figure"} and isinstance(child, Tag):
            from .source_objects import read_html_object

            flush()
            blocks.extend(read_html_object(child, position, source_url))
            continue
        if name in {"pre", "preformat"} or (
            name == "code"
            and local_name(node) in {"sec", "section", "body", "article", "app"}
        ):
            flush()
            language = attr(child, "language") or next(
                (c[9:] for c in classes if c.startswith("language-")), None
            )
            blocks.append(_code_block(child, position, language))
            continue
        if is_list:
            flush()
            if isinstance(child, Element):
                for title in child:
                    if local_name(title) == "title":
                        blocks.append(
                            Paragraph(
                                source_ref(title, "list_title"),
                                read_inline(title, source_url=source_url),
                            )
                        )
            blocks.extend(
                _read_list(child, position, source_url, record_paragraph, xml_blocks)
            )
            continue
        if name in _HEADINGS and isinstance(child, Tag) and section_boundary:
            flush()
            section_boundary(child, blocks, "heading")
            continue
        if _is_formula(child):
            display = (
                is_display_formula_node(child)
                if isinstance(child, Tag)
                else name in {"disp-formula", "display-equation", "formula"}
                or attr(child, "display") == "block"
            )
            rows = (
                labelled_formula_rows(child)
                if display and isinstance(child, Element)
                else []
            )
            formulas = [(source_ref(row, "formula"), part) for row, part in rows] or [
                (position, child)
            ]
            for location, formula in formulas:
                expression = _math(formula, location, source_url)
                if not display or in_cell:
                    pending.extend(expression)
                    continue
                flush()
                if (
                    len(expression) > 1
                    and isinstance(label := expression[-1], Text)
                    and label.source.role == "formula_label"
                ):
                    label = replace(label, value=label.value.strip())
                    blocks.append(
                        Paragraph(
                            label.source, (Styled(label.source, "strong", (label,)),)
                        )
                    )
                    expression = expression[:-1]
                blocks.append(Paragraph(replace(location, role="formula"), expression))
            continue
        if (
            not is_section
            and name not in _BLOCKS
            and not (
                components
                and any(key.startswith(position.node_path + "/") for key in components)
            )
            and not (isinstance(child, Tag) and child.find(_BLOCKS))
        ):
            pending.extend(_inline(child, position, source_url))
            continue
        flush()
        if is_section and section_boundary:
            assert isinstance(child, Tag)
            section_boundary(child, blocks, "enter")
        if in_cell and name not in _PARAGRAPHS and "html-p" not in classes:
            position = replace(position, role="table_cell_text")
        read_container(
            child,
            blocks,
            source=position,
            source_url=source_url,
            section_boundary=section_boundary,
            components=components,
            record_paragraph=record_paragraph,
            xml_blocks=xml_blocks,
        )
        if is_section and section_boundary:
            assert isinstance(child, Tag)
            section_boundary(child, blocks, "leave")
    flush()


def read_blocks(
    node: Node,
    source: SourceRef | None = None,
    *,
    source_url: str = "",
    record_paragraph: Callable[[str], None] | None = None,
    xml_blocks: XmlBlocks | None = None,
) -> tuple[Segment, ...]:
    blocks: list[Segment] = []
    read_container(
        node,
        blocks,
        source=source,
        source_url=source_url,
        record_paragraph=record_paragraph,
        xml_blocks=xml_blocks,
    )
    return tuple(blocks)

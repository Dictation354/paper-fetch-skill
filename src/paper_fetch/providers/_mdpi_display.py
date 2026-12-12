"""MDPI display."""

from __future__ import annotations

import copy
import re
import urllib.parse
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass

from bs4 import Tag

from ..extraction.html.shared import short_text
from ..extraction.html.tables import render_table_inline_text, render_table_markdown
from ..extraction.html.viewers import merge_viewer_children
from ..extraction.markdown_render.sections import (
    render_retained_text_from_html,
)
from ..markdown.images import render_markdown_image
from ..utils import normalize_text
from ._mdpi_math import _render_mdpi_inline_text
from ._mdpi_nodes import _has_class, _mdpi_image_url, _mdpi_preview_images

_MDPI_DISPLAY_LABEL_PATTERN = re.compile(
    r"^\s*(?P<kind>Fig(?:ure)?\.?|Table)\s*(?P<number>[A-Za-z]?\d+[A-Za-z]?(?:\.\d+[A-Za-z]?)*|[A-Za-z]\.\d+[A-Za-z]?)(?P<punct>[.:])?\s*(?P<caption>.*)$",
    flags=re.IGNORECASE | re.DOTALL,
)
_MDPI_DISPLAY_REF_TEMPLATE = r"\b(?:{kind})\s*\.?\s*{number}\b"
_MDPI_DISPLAY_BLOCK_ATTR = "data-paper-fetch-mdpi-display-object"
_MDPI_DISPLAY_SECTION_TYPES = {"display-objects"}
_MDPI_DISPLAY_SECTION_IDS = {"figures", "figuresandtable", "figuresandtables"}


@dataclass
class _MdpiDisplayObject:
    kind: str
    key: str
    label: str
    node: Tag
    ids: tuple[str, ...] = ()


def _display_label_kind(kind: str) -> str:
    return "Table" if normalize_text(kind).lower() == "table" else "Figure"


def _split_mdpi_display_label_caption(kind: str, text: str) -> tuple[str, str]:
    normalized = normalize_text(text)
    if not normalized:
        return "", ""
    match = _MDPI_DISPLAY_LABEL_PATTERN.match(normalized)
    if match is None:
        return "", normalized
    raw_kind = match.group("kind")
    label_kind = "Table" if raw_kind.lower().startswith("table") else "Figure"
    if label_kind.lower() != _display_label_kind(kind).lower():
        label_kind = _display_label_kind(kind)
    label = f"{label_kind} {match.group('number')}."
    caption = normalize_text(match.group("caption"))
    return label, caption


def _mdpi_display_label_number(label: str) -> str:
    match = _MDPI_DISPLAY_LABEL_PATTERN.match(label)
    return normalize_text(match.group("number")) if match is not None else ""


def _mdpi_display_label_from_id(kind: str, node_id: str) -> str:
    suffix = "t" if kind == "table" else "f"
    match = re.search(
        rf"[-_]{suffix}0*([1-9]\d*[A-Za-z]?)$",
        normalize_text(node_id),
        flags=re.IGNORECASE,
    )
    if match is None:
        return ""
    return f"{_display_label_kind(kind)} {match.group(1)}."


def _mdpi_display_key(kind: str, label: str, node_id: str, index: int) -> str:
    if node_id:
        return node_id
    return f"{kind}:source:{index}"


def _mdpi_caption_node_text(node: Tag | None) -> str:
    if not isinstance(node, Tag):
        return ""
    text = _render_mdpi_inline_text(node)
    return text or short_text(node)


def _figure_caption_node(wrapper: Tag) -> Tag | None:
    for selector in (".html-fig_description", "figcaption", ".html-caption"):
        node = wrapper.select_one(selector)
        if isinstance(node, Tag):
            return node
    return None


def _figure_display_object(wrapper: Tag, index: int) -> _MdpiDisplayObject | None:
    node_id = normalize_text(str(wrapper.get("id") or ""))
    caption_node = _figure_caption_node(wrapper)
    caption_text = _mdpi_caption_node_text(caption_node)
    label, caption = _split_mdpi_display_label_caption("figure", caption_text)
    if not label:
        label = _mdpi_display_label_from_id("figure", node_id)
    if not label and not wrapper.find("img"):
        return None
    return _MdpiDisplayObject(
        kind="figure",
        key=_mdpi_display_key("figure", label, node_id, index),
        label=label or "Figure",
        node=wrapper,
        ids=tuple(item for item in (node_id,) if item),
    )


def _href_fragment(value: str | None) -> str:
    href = normalize_text(str(value or ""))
    if not href.startswith("#"):
        return ""
    return urllib.parse.unquote(href[1:])


def _popup_for_wrapper(wrapper: Tag, popup_by_id: Mapping[str, Tag]) -> Tag | None:
    for node in wrapper.select(".html-figpopup[href], .html-tablepopup[href]"):
        fragment = _href_fragment(str(node.get("href") or ""))
        popup = popup_by_id.get(fragment)
        if isinstance(popup, Tag):
            return popup
    return None


def _table_caption_node(wrapper: Tag) -> Tag | None:
    return (
        wrapper.select_one(".html-table_wrap_discription")
        or wrapper.select_one(".html-caption")
        or wrapper.find("caption")
    )


def _paired_table_block_key(node: Tag) -> tuple:
    if node.name != "table":
        role = "foot" if _has_class(node, "html-table_foot") else "paragraph"
        return role, render_retained_text_from_html(node)
    # Compare source rows and cells, before normalizing spans for display.
    rows = tuple(
        (
            row.parent.name,
            tuple(
                (
                    cell.name,
                    cell.get("rowspan", "1"),
                    cell.get("colspan", "1"),
                    render_table_inline_text(cell),
                )
                for cell in row.find_all(["th", "td"], recursive=False)
            ),
        )
        for row in node.find_all("tr")
    )
    return (
        "table",
        render_retained_text_from_html(node.find("caption", recursive=False)),
        rows,
    )


def _discard_paired_table_blocks(owner: Tag, viewer: Tag) -> None:
    selector = "table, .html-table_foot, :scope > p, :scope > .html-p"
    copies = viewer.select(selector)
    originals = owner.select(selector) if copies else []
    if originals:
        counts = Counter(_paired_table_block_key(node) for node in originals)
        for node in copies:
            # Dropping a matched outer table can also consume a nested block.
            if node.parent is None:
                continue
            key = _paired_table_block_key(node)
            if counts[key]:
                node.decompose()
                counts[key] -= 1


def _next_mdpi_table_part(node: Tag, wrapper: Tag):
    # The preview is often the last child of an otherwise empty layout div.
    while node is not wrapper:
        for sibling in node.next_siblings:
            if isinstance(sibling, Tag) or str(sibling).strip():
                return sibling
        node = node.parent
    return None


def _mdpi_table_markdown(node: Tag, text: str) -> None:
    node.name = "div"
    node[_MDPI_DISPLAY_BLOCK_ATTR] = "table"
    node["data-paper-fetch-markdown"] = "1"
    node.string = text


def _table_display_object(
    wrapper: Tag,
    popup: Tag | None,
    index: int,
) -> _MdpiDisplayObject:
    node_id = normalize_text(str(wrapper.get("id") or ""))
    title = _table_caption_node(wrapper)
    if title is not None:
        marker = title.find(["b", "strong"], recursive=False)
        if marker and not any(
            isinstance(sibling, Tag) or str(sibling).strip()
            for sibling in marker.previous_siblings
        ):
            label, rest = _split_mdpi_display_label_caption(
                "table", marker.get_text(strip=True)
            )
            if label and not rest:
                marker.unwrap()
    label, caption = _split_mdpi_display_label_caption(
        "table", render_retained_text_from_html(title)
    )
    label = label or _mdpi_display_label_from_id("table", node_id) or "Table"
    heading = f"**{label}** {caption}".strip()
    wrapper["data-paper-fetch-nonprose"] = "1"
    wrapper[_MDPI_DISPLAY_BLOCK_ATTR] = "table"

    gallery = wrapper.select_one(":scope > [data-paper-fetch-table-gallery]")
    if gallery:
        gallery.extract()

    preview = wrapper.select_one(".html-tablepopup[href]")
    if popup is not None:
        primary_grid = popup.find("table")
        _discard_paired_table_blocks(wrapper, popup)
        alternate = popup.select_one(":scope > .html-caption")
        popup.attrs.pop("class", None)
        if preview and primary_grid is not None and primary_grid.parent is not None:
            # The preview and its immediately following title represent this
            # dialog. Keep an intervening source paragraph on its original side.
            if alternate and title and _next_mdpi_table_part(preview, wrapper) is title:
                alternate.replace_with(title.extract())
            elif alternate:
                alternate.decompose()
            preview.insert_before(popup)
        else:
            if alternate:
                alternate.decompose()
            wrapper.append(popup)
    if gallery:
        _discard_paired_table_blocks(wrapper, gallery)
        wrapper.append(gallery)
    if title is None:
        title = Tag(name="div")
        wrapper.insert(0, title)
    if title.name == "caption":
        title.parent.insert_before(title.extract())
    _mdpi_table_markdown(title, heading)
    grids = wrapper.find_all("table")
    for image in _mdpi_preview_images(wrapper):
        if grids:
            image.decompose()
        elif url := _mdpi_image_url(image, ""):
            _mdpi_table_markdown(image, render_markdown_image("table", label, url))
    for table in grids:
        # Some chemical-property tables put key/value pairs in thead.
        head = table.find("thead", recursive=False)
        if head and head.select_one("th + th img") and len(head.select("tr")) > 1:
            head.name = "tbody"
            for th in head.select("th"):
                th.name = "td"
        inner = table.find("caption", recursive=False)
        if inner:
            inner.name = "div"
            table.insert_before(inner.extract())
        adjacent_title = (
            title.parent is not None and _next_mdpi_table_part(title, wrapper) is table
        )
        if adjacent_title:
            title.decompose()
        _mdpi_table_markdown(
            table,
            normalize_text(
                render_table_markdown(
                    table,
                    label=label if adjacent_title else "",
                    caption=caption if adjacent_title else "",
                )
            ),
        )
    for note in wrapper.select(".html-table_foot"):
        _mdpi_table_markdown(note, render_retained_text_from_html(note))
    return _MdpiDisplayObject(
        kind="table",
        key=_mdpi_display_key("table", label, node_id, index),
        label=label,
        node=wrapper,
        ids=(node_id,) if node_id else (),
    )


def _is_mdpi_display_section(node: Tag) -> bool:
    section_type = normalize_text(str(node.get("type") or "")).lower()
    node_id = normalize_text(str(node.get("id") or "")).lower()
    return (
        section_type in _MDPI_DISPLAY_SECTION_TYPES
        or node_id in _MDPI_DISPLAY_SECTION_IDS
    )


def _merge_mdpi_popup_caption(node: Tag, popup: Tag) -> None:
    alternate = popup.select_one(":scope > .html-caption")
    if alternate is None:
        return
    primary = (
        _figure_caption_node(node)
        if _has_class(node, "html-fig-wrap")
        else _table_caption_node(node)
    )
    if primary is None:
        alternate["class"] = [
            "html-fig_description"
            if _has_class(node, "html-fig-wrap")
            else "html-table_wrap_discription"
        ]
        node.append(alternate.extract())
    elif render_retained_text_from_html(primary) != render_retained_text_from_html(
        alternate
    ):
        merge_viewer_children(
            primary, alternate, comparison_key=render_retained_text_from_html
        )


def _retain_mdpi_figure_popup(node: Tag, popup: Tag) -> None:
    alternate = popup.select_one(":scope > .html-caption")
    if alternate:
        alternate.decompose()
    urls = Counter(
        _mdpi_image_url(img, "") for img in node.select(".html-figpopup img")
    )
    for image in popup.select(":scope > .html-img img"):
        url = _mdpi_image_url(image, "")
        if url and urls[url]:
            urls[url] -= 1
            image.decompose()
    for media in popup.select(":scope > .html-img"):
        if not media.find() and not media.get_text(strip=True):
            media.decompose()
    remaining = [
        part
        for part in list(popup.children)
        if isinstance(part, Tag) or str(part).strip()
    ]
    if remaining:
        node.extend(part.extract() for part in remaining)


def _collect_mdpi_display_objects(container: Tag) -> list[_MdpiDisplayObject]:
    popup_by_id = {
        normalize_text(str(node.get("id") or "")): node
        for node in container.select(".html-fig_show, .html-table_show")
        if isinstance(node, Tag) and normalize_text(str(node.get("id") or ""))
    }
    paired_popups: set[str] = set()
    display_objects: list[_MdpiDisplayObject] = []
    for index, node in enumerate(
        list(container.select(".html-fig-wrap, .html-table-wrap"))
    ):
        if not isinstance(node, Tag):
            continue
        appendix = node.find_parent("section", id=re.compile(r"^app"))
        popup = _popup_for_wrapper(node, popup_by_id)
        if popup is not None:
            popup = copy.deepcopy(popup)
            _merge_mdpi_popup_caption(node, popup)
        if _has_class(node, "html-fig-wrap"):
            item = _figure_display_object(node, index)
        else:
            item = _table_display_object(node, popup, index)
        if item is None:
            continue
        if popup is not None:
            paired_popups.add(str(popup["id"]))
            if item.kind == "figure":
                _retain_mdpi_figure_popup(node, popup)
        if appendix is not None or not any(
            _is_mdpi_display_section(parent)
            for parent in node.parents
            if isinstance(parent, Tag)
        ):
            # Inline objects already belong to their source section.
            continue
        display_objects.append(item)
    for node in container.select(".html-fig_show[id], .html-table_show[id]"):
        if node["id"] in paired_popups:
            node.decompose()
    return display_objects


def _is_inside_mdpi_display_object(node: Tag) -> bool:
    current: Tag | None = node
    while isinstance(current, Tag):
        if (
            current.get(_MDPI_DISPLAY_BLOCK_ATTR)
            or _has_class(current, "html-fig-wrap")
            or _has_class(current, "html-table-wrap")
        ):
            return True
        if _is_mdpi_display_section(current):
            return True
        current = current.parent if isinstance(current.parent, Tag) else None
    return False


def _is_inside_references(node: Tag) -> bool:
    current: Tag | None = node
    while isinstance(current, Tag):
        node_id = normalize_text(str(current.get("id") or "")).lower()
        if node_id == "html-references_list":
            return True
        current = current.parent if isinstance(current.parent, Tag) else None
    return False


def _display_insert_anchor(node: Tag) -> Tag:
    current = node
    while isinstance(current.parent, Tag) and current.parent.name in {"li", "ul", "ol"}:
        current = current.parent
    return current


def _iter_mdpi_reference_blocks(container: Tag) -> list[Tag]:
    blocks: list[Tag] = []
    seen: set[int] = set()
    for node in container.find_all(["p", "div", "li"]):
        if not isinstance(node, Tag):
            continue
        if id(node) in seen:
            continue
        if node.name == "div" and not _has_class(node, "html-p"):
            continue
        if (
            node.get(_MDPI_DISPLAY_BLOCK_ATTR)
            or _is_inside_mdpi_display_object(node)
            or _is_inside_references(node)
        ):
            continue
        text = normalize_text(node.get_text(" ", strip=True))
        if not text:
            continue
        anchor = _display_insert_anchor(node)
        if id(anchor) in seen:
            continue
        seen.add(id(anchor))
        blocks.append(anchor)
    return blocks


def _display_objects_for_block(
    block: Tag,
    display_objects: list[_MdpiDisplayObject],
    used_keys: set[str],
    labels: Counter[tuple[str, str]],
) -> list[_MdpiDisplayObject]:
    matched_keys: set[str] = set()
    for anchor in block.find_all("a", href=True):
        if not isinstance(anchor, Tag):
            continue
        fragment = _href_fragment(str(anchor.get("href") or ""))
        if not fragment:
            continue
        for item in display_objects:
            if item.key in used_keys:
                continue
            if fragment in item.ids:
                matched_keys.add(item.key)

    text = normalize_text(block.get_text(" ", strip=True))
    for item in display_objects:
        if item.key in used_keys or item.key in matched_keys:
            continue
        number = _mdpi_display_label_number(item.label)
        if not number or labels[item.kind, item.label] != 1:
            continue
        kind_pattern = "table" if item.kind == "table" else r"fig(?:ure)?"
        pattern = re.compile(
            _MDPI_DISPLAY_REF_TEMPLATE.format(
                kind=kind_pattern,
                number=re.escape(number),
            ),
            flags=re.IGNORECASE,
        )
        if pattern.search(text):
            matched_keys.add(item.key)
    return [
        item
        for item in display_objects
        if item.key in matched_keys and item.key not in used_keys
    ]


def _references_anchor(container: Tag) -> Tag | None:
    references = container.select_one("#html-references_list")
    if isinstance(references, Tag):
        return references
    return None


def _display_node_for_insert(node: Tag) -> Tag:
    return node.extract() if node.parent is not None else node


def _normalize_mdpi_display_objects(container: Tag) -> None:
    if normalize_text(container.name or "").lower() != "article":
        return
    display_objects = _collect_mdpi_display_objects(container)
    if not display_objects:
        return

    used_keys: set[str] = set()
    labels = Counter((item.kind, item.label) for item in display_objects)
    for block in _iter_mdpi_reference_blocks(container):
        matches = _display_objects_for_block(block, display_objects, used_keys, labels)
        if not matches:
            continue
        cursor: Tag = block
        for item in matches:
            cursor.insert_after(_display_node_for_insert(item.node))
            cursor = item.node
            used_keys.add(item.key)

    unmatched = [item for item in display_objects if item.key not in used_keys]
    if unmatched:
        anchor = _references_anchor(container)
        if anchor is None:
            anchor = container
        for item in unmatched:
            if anchor is container:
                container.append(_display_node_for_insert(item.node))
                used_keys.add(item.key)
                continue
            anchor.insert_before(_display_node_for_insert(item.node))
            used_keys.add(item.key)

    for section in list(container.find_all(["section", "div"])):
        if not isinstance(section, Tag) or not _is_mdpi_display_section(section):
            continue
        if not normalize_text(section.get_text(" ", strip=True)) and not section.find(
            "img"
        ):
            section.decompose()

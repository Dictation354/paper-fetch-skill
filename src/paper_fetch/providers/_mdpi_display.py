"""MDPI display."""

from __future__ import annotations

import copy
import re
import urllib.parse
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from bs4 import Tag

from ..extraction.html.shared import short_text
from ..extraction.html.viewers import merge_viewer_children
from ..extraction.rich_text import read_blocks, source_ref
from ..extraction.source_ledger import current_sources
from ..extraction.source_objects import read_table_fields
from ..models.objects import ObjectOrigin
from ..models.segments import Paragraph, Segment
from ..utils import normalize_text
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


def _mdpi_display_key(kind: str, node_id: str, index: int) -> str:
    if node_id:
        return node_id
    return f"{kind}:source:{index}"


def _figure_caption_node(wrapper: Tag) -> Tag | None:
    for selector in (".html-fig_description", "figcaption", ".html-caption"):
        node = wrapper.select_one(selector)
        if isinstance(node, Tag):
            return node
    return None


def _figure_display_object(wrapper: Tag, index: int) -> _MdpiDisplayObject | None:
    node_id = normalize_text(str(wrapper.get("id") or ""))
    caption_node = _figure_caption_node(wrapper)
    caption_text = short_text(caption_node) if caption_node else ""
    label, caption = _split_mdpi_display_label_caption("figure", caption_text)
    if not label:
        label = _mdpi_display_label_from_id("figure", node_id)
    if not label and not wrapper.find("img"):
        return None
    return _MdpiDisplayObject(
        kind="figure",
        key=_mdpi_display_key("figure", node_id, index),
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
    # A caption may open a different figure. Only the object's own media
    # control (or a direct legacy opener) pairs this wrapper with a dialog.
    for node in wrapper.select(
        ":scope > a[href^='#'], :scope > .html-figpopup[href], :scope > .html-tablepopup[href], "
        ":scope > .html-fig_img .html-figpopup[href], "
        ":scope > .html-table_wrap_td .html-tablepopup[href]"
    ):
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


def _paired_table_block_key(node: Tag | str) -> str:
    # A linked duplicate must agree on spans, styles, link destinations and
    # cell images. Only the production traversal marks differ between copies.
    if isinstance(node, str):
        return normalize_text(node)
    clone = copy.deepcopy(node)
    for part in [clone, *clone.find_all(True)]:
        for key in list(part.attrs):
            if key.startswith("data-paper-fetch-"):
                del part[key]
    return normalize_text(str(clone))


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


def _table_slot(node: Tag, key: str, role: str) -> None:
    node.name = "div"
    node["data-paper-fetch-object-key"] = key
    node["data-paper-fetch-object-role"] = role
    node.clear()


def _table_display_object(
    wrapper: Tag, popup: Tag | None, index: int, source_url: str
) -> _MdpiDisplayObject:
    inputs = current_sources.get()
    assert inputs is not None
    definition = source_ref(wrapper, "definition")
    node_id = str(wrapper.get("id") or "")
    key = "#" + node_id if node_id else definition.node_path
    title = _table_caption_node(wrapper)
    wrapper["data-paper-fetch-nonprose"] = "1"
    wrapper[_MDPI_DISPLAY_BLOCK_ATTR] = "table"
    origins = [ObjectOrigin(definition, "body", None, "definition")]
    targets = [node_id] if node_id else []
    gallery = wrapper.select_one(":scope > [data-paper-fetch-table-gallery]")
    if gallery:
        gallery.extract()
        origins.append(
            ObjectOrigin(source_ref(gallery, "mirror"), "body", None, "mirror")
        )
        if gallery.get("id"):
            targets.append(str(gallery["id"]))
    preview = wrapper.select_one(".html-tablepopup[href]")
    if popup is not None:
        origins.append(
            ObjectOrigin(source_ref(popup, "viewer"), "body", None, "viewer")
        )
        targets.append(str(popup["id"]))
        primary_grid = popup.find("table")
        _discard_paired_table_blocks(wrapper, popup)
        alternate = popup.select_one(":scope > .html-caption")
        popup.attrs.pop("class", None)
        if preview and primary_grid is not None and primary_grid.parent is not None:
            # A preview followed directly by its description introduces this
            # dialog. Never move the description over independent paragraphs.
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
    grids = [
        t
        for t in wrapper.find_all("table")
        if t.find_parent("table") is wrapper.find_parent("table")
    ]
    row: dict[str, Any] = {
        "kind": "table",
        "anchor_key": key,
        "reference_targets": targets,
    }
    label = ""
    if title:
        if title.name == "caption":
            title.parent.insert_before(title.extract())
        marker = title.find(["b", "strong"], recursive=False)
        if marker and not any(
            isinstance(n, Tag) or str(n).strip() for n in marker.previous_siblings
        ):
            raw = short_text(marker)
            match = _MDPI_DISPLAY_LABEL_PATTERN.fullmatch(raw)
            if match and not match["caption"] and match["kind"].lower() == "table":
                label = raw
                row["heading"] = label
                marker.decompose()
        content = read_blocks(
            title, source_ref(title, "table_title"), source_url=source_url
        )
        if content and isinstance(content[0], Paragraph):
            row["rich_title"] = content[0].content
            content = content[1:]
        row["rich_caption"] = content
        if content:
            following = Tag(name="div")
            title.insert_after(following)
            _table_slot(following, key, "caption")
        _table_slot(title, key, "table")
    for image in _mdpi_preview_images(wrapper):
        url = _mdpi_image_url(image, source_url)
        if urllib.parse.urlsplit(url).path == "/img/table.png" and (
            grids or image.get("role") == "presentation"
        ):
            image.decompose()
        elif url and not row.get("url"):
            origins.append(
                ObjectOrigin(source_ref(image, "image"), "body", None, "image")
            )
            row.update(url=url, binding_status="bound", source_alt=image.get("alt", ""))
            _table_slot(image, key, "image")
    if preview and preview.name == "a":
        preview.name = "div"
        del preview["href"]
    row["origins"] = tuple(origins)
    notes: list[Segment] = []
    for note in wrapper.select(".html-table_foot"):
        lines = read_blocks(note, source_ref(note, "table_note"), source_url=source_url)
        for line in lines:
            part = Tag(name="div")
            note.insert_before(part)
            _table_slot(part, key, f"note:{len(notes)}")
            notes.append(line)
        note.decompose()
    row["notes"] = tuple(notes)
    if grids:
        read_table_fields(wrapper, definition, source_url, row=row)
        for grid, part in zip(grids, row["parts"], strict=True):
            if inner := grid.find("caption", recursive=False):
                inner.name = "div"
                grid.insert_before(inner.extract())
            _table_slot(grid, key, f"table_body:{part.part_id}")
    inputs.objects.append(row)
    return _MdpiDisplayObject("table", key, label, wrapper, tuple(targets))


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
    else:
        merge_viewer_children(
            primary, alternate, comparison_key=_paired_table_block_key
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


def _collect_mdpi_display_objects(
    container: Tag, source_url: str, viewers: Mapping[int, Tag]
) -> list[_MdpiDisplayObject]:
    paired_popups: set[str] = set()
    display_objects: list[_MdpiDisplayObject] = []
    for index, node in enumerate(
        list(container.select(".html-fig-wrap, .html-table-wrap"))
    ):
        if not isinstance(node, Tag):
            continue
        appendix = node.find_parent("section", id=re.compile(r"^app"))
        popup = viewers.get(id(node))
        if popup is not None:
            popup = copy.deepcopy(popup)
            _merge_mdpi_popup_caption(node, popup)
        if _has_class(node, "html-fig-wrap"):
            item = _figure_display_object(node, index)
        else:
            item = _table_display_object(node, popup, index, source_url)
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


def _normalize_mdpi_display_objects(
    container: Tag, source_url: str, viewers: Mapping[int, Tag]
) -> None:
    if normalize_text(container.name or "").lower() != "article":
        return
    display_objects = _collect_mdpi_display_objects(container, source_url, viewers)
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

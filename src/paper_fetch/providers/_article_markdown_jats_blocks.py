"""JATS block conversion helpers for article Markdown rendering."""

from __future__ import annotations

import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from copy import deepcopy
from dataclasses import dataclass, replace
from typing import Any

from ..extraction.table_grid import (
    TableConversionReason,
    TableConversionStatus,
    normalize_table,
)
from ..extraction.xml_tables import ParsedXmlTable, parse_xml_table_groups
from ..utils import normalize_text
from ._article_markdown_common import (
    XLINK_HREF,
    XLINK_TITLE,
    child_text,
    first_child,
    iter_children,
    iter_descendants,
    normalize_table_cell_text,
    render_inline_text,
    split_xml_inline_blocks,
    table_conversion_note,
    xml_local_name,
)

JATS_BLOCK_LOCAL_NAMES = {
    "disp-formula",
    "fig",
    "list",
    "supplementary-material",
    "table",
    "table-wrap",
}


@dataclass(frozen=True)
class _JatsTableRenderResult:
    headers: list[str]
    rows: list[list[str]]
    prefix_rows: list[str]
    status: TableConversionStatus = TableConversionStatus.EXACT
    reasons: tuple[TableConversionReason, ...] = ()
    layout_degraded: bool = False

    @property
    def render_kind(self) -> str:
        if self.status in {
            TableConversionStatus.FALLBACK,
            TableConversionStatus.SEMANTIC_LOSS,
        }:
            return "structured_list"
        return "structured"


def _attribute_text(element: ET.Element | None, *names: str) -> str:
    if element is None:
        return ""
    for name in names:
        value = normalize_text(str(element.get(name) or ""))
        if value:
            return value
    return ""


def _element_id(element: ET.Element | None) -> str:
    return _attribute_text(element, "id", "{http://www.w3.org/XML/1998/namespace}id")


def _href(element: ET.Element | None) -> str:
    return _attribute_text(element, XLINK_HREF, "href")


def _urljoin(base_url: str, value: str | None) -> str:
    normalized = normalize_text(value)
    if not normalized:
        return ""
    if normalized.startswith("info:doi/"):
        return "https://doi.org/" + normalized.removeprefix("info:doi/")
    return urllib.parse.urljoin(base_url, normalized)


def _render_paragraph_texts(parent: ET.Element | None) -> list[str]:
    texts: list[str] = []
    for child in iter_children(parent):
        local_name = xml_local_name(child.tag)
        if local_name == "title":
            continue
        if local_name == "p":
            text = render_inline_text(child, skip_local_names=JATS_BLOCK_LOCAL_NAMES)
            if text:
                texts.append(text)
            continue
        if local_name in {"sec", "notes", "ack", "app"}:
            nested = _render_paragraph_texts(child)
            texts.extend(nested)
    return texts


def _heading_text(section: ET.Element) -> str:
    title = normalize_text(render_inline_text(first_child(section, "title")))
    label = normalize_text(child_text(section, "label"))
    if title and label:
        return normalize_text(f"{label} {title}")
    return title or label


def _object_text_nodes(node: ET.Element) -> Iterator[ET.Element]:
    # Keep mixed content around paragraphs, titles and table notes.
    blocks = {
        part
        for part in node.iter()
        if part is not node
        and isinstance(part.tag, str)
        and xml_local_name(part.tag) in {"p", "title", "fn"}
    }
    for piece in split_xml_inline_blocks(node, blocks):
        if piece in blocks and xml_local_name(piece.tag) == "fn":
            yield from _object_text_nodes(piece)
        else:
            yield piece


_GRAPHICS = {"graphic", "inline-graphic", "media"}


def _graphic_nodes(representation: ET.Element) -> list[ET.Element]:
    if xml_local_name(representation.tag) == "alternatives":
        return [
            n
            for n in iter_children(representation)
            if xml_local_name(n.tag) in _GRAPHICS
        ]
    return [representation] if xml_local_name(representation.tag) in _GRAPHICS else []


def _graphic_alternatives(
    representation: ET.Element, source_url: str
) -> list[dict[str, Any]]:
    alternatives: list[dict[str, Any]] = []
    seen: set[str] = set()
    for node in _graphic_nodes(representation):
        url = _urljoin(source_url, _href(node))
        if not url or url in seen:
            continue
        seen.add(url)
        mimetype = _attribute_text(node, "mimetype", "mime-type")
        mime_subtype = _attribute_text(node, "mime-subtype")
        if mimetype and mime_subtype and "/" not in mimetype:
            mimetype = f"{mimetype}/{mime_subtype}"
        alternatives.append(
            {
                "url": url,
                "original_url": url,
                "content_type": mimetype or None,
                "media_type": xml_local_name(node.tag),
                "specific_use": _attribute_text(node, "specific-use", "content-type")
                or None,
                "source_id": _element_id(node) or None,
                "panel_index": len(alternatives) + 1,
            }
        )
    return alternatives


def _representation_key(owner_key: str, node: ET.Element, index: int) -> str:
    if index == 1:
        return owner_key
    return (
        _element_id(node)
        or _element_id(_table_grid(node))
        or next((_element_id(n) for n in _graphic_nodes(node) if _element_id(n)), "")
        or f"{owner_key}:panel:{index}"
    )


def _figure_entries(
    figure: ET.Element, source_url: str, *, fallback_key: str
) -> dict[ET.Element | None, dict[str, Any]]:
    parts = [child for child in iter_children(figure) if _graphic_nodes(child)]
    owner_key = _element_id(figure) or fallback_key
    label = normalize_text(child_text(figure, "label")) or "Figure"
    entries = {}
    for index, part in enumerate(parts or [None], 1):
        key = (
            _representation_key(owner_key, part, index)
            if part is not None
            else owner_key
        )
        entry: dict[str, Any] = dict(
            kind="figure",
            key=key,
            anchor_key=key,
            heading=label,
            caption="",
            section="body",
            render_state="inline",
        )
        alternatives = (
            _graphic_alternatives(part, source_url) if part is not None else []
        )
        if alternatives:
            url = alternatives[0]["url"]
            entry.update(link=url, original_url=url, alternatives=alternatives)
        entries[part] = entry
    return entries


def _render_parsed_structured_table(
    parsed: ParsedXmlTable,
) -> _JatsTableRenderResult:
    normalized = normalize_table(
        parsed.rows,
        declared_width=parsed.declared_width,
        header_row_indices=tuple(
            index for index, row in enumerate(parsed.rows) if row.role == "header"
        ),
        reasons=parsed.reasons,
    )
    return _JatsTableRenderResult(
        headers=list(normalized.headers),
        rows=[list(row) for row in normalized.rows],
        prefix_rows=list(normalized.prefix_rows),
        status=normalized.status,
        reasons=normalized.reasons,
        layout_degraded=normalized.layout_degraded,
    )


def _render_structured_table_groups(
    table: ET.Element,
) -> list[_JatsTableRenderResult]:
    def render_cell(cell: ET.Element) -> str:
        return normalize_table_cell_text(render_inline_text(cell))

    parsed_groups = parse_xml_table_groups(
        table,
        render_cell_text=render_cell,
    )
    if not any(xml_local_name(child.tag) == "tgroup" for child in table):
        return [_render_parsed_structured_table(group) for group in parsed_groups]
    results = []
    for parsed in parsed_groups:
        rows = parsed.rows

        def full_width(row, width=parsed.declared_width):
            return (
                len(row.cells) == 1
                and row.cells[0].colspan == width
                and row.cells[0].colspan > 1
            )

        if (
            not rows
            or rows[0].role != "header"
            or not full_width(rows[0])
            or len(rows) < 3
            or rows[1].role == "header"
        ):
            results.append(_render_parsed_structured_table(parsed))
            continue
        starts = [i for i, row in enumerate(rows) if full_width(row)]
        for start, end in zip(starts, [*starts[1:], len(rows)], strict=True):
            group = list(rows[start:end])
            if len(group) > 2:
                group[1] = replace(group[1], role="header")
                if (
                    any(c.colspan > 1 for c in group[1].cells)
                    and not group[2].cells[0].text
                ):
                    group[2] = replace(group[2], role="header")
            results.append(
                _render_parsed_structured_table(replace(parsed, rows=tuple(group)))
            )
    return results


def _table_grid(representation: ET.Element | None) -> ET.Element | None:
    if representation is not None and xml_local_name(representation.tag) == "table":
        return representation
    return first_child(representation, "table")


def _table_entry(
    table_wrap: ET.Element,
    representation: ET.Element | None,
    source_url: str,
    *,
    key: str,
    caption: str,
) -> dict[str, Any] | None:
    label = normalize_text(child_text(table_wrap, "label")) or "Table"
    table = _table_grid(representation)
    graphic_alternatives = (
        _graphic_alternatives(representation, source_url)
        if representation is not None
        else []
    )
    if table is not None:
        footnote_ids = {
            n.get("id") for n in iter_descendants(table_wrap, "fn") if n.get("id")
        }
        if footnote_ids and source_url:
            table = deepcopy(table)
            for xref in iter_descendants(table, "xref"):
                target = xref.get("rid")
                if xref.get("ref-type") == "table-fn" and target in footnote_ids:
                    label_text = render_inline_text(xref)
                    xref.set("data-paper-fetch-markdown", "1")
                    xref.text = f"[{label_text}]({source_url.split('#')[0]}#{target})"
        render_results = _render_structured_table_groups(table)
        rendered_groups = [
            result for result in render_results if result.rows or any(result.headers)
        ]
        lossy = any(result.layout_degraded for result in rendered_groups)
    else:
        render_results = []
        rendered_groups = []
        lossy = False
    if rendered_groups:
        primary_group = rendered_groups[0]
        fallback_count = sum(
            1 for result in rendered_groups if result.render_kind == "structured_list"
        )
        layout_degraded_count = sum(
            1 for result in rendered_groups if result.layout_degraded
        )
        conversion_notes = list(
            dict.fromkeys(
                note
                for result in rendered_groups
                if result.layout_degraded
                for note in [table_conversion_note(result.status)]
                if note
            )
        )
        entry: dict[str, Any] = {
            "kind": "table",
            "table_render_kind": (
                "grouped" if len(rendered_groups) > 1 else primary_group.render_kind
            ),
            "key": key,
            "anchor_key": key,
            "heading": label,
            "caption": caption,
            "headers": primary_group.headers,
            "rows": primary_group.rows,
            "footnotes": [],
            "section": "body",
            "render_state": "inline",
            "_table_fallback_count": fallback_count,
            "_table_layout_degraded_count": layout_degraded_count,
        }
        if len(rendered_groups) > 1:
            entry["_table_groups"] = [
                {
                    "table_render_kind": result.render_kind,
                    "headers": result.headers,
                    "rows": result.rows,
                    **(
                        {"_table_prefix_rows": result.prefix_rows}
                        if result.prefix_rows
                        else {}
                    ),
                }
                for result in rendered_groups
            ]
        elif primary_group.prefix_rows:
            entry["_table_prefix_rows"] = primary_group.prefix_rows
        if graphic_alternatives:
            entry["link"] = graphic_alternatives[0]["url"]
            entry["original_url"] = graphic_alternatives[0]["url"]
            entry["alternatives"] = graphic_alternatives
        if lossy:
            if conversion_notes:
                entry["lossy_message"] = conversion_notes[0]
                entry["conversion_notes"] = conversion_notes
        return entry
    if caption or graphic_alternatives:
        fallback_message = (
            "Table was supplied as a graphic; its image asset and caption were retained."
            if graphic_alternatives
            else "Table content could not be converted to Markdown; caption text was retained."
        )
        return {
            "kind": "table",
            "table_render_kind": "fallback",
            "key": key,
            "anchor_key": key,
            "heading": label,
            "caption": caption,
            "footnotes": [],
            "section": "body",
            "render_state": "inline",
            "fallback_message": fallback_message,
            "conversion_notes": [fallback_message],
            "_table_fallback_count": 1,
            "_table_layout_degraded_count": 0,
            **(
                {
                    "link": graphic_alternatives[0]["url"],
                    "original_url": graphic_alternatives[0]["url"],
                    "alternatives": graphic_alternatives,
                }
                if graphic_alternatives
                else {}
            ),
        }
    return None


_SUPPLEMENTARY_DESCRIPTIONS = {
    "caption",
    "attrib",
    "permissions",
    "long-desc",
    "alt-text",
}


def _supplementary_entries(root: ET.Element, source_url: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    handled: set[ET.Element] = set()
    for position, node in enumerate(root.iter(), 1):
        if node in handled or not isinstance(node.tag, str):
            continue
        if xml_local_name(node.tag) not in {
            "inline-supplementary-material",
            "supplementary-material",
        }:
            continue
        text = normalize_text(render_inline_text(node, source_url=source_url))
        base_title = (
            child_text(node, "label")
            or normalize_text(
                str(node.get(XLINK_TITLE) or node.get("content-type") or "")
            )
            or text
            or "Supplementary material"
        )
        captions = iter_children(node, "caption")
        description_nodes = {
            part
            for child in iter_children(node)
            if xml_local_name(child.tag) in _SUPPLEMENTARY_DESCRIPTIONS
            for part in child.iter()
        }
        caption_text = "\n\n".join(
            fragment
            for caption in captions
            for part in _object_text_nodes(caption)
            if (fragment := render_inline_text(part, source_url=source_url))
        )
        link_nodes = [
            candidate
            for candidate in node.iter()
            if isinstance(candidate.tag, str)
            and xml_local_name(candidate.tag)
            in {
                "ext-link",
                "graphic",
                "inline-supplementary-material",
                "media",
                "supplementary-material",
            }
            and _href(candidate)
            and candidate not in description_nodes
        ]
        if _href(node) and node not in link_nodes:
            link_nodes.insert(0, node)
        handled.update(link_nodes)
        for link_index, link_node in enumerate(link_nodes, start=1):
            source_href = _href(link_node)
            url = _urljoin(source_url, source_href)
            if not url:
                continue
            title = (
                _attribute_text(link_node, XLINK_TITLE, "content-type") or base_title
            )
            owner = _element_id(node) or f"supplementary-{position}"
            key = _element_id(link_node) or (
                owner if len(link_nodes) == 1 else f"{owner}-{link_index}"
            )
            entry: dict[str, Any] = {
                "kind": "supplementary",
                "key": key,
                "anchor_key": key,
                "heading": title,
                "caption": caption_text or (text if text != title else ""),
                "section": "supplementary",
                "link": url,
                "original_url": url,
                "source_href": source_href,
                "content_type": _attribute_text(link_node, "mimetype", "mime-type")
                or None,
                "attachment_index": link_index,
            }
            entries.append(entry)
    return entries


def _render_supplementary_materials(node: ET.Element, source_url: str) -> list[str]:
    entries = _supplementary_entries(node, source_url)
    # An attachment's caption is its own field. Other descriptions belong to
    # the same object and retain their XML positions in the delivered section.
    descriptions: list[str] = []
    if first_child(node, "caption") is not None or not entries:
        children = {
            child
            for child in iter_children(node)
            if xml_local_name(child.tag) in _SUPPLEMENTARY_DESCRIPTIONS | {"label"}
        }
        for part in split_xml_inline_blocks(node, children):
            if entries and part in children and xml_local_name(part.tag) == "label":
                continue
            descriptions.extend(
                fragment
                for block in _object_text_nodes(part)
                if (fragment := render_inline_text(block, source_url=source_url))
            )
    bullets: list[str] = []
    for entry in entries:
        link = normalize_text(str(entry.get("link") or entry.get("url") or ""))
        heading = normalize_text(str(entry.get("heading") or "Supplementary material"))
        caption = "" if descriptions else entry["caption"]
        if link:
            bullet = f"- [{heading}]({link})"
        else:
            bullet = f"- {heading}"
        if caption and caption != heading:
            bullet = f"{bullet}: {caption}"
        bullets.append(bullet)
    if descriptions:
        text = "\n\n".join(descriptions)
        if len(bullets) == 1:
            bullets[0] += ": " + text
        else:
            bullets.extend(["", text])
    return ["## Supplementary Materials", "", *bullets, ""] if bullets else []

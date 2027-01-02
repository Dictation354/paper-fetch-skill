"""Shared XML/JATS/CALS adapters for the provider-neutral table grid."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterator, Mapping
from dataclasses import replace
from typing import Any

from ..models.objects import ObjectOrigin
from ..models.segments import (
    Inline,
    Link,
    ObjectEmbed,
    Paragraph,
    Segment,
    SourceRef,
    Styled,
    Text,
)
from ..publisher_identity import normalize_doi
from .rich_text import read_blocks, read_container, read_inline, source_ref
from .source_ledger import local_name
from .source_objects import object_blocks, read_table_fields
from .xml_nodes import child_text, first_child, graphic_fields


def _representation_nodes(node: ET.Element) -> Iterator[ET.Element]:
    """Direct renditions, excluding images in captions, notes and cells."""
    if local_name(node) == "table":
        yield node
        return
    for child in node:
        if local_name(child) == "alternatives":
            yield from child
        elif local_name(child) in {"graphic", "inline-graphic", "media", "table"}:
            yield child


def _native_id(node: ET.Element) -> str:
    return node.get("id") or node.get("{http://www.w3.org/XML/1998/namespace}id") or ""


def _title_and_caption(
    node: ET.Element, source_url: str
) -> tuple[tuple[Inline, ...], tuple[Segment, ...]]:
    title: list[Inline] = []
    caption: list[Segment] = []
    primary = first_child(node, "caption")
    for child in node:
        if local_name(child) != "caption":
            continue
        ref = source_ref(child, "caption")
        # Later (often translated) captions retain their own title and text.
        heading = first_child(child, "title") if child is primary else None
        path = source_ref(heading, "title").node_path if heading is not None else ""
        for block in read_blocks(child, ref, source_url=source_url):
            if isinstance(block, Paragraph) and block.source.node_path == path:
                title.extend(block.content)
            else:
                caption.append(block)
    return tuple(title), tuple(caption)


def _jats_blocks(
    node: ET.Element, ref: SourceRef, row: dict[str, Any], url: str
) -> tuple[Segment, ...]:
    """Place each field at its native position, including text between grids."""
    pieces: dict[str, tuple[Segment, ...]] = {}
    label = first_child(node, "label")
    number = next(
        (
            c
            for c in node
            if local_name(c) == "object-id" and c.get("pub-id-type") == "doi"
        ),
        None,
    )
    identifier = (number.text or "").strip() if number is not None else ""
    doi = normalize_doi(identifier)
    title = label if label is not None else first_child(node, "caption")
    image = next(
        (
            c
            for c in node
            if local_name(c) in {"alternatives", "graphic", "media", "inline-graphic"}
        ),
        None,
    )

    def add(path: str, block: Segment) -> None:
        head = path[len(ref.node_path) + 1 :].partition("/")[0]
        key = ref.node_path + "/" + head if head else ref.node_path
        pieces[key] = (*pieces.get(key, ()), block)

    for child in node:
        name = local_name(child)
        location = source_ref(child, name)
        if name in {
            "caption",
            "label",
            "object-id",
            "alt-text",
            "table-wrap-foot",
            "fn",
            "table-footnote",
            "legend",
            "graphic",
            "inline-graphic",
            "media",
            "alternatives",
        }:
            pieces[location.node_path] = ()
        elif name in {"long-desc", "attrib"}:
            pieces[location.node_path] = read_blocks(child, location, source_url=url)
    if number is not None and doi and label is None:
        source = source_ref(number, "doi")
        link = Link(source, "https://doi.org/" + doi, (Text(source, identifier),))
        add(source.node_path, Paragraph(source, (link,)))
    for piece in object_blocks(row):
        if (
            isinstance(piece, ObjectEmbed)
            and piece.role == "table"
            and title is not None
        ):
            source = source_ref(title, "label" if label is not None else "title")
            if label is not None and number is not None and doi:
                link = Link(
                    source_ref(number, "doi"),
                    "https://doi.org/" + doi,
                    read_inline(label, source, source_url=url),
                )
                run: list[Inline] = [Styled(source, "strong", (link,))]
                if row["rich_title"]:
                    run.extend(
                        (
                            Text(source, " "),
                            replace(piece, source=replace(source, role="table_title")),
                        )
                    )
                add(source.node_path, Paragraph(source, tuple(run)))
            else:
                add(source.node_path, replace(piece, source=source))
        elif isinstance(piece, ObjectEmbed) and piece.role in {"caption", "note"}:
            field = "rich_caption" if piece.role == "caption" else "notes"
            segments = object_blocks(row, f"{piece.role}:0:{len(row[field])}")
            for segment in segments:
                add(segment.source.node_path, segment)
        elif (
            isinstance(piece, ObjectEmbed)
            and piece.role == "image"
            and image is not None
        ):
            add(source_ref(image, "image").node_path, piece)
        else:
            add(piece.source.node_path, piece)
    blocks: list[Segment] = []
    read_container(node, blocks, source=ref, source_url=url, components=pieces)
    return tuple(blocks)


def read_xml_table(
    node: ET.Element,
    *,
    source_url: str,
    region: str = "body",
    asset: Mapping[str, Any] | None = None,
    note_anchors: Mapping[ET.Element, Link] | None = None,
) -> tuple[Segment, ...]:
    """Register one JATS/CALS definition with its native grids and alternative media."""
    ref = source_ref(node, "table")
    origins = [ObjectOrigin(ref, region, None, "definition")]
    aliases = [_native_id(node)]
    alternatives: list[dict[str, Any]] = []
    structured = False
    for child in _representation_nodes(node):
        if local_name(child) == "table":
            structured = True
            aliases.append(_native_id(child))
            continue
        if local_name(child) not in {"graphic", "inline-graphic", "media"}:
            continue
        if image := graphic_fields(child, source_url, len(alternatives) + 1):
            origins.append(
                ObjectOrigin(source_ref(child, "image"), region, None, "image")
            )
            alternatives.append(image)
    ids = tuple(dict.fromkeys(key for key in aliases if key))
    title, caption = _title_and_caption(node, source_url)
    notes: list[Segment] = []
    for child in node:
        if local_name(child) not in {
            "table-wrap-foot",
            "fn",
            "legend",
            "table-footnote",
        }:
            continue
        blocks = read_blocks(child, source_ref(child, "note"), source_url=source_url)
        if (
            note_anchors
            and child in note_anchors
            and blocks
            and isinstance(first := blocks[0], Paragraph)
        ):
            first = replace(first, content=(note_anchors[child], *first.content))
            blocks = (first, *blocks[1:])
        notes.extend(blocks)
    row = dict(asset or {})
    row.update(
        kind="table",
        anchor_key=ids[0] if ids else ref.node_path,
        reference_targets=ids,
        section=region,
        origins=tuple(origins),
        heading=child_text(node, "label") or None,
        rich_title=title,
        rich_caption=caption,
        notes=tuple(notes),
        source_alt=child_text(node, "alt-text") or None,
    )
    if alternatives:
        row.update(
            alternatives=alternatives, original_url=alternatives[0]["original_url"]
        )
    destination = row.get("url") or row.get("download_url") or row.get("source_url")
    if not destination and alternatives:
        destination = alternatives[0]["url"]
    if destination:
        row.update(url=destination, link=destination, binding_status="bound")
    if structured or not destination:
        read_table_fields(node, ref, source_url, row=row)
    else:
        row["table_body_status"] = "no_structured_source"
    if local_name(node) == "table-wrap":
        return _jats_blocks(node, ref, row, source_url)
    return object_blocks(row)

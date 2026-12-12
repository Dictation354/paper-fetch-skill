"""JATS blocks."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable, Iterator
from copy import deepcopy
from itertools import groupby
from typing import Any

from ..extraction.markdown_render import MarkdownList, render_list
from ..extraction.xml_formulas import FormulaRenderResult, render_display_formula_result
from ..publisher_identity import normalize_doi
from ..utils import normalize_text
from ._article_markdown_common import (
    _normalize_xml_character_data,
    child_text,
    first_child,
    first_descendant,
    iter_children,
    join_xml_inline_parts,
    normalize_inline_markup_text,
    normalize_lines,
    render_figure_block,
    render_inline_text,
    render_table_block,
    split_xml_inline_blocks,
    xml_local_name,
)
from ._article_markdown_jats_blocks import (
    _GRAPHICS,
    JATS_BLOCK_LOCAL_NAMES,
    _element_id,
    _figure_entries,
    _heading_text,
    _object_text_nodes,
    _render_supplementary_materials,
    _representation_key,
    _table_entry,
    _table_grid,
)
from ._jats_front import _note_heading


def _flush_paragraph_parts(lines: list[str], parts: list[str]) -> None:
    text = normalize_inline_markup_text(join_xml_inline_parts(parts))
    parts.clear()
    if text:
        lines.extend([text, ""])


def _render_jats_object(
    owner: ET.Element,
    *,
    source_url: str,
    assets: list[dict[str, Any]],
    table_entries: list[dict[str, Any]],
    formula_renders: list[FormulaRenderResult],
) -> list[str]:
    kind = xml_local_name(owner.tag)
    figures = (
        _figure_entries(
            owner,
            source_url,
            fallback_key=owner.get("data-paper-fetch-figure-key", ""),
        )
        if kind == "fig"
        else {}
    )
    table_key = _element_id(owner) or f"jats:table:{len(assets) + 1}"
    grids: list[dict[str, Any]] = []
    captions = []
    notes = []
    lines = []
    doi_node = next(
        (
            node
            for node in iter_children(owner, "object-id")
            if node.get("pub-id-type") == "doi"
        ),
        None,
    )
    object_doi = normalize_doi(doi_node.text) if doi_node is not None else ""
    children = [owner] if kind == "table" else _source_children(owner)
    for child in children:
        name = xml_local_name(child.tag)
        if name == "object-id":
            if child is doi_node and object_doi and first_child(owner, "label") is None:
                lines.extend([f"[{object_doi}](https://doi.org/{object_doi})", ""])
            continue
        if name == "label":
            label = render_inline_text(child, source_url=source_url)
            if label:
                if object_doi:
                    label = f"[{label}](https://doi.org/{object_doi})"
                lines.extend([f"**{label}**" if kind == "fig" else label, ""])
        elif child in figures:
            panel = figures[child]
            assets.append(panel)
            if panel.get("link"):
                lines.extend(render_figure_block(panel))
        elif kind != "fig" and name in {"table", "alternatives", *_GRAPHICS}:
            if not grids and not _element_id(owner):
                table_key = _element_id(_table_grid(child)) or table_key
            key = _representation_key(table_key, child, len(grids) + 1)
            entry = _table_entry(owner, child, source_url, key=key, caption="")
            if entry is not None:
                assets.append(entry)
                grids.append(entry)
                table_entries.append(entry)
                # The owner's label and notes are rendered at their XML positions.
                # The renderer's leading label is still needed as the image alt.
                rendered = render_table_block(entry)
                lines.extend(
                    rendered[2:]
                    if first_child(owner, "label") is not None or len(grids) > 1
                    else rendered
                )
        elif name in JATS_BLOCK_LOCAL_NAMES:
            _append_embedded_block(
                child,
                lines=lines,
                source_url=source_url,
                assets=assets,
                table_entries=table_entries,
                formula_renders=formula_renders,
            )
        else:
            for part in _object_text_nodes(child):
                block = _render_paragraph_block(
                    part,
                    source_url=source_url,
                    assets=assets,
                    table_entries=table_entries,
                    formula_renders=formula_renders,
                )
                lines.extend(block)
                text = normalize_lines(block).strip()
                if name == "caption" and text:
                    captions.append(text)
                elif name in {"table-wrap-foot", "fn"} and text:
                    notes.append(text)

    caption = normalize_text("\n\n".join(captions))
    if figures:
        next(iter(figures.values()))["caption"] = caption
        if None in figures:
            assets.append(figures[None])
    elif not grids and kind != "fig" and caption:
        entry = _table_entry(owner, None, source_url, key=table_key, caption=caption)
        assert entry is not None
        assets.append(entry)
        grids.append(entry)
        table_entries.append(entry)
        lines.extend([entry["fallback_message"], ""])
    if grids:
        grids[0].update(caption=caption, footnotes=notes)
    return lines


def _append_embedded_block(
    node: ET.Element,
    *,
    lines: list[str],
    source_url: str,
    assets: list[dict[str, Any]],
    table_entries: list[dict[str, Any]],
    formula_renders: list[FormulaRenderResult],
) -> bool:
    local_name = xml_local_name(node.tag)
    if local_name in {"fig", "table-wrap", "table"}:
        lines.extend(
            _render_jats_object(
                node,
                source_url=source_url,
                assets=assets,
                table_entries=table_entries,
                formula_renders=formula_renders,
            )
        )
        return True
    if local_name == "supplementary-material":
        content = _render_supplementary_materials(node, source_url)
        lines.extend(
            content[2:] or [render_inline_text(node, source_url=source_url), ""]
        )
        return True
    if local_name == "disp-formula":
        result = render_display_formula_result(node, source_url=source_url)
        if result.lines:
            formula_renders.append(result)
            owner = _element_id(node) or f"jats:formula:{len(assets) + 1}"
            for index, formula in enumerate(result.assets, 1):
                key = owner if len(result.assets) == 1 else f"{owner}:{index}"
                assets.append(dict(formula, key=key, anchor_key=key))
            lines.extend(result.lines)
        return True
    if local_name == "list":
        list_type = normalize_text(str(node.get("list-type") or "")).lower()
        lines.extend(
            _render_list(
                node,
                ordered=list_type in {"order", "ordered", "decimal"},
                source_url=source_url,
                render_contents=lambda item: _render_blocks(
                    _source_children(item),
                    heading_level=2,
                    source_url=source_url,
                    assets=assets,
                    table_entries=table_entries,
                    formula_renders=formula_renders,
                ),
            )
        )
        return True
    return False


def _pure_code_paragraph(paragraph: ET.Element) -> str | None:
    children = list(paragraph)
    if xml_local_name(paragraph.tag) != "p" or not children:
        return None
    if (paragraph.text or "").strip() or not all(
        xml_local_name(child.tag) in {"monospace", "break"}
        and not (child.tail or "").strip()
        for child in children
    ):
        return None
    return "".join(
        "\n" if xml_local_name(child.tag) == "break" else "".join(child.itertext())
        for child in children
    )


def _code_block(code: str) -> list[str]:
    fence = "`" * max(
        3, max((len(m[0]) + 1 for m in re.finditer(r"`+", code)), default=0)
    )
    return [fence, code, fence, ""]


def _render_paragraph_block(
    paragraph: ET.Element,
    *,
    source_url: str,
    assets: list[dict[str, Any]],
    table_entries: list[dict[str, Any]],
    formula_renders: list[FormulaRenderResult],
) -> list[str]:
    code = _pure_code_paragraph(paragraph)
    if code is not None:
        return _code_block(code)

    blocks = {
        n
        for n in paragraph.iter()
        if isinstance(n.tag, str) and xml_local_name(n.tag) in JATS_BLOCK_LOCAL_NAMES
    }

    def render_inline(node: ET.Element) -> str:
        start = len(formula_renders)
        text = render_inline_text(
            node,
            skip_local_names=JATS_BLOCK_LOCAL_NAMES,
            formula_renders=formula_renders,
            source_url=source_url,
        )
        for result in formula_renders[start:]:
            for formula in result.assets:
                key = f"jats:inline-formula:{len(assets) + 1}"
                assets.append(dict(formula, key=key, anchor_key=key))
        return text

    if not blocks:
        text = render_inline(paragraph)
        return [text, ""] if text else []

    lines: list[str] = []
    for piece in split_xml_inline_blocks(paragraph, blocks):
        if piece in blocks:
            _append_embedded_block(
                piece,
                lines=lines,
                source_url=source_url,
                assets=assets,
                table_entries=table_entries,
                formula_renders=formula_renders,
            )
            continue
        paragraph_parts = [_normalize_xml_character_data(piece.text)]
        for child in iter_children(piece):
            wrapper = ET.Element("p")
            tail = child.tail
            child.tail = None
            wrapper.append(child)
            paragraph_parts.append(render_inline(wrapper))
            paragraph_parts.append(_normalize_xml_character_data(tail))
        _flush_paragraph_parts(lines, paragraph_parts)
    return lines


def _render_list(
    node: ET.Element,
    *,
    ordered: bool,
    source_url: str,
    render_contents: Callable[[ET.Element], list[str]],
) -> list[str]:
    def children(parent: ET.Element) -> Iterator[ET.Element]:
        for child in _source_children(parent):
            if (
                xml_local_name(child.tag) != "list-item"
                and first_descendant(child, "list-item") is not None
            ):
                yield from children(child)
            else:
                yield child

    lines = []
    for is_items, group in groupby(
        children(node), lambda n: xml_local_name(n.tag) == "list-item"
    ):
        if not is_items:
            for child in group:
                lines.extend(render_contents(child))
            continue
        items = []
        has_labels = False
        for item in group:
            label = render_inline_text(
                first_child(item, "label"), source_url=source_url
            )
            if label:
                has_labels = True
                label = re.sub(r"^(\d{1,9})([.)])$", r"\1\\\2", label)
            content = "\n".join(render_contents(item)).strip()
            items.append(" ".join(filter(None, (label, content))))
        if node.get("list-type") == "simple":
            lines.extend(line for item in items if item for line in (item, ""))
        else:
            lines.extend(
                render_list(
                    MarkdownList(items=items, ordered=ordered and not has_labels)
                )
            )
    return lines


def _render_blocks(
    children: Iterable[ET.Element],
    *,
    heading_level: int,
    source_url: str,
    assets: list[dict[str, Any]],
    table_entries: list[dict[str, Any]],
    formula_renders: list[FormulaRenderResult],
) -> list[str]:
    lines: list[str] = []
    code_parts: list[str] = []
    for child in children:
        code = _pure_code_paragraph(child)
        if code is not None:
            code_parts.append(code)
            continue
        if code_parts:
            lines.extend(_code_block("\n".join(code_parts)))
            code_parts.clear()
        local_name = xml_local_name(child.tag)
        if local_name in {"title", "label"}:
            continue
        if local_name == "disp-quote":
            quote = _render_blocks(
                _source_children(child),
                heading_level=heading_level,
                source_url=source_url,
                assets=assets,
                table_entries=table_entries,
                formula_renders=formula_renders,
            )
            lines.extend(
                [
                    *(
                        f"> {line}".rstrip()
                        for line in normalize_lines(quote).strip().splitlines()
                    ),
                    "",
                ]
            )
            continue
        if local_name == "term":
            term = render_inline_text(child, source_url=source_url)
            if term:
                lines.extend([f"**{term}**", ""])
            continue
        if local_name == "sec":
            child_lines = _render_blocks(
                _source_children(child),
                heading_level=heading_level + 1,
                source_url=source_url,
                assets=assets,
                table_entries=table_entries,
                formula_renders=formula_renders,
            )
            heading = _heading_text(child)
            if heading and child_lines:
                lines.extend([f"{'#' * heading_level} {heading}", ""])
            lines.extend(child_lines)
            continue
        if local_name == "p":
            lines.extend(
                _render_paragraph_block(
                    child,
                    source_url=source_url,
                    assets=assets,
                    table_entries=table_entries,
                    formula_renders=formula_renders,
                )
            )
            continue
        if local_name in {"fig", "table-wrap", "table", "disp-formula"}:
            _append_embedded_block(
                child,
                lines=lines,
                source_url=source_url,
                assets=assets,
                table_entries=table_entries,
                formula_renders=formula_renders,
            )
            continue
        if local_name in {"supplementary-material", "inline-supplementary-material"}:
            continue
        if local_name == "list":
            list_type = normalize_text(str(child.get("list-type") or "")).lower()
            lines.extend(
                _render_list(
                    child,
                    ordered=list_type in {"order", "ordered", "decimal"},
                    source_url=source_url,
                    render_contents=lambda item: _render_blocks(
                        _source_children(item),
                        heading_level=heading_level,
                        source_url=source_url,
                        assets=assets,
                        table_entries=table_entries,
                        formula_renders=formula_renders,
                    ),
                )
            )
            continue
        if local_name in {"notes", "ack", "app"}:
            heading = normalize_text(child_text(child, "title")) or _note_heading(child)
            child_lines = _render_blocks(
                _source_children(child),
                heading_level=heading_level + 1,
                source_url=source_url,
                assets=assets,
                table_entries=table_entries,
                formula_renders=formula_renders,
            )
            if heading and child_lines:
                lines.extend([f"{'#' * heading_level} {heading}", ""])
            lines.extend(child_lines)
            continue
        lines.extend(
            _render_blocks(
                _source_children(child),
                heading_level=heading_level,
                source_url=source_url,
                assets=assets,
                table_entries=table_entries,
                formula_renders=formula_renders,
            )
        )
    if code_parts:
        lines.extend(_code_block("\n".join(code_parts)))
    return lines


def _source_children(parent: ET.Element) -> Iterator[ET.Element]:
    """Keep mixed character data and inline markup around structural children."""
    paragraph = ET.Element("p")
    paragraph.text = parent.text
    for child in iter_children(parent):
        if xml_local_name(child.tag) in {
            "italic",
            "bold",
            "ext-link",
            "xref",
            "sub",
            "sup",
            "inline-formula",
            "monospace",
            "named-content",
            "styled-content",
            "email",
            "break",
        }:
            paragraph.append(deepcopy(child))
            continue
        if len(paragraph) or (paragraph.text or "").strip():
            yield paragraph
        yield child
        paragraph = ET.Element("p")
        paragraph.text = child.tail
    if len(paragraph) or (paragraph.text or "").strip():
        yield paragraph

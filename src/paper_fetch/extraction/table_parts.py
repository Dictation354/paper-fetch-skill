"""Project a table part from physical cells and the independently stored grid."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from html import escape
from urllib.parse import urlsplit

from ..markdown.inline_tokens import code_span, escape_markdown_text
from ..models.render_map import Fragment
from ..models.segments import (
    CodeBlock,
    Inline,
    Link,
    ListBlock,
    MathInline,
    ObjectEmbed,
    Paragraph,
    RenderEmbed,
    Segment,
    Styled,
    Text,
    emphasis_in_word,
    render_inline,
    render_link,
    tighten_sup_sub,
    walk_content,
)
from .markdown_render.table_format import pipe_fragment
from .table_grid import Covered, ExplicitEmpty, Missing, Occupied, SourceCell, TablePart


def _embed(item: ObjectEmbed, resolve: RenderEmbed | None) -> Fragment:
    if resolve is None:
        raise ValueError("A table embed needs the document object registry")
    value = resolve(item)
    if isinstance(value, Fragment):
        return value
    if item.role in {"image", "formula"}:
        if not value or urlsplit(value).scheme not in {"", "http", "https"}:
            raise ValueError("Invalid table image reference")
        return Fragment(f'<img src="{escape(value)}" alt="">')
    return Fragment(value)


def _inline(
    items: tuple[Inline, ...], resolve: RenderEmbed | None, *, pipe: bool
) -> Fragment:
    parts: list[str | Fragment] = []
    for index, item in enumerate(items):
        if isinstance(item, Text):
            raw = (
                escape_markdown_text(item.value)
                if pipe
                else escape(item.value, quote=False)
            )
            parts.append(raw.replace("\n", "<br>"))
        elif isinstance(item, MathInline):
            # render_inline sees one formula at a time in a cell. Keep its
            # closing delimiter separate from the next formula's opener.
            if index and isinstance(items[index - 1], MathInline):
                parts.append(" ")
            latex = item.latex if pipe else escape(item.latex, quote=False)
            parts.append(
                render_inline((replace(item, latex=latex, display=False),), resolve)
            )
        elif isinstance(item, Link):
            if item.source.role == "anchor":
                parts.append(render_inline((item,), resolve))
                continue
            body = _inline(item.children, resolve, pipe=pipe)
            if not item.destination:
                parts.append(body)
                continue
            # An FTP citation is a link in the article, never a download request.
            if urlsplit(item.destination).scheme not in {
                "",
                "http",
                "https",
                "mailto",
                "ftp",
            }:
                raise ValueError("Invalid table link destination")
            parts.append(render_link(item, body, resolve, html=not pipe))
        elif isinstance(item, Styled):
            style = item.style
            if style == "code" and not all(isinstance(t, Text) for t in item.children):
                parts.append(render_inline((item,), resolve))
                continue
            if (
                pipe
                and style == "code"
                and all(isinstance(t, Text) for t in item.children)
            ):
                parts.append(
                    code_span(
                        "".join(t.value for t in item.children if isinstance(t, Text))
                    )
                )
                continue
            body = _inline(item.children, resolve, pipe=pipe)
            if style in {"sup", "sub"}:
                tighten_sup_sub(parts, style, body, items[index + 1 : index + 3])
            # CommonMark reads ***x*** as em > strong. Use an explicit outer
            # boundary when the entire strong span has the reverse nesting.
            strong_over_em = (
                style == "strong"
                and len(item.children) == 1
                and isinstance(item.children[0], Styled)
                and item.children[0].style == "em"
            )
            # Repeating the same Markdown delimiter inside a script can close
            # the outer emphasis early. Keep the outer boundary explicit.
            if (
                pipe
                and style in {"strong", "em"}
                and not strong_over_em
                and not emphasis_in_word(
                    parts, items[index + 1] if index + 1 < len(items) else None
                )
                and not any(
                    isinstance(child, Styled) and child.style == style
                    for child in walk_content(item.children)
                )
            ):
                marker = "**" if style == "strong" else "*"
                parts.append(body.wrap(marker, marker))
            else:
                parts.append(item.wrap_html(body))
        else:
            parts.append(_embed(item, resolve))
    return Fragment.join("", parts)


def _blocks(items: tuple[Segment, ...], resolve: RenderEmbed | None) -> Fragment:
    rendered: list[str | Fragment] = []
    for item in items:
        if isinstance(item, Paragraph):
            body = _inline(item.content, resolve, pipe=False)
            if item.source.role == "paragraph" or (
                len(items) > 1
                and item.source.role not in {"table_cell_text", "list_item_text"}
            ):
                body = body.wrap("<p>", "</p>")
            rendered.append(body)
        elif isinstance(item, ListBlock):
            markers = item.explicit_markers
            labelled = not item.ordered and any(markers)
            tag = "dl" if labelled else "ol" if item.ordered else "ul"
            rendered.append(f"<{tag}>")
            for i, children in enumerate(item.items):
                marker = markers[i] if markers else None
                body = _blocks(children, resolve)
                if labelled:
                    rendered.append(
                        body.wrap(f"<dt>{escape(marker or '')}</dt><dd>", "</dd>")
                    )
                elif marker and marker.endswith(".") and marker[:-1].isdecimal():
                    rendered.append(body.wrap(f'<li value="{marker[:-1]}">', "</li>"))
                else:
                    rendered.append(body.wrap(f"<li>{escape(marker or '')}", "</li>"))
            rendered.append(f"</{tag}>")
        elif isinstance(item, CodeBlock):
            rendered.append(item.as_html())
        else:
            rendered.append(_embed(item, resolve))
    return Fragment.join("", rendered)


def _spans(part: TablePart) -> dict[str, tuple[int, int]]:
    starts = {}
    spans = {}
    for r, row in enumerate(part.grid):
        for c, slot in enumerate(row):
            if isinstance(slot, (Occupied, ExplicitEmpty)):
                starts[slot.cell_id] = (r, c)
                spans[slot.cell_id] = (1, 1)
            elif isinstance(slot, Covered):
                key = slot.owner_cell_id
                y, x = starts[key]
                h, w = spans[key]
                spans[key] = max(h, r - y + 1), max(w, c - x + 1)
    return spans


def _pipe_cell(cell: SourceCell, resolve: RenderEmbed | None) -> Fragment:
    if not cell.content:
        return Fragment("")
    if len(cell.content) != 1 or not isinstance(cell.content[0], Paragraph):
        raise ValueError("A pipe cell cannot contain block structure")
    return _inline(cell.content[0].content, resolve, pipe=True)


def render_table_warning(part: TablePart) -> str:
    if part.status == "missing":
        return "The source table has no readable body."
    if part.status == "unresolved":
        return "The source rows and cells are shown in physical order because column assignments could not be verified."
    if part.format == "pipe_markdown":
        for index, row in enumerate(part.grid):
            missing = sum(isinstance(s, Missing) for s in row)
            if missing:
                return (
                    f"In the source table, data row {index} supplies {len(row) - missing} of {len(row)} cells, so "
                    "missing trailing cells are left blank."
                )
    return ""


def table_fragment(part: TablePart, *, resolve: RenderEmbed | None = None) -> Fragment:
    """Render only the body. Titles, notes and warnings are separate components."""
    if part.status == "missing":
        return Fragment("")
    unresolved = part.status == "unresolved"
    if part.format == "pipe_markdown" and not unresolved:
        matrix = [
            [_pipe_cell(c, resolve) for c in row]
            for group in part.groups
            for row in group.rows
        ]
        return pipe_fragment(matrix)
    sizes = {} if unresolved else _spans(part)
    table_key = f"{part.source.resource_id}:{part.source.node_path}:{part.part_id}"
    prefix = "pf-" + hashlib.sha256(table_key.encode()).hexdigest()[:16]
    cells = [c for g in part.groups for row in g.rows for c in row]
    required = {ref for cell in cells for ref in cell.headers}
    ids = {
        c.native_id: f"{prefix}-{n}"
        for n, c in enumerate(cells, 1)
        if c.native_id and c.native_id in required
    }
    result: list[str | Fragment] = [
        '<table data-grid-status="unresolved">' if unresolved else "<table>"
    ]
    for group in part.groups:
        if group.role not in {"thead", "tbody", "tfoot"}:
            raise ValueError("Invalid row group")
        result.append(f"<{group.role}>")
        for row in group.rows:
            fields = []
            for cell in row:
                tag = (
                    cell.tag
                    if cell.tag in {"th", "td"}
                    else ("th" if group.role == "thead" else "td")
                )
                attrs = {}
                if unresolved:
                    for key, value in (
                        ("rowspan", cell.declared_rowspan),
                        ("colspan", cell.declared_colspan),
                    ):
                        if value is not None:
                            attrs["data-source-" + key] = value
                else:
                    h, w = sizes[cell.cell_id]
                    if h > 1:
                        attrs["rowspan"] = str(h)
                    if w > 1:
                        attrs["colspan"] = str(w)
                    if cell.native_id in ids:
                        attrs["id"] = ids[cell.native_id]
                    if cell.headers:
                        attrs["headers"] = " ".join(ids[key] for key in cell.headers)
                if cell.scope in {"row", "col", "rowgroup", "colgroup"}:
                    attrs["scope"] = cell.scope
                props = "".join(f' {k}="{escape(v)}"' for k, v in attrs.items())
                fields.append(
                    _blocks(cell.content, resolve).wrap(f"<{tag}{props}>", f"</{tag}>")
                )
            result.append(Fragment.join("", fields).wrap("<tr>", "</tr>"))
        result.append(f"</{group.role}>")
    return Fragment.join("\n", [*result, "</table>"])

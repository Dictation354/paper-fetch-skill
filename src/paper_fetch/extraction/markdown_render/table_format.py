"""Canonical Markdown pipe table formatting helpers."""

from __future__ import annotations

import re

from ...markdown.math import normalize_prose_preserving_math
from ...models.render_map import Fragment
from ...utils import normalize_text


def normalize_table_cell_markdown_text(text: str) -> str:
    normalized = normalize_prose_preserving_math(text, normalize_text)
    # Pipe tables encode physical line breaks even inside opaque formulas.
    return normalized.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")


def escape_markdown_table_cell(text: str) -> str:
    return re.sub(
        r"(\\*)\|",
        lambda match: match[0] if len(match[1]) % 2 else match[1] + r"\|",
        normalize_table_cell_markdown_text(text),
    )


def _escape_cell(cell: Fragment) -> Fragment:
    original = cell.text
    # Escapes can shift links and their end boundaries within the same cell.
    for mark in cell.components:
        mark.start = len(escape_markdown_table_cell(original[: mark.start])) + int(
            mark.start > 0 and original[mark.start - 1].isspace()
        )
        mark.end = len(escape_markdown_table_cell(original[: mark.end]))
    cell.text = escape_markdown_table_cell(original)
    return cell


def pipe_fragment(matrix: list[list[Fragment]]) -> Fragment:
    width = max((len(row) for row in matrix), default=0)
    if not width:
        return Fragment("")
    rows = [
        [_escape_cell(c) for c in row] + [Fragment("") for _ in range(width - len(row))]
        for row in matrix
    ]
    widths = [max(3, max(len(row[i].text) for row in rows)) for i in range(width)]
    rows.insert(1, [Fragment("-" * n) for n in widths])

    def line(row: list[Fragment]) -> Fragment:
        return Fragment.join(
            " | ",
            (
                cell.wrap("", " " * (n - len(cell.text)))
                for cell, n in zip(row, widths, strict=True)
            ),
        ).wrap("| ", " |")

    return Fragment.join("\n", (line(row) for row in rows))

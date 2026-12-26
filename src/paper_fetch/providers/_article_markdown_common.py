"""Shared XML/text/path helpers for article Markdown rendering."""

from __future__ import annotations

import os
import re
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Iterator, Mapping, Sequence
from copy import deepcopy
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..extraction.markdown_render.figures import add_figure_once, render_figure_block
from ..extraction.markdown_render.tables import (
    add_table_once,
    normalize_table_cell_text,
    render_image_table_block,
    render_structured_table_block,
    render_table_block,
)
from ..extraction.table_grid import (
    NormalizedTable,
    TableConversionStatus,
    normalize_table,
)
from ..extraction.xml_nodes import (
    child_text,
    first_child,
    first_descendant,
    normalize_compact_text,
    xml_local_name,
)
from ..extraction.xml_tables import ParsedXmlTable, parse_xml_table_groups
from ..markdown.math import protect_markdown_math, restore_markdown_math
from ..utils import normalize_text

if TYPE_CHECKING:
    from ..extraction.xml_formulas import FormulaRenderResult
    from ..models.schema import SemanticLosses


XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
XLINK_TITLE = "{http://www.w3.org/1999/xlink}title"

__all__ = [
    "XLINK_HREF",
    "XLINK_TITLE",
    "add_figure_once",
    "add_table_once",
    "child_text",
    "fallback_table_heading",
    "first_child",
    "first_descendant",
    "iter_children",
    "iter_descendants",
    "normalize_compact_text",
    "normalize_inline_markup_text",
    "normalize_lines",
    "normalize_table_cell_text",
    "normalize_text",
    "parse_table_groups",
    "path_relative_to",
    "render_figure_block",
    "render_image_table_block",
    "render_inline_text",
    "render_orcid",
    "render_structured_table_block",
    "render_table_block",
    "split_xml_inline_blocks",
    "structured_table_fields",
    "table_conversion_note",
    "xml_conversion_diagnostics",
    "xml_local_name",
]


def _normalize_xml_character_data(value: str | None) -> str:
    """Normalize XML text without letting literal stars become Markdown emphasis."""
    from ..markdown.inline_tokens import escape_markdown_text

    return escape_markdown_text(re.sub(r"[ \t\r\n]+", " ", value or ""))


def _render_xml_tail(child: ET.Element) -> str:
    tail = child.tail or ""
    wrapped_url = _wrapped_xml_url(child)
    if wrapped_url:
        href, suffix = wrapped_url
        tail = tail.lstrip()[len(suffix) :]
    normalized = _normalize_xml_character_data(tail)
    return normalized


def _wrapped_xml_url(node: ET.Element) -> tuple[str, str] | None:
    if not isinstance(node.tag, str) or xml_local_name(node.tag) != "ext-link":
        return None
    label = normalize_text("".join(node.itertext()))
    href = node.get(XLINK_HREF) or node.get("href") or ""
    if label.startswith(("https://", "http://")) and href.startswith(label):
        suffix = href[len(label) :]
        if suffix and (node.tail or "").lstrip().startswith(suffix):
            return href, suffix
    return None


def iter_children(
    element: ET.Element | None, local_name: str | None = None
) -> list[ET.Element]:
    if element is None:
        return []
    return [
        child
        for child in list(element)
        if isinstance(child.tag, str)
        and (local_name is None or xml_local_name(child.tag) == local_name)
    ]


def iter_descendants(element: ET.Element | None, local_name: str) -> list[ET.Element]:
    if element is None:
        return []
    return [
        node
        for node in element.iter()
        if isinstance(node.tag, str) and xml_local_name(node.tag) == local_name
    ]


def split_xml_inline_blocks(
    node: ET.Element, blocks: set[ET.Element]
) -> Iterator[ET.Element]:
    # A wrapper can contain formatted text on both sides of a block.
    inline = ET.Element(node.tag, node.attrib)
    inline.text = node.text
    for child in node:
        if not isinstance(child.tag, str):
            if len(inline):
                inline[-1].tail = (inline[-1].tail or "") + (child.tail or "")
            else:
                inline.text = (inline.text or "") + (child.tail or "")
            continue
        if child in blocks:
            pieces = iter((child,))
        elif not blocks.isdisjoint(child.iter()):
            pieces = split_xml_inline_blocks(child, blocks)
        else:
            inline.append(deepcopy(child))
            continue
        for piece in pieces:
            if piece in blocks:
                if inline.text or len(inline):
                    yield inline
                yield piece
                inline = ET.Element(node.tag, node.attrib)
            else:
                inline.append(piece)
        if len(inline):
            inline[-1].tail = child.tail
        else:
            inline.text = child.tail
    if inline.text or len(inline):
        yield inline


def normalize_inline_markup_text(value: str | None) -> str:
    text, protected = protect_markdown_math(value or "")
    text = normalize_text(text)
    if not text:
        return ""

    text = re.sub(r"\s*(<(?:sub|sup)>)\s*", r"\1", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+</(sub|sup)>", r"</\1>", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+(<(?:sub|sup)>)", r"\1", text, flags=re.IGNORECASE)
    text = re.sub(r"(</(?:sub|sup)>)\s*\n\s*", r"\1 ", text, flags=re.IGNORECASE)
    text = re.sub(
        r"(</(?:sub|sup)>)\s+([,.;:%\]\}\+\)])", r"\1\2", text, flags=re.IGNORECASE
    )
    text = re.sub(r"\s*\n\s*([,.;:%\]\}\)])", r"\1", text)
    text = re.sub(r"([(\[{])\s*\n\s*", r"\1", text)
    text = re.sub(r"(?<=[A-Za-z0-9>])\s*\n\s*(?=[A-Za-z0-9*_<])", " ", text)
    return restore_markdown_math(text.strip(), protected)


def join_xml_inline_parts(parts: list[str]) -> str:
    text = ""
    for part in parts:
        if text.endswith("$") and part.startswith("$"):
            text += " "
        text += part
    return text


def render_orcid(value: str) -> str:
    match = re.fullmatch(
        r"(?:https?://orcid\.org/)?(\d{4}-\d{4}-\d{4}-\d{3}[\dX])", value
    )
    if not match:
        return ""
    url = value if value.startswith("http") else f"https://orcid.org/{value}"
    return f"[ORCID {match[1]}]({url})"


def render_inline_text(
    element: ET.Element | None,
    *,
    skip_local_names: set[str] | None = None,
    formula_renders: list[Any] | None = None,
    source_url: str = "",
) -> str:
    if element is None:
        return ""

    from ..extraction.xml_formulas import (
        formula_inline_markdown,
        render_inline_formula_result,
        render_mathml_formula_result,
        render_tex_formula_result,
    )

    skip_names = skip_local_names or set()
    parts: list[str] = []

    def visit(node: ET.Element) -> None:
        if node.text:
            parts.append(_normalize_xml_character_data(node.text))

        children = list(node)
        for index, child in enumerate(children):
            next_child = children[index + 1] if index + 1 < len(children) else None
            if not isinstance(child.tag, str):
                if child.tail:
                    parts.append(_render_xml_tail(child))
                continue

            local_name = xml_local_name(child.tag)
            if local_name in {"name", "string-name", "etal"} and index:
                previous_author = children[index - 1]
                if (
                    xml_local_name(previous_author.tag) in {"name", "string-name"}
                    and not (previous_author.tail or "").strip()
                ):
                    while parts and not parts[-1].strip():
                        parts.pop()
                    if parts:
                        parts[-1] = parts[-1].rstrip()
                    parts.append(", ")
            if (
                xml_local_name(node.tag)
                in {"string-name", "name", "person-group", "element-citation"}
                and local_name
                in {
                    "name",
                    "surname",
                    "given-names",
                    "suffix",
                    "etal",
                    "article-title",
                    "source",
                    "year",
                    "volume",
                    "issue",
                    "fpage",
                    "lpage",
                    "pub-id",
                    "publisher-name",
                    "publisher-loc",
                }
                and parts
                and not parts[-1][-1:].isspace()
            ):
                parts.append(" ")
            if child.get("data-paper-fetch-markdown") is not None:
                parts.append(child.text or "")
                if child.tail:
                    parts.append(_render_xml_tail(child))
                continue
            if local_name in skip_names:
                if child.tail:
                    parts.append(_render_xml_tail(child))
                continue
            if local_name == "math":
                formula_result = render_mathml_formula_result(
                    child,
                    display_mode=False,
                )
                if formula_renders is not None:
                    formula_renders.append(formula_result)
                rendered_formula = formula_inline_markdown(formula_result)
                if rendered_formula:
                    parts.append(rendered_formula)
            elif local_name == "inline-formula":
                formula_result = render_inline_formula_result(
                    child,
                    source_url=source_url,
                )
                if formula_renders is not None:
                    formula_renders.append(formula_result)
                rendered_formula = formula_inline_markdown(formula_result)
                if rendered_formula:
                    parts.append(rendered_formula)
            elif local_name == "tex-math":
                formula_result = render_tex_formula_result(child)
                if formula_renders is not None:
                    formula_renders.append(formula_result)
                rendered_formula = formula_inline_markdown(formula_result)
                if rendered_formula:
                    parts.append(rendered_formula)
            if local_name == "sup":
                parts.append(
                    "<sup>"
                    f"{render_inline_text(child, skip_local_names=skip_names, formula_renders=formula_renders, source_url=source_url)}"
                    "</sup>"
                )
            elif local_name in {"sub", "inf"}:
                parts.append(
                    "<sub>"
                    f"{render_inline_text(child, skip_local_names=skip_names, formula_renders=formula_renders, source_url=source_url)}"
                    "</sub>"
                )
            elif local_name in {"monospace", "code", "preformat"}:
                from ..markdown.inline_tokens import code_span

                parts.append(code_span("".join(child.itertext())))
            elif local_name == "etal":
                parts.append(
                    "et al" if (child.tail or "").lstrip().startswith(".") else "et al."
                )
            elif local_name in {"bold", "italic"}:
                body = render_inline_text(
                    child,
                    skip_local_names=skip_names,
                    formula_renders=formula_renders,
                    source_url=source_url,
                )
                previous = node.text if index == 0 else children[index - 1].tail
                adjacent = (
                    next_child is not None
                    and xml_local_name(next_child.tag) in {"italic", "bold"}
                    and not (child.tail or "").strip()
                )
                nested = any(
                    xml_local_name(n.tag) in {"bold", "italic"}
                    for n in child.iter()
                    if n is not child and isinstance(n.tag, str)
                )
                in_word = bool(previous and previous[-1:].isalnum()) or bool(
                    child.tail and child.tail[:1].isalnum()
                )
                tag = "strong" if local_name == "bold" else "em"
                marker = "**" if local_name == "bold" else "*"
                parts.append(
                    f"<{tag}>{body}</{tag}>"
                    if adjacent or nested or in_word
                    else f"{marker}{body}{marker}"
                )
                if "".join(child.itertext())[-1:].isspace():
                    parts.append(" ")
            elif local_name in {"break", "br"}:
                parts.append("<br>")
            elif local_name == "ext-link" and (wrapped_url := _wrapped_xml_url(child)):
                parts.append(wrapped_url[0])
            elif (href := child.get(XLINK_HREF) or child.get("href")) and (
                local_name == "ext-link"
                or (local_name == "email" and href.startswith("mailto:"))
            ):
                href = (
                    "https://doi.org/" + href.removeprefix("info:doi/")
                    if href.startswith("info:doi/")
                    else urllib.parse.urljoin(source_url, href)
                )
                label = render_inline_text(
                    child,
                    skip_local_names=skip_names,
                    formula_renders=formula_renders,
                    source_url=source_url,
                )
                parts.append(f"[{label}]({href})")
            elif local_name in {"math", "inline-formula", "tex-math"}:
                pass
            else:
                visit(child)

            if child.tail:
                tail = _render_xml_tail(child)
                if tail.lstrip().startswith("."):
                    if local_name == "etal":
                        tail = tail.lstrip()
                    elif (
                        local_name == "person-group"
                        and len(child)
                        and xml_local_name(child[-1].tag) == "etal"
                        and not (child[-1].tail or "").strip()
                    ):
                        # The outer citation supplies the period after its last author.
                        while parts and not parts[-1].strip():
                            parts.pop()
                        tail = tail.lstrip()[1:]
                parts.append(tail)

    visit(element)
    return normalize_inline_markup_text(join_xml_inline_parts(parts))


def path_relative_to(base_dir: Path, target_path: str | Path) -> str:
    relative = Path(os.path.relpath(Path(target_path), start=base_dir))
    return urllib.parse.quote(relative.as_posix(), safe="/._-")


def fallback_table_heading(raw_value: str | None) -> str:
    normalized = normalize_text(raw_value)
    if not normalized:
        return "Table"
    match = re.fullmatch(r"tab(?:le)?[_\s-]*([0-9]+)", normalized, flags=re.IGNORECASE)
    if match:
        return f"Table {match.group(1)}"
    return normalized


def parse_table_groups(table: ET.Element) -> tuple[ParsedXmlTable, ...]:
    return parse_xml_table_groups(
        table,
        render_cell_text=lambda cell: normalize_table_cell_text(
            render_inline_text(cell)
        ),
    )


def _table_group_fields(group: NormalizedTable) -> dict[str, Any]:
    fallback = group.status in {
        TableConversionStatus.FALLBACK,
        TableConversionStatus.SEMANTIC_LOSS,
    }
    fields: dict[str, Any] = {
        "table_render_kind": "structured_list" if fallback else "structured",
        "headers": list(group.headers),
        "rows": [list(row) for row in group.rows],
    }
    if group.prefix_rows:
        fields["_table_prefix_rows"] = list(group.prefix_rows)
    return fields


def structured_table_fields(parsed_groups: Iterable[ParsedXmlTable]) -> dict[str, Any]:
    groups = []
    notes: list[str] = []
    degraded = 0
    for parsed in parsed_groups:
        group = normalize_table(
            parsed.rows,
            declared_width=parsed.declared_width,
            header_row_indices=tuple(
                i for i, row in enumerate(parsed.rows) if row.role == "header"
            ),
            reasons=parsed.reasons,
        )
        if not group.rows and not any(group.headers):
            continue
        groups.append(_table_group_fields(group))
        if group.layout_degraded:
            degraded += 1
            note = table_conversion_note(group.status)
            if note and note not in notes:
                notes.append(note)
    if not groups:
        return {}
    fields = groups[0].copy()
    if len(groups) > 1:
        fields.pop("_table_prefix_rows", None)
        fields.update(table_render_kind="grouped", _table_groups=groups)
    fields["_table_fallback_count"] = sum(
        g["table_render_kind"] == "structured_list" for g in groups
    )
    fields["_table_layout_degraded_count"] = degraded
    if notes:
        fields.update(lossy_message=notes[0], conversion_notes=notes)
    return fields


def table_conversion_note(status: TableConversionStatus) -> str | None:
    """Return a user-facing note only when table conversion really degraded."""

    if status == TableConversionStatus.LAYOUT_DEGRADED:
        return (
            "Source table span or column metadata was invalid or inconsistent and "
            "was repaired during Markdown conversion; cell text was retained, but "
            "the source layout could not be verified exactly."
        )
    if status == TableConversionStatus.FALLBACK:
        return (
            "Irregular table structure could not be represented as a reliable "
            "Markdown grid; cell text was retained as a readable list."
        )
    if status == TableConversionStatus.SEMANTIC_LOSS:
        return "Some table content could not be preserved during Markdown conversion."
    return None


def _table_entry_semantic_count(
    entry: Mapping[str, Any],
    field: str,
) -> int:
    """Read a current non-negative internal table quality count."""

    value = entry.get(field)
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return max(value, 0)
    return 0


def normalize_lines(lines: list[str]) -> str:
    cleaned: list[str] = []
    previous_blank = False
    for line in lines:
        text = line.rstrip()
        if not text:
            if previous_blank:
                continue
            cleaned.append("")
            previous_blank = True
            continue
        cleaned.append(text)
        previous_blank = False
    return "\n".join(cleaned).strip() + "\n"


def xml_conversion_diagnostics(
    table_entries: Sequence[Mapping[str, Any]],
    formula_renders: Sequence[FormulaRenderResult],
) -> tuple[SemanticLosses, list[str]]:
    from ..formula.validation import capture_formula_diagnostics
    from ..models.schema import SemanticLosses

    notes: list[str] = []
    seen: set[tuple[str, str]] = set()

    for entry in table_entries:
        heading = normalize_text(str(entry.get("heading") or ""))
        messages = []
        for message in [
            *(entry.get("conversion_notes") or []),
            entry.get("lossy_message"),
            entry.get("fallback_message"),
        ]:
            if message is None:
                continue
            normalized_message = normalize_text(str(message))
            if normalized_message:
                messages.append(normalized_message)
        for message in messages:
            key = (heading, message)
            if key in seen:
                continue
            seen.add(key)
            if heading:
                notes.append(f"- {heading}: {message}")
            else:
                notes.append(f"- {message}")

    for formula in formula_renders:
        normalized = normalize_text(formula.note)
        if not normalized:
            continue
        key = ("", normalized)
        if key in seen:
            continue
        seen.add(key)
        notes.append(f"- {normalized}")

    losses = SemanticLosses(
        table_fallback_count=sum(
            _table_entry_semantic_count(entry, "_table_fallback_count")
            for entry in table_entries
        ),
        table_layout_degraded_count=sum(
            _table_entry_semantic_count(entry, "_table_layout_degraded_count")
            for entry in table_entries
        ),
        formula_fallback_count=sum(
            result.fallback_kind == "fallback" for result in formula_renders
        ),
        formula_missing_count=sum(
            result.fallback_kind == "missing" for result in formula_renders
        ),
    )
    capture_formula_diagnostics(losses)
    return losses, notes

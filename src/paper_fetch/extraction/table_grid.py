"""Physical table cells, immutable logical slots and table projections."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from itertools import count
from typing import Any, Final, Literal, TypeAlias, cast
from xml.etree.ElementTree import Element

from bs4 import Tag

from ..models.segments import (
    Inline,
    Link,
    MathInline,
    ObjectEmbed,
    Paragraph,
    Segment,
    SourceRef,
    Styled,
    segment_from_payload,
)
from .source_ledger import child_elements, local_name

MAX_TABLE_ROWS: Final = 1_000
MAX_TABLE_COLUMNS: Final = 256
MAX_TABLE_SLOTS: Final = 100_000


@dataclass(frozen=True, slots=True)
class SourceCell:
    cell_id: str
    source: SourceRef
    tag: Literal["th", "td", "entry", "entrytbl"]
    content: tuple[Segment, ...]
    declared_rowspan: str | None = None
    declared_colspan: str | None = None
    scope: str | None = None
    headers: tuple[str, ...] = ()
    colname: str | None = None
    namest: str | None = None
    nameend: str | None = None
    morerows: str | None = None
    spanname: str | None = None
    native_id: str | None = None


@dataclass(frozen=True, slots=True)
class RowGroup:
    source: SourceRef
    role: Literal["thead", "tbody", "tfoot"]
    rows: tuple[tuple[SourceCell, ...], ...]


@dataclass(frozen=True, slots=True)
class ColumnSpec:
    colname: str | None
    colnum: str | None = None


@dataclass(frozen=True, slots=True)
class SpanSpec:
    spanname: str | None
    namest: str | None
    nameend: str | None


@dataclass(frozen=True, slots=True)
class Occupied:
    cell_id: str
    type: Literal["occupied"] = field(default="occupied", init=False)


@dataclass(frozen=True, slots=True)
class ExplicitEmpty:
    cell_id: str
    type: Literal["explicit_empty"] = field(default="explicit_empty", init=False)


@dataclass(frozen=True, slots=True)
class Covered:
    owner_cell_id: str
    type: Literal["covered"] = field(default="covered", init=False)


@dataclass(frozen=True, slots=True)
class Missing:
    type: Literal["missing"] = field(default="missing", init=False)


@dataclass(frozen=True, slots=True)
class Unknown:
    reason: str
    type: Literal["unknown"] = field(default="unknown", init=False)


CellSlot: TypeAlias = Occupied | ExplicitEmpty | Covered | Missing | Unknown


@dataclass(frozen=True, slots=True)
class TablePart:
    """One native grid. Cell references are local to this part."""

    part_id: str
    source: SourceRef
    groups: tuple[RowGroup, ...]
    grid: tuple[tuple[CellSlot, ...], ...]
    status: Literal["exact", "normalized", "unresolved", "missing"]
    reasons: tuple[str, ...]
    format: Literal["pipe_markdown", "semantic_html"]
    declared_cols: str | None = None
    columns: tuple[ColumnSpec, ...] = ()
    spans: tuple[SpanSpec, ...] = ()


def _slot_from_payload(value: Mapping[str, Any]) -> CellSlot:
    match value["type"]:
        case "occupied":
            return Occupied(value["cell_id"])
        case "explicit_empty":
            return ExplicitEmpty(value["cell_id"])
        case "covered":
            return Covered(value["owner_cell_id"])
        case "missing":
            return Missing()
        case "unknown":
            return Unknown(value["reason"])
    raise ValueError("Unknown table slot type")


def table_part_from_payload(value: Mapping[str, Any]) -> TablePart:
    """Read the persisted source and slot views without regenerating either."""

    def cell(raw: Mapping[str, Any]) -> SourceCell:
        return SourceCell(
            **{
                **raw,
                "source": SourceRef(**raw["source"]),
                "headers": tuple(raw["headers"]),
                "content": tuple(segment_from_payload(s) for s in raw["content"]),
            }
        )

    groups = tuple(
        RowGroup(
            source=SourceRef(**g["source"]),
            role=g["role"],
            rows=tuple(tuple(cell(c) for c in row) for row in g["rows"]),
        )
        for g in value["groups"]
    )
    return TablePart(
        part_id=value["part_id"],
        source=SourceRef(**value["source"]),
        groups=groups,
        grid=tuple(tuple(_slot_from_payload(s) for s in row) for row in value["grid"]),
        status=value["status"],
        reasons=tuple(value["reasons"]),
        format=value["format"],
        declared_cols=value["declared_cols"],
        columns=tuple(ColumnSpec(**c) for c in value["columns"]),
        spans=tuple(SpanSpec(**s) for s in value["spans"]),
    )


_Node: TypeAlias = Tag | Element
_ReadCell: TypeAlias = Callable[[_Node, SourceRef], tuple[Segment, ...]]
_MAPPING = "table_column_mapping_unresolved"


def _attr(node: _Node, key: str) -> str | None:
    value = node.get(key)
    return " ".join(value) if isinstance(value, list) else value


def _native_parts(node: _Node, path: str) -> Iterator[tuple[str, _Node]]:
    """Find native grids in one source object. Cell embeds own their own grids."""
    if local_name(node) in {"table", "tgroup", "entrytbl"}:
        groups = [
            (p, c)
            for p, c in child_elements(node, path, marked=True)
            if local_name(c) == "tgroup"
        ]
        yield from groups or [(path, node)]
        return
    for location, child in child_elements(node, path, marked=True):
        yield from _native_parts(child, location)


def _row_groups(
    node: _Node, source: SourceRef, read_cell: _ReadCell
) -> Iterator[RowGroup]:
    sequence = count(1)

    def row(path: str, line: _Node) -> Iterator[SourceCell]:
        for location, cell in child_elements(line, path, marked=True):
            tag = local_name(cell)
            if tag not in {"td", "th", "entry", "entrytbl"}:
                continue
            ref = SourceRef(source.resource_id, location, "table_cell")
            yield SourceCell(
                cell_id=f"c{next(sequence)}",
                source=ref,
                tag=cast(Literal["th", "td", "entry", "entrytbl"], tag),
                content=read_cell(cell, ref),
                declared_rowspan=_attr(cell, "rowspan"),
                declared_colspan=_attr(cell, "colspan"),
                scope=_attr(cell, "scope"),
                headers=tuple((_attr(cell, "headers") or "").split()),
                native_id=_attr(cell, "id")
                or _attr(cell, "{http://www.w3.org/XML/1998/namespace}id"),
                colname=_attr(cell, "colname"),
                namest=_attr(cell, "namest"),
                nameend=_attr(cell, "nameend"),
                morerows=_attr(cell, "morerows"),
                spanname=_attr(cell, "spanname"),
            )

    direct: list[tuple[SourceCell, ...]] = []
    first = ""
    for path, child in child_elements(node, source.node_path, marked=True):
        role = local_name(child)
        if role in {"tr", "row"}:
            if not direct:
                first = path
            direct.append(tuple(row(path, child)))
            continue
        if direct:
            yield RowGroup(
                SourceRef(source.resource_id, first, "row_group"),
                "tbody",
                tuple(direct),
            )
            direct.clear()
        if role in {"thead", "tbody", "tfoot"}:
            rows = tuple(
                tuple(row(p, r))
                for p, r in child_elements(child, path, marked=True)
                if local_name(r) in {"tr", "row"}
            )
            yield RowGroup(
                SourceRef(source.resource_id, path, "row_group"),
                cast(Literal["thead", "tbody", "tfoot"], role),
                rows,
            )
    if direct:
        yield RowGroup(
            SourceRef(source.resource_id, first, "row_group"), "tbody", tuple(direct)
        )


def _number(value: str | None, default: int) -> int:
    if value is None:
        return default
    digits = value.strip().lstrip("0") or ("0" if value.strip() else "")
    if not digits.isdecimal():
        return -1
    return int(digits) if len(digits) < 6 else MAX_TABLE_SLOTS + 1


def _cals_columns(
    part: TablePart, width: int, issues: set[str]
) -> dict[str, tuple[int, int]]:
    """Resolve named column intervals within this single tgroup."""
    names: dict[str, tuple[int, int]] = {}
    cursor = 0
    for col in part.columns:
        index = _number(col.colnum, cursor + 1) - 1
        if not cursor <= index < width or col.colname in names:
            issues.add("invalid_column_spec")
        if col.colname:
            names[col.colname] = (index, index + 1)
        cursor = index + 1
    for span in part.spans:
        left = names.get(span.namest or "")
        right = names.get(span.nameend or "")
        if (
            not span.spanname
            or span.spanname in names
            or not left
            or not right
            or left[0] >= right[1]
        ):
            issues.add("invalid_column_spec")
        else:
            names[span.spanname] = (left[0], right[1])
    return names


def _has_embed(items: tuple[Inline, ...]) -> bool:
    return any(
        isinstance(item, ObjectEmbed)
        or isinstance(item, MathInline)
        and item.display
        or isinstance(item, (Link, Styled))
        and _has_embed(item.children)
        for item in items
    )


def _pipe_layout(groups: tuple[RowGroup, ...]) -> bool:
    if [g.role for g in groups] not in [["thead"], ["thead", "tbody"], ["tbody"]]:
        return False
    first = groups[0]
    if first.role == "thead":
        if len(first.rows) != 1:
            return False
    elif (
        not first.rows or not first.rows[0] or any(c.tag != "th" for c in first.rows[0])
    ):
        return False
    for ri, row in enumerate(r for group in groups for r in group.rows):
        for ci, cell in enumerate(row):
            if (
                cell.headers
                or cell.scope
                and not (
                    cell.tag == "th"
                    and (
                        cell.scope == "col"
                        and ri == 0
                        or cell.scope == "row"
                        and ri > 0
                        and ci == 0
                    )
                )
            ):
                return False
            if cell.content and (
                len(cell.content) != 1
                or not isinstance(cell.content[0], Paragraph)
                or _has_embed(cell.content[0].content)
            ):
                return False
    return True


def _expand_grid(
    part: TablePart, *, cals: bool, allow_missing_trailing_cell: bool
) -> TablePart:
    """Assign each physical cell once and retain its owner at every covered slot."""
    rows = [r for group in part.groups for r in group.rows]
    cells = [cell for row in rows for cell in row]
    if not cells:
        return replace(part, status="missing", reasons=("table_body_missing",))
    width = _number(part.declared_cols, -1) if cals else 0
    issues: set[str] = set()
    if cals and width < 1:
        issues.add("invalid_declared_width")
    names = _cals_columns(part, width, issues) if cals else {}
    ids = Counter(c.native_id for c in cells if c.native_id)
    heads = {c.native_id for c in cells if c.tag == "th"}
    if any(
        c.scope not in {None, "row", "col", "rowgroup", "colgroup"}
        or any(ids[ref] != 1 or ref not in heads for ref in c.headers)
        for c in cells
    ):
        issues.add("invalid_header_reference")
    limit = ("dimension_limit", _MAPPING)
    if (
        len(rows) > MAX_TABLE_ROWS
        or width > MAX_TABLE_COLUMNS
        or width * len(rows) > MAX_TABLE_SLOTS
    ):
        return replace(part, reasons=limit)
    grid: dict[tuple[int, int], CellSlot] = {}
    ri = 0
    clamped = False
    simple = True
    for group in part.groups:
        end = ri + len(group.rows)
        for row in group.rows:
            col = 0
            for cell in row:
                while (ri, col) in grid:
                    col += 1
                h = _number(cell.declared_rowspan, 1)
                w = _number(cell.declared_colspan, 1)
                if cals:
                    h = _number(cell.morerows, 0) + 1
                    start = cell.spanname or cell.namest or cell.colname
                    if cell.spanname and (cell.namest or cell.colname or cell.nameend):
                        issues.add("invalid_column_spec")
                    if cell.nameend and not start:
                        issues.add("unknown_column_name")
                    if start:
                        left = names.get(start)
                        right = names.get(cell.nameend or start)
                        if not left or not right:
                            issues.add("unknown_column_name")
                        else:
                            if left[0] < col:
                                issues.add("overlapping_span")
                            col, w = left[0], right[1] - left[0]
                    if ri + h > end or col + w > width:
                        issues.add("span_out_of_bounds")
                else:
                    simple &= (h, w) == (1, 1)
                    clamped |= h > end - ri
                    if not h or h > end - ri:
                        h = end - ri
                if h < 1 or w < 1 or col < 0:
                    issues.add("invalid_span")
                    h, w, col = 1, 1, max(0, col)
                if (col + w) > MAX_TABLE_COLUMNS or (col + w) * len(
                    rows
                ) > MAX_TABLE_SLOTS:
                    return replace(part, reasons=limit)
                width = max(width, col + w)
                for y in range(ri, min(ri + h, end)):
                    for x in range(col, col + w):
                        pos = y, x
                        if pos in grid:
                            issues.add("overlapping_span")
                            grid[pos] = Unknown("overlapping_span")
                        elif y == ri and x == col:
                            grid[pos] = (
                                Occupied(cell.cell_id)
                                if cell.content
                                else ExplicitEmpty(cell.cell_id)
                            )
                        else:
                            grid[pos] = Covered(cell.cell_id)
                col += w
            ri += 1

    matrix = tuple(
        tuple(grid.get((r, c), Missing()) for c in range(width))
        for r in range(len(rows))
    )
    embedded = any(
        key in part.source.node_path
        for key in ("/td[", "/th[", "/entry[", "/entrytbl[")
    )
    pipe = (
        not embedded
        and _pipe_layout(part.groups)
        and not any(isinstance(slot, Covered) for slot in grid.values())
    )
    trailing = False
    if len(grid) != width * len(rows):
        trailing = (
            allow_missing_trailing_cell
            and not cals
            and simple
            and pipe
            and width > 1
            and len(rows) > 1
            and len(grid) == width * len(rows) - 1
            and isinstance(matrix[-1][-1], Missing)
        )
        if not trailing:
            issues.add("ragged_grid")
    if issues:
        return replace(part, grid=matrix, reasons=(*sorted(issues), _MAPPING))
    reasons = (
        ("rowspan_clamped_to_row_group",)
        if clamped
        else ("source_trailing_cell_missing",)
        if trailing
        else ()
    )
    return replace(
        part,
        grid=matrix,
        status="normalized" if reasons else "exact",
        reasons=reasons,
        format="pipe_markdown" if pipe else "semantic_html",
    )


def table_parts(
    node: _Node,
    *,
    source: SourceRef,
    read_cell: _ReadCell,
    provider: str = "",
    first_part: int = 1,
) -> tuple[TablePart, ...]:
    """Read one original HTML/XML table object, including all independent grids."""
    from ..providers._registry import optional_provider_bundle

    bundle = optional_provider_bundle(provider)
    parts = []
    for index, (path, native) in enumerate(
        _native_parts(node, source.node_path), first_part
    ):
        ref = SourceRef(source.resource_id, path, "table_body")
        cals = local_name(native) in {"tgroup", "entrytbl"}
        definitions = (
            [c for _, c in child_elements(native, path, marked=True)] if cals else []
        )
        part = TablePart(
            part_id=f"part-{index}",
            source=ref,
            groups=tuple(_row_groups(native, ref, read_cell)),
            grid=(),
            status="unresolved",
            reasons=(),
            format="semantic_html",
            declared_cols=_attr(native, "cols") if cals else None,
            columns=tuple(
                ColumnSpec(_attr(c, "colname"), _attr(c, "colnum"))
                for c in definitions
                if local_name(c) == "colspec"
            ),
            spans=tuple(
                SpanSpec(_attr(c, "spanname"), _attr(c, "namest"), _attr(c, "nameend"))
                for c in definitions
                if local_name(c) == "spanspec"
            ),
        )
        parts.append(
            _expand_grid(
                part,
                cals=cals,
                allow_missing_trailing_cell=bool(
                    bundle and bundle.allow_missing_trailing_cell
                ),
            )
        )
    return tuple(parts)

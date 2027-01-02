"""Check unmodified table declarations against IR, then IR against frozen bytes."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from itertools import zip_longest
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from xml.etree.ElementTree import Element

from bs4 import BeautifulSoup, NavigableString, Tag

from paper_fetch.extraction.table_grid import (
    MAX_TABLE_COLUMNS,
    MAX_TABLE_ROWS,
    MAX_TABLE_SLOTS,
    Covered,
    ExplicitEmpty,
    Missing,
    Occupied,
    SourceCell,
    TablePart,
)
from paper_fetch.models.objects import ObjectRegistry, PaperObject
from paper_fetch.models.segments import (
    Link,
    MathInline,
    ObjectEmbed,
    Paragraph,
    Segment,
    SourceRef,
    Styled,
)

from .fidelity import Checks
from .fidelity_templates import latexml_grid
from .inline_fidelity import (
    Event,
    Node,
    XmlTargets,
    _attr,
    _items,
    _name,
    check_content,
    inside_source,
    markdown_events,
    model_events,
    normalized,
    rendered_events,
    source_events,
)

_MAPPING = "table_column_mapping_unresolved"
_FROZEN = "artifact_semantics_mismatch"
_GROUPS = {"thead", "tbody", "tfoot"}


@dataclass(frozen=True, slots=True)
class TableExpectation:
    """A read-only reference to one native grid, before selection or cleaning."""

    node: Node
    source: SourceRef
    source_url: str
    provider: str


def _children(node: Node) -> Iterator[Node]:
    return (c for c in _items(node) if not isinstance(c, str))


def _positions(node: Node, path: str) -> Iterator[tuple[str, Node]]:
    counts: Counter[str] = Counter()
    for child in _children(node):
        tag = _name(child)
        counts[tag] += 1
        yield f"{path}/{tag}[{counts[tag]}]", child


def observe_table(
    node: Node, *, source: SourceRef | str, source_url: str = "", provider: str = ""
) -> tuple[TableExpectation, ...]:
    """List top-level table obligations. Nested tables belong to individual cells."""
    ref = (
        source
        if isinstance(source, SourceRef)
        else SourceRef("primary", source, "table")
    )

    def visit(current: Node, path: str) -> Iterator[TableExpectation]:
        if _name(current) in {"table", "tgroup", "entrytbl"} or (
            provider == "arxiv" and isinstance(current, Tag) and latexml_grid(current)
        ):
            groups = [
                (location, child)
                for location, child in _positions(current, path)
                if _name(child) == "tgroup"
            ]
            for location, grid in groups or [(path, current)]:
                yield TableExpectation(
                    grid,
                    SourceRef(ref.resource_id, location, "table_body"),
                    source_url,
                    provider,
                )
            return
        for location, child in _positions(current, path):
            yield from visit(child, location)

    return tuple(visit(node, ref.node_path))


def _groups(node: Node, path: str) -> Iterator[tuple[str, str, list[tuple[str, Node]]]]:
    direct: list[tuple[str, Node]] = []
    scaled = isinstance(node, Tag) and latexml_grid(node)
    for location, child in _positions(node, path):
        if _name(child) in {"tr", "row"} or (
            scaled and isinstance(child, Tag) and child.css.match("span.ltx_tr")
        ):
            direct.append((location, child))
            continue
        if direct:
            yield direct[0][0], "tbody", direct
            direct = []
        if (
            scaled
            and isinstance(child, Tag)
            and child.css.match("span.ltx_thead,span.ltx_tbody")
        ):
            yield (
                location,
                "thead" if child.css.match(".ltx_thead") else "tbody",
                [
                    (p, r)
                    for p, r in _positions(child, location)
                    if isinstance(r, Tag) and r.css.match("span.ltx_tr")
                ],
            )
            continue
        if _name(child) in _GROUPS:
            yield (
                location,
                _name(child),
                [
                    (p, r)
                    for p, r in _positions(child, location)
                    if _name(r) in {"tr", "row"}
                ],
            )
    if direct:
        yield direct[0][0], "tbody", direct


def _number(value: str | None, default: int) -> int:
    if value is None:
        return default
    try:
        return int(value) if value.strip().isdecimal() else -1
    except ValueError:
        return -1


def _check_definitions(
    checks: Checks, expected: TableExpectation, part: TablePart
) -> tuple[dict[str, int], dict[str, tuple[str, str]]]:
    columns: dict[str, int] = {}
    spans: dict[str, tuple[str, str]] = {}
    node = expected.node
    if _name(node) not in {"tgroup", "entrytbl"}:
        checks.check(
            "G4",
            not (part.declared_cols or part.columns or part.spans),
            _MAPPING,
            expected.source.node_path,
            part.part_id,
        )
        return columns, spans
    width = _number(_attr(node, "cols"), -1)
    valid = (
        part.declared_cols == _attr(node, "cols")
        and width > 0
        and all(len(r) == width for r in part.grid)
    )
    cols = []
    ranges = []
    i = 0
    for child in _children(node):
        if _name(child) == "colspec":
            name, number = _attr(child, "colname"), _attr(child, "colnum")
            cols.append((name, number))
            index = _number(number, i + 1) - 1
            valid &= i <= index < width and name not in columns
            i = index + 1
            if name:
                columns[name] = index
        if _name(child) == "spanspec":
            key, first, last = (
                _attr(child, k) or "" for k in ("spanname", "namest", "nameend")
            )
            ranges.append((key, first, last))
            valid &= bool(
                key
                and key not in spans
                and first in columns
                and last in columns
                and columns[first] <= columns[last]
            )
            spans[key] = (first, last)
    checks.check(
        "G4",
        valid
        and cols == [(c.colname, c.colnum) for c in part.columns]
        and ranges == [(s.spanname, s.namest, s.nameend) for s in part.spans],
        _MAPPING,
        expected.source.node_path,
        part.part_id,
    )
    return columns, spans


def _extent(raw: Node, name: str) -> str | None:
    if isinstance(raw, Tag) and raw.name == "span" and "ltx_td" in raw.get("class", ()):
        for token in raw["class"]:
            if token.startswith("ltx_" + name + "_"):
                return token.rsplit("_", 1)[-1]
    return _attr(raw, name)


def _declared(cell: SourceCell, raw: Node, source: SourceRef) -> bool:
    tag = _name(raw)
    if tag == "span" and isinstance(raw, Tag):
        tag = "th" if "ltx_th" in raw.get("class", ()) else "td"
    return (
        cell.source == source
        and cell.tag == tag
        and cell.native_id
        == (_attr(raw, "id") or _attr(raw, "{http://www.w3.org/XML/1998/namespace}id"))
        and cell.headers == tuple((_attr(raw, "headers") or "").split())
        and cell.declared_rowspan == _extent(raw, "rowspan")
        and cell.declared_colspan == _extent(raw, "colspan")
        and all(
            getattr(cell, key) == _attr(raw, key)
            for key in ("scope", "colname", "namest", "nameend", "morerows", "spanname")
        )
    )


def _check_headers(checks: Checks, expected: TableExpectation, part: TablePart) -> None:
    ids: Counter[str] = Counter()
    headers = set()
    refs = set()
    for raw in _children_of_rows(expected.node):
        key = _attr(raw, "id")
        if key:
            ids[key] += 1
            if _name(raw) == "th":
                headers.add(key)
        refs.update((_attr(raw, "headers") or "").split())
    checks.check(
        "G4",
        all(ids[r] == 1 and r in headers for r in refs),
        _MAPPING,
        expected.source.node_path,
        part.part_id,
    )


def _children_of_rows(node: Node) -> Iterator[Node]:
    for _, _, rows in _groups(node, ""):
        for _, row in rows:
            yield from _children(row)


def _cals_bounds(
    raw: Node, columns: dict[str, int], spans: dict[str, tuple[str, str]], column: int
) -> tuple[int, int]:
    first = _attr(raw, "namest") or _attr(raw, "colname")
    last = _attr(raw, "nameend")
    name = _attr(raw, "spanname")
    if name is not None:
        if first or last or name not in spans:
            return 0, 0
        first, last = spans[name]
    if (first is not None and columns.get(first) != column) or (
        last is not None and first is None
    ):
        return 0, 0
    return (
        1 if last is None else columns.get(last, -1) - column + 1,
        _number(_attr(raw, "morerows"), 0) + 1,
    )


def _pipe_structure(part: TablePart) -> bool:
    if not part.groups or not part.groups[0].rows:
        return False
    first = part.groups[0]
    if first.role == "thead":
        if len(first.rows) != 1:
            return False
    elif any(c.tag != "th" for c in first.rows[0]):
        return False
    if [g.role for g in part.groups] not in [["thead"], ["thead", "tbody"], ["tbody"]]:
        return False
    return all(
        not c.headers
        and (
            c.scope is None
            or (
                c.tag == "th"
                and (
                    c.scope == "col"
                    and ri == 0
                    or c.scope == "row"
                    and ci == 0
                    and ri > 0
                )
            )
        )
        and not any(
            k in {"image", "ul", "ol", "pre", "table", "p"}
            or isinstance(item, ObjectEmbed)
            or (isinstance(item, MathInline) and item.display)
            for k, item in normalized(model_events(c.content))
        )
        for ri, row in enumerate(r for g in part.groups for r in g.rows)
        for ci, c in enumerate(row)
    ) and not any(isinstance(s, Covered) for row in part.grid for s in row)


def _check_math_positions(
    checks: Checks,
    cell: Node,
    source: SourceRef,
    target: str,
    before: tuple[Event, ...],
    after: tuple[Event, ...],
) -> None:
    """A formula must retain its own source even among siblings in one cell."""
    formulas = [node for key, node in before if key == "math"]
    if not formulas:
        return
    positions = {id(node): "" for node in formulas}
    pending = [(source.node_path, cell)]
    while pending:
        path, node = pending.pop()
        if id(node) in positions:
            positions[id(node)] = path
        else:
            pending.extend(_positions(node, path))
    for node, item in zip(formulas, (v for k, v in after if k == "math"), strict=False):
        if isinstance(item, MathInline):
            path = positions[id(node)]
            checks.check(
                "G4",
                bool(path)
                and item.source == SourceRef(source.resource_id, path, "formula"),
                "object_binding_unresolved",
                source.resource_id + (path or source.node_path),
                target,
            )


def check_table_part(
    checks: Checks,
    expected: TableExpectation,
    actual: TablePart,
    *,
    targets: XmlTargets | None = None,
) -> None:
    """Verify one physical cell and the active span owners at a time.

    The cursor is reset for each original row. An active column stores only
    its owner and end row. No expected grid or recovery plan is constructed.
    """
    source = expected.source.node_path
    target = actual.part_id
    checks.check(
        "G3",
        actual.source == expected.source,
        "object_binding_unresolved",
        source,
        target,
    )
    cells = [c for g in actual.groups for r in g.rows for c in r]
    if not cells or actual.status == "missing":
        checks.issue("G3", "table_body_missing", source, target)
        return
    nrows = sum(len(g.rows) for g in actual.groups)
    width = len(actual.grid[0]) if actual.grid else 0
    resolved = actual.status in {"exact", "normalized"}
    valid_grid = (
        resolved
        and len(actual.grid) == nrows
        and len({c.cell_id for c in cells}) == len(cells)
        and 0 < width <= MAX_TABLE_COLUMNS
        and nrows <= MAX_TABLE_ROWS
        and width * nrows <= MAX_TABLE_SLOTS
        and all(len(row) == width for row in actual.grid)
    )
    checks.check("G4", valid_grid, _MAPPING, source, target)
    if actual.format == "pipe_markdown":
        checks.check(
            "G4", valid_grid and _pipe_structure(actual), _MAPPING, source, target
        )
    _check_headers(checks, expected, actual)
    columns, spans = _check_definitions(checks, expected, actual)
    cals = _name(expected.node) in {"tgroup", "entrytbl"}
    scaled = isinstance(expected.node, Tag) and latexml_grid(expected.node)
    clamped = False
    missing = False
    simple = True
    ri = 0
    for raw_group, group in zip_longest(_groups(expected.node, source), actual.groups):
        if not raw_group or not group:
            checks.issue("G4", "cell_boundary_lost", source, target)
            continue
        group_path, role, lines = raw_group
        checks.check(
            "G4",
            group.role == role
            and group.source
            == SourceRef(expected.source.resource_id, group_path, "row_group"),
            _MAPPING,
            group_path,
            target,
        )
        active: dict[int, tuple[str, int]] = {}
        for line, (entry, actual_row) in enumerate(zip_longest(lines, group.rows)):
            if not entry or actual_row is None:
                checks.issue("G4", "cell_boundary_lost", group_path, target)
                continue
            path, raw_row = entry
            slots = actual.grid[ri] if valid_grid else ()
            ri += 1
            active = {
                col: (owner, end) for col, (owner, end) in active.items() if end > line
            }
            correct = all(
                col < len(slots) and slots[col] == Covered(owner)
                for col, (owner, _) in active.items()
            )
            cursor = 0
            raw_cells = (
                (p, n)
                for p, n in _positions(raw_row, path)
                if _name(n) in {"th", "td", "entry", "entrytbl"}
                or scaled
                and isinstance(n, Tag)
                and n.css.match("span.ltx_td")
            )
            for raw_cell, cell in zip_longest(raw_cells, actual_row):
                if not raw_cell or not cell:
                    checks.issue("G4", "cell_boundary_lost", path, target)
                    continue
                location, raw = raw_cell
                ref = SourceRef(expected.source.resource_id, location, "table_cell")
                dest = f"{target}/{cell.cell_id}"
                checks.check("G4", _declared(cell, raw, ref), _MAPPING, location, dest)
                checks.check(
                    "G4",
                    inside_source(ref, cell.content)
                    and all(
                        inside_source(block.source, block.content)
                        for block in cell.content
                        if isinstance(block, Paragraph)
                    ),
                    "object_binding_unresolved",
                    ref.resource_id + location,
                    dest,
                )
                before = normalized(
                    source_events(raw, expected.source_url, targets=targets)
                )
                if (
                    expected.provider == "elsevier"
                    and isinstance(raw, Tag)
                    and before == (("text", "Empty Cell"),)
                    and (
                        notice := raw.select_one(
                            ":scope > span.screen-reader-only:only-child"
                        )
                    )
                    and notice.string == "Empty Cell"
                    and not notice.find(True)
                ):
                    # The sole accessibility announcement denotes a physically
                    # present empty slot. The same words in visible prose count.
                    before = ()
                after = tuple(model_events(cell.content))
                _check_math_positions(checks, raw, ref, dest, before, after)
                check_content(
                    checks,
                    location,
                    dest,
                    before,
                    after,
                    cell=True,
                    source_url=expected.source_url,
                )
                if not valid_grid:
                    continue
                while cursor in active:
                    cursor += 1
                remaining = len(lines) - line
                if cals:
                    w, h = _cals_bounds(raw, columns, spans, cursor)
                else:
                    w = _number(_extent(raw, "colspan"), 1)
                    h = _number(_extent(raw, "rowspan"), 1)
                    simple &= h == 1 and w == 1
                    if h > remaining or h == 0:
                        clamped |= h > remaining
                        h = remaining
                if not (1 <= w <= width - cursor and 1 <= h <= remaining):
                    checks.issue("G4", _MAPPING, location, dest)
                    correct = False
                    continue
                slot = Occupied(cell.cell_id) if before else ExplicitEmpty(cell.cell_id)
                correct &= slots[cursor] == slot
                for col in range(cursor, cursor + w):
                    correct &= col not in active and (
                        col == cursor or slots[col] == Covered(cell.cell_id)
                    )
                    active[col] = (cell.cell_id, line + h)
                cursor += w
            if valid_grid:
                if len(active) != width:
                    missing = True
                    correct &= (
                        expected.provider == "science"
                        and not cals
                        and simple
                        and ri == nrows
                        and nrows > 1
                        and width > 1
                        and len(active) == width - 1
                        and isinstance(slots[-1], Missing)
                        and actual.format == "pipe_markdown"
                    )
                checks.check("G4", correct, _MAPPING, path, target)
    if resolved:
        checks.check(
            "G4",
            ("rowspan_clamped_to_row_group" in actual.reasons) == clamped
            and ("source_trailing_cell_missing" in actual.reasons) == missing
            and (not clamped or actual.status == "normalized" and not missing),
            _MAPPING,
            source,
            target,
        )


def _check_table_blocks(
    checks: Checks,
    children: dict[str, Node],
    obj: PaperObject,
    blocks: list[Segment] | tuple[Segment, ...],
    source: SourceRef,
    url: str,
    targets: XmlTargets | None,
    doi: str,
) -> None:
    """Check owner-local order, linked labels and independent text around the grids."""
    root = source.node_path
    index = {key: i for i, key in enumerate(children)}
    located: dict[str, list[Segment]] = {}
    previous = -1
    for block in blocks:
        path = block.source.node_path
        if path == root:
            continue
        key = root + "/" + path.removeprefix(root + "/").partition("/")[0]
        current = index.get(key, -1)
        checks.check(
            "G4",
            current >= 0 and current >= previous,
            "block_order_changed",
            path,
            obj.object_id,
        )
        previous = current
        located.setdefault(key, []).append(block)
    visible = {
        p.source: (i, p.part_id)
        for i, p in enumerate(obj.parts)
        if p.status != "missing"
    }
    previous = -1
    for block in blocks:
        if not (
            isinstance(block, ObjectEmbed)
            and block.object_id == obj.object_id
            and block.role == "table_body"
        ):
            continue
        path = block.source.resource_id + block.source.node_path
        match = visible.pop(block.source, None)
        if match is None:
            checks.issue("G4", "object_binding_unresolved", path, obj.object_id)
            continue
        current, part_id = match
        checks.check(
            "G4", current > previous, "block_order_changed", path, obj.object_id
        )
        checks.check(
            "G4", block.part_id == part_id, "table_part_missing", path, obj.object_id
        )
        previous = current
    for ref in visible:
        checks.issue(
            "G4", "table_part_missing", ref.resource_id + ref.node_path, obj.object_id
        )
    has_label = any(_name(node) == "label" for node in children.values())
    identifier = next(
        (
            path
            for path, child in children.items()
            if _name(child) == "object-id" and _attr(child, "pub-id-type") == "doi"
        ),
        "",
    )
    for path, child in children.items():
        name = _name(child)
        seen = located.get(path, [])
        if path == identifier and doi and not has_label:
            checks.check(
                "G4",
                len(seen) == 1
                and isinstance(seen[0], Paragraph)
                and len(seen[0].content) == 1
                and isinstance(seen[0].content[0], Link)
                and seen[0].content[0].source.node_path == identifier,
                "reference_target_mismatch",
                path,
                obj.object_id,
            )
            check_content(
                checks,
                path,
                obj.object_id,
                (
                    ("p", ""),
                    ("a", doi),
                    *source_events(child, url, targets=targets),
                    ("/a", ""),
                    ("/p", ""),
                ),
                model_events(seen),
                source_url=url,
            )
        if name == "label" and doi:
            if len(seen) != 1 or not isinstance(seen[0], Paragraph):
                checks.issue("G4", "reference_target_mismatch", path, obj.object_id)
                continue
            content = seen[0].content
            checks.check(
                "G4",
                bool(content)
                and isinstance(content[0], Styled)
                and len(content[0].children) == 1
                and isinstance(content[0].children[0], Link)
                and content[0].children[0].source.node_path == identifier,
                "reference_target_mismatch",
                path,
                obj.object_id,
            )
            check_content(
                checks,
                path,
                obj.object_id,
                (
                    ("strong", ""),
                    ("a", doi),
                    *source_events(child, url, targets=targets),
                    ("/a", ""),
                    ("/strong", ""),
                ),
                model_events(content[:1]),
                source_url=url,
            )
            checks.check(
                "G4",
                not obj.rich_title
                or bool(content)
                and isinstance(content[-1], ObjectEmbed)
                and content[-1].object_id == obj.object_id
                and content[-1].role == "table"
                and content[-1].source.role == "table_title",
                "object_binding_unresolved",
                path,
                obj.object_id,
            )
        elif name in {"p", "long-desc", "attrib"}:
            actual = (
                model_events(seen[0].content)
                if len(seen) == 1
                and isinstance(seen[0], Paragraph)
                and not any(_name(t) == "p" for t in _children(child))
                else model_events(seen)
            )
            check_content(
                checks,
                path,
                obj.object_id,
                source_events(child, url, targets=targets),
                actual,
                source_url=url,
            )
    for role, values in (("caption", obj.rich_caption), ("note", obj.notes)):
        embedded = [
            b
            for b in blocks
            if isinstance(b, ObjectEmbed)
            and b.role == role
            and b.object_id == obj.object_id
        ]
        checks.check(
            "G4",
            [(b.source.node_path, b.source.ordinal) for b in embedded]
            == [(v.source.node_path, i) for i, v in enumerate(values)],
            "object_binding_unresolved",
            root,
            obj.object_id,
        )


def check_xml_table(
    checks: Checks,
    node: Element,
    obj: PaperObject,
    *,
    source: SourceRef,
    source_url: str,
    parent: Node | None = None,
    targets: XmlTargets | None = None,
    blocks: list[Segment] | tuple[Segment, ...] | None = None,
) -> None:
    """Compare a native XML definition with the single object owning all its parts."""
    location, target = source.node_path, obj.object_id
    ids = []
    label = None
    title: list[Event] = []
    caption: list[Event] = []
    notes: list[Event] = []
    caption_sources: list[SourceRef] = []
    note_sources: list[SourceRef] = []
    doi = ""
    images = []
    primary_caption = True
    direct = dict(_positions(node, location))
    children = list(direct.items())
    for path, child in children:
        tag = _name(child)
        if tag == "label":
            label = child
        elif tag == "caption":
            caption_sources.append(SourceRef(source.resource_id, path, "caption"))
            heading = (
                next((c for c in _children(child) if _name(c) == "title"), None)
                if primary_caption
                else None
            )
            primary_caption = False
            if heading is not None:
                title_source = SourceRef(
                    source.resource_id, path + "/title[1]", "title"
                )
                checks.check(
                    "G4",
                    inside_source(title_source, obj.rich_title),
                    "object_binding_unresolved",
                    source.resource_id + title_source.node_path,
                    target,
                )
                title.extend(source_events(heading, source_url, targets=targets))
            caption.extend(
                source_events(child, source_url, omit=heading, targets=targets)
            )
        elif tag in {"fn", "table-wrap-foot", "table-footnote", "legend"}:
            note_sources.append(SourceRef(source.resource_id, path, "note"))
            notes.extend(source_events(child, source_url, targets=targets))
        elif tag == "object-id" and _attr(child, "pub-id-type") == "doi":
            assert isinstance(child, Element)
            value = "".join(child.itertext()).strip()
            if value:
                canonical = re.sub(
                    r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value, flags=re.I
                )
                doi = "https://doi.org/" + canonical.lower()
        elif tag == "alternatives":
            children.extend(_positions(child, path))
        elif tag in {"graphic", "inline-graphic", "media"}:
            href = _attr(child, "{http://www.w3.org/1999/xlink}href") or _attr(
                child, "href"
            )
            if href:
                images.append((path, href))
    for element in (node, *(c for _, c in children if _name(c) == "table")):
        key = _attr(element, "id") or _attr(
            element, "{http://www.w3.org/XML/1998/namespace}id"
        )
        if key and key not in ids:
            ids.append(key)
    if isinstance(parent, Element) and _name(parent) == "supplementary-material":
        checks.check(
            "G4",
            obj.region == "supplementary",
            "section_owner_mismatch",
            location,
            target,
        )
        if (
            not ids
            and list(parent) == [node]
            and not (
                parent.get("href") or parent.get("{http://www.w3.org/1999/xlink}href")
            )
            and (
                key := parent.get("id")
                or parent.get("{http://www.w3.org/XML/1998/namespace}id")
            )
        ):
            ids.append(key)
    for field, roots in (
        (obj.rich_caption, caption_sources),
        (obj.notes, note_sources),
    ):
        for block in field:
            checks.check(
                "G4",
                any(inside_source(root, (block,)) for root in roots),
                "object_binding_unresolved",
                source.resource_id + block.source.node_path,
                target,
            )
    checks.check(
        "G3",
        obj.kind == "table"
        and obj.source_anchor == (ids[0] if ids else location)
        and all(key in obj.reference_targets for key in ids)
        and any(
            o.source.resource_id == source.resource_id
            and o.source.node_path == location
            for o in obj.origins
        ),
        "object_binding_unresolved",
        location,
        target,
    )
    expected_label = source_events(label, source_url) if label is not None else ()
    if (
        label is None
        and targets
        and (printed := targets.panel_labels.get(node.get("id", "")))
    ):
        expected_label = (("text", printed),)
    check_content(
        checks, location, target, expected_label, markdown_events(obj.label or "")
    )
    check_content(
        checks,
        location,
        target,
        title,
        model_events(obj.rich_title),
        source_url=source_url,
    )
    check_content(
        checks,
        location,
        target,
        caption,
        model_events(obj.rich_caption),
        source_url=source_url,
    )
    check_content(
        checks, location, target, notes, model_events(obj.notes), source_url=source_url
    )
    if blocks is not None and _name(node) == "table-wrap":
        _check_table_blocks(
            checks, direct, obj, blocks, source, source_url, targets, doi
        )
    if images:
        image_paths = [o.source.node_path for o in obj.origins if o.role == "image"]
        media = [r for r in obj.representations if r.role == "image"]
        checks.check(
            "G3",
            bool(media)
            and [path for path, _ in images] == image_paths
            and [url for _, url in images]
            == [
                a.get("original_url")
                for a in media[0].source_locator.get("alternatives", ())
            ],
            "representation_missing",
            location,
            target,
        )
        if media:
            locator = media[0].source_locator
            checks.check(
                "G3",
                locator.get("original_url") == images[0][1],
                "representation_missing",
                source.resource_id + images[0][0],
                target,
            )
            for (image_path, href), candidate in zip(
                images, locator.get("alternatives", ()), strict=False
            ):
                absolute = (
                    "https://doi.org/" + href.removeprefix("info:doi/")
                    if href.startswith("info:doi/")
                    else urljoin(source_url, href)
                )
                checks.check(
                    "G4",
                    candidate.get("url") == absolute,
                    "reference_target_mismatch",
                    source.resource_id + image_path,
                    target,
                )
    expected = observe_table(node, source=source, source_url=source_url)
    if not expected and not images:
        checks.issue("G3", "table_body_missing", location, target)
    # Look up the original path before comparing content. Dropping a middle
    # grid must not shift the obligations for all later grids.
    pending = {raw.source: (i, raw) for i, raw in enumerate(expected, 1)}
    previous = 0
    for part in obj.parts:
        path = part.source.resource_id + part.source.node_path
        match = pending.pop(part.source, None)
        if match is None:
            checks.issue("G3", "object_binding_unresolved", path, target)
            continue
        index, raw = match
        checks.check("G4", index > previous, "block_order_changed", path, target)
        previous = index
        checks.check(
            "G3",
            part.part_id == f"part-{index}"
            and any(
                r.role == "structured_markdown"
                and r.part_id == part.part_id
                and r.source_locator == asdict(raw.source)
                for r in obj.representations
            ),
            "representation_missing",
            path,
            target,
        )
        check_table_part(checks, raw, part, targets=targets)
    for ref in pending:
        checks.issue(
            "G3", "table_part_missing", ref.resource_id + ref.node_path, target
        )


def _rendered(
    checks: Checks, good: bool, source: str, target: str, code: str = _MAPPING
) -> None:
    checks.check("G4", good, code, source, target)
    checks.check("G5", good, _FROZEN, source, target)


def _pipe_rows(rendered: str) -> list[list[str]]:
    result: list[list[str]] = []
    for i, line in enumerate(rendered.splitlines()):
        line = line.strip()
        if not line.startswith("|") or not line.endswith("|"):
            return []
        fields = []
        start = 1
        for match in re.finditer(r"\\.|\|", line[1:]):
            if match[0] == "|":
                fields.append(line[start : match.start() + 1].strip())
                start = match.end() + 1
        if start != len(line) or not fields:
            return []
        if i == 1:
            if not all(re.fullmatch(r":?-{3,}:?", x) for x in fields) or len(
                fields
            ) != len(result[0]):
                return []
        else:
            result.append(fields)
    return result if len(rendered.splitlines()) >= 2 else []


def _check_pipe(
    checks: Checks,
    part: TablePart,
    rendered: str,
    target: str,
    registry: ObjectRegistry | None,
    target_path: Path | None,
    anchors: set[str] | None,
) -> None:
    source = part.source.node_path
    _rendered(
        checks,
        part.format == "pipe_markdown"
        and part.status in {"exact", "normalized"}
        and _pipe_structure(part),
        source,
        target,
    )
    model_rows = [row for g in part.groups for row in g.rows]
    visible = _pipe_rows(rendered)
    if not visible:
        checks.issue("G3", "table_body_missing", source, target)
    _rendered(
        checks, len(visible) == len(model_rows), source, target, "cell_boundary_lost"
    )
    for values, row, slots in zip(visible, model_rows, part.grid, strict=False):
        if len(slots) > len(row):
            _rendered(
                checks,
                all(isinstance(s, Missing) for s in slots[len(row) :])
                and not any(values[len(row) :]),
                source,
                target,
            )
        _rendered(
            checks, len(values) == len(slots), source, target, "cell_boundary_lost"
        )
        for value, cell in zip(values, row, strict=False):
            check_content(
                checks,
                cell.source.node_path,
                target,
                rendered_events(cell.content, registry, target_path, anchors),
                markdown_events(value, pipe=True),
                rendered=True,
                cell=True,
            )


_HTML_ATTRIBUTES = {
    "table": {"data-grid-status"},
    "td": {
        "id",
        "headers",
        "scope",
        "rowspan",
        "colspan",
        "data-source-rowspan",
        "data-source-colspan",
    },
    "a": {"href"},
    "img": {"src", "alt"},
    "li": {"value"},
    "u": {"style"},
    "span": {"style"},
    "mark": {"style"},
}
_HTML_TAGS = {
    "table",
    *_GROUPS,
    "tr",
    "td",
    "th",
    "p",
    "ul",
    "dl",
    "dt",
    "dd",
    "ol",
    "li",
    "sub",
    "sup",
    "strong",
    "em",
    "u",
    "span",
    "mark",
    "br",
    "a",
    "img",
    "code",
    "pre",
}


def _safe_html(table: Tag) -> bool:
    ids = set()
    for node in (table, *table.find_all(True)):
        if node.name not in _HTML_TAGS:
            return False
        key = "td" if node.name == "th" else node.name
        if set(node.attrs) - _HTML_ATTRIBUTES.get(key, set()):
            return False
        if key in {"u", "span", "mark"}:
            css = _attr(node, "style")
            if not (
                key == "u"
                and css in {None, "text-decoration-style:double"}
                or key in {"u", "span"}
                and re.fullmatch(r"color:#[0-9a-fA-F]{6}", css or "")
                or key in {"span", "mark"}
                and node.find_parent(["td", "th"])
                and not node.find(True)
                and re.fullmatch(r"background-color:#[0-9a-fA-F]{6}", css or "")
            ):
                return False
        if (value := _attr(node, "id")) is not None:
            if not re.fullmatch("[A-Za-z][A-Za-z0-9_-]*", value) or value in ids:
                return False
            ids.add(value)
        if key in {"a", "img"}:
            value = _attr(node, "href" if key == "a" else "src")
            if not value or urlsplit(value).scheme not in {
                "",
                "http",
                "https",
                "mailto",
            }:
                return False
        if key in {"table", *_GROUPS, "tr"}:
            allowed = {"table": {*_GROUPS, "tr"}, "tr": {"th", "td"}}.get(key, {"tr"})
            if any(
                item.name not in allowed if isinstance(item, Tag) else item.strip()
                for item in node.children
            ):
                return False
    return True


def _check_attributes(
    cell: SourceCell,
    node: Node,
    unresolved: bool,
    ids: dict[str, str],
    area: Counter[str],
    grid: tuple,
    ri: int,
    ci: int,
) -> bool:
    if _attr(node, "scope") != cell.scope:
        return False
    if unresolved:
        return (
            _attr(node, "colspan") is None
            and _attr(node, "rowspan") is None
            and _attr(node, "headers") is None
            and _attr(node, "data-source-rowspan") == cell.declared_rowspan
            and _attr(node, "data-source-colspan") == cell.declared_colspan
        )
    if (
        _attr(node, "data-source-rowspan") is not None
        or _attr(node, "data-source-colspan") is not None
    ):
        return False
    refs = tuple((_attr(node, "headers") or "").split())
    if refs != tuple(ids.get(h) for h in cell.headers):
        return False
    height = _number(_attr(node, "rowspan"), 1)
    width = _number(_attr(node, "colspan"), 1)
    if not (
        height > 0
        and width > 0
        and height * width == area[cell.cell_id] + 1
        and ri + height <= len(grid)
    ):
        return False
    # The declared rectangle must consume every continuation of this one origin.
    return all(
        ci + width <= len(grid[y])
        and all(
            (x == ci and y == ri) or grid[y][x] == Covered(cell.cell_id)
            for x in range(ci, ci + width)
        )
        for y in range(ri, ri + height)
    )


def check_rendered_table(
    checks: Checks,
    expected: TablePart,
    rendered: str,
    *,
    target: str,
    registry: ObjectRegistry | None = None,
    target_path: Path | None = None,
    anchors: set[str] | None = None,
) -> None:
    """Read one actual component slice against the model already checked in G1–G4."""
    if rendered.lstrip().startswith("|"):
        _check_pipe(checks, expected, rendered, target, registry, target_path, anchors)
        return
    source = expected.source.node_path
    soup = BeautifulSoup(rendered, "html.parser")
    table = soup.table
    if (
        table is None
        or [x for x in soup.contents if not isinstance(x, str) or x.strip()] != [table]
        or not table.find(["td", "th"])
    ):
        checks.issue("G5", _FROZEN, source, target)
        checks.issue("G3", "table_body_missing", source, target)
        return
    unresolved = expected.status == "unresolved"
    checks.check(
        "G5",
        expected.format == "semantic_html"
        and _safe_html(table)
        and table.get("data-grid-status") == ("unresolved" if unresolved else None),
        _FROZEN,
        source,
        target,
    )
    groups = list(_groups(table, ""))
    _rendered(
        checks,
        len(groups) == len(expected.groups),
        source,
        target,
        "cell_boundary_lost",
    )
    visible = []
    ids: dict[str, str] = {}
    for (_, role, lines), group in zip(groups, expected.groups, strict=False):
        _rendered(checks, role == group.role, group.source.node_path, target)
        _rendered(
            checks,
            len(lines) == len(group.rows),
            group.source.node_path,
            target,
            "cell_boundary_lost",
        )
        for (_, raw), row in zip(lines, group.rows, strict=False):
            nodes = list(_children(raw))
            _rendered(
                checks,
                len(nodes) == len(row),
                group.source.node_path,
                target,
                "cell_boundary_lost",
            )
            for node, cell in zip(nodes, row, strict=False):
                if cell.native_id and (mapped := _attr(node, "id")):
                    ids[cell.native_id] = mapped
            visible.append((role, nodes, row))
    area = Counter(
        slot.owner_cell_id
        for row in expected.grid
        for slot in row
        if isinstance(slot, Covered)
    )
    for ri, (role, nodes, row) in enumerate(visible):
        positions = (
            {
                s.cell_id: i
                for i, s in enumerate(expected.grid[ri])
                if isinstance(s, (Occupied, ExplicitEmpty))
            }
            if ri < len(expected.grid)
            else {}
        )
        for node, cell in zip(nodes, row, strict=False):
            tag = (
                cell.tag
                if cell.tag in {"th", "td"}
                else ("th" if role == "thead" else "td")
            )
            good = (
                _name(node) == tag
                and (unresolved or cell.cell_id in positions)
                and _check_attributes(
                    cell,
                    node,
                    unresolved,
                    ids,
                    area,
                    expected.grid,
                    ri,
                    positions.get(cell.cell_id, 0),
                )
            )
            _rendered(checks, good, cell.source.node_path, target)
            before = tuple(
                rendered_events(cell.content, registry, target_path, anchors)
            )
            # In a text-only HTML cell, dollar signs may be currency or
            # verbatim instructions. Compare the entire literal, delimiters included.
            if (
                len(node.contents) == 1
                and type(node.contents[0]) is NavigableString
                and "$" in node.contents[0]
                and all(kind == "text" for kind, _ in before)
            ):
                after = (("text", str(node.contents[0])),)
            else:
                after = tuple(source_events(node, rendered=True))
            check_content(
                checks,
                cell.source.node_path,
                target,
                before,
                after,
                rendered=True,
                cell=True,
            )
            if registry is not None:
                nested = (
                    embed
                    for key, embed in before
                    if key == "table"
                    and isinstance(embed, ObjectEmbed)
                    and embed.role == "table_body"
                )
                observed = (t for key, t in after if key == "table")
                for embed, child in zip(nested, observed, strict=False):
                    obj = registry.objects.get(embed.object_id)
                    part = (
                        next((p for p in obj.parts if p.part_id == embed.part_id), None)
                        if obj
                        else None
                    )
                    if part is None:
                        checks.issue(
                            "G3", "table_part_missing", cell.source.node_path, target
                        )
                    else:
                        check_rendered_table(
                            checks,
                            part,
                            str(child),
                            target=target,
                            registry=registry,
                            target_path=target_path,
                            anchors=anchors,
                        )

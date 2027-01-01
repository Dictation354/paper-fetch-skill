from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from dataclasses import asdict, replace

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.rich_text import read_blocks
from paper_fetch.extraction.table_grid import (
    ColumnSpec,
    Covered,
    ExplicitEmpty,
    Missing,
    Occupied,
    RowGroup,
    SourceCell,
    SpanSpec,
    TablePart,
    Unknown,
    table_part_from_payload,
    table_parts,
)
from paper_fetch.extraction.table_parts import render_table_warning, table_fragment
from paper_fetch.models.objects import ObjectRegistry, registry_from_payload
from paper_fetch.models.segments import (
    Link,
    ListBlock,
    MathInline,
    ObjectEmbed,
    Paragraph,
    SourceRef,
    Styled,
    Text,
    segment_text,
)
from tests.support.verification.fidelity import Checks
from tests.support.verification.table_fidelity import (
    check_rendered_table,
    check_table_part,
    observe_table,
)


def test_source_declarations_and_all_slot_types_survive_json():
    registry = ObjectRegistry("10.1234/x", "plos", "https://example.org/", "xml", True)
    image = {
        "kind": "figure",
        "anchor_key": "#I1",
        "url": "https://example.org/image.jpg",
    }
    registry.declare([image])
    ref = SourceRef("primary", "/table-wrap[1]/table[1]", "table")
    title = (Text(ref, "CO"), Styled(ref, "sub", (Text(ref, "2"),)))
    sample = Paragraph(ref, (Link(ref, "https://example.org/units", title),))
    value = Paragraph(ref, (MathInline(ref, "x", degraded=True),))
    components = (
        sample,
        value,
        ListBlock(ref, False, ((sample,), (value,))),
        ObjectEmbed(ref, image["object_id"], "image"),
    )
    h = SourceCell(
        "h",
        ref,
        "th",
        components,
        declared_rowspan="0",
        declared_colspan="2",
        native_id="m",
    )
    empty = SourceCell("e", ref, "td", (), headers=("m",))
    first = TablePart(
        "part-1",
        ref,
        (RowGroup(ref, "tbody", ((h, empty),)),),
        ((Occupied("h"), Covered("h"), ExplicitEmpty("e")),),
        "exact",
        (),
        "semantic_html",
    )
    second = TablePart(
        "part-2",
        ref,
        (
            RowGroup(
                ref,
                "tbody",
                ((SourceCell("k", ref, "entry", (sample,), spanname="bad"),),),
            ),
        ),
        ((Unknown("unknown_column_name"), Missing()),),
        "unresolved",
        ("table_column_mapping_unresolved",),
        "semantic_html",
        "2",
        (ColumnSpec("c1"), ColumnSpec("c2", "2")),
        (SpanSpec("bad", "c1", "c3"),),
    )
    row = {
        "kind": "table",
        "anchor_key": "#T1",
        "heading": "Table 1",
        "rich_title": title,
        "rich_caption": (sample,),
        "parts": (first, second),
        "notes": (value,),
    }
    registry.declare([row])
    raw = json.loads(json.dumps(asdict(registry)))
    restored = registry_from_payload(raw)
    table = restored.objects[row["object_id"]]
    assert table.label == "Table 1"
    assert (table.rich_title, table.rich_caption, table.notes) == (
        title,
        (sample,),
        (value,),
    )
    assert table.parts == (first, second)
    part = raw["objects"][row["object_id"]]["parts"][0]
    assert table_part_from_payload(part) == first
    part["grid"][0][2]["type"] = "empty"
    with pytest.raises(ValueError, match="Unknown table slot"):
        table_part_from_payload(part)
    del part["grid"]
    with pytest.raises(KeyError, match="grid"):
        table_part_from_payload(part)


def _parts(node, *, status="exact", provider=""):
    source = SourceRef("primary", "/table[1]", "table")
    original = observe_table(node, source=source, provider=provider)
    parts = table_parts(node, source=source, provider=provider, read_cell=read_blocks)
    for expected, part in zip(original, parts, strict=True):
        assert part.status == status
        decoded = table_part_from_payload(json.loads(json.dumps(asdict(part))))
        assert decoded == part
        checks = Checks()
        check_table_part(checks, expected, decoded)
        if status == "unresolved":
            assert checks.codes("G4") == ("table_column_mapping_unresolved",)
            assert render_table_warning(part)
        elif status == "missing":
            assert checks.codes("G3") == ("table_body_missing",)
            assert not table_fragment(decoded).text
            continue
        else:
            assert not checks.issues
        output = table_fragment(decoded).text
        checks = Checks()
        check_rendered_table(checks, decoded, output, target="body.md")
        assert not checks.issues
    return parts


def _part(xml, **kwargs):
    (part,) = _parts(ET.fromstring(xml), **kwargs)
    return part


def _values(part):
    return [
        [segment_text(c.content[0]) if c.content else "" for c in row]
        for group in part.groups
        for row in group.rows
    ]


def test_xml_table_tag_matching_preserves_supported_name_forms():
    for prefix in ("", "{urn:paper-fetch:test}", "ce:"):
        root = ET.Element(f"{prefix}table")
        root.append(ET.Comment("not a table element"))
        group = ET.SubElement(root, f"{prefix}tgroup", {"cols": "1"})
        ET.SubElement(group, f"{prefix}colspec", {"colname": "c1"})
        line = ET.SubElement(group, f"{prefix}row")
        ET.SubElement(line, f"{prefix}entry", {"colname": "c1"}).text = "X"
        (part,) = _parts(root)
        assert part.declared_cols == "1" and part.columns == (ColumnSpec("c1"),)
        assert _values(part) == [["X"]]
        assert part.grid == ((Occupied("c1"),),)
        assert (
            part.groups[0].rows[0][0].source.node_path
            == "/table[1]/tgroup[1]/row[1]/entry[1]"
        )


def test_html_jats_and_cals_share_multilevel_header_contract():
    html = """<table>
      <thead><tr><th rowspan="2">Region</th><th colspan="2">Period</th></tr>
             <tr><th>Mean</th><th>Trend</th></tr></thead>
      <tbody><tr><td>Asia</td><td>10</td><td>+1</td></tr></tbody>
    </table>"""
    cals = """<table><tgroup cols="3">
      <colspec colname="c1"/><colspec colname="c2"/><colspec colname="c3"/>
      <thead>
        <row><entry colname="c1" morerows="1">Region</entry>
             <entry namest="c2" nameend="c3">Period</entry></row>
        <row><entry colname="c2">Mean</entry><entry colname="c3">Trend</entry></row>
      </thead>
      <tbody><row><entry colname="c1">Asia</entry><entry colname="c2">10</entry>
        <entry colname="c3">+1</entry></row></tbody>
    </tgroup></table>"""
    (browser,) = _parts(BeautifulSoup(html, "html.parser").table)
    for part in (browser, _part(html), _part(cals)):
        assert part.format == "semantic_html"
        assert part.grid == (
            (Occupied("c1"), Occupied("c2"), Covered("c2")),
            (Covered("c1"), Occupied("c3"), Occupied("c4")),
            (Occupied("c5"), Occupied("c6"), Occupied("c7")),
        )
        assert _values(part) == [
            ["Region", "Period"],
            ["Mean", "Trend"],
            ["Asia", "10", "+1"],
        ]
        output = table_fragment(part).text
        assert '<th rowspan="2">Region</th><th colspan="2">Period</th>' in output
        assert "<th>Mean</th><th>Trend</th>" in output


def test_full_width_groups_stay_at_their_original_rows():
    part = _part("""<table>
    <tr><th colspan="3">Group A</th></tr>
    <tr><th>Name</th><th>Low</th><th>High</th></tr>
    <tr><td>Item 1</td><td>1</td><td>2</td></tr>
    <tr><th colspan="3">Group B</th></tr>
    <tr><td>Item 2</td><td>3</td><td>4</td></tr></table>""")
    assert _values(part) == [
        ["Group A"],
        ["Name", "Low", "High"],
        ["Item 1", "1", "2"],
        ["Group B"],
        ["Item 2", "3", "4"],
    ]
    assert table_fragment(part).text.count('<th colspan="3">Group') == 2


def test_equal_source_header_cells_are_distinct_from_a_rowspan():
    part = _part("""<table><thead>
        <tr><th>Stage</th><th>Stage</th><th rowspan="2">Stage</th></tr>
        <tr><th>Stage</th><th>Time</th></tr>
        </thead><tbody><tr><td>A</td><td>5</td><td>B</td></tr></tbody></table>""")
    assert part.grid[1] == (Occupied("c4"), Occupied("c5"), Covered("c3"))
    assert table_fragment(part).text.count(">Stage</th>") == 4
    assert _values(part)[-1] == ["A", "5", "B"]


def test_overlapping_named_columns_keep_unknown_slots_and_physical_content():
    part = _part(
        """<table><tgroup cols="2"><colspec colname="c1"/><colspec colname="c2"/>
      <thead><row><entry colname="c1">A</entry><entry colname="c1">B</entry></row></thead>
      <tbody><row><entry colname="c1">1</entry><entry colname="c2">2</entry></row></tbody>
    </tgroup></table>""",
        status="unresolved",
    )
    assert part.grid[0] == (Unknown("overlapping_span"), Missing())
    assert "overlapping_span" in part.reasons
    assert _values(part) == [["A", "B"], ["1", "2"]]
    assert '<table data-grid-status="unresolved">' in table_fragment(part).text


def test_invalid_cals_dimensions_never_normalize_to_a_passing_table():
    part = _part(
        """<table><tgroup cols="invalid">
      <colspec colname="c1"/><colspec colname="c2"/>
      <thead><row><entry colname="c1">A</entry><entry colname="c2">B</entry></row></thead>
      <tbody><row><entry colname="c1" morerows="invalid">1</entry>
        <entry colname="c2">2</entry></row></tbody></tgroup></table>""",
        status="unresolved",
    )
    assert {"invalid_declared_width", "invalid_span"}.issubset(part.reasons)
    assert _values(part) == [["A", "B"], ["1", "2"]]


def test_ragged_grid_preserves_headerless_first_row():
    part = _part(
        "<table><tr><td>first</td><td>1</td></tr><tr><td>second</td></tr></table>",
        status="unresolved",
    )
    assert _values(part) == [["first", "1"], ["second"]]
    assert "ragged_grid" in part.reasons
    assert "<th>" not in table_fragment(part).text
    assert part.grid[-1][-1] == Missing()


def test_table_dimension_limit_keeps_every_physical_field():
    heads = "".join(f"<th>c{i}</th>" for i in range(257))
    values = "".join(f"<td>{i}</td>" for i in range(257))
    part = _part(
        f"<table><tr>{heads}</tr><tr>{values}</tr></table>", status="unresolved"
    )
    assert not part.grid and "dimension_limit" in part.reasons
    output = table_fragment(part).text
    assert output.count("<th>") == output.count("<td>") == 257
    assert heads in output and values in output


def test_cals_tgroups_have_independent_column_and_span_definitions():
    root = ET.fromstring("""<table>
      <tgroup cols="2">
        <colspec colname="a1"/><colspec colname="a2"/>
        <spanspec spanname="full" namest="a1" nameend="a2"/>
        <thead><row><entry spanname="full">(a) WBGT</entry></row>
          <row><entry>Day</entry><entry>Risk</entry></row></thead>
        <tbody><row><entry>1</entry><entry>Low</entry></row></tbody>
      </tgroup>
      <tgroup cols="3">
        <colspec colname="b1"/><colspec colname="b2"/><colspec colname="b3"/>
        <spanspec spanname="full" namest="b1" nameend="b3"/>
        <thead><row><entry spanname="full">(b) T</entry></row>
          <row><entry>Day</entry><entry>Min</entry><entry>Max</entry></row></thead>
        <tbody><row><entry>2</entry><entry>10</entry><entry>20</entry></row></tbody>
      </tgroup></table>""")
    first, second = _parts(root)
    assert first.declared_cols == "2" and second.declared_cols == "3"
    assert _values(first) == [["(a) WBGT"], ["Day", "Risk"], ["1", "Low"]]
    assert _values(second) == [["(b) T"], ["Day", "Min", "Max"], ["2", "10", "20"]]
    assert '<th colspan="2">(a) WBGT</th>' in table_fragment(first).text
    assert '<th colspan="3">(b) T</th>' in table_fragment(second).text
    assert first.part_id != second.part_id and first.source != second.source


def test_table_without_tgroup_remains_one_pipe_body():
    part = _part("""<table><thead><tr><th>Name</th><th>Value</th></tr></thead>
       <tbody><tr><td>A</td><td>1</td></tr></tbody></table>""")
    assert part.format == "pipe_markdown"
    assert (
        table_fragment(part).text
        == "| Name | Value |\n| ---- | ----- |\n| A    | 1     |"
    )


@pytest.mark.parametrize(
    "independent", ["", "<tr><td>Weight</td><td>1</td><td>2</td><td>3</td></tr>"]
)
def test_crossed_spans_never_turn_into_positional_field_names(independent):
    part = _part(f"""<table><thead>
      <tr><th>Age</th><th colspan="3">CI</th></tr>
      <tr><th>Age</th><th>Lower</th><th colspan="2">Upper</th></tr></thead>
      <tbody><tr><td>Age</td><td colspan="2">0.98</td><td>1.14</td></tr>
        {independent}</tbody></table>""")
    output = table_fragment(part).text
    assert '<td colspan="2">0.98</td><td>1.14</td>' in output
    assert output.count("0.98") == 1 and output.count("1.14") == 1
    assert not independent or independent in output


def test_empty_table_is_not_a_caption_only_success():
    _part("<table><caption>Numbers</caption></table>", status="missing")


def test_multiple_contiguous_direct_row_groups_have_independent_zero_spans():
    part = _part("""<table><tr><td rowspan="0">A</td><td>B</td></tr>
       <tr><td>C</td></tr><tbody><tr><td>D</td><td>E</td></tr></tbody>
       <tr><td>F</td><td>G</td></tr></table>""")
    assert [len(g.rows) for g in part.groups] == [2, 1, 1]
    assert part.groups[0].rows[0][0].declared_rowspan == "0"
    assert part.grid[1] == (Covered("c1"), Occupied("c3"))
    assert part.grid[2] == (Occupied("c4"), Occupied("c5"))


def test_header_references_remap_ids_as_a_pair_and_ambiguous_ids_degrade():
    raw = """<table><tr><th id="a">A</th><th id="b">B</th></tr>
        <tr><td headers="b">1</td><td headers="a">2</td></tr></table>"""
    part = _part(raw)
    assert part.format == "semantic_html"
    soup = BeautifulSoup(table_fragment(part).text, "html.parser")
    assert [x["headers"] for x in soup.select("td")] == [
        [th["id"]] for th in reversed(soup.select("th"))
    ]
    ambiguous = _part(raw.replace('id="b"', 'id="a"'), status="unresolved")
    assert "invalid_header_reference" in ambiguous.reasons
    assert "headers=" not in table_fragment(ambiguous).text


@pytest.mark.parametrize("source, status", [("9", "unresolved"), ("2", "exact")])
def test_a_shorter_span_cannot_be_invented_for_a_ragged_table(source, status):
    part = _part(
        f"""<table><tr><td rowspan="{source}">A</td><td>1</td></tr>
      <tr><td>2</td></tr><tr><td/><td>3</td></tr></table>""",
        status=status,
    )
    output = table_fragment(part).text
    if status == "unresolved":
        assert 'data-source-rowspan="9"' in output and " rowspan=" not in output
        assert "rowspan_clamped_to_row_group" not in part.reasons
        assert "<td></td><td>3</td>" in output
    else:
        assert ' rowspan="2"' in output


@pytest.mark.parametrize(
    ("heading", "format_"),
    [
        ("<thead><tr><th>A</th></tr></thead>", "pipe_markdown"),
        ("", "semantic_html"),
    ],
)
def test_table_cell_keeps_adjacent_inline_formula_delimiters_separate(heading, format_):
    part = _part(
        f"<table>{heading}<tbody><tr><td>"
        "<inline-formula><tex-math>x</tex-math></inline-formula>"
        "<inline-formula><tex-math>y</tex-math></inline-formula>"
        " × <inline-formula><tex-math>z</tex-math></inline-formula>"
        "</td></tr></tbody></table>"
    )
    assert part.format == format_
    (paragraph,) = part.groups[-1].rows[0][0].content
    x, y, times, z = paragraph.content
    assert (x.latex, y.latex, times.value, z.latex) == ("x", "y", " × ", "z")
    assert "$x$ $y$ × $z$" in table_fragment(part).text


@pytest.mark.parametrize("kind", ["inline", "block"])
def test_two_native_math_nodes_keep_independent_locations_and_display_modes(kind):
    html = f"""<table><thead><tr><th>A</th></tr></thead><tbody><tr><td>
        <math display="{kind}"><mi>x</mi></math> and <math><mi>y</mi></math>
        </td></tr></tbody></table>"""
    page = BeautifulSoup(html, "html.parser")
    (part,) = _parts(page.table)
    (original,) = observe_table(page.table, source="/table[1]")
    header, body = part.groups
    cell = body.rows[0][0]
    (block,) = cell.content
    x, space, y = block.content
    assert (x.latex, y.latex) == ("x", "y")
    assert x.source.node_path.endswith("/td[1]/math[1]")
    assert y.source.node_path.endswith("/td[1]/math[2]")
    assert x.display == (kind == "block") and not y.display
    assert part.format == ("semantic_html" if x.display else "pipe_markdown")

    def changed(left, right):
        value = replace(block, content=(left, space, right))
        row = (replace(cell, content=(value,)),)
        return replace(part, groups=(header, replace(body, rows=(row,))))

    def issues(damaged):
        restored = table_part_from_payload(json.loads(json.dumps(asdict(damaged))))
        checks = Checks()
        check_table_part(checks, original, restored)
        return checks

    swapped = changed(replace(x, source=y.source), replace(y, source=x.source))
    assert table_fragment(swapped).text == table_fragment(part).text
    assert "object_binding_unresolved" in issues(swapped).codes("G4")
    assert "inline_semantics_lost" in issues(
        changed(replace(x, display=not x.display), y)
    ).codes("G2")
    if x.display:
        assert "table_column_mapping_unresolved" in issues(
            replace(part, format="pipe_markdown")
        ).codes("G4")

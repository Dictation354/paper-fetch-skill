"""Direct source vs hand-declared IR and actual file controls, F05–F07 and F12."""

import json
from dataclasses import asdict, replace

import pytest
from bs4 import BeautifulSoup
from defusedxml.ElementTree import fromstring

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
    table_part_from_payload,
)
from paper_fetch.models.segments import (
    Link,
    ListBlock,
    MathInline,
    Paragraph,
    SourceRef,
    Styled,
    Text,
)
from tests.support.table_evidence import simple_part
from tests.support.verification.fidelity import Checks
from tests.support.verification.table_fidelity import (
    check_rendered_table,
    check_table_part,
    observe_table,
)

BASE = "https://journal.example/papers/1"
BAD_MAPPING = "table_column_mapping_unresolved"
TABLE = "/table[1]"
THEAD = TABLE + "/thead[1]"
TBODY = TABLE + "/tbody[1]"


def ref(path, role="table_cell"):
    return SourceRef("primary", path, role)


def cell(path, key, value, tag="td", **attrs):
    source = ref(path)
    content = (Paragraph(source, (Text(source, value),)),) if value else ()
    return SourceCell(key, source, tag, content, **attrs)


def group(path, *rows, role="tbody"):
    return RowGroup(ref(path, "row_group"), role, tuple(rows))


def table(groups, grid, **fields):
    return TablePart(
        **dict(
            dict(
                part_id="part-1",
                source=ref(TABLE, "table_body"),
                groups=groups,
                grid=grid,
                status="exact",
                reasons=(),
                format="semantic_html",
            ),
            **fields,
        )
    )


def observe(raw, provider=""):
    node = BeautifulSoup(raw, "html.parser").table if isinstance(raw, str) else raw
    (item,) = observe_table(node, source=TABLE, provider=provider, source_url=BASE)
    return item


def frozen(part, visible):
    checks = Checks()
    check_rendered_table(checks, part, visible, target="body.md@200")
    return checks


def model(expected, actual):
    # All checks must also work after crossing the JSON model boundary.
    checks = Checks()
    decoded = table_part_from_payload(json.loads(json.dumps(asdict(actual))))
    assert decoded == actual
    check_table_part(checks, expected, decoded)
    return checks


def changed(part, gi, ri, ci, **changes):
    g = part.groups[gi]
    rows = list(g.rows)
    c = rows[ri][ci]
    rows[ri] = (*rows[ri][:ci], replace(c, **changes), *rows[ri][ci + 1 :])
    groups = list(part.groups)
    groups[gi] = replace(g, rows=tuple(rows))
    return replace(part, groups=tuple(groups))


HEADER = (
    '<thead><tr><th rowspan="6">Area (km<sup>2</sup>)</th>'
    '<th colspan="2">Rate</th></tr><tr><th>GPP</th><th>NEE</th></tr></thead>'
)
DATA = "<tbody><tr><td>0.82</td><td>2469.16</td><td></td></tr><tr><td>1</td><td>2</td><td>−13.35</td></tr></tbody>"
SOURCE = "<table>" + HEADER + DATA + "</table>"
DELIVERY = SOURCE.replace('rowspan="6"', 'rowspan="2"')


def controlled_part():
    area = cell(THEAD + "/tr[1]/th[1]", "area", "", "th", declared_rowspan="6")
    a = area.source
    area = replace(
        area,
        content=(
            Paragraph(
                a,
                (Text(a, "Area (km"), Styled(a, "sup", (Text(a, "2"),)), Text(a, ")")),
            ),
        ),
    )
    header = group(
        THEAD,
        (
            area,
            cell(THEAD + "/tr[1]/th[2]", "rate", "Rate", "th", declared_colspan="2"),
        ),
        (
            cell(THEAD + "/tr[2]/th[1]", "gpp", "GPP", "th"),
            cell(THEAD + "/tr[2]/th[2]", "nee", "NEE", "th"),
        ),
        role="thead",
    )
    body = group(
        TBODY,
        (
            cell(TBODY + "/tr[1]/td[1]", "v1", "0.82"),
            cell(TBODY + "/tr[1]/td[2]", "v2", "2469.16"),
            cell(TBODY + "/tr[1]/td[3]", "v3", ""),
        ),
        (
            cell(TBODY + "/tr[2]/td[1]", "v4", "1"),
            cell(TBODY + "/tr[2]/td[2]", "v5", "2"),
            cell(TBODY + "/tr[2]/td[3]", "v6", "−13.35"),
        ),
    )
    return table(
        (header, body),
        (
            (Occupied("area"), Occupied("rate"), Covered("rate")),
            (Covered("area"), Occupied("gpp"), Occupied("nee")),
            (Occupied("v1"), Occupied("v2"), ExplicitEmpty("v3")),
            (Occupied("v4"), Occupied("v5"), Occupied("v6")),
        ),
        status="normalized",
        reasons=("rowspan_clamped_to_row_group",),
    )


def test_f05_caption_cannot_stand_in_for_a_table_body():
    raw = observe("<table><caption>Caption</caption></table>")
    assert "table_body_missing" in model(raw, table((), (), status="missing")).codes(
        "G3"
    )
    assert "table_body_missing" in frozen(controlled_part(), "<table></table>").codes(
        "G3"
    )


def test_f06_clamped_owner_units_and_header_paths():
    evidence = observe(SOURCE)
    part = controlled_part()
    assert not model(evidence, part).issues
    assert not frozen(part, DELIVERY).issues
    assert BAD_MAPPING in model(
        evidence, changed(part, 0, 0, 0, declared_rowspan="2")
    ).codes("G4")
    assert BAD_MAPPING in model(evidence, replace(part, reasons=())).codes("G4")
    wrong = replace(part, grid=part.grid[:2] + tuple(reversed(part.grid[2:])))
    assert BAD_MAPPING in model(evidence, wrong).codes("G4")
    wrong = replace(
        part, grid=(part.grid[0], (Covered("rate"), *part.grid[1][1:]), *part.grid[2:])
    )
    assert BAD_MAPPING in model(evidence, wrong).codes("G4")


@pytest.mark.parametrize(
    "gi,ri,before,after",
    [
        (0, 1, "GPP</th><th>NEE", "NEE</th><th>GPP"),
        (1, 0, "0.82</td><td>2469.16", "2469.16</td><td>0.82"),
    ],
)
def test_f06_consistent_model_and_file_still_fail(gi, ri, before, after):
    expected = observe(SOURCE)
    original = controlled_part()
    a, b = original.groups[gi].rows[ri][:2]
    wrong = changed(
        changed(original, gi, ri, 0, content=b.content), gi, ri, 1, content=a.content
    )
    delivered = DELIVERY.replace(before, after)
    assert not frozen(wrong, delivered).issues
    assert BAD_MAPPING in model(expected, wrong).codes("G4")
    assert "artifact_semantics_mismatch" in frozen(original, delivered).codes("G5")


@pytest.mark.parametrize("fault", ["empty", "merged", "units"])
def test_f06_cell_boundaries_and_exponents(fault):
    part = controlled_part()
    header, body = part.groups
    first, second = body.rows
    code = "cell_boundary_lost"
    if fault == "empty":
        bad = replace(part, groups=(header, replace(body, rows=(first[:2], second))))
        text = DELIVERY.replace("<td></td>", "")
    elif fault == "merged":
        bad = replace(part, groups=(header, replace(body, rows=(first + second,))))
        text = DELIVERY.replace("</tr><tr><td>1", "<td>1")
    else:
        a = header.rows[0][0].source
        bad = changed(part, 0, 0, 0, content=(Paragraph(a, (Text(a, "Area (km2)"),)),))
        text = DELIVERY.replace("<sup>2</sup>", "2")
        code = BAD_MAPPING
    assert code in model(observe(SOURCE), bad).codes("G4")
    assert code in frozen(part, text).codes("G4")
    assert "artifact_semantics_mismatch" in frozen(part, text).codes("G5")


def test_f06_conflicting_last_row_must_stay_physical_even_if_another_span_would_fit():
    raw = (
        '<table><tbody><tr><td rowspan="9">A</td><td>1</td></tr>'
        "<tr><td>2</td></tr><tr><td></td><td>3</td></tr></tbody></table>"
    )
    evidence = observe(raw, "science")
    body = group(
        TBODY,
        (
            cell(TBODY + "/tr[1]/td[1]", "a", "A", declared_rowspan="9"),
            cell(TBODY + "/tr[1]/td[2]", "1", "1"),
        ),
        (cell(TBODY + "/tr[2]/td[1]", "2", "2"),),
        (cell(TBODY + "/tr[3]/td[1]", "e", ""), cell(TBODY + "/tr[3]/td[2]", "3", "3")),
    )
    part = table(
        (body,),
        (
            (Occupied("a"), Occupied("1"), Missing()),
            (Covered("a"), Occupied("2"), Missing()),
            (Covered("a"), ExplicitEmpty("e"), Occupied("3")),
        ),
        status="unresolved",
        reasons=(BAD_MAPPING,),
    )
    assert model(evidence, part).codes("G4") == (BAD_MAPPING,)
    forged = replace(
        changed(part, 0, 0, 0, declared_rowspan="2"),
        status="exact",
        reasons=(),
        grid=(
            (Occupied("a"), Occupied("1")),
            (Covered("a"), Occupied("2")),
            (ExplicitEmpty("e"), Occupied("3")),
        ),
    )
    assert not model(observe(raw.replace('rowspan="9"', 'rowspan="2"')), forged).issues
    assert BAD_MAPPING in model(evidence, forged).codes("G4")
    visible = raw.replace("<table>", '<table data-grid-status="unresolved">').replace(
        "rowspan=", "data-source-rowspan="
    )
    assert not frozen(part, visible).issues
    assert "artifact_semantics_mismatch" in frozen(
        part, visible.replace("data-source-rowspan", "rowspan")
    ).codes("G5")


def test_direct_rows_are_contiguous_groups_and_zero_is_not_one():
    raw = (
        '<table><tr><td rowspan="0">A</td><td>1</td></tr><tr><td>2</td></tr>'
        "<tbody><tr><td>3</td><td>4</td></tr></tbody>"
        "<tr><td>5</td><td>6</td></tr></table>"
    )
    first = TABLE + "/tr[1]"
    last = TABLE + "/tr[3]"
    groups = (
        group(
            first,
            (
                cell(first + "/td[1]", "a", "A", declared_rowspan="0"),
                cell(first + "/td[2]", "1", "1"),
            ),
            (cell(TABLE + "/tr[2]/td[1]", "2", "2"),),
        ),
        group(
            TBODY,
            (
                cell(TBODY + "/tr[1]/td[1]", "3", "3"),
                cell(TBODY + "/tr[1]/td[2]", "4", "4"),
            ),
        ),
        group(last, (cell(last + "/td[1]", "5", "5"), cell(last + "/td[2]", "6", "6"))),
    )
    part = table(
        groups,
        (
            (Occupied("a"), Occupied("1")),
            (Covered("a"), Occupied("2")),
            (Occupied("3"), Occupied("4")),
            (Occupied("5"), Occupied("6")),
        ),
    )
    assert not model(observe(raw), part).issues
    assert not frozen(part, raw.replace('rowspan="0"', 'rowspan="2"')).issues
    assert BAD_MAPPING in model(
        observe(raw), changed(part, 0, 0, 0, declared_rowspan="1")
    ).codes("G4")


def test_science_scope_and_one_trailing_missing_do_not_hide_other_holes():
    raw = (
        '<table><thead><tr><th scope="col">A</th><th scope="col">B</th></tr></thead>'
        '<tbody><tr><th scope="row">X</th></tr></tbody></table>'
    )
    header = group(
        THEAD,
        (
            cell(THEAD + "/tr[1]/th[1]", "a", "A", "th", scope="col"),
            cell(THEAD + "/tr[1]/th[2]", "b", "B", "th", scope="col"),
        ),
        role="thead",
    )
    body = group(TBODY, (cell(TBODY + "/tr[1]/th[1]", "x", "X", "th", scope="row"),))
    part = table(
        (header, body),
        ((Occupied("a"), Occupied("b")), (Occupied("x"), Missing())),
        format="pipe_markdown",
        status="normalized",
        reasons=("source_trailing_cell_missing",),
    )
    assert not model(observe(raw, "science"), part).issues
    assert not frozen(part, "| A | B |\n| --- | --- |\n| X | |").issues
    assert BAD_MAPPING in model(observe(raw), part).codes("G4")
    wrong = replace(part, grid=(part.grid[0], (Occupied("x"), ExplicitEmpty("y"))))
    assert BAD_MAPPING in model(observe(raw, "science"), wrong).codes("G4")
    bad = raw.replace("</tbody>", "<tr><td>Y</td></tr></tbody>")
    assert "cell_boundary_lost" in model(observe(bad, "science"), part).codes("G4")


def test_cals_parts_have_independent_named_columns_and_row_rules():
    source = (
        '<table-wrap><table><tgroup cols="2"><colspec colname="a"/><colspec colname="b"/>'
        '<spanspec spanname="ab" namest="a" nameend="b"/>'
        '<thead><row><entry spanname="ab">Title</entry></row></thead>'
        '<tbody><row><entry colname="a" morerows="1">A</entry><entry>B</entry></row>'
        '<row><entry colname="b">C</entry></row></tbody></tgroup>'
        '<tgroup cols="1"><colspec colname="b"/><tbody><row><entry colname="b">D</entry></row>'
        "</tbody></tgroup></table></table-wrap>"
    )
    start = "/table-wrap[1]"
    one = start + TABLE + "/tgroup[1]"
    two = start + TABLE + "/tgroup[2]"
    head = one + "/thead[1]"
    body = one + "/tbody[1]"
    other = two + "/tbody[1]"
    first = table(
        (
            group(
                head,
                (
                    cell(
                        head + "/row[1]/entry[1]", "t", "Title", "entry", spanname="ab"
                    ),
                ),
                role="thead",
            ),
            group(
                body,
                (
                    cell(
                        body + "/row[1]/entry[1]",
                        "a",
                        "A",
                        "entry",
                        colname="a",
                        morerows="1",
                    ),
                    cell(body + "/row[1]/entry[2]", "b", "B", "entry"),
                ),
                (cell(body + "/row[2]/entry[1]", "c", "C", "entry", colname="b"),),
            ),
        ),
        (
            (Occupied("t"), Covered("t")),
            (Occupied("a"), Occupied("b")),
            (Covered("a"), Occupied("c")),
        ),
        source=ref(one, "table_body"),
        declared_cols="2",
        columns=(ColumnSpec("a"), ColumnSpec("b")),
        spans=(SpanSpec("ab", "a", "b"),),
    )
    second = table(
        (
            group(
                other,
                (cell(other + "/row[1]/entry[1]", "d", "D", "entry", colname="b"),),
            ),
        ),
        ((Occupied("d"),),),
        source=ref(two, "table_body"),
        declared_cols="1",
        columns=(ColumnSpec("b"),),
    )
    e1, e2 = observe_table(fromstring(source), source=start)
    assert not model(e1, first).issues and not model(e2, second).issues
    assert not frozen(
        first,
        '<table><thead><tr><th colspan="2">Title</th></tr></thead><tbody>'
        '<tr><td rowspan="2">A</td><td>B</td></tr><tr><td>C</td></tr></tbody></table>',
    ).issues
    for a, b in [
        ('morerows="1"', 'morerows="6"'),
        ('nameend="b"', 'nameend="c"'),
        ('cols="2"', 'cols="1"'),
    ]:
        bad, good = observe_table(fromstring(source.replace(a, b)), source=start)
        assert BAD_MAPPING in model(bad, first).codes("G4")
        assert not model(good, second).issues


def test_explicit_headers_require_safe_matching_ids():
    raw = (
        '<table><thead><tr><th id="a">A</th><th id="b">B</th></tr></thead>'
        '<tbody><tr><td headers="b">X</td><td headers="a">Y</td></tr></tbody></table>'
    )
    part = replace(simple_part(TABLE, ("A", "B"), ("X", "Y")), format="semantic_html")
    for i, key in enumerate(("a", "b")):
        part = changed(part, 0, 0, i, native_id=key)
        part = changed(part, 1, 0, 1 - i, headers=(key,))
    assert not model(observe(raw), part).issues
    remapped = raw.replace('"a"', '"head-1"').replace('"b"', '"head-2"')
    assert not frozen(part, remapped).issues
    assert BAD_MAPPING in frozen(
        part, remapped.replace('headers="head-1"', 'headers="head-2"')
    ).codes("G4")
    for broken in (
        raw.replace('id="a"', 'id="b"'),
        raw.replace('headers="b"', 'headers="c"'),
    ):
        assert BAD_MAPPING in model(observe(broken), part).codes("G4")
    assert "artifact_semantics_mismatch" in frozen(
        part, raw.replace("<table>", '<table onclick="x()">')
    ).codes("G5")


def test_excessive_dimensions_keep_source_without_expansion():
    raw = '<table><tbody><tr><td colspan="99999999999">A</td></tr></tbody></table>'
    body = group(
        TBODY, (cell(TBODY + "/tr[1]/td[1]", "a", "A", declared_colspan="99999999999"),)
    )
    part = table(
        (body,), (), status="unresolved", reasons=("dimension_limit", BAD_MAPPING)
    )
    assert model(observe(raw), part).codes("G4") == (BAD_MAPPING,)
    assert BAD_MAPPING in model(
        observe(raw), replace(part, status="exact", grid=((Occupied("a"),),))
    ).codes("G4")
    visible = raw.replace("<table>", '<table data-grid-status="unresolved">').replace(
        "colspan=", "data-source-colspan="
    )
    assert not frozen(part, visible).issues


def control_cell(*blocks):
    return table(
        (group(TBODY, (SourceCell("value", VALUE, "td", blocks),)),),
        ((Occupied("value"),),),
    )


VALUE = ref(TBODY + "/tr[1]/td[1]")
FORMULA = ref(VALUE.node_path + "/inline-formula[1]", "formula")
XML = (
    '<table xmlns:xlink="http://www.w3.org/1999/xlink"><tbody><tr><td>'
    "<p>10</p><p>20</p><list><list-item>p<sub>1</sub></list-item></list>"
    '<ext-link xlink:href="../units">unit</ext-link> tail '
    "<inline-formula><tex-math>x &lt; 5</tex-math></inline-formula>"
    "</td></tr></tbody></table>"
)
VISIBLE = (
    "<table><tbody><tr><td><p>10</p><p>20</p><ul><li>p<sub>1</sub></li></ul>"
    '<a href="https://journal.example/units">unit</a> tail $x &lt; 5$</td></tr></tbody></table>'
)


def f07_blocks():
    mixed = replace(VALUE, role="table_cell_text")
    label = Paragraph(
        mixed, (Text(VALUE, "p"), Styled(VALUE, "sub", (Text(VALUE, "1"),)))
    )
    return (
        Paragraph(VALUE, (Text(VALUE, "10"),)),
        Paragraph(VALUE, (Text(VALUE, "20"),)),
        ListBlock(VALUE, False, ((label,),)),
        Paragraph(
            mixed,
            (
                Link(VALUE, "https://journal.example/units", (Text(VALUE, "unit"),)),
                Text(VALUE, " tail "),
                MathInline(FORMULA, "x < 5"),
            ),
        ),
    )


@pytest.mark.parametrize(
    "before,after,gate,code",
    [
        ("<p>10</p><p>20</p>", "1020", "G4", "cell_boundary_lost"),
        ("<ul><li>p<sub>1</sub></li></ul>", "p1", "G4", "cell_boundary_lost"),
        (
            "https://journal.example/units",
            "../units",
            "G4",
            "reference_target_mismatch",
        ),
        ("$x &lt; 5$", "$y &lt; 5$", "G2", "inline_semantics_lost"),
        (" tail ", "", "G2", "inline_semantics_lost"),
    ],
)
def test_f07_semantic_cell_content_with_tail_and_real_link(before, after, gate, code):
    expected = observe(fromstring(XML))
    part = control_cell(*f07_blocks())
    assert not model(expected, part).issues
    assert not frozen(part, VISIBLE).issues
    assert code in frozen(part, VISIBLE.replace(before, after)).codes(gate)


def test_f07_model_and_file_agree_on_a_lost_boundary():
    expected = observe(
        fromstring("<table><tbody><tr><td><p>10</p><p>20</p></td></tr></tbody></table>")
    )
    good = control_cell(*f07_blocks()[:2])
    bad = control_cell(Paragraph(VALUE, (Text(VALUE, "1020"),)))
    file = "<table><tbody><tr><td>1020</td></tr></tbody></table>"
    assert not model(expected, good).issues
    assert not frozen(bad, file).issues
    assert "cell_boundary_lost" in model(expected, bad).codes("G4")
    assert "cell_boundary_lost" in frozen(good, file).codes("G4")


@pytest.mark.parametrize(
    "source,correct,corrupt",
    [
        ("<mi>x</mi>", "x", "y"),
        ('<mn mathvariant="fraktur">1</mn>', r"\mathfrak{1}", "1"),
        ("<mi>ϱ</mi>", r"\varrho", r"\pi"),
        (
            '<mi mathvariant="normal">…</mi>',
            r'\mmlToken{mi}[mathvariant="normal"]{…}',
            r"\cdots",
        ),
        ('<mi mathvariant="italic">✓</mi>', r"\mathit{✓}", "x"),
        ("<msub><mi>x</mi><mn>2</mn></msub>", "x_{2}", "x^{2}"),
        ("<mfrac><mi>x</mi><mi>y</mi></mfrac>", r"\frac{x}{y}", r"\frac{y}{x}"),
        ("<mo>~</mo>", r"\sim", "="),
        ("<mo>≅</mo>", r"\cong", r"\sim"),
        ("<mo>↦</mo>", r"\mapsto", r"\to"),
        ("<mo>≶</mo>", r"\lessgtr", "<"),
        ("<mo>∓</mo>", r"\mp", r"\pm"),
        ("<mo>…</mo>", r"\ldots", r"\cdots"),
        ("<mo>↔</mo>", r"\leftrightarrow", r"\rightarrow"),
        ("<mo>⇔</mo>", r"\Leftrightarrow", r"\leftrightarrow"),
        ("<mo>≍</mo>", r"\asymp", r"\sim"),
        ("<mo>‖</mo><mi>y</mi><mo>‖</mo>", r"\left\|y\right\|", "|y|"),
        (
            r"<msub><mtext>M\_NDVI</mtext><mi>i</mi></msub>",
            r"\text{M\_NDVI}_{i}",
            r"M_{NDVI}_{i}",
        ),
        ("<munder><mi>B</mi><mo>⏟</mo></munder>", r"\underbrace{B}", "B"),
        ("<mtext>and\\</mtext>", r"\text{and\textbackslash{}}", r"\text{and}"),
        (
            '<mfenced open="[" close="]"><mtable><mtr><mtd><mi>x</mi></mtd></mtr>'
            "<mtr><mtd><mi>y</mi></mtd></mtr></mtable></mfenced>",
            r"\begin{bmatrix}x \\ y\end{bmatrix}",
            r"\begin{bmatrix}x & y\end{bmatrix}",
        ),
    ],
)
def test_f07_mathml_requires_source_symbols_and_structure(source, correct, corrupt):
    raw = f"<table><tbody><tr><td><inline-formula><math>{source}</math></inline-formula></td></tr></tbody></table>"
    expected = observe(fromstring(raw))
    part = control_cell(Paragraph(VALUE, (MathInline(FORMULA, correct),)))
    wrong = control_cell(Paragraph(VALUE, (MathInline(FORMULA, corrupt),)))
    visible = f"<table><tbody><tr><td>${correct}$</td></tr></tbody></table>"
    assert not model(expected, part).issues
    assert not frozen(part, visible).issues
    assert "inline_semantics_lost" in model(expected, wrong).codes("G2")
    assert "artifact_semantics_mismatch" in frozen(
        part, visible.replace(correct, corrupt)
    ).codes("G5")


def test_f07_literal_formula_fallback_cannot_drop_its_diagnostic():
    raw = "<table><tbody><tr><td><inline-formula>literal</inline-formula></td></tr></tbody></table>"
    evidence = observe(fromstring(raw))
    diagnosed = control_cell(
        Paragraph(VALUE, (MathInline(FORMULA, "literal", degraded=True),))
    )
    assert model(evidence, diagnosed).codes("G2") == ("formula_degraded",)
    silent = control_cell(Paragraph(VALUE, (MathInline(FORMULA, "literal"),)))
    assert "formula_diagnostic_missing" in model(evidence, silent).codes("G4")


def test_f12_pipe_escape_and_empty_cells_are_read_from_frozen_bytes():
    part = simple_part(TABLE, ("X", "Y"), ("A|B", ""))
    mixed = Paragraph(
        VALUE, (Text(VALUE, "A|B\nx"), Styled(VALUE, "sup", (Text(VALUE, "2"),)))
    )
    part = changed(part, 1, 0, 0, content=(mixed,))
    pipe = "| X | Y |\n| --- | --- |\n| A\\|B<br>x<sup>2</sup> | |"
    assert not frozen(part, pipe).issues
    assert "artifact_semantics_mismatch" in frozen(
        part, pipe.replace("\\|", "|")
    ).codes("G5")
    assert "artifact_semantics_mismatch" in frozen(part, pipe[:-1]).codes("G5")


@pytest.mark.parametrize(
    "literal",
    ["One costs $2.25 or twelve for $24.", r"Enter $\log_2 x$.", r"Use $$x-1$$."],
)
def test_text_dollars_in_a_table_are_not_math_nodes(literal):
    raw = "<table><tbody><tr><td>{}</td></tr></tbody></table>"
    block = Paragraph(replace(VALUE, role="table_cell_text"), (Text(VALUE, literal),))
    part = control_cell(block)
    assert not model(observe(raw.format(literal)), part).issues
    assert not frozen(part, raw.format(literal)).issues
    for bad in (
        literal.replace("$", "", 1),
        literal.replace("$", "€"),
        "<em>" + literal + "</em>",
    ):
        assert "inline_semantics_lost" in frozen(part, raw.format(bad)).codes("G2")

    expression = control_cell(replace(block, content=(MathInline(FORMULA, "x-1"),)))
    assert not frozen(expression, raw.format("$x-1$")).issues
    assert "inline_semantics_lost" in frozen(expression, raw.format("x-1")).codes("G2")


def test_legend_tokens_remain_in_their_original_cell_and_line():
    """A constructed two-colour key, two source lines and a nested override."""
    from paper_fetch.extraction.table_parts import table_fragment
    from paper_fetch.models.segments import ColoredText

    original = """<figure class="ltx_table"><figcaption><span class="ltx_tag_table">1</span>
    <span class="ltx_text" style="--ltx-fg-color:#008080;">A</span>
    <span class="ltx_text" style="--ltx-fg-color:#FF0000;">B</span></figcaption>
    <table><tbody><tr><td><span class="ltx_tabular">
    <span class="ltx_tr"><span class="ltx_td"><span class="ltx_text ltx_underline"
    style="--ltx-fg-color:#008080;">a<span class="ltx_text"
    style="--ltx-fg-color:#FF0000;">b</span> </span></span></span>
    <span class="ltx_tr"><span class="ltx_td">c</span></span>
    </span></td></tr></tbody></table></figure>"""
    red = ColoredText(VALUE, "span", (Text(VALUE, "b"),), "#FF0000")
    teal = ColoredText(VALUE, "u", (Text(VALUE, "a"), red, Text(VALUE, " ")), "#008080")
    block = Paragraph(
        replace(VALUE, role="table_cell_text"), (teal, Text(VALUE, "\nc"))
    )
    part = control_cell(block)
    expected = observe(original, "arxiv")
    assert not model(expected, part).issues
    wrong = replace(teal, color="#FF0000")
    assert BAD_MAPPING in model(
        expected, control_cell(replace(block, content=(wrong, block.content[1])))
    ).codes("G4")
    visible = (
        '<table>\n<tbody>\n<tr><td><u style="color:#008080">a'
        '<span style="color:#FF0000">b</span> </u><br>c</td></tr>\n</tbody>\n</table>'
    )
    assert table_fragment(part).text == visible
    assert not frozen(part, visible).issues
    for fault in (
        visible.replace("#008080", "#FF0000"),
        visible.replace("<br>", " "),
        visible.replace("<br>", "</td><td>"),
        visible.replace(" </u>", "</u> "),
        visible.replace("#FF0000", "#FF0000;background:url(x)"),
        visible.replace("color:#008080", "text-decoration-style:double"),
    ):
        assert frozen(part, fault).issues

    pipe = simple_part(TABLE, ("Value", "Count"), ("a", "1"))
    pipe = changed(pipe, 1, 0, 0, content=(block,))
    delivered = table_fragment(pipe).text
    assert visible.split("<td>")[1].split("</td>")[0] in delivered
    assert not frozen(pipe, delivered).issues
    assert frozen(pipe, delivered.replace("#008080", "#FF0000")).issues


def test_only_a_registered_cell_prefix_preserves_algorithm_indentation():
    from paper_fetch.extraction.rich_text import read_blocks
    from paper_fetch.extraction.source_ledger import mark_paths
    from paper_fetch.extraction.table_parts import table_fragment

    prefix = "\xa0\xa02:" + "\xa0" * 4
    raw = f'<table><tbody><tr><td data-paper-fetch-indent="true">{prefix}<i>x</i>   next</td></tr></tbody></table>'
    root = BeautifulSoup(raw, "html.parser")
    mark_paths(root)
    assert not root.td.has_attr("data-paper-fetch-indent")
    assert read_blocks(root.td, VALUE)[0].content[0].value == "2: "
    root.td["data-paper-fetch-indent"] = "true"
    (block,) = read_blocks(root.td, VALUE)
    assert block.content[0].value == prefix
    assert block.content[-1].value == " next"
    part = control_cell(block)
    decoded = table_part_from_payload(json.loads(json.dumps(asdict(part))))
    assert f"<td>{prefix}<em>x</em> next</td>" in table_fragment(decoded).text


@pytest.mark.parametrize(("style", "marker"), [("strong", "**"), ("em", "*")])
def test_pipe_emphasis_on_punctuation_between_digits(style, marker):
    """Constructed boundary from the activated-token column of a LaTeXML table."""
    from markdown_it import MarkdownIt

    from paper_fetch.extraction.table_parts import table_fragment
    from paper_fetch.models.segments import render_inline

    content = (
        Text(VALUE, "12"),
        Styled(VALUE, style, (Text(VALUE, ":"),)),
        Text(VALUE, "30 and "),
        Styled(VALUE, style, (Text(VALUE, "evening"),)),
    )
    block = Paragraph(replace(VALUE, role="table_cell_text"), content)
    part = changed(
        simple_part(TABLE, ("Time", "Count"), ("a", "1")), 1, 0, 0, content=(block,)
    )
    expected = f"12<{style}>:</{style}>30 and {marker}evening{marker}"
    assert render_inline(content).text == expected
    actual = table_fragment(part).text
    reader = MarkdownIt().enable("table")
    cell = BeautifulSoup(reader.render(actual), "html.parser").td
    assert cell.get_text() == "12:30 and evening"
    assert [n.string for n in cell.find_all(style)] == [":", "evening"]
    assert expected in actual
    assert not frozen(part, actual).issues
    broken = actual.replace(f"<{style}>:</{style}>", f"{marker}:{marker}")
    assert frozen(part, broken).issues


def test_table_highlight_stays_on_its_value_and_uses_only_a_plain_background():
    from paper_fetch.models.segments import ColoredText

    value = ColoredText(VALUE, "mark", (Text(VALUE, "32.0"),), "#FFE6E6")
    part = control_cell(Paragraph(replace(VALUE, role="table_cell_text"), (value,)))
    raw = (
        '<table><tbody><tr><td><mark style="background-color:#FFE6E6">32.0</mark>'
        "</td></tr></tbody></table>"
    )
    assert not frozen(part, raw).issues
    for fault in (
        raw.replace("32.0", "32"),
        raw.replace("mark", "span"),
        raw.replace("background-", ""),
        raw.replace("#FFE6E6", "#FFE6E6;background:url(x)"),
        raw.replace("32.0", "<em>32.0</em>"),
        raw.replace("#FFE6E6", "#FF66E6"),
    ):
        assert frozen(part, fault).issues


@pytest.mark.parametrize("pipe", [False, True])
def test_table_citation_preserves_ftp_but_rejects_script_links(pipe):
    from paper_fetch.extraction.table_parts import _inline

    source = ref(TBODY)
    link = Link(source, "ftp://data.example/file.txt", (Text(source, "series"),))
    rendered = _inline((link,), None, pipe=pipe)
    assert rendered.text == (
        "[series](ftp://data.example/file.txt)"
        if pipe
        else '<a href="ftp://data.example/file.txt">series</a>'
    )
    with pytest.raises(ValueError, match="Invalid table link destination"):
        _inline((replace(link, destination="javascript:alert(1)"),), None, pipe=pipe)

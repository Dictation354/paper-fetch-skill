"""Freeze each source before damaging the working tree, ledger or assembled model."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from paper_fetch.models.segments import Text
from paper_fetch.providers import _article_markdown_jats
from paper_fetch.providers.plos import PlosClient
from tests.support.fidelity_sources import JATS_CONTROL
from tests.support.jats_delivery import history, lookup
from tests.support.jats_delivery import paper as paper
from tests.support.springer_delivery import (
    TABLE_HTML,
    TABLE_URL,
    report_for,
)
from tests.support.springer_delivery import nature as nature
from tests.support.verification.comparisons import comparison as comparison


def _inject(monkeypatch, change):
    build = PlosClient.to_article_model

    def damaged(*args, **kwargs):
        article = build(*args, **kwargs)
        change(article)
        return article

    monkeypatch.setattr(PlosClient, "to_article_model", damaged)


def _read(comparison, paper, capsys, gate, code, *, delivery=None, **source):
    receipt = paper(
        "--format",
        "both",
        "--max-tokens",
        "full_text",
        "--include-refs",
        "all",
        "--save-source-snapshot",
        **source,
    )
    record = history(receipt)
    acceptance = record["acceptance"]
    fidelity = acceptance["fidelity"]
    assert receipt["target_satisfied"]
    assert fidelity["scope"] == "fulltext"
    if code:
        assert code in comparison.codes(gate)
        assert acceptance["overall"] != "complete" or not fidelity["issue_codes"]
    else:
        assert fidelity["status"] == "passed", fidelity["issue_codes"]
        assert acceptance["overall"] == "complete"
    assert (
        lookup(receipt, capsys)["acceptance"]["fidelity"]
        == receipt["acceptance"]["fidelity"]
    )
    snapshot = Path(receipt["source_snapshot_path"]).parent / "primary/article.xml"
    assert snapshot.read_bytes() == paper.original
    if delivery == "passed":
        assert not comparison.delivery.codes("G5")
    elif delivery:
        assert delivery in comparison.delivery.codes("G5")
    body = Path(receipt["body_path"]).read_text()
    folder = Path(receipt["manifest_path"]).parent
    indexes = json.loads(Path(receipt["object_index_path"]).read_bytes())
    assert json.loads(Path(receipt["section_index_path"]).read_bytes())["sections"]
    assert (folder / "diagnostics.json").is_file()
    (output,) = receipt["output_paths"]
    article = json.loads(Path(output).read_bytes())["article"]
    assert article["metadata"] == indexes["metadata"]
    return body, indexes["objects"], article


_FIRST = """<table-wrap id="T1"><label>Table 1</label><caption><p>First.</p></caption>
<table><thead><tr><th>Level</th></tr></thead><tbody><tr><td>1</td></tr></tbody></table>
</table-wrap>"""
_FLOAT = """<floats-group><table-wrap id="T7"><label>Table 7</label>
<caption><p>Independent observation.</p></caption>
<table><thead><tr><th>Volume</th></tr></thead><tbody><tr><td>7</td></tr></tbody></table>
</table-wrap></floats-group>"""


@pytest.mark.parametrize("lost", [None, "adjacent", "float"])
def test_f01_joint_omission_cannot_shrink_the_denominator(
    comparison, paper, capsys, monkeypatch, lost
):
    read = _article_markdown_jats._source_sections

    def omit(root, sources, labels):
        container = root.find("body") if lost == "adjacent" else root
        tag = "sec[@id='r']" if lost == "adjacent" else "floats-group"
        victim = container.find(tag)
        path = sources.xml_paths[victim]
        assert sources.roots["primary"] is not root
        ledger = sources.ledgers["primary"]
        remaining = tuple(r for r in ledger.paths if not r.startswith(path))
        assert len(remaining) < len(ledger.paths)
        sources.ledgers["primary"] = replace(ledger, paths=remaining)
        container.remove(victim)
        return read(root, sources, labels)

    if lost:
        monkeypatch.setattr(_article_markdown_jats, "_source_sections", omit)
    body, objects, _ = _read(
        comparison,
        paper,
        capsys,
        "G1",
        "source_region_missing" if lost else None,
        blocks=_FIRST,
        back=_FLOAT,
    )
    assert "First." in body
    assert ("Last observation." in body) == (lost != "adjacent")
    assert ("Independent observation." in body) == (lost != "float")
    assert len(objects) == (1 if lost == "float" else 2)


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (None, None),
        ("delete", "block_missing"),
        ("copy", "block_duplicated"),
        ("swap", "block_order_changed"),
        ("merge", "block_missing"),
        ("tail", "inline_semantics_lost"),
    ],
)
def test_f02_independent_instances_and_xml_tail(
    comparison, paper, capsys, monkeypatch, change, code
):
    def mutate(article):
        section = next(s for s in article.sections if s.heading == "Introduction")
        first, one, two, last, end = section.segments
        if change == "delete":
            section.segments = one, two, last, end
        elif change == "copy":
            section.segments = first, first, one, two, last, end
        elif change == "swap":
            section.segments = last, one, two, first, end
        elif change == "merge":
            section.segments = (
                first,
                replace(one, content=one.content + two.content),
                last,
                end,
            )
        else:
            assert last.content[-1].source.role == "tail"
            section.segments = (
                first,
                one,
                two,
                replace(last, content=last.content[:-1]),
                end,
            )

    if change:
        _inject(monkeypatch, mutate)
    body, _, _ = _read(
        comparison,
        paper,
        capsys,
        "G2",
        code,
        text="Subscribe to the treatment group.",
        blocks="""<p>Same result.</p><p>Same result.</p>
        <p><named-content>Menu</named-content> opens after treatment.</p>""",
    )
    assert body.count("Menu") == 1
    assert body.count("Same result.") == 2
    assert ("Same result.\n\nSame result." in body) == (change != "merge")
    assert (body.index("Menu") < body.index("Same result.")) == (change == "swap")
    assert body.count("Subscribe to the treatment group.") == (
        {"delete": 0, "copy": 2}.get(change, 1)
    )
    assert ("opens after treatment." in body) == (change != "tail")


@pytest.mark.parametrize("change", [None, "parent", "continuation", "abstract"])
def test_f03_existing_but_wrong_section_owner(
    comparison, paper, capsys, monkeypatch, change
):
    def mutate(article):
        abstract = next(s for s in article.sections if s.kind == "abstract")
        independent = next(s for s in article.sections if s.heading == "Results")
        continuation = next(s for s in article.sections if s.continuation_of)
        if change == "parent":
            independent.parent_id = continuation.continuation_of
        elif change == "continuation":
            continuation.continuation_of = abstract.section_id
        else:
            abstract.kind = abstract.region = "back_matter"

    if change:
        _inject(monkeypatch, mutate)
    body, _, _ = _read(
        comparison,
        paper,
        capsys,
        "G4",
        "section_owner_mismatch" if change else None,
        blocks="<sec><title>Nested</title><p>Earlier evidence.</p></sec><p>Continued.</p>",
    )
    assert (
        body.index("Earlier evidence.")
        < body.index("Continued.")
        < body.index("Last observation.")
    )


@pytest.mark.parametrize(
    ("change", "gate", "code"),
    [
        (None, None, None),
        ("orcid", "G4", "attribution_mismatch"),
        ("affiliations", "G4", "attribution_mismatch"),
        ("contribution", "G4", "attribution_mismatch"),
        ("recipient", "G4", "attribution_mismatch"),
        ("short_title", "G2", "inline_semantics_lost"),
        ("date", "G2", "metadata_mismatch"),
    ],
)
def test_f04_wrong_contributor_relationship_or_field(
    comparison, paper, capsys, monkeypatch, change, gate, code
):
    def mutate(article):
        meta = article.metadata
        left, right = meta.author_records
        if change == "orcid":
            left.identifiers, right.identifiers = right.identifiers, left.identifiers
        elif change == "affiliations":
            left.affiliation_ids, right.affiliation_ids = (
                right.affiliation_ids,
                left.affiliation_ids,
            )
        elif change == "contribution":
            meta.contributions[0].author_ids.pop()
        elif change == "recipient":
            meta.funding[0].recipient_ids.append(left.author_id)
        elif change == "date":
            meta.publication_dates[0]["value"] = "1996"
        else:
            short = next(s for s in article.sections if s.heading == "Running title")
            (block,) = short.segments
            short.segments = (replace(block, content=(Text(block.source, "Changed"),)),)

    if change:
        _inject(monkeypatch, mutate)
    front = JATS_CONTROL.split("</title-group>")[1].split("</article-meta>")[0]
    front = front.replace(
        "</contrib-group>",
        '<author-comment content-type="econtrib"><p>Equal roles.</p></author-comment></contrib-group>',
    )
    body, _, article = _read(
        comparison,
        paper,
        capsys,
        gate,
        code,
        front=front,
        title_extra='<alt-title alt-title-type="running-head">Brief</alt-title>',
    )
    assert "Equal roles." in body and "AL received funding." in body
    assert ("Brief" in body) == (change != "short_title")
    assert ("Changed" in body) == (change == "short_title")
    meta = article["metadata"]
    authors = meta["author_records"]
    assert [(a["author_id"], a["display_name"]) for a in authors] == [
        ("a1", "A Lim"),
        ("a2", "B Chu"),
    ]
    orcids = [["0000-0002-1825-0097"], ["0000-0001-5109-3700"]]
    labs = [["i1", "i2"], ["i2"]]
    assert [a["identifiers"] for a in authors] == (
        orcids[::-1] if change == "orcid" else orcids
    )
    assert [a["affiliation_ids"] for a in authors] == (
        labs[::-1] if change == "affiliations" else labs
    )
    (note,) = meta["contributions"]
    assert all(
        a["equal_contribution"] and a["contribution_ids"] == [note["record_id"]]
        for a in authors
    )
    assert note["author_ids"] == (["a1"] if change == "contribution" else ["a1", "a2"])
    assert meta["funding"][0]["recipient_ids"] == (
        ["a1"] if change == "recipient" else []
    )
    assert meta["publication_dates"][0]["value"] == (
        "1996" if change == "date" else "2023"
    )


def _working_copy(monkeypatch, change):
    read = _article_markdown_jats._source_sections

    def damaged(root, sources, labels):
        assert sources.roots["primary"] is not root
        change(root)
        return read(root, sources, labels)

    monkeypatch.setattr(_article_markdown_jats, "_source_sections", damaged)


@pytest.mark.parametrize(("size", "keep"), [(4, 4), (4, 1), (2, 2), (2, 1), (2, 0)])
def test_f05_all_viewer_grids_belong_to_one_table(
    comparison, nature, capsys, monkeypatch, size, keep
):
    from paper_fetch.providers import _springer_tables
    from tests.support._paper_fetch_support import http_response

    fields = (
        ("Temperature", "Aridity", "Drought", "Storms")
        if size == 4
        else ("Equation", "Coefficients")
    )
    grids = "".join(
        f"<div><table><thead><tr><th>{name}</th></tr></thead><tbody><tr><td>{k}</td></tr></tbody></table></div>"
        for k, name in enumerate(fields, 1)
    )
    page = f'<div class="c-article-table-container"><figure><figcaption>Table 1 Observations</figcaption>{grids}</figure></div>'.encode()
    nature.http.responses[TABLE_URL] = http_response(TABLE_URL, page, "text/html")
    read = _springer_tables.read_table_fields

    def drop_parts(*args, row, **kwargs):
        read(*args, row=row, **kwargs)
        assert len(row["parts"]) == size
        row["parts"] = row["parts"][:keep]
        if not keep:
            row["table_body_status"] = "missing"

    if keep != size:
        monkeypatch.setattr(_springer_tables, "read_table_fields", drop_parts)
    row = nature(materials="", blocks=TABLE_HTML, extra=("--save-source-snapshot",))
    report = report_for(row, capsys)
    folder = Path(row["source_snapshot_path"]).parent
    (snapshot,) = (folder / "subresources").glob("table-*.html")
    assert snapshot.read_bytes() == page
    body = Path(row["body_path"]).read_bytes()
    assert b"Observations" in body
    (obj,) = json.loads(Path(row["object_index_path"]).read_bytes())["objects"]
    assert obj["label"] == "Table 1"
    visible = [o for o in obj["occurrences"] if o["role"] == "table_body"]
    assert len(obj["parts"]) == len(visible) == keep
    for i, (part, occurrence) in enumerate(zip(obj["parts"], visible, strict=True)):
        assert occurrence["part_id"] == part["part_id"] == f"part-{i + 1}"
        data = body[occurrence["start_byte"] : occurrence["end_byte"]]
        assert fields[i].encode() in data
    assert all(name.encode() not in body for name in fields[keep:])
    if keep == size:
        assert report["overall"] == "complete"
        assert report["fidelity"]["status"] == "passed"
        assert report["asset"]["expected"] == 0
        assert report["asset"]["status"] == "not_applicable"
    else:
        assert "table_part_missing" in comparison.codes("G3")
        missing = [
            i
            for i in comparison.source["checks"]["issues"]
            if i["code"] == "table_part_missing"
        ]
        assert len(missing) == size - keep
        for k, issue in enumerate(missing, keep + 1):
            assert issue["target"] == obj["object_id"]
            assert issue["source"].startswith("subresources/" + snapshot.name + "/")
            assert issue["source"].endswith(f"/div[{k}]/table[1]")


@pytest.mark.parametrize("change", [None, "header", "values", "empty", "merge", "span"])
def test_f06_aligned_wrong_model_and_bytes(
    comparison, paper, capsys, monkeypatch, change
):
    from tests.support.markdown_presentation import markdown_soup

    raw = """<table-wrap id="t"><label>Table 1</label><caption><title>Atmosphere</title></caption>
    <table><thead><tr><th rowspan="2">Area</th><th colspan="2">Annual</th></tr>
    <tr><th>GPP</th><th>NEE</th></tr></thead><tbody>
    <tr><td>0.82</td><td>2469.16</td><td></td></tr>
    <tr><td>1</td><td>405</td><td>−13.35</td></tr></tbody></table></table-wrap>"""

    def rewrite(root):
        table = root.find(".//table")
        first, second = table.find("tbody")
        if change == "header":
            a, b = table.find("thead")[1]
            a.text, b.text = b.text, a.text
        elif change == "values":
            a, b = first[:2]
            a.text, b.text = b.text, a.text
        elif change == "empty":
            first.remove(first[2])
        elif change == "merge":
            table.find("tbody").remove(second)
            first.extend(second)
        elif change == "span":
            table.find(".//th").set("rowspan", "3")

    if change:
        _working_copy(monkeypatch, rewrite)
    code = (
        (
            "cell_boundary_lost"
            if change in {"empty", "merge"}
            else "table_column_mapping_unresolved"
        )
        if change
        else None
    )
    body, objects, _ = _read(
        comparison,
        paper,
        capsys,
        "G4",
        code,
        blocks=raw,
        delivery="passed" if change in {"header", "values", "span"} else None,
    )
    (table,) = markdown_soup(body).select("table")
    tops = [n.text for n in table.thead.select("tr")[1].select("th")]
    rows = [[n.text for n in r.select("td")] for r in table.tbody.select("tr")]
    assert tops == (["NEE", "GPP"] if change == "header" else ["GPP", "NEE"])
    assert rows[0][:2] == (
        ["2469.16", "0.82"] if change == "values" else ["0.82", "2469.16"]
    )
    assert len(rows) == (1 if change == "merge" else 2)
    assert sum(n == "" for r in rows for n in r) == int(change != "empty")
    assert rows[-1][-1] == "−13.35"
    (obj,) = objects
    (occurrence,) = (o for o in obj["occurrences"] if o["role"] == "table_body")
    fragment = body.encode()[occurrence["start_byte"] : occurrence["end_byte"]].decode()
    assert markdown_soup(fragment).table == table


@pytest.mark.parametrize(
    ("change", "gate", "code"),
    [
        (None, None, None),
        ("join", "G4", "cell_boundary_lost"),
        ("list", "G4", "cell_boundary_lost"),
        ("math", "G2", "inline_semantics_lost"),
        ("link", "G4", "reference_target_mismatch"),
    ],
)
def test_f07_cell_siblings_formula_and_relative_link(
    comparison, paper, capsys, monkeypatch, change, gate, code
):
    from urllib.parse import urljoin

    from paper_fetch.cli import fetch_runner
    from tests.support.formula_runtime import captured_formula_environment
    from tests.support.jats_delivery import URL

    monkeypatch.setattr(fetch_runner, "build_runtime_env", captured_formula_environment)
    raw = """<table-wrap id="t"><label>Table 1</label><caption><p>Readings</p></caption>
    <table><thead><tr><th>Data</th><th>Notes</th></tr></thead><tbody>
    <tr><td><p>10</p><p>20</p></td><td><list><list-item><p>Subgroup</p></list-item></list>
    <inline-formula><math><mi>x</mi></math></inline-formula>
    <ext-link xlink:href="related">Details</ext-link></td></tr></tbody></table></table-wrap>"""

    def rewrite(root):
        values, notes = root.findall(".//td")
        if change == "join":
            values.clear()
            values.text = "1020"
        if change == "list":
            notes.remove(notes.find("list"))
        if change == "math":
            notes.find(".//mi").text = "y"
        if change == "link":
            notes.find("ext-link").set("{http://www.w3.org/1999/xlink}href", "wrong")

    if change:
        _working_copy(monkeypatch, rewrite)
    body, _, _ = _read(comparison, paper, capsys, gate, code, blocks=raw)
    assert ("<p>10</p><p>20</p>" in body) == (change != "join")
    assert ("1020" in body) == (change == "join")
    assert ("Subgroup" in body) == (change != "list")
    assert ("$y$" if change == "math" else "$x$") in body
    assert urljoin(URL, "wrong" if change == "link" else "related") in body


_DUAL = """<table-wrap id="t"><label>Table 1</label><caption><p>Measurements</p></caption>
<alternatives><graphic xlink:href="image.png"/><table><thead><tr><th>Data</th></tr></thead>
<tbody><tr><td>102</td></tr></tbody></table></alternatives></table-wrap>"""


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (None, None),
        ("graphic", "representation_missing"),
        ("table", "table_part_missing"),
        ("source", "representation_missing"),
        ("split", "representation_missing"),
    ],
)
def test_f09_dual_table_representations_remain_independent(
    comparison, paper, capsys, monkeypatch, change, code
):
    def remove(root):
        options = root.find(".//alternatives")
        if change == "split":
            from xml.etree.ElementTree import SubElement

            second = SubElement(root.find("./body/sec"), "table-wrap", id="second")
            graphic = options.find("graphic")
            options.remove(graphic)
            second.append(graphic)
        else:
            options.remove(options.find(change))

    def misbind(article):
        (table,) = article.object_registry.objects.values()
        grid = next(r for r in table.representations if r.role == "structured_markdown")
        image = next(r for r in table.representations if r.role == "image")
        # Corrupt the location consistently, including its key. Rejecting an
        # invalid key in the codec alone would not exercise the source check.
        from paper_fetch.models.objects import _representation_id

        grid.source_locator = dict(image.source_locator)
        grid.representation_id = _representation_id(
            table,
            grid.role,
            grid.source_locator.get("source", grid.source_locator),
            grid.part_id,
            None,
        )
        article.object_registry.validate()

    if change == "source":
        _inject(monkeypatch, misbind)
    elif change:
        _working_copy(monkeypatch, remove)
    body, objects, _ = _read(comparison, paper, capsys, "G3", code, blocks=_DUAL)
    assert len(objects) == (2 if change == "split" else 1)
    table = objects[0]
    parts = [r["role"] for obj in objects for r in obj["representations"]]
    assert parts.count("image") == int(change != "graphic")
    assert parts.count("structured_markdown") == int(change != "table")
    assert ("102" in body) == (change != "table")
    assert ("table_body" in [o["role"] for o in table["occurrences"]]) == (
        change != "table"
    )


_RICH_FORMULA = """<disp-formula id="eqn"><label>(5a)</label><alternatives>
<tex-math>x+3</tex-math><math><mi>x</mi><mo>+</mo><mn>3</mn></math>
</alternatives></disp-formula>"""
_RICH_TABLE = """<table-wrap id="T1"><label>Table 1</label>
<caption><title>Rate R<sup>2</sup> with CO<sub>2</sub> in <ext-link xlink:href="index">plots</ext-link>.</title></caption>
<table><thead><tr><th>Code</th></tr></thead><tbody><tr><td>78</td></tr></tbody></table></table-wrap>"""


@pytest.mark.parametrize(
    ("change", "gate", "code"),
    [
        (None, None, None),
        ("superscript", "G2", "inline_semantics_lost"),
        ("subscript", "G2", "inline_semantics_lost"),
        ("auxiliary", "G2", "block_duplicated"),
        ("link", "G4", "reference_target_mismatch"),
        ("duplicate", "G2", "block_duplicated"),
        ("label", "G4", "formula_label_mismatch"),
    ],
)
def test_f11_native_title_and_display_label(
    comparison, paper, capsys, monkeypatch, change, gate, code
):
    from paper_fetch.cli import fetch_runner
    from tests.support.formula_runtime import captured_formula_environment

    monkeypatch.setattr(fetch_runner, "build_runtime_env", captured_formula_environment)

    def edit_source_copy(root):
        if change == "superscript":
            root.find(".//caption/title/sup").tag = "named-content"
        if change == "subscript":
            root.find(".//caption/title/sub").tag = "named-content"
        if change == "link":
            root.find(".//caption/title/ext-link").attrib.clear()
        if change == "label":
            root.find(".//disp-formula/label").text = "(1)"

    def double(article):
        section = next(s for s in article.sections if s.heading == "Introduction")
        i = next(
            i
            for i, block in enumerate(section.segments)
            if block.source.role == "formula"
        )
        display = section.segments[i]
        if change == "auxiliary":
            # Insert the MathML alternative into the existing expression run.
            # The original display and its single label remain in place.
            (tex,) = display.content
            peer = replace(
                tex,
                source=replace(
                    tex.source,
                    node_path=display.source.node_path + "/alternatives[1]/math[1]",
                ),
            )
            section.segments = (
                *section.segments[:i],
                replace(display, content=(tex, peer)),
                *section.segments[i + 1 :],
            )
            return
        section.segments = (
            *section.segments[:i],
            display,
            *section.segments[i:],
        )

    if change in {"duplicate", "auxiliary"}:
        _inject(monkeypatch, double)
    elif change:
        _working_copy(monkeypatch, edit_source_copy)
    body, _, _ = _read(
        comparison, paper, capsys, gate, code, blocks=_RICH_FORMULA + _RICH_TABLE
    )
    assert ("R<sup>2</sup>" in body) == (change != "superscript")
    assert ("CO<sub>2</sub>" in body) == (change != "subscript")
    assert ("[plots](" in body) == (change != "link")
    assert ("(1)" if change == "label" else "(5a)") in body
    assert body.count("x+3") == 1 + int(change in {"duplicate", "auxiliary"})
    if change == "auxiliary":
        assert body.count("(5a)") == 1


@pytest.mark.parametrize("change", [None, "style", "position"])
def test_f02_mixed_paragraph_has_ordered_text_and_display(
    comparison, paper, capsys, monkeypatch, change
):
    from paper_fetch.cli import fetch_runner
    from tests.support.formula_runtime import captured_formula_environment

    monkeypatch.setattr(fetch_runner, "build_runtime_env", captured_formula_environment)

    def flatten(root):
        root.find(".//body/sec/p/italic").tag = "named-content"

    def move_display(article):
        section = next(s for s in article.sections if s.heading == "Introduction")
        first, label, equation, after, last = section.segments
        assert (label.source.role, equation.source.role) == ("formula_label", "formula")
        section.segments = first, after, label, equation, last

    if change == "style":
        _working_copy(monkeypatch, flatten)
    elif change == "position":
        _inject(monkeypatch, move_display)
    body, _, _ = _read(
        comparison,
        paper,
        capsys,
        "G2",
        "inline_semantics_lost" if change else None,
        text=f"First <italic>rate</italic> before.{_RICH_FORMULA}After display.",
    )
    assert body.count("x+3") == body.count("(5a)") == 1
    assert ("*rate*" in body) == (change != "style")
    assert (body.index("x+3") < body.index("After display")) == (change != "position")


@pytest.mark.parametrize("change", [None, "period", "missing", "access"])
def test_f11_year_belongs_to_publication(
    comparison, paper, capsys, monkeypatch, change
):
    back = """<back><ref-list>
    <ref><label>1</label><mixed-citation>Users 2010–2019; 2021: Publisher.</mixed-citation></ref>
    <ref><label>2</label><citation>Daily readings (Accessed <access-date>August 1, 2022</access-date>).</citation></ref>
    </ref-list></back>"""

    def replace_year(article):
        work, data = article.references
        assert (work.year, data.year) == ("2021", None)
        if change == "access":
            data.year = "2022"
        else:
            work.year = "2010" if change == "period" else None

    if change:
        _inject(monkeypatch, replace_year)
    body, _, article = _read(
        comparison,
        paper,
        capsys,
        "G4",
        "reference_target_mismatch" if change else None,
        back=back,
    )
    assert "Users 2010–2019" in body and "August 1, 2022" in body
    expected_year = {"period": "2010", "missing": None}.get(change, "2021")
    assert [r["year"] for r in article["references"]] == [
        expected_year,
        "2022" if change == "access" else None,
    ]


@pytest.mark.parametrize("change", [None, "truncated", "asymmetric", "right"])
def test_f11_identifier_text_and_link_destination(
    comparison, paper, capsys, monkeypatch, change
):
    from html import escape

    from paper_fetch.markdown import inline_tokens
    from tests.support.fidelity_sources import ASCE, SICI

    back = f"""<back><ref-list><ref id="r7"><label>7</label><citation-alternatives>
    <mixed-citation>Measured range.</mixed-citation>
    <element-citation><article-title>First work</article-title><year>2002</year>
    <pub-id pub-id-type="doi">{ASCE}</pub-id></element-citation>
    </citation-alternatives></ref><ref id="r9"><label>9</label>
    <mixed-citation><pub-id pub-id-type="doi">{escape(SICI)}</pub-id></mixed-citation></ref></ref-list></back>"""

    def truncate(article):
        ref = article.references[0]
        assert (ref.label, ref.title, ref.year, ref.doi, ref.raw_identifier) == (
            "7",
            "First work",
            "2002",
            ASCE,
            ASCE,
        )
        ref.doi = ref.raw_identifier = ref.canonical_doi = ASCE[:-1]
        ref.rendered_target = "https://doi.org/" + ASCE[:-1]

    render = inline_tokens.escape_markdown_text
    if change == "truncated":
        _inject(monkeypatch, truncate)
    if change in {"asymmetric", "right"}:
        marker = "&lt;" if change == "asymmetric" else "&gt;"
        monkeypatch.setattr(
            inline_tokens,
            "escape_markdown_text",
            lambda value: render(value).replace(
                marker, "<" if marker == "&lt;" else ">"
            ),
        )
    gate, code = {
        "truncated": ("G4", "reference_target_mismatch"),
        "asymmetric": ("G2", "inline_semantics_lost"),
        "right": ("G2", "inline_semantics_lost"),
    }.get(change, (None, None))
    body, _, article = _read(
        comparison,
        paper,
        capsys,
        gate,
        code,
        back=back,
        delivery="artifact_semantics_mismatch"
        if change in {"asymmetric", "right"}
        else None,
    )
    asce, sici = article["references"]
    expected = ASCE[:-1] if change == "truncated" else ASCE
    assert (asce["label"], asce["title"], asce["year"]) == ("7", "First work", "2002")
    assert asce["raw_identifier"] == asce["canonical_doi"] == asce["doi"] == expected
    assert asce["rendered_target"] == "https://doi.org/" + expected
    assert (sici["label"], sici["raw_identifier"]) == ("9", SICI)
    assert sici["canonical_doi"] == sici["doi"] == SICI.lower()
    assert sici["rendered_target"] == "https://doi.org/" + SICI.lower().replace(
        "<", "%3C"
    ).replace(">", "%3E")
    assert "7. Measured range." in body and "9. " in body
    assert (ASCE + ")" in body) == (change != "truncated")
    assert "%3C0001:vofeit%3E" in body or "%3C0001:VOFEIT%3E" in body
    assert (escape(SICI) in body) == (change not in {"asymmetric", "right"})


@pytest.mark.parametrize("missing", [False, True])
def test_f07_cell_formula_diagnostics_are_bound_to_the_expression(
    comparison, paper, capsys, monkeypatch, missing
):
    from paper_fetch.cli import fetch_runner
    from tests.support.formula_runtime import captured_formula_environment

    monkeypatch.setattr(fetch_runner, "build_runtime_env", captured_formula_environment)

    def erase(article):
        records = article.quality.semantic_losses.formula_diagnostics
        assert [(d["source_tex"], d["valid"]) for d in records] == [("x+3", True)]
        records.clear()

    if missing:
        _inject(monkeypatch, erase)
    body, _, _ = _read(
        comparison,
        paper,
        capsys,
        "G4",
        "formula_diagnostic_missing" if missing else None,
        blocks=_FIRST.replace(
            "<td>1</td>",
            '<td><inline-formula id="m"><tex-math>x+3</tex-math></inline-formula></td>',
        ),
    )
    assert "$x+3$" in body

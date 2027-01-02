"""Small XML definition controls, including paired F06/F07 source and file faults."""

import json
from dataclasses import replace

import pytest
from defusedxml.ElementTree import fromstring

from paper_fetch.models.codec import article_from_payload
from paper_fetch.models.segments import SourceRef, Text
from paper_fetch.providers._article_markdown_common import xml_conversion_diagnostics
from paper_fetch.providers.plos import PlosClient
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
from tests.support.table_evidence import xml_table_case
from tests.support.verification.fidelity import Checks
from tests.support.verification.table_fidelity import (
    check_rendered_table,
    check_xml_table,
)

URL = "https://journal.example/papers/1"
DOI = "10.1371/journal.pone.0001234"
ENDPOINT = f"https://journals.plos.org/plosone/article/file?id={DOI}&type=manuscript"


def _source_checks(xml, obj, path="/table-wrap[1]", url=URL):
    checks = Checks()
    check_xml_table(
        checks,
        fromstring(xml),
        obj,
        source=SourceRef("primary", path, "table"),
        source_url=url,
    )
    return checks


def _plos_table(owner):
    prose = "These are independent field observations in two marine basins. " * 13
    xml = f"""<article><front><article-meta><article-id pub-id-type="doi">{DOI}</article-id>
      <title-group><article-title>Sample</article-title></title-group></article-meta></front>
      <body><sec id="s1"><title>Results</title><p>{prose}</p>{owner}</sec></body></article>""".encode()
    client = PlosClient(
        FixtureHtmlTransport(
            {ENDPOINT: http_response(ENDPOINT, xml, "application/xml")}
        ),
        {},
    )
    payload = client.fetch_raw_fulltext(DOI, {"doi": DOI})
    article = client.to_article_model({"doi": DOI}, payload)
    return payload, article


@pytest.mark.parametrize(
    "cell,retained,bad",
    [
        ("<p>10</p><p>20</p>", "<p>10</p><p>20</p>", "1020"),
        ("<inline-formula><math><mi>x</mi></math></inline-formula>", "$x$", "$y$"),
    ],
)
def test_f07_plos_provider_roundtrip_then_paired_corruption(
    cell, retained, bad, tmp_path
):
    # Deliberately small transport fixture; the archived PLOS articles are separate.
    owner = f"""<table-wrap id="t"><label>Table 1</label><caption><p>Data</p></caption>
      <table><thead><tr><th>Observations</th></tr></thead><tbody><tr><td>{cell}</td></tr></tbody></table>
    </table-wrap>"""
    _, article = _plos_table(owner)
    restored = article_from_payload(json.loads(json.dumps(article.to_dict())))
    options = dict(asset_profile="all", include_refs="all", max_tokens="full_text")
    path = tmp_path / "body.md"
    path.write_bytes(restored.to_ai_markdown(**options).encode())
    markdown = path.read_bytes().decode()
    assert article.to_ai_markdown(**options) == markdown
    assert markdown.count(retained) == 1
    registry = restored.object_registry
    assert registry is not None
    (obj,) = (o for o in registry.objects.values() if o.kind == "table")
    (part,) = obj.parts
    location = "/article[1]/body[1]/sec[1]/table-wrap[1]"
    assert not _source_checks(owner, obj, location, ENDPOINT).issues
    body = (
        "\n".join(line for line in markdown.splitlines() if line.startswith("|"))
        if part.format == "pipe_markdown"
        else markdown[markdown.index("<table>") : markdown.index("</table>") + 8]
    )
    checks = Checks()
    check_rendered_table(checks, part, body, target=path.name, registry=registry)
    assert not checks.issues
    corrupted = body.replace(retained, bad)
    check_rendered_table(checks, part, corrupted, target=path.name, registry=registry)
    assert "artifact_semantics_mismatch" in checks.codes("G5")

    # Matching wrong IR and bytes must still fail against the untouched XML.
    header, data = part.groups
    ((field,),) = data.rows
    paragraph = field.content[0]
    token = (
        replace(paragraph.content[0], latex="y")
        if bad == "$y$"
        else Text(paragraph.source, bad)
    )
    damaged = replace(field, content=(replace(paragraph, content=(token,)),))
    damaged_part = replace(part, groups=(header, replace(data, rows=((damaged,),))))
    matched = Checks()
    check_rendered_table(
        matched, damaged_part, corrupted, target=path.name, registry=registry
    )
    assert not matched.issues
    source = _source_checks(
        owner, replace(obj, parts=(damaged_part,)), location, ENDPOINT
    )
    assert "inline_semantics_lost" in source.codes("G2")
    assert "table_column_mapping_unresolved" in source.codes("G4")
    if bad == "1020":
        assert "cell_boundary_lost" in source.codes("G4")


def test_f07_matching_cell_text_must_still_belong_to_its_original_paragraph():
    xml = """<table-wrap id="t"><table><tr><td><p>10</p><p>20</p></td>
      <td><inline-formula><math><mi>x</mi></math></inline-formula></td>
    </tr></table></table-wrap>"""
    _, registry, _ = xml_table_case(xml)
    (table,) = registry.objects.values()
    (part,) = table.parts
    (group,) = part.groups
    ((numbers, equation),) = group.rows
    assert not _source_checks(xml, table).issues

    def check(first, second):
        changed = replace(part, groups=(replace(group, rows=((first, second),)),))
        return _source_checks(xml, replace(table, parts=(changed,)))

    a, b = numbers.content
    misbound = replace(numbers, content=(a, replace(b, source=a.source)))
    assert "object_binding_unresolved" in check(misbound, equation).codes("G4")
    (line,) = equation.content
    (x,) = line.content
    for source in (a.source, replace(x.source, resource_id="other.xml")):
        wrong = replace(line, content=(replace(x, source=source),))
        bad = replace(equation, content=(wrong,))
        assert "object_binding_unresolved" in check(numbers, bad).codes("G4")
    display = replace(line, content=(replace(x, display=True),))
    assert "inline_semantics_lost" in check(
        numbers, replace(equation, content=(display,))
    ).codes("G2")


def test_dual_table_title_and_footnote_ownership_survive_native_id_and_url_differences():
    xml = """<table-wrap id="owner"><object-id pub-id-type="doi">10.1371/test.00002</object-id>
      <label>Table 1.</label><caption><title>CO<sub>2</sub> <italic>flux</italic></title><p>Hourly values.</p></caption>
      <alternatives><graphic id="g" href="fig.png" mimetype="image" mime-subtype="png"/>
      <table id="grid"><tr><td><xref rid="n">Note</xref></td></tr></table></alternatives>
      <table-wrap-foot><fn id="n"><p>Repeated.</p></fn><fn><p>Repeated.</p></fn></table-wrap-foot>
    </table-wrap>"""
    _, registry, body = xml_table_case(xml)
    (obj,) = registry.objects.values()
    assert obj.source_anchor == "owner" and obj.reference_targets == ("owner", "grid")
    assert [r.role for r in obj.representations] == ["structured_markdown", "image"]
    assert "CO<sub>2</sub> *flux*" in body
    assert (
        "**[Table 1.](https://doi.org/10.1371/test.00002)** CO<sub>2</sub> *flux*"
        in body
    )
    (link,) = obj.parts[0].groups[0].rows[0][0].content[0].content
    assert link.target_ids == ("n",)
    assert "<td>Note</td>" in body and 'href=""' not in body
    assert body.count("Repeated.") == 2
    image = obj.representations[-1].source_locator
    assert image["url"] == "https://journal.example/papers/fig.png"
    assert image["original_url"] == "fig.png"
    assert image["alternatives"][0]["content_type"] == "image/png"
    assert image["alternatives"][0]["source_id"] == "g"
    assert not _source_checks(xml, obj).issues
    for bad in (
        replace(obj, source_anchor="grid"),
        replace(obj, representations=obj.representations[:-1]),
        replace(obj, origins=obj.origins[:1]),
        replace(obj, parts=()),
    ):
        assert _source_checks(xml, bad).codes("G3")
    for bad in (
        replace(obj, rich_title=()),
        replace(obj, rich_caption=()),
        replace(obj, notes=obj.notes[:1]),
    ):
        assert _source_checks(xml, bad).codes("G2")
    title = obj.rich_title
    wrong = replace(obj, rich_title=(replace(title[0], source=link.source), *title[1:]))
    assert "object_binding_unresolved" in _source_checks(xml, wrong).codes("G4")
    image["alternatives"][0]["url"] = "https://journal.example/other.png"
    assert "reference_target_mismatch" in _source_checks(xml, obj).codes("G4")
    image["alternatives"][0]["url"] = image["url"]
    image["original_url"] = "other.png"
    assert "representation_missing" in _source_checks(xml, obj).codes("G3")


def test_image_only_table_does_not_invent_a_grid():
    xml = '<table-wrap><label>Table S1</label><graphic href="table.png"/></table-wrap>'
    _, registry, body = xml_table_case(xml)
    (obj,) = registry.objects.values()
    assert [r.role for r in obj.representations] == ["image"]
    assert obj.table_body_status == "no_structured_source"
    assert not obj.parts
    assert body.count("https://journal.example/papers/table.png") == 1
    assert not _source_checks(xml, obj).issues


def test_xml_fallback_formula_and_relative_link_are_checked_in_the_cell():
    xml = """<table><tr><td>
       <p><inline-formula>literal</inline-formula> <ext-link href="../units">units</ext-link></p>
       <list list-type="order"><list-item><label>3.</label><p>Three</p>
       <list><list-item><p>Nested</p></list-item></list></list-item></list>
    </td></tr></table>"""
    inputs, registry, body = xml_table_case(xml)
    (obj,) = registry.objects.values()
    losses, notes = xml_conversion_diagnostics(inputs)
    assert losses.formula_fallback_count == 1 and len(notes) == 1
    assert "$literal$" in body and 'href="https://journal.example/units"' in body
    assert (
        '<ol><li value="3"><p>Three</p><ul><li><p>Nested</p></li></ul></li></ol>'
        in body
    )
    checks = _source_checks(xml, obj, "/table[1]")
    assert checks.codes("G2") == ("formula_degraded",)
    assert not checks.codes("G4")
    file = Checks()
    check_rendered_table(file, obj.parts[0], body, target="body.md")
    assert not file.issues
    for source, change in [
        ('value="3"', 'value="4"'),
        ("https://journal.example/units", "../units"),
        ("<ul><li><p>Nested</p></li></ul>", "Nested"),
    ]:
        damaged = Checks()
        check_rendered_table(
            damaged, obj.parts[0], body.replace(source, change), target="body.md"
        )
        assert "artifact_semantics_mismatch" in damaged.codes("G5")


def test_nested_table_has_a_separate_object_and_is_checked_within_the_cell():
    xml = """<table id="outer"><tr><td>
      <table id="inner"><tr><th>Name</th></tr><tr><td>nested</td></tr></table>
    </td></tr></table>"""
    _, registry, body = xml_table_case(xml)
    parent = next(o for o in registry.objects.values() if o.source_anchor == "outer")
    child = next(o for o in registry.objects.values() if o.source_anchor == "inner")
    assert (
        child.parent_object_id == parent.object_id and child.parent_role == "table_cell"
    )
    assert len(parent.parts) == len(child.parts) == 1
    assert body.count("<table>") == 2 and body.count("nested") == 1
    assert not _source_checks(xml, parent, "/table[1]").issues
    checks = Checks()
    check_rendered_table(
        checks, parent.parts[0], body, target="body.md", registry=registry
    )
    assert not checks.issues
    check_rendered_table(
        checks,
        parent.parts[0],
        body.replace("nested", "wrong"),
        target="body.md",
        registry=registry,
    )
    assert "artifact_semantics_mismatch" in checks.codes("G5")


def test_caption_is_not_a_successful_empty_body_and_irregular_rows_keep_content():
    xml = """<table-wrap><caption><p>Retained.</p></caption><table/>
      <table><tr><td>A</td><td>B</td></tr><tr><td>C</td></tr></table></table-wrap>"""
    inputs, registry, body = xml_table_case(xml)
    (obj,) = registry.objects.values()
    assert [part.status for part in obj.parts] == ["missing", "unresolved"]
    assert "Retained." in body and "<td>C</td>" in body
    losses, notes = xml_conversion_diagnostics(inputs)
    assert (
        losses.table_layout_degraded_count == 1
        and losses.table_semantic_loss_count == 1
    )
    assert len(notes) == 2
    checks = _source_checks(xml, obj)
    assert "table_body_missing" in checks.codes("G3")
    assert "table_column_mapping_unresolved" in checks.codes("G4")


def test_f05_jats_missing_grids_are_reported_at_their_own_native_paths():
    from paper_fetch.models.segments import ObjectEmbed
    from tests.support.verification.source_audit import audit_source

    owner = """<table-wrap id="stations"><label>Table 1.</label>
    <table><tr><td>North</td></tr></table>
    <table><tr><td>South</td></tr></table>
    <table><tr><td>East</td></tr></table></table-wrap>"""
    payload, original = _plos_table(owner)
    article = article_from_payload(json.loads(json.dumps(original.to_dict())))
    (obj,) = (o for o in article.object_registry.objects.values() if o.kind == "table")

    def issues():
        return audit_source(payload.content, article)["checks"]["issues"]

    assert not issues()
    expected = "primary/article[1]/body[1]/sec[1]/table-wrap[1]/table[{}]"
    original_parts = obj.parts
    obj.parts = tuple(reversed(obj.parts))
    assert any(
        i["gate"] == "G4"
        and i["code"] == "block_order_changed"
        and i["source"] == expected.format(2)
        for i in issues()
    )
    obj.parts = original_parts
    section = next(
        s
        for s in article.sections
        if any(
            isinstance(b, ObjectEmbed) and b.role == "table_body" for b in s.segments
        )
    )
    saved = section.segments
    section.segments = tuple(
        b for b in saved if not isinstance(b, ObjectEmbed) or b.part_id != "part-2"
    )
    assert {
        (i["gate"], i["source"], i["target"])
        for i in issues()
        if i["code"] == "table_part_missing"
    } == {(gate, expected.format(2), obj.object_id) for gate in ("G3", "G4")}
    section.segments = saved
    obj.parts = obj.parts[2:]
    failed = issues()
    assert [
        (i["gate"], i["source"], i["target"])
        for i in failed
        if i["code"] == "table_part_missing"
    ] == [("G3", expected.format(index), obj.object_id) for index in (1, 2)]
    assert not any(i["source"].endswith("/table[3]") for i in failed)


@pytest.mark.parametrize("label", ["<label>Table 7.</label>", ""])
def test_jats_native_table_positions_and_doi_are_checked_after_roundtrip(label):
    from paper_fetch.models.segments import ObjectEmbed
    from tests.support.verification.source_audit import audit_source

    owner = f"""<table-wrap id="two">
    <object-id pub-id-type="doi">{DOI}.t007</object-id>{label}
    <caption><title>North</title><p>First caption.</p></caption>
    <caption xml:lang="fr"><title>Nord</title><p>Second caption.</p></caption>
    <p>Values of <inline-formula><math><mi>x</mi></math></inline-formula>.</p>
    <alternatives><table><tr><td>Station A</td></tr></table></alternatives>
    <long-desc>Coverage.</long-desc>
    <table><tr><td>Station B</td></tr></table>
    <attrib>Field team.</attrib></table-wrap>"""
    payload, original = _plos_table(owner)
    article = article_from_payload(json.loads(json.dumps(original.to_dict())))

    def issues():
        return {
            (i["gate"], i["code"])
            for i in audit_source(payload.content, article)["checks"]["issues"]
        }

    assert not issues()
    markdown = article.to_ai_markdown(max_tokens="full_text")
    visible = "Table 7." if label else DOI + ".t007"
    expected = [
        f"[{visible}](https://doi.org/{DOI}.t007)",
        "North",
        "First caption.",
        "Nord",
        "Second caption.",
        "Values of $x$.",
        "Station A",
        "Coverage.",
        "Station B",
        "Field team.",
    ]
    assert [markdown.count(v) for v in expected] == [1] * len(expected)
    positions = [markdown.index(v) for v in expected]
    assert positions == sorted(positions)
    section = next(s for s in article.sections if "Coverage." in s.text)
    blocks = list(section.segments)
    indexes = [
        i
        for i, b in enumerate(blocks)
        if isinstance(b, ObjectEmbed) and b.role == "table_body"
    ]
    a, b = indexes
    blocks[a], blocks[b] = blocks[b], blocks[a]
    section.segments = tuple(blocks)
    assert ("G4", "block_order_changed") in issues()
    blocks[a], blocks[b] = blocks[b], blocks[a]
    blocks[a], blocks[b] = (
        replace(blocks[a], part_id=blocks[b].part_id),
        replace(blocks[b], part_id=blocks[a].part_id),
    )
    section.segments = tuple(blocks)
    assert ("G4", "table_part_missing") in issues()
    blocks[a], blocks[b] = (
        replace(blocks[a], part_id=blocks[b].part_id),
        replace(blocks[b], part_id=blocks[a].part_id),
    )
    if label:
        i = next(i for i, block in enumerate(blocks) if block.source.role == "label")
        title = blocks[i]
        strong = title.content[0]
        bad = replace(
            strong.children[0], destination="https://doi.org/" + DOI + ".t008"
        )
        blocks[i] = replace(
            title, content=(replace(strong, children=(bad,)), *title.content[1:])
        )
    else:
        blocks = [block for block in blocks if block.source.role != "doi"]
    section.segments = tuple(blocks)
    assert ("G4", "reference_target_mismatch") in issues()


def test_f05_plos_caption_alone_has_no_table_representation_after_roundtrip():
    from tests.support.verification.source_audit import audit_source

    owner = '<table-wrap id="t2"><label>Table 2</label><caption><p>Stations</p></caption></table-wrap>'
    payload, original = _plos_table(owner)
    article = article_from_payload(json.loads(original.to_json()))
    (obj,) = (o for o in article.object_registry.objects.values() if o.kind == "table")
    assert obj.label == "Table 2" and obj.rich_caption
    assert obj.table_body_status == "missing"
    assert not obj.parts and not obj.representations
    issues = audit_source(payload.content, article)["checks"]["issues"]
    assert any(
        i["gate"] == "G3"
        and i["code"] == "table_body_missing"
        and i["target"] == obj.object_id
        for i in issues
    )


def test_xml_table_label_checks_the_paired_panel_when_xml_has_no_label():
    from tests.support.verification.inline_fidelity import xml_targets

    xml = '<table-wrap id="T4"><table><tbody><tr><td>A</td></tr></tbody></table></table-wrap>'
    _, registry, _ = xml_table_case(xml)
    (obj,) = registry.objects.values()
    targets = xml_targets({})
    targets.panel_labels["T4"] = "Table 3"
    for value in ("Table 3", "Table 4", None):
        checks = Checks()
        check_xml_table(
            checks,
            fromstring(xml),
            replace(obj, label=value),
            source=SourceRef("primary", "/table-wrap[1]", "table"),
            source_url=URL,
            targets=targets,
        )
        assert checks.codes("G2") == (
            () if value == "Table 3" else ("inline_semantics_lost",)
        )

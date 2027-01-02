"""Frozen blocks compared with source-checked IR, independent of the renderer."""

import pytest

from paper_fetch.models.segments import (
    CodeBlock,
    Link,
    ListBlock,
    MathInline,
    Paragraph,
    Styled,
    Text,
)
from tests.support.delivery_evidence import HEADER, SOURCE, article, controlled_document
from tests.support.fidelity_sources import SICI
from tests.support.verification.fidelity import Checks
from tests.support.verification.markdown_evidence import (
    MarkdownEvidence,
    check_blocks,
)

FORMATTED = Paragraph(
    SOURCE,
    (
        Text(SOURCE, "Fit R"),
        Styled(SOURCE, "sup", (Text(SOURCE, "2"),)),
        Text(SOURCE, " = "),
        MathInline(SOURCE, r"x^{2} + y^{2}"),
        Text(SOURCE, " "),
        Link(SOURCE, "https://doi.org/" + SICI, (Text(SOURCE, "Study"),)),
    ),
)
DISPLAY = Paragraph(SOURCE, (MathInline(SOURCE, r"10 - 20 = -10", display=True),))
ROWS = ListBlock(
    SOURCE,
    False,
    (
        (
            Paragraph(SOURCE, (Text(SOURCE, "Vegetation"),)),
            ListBlock(
                SOURCE,
                True,
                (
                    (Paragraph(SOURCE, (Text(SOURCE, "June"),)),),
                    (Paragraph(SOURCE, (Text(SOURCE, "July"),)),),
                ),
            ),
        ),
        (Paragraph(SOURCE, (Text(SOURCE, "Wetness"),)),),
    ),
    ("a)", "b)"),
)
CODE = CodeBlock(SOURCE, "# References\n\nif x:\n    data = 'μ'\n```", "python")
BLOCKS = (FORMATTED, DISPLAY, ROWS, CODE)
BODY = (
    "Fit R<sup>2</sup> = $x^{2} + y^{2}$ "
    "[Study](https://doi.org/10.1175/1520-0493(1950)078%3C0001:VOFEIT%3E2.0.CO;2)\n\n"
    "$$\n10 - 20 = -10\n$$\n\n"
    "- a) Vegetation\n  \n  1. June\n  2. July\n- b) Wetness\n\n"
    "````python\n# References\n\nif x:\n    data = 'μ'\n```\n````\n"
)


def check(value):
    checks = Checks()
    check_blocks(checks, BLOCKS, value, target="body.md")
    return checks


def test_degraded_formula_keeps_the_literal_newline_inside_one_glyph_run():
    from dataclasses import replace

    glyphs = "\ue000\n\ue000"
    block = Paragraph(
        SOURCE, (Text(SOURCE, "RMSE "), Text(replace(SOURCE, role="formula"), glyphs))
    )
    for separator in ("\n", "", " ", "<br>"):
        checks = Checks()
        check_blocks(checks, [block], f"RMSE \ue000{separator}\ue000", target="body.md")
        if separator == "\n":
            assert not checks.issues
        else:
            assert "inline_semantics_lost" in checks.codes("G2")
            assert "artifact_semantics_mismatch" in checks.codes("G5")


def test_f13_front_matter_preserves_quoted_spaces_and_exact_separator_widths():
    header = (
        '---\ntitle: "A:  B,   C"\n'
        'publication_dates: [{"kind": "published", "value": "A:   date"}]\n'
        'acquisition:\n  provider: "example"\n---\n\n# A:  B,   C'
    )
    assert MarkdownEvidence(header.encode()).metadata() == {
        "title": "A:  B,   C",
        "publication_dates": [{"kind": "published", "value": "A:   date"}],
        "acquisition": {"provider": "example"},
    }
    for changed in (
        header.replace("title: ", "title:   "),
        header.replace('", "value"', '",  "value"'),
        header.replace('"A:  B', r'"\u0041:  B'),
        header.replace('{"kind":', '{"kind": "published", "kind":'),
        header.replace("  provider:", "   provider:"),
    ):
        assert MarkdownEvidence(changed.encode()).metadata() is None


def test_valid_scientific_style_code_and_list():
    assert check(BODY).issues == []
    tight = BODY.replace("\n  \n", "\n\n")
    assert check(tight).issues == []
    assert check(tight.replace("\n\n  1. June", "\n\n1. June")).issues


@pytest.mark.parametrize("marker", ["1.", "24)"])
def test_literal_numeric_marker_cannot_turn_a_bullet_into_a_nested_ordered_list(marker):
    listing = ListBlock(
        SOURCE,
        False,
        (
            (Paragraph(SOURCE, (Text(SOURCE, "Dry"),)),),
            (Paragraph(SOURCE, (Text(SOURCE, "Wet"),)),),
        ),
        (marker, "•"),
    )
    escaped = marker[:-1] + "\\" + marker[-1]
    for label in ("- " + escaped, "- " + marker, marker):
        checks = Checks()
        check_blocks(checks, (listing,), f"{label} Dry\n- • Wet", target="body.md")
        assert bool(checks.codes("G5")) == (label != "- " + escaped)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("<sup>2</sup>", "2"),
        ("R<sup>", "R <sup>"),
        ("$x^{2}", "$y^{2}"),
        ("\n$$\n10 - 20 = -10\n$$", "\n$10 - 20 = -10$"),
        ("1950)", "1951)"),
        ("2. July", "1. July"),
        ("June", "July"),
        ("\n  2.", "\n2."),
        ("- b) Wetness", "b) Wetness"),
        ("</sup> =", "</sup>="),
        ("\n- b) Wetness", " Wetness"),
        ("    data = ", "data = "),
        ("````python", "````"),
        ("\n\nif x:", "\nif x:"),
        ("````\n", "````\n\nextra\n"),
    ],
)
def test_block_semantics_survive_valid_byte_boundaries(before, after):
    changed = BODY.replace(before, after, 1)
    assert BODY != changed
    checks = check(changed)
    assert "artifact_semantics_mismatch" in checks.codes("G5")
    assert checks.codes("G2") or checks.codes("G4")


def test_utf8_occurrences_are_converted_after_rewrites_and_keep_component_ownership():
    from paper_fetch.delivery.receipts import component_positions
    from paper_fetch.models.render_map import RenderComponent

    table = '<table><tr><td>χ <img src="μ.png"></td></tr></table>'
    image = '<img src="μ.png">'
    before = "## 结果\n\n"
    body = before + table + "\n"
    inner = body.index(image)
    checks = Checks()
    result = component_positions(
        body,
        [
            RenderComponent(
                inner, inner + len(image), "graphic", "inline_media", "s1", "g"
            ),
            RenderComponent(
                len(before), len(body) - 1, "table", "table_body", "s1", "r", "p1"
            ),
        ],
        checks,
    )
    assert not checks.issues
    for object_id, value in (("table", table), ("graphic", image)):
        [position] = result[object_id]
        assert (
            body.encode()[position["start_byte"] : position["end_byte"]].decode()
            == value
        )
        assert position["start_line"] == position["end_line"] == 3
        assert position["section_id"] == "s1"
    assert result["graphic"][0]["column"] == table.index(image) + 1
    assert result["table"][0]["part_id"] == "p1"
    assert result["table"][0]["representation_id"] == "r"


@pytest.mark.parametrize(("start", "end"), [(-1, 2), (1, 1), (2, 1), (0, 5)])
def test_invalid_component_ranges_cannot_be_discarded_silently(start, end):
    from paper_fetch.delivery.receipts import component_positions
    from paper_fetch.models.render_map import RenderComponent

    checks = Checks()
    result = component_positions(
        "αβγ", [RenderComponent(start, end, "t", "caption", "s")], checks
    )
    assert not result
    assert checks.codes("G5") == ("occurrence_invalid",)


def test_stage_renders_links_for_the_destination(tmp_path):
    import json

    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.models.schema import Asset, SupplementaryResult
    from tests.support.fetch_fixtures import sample_envelope
    from tests.support.wiley_page_assets import png_bytes

    root = tmp_path / "archive"
    root.mkdir()
    final = root / "run" / "1"
    stage = root / "private"
    image = root / "figure one.png"
    image.write_bytes(png_bytes())
    data = root / "measurements.csv"
    data.write_text("x,y\n1,2\n")
    env = sample_envelope(modes={"article", "markdown"})
    env.article.assets = [
        Asset(
            kind="figure",
            heading="Figure",
            url="https://example.test/f.png",
            path=str(image),
        )
    ]
    env.supplementary = SupplementaryResult(
        assets=[
            dict(
                heading="Data",
                kind="supplementary",
                url="https://example.test/data.csv",
                path=str(data),
            )
        ]
    )
    env.markdown = "![Figure](https://example.test/f.png)"
    paths = save_reading_artifacts(
        stage, envelope=env, output_dir=root, destination=final
    )
    assert len(paths) >= 4 and not final.exists()
    assert (stage / "body.md").read_text() == "![Figure](../../figure%20one.png)"
    assert (
        "[local](<../../measurements.csv>)" in (stage / "supplementary.md").read_text()
    )
    assert (
        json.loads((stage / "diagnostics.json").read_text())["body_path"]
        == "run/1/body.md"
    )


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("Li, Fu", "Fu, Li"),
        ("Plot", "Plot 2"),
        ("# Plot", "# Map"),
        ("10.1000/plot", "10.1000/map"),
        ("has_abstract: false", "has_abstract: true"),
        ("has_fulltext: true", "has_fulltext: 1"),
        ("token_estimate: 42", "token_estimate: 24"),
    ],
)
def test_header_fields_are_bound_to_the_source_model(before, after):
    from tests.support.verification.markdown_evidence import (
        MarkdownEvidence,
        check_header,
    )

    checks = Checks()
    check_header(checks, article(), MarkdownEvidence(HEADER.encode()), target="body.md")
    assert not checks.issues
    changed = MarkdownEvidence(HEADER.replace(before, after, 1).encode())
    check_header(checks, article(), changed, target="body.md")
    assert checks.codes("G2") == ("metadata_mismatch",)
    assert checks.codes("G5") == ("artifact_semantics_mismatch",)


def test_reference_group_and_doi_suffix_are_visible_in_order():
    from paper_fetch.models.schema import Reference
    from tests.support.verification.markdown_evidence import check_reference

    reference = Reference("Observed storms.", SICI, group_intro="Earlier work")
    text = "Earlier work\n\n- Observed storms. https://doi.org/10.1175/1520-0493(1950)078%3C0001:VOFEIT%3E2.0.CO;2"
    checks = Checks()
    check_reference(checks, reference, text, source="references/0", target="body.md")
    assert not checks.issues
    check_reference(
        checks, reference, text[:-2], source="references/0", target="body.md"
    )
    assert checks.codes("G4") == ("reference_target_mismatch",)
    assert checks.codes("G5") == ("artifact_semantics_mismatch",)


def render_request():
    from paper_fetch.models.render_map import RenderDecision
    from paper_fetch.models.schema import Reference, RenderOptions, Section

    source = article()
    paragraph = Paragraph(SOURCE, (Text(SOURCE, "A long introduction."),))
    source.sections = [
        Section("Results", 2, "body", "x", section_id="r"),
        Section(
            "Introduction",
            2,
            "body",
            section_id="intro",
            segments=(paragraph, DISPLAY),
        ),
        Section("Extra", 3, "supplementary", "data", section_id="si"),
    ]
    source.references = [Reference("Earlier study.")]
    # The introduction has priority. Its first complete paragraph needs
    # 10 tokens; the 4 remaining tokens are sufficient for the Results block.
    fixed = (len(HEADER) + 3) // 4
    request = RenderOptions(
        include_refs="none", max_tokens=fixed + 4, asset_profile="none"
    )
    decisions = [
        RenderDecision("header", "article", fixed, True, "selected", HEADER),
        RenderDecision(
            "intro", "intro/0", 10, False, "omitted_by_budget", "A long introduction."
        ),
        RenderDecision(
            "intro", "intro/1", 5, False, "omitted_by_budget", "$$\n10 - 20 = -10\n$$"
        ),
        RenderDecision("r", "r/0", 4, True, "selected", "x"),
        RenderDecision("si", "si/0", 0, False, "omitted_by_profile", ""),
        RenderDecision(
            "references", "references/0", 0, False, "omitted_by_request", ""
        ),
    ]
    return source, request, decisions


@pytest.mark.parametrize(
    "corrupt",
    [
        "missing",
        "extra",
        "order",
        "header",
        "title_cost",
        "changed_formula",
        "omitted_as_profile",
        "false_truncation",
        "lost_reason",
        "request",
        "budget",
    ],
)
def test_budget_proofs_cover_the_entire_source_in_request_priority_order(corrupt):
    from dataclasses import replace

    from tests.support.verification.delivery_fidelity import check_decisions

    source, request, decisions = render_request()

    def inspect():
        checks = Checks()
        check_decisions(
            checks, article=source, request=request, decisions=decisions, truncated=True
        )
        return checks

    assert not inspect().issues
    if corrupt == "missing":
        decisions.pop(1)
    if corrupt == "extra":
        decisions.append(decisions[-1])
    if corrupt == "order":
        decisions[1], decisions[3] = decisions[3], decisions[1]
    if corrupt == "header":
        decisions[0] = replace(decisions[0], text=HEADER.replace("Li, Fu", "Fu, Li"))
    if corrupt == "title_cost":
        decisions[1] = replace(decisions[1], cost=5)
    if corrupt == "changed_formula":
        decisions[2] = replace(
            decisions[2], text=decisions[2].text.replace("10 -", "11 -")
        )
    if corrupt == "omitted_as_profile":
        decisions[1] = replace(decisions[1], reason="omitted_by_profile")
    if corrupt == "false_truncation":
        decisions[3] = replace(decisions[3], selected=False, reason="omitted_by_budget")
    if corrupt == "lost_reason":
        decisions[4] = replace(decisions[4], reason="")
    if corrupt == "request":
        request = replace(request, include_refs="all")
    if corrupt == "budget":
        request = replace(request, max_tokens=1000)
    assert inspect().codes("G6") == ("projection_mismatch",)


def test_real_table_body_bindings_exclude_same_named_code_and_external_links():
    from paper_fetch.models.schema import RenderOptions
    from tests.support.delivery_evidence import FIRST_TABLE, SECOND_TABLE
    from tests.support.verification.delivery_fidelity import check_decisions
    from tests.support.verification.markdown_evidence import (
        MarkdownEvidence,
        inspect_body,
    )

    source, decisions, text = controlled_document()
    checks = Checks()
    entries = check_decisions(
        checks,
        article=source,
        request=RenderOptions(),
        decisions=decisions,
        truncated=False,
    )
    doc = MarkdownEvidence(text.encode())
    sections, seen = inspect_body(checks, source, entries, doc, target="body.md")
    assert not checks.issues
    assert [s.owner for s in sections] == ["article", "s1"]
    assert [
        (item.object_id, item.role, doc.raw[item.span[0] : item.span[1]].decode())
        for item in seen
    ] == [
        ("t1", "cross_reference", "[表一](#t1)"),
        ("t1", "caption", "**Table 1**"),
        ("t1", "table_body", FIRST_TABLE),
        ("t2", "caption", "**Table 2**"),
        ("t2", "table_body", SECOND_TABLE),
    ]


@pytest.mark.parametrize("fault", ["missing", "swapped", "wrong_cell", "extra"])
def test_frozen_tables_cannot_change_after_a_valid_render_decision(fault):
    from tests.support.delivery_evidence import FIRST_TABLE, SECOND_TABLE
    from tests.support.verification.markdown_evidence import (
        MarkdownEvidence,
        inspect_body,
    )

    source, decisions, text = controlled_document()
    entries = {item.source: item for item in decisions}
    if fault == "missing":
        text = text.replace(FIRST_TABLE + "\n\n", "", 1)
    elif fault == "swapped":
        text = (
            text.replace(FIRST_TABLE, "XXX", 1)
            .replace(SECOND_TABLE, FIRST_TABLE, 1)
            .replace("XXX", SECOND_TABLE, 1)
        )
    elif fault == "wrong_cell":
        text = text.replace("β | 10", "β | 20", 1)
    elif fault == "extra":
        text += "\n" + FIRST_TABLE + "\n"
    checks = Checks()
    inspect_body(
        checks, source, entries, MarkdownEvidence(text.encode()), target="export.md"
    )
    assert "artifact_semantics_mismatch" in checks.codes("G5")
    if fault == "missing":
        assert "table_body_missing" in checks.codes("G3")


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("[V]", "[2]"),
        ("<sup>2</sup>", "2"),
        ("<sub>n</sub>", "<sub>m</sub>"),
        ("(1999)", "(1998)"),
        (";2", ""),
        ("Paper.", "New paper."),
        ("Paper.", "Paper. https://doi.org/10.5000/other"),
    ],
)
def test_structured_references_keep_identifiers_and_inline_markers(before, after):
    from paper_fetch.models.schema import Reference
    from tests.support.verification.markdown_evidence import check_reference

    url = "https://doi.org/10.1175/a(1999)b;2"
    item = Paragraph(
        SOURCE,
        (
            Text(SOURCE, "[V] R"),
            Styled(SOURCE, "sup", (Text(SOURCE, "2"),)),
            Styled(SOURCE, "sub", (Text(SOURCE, "n"),)),
            Text(SOURCE, " "),
            Link(SOURCE, url, (Text(SOURCE, "Paper."),)),
        ),
    )
    ref = Reference(
        "[V] R2n Paper.",
        "10.1175/a(1999)b;2",
        group_intro="Earlier work",
        label="[V]",
        segments=(item,),
    )
    whole = "Earlier work\n\n- [V] R<sup>2</sup><sub>n</sub> [Paper.](" + url + ")"
    checks = Checks()
    check_reference(checks, ref, whole, source="references/0", target="body.md")
    assert not checks.issues
    check_reference(
        checks,
        ref,
        whole.replace(before, after),
        source="references/0",
        target="body.md",
    )
    assert checks.codes("G2") and checks.codes("G5")
    if before in {"(1999)", ";2"}:
        assert checks.codes("G4") == ("reference_target_mismatch",)


@pytest.mark.parametrize("local", [False, True])
@pytest.mark.parametrize(
    "role",
    ["embed", "block", "definition", "reference", "unrelated", "xref", "foreign"],
)
def test_attachment_binds_label_representation_and_file(tmp_path, local, role):
    from dataclasses import replace

    from paper_fetch.models.objects import ObjectOrigin
    from paper_fetch.models.render_map import RenderDecision
    from paper_fetch.models.schema import Asset
    from paper_fetch.models.segments import ObjectEmbed
    from tests.support.delivery_evidence import MATERIAL_URLS, material_delivery
    from tests.support.verification.markdown_evidence import (
        MarkdownEvidence,
        additional_materials,
        inspect_body,
    )

    request, _ = material_delivery(tmp_path, operation="download" if local else "index")
    source = article()
    source.bind_registry(request.envelope.supplementary.object_registry)
    source.assets = [Asset("supplementary", "Data", object_id="data-1")]
    url = "../../../m0.csv" if local else MATERIAL_URLS[0]
    target = tmp_path / "a/b/c/body.md"
    if role in {"block", "embed"}:
        label = "Source Data Fig. 1"
        control = ObjectEmbed(SOURCE, "data-1", "attachment")
    else:
        raw = "https://example.test/paper#data-1"
        label = "**Archive**"
        node = SOURCE
        origin = role
        if role in {"xref", "foreign"}:
            source.object_registry.objects["data-1"].reference_targets = ("data-1",)
            if role == "foreign":
                raw = url = "https://other.example/paper#data-1"
        if role in {"unrelated", "xref", "foreign"}:
            node = replace(SOURCE, resource_id="other")
            origin = "definition"
            if role == "unrelated":
                url = raw
        source.object_registry.objects["data-1"].origins = (
            ObjectOrigin(node, "supplementary", None, origin),
        )
        control = Link(
            SOURCE,
            raw,
            (Styled(SOURCE, "strong", (Text(SOURCE, "Archive"),)),),
            target_object_id="data-1",
            target_ids=("data-1",) if role in {"xref", "foreign"} else (),
        )
    source.sections[0].segments = (
        control
        if role == "block"
        else Paragraph(SOURCE, (Text(SOURCE, "See "), control, Text(SOURCE, "."))),
    )
    definition = role in {"block", "embed", "definition"}
    assert [obj.object_id for obj in additional_materials(source)] == [
        f"data-{n}" for n in range(2 if definition else 1, 5)
    ]
    anchor = f"[{label}]({url})"
    block = anchor if role == "block" else f"See {anchor}."
    body = HEADER + "\n\n## Results\n\n" + block + "\n"
    entries = {"s/0": RenderDecision("s", "s/0", 20, True, "selected", block)}

    def inspect(text):
        checks = Checks()
        _, uses = inspect_body(
            checks,
            source,
            entries,
            MarkdownEvidence(text.encode()),
            target="body.md",
            target_path=target,
        )
        return checks, uses

    checks, uses = inspect(body)
    assert not checks.issues
    (use,) = uses
    assert use.key() == (
        "body.md",
        "data-1",
        "attachment" if definition else "cross_reference",
        "material0" if definition else None,
        None,
    )
    assert body.encode()[slice(*use.span)] == anchor.encode()
    for defect in (body.replace(label, "Other"), body.replace(url, "m1.csv")):
        checks, _ = inspect(defect)
        assert "artifact_semantics_mismatch" in checks.codes("G5")


def test_bound_inline_formula_uses_its_own_bytes_after_code_and_anonymous_maths():
    from paper_fetch.models.objects import ObjectRegistry, PaperObject, Representation
    from paper_fetch.models.render_map import RenderDecision
    from tests.support.verification.markdown_evidence import (
        MarkdownEvidence,
        inspect_body,
    )

    source = article()
    registry = ObjectRegistry(source.doi, "plos", "https://example.test", "xml", True)
    registry.objects["formula"] = PaperObject(
        "formula",
        "formula",
        "body",
        "#equation",
        0,
        None,
        None,
        None,
        False,
        representations=[
            Representation(
                "eq", "structured_markdown", {}, "verified", None, "no_binary_required"
            ),
            Representation(
                "preview",
                "image",
                {},
                "verified",
                None,
                "not_requested",
                selected=False,
            ),
        ],
    )
    source.bind_registry(registry)
    source.sections[0].segments = (
        Paragraph(
            SOURCE,
            (
                Text(SOURCE, "Δ "),
                Styled(SOURCE, "code", (Text(SOURCE, "$hidden$"),)),
                Text(SOURCE, " "),
                MathInline(SOURCE, "x"),
                Text(SOURCE, " "),
                Link(
                    SOURCE,
                    "https://example.test/$hidden$",
                    (MathInline(SOURCE, "y", formula_object_id="formula"),),
                ),
            ),
        ),
    )
    text = "Δ `$hidden$` $x$ [$y$](https://example.test/$hidden$)"
    body = (HEADER + "\n\n## Results\n\n" + text + "\n").encode()
    entry = RenderDecision("s", "s/0", 20, True, "selected", text)

    def read(data):
        checks = Checks()
        _, uses = inspect_body(
            checks, source, {"s/0": entry}, MarkdownEvidence(data), target="body.md"
        )
        return checks, uses

    checks, (use,) = read(body)
    assert not checks.issues
    assert use.object_id == "formula" and use.role == "definition"
    assert use.representation_id == "eq"
    assert body[slice(*use.span)] == b"$y$"
    broken, uses = read(body.replace(b"$y$", b"y"))
    assert not uses and "occurrence_missing" in broken.codes("G5")
    registry.objects["formula"].representations.pop(0)
    broken, uses = read(body)
    assert not uses and "representation_missing" in broken.codes("G3")


def test_technical_anchor_and_omitted_target_follow_visible_context():
    from dataclasses import replace

    from paper_fetch.models.render_map import RenderDecision
    from tests.support.verification.markdown_evidence import (
        MarkdownEvidence,
        inspect_body,
    )

    source = article()
    ref = Link(
        replace(SOURCE, role="document_link"),
        "#elsevier-b1",
        (Text(SOURCE, "citation"),),
        target_ids=("b1",),
    )
    anchor = Link(replace(SOURCE, role="anchor"), "#elsevier-b1", ())
    source.sections[0].segments = (
        Paragraph(SOURCE, (Text(SOURCE, "See "), ref, Text(SOURCE, "."))),
        Paragraph(SOURCE, (Text(SOURCE, "1. "), anchor, Text(SOURCE, "Article."))),
    )
    lead = "See [citation](#elsevier-b1)."
    note = '1. <a id="elsevier-b1"></a>Article.'
    entries = {
        "s/0": RenderDecision("s", "s/0", 12, True, "selected", lead),
        "s/1": RenderDecision("s", "s/1", 8, True, "selected", note),
    }

    def verify(text):
        checks = Checks()
        doc = MarkdownEvidence((HEADER + "\n\n## Results\n\n" + text + "\n").encode())
        inspect_body(checks, source, entries, doc, target="body.md")
        return checks

    full = lead + "\n\n" + note
    assert not verify(full).issues
    for bad in (
        full.replace("1. <a", "<a").replace("</a>", "</a>1. "),
        full.replace("elsevier-b1", "elsevier-b2"),
        full.replace("</a>", '</a><a id="elsevier-b1"></a>'),
        full.replace(lead, "See citation."),
    ):
        assert verify(bad).codes("G5")
    entries["s/1"] = replace(entries["s/1"], selected=False, reason="omitted_by_budget")
    assert not verify("See citation.").issues
    assert verify(lead).codes("G5")
    assert verify("See.").codes("G5")
    assert not MarkdownEvidence(b'`<a id="elsevier-b1"></a>`').anchors


def test_generated_supplementary_bullet_excludes_embedded_attachments(tmp_path):
    from paper_fetch.models.segments import ObjectEmbed
    from tests.support.delivery_evidence import material_delivery
    from tests.support.verification.markdown_evidence import (
        additional_materials,
        material_matches,
    )

    source = article()
    request, _ = material_delivery(tmp_path)
    registry = request.envelope.supplementary.object_registry
    source.bind_registry(registry)
    source.sections[0].segments = (
        Paragraph(
            SOURCE,
            (Text(SOURCE, "Attached "), ObjectEmbed(SOURCE, "data-1", "attachment")),
        ),
    )
    assert not source.assets
    assert [obj.object_id for obj in additional_materials(source)] == [
        "data-2",
        "data-3",
        "data-4",
    ]
    material = registry.objects["data-2"]
    material.label = "Data sheet"
    material.caption = "Measured values"
    rep = material.representations[0]
    rep.source_locator["url"] = "https://example.test/results.csv"
    mid, rep.media_id = rep.media_id, None
    remote = "- [Data sheet](https://example.test/results.csv): Measured values"
    assert material_matches(remote, material, registry)
    target = tmp_path / "archive" / "body.md"
    rep.media_id = mid
    local = "- [Data sheet](../m1.csv): Measured values"
    assert material_matches(local, material, registry, target_path=target)
    for invalid in (
        remote,
        local.replace("sheet", "notes"),
        local.replace("Measured", "Predicted"),
        local.replace("Data sheet", "Data  sheet"),
        local + " " * 2000,
        local.replace("../", ""),
    ):
        assert not material_matches(invalid, material, registry, target_path=target)


@pytest.mark.parametrize("source_link", [False, True])
def test_typed_reference_requires_a_single_correct_doi_link(source_link):
    from paper_fetch.models.schema import Reference
    from tests.support.verification.markdown_evidence import check_reference

    identifier = "10.1175/a(1999)b;2"
    url = "https://doi.org/" + identifier
    text = Text(SOURCE, "Article " + identifier)
    item = Link(SOURCE, url, (text,)) if source_link else text
    ref = Reference(text.value, identifier, segments=(Paragraph(SOURCE, (item,)),))
    suffix = " [DOI](" + url + ")"
    whole = "- " + (f"[{text.value}]({url})" if source_link else text.value + suffix)

    def inspect(value):
        checks = Checks()
        check_reference(checks, ref, value, source="references/0", target="body.md")
        return checks

    assert not inspect(whole).issues
    for defect in ("- " + text.value, whole + suffix, whole.replace(url, url[:-2])):
        assert inspect(defect).codes("G5")


def test_empty_bibliography_control_preserves_its_neighboring_visible_link():
    """Science abp8622 has an empty first R16 anchor before the visible second."""
    from tests.support.verification.markdown_evidence import check_block

    href = "https://science.example/article#R16"
    italic = Styled(SOURCE, "em", (Text(SOURCE, "16"),))
    links = (Link(SOURCE, href, ()), Link(SOURCE, href, (italic,)))
    paragraph = Paragraph(SOURCE, links)
    visible = f"[*16*]({href})"
    for text in (visible, visible + visible, visible.replace("R16", "R17"), ""):
        checks = Checks()
        check_block(checks, paragraph, text, registry=None, target="body.md")
        assert bool(checks.codes("G5")) == (text != visible)


@pytest.mark.parametrize(
    "prefix",
    ["https://doi.org/https://doi.org/", "https://dx.doi.org/doi:"],
)
def test_doi_resolver_in_a_doi_path_is_checked_without_changing_the_label(prefix):
    from paper_fetch.models.schema import Reference
    from tests.support.verification.markdown_evidence import check_reference

    identifier = "10.6028/NBS.NSRDS.46"
    raw = prefix + identifier
    destination = "https://doi.org/" + identifier
    item = Link(SOURCE, raw, (Text(SOURCE, raw),))
    ref = Reference(raw, identifier, segments=(Paragraph(SOURCE, (item,)),))
    visible = f"- [{raw}]({destination})"
    for line in (visible, f"- [{raw}]({raw})", visible.replace(".46)", ".47)")):
        checks = Checks()
        check_reference(checks, ref, line, source="references/0", target="body.md")
        assert bool(checks.codes("G5")) == (line != visible)


def test_budget_checks_unselected_heading_without_rerendering(monkeypatch):
    from dataclasses import replace

    from paper_fetch.models.schema import Section
    from tests.support.verification.delivery_fidelity import check_decisions

    source, request, decisions = render_request()
    intro = source.sections[1]
    intro.rich_heading = (Text(SOURCE, intro.heading),)

    def forbidden(_):
        pytest.fail(
            "The check may not invoke the renderer to reconstruct an omitted heading"
        )

    monkeypatch.setattr(Section, "rendered_heading", property(forbidden))
    for title in ("## Introduction", "## Introduktion", ""):
        decisions[1] = replace(decisions[1], heading=title)
        checks = Checks()
        check_decisions(
            checks, article=source, request=request, decisions=decisions, truncated=True
        )
        assert bool(checks.codes("G6")) == (title != "## Introduction")


def test_paragraph_of_empty_anchors_keeps_its_identity_without_a_visible_block():
    from paper_fetch.models.render_map import RenderDecision
    from paper_fetch.models.schema import RenderOptions
    from tests.support.verification.delivery_fidelity import check_decisions
    from tests.support.verification.markdown_evidence import (
        MarkdownEvidence,
        inspect_body,
    )

    source = article()
    anchors = (Link(SOURCE, "#bib52", ()), Link(SOURCE, "#bib66", ()))
    first = Paragraph(SOURCE, anchors)
    following = Paragraph(SOURCE, (Text(SOURCE, "Test"),))
    decisions = [
        RenderDecision("header", "article", 45, True, "selected", HEADER),
        RenderDecision("s", "s/0", 3, True, "selected", ""),
        RenderDecision("s", "s/1", 1, True, "selected", "Test"),
    ]
    output = MarkdownEvidence((HEADER + "\n\n## Results\n\nTest\n").encode())
    for initial in (first, Paragraph(SOURCE, (*anchors, Text(SOURCE, "Finding")))):
        source.sections[0].segments = (initial, following)
        checks = Checks()
        entries = check_decisions(
            checks,
            article=source,
            request=RenderOptions(),
            decisions=decisions,
            truncated=False,
        )
        inspect_body(checks, source, entries, output, target="body.md")
        if initial is first:
            assert not checks.issues
        else:
            assert checks.codes("G6") == ("projection_mismatch",)
            assert "artifact_semantics_mismatch" in checks.codes("G5")


def test_encoded_whitespace_after_doi_is_removed_only_from_the_target():
    from paper_fetch.models.schema import Reference
    from tests.support.verification.markdown_evidence import check_reference

    identifier = "10.1029/2023JD038966"
    destination = "https://doi.org/" + identifier
    raw = destination + "%20"
    link = Link(SOURCE, raw, (Text(SOURCE, raw),))
    ref = Reference(raw, identifier, segments=(Paragraph(SOURCE, (link,)),))
    correct = f"- [{raw}]({destination})"
    for line in (correct, f"- [{raw}]({raw})", f"- [{destination}]({destination})"):
        checks = Checks()
        check_reference(checks, ref, line, source="references/0", target="body.md")
        assert bool(checks.codes("G5")) == (line != correct)


def test_equation_text_belongs_to_the_same_cell_as_its_formula():
    import json
    from dataclasses import asdict, replace

    from paper_fetch.models.segments import render_segment, segment_from_payload

    row = Paragraph(
        replace(SOURCE, role="equation"),
        (
            Text(replace(SOURCE, role="equation_prefix"), "A & B_1 {5%} "),
            MathInline(SOURCE, "H_0", display=True),
            MathInline(SOURCE, r"\to X", display=True),
            Text(replace(SOURCE, role="formula_label"), "(61)"),
        ),
    )
    restored = segment_from_payload(json.loads(json.dumps(asdict(row))))
    assert restored == row
    raw = "\n".join(
        (
            "$$",
            r"\begin{aligned}",
            r"\text{A \& B\_1 \{5\%\} }H_0 & \to X",
            r"\end{aligned}\tag{61}",
            "$$",
        )
    )
    assert render_segment(restored).text == raw
    for observed in (
        raw,
        raw.replace("A ", ""),
        raw.replace(r"\&", "&"),
        raw.replace("}H_0", "} & H_0"),
        raw.replace(r"\tag{61}", r"\tag{62}"),
    ):
        checks = Checks()
        check_blocks(checks, [restored], observed, target="body.md")
        if observed == raw:
            assert not checks.issues
        else:
            assert checks.codes("G2") == ("inline_semantics_lost",)
            assert checks.codes("G5") == ("artifact_semantics_mismatch",)


def test_table_vector_keeps_its_label_and_range_without_exposing_a_data_url():
    import json

    from paper_fetch.extraction.rich_text import source_ref
    from paper_fetch.extraction.source_ledger import html_document
    from paper_fetch.extraction.source_objects import read_html_object
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.objects import MediaFile
    from paper_fetch.models.render_map import RenderDecision
    from paper_fetch.models.segments import render_segment
    from tests.support.verification.markdown_evidence import inspect_body

    model = article()
    model.source = "arxiv_html"
    model.route_kind = "html"
    url = "https://example.org/article"
    raw = (
        '<table id="a"><thead><tr><th>Test</th></tr></thead><tbody><tr><td>Δ '
        '<img data-paper-fetch-inline-alt="↑2.4" data-paper-fetch-background-color="#EFF7E5" '
        'data-paper-fetch-embedded-svg="true" src="data:image/svg+xml;base64,PHN2Zy8+">'
        "</td></tr></tbody></table>"
    )
    with html_document("arxiv", raw, url, article_id=model.doi) as state:
        table = state.roots["primary"].table
        model.sections[0].segments = read_html_object(
            table, source_ref(table, "table"), url
        )
        model.bind_registry(state.registry)

    source = article_from_payload(json.loads(model.to_json()))
    registry = source.object_registry
    (block,) = source.sections[0].segments
    (graphic,) = (
        obj for obj in registry.objects.values() if obj.kind == "table_graphic"
    )
    (rep,) = graphic.representations
    assert rep.acquisition_status == "not_requested"
    assert graphic.source_alt == "↑2.4"
    assert rep.source_locator["background_color"] == "#EFF7E5"
    head = HEADER.replace("plos_xml", "arxiv_html") + "\n\n## Results\n\n"
    table = "<table>\n<thead>\n<tr><th>Test</th></tr>\n</thead>\n<tbody>\n<tr><td>Δ {}</td></tr>\n</tbody>\n</table>"

    def verify(label, *, valid):
        text = table.format(label)
        body = (head + text + "\n").encode()
        entry = RenderDecision("s", "s/0", 20, True, "selected", text)
        checks = Checks()
        _, uses = inspect_body(
            checks, source, {"s/0": entry}, MarkdownEvidence(body), target="body.md"
        )
        if valid:
            fragment = render_segment(block, registry.render)
            assert fragment.text == text
            assert not checks.issues
            _, use = uses
            assert use.object_id == graphic.object_id and use.role == "inline_media"
            assert use.representation_id == rep.representation_id
            assert body[slice(*use.span)].decode() == label
        else:
            assert checks.codes("G5")

    label = '<span style="background-color:#EFF7E5">↑2.4</span>'
    verify(label, valid=True)
    for wrong in (
        label.replace("↑", "↓"),
        label.replace("2.4", "2.5"),
        label.replace("#EFF7E5", "#FFE6E6"),
        "",
        "↑2.4",
        '<img src="data:image/svg+xml;base64,PHN2Zy8+" alt="↑2.4">',
    ):
        verify(wrong, valid=False)
    rep.source_locator["background_color"] = "#EFF7E5;display:none"
    with pytest.raises(ValueError, match="Invalid table image reference"):
        render_segment(block, registry.render)
    del rep.source_locator["background_color"]
    with pytest.raises(ValueError, match="Invalid table image reference"):
        render_segment(block, registry.render)
    rep.source_locator["background_color"] = "#EFF7E5"
    graphic.source_alt = '↑<img src="x">'
    assert (
        "↑&lt;img src=&quot;x&quot;&gt;" in render_segment(block, registry.render).text
    )
    graphic.source_alt = "↑2.4"
    rep.media_id = "plot"
    registry.media_files["plot"] = MediaFile(
        "plot",
        "assets/plot.svg",
        "output_dir",
        None,
        None,
        "image/svg+xml",
        22,
        8,
        "verified",
    )
    verify('<img src="assets/plot.svg" alt="↑2.4">', valid=True)
    verify('<img src="assets/plot.svg" alt="↓2.4">', valid=False)
    verify(label, valid=False)


def test_aligned_equation_graphics_keep_their_own_source_and_byte_ranges():
    import json
    from dataclasses import replace

    from paper_fetch.extraction.rich_text import source_ref
    from paper_fetch.extraction.source_ledger import html_document
    from paper_fetch.extraction.source_objects import declare_image
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.render_map import RenderDecision
    from paper_fetch.models.segments import render_segment
    from tests.support.verification.markdown_evidence import inspect_body

    original = article()
    original.source = "arxiv_html"
    original.route_kind = "html"
    raw = (
        '<table data-paper-fetch-layout="equation"><tr><td><math><mtext>'
        '<object type="image/svg+xml" data="left.svg"></object>'
        '<object type="image/svg+xml" data="right.svg"></object>'
        "</mtext></math></td></tr></table>"
        '<table><tr><td><img src="cell.svg"></td></tr></table>'
    )
    with html_document(
        "arxiv", raw, "https://example.org/article", article_id=original.doi
    ) as state:
        doc = state.roots["primary"]
        graphics = tuple(
            declare_image(
                node,
                source_ref(node, "image"),
                "https://example.org/" + node["data"],
                "",
                formula=True,
            )
            for node in doc.select("object")
        )
        cell = declare_image(
            doc.img,
            source_ref(doc.img, "image"),
            "https://example.org/cell.svg",
            "",
            formula=True,
        )
        assert state.registry.objects[cell.object_id].parent_role == "table_cell"
        original.bind_registry(state.registry)
        original.sections[0].segments = (
            Paragraph(
                replace(SOURCE, role="equation"),
                (
                    MathInline(
                        SOURCE,
                        r"μ=\text{left}+\text{right}",
                        display=True,
                        degraded=True,
                    ),
                    *graphics,
                    Text(replace(SOURCE, role="formula_label"), "(20)"),
                ),
            ),
        )
    source = article_from_payload(json.loads(original.to_json()))
    assert source.sections[0].segments == original.sections[0].segments
    registry = source.object_registry
    (block,) = source.sections[0].segments
    left = "![Formula](https://example.org/left.svg)"
    right = "![Formula](https://example.org/right.svg)"
    expression = "\n".join(
        (
            "$$",
            r"\begin{aligned}",
            r"μ=\text{left}+\text{right}",
            r"\end{aligned}\tag{20}",
            "$$",
        )
    )
    text = "\n".join((expression, left, right))
    fragment = render_segment(block, registry.render)
    assert fragment.text == text
    ids = [obj.object_id for obj in graphics]
    assert [mark.object_id for mark in fragment.components] == ids
    assert all(registry.objects[oid].parent_role is None for oid in ids)
    header = HEADER.replace("plos_xml", "arxiv_html") + "\n\n## Results\n\n"
    entry = RenderDecision("s", "s/0", 20, True, "selected", text)

    def read(value):
        body = (header + value + "\n").encode()
        checks = Checks()
        _, uses = inspect_body(
            checks, source, {"s/0": entry}, MarkdownEvidence(body), target="body.md"
        )
        return checks, uses, body

    checks, uses, body = read(text)
    assert not checks.issues
    assert [use.object_id for use in uses] == ids
    assert [use.role for use in uses] == ["inline_media", "inline_media"]
    assert [body[slice(*use.span)].decode() for use in uses] == [left, right]
    switched, _, _ = read("\n".join((expression, right, left)))
    assert "media_evidence_missing" in switched.codes("G5")
    missing, _, _ = read("\n".join((expression, left)))
    assert "occurrence_missing" in missing.codes("G5")
    for wrong in (text.replace("Formula", "Figure"), text.replace("left}", "right}")):
        broken, _, _ = read(wrong)
        assert "artifact_semantics_mismatch" in broken.codes("G5")


def test_aligned_equation_keeps_two_expressions_and_trailing_text_in_one_cell():
    import json
    from dataclasses import asdict, replace

    from paper_fetch.models.segments import render_segment, segment_from_payload

    block = Paragraph(
        replace(SOURCE, role="equation"),
        (
            MathInline(SOURCE, "Z_N", display=True),
            Text(replace(SOURCE, role="equation_join"), " "),
            MathInline(SOURCE, "(d-p-1)", display=True),
            Text(replace(SOURCE, role="equation_suffix"), "-form & A_2"),
            MathInline(SOURCE, "=X", display=True),
            Text(replace(SOURCE, role="formula_label"), "(b)"),
        ),
    )
    saved = segment_from_payload(json.loads(json.dumps(asdict(block))))
    assert saved == block
    expected = "\n".join(
        (
            "$$",
            r"\begin{aligned}",
            r"Z_N\text{ }(d-p-1)\text{-form \& A\_2} & =X",
            r"\end{aligned}\tag{b}",
            "$$",
        )
    )
    assert render_segment(saved).text == expected
    for text in (
        expected,
        expected.replace(r"\text{ }", ""),
        expected.replace(r"\text{ }", " & "),
        expected.replace("form", "forms"),
        expected.replace(r"\&", "&"),
        expected.replace(" & =X", "=X"),
    ):
        checks = Checks()
        check_blocks(checks, [saved], text, target="body.md")
        if text == expected:
            assert not checks.issues
        else:
            assert "inline_semantics_lost" in checks.codes("G2")
            assert "artifact_semantics_mismatch" in checks.codes("G5")


@pytest.mark.parametrize("label", ["(3)", "3", None])
def test_aligned_equation_preserves_number_and_independent_cells(label):
    from dataclasses import replace

    row = replace(SOURCE, role="equation")
    matrix = r"\begin{matrix}1 & 2\end{matrix}"
    cells = (MathInline(SOURCE, "A"), MathInline(SOURCE, matrix))
    if label is not None:
        cells += (Text(replace(SOURCE, role="formula_label"), label),)
    number = r"\tag{3}" if label else ""
    lines = ("$$", r"\begin{aligned}", "A & " + matrix, r"\end{aligned}" + number, "$$")
    raw = "\n".join(lines)
    for observed in (
        raw,
        raw.replace("A & ", "A"),
        raw.replace("1 & 2", "2 & 1"),
        raw.replace(r"\end{aligned}" + number, r"\end{aligned}\tag{4}"),
        raw.replace("A & ", r"A \\ " + "\n"),
    ):
        checks = Checks()
        check_blocks(checks, [Paragraph(row, cells)], observed, target="body.md")
        if observed == raw:
            assert not checks.issues
        else:
            assert checks.codes("G2") == ("inline_semantics_lost",)
            assert checks.codes("G5") == ("artifact_semantics_mismatch",)
    checks = Checks()
    check_blocks(
        checks,
        [Paragraph(row, (MathInline(SOURCE, "x"),))],
        "$$\n\\begin{aligned}\nx\n\\end{aligned}\n$$",
        target="body.md",
    )
    assert not checks.issues


def test_literal_entity_spellings_survive_science_html_and_markdown_decoding():
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers.science import ScienceClient
    from tests.support.silverchair import build_html_payload
    from tests.support.verification.source_audit import audit_source

    client = ScienceClient(None, {})
    metadata = {"doi": "10.1234/unit", "title": "Study"}
    source = f"""<article><div id="bodymatter" class="article__body">
    <h2>Introduction</h2><p>{"Contributions and roles were recorded. " * 30}</p><h2>Roles</h2>
    <p>Review &amp;amp; editing. R&amp;D; D &amp; A. &amp;#38; &amp;#x26; &amp;lt; &lt;S&gt;. &amp;notin and &amp;notinX;.</p>
    <p><a href="https://example.org/x?a=b&amp;c=d">A &amp; B</a></p></div></article>"""
    raw = build_html_payload(client, source, "https://example.org/unit", metadata)
    model = client.to_article_model(metadata, raw)
    article = article_from_payload(model.to_dict())
    assert not audit_source(raw.content, article)["checks"]["issues"]
    sections = [s for s in article.sections if s.heading == "Roles"]
    (section,) = sections
    rendered = article.to_ai_markdown(max_tokens="full_text")
    exact = (
        "Review &amp;amp; editing. R&D; D & A. &amp;#38; &amp;#x26; &amp;lt; &lt;S&gt;. &notin and &notinX;.\n\n"
        "[A & B](https://example.org/x?a=b&c=d)"
    )
    assert exact in rendered
    checks = Checks()
    check_blocks(checks, section.segments, exact, target="body.md")
    assert not checks.issues
    check_blocks(
        checks, section.segments, exact.replace("&amp;amp;", "&amp;"), target="body.md"
    )
    assert "inline_semantics_lost" in checks.codes("G2")


def test_xml_link_keeps_literal_entities_and_ordinary_query_separators():
    from xml.etree.ElementTree import fromstring

    from paper_fetch.extraction.rich_text import read_inline
    from paper_fetch.models.segments import render_inline
    from tests.support.markdown_presentation import markdown_soup

    node = fromstring(
        '<p><ext-link xmlns:xlink="http://www.w3.org/1999/xlink" '
        'xlink:href="https://example.org/view?a=1&amp;amp;b=2&amp;c=3">Data</ext-link></p>'
    )
    (link,) = read_inline(node)
    expected = "https://example.org/view?a=1&amp;b=2&c=3"
    assert link.destination == expected
    rendered = render_inline((link,)).text
    assert rendered == "[Data](https://example.org/view?a=1&amp;amp;b=2&c=3)"
    assert markdown_soup(rendered).a["href"] == expected
    checks = Checks()
    paragraph = Paragraph(SOURCE, (link,))
    check_blocks(checks, (paragraph,), rendered, target="body.md")
    assert not checks.issues
    check_blocks(checks, (paragraph,), f"[Data]({expected})", target="body.md")
    assert "reference_target_mismatch" in checks.codes("G4")


def test_separate_quotes_and_paragraphs_within_one_quote_have_distinct_boundaries():
    from dataclasses import replace

    from paper_fetch.models.render_map import RenderDecision
    from paper_fetch.models.schema import RenderOptions
    from paper_fetch.models.segments import SourceRef
    from tests.support.verification.delivery_fidelity import check_decisions
    from tests.support.verification.markdown_evidence import (
        MarkdownEvidence,
        inspect_body,
    )

    source = article()
    section = source.sections[0]
    section.segments = tuple(
        Paragraph(
            SourceRef("primary", f"/blockquote[{box}]/p[{n}]", "quote"),
            (Text(SOURCE, text),),
        )
        for box, n, text in [(1, 1, "α"), (1, 2, "β"), (2, 1, "γ")]
    )
    decisions = [
        RenderDecision("header", "article", 45, True, "selected", HEADER),
        RenderDecision("s", "s/0", 4, True, "selected", "> α"),
        RenderDecision("s", "s/1", 2, True, "selected", "> β"),
        RenderDecision("s", "s/2", 1, True, "selected", "> γ"),
    ]

    def verify(body):
        checks = Checks()
        entries = check_decisions(
            checks,
            article=source,
            request=RenderOptions(),
            decisions=decisions,
            truncated=False,
        )
        doc = MarkdownEvidence((HEADER + "\n\n## Results\n\n" + body).encode())
        inspect_body(checks, source, entries, doc, target="body.md")
        return checks

    exact = "> α\n>\n> β\n\n> γ"
    assert not verify(exact).issues
    assert verify(exact.replace("\n>\n", "\n\n")).codes("G5")
    assert verify(exact.replace("\n\n", "\n>\n")).codes("G5")
    decisions[2] = replace(decisions[2], cost=1)
    assert "projection_mismatch" in verify(exact).codes("G6")


def test_html_title_keeps_literal_markup_distinct_from_native_subscript():
    import json

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers.pnas import PnasClient
    from tests.support._paper_fetch_support import FixtureHtmlTransport
    from tests.support.silverchair import build_html_payload
    from tests.support.verification.source_audit import audit_source

    doi = "10.1073/pnas.2215278120"
    client = PnasClient(FixtureHtmlTransport({}), {})
    meta = {"doi": doi}
    title = "Markup &lt;sub&gt;1&lt;/sub&gt; and CO<sub>2</sub>, A &amp;notin and B"
    prose = "Distinct measurements recorded before the final observation. " * 22
    source = (
        f'<meta name="citation_doi" content="{doi}"><article><h1>{title}</h1>'
        f'<section id="bodymatter"><h2>Results</h2><p>{prose}</p></section></article>'
    )
    raw = build_html_payload(
        client, source, f"https://www.pnas.org/doi/full/{doi}", meta
    )
    model = client.to_article_model(meta, raw)
    restored = article_from_payload(json.loads(json.dumps(model.to_dict())))
    assert restored is not None
    expected = r"Markup \<sub\>1\</sub\> and CO<sub>2</sub>, A &notin and B"
    assert restored.metadata.title == expected
    assert not audit_source(raw.content, restored)["checks"]["issues"]
    for corrupted in (expected.replace("\\", ""), expected.replace("&notin", "¬in")):
        restored.metadata.title = corrupted
        issues = audit_source(raw.content, restored)["checks"]["issues"]
        assert any(issue["code"] == "metadata_mismatch" for issue in issues)


def test_declared_inline_legend_survives_serialization_and_delivery():
    """Constructed example of a labelled scale with nested colour and underlining."""
    import json
    from dataclasses import asdict

    from paper_fetch.extraction.rich_text import read_inline
    from paper_fetch.extraction.source_ledger import editable_html
    from paper_fetch.models.segments import (
        inline_from_payload,
        render_inline,
        segment_from_payload,
    )

    raw = (
        '<p><span data-paper-fetch-color="#FF0000" data-paper-fetch-underline="true">'
        "A<span>B</span> </span><span>C</span><span>D</span><em>E</em></p>"
    )
    node = editable_html(raw).p
    assert render_inline(read_inline(node)).text == "AB CD<em>E</em>"
    blue, red, single, double = node.select("span")
    blue["data-paper-fetch-color"] = "#0000FF"
    blue["data-paper-fetch-underline"] = "true"
    red["data-paper-fetch-color"] = "#FF00FF"
    single["data-paper-fetch-underline"] = "true"
    double["data-paper-fetch-underline"] = "double"
    paragraph = Paragraph(SOURCE, read_inline(node))
    payload = json.loads(json.dumps(asdict(paragraph)))
    assert "color" not in payload["content"][-1]
    restored = segment_from_payload(payload)
    assert restored == paragraph
    expected = (
        '<u style="color:#0000FF">A<span style="color:#FF00FF">B</span> </u>'
        '<u>C</u><u style="text-decoration-style:double">D</u>*E*'
    )
    assert render_inline(restored.content).text == expected
    for candidate in (
        expected,
        expected.replace("#FF00FF", "#FF0000"),
        expected.replace("<u>C</u>", "C"),
        expected.replace(' style="text-decoration-style:double"', ""),
        expected.replace(" </u>", "</u> "),
    ):
        checks = Checks()
        check_blocks(checks, (restored,), candidate, target="body.md")
        assert bool(checks.issues) is (candidate != expected)
    value = payload["content"][0]
    with pytest.raises(ValueError):
        inline_from_payload({**value, "color": '#00FF00" onclick="x'})
    with pytest.raises(ValueError):
        inline_from_payload({**value, "style": "script"})


def test_declared_colour_preserves_emphasis_and_only_trusted_highlights():
    from dataclasses import asdict

    from paper_fetch.extraction.rich_text import read_inline
    from paper_fetch.extraction.source_ledger import editable_html, html_document
    from paper_fetch.models.segments import (
        inline_from_payload,
        render_inline,
        segment_from_payload,
    )

    node = editable_html(
        '<p><span class="ltx_font_bold">A</span><span class="ltx_font_italic"> B</span>'
        ' <span data-paper-fetch-background-color="#000000">32.0</span></p>'
    ).p
    bold, italic, value = node.select("span")
    assert "data-paper-fetch-background-color" not in value.attrs
    bold["data-paper-fetch-color"] = "#C1615D"
    italic["data-paper-fetch-color"] = "#306998"
    value["data-paper-fetch-background-color"] = "#FFE6E6"
    # Only the LaTeXML adapter gives these classes a font meaning.
    assert "**A**" not in render_inline(read_inline(node)).text
    with html_document("arxiv", str(node), "https://arxiv.org/html/sample"):
        original = Paragraph(SOURCE, read_inline(node))
    payload = asdict(original)
    restored = segment_from_payload(payload)
    assert restored == original
    expected = (
        '<span style="color:#C1615D">**A**</span><span style="color:#306998"> *B*</span> '
        '<mark style="background-color:#FFE6E6">32.0</mark>'
    )
    assert render_inline(restored.content).text == expected
    for candidate in (
        expected,
        expected.replace("#FFE6E6", "#000000"),
        expected.replace("background-", ""),
        expected.replace("mark", "span"),
        expected.replace("**A**", "A"),
        expected.replace(" *B*", "*B*"),
        expected.replace("32.0", "32"),
    ):
        checks = Checks()
        check_blocks(checks, (restored,), candidate, target="body.md")
        assert bool(checks.issues) is (candidate != expected), candidate
    highlight = payload["content"][-1]
    with pytest.raises(ValueError):
        inline_from_payload({**highlight, "color": "#FFFFFF;background:url(x)"})
    with pytest.raises(ValueError):
        inline_from_payload(
            {key: val for key, val in highlight.items() if key != "color"}
        )


@pytest.mark.parametrize(
    ("middle", "expected"),
    [
        ("<b> </b>", "A B"),
        ("<em>\u2009</em>", "A B"),
        ("<i>\xa0</i>", "A B"),
        ("<strong> x </strong>", "A **x** B"),
        ("<em></em>", "AB"),
    ],
)
def test_whitespace_only_emphasis_has_one_separator(middle, expected):
    from paper_fetch.extraction.rich_text import read_inline
    from paper_fetch.extraction.source_ledger import editable_html
    from paper_fetch.models.segments import render_inline

    source = editable_html(f"<p>A{middle}B</p>")
    assert render_inline(read_inline(source.p)).text == expected


def test_unlabelled_bullet_lists_keep_their_source_boundaries():
    from paper_fetch.models.schema import Section
    from tests.support.markdown_presentation import markdown_soup

    def group(label):
        return ListBlock(SOURCE, False, ((Paragraph(SOURCE, (Text(SOURCE, label),)),),))

    paper = article()
    paper.sections = [
        Section(
            "Results",
            2,
            "body",
            section_id="s",
            segments=(
                group("A"),
                group("B"),
                group("C"),
                Paragraph(SOURCE, (Text(SOURCE, "Break"),)),
                group("D"),
            ),
        )
    ]
    section = paper.sections[0]
    assert section.text == "- A\n\n+ B\n\n- C\n\nBreak\n\n- D"
    for budget in ("full_text", 1000):
        rendered = markdown_soup(paper.to_ai_markdown(max_tokens=budget))
        assert [ul.get_text(strip=True) for ul in rendered.select("ul")] == list("ABCD")
    for text, valid in (
        (section.text, True),
        (section.text.replace("+ B", "- B"), False),
    ):
        checks = Checks()
        check_blocks(checks, section.segments, text, target="body.md")
        assert (not checks.issues) == valid


def test_nested_lists_preserve_their_own_groups_and_child_byte_ranges():
    from xml.etree import ElementTree as ET

    from paper_fetch.extraction.rich_text import read_blocks
    from paper_fetch.models.schema import Section
    from tests.support.markdown_presentation import markdown_soup

    # Minimal variant of the two sibling lists in gmd-11-3659-2018.
    blocks = read_blocks(
        ET.fromstring("""
        <sec><list><list-item><p>Outer</p>
          <list><list-item><p>α</p></list-item><list-item><p>β</p></list-item></list>
          <list><list-item><p>γ</p></list-item></list>
        </list-item></list><list><list-item><p>Next</p></list-item></list></sec>
        """)
    )
    text = Section("Results", 2, "body", segments=blocks).text
    reader = markdown_soup(text)
    assert len(reader.select("body > ul")) == 2
    assert [ul.get_text(strip=True) for ul in reader.select("li > ul")] == ["αβ", "γ"]
    checks = Checks()
    spans = check_blocks(checks, blocks, text, target="body.md")
    assert not checks.issues
    assert [text.encode()[lo:hi].decode() for _, (lo, hi) in spans] == [
        "Outer",
        "α",
        "β",
        "γ",
        "Next",
    ]
    check_blocks(checks, blocks, text.replace("+ γ", "- γ"), target="body.md")
    assert "block_boundary_lost" in checks.codes("G4")

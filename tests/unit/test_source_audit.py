"""Audit source inputs and the facts retained through assembly."""

from dataclasses import replace

import pytest

from paper_fetch.models.schema import Reference
from paper_fetch.models.segments import Text
from paper_fetch.providers.plos import PlosClient
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
from tests.support.verification.source_audit import audit_source

DOI = "10.1371/journal.pone.0012345"
URL = f"https://journals.plos.org/plosone/article/file?id={DOI}&type=manuscript"
FORMULA = '<disp-formula id="m1"><tex-math>x=2</tex-math></disp-formula>'
TAIL = "Head.<p>A.</p>Tail."
LIST = (
    '<list list-type="order"><list-item><label>i</label><p>First</p></list-item>'
    "<list-item><label>ii</label><p>Second</p></list-item></list>"
)
NESTED = '<p>A.</p><sec id="s2"><title>U</title><p>Inner</p></sec>'
SIBLINGS = '<p>A.</p></sec><sec id="s2"><title>U</title>'
SAME = "<p>A.</p><p>A.</p>"


def _source(body, heading="<title>T</title>", *, back=""):
    xml = f"""<article><front><article-meta><article-id pub-id-type="doi">{DOI}</article-id>
    <title-group><article-title>Plot A</article-title></title-group></article-meta></front>
    <body><sec id="s">{heading}{body}<p>End.</p></sec></body>{back}</article>""".encode()
    client = PlosClient(
        FixtureHtmlTransport({URL: http_response(URL, xml, "application/xml")}), {}
    )
    raw = client.fetch_raw_fulltext(DOI, {"doi": DOI})
    article = client.to_article_model({"doi": DOI}, raw)
    assert raw.content.source_inputs.sources.resources["primary"].body == xml
    original = audit_source(raw.content, article)
    assert not original["checks"]["issues"]
    assert [t["template"] for t in original["templates"]] == [
        "plos-jats",
        *(["citation-alternatives"] if "citation-alternatives" in back else []),
    ]
    assert all(t["checked"] and not t["missing"] for t in original["templates"])
    return raw.content, article


def _issues(content, article):
    issues = audit_source(content, article)["checks"]["issues"]
    assert issues
    return {(issue["gate"], issue["code"]) for issue in issues}


@pytest.mark.parametrize(
    ("body", "index"),
    [
        (SAME, 0),
        (TAIL, 0),
        (TAIL, 2),
        (LIST, 0),
        (FORMULA, 0),
        *((f"<p>Before.{FORMULA}After.</p>", i) for i in range(3)),
    ],
)
def test_independent_block_and_mixed_content_loss(body, index):
    content, article = _source(body)
    section = article.sections[0]
    section.segments = section.segments[:index] + section.segments[index + 1 :]
    assert any(gate == "G2" for gate, _ in _issues(content, article))


@pytest.mark.parametrize("heading", ["", "<title>T</title>"])
def test_bare_text_and_tail_order(heading):
    content, article = _source(TAIL, heading)
    section = article.sections[0]
    head, paragraph, tail, end = section.segments
    section.segments = tail, paragraph, head, end
    assert any(gate == "G2" for gate, _ in _issues(content, article))


def test_f15_absent_source_is_recorded_before_comparison():
    content, article = _source(SAME)
    evidence = audit_source(replace(content, source_inputs=None), article)
    checks = evidence["checks"]
    assert not evidence["templates"] and not checks["checked"]
    assert checks["missing"] == {"G1": 1}
    assert checks["issues"] == [
        dict(gate="G1", code="source_unavailable", source="primary", target="")
    ]


@pytest.mark.parametrize("body", [SAME, "<p>Unique paragraph.</p><p>A.</p>"])
def test_deleting_paragraph_from_both_ledger_and_article_is_detectable(body):
    content, article = _source(body)
    ledgers = content.source_inputs.sources.ledgers
    original = ledgers["primary"]
    ledgers["primary"] = replace(
        original,
        paths=tuple(r for r in original.paths if not r.endswith("/p[1]")),
    )
    section = article.sections[0]
    section.segments = section.segments[1:]
    assert {("G1", "source_region_missing"), ("G2", "block_missing")} <= _issues(
        content, article
    )


def test_separate_response_requires_the_acquired_bytes_in_both_directions():
    from paper_fetch.workflow.acceptance.source_audit import audit_source as audit

    content, article = _source(SAME)
    inputs = content.source_inputs
    inputs.add_resource("linked.json", b"{}", "https://example.org/linked", "json")
    assert not audit(content, article)["checks"]["issues"]
    del inputs.resources["linked.json"]
    issues = audit(content, article)["checks"]["issues"]
    assert [(row["code"], row["source"]) for row in issues] == [
        ("source_entry_missing", "subresources/linked.json")
    ]


def test_embedded_image_gap_survives_assembly_without_tainting_attachments():
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.schema import SupplementaryResult
    from paper_fetch.workflow.acceptance.source_audit import verify_article_sources
    from tests.support.arxiv_graphic_replay import arxiv_html_payload

    client, content, payload = arxiv_html_payload(
        "2401.00001v1",
        "https://arxiv.org/html/2401.00001v1",
        b"""<article class="ltx_document"><section><p>Symbols.</p>
        <figure class="ltx_figure" id="F1"><svg class="ltx_picture" id="v1">
        <foreignObject><div><img src="2401.00001v1/Fig/a.png"></div></foreignObject>
        </svg><figcaption>Figure 1: Result.</figcaption></figure></section></article>""",
    )
    article = client.to_article_model(content.merged_metadata, payload)
    inventory = SupplementaryResult(
        operation="index",
        discovery_complete=True,
        discovery_status="empty",
        identity_verified=True,
    )
    verify_article_sources(content, article, inventory)
    assert inventory.discovery_complete and inventory.discovery_status == "empty"
    restored = article_from_payload(article.to_dict())
    assert restored.source_evidence["checks"]["issues"] == [
        {
            "stage": "objects",
            "code": "unsupported_media",
            "source": "primary/html[1]/body[1]/article[1]/section[1]/figure[1]/svg[1]",
            "target": "embedded_image",
        }
    ]


@pytest.mark.parametrize("fault", ["reverse", "duplicate", "new", "reference"])
def test_equal_instances_and_extras(fault):
    content, article = _source(SAME)
    section = article.sections[0]
    first, second, end = section.segments
    if fault == "reverse":
        section.segments = second, first, end
    elif fault == "duplicate":
        section.segments = first, first, second, end
    elif fault == "new":
        section.segments += (
            replace(
                first,
                source=replace(first.source, node_path="/article[1]/body[9]/p[99]"),
            ),
        )
    else:
        article.references.append(Reference(raw="Additional citation."))
    assert any(gate == "G2" for gate, _ in _issues(content, article))


@pytest.mark.parametrize("fault", ["value", "delete", "heading", "label"])
def test_interface_words_and_label_are_article_content(fault):
    content, article = _source(
        "<p>Subscribe to the treatment group.</p>",
        "<label>1</label><title>Menu</title>",
    )
    section = article.sections[0]
    assert section.heading == "1 Menu"
    first, end = section.segments
    if fault == "delete":
        section.segments = (end,)
    elif fault == "value":
        section.segments = (
            replace(first, content=(Text(first.source, "Subscribe"),)),
            end,
        )
    else:
        section.rich_heading = tuple(
            replace(item, value="Wrong")
            if isinstance(item, Text)
            and item.value == ("1" if fault == "label" else "Menu")
            else item
            for item in section.rich_heading
        )
    assert any(gate == "G2" for gate, _ in _issues(content, article))


@pytest.mark.parametrize("fault", ["order", "markers", "ordered"])
def test_list_order_and_explicit_markers(fault):
    content, article = _source(LIST)
    section = article.sections[0]
    block, end = section.segments
    assert block.ordered and block.explicit_markers == ("i", "ii")
    changed = {
        "order": replace(block, items=tuple(reversed(block.items))),
        "markers": replace(block, explicit_markers=("a", "b")),
        "ordered": replace(block, ordered=False),
    }
    section.segments = changed[fault], end
    _issues(content, article)


def test_display_formula_value_independent_of_paragraph_boundary():
    content, article = _source(f"<p>Before.{FORMULA}After.</p>")
    section = article.sections[0]
    before, display, after, end = section.segments
    section.segments = (
        before,
        replace(display, content=(replace(display.content[0], latex="y=3"),)),
        after,
        end,
    )
    assert ("G2", "inline_semantics_lost") in _issues(content, article)


def test_sibling_order_is_not_derived_from_the_model():
    content, article = _source(SIBLINGS)
    article.sections.reverse()
    for index, section in enumerate(article.sections):
        section.source_order = index
    assert ("G2", "block_order_changed") in _issues(content, article)


@pytest.mark.parametrize(
    "field",
    [
        "parent_id",
        "continuation_of",
        "source_scope_id",
        "section_id",
        "kind",
        "region",
        "level",
    ],
)
def test_nested_owner_and_continuation(field):
    content, article = _source(NESTED)
    parent, child, continuation = article.sections
    assert child.parent_id == continuation.continuation_of == parent.section_id
    assert continuation.source_scope_id == parent.source_scope_id
    section = continuation if field == "continuation_of" else child
    value = {
        "section_id": parent.section_id,
        "kind": "abstract",
        "region": "back_matter",
        "source_scope_id": "other",
        "level": 5,
    }.get(field)
    setattr(section, field, value)
    assert ("G4", "section_owner_mismatch") in _issues(content, article)


def test_numbered_mathml_rows_keep_each_label_bound_to_its_original_expression():
    content, article = _source(
        "<p>Units<disp-formula><math><mtable>"
        "<mlabeledtr><mtd><mtext>2</mtext></mtd><mtd><mi>x</mi></mtd></mlabeledtr>"
        "<mlabeledtr><mtd><mtext>3</mtext></mtd><mtd><mi>y</mi></mtd></mlabeledtr>"
        "</mtable></math></disp-formula>Done.</p>"
    )
    section = article.sections[0]
    before, two, x, three, y, after, end = section.segments
    assert [n.content[0].children[0].value for n in (two, three)] == ["2", "3"]
    assert [formula.content[0].latex for formula in (x, y)] == ["x", "y"]
    section.segments = (
        before,
        replace(two, content=three.content),
        x,
        replace(three, content=two.content),
        y,
        after,
        end,
    )
    assert ("G4", "formula_label_mismatch") in _issues(content, article)


@pytest.mark.parametrize(
    ("change", "gate", "code"),
    [
        ("caption", "G2", "inline_semantics_lost"),
        ("origin", "G3", "object_binding_unresolved"),
        ("url", "G4", "reference_target_mismatch"),
        ("route", "G3", "object_binding_unresolved"),
        ("author", "G2", "metadata_mismatch"),
        ("keyword", "G2", "metadata_mismatch"),
    ],
)
def test_graphic_identity_and_metadata_are_checked_against_the_source(
    change, gate, code
):
    from paper_fetch.models.codec import article_from_payload

    raw = """<fig id="f1"><label>Figure 1</label>
    <caption><title>Plot</title><p>Observed.</p></caption>
    <graphic href="https://example.test/primary.png"/></fig>
    <fig id="f2"><label>Figure 2</label>
    <caption><title>Diagram</title><p>Derived.</p></caption>
    <graphic href="https://example.test/secondary.png"/></fig>"""
    content, article = _source(raw)
    article = article_from_payload(article.to_dict())
    first, second = article.object_registry.objects.values()
    assert not audit_source(content, article)["checks"]["issues"]
    if change == "caption":
        first.rich_caption = second.rich_caption
    elif change == "origin":
        first.origins = (second.origins[0], *first.origins[1:])
    elif change == "url":
        first.representations[0].source_locator["url"] = (
            "https://other.example/image.png"
        )
    elif change == "route":
        article.object_registry.route_kind = "html"
    elif change == "author":
        article.metadata.authors.append("A. Researcher")
    else:
        article.metadata.keywords.append("Unrelated")
    assert (gate, code) in _issues(content, article)


def test_swapped_figure_and_attachment_origins_do_not_mask_a_wrong_citation():
    content, article = _source(
        """<fig id="f1"><label>Figure 1</label>
        <caption><title>Plot</title><p>Observed.</p></caption>
        <graphic href="https://example.test/primary.png"/></fig>
        <supplementary-material id="s1" href="https://example.org/one.csv">
        <label>Data</label></supplementary-material>""",
        back="""<back><ref-list><ref id="r1"><label>1</label>
        <mixed-citation>Study. <pub-id pub-id-type="doi">10.1234/abc</pub-id></mixed-citation>
        </ref></ref-list></back>""",
    )
    figure, material = article.object_registry.objects.values()
    figure.origins, material.origins = material.origins, figure.origins
    article.references[0].doi = "10.1234/other"

    issues = audit_source(content, article)["checks"]["issues"]
    assert {
        ("object_missing", "fig[1]", "object_registry.objects"),
        ("source_entry_missing", "supplementary-material[1]", "supplementary.assets"),
        ("reference_target_mismatch", "pub-id[1]", "references[0]"),
    } <= {(i["code"], i["source"].split("/")[-1], i["target"]) for i in issues}


@pytest.mark.parametrize(
    "field",
    [
        "doi",
        "title",
        "year",
        "label",
        "raw_identifier",
        "resource",
        "canonical_doi",
        "rendered_target",
        "note",
        "order",
    ],
)
def test_citation_alternatives_inherit_only_the_matching_work_and_keep_notes(field):
    raw = "10.1061/(asce)1084-0699(2002)7:1(64)"
    content, article = _source(
        "<p>One.</p>",
        back=f"""<back><ref-list>
        <ref id="r8"><label>8</label><citation-alternatives>
        <mixed-citation>Measured <italic>range</italic>.</mixed-citation>
        <element-citation><article-title>First work</article-title><year>2002</year>
        <pub-id pub-id-type="doi">{raw}</pub-id></element-citation></citation-alternatives>
        <note><p>Correction.</p><p>Correction.</p></note></ref>
        <ref id="r9"><label>9</label><mixed-citation>Undated field notes.</mixed-citation>
        <element-citation><article-title>Other work</article-title><year>2024</year>
        <pub-id pub-id-type="doi">10.1234/other</pub-id></element-citation></ref>
        </ref-list></back>""",
    )
    first, second = article.references
    assert (
        first.title,
        first.year,
        first.raw_identifier,
        first.canonical_doi,
        first.rendered_target,
    ) == ("First work", "2002", raw, raw, "https://doi.org/" + raw)
    assert (
        first.raw.startswith("8. Measured *range*.")
        and first.raw.count("Correction.") == 2
    )
    assert (second.title, second.year, second.doi) == (None, None, None)
    assert "Other work" in second.raw
    if field == "resource":
        start, *rest = first.segments
        first.segments = (
            replace(start, source=replace(start.source, resource_id="unrelated")),
            *rest,
        )
        assert ("G4", "reference_target_mismatch") in _issues(content, article)
    elif field == "note":
        first.segments = first.segments[:-1]
        assert ("G2", "block_missing") in _issues(content, article)
    elif field == "order":
        first.segments = first.segments[::-1]
        assert ("G4", "block_order_changed") in _issues(content, article)
    else:
        setattr(first, field, getattr(first, field)[:-1])
        assert ("G4", "reference_target_mismatch") in _issues(content, article)


@pytest.mark.parametrize("damage", ["swap", "credit", "caption", "license"])
def test_material_description_fields_keep_ownership_and_order(damage):
    from paper_fetch.models.codec import article_from_payload

    content, original = _source(
        '<supplementary-material id="s1" href="https://example.org/one.csv">'
        "<label>Data</label><attrib>Credit A.</attrib>"
        "<caption>Prefix.<p>Temperature.</p>After.</caption>"
        "<long-desc>Daily records.</long-desc>"
        '<permissions><license-p>Under <ext-link href="/terms">these terms</ext-link>.</license-p></permissions>'
        "</supplementary-material>"
    )
    article = article_from_payload(original.to_dict())
    section = next(s for s in article.sections if s.kind == "supplementary")
    (obj,) = article.object_registry.objects.values()
    assert article.assets[0].caption.splitlines() == [
        "Prefix.",
        "Temperature.",
        "After.",
    ]
    link, credit, first, item, after, description, license = section.segments
    if damage == "swap":
        section.segments = link, description, first, item, after, credit, license
        assert ("G4", "section_owner_mismatch") in _issues(content, article)
    elif damage == "caption":
        obj.rich_caption = credit, *obj.rich_caption[1:]
        assert any(gate == "G2" for gate, _ in _issues(content, article))
    else:
        section.segments = tuple(
            n
            for n in section.segments
            if n is not (credit if damage == "credit" else license)
        )
        assert ("G2", "block_missing") in _issues(content, article)


@pytest.mark.parametrize(
    "field", ["raw_identifier", "canonical_doi", "rendered_target", "label", "segments"]
)
def test_codec_does_not_regenerate_missing_reference_evidence(field):
    from paper_fetch.models.codec import article_from_payload

    _, article = _source(
        "<p>Result.</p>",
        back="""<back><ref-list><ref id="r"><label>7</label>
        <mixed-citation>Field study. <pub-id pub-id-type="doi">10.1234/raw</pub-id></mixed-citation>
        </ref></ref-list></back>""",
    )
    record = article.to_dict()
    assert article_from_payload(record).references == article.references
    del record["references"][0][field]
    with pytest.raises(ValueError, match="Missing source reference fields"):
        article_from_payload(record)


@pytest.mark.parametrize(
    "field", ["include_refs", "asset_profile", "max_tokens", "markdown"]
)
def test_codec_compares_saved_markdown_and_requires_whole_request(field):
    from paper_fetch.models.codec import envelope_from_payload
    from paper_fetch.models.schema import RenderOptions
    from paper_fetch.workflow.rendering import build_fetch_envelope

    _, article = _source("<p>Original body.</p>")
    env = build_fetch_envelope(
        article,
        modes={"article", "markdown"},
        render=RenderOptions(
            include_refs="all", asset_profile="none", max_tokens="full_text"
        ),
    )
    record = env.to_dict()
    restored = envelope_from_payload(record)
    assert restored.article.diagnostics == article.diagnostics
    assert restored.to_dict() == record
    assert restored._render_map == env._render_map
    if field == "markdown":
        record["markdown"] = record["markdown"].replace(
            "Original body.", "Changed body."
        )
    else:
        del record["diagnostics"]["render_options"][field]
    with pytest.raises(ValueError, match="Missing render options|Saved Markdown"):
        envelope_from_payload(record)


@pytest.mark.parametrize("change", ["resource", "sibling", "descendant"])
def test_identical_paragraph_text_cannot_borrow_a_different_origin(change):
    content, article = _source(SAME)
    section = article.sections[0]
    first, second, end = section.segments
    (item,) = first.content
    if change == "resource":
        source = replace(item.source, resource_id="missing.html")
    elif change == "sibling":
        source = second.content[0].source
    else:
        source = replace(item.source, node_path=item.source.node_path + "/span[2]")
    section.segments = (
        replace(first, content=(replace(item, source=source),)),
        second,
        end,
    )
    assert section.text.count("A.") == 2
    code = "inline_source_mismatch" if change == "sibling" else "block_added"
    assert ("G2", code) in _issues(content, article)


def test_copernicus_split_requires_matching_endpoints_and_header():
    from xml.etree import ElementTree as ET

    from bs4 import BeautifulSoup

    from tests.support.verification.source_coverage import _continued_tables

    page = BeautifulSoup(
        """<div class="table-wrap splitted" id="a">
    <div class="caption"><p id="start">Table 2</p></div>
    <div class="table-wrap-foot"><p id="end">Note.</p></div></div>""",
        "html.parser",
    )
    header = "<thead><row><entry>Time</entry></row></thead>"
    xml = ET.fromstring(f"""<sec><table-wrap id="a"><caption><p id="start">Data</p></caption>{header}</table-wrap>
    <instruction xmlns="urn:paper-fetch:xml"/>
    <table-wrap id="b"><caption><p>Continued.</p></caption>{header}
    <table-wrap-foot><p id="end">Note.</p></table-wrap-foot></table-wrap></sec>""")
    assert _continued_tables(xml, page) == {"b"}
    xml[-1].find(".//entry").text = "Height"
    assert not _continued_tables(xml, page)
    xml[-1].find(".//entry").text = "Time"
    page.find(id="end")["id"] = "different"
    assert not _continued_tables(xml, page)


@pytest.mark.parametrize("text", ["", "Article paragraph", "<img src='graph.png'>"])
def test_oup_empty_widget_paragraph(text):
    from types import SimpleNamespace

    from bs4 import BeautifulSoup

    from paper_fetch.extraction.source_ledger import Resource
    from tests.support.verification.deep_scope import check_template
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.fidelity_templates import Template

    root = BeautifulSoup(
        f'<div class="widget-items"><p class="chapter-para">{text}</p></div>',
        "html.parser",
    )
    checks = Checks()
    article = SimpleNamespace(object_registry=None, sections=[], references=[])
    check_template(
        checks,
        Resource("primary", "html", b""),
        root,
        {"/p": root.p},
        article,
        Template(
            "oxfordacademic",
            "browser_html",
            "silverchair-oup",
            "primary",
            "p.chapter-para",
        ),
    )
    assert [i.code for i in checks.issues] == (["source_unclaimed"] if text else [])

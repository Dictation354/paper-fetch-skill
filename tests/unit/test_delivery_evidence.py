"""Delivery controls using the raw source, never inferred from a rendered range."""

import json
from dataclasses import replace
from hashlib import sha256
from types import SimpleNamespace

import pytest

from paper_fetch.delivery.archive_reader import asset_checks
from paper_fetch.models.objects import Representation
from paper_fetch.models.render_map import RenderDecision
from paper_fetch.models.schema import TRUNCATION_WARNING, Section
from paper_fetch.models.segments import (
    CodeBlock,
    Link,
    ListBlock,
    MathInline,
    ObjectEmbed,
    Paragraph,
    Text,
)
from paper_fetch.quality.media import verified_media
from paper_fetch.source_snapshot import sanitized_source
from paper_fetch.workflow.acceptance.delivery_fidelity import (
    EvidenceBinding,
    _check_inventory,
    check_history,
    check_reassessment,
    eligible_fidelity,
)
from paper_fetch.workflow.acceptance.delivery_fidelity import (
    check_delivery as check_publication,
)
from paper_fetch.workflow.acceptance.delivery_fidelity import (
    check_export as check_published_export,
)
from paper_fetch.workflow.acceptance.fidelity import Checks as PublicationChecks
from paper_fetch.workflow.acceptance.fidelity import Fidelity
from tests.support.delivery_evidence import (
    CODE,
    DOCUMENT,
    EXTERNAL,
    FIRST_TABLE,
    HEADER,
    REFERENCE,
    SECOND_TABLE,
    SICI,
    SOURCE,
    article,
    byte_range,
    encoded,
    material_delivery,
    paper_request,
    table_delivery,
)
from tests.support.verification.delivery_fidelity import check_delivery, check_export
from tests.support.verification.fidelity import Checks
from tests.support.verification.markdown_evidence import MarkdownEvidence
from tests.support.wiley_page_assets import png_bytes


def test_f17_sici_suffix_and_scientific_markup_survive_script_filter():
    article = f"<article><p>{SICI}</p><math><mi>x</mi></math></article>".encode()
    assert sanitized_source(b"<script>state()</script>" + article, "html") == article


def test_f17_unbounded_bearer_is_rejected_without_echoing_the_value():
    value = "fake-session-for-test"
    with pytest.raises(ValueError) as exc:
        sanitized_source(f"<article>Bearer {value}</article>".encode(), "html")
    assert value not in str(exc.value)


def _inventory(root, request, files):
    checks = PublicationChecks()
    _check_inventory(checks, request, json.loads(files["objects.json"]), root)
    return checks


def _check(root, request, files):
    checks = Checks()
    check_delivery(
        checks,
        request=request,
        artifacts=files,
        root=root,
        destination=root,
    )
    return checks


def test_code_colour_keeps_blank_lines_and_literal_code_out_of_delivery_links():
    from bs4 import BeautifulSoup

    from paper_fetch.extraction.rich_text import read_blocks
    from tests.support.verification.markdown_evidence import check_block

    body = (
        "<pre><code>π\n```\n\n[foo](bar)\n"
        '  <span style="color:#FF0000">x &lt; y</span></code></pre>'
    )
    contents = (body + "\n\n[Note](ref)").encode()
    doc = MarkdownEvidence(contents)
    assert [contents[a:b].decode() for a, b in doc.blocks()] == [body, "[Note](ref)"]
    assert list(doc.links.values()) == ["ref"]
    source = BeautifulSoup(
        "<article><pre>π\n```\n\n[foo](bar)\n"
        '  <span data-paper-fetch-color="#FF0000">x &lt; y</span></pre></article>',
        "html.parser",
    )
    (program,) = read_blocks(source.article)
    checks = Checks()
    check_block(checks, program, body, target="body.md")
    assert not checks.issues
    for damaged in (
        body.replace("#FF0000", "#00FF00"),
        body.replace("  <span", "<span").replace(">x ", ">  x "),
        body.replace("\n\n", "\n"),
    ):
        checks = Checks()
        check_block(checks, program, damaged, target="body.md")
        assert "artifact_semantics_mismatch" in checks.codes("G5")


def test_f12_occurrences_are_enumerated_without_counting_code_or_foreign_fragments(
    tmp_path,
):
    request, files = table_delivery()
    result = _check(tmp_path, request, files)
    assert not result.issues
    assert result.checked["G4"] and result.checked["G5"]
    # Leave an actual reference unbound in both the source model and index.
    # Merely walking self-reported ranges would let this pass.
    index = json.loads(files["objects.json"])
    index["objects"][0]["occurrences"].pop(0)
    files["objects.json"] = encoded(index)
    section = request.envelope.article.sections[0]
    para = section.segments[0]
    parts = list(para.content)
    parts[1] = replace(parts[1], target_object_id=None)
    section.segments = (replace(para, content=tuple(parts)), *section.segments[1:])
    result = _check(tmp_path, request, files)
    assert "occurrence_invalid" in result.codes("G5")
    assert "reference_target_mismatch" in result.codes("G4")


def test_f12_observed_blocks_and_links_are_independent_of_the_index():
    url = "https://example.test/a(b)/%CE%B2.png"
    table = '<table><tr><td>10\n\n20</td><td><img src="a&amp;b.png"></td></tr></table>'
    blocks = (
        "## Results",
        r"\<table>literal\</table> and \[text](#t1)",
        f"χ ![Figure 1]({url})",
        FIRST_TABLE,
        table,
        CODE,
    )
    body = ("\n\n".join(blocks) + "\n").encode()
    doc = MarkdownEvidence(body)
    assert [body[a:b].decode() for a, b in doc.blocks()] == list(blocks)
    assert [body[a:b].decode() for a, b in doc.tables] == [FIRST_TABLE, table]
    assert set(doc.images.values()) == {url, "a&b.png"}
    assert not doc.links and doc.headings == ["## Results"]


@pytest.mark.parametrize(
    "fault",
    [
        "no_table",
        "reference_as_definition",
        "other_table",
        "dangling_section",
        "status",
        "split_utf8",
        "wrong_column",
        "wrong_line",
        "forged_part",
        "extra_occurrence",
        "external_reference",
        "code_reference",
        "partial_table",
        "reordered_occurrences",
    ],
)
def test_f12_frozen_index_corruption(tmp_path, fault):
    request, files = table_delivery()
    index = json.loads(files["objects.json"])
    first, second = index["objects"]
    ref, caption, table = first["occurrences"]
    match fault:
        case "no_table":
            first["occurrences"].remove(table)
        case "reference_as_definition":
            ref.update(role="definition")
        case "other_table":
            table.update(byte_range(DOCUMENT.split(SECOND_TABLE)[0], SECOND_TABLE))
        case "dangling_section":
            table.update(section_id="s2")
        case "status":
            first["parts"][0].update(
                status="unresolved", reasons=["table_column_mapping_unresolved"]
            )
        case "split_utf8":
            ref["start_byte"] += 2
        case "wrong_column":
            ref["column"] += 1
        case "wrong_line":
            table["end_line"] -= 1
        case "forged_part":
            table.update(part_id="other")
        case "extra_occurrence":
            first["occurrences"].append(caption)
        case "external_reference":
            before = DOCUMENT.split(EXTERNAL)[0]
            ref.update(
                byte_range(before, EXTERNAL), column=len(before.rpartition("\n")[2]) + 1
            )
        case "code_reference":
            ref.update(
                byte_range(DOCUMENT.rsplit(REFERENCE, 1)[0], REFERENCE), column=1
            )
        case "partial_table":
            table["end_byte"] -= 1
        case "reordered_occurrences":
            first["occurrences"].reverse()
    files["objects.json"] = encoded(index)
    if fault == "status":
        checks = _inventory(tmp_path, request, files)
        assert "table_column_mapping_unresolved" in checks.codes("relations")
        assert "artifact_semantics_mismatch" in checks.codes("delivery")
        return
    checks = _check(tmp_path, request, files)
    assert checks.codes("G5") and not checks.missing
    if fault == "no_table":
        assert "table_body_missing" in checks.codes("G3")


@pytest.mark.parametrize(
    "mutation,gate,code",
    [
        ("binary_required", "objects", "representation_missing"),
        ("deselected", "objects", "representation_missing"),
        ("binding", "delivery", "artifact_semantics_mismatch"),
        ("preview", "delivery", "artifact_semantics_mismatch"),
        ("suspect", "delivery", "artifact_semantics_mismatch"),
        ("alias", "relations", "reference_target_mismatch"),
    ],
)
def test_f09_f12_frozen_representation_cannot_change_binding(
    tmp_path, mutation, gate, code
):
    request, files = table_delivery()
    index = json.loads(files["objects.json"])
    first = index["objects"][0]
    if mutation == "alias":
        first["reference_targets"] = ["t2"]
    else:
        changes = {
            "binary_required": {"binary_required": True},
            "deselected": {"selected": False},
            "binding": {"binding_status": "verified"},
            "preview": {"preview_accepted": True},
            "suspect": {"suspected_reasons": ["duplicate_sha256"]},
        }
        first["representations"][0].update(changes[mutation])
    files["objects.json"] = encoded(index)
    assert code in _inventory(tmp_path, request, files).codes(gate)


def test_f12_structured_table_does_not_claim_viewer_as_rendered(tmp_path):
    request, files = table_delivery()
    locator = {"url": "https://example.test/viewer/1"}
    request.envelope.article.object_registry.objects["t1"].representations.append(
        Representation(
            "v1", "viewer_entry", locator, "not_applicable", None, "no_binary_required"
        )
    )
    index = json.loads(files["objects.json"])
    reps = index["objects"][0]["representations"]
    reps.append(
        dict(
            reps[0],
            representation_id="v1",
            role="viewer_entry",
            source_locator=locator,
            part_id=None,
            visibility="omitted_by_request",
        )
    )
    files["objects.json"] = encoded(index)
    assert not _check(tmp_path, request, files).issues
    reps[-1]["visibility"] = "fully_rendered"
    files["objects.json"] = encoded(index)
    assert "projection_mismatch" in _check(tmp_path, request, files).codes("G6")


def test_f12_code_example_cannot_supply_a_missing_caption(tmp_path):
    request, files = table_delivery(example=True)
    label = "**Table 1**"
    before = DOCUMENT.split(label, 1)[0]
    index = json.loads(files["objects.json"])
    assert not _check(tmp_path, request, files).issues
    caption = index["objects"][0]["occurrences"][1]
    caption.update(byte_range(before + "`", label), column=2)
    files["objects.json"] = encoded(index)
    assert _check(tmp_path, request, files).codes("G5") == ("occurrence_invalid",)


@pytest.mark.parametrize(
    "key",
    [
        "parent_id",
        "continuation_of",
        "content_ranges",
        "subtree_ranges",
        "total_bytes",
        "total_lines",
    ],
)
def test_f12_f13_scope_and_subtree_totals_cannot_be_forged(tmp_path, key):
    request, files = table_delivery()
    index = json.loads(files["sections.json"])
    if key.startswith("total"):
        index[key] -= 1
    elif key.endswith("ranges"):
        index["sections"][0][key][0]["start_line"] += 1
    else:
        index["sections"][0][key] = "omitted"
    files["sections.json"] = encoded(index)
    assert "occurrence_invalid" in _check(tmp_path, request, files).codes("G5")


def test_f12_actual_scientific_content_is_checked_even_with_valid_offsets(tmp_path):
    request, files = table_delivery()
    files["body.md"] = files["body.md"].replace("β".encode(), "γ".encode(), 1)
    checks = _check(tmp_path, request, files)
    assert checks.codes("G2")
    assert "artifact_semantics_mismatch" in checks.codes("G5")


def test_corrupt_input_is_a_missing_check_and_diagnostics_do_not_echo_text(tmp_path):
    request, files = table_delivery()
    files["body.md"] = b"secret-placeholder\xff"
    checks = _check(tmp_path, request, files)
    assert checks.missing["G5"] and "secret" not in str(checks)


@pytest.mark.parametrize(
    ("whole", "segment"),
    [
        (FIRST_TABLE, ObjectEmbed(SOURCE, "t0", "table_body", "p1")),
        (
            "$$\na_{i}^2 + b^2\n$$",
            Paragraph(SOURCE, (MathInline(SOURCE, "a_{i}^2 + b^2", display=True),)),
        ),
        (
            "[token](https://example.test/a(b))",
            Paragraph(
                SOURCE,
                (Link(SOURCE, "https://example.test/a(b)", (Text(SOURCE, "token"),)),),
            ),
        ),
        (
            "- Alpha\n- Beta",
            ListBlock(
                SOURCE,
                False,
                tuple(
                    (Paragraph(SOURCE, (Text(SOURCE, word),)),)
                    for word in ("Alpha", "Beta")
                ),
            ),
        ),
        (
            "```python\nfor x in y:\n    f(x)\n```",
            CodeBlock(SOURCE, "for x in y:\n    f(x)", "python"),
        ),
    ],
)
def test_f13_atomic_budget_cannot_hide_truncation_or_lost_content(
    tmp_path, whole, segment
):
    request, files = table_delivery()
    article = request.envelope.article
    # The parent is omitted. The first surviving continuation owns itself.
    kept = article.sections[0]
    kept.continuation_of = kept.source_scope_id = "parent"
    kept.parent_id = "parent"
    long = "x" * 494
    parent = Section(
        "Introduction",
        2,
        "body",
        section_id="parent",
        segments=(Paragraph(SOURCE, (Text(SOURCE, long),)), segment),
    )
    article.sections.insert(0, parent)
    decisions = request.decisions()
    assert len("## Introduction\n\n" + long) == 511
    decisions[1:1] = [
        RenderDecision("parent", "parent/0", 128, False, "omitted_by_budget", long),
        RenderDecision(
            "parent",
            "parent/1",
            (len(whole) + 4) // 4,
            False,
            "omitted_by_budget",
            whole,
        ),
    ]
    if isinstance(segment, ObjectEmbed):
        registry = article.object_registry
        orig = registry.objects["t1"]
        registry.objects["t0"] = replace(
            orig,
            object_id="t0",
            source_anchor="#t0",
            section_id="parent",
            representations=[replace(orig.representations[0], representation_id="r0")],
        )
        objects = json.loads(files["objects.json"])
        missing = json.loads(files["objects.json"])["objects"][0]
        missing.update(
            object_id="t0",
            source_anchor="#t0",
            section_id="parent",
            visibility="omitted_by_budget",
            occurrences=[],
        )
        missing["parts"][0]["visibility"] = "omitted_by_budget"
        missing["representations"][0].update(
            visibility="omitted_by_budget", representation_id="r0"
        )
        objects["objects"].append(missing)
        files["objects.json"] = encoded(objects)
    sections = json.loads(files["sections.json"])
    row = sections["sections"][1]
    row["source_scope_id"] = "parent"
    files["sections.json"] = encoded(sections)
    request = replace(request, render=replace(request.render, max_tokens=109))
    article.quality.warnings.append(TRUNCATION_WARNING)
    assert not _check(tmp_path, request, files).issues
    hidden = replace(request, render=replace(request.render, max_tokens=500))
    assert "projection_mismatch" in _check(tmp_path, hidden, files).codes("G6")
    article.quality.warnings.remove(TRUNCATION_WARNING)
    assert "projection_mismatch" in _check(tmp_path, request, files).codes("G6")
    article.quality.warnings.append(TRUNCATION_WARNING)
    partial = DOCUMENT + "\n" + whole[: len(whole) // 2]
    before = partial.split("## Results")[0]
    interval = byte_range(before, partial[len(before) :])
    row.update(interval, content_ranges=[interval], subtree_ranges=[interval])
    row.update({f"subtree_{k}": v for k, v in interval.items()})
    sections.update(total_lines=interval["end_line"], total_bytes=interval["end_byte"])
    files["sections.json"] = encoded(sections)
    files["body.md"] = partial.encode()
    assert "artifact_semantics_mismatch" in _check(tmp_path, request, files).codes("G5")


@pytest.mark.parametrize("output_format", ["json", "markdown", "both"])
def test_f12_primary_exports_use_their_own_projection(tmp_path, output_format):
    source = article()
    md = HEADER + "\n\n## Results\n\nTest\n"
    decisions = [
        RenderDecision("header", "article", 45, True, "selected", HEADER),
        RenderDecision("s", "s/0", 4, True, "selected", "Test"),
    ]
    request = paper_request(source, decisions, md)
    payload = source.to_dict()
    valid, defect = {
        "markdown": (md.encode(), DOCUMENT.encode()),
        "json": (encoded(payload), encoded({**payload, "route_kind": "html"})),
        "both": (
            encoded(dict(article=payload, markdown=md)),
            encoded(dict(article=payload, markdown=md.replace("Test", "Other"))),
        ),
    }[output_format]
    for raw in (valid, defect):
        result = PublicationChecks()
        check_published_export(
            result,
            request=request,
            payload=raw,
            target_path=tmp_path / "explicit.md",
            target="export",
            output_format=output_format,
        )
        assert bool(result.codes("delivery")) == (raw == defect)
        if output_format != "json":
            visible = Checks()
            check_export(
                visible,
                request=request,
                payload=raw,
                target="export",
                output_format=output_format,
            )
            assert bool(visible.codes("G5")) == (raw == defect)


def test_f12_relative_export_links_require_their_own_destination(tmp_path):
    from paper_fetch.models.objects import (
        MediaFile,
        ObjectRegistry,
        PaperObject,
        Representation,
    )

    source = article()
    section = source.sections[0]
    section.segments = (ObjectEmbed(SOURCE, "plot", "figure"),)
    registry = ObjectRegistry(
        source.doi, "plos", "https://example.test/paper", "xml", True
    )
    registry.objects["plot"] = PaperObject(
        "plot",
        "figure",
        "body",
        "#fig",
        0,
        "Plot β",
        None,
        None,
        False,
        representations=[
            Representation(
                "r1", "image", {}, "verified", "full", "available", media_id="m"
            )
        ],
    )
    registry.media_files["m"] = MediaFile(
        "m",
        str(tmp_path / "img/plot.png"),
        "archive",
        None,
        None,
        "image/png",
        None,
        None,
        "verified",
    )
    source.bind_registry(registry)
    md = HEADER + "\n\n## Results\n\n![Plot β](../../img/plot.png)\n"
    request = paper_request(
        source,
        [RenderDecision("s", "s/0", 11, True, "selected", "![Plot β](img/plot.png)")],
        md,
    )
    for export, valid in (
        (tmp_path / "runs/x/body.md", True),
        (tmp_path / "explicit.md", False),
    ):
        checks = Checks()
        check_export(
            checks,
            request=request,
            payload=md.encode(),
            output_format="markdown",
            target="export",
            target_path=export,
        )
        assert bool(checks.codes("G5")) is not valid


@pytest.mark.parametrize("status", ["complete", "peer_review_only", "empty"])
def test_f14_index_and_verified_empty_sets_do_not_require_downloads(tmp_path, status):
    request, files = material_delivery(tmp_path, operation="index", status=status)
    assert not _check(tmp_path, request, files).issues
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("paper", [False, True])
@pytest.mark.parametrize(
    "fault",
    [
        "absent",
        "empty",
        "modified",
        "wrong_type",
        "wrong_binding",
        "rejected_binding",
        "digest",
        "length",
        "outside",
        "no_binary",
        "wrong_acquisition",
        "forged_media_id",
        "out_of_scope",
        "unsafe_path",
    ],
)
def test_f10_f14_files_checked_individually_in_both_request_modes(
    tmp_path, paper, fault
):
    tmp_path = tmp_path / "archive"
    tmp_path.mkdir()
    request, files = material_delivery(tmp_path)
    index = json.loads(files["objects.json"])
    if paper:
        main, reading = table_delivery()
        body = json.loads(reading["objects.json"])
        main.envelope.supplementary = request.envelope.supplementary
        request = replace(
            main,
            operation=request.operation,
            render=replace(main.render, asset_profile="all"),
        )
        index["objects"] = body["objects"] + index["objects"]
        index["inventory_scope"] = "paper"
        index["metadata"] = body["metadata"]
        files.update(reading)
        files["objects.json"] = encoded(index)
    assert not _inventory(tmp_path, request, files).issues
    path = tmp_path / "m0.csv"
    match fault:
        case "absent":
            path.unlink()
        case "empty":
            path.write_bytes(b"")
        case "modified":
            path.write_bytes(b"x,y\n1,2\n")
        case "wrong_type":
            path.write_bytes(b"<html>Access denied</html>")
            assert verified_media(tmp_path, {"path": path.name}) is None
        case "wrong_binding":
            first, second = [
                obj["representations"][0] for obj in index["objects"][-4:-2]
            ]
            first["media_id"], second["media_id"] = (
                second["media_id"],
                first["media_id"],
            )
        case "rejected_binding":
            index["objects"][-4]["representations"][0]["binding_status"] = "rejected"
        case "digest":
            index["media_files"][0]["sha256"] = "a" * 64
        case "length":
            index["media_files"][0]["byte_count"] = 1
        case "outside":
            index["media_files"][0]["path"] = "../m0.csv"
            path.rename(tmp_path.parent / "m0.csv")
        case "no_binary":
            rep = index["objects"][-4]["representations"][0]
            rep.update(
                media_id=None,
                binary_required=False,
                acquisition_status="no_binary_required",
            )
            index["objects"][-4]["supplementary"]["status"] = "no_binary_required"
        case "wrong_acquisition":
            index["objects"][-4]["representations"][0]["acquisition_status"] = (
                "not_requested"
            )
        case "forged_media_id":
            index["objects"][-4]["representations"][0]["media_id"] = "other"
            index["media_files"][0]["media_id"] = "other"
        case "out_of_scope":
            index["media_files"][0]["scope"] = "external"
        case "unsafe_path":
            path.unlink()
            path.symlink_to(tmp_path / "m1.csv")
    files["objects.json"] = encoded(index)
    checks = _inventory(tmp_path, request, files)
    assert "media_evidence_missing" in checks.codes("delivery")
    assert "supplementary_not_archived" in checks.codes("projection")


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("name", "Another data set", "artifact_semantics_mismatch"),
        ("object_id", "data-2", "artifact_semantics_mismatch"),
        ("source_url_sha256", "0" * 64, "artifact_semantics_mismatch"),
        ("path", "m1.csv", "media_evidence_missing"),
        ("size", 42, "media_evidence_missing"),
        ("sha256", "0" * 64, "media_evidence_missing"),
        ("scope", "external", "media_evidence_missing"),
        ("status", "not_archived", "media_evidence_missing"),
    ],
)
def test_f14_supplementary_claim_must_match_the_source_and_file(
    tmp_path, field, value, code
):
    request, files = material_delivery(tmp_path)
    index = json.loads(files["objects.json"])
    index["objects"][0]["supplementary"][field] = value
    files["objects.json"] = encoded(index)
    checks = _inventory(tmp_path, request, files)
    assert code in checks.codes("delivery")
    assert "projection_mismatch" in checks.codes("projection")


def test_f10_f12_shared_file_and_supplementary_ranges(tmp_path):
    request, files = material_delivery(tmp_path, shared=True)
    index = json.loads(files["objects.json"])
    assert len(index["media_files"]) == 1 and len(index["objects"]) == 4
    assert not _check(tmp_path, request, files).issues
    index["objects"][0]["occurrences"][0]["end_byte"] += 1
    files["objects.json"] = encoded(index)
    assert "occurrence_invalid" in _check(tmp_path, request, files).codes("G5")


def test_f10_shared_file_readback_checks_every_logical_binding(tmp_path):
    request, files = material_delivery(tmp_path, shared=True)
    checks = _inventory(tmp_path, request, files)
    assert not checks.issues
    index = json.loads(files["objects.json"])
    (file,) = index["media_files"]
    proof = SimpleNamespace(kind="local_asset", size=file["byte_count"], **file)
    record = SimpleNamespace(
        output_artifacts=(proof,),
        acceptance=SimpleNamespace(
            fidelity=SimpleNamespace(delivery_issue_codes=checks.codes("delivery"))
        ),
    )
    assert asset_checks(tmp_path, record, inventory=index) == [
        {"path": str(tmp_path / file["path"]), "status": "verified"}
    ]
    first = index["objects"][0]["representations"][0]
    first["binding_status"] = "ambiguous"
    assert asset_checks(tmp_path, record, inventory=index)[0]["status"] == "unverified"
    first["binding_status"] = "verified"
    index["media_files"].append(dict(file))
    with pytest.raises(ValueError, match="media identity"):
        asset_checks(tmp_path, record, inventory=index)


def test_f14_f18_missing_source_data_cannot_be_reclassified_as_empty(tmp_path):
    request, files = material_delivery(tmp_path)
    empty, old = material_delivery(tmp_path, status="empty")
    assert not _inventory(tmp_path, empty, old).issues
    result = _inventory(tmp_path, request, old)
    assert "source_entry_missing" in result.codes("source")
    assert "object_missing" in result.codes("objects")
    assert "media_evidence_missing" in result.codes("delivery")
    assert "discovery_incomplete" in result.codes("projection")
    request.envelope.supplementary.discovery_complete = False
    assert "discovery_incomplete" in _inventory(tmp_path, request, files).codes(
        "projection"
    )
    request.envelope.supplementary.discovery_complete = True
    index = json.loads(files["objects.json"])
    index["supplementary"].update(discovery_complete=False, discovered=1)
    files["objects.json"] = encoded(index)
    assert "discovery_incomplete" in _inventory(tmp_path, request, files).codes(
        "projection"
    )


def test_f10_physical_media_requires_archive_scope_and_real_type(tmp_path):
    path = tmp_path / "panel.png"
    path.write_bytes(png_bytes())
    for name in (str(path), path.name):
        assert verified_media(tmp_path, {"path": name, "real_mime": "image/png"})
    for fault in (
        {"real_mime": "image/jpeg"},
        {"scope": "external"},
        {"binding_status": "ambiguous"},
        {"byte_count": 123},
        {"sha256": "bad"},
        {"url": "https://example.test/blank.gif"},
        {"path": "../panel.png"},
    ):
        assert not verified_media(tmp_path, {"path": path.name, **fault})
    path.write_bytes(png_bytes(1, 1))
    assert not verified_media(tmp_path, {"path": path.name})
    path.write_bytes(b"%PDF-1.6\n")
    assert not verified_media(tmp_path, {"path": path.name})


def test_ancillary_notebook_requires_header_and_notebook_expression(tmp_path):
    path = tmp_path / "analysis.nb"
    mime = "application/vnd.wolfram.mathematica"
    header = f"(* Content-type: {mime} *)\n".encode()
    expression = b"Notebook[{}]"
    for fragment in (header, expression, b"<html>access denied</html>"):
        path.write_bytes(fragment)
        assert not verified_media(tmp_path, {"path": path.name})
    path.write_bytes(header + expression)
    assert verified_media(tmp_path, {"path": path.name, "real_mime": mime})


@pytest.mark.parametrize(
    "field",
    [
        "article_id",
        "provider",
        "route",
        "source_digest",
        "request_digest",
        "artifact_digest",
        "report_digest",
        "revision",
        "scope",
        "missing",
    ],
)
def test_f16_source_request_and_frozen_output_binding(field):
    evidence = EvidenceBinding(
        "doi:10.1234/source",
        "source1",
        "test",
        "xml",
        53,
        "full-request",
        "saved-files",
        "report",
    )
    checks = PublicationChecks()
    check_history(checks, expected=evidence, actual=evidence)
    assert not checks.issues
    values = {"route": "html", "revision": 52, "scope": "supplementary"}
    actual = (
        None
        if field == "missing"
        else replace(evidence, **{field: values.get(field, "other")})
    )
    check_history(checks, expected=evidence, actual=actual)
    assert checks.codes("projection") == ("fidelity_evidence_incompatible",)
    assert bool(checks.codes("delivery")) == (field == "artifact_digest")


def test_f15_f16_reuse_requires_verified_matching_scope():
    full = Fidelity(
        scope="fulltext",
        status="passed",
        source_issue_codes=(),
        delivery_issue_codes=(),
        issue_codes=(),
        snapshot_status="not_requested",
    )
    assert eligible_fidelity(full, scope="fulltext")
    assert not eligible_fidelity(None, scope="fulltext")
    supplementary = full.model_copy(update={"scope": "supplementary"})
    assert eligible_fidelity(supplementary, scope="supplementary")
    assert not eligible_fidelity(supplementary, scope="fulltext")
    for origin, code, mutable in (
        ("source", "table_column_mapping_unresolved", False),
        ("source", "media_evidence_missing", False),
        ("delivery", "occurrence_invalid", False),
        ("delivery", "projection_mismatch", False),
        ("delivery", "media_evidence_missing", True),
        ("delivery", "supplementary_not_archived", True),
    ):
        old = Fidelity.model_validate(
            {
                **full.model_dump(),
                "status": "degraded",
                f"{origin}_issue_codes": (code,),
                "issue_codes": (code,),
            }
        )
        assert not eligible_fidelity(old, scope="fulltext")
        checks = PublicationChecks()
        check_reassessment(checks, old=old, current=old)
        assert not checks.issues
        check_reassessment(checks, old=old, current=full)
        assert bool(checks.codes("projection")) == (not mutable)


@pytest.mark.parametrize(
    "status", ["replayable", "partial", "unavailable", "not_requested"]
)
def test_f17_snapshot_request_is_independent_of_body_verification(tmp_path, status):
    request, files = table_delivery()
    request = replace(request, snapshot_requested=status != "not_requested")
    cursors = request.envelope._render_map
    cursors.request = request.render
    cursors.frozen_decisions = tuple(cursors.decisions)
    cursors.body_digest = sha256(request.envelope.markdown.encode()).digest()
    positions = {
        o["object_id"]: o["occurrences"]
        for o in json.loads(files["objects.json"])["objects"]
    }
    checks = PublicationChecks(positions=positions)
    check_publication(
        checks,
        request=request,
        artifacts=files,
        root=tmp_path,
        destination=tmp_path,
        snapshot_status=status,
    )
    assert checks.delivery_verified and not checks.codes("delivery")
    assert checks.codes("projection") == (
        ("requested_snapshot_unavailable",)
        if status in {"unavailable", "partial"}
        else ()
    )


@pytest.mark.parametrize("operation", ["download", "index"])
def test_independent_structure_is_delivered_without_a_binary_or_body_md(
    tmp_path, operation
):
    from dataclasses import asdict

    from paper_fetch.models.objects import PaperObject, Representation
    from tests.support.table_evidence import simple_part

    request, files = material_delivery(tmp_path, operation=operation, status="empty")
    result = request.envelope.supplementary
    url = "https://example.test/view/table-3"
    result.assets = [
        dict(heading="Table 3", kind="table", object_id="t3", source_order=0, url=url)
    ]
    result.discovery_status = "complete"
    part = simple_part("/table[1]", ("Group", "Count"), ("Control", "23"))
    rep = Representation(
        "t3a",
        "structured_markdown",
        {},
        "not_applicable",
        None,
        "no_binary_required",
        part_id=part.part_id,
    )
    obj = PaperObject(
        "t3",
        "table",
        "supplementary",
        "#t3",
        0,
        "Table 3",
        None,
        None,
        False,
        parts=(part,),
        representations=[rep],
    )
    result.object_registry.objects["t3"] = obj
    status = "fully_rendered" if operation == "download" else "omitted_by_request"
    facts = dict(
        part_id=part.part_id,
        source=asdict(part.source),
        format="pipe_markdown",
        status="exact",
        reasons=[],
        rows=2,
        columns=2,
        visibility=status,
    )
    line = f"- [Table 3](<{url}>)\n"
    if operation == "download":
        facts["payload"] = asdict(part)
    public_fields = asdict(obj)
    for private in ("rich_title", "rich_caption", "notes"):
        assert not public_fields.pop(private)
    index = dict(
        schema_version=2,
        provider="plos",
        route_kind="xml",
        source_url="https://example.test/paper",
        discovery_complete=True,
        asset_profile="all" if operation == "download" else "none",
        doi="10.1000/plot",
        inventory_scope="supplementary",
        metadata={},
        supplementary=dict(
            discovery_status="complete",
            operation=operation,
            discovery_complete=True,
            discovered=1,
            identity_verified=True,
        ),
        media_files=[],
        objects=[
            {
                **public_fields,
                "parts": [facts],
                "visibility": "fully_rendered",
                "representations": [{**asdict(rep), "visibility": status}],
                "supplementary": dict(
                    source_order=0,
                    object_id="t3",
                    name="Table 3",
                    source_url_sha256=sha256(url.encode()).hexdigest(),
                    status="no_binary_required"
                    if operation == "download"
                    else "not_archived",
                ),
                "occurrences": [
                    dict(
                        artifact="supplementary.md",
                        role="definition",
                        **byte_range("", line),
                    )
                ],
            }
        ],
    )
    files = {"objects.json": encoded(index), "supplementary.md": line.encode()}
    assert not _inventory(tmp_path, request, files).issues
    if operation == "download":
        files["objects.json"] = encoded(index).replace(b'"23"', b'"32"')
        assert "artifact_semantics_mismatch" in _inventory(
            tmp_path, request, files
        ).codes("delivery")
        del facts["payload"]
        files["objects.json"] = encoded(index)
        assert "supplementary_not_archived" in _inventory(
            tmp_path, request, files
        ).codes("projection")
    else:
        facts["payload"] = asdict(part)
        files["objects.json"] = encoded(index)
        assert "projection_mismatch" in _inventory(tmp_path, request, files).codes(
            "projection"
        )


def test_archived_response_with_generic_suffix_requires_matching_bytes(tmp_path):
    path = tmp_path / "figure-response.bin"
    proof = {"path": path.name, "content_type": "image/png", "kind": "figure"}
    path.write_bytes(png_bytes())
    assert verified_media(tmp_path, proof)
    assert not verified_media(tmp_path, {**proof, "content_type": "image/gif"})
    for invalid in (b"unrecognized", b"%PDF-1.6\n", b"<html>denied</html>"):
        path.write_bytes(invalid)
        assert not verified_media(tmp_path, proof)


@pytest.mark.parametrize(
    "field, forged",
    [
        ("provider", "unrelated"),
        ("source_url", "https://other.example/paper"),
        ("route_kind", "html"),
        ("discovery_complete", False),
        ("schema_version", 1),
        ("asset_profile", "all"),
        ("caption_bound", True),
        ("metadata", {"title": "Different article"}),
        ("origins", [{"role": "definition"}]),
        ("table_body_status", "missing"),
    ],
)
def test_f16_frozen_inventory_cannot_change_route_or_source_identity(
    tmp_path, field, forged
):
    request, files = table_delivery()
    index = json.loads(files["objects.json"])
    record = index if field in index else index["objects"][0]
    assert field in record and record[field] != forged
    record[field] = forged
    files["objects.json"] = encoded(index)
    result = _inventory(tmp_path, request, files)
    if field == "asset_profile":
        assert "projection_mismatch" in result.codes("projection")
    else:
        assert "artifact_semantics_mismatch" in result.codes("delivery")
    if field == "route_kind":
        assert "fidelity_evidence_incompatible" in result.codes("projection")


def test_f16_download_requirement_is_independent_of_the_saved_object_flag(tmp_path):
    request, files = material_delivery(tmp_path)
    source = request.envelope.supplementary.object_registry.objects["data-1"]
    source.representations[0].binary_required = False
    index = json.loads(files["objects.json"])
    index["objects"][0]["representations"][0]["binary_required"] = False
    files["objects.json"] = encoded(index)
    assert "projection_mismatch" in _inventory(tmp_path, request, files).codes(
        "projection"
    )


def test_embedded_svg_requires_same_source_node_and_scoped_vector_bytes(tmp_path):
    from base64 import b64encode

    from paper_fetch.extraction.html.assets.media import verify_image_record
    from paper_fetch.quality.assets import build_asset_quality_summary

    vector = b'<svg xmlns="http://www.w3.org/2000/svg" id="S4.F5.pic1"><path d="M0 0L2 2"/></svg>'
    path = tmp_path / "panel.svg"
    path.write_bytes(vector)
    page = "https://arxiv.org/html/2006.11239v2"
    doi = "10.48550/arxiv.2006.11239v2"

    def data(payload):
        return "data:image/svg+xml;base64," + b64encode(payload).decode()

    asset = dict(
        source_kind="arxiv_inline_svg",
        kind="figure",
        path=str(path),
        url=data(vector),
        source_url=page + "#S4.F5.pic1",
        image_id="S4.F5.pic1",
        content_type="image/svg+xml",
        download_tier="full_size",
    )
    verify_image_record(asset, doi)
    assert asset["binding_status"] == "verified"
    assert asset["download_tier"] == "full_size"
    assert verified_media(tmp_path, asset).sha256 == sha256(vector).hexdigest()
    for change in (
        dict(source_url=page + "#S4.F5.pic2"),
        dict(source_url=page.replace("v2", "v1") + "#S4.F5.pic1"),
        dict(url="https://example.org/image.svg"),
    ):
        substituted = dict(asset, **change)
        verify_image_record(substituted, doi)
        assert substituted["binding_status"] == "rejected"
        assert not verified_media(tmp_path, substituted)
    for payload in (
        vector.replace(b"pic1", b"pic2"),
        b'<!DOCTYPE svg [<!ENTITY name "not allowed">]>' + vector,
        vector.replace(b"L2 2", b"L3 3"),
    ):
        path.write_bytes(payload)
        # A recomputed file digest cannot establish the captured vector's identity.
        changed = dict(asset, sha256=sha256(payload).hexdigest())
        if b"L3 3" not in payload:
            changed["url"] = data(payload)
        assert not verified_media(tmp_path, changed)
        summary = build_asset_quality_summary(
            [changed], asset_profile="body", archive_enabled=True
        )
        assert "inline_svg_mismatch" in summary.diagnostics[0].suspected_reasons
    path.write_bytes(vector)
    link = tmp_path / "alternate.svg"
    link.symlink_to(path)
    assert not verified_media(tmp_path, dict(asset, path=str(link)))


def test_nature_redirect_does_not_bind_a_foreign_or_different_article_fragment():
    from tests.support.verification.delivery_fidelity import _references
    from tests.support.verification.markdown_evidence import MarkdownEvidence

    request, _ = table_delivery()
    landing = "https://www.nature.com/articles/paper"
    registry = replace(
        request.envelope.article.object_registry,
        source_url=landing,
        provider="springer",
        route_kind="html",
    )
    doc = MarkdownEvidence(
        (
            f"[Table]({landing}#t1) "
            f"[Historical edition]({landing}?edition=1#t1) "
            "[Other](https://www.nature.com/articles/other#t1) "
            "[Foreign](https://other.example/articles/paper#t1)"
        ).encode()
    )
    assert list(_references(doc, registry).values()) == ["t1"]
    for different in (
        landing + "?error=cookies_not_supported&code=abc",
        landing + "?edition=2",
        "https://other.example/articles/different",
    ):
        assert not _references(doc, replace(registry, source_url=different))


def _nested_artifacts(tmp_path, source):
    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.schema import RenderOptions
    from paper_fetch.providers.wiley import WileyClient
    from paper_fetch.workflow.acceptance.delivery_fidelity import DeliveryInput
    from paper_fetch.workflow.rendering import build_fetch_envelope
    from tests.support.silverchair import build_html_payload

    metadata = {"title": "Study", "doi": "10.1234/unit"}
    client = WileyClient(None, {})
    prose = "The measured signal was consistent with the observed differences. " * 22
    raw = f"""<article><div id="bodymatter" class="article__body article-section__content">
    <h2>Results</h2><p>{prose}</p>{source}<p>The end.</p></div></article>"""
    payload = build_html_payload(client, raw, "https://example.org/article", metadata)
    article = article_from_payload(client.to_article_model(metadata, payload).to_dict())
    options = RenderOptions(
        asset_profile="none", include_refs="all", max_tokens="full_text"
    )
    envelope = build_fetch_envelope(
        article, modes={"article", "markdown"}, render=options
    )
    save_reading_artifacts(
        tmp_path,
        envelope=envelope,
        asset_profile="none",
        output_dir=tmp_path,
        destination=tmp_path,
    )
    files = {
        name: (tmp_path / name).read_bytes()
        for name in ("body.md", "sections.json", "objects.json")
    }
    request = DeliveryInput(envelope, options)
    assert not _check(tmp_path, request, files).issues
    return request, files, json.loads(files["objects.json"])


def test_nested_tables_bind_each_file_span_and_its_media(tmp_path):
    request, files, index = _nested_artifacts(
        tmp_path,
        """
    <table id="T1"><caption>Table 1. Gains</caption><tbody><tr>
    <td>10<table id="T2"><tr><td><img src="/x.png" alt="Icon X">
    <math><mi>x</mi></math></td></tr></table></td><td>20</td></tr></tbody></table>""",
    )
    outer, inner, icon = index["objects"]
    assert inner["parent_object_id"] == outer["object_id"]
    assert icon["parent_object_id"] == inner["object_id"]
    raw = files["body.md"]
    start = raw.index(b"<table>", raw.index(b"<table>") + 1)
    end = raw.index(b"</table>") + len(b"</table>")
    (child,) = inner["occurrences"]
    assert (child["start_byte"], child["end_byte"]) == (start, end)
    assert b"/x.png" in raw[start:end] and b"$x$" in raw[start:end]
    # Valid coordinates for the outer table do not identify its child.
    (parent,) = (row for row in outer["occurrences"] if row["role"] == "table_body")
    for key in ("start_byte", "end_byte", "start_line", "end_line", "column"):
        child[key] = parent[key]
    files["objects.json"] = json.dumps(index).encode()
    assert "occurrence_invalid" in _check(tmp_path, request, files).codes("G5")


def test_only_a_direct_child_definition_can_occupy_an_entire_caption(tmp_path):
    request, files, index = _nested_artifacts(
        tmp_path,
        """
    <figure id="F1"><img src="/a.png"><figcaption>Figure 1. First.
    <figure id="F2"><img src="/b.png"><figcaption>Figure 2. Second.</figcaption></figure>
    Done.</figcaption></figure>""",
    )
    parent, child = index["objects"]
    assert child["parent_object_id"] == parent["object_id"]
    raw = files["body.md"]
    for row, expected in zip(
        child["occurrences"], (b"/b.png", b"Second."), strict=True
    ):
        a, b = row["start_byte"], row["end_byte"]
        assert expected in raw[a:b]
        assert any(
            p["role"] == "description" and (p["start_byte"], p["end_byte"]) == (a, b)
            for p in parent["occurrences"]
        )
    # Matching ranges alone are insufficient, even if the exported and
    # in-memory records agree on a fabricated lack of parentage.
    registry = request.envelope.article.object_registry
    registry.objects[child["object_id"]].parent_object_id = None
    child["parent_object_id"] = None
    files["objects.json"] = json.dumps(index).encode()
    assert "occurrence_invalid" in _check(tmp_path, request, files).codes("G5")


@pytest.mark.parametrize("output_format", ["json", "both"])
def test_g5_json_fields_are_checked_without_decoding_or_rendering_again(
    monkeypatch, output_format
):
    from paper_fetch.delivery.output import serialize_envelope

    request, _ = table_delivery()
    payload = serialize_envelope(request.envelope, output_format=output_format)

    def unexpected(*args, **kwargs):
        pytest.fail("G5 must read the final wire fields without rebuilding the article")

    monkeypatch.setattr("paper_fetch.models.codec.article_from_payload", unexpected)
    monkeypatch.setattr(Section, "text", property(unexpected))
    checks = PublicationChecks()
    check_published_export(
        checks,
        request=request,
        payload=payload.encode(),
        output_format=output_format,
        target="test",
    )
    assert not checks.issues


@pytest.mark.parametrize("extension", ["pdf", "mp4"])
def test_f14_document_must_not_replace_a_formal_video_link(tmp_path, extension):
    request, files = material_delivery(
        tmp_path,
        document_link=f'<a id="supp" href="https://example.test/video.{extension}">Supplement</a>',
    )
    index = json.loads(files["objects.json"])
    (media,) = index["media_files"]
    assert media["real_mime"] == "application/pdf"
    assert verified_media(tmp_path, media)
    assert f"video.{extension}".encode() in files["supplementary.md"]
    checks = _inventory(tmp_path, request, files)
    if extension == "pdf":
        assert not checks.issues
    else:
        assert checks.codes("delivery") == ("media_evidence_missing",)
        assert checks.codes("projection") == ("supplementary_not_archived",)

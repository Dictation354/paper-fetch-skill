"""Run a fixed JATS response through the CLI and inspect the bytes published to users."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import zlib
from hashlib import sha256
from pathlib import Path

import pytest

from paper_fetch import cli
from paper_fetch.artifacts import ArtifactStore, artifact_file_lock
from paper_fetch.cli import fetch_runner
from paper_fetch.delivery import manifest_io
from paper_fetch.delivery.archive_reader import load_manifest
from paper_fetch.delivery.contracts import OutputDirectoryError
from tests.support.jats_delivery import (
    DOI,
    PADDING,
)
from tests.support.jats_delivery import history as _history
from tests.support.jats_delivery import lookup as _lookup
from tests.support.jats_delivery import paper as paper
from tests.support.verification.comparisons import comparison as comparison
from tests.support.wiley_page_assets import png_bytes


def _index_paper(paper):
    return paper(
        "--asset-profile",
        "all",
        "--artifact-mode",
        "none",
        "--save-source-snapshot",
        blocks=f"""<fig id="g001"><label>Fig 1</label><caption><p>Observed intensity.</p></caption>
        <graphic xlink:href="info:doi/{DOI}.g001"/></fig>""",
        back=f"""<back><supplementary-material id="s001" xlink:href="{DOI}.s001">
        <label>S1 Dataset</label></supplementary-material></back>""",
    )


@pytest.mark.parametrize("fault", [None, "figure", "attachment"])
def test_index_request_does_not_claim_body_or_attached_downloads(
    paper, monkeypatch, fault
):
    save = manifest_io.save_reading_artifacts

    def change(stage, **kwargs):
        artifacts = save(stage, **kwargs)
        path = stage / "objects.json"
        index = json.loads(path.read_bytes())
        assert index["asset_profile"] == "all" and not index["media_files"]
        assert {obj["kind"] for obj in index["objects"]} == {"figure", "attachment"}
        for obj in index["objects"]:
            (rep,) = obj["representations"]
            assert rep["acquisition_status"] == "not_requested"
            assert rep["binary_required"] is False
            if obj["kind"] == fault:
                rep["binary_required"] = True
        if fault:
            path.write_text(json.dumps(index))
        return artifacts

    monkeypatch.setattr(manifest_io, "save_reading_artifacts", change)
    row = _index_paper(paper)
    report = _history(row)["acceptance"]
    assert report["asset"]["profile"] == "all"
    assert report["asset"]["media_obligations"] == {"body": 0, "supplementary": 0}
    assert report["asset"]["supplementary"]["operation"] == "index"
    if fault:
        assert "projection_mismatch" in report["fidelity"]["delivery_issue_codes"]
    else:
        assert report["fidelity"]["status"] == "passed"


@pytest.mark.parametrize(
    "fault", [None, "bytes", "width", "download_tier", "preview_accepted"]
)
def test_f10_archived_image_must_match_the_acquired_representation(
    paper, capsys, monkeypatch, fault
):
    figure = f"""<fig id="g001"><label>Fig 1</label><caption><p>Observed intensity.</p></caption>
    <graphic xlink:href="info:doi/{DOI}.g001"/></fig>"""

    def picture(label):
        image = png_bytes()
        chunk = b"tEXtTitle\0" + label
        return (
            image[:-12]
            + (len(chunk) - 4).to_bytes(4, "big")
            + chunk
            + zlib.crc32(chunk).to_bytes(4, "big")
            + image[-12:]
        )

    original = picture(b"A")
    save = manifest_io.save_reading_artifacts

    def change(stage, **kwargs):
        (asset,) = kwargs["envelope"].article.assets
        path = Path(asset.path)
        assert path.read_bytes() == original
        if fault == "bytes":
            path.write_bytes(picture(b"B"))
        artifacts = save(stage, **kwargs)
        index_path = stage / "objects.json"
        index = json.loads(index_path.read_bytes())
        (media,) = index["media_files"]
        assert media["sha256"] == sha256(path.read_bytes()).hexdigest()
        if fault == "width":
            media["width"] += 1
        if fault == "download_tier":
            index["objects"][0]["representations"][0]["download_tier"] = "preview"
        if fault == "preview_accepted":
            rep = index["objects"][0]["representations"][0]
            assert rep["preview_accepted"] is None
            rep["preview_accepted"] = True
        index_path.write_text(json.dumps(index))
        return artifacts

    monkeypatch.setattr(manifest_io, "save_reading_artifacts", change)
    receipt = paper(blocks=figure, image=original)
    fidelity = _history(receipt)["acceptance"]["fidelity"]
    if fault:
        assert fidelity["status"] == "degraded" and fidelity["delivery_issue_codes"]
        code = (
            "artifact_semantics_mismatch"
            if fault == "download_tier"
            else "media_evidence_missing"
        )
        assert code in fidelity["delivery_issue_codes"]
        assert code in receipt["acceptance"]["fidelity"]["issue_codes"]
    else:
        assert fidelity["status"] == "passed"
    assert (
        _lookup(receipt, capsys)["acceptance"]["fidelity"]
        == receipt["acceptance"]["fidelity"]
    )


@pytest.mark.parametrize("fault", [None, "swap", "shared"])
def test_f10_two_physical_files_cannot_trade_source_owners(
    paper, capsys, monkeypatch, tmp_path, fault
):
    from paper_fetch.providers.plos import PlosClient

    count = 3 if fault == "swap" else 2
    blocks = "".join(
        f'<fig id="g00{index}"><label>Fig {index}</label>'
        f"<caption><p>Observed group {index}.</p></caption>"
        f'<graphic xlink:href="info:doi/{DOI}.g00{1 if fault == "shared" else index}"/></fig>'
        for index in range(1, count + 1)
    )
    pictures = tuple(png_bytes(width=301 + i * 6) for i in range(count))
    save = manifest_io.save_reading_artifacts
    if fault == "shared":
        download = PlosClient.download_related_assets

        def share(*args, **kwargs):
            result = download(*args, **kwargs)
            first, second = result["assets"]
            assert first["download_url"] == second["download_url"]
            assert Path(first["path"]).read_bytes() == Path(second["path"]).read_bytes()
            second["path"] = first["path"]
            return result

        monkeypatch.setattr(PlosClient, "download_related_assets", share)

    def switch(stage, **options):
        specs = save(stage, **options)
        path = stage / "objects.json"
        index = json.loads(path.read_text())
        first, second = [obj["representations"][0] for obj in index["objects"][:2]]
        if fault == "swap":
            first["media_id"], second["media_id"] = (
                second["media_id"],
                first["media_id"],
            )
            path.write_text(json.dumps(index))
        return specs

    monkeypatch.setattr(manifest_io, "save_reading_artifacts", switch)
    receipt = paper(blocks=blocks, image=pictures)
    report = _history(receipt)["acceptance"]
    stored = json.loads(Path(receipt["object_index_path"]).read_bytes())
    files = {entry["media_id"]: entry for entry in stored["media_files"]}
    assert len(files) == (1 if fault == "shared" else count)
    assert [obj["label"] for obj in stored["objects"]] == [
        f"Fig {n + 1}" for n in range(count)
    ]
    for i, obj in enumerate(stored["objects"]):
        (rep,) = obj["representations"]
        entry = files[rep["media_id"]]
        expected = (
            0 if fault == "shared" else (1 - i if fault == "swap" and i < 2 else i)
        )
        payload = (tmp_path / entry["path"]).read_bytes()
        assert (
            payload == pictures[expected]
            and sha256(payload).hexdigest() == entry["sha256"]
        )
    if fault == "swap":
        assert "media_evidence_missing" in report["fidelity"]["delivery_issue_codes"]
        assert report["overall"] == "degraded"
    else:
        assert report["overall"] == "complete"
    assert (
        _lookup(receipt, capsys)["acceptance"]["fidelity"]
        == receipt["acceptance"]["fidelity"]
    )

    # A physical file can pass a hash check and still belong to the other
    # source. Fetch-assets and explicit audits must honor the recorded binding.
    manifest_path = Path(receipt["manifest_path"])
    previous = manifest_path.read_bytes()

    def select(index):
        selected = stored["objects"][index]["object_id"]
        result = cli.main(
            [
                "fetch-assets",
                "--manifest",
                str(manifest_path),
                "--asset-id",
                selected,
                "--output-dir",
                str(tmp_path / "recovered"),
            ]
        )
        captured = capsys.readouterr()
        delivery = json.loads(captured.out)
        (image,) = delivery["results"]
        assert image["object_id"] == selected
        if fault == "swap" and index < 2:
            assert result == 1 and image["status"] == "failed"
            assert image["reason"] == "object_binding_unverified"
        else:
            assert result == 0 and image["status"] == "ok"
            expected = 0 if fault == "shared" else index
            assert Path(image["path"]).read_bytes() == pictures[expected]

    for index in range(count):
        select(index)
    assert (
        cli.main(
            [
                "lookup",
                "--doi",
                DOI,
                "--manifest",
                str(manifest_path),
                "--verify-assets",
            ]
        )
        == 0
    )
    audited = json.loads(capsys.readouterr().out)
    assert audited["acceptance"]["fidelity"] == receipt["acceptance"]["fidelity"]
    assert audited["lookup"]["asset_audit"]["figure"]["satisfied"] == (fault != "swap")
    assert manifest_path.read_bytes() == previous


@pytest.mark.parametrize("failure", [None, "body", "sections", "section_write"])
def test_f12_frozen_files_drive_the_authoritative_report(
    paper, capsys, monkeypatch, failure, comparison
):
    original = manifest_io.save_reading_artifacts
    write = ArtifactStore._write_bytes_atomic

    def change_heading(body):
        fields = json.loads(body)
        assert fields["sections"][-1]["heading"] != "Methods"
        fields["sections"][-1]["heading"] = "Methods"
        return json.dumps(fields, ensure_ascii=False, indent=2).encode()

    def corrupt_write(self, path, body, **kwargs):
        if path.name == "sections.json":
            body = change_heading(body)
        return write(self, path, body, **kwargs)

    def save(stage, **kwargs):
        if failure == "section_write":
            with monkeypatch.context() as patch:
                patch.setattr(ArtifactStore, "_write_bytes_atomic", corrupt_write)
                return original(stage, **kwargs)
        specs = original(stage, **kwargs)
        if failure == "body":
            body = stage / "body.md"
            before = body.read_text()
            assert before.count("Measured α.") == 1
            body.write_text(before.replace("Measured α.", "Measured β."))
        elif failure == "sections":
            path = stage / "sections.json"
            path.write_bytes(change_heading(path.read_bytes()))
        return specs

    monkeypatch.setattr(manifest_io, "save_reading_artifacts", save)
    row = paper()
    assert row["target_satisfied"]
    full = _history(row)["acceptance"]["fidelity"]
    compact = row["acceptance"]["fidelity"]
    assert _lookup(row, capsys)["acceptance"]["fidelity"] == compact
    assert full["status"] == compact["status"] == ("degraded" if failure else "passed")
    assert full["scope"] == "fulltext" and not full["source_issue_codes"]
    assert bool(full["delivery_issue_codes"]) == bool(failure)
    assert comparison.source["templates"][0]["status"] == "passed"
    assert not comparison.codes("G1")
    assert bool(comparison.delivery.codes("G5")) == bool(failure)
    if failure:
        assert (
            "occurrence_invalid"
            if failure in {"sections", "section_write"}
            else "artifact_semantics_mismatch"
        ) in compact["issue_codes"]
        monkeypatch.setattr(manifest_io, "save_reading_artifacts", original)
        fixed = paper("--reuse-existing")
        assert "resumed_from" not in fixed
        assert fixed["acceptance"]["fidelity"]["status"] == "passed"


@pytest.mark.parametrize(
    "fault", [None, "header", "markdown", "model", "subscript", "raw_tag"]
)
def test_literal_entity_title_in_source_and_frozen_files(
    paper, monkeypatch, tmp_path, fault, comparison
):
    title = "A &amp; B &amp;alpha; &amp;#946; &amp;lt;scale&amp;gt; &lt;group&gt; C<sub>1</sub>"
    field = "A & B &alpha; &#946; &lt;scale&gt; <group> C<sub>1</sub>"
    heading = "# A & B &amp;alpha; &amp;#946; &amp;lt;scale&amp;gt; &lt;group&gt; C<sub>1</sub>"
    title += " &lt;sub&gt;2&lt;/sub&gt; &amp;notin &amp;notinX;"
    field += r" \<sub\>2\</sub\> &notin &notinX;"
    heading += r" \<sub\>2\</sub\> &notin &notinX;"
    if fault == "model":
        from paper_fetch.providers.plos import PlosClient

        build = PlosClient.to_article_model

        def corrupt(*args, **kwargs):
            article = build(*args, **kwargs)
            assert article.metadata.title == field
            article.metadata.title = field.replace("&alpha;", "α")
            return article

        monkeypatch.setattr(PlosClient, "to_article_model", corrupt)
    elif fault:
        save = manifest_io.save_reading_artifacts

        def corrupt(stage, **kwargs):
            specs = save(stage, **kwargs)
            path = stage / "body.md"
            line = (
                json.dumps(field, ensure_ascii=False) if fault == "header" else heading
            )
            text = path.read_text()
            assert text.count(line) == 1
            before, after = {
                "header": ("&alpha;", "α"),
                "markdown": ("&amp;alpha;", "&alpha;"),
                "subscript": ("<sub>1</sub>", "&lt;sub&gt;1&lt;/sub&gt;"),
                "raw_tag": ("&lt;group&gt;", "<group>"),
            }[fault]
            path.write_text(text.replace(line, line.replace(before, after)))
            return specs

        monkeypatch.setattr(manifest_io, "save_reading_artifacts", corrupt)
    receipt = paper("--format", "both", title=title)
    report = _history(receipt)
    fidelity = report["acceptance"]["fidelity"]
    assert title.encode() in paper.original
    if fault:
        if fault == "model":
            assert "metadata_mismatch" in comparison.codes("G2")
            assert heading not in Path(receipt["body_path"]).read_text().splitlines()
        else:
            assert "metadata_mismatch" in comparison.delivery.codes("G2")
            assert "artifact_semantics_mismatch" in fidelity["delivery_issue_codes"]
            assert report["acceptance"]["overall"] == "degraded"
        return
    assert report["acceptance"]["overall"] == "complete"
    body = Path(receipt["body_path"]).read_text()
    assert heading in body.splitlines()
    assert "title: " + json.dumps(field, ensure_ascii=False) in body.splitlines()
    export = next(a for a in report["output_artifacts"] if a["kind"] == "primary_both")
    saved = json.loads((tmp_path / export["path"]).read_bytes())
    assert saved["article"]["metadata"]["title"] == field
    assert heading in saved["markdown"].splitlines()


@pytest.mark.parametrize("output_format", ["markdown", "json", "both"])
def test_g5_stdout_hash_matches_the_final_wire_bytes(paper, tmp_path, output_format):
    manifest = tmp_path / "report.json"
    output = paper(
        "--format",
        output_format,
        "--manifest",
        str(manifest),
        "--output",
        "-",
        receipt=False,
    )
    report = json.loads(manifest.read_bytes())
    assert report["acceptance"]["fidelity"]["status"] == "passed"
    assert "Measured α." in output
    assert report["delivery_binding"]["stdout"] == {
        "sha256": sha256(output.encode()).hexdigest(),
        "size": len(output.encode()),
    }


@pytest.mark.parametrize("limit", ["full_text", "220"])
@pytest.mark.parametrize(
    ("target", "old", "new"),
    [
        (None, "", ""),
        ("saved_markdown", "## Introduction", "### Introduction"),
        ("saved_markdown", "** values.", "**values."),
        ("saved_markdown", "heading\n\nif", "heading\nif"),
        ("primary_both", "2. Large.", "1. Large."),
        ("primary_both", "1. Study", "- 1. Study"),
        ("primary_both", "Second source.", "Other source."),
        ("article", "An independent sample", "A different sample"),
    ],
)
def test_g5_each_final_export_survives_full_and_limited_reading(
    paper, monkeypatch, tmp_path, limit, target, old, new
):
    from dataclasses import replace

    freeze = manifest_io.freeze_exports

    def change(*args, **kwargs):
        envelope, exports = freeze(*args, **kwargs)
        if target:
            kind = "primary_both" if target == "article" else target
            (item,) = [file for file in exports if file.kind == kind]
            body = item.body.decode()
            if kind == "primary_both":
                data = json.loads(body)
                field = "article" if target == "article" else "markdown"
                text = json.dumps(data[field])
                assert old in text
                data[field] = json.loads(text.replace(old, new, 1))
                body = json.dumps(data)
            else:
                assert old in body
                body = body.replace(old, new, 1)
            exports[exports.index(item)] = replace(item, body=body.encode())
        return envelope, exports

    monkeypatch.setattr(manifest_io, "freeze_exports", change)
    row = paper(
        "--format",
        "both",
        "--save-markdown",
        "--include-refs",
        "all",
        "--max-tokens",
        limit,
        text="Two <bold>measured</bold> values.",
        blocks="""<preformat language="python"># heading

if x:
    yield value</preformat>
<list list-type="order"><list-item><p>Small.</p></list-item>
<list-item><p>Large.</p></list-item></list>""",
        back="""<back><ref-list>
<ref id="r1"><mixed-citation>Study <italic>B</italic>.</mixed-citation></ref>
<ref id="r2"><label>2.</label><mixed-citation>Second source.</mixed-citation></ref>
</ref-list></back>""",
    )
    record = _history(row)
    files = {a["kind"]: tmp_path / a["path"] for a in record["output_artifacts"]}
    reading = files["reading_markdown"].read_text()
    saved = files["saved_markdown"].read_text()
    combined = json.loads(files["primary_both"].read_text())
    assert "## Introduction\n\nTwo **measured** values." in reading
    assert "```python\n# heading\n\nif x:\n    yield value\n```" in reading
    assert "1. Small.\n2. Large." in reading
    assert "## Results\n\nLast observation." in reading
    assert "1. Study *B*.\n\n2. Second source." in reading
    assert ("An independent sample" in reading) == (limit == "full_text")
    assert "An independent sample" in json.dumps(combined["article"]["sections"])
    if target == "article":
        assert new in json.dumps(combined["article"]["sections"])
    for kind, text in (
        ("saved_markdown", saved),
        ("primary_both", combined["markdown"]),
    ):
        assert (
            text.strip()
            == (reading.replace(old, new, 1) if target == kind else reading).strip()
        )
    fidelity = record["acceptance"]["fidelity"]
    assert bool(fidelity["delivery_issue_codes"]) == bool(target)
    assert not fidelity["source_issue_codes"]
    assert "projection_mismatch" not in fidelity["delivery_issue_codes"]
    if target:
        assert (
            "artifact_semantics_mismatch"
            in row["acceptance"]["fidelity"]["issue_codes"]
        )


@pytest.mark.parametrize(
    "field",
    [
        "has_fulltext",
        "truncated",
        "discovered",
        "route",
        "missing_heading",
        "warnings",
        "asset_failures",
    ],
)
def test_g5_json_quality_must_match_the_actual_delivery(paper, monkeypatch, field):
    from dataclasses import replace

    from paper_fetch.models.schema import TRUNCATION_WARNING

    freeze = manifest_io.freeze_exports

    def change(*args, **kwargs):
        envelope, exports = freeze(*args, **kwargs)
        (item,) = [file for file in exports if file.kind == "primary_both"]
        data = json.loads(item.body)
        quality = data["article"]["quality"]
        if field == "has_fulltext":
            assert quality["has_fulltext"] and quality["content_kind"] == "fulltext"
            quality["has_fulltext"] = False
        elif field == "truncated":
            quality["warnings"].remove(TRUNCATION_WARNING)
        elif field == "warnings":
            quality["warnings"].append("Missing body formula.")
        elif field == "asset_failures":
            quality["asset_failures"].append({"reason": "missing_foreign_figure"})
        elif field == "route":
            assert data["article"]["route_kind"] == "xml"
            data["article"]["route_kind"] = "html"
        elif field == "missing_heading":
            del data["article"]["sections"][0]["rich_heading"]
        else:
            quality["asset_summary"]["discovered"] += 1
        exports[exports.index(item)] = replace(item, body=json.dumps(data).encode())
        return envelope, exports

    monkeypatch.setattr(manifest_io, "freeze_exports", change)
    receipt = paper("--format", "both", "--max-tokens", "150")
    report = _history(receipt)["acceptance"]
    assert "artifact_semantics_mismatch" in report["fidelity"]["delivery_issue_codes"]
    assert report["overall"] == "degraded"


def test_g6_budget_skips_a_whole_paragraph_without_hiding_unrelated_results(paper):
    receipt = paper("--max-tokens", "150")
    body = Path(receipt["body_path"]).read_text()
    assert "Measured α." in body and "Last observation." in body
    assert "An independent sample carries" not in body
    report = _history(receipt)["acceptance"]
    assert report["fidelity"]["status"] == "passed"
    assert receipt["truncated"] and receipt["truncation_reason"] == "max_tokens"


@pytest.mark.parametrize(
    "fault", [None, "separator", "tail", "indent", "entity", "blank"]
)
def test_f13_header_width_cannot_hide_measured_results(
    paper, capsys, monkeypatch, fault, comparison
):
    from dataclasses import replace

    from paper_fetch.models import render

    original = render._build_article_header_block
    spaces = " " * 220

    def inflate(article):
        header = original(article)
        rows = list(header.lines)
        if fault == "separator":
            rows[1] = rows[1].replace(": ", ": " + spaces)
        elif fault == "tail":
            rows[1] += spaces
        elif fault == "indent":
            i = next(i for i, line in enumerate(rows) if line.startswith("  route: "))
            rows[i] = spaces + rows[i]
        elif fault == "entity":
            rows[-2] = rows[-2].replace("P", "&#80;")
        elif fault == "blank":
            rows[-2] += "\n" * 220
        return replace(header, lines=tuple(rows))

    if fault:
        monkeypatch.setattr(render, "_build_article_header_block", inflate)
    row = paper("--max-tokens", "150", "--format", "both")
    body = Path(row["body_path"]).read_text()
    assert row["truncated"] and row["target_satisfied"]
    if fault:
        assert "projection_mismatch" in comparison.delivery.codes("G6")
        if fault != "blank":
            assert "artifact_semantics_mismatch" in comparison.delivery.codes("G5")
        if fault != "entity":
            assert "Measured α." not in body and "Last observation." not in body
    else:
        assert "Measured α." in body and "Last observation." in body
        assert row["acceptance"]["fidelity"]["status"] == "passed"
    assert _lookup(row, capsys, code=1)["status"] == "not_found"


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "missing",
        "primary",
        "metadata",
        "resource",
        "parameters",
        "replay",
        "audit",
    ],
)
def test_f17_required_snapshot_has_to_survive_staging(
    paper, monkeypatch, capsys, caplog, tmp_path, fault
):
    from dataclasses import replace

    secret = "Bearer FAKE_PRIVATE"
    if fault == "audit":
        from paper_fetch.source_snapshot import SourceSnapshotBundle

        capture = SourceSnapshotBundle.capture

        def inject(*args, **kwargs):
            snapshot = capture(*args, **kwargs)
            return replace(
                snapshot, primary=snapshot.primary.replace(b"Measured", secret.encode())
            )

        monkeypatch.setattr(SourceSnapshotBundle, "capture", staticmethod(inject))
    elif fault == "replay":
        from paper_fetch.cli import reextract

        extract = reextract._extract

        def damage(*args, **kwargs):
            env = extract(*args, **kwargs)
            env.__dict__["_source_snapshot"].metadata["title"] = secret
            return env

        monkeypatch.setattr(reextract, "_extract", damage)
    elif fault:
        fetch = fetch_runner.fetch_paper

        def change(*args, **kwargs):
            env = fetch(*args, **kwargs)
            snapshot = env.__dict__["_source_snapshot"]
            if fault == "missing":
                del env.__dict__["_source_snapshot"]
            elif fault == "primary":
                assert b"Measured" in snapshot.primary
                env.__dict__["_source_snapshot"] = replace(
                    snapshot,
                    primary=snapshot.primary.replace(b"Measured", secret.encode()),
                )
            elif fault == "metadata":
                snapshot.metadata["title"] = secret
            elif fault == "resource":
                snapshot.resources["input.html"] = f"<p>{secret}</p>".encode()
            else:
                snapshot.info["parameters"]["error"] = secret
            return env

        monkeypatch.setattr(fetch_runner, "fetch_paper", change)
    receipt = paper("--save-source-snapshot")
    if fault == "replay":
        primary = Path(receipt["source_snapshot_path"]).parent / "primary/article.xml"
        assert primary.read_bytes() == paper.original
        assert (
            cli.main(
                [
                    "reextract",
                    "--manifest",
                    receipt["manifest_path"],
                    "--output-dir",
                    str(tmp_path / "next"),
                ]
            )
            == 0
        )
        captured = capsys.readouterr()
        assert "FAKE_PRIVATE" not in captured.out + captured.err
        receipt = json.loads(captured.out)
        assert primary.read_bytes() == paper.original
    fidelity = receipt["acceptance"]["fidelity"]
    missing = bool(fault)
    assert fidelity["snapshot_status"] == ("unavailable" if missing else "replayable")
    assert _lookup(receipt, capsys)["acceptance"]["fidelity"] == fidelity
    assert bool(receipt.get("source_snapshot_path")) != missing
    assert (
        Path(receipt["body_path"]).parent / "source_snapshot/primary/article.xml"
    ).is_file() != missing
    report = _history(receipt)["acceptance"]
    assert report["fidelity"]["status"] == fidelity["status"]
    assert (
        receipt["target_satisfied"]
        and "Measured α." in Path(receipt["body_path"]).read_text()
    )
    assert "FAKE_PRIVATE" not in caplog.text
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert b"FAKE_PRIVATE" not in path.read_bytes(), path
    if missing:
        assert "requested_snapshot_unavailable" in fidelity["issue_codes"]
        assert report["fidelity"]["status"] == "degraded"
        assert ("snapshot_redaction_mismatch" in report["fidelity"]["issue_codes"]) == (
            fault != "missing"
        )
    else:
        assert fidelity["status"] == "passed" and report["overall"] == "complete"


@pytest.mark.parametrize("rebound", [False, True])
def test_f16_recomputed_file_hash_cannot_upgrade_a_changed_body(paper, capsys, rebound):
    from paper_fetch.manifest import parse_manifest_record, update_delivery

    initial = paper()
    report = _history(initial)
    path = Path(initial["body_path"])
    payload = path.read_bytes().replace("Measured α.".encode(), "Measured β.".encode())
    path.write_bytes(payload)
    artifact = next(
        row for row in report["output_artifacts"] if row["kind"] == "reading_markdown"
    )
    artifact["sha256"] = sha256(payload).hexdigest()
    if rebound:
        # Materializing an updated file inventory does not constitute a new G5.
        original = parse_manifest_record(_history(initial))
        revised = tuple(
            item.model_copy(update={"sha256": artifact["sha256"]})
            if item.kind == "reading_markdown"
            else item
            for item in original.output_artifacts
        )
        updated = update_delivery(original, output_artifacts=revised)
        assert (
            updated.fidelity_binding.artifact_digest
            == original.fidelity_binding.artifact_digest
        )
        report = updated.model_dump(mode="json")
    Path(initial["manifest_path"]).write_text(json.dumps(report))
    assert _lookup(initial, capsys, code=1)["status"] == "not_found"
    fresh = paper("--reuse-existing")
    assert "resumed_from" not in fresh
    assert "Measured α." in Path(fresh["body_path"]).read_text()


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "source_digest",
        "template",
        "checked",
        "source_issue",
        "delivery_issue",
        "missing_check",
        "empty_binding",
    ],
)
def test_f16_history_requires_the_bound_execution_evidence(paper, capsys, fault):
    from paper_fetch.manifest import parse_manifest_record, update_delivery

    receipt = paper()
    manifest = Path(receipt["manifest_path"])
    path = manifest.with_name("diagnostics.json")
    record = parse_manifest_record(_history(receipt))
    if fault in {"missing", "empty_binding"}:
        path.unlink()
        if fault == "empty_binding":
            changed = update_delivery(record, delivery_binding={})
            manifest.write_text(changed.model_dump_json())
    else:
        data = json.loads(path.read_bytes())
        source = data["fidelity"]["source"]
        if fault == "source_digest":
            source["source_digest"] = "0" * 64
        elif fault == "template":
            source["templates"] = [{"template": "unknown"}]
        elif fault == "source_issue":
            source["checks"]["issues"].append(
                {
                    "stage": "content",
                    "code": "block_missing",
                    "source": "primary",
                    "target": "s1",
                }
            )
        elif fault == "delivery_issue":
            data["fidelity"]["delivery"]["issues"].append(
                {
                    "stage": "delivery",
                    "code": "occurrence_missing",
                    "source": "t1",
                    "target": "body.md",
                }
            )
        elif fault == "missing_check":
            data["fidelity"]["delivery"]["delivery_verified"] = False
        else:
            del source["checks"]["issues"]
        # Even a fresh artifact digest must agree with the original execution.
        payload = json.dumps(data).encode()
        path.write_bytes(payload)
        revised = tuple(
            item.model_copy(
                update=dict(size=len(payload), sha256=sha256(payload).hexdigest())
            )
            if Path(item.path).name == "diagnostics.json"
            else item
            for item in record.output_artifacts
        )
        from paper_fetch.delivery.archive_reader import verify_reading_contract

        changed = update_delivery(record, output_artifacts=revised)
        # Also exercise the independent semantic comparison, even before
        # the manifest rejects a changed set of frozen artifact hashes.
        with pytest.raises(ValueError, match="retained report"):
            verify_reading_contract(manifest.parents[3], changed)
        manifest.write_text(changed.model_dump_json())
    assert _lookup(receipt, capsys, code=1)["status"] == "not_found"
    new = paper("--reuse-existing")
    assert "resumed_from" not in new and new["body_path"] != receipt["body_path"]


def test_publication_failure_restores_old_primary_and_leaves_no_success(
    paper, tmp_path, monkeypatch
):
    initial = paper()
    primary = Path(initial["output_paths"][0])
    original = primary.read_bytes()
    publish = manifest_io._write_cli_receipt

    def fail(record, directory, **kwargs):
        if not record.error:
            assert b"Revised result." in primary.read_bytes()
            raise OutputDirectoryError("Interrupted before receipt")
        return publish(record, directory, **kwargs)

    monkeypatch.setattr(manifest_io, "_write_cli_receipt", fail)
    paper(text="Revised result.", code=1, receipt=False)
    assert primary.read_bytes() == original
    assert not list(tmp_path.rglob(".staging-*"))
    current = [
        json.loads(path.read_bytes())
        for path in tmp_path.glob(".paper-fetch-results/*/*/manifest.json")
    ]
    assert len([r for r in current if r.get("error")]) == 1
    assert [r["record_id"] for r in current if not r.get("error")] == [
        _history(initial)["record_id"]
    ]


RACING_PUBLISHER = r"""
from pathlib import Path
import sys
from paper_fetch import cli
from paper_fetch.cli import fetch_runner
from paper_fetch.delivery import manifest_io
from paper_fetch.workflow import resolution
from tests.support.fetch_fixtures import plos_envelope, sample_resolved_query

root,doi = Path(sys.argv[1]),sys.argv[2]
fetch_runner.build_runtime_env=dict
resolution.resolve_paper=lambda query,**kwargs:sample_resolved_query(query)
fetch_runner.fetch_paper=lambda query,**kwargs:plos_envelope(
    doi=query,title="Plot A",modes=set(kwargs["modes"]),render=kwargs["render"],text="Older degraded result.",grade="degraded"
)
original=manifest_io.lock_outputs
def announced(*args,**kwargs):
    (root/"waiting").touch()
    return original(*args,**kwargs)
manifest_io.lock_outputs=announced
raise SystemExit(cli.main(["fetch",doi,"--output-dir",str(root),"--asset-profile","none"]))
"""


def test_f16_stale_publisher_observes_current_owner_under_target_lock(
    paper, tmp_path, capsys
):
    initial = paper()
    path = Path(initial["output_paths"][0])
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(root / "src"), str(root)])}
    with artifact_file_lock(path):
        stale = subprocess.Popen(
            [sys.executable, "-c", RACING_PUBLISHER, str(tmp_path), DOI],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 30
        while (
            not (tmp_path / "waiting").exists()
            and stale.poll() is None
            and time.monotonic() < deadline
        ):
            time.sleep(0.02)
        assert (tmp_path / "waiting").exists() and stale.poll() is None
        latest = paper(text="Latest complete result.")
        assert path == Path(latest["output_paths"][0])
        assert "Latest complete result." in path.read_text()
    stdout, stderr = stale.communicate(timeout=30)
    assert stale.returncode == 0, stderr
    receipt = json.loads(stdout)
    assert receipt["body_path"] == latest["body_path"]
    fallback = receipt["archive_fallback"]
    assert fallback["attempt_overall"] == "degraded"
    assert (
        "Older degraded result."
        in Path(fallback["attempt_manifest_path"]).with_name("body.md").read_text()
    )
    assert "Latest complete result." in path.read_text()
    assert _lookup(latest, capsys)["acceptance"]["overall"] == "complete"
    assert _history(receipt)["acceptance"]["overall"] == "complete"
    assert _lookup(receipt, capsys)["body_path"] == latest["body_path"]


TABLES = """<p>See <xref ref-type="table" rid="t1">表一</xref> and
<ext-link xlink:href="https://outside.example/study#t1">another study</ext-link>.</p>
<table-wrap id="t1"><label>Table 1</label><table>
<thead><tr><th>Plot</th><th>μg</th></tr></thead>
<tbody><tr><td>β</td><td>10</td></tr></tbody>
</table></table-wrap>
<table-wrap id="t2"><label>Table 2</label><table>
<thead><tr><th>Plot</th><th>μg</th></tr></thead>
<tbody><tr><td>Ω</td><td>20</td></tr></tbody>
</table></table-wrap>
<preformat language="python"># Results
[表一](#t1)

| Plot | μg |
| --- | --- |
| β | 10 |</preformat>"""


@pytest.mark.parametrize("failure", [None, "after_write", "during_write"])
def test_f12_table_title_range_does_not_absorb_the_original_doi_label(
    paper, monkeypatch, capsys, failure
):
    blocks = f"""<table-wrap id="t1"><object-id pub-id-type="doi">{DOI}.t001</object-id>
    <label>Table 1</label><caption><title>Spectral <italic>tilt</italic></title></caption>
    <table><thead><tr><th>Plot</th></tr></thead><tbody><tr><td>β</td></tr></tbody></table></table-wrap>"""
    save = manifest_io.save_reading_artifacts

    def check_range(stage, doc):
        (table,) = doc["objects"]
        (caption,) = (o for o in table["occurrences"] if o["role"] == "caption")
        body = (stage / "body.md").read_bytes()
        prefix = f"**[Table 1](https://doi.org/{DOI}.t001)** ".encode()
        line = prefix + b"Spectral *tilt*"
        assert body.count(line) == 1
        start = body.index(line)
        assert caption["start_byte"] == start + len(prefix)
        assert caption["end_byte"] == start + len(line)
        if failure:
            caption.update(start_byte=start, column=1)

    write = ArtifactStore.write_json_file

    def change_at_write(self, path, payload, **kwargs):
        if path.name == "objects.json":
            check_range(path.parent, payload)
        return write(self, path, payload, **kwargs)

    def change(stage, **kwargs):
        artifacts = save(stage, **kwargs)
        path = stage / "objects.json"
        doc = json.loads(path.read_bytes())
        check_range(stage, doc)
        if failure:
            path.write_text(json.dumps(doc))
        return artifacts

    if failure == "during_write":
        monkeypatch.setattr(ArtifactStore, "write_json_file", change_at_write)
    else:
        monkeypatch.setattr(manifest_io, "save_reading_artifacts", change)
    receipt = paper(blocks=blocks)
    record = _history(receipt)
    fidelity = record["acceptance"]["fidelity"]
    assert (
        _lookup(receipt, capsys)["acceptance"]["fidelity"]
        == receipt["acceptance"]["fidelity"]
    )
    body = Path(receipt["body_path"]).read_bytes()
    (obj,) = json.loads(Path(receipt["object_index_path"]).read_bytes())["objects"]
    (title,) = (o for o in obj["occurrences"] if o["role"] == "caption")
    fragment = body[title["start_byte"] : title["end_byte"]]
    assert fragment.endswith(b"Spectral *tilt*")
    assert (b"[Table 1]" in fragment) == bool(failure)
    if failure:
        assert "occurrence_invalid" in fidelity["delivery_issue_codes"]
    else:
        assert fidelity["status"] == "passed"


@pytest.mark.parametrize(
    ("fault", "code"),
    [
        (None, None),
        ("missing", "occurrence_missing"),
        ("reference", "occurrence_missing"),
        ("copied_link", "occurrence_invalid"),
        ("other_table", "occurrence_invalid"),
        ("code_link", "occurrence_invalid"),
        ("foreign_link", "occurrence_invalid"),
        ("section", "occurrence_invalid"),
        ("columns", "artifact_semantics_mismatch"),
        ("column_status", "artifact_semantics_mismatch"),
    ],
)
def test_f12_rehashed_ranges_are_checked_against_visible_table_bodies(
    paper,
    monkeypatch,
    capsys,
    fault,
    code,
):
    save = manifest_io.save_reading_artifacts

    def change(stage, **kwargs):
        artifacts = save(stage, **kwargs)
        path = stage / "objects.json"
        index = json.loads(path.read_bytes())
        body = (stage / "body.md").read_bytes()
        first, second = index["objects"]

        def occurrence(obj, role):
            (point,) = [o for o in obj["occurrences"] if o["role"] == role]
            return point

        ref = occurrence(first, "cross_reference")
        a = occurrence(first, "table_body")
        b = occurrence(second, "table_body")
        assert body[ref["start_byte"] : ref["end_byte"]].decode().startswith("[表一](")
        for point, values in ((a, ["β", "10"]), (b, ["Ω", "20"])):
            table = body[point["start_byte"] : point["end_byte"]].decode()
            header, rule, data = (
                [cell.strip() for cell in line.strip("|").split("|")]
                for line in table.splitlines()
            )
            assert header == ["Plot", "μg"] and data == values
            assert len(rule) == 2 and all(set(s) == {"-"} and len(s) >= 3 for s in rule)
        if fault == "missing":
            first["occurrences"].remove(a)
        elif fault == "reference":
            ref.update(a)
        elif fault in {"other_table", "copied_link"}:
            if fault == "copied_link":
                b = ref
            a.update(
                {
                    k: b[k]
                    for k in (
                        "start_byte",
                        "end_byte",
                        "start_line",
                        "end_line",
                        "column",
                    )
                }
            )
        elif fault == "section":
            a["section_id"] = "absent"
        elif fault in {"code_link", "foreign_link"}:
            link = (
                "[表一](#t1)"
                if fault == "code_link"
                else "[another study](https://outside.example/study#t1)"
            ).encode()
            start = body.rindex(link)
            if fault == "code_link":
                assert body.rindex(b"```python") < start < body.rindex(b"```")
            line = body.count(b"\n", 0, start) + 1
            ref.update(
                start_byte=start,
                end_byte=start + len(link),
                start_line=line,
                end_line=line,
                column=len(body[:start].rpartition(b"\n")[2].decode()) + 1,
            )
            first["occurrences"].sort(key=lambda o: o["start_byte"])
        elif fault == "columns":
            first["parts"][0]["columns"] = 6
        elif fault == "column_status":
            part = first["parts"][0]
            assert part["status"] == "exact"
            part.update(
                status="unresolved", reasons=["table_column_mapping_unresolved"]
            )
        if fault:
            path.write_text(json.dumps(index))
        return artifacts

    monkeypatch.setattr(manifest_io, "save_reading_artifacts", change)
    receipt = paper(blocks=TABLES)
    manifest = _history(receipt)
    index = Path(receipt["object_index_path"])
    artifact = next(
        row for row in manifest["output_artifacts"] if row["kind"] == "object_index"
    )
    assert artifact["sha256"] == sha256(index.read_bytes()).hexdigest()
    assert artifact["verification_status"] == "verified"
    fidelity = manifest["acceptance"]["fidelity"]
    info = _lookup(receipt, capsys)["acceptance"]["fidelity"]
    assert fidelity["status"] == info["status"] == ("degraded" if fault else "passed")
    if fault:
        assert code in fidelity["delivery_issue_codes"]
        assert code in info["issue_codes"]
    if fault == "missing":
        assert "table_body_missing" in fidelity["delivery_issue_codes"]
    if fault in {"columns", "column_status"}:
        assert "table_column_mapping_unresolved" in fidelity["delivery_issue_codes"]


@pytest.mark.parametrize("kind", ["table", "link", "formula", "parent"])
def test_f13_budget_keeps_whole_objects_and_rebases_visible_continuations(
    paper, kind, monkeypatch, capsys
):
    long = "Measured further " + PADDING
    if kind == "table":
        blocks = TABLES.split('<table-wrap id="t2">')[0].replace(
            "<td>10</td>", f"<td>{long}</td>"
        )
    elif kind == "link":
        blocks = f'<p><ext-link xlink:href="https://example.test/study">{long}</ext-link></p>'
    elif kind == "formula":
        from tests.support.formula_runtime import captured_formula_environment

        monkeypatch.setattr(
            fetch_runner, "build_runtime_env", captured_formula_environment
        )
        blocks = (
            f'<disp-formula id="m"><tex-math>x={"1+" * 85}2</tex-math></disp-formula>'
        )
    else:
        blocks = f'<sec id="p"><title>Long section</title><p>{long}</p><sec id="child"><title>Child</title><p>Inner.</p></sec><p>Continuation.</p></sec>'
    receipt = paper(
        "--max-tokens", "140" if kind == "formula" else "200", blocks=blocks
    )
    body = Path(receipt["body_path"]).read_text()
    assert "Measured α." in body and "Last observation." in body
    assert receipt["truncated"] and receipt["truncation_reason"] == "max_tokens"
    assert "Measured further" not in body and "1+1+" not in body
    assert "https://example.test/study" not in body
    assert _history(receipt)["acceptance"]["fidelity"]["status"] == "passed"
    _, verified = load_manifest(Path(receipt["manifest_path"]))
    assert verified.acceptance.fidelity.status == "passed"
    lookup = _lookup(receipt, capsys, code=1)
    assert lookup["status"] == "not_found" and not lookup["lookup"]["fulltext_verified"]
    if kind == "parent":
        assert (
            "Long section" not in body and "Inner." in body and "Continuation." in body
        )
        index = json.loads(Path(receipt["section_index_path"]).read_bytes())
        keys = {s["section_id"] for s in index["sections"]}
        assert all(s.get("parent_id") in keys | {None} for s in index["sections"])
    if kind == "table":
        (table,) = json.loads(Path(receipt["object_index_path"]).read_bytes())[
            "objects"
        ]
        assert table["parts"][0]["visibility"] == "omitted_by_budget"
        assert "table_body" not in {o["role"] for o in table["occurrences"]}
    assert receipt["acceptance"]["fidelity"]["status"] == "passed"


@pytest.mark.parametrize("limit", ["full_text", "200"])
@pytest.mark.parametrize("fault", [None, "table", "link", "formula", "parent"])
def test_f13_visible_units_remain_intact_under_both_budgets(
    paper, monkeypatch, capsys, limit, fault
):
    from tests.support.formula_runtime import captured_formula_environment

    monkeypatch.setattr(fetch_runner, "build_runtime_env", captured_formula_environment)
    save = manifest_io.save_reading_artifacts
    blocks = """<p><ext-link xlink:href="https://example.test/study">Findings</ext-link>
    for <inline-formula><tex-math>x+1</tex-math></inline-formula>.</p>
    <table-wrap id="t1"><label>Table 1</label><table>
    <thead><tr><th>Count</th></tr></thead>
    <tbody><tr><td>811</td></tr></tbody></table></table-wrap>"""
    fragments = {
        "table": ("| 811", "| 81 "),
        "link": (
            "[Findings](https://example.test/study)",
            "[Findings](https://example.test/study ",
        ),
        "formula": ("$x+1$", "$x+1 "),
    }

    def change(stage, **kwargs):
        artifacts = save(stage, **kwargs)
        path = stage / "body.md"
        body = path.read_text()
        assert all(body.count(original) == 1 for original, _ in fragments.values())
        if fault in fragments:
            original, broken = fragments[fault]
            # Equal lengths keep all the original section offsets in bounds.
            assert len(original) == len(broken)
            path.write_text(body.replace(original, broken))
        elif fault == "parent":
            index = stage / "sections.json"
            payload = json.loads(index.read_bytes())
            payload["sections"][-1]["parent_id"] = "excluded"
            index.write_text(json.dumps(payload))
        return artifacts

    monkeypatch.setattr(manifest_io, "save_reading_artifacts", change)
    row = paper("--max-tokens", limit, blocks=blocks)
    history = _history(row)["acceptance"]["fidelity"]
    assert row["truncated"] == (limit != "full_text")
    _, current = load_manifest(Path(row["manifest_path"]))
    assert current.acceptance.fidelity.model_dump(mode="json") == history
    if row["truncated"]:
        # A validated short reading is still ineligible for full-text lookup.
        result = _lookup(row, capsys, code=1)
        assert result["status"] == "not_found"
        assert result["lookup"]["fulltext_verified"] is False
    else:
        assert (
            _lookup(row, capsys)["acceptance"]["fidelity"]
            == row["acceptance"]["fidelity"]
        )
    if fault:
        code = (
            "occurrence_invalid" if fault == "parent" else "artifact_semantics_mismatch"
        )
        assert code in history["delivery_issue_codes"]
        assert code in row["acceptance"]["fidelity"]["issue_codes"]
    else:
        assert history["status"] == "passed"


def test_f13_omission_cannot_be_explained_by_an_invented_budget_decision(
    paper, monkeypatch, capsys
):
    from dataclasses import replace

    from paper_fetch.models.schema import TRUNCATION_WARNING

    fetch = fetch_runner.fetch_paper

    def hide(*args, **kwargs):
        env = fetch(*args, **kwargs)
        ledger = env._render_map.decisions
        index = next(i for i, d in enumerate(ledger) if d.text == "Measured α.")
        ledger[index] = replace(
            ledger[index], selected=False, reason="omitted_by_budget"
        )
        env.markdown = env.markdown.replace("Measured α.\n\n", "")
        env.quality.warnings.append(TRUNCATION_WARNING)
        return env

    monkeypatch.setattr(fetch_runner, "fetch_paper", hide)
    row = paper()
    assert row["target_satisfied"]
    report = _history(row)["acceptance"]["fidelity"]
    assert report["status"] == "degraded"
    assert "projection_mismatch" in report["delivery_issue_codes"]
    assert "Measured α." not in Path(row["body_path"]).read_text()
    assert "projection_mismatch" in row["acceptance"]["fidelity"]["issue_codes"]
    miss = _lookup(row, capsys, code=1)
    assert miss["status"] == "not_found"
    assert miss["lookup"] == {
        "fulltext_verified": False,
        "miss_reason": "verification_failed",
    }


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", "invented"),
        ("route", "browser_html"),
        ("resource_id", "absent"),
        ("version", "v0"),
        ("missing_child", None),
    ],
)
def test_f15_template_execution_must_match_the_source_and_its_table(
    paper, comparison, monkeypatch, field, value
):
    from dataclasses import replace

    from tests.support.verification import source_audit
    from tests.support.verification.fidelity import Checks, TemplateCheck, summarize

    run = source_audit._templates

    def wrong_execution(*args):
        executions = run(*args)
        main, child = executions
        assert (main.name, child.name) == ("plos-jats", "table-wrap")
        if field == "missing_child":
            del executions[child]
        else:
            evidence = executions.pop(main)
            executions[replace(main, **{field: value})] = evidence
        return executions

    monkeypatch.setattr(source_audit, "_templates", wrong_execution)
    table = (
        '<table-wrap id="t"><label>Table 1</label><table>'
        "<tbody><tr><td>Sample</td></tr></tbody></table></table-wrap>"
    )
    row = paper("--format", "markdown", blocks=table)
    checks = Checks.from_summary(comparison.source["checks"])
    checks.extend(comparison.delivery)
    report = summarize(
        checks,
        scope="fulltext",
        templates=map(TemplateCheck.model_validate, comparison.source["templates"]),
    )
    assert report.global_gate == "passed"
    assert report.deep_scope.status == "failed_to_run"
    assert report.status == "degraded" and report.coverage_level == "partial"
    parent, child = report.deep_scope.templates
    broken, intact = (child, parent) if field == "missing_child" else (parent, child)
    assert broken.status == "failed_to_run"
    assert broken.issue_codes == ("template_check_incomplete",)
    assert intact.status == "passed"
    assert row["target_satisfied"] and "Sample" in Path(row["body_path"]).read_text()


@pytest.mark.parametrize("category", ["G1", "G2", "G3", "G4"])
def test_f15_missing_source_comparisons_are_detected_before_delivery(
    paper, comparison, category
):
    from tests.support.verification.fidelity import Checks, TemplateCheck, summarize

    paper()
    evidence = comparison.source
    checks = Checks.from_summary(evidence["checks"])
    templates = tuple(map(TemplateCheck.model_validate, evidence["templates"]))
    before = summarize(checks, scope="fulltext", templates=templates)
    assert before.gates[category].status == "passed"
    assert checks.checked.pop(category) > 0
    after = summarize(checks, scope="fulltext", templates=templates)
    assert after.gates[category].status == "failed_to_run"
    assert after.gates[category].issue_codes == ("gate_not_run",)
    assert after.status == "degraded"


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("skip", "failed_to_run"),
        ("partial", "failed_to_run"),
        ("unknown", "not_enabled"),
    ],
)
def test_f15_independent_template_checks_do_not_control_reuse(
    paper,
    monkeypatch,
    capsys,
    mode,
    expected,
    comparison,
):
    from dataclasses import replace

    from tests.support.verification import source_audit
    from tests.support.verification.fidelity import Checks, TemplateCheck, summarize

    identify = source_audit.identify
    with monkeypatch.context() as patch:

        def templates(*args):
            (spec,) = identify(*args)
            if mode == "partial":
                return (spec, replace(spec, name="second-plos-template"))
            if mode == "unknown":
                return (replace(spec, name="unknown", version=None),)
            return (spec,)

        run = source_audit._templates

        def interrupted(*args):
            executions = run(*args)
            if mode in {"skip", "partial"}:
                executions.popitem()
            return executions

        patch.setattr(source_audit, "identify", templates)
        patch.setattr(source_audit, "_templates", interrupted)
        row = paper()
    checks = Checks.from_summary(comparison.source["checks"])
    checks.extend(comparison.delivery)
    deep = summarize(
        checks,
        scope="fulltext",
        templates=(
            TemplateCheck.model_validate(row) for row in comparison.source["templates"]
        ),
    )
    code = "template_not_enabled" if mode == "unknown" else "template_check_incomplete"
    assert deep.deep_scope.status == expected and code in deep.issue_codes
    assert deep.coverage_level == ("global_only" if mode == "unknown" else "partial")
    assert deep.global_gate == "passed"
    report = _history(row)["acceptance"]
    assert row["target_satisfied"] and report["overall"] == "complete"
    assert report["fidelity"]["issue_codes"] == []
    assert "Measured α." in Path(row["body_path"]).read_text()
    assert _lookup(row, capsys)["acceptance"]["fidelity"]["status"] == "passed"
    reused = paper("--reuse-existing")
    assert reused["body_path"] == row["body_path"]
    assert reused["acceptance"]["fidelity"] == row["acceptance"]["fidelity"]


@pytest.mark.parametrize("broken", ["missing_source_issues", "false_coverage", "route"])
def test_f15_f16_history_rejects_incompatible_coverage_or_source_route(
    paper, capsys, broken
):
    receipt = paper()
    path = Path(receipt["manifest_path"])
    data = _history(receipt)
    full = data["acceptance"]["fidelity"]
    if broken == "missing_source_issues":
        del full["source_issue_codes"]
    elif broken == "false_coverage":
        full["coverage_level"] = "global_only"
    else:
        data["fidelity_binding"]["route"] = "browser_html"
    path.write_text(json.dumps(data))
    assert _lookup(receipt, capsys, code=1)["status"] == "not_found"
    fresh = paper("--reuse-existing")
    assert "resumed_from" not in fresh
    assert _history(fresh)["fidelity_binding"]["route"] == "xml"
    assert (
        _lookup(fresh, capsys)["acceptance"]["fidelity"]
        == fresh["acceptance"]["fidelity"]
    )


@pytest.mark.parametrize("lose_source", [False, True])
def test_f16_asset_reassessment_cannot_clear_source_loss(
    paper, capsys, monkeypatch, lose_source
):
    from paper_fetch.delivery import batch_resume
    from paper_fetch.providers.plos import PlosClient
    from paper_fetch.workflow.acceptance.delivery_fidelity import check_reassessment
    from paper_fetch.workflow.acceptance.fidelity import Checks

    build = PlosClient.to_article_model
    source = dict(
        blocks=f'<fig id="g001"><label>Fig 1</label><graphic xlink:href="info:doi/{DOI}.g001"/></fig>',
        image=png_bytes(width=355),
    )

    def damage(*args, **kwargs):
        article = build(*args, **kwargs)
        section = next(s for s in article.sections if s.heading == "Introduction")
        section.segments = section.segments[1:]
        return article

    with monkeypatch.context() as patch:
        if lose_source:
            patch.setattr(PlosClient, "to_article_model", damage)
        old = paper(**source)
    path = Path(old["manifest_path"])
    original = path.read_bytes()
    _, record = load_manifest(path)
    before = record.acceptance
    assert old["target_satisfied"] and before.asset.local == 1
    assert before.overall == ("degraded" if lose_source else "complete")
    assert ("Measured α." in Path(old["body_path"]).read_text()) != lose_source
    assert ("block_missing" in before.fidelity.source_issue_codes) == lose_source
    assert (
        _lookup(old, capsys)["acceptance"]["fidelity"] == old["acceptance"]["fidelity"]
    )
    assessed = batch_resume.reassess_body_requirements(
        before, require_local=True, require_full_size=False
    )
    assert assessed.asset.require_local_body_assets
    assert assessed.fidelity == before.fidelity and assessed.overall == before.overall

    calls = []
    reassess = batch_resume.reassess_body_requirements

    def observe(report, **options):
        calls.append(report)
        return reassess(report, **options)

    monkeypatch.setattr(batch_resume, "reassess_body_requirements", observe)
    current = paper("--reuse-existing", "--require-local-body-assets", **source)
    assert current["acceptance"]["overall"] == "complete"
    assert _history(current)["acceptance"]["asset"]["require_local_body_assets"]
    assert "Measured α." in Path(current["body_path"]).read_text()
    assert (current["body_path"] == old["body_path"]) != lose_source
    assert (before in calls) != lose_source
    _, verified = load_manifest(Path(current["manifest_path"]))
    checks = Checks()
    check_reassessment(
        checks, old=before.fidelity, current=verified.acceptance.fidelity
    )
    assert (
        "fidelity_evidence_incompatible" in checks.codes("projection")
    ) == lose_source
    assert path.read_bytes() == original


def test_f16_missing_source_evidence_cannot_supply_batch_resume_or_fallback(
    paper, tmp_path, capsys, monkeypatch
):
    from paper_fetch.workflow.types import PaperFetchFailure

    fetch = fetch_runner.fetch_paper
    queries = tmp_path / "queries.txt"
    queries.write_text(f"{DOI}\n{DOI}\n")

    def batch(status, *options):
        summary = tmp_path / f"{status}-{options[-1] if options else 0}.json"
        assert (
            cli.main(
                [
                    "fetch",
                    "--output-dir",
                    str(tmp_path),
                    "--query-file",
                    str(queries),
                    "--asset-profile",
                    "none",
                    "--batch-summary",
                    str(summary),
                    *options,
                ]
            )
            == 0
        )
        rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        assert {row["index"] for row in rows} == {1, 2}
        counts = json.loads(summary.read_bytes())
        assert counts["inputs"] == counts["target_satisfied"] == 2
        assert counts["distinct_dois"] == 1
        assert counts["fidelity_status"][status] == 2
        assert "coverage_level" not in counts
        assert counts["snapshot_status"]["not_requested"] == 2
        assert counts["degraded_fulltext"] == (2 if status == "degraded" else 0)
        assert counts["complete_fulltext"] == (2 if status == "passed" else 0)
        return rows

    def incomplete(*args, **kwargs):
        envelope = fetch(*args, **kwargs)
        del envelope.article.source_evidence["checks"]
        return envelope

    def unavailable(*args, **kwargs):
        raise PaperFetchFailure("timeout", "Provider unavailable.", doi=DOI)

    with monkeypatch.context() as patch:
        patch.setattr(fetch_runner, "fetch_paper", incomplete)
        one = paper()
        old = batch("degraded")
    preserved = {}
    for row in [one, *old]:
        assert row["target_satisfied"]
        assert row["acceptance"]["overall"] == "degraded"
        fidelity = _history(row)["acceptance"]["fidelity"]
        assert fidelity["source_issue_codes"] == ["source_evidence_missing"]
        assert fidelity["delivery_issue_codes"] == []
        assert (
            _lookup(row, capsys)["acceptance"]["fidelity"]
            == row["acceptance"]["fidelity"]
        )
        path = Path(row["manifest_path"])
        preserved[path] = path.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(fetch_runner, "fetch_paper", unavailable)
        failure = paper(code=1)
    assert not failure["target_satisfied"]
    assert "archive_fallback" not in failure and not failure["body_path"]
    assert failure["error"]["status"] == "timeout"
    prior = Path(old[0]["manifest_path"]).parents[1].name
    fresh = batch("passed", "--resume-run", prior)
    for row in fresh:
        assert "resumed_from" not in row and "archive_fallback" not in row
        assert row["acceptance"]["overall"] == "complete"
        assert _history(row)["acceptance"]["fidelity"]["issue_codes"] == []
        assert _lookup(row, capsys)["acceptance"]["overall"] == "complete"
    # Once a genuine source and its complete report exist, exactly the same
    # options permit resume without contacting a publisher.
    paper.http.calls.clear()
    approved = Path(fresh[0]["manifest_path"]).parents[1].name
    resumed = batch("passed", "--resume-run", approved)
    assert not paper.http.calls
    by_index = {row["index"]: row for row in fresh}
    for row in resumed:
        prior = by_index[row["index"]]
        previous = _history(prior)
        assert row["body_path"] == prior["body_path"]
        record = _history(row)
        assert record["resumed_from"] == {
            "run_id": approved,
            "record_id": previous["record_id"],
        }
        assert record["acceptance"]["fidelity"] == previous["acceptance"]["fidelity"]
        assert (
            _lookup(row, capsys)["acceptance"]["fidelity"]
            == row["acceptance"]["fidelity"]
        )

    # A failed attempt may now use that same approved archive. Its own failure
    # still belongs to the attempt and can be audited separately.
    with monkeypatch.context() as patch:
        patch.setattr(fetch_runner, "fetch_paper", unavailable)
        recovery = paper()
    chosen = _history(recovery)
    fallback = chosen["archive_fallback"]
    assert fallback["source_run_id"] == approved
    assert chosen["acceptance"]["fidelity"]["status"] == "passed"
    assert recovery["target_satisfied"]
    assert (
        _lookup(recovery, capsys)["acceptance"]["fidelity"]
        == recovery["acceptance"]["fidelity"]
    )
    attempted = json.loads((tmp_path / fallback["attempt_manifest_path"]).read_bytes())
    assert attempted["error"]["status"] == "timeout"
    assert attempted["acceptance"]["fidelity"]["status"] == "not_applicable"
    assert all(path.read_bytes() == data for path, data in preserved.items())


@pytest.mark.parametrize(
    "bounded, requested", [(True, True), (False, True), (False, False)]
)
def test_f17_recorded_redaction_survives_replay_and_unbounded_state_stays_private(
    paper, tmp_path, capsys, caplog, bounded, requested
):
    from html import escape, unescape

    from paper_fetch.delivery.source_snapshot import read_source_snapshot
    from tests.support.fidelity_sources import SICI

    access = "Password: FAKE_PRIVATE. Data." if bounded else "Bearer FAKE_PRIVATE"
    front = f"""<custom-meta-group>
        <custom-meta><meta-name>Preview</meta-name><meta-value>https://example.org/study;jsessionid=FAKE_PRIVATE;lang=en/data</meta-value></custom-meta>
        <custom-meta><meta-name>Instructions</meta-name><meta-value>{access}</meta-value></custom-meta>
        </custom-meta-group>"""
    terms = "Study of the token and password vocabulary. DOI " + SICI
    receipt = paper(
        *(["--save-source-snapshot"] if requested else []),
        front=front,
        text=escape(terms),
    )
    directory = Path(receipt["body_path"]).parent
    assert terms in unescape((directory / "body.md").read_text())
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert b"FAKE_PRIVATE" not in path.read_bytes()
    assert "FAKE_PRIVATE" not in caplog.text
    fidelity = _history(receipt)["acceptance"]["fidelity"]
    assert (
        _lookup(receipt, capsys)["acceptance"]["fidelity"]
        == receipt["acceptance"]["fidelity"]
    )
    if not bounded:
        assert fidelity["snapshot_status"] == (
            "unavailable" if requested else "not_requested"
        )
        assert fidelity["status"] == ("degraded" if requested else "passed")
        assert not list(directory.rglob("article.xml"))
        if requested:
            assert "requested_snapshot_unavailable" in fidelity["issue_codes"]
        return
    assert (
        fidelity["status"] == "passed" and fidelity["snapshot_status"] == "replayable"
    )
    path = Path(receipt["manifest_path"])
    original = path.read_bytes()
    root, record = load_manifest(path)
    bundle, _ = read_source_snapshot(root, record)
    assert b"study;lang=en/data" in bundle.primary
    assert b"Password: [REDACTED]. Data." in bundle.primary
    assert terms in unescape(bundle.primary.decode())
    assert bundle.info["security_redactions"]
    assert (
        cli.main(["reextract", "--manifest", str(path), "--output-dir", str(tmp_path)])
        == 0
    )
    captured = capsys.readouterr()
    assert "FAKE_PRIVATE" not in captured.out + captured.err + caplog.text
    replay = json.loads(captured.out)
    assert replay["acceptance"]["fidelity"]["status"] == "passed"
    assert _history(replay)["acceptance"]["fidelity"]["status"] == "passed"
    assert (
        _lookup(replay, capsys)["acceptance"]["fidelity"]
        == replay["acceptance"]["fidelity"]
    )
    assert (
        Path(replay["body_path"]).read_bytes() == (directory / "body.md").read_bytes()
    )
    assert path.read_bytes() == original


@pytest.mark.parametrize("output_format", ["json", "both"])
def test_f17_successful_export_protects_diagnostic_strings(
    paper, tmp_path, monkeypatch, capsys, output_format
):
    from paper_fetch.tracing import trace_event

    fetch = fetch_runner.fetch_paper

    def capture(*args, **kwargs):
        result = fetch(*args, **kwargs)
        result.article.diagnostics["connection"] = "Authorization: Basic FAKE_PRIVATE"
        result.article.quality.warnings.append(
            "Retry https://example.org/p;jsessionid=FAKE_PRIVATE;lang=en"
        )
        result.article.trace.append(
            trace_event(
                "asset", "attempt", message="Authorization: Bearer FAKE_PRIVATE"
            )
        )
        return result

    monkeypatch.setattr(fetch_runner, "fetch_paper", capture)
    receipt = paper(
        "--format",
        output_format,
        text="The signature of this token remains in the data.",
    )
    record = _history(receipt)
    assert record["acceptance"]["fidelity"]["status"] == "passed"
    assert (
        _lookup(receipt, capsys)["acceptance"]["fidelity"]
        == receipt["acceptance"]["fidelity"]
    )
    export = next(
        a for a in record["output_artifacts"] if a["kind"] == "primary_" + output_format
    )
    saved = json.loads((tmp_path / export["path"]).read_bytes())
    article = saved["article"] if output_format == "both" else saved
    assert "The signature of this token remains in the data." in json.dumps(
        article["sections"]
    )
    assert "Retry https://example.org/p;lang=en" in article["quality"]["warnings"]
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert b"FAKE_PRIVATE" not in path.read_bytes(), path


def test_f17_provider_exception_cannot_publish_credential_values(
    paper, tmp_path, caplog, capsys, monkeypatch
):
    from paper_fetch.failure import FailureDiagnostics
    from paper_fetch.tracing import trace_event
    from paper_fetch.workflow.types import PaperFetchFailure

    def unavailable(*args, **kwargs):
        raise PaperFetchFailure(
            "timeout",
            "At https://example.org/study;jsessionid=FAKE_PRIVATE;lang=en/data",
            warnings=["Authorization: Bearer FAKE_PRIVATE"],
            trace=[trace_event("body", "fixture", message="Bearer FAKE_PRIVATE")],
            diagnostics=FailureDiagnostics(details={"info": "Bearer FAKE_PRIVATE"}),
            doi=DOI,
        )

    monkeypatch.setattr(fetch_runner, "fetch_paper", unavailable)
    receipt = paper("--save-source-snapshot", code=1)
    assert not receipt["target_satisfied"]
    error = _history(receipt)["error"]
    assert error["status"] == "timeout"
    assert error["reason"] == "At https://example.org/study;lang=en/data"
    assert error["reason"] == receipt["error"]["reason"]
    assert not receipt.get("body_path") and not receipt.get("source_snapshot_path")
    miss = _lookup(receipt, capsys, code=1)
    assert miss["status"] == "not_found" and "FAKE_PRIVATE" not in json.dumps(miss)
    assert "FAKE_PRIVATE" not in caplog.text
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert b"FAKE_PRIVATE" not in path.read_bytes()


@pytest.mark.parametrize("fallback", [False, True])
def test_f07_real_rejected_tex_preserves_its_diagnostic_and_same_node_evidence(
    paper, monkeypatch, tmp_path, capsys, fallback, comparison
):
    import shutil

    from tests.paths import REPO_ROOT

    monkeypatch.setattr(
        fetch_runner,
        "build_runtime_env",
        lambda: {
            "PAPER_FETCH_FORMULA_TOOLS_DIR": str(REPO_ROOT / ".formula-tools"),
            "MATHML_TO_LATEX_NODE_BIN": shutil.which("node"),
            "TEXMATH_BIN": shutil.which("texmath") or "texmath",
        },
    )
    original = r"\badcmd{x}"
    tex = f"<tex-math>{original}</tex-math>"
    if fallback:
        tex = f"<alternatives>{tex}<math><mi>x</mi></math></alternatives>"
    row = paper(
        "--format", "both", blocks=f'<disp-formula id="m1">{tex}</disp-formula>'
    )
    record = _history(row)
    files = {a["kind"]: tmp_path / a["path"] for a in record["output_artifacts"]}
    combined = json.loads(files["primary_both"].read_text())
    losses = combined["article"]["quality"]["semantic_losses"]
    (diagnosis,) = losses["formula_diagnostics"]
    assert diagnosis["node_id"] == "m1"
    assert diagnosis["source_tex"] == original
    assert diagnosis["validation_errors"]
    assert diagnosis["valid"] is fallback
    shown = "x" if fallback else original
    assert diagnosis["final_latex"] == shown
    assert bool(diagnosis["backend"]) is fallback
    if fallback:
        assert diagnosis["style_degradations"]
    for body in (files["reading_markdown"].read_text(), combined["markdown"]):
        assert "$$\n" + shown + "\n$$" in body
    report = record["acceptance"]["fidelity"]
    assert report["source_issue_codes"] == ["formula_degraded"]
    assert not report["delivery_issue_codes"]
    assert not comparison.codes("G4") and not comparison.delivery.codes("G5")
    assert "formula_degraded" in row["acceptance"]["fidelity"]["issue_codes"]
    assert (
        _lookup(row, capsys)["acceptance"]["fidelity"] == row["acceptance"]["fidelity"]
    )


def test_index_only_reextract_rediscovers_attachments_without_binary_obligations(
    paper, tmp_path, capsys, monkeypatch
):
    from paper_fetch.cli import reextract

    original = _index_paper(paper)
    monkeypatch.setattr(
        reextract,
        "copy_verified_file",
        lambda *a, **k: pytest.fail("an index request attempted to restore a binary"),
    )
    code = cli.main(
        [
            "reextract",
            "--manifest",
            original["manifest_path"],
            "--output-dir",
            str(tmp_path / "replay"),
        ]
    )
    captured = capsys.readouterr()
    assert code == 0, captured
    replay = json.loads(captured.out)
    for row in (original, replay):
        record = _history(row)
        assert record["request"]["parameters"]["supplementary_operation"] == "index"
        assert not record["acceptance"]["fidelity"]["delivery_issue_codes"]
        objects = json.loads(Path(row["object_index_path"]).read_bytes())
        assert not objects["media_files"]
        assert {"figure", "attachment"} <= {o["kind"] for o in objects["objects"]}
        assert "S1 Dataset" in Path(row["supplementary_index_path"]).read_text()
        assert not any(a["kind"] == "local_asset" for a in record["output_artifacts"])


@pytest.mark.parametrize("fault", [None, "as_html", "missing"])
def test_f16_xml_round_trip_cannot_relabel_its_verified_source(
    paper, capsys, monkeypatch, fault
):
    from paper_fetch.models.codec import envelope_from_payload

    fetch = fetch_runner.fetch_paper

    def round_trip(*args, **kwargs):
        envelope = fetch(*args, **kwargs)
        fields = json.loads(json.dumps(envelope.to_dict()))
        content = fields["article"]
        assert content["source_evidence"]["route"] == "xml"
        assert content["source_evidence"]["representation"] == "xml"
        if fault == "missing":
            del content["source_evidence"]["representation"]
        assert content["route_kind"] == fields["acquisition"]["representation"] == "xml"
        assert content["object_registry"]["route_kind"] == "xml"
        if fault == "as_html":
            content["route_kind"] = content["object_registry"]["route_kind"] = "html"
            fields["acquisition"]["representation"] = "html"
            fields["markdown"] = fields["markdown"].replace(
                'representation: "xml"', 'representation: "html"'
            )
        return envelope_from_payload(fields)

    with monkeypatch.context() as patch:
        patch.setattr(fetch_runner, "fetch_paper", round_trip)
        receipt = paper("--format", "both")
    record = _history(receipt)
    report = record["acceptance"]
    kind = "html" if fault == "as_html" else "xml"
    assert record["fidelity_binding"]["route"] == "xml"
    assert report["provenance"]["acquisition"]["representation"] == kind
    assert (
        json.loads(Path(receipt["object_index_path"]).read_bytes())["route_kind"]
        == kind
    )
    assert f'representation: "{kind}"' in Path(receipt["body_path"]).read_text()
    assert receipt["target_satisfied"]
    fidelity = report["fidelity"]
    assert "artifact_semantics_mismatch" not in fidelity["delivery_issue_codes"]
    if fault:
        if fault == "as_html":
            code = "fidelity_evidence_incompatible"
            assert code in fidelity["delivery_issue_codes"]
        else:
            code = "source_evidence_missing"
            assert code in fidelity["source_issue_codes"]
            diagnostics = Path(receipt["manifest_path"]).with_name("diagnostics.json")
            evidence = json.loads(diagnostics.read_bytes())["fidelity"]
            assert "representation" not in evidence["source"]
            assert evidence["delivery"]["delivery_verified"]
        assert (
            fidelity["status"] == "degraded"
            and code in receipt["acceptance"]["fidelity"]["issue_codes"]
        )
        assert report["overall"] == "degraded"
    else:
        assert report["overall"] == "complete"
    assert (
        _lookup(receipt, capsys)["acceptance"]["fidelity"]
        == receipt["acceptance"]["fidelity"]
    )
    fresh = paper("--format", "both", "--reuse-existing")
    assert (fresh["body_path"] == receipt["body_path"]) == (fault is None)
    assert _history(fresh)["acceptance"]["overall"] == "complete"


def test_f15_passing_report_cannot_replace_missing_source_checks(
    paper, monkeypatch, capsys
):
    from paper_fetch.manifest import parse_manifest_record, update_delivery

    fetch = fetch_runner.fetch_paper

    def incomplete(*args, **kwargs):
        envelope = fetch(*args, **kwargs)
        del envelope.article.source_evidence["checks"]["issues"]
        return envelope

    with monkeypatch.context() as patch:
        patch.setattr(fetch_runner, "fetch_paper", incomplete)
        partial = paper()
    previous = parse_manifest_record(_history(partial))
    assert previous.acceptance.fidelity.status == "degraded"
    assert "source_evidence_missing" in previous.acceptance.fidelity.source_issue_codes
    assert _lookup(partial, capsys)["acceptance"]["overall"] == "degraded"
    current = paper()
    passed = parse_manifest_record(_history(current))
    assert passed.acceptance.fidelity.status == "passed"
    assert passed.acceptance.overall == "complete"
    assert (
        previous.fidelity_binding.source_digest == passed.fidelity_binding.source_digest
    )
    assert (
        Path(partial["body_path"]).read_bytes()
        == Path(current["body_path"]).read_bytes()
    )

    # Preserve this attempt's own files and request. A well-formed, freshly
    # bound summary from the successful sibling cannot replace executed checks.
    promoted = update_delivery(previous, acceptance=passed.acceptance)
    parse_manifest_record(promoted.to_dict())
    path = Path(partial["manifest_path"])
    path.write_text(promoted.model_dump_json())
    with pytest.raises(
        ValueError, match="Delivery evidence differs from the retained report"
    ):
        load_manifest(path)
    assert _lookup(partial, capsys, code=1)["status"] == "not_found"
    reused = paper("--reuse-existing")
    assert reused["body_path"] == current["body_path"]


@pytest.mark.parametrize(
    "target", [None, "body.md", "objects.json", "diagnostics.json", "both", "stdout"]
)
def test_f17_frozen_publication_refuses_reintroduced_credentials(
    paper, tmp_path, monkeypatch, capsys, caplog, target
):
    from dataclasses import replace

    original = manifest_io.save_reading_artifacts
    freeze = manifest_io.freeze_exports
    marker = "FAKE_PRIVATE"

    def inject(stage, **kwargs):
        specs = original(stage, **kwargs)
        if kwargs["envelope"] is not None and target in {
            "body.md",
            "objects.json",
            "diagnostics.json",
        }:
            path = stage / target
            if target == "body.md":
                path.write_text(path.read_text() + "\n\nPassword: " + marker + ".\n")
            else:
                data = json.loads(path.read_bytes())
                data["extra"] = (
                    "https://example.org/m;jsessionid=" + marker + ";lang=en"
                )
                path.write_text(json.dumps(data))
        return specs

    def tamper(*args, **kwargs):
        envelope, exports = freeze(*args, **kwargs)
        if target in {"both", "stdout"}:
            (wire,) = exports
            assert b"Measured" in wire.body
            changed = wire.body.replace(b"Measured", b"Bearer " + marker.encode())
            exports = [replace(wire, body=changed)]
        return envelope, exports

    monkeypatch.setattr(manifest_io, "save_reading_artifacts", inject)
    monkeypatch.setattr(manifest_io, "freeze_exports", tamper)
    statement = "Measured vegetation is the direct bearer of drought stress."
    output = paper(
        "--format",
        "both",
        *(["--output", "-"] if target == "stdout" else []),
        text=statement,
        blocks='<preformat>{"user": ""}</preformat>',
        code=int(bool(target)),
        receipt=False,
    )
    (manifest,) = tmp_path.glob(".paper-fetch-results/*/1/manifest.json")
    receipt = json.loads(manifest.with_name("receipt.json").read_bytes())
    record = _history(receipt)
    if target:
        assert not receipt["target_satisfied"] and not receipt["body_path"]
        assert not receipt["output_paths"] and "Measured" not in output
        assert (
            record["error"]["reason"] == "Publication rejected due to unsafe content."
        )
        assert not list(tmp_path.rglob("body.md"))
        assert _lookup(receipt, capsys, code=1)["status"] == "not_found"
    else:
        assert record["acceptance"]["overall"] == "complete"
        body = Path(receipt["body_path"]).read_text()
        assert statement in body and '{"user": ""}' in body
        assert _lookup(receipt, capsys)["acceptance"]["overall"] == "complete"
    assert marker not in output + caplog.text
    assert all(
        marker.encode() not in p.read_bytes()
        for p in tmp_path.rglob("*")
        if p.is_file()
    )


@pytest.mark.parametrize(
    "case", ["deposition", "other_site", "other_path", "session", "extra"]
)
def test_f17_deposition_link_keeps_only_public_query_fields(
    paper, tmp_path, capsys, caplog, case
):
    from html import escape, unescape

    from paper_fetch.delivery.source_snapshot import read_source_snapshot

    host = "mirror.example.test" if case == "other_site" else "www.ccdc.cam.ac.uk"
    path = "structures/other" if case == "other_path" else "structures/search"
    source = f"https://{host}/{path}?pid=ccdc:1017661&issn=2041-6520&id=doi:10.1039/c4sc02365j"
    suffix = "&page=2" if case == "extra" else ""
    private = "&sid=FAKE_PRIVATE" if case == "session" else "&sid=RSCJ"
    raw = source + private + suffix
    expected = raw if case == "deposition" else source + suffix
    record = paper(
        "--save-source-snapshot",
        text=f'Data <ext-link xlink:href="{escape(raw)}">deposition</ext-link> at {escape(raw)} and its source.',
    )
    manifest = Path(record["manifest_path"])
    original = manifest.read_bytes()
    root, parsed = load_manifest(manifest)
    bundle, _ = read_source_snapshot(root, parsed)
    saved = unescape(bundle.primary.decode())
    assert saved.count(expected) == 2
    assert f'="{expected}"' in saved and f" at {expected} and its source." in saved
    assert bool(bundle.info.get("security_redactions")) == (case != "deposition")
    assert (
        cli.main(
            ["reextract", "--manifest", str(manifest), "--output-dir", str(tmp_path)]
        )
        == 0
    )
    captured = capsys.readouterr()
    assert "FAKE_PRIVATE" not in captured.out + captured.err + caplog.text
    replay = json.loads(captured.out)
    for receipt in (record, replay):
        fidelity = _history(receipt)["acceptance"]["fidelity"]
        summary = receipt["acceptance"]["fidelity"]
        assert summary == _lookup(receipt, capsys)["acceptance"]["fidelity"]
        assert summary == {key: fidelity[key] for key in summary}
        assert fidelity["status"] == "passed"
        assert (
            not fidelity["delivery_issue_codes"] and not fidelity["source_issue_codes"]
        )
        text = unescape(Path(receipt["body_path"]).read_text())
        assert f"[deposition]({expected}) at {expected} and its source." in text
    assert manifest.read_bytes() == original
    for artifact in tmp_path.rglob("*"):
        if artifact.is_file():
            assert b"FAKE_PRIVATE" not in artifact.read_bytes()


@pytest.mark.parametrize("padding", [None, "before", "between", "after"])
def test_f13_inflated_prose_cost_cannot_hide_a_paragraph_or_following_code(
    paper, monkeypatch, capsys, padding, comparison
):
    from dataclasses import replace

    from paper_fetch.models import render

    measured = "Measured α."
    code = 'if signal:\n    yield "  measured  "'
    original = render.render_section_segments

    def inflate(part):
        if part.text != measured:
            return part
        extra = " " * 2000
        text = {
            "before": extra + measured,
            "between": measured.replace(" ", extra),
            "after": measured + extra,
        }[padding]
        return replace(part, text=text)

    if padding:

        def inflated_segments(blocks, resolve):
            return map(inflate, original(blocks, resolve))

        monkeypatch.setattr(render, "render_section_segments", inflated_segments)
    row = paper(
        "--max-tokens",
        "200",
        "--format",
        "both",
        text=measured,
        blocks=f'<preformat language="python">{code}</preformat>',
    )
    assert row["truncated"] and row["target_satisfied"]
    body = Path(row["body_path"]).read_text()
    assert PADDING.strip() not in body and "Last observation." in body
    if padding:
        assert measured not in body and code not in body
        assert "projection_mismatch" in comparison.delivery.codes("G6")
    else:
        assert f"{measured}\n\n```python\n{code}\n```" in body
        assert not comparison.delivery.codes("G6")
        assert row["acceptance"]["fidelity"]["status"] == "passed"
    assert _lookup(row, capsys, code=1)["status"] == "not_found"


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "owner",
        "heading",
        "url",
        "source_url",
        "original_url",
        "path",
        "anchor",
        "removed",
        "duplicated",
    ],
)
def test_f10_article_assets_must_refer_to_the_exact_acquisition(
    paper, capsys, monkeypatch, tmp_path, fault
):
    from paper_fetch.providers.plos import PlosClient

    figure = f"""<fig id="g001"><label>Fig 1</label><caption><p>Observed intensity.</p></caption>
    <graphic xlink:href="info:doi/{DOI}.g001"/></fig>"""
    build = PlosClient.to_article_model

    def change(*args, **kwargs):
        article = build(*args, **kwargs)
        (asset,) = article.assets
        if not asset.path:
            return article
        if fault == "owner":
            asset.object_id = "bad-owner"
        elif fault == "heading":
            asset.heading = "Fig 2"
        elif fault == "url":
            asset.url = "https://example.test/wrong.png"
        elif fault == "source_url":
            asset.source_url = "https://example.test/other.png"
        elif fault == "original_url":
            assert asset.original_url
            asset.original_url = None
        elif fault == "path":
            asset.path = str(tmp_path / "unrelated.png")
        elif fault == "anchor":
            asset.anchor_key = "another-control"
        elif fault == "removed":
            article.assets.clear()
        elif fault == "duplicated":
            article.assets.append(asset)
        return article

    monkeypatch.setattr(PlosClient, "to_article_model", change)
    payload = png_bytes()
    receipt = paper("--format", "both", blocks=figure, image=payload)
    report = _history(receipt)["acceptance"]
    stored = json.loads(Path(receipt["object_index_path"]).read_bytes())
    (media,) = stored["media_files"]
    (obj,) = stored["objects"]
    (rep,) = obj["representations"]
    assert media["media_id"] == rep["media_id"]
    assert (tmp_path / media["path"]).read_bytes() == payload
    assert Path(media["path"]).name in Path(receipt["body_path"]).read_text()
    export = next(Path(f) for f in receipt["output_paths"] if f.endswith(".both.json"))
    assets = json.loads(export.read_bytes())["article"]["assets"]
    assert len(assets) == {"removed": 0, "duplicated": 2}.get(fault, 1)
    if assets:
        assert assets[0]["object_id"] == (
            "bad-owner" if fault == "owner" else obj["object_id"]
        )
    if fault == "path":
        assert assets[0]["path"].endswith("unrelated.png")
    elif fault == "anchor":
        assert assets[0]["anchor_key"] == "another-control"
    elif fault == "heading":
        assert assets[0]["heading"] == "Fig 2"
    elif fault == "url":
        assert assets[0]["url"] == "https://example.test/wrong.png"
    elif fault == "source_url":
        assert assets[0]["source_url"] == "https://example.test/other.png"
    elif fault == "original_url":
        assert not assets[0].get("original_url")
    if fault:
        assert report["overall"] == "degraded"
        code = (
            "artifact_semantics_mismatch"
            if fault in {"owner", "anchor", "heading", "duplicated"}
            else "media_evidence_missing"
        )
        assert code in report["fidelity"]["delivery_issue_codes"]
        if fault in {"owner", "anchor", "heading", "removed", "duplicated"}:
            assert (
                "object_binding_unresolved"
                in report["fidelity"]["delivery_issue_codes"]
            )
        assert code in receipt["acceptance"]["fidelity"]["issue_codes"]
    else:
        assert report["overall"] == "complete"
    assert (
        _lookup(receipt, capsys)["acceptance"]["fidelity"]
        == receipt["acceptance"]["fidelity"]
    )


def test_manifest_schema_requires_separate_source_and_delivery_proofs(paper):
    from jsonschema import Draft202012Validator
    from pydantic import ValidationError

    from paper_fetch.manifest import (
        generated_manifest_record_json_schema,
        parse_manifest_record,
    )

    record = _history(paper())
    validator = Draft202012Validator(generated_manifest_record_json_schema())
    validator.validate(record)
    report = record["acceptance"]["fidelity"]
    assert report == {
        "scope": "fulltext",
        "status": "passed",
        "source_issue_codes": [],
        "delivery_issue_codes": [],
        "issue_codes": [],
        "snapshot_status": "not_requested",
    }
    for name in sorted(report):
        existing = report.pop(name)
        (error,) = validator.iter_errors(record)
        assert error.validator == "required" and name in error.message
        with pytest.raises(ValidationError):
            parse_manifest_record(record)
        report[name] = existing
    report["gates"] = {}
    (error,) = validator.iter_errors(record)
    assert error.validator == "additionalProperties"
    with pytest.raises(ValidationError):
        parse_manifest_record(record)


@pytest.mark.parametrize(("schema", "acceptance", "revision"), [(5, 3, 48), (6, 4, 52)])
def test_f18_warm_cache_rejects_legacy_output_but_retains_its_original_source(
    paper, tmp_path, capsys, schema, acceptance, revision
):
    from paper_fetch.delivery.archive import ArchiveIndex
    from paper_fetch.targeted_assets import context_from_manifest

    fixture = dict(
        blocks=f"""<fig id="g001"><label>Fig 1</label><caption><p>Observed intensity.</p></caption>
            <graphic xlink:href="info:doi/{DOI}.g001"/></fig>""",
        image=png_bytes(),
    )
    original = paper("--save-source-snapshot", **fixture)
    manifest = Path(original["manifest_path"])
    body = Path(original["body_path"])
    archive = ArchiveIndex(tmp_path)
    assert len(archive.candidates(doi=DOI)) == 1

    # Keep all original source members. A stale reading and its own digest
    # disagree with the XML, including in a previously opened archive.
    stale = body.read_bytes().replace(b"Measured", b"Archived")
    assert "Archived α." in stale.decode()
    body.write_bytes(stale)
    history = _history(original)
    history.update(schema_version=schema, extraction_revision=revision)
    history.pop("fidelity_binding")
    history["acceptance"]["schema_version"] = acceptance
    history["acceptance"].pop("fidelity")
    reading = next(
        a for a in history["output_artifacts"] if a["kind"] == "reading_markdown"
    )
    reading.update(size=len(stale), sha256=sha256(stale).hexdigest())
    manifest.write_text(json.dumps(history))
    preserved = {p: p.read_bytes() for p in manifest.parent.rglob("*") if p.is_file()}

    paper.http.calls.clear()
    assert not archive.candidates(doi=DOI)
    assert not ArchiveIndex(tmp_path).candidates(doi=DOI)
    assert _lookup(original, capsys, code=1)["status"] == "not_found"
    with pytest.raises(ValueError):
        context_from_manifest(manifest)
    assert (
        cli.main(
            [
                "reextract",
                "--manifest",
                str(manifest),
                "--output-dir",
                str(tmp_path / "new"),
            ]
        )
        == 0
    )
    replay = json.loads(capsys.readouterr().out)
    assert not paper.http.calls
    verified = _history(replay)
    assert verified["acquired_at"] == history["acquired_at"]
    assert verified["reextracted_from"]["record_id"] == history["record_id"]
    assert verified["acceptance"]["fidelity"]["status"] == "passed"
    assert "Measured α." in Path(replay["body_path"]).read_text()
    assert (
        _lookup(replay, capsys)["acceptance"]["fidelity"]
        == replay["acceptance"]["fidelity"]
    )

    # A new acquisition cannot overwrite a primary file based on the old
    # manifest. It nevertheless leaves independently verified reading files.
    fresh = paper("--reuse-existing", "--save-source-snapshot", **fixture, code=1)
    assert paper.http.calls and "resumed_from" not in fresh
    assert fresh["error"]["status"] == "output_conflict"
    assert "Measured α." in Path(fresh["body_path"]).read_text()
    assert all(p.read_bytes() == data for p, data in preserved.items())


@pytest.mark.parametrize(
    ("fault", "code"),
    [
        (None, None),
        ("missing_digest", "source_evidence_missing"),
        ("wrong_digest", "fidelity_evidence_incompatible"),
        ("missing_checks", "source_evidence_missing"),
        ("missing_issues", "source_evidence_missing"),
        ("missing_primary", "source_evidence_missing"),
        ("wrong_resource", "fidelity_evidence_incompatible"),
        ("wrong_route", "fidelity_evidence_incompatible"),
        ("wrong_version", "fidelity_evidence_incompatible"),
        ("prototype_templates", "fidelity_evidence_incompatible"),
        ("prototype_checked", "fidelity_evidence_incompatible"),
        ("unknown_loss", "unresolved_region"),
    ],
)
def test_f15_source_evidence_must_precede_delivery_comparisons(
    paper, monkeypatch, capsys, comparison, fault, code
):
    from paper_fetch.manifest import eligible_record, parse_manifest_record

    table = (
        '<table-wrap id="t"><label>Table 1</label><table>'
        "<tbody><tr><td>Sample</td></tr></tbody></table></table-wrap>"
    )
    get = fetch_runner.fetch_paper

    def inject(*args, **kwargs):
        result = get(*args, **kwargs)
        evidence = result.article.source_evidence
        assert evidence["checks"] == {"issues": []}
        assert "templates" not in evidence
        if fault == "missing_digest":
            del evidence["source_digest"]
        elif fault == "wrong_digest":
            evidence["source_digest"] = "0" * 64
        elif fault == "missing_primary":
            del evidence["resource_digests"]["primary"]
        elif fault == "wrong_resource":
            evidence["resource_digests"]["primary"] = "0" * 64
        elif fault == "missing_checks":
            del evidence["checks"]
        elif fault == "missing_issues":
            del evidence["checks"]["issues"]
        elif fault == "wrong_route":
            evidence["route"] = "browser_html"
        elif fault == "wrong_version":
            evidence["revision"] -= 1
        elif fault == "prototype_templates":
            evidence["templates"] = comparison.source["templates"]
        elif fault == "prototype_checked":
            evidence["checks"]["checked"] = {"G1": 1}
        elif fault == "unknown_loss":
            evidence["checks"]["issues"].append(
                dict(
                    stage="source",
                    code="unresolved_region",
                    source="primary",
                    target="t",
                )
            )
        return result

    with monkeypatch.context() as patch:
        patch.setattr(fetch_runner, "fetch_paper", inject)
        row = paper("--format", "markdown", blocks=table)
    assert [
        (item["template"], item["status"]) for item in comparison.source["templates"]
    ] == [("plos-jats", "passed"), ("table-wrap", "passed")]
    for gate in ("G1", "G2", "G3", "G4"):
        assert comparison.source["checks"]["checked"][gate] > 0
        assert not comparison.codes(gate)
    retained = _history(row)
    report = retained["acceptance"]
    fidelity = report["fidelity"]
    assert row["target_satisfied"] and "Sample" in Path(row["body_path"]).read_text()
    assert report["overall"] == ("degraded" if fault else "complete")
    assert fidelity["source_issue_codes"] == ([code] if fault else [])
    assert not fidelity["delivery_issue_codes"]
    assert eligible_record(parse_manifest_record(retained)) is (fault is None)
    assert (
        _lookup(row, capsys)["acceptance"]["fidelity"] == row["acceptance"]["fidelity"]
    )
    fresh = paper("--format", "markdown", "--reuse-existing", blocks=table)
    assert ("resumed_from" in fresh) is (fault is None)
    assert _history(fresh)["acceptance"]["overall"] == "complete"

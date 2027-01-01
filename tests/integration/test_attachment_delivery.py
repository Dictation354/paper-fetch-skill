"""Original controls through fetch, frozen delivery, lookup and historical replay."""

import json
from hashlib import sha256
from pathlib import Path

import pytest

from paper_fetch import cli
from paper_fetch.delivery import manifest_io
from paper_fetch.providers import _springer_assets
from tests.support.jats_delivery import history
from tests.support.springer_delivery import (
    BASE,
    CELL_IMAGE_URL,
    FILES,
    MATERIALS,
    TABLE_HTML,
    TABLE_URL,
    cell_material,
    material_control,
    report_for,
)
from tests.support.springer_delivery import nature as nature
from tests.support.wiley_page_assets import png_bytes


@pytest.mark.parametrize("target", ["paper", "supplementary"])
@pytest.mark.parametrize("case", ["download", "index", "empty", "peer_review_only"])
def test_f14_verified_controls_and_eligible_empty_inventories(
    nature, capsys, target, case
):
    empty = case in {"empty", "peer_review_only"}
    controls = {
        "empty": "",
        "peer_review_only": material_control(1, "data-1.csv", "Peer Review File"),
    }.get(case, MATERIALS)
    operation = "index" if case == "index" else "download"
    unavailable = empty and target == "supplementary"
    row = nature(target, operation=operation, materials=controls, code=int(unavailable))
    report = report_for(row, capsys, unavailable=unavailable)
    assert report["fidelity"]["status"] == "passed"
    summary = report["asset"]["supplementary"]
    assert summary["discovery_complete"] and summary["discovery_status"] == (
        case if empty else "complete"
    )
    assert summary["discovered"] == (0 if empty else len(FILES))
    assert summary["operation"] == operation
    assert summary["local"] == (len(FILES) if case == "download" else 0)
    requests = [c for c in nature.http.calls if c["url"].startswith(BASE)]
    if case != "download":
        assert not requests
    assert sorted(c["url"] for c in requests if c["method"] == "GET") == (
        [BASE + n for n in FILES] if case == "download" else []
    )
    objects = json.loads(Path(row["object_index_path"]).read_bytes())
    assert len(objects["media_files"]) == summary["local"]
    assert len(objects["objects"]) == summary["discovered"]
    if empty:
        assert not Path(row["supplementary_index_path"]).read_text().strip()
    if not empty:
        index = Path(row["supplementary_index_path"]).read_text()
        positions = [index.index(name) for name in FILES]
        assert positions == sorted(positions)
    if target == "paper" and case == "peer_review_only":
        body = Path(row["body_path"]).read_text()
        assert "Measurements from station 1." in body and "Peer Review File" not in body


@pytest.mark.parametrize("target", ["paper", "supplementary"])
@pytest.mark.parametrize("fault", ["csv", "mp4", "empty"])
def test_f14_omitted_file_control_blocks_claim_of_complete_discovery(
    nature, capsys, monkeypatch, target, fault
):
    discover = _springer_assets.springer_material_assets

    def omit(*args, **kwargs):
        rows = discover(*args, **kwargs)
        assert len(rows) == 5
        return [a for a in rows if fault != "empty" and not a["url"].endswith(fault)]

    monkeypatch.setattr(_springer_assets, "springer_material_assets", omit)
    row = nature(target, code=1)
    report = report_for(
        row, capsys, unavailable=target == "supplementary" and fault == "empty"
    )
    evidence = report["fidelity"]
    assert "source_entry_missing" in evidence["issue_codes"]
    assert "object_missing" in evidence["issue_codes"]
    assert "discovery_incomplete" in evidence["issue_codes"]
    assert report["asset"]["supplementary"]["discovery_status"] == "incomplete"
    expected = [name for name in FILES if fault != "empty" and not name.endswith(fault)]
    objects = json.loads(Path(row["object_index_path"]).read_bytes())
    index = Path(row["supplementary_index_path"]).read_text()
    assert [name for name in FILES if BASE + name in index] == expected
    assert [
        Path(o["supplementary"]["path"]).name for o in objects["objects"]
    ] == expected
    assert report["asset"]["supplementary"]["discovered"] == len(expected)


@pytest.mark.parametrize("target", ["paper", "supplementary"])
@pytest.mark.parametrize("fault", ["absent", "corrupt", "wrong_type"])
def test_f14_missing_or_invalid_attachment_fails_both_targets(
    nature, capsys, monkeypatch, tmp_path, target, fault
):
    save = manifest_io.save_reading_artifacts

    def damage(stage, **kwargs):
        artifacts = save(stage, **kwargs)
        materials = kwargs["envelope"].supplementary
        path = Path(materials.assets[-1]["path"])
        assert path.read_bytes() == FILES["movie.mp4"][0]
        if fault == "absent":
            path.unlink()
        elif fault == "corrupt":
            path.write_bytes(b"")
        else:
            path.write_bytes(FILES["data-1.csv"][0])
        return artifacts

    monkeypatch.setattr(manifest_io, "save_reading_artifacts", damage)
    row = nature(target, code=1)
    report = report_for(row, capsys)
    evidence = report["fidelity"]
    assert "media_evidence_missing" in evidence["delivery_issue_codes"]
    assert "supplementary_not_archived" in evidence["issue_codes"]
    assert report["asset"]["supplementary"]["local"] == 4
    objects = json.loads(Path(row["object_index_path"]).read_bytes())
    assert (
        report["asset"]["supplementary"]["discovered"] == len(objects["objects"]) == 5
    )
    index = Path(row["supplementary_index_path"]).read_text()
    assert all(BASE + name in index for name in FILES)
    for obj, name in zip(objects["objects"], FILES, strict=True):
        path = tmp_path / obj["supplementary"]["path"]
        assert path.name == name
        if name != "movie.mp4":
            assert path.read_bytes() == FILES[name][0]
        elif fault == "absent":
            assert not path.exists()
        else:
            assert path.read_bytes() == (
                b"" if fault == "corrupt" else FILES["data-1.csv"][0]
            )


@pytest.mark.parametrize("target", ["paper", "supplementary"])
def test_f12_attachment_ranges_must_own_their_actual_index_line(
    nature, capsys, monkeypatch, target
):
    save = manifest_io.save_reading_artifacts

    def exchange(stage, **kwargs):
        artifacts = save(stage, **kwargs)
        path = stage / "objects.json"
        index = json.loads(path.read_bytes())
        first, second = (
            next(o for o in obj["occurrences"] if o["artifact"] == "supplementary.md")
            for obj in index["objects"][:2]
        )
        data = (stage / "supplementary.md").read_bytes()
        for position, name in ((first, b"data-1.csv"), (second, b"data-2.csv")):
            assert name in data[position["start_byte"] : position["end_byte"]]
        for key in ("start_byte", "end_byte", "start_line", "end_line"):
            first[key], second[key] = second[key], first[key]
        path.write_text(json.dumps(index))
        return artifacts

    monkeypatch.setattr(manifest_io, "save_reading_artifacts", exchange)
    row = nature(target)
    assert (
        "occurrence_invalid"
        in report_for(row, capsys)["fidelity"]["delivery_issue_codes"]
    )


@pytest.mark.parametrize(
    "fault", [None, "omitted_csv", "missing_mp4", "missing_child", "unlisted_child"]
)
def test_f18_reextract_rebuilds_legacy_inventory_and_verifies_original_members(
    nature, capsys, tmp_path, fault
):
    row = nature(blocks=TABLE_HTML, extra=("--save-source-snapshot",))
    manifest = Path(row["manifest_path"])
    old = history(row)
    assert report_for(row, capsys) == old["acceptance"]
    assert old["acceptance"]["overall"] == "complete"
    proof = next(a for a in old["output_artifacts"] if a["kind"] == "source_snapshot")
    snapshot = tmp_path / proof["path"]
    info = json.loads(snapshot.read_bytes())
    info["schema_version"] = 1
    if fault == "omitted_csv":
        info["asset_bindings"] = [
            a for a in info["asset_bindings"] if not str(a.get("path")).endswith(".csv")
        ]
    if fault == "missing_mp4":
        movie = next(
            a for a in info["asset_bindings"] if str(a.get("path")).endswith(".mp4")
        )
        (tmp_path / movie["path"]).unlink()
    if fault in ("missing_child", "unlisted_child"):
        child = next(
            a for a in old["output_artifacts"] if a["kind"] == "source_subresource"
        )
        (tmp_path / child["path"]).unlink()
        if fault == "unlisted_child":
            info["members"].pop("subresources/" + Path(child["path"]).name)
            old["output_artifacts"].remove(child)
            info["parameters"].pop("tables")
    old.update(schema_version=5, extraction_revision=48, tool_version="9.1.0")
    old["acceptance"]["schema_version"] = 3
    snapshot.write_text(json.dumps(info))
    proof.update(
        size=snapshot.stat().st_size, sha256=sha256(snapshot.read_bytes()).hexdigest()
    )
    manifest.write_text(json.dumps(old))
    original = {p: p.read_bytes() for p in manifest.parent.rglob("*") if p.is_file()}
    nature.http.calls.clear()
    code = cli.main(
        [
            "reextract",
            "--manifest",
            str(manifest),
            "--output-dir",
            str(tmp_path / "new"),
        ]
    )
    captured = capsys.readouterr()
    assert not nature.http.calls
    assert {
        p: p.read_bytes() for p in manifest.parent.rglob("*") if p.is_file()
    } == original
    if fault == "missing_child":
        assert code and not captured.out
        assert (
            "Source snapshot verification failed for subresources/table-001.html"
            in captured.err
        )
        assert not list((tmp_path / "new").rglob("manifest.json"))
        return
    expected = {"omitted_csv": 1, "missing_mp4": 4}.get(fault, 5)
    assert code == int(expected < 5)
    replay = json.loads(captured.out)
    new = history(replay)
    assert new["acquired_at"] == old["acquired_at"]
    assert new["reextracted_from"] == {
        "run_id": old["run_id"],
        "record_id": old["record_id"],
        "snapshot_sha256": proof["sha256"],
        "extraction_revision": 48,
        "overall": "complete",
    }
    report = report_for(replay, capsys)
    inventory = report["asset"]["supplementary"]
    assert inventory["discovered"] == len(FILES) and inventory["local"] == expected
    assert all(
        name in Path(replay["supplementary_index_path"]).read_text() for name in FILES
    )
    evidence = report["fidelity"]
    if expected < 5:
        assert "media_evidence_missing" in evidence["delivery_issue_codes"]
        assert "supplementary_not_archived" in evidence["issue_codes"]
    elif fault == "unlisted_child":
        assert "table_body_missing" in evidence["issue_codes"]
        assert "requested_snapshot_unavailable" in evidence["issue_codes"]
    else:
        assert report["overall"] == "complete"
        assert "| A" in Path(replay["body_path"]).read_text()


@pytest.mark.parametrize("target", ["paper", "supplementary"])
@pytest.mark.parametrize(
    ("state", "fault"),
    [
        ("acquired", None),
        ("failed", None),
        ("not_requested", None),
        ("shared", None),
        ("failed", "duplicate"),
        ("shared", "merge"),
    ],
)
def test_f10_viewer_identity_survives_status_and_shared_response(
    nature, capsys, monkeypatch, target, state, fault
):
    """The viewer endpoint identifies a response. Each source figure owns a table."""
    from tests.support._paper_fetch_support import http_response
    from tests.support.springer_delivery import DOI, GRID, TABLE_URL

    first = TABLE_HTML.replace("Table 1", "Extended Data Table 1")
    controls = [first]
    if state == "shared":
        controls.append(first.replace("table-2", "table-3").replace("Tab2", "Tab3"))
    materials = "".join(
        f'<div data-test="supp-item" class="c-article-supplementary__item">{html}</div>'
        for html in controls
    )
    nature.http.responses[TABLE_URL] = (
        http_response(TABLE_URL, b"Bad gateway", "text/plain", status_code=502)
        if state == "failed"
        else http_response(
            TABLE_URL, GRID.replace(b"Table 1", b"Extended Data Table 1"), "text/html"
        )
    )
    save = manifest_io.save_reading_artifacts

    def damage(stage, **options):
        specs = save(stage, **options)
        path = stage / "objects.json"
        index = json.loads(path.read_text())
        objects = index["objects"]
        if fault == "duplicate":
            assert len(objects) == 1
            objects.append({**objects[0], "object_id": "obj_" + "f" * 24})
        else:
            assert len(objects) == 2
            objects.pop()
        path.write_text(json.dumps(index))
        return specs

    if fault:
        monkeypatch.setattr(manifest_io, "save_reading_artifacts", damage)
    receipt = nature(
        target,
        materials=materials,
        extra=("--asset-profile", "none") if state == "not_requested" else (),
        code=int(state == "failed"),
    )
    report = report_for(
        receipt, capsys, unavailable=target == "supplementary" and state == "failed"
    )
    assert [r["url"] for r in nature.http.calls].count(TABLE_URL) == int(
        state != "not_requested"
    )
    evidence = report["fidelity"]
    index = Path(receipt["manifest_path"]).parent / "objects.json"
    objects = json.loads(index.read_text())["objects"]
    if fault:
        assert "object_missing" in evidence["issue_codes"]
        assert "artifact_semantics_mismatch" in evidence["delivery_issue_codes"]
        assert report["overall"] != "complete"
        return
    assert len(objects) == len(controls)
    if state == "failed":
        assert "table_body_missing" in evidence["issue_codes"]
        assert objects[0]["supplementary"]["status"] == "failed"
        assert "artifact_semantics_mismatch" not in evidence["delivery_issue_codes"]
    else:
        assert report["overall"] == "complete"
    for n, obj in enumerate(objects, start=2):
        key = json.dumps([DOI, "springer", "table", f"#table-{n}"])
        assert obj["source_anchor"] == f"#table-{n}"
        assert obj["object_id"] == "obj_" + sha256(key.encode()).hexdigest()[:24]
        roles = {r["role"]: r["acquisition_status"] for r in obj["representations"]}
        assert roles["viewer_entry"] == ("acquired" if state == "shared" else state)
        present = state in ("shared", "acquired")
        assert ("structured_markdown" in roles) == present
        assert len(obj["parts"]) == int(present)


@pytest.mark.parametrize("state", ["unavailable", "invalid", "structured"])
def test_f18_reextract_preserves_extended_table(nature, capsys, tmp_path, state):
    from tests.support._paper_fetch_support import http_response
    from tests.support.springer_delivery import GRID

    first = TABLE_HTML.replace("Table 1", "Extended Data Table 1")
    if state == "unavailable":
        del nature.http.responses[TABLE_URL]
    elif state == "invalid":
        nature.http.responses[TABLE_URL] = http_response(
            TABLE_URL, b"<html><p>No data</p></html>", "text/html"
        )
    else:
        nature.http.responses[TABLE_URL] = http_response(
            TABLE_URL, GRID.replace(b"Table 1", b"Extended Data Table 1"), "text/html"
        )
    failed = state != "structured"
    row = nature(
        materials=f'<div data-test="supp-item" class="c-article-supplementary__item">{first}</div>',
        extra=("--save-source-snapshot",),
        code=int(failed),
    )
    nature.http.calls.clear()
    assert cli.main(
        [
            "reextract",
            "--manifest",
            row["manifest_path"],
            "--output-dir",
            str(tmp_path / "replay"),
        ]
    ) == int(failed)
    replay = json.loads(capsys.readouterr().out)
    assert not nature.http.calls
    assert replay["target_satisfied"] is not failed
    report = report_for(replay, capsys)
    assert report["overall"] == ("degraded" if failed else "complete")
    codes = report["fidelity"]["issue_codes"]
    assert ("requested_snapshot_unavailable" in codes) == (state == "unavailable")
    assert ("table_body_missing" in codes) == failed
    (initial,) = json.loads(Path(row["object_index_path"]).read_bytes())["objects"]
    (obj,) = json.loads(Path(replay["object_index_path"]).read_bytes())["objects"]
    assert obj["object_id"] == initial["object_id"]
    assert obj["source_anchor"] == initial["source_anchor"] == "#table-2"
    assert len(obj["parts"]) == int(not failed)
    if failed:
        assert obj["supplementary"]["reason"] == "viewer_unavailable"
    for item in (initial["supplementary"], obj["supplementary"]):
        assert item["status"] == ("failed" if failed else "no_binary_required")
        assert item["source_url_sha256"] == sha256(TABLE_URL.encode()).hexdigest()
    for receipt, table in ((row, initial), (replay, obj)):
        inventory = Path(receipt["supplementary_index_path"]).read_bytes()
        (line,) = (
            occ for occ in table["occurrences"] if occ["artifact"] == "supplementary.md"
        )
        assert inventory[line["start_byte"] : line["end_byte"]].decode() == (
            f"- [Extended Data Table 1](<{TABLE_URL}>)\n"
        )
    assert (
        "artifact_semantics_mismatch" not in report["fidelity"]["delivery_issue_codes"]
    )


def _ieee_transport(monkeypatch, raw):
    from paper_fetch import runtime
    from paper_fetch.cli import fetch_runner
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response

    doi = "10.1109/test.123"
    article = "https://ieeexplore.ieee.org/document/123/"
    api = "https://ieeexplore.ieee.org/rest/document/123/multimedia"
    crossref = "https://api.crossref.org/works/" + doi.replace("/", "%2F")
    metadata = {"doi": doi, "articleNumber": "123", "sections": {"multimedia": "true"}}
    page = f"<script>xplGlobal.document.metadata = {json.dumps(metadata)};</script>"
    record = {
        "message": {
            "DOI": doi,
            "URL": article,
            "title": ["Station series"],
            "publisher": "IEEE",
        }
    }
    http = FixtureHtmlTransport(
        {
            crossref: http_response(
                crossref, json.dumps(record).encode(), "application/json"
            ),
            article: http_response(article, page.encode(), "text/html"),
            api: http_response(api, raw, "application/json"),
        }
    )
    monkeypatch.setattr(http, "close", lambda: None)
    monkeypatch.setattr(fetch_runner, "build_runtime_env", dict)
    monkeypatch.setattr(
        runtime, "build_http_transport_for_context", lambda *a, **k: http
    )
    return doi, [crossref, article, api], http


@pytest.mark.parametrize("fault", [None, "skip_item", "lose_response", "skip_response"])
def test_f01_multimedia_requested_from_landing_cannot_disappear_with_ledger(
    tmp_path, capsys, monkeypatch, fault
):
    """Both the response bytes and the untouched request control are independent evidence."""
    from dataclasses import replace

    from paper_fetch.extraction.source_ledger import DocumentSources
    from paper_fetch.providers import _ieee_supplementary

    notice = {
        "articleNumber": "123",
        "multimedia": [{"filePath": "/data/file.mp4", "fileName": "Video.mp4"}],
    }
    raw = json.dumps(notice).encode()
    doi, expected, http = _ieee_transport(monkeypatch, raw)
    discover = DocumentSources.attachment_entries

    def omit(sources, provider, resource_id="primary"):
        controls = discover(sources, provider, resource_id)
        if resource_id != "subresources/multimedia.json":
            return controls
        assert sources.resources[resource_id].body == raw
        assert len(controls) == 1 and controls[0].source.node_path == "/multimedia/0"
        if fault == "lose_response":
            for index in (
                sources.ledgers,
                sources.roots,
                sources.attachments,
                sources.resources,
            ):
                del index[resource_id]
            return ()
        if fault == "skip_item":
            ledger = sources.ledgers[resource_id]
            sources.ledgers[resource_id] = replace(
                ledger,
                paths=tuple(
                    r for r in ledger.paths if not r.startswith("/multimedia/0")
                ),
                entries=(),
            )
            sources.attachments[resource_id] = ()
            return ()
        return controls

    if fault == "skip_response":
        monkeypatch.setattr(
            _ieee_supplementary,
            "_supplementary_assets_from_ieee_multimedia_payload",
            lambda *args, **kwargs: [],
        )
    else:
        monkeypatch.setattr(DocumentSources, "attachment_entries", omit)
    assert cli.main(
        [
            "fetch",
            doi,
            "--target",
            "supplementary",
            "--asset-profile",
            "none",
            "--output-dir",
            str(tmp_path),
        ]
    ) == int(bool(fault))
    row = json.loads(capsys.readouterr().out)
    assert [r["url"] for r in http.calls] == expected
    assert row["target_satisfied"] == (fault is None)
    report = report_for(row, capsys, doi=doi, unavailable=bool(fault))
    inventory = report["asset"]["supplementary"]
    frozen = Path(row["supplementary_index_path"]).read_text()
    objects = json.loads(Path(row["object_index_path"]).read_bytes())
    assert not objects["media_files"]
    assert [o["label"] for o in objects["objects"]] == ([] if fault else ["Video.mp4"])
    if not fault:
        assert report["overall"] == "complete" and inventory["discovered"] == 1
        assert "Video.mp4" in frozen and "file.mp4" in frozen
        return
    evidence = report["fidelity"]
    assert "source_entry_missing" in evidence["issue_codes"]
    if fault == "skip_item":
        assert "source_region_missing" in evidence["issue_codes"]
    assert "discovery_incomplete" in evidence["issue_codes"]
    assert (
        not inventory["discovery_complete"]
        and inventory["discovery_status"] == "incomplete"
    )
    assert "Video.mp4" not in frozen


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "target",
        "source",
        "metadata",
        "source_urls",
        "asset_failures",
        "discovery_failures",
        "transfers",
        "markdown",
    ],
)
def test_g5_standalone_json_matches_the_material_and_acquisition(
    nature, monkeypatch, capsys, tmp_path, fault
):
    from dataclasses import replace

    freeze = manifest_io.freeze_exports
    output_format = "json" if fault in {None, "markdown"} else "both"

    def change(*args, **kwargs):
        envelope, exports = freeze(*args, **kwargs)
        if fault:
            (item,) = [e for e in exports if e.kind == "primary_" + output_format]
            data = json.loads(item.body)
            materials = data["supplementary"]
            if fault in {"source", "target"}:
                data[fault] = "paper" if fault == "target" else "plos"
            elif fault == "metadata":
                data["metadata"]["title"] = "Another publication"
            elif fault == "source_urls":
                materials[fault] = ["https://www.nature.com/articles/other"]
            elif fault in {"asset_failures", "discovery_failures"}:
                materials[fault] = [{"reason": "missing_foreign_asset"}]
            elif fault == "transfers":
                materials["transfers"][0]["status"] = "failed"
            else:
                data["markdown"] = data["markdown"].replace(
                    "Source Data 1", "Source Data 2"
                )
            exports[exports.index(item)] = replace(item, body=json.dumps(data).encode())
        return envelope, exports

    monkeypatch.setattr(manifest_io, "freeze_exports", change)
    receipt = nature(
        "supplementary",
        materials=cell_material(nature),
        extra=("--format", output_format),
    )
    report = report_for(receipt, capsys)
    payload = json.loads(Path(receipt["output_paths"][0]).read_bytes())
    index = payload["markdown"]
    assert str(tmp_path) not in index
    path = payload["supplementary"]["assets"][1]["path"]
    assert (tmp_path / path).read_bytes() == FILES["data-1.csv"][0]
    assert f"[local](<{path}>)" in index
    assert ("Source Data 2" in index) == (fault == "markdown")
    assert bool(report["fidelity"]["delivery_issue_codes"]) == bool(fault)
    assert report["overall"] == ("degraded" if fault else "complete")


@pytest.mark.parametrize("target", ["paper", "supplementary"])
@pytest.mark.parametrize("status", [200, 502])
@pytest.mark.parametrize("field", ["table_cell", "title", "caption", "table_note"])
def test_f10_embedded_image_stays_with_its_material(
    nature, capsys, tmp_path, target, status, field
):
    row = nature(
        target,
        materials=cell_material(nature, status=status, field=field),
        code=int(status == 502),
        extra=("--format", "both") if target == "supplementary" else (),
    )
    report = report_for(row, capsys)
    inventory = report["asset"]["supplementary"]
    assert inventory["discovery_complete"] and inventory["discovered"] == 2
    assert inventory["local"] == inventory["structured"] == 1
    urls = [call["url"] for call in nature.http.calls]
    assert urls.count(TABLE_URL) == urls.count(CELL_IMAGE_URL) == 1
    lines = Path(row["supplementary_index_path"]).read_text().splitlines()
    assert len(lines) == 2 and TABLE_URL in lines[0] and BASE + "data-1.csv" in lines[1]
    index = json.loads(Path(row["object_index_path"]).read_bytes())
    table, child, data = index["objects"]
    assert [table["kind"], child["kind"], data["kind"]] == [
        "table",
        "table_graphic" if field == "table_cell" else "figure",
        "source_data",
    ]
    assert child["parent_object_id"] == table["object_id"]
    assert child["parent_role"] == field
    (origin,) = child["origins"]
    assert origin["region"] == child["region"] == "supplementary"
    assert origin["source"]["resource_id"] == (
        "primary" if field == "title" else "subresources/table-001.html"
    )
    assert origin["source"]["node_path"].endswith(
        {
            "table_cell": "/tbody[1]/tr[1]/td[2]/img[1]",
            "title": "/figcaption[1]/b[1]/img[1]",
            "caption": "/figcaption[1]/img[1]",
            "table_note": "/figure[1]/div[1]/img[1]",
        }[field]
    )
    (picture,) = child["representations"]
    assert picture["role"] == "image"
    assert picture["visibility"] == child["visibility"] == "fully_rendered"
    if target == "paper":
        (occurrence,) = child["occurrences"]
        assert occurrence["representation_id"] == picture["representation_id"]
        body = Path(row["body_path"]).read_bytes()
        fragment = body[occurrence["start_byte"] : occurrence["end_byte"]]
        assert b"Diagram.png" in fragment
        assert (CELL_IMAGE_URL.encode() in fragment) == (status == 502)
    else:
        from paper_fetch.models.codec import envelope_from_payload

        assert not child["occurrences"]
        (primary,) = [
            tmp_path / a["path"]
            for a in history(row)["output_artifacts"]
            if a["kind"] == "primary_both"
        ]
        payload = json.loads(primary.read_bytes())
        assert payload.pop("status") == ("complete" if status == 200 else "degraded")
        loaded = envelope_from_payload(payload)
        assert json.loads(loaded.to_json()) == payload
        materials = payload["supplementary"]
        assert [a["object_id"] for a in materials["assets"]] == [
            table["object_id"],
            data["object_id"],
        ]
        records = materials["object_registry"]["objects"]
        embedded = records[child["object_id"]]
        if field == "table_cell":
            embedded["parent_role"] = "title"
        elif field == "title":
            embedded["parent_object_id"] = data["object_id"]
        elif field == "caption":
            del records[child["object_id"]]
        else:
            materials["assets"].insert(1, {"object_id": child["object_id"]})
        with pytest.raises(ValueError):
            envelope_from_payload(payload)

        if field == "table_cell":
            (part,) = table["parts"]
            cell = part["payload"]["groups"][1]["rows"][0][1]
            amount, embed = cell["content"][0]["content"]
            assert amount["value"].strip() == "19"
            assert embed["object_id"] == child["object_id"]
            assert embed["source"] == origin["source"]
    files = {
        tmp_path / file["path"]
        for file in history(row)["output_artifacts"]
        if file["kind"] == "local_asset"
    }
    assert {file.read_bytes() for file in files if file.name == "data-1.csv"} == {
        FILES["data-1.csv"][0]
    }
    if status == 200:
        assert report["overall"] == "complete" and len(files) == 2
        assert picture["acquisition_status"] == "available"
        media = {m["media_id"]: m for m in index["media_files"]}
        destination = media[picture["media_id"]]["path"]
        assert not Path(destination).is_absolute()
        path = tmp_path / destination
        assert path in files and path.read_bytes() == png_bytes()
    else:
        assert report["overall"] == "degraded" and len(files) == 1
        assert picture["acquisition_status"] == "failed" and not picture["media_id"]
        assert inventory["failed"] == 1
        evidence = report["fidelity"]
        assert "media_evidence_missing" in evidence["delivery_issue_codes"]
        assert "supplementary_not_archived" in evidence["issue_codes"]
        destination = CELL_IMAGE_URL
    if field in {"title", "caption"}:
        assert table[field] == f"Observations ![Figure]({destination})"
    elif field == "table_note" and target == "supplementary":
        assert table["notes"] == [f"Legend: ![Figure]({destination})"]


def test_f12_index_writer_cannot_change_the_expected_table_note(nature, monkeypatch):
    from paper_fetch.artifacts import ArtifactStore

    write = ArtifactStore.write_json_file

    def drop_note(self, path, payload, **kwargs):
        if path.name == "objects.json":
            table = payload["objects"][0]
            (note,) = table["notes"]
            assert note.startswith("Legend: ![Figure](")
            table["notes"].clear()
        return write(self, path, payload, **kwargs)

    monkeypatch.setattr(ArtifactStore, "write_json_file", drop_note)
    row = nature(
        "supplementary",
        materials=cell_material(nature, status=200, field="table_note"),
    )
    index = json.loads(Path(row["object_index_path"]).read_bytes())
    assert index["objects"][0]["notes"] == []
    fidelity = history(row)["acceptance"]["fidelity"]
    assert "media_evidence_missing" in fidelity["delivery_issue_codes"]


def _ieee_paper_response(expected, http):
    from tests.support._paper_fetch_support import http_response

    rest = "https://ieeexplore.ieee.org/rest/document/123/?logAccess=true"
    expected.insert(2, rest)
    paragraph = (
        "We observed seasonal changes in the floodplain during the wet season. " * 18
    )
    page = f"""<div id="article"><section id="sec1" class="section"><h2>Introduction</h2><p>{paragraph}</p></section>
    <section id="sec2" class="section"><h2>Methods</h2><p>At the next station {paragraph}</p></section></div>"""
    http.responses[rest] = http_response(rest, page.encode(), "text/html")


@pytest.mark.parametrize("target", ["paper", "supplementary"])
@pytest.mark.parametrize(
    "mode", ["direct", "browser", "empty", "wrong_number", "index"]
)
def test_f10_ieee_recovery_precedes_registration_and_preserves_source_identity(
    tmp_path, capsys, monkeypatch, target, mode
):
    from dataclasses import replace
    from unittest.mock import Mock

    from paper_fetch.providers import _ieee_asset_recovery as recovery
    from tests.support._paper_fetch_support import http_response

    items = (
        []
        if mode == "empty"
        else [
            {"filePath": "/data/file.mp4", "fileName": f"Recording-{i}.mp4"}
            for i in range(2)
        ]
    )
    raw = json.dumps(
        {
            "articleNumber": "456" if mode == "wrong_number" else "123",
            "multimedia": items,
        },
        indent=2,
    ).encode()
    retry = mode in {"browser", "wrong_number"}
    doi, expected, http = _ieee_transport(
        monkeypatch, b"{}" if retry or mode == "index" else raw
    )
    api = expected[-1]
    movie = "https://ieeexplore.ieee.org/data/file.mp4"
    if target == "paper":
        _ieee_paper_response(expected, http)

    def fetch(url, asset):
        if url == api:
            return http_response(api, raw, "application/json")
        assert url == movie
        return http_response(movie, *FILES["movie.mp4"])

    fetched = Mock(side_effect=fetch)
    deps = replace(
        recovery.default_browser_workflow_deps(),
        file_fetcher_factory=lambda **kw: fetched,
    )
    monkeypatch.setattr(recovery, "default_browser_workflow_deps", lambda: deps)
    args = [
        "fetch",
        doi,
        "--target",
        target,
        "--asset-profile",
        "none" if target == "supplementary" and mode == "index" else "all",
        "--output-dir",
        str(tmp_path),
    ]
    if target == "paper":
        args += [
            "--save-source-snapshot",
            "--artifact-mode",
            "none" if mode == "index" else "all",
        ]
    invalid = mode in {"wrong_number", "index"}
    unavailable = target == "supplementary" and (invalid or not items)
    code = cli.main(args)
    row = json.loads(capsys.readouterr().out)
    assert code == int(invalid or unavailable)
    assert [r["url"] for r in http.calls] == expected
    browser_urls = [c.args[0] for c in fetched.call_args_list]
    assert browser_urls.count(api) == int(retry)
    if invalid or not items:
        assert movie not in browser_urls
    report = report_for(row, capsys, doi=doi, unavailable=unavailable)
    inventory = report["asset"]["supplementary"]
    assert inventory["discovery_complete"] == (not invalid)
    index = json.loads(Path(row["object_index_path"]).read_bytes())
    objects = index["objects"]
    media = {m["media_id"]: m for m in index["media_files"]}
    assert (
        len(objects)
        == inventory["local"]
        == inventory["discovered"]
        == (0 if invalid else len(items))
    )
    for n, obj in enumerate(objects):
        anchor = f"multimedia[{n}]"
        assert (obj["source_anchor"], obj["label"]) == (anchor, items[n]["fileName"])
        key = json.dumps([doi, "ieee", "attachment", anchor])
        assert obj["object_id"] == "obj_" + sha256(key.encode()).hexdigest()[:24]
        (file,) = obj["representations"]
        assert file["acquisition_status"] == "available"
        path = tmp_path / media[file["media_id"]]["path"]
        assert path.read_bytes() == FILES["movie.mp4"][0]
        (origin,) = obj["origins"]
        assert origin["source"]["node_path"] == f"/multimedia/{n}"
    if target == "paper" and not invalid:
        assert report["overall"] == "complete"
        captured = next(tmp_path.rglob("multimedia.json"))
        assert captured.read_bytes() == raw
        snapshot = json.loads((captured.parents[1] / "snapshot.json").read_bytes())
        bindings = snapshot["asset_bindings"]
        assert [b["object_id"] for b in bindings] == [o["object_id"] for o in objects]
        assert all(b["attached"] for b in bindings)
        http.calls.clear()
        fetched.reset_mock()
        assert (
            cli.main(
                [
                    "reextract",
                    "--manifest",
                    row["manifest_path"],
                    "--output-dir",
                    str(tmp_path / "new"),
                ]
            )
            == 0
        )
        second = json.loads(capsys.readouterr().out)
        assert not http.calls and not fetched.called
        assert report_for(second, capsys, doi=doi)["overall"] == "complete"
        replay = json.loads(Path(second["object_index_path"]).read_bytes())["objects"]
        assert [o["object_id"] for o in replay] == [o["object_id"] for o in objects]
        files = {
            m["media_id"]: m
            for m in json.loads(Path(second["object_index_path"]).read_bytes())[
                "media_files"
            ]
        }
        for n, obj in enumerate(replay):
            (file,) = obj["representations"]
            path = tmp_path / "new" / files[file["media_id"]]["path"]
            assert path.name == items[n]["fileName"]
            assert path.read_bytes() == FILES["movie.mp4"][0]


@pytest.mark.parametrize(
    "fault", [None, "drop", "duplicate", "label", "url", "owner", "rep", "offset"]
)
def test_f10_generated_material_link_belongs_to_its_own_control(
    tmp_path, capsys, monkeypatch, fault
):
    raw = json.dumps(
        {
            "articleNumber": "123",
            "multimedia": [
                {"filePath": f"/data/{i}.mp4", "fileName": f"Track-{i}.mp4"}
                for i in range(2)
            ],
        }
    ).encode()
    doi, expected, http = _ieee_transport(monkeypatch, raw)
    _ieee_paper_response(expected, http)
    save = manifest_io.save_reading_artifacts
    links = [
        f"[Track-{n}.mp4](https://ieeexplore.ieee.org/data/{n}.mp4)".encode()
        for n in range(2)
    ]

    def change(stage, **kwargs):
        specs = save(stage, **kwargs)
        body_file = stage / "body.md"
        body = body_file.read_bytes()
        for link in links:
            assert body.count(b"- " + link) == 1
        substitutions = {
            "drop": b"",
            "duplicate": links[1],
            "label": links[0].replace(b"Track-0", b"Track-1"),
            "url": links[0].replace(b"/data/0", b"/data/1"),
        }
        if fault in substitutions:
            body_file.write_bytes(body.replace(links[0], substitutions[fault]))
        path = stage / "objects.json"
        index = json.loads(path.read_bytes())
        (first, second) = index["objects"]
        (use,) = [u for u in first["occurrences"] if u["artifact"] == "body.md"]
        assert use["section_id"] == "generated-supplementary"
        assert use["role"] == "attachment"
        assert (
            use["representation_id"] == first["representations"][0]["representation_id"]
        )
        assert body[use["start_byte"] : use["end_byte"]] == links[0]
        if fault == "owner":
            use["section_id"] = "generated-references"
        elif fault == "rep":
            use["representation_id"] = second["representations"][0]["representation_id"]
        elif fault == "offset":
            use["start_byte"] -= 2
        if fault in {"owner", "rep", "offset"}:
            path.write_text(json.dumps(index))
        return specs

    monkeypatch.setattr(manifest_io, "save_reading_artifacts", change)
    args = [
        "fetch",
        doi,
        "--asset-profile",
        "all",
        "--artifact-mode",
        "none",
        "--output-dir",
        str(tmp_path),
    ]
    assert cli.main(args) == 0
    row = json.loads(capsys.readouterr().out)
    assert [c["url"] for c in http.calls] == expected
    report = report_for(row, capsys, doi=doi)
    assert Path(row["body_path"]).read_bytes().count(links[1]) == (
        2 if fault == "duplicate" else 1
    )
    if fault:
        assert report["overall"] == "degraded"
        code = {
            "owner": "occurrence_invalid",
            "offset": "occurrence_invalid",
            "rep": "occurrence_missing",
        }.get(fault, "artifact_semantics_mismatch")
        assert code in report["fidelity"]["delivery_issue_codes"]
        assert code in row["acceptance"]["fidelity"]["issue_codes"]
    else:
        assert report["overall"] == "complete"

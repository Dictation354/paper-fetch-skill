"""F17. Unmodified scientific paragraphs must not expose authorization fields."""

import json
from pathlib import Path

import pytest

from paper_fetch import cli
from paper_fetch.delivery.archive_reader import load_manifest
from paper_fetch.delivery.source_snapshot import read_source_snapshot
from tests.support._paper_fetch_support import http_response
from tests.support.jats_delivery import history, lookup
from tests.support.jats_delivery import paper as paper
from tests.support.springer_delivery import GRID, TABLE_HTML, TABLE_URL, report_for
from tests.support.springer_delivery import nature as nature

VISIBLE = "Vegetation is the direct bearer of drought stress."
URL = "https://example.org/data;jsessionid=FAKE_PRIVATE;lang=en/2.0.CO;2"
SAFE = "https://example.org/data;lang=en/2.0.CO;2"


def _no_leaks(directory, caplog, captured):
    assert "FAKE_PRIVATE" not in caplog.text + captured
    for path in directory.rglob("*"):
        if path.is_file():
            assert b"FAKE_PRIVATE" not in path.read_bytes(), path.name


@pytest.mark.parametrize("kind", ["html", "xml"])
def test_f17_source_link_label_prose_and_password_survive_safe_replay(
    request, tmp_path, caplog, capsys, kind
):
    note = f"{VISIBLE} {URL}. Password: FAKE_PRIVATE. See"
    tag = "bold" if kind == "xml" else "strong"
    extra = f"<p><{tag}>Password:</{tag}> FAKE_PRIVATE. Supplemental readings.</p>"
    if kind == "xml":
        plos = request.getfixturevalue("paper")
        text = f'{note} <ext-link xlink:href="{URL}">{URL}</ext-link>.'
        receipt = plos("--save-source-snapshot", text=text, blocks=extra)
        assert text.encode() in plos.original and extra.encode() in plos.original
        report = history(receipt)["acceptance"]
        assert (
            lookup(receipt, capsys)["acceptance"]["fidelity"]
            == receipt["acceptance"]["fidelity"]
        )
    else:
        blocks = f'<p>{note} <a href="{URL}">{URL}</a>.</p>'
        springer = request.getfixturevalue("nature")
        grid = GRID.replace(b">A<", b">A. Password: FAKE_PRIVATE. Site A.<")
        springer.http.responses[TABLE_URL] = http_response(TABLE_URL, grid, "text/html")
        receipt = springer(
            operation="index",
            blocks=blocks + extra + TABLE_HTML,
            extra=("--save-source-snapshot",),
        )
        report = report_for(receipt, capsys)
    assert report["fidelity"]["status"] == "passed", report["fidelity"]["issue_codes"]
    assert report["fidelity"]["snapshot_status"] == "replayable"
    manifest = Path(receipt["manifest_path"])
    bundle, _ = read_source_snapshot(*load_manifest(manifest))
    assert bundle.primary.count(SAFE.encode()) == 3
    assert b"Password: [REDACTED]. See" in bundle.primary
    assert extra.replace("FAKE_PRIVATE", "[REDACTED]").encode() in bundle.primary
    edits = bundle.info["security_redactions"]
    assert all(row["role"] == "security_redaction" for row in edits)
    assert sum(row["resource_id"] == "primary" for row in edits) == 5
    body = Path(receipt["body_path"]).read_text()
    assert rf"{VISIBLE} {SAFE}. Password: \[REDACTED\]. See" in body
    assert f"[{SAFE}]({SAFE})" in body
    assert r"**Password:** \[REDACTED\]. Supplemental readings." in body
    if kind == "html":
        assert grid.replace(b"FAKE_PRIVATE", b"[REDACTED]") in bundle.resources.values()
        assert sum(row["resource_id"] != "primary" for row in edits) == 1
        assert r"A. Password: \[REDACTED\]. Site A." in body
    assert (
        cli.main(
            ["reextract", "--manifest", str(manifest), "--output-dir", str(tmp_path)]
        )
        == 0
    )
    captured = capsys.readouterr()
    _no_leaks(tmp_path, caplog, json.dumps(receipt) + captured.out + captured.err)
    replay = json.loads(captured.out)
    assert replay["acceptance"]["fidelity"]["status"] == "passed"
    assert Path(replay["body_path"]).read_text() == body


@pytest.mark.parametrize(
    "requested,field",
    [
        (True, "Bearer FAKE_PRIVATE"),
        (False, "Bearer FAKE_PRIVATE"),
        (True, "Bearer <bold>FAKE_PRIVATE</bold>"),
        (True, "<bold>Authorization: Bearer</bold> FAKE_PRIVATE"),
    ],
)
def test_f17_unbounded_credential_in_a_body_paragraph_stays_private(
    paper, tmp_path, caplog, capsys, requested, field
):
    text = f"Access available. {field}. Final reading."
    receipt = paper(
        *(["--save-source-snapshot"] if requested else []),
        text=text,
        blocks=f"<p>{VISIBLE}</p>",
    )
    assert text.encode() in paper.original
    body = Path(receipt["body_path"]).read_text()
    assert r"\[REDACTED\]" in body and VISIBLE in body
    assert "Access available." in body and "Final reading." in body
    report = history(receipt)["acceptance"]["fidelity"]
    assert report["snapshot_status"] == (
        "unavailable" if requested else "not_requested"
    )
    assert report["issue_codes"] == (
        ["requested_snapshot_unavailable"] if requested else []
    )
    assert not list(tmp_path.rglob("article.xml"))
    assert (
        lookup(receipt, capsys)["acceptance"]["fidelity"]
        == receipt["acceptance"]["fidelity"]
    )
    _no_leaks(tmp_path, caplog, json.dumps(receipt))


@pytest.mark.parametrize("target", ["paper", "supplementary"])
@pytest.mark.parametrize("operation", ["index", "download"])
def test_f17_signed_controls_are_sent_only_for_real_transfers(
    nature, tmp_path, caplog, capsys, target, operation
):
    from tests.support.springer_delivery import BASE, FILES, material_control

    name = "data-1.csv"
    public = BASE + name + "?phase=gas&lang=en"
    signed = (
        BASE
        + name
        + "?phase=gas&Signature=FAKE_PRIVATE&Key-Pair-Id=FAKE_PRIVATE&lang=en"
    )
    control = material_control(1, name, "Source Data 1").replace(
        BASE + name, signed.replace("&", "&amp;")
    )
    nature.http.responses[signed] = http_response(signed, *FILES[name])
    flags = ("--format", "both")
    if target == "paper":
        flags += ("--save-source-snapshot",)
    row = nature(target, operation=operation, materials=control, extra=flags)
    report = report_for(row, capsys)
    assert report["fidelity"]["status"] == "passed", report["fidelity"]["issue_codes"]
    files = report["asset"]["supplementary"]
    assert files["discovered"] == 1 and files["local"] == int(operation == "download")
    calls = [c["url"] for c in nature.http.calls if c["url"].startswith(BASE)]
    if operation == "download":
        assert signed in calls and set(calls) == {signed}
        assert FILES[name][0] in [f.read_bytes() for f in tmp_path.rglob("*.csv")]
    else:
        assert not calls
    assert public in Path(row["supplementary_index_path"]).read_text()
    assert public in Path(row["object_index_path"]).read_text()
    if target == "paper":
        nature.http.calls.clear()
        assert (
            cli.main(
                [
                    "reextract",
                    "--manifest",
                    row["manifest_path"],
                    "--output-dir",
                    str(tmp_path),
                ]
            )
            == 0
        )
        captured = capsys.readouterr()
        assert not nature.http.calls
        replay = json.loads(captured.out)
        assert (
            report_for(replay, capsys)["asset"]["supplementary"]["local"]
            == files["local"]
        )
        assert replay["acceptance"]["fidelity"]["status"] == "passed"
        _no_leaks(tmp_path, caplog, captured.out + captured.err)
    _no_leaks(tmp_path, caplog, json.dumps(row))

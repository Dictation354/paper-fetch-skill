"""The directed-assets command must only send private URLs to the transport."""

import hashlib
import json
from pathlib import Path

import pytest

from paper_fetch import cli, service
from paper_fetch.cli import subcommands
from paper_fetch.providers.base import ProviderFailure
from paper_fetch.providers.browser_runtime import api
from paper_fetch.resolve.query import ResolvedQuery
from paper_fetch.runtime import RuntimeContext
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
from tests.support.asset_delivery_scenarios import PNG, SOURCE
from tests.support.jats_delivery import lookup
from tests.support.jats_delivery import paper as paper
from tests.support.springer_delivery import TABLE_HTML, TABLE_URL, report_for
from tests.support.springer_delivery import nature as nature
from tests.support.wiley_page_assets import png_bytes

URL = "https://example.test/fig1.png?Signature=FAKE_PRIVATE&plate=2"
PUBLIC_URL = "https://example.test/fig1.png?plate=2"
QUERY = SOURCE + "?use=reader&Signature=FAKE_PRIVATE"


@pytest.mark.parametrize(
    "case",
    ["signed", "public", "redirect", "denied", "resolution_error", "compact_failure"],
)
def test_query_requests_only_the_original_link_and_hides_credentials(
    tmp_path, monkeypatch, capsys, case
):
    html = f'<article><h1>Study</h1><figure id="f1"><img src="{URL}"/><figcaption>Figure 1. Caption.</figcaption></figure></article>'.encode()
    final = URL.replace("fig1", "fig2") if case == "redirect" else URL
    responses = {SOURCE: http_response(SOURCE, html, "text/html")}
    # The production transport raises RequestFailure on 404, as this mock does
    # when a request reaches a missing URL.
    if case != "denied":
        responses[URL] = http_response(final, PNG, "image/png")
    transport = FixtureHtmlTransport(responses)

    def resolve(query, **kwargs):
        if case in ("resolution_error", "compact_failure"):
            raise ProviderFailure("identity_mismatch", f"Cannot use {URL}")
        return ResolvedQuery(
            query=query, query_kind="doi", doi="10.1000/example", landing_url=SOURCE
        )

    monkeypatch.setattr(service, "resolve_paper", resolve)
    monkeypatch.setattr(
        api, "load_runtime_config", lambda *a, **kw: pytest.fail("unexpected browser")
    )
    monkeypatch.setattr(
        subcommands,
        "RuntimeContext",
        lambda **kw: RuntimeContext(env={}, clients={}, transport=transport, **kw),
    )
    code = cli.main(
        [
            "fetch-assets",
            *(["--compact"] if case == "compact_failure" else []),
            "--query",
            QUERY,
            "--asset-url",
            URL if case == "signed" else PUBLIC_URL,
            "--output-dir",
            str(tmp_path),
        ]
    )
    captured = capsys.readouterr()
    assert "FAKE_PRIVATE" not in captured.out + captured.err
    result = json.loads(captured.out)
    if case in ("resolution_error", "compact_failure"):
        assert code and not transport.calls
        if case == "compact_failure":
            data = Path(result["details_path"]).read_bytes()
            assert b"FAKE_PRIVATE" not in data and not json.loads(data)["results"]
        else:
            assert not list(tmp_path.iterdir())
        return
    assert [r["url"] for r in transport.calls] == [SOURCE, URL]
    assert result["query"] == SOURCE + "?use=reader"
    (item,) = result["results"]
    if case in {"redirect", "denied"}:
        assert code == 1 and item["status"] == "failed"
        assert not list(tmp_path.rglob("*.png"))
    else:
        assert code == 0 and item["status"] == "ok"
        assert item["url"] == PUBLIC_URL
        assert Path(item["path"]).read_bytes() == PNG


@pytest.mark.parametrize("source", ["nature", "paper"], ids=["html", "xml"])
def test_f05_table_without_a_body_cannot_be_downloaded_or_reported_as_structured(
    source, request, monkeypatch, capsys, tmp_path
):
    from paper_fetch import targeted_assets
    from paper_fetch.cli import fetch_runner

    publish = request.getfixturevalue(source)
    fetch = fetch_runner.fetch_paper
    captured = []

    def observe(*args, **kwargs):
        envelope = fetch(*args, **kwargs)
        captured.append(targeted_assets.context_from_envelope(envelope))
        return envelope

    def unexpected(*args, **kwargs):
        pytest.fail("There is no binary or viewer URL to request")

    monkeypatch.setattr(fetch_runner, "fetch_paper", observe)
    monkeypatch.setattr(targeted_assets, "_download_selected", unexpected)
    if source == "nature":
        declaration = TABLE_HTML.replace(
            '<a data-test="table-link" href="/articles/series/tables/2">Full size table</a>',
            "",
        )
        receipt = publish(materials="", blocks=declaration)
    else:
        receipt = publish(
            blocks='<table-wrap id="t2"><label>Table 2</label>'
            "<caption><p>Stations</p></caption></table-wrap>"
        )
    report = report_for(receipt, capsys, doi=receipt["doi"])
    assert "table_body_missing" in report["fidelity"]["issue_codes"]
    (table,) = json.loads(Path(receipt["object_index_path"]).read_bytes())["objects"]
    assert table["kind"] == "table" and table["table_body_status"] == "missing"
    assert not table["parts"] and not table["representations"]
    initial = list(publish.http.calls)
    (state,) = captured
    direct = targeted_assets.fetch_selected_assets(
        state,
        kind="table",
        output_dir=str(tmp_path / "direct"),
        before_network=unexpected,
    )
    assert (
        cli.main(
            [
                "fetch-assets",
                "--manifest",
                receipt["manifest_path"],
                "--asset-id",
                table["object_id"],
                "--output-dir",
                str(tmp_path / "recovered"),
            ]
        )
        == 1
    )
    archived = json.loads(capsys.readouterr().out)
    for attempt in (direct, archived):
        assert attempt["status"] == "error"
        (entry,) = attempt["results"]
        assert entry["status"] == "failed" and entry["reason"] == "table_body_missing"
        assert entry["asset_id"] == entry["object_id"] == table["object_id"]
        assert not entry.get("representation_id") and not entry.get("path")
    assert publish.http.calls == initial


@pytest.mark.parametrize("case", ["both", "bitmap_missing", "cell_missing"])
def test_f09_targeting_a_table_covers_its_selected_bitmap_and_its_cell_graphic(
    paper, tmp_path, capsys, case
):
    bitmap = "https://journals.plos.org/table.png"
    cell = "https://journals.plos.org/cell.png"
    blocks = f"""<table-wrap id="t2"><label>Table 2</label><alternatives>
    <graphic xlink:href="{bitmap}"/>
    <table><tr><th>Response</th></tr><tr><td>Left <graphic xlink:href="{cell}"/> Right</td></tr></table>
    </alternatives></table-wrap>"""
    receipt = paper("--save-source-snapshot", blocks=blocks)
    manifest = Path(receipt["manifest_path"])
    index = Path(receipt["object_index_path"])
    body = Path(receipt["body_path"])
    before = {path: path.read_bytes() for path in (manifest, index, body)}
    assert receipt["acceptance"]["fidelity"]["status"] == "passed"
    table, figure = json.loads(before[index])["objects"]
    assert table["kind"] == "table" and figure["parent_object_id"] == table["object_id"]
    assert before[body].count(cell.encode()) == before[body].count(bitmap.encode()) == 1
    assert before[body].index(cell.encode()) < before[body].index(bitmap.encode())
    grid, image = table["representations"]
    assert (
        grid["role"] == "structured_markdown"
        and image["role"] == "image"
        and image["selected"]
    )
    assert any(
        entry["representation_id"] == grid["representation_id"]
        for entry in table["occurrences"]
    )
    (picture,) = figure["representations"]
    for obj, rep, expected in (
        (figure, picture, f'<img src="{cell}" alt="">'),
        (table, image, f"![Table 2]({bitmap})"),
    ):
        (occurrence,) = [x for x in obj["occurrences"] if x["role"] == "inline_media"]
        assert occurrence["representation_id"] == rep["representation_id"]
        assert (
            before[body][occurrence["start_byte"] : occurrence["end_byte"]]
            == expected.encode()
        )
    data = {bitmap: PNG, cell: png_bytes(255, 233)}
    for url, payload in data.items():
        if (case == "bitmap_missing" and url == bitmap) or (
            case == "cell_missing" and url == cell
        ):
            continue
        paper.http.responses[url] = http_response(url, payload, "image/png")
    paper.http.calls.clear()
    code = cli.main(
        [
            "fetch-assets",
            "--manifest",
            str(manifest),
            "--asset-id",
            table["object_id"],
            "--output-dir",
            str(tmp_path / "supplement"),
        ]
    )
    out = json.loads(capsys.readouterr().out)
    assert sorted(a["url"] for a in paper.http.calls) == sorted(data)
    assert out["status"] == ("ok" if case == "both" else "partial") and code == int(
        case != "both"
    )
    assert out["object_index_sha256"] == hashlib.sha256(before[index]).hexdigest()
    for result, url, obj, rep in zip(
        out["results"], data, [table, figure], [image, picture], strict=True
    ):
        assert result["object_id"] == obj["object_id"]
        assert result["representation_id"] == rep["representation_id"]
        if url in paper.http.responses:
            assert (
                result["status"] == "ok"
                and Path(result["path"]).read_bytes() == data[url]
            )
        else:
            assert result["status"] == "failed" and "path" not in result
    assert all(path.read_bytes() == content for path, content in before.items())
    assert lookup(receipt, capsys)["acceptance"] == receipt["acceptance"]


@pytest.mark.parametrize("budget", ["full_text", "200"])
@pytest.mark.parametrize("misreport", [False, True])
def test_f09_f13_table_image_visibility_agrees_with_the_actual_markdown(
    paper, budget, misreport, monkeypatch, capsys
):
    from paper_fetch.delivery import manifest_io
    from tests.support.jats_delivery import history

    url = "https://journals.plos.org/table.png?measurements=" + "a" * 1000
    blocks = f"""<table-wrap id="t9"><label>Table 9</label><alternatives>
    <graphic xlink:href="{url}"/>
    <table><tr><th>Station</th></tr><tr><td>W5</td></tr></table>
    </alternatives></table-wrap>"""
    published = budget == "full_text"
    expected = "fully_rendered" if published else "omitted_by_budget"
    changed = "omitted_by_request" if published else "fully_rendered"
    save = manifest_io.save_reading_artifacts

    def tamper(stage, **kwargs):
        specs = save(stage, **kwargs)
        path = stage / "objects.json"
        index = json.loads(path.read_bytes())
        (_, image) = index["objects"][0]["representations"]
        assert image["role"] == "image" and image["visibility"] == expected
        image["visibility"] = changed
        path.write_text(json.dumps(index))
        return specs

    if misreport:
        monkeypatch.setattr(manifest_io, "save_reading_artifacts", tamper)
    receipt = paper("--max-tokens", budget, blocks=blocks)
    report = history(receipt)["acceptance"]["fidelity"]
    compact = receipt["acceptance"]["fidelity"]
    body = Path(receipt["body_path"]).read_text()
    assert "W5" in body and (url in body) == published
    (obj,) = json.loads(Path(receipt["object_index_path"]).read_bytes())["objects"]
    grid, image = obj["representations"]
    assert grid["visibility"] == "fully_rendered"
    assert image["visibility"] == (changed if misreport else expected)
    assert obj["visibility"] == (
        "fully_rendered" if published else "partially_rendered"
    )
    assert (
        any(
            o["representation_id"] == image["representation_id"]
            for o in obj["occurrences"]
        )
        == published
    )
    assert (
        compact["status"] == report["status"] == ("degraded" if misreport else "passed")
    )
    if misreport:
        assert "projection_mismatch" in report["issue_codes"]
        assert "artifact_semantics_mismatch" in report["delivery_issue_codes"]
        assert "projection_mismatch" in compact["issue_codes"]
    if published:
        assert lookup(receipt, capsys)["acceptance"]["fidelity"] == compact
    else:
        assert not lookup(receipt, capsys, code=1)["lookup"]["fulltext_verified"]


@pytest.mark.parametrize("show_viewer", [False, True])
@pytest.mark.parametrize("misreport", [False, True])
def test_f12_anchor_does_not_deliver_the_separate_table_viewer(
    nature, capsys, monkeypatch, show_viewer, misreport
):
    from paper_fetch.delivery import manifest_io

    viewer = f'<a href="{TABLE_URL}">Open data</a>' if show_viewer else ""
    blocks = f'<p>See <a href="#Tab2">Table 1</a>. {viewer}</p>' + TABLE_HTML
    save = manifest_io.save_reading_artifacts

    def change(stage, **kwargs):
        specs = save(stage, **kwargs)
        path = stage / "objects.json"
        data = json.loads(path.read_bytes())
        (table,) = data["objects"]
        entry = next(r for r in table["representations"] if r["role"] == "viewer_entry")
        entry["visibility"] = "omitted_by_request" if show_viewer else "fully_rendered"
        path.write_text(json.dumps(data))
        return specs

    if misreport:
        monkeypatch.setattr(manifest_io, "save_reading_artifacts", change)
    row = nature(materials="", blocks=blocks)
    report = report_for(row, capsys)["fidelity"]
    body = Path(row["body_path"]).read_bytes()
    (table,) = json.loads(Path(row["object_index_path"]).read_bytes())["objects"]
    entry = next(r for r in table["representations"] if r["role"] == "viewer_entry")
    assert entry["source_locator"]["url"] == TABLE_URL
    assert entry["visibility"] == (
        "fully_rendered" if show_viewer != misreport else "omitted_by_request"
    )
    assert (
        b"Station" in body
        and b"19" in body
        and table["parts"][0]["visibility"] == "fully_rendered"
    )
    refs = [
        (body[o["start_byte"] : o["end_byte"]].decode(), o["representation_id"])
        for o in table["occurrences"]
        if o["role"] == "cross_reference"
    ]
    assert refs[0][0].endswith("#Tab2)") and refs[0][1] is None
    assert refs[1:] == (
        [(f"[Open data]({TABLE_URL})", entry["representation_id"])]
        if show_viewer
        else []
    )
    assert report["status"] == ("degraded" if misreport else "passed")
    if misreport:
        assert "projection_mismatch" in report["issue_codes"]
        assert "artifact_semantics_mismatch" in report["delivery_issue_codes"]


@pytest.mark.parametrize("canonical", ["/articles/series", "/articles/other", None])
def test_f17_cookie_redirect_keeps_only_the_declared_article_identity(
    nature, monkeypatch, capsys, tmp_path, canonical
):
    from tests.support.springer_delivery import URL as landing

    request = nature.http.request
    redirect = landing + "?error=cookies_not_supported&code=FAKE_PRIVATE"

    def response(method, url, **options):
        reply = request(method, url, **options)
        if url != landing:
            return reply
        content = reply["body"]
        if canonical:
            link = f'<link rel="canonical" href="{canonical}">'
            content = content.replace(b"</head>", link.encode() + b"</head>")
        return {**reply, "url": redirect, "body": content}

    monkeypatch.setattr(nature.http, "request", response)
    row = nature(
        materials="",
        blocks='<p>See <a href="#Tab2">Table 1</a>.</p>' + TABLE_HTML,
        extra=("--save-source-snapshot",),
    )
    nature.http.calls.clear()
    result = cli.main(
        [
            "reextract",
            "--manifest",
            row["manifest_path"],
            "--output-dir",
            str(tmp_path / "new"),
        ]
    )
    replay = capsys.readouterr()
    assert result == 0, replay
    assert not nature.http.calls
    for receipt in (row, json.loads(replay.out)):
        report = report_for(receipt, capsys)
        assert report["fidelity"]["status"] == "passed"
        assert "FAKE_PRIVATE" not in json.dumps(receipt)
        body = Path(receipt["body_path"]).read_bytes()
        (table,) = json.loads(Path(receipt["object_index_path"]).read_bytes())[
            "objects"
        ]
        (ref,) = [o for o in table["occurrences"] if o["role"] == "cross_reference"]
        link = body[ref["start_byte"] : ref["end_byte"]].decode()
        expected = (
            landing
            if canonical == "/articles/series"
            else landing + "?error=cookies_not_supported"
        )
        assert link == f"[Table 1]({expected}#Tab2)"
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert b"FAKE_PRIVATE" not in path.read_bytes(), path.name

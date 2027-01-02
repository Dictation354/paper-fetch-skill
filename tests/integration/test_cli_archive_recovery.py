import hashlib
import http.client
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from paper_fetch import cli
from paper_fetch.cli import fetch_runner
from paper_fetch.http import HttpTransport
from paper_fetch.providers import _springer_assets, _springer_html, springer
from paper_fetch.resolve.query import ResolvedQuery
from paper_fetch.workflow import resolution
from tests.support._paper_fetch_support import RecordingTransport
from tests.support.supplementary import DOI, META, URL, envelope, html_page
from tests.support.workflow_acceptance import _envelope

DOIS = [
    "10.1038/s41561-024-01553-8",
    "10.1038/s43247-025-02076-9",
    "10.5194/wcd-7-843-2026",
]


def test_fetch_rejects_multiple_queries_and_delivers_each_batch_item(
    tmp_path, monkeypatch, capsys
):
    calls = []

    def fetch(query, **kwargs):
        calls.append(query)
        paper = _envelope()
        paper.doi = paper.article.doi = query
        paper.article.metadata.title = query
        return paper

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    monkeypatch.setattr(
        resolution,
        "resolve_paper",
        lambda q, **kw: ResolvedQuery(query=q, query_kind="doi", doi=q),
    )
    out = tmp_path / "output"
    for flags, hint in (
        ([v for doi in DOIS for v in ("--query", doi)], "--query-file"),
        (["--doi", DOIS[0]], "fetch --query <DOI>"),
    ):
        with pytest.raises(SystemExit) as error:
            cli.main(["fetch", "--output-dir", str(out), *flags])
        assert error.value.code == 2 and hint in capsys.readouterr().err
        assert not out.exists() and not calls
    batch = tmp_path / "queries.txt"
    batch.write_text("\n".join(DOIS))
    assert (
        cli.main(["fetch", "--query-file", str(batch), "--output-dir", str(out)]) == 0
    )
    receipts = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert sorted(calls) == sorted(DOIS)
    assert [r["doi"] for r in sorted(receipts, key=lambda r: r["index"])] == DOIS
    assert all(
        r["target_satisfied"] and Path(r["manifest_path"]).is_file() for r in receipts
    )


@pytest.mark.parametrize(
    "previous", ["intact", "tampered", "missing_hash", "revision_59"]
)
def test_supplementary_resume_validates_files_before_skipping_downloads(
    tmp_path, monkeypatch, capsys, previous
):
    links = '<section id="supplementary"><a href="/a.csv">Supplementary data A</a><a href="/b.csv">Supplementary data B</a></section>'
    transport = RecordingTransport(
        {
            ("GET", URL): {
                "url": URL,
                "status_code": 200,
                "headers": {"content-type": "text/html"},
                "body": html_page(links=links).encode(),
            }
        }
    )
    client = springer.SpringerClient(transport, {})
    requested = []

    def download(_transport, *, assets, output_dir, **kwargs):
        requested.append([Path(a["url"]).name for a in assets])
        files = []
        for asset in assets:
            path = output_dir / Path(asset["url"]).name
            if path.name == "b.csv" and len(requested) == 1:
                continue
            path.write_bytes(path.name.encode())
            files.append({**asset, "path": str(path)})
        return {"assets": files, "asset_failures": []}

    def fetch(query, *, context, **kwargs):
        result, provenance = client.fetch_supplementary(
            query, META, context.artifact_store.asset_download_dir, context=context
        )
        paper = envelope()
        if previous == "revision_59" and len(requested) == 1:
            paper.quality.extraction_revision = 59
        paper.supplementary, paper.acquisition = result, provenance
        return paper

    monkeypatch.setattr(_springer_assets, "download_assets_for_springer", download)
    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    old, new = tmp_path / "old", tmp_path / "new"
    args = ["fetch", "--target", "supplementary", "--query", DOI]
    extra = tmp_path / "manifest-copy.json"
    with monkeypatch.context() as build:
        if previous == "revision_59":
            from paper_fetch.models import schema

            build.setattr(schema, "EXTRACTION_REVISION", 59)
        cli.main([*args, "--output-dir", str(old), "--manifest", str(extra)])
    first = json.loads(capsys.readouterr().out)
    assert first["acceptance"]["asset_summary"]["local"] == 1
    assert requested == [["a.csv", "b.csv"]]
    if previous == "tampered":
        (old / "a.csv").write_bytes(b"changed")
    if previous == "missing_hash":
        manifest = Path(first["manifest_path"])
        record = json.loads(manifest.read_bytes())
        path = Path(first["object_index_path"])
        details = json.loads(path.read_bytes())
        del details["objects"][0]["supplementary"]["sha256"]
        data = json.dumps(details).encode()
        path.write_bytes(data)
        artifact = next(
            a for a in record["output_artifacts"] if old / a["path"] == path
        )
        artifact.update(size=len(data), sha256=hashlib.sha256(data).hexdigest())
        manifest.write_text(json.dumps(record))
        record["delivery_binding"]["output_dir"] = str(old)
        extra.write_text(json.dumps(record))
    reuse = ["--reuse-manifest", str(extra)]
    if previous in {"missing_hash", "revision_59"}:
        with pytest.raises(SystemExit) as invalid:
            cli.main([*args, "--output-dir", str(new), *reuse])
        assert invalid.value.code == 2
        expected = (
            "revision"
            if previous == "revision_59"
            else "fidelity_evidence_incompatible"
        )
        assert expected in capsys.readouterr().err
        assert len(requested) == 1
        reuse = []
    assert cli.main([*args, "--output-dir", str(new), *reuse]) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert requested[1] == (["b.csv"] if previous == "intact" else ["a.csv", "b.csv"])
    assert (
        receipt["target_satisfied"]
        and receipt["acceptance"]["asset_summary"]["local"] == 2
    )
    files = json.loads(Path(receipt["diagnostic_paths"][0]).read_bytes())[
        "diagnostics"
    ]["supplementary_files"]
    inventory = {
        "items": [
            o["supplementary"]
            for o in json.loads(Path(receipt["object_index_path"]).read_bytes())[
                "objects"
            ]
            if o.get("supplementary")
        ]
    }
    assert [i["source_url_sha256"] for i in inventory["items"]] == [
        f["source_url_sha256"] for f in files
    ]
    assert all(
        i["status"] == "verified" and i["size"] == (new / i["path"]).stat().st_size
        for i in inventory["items"]
    )
    assert [Path(f["path"]).name for f in files] == ["a.csv", "b.csv"]
    assert all(
        f["scope"] == "archive"
        and not Path(f["path"]).is_absolute()
        and hashlib.sha256((new / f["path"]).read_bytes()).hexdigest() == f["sha256"]
        for f in files
    )
    with pytest.raises(SystemExit) as error:
        cli.main(
            [
                "fetch",
                "--target",
                "supplementary",
                "--query",
                DOIS[0],
                "--reuse-manifest",
                str(extra),
                "--output-dir",
                str(tmp_path / "bad"),
            ]
        )
    assert error.value.code == 2 and not (tmp_path / "bad").exists()
    assert len(requested) == 2


def test_interrupted_springer_read_reaches_cli_receipt_and_diagnostics(
    tmp_path, monkeypatch, capsys
):
    url = "https://www.nature.com/articles/s41561-024-01553-8"
    opener = MagicMock()
    response = opener.open.return_value.__enter__.return_value
    response.url, response.status, response.headers = url, 200, {}
    response.read.side_effect = http.client.IncompleteRead(b"abc", 10)
    monkeypatch.setattr(
        _springer_html, "build_cookie_seeded_opener", lambda *a, **kw: opener
    )

    client = springer.SpringerClient(HttpTransport(), {})

    def missing_pdf(*args, **kwargs):
        raise springer.PdfFetchFailure("no_result", "No usable PDF")

    monkeypatch.setattr(client, "_fetch_pdf_payload_from_html_attempt", missing_pdf)

    def fetch(query, *, context, **kwargs):
        return client.fetch_result(
            query, {"doi": query, "landing_page_url": url}, None, context=context
        )

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    assert cli.main(["fetch", "--query", DOIS[0], "--output-dir", str(tmp_path)]) == 1
    output = capsys.readouterr()
    receipt = json.loads(output.out)
    manifest = json.loads(Path(receipt["manifest_path"]).read_bytes())
    diagnostic = json.loads(Path(receipt["diagnostic_paths"][0]).read_bytes())
    for error in (receipt["error"], manifest["error"], diagnostic):
        assert (
            error["error_category"] == "connection_closed"
            and error["retryable"] is True
        )
        assert (error["provider"], error["route"], error["stage"]) == (
            "springer",
            "direct_html",
            "fulltext",
        )
    assert "IncompleteRead" in output.err and "Traceback" not in output.err


def test_legacy_audited_paper_json_supplies_supplement_checksum(
    tmp_path, monkeypatch, capsys
):
    from paper_fetch.delivery.supplementary_reuse import SupplementaryArchive
    from paper_fetch.models.schema import Asset, AssetDiagnostic, AssetQualitySummary

    asset = {"kind": "supplementary", "heading": "Data", "url": URL + "&file=1"}
    local = tmp_path / "data.csv"
    local.write_bytes(b"sample")
    item = Asset(**asset, path=str(local))
    paper = _envelope(assets=[item])
    paper.doi = paper.article.doi = DOI
    paper.quality.asset_summary = AssetQualitySummary(
        profile="all",
        requested=True,
        audited=True,
        discovered=1,
        local=1,
        diagnostics=[
            AssetDiagnostic(
                kind="supplement",
                status="available",
                path=str(local),
                sha256=hashlib.sha256(local.read_bytes()).hexdigest(),
            )
        ],
    )
    monkeypatch.setattr(fetch_runner, "fetch_paper", lambda *a, **kw: paper)
    assert (
        cli.main(
            [
                "fetch",
                "--query",
                DOI,
                "--asset-profile",
                "all",
                "--format",
                "json",
                "--output-dir",
                str(tmp_path),
            ]
        )
        == 1
    )
    receipt = json.loads(capsys.readouterr().out)
    assert not receipt["target_satisfied"]
    assert receipt["acceptance"]["has_fulltext"]
    manifest = Path(receipt["manifest_path"])
    record = json.loads(manifest.read_bytes())
    record["output_artifacts"] = [
        a for a in record["output_artifacts"] if a["kind"] == "primary_json"
    ]
    manifest.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="fidelity_evidence_incompatible"):
        SupplementaryArchive.load(manifest, DOI)

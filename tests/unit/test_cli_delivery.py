"""CLI receipts and retained reading artifacts, using boundary fetch doubles."""

import json
from pathlib import Path
from uuid import uuid4

import pytest

from paper_fetch import cli, service
from paper_fetch.artifacts import ArtifactStore
from paper_fetch.cli import fetch_runner
from paper_fetch.cli.progress import FetchProgress
from paper_fetch.models.schema import (
    AssetDiagnostic,
    AssetQualitySummary,
    FetchEnvelope,
    Metadata,
    Quality,
)
from paper_fetch.resolve.query import ResolvedQuery
from paper_fetch.workflow import resolution
from paper_fetch.workflow.types import HasFulltextProbeResult, PaperFetchFailure
from tests.support.asset_delivery_scenarios import GIF, asset_state
from tests.support.workflow_acceptance import _envelope


@pytest.fixture
def isolated(monkeypatch):
    monkeypatch.setattr(fetch_runner, "build_runtime_env", lambda: {})
    monkeypatch.setattr(fetch_runner, "fetch_paper", lambda *a, **kw: _envelope())
    monkeypatch.setattr(
        resolution,
        "resolve_paper",
        lambda q, **kw: ResolvedQuery(query=q, query_kind="doi", doi=q),
    )


def test_default_receipt_delivers_retained_full_body(isolated, capsys):
    assert (
        cli.main(["fetch", "--query", "10.1000/acceptance", "--progress", "text"]) == 0
    )
    stdout, stderr = capsys.readouterr()
    receipt = json.loads(stdout)
    assert (
        receipt["contract"] == "paper-fetch/receipt" and receipt["schema_version"] == 2
    )
    assert receipt["content_kind"] == "fulltext"
    assert receipt["target_satisfied"] is True and receipt["error"] is None
    for key in ("body_path", "manifest_path", "image_index_path", "section_index_path"):
        path = Path(receipt[key])
        assert path.is_absolute() and path.is_file()
    manifest_path = Path(receipt["manifest_path"])
    manifest = json.loads(manifest_path.read_text())
    assert manifest_path.with_name("receipt.json").read_text() == stdout
    assert stderr.count(str(manifest_path.parents[1])) == 1
    assert stderr.splitlines()[0].endswith(f"receipts={manifest_path.parents[1]}")
    assert stderr.splitlines()[-1] == (
        f"[1/1] {receipt['status']} acceptance={receipt['acceptance']['overall']} scope=fulltext"
    )
    assert manifest["acceptance"]["identity"]["doi"] == "10.1000/acceptance"
    assert "markdown" not in receipt and "trace" not in receipt
    assert not list(
        Path(receipt["manifest_path"]).parents[3].glob(".paper-fetch-cache.json")
    )


@pytest.mark.parametrize(("accepted", "fallback"), [(1, 0), (0, 1)])
def test_receipt_v2_projects_compact_fields_across_lookup(
    isolated, tmp_path, capsys, monkeypatch, accepted, fallback
):
    envelope = _envelope()
    envelope.quality.asset_summary = AssetQualitySummary(
        requested=True,
        audited=True,
        profile="body",
        discovered=2,
        attempted=2,
        local=1,
        accepted_preview=accepted,
        fallback_preview=fallback,
        not_archived=1,
        remote_link_count=1,
        remote_only_count=1,
        diagnostics=[
            AssetDiagnostic(
                request_profile="body",
                kind="figure",
                status="available",
                path="preview.png",
                download_tier="preview",
            ),
            AssetDiagnostic(
                request_profile="body", kind="figure", status="not_archived"
            ),
        ],
    )
    monkeypatch.setattr(fetch_runner, "fetch_paper", lambda *a, **kw: envelope)
    doi = "10.1000/acceptance"
    output = ["--output-dir", str(tmp_path)]
    assert (
        cli.main(
            [
                "fetch",
                "--query",
                doi,
                *output,
                "--asset-profile",
                "body",
                "--require-full-size-body-assets",
            ]
        )
        == 0
    )
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["schema_version"] == 2
    assert receipt["identity"].keys() == {
        "status",
        "doi",
        "expected_doi",
        "title",
        "candidate_count",
        "codes",
    }
    assert receipt["acceptance"]["asset_summary"] == {
        "requested": True,
        "profile": "body",
        "discovered": 2,
        "local": 1,
        "full_size": 0,
        "accepted_preview": accepted,
        "fallback_preview": fallback,
        "failed": 0,
        "not_archived": 1,
        "issue_codes": ["local_body_assets_required", "full_size_body_assets_required"],
    }
    manifest_path = Path(receipt["manifest_path"])
    manifest = json.loads(manifest_path.read_text())
    asset = manifest["acceptance"]["asset"]
    for key in ("accepted_preview", "fallback_preview"):
        assert asset[key] == receipt["acceptance"]["asset_summary"][key]
    assert cli.main(["lookup", "--doi", doi, *output]) == 0
    assert json.loads(capsys.readouterr().out) == receipt

    for key in ("accepted_preview", "fallback_preview"):
        del asset[key]
    manifest_path.write_text(json.dumps(manifest))
    assert cli.main(["lookup", "--doi", doi, *output]) == 0
    summary = json.loads(capsys.readouterr().out)["acceptance"]["asset_summary"]
    assert summary["accepted_preview"] == summary["fallback_preview"] == 0


def test_lookup_ignores_plain_markdown(tmp_path, capsys):
    doi = "10.1000/acceptance"
    (tmp_path / "acceptance.md").write_text(f"---\ndoi: {doi}\n---\n# Article")
    assert cli.main(["lookup", "--doi", doi, "--output-dir", str(tmp_path)]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "not_found"


@pytest.mark.parametrize(
    ("operation", "discovered", "local", "failed", "suffix"),
    [
        ("download", 12, 12, 0, " assets=12/12"),
        ("index", 12, 0, 0, " operation=index discovered=12"),
        ("download", 12, 9, 3, " assets=9/12 failed=3: timeout"),
        ("download", 0, 0, 0, ""),
        (None, 0, 0, 0, ""),
    ],
)
def test_supplementary_terminal_progress(
    operation, discovered, local, failed, suffix, capsys
):
    asset = {}
    if operation:
        asset["supplementary"] = dict(
            operation=operation, discovered=discovered, local=local, failed=failed
        )
    overall = "degraded" if failed else "complete"
    record = {
        "record_status": "completed",
        "warnings": [],
        "error": {"reason": "timeout"} if failed else None,
        "acceptance": {"target": "supplementary", "overall": overall, "asset": asset},
    }
    FetchProgress("text", uuid4(), 1).emit("terminal", 1, record=record)
    assert capsys.readouterr().err.strip() == (
        f"[1/1] completed acceptance={overall} scope=supplementary{suffix}"
    )


def test_existing_extra_manifest_publishes_only_failure_receipt(
    isolated, tmp_path, capsys
):
    extra_manifest = tmp_path / "existing.json"
    extra_manifest.write_text("{}")
    assert (
        cli.main(
            [
                "fetch",
                "--query",
                "10.1000/acceptance",
                "--output-dir",
                str(tmp_path),
                "--manifest",
                str(extra_manifest),
            ]
        )
        == 1
    )
    stdout = capsys.readouterr().out
    receipt = json.loads(stdout)
    assert receipt["status"] == "failed"
    assert (
        Path(receipt["manifest_path"]).with_name("receipt.json").read_text() == stdout
    )
    assert extra_manifest.read_text() == "{}"


def test_section_index_uses_written_body_lines_and_leaves_stdout_export_intact(
    isolated, capsys, tmp_path, monkeypatch
):
    markdown = (
        "---\n# YAML comment\ntitle: Paper\n---\n"
        "# 论文🧪\n\n## Main ###\nIntroduction.\n"
        "````md\n## Fenced\n```\n## Still fenced\n````\n"
        "~~~text\nHidden\n------\n~~~\n"
        "\nResults\n-------\nResult text.\n\n### Detail\nLast line.\n"
    )
    envelope = _envelope()
    envelope.markdown = markdown
    monkeypatch.setattr(fetch_runner, "fetch_paper", lambda *a, **k: envelope)
    args = ["fetch", "--query", "10.1000/acceptance", "--output-dir", str(tmp_path)]
    assert cli.main(args) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert Path(receipt["body_path"]).read_bytes() == markdown.encode()
    index = json.loads(Path(receipt["section_index_path"]).read_text())
    assert index.pop("total_lines") == 24
    assert index.pop("total_bytes") == len(markdown.encode())
    lines = markdown.encode().splitlines(keepends=True)
    for section in index["sections"]:
        start = section.pop("start_byte")
        for key in ("end", "subtree_end"):
            assert markdown.encode()[start : section.pop(key + "_byte")] == b"".join(
                lines[section["start_line"] - 1 : section[key + "_line"]]
            )
    assert index == {
        "schema_version": 1,
        "sections": [
            {
                "title": "论文🧪",
                "level": 1,
                "start_line": 5,
                "end_line": 6,
                "subtree_end_line": 24,
            },
            {
                "title": "Main",
                "level": 2,
                "start_line": 7,
                "end_line": 18,
                "subtree_end_line": 18,
            },
            {
                "title": "Results",
                "level": 2,
                "start_line": 19,
                "end_line": 22,
                "subtree_end_line": 24,
            },
            {
                "title": "Detail",
                "level": 3,
                "start_line": 23,
                "end_line": 24,
                "subtree_end_line": 24,
            },
        ],
    }
    assert cli.main([*args, "--output", "-"]) == 0
    assert capsys.readouterr().out == markdown


@pytest.mark.parametrize("output_format", ["markdown", "json", "both"])
def test_body_stdout_export_and_file_receipts(
    isolated, capsys, tmp_path, output_format
):
    args = [
        "fetch",
        "--query",
        "10.1000/acceptance",
        "--format",
        output_format,
        "--output-dir",
        str(tmp_path),
    ]
    assert cli.main(args + ["--output", "-"]) == 0
    exported = capsys.readouterr().out
    if output_format == "markdown":
        assert exported.startswith("---") or "Acceptance" in exported
    else:
        assert (
            json.loads(exported)
            if output_format == "json"
            else json.loads(exported)["article"]
        )["doi"] == "10.1000/acceptance"
    (receipt_path,) = tmp_path.glob(".paper-fetch-results/*/1/receipt.json")
    retained = json.loads(receipt_path.read_text())
    assert retained["contract"] == "paper-fetch/receipt"
    assert retained["doi"] == "10.1000/acceptance"
    assert Path(retained["manifest_path"]).is_file()
    assert (
        cli.main(args + ["--output", str(tmp_path / "explicit.out"), "--overwrite"])
        == 0
    )
    receipt = json.loads(capsys.readouterr().out)
    assert Path(receipt["body_path"]).is_file()
    assert str(tmp_path / "explicit.out") in receipt["output_paths"]


@pytest.mark.parametrize("kind", ["abstract_only", "metadata_only", "failed"])
def test_partial_and_failure_keep_manifest_and_return_one(
    isolated, capsys, monkeypatch, kind
):
    def fetch(*a, **kw):
        if kind == "failed":
            raise PaperFetchFailure("no_access", "No access")
        return FetchEnvelope(
            doi="10.1000/acceptance",
            source="crossref",
            metadata=Metadata(
                title="Partial",
                abstract="Abstract" if kind == "abstract_only" else None,
            ),
            markdown="Abstract" if kind == "abstract_only" else "Metadata",
            quality=Quality(content_kind=kind),
        )

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    assert cli.main(["fetch", "--query", "10.1000/acceptance"]) == 1
    stdout = capsys.readouterr().out
    receipt = json.loads(stdout)
    assert Path(receipt["manifest_path"]).is_file()
    assert (
        Path(receipt["manifest_path"]).with_name("receipt.json").read_text() == stdout
    )
    assert not receipt["acceptance"]["has_fulltext"]
    assert receipt["target_satisfied"] is False
    assert (receipt["error"] is not None) == (kind == "failed")


def test_resolve_and_check_map_inputs_without_body_fetch(
    isolated, monkeypatch, tmp_path, capsys
):
    source = tmp_path / "queries.txt"
    source.write_text("10.1000/first\n10.1000/second\n")
    monkeypatch.setattr(
        resolution,
        "resolve_paper",
        lambda q, **kw: ResolvedQuery(query=q, query_kind="doi", doi=q),
    )

    monkeypatch.setattr(
        service,
        "probe_has_fulltext",
        lambda q, **kw: HasFulltextProbeResult(q, q, None, "unknown", [], []),
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("lookup must not fetch a body")

    monkeypatch.setattr(fetch_runner, "fetch_paper", forbidden)
    for name in ("resolve", "check"):
        assert cli.main([name, "--query-file", str(source)]) == 0
        payloads = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        assert [p["index"] for p in payloads] == [1, 2]
        assert [p["doi"] for p in payloads] == source.read_text().splitlines()


@pytest.mark.parametrize("manifest_version", [2, 3])
def test_manifest_assets_require_v3_and_never_fetch_body(
    isolated, tmp_path, capsys, monkeypatch, manifest_version
):
    assert (
        cli.main(
            ["fetch", "--query", "10.1000/acceptance", "--output-dir", str(tmp_path)]
        )
        == 0
    )
    receipt = json.loads(capsys.readouterr().out)
    manifest_path = Path(receipt["manifest_path"])
    if manifest_version == 2:
        payload = json.loads(manifest_path.read_text())
        identity = payload["acceptance"]["identity"]
        payload.update(
            schema_version=2,
            minimum_reader_schema_version=2,
            doi=identity["doi"],
            identity=identity,
        )
        payload["acceptance"].update(schema_version=2, minimum_reader_schema_version=2)
        payload["output_artifacts"] = [
            item
            for item in payload["output_artifacts"]
            if item["kind"] != "section_index"
        ]
        manifest_path.write_text(json.dumps(payload))
    from paper_fetch import targeted_assets

    seen = []

    def selected(state, **kwargs):
        seen.append(state.doi)
        return {"status": "ok", "assets": [{"path": str(tmp_path / "figure.png")}]}

    monkeypatch.setattr(targeted_assets, "fetch_selected_assets", selected)
    monkeypatch.setattr(
        targeted_assets,
        "context_from_query",
        lambda *a: pytest.fail("query fetch forbidden"),
    )
    monkeypatch.setattr(
        fetch_runner,
        "fetch_paper",
        lambda *a, **kw: pytest.fail("body fetch forbidden"),
    )
    exit_code = cli.main(
        ["fetch-assets", "--manifest", str(manifest_path), "--kind", "formula"]
    )
    response = json.loads(capsys.readouterr().out)
    if manifest_version == 2:
        assert exit_code == 1
        assert response["status"] == "error" and "schema_version" in response["reason"]
        assert seen == []
        return
    assert exit_code == 0
    assert seen == ["10.1000/acceptance"]
    assert response["assets"][0]["path"].endswith("figure.png")


def test_compact_assets_return_actual_files_when_details_write_fails(
    tmp_path, capsys, monkeypatch
):
    from paper_fetch import targeted_assets

    state = asset_state()
    image = tmp_path / "formula#1.gif"
    image.write_bytes(GIF)
    asset = state.assets[0]
    asset["path"] = str(image)
    monkeypatch.setattr(targeted_assets, "context_from_manifest", lambda path: state)

    def fail_write(*args, **kwargs):
        raise OSError("Unwritable path with token=private-value")

    monkeypatch.setattr(ArtifactStore, "write_json_file", fail_write)
    assert (
        cli.main(
            [
                "fetch-assets",
                "--manifest",
                "manifest.json",
                "--asset-id",
                asset["asset_id"],
                "--output-dir",
                str(tmp_path / "images"),
                "--compact",
            ]
        )
        == 0
    )
    captured = capsys.readouterr()
    receipt = json.loads(captured.out)
    assert receipt["details_path"] is None and receipt["status"] == "ok"
    (result,) = receipt["results"]
    assert result["asset_id"] == asset["asset_id"]
    path = Path(result["path"])
    assert path.parent == tmp_path / "images" and path.read_bytes() == GIF
    assert captured.err == "Warning: could not save fetch-assets details.\n"


@pytest.mark.parametrize(
    "budget,truncated", [("100", True), ("4000", False), ("full_text", False)]
)
def test_truncation_reports_actual_render_warning(
    isolated, monkeypatch, capsys, tmp_path, budget, truncated
):
    from paper_fetch.delivery.lookup import lookup_receipts
    from paper_fetch.models.tokens import TRUNCATION_WARNING
    from paper_fetch.workflow.rendering import build_fetch_envelope

    article = _envelope().article
    calls = []

    def fetch(query, *, modes, render, **kwargs):
        calls.append(query)
        return build_fetch_envelope(article, modes=modes, render=render)

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    args = [
        "fetch",
        "--query",
        article.doi,
        "--output-dir",
        str(tmp_path),
        "--max-tokens",
        budget,
    ]
    assert cli.main(args) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["truncated"] is truncated
    assert receipt["truncation_reason"] == ("max_tokens" if truncated else None)
    manifest = json.loads(Path(receipt["manifest_path"]).read_text())
    assert (TRUNCATION_WARNING in manifest["warnings"]) is truncated
    assert TRUNCATION_WARNING not in article.quality.warnings
    assert (article.doi in lookup_receipts([article.doi], [tmp_path])) is not truncated
    assert cli.main([*args, "--reuse-existing"]) == 0
    assert len(calls) == (2 if truncated else 1)


@pytest.mark.parametrize(
    "url,doi",
    [
        ("https://www.mdpi.com/2072-4292/18/10/1673", "10.3390/rs18101673"),
        (
            "https://journals.ametsoc.org/view/journals/atsc/24/3/1520-0469_1967_024_0241_teotaw_2_0_co_2.xml",
            "10.1175/1520-0469(1967)024<0241:teotaw>2.0.co;2",
        ),
    ],
)
def test_publisher_url_and_doi_share_fetch_and_reuse(
    isolated, monkeypatch, capsys, tmp_path, url, doi
):
    from tests.support.fetch_fixtures import sample_envelope

    calls = []

    def fetch(query, *, modes, **kwargs):
        calls.append(query)
        return sample_envelope(modes=modes, doi=doi)

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    queries = tmp_path / "queries.txt"
    queries.write_text(f"{url}\n{doi}\n")
    args = ["fetch", "--output-dir", str(tmp_path)]
    assert cli.main([*args, "--query-file", str(queries)]) == 0
    receipts = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [r["query"] for r in receipts] == [url, doi]
    assert len({r["manifest_path"] for r in receipts}) == 2
    for receipt in receipts:
        manifest = json.loads(Path(receipt["manifest_path"]).read_text())
        assert manifest["acceptance"]["identity"]["expected_doi"] == doi
    assert cli.main([*args, "--query", url, "--reuse-existing"]) == 0
    assert calls == [url]


def test_receipt_error_projects_diagnostics_and_redacts_secrets(
    isolated, monkeypatch, capsys
):
    from paper_fetch.failure import FailureDiagnostics

    def fetch(*args, **kwargs):
        raise PaperFetchFailure(
            "no_access",
            "Denied https://example.test/article?token=secret-value",
            diagnostics=FailureDiagnostics(
                provider="ams",
                route="browser_html",
                stage="auth_profile_reopen",
                http_status=403,
                retryable=False,
                details={"unbounded": "not part of receipt"},
            ),
        )

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    assert cli.main(["fetch", "--query", "10.1000/acceptance"]) == 1
    output = capsys.readouterr()
    receipt = json.loads(output.out)
    error = receipt["error"]
    assert set(error) == {
        "status",
        "reason",
        "provider",
        "route",
        "stage",
        "http_status",
        "retryable",
    }
    assert error["http_status"] == 403 and error["retryable"] is False
    assert error["stage"] == "auth_profile_reopen"
    assert "secret-value" not in output.out


@pytest.mark.parametrize("command", ["resolve", "check"])
@pytest.mark.parametrize("exists", [False, True])
def test_lookup_invalid_query_file_is_argument_error(tmp_path, command, exists, capsys):
    query_file = tmp_path / "queries.txt"
    if exists:
        query_file.write_text("# no queries\n")
    with pytest.raises(SystemExit) as error:
        cli.main([command, "--query-file", str(query_file)])
    assert error.value.code == 2
    assert "query file" in capsys.readouterr().err


@pytest.mark.parametrize("mode", ["markdown-assets", "all"])
def test_diagnostic_body_metrics_follow_saved_body_and_artifact_mode(
    mode, isolated, monkeypatch, tmp_path, capsys
):
    envelope = _envelope()
    metrics = {"text": "full body", "abstract_text": "abstract", "char_count": 9}
    envelope.diagnostics.update(
        availability_diagnostics={"body_metrics": metrics},
        extraction=[{"body_metrics": metrics, "authorization": "private"}],
    )
    monkeypatch.setattr(fetch_runner, "fetch_paper", lambda *a, **kw: envelope)
    assert (
        cli.main(
            [
                "fetch",
                "--query",
                envelope.doi,
                "--output-dir",
                str(tmp_path),
                "--artifact-mode",
                mode,
            ]
        )
        == 0
    )
    receipt = json.loads(capsys.readouterr().out)
    saved = json.loads(Path(receipt["diagnostic_paths"][-1]).read_text())
    assert saved["body_path"] == receipt["body_path"]
    expected = metrics if mode == "all" else {"char_count": 9}
    assert saved["diagnostics"]["availability_diagnostics"]["body_metrics"] == expected
    assert saved["diagnostics"]["extraction"] == [{"body_metrics": expected}]
    assert metrics["text"] == "full body" and metrics["abstract_text"] == "abstract"


def test_persistent_body_evaluates_acceptance_once(isolated, tmp_path, monkeypatch):
    from unittest.mock import Mock

    from paper_fetch import manifest
    from paper_fetch.delivery import output

    evaluate = Mock(wraps=output.evaluate_fetch_acceptance)
    monkeypatch.setattr(output, "evaluate_fetch_acceptance", evaluate)
    monkeypatch.setattr(manifest, "evaluate_fetch_acceptance", evaluate)
    assert (
        cli.main(
            ["fetch", "--query", "10.1000/acceptance", "--output-dir", str(tmp_path)]
        )
        == 0
    )
    assert evaluate.call_count == 1


@pytest.mark.parametrize("version", [3, 4])
def test_pinned_manifest_scope_and_identity(isolated, tmp_path, capsys, version):
    from paper_fetch.delivery.lookup import verify_manifest

    doi = "10.1000/acceptance"
    assert (
        cli.main(["fetch", "--query", doi, "--output-dir", str(tmp_path / "papers")])
        == 0
    )
    receipt = json.loads(capsys.readouterr().out)
    path = Path(receipt["manifest_path"])
    record = dict(json.loads(path.read_bytes()), schema_version=version)
    path.write_text(json.dumps(record))
    assert verify_manifest(doi, path, verify_assets=False) == {
        **receipt,
        "lookup": {"fulltext_verified": True},
    }
    assert (
        verify_manifest("10.1000/other", path, verify_assets=False)["status"]
        == "not_found"
    )
    for change in (
        {"index": 2},
        {"run_id": str(uuid4())},
        {"request_fingerprint": "a" * 64},
    ):
        path.write_text(json.dumps({**record, **change}))
        assert verify_manifest(doi, path, verify_assets=False)["status"] == "not_found"
    path.write_text(json.dumps(record))
    body = Path(receipt["body_path"])
    original = body.read_bytes()
    body.write_bytes(original + b"!")
    assert verify_manifest(doi, path, verify_assets=False)["status"] == "not_found"
    body.write_bytes(original)
    outside = tmp_path / "body.md"
    outside.write_bytes(body.read_bytes())
    next(a for a in record["output_artifacts"] if a["kind"] == "reading_markdown")[
        "path"
    ] = str(outside)
    path.write_text(json.dumps(record))
    assert verify_manifest(doi, path, verify_assets=False)["status"] == "not_found"


def test_supplementary_inventory_keeps_discovery_state():
    from paper_fetch.delivery.supplementary_reuse import supplementary_inventory
    from paper_fetch.models.schema import SupplementaryResult

    envelope = _envelope()
    assert supplementary_inventory(envelope, [])["discovery_status"] == "not_requested"
    for status in ("incomplete", "empty", "peer_review_only"):
        envelope.supplementary = SupplementaryResult(
            discovery_status=status, discovery_complete=status != "incomplete"
        )
        inventory = supplementary_inventory(envelope, [])
        assert inventory["discovery_status"] == status and inventory["items"] == []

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
        receipt["contract"] == "paper-fetch/receipt" and receipt["schema_version"] == 3
    )
    assert receipt["content_kind"] == "fulltext"
    assert receipt["target_satisfied"] is True and receipt["error"] is None
    for key in (
        "body_path",
        "manifest_path",
        "object_index_path",
        "section_index_path",
    ):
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
def test_receipt_projects_compact_fields_and_rejects_changed_report(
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
    assert receipt["schema_version"] == 3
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
        "object_counts": {},
        "media_obligations": {"body": 0, "supplementary": 0},
        "media_files": 0,
        "observations": [],
        "placeholder_suspected": 0,
        "pdf_exports": {},
        "local": 1,
        "full_size": 0,
        "accepted_preview": accepted,
        "fallback_preview": fallback,
        "failed": 0,
        "not_archived": 1,
        "issue_codes": [
            *(["asset_fidelity_degraded"] if fallback else []),
            "local_body_assets_required",
            "full_size_body_assets_required",
        ],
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
    assert cli.main(["lookup", "--doi", doi, *output]) == 1
    miss = json.loads(capsys.readouterr().out)
    assert miss["lookup"]["miss_reason"] == "verification_failed"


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
    # This fixture supplies standalone Markdown, with no corresponding render map.
    envelope = FetchEnvelope(
        doi="10.1000/acceptance",
        source="markdown",
        markdown=markdown,
        quality=Quality(content_kind="fulltext", has_fulltext=True),
    )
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
        (direct,) = section.pop("content_ranges")
        assert direct == {
            k: section[k] for k in ("start_byte", "start_line", "end_byte", "end_line")
        }
        assert section.pop("section_id")
        section.pop("parent_id")
        assert section.pop("source_selector") is None
        assert section.pop("kind") == "body"
        start = section.pop("start_byte")
        for key in ("end", "subtree_end"):
            assert markdown.encode()[start : section.pop(key + "_byte")] == b"".join(
                lines[section["start_line"] - 1 : section[key + "_line"]]
            )
    for s in index["sections"]:
        assert s["source_scope_id"] == "markdown" and s["region"] == "body"
        assert s["source_heading_level"] == s["heading_level"] == s["level"]
    index["sections"] = [
        {
            k: s[k]
            for k in ("title", "level", "start_line", "end_line", "subtree_end_line")
        }
        for s in index["sections"]
    ]
    assert index == {
        "schema_version": 3,
        "index_source": "markdown_scan",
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
        assert response["status"] == "error" and "version" in response["reason"]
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
    from tests.support.fetch_fixtures import plos_envelope

    calls = []

    def fetch(query, *, modes, **kwargs):
        calls.append(query)
        return plos_envelope(modes=modes, doi=doi, render=kwargs["render"])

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
    assert saved["scope"] == "archive" and tmp_path / saved["body_path"] == Path(
        receipt["body_path"]
    )
    expected = metrics if mode == "all" else {"char_count": 9}
    assert saved["diagnostics"]["availability_diagnostics"]["body_metrics"] == expected
    assert saved["diagnostics"]["extraction"] == [{"body_metrics": expected}]
    assert metrics["text"] == "full body" and metrics["abstract_text"] == "abstract"


def test_persistent_body_evaluates_acceptance_once(isolated, tmp_path, monkeypatch):
    from unittest.mock import Mock

    from paper_fetch import manifest

    evaluate = Mock(wraps=manifest.evaluate_fetch_acceptance)
    monkeypatch.setattr(manifest, "evaluate_fetch_acceptance", evaluate)
    assert (
        cli.main(
            ["fetch", "--query", "10.1000/acceptance", "--output-dir", str(tmp_path)]
        )
        == 0
    )
    assert evaluate.call_count == 1


@pytest.mark.parametrize("version", [3, 4, 5, 6, 7])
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
    if version < 7:
        assert (
            verify_manifest(doi, path, verify_assets=False)["lookup"]["miss_reason"]
            == "unsupported_manifest_version"
        )
        return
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


@pytest.mark.parametrize("legacy", [False, True])
def test_final_body_ranges_follow_nested_source_after_budget_and_provider_edits(
    tmp_path, legacy
):
    from dataclasses import replace

    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.objects import ObjectRegistry
    from paper_fetch.models.schema import (
        TRUNCATION_WARNING,
        RenderOptions,
        Section,
    )
    from paper_fetch.models.segments import Link, ObjectEmbed, Paragraph, Styled, Text
    from paper_fetch.workflow.rendering import (
        build_fetch_envelope,
        rewrite_markdown_asset_links,
    )
    from tests.support.delivery_evidence import SOURCE
    from tests.support.fetch_fixtures import sample_article

    article = sample_article()
    url = "https://example.test/assets/common.png"
    registry = ObjectRegistry(
        article.doi, "elsevier", "https://example.test/paper", "xml", True
    )
    rows = []
    for key in ("one", "two"):
        path = tmp_path / f"local {key}.png"
        path.write_bytes(GIF)
        rows.append(
            dict(
                kind="figure",
                heading="Figure",
                path=str(path),
                url=url,
                source_url=url,
                download_url=url,
                binding_status="bound",
                anchor_key=key,
            )
        )
    registry.declare(rows)

    def repeated(index):
        return Paragraph(
            SOURCE,
            (
                Text(SOURCE, "重复段落 "),
                ObjectEmbed(SOURCE, rows[index]["object_id"], "image"),
            ),
        )

    lead = Paragraph(
        SOURCE,
        (
            Text(SOURCE, "父文 "),
            Link(
                replace(SOURCE, role="document_link"),
                "#elsevier-gone",
                (Text(SOURCE, "缺失"),),
            ),
            Text(SOURCE, " "),
            Link(
                replace(SOURCE, role="document_link"),
                "#elsevier-keep",
                (Text(SOURCE, "引用"),),
            ),
            Text(SOURCE, " "),
            Styled(SOURCE, "code", (Text(SOURCE, "abc"),)),
            Text(SOURCE, "X"),
        ),
    )
    anchor = Link(replace(SOURCE, role="anchor"), "#elsevier-keep", ())
    article.sections = [
        Section(
            "章节",
            2,
            "body",
            segments=(lead,),
            source_selector="#A",
            section_id="parent",
        ),
        Section(
            "相同",
            3,
            "body",
            segments=(repeated(0),),
            source_selector="#B",
            section_id="one",
            parent_id="parent",
        ),
        Section(
            "",
            2,
            "body",
            segments=(
                Paragraph(SOURCE, (anchor,)),
                Paragraph(SOURCE, (Text(SOURCE, "父续文 保留"),)),
            ),
            source_selector="#A",
            section_id="return",
            continuation_of="parent",
        ),
        Section(
            "相同",
            3,
            "body",
            segments=(repeated(1),),
            source_selector="#D",
            section_id="two",
            parent_id="parent",
        ),
        Section(
            "末节",
            2,
            "body",
            segments=(
                Paragraph(SOURCE, (Text(SOURCE, "有限预算下只保留开头。"),)),
                Paragraph(
                    SOURCE,
                    (
                        Text(
                            SOURCE,
                            "Repeated words in a very long section. " * 200
                            + "不可见结尾",
                        ),
                    ),
                ),
            ),
            source_selector="#E",
            section_id="last",
        ),
    ]
    article.bind_registry(registry.for_article(article.sections, rows, [], "body"))
    from paper_fetch.models.sections import bind_section_scopes

    bind_section_scopes(article.sections)
    data = article.to_dict()
    if legacy:
        for s in data["sections"]:
            for field in ("section_id", "parent_id", "continuation_of"):
                s.pop(field)
        data["quality"].pop("extraction_revision")
        with pytest.raises(ValueError, match="ownership"):
            article_from_payload(data)
        return
    article = article_from_payload(data)
    assert article.sections[2].continuation_of == "parent"
    result = build_fetch_envelope(
        article,
        modes={"article", "markdown"},
        render=RenderOptions(asset_profile="body", max_tokens=420),
    )
    directory = tmp_path / "internal" / "snapshot"
    save_reading_artifacts(directory, envelope=result, output_dir=tmp_path)
    exported = rewrite_markdown_asset_links(
        result.markdown, result, target_path=tmp_path / "external.md"
    )
    assert "![Figure](local%20one.png)" in exported
    raw = (directory / "body.md").read_bytes()
    text = raw.decode()
    assert "elsevier-gone" not in text and "缺失 [引用](#elsevier-keep) `abc`X" in text
    assert TRUNCATION_WARNING in result.quality.warnings and "不可见结尾" not in text
    index = json.loads((directory / "sections.json").read_bytes())
    assert index["schema_version"] == 3 and index["total_bytes"] == len(raw)
    parent, one, two, last = [s for s in index["sections"] if s["kind"] == "body"]
    assert one["parent_id"] == two["parent_id"] == parent["section_id"]
    assert one["title"] == two["title"] == "相同"
    assert len(parent["content_ranges"]) == 2

    def direct(s):
        chunk = raw[s["start_byte"] : s["end_byte"]].decode()
        assert chunk == "".join(
            text.splitlines(keepends=True)[s["start_line"] - 1 : s["end_line"]]
        )
        return chunk

    first, continued = parent["content_ranges"]
    assert "start_byte" not in parent and "父文" in direct(first)
    assert one["subtree_end_byte"] == continued["start_byte"]
    assert "父续文 保留" in direct(continued) and "重复段落" not in direct(continued)
    assert continued["end_byte"] == two["start_byte"]
    assert two["subtree_end_byte"] == parent["subtree_end_byte"] == last["start_byte"]
    assert "有限预算下只保留开头" in direct(last)
    assert last["end_byte"] == len(raw)
    from paper_fetch.models.objects import descriptors

    images = list(descriptors(json.loads((directory / "objects.json").read_bytes())))
    for item, section in zip(images, (one, two), strict=True):
        link = f"![Figure](../../local%20{item['anchor_key']}.png)"
        assert link in direct(section)
        [position] = item["body_positions"]
        assert text.splitlines()[position["line"] - 1][position["column"] - 1 :] == link


def test_rsc_inline_table_and_markdown_share_image_order_and_settled_positions(
    tmp_path,
):
    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.models.schema import RenderOptions
    from paper_fetch.workflow.rendering import build_fetch_envelope
    from tests.support.fetch_fixtures import image_article

    url = "https://example.org/a.png?size=10&amp;scale=2"
    files = {f"#{key}": tmp_path / f"{key}.png" for key in ("f1", "f2")}
    for path in files.values():
        path.write_bytes(GIF)
    markup = f'<p>行首 <img id="f1" alt="Figure" src="{url}"> 和</p><table id="t"><tr><td colspan="2"><img id="f2" src="{url}" alt="结构"></td></tr></table>'
    article = image_article(
        [("表格", markup), ("Next", "<p>After the table.</p>")], files
    )
    result = build_fetch_envelope(
        article,
        modes={"article", "markdown"},
        render=RenderOptions(asset_profile="body", max_tokens="full_text"),
    )
    directory = tmp_path / "reading"
    save_reading_artifacts(directory, envelope=result, output_dir=tmp_path)
    raw = (directory / "body.md").read_bytes()
    index = json.loads((directory / "sections.json").read_bytes())
    assert raw[index["sections"][-1]["start_byte"] :].startswith(b"## Next")
    from paper_fetch.models.objects import descriptors

    items = list(descriptors(json.loads((directory / "objects.json").read_bytes())))
    assert [item["anchor_key"] for item in items if item["no_binary_required"]] == [
        "#t"
    ]
    images = [item for item in items if not item["no_binary_required"]]
    assert [item["anchor_key"] for item in images] == ["#f1", "#f2"]
    for item, expected in zip(
        images,
        ("![Figure](../f1.png)", '<img src="../f2.png" alt="结构">'),
        strict=True,
    ):
        [position] = item["body_positions"]
        line = raw.decode().splitlines()[position["line"] - 1]
        assert line[position["column"] - 1 :].startswith(expected)


def test_body_position_tracks_unique_filename_and_markdown_links_stay_in_archive(
    tmp_path,
):
    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.models.schema import RenderOptions, SupplementaryResult
    from paper_fetch.workflow.rendering import build_fetch_envelope
    from paper_fetch.workflow.supplementary import render_supplementary_index
    from tests.support.fetch_fixtures import image_article

    root = tmp_path / "archive"
    root.mkdir()
    path = root / "a.png"
    outside = tmp_path / "outside.png"
    path.write_bytes(GIF)
    outside.write_bytes(GIF)
    article = image_article(
        [
            (
                "Results",
                '<p>图 <img id="plot" alt="Figure" src="https://cdn.example.test/other/a.png"></p>',
            )
        ],
        {"#plot": path},
    )
    result = build_fetch_envelope(
        article,
        modes={"article", "markdown"},
        render=RenderOptions(asset_profile="body"),
    )
    body = root / "internal"
    save_reading_artifacts(body, envelope=result, output_dir=root)
    lines = (body / "body.md").read_text().splitlines()
    position = lines.index("图 ![Figure](../a.png)") + 1
    from paper_fetch.models.objects import descriptors

    (image,) = descriptors(json.loads((body / "objects.json").read_bytes()))
    assert image["body_positions"] == [{"line": position, "column": 3}]
    index = render_supplementary_index(
        SupplementaryResult(assets=[{"path": str(path)}, {"path": str(outside)}]),
        target_path=body / "supplementary.md",
        archive_root=root,
    )
    assert "[local](<../a.png>)" in index and "outside.png" not in index

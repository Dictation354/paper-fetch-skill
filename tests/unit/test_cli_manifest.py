from __future__ import annotations

import hashlib
import io
import json
import sys
import threading
import time
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Literal
from unittest import mock
from uuid import UUID

import pytest

from paper_fetch import cli
from paper_fetch import runtime as runtime_module
from paper_fetch.acquisition import AcquisitionProvenance
from paper_fetch.cli import commands, fetch_runner
from paper_fetch.cli.progress import FetchProgress
from paper_fetch.delivery import contracts
from paper_fetch.delivery import manifest_io as delivery_io
from paper_fetch.delivery.batch_resume import verify_record_outputs
from paper_fetch.failure import FailureDiagnostics
from paper_fetch.manifest import (
    MANIFEST_RECORD_SCHEMA_VERSION,
    ManifestBuilderDependencies,
    ManifestRecordStatus,
    parse_manifest_record,
)
from paper_fetch.models import schema
from paper_fetch.models.schema import Asset, SemanticLosses
from paper_fetch.providers import _pdf_browser
from paper_fetch.providers.base import ProviderFailure
from paper_fetch.reason_codes import BROWSER_CONTEXT_CREATE_FAILED, RATE_LIMITED
from paper_fetch.tracing import trace_event
from paper_fetch.workflow import resolution
from paper_fetch.workflow.acceptance import (
    AssetAcceptanceStatus,
    OverallAcceptanceStatus,
)
from paper_fetch.workflow.rendering import build_fetch_envelope
from tests.support.workflow_acceptance import _envelope


@pytest.fixture(autouse=True)
def resolved_cli_identity(monkeypatch):
    from tests.support.fetch_fixtures import sample_resolved_query

    monkeypatch.setattr(
        resolution, "resolve_paper", lambda q, **kw: sample_resolved_query(q)
    )


RUN_ID = UUID("10000000-0000-4000-8000-000000000001")
RECORD_ID = UUID("20000000-0000-4000-8000-000000000002")
STARTED_AT = datetime(2026, 7, 10, 8, 0, tzinfo=UTC)
COMPLETED_AT = datetime(2026, 7, 10, 8, 1, tzinfo=UTC)


def _options(
    *,
    output_format: contracts.OutputFormat = "markdown",
    output: str = "-",
    save_markdown_to_disk: bool = False,
    artifact_mode: Literal["none", "markdown-assets", "all"] = "none",
    asset_profile: schema.AssetProfile = "none",
    include_refs: contracts.IncludeRefsMode = "all",
    max_tokens: int | Literal["full_text"] = "full_text",
    require_local_body_assets: bool = False,
    require_full_size_body_assets: bool = False,
) -> contracts.FetchExecutionOptions:
    return contracts.FetchExecutionOptions(
        artifact_mode=artifact_mode,
        asset_profile=asset_profile,
        include_refs=include_refs,
        max_tokens=max_tokens,
        require_local_body_assets=require_local_body_assets,
        require_full_size_body_assets=require_full_size_body_assets,
        output_plan=contracts.FetchOutputPlan(
            output_format=output_format,
            output=output,
            save_markdown_to_disk=save_markdown_to_disk,
        ),
    )


def _batch_command(
    queries: list[str] | tuple[str, ...],
    *,
    batch_results: str | None = None,
    batch_concurrency: int = 1,
    options: contracts.FetchExecutionOptions | None = None,
) -> commands.BatchFetchCommand:
    return commands.BatchFetchCommand(
        queries=tuple(queries),
        options=options or _options(),
        batch_concurrency=batch_concurrency,
        batch_results=batch_results,
    )


def _fixed_deps(
    *, record_ids: tuple[UUID, ...] = (RECORD_ID,)
) -> ManifestBuilderDependencies:
    uuids = iter(record_ids)
    return ManifestBuilderDependencies(
        clock=lambda: COMPLETED_AT,
        uuid_factory=lambda: next(uuids),
    )


def _build_record(
    tmp_path: Path,
    *,
    query: str = "10.1000/acceptance",
    options: contracts.FetchExecutionOptions | None = None,
    result: delivery_io.SingleFetchResult | None = None,
    error: Exception | None = None,
):
    deps = _fixed_deps()
    return delivery_io._build_cli_manifest_record(
        delivery_io.CliManifestBuildContext(
            options=options or _options(),
            output_dir=tmp_path,
            run_id=RUN_ID,
            tool_version="3.1.0",
            deps=deps,
        ),
        delivery_io.CliManifestAttempt(
            index=1,
            query=query,
            started_at=STARTED_AT,
            completed_at=COMPLETED_AT,
        ),
        result=result,
        error=error,
    )


def test_single_manifest_is_explicit_atomic_and_hashes_final_output(
    tmp_path: Path,
) -> None:
    output_path = tmp_path / "article.md"
    manifest_path = tmp_path / "result.manifest.json"
    uuids = iter((RUN_ID, RECORD_ID))
    times = iter((STARTED_AT, COMPLETED_AT))
    deps = ManifestBuilderDependencies(
        clock=lambda: next(times),
        uuid_factory=lambda: next(uuids),
    )
    envelope = build_fetch_envelope(
        _envelope().article,
        modes={"article", "markdown"},
        render=_options().render,
    )

    with (
        mock.patch.object(fetch_runner, "build_runtime_env", return_value={}),
        mock.patch.object(fetch_runner, "fetch_paper", return_value=envelope),
        mock.patch.object(fetch_runner, "package_version", return_value="3.1.0"),
        mock.patch.object(fetch_runner, "DEFAULT_MANIFEST_BUILDER_DEPENDENCIES", deps),
        redirect_stdout(io.StringIO()),
        redirect_stderr(io.StringIO()),
    ):
        exit_code = cli.main(
            [
                "fetch",
                "--query",
                "10.1000/acceptance",
                "--output",
                str(output_path),
                "--output-dir",
                str(tmp_path),
                "--artifact-mode",
                "none",
                "--asset-profile",
                "none",
                "--manifest",
                str(manifest_path),
            ]
        )

    assert exit_code == 0
    assert output_path.exists()
    assert manifest_path.exists()
    assert not output_path.with_suffix(".md.part").exists()
    assert not manifest_path.with_suffix(".json.part").exists()

    record = parse_manifest_record(json.loads(manifest_path.read_text("utf-8")))
    primary = record.output_artifacts[0]
    body = output_path.read_bytes()
    assert record.run_id == RUN_ID
    assert record.record_id == RECORD_ID
    assert record.schema_version == MANIFEST_RECORD_SCHEMA_VERSION == 7
    assert record.tool_version == "3.1.0"
    assert record.started_at == STARTED_AT
    assert record.completed_at == COMPLETED_AT
    assert len(record.request_fingerprint) == 64
    assert record.request.query == "10.1000/acceptance"
    assert record.delivery_binding["format"] == "markdown"
    assert "no_download" not in record.request.parameters
    assert record.error is None
    assert record.acceptance.overall == OverallAcceptanceStatus.COMPLETE
    assert record.acceptance.identity.doi == "10.1000/acceptance"
    assert record.acceptance.provenance.source == "elsevier_xml"
    assert [event.stage for event in record.trace[:2]] == ["resolve", "fulltext"]
    assert record.acceptance.provenance.fallback_codes == ()
    assert primary.scope == "archive" and tmp_path / primary.path == output_path
    assert primary.size == len(body)
    assert primary.sha256 == hashlib.sha256(body).hexdigest()
    assert primary.verification_status == "verified"


def test_single_manifest_hashes_primary_and_saved_markdown_outputs(
    tmp_path: Path,
) -> None:
    output_path = tmp_path / "article.json"
    manifest_path = tmp_path / "result.json"

    with (
        mock.patch.object(fetch_runner, "build_runtime_env", return_value={}),
        mock.patch.object(fetch_runner, "fetch_paper", return_value=_envelope()),
        redirect_stdout(io.StringIO()),
        redirect_stderr(io.StringIO()),
    ):
        exit_code = cli.main(
            [
                "fetch",
                "--query",
                "10.1000/acceptance",
                "--format",
                "json",
                "--output",
                str(output_path),
                "--output-dir",
                str(tmp_path),
                "--save-markdown",
                "--asset-profile",
                "none",
                "--manifest",
                str(manifest_path),
            ]
        )

    record = parse_manifest_record(json.loads(manifest_path.read_text("utf-8")))
    assert exit_code == 0
    assert any(
        tmp_path / artifact.path == output_path for artifact in record.output_artifacts
    )
    assert {artifact.kind for artifact in record.output_artifacts} == {
        "primary_json",
        "saved_markdown",
        "reading_markdown",
        "section_index",
        "object_index",
        "diagnostic",
    }
    for artifact in record.output_artifacts:
        body = (tmp_path / artifact.path).read_bytes()
        assert artifact.size == len(body)
        assert artifact.sha256 == hashlib.sha256(body).hexdigest()
        assert artifact.verification_status == "verified"


@pytest.mark.parametrize("explicit_relative_path", [False, True])
def test_primary_and_saved_markdown_share_one_file_snapshot(
    tmp_path, monkeypatch, capsys, explicit_relative_path
):
    deps = ManifestBuilderDependencies()
    digest = mock.Mock(wraps=deps.sha256)
    observed = replace(deps, sha256=digest)
    monkeypatch.setattr(
        fetch_runner,
        "DEFAULT_MANIFEST_BUILDER_DEPENDENCIES",
        observed,
    )
    monkeypatch.setattr(fetch_runner, "build_runtime_env", lambda: {})
    monkeypatch.setattr(fetch_runner, "fetch_paper", lambda *a, **kw: _envelope())
    monkeypatch.chdir(tmp_path)
    args = ["fetch", "10.1000/acceptance", "--output-dir", ".", "--save-markdown"]
    if explicit_relative_path:
        args.extend(["--output", "unknown_unknown_Acceptance_Article.md"])
    assert cli.main(args) == 0
    receipt = json.loads(capsys.readouterr().out)
    record = parse_manifest_record(
        json.loads(Path(receipt["manifest_path"]).read_text("utf-8"))
    )
    primary, saved = record.output_artifacts[:2]
    assert (primary.kind, saved.kind) == ("primary_markdown", "saved_markdown")
    assert primary.path == saved.path
    path = tmp_path / primary.path
    assert receipt["output_paths"] == [str(path)]
    assert primary.sha256 == saved.sha256 == deps.sha256(path)
    assert digest.call_args_list.count(mock.call(path)) == 1

    parameters = record.request.parameters
    assert verify_record_outputs(tmp_path, record, parameters, observed) is record
    # Verification hashes the opened descriptor without reopening by name.
    assert digest.call_args_list.count(mock.call(path)) == 1
    path.write_bytes(b"x" * primary.size)
    assert verify_record_outputs(tmp_path, record, parameters, observed) is None


@pytest.mark.parametrize("profile", ["none", "body"])
def test_resume_reads_each_asset_json_once(tmp_path, monkeypatch, capsys, profile):
    from paper_fetch.delivery import archive_reader

    monkeypatch.setattr(fetch_runner, "build_runtime_env", lambda: {})
    monkeypatch.setattr(fetch_runner, "fetch_paper", lambda *a, **kw: _envelope())
    assert (
        cli.main(
            [
                "fetch",
                "10.1000/acceptance",
                "--format",
                "json",
                "--asset-profile",
                profile,
                "--output-dir",
                str(tmp_path),
            ]
        )
        == 0
    )
    receipt = json.loads(capsys.readouterr().out)
    record = parse_manifest_record(
        json.loads(Path(receipt["manifest_path"]).read_text())
    )
    deps = ManifestBuilderDependencies()
    digest = mock.Mock(wraps=deps.sha256)
    observed = replace(deps, sha256=digest)
    with mock.patch.object(
        archive_reader, "read_scoped_file", wraps=archive_reader.read_scoped_file
    ) as read:
        assert (
            verify_record_outputs(tmp_path, record, record.request.parameters, observed)
            is record
        )
    paths = [
        Path(a.path)
        for a in record.output_artifacts
        if a.kind in {"primary_json", "object_index"}
    ]
    assert len(paths) == 2
    for path in paths:
        assert (
            digest.call_args_list.count(mock.call(path))
            + sum(Path(c.args[1]) == path for c in read.call_args_list)
            == 1
        )
        path = tmp_path / path
        original = path.read_bytes()
        path.write_bytes(b" " * len(original))
        assert (
            verify_record_outputs(tmp_path, record, record.request.parameters, observed)
            is None
        )
        path.write_bytes(original)


def test_single_default_writes_an_independent_manifest(tmp_path: Path) -> None:
    with (
        mock.patch.object(fetch_runner, "build_runtime_env", return_value={}),
        mock.patch.object(
            fetch_runner, "resolve_cli_download_dir", return_value=tmp_path
        ),
        mock.patch.object(fetch_runner, "fetch_paper", return_value=_envelope()),
        mock.patch(
            "paper_fetch.delivery.manifest_io.write_manifest_record"
        ) as write_manifest,
        redirect_stdout(io.StringIO()),
        redirect_stderr(io.StringIO()),
    ):
        exit_code = cli.main(
            [
                "fetch",
                "--query",
                "10.1000/acceptance",
                "--artifact-mode",
                "none",
                "--asset-profile",
                "none",
            ]
        )

    assert exit_code == 0
    assert write_manifest.call_count == 1


def test_single_manifest_cannot_overwrite_the_primary_output(tmp_path: Path) -> None:
    output_path = tmp_path / "article.md"
    stderr = io.StringIO()

    with (
        mock.patch.object(fetch_runner, "build_runtime_env", return_value={}),
        mock.patch.object(fetch_runner, "fetch_paper", return_value=_envelope()),
        redirect_stdout(io.StringIO()),
        redirect_stderr(stderr),
    ):
        exit_code = cli.main(
            [
                "fetch",
                "--query",
                "10.1000/acceptance",
                "--output",
                str(output_path),
                "--output-dir",
                str(tmp_path),
                "--manifest",
                str(output_path),
            ]
        )

    assert exit_code == 1
    assert "\n# Acceptance Article\n" in output_path.read_text("utf-8")
    assert "must not overwrite" in json.loads(stderr.getvalue())["reason"]


def test_single_failure_manifest_preserves_exit_code_and_null_output_fields(
    tmp_path: Path,
) -> None:
    manifest_path = tmp_path / "failed.json"
    uuids = iter((RUN_ID, RECORD_ID))
    times = iter((STARTED_AT, COMPLETED_AT))
    deps = ManifestBuilderDependencies(
        clock=lambda: next(times),
        uuid_factory=lambda: next(uuids),
    )
    stderr = io.StringIO()

    with (
        mock.patch.object(fetch_runner, "build_runtime_env", return_value={}),
        mock.patch.object(
            fetch_runner,
            "fetch_paper",
            side_effect=ProviderFailure(
                "no_access", "Forbidden", warnings=["license required"]
            ),
        ),
        mock.patch.object(fetch_runner, "package_version", return_value="3.1.0"),
        mock.patch.object(fetch_runner, "DEFAULT_MANIFEST_BUILDER_DEPENDENCIES", deps),
        redirect_stdout(io.StringIO()),
        redirect_stderr(stderr),
    ):
        exit_code = cli.main(
            [
                "fetch",
                "--query",
                "10.1000/acceptance",
                "--output-dir",
                str(tmp_path),
                "--manifest",
                str(manifest_path),
            ]
        )

    record = parse_manifest_record(json.loads(manifest_path.read_text("utf-8")))
    assert exit_code == 1
    assert json.loads(stderr.getvalue())["status"] == "no_access"
    assert record.record_status == ManifestRecordStatus.FAILED
    assert record.error is not None
    assert record.error.status == "no_access"
    assert all(a.kind == "diagnostic" for a in record.output_artifacts)
    assert record.warnings == ("license required",)


def test_failed_manifest_preserves_browser_runtime_stage_code_and_summary(
    tmp_path: Path,
) -> None:
    error = ProviderFailure(
        BROWSER_CONTEXT_CREATE_FAILED,
        "runtime_prepare: Chromium exited. stderr: profile locked",
        trace=[
            trace_event(
                "runtime_prepare",
                "wiley_html",
                "fail",
                code=BROWSER_CONTEXT_CREATE_FAILED,
                message="Chromium stderr: profile locked",
            )
        ],
    )

    record = _build_record(tmp_path, error=error)

    assert record.record_status == ManifestRecordStatus.FAILED
    assert record.error is not None
    assert record.error.status == BROWSER_CONTEXT_CREATE_FAILED
    assert record.trace[0].stage == "runtime_prepare"
    assert record.trace[0].code == BROWSER_CONTEXT_CREATE_FAILED
    assert record.trace[0].message == "Chromium stderr: profile locked"
    assert BROWSER_CONTEXT_CREATE_FAILED in record.acceptance.provenance.failure_codes


def test_successful_pdf_fallback_keeps_html_browser_failure_degraded(
    tmp_path: Path,
) -> None:
    envelope = _envelope(
        trace=[
            trace_event(
                "fulltext",
                "wiley_html",
                "fail",
                code="browser_runtime_prepare_timeout",
                message="Chromium preparation timed out.",
            ),
            trace_event("fulltext", "wiley_pdf_fallback", "ok"),
        ]
    )

    record = _build_record(
        tmp_path,
        result=delivery_io.SingleFetchResult(envelope),
    )

    assert record.error is None
    assert record.acceptance.overall == OverallAcceptanceStatus.DEGRADED
    assert (
        "browser_runtime_prepare_timeout" in record.acceptance.provenance.failure_codes
    )
    assert (
        "browser_runtime_prepare_timeout" in record.acceptance.provenance.fallback_codes
    )


@pytest.mark.parametrize(
    ("case", "asset_profile", "overall", "asset_status"),
    [
        (
            "complete",
            "none",
            OverallAcceptanceStatus.COMPLETE,
            AssetAcceptanceStatus.NOT_REQUESTED,
        ),
        (
            "metadata_only",
            "none",
            OverallAcceptanceStatus.LIMITED,
            AssetAcceptanceStatus.NOT_REQUESTED,
        ),
        (
            "preview_degraded",
            "body",
            OverallAcceptanceStatus.DEGRADED,
            AssetAcceptanceStatus.DEGRADED,
        ),
        (
            "asset_failed",
            "body",
            OverallAcceptanceStatus.DEGRADED,
            AssetAcceptanceStatus.FAILED,
        ),
    ],
)
def test_cli_adapter_exposes_fulltext_limited_and_asset_acceptance(
    tmp_path: Path,
    case: str,
    asset_profile: schema.AssetProfile,
    overall: OverallAcceptanceStatus,
    asset_status: AssetAcceptanceStatus,
) -> None:
    if case == "complete":
        envelope = build_fetch_envelope(
            _envelope().article, modes={"article", "markdown"}, render=_options().render
        )
    elif case == "metadata_only":
        envelope = _envelope("metadata_only")
    elif case == "preview_degraded":
        from tests.support.wiley_page_assets import png_bytes

        preview_path = tmp_path / "preview.png"
        preview_path.write_bytes(png_bytes(120, 90))
        envelope = _envelope(
            assets=[
                Asset(
                    kind="figure",
                    heading="Figure 1",
                    path=str(preview_path),
                    preview_url="https://example.test/preview/1.png",
                    download_url="https://example.test/preview/1.png",
                    download_tier="preview",
                )
            ]
        )
    else:
        envelope = _envelope(
            asset_failures=[
                {
                    "kind": "figure",
                    "reason": "asset_download_failed",
                    "source_url": "https://example.test/figure-1.png",
                }
            ]
        )
    record = _build_record(
        tmp_path,
        options=_options(asset_profile=asset_profile),
        result=delivery_io.SingleFetchResult(envelope),
    )

    assert record.error is None
    assert record.acceptance.overall == overall
    assert record.acceptance.asset.status == asset_status


def test_cli_manifest_fingerprint_and_acceptance_include_strict_asset_flags(
    tmp_path: Path,
) -> None:
    envelope = _envelope(
        assets=[
            Asset(
                kind="figure",
                heading="Figure 1",
                url="https://example.test/figure-1.png",
            )
        ]
    )
    default = _build_record(
        tmp_path,
        options=_options(asset_profile="body"),
        result=delivery_io.SingleFetchResult(envelope),
    )
    strict = _build_record(
        tmp_path,
        options=_options(
            asset_profile="body",
            require_local_body_assets=False,
            require_full_size_body_assets=True,
        ),
        result=delivery_io.SingleFetchResult(envelope),
    )

    assert strict.request.parameters["strategy"] == {
        "allow_metadata_only_fallback": True,
        "asset_profile": "body",
        "require_local_body_assets": True,
        "require_full_size_body_assets": True,
    }
    assert strict.request_fingerprint != default.request_fingerprint
    assert strict.acceptance.asset.require_local_body_assets is True
    assert strict.acceptance.asset.require_full_size_body_assets is True
    assert strict.acceptance.asset.local_body_assets_satisfied is False
    assert strict.acceptance.fetch.status.value == "ok"
    assert strict.acceptance.overall == OverallAcceptanceStatus.DEGRADED


def test_springer_formula_rendition_aliases_produce_complete_manifest(
    tmp_path: Path,
) -> None:
    from paper_fetch.providers._springer_html import replay_springer_html
    from paper_fetch.providers.springer import SpringerClient
    from paper_fetch.source_snapshot import SourceSnapshotBundle
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
    from tests.support.verification.source_audit import audit_source
    from tests.support.wiley_page_assets import png_bytes

    doi = "10.1038/nature16457"
    landing = "https://www.nature.com/articles/nature16457"
    full = "https://media.springernature.com/full/springer-static/image/art%3A10.1038%2Fnature16457/MediaObjects/41586_2016_BFnature16457_IEq{}_HTML.gif"
    urls = [
        full.format(i).replace("/full/", f"/lw{size}/")
        for i, size in enumerate((220, 40, 35, 80), 1)
    ]
    equations = " ".join(
        f'Estimate {i} <img src="{url}"> is positive.' for i, url in enumerate(urls, 1)
    )
    body = "The measured values were recorded prior to the experiment. " * 18
    html = f"""<html><head><meta name="citation_doi" content="{doi}"><meta name="citation_title" content="Formula study"></head><body>
    <article><h1 class="c-article-title" data-test="article-title">Formula study</h1><div class="c-article-body"><div class="main-content">
    <section data-title="Abstract"><h2>Abstract</h2><p>Each coefficient was checked.</p></section>
    <section data-title="Introduction"><h2>Introduction</h2><p>{body}</p></section>
    <section data-title="Results"><h2>Results</h2><p>{equations}</p><p>Evidence supports these results.</p></section>
    </div></div></article></body></html>"""
    metadata = dict(doi=doi, title="Formula study")
    bundle = SourceSnapshotBundle(
        dict(
            source_url=landing,
            parameters={},
            doi=doi,
            content_type="text/html",
            charset="utf-8",
            representation="html",
            provider="springer",
            route="direct_html",
        ),
        metadata,
        html.encode(),
        {},
    )
    files = {full.format(i): png_bytes(640 + i, 480) for i in range(1, 5)}
    transport = FixtureHtmlTransport(
        {url: http_response(url, body, "image/png") for url, body in files.items()}
    )
    client = SpringerClient(transport, {})
    with runtime_module.RuntimeContext(
        env={}, asset_profile="body", transport=transport
    ) as context:
        raw = replay_springer_html(client, bundle, context)
        extracted_assets = raw.content.extracted_assets
        assert [a.get("preview_url") or a["url"] for a in extracted_assets] == urls
        result = client.download_related_assets(
            doi, metadata, raw, tmp_path, asset_profile="body", context=context
        )
        assert not result["asset_failures"]
        downloaded_assets = result["assets"]
        assert sorted(c["url"] for c in transport.calls) == sorted(files)
        by_id = {a["object_id"]: a for a in downloaded_assets}
        for i, source in enumerate(extracted_assets, 1):
            acquired = by_id[source["object_id"]]
            assert acquired["representation_id"] == source["representation_id"]
            assert acquired["download_url"] == full.format(i)
            assert Path(acquired["path"]).read_bytes() == files[full.format(i)]
        article = client.to_article_model(
            metadata, raw, downloaded_assets=downloaded_assets, context=context
        )
        article.acquisition = AcquisitionProvenance(
            "springer", "direct_html", "html", "http"
        )
        article.trace = [
            trace_event("resolve", "doi_selected", "ok"),
            trace_event(
                "fulltext", "springer", "ok", provider="springer", route="direct_html"
            ),
        ]
        context.artifact_store.audit_article_assets(
            article, asset_profile="body", archive_enabled=True
        )
        from paper_fetch.workflow.acceptance.source_audit import (
            audit_source as source_facts,
        )

        assert not audit_source(raw.content, article)["checks"]["issues"]
        article.source_evidence = source_facts(raw.content, article)
        assert not article.source_evidence["checks"]["issues"]
        envelope = build_fetch_envelope(
            article,
            modes={"article", "markdown"},
            render=schema.RenderOptions(asset_profile="body", include_refs="all"),
        )

    output_path = tmp_path / "nature16457.md"
    manifest_path = tmp_path / "nature16457.manifest.json"
    with (
        mock.patch.object(fetch_runner, "build_runtime_env", return_value={}),
        mock.patch.object(fetch_runner, "fetch_paper", return_value=envelope),
        redirect_stdout(io.StringIO()),
        redirect_stderr(io.StringIO()),
    ):
        exit_code = cli.main(
            [
                "fetch",
                "--query",
                envelope.doi,
                "--output",
                str(output_path),
                "--output-dir",
                str(tmp_path),
                "--artifact-mode",
                "markdown-assets",
                "--asset-profile",
                "body",
                "--manifest",
                str(manifest_path),
            ]
        )

    assert exit_code == 0
    record = parse_manifest_record(json.loads(manifest_path.read_text("utf-8")))
    assert len(downloaded_assets) == 4
    assert record.acceptance.overall == OverallAcceptanceStatus.COMPLETE
    assert record.acceptance.asset.status == AssetAcceptanceStatus.COMPLETE
    assert record.acceptance.asset.discovered == 4
    assert record.acceptance.asset.local == 4
    assert record.acceptance.asset.full_size == 4
    assert record.acceptance.asset.failed == 0
    assert record.acceptance.asset.remote_only_count == 0
    assert record.acceptance.asset.issue_codes == ()


def test_cli_adapter_publishes_semantic_losses(tmp_path: Path) -> None:
    envelope = _envelope(
        losses=SemanticLosses(
            table_fallback_count=2,
            table_layout_degraded_count=1,
            table_semantic_loss_count=1,
            formula_missing_count=3,
        )
    )
    record = _build_record(
        tmp_path,
        result=delivery_io.SingleFetchResult(envelope),
    )

    losses = record.acceptance.content.semantic_losses
    assert losses.table_fallback_count == 2
    assert losses.table_layout_degraded_count == 1
    assert losses.table_semantic_loss_count == 1
    assert losses.formula_missing_count == 3


def test_batch_rate_limit_streams_one_terminal_record_per_input_and_aborts_lane(
    tmp_path: Path,
) -> None:
    results_path = tmp_path / "results.jsonl"
    command = _batch_command(
        ["10.1016/first", "10.1016/second", "10.1016/third"],
        batch_results=str(results_path),
    )
    calls: list[str] = []

    def run_single(_options, *, query: str, **_kwargs):
        calls.append(query)
        raise ProviderFailure(
            RATE_LIMITED,
            "Slow down.",
            retry_after_seconds=7,
        )

    record_ids = (
        UUID("20000000-0000-4000-8000-000000000001"),
        UUID("20000000-0000-4000-8000-000000000002"),
        UUID("20000000-0000-4000-8000-000000000003"),
    )
    with (
        mock.patch.object(fetch_runner, "run_single_fetch", side_effect=run_single),
        mock.patch(
            "paper_fetch.runtime.build_http_transport_for_context",
            return_value=object(),
        ),
    ):
        exit_code = fetch_runner.run_batch_fetch(
            command,
            output_dir=tmp_path,
            runtime_env={},
            manifest_deps=_fixed_deps(record_ids=record_ids),
            run_id=RUN_ID,
            tool_version="3.1.0",
        )

    records = [
        parse_manifest_record(json.loads(line))
        for line in results_path.read_text("utf-8").splitlines()
    ]
    assert exit_code == 1
    assert calls == ["10.1016/first"]
    assert len(records) == 3
    assert {record.index for record in records} == {1, 2, 3}
    assert len({record.record_id for record in records}) == 3
    assert {record.run_id for record in records} == {RUN_ID}
    assert [record.error.status if record.error else "ok" for record in records] == [
        RATE_LIMITED,
        "aborted",
        "aborted",
    ]
    assert [record.record_status for record in records] == [
        ManifestRecordStatus.FAILED,
        ManifestRecordStatus.ABORTED,
        ManifestRecordStatus.ABORTED,
    ]
    for record in records:
        [diagnostic] = record.output_artifacts
        assert diagnostic.kind == "diagnostic"
        path = tmp_path / ".paper-fetch-results" / str(RUN_ID) / str(record.index)
        assert tmp_path / diagnostic.path == path / "diagnostics.json"
        details = json.loads((tmp_path / diagnostic.path).read_text())
        assert details["status"] == record.error.status
        assert details["retry_after_seconds"] == 7
        assert (
            parse_manifest_record(json.loads((path / "manifest.json").read_text()))
            == record
        )


def test_batch_rate_limit_keeps_an_unrelated_provider_lane_running(
    tmp_path: Path,
) -> None:
    results_path = tmp_path / "results.jsonl"
    command = _batch_command(
        [
            "10.1016/limited",
            "10.1111/continues",
            "10.1016/aborted",
        ],
        batch_results=str(results_path),
    )
    calls: list[str] = []

    def run_single(_options, *, query: str, **_kwargs):
        calls.append(query)
        if query == "10.1016/limited":
            raise ProviderFailure(RATE_LIMITED, "Slow down.")
        envelope = _envelope()
        envelope.doi = query
        if envelope.article is not None:
            envelope.article.doi = query
        return delivery_io.SingleFetchResult(envelope)

    with (
        mock.patch.object(fetch_runner, "run_single_fetch", side_effect=run_single),
        mock.patch(
            "paper_fetch.runtime.build_http_transport_for_context",
            return_value=object(),
        ),
    ):
        exit_code = fetch_runner.run_batch_fetch(
            command,
            output_dir=tmp_path,
            runtime_env={},
            manifest_deps=_fixed_deps(
                record_ids=(
                    UUID("30000000-0000-4000-8000-000000000001"),
                    UUID("30000000-0000-4000-8000-000000000002"),
                    UUID("30000000-0000-4000-8000-000000000003"),
                )
            ),
            run_id=RUN_ID,
            tool_version="3.1.0",
        )

    records = [
        parse_manifest_record(json.loads(line))
        for line in results_path.read_text("utf-8").splitlines()
    ]
    assert exit_code == 1
    assert calls == ["10.1016/limited", "10.1111/continues"]
    assert [record.error.status if record.error else "ok" for record in records] == [
        RATE_LIMITED,
        "ok",
        "aborted",
    ]


def test_batch_generic_exception_is_failed_and_does_not_drop_later_input(
    tmp_path: Path,
) -> None:
    results_path = tmp_path / "results.jsonl"
    command = _batch_command(
        ["broken title", "10.1000/acceptance"],
        batch_results=str(results_path),
    )

    def run_single(_options, *, query: str, **_kwargs):
        if query == "broken title":
            raise RuntimeError("worker exploded")
        return delivery_io.SingleFetchResult(_envelope())

    with (
        mock.patch.object(fetch_runner, "run_single_fetch", side_effect=run_single),
        mock.patch(
            "paper_fetch.runtime.build_http_transport_for_context",
            return_value=object(),
        ),
    ):
        exit_code = fetch_runner.run_batch_fetch(
            command,
            output_dir=tmp_path,
            runtime_env={},
            manifest_deps=_fixed_deps(
                record_ids=(
                    UUID("40000000-0000-4000-8000-000000000001"),
                    UUID("40000000-0000-4000-8000-000000000002"),
                )
            ),
            run_id=RUN_ID,
            tool_version="3.1.0",
        )

    records = [
        parse_manifest_record(json.loads(line))
        for line in results_path.read_text("utf-8").splitlines()
    ]
    assert exit_code == 1
    assert [record.error.status if record.error else "ok" for record in records] == [
        "error",
        "ok",
    ]
    assert records[0].record_status == ManifestRecordStatus.FAILED
    assert records[0].error is not None
    assert records[0].error.reason == "worker exploded"


@pytest.mark.parametrize("target", ["paper", "supplementary"])
@pytest.mark.parametrize(
    ("code", "retryable", "calls"),
    [("no_result", None, 1), ("error", False, 1), ("error", True, 2)],
)
def test_batch_reuses_only_definitive_resolution_failures(
    tmp_path, monkeypatch, target, code, retryable, calls
):
    results = tmp_path / "results.jsonl"
    command = _batch_command(
        ["Unresolved article title"],
        batch_results=str(results),
        options=replace(_options(), target=target),
    )
    failure = ProviderFailure(
        code,
        "Title lookup failed",
        diagnostics=FailureDiagnostics(stage="identity", retryable=retryable),
        trace=[trace_event("resolve", "resolver", "fail")],
    )
    resolve = mock.Mock(side_effect=failure)
    monkeypatch.setattr(resolution, "resolve_paper", resolve)
    with mock.patch.object(fetch_runner, "ArchiveIndex") as index:
        assert (
            fetch_runner.run_batch_fetch(command, output_dir=tmp_path, runtime_env={})
            == 1
        )
    index.assert_not_called()
    assert resolve.call_count == calls
    record = parse_manifest_record(json.loads(results.read_text("utf-8")))
    assert record.error.status == code
    assert record.error.stage == "identity"
    assert record.error.retryable is retryable
    assert [event.stage for event in record.trace] == ["resolve"]


def test_batch_resolution_and_queue_time_do_not_consume_fetch_deadline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    results_path = tmp_path / "results.jsonl"
    command = _batch_command(
        ["First generic paper title", "Second generic paper title"],
        batch_results=str(results_path),
    )
    clock = [300.0]
    observed: list[dict[str, object]] = []

    def resolve(query: str, *, context):
        context.request_started_at = 100.0
        return SimpleNamespace(
            query=query,
            provider_hint="test-provider",
            landing_url=None,
            # Keep the deadline regression independent of canonical DOI
            # deduplication; each logical paper must own one fetch slot here.
            doi=f"10.1000/{query.split()[0].lower()}",
        )

    def run_single(_options, *, query, context, **_kwargs):
        observed.append(
            {
                "query": query,
                "request_started_at": context.request_started_at,
                "deadline": context.initialize_deadline(120.0),
                "remaining": context.remaining_seconds(),
                "session_cache": dict(context.session_cache),
            }
        )
        clock[0] += 200.0
        return delivery_io.SingleFetchResult(_envelope())

    monkeypatch.setattr(runtime_module.time, "monotonic", lambda: clock[0])
    with (
        mock.patch.object(resolution, "resolve_paper", side_effect=resolve),
        mock.patch.object(fetch_runner, "run_single_fetch", side_effect=run_single),
        mock.patch(
            "paper_fetch.runtime.build_http_transport_for_context",
            return_value=object(),
        ),
    ):
        exit_code = fetch_runner.run_batch_fetch(
            command,
            output_dir=tmp_path,
            runtime_env={},
            manifest_deps=_fixed_deps(
                record_ids=(
                    RECORD_ID,
                    UUID("20000000-0000-4000-8000-000000000003"),
                )
            ),
            run_id=RUN_ID,
            tool_version="3.1.0",
        )

    assert exit_code == 0
    assert [item["request_started_at"] for item in observed] == [300.0, 500.0]
    assert [item["deadline"] for item in observed] == [420.0, 620.0]
    assert [item["remaining"] for item in observed] == [120.0, 120.0]
    assert all(item["session_cache"] for item in observed)


def test_metadata_only_batch_retains_results_with_nonzero_exit(tmp_path: Path) -> None:
    results_path = tmp_path / "results.jsonl"
    command = _batch_command(
        ["10.1000/acceptance"],
        batch_results=str(results_path),
    )
    outcome = delivery_io.SingleFetchResult(_envelope("metadata_only"))

    with (
        mock.patch.object(fetch_runner, "run_single_fetch", return_value=outcome),
        mock.patch(
            "paper_fetch.runtime.build_http_transport_for_context",
            return_value=object(),
        ),
    ):
        exit_code = fetch_runner.run_batch_fetch(
            command,
            output_dir=tmp_path,
            runtime_env={},
            manifest_deps=_fixed_deps(),
            run_id=RUN_ID,
            tool_version="3.1.0",
        )

    record = parse_manifest_record(json.loads(results_path.read_text("utf-8").strip()))
    assert exit_code == 1
    assert record.error is None
    assert record.acceptance.overall == OverallAcceptanceStatus.LIMITED
    assert record.acceptance.content.has_fulltext is False


def test_batch_rejects_single_manifest_option(tmp_path: Path) -> None:
    query_file = tmp_path / "queries.txt"
    query_file.write_text("10.1000/acceptance\n", encoding="utf-8")
    stderr = io.StringIO()

    with redirect_stderr(stderr), pytest.raises(SystemExit) as raised:
        cli.main(
            [
                "fetch",
                "--query-file",
                str(query_file),
                "--manifest",
                str(tmp_path / "single.json"),
            ]
        )

    assert raised.value.code == 2
    assert "single-paper only" in stderr.getvalue()


def test_batch_results_conflict_suggests_explicit_new_path_and_overwrite(
    tmp_path, capsys
):
    queries = tmp_path / "queries.txt"
    queries.write_text("10.1000/acceptance\n")
    results = tmp_path / "existing.jsonl"
    results.write_text("existing results\n")
    assert (
        cli.main(
            [
                "fetch",
                "--query-file",
                str(queries),
                "--output-dir",
                str(tmp_path),
                "--batch-results",
                str(results),
            ]
        )
        == 1
    )
    reason = json.loads(capsys.readouterr().err)["reason"]
    assert str(results) in reason
    assert "new --batch-results path" in reason and "--overwrite" in reason
    assert results.read_text() == "existing results\n"


@pytest.mark.parametrize("batch", [False, True])
def test_science_occupancy_retains_resolved_identity_and_trace(
    batch, monkeypatch, tmp_path, capsys
):
    from paper_fetch.config import XDG_DATA_HOME_ENV_VAR
    from paper_fetch.providers import _pdf_common
    from paper_fetch.providers.browser_runtime.types import BrowserRuntimeFailure
    from paper_fetch.providers.browser_workflow.shared import (
        default_browser_workflow_deps,
    )
    from paper_fetch.providers.science import ScienceClient
    from paper_fetch.resolve.query import ResolvedQuery
    from paper_fetch.workflow import fulltext

    doi = "10.1126/science.example"
    url = f"https://www.science.org/doi/full/{doi}"
    query = "Example Science Article"
    env = {XDG_DATA_HOME_ENV_VAR: str(tmp_path)}
    reason = "browser_profile_external_occupancy"
    occupancy = mock.Mock(
        side_effect=BrowserRuntimeFailure(reason, "Native profile is occupied")
    )
    pdf = mock.Mock(
        side_effect=_pdf_common.PdfFetchFailure(
            "pdf_download_failed", "HTTP PDF unavailable"
        )
    )
    deps = replace(
        default_browser_workflow_deps(),
        ensure_runtime_ready=lambda runtime: None,
        fetch_html_with_browser=occupancy,
    )
    client = ScienceClient(transport=mock.Mock(), env=env, deps=deps)
    monkeypatch.setattr(_pdf_browser, "fetch_pdf_over_http", pdf)
    monkeypatch.setattr(
        runtime_module.RuntimeContext, "get_clients", lambda self: {"science": client}
    )
    monkeypatch.setattr(fetch_runner, "build_runtime_env", lambda: env)
    monkeypatch.setattr(
        fulltext,
        "fetch_metadata_for_resolved_query",
        lambda *args, **kwargs: (
            {"doi": doi, "title": query, "landing_page_url": url},
            "science",
            [trace_event("metadata", "crossref", "ok")],
        ),
    )

    def resolve(value, **kwargs):
        return ResolvedQuery(
            query=value,
            query_kind="title",
            doi=doi,
            landing_url=url,
            provider_hint="science",
            confidence=1.0,
            candidates=[],
        )

    monkeypatch.setattr(resolution, "resolve_paper", resolve)
    command = ["fetch", "--output-dir", str(tmp_path)]
    if batch:
        queries = tmp_path / "queries.txt"
        queries.write_text(query + "\n")
        command.extend(["--query-file", str(queries)])
    else:
        command.extend(["--query", query])
    assert cli.main(command) == 1
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["status"] == "failed"
    assert receipt["doi"] == doi
    assert reason in receipt["failure_codes"]
    assert receipt["error"]["provider"] == "science"
    manifest = json.loads(Path(receipt["manifest_path"]).read_text())
    assert manifest["error"]["error_category"] == reason
    assert reason in [event.get("code") for event in manifest["trace"]]
    assert any(event["stage"] == "resolve" for event in manifest["trace"])
    assert any(event["stage"] == "metadata" for event in manifest["trace"])
    occupancy.assert_called_once()
    pdf.assert_called_once()


def test_single_progress_jsonl_keeps_stdout_and_manifest_identical(
    tmp_path, monkeypatch, capsys
):
    envelope = _envelope()

    def fetch(*_args, context, **_kwargs):
        context.report_progress("stage", stage="identity")
        context.report_progress("stage", stage="fetching")
        return envelope

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    manifest = tmp_path / "record.json"
    assert (
        cli.main(
            [
                "fetch",
                "--query",
                "10.1000/acceptance",
                "--progress",
                "jsonl",
                "--format",
                "json",
                "--output",
                "-",
                "--artifact-mode",
                "none",
                "--output-dir",
                str(tmp_path),
                "--manifest",
                str(manifest),
            ]
        )
        == 0
    )
    output = capsys.readouterr()
    assert json.loads(output.out)
    assert "paper_fetch_progress" not in output.out
    events = [json.loads(line) for line in output.err.splitlines()]
    assert [event["type"] for event in events] == [
        "run_started",
        "stage",
        "stage",
        "stage",
        "stage",
        "terminal",
    ]
    assert [event.get("stage") for event in events[1:-1]] == [
        "queued",
        "identity",
        "fetching",
        "writing",
    ]
    record = json.loads(manifest.read_text())
    assert events[-1]["record"] == record
    assert all(event["run_id"] == record["run_id"] for event in events)
    assert events[-1]["index"] == 1


@pytest.mark.parametrize("stage", ["identity", "assets", "writing"])
def test_single_cancel_at_execution_boundaries_prevents_output(
    tmp_path, monkeypatch, capsys, stage
):
    original_emit = FetchProgress.emit

    def emit(progress, event, index, **data):
        original_emit(progress, event, index, **data)
        if event == "stage" and data.get("stage") == stage:
            progress.control(
                {
                    "protocol_version": 1,
                    "run_id": progress.run_id,
                    "command": "cancel",
                    "index": 1,
                }
            )

    def fetch(*_args, context, **_kwargs):
        context.report_progress("stage", stage="identity")
        context.raise_if_cancelled()
        context.report_progress("stage", stage="assets")
        context.raise_if_cancelled()
        return _envelope()

    monkeypatch.setattr(FetchProgress, "emit", emit)
    monkeypatch.setattr(FetchProgress, "start_control", lambda _self: None)
    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    manifest = tmp_path / "record.json"
    assert (
        cli.main(
            [
                "fetch",
                "--query",
                "10.1000/acceptance",
                "--progress",
                "jsonl",
                "--control-stdin",
                "--format",
                "markdown",
                "--output-dir",
                str(tmp_path),
                "--manifest",
                str(manifest),
            ]
        )
        == 1
    )
    assert not list(tmp_path.glob("*.md"))
    events = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
    terminals = [event for event in events if event["type"] == "terminal"]
    assert len(terminals) == 1
    assert terminals[0]["record"] == json.loads(manifest.read_text())
    assert terminals[0]["record"]["record_status"] == "aborted"


def test_control_validation_eof_and_finished_race(tmp_path, monkeypatch, capsys):
    progress = FetchProgress("jsonl", RUN_ID, 2)
    progress.control(
        {"protocol_version": 1, "run_id": "old", "command": "cancel", "index": 1}
    )
    progress.control(
        {
            "protocol_version": 1,
            "run_id": str(RUN_ID),
            "command": "cancel",
            "index": True,
        }
    )
    assert not progress.is_cancelled(1)
    record = _build_record(tmp_path, result=delivery_io.SingleFetchResult(_envelope()))
    progress.complete(1, lambda _cancelled: record)
    progress.control(
        {"protocol_version": 1, "run_id": str(RUN_ID), "command": "cancel", "index": 1}
    )
    assert not progress.is_cancelled(1)
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json\n"))
    progress.read_control()
    assert progress.is_cancelled(2)
    events = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
    assert [
        event["status"] for event in events if event["type"] == "cancel_response"
    ] == ["stale_run", "invalid_command", "already_finished", "invalid_command"]


@pytest.mark.parametrize("cancel_indexes", [(1,), (2,), (1, 2)])
def test_batch_duplicate_cancellation_preserves_other_dependants(
    tmp_path, monkeypatch, capsys, cancel_indexes
):
    progress_ref = []
    monkeypatch.setattr(
        FetchProgress,
        "start_control",
        lambda progress: progress_ref.append(progress),
    )
    fetched = []

    def fetch(*_args, context, **_kwargs):
        fetched.append(True)
        progress = progress_ref[0]
        for index in cancel_indexes:
            progress.control(
                {
                    "protocol_version": 1,
                    "run_id": progress.run_id,
                    "command": "cancel",
                    "index": index,
                }
            )
        context.raise_if_cancelled()
        return _envelope()

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    queries = tmp_path / "queries.txt"
    queries.write_text("10.1000/acceptance\n10.1000/acceptance\n")
    cli.main(
        [
            "fetch",
            "--query-file",
            str(queries),
            "--progress",
            "jsonl",
            "--control-stdin",
            "--format",
            "markdown",
            "--output-dir",
            str(tmp_path),
        ]
    )
    assert len(fetched) == 1
    records = [
        json.loads(line)
        for line in next(tmp_path.glob("batch-results.*.jsonl"))
        .read_text()
        .splitlines()
    ]
    assert [record["record_status"] for record in records] == [
        "aborted" if index in cancel_indexes else "completed" for index in (1, 2)
    ]
    captured = capsys.readouterr()
    events = [json.loads(line) for line in captured.err.splitlines()]
    assert [
        event["record"] for event in events if event["type"] == "terminal"
    ] == records
    run_id = next(event["run_id"] for event in events if event["type"] == "run_started")
    for receipt in map(json.loads, captured.out.splitlines()):
        path = (
            tmp_path
            / ".paper-fetch-results"
            / run_id
            / str(receipt["index"])
            / "receipt.json"
        )
        assert json.loads(path.read_text()) == receipt


def test_batch_progress_reports_out_of_order_before_final_manifest(
    tmp_path, monkeypatch, capsys
):
    second_finished = threading.Event()
    original_emit = FetchProgress.emit

    def emit(progress, event, index, **data):
        original_emit(progress, event, index, **data)
        if event == "terminal" and index == 2:
            assert not list(tmp_path.glob("batch-results.*.jsonl"))
            second_finished.set()

    def fetch(query, context, **_kwargs):
        if query.endswith("first"):
            assert second_finished.wait(2)
            time.sleep(0.01)
        return _envelope()

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    monkeypatch.setattr(FetchProgress, "emit", emit)
    queries = tmp_path / "queries.txt"
    queries.write_text("10.1000/first\n10.1000/second\n")
    cli.main(
        [
            "fetch",
            "--query-file",
            str(queries),
            "--batch-concurrency",
            "2",
            "--progress",
            "jsonl",
            "--format",
            "markdown",
            "--output-dir",
            str(tmp_path),
        ]
    )
    events = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
    terminals = [event for event in events if event["type"] == "terminal"]
    assert [event["index"] for event in terminals] == [2, 1]
    records = [
        json.loads(line)
        for line in next(tmp_path.glob("batch-results.*.jsonl"))
        .read_text()
        .splitlines()
    ]
    assert [event["record"] for event in reversed(terminals)] == records


def test_text_progress_auto_and_asset_throttle(monkeypatch, capsys):
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    monkeypatch.setattr(time, "monotonic", lambda: 100.0)
    progress = FetchProgress("auto", RUN_ID, 1)
    progress.emit("stage", 1, stage="assets")
    for completed in range(20):
        progress.emit(
            "assets",
            1,
            scope="body",
            counts=[
                {"kind": "formula", "completed": completed, "total": None, "failed": 0}
            ],
        )
    output = capsys.readouterr()
    assert output.out == ""
    assert "[1/1] assets" in output.err
    assert output.err.count("formula") == 1
    assert "0/?" in output.err
    monkeypatch.setattr(sys.stderr, "isatty", lambda: False)
    FetchProgress("auto", RUN_ID, 1)
    assert capsys.readouterr().err == ""


def test_text_progress_reports_profile_queue_and_browser_execution(
    tmp_path, monkeypatch, capsys
):
    from paper_fetch.providers.browser_runtime import profile
    from paper_fetch.providers.browser_runtime.types import BrowserRuntimeConfig

    ticks = iter([10.0, 11.25, 11.25, 13.75])
    monkeypatch.setattr(profile, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    progress = FetchProgress("text", RUN_ID, 1)
    runtime = runtime_module.RuntimeContext(
        env={}, progress_callback=lambda event, data: progress.emit(event, 1, **data)
    )
    manager = profile.PublisherProfileManager(
        BrowserRuntimeConfig(
            provider="wiley",
            doi="10.1000/acceptance",
            artifact_dir=tmp_path,
            headless=True,
            user_agent=None,
            profile_dir=tmp_path / "profile",
        ),
        runtime_context=runtime,
    )
    manager._acquire()
    manager.close()

    assert capsys.readouterr().err.splitlines()[-3:] == [
        "[1/1] waiting_profile",
        "[1/1] executing_browser queue=1.250s",
        "[1/1] browser_finished queue=1.250s execution=2.500s",
    ]


def test_cancellation_during_identity_closes_browser_on_owning_worker(
    tmp_path, monkeypatch, capsys
):
    progress_ref = []
    owners = []
    closed = []
    monkeypatch.setattr(
        FetchProgress,
        "start_control",
        lambda progress: progress_ref.append(progress),
    )

    def resolve(query, context):
        owner = threading.get_ident()
        owners.append(owner)

        class Browser:
            context = None

            def close(self):
                closed.append(threading.get_ident())
                assert threading.get_ident() == owner

        context._browser_sessions.managers[(owner, True, "test")] = Browser()
        progress = progress_ref[0]
        progress.control(
            {
                "protocol_version": 1,
                "run_id": progress.run_id,
                "command": "cancel",
                "index": 1,
            }
        )
        context.raise_if_cancelled()
        raise AssertionError("resolution continued after cancellation")

    def fetch(*_args, **_kwargs):
        return _envelope()

    monkeypatch.setattr(resolution, "resolve_paper", resolve)
    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    queries = tmp_path / "queries.txt"
    queries.write_text("cancel during identity\n10.1111/other\n")
    cli.main(
        [
            "fetch",
            "--query-file",
            str(queries),
            "--batch-concurrency",
            "2",
            "--progress",
            "jsonl",
            "--control-stdin",
            "--output-dir",
            str(tmp_path),
        ]
    )
    records = [
        json.loads(line)
        for line in next(tmp_path.glob("batch-results.*.jsonl"))
        .read_text()
        .splitlines()
    ]
    assert [record["record_status"] for record in records] == ["aborted", "completed"]
    assert owners == closed
    assert owners and owners[0] != threading.get_ident()
    assert [
        json.loads(line)["index"]
        for line in capsys.readouterr().err.splitlines()
        if json.loads(line)["type"] == "terminal"
    ] == [1, 2]


def test_control_eof_cancels_every_input_without_fetching(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    monkeypatch.setattr(FetchProgress, "start_control", FetchProgress.read_control)
    fetch = mock.Mock(side_effect=AssertionError("EOF must cancel queued work"))
    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    queries = tmp_path / "queries.txt"
    queries.write_text("10.1111/one\n10.1111/two\n")
    cli.main(
        [
            "fetch",
            "--query-file",
            str(queries),
            "--progress",
            "jsonl",
            "--control-stdin",
            "--output-dir",
            str(tmp_path),
        ]
    )
    fetch.assert_not_called()
    events = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
    assert len([event for event in events if event["type"] == "terminal"]) == 2
    records = [
        json.loads(line)
        for line in next(tmp_path.glob("batch-results.*.jsonl"))
        .read_text()
        .splitlines()
    ]
    assert all(record["record_status"] == "aborted" for record in records)


def test_archive_index_refreshes_only_changed_manifests(tmp_path, monkeypatch):
    from paper_fetch.delivery import archive
    from paper_fetch.manifest_writer import write_manifest_record

    index = archive.ArchiveIndex(tmp_path)
    record = _build_record(tmp_path, result=delivery_io.SingleFetchResult(_envelope()))
    root = tmp_path / ".paper-fetch-results"
    path = root / str(record.run_id) / "1" / "manifest.json"
    read = mock.Mock(wraps=archive.read_scoped_file)
    parse = mock.Mock(wraps=archive.bound_record)
    monkeypatch.setattr(archive, "read_scoped_file", read)
    monkeypatch.setattr(archive, "bound_record", parse)
    assert read.call_count == 0
    doi = "10.1000/acceptance"
    assert index.candidates(doi=doi) == [(record, path)]
    assert read.call_count == parse.call_count == 1
    assert index.candidates(doi=doi) == [(record, path)]
    assert not index.candidates(name="unknown.md")
    assert read.call_count == parse.call_count == 1
    second = root / "other" / "1" / "manifest.json"
    write_manifest_record(second, record)
    # A manifest copied to an unrelated run is not an authority.
    assert index.candidates(doi=doi) == [(record, path)]
    payload = record.model_dump(mode="json")
    version = "10.48550/arxiv.2401.12345v2"
    payload["acceptance"]["identity"]["doi"] = version
    artifact = next(
        a for a in payload["output_artifacts"] if a["kind"] == "object_index"
    )
    object_path = tmp_path / artifact["path"]
    original_object_index = object_path.read_bytes()
    diagnostic = path.with_name("diagnostics.json")
    original_evidence = diagnostic.read_bytes()
    object_path.write_text(
        json.dumps({**json.loads(object_path.read_bytes()), "doi": version})
    )
    artifact.update(
        sha256=hashlib.sha256(object_path.read_bytes()).hexdigest(),
        size=object_path.stat().st_size,
    )
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload))
    tmp.replace(path)
    assert not index.candidates(doi=doi)
    # Updating the file and recomputing its hash does not bind a new identity.
    assert not index.candidates(doi=version)
    assert not index.candidates(doi=version[:-2])
    assert read.call_count == parse.call_count == 3
    versioned = _envelope()
    versioned.doi = versioned.article.doi = version
    _build_record(
        tmp_path, query=version, result=delivery_io.SingleFetchResult(versioned)
    )
    assert index.candidates(doi=version[:-2])[0][1] == path
    assert index.candidates(doi=version)[0][1] == path
    assert not index.candidates(doi=version[:-1] + "1")
    assert read.call_count == parse.call_count == 4
    second.unlink()
    path.write_text("{")
    assert not index.candidates(doi=doi)
    assert not index.candidates(doi=version)
    assert read.call_count == 5
    object_path.write_bytes(original_object_index)
    diagnostic.write_bytes(original_evidence)
    write_manifest_record(path, record)
    assert read.call_count == 5
    assert index.candidates(doi=doi) == [(record, path)]
    assert read.call_count == 6


def test_delivery_allows_next_dispatch_and_control(tmp_path, monkeypatch, capsys):
    from paper_fetch.delivery import manifest_io as delivery

    writing = threading.Event()
    release = threading.Event()
    save = delivery._write_cli_receipt

    def blocked(record, *args, **kwargs):
        if record.index == 1:
            writing.set()
            assert release.wait(10)
        save(record, *args, **kwargs)

    def capture(progress):
        nonlocal active
        active = progress

    active = None

    def fetch(options, *, query, **kwargs):
        if query.endswith("second"):
            assert writing.wait(10)
            try:
                for index in (1, 2):
                    active.control(
                        dict(
                            protocol_version=1,
                            command="cancel",
                            run_id=active.run_id,
                            index=index,
                        )
                    )
                assert active.is_cancelled(2)
                active.control(
                    dict(
                        protocol_version=1,
                        command="pause",
                        run_id=active.run_id,
                        index=None,
                    )
                )
                assert active.pause_event.is_set()
            finally:
                release.set()
        return delivery_io.SingleFetchResult(_envelope())

    monkeypatch.setattr(FetchProgress, "start_control", capture)
    monkeypatch.setattr(delivery, "_write_cli_receipt", blocked)
    monkeypatch.setattr(fetch_runner, "run_single_fetch", fetch)
    command = _batch_command(
        ["10.1000/first", "10.1000/second"],
        options=contracts.FetchExecutionOptions(
            progress="jsonl",
            control_stdin=True,
        ),
    )
    assert (
        fetch_runner.run_batch_fetch(command, output_dir=tmp_path, runtime_env={}) == 1
    )
    events = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
    order = [
        (e["type"], e["index"], e.get("status"))
        for e in events
        if e["type"] in ("terminal", "cancel_response", "pause_response")
    ]
    assert order == [
        ("cancel_response", 2, "cancelling"),
        ("pause_response", 0, "pausing"),
        ("terminal", 1, None),
        ("cancel_response", 1, "already_finished"),
        ("terminal", 2, None),
    ]
    records = [
        json.loads(line)
        for line in next(tmp_path.glob("batch-results.*.jsonl"))
        .read_text()
        .splitlines()
    ]
    assert [r["record_status"] for r in records] == ["completed", "aborted"]


def test_delivery_failure_never_publishes_success(tmp_path, monkeypatch, capsys):
    from paper_fetch.delivery import manifest_io as delivery

    monkeypatch.setattr(
        delivery, "_write_cli_receipt", mock.Mock(side_effect=OSError("write failed"))
    )
    monkeypatch.setattr(
        fetch_runner,
        "run_single_fetch",
        lambda *a, **kw: delivery_io.SingleFetchResult(_envelope()),
    )
    command = _batch_command(
        ["10.1000/acceptance"],
        options=contracts.FetchExecutionOptions(progress="jsonl"),
    )
    with pytest.raises(contracts.OutputDirectoryError, match="write failed"):
        fetch_runner.run_batch_fetch(command, output_dir=tmp_path, runtime_env={})
    assert not list(tmp_path.glob("batch-results.*.jsonl"))
    assert all(
        json.loads(line)["type"] != "terminal"
        for line in capsys.readouterr().err.splitlines()
    )


def test_archive_owner_requires_current_manifest_and_matching_bytes(
    tmp_path, monkeypatch
):
    from paper_fetch.delivery.archive import ArchiveIndex, owns_primary_file

    primary = tmp_path / "paper.md"
    primary.write_text("original")
    record = _build_record(
        tmp_path, result=delivery_io.SingleFetchResult(_envelope(), output_path=primary)
    )
    path = (
        tmp_path / ".paper-fetch-results" / str(record.run_id) / "1" / "manifest.json"
    )
    index = ArchiveIndex(tmp_path)
    doi = "10.1000/acceptance"
    assert owns_primary_file(tmp_path, primary, doi, _fixed_deps(), index)
    primary.write_text("modified")
    assert not owns_primary_file(tmp_path, primary, doi, _fixed_deps(), index)
    primary.write_text("original")
    stale = index.candidates(name=primary.name)
    monkeypatch.setattr(index, "candidates", lambda **kw: stale)
    path.unlink()
    assert not owns_primary_file(tmp_path, primary, doi, _fixed_deps(), index)


@pytest.mark.parametrize("mode,operation", [("none", "index"), ("all", "download")])
def test_archive_and_manifest_use_requested_supplementary_operation(
    tmp_path, monkeypatch, mode, operation
):
    from paper_fetch.delivery import output
    from tests.support.supplementary import envelope as materials

    options = _options(artifact_mode=mode, asset_profile="all")
    envelope = _envelope()
    envelope.supplementary = materials(
        [{"url": "https://example.test/file.csv"}]
    ).supplementary
    envelope.supplementary.operation = "download" if operation == "index" else "index"
    grade = mock.Mock(wraps=output.paper_grade)
    monkeypatch.setattr(output, "paper_grade", grade)
    with runtime_module.RuntimeContext(env={}) as context:
        result = output.deliver_output(
            options,
            envelope,
            query=envelope.doi,
            output_dir=tmp_path,
            context=context,
            delivery_dir=tmp_path / "delivery",
            emit=lambda _: None,
        )
    record = _build_record(tmp_path, options=options, result=result)
    ranked = grade.call_args.args[0]
    assert ranked.asset.supplementary.operation == operation
    assert ranked == record.acceptance
    assert record.acceptance.asset.supplementary.satisfies(allow_empty=True) == (
        operation == "index"
    )

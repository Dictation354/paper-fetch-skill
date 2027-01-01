from __future__ import annotations

import io
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from paper_fetch import cli
from paper_fetch.cli import fetch_runner
from paper_fetch.manifest import ManifestRecord, build_manifest_record
from paper_fetch.models.codec import envelope_from_payload
from paper_fetch.models.schema import AssetQualitySummary, RenderOptions, SemanticLosses
from paper_fetch.tracing import trace_event
from paper_fetch.workflow import resolution
from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance
from paper_fetch.workflow.acceptance.delivery_fidelity import (
    DeliveryInput,
    check_delivery,
    check_export,
)
from paper_fetch.workflow.acceptance.fidelity import Checks
from paper_fetch.workflow.rendering import build_fetch_envelope
from tests.support.fetch_fixtures import sample_resolved_query
from tests.support.workflow_acceptance import _envelope

RENDER = RenderOptions(include_refs="all", asset_profile="body")


def _contract_envelope():
    envelope = _envelope(
        losses=SemanticLosses(table_layout_degraded_count=1),
    )
    asset_summary = AssetQualitySummary(
        audited=True,
        requested=True,
        profile="body",
        discovered=2,
        local=1,
        full_size=1,
        failed=1,
        placeholder_suspected=1,
        failure_codes=["image_fetch_error"],
        issue_codes=[
            "asset_download_failure",
            "asset_placeholder_suspected",
        ],
    )
    envelope.quality.asset_summary = asset_summary
    assert envelope.article is not None
    envelope.article.quality.asset_summary = asset_summary
    envelope.trace = [
        trace_event("resolve", "doi_selected", "ok"),
        trace_event(
            "fulltext",
            "elsevier_html",
            "fail",
            code="browser_connect_timeout",
            attempt=1,
            attempt_id="html-1",
        ),
        trace_event(
            "fulltext",
            "elsevier_xml",
            "ok",
            provider="elsevier",
            route="xml_api",
        ),
    ]
    envelope.acquisition = envelope.acquisition.__class__(
        provider="elsevier",
        route="xml_api",
        representation="xml",
        transport="api",
        fallback_used=True,
    )
    envelope.article.acquisition = envelope.acquisition
    envelope.article.trace = envelope.trace
    return build_fetch_envelope(
        envelope.article, modes={"article", "markdown"}, render=RENDER
    )


def test_cli_and_manifest_adapters_share_acceptance_contract(
    tmp_path: Path,
) -> None:
    query = "10.1000/acceptance"
    requested_outputs = {"article", "markdown"}
    cli_output = tmp_path / "cli-output.json"
    cli_manifest = tmp_path / "cli-manifest.json"
    with (
        mock.patch.object(fetch_runner, "build_runtime_env", return_value={}),
        mock.patch.object(
            resolution,
            "resolve_paper",
            return_value=sample_resolved_query(query),
        ),
        mock.patch.object(
            fetch_runner, "fetch_paper", return_value=_contract_envelope()
        ),
        redirect_stdout(io.StringIO()),
        redirect_stderr(io.StringIO()),
    ):
        exit_code = cli.main(
            [
                "fetch",
                "--query",
                query,
                "--format",
                "both",
                "--output",
                str(cli_output),
                "--output-dir",
                str(tmp_path),
                "--artifact-mode",
                "none",
                "--asset-profile",
                "body",
                "--manifest",
                str(cli_manifest),
            ]
        )
    cli_record = ManifestRecord.model_validate_json(
        cli_manifest.read_text(encoding="utf-8")
    )

    assert exit_code == 0
    # The adapters must receive evidence for precisely the same request and
    # frozen files. A pre-render report has no delivery evidence.
    reading = next(
        a for a in cli_record.output_artifacts if a.kind == "reading_markdown"
    )
    directory = (tmp_path / reading.path).parent
    request = DeliveryInput(_contract_envelope(), RENDER)
    checks = Checks()
    check_delivery(
        checks,
        request=request,
        root=tmp_path,
        destination=directory,
        artifacts={
            name: (directory / name).read_bytes()
            for name in ("body.md", "sections.json", "objects.json")
        },
    )
    check_export(
        checks,
        request=request,
        payload=cli_output.read_bytes(),
        output_format="both",
        target="primary_both",
        target_path=cli_output,
        archive_root=tmp_path,
    )
    assert not checks.issues
    expected = evaluate_fetch_acceptance(
        _contract_envelope(),
        asset_profile="body",
        requested_outputs=requested_outputs,
        expected_doi=query,
        delivery_checks=checks,
    )

    wire_payload = _contract_envelope().to_dict()
    wire_report = evaluate_fetch_acceptance(
        envelope_from_payload(wire_payload),
        asset_profile="body",
        requested_outputs=requested_outputs,
        expected_doi=query,
        delivery_checks=checks,
    )

    manifest_record = build_manifest_record(
        tool_version="3.1.0",
        index=1,
        attempt=1,
        query=query,
        request_parameters={"modes": sorted(requested_outputs)},
        asset_profile="body",
        envelope=_contract_envelope(),
        requested_outputs=requested_outputs,
        expected_doi=query,
        delivery_checks=checks,
    )

    assert expected.fidelity.status == "passed"
    assert wire_report == expected
    assert manifest_record.acceptance == expected
    assert cli_record.acceptance == expected
    assert tuple(wire_payload["quality"]["asset_summary"]["issue_codes"]) == (
        "asset_download_failure",
        "asset_placeholder_suspected",
    )
    assert manifest_record.acceptance.asset.issue_codes == (
        "asset_download_failure",
        "asset_placeholder_suspected",
    )
    assert cli_record.acceptance.asset.issue_codes == (
        "asset_download_failure",
        "asset_placeholder_suspected",
    )
    assert len(wire_payload["trace"]) == 3
    assert len(manifest_record.trace) == 3
    assert len(cli_record.trace) == 3

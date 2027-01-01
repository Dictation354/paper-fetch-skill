from __future__ import annotations

import contextlib
import io
import json
import logging
import os
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from paper_fetch import cli as paper_fetch_cli
from paper_fetch.browser_preflight import BrowserPreflightResult
from paper_fetch.cli import commands, fetch_runner, parser, subcommands
from paper_fetch.config import DOWNLOAD_DIR_ENV_VAR
from paper_fetch.delivery import batch, contracts
from paper_fetch.delivery import manifest_io as delivery_io
from paper_fetch.logging_utils import emit_structured_log
from paper_fetch.models.schema import ArticleModel, Asset, Metadata, RenderOptions
from paper_fetch.providers.base import ProviderFailure
from paper_fetch.resolve.query import ResolvedQuery
from paper_fetch.tracing import trace_event
from paper_fetch.workflow import resolution
from paper_fetch.workflow.rendering import (
    build_fetch_envelope,
    rewrite_markdown_asset_links,
    save_markdown_to_disk,
)
from paper_fetch.workflow.types import FetchStrategy, PaperFetchFailure
from tests.support._paper_fetch_support import build_envelope, sample_article
from tests.support.trace import trace_facts


def test_saved_pdf_links_preserve_labels_and_reject_ambiguous_basenames(tmp_path):
    article = sample_article()
    article.source = "example_pdf"
    article.assets = []
    for folder in ("first", "second"):
        path = tmp_path / folder / "same.png"
        path.parent.mkdir()
        path.touch()
        article.assets.append(
            Asset(
                kind="figure",
                heading="Figure",
                path=str(path),
                url=f"https://publisher.test/{folder}/same.png",
            )
        )
    article.assets[0].original_url = "https://publisher.test/old/second.png"
    article.assets[1].url = "https://publisher.test/new/second.png"
    markdown = (
        '![Exact](https://publisher.test/first/same.png "title")\n'
        "![Ambiguous](https://cdn.test/same.png)\n"
        "![Original](https://cdn.test/second.png)"
    )
    assert rewrite_markdown_asset_links(
        markdown,
        build_envelope(article, include_markdown=False),
        target_path=tmp_path / "article.md",
    ) == (
        '![Exact](first/same.png "title")\n'
        "![Ambiguous](https://cdn.test/same.png)\n"
        "![Original](second/same.png)"
    )


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--output-dir", "papers", "--output", "paper.md"],
        ["--output-dir", "papers", "--manifest", "extra.json"],
        ["--output-dir", "papers", "--target", "supplementary"],
        [
            "--output-dir",
            "papers",
            "--resume-run",
            "00000000-0000-0000-0000-000000000001",
        ],
    ],
)
def test_reuse_existing_requires_project_file_delivery(args):
    with pytest.raises(commands.CliUsageError, match="--reuse-existing"):
        parser.parse_cli_command(
            ["fetch", "--query", "10.1000/paper", "--reuse-existing", *args]
        )


@pytest.mark.parametrize("args", [["auth", "wiley"], ["browser-preflight"]])
def test_browser_user_agent_option_removed(args, capsys):
    with pytest.raises(SystemExit) as help_exit:
        parser.parse_cli_command([*args, "--help"])
    assert help_exit.value.code == 0
    assert "--browser-user-agent" not in capsys.readouterr().out
    with pytest.raises(SystemExit) as invalid:
        parser.parse_cli_command([*args, "--browser-user-agent", "old"])
    assert invalid.value.code == 2
    assert "--browser-user-agent" in capsys.readouterr().err


class CliTests(unittest.TestCase):
    def test_batch_jsonl_preserves_input_indices_after_out_of_order_completion(
        self,
    ) -> None:
        submitted: list[tuple[int, str]] = []
        release_first = threading.Event()

        def run_item(item, *, deps, **_kwargs):
            submitted.append((item.index, item.query))
            started_at = deps.clock()
            if item.index == 1:
                self.assertTrue(release_first.wait(timeout=1))
                time.sleep(0.03)
            else:
                release_first.set()
            article = sample_article()
            article.doi = item.query
            return batch.CliFetchOutcome(
                started_at=started_at,
                completed_at=deps.clock(),
                result=delivery_io.SingleFetchResult(build_envelope(article)),
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir)
            results_path = output_dir / "batch-results.jsonl"
            command = commands.BatchFetchCommand(
                queries=("10.1000/first", "10.1000/second"),
                options=contracts.FetchExecutionOptions(
                    artifact_mode="markdown-assets",
                ),
                batch_concurrency=2,
                batch_results=str(results_path),
            )
            with (
                mock.patch.object(
                    fetch_runner, "_run_batch_item", side_effect=run_item
                ),
                mock.patch(
                    "paper_fetch.runtime.build_http_transport_for_context",
                    return_value=object(),
                ),
            ):
                exit_code = fetch_runner.run_batch_fetch(
                    command,
                    output_dir=output_dir,
                    runtime_env={},
                )

            result_lines = [
                json.loads(line)
                for line in results_path.read_text(encoding="utf-8").splitlines()
            ]

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            sorted(submitted),
            [(1, "10.1000/first"), (2, "10.1000/second")],
        )
        self.assertEqual([item["index"] for item in result_lines], [1, 2])

    def test_emit_structured_log_redacts_human_and_structured_secrets(self) -> None:
        logger = logging.getLogger("paper_fetch.test.redaction")

        with self.assertLogs(logger, level=logging.INFO) as captured:
            emit_structured_log(
                logger,
                logging.INFO,
                "signed_download",
                url="https://cdn.example/file?X-Amz-Signature=private",
                headers={
                    "Authorization": "Bearer private",
                    "X-ELS-APIKey": "private-key",
                    "Content-Type": "application/pdf",
                },
                message="token=private https://cdn.example/file?api_key=private",
            )

        record = captured.records[0]
        payload = record.structured_data
        self.assertEqual(payload["url"], "https://cdn.example/file")
        self.assertEqual(payload["headers"]["Authorization"], "***")
        self.assertEqual(payload["headers"]["X-ELS-APIKey"], "***")
        self.assertEqual(payload["headers"]["Content-Type"], "application/pdf")
        self.assertNotIn("private", record.getMessage())
        self.assertNotIn("private", str(payload))

    def test_structured_log_redacts_nested_query_credentials_and_fragments(
        self,
    ) -> None:
        logger = logging.getLogger("paper_fetch.test.deep-redaction")

        with self.assertLogs(logger, level=logging.INFO) as captured:
            emit_structured_log(
                logger,
                logging.INFO,
                "signed_query",
                request={
                    "params": {
                        "nested": {
                            "X-Amz-Credential": "private-amz",
                            "X-Goog-Signature": "private-goog",
                            "page": "2",
                        }
                    }
                },
                message="open https://cdn.example/file#private-fragment",
            )

        payload = captured.records[0].structured_data
        nested = payload["request"]["params"]["nested"]
        self.assertEqual(nested["X-Amz-Credential"], "***")
        self.assertEqual(nested["X-Goog-Signature"], "***")
        self.assertEqual(nested["page"], "2")
        self.assertNotIn("private", captured.records[0].getMessage())
        self.assertNotIn("private", str(payload))

    def test_main_version_reports_package_version(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        original_argv = sys.argv
        sys.argv = ["paper_fetch.py", "--version"]
        try:
            with (
                mock.patch.object(parser, "package_version", return_value="9.8.7"),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
                self.assertRaises(SystemExit) as raised,
            ):
                paper_fetch_cli.main()
        finally:
            sys.argv = original_argv

        self.assertEqual(raised.exception.code, 0)
        self.assertEqual(stdout.getvalue().strip(), "paper-fetch 9.8.7")
        self.assertEqual(stderr.getvalue(), "")

    def test_help_documents_rendering_and_asset_options(self) -> None:
        help_text = parser.build_parser().format_help()
        normalized_help = " ".join(help_text.split())

        self.assertIn(
            "{fetch,reextract,lookup,resolve,check,fetch-assets,auth,browser-preflight,doctor,update}",
            help_text,
        )
        self.assertIn("Fetch one paper or a query-file batch.", help_text)
        self.assertIn("Open a headed browser", help_text)
        self.assertIn("Live-check browser-backed providers", help_text)
        self.assertIn("Doctor performs static, network-free checks", normalized_help)

    def test_top_level_and_subcommand_help_contract_snapshot(self) -> None:
        expected_fragments = {
            (): (
                "usage: paper-fetch",
                "commands:",
                "{fetch,reextract,lookup,resolve,check,fetch-assets,auth,browser-preflight,doctor,update}",
                "Doctor performs static, network-free checks.",
            ),
            ("fetch",): (
                "usage: paper-fetch fetch",
                "--format {markdown,json,both}",
                "default: markdown",
                "Reference rendering mode for Markdown output (default: all).",
                "--artifact-mode {markdown-assets,all,none}",
                "--save-source-snapshot",
                "preset default: none",
                "--asset-profile {none,body,all}",
                "default for the paper target: none",
                "Browser routes use the managed backend for this platform.",
                "paper-fetch doctor --catalog",
                "Only the supplementary target downloads attachments by default.",
                "Use all to download supplementary materials alongside the paper",
            ),
            ("reextract",): (
                "usage: paper-fetch reextract",
                "--manifest MANIFEST",
                "--output-dir OUTPUT_DIR",
            ),
            ("lookup",): (
                "usage: paper-fetch lookup",
                "--doi DOI",
                "--output-dir OUTPUT_DIR",
            ),
            ("auth",): (
                "usage: paper-fetch auth",
                "Browser-backed provider to open for manual authentication.",
                "default: the provider's built-in sample article",
                "--timeout-ms TIMEOUT_MS",
            ),
            ("browser-preflight",): (
                "usage: paper-fetch browser-preflight",
                "--provider {elsevier,wiley,science,pnas,ieee,arxiv,ams,mdpi",
                "default: all browser-backed providers",
                "using native browser profiles",
            ),
            ("doctor",): (
                "usage: paper-fetch doctor",
                "--provider PROVIDER",
                "--catalog",
                "--group {all,official,browser,direct,metadata}",
                "--detail {full,compact}",
                "without network access",
            ),
        }

        for command, fragments in expected_fragments.items():
            with self.subTest(command=command):
                stdout = io.StringIO()
                stderr = io.StringIO()
                with (
                    contextlib.redirect_stdout(stdout),
                    contextlib.redirect_stderr(stderr),
                    self.assertRaises(SystemExit) as raised,
                ):
                    paper_fetch_cli.main([*command, "--help"])

                self.assertEqual(raised.exception.code, 0)
                self.assertEqual(stderr.getvalue(), "")
                rendered = " ".join(stdout.getvalue().split()).replace("- ", "-")
                for fragment in fragments:
                    self.assertIn(fragment, rendered)

    def test_doctor_json_is_static_machine_readable_without_install_provenance(
        self,
    ) -> None:
        report = {
            "schema_version": 1,
            "status": "ready",
            "diagnostic_scope": "static_configuration_and_local_dependencies",
            "live_network_checked": False,
            "provider_status": {
                "providers": [
                    {
                        "provider": "crossref",
                        "status": "ready",
                        "reason": "Static requirements are ready.",
                        "suggested_action": "run the requested fetch",
                    }
                ]
            },
        }
        stdout = io.StringIO()
        with (
            mock.patch.object(
                subcommands, "doctor_payload", return_value=report
            ) as build_report,
            contextlib.redirect_stdout(stdout),
        ):
            exit_code = paper_fetch_cli.main(
                [
                    "doctor",
                    "--provider",
                    "crossref",
                    "--detail",
                    "compact",
                    "--json",
                ]
            )

        self.assertEqual(exit_code, 0)
        self.assertEqual(json.loads(stdout.getvalue()), report)
        build_report.assert_called_once_with(
            provider="crossref",
            group=None,
            detail="compact",
            env_file=None,
        )

    def test_doctor_human_output_explains_static_preflight_auth_layers(self) -> None:
        report = {
            "status": "degraded",
            "provider_status": {
                "providers": [
                    {
                        "provider": "wiley",
                        "status": "not_configured",
                        "reason": "Local browser dependency is missing.",
                        "suggested_action": "prepare the browser runtime",
                    }
                ]
            },
        }
        stdout = io.StringIO()
        with (
            mock.patch.object(subcommands, "doctor_payload", return_value=report),
            contextlib.redirect_stdout(stdout),
        ):
            exit_code = paper_fetch_cli.main(["doctor", "--provider", "wiley"])

        rendered = stdout.getvalue()
        self.assertEqual(exit_code, 1)
        self.assertIn("static configuration and local dependencies", rendered)
        self.assertIn("Live publisher or browser-page checks: not run", rendered)
        self.assertIn("browser-preflight", rendered)
        self.assertIn("auth explicitly", rendered)

    def test_doctor_rejects_incompatible_provider_group_before_probing(self) -> None:
        stderr = io.StringIO()
        with (
            mock.patch.object(subcommands, "doctor_payload") as build_report,
            contextlib.redirect_stderr(stderr),
            self.assertRaises(SystemExit) as raised,
        ):
            build_report.side_effect = ValueError(
                "provider 'crossref' does not belong to group 'browser'."
            )
            paper_fetch_cli.main(
                ["doctor", "--provider", "crossref", "--group", "browser"]
            )

        self.assertEqual(raised.exception.code, 2)
        self.assertIn("does not belong to group", stderr.getvalue())

    def test_fetch_subparser_uses_current_fetch_defaults(self) -> None:
        argv = [
            "fetch",
            "--artifact-mode",
            "none",
            "--asset-profile",
            "all",
            "--query",
            "10.1000/example",
        ]
        args = parser.build_parser().parse_args(argv)

        self.assertEqual(args.query, "10.1000/example")
        self.assertEqual(args.artifact_mode, "none")
        self.assertEqual(args.asset_profile, "all")
        self.assertIsNone(args.format)
        self.assertIsNone(args.output)

        command = parser.parse_cli_command(argv)
        self.assertIsInstance(command, commands.SingleFetchCommand)
        assert isinstance(command, commands.SingleFetchCommand)
        self.assertEqual(command.query, "10.1000/example")
        self.assertEqual(command.options.artifact_mode, "none")
        self.assertEqual(command.options.asset_profile, "all")
        self.assertEqual(command.options.output_plan.output_format, "markdown")
        self.assertEqual(command.options.output_plan.output, "-")

    def test_argparse_errors_use_command_specific_usage_and_stderr(self) -> None:
        cases = (
            (["unknown-command"], "usage: paper-fetch ", "invalid choice"),
            (["--unknown-option"], "usage: paper-fetch ", "required: command"),
            (
                ["fetch", "--unknown-option"],
                "usage: paper-fetch ",
                "unrecognized arguments",
            ),
        )
        for argv, usage, message in cases:
            with self.subTest(argv=argv):
                stdout = io.StringIO()
                stderr = io.StringIO()
                with (
                    contextlib.redirect_stdout(stdout),
                    contextlib.redirect_stderr(stderr),
                    self.assertRaises(SystemExit) as raised,
                ):
                    paper_fetch_cli.main(argv)

                self.assertEqual(raised.exception.code, 2)
                self.assertTrue(
                    all(
                        json.loads(line)["contract"] == "paper-fetch/receipt"
                        for line in stdout.getvalue().splitlines()
                    )
                )
                self.assertTrue(stderr.getvalue().startswith(usage))
                self.assertIn(message, stderr.getvalue())

    def test_explicit_fetch_rejects_conflicting_query_sources(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
            self.assertRaises(SystemExit) as raised,
        ):
            paper_fetch_cli.main(
                [
                    "fetch",
                    "--query",
                    "10.1000/a",
                    "--query-file",
                    "queries.txt",
                ]
            )

        self.assertEqual(raised.exception.code, 2)
        self.assertTrue(
            all(
                json.loads(line)["contract"] == "paper-fetch/receipt"
                for line in stdout.getvalue().splitlines()
            )
        )
        self.assertTrue(stderr.getvalue().startswith("usage: paper-fetch fetch "))
        self.assertIn("not allowed with argument", stderr.getvalue())

    def test_auth_ams_subcommand_invokes_generic_auth_helper(self) -> None:
        auth_result = SimpleNamespace(
            profile_dir=Path("/tmp/ams"),
            verified=True,
            final_url="https://journals.ametsoc.org/view/example.xml",
        )
        stdout = io.StringIO()
        stderr = io.StringIO()
        original_argv = sys.argv
        sys.argv = ["paper_fetch.py", "auth", "ams"]
        try:
            with (
                mock.patch.object(
                    subcommands,
                    "authenticate_provider_profile",
                    return_value=auth_result,
                ) as authenticate,
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                exit_code = paper_fetch_cli.main()
        finally:
            sys.argv = original_argv

        self.assertEqual(exit_code, 0)
        self.assertEqual(stderr.getvalue(), "")
        self.assertIn("AMS profile dir:", stdout.getvalue())
        authenticate.assert_called_once()
        self.assertEqual(authenticate.call_args.kwargs["provider"], "ams")

    def test_auth_wiley_subcommand_invokes_generic_auth_helper(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            profile_dir = Path(tmpdir) / "publisher-browser-profiles" / "wiley"
            target_url = "https://onlinelibrary.wiley.com/doi/full/10.1111/example"
            auth_result = SimpleNamespace(
                profile_dir=profile_dir,
                verified=True,
                final_url=target_url,
            )
            stdout = io.StringIO()
            stderr = io.StringIO()
            original_argv = sys.argv
            sys.argv = [
                "paper_fetch.py",
                "auth",
                "wiley",
                "--url",
                target_url,
                "--timeout-ms",
                "45000",
            ]
            try:
                with (
                    mock.patch.object(
                        subcommands,
                        "authenticate_provider_profile",
                        return_value=auth_result,
                    ) as authenticate,
                    contextlib.redirect_stdout(stdout),
                    contextlib.redirect_stderr(stderr),
                ):
                    exit_code = paper_fetch_cli.main()
            finally:
                sys.argv = original_argv

            self.assertEqual(exit_code, 0)
            self.assertEqual(stderr.getvalue(), "")
            rendered = stdout.getvalue()
            self.assertIn("Wiley profile dir:", rendered)
            self.assertIn(
                "Wiley native profile verified: True",
                rendered,
            )
            authenticate.assert_called_once()
            kwargs = authenticate.call_args.kwargs
            self.assertEqual(kwargs["provider"], "wiley")
            self.assertEqual(kwargs["target_url"], target_url)
            self.assertEqual(kwargs["timeout_ms"], 45000)

    def test_auth_subcommand_reports_provider_failure(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        original_argv = sys.argv
        sys.argv = ["paper_fetch.py", "auth", "wiley"]
        try:
            with (
                mock.patch.object(
                    subcommands,
                    "authenticate_provider_profile",
                    side_effect=ProviderFailure(
                        "not_configured", "CloakBrowser missing."
                    ),
                ),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                exit_code = paper_fetch_cli.main()
        finally:
            sys.argv = original_argv

        self.assertEqual(exit_code, 1)
        self.assertTrue(
            all(
                json.loads(line)["contract"] == "paper-fetch/receipt"
                for line in stdout.getvalue().splitlines()
            )
        )
        payload = json.loads(stderr.getvalue())
        self.assertEqual(payload["status"], "not_configured")
        self.assertEqual(payload["reason"], "CloakBrowser missing.")

    def test_browser_preflight_subcommand_invokes_runner(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = (
                Path(tmpdir)
                / "publisher-browser-profiles"
                / "wiley"
                / "storage-state.json"
            )
            preflight_result = BrowserPreflightResult(
                provider="wiley",
                provider_label="Wiley",
                status="ready",
                reason_code="browser_preflight_ready",
                stage="complete",
                target_url="https://onlinelibrary.wiley.com/doi/full/10.1111/gcb.16414",
                final_url="https://onlinelibrary.wiley.com/doi/full/10.1111/gcb.16414",
                profile_dir=state_path,
            )
            stdout = io.StringIO()
            stderr = io.StringIO()
            original_argv = sys.argv
            sys.argv = [
                "paper_fetch.py",
                "browser-preflight",
                "--provider",
                "wiley",
                "--timeout-ms",
                "45000",
            ]
            try:
                with (
                    mock.patch.object(
                        subcommands,
                        "run_browser_provider_preflight",
                        return_value=[preflight_result],
                    ) as run_preflight,
                    contextlib.redirect_stdout(stdout),
                    contextlib.redirect_stderr(stderr),
                ):
                    exit_code = paper_fetch_cli.main()
            finally:
                sys.argv = original_argv

            self.assertEqual(exit_code, 0)
            self.assertEqual(stderr.getvalue(), "")
            rendered = stdout.getvalue()
            self.assertIn("ok: Wiley (wiley)", rendered)
            self.assertIn("Profile directory:", rendered)
            run_preflight.assert_called_once()
            kwargs = run_preflight.call_args.kwargs
            self.assertEqual(kwargs["providers"], ["wiley"])
            self.assertEqual(kwargs["timeout_ms"], 45000)

    def test_browser_preflight_subcommand_reports_auth_hint_on_failure(self) -> None:
        preflight_result = BrowserPreflightResult(
            provider="ieee",
            provider_label="IEEE",
            status="challenge",
            reason_code="aws_waf_challenge",
            stage="page",
            target_url="https://ieeexplore.ieee.org/document/10772041/",
            message="Encountered an AWS WAF challenge page while loading publisher HTML.",
            diagnostics={
                "challenge_provider": "aws_waf",
            },
        )
        stdout = io.StringIO()
        stderr = io.StringIO()
        original_argv = sys.argv
        sys.argv = ["paper_fetch.py", "browser-preflight", "--provider", "ieee"]
        try:
            with (
                mock.patch.object(
                    subcommands,
                    "run_browser_provider_preflight",
                    return_value=[preflight_result],
                ),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                exit_code = paper_fetch_cli.main()
        finally:
            sys.argv = original_argv

        self.assertEqual(exit_code, 1)
        self.assertIn("challenge: IEEE (ieee)", stdout.getvalue())
        self.assertIn("aws_waf_challenge", stdout.getvalue())
        self.assertIn("paper-fetch auth ieee", stderr.getvalue())

    def test_browser_preflight_reports_structured_runtime_failure(self) -> None:
        preflight_result = BrowserPreflightResult(
            provider="wiley",
            provider_label="Wiley",
            status="runtime_error",
            reason_code="browser_runtime_prepare_failed",
            stage="browser_runtime_prepare",
            message="Chromium runtime preparation failed.",
            diagnostics={
                "browser_failure": {
                    "stage": "browser_runtime_prepare",
                    "exit_code": 12,
                    "stderr_summary": "profile startup failed",
                    "diagnostic_path": "/tmp/browser-diagnostic",
                }
            },
        )
        stdout = io.StringIO()
        stderr = io.StringIO()

        with (
            mock.patch.object(
                subcommands,
                "run_browser_provider_preflight",
                return_value=[preflight_result],
            ),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            exit_code = paper_fetch_cli.main(
                ["browser-preflight", "--provider", "wiley"]
            )

        self.assertEqual(exit_code, 1)
        self.assertIn("Code: browser_runtime_prepare_failed", stdout.getvalue())
        self.assertIn("Stage: browser_runtime_prepare", stdout.getvalue())
        self.assertIn("Exit code: 12", stdout.getvalue())
        self.assertIn(
            "Browser runtime stderr: profile startup failed", stdout.getvalue()
        )
        self.assertIn("Diagnostic artifact: /tmp/browser-diagnostic", stdout.getvalue())
        self.assertIn(
            "[runtime_error/browser_runtime_prepare_failed]",
            stderr.getvalue(),
        )
        self.assertNotIn("paper-fetch auth", stderr.getvalue())
        self.assertIn("paper-fetch doctor --provider wiley", stderr.getvalue())

    def test_main_writes_markdown_json_and_both_to_stdout(self) -> None:
        article = sample_article()
        article.assets = [
            Asset(
                kind="figure",
                heading="Figure 1",
                browser_backend="scrapling",
                final_fetcher="scrapling",
                recovery_attempts=[{"stage": "direct", "status": 403}],
            )
        ]
        original_fetch = fetch_runner.fetch_paper
        try:
            fetch_runner.fetch_paper = lambda *args, **kwargs: build_envelope(article)
            for output_format in ("markdown", "json", "both"):
                stdout = io.StringIO()
                stderr = io.StringIO()
                argv = [
                    "paper_fetch.py",
                    "fetch",
                    "--query",
                    "10.1016/test",
                    "--output",
                    "-",
                    "--format",
                    output_format,
                    "--artifact-mode",
                    "none",
                    "--asset-profile",
                    "none",
                ]
                original_argv = sys.argv
                sys.argv = argv
                try:
                    with (
                        contextlib.redirect_stdout(stdout),
                        contextlib.redirect_stderr(stderr),
                    ):
                        exit_code = paper_fetch_cli.main()
                finally:
                    sys.argv = original_argv

                self.assertEqual(exit_code, 0)
                self.assertEqual(stderr.getvalue(), "")
                rendered = stdout.getvalue()
                self.assertTrue(rendered)
                if output_format == "markdown":
                    self.assertIn("# Example Article", rendered)
                else:
                    payload = json.loads(rendered)
                    if output_format == "json":
                        self.assertEqual(payload["doi"], "10.1016/test")
                        serialized_asset = payload["assets"][0]
                    else:
                        self.assertIn("article", payload)
                        self.assertIn("markdown", payload)
                        serialized_asset = payload["article"]["assets"][0]
                    self.assertEqual(serialized_asset["browser_backend"], "scrapling")
                    self.assertEqual(serialized_asset["final_fetcher"], "scrapling")
                    self.assertEqual(
                        serialized_asset["recovery_attempts"][0]["status"], 403
                    )
        finally:
            fetch_runner.fetch_paper = original_fetch

    def test_main_writes_single_output_file_when_requested(self) -> None:
        article = sample_article()
        original_fetch = fetch_runner.fetch_paper
        try:
            fetch_runner.fetch_paper = lambda *args, **kwargs: build_envelope(article)
            with tempfile.TemporaryDirectory() as tmpdir:
                output_path = Path(tmpdir) / "article.md"
                stdout = io.StringIO()
                original_argv = sys.argv
                sys.argv = [
                    "paper_fetch.py",
                    "fetch",
                    "--query",
                    "10.1016/test",
                    "--output",
                    str(output_path),
                ]
                try:
                    with contextlib.redirect_stdout(stdout):
                        exit_code = paper_fetch_cli.main()
                finally:
                    sys.argv = original_argv

                self.assertEqual(exit_code, 0)
                self.assertTrue(
                    all(
                        json.loads(line)["contract"] == "paper-fetch/receipt"
                        for line in stdout.getvalue().splitlines()
                    )
                )
                self.assertTrue(output_path.exists())
                self.assertIn(
                    "# Example Article", output_path.read_text(encoding="utf-8")
                )
        finally:
            fetch_runner.fetch_paper = original_fetch

    def test_main_explicit_output_path_takes_precedence_over_output_dir_default(
        self,
    ) -> None:
        article = sample_article()

        def fake_fetch(*args, **kwargs):
            return build_fetch_envelope(
                article, modes=kwargs["modes"], render=kwargs["render"]
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "explicit.md"
            output_dir = Path(tmpdir) / "papers"
            stdout = io.StringIO()
            stderr = io.StringIO()
            original_argv = sys.argv
            sys.argv = [
                "paper_fetch.py",
                "fetch",
                "--query",
                "10.1016/test",
                "--output",
                str(output_path),
                "--output-dir",
                str(output_dir),
            ]
            try:
                with (
                    mock.patch.object(
                        fetch_runner, "build_runtime_env", return_value={}
                    ),
                    mock.patch.object(
                        fetch_runner, "fetch_paper", side_effect=fake_fetch
                    ),
                    contextlib.redirect_stdout(stdout),
                    contextlib.redirect_stderr(stderr),
                ):
                    exit_code = paper_fetch_cli.main()
            finally:
                sys.argv = original_argv

            self.assertEqual(exit_code, 0)
            self.assertTrue(
                all(
                    json.loads(line)["contract"] == "paper-fetch/receipt"
                    for line in stdout.getvalue().splitlines()
                )
            )
            self.assertEqual(stderr.getvalue(), "")
            self.assertTrue(output_path.exists())
            self.assertIn("# Example Article", output_path.read_text(encoding="utf-8"))
            self.assertFalse(
                (output_dir / "Example_et_al_2026_Example_Article.md").exists()
            )

    def test_main_asset_profile_none_preserves_remote_markdown_images_in_output_file(
        self,
    ) -> None:
        article = sample_article()
        article.sections[0] = replace(
            article.sections[0],
            text="\n\n".join(
                [
                    article.sections[0].text,
                    "![Figure 1](https://example.test/figure-1.png)",
                    "**Figure 1.** Remote figure caption.",
                ]
            ),
        )

        def fake_fetch(*args, **kwargs):
            return build_fetch_envelope(
                article, modes=kwargs["modes"], render=kwargs["render"]
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "article.md"
            stdout = io.StringIO()
            stderr = io.StringIO()
            original_argv = sys.argv
            sys.argv = [
                "paper_fetch.py",
                "fetch",
                "--query",
                "10.1016/test",
                "--asset-profile",
                "none",
                "--artifact-mode",
                "none",
                "--output",
                str(output_path),
            ]
            try:
                with (
                    mock.patch.object(
                        fetch_runner, "build_runtime_env", return_value={}
                    ),
                    mock.patch.object(
                        fetch_runner, "fetch_paper", side_effect=fake_fetch
                    ),
                    contextlib.redirect_stdout(stdout),
                    contextlib.redirect_stderr(stderr),
                ):
                    exit_code = paper_fetch_cli.main()
            finally:
                sys.argv = original_argv

            self.assertEqual(exit_code, 0)
            self.assertTrue(
                all(
                    json.loads(line)["contract"] == "paper-fetch/receipt"
                    for line in stdout.getvalue().splitlines()
                )
            )
            self.assertEqual(stderr.getvalue(), "")
            rendered = output_path.read_text(encoding="utf-8")
            self.assertIn("![Figure 1](https://example.test/figure-1.png)", rendered)
            self.assertFalse(any(Path(tmpdir).glob("*_assets")))

    def test_main_writes_markdown_to_output_dir_default_file_when_output_is_implicit(
        self,
    ) -> None:
        article = sample_article()
        captured: dict[str, object] = {}

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "papers"
            asset_dir = output_dir / "10.1016_test_assets"
            asset_dir.mkdir(parents=True)
            figure_path = asset_dir / "figure-1.png"
            figure_path.write_bytes(b"figure")
            article.assets = [
                Asset(
                    kind="figure",
                    heading="Figure 1",
                    caption="Body figure.",
                    path=str(figure_path),
                    section="body",
                )
            ]

            def fake_fetch(*args, **kwargs):
                captured.update(kwargs)
                return build_fetch_envelope(
                    article, modes=kwargs["modes"], render=kwargs["render"]
                )

            stdout = io.StringIO()
            stderr = io.StringIO()
            original_argv = sys.argv
            sys.argv = [
                "paper_fetch.py",
                "fetch",
                "--query",
                "10.1016/test",
                "--format",
                "markdown",
                "--output-dir",
                str(output_dir),
                "--asset-profile",
                "body",
            ]
            try:
                with (
                    mock.patch.object(
                        fetch_runner, "build_runtime_env", return_value={}
                    ),
                    mock.patch.object(
                        fetch_runner, "fetch_paper", side_effect=fake_fetch
                    ),
                    contextlib.redirect_stdout(stdout),
                    contextlib.redirect_stderr(stderr),
                ):
                    exit_code = paper_fetch_cli.main()
            finally:
                sys.argv = original_argv

            self.assertEqual(exit_code, 0)
            self.assertEqual(stderr.getvalue(), "")
            self.assertTrue(
                all(
                    json.loads(line)["contract"] == "paper-fetch/receipt"
                    for line in stdout.getvalue().splitlines()
                )
            )
            self.assertEqual(captured["modes"], {"article", "markdown"})
            saved_path = output_dir / "Example_et_al_2026_Example_Article.md"
            self.assertTrue(saved_path.exists())
            rendered = saved_path.read_text(encoding="utf-8")
            self.assertIn("![Figure 1](10.1016_test_assets/figure-1.png)", rendered)
            self.assertNotIn(str(figure_path), rendered)

    def test_main_implicit_format_writes_markdown_to_output_dir_default_file(
        self,
    ) -> None:
        article = sample_article()
        captured: dict[str, object] = {}

        def fake_fetch(*args, **kwargs):
            self.assertTrue(output_dir.is_dir())
            captured.update(kwargs)
            return build_fetch_envelope(
                article, modes=kwargs["modes"], render=kwargs["render"]
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "papers"
            stdout = io.StringIO()
            stderr = io.StringIO()
            original_argv = sys.argv
            sys.argv = [
                "paper_fetch.py",
                "fetch",
                "--query",
                "10.1016/test",
                "--output-dir",
                str(output_dir),
            ]
            try:
                with (
                    mock.patch.object(
                        fetch_runner, "build_runtime_env", return_value={}
                    ),
                    mock.patch.object(
                        fetch_runner, "fetch_paper", side_effect=fake_fetch
                    ),
                    contextlib.redirect_stdout(stdout),
                    contextlib.redirect_stderr(stderr),
                ):
                    exit_code = paper_fetch_cli.main()
            finally:
                sys.argv = original_argv

            self.assertEqual(exit_code, 0)
            self.assertEqual(stderr.getvalue(), "")
            self.assertTrue(
                all(
                    json.loads(line)["contract"] == "paper-fetch/receipt"
                    for line in stdout.getvalue().splitlines()
                )
            )
            self.assertEqual(captured["modes"], {"article", "markdown"})
            self.assertTrue(
                (output_dir / "Example_et_al_2026_Example_Article.md").exists()
            )

    def test_main_creates_env_download_dir_before_fetch(self) -> None:
        article = sample_article()
        captured: dict[str, object] = {}

        def fake_fetch(*args, **kwargs):
            self.assertTrue(output_dir.is_dir())
            captured.update(kwargs)
            return build_fetch_envelope(
                article, modes=kwargs["modes"], render=kwargs["render"]
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "env-downloads"
            stdout = io.StringIO()
            stderr = io.StringIO()
            with (
                mock.patch.object(
                    fetch_runner,
                    "build_runtime_env",
                    return_value={DOWNLOAD_DIR_ENV_VAR: str(output_dir)},
                ),
                mock.patch.object(fetch_runner, "fetch_paper", side_effect=fake_fetch),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                exit_code = paper_fetch_cli.main(
                    ["fetch", "--query", "10.1016/test", "--preset", "archive"]
                )

            self.assertEqual(exit_code, 0)
            self.assertEqual(stderr.getvalue(), "")
            self.assertIn(
                "# Example Article",
                Path(json.loads(stdout.getvalue())["body_path"]).read_text(),
            )
            self.assertEqual(captured["context"].download_dir, output_dir)
            self.assertTrue(
                (output_dir / "Example_et_al_2026_Example_Article.md").exists()
            )

    def test_main_rejects_output_dir_that_is_existing_file_before_fetch(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "papers"
            output_dir.write_text("not a directory", encoding="utf-8")
            fetch_mock = mock.Mock(side_effect=AssertionError("fetch should not run"))
            stdout = io.StringIO()
            stderr = io.StringIO()

            with (
                mock.patch.object(fetch_runner, "build_runtime_env", return_value={}),
                mock.patch.object(fetch_runner, "fetch_paper", fetch_mock),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                exit_code = paper_fetch_cli.main(
                    [
                        "fetch",
                        "--query",
                        "10.1016/test",
                        "--output-dir",
                        str(output_dir),
                    ]
                )

            self.assertEqual(exit_code, 1)
            self.assertTrue(
                all(
                    json.loads(line)["contract"] == "paper-fetch/receipt"
                    for line in stdout.getvalue().splitlines()
                )
            )
            self.assertEqual(fetch_mock.call_count, 0)
            payload = json.loads(stderr.getvalue())
            self.assertEqual(payload["status"], "error")
            self.assertIn("not a directory", payload["reason"])

    def test_main_does_not_create_parent_for_explicit_output_file(self) -> None:
        article = sample_article()
        calls: list[str] = []

        def fake_fetch(*args, **kwargs):
            calls.append("fetch")
            return build_fetch_envelope(
                article, modes=kwargs["modes"], render=kwargs["render"]
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "downloads"
            output_path = Path(tmpdir) / "missing-parent" / "article.md"
            stdout = io.StringIO()
            stderr = io.StringIO()

            with (
                mock.patch.object(fetch_runner, "build_runtime_env", return_value={}),
                mock.patch.object(
                    fetch_runner, "resolve_cli_download_dir", return_value=output_dir
                ),
                mock.patch.object(fetch_runner, "fetch_paper", side_effect=fake_fetch),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
                self.assertRaises(FileNotFoundError),
            ):
                paper_fetch_cli.main(
                    ["fetch", "--query", "10.1016/test", "--output", str(output_path)]
                )

            self.assertEqual(calls, ["fetch"])
            self.assertTrue(
                all(
                    json.loads(line)["contract"] == "paper-fetch/receipt"
                    for line in stdout.getvalue().splitlines()
                )
            )
            self.assertEqual(stderr.getvalue(), "")
            self.assertFalse(output_path.parent.exists())

    def test_main_writes_json_and_both_to_output_dir_default_files_when_output_is_implicit(
        self,
    ) -> None:
        article = sample_article()

        for output_format, expected_name in (
            ("json", "Example_et_al_2026_Example_Article.json"),
            ("both", "Example_et_al_2026_Example_Article.both.json"),
        ):
            with (
                self.subTest(output_format=output_format),
                tempfile.TemporaryDirectory() as tmpdir,
            ):
                output_dir = Path(tmpdir) / "papers"

                def fake_fetch(*args, **kwargs):
                    return build_fetch_envelope(
                        article, modes=kwargs["modes"], render=kwargs["render"]
                    )

                stdout = io.StringIO()
                stderr = io.StringIO()
                original_argv = sys.argv
                sys.argv = [
                    "paper_fetch.py",
                    "fetch",
                    "--query",
                    "10.1016/test",
                    "--artifact-mode",
                    "all",
                    "--format",
                    output_format,
                    "--output-dir",
                    str(output_dir),
                ]
                try:
                    with (
                        mock.patch.object(
                            fetch_runner, "build_runtime_env", return_value={}
                        ),
                        mock.patch.object(
                            fetch_runner, "fetch_paper", side_effect=fake_fetch
                        ),
                        contextlib.redirect_stdout(stdout),
                        contextlib.redirect_stderr(stderr),
                    ):
                        exit_code = paper_fetch_cli.main()
                finally:
                    sys.argv = original_argv

                self.assertEqual(exit_code, 0)
                self.assertEqual(stderr.getvalue(), "")
                self.assertTrue(
                    all(
                        json.loads(line)["contract"] == "paper-fetch/receipt"
                        for line in stdout.getvalue().splitlines()
                    )
                )
                self.assertTrue((output_dir / expected_name).exists())
                payload = json.loads(
                    (output_dir / expected_name).read_text(encoding="utf-8")
                )
                if output_format == "json":
                    self.assertEqual(payload["doi"], "10.1016/test")
                else:
                    self.assertIn("article", payload)
                    self.assertIn("markdown", payload)

    def test_main_explicit_stdout_keeps_printing_with_output_dir(self) -> None:
        article = sample_article()

        def fake_fetch(*args, **kwargs):
            return build_fetch_envelope(
                article, modes=kwargs["modes"], render=kwargs["render"]
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "papers"
            stdout = io.StringIO()
            stderr = io.StringIO()
            original_argv = sys.argv
            sys.argv = [
                "paper_fetch.py",
                "fetch",
                "--query",
                "10.1016/test",
                "--output",
                "-",
                "--output-dir",
                str(output_dir),
            ]
            try:
                with (
                    mock.patch.object(
                        fetch_runner, "build_runtime_env", return_value={}
                    ),
                    mock.patch.object(
                        fetch_runner, "fetch_paper", side_effect=fake_fetch
                    ),
                    contextlib.redirect_stdout(stdout),
                    contextlib.redirect_stderr(stderr),
                ):
                    exit_code = paper_fetch_cli.main()
            finally:
                sys.argv = original_argv

            self.assertEqual(exit_code, 0)
            self.assertEqual(stderr.getvalue(), "")
            self.assertIn("# Example Article", stdout.getvalue())
            self.assertFalse(
                (output_dir / "Example_et_al_2026_Example_Article.md").exists()
            )

    def test_main_uses_resolved_default_download_dir_for_save_markdown(self) -> None:
        article = sample_article()
        captured: dict[str, object] = {}

        def fake_fetch(*args, **kwargs):
            captured.update(kwargs)
            return build_envelope(article)

        with tempfile.TemporaryDirectory() as tmpdir:
            default_dir = Path(tmpdir) / "downloads"
            stdout = io.StringIO()
            stderr = io.StringIO()
            original_argv = sys.argv
            sys.argv = [
                "paper_fetch.py",
                "fetch",
                "--query",
                "10.1016/test",
                "--save-markdown",
                "--preset",
                "archive",
            ]
            try:
                with (
                    mock.patch.object(
                        fetch_runner, "build_runtime_env", return_value={}
                    ),
                    mock.patch.object(
                        fetch_runner,
                        "resolve_cli_download_dir",
                        return_value=default_dir,
                    ),
                    mock.patch.object(
                        fetch_runner, "fetch_paper", side_effect=fake_fetch
                    ),
                    contextlib.redirect_stdout(stdout),
                    contextlib.redirect_stderr(stderr),
                ):
                    exit_code = paper_fetch_cli.main()
            finally:
                sys.argv = original_argv

            self.assertEqual(exit_code, 0)
            self.assertEqual(stderr.getvalue(), "")
            self.assertEqual(captured["context"].download_dir, default_dir)
            self.assertTrue(
                (default_dir / "Example_et_al_2026_Example_Article.md").exists()
            )

    def test_save_markdown_to_disk_rewrites_local_asset_links_relative_to_saved_file(
        self,
    ) -> None:
        article = sample_article()

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "downloads"
            asset_dir = output_dir / "10.1016_test_assets"
            asset_dir.mkdir(parents=True)
            figure_path = asset_dir / "figure%201.png"
            supplement_path = asset_dir / "supplement data%.pdf"
            figure_path.write_bytes(b"figure")
            supplement_path.write_bytes(b"supplement")
            article.sections[0] = replace(
                article.sections[0],
                text=article.sections[0].text
                + f"\n\nAbsolute path mention: {figure_path}",
            )

            article.assets = [
                Asset(
                    kind="figure",
                    heading="Figure 1",
                    caption="Body figure.",
                    path=str(figure_path),
                    section="body",
                ),
                Asset(
                    kind="supplementary",
                    heading="Supplementary Data",
                    caption="Raw measurements.",
                    path=str(supplement_path),
                ),
                Asset(
                    kind="supplementary",
                    heading="Remote Appendix",
                    caption="Hosted by publisher.",
                    url="https://example.test/appendix.pdf",
                ),
            ]
            envelope = build_fetch_envelope(
                article,
                modes={"article", "markdown"},
                render=RenderOptions(asset_profile="all"),
            )

            assert envelope.markdown is not None
            self.assertIn(str(figure_path), envelope.markdown)
            self.assertIn(str(supplement_path), envelope.markdown)

            save_markdown_to_disk(
                envelope,
                output_dir=output_dir,
                request_label="--save-markdown",
            )

            rendered = (output_dir / "Example_et_al_2026_Example_Article.md").read_text(
                encoding="utf-8"
            )
            self.assertIn("![Figure 1](10.1016_test_assets/figure%25201.png)", rendered)
            self.assertIn(
                "[Supplementary Data](10.1016_test_assets/supplement%20data%25.pdf)",
                rendered,
            )
            self.assertIn(
                "[Remote Appendix](https://example.test/appendix.pdf)", rendered
            )
            self.assertIn(f"Absolute path mention: {figure_path}", rendered)
            self.assertEqual(rendered.count(str(figure_path)), 1)
            self.assertNotIn(f"]({figure_path})", rendered)
            self.assertNotIn(f"]({supplement_path})", rendered)

    def test_save_markdown_to_disk_skips_when_content_kind_is_not_fulltext(
        self,
    ) -> None:
        article = sample_article()
        article.sections = []
        article.quality.content_kind = "abstract_only"
        article.quality.has_fulltext = False
        article.quality.has_abstract = True
        envelope = build_fetch_envelope(
            article,
            modes={"article", "markdown"},
            render=RenderOptions(),
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "downloads"
            save_markdown_to_disk(
                envelope,
                output_dir=output_dir,
                request_label="--save-markdown",
            )

            self.assertFalse(
                (output_dir / "Example_et_al_2026_Example_Article.md").exists()
            )
            self.assertIn(
                trace_facts(
                    trace_event("download", "markdown_skipped_no_fulltext", "info")
                ),
                trace_facts(envelope.trace),
            )
            self.assertTrue(
                any(
                    "nothing written to disk" in warning
                    for warning in envelope.quality.warnings
                )
            )

    def test_main_rewrites_local_asset_links_for_markdown_output_file(self) -> None:
        article = sample_article()
        captured: dict[str, object] = {}

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "downloads"
            output_dir.mkdir(parents=True)
            asset_dir = output_dir / "10.1016_test_assets"
            asset_dir.mkdir()
            figure_path = asset_dir / "figure-1.png"
            figure_path.write_bytes(b"figure")
            article.assets = [
                Asset(
                    kind="figure",
                    heading="Figure 1",
                    caption="Body figure.",
                    path=str(figure_path),
                    section="body",
                )
            ]

            def fake_fetch(*args, **kwargs):
                captured.update(kwargs)
                return build_fetch_envelope(
                    article, modes=kwargs["modes"], render=kwargs["render"]
                )

            output_path = output_dir / "article.md"
            stdout = io.StringIO()
            stderr = io.StringIO()
            original_argv = sys.argv
            sys.argv = [
                "paper_fetch.py",
                "fetch",
                "--query",
                "10.1016/test",
                "--format",
                "markdown",
                "--asset-profile",
                "body",
                "--output-dir",
                str(output_dir),
                "--output",
                str(output_path),
            ]
            try:
                with (
                    mock.patch.object(
                        fetch_runner, "build_runtime_env", return_value={}
                    ),
                    mock.patch.object(
                        fetch_runner, "fetch_paper", side_effect=fake_fetch
                    ),
                    contextlib.redirect_stdout(stdout),
                    contextlib.redirect_stderr(stderr),
                ):
                    exit_code = paper_fetch_cli.main()
            finally:
                sys.argv = original_argv

            self.assertEqual(exit_code, 0)
            self.assertTrue(
                all(
                    json.loads(line)["contract"] == "paper-fetch/receipt"
                    for line in stdout.getvalue().splitlines()
                )
            )
            self.assertEqual(stderr.getvalue(), "")
            self.assertEqual(captured["modes"], {"article", "markdown"})
            self.assertNotEqual(captured["context"].download_dir, output_dir)
            rendered = output_path.read_text(encoding="utf-8")
            self.assertIn("![Figure 1](10.1016_test_assets/figure-1.png)", rendered)
            self.assertNotIn(str(figure_path), rendered)

    def test_rewrite_markdown_asset_links_only_changes_placeholder_links(self) -> None:
        article = sample_article()

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "downloads"
            output_dir.mkdir(parents=True)
            asset_dir = output_dir / "10.1016_test_assets"
            asset_dir.mkdir()
            figure_path = asset_dir / "figure-1.png"
            supplementary_path = asset_dir / "figure-1.png.backup"
            figure_path.write_bytes(b"figure")
            supplementary_path.write_bytes(b"supplementary")
            article.sections[0] = replace(
                article.sections[0],
                text=article.sections[0].text
                + f"\n\nBody mentions {figure_path} and {supplementary_path}.",
            )
            article.assets = [
                Asset(
                    kind="figure",
                    heading="Figure 1",
                    caption="Body figure.",
                    path=str(figure_path),
                    section="body",
                ),
                Asset(
                    kind="supplementary",
                    heading="Backup",
                    caption="Archive.",
                    path=str(supplementary_path),
                ),
            ]
            envelope = build_fetch_envelope(
                article,
                modes={"article", "markdown"},
                render=RenderOptions(asset_profile="all"),
            )

            rewritten = rewrite_markdown_asset_links(
                envelope.markdown or "",
                envelope,
                target_path=output_dir / "article.md",
            )

            self.assertIn("![Figure 1](10.1016_test_assets/figure-1.png)", rewritten)
            self.assertIn(
                "[Backup](10.1016_test_assets/figure-1.png.backup)", rewritten
            )
            self.assertIn(
                f"Body mentions {figure_path} and {supplementary_path}.", rewritten
            )

    def test_rewrite_markdown_asset_links_rewrites_inline_section_images_without_touching_plain_text_paths(
        self,
    ) -> None:
        article = sample_article()

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "downloads"
            output_dir.mkdir(parents=True)
            asset_dir = output_dir / "10.1016_test_assets"
            asset_dir.mkdir()
            figure_path = asset_dir / "figure-1.png"
            figure_path.write_bytes(b"figure")
            article.sections[0] = replace(
                article.sections[0],
                text="\n".join(
                    [
                        "Body mentions the original path in prose:",
                        str(figure_path),
                        "",
                        f"![Figure 1]({figure_path})",
                        "",
                        "**Figure 1.** Inline caption text.",
                    ]
                ),
            )
            article.assets = [
                Asset(
                    kind="figure",
                    heading="Figure 1",
                    caption="Inline caption text.",
                    path=str(figure_path),
                    section="body",
                )
            ]
            envelope = build_fetch_envelope(
                article,
                modes={"article", "markdown"},
                render=RenderOptions(asset_profile="body"),
            )

            rewritten = rewrite_markdown_asset_links(
                envelope.markdown or "",
                envelope,
                target_path=output_dir / "article.md",
            )

            self.assertIn("![Figure 1](10.1016_test_assets/figure-1.png)", rewritten)
            self.assertIn(str(figure_path), rewritten)
            self.assertEqual(rewritten.count(str(figure_path)), 1)

    def test_rewrite_markdown_asset_links_handles_image_alt_with_brackets(self) -> None:
        article = sample_article()

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "downloads"
            output_dir.mkdir(parents=True)
            asset_dir = output_dir / "body_assets"
            asset_dir.mkdir()
            figure_path = asset_dir / "figure-1.png"
            figure_path.write_bytes(b"figure")
            article.sections[0] = replace(
                article.sections[0],
                text=f"![Functional relation $\\mathcal{{F}}[R(\\Delta)]$]({figure_path})",
            )
            article.assets = [
                Asset(
                    kind="figure",
                    heading="Figure 1",
                    caption="Functional relation.",
                    path=str(figure_path),
                    section="body",
                )
            ]
            envelope = build_fetch_envelope(
                article,
                modes={"article", "markdown"},
                render=RenderOptions(asset_profile="body"),
            )
            envelope.markdown = (
                f"![Functional relation $\\mathcal{{F}}[R(\\Delta)]$]({figure_path})"
            )

            rewritten = rewrite_markdown_asset_links(
                envelope.markdown or "",
                envelope,
                target_path=output_dir / "article.md",
            )

            self.assertIn(
                "![Figure 1](body_assets/figure-1.png)",
                rewritten,
            )
            self.assertNotIn("Functional relation", rewritten)
            self.assertNotIn(str(figure_path), rewritten)

    def test_rewrite_markdown_asset_links_prefers_updated_asset_path_over_existing_old_path(
        self,
    ) -> None:
        article = sample_article()

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "downloads"
            output_dir.mkdir(parents=True)
            old_asset_dir = output_dir / "10.3390_test_assets"
            new_asset_dir = output_dir / "body_assets"
            old_asset_dir.mkdir()
            new_asset_dir.mkdir()
            old_path = old_asset_dir / "figure-1.png"
            new_path = new_asset_dir / "figure-1.png"
            old_path.write_bytes(b"old figure")
            new_path.write_bytes(b"new figure")
            article.sections[0] = replace(
                article.sections[0], text=f"![Figure 1]({old_path})"
            )
            article.assets = [
                Asset(
                    kind="figure",
                    heading="Figure 1",
                    caption="Inline caption text.",
                    path=str(new_path),
                    section="body",
                )
            ]
            envelope = build_fetch_envelope(
                article,
                modes={"article", "markdown"},
                render=RenderOptions(asset_profile="body"),
            )
            envelope.markdown = f"![Figure 1]({old_path})"

            rewritten = rewrite_markdown_asset_links(
                envelope.markdown or "",
                envelope,
                target_path=output_dir / "article.md",
            )

            self.assertIn("![Figure 1](body_assets/figure-1.png)", rewritten)
            self.assertNotIn("10.3390_test_assets", rewritten)
            self.assertNotIn(str(old_path), rewritten)

    def test_rewrite_markdown_asset_links_maps_remote_figure_urls_to_downloaded_local_assets(
        self,
    ) -> None:
        article = sample_article()

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "downloads"
            output_dir.mkdir(parents=True)
            asset_dir = output_dir / "10.1073_pnas.1219683110_assets"
            asset_dir.mkdir()
            figure_path = asset_dir / "pnas.1219683110fig03.jpeg"
            figure_path.write_bytes(b"figure")
            article.sections[0] = replace(
                article.sections[0],
                text="\n".join(
                    [
                        "Remote image before local rewrite:",
                        "![Figure 3](https://www.pnas.org/cms/10.1073/pnas.1219683110/asset/example/assets/graphic/pnas.1219683110fig03.jpeg)",
                        "",
                        "**Figure 3.** Inline caption text.",
                    ]
                ),
            )
            article.assets = [
                Asset(
                    kind="figure",
                    heading="Figure 3",
                    caption="Inline caption text.",
                    path=str(figure_path),
                    section="body",
                )
            ]
            envelope = build_fetch_envelope(
                article,
                modes={"article", "markdown"},
                render=RenderOptions(asset_profile="body"),
            )

            rewritten = rewrite_markdown_asset_links(
                envelope.markdown or "",
                envelope,
                target_path=output_dir / "article.md",
            )

            self.assertIn(
                "![Figure 3](10.1073_pnas.1219683110_assets/pnas.1219683110fig03.jpeg)",
                rewritten,
            )
            self.assertNotIn(
                "https://www.pnas.org/cms/10.1073/pnas.1219683110/asset/example",
                rewritten,
            )

    def test_rewrite_markdown_asset_links_prefers_downloaded_root_relative_formula(
        self,
    ) -> None:
        article = sample_article()
        article.metadata.landing_page_url = (
            "https://onlinelibrary.wiley.com/doi/full/10.1029/2018JG004401"
        )
        root_relative_url = (
            "/cms/asset/c6fe1dcf-2f28-4c4b-8f62-dcd6a5346827/jgrg21136-math-0029.png"
        )
        absolute_url = f"https://onlinelibrary.wiley.com{root_relative_url}"

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "downloads"
            asset_dir = output_dir / "10.1029_2018jg004401_assets"
            asset_dir.mkdir(parents=True)
            formula_path = asset_dir / "jgrg21136-math-0029.png"
            formula_path.write_bytes(b"formula")
            article.assets = [
                Asset(
                    kind="formula",
                    heading="Formula 29",
                    url=absolute_url,
                    original_url=absolute_url,
                    path=str(formula_path),
                    section="body",
                )
            ]
            envelope = build_fetch_envelope(
                article,
                modes={"article", "markdown"},
                render=RenderOptions(asset_profile="body"),
            )
            envelope.markdown = f"![Formula]({root_relative_url})"

            rewritten = rewrite_markdown_asset_links(
                envelope.markdown,
                envelope,
                target_path=output_dir / "article.md",
            )

        self.assertEqual(
            rewritten,
            "![Formula](10.1029_2018jg004401_assets/jgrg21136-math-0029.png)",
        )
        self.assertNotIn("onlinelibrary.wiley.com", rewritten)

    def test_rewrite_markdown_asset_links_expands_unmatched_cms_url_from_landing_page(
        self,
    ) -> None:
        article = sample_article()
        article.metadata.landing_page_url = (
            "https://onlinelibrary.wiley.com/doi/full/10.1029/2018JG004401"
        )
        root_relative_url = "/cms/asset/example/jgrg21136-math-0029.png"
        envelope = build_fetch_envelope(
            article,
            modes={"article", "markdown"},
            render=RenderOptions(asset_profile="body"),
        )
        envelope.markdown = f"![Formula]({root_relative_url})"

        rewritten = rewrite_markdown_asset_links(
            envelope.markdown,
            envelope,
            target_path=Path("output/article.md"),
        )

        self.assertEqual(
            rewritten,
            "![Formula](https://onlinelibrary.wiley.com/cms/asset/example/jgrg21136-math-0029.png)",
        )
        self.assertNotIn("../../cms", rewritten)

    def test_rewrite_markdown_asset_links_keeps_cms_url_without_valid_landing_page(
        self,
    ) -> None:
        root_relative_url = "/cms/asset/example/jgrg21136-math-0029.png"
        for landing_page_url in (None, "/relative/article", "ftp://example.test/paper"):
            with self.subTest(landing_page_url=landing_page_url):
                article = sample_article()
                article.metadata.landing_page_url = landing_page_url
                envelope = build_fetch_envelope(
                    article,
                    modes={"article", "markdown"},
                    render=RenderOptions(asset_profile="body"),
                )
                envelope.markdown = f"![Formula]({root_relative_url})"

                rewritten = rewrite_markdown_asset_links(
                    envelope.markdown,
                    envelope,
                    target_path=Path("output/article.md"),
                )

                self.assertEqual(rewritten, envelope.markdown)
                self.assertNotIn("../../cms", rewritten)

    def test_rewrite_markdown_asset_links_maps_ieee_full_and_preview_fallback_urls(
        self,
    ) -> None:
        article = sample_article()
        article.sections[0] = replace(
            article.sections[0],
            text="\n".join(
                [
                    "IEEE inline images before local rewrite:",
                    "![Fig. 1](https://ieeexplore.ieee.org/mediastore/IEEE/content/media/10932570/garg1-0932570-large.gif)",
                    "![Fig. 2](https://ieeexplore.ieee.org/mediastore/IEEE/content/media/10932570/garg2-0932570-large.gif)",
                ]
            ),
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "downloads"
            output_dir.mkdir(parents=True)
            asset_dir = output_dir / "10.1109_CICTN64563.2025.10932570_assets"
            asset_dir.mkdir()
            full_path = asset_dir / "garg1-0932570-large.gif"
            preview_path = asset_dir / "garg2-0932570-small.gif"
            full_path.write_bytes(b"full")
            preview_path.write_bytes(b"preview")
            article.assets = [
                Asset(
                    kind="figure",
                    heading="Fig. 1",
                    caption="Full-size figure.",
                    path=str(full_path),
                    section="body",
                    original_url="https://ieeexplore.ieee.org/mediastore/IEEE/content/media/10932570/garg1-0932570-large.gif",
                    download_url="https://ieeexplore.ieee.org/mediastore/IEEE/content/media/10932570/garg1-0932570-large.gif",
                    download_tier="full_size",
                ),
                Asset(
                    kind="figure",
                    heading="Fig. 2",
                    caption="Preview fallback figure.",
                    path=str(preview_path),
                    section="body",
                    original_url="https://ieeexplore.ieee.org/mediastore/IEEE/content/media/10932570/garg2-0932570-large.gif",
                    download_url="https://ieeexplore.ieee.org/mediastore/IEEE/content/media/10932570/garg2-0932570-small.gif",
                    download_tier="preview",
                ),
            ]
            envelope = build_fetch_envelope(
                article,
                modes={"article", "markdown"},
                render=RenderOptions(asset_profile="body"),
            )

            rewritten = rewrite_markdown_asset_links(
                envelope.markdown or "",
                envelope,
                target_path=output_dir / "article.md",
            )

            self.assertIn(
                "![Figure 1](10.1109_CICTN64563.2025.10932570_assets/garg1-0932570-large.gif)",
                rewritten,
            )
            self.assertIn(
                "![Figure 2](10.1109_CICTN64563.2025.10932570_assets/garg2-0932570-small.gif)",
                rewritten,
            )
            self.assertNotIn("ieeexplore.ieee.org/mediastore", rewritten)

    def test_rewrite_markdown_asset_links_rewrites_repo_relative_local_paths_against_output_file(
        self,
    ) -> None:
        article = sample_article()

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmpdir:
            repo_root = Path(tmpdir)
            output_dir = repo_root / "scratch_outputs" / "10.1073_pnas.1219683110"
            output_dir.mkdir(parents=True)
            asset_dir = output_dir / "10.1073_pnas.1219683110_assets"
            asset_dir.mkdir()
            figure_path = asset_dir / "pnas.1219683110fig01.jpeg"
            figure_path.write_bytes(b"figure")
            repo_relative_path = figure_path.relative_to(Path.cwd())

            article.sections[0] = replace(
                article.sections[0],
                text="\n".join(
                    [
                        "Repo-relative image before local rewrite:",
                        f"![Figure 1]({repo_relative_path.as_posix()})",
                        "",
                        "**Figure 1.** Inline caption text.",
                    ]
                ),
            )
            article.assets = [
                Asset(
                    kind="figure",
                    heading="Figure 1",
                    caption="Inline caption text.",
                    path=repo_relative_path.as_posix(),
                    section="body",
                )
            ]
            envelope = build_fetch_envelope(
                article,
                modes={"article", "markdown"},
                render=RenderOptions(asset_profile="body"),
            )

            rewritten = rewrite_markdown_asset_links(
                envelope.markdown or "",
                envelope,
                target_path=output_dir / "10.1073_pnas.1219683110.md",
            )

            self.assertIn(
                "![Figure 1](10.1073_pnas.1219683110_assets/pnas.1219683110fig01.jpeg)",
                rewritten,
            )
            self.assertNotIn(f"![Figure 1]({repo_relative_path.as_posix()})", rewritten)

    def test_rewrite_markdown_asset_links_resolves_symlinked_absolute_asset_paths(
        self,
    ) -> None:
        article = sample_article()

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_root = Path(tmpdir)
            real_root = tmp_root / "real"
            alias_root = tmp_root / "alias"
            real_root.mkdir()
            try:
                os.symlink(real_root, alias_root)
            except (OSError, NotImplementedError):
                self.skipTest("filesystem does not support symlinks")

            output_dir = real_root / "downloads"
            asset_dir = alias_root / "downloads" / "10.1016_test_assets"
            asset_dir.mkdir(parents=True)
            figure_path = asset_dir / "figure-1.png"
            figure_path.write_bytes(b"figure")
            article.sections[0] = replace(
                article.sections[0], text=f"![Figure 1]({figure_path})"
            )
            article.assets = [
                Asset(
                    kind="figure",
                    heading="Figure 1",
                    caption="Body figure.",
                    path=str(figure_path),
                    section="body",
                )
            ]
            envelope = build_fetch_envelope(
                article,
                modes={"article", "markdown"},
                render=RenderOptions(asset_profile="body"),
            )

            rewritten = rewrite_markdown_asset_links(
                envelope.markdown or "",
                envelope,
                target_path=output_dir / "article.md",
            )

            self.assertIn("![Figure 1](10.1016_test_assets/figure-1.png)", rewritten)
            self.assertNotIn(str(figure_path), rewritten)

    def test_main_rewrites_local_asset_links_for_both_output_file(self) -> None:
        article = sample_article()

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "downloads"
            output_dir.mkdir(parents=True)
            asset_dir = output_dir / "10.1016_test_assets"
            asset_dir.mkdir()
            figure_path = asset_dir / "figure-1.png"
            figure_path.write_bytes(b"figure")
            article.assets = [
                Asset(
                    kind="figure",
                    heading="Figure 1",
                    caption="Body figure.",
                    path=str(figure_path),
                    section="body",
                )
            ]

            def fake_fetch(*args, **kwargs):
                return build_fetch_envelope(
                    article, modes=kwargs["modes"], render=kwargs["render"]
                )

            output_path = output_dir / "result.json"
            stdout = io.StringIO()
            stderr = io.StringIO()
            original_argv = sys.argv
            sys.argv = [
                "paper_fetch.py",
                "fetch",
                "--query",
                "10.1016/test",
                "--format",
                "both",
                "--asset-profile",
                "body",
                "--output-dir",
                str(output_dir),
                "--output",
                str(output_path),
            ]
            try:
                with (
                    mock.patch.object(
                        fetch_runner, "build_runtime_env", return_value={}
                    ),
                    mock.patch.object(
                        fetch_runner, "fetch_paper", side_effect=fake_fetch
                    ),
                    contextlib.redirect_stdout(stdout),
                    contextlib.redirect_stderr(stderr),
                ):
                    exit_code = paper_fetch_cli.main()
            finally:
                sys.argv = original_argv

            self.assertEqual(exit_code, 0)
            self.assertTrue(
                all(
                    json.loads(line)["contract"] == "paper-fetch/receipt"
                    for line in stdout.getvalue().splitlines()
                )
            )
            self.assertEqual(stderr.getvalue(), "")
            payload = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertIn(
                "![Figure 1](10.1016_test_assets/figure-1.png)", payload["markdown"]
            )
            self.assertNotIn(str(figure_path), payload["markdown"])

    def test_main_defaults_to_temporary_read_without_assets(self) -> None:
        article = sample_article()
        captured: dict[str, object] = {}

        def fake_fetch(*args, **kwargs):
            captured.update(kwargs)
            return build_envelope(article)

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "downloads"
            stdout = io.StringIO()
            stderr = io.StringIO()
            original_argv = sys.argv
            sys.argv = ["paper_fetch.py", "fetch", "--query", "10.1016/test"]
            try:
                with (
                    mock.patch.object(
                        fetch_runner, "build_runtime_env", return_value={}
                    ),
                    mock.patch.object(
                        fetch_runner,
                        "resolve_cli_download_dir",
                        return_value=output_dir,
                    ),
                    mock.patch.object(
                        fetch_runner, "fetch_paper", side_effect=fake_fetch
                    ),
                    contextlib.redirect_stdout(stdout),
                    contextlib.redirect_stderr(stderr),
                ):
                    exit_code = paper_fetch_cli.main()
            finally:
                sys.argv = original_argv

            self.assertEqual(exit_code, 0)
            self.assertEqual(stderr.getvalue(), "")
            self.assertEqual(captured["modes"], {"article", "markdown"})
            self.assertEqual(
                captured["render"],
                RenderOptions(
                    include_refs="all", asset_profile="none", max_tokens="full_text"
                ),
            )
            self.assertEqual(
                captured["strategy"],
                FetchStrategy(
                    allow_metadata_only_fallback=True,
                    preferred_providers=None,
                    asset_profile="none",
                ),
            )
            self.assertEqual(captured["context"].artifact_mode, "none")
            self.assertNotEqual(captured["context"].download_dir, output_dir)
            self.assertTrue(
                (
                    captured["context"].download_dir
                    / "Example_et_al_2026_Example_Article.md"
                ).exists()
            )

    def test_main_markdown_assets_writes_json_or_both_primary_output_and_markdown_artifact(
        self,
    ) -> None:
        article = sample_article()

        for output_format, expected_name in (
            ("json", "Example_et_al_2026_Example_Article.json"),
            ("both", "Example_et_al_2026_Example_Article.both.json"),
        ):
            with (
                self.subTest(output_format=output_format),
                tempfile.TemporaryDirectory() as tmpdir,
            ):
                output_dir = Path(tmpdir) / "papers"

                def fake_fetch(*args, **kwargs):
                    return build_fetch_envelope(
                        article, modes=kwargs["modes"], render=kwargs["render"]
                    )

                stdout = io.StringIO()
                stderr = io.StringIO()
                original_argv = sys.argv
                sys.argv = [
                    "paper_fetch.py",
                    "fetch",
                    "--query",
                    "10.1016/test",
                    "--artifact-mode",
                    "markdown-assets",
                    "--format",
                    output_format,
                    "--output-dir",
                    str(output_dir),
                ]
                try:
                    with (
                        mock.patch.object(
                            fetch_runner, "build_runtime_env", return_value={}
                        ),
                        mock.patch.object(
                            fetch_runner, "fetch_paper", side_effect=fake_fetch
                        ),
                        contextlib.redirect_stdout(stdout),
                        contextlib.redirect_stderr(stderr),
                    ):
                        exit_code = paper_fetch_cli.main()
                finally:
                    sys.argv = original_argv

                self.assertEqual(exit_code, 0)
                self.assertEqual(stderr.getvalue(), "")
                self.assertTrue(
                    all(
                        json.loads(line)["contract"] == "paper-fetch/receipt"
                        for line in stdout.getvalue().splitlines()
                    )
                )
                self.assertTrue((output_dir / expected_name).exists())
                self.assertTrue(
                    (output_dir / "Example_et_al_2026_Example_Article.md").exists()
                )

    def test_main_artifact_mode_none_still_writes_primary_output_dir_file(self) -> None:
        article = sample_article()
        captured: dict[str, object] = {}

        def fake_fetch(*args, **kwargs):
            captured.update(kwargs)
            return build_envelope(article)

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "downloads"
            stdout = io.StringIO()
            stderr = io.StringIO()
            original_argv = sys.argv
            sys.argv = [
                "paper_fetch.py",
                "fetch",
                "--query",
                "10.1016/test",
                "--artifact-mode",
                "none",
                "--output-dir",
                str(output_dir),
            ]
            try:
                with (
                    mock.patch.object(
                        fetch_runner, "build_runtime_env", return_value={}
                    ),
                    mock.patch.object(
                        fetch_runner, "fetch_paper", side_effect=fake_fetch
                    ),
                    contextlib.redirect_stdout(stdout),
                    contextlib.redirect_stderr(stderr),
                ):
                    exit_code = paper_fetch_cli.main()
            finally:
                sys.argv = original_argv

            self.assertEqual(exit_code, 0)
            self.assertTrue(
                all(
                    json.loads(line)["contract"] == "paper-fetch/receipt"
                    for line in stdout.getvalue().splitlines()
                )
            )
            self.assertEqual(stderr.getvalue(), "")
            self.assertEqual(captured["context"].artifact_mode, "none")
            self.assertEqual(captured["context"].download_dir, output_dir)
            self.assertTrue(
                (output_dir / "Example_et_al_2026_Example_Article.md").exists()
            )

    def test_main_artifact_mode_none_still_allows_explicit_save_markdown(self) -> None:
        article = sample_article()
        captured: dict[str, object] = {}

        def fake_fetch(*args, **kwargs):
            captured.update(kwargs)
            return build_envelope(article)

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "downloads"
            stdout = io.StringIO()
            stderr = io.StringIO()
            original_argv = sys.argv
            sys.argv = [
                "paper_fetch.py",
                "fetch",
                "--query",
                "10.1016/test",
                "--artifact-mode",
                "none",
                "--output-dir",
                str(output_dir),
                "--save-markdown",
            ]
            try:
                with (
                    mock.patch.object(
                        fetch_runner, "build_runtime_env", return_value={}
                    ),
                    mock.patch.object(
                        fetch_runner, "fetch_paper", side_effect=fake_fetch
                    ),
                    contextlib.redirect_stdout(stdout),
                    contextlib.redirect_stderr(stderr),
                ):
                    exit_code = paper_fetch_cli.main()
            finally:
                sys.argv = original_argv

            self.assertEqual(exit_code, 0)
            self.assertTrue(
                all(
                    json.loads(line)["contract"] == "paper-fetch/receipt"
                    for line in stdout.getvalue().splitlines()
                )
            )
            self.assertEqual(stderr.getvalue(), "")
            self.assertEqual(captured["context"].artifact_mode, "none")
            self.assertEqual(captured["context"].download_dir, output_dir)
            self.assertTrue(
                (output_dir / "Example_et_al_2026_Example_Article.md").exists()
            )

    def test_main_markdown_assets_respects_explicit_asset_profile(self) -> None:
        article = sample_article()

        for asset_profile in ("none", "body", "all"):
            with (
                self.subTest(asset_profile=asset_profile),
                tempfile.TemporaryDirectory() as tmpdir,
            ):
                captured: dict[str, object] = {}

                def fake_fetch(*args, captured=captured, **kwargs):
                    captured.update(kwargs)
                    return build_envelope(article)

                stdout = io.StringIO()
                stderr = io.StringIO()
                original_argv = sys.argv
                sys.argv = [
                    "paper_fetch.py",
                    "fetch",
                    "--query",
                    "10.1016/test",
                    "--output-dir",
                    str(Path(tmpdir) / "downloads"),
                    "--asset-profile",
                    asset_profile,
                ]
                try:
                    with (
                        mock.patch.object(
                            fetch_runner, "build_runtime_env", return_value={}
                        ),
                        mock.patch.object(
                            fetch_runner, "fetch_paper", side_effect=fake_fetch
                        ),
                        contextlib.redirect_stdout(stdout),
                        contextlib.redirect_stderr(stderr),
                    ):
                        exit_code = paper_fetch_cli.main()
                finally:
                    sys.argv = original_argv

                # The mock has no verified attachment inventory for strict all.
                self.assertEqual(exit_code, int(asset_profile == "all"))
                self.assertEqual(stderr.getvalue(), "")
                self.assertEqual(captured["render"].asset_profile, asset_profile)
                self.assertEqual(captured["strategy"].asset_profile, asset_profile)
                self.assertEqual(
                    captured["context"].artifact_mode,
                    "none" if asset_profile == "none" else "markdown-assets",
                )

    def test_read_query_file_ignores_blank_lines_and_comments(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            query_file = Path(tmpdir) / "queries.txt"
            query_file.write_text(
                "\n".join(
                    [
                        "",
                        "  # comment",
                        "  10.1000/a  ",
                        "Example paper title",
                        "",
                        "# another comment",
                        "https://example.test/paper",
                    ]
                ),
                encoding="utf-8",
            )

            self.assertEqual(
                parser.read_query_file(query_file),
                ["10.1000/a", "Example paper title", "https://example.test/paper"],
            )

    def test_main_rejects_query_and_query_file_together(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            query_file = Path(tmpdir) / "queries.txt"
            query_file.write_text("10.1000/a\n", encoding="utf-8")
            stdout = io.StringIO()
            stderr = io.StringIO()

            with (
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
                self.assertRaises(SystemExit) as raised,
            ):
                paper_fetch_cli.main(
                    [
                        "fetch",
                        "--query",
                        "10.1000/a",
                        "--query-file",
                        str(query_file),
                    ]
                )

            self.assertEqual(raised.exception.code, 2)
            self.assertTrue(
                all(
                    json.loads(line)["contract"] == "paper-fetch/receipt"
                    for line in stdout.getvalue().splitlines()
                )
            )
            self.assertIn("not allowed with argument", stderr.getvalue())

    def test_main_rejects_empty_query_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            query_file = Path(tmpdir) / "queries.txt"
            query_file.write_text("\n# comment\n  \n", encoding="utf-8")
            stdout = io.StringIO()
            stderr = io.StringIO()

            with (
                mock.patch.object(fetch_runner, "build_runtime_env", return_value={}),
                mock.patch.object(
                    fetch_runner,
                    "resolve_cli_download_dir",
                    return_value=Path(tmpdir) / "downloads",
                ),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
                self.assertRaises(SystemExit) as raised,
            ):
                paper_fetch_cli.main(["fetch", "--query-file", str(query_file)])

            self.assertEqual(raised.exception.code, 2)
            self.assertTrue(
                all(
                    json.loads(line)["contract"] == "paper-fetch/receipt"
                    for line in stdout.getvalue().splitlines()
                )
            )
            self.assertIn("query file did not contain any queries", stderr.getvalue())

    def test_main_batch_writes_markdown_files_and_results_jsonl(self) -> None:
        captured: list[dict[str, object]] = []
        resolved_queries: list[str] = []

        def fake_fetch(query, *args, **kwargs):
            del args
            captured.append(kwargs)
            article = sample_article()
            article.doi = query
            article.metadata.title = f"Article {query}"
            return build_fetch_envelope(
                article, modes=kwargs["modes"], render=kwargs["render"]
            )

        def fake_resolve(query, *, context=None):
            del context
            resolved_queries.append(query)
            return ResolvedQuery(
                query=query,
                query_kind="doi",
                doi=query,
                landing_url="https://example.test/article",
                provider_hint="crossref",
                confidence=1.0,
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "downloads"
            query_file = Path(tmpdir) / "queries.txt"
            query_file.write_text(
                "\n# ignored\n10.1000/a\n\n10.1000/b\n", encoding="utf-8"
            )
            stdout = io.StringIO()
            stderr = io.StringIO()
            self.assertFalse(output_dir.exists())

            with (
                mock.patch.object(fetch_runner, "build_runtime_env", return_value={}),
                mock.patch.object(fetch_runner, "fetch_paper", side_effect=fake_fetch),
                mock.patch.object(
                    resolution, "resolve_paper", side_effect=fake_resolve
                ),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                exit_code = paper_fetch_cli.main(
                    [
                        "fetch",
                        "--query-file",
                        str(query_file),
                        "--output-dir",
                        str(output_dir),
                    ]
                )

            self.assertEqual(exit_code, 0)
            self.assertTrue(
                all(
                    json.loads(line)["contract"] == "paper-fetch/receipt"
                    for line in stdout.getvalue().splitlines()
                )
            )
            self.assertEqual(stderr.getvalue(), "")
            self.assertTrue(output_dir.is_dir())
            self.assertEqual(len(captured), 2)
            self.assertEqual(resolved_queries, ["10.1000/a", "10.1000/b"])
            self.assertTrue(
                (output_dir / "Example_et_al_2026_Article_10.1000_a.md").exists()
            )
            self.assertTrue(
                (output_dir / "Example_et_al_2026_Article_10.1000_b.md").exists()
            )
            self.assertNotIn("# Example Article", stdout.getvalue())
            self.assertTrue(
                all(item["modes"] == {"article", "markdown"} for item in captured)
            )
            self.assertTrue(
                all(item["render"].asset_profile == "none" for item in captured)
            )
            self.assertTrue(
                all(item["context"].artifact_mode == "none" for item in captured)
            )
            self.assertTrue(
                all(item["context"].download_dir == output_dir for item in captured)
            )
            self.assertIs(
                captured[0]["context"].transport, captured[1]["context"].transport
            )

            result_lines = [
                json.loads(line)
                for line in next(output_dir.glob("batch-results.*.jsonl"))
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertEqual(
                [item["record_status"] for item in result_lines],
                ["completed", "completed"],
            )
            self.assertEqual([item["index"] for item in result_lines], [1, 2])
            self.assertTrue(
                all(
                    [artifact["kind"] for artifact in item["output_artifacts"]]
                    == [
                        "primary_markdown",
                        "reading_markdown",
                        "section_index",
                        "object_index",
                        "diagnostic",
                    ]
                    for item in result_lines
                )
            )

    def test_main_batch_disambiguates_metadata_poor_url_outputs(self) -> None:
        queries = [
            "https://example.test/preprints/first",
            "https://example.test/preprints/second",
        ]

        def fake_fetch(query, *args, **kwargs):
            del query, args
            article = ArticleModel(
                doi=None,
                source="crossref",
                metadata=Metadata(),
            )
            return build_fetch_envelope(
                article, modes=kwargs["modes"], render=kwargs["render"]
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "downloads"
            query_file = Path(tmpdir) / "queries.txt"
            query_file.write_text("\n".join(queries), encoding="utf-8")
            stdout = io.StringIO()
            stderr = io.StringIO()

            with (
                mock.patch.object(
                    resolution,
                    "resolve_paper",
                    return_value=ResolvedQuery(query="url", query_kind="url"),
                ),
                mock.patch.object(fetch_runner, "build_runtime_env", return_value={}),
                mock.patch.object(fetch_runner, "fetch_paper", side_effect=fake_fetch),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                exit_code = paper_fetch_cli.main(
                    [
                        "fetch",
                        "--query-file",
                        str(query_file),
                        "--format",
                        "both",
                        "--output-dir",
                        str(output_dir),
                        "--artifact-mode",
                        "none",
                        "--asset-profile",
                        "none",
                        "--batch-concurrency",
                        "2",
                    ]
                )

            self.assertEqual(exit_code, 1)
            self.assertTrue(
                all(
                    json.loads(line)["contract"] == "paper-fetch/receipt"
                    for line in stdout.getvalue().splitlines()
                )
            )
            self.assertEqual(stderr.getvalue(), "")
            expected_names = {
                "unknown_unknown_article_74e87976ecc179f5.both.json",
                "unknown_unknown_article_0dfd199975f49eeb.both.json",
            }
            self.assertEqual(
                {path.name for path in output_dir.glob("*.both.json")},
                expected_names,
            )
            result_lines = [
                json.loads(line)
                for line in next(output_dir.glob("batch-results.*.jsonl"))
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertEqual(
                [item["record_status"] for item in result_lines],
                ["completed", "completed"],
            )
            self.assertEqual(
                {
                    Path(item["output_artifacts"][0]["path"]).name
                    for item in result_lines
                },
                expected_names,
            )

    def test_formatted_output_filename_extracts_year_from_english_date(self) -> None:
        article = sample_article("10.5194/hess-24-4923-2020")
        article.metadata = Metadata(
            title=(
                "Imprints of evaporative conditions and vegetation type "
                "in diurnal temperature variations"
            ),
            authors=["Annu Panwar", "Maik Renner", "Axel Kleidon"],
            publication_dates=[
                {"kind": "unspecified", "value": "20 October 2020", "source": "test"}
            ],
        )

        self.assertEqual(
            delivery_io._formatted_output_filename(
                build_envelope(article), output_format="markdown"
            ),
            "Panwar_et_al_2020_Imprints_of_evaporative_conditions_and_vegetation_"
            "type_in_diurnal_temperature_variations.md",
        )
        self.assertEqual(
            article.metadata.publication_dates[0]["value"], "20 October 2020"
        )

    def test_formatted_output_filename_prefers_fallback_query_doi(self) -> None:
        envelope = build_envelope(
            ArticleModel(
                doi=None,
                source="crossref",
                metadata=Metadata(),
            )
        )

        self.assertEqual(
            delivery_io._formatted_output_filename(
                envelope,
                output_format="both",
                fallback_query="https://doi.org/10.1000/example",
            ),
            "unknown_unknown_10.1000_example.both.json",
        )

    def test_main_batch_continues_after_failure_and_returns_status_exit_code(
        self,
    ) -> None:
        calls: list[str] = []
        resolved_queries: list[str] = []

        def fake_fetch(query, *args, **kwargs):
            del args, kwargs
            calls.append(query)
            if query == "10.1000/b":
                raise ProviderFailure(
                    "no_access", "Forbidden", warnings=["license required"]
                )
            article = sample_article()
            article.doi = query
            article.metadata.title = f"Article {query}"
            return build_envelope(article)

        def fake_resolve(query, *, context=None):
            del context
            resolved_queries.append(query)
            return ResolvedQuery(
                query=query,
                query_kind="doi",
                doi=query,
                landing_url="https://example.test/article",
                provider_hint="crossref",
                confidence=1.0,
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "papers"
            query_file = Path(tmpdir) / "queries.txt"
            results_path = Path(tmpdir) / "summary" / "results.jsonl"
            query_file.write_text("10.1000/a\n10.1000/b\n10.1000/c\n", encoding="utf-8")
            stdout = io.StringIO()
            stderr = io.StringIO()

            with (
                mock.patch.object(fetch_runner, "build_runtime_env", return_value={}),
                mock.patch.object(fetch_runner, "fetch_paper", side_effect=fake_fetch),
                mock.patch.object(
                    resolution, "resolve_paper", side_effect=fake_resolve
                ),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                exit_code = paper_fetch_cli.main(
                    [
                        "fetch",
                        "--query-file",
                        str(query_file),
                        "--output-dir",
                        str(output_dir),
                        "--batch-results",
                        str(results_path),
                    ]
                )

            self.assertEqual(exit_code, 1)
            self.assertEqual(calls, ["10.1000/a", "10.1000/b", "10.1000/c"])
            self.assertEqual(
                resolved_queries,
                ["10.1000/a", "10.1000/b", "10.1000/c"],
            )
            self.assertTrue(
                all(
                    json.loads(line)["contract"] == "paper-fetch/receipt"
                    for line in stdout.getvalue().splitlines()
                )
            )
            self.assertEqual(stderr.getvalue(), "")
            self.assertTrue(
                (output_dir / "Example_et_al_2026_Article_10.1000_a.md").exists()
            )
            self.assertFalse(
                (output_dir / "Example_et_al_2026_Article_10.1000_b.md").exists()
            )
            self.assertTrue(
                (output_dir / "Example_et_al_2026_Article_10.1000_c.md").exists()
            )

            result_lines = [
                json.loads(line)
                for line in results_path.read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(
                [item["record_status"] for item in result_lines],
                ["completed", "failed", "completed"],
            )
            self.assertEqual(result_lines[1]["error"]["status"], "no_access")
            self.assertEqual(result_lines[1]["warnings"], ["license required"])
            self.assertEqual(result_lines[1]["error"]["reason"], "Forbidden")
            self.assertEqual(result_lines[2]["index"], 3)

    def test_failed_batch_manifest_retains_page_diagnostic_artifacts(self) -> None:
        def fake_fetch(query, *args, **kwargs):
            del query, args
            context = kwargs["context"]
            diagnostic_dir = (
                context.download_dir
                / "diagnostics"
                / "springer"
                / "10.1000_failure"
                / "html-1"
            )
            diagnostic_dir.mkdir(parents=True, exist_ok=True)
            diagnostic_path = diagnostic_dir / "diagnostic.json"
            page_path = diagnostic_dir / "page-sanitized.html"
            diagnostic_path.write_text('{"schema_version": 1}', encoding="utf-8")
            page_path.write_text("<html><body>Preview</body></html>", encoding="utf-8")
            context.diagnostic_artifacts.extend(
                [
                    {
                        "path": str(diagnostic_path),
                        "kind": "diagnostic",
                        "route": "html",
                        "failure_code": "publisher_paywall",
                    },
                    {
                        "path": str(page_path),
                        "kind": "diagnostic",
                        "route": "html",
                        "failure_code": "publisher_paywall",
                    },
                ]
            )
            raise ProviderFailure("no_result", "Springer HTML preview only.")

        def fake_resolve(query, *, context=None):
            del context
            return ResolvedQuery(
                query=query,
                query_kind="doi",
                doi=query,
                landing_url="https://example.test/article",
                provider_hint="springer",
                confidence=1.0,
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "papers"
            query_file = Path(tmpdir) / "queries.txt"
            query_file.write_text("10.1000/failure\n", encoding="utf-8")

            with (
                mock.patch.object(
                    fetch_runner,
                    "build_runtime_env",
                    return_value={},
                ),
                mock.patch.object(
                    fetch_runner,
                    "fetch_paper",
                    side_effect=fake_fetch,
                ),
                mock.patch.object(
                    resolution,
                    "resolve_paper",
                    side_effect=fake_resolve,
                ),
            ):
                exit_code = paper_fetch_cli.main(
                    [
                        "fetch",
                        "--query-file",
                        str(query_file),
                        "--output-dir",
                        str(output_dir),
                        "--artifact-mode",
                        "all",
                    ]
                )

            record = json.loads(
                next(output_dir.glob("batch-results.*.jsonl")).read_text(
                    encoding="utf-8"
                )
            )

        self.assertEqual(exit_code, 1)
        self.assertEqual(record["record_status"], "failed")
        diagnostic_artifacts = [
            artifact
            for artifact in record["output_artifacts"]
            if artifact["kind"] == "diagnostic"
        ]
        self.assertEqual(len(diagnostic_artifacts), 3)
        self.assertTrue(
            all(
                artifact["verification_status"] == "verified"
                and artifact["size"] > 0
                and artifact["sha256"]
                for artifact in diagnostic_artifacts
            )
        )

    def test_parse_max_tokens_accepts_full_text_and_integers(self) -> None:
        self.assertEqual(parser.parse_max_tokens("full_text"), "full_text")
        self.assertEqual(parser.parse_max_tokens("16000"), 16000)
        command = parser.parse_cli_command(
            ["fetch", "10.1000/test", "--max-tokens", "16000"]
        )
        self.assertEqual(command.options.include_refs, "all")

    def test_compute_modes_covers_stdout_file_both_and_save_markdown(self) -> None:
        self.assertEqual(
            contracts.compute_output_modes(
                contracts.FetchOutputPlan(
                    output_format="markdown",
                    output="-",
                    output_is_explicit=True,
                    save_markdown_to_disk=False,
                )
            ),
            {"markdown"},
        )
        self.assertEqual(
            contracts.compute_output_modes(
                contracts.FetchOutputPlan(
                    output_format="markdown",
                    output="/tmp/out.md",
                    output_is_explicit=True,
                    save_markdown_to_disk=False,
                )
            ),
            {"article", "markdown"},
        )
        self.assertEqual(
            contracts.compute_output_modes(
                contracts.FetchOutputPlan(
                    output_format="markdown",
                    output="-",
                    save_markdown_to_disk=False,
                )
            ),
            {"article", "markdown"},
        )
        self.assertEqual(
            contracts.compute_output_modes(
                contracts.FetchOutputPlan(
                    output_format="both",
                    output="-",
                    output_is_explicit=True,
                    save_markdown_to_disk=False,
                )
            ),
            {"article", "markdown"},
        )
        self.assertEqual(
            contracts.compute_output_modes(
                contracts.FetchOutputPlan(
                    output_format="json",
                    output="-",
                    output_is_explicit=True,
                    save_markdown_to_disk=True,
                )
            ),
            {"article", "markdown"},
        )

    def test_main_reports_ambiguous_errors_as_json(self) -> None:
        original_fetch = fetch_runner.fetch_paper
        try:
            fetch_runner.fetch_paper = lambda *args, **kwargs: (_ for _ in ()).throw(
                PaperFetchFailure(
                    "ambiguous",
                    "Need user confirmation.",
                    candidates=[{"doi": "10.1000/a", "title": "Candidate A"}],
                )
            )
            stdout = io.StringIO()
            stderr = io.StringIO()
            original_argv = sys.argv
            sys.argv = ["paper_fetch.py", "fetch", "--query", "ambiguous title"]
            try:
                with (
                    mock.patch.object(
                        resolution,
                        "resolve_paper",
                        side_effect=fetch_runner.fetch_paper,
                    ),
                    contextlib.redirect_stdout(stdout),
                    contextlib.redirect_stderr(stderr),
                ):
                    exit_code = paper_fetch_cli.main()
            finally:
                sys.argv = original_argv

            self.assertEqual(exit_code, 1)
            self.assertTrue(
                all(
                    json.loads(line)["contract"] == "paper-fetch/receipt"
                    for line in stdout.getvalue().splitlines()
                )
            )
            payload = json.loads(stderr.getvalue())
            self.assertEqual(payload["status"], "ambiguous")
            self.assertEqual(payload["candidates"][0]["doi"], "10.1000/a")
        finally:
            fetch_runner.fetch_paper = original_fetch

    def test_main_reports_provider_failure_status_and_exit_code(self) -> None:
        original_fetch = fetch_runner.fetch_paper
        try:
            for code, _expected_exit_code in (
                ("no_access", 3),
                ("rate_limited", 4),
                ("error", 1),
            ):
                stdout = io.StringIO()
                stderr = io.StringIO()
                fetch_runner.fetch_paper = lambda *args, _code=code, **kwargs: (
                    _ for _ in ()
                ).throw(ProviderFailure(_code, f"{_code} failure"))
                original_argv = sys.argv
                sys.argv = ["paper_fetch.py", "fetch", "--query", "10.1016/test"]
                try:
                    with (
                        contextlib.redirect_stdout(stdout),
                        contextlib.redirect_stderr(stderr),
                    ):
                        exit_code = paper_fetch_cli.main()
                finally:
                    sys.argv = original_argv

                self.assertEqual(exit_code, 1)
                payload = json.loads(stderr.getvalue())
                self.assertEqual(payload["status"], code)
                self.assertIn("failure", payload["reason"])
        finally:
            fetch_runner.fetch_paper = original_fetch


def test_cli_read_and_archive_presets_preserve_explicit_output_and_asset_options(
    monkeypatch, tmp_path, capsys
):
    seen = []

    def fetch(*args, **kwargs):
        seen.append(kwargs)
        return build_envelope(sample_article())

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    root = tmp_path / "reading"
    assert (
        paper_fetch_cli.main(
            [
                "fetch",
                "--preset",
                "temporary_read",
                "--query",
                "10.1016/test",
                "--output-dir",
                str(root),
                "--output",
                "-",
                "--progress",
                "text",
            ]
        )
        == 0
    )
    output = capsys.readouterr()
    assert "# Example Article" in output.out
    assert "acceptance=degraded scope=fulltext" in output.err
    assert list(root.rglob("*.md"))
    assert seen[-1]["render"].include_refs == "all"
    assert seen[-1]["strategy"].asset_profile == "none"
    archive = tmp_path / "archive"
    assert (
        paper_fetch_cli.main(
            [
                "fetch",
                "--preset",
                "archive",
                "--query",
                "10.1016/test",
                "--output-dir",
                str(archive),
                "--progress",
                "text",
            ]
        )
        == 0
    )
    output = capsys.readouterr()
    paths = list(archive.glob("*.md"))
    receipt = json.loads(output.out)
    assert len(paths) == 1 and str(paths[0]) in receipt["output_paths"]
    assert receipt["contract"] == "paper-fetch/receipt"
    assert f"receipts={Path(receipt['manifest_path']).parents[1]}" in output.err
    explicit = tmp_path / "chosen.json"
    assert (
        paper_fetch_cli.main(
            [
                "fetch",
                "--preset=archive",
                "--query",
                "10.1016/test",
                "--output-dir",
                str(archive),
                "--format=json",
                "--output",
                str(explicit),
                "--asset-profile=body",
                "--include-refs=none",
                "--max-tokens=100",
                "--overwrite",
            ]
        )
        == 0
    )
    assert json.loads(explicit.read_text())["doi"] == "10.1016/test"
    assert seen[-1]["strategy"].asset_profile == "body"
    assert seen[-1]["render"].include_refs == "none"
    assert seen[-1]["render"].max_tokens == 100


@pytest.mark.parametrize(
    ("name", "default"), [("fetch", 1), ("resolve", 4), ("check", 4)]
)
def test_batch_concurrency_default_and_maximum(name, default, tmp_path):
    query_file = tmp_path / "queries.txt"
    query_file.write_text("10.1000/a\n", encoding="utf-8")
    argv = [name, "--query-file", str(query_file)]
    for flags, expected in [([], default), (["--batch-concurrency", "16"], 16)]:
        command = parser.parse_cli_command([*argv, *flags])
        assert isinstance(
            command, (commands.BatchFetchCommand, commands.ResolutionCommand)
        )
        assert command.batch_concurrency == expected


@pytest.mark.parametrize("name", ["fetch", "resolve", "check"])
@pytest.mark.parametrize("value", ["0", "17"])
def test_main_rejects_batch_concurrency_out_of_range(name, value, capsys):
    with pytest.raises(SystemExit) as raised:
        paper_fetch_cli.main(
            [name, "--query", "10.1000/a", "--batch-concurrency", value]
        )

    assert raised.value.code == 2
    output = capsys.readouterr()
    assert all(
        json.loads(line)["contract"] == "paper-fetch/receipt"
        for line in output.out.splitlines()
    )
    assert "batch-concurrency must be an integer from 1 to 16" in output.err


def test_cli_material_archive_and_explicit_overrides():
    for flags, expected in [
        ([], ("all", "markdown-assets")),
        (["--artifact-mode=none"], ("all", "none")),
        (["--asset-profile=none"], ("none", "markdown-assets")),
    ]:
        raw = [
            "fetch",
            "--preset=archive",
            "--query=x",
            "--target=supplementary",
            *flags,
        ]
        command = parser.parse_cli_command(raw)
        assert isinstance(command, commands.SingleFetchCommand)
        assert (
            command.options.asset_profile,
            command.options.artifact_mode,
        ) == expected


def test_doctor_catalog_is_shared_and_suggests_only_unique_provider_ids(capsys):
    from paper_fetch.catalog_payload import provider_catalog_payload

    assert paper_fetch_cli.main(["doctor", "--catalog", "--json"]) == 0
    catalog = json.loads(capsys.readouterr().out)
    assert catalog == provider_catalog_payload()
    caps = {
        (provider["provider"], route["name"]): route["execution_policy"]["concurrency"]
        for provider in catalog["providers"]
        for route in provider["routes"]
        if route["kind"] == "assets"
    }
    assert caps["elsevier", "object_assets"] == 4
    assert caps["elsevier", "assets"] == 4
    assert caps["springer", "assets"] == caps["science", "assets"] == 4
    with unittest.TestCase().assertRaises(SystemExit):
        paper_fetch_cli.main(["doctor", "--provider", "nature"])
    assert "springer" in capsys.readouterr().err


@pytest.mark.parametrize(
    "doi", ["10.5194/gmd-15-1875-2022", "10.1002/(SICI)1234<1:ABC>3.0.CO;2-X"]
)
def test_fetch_single_doi_shorthand(doi):
    options = ["--output-dir", "papers", "--asset-profile", "body"]
    standard = parser.parse_cli_command(["fetch", "--query", doi, *options])
    assert parser.parse_cli_command(["fetch", doi, *options]) == standard
    assert parser.parse_cli_command(["fetch", *options, doi]) == standard


@pytest.mark.parametrize(
    ("args", "hint"),
    [
        ([], "paper-fetch fetch"),
        (["10.1000/a"], "paper-fetch fetch"),
        (["--query", "10.1000/a"], "paper-fetch fetch"),
        (["fetch", "https://doi.org/10.1000/a"], "--query"),
        (["fetch", "a paper title"], "--query"),
        (["fetch", "10.1000/a", "--query", "other"], "not allowed"),
        (["fetch", "--query-file", "missing", "10.1000/a"], "not allowed"),
        (["fetch", "10.1000/a", "--progress", "none", "10.1000/b"], "--query-file"),
        (["fetch", "--query-file", "file1", "--query-file", "file2"], "--query-file"),
        (["fetch", "--query", "a", "--query", "b"], "--query-file"),
    ],
)
def test_invalid_fetch_queries_stop_before_dispatch(args, hint, monkeypatch, capsys):
    monkeypatch.setattr(
        paper_fetch_cli, "dispatch_command", lambda cmd: pytest.fail("dispatched")
    )
    with pytest.raises(SystemExit) as error:
        paper_fetch_cli.main(args)
    output = capsys.readouterr()
    assert error.value.code == 2 and hint in output.err and not output.out


@pytest.mark.parametrize("command", [[], ["fetch"]])
def test_fetch_examples_are_visible_early(command, capsys):
    with pytest.raises(SystemExit) as error:
        paper_fetch_cli.main([*command, "--help"])
    assert error.value.code == 0
    lines = capsys.readouterr().out.splitlines()[:30]
    assert "  paper-fetch fetch 10.5194/gmd-15-1875-2022 --output-dir ./papers" in lines
    assert "  paper-fetch fetch --query-file dois.txt --output-dir ./papers" in lines

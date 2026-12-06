"""AMS authentication requirements at acquisition and CLI boundaries."""

import hashlib
import json
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from paper_fetch import (
    auth,
    browser_preflight,
    browser_runtime_policy,
    cli,
    targeted_assets,
)
from paper_fetch.cli import commands, fetch_runner
from paper_fetch.config import BROWSER_PROFILE_DIR_ENV_VAR
from paper_fetch.delivery.fetch_cache import FetchCache
from paper_fetch.failure import FailureDiagnostics
from paper_fetch.http import RequestCancelledError
from paper_fetch.models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from paper_fetch.providers._pdf_common import PdfFetchFailure
from paper_fetch.providers.ams import AmsClient
from paper_fetch.providers.base import (
    ProviderContent,
    ProviderFailure,
    RawFulltextPayload,
)
from paper_fetch.providers.browser_runtime.profile import (
    METADATA_FILENAME,
    trusted_profile_digest,
)
from paper_fetch.providers.browser_workflow.profile import (
    BrowserWorkflowBootstrapResult,
)
from paper_fetch.quality.access_boundary import CONFIRMED_PAYWALL
from paper_fetch.resolve.query import ResolvedQuery
from paper_fetch.runtime import RuntimeContext
from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance
from paper_fetch.workflow.fulltext import (
    _ProviderAttemptOutputs,
    _try_official_provider,
)
from paper_fetch.workflow.types import FetchStrategy, PaperFetchFailure
from tests.support.fetch_fixtures import sample_envelope
from tests.support.publisher_profiles import write_verified_ams_profile

DOI = "10.1175/jcli-d-23-0738.1"
URL = auth.AUTH_TARGETS["ams"].url


@pytest.fixture
def environment(tmp_path):
    return {BROWSER_PROFILE_DIR_ENV_VAR: str(tmp_path / "profile")}


@pytest.mark.parametrize(
    "state", ["missing", "cookies", "ordinary", "wrong_owner", "no_reopen", "verified"]
)
def test_requires_auth_marker_and_native_summary(environment, state):
    path = auth.ams_profile_path(environment)
    if state != "missing":
        path.mkdir(parents=True)
        (path / "cookies.sqlite").write_bytes(b"cookies")
    if state not in {"missing", "cookies"}:
        write_verified_ams_profile(path)
        file = path / METADATA_FILENAME
        data = json.loads(file.read_text())
        if state == "ordinary":
            data.pop("auth")
        elif state == "wrong_owner":
            data["provider"] = "wiley"
        elif state == "no_reopen":
            data["auth"]["native_profile_verified"] = False
        file.write_text(json.dumps(data))
    assert auth.has_verified_ams_profile(environment) == (state == "verified")
    # The current and original auth digests deliberately differ in this fixture.
    if state != "verified":
        with pytest.raises(ProviderFailure) as error:
            auth.require_ams_auth(environment, provider="ams")
        assert error.value.code == "auth_required"
    else:
        auth.require_ams_auth(environment, provider="ams")


def test_legacy_byparr_record_and_preflight_use_the_same_ams_profile(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        browser_runtime_policy, "sys", SimpleNamespace(platform="linux")
    )
    monkeypatch.setattr(
        browser_runtime_policy, "platform", SimpleNamespace(machine=lambda: "x86_64")
    )
    monkeypatch.setattr(auth, "ensure_runtime_ready", Mock())
    env = {"XDG_DATA_HOME": str(tmp_path)}
    profile = tmp_path / "paper-fetch" / "publisher-browser-profiles" / "ams"
    assert auth.ams_profile_path(env) == profile
    write_verified_ams_profile(profile)
    cookies = profile / "cookies.sqlite"
    cookies.write_bytes(b"native profile state")
    stat = cookies.stat()
    file = profile / METADATA_FILENAME
    old_record = json.loads(file.read_text())
    old_record.pop("backend")
    old_record["native_stamp"] = hashlib.sha256(
        json.dumps([("cookies.sqlite", stat.st_size, stat.st_mtime_ns)]).encode()
    ).hexdigest()
    file.write_text(json.dumps(old_record))
    auth.require_ams_auth(env, provider="ams")
    assert trusted_profile_digest(profile, "ams") == old_record["state_sha256"]

    path = {"value": None}
    preflight = browser_preflight._preflight_deps(env, storage_path=path)
    config = preflight.load_runtime_config(env, provider="ams", doi=DOI)
    assert config.backend == "byparr"
    assert path["value"] == auth.ams_profile_path(env)

    cookies.write_bytes(b"changed native profile")
    assert not auth.has_verified_ams_profile(env)
    assert trusted_profile_digest(profile, "ams") is None


def test_missing_byparr_dependency_precedes_ams_auth(environment, monkeypatch):
    from paper_fetch.providers.browser_runtime.backends import byparr

    monkeypatch.setattr(
        browser_runtime_policy, "sys", SimpleNamespace(platform="linux")
    )
    monkeypatch.setattr(
        browser_runtime_policy, "platform", SimpleNamespace(machine=lambda: "x86_64")
    )
    monkeypatch.setattr(byparr, "package_versions", lambda **kwargs: {})
    with pytest.raises(ProviderFailure) as caught:
        auth.require_ams_auth(environment, provider="ams")
    assert caught.value.code == "not_configured"
    with RuntimeContext(env=environment) as runtime:
        with pytest.raises(PaperFetchFailure) as receipt:
            _try_official_provider(
                doi=DOI,
                metadata={"doi": DOI},
                provider_name="ams",
                strategy=FetchStrategy(allow_metadata_only_fallback=True),
                artifact_store=runtime.artifact_store,
                context=runtime,
                clients={"ams": AmsClient(Mock(), environment)},
                outputs=_ProviderAttemptOutputs(),
            )
    assert receipt.value.status == "not_configured"


@pytest.mark.parametrize(
    "entry", ["supplementary", "image_discovery", "image_download"]
)
def test_python_network_entries_stop_before_transport(environment, entry):
    transport = Mock()
    client = AmsClient(transport, environment)
    state = targeted_assets.AssetContext(DOI, "ams", URL)
    with RuntimeContext(env=environment, transport=transport) as runtime:
        with pytest.raises(ProviderFailure) as error:
            if entry == "supplementary":
                client.fetch_supplementary(DOI, {"doi": DOI}, None, context=runtime)
            elif entry == "image_discovery":
                targeted_assets._load_source(state, runtime)
            else:
                targeted_assets._download_selected(state, [], Path("unused"), runtime)
        assert error.value.code == "auth_required"
        assert error.value.diagnostics.stage == "auth_preflight"
    assert transport.mock_calls == []


@pytest.mark.parametrize(
    ("html_reason", "pdf_reason", "auth_reason", "landing_url"),
    [
        ("cloudflare_challenge", "non_pdf_body", "cloudflare_challenge", URL),
        ("aws_waf_challenge", "non_pdf_body", "aws_waf_challenge", URL),
        ("publisher_access_denied", "non_pdf_body", "publisher_access_denied", URL),
        ("publisher_paywall", "non_pdf_body", "publisher_paywall", URL),
        ("abstract_only", "cloudflare_challenge", "cloudflare_challenge", URL),
        ("browser_navigation_timeout", "non_pdf_body", None, URL),
        (
            "publisher_access_denied",
            "non_pdf_body",
            "publisher_access_denied",
            URL.replace("/view/", "/downloadpdf/"),
        ),
    ],
)
def test_fulltext_failure_requires_auth_only_for_site_blocks(
    environment, tmp_path, html_reason, pdf_reason, auth_reason, landing_url
):
    client = AmsClient(Mock(), environment)
    bootstrap = Mock(
        return_value=BrowserWorkflowBootstrapResult(
            normalized_doi=DOI,
            runtime=None,
            landing_page_url=landing_url,
            html_candidates=[URL],
            pdf_candidates=[],
            html_failure_reason=html_reason,
        )
    )
    if html_reason == "publisher_paywall":
        bootstrap.side_effect = ProviderFailure(
            "no_access",
            "Subscription required",
            diagnostics=FailureDiagnostics(
                details={CONFIRMED_PAYWALL: {"confirmed": True}}
            ),
        )
    if html_reason == "abstract_only":
        bootstrap.return_value.partial_html_payload = RawFulltextPayload(
            provider="ams",
            content=ProviderContent(
                route_kind="html",
                source_url=URL,
                content_type="text/html",
                body=b"",
                diagnostics={
                    "extraction": {
                        "quality_flags": [QUALITY_FLAG_RETAINED_SOURCE_SECTIONS]
                    }
                },
            ),
        )
    client.deps = replace(
        client.deps,
        bootstrap_browser_workflow=bootstrap,
        fetch_seeded_browser_pdf_payload=Mock(
            side_effect=PdfFetchFailure(pdf_reason, "No PDF received")
        ),
    )
    with RuntimeContext(env=environment, download_dir=tmp_path) as runtime:
        arguments = dict(
            doi=DOI,
            metadata={"doi": DOI, "landing_page_url": landing_url},
            provider_name="ams",
            strategy=FetchStrategy(allow_metadata_only_fallback=True),
            artifact_store=runtime.artifact_store,
            context=runtime,
            clients={"ams": client},
            outputs=_ProviderAttemptOutputs(),
        )
        if auth_reason is None:
            assert _try_official_provider(**arguments) is None
            assert arguments["outputs"].failures[0].code == "no_result"
            return
        with pytest.raises(PaperFetchFailure) as error:
            _try_official_provider(**arguments)
    assert error.value.status == "auth_required"
    assert error.value.doi == DOI
    assert error.value.diagnostics.details["challenge_reason"] == auth_reason
    assert error.value.diagnostics.details["auth_url"] == (
        URL if landing_url == URL else f"https://doi.org/{DOI}"
    )


def test_local_images_need_no_authentication(environment, tmp_path):
    local = tmp_path / "formula.png"
    local.write_bytes(b"existing local asset")
    state = targeted_assets.AssetContext(
        DOI,
        "ams",
        URL,
        assets=[{"asset_id": "formula1", "kind": "formula", "path": str(local)}],
        discovery_complete=True,
    )
    assert not targeted_assets.selected_assets_need_network(state, kind="formula")
    with RuntimeContext(env=environment) as runtime:
        result = targeted_assets.fetch_selected_assets(
            state, kind="formula", runtime=runtime
        )
    assert result["status"] == "ok"
    assert result["results"][0]["path"] == str(local)


@pytest.fixture
def cli_boundary(monkeypatch, environment):
    monkeypatch.setattr(fetch_runner, "build_runtime_env", lambda: environment)
    monkeypatch.setattr(
        fetch_runner,
        "resolve_paper",
        lambda q, **kw: ResolvedQuery(
            query=q,
            query_kind="doi",
            doi=q,
            provider_hint="ams" if q.startswith("10.1175/") else "elsevier",
        ),
    )
    fetch = Mock(side_effect=lambda q, **kw: sample_envelope(modes=kw["modes"], doi=q))
    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    return fetch


def _site_auth_required(doi=DOI):
    return PaperFetchFailure(
        "auth_required",
        "AMS requires authentication; run `paper-fetch auth ams`.",
        doi=doi,
        diagnostics=FailureDiagnostics(
            provider="ams", stage="fulltext", details={"auth_url": URL}
        ),
    )


def test_clean_profile_can_fetch_without_prompt(
    cli_boundary, environment, monkeypatch, capsys, tmp_path
):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    authenticate = Mock()
    monkeypatch.setattr(fetch_runner, "authenticate_provider_profile", authenticate)
    assert not auth.ams_profile_path(environment).exists()
    assert cli.main(["fetch", "--query", DOI, "--output-dir", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)["target_satisfied"]
    authenticate.assert_not_called()
    cli_boundary.assert_called_once()


def test_noninteractive_cli_receipt_reports_auth_required(
    cli_boundary, monkeypatch, capsys, tmp_path
):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    cli_boundary.side_effect = _site_auth_required()
    assert cli.main(["fetch", "--query", DOI, "--output-dir", str(tmp_path)]) == 1
    receipt = json.loads(capsys.readouterr().out)
    assert not receipt["target_satisfied"]
    assert receipt["error"]["status"] == "auth_required"
    assert receipt["error"]["stage"] == "fulltext"
    assert receipt["acceptance"]["fetch"] == "action_required"
    cli_boundary.assert_called_once()


@pytest.mark.parametrize("controlled", [False, True])
def test_control_stdin_never_prompts(environment, monkeypatch, controlled):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: controlled)
    authenticate = Mock()
    monkeypatch.setattr(fetch_runner, "authenticate_provider_profile", authenticate)
    with RuntimeContext(env=environment) as runtime:
        with pytest.raises(PaperFetchFailure, match="paper-fetch auth ams"):
            fetch_runner._ensure_cli_ams_auth(
                commands.FetchExecutionOptions(control_stdin=controlled),
                runtime,
                site_failure=_site_auth_required(),
            )
    authenticate.assert_not_called()


@pytest.mark.parametrize("already_verified", [False, True])
def test_interactive_auth_continues_and_keeps_stdout_json(
    cli_boundary, environment, monkeypatch, capsys, tmp_path, already_verified
):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    profile = auth.ams_profile_path(environment)
    if already_verified:
        write_verified_ams_profile(profile)

    def fetch(query, *, context, modes, **kwargs):
        assert auth.ams_profile_path(context.env) == profile
        if cli_boundary.call_count == 1:
            context.browser_deadline_monotonic = 0
            raise _site_auth_required()
        assert context.browser_deadline_monotonic is None
        assert auth.has_verified_ams_profile(context.env)
        return sample_envelope(modes=modes, doi=query)

    cli_boundary.side_effect = fetch

    def authenticate(**kwargs):
        assert cli_boundary.call_count == 1
        assert kwargs["target_url"] == URL
        assert auth.ams_profile_path(kwargs["env"]) == profile
        write_verified_ams_profile(profile)

    authenticate = Mock(side_effect=authenticate)
    monkeypatch.setattr(fetch_runner, "authenticate_provider_profile", authenticate)
    assert cli.main(["fetch", "--query", DOI, "--output-dir", str(tmp_path)]) == 0
    output = capsys.readouterr()
    assert json.loads(output.out)["target_satisfied"] is True
    assert "requires authentication" in output.err
    authenticate.assert_called_once()
    assert cli_boundary.call_count == 2


def test_still_blocked_after_auth_does_not_prompt_again(
    cli_boundary, environment, monkeypatch, capsys, tmp_path
):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    cli_boundary.side_effect = _site_auth_required()
    authenticate = Mock(
        side_effect=lambda **kw: write_verified_ams_profile(
            auth.ams_profile_path(kw["env"])
        )
    )
    monkeypatch.setattr(fetch_runner, "authenticate_provider_profile", authenticate)
    assert cli.main(["fetch", "--query", DOI, "--output-dir", str(tmp_path)]) == 1
    assert json.loads(capsys.readouterr().out)["error"]["status"] == "auth_required"
    assert cli_boundary.call_count == 2
    authenticate.assert_called_once()


@pytest.mark.parametrize("cancelled", [False, True])
def test_failed_or_cancelled_auth_stops_acquisition(
    cli_boundary, monkeypatch, capsys, tmp_path, cancelled
):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    cli_boundary.side_effect = _site_auth_required()
    failure = (
        RequestCancelledError("Cancelled")
        if cancelled
        else ProviderFailure(
            "auth_replay_failed",
            "Reopen failed",
            diagnostics=FailureDiagnostics(provider="ams", stage="auth_profile_reopen"),
        )
    )
    monkeypatch.setattr(
        fetch_runner, "authenticate_provider_profile", Mock(side_effect=failure)
    )
    assert cli.main(["fetch", "--query", DOI, "--output-dir", str(tmp_path)]) == 1
    receipt = json.loads(capsys.readouterr().out)
    assert not receipt["target_satisfied"]
    assert receipt["error"]["status"] == (
        "aborted" if cancelled else "auth_replay_failed"
    )
    if cancelled:
        assert receipt["error"]["stage"] == "auth_manual_check"
    if not cancelled:
        assert receipt["error"]["stage"] == "auth_profile_reopen"
        assert receipt["error"]["reason"] == "Reopen failed"
    cli_boundary.assert_called_once()


def test_cache_hit_bypasses_resolution_and_auth(
    cli_boundary, monkeypatch, capsys, tmp_path
):
    cached = sample_envelope(modes={"article", "markdown"}, doi=DOI)
    monkeypatch.setattr(FetchCache, "load_fetch_envelope", lambda *a, **kw: cached)
    monkeypatch.setattr(
        fetch_runner,
        "resolve_paper",
        Mock(side_effect=AssertionError("must reuse cache")),
    )
    monkeypatch.setattr(
        fetch_runner,
        "authenticate_provider_profile",
        Mock(side_effect=AssertionError("must reuse cache")),
    )
    assert (
        cli.main(
            ["fetch", "--query", DOI, "--prefer-cache", "--output-dir", str(tmp_path)]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["target_satisfied"]
    cli_boundary.assert_not_called()


def test_batch_cache_hits_need_no_auth(cli_boundary, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(
        FetchCache,
        "load_fetch_envelope",
        lambda self, request, **kw: sample_envelope(
            modes=request.requested_modes(),
            doi=request.query,
        ),
    )
    authenticate = Mock(
        side_effect=AssertionError("cached batch must not authenticate")
    )
    monkeypatch.setattr(fetch_runner, "authenticate_provider_profile", authenticate)
    queries = tmp_path / "queries.txt"
    queries.write_text(f"{DOI}\n10.1175/second\n")
    assert (
        cli.main(
            [
                "fetch",
                "--query-file",
                str(queries),
                "--prefer-cache",
                "--output-dir",
                str(tmp_path / "papers"),
            ]
        )
        == 0
    )
    assert all(
        json.loads(line)["target_satisfied"]
        for line in capsys.readouterr().out.splitlines()
    )
    authenticate.assert_not_called()
    cli_boundary.assert_not_called()


@pytest.mark.parametrize("auth_success", [True, False, "cancel"])
def test_batch_authenticates_once_and_keeps_other_entries(
    cli_boundary, environment, monkeypatch, capsys, tmp_path, auth_success
):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)

    def fetch(query, *, context, modes, **kwargs):
        if query in {DOI, "10.1175/second"} and not auth.has_verified_ams_profile(
            context.env
        ):
            raise _site_auth_required(query)
        return sample_envelope(modes=modes, doi=query)

    cli_boundary.side_effect = fetch

    def authenticate(**kwargs):
        assert [
            call.args[0]
            for call in cli_boundary.call_args_list
            if call.args[0].startswith("10.1175/")
        ] == [DOI]
        if auth_success == "cancel":
            raise auth.AuthCancelledError(
                "Authentication cancelled", provider="ams", stage="auth_manual_check"
            )
        if not auth_success:
            raise ProviderFailure(
                "auth_replay_failed",
                "Reopen failed",
                diagnostics=FailureDiagnostics(
                    provider="ams", stage="auth_profile_reopen"
                ),
            )
        write_verified_ams_profile(auth.ams_profile_path(kwargs["env"]))

    auth_boundary = Mock(side_effect=authenticate)
    monkeypatch.setattr(fetch_runner, "authenticate_provider_profile", auth_boundary)
    queries = tmp_path / "queries.txt"
    queries.write_text(f"{DOI}\n10.1175/second\n10.1175/public\n10.1016/other\n")
    assert cli.main(
        [
            "fetch",
            "--query-file",
            str(queries),
            "--batch-concurrency",
            "3",
            "--output-dir",
            str(tmp_path / "papers"),
        ]
    ) == int(auth_success is not True)
    receipts = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    auth_boundary.assert_called_once()
    assert len(receipts) == 4
    assert cli_boundary.call_count == (5 if auth_success is True else 4)
    assert next(r for r in receipts if r["query"] == "10.1175/public")[
        "target_satisfied"
    ]
    if auth_success is not True:
        failed = [r for r in receipts if r["error"]]
        assert len(failed) == 2
        assert {r["error"]["stage"] for r in failed} == {
            "auth_manual_check" if auth_success == "cancel" else "auth_profile_reopen"
        }


def test_auth_required_maps_to_action_required():
    report = evaluate_fetch_acceptance(
        None, asset_profile="none", failure_code="auth_required"
    )
    assert report.fetch.status == report.overall == "action_required"

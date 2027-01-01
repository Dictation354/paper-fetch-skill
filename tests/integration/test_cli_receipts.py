"""Reading paths survive CLI processes and completed batch items survive cancellation."""

import hashlib
import json
import os
import signal
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from paper_fetch.workflow import resolution
from tests.paths import REPO_ROOT


@pytest.mark.parametrize("state", ["absent", "published", "write_error"])
def test_science_eletters_are_optional_reading_files(
    tmp_path, monkeypatch, capsys, state
):
    from paper_fetch import cli
    from paper_fetch.artifacts import ArtifactStore
    from paper_fetch.cli import fetch_runner
    from paper_fetch.provider_catalog import acquisition_for_provider_route
    from tests.support.fetch_fixtures import sample_envelope

    doi = "10.1126/science.example"
    letters = "# eLetters\n\n## A published comment\n"

    def fetch(*args, **kwargs):
        sample = sample_envelope(modes=set(kwargs["modes"]), doi=doi)
        sample.source = "science"
        sample.acquisition = acquisition_for_provider_route("science", "browser_html")
        if sample.article:
            sample.article.source = sample.source
            sample.article.acquisition = sample.acquisition
        if state != "absent":
            sample.diagnostics["extraction"] = {"eletters_markdown": letters}
        return sample

    monkeypatch.setattr(fetch_runner, "build_runtime_env", lambda: {})
    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    if state == "write_error":
        write = ArtifactStore.write_text_file

        def fail_letters(self, path, *args, **kwargs):
            if path.name == "eletters.md":
                raise OSError("Cannot write eLetters")
            return write(self, path, *args, **kwargs)

        monkeypatch.setattr(ArtifactStore, "write_text_file", fail_letters)

    assert cli.main(["fetch", doi, "--output-dir", str(tmp_path)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["target_satisfied"] and result["acceptance"]["has_fulltext"]
    assert result["acceptance"]["overall"] != "failed"
    path = Path(result["body_path"]).with_name("eletters.md")
    if state == "published":
        assert result["eletters_path"] == str(path) and path.read_text() == letters
        assert cli.main(["lookup", "--doi", doi, "--output-dir", str(tmp_path)]) == 0
        assert json.loads(capsys.readouterr().out)["eletters_path"] == str(path)
    else:
        assert "eletters_path" not in result and not path.exists()
    if state == "write_error":
        data = json.loads(path.with_name("diagnostics.json").read_text())
        assert data["diagnostics"]["eletters_error"] == "Cannot write eLetters"


@pytest.mark.parametrize("has_crossref_record", [False, True])
def test_fetch_receipt_requires_bibliographic_evidence_for_metadata_fallback(
    tmp_path, monkeypatch, capsys, has_crossref_record
):
    from paper_fetch import cli, runtime
    from paper_fetch.cli import fetch_runner
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response

    doi = "10.5194/wcd-2-873-2021"
    crossref = "https://api.crossref.org/works/10.5194%2Fwcd-2-873-2021"
    publisher = "https://wcd.copernicus.org/articles/2/873/2021/"
    responses = {}
    if has_crossref_record:
        responses[crossref] = http_response(
            crossref,
            json.dumps(
                {"message": {"DOI": doi, "title": ["Confirmed title"]}}
            ).encode(),
            "application/json",
        )
    transport = FixtureHtmlTransport(responses)
    monkeypatch.setattr(transport, "close", lambda: None)
    monkeypatch.setattr(
        runtime, "build_http_transport_for_context", lambda *a, **k: transport
    )
    monkeypatch.setattr(fetch_runner, "build_runtime_env", lambda: {})

    assert cli.main(["fetch", "--query", doi, "--output-dir", str(tmp_path)]) == 1
    receipt = json.loads(capsys.readouterr().out)
    manifest = json.loads(Path(receipt["manifest_path"]).read_text())
    assert not receipt["target_satisfied"]
    assert not receipt["acceptance"]["has_fulltext"]
    assert receipt["identity"]["expected_doi"] == doi
    assert {call["url"] for call in transport.calls} >= {
        crossref,
        publisher,
        publisher + "wcd-2-873-2021.xml",
        publisher + "wcd-2-873-2021.pdf",
    }
    if has_crossref_record:
        assert receipt["identity"]["status"] == "resolved"
        assert receipt["identity"]["title"] == "Confirmed title"
        assert receipt["content_kind"] == "metadata_only"
        assert receipt["acquisition"]["provider"] == "crossref"
        assert Path(receipt["body_path"]).is_file()
    else:
        assert receipt["identity"]["status"] == "unavailable"
        assert receipt["doi"] is None and receipt["acquisition"] is None
        assert receipt["body_path"] is None
        assert receipt["error"]["status"] == "no_result"
        code = "bibliographic_identity_unverified"
        assert receipt["error"]["error_category"] == code
        assert code in receipt["failure_codes"]
        assert manifest["acceptance"]["identity"]["codes"] == [code]
        assert any(
            event["component"] == "crossref" and event["http_status"] == 404
            for event in manifest["trace"]
        )
        assert any(
            event["component"] == "copernicus_pdf" for event in manifest["trace"]
        )


def test_arxiv_version_acceptance_and_legacy_lookup(tmp_path, monkeypatch, capsys):
    from paper_fetch import cli
    from paper_fetch.cli import fetch_runner
    from tests.support.fetch_fixtures import sample_envelope

    base = "10.48550/arxiv.2401.00001"
    v1, v2 = f"{base}v1", f"{base}v2"
    monkeypatch.setattr(fetch_runner, "build_runtime_env", lambda: {})
    monkeypatch.setattr(
        fetch_runner,
        "fetch_paper",
        lambda *a, **k: sample_envelope(modes=set(k["modes"]), doi=v1),
    )

    def invoke(mode, query, expected_exit):
        flag = "--query" if mode == "fetch" else "--doi"
        assert (
            cli.main([mode, flag, query, "--output-dir", str(tmp_path)])
            == expected_exit
        )
        return json.loads(capsys.readouterr().out)

    receipt = invoke("fetch", "https://arxiv.org/abs/2401.00001", 0)
    assert receipt["target_satisfied"] and receipt["doi"] == v1
    assert receipt["identity"]["expected_doi"] == base
    mismatch = invoke("fetch", v2, 1)
    assert (
        not mismatch["target_satisfied"]
        and mismatch["identity"]["status"] == "mismatch"
    )
    assert mismatch["acceptance"]["has_fulltext"] and mismatch["doi"] == v1
    manifest_path = Path(receipt["manifest_path"])
    record = json.loads(manifest_path.read_text())
    assert "reused_from_manifest" not in record
    assert invoke("lookup", base, 0)["doi"] == v1
    assert invoke("lookup", v1, 0)["manifest_path"] == receipt["manifest_path"]
    assert invoke("lookup", v2, 1)["status"] == "not_found"
    record["acceptance"]["overall"] = "action_required"
    record["acceptance"]["identity"].update(
        status="mismatch", codes=["identity_mismatch"]
    )
    manifest_path.write_text(json.dumps(record))
    assert invoke("lookup", base, 1)["status"] == "not_found"


def test_single_output_conflict_retains_original_and_new_snapshot(
    tmp_path, monkeypatch, capsys
):
    from paper_fetch import cli
    from paper_fetch.cli import fetch_runner
    from tests.support.fetch_fixtures import sample_envelope

    doi = "10.1000/example"
    primary = tmp_path / "paper.md"
    previous = b"# Existing paper\n"
    primary.write_bytes(previous)
    monkeypatch.setattr(fetch_runner, "build_runtime_env", lambda: {})
    monkeypatch.setattr(
        fetch_runner,
        "fetch_paper",
        lambda *a, **k: sample_envelope(modes=set(k["modes"]), doi=doi),
    )
    args = [
        "fetch",
        "--query",
        doi,
        "--output-dir",
        str(tmp_path),
        "--output",
        str(primary),
    ]
    assert cli.main(args) == 1
    captured = capsys.readouterr()
    receipt = json.loads(captured.out)
    assert (
        receipt["error"]["status"]
        == json.loads(captured.err)["status"]
        == "output_conflict"
    )
    assert not receipt["target_satisfied"] and receipt["acceptance"]["has_fulltext"]
    assert receipt["acceptance"]["output"] == "missing"
    assert (
        hashlib.sha256(primary.read_bytes()).hexdigest()
        == hashlib.sha256(previous).hexdigest()
    )
    body = Path(receipt["body_path"])
    assert "Example body." in body.read_text()
    assert Path(receipt["section_index_path"]).parent == body.parent
    diagnostics = json.loads(Path(receipt["diagnostic_paths"][0]).read_text())
    assert diagnostics["error"]["status"] == "output_conflict"
    manifest = json.loads(Path(receipt["manifest_path"]).read_text())
    assert manifest["record_status"] == "failed"
    assert manifest["acceptance"]["fetch"]["status"] == "ok"
    assert cli.main([*args, "--overwrite"]) == 0
    assert json.loads(capsys.readouterr().out)["target_satisfied"]
    assert primary.read_bytes() == body.read_bytes()


def test_lookup_cli_recovers_verified_receipts_and_requires_section_index(
    tmp_path, monkeypatch, capsys
):
    from dataclasses import replace
    from datetime import datetime

    from paper_fetch import cli
    from paper_fetch.cli import fetch_runner
    from paper_fetch.models.tokens import TRUNCATION_WARNING
    from tests.support.fetch_fixtures import sample_envelope, sample_resolved_query

    doi = "10.1000/example"
    project = tmp_path / "papers"
    envelope = sample_envelope(modes={"article", "markdown"}, doi=doi)
    monkeypatch.setattr(fetch_runner, "fetch_paper", lambda *a, **k: envelope)
    monkeypatch.setattr(
        resolution, "resolve_paper", lambda query, **k: sample_resolved_query(query)
    )
    monkeypatch.setattr(fetch_runner, "build_runtime_env", lambda: {})

    def fetch(directory=project):
        assert (
            cli.main(
                [
                    "fetch",
                    "--query",
                    doi,
                    "--output-dir",
                    str(directory),
                    "--overwrite",
                ]
            )
            == 0
        )
        return json.loads(capsys.readouterr().out)

    def lookup(*directories, query=doi):
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "paper_fetch.cli",
                "lookup",
                "--doi",
                query,
                *(
                    arg
                    for directory in directories or (project,)
                    for arg in ("--output-dir", str(directory))
                ),
            ],
            cwd=tmp_path,
            env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")},
            capture_output=True,
            text=True,
            timeout=10,
        )

    without_sections = fetch()
    no_sections_manifest_path = Path(without_sections["manifest_path"])
    no_sections_manifest = json.loads(no_sections_manifest_path.read_text())
    no_sections_manifest["output_artifacts"] = [
        artifact
        for artifact in no_sections_manifest["output_artifacts"]
        if artifact["kind"] != "section_index"
    ]
    no_sections_manifest_path.write_text(json.dumps(no_sections_manifest))

    previous = fetch()
    current = fetch()
    other_project = tmp_path / "another-project"
    other_project.mkdir()
    other = fetch(other_project)
    wrong_level = lookup(tmp_path, tmp_path)
    assert wrong_level.returncode == 1
    assert (
        json.loads(wrong_level.stdout)["lookup"]["miss_reason"] == "invalid_output_dir"
    )
    assert wrong_level.stderr.count(".paper-fetch-results") == 1
    assert not lookup(tmp_path, project).stderr
    assert json.loads(lookup(project, other_project).stdout) == other

    other_manifest = Path(other["manifest_path"])
    other_record = json.loads(other_manifest.read_text())
    current_record = json.loads(Path(current["manifest_path"]).read_text())
    for field in ("started_at", "completed_at", "acquired_at"):
        other_record[field] = current_record[field]
    other_manifest.write_text(json.dumps(other_record))
    assert json.loads(lookup(other_project, project).stdout) == current
    # Only a newly verified delivery at the same acquisition time may tie.
    with monkeypatch.context() as fixed:
        moment = datetime.fromisoformat(current_record["acquired_at"])
        fixed.setattr(
            fetch_runner,
            "DEFAULT_MANIFEST_BUILDER_DEPENDENCIES",
            replace(
                fetch_runner.DEFAULT_MANIFEST_BUILDER_DEPENDENCIES, clock=lambda: moment
            ),
        )
        other = fetch(other_project)
    assert json.loads(lookup(project, other_project).stdout) == current
    assert json.loads(lookup(other_project, project).stdout) == other
    Path(other["section_index_path"]).write_text("damaged index")
    assert json.loads(lookup(other_project, project).stdout) == current

    missing = fetch()
    Path(missing["body_path"]).unlink()
    envelope.quality.warnings.append(TRUNCATION_WARNING)
    assert fetch()["truncated"] is True

    hit = lookup(query="10.1000/EXAMPLE")
    assert hit.returncode == 0, hit.stderr
    assert json.loads(hit.stdout) == current
    assert len(hit.stdout.splitlines()) == 1 and not hit.stderr

    def pinned(*args):
        return subprocess.run(
            [sys.executable, "-m", "paper_fetch.cli", "lookup", *args],
            cwd=tmp_path,
            env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")},
            capture_output=True,
            text=True,
            timeout=10,
        )

    manifest_args = ("--manifest", current["manifest_path"])
    assert pinned("--query-file", "queries.txt", *manifest_args).returncode == 2
    assert (
        pinned("--doi", doi, "--output-dir", str(project), *manifest_args).returncode
        == 2
    )
    assert (
        pinned("--doi", doi, "--output-dir", str(project), "--verify-assets").returncode
        == 2
    )
    exact = pinned("--doi", doi, "--manifest", previous["manifest_path"])
    assert exact.returncode == 0 and json.loads(exact.stdout) == {
        **previous,
        "lookup": {"fulltext_verified": True},
    }
    current_body = Path(current["body_path"])
    original = current_body.read_bytes()
    current_body.write_bytes(b"!" + original[1:])
    broken = pinned("--doi", doi, *manifest_args)
    assert (
        broken.returncode == 1
        and json.loads(broken.stdout)["lookup"]["miss_reason"] == "verification_failed"
    )
    fallback = lookup()
    assert fallback.returncode == 0, fallback.stderr
    assert json.loads(fallback.stdout) == previous

    elsewhere = lookup(other_project)
    assert elsewhere.returncode == 1
    assert json.loads(elsewhere.stdout) == {
        "status": "not_found",
        "doi": doi,
        "lookup": {"miss_reason": "verification_failed"},
    }
    assert (
        json.loads(lookup(other_project, tmp_path).stdout)["lookup"]["miss_reason"]
        == "invalid_output_dir"
    )
    Path(previous["body_path"]).unlink()
    miss = lookup()
    assert miss.returncode == 1
    assert miss.stdout == elsewhere.stdout and len(miss.stdout.splitlines()) == 1

    invalid = lookup(query="not-a-doi")
    assert invalid.returncode == 2 and not invalid.stdout


def test_lookup_query_file_preserves_input_order_and_exit_status(
    tmp_path, monkeypatch, capsys
):
    from paper_fetch import cli
    from paper_fetch.cli import fetch_runner
    from tests.support.fetch_fixtures import sample_envelope, sample_resolved_query

    doi = "10.1000/example"
    project = tmp_path / "papers"
    fetch_queries = tmp_path / "fetch.txt"
    fetch_queries.write_text("".join(f"10.1000/other-{i}\n" for i in range(4)) + doi)
    monkeypatch.setattr(
        fetch_runner,
        "fetch_paper",
        lambda query, **kwargs: sample_envelope(
            modes={"article", "markdown"}, doi=query
        ),
    )
    monkeypatch.setattr(
        resolution,
        "resolve_paper",
        lambda query, **kwargs: sample_resolved_query(query),
    )
    monkeypatch.setattr(fetch_runner, "build_runtime_env", lambda: {})
    assert (
        cli.main(
            ["fetch", "--query-file", str(fetch_queries), "--output-dir", str(project)]
        )
        == 0
    )
    receipts = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    receipt = receipts[4]
    assert receipt["doi"] == doi and receipt["index"] == 5
    assert json.loads(Path(receipt["manifest_path"]).read_text())["schema_version"] == 7

    from paper_fetch.delivery import lookup as lookup_delivery

    original_parse = lookup_delivery.bound_record
    validated = []

    def parse_candidate(root, path, data):
        validated.append(data["acceptance"]["identity"]["doi"])
        return original_parse(root, path, data)

    monkeypatch.setattr(lookup_delivery, "bound_record", parse_candidate)
    assert lookup_delivery.lookup_receipts([doi], (project,))[doi] == receipt
    assert validated == [doi]

    queries = tmp_path / "queries.txt"
    command = [
        sys.executable,
        "-m",
        "paper_fetch.cli",
        "lookup",
        "--query-file",
        str(queries),
        "--output-dir",
        str(project),
    ]

    def lookup(text):
        queries.write_text(text, encoding="utf-8")
        return subprocess.run(
            command,
            cwd=tmp_path,
            env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")},
            capture_output=True,
            text=True,
            timeout=10,
        )

    process = lookup(
        "# retained\n\n10.1000/EXAMPLE\nnot-a-doi\n10.1000/missing\n10.1000/example"
    )
    assert process.returncode == 1 and not process.stderr
    first, invalid, missing, last = map(json.loads, process.stdout.splitlines())
    assert first == {**receipt, "index": 3}
    assert invalid == {
        "schema_version": 3,
        "contract": "paper-fetch/receipt",
        "index": 4,
        "query": "not-a-doi",
        "doi": None,
        "status": "invalid_doi",
    }
    assert missing == {
        "schema_version": 3,
        "contract": "paper-fetch/receipt",
        "index": 5,
        "doi": "10.1000/missing",
        "status": "not_found",
        "lookup": {"miss_reason": "no_record"},
    }
    assert last == {**first, "index": 6}
    process = lookup("10.1000/example\n")
    assert process.returncode == 0
    assert json.loads(process.stdout) == {**first, "index": 1}
    command[-1] = str(tmp_path)
    command.extend(["--output-dir", str(tmp_path)])
    miss = lookup("10.1000/example\n10.1000/missing\n")
    assert miss.returncode == 1 and miss.stderr.count(".paper-fetch-results") == 1
    assert all(
        json.loads(line)["status"] == "not_found" for line in miss.stdout.splitlines()
    )


def _auth_process(script, path, *args):
    return subprocess.Popen(
        [sys.executable, "-u", "-c", textwrap.dedent(script), str(path), *args],
        cwd=REPO_ROOT,
        env={
            **os.environ,
            "PYTHONPATH": str(REPO_ROOT / "src") + os.pathsep + str(REPO_ROOT),
        },
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def test_concurrent_cli_auth_rechecks_actual_profile_and_opens_once(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    alias = tmp_path / "alias"
    if os.name != "nt":
        alias.symlink_to(profile, target_is_directory=True)
    else:
        alias = profile / "."
    script = """
        import sys
        from types import SimpleNamespace
        from paper_fetch import auth
        from paper_fetch.cli import fetch_runner
        from paper_fetch.config import BROWSER_PROFILE_DIR_ENV_VAR
        from paper_fetch.runtime import RuntimeContext
        from tests.support.publisher_profiles import write_verified_ams_profile
        sys.stdin.isatty = lambda: True
        def authenticate(**kwargs):
            print('opened', flush=True)
            sys.stdin.readline()
            write_verified_ams_profile(auth.ams_profile_path(kwargs['env']))
        fetch_runner.authenticate_provider_profile = authenticate
        print('ready', flush=True)
        with RuntimeContext(env={BROWSER_PROFILE_DIR_ENV_VAR: sys.argv[1]}) as runtime:
            fetch_runner._ensure_cli_ams_auth(False, runtime)
        print('done', flush=True)
    """
    first = _auth_process(script, profile)
    second = None
    try:
        assert first.stdout.readline().strip() == "ready"
        assert first.stdout.readline().strip() == "opened"
        second = _auth_process(script, alias)
        assert second.stdout.readline().strip() == "ready"
        assert second.poll() is None
        out, err = first.communicate("finished\n", timeout=10)
        assert first.returncode == 0, err
        assert out.strip() == "done"
        out, err = second.communicate(timeout=10)
        assert second.returncode == 0, err
        assert (
            out.strip() == "done"
        )  # Rechecked after lock admission; no second window.
    finally:
        for process in (first, second):
            if process is not None and process.poll() is None:
                process.kill()
                process.communicate(timeout=5)


@pytest.mark.parametrize("waiting_for_human", [False, True])
def test_cli_auth_wait_can_be_cancelled_without_fetching(tmp_path, waiting_for_human):
    from contextlib import nullcontext

    from paper_fetch.auth import ams_auth_coordination
    from paper_fetch.config import BROWSER_PROFILE_DIR_ENV_VAR

    profile = tmp_path / "profile"
    coordination = (
        nullcontext()
        if waiting_for_human
        else ams_auth_coordination(
            {BROWSER_PROFILE_DIR_ENV_VAR: str(profile)},
            cancel=lambda: None,
        )
    )
    script = """
        import sys, time
        from types import SimpleNamespace
        from paper_fetch.cli import fetch_runner
        from paper_fetch.config import BROWSER_PROFILE_DIR_ENV_VAR
        from paper_fetch.http import RequestCancelledError
        from paper_fetch.runtime import RuntimeContext
        sys.stdin.isatty = lambda: True
        deadline = None if sys.argv[2] == "True" else time.monotonic() + 0.2
        def authenticate(**kwargs):
            global deadline
            deadline = time.monotonic() + 0.2
            kwargs['confirm']('Complete authentication here.\\n')
            raise AssertionError('cancelled authentication must not continue')
        fetch_runner.authenticate_provider_profile = authenticate
        with RuntimeContext(
            env={BROWSER_PROFILE_DIR_ENV_VAR: sys.argv[1]},
            cancel_check=lambda: deadline is not None and time.monotonic() > deadline,
        ) as runtime:
            try:
                fetch_runner._ensure_cli_ams_auth(False, runtime)
            except RequestCancelledError:
                print('cancelled', flush=True)
            else:
                raise AssertionError('expected cancellation')
    """
    with coordination:
        process = _auth_process(script, profile, str(waiting_for_human))
        try:
            # Keep stdin open so cancellation, rather than EOF, ends the prompt.
            assert process.stdout.readline().strip() == "cancelled"
            out, err = process.communicate(timeout=5)
            assert process.returncode == 0, err
            assert not out
            assert ("Complete authentication here" in err) == waiting_for_human
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=5)


def test_batch_manifest_is_readable_before_completion_and_after_cancel(tmp_path):
    queries = tmp_path / "queries.txt"
    queries.write_text("10.1000/first\n10.1000/first\n10.1000/second\n")
    script = textwrap.dedent("""
        import sys, time
        from paper_fetch import cli
        from paper_fetch.cli import fetch_runner
        from paper_fetch.resolve.query import ResolvedQuery
        from tests.support.fetch_fixtures import sample_envelope
        def resolve(query, **kwargs):
            return ResolvedQuery(query=query, query_kind="doi", doi=query, provider_hint="elsevier")
        def fetch(query, *, context, **kwargs):
            if query.endswith("second"):
                while True:
                    context.raise_if_cancelled()
                    time.sleep(0.01)
            return sample_envelope(modes={"article", "markdown"}, doi=query)
        from paper_fetch.workflow import resolution
        resolution.resolve_paper = resolve
        fetch_runner.fetch_paper = fetch
        fetch_runner.build_runtime_env = lambda: {}
        raise SystemExit(cli.main(sys.argv[1:]))
    """)
    env = {
        **os.environ,
        "PYTHONPATH": str(REPO_ROOT / "src") + os.pathsep + str(REPO_ROOT),
    }
    process = subprocess.Popen(
        [
            sys.executable,
            "-u",
            "-c",
            script,
            "fetch",
            "--query-file",
            str(queries),
            "--output-dir",
            str(tmp_path / "papers"),
            "--batch-concurrency",
            "1",
        ],
        cwd=REPO_ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        first_line = process.stdout.readline()
        first = json.loads(first_line)
        assert first["index"] == 1
        assert process.poll() is None
        manifest = Path(first["manifest_path"])
        assert manifest.with_name("receipt.json").read_text() == first_line
        assert json.loads(manifest.read_text())["request"]["query"] == "10.1000/first"
        assert Path(first["body_path"]).read_text()
        # The second logical input shares acquisition, while retaining its own identity/manifest.
        duplicate_line = process.stdout.readline()
        duplicate = json.loads(duplicate_line)
        assert (
            duplicate["index"] == 2
            and duplicate["manifest_path"] != first["manifest_path"]
        )
        assert (
            Path(duplicate["manifest_path"]).with_name("receipt.json").read_text()
            == duplicate_line
        )
        process.send_signal(signal.SIGINT)
        stdout, stderr = process.communicate(timeout=10)
        assert process.returncode == 1, stderr
        last = json.loads(stdout.strip())
        assert last["index"] == 3 and "request_cancelled" in last["failure_codes"]
        assert (
            Path(last["manifest_path"]).with_name("receipt.json").read_text() == stdout
        )
        assert manifest.with_name("receipt.json").read_text() == first_line
        assert manifest.is_file() and Path(first["body_path"]).is_file()
        summary = [
            json.loads(line)
            for line in next((tmp_path / "papers").glob("batch-results.*.jsonl"))
            .read_text()
            .splitlines()
        ]
        assert [item["index"] for item in summary] == [1, 2, 3]
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=5)


def test_lookup_and_batch_preserve_formula_receipts(tmp_path):
    script = tmp_path / "cli.py"
    script.write_text(
        textwrap.dedent("""\
        from pathlib import Path
        from paper_fetch import cli
        from paper_fetch.cli import fetch_runner
        from paper_fetch.workflow.types import PaperFetchFailure
        from tests.support.fetch_fixtures import sample_envelope, sample_resolved_query

        def fetch(query, **kwargs):
            with Path("acquired.txt").open("a") as out:
                print(query, file=out)
            if query == "10.1000/unavailable":
                raise PaperFetchFailure("no_result", "Fixture paper unavailable.", doi=query)
            env = sample_envelope(modes={"article", "markdown"}, doi=query)
            losses = env.quality.semantic_losses
            if query.endswith("fallback"):
                losses.formula_fallback_count = 3
                losses.formula_diagnostics = [
                    dict(asset_id=str(i), formula_source=source, formula_local=False)
                    for i, source in enumerate(("native_image","unknown_image","conversion_fallback"))
                ]
            if query.endswith("missing"):
                losses.formula_missing_count = 2
            return env

        fetch_runner.build_runtime_env = lambda: {}
        fetch_runner.fetch_paper = fetch
        from paper_fetch.workflow import resolution
        resolution.resolve_paper = lambda query, **kw: sample_resolved_query(query)
        raise SystemExit(cli.main())
    """)
    )

    def run(*args, code=0):
        proc = subprocess.run(
            [sys.executable, str(script), *args],
            cwd=tmp_path,
            env={
                **os.environ,
                "PYTHONPATH": os.pathsep.join(map(str, (REPO_ROOT / "src", REPO_ROOT))),
            },
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert proc.returncode == code, proc.stderr
        return [json.loads(line) for line in proc.stdout.splitlines()]

    dois = ["10.1000/fallback", "10.1000/missing", "10.1000/zero"]
    counts = dict(zip(dois, [(3, 0), (0, 2), (0, 0)], strict=True))

    def verify(receipt):
        record = json.loads(Path(receipt["manifest_path"]).read_text())
        canonical = record["acceptance"]["content"]["semantic_losses"]
        fields = ("formula_fallback_count", "formula_missing_count")
        for facet in (canonical, receipt["acceptance"]):
            assert tuple(facet[key] for key in fields) == counts[receipt["doi"]]
        if receipt["doi"].endswith("fallback"):
            assert (
                record["acceptance"]["content"]["formula_summary"]
                == receipt["acceptance"]["formula_summary"]
                == {
                    "native_image": 1,
                    "native_image_local": 0,
                    "conversion_fallback": 1,
                    "unknown_image": 1,
                }
            )
        assert record["schema_version"] == 7 and receipt["schema_version"] == 3

    historical = None
    for doi in dois:
        directory = "papers" if doi == dois[0] else "single-" + doi.split("/")[1]
        [receipt] = run("fetch", "--query", doi, "--output-dir", directory)
        verify(receipt)
        if doi == dois[0]:
            historical = receipt

    [hit] = run("lookup", "--doi", dois[0], "--output-dir", "papers")
    assert hit == historical
    (tmp_path / "acquired.txt").write_text("")
    queries = tmp_path / "queries.txt"
    queries.write_text(
        "10.1000/missing\n10.1000/MISSING\n10.1000/zero\n10.1000/unavailable\n"
    )
    receipts = {
        item["index"]: item
        for item in run(
            "fetch", "--query-file", str(queries), "--output-dir", "papers", code=1
        )
    }
    assert sorted((tmp_path / "acquired.txt").read_text().splitlines()) == [
        "10.1000/missing",
        "10.1000/unavailable",
        "10.1000/zero",
    ]
    assert receipts[1]["output_paths"] == receipts[2]["output_paths"]
    assert receipts[4]["error"]["status"] == "no_result"
    assert not receipts[4]["target_satisfied"]
    for index in (1, 2, 3):
        receipt = receipts[index]
        assert Path(receipt["body_path"]).is_file()
        verify(receipt)

    # Old v3 manifests can omit the semantic loss counters entirely.
    path = Path(receipts[3]["manifest_path"])
    record = json.loads(path.read_text())
    del record["acceptance"]["content"]["semantic_losses"]
    path.write_text(json.dumps(record))

    queries.write_text("\n".join([dois[0], dois[1], dois[1], dois[2]]))
    hits = run("lookup", "--query-file", str(queries), "--output-dir", "papers")
    assert [hit["doi"] for hit in hits] == [dois[0], dois[1], dois[1], dois[2]]
    assert hits[1]["body_path"] == hits[2]["body_path"]
    for hit in hits:
        assert Path(hit["body_path"]).is_file()
        assert (
            hit["acceptance"]["formula_fallback_count"],
            hit["acceptance"]["formula_missing_count"],
        ) == counts[hit["doi"]]


def test_fetch_shorthand_process_and_invalid_arguments(tmp_path):
    doi = "10.1000/example"
    script = """
        from paper_fetch import cli
        from paper_fetch.cli import fetch_runner
        from tests.support.fetch_fixtures import sample_envelope, sample_resolved_query
        from paper_fetch.workflow import resolution
        resolution.resolve_paper = lambda q, **kw: sample_resolved_query(q)
        fetch_runner.fetch_paper = lambda q, **kw: sample_envelope(modes=set(kw['modes']), doi=q)
        raise SystemExit(cli.main())
    """
    out = tmp_path / "papers"

    def run(*args):
        return subprocess.run(
            [
                sys.executable,
                "-c",
                textwrap.dedent(script),
                *args,
                "--output-dir",
                str(out),
            ],
            cwd=REPO_ROOT,
            env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")},
            capture_output=True,
            text=True,
            timeout=15,
        )

    for args, hint in [
        ([doi], "paper-fetch fetch"),
        (["fetch", doi, doi], "--query-file"),
    ]:
        failed = run(*args)
        assert failed.returncode == 2 and hint in failed.stderr and not failed.stdout
        assert not out.exists()
    process = run("fetch", doi)
    assert process.returncode == 0, process.stderr
    receipt = json.loads(process.stdout)
    assert receipt["doi"] == doi and Path(receipt["body_path"]).is_file()

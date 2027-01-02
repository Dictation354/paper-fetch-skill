"""Exercise batch control, profile admission and resume through child CLI processes."""

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from filelock import FileLock

from paper_fetch.providers.browser_runtime.profile import PROFILE_LOCK_FILENAME
from tests.golden_criteria import golden_criteria_sample
from tests.paths import REPO_ROOT
from tests.support.local_http import local_responses as local_responses
from tests.support.offline_chromium import prepared_executable

_CHILD = """
import sys
import threading
import time
from pathlib import Path

from paper_fetch import auth, cli
from paper_fetch.cli import fetch_runner
from paper_fetch.failure import FailureDiagnostics
from paper_fetch.http import RequestCancelledError
from paper_fetch.http.transport import request_cancel_check
from paper_fetch.providers.base import ProviderFailure
from paper_fetch.providers.browser_runtime import profile
from paper_fetch.providers.browser_runtime.api import load_runtime_config
from paper_fetch.providers.browser_runtime.navigation import navigate_page
from paper_fetch.providers.browser_runtime.profile import PublisherProfileManager
from paper_fetch.providers.browser_runtime.types import BrowserRuntimeConfig
from paper_fetch.workflow.types import PaperFetchFailure
from paper_fetch.workflow.execution_slots import current_slots, profile_wait
from tests.support.fetch_fixtures import plos_envelope, sample_resolved_query
from tests.support.publisher_profiles import write_verified_ams_profile

root = Path(sys.argv[1])
histories = []

def browser_event(event, doi):
    with (root / 'browser-events').open('a') as log:
        print(event, doi, threading.get_ident(), file=log)

class Native:
    def __init__(self, config, *, runtime_context, native_profile):
        self.config = config
        self.runtime_context = runtime_context
        self.pages = []
        self.diagnostics = {}
        self.owner = threading.get_ident()
        self.context = self
        browser_event('launch', config.doi)

    def new_context(self):
        return self

    def storage_state(self):
        return {"cookies": [], "origins": []}

    def new_page(self):
        from types import SimpleNamespace
        assert threading.get_ident() == self.owner
        query = self.config.doi
        def close():
            browser_event('page-closed', query)
            self.pages.remove(page)
        page = SimpleNamespace(close=close)
        self.pages = [*self.pages, page]
        return page

    def close(self):
        assert threading.get_ident() == self.owner
        for page in self.pages[:]:
            page.close()
        browser_event('close', self.config.doi)

open_browser = (root / 'open-browser').exists()
chromium = root / 'chromium-executable'
if chromium.exists():
    original_open = PublisherProfileManager.new_context
    def count_open(self):
        if self.context is None:
            browser_event('launch', self.config.doi)
        return original_open(self)
    original_close = PublisherProfileManager.close
    def count_close(self):
        had_context = self.context is not None
        original_close(self)
        if had_context:
            browser_event('close', self.config.doi)
    PublisherProfileManager.new_context = count_open
    PublisherProfileManager.close = count_close
elif open_browser:
    profile.SolverrManager = Native

def wait_for_release(context):
    until = time.monotonic() + 15
    while not (root / 'release').exists():
        context.raise_if_cancelled()
        assert time.monotonic() < until
        time.sleep(0.01)

def resolve(query, *, context, **kwargs):
    with (root / 'resolves').open('a') as log:
        log.write(query + '\\n')
    if query == 'blocked title':
        context.report_progress('stage', stage='fixture_resolving')
        wait_for_release(context)
    return sample_resolved_query(query)

def fetch(query, *, context, modes, **kwargs):
    auth_completed_at = root / "auth-completed-at"
    if query.startswith("10.1175/") and auth_completed_at.exists():
        assert context.request_started_at >= float(auth_completed_at.read_text())
    with (root / 'fetches').open('a') as log:
        log.write(query + '\\n')
    context.report_progress('stage', stage='fixture_fetching')
    if (root / 'ams-auth').exists() and query in {'10.1175/first', '10.1175/second'}:
        if not auth.has_verified_ams_profile(context.env):
            raise PaperFetchFailure(
                'auth_required', 'Fixture AMS login required.', doi=query,
                diagnostics=FailureDiagnostics(provider='ams', stage='fulltext'),
            )
    if query.endswith('/held'):
        wait_for_release(context)
    if open_browser and query.startswith(('10.1126/', '10.1109/')):
        provider = 'science' if query.startswith('10.1126/') else 'ieee'
        config = load_runtime_config(context.env, provider=provider, doi=query)
        native = context.new_browser_context_for_runtime_config(config)
        assert context.browser_deadline_monotonic is not None
        page = native.new_page()
        if chromium.exists():
            initial = context.browser_profile_diagnostics(native)
            assert initial['doi'] == query and initial['navigations'] == []
            navigate_page(page, (root / 'local-url').read_text() + query, timeout_ms=15000)
            context._browser_sessions.refresh_browser_profiles()
            history = context.browser_profile_diagnostics(native)['navigations']
            assert len(history) == 1 and query in history[0]['url']
            assert all(len(previous) == 1 and query not in previous[0]['url']
                       for previous in histories)
            histories.append(history)
        else:
            assert native.runtime_context is context
            initial = context.browser_profile_diagnostics(native)
            assert initial.get('navigation_count', 0) == 0
            native.diagnostics['navigation_count'] = 1
        assert context.new_browser_context_for_runtime_config(config) is native
        browser_event('fetch', query)
        if query.endswith(('/fail', '/delivery-pause')) and not (root / 'release').exists():
            report = context.progress_callback
            def hold_delivery(event, data):
                report(event, data)
                if data.get("stage") == "writing":
                    if query.endswith('/fail'):
                        raise ValueError('fixture delivery failure')
                    wait_for_release(context)
            context.progress_callback = hold_delivery
    elif query.startswith(('10.1126/', '10.1109/', '10.1093/')):
        provider = {'10.1126': 'science', '10.1109': 'ieee', '10.1093': 'oxfordacademic'}
        manager = PublisherProfileManager(
            BrowserRuntimeConfig(
                provider=provider[query.split('/')[0]], doi=query,
                artifact_dir=root, profile_dir=root / 'profile',
                headless=True, user_agent=None,
            ),
            runtime_context=context,
        )
        try:
            manager._acquire()
        finally:
            manager.close()
    figure = None
    if query.endswith(('/asset', '/legacy')):
        from tests.support.wiley_page_assets import png_bytes
        figure = context.download_dir / (query.split('/')[-1] + '.png')
        figure.write_bytes(png_bytes())
    result = plos_envelope(modes=set(modes), doi=query, render=kwargs["render"], figure=figure)
    if context.asset_profile == "all":
        from paper_fetch.models.schema import SupplementaryResult
        result.supplementary = SupplementaryResult(
            operation="download", discovery_complete=True,
            discovery_status="empty", identity_verified=True,
        )
    return result

from paper_fetch.workflow import resolution
resolution.resolve_paper = resolve
fetch_runner.fetch_paper = fetch
ams_auth = root / 'ams-auth'

def fixture_env():
    env = {"PAPER_FETCH_BROWSER_PROFILE_DIR": str(root / 'profile')} if open_browser else {}
    if ams_auth.exists():
        env["PAPER_FETCH_BROWSER_PROFILE_DIR"] = str(root / "ams-profile")
    if chromium.exists():
        env.update(PAPER_FETCH_BROWSER_BINARY_PATH=chromium.read_text())
    return env

fetch_runner.build_runtime_env = fixture_env
if ams_auth.exists():
    auth_mode = ams_auth.read_text()
    sys.stdin.isatty = lambda: auth_mode != "unattended"
    if auth_mode == "verified":
        write_verified_ams_profile(fetch_runner.ams_profile_path(fixture_env()))

    def authenticate(*, provider, env, confirm, target_url):
        config = load_runtime_config(env, provider=provider, doi="10.1175/first")
        manager = PublisherProfileManager(config)
        try:
            manager._acquire()
            with profile_wait():
                assert current_slots.get().waiting == 1
            with (root / "auth-attempts").open("a") as log:
                print(provider, file=log)
            print("fixture AMS waiting for confirmation", file=sys.stderr, flush=True)
            until = time.monotonic() + 15
            while not (root / "release").exists():
                if request_cancel_check.get()():
                    raise RequestCancelledError("Fixture AMS auth cancelled.")
                assert time.monotonic() < until
                time.sleep(0.01)
            if auth_mode == "cancelled":
                raise RequestCancelledError("Fixture AMS auth cancelled.")
            if auth_mode == "failed":
                raise ProviderFailure(
                    "auth_replay_failed", "Fixture AMS replay failed.",
                    diagnostics=FailureDiagnostics(provider="ams", stage="auth_manual_check"),
                )
            write_verified_ams_profile(manager.path)
            (root / "auth-completed-at").write_text(str(time.monotonic()))
        finally:
            manager.close()

    fetch_runner.authenticate_provider_profile = authenticate
raise SystemExit(cli.main(sys.argv[2:]))
"""


@contextmanager
def _batch_process(root, *args, stdin=subprocess.PIPE):
    output_dir = root / "papers"
    log_path = root / "stdout"
    with (
        log_path.open("w") as stdout,
        subprocess.Popen(
            [
                sys.executable,
                "-u",
                "-c",
                _CHILD,
                str(root),
                "fetch",
                "--query-file",
                str(root / "queries"),
                "--output-dir",
                str(output_dir),
                "--progress",
                "jsonl",
                *args,
            ],
            cwd=REPO_ROOT,
            env={
                **os.environ,
                "PYTHONPATH": os.pathsep.join(map(str, (REPO_ROOT / "src", REPO_ROOT))),
            },
            stdin=stdin,
            stdout=stdout,
            stderr=subprocess.PIPE,
            text=True,
        ) as child,
    ):
        events = []
        changed = threading.Condition()

        def read_events():
            for line in child.stderr:
                event = json.loads(line) if line.startswith("{") else {"message": line}
                with changed:
                    events.append(event)
                    changed.notify_all()

        reader = threading.Thread(target=read_events, daemon=True)
        reader.start()
        try:

            def wait_for(**fields):
                def find_event():
                    return next(
                        (
                            event
                            for event in events
                            if all(event.get(k) == v for k, v in fields.items())
                        ),
                        None,
                    )

                with changed:
                    event = changed.wait_for(find_event, timeout=15)
                assert event is not None, (fields, events)
                return event

            def completed(exit_code, *, timeout=15):
                assert child.wait(timeout=timeout) == exit_code, events
                reader.join(timeout=5)
                finished = events[-1]
                assert finished["type"] == "run_finished"
                summary = Path(finished["batch_results_path"])
                assert (
                    summary == output_dir / f"batch-results.{finished['run_id']}.jsonl"
                )
                records = [
                    json.loads(line) for line in summary.read_text().splitlines()
                ]
                receipts = {
                    record["index"]: record
                    for record in map(json.loads, log_path.read_text().splitlines())
                }
                assert list(range(1, len(records) + 1)) == [
                    record["index"] for record in records
                ]
                assert all(record["run_id"] == finished["run_id"] for record in records)
                return records, receipts

            yield child, events, wait_for, completed
        finally:
            if child.poll() is None:
                child.kill()
            reader.join(timeout=5)


def _control(child, run_id, command, index=None):
    child.stdin.write(
        json.dumps(
            {
                "protocol_version": 1,
                "run_id": run_id,
                "command": command,
                "index": index,
            }
        )
        + "\n"
    )
    child.stdin.flush()


def test_lookup_verifies_historical_files_and_fetch_ignores_legacy_envelope(tmp_path):
    historical, damaged = "10.1000/historical", "10.1000/damaged"
    (tmp_path / "queries").write_text(f"{historical}\n{damaged}\n")
    papers = tmp_path / "papers"
    papers.mkdir()
    fixture = (
        REPO_ROOT
        / golden_criteria_sample("scenario_legacy_fetch_envelope")["assets"][
            "v8_fetch_envelope"
        ]
    )
    sidecar = papers / fixture.name
    shutil.copyfile(fixture, sidecar)
    with _batch_process(tmp_path, "--preset", "archive") as (_, _, _, completed):
        _, receipts = completed(0)
    assert (tmp_path / "fetches").read_text().splitlines() == [historical, damaged]
    assert list(papers.rglob("*.fetch-envelope.json")) == [sidecar]
    assert sidecar.read_bytes() == fixture.read_bytes()
    assert all("reused_from_manifest" not in receipt for receipt in receipts.values())
    assert "Legacy-only cached text." not in Path(receipts[1]["body_path"]).read_text()

    history = Path(receipts[1]["manifest_path"])
    legacy = dict(json.loads(history.read_bytes()), schema_version=3)
    history.write_text(json.dumps(legacy))
    sections = Path(receipts[2]["section_index_path"])
    sections.write_bytes(b"!" + sections.read_bytes()[1:])
    lookup = subprocess.run(
        [
            sys.executable,
            "-u",
            "-c",
            _CHILD,
            str(tmp_path),
            "lookup",
            "--query-file",
            str(tmp_path / "queries"),
            "--output-dir",
            str(papers),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert lookup.returncode == 1, lookup.stderr
    assert json.loads(history.read_bytes()) == legacy
    hit, miss = map(json.loads, lookup.stdout.splitlines())
    assert hit["index"] == 1 and hit["status"] == "not_found"
    assert miss["index"] == 2 and miss["status"] == "not_found"
    assert (tmp_path / "fetches").read_text().splitlines() == [historical, damaged]


@pytest.mark.parametrize("mode", ["headless", "pause", "cancel", "failure"])
def test_science_browser_closes_on_request_owner_after_each_item(tmp_path, mode):
    (tmp_path / "open-browser").touch()
    first = "10.1126/" + {
        "pause": "delivery-pause",
        "cancel": "delivery-pause",
        "failure": "fail",
    }.get(mode, "one")
    second, third = "10.1126/two", "10.1126/three"
    (tmp_path / "queries").write_text(f"{first}\n{second}\n{third}\n")
    flags = ["--batch-concurrency", "3", "--asset-profile", "all"]
    if mode in {"pause", "cancel"}:
        flags.append("--control-stdin")
    with _batch_process(tmp_path, *flags) as (child, _, wait_for, completed):
        if mode in {"pause", "cancel"}:
            run = wait_for(type="run_started")["run_id"]
            wait_for(stage="writing", index=1)
            _control(child, run, mode)
            wait_for(
                type=f"{mode}_response",
                status={"pause": "pausing", "cancel": "cancelling"}[mode],
            )
            (tmp_path / "release").touch()
        records, receipts = completed(int(mode in {"pause", "cancel", "failure"}))
    actions = [
        line.split() for line in (tmp_path / "browser-events").read_text().splitlines()
    ]
    launches = [doi for action, doi, _ in actions if action == "launch"]
    assert (
        launches
        == {
            "headless": [first, second, third],
            "pause": [first],
            "cancel": [first],
            "failure": [first, second, third],
        }[mode]
    )
    owners = [(doi, thread) for event, doi, thread in actions if event == "launch"]
    assert actions == [
        [event, doi, owner]
        for doi, owner in owners
        for event in ("launch", "fetch", "page-closed", "close")
    ]
    if mode == "pause":
        assert [r["record_status"] for r in records] == [
            "completed",
            "aborted",
            "aborted",
        ]
        assert actions[-1][:2] == ["close", first]
        with _batch_process(tmp_path, "--resume-run", run, *flags) as (
            _,
            _,
            _,
            completed,
        ):
            _, resumed = completed(0)
        assert resumed[1]["body_path"] == receipts[1]["body_path"]
        assert (tmp_path / "fetches").read_text().splitlines() == [first, second, third]
    if mode == "cancel":
        assert all(record["error"]["code"] == "request_cancelled" for record in records)
    with FileLock(str(tmp_path / "profile" / PROFILE_LOCK_FILENAME)).acquire(timeout=0):
        pass


@pytest.mark.browser
def test_native_chromium_closes_each_request_on_its_owner_thread(
    tmp_path, local_responses
):
    url = local_responses(
        lambda path, headers: (
            200,
            {"Content-Type": "text/html"},
            b"<title>Local article</title>",
        )
    )
    (tmp_path / "local-url").write_text(url + "/")
    (tmp_path / "open-browser").touch()
    (tmp_path / "chromium-executable").write_text(str(prepared_executable()))
    first, second = "10.1109/one", "10.1109/two"
    (tmp_path / "queries").write_text(f"{first}\n{second}\n")
    with _batch_process(tmp_path, "--batch-concurrency", "2") as (
        _,
        events,
        _,
        completed,
    ):
        # Two real native-service launches share CPU with the full parallel suite.
        records, receipts = completed(0, timeout=60)
    browser = [event for event in events if event.get("stage") == "browser_finished"]
    assert [event["index"] for event in browser] == [1, 2]
    for event in browser:
        assert 0 < event["browser_startup_seconds"] < event["execution_seconds"]
    assert events[-1]["browser_startup_seconds"] == pytest.approx(
        sum(event["browser_startup_seconds"] for event in browser)
    )
    actions = [
        line.split() for line in (tmp_path / "browser-events").read_text().splitlines()
    ]
    assert [action[:2] for action in actions] == [
        [event, doi]
        for doi in (first, second)
        for event in ("launch", "fetch", "close")
    ]
    assert actions[0][2] == actions[1][2] == actions[2][2]
    assert actions[3][2] == actions[4][2] == actions[5][2]
    for index, doi in enumerate((first, second), 1):
        receipt = receipts[index]
        assert receipt["doi"] == doi and receipt["target_satisfied"]
        assert (
            json.loads(Path(receipt["manifest_path"]).read_text()) == records[index - 1]
        )
    assert receipts[1]["manifest_path"] != receipts[2]["manifest_path"]
    lock = tmp_path / "profile" / "solverr" / PROFILE_LOCK_FILENAME
    with FileLock(str(lock)).acquire(timeout=0):
        pass


@pytest.mark.parametrize("mode", ["stdin", "signal", "cancel", "identity"])
def test_batch_pause_drains_dispatched_work_and_keeps_original_order(tmp_path, mode):
    if mode == "signal" and sys.platform not in {"linux", "darwin"}:
        pytest.skip("SIGUSR1 batch control is available on Linux and macOS")
    text = (
        "blocked title\n10.1111/queued\n10.1111/other\n"
        if mode == "identity"
        else "10.1111/held\n10.1111/held\n10.1111/queued\n"
    )
    (tmp_path / "queries").write_text(text)
    control_args = () if mode == "signal" else ("--control-stdin",)
    with _batch_process(tmp_path, *control_args) as (
        child,
        events,
        wait_for,
        completed,
    ):
        run = wait_for(type="run_started")["run_id"]
        wait_for(
            stage="fixture_resolving" if mode == "identity" else "fixture_fetching",
            index=1,
        )
        if mode == "signal":
            child.send_signal(signal.SIGUSR1)
        else:
            _control(child, run, "pause")
            wait_for(type="pause_response", status="pausing")
        if mode == "cancel":
            _control(child, run, "cancel")
            wait_for(type="cancel_response", status="cancelling")
        child.stdin.close()
        (tmp_path / "release").touch()
        records, receipts = completed(1)

    assert [record["request"]["query"] for record in records] == text.splitlines()
    assert not any(event.get("type") == "control_closed" for event in events)
    completed_count = 0 if mode in {"cancel", "identity"} else 2
    for index, record in enumerate(records, 1):
        receipt = receipts[index]
        assert json.loads(Path(receipt["manifest_path"]).read_text()) == record
        if index <= completed_count:
            assert receipt["target_satisfied"] and Path(receipt["body_path"]).is_file()
        else:
            code = "request_cancelled" if mode == "cancel" else "batch_paused"
            assert record["record_status"] == "aborted"
            assert record["error"]["code"] == receipt["error"]["code"] == code
    physical_fetches = tmp_path / "fetches"
    if mode == "identity":
        assert not physical_fetches.exists()
        assert [e["index"] for e in events if e.get("stage") == "identity"] == [1]
    else:
        assert physical_fetches.read_text().splitlines() == ["10.1111/held"]
    if completed_count:
        assert receipts[1]["body_path"] != receipts[2]["body_path"]
        (tmp_path / "fetches").unlink()
        with _batch_process(tmp_path, "--resume-run", run) as (_, _, _, completed):
            resumed, new = completed(0)
        assert physical_fetches.read_text().splitlines() == ["10.1111/queued"]
        assert resumed[0]["run_id"] != run
        for index in (1, 2):
            assert new[index]["body_path"] == receipts[index]["body_path"]
            assert new[index]["resumed_from"] == {
                "run_id": run,
                "record_id": records[index - 1]["record_id"],
            }


@pytest.mark.parametrize(
    "mode", ["closed_at_start", "closed_in_flight", "explicit_cancel"]
)
def test_batch_control_reports_early_close_and_keeps_completed_receipts(tmp_path, mode):
    queries = (
        ["blocked title", "10.1111/held"]
        if mode == "closed_at_start"
        else ["10.1111/first", "10.1111/held", "10.1111/third"]
    )
    (tmp_path / "queries").write_text("\n".join(queries))
    stdin = subprocess.DEVNULL if mode == "closed_at_start" else subprocess.PIPE
    summary = tmp_path / "summary.json"
    with _batch_process(
        tmp_path, "--control-stdin", "--batch-summary", str(summary), stdin=stdin
    ) as (
        child,
        events,
        wait_for,
        completed,
    ):
        run_id = wait_for(type="run_started")["run_id"]
        if child.stdin is not None:
            wait_for(type="terminal", index=1)
            wait_for(type="stage", stage="fixture_fetching", index=2)
            if mode == "explicit_cancel":
                _control(child, run_id, "cancel")
                wait_for(type="cancel_response", status="cancelling")
            child.stdin.close()
        _, receipts = completed(1)

    closed_events = [event for event in events if event.get("type") == "control_closed"]
    if mode == "explicit_cancel":
        assert not closed_events
    else:
        [closed] = closed_events
        assert (closed["index"], closed["status"], closed["run_id"]) == (
            0,
            "cancelling",
            run_id,
        )
    counts = json.loads(summary.read_bytes())
    if mode == "explicit_cancel":
        assert counts["cancelled"] == 1 and counts["not_scheduled"] == 1
        assert counts["unavailable"] == 0 and counts["executed"] == 2
    done = 0 if mode == "closed_at_start" else 1
    for index, receipt in receipts.items():
        if index <= done:
            assert receipt["target_satisfied"] and Path(receipt["body_path"]).is_file()
        else:
            assert receipt["error"]["code"] == "request_cancelled"
            assert receipt["status"] == "aborted"
    if done:
        (tmp_path / "release").touch()
        with _batch_process(tmp_path, "--resume-run", run_id) as (_, _, _, completed):
            _, resumed = completed(0)
        assert resumed[1]["body_path"] == receipts[1]["body_path"]
        assert resumed[1]["resumed_from"]["run_id"] == run_id


@pytest.mark.parametrize(
    "mode, expected_status",
    [
        ("success", None),
        ("failed", "auth_replay_failed"),
        ("cancelled", "aborted"),
        ("unattended", "auth_required"),
        ("verified", None),
    ],
)
def test_batch_ams_auth_releases_global_slot(tmp_path, mode, expected_status):
    (tmp_path / "ams-auth").write_text(mode)
    queries = ["10.1175/first", "10.1175/second", "10.1111/other"]
    (tmp_path / "queries").write_text("\n".join(queries))
    interactive = mode in {"success", "failed", "cancelled"}
    with _batch_process(tmp_path, "--batch-concurrency", "1") as (
        child,
        events,
        wait_for,
        completed,
    ):
        if interactive:
            wait_for(stage="authenticating", index=1)
            wait_for(message="fixture AMS waiting for confirmation\n")
            terminal = wait_for(type="terminal", index=3)
            assert terminal["record"]["acceptance"]["content"]["has_fulltext"]
            receipt = (
                tmp_path
                / "papers"
                / ".paper-fetch-results"
                / terminal["run_id"]
                / "3"
                / "receipt.json"
            )
            assert json.loads(receipt.read_text())["target_satisfied"]
            assert not any(
                event.get("type") == "terminal" and event["index"] in {1, 2}
                for event in events
            )
            assert child.poll() is None
            (tmp_path / "release").touch()
        _, receipts = completed(int(expected_status is not None))

    attempts = tmp_path / "auth-attempts"
    if interactive:
        assert attempts.read_text().splitlines() == ["ams"]
    else:
        assert not attempts.exists()
    fetched = (tmp_path / "fetches").read_text().splitlines()
    assert receipts[3]["target_satisfied"]
    for index in (1, 2):
        if expected_status is None:
            assert receipts[index]["target_satisfied"]
        else:
            assert receipts[index]["error"]["status"] == expected_status
        assert fetched.count(queries[index - 1]) == (
            2 if index == 1 and mode == "success" else 1
        )


@pytest.mark.parametrize("prefix", ["10.1126", "10.1109", "10.1093"])
def test_waiting_profile_retains_provider_slot_and_yields_global_slot(tmp_path, prefix):
    same_provider = [f"{prefix}/first", f"{prefix}/second"]
    other = "10.1111/other"
    (tmp_path / "queries").write_text(
        "\n".join([same_provider[0], same_provider[0], same_provider[1], other])
    )
    profile = tmp_path / "profile"
    profile.mkdir()
    with _batch_process(tmp_path) as (_, events, wait_for, completed):
        with FileLock(str(profile / PROFILE_LOCK_FILENAME)):
            wait_for(stage="waiting_profile", index=1)
            wait_for(type="terminal", index=4)
            # The second input has a free global slot and is still queued.
            time.sleep(0.15)
            assert not any(
                e.get("stage") == "fixture_fetching" and e.get("index") == 3
                for e in events
            )
            assert (tmp_path / "fetches").read_text().splitlines() == [
                same_provider[0],
                other,
            ]
        records, receipts = completed(0)
    assert [record["request"]["query"] for record in records] == [
        same_provider[0],
        same_provider[0],
        same_provider[1],
        other,
    ]
    assert all(receipt["target_satisfied"] for receipt in receipts.values())
    assert (tmp_path / "fetches").read_text().splitlines() == [
        same_provider[0],
        other,
        same_provider[1],
    ]

    finished = events[-1]
    owners = [event for event in events if event.get("index") in {1, 3}]
    assert finished["scheduler_queue_seconds"] >= 0.15
    assert finished["profile_queue_seconds"] >= 0.15
    assert finished["profile_queue_seconds"] == pytest.approx(
        sum(
            event["queue_seconds"]
            for event in owners
            if event.get("stage") == "executing_browser"
        )
    )
    assert finished["browser_execution_seconds"] == pytest.approx(
        sum(
            event["execution_seconds"]
            for event in owners
            if event.get("stage") == "browser_finished"
        )
    )


def test_resume_rechecks_each_output_and_uses_legacy_audit_hashes(tmp_path):
    queries = [
        "10.1111/" + item
        for item in (
            "good",
            "good",
            "legacy",
            "body",
            "index",
            "primary",
            "asset",
            "changed",
        )
    ]
    (tmp_path / "queries").write_text("\n".join(queries))
    args = ("--asset-profile", "body", "--format", "json")
    with _batch_process(tmp_path, *args) as (_, _, _, completed):
        old, receipts = completed(0)
    run_id = old[0]["run_id"]
    asset = next(a for a in old[6]["output_artifacts"] if a["kind"] == "local_asset")
    asset_bytes = (tmp_path / "papers" / asset["path"]).read_bytes()
    assert asset["size"] == len(asset_bytes)
    assert asset["sha256"] == hashlib.sha256(asset_bytes).hexdigest()
    legacy = old[2]
    legacy["schema_version"] = 3
    legacy["output_artifacts"] = [
        item for item in legacy["output_artifacts"] if item["kind"] != "local_asset"
    ]
    from paper_fetch.delivery.lookup import verify_manifest

    legacy_path = Path(receipts[3]["manifest_path"])
    legacy_path.write_text(json.dumps(legacy))
    assert (
        verify_manifest(queries[2], legacy_path, verify_assets=True)["lookup"][
            "miss_reason"
        ]
        == "unsupported_manifest_version"
    )
    for path in [
        receipts[4]["body_path"],
        receipts[5]["section_index_path"],
        receipts[6]["output_paths"][0],
        tmp_path / "papers" / asset["path"],
    ]:
        damaged = Path(path)
        damaged.write_bytes(b"!" + damaged.read_bytes()[1:])
    queries[-1] = "10.1111/new-query"
    (tmp_path / "queries").write_text("\n".join(queries))
    (tmp_path / "fetches").unlink()

    with _batch_process(tmp_path, *args, "--resume-run", run_id) as (
        _,
        _,
        _,
        completed,
    ):
        no_overwrite, conflict_receipts = completed(1)
    assert all(record["schema_version"] == 7 for record in no_overwrite)
    assert no_overwrite[5]["record_status"] == "failed"
    conflict = conflict_receipts[6]
    assert conflict["error"]["status"] == "output_conflict"
    assert not conflict["target_satisfied"] and conflict["acceptance"]["has_fulltext"]
    assert (
        Path(conflict["body_path"]).read_bytes()
        == Path(receipts[6]["body_path"]).read_bytes()
    )
    assert Path(conflict["section_index_path"]).is_file()
    assert Path(receipts[6]["output_paths"][0]).read_bytes().startswith(b"!")
    assert (tmp_path / "papers" / asset["path"]).read_bytes() == b"!" + asset_bytes[1:]
    (tmp_path / "fetches").unlink()

    with _batch_process(tmp_path, *args, "--resume-run", run_id, "--overwrite") as (
        _,
        _,
        _,
        completed,
    ):
        records, resumed = completed(0)
    assert (tmp_path / "fetches").read_text().splitlines() == queries[2:]
    assert [record["request"]["query"] for record in records] == queries
    assert [
        index for index, record in sorted(resumed.items()) if "resumed_from" in record
    ] == [1, 2]
    assert resumed[3]["object_index_path"] != receipts[3]["object_index_path"]
    assert any(a["kind"] == "local_asset" for a in records[2]["output_artifacts"])
    replacement_asset = next(
        item for item in records[6]["output_artifacts"] if item["kind"] == "local_asset"
    )
    assert replacement_asset["path"] != asset["path"]
    assert (tmp_path / "papers" / replacement_asset["path"]).read_bytes() == asset_bytes
    assert (tmp_path / "papers" / asset["path"]).read_bytes() == b"!" + asset_bytes[1:]

    (tmp_path / "fetches").unlink()
    with _batch_process(
        tmp_path,
        *args,
        "--resume-run",
        records[0]["run_id"],
        "--include-refs",
        "none",
        "--overwrite",
    ) as (_, _, _, completed):
        _, changed_parameters = completed(0)
    assert all("resumed_from" not in receipt for receipt in changed_parameters.values())
    assert (tmp_path / "fetches").read_text().splitlines() == list(
        dict.fromkeys(queries)
    )

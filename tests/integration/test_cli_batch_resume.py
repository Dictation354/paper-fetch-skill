"""Exercise batch control, profile admission and resume through child CLI processes."""

import hashlib
import json
import os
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
from tests.paths import REPO_ROOT

_CHILD = """
import hashlib
import sys
import time
from pathlib import Path

from paper_fetch import cli
from paper_fetch.cli import fetch_runner
from paper_fetch.models.schema import Asset, AssetDiagnostic
from paper_fetch.providers.browser_runtime.profile import PublisherProfileManager
from paper_fetch.providers.browser_runtime.types import BrowserRuntimeConfig
from tests.support.fetch_fixtures import sample_envelope, sample_resolved_query

root = Path(sys.argv[1])

def wait_for_release(context):
    until = time.monotonic() + 15
    while not (root / 'release').exists():
        context.raise_if_cancelled()
        assert time.monotonic() < until
        time.sleep(0.01)

def resolve(query, *, context, **kwargs):
    if query == 'blocked title':
        context.report_progress('stage', stage='fixture_resolving')
        wait_for_release(context)
    return sample_resolved_query(query)

def fetch(query, *, context, modes, **kwargs):
    with (root / 'fetches').open('a') as log:
        log.write(query + '\\n')
    context.report_progress('stage', stage='fixture_fetching')
    if query.endswith('/held'):
        wait_for_release(context)
    if query.startswith('10.1126/'):
        manager = PublisherProfileManager(
            BrowserRuntimeConfig(
                provider='science', doi=query, artifact_dir=root, profile_dir=root / 'profile',
                headless=True, user_agent=None,
            ),
            runtime_context=context,
        )
        try:
            manager._acquire()
        finally:
            manager.close()
    result = sample_envelope(modes=set(modes), doi=query)
    if query.endswith(('/asset', '/legacy')):
        path = context.download_dir / (query.split('/')[-1] + '.png')
        data = b'delivered asset bytes'
        path.write_bytes(data)
        result.article.assets.append(
            Asset(kind='figure', heading='Figure 1', path=str(path), downloaded_bytes=len(data))
        )
        result.quality.asset_summary.diagnostics.append(
            AssetDiagnostic(path=str(path), byte_count=len(data), sha256=hashlib.sha256(data).hexdigest())
        )
    return result

fetch_runner.resolve_paper = resolve
fetch_runner.fetch_paper = fetch
fetch_runner.build_runtime_env = lambda: {}
raise SystemExit(cli.main(sys.argv[2:]))
"""


@contextmanager
def _batch_process(root, *args):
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
            stdin=subprocess.PIPE,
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

            def completed(exit_code):
                assert child.wait(timeout=15) == exit_code, events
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


def _control(child, run_id, command):
    child.stdin.write(
        json.dumps(
            {
                "protocol_version": 1,
                "run_id": run_id,
                "command": command,
                "index": None,
            }
        )
        + "\n"
    )
    child.stdin.flush()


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


def test_science_waits_in_its_lane_and_yields_the_global_slot(tmp_path):
    science = ["10.1126/science.first", "10.1126/science.second"]
    other = "10.1111/other"
    (tmp_path / "queries").write_text(
        "\n".join([science[0], science[0], science[1], other])
    )
    profile = tmp_path / "profile"
    profile.mkdir()
    with _batch_process(tmp_path) as (_, events, wait_for, completed):
        with FileLock(str(profile / PROFILE_LOCK_FILENAME)):
            wait_for(stage="waiting_profile", index=1)
            wait_for(type="terminal", index=4)
            # The second Science input has a free global slot and is still queued.
            time.sleep(0.15)
            assert not any(
                e.get("stage") == "fixture_fetching" and e.get("index") == 3
                for e in events
            )
            assert (tmp_path / "fetches").read_text().splitlines() == [
                science[0],
                other,
            ]
        records, receipts = completed(0)
    assert [record["request"]["query"] for record in records] == [
        science[0],
        science[0],
        science[1],
        other,
    ]
    assert all(receipt["target_satisfied"] for receipt in receipts.values())
    assert (tmp_path / "fetches").read_text().splitlines() == [
        science[0],
        other,
        science[1],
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
    asset_bytes = Path(asset["path"]).read_bytes()
    assert asset["size"] == len(asset_bytes)
    assert asset["sha256"] == hashlib.sha256(asset_bytes).hexdigest()
    legacy = old[2]
    legacy["output_artifacts"] = [
        item for item in legacy["output_artifacts"] if item["kind"] != "local_asset"
    ]
    Path(receipts[3]["manifest_path"]).write_text(json.dumps(legacy))
    for path in [
        receipts[4]["body_path"],
        receipts[5]["section_index_path"],
        receipts[6]["output_paths"][0],
        asset["path"],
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
        no_overwrite, _ = completed(1)
    assert no_overwrite[5]["record_status"] == "failed"
    assert Path(receipts[6]["output_paths"][0]).read_bytes().startswith(b"!")
    # The offline fetch repairs the fixture asset even if the later main-file
    # write is refused. Damage it again to exercise the next resume independently.
    Path(asset["path"]).write_bytes(b"!" + asset_bytes[1:])
    (tmp_path / "fetches").unlink()

    with _batch_process(tmp_path, *args, "--resume-run", run_id, "--overwrite") as (
        _,
        _,
        _,
        completed,
    ):
        records, resumed = completed(0)
    assert (tmp_path / "fetches").read_text().splitlines() == queries[3:]
    assert [record["request"]["query"] for record in records] == queries
    assert [
        index for index, record in sorted(resumed.items()) if "resumed_from" in record
    ] == [1, 2, 3]
    assert resumed[3]["image_index_path"] == receipts[3]["image_index_path"]
    assert any(a["kind"] == "local_asset" for a in records[2]["output_artifacts"])
    assert Path(asset["path"]).read_bytes() == asset_bytes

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

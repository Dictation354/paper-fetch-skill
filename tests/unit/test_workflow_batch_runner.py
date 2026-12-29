from __future__ import annotations

import threading
import time
from collections import Counter

import pytest

from paper_fetch.http import RequestCancelledError
from paper_fetch.reason_codes import ERROR, RATE_LIMITED
from paper_fetch.workflow.batch_routing import provider_lane_limit
from paper_fetch.workflow.batch_runner import (
    BatchCallbackFailure,
    BatchFailure,
    BatchItemStatus,
    run_batch,
)


def test_batch_runner_keeps_input_order_and_delivers_on_completion() -> None:
    release_first = threading.Event()
    callback_items: list[str] = []

    def worker(item: str) -> str:
        if item == "first":
            assert release_first.wait(timeout=5)
        return item.upper()

    def on_completion(result) -> None:
        callback_items.append(result.item)
        if result.item == "third":
            release_first.set()

    result = run_batch(
        ["first", "second", "third"],
        worker,
        max_workers=2,
        completion_callback=on_completion,
    )

    assert [item.item for item in result.results] == ["first", "second", "third"]
    assert [item.value for item in result.results] == ["FIRST", "SECOND", "THIRD"]
    assert callback_items == ["second", "third", "first"]


def test_pause_preserves_lane_rate_limit_and_stops_other_dispatches() -> None:
    pause = threading.Event()

    def worker(lane: str) -> str:
        pause.set()
        return lane

    result = run_batch(
        ["science", "science", "springer"],
        worker,
        lane_key=lambda lane: lane,
        pause_event=pause,
        result_classifier=lambda _: BatchFailure(
            RATE_LIMITED, "Rate limited", retry_after_seconds=7, rate_limited=True
        ),
    )
    owner, cooled, paused = result.results
    assert result.stopped and not result.cancelled
    assert owner.submitted_at is not None
    assert owner.status == BatchItemStatus.RATE_LIMITED
    assert cooled.submitted_at is None and cooled.failure is not None
    assert cooled.failure.reason_code == RATE_LIMITED
    assert cooled.failure.retry_after_seconds == 7
    assert paused.submitted_at is None and paused.failure is not None
    assert paused.failure.reason_code == "batch_paused"


def test_batch_runner_enforces_global_and_per_lane_worker_limits() -> None:
    active = 0
    max_active = 0
    lane_active: Counter[str] = Counter()
    lane_max: Counter[str] = Counter()
    lock = threading.Lock()
    initial_workers = threading.Barrier(3)

    def worker(item: tuple[str, str]) -> str:
        nonlocal active, max_active
        lane, name = item
        with lock:
            active += 1
            lane_active[lane] += 1
            max_active = max(max_active, active)
            lane_max[lane] = max(lane_max[lane], lane_active[lane])
        try:
            if name in {"a-1", "b-1", "b-2"}:
                initial_workers.wait(timeout=1)
            time.sleep(0.01)
            return name
        finally:
            with lock:
                active -= 1
                lane_active[lane] -= 1

    result = run_batch(
        [("a", "a-1"), ("a", "a-2"), ("b", "b-1"), ("b", "b-2")],
        worker,
        max_workers=3,
        lane_key=lambda item: item[0],
        lane_limits=lambda lane: {"a": 1, "b": 2}[lane],
    )

    assert all(item.status is BatchItemStatus.SUCCEEDED for item in result.results)
    assert max_active == 3
    assert lane_max == Counter({"b": 2, "a": 1})


@pytest.mark.parametrize(
    ("providers", "batch_limit", "expected_peak"),
    [
        (["springer"], 16, 8),
        (["springer", "copernicus", "plos"], 16, 16),
        (["springer"], 3, 3),
        (["science"], 16, 1),
        (["wiley"], 16, 1),
    ],
)
def test_fetch_scheduler_respects_provider_and_batch_limits(
    providers: list[str], batch_limit: int, expected_peak: int
) -> None:
    first_wave = threading.Barrier(expected_peak)
    lock = threading.Lock()
    active = peak = 0

    def worker(index: int) -> int:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        if index < expected_peak:
            first_wave.wait(timeout=5)
        with lock:
            active -= 1
        return index

    result = run_batch(
        range(24),
        worker,
        max_workers=batch_limit,
        lane_key=lambda index: providers[index % len(providers)],
        lane_limits=lambda lane: provider_lane_limit(lane, global_limit=batch_limit),
    )

    assert [item.value for item in result.results] == list(range(24))
    assert peak == expected_peak


def test_rate_limit_blocks_only_its_lane_and_records_retry_after() -> None:
    seen: list[str] = []

    class RateLimitedError(Exception):
        code = RATE_LIMITED
        retry_after_seconds = 7

    def worker(item: tuple[str, str]) -> str:
        lane, name = item
        seen.append(name)
        if name == "limited":
            raise RateLimitedError("Slow down.")
        if name == "b-1":
            time.sleep(0.02)
        return f"{lane}:{name}"

    result = run_batch(
        [("a", "limited"), ("b", "b-1"), ("a", "must-not-start"), ("b", "b-2")],
        worker,
        max_workers=2,
        lane_key=lambda item: item[0],
        lane_limits=lambda _: 1,
    )

    assert "must-not-start" not in seen
    assert "b-2" in seen
    assert [item.status for item in result.results] == [
        BatchItemStatus.RATE_LIMITED,
        BatchItemStatus.SUCCEEDED,
        BatchItemStatus.NOT_SCHEDULED,
        BatchItemStatus.SUCCEEDED,
    ]
    assert result.results[0].failure.reason_code == RATE_LIMITED
    assert result.results[0].failure.retry_after_seconds == 7
    assert result.results[2].failure.reason_code == RATE_LIMITED
    assert result.results[2].failure.retry_after_seconds == 7
    assert result.results[2].failure is not None
    assert result.results[2].failure.rate_limited


def test_result_classifier_can_rate_limit_one_lane_without_an_exception() -> None:
    seen: list[str] = []

    def worker(item: tuple[str, str]) -> str:
        _lane, name = item
        seen.append(name)
        return name

    def classify(value: str) -> BatchFailure | None:
        if value != "limited-payload":
            return None
        return BatchFailure(
            reason_code=RATE_LIMITED,
            message="Structured result reported throttling.",
            retry_after_seconds=4,
            rate_limited=True,
        )

    result = run_batch(
        [
            ("a", "limited-payload"),
            ("b", "b-1"),
            ("a", "must-not-start"),
            ("b", "b-2"),
        ],
        worker,
        max_workers=1,
        lane_key=lambda item: item[0],
        result_classifier=classify,
    )

    assert seen == ["limited-payload", "b-1", "b-2"]
    assert [item.status for item in result.results] == [
        BatchItemStatus.RATE_LIMITED,
        BatchItemStatus.SUCCEEDED,
        BatchItemStatus.NOT_SCHEDULED,
        BatchItemStatus.SUCCEEDED,
    ]
    assert result.results[0].error is None
    assert result.results[0].value == "limited-payload"
    assert result.results[2].failure.retry_after_seconds == 4


def test_cancel_event_terminalizes_cancelled_and_never_scheduled_items() -> None:
    cancel_event = threading.Event()
    completion_statuses: list[BatchItemStatus] = []

    def worker(item: str) -> str:
        cancel_event.set()
        raise RequestCancelledError(f"cancelled {item}")

    result = run_batch(
        ["first", "second", "third"],
        worker,
        max_workers=1,
        cancel_event=cancel_event,
        completion_callback=lambda result: completion_statuses.append(result.status),
    )

    assert result.cancelled
    assert [item.status for item in result.results] == [
        BatchItemStatus.CANCELLED,
        BatchItemStatus.NOT_SCHEDULED,
        BatchItemStatus.NOT_SCHEDULED,
    ]
    assert [item.submitted_at is not None for item in result.results] == [
        True,
        False,
        False,
    ]
    assert completion_statuses == [
        BatchItemStatus.CANCELLED,
        BatchItemStatus.NOT_SCHEDULED,
        BatchItemStatus.NOT_SCHEDULED,
    ]


def test_callback_can_cancel_before_the_next_incremental_submission() -> None:
    cancel_event = threading.Event()
    seen: list[str] = []

    def worker(item: str) -> str:
        seen.append(item)
        return item.upper()

    completed = []

    def on_completion(result) -> None:
        completed.append(result.index)
        if len(completed) == 1:
            cancel_event.set()

    result = run_batch(
        ["first", "must-not-start", "also-must-not-start"],
        worker,
        max_workers=1,
        cancel_event=cancel_event,
        completion_callback=on_completion,
    )

    assert seen == ["first"]
    assert result.cancelled
    assert [item.status for item in result.results] == [
        BatchItemStatus.SUCCEEDED,
        BatchItemStatus.NOT_SCHEDULED,
        BatchItemStatus.NOT_SCHEDULED,
    ]
    assert all(
        item.failure is not None and item.failure.cancelled
        for item in result.results[1:]
    )
    assert completed == [0, 1, 2]


def test_cancel_grace_escalates_once_and_waits_for_worker_convergence() -> None:
    cancel_event = threading.Event()
    release_worker = threading.Event()
    escalations: list[str] = []

    def worker(item: str) -> str:
        cancel_event.set()
        assert release_worker.wait(timeout=1)
        raise RequestCancelledError(f"cancelled {item}")

    def escalate() -> None:
        escalations.append("forced")
        release_worker.set()

    result = run_batch(
        ["first", "not-scheduled"],
        worker,
        max_workers=1,
        cancel_event=cancel_event,
        cancel_grace_period_seconds=0,
        cancel_escalation_callback=escalate,
    )

    assert escalations == ["forced"]
    assert result.cancelled is True
    assert [item.status for item in result.results] == [
        BatchItemStatus.CANCELLED,
        BatchItemStatus.NOT_SCHEDULED,
    ]


def test_batch_cancellation_isolates_a_worker_that_outlives_escalation() -> None:
    cancel = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    events = []

    def worker(item):
        cancel.set()
        release.wait(timeout=5)
        finished.set()
        return item

    try:
        result = run_batch(
            ["started", "queued"],
            worker,
            cancel_event=cancel,
            cancel_grace_period_seconds=0,
            cancel_escalation_callback=lambda: events.append("fenced"),
            completion_callback=lambda result: events.append(result.status),
        )
        assert not finished.is_set()
        assert result.cancelled
        assert result.results[0].failure.reason_code == "request_cancelled"
        assert result.results[1].submitted_at is None
    finally:
        release.set()
    assert finished.wait(timeout=5)
    assert events == [
        "fenced",
        BatchItemStatus.CANCELLED,
        BatchItemStatus.NOT_SCHEDULED,
    ]


def test_callback_failures_are_ordered_and_do_not_corrupt_terminal_results() -> None:
    callback_order: list[tuple[str, int]] = []

    def on_completion(result) -> None:
        callback_order.append(("completion", result.index))
        if result.index == 0:
            raise RuntimeError("completion callback failed")

    result = run_batch(
        ["first", "second"],
        str.upper,
        max_workers=1,
        completion_callback=on_completion,
    )

    assert callback_order == [
        ("completion", 0),
        ("completion", 1),
    ]
    assert [item.status for item in result.results] == [
        BatchItemStatus.SUCCEEDED,
        BatchItemStatus.SUCCEEDED,
    ]
    assert result.callback_failures == (
        BatchCallbackFailure(
            callback="completion",
            source_index=0,
            message="completion callback failed",
        ),
    )


def test_worker_exception_preserves_failure_and_continues() -> None:
    def worker(item: str) -> str:
        if item == "broken":
            raise ValueError("worker exploded")
        return item

    result = run_batch(
        ["broken", "following"],
        worker,
        max_workers=1,
    )

    failure, following = result.results
    assert not result.stopped
    assert failure.status is BatchItemStatus.FAILED
    assert failure.failure == BatchFailure(
        reason_code=ERROR,
        message="worker exploded",
    )
    assert isinstance(failure.error, ValueError)
    assert following.status is BatchItemStatus.SUCCEEDED
    assert following.value == "following"


@pytest.mark.parametrize("workers", [0, 17, True])
def test_batch_runner_rejects_worker_limits_outside_public_range(
    workers: int,
) -> None:
    with pytest.raises((TypeError, ValueError), match="max_workers"):
        run_batch([], lambda item: item, max_workers=workers)


def test_item_cancel_does_not_cancel_batch_and_queued_item_never_runs():
    cancelled = threading.Event()
    queued_confirmed = threading.Event()
    visited = []

    def worker(item):
        visited.append(item)
        if item == 1:
            cancelled.set()
            assert queued_confirmed.wait(1)
            raise RequestCancelledError("one item")
        return item

    def complete(result):
        if result.item == 2:
            queued_confirmed.set()

    result = run_batch(
        [1, 2, 3],
        worker,
        max_workers=1,
        item_cancel_check=lambda item: item in (1, 2) and cancelled.is_set(),
        completion_callback=complete,
    )
    assert visited == [1, 3]
    assert [item.status for item in result.results] == [
        BatchItemStatus.CANCELLED,
        BatchItemStatus.CANCELLED,
        BatchItemStatus.SUCCEEDED,
    ]
    assert not result.cancelled


def test_controlled_batch_waits_for_worker_cleanup_before_confirming_cancellation():
    cancel = threading.Event()
    cleaned = threading.Event()

    def worker(item):
        cancel.set()
        time.sleep(0.2)
        cleaned.set()
        raise RequestCancelledError("stopped")

    def completed(result):
        assert cleaned.is_set()

    result = run_batch(
        [1],
        worker,
        cancel_event=cancel,
        item_cancel_check=lambda _item: cancel.is_set(),
        cancel_grace_period_seconds=0.001,
        completion_callback=completed,
    )
    assert result.results[0].status is BatchItemStatus.CANCELLED
    assert not result.callback_failures


def test_fixed_lane_limit_and_dispatch_order() -> None:
    calls = Counter()
    order = []

    def limit(lane):
        calls[lane] += 1
        return provider_lane_limit(lane, global_limit=1)

    items = ["wiley"] * 100
    items.insert(2, "springer")
    run_batch(items, order.append, lane_key=str, lane_limits=limit)
    assert calls == {"wiley": 1, "springer": 1}
    assert order == items


def test_callback_can_release_payload_before_batch_ends() -> None:
    import weakref

    class Payload:
        pass

    delivered = []

    def complete(result):
        delivered.append(weakref.ref(result.value))
        if result.index == 19:
            assert delivered[0]() is None

    batch = run_batch(
        range(20),
        lambda _: Payload(),
        completion_callback=complete,
        retain_payload=False,
    )
    assert not batch.callback_failures
    assert len(delivered) == 20
    assert all(r.value is None and r.error is None for r in batch.results)


def test_cancel_inside_lane_before_multiple_submissions():
    visited = []
    result = run_batch(
        [1, 2, 3],
        visited.append,
        max_workers=3,
        lane_limits=lambda _: 3,
        item_cancel_check=lambda item: item == 2,
    )
    assert sorted(visited) == [1, 3]
    assert result.results[1].status == BatchItemStatus.CANCELLED


@pytest.mark.parametrize("mixed", [False, True])
def test_identity_dispatch_only_for_unknown_lanes(monkeypatch, mixed):
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.workflow import batch_session
    from paper_fetch.workflow.batch_routing import CliBatchItem

    doi = "10.1016/example"
    items = [CliBatchItem(i, doi, "elsevier", canonical_doi=doi) for i in (1, 2, 3)]
    if mixed:
        items[1] = CliBatchItem(2, "title", "generic")
    rounds = []
    delivered = []

    def record(items, *args, **kwargs):
        rounds.append([item.index for item in items])
        return run_batch(items, *args, **kwargs)

    monkeypatch.setattr(batch_session, "run_batch", record)
    monkeypatch.setattr(
        batch_session,
        "resolve_batch_item_routing",
        lambda item, context: CliBatchItem(
            item.index, item.query, "elsevier", canonical_doi=doi
        ),
    )
    with RuntimeContext(env={}) as root:
        session = batch_session.BatchExecutionSession(
            root, cancelled=lambda index: index == 1
        )
        try:
            session.execute(
                items,
                fetch=lambda item, context: item.index,
                classify=lambda value: None,
                complete=lambda result: delivered.append(
                    (result.item.index, result.value)
                ),
                max_workers=2,
                cancel_event=threading.Event(),
                pause_event=threading.Event(),
                controlled=True,
            )
        finally:
            session.close()
    assert rounds == ([[2]] if mixed else []) + [[2, 1]]
    assert sorted(delivered) == [(1, None), (2, 2), (3, 2)]


def test_paused_batch_never_reports_undispatched_identity():
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.workflow.batch_routing import CliBatchItem
    from paper_fetch.workflow.batch_session import BatchExecutionSession

    pause = threading.Event()
    pause.set()
    stages = []
    delivered = []
    with RuntimeContext(env={}) as root:
        session = BatchExecutionSession(
            root, report=lambda event, index, stage: stages.append(stage)
        )
        try:
            timing = session.execute(
                [
                    CliBatchItem(1, "10.1016/test", "elsevier"),
                    CliBatchItem(2, "title", "generic"),
                ],
                fetch=lambda *args: pytest.fail("paused fetch"),
                classify=lambda value: None,
                complete=lambda r: delivered.append(r.item.index),
                max_workers=2,
                cancel_event=threading.Event(),
                pause_event=pause,
                controlled=True,
            )
        finally:
            session.close()
    assert "identity" not in stages
    assert timing["scheduler_queue_seconds"] == 0
    assert delivered == [1, 2]


def test_lane_pause_preserves_inflight_and_other_providers():
    started = threading.Event()
    release = threading.Event()

    def worker(item):
        if item == "a1":
            assert started.wait(5)
        elif item == "a2":
            started.set()
            assert release.wait(5)
        elif item == "b1":
            release.set()
        return item

    result = run_batch(
        ["a1", "a2", "a3", "b1"],
        worker,
        max_workers=2,
        lane_key=lambda x: x[0],
        lane_limits=lambda _: 2,
        lane_pause=lambda item: (
            BatchFailure("provider_access_paused", "Denied")
            if item.item == "a1"
            else None
        ),
    )
    assert [r.value for r in result.results] == ["a1", "a2", None, "b1"]
    paused = result.results[2]
    assert (
        paused.submitted_at is None and paused.status == BatchItemStatus.NOT_SCHEDULED
    )
    assert not paused.failure.rate_limited and not result.cancelled

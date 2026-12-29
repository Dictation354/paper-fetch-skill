"""Shared incremental batch scheduling with provider-aware lanes."""

from __future__ import annotations

import math
import threading
import time
from collections import Counter, OrderedDict
from collections.abc import Callable, Hashable, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextvars import copy_context
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Generic, TypeVar

from ..http import RequestCancelledError
from ..reason_codes import ERROR, RATE_LIMITED
from .execution_slots import ExecutionSlots

ItemT = TypeVar("ItemT")
ResultT = TypeVar("ResultT")
LaneKey = Hashable

MIN_BATCH_WORKERS = 1
MAX_BATCH_WORKERS = 16
_POLL_SECONDS = 0.05


class BatchItemStatus(StrEnum):
    """Terminal status for one input item."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    RATE_LIMITED = RATE_LIMITED
    CANCELLED = "cancelled"
    NOT_SCHEDULED = "not_scheduled"


@dataclass(frozen=True, slots=True)
class BatchFailure:
    """Structured failure facts supplied by an adapter or derived from an error."""

    reason_code: str
    message: str
    retry_after_seconds: float | None = None
    rate_limited: bool = False
    cancelled: bool = False


@dataclass(frozen=True, slots=True)
class BatchItemResult(Generic[ItemT, ResultT]):
    """One terminal result; collections of these retain input order."""

    index: int
    item: ItemT
    status: BatchItemStatus
    value: ResultT | None
    failure: BatchFailure | None
    error: Exception | None
    submitted_at: float | None


@dataclass(frozen=True, slots=True)
class BatchCallbackFailure:
    """A callback failure retained without corrupting batch terminal states."""

    callback: str
    source_index: int
    message: str


@dataclass(frozen=True, slots=True)
class BatchRunResult(Generic[ItemT, ResultT]):
    """Terminal results in input order and any delivery failures."""

    results: tuple[BatchItemResult[ItemT, ResultT], ...]
    callback_failures: tuple[BatchCallbackFailure, ...]
    stopped: bool
    cancelled: bool


LaneLimit = Callable[[LaneKey], int]
CompletionCallback = Callable[[BatchItemResult[ItemT, ResultT]], None]
ResultClassifier = Callable[[ResultT], BatchFailure | None]
CancelEscalationCallback = Callable[[], None]


def _validate_worker_limit(value: int, *, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer.")
    if not MIN_BATCH_WORKERS <= value <= MAX_BATCH_WORKERS:
        raise ValueError(
            f"{name} must be between {MIN_BATCH_WORKERS} and {MAX_BATCH_WORKERS}."
        )
    return value


def _classify_error(error: Exception) -> BatchFailure:
    cancelled = isinstance(error, RequestCancelledError)
    reason_code = str(
        ("request_cancelled" if cancelled else None)
        or getattr(error, "code", None)
        or getattr(error, "status", None)
        or getattr(error, "error_category", None)
        or ERROR
    )
    retry_after_value = getattr(error, "retry_after_seconds", None)
    retry_after_seconds = (
        float(retry_after_value)
        if isinstance(retry_after_value, (int, float))
        and not isinstance(retry_after_value, bool)
        else None
    )
    http_status = getattr(error, "status_code", None)
    rate_limited = (
        reason_code == RATE_LIMITED
        or http_status == 429
        or retry_after_seconds is not None
    )
    return BatchFailure(
        reason_code=reason_code,
        message=str(error),
        retry_after_seconds=retry_after_seconds,
        rate_limited=rate_limited,
        cancelled=cancelled,
    )


def _status_for_failure(failure: BatchFailure) -> BatchItemStatus:
    if failure.cancelled:
        return BatchItemStatus.CANCELLED
    if failure.rate_limited:
        return BatchItemStatus.RATE_LIMITED
    return BatchItemStatus.FAILED


def _worker_result(
    future: Future[ResultT],
    item: ItemT,
    index: int,
    submitted_at: float,
    classify: ResultClassifier[ResultT] | None,
) -> BatchItemResult[ItemT, ResultT]:
    value = None
    error = None
    try:
        value = future.result()
        failure = classify(value) if classify else None
    except Exception as exc:
        error = exc
        failure = _classify_error(exc)
    return BatchItemResult(
        index=index,
        item=item,
        status=_status_for_failure(failure) if failure else BatchItemStatus.SUCCEEDED,
        value=value,
        failure=failure,
        error=error,
        submitted_at=submitted_at,
    )


def _unscheduled_failure(cancelled: bool, blocked: BatchFailure | None) -> BatchFailure:
    if cancelled:
        return BatchFailure(
            "request_cancelled",
            "Item was not scheduled because the batch was cancelled.",
            cancelled=True,
        )
    if blocked:
        if not blocked.rate_limited:
            return blocked
        return BatchFailure(
            blocked.reason_code,
            "Item was not scheduled because its provider/resource lane was rate limited.",
            retry_after_seconds=blocked.retry_after_seconds,
            rate_limited=True,
        )
    return BatchFailure(
        "batch_paused", "Item was not scheduled because the batch was paused."
    )


def run_batch(
    items: Sequence[ItemT],
    worker: Callable[[ItemT], ResultT],
    *,
    max_workers: int = 1,
    lane_key: Callable[[ItemT], LaneKey] | None = None,
    lane_limits: LaneLimit | None = None,
    retain_payload: bool = True,
    completion_callback: CompletionCallback[ItemT, ResultT] | None = None,
    cancel_event: threading.Event | None = None,
    pause_event: threading.Event | None = None,
    item_cancel_check: Callable[[ItemT], bool] | None = None,
    result_classifier: ResultClassifier[ResultT] | None = None,
    lane_pause: Callable[[BatchItemResult[ItemT, ResultT]], BatchFailure | None]
    | None = None,
    cancel_grace_period_seconds: float = 10.0,
    cancel_escalation_callback: CancelEscalationCallback | None = None,
) -> BatchRunResult[ItemT, ResultT]:
    """Run workers with bounded concurrency, preserving input and completion order."""
    _validate_worker_limit(max_workers, name="max_workers")
    if (
        not math.isfinite(cancel_grace_period_seconds)
        or cancel_grace_period_seconds < 0
    ):
        raise ValueError(
            "cancel_grace_period_seconds must be a finite, non-negative number."
        )

    cancel = cancel_event or threading.Event()
    pause = pause_event or threading.Event()

    values = tuple(items)
    lanes = tuple(lane_key(item) if lane_key else None for item in values)
    remaining = OrderedDict.fromkeys(range(len(values)))
    queues: dict[LaneKey, OrderedDict[int, None]] = {}
    limits: dict[LaneKey, int] = {}
    if lane_limits:
        for index, lane in enumerate(lanes):
            if lane not in queues:
                queues[lane] = OrderedDict()
                limits[lane] = _validate_worker_limit(
                    lane_limits(lane), name=f"lane limit for {lane!r}"
                )
            queues[lane][index] = None
    results: dict[int, BatchItemResult[ItemT, ResultT]] = {}
    pending: dict[Future[ResultT], tuple[int, float]] = {}
    in_flight: Counter[LaneKey] = Counter()
    blocked: dict[LaneKey, BatchFailure] = {}
    callback_failures: list[BatchCallbackFailure] = []
    slots = ExecutionSlots(max_workers)
    cancel_started: float | None = None
    escalated_at: float | None = None

    def record(result: BatchItemResult[ItemT, ResultT]) -> None:
        results[result.index] = (
            result if retain_payload else replace(result, value=None, error=None)
        )
        if completion_callback:
            try:
                completion_callback(result)
            except Exception as exc:
                callback_failures.append(
                    BatchCallbackFailure("completion", result.index, str(exc))
                )

    def record_failure(
        index: int,
        status: BatchItemStatus,
        failure: BatchFailure,
        submitted_at: float | None = None,
    ) -> None:
        record(
            BatchItemResult(
                index=index,
                item=values[index],
                status=status,
                value=None,
                failure=failure,
                error=None,
                submitted_at=submitted_at,
            )
        )

    def dispatch() -> None:
        if item_cancel_check:
            for index in tuple(remaining):
                if item_cancel_check(values[index]):
                    del remaining[index]
                    if lane_limits:
                        del queues[lanes[index]][index]
                    record_failure(
                        index,
                        BatchItemStatus.CANCELLED,
                        BatchFailure(
                            "request_cancelled",
                            "Request cancelled while queued.",
                            cancelled=True,
                        ),
                    )
        while (
            remaining
            and not cancel.is_set()
            and not pause.is_set()
            and len(pending) - slots.waiting < max_workers
        ):
            # A profile waiter gives up its global slot but retains its lane.
            if lane_limits:
                index = min(
                    (
                        next(iter(queue))
                        for key, queue in queues.items()
                        if queue and key not in blocked and in_flight[key] < limits[key]
                    ),
                    default=-1,
                )
            else:
                index = next((i for i in remaining if lanes[i] not in blocked), -1)
            if index < 0:
                return
            lane = lanes[index]
            del remaining[index]
            if lane_limits:
                del queues[lane][index]
            submitted_at = time.monotonic()
            future = executor.submit(
                copy_context().run, slots.run, worker, values[index]
            )
            pending[future] = index, submitted_at
            in_flight[lane] += 1

    def escalate() -> None:
        nonlocal escalated_at
        escalated_at = time.monotonic()
        if cancel_escalation_callback:
            try:
                cancel_escalation_callback()
            except Exception as exc:
                callback_failures.append(
                    BatchCallbackFailure("cancel_escalation", -1, str(exc))
                )

    # Waiters keep their thread and browser context. ExecutionSlots bounds active work.
    executor = ThreadPoolExecutor(
        max_workers=max(1, len(values)), thread_name_prefix="paper-fetch-batch"
    )
    isolated = False
    try:
        while True:
            dispatch()
            if not pending:
                break
            if cancel.is_set() and escalated_at is None:
                now = time.monotonic()
                if cancel_started is None:
                    cancel_started = now
                if now - cancel_started >= cancel_grace_period_seconds:
                    escalate()
            done, _ = wait(pending, timeout=_POLL_SECONDS, return_when=FIRST_COMPLETED)
            if (
                not done
                and item_cancel_check is None
                and escalated_at is not None
                and time.monotonic() - escalated_at >= _POLL_SECONDS
            ):
                isolated = True
                for future, (index, submitted_at) in pending.items():
                    future.cancel()
                    record_failure(
                        index,
                        BatchItemStatus.CANCELLED,
                        BatchFailure(
                            "request_cancelled",
                            "Batch worker did not converge within the cancellation grace period and was isolated from further commits.",
                            cancelled=True,
                        ),
                        submitted_at,
                    )
                break
            for future in done:
                index, submitted_at = pending.pop(future)
                key = lanes[index]
                in_flight[key] -= 1
                result = _worker_result(
                    future, values[index], index, submitted_at, result_classifier
                )
                if (
                    result.status is BatchItemStatus.CANCELLED
                    and item_cancel_check is None
                ):
                    cancel.set()
                failure = result.failure
                if failure and failure.rate_limited:
                    previous = blocked.get(key)
                    if previous is None or (failure.retry_after_seconds or 0) > (
                        previous.retry_after_seconds or 0
                    ):
                        blocked[key] = failure
                elif (
                    lane_pause and key not in blocked and (reason := lane_pause(result))
                ):
                    blocked[key] = reason
                record(result)
    except KeyboardInterrupt:
        cancel.set()
        if pending and wait(pending, timeout=cancel_grace_period_seconds).not_done:
            isolated = True
            if escalated_at is None:
                escalate()
        raise
    finally:
        executor.shutdown(wait=not isolated, cancel_futures=isolated)

    for index in remaining:
        record_failure(
            index,
            BatchItemStatus.NOT_SCHEDULED,
            _unscheduled_failure(cancel.is_set(), blocked.get(lanes[index])),
        )
    return BatchRunResult(
        results=tuple(results[index] for index in range(len(values))),
        callback_failures=tuple(callback_failures),
        stopped=pause.is_set(),
        cancelled=cancel.is_set(),
    )

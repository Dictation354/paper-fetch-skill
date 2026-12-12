"""Request ownership and logical-result fan-out shared by CLI batches."""

from __future__ import annotations

import copy
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Generic, TypeVar

from ..http.transport import request_cancel_check
from ..runtime import BatchProviderState, RuntimeContext
from .batch_routing import (
    _BatchRoutingItem,
    deduplicate_batch_items,
    fanout_batch_items,
    provider_lane_limit,
    resolve_batch_item_routing,
)
from .batch_runner import (
    BatchCompletionEvent,
    BatchFailure,
    BatchItemResult,
    BatchItemStatus,
    BatchRunResult,
    run_batch,
)

Item = TypeVar("Item", bound=_BatchRoutingItem)
Result = TypeVar("Result")


@dataclass(frozen=True, slots=True)
class CliBatchItem:
    """One 1-based CLI input plus its statically inferred scheduling lane."""

    index: int
    query: str
    lane_key: str
    attempt: int = 1
    canonical_doi: str | None = None


def resolve_batch_identity(
    item: CliBatchItem,
    *,
    context: RuntimeContext,
    resolver: Callable[..., Any],
) -> CliBatchItem:
    token = request_cancel_check.set(context.cancel_check)
    try:
        context.raise_if_cancelled()
        context.report_progress("stage", stage="identity")
        resolved = resolve_batch_item_routing(item, context=context, resolver=resolver)
        context.raise_if_cancelled()
        return resolved
    finally:
        context.close_browser_for_current_thread()
        request_cancel_check.reset(token)


class BatchExecutionSession(Generic[Item]):
    """Share preparation/transport while keeping every logical request isolated."""

    def __init__(
        self,
        root: RuntimeContext,
        items: list[Item],
        *,
        asset_profile: str | None = None,
        cancelled: Callable[[int], bool] | None = None,
        report: Callable[..., None] | None = None,
        share_navigation: bool = False,
        download_dir_for_item: Callable[[Item], Path] | None = None,
    ):
        self.root = root
        self.auth_failures: dict[Path, Exception] = {}
        self.providers = BatchProviderState() if share_navigation else None
        self.report = report
        self._timing_lock = threading.Lock()
        self.timing = dict(
            profile_queue_seconds=0.0,
            scheduler_queue_seconds=0.0,
            browser_execution_seconds=0.0,
            browser_startup_seconds=0.0,
        )
        self.duplicates: dict[int, tuple[Item, ...]] = {}
        self.cancelled = cancelled

        def cancellation(item: Item) -> Callable[[], bool]:
            return lambda: self.group_cancelled(item)

        self.contexts = {
            item.index: root.new_request_context(
                download_dir=download_dir_for_item(item)
                if download_dir_for_item
                else root.download_dir,
                asset_profile=asset_profile,
                batch_providers=self.providers,
                progress_callback=self._reporter(item) if report else None,
                cancel_check=cancellation(item)
                if cancelled is not None
                else root.cancel_check,
            )
            for item in items
        }

    def _reporter(self, item: Item) -> Callable[[str, dict[str, Any]], None]:
        def observe(event: str, data: dict[str, Any]) -> None:
            with self._timing_lock:
                if data.get("stage") in {"executing_browser", "profile_wait_finished"}:
                    self.timing["profile_queue_seconds"] += data["queue_seconds"]
                    self.timing["scheduler_queue_seconds"] += data.get(
                        "slot_queue_seconds", 0.0
                    )
                elif data.get("stage") == "browser_finished":
                    self.timing["browser_execution_seconds"] += data[
                        "execution_seconds"
                    ]
                    self.timing["browser_startup_seconds"] += data.get(
                        "browser_startup_seconds", 0.0
                    )
            assert self.report
            for member in fanout_batch_items(item, self.duplicates):
                if not self.cancelled or not self.cancelled(member.index):
                    self.report(event, member.index, **data)

        return observe

    def execute(
        self,
        items: list[Item],
        *,
        resolve: Callable[[Item], Item],
        fetch: Callable[[Item], Result],
        classify: Callable[[Result], BatchFailure | None],
        complete: Callable[[BatchItemResult[Item, Result]], None],
        max_workers: int,
        cancel_event: threading.Event,
        pause_event: threading.Event,
        controlled: bool,
    ) -> dict[str, float]:
        """Resolve, group, then fan out logical results in observed completion order."""

        def identity_done(event: BatchCompletionEvent[Item, Item]) -> None:
            result = event.result
            if result.status is BatchItemStatus.CANCELLED:
                complete(
                    BatchItemResult(
                        index=result.index,
                        item=result.item,
                        lane_key=result.lane_key,
                        status=result.status,
                        value=None,
                        failure=result.failure,
                        error=result.error,
                        submitted_at=result.submitted_at,
                        finished_at=result.finished_at,
                    )
                )

        def finished(event: BatchCompletionEvent[Item, Result]) -> None:
            for result in self.fanout(event.result):
                complete(result)

        def cancelled(item: Item) -> bool:
            return self.contexts[item.index].cancelled

        identity_start = time.monotonic()
        resolved = self.resolve_all(
            items,
            resolve,
            max_workers=max_workers,
            completion_callback=identity_done,
            cancel_event=cancel_event,
            pause_event=pause_event,
            item_cancel_check=cancelled if controlled else None,
            cancel_escalation_callback=self.fence,
        )
        owners, _ = self.group(
            [
                r.value if r.value is not None else r.item
                for r in resolved.results
                if r.status is not BatchItemStatus.CANCELLED
            ]
        )
        if self.report:
            for owner in owners:
                for item in fanout_batch_items(owner, self.duplicates):
                    self.report("stage", item.index, stage="queued")
        fetch_start = time.monotonic()
        fetched = run_batch(
            owners,
            fetch,
            max_workers=max_workers,
            lane_key=lambda item: item.lane_key,
            lane_limits=lambda lane: provider_lane_limit(
                lane, global_limit=max_workers
            ),
            completion_callback=finished,
            result_classifier=classify,
            cancel_event=cancel_event,
            pause_event=pause_event,
            item_cancel_check=cancelled if controlled else None,
            cancel_escalation_callback=self.fence,
        )
        duplicate_indexes = {
            item.index for group in self.duplicates.values() for item in group
        }
        for batch, queued in ((resolved, identity_start), (fetched, fetch_start)):
            for failure in batch.callback_failures:
                raise RuntimeError(failure.message)
            self.timing["scheduler_queue_seconds"] += sum(
                r.submitted_at - queued
                for r in batch.results
                if r.submitted_at is not None and r.item.index not in duplicate_indexes
            )
        return self.timing

    def group_cancelled(self, item: Item) -> bool:
        return bool(
            self.cancelled
            and all(
                self.cancelled(member.index)
                for member in fanout_batch_items(item, self.duplicates)
            )
        )

    def resolve(self, item: Item, resolver: Callable[..., Any]) -> Item:
        return resolve_batch_item_routing(
            item, context=self.contexts[item.index], resolver=resolver
        )

    @staticmethod
    def resolve_all(
        items: list[Item],
        worker: Callable[[Item], Item],
        *,
        max_workers: int,
        **options: Any,
    ) -> BatchRunResult[Item, Item]:
        return run_batch(
            items,
            worker,
            max_workers=max_workers,
            lane_key=lambda item: f"resolve:{item.index}",
            **options,
        )

    def group(
        self, items: list[Item]
    ) -> tuple[list[Item], dict[int, tuple[Item, ...]]]:
        representatives, self.duplicates = deduplicate_batch_items(items)
        return representatives, self.duplicates

    def fanout(
        self, result: BatchItemResult[Item, Result]
    ) -> Iterator[BatchItemResult[Item, Result]]:
        for position, item in enumerate(
            fanout_batch_items(result.item, self.duplicates)
        ):
            value = result.value
            if position and value is not None:
                with suppress(Exception):
                    value = copy.deepcopy(value)
            yield replace(result, item=item, lane_key=item.lane_key, value=value)

    def fence(self) -> None:
        for context in self.contexts.values():
            context.fence_commits()

    def close(self) -> None:
        for context in self.contexts.values():
            context.close()

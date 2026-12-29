"""Request ownership and logical-result fan-out shared by CLI batches."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any, TypeVar, cast

from ..http.transport import request_cancel_check
from ..runtime import BatchProviderState, RuntimeContext
from .batch_routing import (
    GENERIC_BATCH_LANE,
    CliBatchItem,
    deduplicate_batch_items,
    fanout_batch_items,
    provider_lane_limit,
    resolve_batch_item_routing,
)
from .batch_runner import (
    BatchFailure,
    BatchItemResult,
    BatchItemStatus,
    run_batch,
)

Result = TypeVar("Result")


class BatchExecutionSession:
    """Own request contexts for identity resolution and deduplicated fetches."""

    def __init__(
        self,
        root: RuntimeContext,
        *,
        asset_profile: str | None = None,
        cancelled: Callable[[int], bool] | None = None,
        report: Callable[..., None] | None = None,
        share_navigation: bool = False,
        download_dir_for_item: Callable[[CliBatchItem], Path] | None = None,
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
        self.duplicates: dict[int, tuple[CliBatchItem, ...]] = {}
        self.cancelled = cancelled

        self._asset_profile = asset_profile
        self._download_dir_for_item = download_dir_for_item
        self._contexts: dict[int, RuntimeContext] = {}

    def _context_for(self, item: CliBatchItem) -> RuntimeContext:
        # Each index has one worker per phase. Fetch starts after resolution,
        # so a representative can reuse the cache primed by its resolver.
        context = self._contexts.get(item.index)
        if context is None:
            context = self.root.new_request_context(
                download_dir=self._download_dir_for_item(item)
                if self._download_dir_for_item
                else self.root.download_dir,
                asset_profile=self._asset_profile,
                batch_providers=self.providers,
                progress_callback=self._reporter(item) if self.report else None,
                cancel_check=(lambda: self.group_cancelled(item))
                if self.cancelled is not None
                else self.root.cancel_check,
            )
            self._contexts[item.index] = context
        return context

    def _reporter(self, item: CliBatchItem) -> Callable[[str, dict[str, Any]], None]:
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
        items: list[CliBatchItem],
        *,
        fetch: Callable[[CliBatchItem, RuntimeContext], Result],
        classify: Callable[[Result], BatchFailure | None],
        complete: Callable[[BatchItemResult[CliBatchItem, Result]], None],
        max_workers: int,
        cancel_event: threading.Event,
        pause_event: threading.Event,
        controlled: bool,
        lane_pause: Callable[
            [BatchItemResult[CliBatchItem, Result]], BatchFailure | None
        ]
        | None = None,
    ) -> dict[str, float]:
        """Resolve, group, then fan out logical results in observed completion order."""

        def resolve(item: CliBatchItem) -> CliBatchItem:
            context = self._context_for(item)
            token = request_cancel_check.set(context.cancel_check)
            try:
                context.raise_if_cancelled()
                context.report_progress("stage", stage="identity")
                resolved = resolve_batch_item_routing(item, context=context)
                context.raise_if_cancelled()
                return resolved
            finally:
                context.close_browser_for_current_thread()
                request_cancel_check.reset(token)

        def identity_done(result: BatchItemResult[CliBatchItem, CliBatchItem]) -> None:
            if result.status is BatchItemStatus.CANCELLED:
                # A cancelled identity has no value to convert to a fetch result.
                complete(cast(BatchItemResult[CliBatchItem, Result], result))

        def finished(owner: BatchItemResult[CliBatchItem, Result]) -> None:
            # Delivery reads the same outcome but commits each input independently.
            for item in fanout_batch_items(owner.item, self.duplicates):
                complete(replace(owner, item=item))

        unresolved = [item for item in items if item.lane_key == GENERIC_BATCH_LANE]
        by_index = {item.index: item for item in items}
        if unresolved:
            identity_start = time.monotonic()
            resolved = run_batch(
                unresolved,
                resolve,
                lane_key=lambda item: f"resolve:{item.index}",
                max_workers=max_workers,
                completion_callback=identity_done,
                cancel_event=cancel_event,
                pause_event=pause_event,
                item_cancel_check=self.group_cancelled if controlled else None,
                cancel_escalation_callback=self.fence,
            )
            for failure in resolved.callback_failures:
                raise RuntimeError(failure.message)
            for result in resolved.results:
                if result.submitted_at is not None:
                    self.timing["scheduler_queue_seconds"] += (
                        result.submitted_at - identity_start
                    )
                if result.status is BatchItemStatus.CANCELLED:
                    del by_index[result.item.index]
                elif result.value is not None:
                    by_index[result.item.index] = result.value

        # Keep cancelled inputs independent for the scheduler's terminal delivery.
        active: list[CliBatchItem] = []
        cancelled: list[CliBatchItem] = []
        for item in by_index.values():
            if controlled and self.group_cancelled(item):
                cancelled.append(item)
            else:
                active.append(item)
        owners, self.duplicates = deduplicate_batch_items(active)
        owners.extend(cancelled)
        duplicate_indexes = {
            item.index for group in self.duplicates.values() for item in group
        }
        for index in duplicate_indexes:
            if context := self._contexts.pop(index, None):
                context.close()
        if self.report:
            for owner in owners:
                for item in fanout_batch_items(owner, self.duplicates):
                    self.report("stage", item.index, stage="queued")
        fetch_start = time.monotonic()
        fetched = run_batch(
            owners,
            lambda item: fetch(item, self._context_for(item)),
            max_workers=max_workers,
            lane_key=lambda item: item.lane_key,
            lane_limits=lambda lane: provider_lane_limit(
                lane, global_limit=max_workers
            ),
            completion_callback=finished,
            retain_payload=False,
            result_classifier=classify,
            lane_pause=lane_pause,
            cancel_event=cancel_event,
            pause_event=pause_event,
            item_cancel_check=self.group_cancelled if controlled else None,
            cancel_escalation_callback=self.fence,
        )
        for failure in fetched.callback_failures:
            raise RuntimeError(failure.message)
        self.timing["scheduler_queue_seconds"] += sum(
            r.submitted_at - fetch_start
            for r in fetched.results
            if r.submitted_at is not None
        )
        return self.timing

    def group_cancelled(self, item: CliBatchItem) -> bool:
        return bool(
            self.cancelled
            and all(
                self.cancelled(member.index)
                for member in fanout_batch_items(item, self.duplicates)
            )
        )

    def fence(self) -> None:
        for context in tuple(self._contexts.values()):
            context.fence_commits()

    def close(self) -> None:
        for context in tuple(self._contexts.values()):
            context.close()

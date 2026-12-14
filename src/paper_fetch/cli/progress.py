"""CLI progress reporting and cooperative pause and cancellation channels."""

from __future__ import annotations

import contextlib
import json
import signal
import sys
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from pathlib import Path
from typing import Any
from uuid import UUID

from ..manifest import ManifestRecord
from ..manifest_writer import serialize_manifest_record
from ..models.tokens import TRUNCATION_WARNING


def _terminal_scope(acceptance: dict[str, Any]) -> str:
    if acceptance.get("target") != "supplementary":
        content = acceptance["content"]
        if content["has_fulltext"]:
            return "fulltext"
        return "abstract_only" if content["has_abstract"] else "metadata_only"

    materials = acceptance["asset"].get("supplementary")
    if not materials or (not materials["discovered"] and not materials["failed"]):
        return "supplementary"
    if materials["operation"] == "index":
        return f"supplementary operation=index discovered={materials['discovered']}"
    scope = f"supplementary assets={materials['local']}/{materials['discovered']}"
    if materials["failed"]:
        scope += f" failed={materials['failed']}"
    return scope


class FetchProgress:
    """CLI JSONL/text events and the opt-in stdin control channel (protocol 1)."""

    def __init__(
        self,
        mode: str,
        run_id: UUID,
        count: int,
        *,
        receipt_dir: Path | None = None,
        batch: bool = False,
    ) -> None:
        self.mode = (
            ("text" if sys.stderr.isatty() else "none") if mode == "auto" else mode
        )
        self.run_id = str(run_id)
        self.cancel_all = threading.Event()
        self.pause_event = threading.Event() if batch else None
        self.cancelled: set[int] = set()
        self.terminal: dict[int, ManifestRecord] = {}
        self._delivering: dict[int, Future[ManifestRecord]] = {}
        self._deferred: dict[int, int] = {}
        self.count = count
        # Control and completion must agree on exactly one terminal outcome.
        # The same lock keeps concurrent stderr events whole and flushed.
        self.lock = threading.RLock()
        self.last_assets: dict[int, float] = {}
        self.receipt_dir = receipt_dir

    def start(self) -> None:
        self.emit("run_started", 0, total=self.count)
        for index in range(1, self.count + 1):
            self.emit("stage", index, stage="queued")

    def emit(self, event: str, index: int, **data: Any) -> None:
        with self.lock:
            if index in self.terminal and event not in {"terminal", "cancel_response"}:
                return
            if self.mode == "jsonl":
                sys.stderr.write(
                    json.dumps(
                        {
                            "paper_fetch_progress": True,
                            "protocol_version": 1,
                            "run_id": self.run_id,
                            "index": index,
                            "type": event,
                            **data,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                sys.stderr.flush()
            elif self.mode == "text":
                if event == "assets":
                    current = time.monotonic()
                    counts = data["counts"]
                    if current - self.last_assets.get(index, 0) < 0.2:
                        return
                    self.last_assets[index] = current
                    detail = ", ".join(
                        f"{c['kind']} {c['completed']}/{c['total'] if c['total'] is not None else '?'} (failed {c['failed']})"
                        for c in counts
                    )
                elif event == "transfer":
                    total = (
                        data["bytes_total"] if data["bytes_total"] is not None else "?"
                    )
                    detail = (
                        f"{data['stage']} {data['url']} "
                        f"{data['bytes_downloaded']}/{total} bytes ({data['status']})"
                    )
                elif event == "terminal":
                    record = data["record"]
                    acceptance = record["acceptance"]
                    scope = _terminal_scope(acceptance)
                    detail = f"{record['record_status']} acceptance={acceptance['overall']} scope={scope}"
                    if TRUNCATION_WARNING in record["warnings"]:
                        detail += " truncated"
                    if record.get("error"):
                        detail += ": " + str(record["error"].get("reason", ""))
                else:
                    detail = str(data.get("stage") or data.get("status") or event)
                    if event == "run_started" and self.receipt_dir is not None:
                        detail += f" receipts={self.receipt_dir}"
                    if detail in {"executing_browser", "browser_finished"}:
                        if "queue_seconds" in data:
                            detail += f" queue={data['queue_seconds']:.3f}s"
                        if "execution_seconds" in data:
                            detail += f" execution={data['execution_seconds']:.3f}s"
                        if "browser_startup_seconds" in data:
                            detail += f" startup={data['browser_startup_seconds']:.3f}s"
                    if event == "run_finished":
                        detail += (
                            f" scheduler={data['scheduler_queue_seconds']:.3f}s"
                            f" profile={data['profile_queue_seconds']:.3f}s"
                            f" startup={data['browser_startup_seconds']:.3f}s"
                            f" browser={data['browser_execution_seconds']:.3f}s"
                        )
                print(
                    f"[{index}/{self.count}] {detail}",
                    file=sys.stderr,
                    flush=True,
                )

    def is_cancelled(self, index: int) -> bool:
        with self.lock:
            return self.cancel_all.is_set() or index in self.cancelled

    def complete(
        self, index: int, build: Callable[[bool], ManifestRecord]
    ) -> ManifestRecord:
        with self.lock:
            if index in self.terminal:
                return self.terminal[index]
            pending = self._delivering.get(index)
            if pending is None:
                future: Future[ManifestRecord] = Future()
                self._delivering[index] = future
                cancelled = self.is_cancelled(index)
        if pending is not None:
            return pending.result()
        try:
            record = build(cancelled)
            payload = json.loads(serialize_manifest_record(record))
        except BaseException as exc:
            with self.lock:
                del self._delivering[index]
                future.set_exception(exc)
            raise
        with self.lock:
            del self._delivering[index]
            self.terminal[index] = record
            future.set_result(record)
            self.emit("terminal", index, record=payload)
            for _ in range(self._deferred.pop(index, 0)):
                self.emit("cancel_response", index, status="already_finished")
        return record

    def control(self, value: object) -> None:
        with self.lock:
            if not isinstance(value, dict):
                self.emit("cancel_response", 0, status="invalid_command")
                return
            index = value.get("index")
            command = value.get("command")
            pause = command == "pause"
            response = "pause_response" if pause else "cancel_response"
            if (
                type(value.get("protocol_version")) is not int
                or value.get("protocol_version") != 1
                or "index" not in value
                or command not in ("cancel", "pause")
                or (pause and (index is not None or self.pause_event is None))
                or (
                    index is not None
                    and (type(index) is not int or not 1 <= index <= self.count)
                )
            ):
                self.emit(response, 0, status="invalid_command")
                return
            if value.get("run_id") != self.run_id:
                self.emit(response, index or 0, status="stale_run")
                return
            if index in self.terminal or len(self.terminal) == self.count:
                self.emit(response, index or 0, status="already_finished")
                return
            if pause:
                assert self.pause_event is not None
                if self.cancel_all.is_set():
                    self.emit(response, 0, status="cancelling")
                else:
                    self.pause_event.set()
                    self.emit(response, 0, status="pausing")
                return
            if index in self._delivering:
                self._deferred[index] = self._deferred.get(index, 0) + 1
                return
            if index is None:
                self.cancel_all.set()
            else:
                self.cancelled.add(index)
            self.emit("cancel_response", index or 0, status="cancelling")

    def read_control(self) -> None:
        try:
            discarding = False
            for line in iter(lambda: sys.stdin.readline(16_385), ""):
                if len(line) > 16_384 or discarding:
                    if not discarding:
                        self.emit("cancel_response", 0, status="invalid_command")
                    discarding = not line.endswith("\n")
                    continue
                try:
                    self.control(json.loads(line))
                except (ValueError, TypeError):
                    self.emit("cancel_response", 0, status="invalid_command")
        except OSError:
            pass
        finally:
            with self.lock:
                if (
                    len(self.terminal) != self.count
                    and not self.cancel_all.is_set()
                    and not (self.pause_event is not None and self.pause_event.is_set())
                ):
                    self.cancel_all.set()
                    self.emit("control_closed", 0, status="cancelling")

    def start_control(self) -> None:
        threading.Thread(
            target=self.read_control, name="paper-fetch-control", daemon=True
        ).start()


@contextlib.contextmanager
def _cooperative_batch_cancel(
    cancel_event: threading.Event,
    close_active_contexts: Callable[[], None],
    *,
    pause_event: threading.Event | None = None,
) -> Iterator[None]:
    if threading.current_thread() is not threading.main_thread() or not hasattr(
        signal, "SIGINT"
    ):
        yield
        return

    signals = [signal.SIGINT]
    if hasattr(signal, "SIGTERM"):
        signals.append(signal.SIGTERM)
    pause_signal = (
        getattr(signal, "SIGUSR1", None)
        if pause_event is not None and sys.platform in {"linux", "darwin"}
        else None
    )
    if pause_signal is not None:
        signals.append(pause_signal)
    previous_handlers = {number: signal.getsignal(number) for number in signals}

    def handle_interrupt(signum: int, _frame: Any) -> None:
        if signum == pause_signal and pause_event is not None:
            pause_event.set()
            return
        if cancel_event.is_set():
            close_active_contexts()
            raise KeyboardInterrupt
        cancel_event.set()
        print(
            "Cancellation requested; waiting for active batch workers to stop. "
            "Press Ctrl-C again to force browser shutdown.",
            file=sys.stderr,
        )

    for number in signals:
        signal.signal(number, handle_interrupt)
    try:
        yield
    finally:
        for number, handler in previous_handlers.items():
            signal.signal(number, handler)

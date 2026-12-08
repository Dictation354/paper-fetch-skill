"""Validated byte-range transfers sharing the publisher's HTTP scheduler."""

from __future__ import annotations

import math
import os
import re
import shutil
import tempfile
from collections.abc import Callable, Mapping
from concurrent.futures import (
    FIRST_COMPLETED,
    CancelledError,
    Future,
    ThreadPoolExecutor,
    wait,
)
from contextlib import suppress
from contextvars import copy_context
from dataclasses import replace
from pathlib import Path
from threading import Event, Lock
from time import monotonic
from typing import Any

from .cache import redact_url_for_diagnostics
from .errors import (
    RequestCancelledError,
    RequestErrorCategory,
    RequestFailure,
    is_retryable_network_error,
)
from .retry import RetryDecision, is_transient_http_status
from .transport import (
    HttpStreamOptions,
    HttpTransport,
    buffered_retry_control,
    request_cancel_check,
    request_timeout_limit,
)

MIN_RANGE_BYTES = 4 * 1024 * 1024
LARGE_FILE_BYTES = 16 * 1024 * 1024
LARGE_FILE_SEGMENT_BYTES = 1024 * 1024
_STRONG_ETAG = re.compile(r'"[\x21\x23-\x7e\x80-\xff]*"')


def content_length(headers: Mapping[str, str]) -> int | None:
    value = headers.get("content-length", "")
    return (
        int(value)
        if value.isascii() and value.isdecimal() and len(value) <= 19
        else None
    )


class TransferProgress:
    def __init__(
        self,
        url: str,
        stage: str,
        report: Callable[..., None],
        *,
        rate_retries: int,
        transient_retries: int = 0,
    ) -> None:
        self._report = report
        self._lock = Lock()
        self._stage = stage
        self._started = monotonic()
        self._last_report = 0.0
        self._bytes = 0
        self._total: int | None = None
        self._mode = "single"
        self._rate_retries = rate_retries
        self._transient_attempts = 0
        self._transient_retries = transient_retries
        self.diagnostics: dict[str, Any] = {"url": redact_url_for_diagnostics(url)}

    def claim_rate_retry(self) -> bool:
        with self._lock:
            if self._rate_retries <= 0:
                return False
            self._rate_retries -= 1
            return True

    @property
    def transient_retries_left(self) -> int:
        return self._transient_retries - self._transient_attempts

    def transient_retry(
        self, failure: RequestFailure, *, backoff: float
    ) -> float | None:
        if not (
            is_retryable_network_error(failure)
            or is_transient_http_status(failure.status_code)
        ):
            return None
        with self._lock:
            if self.transient_retries_left <= 0:
                return None
            seconds = backoff * 2**self._transient_attempts
            self._transient_attempts += 1
            self.diagnostics.setdefault("retries", []).append(
                {
                    "reason": str(failure.error_category),
                    "status": failure.status_code,
                    "wait_seconds": seconds,
                }
            )
            return seconds

    def start(self, total: int | None, *, mode: str = "single") -> None:
        with self._lock:
            self._bytes, self._total, self._mode = 0, total, mode
            self._emit("started")

    def headers(self, headers: Mapping[str, str]) -> None:
        self.start(content_length(headers))

    def chunk(self, size: int) -> None:
        with self._lock:
            self._bytes += size
            if monotonic() - self._last_report >= 0.2:
                self._emit("transferring")

    def retry(self, decision: RetryDecision) -> None:
        with self._lock:
            self.diagnostics.setdefault("retries", []).append(
                {"reason": decision.kind, "wait_seconds": decision.wait_seconds}
            )

    def finish(self, status: str) -> None:
        with self._lock:
            self.diagnostics.update(
                status=status,
                downloaded_bytes=self._bytes,
                elapsed_ms=round((monotonic() - self._started) * 1000, 3),
            )
            self._emit(status)

    def _emit(self, status: str) -> None:
        self._last_report = monotonic()
        self._report(
            "transfer",
            stage=self._stage,
            url=self.diagnostics["url"],
            status=status,
            mode=self._mode,
            bytes_downloaded=self._bytes,
            bytes_total=self._total,
        )


class _RangeUnavailable(Exception):
    pass


class RangeDownloads:
    """One worker pool for HEAD, ranged GETs, and ordinary streams in a batch."""

    def __init__(
        self, executor: ThreadPoolExecutor, concurrency: int, *, parallel_files: int = 1
    ) -> None:
        self.executor = executor
        self.concurrency = concurrency
        self._remaining_files = parallel_files
        self._files_lock = Lock()

    def file_finished(self) -> None:
        with self._files_lock:
            self._remaining_files -= 1

    def _file_parallelism(self) -> int:
        with self._files_lock:
            return max(2, self.concurrency // max(1, self._remaining_files))

    def _submit(self, fn, *args, **kwargs):
        return self.executor.submit(copy_context().run, fn, *args, **kwargs)

    def single(self, transport, url, destination, *, headers, options):
        return self._submit(
            transport.stream_to_file,
            "GET",
            url,
            destination,
            headers=headers,
            options=options,
        ).result()

    def try_ranges(
        self,
        transport: HttpTransport,
        url: str,
        destination: Path,
        *,
        headers: Mapping[str, str],
        options: HttpStreamOptions,
        progress: TransferProgress,
    ) -> dict[str, Any] | None:
        probe_started = monotonic()
        parent_limit = request_timeout_limit.get()
        probe_deadline = probe_started + 10

        def probe_remaining():
            remaining = probe_deadline - monotonic()
            return remaining if parent_limit is None else min(remaining, parent_limit())

        range_headers = {
            k: v for k, v in headers.items() if k.lower() != "accept-encoding"
        }
        range_headers["Accept-Encoding"] = "identity"
        probe: dict[str, Any] = {"status": "unavailable"}
        progress.diagnostics["range_probe"] = probe
        timeout_token = request_timeout_limit.set(probe_remaining)
        retry_token = buffered_retry_control.set(
            (progress.claim_rate_retry, progress.retry)
        )
        try:
            response = self._submit(
                transport.request,
                "HEAD",
                url,
                headers=range_headers,
                timeout=10,
                retry_on_transient=False,
                request_policy=options.request_policy,
            ).result()
        except RequestFailure as exc:
            probe["status"] = exc.status_code or str(exc.error_category)
            if exc.status_code == 429:
                raise
            return None
        finally:
            buffered_retry_control.reset(retry_token)
            request_timeout_limit.reset(timeout_token)
            probe["elapsed_ms"] = round((monotonic() - probe_started) * 1000, 3)
        response_headers = response["headers"]
        size = content_length(response_headers)
        etag = response_headers.get("etag", "")
        if (
            response["status_code"] != 200
            or size is None
            or size < MIN_RANGE_BYTES
            or response_headers.get("accept-ranges", "").strip().lower() != "bytes"
            or response_headers.get("content-encoding", "identity").lower()
            != "identity"
            or _STRONG_ETAG.fullmatch(etag) is None
        ):
            return None

        probe.update(status="supported", size=size)
        if options.on_content_length is not None:
            options.on_content_length(size)
        progress.start(size, mode="range")
        # Large transfers should be able to finish individual segments before
        # an intermediary's connection lifetime expires.
        segment_bytes = math.ceil(size / self.concurrency)
        if size > LARGE_FILE_BYTES:
            segment_bytes = min(segment_bytes, LARGE_FILE_SEGMENT_BYTES)
        segment_count = math.ceil(size / segment_bytes)
        records: list[dict[str, Any]] = [{} for _ in range(segment_count)]
        progress.diagnostics["segments"] = records
        stop = Event()
        parent_cancel = request_cancel_check.get()
        backoff = (
            options.request_policy.transient_backoff_base_seconds
            if options.request_policy
            else 0.5
        )

        def fetch_segment(index: int, path: Path):
            start = index * segment_bytes
            end = min(start + segment_bytes, size) - 1
            expected_bytes = end - start + 1
            attempts: list[dict[str, Any]] = []
            record = records[index]
            record.update(start=start, end=end, status="cancelled", attempts=attempts)
            received = 0

            def validate(status: int, headers: Mapping[str, str]) -> None:
                if (
                    status != 206
                    or headers.get("content-range") != f"bytes {start}-{end}/{size}"
                    or headers.get("etag") != etag
                    or headers.get("content-encoding", "identity").lower() != "identity"
                    or (
                        headers.get("content-length") is not None
                        and content_length(headers) != expected_bytes
                    )
                ):
                    raise _RangeUnavailable("response_mismatch")

            def received_chunk(count: int) -> None:
                nonlocal received
                received += count
                if received > expected_bytes:
                    raise _RangeUnavailable("length_mismatch")
                progress.chunk(count)

            token = request_cancel_check.set(
                lambda: stop.is_set() or bool(parent_cancel and parent_cancel())
            )
            try:
                while True:
                    received = 0
                    status: int | str = "cancelled"
                    started = monotonic()
                    try:
                        part = transport.stream_to_file(
                            "GET",
                            url,
                            path,
                            headers={
                                **range_headers,
                                "Range": f"bytes={start}-{end}",
                                "If-Range": etag,
                            },
                            options=replace(
                                options,
                                retry_on_transient=False,
                                transient_retries=0,
                                on_content_length=None,
                                on_chunk=received_chunk,
                                validate_response=validate,
                                claim_rate_retry=progress.claim_rate_retry,
                                on_retry=progress.retry,
                            ),
                        )
                        if part["downloaded_bytes"] != expected_bytes:
                            path.unlink()
                            raise RequestFailure(
                                206,
                                "Range response ended before the declared byte count.",
                                error_category=RequestErrorCategory.CONNECTION_CLOSED,
                                retryable=True,
                            )
                        status = "ok"
                        return part
                    except RequestFailure as exc:
                        status = exc.status_code or str(exc.error_category)
                        if exc.status_code == 416:
                            raise _RangeUnavailable("range_unsatisfiable") from exc
                        delay = (
                            None
                            if transport.cancelled
                            else progress.transient_retry(exc, backoff=backoff)
                        )
                        if delay is None:
                            raise
                        progress.chunk(-received)
                        transport.sleep_with_cancel(delay)
                    except _RangeUnavailable as exc:
                        status = str(exc)
                        raise
                    finally:
                        attempt = {
                            "status": status,
                            "bytes": received,
                            "elapsed_ms": round((monotonic() - started) * 1000, 3),
                        }
                        attempts.append(attempt)
                        record.update(attempt)
            finally:
                request_cancel_check.reset(token)

        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(
            prefix=".paper-fetch-range-", dir=destination.parent
        ) as directory:
            parts = [Path(directory) / str(index) for index in range(segment_count)]
            work = iter(enumerate(parts))
            pending: dict[Future[dict[str, Any]], int] = {}
            first = None
            errors: list[Exception] = []

            def fill_slots() -> None:
                while len(pending) < self._file_parallelism() and (
                    item := next(work, None)
                ):
                    index, path = item
                    pending[self._submit(fetch_segment, index, path)] = index

            try:
                fill_slots()
                while pending:
                    done, _ = wait(pending, return_when=FIRST_COMPLETED)
                    for future in done:
                        index = pending.pop(future)
                        try:
                            response = future.result()
                            if index == 0:
                                first = response
                        except Exception as exc:
                            errors.append(exc)
                            stop.set()
                    if not errors:
                        fill_slots()
            finally:
                stop.set()
                # The staging directory belongs to the file until every worker exits.
                for future in pending:
                    future.cancel()
                    with suppress(CancelledError):
                        future.exception()
            if transport.cancelled:
                raise RequestCancelledError("Request cancelled.")
            for error in errors:
                if not isinstance(error, (_RangeUnavailable, RequestCancelledError)):
                    raise error
            if errors:
                progress.diagnostics["range_fallback"] = next(
                    str(error)
                    for error in errors
                    if isinstance(error, _RangeUnavailable)
                )
                return None
            assert first is not None
            output = destination.open("xb")
            try:
                with output:
                    for part in parts:
                        if transport.cancelled:
                            raise RequestCancelledError("Request cancelled.")
                        with part.open("rb") as stream:
                            shutil.copyfileobj(stream, output)
                    output.flush()
                    os.fsync(output.fileno())
                if options.on_chunk is not None:
                    options.on_chunk(size)
            except BaseException:
                destination.unlink(missing_ok=True)
                raise
            full_headers = dict(first["headers"])
            full_headers.pop("content-range", None)
            full_headers["content-length"] = str(size)
            return {
                **first,
                "status_code": 200,
                "headers": full_headers,
                "staging_path": str(destination),
                "downloaded_bytes": size,
                "compressed_bytes": size,
            }

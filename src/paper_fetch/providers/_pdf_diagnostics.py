"""PDF diagnostics."""

from __future__ import annotations

import contextlib
import os
import shutil
import time
import uuid
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from ..artifacts import ArtifactStore
from ..extraction.html.shared import html_text_snippet, html_title_snippet
from ..extraction.html.signals import detect_html_block
from ..http import (
    RequestCancelledError,
    diagnostic_url_payload,
    redact_text_for_diagnostics,
    redact_url_for_diagnostics,
)
from ..http.headers import header_value
from ..runtime import RuntimeContext
from ..utils import normalize_text
from ._pdf_common import (
    PdfFetchFailure,
    PdfFetchResult,
)
from ._pdf_request import PdfRequestContext, _remaining_pdf_timeout_seconds

MAX_PDF_FAILURE_ARTIFACTS = 5
MAX_PDF_FAILURE_SCREENSHOT_BYTES = 16 * 1024 * 1024


def _browser_response_metadata(
    response: Any | None,
) -> tuple[int | None, Mapping[str, Any]]:
    if response is None:
        return None, {}
    try:
        status = int(response.status)
    except (AttributeError, TypeError, ValueError):
        status = None
    return status, getattr(response, "headers", {}) or {}


def _capture_pdf_browser_failure(
    page: Any,
    artifact_dir: Path,
    html: str,
    attempt_index: int,
    request: PdfRequestContext,
    *,
    browser_budget_seconds: float,
) -> None:
    deadline = request.deadline_monotonic
    if deadline is None:
        return
    _remaining_pdf_timeout_seconds(
        request.runtime, deadline, maximum=browser_budget_seconds
    )
    _write_pdf_failure_html(
        artifact_dir,
        html.encode("utf-8", errors="replace"),
        context=request.runtime,
        attempt_index=attempt_index,
    )
    try:
        _remaining_pdf_timeout_seconds(request.runtime, deadline, maximum=5)
    except PdfFetchFailure:
        return
    with contextlib.suppress(Exception):
        if attempt_index >= MAX_PDF_FAILURE_ARTIFACTS:
            return
        canonical_screenshot = artifact_dir / "pdf.failure.png"
        screenshot_path = artifact_dir / f"pdf.failure.{attempt_index + 1:02d}.png"
        page.screenshot(path=str(screenshot_path), full_page=True)
        if screenshot_path.stat().st_size > MAX_PDF_FAILURE_SCREENSHOT_BYTES:
            screenshot_path.unlink(missing_ok=True)
            return
        if not canonical_screenshot.exists():
            staging = artifact_dir / f".pdf.failure.{uuid.uuid4().hex}.part"
            try:
                shutil.copyfile(screenshot_path, staging)
                with staging.open("rb+") as copied:
                    os.fsync(copied.fileno())
                runtime_store = (
                    request.runtime.artifact_store
                    if request.runtime is not None
                    else None
                )
                store = (
                    runtime_store
                    if isinstance(runtime_store, ArtifactStore)
                    else ArtifactStore.from_download_dir(artifact_dir.parent)
                )
                store.publish_staged_file(
                    staging, canonical_screenshot, overwrite=False
                )
            finally:
                staging.unlink(missing_ok=True)


def _with_timing_diagnostics(
    result: PdfFetchResult,
    *,
    budget_seconds: int | float,
    started_at: float,
    deadline: float,
    extra: Mapping[str, Any] | None = None,
) -> PdfFetchResult:
    return replace(
        result,
        diagnostics={
            **dict(result.diagnostics),
            **dict(extra or {}),
            "timeout_budget_ms": int(budget_seconds * 1000),
            "elapsed_ms": round((time.monotonic() - started_at) * 1000, 3),
            "remaining_ms": max(0, int((deadline - time.monotonic()) * 1000)),
        },
    )


def _pdf_failure_details_from_response(
    *,
    source_url: str,
    final_url: str,
    status: int | None,
    headers: Mapping[str, Any] | None,
    body: bytes | bytearray | None,
    error_category: str | None = None,
) -> dict[str, Any]:
    body_bytes = bytes(body or b"") if isinstance(body, bytes | bytearray) else b""
    title = html_title_snippet(body_bytes)
    summary = html_text_snippet(body_bytes)
    source_diag = diagnostic_url_payload(source_url)
    final_diag = diagnostic_url_payload(final_url)
    target_diag = diagnostic_url_payload(final_url or source_url)
    details: dict[str, Any] = {
        "candidate_url": redact_url_for_diagnostics(source_url),
        "source_url": redact_url_for_diagnostics(source_url),
        "final_url": redact_url_for_diagnostics(final_url),
        "candidate_url_sha256": source_diag.get("url_sha256"),
        "final_url_sha256": final_diag.get("url_sha256"),
        "host": target_diag.get("host"),
        "path": target_diag.get("path"),
        "status": status,
        "content_type": header_value(headers, "content-type"),
        "error_category": normalize_text(error_category),
        "title_snippet": redact_text_for_diagnostics(title),
        "body_snippet": redact_text_for_diagnostics(summary),
    }
    detected = detect_html_block(title, summary, status)
    if detected is not None:
        details["reason"] = detected.reason
        details["block_message"] = detected.message
    elif title or summary:
        lowered = normalize_text(f"{title} {summary}").lower()
        if "temporarily unavailable" in lowered or "temporary unavailable" in lowered:
            details["reason"] = "publisher_temporary_unavailable"
        elif "application performance management" in lowered or "apm" in lowered:
            details["reason"] = "publisher_access_challenge"
        else:
            details["reason"] = "non_pdf_html"
    return {key: value for key, value in details.items() if value not in (None, "")}


def _write_pdf_failure_html(
    artifact_dir: Path | None,
    body: bytes | bytearray | None,
    *,
    context: RuntimeContext | None = None,
    attempt_index: int | None = None,
) -> None:
    if artifact_dir is None or not isinstance(body, bytes | bytearray) or not body:
        return
    if context is not None:
        try:
            context.raise_if_cancelled()
            if (
                context.deadline_monotonic is not None
                and context.remaining_seconds() <= 0
            ):
                return
        except (RequestCancelledError, TimeoutError):
            return
    text = bytes(body).decode("utf-8", errors="replace")
    if "<html" not in text.lower() and "<!doctype html" not in text.lower():
        return
    with contextlib.suppress(OSError):
        artifact_dir.mkdir(parents=True, exist_ok=True)
        canonical_path = artifact_dir / "pdf.failure.html"
        if not canonical_path.exists():
            canonical_path.write_text(text, encoding="utf-8")
        if attempt_index is not None and 0 <= attempt_index < MAX_PDF_FAILURE_ARTIFACTS:
            (artifact_dir / f"pdf.failure.{attempt_index + 1:02d}.html").write_text(
                text, encoding="utf-8"
            )

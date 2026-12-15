"""PDF http."""

from __future__ import annotations

import contextlib
import math
import tempfile
import time
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ..config import resolve_asset_download_concurrency
from ..extraction.html.assets.requester import (
    cookie_header_for_url as _cookie_header_for_url,
)
from ..http import (
    DEFAULT_TRANSIENT_RETRIES,
    PDF_ACCEPT_HEADER,
    HttpRequestPolicy,
    HttpStreamOptions,
    HttpTransport,
    RequestErrorCategory,
    RequestFailure,
    provider_request_policy,
    redact_url_for_diagnostics,
)
from ..http.headers import header_value
from ..http.ranges import RangeDownloads, TransferProgress
from ..http.transport import (
    DEFAULT_RATE_LIMIT_RETRIES,
    buffered_read_progress,
    buffered_retry_control,
    request_cancel_check,
    request_timeout_limit,
)
from ..provider_catalog import compile_route_execution_policy_for_kind
from ..quality.access_boundary import (
    propagate_paywall,
    raise_for_api_entitlement,
    raise_for_paywall,
)
from ..runtime import RuntimeContext
from ..utils import normalize_text
from ._pdf_common import (
    PdfAssetProfile,
    PdfFetchFailure,
    PdfFetchResult,
    filename_from_headers,
    looks_like_pdf_payload,
    pdf_max_bytes,
)
from ._pdf_diagnostics import (
    _pdf_failure_details_from_response,
    _with_timing_diagnostics,
    _write_pdf_failure_html,
)
from ._pdf_request import (
    PdfRequestContext,
    _pdf_deadline,
    _pdf_timeout_failure,
    _remaining_pdf_timeout_seconds,
)
from ._pdf_response import _finalize_pdf_bytes_result


@dataclass(frozen=True)
class _PdfDirectRoutePolicy:
    provider_name: str | None
    route_name: str | None
    request_policy: HttpRequestPolicy


def _compile_pdf_direct_route_policy(
    request: PdfRequestContext, *, maximum_pdf_bytes: int
) -> _PdfDirectRoutePolicy:
    provider_name = normalize_text(request.provider_name).lower() or None
    route_name: str | None = None
    if provider_name:
        with contextlib.suppress(ValueError):
            route_name = compile_route_execution_policy_for_kind(
                provider_name, "pdf", prefer_transport="http"
            ).route
    generic_policy = HttpRequestPolicy(
        allowed_hosts=request.allowed_hosts,
        max_response_bytes=maximum_pdf_bytes,
        max_compressed_response_bytes=maximum_pdf_bytes,
        timeout_seconds=max(1, int(math.ceil(request.timeout_seconds))),
        retry_on_transient=True,
    )
    return _PdfDirectRoutePolicy(
        provider_name=provider_name,
        route_name=route_name,
        request_policy=(
            provider_request_policy(provider_name, route_name, base=generic_policy)
            if provider_name and route_name
            else generic_policy
        ),
    )


def _springer_pdf_response(
    transport: HttpTransport,
    url: str,
    *,
    headers: Mapping[str, str],
    policy: HttpRequestPolicy,
    deadline: float,
    maximum_bytes: int,
    context: RuntimeContext,
    progress: TransferProgress,
) -> dict[str, Any]:
    concurrency = resolve_asset_download_concurrency(context.env)
    timeout_token = request_timeout_limit.set(
        lambda: min(deadline - time.monotonic(), context.remaining_seconds())
    )
    parent_cancel = request_cancel_check.get()
    cancel_token = request_cancel_check.set(
        lambda: context.cancelled or bool(parent_cancel and parent_cancel())
    )
    try:
        if concurrency > 1 and isinstance(transport, HttpTransport):

            def check_size(size: int | None) -> None:
                if size is not None and size > maximum_bytes:
                    raise RequestFailure(
                        200,
                        "PDF response exceeded the configured PDF limit.",
                        url=redact_url_for_diagnostics(url),
                        error_category=RequestErrorCategory.RESPONSE_TOO_LARGE,
                    )

            with (
                ThreadPoolExecutor(max_workers=concurrency) as executor,
                tempfile.TemporaryDirectory(
                    prefix="paper-fetch-pdf-range-"
                ) as directory,
            ):
                destination = Path(directory) / "article.pdf"
                ranged = RangeDownloads(executor, concurrency).try_ranges(
                    transport,
                    url,
                    destination,
                    headers=headers,
                    options=HttpStreamOptions(
                        request_policy=policy, on_content_length=check_size
                    ),
                    progress=progress,
                )
                if ranged is not None:
                    return {**ranged, "body": destination.read_bytes()}
        progress_token = buffered_read_progress.set((progress.headers, progress.chunk))
        retry_token = buffered_retry_control.set(
            (progress.claim_rate_retry, progress.retry)
        )
        try:
            return transport.request(
                "GET",
                url,
                headers=headers,
                timeout=policy.timeout_seconds,
                retry_on_transient=True,
                request_policy=replace(
                    policy, transient_retries=progress.transient_retries_left
                ),
            )
        finally:
            buffered_retry_control.reset(retry_token)
            buffered_read_progress.reset(progress_token)
    finally:
        request_cancel_check.reset(cancel_token)
        request_timeout_limit.reset(timeout_token)


def fetch_pdf_over_http(
    transport: HttpTransport,
    candidate_urls: list[str],
    *,
    headers: Mapping[str, str] | None = None,
    artifact_dir: Path | None = None,
    asset_profile: PdfAssetProfile = "none",
    asset_output_dir: Path | None = None,
    allow_pdf_only: bool = False,
    browser_cookies: list[dict[str, Any]] | None = None,
    request: PdfRequestContext = PdfRequestContext(),
) -> PdfFetchResult:
    if not candidate_urls:
        raise PdfFetchFailure(
            "empty_pdf_attempts", "No PDF fallback candidates were attempted."
        )

    timeout = request.timeout_seconds
    context = request.runtime
    request_started_at = time.monotonic()
    request_deadline = (
        request.deadline_monotonic
        if request.deadline_monotonic is not None
        else _pdf_deadline(context, timeout)
    )
    request_headers = {"Accept": PDF_ACCEPT_HEADER, **dict(headers or {})}
    maximum_pdf_bytes = pdf_max_bytes()
    route_policy = _compile_pdf_direct_route_policy(
        request, maximum_pdf_bytes=maximum_pdf_bytes
    )
    last_failure: PdfFetchFailure | None = None
    timeout_details: Mapping[str, Any] | None = None
    download_ns = 0
    candidate_transfers: list[dict[str, Any]] = []
    springer = request.provider_name == "springer" and context is not None

    for attempt_index, url in enumerate(candidate_urls):
        if request.provider_name == "copernicus" and last_failure is not None:
            candidate_transfers.append(
                {
                    "code": last_failure.kind,
                    **{
                        key: last_failure.details[key]
                        for key in (
                            "status",
                            "error_category",
                            "retryable",
                            "retry_after_seconds",
                        )
                        if key in last_failure.details
                    },
                }
            )
        try:
            active_timeout = _remaining_pdf_timeout_seconds(
                context, request_deadline, maximum=timeout
            )
        except PdfFetchFailure as exc:
            timeout_details = exc.details
            break
        per_request_headers = dict(request_headers)
        cookie_header = _cookie_header_for_url(browser_cookies, url)
        if cookie_header:
            per_request_headers["Cookie"] = cookie_header
        request_policy = replace(
            route_policy.request_policy,
            timeout_seconds=active_timeout,
            max_response_bytes=maximum_pdf_bytes,
            max_compressed_response_bytes=maximum_pdf_bytes,
        )
        download_started_at = time.perf_counter_ns()
        progress = None
        try:
            if springer:
                assert context is not None
                context.report_progress("stage", stage="pdf_download")
                progress = TransferProgress(
                    url,
                    "pdf_download",
                    context.report_progress,
                    rate_retries=(
                        request_policy.rate_limit_retries
                        if request_policy.rate_limit_retries is not None
                        else DEFAULT_RATE_LIMIT_RETRIES
                    ),
                    transient_retries=(
                        request_policy.transient_retries
                        if request_policy.transient_retries is not None
                        else DEFAULT_TRANSIENT_RETRIES
                    ),
                )
                candidate_transfers.append(progress.diagnostics)
                response = _springer_pdf_response(
                    transport,
                    url,
                    headers=per_request_headers,
                    policy=request_policy,
                    deadline=request_deadline,
                    maximum_bytes=maximum_pdf_bytes,
                    context=context,
                    progress=progress,
                )
            else:
                response = transport.request(
                    "GET",
                    url,
                    headers=per_request_headers,
                    timeout=active_timeout,
                    retry_on_transient=True,
                    request_policy=request_policy,
                )
        except RequestFailure as exc:
            if progress is not None:
                progress.diagnostics.update(
                    http_status=exc.status_code,
                    error_category=str(exc.error_category),
                    final_url=redact_url_for_diagnostics(str(exc.url or url)),
                )
                progress.finish("failed")
            download_ns += time.perf_counter_ns() - download_started_at
            error_url = str(exc.url or url)
            raise_for_api_entitlement(
                exc.body,
                source_url=error_url,
                provider=request.provider_name or "",
                headers=exc.headers,
            )
            raise_for_paywall(
                exc.body,
                metadata=request.expected_identity,
                source_url=error_url,
                provider=request.provider_name,
            )
            details = _pdf_failure_details_from_response(
                source_url=url,
                final_url=error_url,
                status=exc.status_code,
                headers=exc.headers,
                body=exc.body,
                error_category=str(exc.error_category or ""),
            )
            _write_pdf_failure_html(
                artifact_dir, exc.body, context=context, attempt_index=attempt_index
            )
            failure_details = details or {"source_url": redact_url_for_diagnostics(url)}
            if request.provider_name == "copernicus":
                if exc.retryable is not None:
                    failure_details["retryable"] = exc.retryable
                if exc.retry_after_seconds is not None:
                    failure_details["retry_after_seconds"] = exc.retry_after_seconds
            if time.monotonic() >= request_deadline:
                timeout_details = failure_details
                break
            last_failure = PdfFetchFailure(
                "pdf_download_failed",
                f"Failed to download PDF fallback candidate: {exc}",
                details=failure_details,
            )
            continue

        download_ns += time.perf_counter_ns() - download_started_at
        if progress is not None:
            progress.finish("downloaded")
        try:
            _remaining_pdf_timeout_seconds(context, request_deadline, maximum=timeout)
        except PdfFetchFailure as exc:
            timeout_details = exc.details
            break

        final_url = str(response.get("url") or url)
        if springer:
            # Nature's cookie error parameters can vary on otherwise identical PDFs.
            # Keep them out of the image filenames and durable source URL.
            final_url = redact_url_for_diagnostics(final_url)
        raw_body = response.get("body") or b""
        body_bytes = bytes(raw_body) if isinstance(raw_body, bytes | bytearray) else b""
        response_headers = response.get("headers") or {}
        if not body_bytes.startswith(b"%PDF-"):
            raise_for_api_entitlement(
                body_bytes,
                source_url=final_url,
                provider=request.provider_name or "",
                headers=response_headers,
            )
            raise_for_paywall(
                body_bytes,
                metadata=request.expected_identity,
                source_url=final_url,
                provider=request.provider_name,
            )

        content_type = header_value(response_headers, "content-type")
        if not isinstance(raw_body, bytes | bytearray) or not looks_like_pdf_payload(
            content_type, body_bytes, final_url
        ):
            if progress is not None:
                progress.diagnostics["validation"] = "downloaded_file_not_pdf"
            _write_pdf_failure_html(
                artifact_dir, body_bytes, context=context, attempt_index=attempt_index
            )
            last_failure = PdfFetchFailure(
                "downloaded_file_not_pdf",
                "Direct PDF fallback candidate did not return a PDF file.",
                details=_pdf_failure_details_from_response(
                    source_url=url,
                    final_url=final_url,
                    status=int(response.get("status_code") or 0) or None,
                    headers=response_headers,
                    body=body_bytes,
                ),
            )
            continue

        conversion_started_at = time.perf_counter()
        try:
            if springer:
                assert context is not None
                context.report_progress("stage", stage="pdf_conversion")
            result = _finalize_pdf_bytes_result(
                pdf_bytes=body_bytes,
                bytes_transport="http",
                artifact_dir=artifact_dir,
                asset_profile=asset_profile,
                asset_output_dir=asset_output_dir,
                source_url=url,
                final_url=final_url,
                suggested_filename=filename_from_headers(response_headers),
                allow_pdf_only=allow_pdf_only,
                expected_identity=request.expected_identity,
                maximum_pdf_bytes=maximum_pdf_bytes,
            )
            return _with_timing_diagnostics(
                result,
                budget_seconds=timeout,
                started_at=request_started_at,
                deadline=request_deadline,
                extra={
                    "download_ms": round(download_ns / 1_000_000, 3),
                    **(
                        {"candidate_transfers": candidate_transfers} if springer else {}
                    ),
                },
            )
        except PdfFetchFailure as exc:
            propagate_paywall(exc)
            if progress is not None:
                progress.diagnostics.update(
                    validation=exc.kind,
                    conversion_ms=round(
                        (time.perf_counter() - conversion_started_at) * 1000, 3
                    ),
                )
            if time.monotonic() >= request_deadline:
                timeout_details = exc.details
                break
            last_failure = exc
            continue

    download_facts: dict[str, Any] = {"download_ms": round(download_ns / 1_000_000, 3)}
    if springer or candidate_transfers:
        download_facts["candidate_transfers"] = candidate_transfers
    if timeout_details is not None:
        raise _pdf_timeout_failure(
            timeout,
            request_started_at,
            {**timeout_details, **download_facts},
        )
    if last_failure is None:
        raise PdfFetchFailure(
            "empty_pdf_attempts", "No PDF fallback candidates were attempted."
        )
    if springer or candidate_transfers:
        last_failure.details.update(download_facts)
    raise last_failure

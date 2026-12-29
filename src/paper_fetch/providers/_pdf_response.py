"""PDF response."""

from __future__ import annotations

import urllib.parse
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal, TypeAlias

from ..http import (
    redact_url_for_diagnostics,
)
from ..http.headers import header_value
from ..pdf_file import PdfFile
from ..pdf_limits import DEFAULT_PDF_MAX_BYTES
from ..quality.access_boundary import (
    propagate_paywall,
)
from ..utils import normalize_text
from ._pdf_common import (
    PdfAssetProfile,
    PdfFetchFailure,
    PdfFetchResult,
    filename_from_headers,
    looks_like_pdf_payload,
    pdf_fetch_result_from_bytes,
    pdf_max_bytes,
)
from ._pdf_request import PdfRequestContext, _remaining_pdf_timeout_seconds
from .browser_runtime.navigation import (
    context_get,
)

PdfBytesTransport: TypeAlias = Literal["http", "browser_response", "browser_download"]

DEFAULT_BROWSER_NAVIGATION_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36"
)


def _default_port(scheme: str | None) -> int | None:
    normalized = normalize_text(scheme).lower()
    return 80 if normalized == "http" else 443 if normalized == "https" else None


def _same_origin(left: str | None, right: str | None) -> bool:
    left_url, right_url = normalize_text(left), normalize_text(right)
    if not left_url or not right_url:
        return False
    left_parsed = urllib.parse.urlparse(left_url)
    right_parsed = urllib.parse.urlparse(right_url)
    return (
        left_parsed.scheme.lower() == right_parsed.scheme.lower()
        and normalize_text(left_parsed.hostname).lower()
        == normalize_text(right_parsed.hostname).lower()
        and (left_parsed.port or _default_port(left_parsed.scheme))
        == (right_parsed.port or _default_port(right_parsed.scheme))
    )


def _response_content_length(headers: Mapping[str, Any] | None) -> int | None:
    try:
        parsed = int(header_value(headers, "content-length"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


def _browser_navigation_pdf_headers(
    *, user_agent: str | None, referer: str | None, target_url: str | None
) -> dict[str, str]:
    headers = {
        "User-Agent": normalize_text(user_agent)
        or DEFAULT_BROWSER_NAVIGATION_USER_AGENT,
        "Accept-Language": "en-US,en;q=0.9",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Dest": "document",
        "Upgrade-Insecure-Requests": "1",
    }
    active_referer = normalize_text(referer)
    if active_referer:
        headers["Referer"] = active_referer
        headers["Sec-Fetch-Site"] = (
            "same-origin" if _same_origin(target_url, active_referer) else "cross-site"
        )
    else:
        headers["Sec-Fetch-Site"] = "none"
    return headers


def _enforce_pdf_byte_limit(
    byte_count: int,
    maximum_pdf_bytes: int | None,
    *,
    message: str,
    source_url: str,
    final_url: str,
    size_field: str = "pdf_bytes",
) -> None:
    if maximum_pdf_bytes is None or byte_count <= maximum_pdf_bytes:
        return
    raise PdfFetchFailure(
        "pdf_too_large",
        message,
        details={
            "source_url": redact_url_for_diagnostics(source_url),
            "final_url": redact_url_for_diagnostics(final_url),
            size_field: byte_count,
            "max_pdf_bytes": maximum_pdf_bytes,
        },
    )


def _finalize_pdf_bytes_result(
    *,
    pdf_bytes: bytes | PdfFile,
    request: PdfRequestContext = PdfRequestContext(),
    bytes_transport: PdfBytesTransport | None,
    artifact_dir: Path | None,
    asset_profile: PdfAssetProfile = "none",
    asset_output_dir: Path | None = None,
    source_url: str,
    final_url: str,
    suggested_filename: str | None = None,
    allow_pdf_only: bool = False,
    expected_identity: Mapping[str, Any] | None = None,
    too_large_message: str = "PDF response exceeded the configured PDF limit.",
    maximum_pdf_bytes: int | None = None,
) -> PdfFetchResult:
    """Validate PDF byte ceiling once and delegate conversion/identity checks."""

    limit = (
        pdf_max_bytes(request.runtime.env if request.runtime else None)
        if maximum_pdf_bytes is None
        else maximum_pdf_bytes
    )
    _enforce_pdf_byte_limit(
        pdf_bytes.path.stat().st_size
        if isinstance(pdf_bytes, PdfFile)
        else len(pdf_bytes),
        limit,
        message=too_large_message,
        source_url=source_url,
        final_url=final_url,
    )
    return pdf_fetch_result_from_bytes(
        artifact_dir=artifact_dir,
        asset_profile=asset_profile,
        asset_output_dir=asset_output_dir,
        source_url=source_url,
        final_url=final_url,
        pdf_bytes=pdf_bytes,
        context=request.runtime,
        deadline=request.deadline_monotonic,
        bytes_transport=bytes_transport,
        suggested_filename=suggested_filename,
        allow_pdf_only=allow_pdf_only,
        expected_identity=expected_identity,
    )


def _response_to_pdf_result(
    response: Any,
    *,
    artifact_dir: Path,
    asset_profile: PdfAssetProfile = "none",
    asset_output_dir: Path | None = None,
    allow_pdf_only: bool = False,
    source_url: str,
    final_url: str,
    page: Any | None = None,
    request: PdfRequestContext = PdfRequestContext(),
) -> PdfFetchResult | None:
    if response is None:
        return None
    response_headers = response.headers or {}
    maximum_pdf_bytes = (
        pdf_max_bytes(request.runtime.env if request.runtime else None)
        or DEFAULT_PDF_MAX_BYTES
    )
    too_large_message = "Browser PDF response exceeded the configured PDF limit."
    declared_length = _response_content_length(response_headers)
    if declared_length is not None:
        _enforce_pdf_byte_limit(
            declared_length,
            maximum_pdf_bytes,
            message=too_large_message,
            source_url=source_url,
            final_url=final_url,
            size_field="declared_pdf_bytes",
        )
    try:
        response_body = response.body()
    except Exception as exc:
        raise PdfFetchFailure(
            "pdf_download_failed",
            f"Failed to read PDF fallback response body: {exc}",
            details={
                "source_url": redact_url_for_diagnostics(source_url),
                "final_url": redact_url_for_diagnostics(final_url),
            },
        ) from exc
    if not isinstance(response_body, bytes | bytearray):
        return None
    pdf_bytes = bytes(response_body)
    _enforce_pdf_byte_limit(
        len(pdf_bytes),
        maximum_pdf_bytes,
        message=too_large_message,
        source_url=source_url,
        final_url=final_url,
    )
    content_type = normalize_text(
        header_value(response_headers, "content-type")
    ).lower()
    if not looks_like_pdf_payload(content_type, pdf_bytes, final_url):
        return None
    resolved_final = (
        normalize_text(str(getattr(response, "url", "") or "")) or final_url
    )
    try:
        return _finalize_pdf_bytes_result(
            pdf_bytes=pdf_bytes,
            bytes_transport="browser_response",
            request=request,
            artifact_dir=artifact_dir,
            asset_profile=asset_profile,
            asset_output_dir=asset_output_dir,
            source_url=source_url,
            final_url=resolved_final,
            suggested_filename=filename_from_headers(response_headers),
            allow_pdf_only=allow_pdf_only,
            expected_identity=request.expected_identity,
            too_large_message=too_large_message,
            maximum_pdf_bytes=maximum_pdf_bytes,
        )
    except PdfFetchFailure as exc:
        propagate_paywall(exc)
        if exc.kind != "downloaded_file_not_pdf" or page is None:
            raise
        refetched = _refetch_pdf_with_browser_request(
            page,
            artifact_dir=artifact_dir,
            asset_profile=asset_profile,
            asset_output_dir=asset_output_dir,
            allow_pdf_only=allow_pdf_only,
            source_url=source_url,
            final_url=final_url,
            request=request,
        )
        if refetched is not None:
            return refetched
        raise


def _refetch_pdf_with_browser_request(
    page: Any,
    *,
    artifact_dir: Path,
    asset_profile: PdfAssetProfile = "none",
    asset_output_dir: Path | None = None,
    allow_pdf_only: bool = False,
    source_url: str,
    final_url: str,
    request: PdfRequestContext = PdfRequestContext(),
) -> PdfFetchResult | None:
    normalized_final = normalize_text(final_url)
    if not normalized_final:
        return None
    normalized_path = normalize_text(
        urllib.parse.urlparse(normalized_final).path
    ).lower()
    if not (
        normalized_path.endswith(".pdf")
        or "/doi/pdf/" in normalized_path
        or "/doi/epdf/" in normalized_path
        or "/pdf" in normalized_path
    ):
        return None

    maximum_pdf_bytes = (
        pdf_max_bytes(request.runtime.env if request.runtime else None)
        or DEFAULT_PDF_MAX_BYTES
    )
    too_large_message = "Browser request-context PDF exceeded the configured PDF limit."
    try:
        timeout_ms = (
            _remaining_pdf_timeout_seconds(
                request.runtime,
                request.deadline_monotonic,
                maximum=request.timeout_seconds,
            )
            * 1000
            if request.deadline_monotonic is not None
            else int(request.timeout_seconds * 1000)
        )
        response = context_get(page.context, normalized_final, timeout=timeout_ms)
        normalized_final = (
            normalize_text(str(getattr(response, "url", "") or "")) or normalized_final
        )
        headers = {
            str(key).lower(): str(value)
            for key, value in (response.headers or {}).items()
        }
        declared_length = _response_content_length(headers)
        if declared_length is not None:
            _enforce_pdf_byte_limit(
                declared_length,
                maximum_pdf_bytes,
                message=too_large_message,
                source_url=source_url,
                final_url=normalized_final,
                size_field="declared_pdf_bytes",
            )
        body = bytes(response.body())
    except PdfFetchFailure:
        raise
    except Exception as exc:
        propagate_paywall(exc)
        raise PdfFetchFailure(
            "pdf_download_failed",
            f"Failed to refetch PDF fallback response from browser request context: {exc}",
            details={
                "source_url": redact_url_for_diagnostics(source_url),
                "final_url": redact_url_for_diagnostics(normalized_final),
            },
        ) from exc

    _enforce_pdf_byte_limit(
        len(body),
        maximum_pdf_bytes,
        message=too_large_message,
        source_url=source_url,
        final_url=normalized_final,
    )
    content_type = normalize_text(headers.get("content-type")).lower()
    if not looks_like_pdf_payload(content_type, body, normalized_final):
        return None
    return _finalize_pdf_bytes_result(
        pdf_bytes=body,
        bytes_transport="browser_response",
        request=request,
        artifact_dir=artifact_dir,
        asset_profile=asset_profile,
        asset_output_dir=asset_output_dir,
        source_url=source_url,
        final_url=normalized_final,
        suggested_filename=filename_from_headers(headers),
        allow_pdf_only=allow_pdf_only,
        expected_identity=request.expected_identity,
        too_large_message=too_large_message,
        maximum_pdf_bytes=maximum_pdf_bytes,
    )

"""PDF fallback helpers for browser-workflow and direct-HTTP providers."""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..http import (
    DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
    HttpTransport,
)
from ..provider_catalog import compile_route_execution_policy_for_kind
from ..runtime import RuntimeContext
from ._pdf_browser import _download_to_pdf_result as _download_to_pdf_result
from ._pdf_browser import _open_pdf_browser_context as _open_pdf_browser_context
from ._pdf_browser import (
    _prepare_pdf_browser_route_request as _prepare_pdf_browser_route_request,
)
from ._pdf_browser import fetch_pdf_with_browser as fetch_pdf_with_browser
from ._pdf_common import (
    PdfAssetProfile,
    PdfFetchFailure,
    PdfFetchResult,
)
from ._pdf_diagnostics import MAX_PDF_FAILURE_ARTIFACTS as MAX_PDF_FAILURE_ARTIFACTS
from ._pdf_diagnostics import (
    MAX_PDF_FAILURE_SCREENSHOT_BYTES as MAX_PDF_FAILURE_SCREENSHOT_BYTES,
)
from ._pdf_diagnostics import _browser_response_metadata as _browser_response_metadata
from ._pdf_diagnostics import (
    _capture_pdf_browser_failure as _capture_pdf_browser_failure,
)
from ._pdf_diagnostics import (
    _pdf_failure_details_from_response as _pdf_failure_details_from_response,
)
from ._pdf_diagnostics import _with_timing_diagnostics as _with_timing_diagnostics
from ._pdf_diagnostics import _write_pdf_failure_html as _write_pdf_failure_html
from ._pdf_http import fetch_pdf_over_http as fetch_pdf_over_http
from ._pdf_request import PdfRequestContext as PdfRequestContext
from ._pdf_request import _pdf_deadline as _pdf_deadline
from ._pdf_request import _pdf_timeout_failure as _pdf_timeout_failure
from ._pdf_request import (
    _remaining_pdf_timeout_seconds as _remaining_pdf_timeout_seconds,
)
from ._pdf_response import (
    DEFAULT_BROWSER_NAVIGATION_USER_AGENT as DEFAULT_BROWSER_NAVIGATION_USER_AGENT,
)
from ._pdf_response import PdfBytesTransport as PdfBytesTransport
from ._pdf_response import (
    _browser_navigation_pdf_headers as _browser_navigation_pdf_headers,
)
from ._pdf_response import _enforce_pdf_byte_limit as _enforce_pdf_byte_limit
from ._pdf_response import _finalize_pdf_bytes_result as _finalize_pdf_bytes_result
from ._pdf_response import (
    _refetch_pdf_with_browser_request as _refetch_pdf_with_browser_request,
)
from ._pdf_response import _response_content_length as _response_content_length
from ._pdf_response import _response_to_pdf_result as _response_to_pdf_result
from ._pdf_response import _same_origin as _same_origin


@dataclass(frozen=True)
class PdfFallbackStrategy:
    transport: HttpTransport
    headers: Mapping[str, str] | None = None
    timeout: int = DEFAULT_FULLTEXT_TIMEOUT_SECONDS
    artifact_dir: Path | None = None
    asset_profile: PdfAssetProfile = "none"
    asset_output_dir: Path | None = None
    seed_urls: list[str] | None = None
    browser_cookies: list[dict[str, Any]] | None = None
    allow_pdf_only: bool = True
    expected_identity: Mapping[str, Any] | None = None
    context: RuntimeContext | None = None
    provider_name: str | None = None
    fetcher: Callable[..., PdfFetchResult] | None = None
    deadline_monotonic: float | None = None

    def fetch(self, candidate_urls: list[str]) -> PdfFetchResult:
        execution_policy = None
        if self.provider_name:
            with contextlib.suppress(ValueError):
                execution_policy = compile_route_execution_policy_for_kind(
                    self.provider_name, "pdf", prefer_transport="http"
                )
        effective_timeout = (
            execution_policy.timeout_seconds
            if execution_policy is not None
            else self.timeout
        )
        active_fetcher = self.fetcher or fetch_pdf_over_http
        return active_fetcher(
            self.transport,
            candidate_urls,
            headers=self.headers,
            artifact_dir=self.artifact_dir,
            asset_profile=self.asset_profile,
            asset_output_dir=self.asset_output_dir,
            browser_cookies=self.browser_cookies,
            allow_pdf_only=self.allow_pdf_only,
            request=PdfRequestContext(
                timeout_seconds=effective_timeout,
                expected_identity=self.expected_identity,
                runtime=self.context,
                provider_name=self.provider_name,
                deadline_monotonic=self.deadline_monotonic,
            ),
        )


__all__ = [
    "DEFAULT_BROWSER_NAVIGATION_USER_AGENT",
    "MAX_PDF_FAILURE_ARTIFACTS",
    "MAX_PDF_FAILURE_SCREENSHOT_BYTES",
    "PdfFallbackStrategy",
    "PdfFetchFailure",
    "PdfFetchResult",
    "PdfRequestContext",
    "fetch_pdf_over_http",
    "fetch_pdf_with_browser",
]

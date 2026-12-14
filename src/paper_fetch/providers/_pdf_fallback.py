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
from ._pdf_common import (
    PdfAssetProfile,
    PdfFetchResult,
)
from ._pdf_http import fetch_pdf_over_http
from ._pdf_request import (
    PdfRequestContext,
)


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


__all__ = ["PdfFallbackStrategy"]

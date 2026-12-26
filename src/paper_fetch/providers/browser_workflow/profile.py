"""Profile data structures for provider browser workflows."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from ...config import BROWSER_TIMEOUT_MS_ENV_VAR
from ..base import ProviderFailure, RawFulltextPayload
from ..browser_runtime.types import BrowserHtmlReadiness

if TYPE_CHECKING:
    from ...provider_contracts import ProviderSpec
    from ...runtime import RuntimeContext


@dataclass
class BrowserWorkflowBootstrapResult:
    normalized_doi: str
    runtime: Any | None
    landing_page_url: str | None
    html_candidates: list[str]
    pdf_candidates: list[str]
    browser_context_seed: Mapping[str, Any] | None = None
    html_failure_reason: str | None = None
    html_failure_message: str | None = None
    html_failure_diagnostics: Mapping[str, Any] | None = None
    html_payload: RawFulltextPayload | None = None
    runtime_failure: ProviderFailure | None = None
    partial_html_payload: RawFulltextPayload | None = None


@dataclass(frozen=True)
class ProviderBrowserProfile:
    catalog: ProviderSpec
    fallback_author_extractor: Callable[[str], list[str]] | None
    prefer_trusted_landing: bool = False
    html_readiness: BrowserHtmlReadiness | None = None
    blocked_resource_types: tuple[str, ...] = ()
    supplementary_index_wait_seconds: float | None = None


def supplementary_browser_budget(
    config, env, *, download: bool, context: RuntimeContext | None = None
):
    from .._registry import browser_asset_policy

    budget_ms = browser_asset_policy(
        getattr(config, "provider", "")
    ).supplement_budget_ms
    if download and budget_ms is not None and BROWSER_TIMEOUT_MS_ENV_VAR not in env:
        if (
            context is not None
            and context.browser_deadline_monotonic is not None
            and context.browser_execution_started_at is not None
        ):
            context.browser_deadline_monotonic = max(
                context.browser_deadline_monotonic,
                context.browser_execution_started_at + budget_ms / 1000,
            )
        return replace(config, browser_budget_ms=budget_ms)
    return config


__all__ = [
    "BrowserWorkflowBootstrapResult",
    "ProviderBrowserProfile",
]

"""Profile data structures for provider browser workflows."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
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
    warnings: list[str] = field(default_factory=list)
    partial_html_payload: RawFulltextPayload | None = None


@dataclass(frozen=True)
class BrowserWorkflowPolicy:
    """Group provider-specific browser behavior outside the catalog contract."""

    supplementary_index_wait_seconds: float | None = None
    blocked_resource_types: frozenset[str] | tuple[str, ...] = frozenset()
    empty_script_response_urls: frozenset[str] | tuple[str, ...] = frozenset()
    retry_incomplete_html_candidates: bool = False
    direct_figure_page_fallback: bool = False
    figure_page_discovery: bool = True
    preview_fallback: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "blocked_resource_types",
            frozenset(
                str(item).strip().lower()
                for item in self.blocked_resource_types
                if str(item).strip()
            ),
        )
        object.__setattr__(
            self,
            "empty_script_response_urls",
            frozenset(
                str(item).strip()
                for item in self.empty_script_response_urls
                if str(item).strip()
            ),
        )


DEFAULT_BROWSER_WORKFLOW_POLICY = BrowserWorkflowPolicy()


@dataclass(frozen=True)
class ProviderBrowserProfile:
    catalog: ProviderSpec
    fallback_author_extractor: Callable[[str], list[str]] | None
    html_readiness: BrowserHtmlReadiness | None = None
    policy: BrowserWorkflowPolicy = DEFAULT_BROWSER_WORKFLOW_POLICY
    scoped_asset_extractor: Callable[..., list[dict[str, Any]]] | None = None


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
    "DEFAULT_BROWSER_WORKFLOW_POLICY",
    "BrowserWorkflowBootstrapResult",
    "BrowserWorkflowPolicy",
    "ProviderBrowserProfile",
]

"""Profile data structures for provider browser workflows."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from ...config import BROWSER_TIMEOUT_MS_ENV_VAR
from ...provider_catalog import (
    provider_base_domains,
    provider_crossref_pdf_position,
    provider_domains,
    provider_html_path_templates,
    provider_pdf_path_templates,
)
from ...utils import provider_display_name
from ..base import ProviderFailure, RawFulltextPayload
from ..browser_runtime import BrowserHtmlReadiness

if TYPE_CHECKING:
    from ...provider_catalog import ProviderSpec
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

    fast_html_attempt: bool = True
    html_readiness_budget_seconds: float | None = None
    blocked_resource_types: frozenset[str] | tuple[str, ...] = frozenset()
    empty_script_response_urls: frozenset[str] | tuple[str, ...] = frozenset()
    persistent_storage_state: bool = True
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
    name: str
    label: str
    hosts: tuple[str, ...]
    base_hosts: tuple[str, ...]
    html_path_templates: tuple[str, ...]
    pdf_path_templates: tuple[str, ...]
    crossref_pdf_position: int
    markdown_publisher: str
    fallback_author_extractor: Callable[[str], list[str]] | None
    shared_browser_image_fetcher: bool
    html_readiness: BrowserHtmlReadiness | None = None
    policy: BrowserWorkflowPolicy = DEFAULT_BROWSER_WORKFLOW_POLICY
    scoped_asset_extractor: Callable[..., list[dict[str, Any]]] | None = None


def supplementary_browser_budget(
    config, env, *, download: bool, context: RuntimeContext | None = None
):
    if (
        download
        and getattr(config, "provider", None) in {"pnas", "annualreviews"}
        and BROWSER_TIMEOUT_MS_ENV_VAR not in env
    ):
        budget_ms = 180_000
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


def make_browser_profile(
    name: str,
    *,
    catalog: ProviderSpec,
    fallback_author_extractor: Callable[[str], list[str]] | None,
    html_readiness: BrowserHtmlReadiness | None = None,
    markdown_publisher: str | None = None,
    shared_browser_image_fetcher: bool = True,
    policy: BrowserWorkflowPolicy = DEFAULT_BROWSER_WORKFLOW_POLICY,
    scoped_asset_extractor: Callable[..., list[dict[str, Any]]] | None = None,
) -> ProviderBrowserProfile:
    """Build catalog-owned routing fields plus provider-specific extraction hooks."""

    return ProviderBrowserProfile(
        name=name,
        label=catalog.display_name,
        hosts=catalog.domains,
        base_hosts=catalog.base_domains,
        html_path_templates=catalog.html_path_templates,
        pdf_path_templates=catalog.pdf_path_templates,
        crossref_pdf_position=catalog.crossref_pdf_position,
        markdown_publisher=markdown_publisher or name,
        fallback_author_extractor=fallback_author_extractor,
        shared_browser_image_fetcher=shared_browser_image_fetcher,
        html_readiness=html_readiness,
        policy=policy,
        scoped_asset_extractor=scoped_asset_extractor,
    )


def make_atypon_browser_profile(
    name: str,
    *,
    catalog: ProviderSpec,
    fallback_author_extractor: Callable[[str], list[str]],
    html_readiness: BrowserHtmlReadiness | None = None,
    policy: BrowserWorkflowPolicy = DEFAULT_BROWSER_WORKFLOW_POLICY,
) -> ProviderBrowserProfile:
    return make_browser_profile(
        name,
        catalog=catalog,
        fallback_author_extractor=fallback_author_extractor,
        html_readiness=html_readiness,
        policy=policy,
    )


def browser_profile_catalog_mismatches(
    profile: ProviderBrowserProfile,
) -> tuple[str, ...]:
    expected = {
        "label": provider_display_name(profile.name),
        "hosts": provider_domains(profile.name),
        "base_hosts": provider_base_domains(profile.name),
        "html_path_templates": provider_html_path_templates(profile.name),
        "pdf_path_templates": provider_pdf_path_templates(profile.name),
        "crossref_pdf_position": provider_crossref_pdf_position(profile.name),
    }
    mismatches = [
        field_name
        for field_name, expected_value in expected.items()
        if getattr(profile, field_name) != expected_value
    ]
    return tuple(mismatches)


def validate_browser_profile_catalog_sync(
    profile: ProviderBrowserProfile,
) -> None:
    mismatches = browser_profile_catalog_mismatches(profile)
    if mismatches:
        raise ValueError(
            f"Browser profile {profile.name!r} is out of sync with the provider "
            f"catalog: {', '.join(mismatches)}"
        )


__all__ = [
    "DEFAULT_BROWSER_WORKFLOW_POLICY",
    "BrowserWorkflowBootstrapResult",
    "BrowserWorkflowPolicy",
    "ProviderBrowserProfile",
    "browser_profile_catalog_mismatches",
    "make_atypon_browser_profile",
    "make_browser_profile",
    "validate_browser_profile_catalog_sync",
]

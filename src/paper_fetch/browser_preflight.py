"""Serial browser preflight for browser-backed providers."""

from __future__ import annotations

import contextlib
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from importlib import util as importlib_util
from pathlib import Path
from typing import Any, Literal

from .artifacts import ArtifactMode
from .auth import AUTH_TARGETS, AuthTarget
from .browser_runtime_policy import browser_label
from .browser_runtime_policy import selected_backend as choose_backend
from .config import (
    BROWSER_TIMEOUT_MS_ENV_VAR,
    build_runtime_env,
)
from .http import RequestCancelledError, diagnostic_url_payload
from .page_diagnostics import PageDiagnosticRequest, capture_page_diagnostic
from .provider_catalog import browser_preflight_provider_names
from .providers.base import ProviderFailure
from .providers.browser_runtime import (
    BrowserHtmlReadiness,
    BrowserRuntimeConfig,
    BrowserRuntimeFailure,
    ensure_runtime_ready,
    fetch_html_with_browser,
    load_runtime_config,
    probe_runtime_status,
)
from .providers.browser_runtime.paths import (
    backend_profile_dir,
    runtime_with_default_profile,
)
from .providers.browser_workflow.client import BrowserWorkflowClient
from .providers.browser_workflow.shared import (
    BrowserWorkflowDeps,
    default_browser_workflow_deps,
)
from .providers.registry import build_clients
from .publisher_identity import extract_doi, extract_doi_from_url
from .reason_codes import (
    BROWSER_CONTEXT_CREATE_FAILED,
    BROWSER_PAGE_CREATE_FAILED,
    ERROR,
)
from .runtime import RuntimeContext
from .utils import normalize_text, provider_display_name

BrowserPreflightStatus = Literal[
    "ready",
    "challenge",
    "auth_required",
    "network_timeout",
    "extraction_error",
    "runtime_error",
    "cancelled",
]
BROWSER_PREFLIGHT_STATUSES: tuple[BrowserPreflightStatus, ...] = (
    "ready",
    "challenge",
    "auth_required",
    "network_timeout",
    "extraction_error",
    "runtime_error",
    "cancelled",
)

_CHALLENGE_REASON_CODES = frozenset(
    {
        "aws_waf_challenge",
        "cloudflare_challenge",
        "iop_captcha_challenge",
        "iop_radware_challenge",
    }
)
_AUTH_REQUIRED_REASON_CODES = frozenset(
    {
        "abstract_only",
        "no_access",
        "publisher_access_denied",
        "publisher_paywall",
        "redirected_to_abstract",
    }
)
_NETWORK_TIMEOUT_REASON_CODES = frozenset(
    {
        "timeout",
        "pool_timeout",
        "browser_connect_timeout",
        "browser_navigation_timeout",
        "scrapling_timeout",
        "byparr_timeout",
        "browser_rest_wait_timeout",
    }
)
_EXTRACTION_REASON_CODES = frozenset(
    {
        "article_container_not_found",
        "browser_article_not_ready",
        "empty_article_shell",
        "insufficient_body",
        "structured_article_not_fulltext",
        "structured_missing_body_sections",
        "publisher_not_found",
    }
)
IEEE_PREFLIGHT_READINESS_WAIT_SECONDS = 15
_CANCELLED_REASON_CODES = frozenset(
    {
        "cancelled",
        "request_cancelled",
    }
)
_RUNTIME_REASON_CODES = frozenset(
    {
        BROWSER_CONTEXT_CREATE_FAILED,
        BROWSER_PAGE_CREATE_FAILED,
        "browser_backend_invalid",
        "browser_dependency_missing",
        "browser_runtime_configuration_error",
        "state_save_failed",
        "scrapling_preparation_failed",
    }
)


@dataclass(frozen=True)
class BrowserPreflightResult:
    provider: str
    provider_label: str
    status: BrowserPreflightStatus
    reason_code: str
    stage: str | None = None
    message: str | None = None
    target_url: str | None = None
    final_url: str | None = None
    title: str | None = None
    profile_dir: Path | None = None
    diagnostics: dict[str, Any] | None = None

    @property
    def ready(self) -> bool:
        return self.status == "ready"


@dataclass(frozen=True)
class BrowserPreflightRuntimeOptions:
    env: Mapping[str, str] | None = None
    download_dir: Path | None = None
    artifact_mode: ArtifactMode = "none"


def classify_browser_preflight_failure(
    reason_code: str | None,
    *,
    stage: str | None = None,
    diagnostics: Mapping[str, Any] | None = None,
) -> BrowserPreflightStatus:
    """Classify one stable failure code without inspecting message text."""

    code = normalize_text(reason_code).lower() or ERROR
    if code in _CANCELLED_REASON_CODES:
        return "cancelled"
    if code in _CHALLENGE_REASON_CODES:
        return "challenge"
    if code in _AUTH_REQUIRED_REASON_CODES:
        return "auth_required"
    if code in _NETWORK_TIMEOUT_REASON_CODES:
        return "network_timeout"
    if code in _EXTRACTION_REASON_CODES:
        return "extraction_error"
    if code in _RUNTIME_REASON_CODES:
        return "runtime_error"

    details = diagnostics if isinstance(diagnostics, Mapping) else {}
    normalized_stage = normalize_text(stage).lower()
    page_reached = bool(
        details.get("final_url")
        or details.get("response_status")
        or details.get("readiness")
        or details.get("extraction")
        or normalized_stage
        in {
            "availability",
            "dom_readiness",
            "extraction",
            "html_extraction",
            "page",
        }
    )
    return "extraction_error" if page_reached else "runtime_error"


def browser_preflight_next_action(provider: str, status: BrowserPreflightStatus) -> str:
    if status == "ready":
        return "run the requested fetch"
    if status in {"challenge", "auth_required"}:
        return f"paper-fetch auth {provider}"
    if status == "network_timeout":
        return f"retry browser-preflight or fetch for {provider}"
    if status == "extraction_error":
        return f"inspect page diagnostics and selectors for {provider}"
    if status == "cancelled":
        return f"rerun browser-preflight for {provider}"
    return f"inspect provider_status for {provider} and fix the local runtime"


def _runtime_with_preflight_profile(
    runtime: BrowserRuntimeConfig,
    *,
    env: Mapping[str, str],
    provider: str,
    profile_dir: Path | None = None,
) -> BrowserRuntimeConfig:
    if profile_dir is not None:
        runtime = replace(
            runtime,
            profile_dir=backend_profile_dir(profile_dir, runtime.backend),
        )
    else:
        runtime = runtime_with_default_profile(
            runtime,
            env=env,
            provider=provider,
        )
    return runtime


def _profile_dir(runtime: BrowserRuntimeConfig) -> Path | None:
    from .providers.browser_runtime.profile import profile_path

    return profile_path(runtime)


def _dedupe_providers(providers: Iterable[str]) -> tuple[str, ...]:
    deduped: list[str] = []
    for provider in providers:
        normalized = normalize_text(provider).lower()
        if normalized and normalized not in deduped:
            deduped.append(normalized)
    return tuple(deduped)


def _runtime_env(
    env: Mapping[str, str] | None,
    *,
    timeout_ms: int | None,
    browser_user_agent: str | None,
) -> dict[str, str]:
    runtime_env = build_runtime_env(env)
    if timeout_ms is not None:
        runtime_env[BROWSER_TIMEOUT_MS_ENV_VAR] = str(timeout_ms)
    normalized_user_agent = normalize_text(browser_user_agent)
    if normalized_user_agent:
        raise ProviderFailure(
            ERROR,
            f"--browser-user-agent cannot be used with the {browser_label()} runtime.",
        )
    return runtime_env


def static_browser_capabilities(
    env: Mapping[str, str],
    *,
    provider: str | None = None,
) -> dict[str, object]:
    """Describe local browser dependencies/config without opening a browser."""

    browser_providers = browser_preflight_provider_names()
    provider_key = normalize_text(provider).lower()
    if provider is not None and provider_key not in browser_providers:
        return {
            "diagnostic_scope": "static_configuration_and_local_dependencies",
            "provider_context": provider_key or None,
            "status": "not_applicable",
            "available": False,
            "reason_code": "browser_route_not_applicable",
            "message": "This provider does not declare a browser-backed route.",
            "live_checked": False,
            "publisher_page_checked": False,
        }
    if provider_key not in browser_providers:
        provider_key = browser_providers[0]
    result = probe_runtime_status(env, provider=provider_key)
    checks = {check.name: check for check in result.checks}
    dependency_check = checks.get("playwright_dependency")
    dependency_details = (
        dependency_check.details
        if dependency_check is not None
        and isinstance(dependency_check.details, Mapping)
        else {}
    )
    packages = dependency_details.get("packages")
    package_states = packages if isinstance(packages, Mapping) else {}
    version_details = dependency_details.get("package_versions")
    versions = version_details if isinstance(version_details, Mapping) else {}
    selected_backend = choose_backend(env, provider=provider_key)
    if selected_backend == "byparr":
        from .browser_runtime_policy import package_versions

        chromium_versions = package_versions(backend="scrapling")
        package_states = dict(package_states) | dict.fromkeys(chromium_versions, True)
        versions = dict(versions) | chromium_versions

    def package_capability(package: str) -> dict[str, object]:
        available = (
            bool(package_states[package])
            if package in package_states
            else importlib_util.find_spec(package.replace("-", "_")) is not None
        )
        return {
            "status": "ready" if available else "not_configured",
            "available": available,
            "version": versions.get(package),
            "reason_code": (
                "local_dependency_ready"
                if available
                else f"{package}_dependency_missing"
            ),
            "message": (
                f"{package} Python package is importable."
                if available
                else f"{package} Python package is not importable."
            ),
        }

    runtime_check = checks.get("runtime_env")
    runtime_details = (
        runtime_check.details
        if runtime_check is not None and isinstance(runtime_check.details, Mapping)
        else {}
    )
    safe_runtime_details = {
        key: value
        for key, value in runtime_details.items()
        if key
        in {
            "headless",
            "timeout_ms",
            "binary_path_configured",
            "profile_dir_configured",
            "user_data_dir_configured",
            "backend",
            "browser_user_agent_ignored",
            "profile_dir",
            "download_required",
            "engine",
            "runtime_state",
            "runtime_version",
            "runtime_path",
            "runtime_installed",
            "component_installed",
        }
    }
    runtime_status = (
        runtime_check.status if runtime_check is not None else result.status
    )
    return {
        "diagnostic_scope": "static_configuration_and_local_dependencies",
        "provider_context": provider_key,
        "selected_backend": selected_backend,
        "provider_backends": {"ams": choose_backend(env, provider="ams")},
        "live_checked": False,
        "publisher_page_checked": False,
        "playwright": package_capability("playwright"),
        "patchright": package_capability("patchright"),
        "scrapling": package_capability("scrapling"),
        "browser_runtime": {
            "backend": selected_backend,
            "status": runtime_status,
            "available": runtime_status not in {ERROR, "not_configured"},
            "notes": list(result.notes),
            "details": safe_runtime_details,
        },
    }


def _unsupported_provider_failure(provider: str) -> ProviderFailure:
    supported = ", ".join(browser_preflight_provider_names())
    return ProviderFailure(
        ERROR,
        f"Unsupported browser preflight provider {provider!r}; supported providers: {supported}.",
    )


def _failure_result(
    provider: str,
    *,
    target_url: str | None = None,
    final_url: str | None = None,
    title: str | None = None,
    profile_dir: Path | None = None,
    reason_code: str | None = None,
    stage: str | None = None,
    message: str | None = None,
    diagnostics: Mapping[str, Any] | None = None,
    diagnostic_context: RuntimeContext | None = None,
) -> BrowserPreflightResult:
    normalized_reason = normalize_text(reason_code).lower() or ERROR
    normalized_stage = normalize_text(stage) or None
    diagnostic_payload = dict(diagnostics or {})
    existing_page_diagnostic = diagnostic_payload.get("failure_diagnostic")
    has_captured_page_diagnostic = bool(
        isinstance(existing_page_diagnostic, Mapping)
        and (
            existing_page_diagnostic.get("raw_html") is not None
            or existing_page_diagnostic.get("html_shape") is not None
            or normalize_text(
                str(existing_page_diagnostic.get("diagnostic_path") or "")
            )
        )
    )
    if (
        diagnostic_context is not None
        and not normalize_text(str(diagnostic_payload.get("diagnostic_path") or ""))
        and not has_captured_page_diagnostic
    ):
        failure_diagnostic = capture_page_diagnostic(
            diagnostic_context,
            PageDiagnosticRequest(
                provider=provider,
                route="preflight",
                attempt=1,
                failure_code=normalized_reason,
                stage=normalized_stage or "preflight",
                html_text=None,
                doi=extract_doi(target_url or "") or None,
                target_url=target_url,
                final_url=final_url,
                backend=(
                    diagnostic_payload.get("browser_runtime_trace")
                    or diagnostic_payload.get("trace")
                    or {}
                ).get("backend", choose_backend({}, provider=provider)),
                details=diagnostic_payload,
            ),
        )
        diagnostic_payload["failure_diagnostic"] = failure_diagnostic
        if diagnostic_path := normalize_text(
            str(failure_diagnostic.get("diagnostic_path") or "")
        ):
            diagnostic_payload["diagnostic_path"] = diagnostic_path
    if target_url:
        diagnostic_payload.setdefault(
            "target_url",
            diagnostic_url_payload(target_url),
        )
    if final_url:
        diagnostic_payload.setdefault(
            "final_url",
            diagnostic_url_payload(final_url),
        )
    return BrowserPreflightResult(
        provider=provider,
        provider_label=provider_display_name(provider),
        status=classify_browser_preflight_failure(
            normalized_reason,
            stage=normalized_stage,
            diagnostics=diagnostic_payload,
        ),
        reason_code=normalized_reason,
        stage=normalized_stage,
        message=normalize_text(message) or "Browser preflight failed.",
        target_url=diagnostic_url_payload(target_url).get("url")
        if target_url
        else None,
        final_url=diagnostic_url_payload(final_url).get("url") if final_url else None,
        title=normalize_text(title) or None,
        profile_dir=profile_dir,
        diagnostics=diagnostic_payload,
    )


def _ready_result(
    provider: str,
    *,
    target_url: str | None,
    final_url: str | None,
    title: str | None,
    profile_dir: Path | None,
    diagnostics: Mapping[str, Any] | None,
) -> BrowserPreflightResult:
    diagnostic_payload = dict(diagnostics or {})
    if target_url:
        diagnostic_payload.setdefault(
            "target_url",
            diagnostic_url_payload(target_url),
        )
    if final_url:
        diagnostic_payload.setdefault(
            "final_url",
            diagnostic_url_payload(final_url),
        )
    return BrowserPreflightResult(
        provider=provider,
        provider_label=provider_display_name(provider),
        status="ready",
        reason_code="browser_preflight_ready",
        stage="complete",
        message="Publisher browser HTML preflight completed successfully.",
        target_url=diagnostic_url_payload(target_url).get("url")
        if target_url
        else None,
        final_url=diagnostic_url_payload(final_url).get("url") if final_url else None,
        title=title,
        profile_dir=profile_dir,
        diagnostics=diagnostic_payload,
    )


def _provider_client(
    provider_key: str,
    *,
    env: Mapping[str, str],
) -> BrowserWorkflowClient:
    client = build_clients(env=env).get(provider_key)
    if isinstance(client, BrowserWorkflowClient):
        return client
    raise ProviderFailure(
        ERROR,
        f"{provider_display_name(provider_key)} does not expose a browser workflow client.",
    )


def _preflight_generic_browser_route(
    provider_key: str,
    target: AuthTarget,
    *,
    env: Mapping[str, str],
    profile_dir: Path | None,
    cancel_check: Callable[[], bool] | None,
    download_dir: Path | None,
    artifact_mode: ArtifactMode,
) -> BrowserPreflightResult:
    """Preflight an optional browser recovery route without requiring its client
    to inherit the browser-workflow provider base class.
    """

    context = RuntimeContext(
        env=dict(env),
        cancel_check=cancel_check,
        download_dir=download_dir,
        artifact_mode=artifact_mode,
    )
    runtime: BrowserRuntimeConfig | None = None
    try:
        runtime = load_runtime_config(env, provider=provider_key, doi=target.doi)
        runtime = _runtime_with_preflight_profile(
            runtime,
            env=env,
            provider=provider_key,
            profile_dir=profile_dir,
        )
        ensure_runtime_ready(runtime)
        ieee_article_match = (
            re.search(r"/document/([^/?#]+)", target.url)
            if provider_key == "ieee"
            else None
        )
        ieee_article_number = normalize_text(
            ieee_article_match.group(1) if ieee_article_match else ""
        )
        html_result = fetch_html_with_browser(
            [target.url],
            publisher=provider_key,
            config=runtime,
            readiness=BrowserHtmlReadiness(
                wait_for_article_body=False,
                selector="#article" if provider_key == "ieee" else None,
                selector_text=ieee_article_number or None,
                require_selector=provider_key == "ieee",
            ),
            wait_seconds=(
                IEEE_PREFLIGHT_READINESS_WAIT_SECONDS if provider_key == "ieee" else 2
            ),
            runtime_context=context,
        )
        diagnostics = dict(html_result.diagnostics or {})
        return _ready_result(
            provider_key,
            target_url=target.url,
            final_url=html_result.final_url,
            title=html_result.title,
            profile_dir=_profile_dir(runtime),
            diagnostics=diagnostics,
        )
    except RequestCancelledError:
        raise
    except BrowserRuntimeFailure as exc:
        final_url_value = exc.details.get("final_url")
        final_url = (
            normalize_text(str(final_url_value.get("url") or ""))
            if isinstance(final_url_value, Mapping)
            else normalize_text(str(final_url_value or ""))
        )
        return _failure_result(
            provider_key,
            target_url=target.url,
            final_url=final_url or None,
            title=normalize_text(str(exc.details.get("title_summary") or "")) or None,
            profile_dir=(_profile_dir(runtime) if runtime is not None else profile_dir),
            reason_code=exc.kind,
            stage=normalize_text(str(exc.details.get("stage") or "")) or None,
            message=exc.message,
            diagnostics=exc.details,
            diagnostic_context=context,
        )
    except ProviderFailure as exc:
        return _failure_result(
            provider_key,
            target_url=target.url,
            profile_dir=(_profile_dir(runtime) if runtime is not None else profile_dir),
            reason_code=exc.code,
            stage=exc.diagnostics.stage,
            message=exc.message,
            diagnostics=exc.diagnostics.details,
            diagnostic_context=context,
        )
    except Exception as exc:  # noqa: BLE001 - preserve one provider result.
        return _failure_result(
            provider_key,
            target_url=target.url,
            profile_dir=(_profile_dir(runtime) if runtime is not None else profile_dir),
            reason_code=ERROR,
            stage="preflight",
            message=normalize_text(str(exc)) or exc.__class__.__name__,
            diagnostic_context=context,
        )
    finally:
        context.close()


def _preflight_metadata(target: AuthTarget) -> dict[str, Any]:
    return {
        "doi": target.doi,
        "landing_page_url": target.url,
    }


def _preflight_title_from_payload(raw_payload: Any) -> str | None:
    content = getattr(raw_payload, "content", None)
    diagnostics = getattr(content, "diagnostics", None)
    extraction = (
        diagnostics.get("extraction") if isinstance(diagnostics, Mapping) else None
    )
    if isinstance(extraction, Mapping):
        title = normalize_text(str(extraction.get("title") or ""))
        if title:
            return title
    return None


def _preflight_deps(
    env: Mapping[str, str],
    *,
    storage_path: dict[str, Path | None],
    explicit_profile_dir: Path | None = None,
) -> BrowserWorkflowDeps:
    base_deps = default_browser_workflow_deps()

    def load_preflight_runtime_config(
        runtime_env: Mapping[str, str], *, provider: str, doi: str
    ) -> BrowserRuntimeConfig:
        runtime = load_runtime_config(runtime_env, provider=provider, doi=doi)
        runtime = _runtime_with_preflight_profile(
            runtime,
            env=env,
            provider=provider,
            profile_dir=explicit_profile_dir,
        )
        storage_path["value"] = _profile_dir(runtime)
        return runtime

    return replace(
        base_deps,
        load_runtime_config=load_preflight_runtime_config,
        ensure_runtime_ready=ensure_runtime_ready,
        fetch_html_with_browser=fetch_html_with_browser,
    )


def _preflight_target(provider_key: str, target_url: str | None) -> AuthTarget | None:
    default_target = AUTH_TARGETS.get(provider_key)
    normalized_url = normalize_text(target_url)
    if not normalized_url:
        return default_target
    doi = (
        extract_doi_from_url(normalized_url)
        or extract_doi(normalized_url)
        or getattr(default_target, "doi", None)
    )
    if not doi:
        return None
    return AuthTarget(doi=doi, url=normalized_url)


def preflight_browser_provider(
    provider: str,
    *,
    env: Mapping[str, str],
    target_url: str | None = None,
    profile_dir: Path | None = None,
    cancel_check: Callable[[], bool] | None = None,
    download_dir: Path | None = None,
    artifact_mode: ArtifactMode = "none",
) -> BrowserPreflightResult:
    provider_key = normalize_text(provider).lower()
    if provider_key not in browser_preflight_provider_names():
        raise _unsupported_provider_failure(provider)

    target = _preflight_target(provider_key, target_url)
    if target is None:
        return _failure_result(
            provider_key,
            reason_code=ERROR,
            stage="target_resolution",
            message=(
                f"No built-in browser preflight URL or usable custom URL/DOI is "
                f"configured for {provider_display_name(provider_key)}."
            ),
        )

    # Native profiles always persist; this flag controls JSON export only.

    storage_path: dict[str, Path | None] = {"value": None}
    context: RuntimeContext | None = None
    try:
        if provider_key == "ieee":
            return _preflight_generic_browser_route(
                provider_key,
                target,
                env=env,
                profile_dir=profile_dir,
                cancel_check=cancel_check,
                download_dir=download_dir,
                artifact_mode=artifact_mode,
            )
        client = _provider_client(provider_key, env=env)
        deps = _preflight_deps(
            env,
            storage_path=storage_path,
            explicit_profile_dir=profile_dir,
        )
        context = RuntimeContext(
            env=dict(env),
            cancel_check=cancel_check,
            download_dir=download_dir,
            artifact_mode=artifact_mode,
        )
        bootstrap = deps.bootstrap_browser_workflow(
            client,
            target.doi,
            _preflight_metadata(target),
            context=context,
            deps=deps,
        )
        if bootstrap.runtime is not None:
            storage_path["value"] = _profile_dir(bootstrap.runtime)
        raw_payload = bootstrap.html_payload
        if raw_payload is None:
            failure_diagnostics = dict(bootstrap.html_failure_diagnostics or {})
            page_diagnostic = failure_diagnostics.get("page_diagnostic")
            if not isinstance(page_diagnostic, Mapping):
                page_diagnostic = {}
            final_diagnostic = page_diagnostic.get("final")
            if not isinstance(final_diagnostic, Mapping):
                final_diagnostic = {}
            browser_failure = failure_diagnostics.get("browser_failure")
            if not isinstance(browser_failure, Mapping):
                browser_failure = {}
            failure_stage = (
                normalize_text(str(failure_diagnostics.get("stage") or ""))
                or normalize_text(str(browser_failure.get("stage") or ""))
                or "html_extraction"
            )
            return _failure_result(
                provider_key,
                target_url=target.url,
                final_url=normalize_text(str(final_diagnostic.get("url") or ""))
                or None,
                title=normalize_text(str(page_diagnostic.get("title_summary") or ""))
                or None,
                profile_dir=storage_path["value"],
                reason_code=bootstrap.html_failure_reason,
                stage=failure_stage,
                message=bootstrap.html_failure_message,
                diagnostics=failure_diagnostics,
                diagnostic_context=context,
            )
    except RequestCancelledError:
        raise
    except BrowserRuntimeFailure as exc:
        return _failure_result(
            provider_key,
            target_url=target.url,
            profile_dir=storage_path["value"],
            reason_code=exc.kind,
            stage=normalize_text(str(exc.details.get("stage") or "")) or None,
            message=exc.message,
            diagnostics=getattr(exc, "details", None),
            diagnostic_context=context,
        )
    except ProviderFailure as exc:
        return _failure_result(
            provider_key,
            target_url=target.url,
            profile_dir=storage_path["value"],
            reason_code=exc.code,
            stage=exc.diagnostics.stage,
            message=exc.message,
            diagnostics=exc.diagnostics.details,
            diagnostic_context=context,
        )
    except Exception as exc:  # noqa: BLE001 - preflight records per-provider failures.
        message = normalize_text(str(exc)) or exc.__class__.__name__
        return _failure_result(
            provider_key,
            target_url=target.url,
            profile_dir=storage_path["value"],
            reason_code=ERROR,
            stage="preflight",
            message=message,
            diagnostic_context=context,
        )
    finally:
        if context is not None:
            with contextlib.suppress(Exception):
                context.close()

    return _ready_result(
        provider_key,
        target_url=target.url,
        final_url=normalize_text(raw_payload.content.source_url) or None,
        title=_preflight_title_from_payload(raw_payload),
        profile_dir=storage_path["value"],
        diagnostics=dict(
            getattr(getattr(raw_payload, "content", None), "diagnostics", {}) or {}
        ),
    )


def run_browser_provider_preflight(
    *,
    providers: Iterable[str] | None = None,
    timeout_ms: int | None = None,
    browser_user_agent: str | None = None,
    cancel_check: Callable[[], bool] | None = None,
    target_url: str | None = None,
    profile_dir: Path | None = None,
    cancel_as_result: bool = False,
    on_result: Callable[[BrowserPreflightResult, int, int], None] | None = None,
    runtime_options: BrowserPreflightRuntimeOptions | None = None,
) -> list[BrowserPreflightResult]:
    active_runtime_options = runtime_options or BrowserPreflightRuntimeOptions()
    runtime_env = _runtime_env(
        active_runtime_options.env,
        timeout_ms=timeout_ms,
        browser_user_agent=browser_user_agent,
    )
    selected_providers = (
        _dedupe_providers(providers)
        if providers is not None
        else browser_preflight_provider_names()
    )
    if (target_url is not None or profile_dir is not None) and len(
        selected_providers
    ) != 1:
        raise ProviderFailure(
            ERROR,
            "target_url and profile_dir require exactly one preflight provider.",
        )
    results: list[BrowserPreflightResult] = []
    total = len(selected_providers)
    for provider in selected_providers:
        if cancel_check is not None and cancel_check():
            if not cancel_as_result:
                raise RequestCancelledError("Request cancelled.")
            result = _failure_result(
                provider,
                target_url=target_url,
                reason_code="request_cancelled",
                stage="not_started",
                message="Browser preflight was cancelled before this provider ran.",
            )
            results.append(result)
            if on_result is not None:
                on_result(result, len(results), total)
            break
        try:
            result = preflight_browser_provider(
                provider,
                env=runtime_env,
                target_url=target_url,
                profile_dir=profile_dir,
                cancel_check=cancel_check,
                download_dir=active_runtime_options.download_dir,
                artifact_mode=active_runtime_options.artifact_mode,
            )
        except RequestCancelledError:
            if not cancel_as_result:
                raise
            result = _failure_result(
                provider,
                target_url=target_url,
                profile_dir=profile_dir,
                reason_code="request_cancelled",
                stage="preflight",
                message="Browser preflight was cancelled while this provider ran.",
            )
            results.append(result)
            if on_result is not None:
                on_result(result, len(results), total)
            break
        results.append(result)
        if on_result is not None:
            on_result(result, len(results), total)
        if result.status == "cancelled":
            break
    return results

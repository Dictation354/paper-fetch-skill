"""Html page."""

from __future__ import annotations

import contextlib
import logging
import time
import urllib.parse
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from ...browser_runtime_policy import engine_name
from ...extraction.html.signals import (
    summarize_html,
    summarize_visible_html,
)
from ...http import RequestCancelledError, diagnostic_url_payload
from ...page_diagnostics import PageDiagnosticRequest, capture_page_diagnostic
from ...provider_catalog import compile_route_execution_policy_for_kind
from ...quality.access_boundary import propagate_paywall
from ...quality.html_signals import looks_like_abstract_redirect
from ...reason_codes import (
    ABSTRACT_ONLY,
    AWS_WAF_CHALLENGE,
    BROWSER_CONTEXT_CREATE_FAILED,
    BROWSER_PAGE_CREATE_FAILED,
    CLOUDFLARE_CHALLENGE,
    PUBLISHER_ACCESS_DENIED,
    PUBLISHER_PAYWALL,
    REDIRECTED_TO_ABSTRACT,
)
from ...utils import normalize_text
from .._atypon_browser_workflow_profiles import publisher_profile
from ..base import ProviderFailure
from .context import open_browser_context
from .navigation import call_browser_operation, navigate_page
from .seed import (
    browser_context_seed_from_mapping,
    browser_context_seed_from_session,
    filter_browser_cookies_for_url,
    merge_browser_context_seeds,
)
from .telemetry import (
    browser_page_user_agent,
)
from .types import (
    BrowserHtmlFetchOptions,
    BrowserHtmlReadiness,
    BrowserRuntimeConfig,
    BrowserRuntimeFailure,
)

if TYPE_CHECKING:
    from ...runtime import RuntimeContext

logger = logging.getLogger("paper_fetch.providers.browser_runtime")

DEFAULT_BROWSER_HTML_READINESS = BrowserHtmlReadiness()
DEFAULT_BROWSER_HTML_FETCH_OPTIONS = BrowserHtmlFetchOptions()
_HTTP_ACCESS_STATUS_REVIEW_KEY = "http_access_status_review"
_MAIN_CONTEXT_SNAPSHOT_PROVIDERS = frozenset({"pnas", "science", "wiley", "elsevier"})
_MAIN_CONTEXT_HTML_SNAPSHOT_SCRIPT = """
() => ({
  html: (document.doctype ? new XMLSerializer().serializeToString(document.doctype) + '\\n' : '')
    + document.documentElement.outerHTML,
  title: document.title,
  url: location.href,
})
"""
_STABLE_BROWSER_ACCESS_FAILURE_KINDS = frozenset(
    {
        ABSTRACT_ONLY,
        AWS_WAF_CHALLENGE,
        CLOUDFLARE_CHALLENGE,
        PUBLISHER_ACCESS_DENIED,
        PUBLISHER_PAYWALL,
        REDIRECTED_TO_ABSTRACT,
        "iop_captcha_challenge",
        "iop_radware_challenge",
    }
)


def _safe_int(value: Any, *, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_close(value: Any) -> None:
    if value is None:
        return
    with contextlib.suppress(Exception):
        value.close()


def _same_site_navigation(candidate_url: str, final_url: str) -> bool:
    candidate_host = normalize_text(
        urllib.parse.urlsplit(candidate_url).hostname
    ).lower()
    final_host = normalize_text(urllib.parse.urlsplit(final_url).hostname).lower()
    if not candidate_host or not final_host:
        return False
    return bool(
        final_host == candidate_host
        or final_host.endswith(f".{candidate_host}")
        or candidate_host.endswith(f".{final_host}")
    )


def _cookie_state(seed: Mapping[str, Any] | None) -> dict[tuple[str, str, str], str]:
    state: dict[tuple[str, str, str], str] = {}
    for cookie in list((seed or {}).get("browser_cookies") or []):
        if not isinstance(cookie, Mapping):
            continue
        key = (
            normalize_text(str(cookie.get("name") or "")),
            normalize_text(str(cookie.get("domain") or "")).lower(),
            normalize_text(str(cookie.get("path") or "")) or "/",
        )
        if key[0]:
            state[key] = str(cookie.get("value") or "")
    return state


def _cookie_delta(
    before: Mapping[str, Any] | None,
    after: Mapping[str, Any] | None,
) -> dict[str, int]:
    before_state = _cookie_state(before)
    after_state = _cookie_state(after)
    return {
        "added": len(after_state.keys() - before_state.keys()),
        "updated": sum(
            1
            for key in before_state.keys() & after_state.keys()
            if before_state[key] != after_state[key]
        ),
        "removed": len(before_state.keys() - after_state.keys()),
    }


def _build_session_context_seed(
    browser_context: Any,
    *,
    page: Any,
    final_url: str,
    configured_user_agent: str,
    backend_name: str,
    deadline: float = float("inf"),
) -> dict[str, Any]:
    seed = browser_context_seed_from_session(
        browser_context,
        final_url=final_url,
        user_agent=configured_user_agent
        or browser_page_user_agent(page, deadline=deadline),
        backend=backend_name,
    )
    return merge_browser_context_seeds(
        seed,
        {
            "paper_fetch_html_fetcher": backend_name,
            "diagnostics": {
                "browser_backend": backend_name,
                "browser_engine": engine_name(backend_name),
            },
        },
    )


def _navigate_browser_page(page: Any, *, url: str, timeout_ms: int) -> Any:
    return navigate_page(
        page, url, wait_until="commit", timeout=timeout_ms, mode="html"
    )


def _main_context_html_snapshot(
    page: Any,
    *,
    runtime_context: RuntimeContext | None = None,
    deadline: float = float("inf"),
) -> tuple[str, str, str] | None:
    """Capture one document synchronously, falling back on a navigation race."""
    if runtime_context is not None:
        runtime_context.raise_if_cancelled()
    try:
        before_url = str(page.url or "")
        raw = call_browser_operation(
            page,
            "evaluate",
            _MAIN_CONTEXT_HTML_SNAPSHOT_SCRIPT,
            deadline=deadline,
            cancel_check=runtime_context.raise_if_cancelled
            if runtime_context
            else None,
        )
        if runtime_context is not None:
            runtime_context.raise_if_cancelled()
        if not isinstance(raw, Mapping):
            return None
        html, title, url = (raw.get(key) for key in ("html", "title", "url"))
        if (
            not isinstance(html, str)
            or not html.strip()
            or not isinstance(title, str)
            or not isinstance(url, str)
            or not url.strip()
            or url != before_url
            or url != str(page.url or "")
        ):
            return None
        return html, normalize_text(title), url
    except RequestCancelledError:
        raise
    except Exception:
        return None


def _prepare_provider_browser_page(
    page: Any,
    *,
    publisher: str,
    timeout_ms: int,
    candidate_trace: dict[str, Any],
    runtime_context: RuntimeContext | None = None,
) -> None:
    prepare_browser_page = publisher_profile(publisher).prepare_browser_page
    if prepare_browser_page is None:
        return
    preparation_started = time.monotonic()
    try:
        preparation = prepare_browser_page(
            page,
            timeout_ms=timeout_ms,
            cancel_check=(
                runtime_context.raise_if_cancelled
                if runtime_context is not None
                else None
            ),
        )
        if isinstance(preparation, Mapping):
            candidate_trace["provider_page_preparation"] = dict(preparation)
    except RequestCancelledError:
        raise
    except Exception as exc:
        propagate_paywall(exc)
        candidate_trace["provider_page_preparation"] = {
            "attempted": True,
            "error_type": type(exc).__name__,
        }
    candidate_trace["provider_page_preparation_seconds"] = round(
        time.monotonic() - preparation_started,
        3,
    )


def _browser_html_summary(publisher: str, html_text: str) -> str:
    if normalize_text(publisher).lower() == "ieee":
        return summarize_visible_html(html_text)
    return summarize_html(html_text)


def _browser_page_failure_details(
    *,
    trace: Mapping[str, Any],
    runtime_context: RuntimeContext | None,
    request: PageDiagnosticRequest,
) -> dict[str, Any]:
    details: dict[str, Any] = {
        "trace": dict(trace),
        "stage": request.stage,
        "final_url": diagnostic_url_payload(request.final_url or ""),
        "response_status": request.response_status,
        "title_summary": (request.title or "")[:500] or None,
        "page_summary": (request.summary or "")[:1000] or None,
    }
    if request.failure_code == "aws_waf_challenge":
        details.update({"challenge_provider": "aws_waf"})
    if runtime_context is None:
        return details
    diagnostic = capture_page_diagnostic(runtime_context, request)
    details["failure_diagnostic"] = diagnostic
    diagnostic_path = normalize_text(str(diagnostic.get("diagnostic_path") or ""))
    if diagnostic_path:
        details["diagnostic_path"] = diagnostic_path
    return details


def _lightweight_seed_rejection(
    *,
    status: int | None,
    requested_url: str,
    final_url: str,
    detected: Any | None,
) -> tuple[str, str] | None:
    if status is not None and status >= 400:
        return f"http_{status}", f"Browser warm navigation returned HTTP {status}."
    if not _same_site_navigation(requested_url, final_url):
        return (
            "warm_cross_site_redirect",
            "Browser warm navigation left the provider host.",
        )
    if looks_like_abstract_redirect(requested_url, final_url):
        return (
            REDIRECTED_TO_ABSTRACT,
            "Browser warm navigation redirected to an abstract page.",
        )
    if detected is not None:
        return detected.reason, detected.message
    return None


def _candidate_deadline_failure(
    last_failure: BrowserRuntimeFailure | None,
    *,
    trace: Mapping[str, Any],
) -> BrowserRuntimeFailure:
    timeout_failure = BrowserRuntimeFailure(
        "browser_connect_timeout",
        "Browser HTML request deadline was exhausted before another candidate.",
        details={"trace": dict(trace)},
    )
    if (
        last_failure is None
        or normalize_text(last_failure.kind).lower()
        not in _STABLE_BROWSER_ACCESS_FAILURE_KINDS
    ):
        return timeout_failure

    details = dict(last_failure.details or {})
    details["trace"] = dict(trace)
    details["candidate_deadline_failure"] = {
        "failure_code": timeout_failure.kind,
        "message": timeout_failure.message,
    }
    last_failure.details = details
    return last_failure


def _candidate_failure_outcome(
    observed_failure: BrowserRuntimeFailure | None,
    candidate_failure: BrowserRuntimeFailure,
    *,
    trace: Mapping[str, Any],
) -> BrowserRuntimeFailure:
    """Keep an observed access boundary ahead of later transport failures."""

    if (
        observed_failure is None
        or normalize_text(observed_failure.kind).lower()
        not in _STABLE_BROWSER_ACCESS_FAILURE_KINDS
        or normalize_text(candidate_failure.kind).lower()
        in _STABLE_BROWSER_ACCESS_FAILURE_KINDS
    ):
        return candidate_failure

    details = dict(observed_failure.details or {})
    details["trace"] = dict(trace)
    subsequent_failures = list(details.get("subsequent_candidate_failures") or [])
    subsequent_failures.append(
        {
            "failure_code": candidate_failure.kind,
            "message": candidate_failure.message,
        }
    )
    details["subsequent_candidate_failures"] = subsequent_failures
    observed_failure.details = details
    return observed_failure


def _seed_browser_html_context(
    browser_context: Any,
    *,
    browser_context_seed: Mapping[str, Any] | None,
    candidate_url: str | None,
    trace: dict[str, Any],
) -> None:
    """Apply a transient provider-scoped cookie seed before page navigation."""

    typed_seed = browser_context_seed_from_mapping(browser_context_seed)
    cookies = filter_browser_cookies_for_url(
        list(typed_seed.get("browser_cookies") or []),
        candidate_url,
    )
    seed_trace: dict[str, Any] = {
        "provided": browser_context_seed is not None,
        "cookie_count": len(cookies),
        "applied": False,
        "user_agent_reused": False,
    }
    trace["browser_context_seed"] = seed_trace
    if not cookies:
        seed_trace["reason"] = "no_compatible_cookies"
        return
    try:
        browser_context.add_cookies(cookies)
    except Exception as exc:
        seed_trace["reason"] = "cookie_injection_failed"
        seed_trace["error_type"] = type(exc).__name__
        raise BrowserRuntimeFailure(
            "invalid_browser_context_seed",
            "Failed to apply transient browser cookies before HTML retry.",
            browser_context_seed=typed_seed,
            details={"trace": trace},
        ) from exc
    seed_trace["applied"] = True
    seed_trace["reason"] = "cookies_applied"


def _active_browser_resource_types(
    *,
    disable_media: bool,
    options: BrowserHtmlFetchOptions,
) -> set[str]:
    configured = {
        normalize_text(str(item)).lower()
        for item in (options.blocked_resource_types or ())
        if normalize_text(str(item))
    }
    if disable_media:
        configured.add("media")
    return configured


def _open_browser_html_context(
    config: BrowserRuntimeConfig,
    *,
    runtime_context: RuntimeContext | None,
    shared_page_session: Any | None,
    trace: dict[str, Any],
) -> tuple[Any, Any, Any | None]:
    manager = None
    browser_context = None
    page = None
    reused = False
    connect_started = time.monotonic()
    try:
        if (
            shared_page_session is not None
            and shared_page_session.context is not None
            and shared_page_session.page is not None
        ):
            reused = True
            manager = shared_page_session.manager
            browser_context = shared_page_session.context
            page = shared_page_session.page
        else:
            manager, browser_context = open_browser_context(
                config,
                runtime_context=runtime_context,
            )
        trace["runtime_page_reused"] = reused
        trace["browser_connect_seconds"] = round(time.monotonic() - connect_started, 3)
        return manager, browser_context, page
    except (BrowserRuntimeFailure, ProviderFailure, RequestCancelledError):
        if not reused:
            _safe_close(manager)
        raise
    except Exception as exc:
        trace["browser_connect_seconds"] = round(time.monotonic() - connect_started, 3)
        message = normalize_text(str(exc)) or "Browser context creation failed."
        if not reused:
            _safe_close(manager)
        raise BrowserRuntimeFailure(
            BROWSER_CONTEXT_CREATE_FAILED,
            message,
            details={
                "trace": trace,
                "browser_failure": {
                    "stage": "browser_context_create",
                    "code": BROWSER_CONTEXT_CREATE_FAILED,
                    "message": message,
                },
            },
        ) from exc


def _ensure_browser_html_page(
    browser_context: Any,
    page: Any | None,
    *,
    manager: Any,
    shared_page_session: Any | None,
    trace: dict[str, Any],
) -> Any:
    if page is not None:
        return page
    try:
        page = browser_context.new_page()
        if shared_page_session is not None:
            shared_page_session.bind(
                manager=manager,
                context=browser_context,
                page=page,
            )
        return page
    except Exception as exc:
        message = normalize_text(str(exc)) or "Browser page creation failed."
        raise BrowserRuntimeFailure(
            BROWSER_PAGE_CREATE_FAILED,
            message,
            details={
                "trace": trace,
                "browser_failure": {
                    "stage": "browser_page_create",
                    "code": BROWSER_PAGE_CREATE_FAILED,
                    "message": message,
                },
            },
        ) from exc


def _browser_route_timeout_ms(
    publisher: str,
    *,
    configured_timeout_ms: int,
) -> int:
    """Cap the caller budget with the catalog-compiled browser route timeout."""

    try:
        route_timeout_ms = (
            compile_route_execution_policy_for_kind(
                publisher,
                "html",
                prefer_transport="browser",
            ).timeout_seconds
            * 1000
        )
    except ValueError:
        route_timeout_ms = configured_timeout_ms
    return min(configured_timeout_ms, route_timeout_ms)


def _browser_html_deadline(
    *,
    started_at: float,
    timeout_ms: int,
    runtime_context: RuntimeContext | None,
) -> float:
    deadline = started_at + (timeout_ms / 1000.0)
    if (
        runtime_context is not None
        and runtime_context.browser_deadline_monotonic is not None
    ):
        return min(deadline, runtime_context.browser_deadline_monotonic)
    return deadline


def _install_page_route_filter(
    page: Any,
    *,
    active_blocked_resource_types: set[str],
    empty_script_response_urls: frozenset[str],
    empty_request: Callable[[str], bool] | None,
    trace: dict[str, Any],
) -> Callable[[Any], None] | None:
    if not (
        active_blocked_resource_types or empty_script_response_urls or empty_request
    ):
        return None
    observed_blocked_resource_types: set[str] = set()

    def route_handler(route: Any) -> None:
        try:
            resource_type = normalize_text(
                str(route.request.resource_type or "")
            ).lower()
            request_url = str(route.request.url or "")
            if resource_type == "script" and request_url in empty_script_response_urls:
                try:
                    route.fulfill(
                        status=200,
                        content_type="application/javascript",
                        body="",
                    )
                except Exception:
                    with contextlib.suppress(Exception):
                        route.continue_()
                else:
                    trace["empty_script_response_count"] = (
                        int(trace.get("empty_script_response_count") or 0) + 1
                    )
                return
            sidebar_metrics = bool(empty_request and empty_request(request_url))
            if resource_type in active_blocked_resource_types or sidebar_metrics:
                trace["blocked_request_count"] = (
                    int(trace.get("blocked_request_count") or 0) + 1
                )
                observed_blocked_resource_types.add(resource_type)
                trace["blocked_request_types"] = sorted(observed_blocked_resource_types)
                if sidebar_metrics:
                    trace["blocked_sidebar_metrics_count"] = (
                        int(trace.get("blocked_sidebar_metrics_count") or 0) + 1
                    )
                route.abort()
                return
            route.continue_()
        except Exception:
            with contextlib.suppress(Exception):
                route.continue_()

    try:
        page.route("**/*", route_handler)
    except Exception:
        return None
    return route_handler


def _capture_browser_html(
    page: Any,
    *,
    use_main_context_snapshot: bool,
    runtime_context: RuntimeContext | None,
    candidate_url: str,
    deadline: float,
) -> tuple[str, str, str]:
    snapshot = (
        _main_context_html_snapshot(
            page, runtime_context=runtime_context, deadline=deadline
        )
        if use_main_context_snapshot
        else None
    )
    if snapshot is not None:
        return snapshot
    final_url = normalize_text(str(getattr(page, "url", "") or "")) or candidate_url
    cancel_check = runtime_context.raise_if_cancelled if runtime_context else None
    content = call_browser_operation(
        page, "content", deadline=deadline, cancel_check=cancel_check
    )
    title = call_browser_operation(
        page, "title", deadline=deadline, cancel_check=cancel_check
    )
    return str(content or ""), normalize_text(str(title or "")), final_url

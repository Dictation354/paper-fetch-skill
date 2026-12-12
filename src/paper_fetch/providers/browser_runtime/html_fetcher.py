"""Browser HTML candidate navigation, atomic DOM snapshots, and context warming."""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from ...browser_runtime_policy import engine_name
from ...http import RequestCancelledError, diagnostic_url_payload
from ...quality.access_boundary import propagate_paywall
from ...utils import normalize_text
from .._registry import BrowserPagePolicy, provider_bundle
from ..browser_workflow.fetchers.context import (
    _runtime_figure_page_session,
    runtime_article_page_session,
)
from .html_candidate import (
    _complete_full_html_candidate,
    _complete_lightweight_seed_candidate,
)
from .html_documents import _OwnedDocumentTracker as _OwnedDocumentTracker
from .html_documents import (
    _record_http_access_status_review as _record_http_access_status_review,
)
from .html_documents import (
    _reject_http_access_status_review as _reject_http_access_status_review,
)
from .html_page import _HTTP_ACCESS_STATUS_REVIEW_KEY as _HTTP_ACCESS_STATUS_REVIEW_KEY
from .html_page import (
    _MAIN_CONTEXT_HTML_SNAPSHOT_SCRIPT as _MAIN_CONTEXT_HTML_SNAPSHOT_SCRIPT,
)
from .html_page import (
    _MAIN_CONTEXT_SNAPSHOT_PROVIDERS as _MAIN_CONTEXT_SNAPSHOT_PROVIDERS,
)
from .html_page import (
    DEFAULT_BROWSER_HTML_FETCH_OPTIONS as DEFAULT_BROWSER_HTML_FETCH_OPTIONS,
)
from .html_page import DEFAULT_BROWSER_HTML_READINESS as DEFAULT_BROWSER_HTML_READINESS
from .html_page import (
    _active_browser_resource_types,
    _browser_html_deadline,
    _browser_route_timeout_ms,
    _cookie_delta,
    _ensure_browser_html_page,
    _install_page_route_filter,
    _navigate_browser_page,
    _open_browser_html_context,
    _safe_close,
    _safe_int,
    _seed_browser_html_context,
)
from .html_page import _browser_html_summary as _browser_html_summary
from .html_page import _browser_page_failure_details as _browser_page_failure_details
from .html_page import _build_session_context_seed as _build_session_context_seed
from .html_page import _candidate_deadline_failure as _candidate_deadline_failure
from .html_page import _candidate_failure_outcome as _candidate_failure_outcome
from .html_page import _capture_browser_html as _capture_browser_html
from .html_page import _lightweight_seed_rejection as _lightweight_seed_rejection
from .html_page import _main_context_html_snapshot as _main_context_html_snapshot
from .html_page import _prepare_provider_browser_page as _prepare_provider_browser_page
from .html_page import logger as logger
from .seed import (
    merge_browser_context_seeds,
)
from .telemetry import (
    _bounded_diagnostic_text,
    _install_page_diagnostic_listeners,
    _remove_page_diagnostic_listeners,
)
from .types import (
    DEFAULT_BROWSER_RUNTIME_WAIT_SECONDS,
    BrowserFetchedHtml,
    BrowserHtmlFetchOptions,
    BrowserHtmlReadiness,
    BrowserRuntimeConfig,
    BrowserRuntimeFailure,
    BrowserWarmResult,
)

if TYPE_CHECKING:
    from ...runtime import RuntimeContext


def fetch_browser_html(
    candidate_urls: list[str],
    *,
    publisher: str,
    config: BrowserRuntimeConfig,
    wait_seconds: int = DEFAULT_BROWSER_RUNTIME_WAIT_SECONDS,
    max_timeout_ms: int | None = None,
    disable_media: bool = False,
    readiness: BrowserHtmlReadiness = DEFAULT_BROWSER_HTML_READINESS,
    runtime_context: RuntimeContext | None = None,
    browser_context_seed: Mapping[str, Any] | None = None,
    options: BrowserHtmlFetchOptions = DEFAULT_BROWSER_HTML_FETCH_OPTIONS,
) -> BrowserFetchedHtml:
    if not candidate_urls:
        raise BrowserRuntimeFailure(
            "empty_html_attempts", "No publisher HTML candidates were attempted."
        )
    backend_name = config.backend
    active_blocked_resource_types = _active_browser_resource_types(
        disable_media=disable_media,
        options=options,
    )
    empty_script_response_urls = frozenset(
        str(item).strip()
        for item in options.empty_script_response_urls
        if str(item).strip()
    )
    try:
        page_policy = provider_bundle(publisher).browser_page_policy
    except KeyError:
        page_policy = BrowserPagePolicy()

    last_failure: BrowserRuntimeFailure | None = None
    latest_browser_context_seed: Mapping[str, Any] | None = None
    caller_timeout_ms = (
        config.timeout_ms
        if max_timeout_ms is None
        else min(config.timeout_ms, max(1, max_timeout_ms))
    )
    timeout_ms = _browser_route_timeout_ms(
        publisher,
        configured_timeout_ms=caller_timeout_ms,
    )
    artifact_dir = config.artifact_dir / backend_name
    configured_user_agent = normalize_text(config.user_agent)
    normalized_wait_for_selector = normalize_text(readiness.selector)
    trace: dict[str, Any] = {
        "backend": backend_name,
        "engine": engine_name(backend_name),
        "candidate_count": len(candidate_urls),
        "candidates": [],
        "navigation_count": 0,
        "media_blocking": "media" in active_blocked_resource_types,
        "blocked_resource_types": sorted(active_blocked_resource_types),
        "blocked_request_count": 0,
        "blocked_request_types": [],
        "empty_script_response_count": 0,
        "lightweight_seed_only": bool(options.lightweight_seed_only),
        "article_body_wait_enabled": bool(readiness.wait_for_article_body),
        "selector_wait_enabled": bool(normalized_wait_for_selector),
        "wait_for_selector": normalized_wait_for_selector or None,
        "native_profile_write_enabled": True,
        "readiness_budget_seconds": options.readiness_budget_seconds,
        "runtime_page_reuse_enabled": bool(options.reuse_runtime_page),
    }
    overall_started = time.monotonic()
    local_deadline = _browser_html_deadline(
        started_at=overall_started,
        timeout_ms=timeout_ms,
        runtime_context=runtime_context,
    )
    trace["timeout_budget_ms"] = timeout_ms
    readiness_deadline: float | None = None

    def remaining_timeout_ms() -> int:
        remaining = max(0.0, local_deadline - time.monotonic())
        if remaining <= 0:
            return 0
        return max(1, min(timeout_ms, int(remaining * 1000)))

    manager = None
    browser_context = None
    page = None
    page_diagnostic_listeners: list[tuple[str, Callable[[Any], None]]] = []
    document_request_diagnostics: dict[int, tuple[dict[str, Any], float]] = {}
    if options.retain_article_page:
        shared_page_session = runtime_article_page_session(
            runtime_context, publisher, create=True
        )
        if shared_page_session is not None:
            shared_page_session.close()
    else:
        shared_page_session = (
            _runtime_figure_page_session(runtime_context, create=True)
            if options.reuse_runtime_page
            else None
        )
    route_handler = None
    retained_url = None

    try:
        if runtime_context is not None:
            runtime_context.raise_if_cancelled()
        launch_config = (
            replace(config, timeout_ms=max(1, remaining_timeout_ms()))
            # A shared profile starts the request's browser budget at admission.
            # Keep the configured budget for subsequent attachment clicks.
            # The HTML operation uses its own local_deadline below.
            if not (
                runtime_context is not None and runtime_context.asset_profile == "all"
            )
            else config
        )
        manager, browser_context, page = _open_browser_html_context(
            launch_config,
            runtime_context=runtime_context,
            shared_page_session=shared_page_session,
            trace=trace,
        )
        overall_started = time.monotonic()
        local_deadline = _browser_html_deadline(
            started_at=overall_started,
            timeout_ms=timeout_ms,
            runtime_context=runtime_context,
        )
        trace["persistent_profile"] = (
            runtime_context.browser_profile_diagnostics(browser_context)
            if runtime_context is not None
            else dict(getattr(manager, "diagnostics", {}))
        )
        if trace.get("runtime_page_reused"):
            trace["browser_context_seed"] = {
                "provided": browser_context_seed is not None,
                "applied": False,
                "reason": "reused_runtime_page_context",
            }
        else:
            _seed_browser_html_context(
                browser_context,
                browser_context_seed=browser_context_seed,
                candidate_url=candidate_urls[0] if candidate_urls else None,
                trace=trace,
            )
        page = _ensure_browser_html_page(
            browser_context,
            page,
            manager=manager,
            shared_page_session=shared_page_session,
            trace=trace,
        )
        (
            page_diagnostic_listeners,
            document_request_diagnostics,
        ) = _install_page_diagnostic_listeners(page, trace)

        owned_tracker = _OwnedDocumentTracker(
            hosts=set(page_policy.document_hosts),
            page_policy=page_policy,
        )
        owned_tracker.install(page, page_diagnostic_listeners)
        route_handler = _install_page_route_filter(
            page,
            active_blocked_resource_types=active_blocked_resource_types,
            empty_script_response_urls=empty_script_response_urls,
            empty_request=page_policy.empty_request,
            trace=trace,
        )

        for url in candidate_urls:
            if runtime_context is not None:
                runtime_context.raise_if_cancelled()
            candidate_timeout_ms = remaining_timeout_ms()
            if candidate_timeout_ms <= 0:
                trace["deadline_exhausted"] = True
                last_failure = _candidate_deadline_failure(
                    last_failure,
                    trace=trace,
                )
                break
            normalized_url = normalize_text(url)
            if not normalized_url:
                continue

            candidate_trace: dict[str, Any] = {
                **diagnostic_url_payload(normalized_url),
                "started_at": round(time.time(), 3),
                "remaining_before_ms": candidate_timeout_ms,
            }
            trace["candidates"].append(candidate_trace)
            candidate_started = time.monotonic()
            owned_tracker.reset()
            try:
                logger.debug(
                    "browser_request backend=%s provider=%s action=request wait_seconds=%s url=%s",
                    backend_name,
                    publisher,
                    wait_seconds,
                    candidate_trace.get("url"),
                )
                request_started = time.monotonic()
                trace["navigation_count"] = int(trace.get("navigation_count") or 0) + 1
                if shared_page_session is not None:
                    trace["runtime_page_navigation_count"] = (
                        shared_page_session.mark_navigation()
                    )
                try:
                    response = _navigate_browser_page(
                        page,
                        url=normalized_url,
                        timeout_ms=candidate_timeout_ms,
                    )
                except BrowserRuntimeFailure as exc:
                    if (
                        exc.kind == "scrapling_timeout"
                        and exc.details.get("stage") == "navigation"
                    ):
                        candidate_trace["navigation_timed_out"] = True
                        candidate_trace["navigation_response_status"] = exc.details.get(
                            "scrapling", {}
                        ).get("response_status")
                    raise
                finally:
                    navigator = getattr(browser_context, "__dict__", {}).get(
                        "_paper_fetch_navigator"
                    )
                    if navigator is not None:
                        candidate_trace[backend_name] = dict(navigator.diagnostics)
                candidate_trace["navigation_seconds"] = round(
                    time.monotonic() - request_started, 3
                )
                if options.lightweight_seed_only:
                    result, last_failure, latest_browser_context_seed = (
                        _complete_lightweight_seed_candidate(
                            page=page,
                            browser_context=browser_context,
                            response=response,
                            normalized_url=normalized_url,
                            publisher=publisher,
                            configured_user_agent=configured_user_agent,
                            backend_name=backend_name,
                            candidate_started=candidate_started,
                            candidate_trace=candidate_trace,
                            trace=trace,
                            document_request_diagnostics=document_request_diagnostics,
                            remaining_timeout_ms=remaining_timeout_ms,
                            last_failure=last_failure,
                            latest_browser_context_seed=latest_browser_context_seed,
                        )
                    )
                else:
                    (
                        result,
                        last_failure,
                        latest_browser_context_seed,
                        readiness_deadline,
                    ) = _complete_full_html_candidate(
                        page=page,
                        browser_context=browser_context,
                        response=response,
                        normalized_url=normalized_url,
                        publisher=publisher,
                        config=config,
                        readiness=readiness,
                        wait_seconds=wait_seconds,
                        candidate_timeout_ms=candidate_timeout_ms,
                        request_started=request_started,
                        candidate_started=candidate_started,
                        supplementary_index=options.supplementary_index,
                        readiness_budget_seconds=options.readiness_budget_seconds,
                        readiness_deadline=readiness_deadline,
                        page_policy=page_policy,
                        owned_tracker=owned_tracker,
                        configured_user_agent=configured_user_agent,
                        backend_name=backend_name,
                        runtime_context=runtime_context,
                        candidate_trace=candidate_trace,
                        trace=trace,
                        document_request_diagnostics=document_request_diagnostics,
                        remaining_timeout_ms=remaining_timeout_ms,
                        last_failure=last_failure,
                        latest_browser_context_seed=latest_browser_context_seed,
                    )
                if result is not None:
                    retained_url = result.final_url
                    return result
            except RequestCancelledError:
                candidate_trace["duration_seconds"] = round(
                    time.monotonic() - candidate_started,
                    3,
                )
                candidate_trace["error"] = "cancelled"
                raise
            except Exception as exc:
                propagate_paywall(exc)
                candidate_trace["duration_seconds"] = round(
                    time.monotonic() - candidate_started,
                    3,
                )
                candidate_trace["error"] = (
                    _bounded_diagnostic_text(exc) or exc.__class__.__name__
                )
                if isinstance(exc, BrowserRuntimeFailure):
                    candidate_failure = exc
                    candidate_failure.details.setdefault("browser_runtime_trace", trace)
                    if publisher == "wiley":
                        candidate_failure.details.setdefault("trace", trace)
                    candidate_failure.details.setdefault(
                        "stage",
                        "navigation",
                    )
                else:
                    candidate_failure = BrowserRuntimeFailure(
                        f"{backend_name}_request_failed",
                        normalize_text(str(exc))
                        or f"{backend_name} page request failed.",
                        details={"trace": trace},
                    )
                last_failure = _candidate_failure_outcome(
                    last_failure,
                    candidate_failure,
                    trace=trace,
                )
    finally:
        trace["duration_seconds"] = round(time.monotonic() - overall_started, 3)
        trace["remaining_ms"] = remaining_timeout_ms()
        _remove_page_diagnostic_listeners(page, page_diagnostic_listeners)
        if (
            shared_page_session is not None
            and shared_page_session.context is browser_context
        ):
            if route_handler is not None and page is not None:
                try:
                    page.unroute("**/*", route_handler)
                except Exception:
                    shared_page_session.close()
                    retained_url = None
            if options.retain_article_page:
                if retained_url:
                    shared_page_session.stage_article(retained_url)
                else:
                    shared_page_session.close()
        else:
            _safe_close(page)
            _safe_close(manager)

    if last_failure is None:
        last_failure = BrowserRuntimeFailure(
            "empty_html_attempts",
            "No publisher HTML candidates were attempted.",
            browser_context_seed=latest_browser_context_seed,
            details={"trace": trace},
        )
    if artifact_dir:
        with contextlib.suppress(OSError):
            artifact_dir.mkdir(parents=True, exist_ok=True)
    raise last_failure


def warm_browser_html_context(
    candidate_urls: list[str],
    *,
    publisher: str,
    config: BrowserRuntimeConfig,
    browser_context_seed: Mapping[str, Any] | None = None,
    runtime_context: RuntimeContext | None = None,
    lightweight: bool = False,
) -> BrowserWarmResult:
    merged_seed = merge_browser_context_seeds(browser_context_seed)
    if not candidate_urls:
        return BrowserWarmResult(
            seed=merged_seed,
            changed=False,
            accepted=False,
            status=None,
            reason="empty_warm_candidates",
        )

    try:
        result = fetch_browser_html(
            candidate_urls,
            publisher=publisher,
            config=config,
            browser_context_seed=merged_seed,
            runtime_context=runtime_context,
            options=BrowserHtmlFetchOptions(lightweight_seed_only=lightweight),
        )
    except BrowserRuntimeFailure as exc:
        trace = exc.details.get("trace")
        status = None
        if isinstance(trace, Mapping):
            candidates = trace.get("candidates")
            if isinstance(candidates, list) and candidates:
                candidate = candidates[-1]
                if isinstance(candidate, Mapping):
                    status = _safe_int(candidate.get("status"), default=0) or None
        return BrowserWarmResult(
            seed=merged_seed,
            changed=False,
            accepted=False,
            status=status,
            reason=exc.kind,
            final_url=(
                normalize_text(
                    str((exc.browser_context_seed or {}).get("browser_final_url") or "")
                )
                or None
            ),
            diagnostics=dict(exc.details),
        )
    refreshed_seed = merge_browser_context_seeds(
        merged_seed, result.browser_context_seed
    )
    delta = _cookie_delta(merged_seed, refreshed_seed)
    changed = any(delta.values())
    return BrowserWarmResult(
        seed=refreshed_seed,
        changed=changed,
        accepted=True,
        status=result.response_status,
        reason="refreshed" if changed else "no_cookie_change",
        final_url=result.final_url,
        cookie_delta=delta,
        diagnostics=dict(result.diagnostics or {}),
    )

"""Html candidate."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from bs4 import BeautifulSoup

from ...extraction.html.signals import (
    HtmlExtractionFailure,
    detect_html_block,
    html_failure_message,
)
from ...page_diagnostics import PageDiagnosticRequest
from ...quality.access_boundary import raise_for_paywall
from ...quality.html_availability import choose_parser, extract_page_title
from ...quality.html_signals import looks_like_abstract_redirect
from ...reason_codes import (
    REDIRECTED_TO_ABSTRACT,
)
from ...utils import normalize_text
from .._registry import BrowserPagePolicy
from ..browser_workflow.fetchers.context import (
    _browser_response_headers,
    _browser_response_status,
)
from . import html_page
from .html_documents import (
    _OwnedDocumentTracker,
    _record_http_access_status_review,
    _reject_http_access_status_review,
)
from .html_page import (
    _MAIN_CONTEXT_SNAPSHOT_PROVIDERS,
    _browser_html_summary,
    _browser_page_failure_details,
    _build_session_context_seed,
    _candidate_failure_outcome,
    _capture_browser_html,
    _lightweight_seed_rejection,
)
from .navigation import call_browser_operation, settle_page_navigation
from .readiness import wait_for_browser_html_readiness
from .telemetry import (
    _diagnostic_event_attr,
    _record_browser_challenge_signal,
    _record_candidate_document_diagnostics,
)
from .types import (
    BrowserFetchedHtml,
    BrowserHtmlReadiness,
    BrowserRuntimeConfig,
    BrowserRuntimeFailure,
)

if TYPE_CHECKING:
    from ...runtime import RuntimeContext


def _complete_lightweight_seed_candidate(
    *,
    page: Any,
    browser_context: Any,
    response: Any,
    normalized_url: str,
    publisher: str,
    configured_user_agent: str,
    backend_name: str,
    candidate_started: float,
    candidate_trace: dict[str, Any],
    trace: dict[str, Any],
    document_request_diagnostics: Mapping[int, tuple[Mapping[str, Any], float]],
    remaining_timeout_ms: Callable[[], int],
    last_failure: BrowserRuntimeFailure | None,
    latest_browser_context_seed: Mapping[str, Any] | None,
) -> tuple[
    BrowserFetchedHtml | None,
    BrowserRuntimeFailure | None,
    Mapping[str, Any] | None,
]:
    settle_page_navigation(page, timeout_ms=max(1, remaining_timeout_ms()))
    final_url = normalize_text(str(getattr(page, "url", "") or "")) or normalized_url
    status = _browser_response_status(response, zero_as_none=False)
    headers = _browser_response_headers(response)
    try:
        html = str(page.content() or "")
    except Exception:
        html = ""
    _record_candidate_document_diagnostics(
        candidate_trace,
        response=response,
        page=page,
        final_url=final_url,
        status=status,
        headers=headers,
        document_requests=document_request_diagnostics,
        html=html,
    )
    try:
        title = normalize_text(str(page.title() or ""))
    except Exception:
        title = ""
    summary = _browser_html_summary(publisher, html)
    detected = detect_html_block(
        title,
        summary,
        status,
        include_paywall_text=False,
        html_text=html,
        response_headers=headers,
    )
    context_seed = _build_session_context_seed(
        browser_context,
        page=page,
        final_url=final_url,
        configured_user_agent=configured_user_agent,
        backend_name=backend_name,
    )
    candidate_trace["duration_seconds"] = round(time.monotonic() - candidate_started, 3)
    rejection = _lightweight_seed_rejection(
        status=status,
        requested_url=normalized_url,
        final_url=final_url,
        detected=detected,
    )
    if rejection is not None:
        reason, message = rejection
        candidate_trace["result"] = "rejected"
        candidate_trace["block_reason"] = reason
        updated_failure = _candidate_failure_outcome(
            last_failure,
            BrowserRuntimeFailure(reason, message, details={"trace": trace}),
            trace=trace,
        )
        return None, updated_failure, latest_browser_context_seed
    if context_seed.get("browser_cookies") or context_seed.get("browser_user_agent"):
        latest_browser_context_seed = context_seed
    candidate_trace["result"] = "success"
    return (
        BrowserFetchedHtml(
            source_url=normalized_url,
            final_url=final_url,
            html="",
            response_status=status,
            response_headers=headers,
            title=title or None,
            summary=summary,
            browser_context_seed=context_seed,
            diagnostics={"browser_runtime_trace": trace},
        ),
        last_failure,
        latest_browser_context_seed,
    )


def _complete_full_html_candidate(
    *,
    page: Any,
    browser_context: Any,
    response: Any,
    normalized_url: str,
    publisher: str,
    config: BrowserRuntimeConfig,
    readiness: BrowserHtmlReadiness,
    wait_seconds: int,
    candidate_timeout_ms: int,
    request_started: float,
    candidate_started: float,
    supplementary_index: bool,
    readiness_budget_seconds: float | None,
    readiness_deadline: float | None,
    page_policy: BrowserPagePolicy,
    owned_tracker: _OwnedDocumentTracker,
    configured_user_agent: str,
    backend_name: str,
    runtime_context: RuntimeContext | None,
    candidate_trace: dict[str, Any],
    trace: dict[str, Any],
    document_request_diagnostics: Mapping[int, tuple[Mapping[str, Any], float]],
    remaining_timeout_ms: Callable[[], int],
    last_failure: BrowserRuntimeFailure | None,
    latest_browser_context_seed: Mapping[str, Any] | None,
) -> tuple[
    BrowserFetchedHtml | None,
    BrowserRuntimeFailure | None,
    Mapping[str, Any] | None,
    float | None,
]:
    if readiness_budget_seconds is not None and (
        readiness_deadline is None or page_policy.readiness_per_candidate
    ):
        readiness_deadline = time.monotonic() + max(
            0.0, float(readiness_budget_seconds)
        )
    wiley_readiness = {}
    if publisher == "wiley" and not supplementary_index:
        wiley_readiness["wiley_doi"] = config.doi
        if _browser_response_status(response, zero_as_none=False) == 200:
            wiley_readiness["wiley_response_url"] = _diagnostic_event_attr(
                response, "url"
            )
    body_readiness = wait_for_browser_html_readiness(
        page,
        publisher=publisher,
        readiness=readiness,
        wait_seconds=wait_seconds,
        timeout_ms=candidate_timeout_ms,
        request_started=request_started,
        runtime_context=runtime_context,
        candidate_trace=candidate_trace,
        readiness_timeout_seconds=(
            max(0.0, readiness_deadline - time.monotonic())
            if readiness_deadline is not None
            else None
        ),
        **wiley_readiness,
    )
    use_main_context_snapshot = bool(
        normalize_text(publisher).lower() in _MAIN_CONTEXT_SNAPSHOT_PROVIDERS
        and body_readiness is not None
        and body_readiness.ready
    )
    settle_page_navigation(page, timeout_ms=max(1, remaining_timeout_ms()))
    deadline = time.monotonic() + remaining_timeout_ms() / 1000
    access_document = None
    if not supplementary_index:
        if use_main_context_snapshot:
            access_document = html_page._main_context_html_snapshot(
                page, runtime_context=runtime_context, deadline=deadline
            )
        if access_document is None:
            cancel_check = (
                runtime_context.raise_if_cancelled if runtime_context else None
            )
            content = call_browser_operation(
                page, "content", deadline=deadline, cancel_check=cancel_check
            )
            access_document = (
                str(content or ""),
                "",
                str(getattr(page, "url", "") or normalized_url),
            )
        raise_for_paywall(
            access_document[0],
            metadata={"doi": config.doi},
            source_url=access_document[2],
            provider=publisher,
            context=runtime_context,
        )
    remaining_ms = remaining_timeout_ms()
    if access_document is not None and remaining_ms <= 0:
        html, title, final_url = access_document
    else:
        html_page._prepare_provider_browser_page(
            page,
            publisher=publisher,
            timeout_ms=remaining_ms,
            candidate_trace=candidate_trace,
            runtime_context=runtime_context,
        )
        complete_article = page_policy.complete_article
        article_completion = None
        if (
            complete_article is not None
            and access_document is not None
            and body_readiness is not None
            and body_readiness.ready
        ):
            article_completion = complete_article(
                page,
                deadline=deadline,
                cancel_check=runtime_context.raise_if_cancelled
                if runtime_context
                else None,
            )
            candidate_trace["article_completion"] = article_completion
        try:
            html, title, final_url = _capture_browser_html(
                page,
                use_main_context_snapshot=use_main_context_snapshot,
                runtime_context=runtime_context,
                candidate_url=normalized_url,
                deadline=deadline,
            )
        except TimeoutError:
            if article_completion != "timed_out" or access_document is None:
                raise
            html, title, final_url = access_document
    if not title and normalize_text(publisher).lower() != "ieee":
        title = extract_page_title(BeautifulSoup(html, choose_parser())) or ""
    response = owned_tracker.select_response(
        response,
        final_url=final_url,
        html=html,
        doi=config.doi,
    )
    status = _browser_response_status(response, zero_as_none=False)
    headers = _browser_response_headers(response)
    _record_candidate_document_diagnostics(
        candidate_trace,
        response=response,
        page=page,
        final_url=final_url,
        status=status,
        headers=headers,
        document_requests=document_request_diagnostics,
        html=html,
        deadline=deadline,
    )
    summary = _browser_html_summary(publisher, html)
    context_seed = _build_session_context_seed(
        browser_context,
        page=page,
        final_url=final_url,
        configured_user_agent=configured_user_agent,
        backend_name=backend_name,
        deadline=deadline,
    )
    if context_seed.get("browser_cookies") or context_seed.get("browser_user_agent"):
        latest_browser_context_seed = context_seed

    if not supplementary_index and looks_like_abstract_redirect(
        normalized_url, final_url
    ):
        candidate_trace["duration_seconds"] = round(
            time.monotonic() - candidate_started, 3
        )
        candidate_trace["block_reason"] = REDIRECTED_TO_ABSTRACT
        return (
            None,
            _candidate_failure_outcome(
                last_failure,
                BrowserRuntimeFailure(
                    REDIRECTED_TO_ABSTRACT,
                    "Publisher redirected the full-text URL to an abstract page.",
                    browser_context_seed=context_seed,
                    details={"trace": trace},
                ),
                trace=trace,
            ),
            latest_browser_context_seed,
            readiness_deadline,
        )

    if not supplementary_index:
        raise_for_paywall(
            html,
            metadata={"doi": config.doi},
            source_url=final_url,
            provider=publisher,
            context=runtime_context,
        )

    required_selector_ready = bool(
        readiness.require_selector and candidate_trace.get("selector_readiness_ready")
    )
    substantive_body_ready = bool(
        readiness.wait_for_article_body and candidate_trace.get("dom_readiness_ready")
    )
    stable_body_ready = bool(
        substantive_body_ready
        and candidate_trace.get("dom_readiness_fingerprint_present")
    )
    http_access_status_review = (
        page_policy.review_http_status(
            status=status,
            requested_doi=config.doi,
            requested_url=normalized_url,
            final_url=final_url,
            html_text=html,
            title=title or "",
            body_ready=stable_body_ready,
            runtime_context=runtime_context,
        )
        if page_policy.review_http_status is not None
        else None
    )
    candidate_confirmed = _record_http_access_status_review(
        candidate_trace,
        http_access_status_review,
    )
    status_for_block_detection = None if candidate_confirmed else status
    detected = detect_html_block(
        title or "",
        summary,
        status_for_block_detection,
        substantive_body_ready=substantive_body_ready,
        include_paywall_text=False,
        html_text="" if required_selector_ready else html,
        response_headers={} if required_selector_ready else headers,
    )
    if candidate_trace.get("dom_readiness_blocking_reason"):
        reason = candidate_trace["dom_readiness_blocking_reason"]
        detected = HtmlExtractionFailure(reason, html_failure_message(reason))
    if detected is not None:
        _reject_http_access_status_review(
            http_access_status_review,
            blocking_reason=detected.reason,
        )
        _record_browser_challenge_signal(
            trace,
            reason=detected.reason,
            status=status,
            final_url=final_url,
        )
        candidate_trace["duration_seconds"] = round(
            time.monotonic() - candidate_started, 3
        )
        candidate_trace["block_reason"] = detected.reason
        return (
            None,
            _candidate_failure_outcome(
                last_failure,
                BrowserRuntimeFailure(
                    detected.reason,
                    detected.message,
                    browser_context_seed=context_seed,
                    details=_browser_page_failure_details(
                        trace=trace,
                        runtime_context=runtime_context,
                        request=PageDiagnosticRequest(
                            provider=publisher,
                            route="browser_html",
                            attempt=max(1, len(list(trace.get("candidates") or []))),
                            failure_code=detected.reason,
                            stage="block_detection",
                            html_text=html,
                            doi=config.doi,
                            target_url=normalized_url,
                            final_url=final_url,
                            backend=config.backend,
                            response_status=status,
                            title=title or "",
                            summary=summary,
                            details={"browser_runtime_trace": dict(trace)},
                        ),
                    ),
                ),
                trace=trace,
            ),
            latest_browser_context_seed,
            readiness_deadline,
        )

    _record_http_access_status_review(
        candidate_trace,
        http_access_status_review,
        apply_override=True,
    )
    if readiness.require_selector and not bool(
        candidate_trace.get("selector_readiness_ready")
    ):
        reason = "browser_article_not_ready"
        message = (
            "Publisher browser page did not expose the required article "
            "container before the readiness timeout."
        )
        candidate_trace["duration_seconds"] = round(
            time.monotonic() - candidate_started, 3
        )
        candidate_trace["block_reason"] = reason
        return (
            None,
            _candidate_failure_outcome(
                last_failure,
                BrowserRuntimeFailure(
                    reason,
                    message,
                    browser_context_seed=context_seed,
                    details=_browser_page_failure_details(
                        trace=trace,
                        runtime_context=runtime_context,
                        request=PageDiagnosticRequest(
                            provider=publisher,
                            route="browser_html",
                            attempt=max(1, len(list(trace.get("candidates") or []))),
                            failure_code=reason,
                            stage="dom_readiness",
                            html_text=html,
                            doi=config.doi,
                            target_url=normalized_url,
                            final_url=final_url,
                            backend=config.backend,
                            response_status=status,
                            title=title or "",
                            summary=summary,
                            details={"browser_runtime_trace": dict(trace)},
                        ),
                    ),
                ),
                trace=trace,
            ),
            latest_browser_context_seed,
            readiness_deadline,
        )

    if not normalize_text(html):
        candidate_trace["duration_seconds"] = round(
            time.monotonic() - candidate_started, 3
        )
        candidate_trace["block_reason"] = "empty_html_response"
        return (
            None,
            _candidate_failure_outcome(
                last_failure,
                BrowserRuntimeFailure(
                    "empty_html_response",
                    f"{backend_name} returned empty publisher HTML.",
                    browser_context_seed=context_seed,
                    details={"trace": trace},
                ),
                trace=trace,
            ),
            latest_browser_context_seed,
            readiness_deadline,
        )

    candidate_trace["duration_seconds"] = round(time.monotonic() - candidate_started, 3)
    candidate_trace["result"] = "success"
    return (
        BrowserFetchedHtml(
            source_url=normalized_url,
            final_url=final_url,
            html=html,
            response_status=status,
            response_headers=headers,
            title=title,
            summary=summary,
            browser_context_seed=context_seed,
            diagnostics={"browser_runtime_trace": trace},
        ),
        last_failure,
        latest_browser_context_seed,
        readiness_deadline,
    )

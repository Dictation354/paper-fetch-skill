"""Html candidate."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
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


@dataclass(frozen=True, slots=True, kw_only=True)
class _HtmlCandidate:
    """Page and response observed during a single browser navigation."""

    page: Any
    browser_context: Any
    response: Any
    normalized_url: str
    publisher: str
    configured_user_agent: str
    backend_name: str
    started_at: float
    diagnostics: dict[str, Any]
    trace: dict[str, Any]
    document_request_diagnostics: Mapping[int, tuple[Mapping[str, Any], float]]
    remaining_timeout_ms: Callable[[], int]
    config: BrowserRuntimeConfig
    readiness: BrowserHtmlReadiness
    supplementary_index: bool
    page_policy: BrowserPagePolicy
    runtime_context: RuntimeContext | None


def _complete_lightweight_seed_candidate(
    candidate: _HtmlCandidate,
    last_failure: BrowserRuntimeFailure | None,
    latest_browser_context_seed: Mapping[str, Any] | None,
) -> tuple[
    BrowserFetchedHtml | None,
    BrowserRuntimeFailure | None,
    Mapping[str, Any] | None,
]:
    settle_page_navigation(
        candidate.page, timeout_ms=max(1, candidate.remaining_timeout_ms())
    )
    final_url = (
        normalize_text(str(getattr(candidate.page, "url", "") or ""))
        or candidate.normalized_url
    )
    status = _browser_response_status(candidate.response, zero_as_none=False)
    headers = _browser_response_headers(candidate.response)
    try:
        html = str(candidate.page.content() or "")
    except Exception:
        html = ""
    _record_candidate_document_diagnostics(
        candidate.diagnostics,
        response=candidate.response,
        page=candidate.page,
        final_url=final_url,
        status=status,
        headers=headers,
        document_requests=candidate.document_request_diagnostics,
        html=html,
    )
    try:
        title = normalize_text(str(candidate.page.title() or ""))
    except Exception:
        title = ""
    summary = _browser_html_summary(candidate.publisher, html)
    detected = detect_html_block(
        title,
        summary,
        status,
        include_paywall_text=False,
        html_text=html,
        response_headers=headers,
    )
    context_seed = _build_session_context_seed(
        candidate.browser_context,
        page=candidate.page,
        final_url=final_url,
        configured_user_agent=candidate.configured_user_agent,
        backend_name=candidate.backend_name,
    )
    candidate.diagnostics["duration_seconds"] = round(
        time.monotonic() - candidate.started_at, 3
    )
    rejection = _lightweight_seed_rejection(
        status=status,
        requested_url=candidate.normalized_url,
        final_url=final_url,
        detected=detected,
    )
    if rejection is not None:
        reason, message = rejection
        candidate.diagnostics["result"] = "rejected"
        candidate.diagnostics["block_reason"] = reason
        updated_failure = _candidate_failure_outcome(
            last_failure,
            BrowserRuntimeFailure(reason, message, details={"trace": candidate.trace}),
            trace=candidate.trace,
        )
        return None, updated_failure, latest_browser_context_seed
    if context_seed.get("browser_cookies") or context_seed.get("browser_user_agent"):
        latest_browser_context_seed = context_seed
    candidate.diagnostics["result"] = "success"
    return (
        BrowserFetchedHtml(
            source_url=candidate.normalized_url,
            final_url=final_url,
            html="",
            response_status=status,
            response_headers=headers,
            title=title or None,
            summary=summary,
            browser_context_seed=context_seed,
            diagnostics={"browser_runtime_trace": candidate.trace},
        ),
        last_failure,
        latest_browser_context_seed,
    )


def _wait_for_body(
    candidate: _HtmlCandidate,
    wait_seconds: int,
    candidate_timeout_ms: int,
    request_started: float,
    readiness_deadline: float | None,
) -> bool:
    wiley_readiness = {}
    if candidate.publisher == "wiley" and not candidate.supplementary_index:
        wiley_readiness["wiley_doi"] = candidate.config.doi
        if _browser_response_status(candidate.response, zero_as_none=False) == 200:
            wiley_readiness["wiley_response_url"] = _diagnostic_event_attr(
                candidate.response, "url"
            )
    body_readiness = wait_for_browser_html_readiness(
        candidate.page,
        publisher=candidate.publisher,
        readiness=candidate.readiness,
        wait_seconds=wait_seconds,
        timeout_ms=candidate_timeout_ms,
        request_started=request_started,
        runtime_context=candidate.runtime_context,
        candidate_trace=candidate.diagnostics,
        readiness_timeout_seconds=(
            max(0.0, readiness_deadline - time.monotonic())
            if readiness_deadline is not None
            else None
        ),
        **wiley_readiness,
    )
    return body_readiness is not None and body_readiness.ready


def _prepare_article_page(
    candidate: _HtmlCandidate, body_ready: bool
) -> tuple[str, str, str, float]:
    use_main_context_snapshot = bool(
        normalize_text(candidate.publisher).lower() in _MAIN_CONTEXT_SNAPSHOT_PROVIDERS
        and body_ready
    )
    settle_page_navigation(
        candidate.page, timeout_ms=max(1, candidate.remaining_timeout_ms())
    )
    deadline = time.monotonic() + candidate.remaining_timeout_ms() / 1000
    access_document = None
    if not candidate.supplementary_index:
        if use_main_context_snapshot:
            access_document = html_page._main_context_html_snapshot(
                candidate.page,
                runtime_context=candidate.runtime_context,
                deadline=deadline,
            )
        if access_document is None:
            cancel_check = (
                candidate.runtime_context.raise_if_cancelled
                if candidate.runtime_context
                else None
            )
            content = call_browser_operation(
                candidate.page, "content", deadline=deadline, cancel_check=cancel_check
            )
            access_document = (
                str(content or ""),
                "",
                str(getattr(candidate.page, "url", "") or candidate.normalized_url),
            )
        raise_for_paywall(
            access_document[0],
            metadata={"doi": candidate.config.doi},
            source_url=access_document[2],
            provider=candidate.publisher,
            context=candidate.runtime_context,
        )
    remaining_ms = candidate.remaining_timeout_ms()
    if access_document is not None and remaining_ms <= 0:
        html, title, final_url = access_document
    else:
        html_page._prepare_provider_browser_page(
            candidate.page,
            publisher=candidate.publisher,
            timeout_ms=remaining_ms,
            candidate_trace=candidate.diagnostics,
            runtime_context=candidate.runtime_context,
        )
        complete_article = candidate.page_policy.complete_article
        article_completion = None
        if complete_article is not None and access_document is not None and body_ready:
            article_completion = complete_article(
                candidate.page,
                deadline=deadline,
                cancel_check=candidate.runtime_context.raise_if_cancelled
                if candidate.runtime_context
                else None,
            )
            candidate.diagnostics["article_completion"] = article_completion
        try:
            html, title, final_url = _capture_browser_html(
                candidate.page,
                use_main_context_snapshot=use_main_context_snapshot,
                runtime_context=candidate.runtime_context,
                candidate_url=candidate.normalized_url,
                deadline=deadline,
            )
        except TimeoutError:
            if article_completion != "timed_out" or access_document is None:
                raise
            html, title, final_url = access_document
    if not title and normalize_text(candidate.publisher).lower() != "ieee":
        title = extract_page_title(BeautifulSoup(html, choose_parser())) or ""
    return html, title, final_url, deadline


def _review_html_access(
    candidate: _HtmlCandidate,
    html: str,
    title: str,
    final_url: str,
    summary: str,
    status: int | None,
    headers: Mapping[str, str],
) -> tuple[HtmlExtractionFailure | None, dict[str, Any] | None]:
    required_selector_ready = bool(
        candidate.readiness.require_selector
        and candidate.diagnostics.get("selector_readiness_ready")
    )
    substantive_body_ready = bool(
        candidate.readiness.wait_for_article_body
        and candidate.diagnostics.get("dom_readiness_ready")
    )
    stable_body_ready = bool(
        substantive_body_ready
        and candidate.diagnostics.get("dom_readiness_fingerprint_present")
    )
    http_access_status_review = (
        candidate.page_policy.review_http_status(
            status=status,
            requested_doi=candidate.config.doi,
            requested_url=candidate.normalized_url,
            final_url=final_url,
            html_text=html,
            title=title or "",
            body_ready=stable_body_ready,
            runtime_context=candidate.runtime_context,
        )
        if candidate.page_policy.review_http_status is not None
        else None
    )
    candidate_confirmed = _record_http_access_status_review(
        candidate.diagnostics,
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
    if candidate.diagnostics.get("dom_readiness_blocking_reason"):
        reason = candidate.diagnostics["dom_readiness_blocking_reason"]
        detected = HtmlExtractionFailure(reason, html_failure_message(reason))
    return detected, http_access_status_review


def _complete_full_html_candidate(
    candidate: _HtmlCandidate,
    *,
    wait_seconds: int,
    candidate_timeout_ms: int,
    request_started: float,
    readiness_budget_seconds: float | None,
    readiness_deadline: float | None,
    owned_tracker: _OwnedDocumentTracker,
    last_failure: BrowserRuntimeFailure | None,
    latest_browser_context_seed: Mapping[str, Any] | None,
) -> tuple[
    BrowserFetchedHtml | None,
    BrowserRuntimeFailure | None,
    Mapping[str, Any] | None,
    float | None,
]:
    if readiness_budget_seconds is not None and (
        readiness_deadline is None or candidate.page_policy.readiness_per_candidate
    ):
        readiness_deadline = time.monotonic() + max(
            0.0, float(readiness_budget_seconds)
        )
    body_ready = _wait_for_body(
        candidate,
        wait_seconds,
        candidate_timeout_ms,
        request_started,
        readiness_deadline,
    )
    html, title, final_url, deadline = _prepare_article_page(candidate, body_ready)
    response = owned_tracker.select_response(
        candidate.response,
        final_url=final_url,
        html=html,
        doi=candidate.config.doi,
    )
    status = _browser_response_status(response, zero_as_none=False)
    headers = _browser_response_headers(response)
    _record_candidate_document_diagnostics(
        candidate.diagnostics,
        response=response,
        page=candidate.page,
        final_url=final_url,
        status=status,
        headers=headers,
        document_requests=candidate.document_request_diagnostics,
        html=html,
        deadline=deadline,
    )
    summary = _browser_html_summary(candidate.publisher, html)
    context_seed = _build_session_context_seed(
        candidate.browser_context,
        page=candidate.page,
        final_url=final_url,
        configured_user_agent=candidate.configured_user_agent,
        backend_name=candidate.backend_name,
        deadline=deadline,
    )
    if context_seed.get("browser_cookies") or context_seed.get("browser_user_agent"):
        latest_browser_context_seed = context_seed

    def reject(reason: str, message: str, stage: str | None = None):
        candidate.diagnostics["duration_seconds"] = round(
            time.monotonic() - candidate.started_at, 3
        )
        candidate.diagnostics["block_reason"] = reason
        details = {"trace": candidate.trace}
        if stage:
            details = _browser_page_failure_details(
                trace=candidate.trace,
                runtime_context=candidate.runtime_context,
                request=PageDiagnosticRequest(
                    provider=candidate.publisher,
                    route="browser_html",
                    attempt=max(1, len(list(candidate.trace.get("candidates") or []))),
                    failure_code=reason,
                    stage=stage,
                    html_text=html,
                    doi=candidate.config.doi,
                    target_url=candidate.normalized_url,
                    final_url=final_url,
                    backend=candidate.config.backend,
                    response_status=status,
                    title=title or "",
                    summary=summary,
                    details={"browser_runtime_trace": dict(candidate.trace)},
                ),
            )
        failure = BrowserRuntimeFailure(
            reason, message, browser_context_seed=context_seed, details=details
        )
        return (
            None,
            _candidate_failure_outcome(last_failure, failure, trace=candidate.trace),
            latest_browser_context_seed,
            readiness_deadline,
        )

    if not candidate.supplementary_index and looks_like_abstract_redirect(
        candidate.normalized_url, final_url
    ):
        return reject(
            REDIRECTED_TO_ABSTRACT,
            "Publisher redirected the full-text URL to an abstract page.",
        )

    if not candidate.supplementary_index:
        raise_for_paywall(
            html,
            metadata={"doi": candidate.config.doi},
            source_url=final_url,
            provider=candidate.publisher,
            context=candidate.runtime_context,
        )

    detected, http_access_status_review = _review_html_access(
        candidate, html, title, final_url, summary, status, headers
    )
    if detected is not None:
        _reject_http_access_status_review(
            http_access_status_review,
            blocking_reason=detected.reason,
        )
        _record_browser_challenge_signal(
            candidate.trace,
            reason=detected.reason,
            status=status,
            final_url=final_url,
        )
        return reject(detected.reason, detected.message, "block_detection")

    _record_http_access_status_review(
        candidate.diagnostics,
        http_access_status_review,
        apply_override=True,
    )
    if candidate.readiness.require_selector and not bool(
        candidate.diagnostics.get("selector_readiness_ready")
    ):
        reason = "browser_article_not_ready"
        message = (
            "Publisher browser page did not expose the required article "
            "container before the readiness timeout."
        )
        return reject(reason, message, "dom_readiness")
    if not normalize_text(html):
        return reject(
            "empty_html_response",
            f"{candidate.backend_name} returned empty publisher HTML.",
        )

    if (
        candidate.publisher == "wiley"
        and status == 200
        and not candidate.supplementary_index
    ):
        from .._wiley_html import recover_document_mathml

        html = recover_document_mathml(
            html,
            response=response,
            page=candidate.page,
            source_url=final_url,
            doi=candidate.config.doi,
            deadline=deadline,
        )
    candidate.diagnostics["duration_seconds"] = round(
        time.monotonic() - candidate.started_at, 3
    )
    candidate.diagnostics["result"] = "success"
    return (
        BrowserFetchedHtml(
            source_url=candidate.normalized_url,
            final_url=final_url,
            html=html,
            response_status=status,
            response_headers=headers,
            title=title,
            summary=summary,
            browser_context_seed=context_seed,
            diagnostics={"browser_runtime_trace": candidate.trace},
        ),
        last_failure,
        latest_browser_context_seed,
        readiness_deadline,
    )

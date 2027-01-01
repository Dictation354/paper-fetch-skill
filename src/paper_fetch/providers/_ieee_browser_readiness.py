"""IEEE browser full-text readiness and failure diagnostics."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..extraction.html.signals import detect_html_block, summarize_visible_html
from ..http import redact_url_for_diagnostics
from ..page_diagnostics import PageDiagnosticRequest, capture_page_diagnostic
from ..quality.access_boundary import raise_for_paywall
from ..reason_codes import ERROR
from ..runtime import RuntimeContext
from ..utils import normalize_text
from . import _ieee_metadata as ieee_metadata
from . import _ieee_url as ieee_url
from .base import ProviderFailure
from .browser_runtime.types import BrowserRuntimeConfig, BrowserRuntimeFailure


def _playwright_timeout_error() -> type[Exception]:
    try:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
    except Exception as exc:  # pragma: no cover - missing dependency deployment
        raise ProviderFailure(
            ERROR,
            "Publisher browser runtime requires Playwright; "
            "cannot use IEEE selected-browser HTML fallback.",
        ) from exc
    return PlaywrightTimeoutError


def _playwright_response_headers(response: Any | None) -> dict[str, str]:
    if response is None:
        return {}
    try:
        headers = response.all_headers()
    except Exception:
        headers = getattr(response, "headers", {}) or {}
    if not isinstance(headers, Mapping):
        return {}
    return {
        normalize_text(str(key)).lower(): str(value)
        for key, value in dict(headers or {}).items()
        if normalize_text(str(key))
    }


def _playwright_response_status(response: Any | None) -> int | None:
    if response is None:
        return None
    try:
        return int(getattr(response, "status", 0) or 0) or None
    except Exception:
        return None


@dataclass
class _RestNotices:
    """Playwright cannot bound Response.body(). Only its URL and status are diagnostic."""

    count: int = 0
    latest_url: str = ""
    latest_status: int | None = None

    def record(self, response: Any, rest_url: str) -> None:
        self.count += 1
        self.latest_url = ieee_url._absolute_ieee_url(
            str(getattr(response, "url", "") or rest_url), rest_url
        )
        self.latest_status = _playwright_response_status(response)


@dataclass(frozen=True)
class _BrowserFailureContext:
    runtime_context: RuntimeContext
    provider_name: str
    landing_attempt: ieee_metadata.IeeeLandingAttempt
    runtime_config: BrowserRuntimeConfig
    document_url: str
    rest_url: str
    final_url: str
    navigation_status: int | None
    navigation_headers: Mapping[str, str]


def _page_has_article(page: Any, article_number: str = "") -> bool:
    try:
        if page.locator("#article").count() <= 0:
            return False
    except Exception:
        return False
    normalized_article_number = normalize_text(article_number)
    return not normalized_article_number or normalized_article_number in _page_content(
        page
    )


def _page_content(page: Any) -> str:
    try:
        return str(page.content() or "")
    except Exception:
        return ""


def _page_title(page: Any) -> str:
    try:
        return normalize_text(str(page.title() or ""))
    except Exception:
        return ""


def _capture_failure_page_diagnostics(
    failure_context: _BrowserFailureContext,
    *,
    failure_kind: str,
    stage: str,
    notices: _RestNotices,
    page_html: str,
    page_title: str,
) -> dict[str, Any]:
    details: dict[str, Any] = {
        "stage": stage,
        "document_url": redact_url_for_diagnostics(failure_context.document_url),
        "rest_response_count": notices.count,
        "invalid_rest_response_count": notices.count,
    }
    diagnostic_paths: list[str] = []
    if notices.count:
        rest_diagnostic = capture_page_diagnostic(
            failure_context.runtime_context,
            PageDiagnosticRequest(
                provider=failure_context.provider_name,
                route="browser_html_rest",
                attempt=1,
                failure_code=failure_kind,
                stage=stage,
                html_text="",
                doi=failure_context.landing_attempt.normalized_doi,
                target_url=failure_context.rest_url,
                final_url=notices.latest_url,
                backend=failure_context.runtime_config.backend,
                response_status=notices.latest_status,
                summary=summarize_visible_html(""),
                details={"selectors": {"article": False}},
            ),
        )
        details["rest_response_diagnostic"] = rest_diagnostic
        if diagnostic_path := normalize_text(
            str(rest_diagnostic.get("diagnostic_path") or "")
        ):
            diagnostic_paths.append(diagnostic_path)
    if page_html:
        page_diagnostic = capture_page_diagnostic(
            failure_context.runtime_context,
            PageDiagnosticRequest(
                provider=failure_context.provider_name,
                route="browser_html_dom",
                attempt=1,
                failure_code=failure_kind,
                stage=stage,
                html_text=page_html,
                doi=failure_context.landing_attempt.normalized_doi,
                target_url=failure_context.document_url,
                final_url=failure_context.final_url,
                backend=failure_context.runtime_config.backend,
                response_status=failure_context.navigation_status,
                title=page_title,
                summary=summarize_visible_html(page_html),
                details={"selectors": {"article": False}},
            ),
        )
        details["page_diagnostic"] = page_diagnostic
        if diagnostic_path := normalize_text(
            str(page_diagnostic.get("diagnostic_path") or "")
        ):
            diagnostic_paths.append(diagnostic_path)
    if diagnostic_paths:
        details["diagnostic_path"] = diagnostic_paths[-1]
        details["diagnostic_paths"] = diagnostic_paths
    return details


def _unready_browser_failure(
    failure_context: _BrowserFailureContext,
    *,
    navigation_timed_out: bool,
    notices: _RestNotices,
    page_html: str,
    page_title: str,
) -> BrowserRuntimeFailure:
    if page_html:
        raise_for_paywall(
            page_html,
            metadata=failure_context.landing_attempt.merged_metadata,
            source_url=failure_context.final_url,
            provider=failure_context.provider_name,
            context=failure_context.runtime_context,
        )
        detected = detect_html_block(
            page_title,
            summarize_visible_html(page_html),
            failure_context.navigation_status,
            include_paywall_text=False,
            html_text=page_html,
            response_headers=failure_context.navigation_headers,
        )
        if detected is not None:
            details = _capture_failure_page_diagnostics(
                failure_context,
                failure_kind=detected.reason,
                stage="block_detection",
                notices=notices,
                page_html=page_html,
                page_title=page_title,
            )
            details["status"] = failure_context.navigation_status
            details["payload_source"] = "document_dom"
            if detected.reason == "aws_waf_challenge":
                details.update({"challenge_provider": "aws_waf"})
            return BrowserRuntimeFailure(
                detected.reason,
                detected.message,
                details=details,
            )

    if navigation_timed_out:
        failure_kind = "browser_navigation_timeout"
        stage = "navigation"
        message = (
            "IEEE browser navigation timed out before the #article DOM became ready."
        )
    elif notices.count:
        failure_kind = "browser_rest_wait_timeout"
        stage = "rest_readiness"
        message = (
            "IEEE browser HTML fallback received REST responses, but the page did not expose "
            "a valid #article before the readiness timeout."
        )
    else:
        failure_kind = "browser_article_not_ready"
        stage = "dom_readiness"
        message = "IEEE browser HTML fallback did not find a ready #article DOM."
    details = _capture_failure_page_diagnostics(
        failure_context,
        failure_kind=failure_kind,
        stage=stage,
        notices=notices,
        page_html=page_html,
        page_title=page_title,
    )
    return BrowserRuntimeFailure(failure_kind, message, details=details)

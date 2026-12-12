"""Html documents."""

from __future__ import annotations

import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ...publisher_identity import extract_doi_from_url, normalize_doi
from ...utils import normalize_text
from .._registry import BrowserPagePolicy
from .html_page import _HTTP_ACCESS_STATUS_REVIEW_KEY
from .telemetry import (
    _diagnostic_event_attr,
    _diagnostic_event_value,
)

if TYPE_CHECKING:
    pass


def _reject_http_access_status_review(
    review: dict[str, Any] | None,
    *,
    blocking_reason: str,
) -> None:
    if review is None or review.get("candidate_confirmed") is not True:
        return
    signals = list(review.get("blocking_signals") or [])
    normalized_reason = normalize_text(blocking_reason).lower()
    if normalized_reason and normalized_reason not in signals:
        signals.append(normalized_reason)
    review.update(
        {
            "blocking_signals": signals,
            "candidate_confirmed": False,
            "status_override_applied": False,
            "fulltext_acceptance": "not_attempted",
            "accepted": False,
            "reason": "blocking_signal",
        }
    )


def _record_http_access_status_review(
    candidate_trace: dict[str, Any],
    review: dict[str, Any] | None,
    *,
    apply_override: bool = False,
) -> bool:
    if review is None:
        return False
    confirmed = review.get("candidate_confirmed") is True
    if apply_override:
        review["status_override_applied"] = confirmed
    candidate_trace[_HTTP_ACCESS_STATUS_REVIEW_KEY] = review
    return confirmed


@dataclass
class _OwnedDocumentTracker:
    """Track replacement main-frame document responses during readiness waits."""

    hosts: set[str]
    page_policy: BrowserPagePolicy
    requests: dict[int, Any] = field(default_factory=dict)
    responses: list[Any] = field(default_factory=list)
    finished_requests: set[int] = field(default_factory=set)

    def reset(self) -> None:
        self.requests.clear()
        self.responses.clear()
        self.finished_requests.clear()

    def install(
        self,
        page: Any,
        listeners: list[tuple[str, Callable[[Any], None]]],
    ) -> None:
        if not self.hosts or not callable(getattr(page, "on", None)):
            return

        def on_request(request: Any) -> None:
            if (
                _diagnostic_event_value(
                    getattr(request, "is_navigation_request", False)
                )
                and _diagnostic_event_attr(request, "resource_type") == "document"
                and getattr(page, "main_frame", None) is not None
                and _diagnostic_event_attr(request, "frame")
                is getattr(page, "main_frame", None)
            ):
                self.requests[id(request)] = request

        def on_response(response: Any) -> None:
            if id(_diagnostic_event_attr(response, "request")) in self.requests:
                self.responses.append(response)

        def on_finished(request: Any) -> None:
            if id(request) in self.requests:
                self.finished_requests.add(id(request))

        for event, callback in (
            ("request", on_request),
            ("response", on_response),
            ("requestfinished", on_finished),
        ):
            page.on(event, callback)
            listeners.append((event, callback))

    def select_response(
        self,
        response: Any,
        *,
        final_url: str,
        html: str,
        doi: str,
    ) -> Any:
        if not self.responses:
            return response
        current_response = self.responses[-1]
        current_url = normalize_text(
            str(_diagnostic_event_attr(current_response, "url") or "")
        )
        target_doi = normalize_doi(doi)
        request_id = id(_diagnostic_event_attr(current_response, "request"))
        if (
            request_id in self.finished_requests
            and request_id == next(reversed(self.requests))
            and urllib.parse.urldefrag(current_url)[0]
            == urllib.parse.urldefrag(final_url)[0]
            and urllib.parse.urlsplit(current_url).hostname in self.hosts
            and target_doi
            and (
                self.page_policy.document_matches(
                    current_url, final_url, html, target_doi
                )
                if self.page_policy.document_matches is not None
                else normalize_doi(extract_doi_from_url(current_url)) == target_doi
            )
        ):
            return current_response
        return response

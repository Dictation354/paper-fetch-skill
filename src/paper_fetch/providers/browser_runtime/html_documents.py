"""Html documents."""

from __future__ import annotations

import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ...publisher_identity import extract_doi_from_url, normalize_doi
from ...utils import normalize_text
from .._registry import BrowserPagePolicy
from .telemetry import (
    _diagnostic_event_attr,
    _diagnostic_event_value,
)


@dataclass
class _OwnedDocumentTracker:
    """Track replacement main-frame document responses during readiness waits."""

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
        if not self.page_policy.document_hosts or not callable(
            getattr(page, "on", None)
        ):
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
            and urllib.parse.urlsplit(current_url).hostname
            in self.page_policy.document_hosts
            and target_doi
            and (
                self.page_policy.document_matches(final_url, html, target_doi)
                if self.page_policy.document_matches is not None
                else normalize_doi(extract_doi_from_url(current_url)) == target_doi
            )
        ):
            return current_response
        return response

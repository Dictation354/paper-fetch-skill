from __future__ import annotations

import pytest

from paper_fetch import runtime as runtime_module
from paper_fetch.providers._registry import browser_page_policy
from paper_fetch.providers.aip import AIP_BROWSER_PROFILE
from paper_fetch.providers.browser_runtime.readiness import (
    wait_for_browser_html_readiness,
)
from paper_fetch.providers.browser_runtime.types import BrowserHtmlReadiness
from paper_fetch.providers.browser_workflow.fetchers import readiness
from paper_fetch.providers.science import SCIENCE_BROWSER_PROFILE
from paper_fetch.runtime import RuntimeContext


def test_request_deadline_is_initialized_once() -> None:
    context = RuntimeContext(env={}, request_started_at=100.0)
    try:
        assert context.initialize_deadline(120.0) == 220.0
        assert context.initialize_deadline(15.0) == 220.0
    finally:
        context.close()


def test_reset_request_deadline_preserves_item_state_and_shared_transport(
    monkeypatch,
) -> None:
    shared_transport = object()
    context = RuntimeContext(
        env={},
        transport=shared_transport,
        request_started_at=100.0,
        deadline_monotonic=220.0,
    )
    context.set_session_cache(("resolved_query", "title"), {"doi": "10.1000/test"})
    monkeypatch.setattr(runtime_module.time, "monotonic", lambda: 300.0)

    try:
        context.reset_request_deadline()

        assert context.request_started_at == 300.0
        assert context.deadline_monotonic is None
        assert context.initialize_deadline(120.0) == 420.0
        assert context.remaining_seconds() == 120.0
        assert context.transport is shared_transport
        assert context.get_session_cache(("resolved_query", "title")) == {
            "doi": "10.1000/test"
        }
    finally:
        context.close()


def test_provider_body_readiness_selectors_match_current_parser_containers() -> None:
    assert browser_page_policy("aip").body_selectors == (
        ".article-body .widget-ArticleFulltext",
        ".widget-ArticleFulltext",
        ".article-body",
    )
    assert browser_page_policy("science").body_selectors[:3] == (
        "[data-extent='bodymatter']",
        "[property='articleBody']",
        "#bodymatter",
    )
    assert browser_page_policy("mdpi").body_selectors == (
        ".html-article-content",
        "#article-contents",
        ".prose-article",
    )
    assert browser_page_policy("royalsocietypublishing").body_selectors == (
        ".widget-ArticleFulltext .article-body",
        ".widget-ArticleFulltext",
        ".article-body",
        ".article-content",
    )
    assert browser_page_policy("pnas").body_selectors == (
        "#bodymatter [data-extent='bodymatter'][property='articleBody']",
        "#bodymatter [property='articleBody']",
        "#bodymatter [data-extent='bodymatter']",
        "#bodymatter",
    )
    assert ".core-container" not in browser_page_policy("pnas").body_selectors


def test_body_readiness_budget_includes_dom_evaluation_time(monkeypatch) -> None:
    clock = [0.0]

    class Page:
        def evaluate(self, _script, _arguments):
            clock[0] += 1.1
            return {
                "ready": False,
                "selector": None,
                "textLength": 0,
                "paragraphCount": 0,
                "headingCount": 0,
                "fingerprint": "",
            }

        def wait_for_timeout(self, milliseconds):
            clock[0] += milliseconds / 1000.0

    monkeypatch.setattr(readiness.time, "monotonic", lambda: clock[0])
    result = readiness.wait_for_atypon_body_dom_ready(
        Page(),
        "aip",
        timeout_seconds=1.0,
        poll_interval_ms=750,
    )

    assert result.attempted is True
    assert result.ready is False
    assert result.elapsed_ms == 1100
    assert clock[0] == 1.1


def test_wiley_body_readiness_requires_two_identical_ready_fingerprints(
    monkeypatch,
) -> None:
    clock = [0.0]
    payloads = [
        {
            "ready": True,
            "selector": "section.article-section__content",
            "textLength": 4200,
            "paragraphCount": 4,
            "headingCount": 1,
            "fingerprint": "stable-body",
        },
        {
            "ready": True,
            "selector": "section.article-section__content",
            "textLength": 4200,
            "paragraphCount": 4,
            "headingCount": 1,
            "fingerprint": "stable-body",
        },
    ]

    class Page:
        def evaluate(self, _script, _arguments):
            return payloads.pop(0)

        def wait_for_timeout(self, milliseconds):
            clock[0] += milliseconds / 1000.0

    monkeypatch.setattr(readiness.time, "monotonic", lambda: clock[0])

    result = readiness.wait_for_atypon_body_dom_ready(
        Page(),
        "wiley",
        timeout_seconds=2.0,
        poll_interval_ms=750,
    )

    assert result.ready is True
    assert result.fingerprint == "stable-body"
    assert payloads == []
    assert clock[0] == 0.75


@pytest.mark.parametrize("missing", ["response", "full_text", "consecutive"])
def test_wiley_abstract_without_stable_owned_evidence_uses_budget(monkeypatch, missing):
    clock = [0.0]
    doi = "10.1111/gcb.16758"
    url = f"https://onlinelibrary.wiley.com/doi/abs/{doi}"
    control_doi = "10.1111/another" if missing == "full_text" else doi
    evidence = {
        "loaded": True,
        "url": url,
        "citationDoi": doi,
        "fullTextLinks": [f"https://onlinelibrary.wiley.com/doi/full/{control_doi}"],
        "scripts": f"""
        <script>window.adobeDataLayer.push({{
          "page": {{"tertiary-section": "abs"}},
          "content": {{"item": {{
            "doi": "{doi}", "access": "no", "format-viewed": "abstract"
          }}}}
        }});</script>
        """,
        "text": "Abstract text.",
    }

    class Page:
        def evaluate(self, _script, _arguments):
            if missing == "consecutive" and clock[0] == 0.75:
                return {"ready": False}
            return {"ready": False, "wileyAbstract": evidence}

        def wait_for_timeout(self, milliseconds):
            clock[0] += milliseconds / 1000.0

    monkeypatch.setattr(readiness.time, "monotonic", lambda: clock[0])
    result = readiness.wait_for_atypon_body_dom_ready(
        Page(),
        "wiley",
        timeout_seconds=2.0,
        requested_doi=doi,
        response_url=None if missing == "response" else url,
    )
    assert not result.ready and not result.abstract_only
    assert clock[0] == 2.0


@pytest.mark.parametrize(
    (
        "profile",
        "selector",
        "body_at",
        "request_budget",
        "expected_ready",
        "expected_elapsed",
    ),
    [
        (AIP_BROWSER_PROFILE, ".widget-ArticleFulltext", 57.0, 120.0, True, 57.75),
        (AIP_BROWSER_PROFILE, ".widget-ArticleFulltext", 61.0, 120.0, False, 60.0),
        (AIP_BROWSER_PROFILE, ".widget-ArticleFulltext", 57.0, 30.0, False, 30.0),
        (SCIENCE_BROWSER_PROFILE, "#bodymatter", 39.0, 120.0, True, 39.75),
        (SCIENCE_BROWSER_PROFILE, "#bodymatter", 61.0, 120.0, False, 60.0),
        (SCIENCE_BROWSER_PROFILE, "#bodymatter", 39.0, 30.0, False, 30.0),
    ],
)
def test_provider_readiness_waits_for_slow_body_within_remaining_budget(
    monkeypatch,
    profile,
    selector,
    body_at,
    request_budget,
    expected_ready,
    expected_elapsed,
) -> None:
    clock = [10.0]

    class Page:
        def evaluate(self, _script, _arguments):
            ready = clock[0] - 10.0 >= body_at
            return {
                "ready": ready,
                "selector": selector if ready else None,
                "textLength": 4200 if ready else 0,
                "paragraphCount": 4 if ready else 0,
                "headingCount": 1 if ready else 0,
                "fingerprint": "stable-body" if ready else "",
            }

        def wait_for_timeout(self, milliseconds):
            clock[0] += milliseconds / 1000.0

    monkeypatch.setattr(readiness.time, "monotonic", lambda: clock[0])
    trace = {}
    result = wait_for_browser_html_readiness(
        Page(),
        publisher=profile.catalog.name,
        readiness=BrowserHtmlReadiness(wait_for_article_body=True),
        wait_seconds=8,
        timeout_ms=int((request_budget + 10.0) * 1000),
        request_started=0.0,
        runtime_context=None,
        candidate_trace=trace,
    )

    assert result.ready is expected_ready
    assert clock[0] - 10.0 == expected_elapsed
    assert trace["dom_readiness_result"] == ("ready" if expected_ready else "timeout")
    assert trace["dom_readiness_seconds"] == expected_elapsed


@pytest.mark.parametrize(
    ("request_remaining_ms", "selector_timeout_ms"),
    [(120_000, 60_000), (19_000, 19_000)],
)
def test_rsc_body_selector_uses_readiness_limit_or_shorter_request_deadline(
    monkeypatch, request_remaining_ms, selector_timeout_ms
):
    from unittest import mock

    from paper_fetch.providers.rsc import RscClient

    profile = RscClient(None, {}).require_profile()
    page = mock.Mock()
    monkeypatch.setattr(readiness.time, "monotonic", lambda: 10.0)
    trace = {}
    wait_for_browser_html_readiness(
        page,
        publisher=profile.catalog.name,
        readiness=profile.html_readiness,
        wait_seconds=8,
        timeout_ms=request_remaining_ms + 10_000,
        request_started=0.0,
        runtime_context=None,
        candidate_trace=trace,
        readiness_timeout_seconds=60.0,
    )

    page.wait_for_selector.assert_called_once_with(
        profile.html_readiness.selector, state="attached", timeout=selector_timeout_ms
    )
    page.wait_for_timeout.assert_not_called()
    assert trace["dom_readiness_result"] == "ready"

"""Replay the captured Wiley responses through Chromium and the provider."""

from dataclasses import replace

import pytest

from paper_fetch.providers.browser_runtime import (
    html_fetcher,
    html_page,
    service_client,
)
from paper_fetch.providers.browser_runtime.types import (
    BrowserRuntimeConfig,
    BrowserRuntimeFailure,
)
from paper_fetch.providers.browser_workflow.fetchers import readiness
from paper_fetch.providers.wiley import WileyClient
from paper_fetch.runtime import RuntimeContext
from tests.paths import FIXTURE_DIR
from tests.support._browser_workflow_deps import install_browser_workflow_deps
from tests.support._paper_fetch_support import RecordingTransport, http_response
from tests.support.offline_chromium import prepared_browser


@pytest.mark.browser
@pytest.mark.parametrize("suffix", ["16758", "16998"])
@pytest.mark.parametrize("view", ["abs", "full"])
def test_wiley_readiness_replays_original_responses(
    tmp_path, monkeypatch, suffix, view
):
    monkeypatch.setattr(service_client, "is_remote", lambda config, runtime: False)
    doi = f"10.1111/gcb.{suffix}"
    fixture_name = doi.replace("/", "_")
    fixture = FIXTURE_DIR / "golden_criteria" / fixture_name / "acquisition"
    html_path = (
        FIXTURE_DIR / "block" / fixture_name / "raw.html"
        if view == "abs"
        else fixture / "primary-refresh-2026-11-29" / "original.html"
    )
    url = f"https://onlinelibrary.wiley.com/doi/{view}/{doi}"
    html = html_path.read_bytes()
    runtime = BrowserRuntimeConfig(
        provider="wiley",
        doi=doi,
        artifact_dir=tmp_path,
        headless=True,
        user_agent=None,
        timeout_ms=10000,
    )
    client = WileyClient(None, {"WILEY_TDM_CLIENT_TOKEN": "offline-fixture-token"})
    tdm_url = client._tdm_api_url(doi)
    if view == "abs":
        pdf = (fixture / "subscription-2026-09-15" / "downloaded.pdf").read_bytes()
        client.transport = RecordingTransport(
            {("GET", tdm_url): http_response(tdm_url, pdf, "application/pdf")}
        )

    traces = []
    polls = []
    evaluate = readiness.call_browser_operation

    def record_probe(*args, **kwargs):
        result = evaluate(*args, **kwargs)
        polls.append(result)
        return result

    monkeypatch.setattr(readiness, "call_browser_operation", record_probe)

    def replay_html(_candidates, *, options, **kwargs):
        try:
            response = html_fetcher.fetch_browser_html(
                [url], options=replace(options, readiness_budget_seconds=2.5), **kwargs
            )
        except BrowserRuntimeFailure as exc:
            traces.append(exc.details["browser_runtime_trace"])
            raise
        traces.append(response.diagnostics["browser_runtime_trace"])
        return response

    install_browser_workflow_deps(
        client,
        fetch_html_with_browser=replay_html,
        load_runtime_config=lambda *args, **kwargs: runtime,
        ensure_runtime_ready=lambda config: None,
    )

    def route_document(route):
        if route.request.url == url:
            route.fulfill(status=200, body=html, content_type="text/html")
        else:
            route.abort()

    with prepared_browser() as browser:
        browser_context = browser.new_context()
        browser_context.route("**/*", route_document)
        monkeypatch.setattr(
            html_page,
            "open_browser_context",
            lambda *a, **k: (browser_context, browser_context),
        )
        with RuntimeContext(
            env={}, transport=client.transport, asset_profile="none"
        ) as context:
            payload = client.fetch_raw_fulltext(doi, {"doi": doi}, context=context)
            article = client.to_article_model({"doi": doi}, payload, context=context)

    [trace] = traces
    [candidate] = trace["candidates"]
    if view == "abs":
        assert [poll["wileyAbstract"]["loaded"] for poll in polls[-2:]] == [True, True]
        assert not any(
            poll.get("wileyAbstract", {}).get("loaded") for poll in polls[:-2]
        )
    else:
        assert [poll["ready"] for poll in polls[-2:]] == [True, True]
        assert not any(poll["ready"] for poll in polls[:-2])
    assert candidate["dom_readiness_result"] == (
        "abstract_only" if view == "abs" else "ready"
    )
    assert candidate["dom_readiness_ready"] is (view == "full")
    assert candidate["dom_readiness_seconds"] < 2.5
    assert article.quality.has_fulltext
    if view == "abs":
        assert article.acquisition.representation == "pdf"
        assert payload.content.body == pdf
    else:
        assert article.acquisition.representation == "html"
        assert "## 1 INTRODUCTION" in article.to_ai_markdown(max_tokens="full_text")

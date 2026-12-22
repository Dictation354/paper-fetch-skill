"""AMS navigation, attachments and blocked responses in a real native context."""

import threading

import pytest

from paper_fetch.browser_runtime_policy import selected_backend
from paper_fetch.http import RequestCancelledError
from paper_fetch.providers.browser_runtime.api import (
    fetch_html_with_browser,
    load_runtime_config,
)
from paper_fetch.providers.browser_runtime.navigation import context_get
from paper_fetch.providers.browser_runtime.profile import (
    _native_profile_occupied,
    profile_path,
)
from paper_fetch.providers.browser_runtime.types import (
    BrowserHtmlReadiness,
    BrowserRuntimeFailure,
)
from paper_fetch.providers.browser_workflow.fetchers.context import (
    BrowserDocumentFetcherOptions,
)
from paper_fetch.providers.browser_workflow.fetchers.file import (
    _SharedBrowserFileDocumentFetcher,
)
from paper_fetch.runtime import RuntimeContext
from tests.support.local_http import local_responses as local_responses
from tests.support.offline_byparr import prepare_offline_byparr

pytestmark = pytest.mark.browser


@pytest.fixture
def byparr_env(tmp_path, monkeypatch):
    if selected_backend(provider="ams") != "byparr":
        pytest.skip("AMS uses Chromium on this platform")
    prepare_offline_byparr(monkeypatch)
    return {
        "XDG_DATA_HOME": str(tmp_path),
        "BROWSER_TIMEZONE": "UTC",
        "BROWSER_LOCALE": "en-US",
    }


def test_ams_native_byparr_navigation_download_and_block(local_responses, byparr_env):
    attachment = b"%PDF-1.7\nOriginal local attachment bytes\n%%EOF"
    blocked = (
        b"<html><title>Just a moment...</title><body>Verify you are human</body></html>"
    )
    article = b'<html><title>Local AMS article</title><body><article>Results</article><a href="/supplement.pdf">Supplement</a></body></html>'
    requests = []

    def respond(path, headers):
        requests.append((path, headers.get("cookie")))
        if path == "/supplement.pdf":
            return (
                200,
                {
                    "Content-Type": "application/pdf",
                    "Content-Disposition": 'attachment; filename="supplement.pdf"',
                },
                attachment,
            )
        if path in {"/blocked", "/blocked.pdf"}:
            return (
                403,
                {"Content-Type": "text/html", "cf-mitigated": "challenge"},
                blocked,
            )
        return (
            200,
            {"Content-Type": "text/html", "Set-Cookie": "test=profile; Path=/"},
            article,
        )

    base = local_responses(respond)
    config = load_runtime_config(byparr_env, provider="ams", doi="10.1175/local")

    with RuntimeContext(env=byparr_env) as runtime:

        def fetch_html(path):
            return fetch_html_with_browser(
                [base + path],
                publisher="ams",
                config=config,
                runtime_context=runtime,
                wait_seconds=0,
                readiness=BrowserHtmlReadiness(wait_for_article_body=False),
            )

        result = fetch_html("/article")
        assert result.title == "Local AMS article"
        assert result.response_status == 200
        assert result.browser_context_seed["diagnostics"]["browser_backend"] == "byparr"
        context = runtime.new_browser_context_for_runtime_config(config)
        owner = context._paper_fetch_navigator
        assert _native_profile_occupied(profile_path(config), config.backend)

        fetcher = _SharedBrowserFileDocumentFetcher(
            browser_context_seed_getter=lambda: result.browser_context_seed,
            seed_urls_getter=lambda: [result.final_url],
            runtime_context=runtime,
            browser_options=BrowserDocumentFetcherOptions(
                runtime_config=config, file_fetch_mode="page_click"
            ),
        )
        try:
            url = base + "/supplement.pdf"
            downloaded = fetcher(url, {"kind": "supplementary", "source_url": url})
            assert downloaded is not None, fetcher.failure_for(url)
            assert downloaded["body"] == attachment
            assert downloaded.route_diagnostics["capture_event"] == "download"
        finally:
            fetcher.close()

        response = context_get(context, base + "/blocked.pdf", timeout=10000)
        assert (response.status, response.body()) == (403, blocked)
        assert requests.count(("/blocked.pdf", "test=profile")) == 1
        assert runtime.new_browser_context_for_runtime_config(config) is context
        with pytest.raises(BrowserRuntimeFailure) as error:
            fetch_html("/blocked")
        assert error.value.kind == "cloudflare_challenge"
        assert [path for path, _ in requests].count("/blocked") == 1
    assert owner.diagnostics["session_closed"] is True
    assert owner.context is None
    assert not _native_profile_occupied(profile_path(config), config.backend)


@pytest.mark.parametrize("expired", [False, True], ids=["cancel", "timeout"])
def test_byparr_stops_pending_get_before_late_redirect(
    local_responses, byparr_env, expired
):
    cancelled = threading.Event()
    release = threading.Event()
    redirected = threading.Event()
    requests = []

    def respond(path, headers):
        requests.append((path, headers.get("x-test")))
        if path == "/start":
            return 302, {"Location": "/pending", "Set-Cookie": "partial=1; Path=/"}, b""
        if path == "/pending":
            if expired:
                runtime.browser_deadline_monotonic = 0
            else:
                cancelled.set()
            release.wait(10)
            return 302, {"Location": "/late"}, b""
        if path == "/late":
            redirected.set()
        return 200, {"Set-Cookie": "complete=1; Path=/"}, b"done"

    base = local_responses(respond)
    config = load_runtime_config(byparr_env, provider="ams", doi="10.1175/local")
    with RuntimeContext(env=byparr_env, cancel_check=cancelled.is_set) as runtime:
        context = runtime.new_browser_context_for_runtime_config(config)
        deadline = runtime.browser_deadline_monotonic
        try:
            expected = BrowserRuntimeFailure if expired else RequestCancelledError
            with pytest.raises(expected) as error:
                context_get(context, base + "/start", headers={"X-Test": "pending"})
            if expired:
                assert error.value.kind == "byparr_timeout"
        finally:
            release.set()
            cancelled.clear()
            runtime.browser_deadline_monotonic = deadline

        assert not redirected.wait(0.5)
        assert requests == [("/start", "pending"), ("/pending", "pending")]
        assert not context.cookies()
        assert runtime.new_browser_context_for_runtime_config(config) is context
        response = context_get(context, base + "/next")
        assert (response.status, response.url, response.body()) == (
            200,
            base + "/next",
            b"done",
        )
        assert [(c["name"], c["value"]) for c in context.cookies()] == [
            ("complete", "1")
        ]

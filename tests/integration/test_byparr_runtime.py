"""AMS navigation, attachments and blocked responses in a real native context."""

import pytest

from paper_fetch import provider_catalog
from paper_fetch.browser_runtime_policy import selected_backend
from paper_fetch.providers.browser_runtime.api import (
    fetch_html_with_browser,
    load_runtime_config,
)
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

pytestmark = pytest.mark.browser


def test_ams_native_byparr_navigation_download_and_block(
    local_responses, tmp_path, monkeypatch
):
    if selected_backend({}, provider="ams") != "byparr":
        pytest.skip("AMS uses Chromium on this platform")
    from invisible_core import _security_state
    from invisible_core.download import engine_status

    if not engine_status()[0]:
        pytest.skip("requires a prepared Invisible executable")

    # The local HTTP server needs no Firefox certificate data from Mozilla.
    monkeypatch.setattr(_security_state, "ensure_security_state", lambda **_: None)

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
    from dataclasses import replace

    catalog = dict(provider_catalog.PROVIDER_CATALOG)
    catalog["ams"] = replace(catalog["ams"], browser_home_url=base + "/")
    monkeypatch.setattr(provider_catalog, "PROVIDER_CATALOG", catalog)
    env = {
        "XDG_DATA_HOME": str(tmp_path),
        "BROWSER_TIMEZONE": "UTC",
        "BROWSER_LOCALE": "en-US",
    }
    config = load_runtime_config(env, provider="ams", doi="10.1175/local")

    with RuntimeContext(env=env) as runtime:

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

        from paper_fetch.providers.browser_runtime.navigation import context_get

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

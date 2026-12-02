"""Native Invisible sessions and original bytes through local browser routes."""

import os
from pathlib import Path

import pytest

from paper_fetch.browser_preflight import static_browser_capabilities
from paper_fetch.browser_runtime_policy import selected_backend
from paper_fetch.providers import _pdf_fallback
from paper_fetch.providers._pdf_common import PdfFetchResult
from paper_fetch.providers.browser_runtime.api import (
    load_runtime_config,
    prepare_runtime,
)
from paper_fetch.providers.browser_runtime.context import browser_context
from paper_fetch.providers.browser_runtime.navigation import context_get, navigate_page
from paper_fetch.providers.browser_runtime.profile import trusted_profile_digest
from paper_fetch.providers.browser_workflow.fetchers.context import (
    BrowserDocumentFetcherOptions,
)
from paper_fetch.providers.browser_workflow.fetchers.file import (
    _SharedBrowserFileDocumentFetcher,
)
from paper_fetch.runtime import RuntimeContext
from tests.support.local_http import local_responses as local_responses

pytestmark = pytest.mark.browser


def test_invisible_profile_and_downloads(local_responses, tmp_path, monkeypatch):
    if selected_backend({}, provider="pnas") != "byparr":
        pytest.skip("requires the native Byparr platform")
    cache = os.environ.get("PAPER_FETCH_TEST_BYPARR_CACHE")
    if not cache:
        pytest.skip("requires a prepared temporary Byparr component cache")
    from invisible_core.download import engine_status

    assert engine_status()[0]
    monkeypatch.setenv("BROWSER_TIMEZONE", "UTC")
    monkeypatch.setenv("BROWSER_LOCALE", "en-US")
    pdf = b"%PDF-1.7\nlocal test bytes\n%%EOF"
    supplement = bytes(range(256))
    article = b'<html><title>Local article</title><a href="/supplement.bin">Supplement</a></html>'

    def response(path, headers):
        if path == "/paper.pdf":
            assert "profile=local" in headers.get("cookie", "")
            return (
                200,
                {
                    "content-type": "application/pdf",
                    "content-disposition": "attachment; filename=paper.pdf",
                },
                pdf,
            )
        if path == "/supplement.bin":
            assert "profile=local" in headers.get("cookie", "")
            return (
                200,
                {
                    "content-type": "application/octet-stream",
                    "content-disposition": "attachment; filename=supplement.bin",
                },
                supplement,
            )
        return (
            200,
            {
                "content-type": "text/html",
                "set-cookie": "profile=local; Max-Age=3600; Path=/",
            },
            article,
        )

    base = local_responses(response)
    profile = tmp_path / "firefox"
    env = {
        "PAPER_FETCH_BROWSER_PROFILE_DIR": str(profile),
        "PAPER_FETCH_BROWSER_COMPONENT_CACHE": cache,
        "BROWSER_TIMEZONE": "UTC",
        "BROWSER_LOCALE": "en-US",
    }
    config = load_runtime_config(env, provider="pnas", doi="10.1073/local")

    def convert(**kwargs):
        assert kwargs["pdf_bytes"] == pdf
        return PdfFetchResult(
            kwargs["source_url"], kwargs["final_url"], pdf, "Local PDF"
        )

    monkeypatch.setattr(_pdf_fallback, "pdf_fetch_result_from_bytes", convert)
    component = prepare_runtime(config)
    assert component.is_relative_to(Path(cache))
    capabilities = static_browser_capabilities(env, provider="pnas")
    assert capabilities["selected_backend"] == "byparr"
    assert capabilities["invisible-playwright"]["version"] == "0.61.0"
    assert capabilities["browser_runtime"]["details"]["engine"] == "invisible"
    assert capabilities["browser_runtime"]["details"]["component_installed"] is True
    assert capabilities["browser_runtime"]["details"]["profile_dir"] == str(profile)
    with RuntimeContext(env=env) as runtime:
        session = runtime.new_browser_context_for_runtime_config(config)
        assert runtime.new_browser_context_for_runtime_config(config) is session
        page = session.new_page()
        navigate_page(page, base + "/article", timeout_ms=10000)
        assert page.title() == "Local article"
        assert context_get(session, base + "/paper.pdf", timeout=10000).body() == pdf
        fetched_pdf = _pdf_fallback.fetch_pdf_with_browser(
            [base + "/paper.pdf"],
            artifact_dir=config.artifact_dir,
            browser_config=config,
            request=_pdf_fallback.PdfRequestContext(runtime=runtime, browser_only=True),
        )
        assert fetched_pdf.pdf_bytes == pdf
        fetcher = _SharedBrowserFileDocumentFetcher(
            browser_context_seed_getter=lambda: {
                "browser_final_url": base + "/article"
            },
            seed_urls_getter=lambda: [base + "/article"],
            runtime_context=runtime,
            browser_options=BrowserDocumentFetcherOptions(
                runtime_config=config, file_fetch_mode="page_click"
            ),
        )
        try:
            result = fetcher(base + "/supplement.bin", {"kind": "supplementary"})
            assert result is not None, fetcher.failure_for(base + "/supplement.bin")
            assert result["body"] == supplement
            assert result.route_diagnostics["capture_event"] == "download"
        finally:
            fetcher.close()
    assert (profile / "cookies.sqlite").is_file()
    assert trusted_profile_digest(profile, "pnas", backend="byparr")
    assert trusted_profile_digest(profile, "pnas", backend="scrapling") is None
    with browser_context(config) as reopened:
        assert any(
            cookie["name"] == "profile" for cookie in reopened.context.cookies(base)
        )

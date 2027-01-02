from __future__ import annotations

import base64
from unittest import mock

import pytest

from paper_fetch.providers.browser_workflow.fetchers import context as fetcher_context
from paper_fetch.providers.browser_workflow.fetchers import file as file_fetchers
from paper_fetch.providers.browser_workflow.fetchers import image as image_fetchers
from tests.support.offline_chromium import prepared_browser


@pytest.mark.browser
def test_wiley_picture_uses_loaded_target_at_both_viewports(monkeypatch):
    from pathlib import Path

    from paper_fetch.extraction.image_payloads import image_dimensions_from_bytes
    from paper_fetch.providers.browser_workflow.fetchers.scripts import (
        _ARTICLE_IMAGE_CANVAS_EXPORT_SCRIPT,
        _LOADED_IMAGE_CANVAS_EXPORT_SCRIPT,
    )

    fixtures = Path(__file__).parents[1] / "fixtures" / "golden_criteria"
    full = (
        fixtures / "10.1371_journal.pone.0015338/body_assets/pone.0015338.g002.png"
    ).read_bytes()
    preview = (
        fixtures / "10.1063_5.0129134/body_assets/m_125205_1_f4.jpeg"
    ).read_bytes()
    target = "https://example.test/full.png"
    html = '<picture><source media="(min-width: 1600px)" srcset="/full.png"><img id="target" src="/preview.jpg"></picture>'
    fetcher = image_fetchers._SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: {}, seed_urls_getter=lambda: []
    )
    fake = mock.Mock()
    fake.evaluate.return_value = {"ready": True}
    fetcher._wait_for_primary_image(
        fake,
        target,
        budget=image_fetchers._ImageFetchBudget(),
        require_target_match=True,
    )
    readiness_script = fake.evaluate.call_args.args[0]

    def route_asset(route):
        url = route.request.url
        if url.endswith("/article"):
            route.fulfill(body=html, content_type="text/html")
        else:
            route.fulfill(
                body=full if url == target else preview,
                content_type="image/png" if url == target else "image/jpeg",
            )

    with prepared_browser() as browser:
        for width in (1280, 1920):
            context = browser.new_context(viewport={"width": width, "height": 1080})
            context.route("https://example.test/**", route_asset)
            page = context.new_page()
            page.goto("https://example.test/article")
            page.locator("#target").evaluate("(image) => image.decode()")
            expected_src = (
                target if width == 1920 else "https://example.test/preview.jpg"
            )
            assert (
                page.locator("#target").evaluate("(image) => image.currentSrc")
                == expected_src
            )
            fetcher._page = page
            fetcher._context = context
            with mock.patch.object(
                page,
                "wait_for_timeout",
                side_effect=AssertionError("unexpected image wait"),
            ):
                warmed = fetcher._payload_from_warmed_article_image(
                    page,
                    target,
                    budget=image_fetchers._ImageFetchBudget(),
                    require_target_match=True,
                )
                assert (warmed is not None) == (width == 1920)
                payload = fetcher._fetch_with_page(
                    page,
                    target,
                    budget=image_fetchers._ImageFetchBudget(),
                    require_target_match=True,
                )
            assert payload["url"] == target
            assert image_dimensions_from_bytes(payload["body"]) == (2068, 470)
            # A target declared only in picture sources is also rejected by
            # post-navigation readiness and the loaded-image canvas script.
            page.goto("https://example.test/article")
            page.locator("#target").evaluate("(image) => image.decode()")
            for script in (
                _ARTICLE_IMAGE_CANVAS_EXPORT_SCRIPT,
                _LOADED_IMAGE_CANVAS_EXPORT_SCRIPT,
            ):
                result = page.evaluate(script, [target, 80, 80, False, True])
                assert bool(result.get("ok")) == (width == 1920)
                if warmed is not None:
                    assert "dataURL" not in result
                    assert (
                        base64.b64decode(result["bodyB64"], validate=True)
                        == warmed["body"]
                    )
            ready = page.evaluate(readiness_script, [80, 80, target, False, True])
            assert ready["ready"] == (width == 1920)
            if width == 1920:
                page.evaluate("""async () => {
                    const other = new Image(); other.src = '/other.jpg';
                    document.body.append(other); await other.decode();
                }""")
                for mode in (
                    "incomplete",
                    "zero_width",
                    "zero_height",
                    "tiny",
                    "empty",
                    "missing",
                ):
                    page.locator("#target").evaluate(
                        """(image, mode) => {
                        for (const key of ['complete', 'naturalWidth', 'naturalHeight']) delete image[key];
                        const changes = {incomplete: ['complete', false], zero_width: ['naturalWidth', 0],
                            zero_height: ['naturalHeight', 0], tiny: ['naturalWidth', 22]};
                        if (changes[mode]) Object.defineProperty(image, changes[mode][0],
                            {value: changes[mode][1], configurable: true});
                        if (mode === 'missing') image.remove();
                    }""",
                        mode,
                    )
                    candidate = "" if mode == "empty" else target
                    for script in (
                        _ARTICLE_IMAGE_CANVAS_EXPORT_SCRIPT,
                        _LOADED_IMAGE_CANVAS_EXPORT_SCRIPT,
                    ):
                        result = page.evaluate(script, [candidate, 80, 80, False, True])
                        assert not result.get("ok"), (mode, result)
                    ready = page.evaluate(
                        readiness_script, [80, 80, candidate, False, True]
                    )
                    assert not ready["ready"], (mode, ready)
            context.close()


@pytest.fixture
def wiley_attachment():
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    body = b"PK\x03\x04real-browser-supplement"
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            received.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header(
                "Content-Disposition", 'attachment; filename="supplement.docx"'
            )
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", body, received
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.browser
@pytest.mark.parametrize(
    "ignored_click, reclose_after_visible",
    [(False, False), (True, False), (False, True)],
)
def test_wiley_click_survives_collapsed_panel_redraw_in_browser(
    monkeypatch, ignored_click, reclose_after_visible, wiley_attachment
):
    from types import SimpleNamespace

    base, body, received = wiley_attachment
    article_url = base + "/article"
    file_url = base + "/supplement.docx"
    html = (
        """<section class="article-section__content"><h2>Results</h2><p>"""
        + "Article body. " * 120
        + """</p><p>Second paragraph.</p></section>
    <section class="article-section__supporting"><div class="accordion">
      <a class="accordion__control" aria-expanded="false" onclick="this.parentElement.innerHTML='<a href=/supplement.docx download>Supporting file</a>'">Supporting Information</a>
      <div hidden><a href="/supplement.docx" download>Supporting file</a></div>
    </div></section>"""
    )
    if ignored_click:
        # The initial control is replaced before its delayed handler is ready.
        html = html.replace(
            'onclick="this.parentElement.innerHTML=',
            "onclick=\"if (!this.dataset.ready) { const replacement = this.cloneNode(true); this.replaceWith(replacement); setTimeout(() => replacement.dataset.ready = 'true', 200); return; } this.parentElement.innerHTML=",
        )
    reclosed = []
    if reclose_after_visible:
        from playwright.sync_api import Locator

        original_wait_for = Locator.wait_for

        def wait_then_reclose(locator, **kwargs):
            result = original_wait_for(locator, **kwargs)
            if kwargs.get("state") == "visible":
                # Reproduce the live page hiding the panel after visibility
                # succeeds but before the download action starts.
                locator.evaluate(
                    "(anchor) => anchor.closest('.accordion').style.display = 'none'"
                )
                reclosed.append(not locator.is_visible())
            return result

        monkeypatch.setattr(Locator, "wait_for", wait_then_reclose)
    with prepared_browser() as browser:
        context = browser.new_context()
        context.route(
            article_url,
            lambda route: route.fulfill(body=html, content_type="text/html"),
        )
        page = context.new_page()
        page.goto(article_url)
        fetcher = file_fetchers._SharedBrowserFileDocumentFetcher(
            browser_context_seed_getter=lambda: {"browser_final_url": article_url},
            seed_urls_getter=lambda: [article_url],
            browser_options=fetcher_context.BrowserDocumentFetcherOptions(
                runtime_config=SimpleNamespace(provider="wiley"),
                file_fetch_mode="page_click",
            ),
        )
        fetcher._page = page
        fetcher._context = context
        result = fetcher(file_url, {"kind": "supplementary"})
        assert result is not None, fetcher.failure_for(file_url)
        assert result["body"] == body
        # Chromium's native download event carries its URL and file while
        # the download attribute can prevent page network events for the GET.
        assert result.route_diagnostics["capture_event"] == "download"
        assert result["url"] == file_url
        assert result["status_code"] in {None, 200}
        if result["status_code"] == 200:
            assert (
                result["headers"]["content-disposition"]
                == 'attachment; filename="supplement.docx"'
            )
        assert received == ["/supplement.docx"]
        assert reclosed == ([True] if reclose_after_visible else [])
        context.close()


@pytest.mark.browser
def test_tandf_image_navigation_preserves_response_bytes_without_dom_event_wait(
    monkeypatch,
    tmp_path,
):

    from paper_fetch.providers.browser_runtime.types import BrowserRuntimeConfig
    from tests.support.wiley_page_assets import png_bytes

    target = "https://example.test/full.png"
    body = png_bytes(640, 480)
    config = BrowserRuntimeConfig(
        provider="tandf",
        doi="10.1080/test",
        artifact_dir=tmp_path,
        headless=True,
        user_agent=None,
    )
    fetcher = image_fetchers._SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: {},
        seed_urls_getter=lambda: [],
        browser_options=fetcher_context.BrowserDocumentFetcherOptions(
            runtime_config=config
        ),
    )
    # Isolate the navigation fallback after earlier asset transports were unavailable.
    for name in (
        "_payload_from_warmed_article_image",
        "_payload_from_page_fetch_url",
        "_payload_from_context_request",
    ):
        monkeypatch.setattr(fetcher, name, lambda *args, **kwargs: None)
    monkeypatch.setattr(image_fetchers, "_IMAGE_DOCUMENT_NAVIGATION_TIMEOUT_MS", 1500)
    with prepared_browser() as browser:
        context = browser.new_context()
        context.route(
            target, lambda route: route.fulfill(body=body, content_type="image/png")
        )
        fetcher._context = context
        fetcher._page = context.new_page()
        with mock.patch.object(
            fetcher._page, "goto", wraps=fetcher._page.goto
        ) as navigation:
            result = fetcher._fetch_with_page(
                fetcher._page, target, budget=image_fetchers._ImageFetchBudget()
            )
        assert result is not None
        assert result["body"] == body
        assert result["url"] == target
        assert navigation.call_args.kwargs["wait_until"] == "commit"
        context.close()


@pytest.mark.browser
def test_pnas_targeted_legacy_formula_recovers_original_in_browser(
    tmp_path, monkeypatch
):
    from pathlib import Path

    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
    from paper_fetch.providers.browser_runtime.types import BrowserRuntimeConfig
    from paper_fetch.providers.pnas import PnasClient
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.targeted_assets import (
        AssetContext,
        discover_content_images,
        fetch_selected_assets,
    )
    from tests.support._browser_workflow_deps import install_browser_workflow_deps
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
    from tests.support.wiley_page_assets import png_bytes

    doi = "10.1073/pnas.1222477110"
    page = f"https://www.pnas.org/doi/full/{doi}"
    path = f"/cms/{doi}/asset/abc/assets/graphic/eq.gif"
    target = "https://www.pnas.org" + path
    fragment = (
        '<article><section id="bodymatter">'
        "<h2>Results</h2><p>The first expression is a legacy inline formula. "
        "The image that follows is a full article figure from the same source. "
        "Both assets are served from the journal's original graphic directory. "
        f'<span role="math"><span class="inline-graphic"><img src="{path}"></span></span>'
        "</p><p>The reader can select only the inline formula while leaving "
        "the neighboring figure untouched. Its full image is available from the "
        "original URL through normal browser navigation.</p>"
        f'<figure class="graphic"><img src="{path.replace("eq.gif", "fig.jpeg")}"></figure>'
        "</section></article>"
    )
    content = ProviderContent(
        route_kind="html",
        route_name="browser_html",
        source_url=page,
        content_type="text/html",
        body=fragment.encode(),
    )
    transport = FixtureHtmlTransport(
        {target: http_response(target, b"Denied", "text/html", status_code=403)}
    )
    client = PnasClient(transport, {})
    config = BrowserRuntimeConfig("pnas", doi, tmp_path, True, None)
    fetcher = image_fetchers._SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: {},
        seed_urls_getter=lambda: [],
        browser_options=fetcher_context.BrowserDocumentFetcherOptions(
            runtime_config=config
        ),
    )
    install_browser_workflow_deps(
        client,
        load_runtime_config=lambda *a, **kw: config,
        ensure_runtime_ready=lambda config: None,
        image_fetcher_factory=lambda **kw: fetcher,
    )
    # Isolate navigation after the browser request and in-page fetch fail.
    monkeypatch.setattr(
        fetcher, "_payload_from_context_request", lambda url, *, budget: None
    )
    monkeypatch.setattr(
        fetcher, "_payload_from_page_fetch_url", lambda page, url, *, budget: None
    )
    body = png_bytes(22, 16)
    with (
        prepared_browser() as browser,
        RuntimeContext(
            env={}, transport=transport, clients={"pnas": client}
        ) as runtime,
    ):
        context = browser.new_context()
        context.route(
            "**/*", lambda route: route.fulfill(body=body, content_type="image/png")
        )
        fetcher._context = context
        fetcher._page = context.new_page()
        payload = client.ensure_html_markdown(
            RawFulltextPayload(provider="pnas", content=content),
            {"doi": doi},
            context=runtime,
        )
        assets = discover_content_images(
            payload.content,
            provider="pnas",
            article_identity=doi,
            client=client,
            context=runtime,
        )
        formula, figure = assets
        assert formula["kind"] == "formula"
        assert figure["kind"] == "figure"
        result = fetch_selected_assets(
            AssetContext(
                doi=doi,
                provider="pnas",
                source_url=page,
                assets=assets,
                discovery_complete=True,
            ),
            asset_ids=[formula["asset_id"]],
            output_dir=str(tmp_path / "selected"),
            runtime=runtime,
        )
        (saved,) = result["results"]
        assert saved["status"] == "ok", saved
        assert saved["asset_id"] == formula["asset_id"]
        assert saved["download_url"] == target and saved["download_tier"] == "full_size"
        assert Path(saved["path"]).read_bytes() == body
        assert [c["url"] for c in transport.calls] == [target]


pytestmark = pytest.mark.usefixtures("service_side_policies")

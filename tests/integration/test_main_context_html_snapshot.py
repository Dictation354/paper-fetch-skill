"""Offline browser contracts for atomic HTML capture after body readiness."""

import json
import threading
from unittest import mock

import pytest

from paper_fetch.http import RequestCancelledError
from paper_fetch.providers.base import (
    ProviderContent,
    ProviderFailure,
    RawFulltextPayload,
)
from paper_fetch.providers.browser_runtime import html_fetcher as fetcher
from paper_fetch.providers.browser_runtime import html_page
from paper_fetch.providers.browser_runtime.types import (
    BrowserHtmlReadiness,
    BrowserRuntimeConfig,
    BrowserRuntimeFailure,
)
from paper_fetch.providers.wiley import WileyClient
from paper_fetch.runtime import RuntimeContext
from tests.support.offline_chromium import prepared_browser


@pytest.fixture
def browser_page(monkeypatch):
    with prepared_browser(monkeypatch) as browser:
        context = browser.new_context()
        page = context.new_page()
        register_route = page.route

        def offline_route(pattern, handler):
            # PNAS installs a page-level metrics filter. Continue through the
            # offline context routes instead of sending its requests online.
            class OfflineRoute:
                def __init__(self, route):
                    self.route = route

                def __getattr__(self, name):
                    return getattr(self.route, name)

                def continue_(self):
                    self.route.fallback()

            register_route(pattern, lambda route: handler(OfflineRoute(route)))

        monkeypatch.setattr(page, "route", offline_route)
        yield context, page
        context.close()


def _article(provider):
    body = (
        "<h2>Results</h2><p>" + "Research evidence. " * 600 + "</p><p>Discussion.</p>"
    )
    body += "<math><mi>x</mi><mo>=</mo><mn>2</mn></math>"
    body += '<p>Study <a role="doc-biblioref" href="#R2">2</a>.</p>'
    if provider == "wiley":
        body = (
            '<section class="article-section__content en main">' + body + "</section>"
        )
    else:
        body = (
            '<section id="bodymatter" data-extent="bodymatter" property="articleBody">'
            + body
            + "</section>"
        )
    return body


@pytest.mark.browser
@pytest.mark.parametrize(
    "provider,host",
    [
        ("pnas", "www.pnas.org"),
        ("science", "www.science.org"),
        ("wiley", "onlinelibrary.wiley.com"),
    ],
)
def test_ready_html_snapshot_keeps_delayed_body_math_and_prepared_references(
    browser_page,
    monkeypatch,
    tmp_path,
    provider,
    host,
):
    context, page = browser_page
    url = f"https://{host}/doi/full/10.1000/test"
    html = "<!DOCTYPE html><title>Loaded article</title><article></article><script>"
    html += (
        'setTimeout(() => document.querySelector("article").innerHTML = '
        + json.dumps(_article(provider))
        + ", 100);"
    )
    html += '</script><section id="bibliography"><div class="biblioentry"><div class="citations" id="R1"><div class="citation-content">First study.</div></div></div>'
    html += """</section><script>
        const bibliography = document.querySelector('#bibliography');
        bibliography.scrollIntoView = () => setTimeout(() => bibliography.insertAdjacentHTML(
            'beforeend', '<div class=biblioentry><div class=citations id=R2><div class=citation-content>Prepared second study.</div></div></div>'
        ), 100);
    </script>"""
    context.route(
        "**/*", lambda route: route.fulfill(body=html, content_type="text/html")
    )
    monkeypatch.setattr(
        html_page, "open_browser_context", lambda *_a, **_k: (None, context)
    )
    # Use the actual routed page, while allowing the fetcher to own its lifecycle.
    monkeypatch.setattr(context, "new_page", lambda: page)
    owner_thread = threading.get_ident()
    snapshots = []
    capture = html_page._main_context_html_snapshot

    def record_snapshot(*args, **kwargs):
        assert threading.get_ident() == owner_thread
        result = capture(*args, **kwargs)
        snapshots.append(result)
        return result

    monkeypatch.setattr(html_page, "_main_context_html_snapshot", record_snapshot)
    with mock.patch.object(
        page._impl_obj, "content", side_effect=AssertionError("utility capture used")
    ):
        result = fetcher.fetch_browser_html(
            [url],
            publisher=provider,
            config=BrowserRuntimeConfig(
                provider=provider,
                doi="10.1000/test",
                artifact_dir=tmp_path,
                headless=True,
                user_agent=None,
            ),
            readiness=BrowserHtmlReadiness(wait_for_article_body=True),
        )
    assert len(snapshots) == 2 and all(snapshots)
    assert result.html.startswith("<!DOCTYPE html>")
    assert "<math>" in result.html and "Research evidence." in result.html
    assert result.final_url == url and result.title == "Loaded article"
    trace = result.diagnostics["browser_runtime_trace"]["candidates"][0]
    assert trace["dom_readiness_ready"] and trace["dom_readiness_seconds"] >= 0.75
    if provider == "science":
        assert 'id="R2"' not in snapshots[0][0]
        assert 'id="R2"' in result.html and "Prepared second study." in result.html
        assert not trace["provider_page_preparation"]["missing_reference_targets"]


@pytest.mark.browser
@pytest.mark.parametrize(
    "scenario, completion, clicks, funding",
    [
        ("lazy", "loaded", 1, True),
        ("loaded", "no_placeholder", 0, True),
        ("missing_tab", "no_visible_tab", 0, False),
        ("hidden_tab", "no_visible_tab", 0, False),
        ("no_funding", "loaded", 1, False),
        ("timeout", "timed_out", 1, False),
        ("short_budget", "timed_out", 1, False),
        ("cancel", None, 1, False),
    ],
)
def test_wiley_information_is_completed_before_the_rendered_snapshot(
    browser_page, monkeypatch, tmp_path, scenario, completion, clicks, funding
):
    context, page = browser_page
    # The placeholder, tab relationship and detail subtree are from the
    # captured Wiley DOM and Information response for this DOI.
    doi = "10.1029/2026ef008515"
    url = f"https://agupubs.onlinelibrary.wiley.com/doi/full/{doi}"
    funders = """<section class="funding-information research-funding">
      <h3 class="info-header">Research funding</h3><ul class="unordered-list">
      <li>Cooperative Institute for Research in Environmental Sciences. Grant Number:
      <span class="fundingNumber">NA22OAR4320151</span></li>
      <li>NOAA Earth Radiation Budget</li></ul></section>"""
    details = '<section class="info-tab-wrapper"><section class="details"><h3>Details</h3></section>'
    details += (funders if scenario != "no_funding" else "") + "</section>"
    pane_class = "" if scenario == "loaded" else ' class="empty"'
    pane_content = details if scenario == "loaded" else '<div class="contentTab"></div>'
    tab = ""
    if scenario != "missing_tab":
        hidden = " hidden" if scenario == "hidden_tab" else ""
        tab = (
            '<a id="pane-pcw-detailscon" role="tab" class="details-tab"'
            ' href="#pane-pcw-details" aria-controls="pane-pcw-details"'
            f'{hidden} onclick="loadDetails(event)"><h2>Information</h2></a>'
        )
    action = ""
    if scenario in {"lazy", "no_funding"}:
        action = f"setTimeout(() => pane.innerHTML = {json.dumps(details)}, 150);"
    elif scenario == "cancel":
        action = "setTimeout(() => console.log('cancel'), 150);"
    html = (
        f'<!DOCTYPE html><title>Loaded article</title><meta name="citation_doi" content="{doi}">'
        '<article><div class="article__body"><div class="article-section__full">'
        + _article("wiley")
        + '<section class="article-section__content"><h2 class="article-section__title">'
        "Acknowledgments</h2><p>Existing acknowledgment.</p></section>"
        "</div></div>"
        + tab
        + f'<div id="pane-pcw-details" role="tabpanel"{pane_class}>{pane_content}</div>'
        '<script>function loadDetails(event) { event.preventDefault(); console.log("clicked");'
        'const pane = document.querySelector("#pane-pcw-details");'
        + action
        + "}</script></article>"
    )
    context.route(
        "**/*", lambda route: route.fulfill(body=html, content_type="text/html")
    )
    monkeypatch.setattr(
        html_page, "open_browser_context", lambda *_a, **_k: (None, context)
    )
    monkeypatch.setattr(context, "new_page", lambda: page)
    messages = []
    page.on("console", lambda message: messages.append(message.text))
    with RuntimeContext(env={}, cancel_check=lambda: "cancel" in messages) as runtime:
        options = dict(
            publisher="wiley",
            config=BrowserRuntimeConfig(
                provider="wiley",
                doi=doi,
                artifact_dir=tmp_path,
                headless=True,
                user_agent=None,
            ),
            readiness=BrowserHtmlReadiness(wait_for_article_body=True),
            runtime_context=runtime,
            max_timeout_ms=3000 if scenario == "short_budget" else 15000,
        )
        if scenario == "cancel":
            with pytest.raises(RequestCancelledError):
                fetcher.fetch_browser_html([url], **options)
            assert messages.count("clicked") == clicks
            return
        result = fetcher.fetch_browser_html([url], **options)
    assert messages.count("clicked") == clicks
    trace = result.diagnostics["browser_runtime_trace"]["candidates"][0]
    assert trace["article_completion"] == completion
    assert trace["provider_page_preparation"]["mathjax_original_mathml"] == 0
    article = WileyClient(None, {}).to_article_model(
        {"title": "Loaded article", "doi": doi},
        RawFulltextPayload(
            provider="wiley",
            content=ProviderContent(
                route_kind="html",
                route_name="browser_html",
                source_url=result.final_url,
                content_type="text/html",
                body=result.html.encode(),
            ),
        ),
    )
    markdown = article.to_ai_markdown(max_tokens="full_text")
    assert "Research evidence." in markdown, article.warnings
    assert markdown.index("Results") < markdown.index("Acknowledgments")
    sections = [s for s in article.sections if s.heading == "Research funding"]
    assert markdown.count("### Research funding") == int(funding)
    if funding:
        (section,) = sections
        assert section.kind == "back_matter"
        assert markdown.index("Acknowledgments") < markdown.index("Research funding")
        assert (
            markdown.index(
                "Cooperative Institute for Research in Environmental Sciences"
            )
            < markdown.index("NA22OAR4320151")
            < markdown.index("NOAA Earth Radiation Budget")
        )
    else:
        assert not sections


@pytest.mark.browser
def test_snapshot_navigation_race_falls_back_to_current_native_document(
    browser_page,
    monkeypatch,
    tmp_path,
):
    context, page = browser_page
    context.route(
        "**/*",
        lambda route: route.fulfill(
            body="<!DOCTYPE html><title>"
            + route.request.url.rsplit("/", 1)[-1]
            + "</title><article>"
            + _article("pnas")
            + "</article>",
            content_type="text/html",
        ),
    )
    monkeypatch.setattr(
        html_page, "open_browser_context", lambda *_a, **_k: (None, context)
    )
    monkeypatch.setattr(context, "new_page", lambda: page)
    evaluate = page._impl_obj.evaluate
    captures = []

    async def navigating_evaluate(script, *args):
        result = await evaluate(script, *args)
        if script == html_page._MAIN_CONTEXT_HTML_SNAPSHOT_SCRIPT:
            captures.append(result)
            if len(captures) == 2:
                await page._impl_obj.goto(
                    "https://www.pnas.org/second", None, "load", None
                )
        return result

    monkeypatch.setattr(page._impl_obj, "evaluate", navigating_evaluate)
    with mock.patch.object(
        page._impl_obj, "content", wraps=page._impl_obj.content
    ) as native:
        result = fetcher.fetch_browser_html(
            ["https://www.pnas.org/first"],
            publisher="pnas",
            config=BrowserRuntimeConfig(
                provider="pnas",
                doi="10.1000/test",
                artifact_dir=tmp_path,
                headless=True,
                user_agent=None,
            ),
            readiness=BrowserHtmlReadiness(wait_for_article_body=True),
        )
    assert len(captures) == 2
    assert native.call_count == 1
    assert result.final_url.endswith("/second") and result.title == "second"
    assert "<title>second</title>" in result.html


@pytest.mark.browser
@pytest.mark.parametrize("boundary", ["paywall", "challenge"])
def test_ready_snapshot_preserves_access_boundaries(
    browser_page,
    monkeypatch,
    tmp_path,
    boundary,
):
    context, page = browser_page
    doi = "10.1073/pnas.2406303121"
    url = f"https://www.pnas.org/doi/full/{doi}"
    html = '<!DOCTYPE html><meta name="citation_doi" content="' + doi + '">'
    html += (
        "<title>Just a moment...</title>"
        if boundary == "challenge"
        else "<title>Article</title>"
    )
    html += _article("pnas")
    html += (
        '<div class="paywall" aria-modal="true"><p>Purchase access to this article</p></div>'
        if boundary == "paywall"
        else "<p>Checking your browser before accessing the site.</p>"
    )
    context.route(
        "**/*", lambda route: route.fulfill(body=html, content_type="text/html")
    )
    monkeypatch.setattr(
        html_page, "open_browser_context", lambda *_a, **_k: (None, context)
    )
    monkeypatch.setattr(context, "new_page", lambda: page)
    with (
        mock.patch.object(
            html_page,
            "_prepare_provider_browser_page",
            wraps=html_page._prepare_provider_browser_page,
        ) as prepare,
        mock.patch.object(
            html_page,
            "_main_context_html_snapshot",
            wraps=html_page._main_context_html_snapshot,
        ) as capture,
        pytest.raises((ProviderFailure, BrowserRuntimeFailure)) as caught,
    ):
        fetcher.fetch_browser_html(
            [url],
            publisher="pnas",
            config=BrowserRuntimeConfig(
                provider="pnas",
                doi=doi,
                artifact_dir=tmp_path,
                headless=True,
                user_agent=None,
            ),
            readiness=BrowserHtmlReadiness(wait_for_article_body=True),
        )
    if boundary == "paywall":
        assert caught.value.code == "no_access"
        prepare.assert_not_called()
        assert capture.call_count == 1
    else:
        assert caught.value.kind == "cloudflare_challenge"
        assert capture.call_count == 2


@pytest.mark.browser
def test_snapshot_cancellation_after_evaluate_propagates(browser_page):
    _, page = browser_page
    page.set_content("<article>Body</article>")
    with RuntimeContext(env={}) as runtime:

        class CancellingPage:
            url = page.url

            def evaluate(self, script):
                result = page.evaluate(script)
                runtime.fence_commits()
                return result

        with pytest.raises(RequestCancelledError):
            html_page._main_context_html_snapshot(
                CancellingPage(), runtime_context=runtime
            )


@pytest.mark.browser
def test_article_summary_access_words_do_not_block_before_body_readiness(
    browser_page, monkeypatch, tmp_path
):
    from paper_fetch.providers.browser_runtime.types import BrowserHtmlFetchOptions
    from paper_fetch.quality.html_availability import assess_html_fulltext_availability

    context, page = browser_page
    doi = "10.1000/example"
    url = f"https://www.pnas.org/doi/full/{doi}?return=/doi/abs/{doi}"
    html = f'''<!DOCTYPE html><meta name="citation_doi" content="{doi}">
    <title>How readers get access to study data</title>
    <article><section class="abstract"><p>We studied how people check access.</p></section>
    <section id="bodymatter" property="articleBody"><h2>Results</h2>
    <p>Readers could get access to our data during the study. Each participant
    reported when they could first see the measurements.</p></section></article>'''
    context.route(
        "**/*", lambda route: route.fulfill(body=html, content_type="text/html")
    )
    monkeypatch.setattr(
        html_page, "open_browser_context", lambda *_a, **_k: (None, context)
    )
    monkeypatch.setattr(context, "new_page", lambda: page)
    result = fetcher.fetch_browser_html(
        [url],
        publisher="pnas",
        config=BrowserRuntimeConfig(
            provider="pnas",
            doi=doi,
            artifact_dir=tmp_path,
            headless=True,
            user_agent=None,
        ),
        readiness=BrowserHtmlReadiness(wait_for_article_body=True),
        options=BrowserHtmlFetchOptions(readiness_budget_seconds=0.05),
    )

    (candidate,) = result.diagnostics["browser_runtime_trace"]["candidates"]
    assert not candidate.get("dom_readiness_ready")
    assert result.final_url == url
    diagnostics = assess_html_fulltext_availability(
        "",
        {"doi": doi},
        provider="pnas",
        html_text=result.html,
        final_url=result.final_url,
    )
    assert diagnostics.accepted


pytestmark = pytest.mark.usefixtures("service_side_policies")

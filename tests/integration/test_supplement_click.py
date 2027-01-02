"""Real Chromium page-click contracts against local responses."""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import time
from html import escape
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.parse import quote, urlencode
from zipfile import ZipFile

import pytest

from paper_fetch.asset_budget import AssetBudget
from paper_fetch.extraction.html.assets import (
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    download_assets,
)
from paper_fetch.http import RequestCancelledError
from paper_fetch.provider_catalog import provider_names
from paper_fetch.providers._registry import browser_asset_policy
from paper_fetch.providers.browser_runtime import html_page
from paper_fetch.providers.browser_workflow.fetchers import (
    BrowserDocumentFetcherOptions,
)
from paper_fetch.providers.browser_workflow.fetchers.file import (
    _SharedBrowserFileDocumentFetcher,
)
from paper_fetch.runtime import RuntimeContext
from tests.support._paper_fetch_support import build_pdf_bytes
from tests.support.local_http import local_responses as local_responses
from tests.support.offline_chromium import prepared_browser
from tests.support.transport import configure_stream_transport

pytestmark = [pytest.mark.usefixtures("service_side_policies"), pytest.mark.browser]


@pytest.fixture(autouse=True)
def local_click_deadline(monkeypatch):
    from paper_fetch.providers.browser_workflow.fetchers import click

    # Parallel Chromium workers can take several seconds to render a local
    # article. Keep the short deadline specific to the timeout scenario.
    monkeypatch.setattr(click, "SUPPLEMENT_ATTEMPT_SECONDS", 20)


@pytest.fixture(scope="module")
def click_browser():
    with prepared_browser() as browser:
        yield browser


def click_fetcher(
    context,
    runtime,
    *,
    provider="science",
    article="https://example.test/article",
    mode="page_click",
):
    fetcher = _SharedBrowserFileDocumentFetcher(
        browser_context_seed_getter=lambda: {"browser_final_url": article},
        seed_urls_getter=lambda: [article],
        runtime_context=runtime,
        browser_options=BrowserDocumentFetcherOptions(
            runtime_config=SimpleNamespace(provider=provider),
            file_fetch_mode=mode,
        ),
    )
    fetcher._context = context
    fetcher._page = context.new_page()
    return fetcher


def article_html(links):
    return (
        '<section class="article-section__content"><h2>Results</h2><p>'
        + "Article body. " * 120
        + '</p><p>Second paragraph.</p></section><section class="article-section__supporting widget-ArticleDataSupplements">'
        + links
        + "</section>"
    )


@pytest.mark.parametrize(
    "provider",
    sorted(
        name
        for name in provider_names()
        if browser_asset_policy(name).click_supplements
    ),
)
def test_each_provider_downloads_existing_link_serially(
    click_browser, provider, tmp_path
):
    body = build_pdf_bytes(["Supplementary Material", "Local download contract"])
    requests = []
    with RuntimeContext(env={}) as runtime:
        context = click_browser.new_context()
        fetcher = click_fetcher(
            context, runtime, provider=provider, mode="direct_then_click"
        )

        def route(route):
            requests.append(route.request.url)
            if route.request.url.endswith("/article"):
                route.fulfill(
                    body=article_html(
                        '<a href="/first.pdf">SI 1</a><a href="/second.pdf">SI 2</a>'
                    ),
                    content_type="text/html",
                )
            else:
                route.fulfill(
                    body=body,
                    content_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="si.pdf"'},
                )

        context.route("https://example.test/**", route)
        fetcher._page.goto("https://example.test/article")
        unrelated = context.new_page()
        unrelated.goto("https://example.test/article")
        assets = [
            {
                "kind": "supplementary",
                "url": "https://example.test/" + name,
                "source_href": "/" + name,
            }
            for name in ("first.pdf", "second.pdf")
        ]
        transport = mock.Mock()
        configure_stream_transport(transport)
        result = download_assets(
            SUPPLEMENTARY_KIND,
            transport,
            article_id="10.5555/click",
            user_agent="test-agent",
            output_dir=tmp_path,
            assets=assets,
            asset_profile="all",
            options=AssetDownloadOptions(
                document_fetcher=fetcher,
                runtime_context=runtime,
                fetch_policy="browser_only",
                asset_download_concurrency=1,
            ),
        )
        assert not result["asset_failures"], result
        assert len(result["assets"]) == 2
        for asset in result["assets"]:
            saved = Path(asset["path"]).read_bytes()
            assert len(saved) == len(body)
            assert hashlib.sha256(saved).digest() == hashlib.sha256(body).digest()
            assert [attempt["stage"] for attempt in asset["recovery_attempts"]] == [
                "direct_url"
            ]
            assert asset["asset_route"]["capture_event"] == "download"
            assert asset["content_type"] == "application/pdf"
        assert len(context.pages) == 2
        assert unrelated.url.endswith("/article")
        assert fetcher._page.url.endswith("/article")
        assert requests.count("https://example.test/first.pdf") == 1
        assert requests.count("https://example.test/second.pdf") == 1
        transport.request.assert_not_called()
        context.close()


@pytest.mark.parametrize(
    "scenario",
    [
        "redirect",
        "inline",
        "popup",
        "popup_redirect",
        "popup_inline",
        "popup_challenge",
        "popup_noopener",
        "download_without_finished_event",
        "delayed_link",
        "pending_script",
        "redirecting_page",
        "challenge",
        "empty",
        "oversize",
        "timeout",
        "transfer_timeout",
        "cancel",
        "unrelated",
    ],
)
def test_click_response_and_failure_boundaries(
    click_browser, scenario, tmp_path, monkeypatch, local_responses
):
    from paper_fetch.providers.browser_workflow.fetchers import click

    body = build_pdf_bytes(["Supplementary Material", "Inline response contract"])
    base = "https://example.test"
    if scenario in {"redirect", "popup_redirect", "inline"}:

        def server_response(path, _headers):
            if path == "/article":
                return (
                    200,
                    {"Content-Type": "text/html"},
                    article_html(
                        '<a href="/si.pdf"'
                        + (' target="_blank"' if scenario == "popup_redirect" else "")
                        + ">Supplement</a>"
                    ).encode(),
                )
            if path == "/si.pdf" and scenario == "inline":
                return 200, {"Content-Type": "text/plain"}, body
            if path == "/si.pdf":
                return 302, {"Location": "/final.pdf"}, b""
            return (
                200,
                {
                    "Content-Type": "application/pdf",
                    "Content-Disposition": 'attachment; filename="si.pdf"',
                },
                body,
            )

        base = local_responses(server_response)
    target = base + "/si.pdf"
    with RuntimeContext(env={}) as runtime:
        if scenario == "oversize":
            runtime.asset_budget = AssetBudget(max_bytes_per_asset=64)
        context = click_browser.new_context()
        fetcher = click_fetcher(context, runtime, article=base + "/article")
        if scenario == "download_without_finished_event":
            # Firefox's download manager can complete a file without a terminal
            # event for the intercepted page navigation. Keep real file bytes
            # and download events, suppressing only those network listeners.
            original_on = context.on

            def on(event, callback):
                if event not in {"requestfinished", "requestfailed"}:
                    original_on(event, callback)

            monkeypatch.setattr(context, "on", on)
        if scenario == "timeout":
            monkeypatch.setattr(click, "SUPPLEMENT_ATTEMPT_SECONDS", 0.8)
        transfer_cancelled = threading.Event()
        if scenario == "transfer_timeout":

            async def stalled_save_as(_path):
                try:
                    await asyncio.sleep(5)
                finally:
                    transfer_cancelled.set()

            def stall_download(download):
                monkeypatch.setattr(download._impl_obj, "save_as", stalled_save_as)

            fetcher._page.on("download", stall_download)

        def route(route):
            url = route.request.url
            if url.endswith("/article"):
                link = (
                    '<a href="/si.pdf"'
                    + (' target="_blank"' if scenario.startswith("popup") else "")
                    + (' rel="noopener"' if scenario == "popup_noopener" else "")
                    + ">Supplement</a>"
                )
                if scenario in {"timeout", "cancel"}:
                    link = '<a href="/si.pdf" onclick="event.preventDefault()">Supplement</a>'
                if scenario == "delayed_link":
                    link = """<script>setTimeout(() => {
                        const link = document.createElement('a');
                        link.href = '/si.pdf'; link.textContent = 'Supplement';
                        document.body.appendChild(link);
                    }, 250);</script>"""
                if scenario == "pending_script":
                    link += '<script src="/pending.js"></script>'
                if scenario == "redirecting_page":
                    link = "<script>location.replace('/ready');</script>"
                if scenario == "unrelated":
                    link = '<a href="/si.pdf" onclick="event.preventDefault(); fetch(\'/other.pdf\')">Supplement</a>'
                    monkeypatch.setattr(click, "SUPPLEMENT_ATTEMPT_SECONDS", 0.8)
                route.fulfill(body=article_html(link), content_type="text/html")
            elif url.endswith("/ready"):
                route.fulfill(
                    body=article_html('<a href="/si.pdf">Supplement</a>'),
                    content_type="text/html",
                )
            elif url.endswith("/pending.js"):
                # Leave a parser-blocking script pending after the target link.
                # Its load must not prevent a click on the existing attachment.
                return
            elif scenario == "redirect" and url == target:
                route.fulfill(status=302, headers={"Location": "/final.pdf"})
            elif scenario in {"challenge", "popup_challenge"}:
                route.fulfill(
                    status=403,
                    body="<title>Just a moment...</title>",
                    content_type="text/html",
                )
            else:
                route.fulfill(
                    body=b"" if scenario == "empty" else body,
                    content_type="application/pdf",
                    headers={}
                    if scenario == "popup_inline"
                    else {"Content-Disposition": 'attachment; filename="si.pdf"'},
                )

        if base == "https://example.test":
            context.route("https://example.test/**", route)
        if scenario == "cancel":
            original = fetcher._page.wait_for_timeout

            def cancel(milliseconds):
                runtime.fence_commits()
                original(milliseconds)

            monkeypatch.setattr(fetcher._page, "wait_for_timeout", cancel)
        if scenario == "transfer_timeout":
            fetcher._page.goto(base + "/article")
            monkeypatch.setattr(click, "SUPPLEMENT_ATTEMPT_SECONDS", 1.2)
        asset = {"kind": "supplementary", "url": target}
        if scenario == "cancel":
            with pytest.raises(RequestCancelledError):
                fetcher(target, asset)
        else:
            result = download_assets(
                SUPPLEMENTARY_KIND,
                mock.Mock(),
                article_id="10.5555/click",
                user_agent="test-agent",
                output_dir=tmp_path,
                assets=[asset],
                asset_profile="all",
                options=AssetDownloadOptions(
                    document_fetcher=fetcher,
                    runtime_context=runtime,
                    fetch_policy="browser_only",
                    asset_budget=runtime.asset_budget,
                    asset_download_concurrency=1,
                ),
            )
            if scenario in {
                "redirect",
                "inline",
                "popup",
                "popup_redirect",
                "popup_inline",
                "popup_noopener",
                "download_without_finished_event",
                "delayed_link",
                "pending_script",
                "redirecting_page",
            }:
                assert not result["asset_failures"], result
                saved = result["assets"][0]
                assert Path(saved["path"]).read_bytes() == body
                if scenario == "inline":
                    assert saved["asset_route"]["capture_event"] == "inline_response"
                    assert saved["asset_route"]["bytes_transport"] == "browser_request"
                elif scenario == "popup_inline":
                    assert saved["asset_route"]["capture_event"] in {
                        "inline_response",
                        "download",
                    }
                else:
                    assert saved["asset_route"]["capture_event"] == ("download")
                if scenario in {"redirect", "popup_redirect"}:
                    assert saved["asset_route"]["final_url"].endswith("/final.pdf")
                if scenario == "redirecting_page":
                    assert saved["asset_route"]["click_page_url"].endswith("/ready")
            else:
                assert not result["assets"]
                assert result["asset_failures"]
                if scenario == "popup_challenge":
                    assert (
                        result["asset_failures"][0]["reason"] == "cloudflare_challenge"
                    )
                    assert result["asset_failures"][0]["status"] == 403
                if scenario == "transfer_timeout":
                    failure = result["asset_failures"][0]
                    assert failure["reason"] == "supplement_click_download_timeout"
                    assert failure["click_timed_out"]
                    assert failure["click_timings_seconds"]["read_bytes"] < 2
                    assert transfer_cancelled.is_set()
                assert not list(tmp_path.rglob("*.pdf"))
        if scenario == "cancel":
            # A blocked control can be interrupted by closing its owning page.
            assert set(context.pages) <= {fetcher._page}
        else:
            assert context.pages == [fetcher._page]
        # No listeners survive a call, including failure/cancellation paths.
        assert not context._impl_obj.listeners("response")
        assert not context._impl_obj.listeners("requestfinished")
        assert not context._impl_obj.listeners("requestfailed")
        context.close()


def workbook_bytes():
    package = "http://schemas.openxmlformats.org/package/2006"
    office_rels = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    spreadsheet = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    spreadsheet_type = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            f'''<Types xmlns="{package}/content-types">
                <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
                <Override PartName="/xl/workbook.xml" ContentType="{spreadsheet_type}.sheet.main+xml"/>
                <Override PartName="/xl/worksheets/sheet1.xml" ContentType="{spreadsheet_type}.worksheet+xml"/>
            </Types>''',
        )
        archive.writestr(
            "_rels/.rels",
            f'''<Relationships xmlns="{package}/relationships">
                <Relationship Id="rId1" Type="{office_rels}/officeDocument" Target="xl/workbook.xml"/>
            </Relationships>''',
        )
        archive.writestr(
            "xl/workbook.xml",
            f'''<workbook xmlns="{spreadsheet}" xmlns:r="{office_rels}">
                <sheets><sheet name="Data" sheetId="1" r:id="rId1"/></sheets>
            </workbook>''',
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            f'''<Relationships xmlns="{package}/relationships">
                <Relationship Id="rId1" Type="{office_rels}/worksheet" Target="worksheets/sheet1.xml"/>
            </Relationships>''',
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            f'''<worksheet xmlns="{spreadsheet}">
                <sheetData><row r="1"><c r="A1"><v>1</v></c></row></sheetData>
            </worksheet>''',
        )
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("provider", "case"),
    [
        ("science", "matching"),
        ("pnas", "matching"),
        ("science", "wrong_doi"),
        ("science", "wrong_filename_case"),
        ("science", "duplicate_doi"),
        ("science", "duplicate_file"),
        ("science", "different_origin"),
    ],
)
def test_atypon_download_without_network_chain(
    click_browser, local_responses, monkeypatch, tmp_path, provider, case
):
    from paper_fetch.providers.browser_workflow.fetchers import click

    if provider == "pnas":
        doi, filename = "10.1073/pnas.test", "pnas.test_S1.xlsx"
        content_type = (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        body = workbook_bytes()
    else:
        doi, filename = "10.1126/science.test", "science.test_S1.pdf"
        content_type = "application/pdf"
        body = build_pdf_bytes(["Supplementary Material"])

    href = f"/doi/suppl/{doi}/suppl_file/{filename.replace('_', '%5F')}"
    query = [("doi", doi.upper()), ("file", filename)]
    if case == "wrong_doi":
        query[0] = ("doi", doi + "-other")
    elif case == "wrong_filename_case":
        query[1] = ("file", filename.lower())
    elif case == "duplicate_doi":
        query.append(("doi", doi.upper()))
    elif case == "duplicate_file":
        query.append(("file", ""))
    endpoint = "/action/downloadSupplement?" + urlencode(query, quote_via=quote)
    received = []

    def serve(path, _headers):
        if path == "/favicon.ico":
            return 204, {}, b""
        received.append(path)
        if path == "/article":
            link = f'<a href="{href}" download="browser-suggested">Supplement</a>'
            return 200, {"Content-Type": "text/html"}, article_html(link).encode()
        if path == href:
            return 302, {"Location": redirect_url}, b""
        return (
            200,
            {
                "Content-Type": content_type,
                "Content-Disposition": 'attachment; filename="server-suggested"',
            },
            body,
        )

    base = local_responses(serve)
    final_url = (
        local_responses(serve) if case == "different_origin" else base
    ) + endpoint
    redirect_url = final_url if case == "different_origin" else endpoint
    article, target = base + "/article", base + href
    asset = {"kind": "supplementary", "url": target, "source_href": href}
    if provider == "pnas":
        asset["filename_hint"] = filename

    with RuntimeContext(env={}) as runtime:
        context = click_browser.new_context(accept_downloads=True)
        try:
            fetcher = click_fetcher(
                context, runtime, provider=provider, article=article
            )
            fetcher._page.goto(article)
            network_urls = []
            download_urls = []
            context.on("request", lambda request: network_urls.append(request.url))
            context.on("response", lambda response: network_urls.append(response.url))
            fetcher._page.on(
                "download", lambda download: download_urls.append(download.url)
            )
            if case != "matching":
                monkeypatch.setattr(click, "SUPPLEMENT_ATTEMPT_SECONDS", 3)

            result = download_assets(
                SUPPLEMENTARY_KIND,
                mock.Mock(),
                article_id=doi,
                user_agent="test-agent",
                output_dir=tmp_path,
                assets=[asset],
                asset_profile="all",
                options=AssetDownloadOptions(
                    document_fetcher=fetcher,
                    runtime_context=runtime,
                    fetch_policy="browser_only",
                    asset_download_concurrency=1,
                ),
            )

            assert received == ["/article", href, endpoint]
            assert download_urls == [final_url]
            assert target not in network_urls
            # Chromium can expose the cross-origin request without the chain's root.
            if case != "different_origin":
                assert final_url not in network_urls
            if case == "matching":
                assert not result["asset_failures"], result
                (saved,) = result["assets"]
                path = Path(saved["path"])
                assert path.name == filename
                assert path.read_bytes() == body
                assert saved["download_url"] == target
                assert saved["source_url"] == final_url
                assert saved["asset_route"]["original_href"] == href
                assert saved["asset_route"]["capture_event"] == "download"
            else:
                assert not result["assets"], result
                (failure,) = result["asset_failures"]
                assert failure["reason"] == "supplement_click_download_timeout"
                assert not any(path.is_file() for path in tmp_path.rglob("*"))
        finally:
            context.close()


def test_iop_switches_directories_only_when_source_changes(
    click_browser, local_responses
):
    body = b"PK\x03\x04directory-supplement"
    requests = []

    def response(path, _headers):
        requests.append(path)
        if path in {"/data", "/data2"}:
            return (
                200,
                {"Content-Type": "text/html"},
                b'<a id="SM0001" href="/raw.zip">Supplement</a>',
            )
        if path == "/raw.zip":
            return 302, {"Location": "/cdn.zip"}, b""
        if path == "/cdn.zip":
            return (
                200,
                {
                    "Content-Type": "application/zip",
                    "Content-Disposition": 'attachment; filename="si.zip"',
                },
                body,
            )
        return 200, {"Content-Type": "text/html"}, article_html("").encode()

    base = local_responses(response)
    with RuntimeContext(env={}) as runtime:
        context = click_browser.new_context()
        fetcher = click_fetcher(
            context, runtime, provider="iop", article=base + "/article"
        )
        for source, reused in (("/data", False), ("/data", True), ("/data2", False)):
            result = fetcher(
                base + "/cdn.zip",
                {
                    "source_page_url": base + source,
                    "source_href": "/raw.zip",
                    "source_ref": "SM0001",
                },
            )
            assert result is not None, fetcher.failure_for(base + "/cdn.zip")
            assert result["body"] == body
            assert result.route_diagnostics["original_href"] == "/raw.zip"
            assert result.route_diagnostics["source_page_reused"] is reused
            assert fetcher._page.url == base + source
        assert requests.count("/data") == requests.count("/data2") == 1
        assert "/article" not in requests
        context.close()


@pytest.mark.parametrize("cancel", [False, True])
def test_article_page_handoff_and_direct_worker_overlap(
    click_browser, local_responses, monkeypatch, tmp_path, cancel
):
    from paper_fetch.providers.browser_runtime import html_fetcher
    from paper_fetch.providers.browser_runtime.types import (
        BrowserHtmlFetchOptions,
        BrowserHtmlReadiness,
        BrowserRuntimeConfig,
    )
    from paper_fetch.providers.browser_workflow.asset_download import (
        BrowserAssetDownloadPlan,
        BrowserAssetRecoveryContext,
        run_browser_asset_download_attempt,
    )
    from paper_fetch.providers.browser_workflow.fetchers.context import (
        runtime_article_page_session,
    )
    from tests.support._browser_workflow_deps import browser_workflow_deps

    owner = threading.get_ident()
    body_started = threading.Event()
    file_clicked = threading.Event()
    cancelled = threading.Event()
    navigations = []
    pdf = build_pdf_bytes(["Supplementary material"])
    png = (
        Path(__file__).parents[1]
        / "fixtures/golden_criteria"
        / "10.1371_journal.pone.0015338/body_assets/pone.0015338.g002.png"
    ).read_bytes()
    browser_context = click_browser.new_context()
    monkeypatch.setattr(
        html_page, "open_browser_context", lambda *a, **kw: (None, browser_context)
    )

    def respond(path, _headers):
        if path == "/article":
            navigations.append(path)
            return (
                200,
                {"Content-Type": "text/html"},
                article_html(
                    '<img src="/initial.png"><a href="/supplement.pdf">SI</a>'
                ).encode(),
            )
        if path == "/supplement.pdf":
            assert body_started.wait(3)
            file_clicked.set()
            if cancel:
                cancelled.set()
            return (
                200,
                {
                    "Content-Type": "application/pdf",
                    "Content-Disposition": 'attachment; filename="si.pdf"',
                },
                pdf,
            )
        return 200, {"Content-Type": "image/png"}, png

    base = local_responses(respond)
    article_url = base + "/article"
    file_url = base + "/supplement.pdf"
    body_url = base + "/original.png"
    transport = configure_stream_transport(mock.Mock())

    def request(_method, url, **_kwargs):
        assert threading.get_ident() != owner
        assert url == body_url
        body_started.set()
        assert file_clicked.wait(5)
        return {
            "status_code": 200,
            "body": png,
            "headers": {"content-type": "image/png"},
        }

    transport.request.side_effect = request
    config = BrowserRuntimeConfig("acs", "10.5555/handoff", tmp_path, True, None)
    budget = AssetBudget(max_concurrency=2)
    with RuntimeContext(
        env={}, asset_budget=budget, cancel_check=cancelled.is_set
    ) as runtime:
        fetched = html_fetcher.fetch_browser_html(
            [article_url],
            publisher="acs",
            config=config,
            runtime_context=runtime,
            wait_seconds=0,
            readiness=BrowserHtmlReadiness(wait_for_article_body=False),
            options=BrowserHtmlFetchOptions(
                retain_article_page=True,
                blocked_resource_types=("image",),
                supplementary_index=True,
            ),
        )
        session = runtime_article_page_session(runtime, "acs")
        assert session is not None and not session.accepted_at(article_url)
        session.confirm_article(fetched.final_url)
        assert session.accepted_at(article_url)
        assert (
            fetched.diagnostics["browser_runtime_trace"]["blocked_request_count"] == 0
        )
        with session.page.expect_response("**/after.png") as response:
            session.page.evaluate(
                "() => { const image = new Image(); image.src = '/after.png'; }"
            )
        assert response.value.ok

        fetcher = click_fetcher(
            browser_context, runtime, provider="acs", article=article_url
        )
        from paper_fetch.providers.browser_workflow.fetchers import file

        original_click = file.capture_browser_attachment

        def caller_thread_click(*args, **kwargs):
            assert threading.get_ident() == owner
            return original_click(*args, **kwargs)

        monkeypatch.setattr(file, "capture_browser_attachment", caller_thread_click)
        plan = BrowserAssetDownloadPlan(
            article_id=config.doi,
            output_dir=tmp_path,
            asset_profile="all",
            body_assets=[{"kind": "figure", "url": body_url, "original_url": body_url}],
            supplementary_assets=[
                {
                    "kind": "supplementary",
                    "url": file_url,
                    "source_href": "/supplement.pdf",
                }
            ],
        )
        recovery = BrowserAssetRecoveryContext(
            runtime=config,
            transport=transport,
            concurrency=2,
            provider="acs",
            user_agent="test-agent",
            browser_context_seed={},
            active_seed_urls=[article_url],
            runtime_context=runtime,
        )

        def download():
            return run_browser_asset_download_attempt(
                plan,
                recovery,
                deps=browser_workflow_deps(
                    file_fetcher_factory=mock.Mock(return_value=fetcher)
                ),
            )

        if cancel:
            with pytest.raises(RequestCancelledError):
                download()
        else:
            result = download()
            assert not result["asset_failures"], result
            assert Path(result["assets"][0]["path"]).read_bytes() == png
            supplement = result["assets"][1]
            assert Path(supplement["path"]).read_bytes() == pdf
            assert supplement["asset_route"]["article_page_reused"] is True
            assert (
                supplement["asset_route"]["click_timings_seconds"]["navigation"] < 0.1
            )
        assert navigations == ["/article"]
        assert budget.snapshot()["reserved_files"] == 0
        assert fetcher._page is None
        owned_page = session.page
    assert owned_page.is_closed()
    browser_context.close()


@pytest.mark.parametrize("delayed", [False, True])
@pytest.mark.parametrize("tab_label", ["Multimedia", "Supplemental Items"])
@pytest.mark.parametrize("filename_label", [False, True])
def test_ieee_multimedia_tab_clicks_existing_filename_button(
    click_browser, delayed, tab_label, filename_label
):
    with RuntimeContext(env={}) as runtime:
        context = click_browser.new_context()
        fetcher = click_fetcher(context, runtime, provider="ieee")
        body = b"PK\x03\x04ieee-attachment"
        media = """<button role="tab" onclick="document.getElementById('multimedia').hidden=false">Multimedia</button>
            <div id="multimedia" hidden><button onclick="window.location='/si.zip'">si.zip</button></div>"""
        media = media.replace(">Multimedia<", ">" + tab_label + "<")
        if filename_label:
            media = (
                media.replace("id='multimedia'", "id='media'")
                .replace('id="multimedia"', 'id="media"')
                .replace("getElementById('multimedia')", "getElementById('media')")
            )
            media = media.replace(
                "<button onclick=\"window.location='/si.zip'\">si.zip</button>",
                "<span onclick=\"window.location='/si.zip'\">si.zip</span>",
            )
            media += "<xpl-document-media hidden><button>si.zip</button></xpl-document-media>"
        if delayed:
            media = (
                '<div id="media-holder"></div><script>setTimeout(() => {'
                "document.getElementById('media-holder').innerHTML = "
                + json.dumps(media)
                + ";}, 250);</script>"
            )
        html = article_html(media)

        def route(route):
            if route.request.url.endswith("/article"):
                route.fulfill(body=html, content_type="text/html")
            else:
                route.fulfill(
                    body=body,
                    content_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="si.zip"'},
                )

        context.route("https://example.test/**", route)
        result = fetcher("https://example.test/si.zip", {"filename_hint": "si.zip"})
        assert result is not None, fetcher.failure_for("https://example.test/si.zip")
        assert result["body"] == body
        assert result.route_diagnostics["attachment_label"] == "si.zip"
        assert not context._impl_obj.listeners("response")
        context.close()


def test_ieee_doi_bound_file_icon_clicks_existing_tracking_link(click_browser):
    with RuntimeContext(env={}) as runtime:
        context = click_browser.new_context()
        fetcher = click_fetcher(context, runtime, provider="ieee")
        doi = "10.1109/EXAMPLE/mm1"
        body = b"%PDF-1.7\nieee-attachment"
        html = article_html(
            '<div id="media"><div class="media-item">'
            f'<a class="multimedia-doi">{doi}</a>'
            '<a class="stats-Multimedia_pdf_1" '
            'href="/si.pdf?tag=1" onclick="event.preventDefault(); '
            "fetch('/si.pdf?tag=2'); setTimeout(() => {"
            "window.location='/si.pdf?tag=1';}, 200)\">"
            "<span>PDF</span></a></div>"
            '<div class="media-item"><a class="multimedia-doi">'
            '10.1109/other/mm2</a><a class="stats-Multimedia_pdf_1" '
            'href="/other.pdf">Other PDF</a></div></div>'
        )

        def route(route):
            if route.request.url.endswith("/article"):
                route.fulfill(body=html, content_type="text/html")
            elif route.request.url.endswith("?tag=2"):
                route.fulfill(
                    body=b"%PDF-1.7\nunrelated", content_type="application/pdf"
                )
            else:
                assert route.request.url == "https://example.test/si.pdf?tag=1"
                route.fulfill(
                    body=body,
                    content_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="si.pdf"'},
                )

        context.route("https://example.test/**", route)
        result = fetcher(
            "https://example.test/si.pdf",
            {"filename_hint": "si.pdf", "doi": doi.lower()},
        )
        assert result is not None, fetcher.failure_for("https://example.test/si.pdf")
        assert result["body"] == body
        assert result["url"] == "https://example.test/si.pdf?tag=1"
        context.close()


@pytest.mark.parametrize("duplicate", [False, True])
def test_mdpi_existing_modal_link_maps_to_normalized_asset(
    click_browser, local_responses, duplicate
):
    body = b"PK\x03\x04mdpi-attachment"
    links = '<a href="/raw.zip">Supplementary ZIP</a>'
    if duplicate:
        links = '<div style="display:none">' + links + "</div>" + links
    canonical = (
        '<a href="/cdn.zip" target="_blank" rel="noopener">Normalized DOI link</a>'
        if duplicate
        else ""
    )
    html = article_html(
        """<button data-reveal-id="supplementaryModal" onclick="document.getElementById('supplementaryModal').hidden=false">Download Supplementary Material</button>
        """
        + canonical
        + """<div id="supplementaryModal" hidden>"""
        + links
        + "</div>"
    )

    def responder(path, _headers):
        if path == "/article":
            return 200, {"Content-Type": "text/html"}, html.encode()
        if path == "/raw.zip":
            return 302, {"Location": "/cdn.zip"}, b""
        return (
            200,
            {
                "Content-Type": "application/zip",
                "Content-Disposition": 'attachment; filename="si.zip"',
            },
            body,
        )

    base = local_responses(responder)
    with RuntimeContext(env={}) as runtime:
        context = click_browser.new_context()
        fetcher = click_fetcher(
            context, runtime, provider="mdpi", article=base + "/article"
        )
        result = fetcher(base + "/cdn.zip", {"source_href": "/raw.zip"})
        assert result is not None, fetcher.failure_for(base + "/cdn.zip")
        assert result["body"] == body
        assert result.route_diagnostics["click_target_url"] == base + (
            "/cdn.zip" if duplicate else "/raw.zip"
        )
        assert fetcher._page.url == base + "/article"
        context.close()


def test_cambridge_opens_materials_tab_for_original_download(click_browser):
    with RuntimeContext(env={}) as runtime:
        context = click_browser.new_context()
        fetcher = click_fetcher(context, runtime, provider="cambridge")
        body = b"PK\x03\x04cambridge-attachment"
        url = "https://static.example.test/si.zip"
        html = article_html(f"""
            <a href="{url}" onclick="return false">Unrelated link</a>
            <a role="tab" aria-controls="supplementary-materials-tab" href="#supplementary-materials-tab"
               onclick="document.getElementById('supplementary-materials-tab').hidden=false">Materials</a>
            <div id="supplementary-materials-tab" hidden><a href="{url}" download>File</a></div>
        """)

        def route(route):
            if route.request.url.endswith("/article"):
                route.fulfill(body=html, content_type="text/html")
            else:
                route.fulfill(
                    body=body,
                    content_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="si.zip"'},
                )

        context.route("https://example.test/article", route)
        context.route(url, route)
        result = fetcher(url, {"source_href": url})
        assert result is not None, fetcher.failure_for(url)
        assert result["body"] == body
        context.close()


@pytest.mark.parametrize("dropdown", [False, True, "redraw"])
def test_annualreviews_opens_existing_supplementary_tab(click_browser, dropdown):
    with RuntimeContext(env={}) as runtime:
        context = click_browser.new_context()
        fetcher = click_fetcher(context, runtime, provider="annualreviews")
        body = b"PK\x03\x04annualreviews-attachment"
        tab = """<a role="button" href="#supplementary_data" onclick="document.getElementById('supplementary_data').hidden=false">Supplemental Material</a>"""
        if dropdown:
            opening = "document.getElementById('menu').hidden=false"
            if dropdown == "redraw":
                opening = "document.getElementById('clone').innerHTML = " + json.dumps(
                    tab
                )
            tab = (
                '<li class="dropdown"><a href="#" data-toggle="dropdown" onclick="'
                + escape(opening, quote=True)
                + '">Info</a><ul id="menu" hidden><li>'
                + tab
                + '</li></ul></li><div id="clone"></div>'
            )
        html = article_html(
            tab
            + """<div id="supplementary_data" hidden><a href="/si.zip">Supplement</a></div>"""
        )

        def route(route):
            if route.request.url.endswith("/article"):
                route.fulfill(body=html, content_type="text/html")
            else:
                route.fulfill(
                    body=body,
                    content_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="si.zip"'},
                )

        context.route("https://example.test/**", route)
        result = fetcher("https://example.test/si.zip", {})
        assert result is not None, fetcher.failure_for("https://example.test/si.zip")
        assert result["body"] == body
        context.close()


@pytest.mark.parametrize(
    "case",
    [
        "redirect",
        "popup_redirect",
        "tracking",
        "wrong_query",
        "other_page",
        "miss",
        "media_tab",
    ],
)
def test_platform_attachment_control(click_browser, local_responses, monkeypatch, case):
    from paper_fetch.providers.browser_workflow.fetchers import click

    received = []
    provider = {
        "tracking": "aip",
        "wrong_query": "aip",
        "miss": "rsc",
        "media_tab": "ieee",
    }.get(case, "science")
    href = "/file/si.pdf?id=1"
    good = b"%PDF-1.7\nexpected attachment"
    wrong = b"%PDF-1.7\nunrelated file"

    def serve(path, _headers):
        received.append(path)
        if path == "/other":
            return (
                200,
                {"Content-Type": "text/html"},
                (b"<script>onstorage=()=>location.href='/file/si.pdf?id=1'</script>"),
            )
        if path == "/article":
            if case == "media_tab":
                panel = f"""<button role="tab" style="pointer-events:none"
                    onclick="document.getElementById('media').hidden=false">Media</button>
                    <div id="media" hidden><button onclick="location.href='{href}'">si.pdf</button></div>"""
                return 200, {"Content-Type": "text/html"}, article_html(panel).encode()
            action = {
                "tracking": "this.href += '&_gl=abc'",
                "wrong_query": "this.href = '/file/si.pdf?id=2&_gl=abc'",
                "other_page": "event.preventDefault();localStorage.trigger='1';location.href='/other/si.pdf'",
            }.get(case, "")
            style = "pointer-events:none" if case == "miss" else ""
            target = 'target="_blank"' if case == "popup_redirect" else ""
            link = f'<a href="{href}" {target} style="{style}" onclick="{action}">Supplementary PDF</a>'
            return 200, {"Content-Type": "text/html"}, article_html(link).encode()
        if case in {"redirect", "popup_redirect"} and path == href:
            return 302, {"Location": "../final/si.pdf"}, b""
        return (
            200,
            {
                "Content-Type": "application/pdf",
                "Content-Disposition": 'attachment; filename="si.pdf"',
            },
            (wrong if case in {"other_page", "wrong_query"} else good),
        )

    base = local_responses(serve)
    with RuntimeContext(env={}) as runtime:
        context = click_browser.new_context(accept_downloads=True)
        try:
            other = context.new_page()
            other.goto(base + "/other")
            fetcher = click_fetcher(
                context, runtime, provider=provider, article=base + "/article"
            )
            if case in {"wrong_query", "other_page"}:
                monkeypatch.setattr(click, "SUPPLEMENT_ATTEMPT_SECONDS", 5)
            if case in {"redirect", "popup_redirect"}:
                # Model the missing edge while retaining the actual browser's
                # requests, redirect headers, response body and download event.
                request_type = type(other.goto(base + "/other").request)
                monkeypatch.setattr(
                    request_type, "redirected_from", property(lambda self: None)
                )
            result = fetcher(base + href, {"source_href": href})
            if case in {"wrong_query", "other_page"}:
                assert not result
                if case == "other_page":
                    assert href in received and "/other/si.pdf" in received
                else:
                    assert "/file/si.pdf?id=2&_gl=abc" in received
            else:
                assert result is not None, fetcher.failure_for(base + href)
                assert result["body"] == good
                assert result.route_diagnostics["capture_event"] == "download"
        finally:
            context.close()


@pytest.mark.parametrize("provider", ["pnas", "science"])
def test_readiness_deadline_bounds_a_stalled_renderer(
    click_browser, monkeypatch, provider
):
    from paper_fetch.providers.browser_workflow.fetchers.readiness import (
        wait_for_atypon_body_dom_ready,
    )

    context = click_browser.new_context()
    page = context.new_page()
    cancelled = threading.Event()

    async def stalled_evaluation(_script, _args):
        try:
            await asyncio.sleep(5)
        finally:
            cancelled.set()

    monkeypatch.setattr(page._impl_obj, "evaluate", stalled_evaluation)
    result = wait_for_atypon_body_dom_ready(page, provider, timeout_seconds=0.35)
    assert result.attempted and not result.ready
    assert 300 <= result.elapsed_ms < 2000
    # Process the async cancellation before inspecting it.
    page.wait_for_timeout(1)
    assert cancelled.is_set()
    context.close()


@pytest.mark.parametrize(
    "scenario",
    ["direct", "fallback", "hanging_navigation", "both_fail", "control_only"],
)
def test_direct_attachment_archives_once(
    click_browser, tmp_path, local_responses, monkeypatch, scenario
):
    target_requests = []
    body = (
        build_pdf_bytes(["Supplementary Material", "Direct navigation"]) + b" " * 16384
    )

    def serve(path, _headers):
        if path == "/article":
            control = '<a href="/si.pdf">Download</a>'
            if scenario == "control_only":
                control = (
                    """<button onclick="location.assign('/si.pdf')">si.pdf</button>"""
                )
            return 200, {"Content-Type": "text/html"}, article_html(control).encode()
        if path != "/si.pdf":
            return 404, {}, b""
        target_requests.append(path)
        if scenario == "both_fail" or (
            scenario == "fallback" and len(target_requests) == 1
        ):
            return 200, {"Content-Type": "text/html"}, b"<html>File unavailable</html>"
        return (
            200,
            {
                "Content-Type": "application/pdf",
                "Content-Disposition": 'attachment; filename="si.pdf"',
            },
            body,
        )

    base = local_responses(serve)
    with RuntimeContext(env={"PAPER_FETCH_BROWSER_TIMEOUT_MS": "1"}) as runtime:
        runtime.start_browser_budget(0)
        runtime.initialize_deadline(0)
        context = click_browser.new_context(accept_downloads=True)
        try:
            fetcher = click_fetcher(
                context, runtime, article=base + "/article", mode="direct_then_click"
            )
            fetcher._page.goto(base + "/article")
            if scenario == "hanging_navigation":
                new_page = context.new_page

                def pending_page():
                    page = new_page()
                    goto = page._impl_obj.goto

                    async def pending(*args, **kwargs):
                        try:
                            await goto(*args, **kwargs)
                        except Exception as exc:
                            assert "Download" in str(exc) or "ERR_ABORTED" in str(exc)
                        await asyncio.Future()

                    monkeypatch.setattr(page._impl_obj, "goto", pending)
                    return page

                monkeypatch.setattr(context, "new_page", pending_page)
            asset = {
                "kind": "supplementary",
                "filename_hint": "si.pdf",
                "source_page_url": base + "/article",
            }
            if scenario != "control_only":
                asset.update(url=base + "/si.pdf", source_href="/si.pdf")
            result = download_assets(
                SUPPLEMENTARY_KIND,
                mock.Mock(),
                article_id="10.5555/attachment",
                assets=[asset],
                output_dir=tmp_path,
                user_agent="test",
                options=AssetDownloadOptions(
                    document_fetcher=fetcher,
                    runtime_context=runtime,
                    fetch_policy="browser_only",
                ),
            )
            if scenario == "both_fail":
                assert not result["assets"]
                (row,) = result["asset_failures"]
            else:
                assert not result["asset_failures"], result
                (row,) = result["assets"]
                assert Path(row["path"]).read_bytes() == body
            stages = [r["stage"] for r in row["recovery_attempts"]]
            expected = (
                ["page_click"]
                if scenario == "control_only"
                else ["direct_url", "page_click"]
                if scenario in {"both_fail", "fallback"}
                else ["direct_url"]
            )
            assert stages == expected, json.dumps(row["recovery_attempts"])
            if scenario in {"both_fail", "fallback"}:
                assert row["recovery_attempts"][0]["remaining_direct_budget_ms"] > 0
            assert len(target_requests) == len(expected)
            assert not list(tmp_path.rglob("*.part"))
            assert context.pages == [fetcher._page]
        finally:
            context.close()


@pytest.mark.parametrize("outcome", ["reload", "inline", "timeout", "cancelled"])
def test_direct_waits_for_target_after_intermediate_page(
    click_browser, tmp_path, local_responses, monkeypatch, outcome
):
    from paper_fetch.providers.browser_runtime import navigation
    from paper_fetch.providers.browser_workflow.fetchers import click, file

    elapsed = 0.0
    clock = SimpleNamespace(monotonic=lambda: time.monotonic() + elapsed)
    monkeypatch.setattr(navigation, "time", clock)
    monkeypatch.setattr(click, "time", clock)
    monkeypatch.setattr(file, "time", clock)
    monkeypatch.setattr(click, "SUPPLEMENT_ATTEMPT_SECONDS", 300)
    calls = []
    pdf = build_pdf_bytes(["Final response"])
    cancelled = threading.Event()

    def serve(path, _headers):
        calls.append(path)
        if path == "/article":
            control = '<a href="/original" onclick="localStorage.clicked=1">PDF</a>'
            return 200, {"Content-Type": "text/html"}, article_html(control).encode()
        if path == "/original":
            return 302, {"Location": "/file?id=1"}, b""
        if path == "/file?id=1" and calls.count(path) == 1:
            # The unrelated PDF finishes before the next target navigation.
            script = "fetch('/file?id=2').then(r=>r.arrayBuffer())"
            if outcome in {"inline", "reload"}:
                script += ".then(()=>setTimeout(()=>location.reload(),150))"
            title = (
                "Redirecting"
                if outcome == "inline"
                else "Checking your browser - Access denied"
            )
            return (
                200 if outcome == "inline" else 403,
                {"Content-Type": "text/html", "Cache-Control": "no-store"},
                f"<title>{title}</title><script>{script}</script>".encode(),
            )
        if path == "/file?id=2":
            return 200, {"Content-Type": "application/pdf"}, b"%PDF-unrelated"
        if path == "/file?id=1":
            headers = {"Content-Type": "application/pdf"}
            if outcome != "inline":
                headers["Content-Disposition"] = 'attachment; filename="si.pdf"'
            return 200, headers, pdf
        return 404, {}, b""

    base = local_responses(serve)
    with RuntimeContext(env={}, cancel_check=cancelled.is_set) as runtime:
        context = click_browser.new_context(accept_downloads=True)
        try:
            fetcher = click_fetcher(
                context, runtime, article=base + "/article", mode="direct_then_click"
            )
            fetcher._page.goto(base + "/article")
            if outcome in {"timeout", "cancelled"}:
                # Advance only after the browser has received the unrelated file.
                def finished(request):
                    nonlocal elapsed
                    if request.url == base + "/file?id=2":
                        if outcome == "timeout":
                            elapsed += 300
                        else:
                            cancelled.set()

                context.on("requestfinished", finished)

            def fetch():
                return download_assets(
                    SUPPLEMENTARY_KIND,
                    mock.Mock(),
                    article_id="10.5555/wait",
                    assets=[{"kind": "supplementary", "url": base + "/original"}],
                    output_dir=tmp_path,
                    user_agent="test",
                    options=AssetDownloadOptions(
                        document_fetcher=fetcher,
                        runtime_context=runtime,
                        fetch_policy="browser_only",
                    ),
                )

            if outcome == "cancelled":
                with pytest.raises(RequestCancelledError):
                    fetch()
            else:
                result = fetch()
                assert not result["asset_failures"], result
                (row,) = result["assets"]
                assert Path(row["path"]).read_bytes() == pdf
                attempts = row["recovery_attempts"]
                if outcome == "timeout":
                    assert [a["stage"] for a in attempts] == [
                        "direct_url",
                        "page_click",
                    ]
                    assert attempts[0]["direct_timed_out"]
                    assert attempts[0]["remaining_direct_budget_ms"] == 0
                else:
                    assert [a["stage"] for a in attempts] == ["direct_url"]
                    assert row["content_type"] == "application/pdf"
                assert attempts[-1]["result"] == "accepted"
            assert calls.count("/file?id=2") == 1
            assert calls.count("/original") == (2 if outcome == "timeout" else 1)
            assert bool(fetcher._page.evaluate("localStorage.clicked")) == (
                outcome == "timeout"
            )
            assert context.pages == [fetcher._page]
            assert not list(tmp_path.rglob("*.part"))
        finally:
            context.close()


@pytest.mark.parametrize("final", ["accepted", "timeout", "cancelled"])
def test_transfer_uses_remaining_attempt_time(
    click_browser, tmp_path, monkeypatch, final
):
    from paper_fetch.providers.browser_workflow.fetchers import click, file

    now = 1800.0  # Article discovery has already elapsed.
    clock = SimpleNamespace(monotonic=lambda: now)
    monkeypatch.setattr(click, "time", clock)
    monkeypatch.setattr(file, "time", clock)
    monkeypatch.setattr(click, "SUPPLEMENT_ATTEMPT_SECONDS", 300)
    with RuntimeContext(env={"PAPER_FETCH_BROWSER_TIMEOUT_MS": "100"}) as runtime:
        runtime.start_browser_budget(0)
        context = click_browser.new_context(accept_downloads=True)
        fetcher = click_fetcher(context, runtime, mode="direct_then_click")
        body = build_pdf_bytes(["Timed download"])

        target_requests = 0

        def serve(route):
            nonlocal target_requests, now
            if route.request.url.endswith("/article"):
                route.fulfill(
                    body=article_html('<a href="/si.pdf">Download</a>'),
                    content_type="text/html",
                )
                return
            target_requests += 1
            if target_requests == 1:
                route.fulfill(
                    status=403,
                    content_type="text/html",
                    body="<title>Checking your browser</title><script>setTimeout(()=>location.reload(), 200)</script>",
                )
            else:
                if target_requests == 2:
                    now += 299
                route.fulfill(
                    body=body,
                    content_type="application/pdf",
                    headers={"Content-Disposition": "attachment"},
                )

        context.route("https://example.test/**", serve)
        fetcher._page.goto("https://example.test/article")
        partials = []

        def transfer(download, method, path=None, *, deadline, cancel_check):
            nonlocal now
            if method == "body":
                return download.body()
            assert method == "save_as"
            assert deadline == now + (300 if partials else 1)
            if partials:
                assert not partials[0].exists()
            partials.append(Path(path))
            Path(path).write_bytes(b"partial")
            if len(partials) == 2:
                now += 299
            assert cancel_check() == 1000
            if len(partials) == 1 or final == "timeout":
                now += 1
                cancel_check()
                pytest.fail("Deadline failed to abort transfer")
            if final == "cancelled":
                runtime.fence_commits()
                cancel_check()
            download.save_as(path)

        monkeypatch.setattr(click, "call_browser_operation", transfer)

        def download():
            return download_assets(
                SUPPLEMENTARY_KIND,
                mock.Mock(),
                article_id="10.5555/clock",
                assets=[
                    {"kind": "supplementary", "url": "https://example.test/si.pdf"}
                ],
                output_dir=tmp_path,
                user_agent="test",
                options=AssetDownloadOptions(
                    document_fetcher=fetcher,
                    runtime_context=runtime,
                    fetch_policy="browser_only",
                ),
            )

        try:
            if final == "cancelled":
                with pytest.raises(RequestCancelledError):
                    download()
            else:
                result = download()
                assert bool(result["assets"]) == (final == "accepted"), result
            assert len(partials) == 2
            assert all(not path.exists() for path in partials)
            assert runtime.asset_budget.snapshot()["reserved_files"] == 0
        finally:
            context.close()


def test_cancellation_interrupts_wait_for_original_control(
    click_browser, local_responses
):
    cancelled = threading.Event()
    base = local_responses(
        lambda *_: (
            200,
            {"Content-Type": "text/html"},
            b"<html>No attachment here</html>",
        )
    )
    with RuntimeContext(env={}, cancel_check=cancelled.is_set) as runtime:
        context = click_browser.new_context()
        try:
            fetcher = click_fetcher(
                context, runtime, provider="pnas", article=base + "/article"
            )
            fetcher._page.goto(base + "/article")
            timer = threading.Timer(0.15, cancelled.set)
            timer.start()
            try:
                with pytest.raises(RequestCancelledError):
                    fetcher(base + "/si.pdf", {"source_href": "/si.pdf"})
            finally:
                timer.join()
            assert fetcher._page.is_closed()
        finally:
            context.close()

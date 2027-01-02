"""Real shared Solverr Chrome lifecycle and local HTTP/browser contracts."""

import base64
import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from paper_fetch.providers import _pdf_browser, _pdf_response
from paper_fetch.providers.browser_runtime.api import fetch_html_with_browser
from paper_fetch.providers.browser_runtime.context import browser_context
from paper_fetch.providers.browser_runtime.navigation import navigate_page
from paper_fetch.providers.browser_runtime.types import (
    BrowserHtmlFetchOptions,
    BrowserHtmlReadiness,
    BrowserRuntimeConfig,
    BrowserRuntimeFailure,
)
from paper_fetch.runtime import RuntimeContext
from tests.support.local_http import local_responses as local_responses

pytestmark = [pytest.mark.usefixtures("native_local_environment"), pytest.mark.browser]


@pytest.fixture
def prepared(monkeypatch):
    from tests.support.offline_chromium import prepared_executable

    monkeypatch.setenv("PAPER_FETCH_BROWSER_BINARY_PATH", str(prepared_executable()))


def _owned_processes(owner):
    return [owner.process.process] if owner.process is not None else []


def _exited(process):
    return process.poll() is not None


@pytest.fixture
def site():
    image = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
    )
    assets = {
        "/image.png": ("image/png", image),
        "/paper.pdf": ("application/pdf", b"%PDF-1.7\noriginal local PDF bytes\n%%EOF"),
        "/supplement.bin": ("application/octet-stream", bytes(range(256))),
    }
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            calls.append(self.path)
            if self.path == "/redirect/si.pdf":
                self.send_response(302)
                self.send_header("Location", "/download/si.pdf")
                self.end_headers()
                return
            status = 200
            challenge = False
            if self.path in {
                "/auto",
                "/recover",
            } and "clearance=local" not in self.headers.get("Cookie", ""):
                status = 403
                challenge = True
                mime = "text/html"
                body = b'<html><title>Just a moment...</title><script>setTimeout(() => {document.cookie="clearance=local; path=/"; location.replace("/recover");}, 150)</script><body>Automatic verification</body></html>'
            elif self.path == "/recover":
                mime, body = "application/octet-stream", bytes(range(256))
            elif self.path == "/slow":
                time.sleep(2)
                mime, body = "text/html", b"<html><title>Slow article</title></html>"
            elif self.path == "/denied":
                status = 403
                mime, body = "text/html", b"<title>Access Denied</title>"
            elif self.path == "/verification":
                mime, body = "text/html", b"<title>Just a moment...</title>"
            elif self.path == "/auto-article":
                mime, body = (
                    "text/html",
                    (
                        b"<title>Just a moment...</title>"
                        b"<script>setTimeout(() => location.replace('/widget'), 350)</script>"
                    ),
                )
            elif self.path == "/widget":
                mime, body = (
                    "text/html",
                    (
                        b"<title>Loading</title><input type=hidden name=cf-turnstile-response>"
                        b"<script>setTimeout(() => {document.querySelector('input').value='local';"
                        b"document.title='Local article'}, 1800)</script>"
                    ),
                )
            elif self.path == "/supplements":
                mime = "text/html"
                body = (
                    b'<a target="_blank" href="/redirect/si.pdf">Supplementary PDF</a>'
                )
            elif self.path == "/download/si.pdf":
                mime, body = assets["/paper.pdf"]
            elif self.path in assets:
                mime, body = assets[self.path]
            else:
                mime = "text/html"
                if self.path == "/challenge":
                    body = b"<html><title>Verify you are human</title><body>Please verify you are human before proceeding</body></html>"
                else:
                    body = (
                        '<html><title>Local article</title><meta name="citation_doi" content="10.1073/pnas.test"><body><main id="bodymatter"><h2>Results</h2><p>'
                        + (
                            "Scientific results demonstrate the proposed mechanism. "
                            * 100
                        )
                        + '</p></main><a href="/paper.pdf" target="_blank">Supplement</a></body></html>'
                    ).encode()
            self.send_response(status)
            if self.path == "/download/si.pdf":
                self.send_header("Content-Disposition", 'attachment; filename="si.pdf"')
            if challenge:
                self.send_header("cf-mitigated", "challenge")
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", assets, calls
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


def _config(tmp_path, provider="pnas"):
    return BrowserRuntimeConfig(
        provider,
        "10.1073/pnas.test" if provider == "pnas" else "10.1016/example",
        tmp_path / "artifacts",
        True,
        None,
        user_data_dir=tmp_path / f"{provider}-solverr",
        backend="solverr",
    )


_CONTROLLER = """
import sys
import time
from dataclasses import replace
from pathlib import Path
from paper_fetch.providers.browser_runtime.api import load_runtime_config
from paper_fetch.providers.browser_runtime.backends.solverr import SolverrManager
from paper_fetch.providers.browser_runtime.context import open_browser_context
from paper_fetch.providers.browser_runtime.navigation import navigate_page

phase, directory, url, executable = sys.argv[1:]
root = Path(directory)
config = load_runtime_config({
    "PAPER_FETCH_BROWSER_BINARY_PATH": executable,
    "XDG_DATA_HOME": directory,
}, provider="pnas", doi="10.1073/pnas.test")
config = replace(config, profile_dir=root / "profile")
from paper_fetch.providers.browser_runtime import managed_process
original_init = managed_process.ManagedProcess.__init__

def notify(manager):
    (root / "launcher").write_text(str(manager.process.process.pid))

def start(process, *args, **kwargs):
    original_init(process, *args, **kwargs)
    if phase == "startup":
        (root / "launcher").write_text(str(process.process.pid))
managed_process.ManagedProcess.__init__ = start
manager, context = open_browser_context(config)
if phase == "reopen":
    assert context.new_page().url == "about:blank"
    manager.close()
    sys.exit()
notify(manager.manager)
if phase == "navigation":
    navigate_page(context.new_page(), url, timeout_ms=20000)
time.sleep(30)
"""


def _child_pids(launcher_pid):
    rows = subprocess.check_output(["/bin/ps", "-axo", "pid=,ppid="], text=True)
    return {
        int(pid)
        for pid, parent in (row.split() for row in rows.splitlines())
        if int(parent) == launcher_pid
    }


def _process_running(pid):
    status = subprocess.run(
        ["/bin/ps", "-o", "stat=", "-p", str(pid)],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    return bool(status and not status.startswith("Z"))


@pytest.mark.skipif(os.name == "nt", reason="uses a POSIX executable wrapper")
def test_custom_chromium_executable_is_used(tmp_path, monkeypatch, local_responses):
    from shlex import quote

    from paper_fetch.providers.browser_runtime.api import load_runtime_config
    from tests.support.offline_chromium import prepared_executable

    executable = prepared_executable()
    marker = tmp_path / "custom executable called"
    wrapper = tmp_path / "custom-browser"
    wrapper.write_text(
        f'#!/bin/sh\ntouch {quote(str(marker))}\nexec {quote(str(executable))} "$@"\n',
        encoding="utf-8",
    )
    wrapper.chmod(0o700)
    from paper_fetch.providers.browser_runtime.preparation import (
        browser_cache_dir,
        components,
    )

    driver = components(browser_cache_dir(os.environ))[-1].entry
    cache = tmp_path / "isolated-cache"
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(cache))
    config = load_runtime_config(
        {
            "PAPER_FETCH_BROWSER_BINARY_PATH": str(wrapper),
            "PAPER_FETCH_BROWSER_DRIVER_PATH": str(driver),
            "PAPER_FETCH_BROWSER_PROFILE_DIR": str(tmp_path / "profile"),
        },
        provider="pnas",
        doi="probe://browser/custom-executable",
    )
    with browser_context(config) as session:
        page = session.context.new_page()
        navigate_page(
            page,
            local_responses(
                lambda p, h: (
                    200,
                    {"Content-Type": "text/html"},
                    b"<title>Custom Chromium</title>",
                )
            ),
        )
        assert page.title() == "Custom Chromium"
    assert marker.is_file()
    assert not cache.exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX controller lifetime pipe")
@pytest.mark.parametrize("phase", ["startup", "idle", "navigation", "stalled_shutdown"])
def test_controller_killed_reaps_chromium_and_preserves_external_browser(
    prepared, site, tmp_path, phase
):
    base, _, calls = site
    executable = os.environ["PAPER_FETCH_BROWSER_BINARY_PATH"]
    config = replace(_config(tmp_path), binary_path=executable)
    external_config = replace(config, profile_dir=tmp_path / "external")
    launcher_file = tmp_path / "launcher"
    log_path = tmp_path / "controller.log"
    launcher_pid = None
    children = set()
    command = [sys.executable, "-c", _CONTROLLER]
    arguments = [str(tmp_path), base + "/slow", executable]
    with browser_context(external_config) as external, log_path.open("w+") as log:
        external_page = external.context.new_page()
        with subprocess.Popen(
            [*command, phase, *arguments],
            stdout=log,
            stderr=log,
        ) as controller:
            try:
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline and controller.poll() is None:
                    pid_text = (
                        launcher_file.read_text() if launcher_file.exists() else ""
                    )
                    if pid_text and (phase != "navigation" or "/slow" in calls):
                        launcher_pid = int(pid_text)
                        break
                    time.sleep(0.02)
                assert launcher_pid is not None, log_path.read_text()
                children = _child_pids(launcher_pid)
                if phase != "startup":
                    assert len(children) >= 2
                if phase == "stalled_shutdown":
                    for group in children:
                        os.kill(group, signal.SIGSTOP)
                killed_at = time.monotonic()
                controller.kill()
                assert controller.wait(timeout=5) == -signal.SIGKILL
                deadline = time.monotonic() + 7
                while time.monotonic() < deadline and any(
                    _process_running(pid) for pid in children | {launcher_pid}
                ):
                    time.sleep(0.05)
                assert not any(
                    _process_running(pid) for pid in children | {launcher_pid}
                )
                if phase == "stalled_shutdown":
                    assert time.monotonic() - killed_at >= 4.9
                reopened = subprocess.run(
                    [*command, "reopen", *arguments],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
                assert reopened.returncode == 0, reopened.stderr
                navigate_page(external_page, base)
                assert external_page.title() == "Local article"
            finally:
                if controller.poll() is None:
                    controller.kill()
                for group in children | ({launcher_pid} if launcher_pid else set()):
                    if _process_running(group):
                        with contextlib.suppress(ProcessLookupError):
                            os.kill(group, signal.SIGKILL)


@pytest.mark.parametrize("provider", ["pnas", "elsevier"])
def test_owned_shared_session_collects_original_asset_bytes_and_cleans_processes(
    prepared, site, tmp_path, provider
):
    base, assets, calls = site
    config = replace(_config(tmp_path, provider), timeout_ms=180000)
    with RuntimeContext(env={}, asset_profile="all") as runtime:
        result = fetch_html_with_browser(
            [base + "/doi/full/10.1073/pnas.test"],
            publisher=provider,
            config=config,
            runtime_context=runtime,
            wait_seconds=0,
            max_timeout_ms=120000,
            options=BrowserHtmlFetchOptions(readiness_budget_seconds=2),
        )
        assert runtime.browser_deadline_monotonic == pytest.approx(
            runtime.browser_execution_started_at + config.timeout_ms / 1000,
            abs=0.01,
            rel=0,
        )
        context = runtime.new_browser_context_for_runtime_config(config)
        manager = context._paper_fetch_navigator
        process = manager.process.process
        owned_processes = _owned_processes(manager)
        work = Path(manager.work_dir.name)
        assert manager.new_context() is context
        assert manager.diagnostics["context_reused"]
        assert (
            result.browser_context_seed["diagnostics"]["browser_backend"] == "solverr"
        )
        assert (
            result.browser_context_seed["diagnostics"]["browser_engine"]
            == manager.diagnostics["engine"]
        )
        assert (
            result.diagnostics["browser_runtime_trace"]["engine"]
            == manager.diagnostics["engine"]
        )
        assert "Scientific results" in result.html
        first = manager.diagnostics["navigations"][0]
        assert first["engine"] == "chrome"
        assert first["native_status"] == "ok"
        assert calls[0] == "/doi/full/10.1073/pnas.test"
        assert "/" not in calls
        from paper_fetch.providers.browser_workflow.fetchers.context import (
            BrowserDocumentFetcherOptions,
        )
        from paper_fetch.providers.browser_workflow.fetchers.file import (
            _SharedBrowserFileDocumentFetcher,
        )

        fetcher = _SharedBrowserFileDocumentFetcher(
            browser_context_seed_getter=lambda: result.browser_context_seed,
            seed_urls_getter=lambda: [],
            runtime_context=runtime,
            browser_options=BrowserDocumentFetcherOptions(runtime_config=config),
        )
        try:
            for path, (_mime, expected) in assets.items():
                fetched = fetcher(base + path, {})
                assert fetched["body"] == expected
        finally:
            fetcher.close()
        assert manager.process.process is process
    assert process is None or process.poll() is not None
    assert owned_processes and all(_exited(p) for p in owned_processes)
    assert manager.context is None and not work.exists()


def test_solverr_article_targets_one_tab_and_preserves_http_status(
    prepared, site, tmp_path
):
    base, _, calls = site
    with browser_context(_config(tmp_path, "mdpi")) as session:
        context = session.context
        article, other = context.new_page(), context.new_page()
        response = navigate_page(article, base + "/article", mode="article")
        assert response.status == 200
        assert calls.count("/article") == 1
        assert other.snapshot()["url"] == "about:blank"
        assert article.title() == "Local article"
        assert "Chrome/" in article.snapshot()["user_agent"]
        article.close()
        denied = navigate_page(other, base + "/denied", mode="article")
        assert denied.status == 403 and other.title() == "Access Denied"
        assert calls.count("/denied") == 1
        record = context.manager.diagnostics["navigations"][-1]
        assert record["native_status"] == "ok" and record["response_status"] == 403


def test_solverr_first_navigation_uses_native_user_agent(
    prepared, tmp_path, local_responses
):
    received = []

    def respond(path, headers):
        if path == "/article":
            received.append(headers["user-agent"])
        return 200, {"Content-Type": "text/html"}, b"<title>Article</title>"

    origin = local_responses(respond)
    with browser_context(_config(tmp_path, "science")) as session:
        page = session.context.new_page()
        navigate_page(page, origin + "/article", mode="article")
        assert received == [page.snapshot()["user_agent"]]
        assert "Chrome/" in received[0]
        assert "HeadlessChrome/" not in received[0]


def test_solverr_waits_for_page_verification_and_widget(prepared, site, tmp_path):
    base, _, calls = site
    with browser_context(_config(tmp_path)) as session:
        page = session.context.new_page()
        response = navigate_page(page, base + "/auto-article", mode="article")
        assert response.url == base + "/widget"
        assert page.title() == "Local article"
        assert calls.count("/auto-article") == calls.count("/widget") == 1
        record = session.context._paper_fetch_navigator.diagnostics["navigations"][-1]
        assert record["native_status"] == "ok"


def test_api_ok_does_not_accept_verification_page(prepared, site, tmp_path):
    base, _, _ = site
    with RuntimeContext(env={}) as runtime:
        with pytest.raises(BrowserRuntimeFailure):
            fetch_html_with_browser(
                [base + "/challenge"],
                publisher="pnas",
                config=_config(tmp_path),
                runtime_context=runtime,
                wait_seconds=0,
                readiness=BrowserHtmlReadiness(wait_for_article_body=False),
            )
        context = runtime.new_browser_context_for_runtime_config(_config(tmp_path))
        assert context._paper_fetch_navigator.diagnostics["navigations"]
        assert not (tmp_path / "pnas-solverr/storage-state.json").exists()


def test_native_profile_restores_persistent_credentials_in_fresh_owned_chromium(
    prepared, tmp_path, local_responses
):
    origin = local_responses(
        lambda path, headers: (
            200,
            {"Content-Type": "text/html"},
            b"<title>Article</title><script>localStorage.setItem('entitlement','local-test')</script>",
        )
    )
    config = _config(tmp_path)
    with browser_context(config) as session:
        navigate_page(session.context.new_page(), origin)
        session.context.add_cookies(
            [
                {
                    "name": "auth",
                    "value": "local-test",
                    "url": origin,
                    "expires": time.time() + 3600,
                }
            ]
        )
        state = session.context.storage_states()
        assert state["engine"] == "chrome"
    with browser_context(config) as session:
        assert any(c["name"] == "auth" for c in session.context.cookies())
        navigate_page(session.context.new_page(), origin)
        assert (
            session.context.storage_states()["engines"]["chrome"]["origins"]
            == state["engines"]["chrome"]["origins"]
        )


def test_cancellation_stops_owned_browser_tree(prepared, site, monkeypatch, tmp_path):
    from paper_fetch.http import RequestCancelledError

    base, _, _ = site
    runtime = RuntimeContext(env={})
    config = _config(tmp_path)
    context = runtime.new_browser_context_for_runtime_config(config)
    manager = context._paper_fetch_navigator
    process = manager.process.process
    children = _child_pids(process.pid) if os.name != "nt" else set()
    owned_processes = _owned_processes(manager)
    work = Path(manager.work_dir.name)
    monkeypatch.setattr(
        runtime,
        "raise_if_cancelled",
        lambda: (_ for _ in ()).throw(RequestCancelledError("cancelled")),
    )
    try:
        with pytest.raises(RequestCancelledError):
            navigate_page(context.new_page(), base + "/article", timeout_ms=30000)
    finally:
        runtime.close()
    assert process is None or process.poll() is not None
    assert owned_processes and all(_exited(p) for p in owned_processes)
    assert manager.context is None and not work.exists()
    if os.name != "nt":
        assert len(children) >= 2
        assert not any(_process_running(pid) for pid in children)


@pytest.mark.parametrize(
    "article,href",
    [("/article", "/paper.pdf"), ("/supplements", "/redirect/si.pdf")],
    ids=["direct", "popup_redirect"],
)
def test_native_pdf_click_uses_download_bytes_in_same_chromium(
    prepared, site, tmp_path, article, href
):
    from paper_fetch.providers.browser_workflow.fetchers.context import (
        BrowserDocumentFetcherOptions,
    )
    from paper_fetch.providers.browser_workflow.fetchers.file import (
        _SharedBrowserFileDocumentFetcher,
    )

    base, assets, calls = site
    config = _config(tmp_path)
    with RuntimeContext(env={}) as runtime:
        context = runtime.new_browser_context_for_runtime_config(config)
        fetcher = _SharedBrowserFileDocumentFetcher(
            browser_context_seed_getter=lambda: {"browser_final_url": base + article},
            seed_urls_getter=lambda: [base + article],
            runtime_context=runtime,
            browser_options=BrowserDocumentFetcherOptions(
                runtime_config=config, file_fetch_mode="page_click"
            ),
        )
        try:
            result = fetcher(
                base + href,
                {"kind": "supplementary", "source_url": base + href},
            )
            assert result is not None, str(fetcher.failure_for(base + href))
            assert result["body"] == assets["/paper.pdf"][1]
            assert calls.count(href) == 1
            if href == "/redirect/si.pdf":
                assert calls.count("/download/si.pdf") == 1
                assert result.route_diagnostics["capture_event"] == "download"
            assert context._paper_fetch_navigator.diagnostics["engine"] == "chrome"
            assert runtime.new_browser_context_for_runtime_config(config) is context
        finally:
            fetcher.close()


def test_elsevier_final_document_mathjax_and_current_pdf_share_context(
    prepared, tmp_path, local_responses
):
    from paper_fetch.providers.browser_workflow.fetchers.context import (
        BrowserDocumentFetcherOptions,
    )
    from paper_fetch.providers.browser_workflow.fetchers.file import (
        _SharedBrowserFileDocumentFetcher,
    )

    pdf = b"%PDF-1.7\nowned article bytes\n%%EOF"
    calls = []

    def respond(path, headers):
        calls.append(path)
        if path == "/paper.pdf":
            return 200, {"Content-Type": "application/pdf"}, pdf
        article = (
            '<meta name="citation_doi" content="10.1016/example"><title>Example</title>'
            '<div id="body"><h2>Results</h2><p>'
            + "Observed scientific mechanism. "
            * 100
            + "</p>"
            '<mjx-container id="math-source">rendered glyphs</mjx-container></div><a href="/paper.pdf">PDF</a>'
            "<script>window.MathJax={startup:{document:{getMathItemsWithin:()=>["
            '{typesetRoot:document.getElementById("math-source"),math:"<math><mi>x</mi></math>"}]}}};</script>'
        )
        return 200, {"Content-Type": "text/html"}, article.encode()

    origin = local_responses(respond)
    config = _config(tmp_path, "elsevier")
    with RuntimeContext(env={}) as runtime:
        result = fetch_html_with_browser(
            [origin + "/article"],
            publisher="elsevier",
            config=config,
            runtime_context=runtime,
            wait_seconds=0,
            readiness=BrowserHtmlReadiness(wait_for_article_body=True),
            options=BrowserHtmlFetchOptions(readiness_budget_seconds=5),
        )
        assert result.response_status == 200
        assert 'data-paper-fetch-mathml="' in result.html
        assert calls.count("/article") == 1
        fetcher = _SharedBrowserFileDocumentFetcher(
            browser_context_seed_getter=lambda: result.browser_context_seed,
            seed_urls_getter=lambda: [],
            runtime_context=runtime,
            browser_options=BrowserDocumentFetcherOptions(
                runtime_config=config, file_fetch_mode="page_click"
            ),
        )
        try:
            fetched = fetcher(
                origin + "/paper.pdf",
                {"kind": "supplementary", "source_url": origin + "/paper.pdf"},
            )
            assert fetched is not None, fetcher.failure_for(origin + "/paper.pdf")
            assert fetched["body"] == pdf
        finally:
            fetcher.close()


def test_elsevier_pdf_route_downloads_in_owned_context_without_http_lane(
    prepared, tmp_path, monkeypatch, local_responses
):
    from paper_fetch.providers._pdf_common import PdfFetchResult
    from paper_fetch.providers._pdf_request import PdfRequestContext

    body = b"%PDF-1.7\nowned current article\n%%EOF"
    origin = local_responses(
        lambda p, h: (
            200,
            {
                "Content-Type": "application/pdf",
                "Content-Disposition": "attachment; filename=article.pdf",
            },
            body,
        )
    )

    def converted(**kwargs):
        assert kwargs["pdf_bytes"].path.read_bytes() == body
        return PdfFetchResult(
            kwargs["source_url"], kwargs["final_url"], body, "Converter boundary"
        )

    monkeypatch.setattr(_pdf_response, "pdf_fetch_result_from_bytes", converted)
    monkeypatch.setattr(
        _pdf_browser,
        "fetch_pdf_over_http",
        lambda *a, **k: pytest.fail("Unexpected HTTP lane"),
    )
    with RuntimeContext(env={}) as runtime:
        result = _pdf_browser.fetch_pdf_with_browser(
            [origin + "/paper.pdf"],
            artifact_dir=tmp_path,
            browser_config=_config(tmp_path, "elsevier"),
            allow_pdf_only=True,
            request=PdfRequestContext(runtime=runtime, browser_only=True),
        )
        assert result.pdf_bytes == body


def test_native_context_preserves_state_and_real_responses(prepared, site, tmp_path):
    from paper_fetch.providers.browser_runtime.navigation import context_get

    base, assets, _ = site
    with browser_context(_config(tmp_path, "wiley")) as session:
        context = session.context
        response = navigate_page(context.new_page(), base + "/article")
        assert response.status == 200
        context.add_cookies([{"name": "replay", "value": "native-value", "url": base}])
        for path, (mime, content) in assets.items():
            response = context_get(context, base + path)
            assert (
                response.body() == content and response.headers["content-type"] == mime
            )
        assert any(c["name"] == "replay" for c in context.cookies())


def test_challenged_asset_get_is_not_replayed(prepared, site, tmp_path):
    from paper_fetch.providers.browser_runtime.navigation import context_get

    base, _, calls = site
    with browser_context(_config(tmp_path)) as session:
        response = context_get(session.context, base + "/recover", timeout=15000)
        assert response.status == 403
        assert calls.count("/recover") == 1
        assert session.context.manager.diagnostics["navigations"] == []


def test_click_popup_challenge_is_not_replayed(
    prepared, site, tmp_path, local_responses
):
    from paper_fetch.providers.browser_workflow.fetchers.context import (
        BrowserDocumentFetcherOptions,
    )
    from paper_fetch.providers.browser_workflow.fetchers.file import (
        _SharedBrowserFileDocumentFetcher,
    )

    base, _, calls = site
    origin = local_responses(
        lambda p, h: (
            200,
            {"Content-Type": "text/html"},
            (
                '<a href="' + base + '/auto" target="_blank">Supplementary data</a>'
            ).encode(),
        )
    )
    config = _config(tmp_path, "science")
    with RuntimeContext(env={}) as runtime:
        fetcher = _SharedBrowserFileDocumentFetcher(
            browser_context_seed_getter=lambda: {"browser_final_url": origin},
            seed_urls_getter=lambda: [origin],
            runtime_context=runtime,
            browser_options=BrowserDocumentFetcherOptions(
                runtime_config=config, file_fetch_mode="page_click"
            ),
        )
        try:
            result = fetcher(
                base + "/auto", {"kind": "supplementary", "source_url": base + "/auto"}
            )
            assert result is None
            assert (
                fetcher.failure_for(base + "/auto")["reason"] == "cloudflare_challenge"
            )
            assert calls.count("/auto") == 1
        finally:
            fetcher.close()


@pytest.mark.parametrize("mode", ["html", "article"])
def test_cancellation_interrupts_inflight_managed_navigation(
    prepared, site, tmp_path, mode
):
    from paper_fetch.http import RequestCancelledError

    base, _, _ = site
    runtime = RuntimeContext(env={})
    context = runtime.new_browser_context_for_runtime_config(_config(tmp_path))
    owner = context._paper_fetch_navigator
    process = owner.process.process
    owned_processes = _owned_processes(owner)
    page = context.new_page()
    timer = threading.Timer(0.15, runtime.fence_commits)
    started = time.monotonic()
    timer.start()
    try:
        with pytest.raises(RequestCancelledError):
            navigate_page(page, base + "/slow", timeout_ms=10000, mode=mode)
        assert time.monotonic() - started < 1.5
    finally:
        timer.join()
        runtime.close()
    assert process is None or process.poll() is not None
    assert owned_processes and all(_exited(p) for p in owned_processes)
    assert owner.context is None


def test_ieee_iframe_pdf_keeps_real_response_or_download_under_solverr(
    prepared, tmp_path, local_responses
):
    body = b"%PDF-1.7\nlocal IEEE original bytes\n%%EOF"

    def response(path, headers):
        if path == "/wrapper":
            return (
                200,
                {"Content-Type": "text/html"},
                b'<html><iframe src="/paper.pdf"></iframe></html>',
            )
        return 200, {"Content-Type": "application/pdf"}, body

    origin = local_responses(response)
    with browser_context(_config(tmp_path, "ieee")) as session:
        value = session.context.manager.call(
            "pdf",
            {
                "url": origin + "/wrapper",
                "cookies": [],
                "seed_urls": [],
                "expected_identity": None,
            },
        )
        assert Path(value["path"]).read_bytes() == body
        assert value["url"] == origin + "/paper.pdf"


def test_wiley_page_image_captures_original_bytes_under_solverr(
    prepared, tmp_path, local_responses
):
    from paper_fetch.providers._wiley_page_assets import WileyPageAssetFetcher
    from paper_fetch.providers.browser_workflow.fetchers.context import (
        BrowserDocumentFetcherOptions,
    )
    from tests.support.wiley_page_assets import png_bytes

    body = png_bytes(640, 480)
    origin = local_responses(lambda p, h: (200, {"Content-Type": "image/png"}, body))
    asset = {"url": origin + "/image.png", "kind": "figure"}
    config = _config(tmp_path, "wiley")
    with RuntimeContext(env={}) as runtime:
        fetcher = WileyPageAssetFetcher(
            assets=[asset],
            browser_context_seed_getter=lambda: {},
            seed_urls_getter=lambda: [],
            runtime_context=runtime,
            browser_options=BrowserDocumentFetcherOptions(runtime_config=config),
        )
        try:
            result = fetcher(asset["url"], asset)
            assert result is not None, fetcher.failure_for(asset["url"])
            assert result["body"] == body
            assert fetcher.navigation_count == 1
        finally:
            fetcher.close()


def test_canvas_pixel_limit_precedes_allocation(prepared, site, tmp_path):
    from paper_fetch.providers.browser_workflow.fetchers.scripts import (
        _ARTICLE_IMAGE_CANVAS_EXPORT_SCRIPT,
        _LOADED_IMAGE_CANVAS_EXPORT_SCRIPT,
    )

    src = site[0] + "/image.png"
    from tests.support.offline_chromium import prepared_browser

    with prepared_browser() as browser:
        page = browser.new_page()
        page.set_content(f'<img src="{src}">')
        page.evaluate("""() => {
            Object.defineProperties(document.images[0], {
                naturalWidth: {value: 8001}, naturalHeight: {value: 8000}
            });
            document.createElement = () => { throw Error('unexpected allocation'); };
        }""")
        for script in (
            _ARTICLE_IMAGE_CANVAS_EXPORT_SCRIPT,
            _LOADED_IMAGE_CANVAS_EXPORT_SCRIPT,
        ):
            result = page.evaluate(script, [src, 80, 80, False, True, 64000000])
            assert result["reason"] == "asset_pixel_limit_exceeded"


def test_large_tandf_embedded_table_in_browser(prepared, tmp_path):
    from paper_fetch.providers._tandf_tables import _TANDF_READ_EMBEDDED_TABLES_SCRIPT
    from tests.support.offline_chromium import prepared_browser

    with prepared_browser() as browser:
        page = browser.new_page()
        page.evaluate("""() => {
            const content = '<table><!--' + 'x'.repeat(2000000) + '-->'
                + '<tr><td>A</td></tr>'.repeat(1000)
                + '<tr>' + '<td>B</td>'.repeat(100) + '<td>last</td></tr></table>';
            window.tandf = {tfviewerdata: {tables: [{id: 'T1', content}]}};
        }""")
        result = page.evaluate(
            _TANDF_READ_EMBEDDED_TABLES_SCRIPT, {"start": 0, "batchSize": 1}
        )
        rows = result["tables"][0]["rows"]
        assert len(rows) == 1001
        assert rows[-1] == ["B"] * 100 + ["last"]


def test_launch_signal_survives_without_launch_arguments(tmp_path, monkeypatch):
    from unittest import mock

    from paper_fetch.providers.browser_runtime.backends import solverr

    executable = tmp_path / "private-browser"
    executable.touch()
    config = BrowserRuntimeConfig("pnas", "test", tmp_path, True, None)
    manager = solverr.SolverrManager(config, native_profile=tmp_path)
    process = mock.Mock()
    process.process.poll.return_value = -signal.SIGABRT
    process.log = tmp_path / "service.log"
    process.log.write_text("native startup failed")
    monkeypatch.setattr(solverr, "ManagedProcess", lambda *a, **k: process)
    monkeypatch.setattr(
        solverr,
        "prepare_solverr",
        lambda *a, **k: mock.Mock(
            source=tmp_path,
            dependencies=tmp_path,
            chrome=executable,
            driver=executable,
            chrome_version="159",
            stealth_executable=None,
        ),
    )
    with pytest.raises(BrowserRuntimeFailure) as caught:
        manager.new_context()
    assert caught.value.kind == "browser_context_create_failed"
    assert caught.value.details["exit_signal"] == "SIGABRT"
    assert str(executable) not in str(caught.value)


def test_native_engine_fallback_rebinds_business_page(
    prepared, tmp_path, local_responses
):
    from paper_fetch.providers.browser_runtime.service_dependencies import (
        stealth_supported,
    )

    if not stealth_supported():
        pytest.skip("native Stealth is not available on this platform")

    def response(path, headers):
        if "Firefox" in headers.get("user-agent", ""):
            return (
                201,
                {"Content-Type": "text/html"},
                b"<title>Final engine</title><article>Body</article>",
            )
        return 403, {"Content-Type": "text/html"}, b"<title>Access denied</title>"

    origin = local_responses(response)
    with browser_context(_config(tmp_path)) as session:
        page = session.context.new_page()
        response = navigate_page(page, origin)
        assert response.status == 201 and page.title() == "Final engine"
        record = session.context.manager.diagnostics["navigations"][-1]
        assert [attempt["engine"] for attempt in record["engine_attempts"]] == [
            "chrome",
            "stealth",
        ]
        assert record["engine"] == "stealth"
        assert session.context.storage_states()["engine"] == "stealth"


def test_native_file_larger_than_api_base64_limit(prepared, tmp_path, local_responses):
    body = bytes(range(256)) * (132 * 1024)
    origin = local_responses(
        lambda p, h: (
            200,
            {
                "Content-Type": "application/octet-stream",
                "Content-Disposition": "attachment; filename=large.bin",
            },
            body,
        )
    )
    with browser_context(_config(tmp_path, "arxiv")) as session:
        result = session.context.manager.call(
            "source", {"url": origin + "/large.bin", "file": True, "limit": None}
        )
        assert Path(result["path"]).read_bytes() == body
        assert result["downloaded_bytes"] > 32 * 1024 * 1024


def test_native_engines_reject_untrusted_certificate(prepared, tmp_path):
    import shutil
    import ssl

    openssl = shutil.which("openssl")
    if openssl is None:
        pytest.skip("openssl is required to create the local test certificate")
    certificate, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    subprocess.run(
        [
            openssl,
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key),
            "-out",
            str(certificate),
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
        ],
        check=True,
        capture_output=True,
    )
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"private page")

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(certificate, key)
    server.socket = tls.wrap_socket(server.socket, server_side=True)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        config = replace(_config(tmp_path), solverr_timeout_ms=5000)
        with browser_context(config) as session:
            with pytest.raises(BrowserRuntimeFailure):
                navigate_page(
                    session.context.new_page(),
                    f"https://127.0.0.1:{server.server_port}/",
                    timeout_ms=30000,
                )
        assert calls == []
    finally:
        server.shutdown()
        server.server_close()
        worker.join()

"""Page and binary contracts on the prepared platform browser, without WAN traffic."""

import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread, Timer
from urllib.parse import urlsplit

import pytest

from paper_fetch.http import (
    HttpRequestPolicy,
    HttpStreamOptions,
    HttpTransport,
    RequestCancelledError,
)
from paper_fetch.providers._arxiv_browser import ArxivBrowser
from paper_fetch.providers.arxiv import ArxivClient
from paper_fetch.providers.browser_runtime.api import probe_runtime_status
from paper_fetch.runtime import RuntimeContext
from tests.support.arxiv_browser_replay import abstract_html
from tests.support.local_http import local_responses as local_responses

pytestmark = [pytest.mark.usefixtures("native_local_environment"), pytest.mark.browser]


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    env = {**os.environ, "PAPER_FETCH_BROWSER_PROFILE_DIR": str(tmp_path / "profile")}
    if not probe_runtime_status(env, provider="arxiv").available:
        pytest.skip("requires a prepared platform browser")
    ordinary_requests = []

    def reject(_self, method, url, *args, **kwargs):
        ordinary_requests.append(url)
        pytest.fail(f"Ordinary transport used for {method} {url}")

    for method in ("request", "stream_to_file"):
        monkeypatch.setattr(HttpTransport, method, reject)
    with RuntimeContext(env=env, asset_profile="none") as context:
        yield context
    assert (
        sum(urlsplit(url).hostname == "export.arxiv.org" for url in ordinary_requests)
        == 0
    )
    assert ordinary_requests == []


def test_provider_reads_rendered_abstract_and_body(
    runtime, monkeypatch, local_responses
):
    version = "2605.06663v1"
    client = ArxivClient(runtime.transport, runtime.env)
    config = client.browser(runtime, version).config
    runtime.new_browser_context_for_runtime_config(config)
    observed = []

    def serve(path, headers):
        observed.append(path)
        if path == f"/abs/{version}":
            body = (
                abstract_html(version)
                + b"<script>document.querySelector('h1').textContent='Rendered title'</script>"
            )
        elif path == f"/html/{version}":
            body = (
                '<article class="ltx_document"><section class="ltx_section"><h2>Introduction</h2><p>'
                + "The observations provide an independent measurement for the experiment. "
                * 80
                + '</p><img src="/excluded.png"><object data="/excluded.svg"></object>'
                + '<iframe src="/excluded.pdf"></iframe></section></article>'
            ).encode()
        else:
            return 404, {"Content-Type": "text/plain"}, b"not found"
        return 200, {"Content-Type": "text/html"}, body

    origin = local_responses(serve)
    original_read = ArxivBrowser.read_page

    def read_local(self, url):
        result = original_read(self, url.replace("https://arxiv.org", origin))
        result["url"] = result["url"].replace(origin, "https://arxiv.org")
        return result

    monkeypatch.setattr(ArxivBrowser, "read_page", read_local)
    raw = client.fetch_raw_fulltext(f"10.48550/arxiv.{version}", {}, context=runtime)
    assert raw.content.merged_metadata["title"] == "Rendered title"
    assert raw.content.route_name == "browser_html"
    assert raw.content.diagnostics["availability_diagnostics"]["accepted"]
    assert observed.count(f"/abs/{version}") == observed.count(f"/html/{version}") == 1
    assert "/api/query" not in observed
    assert "/excluded.png" in observed  # Native navigation does not block resources.
    assert not any(
        path.startswith(("/e-print/", "/src/", "/pdf/")) for path in observed
    )


def test_binary_transfer_and_interrupted_stream_cleanup(runtime, tmp_path):
    data = bytes(range(256)) * 256
    release = Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.path == "/slow":
                self.wfile.write(data[:128])
                release.wait(10)
            else:
                self.wfile.write(data)

        def log_message(self, *args):
            pass

    browser = ArxivBrowser(runtime, "local-test")
    session = runtime.new_browser_context_for_runtime_config(browser.config)
    pages_before = list(session.pages)
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        path = tmp_path / "source.part"
        try:
            sizes = []
            options = HttpStreamOptions(
                request_policy=HttpRequestPolicy(max_response_bytes=len(data)),
                on_content_length=sizes.append,
            )
            result = browser.stream_to_file(
                "GET", base + "/data", path, options=options
            )
            assert path.read_bytes() == data and result["downloaded_bytes"] == len(data)
            assert sizes == [len(data)]
            path.unlink()
            pdf = browser.read_file(base + "/data", limit=None)
            assert pdf["pdf_file"].path.read_bytes() == data
            assert pdf["body"] == data[:8192]
            timer = Timer(0.2, runtime.fence_commits)
            timer.start()
            with pytest.raises(RequestCancelledError):
                browser.stream_to_file(
                    "GET",
                    base + "/slow",
                    path,
                    options=options,
                )
            timer.join()
            assert not path.exists()
            assert session.pages == pages_before
        finally:
            release.set()
            server.shutdown()
            thread.join()

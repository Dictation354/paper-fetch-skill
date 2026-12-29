"""Copernicus full-text budget through the real HTTP transport."""

import contextlib
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from paper_fetch import service
from paper_fetch.http import HttpTransport
from paper_fetch.http.transport import HttpTransportOptions
from paper_fetch.http.url_policy import SafeRemoteUrlPolicy, ValidatedRemoteUrl
from paper_fetch.providers import copernicus
from paper_fetch.resolve.query import ResolvedQuery
from paper_fetch.runtime import RuntimeContext
from paper_fetch.workflow import fulltext, resolution
from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance
from paper_fetch.workflow.types import FetchStrategy
from tests.support._paper_fetch_support import fulltext_pdf_bytes

DOI = "10.5194/acp-24-1-2024"


@pytest.mark.parametrize(
    "mode, pdf_calls",
    [
        ("success", ["/first.pdf", "/second.pdf"]),
        ("slow", ["/first.pdf", "/stream"]),
        ("retry", ["/first.pdf", "/first.pdf", "/stream"]),
        ("rate_limit", ["/first.pdf"]),
    ],
)
def test_copernicus_pdf_fallback_uses_fulltext_deadline(
    monkeypatch, tmp_path, mode, pdf_calls
):
    calls = []
    pdf = fulltext_pdf_bytes(doi=DOI)
    # The successful path now shares this deadline with the real converter process.
    budget = 20 if mode == "success" else 0.95

    class Publisher(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            if self.path == "/article":
                time.sleep(0.20)
                self.reply(
                    200,
                    b'<a href="/article.xml">XML</a><a href="/first.pdf">PDF</a>'
                    b'<a href="/second.pdf">Alternate PDF</a>',
                    content_type="text/html",
                )
            elif self.path == "/article.xml":
                self.reply(404)
            elif self.path == "/first.pdf":
                if mode == "success":
                    self.reply(404)
                elif mode == "rate_limit":
                    self.reply(429, headers={"Retry-After": "3"})
                elif mode == "retry" and calls.count(self.path) == 1:
                    self.reply(503)
                else:
                    self.reply(302, headers={"Location": "/stream"})
            elif self.path == "/stream":
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Length", str(len(pdf)))
                self.end_headers()
                with contextlib.suppress(ConnectionError):
                    for index in range(0, len(pdf), 10):
                        self.wfile.write(pdf[index : index + 10])
                        time.sleep(0.06)
            else:
                self.reply(200, pdf, content_type="application/pdf")

        def reply(self, status, body=b"", *, headers=None, content_type="text/plain"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Publisher) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        base = f"http://127.0.0.1:{server.server_port}"

        class LocalPublisherPolicy(SafeRemoteUrlPolicy):
            def validate(self, url, **kwargs):
                assert url.startswith(base + "/")
                return ValidatedRemoteUrl(
                    url, "http", "127.0.0.1", server.server_port, ("127.0.0.1",)
                )

        landing = base + "/article"
        metadata = {
            "doi": DOI,
            "title": "Copernicus test",
            "abstract": "This study evaluates landscape responses across seasons.",
            "landing_page_url": landing,
        }
        monkeypatch.setattr(
            resolution,
            "resolve_paper",
            lambda query, **_: ResolvedQuery(
                query=query,
                query_kind="doi",
                doi=DOI,
                landing_url=landing,
                provider_hint="copernicus",
                confidence=1.0,
                candidates=[],
            ),
        )
        monkeypatch.setattr(
            fulltext,
            "fetch_metadata_for_resolved_query",
            lambda *args, **kwargs: (metadata, "copernicus", []),
        )
        monkeypatch.setattr(copernicus, "_candidate_urls", lambda *args, **kwargs: [])
        monkeypatch.setattr(
            copernicus.CopernicusClient, "_resolve_landing_url", lambda *args: landing
        )
        monkeypatch.setattr(copernicus, "_FULLTEXT_BUDGET_SECONDS", budget)
        transport = HttpTransport(
            options=HttpTransportOptions(remote_url_policy=LocalPublisherPolicy())
        )
        client = copernicus.CopernicusClient(transport, {})
        try:
            with RuntimeContext(
                env={},
                transport=transport,
                clients={"copernicus": client},
                download_dir=tmp_path,
                asset_profile="none",
            ) as runtime:
                started = time.monotonic()
                envelope = service.fetch_paper(
                    DOI,
                    strategy=FetchStrategy(
                        allow_metadata_only_fallback=True, asset_profile="none"
                    ),
                    context=runtime,
                )
                elapsed = time.monotonic() - started
        finally:
            transport.close()
            server.shutdown()
            worker.join(timeout=3)

    assert calls == ["/article", "/article.xml", *pdf_calls]
    acceptance = evaluate_fetch_acceptance(envelope, asset_profile="none")
    if mode == "success":
        assert acceptance.content.has_fulltext
    else:
        assert budget - 0.08 <= elapsed < budget + 0.40
        assert acceptance.content.has_abstract
        assert not acceptance.content.has_fulltext
        timeout = next(
            event
            for event in envelope.article.trace
            if event.code == "pdf_fallback_timeout"
        )
        assert 0 < timeout.duration_ms < budget * 1000

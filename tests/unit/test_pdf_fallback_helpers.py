from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

import pytest

from paper_fetch.providers import (
    _pdf_browser,
    _pdf_candidates,
    _pdf_common,
    _pdf_diagnostics,
    _pdf_http,
    _pdf_request,
    _pdf_response,
    _springer_pdf,
)
from paper_fetch.providers.browser_runtime import types as browser_types
from paper_fetch.providers.browser_runtime.types import BrowserWarmResult
from paper_fetch.providers.browser_workflow import pdf_fallback as browser_pdf_fallback
from paper_fetch.runtime import RuntimeContext
from tests.support._browser_workflow_deps import browser_workflow_deps
from tests.support._paper_fetch_support import (
    RecordingTransport,
    build_pdf_bytes,
    fulltext_pdf_bytes,
)


def _browser_config(artifact_dir: Path) -> browser_types.BrowserRuntimeConfig:
    return browser_types.BrowserRuntimeConfig(
        provider="unit",
        doi="10.0000/unit",
        artifact_dir=artifact_dir,
        headless=True,
        user_agent=None,
    )


class PdfFallbackHelperTests(unittest.TestCase):
    def setUp(self) -> None:
        _pdf_common._clear_pdf_markdown_render_cache()

        # Unit contracts mock the process boundary; real isolation lives in integration.
        def render(path, *, image_dir=None, mode="default"):
            if mode == "transparent":
                return _pdf_common._render_transparent_pdf_markdown_in_process(path)
            return _pdf_common._render_default_pdf_markdown_in_process(
                path, image_dir=image_dir
            )

        patcher = mock.patch.object(
            _pdf_common, "_render_pdf_in_subprocess", side_effect=render
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        _pdf_common._clear_pdf_markdown_render_cache()

    def test_seeded_browser_pdf_payload_uses_lightweight_warm_and_skips_seed_when_cookie_seeded(
        self,
    ) -> None:
        pdf_url = "https://example.test/article.pdf"
        article_url = "https://example.test/article"
        warmed_seed = {
            "browser_cookies": [
                {
                    "name": "sessionid",
                    "value": "warm",
                    "domain": ".example.test",
                    "path": "/",
                }
            ],
            "browser_user_agent": "UnitTest/1.0",
            "browser_final_url": article_url,
        }
        mocked_warm = mock.Mock(
            return_value=BrowserWarmResult(
                seed=warmed_seed,
                changed=True,
                accepted=True,
            )
        )
        mocked_fetch_pdf = mock.Mock(
            return_value=_pdf_common.PdfFetchResult(
                source_url=pdf_url,
                final_url=pdf_url,
                pdf_bytes=b"%PDF-1.7 browser",
                markdown_text="# PDF\n\nBody",
                suggested_filename="article.pdf",
            )
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            runtime = types.SimpleNamespace(
                backend="solverr",
                artifact_dir=Path(tmpdir),
                headless=True,
                user_agent="UnitTest/1.0",
                storage_state_path=None,
                profile_dir=None,
                user_data_dir=None,
            )
            payload = browser_pdf_fallback.fetch_seeded_browser_pdf_payload(
                provider="wiley",
                doi="10.1000/example",
                runtime=runtime,
                pdf_candidates=[pdf_url],
                html_candidates=[article_url],
                landing_page_url=article_url,
                browser_context_seed={},
                html_failure_reason="html_blocked",
                html_failure_message="HTML blocked",
                html_failure_diagnostics={
                    "browser_failure": {
                        "stage": "browser_runtime_prepare",
                        "code": "browser_runtime_prepare_failed",
                    }
                },
                deps=browser_workflow_deps(
                    warm_browser_context=mocked_warm,
                    fetch_pdf_with_browser=mocked_fetch_pdf,
                ),
            )

        self.assertEqual(payload.content.route_kind, "pdf_fallback")
        self.assertEqual(
            payload.content.diagnostics["html_failure"]["browser_failure"]["stage"],
            "browser_runtime_prepare",
        )
        self.assertEqual(payload.trace[0].code, "html_blocked")
        self.assertEqual(payload.trace[0].message, "HTML blocked")
        mocked_warm.assert_called_once()
        self.assertTrue(mocked_warm.call_args.kwargs["lightweight"])
        mocked_fetch_pdf.assert_called_once()
        self.assertEqual(mocked_fetch_pdf.call_args.kwargs["referer"], article_url)
        self.assertIsNone(mocked_fetch_pdf.call_args.kwargs["seed_urls"])
        self.assertEqual(
            mocked_fetch_pdf.call_args.kwargs["browser_cookies"],
            warmed_seed["browser_cookies"],
        )

    @mock.patch(
        "paper_fetch.providers._pdf_common._render_default_pdf_markdown",
        new=lambda *a, **k: "Mock converter output. " * 120,
    )
    def test_pdf_browser_owned_download_url_uses_saved_bytes_without_direct_replay(
        self,
    ) -> None:
        pdf_url = "https://example.org/article.pdf"
        pdf_bytes = fulltext_pdf_bytes()

        class FakeDownload:
            url = ""
            suggested_filename = "article.pdf"

            def save_as(self, path: str) -> None:
                Path(path).write_bytes(pdf_bytes)

        class FakeDownloadInfo:
            value = FakeDownload()

            def __enter__(self):
                return self

            def __exit__(self, *_args: object) -> None:
                return None

        class FakePage:
            url = "https://example.org/landing"

            def expect_download(self, *, timeout: int):
                del timeout
                return FakeDownloadInfo()

            def goto(self, url: str, **_kwargs: object) -> object:
                del url
                return object()

        class FakeContext:
            def route(self, pattern: str, handler: object) -> None:
                self.route_registration = (pattern, handler)

            def new_page(self) -> FakePage:
                return FakePage()

            def close(self) -> None:
                return None

        for unsafe_download_url in (
            "blob:https://example.org/private-browser-payload",
            "data:application/pdf;base64,JVBERg==",
        ):
            with self.subTest(download_url=unsafe_download_url):
                FakeDownload.url = unsafe_download_url
                manager = mock.Mock()
                with tempfile.TemporaryDirectory() as tmpdir:
                    with (
                        mock.patch.object(
                            _pdf_browser,
                            "_open_pdf_browser_context",
                            return_value=(manager, FakeContext()),
                        ),
                        mock.patch.object(
                            _pdf_browser,
                            "fetch_pdf_over_http",
                            side_effect=_pdf_common.PdfFetchFailure(
                                "unsafe_url", "direct transport rejected URL"
                            ),
                        ) as mocked_direct,
                    ):
                        result = _pdf_browser.fetch_pdf_with_browser(
                            [pdf_url],
                            artifact_dir=Path(tmpdir),
                            browser_config=_browser_config(Path(tmpdir)),
                        )

                self.assertEqual(result.pdf_bytes, pdf_bytes)
                mocked_direct.assert_not_called()

    def test_seeded_browser_pdf_fallback_tries_browser_like_http_first(self) -> None:
        pdf_url = "https://pubs.acs.org/doi/pdf/10.1021/example"
        seed_url = "https://pubs.acs.org/doi/10.1021/example"
        expected = _pdf_common.PdfFetchResult(
            source_url=pdf_url,
            final_url=pdf_url,
            pdf_bytes=b"%PDF-1.7 acs",
            markdown_text="# Example\n\n## Results\n\nBody text",
            suggested_filename="article.pdf",
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                mock.patch.object(
                    _pdf_browser,
                    "fetch_pdf_over_http",
                    return_value=expected,
                ) as mocked_http,
                mock.patch.object(
                    _pdf_browser,
                    "_open_pdf_browser_context",
                    side_effect=AssertionError(
                        "seeded direct PDF should not launch browser"
                    ),
                ),
            ):
                result = _pdf_browser.fetch_pdf_with_browser(
                    [pdf_url],
                    artifact_dir=Path(tmpdir),
                    seed_urls=[seed_url],
                    browser_config=_browser_config(Path(tmpdir)),
                )

        self.assertIs(result, expected)
        _, attempted_urls = mocked_http.call_args.args[:2]
        self.assertEqual(attempted_urls, [pdf_url])
        headers = mocked_http.call_args.kwargs["headers"]
        self.assertIn("Chrome/", headers["User-Agent"])
        self.assertEqual(headers["Referer"], seed_url)
        self.assertEqual(headers["Sec-Fetch-Site"], "same-origin")
        self.assertEqual(headers["Sec-Fetch-Mode"], "navigate")
        self.assertEqual(headers["Sec-Fetch-Dest"], "document")
        self.assertNotIn("seed_urls", mocked_http.call_args.kwargs)

    def test_extract_pdf_candidate_urls_from_html_finds_meta_and_download_links(
        self,
    ) -> None:
        html = """
        <html><head>
          <meta name="citation_pdf_url" content="/article.pdf" />
        </head><body>
          <a href="/download?id=1">Download PDF</a>
          <a href="/content/pdfft?download=true">View PDF</a>
        </body></html>
        """

        candidates = _pdf_candidates.extract_pdf_candidate_urls_from_html(
            html, "https://example.org/articles/test"
        )

        self.assertEqual(
            candidates,
            [
                "https://example.org/article.pdf",
                "https://example.org/download?id=1",
                "https://example.org/content/pdfft?download=true",
            ],
        )

    def test_browser_pdf_viewer_response_uses_navigation_body_bytes(
        self,
    ) -> None:
        pdf_bytes = fulltext_pdf_bytes()
        expected = _pdf_common.PdfFetchResult(
            source_url="https://example.org/doi/pdf/10.1146/example",
            final_url="https://example.org/docserver/fulltext/example.pdf?token=1",
            pdf_bytes=pdf_bytes,
            markdown_text="# Example\n\nBody",
            suggested_filename="article.pdf",
        )

        class FakeNavigationResponse:
            headers = {
                "content-type": "application/pdf",
                "content-disposition": 'inline; filename="article.pdf"',
            }

            def body(self) -> bytes:
                return pdf_bytes

        class FakeRequestResponse:
            status = 200
            headers = {
                "content-type": "application/pdf",
                "content-disposition": 'inline; filename="article.pdf"',
            }

            def body(self) -> bytes:
                raise AssertionError("request-context body must not be read")

        class FakeRequestContext:
            def __init__(self) -> None:
                self.urls: list[str] = []

            def get(self, url: str, **_kwargs: object) -> FakeRequestResponse:
                self.urls.append(url)
                return FakeRequestResponse()

        request_context = FakeRequestContext()
        page = types.SimpleNamespace(
            context=types.SimpleNamespace(request=request_context)
        )
        with mock.patch.object(
            _pdf_response,
            "pdf_fetch_result_from_bytes",
            return_value=expected,
        ) as mocked_from_bytes:
            result = _pdf_response._response_to_pdf_result(
                FakeNavigationResponse(),
                artifact_dir=Path("/tmp/pdf"),
                source_url="https://example.org/doi/pdf/10.1146/example",
                final_url="https://example.org/docserver/fulltext/example.pdf?token=1",
                page=page,
            )

        self.assertEqual(result, expected)
        self.assertEqual(request_context.urls, [])
        self.assertEqual(mocked_from_bytes.call_args.kwargs["pdf_bytes"], pdf_bytes)

    @mock.patch(
        "paper_fetch.providers._pdf_common._render_default_pdf_markdown",
        new=lambda *a, **k: "Mock converter output. " * 120,
    )
    def test_credentialed_pdf_cross_origin_uses_native_browser_context(
        self,
    ) -> None:
        seed_url = "https://publisher.example/article"
        pdf_url = "https://cdn.example/file.pdf"

        download = mock.Mock(url=pdf_url)
        download_info = mock.MagicMock()
        download_info.__enter__.return_value = download_info
        download_info.value = download
        page = mock.Mock(url=pdf_url)
        page.expect_download.return_value = download_info
        page.goto.return_value = object()
        browser_context = mock.Mock()
        browser_context.new_page.return_value = page
        browser_context.cookies.return_value = []
        manager = mock.Mock()
        pdf_bytes = fulltext_pdf_bytes()
        download.suggested_filename = "file.pdf"
        download.save_as.side_effect = lambda path: Path(path).write_bytes(pdf_bytes)

        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                mock.patch.object(
                    _pdf_browser,
                    "fetch_pdf_over_http",
                    side_effect=[
                        _pdf_common.PdfFetchFailure(
                            "pdf_download_failed", "force browser path"
                        ),
                    ],
                ) as mocked_direct,
                mock.patch.object(
                    _pdf_browser,
                    "_open_pdf_browser_context",
                    return_value=(manager, browser_context),
                ),
            ):
                result = _pdf_browser.fetch_pdf_with_browser(
                    [pdf_url],
                    artifact_dir=Path(tmpdir),
                    seed_urls=[seed_url],
                    browser_cookies=[
                        {
                            "name": "session",
                            "value": "private",
                            "domain": ".publisher.example",
                            "path": "/",
                        }
                    ],
                    browser_config=_pdf_browser.BrowserRuntimeConfig(
                        provider="unit",
                        doi="10.0000/unit",
                        artifact_dir=Path(tmpdir),
                        headless=True,
                        user_agent=None,
                    ),
                )

        self.assertEqual(result.final_url, pdf_url)
        self.assertEqual(result.pdf_bytes, pdf_bytes)
        mocked_direct.assert_called_once()
        browser_context.route.assert_not_called()
        browser_context.add_cookies.assert_called_once()
        page.goto.assert_any_call(
            pdf_url,
            wait_until="domcontentloaded",
            timeout=120000,
        )

    def test_extract_pdf_candidate_urls_from_html_finds_iframe_pdf_sources(
        self,
    ) -> None:
        html = """
        <html><body>
          <iframe src="/viewer.html?file=/doi/pdfdirect/10.1111/test" type="application/pdf"></iframe>
        </body></html>
        """

        candidates = _pdf_candidates.extract_pdf_candidate_urls_from_html(
            html,
            "https://example.org/articles/test",
        )

        self.assertIn(
            "https://example.org/viewer.html?file=/doi/pdfdirect/10.1111/test",
            candidates,
        )
        self.assertIn("https://example.org/doi/pdfdirect/10.1111/test", candidates)

    def test_pdf_url_token_groups_document_shared_and_route_specific_semantics(
        self,
    ) -> None:
        for token in _pdf_candidates.PDF_URL_COMMON_TOKENS:
            self.assertIn(token, _pdf_candidates.PDF_HREF_TOKENS)
            self.assertIn(token, _pdf_candidates.BROWSER_WORKFLOW_PDF_URL_TOKENS)

        self.assertIn("/pdfft", _pdf_candidates.PDF_HREF_TOKENS)
        self.assertNotIn("/pdfft", _pdf_candidates.BROWSER_WORKFLOW_PDF_URL_TOKENS)
        self.assertIn("/fullpdf", _pdf_candidates.BROWSER_WORKFLOW_PDF_URL_TOKENS)

    def test_rule_based_pdf_candidates_cover_springer(self) -> None:
        springer_candidates = _springer_pdf.build_springer_pdf_candidates(
            "10.1038/example",
            {
                "landing_page_url": "https://www.nature.com/articles/example",
                "fulltext_links": [],
            },
            html_text="<html></html>",
            source_url="https://www.nature.com/articles/example",
        )

        self.assertIn(
            "https://www.nature.com/articles/example.pdf", springer_candidates
        )
        self.assertIn(
            "https://link.springer.com/content/pdf/10.1038%2Fexample.pdf",
            springer_candidates,
        )

    def test_springer_pdf_candidates_preserve_snapshot_order(self) -> None:
        candidates = _springer_pdf.build_springer_pdf_candidates(
            "10.1038/example",
            {
                "landing_page_url": "https://www.nature.com/articles/example",
                "fulltext_links": [
                    {
                        "url": "https://metadata.example/article.pdf",
                        "content_type": "application/pdf",
                    }
                ],
            },
            html_text="""
            <html><head>
              <meta name="citation_pdf_url" content="/articles/example.pdf" />
            </head><body>
              <a href="/content/pdf/10.1038/example.pdf">Download PDF</a>
            </body></html>
            """,
            source_url="https://www.nature.com/articles/example",
        )

        self.assertEqual(
            candidates,
            [
                "https://metadata.example/article.pdf",
                "https://www.nature.com/articles/example.pdf",
                "https://www.nature.com/content/pdf/10.1038/example.pdf",
                "https://link.springer.com/content/pdf/10.1038%2Fexample.pdf",
            ],
        )

    def test_fetch_pdf_over_http_skips_non_pdf_payloads(self) -> None:
        first_url = "https://example.org/not-pdf"
        second_url = "https://example.org/article.pdf"
        transport = RecordingTransport(
            {
                ("GET", first_url): {
                    "status_code": 200,
                    "headers": {"content-type": "text/html"},
                    "body": b"<html>Not a PDF</html>",
                    "url": first_url,
                },
                ("GET", second_url): {
                    "status_code": 200,
                    "headers": {"content-type": "application/pdf"},
                    "body": b"%PDF-1.7 second",
                    "url": second_url,
                },
            }
        )

        with mock.patch.object(
            _pdf_response,
            "pdf_fetch_result_from_bytes",
            return_value=_pdf_common.PdfFetchResult(
                source_url=second_url,
                final_url=second_url,
                pdf_bytes=b"%PDF-1.7 second",
                markdown_text="# Example\n\n## Results\n\nBody text",
                suggested_filename="article.pdf",
            ),
        ):
            result = _pdf_http.fetch_pdf_over_http(transport, [first_url, second_url])

        self.assertEqual(result.source_url, second_url)
        self.assertEqual(len(transport.calls), 2)
        self.assertIn(
            "application/pdf", str(transport.calls[0]["headers"].get("Accept"))
        )

    def test_fetch_pdf_over_http_uses_decreasing_request_deadline_budget(self) -> None:
        first_url = "https://example.org/not-pdf"
        second_url = "https://example.org/article.pdf"
        transport = RecordingTransport(
            {
                ("GET", first_url): {
                    "status_code": 200,
                    "headers": {"content-type": "text/html"},
                    "body": b"<html>Not a PDF</html>",
                    "url": first_url,
                },
                ("GET", second_url): {
                    "status_code": 200,
                    "headers": {"content-type": "application/pdf"},
                    "body": b"%PDF-1.7 second",
                    "url": second_url,
                },
            }
        )
        clock = [0.0]

        def monotonic() -> float:
            clock[0] += 0.5
            return clock[0]

        with (
            mock.patch.object(_pdf_browser.time, "monotonic", side_effect=monotonic),
            mock.patch.object(
                _pdf_response,
                "pdf_fetch_result_from_bytes",
                return_value=_pdf_common.PdfFetchResult(
                    source_url=second_url,
                    final_url=second_url,
                    pdf_bytes=b"%PDF-1.7 second",
                    markdown_text="# Example\n\nBody",
                ),
            ),
        ):
            _pdf_http.fetch_pdf_over_http(
                transport,
                [first_url, second_url],
                request=_pdf_request.PdfRequestContext(timeout_seconds=10),
            )

        self.assertEqual(len(transport.calls), 2)
        self.assertGreater(
            int(transport.calls[0]["timeout"]),
            int(transport.calls[1]["timeout"]),
        )

    def test_fetch_pdf_over_http_stops_candidates_after_request_deadline(self) -> None:
        first_url = "https://example.org/not-pdf"
        second_url = "https://example.org/never-attempted.pdf"
        transport = RecordingTransport(
            {
                ("GET", first_url): {
                    "status_code": 200,
                    "headers": {"content-type": "text/html"},
                    "body": b"<html>Not a PDF</html>",
                    "url": first_url,
                },
            }
        )
        clock = [0.0]

        def monotonic() -> float:
            clock[0] += 1.0
            return clock[0]

        with (
            mock.patch.object(_pdf_browser.time, "monotonic", side_effect=monotonic),
            self.assertRaises(_pdf_common.PdfFetchFailure) as ctx,
        ):
            _pdf_http.fetch_pdf_over_http(
                transport,
                [first_url, second_url],
                request=_pdf_request.PdfRequestContext(timeout_seconds=2),
            )

        self.assertEqual(ctx.exception.kind, "pdf_fallback_timeout")
        self.assertEqual(len(transport.calls), 1)

    def test_fetch_pdf_over_http_records_non_pdf_html_diagnostics_and_artifact(
        self,
    ) -> None:
        pdf_url = "https://example.org/stamp/stamp.jsp?arnumber=123"
        html = b"""
        <html>
          <head><title>IEEE Xplore Full-Text PDF</title></head>
          <body><script>window.location = '/stampPDF/getPDF.jsp?arnumber=123';</script>Please wait.</body>
        </html>
        """
        transport = RecordingTransport(
            {
                ("GET", pdf_url): {
                    "status_code": 200,
                    "headers": {"content-type": "text/html; charset=utf-8"},
                    "body": html,
                    "url": pdf_url,
                },
            }
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            with self.assertRaises(_pdf_common.PdfFetchFailure) as ctx:
                _pdf_http.fetch_pdf_over_http(
                    transport,
                    [pdf_url],
                    artifact_dir=Path(tmpdir),
                )

            failure_html = Path(tmpdir) / "pdf.failure.html"
            self.assertTrue(failure_html.is_file())
            self.assertIn(
                "IEEE Xplore Full-Text PDF", failure_html.read_text(encoding="utf-8")
            )

        self.assertEqual(ctx.exception.kind, "downloaded_file_not_pdf")
        details = ctx.exception.details
        self.assertEqual(
            details["candidate_url"], "https://example.org/stamp/stamp.jsp"
        )
        self.assertEqual(details["final_url"], "https://example.org/stamp/stamp.jsp")
        self.assertEqual(details["host"], "example.org")
        self.assertEqual(details["path"], "/stamp/stamp.jsp")
        self.assertNotIn("arnumber=123", json.dumps(details))
        self.assertEqual(details["status"], 200)
        self.assertEqual(details["content_type"], "text/html; charset=utf-8")
        self.assertEqual(details["title_snippet"], "IEEE Xplore Full-Text PDF")
        self.assertIn("Please wait", details["body_snippet"])
        self.assertEqual(details["reason"], "non_pdf_html")

    def test_pdf_failure_diagnostics_redact_signed_urls_and_keep_attempt_artifacts(
        self,
    ) -> None:
        first_url = "https://cdn.example.org/first?X-Amz-Signature=secret-one&token=one"
        second_url = (
            "https://cdn.example.org/second?X-Amz-Signature=secret-two&token=two"
        )
        transport = RecordingTransport(
            {
                ("GET", first_url): {
                    "status_code": 200,
                    "headers": {"content-type": "text/html"},
                    "body": b"<html><body>first failure</body></html>",
                    "url": first_url,
                },
                ("GET", second_url): {
                    "status_code": 200,
                    "headers": {"content-type": "text/html"},
                    "body": b"<html><body>second failure</body></html>",
                    "url": second_url,
                },
            }
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            with self.assertRaises(_pdf_common.PdfFetchFailure) as ctx:
                _pdf_http.fetch_pdf_over_http(
                    transport,
                    [first_url, second_url],
                    artifact_dir=Path(tmpdir),
                )

            first_artifact = Path(tmpdir) / "pdf.failure.01.html"
            second_artifact = Path(tmpdir) / "pdf.failure.02.html"
            self.assertIn("first failure", first_artifact.read_text())
            self.assertIn("second failure", second_artifact.read_text())
            self.assertLessEqual(
                len(list(Path(tmpdir).glob("pdf.failure.*.html"))),
                _pdf_diagnostics.MAX_PDF_FAILURE_ARTIFACTS,
            )

        diagnostics = json.dumps(ctx.exception.details)
        self.assertNotIn("secret-one", diagnostics)
        self.assertNotIn("secret-two", diagnostics)
        self.assertNotIn("token=two", diagnostics)
        self.assertEqual(
            ctx.exception.details["candidate_url"],
            "https://cdn.example.org/second",
        )

    def test_fetch_pdf_over_http_retries_after_empty_markdown(self) -> None:
        first_url = "https://example.org/empty.pdf"
        second_url = "https://example.org/article.pdf"
        transport = RecordingTransport(
            {
                ("GET", first_url): {
                    "status_code": 200,
                    "headers": {"content-type": "application/pdf"},
                    "body": b"%PDF-1.7 first",
                    "url": first_url,
                },
                ("GET", second_url): {
                    "status_code": 200,
                    "headers": {"content-type": "application/pdf"},
                    "body": b"%PDF-1.7 second",
                    "url": second_url,
                },
            }
        )

        with mock.patch.object(
            _pdf_response,
            "pdf_fetch_result_from_bytes",
            side_effect=[
                _pdf_common.PdfFetchFailure(
                    "empty_pdf_markdown", "PDF fallback produced empty Markdown."
                ),
                _pdf_common.PdfFetchResult(
                    source_url=second_url,
                    final_url=second_url,
                    pdf_bytes=b"%PDF-1.7 second",
                    markdown_text="# Example\n\n## Results\n\nBody text",
                    suggested_filename="article.pdf",
                ),
            ],
        ):
            result = _pdf_http.fetch_pdf_over_http(transport, [first_url, second_url])

        self.assertEqual(result.source_url, second_url)
        self.assertEqual(len(transport.calls), 2)

    def test_pdf_fetch_result_allows_pdf_only_when_markdown_render_fails(self) -> None:
        pdf_url = "https://example.org/scanned.pdf"
        pdf_payload = fulltext_pdf_bytes()

        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch.object(
                _pdf_common,
                "render_pdf_markdown_result",
                side_effect=_pdf_common.PdfFetchFailure(
                    "insufficient_pdf_markdown",
                    "PDF text extraction did not produce enough usable Markdown.",
                ),
            ):
                result = _pdf_common.pdf_fetch_result_from_bytes(
                    artifact_dir=Path(tmpdir),
                    source_url=pdf_url,
                    final_url=pdf_url,
                    pdf_bytes=pdf_payload,
                    suggested_filename="scanned.pdf",
                    allow_pdf_only=True,
                )

            self.assertTrue(list(Path(tmpdir).glob("*.pdf")))

        self.assertEqual(result.markdown_text, "")
        self.assertEqual(result.pdf_bytes, pdf_payload)
        self.assertIn(_pdf_common.PDF_ONLY_MARKDOWN_WARNING, result.warnings)

    def test_pdf_only_mode_rejects_magic_prefix_without_valid_pdf_structure(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            with self.assertRaises(_pdf_common.PdfFetchFailure) as raised:
                _pdf_common.pdf_fetch_result_from_bytes(
                    artifact_dir=Path(tmpdir),
                    source_url="https://example.org/broken.pdf",
                    final_url="https://example.org/broken.pdf",
                    pdf_bytes=b"%PDF-1.7 not actually a PDF",
                    allow_pdf_only=True,
                )

        self.assertEqual(raised.exception.kind, "invalid_pdf_structure")

    def test_pdf_identity_mismatch_continues_to_next_candidate(self) -> None:
        wrong_url = "https://example.org/wrong.pdf"
        right_url = "https://example.org/right.pdf"
        transport = RecordingTransport(
            {
                ("GET", wrong_url): {
                    "status_code": 200,
                    "headers": {"content-type": "application/pdf"},
                    "body": build_pdf_bytes(
                        ["Wrong article", "doi:10.1000/wrong", "Body text"]
                    ),
                    "url": wrong_url,
                },
                ("GET", right_url): {
                    "status_code": 200,
                    "headers": {"content-type": "application/pdf"},
                    "body": build_pdf_bytes(
                        ["Expected article", "doi:10.1000/right", "Body text"]
                    ),
                    "url": right_url,
                },
            }
        )
        rendered = _pdf_common.PdfMarkdownRenderResult(
            markdown_text="# Expected article\n\n" + ("body text " * 140),
        )

        with mock.patch.object(
            _pdf_common,
            "_render_pdf_markdown_result_with_cache",
            return_value=(rendered, "miss"),
        ):
            result = _pdf_http.fetch_pdf_over_http(
                transport,
                [wrong_url, right_url],
                request=_pdf_request.PdfRequestContext(
                    expected_identity={"doi": "10.1000/right"}
                ),
            )

        self.assertEqual(result.source_url, right_url)
        self.assertEqual(
            [call["url"] for call in transport.calls], [wrong_url, right_url]
        )

    def test_render_pdf_markdown_uses_default_when_markdown_is_usable(self) -> None:
        pdf_path = Path("article.pdf")
        default_markdown = "# Example\n\n" + ("body text " * 140)

        with (
            mock.patch.object(
                _pdf_common,
                "_render_default_pdf_markdown",
                return_value=default_markdown,
            ),
            mock.patch.object(_pdf_common, "_pdf_text_layer_stats") as mocked_stats,
            mock.patch.object(
                _pdf_common, "_render_transparent_pdf_markdown"
            ) as mocked_transparent,
        ):
            result = _pdf_common.render_pdf_markdown_result(pdf_path).markdown_text

        self.assertEqual(result, default_markdown)
        mocked_stats.assert_not_called()
        mocked_transparent.assert_not_called()

    def test_default_pdf_markdown_prepares_tessdata_with_explicit_decoding(
        self,
    ) -> None:
        calls: list[dict[str, object]] = []
        render_attempts = 0

        def fake_run(*args, **kwargs):
            calls.append(dict(kwargs))
            return mock.Mock(
                returncode=0,
                stdout=f'List of available languages in "{tmpdir}"\neng\n',
                stderr="",
            )

        def fake_to_markdown(path: str) -> str:
            nonlocal render_attempts
            self.assertEqual(path, "sample.pdf")
            render_attempts += 1
            if render_attempts == 1:
                raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid")
            return "## Results\n\nExtracted PDF body."

        fake_pymupdf4llm = types.SimpleNamespace(to_markdown=fake_to_markdown)

        _pdf_common._prepare_tessdata_environment.cache_clear()
        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                mock.patch.dict(os.environ, {"TESSDATA_PREFIX": ""}, clear=False),
                mock.patch.dict(sys.modules, {"pymupdf4llm": fake_pymupdf4llm}),
                mock.patch.object(_pdf_common.subprocess, "run", side_effect=fake_run),
            ):
                result = _pdf_common._render_default_pdf_markdown(Path("sample.pdf"))

        self.assertEqual(result, "## Results\n\nExtracted PDF body.")
        self.assertEqual(render_attempts, 2)
        self.assertEqual(calls[0]["errors"], "replace")
        self.assertEqual(calls[0]["encoding"], "utf-8")

    def test_default_pdf_markdown_renders_concurrently(self) -> None:
        entered = threading.Barrier(2)

        def fake_to_markdown(path: str) -> str:
            self.assertEqual(path, "sample.pdf")
            entered.wait(timeout=5)
            return "# Example\n\n" + ("concurrent body " * 140)

        fake_pymupdf4llm = types.SimpleNamespace(to_markdown=fake_to_markdown)
        result_holder: list[str] = []

        with (
            mock.patch.dict(sys.modules, {"pymupdf4llm": fake_pymupdf4llm}),
            mock.patch.object(
                _pdf_common, "_prepare_tessdata_environment", return_value=None
            ),
        ):
            workers = [
                threading.Thread(
                    target=lambda: result_holder.append(
                        _pdf_common._render_default_pdf_markdown(Path("sample.pdf"))
                    )
                )
                for _ in range(2)
            ]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(timeout=5)

        self.assertTrue(all(not worker.is_alive() for worker in workers))
        self.assertEqual(len(result_holder), 2)

    def test_render_pdf_markdown_result_does_not_write_images_for_asset_profile_none(
        self,
    ) -> None:
        calls: list[dict[str, object]] = []

        def fake_to_markdown(path: str, **kwargs) -> str:
            self.assertEqual(path, "paper.pdf")
            calls.append(dict(kwargs))
            return "# Example\n\n" + ("body text " * 140)

        fake_pymupdf4llm = types.SimpleNamespace(to_markdown=fake_to_markdown)

        with (
            tempfile.TemporaryDirectory() as tmpdir,
            mock.patch.dict(sys.modules, {"pymupdf4llm": fake_pymupdf4llm}),
            mock.patch.object(
                _pdf_common, "_prepare_tessdata_environment", return_value=None
            ),
        ):
            result = _pdf_common.render_pdf_markdown_result(
                Path("paper.pdf"),
                asset_profile="none",
                asset_output_dir=Path(tmpdir),
                source_url="https://example.org/paper.pdf",
            )

        self.assertEqual(calls, [{}])
        self.assertEqual(result.assets, [])

    def test_pdf_fetch_result_from_bytes_reuses_cached_markdown_for_same_pdf(
        self,
    ) -> None:
        calls: list[str] = []

        def fake_to_markdown(path: str, **kwargs) -> str:
            calls.append(path)
            self.assertEqual(kwargs, {})
            return "# Example\n\n" + ("cached body text " * 140)

        fake_pymupdf4llm = types.SimpleNamespace(to_markdown=fake_to_markdown)
        pdf_bytes = b"%PDF-1.7 cached bytes"

        with (
            mock.patch.dict(sys.modules, {"pymupdf4llm": fake_pymupdf4llm}),
            mock.patch.object(_pdf_common, "_pdf_page_count", return_value=3),
            mock.patch.object(
                _pdf_common, "_prepare_tessdata_environment", return_value=None
            ),
        ):
            first = _pdf_common.pdf_fetch_result_from_bytes(
                artifact_dir=None,
                source_url="https://example.org/one.pdf",
                final_url="https://example.org/one.pdf",
                pdf_bytes=pdf_bytes,
                suggested_filename="one.pdf",
            )
            second = _pdf_common.pdf_fetch_result_from_bytes(
                artifact_dir=None,
                source_url="https://example.org/two.pdf",
                final_url="https://example.org/two.pdf",
                pdf_bytes=pdf_bytes,
                suggested_filename="two.pdf",
            )

        self.assertEqual(len(calls), 1)
        self.assertEqual(first.markdown_text, second.markdown_text)
        self.assertEqual(first.diagnostics["pdf_markdown_cache"]["status"], "miss")
        self.assertEqual(second.diagnostics["pdf_markdown_cache"]["status"], "hit")
        self.assertEqual(second.diagnostics["pdf_pages"], 3)
        self.assertEqual(second.diagnostics["pdf_bytes"], len(pdf_bytes))

    def test_pdf_fetch_result_from_bytes_rejects_pdf_larger_than_guard(self) -> None:
        with (
            mock.patch.dict(os.environ, {"PAPER_FETCH_PDF_MAX_BYTES": "8"}),
            mock.patch.object(
                _pdf_common, "render_pdf_markdown_result"
            ) as mocked_render,
        ):
            with self.assertRaises(_pdf_common.PdfFetchFailure) as ctx:
                _pdf_common.pdf_fetch_result_from_bytes(
                    artifact_dir=None,
                    source_url="https://example.org/large.pdf",
                    final_url="https://example.org/large.pdf",
                    pdf_bytes=b"%PDF-1.7 large payload",
                )

        self.assertEqual(ctx.exception.kind, "pdf_too_large")
        self.assertEqual(ctx.exception.details["max_pdf_bytes"], 8)
        mocked_render.assert_not_called()

    def test_pdf_fetch_result_from_bytes_rejects_too_many_pages_before_render(
        self,
    ) -> None:
        with (
            mock.patch.dict(os.environ, {"PAPER_FETCH_PDF_MAX_PAGES": "2"}),
            mock.patch.object(_pdf_common, "_pdf_page_count", return_value=3),
            mock.patch.object(
                _pdf_common, "render_pdf_markdown_result"
            ) as mocked_render,
        ):
            with self.assertRaises(_pdf_common.PdfFetchFailure) as ctx:
                _pdf_common.pdf_fetch_result_from_bytes(
                    artifact_dir=None,
                    source_url="https://example.org/long.pdf",
                    final_url="https://example.org/long.pdf",
                    pdf_bytes=b"%PDF-1.7 long payload",
                )

        self.assertEqual(ctx.exception.kind, "pdf_too_many_pages")
        self.assertEqual(ctx.exception.details["pdf_pages"], 3)
        self.assertEqual(ctx.exception.details["max_pdf_pages"], 2)
        mocked_render.assert_not_called()

    def test_pdf_asset_output_dir_uses_doi_asset_dir_when_available(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "downloads"
            context = RuntimeContext(
                env={}, download_dir=output_dir, artifact_mode="markdown-assets"
            )

            self.assertEqual(
                _pdf_common.pdf_asset_output_dir(
                    context,
                    asset_profile="body",
                    doi="10.1016/test",
                ),
                output_dir / "10.1016_test_assets",
            )
            self.assertIsNone(
                _pdf_common.pdf_asset_output_dir(
                    context,
                    asset_profile="none",
                    doi="10.1016/test",
                )
            )

    def test_render_pdf_markdown_result_writes_doi_images_for_body_asset_profile(
        self,
    ) -> None:
        calls: list[dict[str, object]] = []

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir)
            image_dir = output_dir / "10.1234_test_assets"
            image_path = image_dir / "paper-0001-00.png"

            def fake_to_markdown(path: str, **kwargs) -> str:
                self.assertEqual(path, "paper.pdf")
                calls.append(dict(kwargs))
                image_dir.mkdir(parents=True, exist_ok=True)
                image_path.write_bytes(b"\x89PNG\r\n\x1a\n")
                return f"# Example\n\n![]({image_path})\n\n" + ("body text " * 140)

            fake_pymupdf4llm = types.SimpleNamespace(to_markdown=fake_to_markdown)

            with (
                mock.patch.dict(sys.modules, {"pymupdf4llm": fake_pymupdf4llm}),
                mock.patch.object(
                    _pdf_common,
                    "_prepare_tessdata_environment",
                    return_value=None,
                ),
            ):
                result = _pdf_common.render_pdf_markdown_result(
                    Path("paper.pdf"),
                    asset_profile="body",
                    asset_output_dir=image_dir,
                    source_url="https://example.org/paper.pdf",
                )

        self.assertEqual(calls[0]["write_images"], True)
        self.assertEqual(calls[0]["image_path"], str(image_dir))
        self.assertIn(
            "![](10.1234_test_assets/paper-0001-00.png)", result.markdown_text
        )
        self.assertEqual(len(result.assets), 1)
        self.assertEqual(result.assets[0]["kind"], "pdf_extracted_image")
        self.assertFalse(result.assets[0]["caption_bound"])
        self.assertEqual(result.assets[0]["source_alt"], "")
        self.assertEqual(result.assets[0]["section"], "body")
        self.assertEqual(result.assets[0]["render_state"], "inline")
        self.assertEqual(
            result.assets[0]["url"], "10.1234_test_assets/paper-0001-00.png"
        )
        self.assertEqual(result.assets[0]["path"], str(image_path))

    def test_pdf_fetch_result_from_bytes_does_not_keep_temp_images_without_asset_output_dir(
        self,
    ) -> None:
        calls: list[dict[str, object]] = []

        def fake_to_markdown(path: str, **kwargs) -> str:
            self.assertTrue(path.endswith(".pdf"))
            calls.append(dict(kwargs))
            return "# Example\n\n" + ("body text " * 140)

        fake_pymupdf4llm = types.SimpleNamespace(to_markdown=fake_to_markdown)

        with (
            mock.patch.dict(sys.modules, {"pymupdf4llm": fake_pymupdf4llm}),
            mock.patch.object(
                _pdf_common, "_prepare_tessdata_environment", return_value=None
            ),
        ):
            result = _pdf_common.pdf_fetch_result_from_bytes(
                artifact_dir=None,
                asset_profile="body",
                asset_output_dir=None,
                source_url="https://example.org/paper.pdf",
                final_url="https://example.org/paper.pdf",
                pdf_bytes=fulltext_pdf_bytes(),
                suggested_filename="paper.pdf",
            )

        self.assertEqual(calls, [{}])
        self.assertEqual(result.assets, [])

    def test_transparent_pdf_markdown_does_not_patch_subprocess(self) -> None:
        calls: list[dict[str, object]] = []

        def fake_run(*args, **kwargs):
            calls.append(dict(kwargs))
            return mock.Mock(returncode=1, stdout="", stderr="")

        def fake_to_markdown(path: str, *, ignore_alpha: bool, hdr_info: bool) -> str:
            self.assertEqual(path, "transparent.pdf")
            self.assertTrue(ignore_alpha)
            self.assertFalse(hdr_info)
            _pdf_common.subprocess.run(
                "where tesseract",
                shell=True,
                capture_output=True,
                text=True,
            )
            return "## Results\n\nTransparent PDF body."

        fake_pymupdf_rag = types.SimpleNamespace(to_markdown=fake_to_markdown)
        fake_pymupdf4llm = types.ModuleType("pymupdf4llm")
        fake_helpers = types.ModuleType("pymupdf4llm.helpers")
        fake_helpers.pymupdf_rag = fake_pymupdf_rag
        fake_pymupdf4llm.helpers = fake_helpers

        with (
            mock.patch.dict(
                sys.modules,
                {
                    "pymupdf4llm": fake_pymupdf4llm,
                    "pymupdf4llm.helpers": fake_helpers,
                    "pymupdf4llm.helpers.pymupdf_rag": fake_pymupdf_rag,
                },
            ),
            mock.patch.object(_pdf_common.subprocess, "run", side_effect=fake_run),
            mock.patch.object(
                _pdf_common, "_prepare_tessdata_environment", return_value=None
            ),
        ):
            result = _pdf_common._render_transparent_pdf_markdown(
                Path("transparent.pdf")
            )

        self.assertEqual(result, "## Results\n\nTransparent PDF body.")
        self.assertNotIn("errors", calls[0])

    def test_render_pdf_markdown_uses_transparent_fallback_for_license_footer(
        self,
    ) -> None:
        pdf_path = Path("legacy-ieee.pdf")
        default_markdown = "\n".join(
            [
                "Authorized licensed use limited to: Example University. "
                "Downloaded on January 1, 2026 from IEEE Xplore. Restrictions apply."
            ]
            * 3
        )
        legacy_markdown = "# Example\n\n" + ("transparent body text " * 260)

        with (
            mock.patch.object(
                _pdf_common,
                "_render_default_pdf_markdown",
                return_value=default_markdown,
            ),
            mock.patch.object(
                _pdf_common,
                "_pdf_text_layer_stats",
                return_value=_pdf_common._PdfTextLayerStats(
                    raw_words=900,
                    visible_words=45,
                    transparent_words=855,
                ),
            ),
            mock.patch.object(
                _pdf_common,
                "_render_transparent_pdf_markdown",
                return_value=legacy_markdown,
            ) as mocked_transparent,
        ):
            result = _pdf_common.render_pdf_markdown_result(pdf_path).markdown_text

        self.assertEqual(result, legacy_markdown)
        mocked_transparent.assert_called_once_with(pdf_path)

    def test_render_pdf_markdown_does_not_use_transparent_fallback_without_transparent_text(
        self,
    ) -> None:
        default_markdown = "# Example\n\n" + ("short body " * 20)

        with (
            mock.patch.object(
                _pdf_common,
                "_render_default_pdf_markdown",
                return_value=default_markdown,
            ),
            mock.patch.object(
                _pdf_common,
                "_pdf_text_layer_stats",
                return_value=_pdf_common._PdfTextLayerStats(
                    raw_words=42,
                    visible_words=42,
                    transparent_words=0,
                ),
            ),
            mock.patch.object(
                _pdf_common, "_render_transparent_pdf_markdown"
            ) as mocked_transparent,
        ):
            with self.assertRaises(_pdf_common.PdfFetchFailure) as ctx:
                _pdf_common.render_pdf_markdown_result(Path("short.pdf"))

        self.assertEqual(ctx.exception.kind, "insufficient_pdf_markdown")
        mocked_transparent.assert_not_called()

    def test_render_pdf_markdown_preserves_empty_result_without_transparent_text(
        self,
    ) -> None:
        with (
            mock.patch.object(
                _pdf_common, "_render_default_pdf_markdown", return_value=""
            ),
            mock.patch.object(
                _pdf_common,
                "_pdf_text_layer_stats",
                return_value=_pdf_common._PdfTextLayerStats(
                    raw_words=0,
                    visible_words=0,
                    transparent_words=0,
                ),
            ),
            mock.patch.object(
                _pdf_common, "_render_transparent_pdf_markdown"
            ) as mocked_transparent,
        ):
            result = _pdf_common.render_pdf_markdown_result(
                Path("empty.pdf")
            ).markdown_text

        self.assertEqual(result, "")
        mocked_transparent.assert_not_called()

    def test_render_pdf_markdown_rejects_bad_transparent_fallback_output(self) -> None:
        default_markdown = (
            "Authorized licensed use limited to: Example University. "
            "Downloaded on January 1, 2026 from IEEE Xplore. Restrictions apply."
        )
        legacy_markdown = "Authorized licensed use limited to: Example University. Restrictions apply."

        with (
            mock.patch.object(
                _pdf_common,
                "_render_default_pdf_markdown",
                return_value=default_markdown,
            ),
            mock.patch.object(
                _pdf_common,
                "_pdf_text_layer_stats",
                return_value=_pdf_common._PdfTextLayerStats(
                    raw_words=800,
                    visible_words=20,
                    transparent_words=780,
                ),
            ),
            mock.patch.object(
                _pdf_common,
                "_render_transparent_pdf_markdown",
                return_value=legacy_markdown,
            ),
        ):
            with self.assertRaises(_pdf_common.PdfFetchFailure) as ctx:
                _pdf_common.render_pdf_markdown_result(Path("legacy-ieee.pdf"))

        self.assertEqual(ctx.exception.kind, "insufficient_pdf_markdown")
        self.assertTrue(ctx.exception.details["legacy_license_only"])

    def test_fetch_pdf_over_http_retries_after_insufficient_markdown(self) -> None:
        first_url = "https://example.org/insufficient.pdf"
        second_url = "https://example.org/article.pdf"
        transport = RecordingTransport(
            {
                ("GET", first_url): {
                    "status_code": 200,
                    "headers": {"content-type": "application/pdf"},
                    "body": b"%PDF-1.7 first",
                    "url": first_url,
                },
                ("GET", second_url): {
                    "status_code": 200,
                    "headers": {"content-type": "application/pdf"},
                    "body": b"%PDF-1.7 second",
                    "url": second_url,
                },
            }
        )

        with mock.patch.object(
            _pdf_response,
            "pdf_fetch_result_from_bytes",
            side_effect=[
                _pdf_common.PdfFetchFailure(
                    "insufficient_pdf_markdown",
                    "PDF fallback produced insufficient Markdown.",
                ),
                _pdf_common.PdfFetchResult(
                    source_url=second_url,
                    final_url=second_url,
                    pdf_bytes=b"%PDF-1.7 second",
                    markdown_text="# Example\n\n## Results\n\nBody text",
                    suggested_filename="article.pdf",
                ),
            ],
        ):
            result = _pdf_http.fetch_pdf_over_http(transport, [first_url, second_url])

        self.assertEqual(result.source_url, second_url)
        self.assertEqual(len(transport.calls), 2)

    def test_fetch_pdf_over_http_can_attach_browser_cookies(self) -> None:
        pdf_url = "https://example.org/article.pdf"
        transport = RecordingTransport(
            {
                ("GET", pdf_url): {
                    "status_code": 200,
                    "headers": {"content-type": "application/pdf"},
                    "body": b"%PDF-1.7 cookie-seeded",
                    "url": pdf_url,
                }
            }
        )
        expected = _pdf_common.PdfFetchResult(
            source_url=pdf_url,
            final_url=pdf_url,
            pdf_bytes=b"%PDF-1.7 cookie-seeded",
            markdown_text="opaque converter output",
            suggested_filename="article.pdf",
        )
        with mock.patch.object(
            _pdf_response, "pdf_fetch_result_from_bytes", return_value=expected
        ) as convert:
            result = _pdf_http.fetch_pdf_over_http(
                transport,
                [pdf_url],
                headers={"User-Agent": "UnitTest/1.0"},
                request=_pdf_request.PdfRequestContext(timeout_seconds=42),
                allow_pdf_only=True,
                artifact_dir=Path("artifacts/pdf"),
                browser_cookies=[
                    {
                        "name": "cf_clearance",
                        "value": "token",
                        "domain": ".example.org",
                        "path": "/",
                        "secure": True,
                    },
                    {
                        "name": "other",
                        "value": "ignored",
                        "domain": ".other.org",
                        "path": "/",
                        "secure": True,
                    },
                ],
            )
        self.assertEqual(result.source_url, pdf_url)
        self.assertEqual(transport.calls[0]["headers"]["Cookie"], "cf_clearance=token")
        self.assertEqual(transport.calls[0]["headers"]["User-Agent"], "UnitTest/1.0")
        self.assertEqual(transport.calls[0]["timeout"], 42)
        self.assertTrue(convert.call_args.kwargs["allow_pdf_only"])
        self.assertEqual(
            convert.call_args.kwargs["artifact_dir"], Path("artifacts/pdf")
        )

    def test_pdf_navigation_helpers_cover_empty_and_protocol_edges(self) -> None:
        self.assertFalse(_pdf_response._same_origin(None, "https://example.org/a"))
        self.assertTrue(
            _pdf_response._same_origin(
                "http://example.org/a",
                "http://example.org:80/b",
            )
        )
        self.assertTrue(
            _pdf_response._same_origin(
                "ftp://example.org/a",
                "ftp://example.org/b",
            )
        )
        self.assertIsNone(
            _pdf_response._response_content_length({"content-length": "-1"})
        )
        self.assertEqual(
            _pdf_response._browser_navigation_pdf_headers(
                user_agent=None,
                referer=None,
                target_url="https://example.org/article.pdf",
            )["Sec-Fetch-Site"],
            "none",
        )
        self.assertEqual(_pdf_diagnostics._browser_response_metadata(None), (None, {}))
        self.assertEqual(
            _pdf_diagnostics._browser_response_metadata(
                types.SimpleNamespace(status="invalid", headers=None)
            ),
            (None, {}),
        )

    def test_browser_response_pdf_guards_fail_before_conversion(self) -> None:
        class FakeResponse:
            def __init__(self, headers, body) -> None:
                self.headers = headers
                self._body = body

            def body(self):
                if isinstance(self._body, Exception):
                    raise self._body
                return self._body

        with tempfile.TemporaryDirectory() as tmpdir:
            artifact_dir = Path(tmpdir)
            self.assertIsNone(
                _pdf_response._response_to_pdf_result(
                    None,
                    artifact_dir=artifact_dir,
                    source_url="https://example.org/article.pdf",
                    final_url="https://example.org/article.pdf",
                )
            )
            with (
                mock.patch.object(_pdf_response, "pdf_max_bytes", return_value=4),
                self.assertRaisesRegex(
                    _pdf_common.PdfFetchFailure, "configured PDF limit"
                ),
            ):
                _pdf_response._response_to_pdf_result(
                    FakeResponse({"content-length": "5"}, b"unused"),
                    artifact_dir=artifact_dir,
                    source_url="https://example.org/article.pdf",
                    final_url="https://example.org/article.pdf",
                )
            with self.assertRaisesRegex(
                _pdf_common.PdfFetchFailure, "Failed to read PDF"
            ):
                _pdf_response._response_to_pdf_result(
                    FakeResponse({}, RuntimeError("read failed")),
                    artifact_dir=artifact_dir,
                    source_url="https://example.org/article.pdf",
                    final_url="https://example.org/article.pdf",
                )
            self.assertIsNone(
                _pdf_response._response_to_pdf_result(
                    FakeResponse({}, "not bytes"),
                    artifact_dir=artifact_dir,
                    source_url="https://example.org/article.pdf",
                    final_url="https://example.org/article.pdf",
                )
            )
            with (
                mock.patch.object(_pdf_response, "pdf_max_bytes", return_value=4),
                self.assertRaisesRegex(
                    _pdf_common.PdfFetchFailure, "configured PDF limit"
                ),
            ):
                _pdf_response._response_to_pdf_result(
                    FakeResponse({}, b"12345"),
                    artifact_dir=artifact_dir,
                    source_url="https://example.org/article.pdf",
                    final_url="https://example.org/article.pdf",
                )
            self.assertIsNone(
                _pdf_response._response_to_pdf_result(
                    FakeResponse({"content-type": "text/html"}, b"<html></html>"),
                    artifact_dir=artifact_dir,
                    source_url="https://example.org/article.pdf",
                    final_url="https://example.org/article",
                )
            )

    def test_browser_request_refetch_validates_candidate_and_returns_pdf(self) -> None:
        pdf_url = "https://example.org/article.pdf"
        expected = _pdf_common.PdfFetchResult(
            source_url=pdf_url,
            final_url=pdf_url,
            pdf_bytes=b"%PDF-1.7 refetched",
            markdown_text="# Example\n\n## Results\n\nBody text",
            suggested_filename="article.pdf",
        )
        response = types.SimpleNamespace(
            headers={"content-type": "application/pdf"},
            body=lambda: b"%PDF-1.7 refetched",
        )
        request_api = mock.Mock()
        request_api.get.return_value = response
        page = types.SimpleNamespace(context=types.SimpleNamespace(request=request_api))

        with tempfile.TemporaryDirectory() as tmpdir:
            artifact_dir = Path(tmpdir)
            self.assertIsNone(
                _pdf_response._refetch_pdf_with_browser_request(
                    page,
                    artifact_dir=artifact_dir,
                    source_url=pdf_url,
                    final_url="",
                )
            )
            self.assertIsNone(
                _pdf_response._refetch_pdf_with_browser_request(
                    page,
                    artifact_dir=artifact_dir,
                    source_url=pdf_url,
                    final_url="https://example.org/article",
                )
            )
            with mock.patch.object(
                _pdf_response,
                "pdf_fetch_result_from_bytes",
                return_value=expected,
            ) as convert:
                result = _pdf_response._refetch_pdf_with_browser_request(
                    page,
                    artifact_dir=artifact_dir,
                    source_url=pdf_url,
                    final_url=pdf_url,
                )

        self.assertEqual(result, expected)
        request_api.get.assert_called_once_with(pdf_url, timeout=240000)
        convert.assert_called_once()


def test_pdf_byte_transport_is_recorded_at_the_branch_that_obtains_bytes(
    monkeypatch, tmp_path
):
    captured = []

    def collect(**kwargs):
        captured.append(kwargs)
        return object()

    monkeypatch.setattr(_pdf_common, "pdf_fetch_result_from_bytes", collect)
    monkeypatch.setattr(_pdf_response, "pdf_fetch_result_from_bytes", collect)
    _pdf_common.pdf_fetch_result_from_response(
        {
            "body": b"%PDF-1.7 minimal",
            "headers": {"content-type": "application/pdf"},
            "url": "https://example.org/http-final.pdf",
        },
        artifact_dir=None,
        source_url="https://example.org/source.pdf",
        not_pdf_message="expected PDF",
    )
    assert captured[-1]["bytes_transport"] == "http"
    assert captured[-1]["final_url"] == "https://example.org/http-final.pdf"
    response = types.SimpleNamespace(
        headers={"content-type": "application/pdf"},
        body=lambda: b"%PDF-1.7 minimal",
        url="https://example.org/browser-final.pdf",
    )
    _pdf_response._response_to_pdf_result(
        response,
        artifact_dir=tmp_path,
        source_url="https://example.org/source.pdf",
        final_url="https://example.org/page",
    )
    assert captured[-1]["bytes_transport"] == "browser_response"
    assert captured[-1]["final_url"] == response.url

    class Download:
        suggested_filename = "paper.pdf"
        url = "https://example.org/download-final.pdf"

        def save_as(self, path):
            Path(path).write_bytes(b"%PDF-1.7 minimal")

    _pdf_browser._download_to_pdf_result(
        Download(),
        artifact_dir=tmp_path,
        source_url="https://example.org/source.pdf",
        final_url="https://example.org/page",
    )
    assert captured[-1]["bytes_transport"] == "browser_download"
    assert captured[-1]["final_url"] == Download.url


def test_large_http_pdf_stays_file_backed_through_archival(tmp_path, monkeypatch):
    import gc
    import hashlib
    from dataclasses import replace

    from paper_fetch.artifacts import ArtifactStore
    from paper_fetch.http import HttpTransport
    from paper_fetch.pdf_file import PdfFile
    from paper_fetch.providers.base import ProviderContent
    from tests.support.transport import fake_pool_result, mock_pool_request

    url = "https://example.org/paper.pdf"
    size = 150 * 1024**2 + 1
    response = fake_pool_result(
        b"",
        url,
        headers={"content-type": "application/pdf", "content-length": str(size)},
    )
    remaining = size
    digest = hashlib.sha256()

    def read(amount, **kwargs):
        nonlocal remaining
        assert amount <= 65536
        chunk = (b"%PDF-" if remaining == size else b"").ljust(
            min(remaining, amount), b"x"
        )
        remaining -= len(chunk)
        digest.update(chunk)
        return chunk

    response.response.read = read
    monkeypatch.delenv("PAPER_FETCH_PDF_MAX_BYTES", raising=False)
    monkeypatch.delenv("PAPER_FETCH_PDF_MAX_PAGES", raising=False)
    monkeypatch.setattr(_pdf_common, "_pdf_page_count", lambda path: 1001)
    monkeypatch.setattr(_pdf_common, "_pdf_identity_evidence", lambda path: {})
    monkeypatch.setattr(
        _pdf_common,
        "render_pdf_markdown_result",
        lambda *a, **k: _pdf_common.PdfMarkdownRenderResult(markdown_text="verbatim"),
    )
    transport = HttpTransport()
    with (
        mock_pool_request(transport, return_value=response),
        mock.patch.object(
            Path, "read_bytes", side_effect=AssertionError("unexpected whole-file read")
        ),
    ):
        result = _pdf_http.fetch_pdf_over_http(transport, [url])
        assert remaining == 0 and result.diagnostics["pdf_pages"] == 1001
        assert result.diagnostics["pdf_sha256"] == digest.hexdigest()
        assert isinstance(result.pdf_source, PdfFile)
        path = result.pdf_source.path
        content = ProviderContent(
            route_kind="pdf_fallback",
            source_url=url,
            content_type="application/pdf",
            body=result.pdf_source,
            needs_local_copy=True,
        )
        content = replace(content, reason="same file")
        del result
        assert path.is_file()
        ArtifactStore.from_download_dir(tmp_path).save_provider_payload(
            "plos", content=content, doi="10.1234/test", metadata={"title": "Test"}
        )
        (saved,) = tmp_path.glob("*.pdf")
        with saved.open("rb") as stream:
            assert hashlib.file_digest(stream, "sha256").digest() == digest.digest()
    del content
    gc.collect()
    assert not path.exists()
    assert not list(tmp_path.glob("*.part"))


def test_default_browser_ceiling_prevents_declared_whole_response_read(
    tmp_path, monkeypatch
):
    import pytest

    monkeypatch.delenv("PAPER_FETCH_PDF_MAX_BYTES", raising=False)
    url = "https://example.org/article.pdf"
    response = mock.Mock(headers={"content-length": str(150 * 1024**2 + 1)})
    with pytest.raises(_pdf_common.PdfFetchFailure) as caught:
        _pdf_response._response_to_pdf_result(
            response, artifact_dir=tmp_path, source_url=url, final_url=url
        )
    assert caught.value.kind == "pdf_too_large"
    response.body.assert_not_called()


def test_explicit_pdf_limit_rejects_stream_without_declared_length(monkeypatch):
    import pytest

    from paper_fetch.http import HttpTransport
    from tests.support.transport import fake_pool_result, mock_pool_request

    url = "https://example.org/article.pdf"
    monkeypatch.setenv("PAPER_FETCH_PDF_MAX_BYTES", "8")
    transport = HttpTransport()
    response = fake_pool_result(
        b"%PDF-1.7 large", url, headers={"content-type": "application/pdf"}
    )
    with (
        mock_pool_request(transport, return_value=response),
        pytest.raises(_pdf_common.PdfFetchFailure, match="exceeded 8 bytes") as caught,
    ):
        _pdf_http.fetch_pdf_over_http(transport, [url])
    assert caught.value.kind == "pdf_download_failed"


pytestmark = pytest.mark.usefixtures("service_side_policies")

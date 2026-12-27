from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from paper_fetch.http import DEFAULT_FULLTEXT_TIMEOUT_SECONDS, RequestFailure
from paper_fetch.providers import _pdf_common
from paper_fetch.providers._article_markdown_copernicus import parse_copernicus_xml
from paper_fetch.providers._article_markdown_jats import parse_jats_xml
from paper_fetch.providers.base import ProviderFailure, RawFulltextPayload
from paper_fetch.providers.copernicus import CopernicusClient
from paper_fetch.reason_codes import XML_MALFORMED
from paper_fetch.tracing import trace_event
from tests.support._paper_fetch_support import (
    RecordingTransport,
    fulltext_pdf_bytes,
    http_response,
)
from tests.support.trace import trace_facts

DOI = "10.5194/acp-24-1-2024"
LANDING_URL = "https://acp.copernicus.org/articles/24/1/2024/"
XML_URL = "https://acp.copernicus.org/articles/24/1/2024/acp-24-1-2024.xml"
PDF_URL = "https://acp.copernicus.org/articles/24/1/2024/acp-24-1-2024.pdf"


def _landing_html(
    *, xml_url: str = XML_URL, pdf_url: str = PDF_URL, body: str = ""
) -> bytes:
    return f"""
    <html>
      <head>
        <title>Copernicus Article</title>
        <meta name="citation_title" content="Copernicus XML Test Article"/>
        <meta name="citation_doi" content="{DOI}"/>
        <meta name="citation_author" content="Alice Example"/>
        <meta name="citation_abstract" content="This abstract describes a Copernicus article with public XML."/>
        <meta name="citation_xml_url" content="{xml_url}"/>
        <meta name="citation_pdf_url" content="{pdf_url}"/>
      </head>
      <body>{body}</body>
    </html>
    """.encode()


def _article_body_text() -> str:
    sentence = (
        "Copernicus XML body text contains enough research narrative to qualify as full text "
        "with methods, observations, seasonal comparisons, and interpretation. "
    )
    return sentence * 10


def _xml_fixture(
    *, body_text: str | None = None, graphic_href: str | None = None
) -> bytes:
    body = body_text or _article_body_text()
    graphic = (
        graphic_href
        or "https://acp.copernicus.org/articles/24/1/2024/acp-24-1-2024-f01.png"
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<article xmlns:xlink="http://www.w3.org/1999/xlink"
         xmlns:mml="http://www.w3.org/1998/Math/MathML"
         article-type="research-article">
  <front>
    <journal-meta>
      <journal-title-group><journal-title>Atmospheric Chemistry and Physics</journal-title></journal-title-group>
      <publisher><publisher-name>Copernicus Publications</publisher-name></publisher>
    </journal-meta>
    <article-meta>
      <article-id pub-id-type="doi">{DOI}</article-id>
      <title-group><article-title>Copernicus XML Test Article</article-title></title-group>
      <contrib-group>
        <contrib contrib-type="author"><name><surname>Example</surname><given-names>Alice</given-names></name></contrib>
        <contrib contrib-type="author"><name><surname>Researcher</surname><given-names>Bob</given-names></name></contrib>
      </contrib-group>
      <pub-date><day>2</day><month>January</month><year>2024</year></pub-date>
      <permissions><license><license-p><ext-link xlink:href="https://creativecommons.org/licenses/by/4.0/">CC BY</ext-link></license-p></license></permissions>
      <abstract><title>Abstract</title><p>This abstract describes a Copernicus article with public XML and scientific findings.</p></abstract>
    </article-meta>
  </front>
  <body>
    <sec id="s1"><label>1</label><title>Introduction</title>
      <p>{body}</p>
      <disp-formula id="eq1"><label>1</label><mml:math display="block"><mml:mrow><mml:mi>x</mml:mi><mml:mo>=</mml:mo><mml:mn>1</mml:mn></mml:mrow></mml:math></disp-formula>
      <fig id="fig1"><label>Figure 1</label><caption><p>Observed seasonal variation.</p></caption><graphic xlink:href="{graphic}"/></fig>
      <table-wrap id="tab1"><label>Table 1</label><caption><p>Seasonal means.</p></caption>
        <table><thead><tr><th>Season</th><th>Value</th></tr></thead><tbody><tr><td>Winter</td><td>1</td></tr><tr><td>Summer</td><td>2</td></tr></tbody></table>
      </table-wrap>
    </sec>
    <sec id="s2"><label>2</label><title>Results</title><p>{body}</p></sec>
  </body>
  <back>
    <notes notes-type="dataavailability"><title>Data availability</title><p>Data are available in a repository.</p></notes>
    <app-group><supplementary-material><p>Supplement at <inline-supplementary-material xlink:href="https://doi.org/10.5194/acp-24-1-2024-supplement" xlink:title="pdf">supplement</inline-supplementary-material>.</p></supplementary-material></app-group>
    <ref-list>
      <ref id="r1"><label>1</label><mixed-citation>Smith, A.: Reference title, 2020, <ext-link xlink:href="https://doi.org/10.1000/example">https://doi.org/10.1000/example</ext-link>.</mixed-citation></ref>
    </ref-list>
  </back>
</article>
""".encode()


def _abstract_only_xml_fixture(*, body: str = "<body/>", back: str = "") -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<article xmlns:xlink="http://www.w3.org/1999/xlink" article-type="research-article">
  <front>
    <journal-meta>
      <journal-title-group><journal-title>Atmospheric Chemistry and Physics</journal-title></journal-title-group>
    </journal-meta>
    <article-meta>
      <article-id pub-id-type="doi">{DOI}</article-id>
      <title-group><article-title>Copernicus Abstract Only Article</article-title></title-group>
      <abstract><p>This XML exposes metadata and an abstract but no usable body text.</p></abstract>
    </article-meta>
  </front>
  {body}
  {back}
</article>
""".encode()


class CopernicusProviderTests(unittest.TestCase):
    def test_pdf_fallback_keeps_explicit_diagnostics_and_asset_failures(self):
        from paper_fetch.providers._payloads import build_provider_payload

        raw = build_provider_payload(
            provider="copernicus",
            route_kind="pdf_fallback",
            source_url=PDF_URL,
            content_type="application/pdf",
            body=b"",
            markdown_text=_article_body_text(),
            diagnostics={
                "availability_diagnostics": {
                    "accepted": False,
                    "reason": "publisher_paywall",
                    "content_kind": "abstract_only",
                    "hard_negative_signals": ["publisher_paywall"],
                }
            },
        )
        failures = [{"kind": "figure", "reason": "unavailable"}]
        article = CopernicusClient(RecordingTransport({}), {}).to_article_model(
            {"doi": DOI, "abstract": "Summary"}, raw, asset_failures=failures
        )
        self.assertEqual(article.quality.content_kind, "abstract_only")
        self.assertEqual(article.quality.asset_failures, failures)
        self.assertEqual(article.source, "copernicus_pdf")

    def test_doi_org_landing_url_keeps_doi_slash_unescaped(self) -> None:
        client = CopernicusClient(RecordingTransport({}), {})

        self.assertEqual(
            client._resolve_landing_url("10.5194/not-pattern", {}),
            "https://doi.org/10.5194/not-pattern",
        )

    def test_xml_main_path_builds_fulltext_article_and_records_request_options(
        self,
    ) -> None:
        transport = RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(
                    LANDING_URL, _landing_html(), "text/html"
                ),
                ("GET", XML_URL): http_response(
                    XML_URL, _xml_fixture(), "application/xml"
                ),
            }
        )
        client = CopernicusClient(transport, {})

        raw_payload = client.fetch_raw_fulltext(
            DOI, {"doi": DOI, "landing_page_url": LANDING_URL}
        )
        article = client.to_article_model({"doi": DOI}, raw_payload)

        self.assertEqual(raw_payload.content.route_kind, "xml")
        self.assertEqual(article.source, "copernicus_xml")
        self.assertEqual(article.quality.content_kind, "fulltext")
        self.assertIn(
            trace_facts(trace_event("fulltext", "copernicus_xml", "ok")),
            trace_facts(article.trace),
        )
        self.assertTrue(article.metadata.authors)
        self.assertTrue(article.references)
        self.assertTrue([asset for asset in article.assets if asset.kind == "figure"])
        self.assertTrue([asset for asset in article.assets if asset.kind == "table"])
        table_assets = [
            asset
            for asset in raw_payload.content.extracted_assets
            if asset.get("kind") == "table"
        ]
        self.assertEqual(table_assets[0]["table_render_kind"], "structured")
        landing_call, xml_call = transport.calls[:2]
        self.assertIn("text/html", landing_call["headers"]["Accept"])
        self.assertIn("application/xml", xml_call["headers"]["Accept"])
        self.assertEqual(xml_call["timeout"], DEFAULT_FULLTEXT_TIMEOUT_SECONDS)
        self.assertTrue(xml_call["retry_on_transient"])

    def test_xml_candidate_can_be_discovered_from_landing_link(self) -> None:
        linked_xml_url = "https://acp.copernicus.org/articles/24/1/2024/linked.xml"
        landing = _landing_html(
            xml_url="",
            body=f'<a class="download-xml" href="{linked_xml_url}">XML</a>',
        )
        transport = RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(LANDING_URL, landing, "text/html"),
                ("GET", linked_xml_url): http_response(
                    linked_xml_url, _xml_fixture(), "application/xml"
                ),
            }
        )
        client = CopernicusClient(transport, {})

        raw_payload = client.fetch_raw_fulltext(
            DOI, {"doi": DOI, "landing_page_url": LANDING_URL}
        )

        self.assertEqual(raw_payload.content.source_url, linked_xml_url)
        self.assertEqual(raw_payload.content.route_kind, "xml")

    def test_xml_response_relative_url_is_normalized_for_relative_assets(self) -> None:
        relative_response_url = "/articles/24/1/2024/acp-24-1-2024.xml"
        transport = RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(
                    LANDING_URL, _landing_html(), "text/html"
                ),
                ("GET", XML_URL): http_response(
                    relative_response_url,
                    _xml_fixture(graphic_href="acp-24-1-2024-f01.png"),
                    "application/xml",
                ),
            }
        )
        client = CopernicusClient(transport, {})

        raw_payload = client.fetch_raw_fulltext(
            DOI, {"doi": DOI, "landing_page_url": LANDING_URL}
        )
        article = client.to_article_model({"doi": DOI}, raw_payload)
        figure_assets = [asset for asset in article.assets if asset.kind == "figure"]

        self.assertEqual(raw_payload.content.source_url, XML_URL)
        self.assertTrue(figure_assets)
        self.assertEqual(
            figure_assets[0].original_url,
            "https://acp.copernicus.org/articles/24/1/2024/acp-24-1-2024-f01.png",
        )

    def test_xml_assets_download_from_canonical_original_url(self) -> None:
        """asset-download-contract: provider=copernicus"""

        figure_url = (
            "https://acp.copernicus.org/articles/24/1/2024/acp-24-1-2024-f01.png"
        )
        figure_body = b"\x89PNG\r\n\x1a\nfigure"
        transport = RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(
                    LANDING_URL, _landing_html(), "text/html"
                ),
                ("GET", XML_URL): http_response(
                    XML_URL, _xml_fixture(graphic_href=figure_url), "application/xml"
                ),
                ("GET", figure_url): http_response(
                    figure_url, figure_body, "image/png"
                ),
            }
        )
        client = CopernicusClient(transport, {})

        with tempfile.TemporaryDirectory() as tmpdir:
            result = client.fetch_result(
                DOI,
                {"doi": DOI, "landing_page_url": LANDING_URL},
                Path(tmpdir),
                asset_profile="body",
            )
            downloaded_asset = result.artifacts.assets[0]
            markdown = result.article.to_ai_markdown(
                asset_profile="body", max_tokens="full_text"
            )
            self.assertTrue(Path(downloaded_asset["path"]).is_file())
            self.assertEqual(Path(downloaded_asset["path"]).read_bytes(), figure_body)
            self.assertIn(downloaded_asset["path"], markdown)
            self.assertNotIn(figure_url, markdown)

        self.assertTrue(result.artifacts.assets)
        self.assertEqual(result.artifacts.assets[0]["original_url"], figure_url)
        self.assertEqual(
            result.artifacts.assets[0]["downloaded_bytes"], len(figure_body)
        )
        self.assertIn(
            ("GET", figure_url),
            [(call["method"], call["url"]) for call in transport.calls],
        )

    def test_figures_publish_while_a_supplement_is_transferring(self) -> None:
        from paper_fetch.asset_budget import AssetBudget
        from paper_fetch.extraction.html.assets import download as asset_download
        from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
        from paper_fetch.runtime import RuntimeContext

        figure_url = LANDING_URL + "figure.png"
        supplement_url = LANDING_URL + "supplement.pdf"
        transport = RecordingTransport(
            {
                ("GET", figure_url): http_response(
                    figure_url, b"\x89PNG\r\n\x1a\nfigure", "image/png"
                ),
                ("GET", supplement_url): http_response(
                    supplement_url, b"%PDF-1.7 supplement", "application/pdf"
                ),
            }
        )
        request = transport.request
        figure_saved = threading.Event()
        supplement_started = threading.Event()
        client = CopernicusClient(transport, {})
        payload = RawFulltextPayload(
            provider="copernicus",
            content=ProviderContent(
                route_kind="xml",
                source_url=XML_URL,
                content_type="application/xml",
                body=b"",
                extracted_assets=[
                    {"kind": "figure", "section": "body", "url": figure_url},
                    {
                        "kind": "supplementary",
                        "section": "supplementary",
                        "url": supplement_url,
                    },
                ],
            ),
        )

        def wait_for_peer(method, url, **kwargs):
            if url == supplement_url:
                supplement_started.set()
                assert figure_saved.wait(5)
            else:
                assert supplement_started.wait(5)
            return request(method, url, **kwargs)

        save_resolution = asset_download.save_asset_resolution

        def record_save(kind, resolved, **kwargs):
            saved = save_resolution(kind, resolved, **kwargs)
            if kind.name == "figure":
                assert Path(saved["path"]).is_file()
                figure_saved.set()
            return saved

        with (
            tempfile.TemporaryDirectory() as directory,
            RuntimeContext(
                env={}, asset_budget=AssetBudget(max_concurrency=2)
            ) as context,
            mock.patch.object(transport, "request", side_effect=wait_for_peer),
            mock.patch.object(
                asset_download, "save_asset_resolution", side_effect=record_save
            ),
        ):
            result = client.download_related_assets(
                DOI,
                {"doi": DOI},
                payload,
                Path(directory),
                asset_profile="all",
                context=context,
            )
            self.assertFalse(result["asset_failures"])
            self.assertEqual(
                [asset["kind"] for asset in result["assets"]],
                ["figure", "supplementary"],
            )

    def test_xml_failure_skips_landing_html_and_falls_back_to_pdf(self) -> None:
        html_body = (
            "<article><h1>Copernicus XML Test Article</h1>"
            "<h2>Abstract</h2><p>This abstract describes a Copernicus article.</p>"
            "<h2>Introduction</h2><p>" + _article_body_text() + "</p>"
            "<h2>Results</h2><p>" + _article_body_text() + "</p></article>"
        )
        pdf_bytes = fulltext_pdf_bytes(doi=DOI)
        transport = RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(
                    LANDING_URL, _landing_html(body=html_body), "text/html"
                ),
                ("GET", XML_URL): http_response(
                    XML_URL, b"<html>not xml</html>", "text/html"
                ),
                ("GET", PDF_URL): http_response(PDF_URL, pdf_bytes, "application/pdf"),
            }
        )
        client = CopernicusClient(transport, {})
        request = transport.request
        clock_ns = 0
        markdown = "Mock converter output. " * 120

        def timed_request(method, url, **kwargs):
            nonlocal clock_ns
            clock_ns += 18_000_000 if url == PDF_URL else 500_000_000
            return request(method, url, **kwargs)

        def convert(*args, **kwargs):
            nonlocal clock_ns
            clock_ns += 40_000_000
            return markdown

        with (
            mock.patch.object(transport, "request", timed_request),
            mock.patch.object(_pdf_common.time, "perf_counter_ns", lambda: clock_ns),
            mock.patch.object(_pdf_common, "_render_default_pdf_markdown", convert),
            mock.patch.object(
                _pdf_common, "_pdf_markdown_render_cache", return_value=None
            ),
        ):
            raw_payload = client.fetch_raw_fulltext(
                DOI, {"doi": DOI, "landing_page_url": LANDING_URL}
            )
        article = client.to_article_model({"doi": DOI}, raw_payload)

        self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
        self.assertEqual(raw_payload.content.markdown_text, markdown)
        self.assertEqual(
            raw_payload.content.diagnostics["pdf_fallback"],
            {
                "candidates": [PDF_URL],
                "download_ms": 18.0,
                "conversion_ms": 40.0,
                "pdf_markdown_cache": {"status": "disabled"},
            },
        )
        self.assertEqual(article.source, "copernicus_pdf")
        self.assertIn(
            trace_facts(trace_event("fulltext", "copernicus_xml", "fail")),
            trace_facts(article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "copernicus_pdf_fallback", "ok")),
            trace_facts(article.trace),
        )

    @mock.patch(
        "paper_fetch.providers._pdf_common._render_default_pdf_markdown",
        new=lambda *a, **k: "Mock converter output. " * 120,
    )
    def test_abstract_only_short_body_xml_falls_back_to_pdf(self) -> None:
        pdf_bytes = fulltext_pdf_bytes(doi=DOI)
        transport = RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(
                    LANDING_URL, _landing_html(), "text/html"
                ),
                ("GET", XML_URL): http_response(
                    XML_URL,
                    _abstract_only_xml_fixture(
                        body="<body><sec><p>Too short.</p></sec></body>"
                    ),
                    "application/xml",
                ),
                ("GET", PDF_URL): http_response(PDF_URL, pdf_bytes, "application/pdf"),
            }
        )
        client = CopernicusClient(transport, {})

        raw_payload = client.fetch_raw_fulltext(
            DOI, {"doi": DOI, "landing_page_url": LANDING_URL}
        )

        self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
        self.assertTrue(
            any(
                "did not expose enough body text" in warning
                for warning in raw_payload.warnings
            )
        )
        self.assertIn(
            ("GET", PDF_URL),
            [(call["method"], call["url"]) for call in transport.calls],
        )

    @mock.patch(
        "paper_fetch.providers._pdf_common._render_default_pdf_markdown",
        new=lambda *a, **k: "Mock converter output. " * 120,
    )
    def test_xml_without_body_paragraphs_falls_back_to_pdf(self) -> None:
        pdf_bytes = fulltext_pdf_bytes(doi=DOI)
        transport = RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(
                    LANDING_URL, _landing_html(), "text/html"
                ),
                ("GET", XML_URL): http_response(
                    XML_URL,
                    _abstract_only_xml_fixture(
                        body="<body><sec><title>Introduction</title></sec></body>"
                    ),
                    "application/xml",
                ),
                ("GET", PDF_URL): http_response(PDF_URL, pdf_bytes, "application/pdf"),
            }
        )
        client = CopernicusClient(transport, {})

        raw_payload = client.fetch_raw_fulltext(
            DOI, {"doi": DOI, "landing_page_url": LANDING_URL}
        )

        self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
        self.assertTrue(
            any(
                "did not expose body paragraphs" in warning
                for warning in raw_payload.warnings
            )
        )

    def test_numbered_article_sections_at_start_of_back_become_body(self) -> None:
        xml = _abstract_only_xml_fixture(
            back=f"""
            <back>
              <notes notes-type="specialsection">
                <title>Executive summary</title><p>Summary paragraph.</p>
              </notes>
              <sec sec-type="intro"><label>1</label><title>Introduction</title>
                <p>{_article_body_text()}</p>
              </sec>
              <sec sec-type="conclusions"><label>2</label><title>Conclusions</title>
                <p>Conclusions paragraph.</p>
              </sec>
              <sec><label>3</label><title>Data availability</title><p>Data paragraph.</p></sec>
              <sec sec-type="appendix"><label>4</label><title>Appendix</title>
                <p>Appendix paragraph.</p>
              </sec>
              <ref-list><ref id="r1"><mixed-citation>Smith, A.: Reference, 2020.</mixed-citation></ref></ref-list>
            </back>
            """,
        )
        transport = RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(
                    LANDING_URL, _landing_html(), "text/html"
                ),
                ("GET", XML_URL): http_response(XML_URL, xml, "application/xml"),
            }
        )
        client = CopernicusClient(transport, {})

        payload = client.fetch_raw_fulltext(
            DOI, {"doi": DOI, "landing_page_url": LANDING_URL}
        )

        self.assertEqual(payload.content.route_kind, "xml")
        self.assertEqual(payload.content.body, xml)
        self.assertEqual(
            payload.content.diagnostics["extraction"]["references_count"], 1
        )
        self.assertEqual(
            [
                line
                for line in payload.content.markdown_text.splitlines()
                if line.startswith("## ")
            ],
            [
                "## Executive summary",
                "## 1 Introduction",
                "## 2 Conclusions",
                "## 3 Data availability",
                "## 4 Appendix",
            ],
        )

        self.assertEqual(
            [(s.source_selector, s.kind) for s in payload.content.body_sections],
            [
                ("./back/notes[1]", "back_matter"),
                ("./back/sec[1]", "body"),
                ("./back/sec[2]", "body"),
                ("./back/sec[3]", "body"),
                ("./back/sec[4]", "back_matter"),
            ],
        )

    @mock.patch(
        "paper_fetch.providers._pdf_common._render_default_pdf_markdown",
        new=lambda *a, **k: "Mock converter output. " * 120,
    )
    def test_empty_body_xml_falls_back_to_pdf(self) -> None:
        for back in (
            "",
            "<back><ref-list><ref><mixed-citation>Smith, A., 2020.</mixed-citation>"
            "</ref></ref-list></back>",
            '<back><sec sec-type="appendix"><label>1</label><title>Appendix</title>'
            f"<p>{_article_body_text()}</p></sec></back>",
        ):
            with self.subTest(back=back):
                payload = self._fetch_with_pdf_candidate(
                    _abstract_only_xml_fixture(back=back)
                )
                self.assertEqual(payload.content.route_kind, "pdf_fallback")
                self.assertTrue(
                    any(
                        "missing article metadata or body sections" in warning
                        for warning in payload.warnings
                    )
                )

    @mock.patch(
        "paper_fetch.providers._pdf_common._render_default_pdf_markdown",
        new=lambda *a, **k: "Mock converter output. " * 120,
    )
    def test_malformed_xml_falls_back_to_pdf_and_keeps_reason(self) -> None:
        xml = _abstract_only_xml_fixture(
            back="<back><ref-list><ref><mixed-citation>pp. 25-35</mixed-citation>"
            "</ref></ref-list></back>",
        ).replace(b"25-35", b"25\x9635")

        payload = self._fetch_with_pdf_candidate(xml)

        self.assertEqual(payload.content.route_kind, "pdf_fallback")
        self.assertTrue(
            any(
                event.code == XML_MALFORMED
                and event.route == "xml"
                and event.outcome == "fail"
                for event in payload.trace
            )
        )

    def _fetch_with_pdf_candidate(self, xml: bytes) -> RawFulltextPayload:
        pdf_bytes = fulltext_pdf_bytes(doi=DOI)
        transport = RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(
                    LANDING_URL, _landing_html(), "text/html"
                ),
                ("GET", XML_URL): http_response(XML_URL, xml, "application/xml"),
                ("GET", PDF_URL): http_response(PDF_URL, pdf_bytes, "application/pdf"),
            }
        )
        client = CopernicusClient(transport, {})

        return client.fetch_raw_fulltext(
            DOI, {"doi": DOI, "landing_page_url": LANDING_URL}
        )

    def test_landing_failure_continues_with_doi_derived_xml_candidate(self) -> None:
        transport = RecordingTransport(
            {
                ("GET", LANDING_URL): RequestFailure(
                    503, "landing unavailable", url=LANDING_URL
                ),
                ("GET", XML_URL): http_response(
                    XML_URL, _xml_fixture(), "application/xml"
                ),
            }
        )
        client = CopernicusClient(transport, {})

        raw_payload = client.fetch_raw_fulltext(
            DOI, {"doi": DOI, "landing_page_url": LANDING_URL}
        )
        article = client.to_article_model({"doi": DOI}, raw_payload)

        self.assertEqual(raw_payload.content.route_kind, "xml")
        self.assertTrue(
            any(
                "DOI-derived XML/PDF candidates" in warning
                for warning in raw_payload.warnings
            )
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "copernicus_landing", "fail")),
            trace_facts(article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "copernicus_xml", "ok")),
            trace_facts(article.trace),
        )
        self.assertIn(
            ("GET", XML_URL),
            [(call["method"], call["url"]) for call in transport.calls],
        )

    @mock.patch(
        "paper_fetch.providers._pdf_common._render_default_pdf_markdown",
        new=lambda *a, **k: "Mock converter output. " * 120,
    )
    def test_landing_failure_continues_with_doi_derived_pdf_candidate(self) -> None:
        pdf_bytes = fulltext_pdf_bytes(doi=DOI)
        transport = RecordingTransport(
            {
                ("GET", LANDING_URL): RequestFailure(
                    503, "landing unavailable", url=LANDING_URL
                ),
                ("GET", XML_URL): http_response(
                    XML_URL, b"<html>not xml</html>", "text/html"
                ),
                ("GET", PDF_URL): http_response(PDF_URL, pdf_bytes, "application/pdf"),
            }
        )
        client = CopernicusClient(transport, {})

        raw_payload = client.fetch_raw_fulltext(
            DOI, {"doi": DOI, "landing_page_url": LANDING_URL}
        )
        article = client.to_article_model({"doi": DOI}, raw_payload)

        self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
        self.assertIn(
            trace_facts(trace_event("fulltext", "copernicus_landing", "fail")),
            trace_facts(article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "copernicus_xml", "fail")),
            trace_facts(article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "copernicus_pdf_fallback", "ok")),
            trace_facts(article.trace),
        )
        self.assertIn(
            ("GET", PDF_URL),
            [(call["method"], call["url"]) for call in transport.calls],
        )

    def test_fulltext_failures_raise_for_metadata_fallback(self) -> None:
        transport = RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(
                    LANDING_URL, _landing_html(pdf_url=""), "text/html"
                ),
                ("GET", XML_URL): http_response(
                    XML_URL, b"<html>not xml</html>", "text/html"
                ),
                ("GET", PDF_URL): RequestFailure(404, "missing PDF", url=PDF_URL),
            }
        )
        client = CopernicusClient(transport, {})

        with self.assertRaises(ProviderFailure) as raised:
            client.fetch_raw_fulltext(
                DOI, {"doi": DOI, "landing_page_url": LANDING_URL}
            )

        self.assertIn(
            "Copernicus XML route was not usable", raised.exception.warnings[0]
        )
        self.assertIn(
            "Copernicus PDF fallback was not usable", raised.exception.warnings[-1]
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "copernicus_xml", "fail")),
            trace_facts(raised.exception.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "copernicus_pdf", "fail")),
            trace_facts(raised.exception.trace),
        )

    @mock.patch(
        "paper_fetch.providers._pdf_common._render_default_pdf_markdown",
        new=lambda *a, **k: "Mock converter output. " * 120,
    )
    def test_pdf_fallback_is_text_only_artifact_path(self) -> None:
        pdf_bytes = fulltext_pdf_bytes(doi=DOI)
        transport = RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(
                    LANDING_URL, _landing_html(), "text/html"
                ),
                ("GET", XML_URL): http_response(
                    XML_URL, b"<html>not xml</html>", "text/html"
                ),
                ("GET", PDF_URL): http_response(PDF_URL, pdf_bytes, "application/pdf"),
            }
        )
        client = CopernicusClient(transport, {})

        result = client.fetch_result(
            DOI,
            {"doi": DOI, "landing_page_url": LANDING_URL},
            None,
            asset_profile="body",
        )

        self.assertEqual(result.article.source, "copernicus_pdf")
        self.assertTrue(result.artifacts.text_only)
        self.assertFalse(result.artifacts.allow_related_assets)
        self.assertIn(
            trace_facts(
                trace_event("download", "copernicus_assets_skipped_text_only", "info")
            ),
            trace_facts(
                [
                    trace_event(event.stage, event.component, event.outcome)
                    for event in result.artifacts.skip_trace
                ]
            ),
        )

    @mock.patch(
        "paper_fetch.providers._pdf_common._render_default_pdf_markdown",
        new=lambda *a, **k: "Mock converter output. " * 120,
    )
    def test_pdf_fallback_uses_doi_derived_candidate_when_landing_omits_pdf_meta(
        self,
    ) -> None:
        pdf_bytes = fulltext_pdf_bytes(doi=DOI)
        transport = RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(
                    LANDING_URL, _landing_html(pdf_url=""), "text/html"
                ),
                ("GET", XML_URL): http_response(
                    XML_URL, b"<html>not xml</html>", "text/html"
                ),
                ("GET", PDF_URL): http_response(PDF_URL, pdf_bytes, "application/pdf"),
            }
        )
        client = CopernicusClient(transport, {})

        raw_payload = client.fetch_raw_fulltext(
            DOI, {"doi": DOI, "landing_page_url": LANDING_URL}
        )

        self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
        self.assertEqual(raw_payload.content.source_url, PDF_URL)
        self.assertIn(
            ("GET", PDF_URL),
            [(call["method"], call["url"]) for call in transport.calls],
        )

    def test_xml_request_failures_continue_to_pdf_before_metadata_fallback(
        self,
    ) -> None:
        transport = RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(
                    LANDING_URL, _landing_html(pdf_url=""), "text/html"
                ),
                ("GET", XML_URL): RequestFailure(503, "temporary outage", url=XML_URL),
                ("GET", PDF_URL): RequestFailure(404, "missing PDF", url=PDF_URL),
            }
        )
        client = CopernicusClient(transport, {})

        with self.assertRaises(ProviderFailure) as raised:
            client.fetch_raw_fulltext(
                DOI, {"doi": DOI, "landing_page_url": LANDING_URL}
            )

        self.assertTrue(
            any(
                "Copernicus XML route was not usable" in warning
                for warning in raised.exception.warnings
            )
        )
        self.assertIn(
            ("GET", PDF_URL),
            [(call["method"], call["url"]) for call in transport.calls],
        )

    def test_xml_renderer_extracts_core_jats_structures(self) -> None:
        extraction = parse_copernicus_xml(
            _xml_fixture(), source_url=XML_URL, base_metadata={"doi": DOI}
        )
        generic_extraction = parse_jats_xml(
            _xml_fixture(), source_url=XML_URL, base_metadata={"doi": DOI}
        )

        self.assertIsNotNone(extraction)
        assert extraction is not None
        self.assertIsNotNone(generic_extraction)
        self.assertEqual(extraction.metadata["doi"], DOI)
        self.assertIn("Introduction", extraction.markdown_text)
        self.assertIn("$$", extraction.markdown_text)
        self.assertIn("| Season | Value |", extraction.markdown_text)
        self.assertNotIn("<article", extraction.markdown_text)
        self.assertTrue(
            [asset for asset in extraction.assets if asset["kind"] == "figure"]
        )
        self.assertTrue(
            [asset for asset in extraction.assets if asset["kind"] == "supplementary"]
        )
        self.assertEqual(extraction.references[0]["doi"], "10.1000/example")
        self.assertIn("Data availability", extraction.markdown_text)
        table_assets = [
            asset for asset in extraction.assets if asset["kind"] == "table"
        ]
        self.assertTrue(table_assets)
        self.assertEqual(table_assets[0]["table_render_kind"], "structured")

    def test_generic_jats_assets_preserve_alternatives_graphic_tables_and_nested_supplements(
        self,
    ) -> None:
        xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<article xmlns:xlink="http://www.w3.org/1999/xlink">
  <front><article-meta>
    <article-id pub-id-type="doi">{DOI}</article-id>
    <title-group><article-title>JATS asset variants</article-title></title-group>
  </article-meta></front>
  <body><sec><title>Results</title><p>{_article_body_text()}</p>
    <fig id="fig-multi"><label>Figure 2</label><caption><p>Two panels.</p></caption>
      <alternatives><graphic xlink:href="panel-a.png" mimetype="image" mime-subtype="png"/>
      <inline-graphic xlink:href="panel-b.svg" mimetype="image" mime-subtype="svg+xml"/></alternatives>
    </fig>
    <table-wrap id="table-graphic"><label>Table 2</label>
      <caption><p>Table supplied as an image.</p></caption>
      <graphic xlink:href="table-2.png" mimetype="image" mime-subtype="png"/>
    </table-wrap>
  </sec></body>
  <back><app-group><supplementary-material>
    <media xlink:href="data/supplement-1.csv" mimetype="text" mime-subtype="csv"/>
    <p>Nested file
      <inline-supplementary-material>
        <ext-link xlink:href="https://example.test/supplement-2.zip">archive</ext-link>
      </inline-supplementary-material>
    </p>
  </supplementary-material></app-group></back>
</article>
""".encode()

        extraction = parse_jats_xml(
            xml,
            source_url=XML_URL,
            base_metadata={"doi": DOI},
        )

        self.assertIsNotNone(extraction)
        assert extraction is not None
        figure = next(
            asset
            for asset in extraction.assets
            if asset["kind"] == "figure" and asset["key"] == "fig-multi"
        )
        self.assertEqual(
            [alternative["url"] for alternative in figure["alternatives"]],
            [
                "https://acp.copernicus.org/articles/24/1/2024/panel-a.png",
                "https://acp.copernicus.org/articles/24/1/2024/panel-b.svg",
            ],
        )
        self.assertEqual(
            [alternative["panel_index"] for alternative in figure["alternatives"]],
            [1, 2],
        )
        graphic_table = next(
            asset
            for asset in extraction.assets
            if asset["kind"] == "table" and asset["key"] == "table-graphic"
        )
        self.assertEqual(graphic_table["table_render_kind"], "fallback")
        self.assertEqual(
            graphic_table["alternatives"][0]["url"],
            "https://acp.copernicus.org/articles/24/1/2024/table-2.png",
        )
        supplements = [
            asset for asset in extraction.assets if asset["kind"] == "supplementary"
        ]
        self.assertEqual(
            {asset["source_href"] for asset in supplements},
            {
                "data/supplement-1.csv",
                "https://example.test/supplement-2.zip",
            },
        )

    def test_copernicus_promotes_official_original_and_audits_preview_only(
        self,
    ) -> None:
        xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<article xmlns:xlink="http://www.w3.org/1999/xlink">
  <front><article-meta>
    <article-id pub-id-type="doi">{DOI}</article-id>
    <title-group><article-title>Copernicus image renditions</article-title></title-group>
  </article-meta></front>
  <body><sec><title>Results</title><p>{_article_body_text()}</p>
    <fig id="fig-original"><label>Figure 1</label><caption><p>Original.</p></caption>
      <inline-graphic xlink:href="figure-preview.png" specific-use="preview"/>
      <graphic xlink:href="figure-original.png" specific-use="original"/>
    </fig>
    <fig id="fig-preview"><label>Figure 2</label><caption><p>Preview.</p></caption>
      <inline-graphic xlink:href="preview-only.png" specific-use="preview"/>
    </fig>
  </sec></body>
</article>
""".encode()

        extraction = parse_copernicus_xml(
            xml,
            source_url=XML_URL,
            base_metadata={"doi": DOI},
        )

        self.assertIsNotNone(extraction)
        assert extraction is not None
        original = next(
            asset for asset in extraction.assets if asset.get("key") == "fig-original"
        )
        original_url = (
            "https://acp.copernicus.org/articles/24/1/2024/figure-original.png"
        )
        self.assertEqual(original["full_size_url"], original_url)
        self.assertEqual(original["download_url"], original_url)
        self.assertNotIn(
            "official_full_size_not_exposed", original.get("provenance", [])
        )

        preview = next(
            asset for asset in extraction.assets if asset.get("key") == "fig-preview"
        )
        self.assertFalse(preview.get("full_size_url"))
        self.assertEqual(preview["provenance"], ["official_full_size_not_exposed"])


def test_source_positions_roles_languages_and_links_survive_delivery():
    from paper_fetch.models.codec import article_from_payload

    abstract = b"<abstract xml:lang='en'><p>Same abstract.</p></abstract>"
    translated = b"<trans-abstract xml:lang='de'><p>Same abstract.</p></trans-abstract>"
    xml = _abstract_only_xml_fixture(
        body=f"""<body><p>{_article_body_text()}</p>
          <sec><title>Metrics</title><p>Repeated observation.</p>
           <wrapper><sec><title>Permissions</title><p>Download metrics remain here.</p></sec></wrapper>
           <sec><title>Permissions</title><p>Another observation.</p></sec>
           <notes notes-type="dataavailability"><title>Data statement</title><p>Data released.</p></notes>
           <disp-quote><p>Repeated observation.</p></disp-quote>
           <list><list-item><p>After both subsections.</p></list-item></list>
          </sec>
          <p>No heading after the section.</p>
        </body>""",
        back="""<back><ref-list><title>References</title>
          <ref id="r1"><mixed-citation>Article metrics, 2024. <ext-link xlink:href="https://doi.org/10.1000/abc">DOI</ext-link></mixed-citation></ref>
          <p>Reference dataset uses the same metrics.</p></ref-list></back>""",
    ).replace(
        b"<abstract><p>This XML exposes metadata and an abstract but no usable body text.</p></abstract>",
        abstract + translated,
    )
    landing = _landing_html(body="<nav>Website navigation and download tools.</nav>")
    client = CopernicusClient(
        RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(LANDING_URL, landing, "text/html"),
                ("GET", XML_URL): http_response(XML_URL, xml, "application/xml"),
            }
        ),
        {},
    )
    original = client.fetch_result(
        DOI, {"doi": DOI, "landing_page_url": LANDING_URL}, None
    ).article
    article = article_from_payload(original.to_dict())
    assert article is not None and article.quality.has_fulltext
    assert [(s.language, s.text) for s in article.sections if s.kind == "abstract"] == [
        ("en", "Same abstract."),
        ("de", "Same abstract."),
    ]
    assert [
        (s.heading, s.level, s.text)
        for s in article.sections
        if s.heading == "Permissions"
    ] == [
        ("Permissions", 3, "Download metrics remain here."),
        ("Permissions", 3, "Another observation."),
    ]
    parent = [s for s in article.sections if s.source_selector == "./body/sec[1]"]
    assert [s.kind for s in parent] == ["body", "body"]
    assert parent[0].text == "Repeated observation."
    assert parent[1].text == "> Repeated observation.\n\n- After both subsections."
    assert (
        next(s.kind for s in article.sections if s.text == "Data released.")
        == "data_availability"
    )
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert (
        markdown.count("Same abstract.") == 2
        and markdown.count("Repeated observation.") == 2
    )
    ordered = [
        "## Metrics",
        "Repeated observation.",
        "Download metrics remain here.",
        "Another observation.",
        "Data released.",
        "Repeated observation.",
        "After both subsections.",
        "No heading after the section.",
        "Reference dataset uses the same metrics.",
        "Article metrics, 2024.",
    ]
    index = 0
    for item in ordered:
        index = markdown.index(item, index) + len(item)
    assert (
        "10.1000/abc" in markdown
        and "Website navigation and download tools." not in markdown
    )


def test_nested_captions_and_notes_do_not_qualify_preview_as_fulltext():
    xml = _abstract_only_xml_fixture(
        body=f"""<body><sec><title>Results</title><sec><p>Brief text.
          <fig id="f1"><label>Figure 1</label><caption><p>{_article_body_text()}</p></caption></fig>
          Tail.</p></sec></sec></body>""",
        back=f"<back><notes><p>{_article_body_text()}</p></notes></back>",
    )
    transport = RecordingTransport(
        {
            ("GET", LANDING_URL): http_response(
                LANDING_URL, _landing_html(), "text/html"
            ),
            ("GET", XML_URL): http_response(XML_URL, xml, "application/xml"),
            ("GET", PDF_URL): RequestFailure(503, "Injected PDF failure.", url=PDF_URL),
        }
    )
    article = (
        CopernicusClient(transport, {})
        .fetch_result(DOI, {"doi": DOI, "landing_page_url": LANDING_URL}, None)
        .article
    )
    assert not article.quality.has_fulltext
    assert article.quality.content_kind == "abstract_only"
    assert any("enough body text" in message for message in article.quality.warnings)
    assert any(call["url"] == PDF_URL for call in transport.calls)
    markdown = article.to_ai_markdown(include_refs="all", max_tokens="full_text")
    assert "Brief text." in markdown and "Tail." in markdown and "Figure 1" in markdown


def test_legacy_xml_encoded_inline_tags_keep_scientific_angle_brackets():
    # Legacy Copernicus abstracts encode a second layer of inline HTML as XML
    # character data. A literal variable and a nearby real subscript are distinct.
    xml = _abstract_only_xml_fixture().replace(
        b"This XML exposes metadata and an abstract but no usable body text.",
        b"Use &lt;sample&gt; for the H&lt;sub&gt;2&lt;/sub&gt;O calculation.",
    )
    parsed = parse_copernicus_xml(xml, source_url=XML_URL)
    assert parsed is not None
    from bs4 import BeautifulSoup
    from markdown_it import MarkdownIt

    rendered = BeautifulSoup(
        MarkdownIt().render(parsed.abstract_sections[0]["text"]), "html.parser"
    )
    assert rendered.get_text().strip() == "Use <sample> for the H2O calculation."
    assert rendered.sub.get_text() == "2"


def test_direct_body_paragraph_and_distinct_reused_figure_survive():
    narrative = _article_body_text().strip()
    figures = "".join(
        f'<fig id="{identifier}"><label>Figure</label><caption><p>Same caption.</p></caption>'
        '<graphic xlink:href="same.png"/></fig>'
        for identifier in ("fig-a", "fig-b")
    )
    xml = _abstract_only_xml_fixture(
        body=f"<body><p>{narrative}</p>{figures}</body>"
    ).replace(
        b"This XML exposes metadata and an abstract but no usable body text.",
        narrative.encode(),
    )
    client = CopernicusClient(
        RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(
                    LANDING_URL, _landing_html(), "text/html"
                ),
                ("GET", XML_URL): http_response(XML_URL, xml, "application/xml"),
            }
        ),
        {},
    )
    article = client.fetch_result(
        DOI, {"doi": DOI, "landing_page_url": LANDING_URL}, None
    ).article
    assert article.quality.has_fulltext
    assert [(s.kind, s.source_selector) for s in article.sections] == [
        ("abstract", "./front/article-meta/abstract[1]"),
        ("body", "./body"),
    ]
    assert [a.anchor_key for a in article.assets if a.kind == "figure"] == [
        "fig-a",
        "fig-b",
    ]
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert markdown.count(narrative) == 2
    assert markdown.count("Same caption.") == 2
    assert (
        markdown.count(
            "![Figure](https://acp.copernicus.org/articles/24/1/2024/same.png)"
        )
        == 2
    )


def test_separate_copernicus_renditions_keep_intervening_text_and_attachment():
    extraction = parse_copernicus_xml(
        b"""<article><body><fig id="f"><label>Figure 1</label>
        <inline-graphic href="a.png" specific-use="preview"/>Panel commentary.
        <graphic href="b.png" specific-use="original"/>
        <supplementary-material href="notes.csv"><label>Panel data</label></supplementary-material>
        </fig></body></article>""",
        source_url=XML_URL,
    )
    figures = [asset for asset in extraction.assets if asset["kind"] == "figure"]
    assert [asset["key"] for asset in figures] == ["f", "f:panel:2"]
    positions = [
        extraction.markdown_text.index(item)
        for item in ("a.png)", "Panel commentary.", "b.png)", "[Panel data](")
    ]
    assert positions == sorted(positions)


def test_failed_copernicus_receipt_keeps_transport_facts_in_order(tmp_path):
    import pytest

    from paper_fetch.delivery.manifest_io import _error_payload
    from paper_fetch.delivery.receipts import receipt_from_record
    from paper_fetch.manifest import build_manifest_record
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.service import fetch_paper
    from paper_fetch.workflow.types import PaperFetchFailure

    class FailedRequests:
        def request(self, method, url, **kwargs):
            facts = dict(status_code=404, retryable=False)
            if "crossref.org" not in url and doi.startswith("10.5194/gmd"):
                if url.endswith(".pdf"):
                    facts = dict(
                        status_code=429, retryable=True, retry_after_seconds=45
                    )
                else:
                    facts = dict(
                        status_code=None,
                        error_category="timeout"
                        if url.endswith(".xml")
                        else "dns_error",
                        retryable=True,
                    )
            raise RequestFailure(
                **facts,
                message="private",
                url=url + "?signature=private",
                body=b"private",
                headers={"Cookie": "private"},
            )

    for doi in (
        "10.5194/wcd-2-639-2021",
        "10.5194/gmd-15-1875-2022",
        "10.1175/JCLI-D-22-0414.1",
    ):
        with (
            mock.patch("paper_fetch.auth.has_verified_ams_profile", return_value=True),
            RuntimeContext(
                env={}, transport=FailedRequests(), artifact_mode="none"
            ) as context,
        ):
            with pytest.raises(PaperFetchFailure) as failed:
                fetch_paper(doi, context=context)
        error = failed.value
        record = build_manifest_record(
            tool_version="8.5.2",
            index=1,
            attempt=1,
            query=doi,
            request_parameters={},
            asset_profile="none",
            trace=error.trace,
            error=_error_payload(error),
        )
        receipt = receipt_from_record(record, tmp_path / "manifest.json")
        details = receipt["failure_details"]
        assert "private" not in str(details)
        assert details[0]["provider"] == "crossref" and details[0]["http_status"] == 404
        routes = [d for d in details if d["stage"] == "fulltext"]
        if doi.startswith("10.1175"):
            assert [d["code"] for d in routes] == [
                "empty_html_attempts",
                "empty_pdf_attempts",
            ]
            continue
        assert [d["route"] for d in routes] == ["landing", "xml", "direct_pdf"]
        assert all(d["provider"] == "copernicus" for d in routes)
        if doi.startswith("10.5194/gmd"):
            assert [d["error_category"] for d in routes[:2]] == ["dns_error", "timeout"]
            assert all(d["retryable"] for d in routes)
            assert (
                routes[2]["http_status"] == 429
                and routes[2]["retry_after_seconds"] == 45
            )
        else:
            assert all(d["http_status"] == 404 and not d["retryable"] for d in routes)


def test_copernicus_multiple_pdf_attempts_and_unknown_retry():
    import pytest

    alternate = LANDING_URL + "other.pdf"
    client = CopernicusClient(
        RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(
                    LANDING_URL, _landing_html(pdf_url=alternate), "text/html"
                ),
                ("GET", XML_URL): RequestFailure(None, "timeout", url=XML_URL),
                ("GET", alternate): RequestFailure(
                    None, "unknown", error_category="dns_error", url=alternate
                ),
                ("GET", PDF_URL): RequestFailure(
                    404, "not found", url=PDF_URL, retryable=False
                ),
            }
        ),
        {},
    )
    with pytest.raises(ProviderFailure) as failed:
        client.fetch_raw_fulltext(DOI, {"doi": DOI, "landing_page_url": LANDING_URL})
    events = [e for e in failed.value.trace if e.provider == "copernicus" and e.attempt]
    assert [
        (e.route, e.http_status, e.error_category, e.retryable) for e in events
    ] == [
        ("xml", None, None, None),
        ("direct_pdf", None, "dns_error", None),
        ("direct_pdf", 404, None, False),
    ]

from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from paper_fetch.http import DEFAULT_FULLTEXT_TIMEOUT_SECONDS, RequestFailure
from paper_fetch.models.render import render_provider_preview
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
    def test_download_boxes_require_the_article_file_and_an_equivalent_row(self):
        """Constructed variant of the desktop and mobile download lists."""
        from dataclasses import replace

        from paper_fetch.runtime import RuntimeContext
        from tests.support.verification.source_audit import audit_supplementary

        file = "acp-24-1-2024-supplement.zip"
        row = f'<li><a class="triangle" href="{file}">Supplement</a> (500 KB)</li>'
        neighbours = "".join(
            f'<li><a class="triangle" href="{url}">Supplement</a></li>'
            for url in (
                PDF_URL,
                XML_URL,
                "acp-24-2-2024-supplement.zip",
                "https://other.example/" + file,
            )
        )
        body = f'<a href="{file}">Supplement</a>' + "".join(
            f'<div id="{box}" class="widget">'
            f'<ul class="additional_info">{control}{neighbours}</ul></div>'
            for box, control in (
                ("oldMobileDownloadBox", row.replace("(500 KB)", "Additional data")),
                ("downloadBoxOneColumn", row),
                ("leftColumnExtras", row),
            )
        )
        transport = RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(
                    LANDING_URL, _landing_html(body=body), "text/html"
                )
            }
        )
        with RuntimeContext(env={}, transport=transport, asset_profile="none") as ctx:
            index, _ = CopernicusClient(transport, {}).fetch_supplementary(
                DOI, {"doi": DOI, "landing_page_url": LANDING_URL}, None, context=ctx
            )
        self.assertFalse(audit_supplementary(index, "copernicus")["checks"]["issues"])
        entries = index._sources.attachments["primary"]
        self.assertEqual(len(entries), 3)
        self.assertIsNone(entries[0].equivalent_to)
        self.assertEqual(entries[1].equivalent_to, entries[2].source)
        self.assertEqual(len(index.object_registry.objects), 2)
        self.assertEqual(
            [(r["url"], r["caption"], len(r["origins"])) for r in index.assets],
            [
                (LANDING_URL + file, "Additional data", 1),
                (LANDING_URL + file, "(500 KB)", 2),
            ],
        )
        index._sources.attachments["primary"] = (
            replace(entries[0], equivalent_to=entries[2].source),
            *entries[1:],
        )
        issues = audit_supplementary(index, "copernicus")["checks"]["issues"]
        self.assertIn("source_unclaimed", [i["code"] for i in issues])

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

    def test_inline_material_keeps_the_sentence_and_its_bound_control(self):
        from dataclasses import replace

        from paper_fetch.models.codec import article_from_payload
        from tests.support.verification.source_audit import audit_source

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
        payload = client.fetch_raw_fulltext(
            DOI, {"doi": DOI, "landing_page_url": LANDING_URL}
        )
        article = article_from_payload(
            client.to_article_model({"doi": DOI}, payload).to_dict()
        )
        (section,) = (s for s in article.sections if s.kind == "supplementary")
        self.assertEqual(
            section.text,
            f"Supplement at [supplement](https://doi.org/{DOI}-supplement).",
        )
        (paragraph,) = section.segments
        before, link, tail = paragraph.content
        (attachment,) = (
            obj
            for obj in article.object_registry.objects.values()
            if obj.kind == "attachment"
        )
        self.assertEqual(link.target_object_id, attachment.object_id)
        self.assertFalse(audit_source(payload.content, article)["checks"]["issues"])
        for damaged in (
            (link, tail),
            (before, link),
            (before, replace(link, destination="https://other.test/file"), tail),
        ):
            section.segments = (replace(paragraph, content=damaged),)
            issues = audit_source(payload.content, article)["checks"]["issues"]
            self.assertIn(
                "reference_target_mismatch"
                if len(damaged) == 3
                else "inline_semantics_lost",
                [i["code"] for i in issues],
            )
        section.segments = ()
        self.assertIn(
            "block_missing",
            [
                i["code"]
                for i in audit_source(payload.content, article)["checks"]["issues"]
            ],
        )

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
        article = client.to_article_model({"doi": DOI}, payload)
        markdown = article.to_ai_markdown(asset_profile="all", include_refs="none")
        self.assertEqual(
            [line for line in markdown.splitlines() if line.startswith("## ")],
            [
                "## Abstract",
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
        markdown = render_provider_preview(extraction.body_sections)
        self.assertIn("Introduction", markdown)
        self.assertIn("$$", markdown)
        self.assertIn("| Season | Value |", markdown)
        self.assertNotIn("<article", markdown)
        self.assertTrue(
            [asset for asset in extraction.assets if asset["kind"] == "figure"]
        )
        self.assertTrue(
            [asset for asset in extraction.assets if asset["kind"] == "supplementary"]
        )
        self.assertEqual(extraction.references[0]["doi"], "10.1000/example")
        self.assertIn("Data availability", markdown)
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
        self.assertEqual(graphic_table["table_render_kind"], "image")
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
        MarkdownIt().render(parsed.abstract_sections[0].text), "html.parser"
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
    markdown = render_provider_preview(extraction.body_sections)
    positions = [
        markdown.index(item)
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


def test_mixed_citation_year_comes_from_label_or_publication_slot():
    """Constructed controls for printed years, access dates and DOI digits."""
    extraction = parse_copernicus_xml(
        b"""<article xmlns:xlink="http://www.w3.org/1999/xlink"><back><ref-list>
        <ref><label>Li et al.(2018b)Li and Chen</label><mixed-citation>Li and Chen: Results for 1999-2015.</mixed-citation></ref>
        <ref><label>2</label><mixed-citation>Archive, last access: 13 September 2020.</mixed-citation></ref>
        <ref><label>3</label><mixed-citation>Records (last access: 2 April 2024), September 2020.</mixed-citation></ref>
        <ref><label>4</label><mixed-citation>Results <year>2007</year>, last access: 4 May 2021.</mixed-citation></ref>
        <ref><label>5</label><mixed-citation>Study, <ext-link xlink:href="https://doi.org/10.5194/example-1998">10.5194/example-1998</ext-link>, 2021..</mixed-citation></ref>
        <ref><label>6</label><mixed-citation>Study, <ext-link xlink:href="https://doi.org/10.5194/example-1998">10.5194/example-1998</ext-link>..</mixed-citation></ref>
        <ref><label>7</label><mixed-citation>Archive, records through 2021..</mixed-citation></ref>
        </ref-list></back></article>""",
        source_url=XML_URL,
    )
    assert [(r["label"], r["year"]) for r in extraction.references] == [
        (None, "2018"),
        ("2", None),
        ("3", "2020"),
        ("4", "2007"),
        ("5", "2021"),
        ("6", None),
        ("7", None),
    ]
    assert extraction.references[0]["raw"] == "Li and Chen: Results for 1999-2015."
    assert extraction.references[4]["raw"].endswith(", 2021..")


def test_copernicus_citation_notes_and_empty_section_labels():
    """Constructed controls for pre/post notes, explicit labels and mixed text."""
    from paper_fetch.models.segments import Link, Text, walk_content

    xml = b"""<article><body><sec id="methods"><label>2.1</label><title>Methods</title>
      <p>See Sect. <xref ref-type="sec" rid="methods"/> and
        <xref ref-type="sec" rid="methods">our protocol</xref>.</p>
      <p>Measured <xref ref-type="bibr" id="paren.1" rid="a b"><named-content content-type="pre">e.g.,</named-content><named-content content-type="post">see <italic>Appendix</italic> S2</named-content></xref> here.</p>
      <p>Printed <xref ref-type="bibr" rid="b">Smith <named-content content-type="post">p. 5</named-content></xref> already.</p>
      </sec></body><back><ref-list>
      <ref id="a"><label>Li
      et al.(2024a)Li and Wu</label><mixed-citation>Li and Wu, 2024a.</mixed-citation></ref>
      <ref id="b"><label>Smith(2022)</label><mixed-citation>Smith, 2022.</mixed-citation></ref>
      </ref-list></back></article>"""
    extracted = parse_copernicus_xml(xml, source_url=XML_URL)
    preview = render_provider_preview(extracted.body_sections)
    assert f"See Sect. [2.1]({XML_URL}#methods) and our protocol." in preview
    assert (
        f"Measured (e.g., [Li et al., 2024a]({XML_URL}#a); "
        f"[Smith, 2022]({XML_URL}#b), see *Appendix* S2) here."
    ) in preview
    assert "Printed Smith p. 5 already." in preview
    assert "Li and Wu" not in preview
    assert [(r["year"], r["label"]) for r in extracted.references] == [
        ("2024", None),
        ("2022", None),
    ]
    citation = [
        item
        for item in walk_content(extracted.body_sections[0].segments)
        if item.source.node_path.endswith("/p[2]/xref[1]")
    ]
    assert [
        (i.source.ordinal, i.target_ids) for i in citation if isinstance(i, Link)
    ] == [
        (0, ("a",)),
        (1, ("b",)),
    ]
    assert [
        (i.source.ordinal, i.value)
        for i in citation
        if isinstance(i, Text) and i.source.role == "tail"
    ] == [(1, "; "), (2, ", "), (0, " here.")]


def test_copernicus_float_with_two_cals_groups_and_empty_xref():
    """Constructed float variant of a table with independent CALS groups."""
    extraction = parse_copernicus_xml(
        b"""<article xmlns:oasis="http://docs.oasis-open.org/ns/oasis-exchange/table">
        <body><sec><title>Results</title><p>Table <xref ref-type="table" rid="soil"/> records salinity.</p></sec></body>
        <floats-group><table-wrap id="soil"><label>Table 4</label><caption><p>Soil properties.</p></caption>
        <oasis:table>
        <oasis:tgroup cols="2"><oasis:tbody><oasis:row><oasis:entry>Salinity</oasis:entry><oasis:entry>0.25</oasis:entry></oasis:row></oasis:tbody></oasis:tgroup>
        <oasis:tgroup cols="1"><oasis:tbody><oasis:row><oasis:entry>Cottonseed meal</oasis:entry></oasis:row></oasis:tbody></oasis:tgroup>
        </oasis:table></table-wrap></floats-group></article>""",
        source_url=XML_URL,
    )
    (table,) = extraction.sources.registry.objects.values()
    assert table.source_anchor == "soil"
    assert [len(part.grid[0]) for part in table.parts] == [2, 1]
    text = render_provider_preview(extraction.body_sections)
    assert text.count("Table 4") == 2
    assert (
        text.index("records salinity.")
        < text.index("Soil properties.")
        < text.index("0.25")
        < text.index("Cottonseed meal")
    )


def test_copernicus_author_year_keeps_a_campaign_year_in_the_group_name():
    """Constructed group name, parenthetical citation and original XML tail."""
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.inline_fidelity import check_content

    xml = b"""<article><body><sec><title>Data</title><p>
        See <xref ref-type="bibr" id="paren.1" rid="r1"/> for details.</p></sec></body>
        <back><ref-list><ref id="r1"><label>Field 2018 Team(2020)</label>
        <mixed-citation>Field 2018 Team, 2020.</mixed-citation></ref></ref-list></back>
        </article>"""
    extracted = parse_copernicus_xml(xml, source_url=XML_URL)
    assert (
        f"([Field 2018 Team, 2020]({XML_URL}#r1)) for details."
        in render_provider_preview(extracted.body_sections)
    )
    assert extracted.references[0]["year"] == "2020"
    checks = Checks()
    expected = [("citation", "Field 2018 Team(2020)")]
    check_content(checks, "r1", "body", expected, [("text", "Field 2018 Team, 2020")])
    assert not checks.issues
    check_content(checks, "r1", "body", expected, [("text", "Field 2018")])
    assert "reference_target_mismatch" in checks.codes("G4")


def test_copernicus_math_evidence_requires_each_operator():
    """Constructed MathML and compiler-output pairs for the observed operators."""
    from xml.etree import ElementTree

    from paper_fetch.models.segments import MathInline, SourceRef
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.formula_fidelity import check_formula

    for expression, expected, corrupt in [
        ("<mo>⪆</mo><mn>200</mn>", r"\gtrapprox 200", ">200"),
        (r"<mo>\</mo>", r"\backslash", "/"),
        (
            '<munder><mo movablelimits="false">lim&#x2061;</mo>'
            "<mrow><mi>p</mi><mo>→</mo><mi>∞</mi></mrow></munder>",
            "\\operatorname{lim\u2061}" + r"\limits_{p\rightarrow\infty}",
            r"\operatorname{lim}\limits_{p\rightarrow 0}",
        ),
    ]:
        node = ElementTree.fromstring(f"<math>{expression}</math>")
        source = SourceRef("primary", "/math[1]", "formula")
        checks = Checks()
        assert check_formula(
            checks, node, MathInline(source, expected), source="math", target="body"
        )
        assert not checks.issues
        assert not check_formula(
            checks, node, MathInline(source, corrupt), source="math", target="body"
        )
        assert "inline_semantics_lost" in checks.codes("G2")


def test_copernicus_pipe_cell_emphasis_follows_the_reader_nesting():
    """Constructed variant of the italic and bold value in the HESS table."""
    from tests.support.markdown_presentation import markdown_soup
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.inline_fidelity import (
        check_content,
        markdown_events,
    )

    xml = (
        _xml_fixture()
        .replace(b"1</td>", b"<italic><bold>2.413</bold></italic></td>")
        .replace(b"2</td>", b"<bold><italic>4</italic></bold></td>")
    )
    extracted = parse_copernicus_xml(xml, source_url=XML_URL)
    markdown = render_provider_preview(extracted.body_sections)
    assert "***2.413***" in markdown
    table = markdown_soup(markdown).table
    assert table.select_one("td em > strong").text == "2.413"
    assert table.select_one("td strong > em").text == "4"
    events = list(markdown_events("***2.413***", pipe=True))
    assert events == [
        ("em", ""),
        ("strong", ""),
        ("text", "2.413"),
        ("/strong", ""),
        ("/em", ""),
    ]
    for broken in ("**2.413**", "<strong><em>2.413</em></strong>"):
        checks = Checks()
        check_content(
            checks, "entry", "table", events, markdown_events(broken), rendered=True
        )
        assert "inline_semantics_lost" in checks.codes("G2")


def test_empty_copernicus_references_keep_native_targets_and_visible_labels():
    from xml.etree import ElementTree as ET

    from paper_fetch.extraction.source_ledger import DocumentSources
    from paper_fetch.providers._article_markdown_copernicus import (
        _restore_empty_object_xrefs,
    )

    # Minimal variant of gmd-10-1069-2017. The appendix is referenced as a section.
    root = ET.fromstring("""<article><body><sec id="Ch1.S2"><title>Algorithms</title>
    <p><xref ref-type="sec" rid="Ch1.S2"/> <xref ref-type="sec" rid="App1.Ch1.S1"/>
    <xref ref-type="fig" rid="Ch1.F1"/> <xref ref-type="fig" rid="Ch1.F2"/>
    <xref ref-type="fig" rid="Ch1.S2"/> <xref ref-type="fig" rid="Ch1.F1">original</xref></p>
    <fig id="Ch1.F1"/><fig id="Ch1.F2"><label>Figure 2</label></fig></sec></body>
    <back><app-group><app id="App1.Ch1.S1"><title>Appendix title</title></app></app-group></back></article>""")
    _restore_empty_object_xrefs(
        root, XML_URL, DocumentSources.xml(ET.tostring(root), XML_URL, root)
    )
    refs = list(root.iter("xref"))
    assert [r.text for r in refs] == [
        "Algorithms",
        "Appendix title",
        "Ch1.F1",
        "Figure 2",
        None,
        "original",
    ]
    assert refs[1].get("href") == XML_URL + "#App1.Ch1.S1"


def test_equation_xref_requires_a_unique_display_row():
    from xml.etree import ElementTree as ET

    from paper_fetch.extraction.source_ledger import DocumentSources
    from paper_fetch.providers._article_markdown_copernicus import (
        _restore_empty_object_xrefs,
    )

    row = '<mlabeledtr id="e1"><mtd>1</mtd><mtd><mi>x</mi></mtd></mlabeledtr>'
    for container, content in (("disp-formula", row + row), ("inline-formula", row)):
        root = ET.fromstring(
            f'<article><xref ref-type="disp-formula" rid="e1"/><{container}><math><mtable>{content}</mtable></math></{container}></article>'
        )
        _restore_empty_object_xrefs(
            root, XML_URL, DocumentSources.xml(ET.tostring(root), XML_URL, root)
        )
        assert root.find("xref").text is None


def test_unresolved_equation_reference_is_reported_after_assembly():
    from paper_fetch.workflow.acceptance.source_audit import verify_article_sources

    xml = _xml_fixture(
        body_text=_article_body_text() + '<xref ref-type="disp-formula" rid="missing"/>'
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
    article = client.to_article_model({"doi": DOI}, payload)
    verify_article_sources(payload.content, article)
    issues = article.source_evidence["checks"]["issues"]
    assert any(
        v["code"] == "reference_target_mismatch"
        and "/xref[" in v["source"]
        and v["target"] == "disp-formula"
        for v in issues
    )


def test_copernicus_landing_numbers_need_matching_identity_kind_and_unique_id():
    from xml.etree.ElementTree import fromstring

    from bs4 import BeautifulSoup

    from tests.support.verification.source_coverage import copernicus_panel_labels

    table = '<div class="table-wrap" id="tab1"><div class="caption"><p><strong class="caption-number">Table 3</strong></p></div></div>'
    figure = '<div class="fig" id="fig1"><div class="caption"><p><strong class="caption-number">Figure A2</strong></p></div></div>'
    landing = _landing_html(body=table + figure).decode()
    raw = (
        _xml_fixture()
        .replace(b"<label>Table 1</label>", b"")
        .replace(b"<label>Figure 1</label>", b"")
        .replace(
            b"<p>Copernicus",
            b'<p>Fig. <xref ref-type="fig" rid="fig1"/> and Table <xref ref-type="table" rid="tab1"/>. Copernicus',
            1,
        )
    )
    transport = RecordingTransport(
        {
            ("GET", LANDING_URL): http_response(
                LANDING_URL, landing.encode(), "text/html"
            ),
            ("GET", XML_URL): http_response(XML_URL, raw, "application/xml"),
        }
    )
    client = CopernicusClient(transport, {})
    payload = client.fetch_raw_fulltext(
        DOI, {"doi": DOI, "landing_page_url": LANDING_URL}
    )
    article = client.to_article_model({"doi": DOI}, payload)
    body = article.to_ai_markdown(max_tokens="full_text")
    assert f"Fig. [A2]({XML_URL}#fig1) and Table [3]({XML_URL}#tab1)." in body
    assert "**Table 3**" in body and "**Figure A2**" in body
    assert payload.content.source_inputs.resources["landing.html"] == landing.encode()
    for page in (
        landing.replace(DOI, "10.5194/acp-24-2-2024"),
        landing + table,
        landing.replace("table-wrap", "fig"),
        landing.replace("tab1", "tab2"),
    ):
        result = parse_copernicus_xml(raw, source_url=XML_URL, landing_html=page)
        assert "Table 3" not in render_provider_preview(result.body_sections)
        assert "tab1" not in copernicus_panel_labels(
            fromstring(raw), BeautifulSoup(page, "lxml")
        )
    existing = parse_copernicus_xml(
        _xml_fixture(), source_url=XML_URL, landing_html=landing
    )
    assert "**Table 1**" in render_provider_preview(existing.body_sections)


def test_copernicus_unwraps_paired_font_controls_for_split_fences_and_text():
    from paper_fetch.providers._article_markdown_copernicus import (
        _unwrap_split_math_fonts,
    )
    from paper_fetch.xml_security import parse_xml

    raw = rb"""<math><mrow><?xmltex \hack{\hbox\bgroup\fontsize{8.8}{8.8}\selectfont$\displaystyle}?>
        <mfenced open="(" close=""><mi>x</mi></mfenced><?xmltex \hack{$\egroup}?>
        </mrow></math>"""
    closed = raw.replace(b'close=""', b'close=")"')
    literal = closed.replace(b"</mfenced>", b"</mfenced><mtext>A_B</mtext>")
    for sample, expected in (
        (raw, 0),
        (closed, 2),
        (literal, 0),
        (literal.replace(b"egroup", b"other"), 2),
        (
            literal.replace(
                b"<mtext>A_B</mtext>", b"<msub><mi>A</mi><mi>B</mi></msub>"
            ),
            2,
        ),
        (raw.replace(b"fontsize", b"unknown"), 2),
        (raw.replace(b"egroup", b"unknown"), 2),
    ):
        root = parse_xml(sample, source="Copernicus", retain_instructions=True)
        _unwrap_split_math_fonts(root)
        assert len(list(root.iter("{urn:paper-fetch:xml}instruction"))) == expected
        assert root.findtext(".//mfenced/mi") == "x"


def test_copernicus_only_lifts_the_unique_number_of_a_continued_equation():
    from xml.etree.ElementTree import fromstring

    from paper_fetch.extraction.source_ledger import DocumentSources
    from paper_fetch.providers._article_markdown_copernicus import (
        _restore_aligned_formula_labels,
    )

    part = "<mtr><mtd><mi>a</mi></mtd></mtr>"
    numbered = "<mlabeledtr><mtd>3</mtd><mtd><mi>b</mi></mtd></mlabeledtr>"
    for label, rows, expected in (
        ("", part + numbered, "3"),
        ("<label>A</label>", part + numbered, "A"),
        ("", numbered, None),
        ("", part + numbered * 2, None),
        ("", part + numbered.replace("3", ""), None),
    ):
        raw = f"<article><disp-formula>{label}<math><mtable>{rows}</mtable></math></disp-formula></article>".encode()
        root = fromstring(raw)
        sources = DocumentSources.xml(raw, XML_URL, root)
        _restore_aligned_formula_labels(root, sources)
        assert root.findtext("disp-formula/label") == expected


def test_copernicus_keeps_distinct_references_beside_inline_notes():
    from dataclasses import replace

    from tests.support.verification.source_audit import audit_source

    # Minimal variants of the paragraph and definition in gmd-9-2809-2016.
    pair = (
        'Data<xref ref-type="fn" rid="n"><sup>16</sup></xref>'
        '<fn symbol="16" id="n"><p>Site note.</p></fn>, then text.'
    )
    raw = _xml_fixture().replace(_article_body_text().encode(), pair.encode(), 1)
    client = CopernicusClient(
        RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(
                    LANDING_URL, _landing_html(), "text/html"
                ),
                ("GET", XML_URL): http_response(XML_URL, raw, "application/xml"),
            }
        ),
        {},
    )
    payload = client.fetch_raw_fulltext(DOI, {"doi": DOI})
    article = client.to_article_model({"doi": DOI}, payload)
    assert not audit_source(payload.content, article)["checks"]["issues"]
    [section] = [
        s for s in article.sections if "Data<sup>16</sup>, then text." in s.text
    ]
    paragraph, *rest = section.segments
    before, link, after = paragraph.content
    assert link.target_ids == ("n",)
    for changed in ((before, link, *link.children, after), (before, after)):
        section.segments = (replace(paragraph, content=changed), *rest)
        issues = audit_source(payload.content, article)["checks"]["issues"]
        assert "inline_semantics_lost" in {i["code"] for i in issues}

    for sample, expected in (
        (pair.replace('rid="n"', 'rid="other"'), "Data<sup>16</sup><sup>16</sup>"),
        (pair.replace(">16<", ">10<"), "Data<sup>10</sup><sup>16</sup>"),
        (pair.replace("</xref>", "</xref> and more"), "and more<sup>16</sup>,"),
    ):
        raw = _xml_fixture().replace(_article_body_text().encode(), sample.encode(), 1)
        parsed = parse_copernicus_xml(raw, source_url=XML_URL)
        body = render_provider_preview(parsed.body_sections)
        assert expected in body
        assert body.count("Site note.") == 1


def test_appendix_footnotes_leave_table_notes_in_the_grid():
    raw = _xml_fixture().replace(
        b"<app-group>",
        b"""<app-group><app><title>Data</title>
        <p>First<fn><label>*</label><p>Dataset note.</p></fn>, then last.</p>
        <table-wrap id="t2"><label>Table A</label>
        <table><tbody><tr><td>42</td></tr></tbody></table>
        <table-wrap-foot><fn><p>Table note.</p></fn></table-wrap-foot></table-wrap></app>""",
    )
    parsed = parse_copernicus_xml(raw, source_url=XML_URL)
    [notes] = [s for s in parsed.body_sections if s.heading == "Notes"]
    assert "Dataset note." in notes.text and "Table note." not in notes.text
    body = render_provider_preview(parsed.body_sections)
    assert r"First<sup>\*</sup>, then last." in body
    assert body.count("Table note.") == 1


def test_wrapped_author_initials_and_unparsed_reference_label_keep_their_text():
    xml = b"""<article><front><article-meta>
    <contrib-group><contrib contrib-type="author"><name>
    <surname>Li</surname><given-names>A.
    B.</given-names></name><ext-link>https://orcid.org/0000-0003-2348-7854</ext-link>
    </contrib></contrib-group></article-meta></front>
    <body><sec><p>See the survey.</p></sec></body>
    <back><ref-list><ref><label>Survey et al.(202b)Chen,
    Wu</label><mixed-citation>Survey of the data.</mixed-citation></ref></ref-list></back>
    </article>"""
    extracted = parse_copernicus_xml(xml, source_url=XML_URL)
    assert extracted.metadata["authors"] == ["A. B. Li"]
    assert "A. B. Li: [ORCID" in render_provider_preview(extracted.body_sections)
    [reference] = extracted.references
    assert reference["label"] == "Survey et al.(202b)Chen, Wu"
    assert reference["year"] is None


def test_copernicus_appendix_grid_matches_one_xml_table_with_its_citation():
    from tests.support.verification.source_audit import audit_source

    # Compact versions of the unnumbered tables in essd-14-4251-2022.
    xml = _abstract_only_xml_fixture(
        body=f"<body><sec><title>Study</title><p>{_article_body_text()}</p></sec></body>",
        back="""<back><app-group><app id="app1"><title>Terms</title><p>
          <table-wrap id="Taba" position="anchor"><table xmlns="http://docs.oasis-open.org/ns/oasis-exchange/table">
          <tgroup cols="2"><colspec colname="col1"/><colspec colname="col2"/><tbody>
            <row><entry colname="col1">AP</entry><entry colname="col2">Average precision</entry></row>
            <row><entry colname="col1"/><entry colname="col2">Data by <xref xmlns="" ref-type="bibr" rid="ref1"/></entry></row>
          </tbody></tgroup></table></table-wrap></p></app></app-group>
          <ref-list><ref id="ref1"><label>Zhang et al.(2021)Zhang, Tian</label>
          <mixed-citation>Zhang and Tian, 2021.</mixed-citation></ref></ref-list></back>""",
    )
    table = f"""<div class="table-wrap tabular" id="Taba"><table><tbody>
      <tr><td>AP</td><td>Average precision</td></tr>
      <tr><td></td><td>Data by <span class="cit"><a href="{LANDING_URL}#ref1">Zhang et al.</a> (<a href="{LANDING_URL}#ref1">2021</a>)</span></td></tr>
    </tbody></table></div>"""
    page = f"""<div class="article"><a href="{XML_URL}">XML</a>
      <div class="app sec"><div class="h1" id="app1">Terms</div>{table}</div></div>"""

    def issues(html):
        transport = RecordingTransport(
            {
                ("GET", LANDING_URL): http_response(
                    LANDING_URL, _landing_html(body=html), "text/html"
                ),
                ("GET", XML_URL): http_response(XML_URL, xml, "application/xml"),
            }
        )
        client = CopernicusClient(transport, {})
        payload = client.fetch_raw_fulltext(DOI, {"doi": DOI})
        article = client.to_article_model({"doi": DOI}, payload)
        return audit_source(payload.content, article)["checks"]["issues"]

    assert not issues(page)
    for changed in (
        page.replace("Taba", "Tabb"),
        page.replace("app1", "app2"),
        page.replace(table, table + table),
        page.replace("Average precision", "Average loss"),
        page.replace("<td></td>", "<td>AP</td>"),
        page.replace("#ref1", "#ref2", 1),
        page.replace("2021", "2022"),
    ):
        assert {"object_missing", "table_part_missing"} <= {
            i["code"] for i in issues(changed)
        }

from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from unittest import mock

from paper_fetch.extraction.html.signals import HtmlExtractionFailure
from paper_fetch.http import RequestFailure
from paper_fetch.providers import (
    _elsevier_api,
    _elsevier_assets,
    _elsevier_xml,
    _pdf_common,
    _springer_authors,
    _springer_html,
)
from paper_fetch.providers import (
    _springer_dom as springer_dom,
)
from paper_fetch.providers import (
    _springer_markdown as springer_markdown,
)
from paper_fetch.providers import elsevier as elsevier_provider
from paper_fetch.providers import (
    springer as springer_provider,
)
from paper_fetch.providers import (
    wiley as wiley_provider,
)
from paper_fetch.providers._pdf_common import PdfFetchFailure
from paper_fetch.providers.base import (
    ProviderContent,
    ProviderFailure,
    RawFulltextPayload,
)
from paper_fetch.providers.browser_runtime import types as browser_types
from paper_fetch.providers.browser_runtime.types import BrowserWarmResult
from paper_fetch.reason_codes import NO_ACCESS
from paper_fetch.runtime import RuntimeContext
from paper_fetch.tracing import trace_event
from tests.golden_criteria import golden_criteria_scenario_asset
from tests.provider_benchmark_samples import (
    WILEY_PDF_FALLBACK_SAMPLE,
    provider_benchmark_sample,
)
from tests.support._browser_workflow_deps import (
    browser_runtime_config,
    install_browser_workflow_deps,
)
from tests.support._paper_fetch_support import RecordingTransport, fulltext_pdf_bytes
from tests.support.trace import trace_facts
from tests.support.transport import RecordedStreamTransport

ELSEVIER_SAMPLE = provider_benchmark_sample("elsevier")
SPRINGER_SAMPLE = provider_benchmark_sample("springer")
WILEY_SAMPLE = provider_benchmark_sample("wiley")
WILEY_PDF_SAMPLE = WILEY_PDF_FALLBACK_SAMPLE


def _payload_availability_diagnostics(
    raw_payload: RawFulltextPayload,
) -> dict[str, object]:
    assert raw_payload.content is not None
    return dict(raw_payload.content.diagnostics.get("availability_diagnostics") or {})


def _payload_events(raw_payload: RawFulltextPayload) -> list[str]:
    return [
        trace_event(event.stage, event.component, event.outcome)
        for event in raw_payload.trace
        if trace_event(event.stage, event.component, event.outcome)
    ]


class PublisherWaterfallTests(unittest.TestCase):
    def test_elsevier_official_plain_text_uses_body_sufficiency(self) -> None:
        raw_payload = RawFulltextPayload(
            provider="elsevier",
            content=replace(
                ProviderContent(
                    route_kind="official",
                    source_url="https://api.elsevier.com/content/article/doi/example",
                    content_type="text/plain",
                    body=(
                        "# Example Article\n\n## Results\n\n" + "Body text " * 120
                    ).encode("utf-8"),
                    reason="Downloaded full text from the official Elsevier API.",
                ),
                source_url="https://api.elsevier.com/content/article/doi/example",
                content_type="text/plain",
                body=(
                    "# Example Article\n\n## Results\n\n" + "Body text " * 120
                ).encode("utf-8"),
            ),
        )
        client = elsevier_provider.ElsevierClient(
            transport=mock.Mock(), env={"ELSEVIER_API_KEY": "secret"}
        )

        usable = client._official_payload_is_usable(
            {"doi": "10.1016/example", "title": "Example Article"},
            raw_payload,
        )

        self.assertTrue(usable)
        diagnostics = _payload_availability_diagnostics(raw_payload)
        self.assertEqual(diagnostics["content_kind"], "fulltext")
        self.assertTrue(diagnostics["accepted"])
        self.assertEqual(diagnostics["reason"], "body_sufficient")

    def test_elsevier_official_xml_without_body_sections_is_unusable(self) -> None:
        raw_payload = RawFulltextPayload(
            provider="elsevier",
            content=replace(
                ProviderContent(
                    route_kind="official",
                    source_url="https://api.elsevier.com/content/article/doi/example",
                    content_type="text/xml",
                    body=b"<xml />",
                    reason="Downloaded full text from the official Elsevier API.",
                ),
                source_url="https://api.elsevier.com/content/article/doi/example",
                content_type="text/xml",
                body=b"<xml />",
            ),
        )
        fake_article = mock.Mock()
        fake_article.quality = mock.Mock(has_fulltext=True)
        fake_article.sections = [mock.Mock(kind="abstract", text="Abstract only.")]
        fake_article.assets = []
        fake_article.metadata = mock.Mock(title="Example Article")
        client = elsevier_provider.ElsevierClient(
            transport=mock.Mock(), env={"ELSEVIER_API_KEY": "secret"}
        )

        with mock.patch.object(client, "to_article_model", return_value=fake_article):
            usable = client._official_payload_is_usable(
                {"doi": "10.1016/example", "title": "Example Article"},
                raw_payload,
            )

        self.assertFalse(usable)
        diagnostics = _payload_availability_diagnostics(raw_payload)
        self.assertEqual(diagnostics["content_kind"], "abstract_only")
        self.assertFalse(diagnostics["accepted"])
        self.assertEqual(diagnostics["reason"], "structured_missing_body_sections")

    def test_elsevier_falls_back_to_official_pdf_when_xml_is_unusable(self) -> None:
        doi = ELSEVIER_SAMPLE.doi
        metadata = {
            "doi": doi,
            "title": ELSEVIER_SAMPLE.title,
            "landing_page_url": ELSEVIER_SAMPLE.landing_url,
            "fulltext_links": [],
        }
        xml_payload = RawFulltextPayload(
            provider="elsevier",
            content=replace(
                ProviderContent(
                    route_kind="official",
                    source_url="https://api.elsevier.com/content/article/doi/example",
                    content_type="text/xml",
                    body=b"<xml />",
                    reason="Downloaded full text from the official Elsevier API.",
                ),
                source_url="https://api.elsevier.com/content/article/doi/example",
                content_type="text/xml",
                body=b"<xml />",
            ),
        )
        pdf_payload = RawFulltextPayload(
            provider="elsevier",
            content=replace(
                ProviderContent(
                    route_kind="pdf_fallback",
                    source_url="https://api.elsevier.com/content/article/doi/example.pdf",
                    content_type="application/pdf",
                    body=fulltext_pdf_bytes(),
                    reason="Downloaded full text from the official Elsevier API PDF fallback.",
                    markdown_text=f"# {ELSEVIER_SAMPLE.title}\n\n## Results\n\n"
                    + "Body text " * 120,
                ),
                source_url="https://api.elsevier.com/content/article/doi/example.pdf",
                content_type="application/pdf",
                body=fulltext_pdf_bytes(),
                needs_local_copy=True,
            ),
        )
        client = elsevier_provider.ElsevierClient(
            transport=mock.Mock(), env={"ELSEVIER_API_KEY": "secret"}
        )

        with (
            mock.patch.object(
                client, "_fetch_official_xml_payload", return_value=xml_payload
            ),
            mock.patch.object(
                client, "_official_payload_is_usable", return_value=False
            ),
            mock.patch.object(
                client, "_fetch_official_pdf_payload", return_value=pdf_payload
            ),
        ):
            raw_payload = client.fetch_raw_fulltext(doi, metadata)
            article = client.to_article_model(metadata, raw_payload)

        self.assertEqual(raw_payload.provider, "elsevier")
        self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
        self.assertEqual(article.source, "elsevier_pdf")
        self.assertTrue(article.quality.has_fulltext)
        self.assertIn(
            trace_facts(trace_event("fulltext", "elsevier_xml", "fail")),
            trace_facts(article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "elsevier_pdf_api", "ok")),
            trace_facts(article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "elsevier_pdf_fallback", "ok")),
            trace_facts(article.trace),
        )
        self.assertNotIn(
            trace_facts(trace_event("fulltext", "elsevier_html", "ok")),
            trace_facts(article.trace),
        )
        self.assertTrue(
            any(
                "Elsevier official XML response did not produce enough article body text"
                in item
                for item in raw_payload.warnings
            )
        )
        self.assertIn(
            "Full text was extracted from the Elsevier API PDF fallback.",
            raw_payload.warnings,
        )

    def test_elsevier_xml_transport_failures_can_use_official_pdf_fallback(
        self,
    ) -> None:
        doi = "10.1016/test-old-paper"
        metadata = {
            "doi": doi,
            "title": "Elsevier Legacy Article",
            "landing_page_url": "https://linkinghub.elsevier.com/retrieve/pii/S0304416596000542",
            "fulltext_links": [],
        }

        for status_code in (404, 406, 415):
            with self.subTest(status_code=status_code):
                api_url = "https://api.elsevier.com/content/article/doi/10.1016%2Ftest-old-paper"
                transport = RecordingTransport(
                    {
                        ("GET", api_url): [
                            RequestFailure(
                                status_code,
                                f"HTTP {status_code} for {api_url}?view=FULL",
                            ),
                            {
                                "status_code": 200,
                                "headers": {"content-type": "application/pdf"},
                                "body": fulltext_pdf_bytes(),
                                "url": f"{api_url}?view=FULL",
                            },
                        ]
                    }
                )
                client = elsevier_provider.ElsevierClient(
                    transport=transport, env={"ELSEVIER_API_KEY": "secret"}
                )
                with mock.patch.object(
                    _elsevier_api,
                    "pdf_fetch_result_from_response",
                    return_value=mock.Mock(
                        final_url=f"https://api.elsevier.com/content/article/doi/{doi}?view=FULL",
                        pdf_bytes=fulltext_pdf_bytes(),
                        markdown_text="# Elsevier Legacy Article\n\n## Results\n\n"
                        + ("Body text " * 80),
                        suggested_filename="legacy.pdf",
                    ),
                ):
                    raw_payload = client.fetch_raw_fulltext(doi, metadata)
                    article = client.to_article_model(metadata, raw_payload)

                self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
                self.assertIn(
                    trace_facts(trace_event("fulltext", "elsevier_xml", "fail")),
                    trace_facts(_payload_events(raw_payload)),
                )
                self.assertIn(
                    trace_facts(trace_event("fulltext", "elsevier_pdf_api", "ok")),
                    trace_facts(_payload_events(raw_payload)),
                )
                self.assertIn(
                    trace_facts(trace_event("fulltext", "elsevier_pdf_fallback", "ok")),
                    trace_facts(_payload_events(raw_payload)),
                )
                self.assertEqual(article.source, "elsevier_pdf")
                self.assertEqual(
                    [
                        str(call["headers"].get("Accept") or "")
                        for call in transport.calls
                    ],
                    ["text/xml", "application/pdf"],
                )
                self.assertEqual(
                    [str(call["url"]) for call in transport.calls],
                    [
                        "https://api.elsevier.com/content/article/doi/10.1016%2Ftest-old-paper",
                        "https://api.elsevier.com/content/article/doi/10.1016%2Ftest-old-paper",
                    ],
                )
                self.assertEqual(
                    [call["query"] for call in transport.calls],
                    [{"view": "FULL"}, {"view": "FULL"}],
                )

    def test_elsevier_pii_candidates_are_extracted_from_public_landing_urls(
        self,
    ) -> None:
        metadata = {
            "landing_page_url": "https://linkinghub.elsevier.com/retrieve/pii/S0034-4257(23)00171-2",
            "fulltext_links": [
                {
                    "url": "https://www.sciencedirect.com/science/article/pii/S0034425723001712"
                },
                {"url": "https://example.test/not-elsevier"},
            ],
        }

        self.assertEqual(
            _elsevier_xml.elsevier_pii_candidates_from_metadata(metadata),
            ["S0034425723001712"],
        )

    def test_elsevier_xml_html_and_pdf_failures_are_combined(
        self,
    ) -> None:
        doi = "10.1016/test-no-fulltext"
        metadata = {
            "doi": doi,
            "title": "Elsevier Missing Article",
            "landing_page_url": "https://linkinghub.elsevier.com/retrieve/pii/S0304416596000542",
            "fulltext_links": [],
        }
        client = elsevier_provider.ElsevierClient(
            transport=mock.Mock(), env={"ELSEVIER_API_KEY": "secret"}
        )

        with (
            mock.patch.object(
                client,
                "_fetch_official_xml_payload",
                side_effect=ProviderFailure(
                    "no_result",
                    "Elsevier official XML representation is not available.",
                ),
            ),
            mock.patch.object(
                client,
                "_fetch_official_pdf_payload",
                side_effect=ProviderFailure(
                    "no_result",
                    "Elsevier official PDF representation is not available.",
                ),
            ),
        ):
            with self.assertRaises(ProviderFailure) as ctx:
                client.fetch_raw_fulltext(doi, metadata)

        self.assertEqual(ctx.exception.code, "no_result")
        self.assertIn(
            trace_facts(trace_event("fulltext", "elsevier_xml", "fail")),
            trace_facts(ctx.exception.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "elsevier_pdf_api", "fail")),
            trace_facts(ctx.exception.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "elsevier_html", "fail")),
            trace_facts(ctx.exception.trace),
        )
        self.assertIn(
            "Elsevier official XML representation is not available.",
            ctx.exception.message,
        )
        self.assertIn(
            "Elsevier official PDF representation is not available.",
            ctx.exception.message,
        )

    def test_springer_html_success_keeps_springer_html_source(self) -> None:
        doi = SPRINGER_SAMPLE.doi
        landing_url = SPRINGER_SAMPLE.landing_url
        metadata = {
            "doi": doi,
            "title": SPRINGER_SAMPLE.title,
            "landing_page_url": landing_url,
            "fulltext_links": [],
        }
        response = {
            "headers": {"content-type": "text/html; charset=utf-8"},
            "body": (
                b"<html><head>"
                + f'<meta name="citation_title" content="{SPRINGER_SAMPLE.title}" />'.encode()
                + f'<meta name="citation_doi" content="{SPRINGER_SAMPLE.doi}" />'.encode()
                + f"</head><body><article><h1>{SPRINGER_SAMPLE.title}</h1><section><h2>Results</h2><p>".encode()
                + (b"Body text " * 120)
                + b"</p></section></article></body></html>"
            ),
            "url": landing_url,
        }
        client = springer_provider.SpringerClient(transport=mock.Mock(), env={})

        with (
            mock.patch.object(
                client, "_fetch_html_response", return_value=(response, landing_url)
            ),
            mock.patch.object(springer_provider, "fetch_pdf_over_http") as mocked_pdf,
        ):
            raw_payload = client.fetch_raw_fulltext(doi, metadata)
            article = client.to_article_model(metadata, raw_payload)
            with (
                mock.patch.object(
                    client, "to_article_model", wraps=client.to_article_model
                ) as build,
                mock.patch.object(
                    springer_provider, "_cached_springer_scoped_assets"
                ) as assets,
            ):
                result = client.fetch_result(doi, metadata, None, asset_profile="none")

        build.assert_called_once()
        assets.assert_not_called()
        self.assertEqual(result.article.trace, result.trace)
        self.assertTrue(
            any(event.attempt_id == "springer:html:1" for event in result.trace)
        )
        mocked_pdf.assert_not_called()
        self.assertEqual(raw_payload.content.route_kind, "html")
        self.assertEqual(article.source, "springer_html")
        self.assertIn(
            trace_facts(trace_event("fulltext", "springer_html", "ok")),
            trace_facts(article.trace),
        )

    def test_springer_html_route_uses_provider_extracted_authors_when_shared_metadata_has_none(
        self,
    ) -> None:
        doi = SPRINGER_SAMPLE.doi
        landing_url = SPRINGER_SAMPLE.landing_url
        metadata = {
            "doi": doi,
            "title": SPRINGER_SAMPLE.title,
            "landing_page_url": landing_url,
            "authors": [],
            "fulltext_links": [],
        }
        response = {
            "headers": {"content-type": "text/html; charset=utf-8"},
            "body": (
                b"<html><head>"
                + f'<meta name="citation_title" content="{SPRINGER_SAMPLE.title}" />'.encode()
                + f'<meta name="citation_doi" content="{SPRINGER_SAMPLE.doi}" />'.encode()
                + b'<meta name="citation_author" content="Alice Example" />'
                + b'<meta name="citation_author" content="Bob Example" />'
                + f"</head><body><article><h1>{SPRINGER_SAMPLE.title}</h1><section><h2>Results</h2><p>".encode()
                + (b"Body text " * 120)
                + b"</p></section></article></body></html>"
            ),
            "url": landing_url,
        }
        client = springer_provider.SpringerClient(transport=mock.Mock(), env={})

        with (
            mock.patch.object(
                client, "_fetch_html_response", return_value=(response, landing_url)
            ),
            mock.patch.object(
                springer_dom,
                "parse_html_metadata",
                return_value={
                    "title": SPRINGER_SAMPLE.title,
                    "doi": SPRINGER_SAMPLE.doi,
                    "landing_page_url": landing_url,
                    "authors": [],
                    "raw_meta": {},
                },
            ),
            mock.patch.object(springer_provider, "fetch_pdf_over_http") as mocked_pdf,
        ):
            raw_payload = client.fetch_raw_fulltext(doi, metadata)
            article = client.to_article_model(metadata, raw_payload)

        mocked_pdf.assert_not_called()
        self.assertEqual(article.metadata.authors, ["Alice Example", "Bob Example"])

    def test_springer_extract_authors_uses_ld_json_main_entity_when_meta_missing(
        self,
    ) -> None:
        html = """
        <html>
          <head>
            <script type="application/ld+json">
              {
                "@context": "https://schema.org",
                "@type": "WebPage",
                "mainEntity": {
                  "@type": "ScholarlyArticle",
                  "author": [
                    {"@type": "Person", "name": "Ada Example"},
                    {"@type": "Person", "name": "Bruno Example"}
                  ]
                }
              }
            </script>
          </head>
          <body><article><h1>LD JSON Example</h1></article></body>
        </html>
        """

        authors = _springer_authors.extract_authors(html)

        self.assertEqual(authors, ["Ada Example", "Bruno Example"])

    def test_springer_extract_authors_normalizes_simple_comma_names(self) -> None:
        html = """
        <html>
          <head>
            <meta name="citation_author" content="Li, Yang" />
            <meta name="citation_author" content="von Randow, Celso" />
          </head>
          <body><article><h1>Meta Author Example</h1></article></body>
        </html>
        """

        authors = _springer_authors.extract_authors(html)

        self.assertEqual(authors, ["Yang Li", "Celso von Randow"])

    def test_springer_extract_authors_does_not_rewrite_collective_or_multi_comma_names(
        self,
    ) -> None:
        html = """
        <html>
          <head>
            <meta name="citation_author" content="The ENCODE Project Consortium, et al." />
            <meta name="citation_author" content="Smith, John, Jr." />
          </head>
          <body><article><h1>Collective Author Example</h1></article></body>
        </html>
        """

        authors = _springer_authors.extract_authors(html)

        self.assertEqual(
            authors, ["The ENCODE Project Consortium, et al.", "Smith, John, Jr."]
        )

    def test_springer_extract_authors_does_not_leak_reference_metadata(self) -> None:
        html = """
        <html>
          <head>
            <meta name="citation_reference" content="author=Reference Author; title=Reference Title" />
            <script type="application/ld+json">
              {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": []}
            </script>
          </head>
          <body><article><h1>No Article Author Signal</h1></article></body>
        </html>
        """

        authors = _springer_authors.extract_authors(html)

        self.assertEqual(authors, [])

    def test_springer_to_article_model_prefers_normalized_provider_authors_over_crossref_display(
        self,
    ) -> None:
        doi = SPRINGER_SAMPLE.doi
        title = SPRINGER_SAMPLE.title
        landing_url = SPRINGER_SAMPLE.landing_url
        client = springer_provider.SpringerClient(transport=mock.Mock(), env={})
        raw_payload = springer_provider.RawFulltextPayload(
            provider="springer",
            content=springer_provider.ProviderContent(
                route_kind="html",
                source_url=landing_url,
                content_type="text/html",
                body=b"<html></html>",
                markdown_text=f"# {title}\n\n" + ("Body text " * 60),
                diagnostics={
                    "extraction": {
                        "extracted_authors": ["Li, Yang", "von Randow, Celso"],
                    }
                },
            ),
        )

        article = client.to_article_model(
            {
                "doi": doi,
                "title": title,
                "authors": ["Yang Li", "Celso von Randow", "Crossref Fallback"],
            },
            raw_payload,
        )

        self.assertEqual(
            article.metadata.authors[:3],
            ["Yang Li", "Celso von Randow", "Crossref Fallback"],
        )

    def test_springer_to_article_model_keeps_extracted_figures_without_downloads(
        self,
    ) -> None:
        doi = SPRINGER_SAMPLE.doi
        title = SPRINGER_SAMPLE.title
        landing_url = SPRINGER_SAMPLE.landing_url
        client = springer_provider.SpringerClient(transport=mock.Mock(), env={})
        raw_payload = springer_provider.RawFulltextPayload(
            provider="springer",
            content=springer_provider.ProviderContent(
                route_kind="html",
                source_url=landing_url,
                content_type="text/html",
                body=b"<html></html>",
                markdown_text=f"# {title}\n\n## Results\n\n" + ("Body text " * 60),
                extracted_assets=[
                    {
                        "kind": "figure",
                        "heading": "Figure 1",
                        "caption": "Figure showing a woodland canopy.",
                        "url": "https://media.springernature.com/full/example-figure-1.png",
                        "section": "body",
                    }
                ],
            ),
        )

        article = client.to_article_model(
            {
                "doi": doi,
                "title": title,
                "authors": ["Crossref Fallback"],
            },
            raw_payload,
        )
        markdown = article.to_ai_markdown(max_tokens="full_text")

        self.assertEqual(len(article.assets), 1)
        self.assertEqual(article.assets[0].heading, "Figure 1")
        self.assertEqual(article.assets[0].caption, "Figure showing a woodland canopy.")
        self.assertIsNone(article.assets[0].url)
        self.assertIn("## Figures", markdown)
        self.assertIn("- Figure 1: Figure showing a woodland canopy.", markdown)

    def test_springer_falls_back_to_direct_http_pdf(self) -> None:
        doi = SPRINGER_SAMPLE.doi
        landing_url = SPRINGER_SAMPLE.landing_url
        metadata = {
            "doi": doi,
            "title": SPRINGER_SAMPLE.title,
            "landing_page_url": landing_url,
            "fulltext_links": [
                {"url": f"{landing_url}.pdf", "content_type": "application/pdf"}
            ],
        }
        response = {
            "headers": {"content-type": "text/html; charset=utf-8"},
            "body": (
                b"<html><head>"
                + f'<meta name="citation_title" content="{SPRINGER_SAMPLE.title}" />'.encode()
                + f'<meta name="citation_doi" content="{SPRINGER_SAMPLE.doi}" />'.encode()
                + f'<meta name="citation_pdf_url" content="{landing_url}.pdf" />'.encode()
                + f"</head><body><article><h1>{SPRINGER_SAMPLE.title}</h1></article></body></html>".encode()
            ),
            "url": landing_url,
        }
        client = springer_provider.SpringerClient(transport=mock.Mock(), env={})

        with (
            mock.patch.object(
                client, "_fetch_html_response", return_value=(response, landing_url)
            ),
            mock.patch.object(
                springer_provider,
                "fetch_pdf_over_http",
                return_value=mock.Mock(
                    source_url=f"{landing_url}.pdf",
                    final_url=f"{landing_url}.pdf",
                    pdf_bytes=fulltext_pdf_bytes(),
                    markdown_text=f"# {SPRINGER_SAMPLE.title}\n\n## Results\n\n"
                    + ("Body text " * 120),
                    suggested_filename="nature-article.pdf",
                ),
            ) as mocked_pdf,
        ):
            raw_payload = client.fetch_raw_fulltext(doi, metadata)
            article = client.to_article_model(metadata, raw_payload)

        mocked_pdf.assert_called_once()
        self.assertEqual(mocked_pdf.call_args.kwargs["headers"]["Referer"], landing_url)
        self.assertNotIn("seed_urls", mocked_pdf.call_args.kwargs)
        self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
        self.assertTrue(raw_payload.content.needs_local_copy)
        self.assertEqual(article.source, "springer_pdf")
        self.assertIn(
            trace_facts(trace_event("fulltext", "springer_html", "fail")),
            trace_facts(article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "springer_pdf_fallback", "ok")),
            trace_facts(article.trace),
        )
        self.assertTrue(
            any(
                "Springer HTML route was not usable" in item
                for item in raw_payload.warnings
            )
        )
        self.assertIn(
            "Full text was extracted from PDF fallback after the Springer HTML path was not usable.",
            raw_payload.warnings,
        )

    def test_springer_article_in_press_notice_recovers_pdf(self) -> None:
        doi = SPRINGER_SAMPLE.doi
        landing_url = SPRINGER_SAMPLE.landing_url
        notice = (
            "We are providing an unedited version of this manuscript to give early access to its "
            "findings. Before final publication, the manuscript will undergo further editing."
        )
        metadata = {
            "doi": doi,
            "title": SPRINGER_SAMPLE.title,
            "landing_page_url": landing_url,
            "fulltext_links": [
                {"url": f"{landing_url}.pdf", "content_type": "application/pdf"}
            ],
        }
        response = {
            "headers": {"content-type": "text/html; charset=utf-8"},
            "body": (
                b"<html><head>"
                + f'<meta name="citation_title" content="{SPRINGER_SAMPLE.title}" />'.encode()
                + f'<meta name="citation_doi" content="{SPRINGER_SAMPLE.doi}" />'.encode()
                + f'<meta name="citation_pdf_url" content="{landing_url}.pdf" />'.encode()
                + f"</head><body><article><h1>{SPRINGER_SAMPLE.title}</h1>".encode()
                + b"<h2>Abstract</h2><p>HTML abstract only.</p>"
                + f"<section property='articleBody'><p>{notice}</p></section>".encode()
                + b"</article></body></html>"
            ),
            "url": landing_url,
        }
        client = springer_provider.SpringerClient(transport=mock.Mock(), env={})

        with (
            mock.patch.object(
                client, "_fetch_html_response", return_value=(response, landing_url)
            ),
            mock.patch.object(
                springer_provider,
                "fetch_pdf_over_http",
                return_value=mock.Mock(
                    source_url=f"{landing_url}.pdf",
                    final_url=f"{landing_url}.pdf",
                    pdf_bytes=fulltext_pdf_bytes(),
                    markdown_text=f"# {SPRINGER_SAMPLE.title}\n\n## Results\n\n"
                    + ("Body text " * 120),
                    suggested_filename="nature-article.pdf",
                ),
            ) as mocked_pdf,
        ):
            result = client.fetch_result(doi, metadata, None)

        mocked_pdf.assert_called_once()
        self.assertEqual(result.article.source, "springer_pdf")
        self.assertEqual(result.article.quality.content_kind, "fulltext")
        self.assertIn(
            trace_facts(trace_event("fulltext", "springer_html", "fail")),
            trace_facts(result.article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "springer_pdf_fallback", "ok")),
            trace_facts(result.article.trace),
        )

    def test_springer_fetch_result_returns_abstract_only_when_pdf_fallback_fails(
        self,
    ) -> None:
        doi = SPRINGER_SAMPLE.doi
        landing_url = SPRINGER_SAMPLE.landing_url
        metadata = {
            "doi": doi,
            "title": SPRINGER_SAMPLE.title,
            "landing_page_url": landing_url,
            "fulltext_links": [
                {"url": f"{landing_url}.pdf", "content_type": "application/pdf"}
            ],
        }
        response = {
            "headers": {"content-type": "text/html; charset=utf-8"},
            "body": (
                b"<html><head>"
                + f'<meta name="citation_title" content="{SPRINGER_SAMPLE.title}" />'.encode()
                + f'<meta name="citation_doi" content="{SPRINGER_SAMPLE.doi}" />'.encode()
                + b"</head><body><article></article></body></html>"
            ),
            "url": landing_url,
        }
        client = springer_provider.SpringerClient(transport=mock.Mock(), env={})

        with (
            mock.patch.object(
                client, "_fetch_html_response", return_value=(response, landing_url)
            ),
            mock.patch.object(
                springer_markdown,
                "extract_html_payload",
                return_value={
                    "asset_scopes": ("", "", ""),
                    "markdown_text": f"# {SPRINGER_SAMPLE.title}\n\n## Abstract\n\nHTML abstract only.",
                    "abstract_sections": [
                        {
                            "kind": "abstract",
                            "heading": "Abstract",
                            "text": "HTML abstract only.",
                        }
                    ],
                    "section_hints": [],
                    "extracted_authors": [],
                },
            ),
            mock.patch.object(
                springer_provider,
                "fetch_pdf_over_http",
                side_effect=springer_provider.PdfFetchFailure(
                    "pdf_download_failed", "Springer PDF fallback failed."
                ),
            ),
        ):
            result = client.fetch_result(doi, metadata, None)

        self.assertEqual(result.article.source, "springer_html")
        self.assertEqual(result.article.quality.content_kind, "abstract_only")
        self.assertEqual(result.article.metadata.abstract, "HTML abstract only.")
        self.assertIn(
            trace_facts(trace_event("fulltext", "springer_html", "fail")),
            trace_facts(result.article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "springer", "abstract_only")),
            trace_facts(result.article.trace),
        )
        self.assertNotIn(
            trace_facts(trace_event("fallback", "metadata_only", "info")),
            trace_facts(result.article.trace),
        )
        self.assertTrue(
            any(
                "returning abstract-only content" in warning
                for warning in result.article.quality.warnings
            )
        )

    def test_springer_client_challenge_is_no_access_not_provisional_article(
        self,
    ) -> None:
        doi = SPRINGER_SAMPLE.doi
        landing_url = SPRINGER_SAMPLE.landing_url
        metadata = {
            "doi": doi,
            "title": SPRINGER_SAMPLE.title,
            "landing_page_url": landing_url,
            "fulltext_links": [
                {"url": f"{landing_url}.pdf", "content_type": "application/pdf"}
            ],
        }
        response = {
            "status_code": 200,
            "headers": {"content-type": "text/html; charset=utf-8"},
            "body": (
                b"<html><head><title>Client Challenge</title></head>"
                b"<body><div id='_fs-ch-123'>Loading failed. Retry later.</div>"
                b"</body></html>"
            ),
            "url": landing_url,
        }
        client = springer_provider.SpringerClient(transport=mock.Mock(), env={})

        with (
            mock.patch.object(
                client, "_fetch_html_response", return_value=(response, landing_url)
            ),
            mock.patch.object(
                springer_provider,
                "fetch_pdf_over_http",
                side_effect=springer_provider.PdfFetchFailure(
                    "pdf_download_failed", "Springer PDF fallback failed."
                ),
            ),
            self.assertRaises(ProviderFailure) as raised,
        ):
            client.fetch_result(doi, metadata, None)

        self.assertEqual(raised.exception.code, NO_ACCESS)
        availability = raised.exception.diagnostics.details["availability_diagnostics"]
        self.assertEqual(availability["reason"], "cloudflare_challenge")

    def test_springer_fetch_result_returns_metadata_only_when_no_abstract_and_pdf_fallback_fails(
        self,
    ) -> None:
        doi = SPRINGER_SAMPLE.doi
        landing_url = SPRINGER_SAMPLE.landing_url
        metadata = {
            "doi": doi,
            "title": SPRINGER_SAMPLE.title,
            "landing_page_url": landing_url,
            "fulltext_links": [
                {"url": f"{landing_url}.pdf", "content_type": "application/pdf"}
            ],
        }
        response = {
            "headers": {"content-type": "text/html; charset=utf-8"},
            "body": (
                b"<html><head>"
                + f'<meta name="citation_title" content="{SPRINGER_SAMPLE.title}" />'.encode()
                + f'<meta name="citation_doi" content="{SPRINGER_SAMPLE.doi}" />'.encode()
                + b"</head><body><article></article></body></html>"
            ),
            "url": landing_url,
        }
        client = springer_provider.SpringerClient(transport=mock.Mock(), env={})

        with (
            mock.patch.object(
                client, "_fetch_html_response", return_value=(response, landing_url)
            ),
            mock.patch.object(
                springer_markdown,
                "extract_html_payload",
                return_value={
                    "asset_scopes": ("", "", ""),
                    "markdown_text": f"# {SPRINGER_SAMPLE.title}\n\nAccess restricted.",
                    "abstract_sections": [],
                    "section_hints": [],
                    "extracted_authors": [],
                },
            ),
            mock.patch.object(
                springer_provider,
                "fetch_pdf_over_http",
                side_effect=springer_provider.PdfFetchFailure(
                    "pdf_download_failed", "Springer PDF fallback failed."
                ),
            ),
        ):
            result = client.fetch_result(doi, metadata, None)

        self.assertEqual(result.article.source, "springer_html")
        self.assertEqual(result.article.quality.content_kind, "metadata_only")
        self.assertNotIn(
            trace_facts(trace_event("fulltext", "springer", "abstract_only")),
            trace_facts(result.article.trace),
        )

    def test_springer_fetch_result_recovers_pdf_after_abstract_only_html(self) -> None:
        doi = SPRINGER_SAMPLE.doi
        landing_url = SPRINGER_SAMPLE.landing_url
        metadata = {
            "doi": doi,
            "title": SPRINGER_SAMPLE.title,
            "landing_page_url": landing_url,
            "fulltext_links": [
                {"url": f"{landing_url}.pdf", "content_type": "application/pdf"}
            ],
        }
        response = {
            "headers": {"content-type": "text/html; charset=utf-8"},
            "body": (
                b"<html><head>"
                + f'<meta name="citation_title" content="{SPRINGER_SAMPLE.title}" />'.encode()
                + f'<meta name="citation_doi" content="{SPRINGER_SAMPLE.doi}" />'.encode()
                + b"</head><body><article></article></body></html>"
            ),
            "url": landing_url,
        }
        client = springer_provider.SpringerClient(transport=mock.Mock(), env={})

        with (
            mock.patch.object(
                client, "_fetch_html_response", return_value=(response, landing_url)
            ),
            mock.patch.object(
                springer_markdown,
                "extract_html_payload",
                return_value={
                    "asset_scopes": ("", "", ""),
                    "markdown_text": f"# {SPRINGER_SAMPLE.title}\n\n## Abstract\n\nHTML abstract only.",
                    "abstract_sections": [
                        {
                            "kind": "abstract",
                            "heading": "Abstract",
                            "text": "HTML abstract only.",
                        }
                    ],
                    "section_hints": [],
                    "extracted_authors": [],
                },
            ),
            mock.patch.object(
                springer_provider,
                "fetch_pdf_over_http",
                return_value=mock.Mock(
                    source_url=f"{landing_url}.pdf",
                    final_url=f"{landing_url}.pdf",
                    pdf_bytes=fulltext_pdf_bytes(),
                    markdown_text=f"# {SPRINGER_SAMPLE.title}\n\n## Results\n\n"
                    + ("Body text " * 120),
                    suggested_filename="nature-article.pdf",
                ),
            ),
        ):
            result = client.fetch_result(doi, metadata, None)

        self.assertEqual(result.article.source, "springer_pdf")
        self.assertEqual(result.article.quality.content_kind, "fulltext")
        self.assertIn(
            trace_facts(trace_event("fulltext", "springer_html", "fail")),
            trace_facts(result.article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "springer_pdf_fallback", "ok")),
            trace_facts(result.article.trace),
        )

    def test_springer_fetch_result_recovers_pdf_when_accepted_html_renders_abstract_only(
        self,
    ) -> None:
        doi = SPRINGER_SAMPLE.doi
        landing_url = SPRINGER_SAMPLE.landing_url
        metadata = {
            "doi": doi,
            "title": SPRINGER_SAMPLE.title,
            "landing_page_url": landing_url,
            "fulltext_links": [
                {"url": f"{landing_url}.pdf", "content_type": "application/pdf"}
            ],
        }
        response = {
            "headers": {"content-type": "text/html; charset=utf-8"},
            "body": (
                b"<html><head>"
                + f'<meta name="citation_title" content="{SPRINGER_SAMPLE.title}" />'.encode()
                + f'<meta name="citation_doi" content="{SPRINGER_SAMPLE.doi}" />'.encode()
                + b"</head><body><article><section><h2>Abstract</h2><p>HTML abstract only.</p></section></article></body></html>"
            ),
            "url": landing_url,
        }
        client = springer_provider.SpringerClient(transport=mock.Mock(), env={})

        with (
            mock.patch.object(
                client, "_fetch_html_response", return_value=(response, landing_url)
            ),
            mock.patch.object(
                springer_markdown,
                "extract_html_payload",
                return_value={
                    "asset_scopes": ("", "", ""),
                    "markdown_text": f"# {SPRINGER_SAMPLE.title}\n\n## Abstract\n\nHTML abstract only.",
                    "abstract_sections": [
                        {
                            "kind": "abstract",
                            "heading": "Abstract",
                            "text": "HTML abstract only.",
                        }
                    ],
                    "section_hints": [
                        {
                            "kind": "body",
                            "heading": "Results",
                            "text": "Publisher structure signal.",
                        }
                    ],
                    "extracted_authors": [],
                },
            ),
            mock.patch.object(
                _springer_html,
                "assess_html_fulltext_availability",
                return_value=mock.Mock(
                    accepted=True,
                    to_dict=mock.Mock(
                        return_value={
                            "reason": "body_sufficient",
                            "content_kind": "fulltext",
                        }
                    ),
                ),
            ),
            mock.patch.object(
                springer_provider,
                "fetch_pdf_over_http",
                return_value=mock.Mock(
                    source_url=f"{landing_url}.pdf",
                    final_url=f"{landing_url}.pdf",
                    pdf_bytes=fulltext_pdf_bytes(),
                    markdown_text=f"# {SPRINGER_SAMPLE.title}\n\n## Results\n\n"
                    + ("Body text " * 120),
                    suggested_filename="nature-article.pdf",
                ),
            ) as mocked_pdf,
        ):
            result = client.fetch_result(doi, metadata, None)

        mocked_pdf.assert_called_once()
        self.assertEqual(result.article.source, "springer_pdf")
        self.assertEqual(result.article.quality.content_kind, "fulltext")
        self.assertIn(
            trace_facts(trace_event("fulltext", "springer_html", "fail")),
            trace_facts(result.article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "springer_pdf_fallback", "ok")),
            trace_facts(result.article.trace),
        )
        self.assertNotIn(
            trace_facts(trace_event("fulltext", "springer_html", "ok")),
            trace_facts(result.article.trace),
        )

    def test_wiley_html_success_keeps_wiley_browser_source(self) -> None:
        doi = WILEY_SAMPLE.doi
        metadata = {
            "doi": doi,
            "title": WILEY_SAMPLE.title,
            "landing_page_url": WILEY_SAMPLE.landing_url,
            "fulltext_links": [],
        }
        client = wiley_provider.WileyClient(transport=mock.Mock(), env={})

        with tempfile.TemporaryDirectory() as tmpdir:
            runtime = browser_runtime_config(tmpdir, "wiley", doi)
            mocked_browser_pdf = mock.Mock()
            self.enterContext(
                mock.patch(
                    "paper_fetch.providers.browser_workflow.html_extraction.extract_atypon_browser_workflow_markdown",
                    mock.Mock(
                        return_value=(
                            f"# {WILEY_SAMPLE.title}\n\n## Results\n\n"
                            + ("Body text " * 120),
                            {"title": WILEY_SAMPLE.title},
                        )
                    ),
                )
            )
            install_browser_workflow_deps(
                client,
                load_runtime_config=mock.Mock(return_value=runtime),
                ensure_runtime_ready=mock.Mock(),
                fetch_html_with_browser=mock.Mock(
                    return_value=browser_types.BrowserFetchedHtml(
                        source_url=WILEY_SAMPLE.landing_url,
                        final_url=WILEY_SAMPLE.landing_url,
                        html="<html></html>",
                        response_status=200,
                        response_headers={"content-type": "text/html"},
                        title=WILEY_SAMPLE.title,
                        summary="Wiley summary",
                        browser_context_seed={},
                    )
                ),
                fetch_pdf_with_browser=mocked_browser_pdf,
            )
            with (
                mock.patch.object(
                    wiley_provider, "_fetch_wiley_tdm_pdf_result"
                ) as mocked_api,
            ):
                raw_payload = client.fetch_raw_fulltext(doi, metadata)
                article = client.to_article_model(metadata, raw_payload)

        mocked_api.assert_not_called()
        mocked_browser_pdf.assert_not_called()
        self.assertEqual(raw_payload.content.route_kind, "html")
        self.assertEqual(article.source, "wiley_browser")
        self.assertIn(
            trace_facts(trace_event("fulltext", "wiley_html", "ok")),
            trace_facts(article.trace),
        )

    def test_wiley_prefers_tdm_api_over_browser_pdf_when_token_is_configured(
        self,
    ) -> None:
        doi = WILEY_PDF_SAMPLE.doi
        metadata = {
            "doi": doi,
            "title": WILEY_PDF_SAMPLE.title,
            "landing_page_url": WILEY_PDF_SAMPLE.landing_url,
        }
        client = wiley_provider.WileyClient(
            transport=mock.Mock(),
            env={wiley_provider.WILEY_TDM_CLIENT_TOKEN_ENV_VAR: "secret"},
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            runtime = browser_runtime_config(tmpdir, "wiley", doi)
            mocked_browser_pdf = mock.Mock(
                return_value=RawFulltextPayload(
                    provider="wiley",
                    content=replace(
                        ProviderContent(
                            route_kind="pdf_fallback",
                            source_url=f"https://onlinelibrary.wiley.com/doi/epdf/{doi}",
                            content_type="application/pdf",
                            body=fulltext_pdf_bytes(),
                            markdown_text=f"# {WILEY_PDF_SAMPLE.title}\n\n## Results\n\n"
                            + "Body text " * 120,
                            suggested_filename="article.pdf",
                        ),
                        source_url=f"https://onlinelibrary.wiley.com/doi/epdf/{doi}",
                        content_type="application/pdf",
                        body=fulltext_pdf_bytes(),
                        needs_local_copy=True,
                    ),
                )
            )
            self.enterContext(
                mock.patch(
                    "paper_fetch.providers.browser_workflow.pdf_fallback.fetch_seeded_browser_pdf_payload",
                    mocked_browser_pdf,
                )
            )
            install_browser_workflow_deps(
                client,
                load_runtime_config=mock.Mock(return_value=runtime),
                ensure_runtime_ready=mock.Mock(),
                fetch_html_with_browser=mock.Mock(
                    side_effect=HtmlExtractionFailure(
                        "insufficient_fulltext",
                        "HTML content does not look like a complete full-text article.",
                    )
                ),
            )
            with (
                mock.patch.object(
                    wiley_provider,
                    "_fetch_wiley_tdm_pdf_result",
                    return_value=mock.Mock(
                        source_url=f"https://api.wiley.com/onlinelibrary/tdm/v1/articles/{doi}",
                        final_url=f"https://api.wiley.com/onlinelibrary/tdm/v1/articles/{doi}",
                        pdf_bytes=fulltext_pdf_bytes(),
                        markdown_text=f"# {WILEY_PDF_SAMPLE.title}\n\n## Results\n\n"
                        + ("Body text " * 120),
                        suggested_filename="article.pdf",
                        diagnostics={
                            "download_ms": 5.0,
                            "conversion_ms": 0,
                            "pdf_markdown_cache": {"status": "hit"},
                        },
                    ),
                ) as mocked_api,
            ):
                raw_payload = client.fetch_raw_fulltext(doi, metadata)
                article = client.to_article_model(metadata, raw_payload)

        mocked_browser_pdf.assert_not_called()
        mocked_api.assert_called_once()
        self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
        self.assertEqual(
            raw_payload.content.diagnostics["pdf_fallback"],
            {
                "download_ms": 5.0,
                "conversion_ms": 0,
                "pdf_markdown_cache": {"status": "hit"},
            },
        )
        self.assertEqual(article.source, "wiley_browser")
        self.assertIn(
            trace_facts(trace_event("fulltext", "wiley_pdf_api", "ok")),
            trace_facts(article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "wiley_pdf_fallback", "ok")),
            trace_facts(article.trace),
        )
        self.assertNotIn(
            trace_facts(trace_event("fulltext", "wiley_pdf_browser", "ok")),
            trace_facts(article.trace),
        )

    def test_wiley_missing_tdm_token_can_use_browser_pdf_fallback(self) -> None:
        doi = WILEY_PDF_SAMPLE.doi
        metadata = {
            "doi": doi,
            "title": WILEY_PDF_SAMPLE.title,
            "landing_page_url": WILEY_PDF_SAMPLE.landing_url,
        }
        client = wiley_provider.WileyClient(transport=mock.Mock(), env={})

        with tempfile.TemporaryDirectory() as tmpdir:
            runtime = browser_runtime_config(tmpdir, "wiley", doi)
            mocked_warm = mock.Mock(
                return_value=BrowserWarmResult(
                    seed={
                        "browser_cookies": [
                            {
                                "name": "cf_clearance",
                                "value": "seed",
                                "domain": ".wiley.com",
                                "path": "/",
                            },
                            {
                                "name": "sessionid",
                                "value": "warm",
                                "domain": ".wiley.com",
                                "path": "/",
                            },
                        ],
                        "browser_user_agent": "Mozilla/5.0",
                        "browser_final_url": WILEY_PDF_SAMPLE.landing_url,
                    },
                    changed=True,
                    accepted=True,
                    status=200,
                    reason="refreshed",
                )
            )
            mocked_browser_pdf = mock.Mock(
                return_value=mock.Mock(
                    source_url=f"https://onlinelibrary.wiley.com/doi/epdf/{doi}",
                    final_url=f"https://onlinelibrary.wiley.com/doi/epdf/{doi}",
                    pdf_bytes=fulltext_pdf_bytes(),
                    markdown_text=f"# {WILEY_PDF_SAMPLE.title}\n\n## Results\n\n"
                    + ("Body text " * 120),
                    suggested_filename="article.pdf",
                )
            )
            install_browser_workflow_deps(
                client,
                load_runtime_config=mock.Mock(return_value=runtime),
                ensure_runtime_ready=mock.Mock(),
                fetch_html_with_browser=mock.Mock(
                    side_effect=browser_types.BrowserRuntimeFailure(
                        "redirected_to_abstract",
                        "HTML redirected to abstract.",
                        browser_context_seed={
                            "browser_cookies": [
                                {
                                    "name": "cf_clearance",
                                    "value": "seed",
                                    "domain": ".wiley.com",
                                    "path": "/",
                                }
                            ],
                            "browser_user_agent": "Mozilla/5.0",
                            "browser_final_url": WILEY_PDF_SAMPLE.landing_url,
                        },
                    )
                ),
                warm_browser_context=mocked_warm,
                fetch_pdf_with_browser=mocked_browser_pdf,
            )
            with (
                mock.patch.object(
                    wiley_provider, "_fetch_wiley_tdm_pdf_result"
                ) as mocked_api,
            ):
                raw_payload = client.fetch_raw_fulltext(doi, metadata)
                article = client.to_article_model(metadata, raw_payload)

        mocked_warm.assert_called_once()
        mocked_api.assert_not_called()
        mocked_browser_pdf.assert_called_once()
        self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
        self.assertEqual(article.source, "wiley_browser")
        self.assertIn(
            trace_facts(trace_event("fulltext", "wiley_pdf_browser", "ok")),
            trace_facts(article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "wiley_pdf_fallback", "ok")),
            trace_facts(article.trace),
        )
        self.assertNotIn(
            trace_facts(trace_event("fulltext", "wiley_pdf_api", "fail")),
            trace_facts(article.trace),
        )
        self.assertEqual(
            list(mocked_browser_pdf.call_args.args[0])[:4],
            [
                f"https://onlinelibrary.wiley.com/doi/epdf/{doi}",
                f"https://onlinelibrary.wiley.com/doi/pdf/{doi}",
                f"https://onlinelibrary.wiley.com/doi/pdfdirect/{doi}",
                f"https://onlinelibrary.wiley.com/wol1/doi/{doi}/fullpdf",
            ],
        )

    def test_wiley_falls_back_to_browser_pdf_after_tdm_api_failure(self) -> None:
        doi = WILEY_PDF_SAMPLE.doi
        metadata = {
            "doi": doi,
            "title": WILEY_PDF_SAMPLE.title,
            "landing_page_url": WILEY_PDF_SAMPLE.landing_url,
        }
        client = wiley_provider.WileyClient(
            transport=mock.Mock(),
            env={wiley_provider.WILEY_TDM_CLIENT_TOKEN_ENV_VAR: "secret"},
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            runtime = browser_runtime_config(tmpdir, "wiley", doi)
            mocked_browser_pdf = mock.Mock(
                return_value=RawFulltextPayload(
                    provider="wiley",
                    content=replace(
                        ProviderContent(
                            route_kind="pdf_fallback",
                            source_url=f"https://onlinelibrary.wiley.com/doi/epdf/{doi}",
                            content_type="application/pdf",
                            body=fulltext_pdf_bytes(),
                            markdown_text=f"# {WILEY_PDF_SAMPLE.title}\n\n## Results\n\n"
                            + "Body text " * 120,
                            suggested_filename="article.pdf",
                        ),
                        source_url=f"https://onlinelibrary.wiley.com/doi/epdf/{doi}",
                        content_type="application/pdf",
                        body=fulltext_pdf_bytes(),
                        needs_local_copy=True,
                    ),
                )
            )
            self.enterContext(
                mock.patch(
                    "paper_fetch.providers.browser_workflow.pdf_fallback.fetch_seeded_browser_pdf_payload",
                    mocked_browser_pdf,
                )
            )
            install_browser_workflow_deps(
                client,
                load_runtime_config=mock.Mock(return_value=runtime),
                ensure_runtime_ready=mock.Mock(),
                fetch_html_with_browser=mock.Mock(
                    side_effect=browser_types.BrowserRuntimeFailure(
                        "redirected_to_abstract",
                        "HTML redirected to abstract.",
                        browser_context_seed={
                            "browser_cookies": [
                                {
                                    "name": "cf_clearance",
                                    "value": "seed",
                                    "domain": ".wiley.com",
                                    "path": "/",
                                }
                            ],
                            "browser_user_agent": "Mozilla/5.0",
                            "browser_final_url": WILEY_PDF_SAMPLE.landing_url,
                        },
                    )
                ),
            )
            with (
                mock.patch.object(
                    wiley_provider,
                    "_fetch_wiley_tdm_pdf_result",
                    side_effect=wiley_provider.PdfFetchFailure(
                        "pdf_download_failed",
                        "Wiley API PDF fallback failed.",
                    ),
                ) as mocked_api,
            ):
                raw_payload = client.fetch_raw_fulltext(doi, metadata)
                article = client.to_article_model(metadata, raw_payload)

        mocked_browser_pdf.assert_called_once()
        mocked_api.assert_called_once()
        self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
        self.assertEqual(article.source, "wiley_browser")
        self.assertIn(
            trace_facts(trace_event("fulltext", "wiley_pdf_api", "fail")),
            trace_facts(article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "wiley_pdf_browser", "ok")),
            trace_facts(article.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "wiley_pdf_fallback", "ok")),
            trace_facts(article.trace),
        )
        self.assertNotIn(
            trace_facts(trace_event("fulltext", "wiley_pdf_api", "ok")),
            trace_facts(article.trace),
        )

    def test_wiley_reports_api_and_browser_pdf_failures_after_html_failure(
        self,
    ) -> None:
        doi = WILEY_PDF_SAMPLE.doi
        metadata = {
            "doi": doi,
            "title": WILEY_PDF_SAMPLE.title,
            "landing_page_url": WILEY_PDF_SAMPLE.landing_url,
        }
        client = wiley_provider.WileyClient(
            transport=mock.Mock(),
            env={wiley_provider.WILEY_TDM_CLIENT_TOKEN_ENV_VAR: "secret"},
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            runtime = browser_runtime_config(tmpdir, "wiley", doi)
            mocked_browser_pdf = mock.Mock(
                side_effect=PdfFetchFailure(
                    "download_not_triggered",
                    "Browser PDF download was not triggered.",
                )
            )
            self.enterContext(
                mock.patch(
                    "paper_fetch.providers.browser_workflow.pdf_fallback.fetch_seeded_browser_pdf_payload",
                    mocked_browser_pdf,
                )
            )
            install_browser_workflow_deps(
                client,
                load_runtime_config=mock.Mock(return_value=runtime),
                ensure_runtime_ready=mock.Mock(),
                fetch_html_with_browser=mock.Mock(
                    side_effect=HtmlExtractionFailure(
                        "insufficient_fulltext",
                        "HTML content does not look like a complete full-text article.",
                    )
                ),
            )
            with (
                mock.patch.object(
                    wiley_provider,
                    "_fetch_wiley_tdm_pdf_result",
                    side_effect=wiley_provider.PdfFetchFailure(
                        "downloaded_file_not_pdf",
                        "Wiley API PDF fallback did not return a PDF file.",
                    ),
                ) as mocked_api,
            ):
                with self.assertRaises(ProviderFailure) as raised:
                    client.fetch_raw_fulltext(doi, metadata)

        mocked_browser_pdf.assert_called_once()
        mocked_api.assert_called_once()
        self.assertEqual(raised.exception.code, "no_result")
        self.assertIn(
            trace_facts(trace_event("fulltext", "wiley_html", "fail")),
            trace_facts(raised.exception.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "wiley_pdf_browser", "fail")),
            trace_facts(raised.exception.trace),
        )
        self.assertIn(
            trace_facts(trace_event("fulltext", "wiley_pdf_api", "fail")),
            trace_facts(raised.exception.trace),
        )
        self.assertIn("Wiley browser PDF failure", raised.exception.message)
        self.assertIn("Wiley API PDF failure", raised.exception.message)

    def test_wiley_can_use_official_tdm_api_when_browser_runtime_is_not_configured(
        self,
    ) -> None:
        doi = WILEY_PDF_SAMPLE.doi
        metadata = {
            "doi": doi,
            "title": WILEY_PDF_SAMPLE.title,
            "landing_page_url": WILEY_PDF_SAMPLE.landing_url,
        }
        client = wiley_provider.WileyClient(
            transport=mock.Mock(),
            env={wiley_provider.WILEY_TDM_CLIENT_TOKEN_ENV_VAR: "secret"},
        )

        install_browser_workflow_deps(
            client,
            load_runtime_config=mock.Mock(
                side_effect=ProviderFailure(
                    "not_configured",
                    "Wiley browser workflow is not configured.",
                )
            ),
        )
        with (
            mock.patch.object(
                wiley_provider,
                "_fetch_wiley_tdm_pdf_result",
                return_value=mock.Mock(
                    source_url=f"https://api.wiley.com/onlinelibrary/tdm/v1/articles/{doi}",
                    final_url=f"https://api.wiley.com/onlinelibrary/tdm/v1/articles/{doi}",
                    pdf_bytes=fulltext_pdf_bytes(),
                    markdown_text=f"# {WILEY_PDF_SAMPLE.title}\n\n## Results\n\n"
                    + ("Body text " * 120),
                    suggested_filename="article.pdf",
                ),
            ) as mocked_api,
        ):
            raw_payload = client.fetch_raw_fulltext(doi, metadata)
            article = client.to_article_model(metadata, raw_payload)

        mocked_api.assert_called_once()
        self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
        self.assertEqual(article.source, "wiley_browser")
        self.assertIn(
            trace_facts(trace_event("fulltext", "wiley_pdf_api", "ok")),
            trace_facts(article.trace),
        )

    def test_wiley_tdm_api_measures_direct_redirect_and_cached_pdf(self) -> None:
        api_url = (
            "https://api.wiley.com/onlinelibrary/tdm/v1/articles/10.1111%2Fexample"
        )
        download_url = "https://alm.wiley.com/alm/api/v2/download/example"
        pdf = fulltext_pdf_bytes()
        markdown = "Mock converter output. " * 120
        clock_ns = 0

        class RedirectingTransport(RecordedStreamTransport):
            def __init__(self, *, redirect: bool) -> None:
                self.redirect = redirect
                self.calls: list[tuple[str, str, dict[str, str]]] = []

            def request(
                self,
                method,
                url,
                *,
                headers=None,
                timeout=20,
                retry_on_transient=False,
                **kwargs,
            ):
                nonlocal clock_ns
                self.calls.append((method, url, dict(headers or {})))
                if url == api_url and self.redirect:
                    clock_ns += 12_000_000
                    return {
                        "status_code": 302,
                        "headers": {"location": download_url},
                        "body": b"",
                        "url": api_url,
                    }
                if url in {api_url, download_url}:
                    clock_ns += 25_000_000
                    return {
                        "status_code": 200,
                        "headers": {
                            "content-type": "application/pdf",
                            "content-disposition": 'inline; filename="example.pdf"',
                        },
                        "body": pdf,
                        "url": url,
                    }
                raise AssertionError(f"unexpected url {url}")

        def convert(*args, **kwargs):
            nonlocal clock_ns
            clock_ns += 80_000_000
            return markdown

        with (
            mock.patch.object(_pdf_common.time, "perf_counter_ns", lambda: clock_ns),
            mock.patch.object(_pdf_common, "_render_default_pdf_markdown", convert),
            mock.patch.object(
                _pdf_common, "_pdf_markdown_render_cache", return_value={}
            ),
        ):
            for redirect, urls, download_ms, conversion_ms, cache_status in (
                (False, [api_url], 25.0, 80.0, "miss"),
                (True, [api_url, download_url], 37.0, 0, "hit"),
            ):
                transport = RedirectingTransport(redirect=redirect)
                result = wiley_provider._fetch_wiley_tdm_pdf_result(
                    transport,
                    api_url=api_url,
                    headers={"Wiley-TDM-Client-Token": "secret"},
                )
                self.assertEqual(result.final_url, urls[-1])
                self.assertEqual(result.suggested_filename, "example.pdf")
                self.assertEqual([call[1] for call in transport.calls], urls)
                self.assertEqual(result.markdown_text, markdown)
                self.assertEqual(
                    _pdf_common.pdf_fetch_result_timings(result),
                    {
                        "download_ms": download_ms,
                        "conversion_ms": conversion_ms,
                        "pdf_markdown_cache": {"status": cache_status},
                    },
                )

    def test_elsevier_xml_route_populates_article_authors_from_author_groups(
        self,
    ) -> None:
        metadata = {
            "doi": "10.1016/test-authors",
            "title": "Elsevier Author Example",
            "landing_page_url": "https://example.test/article",
        }
        xml_body = golden_criteria_scenario_asset(
            "elsevier_author_groups_minimal", "original.xml"
        ).read_bytes()
        raw_payload = RawFulltextPayload(
            provider="elsevier",
            content=replace(
                ProviderContent(
                    route_kind="official",
                    source_url="https://api.elsevier.com/content/article/doi/10.1016%2Ftest-authors",
                    content_type="text/xml",
                    body=xml_body,
                    reason="Downloaded full text from the official Elsevier API.",
                ),
                source_url="https://api.elsevier.com/content/article/doi/10.1016%2Ftest-authors",
                content_type="text/xml",
                body=xml_body,
            ),
        )
        client = elsevier_provider.ElsevierClient(
            transport=mock.Mock(), env={"ELSEVIER_API_KEY": "secret"}
        )

        article = client.to_article_model(metadata, raw_payload)

        self.assertEqual(article.source, "elsevier_xml")
        self.assertEqual(
            article.metadata.authors,
            ["Jane Doe", "Smith, J.", "Open Climate Consortium"],
        )

    def test_elsevier_xml_root_is_reused_across_asset_and_article_conversion(
        self,
    ) -> None:
        metadata = {
            "doi": "10.1016/test-authors",
            "title": "Elsevier Author Example",
            "landing_page_url": "https://example.test/article",
        }
        xml_body = golden_criteria_scenario_asset(
            "elsevier_author_groups_minimal", "original.xml"
        ).read_bytes()
        raw_payload = RawFulltextPayload(
            provider="elsevier",
            content=replace(
                ProviderContent(
                    route_kind="official",
                    source_url="https://api.elsevier.com/content/article/doi/10.1016%2Ftest-authors",
                    content_type="text/xml",
                    body=xml_body,
                    reason="Downloaded full text from the official Elsevier API.",
                ),
                source_url="https://api.elsevier.com/content/article/doi/10.1016%2Ftest-authors",
                content_type="text/xml",
                body=xml_body,
            ),
        )
        context = RuntimeContext(
            env={"ELSEVIER_API_KEY": "secret"}, transport=mock.Mock()
        )
        client = elsevier_provider.ElsevierClient(
            transport=mock.Mock(), env={"ELSEVIER_API_KEY": "secret"}
        )

        with mock.patch.object(
            _elsevier_xml,
            "parse_xml",
            wraps=_elsevier_xml.parse_xml,
        ) as parse_xml:
            _elsevier_assets.extract_elsevier_asset_references(
                raw_payload.content.body,
                context=context,
                source_url=raw_payload.content.source_url,
            )
            article = client.to_article_model(metadata, raw_payload, context=context)

        self.assertEqual(parse_xml.call_count, 1)
        self.assertEqual(article.source, "elsevier_xml")


if __name__ == "__main__":
    unittest.main()

if __name__ == "__main__":
    unittest.main()

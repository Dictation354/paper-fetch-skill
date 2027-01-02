from __future__ import annotations

import tempfile
from unittest import mock

import pytest

from paper_fetch.extraction.html.signals import HtmlExtractionFailure
from paper_fetch.providers import (
    _ams_authors,
)
from paper_fetch.providers.ams import AmsClient
from paper_fetch.providers.atypon_browser_workflow.markdown import (
    extract_atypon_browser_workflow_markdown,
)
from paper_fetch.providers.browser_runtime import types as browser_types
from paper_fetch.quality.assets import build_asset_quality_summary
from paper_fetch.tracing import trace_event
from tests.support._atypon_browser_workflow_provider_support import (
    AtyponBrowserWorkflowProviderTestCase,
    _typed_raw_payload,
)
from tests.support._browser_workflow_deps import install_browser_workflow_deps
from tests.support._paper_fetch_support import fulltext_pdf_bytes
from tests.support.browser_assets import fragment_assets
from tests.support.trace import trace_facts
from tests.support.transport import configure_stream_transport

AMS_DOI = "10.1175/jcli-d-23-0738.1"
AMS_TITLE = "Human Influence Has Increased the Likelihood of Extreme Autumn Fire Weather in California"
AMS_LANDING_URL = (
    "https://journals.ametsoc.org/view/journals/clim/37/24/JCLI-D-23-0738.1.xml"
)
AMS_PDF_URL = (
    "https://journals.ametsoc.org/downloadpdf/journals/clim/37/24/JCLI-D-23-0738.1.xml"
)
AMS_XML_URL = (
    "https://journals.ametsoc.org/doc/journals/clim/37/24/JCLI-D-23-0738.1.xml"
)


class AmsProviderTests(AtyponBrowserWorkflowProviderTestCase):
    def setUp(self):
        super().setUp()
        # These tests exercise acquisition after the separately tested auth gate.
        patcher = mock.patch(
            "paper_fetch.auth.has_verified_ams_profile", return_value=True
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _metadata(self) -> dict[str, object]:
        return {
            "doi": AMS_DOI,
            "title": AMS_TITLE,
            "landing_page_url": AMS_LANDING_URL,
            "fulltext_links": [
                {
                    "url": AMS_XML_URL,
                    "content_type": "application/xml",
                    "intended_application": "text-mining",
                },
                {
                    "url": AMS_PDF_URL,
                    "content_type": "text/html",
                    "intended_application": "similarity-checking",
                },
            ],
        }

    def test_ams_uses_browser_html_by_default_without_direct_http(self) -> None:
        html = (
            "<html><head><meta name='citation_author' content='Ada Example'></head>"
            "<body><div id='articleBody'><section id='bodymatter'><h2>Results</h2>"
            "<p>Body text.</p></section></div></body></html>"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            runtime = self._runtime_config(tmpdir, "ams", AMS_DOI)
            transport = mock.Mock()
            configure_stream_transport(transport)
            client = AmsClient(transport=transport, env={})
            mocked_load_runtime = mock.Mock(return_value=runtime)
            mocked_ensure_runtime = mock.Mock()
            mocked_browser_html = mock.Mock(
                return_value=browser_types.BrowserFetchedHtml(
                    source_url=AMS_LANDING_URL,
                    final_url=AMS_LANDING_URL,
                    html=html,
                    response_status=200,
                    response_headers={"content-type": "text/html"},
                    title=AMS_TITLE,
                    summary="AMS article body",
                    browser_context_seed={
                        "browser_final_url": AMS_LANDING_URL,
                        "paper_fetch_html_fetcher": "solverr",
                    },
                )
            )
            self.enterContext(
                mock.patch(
                    "paper_fetch.providers.browser_workflow.html_extraction.extract_atypon_browser_workflow_markdown",
                    mock.Mock(
                        return_value=(
                            f"# {AMS_TITLE}\n\n## Results\n\n" + ("Body text " * 120),
                            {"title": AMS_TITLE},
                        )
                    ),
                )
            )
            install_browser_workflow_deps(
                client,
                load_runtime_config=mocked_load_runtime,
                ensure_runtime_ready=mocked_ensure_runtime,
                fetch_html_with_browser=mocked_browser_html,
            )

            raw_payload = client.fetch_raw_fulltext(AMS_DOI, self._metadata())
            article = client.to_article_model(self._metadata(), raw_payload)

        self.assertEqual(raw_payload.content.route_kind, "html")
        self.assertEqual(raw_payload.content.diagnostics["html_fetcher"], "solverr")
        self.assertEqual(article.source, "ams_html")
        self.assertIn(
            trace_facts(trace_event("fulltext", "ams_html", "ok")),
            trace_facts(article.trace),
        )
        mocked_load_runtime.assert_called_once_with(
            {},
            provider="ams",
            doi=AMS_DOI,
        )
        assert (
            mocked_ensure_runtime.call_args.args[0].browser_budget_ms
            == runtime.timeout_ms
        )
        mocked_browser_html.assert_called_once()
        self.assertEqual(
            list(mocked_browser_html.call_args.args[0]),
            [AMS_LANDING_URL],
        )
        self.assertFalse(
            any(
                candidate == AMS_XML_URL or "/doc/" in candidate
                for candidate in mocked_browser_html.call_args.args[0]
            )
        )
        transport.request.assert_not_called()

    def test_ams_browser_html_failure_uses_seeded_browser_pdf(self) -> None:
        seed = {
            "browser_cookies": [
                {
                    "name": "aws-waf-token",
                    "value": "saved",
                    "domain": ".ametsoc.org",
                    "path": "/",
                }
            ],
            "browser_final_url": AMS_LANDING_URL,
        }
        pdf_payload = _typed_raw_payload(
            provider="ams",
            source_url=AMS_PDF_URL,
            content_type="application/pdf",
            body=fulltext_pdf_bytes(),
            route="pdf_fallback",
            markdown_text=f"# {AMS_TITLE}\n\n## Results\n\n" + ("Body text " * 120),
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            runtime = self._runtime_config(tmpdir, "ams", AMS_DOI)
            client = AmsClient(transport=mock.Mock(), env={})
            mocked_pdf = mock.Mock(return_value=pdf_payload)
            self.enterContext(
                mock.patch(
                    "paper_fetch.providers.browser_workflow.pdf_fallback.fetch_seeded_browser_pdf_payload",
                    mocked_pdf,
                )
            )
            install_browser_workflow_deps(
                client,
                load_runtime_config=mock.Mock(return_value=runtime),
                ensure_runtime_ready=mock.Mock(),
                fetch_html_with_browser=mock.Mock(
                    side_effect=browser_types.BrowserRuntimeFailure(
                        "cloudflare_challenge",
                        "AWS WAF verification page remained active.",
                        browser_context_seed=seed,
                    )
                ),
            )

            raw_payload = client.fetch_raw_fulltext(AMS_DOI, self._metadata())
            article = client.to_article_model(self._metadata(), raw_payload)

        mocked_pdf.assert_called_once()
        self.assertEqual(mocked_pdf.call_args.kwargs["provider"], "ams")
        self.assertEqual(
            mocked_pdf.call_args.kwargs["browser_context_seed"],
            seed,
        )
        self.assertEqual(
            mocked_pdf.call_args.kwargs["html_failure_reason"],
            "cloudflare_challenge",
        )
        self.assertIn(AMS_PDF_URL, mocked_pdf.call_args.kwargs["pdf_candidates"])
        self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
        self.assertEqual(article.source, "ams_pdf")
        self.assertIn(
            trace_facts(trace_event("fulltext", "ams_pdf_fallback", "ok")),
            trace_facts(raw_payload.trace),
        )

    def test_ams_old_style_doi_builds_html_candidate_and_uses_explicit_pdf_candidates(
        self,
    ) -> None:
        client = AmsClient(transport=None, env={})
        old_doi = "10.1175/1520-0469(1967)024<0241:teotaw>2.0.co;2"
        old_landing = (
            "https://journals.ametsoc.org/view/journals/atsc/24/3/"
            "1520-0469_1967_024_0241_teotaw_2_0_co_2.xml"
        )
        old_pdf = (
            "https://journals.ametsoc.org/downloadpdf/view/journals/atsc/24/3/"
            "1520-0469_1967_024_0241_teotaw_2_0_co_2.pdf"
        )

        self.assertEqual(
            client.html_candidates(old_doi, {"doi": old_doi}),
            [
                "https://doi.org/10.1175/1520-0469%281967%29024%3C0241%3Ateotaw%3E2.0.co%3B2"
            ],
        )
        self.assertEqual(
            client.pdf_candidates(
                old_doi, {"doi": old_doi, "landing_page_url": old_landing}
            ),
            [],
        )
        self.assertEqual(
            client.pdf_candidates(
                old_doi, {"doi": old_doi, "landing_page_url": old_pdf}
            ),
            [old_pdf],
        )

    def test_ams_html_extraction_failure_seeds_browser_pdf_from_citation_url(
        self,
    ) -> None:
        citation_pdf_url = (
            "https://journals.ametsoc.org/downloadpdf/journals/clim/38/1/AMS-TEST.1.xml"
        )
        html = f"""
        <html><head><meta name="citation_pdf_url" content="{citation_pdf_url}"></head>
        <body><article><section role="doc-abstract"><p>Abstract only.</p></section></article></body></html>
        """
        browser_html = browser_types.BrowserFetchedHtml(
            source_url=AMS_LANDING_URL,
            final_url=AMS_LANDING_URL,
            html=html,
            response_status=200,
            response_headers={"content-type": "text/html"},
            title=AMS_TITLE,
            summary="Abstract only.",
            browser_context_seed={"browser_final_url": AMS_LANDING_URL},
        )
        pdf_payload = _typed_raw_payload(
            provider="ams",
            source_url=citation_pdf_url,
            content_type="application/pdf",
            body=fulltext_pdf_bytes(),
            route="pdf_fallback",
            markdown_text=f"# {AMS_TITLE}\n\n## Results\n\n" + ("Body text " * 120),
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            runtime = self._runtime_config(tmpdir, "ams", AMS_DOI)
            client = AmsClient(transport=mock.Mock(), env={})
            mocked_pdf = mock.Mock(return_value=pdf_payload)
            self.enterContext(
                mock.patch(
                    "paper_fetch.providers.browser_workflow.html_extraction.extract_atypon_browser_workflow_markdown",
                    mock.Mock(
                        side_effect=HtmlExtractionFailure(
                            "abstract_only", "Abstract only."
                        )
                    ),
                )
            )
            self.enterContext(
                mock.patch(
                    "paper_fetch.providers.browser_workflow.pdf_fallback.fetch_seeded_browser_pdf_payload",
                    mocked_pdf,
                )
            )
            install_browser_workflow_deps(
                client,
                load_runtime_config=mock.Mock(return_value=runtime),
                ensure_runtime_ready=mock.Mock(),
                fetch_html_with_browser=mock.Mock(return_value=browser_html),
            )

            raw_payload = client.fetch_raw_fulltext(
                AMS_DOI,
                {
                    "doi": AMS_DOI,
                    "title": AMS_TITLE,
                    "landing_page_url": AMS_LANDING_URL,
                },
            )

        self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
        self.assertEqual(raw_payload.content.source_url, citation_pdf_url)
        mocked_pdf.assert_called_once()
        self.assertEqual(
            mocked_pdf.call_args.kwargs["pdf_candidates"][0],
            citation_pdf_url,
        )

    def test_ams_asset_extractor_uses_lazy_image_and_gallery_link(self) -> None:
        html = """
        <article>
          <figure>
            <a class="figure-link">
              <img
                data-image-src="/view/journals/clim/37/24/inline-JCLI-D-23-0738.1-f1.jpg"
                src="/skin/site/img/Blank.svg"
                alt="Fig. 1."
              />
            </a>
            <pf-box class="figure-popover">
              <img
                data-image-src="/view/journals/clim/37/24/full-JCLI-D-23-0738.1-f1.jpg"
                src="/skin/site/img/Blank.svg"
                alt="Fig. 1."
              />
            </pf-box>
            <a
              title="View in gallery"
              href="/view/journals/clim/37/24/full-JCLI-D-23-0738.1-f1.jpg"
            >View in gallery</a>
            <figcaption><b>Fig. 1.</b> Schematic.</figcaption>
          </figure>
        </article>
        """

        assets = fragment_assets(
            "ams",
            html,
            AMS_LANDING_URL,
            asset_profile="body",
        )

        self.assertEqual(len(assets), 1)
        self.assertEqual(
            assets[0]["url"],
            "https://journals.ametsoc.org/view/journals/clim/37/24/full-JCLI-D-23-0738.1-f1.jpg",
        )
        self.assertEqual(
            assets[0]["preview_url"],
            "https://journals.ametsoc.org/view/journals/clim/37/24/inline-JCLI-D-23-0738.1-f1.jpg",
        )
        self.assertEqual(
            assets[0]["full_size_url"],
            "https://journals.ametsoc.org/view/journals/clim/37/24/full-JCLI-D-23-0738.1-f1.jpg",
        )
        self.assertNotIn("Blank.svg", assets[0]["url"])

    def test_ams_formula_asset_extractor_uses_lazy_formula_image(self) -> None:
        html = """
        <article id="articleBody">
          <figure>
            <img
              data-image-src="/view/journals/hydr/20/1/images/inline-jhm-d-18-0159_1-f1.jpg"
              src="/skin/site/img/Blank.svg"
              alt="Fig. 1."
            />
            <figcaption><b>Fig. 1.</b> Schematic.</figcaption>
          </figure>
          <section>
            <h2>1. Introduction</h2>
            <p>
              This article section contains enough narrative body text for the
              AMS HTML quality gate while keeping the fixture
              focused on lazy formula image handling. The paragraph describes
              atmospheric moisture transport, precipitation recycling, regional
              source attribution, and trajectory-based diagnostics in ordinary
              prose so that extraction can distinguish it from a gallery shell.
              The text intentionally continues with additional body content
              about evaporation, precipitable water, local and external source
              regions, and hydrologic interpretation before the equation image.
            </p>
            <div class="formula" id="e1">
              <div class="image-wrapper flex flex-col flex-align-start">
                <img
                  data-image-src="/view/journals/hydr/20/1/images/inline-jhm-d-18-0159_1-e1.gif"
                  src="/skin/site/img/Blank.svg"
                  alt="e1"
                />
              </div>
            </div>
            <p>
              The following sentence confirms that normal article prose resumes
              after the equation and remains separate from the formula image.
            </p>
          </section>
        </article>
        """

        assets = fragment_assets(
            "ams",
            html,
            "https://journals.ametsoc.org/view/journals/hydr/20/1/jhm-d-18-0159_1.xml",
            asset_profile="body",
        )
        figure_assets = [asset for asset in assets if asset.get("kind") == "figure"]
        formula_assets = [asset for asset in assets if asset.get("kind") == "formula"]

        self.assertEqual(len(figure_assets), 1)
        self.assertEqual(len(formula_assets), 1)
        self.assertEqual(formula_assets[0]["anchor_key"], "#e1")
        self.assertIsNone(formula_assets[0]["heading"])
        self.assertEqual(
            formula_assets[0]["url"],
            (
                "https://journals.ametsoc.org/view/journals/hydr/20/1/images/"
                "inline-jhm-d-18-0159_1-e1.gif"
            ),
        )
        self.assertNotIn("Blank.svg", formula_assets[0]["url"])
        self.assertEqual(figure_assets[0]["kind"], "figure")
        asset_summary = build_asset_quality_summary(
            assets,
            asset_profile="none",
            archive_enabled=False,
        )
        self.assertEqual(asset_summary.by_kind["figure"].total, 1)
        self.assertEqual(asset_summary.by_kind["formula"].total, 1)

        markdown, _ = extract_atypon_browser_workflow_markdown(
            html,
            "https://journals.ametsoc.org/view/journals/hydr/20/1/jhm-d-18-0159_1.xml",
            "ams",
            metadata={"doi": "10.1175/JHM-D-18-0159.1"},
        )

        self.assertIn(
            "![Formula](https://journals.ametsoc.org/view/journals/hydr/20/1/images/inline-jhm-d-18-0159_1-e1.gif)",
            markdown,
        )
        self.assertNotIn("![Formula](/skin/site/img/Blank.svg)", markdown)

    def test_ams_asset_extractor_prefers_download_figure_source_file(self) -> None:
        html = """
        <article>
          <div id="fig2" class="figure">
            <figure>
              <div class="figure-image-wrapper">
                <img
                  data-image-src="/view/journals/apme/63/12/inline-JAMC-D-24-0048.1-f2.jpg"
                  src="/skin/site/img/Blank.svg"
                  alt="Fig. 2."
                />
                <pf-box class="figure-popover">
                  <img
                    data-image-src="/view/journals/apme/63/12/full-JAMC-D-24-0048.1-f2.jpg"
                    src="/skin/site/img/Blank.svg"
                    alt="Fig. 2."
                  />
                </pf-box>
              </div>
              <div class="figure-text-wrapper">
                <figcaption>Fig. 2.</figcaption>
                <p>U-Net model architecture is shown here.</p>
                <ul>
                  <li class="download-figure">
                    <a download="JAMC-D-24-0048.1-f2.eps"
                       href="/view/journals/apme/63/12/JAMC-D-24-0048.1-f2.eps">Download Figure</a>
                  </li>
                  <li class="download-figure">
                    <a href="#" class="export-figure-ppt"
                       data-image-uris="/view/journals/apme/63/12/full-JAMC-D-24-0048.1-f2.jpg">
                       Download figure as PowerPoint slide
                    </a>
                  </li>
                </ul>
              </div>
            </figure>
          </div>
        </article>
        """

        assets = fragment_assets(
            "ams",
            html,
            AMS_LANDING_URL,
            asset_profile="body",
        )

        self.assertEqual(len(assets), 1)
        self.assertEqual(
            assets[0]["download_url"],
            "https://journals.ametsoc.org/view/journals/apme/63/12/JAMC-D-24-0048.1-f2.eps",
        )
        self.assertEqual(assets[0]["source_asset_format"], "eps")
        self.assertEqual(assets[0]["source_filename"], "JAMC-D-24-0048.1-f2.eps")
        self.assertEqual(
            assets[0]["full_size_url"],
            "https://journals.ametsoc.org/view/journals/apme/63/12/full-JAMC-D-24-0048.1-f2.jpg",
        )
        self.assertNotEqual(assets[0]["download_url"], "#")

    def test_ams_browser_asset_scope_preserves_download_figure_source_after_cleanup(
        self,
    ) -> None:
        html = """
        <html>
          <body>
            <div id="articleBody">
              <p>
                Drought monitoring body text with enough prose to select the
                article body container for browser workflow asset extraction.
              </p>
              <div id="fig2" class="figure">
                <figure>
                  <div class="figure-image-wrapper">
                    <img
                      data-image-src="/view/journals/apme/63/12/inline-JAMC-D-24-0048.1-f2.jpg"
                      src="/skin/site/img/Blank.svg"
                      alt="Fig. 2."
                    />
                    <pf-box class="figure-popover">
                      <img
                        data-image-src="/view/journals/apme/63/12/full-JAMC-D-24-0048.1-f2.jpg"
                        src="/skin/site/img/Blank.svg"
                        alt="Fig. 2."
                      />
                    </pf-box>
                  </div>
                  <div class="figure-text-wrapper">
                    <figcaption>Fig. 2.</figcaption>
                    <p>U-Net model architecture is shown here.</p>
                    <ul>
                      <li class="download-figure">
                        <a download="JAMC-D-24-0048.1-f2.eps"
                           href="/view/journals/apme/63/12/JAMC-D-24-0048.1-f2.eps">Download Figure</a>
                      </li>
                      <li class="download-figure">
                        <a href="#" class="export-figure-ppt"
                           data-image-uris="/view/journals/apme/63/12/full-JAMC-D-24-0048.1-f2.jpg">
                           Download figure as PowerPoint slide
                        </a>
                      </li>
                    </ul>
                  </div>
                </figure>
              </div>
            </div>
          </body>
        </html>
        """

        assets = fragment_assets("ams", html, AMS_LANDING_URL)
        self.assertEqual(len(assets), 1)
        self.assertEqual(
            assets[0]["download_url"],
            "https://journals.ametsoc.org/view/journals/apme/63/12/JAMC-D-24-0048.1-f2.eps",
        )
        self.assertEqual(assets[0]["source_asset_format"], "eps")
        self.assertEqual(assets[0]["source_filename"], "JAMC-D-24-0048.1-f2.eps")

    def test_ams_tablewrap_image_does_not_duplicate_generic_figure_asset(self) -> None:
        html = """
        <article>
          <figure class="tableWrap" id="tbl1">
            <span class="tableWrapLabel">Table 1.</span>
            <span class="tableWrapCaption"><p>Observed values.</p></span>
            <img
              data-image-src="/view/journals/clim/37/24/full-JCLI-D-23-0738.1-t1.jpg"
              src="/skin/site/img/Blank.svg"
              alt="Table 1."
            />
          </figure>
        </article>
        """

        assets = fragment_assets(
            "ams",
            html,
            AMS_LANDING_URL,
            asset_profile="body",
        )

        self.assertEqual(len(assets), 1)
        self.assertEqual(assets[0]["kind"], "table")
        self.assertEqual(assets[0]["heading"], "Table 1.")
        self.assertIn("full-JCLI-D-23-0738.1-t1.jpg", assets[0]["url"])

    def test_ams_author_and_reference_helpers_use_shared_extractors(self) -> None:
        self.assertEqual(
            _ams_authors.extract_authors(
                """
                <html><head>
                  <meta name="dc.Creator" content="Ada Example">
                </head><body></body></html>
                """
            ),
            ["Ada Example"],
        )
        self.assertEqual(
            _ams_authors.extract_authors(
                """
                <html><body>
                  <div class="authors"><a>Grace Fallback</a></div>
                </body></html>
                """
            ),
            ["Grace Fallback"],
        )

        prose = (
            "This study reports independent atmospheric measurements at the study sites. "
            * 12
        )
        _, extraction = extract_atypon_browser_workflow_markdown(
            f"""<html><head>
              <meta name="citation_reference" content="Stale meta reference">
            </head><body><article id="articleBody"><section><h2>Measurements</h2><p>{prose}</p></section>
              <section data-title="References">
                <ol><li>Numbered Reference (2024). https://doi.org/10.1175/example</li></ol>
              </section>
            </article></body></html>""",
            AMS_LANDING_URL,
            "ams",
            metadata={"title": AMS_TITLE},
        )
        references = extraction["references"]

        self.assertEqual(len(references), 1)
        self.assertEqual(references[0]["label"], "1.")
        self.assertIn("Numbered Reference", str(references[0]["raw"]))
        self.assertNotIn("Stale meta reference", str(references[0]["raw"]))

    def test_source_order_roles_and_component_controls(self) -> None:
        from paper_fetch.models.builders import article_from_markdown
        from paper_fetch.models.codec import article_from_payload

        prose = (
            "Observations were compared at the study sites across three successive years. "
            * 9
        )
        html = f"""<div class="container-fulltext-display">
        <section class="abstract" lang="es"><h2>Resumen</h2><p>Repetido.</p></section>
        <section class="abstract" lang="en"><h2>Summary</h2><p>Repetido.</p></section>
        <div id="contentRoot"><p>Leading note.</p><div id="articleBody">
        <div class="section" id="parent"><h2>Metrics</h2><p>{prose}</p><div>
        <div class="section" id="sub"><h3>Permissions</h3><p>Download Figure</p></div></div>
        <p class="my-popover-research">Download Figure</p><figure><div class="figure-text-wrapper">
        <figcaption>Fig. 1.</figcaption><p class="citation-method">Citation is a measured variable.</p>
        <ul><li class="download-figure"><a download="f.eps">Download chart UI</a></li></ul></div></figure></div>
        <app-group><app><h2>APPENDIX</h2><p>Appendix methods.</p></app></app-group>
        <ack><h2>Acknowledgments.</h2><p>Supported by grant.</p></ack>
        <div class="section"><h2>Data availability statement.</h2><p>Archived.</p></div>
        <section class="refSection"><h2>References</h2><ul class="refList"><li><div class="reference">
        <p class="citationText">Download metrics (2023).</p><ul class="citationActions"><li>Lookup UI</li></ul>
        <p>Independent annotation.</p></div></li></ul></section></div><p>Following note.</p></div></div>"""
        md, payload = extract_atypon_browser_workflow_markdown(
            html, AMS_LANDING_URL, "ams", metadata=self._metadata()
        )
        article = article_from_markdown(
            source="ams_html",
            doi=AMS_DOI,
            metadata={**self._metadata(), "references": payload["references"]},
            markdown_text=md,
            abstract_sections=payload["abstract_sections"],
            body_sections=payload["body_sections"],
        )
        restored = article_from_payload(article.to_dict())
        assert [
            (s.heading, s.language) for s in restored.sections if s.kind == "abstract"
        ] == [("Resumen", "es"), ("Summary", "en")]
        md = restored.to_ai_markdown(max_tokens="full_text", include_refs="all")
        for word in ["Download chart UI", "Lookup UI"]:
            assert word not in md
        assert md.count("Download Figure") == 2 and md.count("Repetido.") == 2
        anchors = [
            "Leading note.",
            "## Metrics",
            "### Permissions",
            "Citation is a measured variable.",
            "## APPENDIX",
            "## Acknowledgments.",
            "## Data availability statement.",
            "Independent annotation.",
            "Following note.",
            "Download metrics (2023).",
        ]
        assert [md.index(x) for x in anchors] == sorted(md.index(x) for x in anchors)
        assert [
            (s.heading, s.kind)
            for s in restored.sections
            if s.heading.startswith(("APPENDIX", "Data avail"))
        ] == [
            ("APPENDIX", "back_matter"),
            ("Data availability statement.", "data_availability"),
        ]
        owners = [
            s
            for s in restored.sections
            if s.text
            and (s.heading == "Metrics" or "Citation is a measured variable" in s.text)
        ]
        assert owners[0].source_selector == owners[1].source_selector

    def test_abstract_with_long_appendix_enters_partial_recovery(self) -> None:
        from paper_fetch.extraction.html.signals import HtmlExtractionFailure

        body = (
            "Ancillary measurements are supplied here for independent verification. "
            * 100
        )
        html = f"""<div class="container-fulltext-display">
          <section class="abstract"><h2>Abstract</h2><p>Measured atmospheric transport.</p></section>
          <div id="articleBody"><app><h2>APPENDIX</h2><p>{body}</p></app></div>
        </div>"""
        with self.assertRaises(HtmlExtractionFailure) as caught:
            extract_atypon_browser_workflow_markdown(
                html, AMS_LANDING_URL, "ams", metadata=self._metadata()
            )
        _, payload = caught.exception.partial_extraction
        self.assertEqual(
            payload["abstract_sections"][0].text, "Measured atmospheric transport."
        )
        self.assertEqual(
            [(s.kind, s.text) for s in payload["body_sections"]],
            [("back_matter", body.strip())],
        )

    def test_distinct_objects_with_one_image_url_keep_source_ids(self) -> None:
        html = """<div id="articleBody">
          <figure id="fig1"><img src="/common.jpg" alt="Fig. 1."/><figcaption>Shared caption.</figcaption>
            <a href="/sources/meteorology.eps" download="one.eps">Download</a></figure>
          <figure id="fig2"><img src="/common.jpg" alt="Fig. 2."/><figcaption>Shared caption.</figcaption>
            <a href="/sources/measurements.eps" download="two.eps">Download</a></figure>
          <div class="tableWrap" id="tbl1"><span class="tableWrapLabel">Table 1.</span>
            <div class="image-wrapper"><img src="/common.jpg" alt="Table 1."/></div></div>
        </div>"""
        assets = fragment_assets("ams", html, AMS_LANDING_URL, asset_profile="body")
        self.assertEqual(
            [(a["kind"], a["anchor_key"].removeprefix("#")) for a in assets],
            [("figure", "fig1"), ("figure", "fig2"), ("table", "tbl1")],
        )
        self.assertEqual(
            [
                a["download_url"].rsplit("/", 1)[-1]
                for a in assets
                if a["kind"] == "figure"
            ],
            ["meteorology.eps", "measurements.eps"],
        )


def test_ams_fig_b2_popover_is_a_rendition_of_the_download_only():
    # Minimal variant from the two archived figB2 descriptors.
    filename = "KV-AMS-MWRV230032A004.tif"
    html = f"""<figure id="figB2"><div class="image-wrapper">
      <img src="inline-{filename}" alt="Fig. B2.">
      <pf-box class="figure-popover"><img data-image-src="/view{filename}"></pf-box></div>
      <div class="figure-text-wrapper"><figcaption>Fig. B2.</figcaption><p>Panel observations.</p>
      <li class="download-figure"><a href="{filename}" download="{filename}">Download</a></li></div>
      <a href="other.jpg"><img src="other.jpg" alt="Panel B"></a></figure>"""
    assets = fragment_assets("ams", html, AMS_LANDING_URL, asset_profile="body")
    assert len(assets) == 2
    assert (
        assets[0]["download_url"] == AMS_LANDING_URL.rsplit("/", 1)[0] + "/" + filename
    )
    assert "Panel observations." in assets[0]["caption"]
    assert assets[1]["url"].endswith("/other.jpg")
    assert "download_url" not in assets[1]


@pytest.mark.parametrize(
    "scope", ['id="articleBody"', 'id="contentRoot"', 'class="component-content-html"']
)
def test_ams_formula_candidates_and_missing_objects_round_trip(tmp_path, scope):
    from paper_fetch.extraction.html.assets import (
        FIGURE_KIND,
        AssetDownloadOptions,
        download_assets,
    )
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
    from paper_fetch.providers.browser_workflow.assets import (
        _browser_workflow_image_download_candidates,
    )
    from paper_fetch.runtime import RuntimeContext
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
    from tests.support.wiley_page_assets import png_bytes

    prose = (
        "Atmospheric moisture transport and precipitation recycling were measured across all sites. "
        * 9
    )
    html = f"""<article {scope}><section id="s1"><h2>1. Introduction</h2>
    <p>{prose} Water <inline-formula><img src="/view/full-x-inf1.gif"></inline-formula>,
    followed by <inline-formula><math><mi>T</mi></math><img src="/view/unused.gif"></inline-formula>.</p>
    <div class="formula" id="E1"><img data-full-size="big-e1.gif" src="/view/inline-x-e1.gif"></div>
    <p>Conclusion. {prose}</p></section></article>"""
    transport = FixtureHtmlTransport({})
    client = AmsClient(transport, {})
    metadata = {"doi": AMS_DOI, "title": AMS_TITLE}
    with RuntimeContext(env={}, transport=transport, asset_profile="body") as context:
        raw = RawFulltextPayload(
            "ams",
            ProviderContent(
                route_kind="html",
                source_url=AMS_LANDING_URL,
                content_type="text/html",
                body=html.encode(),
                merged_metadata=metadata,
            ),
        )
        raw = client.ensure_html_markdown(raw, metadata, context=context)
        assets = raw.content.extracted_assets
        assert len(assets) == 2
        inline, display = [a["url"] for a in assets]
        assert inline == "https://journals.ametsoc.org/view/full-x-inf1.gif"
        assert display == AMS_LANDING_URL.rsplit("/", 1)[0] + "/big-e1.gif"

        def render(failures, local=None):
            article = client.to_article_model(
                metadata,
                raw,
                asset_failures=failures,
                downloaded_assets=local,
                context=context,
            )
            restored = article_from_payload(article.to_dict())
            return restored.to_ai_markdown(
                asset_profile="body", max_tokens="full_text"
            ), restored.quality

        md, quality = render([])
        assert inline in md and display in md and "$T$" in md and "unused.gif" not in md
        assert quality.semantic_losses.formula_missing_count == 0

        def download():
            return download_assets(
                FIGURE_KIND,
                transport,
                article_id=AMS_DOI,
                assets=assets,
                output_dir=tmp_path,
                user_agent="fixture",
                asset_profile="body",
                options=AssetDownloadOptions(
                    runtime_context=context,
                    provider_name="ams",
                    candidate_builder=_browser_workflow_image_download_candidates,
                ),
            )

        result = download()
        failures = result["asset_failures"]
        assert len(transport.calls) == 3 and len(failures) == 2
        md, quality = render(failures)
        assert (
            md.count("[Formula unavailable]")
            == quality.semantic_losses.formula_missing_count
            == 2
        )
        assert "$T$" in md and len(quality.asset_failures) == 2
        for status in (None, 403, 410):
            first, second = failures
            prior = {**second["candidate_failures"][0], "status": status}
            md, quality = render(
                [{**first, "status": status}, {**second, "candidate_failures": [prior]}]
            )
            assert quality.semantic_losses.formula_missing_count == (
                2 if status == 410 else 0
            )
            if status != 410:
                assert inline in md and display in md
        for url in (inline, assets[1]["formula_urls"][1]):
            transport.responses[url] = http_response(url, png_bytes(), "image/png")
        result = download()
        assert not result["asset_failures"], result["asset_failures"]
        md, quality = render([], result["assets"])
        assert len(result["assets"]) == 2
        assert quality.semantic_losses.formula_missing_count == 0
        assert all(a["path"] in md for a in result["assets"]), (result["assets"], md)
        assert inline not in md and display not in md


@pytest.mark.parametrize(
    "scope", ['id="articleBody"', 'id="contentRoot"', 'class="component-content-html"']
)
def test_ams_caption_formula_ownership(scope, tmp_path):
    from paper_fetch.delivery.receipts import save_reading_artifacts

    prose = "Wave activity is calculated at each latitude and longitude. " * 14
    formula = '<inline-formula><img src="/view/shared.gif"></inline-formula>'
    html = f"""<article {scope}><section id="s"><h2>1. Introduction</h2>
    <p>{prose} Body {formula}.</p>
    <figure id="fig1"><img src="/view/f1.jpg" alt="Fig. 1.">
    <div class="figure-text-wrapper"><figcaption>Fig. 1.</figcaption>
    <p>First {formula} then {formula} end.</p></div></figure>
    <div class="formula" id="e1"><div class="image-wrapper">
    <img data-image-src="/view/small.gif" src="/skin/hash/img/Blank.svg">
    <pf-box class="generic-popover"><img data-image-src="/view/big.gif"></pf-box>
    </div></div><div class="tableWrap" id="t1"><span class="tableWrapLabel">Table 1.</span>
    <div class="tableWrapCaption"><p>Table note {formula} here.</p></div>
    <img src="/view/t1.jpg" alt="Table 1."></div><p>{prose}</p></section></article>"""
    markdown, extraction = extract_atypon_browser_workflow_markdown(
        html, AMS_LANDING_URL, "ams", metadata={"title": AMS_TITLE, "doi": AMS_DOI}
    )
    assets = extraction["extracted_assets"]
    assert [a["kind"] for a in assets if a["kind"] != "formula"] == ["figure", "table"]
    formulas = [a for a in assets if a["kind"] == "formula"]
    assert len(formulas) == len({a["asset_id"] for a in formulas}) == 5
    assert [url.split("/")[-1] for url in formulas[3]["formula_urls"]] == [
        "big.gif",
        "small.gif",
    ]
    assert markdown.count("![Formula]") == 5

    # Assemble the partial download through the same cached HTML route as fetch.
    from paper_fetch.artifacts import ArtifactStore
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.targeted_assets import capture_asset_context
    from tests.support.wiley_page_assets import png_bytes

    client = AmsClient(None, {})
    metadata = {"doi": AMS_DOI, "title": AMS_TITLE}
    with RuntimeContext(env={}, asset_profile="body") as context:
        raw = RawFulltextPayload(
            "ams",
            ProviderContent(
                route_kind="html",
                source_url=AMS_LANDING_URL,
                content_type="text/html",
                body=html.encode(),
                merged_metadata=metadata,
            ),
        )
        raw = client.ensure_html_markdown(raw, metadata, context=context)
        for i, asset in enumerate(formulas):
            file = tmp_path / f"formula-{i}.png"
            file.write_bytes(png_bytes(40 + i, 20))
            asset["path"] = str(file)
        for downloaded in (None, formulas):
            article = client.to_article_model(
                metadata, raw, downloaded_assets=downloaded, context=context
            )
            capture_asset_context(article, raw.content, provider="ams")
            ArtifactStore.from_download_dir(tmp_path).audit_article_assets(
                article, asset_profile="body"
            )
            restored = article_from_payload(article.to_dict())
            import json

            from paper_fetch.models.objects import descriptors
            from paper_fetch.models.schema import RenderOptions
            from paper_fetch.workflow.rendering import build_fetch_envelope

            env = build_fetch_envelope(
                restored,
                modes={"article", "markdown"},
                render=RenderOptions(asset_profile="body"),
            )
            directory = tmp_path / ("local" if downloaded else "remote")
            save_reading_artifacts(directory, envelope=env, output_dir=tmp_path)
            output = (directory / "body.md").read_text()
            rows = [
                item
                for item in descriptors(
                    json.loads((directory / "objects.json").read_bytes())
                )
                if item["kind"] == "formula"
            ]
            assert len(rows) == 5
            for row in rows:
                (point,) = row["body_positions"]
                assert output.splitlines()[point["line"] - 1][
                    point["column"] - 1 :
                ].startswith("![Formula]")
            assert output.count("![Formula]") == 5
            if downloaded:
                assert (
                    "First ![Formula](../formula-1.png) then ![Formula](../formula-2.png) end."
                    in output
                )
                assert "Table note ![Formula](../formula-4.png) here." in output
            assert output.count("First ![Formula]") == 1
            losses = restored.quality.semantic_losses
            assert (
                losses.formula_fallback_count == 5 and losses.formula_missing_count == 0
            )
            evidence = [d for d in losses.formula_diagnostics if d.get("asset_id")]
            assert [d["asset_id"] for d in evidence] == [
                a["asset_id"] for a in formulas
            ]
            assert {d["formula_source"] for d in evidence} == {"native_image"}
            assert {d["formula_local"] for d in evidence} == {bool(downloaded)}
            assert losses.degraded_formulas != bool(downloaded)


@pytest.mark.parametrize(
    "scope", ['id="articleBody"', 'id="contentRoot"', 'class="component-content-html"']
)
def test_ams_appendix_steps_preserve_each_source_indent(scope):
    from dataclasses import replace

    from paper_fetch.models.codec import article_from_payload
    from tests.support.browser_assets import browser_payload
    from tests.support.verification.source_audit import audit_source

    prose = "Water mass transport was calculated separately for each ocean basin. " * 12
    step = "\u2003"
    html = f"""<article {scope}><section id="s1"><h2>Results</h2>
    <p>{prose} Salinity    gradient.</p></section>
    <app-group><app id="app1"><h2>Algorithm</h2>
    <p>{step * 2}<strong>Repeat</strong></p>
    <p>{step * 4}Integrate forward</p>
    <p>{step * 2}Stop</p></app></app-group></article>"""
    client = AmsClient(transport=None, env={})
    metadata = {"doi": AMS_DOI, "title": "Salinity"}
    raw = browser_payload(client, html, AMS_LANDING_URL, metadata)
    model = article_from_payload(client.to_article_model(metadata, raw).to_dict())
    assert not audit_source(raw.content, model)["checks"]["issues"]
    markdown = model.to_ai_markdown(max_tokens="full_text")
    assert [line for line in markdown.splitlines() if line.startswith(step)] == [
        step * 2 + "**Repeat**",
        step * 4 + "Integrate forward",
        step * 2 + "Stop",
    ]
    assert "Salinity gradient." in markdown
    [section] = [s for s in model.sections if "Integrate forward" in s.text]
    first, nested, last = section.segments
    original = nested.content[0]
    wrong = replace(original, value=original.value.removeprefix(step))
    section.segments = (
        first,
        replace(nested, content=(wrong, *nested.content[1:])),
        last,
    )
    assert any(
        f["code"] == "inline_semantics_lost"
        for f in audit_source(raw.content, model)["checks"]["issues"]
    )


def test_ams_mathml_snapshot_matches_article_formula_and_frame():
    """Constructed AMS page with two processed MathJax frames and a duplicate tab."""
    import json
    from dataclasses import replace

    from paper_fetch.models.segments import MathInline, walk_content
    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.source_snapshot import SourceSnapshotBundle
    from tests.support.browser_assets import browser_payload

    def expression(n, value):
        return f"""<inline-formula id="IE{n}">
          <span class="MathJax_Preview"></span>
          <span class="mjx-chtml MathJax_CHTML" id="MathJax-Element-{n}-Frame">
          <span class="mjx-math" id="IM{n}">{value}</span></span>
          <script type="math/mml" id="MathJax-Element-{n}"><math id="IM{n}"><mi>{value}</mi></math></script>
          </inline-formula>"""

    prose = "Ocean temperatures were measured in the coastal region every month. " * 12
    html = f"""<link rel="canonical" href="{AMS_LANDING_URL}">
        <meta name="citation_doi" content="{AMS_DOI}">
        <section class="abstract">{expression(3, "z")}</section>
        <div class="container-fulltext-display"><div id="articleBody">
        <div class="section" id="s1"><h2>Methods</h2>
        <p>{prose} Compare {expression(1, "x")} and {expression(2, "y")}.</p>
        </div></div></div>"""
    client = AmsClient(None, {})
    metadata = {
        "doi": AMS_DOI,
        "title": "Temperature",
        "landing_page_url": AMS_LANDING_URL,
    }
    raw = browser_payload(client, html, AMS_LANDING_URL, metadata)
    snapshot = SourceSnapshotBundle.capture("ams", AMS_DOI, metadata, raw.content)
    assert snapshot.primary and b"math/mml" not in snapshot.primary
    fields = json.loads(snapshot.resources["article-math.json"])
    assert len(fields["math"]) == 2
    assert [item[-1] for item in fields["math"].values()] == [
        '<math id="IM1"><mi>x</mi></math>',
        '<math id="IM2"><mi>y</mi></math>',
    ]

    def replay(bundle):
        with RuntimeContext(env={}, asset_profile="none") as context:
            payload = extract_source_payload(client, bundle, context)
            return client.to_article_model(metadata, payload, context=context)

    restored = replay(snapshot)
    assert [
        v.latex
        for s in restored.sections
        for v in walk_content(s.segments)
        if isinstance(v, MathInline)
    ] == ["x", "y"]
    assert restored.quality.semantic_losses.formula_fallback_count == 0
    legacy = replay(replace(snapshot, resources={}))
    assert legacy.quality.semantic_losses.formula_fallback_count == 2
    assert "formula_fallback_present" in legacy.quality.flags
    assert "Compare x and y." in legacy.to_ai_markdown(max_tokens="full_text")
    # A MathJax class by itself does not identify a processed equation.
    incomplete = snapshot.primary.replace(b' id="IM1"', b"")
    partial = replay(replace(snapshot, resources={}, primary=incomplete))
    assert partial.quality.semantic_losses.formula_fallback_count == 1
    for changed in (
        snapshot.primary.replace(b"IE1", b"IE4"),
        snapshot.primary.replace(b"IM1", b"IM4"),
        snapshot.primary.replace(b"Element-1-Frame", b"Element-4-Frame"),
        snapshot.primary.replace(AMS_DOI.encode(), b"10.1175/other"),
    ):
        with pytest.raises(ValueError, match="AMS"):
            replay(replace(snapshot, primary=changed))
    for changed in (
        html.replace('id="MathJax-Element-1"', 'id="other"'),
        html.replace('<math id="IM1">', '<math id="other">'),
        html.replace("<mi>x</mi>", '<mi onclick="discard()">x</mi>'),
    ):
        raw = browser_payload(client, changed, AMS_LANDING_URL, metadata)
        captured = SourceSnapshotBundle.capture("ams", AMS_DOI, metadata, raw.content)
        kept = json.loads(captured.resources["article-math.json"])["math"]
        assert [row[0] for row in kept.values()] == ["IE2"]


def test_ams_math_projection_audit_checks_each_occurrence_against_the_frame():
    """Constructed full-text excerpt with two equal expressions at different positions."""
    from dataclasses import replace

    from paper_fetch.models.segments import MathInline
    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.source_snapshot import SourceSnapshotBundle
    from tests.support.browser_assets import browser_payload
    from tests.support.verification.source_audit import audit_source

    def expression(n):
        return f"""<inline-formula id="IE{n}">
          <span class="MathJax_CHTML" id="MathJax-Element-{n}-Frame">
          <span class="mjx-math" id="IM{n}"><span class="mjx-mi">x</span></span></span>
          <script type="math/mml" id="MathJax-Element-{n}"><math id="IM{n}"><mi>x</mi></math></script>
          </inline-formula>"""

    prose = "We measured the nearshore temperature every month for two years. " * 12
    html = f"""<link rel="canonical" href="{AMS_LANDING_URL}">
        <meta name="citation_doi" content="{AMS_DOI}">
        <div class="container-fulltext-display"><div class="component-content-html">
        <div class="content-box-body"><div class="bodyCssRoot"><div id="articleBody">
        <div class="section border-bottom" id="s1"><h2>Methods</h2>
        <p>{prose} Compare {expression(1)} and {expression(2)}.</p>
        </div></div></div></div></div></div>"""
    client = AmsClient(None, {})
    meta = {"doi": AMS_DOI, "title": "Temperature"}
    raw = browser_payload(client, html, AMS_LANDING_URL, meta)
    snapshot = SourceSnapshotBundle.capture("ams", AMS_DOI, meta, raw.content)

    def replay(bundle):
        with RuntimeContext(env={}, asset_profile="none") as context:
            payload = extract_source_payload(client, bundle, context)
            return payload.content, client.to_article_model(
                meta, payload, context=context
            )

    def codes(content, article):
        return {i["code"] for i in audit_source(content, article)["checks"]["issues"]}

    content, article = replay(snapshot)
    assert not codes(content, article)
    foreign = replace(article, doi="10.1175/other")
    assert "source_unclaimed" in codes(content, foreign)
    (section,) = article.sections
    (block,) = section.segments
    left, right = [v for v in block.content if isinstance(v, MathInline)]
    assert left.latex == right.latex == "x"
    assert left.source != right.source
    for replacements, issue in (
        ({left: right, right: left}, "inline_source_mismatch"),
        ({left: replace(left, latex="y")}, "inline_semantics_lost"),
        ({left: replace(left, display=True)}, "inline_source_mismatch"),
        ({left: None}, "inline_source_mismatch"),
    ):
        items = tuple(
            v for item in block.content if (v := replacements.get(item, item))
        )
        section.segments = (replace(block, content=items),)
        assert issue in codes(content, article)
    section.segments = (block,)
    article.quality.semantic_losses.formula_diagnostics.clear()
    assert "formula_diagnostic_missing" in codes(content, article)

    name = "article-math.json"
    changed = snapshot.resources[name].replace(b"<mi>x</mi>", b"<mi>z</mi>", 1)
    assert "formula_degraded" in codes(
        *replay(replace(snapshot, resources={name: changed}))
    )
    assert "formula_degraded" in codes(*replay(replace(snapshot, resources={})))


def test_ams_license_icon_is_local_to_the_contributor_notice():
    """Constructed variants of the unlinked icon on a corrigendum."""
    from tests.support.browser_assets import browser_payload

    icon = '<img alt="" src="/view/journals/clim/37/24/full-creativecommons.gif">'
    license_link = """<div class="accessIcon"><div class="license-link">
        <a rel="license" href="https://creativecommons.org/licenses/by/4.0/"></a>
        </div></div>"""
    prose = "The results on precipitation were reproduced in this comparison. " * 12

    def read(link, image):
        html = f"""{link}<div class="container-fulltext-display">
          <div class="contributor-note"><contributor-notes><div id="n102">
          <p>Copyright notice. {image} Attribution details.</p>
          </div></contributor-notes></div>
          <div id="articleBody"><p>{prose}</p><p>Example {icon} in text.</p></div></div>"""
        client = AmsClient(None, {})
        metadata = {"doi": AMS_DOI, "title": AMS_TITLE}
        raw = browser_payload(client, html, AMS_LANDING_URL, metadata)
        article = client.to_article_model(metadata, raw)
        text = article.to_ai_markdown(max_tokens="full_text")
        assert (
            text.count("Copyright notice.") == text.count("Attribution details.") == 1
        )
        return list(article.object_registry.objects.values())

    (figure,) = read(license_link, icon)
    assert figure.kind == "figure" and "/contributor-notes[" not in figure.source_anchor
    assert len(read("", icon)) == 2
    assert (
        len(read(license_link, icon.replace('alt=""', 'alt="Study illustration"'))) == 2
    )
    assert len(read(license_link, icon.replace("37/24", "39/10"))) == 2


@pytest.mark.parametrize("script_available", [True, False])
def test_summary_mathjax_frame_ids_do_not_override_native_mathml(script_available):
    from bs4 import BeautifulSoup

    from tests.support.verification.browser_regions import browser_owner

    def expression(n):
        script = (
            f'<script type="math/mml" id="MathJax-Element-{n}"><math><mi>x</mi></math></script>'
            if script_available
            else ""
        )
        return f"""<p>A <inline-formula id="IE1">
          <span class="MathJax_Preview"><math><mi>x</mi></math></span>
          <span class="MathJax_CHTML MJXc-processing" id="MathJax-Element-{n}-Frame"></span>{script}
          </inline-formula> value.</p>"""

    page = BeautifulSoup(
        f'<section class="abstract">{expression(21)}</section>'
        f'<div class="container-fulltext-display"><section class="abstract">{expression(22)}</section></div>',
        "lxml",
    )
    summary = page.p
    original = str(page)
    assert browser_owner(summary, "ams") == "panel_equivalent"
    assert str(page) == original
    if script_available:
        frame = summary.select_one(".MathJax_CHTML")
        frame["id"] = "MathJax-Element-8-Frame"
        assert browser_owner(summary, "ams") != "panel_equivalent"
        frame["id"] = "MathJax-Element-21-Frame"
        summary.script.string = "<math><mi>y</mi></math>"
    else:
        summary.mi.string = "y"
    assert browser_owner(summary, "ams") != "panel_equivalent"


def test_gallery_supplies_original_figure_but_not_an_empty_table():
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.schema import RenderOptions
    from paper_fetch.targeted_assets import context_from_envelope, fetch_selected_assets
    from paper_fetch.workflow.rendering import build_fetch_envelope
    from tests.support.browser_assets import browser_payload

    placeholder = '<img class="lazy-load" src="/skin/styles/img/Blank.svg">'
    text = (
        "The observed water flux was larger in the western sites than in the eastern sites. "
        * 9
    )
    page = f"""<html><body><article id="articleBody"><section><h2>Results</h2><p>{text}</p>
      <div class="figure" id="fig1"><figure><figcaption>Fig. 1.</figcaption>
        <div class="image-wrapper">{placeholder}</div></figure></div>
      <div class="tableWrap" id="tblA1">
        <div class="tableWrapLabel">Table A1.</div>
        <div class="tableWrapCaption"><p>Observation ranges.</p></div>
        <div class="image-wrapper">{placeholder}</div>
      </div></section></article>
      <div class="content-figures-figure" id="fig1-thumb"><figure>
        <figcaption>Fig. 1.</figcaption>{placeholder}
        <a href="/view/full-stations.jpg" class="gallery-link">Full</a>
      </figure></div><div class="gallery-overlay">
      <div class="full-slider-splide"><div class="figure"><div class="actions">
        <a href="/view/full-stations.jpg" class="ico-image-file">View</a>
      </div></div></div><div class="thumb-slider-splide">
        <div class="splide__slide"><img src="/view/inline-stations.jpg"></div>
      </div></div></body></html>"""
    client = AmsClient(None, {})
    metadata = {"doi": AMS_DOI, "title": "Water flux"}
    raw = browser_payload(client, page, AMS_LANDING_URL, metadata)
    article = article_from_payload(client.to_article_model(metadata, raw).to_dict())
    envelope = build_fetch_envelope(
        article,
        modes={"article", "markdown"},
        render=RenderOptions(asset_profile="none"),
    )
    assert "Blank.svg" not in envelope.markdown
    assert "Observation ranges." in envelope.markdown
    assert envelope.markdown.count("Table body unavailable.") == 1
    ctx = context_from_envelope(envelope)
    figure, table = ctx.assets
    assert figure["full_size_url"].endswith("/view/full-stations.jpg")
    assert figure["preview_url"].endswith("/view/inline-stations.jpg")
    assert table["table_body_status"] == "missing" and not table.get("url")
    result = fetch_selected_assets(
        ctx,
        asset_ids=[table["asset_id"]],
        before_network=lambda: pytest.fail(
            "An empty source does not have a network target"
        ),
    )
    assert result["results"][0]["reason"] == "table_body_missing"


def test_ams_figure_panels_share_caption_but_never_share_a_download(tmp_path):
    """Constructed from a two-wrapper AMS figure and its separate gallery."""
    import json
    from copy import deepcopy
    from urllib.parse import urljoin

    from paper_fetch.models.codec import article_from_payload
    from tests.support.browser_assets import browser_payload
    from tests.support.replay import freeze_reading_artifacts
    from tests.support.verification.source_audit import audit_source

    def wrapper(panel):
        return f"""<div class="image-wrapper">
        <img alt="Fig. 10." src="/skin/site/img/Blank.svg" data-image-src="/view/inline-{panel}.jpg">
        <pf-box class="figure-popover"><img src="/skin/site/img/Blank.svg" data-image-src="/view/full-{panel}.jpg"></pf-box>
        </div>"""

    def thumbnail(panel):
        return f"""<div class="image-wrapper"><a class="figure-link">
        <img class="lazy-load" data-image-src="/view/inline-{panel}.jpg"></a></div>"""

    download = '<li class="download-figure"><a href="/view/a.tif" download="a.tif">Download Figure</a></li>'
    text = "We measured the cloud cover on repeated passes through each region. " * 12
    html = f"""<div class="container-fulltext-display"><div id="articleBody">
       <div class="section"><h2>Results</h2><p>{text}<a href="#fig10">Fig. 10</a></p>
       <div id="fig10" class="figure"><figure><div class="figure-body">
       <div class="figure-image-wrapper">{wrapper("a")}{wrapper("b")}</div>
       <div class="figure-text-wrapper"><figcaption>Fig. 10.</figcaption>
       <p>Cloud cover in the two regions.</p><ul>{download}{download}</ul></div>
       </div></figure></div>
       <div id="fig11" class="figure"><figure><img src="/view/other.jpg">
       <figcaption>Fig. 11.</figcaption></figure></div>
       </div></div></div>
       <div id="fig10-thumb" class="content-figures-figure"><figure>
       {thumbnail("a")}{thumbnail("b")}
       <a class="gallery-link" href="/view/full-b.jpg">View in gallery</a>
       <figcaption>Fig. 10.</figcaption></figure></div>"""
    metadata = {"doi": AMS_DOI, "title": AMS_TITLE}
    client = AmsClient(None, {})
    raw = browser_payload(client, html, AMS_LANDING_URL, metadata)
    article = article_from_payload(client.to_article_model(metadata, raw).to_dict())
    objects = list(article.object_registry.objects.values())
    parent, other = [o for o in objects if o.kind == "figure"]
    panels = [o for o in objects if o.kind == "figure_panel"]
    assert len(panels) == 2 and parent.reference_targets == ("fig10",)
    assert other.reference_targets == ("fig11",)
    for panel, name in zip(panels, ("a", "b"), strict=True):
        assert (
            panel.parent_object_id == parent.object_id and panel.parent_role == "panel"
        )
        assert not panel.rich_caption
        (selected,) = [r for r in panel.representations if r.selected]
        loc = selected.source_locator
        assert (
            loc["full_size_url"]
            == loc["url"]
            == urljoin(AMS_LANDING_URL, f"/view/full-{name}.jpg")
        )
        assert loc["preview_url"] == urljoin(
            AMS_LANDING_URL, f"/view/inline-{name}.jpg"
        )
        if name == "a":
            assert loc["download_url"] == urljoin(AMS_LANDING_URL, "/view/a.tif")
        else:
            assert "download_url" not in loc
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "all", root=tmp_path, operation="index"
    )
    assert not checks.issues and not checks.publication.issues
    md = files["body.md"]
    assert md.count(b"Cloud cover in the two regions.") == 1
    records = {r["object_id"]: r for r in json.loads(files["objects.json"])["objects"]}
    for panel, name in zip(panels, ("a", "b"), strict=True):
        (event,) = records[panel.object_id]["occurrences"]
        expected = f"![Figure 10]({urljoin(AMS_LANDING_URL, f'/view/full-{name}.jpg')})".encode()
        assert md[event["start_byte"] : event["end_byte"]] == expected
        assert md.count(expected) == 1
    assert md.index(b"full-a.jpg") < md.index(b"full-b.jpg") < md.index(b"Cloud cover")
    assert not audit_source(raw.content, article)["checks"]["issues"]
    second = panels[1].object_id
    for changed in ("missing", "foreign", "duplicate", "label", "url", "selection"):
        copy = deepcopy(article)
        inventory = copy.object_registry.objects
        if changed == "missing":
            del inventory[second]
        elif changed == "foreign":
            inventory[second].parent_object_id = other.object_id
        elif changed == "duplicate":
            inventory[second].representations = inventory[
                panels[0].object_id
            ].representations
        elif changed == "label":
            inventory[parent.object_id].label = other.label
        else:
            selected = next(r for r in inventory[second].representations if r.selected)
            if changed == "url":
                selected.source_locator["url"] = urljoin(
                    AMS_LANDING_URL, "/view/other.jpg"
                )
            else:
                selected.selected = False
        assert any(
            issue["code"] == "source_unclaimed"
            for issue in audit_source(raw.content, copy)["checks"]["issues"]
        )

    # The first lazy panel and its popover can both lose their media attributes.
    blank = 'class="lazy-load"'
    missing = html.replace('data-image-src="/view/inline-a.jpg"', blank, 1).replace(
        'data-image-src="/view/full-a.jpg"', blank, 1
    )
    slides = """<div class="gallery-overlay"><div class="full-slider-splide">
      <div class="figure"><b>Fig. 10.</b><div class="actions">
       <a class="ico-image-file" href="/view/full-a.jpg"></a></div></div>
      <div class="figure"><b>Fig. 10.</b><div class="actions">
       <a class="ico-image-file" href="/view/full-b.jpg"></a></div></div></div>
      <div class="thumb-slider-splide">
       <div class="splide__slide"><img src="/view/inline-a.jpg"></div>
       <div class="splide__slide"><img src="/view/inline-b.jpg"></div>
      </div></div>"""
    for source, recovered in (
        (missing + slides, True),
        (missing.replace("fig10-thumb", "fig11-thumb") + slides, False),
        (missing + slides.replace("<b>Fig. 10.</b>", "<b>Fig. 11.</b>", 1), False),
    ):
        variant = browser_payload(client, source, AMS_LANDING_URL, metadata)
        result = client.to_article_model(metadata, variant)
        output = result.to_ai_markdown(asset_profile="all", max_tokens="full_text")
        assert "Blank.svg" not in output
        assert output.count("full-b.jpg") == 1
        assert output.count("full-a.jpg") == int(recovered)


@pytest.mark.parametrize(
    "source, expected, wrong",
    [
        ("<mo>≃</mo>", r"\simeq", r"\approx"),
        ("<mo>≳</mo>", r"\gtrsim", r"\lesssim"),
        ("<mo>≲</mo>", r"\lesssim", "<"),
        ("<mn>30</mn><mo>°</mo>", r"30{^\circ}", r"30\circ"),
        ("<mo>°</mo><mtext>lat</mtext>", r"{^\circ}\text{lat}", r"\text{lat}{^\circ}"),
        ("<msup><mn>30</mn><mo>°</mo></msup>", r"30^{\circ}", "30"),
    ],
)
def test_mathml_relationships_and_degree_positions(source, expected, wrong):
    from xml.etree import ElementTree as ET

    from tests.support.verification.formula_fidelity import _latex_symbols, _mathml

    tokens = tuple(_mathml(ET.fromstring(f"<math><mrow>{source}</mrow></math>")))
    assert tuple(_latex_symbols(expected)) == tokens
    assert tuple(_latex_symbols(wrong)) != tokens


@pytest.mark.parametrize("extension", ["tif", "tiff", "eps"])
def test_ams_original_requires_the_same_figure_and_panel(extension):
    from paper_fetch.extraction.html.assets.media import image_binding, image_tier

    base = "https://journals.ametsoc.org/view/journals/clim/37/24/"
    stem = "JCLI-D-23-0738.1-f1a"
    original = f"{base}{stem}.{extension}"
    asset = dict(
        kind="figure",
        dom_id="fig1",
        full_size_url=f"{base}full-{stem}.jpg",
        preview_url=f"{base}inline-{stem}.jpg",
        download_url=original,
        source_url=original,
    )
    assert image_binding(asset) == "verified"
    assert image_tier(asset, original, original) == "full_size"
    assert image_binding(dict(asset, dom_id="fig2")) == "rejected"
    assert image_binding(dict(asset, dom_id="fig1b")) == "rejected"
    assert image_binding(dict(asset, source_filename="other.tif")) == "rejected"
    for wrong in (
        original.replace("f1a", "f2a"),
        original.replace("f1a", "f1b"),
        original.replace("/24/", "/25/"),
        original.replace("journals.ametsoc.org", "other.example"),
    ):
        assert (
            image_binding(dict(asset, download_url=wrong, source_url=wrong))
            == "rejected"
        )
        assert image_tier(asset, wrong, wrong) != "full_size"

from __future__ import annotations

import tempfile
import unittest
from functools import cache
from unittest import mock

import pytest

from paper_fetch.providers import (
    _ams_assets,
    _ams_authors,
    browser_runtime,
    browser_workflow,
)
from paper_fetch.providers.ams import AmsClient
from paper_fetch.providers.atypon_browser_workflow.asset_scopes import (
    extract_browser_workflow_asset_html_scopes,
)
from paper_fetch.providers.atypon_browser_workflow.markdown import (
    extract_atypon_browser_workflow_markdown,
)
from paper_fetch.quality.assets import build_asset_quality_summary
from paper_fetch.tracing import trace_event
from tests.golden_criteria import golden_criteria_asset, golden_criteria_sample_for_doi
from tests.support._atypon_browser_workflow_provider_support import (
    AtyponBrowserWorkflowProviderTestCase,
    _payload_events,
    _typed_raw_payload,
    fulltext_pdf_bytes,
)
from tests.support._browser_workflow_deps import install_browser_workflow_deps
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


def _fixture_metadata(doi: str) -> dict[str, object]:
    sample = golden_criteria_sample_for_doi(doi)
    return {
        "doi": doi,
        "title": sample.get("title"),
        "landing_page_url": sample.get("landing_url") or sample.get("source_url"),
    }


def _fixture_source_url(doi: str) -> str:
    sample = golden_criteria_sample_for_doi(doi)
    return str(sample.get("source_url") or sample.get("landing_url") or "")


def _fixture_html(doi: str) -> str:
    return golden_criteria_asset(doi, "original.html").read_text(
        encoding="utf-8",
        errors="ignore",
    )


@cache
def _extract_fixture_markdown(doi: str) -> tuple[str, dict[str, object]]:
    return extract_atypon_browser_workflow_markdown(
        _fixture_html(doi),
        _fixture_source_url(doi),
        "ams",
        metadata=_fixture_metadata(doi),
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
                return_value=browser_runtime.BrowserFetchedHtml(
                    source_url=AMS_LANDING_URL,
                    final_url=AMS_LANDING_URL,
                    html=html,
                    response_status=200,
                    response_headers={"content-type": "text/html"},
                    title=AMS_TITLE,
                    summary="AMS article body",
                    browser_context_seed={
                        "browser_final_url": AMS_LANDING_URL,
                        "paper_fetch_html_fetcher": "scrapling",
                    },
                )
            )
            install_browser_workflow_deps(
                client,
                load_runtime_config=mocked_load_runtime,
                ensure_runtime_ready=mocked_ensure_runtime,
                fetch_html_with_browser=mocked_browser_html,
                extract_atypon_browser_workflow_markdown=mock.Mock(
                    return_value=(
                        f"# {AMS_TITLE}\n\n## Results\n\n" + ("Body text " * 120),
                        {"title": AMS_TITLE},
                    )
                ),
            )

            raw_payload = client.fetch_raw_fulltext(AMS_DOI, self._metadata())
            article = client.to_article_model(self._metadata(), raw_payload)

        self.assertEqual(raw_payload.content.route_kind, "html")
        self.assertEqual(raw_payload.content.fetcher, "scrapling")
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
            install_browser_workflow_deps(
                client,
                load_runtime_config=mock.Mock(return_value=runtime),
                ensure_runtime_ready=mock.Mock(),
                fetch_html_with_browser=mock.Mock(
                    side_effect=browser_runtime.BrowserRuntimeFailure(
                        "cloudflare_challenge",
                        "AWS WAF verification page remained active.",
                        browser_context_seed=seed,
                    )
                ),
                fetch_seeded_browser_pdf_payload=mocked_pdf,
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
            trace_facts(_payload_events(raw_payload)),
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
        browser_html = browser_runtime.BrowserFetchedHtml(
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
            install_browser_workflow_deps(
                client,
                load_runtime_config=mock.Mock(return_value=runtime),
                ensure_runtime_ready=mock.Mock(),
                fetch_html_with_browser=mock.Mock(return_value=browser_html),
                extract_atypon_browser_workflow_markdown=mock.Mock(
                    side_effect=browser_workflow.HtmlExtractionFailure(
                        "abstract_only", "Abstract only."
                    )
                ),
                fetch_seeded_browser_pdf_payload=mocked_pdf,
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

        assets = _ams_assets.scoped_asset_extractor(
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

        assets = _ams_assets.scoped_asset_extractor(
            html,
            "https://journals.ametsoc.org/view/journals/hydr/20/1/jhm-d-18-0159_1.xml",
            asset_profile="body",
        )
        figure_assets = [asset for asset in assets if asset.get("kind") == "figure"]
        formula_assets = [asset for asset in assets if asset.get("kind") == "formula"]

        self.assertEqual(len(figure_assets), 1)
        self.assertEqual(len(formula_assets), 1)
        self.assertEqual(formula_assets[0]["heading"], "e1")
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

        assets = _ams_assets.scoped_asset_extractor(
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

        body_html, supplementary_html = extract_browser_workflow_asset_html_scopes(
            html,
            AMS_LANDING_URL,
            "ams",
        )
        assets = _ams_assets.scoped_asset_extractor(
            body_html,
            AMS_LANDING_URL,
            asset_profile="body",
            supplementary_html_text=supplementary_html,
        )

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

        assets = _ams_assets.scoped_asset_extractor(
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
        from paper_fetch.models import Section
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
            body_sections=[Section(**x) for x in payload["body_sections"]],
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
            payload["abstract_sections"][0]["text"], "Measured atmospheric transport."
        )
        self.assertEqual(
            [(s["kind"], s["text"]) for s in payload["body_sections"]],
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
        assets = _ams_assets.scoped_asset_extractor(
            html, AMS_LANDING_URL, asset_profile="body"
        )
        self.assertEqual(
            [(a["kind"], a["dom_id"]) for a in assets],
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


if __name__ == "__main__":
    unittest.main()


def test_ams_fig_b2_popover_is_a_rendition_of_the_download_only():
    # Minimal variant from the two archived figB2 descriptors.
    filename = "KV-AMS-MWRV230032A004.tif"
    html = f"""<figure id="figB2"><div class="image-wrapper">
      <img src="inline-{filename}" alt="Fig. B2.">
      <pf-box class="figure-popover"><img data-image-src="/view{filename}"></pf-box></div>
      <div class="figure-text-wrapper"><figcaption>Fig. B2.</figcaption><p>Panel observations.</p>
      <li class="download-figure"><a href="{filename}" download="{filename}">Download</a></li></div>
      <a href="other.jpg"><img src="other.jpg" alt="Panel B"></a></figure>"""
    assets = _ams_assets.scoped_asset_extractor(
        html, AMS_LANDING_URL, asset_profile="body"
    )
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
        assets = _ams_assets.scoped_asset_extractor(
            html, AMS_LANDING_URL, asset_profile="body"
        )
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
    from paper_fetch.delivery.receipts import _image_body_positions
    from paper_fetch.models.render import rewrite_markdown_asset_blocks
    from paper_fetch.targeted_assets import image_index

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
    markdown, _ = extract_atypon_browser_workflow_markdown(
        html, AMS_LANDING_URL, "ams", metadata={"title": AMS_TITLE, "doi": AMS_DOI}
    )
    body, _ = extract_browser_workflow_asset_html_scopes(html, AMS_LANDING_URL, "ams")
    assets = image_index(
        _ams_assets.scoped_asset_extractor(body, AMS_LANDING_URL, asset_profile="body"),
        article_identity=AMS_DOI,
    )
    assert [a["kind"] for a in assets if a["kind"] != "formula"] == ["figure", "table"]
    formulas = [a for a in assets if a["kind"] == "formula"]
    assert len(formulas) == len({a["asset_id"] for a in formulas}) == 5
    assert [url.split("/")[-1] for url in formulas[3]["formula_urls"]] == [
        "big.gif",
        "small.gif",
    ]
    for i, asset in enumerate(formulas):
        asset["path"] = f"local-{i}.gif"
    (local,) = rewrite_markdown_asset_blocks([markdown], formulas)
    assert "First ![Formula](local-1.gif) then ![Formula](local-2.gif) end." in local
    assert "Table note ![Formula](local-4.gif) here." in local
    for text in (markdown, local):
        rows = _image_body_positions(formulas, text, body=tmp_path / "body.md")
        assert all(len(row["body_positions"]) == 1 for row in rows)
        assert text.count("![Formula]") == 5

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
            capture_asset_context(
                article, raw.content, provider="ams", client=client, context=context
            )
            ArtifactStore.from_download_dir(tmp_path).audit_article_assets(
                article, asset_profile="body"
            )
            restored = article_from_payload(article.to_dict())
            output = restored.to_ai_markdown(
                asset_profile="body", max_tokens="full_text"
            )
            assert output.count("![Formula]") == 5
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

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from unittest import mock

from paper_fetch.providers import science as science_provider
from paper_fetch.providers.browser_runtime import types as browser_types
from paper_fetch.tracing import trace_event
from tests.golden_criteria import golden_criteria_scenario_asset
from tests.support._atypon_browser_workflow_provider_support import (
    SCIENCE_SAMPLE,
    AtyponBrowserWorkflowProviderTestCase,
    _typed_raw_payload,
)
from tests.support._browser_workflow_deps import install_browser_workflow_deps
from tests.support.trace import trace_facts


class AtyponBrowserWorkflowProviderHtmlTests(AtyponBrowserWorkflowProviderTestCase):
    def test_science_provider_prefers_html_route(self) -> None:
        client = science_provider.ScienceClient(transport=None, env={})
        with tempfile.TemporaryDirectory() as tmpdir:
            runtime = self._runtime_config(tmpdir, "science", SCIENCE_SAMPLE.doi)
            mocked_pdf = mock.Mock()
            self.enterContext(
                mock.patch(
                    "paper_fetch.providers.browser_workflow.html_extraction.extract_atypon_browser_workflow_markdown",
                    mock.Mock(
                        return_value=(
                            f"# {SCIENCE_SAMPLE.title}\n\n## Discussion\n\n"
                            + ("Body text " * 120),
                            {"title": SCIENCE_SAMPLE.title},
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
                        source_url=SCIENCE_SAMPLE.landing_url,
                        final_url=SCIENCE_SAMPLE.landing_url,
                        html="<html></html>",
                        response_status=200,
                        response_headers={"content-type": "text/html"},
                        title=SCIENCE_SAMPLE.title,
                        summary="Example summary",
                        browser_context_seed={},
                    )
                ),
                fetch_pdf_with_browser=mocked_pdf,
            )
            raw_payload = client.fetch_raw_fulltext(
                SCIENCE_SAMPLE.doi,
                {"doi": SCIENCE_SAMPLE.doi, "title": SCIENCE_SAMPLE.title},
            )
            article = client.to_article_model(
                {"doi": SCIENCE_SAMPLE.doi, "title": SCIENCE_SAMPLE.title},
                raw_payload,
            )

        mocked_pdf.assert_not_called()
        self.assertEqual(raw_payload.content.route_kind, "html")
        self.assertEqual(article.source, "science")
        self.assertIn(
            trace_facts(trace_event("fulltext", "science_html", "ok")),
            trace_facts(article.trace),
        )

    def test_science_provider_rewrites_inline_figure_links_to_downloaded_local_assets(
        self,
    ) -> None:
        client = science_provider.ScienceClient(transport=None, env={})
        with tempfile.TemporaryDirectory() as tmpdir:
            asset_path = Path(tmpdir) / "science-figure-1.png"
            asset_path.write_bytes(b"science-figure")
            from tests.support.browser_assets import asset_fragment_page
            from tests.support.silverchair import build_html_payload

            raw_payload = build_html_payload(
                client,
                asset_fragment_page(
                    "science",
                    '<article><h2>Results</h2><figure id="f1">'
                    '<img src="https://www.science.org/images/figure-1.jpg">'
                    '<figcaption><span class="label">Figure 1</span> Caption body for the science figure.</figcaption></figure></article>',
                ),
                SCIENCE_SAMPLE.landing_url,
                {"doi": SCIENCE_SAMPLE.doi, "title": SCIENCE_SAMPLE.title},
            )

            article = client.to_article_model(
                {"doi": SCIENCE_SAMPLE.doi, "title": SCIENCE_SAMPLE.title},
                raw_payload,
                downloaded_assets=[
                    {
                        **raw_payload.content.extracted_assets[0],
                        "path": str(asset_path),
                        "source_url": "https://www.science.org/images/figure-1.jpg",
                        "section": "body",
                    }
                ],
            )

        body_markdown = article.to_ai_markdown(asset_profile="none")
        self.assertIn(f"![Figure 1]({asset_path})", body_markdown)
        self.assertNotIn(
            "![Figure 1](https://www.science.org/images/figure-1.jpg)", body_markdown
        )

        markdown = article.to_ai_markdown(asset_profile="body")
        self.assertIn(f"![Figure 1]({asset_path})", markdown)
        self.assertNotIn(
            "![Figure 1](https://www.science.org/images/figure-1.jpg)", markdown
        )
        self.assertEqual(article.assets[0].path, str(asset_path))

    def test_science_lead_body_requires_a_source_paragraph_beyond_the_abstract(
        self,
    ) -> None:
        scenario = json.loads(
            golden_criteria_scenario_asset(
                "provider_dom_abstract_fallback", "payload.json"
            ).read_text(encoding="utf-8")
        )
        client = science_provider.ScienceClient(transport=None, env={})
        metadata = {
            "doi": scenario["doi"],
            "title": scenario["title"],
            "abstract": scenario["metadata_abstract"],
        }
        abstract = scenario["extraction"]["abstract_text"]
        lead = scenario["metadata_abstract"].removeprefix(abstract).strip()
        for present in (False, True):
            with self.subTest(source_paragraph=present):
                text = "Measurements from three sites agreed on all survey dates. " * 12
                paragraph = f"<p>{lead}</p>" if present else ""
                html = f"""<article><h1>{scenario["title"]}</h1><div data-core-wrapper="content">
                <div id="abstracts"><section id="abstract" role="doc-abstract"><h2>Abstract</h2>
                <p>{abstract}</p></section></div>
                <section id="bodymatter" property="articleBody"><div class="core-container">
                {paragraph}<section id="s1"><h2>Results</h2><p>{text}</p></section>
                </div></section></div></article>"""
                _, _, raw_payload = self._build_browser_html_raw_payload(
                    client,
                    html=html,
                    landing_url=scenario["source_url"],
                    extraction_metadata=metadata,
                )
                article = client.to_article_model(metadata, raw_payload)
                self.assertEqual(article.metadata.abstract, abstract)
                body = [s for s in article.sections if s.kind == "body"]
                self.assertEqual(
                    [s.heading for s in body],
                    ["Main Text", "Results"] if present else ["Results"],
                )
                if present:
                    self.assertEqual(body[0].text, lead)
                self.assertEqual(article.to_ai_markdown().count(lead), int(present))

    def test_science_provider_falls_back_to_dom_authors_when_datalayer_is_missing(
        self,
    ) -> None:
        client = science_provider.ScienceClient(transport=None, env={})
        doi = "10.1126/science.test-dom-authors"
        title = "Science DOM Author Fallback"
        landing_url = f"https://www.science.org/doi/full/{doi}"
        html = """
        <html>
          <body>
            <main class="article__fulltext">
              <article class="article-view">
                <h1>Science DOM Author Fallback</h1>
                <div class="contributors">
                  <div property="author">
                    <span property="givenName">Jamie</span>
                    <span property="familyName">Farrell</span>
                    <a href="https://orcid.org/0000-0000-0000-0001">https://orcid.org/0000-0000-0000-0001</a>
                  </div>
                  <div property="author"><span property="name">Taylor Example</span></div>
                  <div property="author">Jordan Example <a href="https://orcid.org/0000-0000-0000-0002">ORCID</a></div>
                  <div property="author">+12 authors</div>
                  <div property="author">Authors Info &amp; Affiliations</div>
                </div>
                <div id="abstracts">
                  <div class="core-container">
                    <section id="abstract" role="doc-abstract">
                      <h2>Abstract</h2>
                      <div role="paragraph">This abstract is long enough to remain stable in the final Science article model.</div>
                    </section>
                  </div>
                </div>
                <section class="article__body" data-extent="bodymatter" property="articleBody">
                  <h2>Results</h2>
                  <p>This body paragraph is long enough to satisfy availability checks and verify DOM author fallback.</p>
                  <p>This second body paragraph keeps the sample deterministic and clearly separated from the abstract.</p>
                </section>
              </article>
            </main>
          </body>
        </html>
        """
        markdown_text, extraction = client.extract_markdown(
            html,
            landing_url,
            metadata={"doi": doi, "title": title},
        )
        raw_payload = _typed_raw_payload(
            provider="science",
            source_url=landing_url,
            content_type="text/html",
            body=html.encode("utf-8"),
            route="html",
            markdown_text=markdown_text,
            events=[trace_event("fulltext", "science_html", "ok")],
            extraction=extraction,
        )

        article = client.to_article_model(
            {"doi": doi, "title": title},
            raw_payload,
        )

        self.assertEqual(
            article.metadata.authors,
            ["Jamie Farrell", "Taylor Example", "Jordan Example"],
        )

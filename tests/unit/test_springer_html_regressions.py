from __future__ import annotations

import unittest
from dataclasses import replace
from pathlib import Path

from bs4 import BeautifulSoup

from paper_fetch.http import HttpTransport
from paper_fetch.markdown.citations import normalize_inline_citation_markdown
from paper_fetch.models import Section
from paper_fetch.providers import (
    _springer_assets,
    _springer_dom,
    _springer_markdown,
    html_springer_nature,
)
from paper_fetch.providers import springer as springer_provider
from paper_fetch.providers._asset_retry import merge_asset_retry_results
from paper_fetch.providers._html_references import extract_numbered_references_from_html
from paper_fetch.providers._html_section_markdown import render_clean_text_from_html
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.quality.html_availability import assess_html_fulltext_availability
from paper_fetch.tracing import trace_event
from paper_fetch.utils import normalize_text


class SpringerHtmlRegressionTests(unittest.TestCase):
    def test_recommendation_card_alone_does_not_establish_article_ownership(self):
        html = """<main><article class="c-article-recommendations-card">
        <div class="c-article-body"><p>A recommended paper.</p></div></article></main>"""
        payload = _springer_markdown.extract_html_payload(
            html, "https://www.nature.com/articles/example"
        )
        self.assertEqual(payload["confirmed_body_sections"], [])
        self.assertEqual(payload["markdown_text"], "")

    def test_bibliography_inside_research_section_keeps_its_heading(self):
        html = """<article><div class="c-article-body">
        <section aria-labelledby="survey"><h2 id="survey">Survey results</h2>
        <ol class="c-article-references"><li class="c-article-references__item" data-counter="1.">
        <p class="c-article-references__text" id="ref-CR1">Earlier work.</p></li></ol>
        <p>Transect measurements.</p></section></div></article>"""
        payload = _springer_markdown.extract_html_payload(
            html, "https://www.nature.com/articles/example"
        )
        self.assertEqual([r["raw"] for r in payload["references"]], ["Earlier work."])
        self.assertEqual(
            [
                (s.heading, s.text.strip(), s.source_selector)
                for s in payload["body_sections"]
            ],
            [("Survey results", "Transect measurements.", "#survey")],
        )

    def test_keywords_preserve_visible_order_and_merge_existing_metadata(self):
        html = """<head><meta name="citation_keywords" content="Second"></head>
        <article id="main"><div id="article-info-content"><ul class="c-article-subject-list">
        <li class="c-article-subject-list__subject"><a data-track-action="view keyword">First</a></li>
        <li class="c-article-subject-list__subject"><a data-track-action="view keyword">Second</a></li>
        <li class="c-article-subject-list__subject"><a data-track-action="view subject">Other subject</a></li>
        </ul></div></article>"""
        parsed = _springer_dom.parse_html_metadata(
            html, "https://link.springer.com/article/example"
        )
        self.assertEqual(parsed["keywords"], ["First", "Second"])
        merged = _springer_dom.merge_html_metadata({"keywords": ["External"]}, parsed)
        self.assertEqual(merged["keywords"], ["External", "First", "Second"])

    def test_supplement_download_suffix_requires_its_own_trailing_icon(self):
        soup = BeautifulSoup(
            """<div data-test="supplementary-info"><h3 class="c-article-supplementary__title">
            <a data-test="supp-info-link" href="measurements.pdf"><i>Dataset (A)</i> (download PDF <svg aria-hidden="true"><use xlink:href="#icon-eds-i-download-medium"></use></svg>)</a>
            <a data-test="supp-info-link" href="protocol.pdf">How to (download PDF)</a>
            </h3></div>""",
            "lxml",
        )
        html_springer_nature.strip_supplement_download_controls(soup)
        dataset, protocol = soup.find_all("a")
        self.assertEqual(dataset.get_text(), "Dataset (A)")
        self.assertEqual(dataset.i.string, "Dataset (A)")
        self.assertEqual(dataset["href"], "measurements.pdf")
        self.assertEqual(protocol.get_text(), "How to (download PDF)")

    def test_springer_internal_site_family_profiles_cover_three_public_families(
        self,
    ) -> None:
        cases = {
            "https://www.nature.com/articles/s41586-020-1941-5": "nature",
            "https://link.springer.com/article/10.1007/s10584-011-0143-4": "springerlink",
            "https://bmcmedicine.biomedcentral.com/articles/10.1186/s12916-024-00001-1": "bmc",
        }
        for url, expected in cases.items():
            with self.subTest(url=url):
                profile = springer_provider.springer_site_family_profile(url)
                self.assertEqual(profile.name, expected)

    def test_springer_ai_alt_disclaimer_cleanup_uses_id_contract_not_full_text(
        self,
    ) -> None:
        soup = BeautifulSoup(
            """
            <article>
              <figure>
                <img src="fig1.png" aria-describedby="caption ai-alt-disclaimer-1">
                <p id="ai-alt-disclaimer-1">Updated provider disclaimer text.</p>
              </figure>
              <figure>
                <p>The alternative text for this image may have been generated using AI.</p>
              </figure>
            </article>
            """,
            "html.parser",
        )

        _springer_dom._remove_springer_ai_alt_disclaimers(soup)

        self.assertIsNone(soup.find(id="ai-alt-disclaimer-1"))
        self.assertEqual(soup.find("img").get("aria-describedby"), "caption")
        self.assertIn("alternative text for this image", soup.get_text(" ", strip=True))

    def test_springer_expandable_box_survives_shared_html_cleanup(self) -> None:
        html = r"""
        <html>
          <body>
            <article>
              <h1>Expandable Box Example</h1>
              <div class="c-article-body">
                <div class="main-content">
                  <section data-title="Results">
                    <h2 class="c-article-section__title">Results</h2>
                    <p>Visible body text.</p>
                    <div class="c-article-box" data-expandable-box-container="true">
                      <div
                        class="c-article-box__container"
                        data-expandable-box="true"
                        aria-hidden="true"
                        id="box-Sec4"
                      >
                        <h3>Box 1 | Model</h3>
                        <p>Preserved box prose.</p>
                        <div class="c-article-equation">
                          <div class="c-article-equation__content">
                            <span class="mathjax-tex">$$x = y + 1$$</span>
                          </div>
                        </div>
                      </div>
                    </div>
                    <div class="c-article-metrics-bar__wrapper"><ul class="c-article-metrics-bar" aria-hidden="true"><li data-test="access-count"><p class="c-article-metrics-bar__count">Hidden interface text.</p></li></ul></div>
                  </section>
                </div>
              </div>
            </article>
          </body>
        </html>
        """
        urls = (
            "https://www.nature.com/articles/s41477-026-02304-w",
            "https://link.springer.com/article/10.1007/example",
            "https://bmcmedicine.biomedcentral.com/articles/10.1186/example",
        )

        for url in urls:
            with self.subTest(url=url):
                payload = _springer_markdown.extract_html_payload(
                    html,
                    url,
                    title="Expandable Box Example",
                )
                markdown = payload["markdown_text"]

                self.assertIn("Box 1 | Model", markdown)
                self.assertIn("Preserved box prose.", markdown)
                self.assertIn("$$\nx = y + 1\n$$", markdown)
                self.assertNotIn("Hidden interface text.", markdown)
                self.assertIn("Preserved box prose.", payload["cleaned_html"])
                self.assertNotIn("Hidden interface text.", payload["cleaned_html"])

    def test_former_article_fallback_keeps_research_next_to_publisher_components(self):
        html = """<article><section><h3>Open Access</h3>
        <p data-measurement="article-metrics">Measured access increased.</p>
        <h3>Permissions</h3><div class="c-article-metrics-bar__wrapper">
        <ul class="c-article-metrics-bar"><li data-test="access-count">
        <p class="c-article-metrics-bar__count">Toolbar count.</p>
        <p>Independent permissions measurement.</p></li></ul></div></section>
        <section><div id="rightslink-section"><h2 id="rightslink">Rights and permissions</h2>
        <div id="rightslink-content"><p>License boilerplate <a rel="license" href="https://creativecommons.org/licenses/by/4.0/">CC BY</a>.</p>
        <p>Research on licensing outcomes.</p></div></div></section></article>"""
        payload = _springer_markdown.extract_html_payload(
            html, "https://www.nature.com/articles/example"
        )
        markdown = payload["markdown_text"]
        for fragment in (
            "### Open Access",
            "Measured access increased.",
            "### Permissions",
            "Independent permissions measurement.",
            "Research on licensing outcomes.",
        ):
            self.assertEqual(markdown.count(fragment), 1)
        self.assertNotIn("License boilerplate", markdown)
        self.assertNotIn("Toolbar count", markdown)

    def test_extract_numbered_references_from_springer_html_preserves_labels(
        self,
    ) -> None:
        html = """
        <section aria-labelledby="Bib1" data-title="References">
          <div class="c-article-section__content">
            <div data-container-section="references">
              <ol class="c-article-references">
                <li class="c-article-references__item" data-counter="1.">
                  <p class="c-article-references__text" id="ref-CR1">First numbered reference.</p>
                </li>
                <li class="c-article-references__item" data-counter="2.">
                  <p class="c-article-references__text" id="ref-CR2">Second numbered reference.</p>
                </li>
              </ol>
            </div>
          </div>
        </section>
        """

        references = extract_numbered_references_from_html(html)

        self.assertEqual(
            references,
            [
                {
                    "label": "1.",
                    "raw": "First numbered reference.",
                    "doi": None,
                    "year": None,
                },
                {
                    "label": "2.",
                    "raw": "Second numbered reference.",
                    "doi": None,
                    "year": None,
                },
            ],
        )

    def test_springer_payload_keeps_multi_reference_superscripts_when_titles_contain_related(
        self,
    ) -> None:
        html = """
        <html>
          <body>
            <article>
              <h1>Example Article</h1>
              <div class="c-article-body">
                <div class="main-content">
                  <section data-title="Main">
                    <div class="c-article-section__content">
                      <p>
                        Bootstrap resampling<sup><a data-test="citation-ref" href="#ref-CR55" title="First citation">55</a>,<a data-test="citation-ref" href="#ref-CR56" title="Interdecadal modulation of ENSO-related spring rainfall over South China">56</a>,<a data-test="citation-ref" href="#ref-CR57" title="Droughts related to quasi-global oscillations">57</a></sup> was employed.
                      </p>
                    </div>
                  </section>
                </div>
              </div>
            </article>
          </body>
        </html>
        """

        payload = _springer_markdown.extract_html_payload(
            html,
            "https://www.nature.com/articles/example-article",
        )

        self.assertIn(
            "Bootstrap resampling<sup>[55](https://www.nature.com/articles/example-article#ref-CR55),[56](https://www.nature.com/articles/example-article#ref-CR56),[57](https://www.nature.com/articles/example-article#ref-CR57)</sup> was employed.",
            payload["markdown_text"],
        )

    def test_section_aware_html_preserves_units_year_ranges_and_numeric_citations(
        self,
    ) -> None:
        soup = BeautifulSoup(
            """
            <section>
              <p>Severe losses reached 2.2 PgC (10<sup>15</sup> g) in 2005 and 2010.</p>
              <p>Warm extremes during 1981–2020 were defined as the period above TX90 ref. <sup><a data-test="citation-ref" href="#ref-CR21">21</a></sup>.</p>
              <p>The dataset CRUNCEP<sup><a data-test="citation-ref" href="#ref-CR24">24</a></sup> spans 1981–2016 and 1981–2010 baselines.</p>
              <p>These effects covered &gt;10<sup>6</sup> km<sup>2</sup> and another 22,500 km<sup>2</sup>.</p>
            </section>
            """,
            "html.parser",
        )

        rendered = render_clean_text_from_html(soup.section)
        normalized = normalize_inline_citation_markdown(rendered)

        self.assertIn("10<sup>15</sup> g", normalized)
        self.assertIn("1981–2020", normalized)
        self.assertIn("1981–2010", normalized)
        self.assertIn("TX90 ref. <sup>[21](#ref-CR21)</sup>", normalized)
        self.assertIn("CRUNCEP<sup>[24](#ref-CR24)</sup>", normalized)
        self.assertIn("&gt;10<sup>6</sup> km<sup>2</sup>", normalized)
        self.assertIn("22,500 km<sup>2</sup>", normalized)

    def test_springer_asset_retry_policy_reuses_html_asset_identity_helper(
        self,
    ) -> None:
        merged = merge_asset_retry_results(
            [
                {
                    "kind": "figure",
                    "heading": "Figure 1",
                    "url": "https://media.springernature.com/full/example-figure-1.png",
                }
            ],
            [
                {
                    "kind": "figure",
                    "heading": "Figure 1",
                    "url": "https://media.springernature.com/full/example-figure-1.png",
                    "path": "/tmp/example-figure-1.png",
                }
            ],
            policy=springer_provider.SPRINGER_ASSET_RETRY_POLICY,
        )

        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["path"], "/tmp/example-figure-1.png")

    def test_springer_asset_retry_policy_reconciles_preview_and_full_formula_urls(
        self,
    ) -> None:
        preview_url = (
            "https://media.springernature.com/lw220/springer-static/image/"
            "art%3A10.1038%2Fnature16457/MediaObjects/"
            "41586_2016_BFnature16457_IEq1_HTML.gif"
        )
        full_url = preview_url.replace("/lw220/", "/full/")

        merged = merge_asset_retry_results(
            [
                {
                    "kind": "formula",
                    "heading": "Formula 1",
                    "original_url": preview_url,
                    "url": preview_url,
                }
            ],
            [
                {
                    "kind": "formula",
                    "heading": "Formula 1",
                    "original_url": full_url,
                    "url": full_url,
                    "path": "/tmp/nature16457-formula-1.png",
                    "download_tier": "full",
                }
            ],
            policy=springer_provider.SPRINGER_ASSET_RETRY_POLICY,
        )

        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["original_url"], full_url)
        self.assertEqual(merged[0]["url"], full_url)
        self.assertEqual(merged[0]["path"], "/tmp/nature16457-formula-1.png")
        self.assertEqual(merged[0]["download_tier"], "full")

    def _build_article_from_html(
        self,
        html_path: Path,
        source_url: str,
        *,
        doi: str,
        fake_downloaded_assets: bool = False,
        extracted_asset_profile: str = "body",
    ):
        html_text = html_path.read_text(encoding="utf-8", errors="ignore")
        base_metadata = {
            "doi": doi,
            "landing_page_url": source_url,
            "authors": [],
            "fulltext_links": [],
            "references": [],
        }
        html_metadata = _springer_dom.parse_html_metadata(html_text, source_url)
        merged_metadata = _springer_dom.merge_html_metadata(
            base_metadata, html_metadata
        )
        if not merged_metadata.get("doi"):
            merged_metadata["doi"] = doi
        extraction_payload = _springer_markdown.extract_html_payload(
            html_text,
            source_url,
            title=str(merged_metadata.get("title") or ""),
        )
        extracted_assets = (
            []
            if extracted_asset_profile == "none"
            else _springer_assets.extract_html_assets(
                html_text,
                source_url,
                asset_profile=extracted_asset_profile,
            )
        )
        abstract_sections = list(extraction_payload["abstract_sections"])
        diagnostics = assess_html_fulltext_availability(
            extraction_payload["markdown_text"],
            merged_metadata,
            provider="springer",
            html_text=html_text,
            title=str(merged_metadata.get("title") or ""),
            final_url=source_url,
            section_hints=extraction_payload["section_hints"],
        )
        raw_payload = RawFulltextPayload(
            provider="springer",
            content=replace(
                ProviderContent(
                    route_kind="html",
                    source_url=source_url,
                    content_type="text/html",
                    body=html_text.encode("utf-8"),
                    markdown_text=extraction_payload["markdown_text"],
                    extracted_assets=extracted_assets,
                    merged_metadata=merged_metadata,
                    diagnostics={
                        "availability_diagnostics": diagnostics.to_dict(),
                        "extraction": {
                            "abstract_text": normalize_text(
                                abstract_sections[0]["text"]
                            )
                            if abstract_sections
                            else None,
                            "abstract_sections": abstract_sections,
                            "section_hints": list(extraction_payload["section_hints"]),
                            "extracted_authors": list(
                                extraction_payload.get("extracted_authors") or []
                            ),
                            "references": list(
                                extraction_payload.get("references") or []
                            ),
                        },
                    },
                ),
                source_url=source_url,
                content_type="text/html",
                body=html_text.encode("utf-8"),
                merged_metadata=merged_metadata,
            ),
            trace=[trace_event("fulltext", "springer_html", "ok")],
        )
        downloaded_assets = (
            self._fake_downloaded_assets(extracted_assets)
            if fake_downloaded_assets
            else None
        )
        article = springer_provider.SpringerClient(
            HttpTransport(), {}
        ).to_article_model(
            merged_metadata,
            raw_payload,
            downloaded_assets=downloaded_assets,
        )
        return article, extraction_payload, diagnostics, extracted_assets

    def _fake_downloaded_assets(
        self, assets: list[dict[str, str]]
    ) -> list[dict[str, str]]:
        downloaded_assets: list[dict[str, str]] = []
        for index, asset in enumerate(assets, start=1):
            if normalize_text(asset.get("kind")).lower() != "figure":
                continue
            section = normalize_text(asset.get("section")).lower()
            if section in {"supplementary", "appendix"}:
                continue
            downloaded_asset = dict(asset)
            downloaded_asset["path"] = f"/tmp/fake-springer-figure-{index}.png"
            downloaded_assets.append(downloaded_asset)
        return downloaded_assets

    def test_extract_asset_html_scopes_limit_body_assets_to_main_content(self) -> None:
        source_url = "https://www.nature.com/articles/example"
        html_text = """
<html>
  <body>
    <article>
      <h1>Example Article</h1>
      <div class="c-article-body">
        <div class="main-content">
          <section data-title="Results">
            <figure>
              <img src="https://media.springernature.com/full/body-figure.png" alt="Body figure" />
              <figcaption>Figure 1. Body figure.</figcaption>
            </figure>
          </section>
        </div>
      </div>
      <section data-title="Supplementary information">
        <a href="https://static-content.springer.com/esm/supplement.pdf">Supplementary Information</a>
        <figure>
          <img src="https://media.springernature.com/full/supp-figure.png" alt="Supplementary figure" />
          <figcaption>Supplementary Fig. 1.</figcaption>
        </figure>
      </section>
    </article>
  </body>
</html>
"""

        body_html, supplementary_html = _springer_assets.extract_asset_html_scopes(
            html_text,
            source_url,
            title="Example Article",
        )
        body_assets = _springer_assets.extract_scoped_html_assets(
            body_html,
            source_url,
            asset_profile="body",
            supplementary_html_text=supplementary_html,
        )
        all_assets = _springer_assets.extract_scoped_html_assets(
            body_html,
            source_url,
            asset_profile="all",
            supplementary_html_text=supplementary_html,
        )

        self.assertEqual(
            [
                asset.get("url")
                for asset in body_assets
                if normalize_text(asset.get("kind")).lower() == "figure"
            ],
            ["https://media.springernature.com/full/body-figure.png"],
        )
        self.assertEqual(
            [asset.get("kind") for asset in all_assets],
            ["figure", "supplementary"],
        )

    def test_extract_asset_html_scopes_leave_empty_supplementary_scope_without_supplementary_sections(
        self,
    ) -> None:
        source_url = "https://www.nature.com/articles/no-supplementary"
        html_text = """
<html>
  <body>
    <article>
      <h1>Example Article</h1>
      <div class="c-article-body">
        <div class="main-content">
          <section data-title="Results">
            <p>Only body content.</p>
            <a href="https://example.test/body-only.pdf">Body PDF</a>
          </section>
        </div>
      </div>
      <section data-title="Rights and permissions">
        <a href="https://example.test/citation.ris">Download citation</a>
      </section>
    </article>
  </body>
</html>
"""

        body_html, supplementary_html = _springer_assets.extract_asset_html_scopes(
            html_text,
            source_url,
            title="Example Article",
        )
        source_data_html = _springer_assets.extract_source_data_html_scope(
            html_text,
            source_url,
            title="Example Article",
        )
        all_assets = _springer_assets.extract_scoped_html_assets(
            body_html,
            source_url,
            asset_profile="all",
            supplementary_html_text=supplementary_html,
            source_data_html_text=source_data_html,
        )

        self.assertIn("Only body content.", body_html)
        self.assertEqual(supplementary_html, "")
        self.assertEqual(source_data_html, "")
        self.assertFalse(
            any(asset.get("kind") == "supplementary" for asset in all_assets)
        )

    def test_nature_figure_data_title_with_related_keeps_body_asset(self) -> None:
        source_url = "https://www.nature.com/articles/s41559-026-03081-7"
        html_text = """
<html>
  <body>
    <article>
      <h1>Biodiversity loss will decrease the future creditworthiness of nations</h1>
      <div class="c-article-body">
        <div class="main-content">
          <section data-title="Results">
            <div class="c-article-section__content">
              <div class="c-article-section__figure" id="figure-1" data-title="Credit rating changes under current trends and partial-collapse scenarios.">
                <figure>
                  <figcaption><b>Fig. 1: Credit rating changes under current trends and partial-collapse scenarios.</b></figcaption>
                  <img src="//media.springernature.com/lw685/springer-static/image/art%3A10.1038%2Fs41559-026-03081-7/MediaObjects/41559_2026_3081_Fig1_HTML.png" alt="Fig. 1: Credit rating changes under current trends and partial-collapse scenarios." />
                  <a href="/articles/s41559-026-03081-7/figures/1">Full size image</a>
                </figure>
              </div>
              <div class="c-article-section__figure" id="figure-2" data-title="Nature-related increases in PD.">
                <figure>
                  <figcaption><b>Fig. 2: Nature-related increases in PD.</b></figcaption>
                  <img src="//media.springernature.com/lw685/springer-static/image/art%3A10.1038%2Fs41559-026-03081-7/MediaObjects/41559_2026_3081_Fig2_HTML.png" alt="Fig. 2: Nature-related increases in PD." />
                  <a href="/articles/s41559-026-03081-7/figures/2">Full size image</a>
                </figure>
              </div>
              <div class="c-article-section__figure" id="figure-3" data-title="Additional annual debt servicing costs due to PEC.">
                <figure>
                  <figcaption><b>Fig. 3: Additional annual debt servicing costs due to PEC.</b></figcaption>
                  <img src="//media.springernature.com/lw685/springer-static/image/art%3A10.1038%2Fs41559-026-03081-7/MediaObjects/41559_2026_3081_Fig3_HTML.png" alt="Fig. 3: Additional annual debt servicing costs due to PEC." />
                  <a href="/articles/s41559-026-03081-7/figures/3">Full size image</a>
                </figure>
              </div>
            </div>
          </section>
        </div>
      </div>
    </article>
  </body>
</html>
"""

        assets = _springer_assets.extract_html_assets(
            html_text,
            source_url,
            asset_profile="body",
        )

        figure_assets = [
            asset
            for asset in assets
            if normalize_text(asset.get("kind")).lower() == "figure"
        ]
        self.assertEqual(
            [asset.get("heading") for asset in figure_assets],
            ["Figure 1", "Figure 2", "Figure 3"],
        )
        self.assertTrue(
            any(
                "41559_2026_3081_Fig2_HTML.png" in normalize_text(asset.get("url"))
                for asset in figure_assets
            )
        )

    def test_springer_markdown_preserves_subscripts_in_section_headings(self) -> None:
        html = """
        <html>
          <body>
            <article>
              <h1>Trends in the sources and sinks of carbon dioxide</h1>
              <section data-title="Fossil fuel CO2 emissions">
                <div class="c-article-section">
                  <h2 class="c-article-section__title">Fossil fuel CO<sub>2</sub> emissions</h2>
                  <div class="c-article-section__content">
                    <p>Body paragraph for the section.</p>
                  </div>
                </div>
              </section>
            </article>
          </body>
        </html>
        """

        markdown = html_springer_nature.extract_springer_nature_markdown(
            html,
            "https://www.nature.com/articles/ngeo689",
        )

        self.assertIn("## Fossil fuel CO<sub>2</sub> emissions", markdown)
        self.assertNotIn("## Fossil fuel CO 2 emissions", markdown)

    def test_springer_markdown_spaces_numbered_inline_heading_spans(self) -> None:
        html = """
        <html>
          <body>
            <article>
              <h1>Numbered Heading Example</h1>
              <section>
                <h2><span>1</span><span>Introduction</span></h2>
                <p>Introductory body paragraph.</p>
                <section>
                  <h3><span>3.1</span><span>Glaciers</span></h3>
                  <p>Glacier body paragraph.</p>
                </section>
              </section>
            </article>
          </body>
        </html>
        """

        markdown = html_springer_nature.extract_springer_nature_markdown(
            html,
            "https://link.springer.com/article/10.1007/example",
        )

        self.assertIn("## 1 Introduction", markdown)
        self.assertIn("### 3.1 Glaciers", markdown)
        self.assertNotIn("## 1Introduction", markdown)
        self.assertNotIn("### 3.1Glaciers", markdown)

    def test_springer_mathjax_tex_preserves_upgreek_macros(self) -> None:
        html = r"""
        <html>
          <body>
            <article>
              <h1>Math Example</h1>
              <div class="c-article-body">
                <div class="main-content">
                  <section data-title="Methods">
                    <h2 class="c-article-section__title">Methods</h2>
                    <div class="c-article-section__content">
                      <p>Inline <span class="mathjax-tex">\(\alpha _{i,t} = \updelta Q_{i,t}/E_{i,t}\)</span>.</p>
                      <p>Existing <span class="mathjax-tex">$x + y$</span>.</p>
                      <p>Bare <span class="mathjax-tex">z + 1</span>.</p>
                      <p>Incomplete <span class="mathjax-tex">\(q + 1</span>.</p>
                      <div class="c-article-equation">
                        <div class="c-article-equation__content">
                          <span class="mathjax-tex">
                            $$\updelta Q_{i,t} = \alpha _{i,t}E_{{\mathrm{p}}(i,t)}S_{i,t}$$
                          </span>
                        </div>
                      </div>
                    </div>
                  </section>
                </div>
              </div>
            </article>
          </body>
        </html>
        """

        urls = (
            "https://www.nature.com/articles/s41561-022-00912-7",
            "https://link.springer.com/article/10.1007/example",
            "https://bmcmedicine.biomedcentral.com/articles/10.1186/example",
        )

        for url in urls:
            with self.subTest(url=url):
                markdown = html_springer_nature.extract_springer_nature_markdown(
                    html,
                    url,
                )

                self.assertIn(r"$\alpha _{i,t} = \updelta Q_{i,t}/E_{i,t}$", markdown)
                self.assertIn("Existing $x + y$.", markdown)
                self.assertIn("Bare $z + 1$.", markdown)
                self.assertIn(r"Incomplete $\(q + 1$.", markdown)
                self.assertIn(
                    "$$\n"
                    + r"\updelta Q_{i,t} = \alpha _{i,t}E_{{\mathrm{p}}(i,t)}S_{i,t}"
                    + "\n$$",
                    markdown,
                )
                self.assertIn(r"\updelta", markdown)
                self.assertNotIn(r"\(\alpha", markdown)
                self.assertNotIn(r"E_{i,t}\)", markdown)

    def test_springer_mathjax_tex_uses_shared_latex_normalization(self) -> None:
        html = r"""
        <html>
          <body>
            <article>
              <h1>Math Example</h1>
              <div class="c-article-body">
                <div class="main-content">
                  <section data-title="Methods">
                    <h2 class="c-article-section__title">Methods</h2>
                    <div class="c-article-section__content">
                      <p>Inline <span class="mathjax-tex">s \left(\right. s + 1 \left.\right)</span>.</p>
                      <div class="c-article-equation">
                        <div class="c-article-equation__content">
                          <span class="mathjax-tex">$$F_{c r i t} = \sum_{t_{p}}^{S O S_{y 0}} R_{f}$$</span>
                        </div>
                      </div>
                    </div>
                  </section>
                </div>
              </div>
            </article>
          </body>
        </html>
        """

        markdown = html_springer_nature.extract_springer_nature_markdown(
            html,
            "https://www.nature.com/articles/s41561-022-00912-7",
        )

        self.assertIn(r"$s \left(\right. s + 1 \left.\right)$", markdown)
        self.assertIn(
            "$$\n" + r"F_{c r i t} = \sum_{t_{p}}^{S O S_{y 0}} R_{f}" + "\n$$",
            markdown,
        )

    def test_springer_markdown_ignores_ai_alt_text_when_caption_exists(self) -> None:
        html = r"""
        <html>
          <body>
            <article>
              <h1>Figure Alt Example</h1>
              <div class="c-article-body">
                <div class="main-content">
                  <section data-title="Results">
                    <h2 class="c-article-section__title">Results</h2>
                    <div class="c-article-section__content">
                      <div
                        class="c-article-section__figure"
                        id="figure-2"
                        data-title="Variations in $${\gamma }_{{{{\rm{CGR}}}}}^{{{{\rm{T}}}}}$$ γ CGR T with varying dryness conditions."
                      >
                        <figure>
                          <figcaption>
                            <b class="c-article-section__figure-caption" id="Fig2">
                              Fig. 2: Variations in <span class="mathjax-tex">\({\gamma }_{{{{\rm{CGR}}}}}^{{{{\rm{T}}}}}\)</span> with varying dryness conditions.
                            </b>
                          </figcaption>
                          <div class="c-article-section__figure-content">
                            <div class="c-article-section__figure-item">
                              <img
                                alt="Fig. 2: Variations in $${\gamma }_{{{{\rm{CGR}}}}}^{{{{\rm{T}}}}}$$ γ CGR T with varying dryness conditions."
                                aria-describedby="figure-2-desc ai-alt-disclaimer-figure-2-1"
                                src="//media.springernature.com/lw685/example-figure-2.png"
                              />
                              <span class="u-visually-hidden" id="ai-alt-disclaimer-figure-2-1">
                                The alternative text for this image may have been generated using AI.
                              </span>
                            </div>
                            <div class="c-article-section__figure-description" id="figure-2-desc">
                              <p>Panel description text.</p>
                            </div>
                          </div>
                        </figure>
                      </div>
                    </div>
                  </section>
                </div>
              </div>
            </article>
          </body>
        </html>
        """

        markdown = html_springer_nature.extract_springer_nature_markdown(
            html,
            "https://www.nature.com/articles/s41467-023-36727-2",
        )

        self.assertIn("**Figure 2.** **Variations in", markdown)
        self.assertIn("Panel description text.", markdown)
        self.assertNotIn("γ CGR T", markdown)
        self.assertNotIn("$$", markdown)
        self.assertEqual(markdown.count("with varying dryness conditions."), 1)


if __name__ == "__main__":
    unittest.main()


def test_caption_formula_cannot_consume_the_next_springer_figure():
    html = """
    <article><div class="c-article-body"><div class="main-content"><section data-title="Results">
    <h2>Results</h2><figure><img src="https://example.test/Fig1.png" alt="Figure 1">
    <figcaption>Figure 1. First result.</figcaption>
    <div class="c-article-section__figure-description"><p>Estimate <img src="https://example.test/IEq1.jpg"> remains positive.</p>
    <p><a href="/slide">PowerPoint slide</a></p></div></figure>
    <figure><img src="https://example.test/Fig2.png" alt="Figure 2"><figcaption>Figure 2. Second result.</figcaption></figure>
    </section></div></div></article>
    """
    markdown = _springer_markdown.extract_html_payload(
        html, "https://www.nature.com/articles/example"
    )["markdown_text"]
    assert markdown.count("https://example.test/Fig1.png") == 1
    assert markdown.count("https://example.test/Fig2.png") == 1
    assert markdown.count("https://example.test/IEq1.jpg") == 1
    assert (
        markdown.index("First result")
        < markdown.index("IEq1.jpg")
        < markdown.index("Fig2.png")
    )
    assert "PowerPoint slide" not in markdown


def test_springer_box_image_keeps_its_own_url_before_numbered_figures():
    html = """
    <article><div class="c-article-body"><div class="main-content"><section data-title="Results">
    <h2>Results</h2><div class="c-article-box" data-expandable-box-container="true">
    <div data-expandable-box="true" aria-hidden="true"><h3>Box 1 Terms</h3>
    <div class="c-article-box__content"><img src="https://example.test/box.png" alt=""></div></div></div>
    <figure><img src="https://example.test/Fig1.png" alt="Figure 1"><figcaption>Figure 1. Result.</figcaption></figure>
    </section></div></div></article>
    """
    markdown = _springer_markdown.extract_html_payload(
        html, "https://www.nature.com/articles/example"
    )["markdown_text"]
    assert markdown.count("https://example.test/box.png") == 1
    assert markdown.count("https://example.test/Fig1.png") == 1
    assert (
        markdown.index("Box 1 Terms")
        < markdown.index("box.png")
        < markdown.index("Fig1.png")
    )


def test_recognized_empty_main_does_not_reparse_page_markdown():
    from paper_fetch.models import article_from_markdown

    url = "https://www.nature.com/articles/example"
    abstract = """<section aria-labelledby="Abs1" data-title="Abstract">
      <div class="c-article-section__content"><h2 id="Abs1">Abstract</h2>
      <p>The abstract contains Metrics.</p></div></section>"""
    page = f"<article><div class='c-article-body'>{abstract}</div></article><main>Unrelated article</main>"
    result = _springer_markdown.extract_html_payload(page, url)
    assert result["body_sections"] == []
    article = article_from_markdown(
        source="springer_html",
        metadata={},
        doi=None,
        abstract_sections=result["abstract_sections"],
        body_sections=result["body_sections"],
        markdown_text="## Results\n\nUnrelated article",
    )
    assert [(s.heading, s.text) for s in article.sections] == [
        ("Abstract", "The abstract contains Metrics.")
    ]
    assert "Unrelated article" not in article.to_ai_markdown(max_tokens="full_text")
    declarations = "<section data-title='Funding'><h2>Funding</h2><p>Funding statement.</p></section>"
    with_funding = _springer_markdown.extract_html_payload(
        page.replace(abstract, abstract + declarations), url
    )
    partial = article_from_markdown(
        source="springer_html",
        metadata={},
        doi=None,
        markdown_text="",
        body_sections=with_funding["body_sections"],
        abstract_sections=with_funding["abstract_sections"],
    )
    assert partial.quality.content_kind == "abstract_only"
    assert "Funding statement." in partial.to_ai_markdown(max_tokens="full_text")

    assert _springer_markdown.extract_html_payload(
        "<article><p>A magazine</p></article>", url
    ).get("body_sections") == [
        Section("", 2, "body", "A magazine", "article > p:nth-of-type(1)")
    ]


def test_nature_image_only_section_with_download_survives_serialization():
    from paper_fetch.models import article_from_markdown
    from paper_fetch.models.codec import article_from_payload

    url = "https://www.nature.com/articles/example"
    html = """<article><div class="c-article-body"><div class="main-content">
    <section><h2 id="owner">Permissions</h2><section><h3>Diagram</h3>
    <img src="/observed.png"></section><p>After the diagram.</p></section>
    </div></div></article>"""
    payload = _springer_markdown.extract_html_payload(html, url)
    article = article_from_markdown(
        source="springer_html",
        metadata={},
        doi=None,
        markdown_text="",
        body_sections=payload["body_sections"],
        assets=[
            {
                "kind": "figure",
                "heading": "Diagram",
                "url": "https://www.nature.com/observed.png",
                "path": "assets/observed.png",
            }
        ],
    )
    recovered = article_from_payload(article.to_dict())
    assert (
        recovered.sections[0].source_selector
        == recovered.sections[-1].source_selector
        == "#owner"
    )
    assert recovered.assets[0].render_state == "inline"
    markdown = recovered.to_ai_markdown(max_tokens="full_text", asset_profile="body")
    assert markdown.count("](assets/observed.png)") == 1
    assert (
        markdown.index("## Permissions")
        < markdown.index("### Diagram")
        < markdown.index("](assets/observed.png)")
        < markdown.index("After the diagram.")
    )


def test_structured_abstract_keeps_its_position_after_standfirst():
    from paper_fetch.models import article_from_markdown

    page = """<article><div class="c-article-body">
    <div class="c-article-section__content--standfirst"><p>Lead observation.</p></div>
    <section aria-labelledby="Abs1" data-title="Abstract"><h2 id="Abs1">Abstract</h2>
    <p>Abstract observation.</p></section>
    <div class="main-content"><h3>Secondary endpoints</h3><p>Body observation.</p></div>
    </div></article>"""
    payload = _springer_markdown.extract_html_payload(
        page, "https://www.nature.com/articles/example"
    )
    article = article_from_markdown(
        source="springer_html",
        doi=None,
        metadata={},
        markdown_text=payload["markdown_text"],
        body_sections=payload["body_sections"],
        abstract_sections=payload["abstract_sections"],
    )
    assert [s.text for s in article.sections] == [
        "Lead observation.",
        "Abstract observation.",
        "Body observation.",
    ]
    rendered = article.to_ai_markdown(max_tokens="full_text")
    assert rendered.count("Abstract observation.") == 1
    assert (
        rendered.index("Lead observation.")
        < rendered.index("## Abstract")
        < rendered.index("### Secondary endpoints")
    )


def test_mixed_methods_keeps_its_prose_and_counts_rendered_paragraphs():
    quote = "The two laboratories repeated the blinded measurements independently and obtained the same concentration."
    methods = f"""<section data-title="Methods"><h2 id="methods">Methods</h2>
    <p>First observation.</p><div data-test="supplementary-info"><p>Attachment note.</p></div>
    <blockquote><p>{quote}</p></blockquote>
    <ol><li><p>Grouped samples.</p><ul><li>Nested measurements.</li></ul></li></ol>
    <div><h3 id="data-availability">Data location</h3><p>Archive address.</p></div>
    <section id="code-availability"><p>Code address.</p></section>
    <div>Final <em>calibration</em> result.</div>
    <figure><figcaption>Caption.</figcaption><ol><li><p>Figure note.</p></li></ol></figure>
    </section>"""
    for fragment in (methods, f'<div class="main-content">{methods}</div>'):
        payload = _springer_markdown.extract_html_payload(
            f"<article>{fragment}</article>", "https://www.nature.com/articles/example"
        )
        owners = [(s.kind, s.text) for s in payload["body_sections"]]
        assert [kind for kind, _ in owners] == [
            "body",
            "supplementary",
            "body",
            "data_availability",
            "code_availability",
            "body",
        ]
        assert owners[1][1] == "Attachment note."
        assert owners[3][1] == "Archive address." and owners[4][1] == "Code address."
        assert f"> {quote}" in owners[2][1]
        assert "1. Grouped samples." in owners[2][1]
        assert [
            p for s in payload["confirmed_body_sections"] for p in s.text.split("\n\n")
        ] == [
            "First observation.",
            quote,
            "Grouped samples.",
            "Nested measurements.",
            "Final calibration result.",
        ]
        assessment = assess_html_fulltext_availability(
            payload["body_markdown"],
            {},
            provider="springer",
            structure_html_text=payload["body_html"],
            confirmed_body_sections=payload["confirmed_body_sections"],
        )
        assert assessment.accepted
        assert assessment.body_metrics["body_block_count"] == 5
        assert assessment.body_metrics["body_run_char_count"] == len(quote)
        body, supplement, _ = payload["asset_scopes"]
        assert "Attachment note." not in body and "Attachment note." in supplement


def test_caption_metadata_keeps_figure_action_words_in_authored_text():
    soup = BeautifulSoup(
        """<figure><img src="image.png"><figcaption>How a Full size image
        was evaluated using a PowerPoint slide <a data-track-action="view figure"
        data-test="article-link" href="/figures/1">Full size image</a></figcaption></figure>""",
        "lxml",
    )
    (asset,) = _springer_assets.extract_figure_assets(
        str(soup), "https://www.nature.com/articles/example"
    )
    assert asset["caption"].split() == (
        "How a Full size image was evaluated using a PowerPoint slide".split()
    )

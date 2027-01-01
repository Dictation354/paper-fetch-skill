from __future__ import annotations

import unittest

from bs4 import BeautifulSoup

from paper_fetch.extraction.markdown_render.sections import (
    render_retained_text_from_html,
)
from paper_fetch.markdown.citations import normalize_inline_citation_markdown
from paper_fetch.providers import (
    _springer_attempt,
    _springer_dom,
    _springer_downloads,
    _springer_markdown,
    html_springer_nature,
)
from paper_fetch.quality.html_availability import assess_html_fulltext_availability
from paper_fetch.utils import normalize_text


class SpringerHtmlRegressionTests(unittest.TestCase):
    def test_subject_and_related_article_controls_require_real_navigation(self):
        from collections import Counter

        from bs4 import BeautifulSoup

        from tests.support.verification.html_facts import html_owner

        source = BeautifulSoup(
            """<div class="container-type-article"><article><div class="c-article-main-column">
            <div class="u-js-hide" data-component="article-subject-links">
              <h3 class="c-article__sub-heading">Subjects</h3>
              <ul class="c-article-subject-list">
                <li><a href="/subjects/climate" data-track-action="view ontology">Climate</a></li>
                <li><a href="/subjects/sea" data-track-action="view ontology">Sea</a> measurements</li>
              </ul>
            </div>
            <h2 id="related-articles">Related Articles</h2>
            <ul class="c-article-related-articles"><li>
              <a data-track-action="view related article" href="/articles/next">Next</a>
            </li></ul></div></article></div>""",
            "lxml",
        )

        def owner(node):
            return html_owner(node, "springer", Counter())

        self.assertEqual(owner(source.h3), "publisher_heading")
        self.assertEqual(owner(source.li), "publisher_controls")
        self.assertEqual(owner(source.select("li")[1]), "prose")
        self.assertEqual(owner(source.h2), "publisher_heading")
        source.select_one("a[data-track-action='view related article']").unwrap()
        self.assertEqual(owner(source.h2), "prose")
        del source.select_one(".u-js-hide")["data-component"]
        self.assertEqual(owner(source.li), "prose")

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
        self.assertEqual(
            [r["raw"] for r in payload["references"]], ["1. Earlier work."]
        )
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
                profile = _springer_attempt.springer_site_family_profile(url)
                self.assertEqual(profile.name, expected)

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
                )
                markdown = payload["markdown_text"]

                self.assertIn("Box 1 | Model", markdown)
                self.assertIn("Preserved box prose.", markdown)
                self.assertIn("$$\nx = y + 1\n$$", markdown)
                self.assertNotIn("Hidden interface text.", markdown)

    def test_former_article_fallback_keeps_research_next_to_publisher_components(self):
        html = """<article><section><h3>Open Access</h3>
        <p data-measurement="article-metrics">Measured access increased.</p>
        <h3>Permissions</h3><div class="c-article-metrics-bar__wrapper">
        <ul class="c-article-metrics-bar"><li data-test="access-count">
        <p class="c-article-metrics-bar__count">Toolbar count.</p>
        <p>Independent permissions measurement.</p></li></ul></div></section>
        <section><div id="rightslink-section"><h2 id="rightslink">Rights and permissions</h2>
        <div id="rightslink-content"><p><b>Open Access</b> This article is licensed under the Creative Commons licence. To view a copy visit <a rel="license" href="https://creativecommons.org/licenses/by/4.0/">CC BY</a>.</p>
        <p>Research on <a rel="license" href="https://creativecommons.org/licenses/by/4.0/">licensing outcomes</a>.</p></div></div></section></article>"""
        payload = _springer_markdown.extract_html_payload(
            html, "https://www.nature.com/articles/example"
        )
        markdown = payload["markdown_text"]
        for fragment in (
            "### Open Access",
            "Measured access increased.",
            "### Permissions",
            "Independent permissions measurement.",
            "Research on [licensing outcomes]",
        ):
            self.assertEqual(markdown.count(fragment), 1)
        self.assertNotIn("To view a copy visit", markdown)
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

        references = _springer_markdown.extract_html_payload(
            f'<article><div class="c-article-body">{html}</div></article>',
            "https://www.nature.com/articles/example",
        )["references"]

        self.assertEqual(
            [{k: r[k] for k in ("label", "raw", "doi", "year")} for r in references],
            [
                {
                    "label": "1.",
                    "raw": "1. First numbered reference.",
                    "doi": None,
                    "year": None,
                },
                {
                    "label": "2.",
                    "raw": "2. Second numbered reference.",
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

        rendered = render_retained_text_from_html(soup.section)
        normalized = normalize_inline_citation_markdown(rendered)

        self.assertIn("10<sup>15</sup> g", normalized)
        self.assertIn("1981–2020", normalized)
        self.assertIn("1981–2010", normalized)
        self.assertIn("TX90 ref. <sup>[21](#ref-CR21)</sup>", normalized)
        self.assertIn("CRUNCEP<sup>[24](#ref-CR24)</sup>", normalized)
        self.assertIn("&gt;10<sup>6</sup> km<sup>2</sup>", normalized)
        self.assertIn("22,500 km<sup>2</sup>", normalized)

    def test_shared_file_download_preserves_each_source_figure(self) -> None:
        import tempfile
        from pathlib import Path

        from paper_fetch.providers import springer
        from tests.support._paper_fetch_support import (
            FixtureHtmlTransport,
            http_response,
        )
        from tests.support.wiley_page_assets import png_bytes

        url = "https://media.springernature.com/full/example-figure-1.png"
        body = png_bytes(640, 480)
        transport = FixtureHtmlTransport({url: http_response(url, body, "image/png")})
        client = springer.SpringerClient(transport, {})
        html = "".join(
            f'<figure id="Fig{i}"><img src="{url}"><figcaption>Figure {i}. Plate.</figcaption></figure>'
            for i in (1, 2)
        )
        raw = springer.RawFulltextPayload(
            provider="springer",
            content=springer.ProviderContent(
                route_kind="html",
                source_url="https://www.nature.com/articles/example",
                content_type="text/html",
                body=f"<article><h1>Plate study</h1><h2>Results</h2><p>Two readings.</p>{html}</article>".encode(),
            ),
        )
        metadata = {"doi": "10.1038/example", "title": "Plate study"}
        with tempfile.TemporaryDirectory() as directory:
            result = client.download_related_assets(
                metadata["doi"], metadata, raw, Path(directory), asset_profile="body"
            )
            self.assertEqual([call["url"] for call in transport.calls], [url])
            self.assertFalse(result["asset_failures"])
            saved = result["assets"]
            self.assertEqual(len({r["object_id"] for r in saved}), 2)
            self.assertEqual(len({r["representation_id"] for r in saved}), 2)
            self.assertEqual([r["source_anchor"] for r in saved], ["#Fig1", "#Fig2"])
            self.assertEqual({Path(r["path"]).read_bytes() for r in saved}, {body})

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

        all_assets = _springer_markdown.extract_html_payload(html_text, source_url)[
            "extracted_assets"
        ]
        body_assets = _springer_downloads._filter_springer_assets_for_profile(
            all_assets, asset_profile="body"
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
            ["figure", "figure", "supplementary"],
        )
        assert all_assets[1]["section"] == "supplementary"
        assert all_assets[1]["url"].endswith("supp-figure.png")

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

        payload = _springer_markdown.extract_html_payload(html_text, source_url)
        all_assets = payload["extracted_assets"]
        self.assertIn("Only body content.", payload["markdown_text"])
        self.assertEqual(payload["materials"], [])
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

        assets = _springer_markdown.extract_html_payload(html_text, source_url)[
            "extracted_assets"
        ]

        figure_assets = [
            asset
            for asset in assets
            if normalize_text(asset.get("kind")).lower() == "figure"
        ]
        self.assertEqual(
            [asset.get("heading") for asset in figure_assets],
            ["Fig. 1:", "Fig. 2:", "Fig. 3:"],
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

        markdown = _springer_markdown.extract_html_payload(
            html,
            "https://www.nature.com/articles/ngeo689",
        )["markdown_text"]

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

        markdown = _springer_markdown.extract_html_payload(
            html,
            "https://link.springer.com/article/10.1007/example",
        )["markdown_text"]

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
                markdown = _springer_markdown.extract_html_payload(
                    html,
                    url,
                )["markdown_text"]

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

        markdown = _springer_markdown.extract_html_payload(
            html,
            "https://www.nature.com/articles/s41561-022-00912-7",
        )["markdown_text"]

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
                      <p>We evaluated alternative text for this image.</p>
                    </div>
                  </section>
                </div>
              </div>
            </article>
          </body>
        </html>
        """

        markdown = _springer_markdown.extract_html_payload(
            html,
            "https://www.nature.com/articles/s41467-023-36727-2",
        )["markdown_text"]

        self.assertIn("**Fig. 2:** **Variations in $", markdown)
        self.assertIn("Panel description text.", markdown)
        self.assertIn("We evaluated alternative text for this image.", markdown)
        self.assertNotIn("may have been generated using AI", markdown)
        self.assertNotIn("γ CGR T", markdown)
        self.assertNotIn("$$", markdown)
        self.assertEqual(markdown.count("with varying dryness conditions."), 1)


def test_caption_formula_cannot_consume_the_next_springer_figure():
    html = """
    <article><div class="c-article-body"><div class="main-content"><section data-title="Results">
    <h2>Results</h2><figure><img src="https://example.test/Fig1.png" alt="Figure 1">
    <figcaption>Figure 1. First result.</figcaption>
    <div class="c-article-section__figure-description"><p>Estimate <img src="https://example.test/IEq1.jpg"> remains positive.</p>
    <p><a data-track-action="supplementary material anchor" href="#MOESM1">PowerPoint slide</a></p></div></figure>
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
    from paper_fetch.models.builders import article_from_markdown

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

    [section] = _springer_markdown.extract_html_payload(
        "<article><p>A magazine</p></article>", url
    )["body_sections"]
    assert (section.heading, section.level, section.kind, section.text) == (
        "",
        2,
        "body",
        "A magazine",
    )
    assert section.source_selector == "article > p:nth-of-type(1)"
    assert section.section_id == "springer-1"
    assert section.source_scope_id == "springer-scope-0-root"
    assert section.segments[0].source.node_path == "/html[1]/body[1]/article[1]/p[1]"


def test_nature_image_only_section_with_download_survives_serialization():
    from paper_fetch.models.builders import article_from_markdown
    from paper_fetch.models.codec import article_from_payload

    url = "https://www.nature.com/articles/example"
    html = """<article><div class="c-article-body"><div class="main-content">
    <section><h2 id="owner">Permissions</h2><section><h3>Diagram</h3>
    <img src="/observed.png"></section><p>After the diagram.</p></section>
    </div></div></article>"""
    payload = _springer_markdown.extract_html_payload(html, url)
    (image,) = payload["extracted_assets"]
    assert image["url"] == "https://www.nature.com/observed.png"
    article = article_from_markdown(
        source="springer_html",
        metadata={},
        doi=None,
        markdown_text="",
        body_sections=payload["body_sections"],
        assets=[dict(image, path="assets/observed.png")],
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
    from paper_fetch.models.builders import article_from_markdown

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


def test_springer_abstract_audit_checks_sibling_headings_paragraphs_and_parent():
    """Constructed BMC excerpt with a second paragraph under the same subheading."""
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers.springer import SpringerClient
    from paper_fetch.runtime import RuntimeContext
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
    from tests.support.verification.source_audit import audit_source

    doi = "10.1186/example"
    url = "https://link.springer.com/article/" + doi
    html = f"""<meta name="citation_doi" content="{doi}">
    <meta name="citation_title" content="Rainfall"><article>
    <h1 class="c-article-title">Rainfall</h1><div class="c-article-body">
    <section data-title="Abstract" aria-labelledby="Abs1"><div class="c-article-section">
    <h2 class="c-article-section__title" id="Abs1">Abstract</h2>
    <div class="c-article-section__content" id="Abs1-content">
    <h3 class="c-article__sub-heading">Methods</h3><p>Paired gauges.</p>
    <h3 class="c-article__sub-heading">Results</h3><p>North.</p><p>South.</p>
    </div></div></section><div class="main-content"><section><h2>Methods</h2>
    <p>{"We compared the two stations using the same precipitation record. " * 15}</p>
    </section></div></div></article>"""
    metadata = {"doi": doi, "landing_page_url": url}
    transport = FixtureHtmlTransport(
        {url: http_response(url, html.encode(), "text/html")}
    )
    with RuntimeContext(env={}, transport=transport) as context:
        client = SpringerClient(transport, {})
        raw = client.fetch_raw_fulltext(doi, metadata, context=context)
        model = client.to_article_model(metadata, raw, context=context)
    restored = article_from_payload(model.to_dict())

    def issues():
        return {
            (i["gate"], i["code"], i["target"])
            for i in audit_source(raw.content, restored)["checks"]["issues"]
        }

    expected = "Methods\n\nPaired gauges.\n\nResults\n\nNorth.\n\nSouth."
    assert restored.metadata.abstract == expected
    assert not issues()
    for changed in (
        expected.removesuffix("\n\nSouth."),
        expected.replace("Results", "Discussion"),
        "Paired gauges.\n\nNorth.\n\nSouth.",
    ):
        restored.metadata.abstract = changed
        assert ("G2", "metadata_mismatch", "metadata.abstract") in issues()
    restored.metadata.abstract = expected
    parent, methods, results = [s for s in restored.sections if s.kind == "abstract"]
    assert methods.parent_id == results.parent_id == parent.section_id
    results.parent_id = methods.section_id
    assert ("G4", "section_owner_mismatch", "metadata.abstract") in issues()


def test_paragraph_count_uses_source_boundaries_across_literal_code():
    code = "![x](y)\n\n# Kind"
    payload = _springer_markdown.extract_html_payload(
        '<article><div class="c-article-body"><section data-title="Methods">'
        f"<h2>Methods</h2><p>Sample <code>{code}</code> retained.</p>"
        "<p>Second measurement.</p></section></div></article>",
        "https://www.nature.com/articles/example",
    )
    (evidence,) = payload["confirmed_body_sections"]
    assert evidence.paragraphs == (f"Sample {code} retained.", "Second measurement.")
    assessment = assess_html_fulltext_availability(
        payload["markdown_text"],
        {},
        provider="springer",
        structure_dom=payload["structure_dom"],
        confirmed_body_sections=[evidence],
    )
    assert assessment.body_metrics["body_block_count"] == 2
    assert f"Sample `{code}` retained." in payload["markdown_text"]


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
            p for s in payload["confirmed_body_sections"] for p in s.paragraphs
        ] == [
            "First observation.",
            quote,
            "Grouped samples.",
            "Nested measurements.",
            "Final calibration result.",
        ]
        assessment = assess_html_fulltext_availability(
            payload["markdown_text"],
            {},
            provider="springer",
            structure_dom=payload["structure_dom"],
            confirmed_body_sections=payload["confirmed_body_sections"],
        )
        assert assessment.accepted
        assert assessment.body_metrics["body_block_count"] == 5
        assert assessment.body_metrics["body_run_char_count"] == len(quote)
        assert all(
            "Attachment note." not in text for kind, text in owners if kind == "body"
        )
        assert payload["markdown_text"].count("Attachment note.") == 1


def test_caption_metadata_keeps_figure_action_words_in_authored_text():
    soup = BeautifulSoup(
        """<figure><img src="image.png"><figcaption>How a Full size image
        was evaluated using a PowerPoint slide <a data-track-action="view figure"
        data-test="article-link" href="/figures/1">Full size image</a></figcaption></figure>""",
        "lxml",
    )
    (asset,) = _springer_markdown.extract_html_payload(
        f"<article><section>{soup.body.decode_contents()}</section></article>",
        "https://www.nature.com/articles/example",
    )["extracted_assets"]
    assert asset["caption"].split() == (
        "How a Full size image was evaluated using a PowerPoint slide".split()
    )


def test_nature_media_key_requires_its_article_and_respects_empty_mathml():
    url = "//media.springernature.com/lw30/springer-static/image/art%3A10.1038%2Fnature12915/MediaObjects/41586_2014_BFnature12915_IEq65_HTML.jpg"
    html = f'<p><img src="{url}"><span class="inline-formula"><math></math><img src="{url}"></span></p>'
    images = _springer_markdown.extract_html_payload(
        f"<article><section>{html}</section></article>",
        "https://www.nature.com/articles/nature12915",
    )["extracted_assets"]
    assert [a["formula_source"] for a in images] == ["native_image", "unknown_image"]
    images = _springer_markdown.extract_html_payload(
        f"<article><section>{html}</section></article>",
        "https://www.nature.com/articles/other",
    )["extracted_assets"]
    assert [a["kind"] for a in images] == ["figure", "formula"]
    assert images[1]["formula_source"] == "unknown_image"


def test_springer_reference_article_controls_require_unambiguous_doi_evidence():
    from paper_fetch.models.codec import article_from_payload, model_to_payload
    from paper_fetch.providers.springer import SpringerClient
    from paper_fetch.runtime import RuntimeContext
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
    from tests.support.verification.source_audit import audit_source

    doi = "10.1038/example"
    url = "https://www.nature.com/articles/example"
    ordinary = "https://doi.org/10.1007%2FExample"
    publisher = "https://link.springer.com/doi/10.1007/Example"
    for explicit, alternate, expected, mismatch in (
        ("", publisher, publisher, False),
        (
            "",
            publisher.replace("/doi/", "/article/"),
            publisher.replace("/doi/", "/article/"),
            False,
        ),
        (ordinary, publisher, ordinary, False),
        (ordinary, publisher + "-other", ordinary, True),
        ("", "https://example.org/doi/10.1007/Example", None, False),
    ):
        control = f'<a data-track="click_references" data-track-action="article reference" href="{alternate}" aria-label="Article">Article</a>'
        if explicit:
            control += f'<a data-track="click_references" data-track-action="article reference" href="{explicit}" aria-label="Article">DOI</a>'
        html = f"""<meta name="citation_title" content="Snow depth"><meta name="citation_doi" content="{doi}">
        <article><h1>Snow depth</h1><div class="c-article-body"><div class="main-content">
        <section data-title="Results"><h2>Results</h2>
        <p>{"The observations were compared with an independent set of regional measurements. " * 12}</p>
        </section><section data-title="References"><h2>References</h2>
        <ol class="c-article-references"><li class="c-article-references__item" data-counter="1.">
        <p class="c-article-references__text" id="ref-CR1">Previous observation.</p>
        <div class="c-article-references__links">{control}</div></li></ol></section>
        </div></div></article>"""
        metadata = {"title": "Snow depth", "doi": doi, "landing_page_url": url}
        transport = FixtureHtmlTransport(
            {url: http_response(url, html.encode(), "text/html")}
        )
        with RuntimeContext(env={}, transport=transport) as context:
            client = SpringerClient(transport, {})
            payload = client.fetch_raw_fulltext(doi, metadata, context=context)
            model = client.to_article_model(metadata, payload, context=context)
        restored = article_from_payload(model_to_payload(model))
        [reference] = restored.references
        assert reference.raw_identifier == expected
        assert reference.canonical_doi == ("10.1007/example" if expected else None)
        assert reference.rendered_target == (
            "https://doi.org/10.1007/example" if expected else None
        )
        assert (
            "[DOI](https://doi.org/10.1007/example)"
            in restored.to_ai_markdown(include_refs="all", max_tokens="full_text")
        ) == bool(expected)
        differences = audit_source(payload.content, restored)["checks"]["issues"]
        assert (
            any(i["code"] == "reference_target_mismatch" for i in differences)
            == mismatch
        )


def test_extended_figure_uses_the_printed_heading_only_once():
    from paper_fetch.models.codec import article_from_payload, model_to_payload
    from paper_fetch.providers.springer import SpringerClient
    from paper_fetch.runtime import RuntimeContext
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
    from tests.support.verification.source_audit import audit_source

    doi, url = "10.1038/example", "https://www.nature.com/articles/example"
    html = f"""<meta name="citation_title" content="Forest"><meta name="citation_doi" content="{doi}">
    <article><h1 class="c-article-title" data-test="article-title">Forest</h1><div class="c-article-body"><div class="main-content">
    <section data-title="Results"><h2>Results</h2>
    <p>{"We compared field observations with long-term measurements of canopy cover. " * 12}</p></section>
    <section data-title="Extended data figures and tables"><h2>Extended data figures and tables</h2>
    <div class="c-article-supplementary__item" id="Fig7" data-test="supp-item">
    <h3><a data-test="supp-info-link" href="/articles/example/figures/7"
    data-supp-info-image="https://media.springernature.com/full/forest.png">Extended Data Fig. 1 Forest <i>z</i></a></h3>
    <p>First description.</p></div>
    <div class="c-article-supplementary__item" id="Fig9">
    <h3><a href="/articles/example/figures/9"
    data-supp-info-image="https://media.springernature.com/full/map.png">Unnumbered map</a></h3>
    <p>Second description.</p></div></section></div></div></article>"""
    metadata = {"title": "Forest", "doi": doi, "landing_page_url": url}
    transport = FixtureHtmlTransport(
        {url: http_response(url, html.encode(), "text/html")}
    )
    with RuntimeContext(env={}, transport=transport, asset_profile="none") as context:
        client = SpringerClient(transport, {})
        raw = client.fetch_raw_fulltext(doi, metadata, context=context)
        article = client.to_article_model(metadata, raw, context=context)
    restored = article_from_payload(model_to_payload(article))
    first, second = [
        o for o in restored.object_registry.objects.values() if o.kind == "figure"
    ]
    assert first.label == "Extended Data Fig. 1" and not second.label
    body = restored.to_ai_markdown(max_tokens="full_text", asset_profile="all")
    assert body.count("Extended Data Fig. 1 Forest *z*") == 1
    assert body.count("Unnumbered map") == 1
    assert (
        body.index("First description.")
        < body.index("Unnumbered map")
        < body.index("Second description.")
    )
    assert not audit_source(raw.content, restored)["checks"]["issues"]
    first.rich_title = ()
    assert any(
        i["target"] == first.object_id + ".title"
        for i in audit_source(raw.content, restored)["checks"]["issues"]
    )


def test_article_with_paired_titles_outside_empty_main_is_abstract_only():
    from paper_fetch.providers.springer import SpringerClient
    from paper_fetch.runtime import RuntimeContext
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response

    base = "https://www.nature.com/articles/series"
    html = """<html><head><title>Rainfall patterns | Communications</title></head><body>
    <article><h1 class="c-article-title">Rainfall patterns</h1><div class="c-article-body">
      <section><div class="c-article-section">
      <h2 class="c-article-section__title" id="Abs1">Abstract</h2>
      <div class="c-article-section__content" id="Abs1-content"><p>A rainfall study.</p></div></div>
      </section><div class="main-content"></div>
      <section><div class="c-article-section">
      <h2 class="c-article-section__title" id="funding">Funding</h2>
      <div class="c-article-section__content" id="funding-content"><p>Observed grant 38.</p></div>
      </div></section></div></article></body></html>"""
    transport = FixtureHtmlTransport(
        {base: http_response(base, html.encode(), "text/html")}
    )
    with RuntimeContext(transport=transport, asset_profile="none") as context:
        attempt = SpringerClient(transport, {})._prepare_html_attempt(
            "10.1038/series",
            {},
            landing_url=base,
            context=context,
            asset_profile="none",
        )
    assert attempt.merged_metadata["title"] == "Rainfall patterns"
    assert not attempt.diagnostics.accepted
    assert attempt.diagnostics.reason == "abstract_only"
    assert [s.text for s in attempt.abstract_sections] == ["A rainfall study."]
    assert [(s.kind, s.heading, s.text) for s in attempt.body_sections] == [
        ("back_matter", "Funding", "Observed grant 38.")
    ]


def test_reader_comments_do_not_enter_article_prose_or_hide_adjacent_notes():
    page = """<article><div class="c-article-body"><div class="main-content">
    <section data-title="Comments"><h2>Comments</h2>
    <p class="c-article-section__content-banner">Comments on the observed trend.</p>
    </section></div>
    <section data-title="Comments"><div id="article-comments-section">
    <h2 id="article-comments">Comments</h2>
    <div id="article-comments-content">
    <p class="c-article-section__content-banner">Commenting on this article is now closed.</p>
    <ol class="c-article-comments-list"><li class="c-article-comments-list__item">
    <p class="c-article-comments-list__submitted"><span>Reader</span>
    <time datetime="2020-08-13">13 August 2020</time></p>
    <p>A post-publication question.</p></li></ol>
    <p>Independent correction.</p></div></div></section>
    </div></article>"""
    payload = _springer_markdown.extract_html_payload(
        page, "https://www.nature.com/articles/example"
    )
    assert [(s.heading, s.text) for s in payload["body_sections"]] == [
        ("Comments", "Comments on the observed trend."),
        ("", "Independent correction."),
    ]
    assert "Reader" not in payload["markdown_text"]


def test_springerlink_material_scope_reaches_only_an_exclusive_section():
    page = """<article><div class="c-article-body"><div class="main-content">
    <section data-title="Additional file"><h2>Additional file</h2>
    <p>Protocol in the main article.</p></section></div>
    <section data-title="Additional file"><div class="c-article-section">
    <h2 class="c-article-section__title">Additional file</h2>
    <div class="c-article-section__content">
    <div data-test="supplementary-info"><div id="MOESM1" class="c-article-supplementary__item">
    <h3 class="c-article-supplementary__title">Original file 1</h3>
    <p>Attached data.</p></div></div>
    </div></div></section>
    <section data-title="Results"><div class="c-article-section">
    <h2 class="c-article-section__title">Results</h2>
    <div class="c-article-section__content"><p>First measurement.</p>
    <div data-test="supplementary-info"><p>Calibration file.</p></div>
    <p>Second measurement.</p></div></div></section></div></article>"""
    payload = _springer_markdown.extract_html_payload(
        page, "https://link.springer.com/article/example"
    )
    sections = payload["body_sections"]
    assert [(s.kind, s.heading, s.text) for s in sections] == [
        ("body", "Additional file", "Protocol in the main article."),
        ("supplementary", "Additional file", ""),
        ("supplementary", "Original file 1", "Attached data."),
        ("body", "Results", "First measurement."),
        ("supplementary", "", "Calibration file."),
        ("body", "", "Second measurement."),
    ]
    assert sections[2].parent_id == sections[1].section_id
    assert sections[-1].continuation_of == sections[3].section_id


def test_availability_and_back_matter_use_publisher_regions():
    page = """<article><div class="c-article-body"><div class="main-content">
    <section data-title="Abbreviations" data-section-type="Data"><h2>Abbreviations</h2>
    <p>Abbreviations were a study endpoint.</p></section></div>
    <div class="u-mt-32"><section data-title="Code avilability" data-section-type="Code">
    <h2 id="code-avilability">Code avilability</h2><p>Scripts in the archive.</p></section>
    <section data-title="Code availability" data-section-type="Data">
    <h2 id="code-availability">Code availability</h2><p>Available by request.</p></section></div>
    <section data-title="Availability of data and materials" data-section-type="Data">
    <h2 id="availability-of-data-and-materials">Availability of data and materials</h2>
    <p>Field notes may be requested.</p></section>
    <section data-title="Acknowledgement"><div class="c-article-section" id="Ack1-section">
    <h2 class="c-article-section__title" id="Ack1">Acknowledgement</h2>
    <div class="c-article-section__content" id="Ack1-content"><p>We thank the observers.</p>
    <h3 class="c-article__sub-heading" id="FPar2">Availability of data and materials</h3>
    <p>Field notes are available.</p></div></div></section></div></article>"""
    payload = _springer_markdown.extract_html_payload(
        page, "https://link.springer.com/article/example"
    )
    sections = payload["body_sections"]
    assert [(s.kind, s.heading) for s in sections] == [
        ("body", "Abbreviations"),
        ("code_availability", "Code avilability"),
        ("code_availability", "Code availability"),
        ("data_availability", "Availability of data and materials"),
        ("back_matter", "Acknowledgement"),
        ("data_availability", "Availability of data and materials"),
    ]
    assert sections[-1].parent_id == sections[-2].section_id
    assert [p for s in payload["confirmed_body_sections"] for p in s.paragraphs] == [
        "Abbreviations were a study endpoint."
    ]

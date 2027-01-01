from __future__ import annotations

import unittest

from bs4 import BeautifulSoup

from paper_fetch.providers.atypon_browser_workflow import (
    extract_atypon_browser_workflow_markdown,
)
from tests.golden_criteria import golden_criteria_scenario_asset
from tests.support.html_fragment import fragment_article


class AtyponBrowserWorkflowPostprocessUnitTests(unittest.TestCase):
    def test_wiley_caption_label_prefers_figure_identifier_over_caption_reference(
        self,
    ) -> None:
        cases = (
            (
                "jgrd14507-fig-0002",
                "/cms/asset/jgrd14507-fig-0002-m.png",
                "Probability density function in the domain for Figure 1.",
            ),
            (
                "jgrd14507-fig-0004",
                "/cms/asset/jgrd14507-fig-0004-m.png",
                "Seasonal mean response compared with Figure 3d.",
            ),
            (
                "jgrd14507-fig-0005",
                "/cms/asset/jgrd14507-fig-0005-m.png",
                "Sensitivity test using the Figure 3 configuration.",
            ),
        )
        for dom_id, image_url, caption in cases:
            with self.subTest(dom_id=dom_id):
                soup = BeautifulSoup(
                    f"""
<article>
  <figure id="{dom_id}">
    <picture><img src="{image_url}" /></picture>
    <figcaption>
      <div class="figure__caption-text">{caption}</div>
    </figcaption>
  </figure>
</article>
""",
                    "html.parser",
                )

                article = fragment_article(soup.article)
                (obj,) = article.object_registry.objects.values()
                self.assertEqual(obj.reference_targets, (dom_id,))
                self.assertIsNone(obj.label)
                self.assertEqual(
                    article.to_ai_markdown(asset_profile="all").count(caption), 1
                )

    def test_wiley_caption_label_reads_figure_title_selector(self) -> None:
        soup = BeautifulSoup(
            """
<article>
  <figure>
    <img src="figure2.png">
    <figcaption class="figure__caption">
      <div class="figure__caption__header">
        <strong class="figure__title">FIGURE 2</strong>
      </div>
      <div class="figure__caption-text">Domain for Figure 1.</div>
    </figcaption>
  </figure>
</article>
""",
            "html.parser",
        )

        article = fragment_article(soup.article)
        (obj,) = article.object_registry.objects.values()
        self.assertEqual(obj.label, "FIGURE 2")
        self.assertIn(
            "Domain for Figure 1.", article.to_ai_markdown(asset_profile="all")
        )

    def test_extract_atypon_browser_workflow_markdown_normalizes_title_subscript_line_breaks(
        self,
    ) -> None:
        html = """
        <html><body>
        <article>
          <h1>
            Projections of future forest degradation and CO
            <sub>2</sub>
            emissions for the Brazilian Amazon
          </h1>
          <section role="doc-abstract">
            <h2>Abstract</h2>
            <p>Short abstract summary remains available.</p>
          </section>
          <section property="articleBody">
            <h2>Results</h2>
            <p>This paragraph represents the body of the article and should remain after title normalization.</p>
          </section>
        </article>
        </body></html>
        """

        markdown, _ = extract_atypon_browser_workflow_markdown(
            html,
            "https://www.science.org/doi/full/10.1126/science.example-subscript-title",
            "science",
            metadata={"doi": "10.1126/science.example-subscript-title"},
        )

        self.assertIn(
            "# Projections of future forest degradation and CO<sub>2</sub> emissions for the Brazilian Amazon",
            markdown,
        )
        self.assertNotIn("CO\n<sub>2</sub>", markdown)

    def _assert_grid_cells_match_source(self, html, markdown):
        source = BeautifulSoup(html, "lxml").table
        rendered = BeautifulSoup(markdown, "lxml").table
        for group in ("thead", "tbody"):
            rows = source.select(f"{group} > tr")
            actual = rendered.select(f"{group} > tr")
            self.assertEqual(len(rows), len(actual))
            for left, right in zip(rows, actual, strict=True):
                self.assertEqual(
                    left.find_all(recursive=False), right.find_all(recursive=False)
                )

    def test_extract_atypon_browser_workflow_markdown_keeps_multilevel_table_headers(
        self,
    ) -> None:
        html = """
        <html><body>
        <article>
          <h1>Science Multiheader Table Example</h1>
          <section role="doc-abstract">
            <h2>Abstract</h2>
            <p>Short abstract with two sentences. It should be retained as a distinct abstract section.</p>
          </section>
          <section property="articleBody">
            <h2>Results</h2>
            <p>This body paragraph introduces the multiheader table and keeps the synthetic example above the full-text threshold. It includes a second sentence for narrative structure.</p>
            <figure class="table">
              <figcaption><span class="label">Table 1.</span> Spatial lag regressions.</figcaption>
              <table>
                <thead>
                  <tr>
                    <th colspan="3">Nondegraded forest</th>
                    <th colspan="3">Degradation in normal precipitation years</th>
                    <th colspan="3">Degradation in extreme drought years</th>
                  </tr>
                  <tr>
                    <th>Variable</th>
                    <th>Estimate</th>
                    <th>P value</th>
                    <th>Variable</th>
                    <th>Estimate</th>
                    <th>P value</th>
                    <th>Variable</th>
                    <th>Estimate</th>
                    <th>P value</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>Spatial coefficient</td>
                    <td>0.90</td>
                    <td>0.000</td>
                    <td>Spatial coefficient</td>
                    <td>0.824</td>
                    <td>0.000</td>
                    <td>Spatial coefficient</td>
                    <td>0.773</td>
                    <td>0.000</td>
                  </tr>
                </tbody>
              </table>
            </figure>
          </section>
        </article>
        </body></html>
        """

        markdown, _ = extract_atypon_browser_workflow_markdown(
            html,
            "https://www.science.org/doi/full/10.1126/science.multiheader-table-example",
            "science",
            metadata={
                "doi": "10.1126/science.multiheader-table-example",
                "title": "Science Multiheader Table Example",
            },
        )

        self.assertIn("**Table 1.**\n\nSpatial lag regressions.", markdown)
        self._assert_grid_cells_match_source(html, markdown)

    def test_extract_atypon_browser_workflow_markdown_keeps_rowspan_table_body_cells(
        self,
    ) -> None:
        html = """
        <html><body>
        <article>
          <h1>Science Rowspan Table Example</h1>
          <section role="doc-abstract">
            <h2>Abstract</h2>
            <p>Short abstract with two sentences. It should be retained as a distinct abstract section.</p>
          </section>
          <section property="articleBody">
            <h2>Results</h2>
            <p>This body paragraph introduces the rowspan table and keeps the synthetic example above the full-text threshold. It includes a second sentence for narrative structure.</p>
            <figure class="table">
              <figcaption><span class="label">Table 2.</span> CO<sub>2</sub> balance simulated in the scenarios.</figcaption>
              <table>
                <thead>
                  <tr>
                    <th>Metric</th>
                    <th>Period</th>
                    <th>Sustainable scenario</th>
                    <th>Fragmentation scenario</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <th rowspan="2">CO<sub>2</sub> (Gt CO<sub>2</sub>)</th>
                    <td>1960–2019</td>
                    <td>37.23</td>
                    <td>36.99</td>
                  </tr>
                  <tr>
                    <td>2020–2050</td>
                    <td>1.31</td>
                    <td>24.07</td>
                  </tr>
                </tbody>
              </table>
            </figure>
          </section>
        </article>
        </body></html>
        """

        markdown, _ = extract_atypon_browser_workflow_markdown(
            html,
            "https://www.science.org/doi/full/10.1126/science.rowspan-table-example",
            "science",
            metadata={
                "doi": "10.1126/science.rowspan-table-example",
                "title": "Science Rowspan Table Example",
            },
        )

        self.assertIn(
            "**Table 2.**\n\nCO<sub>2</sub> balance simulated in the scenarios.",
            markdown,
        )
        self._assert_grid_cells_match_source(html, markdown)

    def test_extract_atypon_browser_workflow_markdown_keeps_unverified_table_in_physical_order(
        self,
    ) -> None:
        html = golden_criteria_scenario_asset(
            "table_flatten_or_list", "complex_table.html"
        ).read_text(encoding="utf-8")

        markdown, _ = extract_atypon_browser_workflow_markdown(
            html,
            "https://onlinelibrary.wiley.com/doi/full/10.1111/complex-table-example",
            "wiley",
            metadata={
                "doi": "10.1111/complex-table-example",
                "title": "Complex Table Example",
            },
        )

        self.assertIn("**TABLE 1.** Complex grouped values.", markdown)
        grid = BeautifulSoup(markdown, "lxml").table
        self.assertEqual(grid["data-grid-status"], "unresolved")
        self.assertEqual(
            grid.select_one("thead th:nth-child(2)")["data-source-colspan"], "2"
        )
        self.assertEqual([c.text for c in grid.select("thead th")], ["Group", "Values"])
        self.assertEqual(
            [c.text for c in grid.select("tbody td")], ["Group A", "Alpha / Beta"]
        )
        self.assertNotIn("| Group | Values |", markdown)

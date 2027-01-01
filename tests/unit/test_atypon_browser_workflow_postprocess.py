from __future__ import annotations

import json
import unittest

from paper_fetch.models.render import rewrite_markdown_asset_links
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.science import ScienceClient
from paper_fetch.runtime import RuntimeContext
from tests.golden_criteria import golden_criteria_scenario_asset
from tests.support._browser_workflow_deps import extract_atypon_fixture_markdown


class AtyponBrowserWorkflowPostprocessTests(unittest.TestCase):
    def test_article_figures_stay_at_the_source_even_when_citations_reverse_their_order(
        self,
    ):
        url = "https://www.science.org/doi/10.1126/science.example"
        meta = {"doi": "10.1126/science.example", "title": "Sample"}
        narrative = (
            "The observed samples establish the reported response and variability in the measured populations. "
            * 8
        )
        source = f"""<article><h1>Sample</h1><div data-core-wrapper="content">
          <div id="abstracts"><section id="abstract" role="doc-abstract"><h2>Abstract</h2>
          <p>The comparison in Figure 3 is discussed below.</p></section></div>
          <section id="bodymatter" property="articleBody"><div class="core-container">
          <section id="s1"><h2>Results</h2>
          <p>Figures 2 and 3 describe results. See additional comparisons in Fig. 3.</p>
          <p>{narrative}</p>
          <figure class="graphic" id="F3"><img src="/F3.jpg"/><figcaption>Figure 3. A comparison with Figure 2.</figcaption></figure>
          <figure class="graphic" id="F2"><img src="/F2.jpg"/><figcaption>Figure 2. The observed response.</figcaption></figure>
          <p>Additional text mentions Figure 3.</p></section></div></section></div></article>"""
        raw = RawFulltextPayload(
            provider="science",
            content=ProviderContent(
                route_kind="html",
                route_name="browser_html",
                source_url=url,
                content_type="text/html",
                body=source.encode(),
            ),
        )
        client = ScienceClient(transport=None, env={})
        with RuntimeContext(env={}) as context:
            client.ensure_html_markdown(raw, meta, context=context)
            assert (
                raw.content.body_sections
                and "body_sections" not in raw.content.diagnostics["extraction"]
            )
            assets = [
                dict(row, path="downloads/" + row["source_anchor"].lstrip("#") + ".png")
                for row in client.inventory_for_profile(raw.content, "body")
            ]
            assert [a["source_anchor"] for a in assets] == ["#F3", "#F2"]
            article = client.to_article_model(
                meta, raw, downloaded_assets=assets[::-1], context=context
            )
        markdown = article.to_ai_markdown(max_tokens="full_text", asset_profile="body")
        order = [
            "The comparison in Figure 3",
            "Figures 2 and 3",
            narrative.strip(),
            "![Figure 3](downloads/F3.png)",
            "**Figure 3.** A comparison with Figure 2.",
            "![Figure 2](downloads/F2.png)",
            "**Figure 2.** The observed response.",
            "Additional text mentions Figure 3.",
        ]
        assert all(markdown.count(x) == 1 for x in order)
        assert [markdown.index(x) for x in order] == sorted(
            markdown.index(x) for x in order
        )
        assert "## Figures" not in markdown

    def test_local_figure_link_prefers_local_paths_for_existing_science_image_blocks(
        self,
    ) -> None:
        markdown = "\n\n".join(
            [
                "# Science Figure Example",
                "## Results",
                "Narrative paragraph before the figure.",
                "![Figure 1](https://www.science.org/images/figure-1.jpg)",
                "**Figure 1.** Caption body for the science figure.",
            ]
        )

        rewritten = rewrite_markdown_asset_links(
            markdown,
            [
                {
                    "kind": "figure",
                    "heading": "Figure 1",
                    "caption": "Caption body for the science figure.",
                    "source_url": "https://www.science.org/images/figure-1.jpg",
                    "path": "downloads/science-figure-1.png",
                    "section": "body",
                }
            ],
        )

        self.assertIn("![Figure 1](downloads/science-figure-1.png)", rewritten)
        self.assertNotIn(
            "![Figure 1](https://www.science.org/images/figure-1.jpg)", rewritten
        )

    def test_figure_url_replacement_keeps_list_image_and_caption_ownership(self):
        from tests.support.markdown_lists import ancestor, inline_text, markdown_tree

        markdown = "- First step.\n\n  ![Figure 6](remote.png)\n\n  **Figure 6.** Original caption.\n\n- Following step."
        rewritten = rewrite_markdown_asset_links(
            markdown,
            [
                {
                    "kind": "figure",
                    "heading": "Figure 6",
                    "source_url": "remote.png",
                    "path": "local.png",
                }
            ],
        )
        tree = markdown_tree(rewritten)
        items = tree.children[0].children
        self.assertEqual(len(items), 2)
        images = [n for n in tree.walk() if n.type == "image"]
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0].attrGet("src"), "local.png")
        self.assertIs(ancestor(images[0], "list_item"), items[0])
        self.assertIn("Original caption.", inline_text(items[0]))

    def test_local_figure_link_treats_fig_caption_as_existing_caption(
        self,
    ) -> None:
        markdown = "\n\n".join(
            [
                "# AIP Figure Example",
                "## Results",
                "Narrative paragraph cites Fig. 1 before the image.",
                "![Figure 1](https://aipp.silverchair-cdn.com/figure-1.jpeg)",
                "**FIG. 1.** Caption body for the AIP figure.",
            ]
        )

        rewritten = rewrite_markdown_asset_links(
            markdown,
            [
                {
                    "kind": "figure",
                    "heading": "FIG. 1. Caption body for the AIP figure.",
                    "caption": "FIG. 1. Caption body for the AIP figure.",
                    "url": "https://aipp.silverchair-cdn.com/figure-1.jpeg",
                    "path": "downloads/aip-figure-1.jpeg",
                    "section": "body",
                }
            ],
        )

        self.assertEqual(rewritten.count("![Figure 1](downloads/aip-figure-1.jpeg)"), 1)
        self.assertIn("**FIG. 1.** Caption body for the AIP figure.", rewritten)

    def test_a_caption_or_cross_reference_is_not_a_definition_of_a_downloaded_image(
        self,
    ):
        markdown = (
            "## Results\n\nFigures 2 and 3 report the results.\n\n"
            "**Figure 3.** Caption body.\n\n## References\n\nA title mentioning Figure 2."
        )
        figures = [
            {
                "kind": "figure",
                "heading": f"Figure {n}",
                "path": f"downloads/figure{n}.png",
                "section": "body",
            }
            for n in (2, 3)
        ]
        assert rewrite_markdown_asset_links(markdown, figures) == markdown

    def test_table_and_formula_images_do_not_consume_a_figure_or_a_caption(self):
        markdown = "\n\n".join(
            [
                "## Results",
                "![Table 1.](table-t1.jpg)",
                "![Extended Data Table 1](extended-table-1.jpg)",
                "![Supplementary Table 2](supplementary-table-2.jpg)",
                "![Formula](formula-m01.jpeg)",
                "![Figure 1](https://example.test/original.png)",
                "**Figure 1.** Caption body.",
                "Additional discussion cites Figure 1.",
            ]
        )
        assets = [
            {
                "kind": "figure",
                "heading": "Figure 1",
                "caption": "Caption body.",
                "url": "https://example.test/original.png",
                "path": "downloads/body-image.png",
                "section": "body",
            },
            {
                "kind": "figure",
                "heading": "Figure 1",
                "url": "https://example.test/other.png",
                "path": "downloads/unrelated.png",
            },
        ]
        assert rewrite_markdown_asset_links(markdown, assets) == markdown.replace(
            "https://example.test/original.png", "downloads/body-image.png"
        )

    def test_wiley_abbreviations_scenario_preserves_glossary_before_body(
        self,
    ) -> None:
        markdown, _ = extract_atypon_fixture_markdown(
            golden_criteria_scenario_asset(
                "wiley_abbreviations_trailing", "original.html"
            ),
            "https://onlinelibrary.wiley.com/doi/full/10.1111/wiley-abbrev-scenario",
            "wiley",
            "10.1111/wiley-abbrev-scenario",
        )

        self.assertIn("## 1 INTRODUCTION", markdown)
        self.assertIn("**TABLE 1.** Scenario table.", markdown)
        self.assertIn("## Abbreviations", markdown)
        self.assertIn("<tr><th>AI</th><td>artificial intelligence</td></tr>", markdown)
        self.assertIn("<tr><th>ML</th><td>machine learning</td></tr>", markdown)
        self.assertLess(
            markdown.index("## Abbreviations"), markdown.index("## 1 INTRODUCTION")
        )
        self.assertLess(
            markdown.index("## Abbreviations"), markdown.index("**TABLE 1.**")
        )

    def test_local_figure_link_ignores_cross_references_in_asset_captions(
        self,
    ) -> None:
        markdown = golden_criteria_scenario_asset(
            "inline_figure_link_rewrite", "article.md"
        ).read_text(encoding="utf-8")
        figure_assets = json.loads(
            golden_criteria_scenario_asset(
                "inline_figure_link_rewrite", "assets.json"
            ).read_text(encoding="utf-8")
        )

        rewritten = rewrite_markdown_asset_links(
            markdown,
            figure_assets,
        )

        self.assertEqual(
            rewritten.count("![Figure 1](downloads/pnas.example.fig01.jpeg)"), 1
        )
        self.assertEqual(
            rewritten.count("![Figure 4](downloads/pnas.example.fig04.jpeg)"), 1
        )
        self.assertNotIn("![Figure 1](downloads/pnas.example.fig04.jpeg)", rewritten)

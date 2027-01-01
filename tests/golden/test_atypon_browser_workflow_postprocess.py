from __future__ import annotations

import re
import unittest

from bs4 import BeautifulSoup

from tests.golden_criteria import golden_criteria_asset
from tests.support._browser_workflow_deps import extract_atypon_fixture_markdown
from tests.support.markdown_presentation import visible_markdown

WILEY_FULL_FIXTURE = golden_criteria_asset("10.1111/gcb.16414", "original.html")
WILEY_ABBREV_FIXTURE = golden_criteria_asset("10.1111/cas.16395", "original.html")
WILEY_METHODS_FIXTURE = golden_criteria_asset("10.1111/gcb.16455", "original.html")
PNAS_FULL_FIXTURE = golden_criteria_asset("10.1073/pnas.2406303121", "original.html")
PNAS_COMMENTARY_FIXTURE = golden_criteria_asset(
    "10.1073/pnas.2317456120", "commentary.html"
)
SCIENCE_FORMULA_FIXTURE = golden_criteria_asset(
    "10.1126/science.adp0212", "original.html"
)
SCIENCE_FRONTMATTER_FIXTURE = golden_criteria_asset(
    "10.1126/science.abp8622", "original.html"
)
SCIADV_ABF8021_FIXTURE = golden_criteria_asset(
    "10.1126/sciadv.abf8021", "original.html"
)
SCIADV_ABG9690_FIXTURE = golden_criteria_asset(
    "10.1126/sciadv.abg9690", "original.html"
)
SCIADV_ADM9732_FIXTURE = golden_criteria_asset(
    "10.1126/sciadv.adm9732", "original.html"
)


class AtyponBrowserWorkflowPostprocessTests(unittest.TestCase):
    def _assert_equation_blocks_are_normalized(
        self, markdown: str, source: BeautifulSoup
    ) -> None:
        labels = [
            s.get_text(strip=True) for s in source.select(".display-formula > .label")
        ]
        self.assertTrue(labels)
        seen = re.findall(r"^\*\*(.+?)\*\*\n\n\$\$\n", markdown, re.M)
        self.assertEqual([visible_markdown(number) for number in seen], labels)
        self.assertNotRegex(markdown, r"\$\$(?=[^\s\n])")

    def _assert_pnas_table_inline_semantics(self, markdown: str) -> None:
        self.assertIn("TCID<sub>50</sub>", markdown)
        self.assertIn("log<sub>10</sub> copies/mL", markdown)
        self.assertIn("delay of length *t<sub>d</sub>* days", markdown)
        self.assertIn("where *h*<sub>0</sub> is the baseline value", markdown)
        self.assertIn("and *σ<sub>h</sub>* is the exponential decay rate", markdown)
        self.assertIn("*β*(mL/FFU/d)", markdown)
        self.assertIn("8.3 × 10<sup>–4</sup> (22.2)", markdown)
        self.assertIn("*ρ*<sub>0</sub>(/d)", markdown)
        self.assertIn("*K<sub>ρ</sub>*(cells)", markdown)
        self.assertIn("*h*<sub>0</sub>", markdown)
        self.assertIn("*σ<sub>h</sub>*(/d)", markdown)
        self.assertNotIn("TCID50 of the virus", markdown)
        self.assertNotIn("3 log 10 copies/mL", markdown)
        self.assertNotIn("delay of length td days", markdown)
        self.assertNotIn("where h0 is the baseline value", markdown)
        self.assertNotIn("σh is the exponential decay rate", markdown)
        self.assertNotIn("10 –4", markdown)
        self.assertNotIn("ρ 0", markdown)
        self.assertNotIn("K ρ", markdown)
        self.assertNotIn("σ h", markdown)

    def test_wiley_real_fixture_filters_frontmatter_and_viewer_noise(self) -> None:
        markdown, _ = extract_atypon_fixture_markdown(
            WILEY_FULL_FIXTURE,
            "https://onlinelibrary.wiley.com/doi/full/10.1111/gcb.16414",
            "wiley",
            "10.1111/gcb.16414",
        )

        self.assertIn(
            "# Contrasting temperature effects on the velocity of early- versus late-stage vegetation green-up in the Northern Hemisphere",
            markdown,
        )
        self.assertIn("## Abstract", markdown)
        self.assertIn("## 1 INTRODUCTION", markdown)
        self.assertNotIn("Open in figure viewer", markdown)
        self.assertNotIn("PowerPoint", markdown)

    def test_wiley_real_fixture_preserves_abbreviations_before_numbered_sections(
        self,
    ) -> None:
        markdown, _ = extract_atypon_fixture_markdown(
            WILEY_ABBREV_FIXTURE,
            "https://onlinelibrary.wiley.com/doi/full/10.1111/cas.16395",
            "wiley",
            "10.1111/cas.16395",
        )

        self.assertIn("## 1 INTRODUCTION", markdown)
        self.assertIn("### Abbreviations", markdown)
        self.assertIn("- **AI** artificial intelligence\n", markdown)
        self.assertIn("- **LLM** large language model\n", markdown)
        self.assertIn(
            "**TABLE 1.** AI-SaMD approved as a medical device in the field of oncology in Japan (as of May 2024).",
            markdown,
        )
        self.assertLess(
            markdown.index("### Abbreviations"), markdown.index("## 1 INTRODUCTION")
        )
        self.assertLess(
            markdown.index("### Abbreviations"), markdown.index("**TABLE 1.**")
        )

    def test_wiley_real_fixture_keeps_methods_subcontent_in_body(self) -> None:
        markdown, _ = extract_atypon_fixture_markdown(
            WILEY_METHODS_FIXTURE,
            "https://onlinelibrary.wiley.com/doi/full/10.1111/gcb.16455",
            "wiley",
            "10.1111/gcb.16455",
        )

        self.assertIn("## 2 MATERIALS AND METHODS", markdown)
        self.assertIn("Workflow summary", markdown)
        self.assertIn("three main assessments", markdown)
        self.assertIn("## 3 RESULTS", markdown)
        self.assertNotIn("## Abbreviations", markdown)
        self.assertLess(
            markdown.index("## 2 MATERIALS AND METHODS"), markdown.index("## 3 RESULTS")
        )

    def test_pnas_real_fixture_keeps_significance_and_abstract_before_main_text(
        self,
    ) -> None:
        markdown, _ = extract_atypon_fixture_markdown(
            PNAS_FULL_FIXTURE,
            "https://www.pnas.org/doi/full/10.1073/pnas.2406303121",
            "pnas",
            "10.1073/pnas.2406303121",
        )

        self.assertIn("## Significance", markdown)
        self.assertIn("## Abstract", markdown)
        self.assertIn("## Main Text", markdown)
        self.assertIn("## Methods", markdown)
        self.assertLess(
            markdown.index("## Significance"), markdown.index("## Abstract")
        )
        self.assertLess(markdown.index("## Abstract"), markdown.index("## Main Text"))
        self.assertLess(markdown.index("## Main Text"), markdown.index("## Methods"))

    def test_pnas_real_fixture_preserves_figures_equations_and_heading_punctuation(
        self,
    ) -> None:
        markdown, _ = extract_atypon_fixture_markdown(
            PNAS_FULL_FIXTURE,
            "https://www.pnas.org/doi/full/10.1073/pnas.2406303121",
            "pnas",
            "10.1073/pnas.2406303121",
        )

        source = BeautifulSoup(PNAS_FULL_FIXTURE.read_bytes(), "lxml")
        headings = [
            h.get_text(" ", strip=True) for h in source.select("#bodymatter h3")
        ]
        for heading in [
            "Data.",
            "The Relationship between Total and Infectious Virus.",
        ]:
            self.assertIn(heading, headings)
            self.assertIn(f"### {heading}\n", markdown)
        self.assertEqual(
            [
                s.get_text(strip=True)
                for s in source.select(".display-formula > .label")
            ][:2],
            ["[1]", "[2]"],
        )
        self.assertIn("$$", markdown)
        self.assertIn("![Figure 1](", markdown)
        self.assertIn("**Fig. 1.**", markdown)
        self._assert_equation_blocks_are_normalized(markdown, source)
        self.assertNotIn(
            "$$Previously published data were used for this work", markdown
        )

    def test_pnas_real_fixture_renders_table_and_inline_cell_formatting(self) -> None:
        markdown, _ = extract_atypon_fixture_markdown(
            PNAS_FULL_FIXTURE,
            "https://www.pnas.org/doi/full/10.1073/pnas.2406303121",
            "pnas",
            "10.1073/pnas.2406303121",
        )

        self.assertIn(
            "**Table 1.**\n\nEstimated population parameters for the DDRCM with humoral immune response",
            markdown,
        )
        self._assert_pnas_table_inline_semantics(markdown)

    def test_pnas_real_commentary_keeps_headingless_body_flat(self) -> None:
        markdown, _ = extract_atypon_fixture_markdown(
            PNAS_COMMENTARY_FIXTURE,
            "https://www.pnas.org/doi/full/10.1073/pnas.2317456120",
            "pnas",
            "10.1073/pnas.2317456120",
            title="Amazon deforestation implications in local/regional climate change",
        )

        self.assertIn(
            "# Amazon deforestation implications in local/regional climate change",
            markdown,
        )
        self.assertNotIn(
            "## Amazon deforestation implications in local/regional climate change",
            markdown,
        )
        self.assertNotIn("## Full Text", markdown)
        self.assertNotIn("## Abstract", markdown)

    def test_science_real_fixture_keeps_formula_and_figure_caption_spacing(
        self,
    ) -> None:
        markdown, _ = extract_atypon_fixture_markdown(
            SCIENCE_FORMULA_FIXTURE,
            "https://www.science.org/doi/full/10.1126/science.adp0212",
            "science",
            "10.1126/science.adp0212",
        )

        self._assert_equation_blocks_are_normalized(
            markdown, BeautifulSoup(SCIENCE_FORMULA_FIXTURE.read_bytes(), "lxml")
        )
        self.assertRegex(markdown, r"\*\*\(1\)\*\*\n\n\$\$\n\\sigma P")
        self.assertRegex(markdown, r"\n\$\$\n\nwhere \*P\* is precipitation")
        self.assertIn(
            visible_markdown(
                "**Fig. 2**. Regional change in daily precipitation variability from 1900 to 2020. Time series"
            ),
            visible_markdown(markdown),
        )
        self.assertNotIn("$$where *P* is precipitation", markdown)
        self.assertNotIn("2020.Time series", markdown)

    def test_shared_equation_normalization_handles_real_science_and_pnas_fixtures(
        self,
    ) -> None:
        fixture_specs = (
            (
                "10.1126/sciadv.abf8021",
                SCIADV_ABF8021_FIXTURE,
                "science",
                "https://www.science.org/doi/full/10.1126/sciadv.abf8021",
            ),
            (
                "10.1126/sciadv.abg9690",
                SCIADV_ABG9690_FIXTURE,
                "science",
                "https://www.science.org/doi/full/10.1126/sciadv.abg9690",
            ),
            (
                "10.1126/sciadv.adm9732",
                SCIADV_ADM9732_FIXTURE,
                "science",
                "https://www.science.org/doi/full/10.1126/sciadv.adm9732",
            ),
            (
                "10.1073/pnas.2406303121",
                PNAS_FULL_FIXTURE,
                "pnas",
                "https://www.pnas.org/doi/full/10.1073/pnas.2406303121",
            ),
        )

        for doi, fixture_path, publisher, source_url in fixture_specs:
            with self.subTest(doi=doi):
                markdown, _ = extract_atypon_fixture_markdown(
                    fixture_path,
                    source_url,
                    publisher,
                    doi,
                )

                self._assert_equation_blocks_are_normalized(
                    markdown, BeautifulSoup(fixture_path.read_bytes(), "lxml")
                )

    def test_science_real_frontmatter_fixture_preserves_structured_summaries_and_main_text(
        self,
    ) -> None:
        markdown, _ = extract_atypon_fixture_markdown(
            SCIENCE_FRONTMATTER_FIXTURE,
            "https://www.science.org/doi/full/10.1126/science.abp8622",
            "science",
            "10.1126/science.abp8622",
        )

        self.assertIn(
            visible_markdown("# The drivers and impacts of Amazon forest degradation"),
            visible_markdown(markdown),
        )
        self.assertIn(
            visible_markdown("## Losing the Amazon"), visible_markdown(markdown)
        )
        self.assertIn(
            visible_markdown("## Structured Abstract"), visible_markdown(markdown)
        )
        self.assertIn(visible_markdown("## Abstract"), visible_markdown(markdown))
        self.assertIn(visible_markdown("## Main Text"), visible_markdown(markdown))
        self.assertIn(
            visible_markdown("Policies to tackle degradation"),
            visible_markdown(markdown),
        )
        self.assertIn(visible_markdown("log<sub>10</sub>"), visible_markdown(markdown))
        self.assertIn(visible_markdown("CO<sub>2</sub>"), visible_markdown(markdown))
        self.assertIn(
            visible_markdown("**Box 1.** Defining Amazonia’s degradation regime."),
            visible_markdown(markdown),
        )
        self.assertIn(
            visible_markdown(
                "**Co-occurrence:** The incidence of different forms of disturbance"
            ),
            visible_markdown(markdown),
        )
        self.assertNotIn("**Figure 2.** Box 1.", markdown)
        self.assertEqual(markdown.count("![Figure 2]("), 1)
        source = BeautifulSoup(SCIENCE_FRONTMATTER_FIXTURE.read_bytes(), "lxml")
        caption = source.select_one("figure#F2 > figcaption > .caption")
        label = caption.select_one(".heading").get_text()
        punctuation, title = caption.get_text().removeprefix(label).split(" ", 1)
        self.assertEqual(label + punctuation, "Fig. 2.")
        self.assertEqual(markdown.count(f"**{label}{punctuation}** {title}"), 1)
        self.assertLess(
            markdown.index("## Losing the Amazon"),
            markdown.index("## Structured Abstract"),
        )
        self.assertLess(
            markdown.index("## Structured Abstract"), markdown.index("## Abstract")
        )
        self.assertLess(markdown.index("## Abstract"), markdown.index("## Main Text"))

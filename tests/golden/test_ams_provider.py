from __future__ import annotations

import re
import tempfile
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from paper_fetch.extraction.html.assets.media import image_binding, image_tier
from paper_fetch.providers.ams import AmsClient
from paper_fetch.providers.atypon_browser_workflow.markdown import (
    extract_atypon_browser_workflow_markdown,
)
from tests.golden_criteria import golden_criteria_asset, golden_criteria_sample_for_doi
from tests.support._atypon_browser_workflow_provider_support import (
    AtyponBrowserWorkflowProviderTestCase,
)
from tests.support.captured_images import download_captured_images
from tests.support.markdown_presentation import visible_markdown
from tests.support.test_evidence import evidence_cache as cache

AMS_DOI = "10.1175/jcli-d-23-0738.1"
AMS_LANDING_URL = (
    "https://journals.ametsoc.org/view/journals/clim/37/24/JCLI-D-23-0738.1.xml"
)
AMS_PDF_URL = (
    "https://journals.ametsoc.org/downloadpdf/journals/clim/37/24/JCLI-D-23-0738.1.xml"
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


def _equation_labels(markdown: str) -> list[str]:
    return re.findall(r"^\*\*\(([0-9]+[A-Za-z]?)\)\*\*$", markdown, re.MULTILINE)


@cache
def _extract_fixture_markdown(doi: str) -> tuple[str, dict[str, object]]:
    return extract_atypon_browser_workflow_markdown(
        _fixture_html(doi),
        _fixture_source_url(doi),
        "ams",
        metadata=_fixture_metadata(doi),
    )


def _article(doi: str, assets=None):
    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
    from paper_fetch.runtime import RuntimeContext

    source = _fixture_html(doi)
    metadata = _fixture_metadata(doi)
    raw = RawFulltextPayload(
        "ams",
        ProviderContent(
            route_kind="html",
            source_url=_fixture_source_url(doi),
            content_type="text/html",
            body=source.encode(),
            merged_metadata=metadata,
        ),
    )
    client = AmsClient(None, {})
    with RuntimeContext(env={}, asset_profile="body") as context:
        raw = client.ensure_html_markdown(raw, metadata, context=context)
        return client.to_article_model(
            metadata, raw, downloaded_assets=assets, context=context
        )


class AmsProviderTests(AtyponBrowserWorkflowProviderTestCase):
    def test_ams_fixture_extracts_mixed_tiff_and_eps_download_figure_sources(
        self,
    ) -> None:
        doi = "10.1175/jamc-d-24-0048.1"
        assets = _extract_fixture_markdown(doi)[1]["extracted_assets"]
        figures = [asset for asset in assets if asset.get("kind") == "figure"]

        figure1 = next(
            asset
            for asset in figures
            if str(asset.get("full_size_url", "")).endswith("-f1.jpg")
        )
        figure2 = next(
            asset
            for asset in figures
            if str(asset.get("full_size_url", "")).endswith("-f2.jpg")
        )

        self.assertTrue(str(figure1.get("download_url", "")).endswith("-f1.tif"))
        self.assertEqual(figure1.get("source_asset_format"), "tiff")
        self.assertTrue(str(figure2.get("download_url", "")).endswith("-f2.eps"))
        self.assertEqual(figure2.get("source_asset_format"), "eps")
        for figure in (figure1, figure2):
            original = figure["download_url"]
            self.assertEqual(image_binding(figure, doi), "verified")
            self.assertEqual(image_tier(figure, original, original), "full_size")

    def test_fulltext_tab_correspondence_and_significance_keep_source_order(
        self,
    ) -> None:
        from tests.golden_corpus import golden_corpus_fixture_for_doi
        from tests.support.replay import (
            build_article_from_fixture,
            persisted_fixture_markdown,
        )

        fixture = golden_corpus_fixture_for_doi("10.1175/aies-d-23-0093.1")
        soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
        tab = soup.select_one(".container-fulltext-display")
        abstract_headings = [
            h.get_text(" ", strip=True)
            for h in tab.select("section.abstract :is(h2,h3)")
        ]
        email = tab.select_one("contributor-notes a[href^=mailto]")["href"]
        article = build_article_from_fixture(fixture)
        markdown = persisted_fixture_markdown(fixture, article)
        self.assertEqual(
            [s.heading for s in article.sections if s.kind == "abstract"],
            abstract_headings,
        )
        self.assertEqual(markdown.count(email), 1)
        self.assertLess(markdown.index(abstract_headings[-1]), markdown.index(email))
        first_body = tab.select_one("#articleBody .section > h2").get_text(
            " ", strip=True
        )
        self.assertLess(markdown.index(email), markdown.index(first_body))
        self.assertIsNotNone(tab.select_one(".citationActions"))
        self.assertNotIn("Google Scholar", markdown)
        self.assertIsNotNone(tab.select_one("contributor-notes #n101"))
        self.assertNotIn("This published article is licensed", markdown)

    def test_ams_bams_fixture_keeps_late_body_sections(self) -> None:
        """ """
        doi = "10.1175/bams-d-24-0223.1"
        markdown, extraction = _extract_fixture_markdown(doi)

        for expected in (
            "## 2. The history of WAVEWATCH III",
            "## 3. From open source to open science",
            "## 6. Lessons learned",
            "## Acknowledgments",
            "## Data availability statement",
        ):
            self.assertIn(expected, markdown)

        self.assertIn("## Footnotes", markdown)
        self.assertRegex(markdown, r"<sup>\[1\]\([^)]+\)</sup>.*https://www.top500.org")
        self.assertRegex(
            markdown,
            r"<sup>\[16\]\([^)]+\)</sup> The preference of open-source licensing",
        )
        self.assertLess(
            markdown.index("## 2. The history of WAVEWATCH III"),
            markdown.index("## 6. Lessons learned"),
        )
        self.assertLess(
            markdown.index("## Footnotes"), markdown.index("## Acknowledgments")
        )
        self.assertLess(
            markdown.index("## Acknowledgments"),
            markdown.index("## Data availability statement"),
        )
        self.assertNotIn("\n\nhttps://www.top500.org.\n\n", markdown)
        self.assertNotIn("\n\nhttps://git-scm.com/docs.\n\n", markdown)
        self.assertNotIn("Fig .", markdown)
        self.assertNotIn("<sup><sup>", markdown)
        source = BeautifulSoup(_fixture_html(doi), "lxml")
        self.assertEqual(
            markdown.count("<sup>,</sup>"),
            sum(
                n.get_text(strip=True) == "," for n in source.select("#articleBody sup")
            ),
        )

        article = _article(doi)
        rendered = article.to_ai_markdown(max_tokens="full_text")

        self.assertIn("## Acknowledgments", rendered)
        self.assertIn("## Data availability statement", rendered)
        self.assertIn("## Footnotes", rendered)
        footnotes = next(s for s in article.sections if s.heading == "Footnotes")
        raw = BeautifulSoup(_fixture_html(doi), "lxml")
        self.assertIs(
            raw.select_one(footnotes.source_selector), raw.select_one(".footnoteGroup")
        )
        self.assertIn(
            "data_availability",
            {
                section.kind
                for section in article.sections
                if section.heading == "Data availability statement."
            },
        )

    def test_ams_table_images_are_extracted_and_rendered_inline(self) -> None:
        cases = (
            (
                "10.1175/jamc-d-24-0048.1",
                "/view/journals/apme/63/12/full-JAMC-D-24-0048.1-t1.jpg",
            ),
            (
                "10.1175/waf-d-24-0019.1",
                "/view/journals/wefo/39/12/full-WAF-D-24-0019.1-t1.jpg",
            ),
            (
                "10.1175/jpo-d-23-0234.1",
                "/view/journals/phoc/54/12/full-JPO-D-23-0234.1-t1.jpg",
            ),
            (
                "10.1175/jtech-d-24-0028.1",
                "/view/journals/atot/41/12/full-JTECH-D-24-0028.1-t1.jpg",
            ),
        )
        for doi, full_size_path in cases:
            with self.subTest(doi=doi):
                soup = BeautifulSoup(_fixture_html(doi), "lxml")
                self.assertIsNotNone(
                    soup.select_one(
                        f'.tableWrap img[data-image-src="{full_size_path}"], '
                        f'.tableWrap a[href="{full_size_path}"]'
                    )
                )
                full_size_url = urljoin(_fixture_source_url(doi), full_size_path)
                markdown, _ = _extract_fixture_markdown(doi)
                assets = _extract_fixture_markdown(doi)[1]["extracted_assets"]
                table_assets = [
                    asset for asset in assets if asset.get("kind") == "table"
                ]

                self.assertTrue(table_assets)
                self.assertTrue(
                    any(full_size_url == asset.get("url") for asset in table_assets)
                )
                self.assertIn("**Table 1.**", markdown)
                self.assertIn(f"![Table 1]({full_size_url})", markdown)
                self.assertLess(
                    markdown.index("**Table 1.**"),
                    markdown.index(f"![Table 1]({full_size_url})"),
                )

    def test_ams_aies_table_image_is_not_rewritten_to_next_figure(self) -> None:
        doi = "10.1175/aies-d-23-0093.1"
        markdown, _ = _extract_fixture_markdown(doi)
        table_path = "/view/journals/aies/3/4/full-AIES-D-23-0093.1-t1.jpg"
        soup = BeautifulSoup(_fixture_html(doi), "lxml")
        self.assertIsNotNone(
            soup.select_one(
                f'.tableWrap img[data-image-src="{table_path}"], '
                f'.tableWrap a[href="{table_path}"]'
            )
        )
        table_image = f"![Table 1]({urljoin(_fixture_source_url(doi), table_path)})"
        figure2_image = (
            "![Figure 2](https://journals.ametsoc.org/view/journals/aies/3/4/"
            "full-AIES-D-23-0093.1-f2.jpg)"
        )

        table_image_blocks = [
            block for block in markdown.split("\n\n") if block.startswith("![Table 1](")
        ]
        figure2_image_blocks = [
            block
            for block in markdown.split("\n\n")
            if "full-AIES-D-23-0093.1-f2.jpg" in block
        ]

        self.assertEqual(table_image_blocks, [table_image])
        self.assertEqual(figure2_image_blocks, [figure2_image])
        self.assertLess(markdown.index("**Table 1.**"), markdown.index(table_image))
        self.assertLess(markdown.index(table_image), markdown.index(figure2_image))
        self.assertLess(markdown.index(figure2_image), markdown.index("\nFig. 2.\n"))

    def test_ams_figures_are_inline_with_complete_caption_without_chrome(self) -> None:
        markdown, _ = _extract_fixture_markdown("10.1175/jamc-d-24-0048.1")
        image = (
            "![Figure 2](https://journals.ametsoc.org/view/journals/apme/63/12/"
            "full-JAMC-D-24-0048.1-f2.jpg)"
        )
        caption = "Fig. 2.\n\nU-Net model architecture is shown here."

        self.assertIn(image, markdown)
        self.assertIn(caption, markdown)
        self.assertLess(markdown.index(image), markdown.index(caption))
        self.assertEqual(markdown.count(image), 1)
        self.assertEqual(markdown.count("\nFig. 2.\n"), 1)
        for noise in ("Fig .", "Download Figure", "View Full Size", "PowerPoint"):
            self.assertNotIn(noise, markdown)
        self.assertNotIn("\n## Figures\n", markdown)

    def test_ams_formula_cleanup_removes_mathjax_fallback_noise(self) -> None:
        markdown, _ = _extract_fixture_markdown("10.1175/waf-d-24-0019.1")
        jamc_markdown, _ = _extract_fixture_markdown("10.1175/jamc-d-24-0048.1")

        self.assertIn("\\text{YJ}", markdown)
        self.assertIn("\\text{BLPW}", jamc_markdown)
        self.assertNotIn("**(1)**\n\nwhere", jamc_markdown)
        for noise in (
            "YJ(x;λ)=",
            "ifλ",
            "MathJax",
            "MJXc",
            "<sup><sup>",
            "<sub><sub>",
            "Fig .",
            "Table .",
        ):
            self.assertNotIn(noise, markdown)

    def test_ams_numbered_display_equations_use_source_labels_only(self) -> None:
        cases = (
            (
                "10.1175/jpo-d-23-0234.1",
                [
                    "1",
                    "2",
                    "3",
                    "4",
                    "5",
                    "6",
                    "7a",
                    "7b",
                    "7c",
                    "7d",
                    "7e",
                    "8",
                    "9a",
                    "9b",
                    "9c",
                    "9d",
                    "10",
                    "11",
                    "12",
                    "13a",
                    "13b",
                    "14",
                    "15",
                    "16",
                    "17",
                    "18",
                ],
            ),
            (
                "10.1175/waf-d-24-0019.1",
                ["1", "2", "3", "4", "5"],
            ),
        )
        for doi, expected_labels in cases:
            with self.subTest(doi=doi):
                markdown, _ = _extract_fixture_markdown(doi)
                labels = _equation_labels(markdown)

                self.assertEqual(labels, expected_labels)
                self.assertEqual(len(labels), len(set(labels)))

        jpo_markdown, _ = _extract_fixture_markdown("10.1175/jpo-d-23-0234.1")
        self.assertEqual(jpo_markdown.count("**(1)**"), 1)
        self.assertEqual(jpo_markdown.count("**(14)**"), 1)
        self.assertEqual(jpo_markdown.count("**(15)**"), 1)

    def test_ams_aies_fixture_preserves_inline_mathml_formulas(self) -> None:
        markdown, _ = _extract_fixture_markdown("10.1175/aies-d-23-0093.1")

        for noise in (
            "by predicting.",
            "Here,.",
            "denoted as,",
            "climatology:,",
            "(*μ*<sub>n</sub>,)",
            "νn",
            "αn",
            "βn",
            "γn",
            "<sub>n</sub><sub>,",
        ):
            self.assertNotIn(noise, markdown)

        self.assertRegex(markdown, r"by predicting \$\\hat\{\\mathbf\{p\}\}")
        self.assertIn("Here, $S \\equiv", markdown)
        self.assertTrue(
            any(
                candidate in markdown
                for candidate in (
                    "denoted as $p(\\mu_{n}, \\sigma_{n}^{2}",
                    "denoted as $p{({\\mu_{n},\\sigma_{n}^{2}",
                    "denoted as $p(\\mu_{n},\\sigma_{n}^{2}",
                )
            )
        )
        self.assertIn("(*μ<sub>n</sub>*, $\\sigma_{n}^{2}$)", markdown)
        self.assertIn("climatology: $\\text{BSS}", markdown)
        self.assertIn("*ν<sub>n</sub>* > 0", markdown)
        self.assertIn("*α<sub>n</sub>*<sub>,1</sub>", markdown)

    def test_ams_caption_inline_markup_is_preserved(self) -> None:
        cases = (
            (
                "10.1175/aies-d-23-0093.1",
                ("σ 2",),
                ("Gaussian (*μ*, *σ*<sup>2</sup>)",),
            ),
            (
                "10.1175/jpo-d-23-0234.1",
                ("γ 1", "A N", "ϕ ON", "ϕ 2", "</sub>(blue)"),
                (
                    "*γ*<sub>1</sub>",
                    "*A<sub>N</sub>*",
                    "***ϕ***<sub>ON</sub>",
                    (
                        "$\\overset{\\cdot}{q}(q, \\phi_{2})$ (blue)",
                        "$\\overset{\\cdot}{q}(q,\\phi_{2})$ (blue)",
                        "$\\overset{˙}{q}{({q,\\phi_{2}})}$ (blue)",
                    ),
                    "***ϕ***<sub>OFF</sub> (blue)",
                ),
            ),
            (
                "10.1175/waf-d-24-0019.1",
                ("α 3 and β 3",),
                ("*α*<sub>3</sub> and *β*<sub>3</sub>",),
            ),
            (
                "10.1175/jtech-d-24-0028.1",
                ("m s −1", "m s -1"),
                ("m s<sup>−1</sup>", "W m<sup>−2</sup>"),
            ),
        )
        for doi, forbidden_values, expected_values in cases:
            with self.subTest(doi=doi):
                markdown, _ = _extract_fixture_markdown(doi)
                for forbidden in forbidden_values:
                    self.assertNotIn(forbidden, markdown)
                for expected in expected_values:
                    if isinstance(expected, tuple):
                        self.assertTrue(
                            any(candidate in markdown for candidate in expected)
                        )
                    else:
                        self.assertIn(
                            visible_markdown(expected), visible_markdown(markdown)
                        )

    def test_ams_inline_renderer_preserves_body_subscripts_and_spacing(self) -> None:
        cases = (
            (
                "10.1175/waf-d-24-0019.1",
                "</sub>(see appendix",
                "*β*<sub>3</sub> (see appendix B)",
            ),
            (
                "10.1175/jamc-d-24-0048.1",
                "</sub>(low-level",
                "*T<sub>b</sub>* (low-level water vapor channel)",
            ),
            (
                "10.1175/mwr-d-24-0060.1",
                "</sub>(Kumjian",
                "*Z*<sub>DR</sub> (Kumjian et al. 2014)",
            ),
        )
        for doi, forbidden, expected in cases:
            with self.subTest(doi=doi):
                markdown, _ = _extract_fixture_markdown(doi)

                self.assertNotIn(forbidden, markdown)
                self.assertIn(visible_markdown(expected), visible_markdown(markdown))

    def test_ams_inline_spacing_repairs_prose_parentheses_conservatively(self) -> None:
        """ """
        jpo_markdown, _ = _extract_fixture_markdown("10.1175/jpo-d-23-0234.1")
        mwr_markdown, _ = _extract_fixture_markdown("10.1175/mwr-d-24-0060.1")

        for forbidden in (
            "</sub>(i.e.",
            "</sub>(and therefore",
            "</sub>(Fig.",
            "</sub>(Reimel",
            "*qϕ* <sub>2</sub>",
        ):
            self.assertNotIn(forbidden, jpo_markdown)
            self.assertNotIn(forbidden, mwr_markdown)

        self.assertIn(
            visible_markdown("*ϕ*<sub>3</sub> (i.e., *S<sub>S</sub>*)"),
            visible_markdown(jpo_markdown),
        )
        self.assertIn(
            visible_markdown("*qϕ*<sub>2</sub>"), visible_markdown(jpo_markdown)
        )
        self.assertIn(
            visible_markdown("*K*<sub>DP</sub> (and therefore lightning)"),
            visible_markdown(mwr_markdown),
        )
        self.assertIn(
            visible_markdown("*K*<sub>DP</sub> (Fig. 7b)"),
            visible_markdown(mwr_markdown),
        )
        self.assertIn(
            visible_markdown("*K*<sub>DP</sub> (Reimel and Kumjian 2021)"),
            visible_markdown(mwr_markdown),
        )
        self.assertIn(
            visible_markdown("10<sup>−5</sup>"), visible_markdown(mwr_markdown)
        )
        self.assertIn(
            visible_markdown("*K*<sub>DP</sub>"), visible_markdown(mwr_markdown)
        )

        from paper_fetch.extraction.rich_text import read_blocks, source_ref
        from paper_fetch.models.segments import segment_text

        source = BeautifulSoup(
            "<p><i>Z</i><sub>H</sub> (Montazeri et al. 2025) and <i>f</i><sub>n</sub>(x).</p>",
            "lxml",
        )
        [block] = read_blocks(source.p, source_ref(source.p, "paragraph"))
        self.assertEqual(
            segment_text(block),
            "*Z*<sub>H</sub> (Montazeri et al. 2025) and *f*<sub>n</sub>(x).",
        )

        for doi in ("10.1175/jpo-d-23-0234.1", "10.1175/mwr-d-24-0060.1"):
            article = _article(doi)
            rendered = article.to_ai_markdown(max_tokens="full_text")
            for forbidden in (
                "</sub>(i.e.",
                "</sub>(and therefore",
                "</sub>(Fig.",
                "</sub>(Reimel",
                "*qϕ* <sub>2</sub>",
            ):
                self.assertNotIn(forbidden, rendered)

    def test_ams_data_availability_stays_before_appendix(self) -> None:
        for doi in ("10.1175/jpo-d-23-0234.1", "10.1175/waf-d-24-0019.1"):
            with self.subTest(doi=doi):
                markdown, extraction = _extract_fixture_markdown(doi)

                self.assertLess(
                    markdown.index("## Acknowledgments"),
                    markdown.index("## Data availability statement"),
                )
                self.assertLess(
                    markdown.index("## Data availability statement"),
                    markdown.index("## APPENDIX"),
                )
                article = _article(doi)
                rendered = article.to_ai_markdown(max_tokens="full_text")
                self.assertLess(
                    rendered.index("## Acknowledgments"),
                    rendered.index("## Data availability statement"),
                )
                self.assertLess(
                    rendered.index("## Data availability statement"),
                    rendered.index("## APPENDIX"),
                )

    def test_ams_downloaded_inline_figure_and_table_assets_do_not_repeat_at_tail(
        self,
    ) -> None:
        doi = "10.1175/jamc-d-24-0048.1"
        markdown, extraction = _extract_fixture_markdown(doi)
        assets = _extract_fixture_markdown(doi)[1]["extracted_assets"]
        selected = [
            asset
            for asset in assets
            if any(
                token in asset.get("url", "")
                for token in (
                    "full-JAMC-D-24-0048.1-f2.jpg",
                    "full-JAMC-D-24-0048.1-t1.jpg",
                )
            )
        ]
        self.assertEqual(len(selected), 2)
        tmpdir = self.enterContext(tempfile.TemporaryDirectory())
        downloaded_assets = download_captured_images(doi, selected, Path(tmpdir))

        article = _article(doi, downloaded_assets)
        rendered = article.to_ai_markdown(asset_profile="body", max_tokens="full_text")

        for asset in downloaded_assets:
            label = "Figure 2" if asset["url"].endswith("-f2.jpg") else "Table 1"
            self.assertIn(f"![{label}]({asset['path']})", rendered)
            self.assertEqual(rendered.count(f"]({asset['path']})"), 1)
        self.assertNotIn("\n## Figures\n", rendered)
        self.assertNotIn("\n## Tables\n", rendered)


def test_ams_inline_supplements_are_scoped_to_parent_and_deduplicated() -> None:
    from paper_fetch.providers.supplementary import _html_assets, _material_inputs

    assets = _extract_fixture_markdown(AMS_DOI)[1]["extracted_assets"]
    found = [a for a in assets if a["kind"] == "supplementary"]
    assert len(found) == 1
    assert found[0]["url"].endswith("10.1175_JCLI-D-23-0738.s1.pdf")
    url = found[0]["url"]
    rejected = [
        url.replace("JCLI-D-23-0738.1.xml", "JCLI-D-23-9999.1.xml"),
        url.replace("journals.ametsoc.org", "example.org"),
        AMS_PDF_URL,
        "javascript:;",
    ]
    inputs = _material_inputs(
        "".join(f'<a href="{href}">Supplementary material</a>' for href in rejected),
        AMS_LANDING_URL,
    )
    assert _html_assets(inputs, "ams") == ([], [])


def test_numbered_research_steps_keep_labels_and_stay_in_body(tmp_path):
    from dataclasses import replace

    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import (
        build_article_from_fixture,
        golden_corpus_fixture_for_doi,
    )

    fixture = golden_corpus_fixture_for_doi("10.1175/bams-d-24-0223.1")
    doc = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    ordered = next(
        group
        for group in doc.select("#articleBody ol.label-provided")
        if group.select_one("li > span.mr-1").get_text(strip=True) == "1)"
    )
    lines = [li.get_text(" ", strip=True) for li in ordered.select(":scope > li")]
    assert len(lines) == 8
    reference_count = len(doc.select(".refSection .reference > p.citationText"))
    assert reference_count > 0

    def verify(source, steps):
        article = article_from_payload(build_article_from_fixture(source).to_dict())
        assert len(article.references) == reference_count
        [section] = [s for s in article.sections if steps[0] in s.text]
        assert section.kind == "body"
        for refs in ("all", "none"):
            output = article.to_ai_markdown(include_refs=refs, max_tokens="full_text")
            assert output.count("\n".join(steps)) == 1
        return section

    verify(fixture, lines)
    wrapper = doc.new_tag(
        "section", attrs={"data-title": "References", "id": "research-steps"}
    )
    ordered.wrap(wrapper)
    headline = doc.new_tag("h3")
    headline.string = "References"
    wrapper.insert(0, headline)
    # A literal initial in the first step is part of its prose.
    ordered.select_one("li > span + span").insert(0, "I. ")
    lines[0] = lines[0].replace("1) ", "1) I. ", 1)
    path = tmp_path / "article.html"
    path.write_text(str(doc))
    binding = dict(
        fixture.baseline_input,
        path=str(path),
        source_url=fixture.source_url,
        route_kind=fixture.route_kind,
    )
    section = verify(
        replace(fixture, sample=dict(fixture.sample, baseline_input=binding)), lines
    )
    assert section.heading == "References"


def test_author_affiliations_keep_popup_owner_and_exclude_search_controls():
    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import build_article_from_fixture

    fixture = golden_corpus_fixture_for_doi("10.1175/aies-d-23-0093.1")
    doc = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    header = doc.select_one("#mainContent .type-index-card:has(h1)")
    cards = header.select(".contributor-details-block > .contributor-details-pop-up")
    assert len(cards) == 16
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    output = article.to_ai_markdown(include_refs="none", max_tokens="full_text")
    previous = 0
    for card in cards:
        name = card.select_one(".contributor-details-pop-up-name").get_text(strip=True)
        field = card.select_one(".contributor-details-pop-up-affiliation")
        # The article's address precedes the search prompt in this capture.
        raw = field.get_text("", strip=False).split("Search for other papers by", 1)[0]
        address = " ".join(raw.split())
        [note] = [s for s in article.sections if s.source_selector == "#" + card["id"]]
        assert note.kind == "front_matter"
        assert note.text.split("\n\n")[0] == f"**{name}**"
        actual = " ".join(note.text.split("\n\n")[1].replace("<br>", " ").split())
        assert actual == address
        assert output.count(note.text) == 1
        previous = output.index(note.text, previous) + len(note.text)
    assert previous < output.index("## Abstract")
    assert "Search for other papers by" not in output
    assert "scholar.google.com/scholar?" not in output


def test_ams_full_size_popovers_keep_object_notes_and_links(tmp_path):
    from dataclasses import replace

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.markdown import iter_markdown_images
    from tests.golden_corpus import (
        build_article_from_fixture,
        golden_corpus_fixture_for_doi,
    )

    fixture = golden_corpus_fixture_for_doi("10.1175/bams-d-24-0270.1")
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    cases = []
    for kind, selector in (("figure", "figure"), ("table", ".tableWrap")):
        owner = source.select_one(f"#articleBody {selector}")
        popovers = owner.select(".image-wrapper > [data-popover], pf-box")
        assert len(popovers) == 2
        urls = {urljoin(fixture.source_url, v.img["data-image-src"]) for v in popovers}
        [image_url] = urls
        notes = []
        for i, popover in enumerate(popovers, 1):
            title = f"Additional {kind} observation {i}."
            link = source.new_tag(
                "a", href=f"https://example.org/full-observations/{kind}/{i}"
            )
            link.string = title
            p = source.new_tag("p")
            p.append(link)
            popover.append(p)
            notes.append((title, link["href"]))
        cases.append((image_url, notes))
        if kind == "figure":
            extra_image = urljoin(image_url, "additional-panel.jpg")
            popovers[0].append(
                source.new_tag("img", src=extra_image, alt="Additional panel")
            )

    path = tmp_path / "variant.html"
    path.write_text(str(source))
    binding = dict(fixture.baseline_input, path=str(path))
    variant = replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
    model = article_from_payload(build_article_from_fixture(variant).to_dict())
    markdown = model.to_ai_markdown(max_tokens="full_text", asset_profile="body")
    assets = model.object_registry.asset_rows()
    [extra] = [a for a in assets if a.get("url") == extra_image]
    assert "download_url" not in extra
    [primary] = [a for a in assets if a.get("url") == cases[0][0]]
    assert primary["download_url"].endswith("-f1.tif")
    assert (
        sum(image.url == extra_image for image in iter_markdown_images(markdown)) == 1
    )
    for url, notes in cases:
        [section] = [s for s in model.sections if notes[0][0] in s.text]
        assert section.kind == "body"
        assert (
            sum(image.url == url for image in iter_markdown_images(section.text)) == 1
        )
        cursor = section.text.index(url)
        for title, href in notes:
            assert section.text.count(title) == markdown.count(title) == 1
            assert markdown.count(f"]({href})") == 1
            cursor = section.text.index(title, cursor) + len(title)


def test_keyword_panel_retains_linked_research_note(tmp_path):
    from dataclasses import replace

    from tests.golden_corpus import (
        build_article_from_fixture,
        golden_corpus_fixture_for_doi,
    )

    fixture = golden_corpus_fixture_for_doi(AMS_DOI)
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    group = source.select_one("#articleBody > .keywords")
    expected = [a.get_text(strip=True) for a in group.select(":scope > a")]
    target = "https://example.org/fire-weather-glossary"
    note = source.new_tag("a", href=target)
    note.string = "Definitions for the regional indices"
    group.append(note)
    path = tmp_path / "original.html"
    path.write_text(str(source))
    article = build_article_from_fixture(
        replace(
            fixture,
            sample=dict(
                fixture.sample,
                baseline_input=dict(fixture.baseline_input, path=str(path)),
            ),
        )
    )
    assert article.metadata.keywords == expected
    (retained,) = [s for s in article.sections if target in s.text]
    assert retained.kind == "front_matter"
    text = article.to_ai_markdown(asset_profile="all", max_tokens="full_text")
    assert text.count(f"[{note.string}]({target})") == 1
    assert text.index(target) < text.index("## 1. Introduction")


def test_correspondence_keeps_both_addresses_without_guessing_from_a_shorter_name():
    from paper_fetch.models.codec import article_from_payload, model_to_payload
    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import replay_with_content
    from tests.support.verification.source_audit import audit_source

    fixture = golden_corpus_fixture_for_doi("10.1175/jhm-d-23-0228.1")
    page = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    original = page.select_one(".container-fulltext-display contributor-notes corresp")
    first, other = original.select('a[href^="mailto:"]')
    labels = [str(a.previous_sibling).strip(" :;,") for a in (first, other)]
    cards = page.select(
        "#mainContent .type-index-card:has(h1) .contributor-details-pop-up-name"
    )
    assert cards[0].get_text(" ", strip=True) == labels[0]
    assert labels[1] not in [card.get_text(" ", strip=True) for card in cards]

    content, raw = replay_with_content(fixture)
    article = article_from_payload(model_to_payload(raw))
    author, second = article.metadata.author_records[:2]
    (note,) = article.metadata.author_notes
    assert note.links == [first["href"], other["href"]]
    assert note.source_text == original.get_text(" ", strip=True)
    assert page.select_one(note.source_selector) is original
    assert note.author_ids == [author.author_id]
    assert author.corresponding and author.note_ids == [note.record_id]
    assert second.corresponding is None and second.note_ids == []
    assert not audit_source(content, article)["checks"]["issues"]

    note.author_ids.append(second.author_id)
    second.note_ids.append(note.record_id)
    second.corresponding = True
    assert {
        issue["code"] for issue in audit_source(content, article)["checks"]["issues"]
    } == {"attribution_mismatch"}


def test_ams_corrigendum_keeps_unheaded_prose_without_a_license_figure(tmp_path):
    import json

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import ListBlock, ObjectEmbed, Paragraph
    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import freeze_reading_artifacts, replay_with_content
    from tests.support.verification.source_coverage import source_elements

    fixture = golden_corpus_fixture_for_doi("10.1175/jcli-d-25-0547.1", historical=True)
    root = BeautifulSoup(fixture.raw_path.read_bytes().decode(), "lxml")
    paths = {id(node): path for path, node in source_elements(root)}
    tab = root.select_one(".container-fulltext-display")
    notice = tab.select_one("contributor-notes #n102 > p")
    assert notice.img["src"].endswith("/full-creativecommons.gif") and not notice.a
    body = tab.select_one("#articleBody")
    prose = [
        p for p in body.select(":scope > p, :scope > ol") if p.get_text(strip=True)
    ]
    listing = body.select_one(":scope > ol")
    items = listing.find_all("li", recursive=False)
    assert len(prose) == 6 and prose[4] is listing and len(items) == 2
    figure = body.select_one("#fig8 > figure")
    content, original = replay_with_content(fixture, asset_profile="none")
    assert content.source_inputs.primary == fixture.raw_path.read_bytes()
    article = article_from_payload(json.loads(original.to_json()))
    (section,) = [s for s in article.sections if s.kind == "body"]
    assert not section.heading
    assert [
        p.source.node_path
        for p in section.segments
        if isinstance(p, (Paragraph, ListBlock))
    ] == [paths[id(p)] for p in prose]
    ordered = section.segments[4]
    assert ordered.ordered and len(ordered.items) == 2
    (obj,) = article.object_registry.objects.values()
    assert obj.kind == "figure" and obj.origins[0].source.node_path == paths[id(figure)]
    assert all(
        isinstance(seg, ObjectEmbed) and seg.object_id == obj.object_id
        for seg in section.segments[6:]
    )
    assert (
        len(article.references) == len(body.select(".reference > p.citationText")) == 5
    )
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "all", root=tmp_path, operation="index"
    )
    assert not checks.issues and not checks.publication.issues
    (index,) = [
        s
        for s in json.loads(files["sections.json"])["sections"]
        if s["section_id"] == section.section_id
    ]
    data = files["body.md"]
    region = data[index["start_byte"] : index["end_byte"]].decode()
    assert b"full-creativecommons.gif" not in data
    assert data.decode().count(notice.get_text(strip=False).strip()) == 1
    for n, item in enumerate(items, 1):
        link = urljoin(fixture.source_url, item.a["href"])
        marker = f"{n}. In [{item.a.get_text()}]({link})"
        assert region.count(marker) == 1
    (record,) = json.loads(files["objects.json"])["objects"]
    (image,) = [o for o in record["occurrences"] if o["role"] == "inline_media"]
    assert image["section_id"] == section.section_id
    assert data[image["start_byte"] : image["end_byte"]].startswith(b"![Figure 8](")


def _ams_math_replay(doi, tmp_path):
    import json
    import os
    import xml.etree.ElementTree as ET

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import MathInline, walk_content
    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.source_snapshot import SourceSnapshotBundle
    from paper_fetch.xml_security import parse_mathml_fragment
    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import freeze_reading_artifacts, replay_with_content
    from tests.support.verification.source_audit import audit_source
    from tests.support.verification.source_coverage import source_elements

    fixture = golden_corpus_fixture_for_doi(doi)
    root = BeautifulSoup(fixture.raw_path.read_bytes().decode(), "lxml")
    paths = {id(node): path for path, node in source_elements(root)}
    content, original = replay_with_content(fixture, asset_profile="none")
    assert content.source_inputs.primary == fixture.raw_path.read_bytes()
    snapshot = SourceSnapshotBundle.capture("ams", doi, {"doi": doi}, content)
    assert snapshot.primary and b'type="math/mml"' not in snapshot.primary
    fields = json.loads(snapshot.resources["article-math.json"])
    assert fields["doi"] == doi
    scripts = root.select('.container-fulltext-display script[type="math/mml"]')
    assert list(fields["math"]) == [paths[id(s.parent)] for s in scripts]
    for script in scripts:
        owner = script.parent
        frame = owner.find(id=script["id"] + "-Frame")
        path = paths[id(owner)]
        owner_id, frame_id, xml = fields["math"][path]
        assert (owner_id, frame_id) == (owner["id"], frame["id"])
        expression = parse_mathml_fragment(script.string.strip().replace("&nbsp;", " "))
        assert frame.select_one(".mjx-math")["id"] == expression.attrib["id"]
        assert ET.tostring(expression) == ET.tostring(parse_mathml_fragment(xml))

    tools = ("PAPER_FETCH_FORMULA_TOOLS_DIR", "MATHML_TO_LATEX_NODE_BIN")
    env = {key: os.environ[key] for key in tools if key in os.environ}
    with RuntimeContext(env=env, asset_profile="none") as context:
        client = AmsClient(None, env)
        payload = extract_source_payload(client, snapshot, context)
        rebuilt = client.to_article_model(snapshot.metadata, payload, context=context)
    restored = article_from_payload(json.loads(rebuilt.to_json()))
    assert restored.sections == original.sections
    assert restored.references == original.references
    assert restored.object_registry == original.object_registry
    # The independently read raw DOM still contains the original expressions.
    assert not audit_source(content, restored)["checks"]["issues"]
    assert not audit_source(payload.content, restored)["checks"]["issues"]
    expressions = [
        v
        for s in restored.sections
        for v in walk_content(s.segments)
        if isinstance(v, MathInline)
    ]
    captions = [
        v
        for o in restored.object_registry.objects.values()
        for v in walk_content(o.rich_caption)
        if isinstance(v, MathInline)
    ]
    for actual, caption in ((expressions, False), (captions, True)):
        expected = [
            s.parent for s in scripts if bool(s.find_parent("figure")) == caption
        ]
        assert [(v.source.node_path, v.display) for v in actual] == [
            (paths[id(p)], p.name == "div") for p in expected
        ]
    files, checks = freeze_reading_artifacts(
        restored, tmp_path / "offline", "all", root=tmp_path, operation="index"
    )
    assert not checks.issues and not checks.publication.issues
    assert all(x.latex.encode() in files["body.md"] for x in expressions + captions)
    return root, paths, restored, files, snapshot


def test_ams_math_and_supplement_controls_survive_sanitization(tmp_path):
    import json

    from paper_fetch.providers.supplementary import _html_assets, _material_inputs

    root, paths, article, files, snapshot = _ams_math_replay(
        "10.1175/aies-d-23-0093.1", tmp_path
    )
    (control,) = root.select("ul.List > li.ListItem > a.counterFiveOther")
    inline = root.select("#articleBody a.inline-supplement")
    assert len(inline) == 11 and "?" in control["href"]
    page = snapshot.info["source_url"]
    (stable,) = {urljoin(page, a["href"]) for a in inline}
    assert "?" not in stable and "/supplemental//" in stable
    (attachment,) = [
        o for o in article.object_registry.objects.values() if o.kind == "attachment"
    ]
    assert [(x.role, x.source.node_path) for x in attachment.origins] == [
        ("definition", paths[id(control)]),
        *(("reference", paths[id(n)]) for n in inline),
    ]
    (rep,) = attachment.representations
    assert rep.source_locator["url"] == stable
    (asset,), rejected = _html_assets(
        _material_inputs(snapshot.primary.decode(), page), "ams"
    )
    assert not rejected and asset["url"] == stable
    (record,) = [
        o
        for o in json.loads(files["objects.json"])["objects"]
        if o["object_id"] == attachment.object_id
    ]
    assert [x["role"] for x in record["occurrences"]] == [
        *("cross_reference" for _ in inline),
        "attachment",
    ]
    for event, source in zip(record["occurrences"], [*inline, control], strict=True):
        target = files["body.md"][event["start_byte"] : event["end_byte"]]
        label = " ".join(source.get_text().split())
        assert target == f"[{label}]({stable})".encode()


def test_ams_appendix_algorithm_keeps_source_indent_and_caption_math(tmp_path):
    import json

    root, paths, article, files, _ = _ams_math_replay(
        "10.1175/jpo-d-23-0234.1", tmp_path
    )
    indented = [
        p
        for p in root.select("#articleBody app p")
        if p.contents and str(p.contents[0]).startswith("\u2003")
    ]
    assert len(indented) == 12
    (section,) = [
        s
        for s in article.sections
        if any(v.source.node_path == paths[id(indented[0])] for v in s.segments)
    ]
    (record,) = [
        r
        for r in json.loads(files["sections.json"])["sections"]
        if r["section_id"] == section.section_id
    ]
    data = files["body.md"][record["start_byte"] : record["end_byte"]].decode()
    assert re.findall(r"^\u2003+", data, re.M) == [
        re.match(r"\u2003+", p.contents[0]).group() for p in indented
    ]

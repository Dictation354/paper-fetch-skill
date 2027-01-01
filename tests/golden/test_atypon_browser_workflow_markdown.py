from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from paper_fetch.extraction.html.signals import HtmlExtractionFailure
from paper_fetch.models.objects import descriptors
from paper_fetch.providers.atypon_browser_workflow import (
    extract_atypon_browser_workflow_markdown,
)
from paper_fetch.providers.wiley import WileyClient
from paper_fetch.runtime import RuntimeContext
from paper_fetch.targeted_assets import (
    capture_asset_context,
    context_from_manifest,
    fetch_selected_assets,
)
from tests.golden_criteria import golden_criteria_asset
from tests.paths import FIXTURE_DIR
from tests.provider_benchmark_samples import provider_benchmark_sample
from tests.support._browser_workflow_deps import extract_atypon_fixture_markdown
from tests.support._paper_fetch_support import RecordingTransport, http_response
from tests.support.browser_assets import browser_payload
from tests.support.canonical_content import comparable_cell
from tests.support.markdown_presentation import visible_markdown
from tests.support.wiley_page_assets import png_bytes

SCIENCE_SAMPLE = provider_benchmark_sample("science")
WILEY_SAMPLE = provider_benchmark_sample("wiley")
PNAS_SAMPLE = provider_benchmark_sample("pnas")
PNAS_COLLATERAL_FIXTURE = golden_criteria_asset(
    "10.1073/pnas.2309123120", "original.html"
)
SCIENCE_PERSPECTIVE_FIXTURE = golden_criteria_asset(
    "10.1126/science.aeg3511", "original.html"
)
SCIENCE_ADP0212_FIXTURE = golden_criteria_asset(
    "10.1126/science.adp0212", "original.html"
)


def test_wiley_formula_positions_and_selection_from_retained_body(tmp_path):
    from paper_fetch.artifacts import ArtifactStore
    from tests.support.verification.source_audit import audit_source

    doi = "10.1111/gcb.15322"
    source = f"https://onlinelibrary.wiley.com/doi/full/{doi}"
    fixture = golden_criteria_asset(doi, "original.html").read_bytes()
    soup = BeautifulSoup(fixture, "lxml")
    originals = soup.select(".inline-equation__construct img[src]")
    assert len(originals) == 9
    assert len(soup.select('img[src*="gcb15322-math-"]')) == 11
    asset_root = "https://onlinelibrary.wiley.com/cms/asset"
    remote_url = (
        f"{asset_root}/9841141f-ff64-4347-a2f1-c0fa2b92a994/gcb15322-math-0001.png"
    )
    local_url = (
        f"{asset_root}/14d2ee09-ab40-4788-b91d-81bf2381e170/gcb15322-math-0002.png"
    )
    image_bytes = png_bytes(100, 100)
    local_path = tmp_path / "math 2.png"
    local_path.write_bytes(image_bytes)
    assert [urljoin(source, n["src"]) for n in originals[:2]] == [remote_url, local_url]
    # A controlled repetition exercises column offsets and shared source URLs.
    # Each img still has its own origin in the retained article.
    from copy import deepcopy

    paragraph = soup.new_tag("p")
    paragraph.append("式")
    for image in [originals[0], originals[1], originals[0], originals[0]]:
        paragraph.append(" ")
        repeated = deepcopy(image)
        repeated["class"] = ["section_image"]
        paragraph.append(repeated)
    repeated["src"] += "?other=1"
    originals[-1].find_parent(class_="inline-equation").insert_after(paragraph)
    remote_image = f"![Formula]({remote_url})"
    transport = RecordingTransport(
        {("GET", remote_url): http_response(remote_url, image_bytes, "image/png")}
    )

    client = WileyClient(transport, {})
    metadata = dict(
        doi=doi, title=soup.select_one("meta[name=citation_title]")["content"]
    )
    payload = browser_payload(client, str(soup), source, metadata)
    with RuntimeContext(env={}, transport=transport, asset_profile="body") as runtime:
        local_assets = [
            dict(
                row,
                path=str(local_path),
                download_url=local_url,
                source_url=local_url,
                content_type="image/png",
                downloaded_bytes=len(image_bytes),
                binding_status="verified",
            )
            for row in payload.content.source_inputs.sources.registry.asset_rows()
            if row.get("url") == local_url
        ]
        assert len(local_assets) == 2
        article = client.to_article_model(
            metadata, payload, downloaded_assets=local_assets, context=runtime
        )
        capture_asset_context(article, payload.content, provider="wiley")
        from tests.support.fetch_fixtures import published_reading

        ArtifactStore.from_download_dir(tmp_path).audit_article_assets(
            article, asset_profile="body"
        )
        assert not audit_source(payload.content, article)["checks"]["issues"]
        record, manifest = published_reading(
            tmp_path, article, profile="body", content=payload.content
        )
        delivery = manifest.parent
        # Eleven native formula images and four controlled repetitions. Only
        # the two occurrences of math-0002 have verified local files.
        formulas = record.acceptance.content.formula_summary
        assert (formulas.native_image, formulas.native_image_local) == (15, 2)
        assert not (formulas.conversion_fallback or formulas.unknown_image)
        assert record.acceptance.content.semantic_losses.formula_missing_count == 0
        assert record.acceptance.fidelity.source_issue_codes == ("formula_degraded",)
        assert record.acceptance.fidelity.delivery_issue_codes == (
            "media_evidence_missing",
        )
        assets = list(descriptors(json.loads((delivery / "objects.json").read_text())))
        remote = [a for a in assets if a["url"] == remote_url]
        local = [a for a in assets if a["url"] == local_url]
        [query] = [a for a in assets if a["url"] == remote_url + "?other=1"]
        assert len(remote) == 3 and len(local) == 2
        assert len({a["asset_id"] for a in [*remote, *local, query]}) == 6

        lines = (delivery / "body.md").read_text().splitlines()
        figures = [asset for asset in assets if asset["kind"] == "figure"]
        assert len(figures) == 4
        for number, figure in enumerate(figures, 1):
            image = f"![Figure {number}]({figure['url']})"
            figure_line = lines.index(image) + 1
            assert figure["body_positions"] == [{"line": figure_line, "column": 1}]

        variant_index = next(
            i for i, line in enumerate(lines, 1) if line.startswith("式 ")
        )
        variant = lines[variant_index - 1]
        rewritten = "![Formula](../../../math%202.png)"
        assert local_url not in variant and rewritten in variant
        for image, objects in [
            (remote_image, remote),
            (rewritten, local),
            (f"![Formula]({query['url']})", [query]),
        ]:
            positions = [
                {"line": number, "column": m.start() + 1}
                for number, line in enumerate(lines, 1)
                for m in re.finditer(re.escape(image), line)
            ]
            assert len(positions) == len(objects)
            assert [a["body_positions"] for a in objects] == [
                [point] for point in positions
            ]
        assert remote[1]["body_positions"] == [{"line": variant_index, "column": 3}]

        restored = context_from_manifest(manifest)
        result = fetch_selected_assets(
            restored,
            asset_ids=[remote[0]["asset_id"]],
            output_dir=str(tmp_path / "selected"),
            runtime=runtime,
        )
    (selected,) = result["results"]
    assert selected["asset_id"] == remote[0]["asset_id"] and selected["status"] == "ok"
    assert Path(selected["path"]).read_bytes() == image_bytes
    assert [call["url"] for call in transport.calls] == [remote_url]


class AtyponBrowserWorkflowMarkdownTests(unittest.TestCase):
    def _extract_sample_markdown(self, sample):
        return extract_atypon_fixture_markdown(
            FIXTURE_DIR / sample.fixture_name,
            sample.landing_url,
            sample.provider,
            sample.doi,
        )

    def test_pnas_abstract_fixture_is_rejected(self) -> None:
        html = golden_criteria_asset(
            "10.1073/pnas.2406303121", "abstract.html"
        ).read_text(encoding="utf-8")

        with self.assertRaises(HtmlExtractionFailure) as ctx:
            extract_atypon_browser_workflow_markdown(
                html,
                PNAS_SAMPLE.landing_url,
                "pnas",
                metadata={"doi": PNAS_SAMPLE.doi},
            )

        self.assertEqual(ctx.exception.reason, "abstract_only")

    def test_wiley_formula_image_fallbacks_are_preserved(self) -> None:
        fixture = golden_criteria_asset("10.1111/gcb.15322", "original.html")
        source_url = "https://onlinelibrary.wiley.com/doi/full/10.1111/gcb.15322"
        original_path = (
            "/cms/asset/9841141f-ff64-4347-a2f1-c0fa2b92a994/gcb15322-math-0001.png"
        )
        soup = BeautifulSoup(fixture.read_text(encoding="utf-8"), "lxml")
        self.assertIsNotNone(soup.select_one(f'img[src="{original_path}"]'))
        markdown, _ = extract_atypon_fixture_markdown(
            fixture,
            source_url,
            "wiley",
            "10.1111/gcb.15322",
        )

        self.assertNotIn("**Equation 1.**", markdown)
        self.assertIn(f"![Formula]({urljoin(source_url, original_path)})", markdown)
        self.assertIn("gcb15322-math-0001.png", markdown)
        self.assertNotIn("**Equation 1.**![Formula]", markdown)

    def test_wiley_labeled_formula_image_fixture_does_not_render_label_as_math(
        self,
    ) -> None:
        markdown, _ = extract_atypon_fixture_markdown(
            golden_criteria_asset("10.1111/gcb.16011", "original.html"),
            "https://onlinelibrary.wiley.com/doi/full/10.1111/gcb.16011",
            "wiley",
            "10.1111/gcb.16011",
        )

        for equation_number in range(1, 7):
            self.assertIn(f"**({equation_number})**", markdown)
        self.assertIn("gcb16011-math-0001.png", markdown)
        self.assertIn("gcb16011-math-0016.png", markdown)
        self.assertNotIn("$$\n(1)\n$$", markdown)
        self.assertNotIn("$$\n(6)\n$$", markdown)

    def test_wiley_real_fixture_does_not_count_research_funding_as_body(self) -> None:
        fixture_path = golden_criteria_asset("10.1111/gcb.15322", "original.html")
        html = fixture_path.read_text(encoding="utf-8", errors="ignore")
        panel = BeautifulSoup(html, "lxml").select_one(
            "#pane-pcw-details section.research-funding"
        )
        title = panel.h3.get_text(strip=True)

        markdown, info = extract_atypon_fixture_markdown(
            fixture_path,
            "https://onlinelibrary.wiley.com/doi/full/10.1111/gcb.15322",
            "wiley",
            "10.1111/gcb.15322",
        )
        metrics = info["availability_diagnostics"]["body_metrics"]

        # This detached tab is a sibling of the article, outside its last section.
        self.assertEqual(panel.parent.parent.get("id"), "pane-pcw-details")
        (funding,) = [s for s in info["body_sections"] if s.heading == title]
        self.assertEqual(
            (funding.kind, funding.source_heading_level), ("back_matter", 3)
        )
        self.assertIsNone(funding.parent_id)
        self.assertEqual(markdown.splitlines().count(f"## {title}"), 1)
        self.assertNotIn(title.casefold(), metrics["text"].casefold())
        rendered = "".join(visible_markdown(markdown).split())
        body = "".join(metrics["text"].split())
        for item in panel.select("li"):
            entry = "".join(item.get_text().split())
            self.assertIn(entry, rendered)
            self.assertNotIn(entry, body)

    def test_science_real_fixture_does_not_leak_competing_interests_modal(self) -> None:
        fixture_path = golden_criteria_asset("10.1126/sciadv.abg9690", "original.html")
        html = fixture_path.read_text(encoding="utf-8", errors="ignore")
        self.assertIn("statement of competing interests", html.casefold())

        markdown, info = extract_atypon_fixture_markdown(
            fixture_path,
            "https://www.science.org/doi/10.1126/sciadv.abg9690",
            "science",
            "10.1126/sciadv.abg9690",
        )
        metrics = info["availability_diagnostics"]["body_metrics"]

        self.assertNotIn("statement of competing interests", markdown.casefold())
        self.assertNotIn("statement of competing interests", metrics["text"].casefold())

    def test_wiley_references_use_visible_citation_text_not_doi_only(self) -> None:
        cases = (
            (
                "10.1111/gcb.15322",
                (
                    "Atkinson",
                    "Inter-comparison of four models",
                    "Remote Sensing of Environment",
                ),
            ),
            (
                "10.1111/gcb.16998",
                ("AghaKouchak", "Remote sensing of drought", "Reviews of Geophysics"),
            ),
        )

        for doi, expected_tokens in cases:
            with self.subTest(doi=doi):
                _, info = extract_atypon_fixture_markdown(
                    golden_criteria_asset(doi, "original.html"),
                    f"https://onlinelibrary.wiley.com/doi/full/{doi}",
                    "wiley",
                    doi,
                )
                references = info["references"]

                self.assertGreater(len(references), 20)
                for token in expected_tokens:
                    self.assertIn(token, references[0]["raw"])
                self.assertNotEqual(references[0]["raw"], references[0]["doi"])
                self.assertNotIn("Google Scholar", references[0]["raw"])

    def test_wiley_fixture_renders_rule_table_as_markdown_table(self) -> None:
        markdown, _ = extract_atypon_fixture_markdown(
            golden_criteria_asset("10.1111/cas.16395", "original.html"),
            "https://onlinelibrary.wiley.com/doi/full/10.1111/cas.16395",
            "wiley",
            "10.1111/cas.16395",
        )

        self.assertIn(
            "**TABLE 1.** AI-SaMD approved as a medical device in the field of oncology in Japan (as of May 2024).",
            markdown,
        )
        self.assertRegex(
            markdown,
            r"\| Research area\s+\| Approval number\s+\| Product\s+\| Manufacturer\s+\| Target inspection method\s+\| Class\s+\| Year of approval\s+\|",
        )
        self.assertNotIn(
            "Research areaApproval numberProductManufacturerTarget inspection methodClassYear of approval",
            markdown,
        )

    def test_science_real_tables_preserve_headers_cells_and_scripts(self) -> None:
        # abj3309 Table 1: three model groups, four header levels, nine columns.
        markdown, _ = extract_atypon_fixture_markdown(
            golden_criteria_asset("10.1126/sciadv.abj3309", "original.html"),
            "https://www.science.org/doi/10.1126/sciadv.abj3309",
            "science",
            "10.1126/sciadv.abj3309",
        )
        self.assertEqual(markdown.count("**Table 1.**\n\nSpatial lag regressions."), 1)
        source = BeautifulSoup(
            golden_criteria_asset(
                "10.1126/sciadv.abj3309", "original.html"
            ).read_bytes(),
            "lxml",
        )
        first, second = BeautifulSoup(markdown, "lxml").select("table")[:2]
        for original, rendered in zip(
            source.select("table")[:2], (first, second), strict=True
        ):
            physical = original.select("tr")
            for raw, row in zip(physical, rendered.select("tr"), strict=True):
                for cell, out in zip(
                    raw.find_all(["td", "th"], recursive=False),
                    row.find_all(["td", "th"], recursive=False),
                    strict=True,
                ):
                    self.assertEqual(
                        " ".join(cell.get_text().split()),
                        " ".join(out.get_text().split()),
                    )
                    for attr in ("rowspan", "colspan"):
                        self.assertEqual(cell.get(attr, "1"), out.get(attr, "1"))
                    self.assertEqual(
                        [t.name for t in cell.select("sup,sub,br")],
                        [t.name for t in out.select("sup,sub,br")],
                    )
        self.assertEqual(
            [h.get_text(strip=True) for h in first.thead.tr.select("th")],
            [
                "Nondegraded forest",
                "Degradation in normal precipitation years",
                "Degradation in extreme drought years",
            ],
        )
        self.assertEqual([h["colspan"] for h in first.thead.tr.select("th")], ["3"] * 3)
        self.assertEqual(
            [n.get_text() for n in first.select("thead strong em + sup")], ["2"] * 3
        )
        self.assertIn("−2.834 × 10<sup>−5</sup>", str(first))
        self.assertIn("CO<sub>2</sub>", str(second.thead))
        net = second.tbody.tr
        self.assertEqual(net.th["rowspan"], "2")
        self.assertEqual(
            [c.get_text(strip=True) for c in net.find_all(["td", "th"])],
            ["Net emissions", "1960–2019", "37.23", "36.99"],
        )
        self.assertEqual(
            [
                c.get_text(strip=True)
                for c in net.find_next_sibling("tr").find_all(["td", "th"])
            ],
            ["2020–2050", "1.31", "24.07"],
        )

        # adm9732 Table 1: the final group declares rowspan=4 for three rows.
        # Covariate continuation rows must retain column/model association.
        markdown, _ = extract_atypon_fixture_markdown(
            golden_criteria_asset("10.1126/sciadv.adm9732", "original.html"),
            "https://www.science.org/doi/10.1126/sciadv.adm9732",
            "science",
            "10.1126/sciadv.adm9732",
        )
        self.assertIn("**Table 1.**\n\nModel selection table", markdown)
        self.assertNotIn("- Model: Pdev", markdown)
        table = BeautifulSoup(markdown, "lxml").table
        source = BeautifulSoup(
            golden_criteria_asset(
                "10.1126/sciadv.adm9732", "original.html"
            ).read_bytes(),
            "lxml",
        ).table
        self.assertEqual(source.find(string="Disturbance").parent["rowspan"], "4")
        last = table.tbody.select("tr")[-6:]
        self.assertEqual(
            [cell.get_text(strip=True) for cell in last[0].find_all(["th", "td"])[:6]],
            ["Composition", "9", "0.623", "0.621", "0", "0.995"],
        )
        self.assertEqual(
            " ".join(row.select("td")[-1].get_text() for row in last[:3]),
            "MAP, Pdev, MAP*Pdev, MAP*Woody, MAP*Herb, Pdev*Woody, Pdev*Herb",
        )
        self.assertEqual([row.th["rowspan"] for row in (last[0], last[3])], ["3", "3"])
        self.assertEqual(last[3].th.get_text(strip=True), "Disturbance")
        self.assertEqual(last[-1].td.get_text(strip=True), "MAP*Pdev*1/√YSD")

    def test_pnas_real_figure_identity_and_equation_bodies(self) -> None:
        markdown, _ = self._extract_sample_markdown(PNAS_SAMPLE)
        # original.html #fig01 and assistive MathML in #eqn1 / #eqn2.
        image = "![Figure 1](https://www.pnas.org/cms/10.1073/pnas.2406303121/asset/34644f03-1696-4e48-bd29-7cbd5f1b907b/assets/images/large/pnas.2406303121fig01.jpg)"
        caption = "Digitized nasal viral RNA and infectious virus from a SARS-CoV-2 human challenge study"
        self.assertEqual(markdown.count(image), 1)
        self.assertLess(markdown.index(image), markdown.index(caption))
        self.assertLess(markdown.index(caption), markdown.index("**\\[1\\]**"))
        self.assertIn("**\\[1\\]**\n\n$$\nV_{i} = f(V) = BV^{h},\n$$", markdown)
        equation = markdown.split("**\\[2\\]**\n\n$$\n", 1)[1].split("\n$$", 1)[0]
        for expression in (
            r"\frac{dT}{dt} = - \beta V_{i}T - \phi IT + \rho R",
            r"\frac{dR}{dt} = \phi IT - \rho R",
            r"\frac{dE}{dt} = \beta V_{i}T - kE",
            r"\frac{dI}{dt} = kE - \delta I",
            r"\frac{dV}{dt} = \pi I - cV",
            r"V_{i} = f(V)",
        ):
            self.assertIn(comparable_cell(expression), comparable_cell(equation))

    def test_science_fixture_extracts_fulltext_markdown(self) -> None:
        markdown, info = self._extract_sample_markdown(SCIENCE_SAMPLE)

        self.assertEqual(
            visible_markdown(info["container_tag"]), visible_markdown("main")
        )
        self.assertIn(
            visible_markdown(
                "# Hyaluronic acid and tissue mechanics orchestrate mammalian digit tip regeneration"
            ),
            visible_markdown(markdown),
        )
        self.assertIn(
            visible_markdown("Structured Abstract"), visible_markdown(markdown)
        )
        self.assertIn(visible_markdown("Discussion"), visible_markdown(markdown))
        self.assertIn(
            visible_markdown("Materials and methods"), visible_markdown(markdown)
        )
        self.assertIn("![Figure 1](", markdown)
        self.assertNotIn("**Figure 1.** .", markdown)
        self.assertIn(
            visible_markdown(
                "**Fig. 1**. The niche discriminates regeneration from fibrosis after digit tip amputation. (**A**)"
            ),
            visible_markdown(markdown),
        )
        self.assertNotIn("amputation.(**A**)", markdown)

    def test_science_fixture_markdown_omits_frontmatter_and_collateral_noise(
        self,
    ) -> None:
        markdown, _ = self._extract_sample_markdown(SCIENCE_SAMPLE)

        self.assertNotIn("Full access", markdown)
        self.assertNotIn("Research Article", markdown)
        self.assertNotIn("Authors Info & Affiliations", markdown)
        self.assertNotIn("### Authors", markdown)
        self.assertNotIn("### Citations", markdown)
        self.assertNotIn("### View options", markdown)
        self.assertNotIn("View all articles by this author", markdown)
        self.assertNotIn("Purchase digital access to this article", markdown)
        raw = (FIXTURE_DIR / SCIENCE_SAMPLE.fixture_name).read_text()
        license_section = BeautifulSoup(raw, "lxml").select_one(
            '#acknowledgments [data-type="license"]'
        )
        # The same paragraph contains the copyright and the authors' funding statement.
        paragraph = license_section.select_one('[role="paragraph"]')
        self.assertIn("This research was funded", paragraph.get_text())
        self.assertEqual(markdown.count(paragraph.a["href"]), 2)
        self.assertEqual(
            visible_markdown(markdown).count(" ".join(paragraph.get_text().split())), 1
        )

    def test_science_fixture_keeps_data_availability_and_graphical_summary(
        self,
    ) -> None:
        markdown, _ = self._extract_sample_markdown(SCIENCE_SAMPLE)

        self.assertIn("## Data, code, and materials availability", markdown)
        self.assertIn(
            "The ECM and tissue mechanics direct wound healing outcomes after digit amputations",
            markdown,
        )
        self.assertIn("![Figure 1](", markdown)

    def test_pnas_full_fixture_extracts_body_sections_from_real_html(self) -> None:
        markdown, info = self._extract_sample_markdown(PNAS_SAMPLE)

        self.assertIn(
            "# The kinetics of SARS-CoV-2 infection based on a human challenge study",
            markdown,
        )
        self.assertIn("## Significance", markdown)
        self.assertIn("## Abstract", markdown)
        self.assertIn(
            "Severe acute respiratory syndrome coronavirus 2 (SARS-CoV-2) continues to spread worldwide",
            markdown,
        )
        self.assertIn("## Methods", markdown)
        self.assertIn("## Mathematical Models", markdown)
        self.assertIn("### Data", markdown)
        self.assertIn(
            "### The Relationship between Total and Infectious Virus", markdown
        )
        self.assertIn("**\\[1\\]**", markdown)
        self.assertIn("$$", markdown)
        self.assertIn("**\\[2\\]**", markdown)
        self.assertIn("![Figure 1](", markdown)
        self.assertIn("**Fig. 1.**", markdown)
        self.assertLess(
            markdown.index("## Significance"), markdown.index("## Abstract")
        )
        self.assertLess(markdown.index("## Abstract"), markdown.index("## Methods"))
        diagnostics = info["availability_diagnostics"]
        self.assertTrue(diagnostics["accepted"])
        self.assertEqual(diagnostics["content_kind"], "fulltext")

    def test_pnas_full_fixture_omits_real_page_collateral_noise(self) -> None:
        markdown, _ = self._extract_sample_markdown(PNAS_SAMPLE)

        self.assertNotIn("Recommended articles", markdown)
        self.assertNotIn("Download PDF", markdown)
        self.assertNotIn("Request permissions", markdown)
        self.assertNotIn("Google Scholar", markdown)
        self.assertNotIn("Sign up for PNAS alerts", markdown)
        self.assertNotIn("Learn More", markdown)
        self.assertNotIn("Vi=fV=BVh", markdown)
        self.assertNotIn("dTdt=", markdown)

    def test_pnas_full_fixture_keeps_data_availability_and_renders_table_markdown(
        self,
    ) -> None:
        markdown, _ = self._extract_sample_markdown(PNAS_SAMPLE)

        self.assertIn("## Data, Materials, and Software Availability", markdown)
        self.assertEqual(
            markdown.count("## Data, Materials, and Software Availability"), 1
        )
        self.assertNotIn("#### Data, Materials, and Software Availability", markdown)
        self.assertIn(
            "**Table 1.**\n\nEstimated population parameters for the DDRCM with humoral immune response",
            markdown,
        )
        self.assertRegex(
            markdown,
            r"\| Parameter\s+\| Description\s+\| Fixed Effects \(R\.S\.E\., %\)\s+\|",
        )
        self.assertNotIn(
            "**Figure** Estimated population parameters for the DDRCM with humoral immune response",
            markdown,
        )
        self.assertLess(markdown.index("**Fig. 4.**"), markdown.index("**Table 1.**"))

    def test_pnas_collateral_data_availability_fixture_is_not_duplicated(self) -> None:
        markdown, info = extract_atypon_fixture_markdown(
            PNAS_COLLATERAL_FIXTURE,
            "https://www.pnas.org/doi/full/10.1073/pnas.2309123120",
            "pnas",
            "10.1073/pnas.2309123120",
        )

        self.assertIn(info["container_tag"], {"article", "main", "body"})
        self.assertEqual(
            markdown.count("## Data, Materials, and Software Availability"), 1
        )
        self.assertEqual(markdown.count("## Significance"), 1)
        self.assertEqual(markdown.count("## Abstract"), 1)
        self.assertNotIn("#### Data, Materials, and Software Availability", markdown)
        self.assertNotIn("community water fluoridation", markdown.lower())
        self.assertNotIn("tattoo ink accumulation", markdown.lower())
        self.assertEqual(
            [section.heading for section in info["abstract_sections"]],
            ["Significance", "Abstract"],
        )

    def test_wiley_full_fixture_extracts_body_sections_from_real_html(self) -> None:
        markdown, info = self._extract_sample_markdown(WILEY_SAMPLE)

        self.assertIn(
            "# Contrasting temperature effects on the velocity of early- versus late-stage vegetation green-up in the Northern Hemisphere",
            markdown,
        )
        self.assertIn("## Abstract", markdown)
        self.assertIn(
            "Global vegetation greening has been widely confirmed in previous studies",
            markdown,
        )
        self.assertIn("## 1 INTRODUCTION", markdown)
        self.assertIn("## 2 MATERIALS AND METHODS", markdown)
        self.assertIn("## 3 RESULTS", markdown)
        self.assertIn("## 4 DISCUSSION", markdown)
        self.assertIn("![Figure 1](", markdown)
        self.assertIn("**FIGURE 1**", markdown)
        self.assertIn("CO<sub>2</sub> emission", markdown)
        self.assertIn("m<sup>2</sup> m<sup>−2</sup> year<sup>−1</sup>", markdown)
        self.assertNotIn("CO2 emission", markdown)
        self.assertNotIn("m2 m−2 year−1", markdown)
        self.assertNotIn("## Abbreviations", markdown)
        self.assertLess(
            markdown.index("## Abstract"), markdown.index("## 1 INTRODUCTION")
        )
        diagnostics = info["availability_diagnostics"]
        self.assertTrue(diagnostics["accepted"])
        self.assertEqual(diagnostics["content_kind"], "fulltext")

    def test_wiley_full_fixture_omits_real_page_collateral_noise(self) -> None:
        markdown, _ = self._extract_sample_markdown(WILEY_SAMPLE)

        self.assertNotIn("Publication History", markdown)
        self.assertNotIn("Article navigation and tools", markdown)
        self.assertNotIn("Download PDF", markdown)
        self.assertNotIn("About Wiley Online Library", markdown)

    def test_wiley_full_fixture_keeps_data_availability_and_source_declarations(
        self,
    ) -> None:
        markdown, _ = self._extract_sample_markdown(WILEY_SAMPLE)

        self.assertIn("## DATA AVAILABILITY STATEMENT", markdown)
        self.assertIn("## CONFLICT OF INTEREST", markdown)
        self.assertIn("The authors declare no competing interests.", markdown)
        self.assertIn("## Supporting Information", markdown)
        self.assertIn("gcb16414-sup-0001", markdown)

    def test_science_perspective_fixture_extracts_fulltext_without_section_headings(
        self,
    ) -> None:
        markdown, info = extract_atypon_fixture_markdown(
            SCIENCE_PERSPECTIVE_FIXTURE,
            "https://www.science.org/doi/full/10.1126/science.aeg3511",
            "science",
            "10.1126/science.aeg3511",
        )

        self.assertIn(info["container_tag"], {"article", "main"})
        self.assertIn("# Magma plumbing beneath Yellowstone", markdown)
        self.assertIn(
            "Yellowstone is one of the most seismically active areas", markdown
        )
        self.assertIn("The findings of Cao", markdown)
        from markdown_it import MarkdownIt

        source = BeautifulSoup(SCIENCE_PERSPECTIVE_FIXTURE.read_bytes(), "lxml")
        rendered = BeautifulSoup(
            MarkdownIt("commonmark", {"html": True}).render(markdown), "lxml"
        )
        callouts = [
            a
            for a in source.select(
                'a[role="doc-biblioref"][href^="#core-collateral-R"]'
            )
        ]
        self.assertTrue(callouts)
        for callout in callouts:
            reference_id = callout["data-xml-rid"]
            self.assertIsNotNone(source.find(id=reference_id))
            target = urljoin(
                "https://www.science.org/doi/full/10.1126/science.aeg3511",
                "#" + reference_id,
            )
            self.assertTrue(
                any(
                    a["href"] == target and a.get_text() == callout.get_text()
                    for a in rendered.select("a[href]")
                )
            )
        diagnostics = info["availability_diagnostics"]
        self.assertTrue(diagnostics["accepted"])
        self.assertIn("body_sufficient", diagnostics["strong_positive_signals"])
        self.assertIn("aaas_user_entitled", diagnostics["strong_positive_signals"])
        self.assertGreaterEqual(diagnostics["figure_count"], 1)

    def test_science_adp0212_fixture_splits_display_equations_and_caption_sentences(
        self,
    ) -> None:
        markdown, extraction = extract_atypon_fixture_markdown(
            SCIENCE_ADP0212_FIXTURE,
            "https://www.science.org/doi/full/10.1126/science.adp0212",
            "science",
            "10.1126/science.adp0212",
        )

        raw = BeautifulSoup(SCIENCE_ADP0212_FIXTURE.read_bytes(), "lxml")
        images = [
            row for row in extraction["extracted_assets"] if row["kind"] == "figure"
        ]
        for number in (1, 2):
            figure = raw.find(id=f"F{number}")
            printed = figure.select_one("figcaption .heading").get_text(strip=True)
            self.assertEqual(printed, f"Fig. {number}")
            image = images[number - 1]
            original = figure.select_one("figcaption .caption").get_text()
            self.assertTrue(original.startswith(printed + ". "))
            self.assertEqual(image["heading"], printed + ".")
            self.assertEqual(
                visible_markdown(image["title"]), original.removeprefix(printed + ". ")
            )
            self.assertIn(f"**{printed}.** {image['title']}", markdown)
            self.assertIn(
                visible_markdown(image["caption"]), visible_markdown(markdown)
            )

        self.assertIn("**(1)**", markdown)
        self.assertIn(visible_markdown("$$"), visible_markdown(markdown))
        self.assertIn(
            visible_markdown("where *P* is precipitation"), visible_markdown(markdown)
        )
        self.assertLess(
            markdown.index("**(1)**"),
            markdown.index("where *P* is precipitation"),
        )
        self.assertIn(
            visible_markdown(
                "**Fig. 2.** Regional change in daily precipitation variability from 1900 to 2020. Time series"
            ),
            visible_markdown(markdown),
        )

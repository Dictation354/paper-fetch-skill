from __future__ import annotations

import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote, unquote

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.xml_nodes import xml_local_name
from paper_fetch.providers import (
    _article_markdown_elsevier_document as elsevier_document,
)
from paper_fetch.providers import _elsevier_assets
from tests.golden_criteria import golden_criteria_asset
from tests.support.elsevier_routes import (
    build_elsevier_article,
    build_elsevier_markdown,
)
from tests.support.elsevier_structure import assert_markdown_table_row


def _load_elsevier_golden_xml(doi: str) -> bytes:
    return golden_criteria_asset(doi, "original.xml").read_bytes()


def _render_elsevier_golden_markdown(
    doi: str,
    *,
    assets: list[dict[str, str]] | None = None,
    metadata: dict[str, str] | None = None,
) -> str:
    article_metadata = {
        "doi": doi,
        "title": f"Elsevier Golden Fixture {doi}",
    }
    if metadata:
        article_metadata.update(metadata)
    return build_elsevier_markdown(
        _load_elsevier_golden_xml(doi),
        assets=assets,
        metadata=article_metadata,
    )


def _build_elsevier_golden_structure(doi: str):
    xml_body = _load_elsevier_golden_xml(doi)
    return elsevier_document.build_article_structure(
        metadata={"doi": doi, "title": f"Elsevier Golden Fixture {doi}"},
        xml_body=xml_body,
    )


class ElsevierMarkdownTests(unittest.TestCase):
    def test_outer_float_precedes_the_list_with_its_own_nested_float(self):
        from paper_fetch.models.codec import article_from_payload
        from paper_fetch.models.segments import ListBlock, ObjectEmbed, walk_content
        from tests.golden_corpus import golden_corpus_fixture_for_doi
        from tests.support.replay import replay_with_content
        from tests.support.verification.source_audit import audit_source

        fixture = golden_corpus_fixture_for_doi("10.1016/j.rse.2024.114346")
        root = ET.fromstring(fixture.raw_path.read_bytes())
        paragraph = root.find(".//{*}para[@id='p0120']")
        first = paragraph.find("{*}float-anchor")
        listing = paragraph.find("{*}list")
        items = listing.findall("{*}list-item/{*}para")
        second = items[1].find("{*}float-anchor")
        assert list(paragraph).index(first) < list(paragraph).index(listing)
        targets = [first.get("refid"), second.get("refid")]
        assert targets == ["f0010", "f0015"]
        figures = [root.find(f".//{{*}}figure[@id='{key}']") for key in targets]
        captions = [n.findtext("{*}caption/{*}simple-para") for n in figures]
        assert items[1].find("{*}cross-ref[@id='cf0305']").tail == "b"

        content, fresh = replay_with_content(fixture)
        article = article_from_payload(fresh.to_dict())
        assert not audit_source(content, article)["checks"]["issues"]
        objects = article.object_registry.objects
        owner = next(s for s in article.sections if paragraph.text[:60] in s.text)
        floats = [
            b
            for b in walk_content(owner.segments)
            if isinstance(b, ObjectEmbed)
            and b.role == "figure"
            and objects[b.object_id].source_anchor in targets
        ]
        assert [objects[b.object_id].source_anchor for b in floats] == targets
        containing = next(b for b in owner.segments if isinstance(b, ListBlock))
        assert owner.segments.index(floats[0]) < owner.segments.index(containing)
        assert floats[1] in containing.items[1]
        rendered = article.to_ai_markdown(
            max_tokens="full_text", include_refs="all", asset_profile="none"
        )
        ordered = (
            paragraph.text[:60],
            "[Fig. 2](#elsevier-f0010)",
            first.tail.strip(),
            captions[0][:44],
            items[0].text.strip(),
            items[1].text.strip(),
            "[Fig. 3](#elsevier-f0015)b" + second.tail[:38],
            list(items[1])[-1].tail.strip()[-59:],
            captions[1][:45],
            items[2].text[:16],
        )
        cursor = 0
        for value in ordered:
            cursor = rendered.index(value, cursor) + len(value)

    def test_wrapped_display_retains_equation_and_surrounding_paragraph(self):
        from dataclasses import replace

        from tests.golden_corpus import (
            build_article_from_fixture,
            golden_corpus_fixture_for_doi,
        )

        fixture = golden_corpus_fixture_for_doi("10.1016/j.agrformet.2024.109975")
        root = ET.fromstring(fixture.raw_path.read_bytes())
        paragraph = next(
            p
            for p in root.iterfind(".//{*}para")
            if p.find("{*}display/{*}formula/{*}label") is not None
        )
        display = paragraph.find("{*}display")
        label = display.findtext("{*}formula/{*}label")
        before = paragraph.text.strip().split(",")[0]
        self.assertEqual(label, "(26)")
        self.assertEqual(display.tail.strip(), "where")
        original = build_article_from_fixture(fixture)
        owner = next(s for s in original.sections if before in s.text)
        self.assertRegex(owner.text, rf"\*\*{re.escape(label)}\*\*\s+\$\$.*")
        wrapper = ET.Element("wrapper")
        wrapper.tail, display.tail = display.tail, None
        paragraph.insert(list(paragraph).index(display), wrapper)
        paragraph.remove(display)
        wrapper.append(display)
        with tempfile.TemporaryDirectory() as directory:
            variant_path = Path(directory) / "wrapped.xml"
            variant_path.write_bytes(ET.tostring(root))
            binding = dict(
                fixture.baseline_input,
                path=str(variant_path),
                source_url=fixture.source_url,
                route_kind=fixture.route_kind,
            )
            variant = build_article_from_fixture(
                replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
            )
        # Native paths change under the explicit wrapper, visible text must not.
        self.assertEqual(
            [(s.heading, s.text) for s in original.sections],
            [(s.heading, s.text) for s in variant.sections],
        )
        self.assertEqual(
            original.to_ai_markdown(max_tokens="full_text", asset_profile="all"),
            variant.to_ai_markdown(max_tokens="full_text", asset_profile="all"),
        )

    def test_apgeog_xml_preserves_author_abstract_and_textual_highlights(self) -> None:
        from bs4 import BeautifulSoup

        from tests.golden_corpus import golden_corpus_fixture_for_doi
        from tests.support.replay import build_article_from_fixture
        from tests.support.reviewed_publisher_content import _words

        # The source-origin audit marks this input unverified. This test checks
        # its supplied XML content, not authenticity of a publisher capture.
        doi = "10.1016/j.apgeog.2012.04.006"
        source = BeautifulSoup(_load_elsevier_golden_xml(doi), "xml")
        abstracts = source.find_all("abstract")
        self.assertEqual(
            [node.get("class") for node in abstracts], ["author", "graphical"]
        )
        self.assertEqual(abstracts[0].get("xml:lang"), "en")
        self.assertEqual(
            abstracts[1].find("section-title").get_text(strip=True), "Highlights"
        )
        self.assertIsNone(abstracts[1].find("figure"))
        self.assertEqual(
            [len(node.find_all("simple-para")) for node in abstracts], [1, 1]
        )
        expected = [
            _words(node.find("simple-para").get_text(" ", strip=True))
            for node in abstracts
        ]
        self.assertNotEqual(expected[0], expected[1])

        fixture = golden_corpus_fixture_for_doi(doi)
        article = build_article_from_fixture(fixture)
        rendered = [
            section for section in article.sections if section.kind == "abstract"
        ]
        self.assertEqual(
            [section.heading for section in rendered], ["Abstract", "Highlights"]
        )
        self.assertEqual([_words(section.text) for section in rendered], expected)
        self.assertEqual(_words(article.metadata.abstract), expected[0])
        markdown = _words(article.to_ai_markdown(max_tokens="full_text"))
        self.assertLess(markdown.index(expected[0]), markdown.index(expected[1]))

    def test_build_article_preserves_publisher_reference_labels(self) -> None:
        doi = "10.1016/j.agrformet.2024.109975"
        xml = _load_elsevier_golden_xml(doi)
        article = build_elsevier_article(xml, metadata={"doi": doi})
        entries = ET.fromstring(xml).findall(".//{*}bib-reference")
        self.assertEqual(len(article.references), len(entries))
        first_reference = article.references[0]
        self.assertEqual(first_reference.label, entries[0].findtext("{*}label"))
        text = re.sub(r'<a id="elsevier-[^"]+"></a>', "", first_reference.raw)
        self.assertTrue(text.startswith("Anav et al., 2015 A. Anav, P. Friedlingstein"))
        self.assertIn(
            "Spatiotemporal patterns of terrestrial gross primary production: a review",
            text,
        )
        self.assertIn("Reviews of Geophysics, 53(3): 785-818", text)
        self.assertEqual(first_reference.raw_identifier, "10.1002/2015RG000483")
        self.assertEqual(first_reference.canonical_doi, "10.1002/2015rg000483")
        self.assertIn(first_reference.raw_identifier, text)
        rendered = article.to_ai_markdown(max_tokens="full_text", include_refs="all")
        self.assertIn(first_reference.raw, rendered)
        self.assertNotIn(
            "- Spatiotemporal patterns of terrestrial gross primary production: a review",
            rendered,
        )

    def _assert_real_elsevier_display_formula_renders_as_formula_block(self) -> None:
        markdown = _render_elsevier_golden_markdown("10.1016/j.agrformet.2024.109975")

        self.assertIn("(26)", markdown)
        self.assertRegex(
            markdown,
            r"\$\$\nF_\{crit\} = \\sum(?:\\limits)?_\{t_\{p\}\}\^\{SOS_\{y0\}\}\s*R_\{f\}\n\$\$",
        )
        self.assertLess(markdown.index("(26)"), markdown.index("$$"))

    def test_elsevier_regression_32_preserves_independent_table_groups(self) -> None:
        doi = "10.1016/j.apgeog.2012.04.006"
        structure = _build_elsevier_golden_structure(doi)

        assert structure is not None
        table = next(
            entry
            for entry in structure.inputs.sources.registry.objects.values()
            if entry.label == "Table 1"
        )
        groups = table.parts
        markdown = _render_elsevier_golden_markdown(doi)
        self.assertEqual(markdown.count("**Table 1**"), 1)
        rendered = markdown.split("**Table 1**", 1)[1].split("**Table 2**", 1)[0]
        self.assertEqual([len(group.grid[0]) for group in groups], [3, 5])
        self.assertEqual(
            [[len(region.rows) for region in group.groups] for group in groups],
            [[1, 5], [2, 19]],
        )
        self.assertEqual(len(re.findall(r"(?m)^\| -+(?:\s+\|.*)$", rendered)), 1)
        self.assertEqual(rendered.count("<table>"), 1)
        self.assertLess(rendered.index("| ---"), rendered.index("<table>"))
        second = BeautifulSoup(rendered, "html.parser").table
        self.assertEqual(len(second.thead.find_all("tr")), 2)
        self.assertEqual(len(second.tbody.find_all("tr")), 19)
        self.assertEqual(
            structure.semantic_losses.table_fallback_count,
            0,
        )
        self.assertEqual(
            structure.semantic_losses.table_layout_degraded_count,
            0,
        )

        root = ET.fromstring(_load_elsevier_golden_xml(doi))
        source_table = next(
            node
            for node in root.iter()
            if isinstance(node.tag, str)
            and xml_local_name(node.tag) == "table"
            and any(
                xml_local_name(child.tag) == "label"
                and elsevier_document.normalize_text("".join(child.itertext()))
                == "Table 1"
                for child in list(node)
                if isinstance(child.tag, str)
            )
        )
        self.assertEqual(
            [
                sum(
                    1
                    for row in group.iter()
                    if isinstance(row.tag, str)
                    and xml_local_name(row.tag) in {"row", "tr"}
                )
                for group in source_table.iter()
                if isinstance(group.tag, str) and xml_local_name(group.tag) == "tgroup"
            ],
            [6, 21],
        )

    def test_elsevier_regression_97_renders_wbgt_t_at_groups_in_order(self) -> None:
        doi = "10.1016/j.envres.2018.12.059"
        structure = _build_elsevier_golden_structure(doi)

        assert structure is not None
        table = next(
            entry
            for entry in structure.inputs.sources.registry.objects.values()
            if entry.label == "Table 2"
        )
        rendered = (
            _render_elsevier_golden_markdown(doi)
            .split("**Table 2**", 1)[1]
            .split("**Table 3**", 1)[0]
        )
        self.assertEqual(
            [[len(region.rows) for region in group.groups] for group in table.parts],
            [[3, 18]] * 3,
        )
        groups = BeautifulSoup(rendered, "html.parser").find_all("table")
        self.assertEqual(
            [g.th.get_text(strip=True) for g in groups], ["(a) WBGT", "(b) T", "(c) AT"]
        )
        self.assertEqual([g.th.get("colspan") for g in groups], ["11", "13", "13"])
        self.assertEqual(
            [len(group.tbody.find_all("tr")) for group in groups], [18, 18, 18]
        )
        self.assertLess(rendered.index("(a) WBGT"), rendered.index("(b) T"))
        self.assertLess(rendered.index("(b) T"), rendered.index("(c) AT"))
        self.assertEqual(structure.semantic_losses.table_fallback_count, 0)
        self.assertEqual(structure.semantic_losses.table_layout_degraded_count, 0)

        root = ET.fromstring(_load_elsevier_golden_xml(doi))
        source_table = next(
            node
            for node in root.iter()
            if isinstance(node.tag, str)
            and xml_local_name(node.tag) == "table"
            and any(
                xml_local_name(child.tag) == "label"
                and elsevier_document.normalize_text("".join(child.itertext()))
                == "Table 2"
                for child in list(node)
                if isinstance(child.tag, str)
            )
        )
        self.assertEqual(
            [
                sum(
                    1
                    for row in group.iter()
                    if isinstance(row.tag, str)
                    and xml_local_name(row.tag) in {"row", "tr"}
                )
                for group in source_table.iter()
                if isinstance(group.tag, str) and xml_local_name(group.tag) == "tgroup"
            ],
            [21, 21, 21],
        )

    def test_elsevier_regression_42_uses_two_official_formula_images(self) -> None:
        doi = "10.1016/j.uclim.2019.100528"
        assets = _elsevier_assets.extract_elsevier_asset_references(
            _load_elsevier_golden_xml(doi)
        )
        self.assertEqual(
            [
                (a["anchor_key"], a["formula_source"])
                for a in assets
                if a.get("kind") == "formula"
            ],
            [("fx1", "native_image"), ("fx2", "native_image")],
        )
        structure = _build_elsevier_golden_structure(doi)

        assert structure is not None
        article = build_elsevier_article(
            _load_elsevier_golden_xml(doi), metadata={"doi": doi}
        )
        formula_lines = [
            line
            for line in article.to_ai_markdown(max_tokens="full_text").splitlines()
            if line.startswith("![Formula](")
        ]
        self.assertEqual(len(formula_lines), 2)
        self.assertTrue(any("fx1_lrg.jpg" in line for line in formula_lines))
        self.assertTrue(any("fx2_lrg.jpg" in line for line in formula_lines))
        self.assertEqual(structure.semantic_losses.formula_fallback_count, 2)
        self.assertEqual(structure.semantic_losses.formula_missing_count, 0)
        self.assertFalse(
            any(
                "[Formula unavailable" in section.text
                for section in structure.body_sections
            )
        )

        self.assertEqual(article.quality.confidence, "medium")
        self.assertIn("formula_fallback_present", article.quality.flags)

    def test_elsevier_real_multilevel_header_keeps_both_source_rows(self) -> None:
        markdown = _render_elsevier_golden_markdown("10.1016/j.rse.2024.114346")
        table = BeautifulSoup(markdown, "html.parser").table
        upper, lower = table.thead.find_all("tr")
        self.assertEqual(
            [c.get_text(strip=True) for c in upper.find_all("th")],
            ["Region", "Freeze-up date", "Break-up date", "Ice duration"],
        )
        self.assertEqual(upper.th.get("rowspan"), "2")
        self.assertEqual(
            [c.get("colspan") for c in upper.find_all("th")[1:]], ["2"] * 3
        )
        self.assertEqual(
            [c.get_text(" ", strip=True) for c in lower.find_all("th")],
            ["Mean value (DOY)", "Trend (days per decade)"] * 2
            + ["Mean value (days)", "Trend (days per decade)"],
        )
        self.assertNotIn("Region", table.tbody.get_text())

    def test_elsevier_real_complex_table_records_successful_normalization(
        self,
    ) -> None:
        doi = "10.1016/j.jhydrol.2021.126210"
        article = build_elsevier_article(
            _load_elsevier_golden_xml(doi), metadata={"doi": doi}
        )
        self.assertEqual(article.quality.semantic_losses.table_layout_degraded_count, 0)
        self.assertNotIn("table_layout_degraded", article.quality.flags)
        table = next(
            o for o in article.object_registry.objects.values() if o.label == "Table 1"
        )
        self.assertNotIn(table.parts[0].status, {"missing", "unresolved"})

    def _render_real_elsevier_appendix_markdown(self) -> str:
        return _render_elsevier_golden_markdown(
            "10.1016/j.rse.2026.115369",
            assets=[
                {
                    "asset_type": "appendix_image",
                    "source_ref": "fx1",
                    "path": "figure-a1.jpg",
                }
            ],
        )

    def _assert_real_elsevier_appendix_figure_renders_as_figure_block(self) -> None:
        markdown = self._render_real_elsevier_appendix_markdown()
        appendix_section = markdown[markdown.index("\n## Appendix") :]

        self.assertIn("![Figure A.1](figure-a1.jpg)", appendix_section)
        self.assertIn(
            "Map of the locations of the offshore wind farms Vindeby, Horns Rev. 1, and Alpha Ventus, and three FINO meteorological masts.",
            appendix_section,
        )

    def _assert_real_elsevier_appendix_figure_stays_in_appendix_when_referenced_from_body(
        self,
    ) -> None:
        markdown = self._render_real_elsevier_appendix_markdown()
        body_reference_idx = markdown.index("indicates locations.")
        appendix_idx = markdown.index("\n## Appendix")
        figure_idx = markdown.index("![Figure A.1](figure-a1.jpg)")

        self.assertLess(body_reference_idx, appendix_idx)
        self.assertLess(appendix_idx, figure_idx)

    def _assert_real_elsevier_appendix_table_renders_as_markdown_table(self) -> None:
        markdown = self._render_real_elsevier_appendix_markdown()
        appendix_section = markdown[markdown.index("\n## Appendix") :]

        self.assertIn("Table A.1", appendix_section)
        self.assertIn(
            "List of publications on SAR-based wind resources using Envisat ASAR, ERS, and R-1.",
            appendix_section,
        )
        assert_markdown_table_row(
            self,
            appendix_section,
            ["Reference", "SAR", "Location"],
            allow_more_cells=True,
        )

    def test_elsevier_appendix_figure_renders_as_figure_block(self) -> None:
        self._assert_real_elsevier_appendix_figure_renders_as_figure_block()

    def test_elsevier_appendix_reference_keeps_asset_in_appendix(self) -> None:
        self._assert_real_elsevier_appendix_figure_stays_in_appendix_when_referenced_from_body()

    def test_elsevier_appendix_table_renders_as_markdown_table(self) -> None:
        self._assert_real_elsevier_appendix_table_renders_as_markdown_table()

    def test_real_supplementary_e_component_from_golden_xml_is_listed(self) -> None:
        markdown = _render_elsevier_golden_markdown(
            "10.1016/j.ecolind.2024.112140",
            assets=[
                {
                    "asset_type": "supplementary",
                    "source_ref": "mmc1",
                    "path": "mmc1.docx",
                }
            ],
        )

        self.assertNotIn("### Supplementary data", markdown)
        self.assertIn("## Supplementary Materials", markdown)
        self.assertIn("[Supplementary Data 1](mmc1.docx)", markdown)

    def test_real_author_manuscript_alias_is_registered_and_rendered_once(self) -> None:
        doi = "10.1016/j.ecolind.2024.112140"
        xml_body = _load_elsevier_golden_xml(doi)
        assets = [
            asset
            for asset in _elsevier_assets.extract_elsevier_asset_references(xml_body)
            if asset["asset_type"] == "supplementary"
        ]
        self.assertEqual([asset["source_ref"] for asset in assets], ["mmc1", "am"])
        self.assertEqual(
            [asset["source_kind"] for asset in assets], ["object", "object"]
        )
        self.assertEqual(
            [asset["filename_hint"] for asset in assets],
            ["1-s2.0-S1470160X24005971-mmc1.docx", "1-s2.0-S1470160X24005971-am.pdf"],
        )
        for asset in assets:
            asset["path"] = asset["filename_hint"]
        article = build_elsevier_article(xml_body, assets=assets, metadata={"doi": doi})
        manuscript = next(
            o
            for o in article.object_registry.objects.values()
            if o.origins[0].source.role == "accepted_manuscript"
        )
        self.assertEqual(
            [o.role for o in manuscript.origins], ["definition", "reference"]
        )
        self.assertEqual(
            [
                o.source.node_path.split("/")[-1].split("[")[0]
                for o in manuscript.origins
            ],
            ["object", "attachment"],
        )
        supplements = [
            asset for asset in article.assets if asset.kind == "supplementary"
        ]
        self.assertEqual(
            [asset.path for asset in supplements], [asset["path"] for asset in assets]
        )
        markdown = article.to_ai_markdown(max_tokens="full_text", asset_profile="all")
        self.assertEqual(markdown.count(f"]({assets[1]['path']})"), 1)
        self.assertEqual(
            markdown.count(f"[Supplementary Data 1]({assets[0]['path']})"), 1
        )

    def test_real_graphical_abstract_stays_inside_abstract_region(
        self,
    ) -> None:
        doi = "10.1016/j.scitotenv.2022.158499"
        article = build_elsevier_article(
            _load_elsevier_golden_xml(doi),
            metadata={"doi": doi},
            assets=[
                {"asset_type": "image", "source_ref": "gr1", "path": "gr1.jpg"},
                {
                    "asset_type": "graphical_abstract",
                    "source_ref": "ga1",
                    "path": "ga1.jpg",
                },
            ],
        )
        self.assertTrue(any(a.path == "gr1.jpg" for a in article.assets))
        graphical = next(a for a in article.assets if a.path == "ga1.jpg")
        self.assertEqual(graphical.section, "abstract")
        self.assertEqual(graphical.render_state, "inline")
        self.assertIn(
            "ga1.jpg",
            "\n".join(s.text for s in article.sections if s.kind == "abstract"),
        )
        self.assertNotIn(
            "ga1.jpg",
            "\n".join(s.text for s in article.sections if s.kind != "abstract"),
        )

    def _render_real_elsevier_body_table_markdown(self) -> str:
        return _render_elsevier_golden_markdown("10.1016/j.jhydrol.2021.126210")

    def _assert_real_elsevier_body_table_is_inserted_near_reference(self) -> None:
        markdown = self._render_real_elsevier_body_table_markdown()
        reference_idx = markdown.index(
            "The detailed information on the hydro-meteorological data"
        )
        caption_idx = markdown.index("Study area and data used in this study.")
        header_idx = markdown.index(
            "<tr><th>Type</th><th>Location</th><th>Station</th>"
        )
        self.assertLess(reference_idx, caption_idx)
        self.assertLess(caption_idx, header_idx)
        self.assertLess(header_idx - reference_idx, 500)

    def _assert_real_elsevier_complex_body_table_prefers_normalized_markdown_over_image_fallback(
        self,
    ) -> None:
        markdown = self._render_real_elsevier_body_table_markdown()

        table = BeautifulSoup(markdown, "html.parser").table
        first, second = table.tbody.find_all("tr")[:2]
        self.assertEqual(
            [
                (cell.get_text(strip=True), cell.get("rowspan"))
                for cell in first.find_all("td")
                if cell.get("rowspan")
            ],
            [
                ("Hydrometric", "6"),
                ("China", "2"),
                (
                    "Water Conservancy and Electric Power Bureau, Guangdong Province, China",
                    "2",
                ),
            ],
        )
        self.assertEqual(
            [c.get_text(strip=True) for c in second.find_all("td")],
            ["Jiuzhou", "385", "1960–2006", "23°04′12″N", "114°35′24″E"],
        )
        self.assertNotIn("Merged table spans were semantically expanded", markdown)
        self.assertNotIn("- Table 1: None", markdown)
        self.assertNotIn("![Table 1]", markdown)

    def _assert_real_elsevier_consumed_table_is_not_appended_by_article_model(
        self,
    ) -> None:
        doi = "10.1016/j.jhydrol.2021.126210"
        article = build_elsevier_article(
            _load_elsevier_golden_xml(doi), metadata={"doi": doi}
        )
        rendered = article.to_ai_markdown(asset_profile="body")

        self.assertTrue(
            any(
                asset.kind == "table" and asset.render_state == "inline"
                for asset in article.assets
            )
        )
        self.assertEqual(article.quality.semantic_losses.table_layout_degraded_count, 0)
        self.assertNotIn("table_layout_degraded", article.quality.flags)
        self.assertNotIn("table_semantic_loss", article.quality.flags)
        self.assertNotIn("## Additional Tables", rendered)
        self.assertEqual(rendered.count("Study area and data used in this study."), 1)

    def _assert_unreferenced_body_table_is_listed_in_additional_tables(self) -> None:
        xml_body = b"""<?xml version="1.0"?>
<full-text-retrieval-response xmlns="http://www.elsevier.com/xml/svapi/article/dtd" xmlns:ce="http://www.elsevier.com/xml/common/dtd">
  <body>
    <ce:sections>
      <ce:section>
        <ce:section-title>Results</ce:section-title>
        <ce:para>Main text only.</ce:para>
      </ce:section>
    </ce:sections>
    <ce:floats>
      <ce:table id="t0005">
        <ce:label>Table 1</ce:label>
        <ce:caption>
          <ce:simple-para>Floating table.</ce:simple-para>
        </ce:caption>
        <tgroup cols="2">
          <thead>
            <row>
              <entry>A</entry>
              <entry>B</entry>
            </row>
          </thead>
          <tbody>
            <row>
              <entry>1</entry>
              <entry>2</entry>
            </row>
          </tbody>
        </tgroup>
      </ce:table>
    </ce:floats>
  </body>
</full-text-retrieval-response>
"""

        markdown = build_elsevier_markdown(xml_body)

        self.assertIn("Main text only.", markdown)
        self.assertIn("## Additional Tables", markdown)
        self.assertIn("Floating table.", markdown)
        self.assertEqual(markdown.count("**Table 1**"), 1)
        assert_markdown_table_row(self, markdown, ["A", "B"])
        assert_markdown_table_row(self, markdown, ["1", "2"])

    def test_elsevier_golden_fixture_classifies_data_and_code_availability_sections(
        self,
    ) -> None:
        doi = "10.1016/j.rse.2025.114648"
        article = build_elsevier_article(
            _load_elsevier_golden_xml(doi), metadata={"doi": doi}
        )
        section_pairs = [
            (section.heading, section.kind) for section in article.sections
        ]
        self.assertIn(("Data availability", "data_availability"), section_pairs)
        self.assertIn(("Code availability", "code_availability"), section_pairs)

    def test_elsevier_table_placement_contracts(self) -> None:
        cases = [
            (
                "real_body_table_inserted_near_reference",
                self._assert_real_elsevier_body_table_is_inserted_near_reference,
            ),
            (
                "real_complex_body_table_prefers_normalized_markdown",
                self._assert_real_elsevier_complex_body_table_prefers_normalized_markdown_over_image_fallback,
            ),
            (
                "real_consumed_table_not_appended_by_article_model",
                self._assert_real_elsevier_consumed_table_is_not_appended_by_article_model,
            ),
            (
                "synthetic_unreferenced_float_table",
                self._assert_unreferenced_body_table_is_listed_in_additional_tables,
            ),
        ]

        for label, assertion in cases:
            with self.subTest(label=label):
                assertion()

    def test_elsevier_real_display_formula_renders_as_formula_block(self) -> None:
        self._assert_real_elsevier_display_formula_renders_as_formula_block()


def test_elsevier_original_mathml_sample_has_no_independent_formula_supplements() -> (
    None
):
    xml = golden_criteria_asset(
        "10.1016/j.rse.2025.114648", "original.xml"
    ).read_bytes()
    refs = _elsevier_assets.extract_elsevier_asset_references(xml)
    assert refs
    assert not [a for a in refs if a["asset_type"] == "supplementary"]
    assert not [a for a in refs if a.get("object_type") == "ALTIMG"]


def test_persisted_supplementary_appendices_keep_each_source_entry_once():
    from bs4 import BeautifulSoup

    for suffix in (
        "ecolind.2023.110326",
        "ecolind.2024.112140",
        "jhydrol.2021.126210",
        "rse.2024.114346",
        "scitotenv.2022.158499",
    ):
        doi = "10.1016/j." + suffix
        source = BeautifulSoup(
            golden_criteria_asset(doi, "original.xml").read_bytes(), "xml"
        )
        markdown = golden_criteria_asset(doi, "extracted.md").read_text()
        components = source.find("appendices").find_all("e-component")
        assert components
        for component in components:
            label = (component.find("label") or component.find("alt-text")).get_text(
                strip=True
            )
            locator = component.find("link")["locator"]
            links = re.findall(r"\[([^\]]+)\]\(([^)]+)\)", markdown)
            matches = [(name, url) for name, url in links if "-" + locator + "." in url]
            assert len(matches) == 1 and matches[0][0] == label
            for text in component.find_parent("para").find_all(
                string=True, recursive=False
            ):
                if intro := text.strip():
                    assert intro in markdown
            if caption := component.find("caption"):
                assert (
                    " ".join(caption.stripped_strings).replace("\xa0", " ") in markdown
                )


def test_archived_external_data_link_keeps_source_label_and_destination():
    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import build_article_from_fixture

    fixture = golden_corpus_fixture_for_doi("10.1016/j.ecolind.2023.110326")
    root = ET.parse(fixture.raw_path)
    xml_href = "{http://www.w3.org/1999/xlink}href"
    link = next(
        node
        for node in root.findall(".//{*}body//{*}inter-ref")
        if "%23" in node.attrib[xml_href]
    )
    article = build_article_from_fixture(fixture)
    expected = f"[{''.join(link.itertext()).strip()}]({link.attrib[xml_href]})"
    owner = next(s for s in article.sections if expected in s.text)
    assert owner.kind == "body"
    assert article.to_ai_markdown(max_tokens="full_text").count(expected) == 1


@pytest.mark.parametrize(
    "suffix",
    [
        "agrformet.2024.109975",
        "agrformet.2024.110321",
        "apgeog.2012.04.006",
        "edumed.2018.09.002",
        "envres.2018.12.059",
        "jhydrol.2021.126210",
        "jhydrol.2023.130125",
        "rse.2025.114648",
        "rse.2026.115369",
        "uclim.2019.100528",
    ],
)
def test_xml_reference_authors_and_source_links_follow_archived_nodes(suffix, subtests):
    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import build_article_from_fixture

    fixture = golden_corpus_fixture_for_doi("10.1016/j." + suffix)
    source = ET.fromstring(fixture.raw_path.read_bytes())
    entries = source.findall(".//{*}bib-reference")
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    assert len(article.references) == len(entries)
    modes = {
        mode: article.to_ai_markdown(include_refs=mode, max_tokens="full_text")
        for mode in ("all", "top1", "none")
    }
    for i, (entry, ref) in enumerate(zip(entries, article.references, strict=True)):
        fields = [
            "et al."
            if node.tag.endswith("}et-al")
            else "…"
            if node.tag.endswith("}ellipsis")
            else " ".join(" ".join(node.itertext()).split())
            for node in entry.findall("{*}reference/{*}contribution/{*}authors/*")
        ]
        links = entry.findall(".//{*}inter-ref")
        marked_authors = bool(
            {"et al.", "…"}.intersection(fields) or len(set(fields)) < len(fields)
        )
        if not marked_authors and not links:
            continue
        with subtests.test(entry=entry.get("id")):
            if marked_authors:
                assert ", ".join(fields) in ref.raw
            for link in links:
                href = link.get("{http://www.w3.org/1999/xlink}href")
                label = "".join(link.itertext()).strip()
                # Markdown URLs percent-encode non-ASCII path and fragment text.
                escaped = quote(href, safe=":/?#[]@!$&'()*+,;=%")
                assert unquote(escaped) == unquote(href)
                bound = f"[{label}]({escaped})"
                assert ref.raw.count(bound) == 1
                assert bound + (link.tail or "").rstrip() in ref.raw
                if href.startswith("https://doi.org/"):
                    assert ref.doi == href.removeprefix("https://doi.org/").lower()
            assert ref.raw in modes["all"]
            assert (ref.raw in modes["top1"]) == (i == 0)
            assert ref.raw not in modes["none"]


def test_article_api_preamble_hypothesis_panels_and_appendix_cells(tmp_path):
    import hashlib
    import json

    from markdown_it import MarkdownIt

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers.crossref import CrossrefClient
    from paper_fetch.providers.elsevier import ElsevierClient
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.workflow.acceptance.source_audit import audit_source
    from tests.support.canonical_content import source_xml_soup
    from tests.support.elsevier_routes import ReplayTransport
    from tests.support.replay import freeze_reading_artifacts
    from tests.support.verification.source_audit import audit_source as verify_fields

    doi = "10.1016/j.ssci.2025.106899"
    provenance = golden_criteria_asset(doi, "acquisition/provenance.json")
    (record,) = json.loads(provenance.read_bytes())["records"]
    raw = golden_criteria_asset(doi, record["body_file"]).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == record["sha256"]
    source = source_xml_soup(raw)
    assert source.select_one("coredata > doi").get_text(strip=True) == doi
    meta = {"doi": doi, "title": source.select_one("coredata > title").get_text()}
    transport = ReplayTransport(raw)
    client = ElsevierClient(transport, {"ELSEVIER_API_KEY": "replay"})
    with RuntimeContext(
        env={},
        transport=transport,
        download_dir=tmp_path,
        asset_profile="none",
        clients={"crossref": CrossrefClient(transport, {})},
    ) as context:
        context.initialize_deadline(120)
        result = client.fetch_result(
            doi, meta, tmp_path, asset_profile="none", context=context
        )
    assert result.article.source == "elsevier_xml" and result.content.body == raw
    article = article_from_payload(json.loads(result.article.to_json()))
    assert not audit_source(result.content, article)["checks"]["issues"]
    assert not verify_fields(result.content, article)["checks"]["issues"]
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "none", root=tmp_path
    )
    assert not checks.publication.issues and not checks.issues
    sections = {
        s["section_id"]: s for s in json.loads(files["sections.json"])["sections"]
    }
    objects = json.loads(files["objects.json"])["objects"]
    body = files["body.md"]

    def excerpt(entry):
        return body[entry["start_byte"] : entry["end_byte"]].decode()

    def text(node):
        return " ".join(node.get_text().split())

    for entry, ref in zip(
        source.select("bib-reference"), article.references, strict=True
    ):
        if title := entry.select_one("host maintitle > italic"):
            rendered = BeautifulSoup(MarkdownIt().renderInline(ref.raw), "lxml")
            assert text(title) in [text(n) for n in rendered.select("em")]
            assert ref.raw.encode() in body
    for section in article.sections:
        if section.continuation_of:
            first = sections[section.continuation_of]
            assert section.source_scope_id == first["source_scope_id"]
            assert section.parent_id == first["parent_id"]

    # The six paragraphs precede every numbered section, with no wrapper heading.
    original = source.select_one("article > body > sections")
    lead = original.find_all("para", recursive=False)
    intro = next(s for s in article.sections if s.kind == "body")
    assert not intro.heading and len(lead) == 6
    visible = MarkdownIt().render(excerpt(sections[intro.section_id]))
    assert [text(n) for n in BeautifulSoup(visible, "lxml").select("p")] == [
        text(n) for n in lead
    ]
    top = original.find_all("section", recursive=False)
    (hypothesis_node,) = original.select("para > enunciation")
    for i, node in enumerate(top, start=1):
        (section,) = [
            s
            for s in article.sections
            if s.rich_heading
            and s.source_selector
            and s.source_selector.endswith(f"/sections[1]/section[{i}]")
        ]
        entry = sections[section.section_id]
        assert section.parent_id is None and entry["parent_id"] is None
        assert entry["start_byte"] >= sections[intro.section_id]["end_byte"]
        if node is hypothesis_node.find_parent("section"):
            label = text(hypothesis_node.find("label"))
            hypothesis = text(hypothesis_node.select_one("para > italic"))
            expected = f"{label}\n\n*{hypothesis}*"
            assert section.text.count(expected) == excerpt(entry).count(expected) == 1
            assert body.count(expected.encode()) == 1

    # Compare the source locator, the selected high-resolution object and
    # the actual destination at each native float anchor, including 4a–5c.
    figures = {n["id"]: n for n in source.select("article > floats > figure")}
    urls = {
        n["ref"]: n.get_text(strip=True)
        for n in source.select('objects > object[type="IMAGE-HIGH-RES"]')
    }
    positions = []
    for anchor in source.select("article > body float-anchor"):
        key = anchor["refid"]
        if key not in figures:
            continue
        figure = figures[key]
        locator = figure.find("link")["locator"]
        (obj,) = [o for o in objects if o["source_anchor"] == key]
        assert obj["kind"] == "figure" and obj["region"] == "body"
        (rep,) = obj["representations"]
        assert rep["source_locator"]["source_ref"] == locator
        assert rep["source_locator"]["url"] == urls[locator]
        (use,) = [u for u in obj["occurrences"] if u["role"] == "inline_media"]
        assert use["representation_id"] == rep["representation_id"]
        assert use["section_id"] == obj["section_id"]
        assert urls[locator] in excerpt(use)
        assert body.count(urls[locator].encode()) == 1
        positions.append(use["start_byte"])
    assert len(positions) == len(figures) == 10 and positions == sorted(positions)

    # One questionnaire prints numbers as text, the other uses list labels.
    plain, labelled = source.select("article > body > appendices table")
    for table in (plain, labelled):
        (obj,) = [o for o in objects if o["source_anchor"] == table["id"]]
        assert obj["region"] == "appendix"
        (use,) = [u for u in obj["occurrences"] if u["role"] == "table_body"]
        assert use["section_id"] == obj["section_id"]
        cells = BeautifulSoup(excerpt(use), "lxml").select("td")
        for cell, native in zip(cells, table.select("entry"), strict=True):
            if table is plain:
                assert not cell.find("dl") and text(cell) == text(native)
            else:
                (marker,) = cell.select("dl > dt")
                (line,) = cell.select("dl > dd > p")
                assert text(marker) == text(native.select_one("list-item > label"))
                assert text(line) == text(native.select_one("list-item > para"))


def test_wrapped_elsevier_list_items_keep_their_sibling_text_and_source_order(tmp_path):
    from dataclasses import replace

    from tests.golden_corpus import (
        build_article_from_fixture,
        golden_corpus_fixture_for_doi,
    )
    from tests.support.markdown_presentation import visible_markdown

    fixture = golden_corpus_fixture_for_doi("10.1016/j.agrformet.2024.109975")
    root = ET.fromstring(fixture.raw_path.read_bytes())
    listing = root.find(".//{*}body//{*}list")
    items = listing.findall("{*}list-item")
    assert len(items) == 5
    expected = [
        " ".join("".join(item.find("{*}para").itertext()).split()) for item in items
    ]
    wrapper = ET.SubElement(listing, "wrapper")
    for item in items:
        listing.remove(item)
        wrapper.append(item)
    listing.text = "Conditions for these estimates."
    wrapper.tail = "End of the estimates."
    path = tmp_path / "wrapped-list.xml"
    path.write_bytes(ET.tostring(root))
    binding = dict(
        fixture.baseline_input,
        path=str(path),
        route_kind="xml",
        source_url=fixture.source_url,
    )
    article = build_article_from_fixture(
        replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
    )
    (owner,) = [s for s in article.sections if listing.text in s.text]
    assert owner.kind == "body"
    final = article.to_ai_markdown(
        asset_profile="none", include_refs="none", max_tokens="full_text"
    )
    for text in (owner.text, final):
        visible = visible_markdown(text)
        pos = 0
        for marker in [listing.text, *expected, wrapper.tail]:
            assert visible.count(marker) == 1
            pos = visible.index(marker, pos) + len(marker)


@pytest.mark.parametrize(
    "suffix, roles",
    [
        ("agrformet.2024.109975", ("data_availability", "back_matter")),
        ("ecolind.2024.112140", ("back_matter", "back_matter")),
        ("scitotenv.2022.158499", ("back_matter", "back_matter")),
        ("uclim.2019.100528", ("back_matter", "back_matter")),
    ],
)
def test_terminal_declaration_group_stays_in_place_with_original_contribution_edges(
    suffix, roles
):
    from tests.golden_corpus import (
        build_article_from_fixture,
        golden_corpus_fixture_for_doi,
    )
    from tests.support.markdown_presentation import visible_markdown

    fixture = golden_corpus_fixture_for_doi("10.1016/j." + suffix)
    root = ET.fromstring(fixture.raw_path.read_bytes())
    research, first, last = root.findall(".//{*}body/{*}sections/{*}section")[-3:]
    assert research.findtext("{*}label")
    assert all(n.find("{*}label") is None for n in (first, last))
    headings = [n.findtext("{*}section-title") for n in (first, last)]
    article = build_article_from_fixture(fixture)
    rows = [s for s in article.sections if s.heading in headings]
    assert [s.heading for s in rows] == headings
    assert tuple(s.kind for s in rows) == roles
    rendered = visible_markdown(article.to_ai_markdown(max_tokens="full_text"))
    assert (
        rendered.index(headings[0])
        < rendered.index(headings[1])
        < rendered.rindex("References")
    )
    if headings[0] == "Author contributions":
        p = first.find("{*}para")
        original = " ".join("".join(p.itertext()).split())
        (contribution,) = [
            r for r in article.metadata.contributions if r.record_id == p.get("id")
        ]
        people = article.metadata.author_records
        owners = [a.author_id for a in people if a.display_name in original]
        assert len(owners) == (8 if suffix.startswith("scitotenv") else 0)
        assert (
            contribution.source_text == original and contribution.author_ids == owners
        )
        assert [
            a.author_id for a in people if p.get("id") in a.contribution_ids
        ] == owners
        assert (
            visible_markdown(rows[0].text) == original and rendered.count(original) == 1
        )
    markers = [
        n.get("id") for s in (first, last) for n in s.iterfind(".//{*}grant-sponsor")
    ]
    assert [
        f.funding_id for f in article.metadata.funding if f.funding_id in markers
    ] == markers

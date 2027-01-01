from __future__ import annotations

import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from bs4 import BeautifulSoup

from paper_fetch.extraction import xml_nodes
from paper_fetch.extraction.mathml import render_presentation_mathml
from paper_fetch.providers import (
    _article_markdown_elsevier_document as elsevier_document,
)
from paper_fetch.providers import _elsevier_assets, _elsevier_xml
from paper_fetch.providers import (
    _elsevier_xml_rules as elsevier_rules,
)
from paper_fetch.providers._article_markdown_common import render_inline_text
from paper_fetch.runtime import RuntimeContext
from tests.golden_criteria import golden_criteria_scenario_asset
from tests.support.elsevier_routes import (
    build_elsevier_article,
    build_elsevier_markdown,
)


def _load_elsevier_scenario_xml(name: str) -> bytes:
    return golden_criteria_scenario_asset(name, "original.xml").read_bytes()


class ElsevierMarkdownTests(unittest.TestCase):
    def test_xml_name_matching_preserves_provider_specific_name_forms(self) -> None:
        self.assertEqual(xml_nodes.xml_local_name("title"), "title")
        self.assertEqual(
            xml_nodes.xml_local_name("{urn:paper-fetch:test}title"),
            "title",
        )
        self.assertEqual(
            xml_nodes.xml_local_name("ce:title"),
            "ce:title",
        )

        colon_only = ET.Element("root")
        colon_only.append(ET.Comment("non-element nodes must remain ignored"))
        ET.SubElement(colon_only, "ce:title").text = "Colon title"
        self.assertIsNone(xml_nodes.first_child(colon_only, "title"))

        for style, prefix in (
            ("plain", ""),
            ("clark", "{urn:paper-fetch:test}"),
            ("colon", "ce:"),
        ):
            with self.subTest(style=style):
                root = ET.Element("root")
                root.append(ET.Comment("non-element nodes must remain ignored"))
                formula = ET.SubElement(root, f"{prefix}formula")
                ET.SubElement(
                    formula,
                    f"{prefix}link",
                    {"locator": "fx1"},
                )
                resource = ET.SubElement(
                    root,
                    f"{prefix}object",
                    {
                        "ref": "fx1_lrg.jpg",
                        "type": "IMAGE-HIGH-RES",
                        "mimetype": "image/jpeg",
                    },
                )
                resource.text = f"https://example.test/{style}.jpg"

                references = _elsevier_assets.extract_elsevier_asset_references(
                    b"", xml_root=root
                )

                self.assertEqual(len(references), 1)
                self.assertEqual(references[0]["asset_type"], "image")
                self.assertEqual(
                    references[0]["source_url"],
                    f"https://example.test/{style}.jpg",
                )

    def test_elsevier_document_module_remains_importable(self) -> None:
        self.assertTrue(callable(elsevier_document.build_article_structure))

    def test_elsevier_cached_xml_root_is_reused_read_only(self) -> None:
        xml_body = b"""
        <full-text-retrieval-response xmlns:ce="http://www.elsevier.com/xml/common/dtd">
          <ce:object ref="gr1" type="image" category="thumbnail" mimetype="image/jpeg">https://example.test/gr1.jpg</ce:object>
        </full-text-retrieval-response>
        """
        context = RuntimeContext(env={})

        root = _elsevier_xml.elsevier_xml_root_from_payload(
            xml_body,
            context=context,
            source_url="https://example.test/article",
        )
        cached_root = _elsevier_xml.elsevier_xml_root_from_payload(
            xml_body,
            context=context,
            source_url="https://example.test/article",
        )

        self.assertIs(root, cached_root)
        assert root is not None
        before = ET.tostring(root)
        references = _elsevier_assets.extract_elsevier_asset_references(
            xml_body,
            context=context,
            source_url="https://example.test/article",
            xml_root=root,
        )

        self.assertEqual(ET.tostring(root), before)
        self.assertEqual(references[0]["source_ref"], "gr1")
        self.assertEqual(references[0]["source_url"], "https://example.test/gr1.jpg")

    def test_elsevier_structure_builder_rejects_malformed_xml(self) -> None:
        structure = elsevier_document.build_article_structure(
            metadata={"doi": "10.1016/test"},
            xml_body=b"<article>",
        )
        self.assertIsNone(structure)

    def test_elsevier_asset_group_recognizes_author_manuscript_aliases(self) -> None:
        for value in (
            "am",
            "am.pdf",
            "1-s2.0-S1470160X24005971-am",
            "1-s2.0-S1470160X24005971-am.pdf",
            " AM.PDF ",
            "https://api.elsevier.com/content/object/eid/1-s2.0-S1470160X24005971-AM.PDF?httpAccept=%2A%2F%2A#download",
        ):
            with self.subTest(value=value):
                self.assertEqual(
                    elsevier_rules.infer_elsevier_asset_group_key(value), "am"
                )
        for value, expected in (
            ("am1.docx", "am1"),
            ("1-s2.0-S1470160X24005971-am1.docx", "am1"),
            ("frame123.pdf", "frame123.pdf"),
            ("am.docx", "am.docx"),
            ("exam.pdf", "exam.pdf"),
            ("paper-am.pdf", "paper-am.pdf"),
            (
                "1-s2.0-S1470160X24005971-am.pdf.bak",
                "1-s2.0-s1470160x24005971-am.pdf.bak",
            ),
        ):
            with self.subTest(value=value):
                self.assertEqual(
                    elsevier_rules.infer_elsevier_asset_group_key(value), expected
                )

    def test_elsevier_references_fall_back_without_skipping_bib_entries(self) -> None:
        root = ET.fromstring(
            """
<root>
  <bib-reference id="bib1">
    <label>1</label>
    <reference>
      <contribution><title><maintitle>Structured title</maintitle></title></contribution>
      <host><sourcetitle>Structured Journal</sourcetitle><date>2024</date></host>
    </reference>
  </bib-reference>
  <bib-reference id="bib2">
    <label>2</label>
    <source-text>Raw fallback reference text for the second citation.</source-text>
  </bib-reference>
  <bib-reference id="bib3">
    <label>3</label>
  </bib-reference>
</root>
"""
        )

        root.tag = "article"
        ET.SubElement(root, "body").append(ET.fromstring("<para>A test body.</para>"))
        references = build_elsevier_article(ET.tostring(root)).references

        self.assertEqual(len(references), 3)
        self.assertTrue(
            references[0].raw.startswith(
                '1. <a id="elsevier-bib1"></a>2024. Structured title'
            )
        )
        self.assertEqual(
            references[1].raw,
            '2. <a id="elsevier-bib2"></a>Raw fallback reference text for the second citation.',
        )
        self.assertEqual(
            references[2].raw,
            '3. <a id="elsevier-bib3"></a>\\[Reference text unavailable\\]',
        )

    def test_article_preserves_inline_elsevier_figures(self) -> None:
        xml_body = b"""<?xml version="1.0"?>
<full-text-retrieval-response xmlns="http://www.elsevier.com/xml/svapi/article/dtd" xmlns:ce="http://www.elsevier.com/xml/common/dtd">
  <body>
    <ce:sections>
      <ce:section>
        <ce:section-title>Results</ce:section-title>
        <ce:para>Observed patterns are shown in <ce:cross-ref refid="fig1">Fig. 1</ce:cross-ref>.</ce:para>
      </ce:section>
    </ce:sections>
    <ce:floats>
      <ce:figure id="fig1">
        <ce:label>Fig. 1</ce:label>
        <ce:caption>
          <ce:simple-para>Observed response figure.</ce:simple-para>
        </ce:caption>
        <ce:link locator="gr1" />
      </ce:figure>
    </ce:floats>
  </body>
</full-text-retrieval-response>
"""
        article = build_elsevier_article(
            xml_body,
            assets=[
                {
                    "asset_type": "image",
                    "source_ref": "gr1",
                    "path": "body_assets/figure-preserve-fig1.jpeg",
                }
            ],
        )
        self.assertEqual(len(article.assets), 1)
        self.assertEqual(article.assets[0].render_state, "inline")
        rendered = article.to_ai_markdown(asset_profile="body", max_tokens="full_text")

        self.assertEqual(
            rendered.count("![Figure 1](body_assets/figure-preserve-fig1.jpeg)"), 1
        )
        self.assertIn("Observed response figure.", rendered)
        self.assertNotIn("## Additional Figures", rendered)

    def test_article_preserves_remote_elsevier_figure_links_without_local_assets(
        self,
    ) -> None:
        xml_body = b"""<?xml version="1.0"?>
<full-text-retrieval-response xmlns="http://www.elsevier.com/xml/svapi/article/dtd" xmlns:ce="http://www.elsevier.com/xml/common/dtd">
  <body>
    <ce:sections>
      <ce:section>
        <ce:section-title>Results</ce:section-title>
        <ce:para>Observed patterns are shown in <ce:cross-ref refid="fig1">Fig. 1</ce:cross-ref>.</ce:para>
      </ce:section>
    </ce:sections>
    <ce:floats>
      <ce:figure id="fig1">
        <ce:label>Fig. 1</ce:label>
        <ce:caption>
          <ce:simple-para>Observed response figure.</ce:simple-para>
        </ce:caption>
        <ce:link locator="gr1" />
      </ce:figure>
    </ce:floats>
  </body>
</full-text-retrieval-response>
"""
        remote_url = (
            "https://api.elsevier.com/content/object/eid/gr1?httpAccept=%2A%2F%2A"
        )
        root = ET.fromstring(xml_body)
        ET.SubElement(
            root, "object", ref="gr1", type="IMAGE-HIGH-RES"
        ).text = remote_url
        article = build_elsevier_article(ET.tostring(root))
        self.assertIsNone(article.assets[0].path)
        rendered = article.to_ai_markdown(asset_profile="none", max_tokens="full_text")

        self.assertEqual(rendered.count(f"![Figure 1]({remote_url})"), 1)
        self.assertEqual(article.assets[0].original_url, remote_url)

    def test_mathml_nested_subscripts_are_grouped_for_katex(self) -> None:
        math_node = ET.fromstring(
            """
<mml:math xmlns:mml="http://www.w3.org/1998/Math/MathML">
  <mml:msub>
    <mml:msub>
      <mml:mi>NDVI</mml:mi>
      <mml:mrow>
        <mml:mi>d</mml:mi>
        <mml:mo>-</mml:mo>
        <mml:mi>w</mml:mi>
      </mml:mrow>
    </mml:msub>
    <mml:mi>cli</mml:mi>
  </mml:msub>
</mml:math>
"""
        )

        expression = render_presentation_mathml(math_node)

        self.assertEqual(expression, r"{\mathrm{NDVI}_{d - w}}_{\mathrm{cli}}")

    def _assert_inline_math_symbols_in_paragraph_do_not_repeat_as_display_blocks(
        self,
    ) -> None:
        xml_body = _load_elsevier_scenario_xml("elsevier_formula_inline_display")

        markdown = build_elsevier_markdown(xml_body)

        self.assertIn(
            "Air temperature ($T$) and dewpoint temperature ($T_{d}$) were used:",
            markdown,
        )
        self.assertIn("where $c_{1}$ is constant.", markdown)
        self.assertRegex(markdown, r"\$\$\n\\mathrm\{VPD\} = T\n\$\$")
        self.assertNotIn("$$\nT\n$$", markdown)
        self.assertNotIn("$$\nT_{d}\n$$", markdown)
        self.assertNotIn("$$\nc_{1}\n$$", markdown)

    def _assert_formula_placeholder_is_visible_and_counted_when_conversion_fails(
        self,
    ) -> None:
        xml_body = _load_elsevier_scenario_xml("elsevier_formula_missing")

        structure = elsevier_document.build_article_structure(
            metadata={
                "doi": "10.1016/formula-missing",
                "title": "Formula Missing Example",
                "landing_page_url": "https://example.test/article",
            },
            xml_body=xml_body,
        )

        assert structure is not None
        self.assertIn(
            "[Formula unavailable: (1)]",
            "\n".join(section.text for section in structure.body_sections),
        )
        self.assertEqual(structure.semantic_losses.formula_missing_count, 1)
        self.assertIn(
            "- (1): Formula could not be converted; an explicit placeholder was inserted.",
            structure.conversion_notes,
        )

    def test_elsevier_formula_locator_uses_highest_priority_official_objects(
        self,
    ) -> None:
        xml_body = b"""
<full-text-retrieval-response
    xmlns:ce="http://www.elsevier.com/xml/common/dtd"
    xmlns:xlink="http://www.w3.org/1999/xlink"
    xmlns:xocs="http://www.elsevier.com/xml/xocs/dtd">
  <ce:object ref="fx1_sml.jpg" type="IMAGE-DOWNSAMPLED" mimetype="image/jpeg">https://example.test/fx1-small.jpg</ce:object>
  <ce:object ref="fx1_lrg.jpg" type="IMAGE-HIGH-RES" mimetype="image/jpeg">https://example.test/fx1-large.jpg</ce:object>
  <ce:object ref="fx2_lrg.jpg" type="IMAGE-HIGH-RES" mimetype="image/jpeg">https://example.test/fx2-large.jpg</ce:object>
  <originalText><xocs:doc><xocs:serial-item><article><body>
    <ce:sections><ce:section><ce:section-title>Methods</ce:section-title>
      <ce:formula><ce:label>(1)</ce:label><ce:link locator="fx1"/></ce:formula>
      <ce:formula><ce:label>(2)</ce:label><ce:link xlink:href="objects/fx2_lrg.jpg"/></ce:formula>
    </ce:section></ce:sections>
  </body></article></xocs:serial-item></xocs:doc></originalText>
</full-text-retrieval-response>
"""

        references = _elsevier_assets.extract_elsevier_asset_references(xml_body)
        structure = elsevier_document.build_article_structure(
            metadata={"doi": "10.1016/formula-images", "title": "Formula images"},
            xml_body=xml_body,
        )

        assert structure is not None
        markdown = build_elsevier_markdown(xml_body)
        self.assertIn("![Formula](https://example.test/fx1-large.jpg)", markdown)
        self.assertIn("![Formula](https://example.test/fx2-large.jpg)", markdown)
        self.assertNotIn("fx1-small.jpg", markdown)
        self.assertNotIn("[Formula unavailable", markdown)
        self.assertEqual(structure.semantic_losses.formula_fallback_count, 2)
        self.assertEqual(structure.semantic_losses.formula_missing_count, 0)
        self.assertEqual([a["kind"] for a in structure.assets], ["formula", "formula"])
        self.assertEqual(
            {reference["asset_type"] for reference in references},
            {"image"},
        )

    def test_elsevier_formula_locator_without_object_keeps_missing_placeholder(
        self,
    ) -> None:
        xml_body = b"""
<full-text-retrieval-response
    xmlns:ce="http://www.elsevier.com/xml/common/dtd"
    xmlns:xocs="http://www.elsevier.com/xml/xocs/dtd">
  <originalText><xocs:doc><xocs:serial-item><article><body>
    <ce:sections><ce:section><ce:section-title>Methods</ce:section-title>
      <ce:formula><ce:label>(9)</ce:label><ce:link locator="fx9"/></ce:formula>
    </ce:section></ce:sections>
  </body></article></xocs:serial-item></xocs:doc></originalText>
</full-text-retrieval-response>
"""

        structure = elsevier_document.build_article_structure(
            metadata={"doi": "10.1016/formula-missing-object", "title": "Missing"},
            xml_body=xml_body,
        )

        assert structure is not None
        self.assertIn(
            "[Formula unavailable: (9)]",
            "\n".join(section.text for section in structure.body_sections),
        )
        self.assertEqual(structure.semantic_losses.formula_fallback_count, 0)
        self.assertEqual(structure.semantic_losses.formula_missing_count, 1)

    def test_elsevier_formula_classification_leaves_ordinary_appendix_fx_unchanged(
        self,
    ) -> None:
        xml_body = b"""
<full-text-retrieval-response
    xmlns:ce="http://www.elsevier.com/xml/common/dtd"
    xmlns:xocs="http://www.elsevier.com/xml/xocs/dtd">
  <ce:object ref="fx1_lrg.jpg" type="IMAGE-HIGH-RES" mimetype="image/jpeg">https://example.test/fx1-large.jpg</ce:object>
  <originalText><xocs:doc><xocs:serial-item><article><body>
    <ce:appendices><ce:appendix>
      <ce:figure><ce:label>Figure A.1</ce:label><ce:link locator="fx1"/></ce:figure>
    </ce:appendix></ce:appendices>
  </body></article></xocs:serial-item></xocs:doc></originalText>
</full-text-retrieval-response>
"""

        references = _elsevier_assets.extract_elsevier_asset_references(xml_body)

        self.assertEqual(len(references), 1)
        self.assertEqual(references[0]["asset_type"], "appendix_image")

    def test_elsevier_formula_locator_prefers_downloaded_local_asset(self) -> None:
        xml_body = b"""
<full-text-retrieval-response
    xmlns:ce="http://www.elsevier.com/xml/common/dtd"
    xmlns:xocs="http://www.elsevier.com/xml/xocs/dtd">
  <ce:object ref="fx1_lrg.jpg" type="IMAGE-HIGH-RES" mimetype="image/jpeg">https://example.test/fx1-large.jpg</ce:object>
  <originalText><xocs:doc><xocs:serial-item><article><body>
    <ce:sections><ce:section><ce:section-title>Methods</ce:section-title>
      <ce:formula><ce:label>(1)</ce:label><ce:link locator="fx1"/></ce:formula>
    </ce:section></ce:sections>
  </body></article></xocs:serial-item></xocs:doc></originalText>
</full-text-retrieval-response>
"""

        markdown = build_elsevier_markdown(
            xml_body,
            assets=[
                {
                    "asset_type": "image",
                    "source_ref": "fx1_lrg.jpg",
                    "source_url": "https://example.test/fx1-large.jpg",
                    "path": "formula-1.jpg",
                }
            ],
        )

        self.assertIn("![Formula](formula-1.jpg)", markdown)
        self.assertNotIn("![Formula](https://example.test/fx1-large.jpg)", markdown)
        self.assertNotIn("## Figures", markdown)

    def test_elsevier_multi_tgroup_mixed_results_count_only_failed_group(
        self,
    ) -> None:
        xml_body = b"""
<full-text-retrieval-response
    xmlns:ce="http://www.elsevier.com/xml/common/dtd"
    xmlns:xocs="http://www.elsevier.com/xml/xocs/dtd">
  <originalText><xocs:doc><xocs:serial-item><article><body>
    <ce:sections><ce:section><ce:section-title>Results</ce:section-title>
      <ce:table id="tbl1">
        <ce:label>Table 1</ce:label>
        <ce:caption><ce:simple-para>Grouped risks.</ce:simple-para></ce:caption>
        <tgroup cols="2">
          <colspec colname="a1"/><colspec colname="a2"/>
          <thead>
            <row><entry namest="a1" nameend="a2">(a) WBGT</entry></row>
            <row><entry colname="a1">Day</entry><entry colname="a2">Risk</entry></row>
          </thead>
          <tbody><row><entry colname="a1">1</entry><entry colname="a2">Low</entry></row></tbody>
        </tgroup>
        <tgroup cols="2">
          <colspec colname="b1"/><colspec colname="b2"/>
          <thead><row><entry colname="b1">Day</entry><entry colname="b1">T</entry></row></thead>
          <tbody><row><entry colname="b1">2</entry><entry colname="b2">30</entry></row></tbody>
        </tgroup>
        <tgroup cols="3">
          <colspec colname="c1"/><colspec colname="c2"/><colspec colname="c3"/>
          <thead>
            <row><entry namest="c1" nameend="c3">(c) AT</entry></row>
            <row><entry colname="c1">Day</entry><entry colname="c2">Min</entry><entry colname="c3">Max</entry></row>
          </thead>
          <tbody><row><entry colname="c1">3</entry><entry colname="c2">29</entry><entry colname="c3">32</entry></row></tbody>
        </tgroup>
      </ce:table>
    </ce:section></ce:sections>
  </body></article></xocs:serial-item></xocs:doc></originalText>
</full-text-retrieval-response>
"""

        structure = elsevier_document.build_article_structure(
            metadata={"doi": "10.1016/grouped-table", "title": "Grouped table"},
            xml_body=xml_body,
        )

        assert structure is not None
        markdown = build_elsevier_markdown(xml_body)
        self.assertEqual(markdown.count("Table 1"), 1)
        self.assertEqual(markdown.count("Grouped risks."), 1)
        self.assertLess(markdown.index("(a) WBGT"), markdown.index("<th>Day"))
        self.assertLess(
            markdown.index('data-grid-status="unresolved"'), markdown.index("(c) AT")
        )
        self.assertEqual(markdown.count('data-grid-status="unresolved"'), 1)
        tables = BeautifulSoup(markdown, "html.parser").find_all("table")
        self.assertEqual(len(tables), 3)
        self.assertEqual(
            [t.get("data-grid-status") for t in tables], [None, "unresolved", None]
        )
        self.assertEqual([t.th.get("colspan") for t in tables], ["2", None, "3"])
        unresolved = tables[1]
        self.assertEqual(
            [c.get_text(strip=True) for c in unresolved.find_all("td")], ["2", "30"]
        )
        self.assertLess(markdown.index("(c) AT"), markdown.rindex("<th>Day"))
        self.assertEqual(structure.semantic_losses.table_fallback_count, 0)
        self.assertEqual(structure.semantic_losses.table_layout_degraded_count, 1)

    def test_elsevier_overlapping_cals_columns_retain_original_unresolved_rows(
        self,
    ) -> None:
        xml_body = b"""
<full-text-retrieval-response xmlns:ce="http://www.elsevier.com/xml/common/dtd">
  <coredata><dc:title xmlns:dc="http://purl.org/dc/elements/1.1/">Table fallback</dc:title></coredata>
  <originalText>
    <xocs:doc xmlns:xocs="http://www.elsevier.com/xml/xocs/dtd">
      <xocs:serial-item><article><body><ce:sections><ce:section>
        <ce:section-title>Results</ce:section-title>
        <ce:table id="tbl1">
          <ce:label>Table 1</ce:label>
          <ce:caption><ce:simple-para>Overlapping columns.</ce:simple-para></ce:caption>
          <tgroup cols="2">
            <colspec colname="c1"/><colspec colname="c2"/>
            <thead><row><entry colname="c1">A</entry><entry colname="c1">B</entry></row></thead>
            <tbody><row><entry colname="c1">1</entry><entry colname="c2">2</entry></row></tbody>
          </tgroup>
        </ce:table>
      </ce:section></ce:sections></body></article></xocs:serial-item>
    </xocs:doc>
  </originalText>
</full-text-retrieval-response>
"""

        markdown = build_elsevier_markdown(xml_body)

        table = BeautifulSoup(markdown, "html.parser").table
        self.assertEqual(table["data-grid-status"], "unresolved")
        self.assertEqual(
            [
                [c.get_text(strip=True) for c in tr.find_all(["th", "td"])]
                for tr in table.find_all("tr")
            ],
            [["A", "B"], ["1", "2"]],
        )
        self.assertNotIn("- A: 1; B: 2", markdown)
        structure = elsevier_document.build_article_structure(
            metadata={"doi": "10.1016/test", "title": "Table fallback"},
            xml_body=xml_body,
        )
        assert structure is not None
        self.assertIn(
            "Table 1",
            "\n".join(structure.conversion_notes),
        )
        self.assertEqual(structure.semantic_losses.table_fallback_count, 0)
        self.assertEqual(structure.semantic_losses.table_layout_degraded_count, 1)
        self.assertEqual(structure.semantic_losses.table_semantic_loss_count, 0)

    def test_elsevier_inline_boundary_newlines_are_normalized(self) -> None:
        fragment = ET.fromstring(
            """
<fragment xmlns:ce="http://www.elsevier.com/xml/common/dtd">
  Fig. 2<ce:break/>, Table 1<ce:break/>) and <ce:italic>HD</ce:italic><ce:break/>1 were normalized.
</fragment>
"""
        )

        text = render_inline_text(fragment)

        self.assertIn("Fig. 2<br>, Table 1<br>) and *HD*<br>1 were normalized.", text)
        self.assertNotIn("Fig. 2\n,", text)
        self.assertNotIn("Table 1\n)", text)

    def test_elsevier_xml_formatting_newlines_do_not_split_inline_operators(
        self,
    ) -> None:
        fragment = ET.fromstring(
            """
<fragment xmlns:ce="http://www.elsevier.com/xml/common/dtd">
  <ce:italic>r</ce:italic>
  <ce:hsp sp="0.25"/>=1.00; <ce:italic>T<ce:inf>leaf &lt;</ce:inf>
  <ce:hsp sp="0.25"/>T<ce:inf>air</ce:inf></ce:italic>.
</fragment>
"""
        )

        text = render_inline_text(fragment)

        self.assertEqual(text, "*r* =1.00; *T<sub>leaf &lt;</sub> T<sub>air</sub>*.")
        self.assertNotIn("*r*\n=", text)
        self.assertNotIn("<\n", text)

    def test_unmarked_inline_variables_are_not_inferred_as_subscripts(self) -> None:
        xml_body = b"""<?xml version="1.0"?>
<full-text-retrieval-response xmlns="http://www.elsevier.com/xml/svapi/article/dtd" xmlns:ce="http://www.elsevier.com/xml/common/dtd">
  <body>
    <ce:sections>
      <ce:section>
        <ce:section-title>Methods</ce:section-title>
        <ce:para>where <ce:italic>x</ce:italic>
<ce:italic>i</ce:italic>
and <ce:italic>x</ce:italic>
<ce:italic>j</ce:italic>
represent the grid unit values, and <ce:italic>t</ce:italic>
<ce:italic>m</ce:italic>
refers to the tie.</ce:para>
      </ce:section>
    </ce:sections>
  </body>
</full-text-retrieval-response>
"""

        markdown = build_elsevier_markdown(xml_body)

        self.assertIn(
            "where *x* *i* and *x* *j* represent the grid unit values",
            markdown,
        )
        self.assertIn("*t* *m* refers to the tie.", markdown)
        self.assertNotIn("where *x*\n*i*", markdown)
        self.assertNotIn("and *x*\n*j*", markdown)

    def test_graphical_abstract_assets_do_not_appear_in_additional_figures(
        self,
    ) -> None:
        xml_body = b"""<?xml version="1.0"?>
<full-text-retrieval-response xmlns="http://www.elsevier.com/xml/svapi/article/dtd" xmlns:ce="http://www.elsevier.com/xml/common/dtd" xmlns:xlink="http://www.w3.org/1999/xlink">
  <abstract>
    <ce:section>
      <ce:section-title>Graphical abstract</ce:section-title>
      <ce:para>
        <ce:display>
          <ce:figure id="gafig">
            <ce:label>Graphical Abstract</ce:label>
            <ce:link locator="ga1" xlink:type="simple" xlink:href="pii:test/ga1" />
          </ce:figure>
        </ce:display>
      </ce:para>
    </ce:section>
  </abstract>
  <body>
    <ce:sections>
      <ce:section>
        <ce:section-title>Results</ce:section-title>
        <ce:para>Body text only.</ce:para>
      </ce:section>
    </ce:sections>
    <ce:floats>
      <ce:figure id="f001">
        <ce:label>Fig. 1</ce:label>
        <ce:caption>
          <ce:simple-para>Body figure caption.</ce:simple-para>
        </ce:caption>
        <ce:link locator="gr1" xlink:type="simple" xlink:href="pii:test/gr1" />
      </ce:figure>
    </ce:floats>
  </body>
</full-text-retrieval-response>
"""

        with tempfile.TemporaryDirectory() as tmpdir:
            body_path = Path(tmpdir) / "body.jpg"
            ga_path = Path(tmpdir) / "ga.jpg"
            markdown = build_elsevier_markdown(
                xml_body,
                assets=[
                    {
                        "asset_type": "image",
                        "source_ref": "gr1",
                        "path": str(body_path),
                    },
                    {
                        "asset_type": "graphical_abstract",
                        "source_ref": "ga1",
                        "path": str(ga_path),
                    },
                ],
            )

        self.assertIn("## Additional Figures", markdown)
        self.assertIn(f"![Figure 1]({body_path})", markdown)
        self.assertIn("Body figure caption.", markdown)
        abstract, body = markdown.split("\n## Results\n", 1)
        self.assertIn("### Graphical abstract", abstract)
        self.assertEqual(abstract.count("ga.jpg"), 1)
        self.assertNotIn("ga.jpg", body)

    def test_graphical_abstract_only_document_does_not_create_additional_figures(
        self,
    ) -> None:
        xml_body = b"""<?xml version="1.0"?>
<full-text-retrieval-response xmlns="http://www.elsevier.com/xml/svapi/article/dtd" xmlns:ce="http://www.elsevier.com/xml/common/dtd" xmlns:xlink="http://www.w3.org/1999/xlink">
  <abstract>
    <ce:section>
      <ce:section-title>Graphical abstract</ce:section-title>
      <ce:para>
        <ce:display>
          <ce:figure id="gafig">
            <ce:label>Graphical Abstract</ce:label>
            <ce:link locator="ga1" xlink:type="simple" xlink:href="pii:test/ga1" />
          </ce:figure>
        </ce:display>
      </ce:para>
    </ce:section>
  </abstract>
  <body>
    <ce:sections>
      <ce:section>
        <ce:section-title>Results</ce:section-title>
        <ce:para>Body text only.</ce:para>
      </ce:section>
    </ce:sections>
  </body>
</full-text-retrieval-response>
"""

        with tempfile.TemporaryDirectory() as tmpdir:
            ga_path = Path(tmpdir) / "ga.jpg"
            markdown = build_elsevier_markdown(
                xml_body,
                assets=[
                    {
                        "asset_type": "graphical_abstract",
                        "source_ref": "ga1",
                        "path": str(ga_path),
                    }
                ],
            )

        self.assertIn("Body text only.", markdown)
        self.assertNotIn("## Additional Figures", markdown)
        abstract, body = markdown.split("\n## Results\n", 1)
        self.assertIn("### Graphical abstract", abstract)
        self.assertEqual(abstract.count("ga.jpg"), 1)
        self.assertNotIn("ga.jpg", body)

    def test_xml_multilingual_abstract_preserves_parallel_abstract_sections(
        self,
    ) -> None:
        xml_body = b"""<?xml version="1.0"?>
<full-text-retrieval-response xmlns="http://www.elsevier.com/xml/svapi/article/dtd" xmlns:ce="http://www.elsevier.com/xml/common/dtd">
  <abstract>
    <ce:section xml:lang="en">
      <ce:section-title>Abstract</ce:section-title>
      <ce:para>English abstract that should remain in the rendered markdown output.</ce:para>
    </ce:section>
    <ce:section xml:lang="pt">
      <ce:section-title>Resumo</ce:section-title>
      <ce:para>Resumo em portugues que deve permanecer como uma segunda secao de resumo.</ce:para>
    </ce:section>
  </abstract>
  <body>
    <ce:sections>
      <ce:section>
        <ce:section-title>Results</ce:section-title>
        <ce:para>English results paragraph that should remain in the final markdown output.</ce:para>
      </ce:section>
    </ce:sections>
  </body>
</full-text-retrieval-response>
"""

        markdown = build_elsevier_markdown(xml_body)

        self.assertIn("## Abstract", markdown)
        self.assertIn("## Resumo", markdown)
        self.assertIn("English abstract that should remain", markdown)
        self.assertIn("Resumo em portugues que deve permanecer", markdown)
        self.assertIn("English results paragraph that should remain", markdown)

    def test_xml_sibling_abstracts_preserve_structured_paragraphs_in_source_order(
        self,
    ) -> None:
        xml_body = b"""<article xmlns:ce="http://www.elsevier.com/xml/common/dtd">
  <ce:abstract>
    <ce:abstract-sec><ce:simple-para>Introduccion breve.</ce:simple-para></ce:abstract-sec>
    <ce:abstract-sec><ce:section-title>Objetivo</ce:section-title>
      <ce:simple-para>Evaluar <ce:italic>habilidades</ce:italic>.</ce:simple-para>
    </ce:abstract-sec>
  </ce:abstract>
  <ce:abstract xml:lang="en">
    <ce:abstract-sec><ce:section-title>Introduction</ce:section-title>
      <ce:simple-para>Short introduction.</ce:simple-para>
    </ce:abstract-sec>
    <ce:abstract-sec><ce:section-title>Objective</ce:section-title>
      <ce:simple-para>Assess <ce:italic>skills</ce:italic>.</ce:simple-para>
    </ce:abstract-sec>
  </ce:abstract>
  <body><ce:para>Body text.</ce:para></body>
</article>"""
        structure = elsevier_document.build_article_structure(
            metadata={"abstract": "Metadata fallback must not replace XML abstracts."},
            xml_body=xml_body,
        )

        self.assertIsNotNone(structure)
        assert structure is not None
        self.assertEqual(
            [(s.heading, s.level, s.text) for s in structure.abstract_sections],
            [
                ("Abstract", 2, "Introduccion breve."),
                ("Objetivo", 3, "Evaluar *habilidades*."),
                ("Abstract", 2, ""),
                ("Introduction", 3, "Short introduction."),
                ("Objective", 3, "Assess *skills*."),
            ],
        )
        self.assertEqual(
            [s.language for s in structure.abstract_sections[-3:]], ["en"] * 3
        )
        self.assertEqual(
            [section.text for section in structure.body_sections], ["Body text."]
        )

    def test_xml_non_english_only_article_is_preserved(self) -> None:
        xml_body = b"""<?xml version="1.0"?>
<full-text-retrieval-response xmlns="http://www.elsevier.com/xml/svapi/article/dtd" xmlns:ce="http://www.elsevier.com/xml/common/dtd">
  <abstract xml:lang="pt">
    <ce:section>
      <ce:section-title>Resumo</ce:section-title>
      <ce:para>Resumo em portugues que deve permanecer porque nao existe variante paralela em outro idioma.</ce:para>
    </ce:section>
  </abstract>
  <body>
    <ce:sections>
      <ce:section xml:lang="pt">
        <ce:section-title>Resultados</ce:section-title>
        <ce:para>Texto principal em portugues que deve permanecer no markdown final.</ce:para>
      </ce:section>
    </ce:sections>
  </body>
</full-text-retrieval-response>
"""

        markdown = build_elsevier_markdown(xml_body)

        self.assertIn("## Abstract", markdown)
        self.assertIn("Resumo em portugues que deve permanecer", markdown)
        self.assertIn("\n## Resultados\n", markdown)
        self.assertIn("Texto principal em portugues que deve permanecer", markdown)

    def test_build_article_structure_extracts_authors_from_author_groups(self) -> None:
        xml_body = golden_criteria_scenario_asset(
            "elsevier_author_groups_minimal", "original.xml"
        ).read_bytes()

        structure = elsevier_document.build_article_structure(
            metadata={
                "doi": "10.1016/test-authors",
                "title": "Elsevier Author Example",
                "landing_page_url": "https://example.test/article",
            },
            xml_body=xml_body,
        )

        self.assertIsNotNone(structure)
        assert structure is not None
        self.assertEqual(
            structure.metadata["authors"],
            ["Jane Doe", "Smith, J.", "Open Climate Consortium"],
        )

    def test_elsevier_inline_math_symbols_stay_inline(self) -> None:
        self._assert_inline_math_symbols_in_paragraph_do_not_repeat_as_display_blocks()

    def test_elsevier_formula_placeholder_is_visible_when_conversion_fails(
        self,
    ) -> None:
        self._assert_formula_placeholder_is_visible_and_counted_when_conversion_fails()

    def test_elsevier_complex_table_spans_are_normalized_without_quality_loss(
        self,
    ) -> None:
        xml_body = _load_elsevier_scenario_xml("elsevier_complex_table_span")

        markdown = build_elsevier_markdown(xml_body)

        table = BeautifulSoup(markdown, "html.parser").table
        self.assertEqual(table.find("th", string="Station group")["colspan"], "2")
        self.assertEqual(table.find("td", string="Hydrometric")["rowspan"], "2")
        self.assertEqual(
            [
                [c.get_text(strip=True) for c in tr.find_all("td")]
                for tr in table.tbody.find_all("tr")
            ],
            [["Hydrometric", "Station A", "10"], ["Station B", "20"]],
        )
        self.assertNotIn("Merged table spans were semantically expanded", markdown)

    def test_supplementary_display_keeps_source_section_and_caption(
        self,
    ) -> None:
        xml_body = _load_elsevier_scenario_xml("elsevier_supplementary_display")

        with tempfile.TemporaryDirectory() as tmpdir:
            asset_path = Path(tmpdir) / "supp.pdf"
            markdown = build_elsevier_markdown(
                xml_body,
                assets=[
                    {
                        "asset_type": "supplementary",
                        "source_ref": "mmc1",
                        "path": str(asset_path),
                    }
                ],
            )

        self.assertIn("\n## Results\n", markdown)
        self.assertIn("Core body text.", markdown)
        self.assertNotIn("### Supplementary data", markdown)
        self.assertNotIn("$$", markdown)
        self.assertEqual(markdown.count("## Supplementary data"), 1)
        self.assertEqual(markdown.count(f"[Supplementary material 1]({asset_path})"), 1)
        self.assertIn(
            f"## Supplementary data\n\n[Supplementary material 1]({asset_path})\n\nExtra dataset.",
            markdown,
        )

    def test_supplementary_asset_without_display_is_listed_as_supplementary_material(
        self,
    ) -> None:
        xml_body = _load_elsevier_scenario_xml("elsevier_supplementary_asset_only")

        # The archived scenario has no source anchor.  A download alone cannot
        # create one.  Add the publisher object as a separate minimal variant.
        with tempfile.TemporaryDirectory() as tmpdir:
            asset_path = Path(tmpdir) / "dataset.xlsx"
            downloads = [
                {
                    "asset_type": "supplementary",
                    "source_ref": "mmc2",
                    "path": str(asset_path),
                }
            ]
            unbound = build_elsevier_markdown(xml_body, assets=downloads)
            self.assertNotIn("dataset.xlsx", unbound)
            root = ET.fromstring(xml_body)
            ET.SubElement(
                root, "object", ref="mmc2", type="APPLICATION"
            ).text = "https://example.test/dataset.xlsx"
            markdown = build_elsevier_markdown(ET.tostring(root), assets=downloads)
        self.assertIn("Core body text.", markdown)
        self.assertIn("## Supplementary Materials", markdown)
        self.assertIn(f"[dataset.xlsx]({asset_path})", markdown)
        self.assertNotIn("## Additional Figures", markdown)


def test_elsevier_mathml_altimg_does_not_create_supplements_from_either_representation() -> (
    None
):
    xml = b"""<article xmlns:m="http://www.w3.org/1998/Math/MathML">
    <object ref="si1" type="ALTIMG" category="thumbnail">https://example.test/si1.svg</object>
    <attachment><attachment-type>ALTIMG</attachment-type><attachment-eid>1-s2.0-test-si1</attachment-eid><filename>si1.svg</filename></attachment>
    <m:math altimg="si1.svg"><m:mi>x</m:mi></m:math>
    <object ref="si2" type="SUPPLEMENTARY">https://example.test/si2.pdf</object>
    <attachment><attachment-eid>1-s2.0-test-si2</attachment-eid><filename>si2.pdf</filename></attachment>
    </article>"""
    refs = _elsevier_assets.extract_elsevier_asset_references(xml)
    assert len(refs) == 1
    assert refs[0]["source_ref"] == "si2"
    assert refs[0]["asset_type"] == "supplementary"


def test_supplement_identity_survives_asset_order_and_article_rendering(tmp_path):
    xml = b"""<article><body><para>Body text.</para>
      <e-component><label>Supporting DOCX</label><caption>Methods</caption><link locator="mmc1"/></e-component>
      <e-component><label>Supporting PDF</label><caption>Data</caption><link locator="mmc2"/></e-component>
    </body></article>"""
    assets = [
        {"asset_type": "supplementary", "source_ref": ref, "path": str(tmp_path / name)}
        for ref, name in [("mmc1", "methods.docx"), ("mmc2", "data.pdf")]
    ]
    for ordered in (assets, assets[::-1]):
        article = build_elsevier_article(xml, assets=ordered)
        assert [item.heading for item in article.assets] == [
            "Supporting DOCX",
            "Supporting PDF",
        ]
        assert [a.path for a in article.assets] == [a["path"] for a in assets]
        markdown = article.to_ai_markdown(max_tokens="full_text", asset_profile="all")
        assert f"[Supporting DOCX]({tmp_path / 'methods.docx'})" in markdown
        assert f"[Supporting PDF]({tmp_path / 'data.pdf'})" in markdown


def test_enunciations_and_note_continuations_stay_in_their_source_sections():
    from copy import deepcopy

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers._payloads import build_provider_payload
    from paper_fetch.providers.elsevier import ElsevierClient
    from tests.support.verification.source_audit import audit_source

    xml = b"""<full-text-retrieval-response><originalText><article><head/><body><sections>
        <section><label>3</label><section-title>Study</section-title>
        <para>First:<enunciation><label>RQ<sup>1</sup></label>
        <para>Which?</para></enunciation>Next:<enunciation><label>RQ2</label>
        <para>When?</para></enunciation>End.</para>
        <section><section-title>Measures</section-title>
        <para>Before.<footnote id="fn1"><label>1.</label>
        <note-para>Note.</note-para></footnote>After.</para></section>
        <section><section-title>Results</section-title><para>Next.</para></section>
        </section></sections></body></article></originalText></full-text-retrieval-response>"""
    doi = "10.1016/example"
    raw = build_provider_payload(
        provider="elsevier",
        route_kind="xml",
        source_url="https://api.elsevier.com/content/article/doi/" + doi,
        content_type="text/xml",
        body=xml,
    )
    model = ElsevierClient(None, {}).to_article_model({"doi": doi}, raw)
    article = article_from_payload(model.to_dict())
    section, child, note, continued, sibling = article.sections
    assert section.heading == "3 Study"
    assert section.text.split("\n\n") == [
        "First:",
        "RQ<sup>1</sup>",
        "Which?",
        "Next:",
        "RQ2",
        "When?",
        "End.",
    ]
    for i, marker in enumerate(section.segments[1::3], start=1):
        assert marker.source.node_path.endswith(f"/enunciation[{i}]/label[1]")
    assert (child.text, note.text, continued.text) == ("Before.", "1. Note.", "After.")
    assert (
        child.parent_id
        == continued.parent_id
        == sibling.parent_id
        == section.section_id
    )
    assert continued.continuation_of == child.section_id
    assert continued.source_scope_id == child.source_scope_id != sibling.source_scope_id

    def errors(candidate):
        return {
            i["code"] for i in audit_source(raw.content, candidate)["checks"]["issues"]
        }

    assert not errors(article)
    missing = deepcopy(article)
    missing.sections[0].segments = section.segments[:1] + section.segments[2:]
    assert "block_boundary_lost" in errors(missing)
    moved = deepcopy(article)
    moved.sections[3].source_scope_id = sibling.source_scope_id
    assert "section_owner_mismatch" in errors(moved)
    lost_note = deepcopy(article)
    lost_note.sections[2].segments = ()
    assert "block_boundary_lost" in errors(lost_note)


def test_journal_title_styling_ends_before_its_plain_tail_and_volume():
    xml = b"""<article><body><section><section-title>Study</section-title>
        <para>Test.</para></section></body><tail><bibliography><bib-reference>
        <reference><contribution><title><maintitle>Report</maintitle></title></contribution>
        <host><issue><series><title><maintitle><italic>Safety</italic> Science</maintitle></title>
        <volume-nr>49</volume-nr></series></issue></host>
        </reference></bib-reference></bibliography></tail></article>"""
    article = build_elsevier_article(xml)
    (ref,) = article.references
    assert ref.raw == "Report. *Safety* Science, 49"
    assert ref.raw in article.to_ai_markdown(max_tokens="full_text", include_refs="all")


def test_native_doi_link_needs_its_own_complete_target():
    from paper_fetch.models.schema import Reference
    from paper_fetch.models.segments import Link, Paragraph, SourceRef, Text
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.markdown_evidence import check_reference

    key = "10.2802/92077"
    label = f"http://dx.doi.org/{key}"
    source = SourceRef("primary", "/textref[1]", "reference")
    for target in (
        f"doi:{key}",
        f"doi:{key}x",
        f"doi://doi.org/{key}",
        f"urn:{key}",
        f"ftp://doi.org/{key}",
    ):
        item = Link(source, target, (Text(source, label),))
        ref = Reference(
            raw=f"[{label}]({target})",
            doi=key,
            segments=(Paragraph(source, (item,)),),
        )
        checks = Checks()
        check_reference(
            checks, ref, "- " + ref.raw, source="references/0", target="body.md"
        )
        if target == f"doi:{key}":
            assert not checks.issues
        else:
            assert any(i.code == "reference_target_mismatch" for i in checks.issues)


def test_preamble_is_a_sibling_of_sections_and_panels_keep_distinct_locators():
    xml = b"""<article><objects>
        <object ref="gr1b" type="IMAGE-HIGH-RES">https://example.test/b.jpg</object>
        <object ref="gr1" type="IMAGE-HIGH-RES">https://example.test/main.jpg</object>
        <object ref="gr1a" type="IMAGE-THUMBNAIL">https://example.test/thumb.gif</object>
        <object ref="gr1a" type="IMAGE-HIGH-RES">https://example.test/a.jpg</object>
        </objects><body><sections><para>Before.</para>
        <section><section-title>Study</section-title>
        <para>Inside.<float-anchor refid="f"/><float-anchor refid="fa"/>
        <float-anchor refid="fb"/></para>
        <section><section-title>Results</section-title><para>Nested.</para></section>
        </section></sections></body><floats>
        <figure id="f"><link locator="gr1"/></figure>
        <figure id="fa"><link locator="gr1a"/></figure>
        <figure id="fb"><link locator="gr1b"/></figure>
        </floats></article>"""
    article = build_elsevier_article(xml)
    intro, study, results = article.sections
    assert intro.text == "Before." and study.parent_id is None
    assert results.parent_id == study.section_id
    assert [
        (rep.source_locator["source_ref"], rep.source_locator["source_url"])
        for figure in article.object_registry.objects.values()
        for rep in figure.representations
    ] == [
        ("gr1", "https://example.test/main.jpg"),
        ("gr1a", "https://example.test/a.jpg"),
        ("gr1b", "https://example.test/b.jpg"),
    ]


def test_explicit_cell_labels_distinguish_numbered_items_and_preserve_order():
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.inline_fidelity import check_content, source_events

    original = ET.fromstring(
        "<entry><list><list-item><label>1.</label><para>A</para></list-item>"
        "<list-item><label>3.</label><para>B</para></list-item></list></entry>"
    )
    first = "<dt>1.</dt><dd><p>A</p></dd>"
    second = "<dt>3.</dt><dd><p>B</p></dd>"

    def issues(items):
        html = f"<table><tr><td><dl>{items}</dl></td></tr></table>"
        cell = BeautifulSoup(html, "lxml").td
        checks = Checks()
        check_content(
            checks,
            "entry",
            "body.md",
            source_events(original),
            source_events(cell, rendered=True),
            rendered=True,
            cell=True,
        )
        return checks.issues

    assert not issues(first + second)
    assert issues(first)
    assert issues(first + second.replace("3.", ""))
    assert issues(second + first)


def test_float_moved_beyond_its_list_is_detected_even_when_citation_survives():
    from paper_fetch.extraction.source_ledger import Resource
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import ListBlock
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.source_coverage import source_elements
    from tests.support.verification.xml_objects import check_float_anchors

    xml = b"""<article><body><section><section-title>Study</section-title>
        <para>See <cross-ref refid="f">Fig. 1</cross-ref><float-anchor refid="f"/>, then:
        <list><list-item><para>Measure the sample.</para></list-item></list></para>
        </section></body><floats><figure id="f"><label>Fig. 1</label>
        <caption><simple-para>Apparatus.</simple-para></caption><link locator="gr1"/>
        </figure></floats></article>"""
    resource = Resource("primary", "xml", xml)
    nodes = dict(source_elements(resource.parse()))
    article = article_from_payload(build_elsevier_article(xml).to_dict())
    checks = Checks()
    check_float_anchors(checks, resource, nodes, article)
    assert not checks.issues
    block = next(s for s in article.sections if s.heading == "Study")
    assert "See [Fig. 1](#elsevier-f), then:" in block.text
    assert isinstance(block.segments[-1], ListBlock)
    first, *definition, listing = block.segments
    block.segments = (first, listing, *definition)
    check_float_anchors(checks, resource, nodes, article)
    assert any(
        issue.gate == "G4" and issue.source.endswith("/float-anchor[1]")
        for issue in checks.issues
    )


def test_component_label_precedes_alt_text_but_both_remain_bound_to_the_link():
    from paper_fetch.extraction.source_ledger import Resource
    from paper_fetch.models.codec import article_from_payload
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.inline_fidelity import xml_targets
    from tests.support.verification.source_coverage import source_elements
    from tests.support.verification.xml_objects import check_xml_objects

    xml = b"""<article><object ref="mmc1" type="APPLICATION">https://example.org/a.docx</object>
      <object ref="mmc2" type="APPLICATION">https://example.org/b.docx</object>
      <body><para>Methods.</para>
      <e-component id="a"><label>Data</label><alt-text>Observation set</alt-text><link locator="mmc1"/></e-component>
      <e-component id="b"><alt-text>Image 1</alt-text><link locator="mmc2"/></e-component></body></article>"""
    resource = Resource("primary", "xml", xml)
    nodes = dict(source_elements(resource.parse()))
    article = article_from_payload(build_elsevier_article(xml).to_dict())
    registry = article.object_registry

    def problems():
        checks = Checks()
        check_xml_objects(checks, resource, nodes, registry, xml_targets(nodes))
        return checks.issues

    assert not problems()
    data, image = registry.objects.values()
    assert (data.label, data.source_alt) == ("Data", "Observation set")
    assert (image.label, image.source_alt) == ("Image 1", "Image 1")
    markdown = article.to_ai_markdown(max_tokens="full_text")
    assert "[Data](https://example.org/a.docx)" in markdown
    assert "[Image 1](https://example.org/b.docx)" in markdown
    data.source_alt = None
    image.label = "b.docx"
    assert {(i.gate, i.code, i.target) for i in problems()} == {
        ("G4", "object_binding_unresolved", o.object_id) for o in (data, image)
    }


def test_elsevier_download_diagnostics_survive_structure_and_article():
    xml = b"""<article>
      <object ref="gr1" type="IMAGE-HIGH-RES">https://example.test/gr1.png</object>
      <object ref="gr2" type="IMAGE-HIGH-RES">https://example.test/gr2.png</object>
      <object ref="tbl1" type="IMAGE-HIGH-RES">https://example.test/tbl1.png</object>
      <object ref="mmc1" type="APPLICATION">https://example.test/mmc1.png</object>
      <object ref="mmc2" type="APPLICATION">https://example.test/mmc2.png</object>
      <body><para>Body text.</para>
      <figure id="f1"><label>Figure 1</label><link locator="gr1"/></figure>
      <figure id="f2"><label>Figure 2</label><link locator="gr2"/></figure>
      <table id="t1"><label>Table 1</label><link locator="tbl1"/></table>
      <e-component><label>Data</label><link locator="mmc1"/></e-component>
      </body></article>"""
    diagnostics = {
        "asset_timing": {"total_ms": 123.5, "body_stream_ms": 100.0, "status": "saved"},
        "download_tier": "object_reference",
        "final_fetcher": "direct_http",
        "content_type": "image/png",
        "downloaded_bytes": 1024,
        "width": 640,
        "height": 480,
    }
    assets = [
        {
            **diagnostics,
            "asset_type": kind,
            "source_ref": ref,
            "path": f"/tmp/{ref}.png",
            "source_url": f"https://example.test/{ref}.png",
        }
        for kind, ref in [
            ("image", "gr1"),
            ("image", "gr2"),
            ("table_asset", "tbl1"),
            ("supplementary", "mmc1"),
            ("supplementary", "mmc2"),
        ]
    ]
    article = build_elsevier_article(xml, assets=assets)
    assert len(article.assets) == 5
    for asset in article.assets:
        assert {
            key: asset.asset_timing[key] for key in diagnostics["asset_timing"]
        } == diagnostics["asset_timing"]
        assert asset.download_tier == "object_reference"
        assert asset.final_fetcher == "direct_http"
        assert asset.downloaded_bytes == 1024
        assert asset.width == 640 and asset.height == 480
    assert [a.heading for a in article.assets if a.kind == "figure"] == [
        "Figure 1",
        "Figure 2",
    ]
    assert [a.heading for a in article.assets if a.kind == "table"] == ["Table 1"]
    assert (
        next(a for a in article.assets if a.kind == "supplementary").heading == "Data"
    )


def test_shared_image_locator_does_not_identify_the_downloaded_figure():
    from paper_fetch.providers._payloads import build_provider_payload
    from paper_fetch.providers.elsevier import ElsevierClient

    doi = "10.1016/test"
    meta = {"doi": doi, "title": "Steps"}
    xml = b"""<article><object ref="gr1" type="IMAGE-HIGH-RES">https://example.test/plate.png</object><body>
      <figure id="a"><label>Fig. A</label><link locator="gr1"/></figure>
      <figure id="b"><label>Fig. B</label><link locator="gr1"/></figure></body></article>"""
    raw = build_provider_payload(
        provider="elsevier",
        route_kind="xml",
        source_url="https://api.elsevier.com/content/article/doi/" + doi,
        content_type="text/xml",
        body=xml,
    )
    client = ElsevierClient(None, {})
    a = client.to_article_model(meta, raw)
    rows = raw.content.extracted_assets
    first, second = rows
    assert first["source_ref"] == second["source_ref"] == "gr1"
    assert first["object_id"] != second["object_id"]
    assert first["representation_id"] != second["representation_id"]
    assert [o.label for o in a.object_registry.objects.values()] == ["Fig. A", "Fig. B"]

    unbound = client.to_article_model(
        meta,
        raw,
        downloaded_assets=[{"kind": "figure", "source_ref": "gr1", "path": "b.png"}],
    )
    assert not unbound.object_registry.discovery_complete
    assert [item.path for item in unbound.assets] == [None, None]

    from paper_fetch.models.codec import article_from_payload

    bound = client.to_article_model(
        meta, raw, downloaded_assets=[dict(second, path="b.png")]
    )
    article = article_from_payload(bound.to_dict())
    assert article.object_registry.discovery_complete
    assert [item.path for item in article.assets] == [None, "b.png"]
    markdown = article.to_ai_markdown(max_tokens="full_text", asset_profile="body")
    assert (
        "![Figure](https://example.test/plate.png)\n\nFig. A\n\n![Figure](b.png)\n\nFig. B"
        in markdown
    )


def test_explicit_attachment_eid_is_counted_without_a_file_basename():
    from paper_fetch.extraction.attachment_ledger import discover_attachments
    from tests.support.verification.attachment_fidelity import (
        check_attachment_sources,
    )
    from tests.support.verification.fidelity import Checks

    xml = b"""<article><attachment>
    <attachment-eid>24680</attachment-eid><attachment-type>Supplementary</attachment-type>
    </attachment></article>"""
    args = dict(
        provider="elsevier", source_url="https://api.elsevier.com/content/article"
    )
    entries = discover_attachments(ET.fromstring(xml), **args)
    assert [item.targets for item in entries] == [("24680",)]
    checks = Checks()
    assert check_attachment_sources(
        checks, root=ET.fromstring(xml), entries=entries, **args
    )
    assert not checks.issues
    assert not check_attachment_sources(
        checks, root=ET.fromstring(xml), entries=(), **args
    )
    assert any(
        issue.gate == "G1" and issue.source.endswith("/attachment[1]")
        for issue in checks.issues
    )

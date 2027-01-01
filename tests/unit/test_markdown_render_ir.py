from __future__ import annotations

import unittest

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.markdown_render.formulas import (
    render_inline_latex_markdown,
)
from paper_fetch.markdown.inline_tokens import (
    RawMarkdownToken,
    TextToken,
    render_inline_tokens,
)
from paper_fetch.models.codec import article_from_payload, model_to_payload
from tests.support.html_fragment import fragment_article, render_fragment
from tests.support.table_evidence import xml_table_case


@pytest.mark.parametrize(
    ("latex", "expected"),
    [
        ("x+1", "$x+1$"),
        ("$x+1$", "$x+1$"),
        (r"\$75", r"$$\$75$$"),
        (r"\$", r"$$ \$ $$"),
        (r"\text{for $x>1$}", r"$$\text{for $x>1$}$$"),
        (r"\text{two $$ signs}", r"$$$\text{two $$ signs}$$$"),
        (r"$$\text{for $x>1$}$$", r"$$\text{for $x>1$}$$"),
    ],
)
def test_inline_formula_fences_preserve_internal_dollars(latex, expected):
    assert render_inline_latex_markdown(latex) == expected


@pytest.mark.parametrize(
    ("pieces", "expected"),
    [
        (("$x$", "$y$"), "$x$ $y$"),
        (("$x$", " ", "$y$"), "$x$ $y$"),
        (("$x$", "$y$", "$z$"), "$x$ $y$ $z$"),
        (("$x$", r"$$\text{for $x>1$}$$", "$y$"), r"$x$ $$\text{for $x>1$}$$ $y$"),
        (("$x$", "$$\ny\n$$", "$z$"), "$x$$$\ny\n$$$z$"),
        (("$x$", "`$a$$b$`", "$y$"), "$x$`$a$$b$`$y$"),
        ((r"\$75", "$x$", "$10"), r"\$75$x$$10"),
        (("price$", "$x$"), "price$$x$"),
    ],
)
def test_only_adjacent_inline_math_tokens_need_a_separator(pieces, expected):
    assert render_inline_tokens([RawMarkdownToken(p) for p in pieces]) == expected


def test_text_dollars_are_not_formula_tokens():
    assert render_inline_tokens([TextToken("$x$"), RawMarkdownToken("$y$")]) == "$x$$y$"


def test_formula_fallback_text_does_not_create_a_markdown_link():
    """A retained CHTML display can contain adjacent brackets and parentheses."""
    from markdown_it import MarkdownIt

    from paper_fetch.extraction.rich_text import read_blocks
    from paper_fetch.models.segments import Text, render_inline, render_segment

    root = BeautifulSoup(
        '<div><div class="formula display-formula" id="E2"><span class="MathJax_CHTML">'
        '<span class="mjx-math">Δ=[p+q](T+1)</span></span></div></div>',
        "lxml",
    )
    (block,) = read_blocks(root.div)
    (item,) = block.content
    assert isinstance(item, Text) and item.value == "Δ=[p+q](T+1)"
    assert item.source.role == "formula"
    visible = BeautifulSoup(
        MarkdownIt().render(render_segment(block).text), "html.parser"
    )
    assert not visible.find("a")
    assert visible.p.get_text() == "Δ=[p+q](T+1)"
    marker = "[Formula unavailable: (2)]"
    assert render_inline((Text(item.source, marker),)).text == marker


def test_inline_dollar_fences():
    from paper_fetch.markdown.math import render_inline_latex_markdown

    assert (
        render_inline_latex_markdown(r"P(SPI \unicode{x2A7D} - 1.64)")
        == r"$P(SPI \unicode{x2A7D} - 1.64)$"
    )


class MarkdownRenderIrTests(unittest.TestCase):
    def test_table_ir_round_trips_and_renders(self) -> None:
        _, registry, markdown = xml_table_case("""<table-wrap><label>Table 1</label>
          <caption><p>Observed values.</p></caption><table>
            <tr><th>A</th><th>B</th></tr>
            <tr><td>A</td><td>B</td></tr>
            <tr><td>1</td><td>2</td></tr>
          </table><table-wrap-foot><p>Footnote.</p></table-wrap-foot></table-wrap>""")
        (table,) = registry.objects.values()
        self.assertEqual(table.label, "Table 1")
        self.assertEqual(len(table.parts), 1)
        self.assertEqual(table.parts[0].format, "pipe_markdown")
        self.assertEqual(
            markdown.splitlines(),
            [
                "**Table 1**",
                "",
                "Observed values.",
                "",
                "| A   | B   |",
                "| --- | --- |",
                "| A   | B   |",
                "| 1   | 2   |",
                "",
                "Footnote.",
            ],
        )

    def test_table_renderer_consumes_headers_before_rows(self) -> None:
        _, _, markdown = xml_table_case("""<table>
           <tr><th>Column A</th><th>Column B</th></tr>
           <tr><td>value a</td><td>value b</td></tr></table>""")
        self.assertEqual(
            markdown.splitlines(),
            [
                "| Column A | Column B |",
                "| -------- | -------- |",
                "| value a  | value b  |",
            ],
        )

    def test_table_renderer_preserves_pipe_boundaries_and_explicit_empty(self) -> None:
        _, _, markdown = xml_table_case("""<table>
          <tr><th>Name</th><th>Value</th></tr>
          <tr><td>A|B</td><td>first<br/>second</td></tr>
          <tr><td>empty</td><td/></tr></table>""")
        self.assertIn(r"A\|B", markdown)
        self.assertIn("first<br>second", markdown)
        self.assertEqual(
            {line.replace(r"\|", "").count("|") for line in markdown.splitlines()}, {3}
        )
        self.assertEqual(markdown.splitlines()[-1].split("|")[-2].strip(), "")

    def test_empty_table_keeps_its_caption_and_marks_the_missing_body(self) -> None:
        _, registry, markdown = xml_table_case("""<table-wrap><label>Table 4</label>
            <caption><p>Unavailable table.</p></caption><table/></table-wrap>""")
        (table,) = registry.objects.values()
        self.assertEqual(table.table_body_status, "missing")
        self.assertIn("Unavailable table.", markdown)
        self.assertIn("The source table has no readable body.", markdown)
        self.assertNotIn("![", markdown)

    def test_irregular_rows_keep_physical_cells_without_assigning_keys(self) -> None:
        _, registry, markdown = xml_table_case("""<table-wrap><label>Table 5</label>
          <caption><p>Irregular values.</p></caption>
          <table><thead><tr><th colspan="2">Group A</th></tr>
          <tr><th>Name</th><th>Value</th></tr></thead>
          <tbody><tr><td>A</td><td>1</td></tr><tr><td>B</td></tr></tbody></table>
          <table-wrap-foot><p>Source note.</p></table-wrap-foot></table-wrap>""")
        (table,) = registry.objects.values()
        self.assertEqual(table.table_body_status, "unresolved")
        self.assertLess(
            markdown.index("Irregular values."), markdown.index("physical order")
        )
        self.assertLess(
            markdown.index("physical order"),
            markdown.index('<table data-grid-status="unresolved">'),
        )
        self.assertIn('<th data-source-colspan="2">Group A</th>', markdown)
        self.assertIn("<tr><td>A</td><td>1</td></tr>\n<tr><td>B</td></tr>", markdown)
        self.assertNotIn("Name: B", markdown)
        self.assertTrue(markdown.endswith("Source note."))

    def test_ordered_groups_share_metadata_and_degrade_individually(self) -> None:
        _, registry, markdown = xml_table_case("""<table-wrap><label>Table 6</label>
            <caption><p>Three heat indicators.</p></caption>
            <alternatives><graphic href="https://journal.example/table-6.png"/><table>
            <tgroup cols="2"><colspec colname="a"/><colspec colname="b"/>
                <thead><row><entry namest="a" nameend="b">(a) WBGT</entry></row>
                  <row><entry>Day</entry><entry>WBGT</entry></row></thead>
                <row><entry>1</entry><entry>28</entry></row></tgroup>
            <tgroup cols="2"><colspec colname="a"/><colspec colname="b"/>
                <thead><row><entry namest="a" nameend="b">(b) T</entry></row>
                  <row><entry>Day</entry><entry>T</entry></row></thead>
                <row><entry>2</entry><entry>30</entry></row><row><entry>3</entry></row></tgroup>
            <tgroup cols="3"><thead><row><entry>Day</entry><entry>Low</entry><entry>High</entry></row></thead>
             <row><entry>4</entry><entry>29</entry><entry>32</entry></row></tgroup>
            </table></alternatives><table-wrap-foot><p>Source note.</p></table-wrap-foot></table-wrap>""")
        (table,) = registry.objects.values()
        self.assertEqual(
            [p.status for p in table.parts], ["exact", "unresolved", "exact"]
        )
        self.assertEqual(markdown.count("**Table 6**"), 1)
        self.assertEqual(markdown.count("Three heat indicators."), 1)
        self.assertEqual(markdown.count("Source note."), 1)
        self.assertEqual(
            markdown.count("![Table 6](https://journal.example/table-6.png)"), 1
        )
        self.assertLess(markdown.index("(a) WBGT"), markdown.index(">28<"))
        self.assertLess(markdown.index(">28<"), markdown.index("(b) T"))
        self.assertLess(markdown.index("(b) T"), markdown.index(">30<"))
        self.assertLess(markdown.index(">3<"), markdown.index("| Day"))
        self.assertNotIn("Group 3", markdown)

    def test_figure_ir_round_trips_and_renders(self) -> None:
        soup = BeautifulSoup(
            '<article><figure><img src="figures/f1.png"><figcaption>Figure 1. Rendered figure.</figcaption></figure></article>',
            "lxml",
        )
        article = fragment_article(soup.article)
        restored = article_from_payload(model_to_payload(article))
        self.assertEqual(restored.assets[0].original_url, "figures/f1.png")
        self.assertIn(
            "![Figure 1](figures/f1.png)\n\n**Figure 1.** Rendered figure.",
            restored.to_ai_markdown(asset_profile="all"),
        )

    def test_ordered_list(self):
        source = BeautifulSoup(
            "<article><ol><li>First</li><li>Second</li></ol></article>", "lxml"
        )
        self.assertEqual(render_fragment(source.article), "1. First\n2. Second")

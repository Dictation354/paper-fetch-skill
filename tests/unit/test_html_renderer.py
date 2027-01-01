"""Exercise explicit source regions through the shared HTML reader and final writer."""

from __future__ import annotations

from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from tests.support._atypon_browser_workflow_provider_support import (
    science_section_payload,
)
from tests.support.html_fragment import render_fragment

_SOURCE = "https://example.test/article"


def test_article_preserves_heading_and_body() -> None:
    doc = BeautifulSoup(
        "<article><h1>Example</h1><p>Body text.</p></article>", "html.parser"
    )
    assert render_fragment(doc.article, source_url=_SOURCE) == "# Example\n\nBody text."


def test_selected_fragment_preserves_abstract_and_body_owners() -> None:
    soup = BeautifulSoup(
        '<article><section class="abstract"><h2>Abstract</h2><p>Short summary.</p></section>'
        "<section><h2>Results</h2><p>Body text with enough structure.</p></section></article>",
        "html.parser",
    )
    preview, payload = science_section_payload(soup)
    (abstract,) = payload["abstract_sections"]
    (results,) = payload["body_sections"]
    assert (abstract.heading, abstract.text) == ("Abstract", "Short summary.")
    assert (results.heading, results.text) == (
        "Results",
        "Body text with enough structure.",
    )
    assert abstract.source_order < results.source_order
    assert (
        preview
        == "## Abstract\n\nShort summary.\n\n## Results\n\nBody text with enough structure."
    )


def test_selected_fragment_preserves_prose_with_action_labels_and_unknown_wrappers():
    doc = BeautifulSoup(
        '<section id="shared-metrics"><header><h2>Permissions</h2></header>'
        "<p>Opening observation (ref.).</p><aside hidden><p>Learn more</p></aside>"
        '<p><span id="navigation-error">Closing</span> observation.</p></section>',
        "html.parser",
    )
    assert render_fragment(doc.section, source_url=_SOURCE).split("\n\n") == [
        "## Permissions",
        "Opening observation (ref.).",
        "Learn more",
        "Closing observation.",
    ]


def test_inline_tex_keeps_underscores_and_literal_dollars() -> None:
    doc = BeautifulSoup(
        '<article><p>The measured response follows <span class="inline-formula">$V_i = B V^h$</span>, '
        'with <script type="math/tex">k_{on}</script> and <script type="math/tex">x_i^2</script> '
        "as model parameters.</p><p>The literal text is $x_i^2$.</p></article>",
        "html.parser",
    )
    math, prose = render_fragment(doc.article, source_url=_SOURCE).split("\n\n")
    for formula in ("$V_i = B V^h$", "$k_{on}$", "$x_i^2$"):
        assert formula in math
    rendered = BeautifulSoup(MarkdownIt("commonmark").render(prose), "lxml")
    assert rendered.p.get_text() == doc.article.find_all("p")[1].get_text()


def test_visible_table_references_and_links_retain_their_targets() -> None:
    doc = BeautifulSoup(
        '<article><p>The measured response is listed in <a href="#table_1">Table 1</a>, '
        "with [Table 2] as an additional comparison.</p>"
        '<table id="table_1"><tr><td>Observation</td></tr></table></article>',
        "html.parser",
    )
    markdown = render_fragment(doc.article, source_url=_SOURCE)
    rendered = BeautifulSoup(MarkdownIt("commonmark").render(markdown), "lxml")
    assert rendered.p.get_text() == doc.article.p.get_text()
    (link,) = rendered.p.find_all("a")
    assert (link.get_text(), link["href"]) == ("Table 1", _SOURCE + "#table_1")
    assert rendered.td.get_text() == "Observation"

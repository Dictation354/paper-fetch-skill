"""Minimal provider-local table and Methods classification boundaries."""

import pytest
from bs4 import BeautifulSoup

from paper_fetch.providers._springer_markdown import extract_html_payload
from paper_fetch.providers.atypon_browser_workflow import (
    extract_browser_workflow_markdown,
)


def render_science_table(table):
    text = "<p>" + "The experiment measured several distinct values. " * 22 + "</p>"
    html = f"<article><div id='bodymatter'><section><h2>Results</h2>{text}{table}</section></div></article>"
    return extract_browser_workflow_markdown(
        html, "https://example.org/article", "science", metadata={"title": "Paper"}
    )[0]


def test_science_short_unspanned_row_keeps_columns_without_inventing_text():
    table = BeautifulSoup(
        "<table><tr><th>A</th><th>B</th><th>C</th></tr><tr><td>first</td><td>ends at year</td></tr></table>",
        "lxml",
    ).table
    original = str(table)
    rendered = render_science_table(table)
    assert [
        cell.strip()
        for cell in next(
            line for line in rendered.splitlines() if line.startswith("| first")
        )
        .strip("|")
        .split("|")
    ] == ["first", "ends at year", ""]
    assert "data row 1 supplies 2 of 3 cells" in rendered
    assert str(table) == original


@pytest.mark.parametrize(
    "row", ['<td colspan="2">x</td>', "<td>x</td><td>y</td><td>z</td>", ""]
)
def test_science_short_row_handler_does_not_guess_spans_overwide_or_empty_rows(row):
    table = BeautifulSoup(
        "<table><tr><th>A</th><th>B</th></tr><tr>" + row + "</tr></table>", "lxml"
    ).table
    rendered = render_science_table(table)
    assert "missing trailing cells are left blank" not in rendered
    assert "colspan" in rendered if "colspan" in row else "data-grid-status" in rendered


def test_springer_ethics_body_section_requires_methods_dom_ancestor():
    html = '<article><section data-title="Methods"><h2>Methods</h2><div id="method"><h3>Ethics statement</h3><p>Permit ABC123.</p></div></section><section data-title="Ethics declarations"><h2>Ethics declarations</h2><div id="back"><h3>Ethics statement</h3><p>Back matter.</p><h3>Competing interests</h3></div></section></article>'
    sections = extract_html_payload(html, "https://www.nature.com/articles/example")[
        "body_sections"
    ]
    ethics = [s for s in sections if s.heading == "Ethics statement"]
    assert [s.kind for s in ethics] == ["body", "back_matter"]
    assert (
        next(s for s in sections if s.heading == "Competing interests").kind
        == "back_matter"
    )


@pytest.mark.parametrize("publisher, padded", [("science", True), ("pnas", False)])
def test_table_padding_is_science_only(publisher, padded):
    from paper_fetch.providers.atypon_browser_workflow import (
        extract_browser_workflow_markdown,
    )

    prose = "<p>" + "The experiment measured several distinct values. " * 22 + "</p>"
    html = (
        "<article><div id='bodymatter'><section><h2>Results</h2>"
        + prose
        + "<table><tr><th>A</th><th>B</th></tr><tr><td>source</td></tr></table></section></div></article>"
    )
    markdown, _ = extract_browser_workflow_markdown(
        html, "https://example.org/article", publisher, metadata={"title": "Paper"}
    )
    assert "source" in markdown
    assert ("missing trailing cells are left blank" in markdown) is padded

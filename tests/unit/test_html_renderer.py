from __future__ import annotations

import pytest
from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from paper_fetch.extraction.html.renderer import (
    render_html_markdown,
    render_provider_html_fragment,
)


def test_render_html_markdown_applies_shared_cleaning_and_postprocess() -> None:
    markdown = render_html_markdown(
        "<article><h1>Example</h1><p>Body text.</p></article>",
        "https://example.test/article",
        trafilatura_backend=None,
        postprocessors=(
            lambda value: f"{value}\n\n## Data availability\n\nAvailable on request.",
        ),
    )

    assert "# Example" in markdown
    assert "Body text." in markdown
    assert "## Data availability" in markdown


def test_render_provider_html_fragment_returns_markdown_and_sidecars() -> None:
    rendered = render_provider_html_fragment(
        """
        <section class="abstract"><h2>Abstract</h2><p>Short summary.</p></section>
        <section><h2>Results</h2><p>Body text with enough structure.</p></section>
        """,
        "https://example.test/article",
        title="Example Article",
        trafilatura_backend=None,
    )

    payload = rendered.to_payload()

    assert "## Results" in rendered.markdown_text
    assert payload["markdown_text"] == rendered.markdown_text
    assert rendered.container_tag == "article"
    assert rendered.container_text_length and rendered.container_text_length > 0
    assert any(item["heading"] == "Results" for item in rendered.section_hints)
    assert any(item["heading"] == "Abstract" for item in rendered.abstract_sections)


def test_selected_fragment_preserves_prose_with_action_labels_and_unknown_wrappers():
    fragment = (
        '<section id="shared-metrics"><header><h2>Permissions</h2></header>'
        "<p>Opening observation (ref.).</p><aside hidden><p>Learn more</p></aside>"
        '<p><span id="navigation-error">Closing</span> observation.</p></section>'
    )
    rendered = render_provider_html_fragment(fragment, "https://example.test/article")
    expected = [
        "## Permissions",
        "Opening observation (ref.).",
        "Learn more",
        "Closing observation.",
    ]
    assert rendered.markdown_text.split("\n\n") == expected
    fallback = render_html_markdown(
        f"<article>{fragment}</article>",
        "https://example.test/article",
        trafilatura_backend=None,
    )
    assert fallback.split("\n\n") == expected


def test_render_html_markdown_preserves_inline_latex() -> None:
    trafilatura = pytest.importorskip("trafilatura")
    html = (
        "<article><h1>Measured response</h1><p>"
        "The measured response follows $V_i = B V^h$, with $k_{on}$ and $x_i^2$ as model parameters."
        " Each parameter is estimated from independent measurements to describe "
        "the observed biological process and its quantitative response.</p></article>"
    )
    markdown = render_html_markdown(
        html,
        "https://example.test/article",
        trafilatura_backend=trafilatura,
    )
    for formula in ("$V_i = B V^h$", "$k_{on}$", "$x_i^2$"):
        assert formula in markdown


def test_render_html_markdown_preserves_visible_table_references_and_links() -> None:
    trafilatura = pytest.importorskip("trafilatura")
    html = (
        "<article><h1>Measured response</h1><p>"
        'The measured response is listed in <a href="#table_1">Table 1</a>, '
        "with [Table 2] as an additional comparison."
        " Each parameter is estimated from independent measurements to describe "
        "the observed biological process and its quantitative response.</p></article>"
    )
    markdown = render_html_markdown(
        html,
        "https://example.test/article",
        trafilatura_backend=trafilatura,
    )
    rendered = BeautifulSoup(MarkdownIt("commonmark").render(markdown), "lxml")
    assert "[Table 2]" in rendered.get_text()
    link = rendered.select_one('a[href="#table_1"]')
    assert link is not None
    assert link.get_text() == "Table 1"

"""LaTeXML typewriter text in prose, links and table cells."""

from paper_fetch.models.segments import Link, MathInline, Styled
from paper_fetch.providers._arxiv_html import _extract_arxiv_html_markdown


def _extract(fragment):
    return _extract_arxiv_html_markdown(
        f'<article class="ltx_document"><section>{fragment}</section></article>',
        "https://arxiv.org/html/2401.00001v1",
        metadata={},
    )


def test_typewriter_text_ends_at_serif_reset_without_ending_bold():
    result = _extract(
        '<p>Use <span class="ltx_text ltx_font_typewriter">&lt;|endoftext|&gt;</span> '
        'with <span class="ltx_text ltx_font_typewriter ltx_font_bold">L1'
        '<span class="ltx_text ltx_font_serif">-Max Addition</span></span>.</p>'
    )
    _, token, _, label, _ = result.body_sections[0].segments[0].content
    assert token.style == "code" and token.children[0].value == "<|endoftext|>"
    assert label.style == "strong"
    model, suffix = label.children
    assert model.style == "code" and model.children[0].value == "L1"
    assert suffix.value == "-Max Addition"
    assert result.markdown_text == "Use `<|endoftext|>` with **`L1`-Max Addition**."


def test_typewriter_text_inside_and_around_links_preserves_destinations():
    result = _extract(
        '<p><a href="/model"><span class="ltx_text ltx_font_typewriter">Model</span></a> '
        '<span class="ltx_text ltx_font_typewriter">kit-{<a href="/data">B</a>}</span></p>'
    )
    outer, _, code = result.body_sections[0].segments[0].content
    assert isinstance(outer, Link) and outer.children[0].style == "code"
    assert isinstance(code, Styled) and code.style == "code"
    assert isinstance(code.children[1], Link)
    assert result.markdown_text == (
        '[`Model`](https://arxiv.org/model) <code>kit-{<a href="https://arxiv.org/data">B</a>}</code>'
    )


def test_typewriter_formula_retains_both_text_runs_outside_the_formula():
    result = _extract(
        '<p><span class="ltx_text ltx_font_typewriter">CP'
        r'<math class="ltx_Math" alttext="\mu" display="inline"><mi>μ</mi></math>'
        "MoE</span></p>"
    )
    left, formula, right = result.body_sections[0].segments[0].content
    assert left.style == right.style == "code"
    assert isinstance(formula, MathInline) and formula.latex == r"\mu"
    assert result.markdown_text == r"`CP`$\mu$`MoE`"


def test_typewriter_table_cell_distinguishes_printed_break_from_source_whitespace():
    result = _extract(
        '<table><tr><td><span class="ltx_text ltx_font_typewriter">Question: \n'
        '<br class="ltx_break">Answer</span></td><td>Plain</td></tr></table>'
    )
    assert (
        "<td><code>Question: <br>Answer</code></td><td>Plain</td>"
        in result.markdown_text
    )


def test_typewriter_prose_keeps_only_printed_breaks_on_both_sides_of_math():
    result = _extract(
        '<p><span class="ltx_text ltx_font_typewriter">Alpha \n<br>Beta '
        '<math class="ltx_Math" alttext="x"><mi>x</mi></math>\n<br>Gamma<br></span></p>'
    )
    left, formula, right = result.body_sections[0].segments[0].content
    assert isinstance(formula, MathInline)
    assert [t.value for t in left.children] == ["Alpha ", "\n", "Beta "]
    assert [t.value for t in right.children] == [" ", "\n", "Gamma", "\n"]
    assert result.markdown_text == (
        "<code>Alpha <br>Beta </code>$x$<code> <br>Gamma<br></code>"
    )

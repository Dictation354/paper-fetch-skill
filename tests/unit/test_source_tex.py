"""Source TeX selection and verbatim transport through Markdown containers."""

import html
import xml.etree.ElementTree as ET

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.rich_text import read_inline
from paper_fetch.extraction.xml_formulas import read_xml_formula
from paper_fetch.formula import convert
from paper_fetch.models.builders import article_from_markdown
from paper_fetch.models.markdown import normalize_markdown_text
from paper_fetch.models.segments import inline_text
from paper_fetch.providers._article_markdown_common import render_inline_text
from tests.support.html_fragment import render_fragment

SOURCE = (
    r"\begin{equation}\updelta  + \mspace{6mu} + \unicode{x2A7D}"
    " % comment with trailing spaces  \n"
    r"\text{two  spaces and $x$} + \mathop\sum_{i j} x\textbackslash\_y"
    "\u200b\n"
    r"\end{equation}"
)


def unexpected_backend(*args, **kwargs):
    pytest.fail("Nonempty source TeX must bypass the conversion backend")


def test_provider_mathml_entries_keep_valid_source_spaces_and_newlines(monkeypatch):
    from paper_fetch.providers._royalsocietypublishing_html import (
        _normalize_silverchair_dom,
    )

    monkeypatch.setattr(convert, "convert_mathml_element_to_latex", unexpected_backend)
    node = BeautifulSoup(
        '<span class="inline-formula"><math><mi>wrong</mi><annotation encoding="application/x-tex">'
        + html.escape(SOURCE)
        + "</annotation></math></span>",
        "html.parser",
    ).span
    (item,) = read_inline(node)
    assert item.latex == SOURCE
    _normalize_silverchair_dom(node.parent)
    (item,) = read_inline(node)
    assert item.latex == SOURCE


@pytest.mark.parametrize("annotation", [False, True])
def test_html_and_atypon_choose_source_tex_before_mathml(annotation, monkeypatch):
    monkeypatch.setattr(convert, "convert_mathml_element_to_latex", unexpected_backend)
    tex = html.escape(SOURCE)
    payload = (
        f'<math><semantics><mi>wrong</mi><annotation encoding="application/x-tex">{tex}</annotation></semantics></math>'
        if annotation
        else f"<math><mi>wrong</mi></math><tex-math>{tex}</tex-math>"
    )
    node = BeautifulSoup(f'<span class="inline-formula">{payload}</span>', "lxml").span
    assert SOURCE in inline_text(read_inline(node))
    assert read_inline(node)[0].latex == SOURCE


@pytest.mark.parametrize("annotation", [False, True])
@pytest.mark.parametrize("display", [False, True])
def test_xml_source_tex_is_success_and_bypasses_backend(
    annotation, display, monkeypatch
):
    monkeypatch.setattr(convert, "convert_mathml_element_to_latex", unexpected_backend)
    tex = html.escape(SOURCE)
    payload = (
        f'<math><semantics><mi>wrong</mi><annotation encoding="application/x-tex">{tex}</annotation></semantics></math>'
        if annotation
        else f"<math><mi>wrong</mi></math><tex-math>{tex}</tex-math>"
    )
    node = ET.fromstring(f"<inline-formula>{payload}</inline-formula>")
    result = read_xml_formula(node, display_mode=display)
    assert result.expression == SOURCE
    assert result.status == "ok" and result.note is None
    assert result.method == ("annotation" if annotation else "tex-math")
    assert SOURCE in render_inline_text(
        ET.fromstring(f"<p>Before {ET.tostring(node, encoding='unicode')} after.</p>")
    )


@pytest.mark.parametrize("tex", ["", " \n \t ", "$$ $$"])
def test_empty_tex_still_converts_mathml(tex, monkeypatch):
    calls = []

    def backend(element, *, display_mode, **kwargs):
        raw = convert.stringify_mathml(element)
        calls.append(raw)
        return convert.FormulaConversionResult(
            "texmath", "ok", "converted", raw, None, 0, display_mode
        )

    monkeypatch.setattr(convert, "convert_mathml_element_to_latex", backend)
    payload = f"<math><mi>x</mi></math><tex-math>{tex}</tex-math>"
    xml = ET.fromstring(f"<inline-formula>{payload}</inline-formula>")
    assert read_xml_formula(xml).expression == "converted"
    node = BeautifulSoup(f'<span class="inline-formula">{payload}</span>', "lxml").span
    assert "converted" in inline_text(read_inline(node))
    assert len(calls) == 2


def test_source_tex_survives_body_list_table_and_final_article(monkeypatch):
    monkeypatch.setattr(convert, "convert_mathml_element_to_latex", unexpected_backend)
    tex_node = f'<span class="mathjax-tex">{html.escape(SOURCE)}</span>'
    body = BeautifulSoup(
        f"<section><h2>Methods</h2><p>Before {tex_node} after.</p>"
        f"<ol><li>Item {tex_node} after.</li></ol>"
        f"<table><tr><th>Value</th></tr><tr><td>{tex_node}</td></tr></table></section>",
        "lxml",
    )
    lines = render_fragment(body.section).splitlines()
    markdown = normalize_markdown_text("\n".join(lines))
    assert SOURCE in markdown
    assert SOURCE.replace("\n", "\n   ") in markdown  # Markdown list indentation
    assert SOURCE.replace("\n", "<br>") in markdown  # pipe table encoding
    article = article_from_markdown(
        source="springer_html",
        metadata={"title": "Source formulas"},
        doi="10.1000/test",
        markdown_text=markdown,
    )
    final = article.to_ai_markdown(
        max_tokens="full_text", include_refs="none", asset_profile="all"
    )
    assert SOURCE in final
    assert SOURCE.replace("\n", "\n   ") in final
    assert SOURCE.replace("\n", "<br>") in final
    assert "PAPERFETCH" not in final


def test_arxiv_annotation_and_alttext_keep_nonempty_source(monkeypatch):

    monkeypatch.setattr(convert, "convert_mathml_element_to_latex", unexpected_backend)
    node = BeautifulSoup(
        '<math class="ltx_Math"><annotation encoding="application/x-tex"></annotation></math>',
        "lxml",
    ).math
    node["alttext"] = SOURCE
    assert SOURCE in inline_text(read_inline(node))
    node.annotation.string = SOURCE
    node["alttext"] = "wrong"
    assert SOURCE in inline_text(read_inline(node))


def test_display_tex_with_internal_dollar_runs_survives_final_assembly():

    source = r"\text{two  $$ signs and $x$}" + " % comment  \n" + r"\mathop\sum_{i j} x"
    markdown = f"$$\n{source}\n$$\n"
    article = article_from_markdown(
        source="springer_html",
        metadata={"title": "Formulas"},
        doi="10.1000/test",
        markdown_text=markdown,
    )
    assert source in article.to_ai_markdown(max_tokens="full_text")


def test_atypon_inline_normalization_chooses_sibling_tex_once(monkeypatch):
    monkeypatch.setattr(convert, "convert_mathml_element_to_latex", unexpected_backend)
    node = BeautifulSoup(
        '<article><p>Before <span class="inline-formula"><math><mi>wrong</mi></math>'
        f"<tex-math>{html.escape(SOURCE)}</tex-math></span> after.</p></article>",
        "lxml",
    )
    before, formula, after = read_inline(node.p)
    assert before.value == "Before " and after.value == " after."
    assert formula.latex == SOURCE and not formula.degraded
    assert inline_text((before, formula, after)).count(SOURCE) == 1


def test_formula_in_section_heading_is_restored_after_section_scan():
    article = article_from_markdown(
        source="arxiv_html",
        metadata={"title": "Formulas"},
        doi="10.1000/test",
        markdown_text="## A heading with $L_{i j}$\n\nA body formula $x  +  y$.",
    )
    final = article.to_ai_markdown(max_tokens="full_text")
    assert "## A heading with $L_{i j}$" in final
    assert "$x  +  y$" in final
    assert "PAPERFETCH" not in final


def test_oxford_table_selects_tex_before_any_mathml_conversion(monkeypatch):
    from paper_fetch.providers._oxfordacademic_html import extract_markdown

    monkeypatch.setattr(convert, "convert_mathml_element_to_latex", unexpected_backend)
    result = extract_markdown(
        '<article><h2>Results</h2><div class="table-wrap"><table>'
        '<tr><th>Value</th></tr><tr><td><span class="inline-formula">'
        f"<math><mi>wrong</mi></math><tex-math>{html.escape(SOURCE)}</tex-math>"
        "</span></td></tr></table></div></article>",
        "https://academic.oup.com/example",
        metadata={},
        asset_profile="none",
    )
    assert SOURCE.replace("\n", "<br>") in result.markdown_text
    assert "[Formula unavailable]" not in result.markdown_text


def test_explicit_inline_formulas_keep_their_boundaries_in_a_mixed_wrapper():
    from dataclasses import asdict

    from paper_fetch.models.segments import MathInline, Text, inline_from_payload

    raw = (
        '<p><span class="inline-formula">$V_i = B V^h$</span>, '
        '<span class="inline-formula"><span data-paper-fetch-markdown="1">$q_{r}$</span>, then '
        '<span class="inline-formula"><span data-paper-fetch-markdown="1">$s$</span>.</span></span>'
        " A ticket is $15. The literal text is $x_i^2$.</p>"
    )
    values = read_inline(BeautifulSoup(raw, "lxml").p)
    assert [v.latex for v in values if isinstance(v, MathInline)] == [
        "V_i = B V^h",
        "q_{r}",
        "s",
    ]
    assert [v.value for v in values if isinstance(v, Text)] == [
        ", ",
        ", then ",
        ".",
        " A ticket is $15. The literal text is $x_i^2$.",
    ]
    restored = tuple(inline_from_payload(asdict(v)) for v in values)
    assert restored == values
    assert inline_text(restored) == (
        r"$V_i = B V^h$, $q_{r}$, then $s$. A ticket is \$15. The literal text is \$x\_i^2\$."
    )


def test_literal_dollars_and_flattened_formula_brackets_are_not_executable_markup():
    from paper_fetch.models.segments import Text

    node = BeautifulSoup(
        '<p><span data-paper-fetch-markdown="1">$word$</span> '
        '<span class="inline-formula">[x](url) $5 to $10</span></p>',
        "lxml",
    ).p
    values = read_inline(node)
    assert all(isinstance(v, Text) for v in values)
    assert inline_text(values) == r"\$word\$ \[x\](url) \$5 to \$10"

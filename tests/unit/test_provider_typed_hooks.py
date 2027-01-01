from __future__ import annotations

from bs4 import BeautifulSoup


def test_iop_inline_hook_keeps_tex_precedence_and_formula_order() -> None:
    from paper_fetch.extraction.markdown_render.sections import render_source_sections
    from paper_fetch.models.segments import MathInline

    soup = BeautifulSoup(
        '<article><p>First <span class="inline-eqn"><script type="math/tex">a+b</script>'
        '<math alttext="wrong"><mi>z</mi></math><img src="formula.gif"/></span> then '
        '<span class="inline-eqn"><script type="math/tex">c+d</script></span>.</p>'
        '<div class="display-eqn"><script type="math/tex">e=f</script></div></article>',
        "html.parser",
    )
    (section,) = render_source_sections(soup.article)
    text = section.text
    assert [
        part.latex
        for block in section.segments
        for part in block.content
        if isinstance(part, MathInline)
    ] == ["a+b", "c+d", "e=f"]
    assert "$a+b$" in text and "$c+d$" in text
    assert text.index("$a+b$") < text.index("$c+d$") < text.index("e=f")
    assert "wrong" not in text
    assert "formula.gif" not in text


def test_iop_formula_registration_only_extends_shared_defaults() -> None:
    from paper_fetch.extraction.html.formula_rules import (
        GENERIC_FORMULA_CONTAINER_TOKENS,
        formula_container_tokens_for_profile,
        is_display_formula_node,
    )

    assert formula_container_tokens_for_profile("iop") == (
        *GENERIC_FORMULA_CONTAINER_TOKENS,
        "tex",
    )
    soup = BeautifulSoup(
        '<article><div class="display-eqn" id="a"></div>'
        '<div class="disp-formula" id="b"></div><div class="display-eqn" id="c"></div></article>',
        "html.parser",
    )
    assert [
        n["id"] for n in soup.article.find_all("div") if is_display_formula_node(n)
    ] == [
        "a",
        "b",
        "c",
    ]

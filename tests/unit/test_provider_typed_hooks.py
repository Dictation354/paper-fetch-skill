from __future__ import annotations

from bs4 import BeautifulSoup


def test_iop_inline_hook_keeps_tex_precedence_and_formula_order() -> None:
    from paper_fetch.providers._iop_html import iop_before_inline_formula_normalization
    from paper_fetch.providers.atypon_browser_workflow.formulas import (
        _normalize_display_formula_blocks,
    )

    soup = BeautifulSoup(
        '<article><p>First <span class="inline-eqn"><script type="math/tex">a+b</script>'
        '<math alttext="wrong"><mi>z</mi></math><img src="formula.gif"/></span> then '
        '<span class="inline-eqn"><script type="math/tex">c+d</script></span>.</p>'
        '<div class="display-eqn"><script type="math/tex">e=f</script></div></article>',
        "html.parser",
    )
    _normalize_display_formula_blocks(soup.article)
    iop_before_inline_formula_normalization(soup.article)
    text = soup.get_text()
    assert "$a+b$" in text and "$c+d$" in text
    assert text.index("$a+b$") < text.index("$c+d$") < text.index("e=f")
    assert "wrong" not in text
    assert soup.find(["math", "script", "img"]) is None


def test_iop_formula_registration_only_extends_shared_defaults() -> None:
    from paper_fetch.extraction.html.formula_rules import (
        GENERIC_DISPLAY_FORMULA_SELECTORS,
        GENERIC_FORMULA_CONTAINER_TOKENS,
        display_formula_nodes,
        display_formula_selectors_for_profile,
        formula_container_tokens_for_profile,
    )

    assert formula_container_tokens_for_profile("iop") == (
        *GENERIC_FORMULA_CONTAINER_TOKENS,
        "tex",
    )
    assert (
        display_formula_selectors_for_profile("iop")
        == GENERIC_DISPLAY_FORMULA_SELECTORS
    )
    soup = BeautifulSoup(
        '<article><div class="display-eqn" id="a"></div>'
        '<div class="disp-formula" id="b"></div><div class="display-eqn" id="c"></div></article>',
        "html.parser",
    )
    assert [n["id"] for n in display_formula_nodes(soup, noise_profile="iop")] == [
        "a",
        "c",
        "b",
    ]

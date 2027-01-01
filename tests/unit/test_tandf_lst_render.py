"""Local formula classification and hidden MathML contracts."""

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.html.formula_rules import (
    is_display_formula_node,
    is_formula_container,
)
from paper_fetch.extraction.rich_text import read_blocks
from paper_fetch.models.segments import Paragraph, SourceRef, segment_text
from paper_fetch.providers import _tandf_dom


@pytest.mark.parametrize(
    "html,display",
    [
        ('<span class="NLM_disp-formula"><math><mi>x</mi></math></span>', False),
        (
            '<div class="disp-formula"><span class="inline-equation"><math><mi>x</mi></math></span></div>',
            False,
        ),
        (
            '<div class="disp-formula"><math display="inline"><mi>x</mi></math></div>',
            False,
        ),
        ('<span class="display-equation"><math><mi>x</mi></math></span>', True),
        ('<span class="hidden"><math display="block"><mi>x</mi></math></span>', True),
        (
            '<span aria-hidden="true"><math display="inline"><mi>x</mi></math></span>',
            False,
        ),
    ],
)
def test_shared_nearest_formula_classification(html, display):
    soup = BeautifulSoup(html, "lxml")
    assert is_display_formula_node(soup.math) is display


@pytest.mark.parametrize(
    "html",
    [
        '<span class="ref-lnk disp-formula"><a data-label="equation">Eq. (3)</a></span>',
        '<a class="display-equation" href="#eq3">Eq. (3)</a>',
        '<xref class="disp-formula" ref-type="disp-formula" rid="eq3">Eq. (3)</xref>',
    ],
)
def test_shared_formula_references_are_prose(html):
    soup = BeautifulSoup(f"<div>{html}</div>", "lxml")
    assert not is_display_formula_node(soup.div.contents[0])
    assert not is_formula_container(soup.div.contents[0])
    [paragraph] = read_blocks(soup.div, SourceRef("primary", "/div[1]", "paragraph"))
    assert isinstance(paragraph, Paragraph)
    assert segment_text(paragraph) == (
        "[Eq. (3)](#eq3)" if soup.find(href="#eq3") else "Eq. (3)"
    )


def test_tandf_preserves_unique_hidden_math():
    soup = BeautifulSoup(
        '<div><span class="hidden" id="unique"><math><mi>x</mi></math></span><span class="hidden" id="M1"><math><mi>y</mi></math></span></div>',
        "lxml",
    )
    _tandf_dom.tandf_before_block_normalization(soup.div)
    assert len(soup.find_all("math")) == 2


def test_tandf_chtml_is_verified_against_the_publisher_bitmap_pair():
    from tests.support.verification.inline_fidelity import source_events
    from tests.support.verification.source_coverage import tandf_bitmap

    root = BeautifulSoup(
        """<p>Before <span class="NLM_disp-formula-image inline-formula">
        <img src="//:0" class="mml-formula" data-formula-source='{"type":"image","src":"/cms/asset/x.gif"}'>
        </span><span class="NLM_disp-formula inline-formula">
        <img src="//:0" data-formula-source='{"type":"mathjax"}'>
        <mjx-container class="MathJax" jax="CHTML"><mjx-math><mjx-mi>x</mjx-mi></mjx-math></mjx-container>
        </span> after.</p>""",
        "lxml",
    )
    native = root.select_one(".NLM_disp-formula")
    assert tandf_bitmap(native) == "/cms/asset/x.gif"
    assert list(source_events(root.p)) == [
        ("text", "Before "),
        ("math", native),
        ("text", " after."),
    ]
    native.append("Distinct author text.")
    assert not tandf_bitmap(native)
    assert any(
        "Distinct" in value for kind, value in source_events(root.p) if kind == "text"
    )
    native.contents[-1].extract()
    native.append(root.new_tag("math"))
    assert not tandf_bitmap(native)

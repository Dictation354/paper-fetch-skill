"""Minimal T&F paired formula ownership and source fallback contracts."""

import html
import json
from unittest.mock import patch

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.source_ledger import html_document, mark_paths
from paper_fetch.models.markdown import iter_markdown_images
from paper_fetch.models.schema import SemanticLosses
from paper_fetch.providers import _tandf_dom
from paper_fetch.providers import _tandf_html as tandf

SOURCE = "https://www.tandfonline.com/doi/full/10.1080/example"
IMAGE = "/cms/asset/source/equation.gif?token=kept"
CHTML = "<mjx-container><mjx-math><mjx-mi>unreliable glyph order</mjx-mi></mjx-math></mjx-container>"


def _pair(content=CHTML, *, display=True, data=None):
    data = json.dumps({"type": "image", "src": IMAGE}) if data is None else data
    kind = "disp-formula" if display else "inline-formula"
    label = '<span class="disp_formula_label_div">(7)</span>' if display else ""
    return f"""<span class="NLM_disp-formula-image {kind}"><img src="//:0" data-formula-source='{html.escape(data, quote=True)}'></span><span class="NLM_disp-formula {kind}">{label}<img src="//:0" data-formula-source='{{"type":"mathjax"}}'>{content}</span>"""


def _render(fragment):
    raw = f'<article><div class="hlFld-Fulltext"><p>{fragment}</p></div></article>'
    soup = BeautifulSoup(raw, "lxml")
    mark_paths(soup)
    # This small source only omits the article-length gate.
    with (
        html_document("tandf", raw, SOURCE),
        patch.object(tandf, "require_source_html_fulltext"),
    ):
        _, payload = tandf.extract_source_markdown(
            soup, SOURCE, title="", metadata={}, html_text=raw
        )
    return "\n\n".join(
        section.text for section in payload["body_sections"]
    ), SemanticLosses(**payload["semantic_losses"])


@pytest.mark.parametrize("display", [False, True])
@pytest.mark.parametrize(
    "content", ["<math><mi>x</mi></math>", '<script type="math/tex">x^{2}</script>']
)
def test_real_mathml_or_tex_wins_over_paired_bitmap(content, display):
    text, losses = _render(_pair(content, display=display))
    assert "$" in text and "x" in text
    assert "![Formula]" not in text and "//:0" not in text
    assert losses.formula_fallback_count == losses.formula_missing_count == 0
    if display:
        assert "(7)" in text


@pytest.mark.parametrize("display", [False, True])
def test_paired_bitmap_uses_official_absolute_source_once_and_keeps_reuse(display):
    text, losses = _render(
        "Before "
        + _pair(display=display)
        + " Between "
        + _pair(display=display)
        + " After"
    )
    expected = "https://www.tandfonline.com" + IMAGE
    assert [i.url for i in iter_markdown_images(text)] == [expected, expected]
    assert (
        text.index("Before")
        < text.index(expected)
        < text.index("Between")
        < text.rindex(expected)
        < text.index("After")
    )
    assert losses.formula_fallback_count == 2 and losses.formula_missing_count == 0
    assert "unreliable" not in text and "//:0" not in text


@pytest.mark.parametrize(
    "data",
    [
        "{broken",
        "[]",
        '{"type":"image","src":"//:0"}',
        '{"type":"image","src":"https://unrelated.example/equation.gif"}',
        '{"type":"image"}',
    ],
)
@pytest.mark.parametrize("display", [False, True])
def test_unavailable_paired_formula_is_reported_missing(data, display):
    text, losses = _render(_pair(display=display, data=data))
    assert text.count("[Formula unavailable]") == 1
    assert losses.formula_missing_count == 1 and losses.formula_fallback_count == 0
    assert "unreliable" not in text and "//:0" not in text


@pytest.mark.parametrize(
    "content", [CHTML, '<img src="//:0" data-formula-source="{}">']
)
def test_standalone_chtml_does_not_masquerade_as_source_formula(content):
    text, losses = _render(
        f'<span class="NLM_disp-formula inline-formula">{content}</span>'
    )
    assert text == "[Formula unavailable]"
    assert losses.formula_missing_count == 1


def test_formula_pairing_cannot_cross_intervening_prose():
    fragment = _pair(display=False).replace(
        '</span><span class="NLM_disp-formula ',
        '</span> Unrelated intervening prose. <span class="NLM_disp-formula ',
        1,
    )
    text, losses = _render(fragment)
    assert len(list(iter_markdown_images(text))) == 1
    assert text.count("[Formula unavailable]") == 1
    assert (
        text.index("equation.gif")
        < text.index("Unrelated")
        < text.index("[Formula unavailable]")
    )
    assert losses.formula_fallback_count == losses.formula_missing_count == 1


def test_asset_hook_recovers_source_and_prepare_is_idempotent_and_scoped():
    soup = BeautifulSoup(
        f'<article>{_pair()}<img src="//:0" data-formula-source=\'{{"type":"image","src":"/unrelated.gif"}}\'></article>',
        "lxml",
    )
    _tandf_dom.prepare_source_images(soup.article, SOURCE)
    original = str(soup.article)
    _tandf_dom.prepare_source_images(soup.article, "")
    assert str(soup.article) == original
    _tandf_dom.tandf_before_block_normalization(soup.article)
    assert [i["src"] for i in soup.select("img")] == [
        "https://www.tandfonline.com" + IMAGE,
        "//:0",
    ]
    raw = BeautifulSoup(f"<article>{_pair()}</article>", "lxml")
    _tandf_dom.tandf_before_block_normalization(raw.article)
    assert raw.select_one("img")["src"] == IMAGE


@pytest.mark.parametrize("content", ["<math><mi>x</mi></math>", CHTML])
def test_standalone_placeholder_is_consumed_before_repeated_normalization(content):
    soup = BeautifulSoup(
        '<article><span class="NLM_disp-formula inline-formula">'
        '<img src="//:0" data-formula-source=\'{"type":"mathjax"}\'>'
        f"{content}</span></article>",
        "lxml",
    )
    _tandf_dom.prepare_source_images(soup.article, SOURCE)
    _tandf_dom.tandf_before_block_normalization(soup.article)
    before = str(soup.article)
    first = _render(soup.article.decode_contents())
    _tandf_dom.tandf_before_block_normalization(soup.article)
    assert str(soup.article) == before
    assert _render(soup.article.decode_contents()) == first


def test_equation_preview_only_removes_its_identical_paired_representation():
    primary = _pair("<math><mi>x</mi></math>")
    different = _pair("<math><mi>y</mi></math>")
    toggle = (
        '<span class="ref-lnk"><a data-label="equation" data-rid="eq1">Eq. 1</a></span>'
    )
    soup = BeautifulSoup(
        f'<article>{primary}<p>{toggle}<span class="hidden" id="eq1">{primary}<i>Original note.</i>{different}</span></p></article>',
        "lxml",
    )
    _tandf_dom._drop_tandf_formula_previews(soup.article)
    assert soup.select_one("#eq1 i").get_text() == "Original note."
    assert [m.get_text() for m in soup.select("#eq1 math")] == ["y"]
    assert [m.get_text() for m in soup.select("math")] == ["x", "y"]

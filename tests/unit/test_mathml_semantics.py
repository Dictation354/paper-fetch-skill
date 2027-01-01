"""Minimal dimensions and source-error structure at the MathML boundary."""

import xml.etree.ElementTree as ET

import pytest

from paper_fetch.extraction.mathml import render_presentation_mathml
from paper_fetch.formula.semantics import (
    mathml_space_latex,
    prepare_mathml_semantics,
    restore_mathml_spacing,
)


@pytest.mark.parametrize(
    "body, expected",
    [
        ("<mo>∫</mo><mi>SMB</mi><mi>d</mi><mi>t</mi>", r"\int\mathrm{SMB}dt"),
        ("<mo>∫</mo><mi>D</mi><mi>d</mi><mi>t</mi>", r"\int Ddt"),
        ("<mo>∑</mo><mi>x</mi>", r"\sum x"),
        ("<mo>∬</mo><mi>x</mi>", r"\iint x"),
        ("<mo>∞</mo><mi>x</mi>", r"\infty x"),
        ("<mi>α</mi><mi>x</mi>", r"\alpha x"),
        ("<mrow><mo>∫</mo></mrow><mrow><mrow/><mi>x</mi></mrow>", r"\int x"),
        ("<mo>∫</mo><mrow/><mi>x</mi>", r"\int x"),
        ("<msqrt><mo>∑</mo><mi>x</mi></msqrt>", r"\sqrt{\sum x}"),
        (
            "<mfrac><mrow><mo>∫</mo><mi>x</mi></mrow><mi>y</mi></mfrac>",
            r"\frac{\int x}{y}",
        ),
        ("<msub><mo>∑</mo><mi>i</mi></msub><mi>x</mi>", r"\sum_{i}x"),
        ("<mo>∫</mo><mi>α</mi><mi>x</mi>", r"\int\alpha x"),
        ("<mi>\\alphax</mi>", r"\alphax"),
        ("<mi>\\inftyx</mi>", r"\inftyx"),
        ("<mtext>89%</mtext>", r"\text{89\%}"),
        ("<mi>%</mi><mo>%</mo>", r"\%\%"),
    ],
)
def test_mathml_node_boundaries_terminate_control_words_without_splitting_source(
    body, expected
):
    assert render_presentation_mathml(ET.fromstring(f"<math>{body}</math>")) == expected


@pytest.mark.parametrize(
    "symbol, good, bad",
    [
        ("∫", r"\int\mathrm{SMB}dt", r"\intSMBdt"),
        ("∫", r"\int Ddt", r"\intDdt"),
        ("∑", r"\sum x", r"\sumx"),
        ("∬", r"\iint x", r"\iintx"),
        ("∞", r"\infty x", r"\inftyx"),
    ],
)
def test_source_operator_check_rejects_command_glue(symbol, good, bad):
    from bs4 import BeautifulSoup

    from tests.support.scientific_content import mathml_control_words_preserved

    source = BeautifulSoup(f"<math><mo>{symbol}</mo><mi>x</mi></math>", "xml").math
    assert mathml_control_words_preserved(source, good)
    assert not mathml_control_words_preserved(source, bad)


@pytest.mark.parametrize(
    "width, expected",
    [
        ("40pt", r"\hspace{40pt}"),
        ("1in", r"\hspace{1in}"),
        ("2.54cm", r"\hspace{2.54cm}"),
        ("25.4mm", r"\hspace{25.4mm}"),
        ("1pc", r"\hspace{1pc}"),
        ("16px", r"\hspace{12bp}"),
        ("0.5em", r"\hspace{0.5em}"),
        ("-0.5ex", r"\hspace{-0.5ex}"),
        ("0pt", r"\hspace{0pt}"),
        ("2", r"\hspace{2em}"),
        ("thinmathspace", r"\mkern3mu "),
        ("negativethinmathspace", r"\mkern-3mu "),
        ("50%", None),
    ],
)
def test_mspace_preserves_known_dimensions_without_font_size_assumptions(
    width, expected
):
    assert mathml_space_latex(width) == expected
    if expected is not None:
        assert (
            render_presentation_mathml(
                ET.fromstring(f'<math><mspace width="{width}"/></math>')
            )
            == expected.strip()
        )


@pytest.mark.parametrize(
    "body",
    [
        "<msup><mi>H</mi><mo>°</mo></msup>",
        "<msup><mrow><mi>H</mi></mrow><mrow><mo>°</mo></mrow></msup>",
        "<msubsup><mi>H</mi><mi>c</mi><mrow><mo>°</mo></mrow></msubsup>",
    ],
)
def test_degree_as_whole_superscript_is_a_single_circle(body):
    raw = f'<math xmlns="http://www.w3.org/1998/Math/MathML">{body}</math>'
    prepared, markers = prepare_mathml_semantics(raw)
    assert list(markers.values()) == [r"\circ"]
    assert next(iter(markers)) in prepared
    assert "°" not in prepared


@pytest.mark.parametrize(
    "body",
    [
        "<mn>30</mn><mo>°</mo>",
        "<msup><mi>H</mi><mrow><mn>30</mn><mo>°</mo></mrow></msup>",
        "<msubsup><mi>H</mi><mo>°</mo><mn>2</mn></msubsup>",
    ],
)
def test_degree_outside_a_standalone_exponent_keeps_its_semantics(body):
    raw = f"<math>{body}</math>"
    assert prepare_mathml_semantics(raw) == (raw, {})


def test_merror_children_keep_fraction_structure_and_closing_parenthesis():
    raw = "<math><merror><mfrac><mrow><mi>k</mi><mo>-</mo><mn>1</mn></mrow><mi>K</mi></mfrac><mo>)</mo></merror></math>"
    prepared, markers = prepare_mathml_semantics(raw)
    assert "merror" in raw and "merror" not in prepared
    assert "mfrac" in prepared and markers == {}
    assert render_presentation_mathml(ET.fromstring(raw)) == r"\frac{k - 1}{K})"


def test_spacing_marker_is_unique_and_must_survive_once():
    raw = '<math><mtext>PAPERFETCHMATHSPACE0TOKEN</mtext><mspace width="40pt"/></math>'
    _, markers = prepare_mathml_semantics(raw)
    marker = next(iter(markers))
    assert marker not in raw
    assert (
        restore_mathml_spacing(r"x\text{" + marker + "}y", markers)
        == r"x\hspace{40pt}y"
    )
    assert restore_mathml_spacing("x y", markers) is None
    assert restore_mathml_spacing((r"\text{" + marker + "}") * 2, markers) is None


@pytest.mark.parametrize(
    "raw",
    [
        '<!DOCTYPE math [<!ENTITY x "expanded">]><math><merror>&x;</merror></math>',
        '<!DOCTYPE math SYSTEM "https://example.invalid/rejected"><math/>',
        "<math>"
        + "<mrow>" * 65
        + '<mspace width="40pt"/>'
        + "</mrow>" * 65
        + "</math>",
    ],
)
def test_semantics_preprocessing_reuses_bounded_xml_rejection(raw, monkeypatch):
    from paper_fetch.formula import convert

    def unexpected_backend(*args, **kwargs):
        pytest.fail("Rejected XML must not reach a backend")

    monkeypatch.setattr(convert, "convert_with_texmath", unexpected_backend)
    result = convert.convert_mathml_element_to_latex(
        raw, display_mode=False, backend="texmath"
    )
    assert result.status == "failed"
    assert result.raw_mathml == raw
    assert result.latex == ""


@pytest.mark.parametrize(
    ("payload", "limit"),
    [
        ("<mrow>" * 64 + "</mrow>" * 64, "depth"),
        ("<mi/>" * 10000, "node"),
        ("<mi>" + "x" * 1048576 + "</mi>", "byte"),
    ],
    ids=["depth", "node-count", "size"],
)
def test_document_subtrees_obey_mathml_limits(payload, limit, monkeypatch):
    from paper_fetch.formula import convert
    from paper_fetch.xml_security import parse_xml

    source = parse_xml(f"<article><math>{payload}</math></article>")

    def unexpected(*args, **kwargs):
        pytest.fail("oversized MathML reached the backend")

    monkeypatch.setattr(convert, "convert_with_texmath", unexpected)
    result = convert.convert_mathml_element_to_latex(
        source[0], display_mode=False, backend="texmath"
    )
    assert result.status == "failed" and limit in result.error


def test_mathml_conversion_reuses_checked_tree_without_mutating_it(monkeypatch):
    from paper_fetch.formula import convert, semantics
    from paper_fetch.xml_security import parse_xml

    source = parse_xml(
        "<article><math><merror><mi>q</mi></merror></math> outside</article>"
    )
    raw = convert.stringify_mathml(source[0])
    received = []
    monkeypatch.setattr(convert, "_CONVERSION_CACHE", None)

    def convert_formula(value, *, display_mode, env):
        received.append(value)
        return convert.FormulaConversionResult(
            "texmath", "ok", "q", value, None, 0, display_mode
        )

    def repeated_parse(*args, **kwargs):
        pytest.fail("already checked MathML was parsed again")

    monkeypatch.setattr(semantics, "parse_mathml_fragment", repeated_parse)
    monkeypatch.setattr(convert, "convert_with_texmath", convert_formula)
    first = convert.convert_mathml_element_to_latex(
        source[0], display_mode=False, backend="texmath"
    )
    second = convert.convert_mathml_element_to_latex(
        raw, display_mode=False, backend="texmath"
    )
    assert first.raw_mathml == second.raw_mathml == raw
    assert first.latex == second.latex == "q"
    assert received == ["<math><mrow><mi>q</mi></mrow></math>"]
    assert source[0][0].tag == "merror" and source[0].tail == " outside"


def test_oup_source_error_diagnostic_reaches_article_warning():
    from paper_fetch.http import HttpTransport
    from paper_fetch.providers.oxfordacademic import OxfordAcademicClient
    from tests.support.oxford_html import build_oxford_html_payload

    source_url = "https://academic.oup.com/example"
    metadata = {"doi": "10.1093/bioinformatics/btaa153", "title": "Example"}
    payload = build_oxford_html_payload(
        "<article><p>Readable formula content. <math><merror><mtext>invalid expression</mtext></merror></math></p></article>",
        source_url,
        metadata["doi"],
        metadata=metadata,
    )
    payload.warnings.append("existing warning")
    article = OxfordAcademicClient(HttpTransport(), {}).to_article_model(
        metadata, payload
    )
    assert "existing warning" in article.quality.warnings
    assert any(
        "1 merror" in warning and "not corrected" in warning
        for warning in article.quality.warnings
    )

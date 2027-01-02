"""Separate publication slots, literal MathML tokens and script order."""

from xml.etree import ElementTree as ET

import pytest

from paper_fetch.providers.plos import _plos_native_mathml_latex, _plos_publication_year
from tests.support.verification.fidelity import Checks
from tests.support.verification.formula_fidelity import _latex_symbols, _mathml
from tests.support.verification.xml_references import _check_printed_year


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Lee <etal>et al</etal>.. (2013) Study. doi:10.1002/mma.1476.", "2013"),
        ("Agency (ABC) (2012) Trends 2000–2020.", "2012"),
        (
            "Research report. Publisher;2014. Available from: <ext-link>https://example.org/2023</ext-link>.",
            "2014",
        ),
        (
            "Conference 2012. 2013. <comment>doi: <ext-link>10.1002/2012</ext-link></comment>",
            "2013",
        ),
        ("Report. doi:10.1002/mma.1476.", None),
        (
            "Report. <ext-link>https://example.org/2023</ext-link>. Accessed June 20, 2024.",
            None,
        ),
        (
            "Report. [cited 10/09/2021]. Available from: <ext-link>https://example.org/2023</ext-link>",
            None,
        ),
    ],
)
def test_printed_year_ignores_access_dates_and_doi_suffixes(text, expected):
    entry = ET.fromstring(
        f'<ref><mixed-citation publication-type="other">{text}</mixed-citation></ref>'
    )
    assert _plos_publication_year(entry[0], "") == expected
    for year in (expected, "1476"):
        checks = Checks()
        _check_printed_year(checks, entry, "plos", "", year, "ref", "target")
        assert [i.code for i in checks.issues] == (
            [] if year == expected else ["reference_target_mismatch"]
        )


@pytest.mark.parametrize(
    ("source", "latex", "expected"),
    [
        ("<mi>√</mi><mn>2</mn>", r"{\sqrt{}}2", r"{\mmlToken{mi}{√}}2"),
        ("<msqrt><mn>2</mn></msqrt>", r"\sqrt{2}", r"\sqrt{2}"),
        ("<mo>⌀</mo>", r"\varnothing", r"\mmlToken{mo}{⌀}"),
        ("<mi>⌀</mi><mi>∅</mi>", r"\varnothing\varnothing", r"\varnothing\varnothing"),
        ("<mi>⌀</mi><mi>⌀</mi>", r"\varnothing", r"\varnothing"),
        ("<mi>⌀</mi>", r"\varnothingElse", r"\varnothingElse"),
        ("<mi>∊</mi>", r"\in", r"\mmlToken{mi}{∊}"),
        ("<mi>∊</mi><mo>∈</mo>", r"\in\in", r"\in\in"),
    ],
)
def test_texmath_candidate_requires_an_unambiguous_glyph(source, latex, expected):
    node = ET.fromstring(f"<math>{source}</math>")
    assert _plos_native_mathml_latex(node, latex, "texmath") == expected
    assert _plos_native_mathml_latex(node, latex, "mathml-to-latex") == latex


@pytest.mark.parametrize(
    ("source", "valid", "wrong"),
    [
        ("<mi>√</mi><mn>2</mn>", r"\mmlToken{mi}{√}2", r"\sqrt{2}"),
        ("<mo>⌀</mo>", r"\mmlToken{mo}{⌀}", r"\varnothing"),
        ("<mi>℘</mi>", r"\wp", "wp"),
        ("<mo>⇐</mo>", r"\Leftarrow", r"\Rightarrow"),
        ("<mi>∊</mi>", r"\mmlToken{mi}{∊}", r"\in"),
        (
            "<munderover><mo>⇄</mo><mi>x</mi><mi>y</mi></munderover>",
            r"\underset{x}{\overset{y}{\rightleftarrows}}",
            r"\underset{x}{\overset{y}{\rightleftharpoons}}",
        ),
        (
            '<menclose notation="updiagonalstrike"><mi>a</mi></menclose><mi>b</mi>',
            r"\cancel{a}b",
            r"\cancel{ab}",
        ),
        (
            "<munderover><mo>⇌</mo><mi>x</mi><mi>y</mi></munderover>",
            r"\underset{x}{\overset{y}{\rightleftharpoons}}",
            r"\underset{y}{\overset{x}{\rightleftharpoons}}",
        ),
    ],
)
def test_original_tokens_and_spans_are_required_by_the_verifier(source, valid, wrong):
    tokens = list(_mathml(ET.fromstring(f"<math>{source}</math>")))
    assert tokens == list(_latex_symbols(valid))
    assert tokens != list(_latex_symbols(wrong))

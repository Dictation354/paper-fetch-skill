"""Small changes to captured LaTeXML styles must remain detectable."""

from xml.etree import ElementTree as ET

import pytest

from paper_fetch.providers._arxiv_math import compare_mathml, reconcile_mathml


def _hast(xml):
    root = ET.fromstring(xml)
    return {
        "type": "element",
        "tagName": root.tag,
        "properties": root.attrib,
        "children": [{"type": "text", "value": root.text}] if root.text else [],
    }


@pytest.mark.parametrize(
    ("source", "rendered"),
    [
        ('<mo fence="true">∥</mo>', '<mo fence="false">∥</mo>'),
        ('<mo fence="true">∥</mo>', "<mo>∥</mo>"),
        ('<mo fence="true">∥</mo>', '<mo fence="true">‖</mo>'),
        ('<mo minsize="1.200em" maxsize="1.200em">(</mo>', "<mo>(</mo>"),
        (
            '<mo minsize="1.200em" maxsize="1.300em">(</mo>',
            '<mo minsize="1.200em" maxsize="1.200em">(</mo>',
        ),
        ('<mi mathsize="0.900em">𝒑</mi>', '<mi mathsize="0.800em">𝒑</mi>'),
        ('<mo class="ltx_mathvariant_bold">′</mo>', "<mo>′</mo>"),
        (
            '<mtext class="ltx_mathvariant_bold"> X</mtext>',
            '<mtext mathvariant="bold"> X</mtext>',
        ),
        (
            '<mi class="ltx_font_mathcaligraphic">ℰ</mi>',
            '<mi mathvariant="script">E</mi>',
        ),
        ("<mi>ℝ</mi>", "<mi>R</mi>"),
        ("<mphantom/>", "<mspace/>"),
        ("<mphantom><mi>x</mi></mphantom>", "<mphantom/>"),
    ],
)
def test_distinct_tokens_do_not_certify_a_conversion(source, rendered):
    report = compare_mathml(ET.fromstring(source), _hast(rendered), "x")
    assert report["status"] != "equivalent"


@pytest.mark.parametrize(
    "source",
    [
        '<mo class="ltx_mathvariant_bold" mathvariant="normal">↑</mo>',
        '<mi mathsize="1em foo">𝒑</mi>',
        '<mi class="ltx_font_mathcaligraphic">E</mi>',
        '<mi class="ltx_math_unparsed">𝒑</mi>',
        '<mtext class="ltx_font_smallcaps">MC</mtext>',
    ],
)
def test_unsupported_style_cannot_be_repaired(source):
    latex = r"\mathbf{p}\uparrow"
    final, report = reconcile_mathml(
        ET.fromstring(source), _hast("<mi>p</mi>"), r"\bm{p}", latex, pytest.fail
    )
    assert final == latex and report["status"] == "unverified"


def test_operator_repair_respects_control_word_boundary():
    final, report = reconcile_mathml(
        ET.fromstring('<mo fence="true">∥</mo>'),
        _hast("<mo>∥</mo>"),
        r"\lVert",
        r"\parallelism",
        pytest.fail,
    )
    assert final == r"\parallelism" and report["status"] == "mismatch"


def test_sizing_a_token_cannot_substitute_another_operand():
    final, report = reconcile_mathml(
        ET.fromstring('<mi mathsize="0.900em">𝒑</mi>'),
        _hast('<mi data-latex="q">q</mi>'),
        r"\bm{p}",
        "q",
        pytest.fail,
    )
    assert final == "q" and report["status"] == "mismatch"


def test_dynamic_fences_retain_their_commands_during_bold_repair():
    from paper_fetch.providers._arxiv_math import _operator

    latex = r"\left\lbrack \boldsymbol{x} \right\rbrack"
    for char in "[]":
        assert _operator(latex, ET.fromstring(f"<mo>{char}</mo>"), char) == latex

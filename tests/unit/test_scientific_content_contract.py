"""Negative controls for content assertions, not publisher evidence."""

import pytest
from bs4 import BeautifulSoup

from paper_fetch.models.render import render_provider_preview
from tests.support.canonical_content import comparable_cell, formula_route
from tests.support.scientific_content import assert_mathml_formulas, scientific_text_key


@pytest.mark.parametrize(
    "left,right",
    [
        ("1.5 mg", "15 mg"),
        ("-0.5", "0.5"),
        ("x²", "x₂"),
        ("$x^{2}$", "$x_{2}$"),
        ("1e-5", "1e5"),
        ("M", "m"),
        (r"$x_{2}\hspace{40pt}$", r"$x_{3}\hspace{40pt}$"),
    ],
)
def test_scientific_comparisons_reject_changed_meaning(left, right):
    assert scientific_text_key(left) != scientific_text_key(right)
    assert comparable_cell(left) != comparable_cell(right)


@pytest.mark.parametrize(
    "left,right",
    [
        ("x²", "x<sup>2</sup>"),
        ("x₂", "$x_{2}$"),
        ("−0.5", "-0.5"),
        ("**1.5 mg**", "1.5 mg"),
        (r"$x_{2}\hspace{40pt}$", "$x_{2}$"),
    ],
)
def test_scientific_comparisons_accept_equivalent_presentation(left, right):
    assert scientific_text_key(left) == scientific_text_key(right)
    assert comparable_cell(left) == comparable_cell(right)


@pytest.mark.parametrize(
    "alt,route",
    [
        ("", "mathml"),
        ("  ", "mathml"),
        ("No alternative text available", "mathml"),
        (" no alternative text available ", "mathml"),
        ("x", "tex"),
    ],
)
def test_formula_route_never_treats_placeholder_as_tex(alt, route):
    node = BeautifulSoup("<math><mi>x</mi></math>", "xml").math
    node["alttext"] = alt
    assert formula_route(node) == route
    if route == "mathml":
        assert assert_mathml_formulas([node], "$x$") == 1
        with pytest.raises(AssertionError):
            assert_mathml_formulas([node], "")


def test_cell_fraction_grouping_is_not_flattened():
    assert comparable_cell(r"$\frac{ab}{c}$") != comparable_cell(r"$\frac{a}{bc}$")


def test_math_oracle_ignores_spacing_dimensions_but_rejects_changed_numbers():
    node = BeautifulSoup("<math><mi>x</mi><mo>=</mo><mn>2</mn></math>", "xml").math
    assert assert_mathml_formulas([node], r"$x=2\hspace{40pt}$") == 1
    with pytest.raises(AssertionError):
        assert_mathml_formulas([node], r"$x=3\hspace{2pt}$")


def test_copernicus_table_oracle_resolves_source_bibliography_and_detects_loss():
    from defusedxml.ElementTree import fromstring

    from paper_fetch.providers._article_markdown_copernicus import parse_copernicus_xml
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.inline_fidelity import xml_targets
    from tests.support.verification.table_fidelity import (
        check_rendered_table,
        check_table_part,
        observe_table,
    )

    xml = (
        b'<article><body><table-wrap><table><tr><td>Data</td><td><xref ref-type="bibr" rid="r1"/></td>'
        b'</tr></table></table-wrap></body><back><ref-list><ref id="r1">'
        b"<label>Smith(2020)Smith and Jones</label></ref></ref-list></back></article>"
    )
    url = "https://acp.copernicus.org/articles/1/2/"
    result = parse_copernicus_xml(xml, source_url=url)
    root = fromstring(xml)
    wrap = root.find("./body/table-wrap")
    (expected,) = observe_table(
        wrap,
        source="/article[1]/body[1]/table-wrap[1]",
        source_url=url,
        provider="copernicus",
    )
    registry = result.sources.registry
    (part,) = (p for obj in registry.objects.values() for p in obj.parts)
    checks = Checks()
    check_table_part(
        checks,
        expected,
        part,
        targets=xml_targets({str(i): el for i, el in enumerate(root.iter())}),
    )
    good = render_provider_preview(result.body_sections)
    assert f'<a href="{url}#r1">Smith (2020)</a>' in good
    check_rendered_table(checks, part, good, target="body.md", registry=registry)
    assert not checks.issues
    for bad in (
        good.replace("Smith (2020)", ""),
        good.replace("2020", "2021"),
        good.replace("#r1", "#r2"),
    ):
        checks = Checks()
        check_rendered_table(checks, part, bad, target="body.md", registry=registry)
        assert checks.issues


def test_plos_formula_oracle_requires_exact_source_identity_and_official_route():
    from tests.support.object_content import image_matches_source

    source = '<inline-formula><inline-graphic href="info:doi/10.1371/journal.pcbi.1003118.e001"/></inline-formula>'
    url = "https://journals.plos.org/ploscompbiol/article/file?id=10.1371/journal.pcbi.1003118.e001&type=thumbnail"
    assert image_matches_source(url, None, source, "plos")
    for wrong in (
        url.replace(".e001", ".e002"),
        url.replace("journals.plos.org", "unrelated.example"),
        url.replace("ploscompbiol", "plosbiology"),
    ):
        assert not image_matches_source(wrong, None, source, "plos")


def _read_tables(source, *, xml=False):
    from paper_fetch.extraction.source_ledger import DocumentSources, Resource
    from tests.support.elsevier_routes import build_elsevier_article
    from tests.support.object_content import table_reading
    from tests.support.oxford_html import build_oxford_html_article

    raw = source.encode()
    url = "https://academic.oup.com/bioinformatics/article/1/2/3/4"
    if xml:
        url = "https://api.elsevier.com/content/article/doi/10.1016/test"
        article = build_elsevier_article(raw)
    else:
        article = build_oxford_html_article(
            source, url, "10.1093/bioinformatics/btaa161"
        )
    inputs = DocumentSources()
    inputs.add(Resource("primary", "xml" if xml else "html", raw, url))
    return inputs, table_reading(article)


def test_table_objects_cannot_reuse_or_exchange_rows():
    from tests.support.object_content import assert_source_tables, rendered_tables

    inputs, reading = _read_tables(
        "<article><table><tr><th>A</th><th>B</th></tr><tr><td>x</td><td>1.5</td></tr></table>"
        "<table><tr><th>A</th><th>B</th></tr><tr><td>y</td><td>-0.5</td></tr></table></article>"
    )
    assert_source_tables(inputs, reading)
    text = reading.envelope.markdown
    a, b = rendered_tables(text)
    first = text[a.start : a.end]
    second = text[b.start : b.end]
    assert "1.5" in first and "-0.5" in second
    for one, two in [(second, first), (first, ""), (first, first)]:
        bad = text[: a.start] + one + text[a.end : b.start] + two + text[b.end :]
        with pytest.raises(AssertionError):
            assert_source_tables(inputs, reading, markdown=bad)


def test_elsevier_float_callout_requires_both_physical_rows():
    from tests.support.object_content import assert_source_tables

    inputs, reading = _read_tables(
        '<article><body><para><cross-ref refid="t1">Table 1</cross-ref></para></body>'
        '<floats><table id="t1"><tgroup cols="2"><tbody><row><entry>x</entry>'
        "<entry>1.5</entry></row><row><entry>y</entry><entry>-0.5</entry></row>"
        "</tbody></tgroup></table></floats></article>",
        xml=True,
    )
    assert_source_tables(inputs, reading)
    text = reading.envelope.markdown
    (row,) = (line for line in text.splitlines() if "-0.5" in line)
    with pytest.raises(AssertionError):
        assert_source_tables(inputs, reading, markdown=text.replace(row, ""))


def test_object_position_rejects_moving_complete_table():
    from tests.support.object_content import assert_source_tables, rendered_tables

    before = "The preceding experimental paragraph establishes the source location for this table."
    after = "The following experimental paragraph discusses the observations from this table."
    inputs, reading = _read_tables(
        f"<article><p>{before}</p><table><tr><th>A</th><th>B</th></tr>"
        f"<tr><td>x</td><td>1.5</td></tr></table><p>{after}</p></article>"
    )
    assert_source_tables(inputs, reading)
    text = reading.envelope.markdown
    (table,) = rendered_tables(text)
    assert text.index(before) < table.start < text.index(after)
    moved = (
        text[: table.start] + text[table.end :] + "\n\n" + text[table.start : table.end]
    )
    with pytest.raises(AssertionError):
        assert_source_tables(inputs, reading, markdown=moved)


def test_figure_caption_must_belong_to_own_image():
    from types import SimpleNamespace

    from tests.support.object_content import assert_figure_bindings

    fixture = SimpleNamespace(provider="pnas", doi="contract")
    article = SimpleNamespace(assets=[])
    soup = BeautifulSoup(
        '<div id="bodymatter"><figure class="graphic"><img src="https://example.org/one.png"/><figcaption>Figure 1. First experiment at 1.5 mg.</figcaption></figure><figure class="graphic"><img src="https://example.org/two.png"/><figcaption>Figure 2. Second experiment at -0.5 mg.</figcaption></figure></div>',
        "lxml",
    )
    first = "![Figure 1](https://example.org/one.png)\n\nFigure 1. First experiment at 1.5 mg."
    second = "![Figure 2](https://example.org/two.png)\n\nFigure 2. Second experiment at -0.5 mg."
    markdown = first + "\n\n" + second
    assert assert_figure_bindings(fixture, soup, article, markdown) == 2
    with pytest.raises(AssertionError):
        assert_figure_bindings(
            fixture, soup, article, markdown.replace("Figure 1", "Figure 9")
        )
    swapped = (
        markdown.replace("one.png", "TEMP.png")
        .replace("two.png", "one.png")
        .replace("TEMP.png", "two.png")
    )
    with pytest.raises(AssertionError):
        assert_figure_bindings(fixture, soup, article, swapped)


def test_elsevier_main_table_requires_native_placement_evidence():
    from tests.support.elsevier_routes import build_elsevier_markdown

    xml = b"""<article><floats><table id="t1"><label>Table 1</label>
    <tgroup cols="1"><tbody><row><entry>Measured flux</entry></row></tbody></tgroup>
    </table></floats><body><section><section-title>Evidence</section-title>
    <para>Table 10.</para><para>Table 1 of Appendix C.</para>
    <para>See Supplementary Table 1.</para><para>Ordinary mention of Table 1.</para>
    <para>In this paragraph <cross-ref refid="t1">Table 1</cross-ref><float-anchor refid="t1"/> is called out.</para>
    <para>Following paragraph.</para></section></body></article>"""
    markdown = build_elsevier_markdown(xml)
    assert markdown.count("Measured flux") == 1
    assert (
        markdown.index("is called out.")
        < markdown.index("Measured flux")
        < markdown.index("Following paragraph.")
    )


def test_plos_figure_oracle_requires_same_object_and_official_rendition():
    from tests.support.object_content import image_matches_source

    source = '<fig><graphic xlink:href="info:doi/10.1371/journal.pone.123.g001"/></fig>'
    url = "https://journals.plos.org/plosone/article/figure/image?size=large&id=10.1371/journal.pone.123.g001"
    assert image_matches_source(url, None, source, "plos")
    for wrong in (
        url.replace("g001", "g002"),
        url.replace("pone.123", "pone.456"),
        url.replace("large", "small"),
        url.replace("plosone", "plosbiology"),
    ):
        assert not image_matches_source(wrong, None, source, "plos")


def test_copernicus_unlabelled_figure_needs_an_exact_unique_target():
    from defusedxml.ElementTree import fromstring

    from tests.support.verification.fidelity import Checks
    from tests.support.verification.inline_fidelity import (
        check_content,
        source_events,
        xml_targets,
    )

    url = "https://hess.copernicus.org/articles/21/2923/2017/paper.xml"
    figure = '<fig id="Ch1.F5"><caption><p>Diagram</p></caption></fig>'
    for target, label, href, valid in (
        (figure, "Ch1.F5", "#Ch1.F5", True),
        (figure, "Ch1.F6", "#Ch1.F5", False),
        (figure, "Ch1.F5", "#Ch1.F6", False),
        (figure + figure, "Ch1.F5", "#Ch1.F5", False),
        ('<sec id="Ch1.F5"/>', "Ch1.F5", "#Ch1.F5", False),
    ):
        root = fromstring(
            f'<article><p><xref ref-type="fig" rid="Ch1.F5"/></p>{target}</article>'
        )
        targets = xml_targets({str(i): el for i, el in enumerate(root.iter())})
        checks = Checks()
        check_content(
            checks,
            "source",
            "model",
            source_events(root[0], url, targets=targets),
            [("a", href), ("text", label), ("/a", "")],
            source_url=url,
        )
        assert (not checks.issues) == valid

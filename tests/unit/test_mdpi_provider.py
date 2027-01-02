from __future__ import annotations

import tempfile
from pathlib import Path
from unittest import mock

import pytest

from paper_fetch.artifacts import ArtifactStore
from paper_fetch.extraction.html.signals import HtmlExtractionFailure
from paper_fetch.http import RequestFailure
from paper_fetch.providers import _mdpi_markdown
from paper_fetch.providers.browser_runtime import types as browser_types
from paper_fetch.providers.mdpi import MdpiClient
from tests.support._atypon_browser_workflow_provider_support import (
    AssetTransport,
    AtyponBrowserWorkflowProviderTestCase,
    _typed_raw_payload,
    png_header,
)
from tests.support._browser_workflow_deps import install_browser_workflow_deps
from tests.support._paper_fetch_support import fulltext_pdf_bytes
from tests.support.browser_assets import browser_payload

MDPI_STRUCTURE_DOI = "10.3390/membranes15030093"
MDPI_PDF_FALLBACK_DOI = "10.3390/en16186655"
MDPI_LANDING_URL = "https://www.mdpi.com/2077-0375/15/3/93"
MDPI_PDF_URL = "https://www.mdpi.com/2077-0375/15/3/93/pdf"
MDPI_XML_URL = "https://www.mdpi.com/2077-0375/15/3/93/xml"
MDPI_TITLE = (
    "Simulation of Carbon Dioxide Absorption in a Hollow Fiber Membrane Contactor "
    "Under Non-Isothermal Conditions"
)


def test_mdpi_material_identity_requires_one_article_control_and_matching_modal():
    """Constructed controls isolate DOI, position, article path and file number."""
    from paper_fetch.providers.supplementary import _html_assets, _material_inputs

    main = f"/article/{MDPI_STRUCTURE_DOI}/s1"
    download = "/2077-0375/15/3/93/s1?version=1"
    entry = f'<div class="html-p">Data <a href="{main}">File 1</a>.</div>'
    modal = f"""<div id="supplementaryModal"><ul><li>
        <a name="supplementary_file1"></a><p><a href="{download}">ZIP</a></p>
        </li></ul></div>"""

    def assets(article, dialog):
        html = f"""<meta name="citation_doi" content="{MDPI_STRUCTURE_DOI}">
            <section><h2>Supplementary Materials</h2>{article}</section>
            <section><h2>References</h2><a href="{main}">Citation</a></section>
            {dialog}"""
        rows, unsupported = _html_assets(
            _material_inputs(html, MDPI_LANDING_URL), "mdpi"
        )
        assert not unsupported
        return rows

    (paired,) = assets(entry, modal)
    assert paired["url"] == "https://www.mdpi.com" + main
    assert paired["source_href"] == download
    assert paired["caption"] == "Data File 1 ."
    assert [a["source_href"] for a in assets(entry * 2, modal)] == [
        main,
        main,
        download,
    ]
    assert [a["source_href"] for a in assets("", modal)] == [download]
    assert [
        a["source_href"] for a in assets(entry, modal.replace("file1", "file2"))
    ] == [main, download]
    assert not assets(entry.replace(MDPI_STRUCTURE_DOI, "10.3390/other"), "")
    assert not assets(entry.replace(main, "https://elsewhere.example" + main), "")
    assert not assets("", modal.replace("/3/93/", "/3/94/"))


def test_mdpi_article_fields_require_matching_identity_slot_and_visible_expression():
    """Constructed direct Nuxt record with one empty and one rendered formula."""
    import json

    import pytest
    from bs4 import BeautifulSoup

    from paper_fetch.providers._mdpi_snapshot import (
        public_article_fields,
        register_article_inputs,
    )
    from paper_fetch.source_snapshot import SourceInputs, sanitized_source

    key = "2077-0375-15-3-93"
    state = [
        {"data": 1},
        ["ShallowReactive", 2],
        {key: 3, f"article-{key}-guest": 5},
        {"contents": 4},
        '<section id="terms"><p><math><mi>x</mi></math> and <math><mi>y</mi></math></p></section>',
        {"reference": 6},
        {"doi": 7},
        MDPI_STRUCTURE_DOI,
    ]
    html = f"""<link rel="canonical" href="{MDPI_LANDING_URL}">
        <meta name="citation_doi" content="{MDPI_STRUCTURE_DOI}">
        <div id="article-contents"><section id="terms"><p>
        <mjx-container ctxtmenu_counter="1"><mjx-lazy data-mjx-lazy="1"></mjx-lazy></mjx-container>
        and <mjx-container class="MathJax" ctxtmenu_counter="2">
        <mjx-math>y</mjx-math><mjx-speech></mjx-speech></mjx-container></p></section></div>
        <script id="__NUXT_DATA__" type="application/json">{json.dumps(state)}</script>"""

    def project(page):
        return public_article_fields(BeautifulSoup(page, "lxml"), MDPI_LANDING_URL)

    def read(page):
        client = MdpiClient(None, {})
        metadata = {"doi": MDPI_STRUCTURE_DOI, "title": "Terms"}
        prose = "The measured sample is stable under routine observations. " * 15
        page = page.replace(
            '<section id="terms">', '<section id="terms"><h2>Terms</h2>', 1
        )
        page = page.replace("</section></div>", f"<p>{prose}</p></section></div>", 1)
        raw = browser_payload(client, page, MDPI_LANDING_URL, metadata)
        return client.to_article_model(metadata, raw)

    data = project(html)["article-fields.json"]
    assert set(data) == {"canonical", "doi", "math"}
    assert list(data["math"].values()) == [
        ["1", "<math><mi>x</mi></math>"],
        ["2", "<math><mi>y</mi></math>"],
    ]
    assert not project(html.replace(MDPI_STRUCTURE_DOI, "10.3390/wrong", 1))
    assert not project(html.replace('id="terms"', 'id="other"'))
    assert not project(html.replace("<math><mi>y</mi></math>", ""))
    mismatched = html.replace('data-mjx-lazy="1"', 'data-mjx-lazy="2"')
    assert list(project(mismatched)["article-fields.json"]["math"].values()) == [
        ["2", "<math><mi>y</mi></math>"]
    ]
    incomplete = read(mismatched)
    assert incomplete.quality.semantic_losses.formula_missing_count == 1
    assert incomplete.sections[0].text.startswith("[Formula unavailable] and $y$")
    alternate = html.replace("<mjx-math>y", "<mjx-math>z")
    assert list(project(alternate)["article-fields.json"]["math"].values()) == [
        ["1", "<math><mi>x</mi></math>"]
    ]
    assert read(alternate).sections[0].text.split()[:3] == ["$x$", "and", "z"]
    raw = sanitized_source(html.encode(), "html")
    assert b"__NUXT_DATA__" not in raw
    for bad in (
        dict(data, doi="10.3390/wrong"),
        dict(data, canonical="/wrong"),
        dict(
            data,
            math=dict(zip(data["math"], reversed(data["math"].values()), strict=True)),
        ),
    ):
        inputs = SourceInputs(
            resources={"article-fields.json": json.dumps(bad).encode()}
        )
        inputs.record_html(raw.decode(), MDPI_LANDING_URL)
        with pytest.raises(ValueError, match="does not match|do not match"):
            register_article_inputs(inputs)


def test_mdpi_gallery_checks_each_original_panel_location_order_and_parent():
    """Constructed two-panel figure with an inline control, gallery and popup."""
    from paper_fetch.models.codec import article_from_payload
    from tests.support.verification.source_audit import audit_source

    prose = (
        "The recorded observations cover different temperatures and flow rates. " * 15
    )
    photos = [f'<img data-original="/{k}.png" src="/{k}.png">' for k in ("a", "b")]
    gallery = "".join(photos)
    originals = "".join(
        f'<button class="html-media-button">{i}</button>' for i in photos
    )
    control = (
        '<div class="html-fig_img">'
        '<div class="html-figpopup html-figpopup-link" href="#fig_body_display_f1">'
    )
    caption = '<div class="html-fig_description"><b>Figure 1.</b> Flow rates.</div>'
    html = f"""<article><div id="article-contents"><section><h2>Results</h2><p>{prose}</p>
        <div class="html-fig-wrap" id="f1">{control}{originals}</div></div>{caption}</div></section>
        <section type="display-objects"><div class="html-fig-wrap" id="media_f1">
        {control}{gallery}</div></div>{caption}</div></section></div></article>
        <div class="html-fig_show mfp-hide" id="fig_body_display_f1">
        <div class="html-img">{gallery}</div></div>"""
    client = MdpiClient(transport=None, env={})
    metadata = {"doi": MDPI_STRUCTURE_DOI, "title": "Flow rates"}
    raw = browser_payload(client, html, MDPI_LANDING_URL, metadata)
    article = article_from_payload(client.to_article_model(metadata, raw).to_dict())
    owner, child = article.object_registry.objects.values()
    assert (owner.kind, child.kind) == ("figure", "figure_panel")
    assert owner.source_anchor == "#f1"
    assert (child.parent_role, child.parent_object_id) == ("panel", owner.object_id)
    assert owner.source_order < child.source_order

    def unresolved():
        return [
            item["source"]
            for item in audit_source(raw.content, article)["checks"]["issues"]
            if item["gate"] == "G1" and item["code"] == "source_unclaimed"
        ]

    assert not unresolved()
    child.parent_object_id = None
    assert any(key.endswith("/img[2]") for key in unresolved())
    child.parent_object_id = owner.object_id
    child.source_order, owner.source_order = owner.source_order, child.source_order
    assert any(key.endswith("/img[2]") for key in unresolved())
    child.source_order, owner.source_order = owner.source_order, child.source_order
    child.representation("image").source_locator["url"] = "https://www.mdpi.com/c.png"
    assert any(key.endswith("/img[2]") for key in unresolved())


def test_mdpi_missing_caption_slots_and_native_popup_keep_individual_sources():
    """Construct a script-free table title with a gallery and two popup equations."""
    from collections import Counter
    from dataclasses import replace

    from paper_fetch.models.codec import article_from_payload
    from tests.support.verification.source_audit import audit_source

    def slot(i):
        return f'<mjx-container ctxtmenu_counter="{i}"><mjx-lazy data-mjx-lazy="{i}"></mjx-lazy></mjx-container>'

    def title(x, y):
        return f'<b>Table 1.</b> Flow {x} and <a href="#sec1">rates</a> {y}.'

    def table(name, i):
        return f"""<div class="html-table-wrap" id="{name}"><div class="html-table_wrap_td">
            <div class="html-tablepopup" href="#table_body_display_t1"></div></div>
            <div class="html-table_wrap_discription">{title(slot(i), slot(i + 1))}</div></div>"""

    prose = "The recorded observations cover temperatures and flow rates. " * 15
    popup = title("<math><mi>x</mi></math>", "<math><mi>y</mi></math>")
    html = f"""<article><div id="article-contents"><section id="sec1"><h2>Rates</h2>
        <p>{prose}</p>{table("t1", 1)}</section>
        <section type="display-objects">{table("media_t1", 3)}</section></div></article>
        <div class="html-table_show mfp-hide" id="table_body_display_t1">
        <div class="html-caption">{popup}</div><table><tbody><tr><td>1</td><td>2</td></tr></tbody></table></div>"""
    client = MdpiClient(None, {})
    meta = {"doi": MDPI_STRUCTURE_DOI, "title": "Rates"}
    raw = browser_payload(client, html, MDPI_LANDING_URL, meta)
    article = article_from_payload(client.to_article_model(meta, raw).to_dict())
    (owner,) = article.object_registry.objects.values()
    original = owner.rich_title

    def issues(source=raw.content):
        return Counter(
            i["code"] for i in audit_source(source, article)["checks"]["issues"]
        )

    assert article.quality.semantic_losses.formula_missing_count == 4
    assert issues() == {"formula_degraded": 4}
    lead, first, copy, x, _, link, _, second, mirror, y, end = original
    assert [x.latex, y.latex] == ["x", "y"]
    assert [t.value for t in (first, copy, second, mirror)] == [
        "[Formula unavailable]"
    ] * 4
    assert link.destination == MDPI_LANDING_URL + "#sec1"

    owner.rich_title = (lead, copy, first, *original[3:])
    assert "object_binding_unresolved" in issues()
    owner.rich_title = (*original[:3], replace(x, latex="z"), *original[4:])
    assert "inline_semantics_lost" in issues()
    owner.rich_title = (*original[:3], y, *original[4:9], x, end)
    assert "object_binding_unresolved" in issues()
    owner.rich_title = (lead, replace(first, value=""), *original[2:])
    assert "formula_diagnostic_missing" in issues()
    owner.rich_title = (
        *original[:5],
        replace(link, destination="#wrong"),
        *original[6:],
    )
    assert "reference_target_mismatch" in issues()
    owner.rich_title = original
    for old, new in (
        ('href="#table_body_display_t1"', 'href="#other"'),
        (">rates</a>", ">flows</a>"),
        ('href="#sec1"', 'href="#other"'),
    ):
        mismatched = browser_payload(
            client, html.replace(old, new, 1), MDPI_LANDING_URL, meta
        )
        assert "inline_semantics_lost" in issues(mismatched.content)


def test_mdpi_numbered_list_and_table_keep_reading_order_and_operators():
    """Constructed list and factor cells from the two affected HTML structures."""
    from dataclasses import replace

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import ListBlock, MathInline, walk_content
    from tests.support.verification.formula_fidelity import _latex_symbols
    from tests.support.verification.source_audit import audit_source

    prose = "The reported measurements compare several locations over time. " * 15
    html = f"""<article><div id="article-contents"><section id="sec1"><h2>Results</h2>
        <div class="html-p">{prose}</div><dl class="html-order">
        <dt>1.</dt><dd><div class="html-p">First result.</div></dd>
        <dt>2.</dt><dd><div class="html-p">Second result.</div></dd>
        <dt>3.</dt><dd><div class="html-p">Third result.</div></dd></dl>
        <div class="html-p">The analysis follows these observations.</div>
        <table><tbody><tr><td>Variation</td>
        <td><math><mrow><mo>÷</mo><mn>1.12</mn></mrow></math></td>
        <td><math><mrow><mo>×</mo><mn>3</mn></mrow></math></td>
        </tr></tbody></table></section></div></article>"""
    client = MdpiClient(None, {})
    metadata = {"doi": MDPI_STRUCTURE_DOI, "title": "Results"}
    raw = browser_payload(client, html, MDPI_LANDING_URL, metadata)
    article = article_from_payload(client.to_article_model(metadata, raw).to_dict())

    def codes():
        return {
            i["code"] for i in audit_source(raw.content, article)["checks"]["issues"]
        }

    assert not codes()
    section = article.sections[0]
    original = section.segments
    lead, listing, tail, *rest = original
    assert isinstance(listing, ListBlock) and len(listing.items) == 3
    section.segments = (lead, tail, listing, *rest)
    assert "block_order_changed" in codes()
    section.segments = (lead, replace(listing, items=listing.items[::-1]), tail, *rest)
    assert "block_order_changed" in codes()
    section.segments = original
    (table,) = article.object_registry.objects.values()
    cells = table.parts[0].groups[0].rows[0]
    division, product = [
        item
        for cell in cells
        for item in walk_content(cell.content)
        if isinstance(item, MathInline)
    ]
    assert division.latex.replace(r"\div ", "÷") == "÷1.12"
    assert product.latex == r"\times 3"
    assert list(_latex_symbols(r"\div 1.12")) == list("÷1.12")
    for wrong in (r"\times 1.12", r"\div 1.4", "1.12"):
        object.__setattr__(division, "latex", wrong)
        assert "table_column_mapping_unresolved" in codes()


def test_mdpi_styled_math_header_preserves_bold_fraktur_and_subscript():
    """Constructed MathML header with the overmark and its indexed variable."""
    from bs4 import BeautifulSoup

    from tests.support.verification.formula_fidelity import _latex_symbols, _mathml

    math = BeautifulSoup(
        """<math><mover><mrow><msub><mi mathvariant="bold-fraktur">p</mi>
        <mn>2</mn></msub></mrow><mo>=</mo></mover></math>""",
        "html.parser",
    ).math
    expected = ("=", "bold-fraktur", "p", "subscript", "2")
    assert tuple(_mathml(math)) == expected
    original = r"\overset{=}{\boldsymbol{\mathfrak{p}}_{\mathbf{2}}}"
    assert tuple(_latex_symbols(original)) == expected
    for altered in (
        original.replace(r"\boldsymbol", ""),
        original.replace(r"\mathfrak", ""),
        original.replace("2", "3"),
        original.replace("=", "-"),
    ):
        assert tuple(_latex_symbols(altered)) != expected


def _inline_wrapper_regression_html() -> str:
    filler = " ".join(["body words for MDPI extraction threshold"] * 120)
    display_formula = """
<div class="html-disp-formula-info" id="FD1-inline-wrapper">
  <div class="f">
    <math display="block"><semantics><mrow><mi>E</mi><mo>=</mo><mi>m</mi></mrow></semantics></math>
  </div>
  <div class="l"><label>(1)</label></div>
</div>
"""
    return f"""
<html>
  <head>
    <meta name="citation_title" content="LESS Spark Ignition Engine: An Innovative Alternative to the Crankshaft Mechanism">
  </head>
  <body>
    <article>
      <div id="article-contents">
        <section class="html-abstract">
          <h2>Abstract</h2>
          <div class="html-p">Abstract text.</div>
        </section>
        <section class="html-body">
          <h2 data-nested="1">1. Inline Wrapper Regression</h2>
          <div class="html-p">{filler}</div>
          <div class="html-p">
            A display equation must remain a block:{display_formula}
            where <span class="html-italic">u</span>′ is the instantaneous velocity fluctuation,
            Γ is the efficiency function of the turbulent flow on the flame strain,
            <span class="html-bold">C</span> is a modelling constant,
            <span class="html-italic">Sc</span> is the Schmidt number, r<sub>bg</sub> is the current mean flame radius
            and <span class="html-italic">g</span> is a function accounting for the laminar-turbulent transition of the flame front.
          </div>
          <div class="html-p">
            where <div><span class="html-italic">u′</span></div> is the instantaneous velocity fluctuation,
            Γ is the efficiency function of the turbulent flow on the flame strain,
            <div><span class="html-bold">C</span></div> is a modelling constant,
            <div>Sc</div> is the Schmidt number, r<sub>bg</sub> is the current mean flame radius
            and <div>g</div> is a function accounting for the laminar-turbulent transition of the flame front.
          </div>
          <div class="html-p">
            where <div><span class="html-italic">L</span></div> is the distance between the piston and the cylinder head,
            and <div>ω<sub>eng</sub></div> is the engine speed in rad.s<sup>−1</sup>.
          </div>
        </section>
      </div>
    </article>
  </body>
</html>
"""


def test_pending_and_processed_mdpi_mathjax_slots_have_a_single_checked_expression():
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import MathInline, walk_content
    from tests.support.verification.source_audit import audit_source

    prose = "These measurements were compared across several locations and years. " * 12
    client = MdpiClient(transport=None, env={})
    metadata = {"doi": MDPI_STRUCTURE_DOI, "title": "Measurements"}
    preview = '<span class="MathJax_Preview"><math><mi>x</mi></math></span>'
    frame = """<span class="MathJax MathJax_Processed" id="MathJax-Element-1-Frame">
      <nobr><span class="math" id="MathJax-Span-1">x</span></nobr></span>"""
    for middle, script_value, expected in (
        ("", "x", ["x"]),
        (frame, "x", ["x"]),
        (frame, "y", ["x"]),
        ("", "y", ["x"]),
        (" and ", "y", ["x", "y"]),
    ):
        html = f"""<article><div id="article-contents"><section><h2>Measurements</h2>
          <p>{prose}</p><table><tr><td>{preview}{middle}
          <script type="math/mml" id="MathJax-Element-1"><math><mi>{script_value}</mi></math></script>
          </td></tr></table></section></div></article>"""
        raw = browser_payload(client, html, MDPI_LANDING_URL, metadata)
        model = article_from_payload(client.to_article_model(metadata, raw).to_dict())
        (obj,) = [
            o for o in model.object_registry.objects.values() if o.kind == "table"
        ]
        cell = obj.parts[0].groups[0].rows[0][0]
        formulas = [v for v in walk_content(cell.content) if isinstance(v, MathInline)]
        assert [v.latex for v in formulas] == expected
        assert formulas[0].source.node_path.endswith("/td[1]/span[1]/math[1]")
        issues = audit_source(raw.content, model)["checks"]["issues"]
        if script_value == "y" and len(expected) == 1:
            (conflict,) = issues
            assert (conflict["gate"], conflict["code"]) == ("G2", "formula_degraded")
            assert conflict["source"].endswith("/td[1]/script[1]")
            assert conflict["target"] == "MathJax-Element-1"
        else:
            assert not issues


def test_mdpi_disc_cell_owns_each_original_marker_and_definition(tmp_path):
    from dataclasses import replace

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import ListBlock
    from tests.support.replay import freeze_reading_artifacts
    from tests.support.verification.source_audit import audit_source

    prose = "These measurements were compared across several locations and years. " * 12
    client = MdpiClient(transport=None, env={})
    metadata = {"doi": MDPI_STRUCTURE_DOI, "title": "Measurements"}
    html = f"""<article><div id="article-contents"><section><h2>Measurements</h2>
      <p>{prose}</p><table><tr><td><dl class="html-disc">
      <dt>–</dt><dd><div class="html-p">North</div></dd>
      <dt>○</dt><dd><div class="html-p">South</div></dd>
      </dl></td></tr></table></section></div></article>"""
    raw = browser_payload(client, html, MDPI_LANDING_URL, metadata)
    model = article_from_payload(client.to_article_model(metadata, raw).to_dict())
    (obj,) = [o for o in model.object_registry.objects.values() if o.kind == "table"]
    (part,) = obj.parts
    (group,) = part.groups
    ((cell,),) = group.rows
    (listing,) = cell.content
    assert isinstance(listing, ListBlock)
    assert listing.explicit_markers == ("–", "○")
    assert not audit_source(raw.content, model)["checks"]["issues"]
    files, checks = freeze_reading_artifacts(
        model, tmp_path / "read", "none", root=tmp_path
    )
    assert not checks.issues
    body = files["body.md"].decode()
    assert body.index("–") < body.index("North") < body.index("○") < body.index("South")
    changed = replace(listing, explicit_markers=("–", None))
    missing = replace(cell, content=(changed,))
    obj.parts = (replace(part, groups=(replace(group, rows=((missing,),)),)),)
    assert any(
        issue["code"] == "table_column_mapping_unresolved"
        for issue in audit_source(raw.content, model)["checks"]["issues"]
    )


class MdpiProviderTests(AtyponBrowserWorkflowProviderTestCase):
    def test_mdpi_mathjax_group_keeps_one_source_and_reports_missing(self) -> None:
        mathml = "<math><mi>C</mi><msub><mi>O</mi><mn>2</mn></msub></math>"
        cases = (
            (mathml, "math/mml", mathml, "$CO_{2}$", 0, False),
            ("", "math/mml", mathml, "$CO_{2}$", 0, False),
            ("<math></math>", "math/tex", "CO_{2}", "$CO_{2}$", 0, False),
            ("", "math/mml", "<math></math>", "[Formula unavailable]", 1, False),
            ("", "math/tex", "", "[Formula unavailable]", 1, False),
            ("", "math/mml", mathml, "$$\nCO_{2}\n$$", 0, True),
            ("", "math/tex; mode=display", "CO_{2}", "$$\nCO_{2}\n$$", 0, True),
        )
        filler = "Measured emissions and energy demand were compared. " * 80
        for preview, script_type, source, expected, missing, display in cases:
            with self.subTest(preview=preview, script_type=script_type, source=source):
                frame = '<span class="MathJax" id="MathJax-Element-1-Frame"><span class="math">CO2</span></span>'
                if display:
                    frame = f'<div class="MathJax_Display">{frame}</div>'
                html = f"""<article id="article-contents"><h1>Energy emissions</h1><h2>Results</h2>
                <p>{filler}</p><p>Measured
                <span class="MathJax_Preview">{preview}</span>{frame}
                <script id="MathJax-Element-1" type="{script_type}">{source}</script>
                emissions.</p></article>"""
                markdown, extraction = _mdpi_markdown.extract_markdown(
                    html, MDPI_LANDING_URL
                )
                self.assertEqual(markdown.count(expected), 1)
                self.assertEqual(markdown.count("[Formula unavailable]"), missing)
                self.assertEqual(
                    extraction["semantic_losses"]["formula_missing_count"], missing
                )
                article = MdpiClient(transport=None, env={}).to_article_model(
                    {"doi": MDPI_STRUCTURE_DOI, "title": "Energy emissions"},
                    _typed_raw_payload(
                        provider="mdpi",
                        source_url=MDPI_LANDING_URL,
                        content_type="text/html",
                        body=html.encode(),
                        route="html",
                    ),
                )
                self.assertEqual(
                    article.quality.semantic_losses.formula_missing_count, missing
                )
                self.assertEqual(
                    article.to_ai_markdown().count("[Formula unavailable]"), missing
                )

    def _metadata(self) -> dict[str, object]:
        return {
            "doi": MDPI_STRUCTURE_DOI,
            "title": MDPI_TITLE,
            "landing_page_url": MDPI_LANDING_URL,
            "fulltext_links": [
                {"url": MDPI_XML_URL, "content_type": "application/xml"},
                {"url": MDPI_PDF_URL, "content_type": "application/pdf"},
            ],
        }

    def test_mdpi_html_route_uses_browser_landing_page_and_ignores_xml_url(
        self,
    ) -> None:
        client = MdpiClient(transport=None, env={})
        with tempfile.TemporaryDirectory() as tmpdir:
            runtime = self._runtime_config(tmpdir, "mdpi", MDPI_STRUCTURE_DOI)
            mocked_html = mock.Mock(
                return_value=browser_types.BrowserFetchedHtml(
                    source_url=MDPI_LANDING_URL,
                    final_url=MDPI_LANDING_URL,
                    html=(
                        "<html><head><meta name='citation_author' content='Ada Example'>"
                        f"<meta name='citation_title' content='{MDPI_TITLE}'></head>"
                        "<body><article><div id='article-contents'>"
                        "<section class='html-abstract'><h2>Abstract</h2><p>Abstract text.</p></section>"
                        "<section><h2>1. Introduction</h2>"
                        + (
                            "<p>Body text with enough words for MDPI extraction.</p>"
                            * 80
                        )
                        + "</section></div></article></body></html>"
                    ),
                    response_status=200,
                    response_headers={"content-type": "text/html"},
                    title=MDPI_TITLE,
                    summary="MDPI full text",
                    browser_context_seed={},
                )
            )
            install_browser_workflow_deps(
                client,
                load_runtime_config=mock.Mock(return_value=runtime),
                ensure_runtime_ready=mock.Mock(),
                fetch_html_with_browser=mocked_html,
            )
            raw_payload = client.fetch_raw_fulltext(
                MDPI_STRUCTURE_DOI, self._metadata()
            )
            article = client.to_article_model(self._metadata(), raw_payload)

        attempted_html = list(mocked_html.call_args.args[0])
        self.assertEqual(
            attempted_html,
            [MDPI_LANDING_URL, f"https://doi.org/{MDPI_STRUCTURE_DOI}"],
        )
        self.assertNotIn(MDPI_XML_URL, attempted_html)
        self.assertEqual(raw_payload.content.route_kind, "html")
        self.assertEqual(article.source, "mdpi_html")

    def test_mdpi_empty_shell_advances_to_next_html_candidate(self) -> None:
        self._assert_mdpi_incomplete_candidate_advances(
            "<html><head><title>Loading</title></head></html>", "empty_article_shell"
        )

    def test_mdpi_insufficient_body_advances_to_next_html_candidate(self) -> None:
        self._assert_mdpi_incomplete_candidate_advances(
            "<article id='article-contents'><h2>Results</h2><p>Short body.</p></article>",
            "insufficient_body",
        )

    def _assert_mdpi_incomplete_candidate_advances(
        self, initial_html: str, failure_code: str
    ) -> None:
        client = MdpiClient(transport=None, env={})
        resolver_url = f"https://doi.org/{MDPI_STRUCTURE_DOI}"
        with tempfile.TemporaryDirectory() as tmpdir:
            runtime = self._runtime_config(tmpdir, "mdpi", MDPI_STRUCTURE_DOI)
            mocked_html = mock.Mock(
                side_effect=[
                    browser_types.BrowserFetchedHtml(
                        source_url=MDPI_LANDING_URL,
                        final_url=MDPI_LANDING_URL,
                        html=initial_html,
                        response_status=200,
                        response_headers={"content-type": "text/html"},
                        title="Loading",
                        summary="Loading",
                        browser_context_seed={},
                    ),
                    browser_types.BrowserFetchedHtml(
                        source_url=resolver_url,
                        final_url=MDPI_LANDING_URL,
                        html=(
                            "<html><body><article id='article-contents'><h2>Results</h2>"
                            + ("<p>Complete MDPI body text.</p>" * 100)
                            + "</article></body></html>"
                        ),
                        response_status=200,
                        response_headers={"content-type": "text/html"},
                        title=MDPI_TITLE,
                        summary="Complete",
                        browser_context_seed={},
                    ),
                ]
            )
            mocked_pdf = mock.Mock()
            install_browser_workflow_deps(
                client,
                load_runtime_config=mock.Mock(return_value=runtime),
                ensure_runtime_ready=mock.Mock(),
                fetch_html_with_browser=mocked_html,
                fetch_pdf_with_browser=mocked_pdf,
            )

            raw_payload = client.fetch_raw_fulltext(
                MDPI_STRUCTURE_DOI,
                self._metadata(),
            )

        self.assertEqual(mocked_html.call_count, 2)
        self.assertEqual(
            mocked_html.call_args_list[0].args[0],
            [MDPI_LANDING_URL, resolver_url],
        )
        self.assertEqual(
            mocked_html.call_args_list[1].args[0],
            [resolver_url],
        )
        for call in mocked_html.call_args_list:
            self.assertEqual(call.kwargs["options"].readiness_budget_seconds, 60.0)
        assert raw_payload.content is not None
        attempts = raw_payload.content.diagnostics["html_attempts"]
        self.assertEqual([item["attempt"] for item in attempts], [1, 2])
        self.assertEqual(attempts[0]["failure_code"], failure_code)
        self.assertTrue(attempts[0]["candidate_continuation"])
        self.assertEqual(attempts[1]["result"], "success")
        mocked_pdf.assert_not_called()
        self.assertEqual(raw_payload.content.route_kind, "html")

    @mock.patch(
        "paper_fetch.providers.browser_runtime.html_page.open_browser_context",
        side_effect=RuntimeError("Mock browser unavailable"),
    )
    def test_mdpi_pdf_fallback_uses_article_pdf_candidate(self, _browser) -> None:
        client = MdpiClient(transport=None, env={})
        with tempfile.TemporaryDirectory() as tmpdir:
            runtime = self._runtime_config(tmpdir, "mdpi", MDPI_STRUCTURE_DOI)
            mocked_pdf = mock.Mock(
                return_value=mock.Mock(
                    source_url=MDPI_PDF_URL,
                    final_url=MDPI_PDF_URL,
                    pdf_bytes=fulltext_pdf_bytes(),
                    markdown_text=f"# {MDPI_TITLE}\n\n## Results\n\n"
                    + ("Body text " * 120),
                    suggested_filename="mdpi.pdf",
                )
            )
            install_browser_workflow_deps(
                client,
                load_runtime_config=mock.Mock(return_value=runtime),
                ensure_runtime_ready=mock.Mock(),
                fetch_html_with_browser=mock.Mock(
                    side_effect=browser_types.BrowserRuntimeFailure(
                        "insufficient_body",
                        "MDPI HTML did not expose enough body.",
                    )
                ),
                fetch_pdf_with_browser=mocked_pdf,
            )
            raw_payload = client.fetch_raw_fulltext(
                MDPI_STRUCTURE_DOI, self._metadata()
            )
            article = client.to_article_model(self._metadata(), raw_payload)

        self.assertIn(MDPI_PDF_URL, list(mocked_pdf.call_args.args[0]))
        self.assertEqual(raw_payload.content.route_kind, "pdf_fallback")
        self.assertEqual(article.source, "mdpi_pdf")

    def test_mdpi_candidates_derive_article_url_from_known_doi(self) -> None:
        client = MdpiClient(transport=None, env={})
        metadata = {
            "doi": "10.3390/rs18101673",
            "landing_page_url": "https://doi.org/10.3390/rs18101673",
        }

        self.assertEqual(
            client.html_candidates("10.3390/rs18101673", metadata),
            [
                "https://www.mdpi.com/2072-4292/18/10/1673",
                "https://doi.org/10.3390/rs18101673",
            ],
        )
        self.assertIn(
            "https://www.mdpi.com/2072-4292/18/10/1673/pdf",
            client.pdf_candidates("10.3390/rs18101673", metadata),
        )

    def test_mdpi_paragraph_inline_wrappers_do_not_fragment_variable_explanations(
        self,
    ) -> None:
        markdown, _ = _mdpi_markdown.extract_markdown(
            _inline_wrapper_regression_html(),
            "https://www.mdpi.com/1996-1073/16/18/6655",
            metadata={
                "doi": MDPI_PDF_FALLBACK_DOI,
                "title": "LESS Spark Ignition Engine: An Innovative Alternative to the Crankshaft Mechanism",
            },
        )

        for fragment in (
            "where *L* is the distance between the piston and the cylinder head",
            "where *u*′ is the instantaneous velocity fluctuation",
            "**C** is a modelling constant",
            "Sc is the Schmidt number",
            "ω<sub>eng</sub> is the engine speed in rad.s<sup>−1</sup>.",
        ):
            self.assertIn(fragment, markdown)
        for pattern in (
            r"(?m)^L$",
            r"(?m)^C$",
            r"(?m)^Sc$",
            r"(?m)^g$",
            r"(?m)^<sup>−1</sup>\.$",
        ):
            self.assertNotRegex(markdown, pattern)
        self.assertIn("$$", markdown)
        self.assertRegex(markdown, r"(?m)^\(1\)$")

    def test_mdpi_article_marks_inline_figure_assets_without_duplicate_tail_block(
        self,
    ) -> None:
        figure_url = "https://www.mdpi.com/images/figure-4.png"
        local_path = "/tmp/paper-fetch-mdpi/body_assets/figure-4.png"
        html = f"""<article><div id="article-contents"><section class="html-body">
            <h2>Results</h2><p>{"Body text " * 120}</p>
            <div class="html-fig-wrap" id="f4">
              <img src="{figure_url}">
              <div class="html-fig_description">Figure 4. Effect of [AO10] concentration.</div>
            </div>
        </section></div></article>"""
        client = MdpiClient(transport=None, env={})
        raw = browser_payload(client, html, MDPI_LANDING_URL, self._metadata())
        [figure] = raw.content.extracted_assets
        article = client.to_article_model(
            self._metadata(), raw, downloaded_assets=[{**figure, "path": local_path}]
        )
        markdown = article.to_ai_markdown(asset_profile="body", max_tokens="full_text")

        self.assertEqual(article.assets[0].render_state, "inline")
        self.assertEqual(markdown.count(local_path), 1)
        self.assertIn(f"![Figure 4]({local_path})", markdown)
        self.assertNotIn("![Figure 4. Effect", markdown)
        self.assertNotIn("\n## Figures\n", markdown)

    def test_mdpi_download_related_assets_uses_browser_image_fetcher_after_http_403(
        self,
    ) -> None:
        """asset-download-contract: provider=mdpi"""

        figure_url = "https://www.mdpi.com/images/f1.png"
        html = f"""
<html><body><article><div id="article-contents">
  <section class="html-body"><p>{"Body text " * 120}</p>
    <div class="html-fig-wrap" id="f1">
      <img src="{figure_url}" />
      <div class="html-fig_description">Figure 1. Caption.</div>
    </div>
  </section>
</div></article></body></html>
"""
        transport = AssetTransport(
            {
                ("GET", figure_url): RequestFailure(
                    403,
                    "HTTP 403 for MDPI image",
                    body=b"<html>Forbidden</html>",
                    headers={"content-type": "text/html"},
                    url=figure_url,
                )
            }
        )
        client = MdpiClient(transport=transport, env={})
        shared_fetcher = mock.Mock(
            return_value={
                "status_code": 200,
                "headers": {"content-type": "image/png"},
                "body": png_header(640, 480),
                "url": figure_url,
            }
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            runtime = self._runtime_config(tmpdir, "mdpi", MDPI_STRUCTURE_DOI)
            raw_payload = browser_payload(
                client, html, MDPI_LANDING_URL, self._metadata()
            )
            mocked_builder = mock.Mock(return_value=shared_fetcher)
            install_browser_workflow_deps(
                client,
                load_runtime_config=mock.Mock(return_value=runtime),
                ensure_runtime_ready=mock.Mock(),
                image_fetcher_factory=mocked_builder,
            )

            result = client.download_related_assets(
                MDPI_STRUCTURE_DOI,
                self._metadata(),
                raw_payload,
                tmpdir,
                asset_profile="body",
            )
            saved_bytes = Path(result["assets"][0]["path"]).read_bytes()

        mocked_builder.assert_called_once()
        shared_fetcher.assert_called_once()
        self.assertEqual(shared_fetcher.call_args.args[0], figure_url)
        self.assertEqual(
            [call["url"] for call in transport.calls],
            [figure_url],
        )
        self.assertEqual(len(result["assets"]), 1)
        self.assertEqual(result["assets"][0]["download_tier"], "preview")
        self.assertEqual(
            result["assets"][0]["downloaded_bytes"], len(png_header(640, 480))
        )
        self.assertEqual(result["asset_failures"], [])
        self.assertEqual(saved_bytes, png_header(640, 480))

    def test_mdpi_all_asset_failures_are_reported_by_artifacts(self) -> None:
        client = MdpiClient(transport=None, env={})
        failure = {
            "kind": "figure",
            "heading": "Figure 1",
            "source_url": "https://www.mdpi.com/images/f1.png",
            "reason": "cloudflare_challenge",
        }
        raw_payload = _typed_raw_payload(
            provider="mdpi",
            source_url=MDPI_LANDING_URL,
            content_type="text/html",
            body=b"<html></html>",
            route="html",
            markdown_text=f"# {MDPI_TITLE}\n\n## Results\n\n" + ("Body text " * 120),
        )
        article = client.to_article_model(
            self._metadata(),
            raw_payload,
            asset_failures=[failure],
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            warnings = list(article.quality.warnings)
            ArtifactStore.from_download_dir(Path(tmpdir)).apply_provider_artifacts(
                provider_name="mdpi",
                artifacts=client.describe_artifacts(
                    raw_payload,
                    asset_failures=[failure],
                ),
                asset_profile="body",
                warnings=warnings,
                events=[],
            )

        asset_warnings = [
            warning for warning in warnings if "related assets" in warning
        ]
        self.assertEqual(
            asset_warnings,
            ["MDPI related assets could not be downloaded (1 failed)."],
        )


def test_mdpi_nested_reading_column_keeps_article_text_and_removes_companion_controls():
    from paper_fetch.models.codec import article_from_payload

    prose = (
        "The reported measurements compare institutional access and article metrics. "
        * 35
    )
    fig = """<div class="html-fig-wrap" id="{key}"><div class="html-figpopup" href="#{dialog}">
    <button class="html-media-button"><img data-original="/shared.png"/></button></div>
    <div class="html-fig_description"><b>Figure 1.</b> Shared caption.</div></div>"""
    html = f"""<article><div id="article-contents">
    <section class="html-abstract" lang="en"><h2>Abstract</h2><p>Public findings.</p></section>
    <section class="html-abstract" lang="fr"><h2>Résumé</h2><p>Résultats publics.</p></section>
    <p>Unheaded before the body.</p><section id="primary"><h2>Article Metrics</h2>
    <div class="not-article-metrics"><p>{prose}</p><p>Download PDF</p></div>
    <nav class="article-menu">Browse Figures in the toolbar</nav>
    <div><section><h3>Permissions</h3><p>Share and Cite</p></section></div>
    <section class="html-notes"><h3>Data Availability Statement</h3><p>Open archive.</p></section>
    <blockquote>Download PDF</blockquote>
    {fig.format(key="object-a", dialog="dialog-a")}{fig.format(key="object-b", dialog="dialog-b")}
    <p>Parent continuation.</p></section>
    <section id="html-references_list"><h2>References</h2><ol>
    <li data-content="1.">A paper about [Google Scholar] and <a href="/corpus">the corpus</a>. [<a class="google-scholar" href="/search">Google Scholar</a>]</li></ol>
    <p>Independent bibliography note.</p></section>
    <section type="display-objects">{fig.format(key="media_object-a", dialog="dialog-a")}</section>
    </div></article>"""
    client = MdpiClient(transport=None, env={})
    article = client.to_article_model(
        {"doi": MDPI_STRUCTURE_DOI, "title": "Source identity"},
        _typed_raw_payload(
            provider="mdpi",
            source_url=MDPI_LANDING_URL,
            content_type="text/html",
            body=html.encode(),
            route="html",
        ),
    )
    restored = article_from_payload(article.to_dict())
    assert [
        (s.heading, s.language) for s in restored.sections if s.kind == "abstract"
    ] == [
        ("Abstract", "en"),
        ("Résumé", "fr"),
    ]
    body = restored.sections
    assert (
        next(s for s in body if s.heading == "Data Availability Statement").kind
        == "data_availability"
    )
    assert next(s for s in body if "Parent continuation." in s.text).kind == "body"
    assert (
        next(s for s in body if "Independent bibliography note." in s.text).kind
        == "back_matter"
    )
    final = restored.to_ai_markdown(
        include_refs="all", max_tokens="full_text", asset_profile="all"
    )
    sequence = [
        "Unheaded before the body.",
        "## Article Metrics",
        "Download PDF",
        "### Permissions",
        "Share and Cite",
        "Open archive.",
        "> Download PDF",
        "Shared caption.",
        "Parent continuation.",
        "Independent bibliography note.",
    ]
    assert [final.index(text) for text in sequence] == sorted(
        final.index(text) for text in sequence
    )
    assert final.count("Shared caption.") == 2
    assert final.count("Google Scholar") == 1
    assert "Browse Figures in the toolbar" not in final
    assert "[the corpus](https://www.mdpi.com/corpus)" in final
    assets = article.object_registry.asset_rows()
    assert [(a["anchor_key"], a["url"]) for a in assets] == [
        ("#object-a", "https://www.mdpi.com/shared.png"),
        ("#object-b", "https://www.mdpi.com/shared.png"),
    ]


def test_legacy_abstract_separator_and_confirmed_masthead_date_have_strict_boundaries():
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.runtime import RuntimeContext
    from tests.support.verification.source_audit import audit_source

    def replay(separator, date):
        html = f"""<html><head><meta name="citation_title" content="Meanings">
        <meta name="dc.date" content="2021-07-29"></head><body><main>
        <div id="article-layout"><div>
          <div><ul><li><div class="m-tag">Article</div></li></ul><p>{date}</p></div>
          <h1 itemprop="headline">Meanings</h1>
        </div><article><div id="article-contents">
        <section id="html-abstract" class="html-abstract">
          <h2 id="html-abstract-title">Abstract</h2>{separator}
          <div class="html-p">A control.</div>
        </section>
        <section class="html-body"><h2>Methods</h2>
          <div class="html-p">{"Body text for results. " * 220}</div>
        </section></div></article></div></main></body></html>"""
        client = MdpiClient(None, {})
        meta = {
            "doi": MDPI_STRUCTURE_DOI,
            "title": "Meanings",
            "landing_page_url": MDPI_LANDING_URL,
        }
        raw = _typed_raw_payload(
            provider="mdpi",
            source_url=MDPI_LANDING_URL,
            content_type="text/html",
            body=html.encode(),
            route="html",
        )
        with RuntimeContext(env={}, asset_profile="none") as context:
            raw = client.ensure_html_markdown(raw, meta, context=context)
            model = client.to_article_model(meta, raw, context=context)
            article = article_from_payload(model.to_dict())
            issues = audit_source(raw.content, article)["checks"]["issues"]
            return article, {item["code"] for item in issues}

    ordinary, issues = replay("<b>:</b>", "29 July 2021")
    assert not issues and ordinary.metadata.abstract == "A control."
    assert ordinary.metadata.publication_dates == [
        {"kind": "unspecified", "value": "2021-07-29", "source": "dc.date"}
    ]
    linked, issues = replay('<b><a href="/meaning">:</a></b>', "29 July 2021")
    assert not issues
    assert (
        linked.metadata.abstract
        == "**[:](https://www.mdpi.com/meaning)**\n\nA control."
    )
    assert linked.metadata.abstract in linked.to_ai_markdown(max_tokens="full_text")
    _, issues = replay("<b>:</b>", "29 July 2021. Additional result.")
    assert {"source_unclaimed", "block_missing"} <= issues


def test_mdpi_empty_body_preserves_public_sections_after_failed_assessment():
    import pytest

    html = (
        '<div id="article-contents"><section class="html-abstract" lang="de"><h2>Zusammenfassung</h2><p>Öffentlicher Text.</p></section><section id="app1-notes"><h2>Appendix</h2><p>'
        + "Appendix observations. " * 170
        + "</p></section></div>"
    )
    with pytest.raises(HtmlExtractionFailure) as error:
        _mdpi_markdown.extract_markdown(html, MDPI_LANDING_URL)
    _, payload = error.value.partial_extraction
    assert payload["abstract_sections"][0].language == "de"
    assert payload["body_sections"][0].kind == "back_matter"
    assert not payload["availability_diagnostics"]["accepted"]


def test_mdpi_table_owner_paragraphs_do_not_supply_fulltext_evidence():
    import pytest

    description = "The table reports measurements from this observation. " * 100
    html = (
        '<div id="article-contents"><section><h2>Observations</h2>'
        '<div class="html-table-wrap"><p>' + description + "</p>"
        "<table><tr><th>Reading</th></tr><tr><td>42</td></tr></table>"
        "</div></section></div>"
    )
    with pytest.raises(HtmlExtractionFailure) as error:
        _mdpi_markdown.extract_markdown(html, MDPI_LANDING_URL)
    markdown, payload = error.value.partial_extraction
    assert description.strip() in markdown
    assert not payload["availability_diagnostics"]["accepted"]


def test_mdpi_glossary_preserves_term_pairs_and_recognizes_actual_data_tables():
    from dataclasses import replace

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import ListBlock, Paragraph
    from tests.support.verification.source_audit import audit_source

    prose = "These measurements were compared across several locations and years. " * 12
    metadata = {"doi": MDPI_STRUCTURE_DOI, "title": "Measurements"}
    client = MdpiClient(transport=None, env={})
    for headings in ("", "<thead><tr><th>Term</th><th>Meaning</th></tr></thead>"):
        html = f"""<article><div id="article-contents">
        <section><h2>Measurements</h2><p>{prose}</p></section>
        <section id="html-glossary"><h2>Abbreviations</h2>
        <table class="html-array_table">{headings}<tbody>
        <tr><td>AC</td><td>Air conditioning</td></tr>
        <tr><td>BP</td><td>Barometric pressure</td></tr>
        </tbody></table></section></div></article>"""
        raw = browser_payload(client, html, MDPI_LANDING_URL, metadata)
        model = article_from_payload(client.to_article_model(metadata, raw).to_dict())
        assert not audit_source(raw.content, model)["checks"]["issues"]
        [section] = [s for s in model.sections if s.heading == "Abbreviations"]
        markdown = model.to_ai_markdown(max_tokens="full_text")
        tables = [
            o for o in model.object_registry.objects.values() if o.kind == "table"
        ]
        if headings:
            [obj] = tables
            assert [group.role for group in obj.parts[0].groups] == ["thead", "tbody"]
            assert markdown.index("Term") < markdown.index("Air conditioning")
            continue
        assert not tables
        [listing] = section.segments
        assert isinstance(listing, ListBlock)
        assert len(listing.items) == 2
        for i, row in enumerate(listing.items, 1):
            assert len(row) == 2
            for j, field in enumerate(row, 1):
                assert isinstance(field, Paragraph)
                assert field.source.node_path.endswith(f"/tr[{i}]/td[{j}]")
        assert "- AC\n\n  Air conditioning\n- BP\n\n  Barometric pressure" in markdown
        first, second = listing.items
        section.segments = (
            replace(listing, items=((first[0], second[1]), (second[0], first[1]))),
        )
        faults = audit_source(raw.content, model)["checks"]["issues"]
        assert {f["target"] for f in faults} >= {"row[0].cell[1]", "row[1].cell[1]"}


pytestmark = pytest.mark.usefixtures("service_side_policies")

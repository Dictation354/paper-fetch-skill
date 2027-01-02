"""Minimal LaTeXML node and title boundaries; not publisher content evidence."""

import base64
from xml.etree import ElementTree as ET

from bs4 import BeautifulSoup

from paper_fetch.models.segments import (
    CodeBlock,
    ColoredText,
    MathInline,
    Text,
    walk_content,
)
from paper_fetch.providers._arxiv_authors import _clean_official_html_latexml_noise
from paper_fetch.providers._arxiv_graphics import (
    INLINE_SVG_PREFIX,
    prepare_arxiv_graphics,
)
from paper_fetch.providers._arxiv_html import _extract_arxiv_html_markdown
from paper_fetch.providers._arxiv_metadata import _extract_arxiv_html_frontmatter


def test_graphic_nodes_keep_identity_and_source_relative_repeated_positions():
    soup = BeautifulSoup(
        """<article><section><figure id="F1"><object id="F1.g1" data="v/images/a.svg" type="image/svg+xml"></object><img src="v/images/b.png"></figure><figure id="F2"><img src="v/images/b.png"></figure><object id="F3" data="document.html"></object></section></article>""",
        "lxml",
    )
    prepare_arxiv_graphics(soup.article, "https://arxiv.org/html/v")
    assert soup.find(id="F1.g1")["src"] == "https://arxiv.org/html/v/images/a.svg"
    assert len(soup.select('img[src="https://arxiv.org/html/v/images/b.png"]')) == 2
    assert soup.find(id="F3").name == "object"


def test_inline_svg_preserves_vector_foreignobject_mathml_and_excludes_inline_glyphs():
    soup = BeautifulSoup(
        """<article><section><svg class="ltx_picture" id="glyph"></svg><figure><svg class="ltx_picture" id="F1.pic1" viewBox="0 0 30 20"><path d="M 1 2 L 3 4"/><foreignObject><span><math><mi>x</mi></math></span></foreignObject></svg></figure></section></article>""",
        "lxml",
    )
    prepare_arxiv_graphics(soup.article, "https://arxiv.org/html/v")
    assert soup.find(id="glyph").name == "svg"
    image = soup.find(id="F1.pic1")
    root = ET.fromstring(base64.b64decode(image["src"][len(INLINE_SVG_PREFIX) :]))
    assert root.attrib["viewBox"] == "0 0 30 20"
    assert root.find("{http://www.w3.org/2000/svg}path").attrib["d"] == "M 1 2 L 3 4"
    assert root.find(".//{http://www.w3.org/1999/xhtml}span") is not None
    assert root.find(".//{http://www.w3.org/1998/Math/MathML}mi").text == "x"


def test_title_excludes_pubnotes_and_only_empty_frontmatter_table_is_removed():
    soup = BeautifulSoup(
        """<article class="ltx_document"><h1 class="ltx_title_document">Actual title<span class="ltx_pubnotes">Thanks to A</span></h1><table id="empty" class="ltx_tabular"><tr><td><span class="ltx_rule"></span></td></tr></table><table id="meaningful" class="ltx_tabular"><tr><td>Information</td></tr></table><section><table id="body" class="ltx_tabular"><tr><td></td></tr></table></section></article>""",
        "lxml",
    )
    front = _extract_arxiv_html_frontmatter(
        soup, soup.article, "https://arxiv.org/html/v", metadata={}
    )
    assert front["title"] == "Actual title"
    _clean_official_html_latexml_noise(soup.article)
    prepare_arxiv_graphics(soup.article, "https://arxiv.org/html/v")
    assert soup.find(id="empty") is None
    assert soup.find(id="meaningful") is not None
    assert soup.find(id="body") is not None


def test_table_cell_retains_annotated_image_and_neighbor_text():
    extracted = _extract_arxiv_html_markdown(
        '<article class="ltx_document"><section><table class="ltx_tabular"><tr><td>Panel A<img src="a.svg">after</td></tr></table></section></article>',
        "https://arxiv.org/page",
        metadata={},
    )
    rendered = extracted.markdown_text
    assert "https://arxiv.org/a.svg" in rendered
    assert rendered.index("Panel A") < rendered.index("a.svg") < rendered.index("after")
    table, image = extracted.sources.registry.objects.values()
    assert (image.parent_object_id, image.parent_role) == (
        table.object_id,
        "table_cell",
    )


def _section(fragment):
    return _extract_arxiv_html_markdown(
        f'<article class="ltx_document"><section>{fragment}</section></article>',
        "https://arxiv.org/html/2401.00001v1",
        metadata={},
    )


def test_only_serialized_svg_and_missing_panel_source_can_declare_their_kind():
    article = _section(
        """<figure class="ltx_figure" id="S1.F1">
        <img id="S1.F1.g1" src="real.png" data-paper-fetch-source-kind="arxiv_inline_svg"
        data-paper-fetch-dom-id="wrong" data-paper-fetch-image-id="wrong"
        data-paper-fetch-asset-order="9" data-paper-fetch-embedded-svg="true"
        data-paper-fetch-full-size-url="wrong.svg">
        <img id="S1.F1.g2" data-paper-fetch-source-kind="arxiv_html_object">
        <svg id="S1.F1.pic1" class="ltx_picture"><path d="M0 1"/></svg>
        <figcaption><span class="ltx_tag_figure">Figure 1:</span> Three paths</figcaption>
        </figure>"""
    )
    first, second, third = article.extracted_assets
    assert [r["asset_order"] for r in article.extracted_assets] == ["0", "1", "2"]
    assert [r["image_id"] for r in article.extracted_assets] == [
        "S1.F1.g1",
        "S1.F1.g2",
        "S1.F1.pic1",
    ]
    assert all(r["dom_id"] == "S1.F1" for r in article.extracted_assets)
    assert first["url"] == "https://arxiv.org/html/real.png"
    assert not first.get("source_kind") and not first.get("full_size_url")
    assert second["source_kind"] == "arxiv_source" and not second.get("url")
    assert third["source_kind"] == "arxiv_inline_svg"
    assert third["url"].startswith(INLINE_SVG_PREFIX)
    root = ET.fromstring(base64.b64decode(third["url"][len(INLINE_SVG_PREFIX) :]))
    assert root.get("id") == "S1.F1.pic1"
    assert "data-paper-fetch-" not in ET.tostring(root, encoding="unicode")


def test_equation_cell_keeps_literal_prefix_number_and_neighbor_figure():
    result = _section(
        """<figure class="ltx_figure" id="S1.F1">
        <table class="ltx_eqn_table"><tbody><tr>
        <td class="ltx_td ltx_eqn_cell"><span class="ltx_text ltx_markedasmath">Given <math class="ltx_Math" alttext="x"><mi>x</mi></math></span></td>
        <td class="ltx_td ltx_eqn_cell"><math class="ltx_Math" alttext="y"><mi>y</mi></math></td>
        <td class="ltx_eqn_eqno"><span class="ltx_tag">(4)</span></td>
        </tr></tbody></table>
        <object id="S1.F1.g1" data="map.svg" type="image/svg+xml"></object>
        <figcaption><span class="ltx_tag_figure">Figure 1:</span> Result</figcaption>
        </figure>"""
    )
    equation, image, caption = result.body_sections[0].segments
    prefix, left, right, label = equation.content
    assert equation.source.role == "equation"
    assert isinstance(prefix, Text) and prefix.value == "Given "
    assert prefix.source.role == "equation_prefix"
    assert prefix.source.node_path.endswith("/td[1]/span[1]")
    assert all(isinstance(x, MathInline) and x.display for x in (left, right))
    assert (left.latex, right.latex) == ("x", "y")
    assert (label.source.role, label.value) == ("formula_label", "(4)")
    (obj,) = result.sources.registry.objects.values()
    assert obj.kind == "figure" and obj.label == "Figure 1"
    assert image.object_id == obj.object_id == caption.object_id
    markdown = result.markdown_text
    assert markdown.index(r"\text{Given }x & y") < markdown.index(r"\tag{4}")
    assert (
        markdown.index(r"\tag{4}")
        < markdown.index("map.svg")
        < markdown.index("Result")
    )


def test_math_only_data_grid_and_equation_prose_remain_distinct():
    result = _section(
        """<table class="ltx_tabular" data-paper-fetch-layout="equation">
        <tr><td><math class="ltx_Math" alttext="x"><mi>x</mi></math></td>
        <td><math class="ltx_Math" alttext="y"><mi>y</mi></math></td></tr></table>
        <table class="ltx_eqn_table"><tr>
        <td class="ltx_td ltx_eqn_cell">Prose <math class="ltx_Math" alttext="z"><mi>z</mi></math> follows.</td>
        </tr></table>"""
    )
    (table,) = result.sources.registry.objects.values()
    assert table.kind == "table" and len(table.parts[0].grid[0]) == 2
    markdown = result.markdown_text
    assert "$x$" in markdown and "$y$" in markdown
    assert "Prose $z$ follows." in markdown and r"\begin{aligned}" not in markdown


def test_one_explicit_subfigure_is_bound_only_inside_its_numbered_owner():
    result = _section(
        """<figure class="ltx_figure" id="A1.F1.sf1"><img src="one.png">
        <figcaption><span class="ltx_tag_figure">(a)</span> Separate</figcaption></figure>
        <figure class="ltx_figure" id="A1.F1">
        <figure class="ltx_figure" id="A1.F1.sf2"><img src="two.png">
        <figcaption><span class="ltx_tag_figure">(b)</span> Nested</figcaption></figure>
        <figcaption><span class="ltx_tag_figure">Figure 1:</span> Owner</figcaption></figure>"""
    )
    separate, parent, nested = result.sources.registry.objects.values()
    assert not separate.parent_object_id and not parent.parent_object_id
    assert nested.parent_object_id == parent.object_id
    assert nested.parent_role == "panel" and parent.label == "Figure 1"
    markdown = result.markdown_text
    assert (
        markdown.index("Separate") < markdown.index("Nested") < markdown.index("Owner")
    )


def test_numbered_program_prefers_verified_source_and_retains_mismatched_text():
    code = "if x:\n  print('yes')"
    encoded = base64.b64encode(code.encode()).decode()
    source = f"""<figure class="ltx_figure" id="S1.F2">
        <div class="ltx_listing ltx_lstlisting ltx_lst_language_python">
        <div class="ltx_listing_data"><a download href="data:text/plain;base64,{encoded}">⬇</a></div>
        <div class="ltx_listingline">if x:</div>
        <div class="ltx_listingline"> print(’yes’)</div></div>
        <figcaption><span class="ltx_tag_figure">Figure 2:</span> Example</figcaption>
        </figure>"""
    result = _section(source)
    program, caption = result.body_sections[0].segments
    assert isinstance(program, CodeBlock) and program.language == "python"
    assert program.text == code and program.source.node_path.endswith("/div[1]")
    assert result.markdown_text.count(code) == 1 and "⬇" not in result.markdown_text
    (figure,) = result.sources.registry.objects.values()
    assert caption.object_id == figure.object_id and figure.label == "Figure 2"
    mismatch = _section(source.replace("’yes’", "’no’"))
    assert "’no’" in mismatch.markdown_text and "yes" not in mismatch.markdown_text
    assert "Example" in mismatch.markdown_text
    (other,) = mismatch.sources.registry.objects.values()
    assert other.label == figure.label


def test_constructed_listing_checks_backticks_lines_and_original_internal_spaces():
    from dataclasses import replace

    from tests.support.verification.fidelity import Checks
    from tests.support.verification.inline_fidelity import xml_targets
    from tests.support.verification.object_fields import check_object_fields
    from tests.support.verification.source_coverage import source_elements

    code = "if active:\n    print('`a  b')"
    token = base64.b64encode(code.encode()).decode()
    source = f"""<p>See <a class="ltx_ref" href="#L1">1</a>.</p>
    <figure class="ltx_float ltx_lstlisting" id="L1">
    <figcaption><span class="ltx_tag ltx_tag_float">Listing&nbsp;1: </span> Output</figcaption>
    <div class="ltx_listing ltx_lstlisting ltx_lst_language_Python">
    <div class="ltx_listing_data"><a download href="data:text/plain;base64,{token}">⬇</a></div>
    <div class="ltx_listingline">if active:</div>
    <div class="ltx_listingline"> print(’‘a  b’)</div></div>
    </figure><p>Afterwards.</p>"""
    result = _section(source)
    _, caption, program, _ = result.body_sections[0].segments
    assert isinstance(program, CodeBlock) and program.text == code
    assert program.source.node_path.endswith("/figure[1]/div[1]")
    (obj,) = result.sources.registry.objects.values()
    assert obj.label == "Listing 1" and obj.reference_targets == ("L1",)
    assert caption.object_id == obj.object_id and caption.role == "caption"
    markdown = result.markdown_text
    assert markdown.index("#L1)") < markdown.index("Output") < markdown.index(code)
    assert markdown.index(code) < markdown.index("Afterwards.")
    assert markdown.count("Listing") == markdown.count(code) == 1
    assert "data:text" not in markdown and "⬇" not in markdown
    sources = result.sources
    nodes = dict(source_elements(sources.roots["primary"]))
    (paragraph,) = obj.rich_caption
    marker, *body = paragraph.content
    (number,) = marker.children

    def issues(content):
        checks = Checks()
        changed = replace(obj, rich_caption=(replace(paragraph, content=content),))
        replacement = replace(sources.registry, objects={obj.object_id: changed})
        check_object_fields(
            checks, sources.resources["primary"], nodes, replacement, xml_targets(nodes)
        )
        return {i.code for i in checks.issues}

    assert not issues(paragraph.content)
    wrong = replace(marker, children=(replace(number, value="Listing 2:"),))
    assert "figure_label_mismatch" in issues((wrong, *body))
    assert "inline_semantics_lost" in issues(tuple(body))
    for mismatch in (
        source.replace("‘a  b", "’a  b"),
        source.replace("‘a  b", "‘a b"),
        source.replace("if active:", "if pending:"),
        source.replace('class="ltx_listingline"', 'class="different"', 1),
    ):
        retained = _section(mismatch)
        assert not any(
            isinstance(s, CodeBlock) for s in retained.body_sections[0].segments
        )
        assert "Output" in retained.markdown_text and "print" in retained.markdown_text
        assert (
            "data:text" not in retained.markdown_text
            and token not in retained.markdown_text
        )


def test_constructed_inline_listing_aligns_raw_spaces_and_individually_sourced_color():
    from dataclasses import replace

    from tests.support.verification.latexml import program_control
    from tests.support.verification.source_coverage import source_elements

    raw = "a = !*'<x>'\n\nb  c*!\nend"
    token = base64.b64encode(raw.encode()).decode()
    color = 'class="ltx_text ltx_font_typewriter" style="font-size:80%;--ltx-fg-color:#CA1430;"'
    listing = f"""<div class="ltx_para"><p>Example</p>
    <div class="ltx_listing ltx_lstlisting">
    <div class="ltx_listing_data"><a download href="data:text/plain;base64,{token}">⬇</a></div>
    <div class="ltx_listingline">a = <span {color}>’&lt;x&gt;’</span></div>
    <div class="ltx_listingline"></div>
    <div class="ltx_listingline"><span {color}>b<span class="ltx_lst_space"> </span>c</span></div>
    <div class="ltx_listingline">end</div></div><p>After</p></div>"""
    result = _section(listing)
    before, program, after = result.body_sections[0].segments
    assert before.content[0].value == "Example" and after.content[0].value == "After"
    assert program.text == "a = '<x>'\n\nb  c\nend"
    root = result.sources.roots["primary"]
    nodes = dict(source_elements(root))
    assert [(run.start, run.end, run.color) for run in program.colors] == [
        (4, 9, "#CA1430"),
        (11, 15, "#CA1430"),
    ]
    assert [nodes[run.source.node_path] for run in program.colors] == root.select(
        ".ltx_font_typewriter"
    )
    assert program_control(root.select_one(".ltx_listing"), program) is root.a
    assert (
        program_control(
            root.select_one(".ltx_listing"), replace(program, text=program.text + "x")
        )
        is None
    )
    assert "data:text" not in result.markdown_text and "!*" not in result.markdown_text
    assert result.markdown_text.count('style="color:#CA1430"') == 2
    assert BeautifulSoup(result.markdown_text, "lxml").pre.get_text() == program.text
    for change in (
        listing.replace("ltx_lst_space", "other"),
        listing.replace("b<span", "z<span"),
        listing.replace("a = <span", "a = &lt;<span"),
        listing.replace("--ltx-fg-color", "--other"),
    ):
        kept = _section(change)
        assert not any(isinstance(x, CodeBlock) for x in kept.body_sections[0].segments)
        assert "end" in kept.markdown_text and "After" in kept.markdown_text
        assert token not in kept.markdown_text


def test_constructed_activation_table_keeps_bold_tokens_inside_their_context():
    from markdown_it import MarkdownIt

    native = """<figure class="ltx_table" id="A1.T1"><table class="ltx_tabular">
    <thead><tr><th>Meaning</th><th>Example</th></tr></thead><tbody>
    <tr><td>Time</td><td>The time is 12<span class="ltx_text ltx_font_bold"
        style="--ltx-fg-color:#FF0000;">:</span>30.</td></tr>
    <tr><td>Money</td><td>The cost is <span class="ltx_text ltx_font_bold"
        style="--ltx-fg-color:#FF0000;">$100</span>.</td></tr></tbody></table>
    <figcaption><span class="ltx_tag_table">Table 1:</span>Examples</figcaption></figure>"""
    result = _section(native)
    rendered = MarkdownIt().enable("table").render(result.markdown_text)
    cells = BeautifulSoup(rendered, "lxml").select("tbody td:last-child")
    assert [c.get_text() for c in cells] == ["The time is 12:30.", "The cost is $100."]
    assert [c.strong.get_text() for c in cells] == [":", "$100"]
    assert "color:" not in rendered


def test_keyed_table_preserves_nested_colors_spaces_and_single_column_lines():
    markup = """<figure class="ltx_table" id="S1.T1">
    <table class="ltx_tabular"><tr><td>Sample</td><td>
    <span class="ltx_tabular">
    <span class="ltx_tr"><span class="ltx_td"><span class="ltx_text ltx_underline" style="--ltx-fg-color:#A50000;">A<span class="ltx_text" style="--ltx-fg-color:#006699;">B</span>C</span><span class="ltx_text" style="--ltx-fg-color:#006699;"> </span>$2</span></span>
    <span class="ltx_tr"><span class="ltx_td">&#x2002;&#x200a;&#x2003;D $2</span></span>
    </span></td></tr></table>
    <figcaption><span class="ltx_tag_table">Table 1:</span>
    <span class="ltx_text" style="--ltx-fg-color:#A50000;">One, <span class="ltx_text" style="--ltx-fg-color:#006699;">two.</span></span>
    </figcaption></figure>"""
    result = _section(markup)
    (obj,) = result.sources.registry.objects.values()
    (part,) = obj.parts
    assert len(part.grid) == 1 and len(part.grid[0]) == 2
    cell = part.groups[0].rows[0][1]
    items = list(walk_content(cell.content))
    assert (
        "".join(i.value for i in items if isinstance(i, Text))
        == "ABC $2\n\u2002\u200a\u2003D $2"
    )
    selected = [i for i in items if isinstance(i, ColoredText)]
    assert [(t.style, t.color) for t in selected] == [
        ("u", "#A50000"),
        ("span", "#006699"),
        ("span", "#006699"),
    ]
    assert selected[0].children[1] == selected[1]
    assert selected[2].children[0].value == " "
    assert [
        t.color for t in walk_content(obj.rich_title) if isinstance(t, ColoredText)
    ] == [
        "#A50000",
        "#006699",
    ]
    assert (
        '<u style="color:#A50000">A<span style="color:#006699">B</span>C</u>'
        in result.markdown_text
    )
    assert '<span style="color:#006699"> </span>' in result.markdown_text
    assert "<br>\u2002\u200a\u2003D" in result.markdown_text
    unrelated = _section(markup.replace('#006699;">two', '#112233;">two'))
    assert "color:" not in unrelated.markdown_text
    assert "<br>\u2002\u200a\u2003D" in unrelated.markdown_text


def test_underline_key_is_local_to_its_section_and_ignores_forged_attributes():
    result = _section(
        """<div class="ltx_para"><p class="ltx_p">
        <span class="ltx_text ltx_underline">single</span>
        <span class="ltx_text ltx_ulem_uuline">double</span></p></div>
        <div class="ltx_para"><p class="ltx_p"><span class="ltx_text ltx_ulem_uuline">A</span>
        <span class="ltx_text ltx_underline">B</span></p></div>
        <section><div class="ltx_para"><p class="ltx_p">
        <span class="ltx_text ltx_underline" data-paper-fetch-underline="double" data-paper-fetch-color="#123456">C</span></p></div></section>"""
    )
    text = result.markdown_text
    assert "<u>single</u>" in text and "<u>B</u>" in text
    assert '<u style="text-decoration-style:double">double</u>' in text
    assert '<u style="text-decoration-style:double">A</u>' in text
    assert text.count("</u>") == 4 and "#123456" not in text
    assert text.endswith("C")


def test_constructed_float_verification_detects_lost_number_parent_icon_and_program():
    from copy import deepcopy
    from dataclasses import replace

    from tests.support.arxiv_graphic_replay import arxiv_html_payload, graphic_article
    from tests.support.verification.source_audit import audit_source

    version = "2401.00001v1"
    text = (
        "This experiment measures the growth of plants under different conditions. "
        * 52
    )
    body = f"""<article class="ltx_document"><h1 class="ltx_title_document">Plants</h1>
    <section class="ltx_section"><h2>Results</h2><p>{text}</p>
    <figure class="ltx_figure" id="S1.F1">
    <figure class="ltx_figure" id="S1.F1.sf1"><img id="S1.F1.g1" src="a.jpg">
    <figcaption><span class="ltx_tag_figure">(a)</span> Left</figcaption></figure>
    <figcaption><span class="ltx_tag_figure">Figure 1:</span> Example</figcaption></figure>
    <figure class="ltx_figure" id="S1.F2">
    <div class="ltx_listing ltx_lstlisting"><div class="ltx_listing_data"><a download
    href="data:text/plain;base64,eCA9IDE=">⬇</a></div><div class="ltx_listingline">x = 1</div></div>
    <figcaption><span class="ltx_tag_figure">Figure 2:</span> Program
    <a href="https://example.org/example"><object class="ltx_graphics ltx_img_square"
    type="image/svg+xml" data="notebook.svg"></object></a></figcaption></figure>
    <ol><li class="ltx_item"><p>Compare results.</p><figure id="S1.fig1" class="ltx_figure">
    <object class="ltx_graphics" type="image/svg+xml" data="results.svg"></object>
    </figure></li></ol></section></article>"""
    client, content, raw = arxiv_html_payload(
        version, "https://arxiv.org/html/" + version, body.encode()
    )
    article, _ = graphic_article(client, content, raw)

    def issues(model):
        return {i["code"] for i in audit_source(content, model)["checks"]["issues"]}

    assert not issues(article)
    for fault in (
        "wrong_label",
        "missing_label",
        "panel_parent",
        "icon_role",
        "program",
    ):
        model = deepcopy(article)
        objects = list(model.object_registry.objects.values())
        if fault == "panel_parent":
            next(o for o in objects if o.parent_role == "panel").parent_object_id = None
        elif fault == "icon_role":
            next(o for o in objects if o.parent_role == "caption").parent_role = "panel"
        elif fault == "program":
            for section in model.sections:
                section.segments = tuple(
                    replace(item, text="x = 2") if isinstance(item, CodeBlock) else item
                    for item in section.segments
                )
            assert "block_boundary_lost" in issues(model)
            continue
        else:
            figure = next(o for o in objects if o.label == "Figure 2")
            figure.label = None if fault == "missing_label" else "Figure 1"
        assert "object_binding_unresolved" in issues(model)


def test_constructed_single_column_in_a_cell_is_distinct_from_a_nested_data_table():
    def table(contents, target=""):
        return _section(
            f"""<figure class="ltx_table" id="S1.T1"><table class="ltx_tabular">
            <tbody><tr><td>Outer</td><td><table class="ltx_tabular">{contents}</table></td></tr></tbody></table>
            <figcaption><span class="ltx_tag_table">Table 1:</span> Results</figcaption></figure>{target}"""
        )

    lines = """<tbody><tr class="ltx_tr"><td class="ltx_td">Schedule</td></tr>
    <tr class="ltx_tr"><td class="ltx_td"><a href="#S1.F1">Figure 1</a></td></tr></tbody>"""
    layout = table(lines)
    (obj,) = layout.sources.registry.objects.values()
    assert len(obj.parts[0].grid) == 1 and len(obj.parts[0].grid[0]) == 2
    assert 'Schedule<br><a href="#S1.F1">Figure 1</a>' in layout.markdown_text
    labelled = table(
        lines, '<figure class="ltx_figure" id="S1.F1"><img src="data.svg"></figure>'
    )
    assert (
        'Schedule<br><a href="https://arxiv.org/html/2401.00001v1#S1.F1">Figure 1</a>'
        in labelled.markdown_text
    )
    for variant in (
        "<caption>Original heading</caption>" + lines,
        lines.replace("td", "th"),
        lines.replace("</tr>", '<td class="ltx_td">Value</td></tr>'),
    ):
        data = table(variant)
        outer, inner = data.sources.registry.objects.values()
        assert (
            inner.parent_object_id == outer.object_id
            and inner.parent_role == "table_cell"
        )
        assert len(outer.parts) == len(inner.parts) == 1
        assert data.markdown_text.count("<table>") == 2
        assert "Schedule" in data.markdown_text and "Figure 1</a>" in data.markdown_text
        if variant.startswith("<caption>"):
            assert "Original heading" in data.markdown_text


def test_constructed_mixed_resource_badges_require_the_original_visible_addresses():
    def row(tag, name):
        href = f"https://example.org/{name}"
        return f"""<tr><td><span class="ltx_text">{tag}</span></td>
        <td><a class="ltx_ref ltx_url" href="{href}">{href}</a></td></tr>"""

    badges = row(
        '<object class="ltx_graphics ltx_img_square" data="one.svg"></object>', "data"
    )
    badges += row('<img class="ltx_graphics ltx_img_landscape" src="two.jpg">', "code")
    markup = f"""<article class="ltx_document"><div class="ltx_para">
        <table class="ltx_tabular"><tbody>{badges}</tbody></table></div></article>"""

    def extract(s):
        return _extract_arxiv_html_markdown(
            s, "https://arxiv.org/html/2401.00001v1", metadata={}
        )

    result = extract(markup)
    assert not result.sources.registry.objects
    assert result.markdown_text.index("/data") < result.markdown_text.index("/code")
    for data in (
        markup.replace('src="two.jpg"', 'src="two.jpg" alt="Experimental image"'),
        markup.replace(">https://example.org/code</a>", ">Result</a>"),
        markup.replace("<tbody>", "<caption>Resources</caption><tbody>"),
        markup.replace("<div", "<section><div").replace("</div>", "</div></section>"),
    ):
        result = extract(data)
        assert "two.jpg" in result.markdown_text and "<table>" in result.markdown_text


def test_constructed_latexml_table_alias_needs_a_unique_number_and_matching_reference():
    def panel(index):
        return f"""<div class="ltx_flex_cell"><figure class="ltx_figure ltx_figure_panel" id="A1.T2.fig{index}">
         <table class="ltx_tabular"><tbody><tr><td>Value {index}</td></tr></tbody></table>
         <figcaption><span class="ltx_tag_figure">Table {index}:</span> Result {index}</figcaption>
         </figure></div>"""

    native = f"""<p>See <a href="#A1.T2">2</a>.</p><figure class="ltx_table" id="A1.T2">
        <div class="ltx_flex_table">{panel(1)}{panel(2)}</div></figure>"""
    first, second = _section(native).sources.registry.objects.values()
    assert first.reference_targets == ("A1.T2.fig1",)
    assert second.reference_targets == ("A1.T2.fig2", "A1.T2")
    wrong = _section(native.replace(">2</a>", ">1</a>"))
    assert all(
        "A1.T2" not in o.reference_targets
        for o in wrong.sources.registry.objects.values()
    )
    assert "https://arxiv.org/html/2401.00001v1#A1.T2" in wrong.markdown_text


def test_numbered_figure_owns_interleaved_graphics_and_tabular_panels():
    from dataclasses import replace

    from paper_fetch.models.render import render_document
    from paper_fetch.models.render_map import RenderMap
    from paper_fetch.models.schema import ArticleModel, Metadata
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.latexml import _check_graphics
    from tests.support.verification.source_coverage import source_elements

    def grid(name):
        return f"""<div class="ltx_flex_cell"><div class="ltx_figure_panel">
        <table id="{name}" class="ltx_tabular"><tbody>
        <tr><th>Run</th><td>{name}</td></tr></tbody></table></div></div>"""

    picture = """<div class="ltx_flex_cell"><img class="ltx_figure_panel"
        id="S1.F2.g1" src="plot.png"></div>"""
    native = f"""<figure class="ltx_figure" id="S1.F2">
        <div class="ltx_flex_figure">{grid("first")}{picture}{grid("last")}</div>
        <figcaption><span class="ltx_tag_figure">Figure 2:</span> Results</figcaption>
        </figure>"""
    result = _section(native)
    figure, *children = result.sources.registry.objects.values()
    assert (figure.kind, figure.label, figure.reference_targets) == (
        "figure",
        "Figure 2",
        ("S1.F2",),
    )
    assert figure.caption_bound and not figure.parts
    assert [(c.kind, c.reference_targets, len(c.parts)) for c in children] == [
        ("table", ("first",), 1),
        ("figure_panel", ("S1.F2.g1",), 0),
        ("table", ("last",), 1),
    ]
    assert all(c.parent_object_id == figure.object_id for c in children)
    assert [c.parent_role for c in children] == ["table_body", "panel", "table_body"]
    text = result.markdown_text
    assert text.count("plot.png") == text.count("Results") == 1
    assert text.index("first") < text.index("![Figure 2]") < text.index("last")
    assert text.index("last") < text.index("**Figure 2:** Results")

    def issues(article, objects):
        original = article.sources.roots["primary"]
        paths = {id(node): path for path, node in source_elements(original)}
        checks = Checks()
        _check_graphics(
            checks,
            original.article,
            article.sources.resources["primary"],
            paths,
            objects,
            {},
            {},
            article.sources,
        )
        return {issue.code for issue in checks.issues}

    first, plot, last = children
    assert not issues(result, [figure, first, plot, last])
    assert "block_order_changed" in issues(result, [figure, plot, first, last])
    assert "object_binding_unresolved" in issues(
        result, [figure, replace(first, parent_object_id=None), plot, last]
    )
    assert "object_binding_unresolved" in issues(
        result, [figure, first, replace(plot, parent_object_id=None), last]
    )

    # A figure constructed entirely of tabular panels retains its figure number.
    grids = _section(native.replace(picture, ""))
    owner, left, right = grids.sources.registry.objects.values()
    assert owner.kind == "figure" and owner.label == "Figure 2"
    assert left.parent_object_id == right.parent_object_id == owner.object_id
    assert not issues(grids, [owner, left, right])

    article = ArticleModel(
        doi="10.48550/arxiv.2401.00001v1",
        source="arxiv_html",
        metadata=Metadata(title="Panels"),
        sections=grids.body_sections,
        object_registry=grids.sources.registry,
    )
    cursors = RenderMap()
    limited, stopped = render_document(
        article,
        include_refs="all",
        asset_profile="none",
        max_tokens=65,
        cursors=cursors,
    )
    assert stopped and "first" in limited and "last" not in limited
    assert cursors.visibility(left.object_id) == "fully_rendered"
    assert cursors.visibility(right.object_id) == "omitted_by_budget"
    assert cursors.visibility(owner.object_id) == "partially_rendered"

    embedded = _section(
        native.replace("first</td>", 'first<img src="cell.png"></td>').replace(
            "Results", 'Results <svg class="ltx_picture"><path d="M1 2"/></svg>'
        )
    )
    owner, grid1, cell, plot, grid2, glyph = embedded.sources.registry.objects.values()
    assert (cell.parent_role, cell.parent_object_id) == ("table_cell", grid1.object_id)
    assert (glyph.parent_role, glyph.parent_object_id) == ("caption", owner.object_id)
    assert not issues(embedded, [owner, grid1, cell, plot, grid2, glyph])
    assert "object_binding_unresolved" in issues(
        embedded,
        [owner, grid1, cell, plot, grid2, replace(glyph, parent_object_id=None)],
    )

    # LaTeXML also prints table numbers with ltx_tag_figure.
    table = _section(native.replace("Figure 2:", "Table 2:"))
    owner = next(iter(table.sources.registry.objects.values()))
    assert (owner.kind, owner.label, len(owner.parts)) == ("table", "Table 2:", 2)


def test_constructed_untitled_flex_column_does_not_replace_an_explicit_panel_parent():
    def panel(label):
        return f"""<div class="ltx_flex_cell"><figure class="ltx_figure ltx_figure_panel" id="S1.F1.{label}">
         <img src="{label}.png"><figcaption><span class="ltx_tag_figure">({label})</span> {label}</figcaption>
         </figure></div>"""

    markup = f"""<figure class="ltx_figure" id="S1.F1"><div class="ltx_flex_figure">{panel("a")}
    <figure class="ltx_figure ltx_figure_panel" id="group"><div class="ltx_flex_figure">{panel("b")}{panel("c")}</div></figure>
    </div><figcaption><span class="ltx_tag_figure">Figure 1:</span> Whole</figcaption></figure>"""
    owner, *panels = _section(markup).sources.registry.objects.values()
    assert [(p.label, p.parent_object_id) for p in panels] == [
        (label, owner.object_id) for label in ("(a)", "(b)", "(c)")
    ]
    referenced = _section('<p><a href="#group">Group</a></p>' + markup)
    definitions = {
        t: o
        for o in referenced.sources.registry.objects.values()
        for t in o.reference_targets
    }
    assert definitions["S1.F1.b"].parent_object_id == definitions["group"].object_id


def test_constructed_undefined_macro_excludes_formula_text_and_inline_content():
    source = BeautifulSoup(
        r"""<article><span class="ltx_ERROR undefined">\sans</span>
        <math><semantics><mtext class="undefined">\plus</mtext></semantics></math>
        <span class="ltx_ERROR undefined"><a href="code">\method</a></span>
        <span class="ltx_ERROR undefined">\notice with content</span></article>""",
        "lxml",
    )
    _clean_official_html_latexml_noise(source.article)
    assert source.article.mtext.string == r"\plus"
    assert source.article.a.string == r"\method"
    assert source.article.get_text(strip=True) == r"\plus\method\notice with content"


def test_constructed_scaled_grid_and_adjacent_notes_survive_in_order():
    from copy import deepcopy
    from dataclasses import replace

    from paper_fetch.models.segments import ListBlock, ObjectEmbed
    from tests.support.arxiv_graphic_replay import arxiv_html_payload, graphic_article
    from tests.support.verification.source_audit import audit_source

    def note(n):
        return f"""<span class="ltx_note ltx_role_footnote" id="n{n}"><sup class="ltx_note_mark">{n}</sup>
        <span class="ltx_note_outer"><span class="ltx_note_content"><sup class="ltx_note_mark">{n}</sup>
        <span class="ltx_tag_note">{n}</span>Source {n}.</span></span></span>"""

    native = f"""<article class="ltx_document"><div class="ltx_para" id="front">
    <p class="ltx_p">Team<object class="ltx_graphics" type="image/svg+xml" data="core.svg"></object>
    <a class="ltx_ref" href="contributions">Contribution key</a></p></div>
    <h1 class="ltx_title_document">Plants</h1><section class="ltx_section"><h2>Results</h2>
    <p>{"We measured plant growth under different light conditions. " * 54}</p>
    <ul class="ltx_itemize"><li class="ltx_item"><span class="ltx_tag_item">
    <img class="ltx_graphics ltx_img_square" src="scale.png"></span>
    <div class="ltx_para"><p class="ltx_p">Compare{note(1)} the groups{note(2)}.</p></div>
    <figure class="ltx_table" id="S1.T1"><div class="ltx_transformed_outer"><span class="ltx_transformed_inner">
    <p class="ltx_p"><span class="ltx_tabular">
    <span class="ltx_tr"><span class="ltx_td ltx_rowspan ltx_rowspan_2" id="seed">Seed</span>
    <span class="ltx_td ltx_colspan ltx_colspan_2">Treatment{note(3)}</span></span>
    <span class="ltx_tr"><span class="ltx_td">A</span><span class="ltx_td">B</span></span>
    </span></p></span></div><figcaption><span class="ltx_tag_table">Table 1:</span> Heights</figcaption>
    </figure></li></ul><p>Following paragraph.</p></section></article>"""
    key = "2401.00001v1"
    client, content, payload = arxiv_html_payload(
        key, "https://arxiv.org/html/" + key, native.encode()
    )
    article, markdown = graphic_article(client, content, payload)
    assert article.sections[0].kind == "front_matter"
    assert article.sections[0].source_selector == "#front"
    assert markdown.index("core.svg") < markdown.index("Contribution key")
    assert markdown.index("scale.png") < markdown.index("Compare")
    assert (
        markdown.index("Source 3.")
        < markdown.index("Source 1.")
        < markdown.index("Source 2.")
        < markdown.index("Following paragraph.")
    )
    assert all(markdown.count(f"Source {n}.") == 1 for n in (1, 2, 3))
    table = next(
        o for o in article.object_registry.objects.values() if o.kind == "table"
    )
    (part,) = table.parts
    assert part.source.node_path.endswith("/p[1]/span[1]")
    assert len(part.grid) == 2 and len(part.grid[0]) == 3
    seed, treatment = part.groups[0].rows[0]
    assert seed.native_id == "seed" and part.grid[1][0].owner_cell_id == seed.cell_id
    assert part.grid[0][2].owner_cell_id == treatment.cell_id
    assert 'rowspan="2"' in markdown and 'colspan="2"' in markdown
    assert len(table.notes) == 1
    listing = next(
        x for s in article.sections for x in s.segments if isinstance(x, ListBlock)
    )
    uses = [x for x in listing.items[0] if isinstance(x, ObjectEmbed)]
    assert [item.role for item in uses] == ["table_body", "table", "note"]
    assert all(item.object_id == table.object_id for item in uses)

    def issues(model):
        return {i["code"] for i in audit_source(content, model)["checks"]["issues"]}

    assert not issues(article)
    changed = deepcopy(article)
    tbl = changed.object_registry.objects[table.object_id]
    group = part.groups[0]
    altered = (replace(seed, declared_rowspan="1"), treatment)
    tbl.parts = (
        replace(part, groups=(replace(group, rows=(altered, group.rows[1])),)),
    )
    assert "table_column_mapping_unresolved" in issues(changed)
    changed = deepcopy(article)
    changed.object_registry.objects[table.object_id].notes = ()
    assert "block_missing" in issues(changed)


def test_constructed_equation_checks_direction_and_presence_of_diagonal_dots():
    from dataclasses import replace
    from types import SimpleNamespace

    import pytest

    from tests.support.full_read_assertions import assert_equation_rows

    native = r"""<article class="ltx_document"><section>
    <table class="ltx_eqn_table"><tbody><tr><td class="ltx_td ltx_eqn_cell">
    <math class="ltx_Math" alttext="x\ddots"><semantics><mrow><mi>x</mi><mi>⋱</mi></mrow>
    <annotation encoding="application/x-tex">x\ddots</annotation></semantics></math>
    </td></tr></tbody></table></section></article>"""
    result = _extract_arxiv_html_markdown(
        native, "https://arxiv.org/html/2401.00001v1", metadata={}
    )
    source = BeautifulSoup(native, "lxml")
    (section,) = result.body_sections
    (equation,) = section.segments
    (expression,) = equation.content
    assert expression.latex == r"x\ddots"
    article = SimpleNamespace(sections=[section])
    markdown = result.markdown_text
    assert_equation_rows(source, article, markdown)
    for replacement in ("x⋰", "x"):
        changed = replace(expression, latex=replacement)
        section.segments = (replace(equation, content=(changed,)),)
        with pytest.raises(AssertionError):
            assert_equation_rows(
                source, article, markdown.replace(expression.latex, replacement)
            )
    centered = native.replace("⋱", "⋯").replace(r"\ddots", r"\dots")
    source = BeautifulSoup(centered, "lxml")
    section.segments = (
        replace(equation, content=(replace(expression, latex=r"x\dots"),)),
    )
    changed = markdown.replace(r"\ddots", r"\dots")
    assert_equation_rows(source, article, changed)
    source.annotation.string = r"x\ddots"
    with pytest.raises(AssertionError):
        assert_equation_rows(source, article, changed)


def test_constructed_table_value_underlines_are_literal_without_a_legend():
    from paper_fetch.models.segments import Styled

    markup = """<figure class="ltx_table" id="S1.T1">
    <table class="ltx_tabular"><thead><tr>
    <th><span class="ltx_text ltx_font_bold ltx_underline">Treatment</span></th>
    <th><span class="ltx_text ltx_font_bold ltx_font_italic">Timing</span></th>
    <th><span class="ltx_text ltx_font_bold ltx_font_italic">Trial<span class="ltx_text ltx_font_medium">Time</span></span></th>
    </tr></thead><tbody><tr>
    <td><span class="ltx_text ltx_underline">7<math class="ltx_Math" alttext="±"><mo>±</mo></math>2</span></td>
    <td>Part <span class="ltx_text ltx_underline">A</span></td>
    <td><span class="ltx_text" data-paper-fetch-underline="true">B</span></td></tr></tbody>
    </table><figcaption><span class="ltx_tag_table">Table 1:</span> Results</figcaption></figure>"""
    result = _section(markup)
    (obj,) = result.sources.registry.objects.values()
    cells = [c for g in obj.parts[0].groups for row in g.rows for c in row]
    styles = [
        [v.style for v in walk_content(c.content) if isinstance(v, Styled)]
        for c in cells
    ]
    assert styles == [
        ["u", "strong"],
        ["strong", "em"],
        ["em", "strong"],
        ["u"],
        [],
        [],
    ]
    assert result.markdown_text.count("<u>") == 2
    assert "Part A" in result.markdown_text
    assert "<u>" not in _section(markup.replace("ltx_tag_table", "other")).markdown_text


def test_constructed_resource_link_row_without_badge_and_standalone_note():
    def row(name, badge):
        href = f"https://example.org/{name}"
        return f"""<tr><td>{badge}</td>
        <td><span class="ltx_text ltx_font_bold">{name}</span></td>
        <td><a class="ltx_ref ltx_href" href="{href}"><span class="ltx_path">{href}</span></a></td></tr>"""

    badge = '<span class="ltx_text"><object class="ltx_graphics ltx_img_square" data="one.svg"></object></span>'
    native = f"""<article class="ltx_document"><h1 class="ltx_title_document">Farming</h1>
    <div class="ltx_abstract"><h6 class="ltx_title_abstract">Abstract</h6>Plant trial</div>
    <span class="ltx_note ltx_role_footnotetext" id="n1"><sup class="ltx_note_mark">1</sup>
    <span class="ltx_note_outer"><span class="ltx_note_content"><sup class="ltx_note_mark">1</sup><span class="ltx_note_type">footnotetext:</span>Contributors.</span></span></span>
    <div class="ltx_para"><table class="ltx_tabular"><tbody>
    {row("code", badge)}{row("data", "")}</tbody></table></div>
    <section class="ltx_section"><h2>Design</h2><p>Locations.</p></section></article>"""

    def extract(markup):
        return _extract_arxiv_html_markdown(
            markup, "https://arxiv.org/html/2401.00001v1", metadata={}
        )

    result = extract(native)
    assert not result.sources.registry.objects
    assert result.markdown_text.count("<sup>1</sup> Contributors.") == 1
    assert (
        result.markdown_text.index("Contributors.")
        < result.markdown_text.index("/code")
        < result.markdown_text.index("/data")
    )
    assert any(
        s.kind == "back_matter" and not s.parent_id for s in result.body_sections
    )
    for replaced in (
        native.replace("<td></td>", "<td>Result</td>"),
        native.replace("ltx_path", "other"),
        native.replace("<tbody>", "<caption>Measurements</caption><tbody>"),
    ):
        retained = extract(replaced)
        assert (
            "one.svg" in retained.markdown_text and "<table>" in retained.markdown_text
        )


def test_constructed_tabular_byline_keeps_markers_without_guessing_note_owners():
    from copy import deepcopy

    from tests.support.arxiv_graphic_replay import arxiv_html_payload, graphic_article
    from tests.support.verification.source_audit import audit_source

    def note(classes, marker, label, text):
        return f"""<span class="ltx_note {classes}"><sup class="ltx_note_mark">{marker}</sup>
        <span class="ltx_note_outer"><span class="ltx_note_content"><sup class="ltx_note_mark">{marker}</sup>
        <span class="ltx_note_type">{label}:</span>{text}</span></span></span>"""

    mark = note(
        "ltx_role_footnotemark",
        "1",
        "footnotemark",
        '<span class="ltx_tag_note"><span class="ltx_text ltx_font_medium">1</span></span>',
    )
    thanks = note(
        "ltx_role_thanks ltx_note_frontmatter ltx_thanks_contribution",
        "†",
        "thanks",
        "Equal contribution.",
    )
    native = f"""<article class="ltx_document"><h1 class="ltx_title_document">Farming</h1>
    <div class="ltx_authors"><span class="ltx_creator ltx_role_author">
    <span class="ltx_personname"><span class="ltx_inline-block ltx_parbox">
    <span class="ltx_p"><span class="ltx_text ltx_font_bold"><span class="ltx_tabular">
    <span class="ltx_tbody"><span class="ltx_tr"><span class="ltx_td" id="personA">Alex Jones<sup class="ltx_sup">1</sup>{mark}</span>
    <span class="ltx_td" id="personB">Sam Smith<sup class="ltx_sup">2</sup></span></span></span></span></span></span>
    <span class="ltx_p"><sup class="ltx_sup">1</sup>Unit One</span>
    <span class="ltx_p"><sup class="ltx_sup">2</sup>Unit Two</span>
    <span class="ltx_p"><span class="ltx_text ltx_font_typewriter">team@example.org</span></span>
    </span></span>{thanks}</span></div><section class="ltx_section"><h2>Design</h2>
    <p>{"We measured plant growth under different light conditions. " * 54}</p></section></article>"""
    key = "2401.00001v1"
    client, content, payload = arxiv_html_payload(
        key, "https://arxiv.org/html/" + key, native.encode()
    )
    article, markdown = graphic_article(client, content, payload)
    assert article.sections[0].kind == "front_matter"
    assert len(article.sections[0].segments) == 4
    data = article.metadata
    assert data.authors == ["Alex Jones", "Sam Smith"]
    assert [u.text for u in data.affiliations] == ["Unit One", "Unit Two"]
    for author, unit, ref in zip(
        data.author_records, data.affiliations, ("#personA", "#personB"), strict=True
    ):
        assert author.source_selector == ref
        assert author.affiliation_ids == [unit.affiliation_id]
        assert not author.equal_contribution
    (contribution,) = data.contributions
    assert contribution.role == "equal_contribution" and not contribution.author_ids
    assert "footnotemark:" not in markdown
    assert markdown.count("team@example.org") == 1
    assert markdown.count("<sup>1</sup>") == 3
    assert markdown.count("<sup>†</sup>") == markdown.count("Equal contribution.") == 1

    def issues(model):
        return {i["code"] for i in audit_source(content, model)["checks"]["issues"]}

    assert not issues(article)
    changed = deepcopy(article)
    changed.metadata.author_records[0].affiliation_ids = [
        data.affiliations[1].affiliation_id
    ]
    assert "attribution_mismatch" in issues(changed)
    changed = deepcopy(article)
    changed.metadata.contributions[0].author_ids = [data.author_records[0].author_id]
    assert "attribution_mismatch" in issues(changed)


def test_constructed_embedded_svg_theorem_stays_in_the_original_vector():
    from copy import deepcopy

    from tests.support.arxiv_graphic_replay import arxiv_html_payload, graphic_article
    from tests.support.verification.source_audit import audit_source

    native = f"""<article class="ltx_document"><h1 class="ltx_title_document">Farming</h1>
    <section class="ltx_section"><h2 class="ltx_title ltx_title_section">Design</h2>
    <p>{"We measured plant growth under different light conditions. " * 54}</p>
    <div class="ltx_para"><span class="ltx_inline-block">
    <svg class="ltx_picture" id="S1.pic1"><g><foreignObject><span><span class="ltx_theorem">
    <h6 class="ltx_title ltx_title_theorem">Embedded statement</h6>
    <math id="expr"><mi>x</mi></math></span></span></foreignObject></g></svg>
    </span></div><div class="ltx_theorem"><h6 class="ltx_title ltx_title_theorem">Outside statement</h6>
    <p>After vector.</p></div></section></article>"""
    key = "2401.00001v1"
    client, content, payload = arxiv_html_payload(
        key, "https://arxiv.org/html/" + key, native.encode()
    )
    article, markdown = graphic_article(client, content, payload)
    assert (
        "Embedded statement" not in markdown
        and markdown.count("Outside statement") == 1
    )
    (obj,) = article.object_registry.objects.values()
    (image,) = [r for r in obj.representations if r.role == "image"]
    uri = image.source_locator["url"]
    encoded = uri.removeprefix(INLINE_SVG_PREFIX)
    xml = base64.b64decode(encoded)
    svg = ET.fromstring(xml)
    assert svg.find(".//{*}h6").text == "Embedded statement"
    assert svg.find(".//{*}math").get("id") == "expr"

    def issues(model):
        return {i["code"] for i in audit_source(content, model)["checks"]["issues"]}

    assert not issues(article)
    for replacement in (
        xml.replace(b"Embedded statement", b"Other"),
        xml.replace(b'id="expr"', b'id="wrong"'),
    ):
        changed = deepcopy(article)
        other = changed.object_registry.objects[obj.object_id]
        other_image = next(r for r in other.representations if r.role == "image")
        other_image.source_locator["url"] = INLINE_SVG_PREFIX + base64.b64encode(
            replacement
        ).decode("ascii")
        assert "inline_semantics_lost" in issues(changed)


def test_constructed_list_equation_preserves_two_same_cell_terms_and_text():
    from types import SimpleNamespace

    from tests.support.full_read_assertions import assert_equation_rows

    source = """<article class="ltx_document"><section><ul class="ltx_itemize">
    <li class="ltx_item"><div class="ltx_para"><p>Before.</p>
    <table class="ltx_equation ltx_eqn_table"><tbody><tr>
    <td class="ltx_eqn_cell"><span class="ltx_text ltx_markedasmath"><math alttext="x"><mi>x</mi></math> <math alttext="y"><mi>y</mi></math>-form</span></td>
    <td class="ltx_eqn_eqno"><span class="ltx_tag ltx_tag_equation">(b)</span></td>
    </tr></tbody></table><p>After.</p></div></li></ul></section></article>"""
    result = _extract_arxiv_html_markdown(
        source, "https://arxiv.org/html/2401.00001v1", metadata={}
    )
    (listing,) = result.body_sections[0].segments
    before, equation, after = listing.items[0]
    a, join, b, suffix, label = equation.content
    assert a.display and b.display
    assert a.source.node_path.endswith("/span[1]/math[1]")
    assert b.source.node_path.endswith("/span[1]/math[2]")
    assert (
        join.source.node_path
        == suffix.source.node_path
        == a.source.node_path.rpartition("/")[0]
    )
    assert [(s.source.role, s.value) for s in (join, suffix, label)] == [
        ("equation_join", " "),
        ("equation_suffix", "-form"),
        ("formula_label", "(b)"),
    ]
    md = result.markdown_text
    assert (
        md.index("Before.")
        < md.index(r"x\text{ }y\text{-form}")
        < md.index(r"\tag{b}")
        < md.index("After.")
    )
    assert_equation_rows(
        BeautifulSoup(source, "lxml"),
        SimpleNamespace(sections=result.body_sections),
        md,
    )
    plain = _extract_arxiv_html_markdown(
        source.replace("ltx_markedasmath", ""),
        "https://arxiv.org/html/2401.00001v1",
        metadata={},
    )
    assert r"\begin{aligned}" not in plain.markdown_text
    assert "After." in plain.markdown_text and "-form" in plain.markdown_text


def test_constructed_equation_diagrams_need_independent_matching_terms_and_files(
    monkeypatch,
):
    from dataclasses import replace

    from paper_fetch.extraction import rich_text
    from paper_fetch.formula.validation import FormulaSelection
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.latexml import _diagram_terms
    from tests.support.verification.source_coverage import source_elements

    tex = r"\includegraphics[scale={1}]{Left}=\includegraphics[scale={1}]{Right}"
    source = f"""<table class="ltx_equation ltx_eqn_table"><tbody><tr>
    <td class="ltx_eqn_cell"><math class="ltx_Math" id="m" display="block" alttext="{tex}"><semantics><mrow>
    <mtext><object class="ltx_graphics" type="image/svg+xml" data="2401.00001v1/Left.svg"></object></mtext>
    <mo>=</mo>
    <mtext><object class="ltx_graphics" type="image/svg+xml" data="2401.00001v1/Right.svg"></object></mtext>
    </mrow><annotation encoding="application/x-tex">{tex}</annotation></semantics></math></td>
    <td class="ltx_eqn_eqno"><span class="ltx_tag ltx_tag_equation">(2)</span></td></tr></tbody></table>"""

    def convert(node):
        a, b = [t.get_text() for t in node.find_all("mtext")]
        latex = rf"\text{{{a}}}=\text{{{b}}}" if a and b else "="
        return FormulaSelection(
            "m", node.annotation.get_text(), latex, True, backend="texmath"
        )

    monkeypatch.setattr(rich_text, "html_formula_selection", convert)
    result = _section(source)
    (equation,) = result.body_sections[0].segments
    expression, left, right, number = equation.content
    assert expression.degraded and expression.latex == r"\text{Left}=\text{Right}"
    assert number.value == "(2)"
    assert left.role == right.role == "formula"
    for i, (embed, name) in enumerate(((left, "Left"), (right, "Right")), 1):
        assert embed.source.node_path.endswith(f"/mtext[{i}]/object[1]")
        entry = result.sources.registry.objects[embed.object_id]
        assert (
            entry.kind == "formula"
            and entry.source_alt == name
            and not entry.parent_role
        )
        assert entry.origins[0].source.node_path == embed.source.node_path
    assert result.markdown_text.split("$$\n")[-1].splitlines() == [
        f"![Formula](https://arxiv.org/html/2401.00001v1/{name}.svg)"
        for name in ("Left", "Right")
    ]
    unnumbered = _section(
        source.replace(
            '<td class="ltx_eqn_eqno"><span class="ltx_tag ltx_tag_equation">(2)</span></td>',
            "",
        )
    )
    inputs = unnumbered.sources
    root = inputs.roots["primary"]
    paths = {id(node): path for path, node in source_elements(root)}
    (unlabelled,) = unnumbered.body_sections[0].segments
    formula, first, second = unlabelled.content

    def diagram_issues(*images):
        checks = Checks()
        block = replace(unlabelled, content=(formula, *images))
        _diagram_terms(
            checks,
            root.math,
            formula,
            block,
            inputs.resources["primary"],
            paths,
            list(inputs.registry.objects.values()),
        )
        return set(checks.codes("G4"))

    assert not diagram_issues(first, second)
    assert "representation_missing" in diagram_issues(first)
    assert "representation_missing" in diagram_issues()
    assert "object_binding_unresolved" in diagram_issues(second, first)
    for invalid in (
        source.replace("Left.svg", "Wrong.svg"),
        source.replace("2401.00001v1/Right.svg", "2401.00001v2/Right.svg"),
        source.replace("{Left}", "{Right}", 1),
        source.replace("ltx_graphics", "other"),
    ):
        unmatched = _section(invalid)
        assert not unmatched.sources.registry.objects
        assert r"\text{Left}" not in unmatched.markdown_text


def test_constructed_prescripts_and_fraktur_require_original_position_and_style():
    from tests.support.verification.formula_fidelity import _latex_symbols, _mathml

    def compare(source, latex):
        node = BeautifulSoup(f"<math>{source}</math>", "lxml").math
        return tuple(_mathml(node)) == tuple(_latex_symbols(latex))

    script = """<mmultiscripts><mo>×</mo><mprescripts></mprescripts><mrow></mrow>
    <mrow><mo>(</mo><mn>0</mn><mo>)</mo></mrow></mmultiscripts>"""
    assert compare(script, r"{}_{}^{(0)}\times")
    assert not compare(script, r"\times_{}^{(0)}")
    assert not compare(script, r"{}_{}^{(0)}")
    assert not compare(script, r"{}_{}^{(1)}\times")
    degrees = """<mmultiscripts><mi>E</mi><mprescripts></mprescripts>
    <none></none><mo>∘</mo></mmultiscripts>"""
    assert compare(degrees, r"{}_{}^{\circ}E")
    assert not compare(degrees, r"E_{}^{\circ}")
    assert not compare(degrees, "E")
    assert not compare(degrees, r"{}_{}^{\circ}N")
    assert compare("<mi>𝔤</mi>", r"\mathfrak{g}")
    assert compare("<mi>ℜ</mi>", r"\Re")
    assert not compare("<mi>ℜ</mi>", r"R")
    assert not compare("<mi>𝔤</mi>", r"\mathfrak{d}")
    assert not compare("<mi>𝔤</mi>", r"\mathrm{g}")
    assert not compare("<mi>𝔤</mi>", r"\boldsymbol{\mathfrak{g}}")
    assert compare(
        '<mi mathvariant="bold-fraktur">g</mi>', r"\boldsymbol{\mathfrak{g}}"
    )


def test_constructed_catalogue_function_requires_visual_and_tex_agreement():
    from tests.support.verification.latexml import title_matches

    markup = r"""<head><title>A 𝑭(𝟐) term</title></head><body><h1>A <math class="ltx_Math"><semantics>
    <mrow><mi>𝑭</mi><mo>⁡</mo><mrow><mo>(</mo><mn>𝟐</mn><mo>)</mo></mrow></mrow>
    <annotation encoding="application/x-tex">\boldsymbol{F(2)}</annotation></semantics></math> term</h1></body>"""
    page = BeautifulSoup(
        """<meta name="citation_title" content="A F(2) term"><div id="abs">
    <h1 class="title"><span class="descriptor">Title:</span>A F(2) term</h1></div>""",
        "lxml",
    )
    assert title_matches(BeautifulSoup(markup, "lxml").h1, "A F(2) term", page)
    assert not title_matches(BeautifulSoup(markup, "lxml").h1, "A F(2) term")
    for bad in (
        markup.replace("𝟐", "𝟑", 1),
        markup.replace("F(2)", "F(3)"),
        markup.replace("⁡", "×"),
        markup.replace("<mn>𝟐", "<mn>𝟑"),
    ):
        assert not title_matches(BeautifulSoup(bad, "lxml").h1, "A F(2) term", page)


def test_constructed_two_line_column_header_belongs_to_the_original_grid():
    native = """<figure id="T1" class="ltx_table"><table class="ltx_tabular">
    <thead><tr><th class="ltx_th ltx_th_column ltx_td" id="head">
    <table class="ltx_tabular"><tbody>
    <tr class="ltx_tr"><td class="ltx_td">Mean</td></tr>
    <tr class="ltx_tr"><td class="ltx_td">Score</td></tr></tbody></table>
    </th><th>Run</th></tr></thead><tbody><tr><td>2.3</td><td>1</td></tr></tbody></table>
    <figcaption><span class="ltx_tag_table">Table 1:</span> Runs</figcaption></figure>"""
    result = _section(native)
    (obj,) = result.sources.registry.objects.values()
    (grid,) = obj.parts
    header = grid.groups[0].rows[0][0]
    assert header.tag == "th" and header.native_id == "head"
    words = [t for t in walk_content(header.content) if isinstance(t, Text)]
    assert [t.value for t in words] == ["Mean", "\n", "Score"]
    assert words[1].source.role == "br"
    assert "Mean<br>Score" in result.markdown_text
    for changed in (
        native.replace("<tbody>", "<caption>Other</caption><tbody>", 1),
        native.replace('class="ltx_td">Mean', 'class="ltx_td" rowspan="2">Mean'),
        native.replace("ltx_th_column", "ltx_th_row"),
    ):
        soup = BeautifulSoup("<article>" + changed + "</article>", "lxml")
        prepare_arxiv_graphics(soup.article, "https://arxiv.org/html/2401.00001v1")
        assert soup.th.table and not soup.th.find("br")


def test_constructed_minipage_grid_requires_matching_number_and_one_target():
    native = """<p><a href="#A.T1">Table&nbsp;1</a></p>
    <div class="ltx_logical-block ltx_minipage">
    <figure class="ltx_table" id="A.T1"><figcaption>
    <span class="ltx_tag_table">Table 1:</span> Ordered results</figcaption></figure>
    <div class="ltx_para"><table class="ltx_tabular" id="grid">
    <tbody><tr><td>alpha</td><td>beta</td></tr></tbody></table></div></div>"""
    result = _section(native)
    (table,) = result.sources.registry.objects.values()
    assert table.kind == "table" and "A.T1" in table.reference_targets
    assert table.parts[0].source.node_path.endswith("/div[1]/div[1]/table[1]")
    assert result.markdown_text.index("Ordered results") < result.markdown_text.index(
        "alpha"
    )
    for markup in (
        native.replace("Table&nbsp;1", "Table&nbsp;2"),
        native.replace("#A.T1", "#other"),
        native.replace("<tbody>", "<caption>Own caption</caption><tbody>"),
        native.replace("<table ", "Context<table "),
        native.replace("</table>", "</table><table><tr><td>x</td></tr></table>"),
        native + '<a href="#grid">See independent grid</a>',
    ):
        separate = _section(markup)
        assert (
            "Ordered results" in separate.markdown_text
            and "alpha" in separate.markdown_text
        )
        assert not any(
            "A.T1" in obj.reference_targets and obj.kind == "table" and obj.parts
            for obj in separate.sources.registry.objects.values()
        )


def test_constructed_underline_series_needs_a_local_key_and_later_terms():
    native = """<section class="ltx_subsubsection"><div class="ltx_para">
    <p class="ltx_p">First <span class="ltx_text ltx_underline">key</span>.</p>
    <p class="ltx_p">An <span class="ltx_text ltx_underline">example</span>.</p>
    </div></section>
    <section class="ltx_subsubsection"><div class="ltx_para">
    <p class="ltx_p">Next <span class="ltx_text ltx_underline">orphan</span>.</p>
    </div></section>"""
    output = _section(native).markdown_text
    assert "<u>key</u>" in output and "<u>example</u>" in output
    assert "orphan" in output and output.count("<u>") == 2
    assert (
        "<u>" not in _section(native.replace("ltx_underline", "other", 1)).markdown_text
    )


def test_constructed_abstract_badge_preserves_the_label_and_real_destination():
    markup = """<article class="ltx_document"><h1 class="ltx_title_document">Data</h1>
    <div class="ltx_abstract"><h6 class="ltx_title_abstract">Abstract</h6>
    <p class="ltx_p">Text.</p><table class="ltx_tabular"><tbody>
    <tr><td><span class="ltx_text"><object type="image/svg+xml" data="badge.svg"
    class="ltx_img_square ltx_graphics"></object></span></td>
    <td><span class="ltx_text ltx_font_bold">Repository</span></td>
    <td><a class="ltx_ref ltx_href ltx_font_typewriter" href="https://example.org/data">Dataset</a></td>
    </tr></tbody></table></div><section><h2>Results</h2><p>Outcomes.</p></section></article>"""

    def extract(raw):
        return _extract_arxiv_html_markdown(
            raw, "https://arxiv.org/html/2401.00001v1", metadata={}
        )

    result = extract(markup)
    assert not result.sources.registry.objects
    assert result.markdown_text.count("**Repository**") == 1
    assert result.markdown_text.count("[Dataset](https://example.org/data)") == 1
    for raw in (
        markup.replace("<object ", '<object title="Independent illustration" '),
        markup.replace("<tbody>", "<caption>Diagram</caption><tbody>"),
        markup.replace("ltx_font_bold", "other"),
    ):
        retained = extract(raw)
        assert "badge.svg" in retained.markdown_text
        assert (
            "[Dataset]" not in retained.markdown_text
            and "Dataset" in retained.markdown_text
        )


def test_constructed_table_arrow_uses_its_foreground_and_last_coincident_path():
    from copy import deepcopy

    from tests.support.arxiv_graphic_replay import arxiv_html_payload, graphic_article
    from tests.support.object_content import assert_svg_content, svg_content_signature
    from tests.support.verification.source_audit import audit_source

    vector = r"""<svg class="ltx_picture" id="S1.T1.pic1" viewBox="0 0 22 7"><g>
<g fill="#FFFFFF"><path d="M1 1L2 1"/></g>
<g fill="#E8F001" fill-opacity="1.0"><path d="M1 1L2 1"/></g>
<g><foreignObject><span class="ltx_foreignobject_container"><span class="ltx_foreignobject_content">
<span class="ltx_text"><math class="ltx_Math" alttext="\downarrow"><semantics><mo>↓</mo><annotation>\downarrow</annotation></semantics></math></span>
<span class="ltx_text">0.48</span></span></span></foreignObject></g></g></svg>""".replace(
        "\n", ""
    )
    table = f"""<figure id="S1.T1" class="ltx_table">
    <table class="ltx_tabular"><tbody><tr><td>Change</td><td>
    <span class="ltx_inline-block">{vector}</span></td></tr></tbody></table>
    <figcaption><span class="ltx_tag_table">Table 1:</span> Differences</figcaption></figure>"""
    markup = f"""<article class="ltx_document"><h1 class="ltx_title_document">Survey</h1>
    <section class="ltx_section"><h2 class="ltx_title ltx_title_section">Analysis</h2>
    <p>{"Measured crop variation in several environments. " * 90}</p>
    {table}</section></article>"""
    key = "2401.00001v1"
    client, content, payload = arxiv_html_payload(
        key, "https://arxiv.org/html/" + key, markup.encode()
    )
    article, markdown = graphic_article(client, content, payload)
    (obj,) = [
        o for o in article.object_registry.objects.values() if o.kind == "table_graphic"
    ]
    (rep,) = obj.representations
    assert obj.source_alt == "↓0.48" and obj.parent_role == "table_cell"
    assert rep.source_locator["background_color"] == "#E8F001"
    expected = svg_content_signature(BeautifulSoup(markup, "lxml").svg)
    xml = base64.b64decode(rep.source_locator["url"].removeprefix(INLINE_SVG_PREFIX))
    assert_svg_content(expected, xml)
    assert '<span style="background-color:#E8F001">↓0.48</span>' in markdown
    assert INLINE_SVG_PREFIX not in markdown

    def issues(model):
        return {i["code"] for i in audit_source(content, model)["checks"]["issues"]}

    assert not issues(article)
    for key, wrong in (
        ("background_color", "#FFFFFF"),
        (
            "url",
            INLINE_SVG_PREFIX + base64.b64encode(xml.replace(b"M1", b"M2")).decode(),
        ),
    ):
        changed = deepcopy(article)
        copy = changed.object_registry.objects[obj.object_id]
        copy.representations[0].source_locator[key] = wrong
        assert "inline_semantics_lost" in issues(changed)
    changed = deepcopy(article)
    changed.object_registry.objects[obj.object_id].source_alt = "↑0.48"
    assert "inline_semantics_lost" in issues(changed)

    for malformed in (
        table.replace("M1 1", "M2 1", 1),
        table.replace("↓", "↑"),
        table.replace('fill-opacity="1.0"', 'fill-opacity="0.5"'),
        table.replace("0.48", "0.48 (a)"),
        table.replace(
            vector,
            '<img src="x.png" data-paper-fetch-inline-alt="↑5.1" data-paper-fetch-background-color="#EE0022">',
        ),
    ):
        soup = BeautifulSoup("<article>" + malformed + "</article>", "lxml")
        prepare_arxiv_graphics(soup.article, "https://arxiv.org/html/2401.00001v1")
        assert soup.img.get("data-paper-fetch-inline-alt") is None
        assert soup.img.get("data-paper-fetch-background-color") is None


def test_constructed_table_highlight_is_per_value_and_switches_columns():
    def marked(value):
        return f"""<td style="--ltx-bg-color:#EE0ABC;"><span class="ltx_text"
        style="font-size:90%;--ltx-bg-color:#EE0ABC;">{value}</span></td>"""

    first, second = marked("1.0"), marked("2.0")
    native = f"""<figure id="T1" class="ltx_table"><table class="ltx_tabular">
    <tbody><tr>{first}<td>1.1</td></tr><tr><td>1.9</td>{second}</tr>
    <tr>{marked("3.0")}{marked("3.1")}</tr></tbody></table>
    <figcaption><span class="ltx_tag_table">Table 1:</span> Highlighted inputs</figcaption></figure>"""
    output = _section(native).markdown_text
    assert '<mark style="background-color:#EE0ABC">1.0</mark>' in output
    assert '<mark style="background-color:#EE0ABC">2.0</mark>' in output
    assert output.count("<mark ") == 2
    for changed in (
        native.replace("ltx_tag_table", "other"),
        native.replace("<td>1.9</td>" + second, second + "<td>1.9</td>"),
        native.replace("#EE0ABC", "#FF00EE", 1),
        native.replace(">1.0<", "><strong>1.0</strong><"),
        native.replace(
            'style="--ltx-bg-color:#EE0ABC;"',
            'data-paper-fetch-background-color="#EE0ABC"',
        ),
    ):
        assert "<mark " not in _section(changed).markdown_text


def test_constructed_paired_category_colors_retain_emphasis_and_leading_space():
    def term(font, color, text):
        return f'<span class="ltx_text ltx_font_{font}" style="--ltx-fg-color:#{color};">{text}</span>'

    pair = f"{term('bold', 'BB2200', 'East')} and {term('bold', '0033CC', 'West')}"
    names = f"{term('italic', 'AA0000', 'A')},{term('italic', '0000BB', ' B')}"
    native = f"""<p class="ltx_p">{pair} have samples {names}.</p>
    <figure id="F1" class="ltx_figure"><img src="one.png">
    <figcaption><span class="ltx_tag_figure">Figure 1:</span> {pair}</figcaption></figure>"""
    result = _section(native)
    items = [
        v
        for v in walk_content(result.body_sections[0].segments)
        if isinstance(v, ColoredText)
    ]
    assert [i.color for i in items] == ["#BB2200", "#0033CC", "#AA0000", "#0000BB"]
    assert [i.children[-1].style for i in items] == ["strong", "strong", "em", "em"]
    assert items[-1].children[0].value == " "
    assert '<span style="color:#0000BB"> *B*</span>' in result.markdown_text
    for changed in (
        native.replace("ltx_tag_figure", "other"),
        native.replace("#BB2200", "#BB2201", 1),
        native.replace("#0000BB", "#AA0000"),
    ):
        output = _section(changed).markdown_text
        assert '<span style="color:' not in output and "**East**" in output


def test_constructed_row_label_and_annotation_stay_in_the_header_cell():
    native = """<figure class="ltx_table" id="T1"><table class="ltx_tabular">
    <tbody><tr><th class="ltx_th ltx_th_row ltx_td"><table class="ltx_tabular"><tbody>
    <tr class="ltx_tr"><td class="ltx_td"><span class="ltx_text ltx_font_bold">Rate</span></td></tr>
    <tr class="ltx_tr"><td class="ltx_td"><span class="ltx_text">(mean)</span></td></tr>
    </tbody></table></th><td>5</td></tr></tbody></table>
    <figcaption><span class="ltx_tag_table">Table 1:</span> Results</figcaption></figure>"""
    result = _section(native)
    (obj,) = result.sources.registry.objects.values()
    (row,) = obj.parts[0].groups[0].rows
    assert [cell.tag for cell in row] == ["th", "td"]
    assert "<th><strong>Rate</strong><br>(mean)</th>" in result.markdown_text
    for fragment in (
        native.replace("ltx_th_row", "other"),
        native.replace("ltx_font_bold", "other"),
        native.replace('<tr class="ltx_tr">', '<tr class="ltx_tr"><td>New</td>', 1),
    ):
        soup = BeautifulSoup("<article>" + fragment + "</article>", "lxml")
        prepare_arxiv_graphics(soup.article, "https://arxiv.org/html/2401.00001v1")
        assert soup.th.table and not soup.th.find("br")


def test_constructed_continued_author_rows_require_same_edition_and_exact_order():
    from tests.support.verification.source_coverage import source_selector

    native = """<article class="ltx_document"><h1 class="ltx_title_document">Plant trial</h1>
    <div class="ltx_authors"><span class="ltx_creator ltx_role_author">
    <span class="ltx_personname">Pat Yang</span></span>
    <span class="ltx_creator ltx_role_author"><span class="ltx_personname">Alex Reed</span>
    <span class="ltx_author_notes"><span class="ltx_author_notes_content">
    <span class="ltx_contact ltx_role_affiliation"><span class="ltx_contact_name">Affiliation: </span>
    <span class="ltx_text ltx_font_bold">Taylor Gray, Sam Lin,</span></span>
    <span class="ltx_contact ltx_role_affiliation"><span class="ltx_contact_name">Affiliation: </span>
    <span class="ltx_text ltx_font_bold">Rae Wu</span></span></span></span></span></div>
    <section><h2>Results</h2><p>Short trial.</p></section></article>"""
    version = "2401.00001v1"
    catalogue = {
        "arxiv_id": version,
        "authors": ["Pat Yang", "Alex Reed", "Taylor Gray", "Sam Lin", "Rae Wu"],
    }

    def extract(raw, page):
        return _extract_arxiv_html_markdown(
            raw,
            "https://arxiv.org/html/" + version,
            metadata={"arxiv_id": version},
            catalogue=page,
        )

    result = extract(native, catalogue)
    meta = result.merged_metadata
    assert meta["authors"] == catalogue["authors"]
    assert not meta.get("affiliations") and not meta.get("field_conflicts")
    fields = BeautifulSoup(native, "lxml").select(".ltx_role_affiliation")
    assert [card["source_selector"] for card in meta["author_records"][2:]] == [
        source_selector(row) for row in (fields[0], fields[0], fields[1])
    ]
    assert result.body_sections[0].kind == "front_matter"
    assert result.markdown_text.count("**Taylor Gray, Sam Lin,**") == 1
    assert result.markdown_text.count("**Rae Wu**") == 1
    assert "Affiliation:" not in result.markdown_text
    for raw, page in (
        (native, None),
        (native, {**catalogue, "arxiv_id": "2401.00001v2"}),
        (native.replace("Sam Lin,", "Sam Lin"), catalogue),
        (native.replace("Taylor Gray, Sam Lin,", "Sam Lin, Taylor Gray,"), catalogue),
        (native.replace("Rae Wu", "University of Data"), catalogue),
    ):
        retained = extract(raw, page)
        assert retained.merged_metadata["authors"] == catalogue["authors"][:2]
        assert len(retained.merged_metadata["affiliations"]) == 2
        assert retained.markdown_text.count("Affiliation:") == 2


def test_constructed_paged_contribution_binds_only_repeated_identical_marks():
    markup = """<article class="ltx_document"><h1 class="ltx_title_document">Plant trial</h1>
    <div class="ltx_authors">
    <span class="ltx_creator ltx_role_author"><span class="ltx_personname">Alex Li<sup class="ltx_sup">*</sup></span></span>
    <span class="ltx_creator ltx_role_author"><span class="ltx_personname">Sam Xu<sup class="ltx_sup">*</sup></span></span>
    <span class="ltx_creator ltx_role_author"><span class="ltx_personname">Rae Hu</span></span></div>
    <div class="ltx_abstract"><h6 class="ltx_title_abstract">Abstract</h6><p>Plant trial.</p></div>
    <div class="ltx_pagination ltx_role_newpage"></div>
    <span class="ltx_note ltx_role_footnotetext" id="n1"><sup class="ltx_note_mark">*</sup>
    <span class="ltx_note_outer"><span class="ltx_note_content"><sup class="ltx_note_mark">*</sup><span class="ltx_note_type">footnotetext: </span>Equal contribution.</span></span></span>
    <section><h2>Results</h2><p>Growth.</p></section></article>"""
    version = "2401.00001v1"
    catalogue = {"arxiv_id": version, "authors": ["Alex Li", "Sam Xu", "Rae Hu"]}

    def extract(raw, page):
        return _extract_arxiv_html_markdown(
            raw,
            "https://arxiv.org/html/" + version,
            metadata={"arxiv_id": version},
            catalogue=page,
        )

    result = extract(markup, catalogue)
    (record,) = result.merged_metadata["contributions"]
    cards = result.merged_metadata["author_records"]
    assert record["role"] == "equal_contribution"
    assert record["author_ids"] == [a["author_id"] for a in cards[:2]]
    assert [a["equal_contribution"] for a in cards] == [True, True, None]
    assert result.markdown_text.count(r"<sup>\*</sup> Equal contribution.") == 1
    note, main = result.body_sections
    assert (note.kind, note.heading, note.source_selector) == (
        "back_matter",
        "Notes",
        "#n1",
    )
    assert (main.kind, main.heading) == ("body", "Results")
    assert not (note.parent_id or main.parent_id)
    for raw, page in (
        (markup, None),
        (markup, {**catalogue, "arxiv_id": "2401.00001v2"}),
        (markup.replace('ltx_note_mark">*', 'ltx_note_mark">1', 1), catalogue),
        (markup.replace('ltx_sup">*', 'ltx_sup">2', 1), catalogue),
        (markup.replace("Equal contribution.", "Notes on timing."), catalogue),
    ):
        retained = extract(raw, page)
        assert not retained.merged_metadata.get("contributions")
        assert (
            "Notes on timing." in retained.markdown_text
            or "Equal contribution." in retained.markdown_text
        )


def test_constructed_numbered_end_figures_do_not_resume_a_teaser():
    chapter = """<section class="ltx_section" id="S1"><h2 class="ltx_title">Results</h2>
    <p>Compare <a class="ltx_ref" href="#F1">1</a> and <a class="ltx_ref" href="#F2">2</a>.</p>
    </section>"""
    figures = "".join(
        f"""<figure class="ltx_figure" id="F{i}"><img class="ltx_graphics" src="g{i}.png">
        <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure {i}: </span>Day {i}.</figcaption>
        </figure>"""
        for i in (1, 2)
    )

    def extract(main, tail):
        raw = f"""<article class="ltx_document"><h1 class="ltx_title_document">Growth</h1>
        <div class="ltx_abstract"><h6 class="ltx_title_abstract">Abstract</h6>Plant trial.</div>
        <div class="ltx_para" id="p1"><p class="ltx_p"><img class="ltx_graphics" src="header.png"></p></div>
        {main}<section class="ltx_bibliography" id="bib"><h2 class="ltx_title">References</h2></section>
        {tail}</article>"""
        return _extract_arxiv_html_markdown(
            raw, "https://arxiv.org/html/2401.00001v1", metadata={}
        )

    result = extract(chapter, figures)
    intro, body, refs, end = result.body_sections
    assert intro.kind == "body" and intro.source_selector == "#p1"
    assert body.heading == "Results" and refs.heading == "References"
    assert end.kind == "back_matter" and end.source_selector == "#F1"
    assert not (end.parent_id or end.heading or end.continuation_of)
    registry = result.sources.registry.objects
    assert [registry[n.object_id].reference_targets for n in end.segments] == [
        ("F1",),
        ("F1",),
        ("F2",),
        ("F2",),
    ]
    text = result.markdown_text
    assert (
        text.index("#F1)")
        < text.index("#F2)")
        < text.index("Day 1.")
        < text.index("Day 2.")
    )
    assert "Appendix" not in text
    appendix = extract(
        chapter,
        '<section class="ltx_appendix"><h2>Details</h2>' + figures + "</section>",
    )
    assert appendix.body_sections[-1].heading == "Details"
    assert appendix.body_sections[-1].kind == "back_matter"
    for main, tail in (
        ("", figures),
        (chapter, figures.replace("ltx_tag_figure", "other")),
    ):
        first, *_, last = extract(main, tail).body_sections
        assert last.kind == "body" and last.continuation_of == first.section_id

    summary = '<div class="ltx_para" id="p2"><p class="ltx_p">Second trial.</p></div>'
    details = '<section class="ltx_appendix" id="A1"><h2>Details</h2><p>Results.</p></section>'
    linked = summary.replace("trial", '<a class="ltx_ref" href="#A1">trial</a>')
    for paragraph in (summary, linked):
        separated = extract(chapter, paragraph + details)
        unheaded, appendix = separated.body_sections[-2:]
        assert unheaded.source_selector == "#p2" and unheaded.kind == "back_matter"
        assert not (unheaded.parent_id or unheaded.heading or unheaded.continuation_of)
        assert appendix.heading == "Details" and not appendix.parent_id
        rendered = separated.markdown_text
        assert rendered.count("Second") == 1 and rendered.index(
            "Second"
        ) < rendered.index("Details")
    for main, tail in (("", summary), (chapter, linked.replace("#A1", "#S1"))):
        first, *_, final, _ = extract(main, tail + details).body_sections
        assert final.kind == "body" and final.continuation_of == first.section_id


def test_constructed_wrapped_byline_keeps_the_note_separate_and_the_star_literal():
    from paper_fetch.models.segments import Link

    native = r"""<article class="ltx_document">
    <div class="ltx_para" id="p1"><span class="ltx_ERROR undefined">\reportnumber</span>
    <p class="ltx_p">004</p></div><h1 class="ltx_title_document">Plant trial</h1>
    <div class="ltx_authors"><span class="ltx_creator ltx_role_author">
    <span class="ltx_personname"><span class="ltx_text">Lee Gray<sup class="ltx_sup"><span
    class="ltx_text ltx_font_italic">∗1,2</span></sup>, <br class="ltx_break">Bo Xu<sup
    class="ltx_sup">2</sup><br class="ltx_break"><sup id="u1" class="ltx_sup">1</sup>Seed Lab<br
    class="ltx_break"><sup id="u2" class="ltx_sup">2</sup>Fruit Lab<br class="ltx_break">
    <a href="https://example.org/trial">Trial resources</a></span></span>
    <span class="ltx_author_notes"><span class="ltx_author_notes_content">
    <span class="ltx_contact ltx_role_correspondent"><span class="ltx_contact_name">Corresponding author: </span>
    During an internship.</span></span></span></span></div>
    <section><h2>Results</h2><p>Growth.</p></section></article>"""
    version = "2401.00001v1"
    catalogue = {"arxiv_id": version, "authors": ["Lee Gray", "Bo Xu"]}

    def extract(raw, page):
        return _extract_arxiv_html_markdown(
            raw,
            "https://arxiv.org/html/" + version,
            metadata={"arxiv_id": version},
            catalogue=page,
        )

    result = extract(native, catalogue)
    report, people, note, main = result.body_sections
    assert (report.kind, report.source_selector) == ("front_matter", "#p1")
    assert (people.kind, note.kind, main.kind) == (
        "front_matter",
        "back_matter",
        "body",
    )
    assert (
        result.markdown_text.count("004") == 1
        and "reportnumber" not in result.markdown_text
    )
    assert (
        result.markdown_text.count("∗1,2")
        == result.markdown_text.count("Trial resources")
        == 1
    )
    assert [
        n.destination for n in walk_content(people.segments) if isinstance(n, Link)
    ] == ["https://example.org/trial"]
    assert result.markdown_text.index("Trial resources") < result.markdown_text.index(
        "During an internship."
    )
    units = result.merged_metadata["affiliations"]
    assert [(u["source_selector"], u["text"]) for u in units] == [
        ("#u1", "Seed Lab"),
        ("#u2", "Fruit Lab"),
    ]
    first, second = result.merged_metadata["author_records"]
    assert first["affiliation_ids"] == [u["affiliation_id"] for u in units]
    assert second["affiliation_ids"] == [units[1]["affiliation_id"]]
    assert not first["equal_contribution"] and not result.merged_metadata.get(
        "contributions"
    )
    for raw, page in (
        (native, None),
        (native, {**catalogue, "arxiv_id": "2401.00001v2"}),
        (native, {**catalogue, "authors": list(reversed(catalogue["authors"]))}),
        (native.replace("∗1,2", "∗3,2"), catalogue),
        (native.replace("2</sup>Fruit", "1</sup>Fruit"), catalogue),
    ):
        fallback = extract(raw, page)
        assert not fallback.merged_metadata.get("affiliations")
        assert (
            "Fruit Lab" in fallback.markdown_text
            and "Trial resources" in fallback.markdown_text
        )


def test_constructed_title_badge_requires_the_same_complete_catalogue_title():
    badge = '<img class="ltx_graphics ltx_img_square" alt="[Uncaptioned image]" id="g1" src="tile.png">'
    native = f"""<article class="ltx_document"><h1 class="ltx_title_document">
    <span id="badge" class="ltx_text">{badge}</span> Plant trial</h1>
    <section><h2>Design</h2><p>Growth.</p></section></article>"""
    version = "2401.00001v1"
    catalogue = {"arxiv_id": version, "title": "Plant trial"}

    def extract(raw, page):
        return _extract_arxiv_html_markdown(
            raw,
            "https://arxiv.org/html/" + version,
            metadata={"arxiv_id": version},
            catalogue=page,
        )

    result = extract(native, catalogue)
    assert result.merged_metadata["title"] == catalogue["title"]
    assert not result.sources.registry.objects and not result.extracted_assets
    bare = native.replace(f'<span id="badge" class="ltx_text">{badge}</span>', badge)
    bare_result = extract(bare, catalogue)
    assert bare_result.merged_metadata["title"] == catalogue["title"]
    assert not bare_result.sources.registry.objects and not bare_result.extracted_assets
    wordmark = native.replace(
        badge,
        (
            '<span class="ltx_text ltx_inline-block" style="width:0.0pt;--ltx-fg-color:#FFFFFF;">Plant</span>'
            + badge.replace("ltx_img_square", "ltx_img_landscape")
        ),
    ).replace("</span> Plant trial", "</span> trial")
    heading = extract(wordmark, catalogue)
    assert heading.merged_metadata["title"] == catalogue["title"]
    assert not heading.sources.registry.objects and not heading.extracted_assets
    for raw, page in (
        (native, None),
        (native, {**catalogue, "arxiv_id": "2401.00001v2"}),
        (native, {**catalogue, "title": "Annual plant trial"}),
        (native.replace("[Uncaptioned image]", "Trial graph"), catalogue),
        (
            native.replace(badge, f'<a href="https://example.org/trial">{badge}</a>'),
            catalogue,
        ),
        (native.replace("Growth.", '<a href="#g1">Trial graph</a>'), catalogue),
        (bare, None),
        (bare.replace("Growth.", '<a href="#g1">Trial graph</a>'), catalogue),
        (bare.replace("[Uncaptioned image]", "Trial graph"), catalogue),
        (
            bare.replace(badge, f"Plant {badge}").replace(" Plant trial", " trial"),
            catalogue,
        ),
        (wordmark.replace("width:0.0pt", "width:12.0pt"), catalogue),
        (wordmark.replace("Plant", "Stem"), catalogue),
    ):
        retained = extract(raw, page)
        assert len(retained.sources.registry.objects) == 1


def test_constructed_title_badge_without_catalogue_requires_versioned_page_title():
    from tests.support.arxiv_graphic_replay import arxiv_html_payload
    from tests.support.verification.source_audit import audit_source

    version = "2401.00001v1"
    url = "https://arxiv.org/html/" + version
    badge = '<img class="ltx_graphics ltx_img_square" alt="[Uncaptioned image]" id="g" src="tile.png">'
    stamp = f'<div id="watermark-tr">arXiv:{version} [cs.LG] 04 Mar 2025</div>'
    native = f"""<html><head><title>Plant trial</title></head><body>
    <div id="infobox">{stamp}</div><article class="ltx_document">
    <h1 class="ltx_title_document">{badge} Plant trial</h1>
    <section><h2>Design</h2><p>Growth.</p></section></article></body></html>"""

    client, source, payload = arxiv_html_payload(version, url, native.encode())
    model = client.to_article_model(source.merged_metadata, payload)
    assert model.metadata.title == "Plant trial" and not model.object_registry.objects
    assert not audit_source(source, model)["checks"]["issues"]
    for other in (
        native.replace("<title>Plant", "<title>Annual plant"),
        native.replace(stamp, ""),
        native.replace(version, "2401.00001v2"),
        native.replace("Growth.", '<a href="#g">Trial graph</a>'),
    ):
        _, missing, _ = arxiv_html_payload(version, url, other.encode())
        assert "source_unclaimed" in {
            issue["code"] for issue in audit_source(missing, model)["checks"]["issues"]
        }

    for raw, page in (
        (native.replace(stamp, ""), None),
        (native.replace(version, "2401.00001v2"), None),
        (native.replace("<title>Plant trial</title>", ""), None),
        (native.replace("<title>Plant", "<title>Annual plant"), None),
        (native.replace("Growth.", '<a href="#g">Trial graph</a>'), None),
        (native.replace("[Uncaptioned image]", "Plant graph"), None),
        (native.replace(badge, f'<a href="https://example.org/">{badge}</a>'), None),
        (native, {"arxiv_id": version, "title": "Annual plant trial"}),
        (native, {"arxiv_id": "2401.00001v2", "title": "Plant trial"}),
    ):
        retained = _extract_arxiv_html_markdown(
            raw, url, metadata={"arxiv_id": version}, catalogue=page
        )
        assert len(retained.sources.registry.objects) == 1


def test_constructed_split_figure_requires_shared_block_caption_and_matching_reference():
    from copy import deepcopy

    from tests.support.arxiv_graphic_replay import arxiv_html_payload
    from tests.support.verification.source_audit import audit_source

    native = """<article class="ltx_document"><h1 class="ltx_title_document">Plant trial</h1>
    <div class="ltx_logical-block"><div class="ltx_para" id="p">
    <object class="ltx_graphics" id="g" data="a.svg" type="image/svg+xml"></object></div>
    <figure class="ltx_figure" id="S0.F1"><figcaption class="ltx_caption">
    <span class="ltx_tag ltx_tag_figure"><span>Figure 1</span>: </span>Seedlings.</figcaption></figure></div>
    <section class="ltx_section"><h2 class="ltx_title">Trial</h2>
    <p>See <a class="ltx_ref" href="#S0.F1">1</a>.</p></section></article>"""

    def extract(text):
        client, content, payload = arxiv_html_payload(
            "2401.00001v1", "https://arxiv.org/html/2401.00001v1", text.encode()
        )
        return content, client.to_article_model(content.merged_metadata, payload)

    raw, model = extract(native)
    (figure,) = model.object_registry.objects.values()
    assert figure.label == "Figure 1" and "S0.F1" in figure.reference_targets
    assert any(
        o.role == "image" and o.source.node_path.endswith("/div[1]/object[1]")
        for o in figure.origins
    )
    assert any(
        o.role == "definition" and o.source.node_path.endswith("/figure[1]")
        for o in figure.origins
    )
    (image,) = figure.representations
    assert (
        image.source_kind == "arxiv_html_object"
        and image.source_locator["image_id"] == "g"
    )
    text = model.to_ai_markdown(max_tokens="full_text")
    assert text.index("a.svg") < text.index("Seedlings.") < text.index("#S0.F1)")
    assert not audit_source(raw, model)["checks"]["issues"]
    damaged = deepcopy(model)
    (wrong,) = damaged.object_registry.objects.values()
    wrong.origins = tuple(o for o in wrong.origins if o.role != "image")
    assert "object_binding_unresolved" in {
        i["code"] for i in audit_source(raw, damaged)["checks"]["issues"]
    }
    for other in (
        native.replace("ltx_logical-block", "ltx_para"),
        native.replace("Figure 1", "Figure 2"),
        native.replace(">1</a>", ">2</a>"),
        native.replace("</object>", "</object> Other image."),
        native.replace("See ", 'See <a href="#g">separate graphic</a> and '),
        native.replace("<figcaption", '<img src="other.png"><figcaption'),
    ):
        _, retained = extract(other)
        objects = retained.object_registry.objects.values()
        assert len(objects) == 2 and "a.svg" in retained.to_ai_markdown(
            max_tokens="full_text"
        )


def test_constructed_nested_table_key_and_underlined_bold_value():
    from paper_fetch.models.segments import Styled

    markup = """<figure class="ltx_table" id="T1"><table class="ltx_tabular">
    <tbody><tr><td><span class="ltx_inline-block"><span class="ltx_p">
    <span class="ltx_text ltx_underline ltx_font_bold">12</span></span></span></td>
    <td><span class="ltx_inline-block"><span class="ltx_p">Part
    <span class="ltx_text ltx_underline ltx_font_bold">A</span></span></span></td></tr></tbody></table>
    <figcaption><span class="ltx_tag_table">Table 1: </span>Key:
    <span class="ltx_text ltx_underline ltx_font_bold">Candidate</span>.</figcaption></figure>"""
    result = _section(markup)
    (obj,) = result.sources.registry.objects.values()
    first, second = obj.parts[0].groups[0].rows[0]
    assert [n.style for n in walk_content(first.content) if isinstance(n, Styled)] == [
        "u",
        "strong",
    ]
    assert [n.style for n in walk_content(second.content) if isinstance(n, Styled)] == [
        "strong"
    ]
    assert result.markdown_text.count("<u>") == 2
    other = _section(
        markup.replace(
            'ltx_underline ltx_font_bold">Candidate', 'ltx_font_bold">Candidate'
        )
    )
    assert "<u>" not in other.markdown_text


def test_constructed_alternating_name_email_and_address_require_complete_versioned_records():
    native = r"""<article class="ltx_document"><h1 class="ltx_title_document">Plant trial</h1>
    <div class="ltx_authors"><span class="ltx_creator ltx_role_author">
    <span class="ltx_personname"><span class="ltx_ERROR undefined" id="n1">\name</span>Lee Gray
    <sup class="ltx_sup">⋆</sup><span class="ltx_ERROR undefined" id="e1">\email</span>a@example.invalid</span>
    <span class="ltx_author_notes"><span class="ltx_author_notes_content">
    <span class="ltx_contact ltx_role_affiliation"><span class="ltx_contact_name">Affiliation: </span>
    <span class="ltx_ERROR undefined" id="u1">\addr</span>Seed Lab</span>
    <span class="ltx_contact ltx_role_affiliation"><span class="ltx_contact_name">Affiliation: </span>
    <span class="ltx_ERROR undefined" id="n2">\name</span>Bo Xu
    <span class="ltx_ERROR undefined" id="e2">\email</span>b@example.invalid</span>
    <span class="ltx_contact ltx_role_affiliation"><span class="ltx_contact_name">Affiliation: </span>
    <span class="ltx_ERROR undefined" id="u2">\addr</span>Fruit Lab</span>
    </span></span></span></div>
    <div class="ltx_abstract"><h6 class="ltx_title_abstract">Abstract</h6><p>Summary.</p></div>
    <span class="ltx_note ltx_role_footnote" id="f"><sup class="ltx_note_mark">†</sup>
    <span class="ltx_note_outer"><span class="ltx_note_content"><sup class="ltx_note_mark">†</sup>
    <sup class="ltx_sup" id="mark">⋆</sup>During an internship.</span></span></span>
    <section><h2>Results</h2><p>Growth.</p></section></article>"""
    version = "2401.00001v1"
    catalogue = {"arxiv_id": version, "authors": ["Lee Gray", "Bo Xu"]}

    def extract(raw, page):
        return _extract_arxiv_html_markdown(
            raw,
            "https://arxiv.org/html/" + version,
            metadata={"arxiv_id": version},
            catalogue=page,
        )

    result = extract(native, catalogue)
    assert result.body_sections[0].kind == "front_matter"
    assert len(result.body_sections[0].segments) == 4
    assert result.markdown_text.count("During an internship.") == 1
    assert result.markdown_text.count("Affiliation:") == 2
    for word in (
        "Lee Gray",
        "Bo Xu",
        "Seed Lab",
        "Fruit Lab",
        "a@example.invalid",
        "b@example.invalid",
    ):
        assert result.markdown_text.count(word) == 1
    meta = result.merged_metadata
    assert meta["authors"] == catalogue["authors"]
    first, second = meta["author_records"]
    assert [first["source_selector"], second["source_selector"]] == ["#n1", "#n2"]
    units = meta["affiliations"]
    assert [(u["source_selector"], u["text"]) for u in units] == [
        ("#u1", "Seed Lab"),
        ("#u2", "Fruit Lab"),
    ]
    assert first["affiliation_ids"] == [units[0]["affiliation_id"]]
    assert second["affiliation_ids"] == [units[1]["affiliation_id"]]
    notes = meta["author_notes"]
    assert [(n["role"], n["source_selector"], n["author_ids"]) for n in notes] == [
        ("email", "#e1", [first["author_id"]]),
        ("email", "#e2", [second["author_id"]]),
        ("author_note", "#mark", [first["author_id"]]),
    ]
    assert not any(n["links"] for n in notes)
    for marker in (
        native.replace("⋆</sup>During", "+</sup>During"),
        native.replace("Bo Xu", 'Bo Xu<sup class="ltx_sup">⋆</sup>'),
    ):
        unmatched = extract(marker, catalogue)
        assert [n["role"] for n in unmatched.merged_metadata["author_notes"]] == [
            "email",
            "email",
        ]
        assert unmatched.markdown_text.count("During an internship.") == 1
    for raw, page in (
        (native, None),
        (native, {**catalogue, "arxiv_id": "2401.00001v2"}),
        (native, {**catalogue, "authors": ["Bo Xu", "Lee Gray"]}),
        (native.replace(r"\addr", r"\note", 1), catalogue),
        (native.replace(r"\email", r"\name", 1), catalogue),
        (native.replace("b@example.invalid", ""), catalogue),
    ):
        fallback = extract(raw, page)
        assert fallback.merged_metadata["authors"] != catalogue["authors"]
        assert not any(
            n["role"] == "email"
            for n in fallback.merged_metadata.get("author_notes", ())
        )


def test_constructed_shared_name_lines_require_unannotated_matching_author_list():
    native = """<article class="ltx_document"><h1 class="ltx_title_document">Plant trial</h1>
    <div class="ltx_authors">
    <span class="ltx_creator ltx_role_author"><span class="ltx_personname">Lee Gray\u2003\nBo Xu</span></span>
    <span class="ltx_creator ltx_role_author"><span class="ltx_personname">Rae Wu</span></span>
    </div><section><h2>Results</h2><p>Growth.</p></section></article>"""
    version = "2401.00001v1"
    catalogue = {"arxiv_id": version, "authors": ["Lee Gray", "Bo Xu", "Rae Wu"]}

    def names(raw, page):
        result = _extract_arxiv_html_markdown(
            raw,
            "https://arxiv.org/html/" + version,
            metadata={"arxiv_id": version},
            catalogue=page,
        )
        return result.merged_metadata["authors"]

    assert names(native, catalogue) == catalogue["authors"]
    for raw, page in (
        (native, None),
        (native, {**catalogue, "arxiv_id": "2401.00001v2"}),
        (native, {**catalogue, "authors": ["Bo Xu", "Lee Gray", "Rae Wu"]}),
        (native.replace("\u2003\n", "\u2003"), catalogue),
        (native.replace("Bo Xu", "Bo Xu<sup>1</sup>"), catalogue),
    ):
        assert names(raw, page) == ["Lee Gray Bo Xu", "Rae Wu"]


def test_constructed_grouped_abstract_graphic_and_each_link_have_distinct_table_roles():
    from copy import deepcopy
    from types import SimpleNamespace

    from tests.support.verification.fidelity import Checks
    from tests.support.verification.latexml import _check_graphics, check_abstract_grid
    from tests.support.verification.source_coverage import source_elements

    native = """<article class="ltx_document"><h1 class="ltx_title_document">Data</h1>
    <div class="ltx_abstract"><h6 class="ltx_title_abstract">Abstract</h6><p class="ltx_p">Summary.</p>
    <table id="T" class="ltx_tabular"><tbody>
    <tr><td rowspan="2"><span class="ltx_text"><object type="image/svg+xml" data="diagram.svg"
    class="ltx_img_square ltx_graphics"></object></span></td>
    <td><span class="ltx_text ltx_font_bold">Inputs</span></td>
    <td><a class="ltx_ref ltx_href" href="https://example.org/raw">Samples</a></td></tr>
    <tr><td><span class="ltx_text ltx_font_bold">Logs</span></td>
    <td><a class="ltx_ref ltx_href" href="https://example.org/log">Report</a></td></tr>
    </tbody></table></div><section><h2>Results</h2><p>Outcomes.</p></section></article>"""
    result = _extract_arxiv_html_markdown(
        native, "https://arxiv.org/html/2401.00001v1", metadata={}
    )
    table, image = result.sources.registry.objects.values()
    assert (table.kind, image.kind, image.parent_object_id) == (
        "table",
        "table_graphic",
        table.object_id,
    )
    assert image.parent_role == "table_cell"
    representation = next(r for r in image.representations if r.role == "image")
    assert representation.source_locator["url"] == "https://arxiv.org/html/diagram.svg"
    assert representation.source_kind == "arxiv_html_object"
    (asset,) = result.extracted_assets
    assert asset["url"] == representation.source_locator["url"]
    assert asset["source_kind"] == representation.source_kind
    output = result.markdown_text
    assert '<img src="https://arxiv.org/html/diagram.svg"' in output
    assert output.count("diagram.svg") == 1 and output.count('rowspan="2"') == 1
    assert (
        output.index("diagram.svg") < output.index("Samples") < output.index("Report")
    )
    value = result.merged_metadata["abstract"]
    assert "diagram.svg" not in value
    raw = BeautifulSoup(native, "lxml").select_one(".ltx_abstract")

    def compare(abstract):
        checks = Checks()
        doc = SimpleNamespace(metadata=SimpleNamespace(abstract=abstract))
        assert check_abstract_grid(checks, raw, doc) == "Summary."
        return checks.issues

    assert not compare(value)
    for changed in (
        value.replace(' rowspan="2"', ""),
        value.replace("Inputs", ""),
        value.replace("https://example.org/log", "https://example.org/raw"),
    ):
        assert compare(changed)

    original = result.sources.roots["primary"]
    paths = {id(node): path for path, node in source_elements(original)}

    def references(child):
        checks = Checks()
        _check_graphics(
            checks,
            original.article,
            result.sources.resources["primary"],
            paths,
            [table, child],
            {},
            {},
            result.sources,
        )
        return {issue.code for issue in checks.issues}

    assert not references(image)
    misplaced = deepcopy(image)
    misplaced.parent_object_id = None
    assert "object_binding_unresolved" in references(misplaced)
    relative = deepcopy(image)
    relative.representation("image").source_locator["url"] = "diagram.svg"
    assert "object_binding_unresolved" in references(relative)


def test_constructed_grouped_resource_objects_exclude_titles_and_non_images():
    native = """<article>
    <h1><object class="ltx_graphics" data="title.svg" type="image/svg+xml"></object></h1>
    <div class="ltx_abstract"><table class="ltx_tabular"><tr>
    <td rowspan="2"><object class="ltx_graphics" data="group.svg" type="image/svg+xml"></object></td>
    <td><object data="description.html" type="text/html"></object></td></tr>
    <tr><td><img src="next.png"></td></tr></table></div></article>"""
    page = BeautifulSoup(native, "lxml")
    prepare_arxiv_graphics(page.article, "https://arxiv.org/html/2401.00001v1")
    assert [t["data"] for t in page.select("object")] == [
        "title.svg",
        "description.html",
    ]
    assert [t["src"] for t in page.select("img")] == [
        "https://arxiv.org/html/group.svg",
        "https://arxiv.org/html/next.png",
    ]


def test_constructed_marked_author_lines_end_in_unmarked_names_and_independent_contact():
    native = """<article class="ltx_document"><h1 class="ltx_title_document">Trial</h1>
    <div class="ltx_authors"><span class="ltx_creator ltx_role_author">
    <span class="ltx_personname">Lee Gray<sup class="ltx_sup">*</sup>\n\u2003 Bo Xu<sup class="ltx_sup">*</sup>\n\u2003 Sam Li</span>
    <span class="ltx_author_notes"><span class="ltx_author_notes_content">
    <span class="ltx_contact ltx_role_affiliation"><span class="ltx_contact_name">Affiliation: </span>Seed Lab</span>
    <span id="g" class="ltx_contact ltx_role_affiliation"><span class="ltx_contact_name">Affiliation: </span><span
    class="ltx_text ltx_font_typewriter">{x, z}@example.invalid</span></span>
    <span id="m" class="ltx_contact ltx_role_email"><span class="ltx_contact_name">Email: </span><a
    href="mailto:q@example.invalid"><span class="ltx_text ltx_font_typewriter">q@example.invalid</span></a></span>
    </span></span></span></div>
    <div class="ltx_abstract"><h6 class="ltx_title_abstract">Abstract</h6><p>Trial
    <span id="fn" class="ltx_note ltx_role_footnote"><sup class="ltx_note_mark">1</sup>
    <span class="ltx_note_outer"><span class="ltx_note_content"><sup class="ltx_note_mark">1</sup>Second run.</span></span></span>
    completed.</p></div>
    <span class="ltx_note ltx_role_footnotetext" id="fx"><sup class="ltx_note_mark">1</sup>
    <span class="ltx_note_outer"><span class="ltx_note_content"><sup class="ltx_note_mark">1</sup><span
    class="ltx_note_type">footnotetext: </span>The first two authors contributed equally.</span></span></span>
    <section><h2>Results</h2><p>Growth.</p></section></article>"""
    version = "2401.00001v1"
    catalogue = {"arxiv_id": version, "authors": ["Lee Gray", "Bo Xu", "Sam Li"]}

    def extract(raw, page):
        return _extract_arxiv_html_markdown(
            raw,
            "https://arxiv.org/html/" + version,
            metadata={"arxiv_id": version},
            catalogue=page,
        )

    result = extract(native, catalogue)
    meta = result.merged_metadata
    assert meta["authors"] == catalogue["authors"]
    cards = meta["author_records"]
    assert [v["equal_contribution"] for v in cards] == [True, True, None]
    (contribution,) = meta["contributions"]
    assert contribution["author_ids"] == [c["author_id"] for c in cards[:2]]
    assert contribution["source_selector"].startswith("#fx >")
    assert [u["text"] for u in meta["affiliations"]] == ["Seed Lab"]
    assert not any(c["affiliation_ids"] or c["note_ids"] for c in cards)
    joint, single = meta["author_notes"]
    assert joint["source_text"] == "{x, z}@example.invalid" and not joint["links"]
    assert single["links"] == ["mailto:q@example.invalid"]
    assert [n["source_selector"] for n in (joint, single)] == ["#g", "#m"]
    assert all(n["role"] == "email" and not n["author_ids"] for n in (joint, single))
    text = result.markdown_text
    assert text.count(r"<sup>\*</sup>") == 2 and text.count("Sam Li") == 1
    assert text.count("Second run.") == text.count(contribution["source_text"]) == 1
    assert (
        text.index("Second run.")
        < text.index(contribution["source_text"])
        < text.index("Growth.")
    )
    for raw, page in (
        (native, None),
        (native, {**catalogue, "arxiv_id": "2401.00001v2"}),
        (native, {**catalogue, "authors": ["Lee Gray", "Sam Li", "Bo Xu"]}),
        (native.replace("first two", "last two"), catalogue),
        (native.replace("first two", "first three"), catalogue),
        (native.replace('class="ltx_sup">*', 'class="ltx_sup">†', 1), catalogue),
        (native.replace("contributed equally.", "performed the trial."), catalogue),
    ):
        retained = extract(raw, page)
        assert not retained.merged_metadata.get("contributions")
        assert (
            "Sam Li" in retained.markdown_text
            and "Second run." in retained.markdown_text
        )
    institution = extract(
        native.replace("{x, z}@example.invalid", "Data Lab"), catalogue
    )
    assert [u["text"] for u in institution.merged_metadata["affiliations"]] == [
        "Seed Lab",
        "Data Lab",
    ]


def test_constructed_plain_author_star_is_only_escaped_in_markdown():
    version = "2401.00001v1"
    page = """<article class="ltx_document"><h1 class="ltx_title_document">Weeks</h1>
    <div class="ltx_authors">
    <span class="ltx_creator ltx_role_author"><span class="ltx_personname">Lee Gray*</span>
    <span class="ltx_author_notes"><span class="ltx_author_notes_content">
    <span class="ltx_contact ltx_role_affiliation"><span class="ltx_contact_name">Affiliation: </span>Field Lab</span>
    </span></span></span>
    <span class="ltx_creator ltx_role_author"><span class="ltx_personname">Bo Xu</span></span>
    </div><section><h2>Results</h2><p>Outcomes.</p></section></article>"""
    for summary in (None, {"arxiv_id": version, "authors": ["Lee Gray", "Bo Xu"]}):
        result = _extract_arxiv_html_markdown(
            page,
            "https://arxiv.org/html/" + version,
            metadata={"arxiv_id": version},
            catalogue=summary,
        )
        metadata = result.merged_metadata
        assert metadata["authors"] == ["Lee Gray*", "Bo Xu"]
        first, second = metadata["author_records"]
        assert (
            first["display_name"] == "Lee Gray*" and second["display_name"] == "Bo Xu"
        )
        assert not any(
            c["equal_contribution"] or c["corresponding"] for c in (first, second)
        )
        assert result.markdown_text.count(r"Lee Gray\*") == 1
        assert not metadata.get("contributions")


def test_constructed_standalone_vector_keeps_embedded_references_and_records_one_gap():
    from copy import deepcopy

    from tests.support.verification.fidelity import Checks
    from tests.support.verification.latexml import _check_graphics
    from tests.support.verification.source_coverage import source_elements

    native = """<figure class="ltx_figure" id="F1">
    <svg id="v1" class="ltx_picture" viewBox="0 0 40 20">
    <foreignObject><div><img id="i1" src="2401.00001v1/Fig/a.png">
    <span>First</span><img id="i2" src="2401.00001v1/Fig/b.png"></div></foreignObject>
    <foreignObject><div><img id="i3" src="2401.00001v1/Fig/a.png"></div></foreignObject>
    </svg><figcaption><span class="ltx_tag ltx_tag_figure">Figure 1:</span> Comparison</figcaption></figure>
    <figure class="ltx_figure" id="F2"><svg id="v2" class="ltx_picture" viewBox="0 0 50 50">
    <foreignObject><div>Self-contained</div></foreignObject><path d="M 1 2 L 4 5"/></svg>
    <figcaption><span class="ltx_tag ltx_tag_figure">Figure 2:</span> Path</figcaption></figure>"""
    result = _section(native)
    first, second = result.extracted_assets
    assert [first["image_id"], second["image_id"]] == ["v1", "v2"]
    original = result.sources.roots["primary"]
    paths = {id(node): path for path, node in source_elements(original)}
    source = original.find(id="v1")
    assert [t["src"] for t in source.select("img")] == [
        "2401.00001v1/Fig/a.png",
        "2401.00001v1/Fig/b.png",
        "2401.00001v1/Fig/a.png",
    ]
    data = base64.b64decode(first["url"][len(INLINE_SVG_PREFIX) :], validate=True)
    tree = ET.fromstring(data)
    assert tree.attrib["viewBox"] == "0 0 40 20"
    assert [(i.attrib["id"], i.attrib["src"]) for i in tree.findall(".//{*}img")] == [
        ("i1", "https://arxiv.org/html/2401.00001v1/Fig/a.png"),
        ("i2", "https://arxiv.org/html/2401.00001v1/Fig/b.png"),
        ("i3", "https://arxiv.org/html/2401.00001v1/Fig/a.png"),
    ]
    (gap,) = result.sources.unresolved_media
    assert (gap.resource_id, gap.node_path, gap.role) == (
        "primary",
        paths[id(source)],
        "embedded_image",
    )
    assert not _section(
        native[native.index('<figure class="ltx_figure" id="F2"') :]
    ).sources.unresolved_media

    def issues(svg):
        checks = Checks()
        figures = deepcopy(list(result.sources.registry.objects.values()))
        vector = figures[0].representation("image")
        vector.source_locator["url"] = (
            INLINE_SVG_PREFIX + base64.b64encode(svg).decode()
        )
        _check_graphics(
            checks,
            original.article,
            result.sources.resources["primary"],
            paths,
            figures,
            {},
            {},
            result.sources,
        )
        return [i.code for i in checks.issues]

    assert issues(data) == ["unsupported_media"]
    for altered in (
        data.replace(b'i1"', b'i3"', 1),
        data.replace(b"b.png", b"a.png", 1),
        data.replace(b"https://arxiv.org/html/", b"", 1),
        data.replace(b'viewBox="0 0 40 20"', b'viewBox="0 0 30 20"'),
    ):
        assert "inline_semantics_lost" in issues(altered)

    supplied = native.replace("a.png", "a.png?token=private-test-value")
    alternate = _section(supplied)
    uri = alternate.extracted_assets[0]["url"]
    assert b"private-test-value" not in base64.b64decode(uri[len(INLINE_SVG_PREFIX) :])
    assert alternate.sources.unresolved_media == [gap]
    contained = "data:image/gif;base64,R0lGODlhAQABAAAAACwAAAAAAQABAAA="
    embedded = _section(
        native.replace("2401.00001v1/Fig/a.png", contained).replace(
            "2401.00001v1/Fig/b.png", contained
        )
    )
    assert not embedded.sources.unresolved_media


def test_constructed_multipart_table_has_one_shared_label_and_ordered_grids():
    from dataclasses import replace

    from tests.support.verification.fidelity import Checks
    from tests.support.verification.observations import observe
    from tests.support.verification.source_audit import _native_objects
    from tests.support.verification.source_coverage import source_elements

    def panel(name):
        return f"""<div class="ltx_flex_cell"><div class="ltx_figure_panel ltx_transformed_outer">
        <span class="ltx_transformed_inner"><table id="{name}" class="ltx_tabular">
        <tbody><tr><th>Week</th><td>{name}</td></tr></tbody></table></span></div></div>"""

    split = '<div class="ltx_flex_break"></div>'
    parts = split.join(panel(key) for key in ("Spring", "Summer", "Autumn"))
    caption = '<figcaption><span class="ltx_tag ltx_tag_table">Table 1: </span>Schedule</figcaption>'
    main = f"""<figure id="T1" class="ltx_table">
    <div class="ltx_flex_figure ltx_flex_table">{parts}</div>{caption}</figure>"""
    other = f"""<figure id="T2" class="ltx_table">{panel("Winter")}
    {caption.replace("Table 1", "Table 2")}</figure>"""
    result = _section(main + other)
    source = result.sources
    root = source.roots["primary"]
    resource = source.resources["primary"]
    native = observe(resource, root)
    nodes = dict(source_elements(root))
    first, second = source.registry.objects.values()
    assert len(first.parts) == 3 and len(second.parts) == 1
    assert [nodes[p.source.node_path]["id"] for p in first.parts] == [
        "Spring",
        "Summer",
        "Autumn",
    ]

    def issues(left, right=second.parts):
        checks = Checks()
        changed = replace(
            source.registry,
            objects={
                first.object_id: replace(first, parts=left),
                second.object_id: replace(second, parts=right),
            },
        )
        _native_objects(checks, resource, nodes, native, changed)
        return {i.code for i in checks.issues}

    assert not issues(first.parts)
    assert "table_part_missing" in issues(first.parts[:-1])
    assert "block_order_changed" in issues(tuple(reversed(first.parts)))
    assert "object_binding_unresolved" in issues(
        first.parts[:-1], first.parts[-1:] + second.parts
    )
    for altered in (
        main.replace("<tbody>", "<caption>Own title</caption><tbody>", 1),
        main.replace(caption, ""),
    ):
        variant = _section(altered)
        facts = observe(
            variant.sources.resources["primary"], variant.sources.roots["primary"]
        )
        assert [len(o.part_sources) for o in facts.objects if o.kind == "table"] == [
            1,
            1,
            1,
        ]


def test_shared_name_lines_require_the_complete_ordered_catalogue():
    from paper_fetch.providers._arxiv_authors import arxiv_byline

    def extract(lines, names):
        creators = "".join(
            f'<span class="ltx_creator ltx_role_author"><span class="ltx_personname">{line}</span></span>'
            for line in lines
        )
        article = BeautifulSoup(
            f'<article class="ltx_document"><div class="ltx_authors">{creators}</div></article>',
            "lxml",
        ).article
        return arxiv_byline(
            article, "https://arxiv.org/html/2401.00001v1", catalogue_authors=names
        )

    names = ["Lin Xu", "Fay Li", "Tom Kay", "Jay Rao"]
    pair = ["Lin XuFay Li", "Tom Kay &amp; Jay Rao"]
    assert extract(pair, names)["authors"] == names
    assert extract(pair, names[::-1])["authors"] != names
    boxes = [
        f'<span class="ltx_parbox"><span class="ltx_p">{line}</span></span>'
        for line in ["Lin Xu*, Fay Li*, Tom Kay, Jay Rao", "Lab X, Lab Y"]
    ]
    assert extract(boxes, names)["authors"] == names
    assert extract(boxes, names[:-1])["authors"] != names[:-1]
    marked = [
        "Lin Xu<sup>∗†</sup> &amp;Fay Li<sup>∗</sup>, Tom Kay, Jay Rao<sup>†</sup>"
        "<br><sup>†</sup>Institute<br><sup>∗</sup>Equal contribution."
    ]
    result = extract(marked, names)
    assert result["authors"] == names
    cards = result["author_records"]
    assert [bool(c["affiliation_ids"]) for c in cards] == [True, False, False, True]
    assert result["contributions"][0]["author_ids"] == [
        c["author_id"] for c in cards[:2]
    ]
    assert extract(marked, names[::-1])["authors"] != names


def test_bold_name_continuation_in_contact_requires_the_catalogue_suffix():
    from paper_fetch.providers._arxiv_authors import arxiv_byline
    from paper_fetch.providers._arxiv_metadata import _merge_byline

    native = """<article class="ltx_document"><div class="ltx_authors">
      <span class="ltx_creator ltx_role_author"><span class="ltx_personname">Ana Yu</span>
      <span class="ltx_contact ltx_role_affiliation"><span class="ltx_contact_name">Affiliation:</span>[1pt]
      <span class="ltx_text ltx_font_bold">Bo Lee, Tom Joy</span></span></span></div></article>"""
    for last in ["Tom Joy", "Pat Joy"]:
        names = ["Ana Yu", "Bo Lee", last]
        article = BeautifulSoup(native, "lxml").article
        front = arxiv_byline(
            article, "https://arxiv.org/html/2401.00001v1", catalogue_authors=names
        )
        merged = dict(front)
        _merge_byline(merged, front, {"authors": names})
        if last == "Tom Joy":
            assert merged["authors"] == names
            assert not merged["affiliations"]
        else:
            assert merged["authors"] == ["Ana Yu"]
            assert merged["affiliations"][0]["text"].endswith("Bo Lee, Tom Joy")
        assert "[1pt]" in article.get_text()


def test_mathml_operator_tokens_keep_square_brackets_transpose_and_order():
    from tests.support.verification.formula_fidelity import _latex_symbols, _mathml

    source = BeautifulSoup(
        '<math><mo stretchy="false">[</mo><msup><mi>x</mi><mo>⊤</mo></msup>'
        '<mo stretchy="false">]</mo></math>',
        "lxml",
    ).math
    expected = tuple(_mathml(source))
    value = r'\mmlToken{mo}[stretchy="false"]{[}x^{\mmlToken{mo}{⊤}}\mmlToken{mo}[stretchy="false"]{]}'
    assert tuple(_latex_symbols(value)) == expected
    for bad in (
        value.replace("⊤", "⊥"),
        value.replace("{]}", "{[}"),
        value.replace("mo", "mi"),
    ):
        assert tuple(_latex_symbols(bad)) != expected

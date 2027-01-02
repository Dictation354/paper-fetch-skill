"""最小 LaTeXML 变体，用于区分图内程序与独立清单，核对共享引用。"""

import base64
from dataclasses import replace

from bs4 import BeautifulSoup

from paper_fetch.providers._arxiv_graphics import INLINE_SVG_PREFIX
from paper_fetch.providers._arxiv_html import _extract_arxiv_html_markdown
from tests.support.verification.fidelity import Checks
from tests.support.verification.latexml import _check_graphics
from tests.support.verification.source_coverage import source_elements


def test_table_heading_preserves_sized_bold_label_and_subscript():
    from tests.support.verification.formula_fidelity import _latex_symbols, _mathml

    source = BeautifulSoup(
        '<math><msub><mtext class="ltx_mathvariant_bold" mathsize="0.900em">MC</mtext>'
        '<mtext class="ltx_mathvariant_bold" mathsize="0.900em">&nbsp;STEM</mtext>'
        "</msub></math>",
        "lxml",
    ).math
    expected = tuple(_mathml(source))
    token = r'\mmlToken{mtext}[mathvariant="bold" mathsize="0.900em"]'
    value = token + "{MC}_{" + token + r"{\U00A0STEM}}"
    assert tuple(_latex_symbols(value)) == expected
    for original, changed in (
        ("STEM", "Non-STEM"),
        ("_", "^"),
        ("bold", "normal"),
        ("0.900em", "0.800em"),
        (r"\U00A0", ""),
    ):
        assert tuple(_latex_symbols(value.replace(original, changed))) != expected


def test_metric_heading_preserves_arrow_direction_and_weight():
    from tests.support.verification.formula_fidelity import _latex_symbols, _mathml

    source = BeautifulSoup(
        '<math><mo mathvariant="bold">↓</mo><mo mathvariant="bold">↑</mo></math>',
        "lxml",
    ).math
    expected = tuple(_mathml(source))
    down, up = r"\boldsymbol{\downarrow}", r"\boldsymbol{\uparrow}"
    assert tuple(_latex_symbols(down + up)) == expected
    for bad in (up + down, down + down, r"\downarrow" + up):
        assert tuple(_latex_symbols(bad)) != expected


def _read(markup):
    return _extract_arxiv_html_markdown(
        f'<article class="ltx_document"><section>{markup}</section></article>',
        "https://arxiv.org/html/2401.00001v1",
        metadata={},
    )


def _graphic_issues(sources, *objects):
    original = sources.roots["primary"]
    paths = {id(node): path for path, node in source_elements(original)}
    checks = Checks()
    _check_graphics(
        checks,
        original.article,
        sources.resources["primary"],
        paths,
        objects,
        {},
        {},
        sources,
    )
    return {issue.code for issue in checks.issues}


def test_caption_images_follow_their_printed_roles_and_positions():
    sources = _read("""<figure class="ltx_figure" id="F1">
    <img id="g1" src="plot.png"><figcaption><span class="ltx_tag_figure">Figure 1:</span>
    Hot <img class="ltx_graphics" src="hot.png" id="g2"> vs.
    cold <img class="ltx_graphics" src="cold.png" id="g3"></figcaption></figure>""").sources
    figure, hot, cold = sources.registry.objects.values()
    assert not _graphic_issues(sources, figure, hot, cold)
    for wrong in (
        replace(hot, parent_object_id=None),
        replace(hot, parent_role="panel"),
    ):
        assert "object_binding_unresolved" in _graphic_issues(
            sources, figure, wrong, cold
        )
    assert "block_order_changed" in _graphic_issues(sources, figure, cold, hot)
    assert "block_order_changed" in _graphic_issues(sources, figure, hot)
    [caption] = figure.rich_caption
    swapped = [
        replace(
            item,
            object_id=cold.object_id
            if item.object_id == hot.object_id
            else hot.object_id,
        )
        if item.type == "object_embed"
        else item
        for item in caption.content
    ]
    wrong = replace(figure, rich_caption=(replace(caption, content=tuple(swapped)),))
    assert "block_order_changed" in _graphic_issues(sources, wrong, hot, cold)


def test_nested_panel_requires_both_levels_in_source_order():
    def panel(name):
        return f"""<figure class="ltx_figure ltx_figure_panel" id="{name}">
        <div class="ltx_flex_figure">
        <div class="ltx_flex_cell"><img id="{name}.g1" src="{name}.png"></div>
        <div class="ltx_flex_cell"><object id="{name}.g2" type="image/svg+xml" data="{name}.svg"></object></div>
        </div></figure>"""

    sources = _read(f"""<figure class="ltx_figure" id="F1">
    <div class="ltx_flex_figure">{panel("left")}{panel("right")}</div>
    <figcaption><span class="ltx_tag_figure">Figure 1:</span> Plots</figcaption></figure>""").sources
    figure, left, a, b, right, c, d = sources.registry.objects.values()

    def issues(*plots):
        return _graphic_issues(sources, figure, *plots, right, c, d)

    assert not issues(left, a, b)
    assert "object_binding_unresolved" in issues(a, b)
    assert "object_binding_unresolved" in issues(
        replace(left, parent_object_id=right.object_id), a, b
    )
    assert "object_binding_unresolved" in issues(
        replace(left, parent_role="caption"), a, b
    )
    assert "object_binding_unresolved" in issues(
        left, replace(a, parent_role="caption"), b
    )
    for wrong in (figure, right):
        assert "object_binding_unresolved" in issues(
            left, replace(a, parent_object_id=wrong.object_id), b
        )
    assert "block_order_changed" in issues(left, b, a)
    assert "block_order_changed" in issues(a, left, b)
    assert "block_order_changed" in issues(left, a)


def test_vector_owns_its_code_and_embedded_drawing():
    result = _read("""<figure class="ltx_figure" id="F1">
    <svg id="v1" class="ltx_picture"><foreignObject>
    <div><pre><code>x + y</code></pre><svg id="v2"><path d="M0 0"/></svg></div>
    </foreignObject></svg>
    <figcaption><span class="ltx_tag ltx_tag_figure">Figure 1:</span> Trace</figcaption></figure>""")
    sources = result.sources
    [figure] = sources.registry.objects.values()
    image = figure.representation("image")
    data = base64.b64decode(image.source_locator["url"].removeprefix(INLINE_SVG_PREFIX))
    assert b"<code>x + y</code>" in data

    def issues(vector):
        image.source_locator["url"] = (
            INLINE_SVG_PREFIX + base64.b64encode(vector).decode()
        )
        return _graphic_issues(sources, figure)

    assert not issues(data)
    for changed in (
        data.replace(b"code>", b"span>"),
        data.replace(b' xmlns="http://www.w3.org/2000/svg"', b""),
    ):
        assert "inline_semantics_lost" in issues(changed)


def test_shared_id_requires_consistent_printed_number():
    tables = """<figure id="S1.T2" class="ltx_table">
    <figcaption><span class="ltx_tag_table">Table 1:</span> Starts</figcaption>
    <div class="ltx_flex_figure"><table class="ltx_tabular"><tr><td>A</td></tr></table></div>
    <figcaption><span class="ltx_tag_table">Table 2:</span> Ends</figcaption>
    <div class="ltx_flex_figure"><table class="ltx_tabular"><tr><td>B</td></tr></table></div>
    </figure>"""
    for label in ("Table 2", "2", "1"):
        result = _read(f'<p><a href="#S1.T2">{label}</a></p>' + tables)
        first, second = result.sources.registry.objects.values()
        assert "S1.T2" not in first.reference_targets
        assert ("S1.T2" in second.reference_targets) == (label != "1")


def test_grid_alone_can_be_a_numbered_figure_panel():
    markup = """<figure id="F1" class="ltx_figure">
    <div class="ltx_flex_figure"><div class="ltx_flex_cell">
    <table class="ltx_tabular ltx_figure_panel"><tr><td>A</td></tr></table>
    </div></div>
    <figcaption><span class="ltx_tag_figure">Figure 1:</span> Result</figcaption>
    </figure>"""
    figure, panel = _read(markup).sources.registry.objects.values()
    assert figure.kind == "figure" and panel.kind == "table"
    assert panel.parent_object_id == figure.object_id
    [table] = _read(
        markup.replace("Figure 1:", "Table 1:")
    ).sources.registry.objects.values()
    assert table.kind == "table" and not table.parent_object_id


def test_unmatched_author_footnote_macro_cannot_remove_a_digit():
    article = r"""<article class="ltx_document">
    <div class="ltx_para"><span class="ltx_ERROR undefined">\authfootnotetext</span><p class="ltx_p">12Reference</p></div>
    <h1 class="ltx_title_document">Study</h1>
    <div class="ltx_authors"><span class="ltx_creator ltx_role_author">
    <span class="ltx_personname">Lee Yu<span class="ltx_ERROR undefined">\authfootnotemark</span>1</span></span>
    <span class="ltx_creator ltx_role_author"><span class="ltx_personname">Team</span></span></div>
    <section><p>Text.</p></section></article>"""
    for page, matched in (
        (article, False),
        (article.replace("12Reference", "1Reference"), True),
    ):
        result = _extract_arxiv_html_markdown(
            page, "https://arxiv.org/html/2401.00001v1", metadata={}
        )
        first = result.merged_metadata["authors"][0]
        assert (first == "Lee Yu") == matched
        if not matched:
            assert first.endswith("1")


def test_printed_numbers_require_a_complete_unique_key():
    from bs4 import BeautifulSoup

    from paper_fetch.providers._arxiv_authors import arxiv_byline

    def fields(number):
        rows = [
            "Alex Doe<sup class='ltx_sup'>1</sup>",
            "Chris Yu<sup class='ltx_sup'>2</sup>",
            "<sup class='ltx_sup'>1</sup>North",
            f"<sup class='ltx_sup'>{number}</sup>South",
        ]
        cards = "".join(
            f'<span class="ltx_creator ltx_role_author"><span class="ltx_personname">{row}</span></span>'
            for row in rows
        )
        article = BeautifulSoup(
            f'<article><div class="ltx_authors">{cards}</div></article>', "lxml"
        ).article
        return arxiv_byline(
            article,
            "https://arxiv.org/html/2401.00001v1",
            catalogue_authors=["Alex Doe", "Chris Yu"],
        )

    assert [u["text"] for u in fields("2")["affiliations"]] == ["North", "South"]
    for number in ("1", "3"):
        assert not fields(number).get("affiliations")

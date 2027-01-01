"""Small source fragments for Elsevier rendering and navigation contracts."""

import re

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.markdown_render.sections import render_source_sections
from paper_fetch.extraction.source_ledger import html_document, mark_paths
from paper_fetch.models.builders import article_from_markdown
from paper_fetch.models.render import render_provider_preview
from paper_fetch.models.schema import Reference
from paper_fetch.providers import _elsevier_html as html
from tests.support.elsevier_routes import build_elsevier_article
from tests.support.html_fragment import render_fragment


def render(source, *, navigation=False):
    soup = BeautifulSoup(source, "lxml")
    url = "https://www.sciencedirect.com/article/one"
    with html_document("elsevier", source, url) as sources:
        mark_paths(soup)
        html._prepare_dom(soup, url)
        if navigation:
            html._prepare_navigation(soup.body, soup, [])
        html._prepare_figures(soup.body)
        sections = render_source_sections(soup.body, source_url=url)
        md = render_provider_preview(sections, resolve=sources.registry.render)
        return md, sources.registry


def test_display_figure_math_caption_blocks_and_placeholder():
    md, _ = render("""<span class="display"><figure id="fig1"><img src="a.jpg"/>
    <span class="captions"><p>Figure 1. A <math><mi>x</mi></math> measurement.</p>
    <div>Fuente: Original.</div></span></figure></span>
    <figure><img src="b.jpg" alt="Unlabelled Image"><span class="captions">Unlabelled Image</span></figure>""")
    assert "measurement." in md and "$x$" in md
    assert "measurement.\n\nFuente:" in md
    assert "Unlabelled Image" not in md
    assert md.count("![") == 2


def test_equation_label_comes_only_from_source_and_native_image_is_registered():
    md, registry = render("""<span class="display"><span class="formula" id="eq0010">
    <math><mi>x</mi></math></span></span>
    <span class="display"><span class="formula" id="eq0020"><span class="label">(7)</span>
    <math><mi>y</mi></math></span></span>
    <span class="display"><span class="formula"><img src="equation.png"></span></span>""")
    assert "Equation 10" not in md and "Equation 20" not in md
    assert "(7)" in md and "equation.png" in md
    (formula,) = [obj for obj in registry.objects.values() if obj.kind == "formula"]
    assert formula.formula_source == "native_image"
    assert formula.label is None
    assert md.count("https://www.sciencedirect.com/article/equation.png") == 1


def test_real_paragraph_ids_underline_and_topics_keep_prose_together():
    md, _ = render("""<div id="p0030">The <u>same</u> sentence has
    <a class="topic-link" href="/topics/science/temperature">temperature</a> data.
    See the <a href="https://data.example/topics/temperature">dataset</a>
    and <a href="/topics/science/protocol">protocol</a>.</div>""")
    assert md.strip() == (
        "The same sentence has temperature data. "
        "See the [dataset](https://data.example/topics/temperature) "
        "and [protocol](https://www.sciencedirect.com/topics/science/protocol)."
    )


def test_nested_list_table_has_the_same_content_through_the_shared_reader():
    source = """<section><h2>Results</h2><ul><li><div><table>
    <tr><th>A</th></tr><tr><td>x<br>y<sub>2</sub> <a href="https://example.org/">source</a>
    <math><mi>z</mi></math></td></tr></table></div></li></ul></section>"""
    md, _ = render(source)
    assert "x<br>y<sub>2</sub>" in md
    assert "[source](https://example.org/)" in md and "$z$" in md
    lines = render_fragment(BeautifulSoup(source, "lxml").body).splitlines()
    assert "x<br>y" in "\n".join(lines)


@pytest.mark.parametrize(
    "body", ["Writer. Source.", "Writer. Source. https://doi.org/10.1000/test"]
)
def test_reference_doi_once_before_annotation(body):
    xml = f"""<article><body><section><para>Content.</para></section></body>
    <bibliography><bib-reference id="bib1"><label>Writer, 2024</label><reference>
    <doi>10.1000/test</doi></reference><source-text>{body}</source-text></bib-reference></bibliography></article>"""
    article = build_elsevier_article(xml.encode())
    (ref,) = article.references
    assert ref.label == "Writer, 2024" and ref.doi == "10.1000/test"
    output = article.to_ai_markdown(include_refs="all", max_tokens="full_text")
    assert 'id="elsevier-bib1"' in output and "Writer." in output
    from markdown_it import MarkdownIt

    document = BeautifulSoup(
        MarkdownIt("commonmark", {"html": True}).render(output), "lxml"
    )
    assert document.get_text().count("10.1000/test") == 1
    assert len(document.select('a[href="https://doi.org/10.1000/test"]')) == 1
    assert document.get_text().count("Writer, 2024") == 1


def test_navigation_section_and_list_object_ownership_and_table_target():
    md, _ = render(
        """<section id="sec1"><h2>Results</h2><p>See <a href="#fig1">Fig. 1</a>,
    <a href="#eq1">equation</a>, <a href="#note1">note</a> and <a href="#inline1">inline</a>.</p>
    <ul><li>Item<figure id="fig1"><img src="one.jpg"><figcaption>Caption.</figcaption></figure>
    <span class="display" id="eq1"><span class="formula"><math><mi>x</mi></math></span></span></li></ul>
    <table><tr><td id="inline1">Cell</td></tr></table><p id="note1">A note.</p></section>""",
        navigation=True,
    )
    assert md.index("## Results") < md.index('id="elsevier-sec1"')
    assert md.index("- Item") < md.index('id="elsevier-fig1"') < md.index("Caption.")
    assert md.index("Caption.") < md.index('id="elsevier-eq1"') < md.index("$$")
    assert 'id="elsevier-inline1"' in md and "[inline](#elsevier-inline1)" in md
    targets = re.findall(r'<a id="([^"]+)"></a>', md)
    assert len(targets) == len(set(targets))
    for key in re.findall(r"\]\(#([^\s)]+)\)", md):
        assert targets.count(key) == 1


def test_finalizer_skips_literals_external_links_and_removes_unretained_targets():
    md, _ = render(
        """<p><a href="#missing">lost</a> <a href="#one">kept</a></p>
        <p id="one">Text.</p><p id="one">Again.</p>
        <p><code>[literal](#elsevier-missing)</code></p>
        <span class="formula"><script type="math/tex">[a](#elsevier-missing)</script></span>
        <p><a href="https://example.org/#elsevier-missing">external</a></p>""",
        navigation=True,
    )
    assert md.startswith("lost [kept](#elsevier-one)")
    assert md.count('id="elsevier-one"') == 1
    assert chr(96) + "[literal](#elsevier-missing)" + chr(96) in md
    assert "[a](#elsevier-missing)" in md
    assert "[external](https://example.org/#elsevier-missing)" in md


@pytest.mark.parametrize("refs", ["all", "none", "top1"])
@pytest.mark.parametrize("budget", ["full_text", 500, 90, 10])
def test_final_article_navigation_respects_reference_selection_and_budget(refs, budget):
    article = build_elsevier_article(b"""<article><body><section><section-title>Results</section-title>
    <para>See <cross-ref refid="ref1">first</cross-ref> and <cross-ref refid="ref2">second</cross-ref>.</para></section></body>
    <bibliography><bib-reference id="ref1"><label>1</label><textref>First source.</textref></bib-reference>
    <bib-reference id="ref2"><label>2</label><textref>Second source.</textref></bib-reference></bibliography>
    </article>""")
    md = article.to_ai_markdown(include_refs=refs, max_tokens=budget)
    if budget == "full_text":
        assert ("[second](#elsevier-ref2)" in md) == (refs == "all")
        assert ("[first](#elsevier-ref1)" in md) == (refs != "none")
    for key in re.findall(r"\]\(#([^\s)]+)\)", md):
        assert md.count(f'id="{key}"') == 1


def test_xml_article_notes_keep_source_labels_and_table_notes_stay_out():

    from paper_fetch.providers._article_markdown_elsevier_document import (
        build_article_structure,
    )

    xml = b"""<article><head><footnote id="f1"><label>1</label><note-para>Permanent address.</note-para></footnote></head>
    <body><sections><section><section-title>Results</section-title><para>Observations.</para></section></sections>
    <table><table-footnote><label>a</label><note-para>Table only.</note-para></table-footnote></table>
    <article-footnote><label>*</label><note-para>Special issue.</note-para></article-footnote></body></article>"""
    structure = build_article_structure(
        metadata={"title": "Test"},
        xml_body=xml,
    )
    notes = "\n".join(
        section.text
        for section in structure.body_sections
        if section.kind == "back_matter"
    )
    assert "1 " in notes and "Permanent address." in notes
    assert "* Special issue." in notes and "Table only." not in notes


@pytest.mark.parametrize("budget", [32, 40, 48, 56, "full_text"])
def test_budget_drops_incomplete_or_orphan_generated_anchors(budget):
    article = build_elsevier_article(b"""<article><body><section><section-title>Findings</section-title>
    <para>See <cross-ref refid="cut">later</cross-ref>.</para>
    <para id="cut">Retained observation with a lengthy result which must be selected together with its anchor.</para>
    </section></body></article>""")
    md = article.to_ai_markdown(max_tokens=budget)
    assert ('<a id="elsevier-cut"></a>' in md) == ("Retained observation" in md)
    assert ("[later](#elsevier-cut)" in md) == ("Retained observation" in md)
    assert '<a id="elsevier-cut' not in md.replace('<a id="elsevier-cut"></a>', "")


def test_explicit_numeric_source_label_keeps_one_list_item():
    from tests.support.markdown_lists import inline_text, markdown_tree

    md, _ = render(
        '<ul><li><span class="list-label">1)</span><span class="list-content"><p>First step.</p></span></li></ul>'
    )
    tree = markdown_tree(md)
    assert len([n for n in tree.walk() if n.type == "list_item"]) == 1
    assert md.startswith(r"- 1\) First step.")
    assert inline_text(tree).strip() == "1) First step."


def test_pdf_never_enters_provider_finalizer(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("PDF entered HTML/XML navigation")

    monkeypatch.setattr(
        "paper_fetch.models.render_map.RenderMap.keep_local_targets", fail
    )
    article = article_from_markdown(
        source="elsevier_pdf",
        metadata={"title": "Article"},
        doi="10.1000/one",
        markdown_text="Exact converter output.",
    )
    assert "Exact converter output." in article.to_ai_markdown()


def test_bibliography_aliases_use_source_keys_instead_of_position():
    from paper_fetch.extraction.markdown_render.sections import render_source_sections

    soup = BeautifulSoup(
        """<article><div id="body"><p>See <a href="#bb0040">prior</a>,
    <a href="#ref-id-bb0040">alias</a> and <a href="#bb0005">unknown</a>.</p></div>
    <div id="references"><ol class="references"><li><span class="label"><a id="ref-id-bb0040">Writer, 2024</a></span>
    <span class="reference" id="rf0005">A. Writer. A source.</span></li></ol></div></article>""",
        "lxml",
    )
    mark_paths(soup)
    refs = html._references(soup)
    html._prepare_navigation(soup.select_one("#body"), soup, refs)
    (body,) = render_source_sections(soup.select_one("#body"))
    md = render_provider_preview([body], references=[Reference(**ref) for ref in refs])
    assert "[prior](#elsevier-rf0005)" in md
    assert "[alias](#elsevier-rf0005)" in md
    assert "unknown." in md and "#elsevier-bb0005" not in md


def test_xml_navigation_keeps_nested_formula_and_article_note_targets():

    from paper_fetch.providers._article_markdown_elsevier_document import (
        build_article_structure,
    )

    xml = b"""<article><body><section id="s1"><section-title>Results</section-title>
    <para>See <cross-ref refid="eq1">equation</cross-ref> and <cross-ref refid="fn1">note</cross-ref>.</para>
    <display><formula id="eq1"><tex-math>x=1</tex-math></formula></display></section></body>
    <footnote id="fn1"><label>1</label><note-para>Source note.</note-para></footnote></article>"""
    structure = build_article_structure(
        metadata={"title": "Test"},
        xml_body=xml,
    )
    md = render_provider_preview(structure.body_sections)
    assert "[equation](#elsevier-eq1)" in md and "[note](#elsevier-fn1)" in md
    assert md.count('id="elsevier-eq1"') == md.count('id="elsevier-fn1"') == 1


def test_section_containing_only_subsections_keeps_its_target():
    md, _ = render(
        """<p><a href="#parent">parent</a></p><section id="parent"><h2>Parent</h2>
        <section><h3>Child</h3><p>Content.</p></section></section>""",
        navigation=True,
    )
    assert "[parent](#elsevier-parent)" in md
    assert 'id="elsevier-parent"' in md


@pytest.mark.parametrize("profile", ["all", "body", "none"])
def test_navigation_respects_omitted_supplementary_sections(profile):
    source = """<article><h2>Results</h2><p>See the <a href="#supp">attachment</a>.</p>
    <section id="supp" data-paper-fetch-section-kind="supplementary"><h2>Supplementary materials</h2>
    <p><a href="https://example.org/source.zip">Source attachment</a></p></section></article>"""
    url = "https://www.sciencedirect.com/article/one"
    soup = BeautifulSoup(source, "lxml")
    with html_document("elsevier", source, url) as sources:
        mark_paths(soup)
        html._prepare_navigation(soup.article, soup, [])
        article = article_from_markdown(
            source="elsevier_html",
            metadata={"title": "Article"},
            doi="10.1000/one",
            markdown_text="",
            registry=sources.registry,
            body_sections=render_source_sections(soup.article, source_url=url),
        )
    md = article.to_ai_markdown(asset_profile=profile)
    assert ("[attachment](#elsevier-supp)" in md) == (profile == "all")
    assert ('id="elsevier-supp"' in md) == (profile == "all")

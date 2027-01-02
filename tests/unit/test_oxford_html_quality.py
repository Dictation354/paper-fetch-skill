"""Small structural cases for Oxford and its shared HTML renderers."""

import pytest
from bs4 import BeautifulSoup, Comment

from paper_fetch.extraction.html.inline import render_html_inline_node
from paper_fetch.extraction.markdown_render.formulas import (
    normalize_tex_formula_text,
)
from paper_fetch.extraction.rich_text import read_inline
from paper_fetch.formula.convert import normalize_latex
from paper_fetch.models.segments import inline_text
from paper_fetch.providers._oxfordacademic_html import extract_markdown
from tests.support.html_fragment import render_fragment
from tests.support.oxford_html import build_oxford_html_article

URL = "https://academic.oup.com/journal/article/1/2/example/3"


def extract(html):
    return extract_markdown(html, URL, metadata={}, asset_profile="none")


def test_toolbar_removed_before_nested_list_rendering_and_prose_retained():
    result = extract("""<article>
      <div class="toolbar-wrap"><ul id="Toolbar"><li>PDF</li>
      <li>Cite<div id="getCitation"><p>Citation popup</p></div></li></ul></div>
      <div class="js-citation-modal">Detached citation popup</div>
      <ul id="ShareDrop"><li>Share popup</li></ul>
      <h2>Results</h2><div class="toolbar-wrap"><p>Share PDF results and Cite evidence.</p></div>
      </article>""")
    assert result.markdown_text == "## Results\n\nShare PDF results and Cite evidence."


def test_comments_ignored_in_containers_blocks_and_inline_nodes():
    soup = BeautifulSoup(
        """<article><!-- container-template -->
        <p>Before <!-- block-template --><span>and <!-- inline-template -->after</span>.</p>
        </article>""",
        "lxml",
    )
    lines = render_fragment(soup.article).splitlines()
    assert "\n".join(lines).strip() == "Before and after."
    assert render_html_inline_node(Comment("template")) == ""


def test_supplementary_links_resolve_relative_urls_without_downloading():
    result = extract("""<article><p>Body</p></article>
      <div class="dataSuppLink"><a href="../suppl_file/data.docx">Supplementary data</a> - docx file</div>
      <div class="dataSuppLink"><a href="../suppl_file/data.docx">Supplementary data</a> - docx file</div>""")
    assert (
        result.markdown_text.count(
            "[Supplementary data](https://academic.oup.com/journal/article/1/2/suppl_file/data.docx)"
        )
        == 2
    )
    assert result.extracted_assets == []


def test_standalone_oxford_download_control_requires_a_local_file_link():
    from paper_fetch.providers.oxfordacademic import OxfordAcademicClient
    from tests.support.oxford_html import build_oxford_html_payload

    payload = build_oxford_html_payload(
        '<article><h2>Results</h2><p><a href="/ordinary.zip">Data</a></p>'
        '<div class="dataSuppLink"><a href="/official.zip">Data</a></div>'
        '<div class="dataSuppLink"><a href="https://other.test/external.zip">Data</a></div>'
        "</article>",
        URL,
    )
    article = OxfordAcademicClient(None, {}).to_article_model({}, payload)
    assert [a.original_url for a in article.assets if a.kind == "supplementary"] == [
        "https://academic.oup.com/official.zip"
    ]


def test_download_slide_control_retains_original_image_asset_only():
    original = "https://oup.silverchair-cdn.com/journal/paperf1.jpeg"
    result = extract_markdown(
        f'<article><h2>Results</h2><figure id="f1">'
        '<img src="https://oup.silverchair-cdn.com/journal/m_paperf1.jpeg">'
        "<figcaption>Figure 1. Source caption.</figcaption>"
        f'<a href="/DownloadFile/DownloadImage.aspx?image={original}">Download slide</a>'
        "</figure></article>",
        URL,
        metadata={},
        asset_profile="all",
    )
    assert len(result.extracted_assets) == 1
    asset = result.extracted_assets[0]
    assert (asset.get("full_size_url") or asset["url"]) == original
    assert "Download slide" not in result.markdown_text


def test_structured_abstract_preserves_inline_format_language_and_paragraphs():
    html = r"""<article><section class="abstract" lang="en"><h2>Abstract</h2>
      <p>CO<sub>2</sub> and m<sup>2</sup>, <span class="inline-formula">|$x_i$|</span>.</p>
      <p>Second paragraph.</p><p>Second paragraph.</p></section>
      <h2>Results</h2><p>Body text.</p></article>"""
    result = extract(html)
    block = result.abstract_sections[0]
    assert block.language == "en" and block.source_order == 0
    assert block.source_selector
    assert (
        block.text
        == "CO<sub>2</sub> and m<sup>2</sup>, $x_i$.\n\nSecond paragraph.\n\nSecond paragraph."
    )
    article = build_oxford_html_article(html, URL)
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="none", max_tokens="full_text"
    )
    assert block.text in markdown
    assert markdown.count("CO<sub>2</sub>") == 1


@pytest.mark.parametrize("inside_card", [False, True])
def test_author_footnotes_use_explicit_target_ids(inside_card):
    note = '<div class="footnote" content-id="afn1"><div class="footnote-content">Equal contribution.</div></div>'
    html = f"""<article><div class="info-card-author">
      <div class="info-card-name">Ada One<span class="info-card-footnote"><a data-open="afn1">*</a></span></div>
      {note if inside_card else ""}</div>
      <div class="info-card-author"><div class="info-card-name">Bo Two<span class="info-card-footnote"><a href="#afn1">*</a></span></div></div>
      {"" if inside_card else note}
      <div class="footnote" content-id="afn2"><div class="footnote-content">Unlinked note.</div></div>
      <p>Body</p></article>"""
    markdown = extract(html).markdown_text
    assert markdown.count("Ada One, Bo Two: Equal contribution.") == 1
    assert "Unlinked note." in markdown
    assert "Two: Unlinked" not in markdown


def test_reference_dois_repaired_only_from_links_and_distinct_dois_survive():
    result = extract("""<article><div class="ref-list"><div class="ref">
      <span class="label">1.</span><div class="mixed-citation">
      Author. Title. 2023; 50, doi: 10. 1029/2023ABC.
      <a href="https://doi.org/10.1029/2023ABC">10.1029/2023ABC</a>
      Other <a href="https://doi.org/10.1029/2023ABC2">10.1029/2023ABC2</a>.
      Unlinked 10. 1234/example.</div></div></div></article>""")
    reference = result.metadata["references"][0]
    assert reference["label"] == "1."
    from tests.support.markdown_presentation import visible_markdown

    assert visible_markdown(reference["raw"]).count("10.1029/2023ABC") == 2
    assert reference["raw"].count("](https://doi.org/10.1029/2023ABC2)") == 1
    assert reference["canonical_doi"] == "10.1029/2023abc"
    assert "10.1029/2023ABC2" in reference["raw"]
    assert "10. 1234/example" in reference["raw"]
    assert "10. 1029" not in reference["raw"]


def test_figure_caption_preserves_distinct_nodes_and_keeps_labels_and_subcaptions():
    html = """<article><figure><figcaption>Figure 1. Same caption.</figcaption>
      <div class="caption">Same caption.</div><div class="fig-caption">Figure 2. Same caption.</div>
      <div class="caption">(a) Subpanel text.</div></figure>
      <figure><figcaption>Figure 3. Same caption.</figcaption></figure></article>"""
    result = extract(html)
    expected = [
        "**Figure 1.** Same caption.",
        "Same caption.",
        "**Figure 2.** Same caption.",
        "(a) Subpanel text.",
        "**Figure 3.** Same caption.",
    ]
    assert result.markdown_text.split("\n\n") == expected
    assert [section.text for section in result.body_sections] == ["\n\n".join(expected)]


@pytest.mark.parametrize("operator", [r"\sum", r"\prod", r"\int", r"\bigcup"])
def test_source_mathop_is_preserved_and_normalization_is_idempotent(operator):
    raw = rf"\mathop \mathop {operator} \limits_{{i=1}}^n x_i"
    normalized = normalize_latex(raw)
    assert normalized == raw
    assert normalize_latex(normalized) == normalized
    custom = r"\mathop{\mathrm{arg\,max}}_{x} f(x)"
    assert normalize_latex(custom) == custom


def test_tex_wrappers_and_equation_environment_preserve_mathematical_pipes():
    wrapped = r"|$|x| + \left|y\right|$|"
    assert normalize_tex_formula_text(wrapped) == wrapped
    result = extract(
        f'<article><p>Value <span class="inline-formula">{wrapped}\u2060</span>.</p></article>'
    )
    assert result.markdown_text == r"Value $|x| + \left|y\right|$."
    soup = BeautifulSoup(
        r"""<div class="disp-formula"><div class="mathjax-tex">
      $$\begin{equation}\mathop \sum_{i=1}^n |x_i|\end{equation}$$
      </div></div>""",
        "lxml",
    )
    result = inline_text(read_inline(soup.div))
    assert (
        result
        == "$$\n" + r"\begin{equation}\mathop \sum_{i=1}^n |x_i|\end{equation}" + "\n$$"
    )


def test_source_sections_survive_model_round_trip_and_filters():
    from paper_fetch.models.codec import article_from_payload

    html = """<article><section id="parent"><h2>References</h2><p>Download slide</p>
    <div class="metrics-study"><section><h3>Article metrics</h3><p>Before.</p></section>
    <p>Parent continuation.</p></div>
    <section><h3>Article metrics</h3><blockquote>Study result.</blockquote></section>
    <section class="abstract" lang="fr"><h2>Résumé</h2><p>Identique.</p></section>
    <section class="abstract" lang="en"><h2>Abstract</h2><p>Identique.</p></section>
    <p><a href="/research">Download Citation</a></p>
    <div class="ref-list"><div class="ref"><div class="mixed-citation">Author, <a href="/r">Open access</a>.
    <div class="citation-links"><a href="/search">Google Scholar</a></div></div>
    <p>Correction beside citation.</p></div><p>Separate reference note.</p></div></section></article>"""
    article = build_oxford_html_article(html, URL)
    restored = article_from_payload(article.to_dict())
    assert restored.sections == article.sections
    abstracts = [s for s in restored.sections if s.kind == "abstract"]
    assert [(s.language, s.text) for s in abstracts] == [
        ("fr", "Identique."),
        ("en", "Identique."),
    ]
    assert (
        len(
            {
                s.source_selector
                for s in restored.sections
                if s.heading == "Article metrics"
            }
        )
        == 2
    )
    assert (
        restored.references[0].raw
        == "1. Author, [Open access](https://academic.oup.com/r)."
    )
    markdown = restored.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    expected = [
        "## References",
        "Download slide",
        "### Article metrics",
        "Before.",
        "Parent continuation.",
        "### Article metrics",
        "> Study result.",
        "## Résumé",
        "Identique.",
        "## Abstract",
        "Identique.",
        "[Download Citation](https://academic.oup.com/research)",
        "Correction beside citation.",
        "Separate reference note.",
    ]
    pos = 0
    for text in expected:
        pos = markdown.index(text, pos) + len(text)
    assert "Google Scholar" not in markdown
    assert markdown.count("Identique.") == 2


def test_partial_body_preserves_public_sections_only_after_pdf_failure(monkeypatch):
    from unittest.mock import Mock

    from paper_fetch.http import HttpTransport
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers.base import ProviderFailure
    from paper_fetch.providers.oxfordacademic import (
        OxfordAcademicArticleAttempt,
        OxfordAcademicClient,
    )

    html = (
        '<div class="article-body"><div class="widget-ArticleFulltext"><h2 class="abstract-title">Abstract</h2>'
        '<section class="abstract" lang="en"><p>Public abstract.</p></section>'
        '<h2 class="backsection-title">Funding</h2><p>'
        + "Long grant statement. " * 150
        + "</p></div></div>"
    )
    client = OxfordAcademicClient(HttpTransport(), {})
    meta = {"doi": "10.1093/example", "title": "Example"}
    attempt = OxfordAcademicArticleAttempt(meta["doi"], URL, URL, html, 200, {}, meta)
    monkeypatch.setattr(client, "_fetch_article_attempt", lambda *_: attempt)
    fallback = Mock(side_effect=ProviderFailure("no_result", "No public PDF"))
    monkeypatch.setattr(client, "_fetch_pdf_payload", fallback)
    result = client.fetch_raw_fulltext(meta["doi"], meta)
    fallback.assert_called_once()
    article = article_from_payload(client.to_article_model(meta, result).to_dict())
    assert not article.quality.has_fulltext
    assert article.quality.content_kind == "abstract_only"
    assert [(s.heading, s.kind) for s in article.sections] == [
        ("Abstract", "abstract"),
        ("Funding", "back_matter"),
    ]
    md = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert md.count("Long grant statement.") == 150


def test_inline_table_and_viewer_keep_distinct_cells_and_notes_from_both():
    html = """<article><div class="table-wrap"><div class="table-overflow">
    <table><tr><th>Panel</th></tr><tr><td>Author value.</td></tr></table></div>
    <div class="table-modal"><table><tr><td>Viewer copy.</td></tr></table><p>Publisher table correction.</p></div>
    <div class="table-wrap-foot"><p><a href="/methods">Download slide</a></p></div></div>
    <div class="table-wrap"><div class="table-modal"><table><tr><th>Only source</th></tr>
    <tr><td>Second value.</td></tr></table></div></div></article>"""
    md = build_oxford_html_article(html, URL).to_ai_markdown(max_tokens="full_text")
    for text in (
        "Author value.",
        "Publisher table correction.",
        "[Download slide](https://academic.oup.com/methods)",
        "Second value.",
    ):
        assert md.count(text) == 1
    assert md.count("Viewer copy.") == 1


def test_reused_images_and_attachment_urls_keep_each_source_object():
    from paper_fetch.providers.oxfordacademic import OxfordAcademicClient
    from tests.support.oxford_html import build_oxford_html_payload

    figure = '<figure><img src="https://example.org/f.png"><figcaption>Figure 1. Identical caption.</figcaption></figure>'
    attachment = (
        '<div class="dataSuppLink"><a href="/suppl_file/m.zip">Materials</a></div>'
    )
    html = f"<article><section><h2>First</h2>{figure}</section><section><h2>Next</h2>{figure}</section>{attachment}{attachment}</article>"
    payload = build_oxford_html_payload(html, URL)
    article = OxfordAcademicClient(None, {}).to_article_model({}, payload)
    assert [asset.kind for asset in article.assets] == [
        "figure",
        "figure",
        "supplementary",
        "supplementary",
    ]
    assert len({asset.anchor_key for asset in article.assets}) == 4
    md = article.to_ai_markdown(max_tokens="full_text", asset_profile="all")
    assert md.count("Identical caption.") == 2
    assert md.count("](https://example.org/f.png)") == 2
    assert md.count("[Materials](https://academic.oup.com/suppl_file/m.zip)") == 2


def test_duplicate_popup_grid_keeps_only_one_body_and_both_distinct_notes():
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import segment_text

    grid = "<table><tr><th>Temperature</th></tr><tr><td>−3.6 °C</td></tr></table>"
    html = f"""<article><div class="table-wrap">
    <div class="table-overflow">{grid}</div>
    <div class="table-modal">{grid}
    <div class="table-note"><p>Recorded at dawn.</p></div></div>
    <div class="table-wrap-foot"><p>Measured in shade.</p></div>
    </div></article>"""
    article = article_from_payload(build_oxford_html_article(html, URL).to_dict())
    (obj,) = [o for o in article.object_registry.objects.values() if o.kind == "table"]
    assert len(obj.parts) == 1
    notes = ["Recorded at dawn.", "Measured in shade."]
    assert [segment_text(n) for n in obj.notes] == notes
    markdown = article.to_ai_markdown(max_tokens="full_text")
    assert all(markdown.count(value) == 1 for value in ("−3.6 °C", *notes))
    assert (
        markdown.index("−3.6 °C") < markdown.index(notes[0]) < markdown.index(notes[1])
    )


@pytest.mark.parametrize(
    "names,assigned",
    [
        (["Ada One", "Bo Two"], True),
        (["Ada One", "Bo Two", "Ada One"], False),
        ([], False),
    ],
)
def test_author_note_needs_two_unambiguous_cards(names, assigned):
    """Constructed variants of the Oxford full-text author note."""
    cards = "".join(
        f"""<span class="al-author-name"><div class="al-author-info-wrap">
        <div class="info-card-author"><div class="name-role-wrap">
        <div class="info-card-name">{name}</div></div></div></div></span>"""
        for name in names
    )
    statement = "Ada One and Bo Two contributed equally to this work."
    html = f"""<article><div class="widget-ArticleTopInfo">
      <div class="wi-authors">{cards}</div></div>
      <div id="ContentTab"><h2 class="authorNotes-section-title" id="authorNotesSectionTitle">Author notes</h2>
      <div class="footnote" content-id="FN1"><div class="footnote-content">
      <p class="footnote-compatibility">{statement}</p></div></div></div></article>"""
    article = build_oxford_html_article(html, URL)
    authors = article.metadata.author_records
    assert [person.display_name for person in authors] == names
    [record] = article.metadata.contributions
    assert record.author_ids == ([a.author_id for a in authors] if assigned else [])
    assert all(a.equal_contribution is (True if assigned else None) for a in authors)
    assert article.to_ai_markdown(max_tokens="full_text").count(statement) == 1


@pytest.mark.parametrize("wrapper", ['div class="widget-ArticleFulltext"', "article"])
def test_footnote_title_is_not_the_first_note_target(wrapper):
    """Constructed full-text and bare article variants without table-note anchors."""
    from paper_fetch.models.segments import Link, walk_content

    html = f"""<{wrapper}><h2>Results</h2><p class="chapter-para">Target
    <a class="xref" reveal-id="fn1" data-open="fn1">1</a>.</p>
    <h2 id="notes" class="backfootnotegroup-title">Footnotes</h2>
    <div class="footnote" content-id="fn1"><p>First.</p></div>
    <div class="footnote" content-id="fn2"><p>Second.</p></div></{wrapper.split()[0]}>"""
    article = build_oxford_html_article(html, URL)
    body, notes = article.sections
    [link] = [x for x in walk_content(body.segments) if isinstance(x, Link)]
    assert link.target_ids == ("fn1",) and not link.destination
    assert notes.heading == "Footnotes" and notes.kind == "back_matter"
    assert notes.text == "First.\n\nSecond."
    assert "#notes" not in article.to_ai_markdown(max_tokens="full_text")


def test_display_tex_without_outer_dollars_keeps_label_and_trailing_prose():
    """Constructed block-child-p with an explicit display formula and tail."""
    from paper_fetch.models.segments import MathInline, walk_content

    expression = r"\begin{equation}x^2\end{equation}"
    html = f"""<article><h2>Method</h2><div class="block-child-p">Before.
    <div class="formula-wrap"><div class="disp-formula" id="jumplink-e1">
    <div class="tex-math display-math">{expression}</div></div>
    <span class="label title-label">1</span></div>After.</div></article>"""
    [section] = build_oxford_html_article(html, URL).sections
    [formula] = [x for x in walk_content(section.segments) if isinstance(x, MathInline)]
    assert formula.display and formula.latex == expression
    assert section.text == f"Before.\n\n$$\n{expression}\n$$\n\n1\n\nAfter."


@pytest.mark.parametrize(
    "viewer_tex,code,parts",
    [
        (r"|x|+\text{a  b}", True, 1),
        (r"|y|+\text{a  b}", True, 2),
        (r"|x|+\text{a b}", True, 2),
        (r"|x|+\text{a  b}", False, 2),
    ],
)
def test_oxford_table_tex_pipes_are_local_to_the_formula(viewer_tex, code, parts):
    """Constructed paired grids with distinct notes, TeX and unit styles."""
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import (
        MathInline,
        Styled,
        segment_text,
        walk_content,
    )
    from tests.support.verification.observations import _same_grid

    value = r"|x|+\text{a  b}"
    unit = "<monospace>km</monospace>" if code else "km"
    html = f"""<article><h2>Results</h2><p>Left | right.</p>
    <div class="table-wrap"><div class="table-wrap-title" id="tbl1" data-id="tbl1">
    <span class="label">Table 1.</span></div>
    <div class="table-overflow"><table><tr><th>Distance</th></tr>
    <tr><td>left | <span class="inline-formula">|${value}$|</span> | <span class="monospace">km</span></td></tr></table></div>
    <div class="table-modal"><table><tr><th>Distance</th></tr><tr><td>left | <inline-formula><tex-math notation="LaTeX">${viewer_tex}$</tex-math></inline-formula> | {unit}</td></tr></table>
    <div class="table-note"><p>Viewer only.</p></div></div>
    <div class="table-wrap-foot"><p>Printed note.</p></div></div></article>"""
    main, popup = BeautifulSoup(html, "lxml").select("table")
    assert _same_grid(main, popup) is (parts == 1)
    article = article_from_payload(build_oxford_html_article(html, URL).to_dict())
    [table] = article.object_registry.objects.values()
    assert table.kind == "table" and len(table.parts) == parts
    for i, part in enumerate(table.parts):
        [header], [measurement] = [row for group in part.groups for row in group.rows]
        assert header.tag == "th" and measurement.tag == "td"
        fields = list(walk_content(measurement.content))
        [formula] = [v for v in fields if isinstance(v, MathInline)]
        assert not formula.display and formula.latex == (value, viewer_tex)[i]
        styles = [v.style for v in fields if isinstance(v, Styled)]
        assert styles == (["code"] if not i or code else [])
    assert [segment_text(n) for n in table.notes] == ["Viewer only.", "Printed note."]
    markdown = article.to_ai_markdown(max_tokens="full_text")
    assert "Left | right." in markdown
    assert markdown.count(r"left \| $") == markdown.count(r"$ \| ") == parts
    assert markdown.count("Printed note.") == markdown.count("Viewer only.") == 1


def test_oxford_styled_monospace_survives_table_viewer_reconciliation():
    html = """<article><h2>Results</h2><p>Measurements.</p>
    <div class="table-wrap"><div class="table-wrap-title" id="tbl1" data-id="tbl1">
    <span class="label">Table 1.</span></div>
    <div class="table-overflow"><table><tr><td><span class="monospace">x<sup>2</sup></span></td></tr></table></div>
    <div class="table-modal"><table><tr><td><monospace>x<sup>2</sup></monospace></td></tr></table></div>
    </div></article>"""
    article = build_oxford_html_article(html, URL)
    [table] = article.object_registry.objects.values()
    assert len(table.parts) == 1
    markdown = article.to_ai_markdown(max_tokens="full_text")
    assert markdown.count("<code>x<sup>2</sup></code>") == 1


def test_oxford_control_titles_do_not_exclude_matching_article_headings():
    """Constructed same-title controls and two real article headings."""
    from tests.support.verification.publisher_regions import publisher_owner

    html = """<div class="article-body"><div id="ContentTab">
    <div class="widget-ArticleFulltext"><h2>Comments</h2><p>One.</p>
    <h2>Astrophysics Data System</h2><p>Two.</p></div>
    <div class="comments"><div class="widget-UserCommentBody">
    <div class="comment-body__title"><h2>Comments</h2></div>
    <div class="comment-body__entry"><div class="comment-body__text"><p>One.</p></div></div>
    </div></div></div></div>
    <div class="page-column--right"><div class="widget-AstrophysicsDataSystem">
    <h2>Astrophysics Data System</h2></div></div>"""
    nodes = BeautifulSoup(html, "lxml").select("h2, p")
    assert [publisher_owner(n, "oxfordacademic") for n in nodes] == [
        "prose",
        "prose",
        "prose",
        "prose",
        "publisher_controls",
        "publisher_controls",
        "publisher_controls",
    ]
    assert (
        extract(html).markdown_text
        == "## Comments\n\nOne.\n\n## Astrophysics Data System\n\nTwo."
    )


def test_abstract_only_fallback_preserves_structured_and_graphical_siblings():
    """Constructed legacy div.title and graphical abstract without an article wrapper."""
    html = """<header>Menu</header><div role="doc-abstract" data-title="Summary">
    <div class="sec"><div class="title">Background</div><p>First.</p></div></div>
    <section class="abstract graphicalAbstract"><div class="fig-section" data-id="ga1">
    <div class="graphic-wrap"><figure><img src="/pic.jpg"><figcaption class="graphic-bottom">
    <div class="label fig-label">Visual summary</div></figcaption></figure></div></div>
    </section><p>Outside the abstract.</p>"""
    article = build_oxford_html_article(html, URL)
    main, child, graphic = article.sections
    assert main.kind == child.kind == graphic.kind == "abstract"
    assert main.heading == "Summary" and child.heading == "Background"
    assert child.parent_id == main.section_id and child.text == "First."
    assert not graphic.heading and graphic.parent_id is None
    [figure] = article.object_registry.objects.values()
    assert figure.region == "abstract" and figure.section_id == graphic.section_id
    markdown = article.to_ai_markdown(max_tokens="full_text")
    assert markdown.count("Visual summary") == 1
    assert "Outside the abstract" not in markdown and "Menu" not in markdown


def test_literal_dollar_text_is_distinct_from_table_tex():
    """Constructed equal text with only one explicit formula field."""
    from paper_fetch.models.segments import MathInline, walk_content
    from tests.support.verification.observations import _same_grid

    html = """<article><div class="table-wrap">
    <div class="table-overflow"><table><tr><td>
    <span class="inline-formula">|$x$|</span></td></tr></table></div>
    <div class="table-modal"><table><tr><td>$x$</td></tr></table></div>
    </div></article>"""
    original, viewer = BeautifulSoup(html, "lxml").select("table")
    assert not _same_grid(original, viewer)
    article = build_oxford_html_article(html, URL)
    [table] = article.object_registry.objects.values()
    formula, literal = table.parts
    assert [
        v.latex
        for v in walk_content(formula.groups[0].rows[0][0].content)
        if isinstance(v, MathInline)
    ] == ["x"]
    assert not any(
        isinstance(v, MathInline)
        for v in walk_content(literal.groups[0].rows[0][0].content)
    )


def test_mixed_monospace_preserves_nested_styles_and_literal_whitespace():
    from paper_fetch.extraction.source_ledger import editable_html

    source = editable_html(
        "<code>  a &amp; &lt; <em>x<sup>2</sup></em>  <strong>b</strong>_\t</code>",
    ).code
    [code] = read_inline(source)
    assert code.children[0].value == "  a & < "
    assert code.children[1].children[1].style == "sup"
    assert code.children[2].value == "  "
    text = inline_text((code,))
    assert (
        text
        == "<code>  a &amp; &lt; <em>x<sup>2</sup></em>  <strong>b</strong>&#95;\t</code>"
    )
    assert render_html_inline_node(source) == text
    assert (
        inline_text(read_inline(BeautifulSoup("<code>a  b</code>", "lxml").code))
        == "`a  b`"
    )


def test_formula_under_an_ordinary_section_id_is_not_a_figure():
    from paper_fetch.extraction.html.formula_rules import looks_like_formula_image

    for container in ('section id="data-files"', 'div data-content-id="a-f4"'):
        soup = BeautifulSoup(
            f'<{container}><img alt="Equation 1" src="/a.png">', "lxml"
        )
        assert looks_like_formula_image(soup.img, noise_profile="oxfordacademic")


@pytest.mark.parametrize("citation", ["One, Alice", "One, Alex"])
def test_oxford_complete_cards_and_citation_authors_must_agree(citation):
    html = f"""<head><meta name="citation_author" content="{citation}"></head>
    <article><div class="widget-ArticleTopInfo"><div class="wi-authors">
    <span class="al-author-name"><div class="al-author-info-wrap">
    <div class="info-card-author"><div class="name-role-wrap">
    <div class="info-card-name">Alice One</div></div></div></div></span>
    </div></div><div id="ContentTab"><p>Text.</p></div></article>"""
    result = extract_markdown(html, URL, metadata={"authors": ["A. One"]})
    assert result.metadata["authors"] == (
        ["Alice One"] if citation == "One, Alice" else ["A. One", "One, Alex"]
    )

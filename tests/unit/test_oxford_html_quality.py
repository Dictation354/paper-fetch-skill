"""Small structural cases for Oxford and its shared HTML renderers."""

import pytest
from bs4 import BeautifulSoup, Comment

from paper_fetch.extraction.html.inline import render_html_inline_node
from paper_fetch.extraction.markdown_render.formulas import (
    normalize_tex_formula_text,
    render_html_formula_container,
)
from paper_fetch.extraction.markdown_render.sections import (
    render_clean_text_from_html,
    render_container_markdown,
    render_figure_markdown,
)
from paper_fetch.formula.convert import normalize_latex
from paper_fetch.providers._oxfordacademic_html import extract_markdown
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
    lines = []
    render_container_markdown(soup.article, lines, level=2)
    assert "\n".join(lines).strip() == "Before and after."
    assert render_clean_text_from_html(Comment("template")) == ""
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
    assert block["language"] == "en" and block["order"] == 0
    assert block["source_selector"]
    assert (
        block["text"]
        == "CO<sub>2</sub> and m<sup>2</sup>, $x_i$.\n\nSecond paragraph.\n\nSecond paragraph."
    )
    article = build_oxford_html_article(html, URL)
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="none", max_tokens="full_text"
    )
    assert block["text"] in markdown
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
    assert reference["raw"].count("10.1029/2023ABC") == 2  # two distinct DOIs
    assert "10.1029/2023ABC2" in reference["raw"]
    assert "10. 1234/example" in reference["raw"]
    assert "10. 1029" not in reference["raw"]


def test_figure_caption_dedup_is_local_and_keeps_labels_and_subcaptions():
    soup = BeautifulSoup(
        """<article><figure><figcaption>Figure 1. Same caption.</figcaption>
      <div class="caption">Same caption.</div><div class="fig-caption">Figure 2. Same caption.</div>
      <div class="caption">(a) Subpanel text.</div></figure>
      <figure><figcaption>Figure 3. Same caption.</figcaption></figure></article>""",
        "lxml",
    )
    lines = []
    for figure in soup.find_all("figure"):
        render_figure_markdown(figure, lines)
    markdown = "\n".join(lines)
    assert markdown.count("Same caption.") == 3
    for number in (1, 2, 3):
        assert f"**Figure {number}.** Same caption." in markdown
    assert "(a) Subpanel text." in markdown


@pytest.mark.parametrize("operator", [r"\sum", r"\prod", r"\int", r"\bigcup"])
def test_source_mathop_is_preserved_and_normalization_is_idempotent(operator):
    raw = rf"\mathop \mathop {operator} \limits_{{i=1}}^n x_i"
    normalized = normalize_latex(raw)
    assert normalized == raw
    assert normalize_latex(normalized) == normalized
    custom = r"\mathop{\mathrm{arg\,max}}_{x} f(x)"
    assert normalize_latex(custom) == custom


def test_tex_wrappers_and_equation_environment_preserve_mathematical_pipes():
    assert (
        normalize_tex_formula_text(r"|$|x| + \left|y\right|$|⁠")
        == r"$|x| + \left|y\right|$"
    )
    soup = BeautifulSoup(
        r"""<div class="disp-formula"><div class="mathjax-tex">
      $$\begin{equation}\mathop \sum_{i=1}^n |x_i|\end{equation}$$
      </div></div>""",
        "lxml",
    )
    result = render_html_formula_container(soup.div)
    assert (
        result
        == "\n\n$$\n"
        + r"\begin{equation}\mathop \sum_{i=1}^n |x_i|\end{equation}"
        + "\n$$\n\n"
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

"""Small figure-caption ownership and article-heading scenarios."""

from collections import Counter

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.html.signals import HtmlExtractionFailure
from paper_fetch.models.markdown import iter_markdown_images
from paper_fetch.providers import _annualreviews_html as annual


def test_caption_formulas_are_inline_and_legitimate_reuse_is_preserved():
    source = "https://www.annualreviews.org/article"
    formula = "https://www.annualreviews.org/eq-shared.gif"
    html = "<article id=itemFullTextId><h2>Results</h2>"
    for index in (1, 2):
        html += f'''<div class="figure" id="f{index}">
<div class="caption">Figure {index} Before <img class="inline-equation" src="{formula}">
between <img class="inline-equation" src="{formula}"> after.</div>
<div class="image"><a class="media-link" href="/shared.gif"><img src="/preview.gif"></a></div>
</div>'''
    html += f'<p>Body reuse <img class="inline-equation" src="{formula}"> ends.</p></article>'
    html = html.replace(
        "</article>",
        "<p>"
        + "The experiment compared two different scenarios. " * 12
        + "</p></article>",
    )
    markdown, extraction = annual.extract_markdown(html, source)
    counts = Counter(i.url for i in iter_markdown_images(markdown))
    assert counts[formula] == 5  # two in each caption, one in prose
    assert counts["https://www.annualreviews.org/shared.gif"] == 2
    for index in (1, 2):
        caption = next(
            line
            for line in markdown.splitlines()
            if line.startswith(f"**Figure {index}.**")
        )
        assert caption.count(f"![Formula]({formula})") == 2
        assert (
            caption.index("Before") < caption.index(formula) < caption.index("between")
        )
    assert [
        (a["anchor_key"], a["url"])
        for a in extraction["extracted_assets"]
        if a["kind"] == "figure"
    ] == [
        ("#f1:image-1", "https://www.annualreviews.org/shared.gif"),
        ("#f2:image-1", "https://www.annualreviews.org/shared.gif"),
    ]
    formulas = [a for a in extraction["extracted_assets"] if a["kind"] == "formula"]
    assert len({a["anchor_key"] for a in formulas}) == 5


def test_table_label_is_bold_and_only_article_backmatter_modals_are_promoted():
    soup = BeautifulSoup(
        """<article id=itemFullTextId><h2>Results</h2><h3>Comparison</h3>
<div class="table-caption-container" id="t1"><h5 class="table-label">Table 1</h5><p>Measurements.</p></div>
<div class="table-container"><table class="html-fulltext-inline-table"><tr><th>Value</th></tr><tr><td>7</td></tr></table></div>
<div id="viewGlossaryPopup"><div class="modal-header"><h4 class="modal-title">TERMS AND DEFINITIONS</h4></div><p>Term definition.</p></div>
<div id="viewFootnotePopup"><div class="modal-header"><h4 class="modal-title">FOOTNOTES</h4></div><p>Note text.</p></div>
<section><h4>Scientific detail</h4><p>Nested content.</p></section></article>""",
        "lxml",
    )
    soup.article.append(soup.new_tag("p"))
    soup.article.contents[-1].string = (
        "The experiment compared two different scenarios. " * 12
    )
    markdown, _ = annual.extract_markdown(
        str(soup), "https://www.annualreviews.org/article"
    )
    assert "**Table 1**" in markdown and "# Table 1" not in markdown
    assert (
        markdown.index("**Table 1**")
        < markdown.index("Measurements.")
        < markdown.index("| Value")
    )
    assert "## TERMS AND DEFINITIONS\n" in markdown
    assert "## FOOTNOTES\n" in markdown
    assert soup.select_one("section h4").get_text() == "Scientific detail"
    assert "Scientific detail" in markdown
    assert "Term definition." in markdown and "Note text." in markdown


def test_source_sections_retain_same_names_controls_and_bibliography_notes():
    source = "https://www.annualreviews.org/content/journals/10.1146/example"
    repeated = "Google Scholar and Article Metrics were independent variables."
    body = "The experiment compared two independent measurements. " * 12
    html = f"""<div id="abstract_content"><div class="articleabstract" lang="es"><h2>Resumen</h2><p>Igual.</p></div></div>
    <div id="itemFullTextId"><div class="articleSection article-abstract" lang="en"><h2>Abstract</h2><p>Equal.</p></div>
    <section id="study"><h2>Go to section...</h2><p>{repeated}</p>
    <section id="sub"><h3>Go to section...</h3><p>Crossref</p></section><div><p>{repeated}</p></div>
    <div class="sectionDivider"><div class="menuButton">Go to section...</div><p>Note beside a menu.</p></div>
    <p>{body}</p><p><a href="/study.ppt">Download as PowerPoint in the trial</a></p></section>
    <div id="article-level-0-back"><div class="articleSection"><ol><li class="refbody">
    <span class="reference-article-title"><a href="/study">Google Scholar</a></span><span class="js-references"><a href="/search">Find in database</a></span></li></ol>
    <p>References were independently reviewed.</p></div></div></div>"""
    markdown, extraction = annual.extract_markdown(html, source)
    assert "Find in database" not in markdown
    assert markdown.count("Go to section...") == 2
    assert [x["language"] for x in extraction["abstract_sections"]] == ["es", "en"]
    assert [
        (x["text"], x["source_selector"])
        for x in extraction["body_sections"]
        if repeated in x["text"]
    ][0] == (repeated, "#study > h2:nth-of-type(1)")
    assert markdown.count(repeated) == 2
    assert (
        markdown.index(repeated)
        < markdown.index("### Go to section...")
        < markdown.rindex(repeated)
    )
    assert markdown.index("Note beside a menu.") < markdown.index(
        "References were independently reviewed."
    )
    assert (
        "[Google Scholar](https://www.annualreviews.org/study)"
        in extraction["references"][0]["raw"]
    )
    assert (
        "[Download as PowerPoint in the trial](https://www.annualreviews.org/study.ppt)"
        in markdown
    )


def test_preview_with_full_bibliography_and_supplement_cannot_supply_body_evidence():
    html = (
        """<div id="abstract_content"><div class="articleabstract"><h2>Abstract</h2><p>Study.</p></div></div>
    <div id="html_fulltext"><div class="itemFullTextLoading"><p>Full text loading...</p></div></div>
    <div id="referenceContainer"><ol><li class="refbody">A published study.</li></ol></div>
    <div id="supplementary_data_contents"><p>"""
        + ("Detailed supplemental data. " * 100)
        + "</p></div>"
    )
    with pytest.raises(HtmlExtractionFailure) as exc:
        annual.extract_markdown(html, "https://www.annualreviews.org/article")
    markdown, payload = exc.value.partial_extraction
    assert payload["availability_diagnostics"]["accepted"] is False
    assert payload["abstract_sections"][0]["text"] == "Study."
    assert payload["references"][0]["raw"] == "1. A published study."
    assert (
        "Detailed supplemental data." in markdown
        and "Full text loading" not in markdown
    )


def test_reference_tab_survives_without_a_main_article_or_abstract():
    html = '<div id="referenceContainer"><ol><li class="refbody">A published study.</li></ol></div>'
    with pytest.raises(HtmlExtractionFailure) as exc:
        annual.extract_markdown(html, "https://www.annualreviews.org/article")
    _, payload = exc.value.partial_extraction
    assert payload["container_selector"] == "#referenceContainer"
    assert payload["references"][0]["raw"] == "1. A published study."
    assert not payload["availability_diagnostics"]["accepted"]

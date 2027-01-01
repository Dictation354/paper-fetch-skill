"""Small publisher object-link scenarios; captured articles belong in golden."""

import pytest

from paper_fetch.models.builders import article_from_markdown
from paper_fetch.providers._mdpi_markdown import extract_markdown as extract_mdpi
from paper_fetch.providers.atypon_browser_workflow import (
    extract_atypon_browser_workflow_markdown,
)

_MDPI_PROSE = (
    "<p>"
    + "The experiment measured the effect across independent observations. " * 20
    + "</p>"
)


@pytest.mark.parametrize("include_refs", ["all", "top1", "none"])
@pytest.mark.parametrize("provider", ["mdpi", "science"])
def test_retained_reference_keeps_source_identity_when_references_filtered(
    provider, include_refs
):
    if provider == "mdpi":
        source = "https://www.mdpi.com/2227-7390/11/3/657"
        html = (
            '<div class="html-article-content"><h2>Results</h2>'
            '<p>Note: [<a href="#B2">2</a>].</p>'
            + _MDPI_PROSE
            + '<ol id="html-references_list"><li id="B2" data-content="2.">Dataset Beta.</li></ol></div>'
        )
        markdown, extraction = extract_mdpi(html, source, metadata={"title": "Example"})
        target = "B2"
    else:
        source = "https://www.science.org/doi/10.1126/science.example"
        html = (
            '<article><section id="bodymatter"><h2>Results</h2>'
            '<p>Data: (<a href="#R2" role="doc-biblioref"><i>2</i></a>).</p>'
            + _MDPI_PROSE
            + '</section><section id="bibliography"><div class="biblioentry">'
            '<div class="label">2</div><div class="citations" id="R2">'
            '<div class="citation-content">Dataset Beta.</div></div></div></section></article>'
        )
        markdown, extraction = extract_atypon_browser_workflow_markdown(
            html, source, "science", metadata={"title": "Example"}
        )
        target = "R2"
    article = article_from_markdown(
        source="mdpi_html" if provider == "mdpi" else "science",
        doi="10.1234/example",
        metadata={
            "title": "Example",
            "references": [{"raw": "1. Alpha."}, {"raw": "2. Dataset Beta."}],
        },
        markdown_text=markdown,
        body_sections=extraction["body_sections"],
    )
    rendered = article.to_ai_markdown(include_refs=include_refs)
    assert f"]({source}#{target})" in rendered
    assert f"](#{target})" not in rendered
    assert ("2. Dataset Beta." in rendered) == (include_refs == "all")


@pytest.mark.parametrize(
    "source_url", ["https://www.mdpi.com/article?view=full#old", ""]
)
def test_mdpi_popup_links_target_their_visible_owner_in_the_article(source_url):
    tables = (("table-A4", "popup-A4"), ("appendix-beta", "dialog-two"))
    fragments = []
    for owner, popup in tables:
        fragments.append(
            f'<p>See <a href="#{popup}">{owner}</a>.</p>'
            f'<div class="html-table-wrap" id="{owner}">'
            f'<a href="#{popup}"></a></div>'
            f'<div id="{popup}" class="html-table_show">'
            "<table><tr><td>Definition</td></tr></table></div>"
        )
    html = (
        '<div class="html-article-content"><h2>Results</h2>'
        + _MDPI_PROSE
        + "".join(fragments)
        + '<p><a href="#missing">unknown</a></p></div>'
    )
    markdown, _ = extract_mdpi(html, source_url, metadata={"title": "Example"})
    for owner, popup in tables:
        expected = (
            f"[{owner}](https://www.mdpi.com/article?view=full#{owner})"
            if source_url
            else owner
        )
        assert f"See {expected}." in markdown
        assert f"](#{popup})" not in markdown
    assert "[unknown](#missing)" in markdown


def test_known_nonreference_anchor_and_external_link_keep_their_own_targets():
    html = (
        '<article><section id="bodymatter"><h2>Results</h2>'
        '<p id="R2">Not a bibliography entry</p>'
        '<p><a href="#R2">2</a> <a href="https://elsewhere.example/#R2">other</a>'
        ' <a href="#missing">unknown</a></p>' + _MDPI_PROSE + "</section></article>"
    )
    actual, extraction = extract_atypon_browser_workflow_markdown(
        html,
        "https://www.science.org/article",
        "science",
        metadata={"title": "Example"},
    )
    assert not extraction.get("references")
    assert "[2](https://www.science.org/article#R2)" in actual
    assert "[other](https://elsewhere.example/#R2)" in actual
    assert "[unknown](#missing)" in actual


def test_source_image_is_not_a_reference_link():
    from bs4 import BeautifulSoup

    from paper_fetch.extraction.html.object_links import prepare_retained_object_links

    soup = BeautifulSoup(
        '<div id="R2"></div><a href="#R2">2</a>'
        '<a href="https://elsewhere.example/#R2">other</a>'
        '<a href="#absent">unknown</a><img alt="2" src="#R2">',
        "html.parser",
    )
    prepare_retained_object_links(soup, "https://www.science.org/article")
    assert [link["href"] for link in soup.find_all("a")] == [
        "https://www.science.org/article#R2",
        "https://elsewhere.example/#R2",
        "#absent",
    ]
    assert soup.img["src"] == "#R2"

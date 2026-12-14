"""Small publisher object-link scenarios; captured articles belong in golden."""

import pytest

from paper_fetch.models.builders import article_from_markdown
from paper_fetch.providers._mdpi_markdown import extract_markdown as extract_mdpi
from paper_fetch.providers._science_html import finalize_extraction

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
        markdown, _ = extract_mdpi(html, source, metadata={"title": "Example"})
        target = "B2"
    else:
        source = "https://www.science.org/doi/10.1126/science.example"
        html = '<div class="citations" id="R2"><div class="citation-content">Dataset Beta.</div></div>'
        markdown, _ = finalize_extraction(
            html, source, "## Results\n\nData: ([*2*](#R2)).", {}
        )
        target = "R2"
    article = article_from_markdown(
        source=provider,
        doi="10.1234/example",
        metadata={
            "title": "Example",
            "references": [{"raw": "1. Alpha."}, {"raw": "2. Dataset Beta."}],
        },
        markdown_text=markdown,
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


def test_unrelated_ids_and_external_links_are_not_rewritten():
    html = '<div id="R2">Not a bibliography entry</div>'
    markdown = "[2](#R2) [other](https://elsewhere.example/#R2) ![2](#R2)"
    actual, _ = finalize_extraction(
        html, "https://www.science.org/article", markdown, {}
    )
    assert actual == markdown

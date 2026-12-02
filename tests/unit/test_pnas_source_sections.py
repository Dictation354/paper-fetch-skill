"""PNAS core-body, bibliography and contributor boundary variants."""

import pytest

from paper_fetch.extraction.html.signals import HtmlExtractionFailure
from paper_fetch.providers.atypon_browser_workflow.markdown import (
    extract_atypon_browser_workflow_markdown,
)


def extract(body):
    return extract_atypon_browser_workflow_markdown(
        "<article><h1>Source boundaries</h1>" + body + "</article>",
        "https://www.pnas.org/doi/full/10.1073/example",
        "pnas",
        metadata={"doi": "10.1073/example"},
    )


def test_scoped_ui_nested_sections_and_duplicate_references():
    prose = (
        "The protocol records one observation per sample and reviews the confidence intervals. "
        * 4
    )
    dup = '<div class="biblioentry"><div class="label">1</div><div class="citation"><div class="citation-content">Download metrics (2001).</div><div class="external-links"><a href="/search">Search index</a></div></div></div>'
    md, payload = extract(
        '<div id="abstracts"><section role="doc-abstract" lang="es"><h2>Resumen</h2><p>La investigación.</p></section></div>'
        '<section id="bodymatter"><div><p>Opening source line.</p></div>'
        '<section><h2>Permissions</h2><p class="signup-alert-ad-methods">Sign up for PNAS alerts</p>'
        '<div class="signup-alert-ad"><h3>Publisher signup</h3></div>'
        "<div><section><h3>Metrics</h3><p>One occurrence.</p></section></div>"
        '<p>One occurrence.</p><section class="core-data-availability"><h3>Data</h3><p>Archived.</p></section>'
        f"<p>{prose}</p></section><p>Closing source line.</p></section>"
        f'<section id="bibliography"><h2>References</h2>{dup}<p>Independent note.</p>{dup}</section>'
    )
    assert "Publisher signup" not in md and "Search index" not in md
    assert md.count("One occurrence.") == 2
    assert "Sign up for PNAS alerts" in md
    assert (
        md.index("Opening source line")
        < md.index("## Permissions")
        < md.index("### Metrics")
    )
    assert (
        md.index("Archived.")
        < md.index(prose.strip())
        < md.index("Closing source line")
    )
    assert md.index("Closing source line") < md.index("Independent note.")
    assert [a["raw"] for a in payload["references"]] == ["Download metrics (2001)."] * 2
    assert [s["language"] for s in payload["abstract_sections"]] == ["es"]
    assert any(
        s["kind"] == "body" and prose.strip() in s["text"]
        for s in payload["body_sections"]
    )


def test_supplement_and_notes_cannot_supply_main_body():
    with pytest.raises(HtmlExtractionFailure) as failure:
        extract(
            '<section id="abstract"><h2>Abstract</h2><p>A summary.</p></section>'
            '<section id="bodymatter"><section class="core-data-availability"><p>'
            + ("Repository record and catalog access. " * 140)
            + '</p></section></section><section id="backmatter"><p>'
            + ("Notes in the appendix. " * 100)
            + "</p></section>"
        )
    md, payload = failure.value.partial_extraction
    assert "A summary." in md and "Repository record" in md
    assert not payload["availability_diagnostics"]["accepted"]


def test_asset_discovery_uses_raw_content_and_attachment_regions():
    from bs4 import BeautifulSoup

    from paper_fetch.providers.atypon_browser_workflow.asset_scopes import (
        extract_browser_workflow_asset_html_scopes,
    )

    html = """
    <article><section id="bodymatter"><p>Text.</p>
    <figure id="panel"><img src="/plot.jpg"></figure>
    <div class="signup-alert-ad"><img src="/logo.png"></div></section>
    <section id="backmatter"><section class="core-supplementary-materials">
    <div class="core-link"><a href="/appendix.pdf" download>Download</a></div></section></section>
    <aside><a href="/unrelated.pdf">Similar article</a></aside></article>
    """
    body, supplements = extract_browser_workflow_asset_html_scopes(
        html, "https://www.pnas.org/doi/full/example", "pnas"
    )
    assert [i["src"] for i in BeautifulSoup(body, "lxml").select("img")] == [
        "/plot.jpg"
    ]
    assert [a["href"] for a in BeautifulSoup(supplements, "lxml").select("a")] == [
        "/appendix.pdf"
    ]


def test_distinct_figure_sources_can_share_a_heading_caption_and_image():
    figure = '<div class="figure-wrap"><header><div class="label">Fig. 1.</div></header><button class="figure-pop-btn" data-open="viewer">Open in Viewer</button><figure class="graphic" id="{identity}"><img src="/same.jpg"><figcaption>A repeated caption.</figcaption></figure></div>'
    prose = (
        "Participants recorded all observations from the experiment and retained an independent log. "
        * 4
    )
    md, info = extract(
        '<section id="bodymatter"><div><h2>Results</h2><p>'
        + prose
        + "</p>"
        + figure.format(identity="fig01")
        + "<section><h3>Metrics</h3><blockquote>First quote.</blockquote></section>"
        + "<div><section><h3>Metrics</h3><ul><li>Second point.</li></ul>"
        + figure.format(identity="fig02")
        + "</section></div><p>Conclusion.</p></div></section>"
    )
    assert [item["dom_id"] for item in info["rendered_figure_captions"]] == [
        "fig01",
        "fig02",
    ]
    assert (
        md.count("### Metrics")
        == md.count("A repeated caption.")
        == md.count("https://www.pnas.org/same.jpg")
        == 2
    )
    assert "Open in Viewer" not in md
    assert (
        md.index("First quote.") < md.index("Second point.") < md.index("Conclusion.")
    )


def test_legacy_abstract_section_is_retained_for_fallback():
    with pytest.raises(HtmlExtractionFailure) as error:
        extract("<section><h2>Abstract</h2><p>Source summary.</p></section>")
    _, info = error.value.partial_extraction
    assert info["abstract_sections"][0]["text"] == "Source summary."
    assert not info["body_sections"]


@pytest.mark.parametrize("body_scope", [True, False])
def test_table_asset_requires_an_owned_table_and_keeps_real_images(body_scope):
    from paper_fetch.providers._pnas_html import scoped_asset_extractor
    from paper_fetch.providers.atypon_browser_workflow.asset_scopes import (
        extract_browser_workflow_asset_html_scopes,
    )

    url = "https://www.pnas.org/doi/full/example"
    figures = """
    <figure class="table" id="tab"><figcaption>Table 1. Counts</figcaption>
    <table><tr><th>Value</th></tr><tr><td>42</td></tr></table><p>Source note.</p></figure>
    <figure class="table" id="tab2"><figcaption>Table 2. Panel</figcaption>
    <table><tr><td><img src="/cell.png"></td></tr></table></figure>
    <figure class="table" id="image"><img src="/positive.png"><figcaption>Figure</figcaption></figure>
    <figure class="table" id="caption"><figcaption>Caption only</figcaption></figure>
    """
    body = f'<section id="bodymatter">{figures}</section>' if body_scope else figures
    scope, _ = extract_browser_workflow_asset_html_scopes(
        f"<article>{body}</article>", url, "pnas"
    )
    assets = scoped_asset_extractor(scope, url, asset_profile="body")
    assert [(a["dom_id"], a["url"]) for a in assets] == [
        ("tab2", "https://www.pnas.org/cell.png"),
        ("image", "https://www.pnas.org/positive.png"),
        ("caption", ""),
    ]
    md, _ = extract(
        '<section id="bodymatter"><p>'
        + "Measurements were recorded independently. " * 20
        + "</p>"
        + figures
        + "</section>"
    )
    assert "Table 1. Counts" in md and "| 42" in md and "Source note." in md
    assert "https://www.pnas.org/cell.png" in md

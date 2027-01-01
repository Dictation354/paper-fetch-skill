"""PNAS core-body, bibliography and contributor boundary variants."""

import pytest

from paper_fetch.extraction.html.signals import HtmlExtractionFailure
from paper_fetch.http import HttpTransport
from paper_fetch.models.codec import article_from_payload, model_to_payload
from paper_fetch.providers.atypon_browser_workflow.markdown import (
    extract_atypon_browser_workflow_markdown,
)
from paper_fetch.providers.pnas import PnasClient
from tests.support.browser_assets import browser_payload, fragment_assets


def extract(body):
    return extract_atypon_browser_workflow_markdown(
        "<article><h1>Source boundaries</h1>" + body + "</article>",
        "https://www.pnas.org/doi/full/10.1073/example",
        "pnas",
        metadata={"doi": "10.1073/example"},
    )


def test_original_keyword_spacing_across_superscript_and_subscript():
    _, payload = extract(
        '<section id="bodymatter"><h2>Methods</h2><p>'
        + "We observed isotopes in ice cores across the four seasons. " * 8
        + '</p></section><div id="tab-information"><section property="keywords"><ol>'
        '<li><a alt="Search on this keyword"><sup>13</sup>CH<sub>4</sub></a></li>'
        '<li><a alt="Search on this keyword">CH<sub>3</sub>D</a></li>'
        '<li><a alt="Search on this keyword">methane source budget</a></li>'
        "</ol></section></div>"
    )
    assert payload["keywords"] == ["13CH4", "CH3D", "methane source budget"]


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
    assert [a["raw"] for a in payload["references"]] == [
        "1. Download metrics (2001)."
    ] * 2
    assert [s.language for s in payload["abstract_sections"]] == ["es"]
    assert any(
        s.kind == "body" and prose.strip() in s.text for s in payload["body_sections"]
    )


def test_references_take_only_their_own_unambiguous_scholar_doi():
    # 1915921117 r48 has the printed label 49. The adjacent citation,
    # duplicate fields and conflicting explicit targets are variants.
    def entry(label, text, query, resolver=""):
        return f"""
        <div class="biblioentry"><div class="label">{label}</div>
          <div class="citations" id="r{label - 1}"><div class="citation">
            <div class="citation-content">{text}</div><div class="external-links">
              <a href="/servlet/linkout?doi=10.1073/example">Crossref</a>{resolver}
              <div class="core-xlink-google-scholar">
                <a href="https://scholar.google.com/scholar_lookup?{query}">Scholar</a>
              </div>
            </div></div></div></div>"""

    controls = (
        entry(49, "Source title.", "doi=10.1073%2Fpnas.1421533112")
        + entry(50, "Other paper.", "title=Other")
        + entry(51, "Several candidates.", "doi=10.1234/a&amp;doi=10.1234/b")
        + entry(52, "Printed DOI 10.1234/print.", "doi=10.1234/other")
        + entry(
            53,
            "Resolver.",
            "doi=10.1234/other",
            '<a href="https://doi.org/10.1234/link">Crossref</a>',
        )
    )
    _, info = extract(
        '<section id="bodymatter"><p>'
        + "The protocol records one observation for each sample. " * 8
        + f'</p></section><section id="bibliography">{controls}</section>'
    )
    refs = info["references"]
    assert refs[0]["raw"] == "49. Source title."
    assert refs[0]["raw_identifier"] == "10.1073/pnas.1421533112"
    assert [entry["doi"] for entry in refs] == [
        "10.1073/pnas.1421533112",
        None,
        None,
        "10.1234/print",
        "10.1234/link",
    ]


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

    html = """
    <article><section id="bodymatter"><p>Text.</p>
    <figure id="panel"><img src="/plot.jpg"></figure>
    <div class="signup-alert-ad"><img src="/logo.png"></div></section>
    <section id="backmatter"><section class="core-supplementary-materials">
    <div class="core-link"><a href="/appendix.pdf" download>Download</a></div></section></section>
    <aside><a href="/unrelated.pdf">Similar article</a></aside></article>
    """
    rows = fragment_assets(
        "pnas", html, "https://www.pnas.org/doi/full/example", asset_profile="all"
    )
    assert [(r["kind"], r["url"]) for r in rows] == [
        ("figure", "https://www.pnas.org/plot.jpg"),
        ("supplementary", "https://www.pnas.org/appendix.pdf"),
    ]


def test_material_labels_follow_the_local_description_and_preserve_download_text():
    # 2629360123 has nested movie controls. The second link here deliberately
    # points at a description in a different attachment.
    md, info = extract(
        '<section id="bodymatter"><p>'
        + "The wind speed was recorded daily throughout March. " * 10
        + """</p></section>
        <section id="supplementary-materials"><h2>Supporting Information</h2>
          <div class="core-supplementary-material"><div class="core-details">
            <div class="core-description" id="movie"><div class="heading">Movie S1.</div>
              <div>Velocity (m s<sup>−1</sup>).</div></div>
            <div class="core-link"><a download="waves.mp4" aria-describedby="movie"
              href="/waves.mp4"><span class="core-text">Download</span></a></div>
          </div></div>
          <div class="core-supplementary-material">
            <div class="core-description" id="data"><div>Field observations</div></div>
            <div class="core-link"><a download="data.csv" aria-describedby="movie"
              href="/data.csv"><span class="core-text">Download</span></a>
              <a download="data.csv" aria-describedby="data"
              href="/data.csv"><span class="core-text">Source data</span></a></div>
          </div>
        </section>"""
    )
    movie, missing, data = info["extracted_assets"]
    assert movie["heading"] == "Movie S1."
    assert movie["caption"] == "Velocity (m s<sup>−1</sup>)."
    assert missing["heading"] == "Download" and not missing["caption"]
    assert data["heading"] == "Source data" and not data["caption"]
    assert (
        md.index("Movie S1.") < md.index("[waves.mp4]") < md.index("Field observations")
    )
    assert "[Source data]" in md


def test_older_material_list_cannot_assign_one_description_to_two_files():
    cards = """
      <div class="core-supplementary-material">
        <div class="core-description"><div>Field observations</div></div>
        <div class="core-link"><ul>
          <li><a download="first.csv" href="/first.csv">Download</a></li>
          <li><a download="other.csv" href="/other.csv">Download</a></li>
        </ul></div>
      </div>"""
    md, info = extract(
        '<section id="bodymatter"><p>'
        + "The observations were collected at nearby field stations. " * 10
        + f'</p></section><section id="supplementary-materials">{cards}</section>'
    )
    assert [a["heading"] for a in info["extracted_assets"]] == ["Download", "Download"]
    assert (
        md.index("Field observations")
        < md.index("[first.csv]")
        < md.index("[other.csv]")
    )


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
    from paper_fetch.models.segments import ObjectEmbed, walk_content

    entries = [
        node
        for section in info["body_sections"]
        for node in walk_content(section.segments)
        if isinstance(node, ObjectEmbed) and node.role == "caption"
    ]
    assert len(entries) == 2
    assert entries[0].object_id != entries[1].object_id
    assert entries[0].source.node_path != entries[1].source.node_path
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
    assert info["abstract_sections"][0].text == "Source summary."
    assert not info["body_sections"]


@pytest.mark.parametrize("body_scope", [True, False])
def test_table_asset_requires_an_owned_table_and_keeps_real_images(body_scope):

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
    rows = fragment_assets("pnas", f"<article>{body}</article>", url)
    assert [r["url"] for r in rows if r.get("url")] == [
        "https://www.pnas.org/cell.png",
        "https://www.pnas.org/positive.png",
    ]
    assert [r["anchor_key"] for r in rows if r.get("no_binary_required")] == [
        "#tab",
        "#tab2",
        "#caption",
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


# Constructed variants of the three structures in the 1222477110 response.
_GRAPHIC = "/cms/10.1073/pnas.1222477110/asset/abc/assets/graphic/pnas.1222477110i1.gif"
_PAGE = "https://www.pnas.org/doi/full/10.1073/pnas.1222477110"


def _body_images(fragment, page=_PAGE):
    return [
        r
        for r in fragment_assets(
            "pnas",
            f'<article><section id="bodymatter">{fragment}</section></article>',
            page,
        )
        if r.get("url")
    ]


@pytest.mark.parametrize("host", ["pnas.org", "www.pnas.org"])
def test_single_source_graphics_resolve_against_actual_page(host):
    absolute = "https://pnas.org" + _GRAPHIC
    figure = _GRAPHIC.replace("i1.gif", "fig01.jpeg")
    equation = _GRAPHIC.replace("i1.gif", "eq1.jpeg")
    rows = _body_images(
        f'<span role="math"><span class="inline-graphic"><img src="{absolute}"></span></span>'
        f'<figure class="graphic" id="f1"><img src="{figure}"></figure>'
        f'<div class="display-formula"><div role="math"><div class="inner"><img src="{equation}"></div></div></div>',
        _PAGE.replace("www.pnas.org", host),
    )
    assert [a["kind"] for a in rows] == ["formula", "figure", "formula"]
    assert [a["full_size_url"] for a in rows] == [
        absolute,
        f"https://{host}{figure}",
        f"https://{host}{equation}",
    ]
    assert rows[1]["anchor_key"] == "#f1"


@pytest.mark.parametrize(
    "fragment",
    [
        f'<img src="{_GRAPHIC.replace("1222477110", "1222477111")}">',
        f'<img src="https://other.test{_GRAPHIC}">',
        f'<img src="{_GRAPHIC.replace("graphic/", "images/")}">',
        f'<img src="{_GRAPHIC}?size=small">',
        f'<span data-src="/alternative.gif"><img src="{_GRAPHIC}"></span>',
        f'<img class="preview" src="{_GRAPHIC}">',
        f'<img src="{_GRAPHIC}" srcset="/other.gif 2x">',
        f'<img src="{_GRAPHIC}"><img src="/other.gif">',
        f'<picture><source srcset="/other.gif"><img src="{_GRAPHIC}"></picture>',
        f'<a href="/viewer"><img src="{_GRAPHIC}"></a>',
    ],
)
def test_ambiguous_or_foreign_formula_is_not_an_original(fragment):
    rows = _body_images(f'<span role="math">{fragment}</span>')
    assert rows and not any(a.get("full_size_url") for a in rows)


def test_legacy_figure_preserves_original_viewer_and_body_scope():
    url = _GRAPHIC.replace("i1.gif", "fig01.jpeg")
    explicit, viewer, ordinary = _body_images(
        f'<figure class="graphic"><img src="{url}" data-original="/full.jpg"></figure>'
        f'<figure class="graphic"><img src="{url}"><a href="/view">Open in viewer</a></figure>'
        f'<figure><img src="{url}"></figure>'
    )
    assert explicit["full_size_url"] == "https://www.pnas.org/full.jpg"
    assert viewer["figure_page_url"] == "https://www.pnas.org/view"
    assert "full_size_url" not in viewer and "full_size_url" not in ordinary


@pytest.mark.parametrize("body", ['id="bodymatter"', 'class="article__body"'])
def test_movie_controls_and_timeline_do_not_own_the_caption_or_article(body):
    # Reduced variants of 2513381122 and 2505421122, with an author note
    # inside the player wrapper and a normal figure sharing the thumbnail URL.

    prose = (
        "The instrument recorded wave heights for individual satellite tracks. " * 12
    )
    page = f"""<section {body}><h2>Results</h2><p>{prose}</p>
    <div class="figure-wrap"><header><div class="label">Movie S1.</div></header>
    <figure id="sm01"><div role="paragraph"><div class="video-player atypon-player">
    <section class="video-playback"><button>Playback position</button></section>
    <aside class="transcript-panel"><ol class="segments-list">
    <li><button>Seek<img src="/sample.jpg"></button></li></ol>
    <ul class="thumbnails-grid"><li><img src="/timeline.jpg"></li></ul></aside>
    <p>Author transcript describing the observation.</p>
    <a href="/media.mp4">Source animation</a></div></div>
    <figcaption>Visualization of modeled wave heights.</figcaption></figure></div>
    <figure id="fig1"><img src="/sample.jpg"><figcaption>Playback position measured in seconds.</figcaption></figure></section>"""
    md, _ = extract(page)
    assert "Movie S1." in md and "Visualization of modeled wave heights." in md
    assert "Author transcript" in md and "/media.mp4" in md
    assert (
        md.count("Playback position") == 1
        and "Seek" not in md
        and "timeline.jpg" not in md
    )
    images = [
        r
        for r in fragment_assets("pnas", "<article>" + page + "</article>", _PAGE)
        if r.get("url")
    ]
    assert [(a["anchor_key"], a["url"]) for a in images] == [
        ("#fig1", "https://www.pnas.org/sample.jpg")
    ]


def test_single_table_rendition_is_downloadable_without_becoming_an_original():
    from paper_fetch.providers.browser_workflow.assets import (
        _browser_workflow_image_download_candidates,
    )

    url = _GRAPHIC.replace("assets/graphic", "assets/images/medium")

    def candidates(asset):
        return _browser_workflow_image_download_candidates(
            None, asset=asset, user_agent="test", allow_preview=False
        )

    for fragment in [
        f'<figure class="table"><img src="{url}"></figure>',
        f'<p>A <span class="inline-graphic"><img src="{url}"></span> sample.</p>',
        f'<figure class="table"><table><tr><td><span class="inline-graphic"><img src="{url}"></span></td></tr></table></figure>',
        f'<span role="math"><img src="{url}"></span>',
    ]:
        [image] = _body_images(fragment)
        assert candidates(image) == ["https://www.pnas.org" + url]
        assert not image.get("full_size_url")
        legacy = {k: v for k, v in image.items() if k != "download_url"}
        assert not candidates(legacy)
    for fragment in [
        f'<figure><img src="{url}"></figure>',
        f'<figure class="table"><img src="{url}" class="preview"></figure>',
        f'<figure class="table"><a href="/viewer"><img src="{url}"></a></figure>',
    ]:
        [image] = _body_images(fragment)
        assert not candidates(image)


def test_bitmap_and_collapsible_table_have_separate_source_objects(tmp_path):
    import json

    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.schema import RenderOptions
    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.targeted_assets import capture_asset_context
    from paper_fetch.workflow.rendering import build_fetch_envelope

    # Reduced from 2311086121. The cell graphic is a constructed variant.
    prose = (
        "We recorded water temperature across the sampling sites in every season. " * 12
    )
    html = f"""<article><h1>Measurements</h1><section id="bodymatter"><h2>Results</h2>
    <p>{prose}</p>
    <div class="figure-wrap"><header><div class="label">Table 1.</div></header>
    <figure id="t01" class="table"><figcaption>Sampling schedule</figcaption>
    <img src="/large/chart.jpg"><div class="notes">Weekly collections.</div></figure></div>
    <figure class="graphic" id="fig01"><img src="/large/chart.jpg"><figcaption>Comparison</figcaption></figure>
    <div class="figure-wrap"><header><div class="label">Table 2.</div></header>
    <figure id="t02" class="table"><figcaption>Model coefficients</figcaption>
    <div class="collapsible-wrapper"><div class="table-wrap"><table>
    <thead><tr><th>Parameter</th><th>Value</th></tr></thead>
    <tbody><tr><td>AR1</td><td>1.12</td></tr></tbody></table></div></div>
    <div class="collapsible-figure-btn__wrapper"><button class="collapsible-figure-btn" aria-expanded="false" aria-controls="t02">EXPAND FOR MORE</button></div>
    <div class="notes">Model component abbreviations.</div></figure></div>
    <figure class="table" id="t03"><table><tr><td><img src="/cell.png"></td></tr></table></figure>
    </section></article>"""
    content = ProviderContent(
        route_kind="html",
        source_url=_PAGE,
        content_type="text/html",
        body=html.encode(),
    )
    with RuntimeContext(env={}, asset_profile="body") as context:
        client = PnasClient(context.transport, {})
        article = client.to_article_model(
            {"doi": "10.1073/pnas.1222477110"},
            RawFulltextPayload(provider="pnas", content=content),
            context=context,
        )
        capture_asset_context(article, content, provider="pnas")
        restored = article_from_payload(article.to_dict())
        assert restored is not None
        envelope = build_fetch_envelope(
            restored,
            modes={"article", "markdown"},
            render=RenderOptions(asset_profile="body"),
        )
        save_reading_artifacts(tmp_path, envelope=envelope)
    md = (tmp_path / "body.md").read_bytes()
    rows = json.loads((tmp_path / "objects.json").read_text())["objects"]
    assert [row["kind"] for row in rows] == [
        "table",
        "figure",
        "table",
        "table",
        "table_graphic",
    ]
    bitmap, figure, structured, parent, cell = rows
    assert bitmap["label"] == "Table 1." and structured["label"] == "Table 2."
    assert bitmap["object_id"] != figure["object_id"]
    assert (
        cell["parent_object_id"] == parent["object_id"]
        and cell["parent_role"] == "table_cell"
    )
    assert (
        structured["representations"][0]["acquisition_status"] == "no_binary_required"
    )
    [pos] = [o for o in structured["occurrences"] if o["role"] == "table_body"]
    assert b"1.12" in md[pos["start_byte"] : pos["end_byte"]]
    assert b"![Table 1](" in md and b"EXPAND FOR MORE" not in md
    assert (
        md.index(b"Weekly collections.")
        < md.index(b"Model coefficients")
        < md.index(b"Model component abbreviations.")
    )


def test_nested_mathjax_replaces_one_presentation_per_formula():
    from bs4 import BeautifulSoup

    from paper_fetch.extraction.rich_text import read_blocks
    from paper_fetch.models.segments import MathInline, SourceRef, segment_text

    formula = """<span class="core-math"><mjx-container>
    <mjx-math><mjx-utext>μ</mjx-utext></mjx-math>
    <mjx-assistive-mml><mjx-container><mjx-assistive-mml>
    <math><mi>μ</mi></math>
    </mjx-assistive-mml></mjx-container></mjx-assistive-mml>
    </mjx-container></span>"""
    source = BeautifulSoup(f"<p>μ{formula}m {formula}s</p>", "lxml")
    [paragraph] = read_blocks(source.body, SourceRef("primary", "/body[1]", "body"))
    assert segment_text(paragraph) == r"μ$\mu$m $\mu$s"
    math = [item for item in paragraph.content if isinstance(item, MathInline)]
    assert [item.latex for item in math] == [r"\mu", r"\mu"]
    assert math[0].source != math[1].source


def test_table_layout_graphic_requires_sole_content_and_explicit_label():
    html = """<div class="figure-wrap"><header><div class="label">Table 1.</div></header>
    <figure class="table" id="t01"><div class="table-wrap"><table><tbody><tr><td>
    <div role="paragraph"><span class="inline-graphic"><img src="/table.gif"></span></div>
    </td></tr></tbody></table></div></figure></div>"""
    [bitmap] = _body_images(html)
    assert bitmap["kind"] == "table" and bitmap["anchor_key"] == "#t01"
    assert not bitmap.get("parent_role")
    for variant in (
        html.replace("header", "aside"),
        html.replace("</td>", "42</td>"),
        html.replace("</tr>", "<td>2</td></tr>"),
    ):
        [cell] = _body_images(variant)
        assert cell["parent_role"] == "table_cell"


def test_box_alone_keeps_body_scope_and_source_anchor():
    from paper_fetch.extraction.source_ledger import Resource
    from paper_fetch.providers.base import ProviderContent
    from paper_fetch.source_snapshot import SourceInputs
    from paper_fetch.targeted_assets import discover_content_images

    prose = (
        "The protocol records one observation per sample and reviews the confidence intervals. "
        * 8
    )
    body = f"""<section id="bodymatter"><section id="results"><h3>Results</h3><p>{prose}</p>
    <div class="figure-wrap"><header><div class="label">Box 1. Framework</div></header>
    <figure class="boxed-text" data-type="boxed-text" id="core-id-generated">
    <p>Inside box.</p></figure></div><p>After box.</p></section></section>"""
    html = f"<article><h1>Source boundaries</h1>{body}</article>".encode()
    inputs = SourceInputs(primary=html)
    url = "https://www.pnas.org/doi/full/10.1073/example"
    inputs.sources.add(Resource("primary", "html", html, url))
    with inputs.sources.extract("pnas", "10.1073/example", "browser_html"):
        md, payload = extract(body)
    assert md.count("Box 1. Framework") == 1
    parent, box, after = payload["body_sections"][-3:]
    assert box.kind == "floating_box" and box.source_heading_level is None
    assert box.parent_id == after.continuation_of == parent.section_id
    assert box.text == "Inside box." and after.text == "After box."
    content = ProviderContent(
        route_kind="html",
        source_url=url,
        content_type="text/html",
        body=html,
        source_inputs=inputs,
    )
    [obj] = discover_content_images(content, provider="pnas")
    assert obj["kind"] == "box" and obj["no_binary_required"]
    assert obj["source_anchor"] == box.source_selector
    assert (obj["heading"], obj["title"]) == ("Box 1", "Framework")


def test_pnas_display_label_precedes_dom_sequence_and_preserves_links():
    import re

    prose = (
        "The observations were recorded independently for each experimental condition. "
        * 7
    )
    formulas = "".join(
        f'<div class="display-formula" id="{ident}">{label}'
        '<div role="math"><img src="/x.gif"></div></div>'
        for ident, label in (
            ("eqn7", '<div class="label">[5a]</div>'),
            ("eqn8", '<div class="label">[R2]</div>'),
            ("ueqn1", ""),
            ("eqn9", ""),
        )
    )
    md, _ = extract(
        f'<section id="bodymatter"><p>{prose}<a href="#eqn7">5a</a></p>'
        f"{formulas}</section>"
    )
    # Only the first two display formulas carry a visible publisher label.
    from markdown_it import MarkdownIt

    labels = [
        item.content
        for line in MarkdownIt().parse(md)
        for item in line.children or ()
        if item.type == "text" and re.fullmatch(r"\[(?:5a|R2|1|9)\]", item.content)
    ]
    assert labels == ["[5a]", "[R2]"]
    assert "Equation 9" not in md and "Equation 1" not in md
    assert md.count("https://www.pnas.org/x.gif") == 4
    assert "[5a](https://www.pnas.org/doi/full/10.1073/example#eqn7)" in md


def test_collateral_only_deduplicates_the_same_statement_and_target():
    prose = (
        "Methods were evaluated for each group after measuring the relative concentrations in each observational period. "
        * 5
    )
    raw = f"""<section id="bodymatter"><h2>Methods</h2><p>{prose}</p></section>
    <section id="acknowledgments"><h3>Acknowledgments</h3>
        <p>We thank the reviewers.</p><p>Data in <a href="/primary">Project</a>.</p></section>
    <section id="data-availability-1" class="core-data-availability">
        <h3>Data Availability</h3><p>First database.</p></section>
    <section id="data-availability-2" class="core-data-availability">
        <h3>Data Availability</h3><p>Second database.</p></section>
    <aside id="core-collateral-info" class="core-collateral"><section id="tab-information">
        <section class="core-data-availability"><h4>Data Availability</h4><p>First database.</p></section>
        <section class="core-data-availability"><h4>Data Availability</h4><p>Second database.</p>
        <p>Independent entry.</p></section>
        <section class="core-acknowledgments"><h4>Acknowledgments</h4><p>We thank the reviewers.</p>
        <p>Data in <a href="/independent">Project</a>.</p><p>Original contribution.</p></section>
        <section class="core-copyright"><p>Authors released the measurements under a <a href="/terms">custom license</a>.</p></section>
    </section></aside>"""
    md, payload = extract(raw)
    assert md.count("We thank the reviewers.") == 1
    assert md.count("First database.") == md.count("Second database.") == 1
    assert md.count("Independent entry.") == 1
    assert md.count("Original contribution.") == 1
    assert md.index("https://www.pnas.org/primary") < md.index(
        "https://www.pnas.org/independent"
    )
    assert "[custom license](https://www.pnas.org/terms)" in md
    assert any(
        s.kind == "back_matter" and "Original contribution." in s.text
        for s in payload["body_sections"]
    )


def test_pnas_copyright_notice_requires_the_publisher_panel_and_license_link():
    notice = (
        "Copyright © 2023 the Author(s). Published by PNAS. This open access article is distributed under "
        '<a href="https://creativecommons.org/licenses/by/4.0/">Creative Commons Attribution License 4.0 (CC BY)</a>.'
    )
    other = notice.replace("https://creativecommons.org/licenses/by/4.0/", "/terms")
    md, info = extract(
        f'<section id="bodymatter"><p>{notice}</p><p>'
        + "We compared the license statements posted by the authors. " * 8
        + f"""</p></section>
          <aside id="core-collateral-info" class="core-collateral"><section id="tab-information">
            <section class="core-copyright"><p>{notice}</p><p>{other}</p></section>
          </section></aside>"""
    )
    assert md.count("Copyright © 2023") == 2
    assert [
        s.kind for s in info["body_sections"] if "creativecommons.org" in s.text
    ] == ["body"]
    assert [s.kind for s in info["body_sections"] if "pnas.org/terms" in s.text] == [
        "back_matter"
    ]


def test_visible_and_citation_title_keep_their_agreed_punctuation_over_the_resolver():
    url = "https://www.pnas.org/doi/full/10.1073/example"
    title = "A north–south gradient"
    metadata = {"title": "A north-south gradient", "doi": "10.1073/example"}
    prose = (
        "The full distribution was mapped year by year for all monitoring stations. "
        * 7
    )
    html = f"""<meta name="citation_title" content="{title}">
    <article><h1 property="name">{title}</h1>
    <section id="bodymatter"><h2>Results</h2><p>{prose}</p></section></article>"""
    client = PnasClient(HttpTransport(), {})
    raw = browser_payload(client, html, url, dict(metadata))
    article = client.to_article_model(dict(metadata), raw)
    restored = article_from_payload(model_to_payload(article))
    assert restored.metadata.title == title
    assert title in restored.to_ai_markdown(max_tokens="full_text")
    [conflict] = restored.metadata.field_conflicts
    assert conflict["selected"] == title and "h1" in conflict["selected_source"]
    assert (conflict["alternative"], conflict["alternative_source"]) == (
        metadata["title"],
        "resolver.title",
    )


def test_legacy_download_list_evidence_checks_the_file_and_its_own_destination():
    """Constructed controls and counterexamples from the legacy PNAS list layout."""
    from bs4 import BeautifulSoup

    from tests.support.verification.fidelity import Checks
    from tests.support.verification.inline_fidelity import check_content, source_events

    source_url = "https://www.pnas.org/doi/full/10.1073/example"
    target = "/doi/suppl/10.1073/example/suppl_file/a.pdf"
    raw = (
        '<section id="supplementary-materials"><div class="core-supplementary-material">'
        '<div class="core-link"><ul><li>'
        f'<a href="{target}" download="a.pdf">Download</a>'
        "</li></ul></div></div></section>"
    )
    url = "https://www.pnas.org" + target

    def verify(source, label="a.pdf", link=url):
        original = BeautifulSoup(source, "lxml").li
        checks = Checks()
        check_content(
            checks,
            "li",
            "list[0]",
            source_events(original, source_url),
            [("a", link), ("text", label), ("/a", "")],
        )
        return checks.issues

    assert not verify(raw)
    assert verify(raw, label="b.pdf")
    assert verify(raw, link=url.replace("a.pdf", "b.pdf"))
    assert verify(raw.replace('download="a.pdf"', 'download="b.pdf"'))
    assert not verify(raw.replace("Download", "Study protocol"), label="Study protocol")
    assert not verify(raw.replace("core-link", "description"), label="Download")

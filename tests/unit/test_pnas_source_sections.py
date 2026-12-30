"""PNAS core-body, bibliography and contributor boundary variants."""

import pytest

from paper_fetch.extraction.html.signals import HtmlExtractionFailure
from paper_fetch.providers.atypon_browser_workflow.markdown import (
    extract_atypon_browser_workflow_markdown,
)
from paper_fetch.providers.pnas import PnasClient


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

    html = """
    <article><section id="bodymatter"><p>Text.</p>
    <figure id="panel"><img src="/plot.jpg"></figure>
    <div class="signup-alert-ad"><img src="/logo.png"></div></section>
    <section id="backmatter"><section class="core-supplementary-materials">
    <div class="core-link"><a href="/appendix.pdf" download>Download</a></div></section></section>
    <aside><a href="/unrelated.pdf">Similar article</a></aside></article>
    """
    body, supplements = PnasClient.extract_asset_html_scopes(
        html, "https://www.pnas.org/doi/full/example"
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
    scope, _ = PnasClient.extract_asset_html_scopes(f"<article>{body}</article>", url)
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


# Constructed variants of the three structures in the 1222477110 response.
_GRAPHIC = "/cms/10.1073/pnas.1222477110/asset/abc/assets/graphic/pnas.1222477110i1.gif"
_PAGE = "https://www.pnas.org/doi/full/10.1073/pnas.1222477110"


def _body_images(fragment, page=_PAGE):
    from paper_fetch.providers import _pnas_html

    body, _ = PnasClient.extract_asset_html_scopes(
        f'<article><section id="bodymatter">{fragment}</section></article>', page
    )
    return _pnas_html.scoped_asset_extractor(body, page, asset_profile="body")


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
    from paper_fetch.providers import _pnas_html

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
    scope, _ = PnasClient.extract_asset_html_scopes(
        "<article>" + page + "</article>", _PAGE
    )
    images = _pnas_html.scoped_asset_extractor(scope, _PAGE, asset_profile="body")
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
    from paper_fetch.models.codec import envelope_from_payload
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
        capture_asset_context(
            article, content, provider="pnas", client=client, context=context
        )
        envelope = build_fetch_envelope(
            article,
            modes={"article", "markdown"},
            render=RenderOptions(asset_profile="body"),
        )
        save_reading_artifacts(
            tmp_path, envelope=envelope_from_payload(envelope.to_dict())
        )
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

    from paper_fetch.providers.atypon_browser_workflow.formulas import (
        _inline_math_replacement_target,
    )

    formula = """<span class="core-math"><mjx-container>
    <mjx-math><mjx-utext>μ</mjx-utext></mjx-math>
    <mjx-assistive-mml><mjx-container><mjx-assistive-mml>
    <math><mi>μ</mi></math>
    </mjx-assistive-mml></mjx-container></mjx-assistive-mml>
    </mjx-container></span>"""
    source = BeautifulSoup(f"<p>μ{formula}m {formula}s</p>", "lxml")
    for node in source.select("math"):
        _inline_math_replacement_target(node).replace_with("$μ$")
    assert source.p.get_text() == "μ$μ$m $μ$s"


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
    from paper_fetch.providers.base import ProviderContent
    from paper_fetch.targeted_assets import discover_content_images

    prose = (
        "The protocol records one observation per sample and reviews the confidence intervals. "
        * 8
    )
    body = f"""<section id="bodymatter"><section id="results"><h3>Results</h3><p>{prose}</p>
    <div class="figure-wrap"><header><div class="label">Box 1. Framework</div></header>
    <figure class="boxed-text" data-type="boxed-text" id="core-id-generated">
    <p>Inside box.</p></figure></div><p>After box.</p></section></section>"""
    md, payload = extract(body)
    assert md.count("Box 1. Framework") == 1
    parent, box, after = payload["body_sections"][-3:]
    assert box["kind"] == "floating_box" and box["source_heading_level"] is None
    assert box["parent_id"] == after["continuation_of"] == parent["section_id"]
    assert box["text"] == "Inside box." and after["text"] == "After box."
    content = ProviderContent(
        route_kind="html",
        source_url=_PAGE,
        content_type="text/html",
        body=f"<article>{body}</article>".encode(),
    )
    [obj] = discover_content_images(content, provider="pnas")
    assert obj["kind"] == "box" and obj["no_binary_required"]
    assert obj["source_anchor"] == box["source_selector"]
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
    assert re.findall(r"\*\*Equation (.+?)\.\*\*", md) == ["5a", "R2", "9"]
    assert md.count("https://www.pnas.org/x.gif") == 4
    assert "[5a](https://www.pnas.org/doi/full/10.1073/example#eqn7)" in md

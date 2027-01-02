"""P28–P30: image identity and local-asset acceptance boundary contracts."""

import pytest

from paper_fetch.models.schema import FetchEnvelope, Quality
from paper_fetch.providers._arxiv_figures import (
    _match_source_figures_to_html_placeholders,
)
from paper_fetch.providers.arxiv import ArxivClient
from tests.support._paper_fetch_support import RecordingTransport


def test_source_identity_ignores_archive_order_and_allows_legitimate_reuse():
    placeholders = [
        {
            "url": "https://arxiv.org/html/1234.56789v1/images/right.png",
            "caption": caption,
        }
        for caption in ("Figure 1: An image", "Figure 9: Reused image")
    ]
    figures = [
        {"source_path": "wrong.png", "caption": "An image"},
        {"source_path": "images/right.png", "caption": "A different TeX caption"},
    ]
    assert [
        s["source_path"]
        for _, s in _match_source_figures_to_html_placeholders(placeholders, figures)
    ] == ["images/right.png"] * 2


@pytest.mark.parametrize("url", ["", "https://arxiv.org/html/1234.56789v1/missing.png"])
def test_source_identity_does_not_fill_an_unmatched_slot(url):
    assert (
        _match_source_figures_to_html_placeholders(
            [{"url": url, "caption": "Directed graphical model"}],
            [{"source_path": "faces.jpg", "caption": "Nearest neighbours"}],
        )[0][1]
        is None
    )


def test_caption_only_match_must_be_unambiguous():
    assert (
        _match_source_figures_to_html_placeholders(
            [{"caption": "Figure 1: Sample panels"}],
            [
                {"source_path": p, "caption": "Sample panels"}
                for p in ("a.png", "b.png")
            ],
        )[0][1]
        is None
    )


def _html_payload(body):
    client = ArxivClient(RecordingTransport({}), {})
    version = "1234.56789v1"
    payload = client._extract_html_payload(
        {
            "arxiv_id": version,
            "doi": "10.48550/arxiv." + version,
            "title": "Source test",
        },
        ('<article class="ltx_document">' + body + "</article>").encode(),
        "https://arxiv.org/html/" + version,
        "text/html",
    )
    return client, payload


def test_source_alias_is_not_inserted_again_and_other_occurrence_is_retained():
    client, payload = _html_payload(
        '<section><figure id="F1"><img src="shared.png"><figcaption>Figure 1. First</figcaption></figure>'
        '<figure id="F2"><img src="shared.png"><figcaption>Figure 2. Second</figcaption></figure></section>'
    )
    assets = [
        {
            **row,
            "url": "arxiv-source://1234.56789v1/shared.png",
            "original_url": row["url"],
            "source_kind": "arxiv_source",
            "download_tier": "full_size",
        }
        for row in payload.content.extracted_assets
    ]
    model = client.to_article_model({}, payload, downloaded_assets=assets)
    output = model.to_ai_markdown(max_tokens="full_text", asset_profile="body")
    assert output.count("![Figure 1]") == 1
    assert output.count("![Figure 2]") == 1
    assert output.index("![Figure 2]") < output.index("**Figure 2.")
    assert [a.object_id for a in model.assets] == [r["object_id"] for r in assets]


@pytest.mark.parametrize("discovered", [False, True])
def test_remote_body_reference_cannot_pass_strict_local_acceptance(discovered):
    from paper_fetch.workflow.acceptance.source_audit import audit_source
    from tests.support.workflow_acceptance import checked_export

    client, payload = _html_payload(
        '<section><h2>Results</h2><p>Body.</p><figure id="F1"><img src="missing.png"></figure></section>'
    )
    if not discovered:
        payload.content.extracted_assets.clear()
    article = client.to_article_model({}, payload)
    article.source_evidence = audit_source(payload.content, article)
    acceptance = checked_export(
        FetchEnvelope(
            doi=article.doi,
            source=article.source,
            article=article,
            quality=article.quality,
        ),
        asset_profile="body",
        require_local_body_assets=True,
    )
    assert len(article.assets) == 1
    assert not acceptance.asset.local_body_assets_satisfied


@pytest.mark.parametrize(
    "cells",
    [
        '<td><a href="blog"><img class="ltx_img_square" src="blog.png">Blog</a></td>',
        '<td><img class="ltx_img_square" src="blog.png"></td><td><a href="blog">Blog</a></td>',
    ],
)
def test_article_frontmatter_icons_do_not_enter_body_asset_denominator(cells):
    from tests.support.verification.source_audit import audit_source

    client, payload = _html_payload(
        f'<table class="ltx_tabular"><tr>{cells}</tr></table><figure><img src="body.png"></figure>'
    )
    article = client.to_article_model({}, payload)
    assert "[Blog](https://arxiv.org/html/blog)" in article.to_ai_markdown(
        max_tokens="full_text"
    )
    assert not audit_source(payload.content, article)["checks"]["issues"]
    assert [
        asset.get("url")
        for asset in payload.content.extracted_assets
        if not asset.get("no_binary_required")
    ] == ["https://arxiv.org/html/body.png"]


def test_unmatched_asset_does_not_create_a_new_document_definition():
    client, payload = _html_payload(
        '<figure id="F1"><figcaption>Figure 1. Caption only.</figcaption></figure>'
    )
    article = client.to_article_model(
        {},
        payload,
        downloaded_assets=[
            {
                "kind": "figure",
                "heading": "Figure 9",
                "anchor_key": "#F9",
                "path": "body_assets/missing.png",
            }
        ],
    )
    output = article.to_ai_markdown(max_tokens="full_text", asset_profile="body")
    assert "**Figure 1.** Caption only." in output
    assert "Figure 9" not in output and "missing.png" not in output
    assert len(article.object_registry.objects) == 1


def test_generic_caption_subset_is_not_sufficient_source_identity():
    assert (
        _match_source_figures_to_html_placeholders(
            [{"caption": "Generated samples"}],
            [
                {
                    "source_path": "unrelated.png",
                    "caption": "Generated samples of a completely different experiment and dataset",
                }
            ],
        )[0][1]
        is None
    )


@pytest.mark.parametrize(
    "alt,expected",
    [("Figure 13", "Figure 13"), ("Figure", "Figure 1"), ("", "Figure 1")],
)
def test_localization_keeps_occurrence_label_through_file_rendering(
    tmp_path, alt, expected
):
    from paper_fetch.models.builders import article_from_markdown
    from paper_fetch.models.markdown import iter_markdown_images
    from paper_fetch.models.render import rewrite_markdown_asset_links as bind_images
    from paper_fetch.workflow.rendering import (
        rewrite_markdown_asset_links,
    )

    path = tmp_path / "shared.png"
    path.write_bytes(b"local asset boundary")
    remote = "https://arxiv.org/html/1234.56789v1/shared.png"
    article = article_from_markdown(
        source="arxiv_html",
        doi=None,
        metadata={"title": "Reused figure"},
        markdown_text=f"## Results\n\n![Figure 1]({remote})\n\n![{alt}]({remote})",
        assets=[
            {"kind": "figure", "heading": "Figure 1", "url": remote, "path": str(path)}
        ],
    )
    markdown = bind_images(
        f"![Figure 1]({remote})\n\n![{alt}]({remote})", article.assets
    )
    assert [i.alt for i in iter_markdown_images(markdown)] == ["Figure 1", expected]
    rendered = rewrite_markdown_asset_links(
        markdown,
        FetchEnvelope(
            doi=None,
            source=article.source,
            article=article,
            quality=Quality(has_fulltext=True),
        ),
        target_path=tmp_path / "article.md",
    )
    assert [(i.alt, i.url) for i in iter_markdown_images(rendered)] == [
        ("Figure 1", "shared.png"),
        (expected, "shared.png"),
    ]


def test_article_bibliography_does_not_promote_ordinary_or_mid_article_discussion_to_funding():
    client, payload = _html_payload(
        '<div class="ltx_para"><p class="ltx_p">We thank reviewers. This research was supported by the grant program.</p></div>'
        '<div class="ltx_para"><p class="ltx_p">This conclusion was supported by the previous theorem.</p></div>'
        '<section class="ltx_bibliography" id="bib"><h2>References</h2></section>'
    )
    article = client.to_article_model({}, payload)
    assert not article.metadata.funding
    assert [s.kind for s in article.sections if "supported by" in s.text] == ["body"]
    assert "previous theorem" in article.to_ai_markdown()


@pytest.mark.parametrize(
    "fault", ["none", "unknown_object", "url_only", "conflicting_anchor"]
)
def test_downloads_cannot_supply_a_missing_source_identity(fault):
    from tests.support.verification.source_audit import audit_source

    client, payload = _html_payload(
        '<section class="ltx_section" id="S1"><h2 class="ltx_title">Results</h2><p>Result</p><figure id="F1"><img src="one.png"><figcaption>Figure 1. First</figcaption></figure>'
        '<figure id="F2"><img src="two.png"><figcaption>Figure 2. Second</figcaption></figure></section>'
    )
    first, second = payload.content.extracted_assets
    record = dict(first, path="body_assets/one.png", downloaded_bytes=12)
    if fault == "unknown_object":
        record["object_id"] = "obj_unknown"
    if fault == "url_only":
        record = {k: record[k] for k in ("kind", "url", "path", "downloaded_bytes")}
    if fault == "conflicting_anchor":
        record["source_anchor"] = second["source_anchor"]
    article = client.to_article_model({}, payload, downloaded_assets=[record])
    registry = article.object_registry
    assert list(registry.objects) == [first["object_id"], second["object_id"]]
    expected = "body_assets/one.png" if fault == "none" else None
    assert [asset.path for asset in article.assets] == [expected, None]
    assert [media.path for media in registry.media_files.values()] == (
        [expected] if expected else []
    )
    issues = audit_source(payload.content, article)["checks"]["issues"]
    assert {issue["code"] for issue in issues} == (
        set() if expected else {"object_binding_unresolved"}
    )


def test_versioned_svg_bitmaps_are_bound_and_checked_on_replay():
    import base64
    import hashlib

    from bs4 import BeautifulSoup

    from paper_fetch.providers._arxiv_graphics import INLINE_SVG_PREFIX

    url = "https://arxiv.org/html/2401.00001v1"
    key = (
        "arxiv-"
        + hashlib.sha256((url + "/fig/chart.png").encode()).hexdigest()
        + ".image"
    )
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAQAAAADCAYAAAC09K7GAAAAEklEQVR4nGNocFD4j4wZCAoAADSxFnX/+yfAAAAAAElFTkSuQmCC"
    )
    client = ArxivClient(RecordingTransport({}), {})

    def extract(data, *, clipped=False):
        body = b"""<article class="ltx_document"><section><p>See the figure.</p>
        <figure class="ltx_figure" id="F1">
        <svg class="ltx_picture" id="F1.pic1" viewBox="0 0 400 300" width="400" height="300">
        <foreignObject x="20" y="25"><span>Chart<img src="2401.00001v1/fig/chart.png"/></span></foreignObject>
        </svg><figcaption>Figure 1: Chart.</figcaption></figure></section></article>"""
        if clipped:
            body = body.replace(
                b'viewBox="0 0 400 300" width="400" height="300"',
                b'viewBox="0 0 1 1" width="1" height="1"',
            )
        return client._extract_html_payload(
            {"arxiv_id": "2401.00001v1"}, body, url, "text/html", retained={key: data}
        ).content

    assert extract(png, clipped=True).source_inputs.sources.unresolved_media
    for data in (png, png + b".png"):
        content = extract(data)
        assert not content.source_inputs.sources.unresolved_media
        svg = next(
            row["url"]
            for row in content.extracted_assets
            if row.get("url", "").startswith(INLINE_SVG_PREFIX)
        )
        doc = BeautifulSoup(base64.b64decode(svg[len(INLINE_SVG_PREFIX) :]), "xml")
        assert doc.find("foreignObject")["y"] == "25"
        assert (
            doc.img["src"] == "data:image/png;base64," + base64.b64encode(data).decode()
        )
        assert content.source_inputs.resources[key] == data
    for data in (b"", png[:-1], png + b"<script/>", png[:45] + b"\x00" + png[46:]):
        assert extract(data).source_inputs.sources.unresolved_media


@pytest.mark.parametrize(
    "address",
    [
        "2401.00001v2/a.png",
        "https://other.example/a.png",
        "2401.00001v1/../a.png",
        "2401.00001v1/a.png?sig=private",
    ],
)
def test_bitmap_lookup_excludes_unrelated_or_signed_urls(address):
    from bs4 import BeautifulSoup

    from paper_fetch.providers._arxiv_graphics import _standalone_svg

    node = BeautifulSoup(
        f'<svg><foreignObject><img src="{address}"></foreignObject></svg>',
        "html.parser",
    ).svg
    _standalone_svg(
        node,
        "https://arxiv.org/html/2401.00001v1",
        lambda _: pytest.fail("unexpected bitmap request"),
    )


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "corrupt",
        "other_version",
        "second_image",
        "drawing",
        "text",
        "on_canvas",
    ],
)
def test_clipped_bitmap_requires_a_single_verified_off_canvas_graphic(fault):
    import base64
    import hashlib

    version = "2401.00788v2"
    url = "https://arxiv.org/html/" + version
    key = (
        "arxiv-"
        + hashlib.sha256((url + "/figure/astraios.png").encode()).hexdigest()
        + ".image"
    )
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAQAAAADCAYAAAC09K7GAAAAEklEQVR4nGNocFD4j4wZCAoAADSxFnX/+yfAAAAAAElFTkSuQmCC"
    )
    img = '<img id="p1.pic1.g1" class="ltx_graphics" src="2401.00788v2/figure/astraios.png">'
    extra = {
        "second_image": img,
        "drawing": "<path d='M0 0L1 1'/>",
        "text": "Label",
    }.get(fault, "")
    html = f"""<article class="ltx_document"><section><figure class="ltx_figure">
    <svg id="p1.pic1" class="ltx_picture" width="1" height="1" viewBox="0 0 1 1">
    <g transform="translate(0,1) matrix(1 0 0 -1 0 0) matrix(1.0 0.0 0.0 1.0 717.49 772.81)">
    <foreignObject height="216" transform="matrix(1 0 0 -1 0 216)">
    <span class="ltx_foreignobject_container"><span class="ltx_foreignobject_content">
    <div class="ltx_transformed_outer"><span class="ltx_transformed_inner"
    style="transform:translate(-42.1pt,42.9pt) scale(0.5,0.5) ;">{img}{extra}</span></div>
    </span></span></foreignObject></g></svg></figure></section></article>"""
    if fault == "on_canvas":
        html = html.replace("717.49 772.81", "56.13 0.0")
    if fault == "other_version":
        html = html.replace(version, "2401.00788v1")
    retained = (
        {} if fault == "missing" else {key: png[:-1] if fault == "corrupt" else png}
    )
    content = (
        ArxivClient(RecordingTransport({}), {})
        ._extract_html_payload(
            {"arxiv_id": version}, html.encode(), url, "text/html", retained=retained
        )
        .content
    )
    [asset] = content.extracted_assets
    assert asset["full_size_url"] == asset["url"]
    assert content.source_inputs.sources.unresolved_media

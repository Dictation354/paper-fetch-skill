"""Constructed source variants for citation, figure and section ownership."""

import pytest

from paper_fetch.extraction.html.signals import HtmlExtractionFailure
from paper_fetch.models.codec import article_from_payload
from paper_fetch.providers._article_markdown_copernicus import parse_copernicus_xml
from paper_fetch.providers._frontiers_xml import parse_frontiers_xml
from paper_fetch.providers.acs import AcsClient
from paper_fetch.providers.annualreviews import AnnualreviewsClient
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.copernicus import CopernicusClient
from paper_fetch.providers.frontiers import FrontiersClient
from paper_fetch.providers.plos import PlosClient, parse_plos_xml
from paper_fetch.providers.royalsocietypublishing import RoyalsocietypublishingClient
from paper_fetch.providers.tandf import TandfClient
from paper_fetch.source_snapshot import SourceInputs

SOURCE = "https://example.org/article"
PROSE = (
    "The measured response was consistent with the observed differences across groups. "
    * 80
)


@pytest.mark.parametrize(
    "css", ["ltx_eqn_table", "listgroup", "def-list", "html-fn_group", "list-paired"]
)
def test_another_publishers_layout_classes_do_not_demote_a_data_table(css):
    from paper_fetch.extraction.rich_text import read_blocks
    from paper_fetch.extraction.source_ledger import editable_html, html_document
    from paper_fetch.models.segments import ObjectEmbed

    raw = f"""<article><div class="box {css}"><table class="{css}">
      <caption>Observations</caption><tbody><tr><th>Time</th><th>Value</th></tr>
      <tr><td>A</td><td>3</td></tr></tbody></table></div></article>"""
    with html_document("royalsocietypublishing", raw, SOURCE) as inputs:
        caption, body = read_blocks(editable_html(raw).article, source_url=SOURCE)
        assert isinstance(caption, ObjectEmbed) and isinstance(body, ObjectEmbed)
        assert (caption.role, body.role) == ("caption", "table_body")
        (table,) = inputs.registry.objects.values()
    assert (
        table.kind == "table" and table.object_id == caption.object_id == body.object_id
    )
    assert table.rich_caption[0].content[0].value == "Observations"
    (part,) = table.parts
    (group,) = part.groups
    assert [[cell.tag for cell in row] for row in group.rows] == [
        ["th", "th"],
        ["td", "td"],
    ]
    assert [
        [cell.content[0].content[0].value for cell in row] for row in group.rows
    ] == [["Time", "Value"], ["A", "3"]]


def test_inline_image_keeps_the_confirmed_region_at_its_own_position():
    import json
    from dataclasses import asdict

    from paper_fetch.extraction.rich_text import read_blocks
    from paper_fetch.extraction.source_ledger import editable_html, html_document
    from paper_fetch.models.objects import registry_from_payload

    raw = '<article><p><img src="plot.png"></p><p><img src="plot.png"></p></article>'
    with html_document("royalsocietypublishing", raw, SOURCE) as inputs:
        page = editable_html(raw)
        page.select("p > img")[1]["data-paper-fetch-object-region"] = "appendix"
        read_blocks(page.article, source_url=SOURCE)
        registry = registry_from_payload(
            json.loads(json.dumps(asdict(inputs.registry)))
        )
    main, additional = registry.objects.values()
    assert main.object_id != additional.object_id
    assert main.region == main.origins[0].region == "body"
    assert additional.region == additional.origins[0].region == "appendix"
    assert [row["section"] for row in registry.asset_rows()] == ["body", "appendix"]


@pytest.mark.parametrize(
    ("parse", "client_type"),
    [
        (parse_copernicus_xml, CopernicusClient),
        (parse_plos_xml, PlosClient),
        (parse_frontiers_xml, FrontiersClient),
    ],
)
def test_multi_citation_reference_is_one_selectable_object(parse, client_type):
    xml = f"""<article><front><article-meta><title-group><article-title>Study</article-title></title-group></article-meta></front>
      <body><sec><title>Results</title><p>{PROSE}</p></sec></body><back><ref-list>
      <ref><label>1.</label><citation-alternatives>
        <element-citation xml:lang="en"><article-title>Compact representation</article-title></element-citation>
        <mixed-citation xml:lang="en"><article-title>First work</article-title>.</mixed-citation>
        <mixed-citation xml:lang="fr">Premier travail.</mixed-citation></citation-alternatives>
      <note><p>Note with <italic>emphasis</italic>.</p><p>Second note <ext-link href="/proof">proof</ext-link>.</p></note>
      <element-citation><article-title>Second work</article-title><year>2025</year><pub-id pub-id-type="doi">10.1000/second</pub-id></element-citation></ref>
      <ref><label>2</label><mixed-citation>Last work.</mixed-citation><note><p>Last note.</p></note></ref></ref-list></back></article>""".encode()
    extracted = parse(xml, source_url=SOURCE)
    client = client_type(None, {})
    content = ProviderContent(
        route_kind="xml",
        source_url=SOURCE,
        content_type="application/xml",
        body=xml,
        source_inputs=SourceInputs(sources=extracted.sources),
        body_sections=extracted.body_sections,
        merged_metadata=extracted.metadata,
    )
    article = client.to_article_model(
        extracted.metadata, RawFulltextPayload(client.name, content)
    )
    article = article_from_payload(article.to_dict())
    a, b = article.references
    assert (a.doi, a.title, a.year) == (None, "First work", None)
    assert a.raw.startswith("1. First work.") and "Compact representation" not in a.raw
    assert a.raw.count("1. ") == 1
    assert (
        "Premier travail.\n\nNote with *emphasis*.\n\nSecond note [proof](https://example.org/proof).\n\nSecond work"
        in a.raw
    )
    assert "Last note" in b.raw
    for mode, expected in [("all", 2), ("top1", 1), ("none", 0)]:
        markdown = article.to_ai_markdown(include_refs=mode, max_tokens="full_text")
        assert markdown.count("Second note") == int(expected >= 1)
        assert markdown.count("Last note") == int(expected == 2)


@pytest.mark.parametrize("client_type", [AcsClient, RoyalsocietypublishingClient])
def test_flat_back_matter_inherits_role_until_peer_heading(client_type):
    client = client_type(None, {})
    body = f'<h2 class="backacknowledgements-title">Acknowledgements</h2><h3>Funding partners</h3><p>{PROSE}</p>'

    def extract(tail):
        return client.extract_markdown(
            '<div class="article-body">' + body + tail + "</div>",
            SOURCE,
            metadata={"title": "Study"},
        )

    with pytest.raises(HtmlExtractionFailure) as error:
        extract("")
    _, payload = error.value.partial_extraction
    assert not payload["availability_diagnostics"]["accepted"]
    assert (
        payload["availability_diagnostics"]["body_metrics"]["body_paragraph_count"] == 0
    )
    assert [
        s.kind for s in payload["body_sections"] if "Funding partners" == s.heading
    ] == ["back_matter"]
    tail = f"<h2>Primary observations</h2><p>{PROSE}</p>"
    markdown, payload = extract(tail)
    assert payload["availability_diagnostics"]["accepted"]
    assert (
        payload["availability_diagnostics"]["body_metrics"]["body_paragraph_count"] == 1
    )
    content = ProviderContent(
        route_kind="html",
        source_url=SOURCE,
        content_type="text/html",
        body=('<div class="article-body">' + body + tail + "</div>").encode(),
        markdown_text=markdown,
        body_sections=payload.pop("body_sections"),
        diagnostics={
            "extraction": payload,
            "availability_diagnostics": payload["availability_diagnostics"],
        },
    )
    article = article_from_payload(
        client.to_article_model(
            {"title": "Study"}, RawFulltextPayload(client.name, content)
        ).to_dict()
    )
    assert [
        (s.heading, s.kind)
        for s in article.sections
        if s.heading in {"Funding partners", "Primary observations"}
    ] == [("Funding partners", "back_matter"), ("Primary observations", "body")]
    rendered = article.to_ai_markdown(max_tokens="full_text")
    assert rendered.index("Funding partners") < rendered.index("Primary observations")


@pytest.mark.parametrize("client_type", [AnnualreviewsClient, TandfClient])
@pytest.mark.parametrize("inside", [True, False])
def test_figure_and_neighbouring_paragraphs_keep_order_after_assembly(
    client_type, inside
):
    note = '<p>Measured <em>signal</em> at <img class="inline-equation" src="/math-1.gif"> resolution.</p>'
    if client_type is AnnualreviewsClient:
        figure = (
            '<div id="f1" class="figure"><div class="caption">Figure 1. Recorded caption.</div>'
            + (note if inside else "")
            + '<div class="image"><a class="media-link" href="/main.png"><img src="/main.png"></a></div><div class="downloadAsPptContainer"><form class="pptForm" name="pptFigForm"><a>Download as PowerPoint</a></form></div></div>'
        )
        raw = '<div id="itemFullTextId"><div class="articleSection"><div class="sectionDivider"><div class="tl-main-part title">Results</div></div>'
    else:
        figure = (
            '<div class="figureView"><div class="short-legend">Figure 1. Recorded caption.</div>'
            + (note if inside else "")
            + '<a class="thumbnail"><img src="/main.png"></a><div class="long-desc"><div class="long-desc-content">Long description.</div><button class="show-more">Read more</button></div></div>'
        )
        raw = '<article><div class="hlFld-Fulltext"><h2>Results</h2>'
    raw += (
        f"<p>{PROSE}</p>"
        + figure
        + ("" if inside else note)
        + "<p>Following observation.</p></div>"
        + ("</div>" if client_type is AnnualreviewsClient else "</article>")
    )
    client = client_type(None, {})
    markdown, payload = client.extract_markdown(
        raw, SOURCE, metadata={"title": "Study"}
    )
    content = ProviderContent(
        route_kind="html",
        source_url=SOURCE,
        content_type="text/html",
        body=raw.encode(),
        markdown_text=markdown,
        body_sections=payload.pop("body_sections"),
        diagnostics={
            "extraction": payload,
            "availability_diagnostics": payload["availability_diagnostics"],
        },
    )
    model = article_from_payload(
        client.to_article_model(
            {"title": "Study"}, RawFulltextPayload(client.name, content)
        ).to_dict()
    )
    rendered = model.to_ai_markdown(include_refs="none", max_tokens="full_text")
    expected = (
        [
            "Recorded caption.",
            "Measured *signal*",
            "math-1.gif",
            "resolution.",
            "main.png",
        ]
        if inside
        else [
            "Recorded caption.",
            "main.png",
            "Measured *signal*",
            "math-1.gif",
            "resolution.",
        ]
    )
    for token in [*expected, "Following observation."]:
        assert rendered.count(token) == 1
    assert [rendered.index(token) for token in expected] == sorted(
        rendered.index(token) for token in expected
    )
    if client_type is TandfClient:
        assert (
            rendered.index("main.png")
            < rendered.index("Long description.")
            < rendered.index("Following observation.")
        )
    assert "Read more" not in rendered and "Download as PowerPoint" not in rendered


@pytest.mark.parametrize("creators", [True, False])
def test_arxiv_typewriter_frontmatter_reaches_final_markdown(creators):
    from paper_fetch.providers._arxiv_html import _extract_arxiv_html_markdown
    from paper_fetch.providers.arxiv import ArxivClient

    def author(name):
        person = f'<span class="ltx_personname"><span class="ltx_font_typewriter">{name}</span><span class="ltx_contact">hidden@example.org</span></span>'
        return (
            f'<span class="ltx_creator ltx_role_author">{person}</span>'
            if creators
            else person
        )

    raw = f'<article class="ltx_document"><h1 class="ltx_title ltx_title_document">Measuring <span class="ltx_font_typewriter">CODE</span></h1><div class="ltx_authors">{author("Alice Smith")}{author("Brian Clark")}</div><section class="ltx_section"><h2 class="ltx_title">Results</h2><div class="ltx_para"><p class="ltx_p">{PROSE}</p></div></section></article>'
    result = _extract_arxiv_html_markdown(raw, SOURCE, metadata={})
    content = ProviderContent(
        route_kind="html",
        source_url=SOURCE,
        body=raw.encode(),
        content_type="text/html",
        markdown_text=result.markdown_text,
        body_sections=result.body_sections,
        merged_metadata=result.merged_metadata,
    )
    article = ArxivClient(None, {}).to_article_model(
        result.merged_metadata, RawFulltextPayload("arxiv", content)
    )
    article = article_from_payload(article.to_dict())
    assert article.metadata.title == "Measuring CODE"
    assert article.metadata.authors == ["Alice Smith", "Brian Clark"]
    assert "# Measuring CODE\n" in article.to_ai_markdown(max_tokens="full_text")


@pytest.mark.parametrize("provider", ["wiley", "science", "pnas"])
def test_browser_assembly_preserves_complete_source_inventory(provider):
    from paper_fetch.providers.pnas import PnasClient
    from paper_fetch.providers.science import ScienceClient
    from paper_fetch.providers.wiley import WileyClient
    from paper_fetch.runtime import RuntimeContext
    from tests.support.silverchair import build_html_payload
    from tests.support.verification.source_audit import audit_source

    client = {"wiley": WileyClient, "science": ScienceClient, "pnas": PnasClient}[
        provider
    ](None, {})
    raw = f"""<article><div id="bodymatter" class="article__body article-section__content"><h2>Results</h2><p>{PROSE}</p>
      <figure id="F1"><figcaption>Figure 1. First.</figcaption><img src="/same.png"></figure>
      <figure id="F2"><figcaption>Figure 2. Second.</figcaption><img src="/same.png"></figure>
      <a href="/original.png" aria-controls="F2">Full size image</a><a href="/wrong.png">Full size image</a>
      <span class="inline-equation"><img id="eq1" src="/same.png"></span>
      <span class="inline-equation"><img src="/eq.gif?q=1"></span><span class="inline-equation"><img src="/eq.gif?q=2"></span>
      <section class="article-section__supporting core-supplementary-materials" id="supplementary-materials"><h2>Supporting information</h2>
      <a id="s1" href="/doi/suppl/10.1234/unit/suppl_file/info.pdf" data-test="supp-info-link">Supporting information 1</a>
      <a id="s2" href="/doi/suppl/10.1234/unit/suppl_file/info.pdf" data-test="supp-info-link">Supporting information 2</a></section></div></article>"""
    metadata = {"title": "Study", "doi": "10.1234/unit"}
    payload = build_html_payload(client, raw, SOURCE, metadata)
    with RuntimeContext(env={}, asset_profile="all") as context:
        inventory = payload.content.source_inputs.sources.registry.asset_rows()
        a, b, formula, q1, q2, s1, s2 = inventory
        assert a["url"] == b["preview_url"] == formula["url"]
        assert b["full_size_url"].endswith("/original.png")
        assert q1["url"].endswith("q=1") and q2["url"].endswith("q=2")
        assert (s1["source_control_selector"], s2["source_control_selector"]) == (
            "#s1",
            "#s2",
        )
        assert s1["url"] == s2["url"]
        assert not a.get("full_size_url")
        assert len({item["object_id"] for item in inventory}) == 7
        model = client.to_article_model(
            metadata,
            payload,
            downloaded_assets=[dict(a, path="/saved.png")],
            asset_failures=[dict(b, reason="requested file unavailable")],
            context=context,
        )
    article = article_from_payload(model.to_dict())
    assert not audit_source(payload.content, article)["checks"]["issues"]
    assert [a.anchor_key for a in article.assets] == [
        item["anchor_key"] for item in inventory
    ]
    assert [a.path for a in article.assets] == ["/saved.png", *([None] * 6)]
    assert [f["anchor_key"] for f in article.quality.asset_failures] == ["#F2"]
    markdown = article.to_ai_markdown(max_tokens="full_text", asset_profile="all")
    assert (
        "![Figure 1](/saved.png)" in markdown
        and "![Figure 2](https://example.org/same.png)" in markdown
    )


@pytest.mark.parametrize("provider", ["generic", "springer"])
def test_nested_panels_have_their_own_media_captions_and_viewers(provider):
    from bs4 import BeautifulSoup

    from paper_fetch.providers import _springer_markdown
    from tests.support.html_fragment import fragment_article

    raw = """<article><figure id="F1"><figcaption>Figure 1. Parent.</figcaption>
      <img src="/shared.png"><figure id="F2"><figcaption>Figure 2. Child.</figcaption><img src="/shared.png">
      <a href="/figures/2">Full size image</a></figure></figure>
      <figure id="F3"><img id="p1" src="/panel.png"><img id="p2" src="/panel.png"></figure>
      <a href="/figures/other">Full size image</a></article>"""
    if provider == "springer":
        raw = raw.replace("<article>", "<article><section>").replace(
            "</article>", "</section></article>"
        )
        rows = _springer_markdown.extract_html_payload(
            raw, "https://www.nature.com/articles/example"
        )["extracted_assets"]
    else:
        article = fragment_article(
            BeautifulSoup(raw, "lxml").article, source_url=SOURCE
        )
        rows = [a for a in article.object_registry.asset_rows() if a.get("url")]
    parent, child, panel1, panel2 = rows
    assert [a["anchor_key"] for a in (parent, child, panel1, panel2)] == [
        "#F1",
        "#F2",
        "#p1",
        "#p2",
    ]
    for index, (item, body) in enumerate(((parent, "Parent."), (child, "Child.")), 1):
        label = f"**Figure {index}.**"
        assert item["caption"] == f"{label} {body}"
    assert parent["url"] == child["url"] and panel1["url"] == panel2["url"]
    assert "figure_page_url" not in parent and child["figure_page_url"].endswith(
        "/figures/2"
    )


def test_equal_labels_in_separate_sections_rewrite_only_the_downloaded_object(tmp_path):
    import json

    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.models.objects import descriptors
    from paper_fetch.models.schema import RenderOptions
    from paper_fetch.workflow.rendering import build_fetch_envelope
    from tests.support.asset_delivery_scenarios import PNG
    from tests.support.fetch_fixtures import image_article

    url = "https://example.org/shared.png"
    local = tmp_path / "second.png"
    local.write_bytes(PNG)
    article = image_article(
        [
            (key, f'<p><img src="{url}" id="{key}" alt="Figure"></p>')
            for key in ("first", "second")
        ],
        {"#second": local},
    )
    result = build_fetch_envelope(
        article,
        modes={"article", "markdown"},
        render=RenderOptions(asset_profile="body"),
    )
    save_reading_artifacts(tmp_path, envelope=result)
    lines = (tmp_path / "body.md").read_text().splitlines()
    indexed = list(descriptors(json.loads((tmp_path / "objects.json").read_bytes())))
    assert [row["anchor_key"] for row in indexed] == ["#first", "#second"]
    for row, link in zip(indexed, (url, "second.png"), strict=True):
        (point,) = row["body_positions"]
        assert point["column"] == 1
        assert lines[point["line"] - 1] == f"![Figure]({link})"
    assert (
        indexed[0]["body_positions"][0]["line"]
        < indexed[1]["body_positions"][0]["line"]
    )

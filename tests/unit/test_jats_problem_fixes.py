"""Minimal provider-specific JATS formula/citation boundaries."""

import pytest

from paper_fetch.providers.plos import parse_plos_xml

DOI = "10.1371/journal.pcbi.1003118"


def _plos(formula):
    return parse_plos_xml(
        f"""<article xmlns:xlink="http://www.w3.org/1999/xlink"><front><article-meta><article-id pub-id-type="doi">{DOI}</article-id></article-meta></front><body><sec><title>Results</title><p>Before <inline-formula>{formula}</inline-formula> after.</p></sec></body></article>""".encode(),
        source_url="https://journals.plos.org/ploscompbiol/article/file",
    )


def test_plos_inline_graphic_uses_existing_official_formula_route():
    result = _plos(f'<inline-graphic xlink:href="info:doi/{DOI}.e001"/>')
    url = f"https://journals.plos.org/ploscompbiol/article/file?id={DOI}.e001&type=thumbnail"
    assert f"Before ![Formula]({url}) after." in result.markdown_text
    assert result.assets[0]["kind"] == "formula"
    assert result.assets[0]["link"] == url
    assert result.semantic_losses.formula_fallback_count == 1
    assert result.semantic_losses.formula_missing_count == 0
    from paper_fetch.providers.plos import _plos_figure_candidates

    assert _plos_figure_candidates(None, asset=result.assets[0], user_agent="test") == [
        url
    ]


@pytest.mark.parametrize(
    "content", ["<math><mi>x</mi></math>", "<tex-math>x^2</tex-math>"]
)
def test_plos_inline_graphic_does_not_override_source_math(content):
    result = _plos(content + f'<inline-graphic xlink:href="info:doi/{DOI}.e001"/>')
    assert "$x" in result.markdown_text
    assert "![Formula]" not in result.markdown_text
    assert result.assets == []


@pytest.mark.parametrize(
    "href", ["", "info:doi/malformed", "info:doi/10.1371/journal.pone.999.e001"]
)
def test_plos_missing_or_unrelated_inline_formula_stays_missing(href):
    result = _plos(f'<inline-graphic xlink:href="{href}"/>')
    assert "Before [Formula unavailable] after." in result.markdown_text
    assert result.semantic_losses.formula_missing_count == 1
    assert result.semantic_losses.formula_fallback_count == 0


def test_shared_inline_graphic_is_only_interpreted_inside_formula_context():
    from paper_fetch.providers._article_markdown_jats import parse_jats_xml

    body = b"""<article><body><sec><title>Results</title><p>Outside <inline-graphic href="ordinary.png"/> inside <inline-formula><inline-graphic href="equation.png"/></inline-formula> priority <inline-formula><graphic href="preferred.png"/><inline-graphic href="alternative.png"/></inline-formula>.</p></sec></body></article>"""
    result = parse_jats_xml(body, source_url="https://publisher.example/article.xml")
    assert "![Formula](https://publisher.example/equation.png)" in result.markdown_text
    assert "![Formula](https://publisher.example/preferred.png)" in result.markdown_text
    assert "ordinary.png" not in result.markdown_text
    assert "alternative.png" not in result.markdown_text
    assert result.semantic_losses.formula_fallback_count == 2


def test_copernicus_empty_citations_resolve_targets_without_overwriting_labels():
    from paper_fetch.providers._article_markdown_copernicus import parse_copernicus_xml
    from paper_fetch.xml_security import parse_xml

    source = "https://hess.copernicus.org/articles/28/1/2024/article.xml"
    xml = b"""<article><body><sec><title>Results</title><p>Before <xref ref-type="bibr" rid="r1 r2 bad"/> after. Existing <xref ref-type="bibr" rid="r1"><italic>Already supplied</italic></xref>. Other <xref ref-type="fig" rid="f1"/>.</p><p>Unknown <xref ref-type="bibr"/> and unlabelled <xref ref-type="bibr" rid="r3"/>.</p></sec></body><back><ref-list><ref id="r1"><label>Smith et al.(2020)Smith, Doe</label><mixed-citation>First work</mixed-citation></ref><ref id="r2"><label>9</label><mixed-citation>Second work</mixed-citation></ref><ref id="r3"><mixed-citation>Third work</mixed-citation></ref></ref-list></back></article>"""
    root = parse_xml(xml)
    result = parse_copernicus_xml(xml, source_url=source, xml_root=root)
    assert (
        f"Before [Smith et al. (2020)]({source}#r1); [9]({source}#r2); [Reference unavailable: bad] after."
        in result.markdown_text
    )
    assert "Existing *Already supplied*." in result.markdown_text
    assert "Other ." in result.markdown_text
    assert (
        f"Unknown [Reference unavailable] and unlabelled [Reference r3]({source}#r3)."
        in result.markdown_text
    )
    assert root.find(".//xref").text is None  # caller-owned source is not changed
    without_url = parse_copernicus_xml(xml, source_url="")
    assert (
        "Before Smith et al. (2020); 9; [Reference unavailable: bad] after."
        in without_url.markdown_text
    )


@pytest.mark.parametrize("wrapper", ["italic", "bold", "named-content"])
def test_plos_scientific_stars_survive_rendered_markdown(wrapper):
    from bs4 import BeautifulSoup
    from markdown_it import MarkdownIt

    identifier = f"(<italic>HLA</italic>)<{wrapper}>-DRB1*01:01</{wrapper}>"
    result = parse_plos_xml(
        f"""<article><front><article-meta><title-group><article-title>Study ({identifier})</article-title></title-group></article-meta></front><body><sec><title>{identifier}</title><p>Allele ({identifier}), plain DRB1*01:01 and DRB1*02:01. <italic>ordinary</italic></p><table-wrap><label>Table 1</label><caption><p>{identifier}</p></caption><table><tr><td>{identifier}</td></tr></table></table-wrap><p>Math <inline-formula><tex-math>x*y</tex-math></inline-formula>.</p></sec></body></article>""".encode(),
        source_url="https://journals.plos.org/plosone/article/file",
    )
    rendered = BeautifulSoup(
        MarkdownIt("commonmark").enable("table").render(result.markdown_text),
        "html.parser",
    )
    text = rendered.get_text()
    assert "(HLA)-DRB1*01:01" in text
    assert "plain DRB1*01:01 and DRB1*02:01" in text
    assert rendered.find("em", string="ordinary") is not None
    assert "DRB1*01:01" in rendered.find("td").get_text()
    assert "$x*y$" in result.markdown_text
    assert r"x\*y" not in result.markdown_text


def test_mixed_source_runs_surrounding_an_attachment_keep_their_parent():
    from paper_fetch.providers._article_markdown_jats import parse_jats_xml

    xml = b"""<article xmlns:xlink="http://www.w3.org/1999/xlink"><body>
    <sec><title>Data</title><wrapper>First <italic>claim</italic> here.
    <p>Before <supplementary-material id="s1" xlink:href="/data.csv"><label>Dataset</label>
    <caption><p>Archived measurements.</p></caption></supplementary-material>
    after <ext-link xlink:href="/source">source</ext-link>.</p>Last.</wrapper></sec></body></article>"""
    result = parse_jats_xml(xml, source_url="https://example.org/paper")
    assert result is not None
    first, attachment, continuation = result.body_sections
    assert first.heading == "Data" and "First *claim* here." in first.text
    assert first.text.endswith("Before")
    assert attachment.kind == "supplementary"
    assert (
        "[Dataset](https://example.org/data.csv): Archived measurements."
        in attachment.text
    )
    assert continuation.source_selector == first.source_selector
    assert continuation.text == "after [source](https://example.org/source).\n\nLast."


def test_source_media_with_the_same_landing_url_keep_their_own_identity():
    from paper_fetch.providers._article_markdown_jats import parse_jats_xml

    xml = b"""<article xmlns:xlink="http://www.w3.org/1999/xlink"><body><sec>
    <supplementary-material id="files"><label>Files</label>
    <media id="s1" xlink:href="/files" xlink:title="Dataset A"/>
    <media id="s2" xlink:href="/files" xlink:title="Dataset B"/>
    </supplementary-material></sec></body></article>"""
    result = parse_jats_xml(xml, source_url="https://example.org/paper")
    assert result is not None
    assert [(asset["anchor_key"], asset["heading"]) for asset in result.assets] == [
        ("s1", "Dataset A"),
        ("s2", "Dataset B"),
    ]
    assert "[Dataset A](https://example.org/files)" in result.markdown_text
    assert "[Dataset B](https://example.org/files)" in result.markdown_text


def test_distinct_unlabelled_figures_keep_identity_when_the_image_is_reused():
    from paper_fetch.providers._article_markdown_jats import parse_jats_xml

    figure = '<fig><caption><p>Repeated panel.</p></caption><graphic xlink:href="panel.png"/></fig>'
    xml = f'<article xmlns:xlink="http://www.w3.org/1999/xlink"><body><sec>{figure}<p>Intervening result.</p>{figure}</sec></body></article>'
    result = parse_jats_xml(xml.encode(), source_url="https://example.org/paper")
    assert result is not None
    a, b = result.assets
    assert a["anchor_key"] != b["anchor_key"]
    assert a["link"] == b["link"] == "https://example.org/panel.png"
    assert result.markdown_text.count("Repeated panel.") == 2
    assert (
        result.markdown_text.index("Repeated panel.")
        < result.markdown_text.index("Intervening result.")
        < result.markdown_text.rindex("Repeated panel.")
    )


def test_plos_binds_only_owned_resolvable_references_and_keeps_inline_emphasis():
    source_url = "https://journals.plos.org/ploscompbiol/article/file"
    raw = f"""<article><front><article-meta><article-id pub-id-type="doi">{DOI}</article-id>
        </article-meta></front><body><p>Body <xref rid="r1" ref-type="bibr">1</xref>.</p>
        <fig><caption><p>[<xref rid="r1" ref-type="bibr"><italic>1</italic></xref>],
        <xref rid="absent" ref-type="bibr">unknown</xref>.</p></caption></fig></body>
        <back><ref-list><ref id="r1"><mixed-citation>The source</mixed-citation></ref></ref-list></back></article>"""
    result = parse_plos_xml(raw.encode(), source_url=source_url)
    assert "Body 1." in result.markdown_text
    assert (
        rf"\[[*1*](https://journals.plos.org/ploscompbiol/article?id={DOI}#r1)\], unknown."
        in result.markdown_text
    )


def test_nested_grid_id_and_unlabelled_panel_keys_survive_image_discovery():
    from paper_fetch.providers._article_markdown_jats import parse_jats_xml
    from paper_fetch.providers.base import ProviderContent
    from paper_fetch.targeted_assets import discover_content_images

    raw = b"""<article><body><fig><graphic href="a.png"/><graphic href="b.png"/></fig>
        <fig><graphic href="c.png"/></fig><table-wrap><alternatives><table id="grid-source">
        <tr><td>Measurement</td></tr></table></alternatives></table-wrap></body></article>"""
    source_url = "https://example.org/source.xml"
    result = parse_jats_xml(raw, source_url=source_url)
    assert result.assets[-1]["anchor_key"] == "grid-source"
    indexed = discover_content_images(
        ProviderContent(
            route_kind="xml",
            content_type="application/xml",
            source_url=source_url,
            body=raw,
        ),
        provider="",
    )
    assert (
        [a["anchor_key"] for a in result.assets]
        == [a["anchor_key"] for a in indexed]
        == ["jats:fig:1", "jats:fig:1:panel:2", "jats:fig:2", "grid-source"]
    )


def test_author_edges_only_follow_explicit_source_references():
    from paper_fetch.models.codec import metadata_from_payload
    from paper_fetch.providers._article_markdown_jats import parse_jats_xml

    xml = b"""<article><front><article-meta><contrib-group>
    <contrib id="a"><name><surname>Lee</surname></name><xref rid="uni note"/></contrib>
    <contrib id="b"><name><surname>Lee</surname></name><xref rid="uni note equal"/></contrib>
    </contrib-group><aff id="uni">University</aff>
    <author-notes><corresp id="note">Address</corresp><fn fn-type="con" id="equal">Data</fn></author-notes>
    <funding-group><award-group><funding-source>Agency</funding-source><award-id>123</award-id>
    <principal-award-recipient><xref rid="b"/></principal-award-recipient></award-group>
    <award-group><funding-source>For Lee</funding-source></award-group></funding-group>
    </article-meta></front><body><p>Study</p></body></article>"""
    metadata = metadata_from_payload(parse_jats_xml(xml).metadata)
    first, second = metadata.author_records
    assert first.affiliation_ids == second.affiliation_ids == ["uni"]
    assert metadata.author_notes[0].author_ids == ["a", "b"]
    assert first.contribution_ids == [] and second.contribution_ids == ["equal"]
    assert metadata.contributions[0].author_ids == ["b"]
    assert [f.recipient_ids for f in metadata.funding] == [["b"], []]

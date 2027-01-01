"""Minimal contracts for the 2026-09-19 audit fixes; no full-paper inputs."""

from bs4 import BeautifulSoup

from paper_fetch.models.builders import article_from_markdown
from paper_fetch.models.markdown import normalize_markdown_text
from paper_fetch.models.render import render_provider_preview
from paper_fetch.models.schema import Quality
from paper_fetch.providers._article_markdown_copernicus import parse_copernicus_xml
from paper_fetch.providers._oxfordacademic_html import extract_markdown
from paper_fetch.providers._royalsocietypublishing_html import (
    extract_markdown as extract_royal_markdown,
)
from paper_fetch.providers._science_html import reference_payload
from paper_fetch.providers._springer_markdown import extract_html_payload
from paper_fetch.providers._wiley_html import _take_references
from paper_fetch.providers.plos import parse_plos_xml


def _arxiv_table(source):
    from tests.support.arxiv_graphic_replay import arxiv_html_payload

    html = f"""<article class="ltx_document"><h1 class="ltx_title">Study</h1>
        <section class="ltx_section" id="s"><h2 class="ltx_title">Observations</h2>
        <div class="ltx_para"><p>{"Observations in two basins. " * 63}</p></div>
        <figure class="ltx_table"><figcaption><span class="ltx_tag_table">Table 1</span></figcaption>
        {source}</figure></section></article>"""
    _, extracted, _ = arxiv_html_payload(
        "2601.01234", "https://arxiv.org/html/2601.01234", html.encode()
    )
    return extracted.markdown_text.split("**Table 1**", 1)[1].strip()


def test_arxiv_image_cells_keep_rows_and_panel_labels():
    markdown = _arxiv_table(
        '<table class="ltx_tabular"><tr><td><img src="https://example.org/a.png"/></td>'
        '<td><img src="https://example.org/b.png"/></td></tr><tr><td>(a)</td><td>(b)</td></tr></table>'
    )
    first, second = BeautifulSoup(markdown, "lxml").select("table > tbody > tr")
    assert [cell.img["src"] for cell in first.find_all("td")] == [
        "https://example.org/a.png",
        "https://example.org/b.png",
    ]
    assert [cell.text for cell in second.find_all("td")] == ["(a)", "(b)"]
    assert normalize_markdown_text(markdown) == markdown


def test_arxiv_equal_cells_preserve_empty_and_repeated_columns():
    markdown = _arxiv_table(
        '<table class="ltx_tabular"><tr><th>A</th><th>B</th><th>C</th><th>D</th></tr>'
        "<tr><td></td><td></td><td>IV-2SLS</td><td>IV-2SLS</td></tr>"
        "<tr><td></td><td>(0.0002)</td><td>(0.0002)</td><td>(0.0002)</td></tr></table>"
    )
    rows = [
        [cell.strip() for cell in row.split("|")[1:-1]] for row in markdown.splitlines()
    ]
    assert rows[-2] == ["", "", "IV-2SLS", "IV-2SLS"]
    assert rows[-1] == ["", "(0.0002)", "(0.0002)", "(0.0002)"]


def test_springer_reporting_summary_stays_after_unsectioned_body():
    html = '<article><h1>Study</h1><div class="c-article-body"><div class="main-content"><div class="c-article-section__content"><p>Arising from: Earlier study.</p><p>Main result.</p></div><section data-title="Reporting summary"><h2>Reporting summary</h2><p>Research design details.</p></section></div></div></article>'
    payload = extract_html_payload(html, "https://www.nature.com/articles/example")
    article = article_from_markdown(
        doi=None,
        source="springer_html",
        metadata={"title": "Study"},
        markdown_text=payload["markdown_text"],
        abstract_sections=payload["abstract_sections"],
        body_sections=payload["body_sections"],
    )
    assert not article.metadata.abstract
    assert [(s.heading, s.kind) for s in article.sections] == [
        ("", "body"),
        ("Reporting summary", "body"),
    ]
    assert article.sections[0].text.startswith("Arising from:")


def test_springer_extended_table_retains_caption_and_official_entry():
    html = '<article><div class="c-article-body"><div class="main-content"><p>Result.</p></div><section><figure><figcaption class="c-article-table__figcaption">Extended Data Table 1 Observed water yield</figcaption><a data-test="table-link" href="/articles/example/tables/1">Full size table</a></figure></section></div></article>'
    result = extract_html_payload(html, "https://www.nature.com/articles/example")
    markdown = result["markdown_text"]
    assert markdown.count("**Extended Data Table 1** Observed water yield") == 1
    assert (
        markdown.count(
            "[View source table](https://www.nature.com/articles/example/tables/1)"
        )
        == 1
    )


def test_wiley_keeps_the_publisher_bullet_exactly_once():
    scope = BeautifulSoup(
        '<section class="article-section__references"><ol><li data-bib-id="bib1">'
        '<span class="bullet">1</span><span class="author">Reya T</span>. Study. 2001.'
        "</li></ol></section>",
        "lxml",
    )
    references = _take_references(scope, "https://onlinelibrary.wiley.com/article")
    assert references[0]["raw"] == "1. Reya T. Study. 2001."
    assert references[0]["label"] == "1"


def test_copernicus_empty_object_xrefs_use_only_identified_target_labels():
    xml = b'<article><body><sec><title>Results</title><p>(Fig. <xref ref-type="fig" rid="f1"/>), (Table <xref ref-type="table" rid="t1"/>). <xref ref-type="fig" rid="f1">1a</xref></p><fig id="f1"><label>1</label></fig><table-wrap id="t1"><label>2</label></table-wrap></sec></body></article>'
    result = parse_copernicus_xml(
        xml, source_url="https://hess.copernicus.org/article.xml"
    )
    markdown = render_provider_preview(result.body_sections)
    assert "(Fig. 1), (Table 2). 1a" in markdown


def test_copernicus_heading_preserves_mathml_structure(monkeypatch):
    # Minimal structured formula uses the existing formula renderer boundary.
    xml = b"<article><body><sec><title>Formation of <inline-formula><math><msup><mi>O</mi><mn>2</mn></msup></math></inline-formula></title><p>Result.</p></sec></body></article>"
    from paper_fetch.extraction import rich_text as math
    from paper_fetch.extraction.xml_formulas import FormulaRenderResult

    monkeypatch.setattr(
        math,
        "read_xml_formula",
        lambda *a, **kw: FormulaRenderResult(
            expression="O_{mock}^{2}", status="ok", method="mathml"
        ),
    )
    result = parse_copernicus_xml(
        xml, source_url="https://acp.copernicus.org/article.xml"
    )
    markdown = render_provider_preview(result.body_sections)
    assert "O_{mock}^{2}" in markdown
    assert "O2" not in markdown


def test_oup_abstract_heading_is_not_an_abstract_block():
    html = '<div class="widget-ArticleFulltext"><h2 class="abstract-title">Abstract</h2><section class="abstract"><p>Actual abstract text.</p></section><div class="ajax-articleAbstract-exclude-regex original-slide">Download slide</div><h2>Results</h2><p>Results text.</p></div>'
    result = extract_markdown(
        html,
        "https://academic.oup.com/article",
        metadata={"title": "Study", "abstract": "Abstract"},
    )
    assert [b.text for b in result.abstract_sections] == ["Actual abstract text."]
    assert result.metadata.get("abstract") != "Abstract"


def test_plos_reference_names_and_author_boundaries_are_separate():
    xml = b"<article><back><ref-list><ref><element-citation><person-group><name><surname>Thomas</surname><given-names>WE</given-names></name><name><surname>Trintchina</surname><given-names>E</given-names></name></person-group>. <article-title>Study</article-title></element-citation></ref></ref-list></back></article>"
    result = parse_plos_xml(xml, source_url="https://journals.plos.org/article")
    assert "Thomas WE, Trintchina E. Study" in result.references[0]["raw"]
    mixed = (
        xml.replace(b"element-citation", b"mixed-citation")
        .replace(b"<person-group>", b"")
        .replace(b"</person-group>", b"")
    )
    result = parse_plos_xml(mixed, source_url="https://journals.plos.org/article")
    assert "Thomas WE, Trintchina E. Study" in result.references[0]["raw"]


def test_royal_html_citation_supersedes_bare_doi_metadata():
    html = '<div class="ref-list"><div class="ref"><span class="label">1</span><div class="ref-body"><span class="surname">Schinckus</span> C. <span class="year">2012</span>. <span class="article-title">Study</span>. <a href="https://doi.org/10.1234/study">DOI</a></div></div></div>'
    result = extract_royal_markdown(
        f'<div class="article-body">{html}</div>',
        "https://royalsocietypublishing.org/article",
        metadata={"references": [{"raw": "10.1234/study", "doi": "10.1234/study"}]},
    ).metadata
    assert "Schinckus" in result["references"][0]["raw"]
    assert result["references"][0]["title"] == "Study"
    existing = {"references": [{"raw": "Schinckus C. Study. 2012."}]}
    assert (
        extract_royal_markdown(
            '<meta name="citation_reference" content="citation_doi=10.1234/study">',
            "https://royalsocietypublishing.org/article",
            metadata=existing,
        ).metadata["references"]
        == existing["references"]
    )


def test_science_unloaded_cited_references_are_reported():
    html = '<article><p>Result <a role="doc-biblioref" href="#R55">55</a>.</p><section id="bibliography"><div class="biblioentry"><div class="citations" id="R1"><div class="citation-content">First reference</div></div></div></section></article>'
    result = reference_payload(
        BeautifulSoup(html, "lxml"), "https://www.science.org/doi/10.1126/example"
    )
    assert result["missing_reference_targets"] == ["R55"]
    assert "reference_targets_missing" in result["quality_flags"]
    assert result["warnings"]


def test_science_missing_reference_flag_reaches_acceptance():
    from paper_fetch.http import HttpTransport
    from paper_fetch.models.schema import FetchEnvelope
    from paper_fetch.providers._registry import provider_bundle
    from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance

    doi = "10.1126/example"
    from tests.support.silverchair import build_html_payload

    metadata = {"doi": doi, "title": "Study"}
    client = provider_bundle("science").client_factory(HttpTransport(), {})
    source = f"""<article><div id="bodymatter"><section><h2>Results</h2>
       <p>{"Measured result. " * 600}<a role="doc-biblioref" href="#R55">55</a></p>
       </section></div></article>"""
    payload = build_html_payload(
        client, source, "https://www.science.org/doi/" + doi, metadata
    )
    article = client.to_article_model(metadata, payload)
    assert "reference_targets_missing" in article.quality.flags
    assert any("R55" in warning for warning in article.quality.warnings)
    acceptance = evaluate_fetch_acceptance(
        FetchEnvelope(
            doi=doi,
            source=article.source,
            article=article,
            quality=Quality(has_fulltext=True),
        ),
        asset_profile="none",
    )
    assert acceptance.overall == "degraded"

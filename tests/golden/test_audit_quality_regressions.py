"""Source-backed audit regressions; historical captures are not live evidence."""

import re
import time
from pathlib import Path
from urllib.parse import urljoin

import pytest
from bs4 import BeautifulSoup

from paper_fetch.models.codec import article_from_payload
from paper_fetch.models.render import render_provider_preview
from paper_fetch.models.schema import Quality
from paper_fetch.providers.acs import AcsClient
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.golden_criteria import golden_criteria_asset
from tests.support.replay import build_article_from_fixture
from tests.support.reviewed_publisher_content import _words

ROOT = Path(__file__).resolve().parents[1] / "fixtures/golden_criteria"


def test_gan_panel_table_rows_survive_final_rendering():
    fixture = golden_corpus_fixture_for_doi("10.48550/arxiv.1406.2661v1")

    source = golden_criteria_asset(
        fixture.doi,
        next(
            key
            for key in fixture.sample["assets"]
            if "official-reacquisition-2026-09-19/raw_sources/" in key
            and key.endswith(".html")
        ),
    ).read_text()
    soup = BeautifulSoup(source, "lxml")
    from paper_fetch.providers.arxiv import ArxivClient
    from tests.support._paper_fetch_support import FixtureHtmlTransport

    atom = BeautifulSoup(
        (
            ROOT
            / "10.48550_arxiv.1406.2661v1/acquisition/source-completion-2026-09-18/002-http_response_entity.xml"
        ).read_bytes(),
        "xml",
    )
    authors = [
        author.find("name").get_text(" ", strip=True)
        for author in atom.find_all("author")
    ]
    assert len(authors) == 8
    client = ArxivClient(FixtureHtmlTransport({}), {})
    payload = client._payload_with_abstract_metadata(
        client._extract_html_payload(
            {"title": fixture.title, "arxiv_id": "1406.2661v1"},
            source.encode(),
            "https://arxiv.org/html/1406.2661v1",
            "text/html",
        ),
        derived_metadata={"arxiv_id": "1406.2661v1"},
        abstract_metadata={"authors": authors},
        metadata_warnings=[],
    )
    enriched_article = client.to_article_model({"doi": fixture.doi}, payload)
    assert enriched_article.metadata.authors == authors
    article = article_from_payload(enriched_article.to_dict())
    cards = article.metadata.author_records
    assert [a.display_name for a in cards] == authors
    continued = soup.select_one(".ltx_role_affiliation .ltx_font_bold")
    assert [n.strip() for n in continued.get_text(strip=True).split(",")] == authors[5:]
    assert all(
        soup.select_one(a.source_selector) is continued.parent for a in cards[5:]
    )
    assert [a.text for a in article.metadata.affiliations] == [
        "Département d’informatique et de recherche opérationnelle",
        "Université de Montréal",
        "Montréal, QC H3C 3J7",
    ]
    for note in article.metadata.author_notes:
        owner = next(
            a for a in cards if note.source_text.startswith(a.display_name + " ")
        )
        assert note.author_ids == [owner.author_id] and owner.note_ids == [
            note.record_id
        ]
    md = article.to_ai_markdown(asset_profile="all", max_tokens="full_text")
    objects = list(article.object_registry.objects.values())
    cursor = 0
    for figure_id in ["S3.F1", "S5.F2"]:
        figure = soup.find(id=figure_id)
        (owner,) = (o for o in objects if figure_id in o.reference_targets)
        assert owner.kind == "figure" and not owner.parts
        panels = [o for o in objects if o.parent_object_id == owner.object_id]
        assert len(panels) == len(figure.select("table td img, table td object")) == 4
        assert all(p.kind == "figure_panel" for p in panels)
        for n, row in enumerate(figure.select("table tr"), 1):
            for m, cell in enumerate(row.find_all("td", recursive=False), 1):
                if media := cell.select_one("img,object"):
                    url = media.get("src") or media["data"]
                    panel = panels.pop(0)
                    assert f"/tr[{n}]/td[{m}]/" in panel.origins[0].source.node_path
                    assert md.count(url) == 1
                    cursor = md.index(url, cursor) + len(url)
                elif label := cell.get_text(" ", strip=True):
                    cursor = md.index("\n" + label + "\n", cursor) + len(label) + 1
        assert not panels
    assert not any(line.strip() == "|" for line in md.splitlines())


def test_forest_body_order_and_extended_table_entry_match_source():
    fixture = golden_corpus_fixture_for_doi("10.1038/s41586-020-1941-5")
    soup = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    article = build_article_from_fixture(fixture)
    md = article.to_ai_markdown(max_tokens="full_text", asset_profile="all")
    assert (
        md.index("Arising from:")
        < md.index("Planting and removal")
        < md.index("The record length")
        < md.index("## Reporting summary")
    )
    assert not article.metadata.abstract
    caption = soup.select_one(".c-article-table__figcaption").get_text(" ", strip=True)
    assert caption in re.sub(r"\.\*\*|\*\*", "", md)
    assert "https://www.nature.com/articles/s41586-020-1941-5/tables/1" in md

    from dataclasses import replace

    from tests.golden_corpus import replay_springer_direct_html

    article, payload = replay_springer_direct_html(
        replace(fixture, asset_profile="body")
    )
    source_url = "https://www.nature.com/articles/s41586-020-1941-5/tables/1"
    assert payload.content.source_inputs.parameters["tables"] == [
        {"url": source_url, "status": "excluded_by_profile"}
    ]
    [table] = [o for o in article.object_registry.objects.values() if o.kind == "table"]
    assert table.region == "supplementary"
    [viewer] = table.representations
    assert (
        viewer.role == "viewer_entry" and viewer.acquisition_status == "not_requested"
    )
    prepared_md = article.to_ai_markdown(asset_profile="all", max_tokens="full_text")
    assert caption in prepared_md.replace("**", "")
    assert source_url in prepared_md


@pytest.mark.parametrize(
    "doi", ["10.1098/rsos.150470", "10.1080/10942912.2019.1597882"]
)
def test_multiline_publisher_title_forms_one_complete_h1(doi):
    from markdown_it import MarkdownIt

    from paper_fetch.providers.royalsocietypublishing import (
        RoyalsocietypublishingClient,
    )
    from paper_fetch.providers.tandf import TandfClient
    from tests.support._paper_fetch_support import FixtureHtmlTransport

    fixture = golden_corpus_fixture_for_doi(doi)
    source = fixture.raw_path.read_text()
    soup = BeautifulSoup(source, "lxml")
    title = soup.h1.get_text(" ", strip=True)
    client_cls = (
        RoyalsocietypublishingClient if doi.startswith("10.1098/") else TandfClient
    )
    client = client_cls(FixtureHtmlTransport({}), {})
    metadata = {"doi": doi, "title": title}
    markdown, extraction = client.extract_markdown(
        source, fixture.source_url, metadata=metadata
    )
    article = client.to_article_model(
        metadata,
        RawFulltextPayload(
            provider=client.name,
            content=ProviderContent(
                route_kind="html",
                content_type="text/html",
                body=source.encode(),
                source_url=fixture.source_url,
                markdown_text=markdown,
                merged_metadata=metadata,
                body_sections=extraction.pop("body_sections"),
                diagnostics={"extraction": extraction},
            ),
        ),
    )
    rendered = article.to_ai_markdown(max_tokens="full_text").split("\n---\n", 1)[1]
    tokens = MarkdownIt().parse(rendered)
    titles = [
        tokens[i + 1].content
        for i, token in enumerate(tokens)
        if token.type == "heading_open" and token.tag == "h1"
    ]
    assert titles == [" ".join(title.split())]


@pytest.mark.parametrize(
    "doi, prefix",
    [("10.1021/acsomega.4c03987", "4.1."), ("10.1021/acsomega.3c06992", "2.1.")],
)
def test_acs_original_multiline_section_is_one_final_heading(doi, prefix):
    from markdown_it import MarkdownIt

    from tests.support._paper_fetch_support import FixtureHtmlTransport

    fixture = golden_corpus_fixture_for_doi(doi)
    source = (
        (
            ROOT
            / "10.1021_acsomega.4c03987/acquisition/template-browser-2026-09-16/000-browser_rendered_dom.html"
        ).read_text()
        if doi.endswith("4c03987")
        else fixture.raw_path.read_text()
    )
    soup = BeautifulSoup(source, "lxml")
    heading = next(
        node for node in soup.select("h2,h3,h4") if node.get_text().startswith(prefix)
    )
    expected = " ".join(heading.get_text(" ", strip=True).split())
    client = AcsClient(FixtureHtmlTransport({}), {})
    metadata = {"doi": doi, "title": fixture.title}
    markdown, extraction = client.extract_markdown(
        source, fixture.source_url, metadata=metadata
    )
    article = client.to_article_model(
        metadata,
        RawFulltextPayload(
            provider="acs",
            content=ProviderContent(
                route_kind="html",
                content_type="text/html",
                source_url=fixture.source_url,
                body=source.encode(),
                markdown_text=markdown,
                merged_metadata=metadata,
                body_sections=extraction.pop("body_sections"),
                diagnostics={"extraction": extraction},
            ),
        ),
    )
    tokens = MarkdownIt().parse(article.to_ai_markdown(max_tokens="full_text"))
    headings = [
        tokens[i + 1].content
        for i, token in enumerate(tokens)
        if token.type == "heading_open"
    ]
    assert expected in headings


@pytest.mark.parametrize("doi", ["10.1111/cas.16117", "10.1111/cas.16395"])
def test_wiley_references_have_one_number_per_citation(doi):
    from paper_fetch.models.builders import build_references
    from paper_fetch.providers._wiley_html import _take_references

    source = golden_criteria_asset(
        doi,
        "acquisition/provenance-repair-2026-09-17/000-browser_rendered_dom.html"
        if doi.endswith("16117")
        else "original.html",
    ).read_text()
    references = build_references(
        _take_references(
            BeautifulSoup(source, "lxml"), "https://onlinelibrary.wiley.com/doi/" + doi
        )
    )
    original = BeautifulSoup(source, "lxml").select("li[data-bib-id]")
    assert original
    for row, reference in zip(original, references, strict=True):
        label = row.find("span", class_="bullet", recursive=False).get_text(strip=True)
        assert reference.label == label
        assert reference.raw.startswith(f"{label}. ")
        assert not re.match(r"^\d+\.\s+\d+\s", reference.raw)


@pytest.mark.parametrize(
    "doi, title",
    [
        (
            "10.5194/acp-1-1-2001",
            "298 K rate coefficients for the reaction of OH with <i>i</i> - C<sub>3</sub> H<sub>7</sub> I, <i>n</i> - C<sub>3</sub> H<sub>7</sub> I and C<sub>3</sub> H<sub>8</sub>",
        ),
        (
            "10.5194/bg-1-1-2004",
            "A field-based method for simultaneous measurements of the δ<sup>18</sup> O and δ<sup>13</sup> C of soil CO<sub>2</sub> efflux",
        ),
    ],
)
def test_copernicus_pdf_identity_accepts_publisher_title_markup(
    doi, title, monkeypatch, tmp_path
):
    from paper_fetch.providers import _pdf_common, copernicus
    from tests.support._paper_fetch_support import FixtureHtmlTransport

    fixture = golden_corpus_fixture_for_doi(doi)
    body = fixture.raw_path.read_bytes()
    results = []
    monkeypatch.setenv(_pdf_common.PDF_MARKDOWN_CACHE_SIZE_ENV_VAR, "0")
    monkeypatch.setattr(
        _pdf_common,
        "render_pdf_markdown_result",
        lambda *a, **kw: _pdf_common.PdfMarkdownRenderResult(
            markdown_text="Opaque converter output", assets=[]
        ),
    )

    def captured_pdf(_transport, candidates, **kwargs):
        expected_identity = (
            kwargs["request"].expected_identity
            if "request" in kwargs
            else kwargs["expected_identity"]
        )
        result = _pdf_common.pdf_fetch_result_from_bytes(
            artifact_dir=tmp_path,
            source_url=candidates[0],
            final_url=candidates[0],
            pdf_bytes=body,
            expected_identity=expected_identity,
        )
        results.append(result)
        return result

    monkeypatch.setattr(copernicus, "fetch_pdf_over_http", captured_pdf)
    attempt = copernicus.CopernicusLandingAttempt(
        doi,
        fixture.source_url,
        fixture.source_url,
        "",
        {},
        {"doi": doi, "title": title},
        [],
        [fixture.source_url],
    )
    payload = copernicus.CopernicusClient(
        FixtureHtmlTransport({}), {}
    )._fetch_pdf_payload(
        attempt,
        warnings=[],
        deadline=time.monotonic() + 60,
    )
    assert results[0].diagnostics["identity"]["status"] == "match"
    assert results[0].diagnostics["identity"]["method"] == "pdf_opening_title"
    assert payload.content.markdown_text == "Opaque converter output"
    assert payload.content.body == body
    assert payload.content.merged_metadata["title"] == title


def test_copernicus_empty_xrefs_match_original_target_labels():
    from paper_fetch.providers._article_markdown_copernicus import parse_copernicus_xml

    fixture = golden_corpus_fixture_for_doi("10.5194/hess-28-1-2024")
    source = fixture.raw_path.read_bytes()
    soup = BeautifulSoup(source, "xml")
    result = parse_copernicus_xml(source, source_url=fixture.source_url)
    markdown = render_provider_preview(result.body_sections)
    assert "(Fig.)" not in markdown
    assert "(Table)" not in markdown
    assert "(Fig. Figure" not in markdown
    assert "(Table Table" not in markdown
    assert "(Fig. 1)" in markdown
    assert "(Table 1)" in markdown
    xrefs = [
        n
        for n in soup.select('xref[ref-type="fig"], xref[ref-type="table"]')
        if not n.get_text(strip=True)
    ]
    assert len(xrefs) >= 11
    for node in xrefs:
        label = soup.find(id=node["rid"]).find("label").get_text(strip=True)
        assert re.sub(r"^(?:Figure|Table)\s+", "", label) in markdown


def test_copernicus_scientific_heading_math_is_retained():
    fixture = golden_corpus_fixture_for_doi("10.5194/acp-24-1-2024")
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "xml")
    assert (
        len(
            [
                t
                for t in source.select("sec > title")
                if t.find("math") and "Singlet" in t.get_text()
            ]
        )
        == 2
    )
    article = build_article_from_fixture(fixture)
    headings = [s.heading for s in article.sections]
    assert (
        sum(
            "$" in heading and "O" in heading and ("^" in heading or "_{" in heading)
            for heading in headings
        )
        >= 2
    )


@pytest.mark.parametrize(
    "doi",
    [
        "10.1093/bioinformatics/btaa823",
        "10.1093/bioinformatics/btaa161",
        "10.1093/bioinformatics/btaa153",
    ],
)
def test_oup_final_abstract_contains_content_once(doi):
    from tests.support.oxford_html import build_oxford_html_article

    fixture = golden_corpus_fixture_for_doi(doi)
    path = (
        golden_criteria_asset(
            doi,
            "acquisition/source-completion-2026-09-18/001-http_response_entity.html",
        )
        if doi.endswith("153")
        else fixture.raw_path
    )
    html = path.read_text()
    original = BeautifulSoup(html, "lxml").select_one("section.abstract")
    article = build_oxford_html_article(html, fixture.source_url, doi)
    assert article.metadata.abstract and article.metadata.abstract != "Abstract"
    blocks = [s for s in article.sections if s.kind == "abstract"]
    assert [s.heading for s in blocks] == [
        "Abstract",
        *[title.get_text(strip=True) for title in original.select(".sec > .title")],
    ]
    markdown = article.to_ai_markdown(max_tokens="full_text")
    assert markdown.splitlines().count("## Abstract") == 1
    assert len(original.select("p")) == sum(bool(s.text) for s in blocks)
    assert not any(s.text == "Abstract" for s in article.sections)


@pytest.mark.parametrize(
    "doi",
    [
        "10.1371/journal.pbio.0040298",
        "10.1371/journal.pone.0026949",
        "10.1371/journal.pcbi.1003118",
    ],
)
def test_plos_original_structured_author_names_remain_separated(doi):
    from paper_fetch.providers.plos import parse_plos_xml

    source = golden_criteria_asset(
        doi, "acquisition/source-completion-2026-09-18/001-http_response_entity.xml"
    ).read_bytes()
    soup = BeautifulSoup(source, "xml")
    extraction = parse_plos_xml(
        source, source_url="https://journals.plos.org/article/file?id=" + doi
    )
    assert extraction is not None
    originals = soup.select("ref-list > ref")
    assert len(originals) == len(extraction.references) > 0
    names_checked = 0
    for original, ref in zip(originals, extraction.references, strict=True):
        for name in original.select("name"):
            expected = " ".join(
                " ".join(c.get_text(strip=True).split())
                for c in name.find_all(recursive=False)
            )
            assert re.search(
                r"(?<!\w)" + re.escape(expected) + r"(?!\w)", ref["raw"]
            ), (expected, ref["raw"])
            names_checked += 1
    assert names_checked > 0


@pytest.mark.parametrize("missing_table", [False, True])
def test_acs_table_graphic_counts_toward_strict_local_acceptance(
    tmp_path, missing_table
):
    from paper_fetch.models.schema import FetchEnvelope
    from paper_fetch.quality.assets import build_asset_quality_summary
    from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance

    fixture = golden_corpus_fixture_for_doi("10.1021/acsomega.4c03987")
    from tests.support.silverchair import build_html_payload

    source = (
        ROOT
        / "10.1021_acsomega.4c03987/acquisition/template-browser-2026-09-16/000-browser_rendered_dom.html"
    ).read_text()
    url = "https://pubs.acs.org/doi/10.1021/acsomega.4c03987"
    metadata = {"doi": fixture.doi, "title": fixture.title}
    client = AcsClient(None, {})
    payload = build_html_payload(client, source, url, metadata)
    page = BeautifulSoup(source, "lxml")
    controls = page.select("img.content-image[data-src]")
    images = [
        img["data-src"]
        for img in controls
        if not img.find_parent(class_=["fig-modal", "table-modal"])
    ]
    assets = [
        a
        for a in client.inventory_for_profile(payload.content, "body")
        if not a.get("no_binary_required")
    ]
    assert [a["preview_url"] for a in assets] == images
    from paper_fetch.extraction.html.assets import (
        FIGURE_KIND,
        AssetDownloadOptions,
        download_assets,
    )
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
    from tests.support.wiley_page_assets import png_bytes

    # As in the original controlled strict-local test, the bitmaps are mock
    # responses. Exercise actual downloads to retain the request/byte binding.
    responses = {
        url: http_response(url, png_bytes(320 + index), "image/png")
        for index, url in enumerate(images)
        if not (missing_table and "ao4c03987_0009" in url)
    }
    result = download_assets(
        FIGURE_KIND,
        FixtureHtmlTransport(responses),
        article_id=fixture.doi,
        assets=assets,
        output_dir=tmp_path,
        user_agent="offline test",
        asset_profile="body",
        options=AssetDownloadOptions(asset_download_concurrency=1),
    )
    assert len(result["asset_failures"]) == int(missing_table)
    article = client.to_article_model(
        metadata, payload, downloaded_assets=result["assets"]
    )
    images = [a for a in article.assets if "ao4c03987_0009" in str(a.original_url)]
    assert len(images) == 1
    structured = [
        obj
        for obj in article.object_registry.objects.values()
        if obj.kind == "table" and obj.parts
    ]
    assert len(structured) == 1
    (link,) = page.select(".widget-ArticleDataSupplements .dataSuppLink a[href]")
    (supplement,) = [a for a in article.assets if a.kind == "supplementary"]
    assert supplement.original_url == urljoin(url, link["href"])
    assert not supplement.path
    assert len(article.assets) == len(assets) + len(structured) + 1 == 13
    rendered = article.to_ai_markdown(asset_profile="all", max_tokens="full_text")
    if not missing_table:
        assert "silverchair-cdn.com" not in rendered
        assert images[0].path in rendered
    article.quality.asset_summary = build_asset_quality_summary(
        article.assets, asset_profile="body", archive_enabled=True
    )
    acceptance = evaluate_fetch_acceptance(
        FetchEnvelope(
            doi=fixture.doi,
            source=article.source,
            article=article,
            quality=Quality(has_fulltext=True),
        ),
        asset_profile="body",
        require_local_body_assets=True,
    )
    # The complete inventory includes one structural table and an attachment,
    # both outside the 11 binary obligations in the requested body profile.
    assert len(page.select(".table-wrap > .table-modal table")) == 1
    assert len(article.object_registry.asset_rows()) == 13
    assert acceptance.asset.discovered == len(assets) + len(structured) == 12
    assert acceptance.asset.body_assets.discovered == 11
    assert acceptance.asset.media_obligations["body"] == 11
    assert acceptance.asset.local == (10 if missing_table else 11)
    assert acceptance.asset.local_body_assets_satisfied is (not missing_table)
    if missing_table:
        assert acceptance.overall != "complete"


def test_science_complete_captured_bibliography_covers_reference_55():
    from paper_fetch.providers.atypon_browser_workflow import (
        extract_atypon_browser_workflow_markdown,
    )

    source = (
        ROOT
        / "10.1126_science.abo2812/acquisition/template-browser-2026-09-16/000-browser_rendered_dom.html"
    ).read_text()
    _, extraction = extract_atypon_browser_workflow_markdown(
        source, "https://www.science.org/doi/10.1126/science.abo2812", "science"
    )
    assert len(extraction["references"]) == 100
    assert "Dead Sea" in extraction["references"][54]["raw"]
    assert not extraction.get("missing_reference_targets")


@pytest.mark.parametrize(
    "doi", ["10.1098/rsos.201188", "10.1098/rsta.2020.0108", "10.1098/rsos.201200"]
)
def test_royal_source_citation_fields_override_metadata_dois(doi):
    from paper_fetch.providers._royalsocietypublishing_html import (
        extract_markdown,
    )

    source = golden_criteria_asset(
        doi, "acquisition/source-completion-2026-09-18/001-browser_rendered_dom.html"
    ).read_text()
    soup = BeautifulSoup(source, "lxml")
    originals = soup.select(".ref-list .ref")
    result = extract_markdown(
        source,
        "https://royalsocietypublishing.org/doi/" + doi,
        metadata={
            "references": [{"raw": "10.1234/metadata", "doi": "10.1234/metadata"}]
        },
    ).metadata
    assert len(originals) == len(result["references"])
    for original, reference in zip(originals, result["references"], strict=True):
        for symbol in original.select('math mi[mathvariant="double-struck"]'):
            symbol.string = r"\mathbb{" + symbol.get_text(strip=True) + "}"
        for field in original.select(".surname, .article-title, .year"):
            assert _words(field.get_text(" ", strip=True)) in _words(reference["raw"])

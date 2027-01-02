from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from unittest import mock

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.image_payloads import image_mime_type_from_bytes
from paper_fetch.providers.frontiers import FrontiersClient
from paper_fetch.reason_codes import PDF_FALLBACK
from paper_fetch.tracing import trace_event
from tests.support._atypon_browser_workflow_provider_support import png_header
from tests.support._paper_fetch_support import (
    FixtureHtmlTransport,
    build_pdf_bytes,
    http_response,
)
from tests.support.trace import trace_facts

DOI = "10.3389/fmars.2023.1101972"
LEGACY_FULL_URL = f"https://www.frontiersin.org/articles/{DOI}/full"
CANONICAL_FULL_URL = (
    f"https://www.frontiersin.org/journals/marine-science/articles/{DOI}/full"
)
XML_URL = f"https://www.frontiersin.org/journals/marine-science/articles/{DOI}/xml"
PDF_URL = f"https://www.frontiersin.org/journals/marine-science/articles/{DOI}/pdf"
IMAGE_URL = "https://www.frontiersin.org/files/Articles/1101972/xml-images/fmars-10-1101972-g001.webp"
SUPPLEMENT_URL = (
    "https://www.frontiersin.org/files/Articles/1101972/supplementary-material/"
    "Table_1.docx"
)
SUPPLEMENT_API_URL = (
    "https://www.frontiersin.org/api/v4/articles/1101972/supplemental-data"
)
TARGET_DOI = "10.3389/fpls.2020.01216"
TARGET_CANONICAL_FULL_URL = (
    f"https://www.frontiersin.org/journals/plant-science/articles/{TARGET_DOI}/full"
)
TARGET_XML_URL = (
    f"https://www.frontiersin.org/journals/plant-science/articles/{TARGET_DOI}/xml"
)
TARGET_IMAGE_STEMS = tuple(f"fpls-11-01216-g{index:03d}" for index in range(1, 6))
TARGET_IMAGE_URLS = tuple(
    f"https://www.frontiersin.org/files/Articles/569407/xml-images/{stem}.webp"
    for stem in TARGET_IMAGE_STEMS
)
TARGET_WRONG_IMAGE_URLS = tuple(
    f"https://www.frontiersin.org/files/Articles/01216/xml-images/{stem}.webp"
    for stem in TARGET_IMAGE_STEMS
)
WEBP_1X1 = bytes.fromhex(
    "52494646220000005745425056503820160000003001009d012a010001000140262500"
    "4e8021f000fefee0000000"
)


def _landing_html() -> bytes:
    return f"""<!doctype html>
<html>
  <head>
    <title>Frontiers | Ocean acidification and warming modify stimulatory benthos effects</title>
    <meta name="citation_doi" content="{DOI}">
    <meta name="citation_title" content="Ocean acidification and warming modify stimulatory benthos effects">
    <meta name="citation_journal_title" content="Frontiers in Marine Science">
    <meta name="citation_pdf_url" content="{PDF_URL}">
    <meta property="og:url" content="{CANONICAL_FULL_URL}">
  </head>
  <body><main class="ArticleDetailsV4__main">Frontiers article page</main></body>
</html>
""".encode()


def _target_landing_html() -> bytes:
    images = "\n".join(
        f"""
    <img
      src="https://www.frontiersin.org/api/ipx/w=680&amp;f=webp/{url}"
      data-original="{url}"
      data-preview="https://www.frontiersin.org/files/Articles/569407/image_m/{stem}.jpg"
    />
"""
        for stem, url in zip(TARGET_IMAGE_STEMS, TARGET_IMAGE_URLS, strict=True)
    )
    return f"""<!doctype html>
<html>
  <head><meta name="citation_doi" content="{TARGET_DOI}"></head>
  <body>{images}</body>
</html>
""".encode()


def _target_frontiers_xml() -> bytes:
    body = " ".join(
        [
            "This Frontiers plant-science article contains complete methods, results, and discussion text.",
            "The fixture preserves enough body prose for canonical JATS full-text acceptance.",
        ]
        * 18
    )
    figures = "\n".join(
        f"""
      <fig id="f{index}">
        <label>Figure {index}</label>
        <caption><p>Target Frontiers figure {index}.</p></caption>
        <graphic mimetype="image" mime-subtype="tiff" xlink:href="{stem}.tif"/>
      </fig>
"""
        for index, stem in enumerate(TARGET_IMAGE_STEMS, start=1)
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<article xmlns:xlink="http://www.w3.org/1999/xlink" article-type="research-article">
  <front>
    <journal-meta>
      <journal-title>Frontiers in Plant Science</journal-title>
      <publisher><publisher-name>Frontiers Media S.A.</publisher-name></publisher>
    </journal-meta>
    <article-meta>
      <article-id pub-id-type="doi">{TARGET_DOI}</article-id>
      <title-group><article-title>Target Frontiers plant-science article</article-title></title-group>
      <pub-date pub-type="epub"><year>2020</year></pub-date>
      <abstract><p>Target Frontiers article abstract.</p></abstract>
    </article-meta>
  </front>
  <body>
    <sec id="s1">
      <title>Results</title>
      <p>{body}</p>
      {figures}
    </sec>
  </body>
</article>
""".encode()


def _frontiers_xml(
    *,
    table_xml: str | None = None,
    supplementary_href: str = "Table_1.docx",
) -> bytes:
    body = " ".join(
        [
            "Frontiers XML full text includes reproducible article body content, methods, results, and discussion.",
            "The sediment functioning experiment reports macrofauna survival, oxygen fluxes, and nutrient cycling.",
        ]
        * 18
    )
    table_xml = (
        table_xml
        or """
      <table-wrap id="t1">
        <label>Table 1</label>
        <caption><p>Experimental seawater temperature conditions.</p></caption>
        <table>
          <thead>
            <tr><th colspan="3"><italic>Lanice conchilega</italic></th></tr>
          </thead>
          <tbody>
            <tr><th>Variable</th><th>Low</th><th>High</th></tr>
            <tr><td>seawater temperature</td><td>16</td><td>20</td></tr>
            <tr><th colspan="3"><italic>Abra alba</italic></th></tr>
            <tr><td>salinity</td><td>34</td><td>35</td></tr>
          </tbody>
        </table>
      </table-wrap>
"""
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<article xmlns:xlink="http://www.w3.org/1999/xlink" article-type="research-article">
  <front>
    <journal-meta>
      <journal-title>Frontiers in Marine Science</journal-title>
      <publisher><publisher-name>Frontiers Media S.A.</publisher-name></publisher>
    </journal-meta>
    <article-meta>
      <article-id pub-id-type="doi">{DOI}</article-id>
      <title-group>
        <article-title>Ocean acidification and warming modify stimulatory benthos effects</article-title>
      </title-group>
      <contrib-group>
        <contrib contrib-type="author"><name><given-names>Ellen</given-names><surname>Vlaminck</surname></name></contrib>
        <contrib contrib-type="author"><name><given-names>Tom</given-names><surname>Moens</surname></name></contrib>
      </contrib-group>
      <pub-date pub-type="epub"><day>20</day><month>02</month><year>2023</year></pub-date>
      <abstract><p>Many macrofauna have a stimulatory effect on sediment functioning.</p></abstract>
    </article-meta>
  </front>
  <body>
    <sec id="s1">
      <title>Introduction</title>
      <p>{body}</p>
      <fig id="f1">
        <label>Figure 1</label>
        <caption><p>Effects of temperature and pH on survival rate.</p></caption>
        <graphic mimetype="image" mime-subtype="tiff" xlink:href="fmars-10-1101972-g001.tif"/>
      </fig>
      {table_xml}
    </sec>
    <sec id="s2">
      <title>Results</title>
      <p>The Frontiers XML parser should preserve result paragraphs and references.</p>
    </sec>
    <sec id="s10" sec-type="supplementary-material">
      <title>Supplementary material</title>
      <p>The Supplementary Material for this article can be found online.</p>
      <supplementary-material xlink:href="{supplementary_href}" id="SM1" mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document"/>
    </sec>
  </body>
  <back>
    <ref-list>
      <ref id="B1"><label>1</label><mixed-citation>Example A. Frontiers reference title. 2023.</mixed-citation></ref>
    </ref-list>
  </back>
</article>
""".encode()


def _frontiers_transport(
    extra: dict[str, dict[str, object]] | None = None,
) -> FixtureHtmlTransport:
    responses: dict[str, dict[str, object]] = {
        LEGACY_FULL_URL: http_response(
            LEGACY_FULL_URL,
            b"",
            "text/html",
            status_code=302,
            headers={"location": CANONICAL_FULL_URL},
        ),
        CANONICAL_FULL_URL: http_response(
            CANONICAL_FULL_URL, _landing_html(), "text/html"
        ),
    }
    responses.update(extra or {})
    return FixtureHtmlTransport(responses)


def test_frontiers_xml_route_fetches_canonical_jats_and_rewrites_figure_url() -> None:
    transport = _frontiers_transport(
        {XML_URL: http_response(XML_URL, _frontiers_xml(), "text/xml")}
    )
    client = FrontiersClient(transport, {})

    raw_payload = client.fetch_raw_fulltext(DOI, {"doi": DOI})
    article = client.to_article_model({"doi": DOI}, raw_payload)

    assert raw_payload.content is not None
    assert raw_payload.content.route_kind == "xml"
    assert raw_payload.content.merged_metadata is not None
    assert raw_payload.content.merged_metadata["landing_page_url"] == CANONICAL_FULL_URL
    assert raw_payload.content.source_url == XML_URL
    assert raw_payload.content.markdown_text is None
    markdown = article.to_ai_markdown(asset_profile="all")
    rendered_markdown = article.to_ai_markdown(
        include_refs="all",
        asset_profile="body",
        max_tokens="full_text",
    )
    # markdown-review: purpose=structure doi=10.3389/fmars.2023.1101972
    # markdown-review: purpose=table doi=10.3389/fmars.2023.1101972
    # markdown-review: purpose=figure doi=10.3389/fmars.2023.1101972
    # markdown-review: purpose=supplementary doi=10.3389/fmars.2023.1101972
    # markdown-review: purpose=references doi=10.3389/fmars.2023.1101972
    assert "## Abstract" in rendered_markdown
    assert (
        "Ocean acidification and warming modify stimulatory benthos effects"
        in rendered_markdown
    )
    assert "seawater temperature" in markdown
    table = BeautifulSoup(markdown, "html.parser").table
    assert table.thead.th["colspan"] == "3"
    assert table.thead.th.em.text == "Lanice conchilega"
    assert [
        [c.get_text() for c in row.find_all(["td", "th"])]
        for row in table.tbody.find_all("tr")
    ] == [
        ["Variable", "Low", "High"],
        ["seawater temperature", "16", "20"],
        ["Abra alba"],
        ["salinity", "34", "35"],
    ]
    assert table.tbody.find_all("tr")[2].th["colspan"] == "3"
    assert table.tbody.find_all("tr")[2].th.em.text == "Abra alba"
    assert "Effects of temperature and pH" in markdown
    assert "Supplementary material" in markdown
    assert "Frontiers reference title" in rendered_markdown
    assert IMAGE_URL in markdown
    assert "Download PDF" not in rendered_markdown
    assert "Article metrics" not in rendered_markdown
    assert "Google Scholar" not in rendered_markdown
    assert "fmars-10-1101972-g001.tif" not in markdown
    assert trace_facts(trace_event("fulltext", "frontiers_xml", "ok")) in trace_facts(
        article.trace
    )
    assert article.source == "frontiers_xml"
    assert article.quality.content_kind == "fulltext"
    assert article.quality.semantic_losses.table_layout_degraded_count == 0
    assert article.quality.semantic_losses.table_semantic_loss_count == 0
    assert "table_layout_degraded" not in article.quality.flags
    assert not any(
        "merged-cell structure" in warning for warning in article.quality.warnings
    )
    assert article.metadata.journal == "Frontiers in Marine Science"
    assert article.assets[0].original_url == IMAGE_URL


def test_frontiers_canonical_xml_route_does_not_request_landing_page() -> None:
    transport = FixtureHtmlTransport(
        {XML_URL: http_response(XML_URL, _frontiers_xml(), "text/xml")}
    )
    client = FrontiersClient(transport, {})

    raw_payload = client.fetch_raw_fulltext(
        DOI,
        {"doi": DOI, "landing_page_url": CANONICAL_FULL_URL},
    )

    assert raw_payload.content is not None
    assert raw_payload.content.route_kind == "xml"
    assert [call["url"] for call in transport.calls] == [XML_URL]
    assert raw_payload.content.diagnostics is not None
    assert raw_payload.content.diagnostics["route_discovery"] == {
        "reason": "metadata_canonical",
        "landing_requested": False,
    }


@mock.patch(
    "paper_fetch.providers._pdf_common._render_default_pdf_markdown",
    new=lambda *a, **k: "Mock converter output. " * 120,
)
def test_frontiers_direct_pdf_fallback_does_not_request_landing_page() -> None:
    transport = FixtureHtmlTransport(
        {
            XML_URL: http_response(
                XML_URL,
                b"<!doctype html><html>Not XML</html>",
                "text/html",
            ),
            PDF_URL: http_response(
                PDF_URL,
                build_pdf_bytes(["doi:" + DOI, "Article body."]),
                "application/pdf",
            ),
        }
    )
    client = FrontiersClient(transport, {})

    raw_payload = client.fetch_raw_fulltext(
        DOI,
        {"doi": DOI, "landing_page_url": CANONICAL_FULL_URL},
    )

    assert raw_payload.content is not None
    assert raw_payload.content.route_kind == PDF_FALLBACK
    assert [call["url"] for call in transport.calls] == [XML_URL, PDF_URL]
    assert raw_payload.content.diagnostics is not None
    assert raw_payload.content.diagnostics["route_discovery"] == {
        "reason": "metadata_canonical",
        "landing_requested": False,
    }


def test_frontiers_jats_semantically_expands_non_global_table_spans() -> None:
    table_xml = """
      <table-wrap id="t1">
        <label>Table 1</label>
        <caption><p>Span conversion example.</p></caption>
        <table>
          <thead>
            <tr>
              <th rowspan="2">Metric</th>
              <th colspan="2">Period</th>
            </tr>
            <tr><th>Low</th><th>High</th></tr>
          </thead>
          <tbody>
            <tr><td rowspan="2">CO<sub>2</sub></td><td>1</td><td>2</td></tr>
            <tr><td>3</td><td>4</td></tr>
          </tbody>
        </table>
      </table-wrap>
"""
    transport = _frontiers_transport(
        {
            XML_URL: http_response(
                XML_URL,
                _frontiers_xml(table_xml=table_xml),
                "text/xml",
            )
        }
    )
    client = FrontiersClient(transport, {})

    raw_payload = client.fetch_raw_fulltext(DOI, {"doi": DOI})
    article = client.to_article_model({"doi": DOI}, raw_payload)

    assert raw_payload.content is not None
    markdown = article.to_ai_markdown(asset_profile="body")
    table = BeautifulSoup(markdown, "html.parser").table
    assert [t.get_text() for t in table.thead.find_all("th")] == [
        "Metric",
        "Period",
        "Low",
        "High",
    ]
    assert table.thead.th["rowspan"] == "2"
    assert table.thead.find_all("th")[1]["colspan"] == "2"
    assert table.tbody.td.sub.text == "2"
    assert table.tbody.td["rowspan"] == "2"
    assert [
        [c.text for c in row.find_all("td")] for row in table.tbody.find_all("tr")
    ] == [["CO2", "1", "2"], ["3", "4"]]
    assert article.quality.semantic_losses.table_layout_degraded_count == 0
    assert article.quality.semantic_losses.table_semantic_loss_count == 0
    assert "table_layout_degraded" not in article.quality.flags
    assert "table_semantic_loss" not in article.quality.flags
    assert raw_payload.content.diagnostics is not None
    assert raw_payload.content.diagnostics["extraction"]["conversion_notes"] == []


def test_frontiers_jats_supports_cals_named_table_spans() -> None:
    table_xml = """
      <table-wrap id="t1">
        <label>Table 1</label>
        <caption><p>CALS named span example.</p></caption>
        <table>
          <tgroup cols="3">
            <colspec colname="c1"/>
            <colspec colname="c2"/>
            <colspec colname="c3"/>
            <thead>
              <row>
                <entry colname="c1" morerows="1">Metric</entry>
                <entry namest="c2" nameend="c3">Period</entry>
              </row>
              <row>
                <entry colname="c2">Low</entry>
                <entry colname="c3">High</entry>
              </row>
            </thead>
            <tbody>
              <row>
                <entry colname="c1">CO<sub>2</sub></entry>
                <entry colname="c2">1</entry>
                <entry colname="c3">2</entry>
              </row>
            </tbody>
          </tgroup>
        </table>
      </table-wrap>
"""
    transport = _frontiers_transport(
        {
            XML_URL: http_response(
                XML_URL,
                _frontiers_xml(table_xml=table_xml),
                "text/xml",
            )
        }
    )
    client = FrontiersClient(transport, {})

    raw_payload = client.fetch_raw_fulltext(DOI, {"doi": DOI})
    article = client.to_article_model({"doi": DOI}, raw_payload)

    assert raw_payload.content is not None
    markdown = article.to_ai_markdown(asset_profile="body")
    table = BeautifulSoup(markdown, "html.parser").table
    assert [t.get_text() for t in table.thead.find_all("th")] == [
        "Metric",
        "Period",
        "Low",
        "High",
    ]
    assert table.thead.th["rowspan"] == "2"
    assert table.thead.find_all("th")[1]["colspan"] == "2"
    assert table.tbody.td.sub.text == "2"
    assert [c.text for c in table.tbody.find_all("td")] == ["CO2", "1", "2"]
    assert article.quality.semantic_losses.table_layout_degraded_count == 0
    assert article.quality.semantic_losses.table_fallback_count == 0
    assert article.quality.semantic_losses.table_semantic_loss_count == 0


def test_frontiers_jats_headerless_invalid_span_keeps_first_data_row() -> None:
    table_xml = """
      <table-wrap id="t1">
        <label>Table 1</label>
        <caption><p>Headerless malformed span example.</p></caption>
        <table>
          <tbody>
            <tr><td rowspan="invalid">first row</td><td>1</td></tr>
            <tr><td>second row</td><td>2</td></tr>
          </tbody>
        </table>
      </table-wrap>
"""
    transport = _frontiers_transport(
        {
            XML_URL: http_response(
                XML_URL,
                _frontiers_xml(table_xml=table_xml),
                "text/xml",
            )
        }
    )
    client = FrontiersClient(transport, {})

    raw_payload = client.fetch_raw_fulltext(DOI, {"doi": DOI})
    article = client.to_article_model({"doi": DOI}, raw_payload)

    assert raw_payload.content is not None
    markdown = article.to_ai_markdown(asset_profile="body")
    table = BeautifulSoup(markdown, "html.parser").table
    assert table.get("data-grid-status") == "unresolved"
    assert table.thead is None and table.td.get("rowspan") is None
    assert table.td["data-source-rowspan"] == "invalid"
    assert [[c.text for c in row.find_all("td")] for row in table.find_all("tr")] == [
        ["first row", "1"],
        ["second row", "2"],
    ]
    assert article.quality.semantic_losses.table_layout_degraded_count == 1
    assert article.quality.semantic_losses.table_semantic_loss_count == 0
    assert raw_payload.content.diagnostics["extraction"]["conversion_notes"] == [
        "- Table 1 The source rows and cells are shown in physical order because column assignments could not be verified."
    ]


def test_frontiers_asset_download_resolves_xml_image_filename(tmp_path: Path) -> None:
    image_body = png_header(8, 8) + b"frontiers-figure"
    transport = _frontiers_transport(
        {
            XML_URL: http_response(XML_URL, _frontiers_xml(), "text/xml"),
            IMAGE_URL: http_response(IMAGE_URL, image_body, "image/webp"),
        }
    )
    client = FrontiersClient(transport, {})
    raw_payload = client.fetch_raw_fulltext(DOI, {"doi": DOI})
    article = client.to_article_model({"doi": DOI}, raw_payload)
    first_figure = next(
        asset.__dict__ for asset in article.assets if asset.kind == "figure"
    )
    raw_payload.content = replace(raw_payload.content, extracted_assets=[first_figure])

    # asset-download-contract: provider=frontiers
    result = client.download_related_assets(
        DOI,
        {"doi": DOI},
        raw_payload,
        tmp_path,
        asset_profile="body",
    )

    assert result["asset_failures"] == []
    assert result["assets"][0]["download_url"] == IMAGE_URL
    assert result["assets"][0]["downloaded_bytes"] == len(image_body)
    path = Path(result["assets"][0]["path"])
    assert path.read_bytes() == image_body

    article_with_assets = client.to_article_model(
        {"doi": DOI},
        raw_payload,
        downloaded_assets=list(result["assets"]),
    )
    rendered = article_with_assets.to_ai_markdown(
        include_refs="all",
        asset_profile="body",
        max_tokens="full_text",
    )
    assert f"![Figure 1]({path})" in rendered
    assert IMAGE_URL not in rendered


def test_frontiers_asset_download_uses_landing_page_original_images(
    tmp_path: Path,
) -> None:
    responses = {
        TARGET_XML_URL: http_response(
            TARGET_XML_URL,
            _target_frontiers_xml(),
            "text/xml",
        ),
        TARGET_CANONICAL_FULL_URL: http_response(
            TARGET_CANONICAL_FULL_URL,
            _target_landing_html(),
            "text/html",
        ),
        **{
            url: http_response(url, WEBP_1X1, "image/webp") for url in TARGET_IMAGE_URLS
        },
    }
    transport = FixtureHtmlTransport(responses)
    client = FrontiersClient(transport, {})
    metadata = {
        "doi": TARGET_DOI,
        "landing_page_url": TARGET_CANONICAL_FULL_URL,
    }

    # asset-download-contract: provider=frontiers
    result = client.fetch_result(
        TARGET_DOI,
        metadata,
        tmp_path,
        asset_profile="body",
    )

    requested_urls = [str(call["url"]) for call in transport.calls]
    assert requested_urls[0] == TARGET_XML_URL
    assert requested_urls.count(TARGET_CANONICAL_FULL_URL) == 1
    assert set(TARGET_IMAGE_URLS).issubset(requested_urls)
    assert not set(TARGET_WRONG_IMAGE_URLS).intersection(requested_urls)
    assert result.content is not None
    assert result.content.markdown_text is None
    assert (
        tuple(
            row["url"]
            for row in result.content.extracted_assets
            if row["kind"] == "figure"
        )
        == TARGET_IMAGE_URLS
    )
    assert result.artifacts.asset_failures == []
    assert len(result.artifacts.assets) == 5
    assert {asset["download_url"] for asset in result.artifacts.assets} == set(
        TARGET_IMAGE_URLS
    )

    local_paths: list[Path] = []
    for asset in result.artifacts.assets:
        assert asset["download_tier"] == "full_size"
        assert asset["full_size_url"] == asset["download_url"]
        path = Path(asset["path"])
        local_paths.append(path)
        assert path.exists()
        assert path.stat().st_size == len(WEBP_1X1)
        assert image_mime_type_from_bytes(path.read_bytes()) == "image/webp"

    rendered = result.article.to_ai_markdown(
        include_refs="all",
        asset_profile="body",
        max_tokens="full_text",
    )
    assert all(str(path) in rendered for path in local_paths)
    assert not any(url in rendered for url in TARGET_IMAGE_URLS)
    assert not any(url in rendered for url in TARGET_WRONG_IMAGE_URLS)

    # A failed transfer must still identify this figure by its own landing URL.
    from paper_fetch.models.markdown import iter_markdown_images
    from paper_fetch.providers.base import RawFulltextPayload

    missing = result.content.extracted_assets[-1]
    partial = client.to_article_model(
        metadata,
        RawFulltextPayload(client.name, result.content),
        downloaded_assets=list(result.artifacts.assets[:-1]),
        asset_failures=[{**missing, "reason": "http_502"}],
    )
    links = [
        i.url
        for i in iter_markdown_images(partial.to_ai_markdown(asset_profile="body"))
    ]
    assert links == [*map(str, local_paths[:-1]), TARGET_IMAGE_URLS[-1]]


def test_frontiers_supplementary_assets_respect_profile_and_archive_state(
    tmp_path: Path,
) -> None:
    supplement_body = b"PK\x03\x04frontiers-supplement"
    transport = FixtureHtmlTransport(
        {
            XML_URL: http_response(
                XML_URL,
                _frontiers_xml(supplementary_href=SUPPLEMENT_URL),
                "text/xml",
            ),
            SUPPLEMENT_URL: http_response(
                SUPPLEMENT_URL,
                supplement_body,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ),
        }
    )
    client = FrontiersClient(transport, {})
    raw_payload = client.fetch_raw_fulltext(
        DOI,
        {"doi": DOI, "landing_page_url": CANONICAL_FULL_URL},
    )
    assert raw_payload.content is not None
    supplement = next(
        asset
        for asset in raw_payload.content.extracted_assets
        if asset.get("kind") == "supplementary"
    )
    raw_payload.content = replace(
        raw_payload.content,
        extracted_assets=[supplement],
    )

    body_result = client.download_related_assets(
        DOI,
        {"doi": DOI},
        raw_payload,
        tmp_path / "body",
        asset_profile="body",
    )
    all_result = client.download_related_assets(
        DOI,
        {"doi": DOI},
        raw_payload,
        tmp_path / "all",
        asset_profile="all",
    )

    assert body_result == {"assets": [], "asset_failures": []}
    assert all_result["asset_failures"] == []
    assert all_result["assets"][0]["download_url"] == SUPPLEMENT_URL
    assert all_result["assets"][0]["downloaded_bytes"] == len(supplement_body)
    assert Path(all_result["assets"][0]["path"]).read_bytes() == supplement_body
    assert [call["url"] for call in transport.calls].count(SUPPLEMENT_URL) == 1


def test_frontiers_unresolved_supplementary_asset_maps_to_landing_anchor(
    tmp_path: Path,
) -> None:
    transport = FixtureHtmlTransport(
        {
            XML_URL: http_response(XML_URL, _frontiers_xml(), "text/xml"),
            SUPPLEMENT_API_URL: http_response(
                SUPPLEMENT_API_URL, b"[]", "application/json"
            ),
        }
    )
    client = FrontiersClient(transport, {})
    raw_payload = client.fetch_raw_fulltext(
        DOI,
        {"doi": DOI, "landing_page_url": CANONICAL_FULL_URL},
    )

    assert raw_payload.content is not None
    supplement = next(
        asset
        for asset in raw_payload.content.extracted_assets
        if asset.get("kind") == "supplementary"
    )
    assert supplement["archive_state"] == "not_archived"
    assert supplement["link"] == f"{CANONICAL_FULL_URL}#supplementary-material"
    raw_payload.content = replace(
        raw_payload.content,
        extracted_assets=[supplement],
    )

    result = client.download_related_assets(
        DOI,
        {"doi": DOI},
        raw_payload,
        tmp_path,
        asset_profile="all",
    )

    assert result["assets"] == []
    assert result["asset_failures"] == [
        {
            "kind": "supplementary",
            "source_href": "Table_1.docx",
            "source_url": "Table_1.docx",
            "reason": "supplementary_url_unresolved",
            "message": "Frontiers supplementary entry did not expose a downloadable URL.",
        }
    ]
    assert [call["url"] for call in transport.calls] == [
        XML_URL,
        CANONICAL_FULL_URL,
        SUPPLEMENT_API_URL,
    ]


@mock.patch(
    "paper_fetch.providers._pdf_common._render_default_pdf_markdown",
    new=lambda *a, **k: "Mock converter output. " * 120,
)
def test_frontiers_pdf_fallback_rejects_html_xml_candidate() -> None:
    transport = _frontiers_transport(
        {
            XML_URL: http_response(
                XML_URL, b"<!doctype html><html>Not XML</html>", "text/html"
            ),
            PDF_URL: http_response(
                PDF_URL,
                build_pdf_bytes(["doi:" + DOI, "Article body."]),
                "application/pdf",
            ),
        }
    )
    client = FrontiersClient(transport, {})

    raw_payload = client.fetch_raw_fulltext(DOI, {"doi": DOI})
    article = client.to_article_model({"doi": DOI}, raw_payload)

    assert raw_payload.content is not None
    assert raw_payload.content.route_kind == PDF_FALLBACK
    markdown = raw_payload.content.markdown_text or ""
    # markdown-review: purpose=pdf_fallback doi=10.3389/fmars.2023.1101972
    assert markdown == "Mock converter output. " * 120
    assert "Access Denied" not in markdown
    assert article.source == "frontiers_pdf"
    assert trace_facts(trace_event("fulltext", "frontiers_xml", "fail")) in trace_facts(
        article.trace
    )
    assert trace_facts(
        trace_event("fulltext", "frontiers_pdf_fallback", "ok")
    ) in trace_facts(article.trace)


def test_frontiers_catalog_routes_domain_publisher_and_doi_signals() -> None:
    from paper_fetch import publisher_identity
    from paper_fetch.provider_catalog import PROVIDER_CATALOG, provider_for_source

    spec = PROVIDER_CATALOG["frontiers"]
    assert spec.domains == ("www.frontiersin.org", "frontiersin.org")
    assert "10.3389/" in spec.doi_prefixes
    assert publisher_identity.infer_provider_from_doi(DOI) == "frontiers"
    assert publisher_identity.infer_provider_from_url(CANONICAL_FULL_URL) == "frontiers"
    assert (
        publisher_identity.infer_provider_from_publisher("Frontiers Media S.A.")
        == "frontiers"
    )
    assert provider_for_source("frontiers_xml") == "frontiers"
    assert provider_for_source("frontiers_pdf") == "frontiers"


@pytest.mark.parametrize(
    "entries, expected_count",
    [
        ([{"name": "Table 1.DOCX", "downloadUrl": SUPPLEMENT_URL}], 1),
        ([{"name": "Table_2.docx", "downloadUrl": SUPPLEMENT_URL}], 0),
        (
            [
                {"name": "Table 1.docx", "downloadUrl": SUPPLEMENT_URL},
                {"name": "Table_1.DOCX", "downloadUrl": SUPPLEMENT_URL + "?other=1"},
            ],
            0,
        ),
        ([{"name": "Table 1.docx", "downloadUrl": "javascript:;"}], 0),
    ],
)
def test_frontiers_maps_relative_supplement_only_from_unique_api_name(
    tmp_path: Path,
    entries: list,
    expected_count: int,
) -> None:
    transport = FixtureHtmlTransport(
        {
            XML_URL: http_response(XML_URL, _frontiers_xml(), "text/xml"),
            SUPPLEMENT_API_URL: http_response(
                SUPPLEMENT_API_URL, json.dumps(entries).encode(), "application/json"
            ),
            SUPPLEMENT_URL: http_response(
                SUPPLEMENT_URL, b"PK\x03\x04supplement", "application/octet-stream"
            ),
        }
    )
    client = FrontiersClient(transport, {})
    payload = client.fetch_raw_fulltext(
        DOI, {"doi": DOI, "landing_page_url": CANONICAL_FULL_URL}
    )
    payload.content = replace(
        payload.content,
        extracted_assets=[
            a
            for a in payload.content.extracted_assets
            if a.get("kind") == "supplementary"
        ],
    )
    client.download_related_assets(
        DOI, {"doi": DOI}, payload, tmp_path, asset_profile="body"
    )
    assert [call["url"] for call in transport.calls] == [XML_URL]
    result = client.download_related_assets(
        DOI, {"doi": DOI}, payload, tmp_path, asset_profile="all"
    )
    assert len(result["assets"]) == expected_count
    assert len(result["asset_failures"]) == 1 - expected_count
    if expected_count:
        assert result["assets"][0]["download_url"] == SUPPLEMENT_URL
        assert Path(result["assets"][0]["path"]).suffix == ".DOCX"
        assert (
            payload.content.extracted_assets[0]["source_page_url"] == SUPPLEMENT_API_URL
        )
    else:
        assert SUPPLEMENT_URL not in [call["url"] for call in transport.calls]


def test_frontiers_replays_only_published_attachment_fields():
    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.source_snapshot import SourceSnapshotBundle

    transport = FixtureHtmlTransport(
        {
            XML_URL: http_response(XML_URL, _frontiers_xml(), "text/xml"),
            SUPPLEMENT_API_URL: http_response(
                SUPPLEMENT_API_URL,
                json.dumps(
                    [
                        dict(
                            name="Table 1.DOCX",
                            downloadUrl=SUPPLEMENT_URL,
                            account="private",
                        )
                    ]
                ).encode(),
                "application/json",
            ),
        }
    )
    client = FrontiersClient(transport, {})
    metadata = {"doi": DOI, "landing_page_url": CANONICAL_FULL_URL}
    raw = client.fetch_raw_fulltext(DOI, metadata)
    client._resolve_supplementary_urls(
        raw.content.extracted_assets, DOI, inputs=raw.content.source_inputs
    )
    snapshot = SourceSnapshotBundle.capture("frontiers", DOI, metadata, raw.content)
    assert b"private" not in snapshot.resources["supplemental-data.json"]
    with RuntimeContext(env={}) as context:
        replay = extract_source_payload(client, snapshot, context)
    assert [call["url"] for call in transport.calls] == [XML_URL, SUPPLEMENT_API_URL]
    (attachment,) = [
        a for a in replay.content.extracted_assets if a["kind"] == "supplementary"
    ]
    assert attachment["download_url"] == SUPPLEMENT_URL
    assert attachment["source_page_url"] == SUPPLEMENT_API_URL


def test_frontiers_source_ownership_and_independent_attachment_links(tmp_path):
    from paper_fetch.models.codec import article_from_payload
    from tests.support.replay import freeze_reading_artifacts

    prose = "The trial measured differences across each group and dataset. " * 24
    xml = f"""<article dtd-version="2.3" xmlns:xlink="http://www.w3.org/1999/xlink"><front><article-meta>
    <article-id pub-id-type="doi">{DOI}</article-id><abstract xml:lang="en"><p>Same abstract.</p></abstract>
    <trans-abstract xml:lang="es"><p>Same abstract.</p></trans-abstract></article-meta></front>
    <body><sec><title>Funding</title><p>{prose}</p><wrap><sec><title>Metrics</title>
    <p>Download PDF.</p></sec></wrap><p>Download PDF.</p></sec></body>
    <back><sec sec-type="supplementary-material"><title>Supplementary material</title>
    <p>See <ext-link xlink:href="https://example.org/paper">Table_1.docx</ext-link> for its history.</p>
    <supplementary-material id="SM1" xlink:href="Table_1.docx"/><p>Between files.</p>
    <supplementary-material id="SM2" xlink:href="Table_2.docx"/></sec>
    <ref-list><ref><mixed-citation>Metrics and download permissions (2021).</mixed-citation></ref>
    <p>Independent publication note.</p></ref-list></back></article>""".encode()
    client = FrontiersClient(
        _frontiers_transport({XML_URL: http_response(XML_URL, xml, "text/xml")}), {}
    )
    raw = client.fetch_raw_fulltext(DOI, {"doi": DOI})
    article = article_from_payload(client.to_article_model({"doi": DOI}, raw).to_dict())
    assert article is not None
    md = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert [s.language for s in article.sections if s.kind == "abstract"] == [
        "en",
        "es",
    ]
    assert article.quality.has_fulltext
    assert [
        (s.heading, s.source_selector) for s in article.sections if s.kind == "body"
    ] == [
        ("Funding", "./body/sec[1]"),
        ("Metrics", "./body/sec[1]/wrap[1]/sec[1]"),
        ("", "./body/sec[1]"),
    ]
    assert md.count("Same abstract.") == md.count("Download PDF.") == 2
    first = rf"[Table\_1.docx]({CANONICAL_FULL_URL}#supplementary-material)"
    second = rf"[Table\_2.docx]({CANONICAL_FULL_URL}#supplementary-material)"
    assert (
        md.index("https://example.org/paper")
        < md.index(first)
        < md.index("Between files.")
        < md.index(second)
    )
    assert md.index("Independent publication note.") < md.index(
        "Metrics and download permissions"
    )
    # This constructed intervening paragraph continues the material section.
    # Its two file controls have the same parent but independent byte ranges.
    owner, one, continuation, two = [
        s for s in article.sections if s.kind == "supplementary"
    ]
    assert (
        one.parent_id
        == two.parent_id
        == continuation.continuation_of
        == owner.section_id
    )
    files, _ = freeze_reading_artifacts(
        article, tmp_path / "full", "all", root=tmp_path, operation="index"
    )
    by_id = {s["section_id"]: s for s in json.loads(files["sections.json"])["sections"]}
    parent = by_id[owner.section_id]
    before, between = parent["content_ranges"]
    assert before["end_byte"] == by_id[one.section_id]["start_byte"]
    assert by_id[one.section_id]["end_byte"] == between["start_byte"]
    assert between["end_byte"] == by_id[two.section_id]["start_byte"]
    assert parent["subtree_end_byte"] == by_id[two.section_id]["end_byte"]
    assert (
        files["body.md"][between["start_byte"] : between["end_byte"]].strip()
        == b"Between files."
    )


def test_frontiers_xml_back_matter_survives_failed_pdf_without_satisfying_fulltext():
    xml = f"""<article><front><article-meta><article-id pub-id-type="doi">{DOI}</article-id>
    <abstract><p>Public summary.</p></abstract></article-meta></front>
    <body><sec sec-type="author-contributions"><title>Credits</title><p>{"The authors provided technical assistance. " * 30}</p></sec></body>
    <back><ack><p>Grant X-729.</p></ack></back></article>""".encode()
    transport = _frontiers_transport({XML_URL: http_response(XML_URL, xml, "text/xml")})
    client = FrontiersClient(transport, {})
    raw = client.fetch_raw_fulltext(
        DOI, {"doi": DOI, "landing_page_url": CANONICAL_FULL_URL}
    )
    article = client.to_article_model({"doi": DOI}, raw)
    md = article.to_ai_markdown(max_tokens="full_text")
    assert article.quality.content_kind == "abstract_only"
    assert (
        "Public summary." in md
        and "Grant X-729." in md
        and "The authors provided" in md
    )
    assert any(call["url"] == PDF_URL for call in transport.calls)


@pytest.mark.parametrize("resolved", [True, False])
def test_standalone_supplement_uses_known_xml_and_one_lookup(tmp_path, resolved):
    from paper_fetch.providers.supplementary import fetch_provider_supplementary
    from paper_fetch.runtime import RuntimeContext

    entries = (
        [{"name": "Table 1.DOCX", "downloadUrl": SUPPLEMENT_URL}] if resolved else []
    )
    transport = FixtureHtmlTransport(
        {
            CANONICAL_FULL_URL: http_response(
                CANONICAL_FULL_URL, _landing_html(), "text/html"
            ),
            XML_URL: http_response(XML_URL, _frontiers_xml(), "text/xml"),
            SUPPLEMENT_API_URL: http_response(
                SUPPLEMENT_API_URL, json.dumps(entries).encode(), "application/json"
            ),
            SUPPLEMENT_URL: http_response(
                SUPPLEMENT_URL, b"PK\x03\x04supplement", "application/octet-stream"
            ),
        }
    )
    client = FrontiersClient(transport, {})
    with RuntimeContext(env={}, transport=transport, asset_profile="all") as context:
        result, acquisition = fetch_provider_supplementary(
            client,
            DOI,
            {"doi": DOI, "landing_page_url": CANONICAL_FULL_URL},
            tmp_path,
            context=context,
        )
    assert [call["url"] for call in transport.calls] == [
        XML_URL,
        CANONICAL_FULL_URL,
        SUPPLEMENT_API_URL,
        *([SUPPLEMENT_URL] if resolved else []),
    ]
    assert result.identity_verified and acquisition.representation == "xml"
    assert not result.asset_failures
    assert len(result.discovery_failures) == int(not resolved)
    assert result.discovery_complete is resolved
    assert bool(result.assets[0].get("path")) is resolved


def test_standalone_supplement_discovers_new_xml_after_direct_failure():
    from paper_fetch.providers.supplementary import fetch_provider_supplementary
    from paper_fetch.runtime import RuntimeContext

    old_landing = CANONICAL_FULL_URL.replace("marine-science", "old-journal")
    old_xml = old_landing.removesuffix("/full") + "/xml"
    transport = FixtureHtmlTransport(
        {
            old_landing: http_response(
                CANONICAL_FULL_URL, _landing_html(), "text/html"
            ),
            XML_URL: http_response(
                XML_URL, _frontiers_xml(supplementary_href=SUPPLEMENT_URL), "text/xml"
            ),
        }
    )
    client = FrontiersClient(transport, {})
    with RuntimeContext(env={}, transport=transport, asset_profile="none") as context:
        result, acquisition = fetch_provider_supplementary(
            client,
            DOI,
            {"doi": DOI, "landing_page_url": old_landing},
            None,
            context=context,
        )
    urls = [call["url"] for call in transport.calls]
    assert urls[:2] == [old_xml, old_landing]
    assert urls.count(old_xml) == urls.count(XML_URL) == 1
    assert result.identity_verified and acquisition.representation == "xml"
    assert result.assets[0]["download_url"] == SUPPLEMENT_URL


def test_frontiers_float_keeps_two_table_bodies_and_tail():
    from paper_fetch.models.codec import article_from_payload

    xml = _frontiers_xml(
        table_xml="""
        <table-wrap id="t1" position="float"><label>Table 1</label>
        <table><thead><tr><th>Species</th><th>Flux</th></tr></thead>
        <tbody><tr><td>A</td><td>−1.2</td></tr></tbody>
        <tbody><tr><td>B</td><td>0.9</td></tr></tbody></table>
        <table-wrap-foot><p>Rate in m<sup>−2</sup> d<sup>−1</sup>.</p></table-wrap-foot>
        </table-wrap><p>Two <italic>independent</italic> cohorts.</p>
    """
    )
    transport = _frontiers_transport({XML_URL: http_response(XML_URL, xml, "text/xml")})
    client = FrontiersClient(transport, {})
    raw = client.fetch_raw_fulltext(DOI, {"doi": DOI})
    model = article_from_payload(client.to_article_model({"doi": DOI}, raw).to_dict())
    assert model is not None and model.object_registry is not None
    [table] = [
        obj for obj in model.object_registry.objects.values() if obj.kind == "table"
    ]
    [part] = table.parts
    assert [group.role for group in part.groups] == ["thead", "tbody", "tbody"]
    md = model.to_ai_markdown(asset_profile="body")
    rendered = BeautifulSoup(md, "html.parser").table
    assert [
        [c.text for c in group.select("td")] for group in rendered.select("tbody")
    ] == [["A", "−1.2"], ["B", "0.9"]]
    assert (
        md.index("0.9")
        < md.index("Rate in m<sup>−2</sup> d<sup>−1</sup>.")
        < md.index("Two *independent* cohorts.")
    )


def _frontiers_variant(xml: bytes):
    """Constructed variants exercise a single XML control through the public route."""
    from paper_fetch.models.codec import article_from_payload

    transport = FixtureHtmlTransport({XML_URL: http_response(XML_URL, xml, "text/xml")})
    client = FrontiersClient(transport, {})
    result = client.fetch_result(
        DOI, {"doi": DOI, "landing_page_url": CANONICAL_FULL_URL}, None
    )
    assert [call["url"] for call in transport.calls] == [XML_URL]
    return result.content, article_from_payload(result.article.to_dict())


def test_frontiers_untyped_declarations_follow_the_neighboring_sections():
    # Constructed from the two unversioned layouts. Identical headings in
    # research sections remain body content, including the earlier child.
    xml = (
        _frontiers_xml(table_xml=" ")
        .replace(
            b'<sec id="s2">',
            b"""<sec><title>Author contributions</title><p>Research method.</p></sec>
        <sec sec-type="data-availability"><title>Data</title><p>Source.</p></sec>
        <sec><title>Author contributions</title><p>Roles stated.</p></sec>
        <sec sec-type="funding-information"><title>Funding</title><p>Grant.</p></sec>
        <sec id="s2">""",
        )
        .replace(
            b'<sec id="s10"',
            b"""<sec sec-type="conclusion"><title>Conclusion</title>
        <sec><title>Conflict of interest statement</title><p>Study topic.</p></sec>
        <sec><title>Conflict of interest statement</title><p>Declaration.</p></sec>
        </sec><sec id="s10" """,
        )
        .replace(b"<back>", b"<back><ack><p>Thanks.</p></ack>")
    )
    content, article = _frontiers_variant(xml)
    original = content.source_inputs.sources.roots["primary"]
    assert original.find("body/sec[4]").get("sec-type") is None
    sections = [
        (s.text, s.kind, s.parent_id)
        for s in article.sections
        if s.heading in {"Author contributions", "Conflict of interest statement"}
    ]
    (parent,) = [s for s in article.sections if s.heading == "Conclusion"]
    assert sections == [
        ("Research method.", "body", None),
        ("Roles stated.", "back_matter", None),
        ("Study topic.", "body", parent.section_id),
        ("Declaration.", "back_matter", parent.section_id),
    ]
    md = article.to_ai_markdown(max_tokens="full_text")
    assert all(md.count(text) == 1 for text, _, _ in sections)
    assert md.index("Study topic.") < md.index("Declaration.") < md.index("Thanks.")
    _, without_ack = _frontiers_variant(xml.replace(b"<ack><p>Thanks.</p></ack>", b""))
    assert (
        next(s for s in without_ack.sections if s.text == "Declaration.").kind == "body"
    )


def test_frontiers_nlm_identifiers_keep_mixed_citation_text_and_tails():
    # Constructed from isolated NLM page/identifier boundaries and a mixed entry.
    xml = _frontiers_xml(table_xml=" ").replace(
        b"<ref-list>",
        b"""<ref-list>
        <ref id="B0"><citation><fpage>12</fpage>-<lpage>19</lpage>.<pub-id pub-id-type="doi">10.1234/x1</pub-id><pub-id pub-id-type="pmid">2345</pub-id></citation></ref>
        <ref id="B2"><citation><pub-id pub-id-type="doi">10.1234/x2</pub-id>, PMID: <pub-id pub-id-type="pmid">6789</pub-id>.</citation></ref>
        <ref id="B3"><mixed-citation><pub-id pub-id-type="doi">10.1234/x3</pub-id>/<pub-id pub-id-type="pmid">1011</pub-id></mixed-citation></ref>""",
    )
    content, article = _frontiers_variant(xml)
    source = content.source_inputs.sources.roots["primary"]
    assert source.find("back/ref-list/ref/citation/pub-id").tail is None
    md = article.to_ai_markdown(include_refs="all", max_tokens="full_text")
    for ref, printed in zip(
        article.references[:3],
        ("12-19. 10.1234/x1 2345", "10.1234/x2, PMID: 6789.", "10.1234/x3/1011"),
        strict=True,
    ):
        assert printed in ref.raw and printed in md


def test_redirected_frontiers_metadata_requires_same_xml_and_article_address():
    from tests.support.verification.source_audit import audit_source

    raw = _frontiers_xml().replace(
        b"</article-meta>",
        b"<kwd-group><kwd><italic>TP53</italic> gene</kwd></kwd-group></article-meta>",
    )
    client = FrontiersClient(
        _frontiers_transport({XML_URL: http_response(XML_URL, raw, "text/xml")}), {}
    )
    meta = {"doi": DOI, "landing_page_url": LEGACY_FULL_URL}
    payload = client.fetch_raw_fulltext(DOI, meta)
    article = client.to_article_model(meta, payload)
    assert article.metadata.landing_page_url == CANONICAL_FULL_URL
    assert article.metadata.keywords == ["*TP53* gene"]

    def mismatches():
        return {
            issue["target"]
            for issue in audit_source(payload.content, article)["checks"]["issues"]
            if issue["code"] == "metadata_mismatch"
        }

    assert not mismatches()
    article.metadata.landing_page_url = XML_URL
    assert mismatches() == {"metadata.landing_page_url"}
    article.metadata.landing_page_url = CANONICAL_FULL_URL
    article.metadata.keywords = ["TP53 gene"]
    assert mismatches() == {"metadata.keywords"}
    article.metadata.keywords = ["*TP53* gene"]
    inputs = payload.content.source_inputs
    inputs.parameters["landing_url"] = TARGET_CANONICAL_FULL_URL
    assert mismatches() == {"metadata.landing_page_url"}
    inputs.parameters["landing_url"] = CANONICAL_FULL_URL
    inputs.sources.resolver_metadata["landing_page_url"] = LEGACY_FULL_URL.replace(
        DOI, TARGET_DOI
    )
    assert mismatches() == {"metadata.landing_page_url"}


def test_frontiers_jats_role_targets_fundref_fields_and_graphic_alt():
    # Constructed positive and negative controls for the original field boundaries.
    from tests.support.verification.source_audit import audit_source

    xml = (
        _frontiers_xml(table_xml=" ")
        .replace(
            b"</contrib>",
            b"""<role content-type="https://example.org/term"/>
        <role vocab-term-identifier="https://example.org/writing">Writing</role>
        <role content-type="https://example.org/catalog">Methods</role></contrib>""",
            1,
        )
        .replace(
            b"</article-meta>",
            b"""<kwd-group><kwd><sup>15</sup>N tracer</kwd><kwd>CO<sub>2</sub></kwd></kwd-group>
        <contract-sponsor id="c1">Agency<named-content content-type="fundref-id">10.13039/1</named-content></contract-sponsor>
        <contract-sponsor id="c2">Field<named-content content-type="name">Work</named-content></contract-sponsor>
        <contract-sponsor id="c3">A<named-content content-type="fundref-id">B</named-content>C</contract-sponsor>
        </article-meta>""",
        )
        .replace(
            b'g001.tif"/>',
            b'g001.tif"><alt-text>Accessible description.</alt-text></graphic>',
        )
    )
    content, article = _frontiers_variant(xml)
    md = article.to_ai_markdown(asset_profile="all", max_tokens="full_text")
    assert [(r.source_text, r.links) for r in article.metadata.contributions] == [
        ("", ["https://example.org/term"]),
        ("Writing", ["https://example.org/writing"]),
        ("Methods", ["https://example.org/catalog"]),
    ]
    assert (
        "Ellen Vlaminck: [https://example.org/term](https://example.org/term), "
        "[Writing](https://example.org/writing), Methods"
    ) in md
    assert "example.org/catalog" not in md
    assert [(r.agency, r.source_text) for r in article.metadata.funding] == [
        ("Agency", "Agency10.13039/1"),
        ("FieldWork", "FieldWork"),
        ("ABC", "ABC"),
    ]
    assert all(s in md for s in ("Agency 10.13039/1", "FieldWork", "ABC"))
    (figure,) = [
        o for o in article.object_registry.objects.values() if o.kind == "figure"
    ]
    assert figure.source_alt == "Accessible description." and figure.label == "Figure 1"
    assert "Effects of temperature and pH on survival rate." in md
    assert article.metadata.keywords == ["<sup>15</sup>N tracer", "CO<sub>2</sub>"]
    assert not audit_source(content, article)["checks"]["issues"]
    article.metadata.keywords[0] = "15N tracer"
    assert any(
        i["code"] == "metadata_mismatch" and i["target"] == "metadata.keywords"
        for i in audit_source(content, article)["checks"]["issues"]
    )


@pytest.mark.parametrize("resolved", [True, False])
def test_frontiers_attached_and_independent_indexes_keep_only_the_file_control(
    resolved,
):
    # Constructed from a caption-only supplement and a sibling file control.
    from paper_fetch.artifacts import ArtifactStore
    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.providers.supplementary import fetch_provider_supplementary
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.source_snapshot import SourceSnapshotBundle

    xml = (
        _frontiers_xml(table_xml=" ")
        .replace(
            b"<supplementary-material xlink:href=",
            b"""<supplementary-material id="TS1"><table-wrap>
        <label>Table S1</label><caption><p>Only a title.</p></caption>
        </table-wrap></supplementary-material>
        <supplementary-material xlink:title="Supplementary material" xlink:href=""",
        )
        .replace(
            b"<title>Results</title>",
            b'<title>Results</title><p>See <xref ref-type="table" rid="TS1">Table S1</xref>.</p>',
        )
    )
    entries = (
        [dict(name="Table 1.docx", downloadUrl=SUPPLEMENT_URL)] if resolved else []
    )
    transport = FixtureHtmlTransport(
        {
            XML_URL: http_response(XML_URL, xml, "text/xml"),
            SUPPLEMENT_API_URL: http_response(
                SUPPLEMENT_API_URL, json.dumps(entries).encode(), "application/json"
            ),
        }
    )
    client = FrontiersClient(transport, {})
    metadata = {"doi": DOI, "landing_page_url": CANONICAL_FULL_URL}
    result = client.fetch_result(
        DOI,
        metadata,
        None,
        asset_profile="all",
        artifact_store=ArtifactStore.from_download_dir(None, artifact_mode="none"),
    )
    assert result.content is not None
    snapshot = SourceSnapshotBundle.capture("frontiers", DOI, metadata, result.content)
    assert snapshot.primary == xml
    with RuntimeContext(env={}, transport=FixtureHtmlTransport({})) as context:
        payload = extract_source_payload(client, snapshot, context)
        replayed = client.to_article_model(metadata, payload, context=context)
    assert [call["url"] for call in transport.calls] == [
        XML_URL,
        CANONICAL_FULL_URL,
        SUPPLEMENT_API_URL,
    ]
    url = SUPPLEMENT_URL if resolved else CANONICAL_FULL_URL + "#supplementary-material"
    for article in (result.article, replayed):
        assert article.object_registry is not None
        objects = {o.source_anchor: o for o in article.object_registry.objects.values()}
        table = objects["TS1"]
        assert table.kind == "table" and table.region == "supplementary"
        assert table.table_body_status == "missing" and not table.representations
        assert article.quality.semantic_losses.table_semantic_loss_count == 1
        assert objects["SM1"].representations[0].source_locator["url"] == url
        rendered = article.to_ai_markdown(asset_profile="all", max_tokens="full_text")
        assert rendered.count("Only a title.") == 1
        assert rendered.count(f"[Supplementary material]({url})") == 1
    for content in (result.content, payload.content):
        assert [
            a["anchor_key"]
            for a in content.extracted_assets
            if a.get("section") == "supplementary"
        ] == ["SM1"]
    attached = result.article.diagnostics["attached_supplementary"]
    with RuntimeContext(env={}, transport=transport) as context:
        index, _ = fetch_provider_supplementary(
            client, DOI, metadata, None, context=context
        )
    for rows in (attached["assets"], index.assets):
        (row,) = rows
        assert row["anchor_key"] == "SM1"
        assert row["url"] == url and row["heading"] == "Supplementary material"
    assert attached["discovery_complete"] is index.discovery_complete is resolved


def test_frontiers_material_table_ids_and_renditions_are_independent():
    # Constructed negative controls. A named table and its real source grid
    # take precedence over an enclosing material id.
    from paper_fetch.providers._frontiers_assets import (
        _normalize_frontiers_extracted_assets,
    )

    xml = _frontiers_xml(table_xml=" ").replace(
        b"<supplementary-material xlink:href=",
        b"""<supplementary-material id="wrapper"><table-wrap id="table">
        <label>Explicit table</label>
        <table><tbody><tr><td>Retained cell</td></tr></tbody></table>
        </table-wrap></supplementary-material>
        <supplementary-material xlink:href=""",
    )
    _, article = _frontiers_variant(xml)
    (table,) = [
        o for o in article.object_registry.objects.values() if o.kind == "table"
    ]
    assert table.source_anchor == "table" and table.region == "supplementary"
    assert len(table.parts) == 1
    assert "Retained cell" in article.to_ai_markdown(asset_profile="all")
    base = dict(section="supplementary", kind="table", table_body_status="missing")
    rows = _normalize_frontiers_extracted_assets(
        [
            base,
            dict(base, representation_id="image"),
            dict(base, figure_page_url=CANONICAL_FULL_URL),
        ],
        doi=DOI,
        landing_url=CANONICAL_FULL_URL,
    )
    assert rows == [
        dict(base, representation_id="image"),
        dict(base, figure_page_url=CANONICAL_FULL_URL),
    ]


def test_frontiers_nlm_back_declarations_require_a_link_to_the_material_section():
    # Constructed from a back/sec pair separated by other declarations.
    xml = (
        _frontiers_xml(table_xml=" ")
        .replace(b"<article xmlns:", b'<article dtd-version="2.3" xmlns:')
        .replace(
            b"<back>",
            b"""<back>
        <sec><title>Data Availability Statement</title>
        <p>See <xref ref-type="sec" rid="files">Supplementary Material</xref>.</p></sec>
        <sec><title>Author Contributions</title><p>Analysis.</p></sec>
        <sec id="files"><title>Supplementary Material</title>
        <p>Files for this study.</p>
        <supplementary-material id="SM2" xlink:href="Table_2.docx"/>
        </sec>""",
        )
    )
    content, article = _frontiers_variant(xml)
    sections = [
        s for s in article.sections if s.source_selector.startswith("./back/sec")
    ]
    assert [(s.kind, s.region) for s in sections] == [
        ("data_availability", "availability"),
        ("back_matter", "back_matter"),
        ("supplementary", "supplementary"),
        ("supplementary", "supplementary"),
    ]
    assert not sections[-1].heading
    md = article.to_ai_markdown(asset_profile="all", max_tokens="full_text")
    assert md.index("Data Availability Statement") < md.index("Files for this study.")
    assert md.count("Table\\_2.docx") == 1
    original = content.source_inputs.sources.roots["primary"]
    assert all(not n.get("sec-type") for n in original.findall("back/sec"))
    for variant in (
        xml.replace(b'rid="files"', b'rid="unrelated"'),
        xml.replace(b' xlink:href="Table_2.docx"', b""),
        xml.replace(b'<sec id="files">', b'<sec id="files" sec-type="appendix">'),
    ):
        _, other = _frontiers_variant(variant)
        assert [
            s.kind
            for s in other.sections
            if s.source_selector in {"./back/sec[1]", "./back/sec[3]"}
        ] == ["back_matter", "back_matter"]


def test_frontiers_mathml_reference_checks_require_the_ordered_title_and_scripts():
    # Constructed from a printed NLM article title and a two-person editor group.
    from tests.support.verification.source_audit import audit_source

    xml = _frontiers_xml(table_xml=" ").replace(
        b"<ref-list>",
        b"""<ref-list><ref id="B0"><citation>
        <article-title>Original <inline-formula><math xmlns="http://www.w3.org/1998/Math/MathML" id="M1"><msubsup><mtext>X</mtext><mn>4</mn><mo>+</mo></msubsup></math></inline-formula> field</article-title>, eds <person-group person-group-type="editor"><name><surname>First</surname></name><name> <surname>Second</surname></name></person-group>.</citation></ref>""",
    )
    content, article = _frontiers_variant(xml)
    assert not audit_source(content, article)["checks"]["issues"]
    reference = article.references[0]
    assert "First, Second" in reference.raw
    title = reference.title
    assert "_{4}^{+}" in title
    for corrupted in (
        title.replace("_{4}^{+}", "^{4}_{+}"),
        title.replace("Original ", "").replace(" field", " field Original"),
        "Original X4+ field",
    ):
        reference.title = corrupted
        assert any(
            i["code"] == "reference_target_mismatch"
            and i["target"] == "references[0]"
            and "reference_title" in i["source"]
            for i in audit_source(content, article)["checks"]["issues"]
        )


def test_frontiers_caption_dollar_counts_and_adjacent_emphasis():
    # F2 in fnins.2023.1134153 includes a text dollar and two MathML runs.
    # Compare the compiler's escaped symbols and the delivered fences separately.
    from xml.etree import ElementTree

    from paper_fetch.models.segments import MathInline, SourceRef
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.formula_fidelity import check_formula
    from tests.support.verification.inline_fidelity import (
        check_content,
        markdown_events,
    )

    for count in (2, 3):
        symbols = "<mi>&#x0024;</mi>" * count
        node = ElementTree.fromstring(f"<math><mrow>{symbols}</mrow></math>")
        source = SourceRef("primary", "/math[1]", "formula")
        escaped = r"\$" * count
        expression = MathInline(source, escaped)
        checks = Checks()
        assert check_formula(checks, node, expression, source="F2", target="caption")
        assert not checks.issues
        for wrong in (escaped[:-2], "$" * count):
            assert not check_formula(
                Checks(),
                node,
                replace(expression, latex=wrong),
                source="F2",
                target="caption",
            )

        expected = [("math", expression), ("em", ""), ("text", "p"), ("/em", "")]
        delivered = f"$$ {escaped} $$*p*"
        for spelling in (
            delivered,
            delivered.replace(escaped, escaped[:-2]),
            delivered.replace("*p*", "p"),
        ):
            checks = Checks()
            check_content(
                checks,
                "F2",
                "body.md",
                expected,
                markdown_events(spelling),
                rendered=True,
            )
            if spelling == delivered:
                assert not checks.issues
            else:
                assert "artifact_semantics_mismatch" in checks.codes("G5")


def test_frontiers_only_terminal_author_credits_belong_to_the_declarations():
    # Constructed from untyped credits before a typed conflict statement.
    boundary = b"""<sec><title>Author Contributions</title><p>Study.</p></sec>
    <sec sec-type="COI-statement"><title>Conflict of Interest</title><p>Disclosure.</p></sec>"""
    xml = (
        _frontiers_xml(table_xml=" ")
        .replace(b"<title>Results</title>", b"<title>Results</title>" + boundary)
        .replace(b"</body>", boundary.replace(b"Study.", b"Credits.") + b"</body>")
        .replace(b"<back>", b"<back><ack><p>Thanks.</p></ack>")
    )
    _, article = _frontiers_variant(xml)
    assert [
        (s.kind, s.text)
        for s in article.sections
        if s.heading == "Author Contributions"
    ] == [
        ("body", "Study."),
        ("back_matter", "Credits."),
    ]
    _, without_ack = _frontiers_variant(xml.replace(b"<ack><p>Thanks.</p></ack>", b""))
    assert next(s for s in without_ack.sections if s.text == "Credits.").kind == "body"


def test_frontiers_nested_terminal_disclosure_changes_only_the_credits_parent():
    # Constructed from the unversioned layout with a nested disclosure.
    closing = b"""<sec><title>Author Contributions</title><p>Work.</p>
    <sec><title>Conflict of Interest Statement</title><p>Disclosure.</p></sec></sec>"""
    xml = (
        _frontiers_xml(table_xml=" ")
        .replace(b"</body>", closing + b"</body>")
        .replace(b"<back>", b"<back><ack><p>Thanks.</p></ack>")
    )
    _, article = _frontiers_variant(xml)
    parent, statement = [
        s for s in article.sections if s.text in {"Work.", "Disclosure."}
    ]
    assert statement.parent_id == parent.section_id
    assert parent.kind == statement.kind == "back_matter"
    _, body = _frontiers_variant(xml.replace(b"Author Contributions", b"Study design"))
    assert [s.kind for s in body.sections if s.text in {"Work.", "Disclosure."}] == [
        "body",
        "body",
    ]


def test_frontiers_pipe_table_preserves_nested_emphasis_across_script_tags():
    # Constructed variants of the temperature columns. A line break, ordinary
    # emphasis, and a nested different style should retain their own syntax.
    from tests.support.markdown_presentation import markdown_soup

    xml = _frontiers_xml(
        table_xml="""<table-wrap id="t1"><label>Table 1</label>
        <table><thead><tr>
        <th><bold>Tmin</bold><break/><bold>(<sup><bold>°</bold></sup>C)</bold></th>
        <th><italic>A<sub><italic>2</italic></sub></italic></th>
        <th><bold>Study <italic>name</italic> field</bold></th>
        </tr></thead>
        <tbody><tr><td>1</td><td>2</td><td>3</td></tr></tbody></table>
        </table-wrap>"""
    )
    _, article = _frontiers_variant(xml)
    md = article.to_ai_markdown(asset_profile="body")
    assert "**Tmin**<br>" in md
    assert "**Study *name* field**" in md
    header = markdown_soup(md).select_one("table thead tr")
    assert header.select_one("th strong sup strong").text == "°"
    assert header.select_one("th em sub em").text == "2"
    assert header.select_one("th strong em").text == "name"


def test_frontiers_landing_controls_require_the_xml_figure_and_table() -> None:
    """Constructed article panel, outline, journal card and single-cell table."""
    from copy import deepcopy

    from tests.support.verification.source_audit import audit_source

    content, article = _frontiers_variant(
        _frontiers_xml(
            table_xml="""<table-wrap id="t1"><label>Table 1</label>
            <table><tbody><tr><td>1<sup>2</sup></td></tr></tbody></table></table-wrap>""",
            supplementary_href=SUPPLEMENT_URL,
        )
    )
    thumbnail = "https://www.frontiersin.org/api/ipx/w=100&f=webp/" + IMAGE_URL
    sizes = ", ".join(
        thumbnail.replace("w=100", f"w={n * 100}") + f" {n}x" for n in (1, 2, 3)
    )
    picture = f"""<picture class="FrontiersImage"><source srcset="{sizes}">
    <source srcset="{IMAGE_URL}"><img src="{IMAGE_URL}"></picture>"""
    cover = "https://d2csxpduxe849s.cloudfront.net/media/cover.jpg"
    page = f"""<meta name="citation_doi" content="{DOI}"><a href="{XML_URL}">XML</a>
    <aside class="ArticleDetailsV4__asideLeft">
    <article class="CardJournal"><div class="CardJournal__Link"><a class="CardJournal__JournalLink--image"
    href="{XML_URL.partition("/articles/")[0]}"><div class="CardJournal__ImgWrapper">
    <figure class="CardJournal__Img"><picture class="FrontiersImage">
    <source srcset="{cover}"><img src="{cover}"></picture></figure></div></a></div></article>
    <ul class="FiguresOutline__list"><li class="FiguresOutlineItem">
    <p class="FiguresOutlineItem__title">Figure 1</p>
    <button class="FiguresOutlineItem__image"><figure class="FrontiersImage">{picture}</figure></button>
    <a class="FiguresOutlineItem__link" href="#f1">View</a></li></ul></aside>
    <main class="ArticleDetailsV4__main"><div class="ArticleContent">
    <div class="ArticleFigure" id="f1"><p class="ArticleFigure__title">Figure 1</p>
    <button class="ArticleFigure__figureButton"><figure class="FrontiersImage">{picture}
    <figcaption>Effects of temperature and pH on survival rate.</figcaption></figure></button></div>
    <div class="ArticleTable" id="t1"><p class="ArticleTable__title">Table 1</p>
    <div class="ArticleTable__content"><table><tbody><tr><td>1<sup>2</sup></td></tr></tbody></table>
    </div></div></div></main>"""

    def issues(html, *, discovered=False, wrong_address=False):
        variant = deepcopy(content)
        model = deepcopy(article)
        if discovered:
            variant.source_inputs.sources.resolver_metadata.pop(
                "landing_page_url", None
            )
        if wrong_address:
            model.metadata.landing_page_url = XML_URL
        variant.source_inputs.add_resource(
            "landing.html", html.encode(), CANONICAL_FULL_URL, "html"
        )
        return audit_source(variant, model)["checks"]["issues"]

    assert not issues(page)
    discovered = f'<link rel="canonical" href="{CANONICAL_FULL_URL}">' + page
    assert not issues(discovered, discovered=True)
    assert any(
        issue["target"] == "metadata.landing_page_url"
        and issue["code"] == "metadata_mismatch"
        for issue in issues(discovered, discovered=True, wrong_address=True)
    )
    for url in (CANONICAL_FULL_URL, XML_URL):
        alerts = issues(
            discovered.replace(url, TARGET_CANONICAL_FULL_URL), discovered=True
        )
        assert any(row["code"] == "source_unclaimed" for row in alerts)
    for old, new, code in (
        (f'content="{DOI}"', f'content="{TARGET_DOI}"', "source_unclaimed"),
        ('href="#f1"', 'href="#t1"', "object_binding_unresolved"),
        (picture, "", "representation_missing"),
        (f'<source srcset="{sizes}">', "", "representation_missing"),
        (thumbnail, thumbnail.replace("g001", "g002"), "source_unclaimed"),
        ("<sup>2</sup>", "<sub>2</sub>", "table_part_missing"),
        ("survival rate.", "another measurement.", "object_binding_unresolved"),
        (
            "</main>",
            f'<figure><img src="{IMAGE_URL}"></figure></main>',
            "object_missing",
        ),
        (
            "</picture>",
            "</picture><figcaption>Observations</figcaption>",
            "object_missing",
        ),
    ):
        alerts = issues(page.replace(old, new, 1))
        assert any(row["code"] == code for row in alerts), (old, code)


@pytest.mark.parametrize(
    "href, expected",
    [(SUPPLEMENT_URL, None), ("Table_1.docx", "source_entry_missing")],
)
def test_frontiers_xml_only_snapshot_needs_an_api_only_for_relative_files(
    href, expected
):
    """Constructed controls without a supplemental-data response."""
    from paper_fetch.cli.reextract import _rediscover_materials
    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.source_snapshot import SourceSnapshotBundle

    xml = _frontiers_xml(supplementary_href=href)
    transport = FixtureHtmlTransport({XML_URL: http_response(XML_URL, xml, "text/xml")})
    client = FrontiersClient(transport, {})
    meta = {"doi": DOI, "landing_page_url": CANONICAL_FULL_URL}
    raw = client.fetch_raw_fulltext(DOI, meta)
    snapshot = SourceSnapshotBundle.capture("frontiers", DOI, meta, raw.content)
    assert not snapshot.resources
    with RuntimeContext(env={}, transport=transport) as context:
        payload = extract_source_payload(client, snapshot, context)
        assert _rediscover_materials(snapshot, client, payload, None) is None
        result = _rediscover_materials(snapshot, client, payload, "download")
    assert [call["url"] for call in transport.calls] == [XML_URL]
    [control] = result.assets
    assert control["url"] == (
        CANONICAL_FULL_URL + "#supplementary-material" if expected else href
    )
    assert result.discovery_complete is (expected is None)
    assert [f["reason"] for f in result.discovery_failures] == (
        [expected] if expected else []
    )


def _numbered_landing():
    # Constructed from the older Frontiers page and its matching XML figure.
    return (
        _landing_html()
        .replace(b"<head>", b'<head><meta name="citation_firstpage" content="440991">')
        .replace(
            b"Frontiers article page",
            b'<aside><img src="'
            + IMAGE_URL.replace("/1101972/", "/710989/").encode()
            + b'"></aside><div class="ArticleFigure" id="f1"><picture><source type="image/webp"><img src="'
            + IMAGE_URL.replace("/1101972/", "/440991/").encode()
            + b'"></picture></div>',
        )
    )


def test_frontiers_file_number_from_discovered_page_and_replay():
    from paper_fetch.artifacts import ArtifactStore
    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.providers.supplementary import fetch_provider_supplementary
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.source_snapshot import SourceSnapshotBundle

    number_url = SUPPLEMENT_API_URL.replace("/1101972/", "/440991/")
    target = SUPPLEMENT_URL.replace("/1101972/", "/440991/")
    data = json.dumps([{"name": "Table 1.docx", "downloadUrl": target}]).encode()
    transport = _frontiers_transport(
        {
            CANONICAL_FULL_URL: http_response(
                CANONICAL_FULL_URL, _numbered_landing(), "text/html"
            ),
            XML_URL: http_response(XML_URL, _frontiers_xml(), "text/xml"),
            number_url: http_response(number_url, data, "application/json"),
        }
    )
    metadata = {"doi": DOI}
    client = FrontiersClient(transport, {})
    result = client.fetch_result(
        DOI,
        metadata,
        None,
        asset_profile="all",
        artifact_store=ArtifactStore.from_download_dir(None, artifact_mode="none"),
    )
    with RuntimeContext(env={}, transport=transport, artifact_mode="none") as context:
        index, _ = fetch_provider_supplementary(
            client, DOI, metadata, None, context=context
        )
    assert [c["url"] for c in transport.calls] == [
        LEGACY_FULL_URL,
        CANONICAL_FULL_URL,
        XML_URL,
        number_url,
    ] * 2
    attached = result.article.diagnostics["attached_supplementary"]
    assert attached["discovery_complete"] and index.discovery_complete
    assert (
        attached["assets"][0]["download_url"]
        == index.assets[0]["download_url"]
        == target
    )
    bundle = SourceSnapshotBundle.capture("frontiers", DOI, metadata, result.content)
    assert bundle.info["parameters"]["frontiers_article_id"] == "440991"
    assert bundle.resources["supplemental-data.json"] == data
    assert bundle.resources["landing.html"] == _numbered_landing()
    offline = FixtureHtmlTransport({})
    with RuntimeContext(env={}, transport=offline) as context:
        adapter = FrontiersClient(offline, {})
        replay = extract_source_payload(adapter, bundle, context)
        saved = replay.content.source_inputs.sources.resources
        assert saved["subresources/supplemental-data.json"].url == number_url
        model = adapter.to_article_model(metadata, replay, context=context)
        [figure] = [
            o for o in model.object_registry.objects.values() if o.kind == "figure"
        ]
        assert figure.representations[0].source_locator["url"] == IMAGE_URL.replace(
            "/1101972/", "/440991/"
        )
        assert result.article.to_ai_markdown(
            asset_profile="all"
        ) == model.to_ai_markdown(asset_profile="all")
        broken = replace(bundle, resources={"supplemental-data.json": data})
        with pytest.raises(ValueError, match="Frontiers"):
            extract_source_payload(adapter, broken, context)
        conflict = replace(
            bundle,
            resources={
                **bundle.resources,
                "landing.html": _numbered_landing().replace(
                    DOI.encode(), TARGET_DOI.encode()
                ),
            },
        )
        with pytest.raises(ValueError, match="Frontiers"):
            extract_source_payload(adapter, conflict, context)
        # Before the parameter was recorded, the API used the DOI suffix even
        # when a separately captured page contained the internal article ID.
        del bundle.info["parameters"]["frontiers_article_id"]
        bundle.resources["supplemental-data.json"] = b"[]"
        old = extract_source_payload(adapter, bundle, context)
        source = old.content.source_inputs.sources.resources
        assert source["subresources/supplemental-data.json"].url == SUPPLEMENT_API_URL
    assert not offline.calls


@pytest.mark.parametrize(
    ("original", "replacement"),
    [
        (DOI, TARGET_DOI),
        ('content="440991"', 'content="440991a"'),
        ("</head>", '<meta name="citation_firstpage" content="440992"></head>'),
        ("www.frontiersin.org/files", "example.org/files"),
        ("/Articles/440991/", "/Articles/440992/"),
        ("-g001.webp", "-g002.webp"),
        ('id="f1"', 'id="f2"'),
    ],
)
def test_frontiers_unconfirmed_page_does_not_redirect_supplements(
    original, replacement
):
    from paper_fetch.providers.supplementary import fetch_provider_supplementary
    from paper_fetch.runtime import RuntimeContext

    transport = FixtureHtmlTransport(
        {
            XML_URL: http_response(XML_URL, _frontiers_xml(), "text/xml"),
            SUPPLEMENT_API_URL: http_response(
                SUPPLEMENT_API_URL, b"[]", "application/json"
            ),
        }
    )
    landing = _numbered_landing().decode()
    assert original in landing
    with RuntimeContext(env={}, transport=transport) as context:
        context.set_session_cache(
            ("frontiers_landing_source", CANONICAL_FULL_URL),
            landing.replace(original, replacement),
        )
        index, _ = fetch_provider_supplementary(
            FrontiersClient(transport, {}),
            DOI,
            {"doi": DOI, "landing_page_url": CANONICAL_FULL_URL},
            None,
            context=context,
        )
    assert [c["url"] for c in transport.calls] == [XML_URL, SUPPLEMENT_API_URL]
    assert not index.discovery_complete
    assert index.discovery_failures[0]["reason"] == "supplementary_url_unresolved"


def test_frontiers_linked_file_needs_no_page_number():
    from paper_fetch.artifacts import ArtifactStore

    transport = _frontiers_transport(
        {
            CANONICAL_FULL_URL: http_response(
                CANONICAL_FULL_URL, _numbered_landing(), "text/html"
            ),
            XML_URL: http_response(
                XML_URL, _frontiers_xml(supplementary_href=SUPPLEMENT_URL), "text/xml"
            ),
        }
    )
    result = FrontiersClient(transport, {}).fetch_result(
        DOI,
        {"doi": DOI},
        None,
        asset_profile="all",
        artifact_store=ArtifactStore.from_download_dir(None, artifact_mode="none"),
    )
    assert [call["url"] for call in transport.calls] == [
        LEGACY_FULL_URL,
        CANONICAL_FULL_URL,
        XML_URL,
    ]
    assert not result.content.source_inputs.resources
    assert "frontiers_article_id" not in result.content.source_inputs.parameters
    [control] = result.article.diagnostics["attached_supplementary"]["assets"]
    assert control["url"] == SUPPLEMENT_URL


def test_numbered_controls_distinguish_omitted_files_from_conflicting_names():
    from paper_fetch.providers._frontiers_assets import apply_supplementary_urls

    for numbers, bound in (((2,), [2]), ((2, 3), []), ((1, 2, 3), [1, 2])):
        controls = [{"source_href": f"Table_{i}.docx"} for i in (1, 2)]
        entries = [
            {
                "name": f"Table {i}.DOCX",
                "downloadUrl": SUPPLEMENT_URL.replace("Table_1", f"Table_{i}"),
            }
            for i in numbers
        ]
        apply_supplementary_urls(controls, SUPPLEMENT_API_URL, entries, None)
        assert [i for i, a in enumerate(controls, 1) if a.get("download_url")] == bound


def test_frontiers_legacy_grants_follow_sibling_rids_and_preserve_number_order():
    from tests.support.verification.source_audit import audit_source

    xml = _frontiers_xml(table_xml=" ").replace(
        b"</article-meta>",
        b"""<grant-num rid="two">02</grant-num>
        <grant-num rid="one">01</grant-num>
        <grant-num rid="unknown">Unlinked</grant-num>
        <custom-meta><grant-num rid="two">Nested</grant-num></custom-meta>
        <grant-sponsor id="one">Agency</grant-sponsor>
        <grant-sponsor id="two">Agency</grant-sponsor>
        <grant-num rid="two">03</grant-num>
        </article-meta>""",
    )
    content, article = _frontiers_variant(xml)
    first, second = article.metadata.funding
    assert (first.funding_id, first.award_numbers) == ("one", ["01"])
    assert (second.funding_id, second.award_numbers) == ("two", ["02", "03"])
    assert not audit_source(content, article)["checks"]["issues"]
    second.award_numbers.reverse()
    assert any(
        i["code"] == "attribution_mismatch"
        for i in audit_source(content, article)["checks"]["issues"]
    )


def test_frontiers_formula_operators_keep_triangle_and_arrow_directions():
    from xml.etree import ElementTree

    from tests.support.verification.formula_fidelity import _latex_symbols, _mathml

    # fmars.2023.1085679 M25 and fmars.2019.00430 M2, M3.
    node = ElementTree.fromstring(
        "<math><mo>△</mo><mi>ψ</mi><mo>↓</mo><mo>-</mo><mo>↑</mo></math>"
    )
    expected = tuple(_mathml(node))
    value = r"\left. \bigtriangleup \psi \middle\downarrow - \middle\uparrow \right."
    assert tuple(_latex_symbols(value)) == expected
    for wrong in (
        value.replace(r"\bigtriangleup", r"\Delta"),
        value.replace(r"\bigtriangleup", ""),
        value.replace(r"\downarrow", r"\uparrow"),
        value.replace(r"\middle\uparrow", ""),
    ):
        assert tuple(_latex_symbols(wrong)) != expected

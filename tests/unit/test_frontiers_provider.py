from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from unittest import mock

import pytest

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
    assert raw_payload.content.merged_metadata["landing_page_url"] == CANONICAL_FULL_URL
    assert raw_payload.content.source_url == XML_URL
    markdown = raw_payload.content.markdown_text or ""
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
    assert re.search(r"(?m)^\|\s*Variable\s*\|\s*Low\s*\|\s*High\s*\|", markdown)
    assert re.search(r"(?m)^\*Lanice conchilega\*$", markdown)
    assert not re.search(r"(?m)^\|\s*\*Lanice conchilega\*\s*\|\s*\|\s*\|", markdown)
    assert re.search(r"(?m)^\|\s*\*Abra alba\*\s*\|\s*\|\s*\|", markdown)
    lanice_row = markdown.index("*Lanice conchilega*")
    temperature_row = markdown.index("| seawater temperature")
    abra_row = markdown.index("| *Abra alba*")
    salinity_row = markdown.index("| salinity")
    assert lanice_row < temperature_row < abra_row < salinity_row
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
    markdown = raw_payload.content.markdown_text or ""
    assert re.search(
        r"(?m)^\|\s*Metric\s*\|\s*Period / Low\s*\|\s*Period / High\s*\|",
        markdown,
    )
    assert re.search(r"(?m)^\|\s*CO<sub>2</sub>\s*\|\s*1\s*\|\s*2\s*\|", markdown)
    assert re.search(r"(?m)^\|\s*CO<sub>2</sub>\s*\|\s*3\s*\|\s*4\s*\|", markdown)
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
    markdown = raw_payload.content.markdown_text or ""
    assert re.search(
        r"(?m)^\|\s*Metric\s*\|\s*Period / Low\s*\|\s*Period / High\s*\|",
        markdown,
    )
    assert re.search(
        r"(?m)^\|\s*CO<sub>2</sub>\s*\|\s*1\s*\|\s*2\s*\|",
        markdown,
    )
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
    markdown = raw_payload.content.markdown_text or ""
    assert re.search(r"(?m)^\|\s*\|\s*\|$", markdown)
    assert re.search(r"(?m)^\|\s*first row\s*\|\s*1\s*\|", markdown)
    assert re.search(r"(?m)^\|\s*second row\s*\|\s*2\s*\|", markdown)
    assert article.quality.semantic_losses.table_layout_degraded_count == 1
    assert article.quality.semantic_losses.table_semantic_loss_count == 0
    assert raw_payload.content.diagnostics is not None
    assert raw_payload.content.diagnostics["extraction"]["conversion_notes"] == [
        "- Table 1: Source table span or column metadata was invalid or inconsistent "
        "and was repaired during Markdown conversion; cell text was retained, but "
        "the source layout could not be verified exactly."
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
        downloaded_assets=result["assets"],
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
    assert all(url in (result.content.markdown_text or "") for url in TARGET_IMAGE_URLS)
    assert not any(
        url in (result.content.markdown_text or "") for url in TARGET_WRONG_IMAGE_URLS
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
    assert [call["url"] for call in transport.calls] == [XML_URL, SUPPLEMENT_API_URL]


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


def test_frontiers_source_ownership_and_independent_attachment_links():
    from paper_fetch.models.codec import article_from_payload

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
    first = f"[Table_1.docx]({CANONICAL_FULL_URL}#supplementary-material)"
    second = f"[Table_2.docx]({CANONICAL_FULL_URL}#supplementary-material)"
    assert (
        md.index("https://example.org/paper")
        < md.index(first)
        < md.index("Between files.")
        < md.index(second)
    )
    assert md.index("Independent publication note.") < md.index(
        "Metrics and download permissions"
    )


def test_frontiers_xml_back_matter_survives_failed_pdf_without_satisfying_fulltext():
    xml = f"""<article><front><article-meta><article-id pub-id-type="doi">{DOI}</article-id>
    <abstract><p>Public summary.</p></abstract></article-meta></front>
    <body><sec sec-type="author-contributions"><title>Credits</title><p>{"The authors provided technical assistance. " * 30}</p></sec></body>
    <back><ack><p>Grant X-729.</p></ack></back></article>""".encode()
    client = FrontiersClient(
        _frontiers_transport({XML_URL: http_response(XML_URL, xml, "text/xml")}), {}
    )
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
    assert any(call["url"] == PDF_URL for call in client.transport.calls)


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

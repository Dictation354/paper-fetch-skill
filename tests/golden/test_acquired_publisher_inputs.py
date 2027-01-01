"""Replay 2026-09-14 response bytes, preserving endpoint and evidence limits."""

import json
from dataclasses import replace

import pymupdf
import pytest

from paper_fetch.extraction.html.assets import (
    FIGURE_KIND,
    AssetDownloadOptions,
    download_assets,
)
from paper_fetch.extraction.html.signals import HtmlExtractionFailure
from paper_fetch.http import RequestFailure
from paper_fetch.models.schema import RenderOptions
from paper_fetch.providers import _frontiers_xml, elsevier, frontiers, springer
from paper_fetch.providers._iop_html import extract_supplementary_data_assets
from paper_fetch.providers.base import ProviderFailure
from paper_fetch.tracing import trace_event
from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance
from paper_fetch.workflow.rendering import build_fetch_envelope
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.golden_criteria import golden_criteria_asset
from tests.support._paper_fetch_support import FixtureHtmlTransport, RecordingTransport
from tests.support.acquired_publisher_inputs import _record, _response
from tests.support.reviewed_block_provider_paths import _fetch_through_service
from tests.support.trace import trace_facts


def test_elsevier_open_access_pdf_api_complete_response_and_article():
    doi = "10.1016/j.envres.2018.12.059"
    record, body = _record(doi, "original.pdf")
    assert record["status_code"] == 200
    assert record["response_headers"]["x-els-status"] == "OK"
    with pymupdf.open(stream=body, filetype="pdf") as document:
        assert len(document) == 11
        assert doi in document[0].get_text()
    transport = RecordingTransport(
        {("GET", record["requested_url"]): _response(record, body)}
    )
    client = elsevier.ElsevierClient(
        transport, {"ELSEVIER_API_KEY": "offline-fixture-key"}
    )
    # Explicit PDF API invocation; this does not simulate a live XML failure.
    payload = client._fetch_official_pdf_payload(doi)
    assert payload.content.body == body
    assert len(transport.calls) == 1
    article = client.to_article_model(
        {
            "doi": doi,
            "title": "New approach to identifying proper thresholds for a heat warning system using health risk increments",
        },
        payload,
    )
    assert article.quality.has_fulltext
    assert trace_facts(
        trace_event("fulltext", "elsevier_pdf_api", "ok")
    ) in trace_facts(article.trace)
    envelope = build_fetch_envelope(
        article,
        modes={"article", "markdown"},
        render=RenderOptions(include_refs="all", asset_profile="none"),
    )
    assert article.sections[0].text == payload.content.markdown_text
    assert payload.content.markdown_text in envelope.markdown
    acceptance = evaluate_fetch_acceptance(
        envelope, asset_profile="none", doi=doi, expected_doi=doi
    )
    assert acceptance.content.has_fulltext
    assert acceptance.overall == "degraded"


@pytest.mark.parametrize(
    "doi,provider,pages",
    [
        ("10.1038/s43247-024-01295-w", "springer", 10),
        ("10.3389/fmars.2023.1101972", "frontiers", 12),
    ],
)
def test_acquired_same_paper_pdf_current_provider_and_acceptance(doi, provider, pages):
    record, body = _record(doi, "original.pdf")
    fixture = golden_corpus_fixture_for_doi(doi)
    transport = FixtureHtmlTransport({record["requested_url"]: _response(record, body)})
    client = (
        springer.SpringerClient if provider == "springer" else frontiers.FrontiersClient
    )(transport, {})
    metadata = {
        "doi": doi,
        "title": fixture.title,
        "provider": provider,
        "official_provider": True,
        "landing_page_url": record["requested_url"]
        .removesuffix(".pdf")
        .removesuffix("/pdf"),
        "fulltext_links": [
            {"url": record["requested_url"], "content_type": "application/pdf"}
        ],
    }
    # The shared streaming transport replays the captured PDF response.
    envelope = _fetch_through_service(client, fixture, metadata)
    article = envelope.article
    assert article is not None and article.quality.has_fulltext
    assert article.source == f"{provider}_pdf"
    assert trace_facts(
        trace_event("fulltext", f"{provider}_pdf_fallback", "ok")
    ) in trace_facts(article.trace)
    text = article.to_ai_markdown(include_refs="all", max_tokens="full_text")
    assert article.sections[0].text in text
    with pymupdf.open(stream=body, filetype="pdf") as document:
        assert len(document) == pages
        assert doi in document[0].get_text()
    acceptance = evaluate_fetch_acceptance(
        envelope, asset_profile="none", doi=doi, expected_doi=doi
    )
    assert acceptance.overall == "degraded"


@pytest.mark.parametrize("header_case", ["original", "upper"])
def test_elsevier_actual_first_page_entitlement_response_is_rejected(header_case):
    doi = "10.1016/j.agrformet.2024.109975"
    record, body = _record(doi, "acquisition/pdf-first-page.pdf")
    response = _response(record, body)
    if header_case == "upper":
        # Header casing is a mechanism variation; body stays the real response.
        response["headers"] = {
            key.upper(): value for key, value in response["headers"].items()
        }
    with pymupdf.open(stream=body, filetype="pdf") as document:
        assert len(document) == 1 and doi in document[0].get_text()
    transport = RecordingTransport({("GET", record["requested_url"]): response})
    client = elsevier.ElsevierClient(
        transport, {"ELSEVIER_API_KEY": "injected-test-key"}
    )
    with pytest.raises(ProviderFailure, match="API route is not entitled") as failure:
        client._fetch_official_pdf_payload(doi)
    assert failure.value.code == "no_access"
    assert failure.value.diagnostics.details["api_entitlement"][
        "confirmed_article_paywall"
    ]["confirmed"]


@pytest.mark.parametrize(
    "status", [None, "WARNING - Bibliographic metadata may be incomplete"]
)
def test_elsevier_synthetic_pdf_unrelated_warning_control(status):
    from tests.support._paper_fetch_support import fulltext_pdf_bytes, http_response

    # Mechanism control: synthetic full PDF and optional unrelated warning.
    doi = "10.1016/j.example.2024.100001"
    client = elsevier.ElsevierClient(None, {"ELSEVIER_API_KEY": "injected-test-key"})
    url = client._official_article_url(doi)
    headers = {"x-els-status": status} if status else {}
    client.transport = RecordingTransport(
        {
            ("GET", url): http_response(
                url,
                fulltext_pdf_bytes(doi=doi),
                "application/pdf",
                headers=headers,
            )
        }
    )
    payload = client._fetch_official_pdf_payload(doi)
    assert payload.content.route_kind == "pdf_fallback"
    assert payload.content.markdown_text


def test_iop_actual_data_challenge_rejects_as_attachment_index():
    doi = "10.1088/2058-9565/ac3460"
    record, body = _record(doi, "acquisition/data-challenge.html")
    assert record["status_code"] == 200
    with pytest.raises(HtmlExtractionFailure) as failure:
        extract_supplementary_data_assets(
            body.decode(), record["requested_url"], expected_doi=doi
        )
    assert failure.value.reason == "iop_supplementary_index_blocked"


def test_tandf_actual_figure_challenge_reports_failed_asset(tmp_path):
    from urllib.parse import urljoin

    from bs4 import BeautifulSoup

    from paper_fetch.providers.tandf import TandfClient
    from tests.support.tandf_lst_render import DOI, URL, source_html

    record, body = _record(DOI, "acquisition/figure-1-challenge.html")
    url = record["requested_url"]
    raw = source_html()
    soup = BeautifulSoup(raw, "lxml")
    thumbnail = soup.select_one(".figureView a.thumbnail[data-id=F0001] img[src]")
    preview = urljoin(URL, thumbnail["src"])
    assignment = "window.tandf.tfviewerdata = "
    script = next(
        s.get_text() for s in soup.select("script") if assignment in s.get_text()
    )
    viewer = json.loads(script.split(assignment, 1)[1].strip().removesuffix(";"))
    primary = next(f for f in viewer["figures"] if f["id"] == "F0001")
    original = BeautifulSoup(primary["content"], "lxml").select_one("img[src]")
    assert url == urljoin(URL, original["src"]) and url != preview
    markdown, extraction = TandfClient(None, {}).extract_markdown(
        raw, URL, metadata={"doi": DOI}
    )
    figure = next(
        a for a in extraction["extracted_assets"] if a.get("preview_url") == preview
    )
    assert figure["full_size_url"] == url
    assert figure["url"] == url
    assert thumbnail.parent["data-id"] in figure["reference_targets"]
    assert preview == figure["preview_url"] and figure["source_alt"] == thumbnail["alt"]
    assert url in markdown
    transport = RecordingTransport(
        {
            ("GET", url): RequestFailure(
                record["status_code"],
                record["error"],
                body=body,
                headers=record["response_headers"],
                url=record["final_url"],
            )
        }
    )
    result = download_assets(
        FIGURE_KIND,
        transport,
        article_id=DOI,
        assets=[figure],
        output_dir=tmp_path,
        user_agent="offline replay",
        asset_profile="body",
        options=AssetDownloadOptions(
            candidate_builder=lambda *_a, **_k: [url],
            asset_download_concurrency=1,
            fetch_policy="direct_then_browser",
            provider_name="tandf",
        ),
    )
    assert result["assets"] == []
    assert len(result["asset_failures"]) == 1
    failure = result["asset_failures"][0]
    assert failure["source_url"] == url
    assert failure["status"] == 403
    assert failure["reason"] == record["error"]
    assert record["response_headers"]["cf-mitigated"] == "challenge"
    assert b"Just a moment..." in body
    assert not list(tmp_path.rglob("*.jpg"))


def test_frontiers_actual_api_resolves_same_article_supplementary_link():
    doi = "10.3389/fmars.2023.1101972"
    api, api_body = _record(doi, "acquisition/supplemental-data.json")
    transport = RecordingTransport(
        {("GET", api["requested_url"]): _response(api, api_body)}
    )
    fixture = golden_corpus_fixture_for_doi(doi)
    client = frontiers.FrontiersClient(transport, {})
    metadata = {"doi": doi}
    payload = _frontiers_xml.extract_xml_payload(
        client,
        doi,
        metadata,
        fixture.raw_path.read_bytes(),
        fixture.source_url,
        fixture.content_type or "text/xml",
        fixture.landing_url,
        "canonical",
    )
    inputs = payload.content.source_inputs
    assets = client._resolve_supplementary_urls(
        payload.content.extracted_assets, doi, inputs=inputs
    )
    (resolved,) = [
        a for a in assets if a.get("source_href", "").casefold() == "table_1.docx"
    ]
    official_url = json.loads(api_body)[0]["downloadUrl"]
    assert resolved["download_url"] == official_url
    assert (
        inputs.sources.resources["subresources/supplemental-data.json"].body == api_body
    )
    payload.content = replace(payload.content, extracted_assets=assets)
    article = client.to_article_model(metadata, payload)
    rendered = article.to_ai_markdown(
        include_refs="none", max_tokens="full_text", asset_profile="all"
    )
    assert any(
        official_url in (a.original_url, a.download_url, a.source_url)
        for a in article.assets
    )
    assert "Supplementary material" in rendered
    assert rendered.count(f"]({official_url})") == 1
    assert len(transport.calls) == 1


@pytest.mark.parametrize("page_kind", ["excerpt", "captured"])
def test_arxiv_same_version_ancillary_discovery_and_article_link_metadata(page_kind):
    from paper_fetch.models.builders import article_from_markdown
    from paper_fetch.providers._arxiv_ancillary import discover_arxiv_ancillary_assets
    from paper_fetch.runtime import RuntimeContext
    from tests.support._paper_fetch_support import http_response

    doi = "10.48550/arxiv.0811.2625v2"
    abs_url = "https://arxiv.org/abs/0811.2625v2"
    details_url = "https://arxiv.org/src/0811.2625v2/anc"
    responses = {
        ("GET", abs_url): http_response(
            abs_url,
            golden_criteria_asset(doi, "abstract-excerpt.html").read_bytes(),
            "text/html",
        ),
        ("GET", details_url): http_response(
            details_url,
            golden_criteria_asset(doi, "ancillary-excerpt.html").read_bytes(),
            "text/html",
        ),
    }
    if page_kind == "captured":
        for filename in ("abstract-page.html", "ancillary-page.html"):
            record, body = _record(doi, "acquisition/" + filename)
            assert record["status_code"] == 200
            responses[("GET", record["requested_url"])] = _response(record, body)
    transport = RecordingTransport(responses)
    with RuntimeContext(env={}) as context:
        version, discovered = discover_arxiv_ancillary_assets(
            transport, "0811.2625v2", user_agent="offline replay", context=context
        )
    assert version == "0811.2625v2" and not discovered["asset_failures"]
    assert {a["source_path"] for a in discovered["assets"]} == {
        "solve-sparse-opt-check-small.nb",
        "solve-sparse-opt-check-small.pdf",
    }
    article = article_from_markdown(
        source="arxiv_html",
        doi=doi,
        metadata={"title": "Maximizing the number of q-colorings"},
        markdown_text="## Ancillary files",
        assets=discovered["assets"],
    )
    rendered = article.to_ai_markdown(
        include_refs="none", max_tokens="full_text", asset_profile="all"
    )
    links = {
        url
        for a in article.assets
        for url in (a.original_url, a.download_url, a.source_url)
    }
    for asset in discovered["assets"]:
        assert asset["url"] in links
        assert asset["source_path"] in rendered
    assert len(transport.calls) == 2

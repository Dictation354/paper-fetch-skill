"""Captured abstract-only HTML retains its diagnosis after injected PDF recovery."""

import pytest
from bs4 import BeautifulSoup

from paper_fetch.models.schema import FetchEnvelope, Quality
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.springer import SpringerClient
from paper_fetch.runtime import RuntimeContext
from paper_fetch.tracing import trace_event
from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance
from tests.support._paper_fetch_support import FixtureHtmlTransport
from tests.support.acquired_publisher_inputs import _record, _response


@pytest.mark.parametrize(
    "doi,capture,expected_reason",
    [
        ("10.1186/s40359-026-04991-8", "template-gaps-2026-09-16", "abstract_only"),
        (
            "10.1038/s41419-026-09210-1",
            "requested-templates-2026-09-16",
            "abstract_only",
        ),
    ],
)
def test_abstract_only_diagnostic_survives_successful_pdf_recovery(
    doi, capture, expected_reason, monkeypatch
):
    record, body = _record(doi, f"acquisition/{capture}/article-response.html")
    main = BeautifulSoup(body, "lxml").select_one(".c-article-body .main-content")
    assert main is not None and not main.get_text(strip=True)
    transport = FixtureHtmlTransport({record["requested_url"]: _response(record, body)})
    metadata = {"doi": doi, "landing_page_url": record["requested_url"]}
    client = SpringerClient(transport, {})
    # PDF retrieval/conversion is outside this test's evidence scope.
    pdf = RawFulltextPayload(
        provider="springer",
        content=ProviderContent(
            route_kind="pdf_fallback",
            source_url=record["requested_url"] + ".pdf",
            content_type="application/pdf",
            body=b"%PDF",
            markdown_text="opaque PDF output",
            merged_metadata=metadata,
        ),
        trace=[trace_event("fulltext", "springer_pdf_fallback", "ok")],
    )

    def recovered_pdf(attempt, **kwargs):
        assert attempt.diagnostics.reason == expected_reason
        assert attempt.body_sections is not None
        return pdf

    monkeypatch.setattr(client, "_fetch_pdf_payload_from_html_attempt", recovered_pdf)
    with RuntimeContext(env={}, transport=transport) as context:
        result = client.fetch_result(doi, metadata, None, context=context)
    events = [
        e
        for e in result.trace
        if e.component == "springer_html" and e.outcome == "fail"
    ]
    assert len(events) == 1
    assert events[0].code == expected_reason
    assert events[0].message
    assert events[0].http_status == 200
    assert result.content.route_kind == "pdf_fallback"
    assert result.content.markdown_text == "opaque PDF output"
    assert result.content.diagnostics["html_failure"]["failure_code"] == expected_reason
    acceptance = evaluate_fetch_acceptance(
        FetchEnvelope(
            doi=doi,
            source="springer_pdf",
            article=result.article,
            trace=result.trace,
            quality=Quality(has_fulltext=True),
        ),
        asset_profile="none",
    )
    assert any(expected_reason in code for code in acceptance.provenance.failure_codes)
    assert acceptance.overall != "complete"


def test_early_release_retains_public_sections_after_pdf_failure(monkeypatch):
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers._pdf_common import PdfFetchFailure
    from tests.support.markdown_presentation import visible_markdown

    doi = "10.1038/s41419-026-09210-1"
    record, body = _record(
        doi, "acquisition/requested-templates-2026-09-16/article-response.html"
    )
    source = BeautifulSoup(body, "lxml")
    url = record["requested_url"]
    transport = FixtureHtmlTransport({url: _response(record, body)})
    client = SpringerClient(transport, {})

    def unavailable(attempt, **kwargs):
        assert attempt.diagnostics.body_metrics["char_count"] == 0
        raise PdfFetchFailure("pdf_download_failed", "Same-article PDF unavailable.")

    monkeypatch.setattr(client, "_fetch_pdf_payload_from_html_attempt", unavailable)
    with RuntimeContext(env={}, transport=transport) as context:
        result = client.fetch_result(
            doi,
            {"doi": doi, "landing_page_url": url},
            None,
            asset_profile="all",
            context=context,
        )
    restored = article_from_payload(result.article.to_dict())
    assert restored.sections == result.article.sections
    assert [a.original_url for a in restored.assets] == [
        a.original_url for a in result.article.assets
    ]
    assert restored.to_ai_markdown(
        asset_profile="all"
    ) == result.article.to_ai_markdown(asset_profile="all")
    assert restored.quality.content_kind == "abstract_only"
    assert not restored.quality.has_fulltext
    rendered = visible_markdown(
        restored.to_ai_markdown(asset_profile="all", max_tokens="full_text")
    )
    cursor = 0
    for selector in [
        "#Ack1-content > p",
        "#Fun-content > p",
        "#author-information-content ol.c-article-author-information__list li",
    ]:
        node = source.select_one(selector)
        expected = " ".join(node.stripped_strings)
        assert rendered.count(expected) == 1
        cursor = rendered.index(expected, cursor) + len(expected)
    link = source.select_one("[data-test='supp-info-link']")
    assert link["href"] in [a.original_url for a in restored.assets]
    assert link["href"] in restored.to_ai_markdown(
        asset_profile="all", max_tokens="full_text"
    )


@pytest.mark.parametrize("abstract_variant", [False, True])
def test_materials_keep_article_scope_through_html_and_pdf_delivery(
    abstract_variant, tmp_path, monkeypatch
):
    import json
    from pathlib import Path
    from urllib.parse import urljoin
    from uuid import uuid4

    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.manifest import ManifestOutputArtifactSpec, build_manifest_record
    from paper_fetch.models.codec import envelope_from_payload
    from paper_fetch.models.schema import RenderOptions
    from paper_fetch.targeted_assets import (
        context_from_envelope,
        context_from_manifest,
        fetch_selected_assets,
    )
    from paper_fetch.workflow.rendering import build_fetch_envelope
    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.golden_criteria import golden_criteria_asset
    from tests.support._paper_fetch_support import http_response

    doi = "10.1038/s43247-024-01295-w"
    fixture = golden_corpus_fixture_for_doi(doi)
    url = fixture.source_url
    html = golden_criteria_asset(doi, "original.html").read_bytes()
    soup = BeautifulSoup(html, "lxml")
    controls = soup.select("article [data-test='supp-info-link']")
    assert [control["data-track-label"] for control in controls] == [
        "peer review file",
        "supplementary information",
    ]
    expected = [
        urljoin(url, control["href"])
        for control in controls
        if control["data-track-label"] == "supplementary information"
    ]
    record, original_pdf = _record(doi, "original.pdf")
    pdf_url = record["requested_url"]
    pdf_response = _response(record, original_pdf)
    pdf_response["url"] = pdf_url + "?error=cookies_not_supported&code=fixture-state"
    attachment_bytes = b"%PDF-1.4\nAttachment delivery test body\n"
    if abstract_variant:
        from paper_fetch.providers import _pdf_common
        from tests.support.replay import PDF_MARKDOWN
        from tests.support.wiley_page_assets import png_bytes

        def render_with_images(
            pdf_path, *, asset_profile, asset_output_dir, source_url
        ):
            assert pdf_path.read_bytes() == original_pdf
            directory = _pdf_common._pdf_image_dir(asset_output_dir, asset_profile)
            directory.mkdir(parents=True, exist_ok=True)
            markdown = PDF_MARKDOWN
            for index in (1, 2):
                image = directory / f"image-{index}.png"
                image.write_bytes(png_bytes(width=320 + index))
                markdown += f"\n\n![]({image.name})"
            return _pdf_common._normalize_pdf_markdown_image_assets(
                markdown, image_dir=directory, source_url=source_url
            )

        monkeypatch.setattr(
            _pdf_common, "render_pdf_markdown_result", render_with_images
        )
        # Change only the accepted body region of the captured landing page.
        soup.select_one("article .main-content").clear()
        html = str(soup).encode()
    transport = FixtureHtmlTransport(
        {
            url: http_response(url, html, "text/html"),
            pdf_url: pdf_response,
            expected[0]: http_response(
                expected[0], attachment_bytes, "application/pdf"
            ),
        }
    )
    metadata = {
        "doi": doi,
        "title": fixture.title,
        "landing_page_url": url,
        "fulltext_links": [{"url": pdf_url, "content_type": "application/pdf"}],
    }
    client = SpringerClient(transport, {})
    # The archived HTML verifies the controls. The attachment response is synthetic.
    with RuntimeContext(
        env={},
        transport=transport,
        artifact_mode="markdown-assets" if abstract_variant else "none",
        download_dir=tmp_path,
    ) as context:
        result = client.fetch_result(
            doi,
            metadata,
            tmp_path,
            asset_profile="all",
            artifact_store=context.artifact_store,
            context=context,
        )

    assert result.content.route_kind == ("pdf_fallback" if abstract_variant else "html")
    envelope = build_fetch_envelope(
        result.article,
        modes={"article", "markdown"},
        render=RenderOptions(asset_profile="all"),
    )
    restored = envelope_from_payload(envelope.to_dict())
    materials = restored.supplementary
    assert materials.discovery_complete and materials.identity_verified
    assert [asset["url"] for asset in materials.assets] == expected
    assert [asset["source_page_url"] for asset in materials.assets] == [url]
    assert materials.operation == ("download" if abstract_variant else "index")
    assert restored.markdown == envelope.markdown
    run_id = uuid4()
    directory = tmp_path / ".paper-fetch-results" / str(run_id) / "1"
    artifacts = save_reading_artifacts(
        directory, envelope=restored, output_dir=tmp_path
    )
    paths = {item.kind: Path(item.path) for item in artifacts}
    index = paths["supplementary_index"].read_text()
    assert expected[0] in index and controls[0]["href"] not in index
    if not abstract_variant:
        assert all(not asset.get("path") for asset in materials.assets)
        return

    assert restored.article.sections[0].text == result.content.markdown_text
    assert result.content.source_url == pdf_url
    assert result.content.markdown_text in restored.markdown
    assert Path(materials.assets[0]["path"]).read_bytes() == attachment_bytes
    assert expected[0] not in restored.markdown
    from paper_fetch.models.objects import descriptors

    objects = json.loads(paths["object_index"].read_text())
    images = list(descriptors(objects))
    assert all(
        o["label"] is None and not o["caption_bound"]
        for o in objects["objects"]
        if o["kind"] == "pdf_extracted_image"
    )
    assert all(i["kind"] == "pdf_extracted_image" for i in images)
    assert len(images) == len(result.article.assets) > 1
    assert len({image["asset_id"] for image in images}) == len(images)
    body_lines = paths["reading_markdown"].read_text().splitlines()
    for image in images:
        assert image["source_url"] == result.content.source_url
        for position in image["body_positions"]:
            assert body_lines[position["line"] - 1][
                position["column"] - 1 :
            ].startswith("![")
    cached_payload = envelope.to_dict()
    cached_payload["diagnostics"]["object_index"] = images[:1]
    cached = envelope_from_payload(cached_payload)
    assert [image["asset_id"] for image in context_from_envelope(cached).assets] == [
        image["asset_id"] for image in images
    ]
    artifacts.extend(
        ManifestOutputArtifactSpec(kind="local_asset", path=asset.path)
        for asset in restored.article.assets
        if asset.path
    )
    manifest = build_manifest_record(
        archive_root=tmp_path,
        run_id=run_id,
        tool_version="test",
        index=1,
        attempt=1,
        query=doi,
        request_parameters={"strategy": {"asset_profile": "all"}},
        envelope=restored,
        asset_profile="all",
        output_artifacts=artifacts,
    )
    manifest_path = directory / "manifest.json"
    manifest_path.write_text(manifest.model_dump_json())
    selected = images[-1]
    fetched = fetch_selected_assets(
        context_from_manifest(manifest_path),
        asset_ids=[selected["asset_id"]],
        output_dir=str(tmp_path / "selected"),
        before_network=lambda: pytest.fail("Indexed local PNG needed network access"),
    )
    assert (
        Path(fetched["results"][0]["path"]).read_bytes()
        == (tmp_path / selected["path"]).read_bytes()
    )

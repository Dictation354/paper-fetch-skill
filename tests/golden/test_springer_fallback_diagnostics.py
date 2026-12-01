"""Captured abstract-only HTML retains its diagnosis after injected PDF recovery."""

import pytest
from bs4 import BeautifulSoup

from paper_fetch.models import FetchEnvelope, Quality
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
        assert attempt.body_sections is not None and not attempt.body_markdown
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

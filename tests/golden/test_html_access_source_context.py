"""Publisher HTML through retrieval and rendering with offline response replays."""

from types import SimpleNamespace
from unittest import mock

import pytest
from bs4 import BeautifulSoup

from paper_fetch.providers.browser_runtime import types as browser_types
from tests.golden_criteria import golden_criteria_asset, golden_criteria_sample_for_doi
from tests.support._browser_workflow_deps import install_browser_workflow_deps
from tests.support._paper_fetch_support import RecordingTransport
from tests.support.acquired_article_assets import CLIENTS
from tests.support.markdown_presentation import visible_markdown
from tests.support.reviewed_block_provider_paths import _fetch_through_service

PROSE = "Participants could get access to the measurements after completing the study."
FOLLOWING = "The measurements were then reviewed by the study team."
AMS_SENTENCE = "Anyone who wants to get access to the in situ data can contact the corresponding author."


def _fetch_html(doi, html, tmp_path, *, source_url=None):
    sample = golden_criteria_sample_for_doi(doi)
    provider = sample["publisher"]
    url = source_url or sample.get("source_url") or sample["landing_url"]
    transport = RecordingTransport({})
    client = CLIENTS[provider](transport, {})
    runtime = browser_types.BrowserRuntimeConfig(
        provider=provider,
        doi=doi,
        artifact_dir=tmp_path,
        headless=True,
        user_agent=None,
    )
    response = browser_types.BrowserFetchedHtml(
        source_url=url,
        final_url=url,
        html=html,
        response_status=200,
        response_headers={"content-type": "text/html"},
        title=sample.get("title"),
        summary="",
        browser_context_seed={},
    )
    html_fetch = mock.Mock(return_value=response)
    forbidden = mock.Mock(side_effect=AssertionError("Unexpected PDF fallback"))
    install_browser_workflow_deps(
        client,
        load_runtime_config=mock.Mock(return_value=runtime),
        ensure_runtime_ready=mock.Mock(),
        fetch_html_with_browser=html_fetch,
        warm_browser_context=mock.Mock(return_value={}),
        fetch_pdf_with_browser=forbidden,
    )
    payloads = []
    fetch_raw_fulltext = client.fetch_raw_fulltext

    def record_payload(*args, **kwargs):
        payload = fetch_raw_fulltext(*args, **kwargs)
        payloads.append(payload)
        return payload

    with mock.patch.object(client, "fetch_raw_fulltext", side_effect=record_payload):
        envelope = _fetch_through_service(
            client,
            SimpleNamespace(doi=doi, provider=provider, source_url=url),
            {
                "doi": doi,
                "title": sample.get("title"),
                "landing_page_url": url,
                "official_provider": True,
                "provider": provider,
            },
            output_dir=tmp_path,
        )
    html_fetch.assert_called_once()
    forbidden.assert_not_called()
    assert envelope.article.doi == doi
    assert envelope.article.quality.has_fulltext
    (payload,) = payloads
    assert payload.content.route_kind == "html"
    assert "html" in payload.content.content_type
    return envelope.article


@pytest.mark.parametrize(
    "doi,selector,heading",
    [
        ("10.1126/science.aeg3511", "#bodymatter figure .caption", None),
        (
            "10.1073/pnas.2309123120",
            "#sec-2-1 [role=paragraph]",
            "Land Cover Classification Data",
        ),
        ("10.1111/gcb.16998", "#gcb16998-sec-0001 > p", "Introduction"),
        (
            "10.1088/2058-9565/ac3460",
            ".wd-jnl-art-full-text .article-text p",
            "Introduction",
        ),
        ("10.1080/17538947.2022.2137254", "#S001 > p", "Introduction"),
    ],
)
def test_authored_access_words_keep_html_route_and_source_order(
    doi, selector, heading, tmp_path
):
    # Minimal variant. Retain the untouched publisher section and object structure.
    soup = BeautifulSoup(
        golden_criteria_asset(doi, "original.html").read_text(), "lxml"
    )
    target = soup.select_one(selector)
    assert target is not None
    target.insert(0, PROSE + " " + FOLLOWING + " ")
    article = _fetch_html(doi, str(soup), tmp_path)

    (section,) = [
        section
        for section in article.sections
        if PROSE in visible_markdown(section.text)
    ]
    if heading:
        assert heading.lower() in section.heading.lower()
    else:
        assert "Yellowstone’s Grand Prismatic Spring" in visible_markdown(section.text)
    rendered = visible_markdown(
        article.to_ai_markdown(include_refs="all", max_tokens="full_text")
    )
    for text in (visible_markdown(section.text), rendered):
        assert text.count(PROSE) == 1
        assert PROSE + " " + FOLLOWING in text


def test_ams_original_data_statement_keeps_html_route_and_section_order(tmp_path):
    doi = "10.1175/jpo-d-24-0098.1"
    raw = golden_criteria_asset(doi, "landing.html").read_text()
    soup = BeautifulSoup(raw, "lxml")
    (source,) = [
        p for p in soup.select("#articleBody p") if AMS_SENTENCE in p.get_text()
    ]
    assert (
        source.find_previous("h2").get_text(strip=True)
        == "Data availability statement."
    )
    article = _fetch_html(doi, raw, tmp_path)
    (statement,) = [
        section for section in article.sections if section.kind == "data_availability"
    ]
    assert statement.heading == "Data availability statement."
    assert AMS_SENTENCE in visible_markdown(statement.text)
    rendered = visible_markdown(
        article.to_ai_markdown(include_refs="all", max_tokens="full_text")
    )
    assert rendered.count(AMS_SENTENCE) == 1
    assert (
        rendered.index("Data availability statement.")
        < rendered.index(AMS_SENTENCE)
        < rendered.index("References", rendered.index(AMS_SENTENCE))
    )


def test_wiley_original_chat_access_notice_keeps_article_fulltext(tmp_path):
    doi = "10.1111/gcb.16998"
    raw = golden_criteria_asset(
        doi, "acquisition/primary-refresh-2026-11-29/original.html"
    ).read_text()
    soup = BeautifulSoup(raw, "lxml")
    assert "Institutional access does not support permanent conversation storage." in (
        soup.select_one(".empty-message").get_text(" ", strip=True)
    )
    article = _fetch_html(doi, raw, tmp_path)
    assert any(
        "introduction" in section.heading.lower()
        for section in article.sections
        if section.heading and section.kind == "body"
    )


def test_annualreviews_original_hidden_purchase_popup_keeps_fulltext(tmp_path):
    doi = "10.1146/annurev-med-120811-171056"
    url = f"https://www.annualreviews.org/content/journals/{doi}"
    raw = golden_criteria_asset(
        doi, "acquisition/primary-refresh-2026-11-29/original.html"
    ).read_text()
    soup = BeautifulSoup(raw, "lxml")
    popup = soup.select_one(".modal.fade .c-purchase__type-description")
    assert (
        "Sign in to access your institutional or personal subscription"
        in popup.get_text(" ", strip=True)
    )
    assert "REPERTOIRE OF SOMATIC MUTATIONS IN CANCER" in (
        soup.select_one("#itemFullTextId").get_text(" ", strip=True)
    )

    article = _fetch_html(doi, raw, tmp_path, source_url=url)
    assert any(
        "repertoire of somatic mutations in cancer" in section.heading.lower()
        for section in article.sections
        if section.heading and section.kind == "body"
    )

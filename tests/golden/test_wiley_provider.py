from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest import mock

from paper_fetch.providers import wiley as wiley_provider
from paper_fetch.providers.browser_runtime import types as browser_types
from paper_fetch.providers.browser_workflow.shared import default_browser_workflow_deps
from paper_fetch.runtime import RuntimeContext
from tests.golden_criteria import golden_criteria_asset
from tests.support.test_evidence import evidence_cache as cache


@cache
def _extract_fixture_markdown(doi: str) -> tuple[str, dict[str, Any]]:
    client = wiley_provider.WileyClient(transport=None, env={})
    html = golden_criteria_asset(doi, "original.html").read_text(
        encoding="utf-8",
        errors="ignore",
    )
    return client.extract_markdown(
        html,
        f"https://onlinelibrary.wiley.com/doi/full/{doi}",
        metadata={"doi": doi, "title": ""},
    )


def test_markdown_review_loop_structure_figure_and_supplementary_fixture() -> None:
    markdown, extraction = _extract_fixture_markdown("10.1111/gcb.16414")

    assert "## Abstract" in markdown
    assert "## 1 INTRODUCTION" in markdown
    assert "**Figure 1.** Conceptual diagram of velocity" in markdown
    assert "DATA AVAILABILITY STATEMENT" in markdown
    assert len(extraction["references"]) >= 50
    assert "Open in figure viewer" not in markdown
    assert "PowerPoint" not in markdown


def test_markdown_review_loop_table_and_pdf_fallback_fixture() -> None:
    markdown, extraction = _extract_fixture_markdown("10.1111/cas.16395")

    assert "## 1 INTRODUCTION" in markdown
    assert "**Table 1.** AI-SaMD approved as a medical device" in markdown
    assert "| Research area" in markdown
    assert len(extraction["references"]) >= 80
    assert "Open in figure viewer" not in markdown
    assert "PowerPoint" not in markdown


def test_markdown_review_loop_formula_references_and_abstract_only_fixture() -> None:
    formula_markdown, _ = _extract_fixture_markdown("10.1111/gcb.15322")
    references_markdown, references_extraction = _extract_fixture_markdown(
        "10.1111/gcb.16998"
    )

    from paper_fetch.providers._wiley_html import extract_formula_assets

    source = golden_criteria_asset("10.1111/gcb.15322", "original.html").read_text()
    images = extract_formula_assets(
        source, "https://onlinelibrary.wiley.com/doi/full/10.1111/gcb.15322"
    )
    assert len(images) == 11
    assert all(
        a["formula_source"] == "native_image" and a["url"] in formula_markdown
        for a in images
    )
    assert "![Formula]" in formula_markdown
    assert "## Abstract" in references_markdown
    assert len(references_extraction["references"]) >= 70
    assert "Drought thresholds" in references_markdown
    assert "Open in figure viewer" not in references_markdown
    assert "PowerPoint" not in references_markdown


def test_wiley_confirmed_403_html_passes_markdown_and_availability(
    monkeypatch,
    tmp_path: Path,
) -> None:
    doi = "10.1111/gcb.16414"
    landing_url = f"https://onlinelibrary.wiley.com/doi/{doi}"
    html = golden_criteria_asset(doi, "original.html").read_text(
        encoding="utf-8",
        errors="ignore",
    )
    runtime = browser_types.BrowserRuntimeConfig(
        provider="wiley",
        doi=doi,
        artifact_dir=tmp_path / "artifacts",
        headless=True,
        user_agent=None,
        profile_dir=None,
        user_data_dir=None,
    )
    browser_html = browser_types.BrowserFetchedHtml(
        source_url=landing_url,
        final_url=landing_url,
        html=html,
        response_status=403,
        response_headers={"content-type": "text/html"},
        title="Global Change Biology",
        summary="Wiley article body",
        browser_context_seed={},
        diagnostics={
            "browser_runtime_trace": {
                "candidates": [
                    {
                        "status": 403,
                        "result": "success",
                        "http_access_status_review": {
                            "status": 403,
                            "body_ready": True,
                            "doi_evidence_present": True,
                            "doi_evidence_sources": ["citation_meta"],
                            "doi_match": True,
                            "doi_match_sources": ["citation_meta"],
                            "blocking_signals": [],
                            "candidate_confirmed": True,
                            "status_override_applied": True,
                            "fulltext_acceptance": "pending",
                            "accepted": False,
                            "reason": "pending_fulltext_acceptance",
                        },
                    }
                ]
            }
        },
    )
    html_fetch = mock.Mock(return_value=browser_html)
    pdf_fetch = mock.Mock()
    monkeypatch.setattr(
        "paper_fetch.providers.browser_workflow.pdf_fallback.fetch_seeded_browser_pdf_payload",
        pdf_fetch,
    )
    deps = replace(
        default_browser_workflow_deps(),
        load_runtime_config=mock.Mock(return_value=runtime),
        ensure_runtime_ready=mock.Mock(),
        fetch_html_with_browser=html_fetch,
    )
    client = wiley_provider.WileyClient(transport=None, env={}, deps=deps)
    context = RuntimeContext(env={})
    try:
        raw_payload = client.fetch_raw_fulltext(
            doi,
            {"doi": doi, "landing_page_url": landing_url},
            context=context,
        )
    finally:
        context.close()

    assert raw_payload.content is not None
    assert raw_payload.content.route_kind == "html"
    diagnostics = raw_payload.content.diagnostics
    assert diagnostics["availability_diagnostics"]["accepted"] is True
    assert diagnostics["html_attempts"][0]["response_status"] == 403
    review = diagnostics["browser_runtime_trace"]["candidates"][0][
        "http_access_status_review"
    ]
    assert review["status"] == 403
    assert review["accepted"] is True
    assert review["fulltext_acceptance"] == "accepted"
    assert review["reason"] == "fulltext_accepted"
    html_fetch.assert_called_once()
    pdf_fetch.assert_not_called()
    assert not list(tmp_path.rglob("storage-state.json"))


def test_wiley_confirmed_403_extraction_failure_continues_next_candidate(
    monkeypatch,
    tmp_path: Path,
) -> None:
    doi = "10.1111/gcb.16414"
    landing_url = f"https://onlinelibrary.wiley.com/doi/{doi}"
    full_url = f"https://onlinelibrary.wiley.com/doi/full/{doi}"
    accepted_html = golden_criteria_asset(doi, "original.html").read_text(
        encoding="utf-8",
        errors="ignore",
    )
    runtime = browser_types.BrowserRuntimeConfig(
        provider="wiley",
        doi=doi,
        artifact_dir=tmp_path / "artifacts",
        headless=True,
        user_agent=None,
        profile_dir=None,
        user_data_dir=None,
    )
    provisional_review = {
        "status": 403,
        "body_ready": True,
        "doi_evidence_present": True,
        "doi_evidence_sources": ["citation_meta"],
        "doi_match": True,
        "doi_match_sources": ["citation_meta"],
        "blocking_signals": [],
        "candidate_confirmed": True,
        "status_override_applied": True,
        "fulltext_acceptance": "pending",
        "accepted": False,
        "reason": "pending_fulltext_acceptance",
    }
    first_result = browser_types.BrowserFetchedHtml(
        source_url=landing_url,
        final_url=landing_url,
        html=(
            "<html><head><meta name='citation_doi' "
            f"content='{doi}'><title>Article</title></head>"
            "<body><main>Short shell</main></body></html>"
        ),
        response_status=403,
        response_headers={"content-type": "text/html"},
        title="Article",
        summary="Short shell",
        browser_context_seed={},
        diagnostics={
            "browser_runtime_trace": {
                "candidate_count": 3,
                "navigation_count": 1,
                "candidates": [
                    {
                        "url": landing_url,
                        "status": 403,
                        "result": "success",
                        "http_access_status_review": provisional_review,
                    }
                ],
            }
        },
    )
    second_result = browser_types.BrowserFetchedHtml(
        source_url=full_url,
        final_url=full_url,
        html=accepted_html,
        response_status=200,
        response_headers={"content-type": "text/html"},
        title="Global Change Biology",
        summary="Wiley article body",
        browser_context_seed={},
        diagnostics={
            "browser_runtime_trace": {
                "candidate_count": 2,
                "navigation_count": 1,
                "candidates": [
                    {
                        "url": full_url,
                        "status": 200,
                        "result": "success",
                    }
                ],
            }
        },
    )
    html_fetch = mock.Mock(side_effect=[first_result, second_result])
    pdf_fetch = mock.Mock()
    monkeypatch.setattr(
        "paper_fetch.providers.browser_workflow.pdf_fallback.fetch_seeded_browser_pdf_payload",
        pdf_fetch,
    )
    deps = replace(
        default_browser_workflow_deps(),
        load_runtime_config=mock.Mock(return_value=runtime),
        ensure_runtime_ready=mock.Mock(),
        fetch_html_with_browser=html_fetch,
    )
    client = wiley_provider.WileyClient(transport=None, env={}, deps=deps)
    context = RuntimeContext(env={})
    try:
        raw_payload = client.fetch_raw_fulltext(
            doi,
            {"doi": doi, "landing_page_url": landing_url},
            context=context,
        )
    finally:
        context.close()

    assert raw_payload.content is not None
    assert raw_payload.content.route_kind == "html"
    assert raw_payload.content.source_url == full_url
    assert html_fetch.call_count == 2
    first_candidates = html_fetch.call_args_list[0].args[0]
    second_candidates = html_fetch.call_args_list[1].args[0]
    assert first_candidates[0] == landing_url
    assert second_candidates == first_candidates[1:]
    assert all(
        call.kwargs["options"].readiness_budget_seconds == 60.0
        for call in html_fetch.call_args_list
    )
    diagnostics = raw_payload.content.diagnostics
    candidates = diagnostics["browser_runtime_trace"]["candidates"]
    assert [candidate["status"] for candidate in candidates] == [403, 200]
    assert candidates[0]["result"] == "extraction_failure"
    rejected_review = candidates[0]["http_access_status_review"]
    assert rejected_review["fulltext_acceptance"] == "rejected"
    assert rejected_review["accepted"] is False
    assert candidates[1]["result"] == "success"
    attempts = diagnostics["html_attempts"]
    assert [attempt["result"] for attempt in attempts] == [
        "extraction_failure",
        "success",
    ]
    assert [attempt["attempt"] for attempt in attempts] == [1, 2]
    assert attempts[0]["candidate_continuation"] is True
    pdf_fetch.assert_not_called()


def test_wiley_preview_returns_source_sections_after_pdf_fails(monkeypatch, tmp_path):
    from bs4 import BeautifulSoup

    from paper_fetch.providers._pdf_common import PdfFetchFailure
    from tests.paths import REPO_ROOT

    doi = "10.1111/gcb.16414"
    url = f"https://onlinelibrary.wiley.com/doi/{doi}"
    html = (REPO_ROOT / "tests/fixtures/block/10.1111_gcb.16414/raw.html").read_text()
    source = BeautifulSoup(html, "lxml")
    assert source.select_one(".article-section__full") is None
    expected = source.select_one("#gcb16414-sec-0013 p").get_text(" ", strip=True)
    pdf = mock.Mock(side_effect=PdfFetchFailure("pdf_download_failed", "unavailable"))
    fetched = browser_types.BrowserFetchedHtml(
        source_url=url,
        final_url=url,
        html=html,
        response_status=200,
        response_headers={"content-type": "text/html"},
        title="",
        summary="",
        browser_context_seed={},
        diagnostics={},
    )
    runtime = browser_types.BrowserRuntimeConfig(
        provider="wiley",
        doi=doi,
        artifact_dir=tmp_path,
        headless=True,
        user_agent=None,
        profile_dir=None,
        user_data_dir=None,
    )
    monkeypatch.setattr(
        "paper_fetch.providers.browser_workflow.pdf_fallback.fetch_seeded_browser_pdf_payload",
        pdf,
    )
    deps = replace(
        default_browser_workflow_deps(),
        load_runtime_config=mock.Mock(return_value=runtime),
        ensure_runtime_ready=mock.Mock(),
        fetch_html_with_browser=mock.Mock(return_value=fetched),
    )
    client = wiley_provider.WileyClient(None, {}, deps=deps)
    context = RuntimeContext(env={})
    try:
        result = client.fetch_result(
            doi, {"doi": doi, "landing_page_url": url}, None, context=context
        )
    finally:
        context.close()
    pdf.assert_called_once()
    article = result.article
    assert article.quality.content_kind == "abstract_only"
    assert len(article.references) == len(
        source.select(".article-section__references li[data-bib-id]")
    )
    assert next(s for s in article.sections if s.kind == "abstract").language == "en"
    assert (
        next(s for s in article.sections if s.heading == "CONFLICT OF INTEREST").text
        == expected
    )
    assert "All data used in this study" in next(
        s.text for s in article.sections if s.kind == "data_availability"
    )
    assert expected in article.to_ai_markdown(
        asset_profile="all", include_refs="all", max_tokens="full_text"
    )


def test_wiley_paired_glossary_keeps_the_first_term_as_a_definition(tmp_path):
    from bs4 import BeautifulSoup

    from tests.golden_corpus import build_article_from_fixture as replay
    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import build_article_from_fixture

    fixture = golden_corpus_fixture_for_doi("10.1111/cas.16395")
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    glossary = source.select_one(".list-paired")
    rows = [
        (row.th.get_text(strip=True), row.td.get_text(strip=True))
        for row in glossary.select(":scope > table > tbody > tr")
    ]
    assert len(rows) == 21
    article = build_article_from_fixture(fixture)
    title = glossary.find_previous_sibling("h3")
    section = next(
        s for s in article.sections if s.heading == title.get_text(strip=True)
    )
    assert source.select_one(section.source_selector) is title
    expected = [f"- **{term}** {definition}" for term, definition in rows]
    assert section.text.splitlines() == expected
    assert not any(s.parent_id == section.section_id for s in article.sections)
    cards = [
        s
        for s in article.sections
        if s.kind == "front_matter" and s.text.startswith("**")
    ]
    assert len(cards) == 14 and all(not s.heading for s in cards)
    markdown = article.to_ai_markdown(max_tokens="full_text")
    assert markdown.count("\n".join(expected)) == 1

    caption = source.new_tag("caption")
    caption.string = "Terminology follows the study protocol."
    glossary.table.insert(0, caption)
    path = tmp_path / "original.html"
    path.write_text(str(source))
    binding = dict(fixture.baseline_input, path=str(path))
    variant = replay(
        replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
    )
    rendered = variant.to_ai_markdown(max_tokens="full_text")
    assert rendered.count(caption.string) == 1
    assert rendered.index(caption.string) < rendered.index("\n".join(expected))


def test_wiley_article_details_retain_the_funders_and_grants():
    from bs4 import BeautifulSoup

    from tests.golden_corpus import (
        build_article_from_fixture,
        golden_corpus_fixture_for_doi,
    )
    from tests.support.markdown_presentation import visible_markdown

    canonical = golden_corpus_fixture_for_doi("10.1111/gcb.16561")
    path = golden_criteria_asset(canonical.doi, "original.html")
    binding = dict(canonical.baseline_input, path=str(path))
    fixture = replace(canonical, sample=dict(canonical.sample, baseline_input=binding))
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    panel = source.select_one("#pane-pcw-details section.research-funding")
    entries = [
        li.get_text(" ", strip=True) for li in panel.ul.find_all("li", recursive=False)
    ]
    assert len(entries) > 1 and panel.select_one(".fundingNumber")
    article = build_article_from_fixture(fixture)
    heading = panel.h3.get_text(strip=True)
    (section,) = [s for s in article.sections if s.heading == heading]
    assert source.select_one(section.source_selector) is panel.h3
    assert section.kind == "back_matter"
    content = "".join(visible_markdown(section.text).split())
    assert content == "".join("".join(entries).split())
    markdown = article.to_ai_markdown(max_tokens="full_text")
    assert markdown.count(section.text) == 1
    assert panel.find_next_sibling("section").h3.get_text(strip=True) not in markdown

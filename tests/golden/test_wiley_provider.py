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
    assert "**FIGURE 1** Conceptual diagram of velocity" in markdown
    assert "DATA AVAILABILITY STATEMENT" in markdown
    assert len(extraction["references"]) >= 50
    assert "Open in figure viewer" not in markdown
    assert "PowerPoint" not in markdown


def test_markdown_review_loop_table_and_pdf_fallback_fixture() -> None:
    markdown, extraction = _extract_fixture_markdown("10.1111/cas.16395")

    assert "## 1 INTRODUCTION" in markdown
    assert "**TABLE 1.** AI-SaMD approved as a medical device" in markdown
    assert "| Research area" in markdown
    assert len(extraction["references"]) >= 80
    assert "Open in figure viewer" not in markdown
    assert "PowerPoint" not in markdown


def test_markdown_review_loop_formula_references_and_abstract_only_fixture() -> None:
    formula_markdown, formula_extraction = _extract_fixture_markdown(
        "10.1111/gcb.15322"
    )
    references_markdown, references_extraction = _extract_fixture_markdown(
        "10.1111/gcb.16998"
    )

    images = [
        row
        for row in formula_extraction["extracted_assets"]
        if row["kind"] == "formula"
    ]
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
    for li, record in zip(
        panel.ul.find_all("li", recursive=False), article.metadata.funding, strict=True
    ):
        text = li.get_text(" ", strip=True)
        assert record.source_text == text
        assert record.agency == text.partition(". Grant Number")[0]
        assert record.award_numbers == [
            grant.get_text(strip=True).rstrip(",")
            for grant in li.select("span.fundingNumber")
        ]
        assert record.recipient_ids == []
        assert source.select_one(record.source_selector) is li
    heading = panel.h3.get_text(strip=True)
    (section,) = [s for s in article.sections if s.heading == heading]
    assert source.select_one(section.source_selector) is panel.h3
    assert section.kind == "back_matter"
    content = "".join(visible_markdown(section.text).split())
    assert content == "".join("".join(entries).split())
    markdown = article.to_ai_markdown(max_tokens="full_text")
    assert markdown.count(section.text) == 1
    assert panel.find_next_sibling("section").h3.get_text(strip=True) not in markdown


def test_wiley_info_panel_keeps_date_roles_and_keyword_subscripts():
    from bs4 import BeautifulSoup

    from paper_fetch.models.codec import article_from_payload, model_to_payload
    from tests.asset_collection import collection_fixture
    from tests.golden_criteria import golden_criteria_sample_for_doi
    from tests.support.replay import replay_with_content
    from tests.support.verification.source_audit import audit_source

    for doi in ("10.1029/2004GB002273", "10.1111/gcb.16414"):
        row = golden_criteria_sample_for_doi(doi)["asset_collection"]
        fixture = collection_fixture(row)
        source = BeautifulSoup(fixture.raw_path.read_bytes().decode(), "lxml")
        panel = source.select_one("#pane-pcw-details > section.info-tab-wrapper")
        history = [
            node.get_text(" ", strip=True).split(": ", 1)
            for node in panel.select("section.publication-history li")
        ]
        terms = [
            node.decode_contents()
            for node in panel.select("section.keywords a.badge-type")
        ]
        copyright = panel.select_one("section.details p.copyright").get_text(strip=True)
        assert len(history) >= 5 and terms and copyright
        content, article = replay_with_content(fixture)
        article = article_from_payload(model_to_payload(article))
        assert [
            (d["kind"].replace("_", " "), d["value"])
            for d in article.metadata.publication_dates
            if d["source"] == "wiley.publication-history"
        ] == [(k.casefold(), v) for k, v in history]
        assert article.metadata.keywords == terms
        markdown = article.to_ai_markdown(max_tokens="full_text")
        assert markdown.count(copyright) == 1
        assert "Check for updates" not in markdown
        assert not audit_source(content, article)["checks"]["issues"]
        if grants := panel.select("section.research-funding > ul > li"):
            assert [f.source_text for f in article.metadata.funding] == [
                row.get_text(" ", strip=True) for row in grants
            ]
            fund = next(f for f in article.metadata.funding if f.award_numbers)
            number = fund.award_numbers.pop()
            assert any(
                item["code"] == "attribution_mismatch"
                for item in audit_source(content, article)["checks"]["issues"]
            )
            fund.award_numbers.append(number)
        if "CO<sub>2</sub>" in terms:
            original = list(article.metadata.keywords)
            for changed in (["climate", "CO2", "variability"], [*original, "CO2"]):
                article.metadata.keywords = changed
                assert any(
                    i["target"] == "metadata.keywords" and i["gate"] == "G2"
                    for i in audit_source(content, article)["checks"]["issues"]
                )
            article.metadata.keywords = original
        details = next(s for s in article.sections if s.heading == "Details")
        assert (details.source_heading_level, details.level, details.parent_id) == (
            3,
            2,
            None,
        )
        assert "\n## Details\n" in markdown
        details.level = 3
        assert any(
            i["code"] == "section_owner_mismatch" and i["gate"] == "G4"
            for i in audit_source(content, article)["checks"]["issues"]
        )
        details.level = 2
        article.metadata.publication_dates[-1]["kind"] = "issued"
        assert any(
            i["target"] == "metadata.publication_dates"
            for i in audit_source(content, article)["checks"]["issues"]
        )


def test_wiley_supporting_row_carries_its_description_to_the_attachment(tmp_path):
    import json
    from urllib.parse import urljoin

    from bs4 import BeautifulSoup

    from paper_fetch.providers.supplementary import _html_assets, _material_inputs
    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import freeze_reading_artifacts, replay_with_content

    for doi, count in (("10.1111/gcb.15322", 1), ("10.1111/gcb.16758", 7)):
        fixture = golden_corpus_fixture_for_doi(doi)
        html = fixture.raw_path.read_bytes().decode()
        source = BeautifulSoup(html, "lxml")
        (row,) = source.select(".support-info__table tbody tr")
        name, description = row.find_all("td", recursive=False)
        filename = name.a.get_text(strip=True)
        url = urljoin(fixture.source_url, name.a["href"])
        labels = [
            f"**{b.get_text(strip=True)}**" for b in description.select("p > b")
        ] or [description.get_text(strip=True)]
        assert len(labels) == count

        content, article = replay_with_content(fixture, asset_profile="none")
        (attached,) = [
            a for a in content.extracted_assets if a["kind"] == "supplementary"
        ]
        (standalone,), failures = _html_assets(
            _material_inputs(html, fixture.source_url), "wiley"
        )
        assert not failures
        for asset in (attached, standalone):
            assert asset["filename_hint"] == filename
            assert asset["url"] == url
            assert asset["caption"] == "\n".join(labels)

        files, checks = freeze_reading_artifacts(
            article,
            tmp_path / fixture.sample_id,
            "all",
            root=tmp_path,
            operation="index",
        )
        assert not checks.issues and not checks.publication.issues
        objects = json.loads(files["objects.json"])["objects"]
        (attachment,) = [obj for obj in objects if obj["kind"] == "attachment"]
        assert attachment["caption_bound"] and attachment["caption"] == "\n".join(
            labels
        )
        (link,) = [o for o in attachment["occurrences"] if o["role"] == "attachment"]
        sections = json.loads(files["sections.json"])["sections"]
        (section,) = [s for s in sections if s["kind"] == "supplementary"]
        assert attachment["section_id"] == link["section_id"] == section["section_id"]
        body = files["body.md"]
        assert (
            body[link["start_byte"] : link["end_byte"]]
            == f"[{filename}]({url})".encode()
        )
        rest = body[link["end_byte"] : section["end_byte"]].decode()
        assert rest.count("\n\n".join(labels)) == 1


def test_wiley_reference_fields_follow_printed_titles_labels_and_years(tmp_path):
    import json

    from bs4 import BeautifulSoup

    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import (
        build_article_from_fixture,
        freeze_reading_artifacts,
    )

    for doi in ("10.1111/gcb.16011", "10.1111/cas.16395", "10.1029/2004GB002273"):
        fixture = golden_corpus_fixture_for_doi(doi)
        source = BeautifulSoup(fixture.raw_path.read_bytes().decode(), "lxml")
        entries = source.select(".article-section__references li[data-bib-id]")
        article = build_article_from_fixture(fixture, asset_profile="none")
        restored = article_from_payload(json.loads(article.to_json()))
        files, checks = freeze_reading_artifacts(
            restored,
            tmp_path / fixture.sample_id,
            "all",
            root=tmp_path,
            operation="index",
        )
        assert not checks.issues and not checks.publication.issues
        body = files["body.md"]
        cursor = body.index(b"## References")
        for node, ref in zip(entries, restored.references, strict=True):
            assert ref.year == node.select_one(".pubYear").get_text(strip=True)
            label = node.select_one(".bullet")
            assert ref.label == (label.get_text(strip=True) if label else None)
            titles = node.find_all(
                class_=["articleTitle", "chapterTitle", "bookTitle", "otherTitle"],
                recursive=False,
            )
            if len(titles) == 1 or "chapterTitle" in titles[0]["class"]:
                assert ref.title == titles[0].get_text(strip=False).strip()
            else:
                # AGU has several unqualified titles in a single reference.
                assert ref.title is None
            for sub in node.select(".articleTitle sub"):
                assert f"<sub>{sub.get_text()}</sub>" in ref.raw
            assert ref.year in ref.raw
            raw = ref.raw.encode()
            cursor = body.index(raw, cursor) + len(raw)


def test_wiley_author_manuscript_link_preserved_without_the_chorus_badge(tmp_path):
    import json
    from urllib.parse import urljoin

    from bs4 import BeautifulSoup

    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import freeze_reading_artifacts, replay_with_content
    from tests.support.verification.source_audit import audit_source

    canonical = golden_corpus_fixture_for_doi("10.1111/gcb.16011")
    path = golden_criteria_asset(canonical.doi, "original.html")
    binding = dict(canonical.baseline_input, path=str(path))
    fixture = replace(canonical, sample=dict(canonical.sample, baseline_input=binding))
    source = BeautifulSoup(path.read_bytes().decode(), "lxml")
    panel = source.select_one("#pane-pcw-details section.details")
    control = panel.select_one("ul.cross-mark li .manuscript")
    badge, link = control.find_all(recursive=False)
    assert "chorus-badge-" in badge["src"] and not badge.get("alt")
    assert link["href"] == f"/doi/am-pdf/{fixture.doi}"

    content, article = replay_with_content(fixture, asset_profile="none")
    files, checks = freeze_reading_artifacts(
        article, tmp_path / fixture.sample_id, "all", root=tmp_path, operation="index"
    )
    body = files["body.md"].decode()
    label = link.get_text(strip=True)
    url = urljoin(fixture.source_url, link["href"])
    assert body.count(f"[{label}]({url})") == 1
    assert badge["src"] not in body
    figures = source.select(".article-section__full figure")
    objects = json.loads(files["objects.json"])["objects"]
    assert [obj["source_anchor"] for obj in objects if obj["kind"] == "figure"] == [
        f"#{fig['id']}" for fig in figures
    ]
    assert badge["src"] not in files["objects.json"].decode()
    assert not audit_source(content, article)["checks"]["issues"]
    assert not checks.issues and not checks.publication.issues

    # Removing the logo must not exempt its neighbouring text or target.
    details = next(
        s for s in article.sections if s.heading == panel.h3.get_text(strip=True)
    )
    copyright, links = details.segments
    ((paragraph,),) = links.items
    (anchor,) = paragraph.content
    for damaged, gate in (
        (anchor.children, "G4"),
        ((replace(anchor, children=()),), "G2"),
    ):
        line = replace(paragraph, content=damaged)
        details.segments = (copyright, replace(links, items=((line,),)))
        issues = audit_source(content, article)["checks"]["issues"]
        assert any(
            issue["gate"] == gate and ":list_item" in issue["source"]
            for issue in issues
        )

    # Constructed variant of this capture, changing only the badge's own alt.
    annotated = tmp_path / "annotated.html"
    marker = f'src="{badge["src"]}"'.encode()
    raw = path.read_bytes()
    assert raw.count(marker) == 1
    annotated.write_bytes(raw.replace(marker, marker + b' alt="Manuscript diagram"'))
    binding = dict(canonical.baseline_input, path=str(annotated))
    variant = replace(canonical, sample=dict(canonical.sample, baseline_input=binding))
    content, article = replay_with_content(variant, asset_profile="none")
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "annotated", "all", root=tmp_path, operation="index"
    )
    objects = json.loads(files["objects.json"])["objects"]
    (image,) = [obj for obj in objects if obj["source_alt"] == "Manuscript diagram"]
    (occurrence,) = image["occurrences"]
    media = files["body.md"][occurrence["start_byte"] : occurrence["end_byte"]]
    assert media.decode() == f"![Figure]({urljoin(fixture.source_url, badge['src'])})"
    assert files["body.md"].count(media) == 1
    assert files["body.md"].count(f"[{label}]({url})".encode()) == 1
    assert not audit_source(content, article)["checks"]["issues"]
    assert not checks.issues and not checks.publication.issues

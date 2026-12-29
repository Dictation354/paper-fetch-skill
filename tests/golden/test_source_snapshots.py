"""Replay captured publisher responses under the offline guard."""

from uuid import uuid4

import pytest

from paper_fetch.acquisition import AcquisitionProvenance
from paper_fetch.arxiv_id import arxiv_id_from_doi
from paper_fetch.cli.reextract import _extract, offline_context
from paper_fetch.delivery.contracts import FetchExecutionOptions
from paper_fetch.delivery.source_snapshot import (
    read_source_snapshot,
    save_source_snapshot,
)
from paper_fetch.manifest import build_manifest_record
from paper_fetch.models.codec import article_from_payload
from paper_fetch.providers.base import ProviderContent
from paper_fetch.source_snapshot import SourceInputs, SourceSnapshotBundle
from tests.golden_corpus import _base_metadata, golden_corpus_fixture_for_doi
from tests.support.fetch_fixtures import sample_envelope


# Transcribed from the initial section of each original response. The old
# Markdown, extraction diagnostics and merged metadata are deliberate decoys.
@pytest.mark.parametrize(
    ("doi", "phrase"),
    [
        (
            "10.1371/journal.pbio.0040298",
            "A critical step in bacterial infection is the attachment",
        ),
        (
            "10.3389/fmars.2023.1101972",
            "The important role of macrofauna species as benthic ecosystem engineers",
        ),
        (
            "10.5194/acp-24-1-2024",
            "Atmospheric waters, including fog/cloud drops and liquid water",
        ),
        (
            "10.1016/j.agrformet.2024.109975",
            "as organics through photosynthesis, and this carbon flux",
        ),
        (
            "10.48550/arxiv.0811.2625v2",
            "The fundamental combinatorial problem of graph coloring",
        ),
        (
            "10.1029/2004GB002273",
            "growth rate shows remarkable correlation with the El Niño",
        ),
        ("10.1088/1681-7575/ae1dfc", "were performed in air using the LNE"),
        (
            "10.1126/sciadv.aax6869",
            "climate warming will invoke changes in the global hydrological cycle",
        ),
        (
            "10.1080/01431161.2025.2516689",
            "time-series data from Earth observation satellites play an irreplaceable role",
        ),
    ],
)
def test_original_xml_and_prepared_dom_reach_current_model(doi, phrase, tmp_path):
    source = golden_corpus_fixture_for_doi(doi)
    metadata = _base_metadata(source)
    xml = "xml" in source.content_type
    route = (
        "xml_api" if source.provider == "elsevier" else "xml" if xml else "browser_html"
    )
    parameters = {
        "plos": dict(journal_path="plosbiology", discovery_reason="versioned_mapping"),
        "frontiers": dict(
            landing_url=source.landing_url, discovery_reason="landing_metadata"
        ),
        "copernicus": dict(landing_url=source.landing_url),
        "arxiv": dict(arxiv_id=arxiv_id_from_doi(doi)),
    }.get(source.provider, {})
    raw = source.raw_path.read_bytes()
    bundle = SourceSnapshotBundle.capture(
        source.provider,
        doi,
        metadata,
        ProviderContent(
            route_kind=source.route_kind,
            route_name=route,
            source_url=source.source_url,
            content_type=source.content_type,
            body=raw,
            source_inputs=SourceInputs(parameters=parameters),
            markdown_text="STALE",
            merged_metadata={"title": "STALE"},
            diagnostics={"extraction": {"paragraph": "STALE"}},
        ),
    )
    assert bundle.primary
    if xml:
        assert bundle.primary == raw
    envelope = sample_envelope(modes={"article", "markdown"}, doi=doi)
    envelope.acquisition = AcquisitionProvenance(
        provider=source.provider,
        route=route,
        representation="xml" if xml else "html",
        transport="api" if xml else "browser",
    )
    run_id = uuid4()
    folder = tmp_path / ".paper-fetch-results" / str(run_id) / "1"
    artifacts = save_source_snapshot(folder, tmp_path, bundle, envelope)
    record = build_manifest_record(
        run_id=run_id,
        archive_root=tmp_path,
        output_artifacts=artifacts,
        tool_version="test",
        index=1,
        attempt=1,
        query=doi,
        request_parameters={},
        asset_profile="none",
        envelope=envelope,
    )
    bundle, _ = read_source_snapshot(tmp_path, record)
    options = FetchExecutionOptions(save_source_snapshot=True)
    with offline_context(tmp_path, options) as context:
        output = _extract(tmp_path, record, bundle, context, options)
    assert output.quality.has_fulltext
    assert phrase in output.markdown and "STALE" not in output.markdown
    article = article_from_payload(output.article.to_dict())
    assert article.metadata.title and article.metadata.title != "STALE"
    assert any(phrase in section.text for section in article.sections)
    assert len({s.section_id for s in article.sections}) == len(article.sections)
    assert all(s.section_id for s in article.sections)
    assert article.references


@pytest.mark.parametrize(
    ("provider", "doi", "dom", "document"),
    [
        (
            "cambridge",
            "10.1017/jfm.2024.1175",
            "acquisition/browser.dom.html",
            "original.html",
        ),
        (
            "wiley",
            "10.1111/gcb.16758",
            "acquisition/problem-fixes-2026-09-18-p02/002-rendered-dom.html",
            "acquisition/problem-fixes-2026-09-18-p02/native-mathml-dom.html",
        ),
    ],
)
def test_browser_replay_restores_the_matching_navigations_formulas(
    provider, doi, dom, document, tmp_path
):
    from types import SimpleNamespace

    from bs4 import BeautifulSoup

    from paper_fetch.providers._registry import browser_page_policy
    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.source_snapshot import browser_inputs
    from tests.golden_criteria import (
        golden_criteria_asset,
        golden_criteria_sample_for_doi,
    )

    url = golden_criteria_sample_for_doi(doi)["source_url"]
    raw = golden_criteria_asset(doi, document).read_bytes()
    prepared = golden_criteria_asset(doi, dom).read_text()
    page = SimpleNamespace(main_frame=object())
    request = SimpleNamespace(
        frame=page.main_frame,
        resource_type="document",
        is_navigation_request=lambda: True,
    )
    inputs = SourceInputs()
    token = browser_inputs.set(inputs)
    try:
        restored = browser_page_policy(provider).restore_document(
            prepared,
            page=page,
            response=SimpleNamespace(url=url, request=request, body=lambda: raw),
            doi=doi,
            source_url=url,
            deadline=float("inf"),
        )
    finally:
        browser_inputs.reset(token)
    assert inputs.primary == prepared.encode()
    assert inputs.resources["main-document.html"] == raw
    bundle = SourceSnapshotBundle.capture(
        provider,
        doi,
        {"doi": doi},
        ProviderContent(
            route_kind="html",
            route_name="browser_html",
            source_url=url,
            content_type="text/html",
            body=restored.encode(),
            source_inputs=inputs,
        ),
    )
    assert bundle.info["replay_capabilities"] == {"body": True, "level": 2}
    with offline_context(tmp_path, FetchExecutionOptions()) as context:
        result = extract_source_payload(
            context.get_clients()[provider], bundle, context
        )
    original = BeautifulSoup(raw.decode(), "lxml")
    replay = BeautifulSoup(result.content.body.decode(), "lxml")
    markdown = result.content.markdown_text
    assert markdown and "[Formula unavailable]" not in markdown
    if provider == "cambridge":
        equations = original.select(".NLM div.disp-formula")
        assert (
            len(equations)
            == len(replay.select(".NLM div.disp-formula .tex-math"))
            == 83
        )
        assert markdown.count(r"\tag{") == len(equations)
    else:
        expected = [
            (m["location"], m.get_text(strip=True)) for m in original.find_all("math")
        ]
        assert len(expected) == 26
        assert [
            (m.get("location"), m.get_text(strip=True)) for m in replay.find_all("math")
        ] == expected
        assert "gcb16758-math-" not in markdown

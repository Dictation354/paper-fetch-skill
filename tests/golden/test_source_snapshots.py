"""Replay captured publisher responses under the offline guard."""

from unittest.mock import patch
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
        if source.provider in {"tandf", "iop"}:
            # Replaying in one process still requires each capture's own table
            # responses and formula checks. Assembly must reuse its parsed body.
            client = context.get_clients().get(source.provider)
            with patch.object(
                client, "extract_markdown", wraps=client.extract_markdown
            ) as extract:
                first = _extract(tmp_path, record, bundle, context, options)
                output = _extract(tmp_path, record, bundle, context, options)
            assert extract.call_count == 2
            assert first.article.object_registry is not output.article.object_registry
            assert first.markdown == output.markdown
            for result in (first, output):
                issues = result.article.source_evidence["checks"]["issues"]
                assert not issues
        else:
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
    import json
    from types import SimpleNamespace

    from bs4 import BeautifulSoup
    from lxml import html

    from paper_fetch.providers._registry import browser_page_policy
    from paper_fetch.providers._replay import extract_source_payload
    from tests.golden_criteria import (
        golden_criteria_asset,
        golden_criteria_sample_for_doi,
    )
    from tests.support.replay import freeze_reading_artifacts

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
    inputs.record_html(prepared, url)
    browser_page_policy(provider).capture_document(
        prepared,
        inputs=inputs,
        page=page,
        response=SimpleNamespace(url=url, request=request, body=lambda: raw),
        doi=doi,
        source_url=url,
        deadline=float("inf"),
    )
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
            body=prepared.encode(),
            source_inputs=inputs,
        ),
    )
    assert bundle.info["replay_capabilities"] == {"body": True, "level": 2}
    with offline_context(tmp_path, FetchExecutionOptions()) as context:
        client = context.get_clients()[provider]
        result = extract_source_payload(client, bundle, context)
        article = client.to_article_model(bundle.metadata, result, context=context)

    from tests.support.verification.source_audit import audit_source

    audit = audit_source(result.content, article)
    assert not audit["checks"]["issues"] and not audit["checks"]["missing"]
    assert {
        t["resource_id"]
        for t in audit["templates"]
        if t["checked"] and not t["missing"]
    } == {"primary", "subresources/main-document.html"}
    original = BeautifulSoup(raw.decode(), "lxml")
    # Capture strips private attributes. Offline extraction must leave both
    # verified source files unchanged, including the original formula slots.
    if provider == "wiley":
        assert bundle.info["security_redactions"]
    assert result.content.body == bundle.primary
    assert (
        result.content.source_inputs.resources["main-document.html"]
        == bundle.resources["main-document.html"]
    )
    primary = result.content.source_inputs.sources.roots["primary"]
    original_dom = BeautifulSoup(prepared, "lxml")
    selector = ".NLM div.disp-formula .tex-math, mjx-container math, .fallback__mathEquation[data-altimg]"
    assert [str(n) for n in primary.select(selector)] == [
        str(n) for n in original_dom.select(selector)
    ]
    markdown = result.content.markdown_text
    assert markdown and "[Formula unavailable]" not in markdown
    files, checked = freeze_reading_artifacts(
        article, tmp_path / "run", "none", root=tmp_path
    )
    assert not checked.issues
    archived = [
        o
        for o in json.loads(files["objects.json"])["objects"]
        if o["kind"] == "formula"
    ]
    witnesses = [
        next(r for r in o["representations"] if r["role"] == "structured_markdown")[
            "source_locator"
        ]
        for o in archived
    ]
    assert (
        len(witnesses)
        == len({w["node_path"] for w in witnesses})
        == (26 if provider == "wiley" else 557)
    )

    source_doc = html.document_fromstring(
        bundle.resources["main-document.html"].decode()
    )
    for obj, witness in zip(archived, witnesses, strict=True):
        assert witness["resource_id"] == "subresources/main-document.html"
        assert [o["source"] for o in obj["origins"] if o["role"] == "expression"] == [
            witness
        ]
    if provider == "cambridge":
        for witness in witnesses:
            (expression,) = source_doc.xpath(witness["node_path"])
            assert "tex-math" in expression.get("class", "").split()
        from paper_fetch.models.segments import MathInline, walk_content

        equations = original.select(".NLM div.disp-formula")
        restored = article_from_payload(article.to_dict())
        displays = [
            item
            for section in restored.sections
            for item in walk_content(section.segments)
            if isinstance(item, MathInline) and item.display
        ]
        assert len(equations) == len(displays) == 83
        for equation, display in zip(equations, displays, strict=True):
            assert equation.select_one(".tex-math").get_text(strip=True)
            label = equation.select_one(".label").get_text(strip=True)
            assert display.latex.endswith(r"\tag{" + label[1:-1] + "}")
        assert markdown.count(r"\tag{") == len(equations)
    else:
        expected = [
            (m["location"], m.get_text(strip=True)) for m in original.find_all("math")
        ]
        assert len(expected) == 26
        from dataclasses import replace

        formulas = [
            o for o in article.object_registry.objects.values() if o.kind == "formula"
        ]
        assert len(formulas) == len(expected)
        for witness, (native, _) in zip(witnesses, expected, strict=True):
            (expression,) = source_doc.xpath(witness["node_path"])
            assert expression.tag == "math" and expression.get("location") == native
        left, right = (o.representation("structured_markdown") for o in formulas[:2])
        left.source_locator, right.source_locator = (
            right.source_locator,
            left.source_locator,
        )
        errors = audit_source(result.content, article)["checks"]["issues"]
        assert {
            e["target"]
            for e in errors
            if e["gate"] == "G4" and e["code"] == "object_binding_unresolved"
        } == {o.object_id for o in formulas[:2]}
        left.source_locator, right.source_locator = (
            right.source_locator,
            left.source_locator,
        )
        formula = formulas[0]
        image = next(r for r in formula.representations if r.role == "image")
        formula.representations.remove(image)
        assert any(
            i["gate"] == "G3" and i["code"] == "representation_missing"
            for i in audit_source(result.content, article)["checks"]["issues"]
        )
        formula.representations.append(image)
        section, block = next(
            (s, b)
            for s in article.sections
            for b in s.segments
            if b.source.role == "formula"
        )
        section.segments = tuple(
            replace(b, content=(replace(b.content[0], latex="y"),)) if b is block else b
            for b in section.segments
        )
        assert any(
            i["gate"] == "G2" and i["code"] == "inline_semantics_lost"
            for i in audit_source(result.content, article)["checks"]["issues"]
        )
        witness = result.content.source_inputs.sources.roots[
            "subresources/main-document.html"
        ]
        assert [
            (m.get("location"), m.get_text(strip=True))
            for m in witness.find_all("math")
        ] == expected
        assert [
            next(r for r in o.representations if r.role == "image")
            .source_locator["url"]
            .split("/")[-1]
            for o in formulas
        ] == [location.split("/")[-1] for location, _ in expected]
        assert "gcb16758-math-" not in markdown

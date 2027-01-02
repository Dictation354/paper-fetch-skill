"""Verify Xplore browser HTML against the original DOM and its separate JSON responses."""

import json
from collections import Counter
from contextlib import nullcontext
from types import SimpleNamespace
from urllib.parse import urljoin

import pytest
from bs4 import BeautifulSoup

from paper_fetch.models.codec import article_from_payload
from paper_fetch.models.segments import MathInline, walk_content
from paper_fetch.providers import _ieee_browser_html, _ieee_metadata
from paper_fetch.providers._replay import extract_source_payload
from paper_fetch.providers.base import ProviderFailure
from paper_fetch.providers.ieee import IeeeClient
from paper_fetch.runtime import RuntimeContext
from paper_fetch.source_snapshot import SourceInputs, SourceSnapshotBundle
from tests.support._paper_fetch_support import RecordingTransport, http_response
from tests.support.acquired_publisher_inputs import _record
from tests.support.ieee_provider_routes import (
    _FakeIeeeBrowserContext,
    _FakeIeeeBrowserPage,
    _FakeIeeeBrowserResponse,
)
from tests.support.replay import freeze_reading_artifacts
from tests.support.verification.source_audit import audit_source


def test_access_browser_header_and_inline_media_survive_replay(monkeypatch, tmp_path):
    """The archived ACCESS DOM, landing and reference pages are separate captures."""
    doi = "10.1109/ACCESS.2024.3352924"
    captured, dom = _record(
        doi, "acquisition/regression-2026-09-16/ddfa8385193e34-dom.bin"
    )
    assert captured["capture_kind"] == "browser_rendered_dom"
    landing, raw = _record(
        doi, "acquisition/source-completion-2026-09-18/002-browser_rendered_dom.html"
    )
    url = landing["requested_url"]
    assert captured["final_url"].rstrip("/") == url.rstrip("/")
    metadata = {"doi": doi, "landing_page_url": url}
    # The stub uses the separately captured landing DOM as the HTTP response.
    responses = {("GET", url): http_response(url, raw, "text/html")}
    for page_number in range(3):
        record, data = _record(
            doi, f"acquisition/browser-references-{page_number}.json"
        )
        responses["GET", record["requested_url"]] = {"body": data}
    rest, body = _record(
        doi, "acquisition/source-completion-2026-09-18/006-http_response_entity.bin"
    )
    notice = _FakeIeeeBrowserResponse(rest["requested_url"], body)
    page = _FakeIeeeBrowserPage(url, html_text=dom.decode(), initial_responses=[notice])
    browser = _FakeIeeeBrowserContext(page)
    monkeypatch.setattr(
        _ieee_browser_html,
        "browser_context",
        lambda *a, **k: nullcontext(SimpleNamespace(context=browser)),
    )
    transport = RecordingTransport(responses)
    client = IeeeClient(transport, {})
    with RuntimeContext(env={}, transport=transport, asset_profile="none") as context:
        attempt = client._fetch_landing_attempt(doi, metadata, context=context)
        browser_payload = client._fetch_browser_html_payload(
            attempt, direct_html_failure=None, context=context
        )
        assert (
            browser_payload.content.source_inputs.primary == dom
            and notice.body_calls == 0
        )
        snapshot = SourceSnapshotBundle.capture(
            "ieee", doi, metadata, browser_payload.content
        )
        replay = extract_source_payload(client, snapshot, context)
        assert [c["url"] for c in transport.calls] == [u for _, u in responses]
    source = BeautifulSoup(dom.decode(), "lxml")
    (license_link,) = source.select("xpl-document-header .ccby-indicator a")
    assert license_link["href"] == "https://creativecommons.org/licenses/by/4.0/"
    figures = source.select("#article .figure-full")
    formulas = [
        n.get_text(strip=True)
        for n in source.select('#article tex-math script[type="math/tex"]')
    ]
    assert len(formulas) == 4 and len(figures) == 23
    for name, payload in (("browser", browser_payload), ("offline", replay)):
        assert payload.content.route_name == "browser_html"
        model = article_from_payload(
            client.to_article_model(metadata, payload).to_dict()
        )
        assert model.metadata.license_urls == [license_link["href"]]
        assert len(model.references) == 60
        assert [
            m.latex
            for s in model.sections
            for m in walk_content(s.segments)
            if isinstance(m, MathInline)
        ] == formulas
        assert not audit_source(payload.content, model)["checks"]["issues"]
        files, checks = freeze_reading_artifacts(
            model, tmp_path / name, "none", root=tmp_path
        )
        assert not checks.publication.issues
        assert not checks.issues
        markdown = files["body.md"]
        for tex, count in Counter(formulas).items():
            assert markdown.count(tex.encode()) == count
        objects = json.loads(files["objects.json"])["objects"]
        for node, obj in zip(figures, objects, strict=True):
            label = node.select_one(".figcaption .title").get_text(strip=True)
            link = node.select_one(".img-wrap > a")
            assert obj["source_anchor"] == "#" + node["id"]
            assert obj["source_alt"] == link.img["alt"]
            assert obj["label"] == label
            (use,) = [u for u in obj["occurrences"] if u["role"] == "inline_media"]
            assert use["section_id"] == obj["section_id"]
            alt = label.title().rstrip(".")
            expected = f"![{alt}]({urljoin(url, link['href'])})".encode()
            assert markdown[use["start_byte"] : use["end_byte"]] == expected


def test_browser_dom_owns_equations_despite_rest_notification(monkeypatch, tmp_path):
    doi = "10.1109/TBME.2024.3434477"
    capture = "acquisition/known-gaps-2026-09-16/"
    recorded, dom = _record(doi, capture + "000-browser_rendered_dom.html")
    request, raw = _record(doi, capture + "001-http_response_entity.bin")
    url = request["requested_url"]
    assert recorded["requested_url"] == url
    assert url.endswith("/document/10612240/")
    landing = _ieee_metadata._parse_landing_metadata(raw.decode())
    metadata = _ieee_metadata._merge_ieee_metadata({"doi": doi}, landing, url)
    flow = "acquisition/ieee-flow-2026-09-15/"
    # Original response pages overlap on reference 30, with all fields identical.
    responses = {}
    for n in (1, 2):
        info, data = _record(doi, f"{flow}references-{n}.json")
        responses["GET", info["requested_url"]] = {"body": data}
    transport = RecordingTransport(responses)
    pages = []
    metadata["references"] = _ieee_metadata.fetch_ieee_reference_metadata(
        transport,
        "10612240",
        headers={},
        decode_body=bytes.decode,
        expected_count=landing["referenceCount"],
        pages=pages,
    )
    assert pages[0]["references"][-1] == pages[1]["references"][0]
    inputs = SourceInputs()
    inputs.add_json("references.json", pages)
    attempt = _ieee_metadata.IeeeLandingAttempt(
        doi, url, url, raw.decode(), metadata, "10612240", landing, source_inputs=inputs
    )
    # Inject an observed REST response, without granting Playwright body access.
    rest, body = _record(doi, flow + "rest-body.html")
    notice = _FakeIeeeBrowserResponse(rest["requested_url"], body)
    page = _FakeIeeeBrowserPage(url, html_text=dom.decode(), initial_responses=[notice])
    browser = _FakeIeeeBrowserContext(page)
    monkeypatch.setattr(
        _ieee_browser_html,
        "browser_context",
        lambda *a, **k: nullcontext(SimpleNamespace(context=browser)),
    )
    client = IeeeClient(transport, {})
    with RuntimeContext(env={}, transport=transport, asset_profile="none") as context:
        result = client._fetch_browser_html_payload(
            attempt,
            direct_html_failure=ProviderFailure("no_access", "HTTP unavailable."),
            context=context,
        )
        content = result.content
        assert content.route_name == "browser_html"
        assert content.diagnostics["browser_html"]["payload_source"] == "dom_article"
        assert notice.body_calls == 0
        assert content.source_inputs.primary == dom
        article = client.to_article_model(
            metadata, result, downloaded_assets=[], context=context
        )
    model = article_from_payload(article.to_dict())
    root = BeautifulSoup(dom, "lxml")
    title = root.select_one("h1.document-title").get_text(strip=True)
    assert title == model.metadata.title
    formulas = [
        e.get_text(strip=True)
        for e in root.select(
            '#article disp-formula > tex-math > script[type^="math/tex"]'
        )
    ]
    assert len(formulas) == 2
    assert [
        n.latex
        for s in model.sections
        for n in walk_content(s.segments)
        if isinstance(n, MathInline)
    ] == formulas
    assert len(model.references) == int(landing["referenceCount"]) == 51
    evidence = audit_source(content, model)
    assert not evidence["checks"]["issues"]
    assert any(
        item["route"] == "browser_html"
        and item["template"] == "xplore"
        and item["checked"]
        and not item["missing"]
        for item in evidence["templates"]
    )
    files, check = freeze_reading_artifacts(
        model, tmp_path / "article", "none", root=tmp_path
    )
    assert not check.issues
    markdown = files["body.md"].decode()
    assert all(markdown.count(tex) == 1 for tex in formulas)
    assert title in markdown and "Add to Citation Alerts" not in markdown

    from paper_fetch import service
    from paper_fetch.targeted_assets import context_from_query

    # The directed query has to use this same ready DOM when REST is unavailable.
    def unavailable(*args, **kwargs):
        raise ProviderFailure("no_result", "HTTP 403")

    resolved = SimpleNamespace(doi=doi, provider_hint="ieee", landing_url=url, title="")
    monkeypatch.setattr(service, "resolve_paper", lambda *a, **kw: resolved)
    monkeypatch.setattr(client, "_fetch_landing_attempt", lambda *a, **kw: attempt)
    monkeypatch.setattr(client, "_fetch_dynamic_html_payload", unavailable)
    with RuntimeContext(
        env={}, transport=transport, clients={"ieee": client}
    ) as context:
        state = context_from_query(doi, context)
    assert state.discovery_complete and state.route_kind == "html"
    assert [a["source_anchor"] for a in state.assets] == [
        "#" + f["id"] for f in root.select("#article .figure-full")
    ]
    assert [a["object_id"] for a in state.assets] == [
        obj.object_id
        for obj in model.object_registry.objects.values()
        if obj.kind in ("figure", "table")
    ]
    assert notice.body_calls == 0

    # The original responses and text stay intact. Only the assembled model changes.
    model.metadata.title = ""
    model.quality.semantic_losses.formula_diagnostics.clear()
    model.references.pop()
    faults = audit_source(content, model)["checks"]["issues"]
    assert {
        "metadata_mismatch",
        "formula_diagnostic_missing",
        "reference_target_mismatch",
    } <= {issue["code"] for issue in faults}


@pytest.fixture(autouse=True)
def service_side_ieee_replay(monkeypatch):
    # Replay the archived DOM inside the service-side provider policy boundary.
    from paper_fetch.providers.browser_runtime import service_client

    monkeypatch.setattr(service_client, "is_remote", lambda config, runtime: False)

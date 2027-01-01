"""Directed asset queries must read the publisher's actual document endpoint."""

from types import SimpleNamespace
from unittest.mock import Mock
from xml.etree import ElementTree as ET

import pytest
from bs4 import BeautifulSoup

from paper_fetch import service
from paper_fetch.providers import _ieee_metadata
from paper_fetch.providers.browser_runtime import api
from paper_fetch.runtime import RuntimeContext
from paper_fetch.source_snapshot import SourceInputs
from paper_fetch.targeted_assets import context_from_query
from tests.golden_corpus import _ieee_fixture_metadata, golden_corpus_fixture_for_doi
from tests.golden_criteria import golden_criteria_asset
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
from tests.support.arxiv_browser_replay import replay_client
from tests.support.replay import build_article_from_fixture


@pytest.mark.parametrize(
    ("doi", "count"),
    [
        ("10.48550/arxiv.2605.06663v1", 38),
        ("10.1109/ACCESS.2024.3352924", 23),
        ("10.1371/journal.pcbi.1003118", 11),
        ("10.5194/acp-24-1-2024", 8),
        ("10.3389/fmars.2023.1101972", 7),
    ],
)
def test_targeted_query_follows_original_document_order(doi, count, monkeypatch):
    fixture = golden_corpus_fixture_for_doi(doi)
    provider = fixture.provider
    source = fixture.raw_path.read_bytes()
    endpoint = fixture.source_url
    if provider == "plos":
        endpoint = f"https://journals.plos.org/ploscompbiol/article/file?id={doi}&type=manuscript"
    if provider in {"arxiv", "ieee"}:
        if provider == "ieee":
            root = BeautifulSoup(source, "xml")
            selector = ".figure-full"
        else:
            root = BeautifulSoup(source, "lxml")
            selector = "article figure.ltx_figure, article figure.ltx_table, article .ltx_inline-block > svg.ltx_picture"
        expected = [t["id"] for t in root.select(selector)]
        mime = "text/html"
    else:
        expected = [
            e.attrib["id"]
            for e in ET.fromstring(source).iter()
            if e.tag in ("fig", "table-wrap")
        ]
        mime = "application/xml"
    assert len(expected) == count
    landing = fixture.landing_url
    transport = FixtureHtmlTransport({endpoint: http_response(endpoint, source, mime)})
    if provider == "copernicus":
        # Controlled landing outage. The original XML endpoint is derivable from this DOI.
        transport.responses[landing] = http_response(
            landing, b"", "text/html", status_code=404
        )
    resolved = SimpleNamespace(
        doi=doi, provider_hint=provider, landing_url=landing, title=""
    )
    monkeypatch.setattr(service, "resolve_paper", lambda *a, **kw: resolved)
    monkeypatch.setattr(
        api,
        "load_runtime_config",
        Mock(side_effect=AssertionError("Unexpected browser")),
    )
    with RuntimeContext(env={}, transport=transport, artifact_mode="none") as runtime:
        client = runtime.get_clients()[provider]
        if provider == "arxiv":
            client.browser = replay_client(transport, {}).browser
        if provider == "ieee":
            raw = golden_criteria_asset(doi, "landing.html").read_text()
            inputs = SourceInputs()
            attempt = _ieee_metadata.IeeeLandingAttempt(
                doi,
                landing,
                landing,
                raw,
                _ieee_fixture_metadata(fixture, inputs),
                "10388355",
                _ieee_metadata._parse_landing_metadata(raw),
                source_inputs=inputs,
            )
            monkeypatch.setattr(
                client, "_fetch_landing_attempt", lambda *a, **kw: attempt
            )
        state = context_from_query(doi, runtime)
    assert state.discovery_complete and state.route_kind == fixture.route_kind
    assert [c["url"] for c in transport.calls] == (
        [landing, endpoint] if provider == "copernicus" else [endpoint]
    )
    actual = [
        a
        for a in state.assets
        if a["kind"] in ("figure", "table") and not a.get("parent_object_id")
    ]
    assert [
        a["source_anchor"].removeprefix("#").replace(r"\.", ".") for a in actual
    ] == expected
    # The independent nodes above establish coverage. Full-text and directed
    # reads of those nodes must also agree on their stable identities.
    article = build_article_from_fixture(fixture, asset_profile="none")
    inventory = article.object_registry.objects
    assert [a["object_id"] for a in actual] == [
        k for k, o in inventory.items() if o.kind in ("figure", "table")
    ]
    for row in state.assets:
        owner = inventory[row["object_id"]]
        assert row["representation_id"] in {
            rep.representation_id for rep in owner.representations
        }
        assert owner.source_anchor == row["source_anchor"]

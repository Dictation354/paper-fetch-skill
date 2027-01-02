from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest

from paper_fetch import auth, browser_preflight, publisher_identity
from paper_fetch.extraction.html.signals import HtmlExtractionFailure
from paper_fetch.provider_catalog import (
    PROVIDER_CATALOG,
    SOURCE_PROVIDER_MAP,
    default_asset_profile_for_provider,
    provider_base_domains,
    provider_html_path_templates,
    provider_pdf_path_templates,
)
from paper_fetch.providers import _tandf_html, _tandf_page, _tandf_tables
from paper_fetch.providers._registry import browser_page_policy, provider_bundle
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.browser_workflow.client import BrowserWorkflowClient
from paper_fetch.providers.tandf import TandfClient
from paper_fetch.source_snapshot import (
    SourceInputs,
    SourceSnapshotBundle,
    browser_inputs,
)
from paper_fetch.tracing import trace_event
from tests.support.browser_assets import fragment_assets

STRUCTURE_DOI = "10.1080/15481603.2026.2667034"


def test_tandf_provider_bundle_declares_routes_sources_and_browser_runtime() -> None:
    bundle = provider_bundle("tandf")
    catalog = PROVIDER_CATALOG["tandf"]

    assert bundle.catalog == catalog
    assert catalog.domains == ("tandfonline.com", "www.tandfonline.com")
    assert catalog.domain_suffixes == ("tandfonline.com",)
    assert catalog.doi_prefixes == ("10.1080/", "10.3402/tellusb.")
    assert provider_base_domains("tandf") == ("www.tandfonline.com",)
    assert any(
        route.browser_required or route.browser_optional for route in catalog.routes
    )
    assert catalog.provider_managed_abstract_only is True
    assert catalog.status_order == 19
    assert default_asset_profile_for_provider("tandf") == "body"
    assert SOURCE_PROVIDER_MAP["tandf_html"] == "tandf"
    assert SOURCE_PROVIDER_MAP["tandf_pdf"] == "tandf"
    assert bundle.catalog.sources == ("tandf_html", "tandf_pdf")
    assert bundle.html_rules is not None


@pytest.mark.parametrize(
    ("doi", "provider"),
    [
        ("10.3402/tellusb.v65i0.19994", "tandf"),
        ("10.3402/tellusa.v65i0.19951", None),
        ("10.3402/gha.v6i0.22815", None),
    ],
)
def test_legacy_tellus_b_doi_match_is_scoped_to_the_journal(doi, provider):
    assert publisher_identity.infer_provider_from_doi(doi) == provider


def test_tandf_builtin_auth_and_preflight_target_use_verified_open_article() -> None:
    target = auth.AUTH_TARGETS["tandf"]

    assert target.doi == STRUCTURE_DOI
    assert target.url == f"https://www.tandfonline.com/doi/full/{STRUCTURE_DOI}"
    assert browser_preflight._preflight_target("tandf", None) == target


def test_tandf_candidates_cover_html_pdf_and_same_site_landing_url() -> None:
    landing = f"https://www.tandfonline.com/doi/full/{STRUCTURE_DOI}?scroll=top"
    client = TandfClient(None, {})

    assert provider_html_path_templates("tandf") == (
        "/doi/full/{doi}",
        "/doi/abs/{doi}",
        "/doi/{doi}",
    )
    assert provider_pdf_path_templates("tandf") == (
        "/doi/epdf/{doi}",
        "/doi/pdf/{doi}",
    )
    assert client.html_candidates(STRUCTURE_DOI, {}) == [
        f"https://www.tandfonline.com/doi/full/{STRUCTURE_DOI}",
        f"https://www.tandfonline.com/doi/abs/{STRUCTURE_DOI}",
        f"https://www.tandfonline.com/doi/{STRUCTURE_DOI}",
    ]
    assert client.pdf_candidates(STRUCTURE_DOI, {}) == [
        f"https://www.tandfonline.com/doi/epdf/{STRUCTURE_DOI}",
        f"https://www.tandfonline.com/doi/pdf/{STRUCTURE_DOI}",
    ]
    assert (
        client.html_candidates(STRUCTURE_DOI, {"landing_page_url": landing})[0]
        == landing
    )
    assert (
        client.html_candidates(
            STRUCTURE_DOI,
            {"landing_page_url": "https://example.org/not-tandf"},
        )[0]
        == f"https://www.tandfonline.com/doi/full/{STRUCTURE_DOI}"
    )


def test_tandf_provider_identity_is_narrow_and_deterministic() -> None:
    landing = f"https://www.tandfonline.com/doi/full/{STRUCTURE_DOI}"

    assert publisher_identity.infer_provider_from_url(landing) == "tandf"
    assert publisher_identity.infer_provider_from_doi(STRUCTURE_DOI) == "tandf"
    assert (
        publisher_identity.infer_provider_from_publisher("Taylor & Francis Group")
        == "tandf"
    )
    assert (
        publisher_identity.infer_provider_from_publisher("Informa UK Limited")
        == "tandf"
    )
    assert (
        publisher_identity.infer_provider_from_url(
            "https://www.taylorfrancis.com/books/example"
        )
        is None
    )
    assert publisher_identity.infer_provider_from_doi("10.1002/example") == "wiley"


def test_tandf_browser_profile_and_provider_owned_hooks() -> None:
    client = TandfClient(None, {})
    profile = browser_page_policy("tandf")
    html = f"""
    <html><head>
      <meta name="citation_author" content="Ada Lovelace" />
      <meta name="citation_author" content="Grace Hopper" />
    </head><body><article><div class="hlFld-Fulltext"><div class="NLM_sec">
      <h2>Results</h2><p>{"The measurements agreed across independent stations. " * 12}</p>
    </div></div></article></body></html>
    """

    assert isinstance(client, BrowserWorkflowClient)
    assert client.profile.catalog.name == "tandf"
    assert client._article_source_for_route(route_kind="html") == "tandf_html"
    assert client.provider_label() == "Taylor & Francis Online"
    _, extracted = client.extract_markdown(
        html, f"https://www.tandfonline.com/doi/full/{STRUCTURE_DOI}", metadata={}
    )
    assert extracted["extracted_authors"] == [
        "Ada Lovelace",
        "Grace Hopper",
    ]
    assert profile.prepare_browser_page is _tandf_page.prepare_browser_page
    assert profile.extract_source_markdown is _tandf_html.extract_source_markdown
    assert profile.register_article_inputs is _tandf_tables.register_table_csv
    assert profile.public_article_fields is _tandf_tables.public_article_fields
    assert profile.replay_article_html is _tandf_tables.replay_article_html
    bundle = provider_bundle("tandf")
    assert bundle.attachment_role is _tandf_html.attachment_role
    assert bundle.material_fields is _tandf_html.material_fields


def test_constructed_tandf_materials_keep_each_box_and_ignore_other_controls():
    """Constructed variants of the file widget and article-level notice."""
    from paper_fetch.providers.supplementary import _html_assets, _material_inputs
    from tests.support.browser_assets import asset_fragment_page

    url = "https://www.tandfonline.com/doi/full/10.1080/example"
    html = asset_fragment_page(
        "tandf",
        """<article><div class="hlFld-Fulltext">
        <p><a href="/action/downloadSupplement?file=not-indexed.csv">In text</a></p>
        <div class="supplemental-material-container">
          <h2>Supplemental material</h2>
          <div class="supplement-box">
            <h3>Rainfall</h3><a href="/action/downloadSupplement?file=data.csv">Download CSV</a>
            <b>Rainfall</b><p class="captionText">Rates in mm h<sup>−1</sup>.</p>
          </div>
          <div class="supplement-box">
            <h3>Locations</h3><a href="/action/downloadSupplement?file=sites.png">Download PNG</a>
            <b><a href="/station-map">Locations</a></b>
          </div>
          <a href="/action/downloadTable?id=t1&amp;downloadType=CSV">Table</a>
          <a href="https://doi.org/10.1080/example">Article</a>
        </div></div></article>""",
    )
    index, failures = _html_assets(_material_inputs(html, url), "tandf")
    assert not failures
    _, extraction = TandfClient(None, {}).extract_markdown(
        html, url, metadata={"doi": "10.1080/example"}
    )
    for assets, empty_caption in ((index, ""), (extraction["extracted_assets"], None)):
        assert [(a["heading"], a["caption"], a["filename_hint"]) for a in assets] == [
            ("Rainfall", "Rates in mm h<sup>−1</sup>.", "data.csv"),
            ("Locations", empty_caption, "sites.png"),
        ]
    [listing] = [s for s in extraction["body_sections"] if s.kind == "supplementary"]
    assert "https://www.tandfonline.com/station-map" in listing.text


@pytest.mark.parametrize(
    "control",
    [
        '<a href="#" data-popup-event-type="table" data-id="t2">Display</a>',
        '<button class="ref show-table-fig-ref" data-popup-event-type="table" data-id="t1">Table 1</button>',
    ],
)
def test_constructed_tandf_table_keeps_preview_without_matching_popup_link(control):
    """Constructed variants of a viewer anchor and a reference button."""
    from tests.support.browser_assets import asset_fragment_page, browser_payload

    url = "https://www.tandfonline.com/doi/full/10.1080/example"
    fragment = """<div id="table-content-t1">
        <table><tr><td>Viewer cell</td></tr></table>
        <div class="NLM_table-wrap-foot"><p>Viewer note</p></div></div>"""
    viewer = {"tables": [{"id": "t1", "content": fragment}]}
    html = asset_fragment_page(
        "tandf",
        f"""<article><div class="hlFld-Fulltext">
        <div class="tableView">
          <div class="tableDownloadOption" id="t1-table-wrapper">{control}</div>
          <table data-paper-fetch-hydrated-table="t1"><tr><td>Primary cell</td></tr></table>
        </div></div></article><script>tandf.tfviewerdata={json.dumps(viewer)};</script>""",
    )
    client = TandfClient(None, {})
    meta = {"doi": "10.1080/example"}
    payload = browser_payload(client, html, url, meta)
    article = client.to_article_model(meta, payload)
    [table] = article.object_registry.objects.values()
    assert table.reference_targets == ("t1-table-wrapper",)
    assert table.parts[0].source.resource_id == "primary" and not table.notes
    markdown = article.to_ai_markdown(max_tokens="full_text", asset_profile="all")
    assert "Primary cell" in markdown
    assert "Viewer cell" not in markdown and "Viewer note" not in markdown


def test_tandf_browser_page_preparation_hydrates_official_csv_table() -> None:
    link = mock.Mock()
    link.get_attribute.side_effect = lambda name: (
        "/action/downloadTable?id=t0001&doi=10.1080%2Fsample&downloadType=CSV"
        if name == "href"
        else None
    )
    link.evaluate.return_value = "t0001-table-wrapper"
    links = mock.Mock()
    links.count.return_value = 1
    links.nth.return_value = link
    links.evaluate_all.return_value = [
        {"controlsId": "t0001-table-wrapper", "href": link.get_attribute("href")}
    ]
    page = mock.Mock()
    page.locator.return_value = links
    page.evaluate.side_effect = [
        {
            "results": [
                {
                    "ok": True,
                    "status": 200,
                    "contentType": "text/csv;charset=UTF-8",
                    "text": '"Material","Value"\n"Buffer","200"',
                    "caption": "Table 1. Example (Citation 2011)",
                }
            ],
            "timedOut": False,
            "concurrency": 1,
        },
        [True],
        {"total": 1, "truncated": False, "tables": []},
    ]

    inputs = SourceInputs()
    token = browser_inputs.set(inputs)
    try:
        result = _tandf_page.prepare_browser_page(page, timeout_ms=5_000)
    finally:
        browser_inputs.reset(token)
    assert inputs.parameters["table_csv"] == {"t0001": "table-001.csv"}
    replayed = _tandf_tables.replay_table_inputs(
        '<table data-paper-fetch-hydrated-table="t0001"><caption>Table 1</caption>'
        "<tbody><tr><td>STALE</td></tr></tbody></table>",
        inputs.parameters["table_csv"],
        inputs.resources,
    )
    assert "<caption>Table 1</caption>" in replayed
    assert "<th>Material</th><th>Value</th>" in replayed
    assert "<td>Buffer</td><td>200</td>" in replayed and "STALE" not in replayed

    assert result == {
        "attempted": True,
        "table_controls": 1,
        "tables_hydrated": 1,
        "csv_tables_hydrated": 1,
        "embedded_tables": 1,
        "embedded_tables_hydrated": 0,
        "table_failures": 0,
        "truncated": False,
        "table_fetch_concurrency": 1,
    }
    batch_args = page.evaluate.call_args_list[0].args[1]
    assert batch_args["entries"] == [
        {
            "href": "/action/downloadTable?id=t0001&doi=10.1080%2Fsample&downloadType=CSV",
            "tableId": "t0001",
        }
    ]
    assert batch_args["perTableTimeoutMs"] == 2_000
    assert batch_args["concurrency"] == 4
    assert 0 < batch_args["totalTimeoutMs"] <= 5_000
    batch_script = page.evaluate.call_args_list[0].args[0]
    assert "Promise.all" in batch_script
    assert "targetUrl.origin !== window.location.origin" in batch_script
    assert page.evaluate.call_args_list[1].args[1] == [
        {
            "tableId": "t0001",
            "caption": "Table 1. Example (Citation 2011)",
            "rows": [["Material", "Value"], ["Buffer", "200"]],
        }
    ]


def test_tandf_browser_page_preparation_uses_bounded_embedded_table_fallback() -> None:
    links = mock.Mock()
    links.count.return_value = 0
    page = mock.Mock()
    page.locator.return_value = links
    page.evaluate.side_effect = [
        {
            "total": 1,
            "truncated": False,
            "tables": [
                {
                    "tableId": "ut0001",
                    "caption": "Algorithm",
                    "rows": [["Step"], ["Build the model"]],
                }
            ],
        },
        [True],
    ]

    result = _tandf_page.prepare_browser_page(page, timeout_ms=5_000)

    assert result["tables_hydrated"] == 1
    assert result["csv_tables_hydrated"] == 0
    assert result["embedded_tables_hydrated"] == 1
    assert page.evaluate.call_args_list[1].args[1] == [
        {
            "tableId": "ut0001",
            "caption": "Algorithm",
            "rows": [["Step"], ["Build the model"]],
        }
    ]


def test_tandf_batch_results_keep_input_order_and_failed_table_fallback() -> None:
    def link(table_id: str):
        value = mock.Mock()
        value.get_attribute.side_effect = lambda name: (
            f"/action/downloadTable?id={table_id}&downloadType=CSV"
            if name == "href"
            else None
        )
        value.evaluate.return_value = f"{table_id}-table-wrapper"
        return value

    links = mock.Mock()
    links.count.return_value = 2
    links.evaluate_all.return_value = [
        {
            "controlsId": f"{table_id}-table-wrapper",
            "href": f"/action/downloadTable?id={table_id}&downloadType=CSV",
        }
        for table_id in ("t0001", "t0002")
    ]
    page = mock.Mock()
    page.locator.return_value = links
    page.evaluate.side_effect = [
        {
            "results": [
                {
                    "ok": True,
                    "status": 200,
                    "contentType": "text/csv",
                    "text": "A,B\n1,2",
                    "caption": "First",
                },
                {"ok": False, "status": 504, "error": "AbortError"},
            ],
            "timedOut": False,
            "concurrency": 2,
        },
        [True],
        {
            "total": 1,
            "truncated": False,
            "tables": [
                {
                    "tableId": "t0002",
                    "caption": "Second fallback",
                    "rows": [["C", "D"], ["3", "4"]],
                }
            ],
        },
        [True],
    ]

    result = _tandf_page.prepare_browser_page(page, timeout_ms=5_000)

    assert result["table_fetch_concurrency"] == 2
    assert result["csv_tables_hydrated"] == 1
    assert result["embedded_tables_hydrated"] == 1
    assert result["tables_hydrated"] == 2
    assert result["table_failures"] == 1
    injected = [
        call.args[1][0]
        for call in (page.evaluate.call_args_list[1], page.evaluate.call_args_list[3])
    ]
    assert [entry["tableId"] for entry in injected] == ["t0001", "t0002"]
    assert injected[0]["rows"] == [["A", "B"], ["1", "2"]]
    assert injected[1]["rows"] == [["C", "D"], ["3", "4"]]


def test_tandf_table_preparation_obeys_exhausted_total_deadline() -> None:
    links = mock.Mock()
    links.count.return_value = 24
    page = mock.Mock()
    page.locator.return_value = links

    result = _tandf_page.prepare_browser_page(page, timeout_ms=0)

    assert result["table_controls"] == 24
    assert result["timed_out"] is True
    assert result["truncated"] is True
    assert result["tables_unfinished"] == 24
    links.nth.assert_not_called()
    page.evaluate.assert_not_called()


def test_tandf_csv_tables_continue_beyond_first_batch() -> None:
    def link_for(index: int):
        table_id = f"t{index:04d}"
        link = mock.Mock()
        link.get_attribute.side_effect = lambda name: (
            f"/action/downloadTable?id={table_id}&downloadType=CSV"
            if name == "href"
            else None
        )
        link.evaluate.return_value = f"{table_id}-table-wrapper"
        return link

    links = mock.Mock()
    links.count.return_value = 25
    links.evaluate_all.side_effect = lambda script, bounds: [
        {
            "controlsId": f"t{i:04d}-table-wrapper",
            "href": f"/action/downloadTable?id=t{i:04d}&downloadType=CSV",
        }
        for i in range(bounds["start"], bounds["stop"])
    ]
    page = mock.Mock()
    page.locator.return_value = links

    def evaluate(script, arguments):
        if script == _tandf_tables._TANDF_FETCH_TABLE_CSV_BATCH_SCRIPT:
            return {
                "results": [
                    {
                        "ok": True,
                        "contentType": "text/csv",
                        "text": f"Column\n{entry['tableId']}",
                    }
                    for entry in arguments["entries"]
                ],
                "timedOut": False,
                "concurrency": min(4, len(arguments["entries"])),
            }
        if script == _tandf_tables._TANDF_INJECT_TABLE_BATCH_SCRIPT:
            return [True] * len(arguments)
        if script == _tandf_tables._TANDF_READ_EMBEDDED_TABLES_SCRIPT:
            return {"total": 0, "tables": []}
        raise AssertionError("unexpected page script")

    page.evaluate.side_effect = evaluate

    result = _tandf_page.prepare_browser_page(page, timeout_ms=10_000)

    assert result["tables_hydrated"] == 25
    assert result["csv_tables_hydrated"] == 25
    assert result["truncated"] is False
    batch_calls = [
        call
        for call in page.evaluate.call_args_list
        if call.args[0] == _tandf_tables._TANDF_FETCH_TABLE_CSV_BATCH_SCRIPT
    ]
    assert [len(call.args[1]["entries"]) for call in batch_calls] == [24, 1]
    links.nth.assert_not_called()
    assert links.evaluate_all.call_count == 2
    injections = [
        call
        for call in page.evaluate.call_args_list
        if call.args[0] == _tandf_tables._TANDF_INJECT_TABLE_BATCH_SCRIPT
    ]
    assert [len(call.args[1]) for call in injections] == [24, 1]


def test_tandf_embedded_tables_continue_beyond_first_batch() -> None:
    links = mock.Mock()
    links.count.return_value = 0
    page = mock.Mock()
    page.locator.return_value = links

    def evaluate(script, arguments):
        if script == _tandf_tables._TANDF_READ_EMBEDDED_TABLES_SCRIPT:
            start = arguments["start"]
            stop = min(25, start + arguments["batchSize"])
            return {
                "total": 25,
                "tables": [
                    {
                        "tableId": f"ut{index:04d}",
                        "caption": f"Table {index}",
                        "rows": [["Column"], [str(index)]],
                    }
                    for index in range(start, stop)
                ],
            }
        if script == _tandf_tables._TANDF_INJECT_TABLE_BATCH_SCRIPT:
            return [True] * len(arguments)
        raise AssertionError("unexpected page script")

    page.evaluate.side_effect = evaluate

    result = _tandf_page.prepare_browser_page(page, timeout_ms=10_000)

    assert result["embedded_tables"] == 25
    assert result["embedded_tables_hydrated"] == 25
    assert result["tables_hydrated"] == 25
    assert result["truncated"] is False
    embedded_calls = [
        call
        for call in page.evaluate.call_args_list
        if call.args[0] == _tandf_tables._TANDF_READ_EMBEDDED_TABLES_SCRIPT
    ]
    assert [call.args[1]["start"] for call in embedded_calls] == [0, 24]
    injections = [
        call
        for call in page.evaluate.call_args_list
        if call.args[0] == _tandf_tables._TANDF_INJECT_TABLE_BATCH_SCRIPT
    ]
    assert [len(call.args[1]) for call in injections] == [24, 1]


@pytest.mark.parametrize(
    ("entry_id", "original", "promoted"),
    [
        (
            "F0002",
            "/cms/asset/3eb40468-4dd1-4d1d-83de-9b03067fd963/tjde_a_2137254_f0002_oc.jpg",
            [True],
        ),
        ("F0003", "/cms/asset/original/figure.jpg", False),
        ("F0002", "https://other.example/cms/asset/figure.jpg", False),
        ("F0002", "javascript:alert(1)", False),
        ("F0002", "https://[broken/cms/asset/figure.jpg", False),
    ],
)
def test_tandf_viewer_original_survives_body_scope_cleanup(
    entry_id: str, original: str, promoted: bool
) -> None:
    preview = (
        "/cms/asset/d019a1ff-f502-4d07-9371-ab8bc365f975/tjde_a_2137254_f0002_oc.jpg"
    )
    payload = {
        "account": "DO-NOT-STORE",
        "figures": [
            {
                "id": entry_id,
                "content": f'<img src="{original}"/>',
                "session_id": "DO-NOT-STORE",
            }
        ],
    }
    html = f'''<div class="hlFld-Fulltext"><div class="figureView">
      <div class="short-legend">Figure 2. Conceptual model, compared with <button class="ref show-table-fig-ref" data-popup-event-type="fig" data-id="F0004">Figure 4</button>.</div>
      <a data-popup-event-type="fig" data-id="F0002"><img src="{preview}"/></a>
      <button data-popup-event-type="fig" data-id="F0002">Display full size</button>
      </div></div><script>tandf.tfviewerdata={json.dumps(payload)};</script>'''
    source = "https://www.tandfonline.com/doi/full/10.1080/17538947.2022.2137254"
    snapshot = SourceSnapshotBundle.capture(
        "tandf",
        "10.1080/17538947.2022.2137254",
        {},
        ProviderContent(
            route_kind="html",
            source_url=source,
            content_type="text/html",
            body=html.encode(),
        ),
    )
    assert snapshot.primary and b"<script" not in snapshot.primary
    assert b"DO-NOT-STORE" not in snapshot.resources["viewer.json"]
    restored = _tandf_tables.replay_table_inputs(
        snapshot.primary.decode(), {}, snapshot.resources
    )
    assets = fragment_assets("tandf", html, source)
    assert assets == fragment_assets("tandf", restored, source)
    assert len(assets) == 1
    asset = assets[0]
    assert asset["preview_url"] == "https://www.tandfonline.com" + preview
    if promoted:
        assert asset["full_size_url"] == "https://www.tandfonline.com" + original
        assert "official_full_size_not_exposed" not in asset.get("provenance", [])
    else:
        assert not asset.get("full_size_url")
        assert asset["provenance"] == ["official_full_size_not_exposed"]


def test_tandf_abstract_keeps_each_policy_bullet_in_source_order():
    from tests.support.browser_assets import asset_fragment_page
    from tests.support.silverchair import build_html_payload
    from tests.support.verification.source_audit import audit_source

    html = asset_fragment_page(
        "tandf",
        """<article><div class="hlFld-Fulltext">
        <div class="hlFld-Abstract"><h2>ABSTRACT</h2><p>Summary.</p>
        <p><b>Key policy insights</b></p><ul class="NLM_list NLM_list-list_type-bullet">
        <li><p>First point.</p></li><li><p>Second point.</p></li></ul><p></p></div>
        <div class="NLM_sec"><h2>Results</h2><p>Observations.</p></div>
        </div></article>""",
    )
    client = TandfClient(None, {})
    url = f"https://www.tandfonline.com/doi/full/{STRUCTURE_DOI}"
    meta = {"doi": STRUCTURE_DOI}
    raw = build_html_payload(client, html, url, meta)
    article = client.to_article_model(meta, raw)
    original = article.metadata.abstract
    bullets = "- First point.\n- Second point."
    assert original.endswith(bullets)
    assert not audit_source(raw.content, article)["checks"]["issues"]
    for changed in ("First point.\n\nSecond point.", "- Second point.\n- First point."):
        article.metadata.abstract = original.replace(bullets, changed)
        issues = audit_source(raw.content, article)["checks"]["issues"]
        assert "metadata_mismatch" in {i["code"] for i in issues}


@pytest.mark.parametrize("variant", ["paired", "second-image", "other-caption"])
def test_tandf_viewer_keeps_the_original_beside_a_mathml_caption(variant, tmp_path):
    # Minimal variants of figure F0007 and a displayed equation in section 3.
    from tests.support.browser_assets import asset_fragment_page
    from tests.support.replay import freeze_reading_artifacts
    from tests.support.silverchair import build_html_payload
    from tests.support.verification.source_audit import audit_source

    pair = """<span class="NLM_disp-formula-image inline-formula"><img class="mml-formula"
    src="//:0" data-formula-source='{"type":"image","src":"/cms/asset/eq.gif"}'></span><span
    class="NLM_disp-formula inline-formula"><img src="//:0" data-formula-source='{"type":"mathjax"}'><math><mi>x</mi></math></span>"""
    caption = f'<p class="captionText"><span class="captionLabel">Figure 7.</span> Variation of {pair}.</p>'
    mirror = caption.replace(">x<", ">y<") if variant == "other-caption" else caption
    extra = '<img src="/cms/asset/other.jpg">' if variant == "second-image" else ""
    fragment = f"""<div class="figure-content-F7"><div class="paragraph"><caption>{mirror}</caption></div>
    <img src="/cms/asset/original.jpg">{extra}</div>"""
    viewer = {"figures": [{"id": "F7", "content": fragment}]}
    display = pair.replace("inline-formula", "disp-formula")
    html = asset_fragment_page(
        "tandf",
        f"""<article><div class="hlFld-Fulltext"><div class="NLM_sec"><h2>Results</h2>
        <ul><li><p>Results for x.</p><div id="UM1">{display}</div><p></p></li></ul>
        <div class="figureView"><div class="short-legend">{caption}</div>
        <a href="#" data-popup-event-type="fig" data-id="F7"><img src="/cms/asset/preview.gif"></a>
        </div></div></div></article><script>tandf.tfviewerdata={json.dumps(viewer)};</script>""",
    )
    client = TandfClient(None, {})
    url = f"https://www.tandfonline.com/doi/full/{STRUCTURE_DOI}"
    metadata = {"doi": STRUCTURE_DOI}
    raw = build_html_payload(client, html, url, metadata)
    article = client.to_article_model(metadata, raw)
    issues = audit_source(raw.content, article)["checks"]["issues"]
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "none", root=tmp_path
    )
    assert not checks.issues
    body = files["body.md"].decode()
    assert "- Results for x.\n\n  $$\n  x\n  $$" in body
    assert "Variation of $x$." in body and "/eq.gif" not in body
    if variant == "second-image":
        assert "/preview.gif" in body and "/original.jpg" not in body
        assert "object_binding_unresolved" in {i["code"] for i in issues}
    else:
        assert "/original.jpg" in body and "/preview.gif" not in body
        if variant == "other-caption":
            assert "source_unclaimed" in {i["code"] for i in issues}
        else:
            assert not issues


def test_tandf_download_related_assets_contract_marker(monkeypatch, tmp_path) -> None:
    """asset-download-contract: provider=tandf"""
    asset_path = tmp_path / "tandf-figure-1.jpeg"
    asset_path.write_bytes(b"fake-image")
    client = TandfClient(None, {})

    def fake_download(*args, **kwargs):
        return {
            "assets": [
                {
                    "kind": "figure",
                    "path": str(asset_path),
                    "downloaded_bytes": asset_path.stat().st_size,
                }
            ],
            "asset_failures": [],
        }

    monkeypatch.setattr(
        client, "_download_browser_backed_related_assets", fake_download
    )
    result = client.download_related_assets(
        STRUCTURE_DOI,
        {"doi": STRUCTURE_DOI},
        RawFulltextPayload(
            provider="tandf",
            content=ProviderContent(
                route_kind="html",
                source_url=f"https://www.tandfonline.com/doi/full/{STRUCTURE_DOI}",
                content_type="text/html",
                body=b"<html></html>",
                markdown_text="# Taylor & Francis Online",
            ),
        ),
        tmp_path,
        asset_profile="body",
    )

    downloaded = result["assets"][0]
    assert Path(downloaded["path"]).is_file()
    assert Path(downloaded["path"]).read_bytes() == b"fake-image"
    assert downloaded["downloaded_bytes"] == len(b"fake-image")
    assert result["asset_failures"] == []


def test_tandf_article_source_tracks_pdf_fallback_payload() -> None:
    payload = RawFulltextPayload(
        provider="tandf",
        content=ProviderContent(
            route_kind="pdf_fallback",
            source_url=f"https://www.tandfonline.com/doi/pdf/{STRUCTURE_DOI}",
            content_type="application/pdf",
            body=b"%PDF-1.7",
            markdown_text="# PDF text",
        ),
    )

    assert TandfClient(None, {}).article_source_for_payload(payload) == "tandf_pdf"


@pytest.mark.parametrize(
    ("extra_html", "expected_reason"),
    [
        ("", "abstract_only"),
        (
            '<div class="needAccess"><h2>Access options</h2>'
            "<p>Purchase access or log in through your institution.</p></div>",
            "abstract_only",
        ),
        (
            '<div id="challenge-running">Just a moment. '
            "Enable JavaScript and cookies to continue.</div>",
            "cloudflare_challenge",
        ),
    ],
)
def test_tandf_abstract_gate_and_challenge_shells_never_become_fulltext(
    extra_html: str,
    expected_reason: str,
) -> None:
    abstract = " ".join(
        ["This abstract describes the study and its principal findings."] * 20
    )
    html = f"""
    <html><head><title>Boundary article</title></head><body>
      <article><div class="hlFld-Fulltext">
        <div class="hlFld-Abstract">
          <h2>Abstract</h2><p>{abstract}</p>
        </div>
        {extra_html}
      </div></article>
    </body></html>
    """

    with pytest.raises(HtmlExtractionFailure) as raised:
        TandfClient(None, {}).extract_markdown(
            html,
            "https://www.tandfonline.com/doi/abs/10.1080/boundary",
            metadata={"doi": "10.1080/boundary"},
        )

    assert raised.value.reason == expected_reason


@pytest.mark.parametrize("has_control", [True, False])
def test_mathjax_toggle_requires_the_checkbox_and_keeps_adjacent_prose(has_control):
    from bs4 import BeautifulSoup

    from tests.support.verification.browser_regions import browser_owner

    label = (
        '<label for="mathJaxToggle"><span>Formulae display:</span>'
        '<input id="mathJaxToggleCheck" type="checkbox"></label>'
        if has_control
        else ""
    )
    raw = f"""<html><head><title>Access experiment</title></head><body><article class="article-body">
    <div id="mathJaxToggle">{label}<span class="mathJaxLogo">Formulae typography</span>
    <p>We recorded participants' preferences for formulae.</p></div>
    <div class="NLM_sec"><h2>Study</h2><p>{"The study assessed how people interpreted mathematical formulae. " * 8}</p></div>
    </article></body></html>"""
    markdown, _ = TandfClient(None, {}).extract_markdown(
        raw,
        "https://www.tandfonline.com/doi/full/10.1080/structure",
        metadata={"doi": "10.1080/structure", "title": "Access experiment"},
    )
    assert "We recorded participants' preferences for formulae." in markdown
    assert "Formulae display:" not in markdown
    assert ("Formulae typography" in markdown) is (not has_control)
    source = BeautifulSoup(raw, "lxml")
    logo = source.select_one("span.mathJaxLogo")
    assert browser_owner(logo, "tandf") == (
        "publisher_controls" if has_control else "prose"
    )
    assert browser_owner(logo.find_next_sibling("p"), "tandf") == "prose"


@pytest.mark.parametrize("body_class", ["hlFld-Fulltext", "article-body"])
def test_source_roles_locations_and_duplicate_objects_survive_roundtrip(body_class):
    from bs4 import BeautifulSoup

    from paper_fetch.models.codec import article_from_payload

    source_url = "https://www.tandfonline.com/doi/full/10.1080/structure"
    sentence = "Download Citation and Article Metrics describe the costs of sharing observations across research institutions."
    figure = '<div class="figureView"><div class="short-legend">Figure 1. Access metrics.</div><a class="thumbnail"><img src="/cms/asset/image.jpg"/></a><button class="show-full-size">Display full size</button></div>'
    raw = f"""<html><head><title>Access experiment</title></head><body><article>
    <div class="{body_class}"><div class="hlFld-Abstract" lang="fr"><h2>Résumé</h2><p>Une enquête.</p></div>
    <div class="abstractKeywords"><div class="hlFld-KeywordText"><p class="kwd-title" id="kw">Keywords:</p><ul aria-labelledby="kw"><li><a class="kwd-btn" href="/keyword/data">Metrics</a></li></ul><p>Keyword selection was verified by the authors.</p></div></div>
    <p>Unnumbered opening in the main text.</p>
    <div class="NLM_sec"><h2>Article Metrics</h2><p>{sentence}</p>
      <aside class="article-metrics">Metric dashboard</aside>
      <div><div class="NLM_sec"><h3>Permissions</h3><p>{sentence}</p>{figure}</div></div>
      <div class="NLM_sec"><h3>Permissions</h3><blockquote><p>A second source heading and quote.</p></blockquote>{figure}</div>
      <section class="data-availability"><h3>Data</h3><p>Download the measurements here.</p></section>
      <div><p class="article-metrics">{sentence}</p></div></div></div>
    <div id="references-Section1"><h3>Bibliographic scope</h3><p>Proceedings were included.</p><h2>References</h2><ul class="references numeric-ordered-list">
      <li>Download Citation (2023). <a href="/paper">Open access.</a>
      <div class="extra-links"><a href="/action/tools">Search the library</a></div></li></ul>
      <p>Source note next to the bibliography.</p></div></article></body></html>"""
    metadata = {"doi": "10.1080/structure", "title": "Access experiment"}
    client = TandfClient(None, {})
    markdown, extraction = client.extract_markdown(raw, source_url, metadata=metadata)
    article = client.to_article_model(
        metadata,
        RawFulltextPayload(
            provider="tandf",
            content=ProviderContent(
                route_kind="html",
                source_url=source_url,
                markdown_text=markdown,
                body=raw.encode(),
                content_type="text/html",
                body_sections=extraction.pop("body_sections"),
                diagnostics={"extraction": extraction},
                extracted_assets=extraction["extracted_assets"],
            ),
            trace=[trace_event("fulltext", "tandf_html", "ok")],
        ),
    )
    cached = article_from_payload(article.to_dict())
    assert cached
    source = BeautifulSoup(raw, "lxml")
    for section in cached.sections:
        assert source.select_one(section.source_selector) is not None
    bodies = [s for s in cached.sections if s.kind == "body"]
    assert [s.heading for s in bodies] == [
        "",
        "Article Metrics",
        "Permissions",
        "Permissions",
        "",
    ]
    assert bodies[1].source_selector == bodies[-1].source_selector
    assert bodies[-1].text == sentence
    assert [
        (s.heading, s.language) for s in cached.sections if s.kind == "abstract"
    ] == [("Résumé", "fr")]
    assert [s.text for s in cached.sections if s.kind == "data_availability"] == [
        "Download the measurements here."
    ]
    assert any(
        "Source note next to the bibliography." in s.text and s.kind == "back_matter"
        for s in cached.sections
    )
    assert cached.metadata.keywords == ["Metrics"]
    assert any(
        s.heading == "Bibliographic scope" and "Proceedings were included." in s.text
        for s in cached.sections
    )
    assert any(
        "Keyword selection was verified by the authors." in s.text
        for s in cached.sections
    )
    assert len(cached.references) == 1
    rendered = cached.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert rendered.count(sentence) == 3
    assert rendered.count("![Figure 1](") == 2
    assert len({a["anchor_key"] for a in extraction["extracted_assets"]}) == 2
    assert "Metric dashboard" not in rendered and "Display full size" not in rendered
    assert "Search the library" not in rendered
    assert "Download Citation (2023)." in rendered
    assert "[Open access.](https://www.tandfonline.com/paper)" in rendered


def test_tandf_long_back_matter_and_abstract_do_not_supply_main_text():
    detail = "These are the details accompanying the archived observation. " * 100
    raw = f'<article><div class="hlFld-Fulltext"><div class="hlFld-Abstract"><h2>Abstract</h2><p>Real abstract.</p></div><div class="supplemental-material-container"><h2>Additional material</h2><p>{detail}</p></div></div><div id="infos-holder"><h3 id="Funding">Funding</h3><p>{detail}</p></div></article>'
    with pytest.raises(HtmlExtractionFailure) as exc:
        TandfClient(None, {}).extract_markdown(
            raw, "https://www.tandfonline.com/doi/abs/10.1080/example", metadata={}
        )
    assert exc.value.reason == "abstract_only"
    _, payload = exc.value.partial_extraction
    assert [section.kind for section in payload["body_sections"]] == [
        "supplementary",
        "back_matter",
    ]


def test_viewer_and_csv_preserve_last_row_column_and_long_field():
    rows = [[str(i)] for i in range(1000)] + [
        ["value"] * 100 + ["x" * 2_000_001 + "TAIL"]
    ]
    csv_text = "\n".join(",".join(row) for row in rows)
    assert (
        _tandf_tables._tandf_csv_rows(
            {"ok": True, "contentType": "text/csv", "text": csv_text}
        )
        == rows
    )
    assert _tandf_tables._tandf_embedded_rows(rows) == rows


@pytest.mark.parametrize("kind", ["figure", "table"])
def test_tandf_viewer_template_requires_its_original_control_and_wrapper(kind):
    from bs4 import BeautifulSoup

    from paper_fetch.extraction.source_ledger import Resource, SourceRef
    from tests.support.verification.fidelity_templates import identify

    fragment = (
        '<div class="figure-content-R1"><img src="/cms/asset/figure.jpg"></div>'
        if kind == "figure"
        else '<div id="table-content-R1"><table class="topbot"><tr><td>Value</td></tr></table></div>'
    )
    link = SourceRef("primary", "/html[1]/body[1]/a[1]", "link")
    for text, parent, known in (
        (fragment, link, True),
        (fragment, None, False),
        (fragment.replace("R1", "R2"), link, False),
    ):
        root = BeautifulSoup(text, "lxml")
        resource = Resource(
            f"subresources/{kind}-R1.html", "html", text.encode(), parent=parent
        )
        [template] = identify(resource, root, "tandf", "browser_html")
        assert template.name == ("tandf-" + kind if known else "unknown")
        assert bool(template.version) is known


def test_tandf_relation_does_not_become_the_parent_of_the_introduction():
    from tests.support.silverchair import build_html_payload

    html = f"""<article><div class="hlFld-Fulltext">
      <div class="hlFld-Abstract"><h2>Abstract</h2><p>Summary.</p></div>
      <div class="article-relations">
        <div class="alert-content-other"><p id="notice">View correction statement:</p></div>
        <ul class="related-list" aria-labelledby="notice">
          <li><a href="/doi/full/10.1080/1234">Correction</a></li>
        </ul>
      </div>
      <div class="NLM_sec"><h2>Introduction</h2>
        <p>{"Observation over a full year confirmed the predictions. " * 12}</p>
        <div class="article-relations"><p>Discussion of related results.</p></div>
      </div></div></article>"""
    client = TandfClient(None, {})
    url = f"https://www.tandfonline.com/doi/full/{STRUCTURE_DOI}"
    meta = {"doi": STRUCTURE_DOI}
    raw = build_html_payload(client, html, url, meta)
    article = client.to_article_model(meta, raw)
    summary, notice, intro = article.sections
    assert summary.kind == "abstract" and "Correction" not in summary.text
    assert notice.kind == "front_matter"
    assert "View correction statement:" in notice.text
    assert (
        "[Correction](https://www.tandfonline.com/doi/full/10.1080/1234)" in notice.text
    )
    assert intro.kind == "body" and intro.parent_id is None
    assert "Discussion of related results." in intro.text

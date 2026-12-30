from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import pytest

from paper_fetch import targeted_assets as assets
from paper_fetch.cli.subcommands import _compact_asset_receipt
from paper_fetch.delivery.receipts import _image_body_positions
from paper_fetch.providers.base import ProviderContent
from paper_fetch.providers.browser_runtime import api as browser_api
from paper_fetch.runtime import RuntimeContext
from tests.support.asset_delivery_scenarios import (
    HTML,
    SOURCE,
    ImageTransport,
    asset_state,
)
from tests.support.fetch_fixtures import sample_envelope


def runtime(transport):
    return RuntimeContext(env={}, transport=transport, clients={}, artifact_mode="none")


def test_interleaved_formulas_and_figures_follow_marked_order():
    from paper_fetch.extraction.html.assets import extract_scoped_html_assets
    from paper_fetch.targeted_assets import ordered_image_scope

    html = HTML.decode()
    figure = html[html.index("<figure") : html.index("</figure>") + 9]
    html = html.replace(figure, "").replace("</span>", "</span>" + figure, 1)
    assert [
        a["kind"]
        for a in extract_scoped_html_assets(
            ordered_image_scope(html), SOURCE, asset_profile="body"
        )
    ] == ["formula", "figure", "formula", "formula"]
    assert [
        a["kind"]
        for a in extract_scoped_html_assets(html, SOURCE, asset_profile="body")
    ] == ["figure", "formula", "formula", "formula"]


def test_repeated_formula_nodes_have_stable_distinct_ids():
    state = asset_state()
    assert sorted(a["kind"] for a in state.assets) == [
        "figure",
        "formula",
        "formula",
        "formula",
    ]
    assert len({a["asset_id"] for a in state.assets}) == 4
    assert state.assets == asset_state().assets


@pytest.mark.parametrize("kind", ["formula", "figure", "table"])
def test_body_positions_index_all_image_kinds(kind, tmp_path):
    body = tmp_path / "body.md"
    image = tmp_path / "image.png"
    image.touch()
    (indexed,) = _image_body_positions(
        [{"kind": kind, "path": str(image), "url": "https://example.test/image.png"}],
        "# Body\n\nAn ![image](image.png) and ![copy](https://example.test/image.png)\n",
        body=body,
    )
    assert indexed["body_positions"] == [
        {"line": 3, "column": 4},
        {"line": 3, "column": 28},
    ]
    state = asset_state()
    state.assets = assets.image_index([indexed])
    try:
        with runtime(ImageTransport()) as context:
            result = assets.fetch_selected_assets(state, kind=kind, runtime=context)
        (selected,) = result["results"]
        assert selected["status"] == "ok" and selected["kind"] == kind
        assert selected["body_positions"] == indexed["body_positions"]
    finally:
        state.close()


def test_body_positions_skip_fences_and_escaped_images_and_normalize_unreserved_urls(
    tmp_path,
):
    reference = "https://example.test/~reader/image%2Fone.png"
    markdown = "\n".join(
        [
            "```md",
            f"![code]({reference})",
            "```",
            "~~~~",
            f"![code]({reference})",
            "~~~",
            f"![still fenced]({reference})",
            "~~~~",
            rf"\![escaped]({reference})",
            "![reserved slash](https://example.test/~reader/image/one.png)",
            r"\\![real](https://example.test/%7ereader/image%2fone.png)",
            f"![real]({reference})",
        ]
    )
    (asset,) = _image_body_positions(
        [{"kind": "figure", "url": reference}], markdown, body=tmp_path / "body.md"
    )
    assert asset["body_positions"] == [
        {"line": 11, "column": 3},
        {"line": 12, "column": 1},
    ]


@pytest.mark.parametrize(
    ("positions", "lines"),
    [
        (True, []),
        (b"invalid", []),
        ("invalid", []),
        ({"line": 1}, []),
        ([{"line": True}, {"line": 0}, {"line": -3}, {"line": "2"}, None], []),
        (({"line": 3}, {"line": 2}, {"line": 3}, {"line": False}, []), [2, 3]),
    ],
)
def test_compact_asset_receipt_only_emits_valid_body_lines(tmp_path, positions, lines):
    result = {
        "status": "ok",
        "asset_id": "img_1",
        "path": "figure.png",
        "size": 3,
        "sha256": "a" * 64,
    }
    payload = {
        "status": "ok",
        "doi": "10.1000/example",
        "results": [{**result, "kind": "figure", "body_positions": positions}],
    }
    receipt = _compact_asset_receipt(payload, output_dir=str(tmp_path), state=None)
    if lines:
        result.update(kind="figure", lines=lines)
    assert receipt["results"] == [result]


@pytest.mark.parametrize("route", ["xml", "official"])
def test_xml_index_uses_formula_ancestors_and_repeated_graphics(route):
    content = ProviderContent(
        route_kind=route,
        source_url=SOURCE,
        content_type="application/xml",
        body=b"""<article xmlns:xlink="http://www.w3.org/1999/xlink"><body><p><inline-formula><inline-graphic xlink:href="math-1.gif"/></inline-formula><inline-formula><inline-graphic xlink:href="math-1.gif"/></inline-formula></p><fig id="f"><label>Figure 1</label><graphic xlink:href="fig1.png"/></fig></body></article>""",
    )
    found = assets.discover_content_images(content, provider="")
    assert sorted(a["kind"] for a in found) == ["figure", "formula", "formula"]


@pytest.mark.parametrize("selector", ["id", "url", "formula"])
def test_only_selected_images_are_downloaded_and_repeated_fetch_reuses_files(selector):
    state, transport = asset_state(), ImageTransport()
    formula = next(a for a in state.assets if a["kind"] == "formula")
    selection = (
        {"asset_ids": [formula["asset_id"]]}
        if selector == "id"
        else {"urls": [formula["url"]]}
        if selector == "url"
        else {"kind": "formula"}
    )
    with runtime(transport) as context:
        first = assets.fetch_selected_assets(state, runtime=context, **selection)
        count = len(transport.requests)
        second = assets.fetch_selected_assets(
            state,
            runtime=context,
            before_network=lambda: pytest.fail("unexpected network authorization"),
            **selection,
        )
    assert first["status"] == second["status"] == "ok"
    assert all(result["kind"] == "formula" for result in first["results"])
    assert len(first["results"]) == {"formula": 3, "url": 2, "id": 1}[selector]
    assert all(Path(result["path"]).is_file() for result in first["results"])
    for payload in first, second:
        for item in payload["results"]:
            data = Path(item["path"]).read_bytes()
            assert (item["size"], item["sha256"]) == (
                len(data),
                hashlib.sha256(data).hexdigest(),
            )
    assert len(transport.requests) == count
    assert not any("fig1" in url for url in transport.requests)
    state.close()
    assert not Path(first["results"][0]["path"]).exists()


def test_unknown_url_does_not_download_and_partial_failure_keeps_successes():
    state = asset_state()
    transport = ImageTransport(fail={"https://example.test/math-2.gif"})
    with runtime(transport) as context:
        result = assets.fetch_selected_assets(state, kind="formula", runtime=context)
        unknown = assets.fetch_selected_assets(
            state, urls=["https://unrelated.test/image.png"], runtime=context
        )
    assert result["status"] == "partial"
    assert [item["status"] for item in result["results"]] == ["ok", "ok", "failed"]
    assert result["results"][2]["failures"][0]["status"] == 404
    assert unknown["results"][0]["reason"] == "asset_not_found"
    assert all(
        "unrelated" not in url and "fig1" not in url for url in transport.requests
    )


def test_generic_image_denial_keeps_http_diagnostics():
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response

    url = "https://example.test/fig1.png"
    transport = FixtureHtmlTransport(
        {url: http_response(url, b"Denied", "text/html", status_code=403)}
    )
    with runtime(transport) as context:
        result = assets.fetch_selected_assets(
            asset_state(), kind="figure", runtime=context
        )
    (failure,) = result["results"][0]["failures"]
    assert failure["status"] == 403
    assert failure["final_fetcher"] == "direct_http"
    assert [a["stage"] for a in failure["recovery_attempts"]] == ["direct"]


def test_query_discovers_images_once_without_fetching_full_paper(monkeypatch):
    import paper_fetch.service as service

    monkeypatch.setattr(
        service, "fetch_paper", lambda *a, **kw: pytest.fail("full paper fetch")
    )
    from types import SimpleNamespace

    monkeypatch.setattr(
        service,
        "resolve_paper",
        lambda *a, **kw: SimpleNamespace(
            doi=None, provider_hint="", landing_url=SOURCE, title=""
        ),
    )
    transport = ImageTransport()
    with runtime(transport) as context:
        state = assets.context_from_query(SOURCE, context)
        result = assets.fetch_selected_assets(
            state, urls=["https://example.test/math-1.gif"], runtime=context
        )
    assert result["status"] == "ok"
    assert transport.requests == [SOURCE, "https://example.test/math-1.gif"]


def test_missing_source_retains_actionable_failure():
    with (
        runtime(ImageTransport()) as context,
        pytest.raises(Exception, match="source URL") as error,
    ):
        assets._load_source(assets.AssetContext(None, "", ""), context)
    assert error.value.code == "asset_index_unavailable"


def test_archive_survives_handle_cleanup_and_overwrite_is_explicit(tmp_path):
    state = asset_state()
    formula = next(a for a in state.assets if a["kind"] == "formula")
    with runtime(ImageTransport()) as context:
        result = assets.fetch_selected_assets(
            state,
            asset_ids=[formula["asset_id"]],
            output_dir=str(tmp_path),
            runtime=context,
        )
        path = Path(result["results"][0]["path"])
        path.write_bytes(b"existing")
        refused = assets.fetch_selected_assets(
            state,
            asset_ids=[formula["asset_id"]],
            output_dir=str(tmp_path),
            runtime=context,
        )
        assert refused["results"][0]["reason"] == "output_exists"
        assert path.read_bytes() == b"existing"
        replaced = assets.fetch_selected_assets(
            state,
            asset_ids=[formula["asset_id"]],
            output_dir=str(tmp_path),
            overwrite=True,
            runtime=context,
        )
    state.close()
    assert path.is_file() and path.read_bytes().startswith(b"GIF")
    assert replaced["results"][0]["path"] == str(path)


@pytest.mark.parametrize("complete", [True, False])
def test_context_from_manifest_reads_acceptance_identity_doi(tmp_path, complete):
    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.manifest import build_manifest_record
    from paper_fetch.manifest_writer import write_manifest_record

    envelope = sample_envelope(modes={"article", "markdown"}, doi="10.1000/example")
    envelope.__dict__["_asset_context"] = asset_state()
    envelope.__dict__["_asset_context"].provider = "elsevier"
    delivery_dir = tmp_path / "delivery"
    artifacts = save_reading_artifacts(delivery_dir, envelope=envelope)
    record = build_manifest_record(
        tool_version="8.0.0",
        index=1,
        attempt=1,
        query="10.1000/example",
        request_parameters={},
        asset_profile="none",
        envelope=envelope,
        output_artifacts=artifacts,
    )
    manifest_path = write_manifest_record(delivery_dir / "manifest.json", record)
    index_path = delivery_dir / "objects.json"
    index = json.loads(index_path.read_text())
    index["discovery_complete"] = complete
    from paper_fetch.models.objects import descriptors

    # A source locator change must invalidate the saved digest.
    index["objects"][0]["representations"][0]["source_locator"]["source_url"] = SOURCE
    index_path.write_text(json.dumps(index))
    with pytest.raises(ValueError, match="verification failed"):
        assets.context_from_manifest(manifest_path)
    from paper_fetch.manifest import (
        ManifestBuilderDependencies,
        snapshot_output_artifact,
    )

    record = record.model_copy(
        update={
            "output_artifacts": tuple(
                snapshot_output_artifact(
                    spec,
                    completed_at=record.completed_at,
                    deps=ManifestBuilderDependencies(),
                    archive_root=delivery_dir,
                )
                for spec in artifacts
            )
        }
    )
    write_manifest_record(manifest_path, record)
    restored = assets.context_from_manifest(manifest_path)
    assert restored.assets == list(descriptors(index))
    assert restored.doi == "10.1000/example"
    assert restored.source_url == SOURCE
    assert len(restored.assets) == 4
    transport = ImageTransport()
    with runtime(transport) as context:
        for selector in ({"asset_ids": ["unknown"]}, {"kind": "table"}):
            result = assets.fetch_selected_assets(
                restored, runtime=context, output_dir=str(tmp_path), **selector
            )
            assert result["discovery_complete"] is complete
            assert result["status"] == "error"
            assert result["results"] == [
                {
                    "selector": selector.get("kind", "unknown"),
                    "status": "failed",
                    "reason": "asset_not_found",
                }
            ]
    assert not transport.requests


def test_default_none_captures_index_without_download(monkeypatch):
    from paper_fetch.providers._result import assemble_provider_result
    from paper_fetch.providers.base import (
        PreparedFetchResultPayload,
        ProviderClient,
        RawFulltextPayload,
    )
    from tests.support.fetch_fixtures import sample_article

    article = sample_article()
    content = ProviderContent(
        route_kind="html",
        source_url=SOURCE,
        content_type="text/html",
        body=HTML,
        browser_context_seed={"browser_cookies": [{"value": "secret"}]},
    )
    client = ProviderClient()
    client.name = "plos"
    client.transport = ImageTransport()
    client.env = {}
    monkeypatch.setattr(
        client,
        "prepare_fetch_result_payload",
        lambda *a, **kw: PreparedFetchResultPayload(
            raw_payload=RawFulltextPayload(provider="test", content=content),
            provisional_article=article,
        ),
    )
    monkeypatch.setattr(
        client,
        "maybe_recover_fetch_result_payload",
        lambda doi, metadata, prepared, **kw: prepared,
    )
    monkeypatch.setattr(client, "ensure_html_markdown", lambda raw, *a, **kw: raw)
    monkeypatch.setattr(
        client, "validate_raw_payload_identity", lambda doi, metadata, raw: raw
    )
    monkeypatch.setattr(
        client,
        "download_related_assets",
        lambda *a, **kw: pytest.fail("unrequested download"),
    )
    with runtime(ImageTransport()) as context:
        result = assemble_provider_result(
            client,
            article.doi,
            asdict(article.metadata),
            None,
            asset_profile="none",
            context=context,
        )
    assert len(result.article.diagnostics["object_index"]) == 4
    assert "secret" not in result.article.to_json()


def test_source_recovery_uses_serializable_seed_without_public_credentials(monkeypatch):
    from types import SimpleNamespace

    class Blocked(ImageTransport):
        def request(self, method, url, **kwargs):
            self.requests.append(url)
            return {
                "status_code": 403,
                "url": url,
                "headers": {"content-type": "text/html"},
                "body": b"<title>challenge</title>",
            }

    state = assets.AssetContext(
        None,
        "wiley",
        SOURCE,
        browser_context_seed={"browser_cookies": [{"value": "secret"}]},
    )
    calls = []
    monkeypatch.setattr(
        browser_api, "load_runtime_config", lambda *a, **kw: "runtime-config"
    )

    def recover(urls, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            html=HTML.decode(),
            final_url=SOURCE,
            browser_context_seed={"browser_cookies": [{"value": "restored-secret"}]},
        )

    monkeypatch.setattr(browser_api, "fetch_html_with_browser", recover)
    with runtime(Blocked()) as context:
        assets._load_source(state, context)
    assert calls[0]["browser_context_seed"]["browser_cookies"][0]["value"] == "secret"
    assert len(state.assets) == 4
    assert "secret" not in json.dumps(state.assets)
    assert (
        state.browser_context_seed["browser_cookies"][0]["value"] == "restored-secret"
    )


def test_batch_matches_ids_and_only_unique_legacy_urls(monkeypatch, tmp_path):
    shared = "https://example.test/shared"
    local_file = tmp_path / "local.gif"
    local_file.write_bytes(b"local")
    state = assets.AssetContext(
        None,
        "",
        SOURCE,
        discovery_complete=True,
        assets=[
            {
                "kind": "figure",
                "asset_id": key,
                "url": f"{SOURCE}/{key}.gif",
                "preview_url": shared,
                "body_positions": [{"line": line, "column": 1}],
            }
            for line, key in enumerate(
                ("first", "local", "bad", "legacy", "ambiguous"), 1
            )
        ],
    )
    state.assets[1]["path"] = str(local_file)

    def download(_state, selected, directory, _runtime):
        assert [asset["asset_id"] for asset in selected] == [
            "first",
            "bad",
            "legacy",
            "ambiguous",
        ]
        path = directory / "download.gif"
        path.write_bytes(b"download")
        return {
            "assets": [
                {"url": shared, "path": str(path)},
                {
                    "source_url": selected[2]["url"],
                    "preview_url": shared,
                    "path": str(path),
                },
                {
                    "asset_id": "first",
                    "download_url": selected[0]["url"],
                    "path": str(path),
                    "body_positions": [],
                },
            ],
            "asset_failures": [{"asset_id": "bad", "reason": "HTTP 404"}],
        }

    monkeypatch.setattr(assets, "_download_selected", download)
    urls = [item["url"] for item in state.assets]
    with runtime(ImageTransport()) as context:
        result = assets.fetch_selected_assets(
            state, urls=[*urls, urls[0]], runtime=context
        )
    assert result["status"] == "partial"
    assert [r["asset_id"] for r in result["results"]] == [
        "first",
        "local",
        "bad",
        "legacy",
        "ambiguous",
    ]
    assert [r["status"] for r in result["results"]] == [
        "ok",
        "ok",
        "failed",
        "ok",
        "failed",
    ]
    assert [r["body_positions"][0]["line"] for r in result["results"]] == [
        1,
        2,
        3,
        4,
        5,
    ]
    assert result["results"][2]["failures"] == [
        {"asset_id": "bad", "reason": "HTTP 404"}
    ]
    assert result["results"][4]["failures"] == []


@pytest.mark.parametrize("observed", ["10.1175/jcli4288.1", "10.1175/other", ""])
def test_ams_doi_uses_metadata_and_authorized_https_candidates(monkeypatch, observed):
    from dataclasses import replace
    from types import SimpleNamespace

    from paper_fetch import auth, service
    from paper_fetch.providers.ams import AmsClient
    from paper_fetch.providers.base import ProviderFailure
    from paper_fetch.workflow import metadata
    from tests.support._paper_fetch_support import FixtureHtmlTransport

    doi = "10.1175/jcli4288.1"
    url = "https://journals.ametsoc.org/view/journals/clim/20/20/jcli4288.1.xml"
    transport = FixtureHtmlTransport({})
    client = AmsClient(transport, {})
    checks = []
    monkeypatch.setattr(
        auth, "require_ams_auth", lambda env, provider: checks.append(provider)
    )
    monkeypatch.setattr(
        service,
        "resolve_paper",
        lambda *a, **kw: SimpleNamespace(
            provider_hint="ams", doi=doi, landing_url=None, title=None
        ),
    )
    monkeypatch.setattr(
        metadata,
        "fetch_metadata_for_resolved_query",
        lambda *a, **kw: (
            {"doi": doi, "landing_page_url": url.replace("https:", "http:")},
            None,
            [],
        ),
    )

    def fetch(candidates, **kwargs):
        assert checks == ["ams"] and candidates == [url]
        return SimpleNamespace(
            final_url=url,
            response_status=200,
            browser_context_seed={},
            html=(
                f'<meta name="citation_doi" content="{observed}">'
                '<article id="articleBody"><figure id="f1"><img src="/view/f1.jpg" alt="Fig. 1."></figure></article>'
            ),
        )

    client.deps = replace(
        client.deps,
        load_runtime_config=lambda *a, **kw: object(),
        ensure_runtime_ready=lambda config: None,
        fetch_html_with_browser=fetch,
    )
    with RuntimeContext(
        env={}, transport=transport, clients={"ams": client}
    ) as context:
        if observed == doi:
            state = assets.context_from_query(doi, context)
            assert state.source_url == url
            assert [a["url"] for a in state.assets] == [
                "https://journals.ametsoc.org/view/f1.jpg"
            ]
        else:
            with pytest.raises(ProviderFailure, match="identity|DOI|match"):
                assets.context_from_query(doi, context)
    assert not transport.calls


def test_image_index_preserves_failures_by_object(tmp_path):
    from paper_fetch.delivery.receipts import save_reading_artifacts
    from tests.support._paper_fetch_support import build_envelope, sample_article

    article = sample_article()
    url = SOURCE + "/same.png"
    reasons = ["timeout", "asset_file_limit_exceeded", "resource_missing"]
    content = ProviderContent(
        route_kind="html",
        source_url=SOURCE,
        content_type="text/html",
        body=b"",
        extracted_assets=[
            dict(kind="figure", url=url, anchor_key=str(i)) for i in range(3)
        ],
    )
    failures = [
        dict(kind="figure", source_url=url, anchor_key=str(i), reason=reason)
        for i, reason in enumerate(reasons)
    ]
    with RuntimeContext(env={}) as context:
        assets.capture_asset_context(
            article,
            content,
            provider="pnas",
            client=None,
            context=context,
            asset_failures=failures,
        )
        save_reading_artifacts(
            tmp_path, envelope=build_envelope(article), output_dir=tmp_path
        )
    from paper_fetch.models.objects import descriptors

    entries = descriptors(json.loads((tmp_path / "objects.json").read_text()))
    assert [a["failures"] for a in entries] == [[failure] for failure in failures]


@pytest.mark.parametrize(
    ("representation", "route"), [("html", "assets"), ("xml", "object_assets")]
)
def test_elsevier_targeted_assets_keep_source_route(
    monkeypatch, tmp_path, representation, route
):
    from unittest.mock import Mock

    from paper_fetch.providers import _elsevier_assets
    from paper_fetch.providers.elsevier import ElsevierClient
    from tests.support._browser_workflow_deps import install_browser_workflow_deps

    client = ElsevierClient(None, {"ELSEVIER_API_KEY": "test"})
    download = Mock(return_value={"assets": [], "asset_failures": []})
    install_browser_workflow_deps(
        client, ensure_runtime_ready=Mock(), download_assets=download
    )
    monkeypatch.setattr(_elsevier_assets, "download_assets", download)
    state = assets.AssetContext(
        "10.1016/example", "elsevier", SOURCE, route_kind=representation
    )
    url = (
        "https://ars.els-cdn.com/content/image/example.jpg"
        if representation == "html"
        else "https://api.elsevier.com/content/object/example"
    )
    selected = [{"kind": "figure", "url": url}]
    with RuntimeContext(env={}, clients={"elsevier": client}) as context:
        assets._download_selected(state, selected, tmp_path, context)
    (args,) = (call.kwargs for call in download.call_args_list if call.kwargs["assets"])
    assert args["options"].route_name == route
    assert args["assets"][0]["download_url"] == url
    assert "download_url" not in selected[0]


def test_structural_table_and_shared_source_objects_do_not_collapse():
    source = ProviderContent(
        route_kind="html",
        source_url=SOURCE,
        content_type="text/html",
        body=b"<article><table id='t1'><caption>Numbers</caption><tr><td>42</td></tr></table></article>",
    )
    [table] = assets.discover_content_images(source, provider="")
    assert table["kind"] == "table" and table["no_binary_required"]
    state = assets.AssetContext(
        "10.1234/paper", "", SOURCE, assets=[table], discovery_complete=True
    )
    with runtime(ImageTransport()) as context:
        result = assets.fetch_selected_assets(state, kind="table", runtime=context)
    assert result["results"][0]["status"] == "no_binary_required"
    images = assets.image_index([{"kind": "figure", "url": SOURCE + "/common.png"}] * 2)
    assert len({i["asset_id"] for i in images}) == 2


def test_figure_viewer_requires_object_media_not_page_chrome():
    from paper_fetch.extraction.html.assets.figures import (
        extract_full_size_figure_image_url,
    )

    page = "https://journal.test/article/figures/3"
    asset = {"figure_page_url": page, "url": "https://cdn.test/a.png"}
    html = '<meta property="og:image" content="/logo.svg"><header><img src="/logo.svg"></header>'
    assert extract_full_size_figure_image_url(html, page, asset=asset) is None
    html += '<figure><img src="/a.png"><img src="/b.png"></figure>'
    assert (
        extract_full_size_figure_image_url(html, page[:-1] + "4", asset=asset) is None
    )
    for name in ("a", "b"):
        panel = dict(asset, parent_role="panel", url=f"https://journal.test/{name}.png")
        assert (
            extract_full_size_figure_image_url(html, page, asset=panel)
            == f"https://journal.test/{name}.png"
        )


def test_viewer_ignores_unrelated_unique_candidate_and_conflicting_owner():
    from paper_fetch.extraction.html.assets.figures import (
        extract_full_size_figure_image_url,
    )

    page = "https://journal.test/figures/3"
    asset = dict(
        figure_page_url=page, dom_id="fig3", url="https://journal.test/preview/fig3.jpg"
    )
    assert (
        extract_full_size_figure_image_url(
            '<figure id="fig3"><img src="/preview/fig3.jpg"></figure>',
            page,
            asset=dict(asset, preview_url=asset["url"]),
        )
        is None
    )
    for html in (
        '<figure><img src="/wrong.jpg"></figure>',
        '<figure><img src="/other-article/fig3.jpg"></figure>',
        '<figure id="fig2"><img src="/fig3.jpg"></figure>',
        '<figure data-id="fig4"><img src="/fig3.jpg"></figure>',
        '<figure id="fig3"><img src="/a.jpg"><img src="/b.jpg"></figure>',
    ):
        assert extract_full_size_figure_image_url(html, page, asset=asset) is None


@pytest.mark.parametrize(
    "page,expected,other,dom",
    [
        (
            "https://www.pnas.org/doi/figure/10.1073/pnas.123/fig01",
            "https://www.pnas.org/cms/10.1073/pnas.123/asset/1/assets/images/large/pnas.123fig01.jpg",
            "https://www.pnas.org/cms/10.1073/pnas.123/asset/2/assets/images/large/pnas.123fig02.jpg",
            "fig01",
        ),
        (
            "https://royalsocietypublishing.org/view-large/figure/42",
            "https://royal.silverchair-cdn.com/abc/m_rsif2019f2.jpeg",
            "https://royal.silverchair-cdn.com/abc/rsif2019f1.jpeg",
            "f2",
        ),
    ],
)
def test_matching_container_cannot_override_wrong_media(page, expected, other, dom):
    from paper_fetch.extraction.html.assets.figures import (
        extract_full_size_figure_image_url,
    )

    html = f'<figure id="{dom}"><img src="{other}"></figure>'
    for url in (expected, other):
        assert (
            extract_full_size_figure_image_url(
                html, page, asset=dict(figure_page_url=page, dom_id=dom, url=url)
            )
            is None
        )


def test_signature_and_rendition_changes_keep_the_article_directory():
    from paper_fetch.extraction.html.assets.media import (
        image_binding,
        image_tier,
        same_media,
    )

    old = (
        "https://oup.silverchair-cdn.com/oup/abc/m_paperf1.jpeg?Signature=old&Expires=1"
    )
    new = "https://oup.silverchair-cdn.com/oup/abc/paperf1.png?Expires=2&Signature=new"
    assert same_media(old, new)
    assert not same_media(old, new.replace("/abc/", "/xyz/"))
    assert image_tier({}, new, new) == "unknown"
    assert image_tier({"full_size_url": new}, new, old) == "preview"
    assert image_binding(dict(url=new, path="file.png")) == "ambiguous"
    assert image_binding(dict(url=old, download_url=new, source_url=new)) == "verified"


@pytest.mark.parametrize("wrong", ["anchor", "url", "rejected"])
def test_fetch_assets_does_not_publish_an_unbound_result(tmp_path, monkeypatch, wrong):
    url = SOURCE + "/figure.png"
    state = assets.AssetContext(
        None,
        "",
        SOURCE,
        assets=[dict(kind="figure", url=url, anchor_key="f1", asset_id="a")],
        discovery_complete=True,
    )

    def download(_state, selected, directory, _runtime):
        file = directory / "wrong.png"
        file.write_bytes(b"wrong")
        item = dict(selected[0], download_url=url, path=str(file))
        item.update(
            {
                "anchor": dict(anchor_key="f2"),
                "url": dict(download_url=SOURCE + "/header.svg"),
                "rejected": dict(binding_status="rejected"),
            }[wrong]
        )
        return {"assets": [item]}

    monkeypatch.setattr(assets, "_download_selected", download)
    with runtime(ImageTransport()) as context:
        result = assets.fetch_selected_assets(
            state, asset_ids=["a"], runtime=context, output_dir=tmp_path
        )
    assert result["results"][0]["reason"] == "object_binding_unverified"
    assert not list(tmp_path.rglob("*.png"))


def test_mdpi_cdn_preserves_media_when_timestamp_gets_an_empty_value():
    from paper_fetch.extraction.html.assets.media import same_media

    path = "/mathematics/mathematics-11-00657/article_deploy/html/images/mathematics-11-00657-g002.png"
    cdn = f"https://pub.mdpi-res.com{path}?1675768948"
    assert same_media(cdn, cdn + "=")
    assert same_media("https://www.mdpi.com" + path, cdn + "=")
    assert not same_media(cdn, cdn.replace("g002", "g003") + "=")
    assert not same_media(cdn, cdn + "&id=other")

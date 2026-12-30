"""Archived publisher inventories, simulated file responses, real local delivery."""

import hashlib
import json
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urljoin

import pytest
from bs4 import BeautifulSoup

from paper_fetch.artifacts import ArtifactStore
from paper_fetch.delivery.receipts import save_reading_artifacts
from paper_fetch.extraction.html.assets import SUPPLEMENTARY_KIND, download_assets
from paper_fetch.models.codec import envelope_from_payload
from paper_fetch.provider_catalog import (
    PROVIDER_CATALOG,
    provider_supports_supplementary,
    sources_by_provider,
)
from paper_fetch.providers import _ieee_metadata
from paper_fetch.providers._article_markdown_jats import parse_jats_xml
from paper_fetch.providers._arxiv_ancillary import discover_arxiv_ancillary_assets
from paper_fetch.providers._elsevier_xml import extract_elsevier_xml_identity
from paper_fetch.providers._frontiers_assets import (
    _normalize_frontiers_extracted_assets,
)
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.copernicus import parse_copernicus_xml
from paper_fetch.providers.supplementary import (
    _ieee_index,
    attached_supplementary,
    finish_attached_supplementary,
    inspect_springer_landing,
    parse_html_metadata,
    supplementary_result_from_index,
)
from paper_fetch.runtime import RuntimeContext
from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance
from tests.golden_criteria import (
    golden_criteria_asset,
    golden_criteria_manifest,
    golden_criteria_sample_for_doi,
)
from tests.support._paper_fetch_support import (
    FixtureHtmlTransport,
    build_envelope,
    http_response,
    sample_article,
)
from tests.support.acquired_publisher_inputs import (
    _record,
    _response,
    capture_url_identity,
)

ROWS = [
    (r["provider"], r["doi"])
    for s in golden_criteria_manifest()["samples"].values()
    if (r := s.get("asset_collection")) and r["include_supplementary"]
]
ROWS += [
    ("iop", "10.1088/1748-9326/ab7d02"),
    ("rsc", "10.1039/d5gc03562g"),
    ("cambridge", "10.1017/s030500092400045x"),
    ("arxiv", "10.48550/arxiv.0811.2625v2"),
    ("frontiers", "10.3389/fmars.2023.1101972"),
]
ROOT = Path("tests/fixtures/golden_criteria")
PAYLOAD = b"simulated attachment bytes\n" * 256


def test_inventory_scope_follows_capabilities():
    assert {p for p, _ in ROWS} == {
        p for p in PROVIDER_CATALOG if provider_supports_supplementary(p)
    }


def _replay(client, doi, context, output, monkeypatch):
    provider = client.name
    sample = golden_criteria_sample_for_doi(doi)
    row = sample.get("asset_collection", {})
    source = row.get("source_url") or sample["source_url"]
    folder = ROOT / doi.replace("/", "_")
    transport = context.transport
    metadata = {"doi": doi}
    xml = provider in {"frontiers", "elsevier", "plos", "copernicus"}
    raw = RawFulltextPayload(
        provider,
        ProviderContent(
            route_kind="xml" if xml else "html",
            source_url=source,
            content_type="text/xml" if xml else "text/html",
            body=b"",
        ),
    )
    expected = [
        t["download_url"]
        for t in row.get("targets", [])
        if t["asset"]["kind"] == "supplementary"
    ]
    if provider == "arxiv":
        arxiv_id = "0811.2625v2"
        source = f"https://arxiv.org/abs/{arxiv_id}"
        detail = f"https://arxiv.org/src/{arxiv_id}/anc"
        for url, name in [(source, "abstract"), (detail, "ancillary")]:
            transport.responses[url] = http_response(
                url,
                (folder / f"acquisition/{name}-page.html").read_bytes(),
                "text/html",
            )
        _, discovery = discover_arxiv_ancillary_assets(
            transport, arxiv_id, user_agent="offline", context=context
        )
        raw.content.diagnostics["arxiv_ancillary"] = discovery
        expected = [
            detail + "/solve-sparse-opt-check-small." + ext for ext in ("nb", "pdf")
        ]
    elif provider == "ieee":
        landing = (folder / "landing.html").read_text()
        url = "https://ieeexplore.ieee.org/document/11417163/"
        multimedia = client._multimedia_url("11417163")
        transport.responses[multimedia] = http_response(
            multimedia, (folder / "multimedia.json").read_bytes(), "application/json"
        )
        attempt = _ieee_metadata.IeeeLandingAttempt(
            doi,
            url,
            url,
            landing,
            metadata,
            "11417163",
            _ieee_metadata._parse_landing_metadata(landing),
        )
        index = _ieee_index(client, doi, metadata, context, attempt)
        context.set_session_cache(("ieee-supplementary", doi), index, copy_value=False)
    else:
        path = (
            Path(row["source_input"])
            if expected
            else golden_criteria_asset(doi, "original.xml" if xml else "original.html")
        )
        body = path.read_bytes()
        raw.content = replace(raw.content, body=body)
        if provider == "springer":
            landing = SimpleNamespace(
                html_text=body.decode(),
                final_url=source,
                status_code=200,
                headers={},
                metadata=parse_html_metadata(body.decode(), source),
            )
            result = supplementary_result_from_index(
                inspect_springer_landing(client, metadata, landing, context)
            )
            # Four extended-data images have their own body byte replay.
            assert len([a for a in result.assets if a["kind"] == "figure"]) == 4
            result.assets = [a for a in result.assets if a["kind"] == "supplementary"]
            result.operation = "download"
            return raw, result, expected
        if xml:
            if provider == "elsevier":
                raw.content = replace(
                    raw.content, merged_metadata=extract_elsevier_xml_identity(body)
                )
            else:
                parser = (
                    parse_copernicus_xml if provider == "copernicus" else parse_jats_xml
                )
                parsed = parser(body, source_url=source, base_metadata=metadata)
                assets = parsed.assets
                if provider == "frontiers":
                    api = "https://www.frontiersin.org/api/v4/articles/1101972/supplemental-data"
                    data = (folder / "acquisition/supplemental-data.json").read_bytes()
                    transport.responses[api] = http_response(
                        api, data, "application/json"
                    )
                    expected = [entry["downloadUrl"] for entry in json.loads(data)]
                    assets, _ = _normalize_frontiers_extracted_assets(
                        assets, doi=doi, landing_url=source
                    )
                raw.content = replace(
                    raw.content,
                    merged_metadata=parsed.metadata,
                    extracted_assets=assets,
                )
            raw = client.validate_raw_payload_identity(doi, metadata, raw)
        if provider == "iop":
            page = (
                folder / "acquisition/network-repair/supplementary-index.html"
            ).read_bytes()
            url = source + "/data"
            expected = [
                urljoin(
                    url,
                    BeautifulSoup(page, "lxml").select_one(
                        "#supplementarydata a#supp1"
                    )["href"],
                )
            ]

            def index_fetch(requested, asset):
                assert requested == url
                return http_response(url, page, "text/html")

            monkeypatch.setattr(
                client,
                "deps",
                replace(
                    client.deps,
                    load_runtime_config=lambda *args, **kwargs: SimpleNamespace(),
                    ensure_runtime_ready=lambda runtime: None,
                    file_fetcher_factory=lambda **kwargs: index_fetch,
                ),
            )
        if provider == "rsc":
            expected = [
                "https://pubs.rsc.org/gc/article-supplement/894100/pdf/d5gc03562g1_suppl/"
            ]
        if provider == "cambridge":
            expected = [
                link["href"]
                for link in BeautifulSoup(body, "lxml").select(
                    "#supplementary-materials-tab a[download]"
                )
            ]
    result = attached_supplementary(client, doi, metadata, raw, output, context)
    return raw, result, expected


@pytest.mark.parametrize("provider,doi", ROWS, ids=[doi for _, doi in ROWS])
def test_attached_inventory_and_delivery(provider, doi, tmp_path, monkeypatch):
    with RuntimeContext(
        env={},
        transport=FixtureHtmlTransport({}),
        asset_profile="all",
        download_dir=tmp_path,
    ) as context:
        context.artifact_store = ArtifactStore.from_download_dir(tmp_path)
        client = context.get_clients()[provider]
        raw, inventory, expected = _replay(client, doi, context, tmp_path, monkeypatch)
        assert inventory.discovery_complete and inventory.identity_verified, (
            inventory.discovery_failures
        )
        assert expected and len(inventory.assets) == len(expected)
        urls = [
            a.get("download_url")
            or a.get("original_url")
            or a.get("url")
            or a.get("link")
            for a in inventory.assets
        ]
        assert all(
            a["kind"] == "supplementary" and a["section"] == "supplementary"
            for a in inventory.assets
        )

        def identities(values):
            return {capture_url_identity(url, provider=provider) for url in values}

        assert identities(urls) == identities(expected)
        for success in (True, False):
            materials = deepcopy(inventory)
            directory = tmp_path / str(success)
            transport = FixtureHtmlTransport(
                {
                    url: http_response(url, PAYLOAD, "application/octet-stream")
                    for url in (urls if success else urls[1:])
                }
            )
            if provider == "elsevier":
                # AAM-PDF is an archived manuscript object in the provider's all scope.
                # The distinct mmc1 file is the simulated supplementary response.
                targets = golden_criteria_sample_for_doi(doi)["asset_collection"][
                    "targets"
                ]
                manuscript = next(
                    t for t in targets if t["file_role"] == "accepted_manuscript_object"
                )
                if manuscript["download_url"] in transport.responses:
                    record, body = _record(doi, manuscript["record"])
                    transport.responses[manuscript["download_url"]] = _response(
                        record, body
                    )
            downloaded = download_assets(
                SUPPLEMENTARY_KIND,
                transport,
                article_id=doi,
                assets=materials.assets,
                output_dir=directory,
                user_agent="offline",
                asset_profile="all",
            )
            assert len(downloaded["assets"]) == len(urls) - int(not success), (
                downloaded["asset_failures"]
            )
            if provider == "iop":
                from paper_fetch.providers.iop import _redact_iop_supplementary_urls

                downloaded = {
                    k: _redact_iop_supplementary_urls(v) for k, v in downloaded.items()
                }
            finish_attached_supplementary(
                client,
                materials,
                downloaded["assets"],
                downloaded["asset_failures"],
            )
            article = sample_article(doi)
            article.source = next(
                s for s in sources_by_provider()[provider] if not s.endswith("_pdf")
            )
            article.diagnostics["attached_supplementary"] = asdict(materials)
            envelope = envelope_from_payload(build_envelope(article).to_dict())
            assert envelope.supplementary == materials
            report = evaluate_fetch_acceptance(envelope, asset_profile="all")
            assert report.supplementary_goal_satisfied("download") == success, (
                report.asset.supplementary
            )
            save_reading_artifacts(directory, envelope=envelope, output_dir=tmp_path)
            index = (directory / "supplementary.md").read_text()
            diagnostics = json.loads((directory / "diagnostics.json").read_text())[
                "diagnostics"
            ]
            files = diagnostics.get("supplementary_files", [])
            assert len(files) == len(downloaded["assets"])
            for entry in files:
                from urllib.parse import unquote

                path = tmp_path / entry["path"]
                assert path.is_relative_to(directory) and path.relative_to(
                    directory
                ).as_posix() in unquote(index)
                assert entry["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
                assert entry["source_url_sha256"]
            if success:
                (tmp_path / files[0]["path"]).unlink()
                assert not evaluate_fetch_acceptance(
                    envelope, asset_profile="all"
                ).supplementary_goal_satisfied("download")
            else:
                assert diagnostics["supplementary_failures"]


@pytest.mark.parametrize("download", [False, True])
def test_frontiers_empty_api_is_incomplete_for_both_inventories(
    tmp_path, monkeypatch, download
):
    from paper_fetch.workflow.acceptance.supplementary import _summarize_supplementary

    doi = "10.3389/fmars.2023.1101972"
    output = tmp_path if download else None
    transport = FixtureHtmlTransport({})
    with RuntimeContext(env={}, transport=transport, asset_profile="all") as context:
        client = context.get_clients()["frontiers"]
        raw, original, expected = _replay(client, doi, context, output, monkeypatch)
        metadata = {"doi": doi, "landing_page_url": raw.content.source_url}
        xml = next(
            route.xml_url
            for route in client.route_candidates(doi, metadata, discover_landing=False)
            if route.xml_url
        )
        transport.responses[xml] = http_response(xml, raw.content.body, "text/xml")
        standalone, _ = client.fetch_supplementary(doi, metadata, None, context=context)
        for index in (original, standalone):
            assert index.discovery_complete
            assert [asset["download_url"] for asset in index.assets] == expected
        api = "https://www.frontiersin.org/api/v4/articles/1101972/supplemental-data"
        transport.responses[api] = http_response(api, b"[]", "application/json")
        attached = attached_supplementary(client, doi, metadata, raw, output, context)
        finish_attached_supplementary(client, attached, [], [])
        standalone, _ = client.fetch_supplementary(
            doi, metadata, output, context=context
        )
        for index in (attached, standalone):
            assert index.discovery_status == "incomplete"
            assert not index.discovery_complete and not index.asset_failures
            assert index.operation == ("download" if download else "index")
            assert len(index.discovery_failures) == len(index.assets) == len(expected)
            for failure, asset in zip(
                index.discovery_failures, index.assets, strict=True
            ):
                assert failure["reason"] == "supplementary_url_unresolved"
                assert failure["source_href"] == asset["source_href"]
                assert failure["message"] == asset["not_archived_reason"]
            assert not _summarize_supplementary(index, None).satisfies(allow_empty=True)


@pytest.mark.parametrize(
    "provider,doi",
    [
        (p, d)
        for p, d in ROWS
        if p in {"pnas", "wiley", "annualreviews", "oxfordacademic"}
    ],
)
def test_independent_attachment_nodes_sharing_a_url(
    provider, doi, tmp_path, monkeypatch
):
    from paper_fetch.extraction.html.assets.conversion import _build_supplementary_entry
    from paper_fetch.extraction.html.assets.identity import (
        html_asset_identity_key as key,
    )
    from paper_fetch.extraction.html.assets.state import AssetFetchResponse
    from paper_fetch.providers.supplementary import fetch_provider_supplementary

    dest = tmp_path

    def archive(rows):
        return [
            _build_supplementary_entry(
                asset=a,
                response=AssetFetchResponse(),
                source_url=key(a),
                final_url=key(a),
                saved_path=f"{i}.pdf",
                content_type="application/pdf",
            )
            for i, a in enumerate(rows)
        ]

    def fields(rows):
        return [
            (a.get("anchor_key"), a.get("heading"), a.get("caption") or "")
            for a in rows
            if key(a) == url
        ]

    with RuntimeContext(
        env={}, transport=FixtureHtmlTransport({}), asset_profile="all"
    ) as ctx:
        client = ctx.get_clients()[provider]
        raw, inv, expected = _replay(client, doi, ctx, None, monkeypatch)
        original = inv.assets[0]
        url = key(original)
        html = BeautifulSoup(raw.content.body, "lxml")
        anchor = html.find("a", href=original["source_href"])
        dup = deepcopy(anchor)
        dup.string = "Repeated file, independent role"
        dup["id"] = "second-reference"
        anchor.insert_after(dup)
        raw.content = replace(
            raw.content,
            body=str(html).encode(),
            content_type="text/html; charset=utf-8",
        )
        result = attached_supplementary(client, doi, {"doi": doi}, raw, dest, ctx)
        before = fields(result.assets)
        finish_attached_supplementary(client, result, archive(result.assets), [])
        monkeypatch.setattr(
            "paper_fetch.providers.supplementary._fetch_browser_index",
            lambda *args, **kwargs: SimpleNamespace(
                html=str(html),
                final_url=raw.content.source_url,
                browser_context_seed=None,
            ),
        )
        if provider == "oxfordacademic":
            ctx.transport.responses[f"https://doi.org/{doi}"] = http_response(
                raw.content.source_url, raw.content.body, "text/html; charset=utf-8"
            )
            monkeypatch.setattr(
                type(client),
                "download_related_assets",
                lambda self, doi, meta, raw, *args, **kw: {
                    "assets": archive(raw.content.extracted_assets),
                    "asset_failures": [],
                },
            )
        else:
            monkeypatch.setattr(
                type(client),
                "_download_browser_backed_related_assets",
                lambda *args, assets, **kwargs: {
                    "assets": archive(assets),
                    "asset_failures": [],
                },
            )
        standalone, _ = fetch_provider_supplementary(
            client, doi, {"doi": doi}, dest, context=ctx
        )
        for mode, final in [("attached", result), ("standalone", standalone)]:
            after = fields(final.assets)
            paths = [a.get("path") for a in final.assets if key(a) == url]
            assert len({item[0] for item in before}) == 2
            assert after == before, mode
            assert len(paths) == 2 and all(paths)

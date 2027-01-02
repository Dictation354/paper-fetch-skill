"""Archived publisher inventories, simulated file responses, real local delivery."""

import hashlib
import json
import mimetypes
from copy import deepcopy
from dataclasses import asdict, replace
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urljoin, urlsplit
from zipfile import ZipFile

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
from paper_fetch.providers._ieee_supplementary import _ieee_index
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.copernicus import parse_copernicus_xml
from paper_fetch.providers.supplementary import (
    attached_supplementary,
    fetch_provider_supplementary,
    finish_attached_supplementary,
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
    build_pdf_bytes,
    http_response,
    sample_article,
)
from tests.support.acquired_publisher_inputs import (
    capture_records,
    capture_url_identity,
    captured_body,
)

ROWS = [
    (r["provider"], r["doi"])
    for s in golden_criteria_manifest()["samples"].values()
    if (r := s.get("asset_collection")) and r["include_supplementary"]
]
ROWS += [
    ("innovation", "10.59717/j.xinn-geo.2026.100215"),
    ("iop", "10.1088/1748-9326/ab7d02"),
    ("rsc", "10.1039/d5gc03562g"),
    ("cambridge", "10.1017/s030500092400045x"),
    ("arxiv", "10.48550/arxiv.0811.2625v2"),
    ("frontiers", "10.3389/fmars.2023.1101972"),
]
ROOT = Path("tests/fixtures/golden_criteria")


def _simulated_response(asset, url):
    """Exercise physical verification with typed files, including publisher filenames."""
    name = asset.get("filename_hint") or urlsplit(url).path
    suffix = Path(name).suffix.lower()
    if suffix in {".docx", ".xlsx", ".zip"}:
        content = BytesIO()
        member = {
            ".docx": "word/document.xml",
            ".xlsx": "xl/workbook.xml",
            ".zip": "data.csv",
        }[suffix]
        with ZipFile(content, "w") as archive:
            if suffix != ".zip":
                archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr(
                member,
                "value\n12\n" if suffix == ".zip" else "<document>sample</document>",
            )
        body = content.getvalue()
    elif suffix == ".csv":
        body = b"t,value\n1,12\n"
    elif suffix == ".mpg":
        body = bytes.fromhex("000001b316012013ffffe018000001b7")
    elif suffix == ".nb":
        body = b'(* Content-type: application/vnd.wolfram.mathematica *)\nNotebook[{Cell["Sample","Text"]}]'
    else:
        body = build_pdf_bytes(["Simulated supplementary file"])
        suffix = ".pdf"
    return http_response(url, body, mimetypes.guess_type("sample" + suffix)[0])


def test_inventory_scope_follows_capabilities():
    assert {p for p, _ in ROWS} == {
        p for p in PROVIDER_CATALOG if provider_supports_supplementary(p)
    }


def _pnas_pdf_index(client, doi, landing, context, monkeypatch):
    # The historical PNAS HTML is a subscription landing page, not the paper.
    sample = golden_criteria_sample_for_doi(doi)
    monkeypatch.setattr(
        "paper_fetch.providers.supplementary._fetch_browser_index",
        lambda *args, **kwargs: SimpleNamespace(
            html=landing.body.decode(),
            final_url=landing.source_url,
            browser_context_seed=None,
        ),
    )
    paper = RawFulltextPayload(
        client.name,
        ProviderContent(
            route_kind=sample["route_kind"],
            source_url=sample["source_url"],
            content_type=sample["content_type"],
            body=Path(sample["source_selection"]["source"]).read_bytes(),
        ),
    )
    index = attached_supplementary(client, doi, {"doi": doi}, paper, None, context)
    index.operation = "download"
    return index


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
        and t["file_role"] != "accepted_manuscript_object"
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
        raw.content = replace(
            raw.content,
            route_kind="pdf_fallback",
            content_type="application/pdf",
            body=(folder / "original.pdf").read_bytes(),
        )
        raw.content.diagnostics["arxiv_ancillary"] = discovery
        expected = [
            detail + "/solve-sparse-opt-check-small." + ext for ext in ("nb", "pdf")
        ]
    elif provider == "innovation":
        from paper_fetch.source_snapshot import SourceSnapshotBundle

        landing, post = capture_records(doi)
        resources = {
            entry["resource_id"]: captured_body(doi, entry) for entry in (landing, post)
        }
        raw = client.replay_source(
            SourceSnapshotBundle(
                {
                    "doi": doi,
                    "source_url": source,
                    "parameters": {"body_url": post["final_url"]},
                },
                metadata,
                json.loads(resources["response.json"])["htmlContent"].encode(),
                resources,
            ),
            context,
        )
        raw = client.validate_raw_payload_identity(doi, metadata, raw)
        expected = [
            "https://www.the-innovation.org/data/article/export-supplementary?id=4283",
            "https://www.the-innovation.org/data/article/export-supplementary?id=4292",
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
        from paper_fetch.providers._ieee_html_payload import (
            apply_multimedia,
            build_ieee_html_payload,
        )

        body = (folder / "original.html").read_bytes()
        raw = build_ieee_html_payload(
            provider_name=provider,
            landing_attempt=attempt,
            context=context,
            source_bytes=body,
            html_text=body.decode(),
            source_url=source,
            requested_url=source,
            response_status=200,
            response_headers={"content-type": "text/html"},
            browser_context_seed={},
            reason="Archived IEEE REST response",
        )
        attempt = replace(attempt, source_inputs=raw.content.source_inputs)
        index = _ieee_index(client, doi, metadata, context, attempt)
        apply_multimedia(raw, index.content.extracted_assets)
        context.set_session_cache(("ieee-supplementary", doi), index, copy_value=False)
    else:
        path = (
            Path(row["source_input"])
            if expected
            else golden_criteria_asset(doi, "original.xml" if xml else "original.html")
        )
        body = path.read_bytes()
        raw.content = replace(raw.content, body=body)
        if provider == "pnas":
            return (
                raw,
                _pnas_pdf_index(client, doi, raw.content, context, monkeypatch),
                expected,
            )
        if provider == "springer":
            monkeypatch.setattr(
                client,
                "_fetch_html_response",
                lambda *args, **kwargs: (
                    http_response(source, body, "text/html"),
                    source,
                ),
            )
            result = attached_supplementary(client, doi, metadata, raw, None, context)
            # Four extended-data images have their own body byte replay.
            assert len([a for a in result.assets if a["kind"] == "figure"]) == 4
            result.assets = [a for a in result.assets if a["kind"] == "supplementary"]
            result.operation = "download"
            return raw, result, expected
        if xml:
            if provider == "elsevier":
                identity = extract_elsevier_xml_identity(body)
                client.to_article_model(identity, raw, context=context)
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
                    assets = _normalize_frontiers_extracted_assets(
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
        if not xml:
            raw = client.ensure_html_markdown(raw, metadata, context=context)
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
        assert all(
            a.get("object_id") and a.get("representation_id") for a in inventory.assets
        ), raw.warnings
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
                    url: _simulated_response(asset, url)
                    for index, (url, asset) in enumerate(
                        zip(urls, inventory.assets, strict=True)
                    )
                    if success or index
                }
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
        # This detached XML input has no captured API response. SM1 is a
        # relative filename, even after the first inventory resolved its URL.
        (control,) = [
            a for a in raw.content.extracted_assets if a.get("anchor_key") == "SM1"
        ]
        assert control["source_href"] == "Table_1.docx"
        assert control["archive_state"] == "not_archived"
        assert not control.get("download_url")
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
        assert [item["download_url"] for item in original.assets] == expected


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
            source_inputs=None,
            body_sections=None,
            extracted_assets=[],
            content_type="text/html; charset=utf-8",
        )
        if provider == "pnas":
            result = _pnas_pdf_index(client, doi, raw.content, ctx, monkeypatch)
        else:
            raw = client.ensure_html_markdown(raw, {"doi": doi}, context=ctx)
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
        # The paper result detaches transfer credentials after the attached
        # operation, while the independent endpoint already returns public links.
        result.strip_transfer_credentials()
        if provider == "oxfordacademic":
            from tests.support.silverchair import public_cdn_link

            assert url == anchor["href"]
            url = public_cdn_link(url)
        for mode, final in [("attached", result), ("standalone", standalone)]:
            after = fields(final.assets)
            paths = [a.get("path") for a in final.assets if key(a) == url]
            assert len({item[0] for item in before}) == 2
            assert after == before, mode
            assert len(paths) == 2 and all(paths)

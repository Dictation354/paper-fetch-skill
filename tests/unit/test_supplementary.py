from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

import pytest

from paper_fetch.models.codec import envelope_from_payload
from paper_fetch.providers.base import ProviderClient, ProviderFailure
from paper_fetch.providers.browser_runtime.types import BrowserFetchedHtml
from paper_fetch.providers.browser_workflow.shared import default_browser_workflow_deps
from paper_fetch.providers.plos import PlosClient
from paper_fetch.providers.science import ScienceClient
from paper_fetch.providers.springer import SpringerClient
from paper_fetch.providers.supplementary import _xml_index
from paper_fetch.runtime import RuntimeContext
from paper_fetch.tracing import trace_event
from paper_fetch.workflow import resolution
from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance
from paper_fetch.workflow.rendering import save_markdown_to_disk
from paper_fetch.workflow.types import FetchStrategy, PaperFetchFailure
from tests.support._paper_fetch_support import RecordingTransport
from tests.support.supplementary import DOI, META, URL, XML_URL, envelope, html_page


def response(url, body, content_type="text/html"):
    return {
        "url": url,
        "status_code": 200,
        "headers": {"content-type": content_type},
        "body": body.encode(),
    }


def test_unsupported_provider_does_not_call_body():
    client = ProviderClient()
    with RuntimeContext(env={}) as context:
        with pytest.raises(ProviderFailure, match="does not support") as caught:
            client.fetch_supplementary(DOI, META, None, context=context)
    assert caught.value.code == "not_supported"


def test_jats_abstract_only_index_uses_supplement_nodes_only():
    xml = f'''<article xmlns:xlink="http://www.w3.org/1999/xlink"><front><article-meta><article-id pub-id-type="doi">{DOI}</article-id></article-meta></front><back><supplementary-material xlink:href="{DOI}.s001"><label>S1 Dataset</label></supplementary-material></back></article>'''
    transport = RecordingTransport(
        {("GET", XML_URL): response(XML_URL, xml, "application/xml")}
    )
    client = PlosClient(transport, {})
    raw = _xml_index(client, DOI, META)
    assert len(raw.content.extracted_assets) == 1
    assert raw.content.extracted_assets[0]["download_url"].endswith(
        f"type=supplementary&id={DOI}.s001"
    )


def test_identity_mismatch_stops_before_attachment_download():
    transport = RecordingTransport(
        {("GET", URL): response(URL, html_page("10.1371/other"))}
    )
    client = SpringerClient(transport, {})
    with RuntimeContext(env={}, transport=transport) as context:
        with pytest.raises(ProviderFailure) as caught:
            client.fetch_supplementary(DOI, META, None, context=context)
    assert caught.value.code == "identity_mismatch"
    assert len(transport.calls) == 1


def test_browser_index_ignores_body_and_requests_supplementary_mode():
    deps = default_browser_workflow_deps()
    fetched = BrowserFetchedHtml(
        source_url=URL,
        final_url=URL,
        html=html_page(),
        response_status=200,
        response_headers={},
        title="Attachment contract",
        summary="",
        browser_context_seed={},
    )
    fetcher = mock.Mock(return_value=fetched)
    deps = replace(
        deps,
        load_runtime_config=mock.Mock(return_value=SimpleNamespace()),
        ensure_runtime_ready=mock.Mock(),
        fetch_html_with_browser=fetcher,
    )
    client = ScienceClient(RecordingTransport({}), {}, deps=deps)
    with RuntimeContext(env={}) as context:
        result, acquisition = client.fetch_supplementary(
            DOI, META, None, context=context
        )
    assert len(result.assets) == 1
    assert result.assets[0]["url"].endswith("support.csv")
    assert result.status == "degraded"
    assert fetcher.call_args.kwargs["options"].supplementary_index
    assert not fetcher.call_args.kwargs["readiness"].wait_for_article_body
    assert acquisition.transport == "browser"


@pytest.mark.parametrize(
    "corruption", ["different_object", "different_file", "missing_ids"]
)
def test_shared_material_link_cannot_transfer_an_unrelated_download(corruption):
    from paper_fetch.models.objects import ObjectRegistry
    from paper_fetch.models.schema import SupplementaryResult
    from paper_fetch.providers.supplementary import finish_attached_supplementary

    materials = [
        {
            "kind": "supplementary",
            "heading": f"File {i}",
            "anchor_key": "#download",
            "source_anchor": f"#material-{i}",
            "url": "https://publisher.test/one-file.zip",
        }
        for i in (1, 2)
    ]
    registry = ObjectRegistry(DOI, "science", URL, "html", True)
    registry.declare(materials)
    first, second = materials
    download = dict(second, path="second.zip")
    if corruption == "different_object":
        download["object_id"] = first["object_id"]
    elif corruption == "different_file":
        download["representation_id"] = first["representation_id"]
    else:
        del download["object_id"], download["representation_id"]
    result = SupplementaryResult(assets=materials, operation="download")
    finish_attached_supplementary(
        ScienceClient(RecordingTransport({}), {}),
        result,
        [download],
        [dict(first, reason="timeout")],
    )
    assert all(r["archive_state"] == "not_archived" for r in result.assets)
    assert [f["object_id"] for f in result.asset_failures] == [
        first["object_id"],
        second["object_id"],
    ]
    assert [f["reason"] for f in result.asset_failures] == [
        "timeout",
        "asset_not_archived",
    ]


@pytest.mark.parametrize("profile", ["none", "body", "all"])
def test_supplementary_scope_is_independent_of_body_profile(profile):
    transport = RecordingTransport({("GET", URL): response(URL, html_page())})
    client = SpringerClient(transport, {})
    with RuntimeContext(
        env={}, transport=transport, artifact_mode="none", asset_profile=profile
    ) as context:
        result, _ = client.fetch_supplementary(
            DOI, META, context.artifact_store.asset_download_dir, context=context
        )
    assert result.discovery_complete
    assert len(result.assets) == 1
    assert result.assets[0]["archive_state"] == "not_archived"
    assert not result.assets[0].get("path")


@pytest.mark.parametrize(
    "assets,failures,complete,overall,asset_status,code",
    [
        (
            [{"url": "https://x/s", "path": "/a"}],
            [],
            True,
            "degraded",  # no immutable index or source evidence in this model-only fixture
            "complete",
            None,
        ),
        (
            [{"url": "https://x/s", "path": "/a"}, {"url": "https://x/t"}],
            [{"reason": "no_access"}],
            True,
            "degraded",
            "degraded",
            None,
        ),
        (
            [{"url": "https://x/s"}],
            [{"reason": "no_access"}],
            True,
            "failed",
            "failed",
            "no_access",
        ),
        ([], [], True, "failed", "not_applicable", "no_result"),
        ([{"url": "https://x/s"}], [], True, "degraded", "degraded", None),
        ([], [{"reason": "index_failed"}], False, "failed", "failed", "index_failed"),
    ],
)
def test_supplementary_acceptance(
    tmp_path, assets, failures, complete, overall, asset_status, code
):
    local = tmp_path / "support.csv"
    local.write_text("a,b\n1,2\n")
    assets = [
        {**item, "path": str(local)} if item.get("path") else item for item in assets
    ]
    report = evaluate_fetch_acceptance(
        envelope(assets, failures=failures, complete=complete),
        asset_profile="none",
        requested_outputs={"article", "markdown"},
    )
    assert report.target == "supplementary"
    assert not report.content.requested
    assert report.content.status == "unavailable"
    assert report.overall == overall
    assert report.asset.status == asset_status
    assert report.fetch.code == code
    assert set(report.asset.issue_codes) <= set(report.provenance.warning_codes)
    assert set(report.asset.failure_codes) <= set(report.provenance.failure_codes)
    if any(not asset.get("path") for asset in assets):
        assert "asset_not_archived" in report.provenance.warning_codes


def test_index_save_and_serialization_round_trip(tmp_path):
    asset = tmp_path / "support.csv"
    asset.write_text("a,b\n1,2\n")
    result = envelope(
        [
            {
                "heading": "S1",
                "url": "https://x/s",
                "path": str(asset),
                "downloaded_bytes": asset.stat().st_size,
            }
        ]
    )
    from paper_fetch.workflow.supplementary import render_supplementary_index

    result.markdown = render_supplementary_index(result.supplementary)
    saved = save_markdown_to_disk(result, output_dir=tmp_path)
    assert saved.name.endswith("_supplementary.md")
    assert "S1" in saved.read_text()
    loaded = envelope_from_payload(result.to_dict())
    assert loaded.supplementary == result.supplementary


def test_arxiv_ancillary_is_independent_of_html_pdf_and_source_archive():
    from tests.support.arxiv_browser_replay import replay_client

    arxiv_id = "2606.00587v2"
    abs_url = f"https://arxiv.org/abs/{arxiv_id}"
    detail_url = f"https://arxiv.org/src/{arxiv_id}/anc"
    abstract = f'<meta name="citation_arxiv_id" content="{arxiv_id}"><div id="abs"><h1 class="title">Title</h1><div class="arxividv"><a href="{abs_url}">v2</a></div><div class="ancillary"><a href="{detail_url}">Ancillary files</a></div></div>'
    details = f'<div id="content"><h2>Ancillary files for <a href="{abs_url}">{arxiv_id}</a></h2><p>There are 1 ancillary files</p><a class="anc-file-name" href="{detail_url}/data.csv">data.csv</a></div>'
    transport = RecordingTransport(
        {
            ("GET", abs_url): response(abs_url, abstract),
            ("GET", detail_url): response(detail_url, details),
        }
    )
    client = replay_client(transport, {})
    with RuntimeContext(env={}, transport=transport) as context:
        result, _ = client.fetch_supplementary(
            f"10.48550/arxiv.{arxiv_id}", {"arxiv_id": arxiv_id}, None, context=context
        )
    assert result.discovery_complete and result.identity_verified
    assert [asset["url"] for asset in result.assets] == [detail_url + "/data.csv"]
    assert len(transport.calls) == 2


@pytest.mark.parametrize("index", ["matching", "missing", "other_article"])
def test_ieee_multimedia_discovery_failure_is_not_an_empty_result(index):
    import json

    from paper_fetch.providers.ieee import IeeeClient

    doi = "10.1109/test.123"
    url = "https://ieeexplore.ieee.org/document/123/"
    api = "https://ieeexplore.ieee.org/rest/document/123/multimedia"
    landing = f"<script>xplGlobal.document.metadata = {json.dumps({'doi': doi, 'articleNumber': '123', 'sections': {'multimedia': 'true'}})};</script>"
    api_body = (
        "{}"
        if index == "missing"
        else json.dumps(
            {
                "articleNumber": "456" if index == "other_article" else "123",
                "multimedia": [{"filePath": "/data/file.mp4", "fileName": "Video.mp4"}],
            }
        )
    )
    transport = RecordingTransport(
        {
            ("GET", url): response(url, landing),
            ("GET", api): response(api, api_body, "application/json"),
        }
    )
    client = IeeeClient(transport, {})
    with RuntimeContext(env={}, transport=transport) as context:
        result, _ = client.fetch_supplementary(
            doi, {"doi": doi, "landing_page_url": url}, None, context=context
        )
    assert result.discovery_complete == (index == "matching")
    if index != "matching":
        assert result.status == "ieee_multimedia_discovery_failed"
        assert not result.assets
    else:
        assert result.assets[0]["url"].endswith("file.mp4")


def test_supplementary_provenance_requires_the_material_provider():
    result = envelope([{"url": "https://x/s", "path": "/a"}])
    result.acquisition = replace(result.acquisition, provider="crossref")
    report = evaluate_fetch_acceptance(result, asset_profile="all")
    assert report.provenance.status == "partial"
    assert report.overall == "degraded"


def test_unverified_index_is_not_reported_as_complete_empty_discovery():
    transport = RecordingTransport(
        {("GET", URL): response(URL, "<html><body>Index unavailable</body></html>")}
    )
    client = SpringerClient(transport, {})
    with RuntimeContext(env={}, transport=transport) as context:
        with pytest.raises(ProviderFailure) as caught:
            client.fetch_supplementary(DOI, META, None, context=context)
    assert caught.value.code == "error"


@pytest.mark.parametrize("malformed", [False, True])
@pytest.mark.parametrize("has_attachment", [False, True])
@pytest.mark.parametrize("archive", [False, True])
def test_browser_discovery_preserves_failures_and_recovered_assets(
    monkeypatch, tmp_path, malformed, has_attachment, archive
):
    from paper_fetch.providers.browser_workflow.client import BrowserWorkflowClient

    # Discovery is independent of the availability and parser state of the body.
    scanner = mock.Mock(side_effect=AssertionError("body parser"))
    monkeypatch.setattr(BrowserWorkflowClient, "extract_markdown", scanner)
    links = '<a href="/support.csv">Supplementary data</a>' if has_attachment else ""
    if malformed:
        links = "<a download>Missing attachment target</a>" + links
    page = html_page(links=f'<section id="supplementary">{links}</section>')
    fetched = BrowserFetchedHtml(
        source_url=URL,
        final_url=URL,
        html=page,
        response_status=200,
        response_headers={},
        title="Attachment contract",
        summary="",
        browser_context_seed={},
    )
    deps = replace(
        default_browser_workflow_deps(),
        load_runtime_config=mock.Mock(return_value=SimpleNamespace()),
        ensure_runtime_ready=mock.Mock(),
        fetch_html_with_browser=mock.Mock(return_value=fetched),
    )
    transport = RecordingTransport({})
    client = ScienceClient(transport, {}, deps=deps)
    downloader = mock.Mock(
        side_effect=lambda *a, **k: {
            "assets": [{**asset, "path": "support.csv"} for asset in k["assets"]],
            "asset_failures": [],
        }
    )
    monkeypatch.setattr(client, "_download_browser_backed_related_assets", downloader)
    monkeypatch.setattr(
        client,
        "fetch_raw_fulltext",
        mock.Mock(side_effect=AssertionError("body request")),
    )
    with RuntimeContext(env={}, transport=transport) as context:
        result, _ = client.fetch_supplementary(
            DOI, META, tmp_path if archive else None, context=context
        )
    scanner.assert_not_called()
    assert result.discovery_complete is not malformed
    assert len(result.assets) == int(has_attachment)
    assert result.asset_failures == (
        [
            {
                "kind": "supplementary",
                "source_url": URL,
                "reason": "unsupported_media",
                "source_anchor": "/html[1]/body[1]/section[1]/a[1]",
            }
        ]
        if malformed
        else []
    )
    assert downloader.call_count == int(archive and has_attachment)
    if archive and has_attachment:
        assert result.assets[0]["path"] == "support.csv"
    assert transport.calls == []


def test_supplementary_metadata_failure_keeps_resolved_doi_and_collected_trace(
    monkeypatch,
):
    from paper_fetch.workflow import supplementary as workflow
    from tests.support.fetch_fixtures import sample_resolved_query

    resolved = sample_resolved_query(DOI)
    event = trace_event("metadata", "crossref", "fail", code="not_supported")
    monkeypatch.setattr(resolution, "resolve_paper", lambda *a, **k: resolved)

    def fail(*args, **kwargs):
        raise ProviderFailure(
            "not_supported", "No metadata route", trace=[event, event]
        )

    monkeypatch.setattr(workflow, "fetch_metadata_for_resolved_query", fail)
    with RuntimeContext(env={}, clients={}) as context:
        with pytest.raises(PaperFetchFailure) as caught:
            workflow.fetch_supplementary(
                DOI,
                strategy=FetchStrategy(),
                context=context,
                modes={"markdown"},
            )
    assert caught.value.doi == DOI
    assert caught.value.reason == "No metadata route"
    assert caught.value.trace[0].stage == "resolve"
    assert caught.value.trace[1:] == [event]


@pytest.mark.parametrize("profile,operation", [("none", "index"), ("all", "download")])
def test_workflow_preserves_provider_operation(
    monkeypatch, tmp_path, profile, operation
):
    from paper_fetch.workflow import supplementary as workflow
    from tests.support.fetch_fixtures import sample_resolved_query

    monkeypatch.setattr(
        resolution, "resolve_paper", lambda *a, **k: sample_resolved_query(DOI)
    )
    monkeypatch.setattr(
        workflow,
        "fetch_metadata_for_resolved_query",
        lambda *a, **k: (META, "plos", []),
    )
    xml = f'<article><front><article-meta><article-id pub-id-type="doi">{DOI}</article-id></article-meta></front></article>'
    transport = RecordingTransport(
        {("GET", XML_URL): response(XML_URL, xml, "application/xml")}
    )
    with RuntimeContext(
        env={},
        clients={"plos": PlosClient(transport, {})},
        transport=transport,
        download_dir=tmp_path,
        asset_profile=profile,
    ) as context:
        result = workflow.fetch_supplementary(
            DOI,
            strategy=FetchStrategy(asset_profile="all"),
            context=context,
            modes={"markdown"},
        )
    assert result.supplementary.operation == operation


@pytest.mark.parametrize(
    "identity,route",
    [
        ("<coredata><identifier>doi:10.1016/article</identifier></coredata>", "xml"),
        ("<doi>10.1016/article</doi>", "xml"),
        ("", "html"),
        ("<coredata><doi>10.1016/other</doi></coredata>", "mismatch"),
    ],
)
def test_elsevier_index_ignores_reference_dois(identity, route):
    from paper_fetch.providers.elsevier import ElsevierClient

    doi = "10.1016/article"
    transport = RecordingTransport({})
    client = ElsevierClient(transport, {"ELSEVIER_API_KEY": "virtual-key"})
    url = client._official_article_url(doi)
    reference = doi if route != "xml" else "10.1016/other"
    xml = f"<response><ref><doi>{reference}</doi></ref>{identity}</response>"
    transport.responses[("GET", url)] = response(url, xml, "application/xml")
    landing = "https://www.sciencedirect.com/article"
    transport.responses[("GET", landing)] = response(landing, html_page(doi))
    with RuntimeContext(env={}, transport=transport) as context:

        def fetch():
            return client.fetch_supplementary(
                doi, {"doi": doi, "landing_page_url": landing}, None, context=context
            )

        if route == "mismatch":
            with pytest.raises(ProviderFailure) as caught:
                fetch()
            assert caught.value.code == "identity_mismatch"
            assert len(transport.calls) == 1
        else:
            result, acquisition = fetch()
            assert result.identity_verified
            assert acquisition.representation == route


@pytest.mark.parametrize("download", [False, True])
@pytest.mark.parametrize("has_file", [False, True])
def test_wiley_missing_file_agrees_across_discovery_paths(tmp_path, download, has_file):
    from paper_fetch.cli.reextract import _rediscover_materials
    from paper_fetch.providers.supplementary import attached_supplementary
    from paper_fetch.providers.wiley import WileyClient
    from paper_fetch.source_snapshot import SourceSnapshotBundle
    from paper_fetch.workflow.acceptance.source_audit import audit_supplementary
    from paper_fetch.workflow.supplementary import render_supplementary_index

    url = "https://onlinelibrary.wiley.com/doi/10.1111/example"
    doi = "10.1111/example"
    metadata = {**META, "doi": doi, "landing_page_url": url}
    table = """<table class="support-info__table"><tbody><tr>
        <td headers="article-filename"><a href="#">series.csv</a></td>
        <td headers="article-description">Monthly observations</td>
        </tr></tbody></table>"""
    html = html_page(
        doi,
        f"""<section class="article-section__supporting">
        <a role="button">Supporting information</a>{table if has_file else ""}</section>""",
    )
    page = BrowserFetchedHtml(
        source_url=url,
        final_url=url,
        html=html,
        response_status=200,
        response_headers={},
        title=metadata["title"],
        summary="",
        browser_context_seed={},
    )
    deps = replace(
        default_browser_workflow_deps(),
        load_runtime_config=mock.Mock(return_value=SimpleNamespace()),
        ensure_runtime_ready=mock.Mock(),
        fetch_html_with_browser=mock.Mock(return_value=page),
    )
    transport = RecordingTransport({})
    client = WileyClient(transport, {}, deps)
    dest = tmp_path if download else None
    with RuntimeContext(env={}, transport=transport, asset_profile="all") as context:
        independent, _ = client.fetch_supplementary(
            doi, metadata, dest, context=context
        )
        raw = client.supplementary_index(doi, metadata, context, download=False)
        sources = raw.content.source_inputs.sources
        with sources.extract("wiley", doi, "browser_html"):
            attached = attached_supplementary(client, doi, metadata, raw, dest, context)
        bundle = SourceSnapshotBundle.capture("wiley", doi, metadata, raw.content)
        replay = _rediscover_materials(bundle, client, raw, independent.operation)
    issues = audit_supplementary(independent, "wiley")["checks"]["issues"]
    assert ("unsupported_media" in {issue["code"] for issue in issues}) == has_file
    for result in (independent, attached, replay):
        assert not result.assets
        assert result.discovery_complete is not has_file
        assert result.discovery_status == ("incomplete" if has_file else "empty")
        assert result.operation == ("download" if download else "index")
        if has_file:
            (failure,) = result.discovery_failures
            assert failure["reason"] == "unsupported_media"
            assert failure["source_anchor"].endswith("/td[1]/a[1]")
            index = render_supplementary_index(result)
            assert "series.csv" in index and "Monthly observations" in index
            assert "](" not in index
        else:
            assert not result.discovery_failures and not render_supplementary_index(
                result
            )
    assert not transport.calls

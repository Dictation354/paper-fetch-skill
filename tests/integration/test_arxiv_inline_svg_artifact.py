"""Filesystem and budget contract for acquired inline vectors; synthetic SVG only."""

import base64
import json
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

import pytest

from paper_fetch.asset_budget import AssetBudget
from paper_fetch.http import RequestFailure
from paper_fetch.providers._arxiv_graphics import INLINE_SVG_PREFIX
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.runtime import RuntimeContext
from tests.support.arxiv_browser_replay import replay_client


class NoNetwork:
    def request(self, *args, **kwargs):
        raise AssertionError("Inline SVG must not issue a network request")

    stream_to_file = request


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "missing_origin",
        "wrong_fragment",
        "other_article",
        "other_version",
        "changed_file",
    ],
)
def test_staged_inline_vector_matches_its_own_page_and_bytes(tmp_path, fault):
    from paper_fetch.artifacts import ArtifactStore
    from paper_fetch.delivery.archive_reader import (
        asset_checks,
        load_manifest,
        verified_json,
    )
    from tests.support.arxiv_graphic_replay import arxiv_html_payload
    from tests.support.fetch_fixtures import published_reading
    from tests.support.replay import freeze_reading_artifacts

    page = "https://arxiv.org/html/2401.00001v1"
    client, content, payload = arxiv_html_payload(
        "2401.00001v1",
        page,
        b"""<article class="ltx_document"><section><p>See the curve.</p>
        <figure class="ltx_figure" id="F1">
        <svg class="ltx_picture" id="F1.pic1" viewBox="0 0 400 300" width="400" height="300">
        <path d="M 10 20 L 300 200"/></svg>
        <figcaption><span class="ltx_tag_figure">Figure 1:</span> Curve.</figcaption>
        </figure></section></article>""",
    )
    assets = client.download_related_assets(
        "", {}, payload, tmp_path, asset_profile="body"
    )
    assert not assets["asset_failures"]
    (vector,) = assets["assets"]
    path = Path(vector["path"])
    original = path.read_bytes()
    assert vector["source_url"] == page + "#F1.pic1"
    article = client.to_article_model(
        content.merged_metadata, payload, downloaded_assets=[vector]
    )
    ArtifactStore.from_download_dir(tmp_path).audit_article_assets(
        article, asset_profile="body", archive_enabled=True
    )
    obj = article.object_registry.objects[vector["object_id"]]
    (rep,) = (r for r in obj.representations if r.media_id)
    assert rep.evidence["source_url"] == page + "#F1.pic1"
    _, manifest = published_reading(tmp_path, article, profile="body", content=content)
    root, record = load_manifest(manifest)
    assert asset_checks(root, record) == [{"path": str(path), "status": "verified"}]
    (proof,) = (a for a in record.output_artifacts if a.kind == "object_index")
    published = verified_json(root, record, proof)
    (saved,) = (
        r for o in published["objects"] for r in o["representations"] if r["media_id"]
    )
    assert saved["representation_id"] == rep.representation_id

    if fault == "wrong_fragment":
        rep.evidence["source_url"] = page + "#F2.pic1"
    elif fault == "other_article":
        rep.evidence["source_url"] = "https://arxiv.org/html/2401.00002v1#F1.pic1"
    elif fault == "other_version":
        rep.evidence["source_url"] = "https://arxiv.org/html/2401.00001v2#F1.pic1"
    elif fault == "missing_origin":
        del rep.evidence["source_url"]
    elif fault == "changed_file":
        path.write_bytes(original.replace(b"300 200", b"300 201"))
        assert path.read_bytes() != original

    # Keep the original file proofs intact to exercise the reader's own checks.
    saved["evidence"] = rep.evidence
    assert asset_checks(root, record, inventory=published) == [
        {"path": str(path), "status": "corrupt" if fault else "verified"}
    ]
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "body", root=tmp_path
    )
    index = json.loads(files["objects.json"])
    (media,) = index["media_files"]
    (readback,) = asset_checks(root, record, inventory=index)
    assert readback == {
        "path": str(path),
        "status": "unverified" if fault else "verified",
    }
    for result in (checks.publication, checks):
        if fault:
            assert any(
                issue.code == "media_evidence_missing"
                and issue.source == obj.object_id
                and issue.target == rep.representation_id
                for issue in result.issues
            )
        else:
            assert not result.issues
    if not fault:
        assert media["sha256"] == sha256(original).hexdigest()
        assert (tmp_path / media["path"]).read_bytes() == original
        assert path.name.encode() in files["body.md"]


def test_inline_svg_client_publishes_bytes_and_honors_profile_and_budget(tmp_path):
    body = b'<svg xmlns="http://www.w3.org/2000/svg" id="F1.pic1"><path d="M 1 1 L 2 2"/></svg>'
    asset = {
        "kind": "figure",
        "object_id": "obj_F1",
        "representation_id": "rep_F1",
        "section": "body",
        "image_id": "F1.pic1",
        "dom_id": "F1.pic1",
        "heading": "Figure 1",
        "source_kind": "arxiv_inline_svg",
        "url": INLINE_SVG_PREFIX + base64.b64encode(body).decode(),
    }
    payload = RawFulltextPayload(
        provider="arxiv",
        content=ProviderContent(
            route_kind="html",
            content_type="text/html",
            body=b"",
            source_url="https://arxiv.org/html/2006.11239v2",
            merged_metadata={"arxiv_id": "2006.11239v2"},
            extracted_assets=[asset],
        ),
    )
    client = replay_client(NoNetwork(), {})
    assert client.download_related_assets(
        "", {}, payload, tmp_path, asset_profile="none"
    ) == {"assets": [], "asset_failures": []}
    assert not list(tmp_path.rglob("*.svg"))
    result = client.download_related_assets(
        "", {}, payload, tmp_path, asset_profile="body"
    )
    saved = result["assets"][0]
    assert Path(saved["path"]).read_bytes() == body
    assert saved["source_url"].endswith("#F1.pic1")
    assert saved["downloaded_bytes"] == len(body)
    assert saved["download_tier"] == "full_size"
    assert result["asset_failures"] == []
    limited = tmp_path / "limited"
    context = RuntimeContext(
        env={}, download_dir=limited, asset_budget=AssetBudget(max_files=0)
    )
    denied = client.download_related_assets(
        "", {}, payload, limited, asset_profile="body", context=context
    )
    assert denied["assets"] == []
    for key in ("object_id", "representation_id"):
        assert asset[key] == saved[key] == denied["asset_failures"][0][key]
    assert denied["asset_failures"][0]["reason"] == "asset_file_limit_exceeded"
    assert not list(limited.rglob("*.svg"))


@pytest.mark.parametrize("route", ["direct", "browser", "missing"])
def test_object_svg_uses_existing_download_pipeline_without_source_archive(
    tmp_path, route
):
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response

    url = "https://arxiv.org/html/2006.11239v2/images/panel.svg"
    body = b'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><path d="M 1 1 L 99 99"/></svg>'
    transport = FixtureHtmlTransport({url: http_response(url, body, "image/svg+xml")})
    asset = {
        "kind": "figure",
        "object_id": "obj_F1",
        "representation_id": "rep_F1",
        "section": "body",
        "image_id": "F1.g1",
        "heading": "Figure 1",
        "source_kind": "arxiv_html_object",
        "url": url,
        "full_size_url": url,
    }
    payload = RawFulltextPayload(
        provider="arxiv",
        content=ProviderContent(
            route_kind="html",
            source_url="https://arxiv.org/html/2006.11239v2",
            content_type="text/html",
            body=b"",
            merged_metadata={"arxiv_id": "2006.11239v2"},
            extracted_assets=[asset],
        ),
    )
    client = replay_client(transport, {})
    browser = client.browser.return_value
    browser.stream_to_file = Mock(wraps=browser.stream_to_file)
    if route != "direct":
        client.transport.stream_to_file.side_effect = RequestFailure(
            403, "Forbidden", url=url
        )
    if route == "missing":
        browser.stream_to_file.side_effect = RequestFailure(410, "Gone", url=url)
    result = client.download_related_assets(
        "", {}, payload, tmp_path, asset_profile="body"
    )
    direct_request = client.transport.stream_to_file.call_args
    assert direct_request.args[1] == url
    assert direct_request.kwargs["options"].request_policy.minimum_interval_seconds == 1
    assert browser.stream_to_file.call_count == int(route != "direct")
    assert not list(tmp_path.rglob("*.part"))
    (outcome,) = result["assets"] or result["asset_failures"]
    for key in ("object_id", "representation_id"):
        assert outcome[key] == asset[key]
    if route == "missing":
        (failure,) = result["asset_failures"]
        assert failure["final_fetcher"] == "replay"
        assert [attempt["status"] for attempt in failure["recovery_attempts"]] == [
            403,
            410,
        ]
        assert failure["asset_timing"]["browser_recovery_ms"] > 0
        return
    assert result["asset_failures"] == []
    assert len(result["assets"]) == 1
    asset = result["assets"][0]
    assert asset["final_fetcher"] == ("direct_http" if route == "direct" else "replay")
    assert Path(asset["path"]).read_bytes() == body
    assert asset["download_tier"] == "full_size"
    assert {call["url"] for call in transport.calls} == {url}

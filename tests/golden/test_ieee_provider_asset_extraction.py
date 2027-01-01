from __future__ import annotations

import json
import unittest
from urllib.parse import urljoin

from paper_fetch.models.codec import article_from_payload
from paper_fetch.providers import _ieee_metadata
from paper_fetch.providers._replay import extract_source_payload
from paper_fetch.providers.ieee import IeeeClient
from paper_fetch.providers.supplementary import (
    attached_supplementary,
    fetch_provider_supplementary,
)
from paper_fetch.runtime import RuntimeContext
from paper_fetch.source_snapshot import SourceSnapshotBundle
from tests.paths import REPO_ROOT
from tests.support._paper_fetch_support import RecordingTransport, http_response
from tests.support.acquired_publisher_inputs import _record
from tests.support.replay import freeze_reading_artifacts
from tests.support.verification.source_audit import audit_source


def test_rita_original_multimedia_and_overlapping_reference_pages(tmp_path):
    """Replay the archived response bytes, including the original Spanish description."""
    doi = "10.1109/rita.2026.3668995"
    folder = "acquisition/source-completion-2026-09-18/"
    # The stub serves the captured landing DOM as the HTTP response. The
    # original paths omitted queries, so the request parameters are synthetic.
    responses = {}
    for name, query, mime in (
        ("002-browser_rendered_dom.html", "", "text/html"),
        ("003-http_response_entity.bin", "", "application/json"),
        (
            "004-http_response_entity.bin",
            "?start=30&rowsPerPage=30",
            "application/json",
        ),
        ("005-http_response_entity.bin", "?logAccess=true", "text/html"),
        ("006-http_response_entity.bin", "", "application/json"),
    ):
        record, data = _record(doi, folder + name)
        url = record["requested_url"] + query
        responses["GET", url] = http_response(url, data, mime)
    landing, first, second, body, response = responses.values()
    metadata = {"doi": doi, "landing_page_url": landing["url"]}
    pages = [json.loads(r["body"])["references"] for r in (first, second)]
    assert [len(page) for page in pages] == [30, 12]
    assert pages[0][-1] == pages[1][0] and pages[1][0]["order"] == "30"
    (record,) = json.loads(response["body"])["multimedia"]
    destination = urljoin(response["url"], record["filePath"])

    transport = RecordingTransport(responses)
    client = IeeeClient(transport, {})
    with RuntimeContext(
        env={}, transport=transport, asset_profile="all", artifact_mode="none"
    ) as context:
        raw = client.fetch_raw_fulltext(doi, metadata, context=context)
        attached = attached_supplementary(client, doi, metadata, raw, None, context)
        assert raw.content.source_inputs.primary == body["body"]
        assert (
            raw.content.source_inputs.resources["multimedia.json"] == response["body"]
        )
        bundle = SourceSnapshotBundle.capture("ieee", doi, metadata, raw.content)
        replay = extract_source_payload(client, bundle, context)
        assert [c["url"] for c in transport.calls] == [u for _, u in responses]
    transport.calls.clear()
    with RuntimeContext(env={}, transport=transport, asset_profile="none") as context:
        standalone, _ = fetch_provider_supplementary(
            client, doi, metadata, None, context=context
        )
    assert [c["url"] for c in transport.calls] == [
        r["url"] for r in (landing, first, second, response)
    ]
    for result in (attached, standalone):
        assert result.discovery_complete and result.operation == "index"
        (item,) = result.assets
        assert item["url"] == destination
        assert item["filename_hint"] == record["fileName"]
        assert item["heading"] == record["title"]
        assert item["caption"] == record["description"]
        assert item["doi"] == record["doi"].lower()
    for name, payload in (("rest", raw), ("offline", replay)):
        sources = payload.content.source_inputs.sources
        assert not sources.discovery_losses
        resource = sources.resources["subresources/multimedia.json"]
        assert resource.parent.resource_id == "subresources/landing.json"
        assert resource.parent.node_path == "/sections/multimedia"
        (control,) = sources.attachments[resource.resource_id]
        assert control.source.node_path == "/multimedia/0"
        assert control.control == record
        model = article_from_payload(
            client.to_article_model(metadata, payload).to_dict()
        )
        assert not audit_source(payload.content, model)["checks"]["issues"]
        assert [r.label for r in model.references] == [
            entry["order"] for entry in pages[0] + pages[1][1:]
        ]
        assert [r.segments[0].source.node_path for r in model.references] == [
            *(f"/0/references/{i}/text" for i in range(len(pages[0]))),
            *(f"/1/references/{i}/text" for i in range(1, len(pages[1]))),
        ]
        files, checks = freeze_reading_artifacts(
            model, tmp_path / name, "all", root=tmp_path, operation="index"
        )
        assert not checks.publication.issues
        assert not checks.issues
        index = json.loads(files["objects.json"])
        assert not index["media_files"]
        (obj,) = [o for o in index["objects"] if o["kind"] == "attachment"]
        assert (
            obj["object_id"]
            == attached.assets[0]["object_id"]
            == standalone.assets[0]["object_id"]
        )
        assert obj["caption"] == record["description"]
        (use,) = obj["occurrences"]
        assert (
            use["role"] == "attachment"
            and use["section_id"] == "generated-supplementary"
        )
        markdown = files["body.md"]
        title = record["title"].replace("_", r"\_")
        assert (
            markdown[use["start_byte"] : use["end_byte"]]
            == f"[{title}]({destination})".encode()
        )
        assert markdown.count(record["description"].encode()) == 1


class IeeeProviderAssetExtractionTests(unittest.TestCase):
    def test_ieee_html_payload_merges_multimedia_supplementary_assets_from_landing_scope(
        self,
    ) -> None:
        fixture_root = (
            REPO_ROOT
            / "tests"
            / "fixtures"
            / "golden_criteria"
            / "10.1109_RITA.2026.3668995"
        )
        doi = "10.1109/RITA.2026.3668995"
        article_number = "11417163"
        document_url = f"https://ieeexplore.ieee.org/document/{article_number}/"
        rest_url = f"https://ieeexplore.ieee.org/rest/document/{article_number}/?logAccess=true"
        references_url = (
            f"https://ieeexplore.ieee.org/rest/document/{article_number}/references"
        )
        multimedia_url = (
            f"https://ieeexplore.ieee.org/rest/document/{article_number}/multimedia"
        )
        transport = RecordingTransport(
            {
                ("GET", document_url): {
                    "status_code": 200,
                    "headers": {"content-type": "text/html; charset=utf-8"},
                    "body": (fixture_root / "landing.html").read_bytes(),
                    "url": document_url,
                },
                ("GET", references_url): {
                    "status_code": 200,
                    "headers": {"content-type": "application/json"},
                    "body": b'{"references":[]}',
                    "url": references_url,
                },
                ("GET", rest_url): {
                    "status_code": 200,
                    "headers": {"content-type": "text/html;charset=utf-8"},
                    "body": (fixture_root / "original.html").read_bytes(),
                    "url": rest_url,
                },
                ("GET", multimedia_url): {
                    "status_code": 200,
                    "headers": {"content-type": "application/json"},
                    "body": (fixture_root / "multimedia.json").read_bytes(),
                    "url": multimedia_url,
                },
            }
        )
        client = IeeeClient(transport, {})

        raw_payload = client.fetch_raw_fulltext(
            doi, {"doi": doi, "landing_page_url": document_url}
        )

        supplementary_assets = [
            item
            for item in raw_payload.content.extracted_assets
            if item.get("kind") == "supplementary"
        ]
        self.assertEqual(
            [item["url"] for item in supplementary_assets],
            [
                "https://ieeexplore.ieee.org/ielx8/6245520/11315891/11417163/supp1-3668995.pdf"
            ],
        )
        self.assertIn(multimedia_url, [str(call["url"]) for call in transport.calls])

    def test_real_ieee_multimedia_fixture_yields_supplementary_asset_from_explicit_scope(
        self,
    ) -> None:
        fixture_root = (
            REPO_ROOT
            / "tests"
            / "fixtures"
            / "golden_criteria"
            / "10.1109_RITA.2026.3668995"
        )
        doi = "10.1109/RITA.2026.3668995"
        article_number = "11417163"
        document_url = f"https://ieeexplore.ieee.org/document/{article_number}/"
        multimedia_url = (
            f"https://ieeexplore.ieee.org/rest/document/{article_number}/multimedia"
        )
        landing_html = (fixture_root / "landing.html").read_text(encoding="utf-8")
        landing_metadata = _ieee_metadata._parse_landing_metadata(landing_html)
        multimedia_body = (fixture_root / "multimedia.json").read_bytes()
        transport = RecordingTransport(
            {
                ("GET", multimedia_url): {
                    "status_code": 200,
                    "headers": {"content-type": "application/json"},
                    "body": multimedia_body,
                    "url": multimedia_url,
                }
            }
        )
        client = IeeeClient(transport, {})
        attempt = _ieee_metadata.IeeeLandingAttempt(
            normalized_doi=doi,
            landing_url=document_url,
            response_url=document_url,
            html_text=landing_html,
            merged_metadata={
                "doi": doi,
                "article_number": article_number,
                "articleNumber": article_number,
            },
            article_number=article_number,
            landing_metadata=landing_metadata,
        )

        self.assertTrue(
            _ieee_metadata._landing_metadata_has_multimedia_scope(landing_metadata)
        )
        self.assertEqual(landing_metadata["sections"]["multimedia"], "true")

        supplementary_assets = client._fetch_multimedia_assets(attempt)

        self.assertEqual(len(supplementary_assets), 1)
        asset = supplementary_assets[0]
        self.assertEqual(asset["kind"], "supplementary")
        self.assertEqual(asset["section"], "supplementary")
        self.assertEqual(asset["filename_hint"], "supp1-3668995.pdf")
        self.assertEqual(
            asset["url"],
            "https://ieeexplore.ieee.org/ielx8/6245520/11315891/11417163/supp1-3668995.pdf",
        )
        self.assertEqual(asset["doi"], "10.1109/rita.2026.3668995/mm1")
        self.assertIn("Computational Thinking in Rural Education", asset["heading"])
        self.assertIn("Pensamiento Computacional", asset["caption"])
        request = transport.calls[0]
        self.assertEqual(request["url"], multimedia_url)
        self.assertEqual(request["headers"]["Referer"], document_url)
        self.assertEqual(request["headers"]["X-Requested-With"], "XMLHttpRequest")

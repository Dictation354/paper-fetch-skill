"""Captured source -> discovered collection -> real byte download -> article links.

This is an offline asset replay, not a claim of live fulltext CLI success.
Real-download acceptance covers body and body images only. Supplementary
discovery and final remote links remain required. Supplementary payloads have
been removed at user request; only their acquisition metadata is retained.
Historical local reuse with unknown HTTP status receives an explicitly injected
200 envelope. Missing HTTP responses are injected as 404; actual capture failures are retained
separately in provenance and never counted as downloaded files.
"""

import hashlib
import json
from pathlib import Path

import pytest

from paper_fetch.extraction.html.assets import (
    FIGURE_KIND,
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    download_assets,
)
from paper_fetch.models.builders import article_from_markdown
from paper_fetch.provider_catalog import SOURCE_PROVIDER_MAP
from tests.asset_collection import collection_fixture, discover_assets, xml_payload
from tests.golden_criteria import golden_criteria_asset, golden_criteria_manifest
from tests.paths import REPO_ROOT
from tests.support._paper_fetch_support import FixtureHtmlTransport
from tests.support.acquired_publisher_inputs import (
    _record,
    _response,
    capture_url_identity,
)
from tests.support.markdown_links import local_markdown_paths
from tests.support.replay import freeze_reading_artifacts, replay_with_content

ROWS = [
    sample["asset_collection"]
    for sample in golden_criteria_manifest()["samples"].values()
    if "asset_collection" in sample
]


def test_fixed_scope_and_independent_collection_counts():
    assert len({r["provider"] for r in ROWS if r["include_supplementary"]}) == 16
    assert len({r["doi"] for r in ROWS}) == len(ROWS)
    for row in ROWS:
        assert (
            hashlib.sha256((REPO_ROOT / row["source_input"]).read_bytes()).hexdigest()
            == row["source_sha256"]
        )
        identities = [
            capture_url_identity(t["download_url"], provider=row["provider"])
            for t in row["targets"]
        ]
        assert len(identities) == len(set(identities)) == row["counts"]["unique_files"]
        assert (
            sum(t["state"] == "file_verified" for t in row["targets"])
            == row["counts"]["verified_files"]
        )


@pytest.mark.parametrize("row", ROWS, ids=lambda r: r["doi"])
def test_original_source_contains_the_complete_discovered_collection(row):
    discovered = discover_assets(row)
    selected = [
        a
        for a in discovered
        if a.get("url")
        and (
            row["include_supplementary"]
            if a["kind"] == "supplementary"
            else row["include_body"]
        )
    ]
    expected = {
        capture_url_identity(
            a.get("download_url") or a.get("full_size_url") or a["url"],
            provider=row["provider"],
        )
        for a in selected
    }
    actual = {
        capture_url_identity(
            t["asset"].get("download_url")
            or t["asset"].get("full_size_url")
            or t["asset"]["url"],
            provider=row["provider"],
        )
        for t in row["targets"]
    }
    if row["provider"] == "aip" and row["include_body"]:
        from urllib.parse import parse_qs, urlsplit

        from bs4 import BeautifulSoup

        source = BeautifulSoup((REPO_ROOT / row["source_input"]).read_bytes(), "lxml")
        figures = source.select(".fig-section[data-id]")
        assert len(figures) == 4
        for figure in figures:
            preview = figure.select_one(".graphic-wrap img")["src"]
            wrapper = figure.select_one(".fig-orig > .download-slide")["href"]
            direct = parse_qs(urlsplit(wrapper).query)["image"][0]
            preview = capture_url_identity(preview, provider="aip")
            direct = capture_url_identity(direct, provider="aip")
            # The archive captured the smaller rendition. The published
            # download control on that same object also specifies the original.
            assert preview != direct and preview in actual and direct in expected
            actual.remove(preview)
            actual.add(direct)
    if row["provider"] == "acs" and row["include_body"]:
        from bs4 import BeautifulSoup

        source = BeautifulSoup((REPO_ROOT / row["source_input"]).read_bytes(), "lxml")
        for graphic in source.select(".graphical-abstract .fig-graphic img"):
            url = capture_url_identity(
                graphic.get("data-src") or graphic["src"], provider="acs"
            )
            # The recorded collection predates discovery of the visual abstract.
            assert url not in actual
            actual.add(url)
    assert actual == expected


@pytest.mark.parametrize(
    "row",
    [r for r in ROWS if any(t["file_role"] != "supplementary" for t in r["targets"])],
    ids=lambda r: r["doi"],
)
def test_captured_collection_download_and_final_article_links(row, tmp_path):
    targets = [t for t in row["targets"] if t["state"] == "file_verified"]
    if row["doi"] == "10.1111/gcb.16414":
        assert [t["asset"]["dom_id"] for t in targets] == [
            f"gcb16414-fig-{i:04d}" for i in range(1, 7)
        ]
    assert targets
    responses = {}
    evidence = {}
    for target in targets:
        record, body = _record(row["doi"], target["record"])
        evidence[target["download_url"]] = hashlib.sha256(body).hexdigest()
        responses[target["download_url"]] = {
            "status_code": record["status_code"]
            if record["status_code"] is not None
            else 200,
            "headers": record["response_headers"] or {},
            "url": record["final_url"] or target["download_url"],
            "body": body,
        }
    transport = FixtureHtmlTransport(responses)
    downloaded = []
    expected_files = set()
    requested = set()

    def identities(asset):
        return {
            capture_url_identity(asset[k], provider=row["provider"])
            for k in (
                "url",
                "download_url",
                "full_size_url",
                "original_url",
                "source_url",
                "preview_url",
                "figure_page_url",
            )
            if asset.get(k)
        }

    def replay_download(client, metadata, payload):
        if row["provider"] == "elsevier":
            from paper_fetch.providers.base import PreparedFetchResultPayload

            assert client._official_payload_is_usable(
                metadata, PreparedFetchResultPayload(raw_payload=payload)
            )
        requested.update(
            asset["object_id"]
            for asset in payload.content.extracted_assets
            if asset.get("url")
        )
        for kind in (FIGURE_KIND, SUPPLEMENTARY_KIND):
            group = [
                t
                for t in targets
                if (t["asset"]["kind"] == "supplementary")
                == (kind == SUPPLEMENTARY_KIND)
            ]
            if not group:
                continue
            assets = []
            for target in group:
                expected = identities(
                    dict(target["asset"], download_url=target["download_url"])
                )
                (match,) = [
                    a
                    for a in payload.content.extracted_assets
                    if expected & identities(a)
                ]
                expected_files.add(
                    (match["object_id"], evidence[target["download_url"]])
                )
                assets.append(dict(match, download_url=target["download_url"]))
            result = download_assets(
                kind,
                transport,
                article_id=row["doi"],
                assets=assets,
                output_dir=tmp_path,
                user_agent="offline captured collection replay",
                asset_profile="all",
                options=AssetDownloadOptions(
                    asset_download_concurrency=1, provider_name=row["provider"]
                ),
            )
            assert not result["asset_failures"], result["asset_failures"]
            assert len(result["assets"]) == len(group)
            downloaded.extend(result["assets"])
        return downloaded

    source, article = replay_with_content(
        collection_fixture(row), asset_profile="all", download=replay_download
    )
    assert len(downloaded) == len(targets)
    hashes = {
        hashlib.sha256(
            golden_criteria_asset(row["doi"], t["record"]).read_bytes()
        ).hexdigest()
        for t in targets
    }
    assert {
        hashlib.sha256(Path(a["path"]).read_bytes()).hexdigest() for a in downloaded
    } == hashes
    original = source.source_inputs.sources.resources["primary"]
    assert original.sha256 == row["source_sha256"]
    dest = tmp_path / "reading"
    artifacts, checks = freeze_reading_artifacts(
        article, dest, "all", root=tmp_path, include_refs="none"
    )
    persisted = artifacts["body.md"].decode()
    links = local_markdown_paths(persisted, base_dir=dest)
    for asset in downloaded:
        assert Path(asset["path"]).resolve() in links
    index = json.loads(artifacts["objects.json"])
    files = {file["media_id"]: file for file in index["media_files"]}
    actual = {
        (obj["object_id"], files[rep["media_id"]]["sha256"])
        for obj in index["objects"]
        for rep in obj["representations"]
        if rep["media_id"]
    }
    assert actual == expected_files
    # The historical collection intentionally withheld supplementary bytes.
    # Every unavailable source URL must fail G5, including failed body captures.
    missing = requested - {oid for oid, _ in expected_files}
    sources = source.source_inputs.sources
    controls = {
        (entry.source.resource_id, entry.source.node_path)
        for entries in sources.attachments.values()
        for entry in entries
        if entry.source.role not in {"index", "peer_review"}
    }
    # Some XML packages also declare an author manuscript outside the
    # supplementary list. The all profile requires this separate file.
    if row["provider"] == "elsevier":
        controls.update(
            ("primary", sources.xml_paths[node])
            for node in sources.roots["primary"].iter()
            if node.get("type") == "AAM-PDF"
        )
    materials = {
        obj.object_id
        for obj in article.object_registry.objects.values()
        for origin in obj.origins
        if (origin.source.resource_id, origin.source.node_path) in controls
    }
    assert not checks.issues
    assert sorted((i.stage, i.code, i.source) for i in checks.publication.issues) == [
        *(("delivery", "media_evidence_missing", oid) for oid in sorted(missing)),
        *(
            ("projection", "supplementary_not_archived", oid)
            for oid in sorted(missing & materials)
        ),
    ]
    receipt = {
        "doi": row["doi"],
        "source_input": row["source_input"],
        "source_sha256": row["source_sha256"],
        "scope": "Offline source discovery, captured-byte download, article assembly and Markdown write/read; not a live CLI claim",
        "rendered_article_sha256": hashlib.sha256(persisted.encode()).hexdigest(),
        "files": [
            {
                "filename": Path(a["path"]).name,
                "download_url": a.get("download_url"),
                "source_url": a.get("source_url"),
                "sha256": hashlib.sha256(Path(a["path"]).read_bytes()).hexdigest(),
                "size": Path(a["path"]).stat().st_size,
                "kind": a["kind"],
                "download_tier": a.get("download_tier"),
                "width": a.get("width"),
                "height": a.get("height"),
                "final_article_link_verified": Path(a["path"]).resolve() in links,
            }
            for a in downloaded
        ],
    }
    (tmp_path / "replay-receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n"
    )
    if row["doi"] == "10.1093/bioinformatics/btaa823":
        assert len(downloaded) == 9
        assert all(a["download_tier"] == "full_size" for a in downloaded)


@pytest.mark.parametrize(
    "doi",
    [
        "10.3389/fmars.2023.1101972",
        "10.1371/journal.pone.0015338",
        "10.1016/j.envres.2018.12.059",
        "10.1016/j.agrformet.2024.109975",
        "10.1016/j.ecolind.2024.112140",
    ],
)
def test_xml_provider_owns_the_complete_download_and_article_chain(doi, tmp_path):
    from paper_fetch.providers import (
        elsevier,
        frontiers,
        plos,
    )
    from paper_fetch.runtime import RuntimeContext

    row = next(r for r in ROWS if r["doi"] == doi)
    provider = row["provider"]
    targets = [
        t
        for t in row["targets"]
        if t["state"] == "file_verified" and t["asset"]["kind"] != "supplementary"
    ]
    responses = {}
    for target in targets:
        record, body = _record(doi, target["record"])
        responses[target["download_url"]] = _response(record, body)
    transport = FixtureHtmlTransport(responses)
    metadata = {"doi": doi}
    client_type = {
        "frontiers": frontiers.FrontiersClient,
        "plos": plos.PlosClient,
        "elsevier": elsevier.ElsevierClient,
    }[provider]
    client = client_type(transport, {"ELSEVIER_API_KEY": "offline-placeholder"})
    payload = xml_payload(row, client)
    with RuntimeContext(
        env={"ELSEVIER_API_KEY": "offline-placeholder"}, transport=transport
    ) as context:
        result = client.download_related_assets(
            doi,
            metadata,
            payload,
            tmp_path,
            asset_profile="body",
            context=context,
        )
    assert not result["asset_failures"], result["asset_failures"]
    assert len(result["assets"]) == len(targets)
    expected_hashes = {_record(doi, t["record"])[0]["sha256"] for t in targets}
    assert {
        hashlib.sha256(Path(a["path"]).read_bytes()).hexdigest()
        for a in result["assets"]
    } == expected_hashes
    article = client.to_article_model(
        metadata, payload, downloaded_assets=result["assets"]
    )
    rendered = article.to_ai_markdown(
        include_refs="none", max_tokens="full_text", asset_profile="all"
    )
    if provider == "elsevier":
        # XML document links are relative; verify their actual file targets.
        linked_paths = local_markdown_paths(rendered, base_dir=Path.cwd())
        for a in result["assets"]:
            assert Path(a["path"]).resolve() in linked_paths
    else:
        for a in result["assets"]:
            assert a["path"] in rendered
    if provider == "plos":
        assert len([a for a in result["assets"] if a["kind"] == "formula"]) == 4
        assert len([a for a in result["assets"] if a["kind"] == "table"]) == 5
    if provider == "elsevier":
        assert all(
            call["headers"].get("X-ELS-APIKey") == "offline-placeholder"
            for call in transport.calls
        )


@pytest.mark.parametrize(
    "row", [r for r in ROWS if r["include_supplementary"]], ids=lambda r: r["doi"]
)
def test_supplementary_indexes_keep_article_link_metadata_without_payloads(row):
    targets = [t for t in row["targets"] if t["file_role"] == "supplementary"]
    assert targets
    assert all(t["state"] == "index_only" and "record" not in t for t in targets)
    article = article_from_markdown(
        source=next(
            s
            for s, owner in SOURCE_PROVIDER_MAP.items()
            if owner == row["provider"] and not s.endswith("_pdf")
        ),
        doi=row["doi"],
        metadata={"title": row["doi"]},
        markdown_text="",
        assets=[t["asset"] for t in targets],
    )
    # Remote asset URLs are stored as provenance by the existing Article
    # contract; only downloaded paths become local Markdown links.
    links = {
        url
        for a in article.assets
        for url in (a.original_url, a.download_url, a.source_url)
    }
    for target in targets:
        assert (target["asset"].get("original_url") or target["asset"]["url"]) in links
    assert all(a.path is None for a in article.assets)


def test_removed_supplementary_files_are_absent_from_fixture_catalog():
    from tests.fixture_catalog import fixture_catalog

    catalog = fixture_catalog()
    for record in golden_criteria_manifest()["withdrawn_assets"]:
        path = Path(record["former_path"])
        if path.is_absolute():
            continue  # Scratch directories are not part of the portable fixture contract.
        assert record["former_path"] not in catalog
        assert not (REPO_ROOT / path).exists()


def test_historical_readable_copies_restore_original_bytes_and_image_identity():
    from urllib.parse import unquote

    from paper_fetch.models.markdown import iter_markdown_images

    deduplicated = {}
    copies = 0
    images = 0
    papers = set()
    for sample in golden_criteria_manifest()["samples"].values():
        for key, path in sample["assets"].items():
            if not key.startswith("derived/readable/"):
                continue
            derived = REPO_ROOT / path
            paper = derived.parents[len(Path(key).parts) - 1]
            provenance = json.loads((paper / "acquisition/provenance.json").read_text())
            record = next(
                r for r in provenance["readable_derivatives"] if r["path"] == key
            )
            original = paper / record["source"]
            old = original.read_bytes()
            new = derived.read_bytes()
            assert hashlib.sha256(old).hexdigest() == record["source_sha256"]
            assert hashlib.sha256(new).hexdigest() == record["sha256"]
            original_images = list(iter_markdown_images(old.decode()))
            derived_images = list(iter_markdown_images(new.decode()))
            restored = new.decode()
            count = 0
            for before, after in reversed(
                list(zip(original_images, derived_images, strict=True))
            ):
                if before.url == after.url:
                    continue
                actual = (derived.parent / unquote(after.url)).resolve()
                if sample["doi"] == "10.1080/17538947.2022.2137254":
                    for source, stored in [
                        ("0001-22.png", "0001-17.png"),
                        ("0001-24.png", "0001-20.png"),
                    ]:
                        if before.url.endswith(source):
                            assert actual.name.endswith(stored)
                            deduplicated[source] = stored
                matches = [
                    r
                    for r in provenance["records"]
                    if (paper / r["body_file"]).resolve() == actual
                    and any(
                        Path(name).parts[:2] == Path(record["source"]).parts[:2]
                        and (
                            Path(name).name == Path(before.url).name
                            or Path(name).name.endswith("-" + Path(before.url).name)
                        )
                        for name in [r.get("original_body_file", ""), r["body_file"]]
                    )
                ]
                assert matches and {r["sha256"] for r in matches} == {
                    hashlib.sha256(actual.read_bytes()).hexdigest()
                }
                start = restored.index(
                    after.url, after.start + after.text.index("](") + 2, after.end
                )
                restored = (
                    restored[:start] + before.url + restored[start + len(after.url) :]
                )
                count += 1
            assert restored.encode() == old
            assert count == record["image_references"]
            copies += 1
            images += count
            papers.add(sample["doi"])
    assert len(deduplicated) == 2
    assert (len(papers), copies, images) == (27, 29, 337)

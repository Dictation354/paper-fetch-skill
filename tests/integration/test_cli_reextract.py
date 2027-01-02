"""CLI replay, isolated workers and immutable source ownership."""

import json
import socket
import subprocess
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path

import pytest

from paper_fetch import cli
from paper_fetch.cli import fetch_runner, reextract
from paper_fetch.delivery.contracts import FetchExecutionOptions
from paper_fetch.providers.base import ProviderContent
from paper_fetch.source_snapshot import SourceInputs, SourceSnapshotBundle
from paper_fetch.workflow.acceptance.source_coverage import bind_snapshot
from tests.support.fetch_fixtures import sample_envelope

DOI = "10.1000/example"


@pytest.mark.parametrize(
    "op",
    [
        lambda ctx: ctx.transport.request("GET", "https://example.invalid"),
        lambda ctx: ctx.new_browser_context_for_runtime_config(None),
        lambda ctx: socket.socket(),
        lambda ctx: urllib.request.urlopen("data:text/plain,blocked"),
        lambda ctx: subprocess.run([sys.executable, "--version"], check=True),
    ],
)
def test_offline_context_rejects_even_swallowed_access(tmp_path, op):
    with pytest.raises(RuntimeError, match="disabled during reextract"):
        with reextract.offline_context(tmp_path, FetchExecutionOptions()) as ctx:
            with suppress(RuntimeError):
                op(ctx)
    with socket.socket() as sock:
        assert sock.fileno() >= 0


def test_replay_restricts_worker_threads(tmp_path):
    with ThreadPoolExecutor(max_workers=1) as pool:
        with pytest.raises(RuntimeError, match="disabled during reextract"):
            with reextract.offline_context(tmp_path, FetchExecutionOptions()):
                with suppress(RuntimeError), pool.submit(socket.socket).result():
                    pytest.fail("a worker opened a socket during reextract")
        with pool.submit(socket.socket).result() as sock:
            assert sock.fileno() >= 0


@pytest.fixture
def retained(tmp_path, monkeypatch, capsys, request):
    content = ProviderContent(
        route_kind="official",
        route_name="xml_api",
        source_url="https://example.org/article",
        content_type="text/xml",
        body=f"""<full-text-retrieval-response>
        <coredata><doi>{DOI}</doi><title>Example Article</title></coredata>
        <article><body><sections><section><section-title>Results</section-title>
        <para>{"Local experiment confirms the expected pattern across seasons. " * 20}</para>
        </section><section><section-title>Discussion</section-title>
        <para>{"The measured soil moisture changed after heavy precipitation. " * 20}</para>
        </section></sections></body></article></full-text-retrieval-response>""".encode(),
        merged_metadata={"title": "STALE"},
        markdown_text="STALE",
        diagnostics={"extraction": {"text": "STALE"}},
    )

    def fetch(query, *, modes, context, render, **kwargs):
        from paper_fetch.workflow.acceptance.source_audit import audit_source
        from paper_fetch.workflow.rendering import build_fetch_envelope

        assert context.retain_source_snapshot
        bundle = SourceSnapshotBundle.capture(
            "elsevier", DOI, {"doi": DOI, "title": "Example Article"}, content
        )
        client = context.get_clients()["elsevier"]
        payload = reextract.extract_source_payload(client, bundle, context)
        article = client.to_article_model(bundle.metadata, payload, context=context)
        provenance = sample_envelope(modes=set(modes), doi=query)
        article.acquisition = provenance.acquisition
        article.trace = provenance.trace
        article.source_evidence = audit_source(payload.content, article)
        result = build_fetch_envelope(article, modes=set(modes), render=render)
        bind_snapshot(
            payload.content, bundle, target=result, evidence=article.source_evidence
        )
        return result

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    from paper_fetch.models import quality, schema

    with monkeypatch.context() as build:
        if hasattr(request, "param"):
            build.setattr(schema, "EXTRACTION_REVISION", request.param)
            build.setattr(quality, "EXTRACTION_REVISION", request.param)
        assert (
            cli.main(
                ["fetch", DOI, "--output-dir", str(tmp_path), "--save-source-snapshot"]
            )
            == 0
        )
    receipt = json.loads(capsys.readouterr().out)
    manifest = Path(receipt["manifest_path"])
    assert json.loads(manifest.read_bytes())["acceptance"]["overall"] == "complete"
    return receipt


@pytest.mark.parametrize(("status", "exit_code"), [("degraded", 0), ("failed", 1)])
def test_reextract_downgrade_is_visible_and_never_replaces_original(
    retained, tmp_path, monkeypatch, capsys, status, exit_code
):
    from paper_fetch.providers.elsevier import ElsevierClient

    manifest = Path(retained["manifest_path"])
    primary = Path(retained["output_paths"][0])
    original = {
        p: p.read_bytes()
        for p in [primary, manifest, *manifest.parent.glob("source_snapshot/**/*")]
        if p.is_file()
    }
    assert not any(b"STALE" in raw for raw in original.values())
    current = ElsevierClient.to_article_model

    def extract(*args, **kwargs):
        if status == "failed":
            raise ValueError("local extraction failed")
        article = current(*args, **kwargs)
        article.quality.flags.append("formula_fallback")
        return article

    monkeypatch.setattr(ElsevierClient, "to_article_model", extract)
    result = cli.main(
        ["reextract", "--manifest", str(manifest), "--output-dir", str(tmp_path)]
    )
    captured = capsys.readouterr()
    assert result == exit_code, captured
    receipt = json.loads(captured.out)
    run = json.loads(Path(receipt["manifest_path"]).read_bytes())
    assert run["reextracted_from"]["overall"] == "complete"
    assert not run.get("archive_fallback")
    assert run["acceptance"]["overall"] == status, run["error"]
    if exit_code == 0:
        assert "Local experiment" in Path(receipt["body_path"]).read_text()
        assert all(
            Path(p).is_relative_to(Path(receipt["manifest_path"]).parent)
            for p in receipt["output_paths"]
        )
    else:
        assert "local extraction failed" in run["error"]["reason"]
    assert {p: p.read_bytes() for p in original} == original


def test_replay_of_reused_manifest_tracks_snapshot_owner(retained, tmp_path, capsys):
    original = json.loads(Path(retained["manifest_path"]).read_bytes())
    assert (
        cli.main(
            [
                "fetch",
                DOI,
                "--output-dir",
                str(tmp_path),
                "--reuse-existing",
                "--save-source-snapshot",
            ]
        )
        == 0
    )
    reference = json.loads(capsys.readouterr().out)
    alias = json.loads(Path(reference["manifest_path"]).read_bytes())
    assert alias["resumed_from"]["record_id"] == original["record_id"]
    assert (
        cli.main(
            [
                "reextract",
                "--manifest",
                reference["manifest_path"],
                "--output-dir",
                str(tmp_path),
            ]
        )
        == 0
    )
    replay = json.loads(capsys.readouterr().out)
    record = json.loads(Path(replay["manifest_path"]).read_bytes())
    assert record["reextracted_from"]["record_id"] == original["record_id"]
    assert record["reextracted_from"]["run_id"] == original["run_id"]
    assert record["acquired_at"] == original["acquired_at"]


def test_replay_depends_on_source_proofs_only(retained, tmp_path, monkeypatch, capsys):
    root = tmp_path.rename(tmp_path.with_name(tmp_path.name + "-moved"))
    manifest = root / Path(retained["manifest_path"]).relative_to(tmp_path)
    for path in [retained["body_path"], *retained["output_paths"]]:
        (root / Path(path).relative_to(tmp_path)).unlink()
    destination = root / "new"
    destination.mkdir()
    monkeypatch.chdir(destination)
    args = ["reextract", "--manifest", str(manifest), "--output-dir", str(destination)]
    assert cli.main(args) == 0
    replay = json.loads(capsys.readouterr().out)
    assert "Local experiment" in Path(replay["body_path"]).read_text()
    raw = manifest.parent / "source_snapshot" / "primary" / "article.xml"
    raw.write_bytes(raw.read_bytes().replace(b"Local", b"STALE"))
    assert cli.main(args) == 1
    assert "article.xml" in capsys.readouterr().err


def test_iop_data_page_is_optional_for_article_replay(tmp_path):
    from types import SimpleNamespace
    from uuid import uuid4

    from paper_fetch.delivery.source_snapshot import (
        read_source_snapshot,
        save_source_snapshot,
    )
    from paper_fetch.manifest import (
        DEFAULT_MANIFEST_BUILDER_DEPENDENCIES,
        snapshot_output_artifact,
    )
    from paper_fetch.models.schema import SupplementaryResult

    root = tmp_path
    name = "iop-data-001.html"
    inputs = SourceInputs(
        parameters={
            "supplementary_pages": [{"name": name, "url": "https://example.org/data"}]
        },
        resources={name: b"<p>Files</p>"},
    )
    bundle = SourceSnapshotBundle.capture(
        "iop",
        DOI,
        {},
        ProviderContent(
            route_kind="html",
            route_name="browser_html",
            source_url="https://example.org",
            content_type="text/html",
            body=b"<article>Text</article>",
            source_inputs=inputs,
        ),
    )
    envelope = sample_envelope(modes={"article"})
    envelope.supplementary = SupplementaryResult(
        discovery_complete=True, discovery_status="empty", identity_verified=True
    )
    run_id = uuid4()
    directory = root / ".paper-fetch-results" / str(run_id) / "1"
    specs = save_source_snapshot(directory, root, bundle, envelope)
    deps = DEFAULT_MANIFEST_BUILDER_DEPENDENCIES
    artifacts = [
        snapshot_output_artifact(
            spec, archive_root=root, completed_at=deps.clock(), deps=deps
        )
        for spec in specs
    ]
    record = SimpleNamespace(
        run_id=run_id,
        index=1,
        resumed_from=None,
        archive_fallback=None,
        output_artifacts=artifacts,
        acceptance=SimpleNamespace(
            target="paper",
            identity=SimpleNamespace(doi=DOI, status="resolved"),
            provenance=SimpleNamespace(
                acquisition=SimpleNamespace(
                    provider="iop", route="browser_html", representation="html"
                )
            ),
        ),
    )
    (directory / "source_snapshot" / "subresources" / name).unlink()
    restored, _ = read_source_snapshot(root, record)
    assert restored.primary == bundle.primary
    assert not restored.info["replay_capabilities"]["supplementary"]
    assert not restored.info["supplementary"]["discovery_complete"]


def test_v1_is_only_an_offline_source_and_never_a_reuse_candidate(
    retained, tmp_path, capsys
):
    from hashlib import sha256

    from paper_fetch.delivery.archive_reader import load_manifest
    from paper_fetch.manifest import MANIFEST_RECORD_SCHEMA_VERSION
    from paper_fetch.workflow.acceptance.models import FETCH_ACCEPTANCE_SCHEMA_VERSION

    manifest = Path(retained["manifest_path"])
    old = json.loads(manifest.read_bytes())
    old.update(schema_version=5, extraction_revision=48, tool_version="9.1.0")
    old["acceptance"]["schema_version"] = 3
    proof = next(a for a in old["output_artifacts"] if a["kind"] == "source_snapshot")
    snapshot = tmp_path / proof["path"]
    source = json.loads(snapshot.read_bytes())
    source["schema_version"] = 1
    snapshot.write_text(json.dumps(source))
    proof.update(
        size=snapshot.stat().st_size, sha256=sha256(snapshot.read_bytes()).hexdigest()
    )
    manifest.write_text(json.dumps(old))
    original = {p: p.read_bytes() for p in manifest.parent.rglob("*") if p.is_file()}
    with pytest.raises(ValueError, match="Unsupported manifest"):
        load_manifest(manifest)
    assert (
        cli.main(
            [
                "reextract",
                "--manifest",
                str(manifest),
                "--output-dir",
                str(tmp_path / "new"),
            ]
        )
        == 0
    )
    receipt = json.loads(capsys.readouterr().out)
    replay = Path(receipt["manifest_path"])
    data = json.loads(replay.read_bytes())
    assert data["schema_version"] == MANIFEST_RECORD_SCHEMA_VERSION
    assert data["acceptance"]["schema_version"] == FETCH_ACCEPTANCE_SCHEMA_VERSION
    assert data["run_id"] != old["run_id"] and data["acquired_at"] == old["acquired_at"]
    assert (
        json.loads((replay.parent / "source_snapshot/snapshot.json").read_bytes())[
            "schema_version"
        ]
        == 2
    )
    assert "Local experiment" in Path(receipt["body_path"]).read_text()
    assert all(p.read_bytes() == b for p, b in original.items())


def test_springer_reextract_registers_table_without_media(
    tmp_path, monkeypatch, capsys
):
    from paper_fetch.acquisition import AcquisitionProvenance

    doi = "10.1038/example"
    url = "https://www.nature.com/articles/example"
    table = url + "/tables/1"
    content = ProviderContent(
        route_kind="html",
        route_name="direct_html",
        source_url=url,
        content_type="text/html",
        body=f"""<html><head><meta name="citation_doi" content="{doi}">
        <meta name="citation_title" content="Example Article"></head>
        <body><article><h1>Example Article</h1><div class="c-article-body"><div class="main-content">
        <section data-title="Results"><h2>Results</h2><p>{"Measured soil moisture increased across the study area. " * 40}
        See <a href="#Tab1">1</a>.</p><div class="c-article-table"><figure>
        <figcaption><b data-test="table-caption" id="Tab1">Table 1 Moisture</b></figcaption>
        <a data-test="table-link" href="{table}">Full size table</a></figure></div>
        </section></div></div></article></body></html>""".encode(),
        source_inputs=SourceInputs(
            parameters={
                "tables": [
                    dict(
                        status="acquired",
                        url=table,
                        final_url=table,
                        name="table-001.html",
                        content_type="text/html",
                    )
                ]
            },
            resources={
                "table-001.html": b"""<table><tr><th>Site</th><th>Value</th></tr>
            <tr><td>Site A</td><td>12</td></tr></table>
            <div class="c-article-table-footer">Mean of three samples.</div>"""
            },
        ),
    )

    def fetch(query, *, modes, **kwargs):
        result = sample_envelope(modes=set(modes), doi=query)
        result.source = result.article.source = "springer_html"
        result.acquisition = result.article.acquisition = AcquisitionProvenance(
            "springer", "direct_html", "html", "http"
        )
        bundle = SourceSnapshotBundle.capture(
            "springer", doi, {"doi": doi, "title": "Example Article"}, content
        )
        bind_snapshot(
            content, bundle, target=result, evidence=result.article.source_evidence
        )
        return result

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)

    def run(*args):
        code = cli.main(list(args))
        captured = capsys.readouterr()
        assert code == 0, captured
        return json.loads(captured.out)

    saved = run("fetch", doi, "--output-dir", str(tmp_path), "--save-source-snapshot")
    replay = run(
        "reextract",
        "--manifest",
        saved["manifest_path"],
        "--output-dir",
        str(tmp_path / "replay"),
    )
    index = json.loads(Path(replay["object_index_path"]).read_bytes())
    assert not index["media_files"]
    [obj] = index["objects"]
    assert (obj["label"], obj["title"], obj["caption"]) == ("Table 1", "Moisture", None)
    assert [o["role"] for o in obj["occurrences"]] == [
        "cross_reference",
        "caption",
        "table_body",
        "note",
    ]
    body = Path(replay["body_path"]).read_text()
    assert body.count("Mean of three samples.") == 1
    assert body.index("Site A") < body.index("Mean of three samples.")
    receipt = run(
        "lookup", "--doi", doi, "--manifest", replay["manifest_path"], "--verify-assets"
    )
    assert (
        receipt["lookup"]["fulltext_verified"]
        and receipt["lookup"]["asset_audit"]["satisfied"]
    )
    selected = run(
        "fetch-assets",
        "--manifest",
        replay["manifest_path"],
        "--asset-id",
        obj["object_id"],
        "--compact",
        "--output-dir",
        str(tmp_path / "media"),
    )
    assert selected["results"] == [
        {"object_id": obj["object_id"], "status": "no_binary_required"}
    ]


@pytest.mark.parametrize("correct", [False, True])
def test_reextract_checks_the_download_not_just_the_preview(
    tmp_path, monkeypatch, capsys, correct
):
    from paper_fetch.acquisition import AcquisitionProvenance
    from paper_fetch.models.schema import Asset
    from tests.support.wiley_page_assets import png_bytes

    doi = "10.1038/example"
    url = "https://www.nature.com/articles/example"
    page = url + "/figures/1"
    preview = "https://cdn.test/paper/preview/f1.png"
    original = "https://cdn.test/paper/full/f1.png"
    requested = original if correct else "https://cdn.test/other/full/f1.png"
    content = ProviderContent(
        route_kind="html",
        route_name="direct_html",
        source_url=url,
        content_type="text/html",
        body=f"""<html><head><meta name="citation_doi" content="{doi}">
        <meta name="citation_title" content="Example Article"></head>
        <body><article><h1>Example Article</h1><div class="c-article-body"><div class="main-content">
        <section data-title="Results"><h2>Results</h2><p>{"Measured soil moisture increased across the study area. " * 40}</p>
        <figure id="Fig1"><figcaption>Fig. 1: Water.</figcaption><img src="{preview}">
        <a data-test="figure-link" href="{page}">Full size image</a></figure>
        </section></div></div></article></body></html>""".encode(),
    )

    def fetch(query, *, modes, context, **kw):
        result = sample_envelope(modes=set(modes), doi=query)
        result.source = result.article.source = "springer_html"
        result.acquisition = result.article.acquisition = AcquisitionProvenance(
            "springer", "direct_html", "html", "http"
        )
        file = context.download_dir / "saved.png"
        file.write_bytes(png_bytes())
        result.article.assets = [
            Asset(
                kind="figure",
                heading="Figure 1",
                anchor_key="#Fig1",
                url=preview,
                preview_url=preview,
                full_size_url=requested,
                download_url=requested,
                source_url=requested,
                path=str(file),
                download_tier="full_size",
            )
        ]
        bundle = SourceSnapshotBundle.capture(
            "springer",
            doi,
            {"doi": doi, "title": "Example Article"},
            content,
            viewer_pages={
                page: (page, f'<figure id="Fig1"><img src="{original}"></figure>')
            },
        )
        bind_snapshot(
            content, bundle, target=result, evidence=result.article.source_evidence
        )
        return result

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    assert (
        cli.main(
            [
                "fetch",
                doi,
                "--output-dir",
                str(tmp_path),
                "--asset-profile",
                "body",
                "--save-source-snapshot",
            ]
        )
        == 0
    )
    saved = json.loads(capsys.readouterr().out)
    assert (
        cli.main(
            [
                "reextract",
                "--manifest",
                saved["manifest_path"],
                "--output-dir",
                str(tmp_path / "replay"),
            ]
        )
        == 0
    )
    replay = json.loads(capsys.readouterr().out)
    index = json.loads(Path(replay["object_index_path"]).read_bytes())
    [obj] = index["objects"]
    rep = obj["representations"][0]
    assert bool(index["media_files"]) == correct
    # Replaying the full-size transfer cannot replace the publisher's preview.
    assert rep["source_locator"]["url"] == preview
    if correct:
        assert rep["evidence"]["download_url"] == original
        assert rep["evidence"]["source_url"] == original
        assert (
            rep["binding_status"] == "verified" and rep["download_tier"] == "full_size"
        )
    else:
        assert not rep["media_id"] and rep["binding_status"] != "verified"
        assert not list((tmp_path / "replay").rglob("*.png"))


@pytest.mark.parametrize(
    "retained,revision", [(59, 59), (61, 61), (62, 62)], indirect=["retained"]
)
def test_old_warm_archive_requires_verified_reextraction(
    retained, revision, tmp_path, capsys, monkeypatch
):
    from paper_fetch.delivery.archive import ArchiveIndex
    from paper_fetch.delivery.archive_reader import load_manifest
    from paper_fetch.manifest import eligible_record
    from paper_fetch.models import schema

    manifest = Path(retained["manifest_path"])
    archive = ArchiveIndex(tmp_path)
    with monkeypatch.context() as old:
        old.setattr(schema, "EXTRACTION_REVISION", revision)
        _, prior = load_manifest(manifest)
        assert prior.extraction_revision == prior.fidelity_binding.revision == revision
        assert len(archive.candidates(doi=DOI)) == 1
    assert not archive.candidates(doi=DOI)
    assert not eligible_record(prior)
    with pytest.raises(ValueError, match="revision"):
        load_manifest(manifest)
    assert (
        cli.main(
            [
                "reextract",
                "--manifest",
                str(manifest),
                "--output-dir",
                str(tmp_path / "upgrade"),
            ]
        )
        == 0
    )
    receipt = json.loads(capsys.readouterr().out)
    _, updated = load_manifest(Path(receipt["manifest_path"]))
    assert updated.extraction_revision == updated.fidelity_binding.revision == 63
    assert updated.reextracted_from.extraction_revision == revision
    assert updated.acquired_at == prior.acquired_at
    assert updated.acceptance.fidelity.status == "passed"


@pytest.mark.parametrize(
    "route,other", [("browser_html", "rest_html"), ("rest_html", "browser_html")]
)
def test_ieee_snapshot_conflicts_even_with_valid_hashes(tmp_path, route, other):
    from types import SimpleNamespace
    from uuid import uuid4

    from paper_fetch.acquisition import AcquisitionProvenance
    from paper_fetch.delivery.source_snapshot import (
        read_source_snapshot,
        save_source_snapshot,
    )
    from paper_fetch.manifest import (
        DEFAULT_MANIFEST_BUILDER_DEPENDENCIES,
        snapshot_output_artifact,
    )

    run = uuid4()
    content = ProviderContent(
        route_kind="html",
        route_name=route,
        source_url="https://ieeexplore.ieee.org/document/123/",
        content_type="text/html",
        body=b'<article id="article">Text</article>',
    )
    bundle = SourceSnapshotBundle.capture("ieee", DOI, {}, content)
    specs = save_source_snapshot(
        tmp_path / ".paper-fetch-results" / str(run) / "1",
        tmp_path,
        bundle,
        sample_envelope(modes={"article"}),
    )
    deps = DEFAULT_MANIFEST_BUILDER_DEPENDENCIES
    artifacts = [
        snapshot_output_artifact(
            spec, archive_root=tmp_path, completed_at=deps.clock(), deps=deps
        )
        for spec in specs
    ]
    provenance = SimpleNamespace(
        acquisition=AcquisitionProvenance(
            "ieee", route, "html", "http" if route == "rest_html" else "browser"
        )
    )
    binding = SimpleNamespace(provider="ieee", route=route, source_digest="1" * 64)
    record = SimpleNamespace(
        run_id=run,
        index=1,
        archive_fallback=None,
        resumed_from=None,
        output_artifacts=artifacts,
        fidelity_binding=binding,
        acceptance=SimpleNamespace(
            target="paper",
            identity=SimpleNamespace(doi=DOI, status="resolved"),
            provenance=provenance,
        ),
    )
    assert read_source_snapshot(tmp_path, record)[0].info["route_name"] == route
    binding.route = other
    with pytest.raises(ValueError, match="fidelity_evidence_incompatible"):
        read_source_snapshot(tmp_path, record)
    binding.route = route
    provenance.acquisition = AcquisitionProvenance(
        "ieee", other, "html", "browser" if other == "browser_html" else "http"
    )
    with pytest.raises(ValueError, match="fidelity_evidence_incompatible"):
        read_source_snapshot(tmp_path, record)

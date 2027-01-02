"""Retained paper delivery through the single and batch CLI entry points."""

import json
from pathlib import Path
from uuid import uuid4

import pytest

from paper_fetch import cli
from paper_fetch.cli import fetch_runner
from paper_fetch.manifest import parse_manifest_record
from paper_fetch.models.schema import Asset
from paper_fetch.runtime import RuntimeContext
from paper_fetch.workflow import resolution
from paper_fetch.workflow.types import PaperFetchFailure
from tests.support.fetch_fixtures import (
    plos_envelope,
    sample_envelope,
    sample_resolved_query,
)
from tests.support.wiley_page_assets import png_bytes

DOI = "10.1000/example"


@pytest.fixture
def archive_fetch(tmp_path, monkeypatch, capsys):
    results = {}
    calls = []

    def fetch(query, *, modes, context, **kwargs):
        calls.append(query)
        result = results[query]
        if isinstance(result, Exception):
            raise result
        kind, text, title = result
        figure = None
        if context.asset_profile == "body" and context.artifact_mode != "none":
            figure = context.download_dir / "figure.png"
            figure.write_bytes(png_bytes(width=320 + sum(text.encode()) % 120))
        return plos_envelope(
            modes=set(modes),
            doi=query,
            text=text,
            title=title,
            grade=kind,
            render=kwargs["render"],
            figure=figure,
        )

    monkeypatch.setattr(fetch_runner, "build_runtime_env", dict)
    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    monkeypatch.setattr(
        resolution,
        "resolve_paper",
        lambda query, **kwargs: sample_resolved_query(query),
    )

    def invoke(*args, code=0):
        assert cli.main([*args, "--output-dir", str(tmp_path)]) == code
        return [json.loads(line) for line in capsys.readouterr().out.splitlines()]

    return results, calls, invoke


def pinned(receipt, capsys, code=0):
    assert (
        cli.main(
            [
                "lookup",
                "--doi",
                DOI,
                "--manifest",
                receipt["manifest_path"],
                "--verify-assets",
            ]
        )
        == code
    )
    return json.loads(capsys.readouterr().out)


def test_reuse_existing_keeps_query_and_rechecks_assets(archive_fetch, capsys):
    results, calls, invoke = archive_fetch
    results[DOI] = ("complete", "First body", None)
    args = ("fetch", "--query", DOI, "--reuse-existing")
    [first] = invoke(*args)
    [hit] = invoke("fetch", "--query", DOI.upper(), "--reuse-existing")
    assert calls == [DOI]
    assert pinned(hit, capsys)["body_path"] == first["body_path"]
    assert hit["query"] == DOI.upper()
    assert hit["body_path"] == first["body_path"]
    assert hit["manifest_path"] != first["manifest_path"]
    record = parse_manifest_record(json.loads(Path(hit["manifest_path"]).read_text()))
    assert record.request.query == DOI.upper()
    assert hit["resumed_from"]["run_id"] == Path(first["manifest_path"]).parents[1].name

    results[DOI] = ("complete", "With figure", None)
    [with_image] = invoke(*args, "--asset-profile", "body")
    assert "resumed_from" not in with_image
    manifest = Path(with_image["manifest_path"])
    original = manifest.read_bytes()
    legacy = json.loads(original)
    legacy["schema_version"] = 3
    legacy["output_artifacts"] = [
        a for a in legacy["output_artifacts"] if a["kind"] != "local_asset"
    ]
    manifest.write_text(json.dumps(legacy))
    assert pinned(with_image, capsys, code=1)["status"] == "not_found"
    manifest.write_bytes(original)
    [again] = invoke(*args, "--asset-profile", "body")
    assert again["body_path"] == with_image["body_path"]
    (Path(with_image["manifest_path"]).parent / "figure.png").write_bytes(b"broken")
    assert pinned(again, capsys)["lookup"]["assets"][0]["status"] == "corrupt"
    [repaired] = invoke(*args, "--asset-profile", "body")
    assert "resumed_from" not in repaired
    assert calls == [DOI, DOI, DOI]


@pytest.mark.parametrize(
    "extra", [(), ("--asset-profile", "body", "--artifact-mode", "none")]
)
def test_batch_misses_skip_image_archive_without_asset_downloads(
    archive_fetch, tmp_path, monkeypatch, extra
):
    from unittest.mock import Mock

    from paper_fetch.delivery import image_reuse

    results, calls, invoke = archive_fetch
    queries = tmp_path / "papers.txt"
    for index in range(3):
        results[f"10.1000/paper{index}"] = ("complete", "Body", f"Paper {index}")
    queries.write_text("\n".join(results))
    reuse = Mock(wraps=image_reuse.ImageReuse)
    monkeypatch.setattr(image_reuse, "ImageReuse", reuse)
    rows = invoke("fetch", "--query-file", str(queries), "--reuse-existing", *extra)
    assert len(rows) == 3
    assert sorted(calls) == sorted(results)
    reuse.assert_not_called()


@pytest.fixture
def request_contexts(monkeypatch):
    created = []
    original = RuntimeContext.new_request_context

    def create(root, **kwargs):
        child = original(root, **kwargs)
        created.append(child)
        return child

    monkeypatch.setattr(RuntimeContext, "new_request_context", create)
    return created


def test_batch_reuses_archive_before_resolution_and_fetches_only_misses(
    archive_fetch, tmp_path, monkeypatch, request_contexts
):
    results, calls, invoke = archive_fetch
    other = "10.1000/other"
    results[DOI] = ("complete", "Archived", None)
    results[other] = ("complete", "Missing", "Other paper")
    [old] = invoke("fetch", "--query", DOI)
    resolved = []

    def resolve(query, **kwargs):
        resolved.append(query)
        return sample_resolved_query(query)

    monkeypatch.setattr(resolution, "resolve_paper", resolve)
    queries = tmp_path / "papers.txt"
    queries.write_text(f"{DOI}\n{other}\n{DOI.upper()}\n{other}\n")
    args = ("fetch", "--query-file", str(queries), "--reuse-existing")
    rows = {row["index"]: row for row in invoke(*args)}
    assert set(rows) == {1, 2, 3, 4}
    assert rows[1]["body_path"] == rows[3]["body_path"] == old["body_path"]
    assert rows[3]["query"] == DOI.upper()
    assert all("resumed_from" not in rows[i] for i in (2, 4))
    assert len(request_contexts) == 2  # Both unresolved misses need identity lookup.
    request_contexts.clear()
    assert all("resumed_from" in row for row in invoke(*args))
    assert request_contexts == []
    assert calls == [DOI, other]
    assert DOI not in resolved and DOI.upper() not in resolved


def test_legacy_url_reuses_doi_delivery(archive_fetch):
    results, calls, invoke = archive_fetch
    doi = "10.1175/jcli4288.1"
    url = "https://journals.ametsoc.org/view/journals/clim/20/20/jcli4288.1.xml"
    results[doi] = ("complete", "Original paper", None)
    [first] = invoke("fetch", "--query", doi)
    [hit] = invoke("fetch", "--query", url, "--reuse-existing")
    assert hit["query"] == url and hit["doi"] == doi
    assert hit["body_path"] == first["body_path"]
    assert calls == [doi]


def test_json_extension_does_not_redirect_receipt(archive_fetch, tmp_path, capsys):
    results, _, _ = archive_fetch
    results[DOI] = ("complete", "Full text", None)
    output = tmp_path / "od1_receipt.json"
    args = [
        "fetch",
        "--query",
        DOI,
        "--output-dir",
        str(tmp_path),
        "--output",
        str(output),
    ]
    assert cli.main(args) == 0
    captured = capsys.readouterr()
    assert "redirect stdout" in captured.err
    assert json.loads(captured.out)["contract"] == "paper-fetch/receipt"
    assert "Full text" in output.read_text()


def test_explicit_export_updates_only_verified_separate_archive_copy(
    archive_fetch, tmp_path
):
    results, _, invoke = archive_fetch
    results[DOI] = ("complete", "First", None)
    [first] = invoke("fetch", "--query", DOI)
    primary = Path(first["output_paths"][0])
    results[DOI] = ("complete", "With images", None)
    args = (
        "fetch",
        "--query",
        DOI,
        "--asset-profile",
        "body",
        "--save-markdown",
        "--output",
    )
    [same] = invoke(*args, str(primary), code=1)
    assert same["error"]["status"] == "output_conflict"
    assert "First" in primary.read_text()
    exported = tmp_path / "export.md"
    [receipt] = invoke(*args, str(exported))
    assert receipt["target_satisfied"] and "archive_fallback" not in receipt
    assert "With images" in primary.read_text() == exported.read_text()
    assert "First" in Path(first["body_path"]).read_text()
    primary.write_text("manual change")
    [conflict] = invoke(*args, str(tmp_path / "another.md"), code=1)
    assert conflict["error"]["status"] == "output_conflict"
    assert primary.read_text() == "manual change"


@pytest.mark.parametrize("kind", ["complete", "degraded"])
def test_same_grade_refreshes_owned_primary(kind, archive_fetch):
    results, calls, invoke = archive_fetch
    results[DOI] = (kind, "First body", None)
    [first] = invoke("fetch", "--query", DOI)
    results[DOI] = (kind, "Second body", None)
    [second] = invoke("fetch", "--query", DOI)

    assert calls == [DOI, DOI]
    assert "archive_fallback" not in second
    [primary] = second["output_paths"]
    assert first["output_paths"] == [primary]
    assert "Second body" in Path(primary).read_text()
    assert "First body" in Path(first["body_path"]).read_text()
    assert "Second body" in Path(second["body_path"]).read_text()

    Path(primary).write_text("manual edit")
    results[DOI] = (kind, "Third body", None)
    [conflict] = invoke("fetch", "--query", DOI, code=1)
    assert conflict["error"]["status"] == "output_conflict"
    assert Path(primary).read_text() == "manual edit"


@pytest.mark.parametrize("new_kind", ["degraded", "abstract", "failure"])
def test_fallback_records_attempt_and_keeps_original_lookup_time(
    new_kind, tmp_path, archive_fetch, capsys
):
    results, calls, invoke = archive_fetch
    results[DOI] = ("complete", "Complete body", None)
    [old] = invoke("fetch", "--query", DOI)

    results[DOI] = (
        PaperFetchFailure("timeout", "Fixture timed out.", doi=DOI)
        if new_kind == "failure"
        else (new_kind, "Fresh attempt", None)
    )
    [fallback] = invoke("fetch", "--query", DOI)
    assert calls == [DOI, DOI]
    assert fallback["target_satisfied"] and fallback["error"] is None
    for field in ("body_path", "section_index_path", "object_index_path", "acceptance"):
        assert fallback[field] == old[field]
    assert pinned(fallback, capsys)["archive_fallback"] == fallback["archive_fallback"]
    details = fallback["archive_fallback"]
    assert details["source_manifest_path"] == old["manifest_path"]
    assert (
        details["attempt_content_kind"]
        == {
            "abstract": "abstract_only",
            "degraded": "fulltext",
            "failure": "unavailable",
        }[new_kind]
    )
    attempt = parse_manifest_record(
        json.loads(Path(details["attempt_manifest_path"]).read_text())
    )
    delivered = parse_manifest_record(
        json.loads(Path(fallback["manifest_path"]).read_text())
    )
    assert attempt.acceptance.overall == details["attempt_overall"]
    assert delivered.archive_fallback.attempt_overall == attempt.acceptance.overall
    if new_kind == "failure":
        assert details["attempt_error"]["status"] == "timeout"
        assert attempt.error.status == "timeout"
    else:
        fresh_body = next(
            a for a in attempt.output_artifacts if a.kind == "reading_markdown"
        )
        assert "Fresh attempt" in (tmp_path / fresh_body.path).read_text()
    assert "Complete body" in Path(old["output_paths"][0]).read_text()
    assert invoke("lookup", "--doi", DOI) == [old]

    if new_kind == "abstract":
        output = tmp_path / "export.md"
        [export] = invoke("fetch", "--query", DOI, "--output", str(output), code=1)
        assert "archive_fallback" not in export
        assert "Fresh attempt" in output.read_text()


def test_archive_uses_newest_compatible_verified_version(archive_fetch, tmp_path):
    results, _, invoke = archive_fetch
    results[DOI] = ("complete", "Earlier complete body", "Earlier title")
    [earlier] = invoke("fetch", "--query", DOI, "--asset-profile", "body")
    results[DOI] = ("complete", "Later complete body", "Later title")
    [later] = invoke("fetch", "--query", DOI, "--asset-profile", "body")
    args = ("fetch", "--query", DOI, "--asset-profile", "body")
    results[DOI] = PaperFetchFailure("timeout", "Fixture timed out.", doi=DOI)
    [newest] = invoke(*args)
    assert newest["body_path"] == later["body_path"]

    later_manifest = parse_manifest_record(
        json.loads(Path(later["manifest_path"]).read_text())
    )
    later_asset = next(
        a for a in later_manifest.output_artifacts if a.kind == "local_asset"
    )
    (tmp_path / later_asset.path).write_text("damaged")
    [older] = invoke(*args)
    assert older["body_path"] == earlier["body_path"]

    [scope_mismatch] = invoke("fetch", "--query", DOI, code=1)
    [format_mismatch] = invoke(*args, "--format", "json", code=1)
    [render_mismatch] = invoke(*args, "--include-refs", "none", code=1)
    for receipt in (scope_mismatch, format_mismatch, render_mismatch):
        assert "archive_fallback" not in receipt

    Path(earlier["output_paths"][0]).write_text("damaged primary")
    [failure] = invoke(*args, code=1)
    assert "archive_fallback" not in failure
    # Lookup orders delivered bodies by original acquisition time regardless of fallback events.
    assert invoke("lookup", "--doi", DOI) == [later]


def test_abstract_preserves_primary_when_history_cannot_be_delivered(archive_fetch):
    results, _, invoke = archive_fetch
    results[DOI] = ("complete", "Original body", None)
    [old] = invoke("fetch", "--query", DOI)
    primary = Path(old["output_paths"][0])
    primary.write_text("manually edited body")

    results[DOI] = ("abstract", "New abstract", None)
    [receipt] = invoke("fetch", "--query", DOI, "--overwrite", code=1)
    assert "archive_fallback" not in receipt
    [abstract_output] = receipt["output_paths"]
    assert Path(abstract_output) != primary
    assert "New abstract" in Path(abstract_output).read_text()
    assert primary.read_text() == "manually edited body"


def test_new_assets_are_isolated_when_falling_back(archive_fetch):
    results, _, invoke = archive_fetch
    results[DOI] = ("complete", "Old figure bytes", None)
    args = ("fetch", "--query", DOI, "--asset-profile", "body")
    [old] = invoke(*args)
    before = Path(old["manifest_path"]).parent / "figure.png"
    original = before.read_bytes()
    results[DOI] = ("degraded", "New figure bytes", None)
    [receipt] = invoke(*args)
    after = (
        Path(receipt["archive_fallback"]["attempt_manifest_path"]).parent / "figure.png"
    )
    assert before.read_bytes() == original
    assert after.read_bytes() != original


def test_batch_fallback_deduplicates_and_resume_rechecks_original_request(
    tmp_path, archive_fetch, request_contexts
):
    results, calls, invoke = archive_fetch
    results[DOI] = ("complete", "Archived body", None)
    [old] = invoke("fetch", "--query", DOI)
    pending = "10.1000/pending"
    queries = tmp_path / "queries.txt"
    queries.write_text(f"{DOI}\n{DOI}\n{pending}\n")
    args = ("fetch", "--query-file", str(queries))

    results[DOI] = PaperFetchFailure("timeout", "Fixture timed out.", doi=DOI)
    results[pending] = PaperFetchFailure("timeout", "Fixture timed out.", doi=pending)
    first = {row["index"]: row for row in invoke(*args, code=1)}
    assert calls == [DOI, DOI, pending]
    assert all(first[index]["body_path"] == old["body_path"] for index in (1, 2))
    assert (
        first[1]["archive_fallback"]["attempt_manifest_path"]
        != first[2]["archive_fallback"]["attempt_manifest_path"]
    )
    prior = Path(first[1]["manifest_path"]).parents[1].name

    results[pending] = ("complete", "Pending body", None)
    request_contexts.clear()
    resumed = {row["index"]: row for row in invoke(*args, "--resume-run", prior)}
    assert len(request_contexts) == 1
    assert calls == [DOI, DOI, pending, pending]
    assert all(resumed[i]["resumed_from"]["run_id"] == prior for i in (1, 2))
    assert all(
        resumed[i]["archive_fallback"] == first[i]["archive_fallback"] for i in (1, 2)
    )
    assert "Pending body" in Path(resumed[3]["body_path"]).read_text()


def test_pnas_per_image_reuse_after_export_conflict(
    archive_fetch, monkeypatch, tmp_path
):
    from unittest.mock import Mock

    from paper_fetch.delivery.archive import ArchiveIndex
    from paper_fetch.delivery.image_reuse import ImageReuse
    from paper_fetch.extraction.html.assets import (
        FIGURE_KIND,
        AssetDownloadOptions,
        download_assets,
    )
    from paper_fetch.models.objects import descriptors
    from paper_fetch.providers.pnas import PnasClient
    from paper_fetch.workflow.acceptance.source_audit import audit_source
    from tests.support._paper_fetch_support import (
        FixtureHtmlTransport,
        build_envelope,
        http_response,
    )
    from tests.support.silverchair import build_html_payload

    _, _, invoke = archive_fetch
    doi = "10.1073/pnas.2215278120"
    page = f"https://www.pnas.org/doi/full/{doi}"
    urls = [f"https://www.pnas.org/images/large/fig0{i}.png" for i in range(1, 5)]
    transport = FixtureHtmlTransport({})
    client = PnasClient(transport, {})
    changed_rendition = False

    def fetch(query, *, context, **kwargs):
        figures = "".join(
            f'<figure id="fig0{i}"><img src="{url}"><figcaption>Figure {i}. Measurements.</figcaption></figure>'
            for i, url in enumerate(urls, 1)
        )
        if changed_rendition:
            # Keep figure, origin URL and bytes. The image occupies a different
            # slot within the same object on the refreshed page.
            image = f'<img src="{urls[2]}">'
            figures = figures.replace(image, f"<span>{image}</span>")
        html = f"""<meta name="citation_doi" content="{doi}"><article><h1>Article</h1>
        <section id="bodymatter"><h2>Results</h2>
        <p>{"The temperature depends on the humidity. " * 120}</p>
        {figures}</section></article>"""
        raw = build_html_payload(client, html, page, {"doi": doi, "title": "Article"})
        assets = raw.content.source_inputs.sources.registry.asset_rows()
        assert [row["url"] for row in assets] == urls
        for i, url in enumerate(urls):
            transport.responses[url] = http_response(
                url, png_bytes(width=1200 + i), "image/png"
            )
        monkeypatch.setattr(client, "fetch_raw_fulltext", lambda *a, **kw: raw)
        monkeypatch.setattr(
            client,
            "download_related_assets",
            lambda *a, **kw: download_assets(
                FIGURE_KIND,
                transport,
                article_id=doi,
                assets=assets,
                output_dir=context.download_dir,
                user_agent="offline",
                options=AssetDownloadOptions(
                    provider_name="pnas", runtime_context=context
                ),
            ),
        )
        result = client.fetch_result(
            doi,
            {"doi": doi, "title": "Article"},
            context.download_dir,
            asset_profile=context.asset_profile,
            context=context,
        )
        result.article.source_evidence = audit_source(raw.content, result.article)
        assert not result.article.source_evidence["checks"]["issues"]
        return build_envelope(result.article)

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    query_file = tmp_path / "pnas.txt"
    query_file.write_text(doi + "\n")
    args = ("fetch", "--query-file", str(query_file), "--asset-profile", "all")
    [first] = invoke("fetch", "--query", doi)
    primary = Path(first["output_paths"][0])
    primary.write_text("manual edit")
    [conflict] = invoke("fetch", "--query", doi, "--asset-profile", "body", code=1)
    assert conflict["error"]["status"] == "output_conflict"
    old = list(descriptors(json.loads(Path(conflict["object_index_path"]).read_text())))
    assert len(old) == len(transport.calls) == 4
    manifest = parse_manifest_record(
        json.loads(Path(conflict["manifest_path"]).read_bytes())
    )
    recovery = ImageReuse(ArchiveIndex(tmp_path), require_full_size=False)
    recovery.prepare(doi, client.name, manifest.acceptance.provenance.source, page)
    unbound = [
        {k: v for k, v in old[0].items() if k != field}
        for field in ("object_id", "representation_id")
    ]
    unbound.append(dict(old[0], object_id=old[1]["object_id"]))
    store = Mock()
    assert recovery.select(client.name, doi, unbound, tmp_path, store) == (unbound, [])
    store.write_bytes_file.assert_not_called()
    primary.unlink()
    transport.calls.clear()
    [recovered] = invoke(*args, "--reuse-existing")
    assert not transport.calls
    images = list(
        descriptors(json.loads(Path(recovered["object_index_path"]).read_text()))
    )
    assert len(images) == 4
    for image, prior in zip(images, old, strict=True):
        assert image["object_id"] == prior["object_id"]
        assert image["representation_id"] == prior["representation_id"]
        assert image["reused_from"]["record_id"] == str(manifest.record_id)
        path = tmp_path / image["path"]
        assert path.is_relative_to(Path(recovered["manifest_path"]).parent)
        assert path.read_bytes() == (tmp_path / prior["path"]).read_bytes()
    for image in (old[0], images[0]):
        path = tmp_path / image["path"]
        path.write_bytes(b"x" * path.stat().st_size)
    urls[1] = urls[1].replace("fig02", "changed")
    changed_rendition = True
    [refreshed] = invoke(*args, "--reuse-existing")
    current = list(
        descriptors(json.loads(Path(refreshed["object_index_path"]).read_text()))
    )
    assert current[2]["object_id"] == old[2]["object_id"]
    assert current[2]["representation_id"] != old[2]["representation_id"]
    assert sorted(c["url"] for c in transport.calls) == sorted(urls[:3])
    assert all("reused_from" not in image for image in current[:3])
    assert current[3]["reused_from"]["asset_id"] == old[3]["object_id"]
    transport.calls.clear()
    invoke(*args)
    assert sorted(c["url"] for c in transport.calls) == sorted(urls)


def test_attached_materials_gate_and_resume(
    archive_fetch, tmp_path, monkeypatch, capsys
):
    from paper_fetch.models.schema import SupplementaryResult

    _, calls, invoke = archive_fetch
    state = "unverified"

    def fetch(query, *, context, modes, **kwargs):
        calls.append(query)
        complete = state not in {"unverified", "incomplete"}
        materials = SupplementaryResult(
            discovery_status=("empty" if state == "empty" else "complete")
            if complete
            else "incomplete",
            discovery_complete=complete,
            identity_verified=state != "unverified",
            operation="index" if context.download_dir is None else "download",
        )
        if state in {"complete", "partial"}:
            for i in range(2):
                asset = dict(
                    kind="supplementary",
                    heading=f"SI {i}",
                    section="supplementary",
                    url=f"https://example.test/si{i}.txt",
                )
                if i and state == "partial":
                    materials.asset_failures.append({**asset, "reason": "http_404"})
                elif context.download_dir:
                    path = context.download_dir / f"si{i}.txt"
                    path.write_text(f"attachment {i}")
                    asset["path"] = str(path)
                materials.assets.append(asset)
        return plos_envelope(
            modes=set(modes), doi=query, render=kwargs["render"], materials=materials
        )

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    args = ("fetch", "--query", DOI, "--asset-profile", "all")
    for state in ("unverified", "incomplete", "partial"):
        [failed] = invoke(*args, code=1)
        summary = failed["acceptance"]["asset_summary"]["supplementary"]
        assert summary["identity_verified"] == (state != "unverified")
        assert not failed["target_satisfied"] and Path(failed["body_path"]).is_file()
        assert Path(failed["supplementary_index_path"]).is_file()
    one, two = [
        o["supplementary"]
        for o in json.loads(Path(failed["object_index_path"]).read_bytes())["objects"]
        if o.get("supplementary")
    ]
    assert one["status"] == "verified" and one["size"] == len(b"attachment 0")
    assert two["status"] == "failed" and two["reason"] == "http_404"
    assert not pinned(failed, capsys)["target_satisfied"]
    state = "empty"
    [empty] = invoke(*args)
    assert (
        empty["acceptance"]["asset_summary"]["supplementary"]["discovery_status"]
        == "empty"
    )
    state = "complete"
    [indexed] = invoke(*args, "--artifact-mode", "none")
    assert (
        indexed["acceptance"]["asset_summary"]["supplementary"]["operation"] == "index"
    )
    queries = tmp_path / "dois.txt"
    queries.write_text(DOI + "\n")
    batch = ("fetch", "--query-file", str(queries), "--asset-profile", "all")
    [success] = invoke(*batch)
    assert success["acceptance"]["asset_summary"]["supplementary"]["local"] == 2
    delivery = Path(success["manifest_path"]).parent
    run = delivery.parent.name
    calls.clear()
    [resumed] = invoke(*batch, "--resume-run", run)
    assert not calls and resumed["resumed_from"]["run_id"] == run
    (delivery / "si1.txt").unlink()
    assert [item["status"] for item in pinned(resumed, capsys)["lookup"]["assets"]] == [
        "verified",
        "missing",
    ]
    invoke(*batch, "--resume-run", run)
    assert calls == [DOI]


def test_legacy_all_is_readable_but_cannot_supply_strict_all(archive_fetch, tmp_path):
    results, calls, invoke = archive_fetch
    results[DOI] = ("complete", "Old paper", None)
    args = ("fetch", "--query", DOI, "--asset-profile", "all")
    [legacy] = invoke(*args, code=1)
    [reading] = invoke("lookup", "--doi", DOI)
    assert not legacy["target_satisfied"] and "lookup" not in legacy
    assert reading == {
        **legacy,
        "lookup": {
            "fulltext_verified": True,
            "target_reason": "supplementary_evidence_missing",
        },
    }
    queries = tmp_path / "lookup.txt"
    queries.write_text(DOI + "\n")
    assert invoke("lookup", "--query-file", str(queries)) == [reading]
    queries.write_text(DOI + "\n10.1000/missing\ninvalid")
    hit, missing, invalid = invoke("lookup", "--query-file", str(queries), code=1)
    assert hit == reading
    assert missing["status"] == "not_found" and invalid["status"] == "invalid_doi"
    assert "supplementary" not in reading["acceptance"]["asset_summary"]
    [retried] = invoke(*args, "--reuse-existing", code=1)
    assert calls == [DOI, DOI] and "resumed_from" not in retried


@pytest.mark.parametrize("profile", ["body", "all"])
def test_body_requirement_reassessed_independently_of_attached_goal(
    archive_fetch, monkeypatch, profile, capsys
):
    from paper_fetch.models.schema import SupplementaryResult

    _, calls, invoke = archive_fetch

    def fetch(query, *, context, modes, **kwargs):
        calls.append(query)
        image = context.download_dir / "preview.png"
        image.write_bytes(png_bytes(width=1400))
        envelope = plos_envelope(
            modes=set(modes),
            doi=query,
            render=kwargs["render"],
            figure=image,
            preview=True,
        )
        if profile == "all":
            envelope.supplementary = SupplementaryResult(
                discovery_status="empty",
                discovery_complete=True,
                identity_verified=True,
                operation="download",
            )
        return envelope

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    args = ("fetch", "--query", DOI, "--asset-profile", profile)
    strict = "--require-full-size-body-assets"
    [first] = invoke(*args, strict)
    assert first["target_satisfied"] and first["acceptance"]["overall"] == "degraded"
    assert "full_size_body_assets_required" in first["warning_codes"]
    [image] = pinned(first, capsys)["lookup"]["asset_audit"]["figure"]["items"]
    assert image["preview_accepted"] and image["reason"] == "full_size_required"
    for flags in [(), ("--require-local-body-assets",)]:
        [hit] = invoke(*args, "--reuse-existing", *flags)
        assert hit["body_path"] == first["body_path"]
        report = json.loads(Path(hit["manifest_path"]).read_bytes())["acceptance"]
        assert report["asset"]["require_local_body_assets"] == bool(flags)
        assert not report["asset"]["require_full_size_body_assets"]
        assert not report["asset"]["issue_codes"]
        assert "full_size_body_assets_required" not in hit["warning_codes"]
        assert report["overall"] == "complete"
    assert calls == [DOI]
    [retried] = invoke(*args, "--reuse-existing", strict)
    assert "resumed_from" not in retried
    assert calls == [DOI, DOI]

    def timeout(*args, **kwargs):
        raise PaperFetchFailure("timeout", "offline", doi=DOI)

    monkeypatch.setattr(fetch_runner, "fetch_paper", timeout)
    [fallback] = invoke(*args)
    assert fallback["archive_fallback"]["attempt_overall"] == "failed"
    assert fallback["acceptance"]["overall"] == "complete"
    assert "full_size_body_assets_required" not in fallback["warning_codes"]
    [miss] = invoke(*args, strict, code=1)
    assert "archive_fallback" not in miss


@pytest.mark.parametrize(
    "moved,with_size,verified",
    [(False, False, True), (True, False, False), (True, True, True)],
)
def test_legacy_asset_needs_size_for_relocation(
    moved, with_size, verified, archive_fetch, tmp_path, capsys
):
    from hashlib import sha256

    from paper_fetch.manifest import build_manifest_request_fingerprint

    results, calls, invoke = archive_fetch
    results[DOI] = ("complete", "Legacy asset", None)
    args = ("fetch", DOI, "--format", "json", "--asset-profile", "body")
    [receipt] = invoke(*args)
    manifest = Path(receipt["manifest_path"])
    data = json.loads(manifest.read_bytes())
    data["schema_version"] = 4
    prefix = tmp_path / "original" if moved else tmp_path
    data["request"]["parameters"].update(
        data.pop("delivery_binding"), output_dir=str(prefix)
    )
    data["request_fingerprint"] = build_manifest_request_fingerprint(data["request"])
    data["output_artifacts"] = [
        a for a in data["output_artifacts"] if a["kind"] != "local_asset"
    ]
    primary = next(a for a in data["output_artifacts"] if a["kind"] == "primary_json")
    path = tmp_path / primary["path"]
    article = json.loads(path.read_bytes())
    [image] = article["assets"]
    article["quality"]["asset_summary"]["diagnostics"] = [
        {
            "path": str(prefix / image["path"]),
            "sha256": sha256((tmp_path / image["path"]).read_bytes()).hexdigest(),
        }
    ]
    if with_size:
        article["quality"]["asset_summary"]["diagnostics"][0]["byte_count"] = (
            (tmp_path / image["path"]).stat().st_size
        )
    path.write_text(json.dumps(article))
    primary.update(
        size=path.stat().st_size, sha256=sha256(path.read_bytes()).hexdigest()
    )
    manifest.write_text(json.dumps(data))
    assert pinned(receipt, capsys, code=1)["status"] == "not_found"
    from paper_fetch.targeted_assets import context_from_manifest

    with pytest.raises(ValueError):
        context_from_manifest(manifest)
    [new] = invoke(*args, "--reuse-existing", "--overwrite")
    assert calls == [DOI, DOI]
    assert "resumed_from" not in new


@pytest.mark.parametrize("version", [3, 4, 5, 6, 7])
def test_relocate_reading_and_image_evidence(
    version, archive_fetch, tmp_path, monkeypatch, capsys
):

    results, calls, _ = archive_fetch
    results[DOI] = ("complete", "Portable reading", None)
    root = tmp_path / "original"
    evidence = tmp_path / "evidence"
    args = ("fetch", DOI, "--asset-profile", "body")

    def run(*args):
        assert cli.main(list(map(str, args))) == 0
        return json.loads(capsys.readouterr().out)

    receipt = run(*args, "--output-dir", root)
    manifest = Path(receipt["manifest_path"])
    data = json.loads(manifest.read_bytes())
    image = Path(receipt["object_index_path"])
    if version < 7:
        data.update(schema_version=version)
        with pytest.raises(ValueError):
            parse_manifest_record(data)
        return
    assert str(root) not in manifest.read_text()
    assert str(root) not in image.read_text()
    original = (manifest.read_bytes(), image.read_bytes())
    selected = run(
        "fetch-assets",
        "--manifest",
        manifest,
        "--kind",
        "figure",
        "--compact",
        "--output-dir",
        evidence,
    )
    assert selected["results"][0]["status"] == "ok"
    moved = root.rename(tmp_path / "new")
    evidence = evidence.rename(tmp_path / "moved-evidence")
    monkeypatch.chdir(tmp_path)
    manifest = moved / manifest.relative_to(root)
    image = moved / image.relative_to(root)
    lookup = run("lookup", "--doi", DOI, "--output-dir", moved)
    assert Path(lookup["body_path"]).is_relative_to(moved)
    hit = run(*args, "--output-dir", moved, "--reuse-existing")
    assert hit["body_path"] == lookup["body_path"] and calls == [DOI]
    assert pinned(hit, capsys)["lookup"]["assets"][0]["status"] == "verified"
    again = run("fetch-assets", "--manifest", hit["manifest_path"], "--kind", "figure")
    assert again["results"][0]["sha256"] == selected["results"][0]["sha256"]
    Path(again["results"][0]["path"]).unlink()
    audit = run(
        "lookup",
        "--doi",
        DOI,
        "--manifest",
        manifest,
        "--evidence-dir",
        evidence,
        "--verify-assets",
    )["lookup"]["asset_audit"]
    assert audit["figure"]["verified"] == 1
    assert Path(audit["figure"]["items"][0]["path"]).is_relative_to(evidence)
    assert (manifest.read_bytes(), image.read_bytes()) == original


def test_revision_selection_deduplicates_reuse_and_rejects_downgrade(
    archive_fetch, tmp_path
):
    from paper_fetch.delivery.archive_index import rebuild_archive_index

    results, calls, invoke = archive_fetch
    args = ("fetch", DOI)
    results[DOI] = ("complete", "Original source", "Original")
    [first] = invoke(*args)
    origin = json.loads(Path(first["manifest_path"]).read_bytes())

    def replay(revision, grade, parent=origin):
        results[DOI] = (grade, f"Version {revision}", f"Paper {revision}")
        [receipt] = invoke(*args, "--output", str(tmp_path / f"v{revision}.md"))
        manifest = Path(receipt["manifest_path"])
        record = json.loads(manifest.read_bytes())
        assert record["acceptance"]["overall"] == grade
        record.update(
            extraction_revision=revision,
            reextracted_from=dict(
                run_id=parent["run_id"],
                record_id=parent["record_id"],
                snapshot_sha256="a" * 64,
                extraction_revision=parent["extraction_revision"],
                overall=parent["acceptance"]["overall"],
            ),
        )
        manifest.write_text(json.dumps(record))
        return receipt

    preferred = replay(origin["extraction_revision"], "complete")
    downgrade = replay(78, "degraded")
    replay(80, "degraded", json.loads(Path(downgrade["manifest_path"]).read_bytes()))
    merged = rebuild_archive_index(tmp_path)
    for state in ("merged", "corrupt", "absent"):
        if state == "corrupt":
            merged.write_text("[]")
            for path in tmp_path.glob(".paper-fetch-results/*/run-index.json"):
                path.write_text('{"schema_version":2}')
        if state == "absent":
            merged.unlink()
            for path in tmp_path.glob(".paper-fetch-results/*/run-index.json"):
                path.unlink()
        [read] = invoke("lookup", "--doi", DOI)
        assert read["manifest_path"] == preferred["manifest_path"]
        [hit] = invoke(*args, "--reuse-existing")
        assert hit["body_path"] == preferred["body_path"]
        assert (
            hit["resumed_from"]["record_id"]
            == json.loads(Path(preferred["manifest_path"]).read_bytes())["record_id"]
        )
        assert len(calls) == 4
    results[DOI] = PaperFetchFailure("timeout", "Timeout", doi=DOI)
    [fallback] = invoke(*args)
    assert (
        fallback["archive_fallback"]["source_manifest_path"]
        == preferred["manifest_path"]
    )
    Path(preferred["body_path"]).write_text("changed")
    [read] = invoke("lookup", "--doi", DOI)
    assert read["manifest_path"] == first["manifest_path"]
    [hit] = invoke(*args, "--reuse-existing")
    assert hit["body_path"] == first["body_path"]


def test_run_indexes_survive_parallel_writers_and_read_only_lookup(tmp_path):
    import subprocess
    import sys

    from paper_fetch.delivery.archive_index import rebuild_archive_index
    from paper_fetch.delivery.lookup import lookup_receipts
    from tests.paths import REPO_ROOT

    script = """
from paper_fetch.cli import main,fetch_runner
from tests.support.fetch_fixtures import sample_envelope
import sys
fetch_runner.fetch_paper=lambda query,modes,**kw:sample_envelope(doi=query,modes=modes)
raise SystemExit(main(["fetch",sys.argv[1],"--output-dir",sys.argv[2]]))
"""
    dois = [f"10.1000/job-{i}" for i in range(4)]

    def start(doi):
        return subprocess.Popen(
            [sys.executable, "-c", script, doi, str(tmp_path)],
            cwd=REPO_ROOT,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    def finish(job):
        out, errors = job.communicate(timeout=60)
        assert job.returncode == 0, errors
        result = json.loads(out)
        folder = Path(result["manifest_path"]).parents[1]
        index = json.loads((folder / "run-index.json").read_bytes())
        assert set(index["runs"]) == {folder.name}
        return result

    first = finish(start(dois[0]))
    merged = rebuild_archive_index(tmp_path)
    before = merged.read_bytes()
    jobs = [start(doi) for doi in dois[1:]]
    results = [first, *(finish(job) for job in jobs)]
    assert before == merged.read_bytes()
    expected = {r["doi"]: r for r in results}

    def unchanged():
        return {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")}

    for mode in ("incremental", "rebuilt", "broken", "removed"):
        if mode == "rebuilt":
            rebuild_archive_index(tmp_path)
            assert len(json.loads(merged.read_bytes())["runs"]) == 4
        if mode == "broken":
            merged.write_text("{")
            for path in tmp_path.glob(".paper-fetch-results/*/run-index.json"):
                path.write_text("not-json")
        if mode == "removed":
            merged.unlink()
            for path in tmp_path.glob(".paper-fetch-results/*/run-index.json"):
                path.unlink()
        stats = unchanged()
        assert lookup_receipts(dois, [tmp_path]) == expected
        assert unchanged() == stats
        body = Path(first["body_path"])
        content = body.read_bytes()
        body.write_bytes(b"x" * len(content))
        assert dois[0] not in lookup_receipts(dois, [tmp_path])
        body.write_bytes(content)


def test_external_export_and_relocated_manifest_copy(
    archive_fetch, tmp_path, monkeypatch, capsys
):
    from paper_fetch.targeted_assets import context_from_manifest

    results, calls, _ = archive_fetch
    results[DOI] = ("complete", "External delivery", None)
    root = tmp_path / "papers"
    root.mkdir()
    copy = root / "exports" / "copy.json"
    external = tmp_path / "export.md"
    monkeypatch.chdir(root)

    def run(*args, code=0):
        rc = cli.main([str(x) for x in args])
        out = capsys.readouterr()
        assert rc == code, out
        return json.loads(out.out)

    args = ("fetch", DOI, "--asset-profile", "body")
    first = run(
        *args, "--output-dir", root, "--output", "../export.md", "--manifest", copy
    )
    assert first["output_paths"] == [str(external)]
    assert (
        json.loads((Path(first["manifest_path"]).parent / "receipt.json").read_bytes())
        == first
    )
    data = json.loads(copy.read_bytes())
    assert data["delivery_binding"]["manifest_path"] == "exports/copy.json"
    assert data["delivery_binding"]["scope"] == "external"
    assert "output" not in data["request"]["parameters"]
    assert "output_dir" not in data["request"]["parameters"]
    assert all(
        a["scope"] == "archive"
        for a in data["output_artifacts"]
        if a["path"] != str(external)
    )
    assert (
        next(a for a in data["output_artifacts"] if a["path"] == str(external))["scope"]
        == "external"
    )
    external.unlink()
    monkeypatch.chdir(tmp_path)
    moved = root.rename(tmp_path / "moved")
    copy = moved / "exports" / "copy.json"
    hit = run("lookup", "--doi", DOI, "--manifest", copy, "--verify-assets")
    assert hit["lookup"]["fulltext_verified"] and not hit["output_paths"]
    assert Path(hit["body_path"]).is_relative_to(moved)
    assert context_from_manifest(copy).archive_root == moved
    again = run(*args, "--output-dir", moved, "--reuse-existing")
    assert again["body_path"] == hit["body_path"]
    assert not again["output_paths"] and not external.exists()
    assert calls == [DOI]
    data["record_id"] = str(uuid4())
    copy.write_text(json.dumps(data))
    assert (
        run("lookup", "--doi", DOI, "--manifest", copy, code=1)["status"] == "not_found"
    )
    with pytest.raises(ValueError, match="differs"):
        context_from_manifest(copy)


def test_reuse_requires_explicit_full_size_evidence_and_bound_alias(
    archive_fetch, capsys
):

    results, calls, invoke = archive_fetch
    results[DOI] = ("complete", "Unknown tier", None)
    args = ("fetch", DOI, "--asset-profile", "body")
    [first] = invoke(*args)
    [alias] = invoke(*args, "--reuse-existing")
    assert alias["body_path"] == first["body_path"]
    path = Path(alias["manifest_path"])
    data = json.loads(path.read_bytes())
    data["resumed_from"]["record_id"] = str(uuid4())
    path.write_text(json.dumps(data))
    assert pinned(alias, capsys, code=1)["status"] == "not_found"
    [strict] = invoke(*args, "--reuse-existing", "--require-full-size-body-assets")
    assert calls == [DOI, DOI] and "resumed_from" not in strict
    assert strict["target_satisfied"] and strict["acceptance"]["overall"] == "degraded"
    assert "full_size_body_assets_required" in strict["warning_codes"]


@pytest.mark.parametrize("target", ["paper", "supplementary"])
@pytest.mark.parametrize("shared", [False, True])
def test_visual_material_checks_preserve_source_objects_and_file(
    archive_fetch, monkeypatch, tmp_path, target, shared
):
    from paper_fetch.models.schema import FetchEnvelope, SupplementaryResult

    _, _, invoke = archive_fetch
    image = tmp_path / "material.png"
    image.write_bytes(png_bytes())

    def fetch(query, *, modes, **kwargs):
        result = (
            sample_envelope(modes=set(modes), doi=query)
            if target == "paper"
            else FetchEnvelope(doi=query, source="elsevier_xml", target=target)
        )
        result.quality.flags.clear()
        url = "https://example.test/one.png"
        materials = SupplementaryResult(
            operation="download",
            discovery_complete=True,
            identity_verified=True,
            discovery_status="complete",
        )
        result.supplementary = materials
        if target == "paper":
            result.article.assets.append(
                Asset(
                    kind="figure",
                    heading="Figure 1",
                    anchor_key="#main",
                    url=url,
                    download_url=url,
                    path=str(image),
                )
            )
        else:
            materials.assets.append(
                dict(
                    kind="figure",
                    anchor_key="#main",
                    url=url,
                    download_url=url,
                    path=str(image),
                )
            )
        materials.assets.append(
            dict(
                kind="figure",
                anchor_key="#extended",
                url=url if shared else "https://example.test/two.png",
                download_url=url if shared else "https://example.test/two.png",
                path=str(image),
            )
        )
        return result

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    args = (
        ["--asset-profile", "all"]
        if target == "paper"
        else ["--target", "supplementary"]
    )
    [receipt] = invoke("fetch", DOI, *args, code=0 if shared else 1)
    assert receipt["target_satisfied"] is shared
    data = json.loads(Path(receipt["object_index_path"]).read_bytes())
    assert data["inventory_scope"] == target
    assert len({o["object_id"] for o in data["objects"]}) == 2
    [media] = data["media_files"]
    assert (
        media["verification_status"] == "verified"
        and (tmp_path / media["path"]).read_bytes() == png_bytes()
    )
    for obj in data["objects"]:
        rep = obj["representations"][0]
        assert rep["media_id"] == media["media_id"]
        assert ("duplicate_sha256" in rep["suspected_reasons"]) is not shared


def test_old_html_revision_is_not_an_automatic_reuse_candidate(archive_fetch):
    results, calls, invoke = archive_fetch
    results[DOI] = ("complete", "Previous", None)
    [old] = invoke("fetch", DOI)
    path = Path(old["manifest_path"])
    data = json.loads(path.read_bytes())
    assert data["extraction_revision"] == 62
    data["extraction_revision"] = 61
    path.write_text(json.dumps(data))
    results[DOI] = ("complete", "Current", "New reading")
    [current] = invoke("fetch", DOI, "--reuse-existing")
    assert len(calls) == 2 and "resumed_from" not in current
    [hit] = invoke("fetch", DOI, "--reuse-existing")
    assert hit["body_path"] == current["body_path"] and len(calls) == 2

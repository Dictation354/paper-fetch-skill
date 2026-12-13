"""Retained paper delivery through the single and batch CLI entry points."""

import json
from pathlib import Path

import pytest

from paper_fetch import cli
from paper_fetch.cli import fetch_runner
from paper_fetch.manifest import parse_manifest_record
from paper_fetch.models import Asset
from paper_fetch.service import PaperFetchFailure
from tests.support.fetch_fixtures import sample_envelope, sample_resolved_query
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
        envelope = sample_envelope(modes=set(modes), doi=query)
        if title:
            envelope.article.metadata.title = title
        envelope.markdown = f"# Article\n\n{text}\n"
        if kind == "complete":
            envelope.quality.flags.clear()
        if kind == "abstract":
            envelope.quality.content_kind = "abstract_only"
            envelope.quality.has_fulltext = False
        if context.asset_profile == "body":
            path = context.download_dir / "figure.png"
            path.write_bytes(png_bytes(width=320 + sum(text.encode()) % 120))
            envelope.article.assets.append(
                Asset(
                    kind="figure",
                    heading="Figure 1",
                    url="https://example.test/figure.png",
                    path=str(path),
                    downloaded_bytes=path.stat().st_size,
                )
            )
        return envelope

    monkeypatch.setattr(fetch_runner, "build_runtime_env", dict)
    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    monkeypatch.setattr(
        fetch_runner,
        "resolve_paper",
        lambda query, **kwargs: sample_resolved_query(query),
    )

    def invoke(*args, code=0):
        assert cli.main([*args, "--output-dir", str(tmp_path)]) == code
        return [json.loads(line) for line in capsys.readouterr().out.splitlines()]

    return results, calls, invoke


def test_reuse_existing_keeps_query_and_rechecks_assets(archive_fetch):
    results, calls, invoke = archive_fetch
    results[DOI] = ("complete", "First body", None)
    args = ("fetch", "--query", DOI, "--reuse-existing")
    [first] = invoke(*args)
    [hit] = invoke("fetch", "--query", DOI.upper(), "--reuse-existing")
    assert calls == [DOI]
    assert hit["query"] == DOI.upper()
    assert hit["body_path"] == first["body_path"]
    assert hit["manifest_path"] != first["manifest_path"]
    record = parse_manifest_record(json.loads(Path(hit["manifest_path"]).read_text()))
    assert record.request.query == DOI.upper()
    assert hit["resumed_from"]["run_id"] == Path(first["manifest_path"]).parents[1].name

    results[DOI] = ("complete", "With figure", None)
    [with_image] = invoke(*args, "--asset-profile", "body")
    assert "resumed_from" not in with_image
    [again] = invoke(*args, "--asset-profile", "body")
    assert again["body_path"] == with_image["body_path"]
    (Path(with_image["manifest_path"]).parent / "figure.png").write_bytes(b"broken")
    [repaired] = invoke(*args, "--asset-profile", "body")
    assert "resumed_from" not in repaired
    assert calls == [DOI, DOI, DOI]


def test_batch_reuses_archive_before_resolution_and_fetches_only_misses(
    archive_fetch, tmp_path, monkeypatch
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

    monkeypatch.setattr(fetch_runner, "resolve_paper", resolve)
    queries = tmp_path / "papers.txt"
    queries.write_text(f"{DOI}\n{other}\n{DOI.upper()}\n{other}\n")
    args = ("fetch", "--query-file", str(queries), "--reuse-existing")
    rows = {row["index"]: row for row in invoke(*args)}
    assert set(rows) == {1, 2, 3, 4}
    assert rows[1]["body_path"] == rows[3]["body_path"] == old["body_path"]
    assert rows[3]["query"] == DOI.upper()
    assert all("resumed_from" not in rows[i] for i in (2, 4))
    assert all("resumed_from" in row for row in invoke(*args))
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
    new_kind, tmp_path, archive_fetch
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
    for field in ("body_path", "section_index_path", "image_index_path", "acceptance"):
        assert fallback[field] == old[field]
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
        assert "Fresh attempt" in Path(fresh_body.path).read_text()
    assert "Complete body" in Path(old["output_paths"][0]).read_text()
    assert invoke("lookup", "--doi", DOI) == [old]

    if new_kind == "abstract":
        output = tmp_path / "export.md"
        [export] = invoke("fetch", "--query", DOI, "--output", str(output), code=1)
        assert "archive_fallback" not in export
        assert "Fresh attempt" in output.read_text()


def test_archive_uses_newest_compatible_verified_version(archive_fetch):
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
    Path(later_asset.path).write_text("damaged")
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
    tmp_path, archive_fetch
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
    resumed = {row["index"]: row for row in invoke(*args, "--resume-run", prior)}
    assert calls == [DOI, DOI, pending, pending]
    assert all(resumed[i]["resumed_from"]["run_id"] == prior for i in (1, 2))
    assert all(
        resumed[i]["archive_fallback"] == first[i]["archive_fallback"] for i in (1, 2)
    )
    assert "Pending body" in Path(resumed[3]["body_path"]).read_text()

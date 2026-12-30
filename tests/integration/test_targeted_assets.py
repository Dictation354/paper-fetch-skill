"""Real subprocess contracts for selected images, with synthetic HTTP responses."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from paper_fetch.models.objects import descriptors
from tests.paths import REPO_ROOT
from tests.support.asset_delivery_scenarios import GIF, PNG, SOURCE, asset_state

SETUP = textwrap.dedent("""
    from paper_fetch import targeted_assets, service
    from paper_fetch.runtime import RuntimeContext
    from tests.support.asset_delivery_scenarios import ImageTransport, asset_state, SOURCE
    from paper_fetch.resolve.query import ResolvedQuery
    transport = ImageTransport()
    def runtime(**kwargs):
        return RuntimeContext(env={}, transport=transport, clients={}, artifact_mode="none")
    targeted_assets.RuntimeContext = runtime
    service.resolve_paper = lambda query, **kw: ResolvedQuery(query=query, query_kind="doi", doi="10.1000/example", landing_url=SOURCE)
    def forbidden(*args, **kwargs):
        raise AssertionError("Full paper fetch is forbidden for fetch-assets")
    service.fetch_paper = forbidden
""")


CLI_ENTRY = textwrap.dedent("""
    import sys
    from paper_fetch import cli
    from paper_fetch.cli import subcommands
    subcommands.RuntimeContext = runtime
    raise SystemExit(cli.main(sys.argv[1:]))
""")


def run_cli(tmp_path, *arguments, script=SETUP + CLI_ENTRY):
    return subprocess.run(
        [sys.executable, "-c", script, *arguments],
        cwd=REPO_ROOT,
        env={
            **os.environ,
            "PYTHONPATH": str(REPO_ROOT / "src") + os.pathsep + str(REPO_ROOT),
            "TMPDIR": str(tmp_path),
        },
        capture_output=True,
        text=True,
        timeout=30,
    )


def compact_receipt(process, exit_code):
    assert process.returncode == exit_code, process.stderr
    (line,) = process.stdout.splitlines()
    receipt = json.loads(line)
    assert receipt["schema_version"] == 2
    assert receipt["contract"] == "paper-fetch/asset-receipt"
    return receipt


def read_details(receipt):
    path = Path(receipt["details_path"])
    assert path.is_absolute()
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("compact", [False, True])
@pytest.mark.parametrize("archive", [False, True])
def test_cli_fetch_assets_json_and_files_survive_process_exit(
    tmp_path, archive, compact
):
    arguments = ["fetch-assets", "--query", "10.1000/example", "--kind", "formula"]
    destination = tmp_path / "images#archive"
    if archive:
        arguments += ["--output-dir", str(destination)]
    if compact:
        arguments.append("--compact")
    process = run_cli(tmp_path, *arguments)
    assert process.returncode == 0, process.stderr
    payload = compact_receipt(process, 0) if compact else json.loads(process.stdout)
    assert payload["doi"] == "10.1000/example"
    assert payload["status"] == "ok"
    paths = [Path(item["path"]) for item in payload["results"]]
    assert len(paths) == 3
    for path in paths:
        assert path.is_absolute() and path.read_bytes() == GIF
        if archive:
            assert path.parent == destination
    if compact:
        details = read_details(payload)
        details_dir = Path(payload["details_path"]).parent
        if archive:
            assert details_dir == destination
        else:
            assert details_dir.parent == tmp_path
            assert all(path.is_relative_to(details_dir) for path in paths)
        assert [item["path"] for item in details["results"]] == [str(p) for p in paths]
        assert all(
            set(item)
            == {
                "asset_id",
                "object_id",
                "download_tier",
                "preview_accepted",
                "path",
                "status",
                "size",
                "sha256",
            }
            for item in payload["results"]
        )
    else:
        details = payload
        assert "details_path" not in payload
    assert details["source_url"] == SOURCE
    assert details["temporary"] is not archive
    assert all("caption" in item for item in details["results"])


def test_compact_partial_receipt_keeps_per_image_failure_in_details(tmp_path):
    setup = SETUP + 'transport.fail.add("https://example.test/math-2.gif")\n'
    process = run_cli(
        tmp_path,
        "fetch-assets",
        "--query",
        "10.1000/example",
        "--kind",
        "formula",
        "--compact",
        script=setup + CLI_ENTRY,
    )
    receipt = compact_receipt(process, 1)
    assert receipt["status"] == "partial"
    success, reused, failure = receipt["results"]
    assert reused["status"] == "ok" and reused["asset_id"] != success["asset_id"]
    assert Path(reused["path"]) == Path(success["path"])
    for item in (success, reused):
        assert (item["size"], item["sha256"]) == (
            len(GIF),
            hashlib.sha256(GIF).hexdigest(),
        )
    assert success["status"] == "ok" and Path(success["path"]).read_bytes() == GIF
    assert failure == {
        "asset_id": next(
            a["asset_id"]
            for a in asset_state().assets
            if a["url"].endswith("math-2.gif")
        ),
        "status": "failed",
        "reason": "asset_download_failed",
    }
    assert read_details(receipt)["results"][2]["failures"]


@pytest.mark.parametrize(
    "flag,value,expected",
    [
        (
            "--asset-url",
            "https://user:password-value@example.test/unknown.gif?token=signed-value",
            "https://example.test/unknown.gif?[redacted]",
        ),
        ("--kind", "table", "table"),
    ],
)
def test_compact_unmatched_selector_reports_failure(tmp_path, flag, value, expected):
    process = run_cli(
        tmp_path,
        "fetch-assets",
        "--query",
        "10.1000/example",
        flag,
        value,
        "--compact",
    )
    receipt = compact_receipt(process, 1)
    assert receipt["status"] == "error"
    assert receipt["results"] == [
        {
            "selector": expected,
            "status": "failed",
            "reason": "asset_not_found",
        }
    ]
    assert read_details(receipt)["results"] == receipt["results"]


@pytest.mark.parametrize(
    "query,doi", [("10.1000/example", "10.1000/example"), ("https://[", None)]
)
def test_compact_command_failure_reports_short_redacted_reason(tmp_path, query, doi):
    setup = SETUP + textwrap.dedent(r"""
        from paper_fetch.failure import FailureDiagnostics
        from paper_fetch.providers.base import ProviderFailure
        def fail(*args, **kwargs):
            raise ProviderFailure(
                "auth_required",
                "Sign in at https://user:password-value@example.test/?token=signed-value\n"
                "Authorization: Basic header-value " + "Long diagnostics. " * 100,
                diagnostics=FailureDiagnostics(details={"Authorization": "nested-value", "stage_note": "sign in"}),
            )
        service.resolve_paper = fail
    """)
    process = run_cli(
        tmp_path,
        "fetch-assets",
        "--query",
        query,
        "--kind",
        "formula",
        "--compact",
        script=setup + CLI_ENTRY,
    )
    receipt = compact_receipt(process, 1)
    assert receipt["doi"] == doi
    assert receipt["status"] == "auth_required" and receipt["results"] == []
    assert receipt["reason"].startswith("Sign in at https://example.test/")
    assert receipt["reason"].endswith("...") and len(receipt["reason"]) <= 300
    details = read_details(receipt)
    assert details["reason"].endswith("Long diagnostics. " * 100)
    assert details["details"] == {"stage_note": "sign in"}
    for secret in ("password-value", "signed-value", "header-value", "nested-value"):
        assert secret not in process.stdout + process.stderr + json.dumps(details)


def test_compact_invalid_kind_is_a_usage_error(tmp_path):
    process = run_cli(
        tmp_path,
        "fetch-assets",
        "--query",
        "10.1000/example",
        "--kind",
        "supplementary",
        "--compact",
    )
    assert process.returncode == 2
    assert not process.stdout
    assert "invalid choice" in process.stderr


def test_cli_manifest_images_do_not_fetch_source_again(tmp_path):
    # First process produces the durable identity/index; the next only downloads selected images.
    seed = SETUP + textwrap.dedent(r"""
        import sys
        from paper_fetch import cli
        from paper_fetch.cli import fetch_runner
        from paper_fetch.providers.base import ProviderContent
        from tests.support.fetch_fixtures import sample_envelope
        def fetch(*args, **kwargs):
            envelope = sample_envelope(modes={"article", "markdown"})
            envelope._asset_context = asset_state()
            envelope._asset_context.provider = "elsevier"
            envelope._asset_context.assets = targeted_assets.image_index([
                *envelope._asset_context.assets,
                *targeted_assets.discover_content_images(
                    ProviderContent(
                        route_kind="xml", content_type="application/xml", source_url=SOURCE,
                        body=b'<article><body><table-wrap><graphic href="table.png"/></table-wrap></body></article>',
                    ),
                    provider="",
                ),
            ])
            envelope.markdown = (
                "# Example Article\n"
                "![Formula](https://example.test/math-1.gif) ![Formula](https://example.test/math-1.gif)\n"
                "![Figure](https://example.test/fig1.png) ![Figure](https://example.test/fig1.png)\n"
                "![Table](https://example.test/table.png)\n"
                "![Figure](https://example.test/fig1.png)\n"
            )
            for asset in envelope._asset_context.assets:
                asset["caption"] = (asset["asset_id"] + " long caption. ") * 100
            return envelope
        fetch_runner.fetch_paper = fetch
        fetch_runner.build_runtime_env = lambda: {}
        raise SystemExit(cli.main(sys.argv[1:]))
    """)
    first = run_cli(
        tmp_path,
        "fetch",
        "--query",
        "10.1000/example",
        "--output-dir",
        str(tmp_path / "paper"),
        script=seed,
    )
    assert first.returncode == 0, first.stderr
    paper = json.loads(first.stdout)
    manifest = Path(paper["manifest_path"])
    original = manifest.read_bytes()
    manifest.write_text(json.dumps(dict(json.loads(original), schema_version=3)))
    assert (
        run_cli(
            tmp_path, "fetch-assets", "--manifest", str(manifest), "--kind", "formula"
        ).returncode
        == 1
    )
    manifest.write_bytes(original)
    index = json.loads(Path(paper["object_index_path"]).read_text(encoding="utf-8"))
    selected = [item for item in list(descriptors(index)) if item["kind"] == "formula"]
    assert len(selected) == 3
    selected = [selected[0], selected[2]]
    fetch = SETUP + textwrap.dedent("""
        def reject_source(*args, **kwargs):
            raise AssertionError("Manifest download fetched the article again")
        targeted_assets._load_source = reject_source
        service.resolve_paper = reject_source
    """)
    result = run_cli(
        tmp_path,
        "fetch-assets",
        "--manifest",
        paper["manifest_path"],
        "--compact",
        "--asset-id",
        selected[0]["asset_id"],
        "--asset-id",
        selected[1]["asset_id"],
        "--output-dir",
        str(tmp_path / "images"),
        script=fetch + CLI_ENTRY,
    )
    receipt = compact_receipt(result, 0)
    assert receipt["doi"] == paper["doi"] == "10.1000/example"
    assert [item["asset_id"] for item in receipt["results"]] == [
        item["asset_id"] for item in selected
    ]
    assert all(Path(item["path"]).read_bytes() == GIF for item in receipt["results"])
    assert "long caption" not in result.stdout
    assert [item["caption"] for item in read_details(receipt)["results"]] == [
        item["caption"] for item in selected
    ]
    formula, other_formula = receipt["results"]
    assert formula["kind"] == "formula" and formula["lines"] == [2]
    assert set(other_formula) == {
        "asset_id",
        "object_id",
        "download_tier",
        "preview_accepted",
        "path",
        "status",
        "size",
        "sha256",
    }

    for kind, lines in (("figure", [3, 5]), ("table", [4])):
        process = run_cli(
            tmp_path,
            "fetch-assets",
            "--manifest",
            paper["manifest_path"],
            "--compact",
            "--kind",
            kind,
            script=fetch + CLI_ENTRY,
        )
        compact = compact_receipt(process, 0)
        (item,) = compact["results"]
        for payload in (compact, read_details(compact)):
            assert payload["source_manifest_path"] == paper["manifest_path"]
            assert (
                payload["object_index_sha256"]
                == hashlib.sha256(
                    Path(paper["object_index_path"]).read_bytes()
                ).hexdigest()
            )
        (full,) = read_details(compact)["results"]
        indexed = next(
            asset for asset in list(descriptors(index)) if asset["kind"] == kind
        )
        assert item == {
            "asset_id": indexed["asset_id"],
            "object_id": indexed["object_id"],
            "download_tier": full["download_tier"],
            "preview_accepted": full["preview_accepted"],
            "kind": kind,
            "lines": lines,
            "status": "ok",
            "path": full["path"],
            "size": len(PNG),
            "sha256": hashlib.sha256(PNG).hexdigest(),
        }
        assert full["body_positions"] == indexed["body_positions"]
        assert Path(item["path"]).read_bytes() == PNG


def test_manifest_selects_shared_figure_urls_in_source_order(tmp_path):
    # Produce both the manifest and positions via the fetch CLI, then reopen in a fresh process.
    seed = SETUP + textwrap.dedent(r"""
        import sys
        from paper_fetch import cli
        from paper_fetch.cli import fetch_runner
        from tests.support.fetch_fixtures import sample_envelope
        from paper_fetch.providers.base import ProviderContent
        def fetch(*args, **kwargs):
            envelope = sample_envelope(modes={"article", "markdown"})
            state = asset_state()
            state.provider = "elsevier"
            source = b'<article><figure id="f1"><img src="/fig1.png"/><figcaption>Figure 1. First observation.</figcaption></figure><figure id="f2"><img src="/fig1.png"/><figcaption>Figure 2. Second observation.</figcaption></figure></article>'
            state.assets = targeted_assets.discover_content_images(ProviderContent(route_kind="html", content_type="text/html", source_url=SOURCE, body=source), provider="", article_identity=state.doi)
            envelope._asset_context = state
            envelope.markdown = "# Example Article\n\n![Figure 1](https://example.test/fig1.png)\n\n![Figure 2](https://example.test/fig1.png)\n"
            return envelope
        fetch_runner.fetch_paper = fetch
        fetch_runner.build_runtime_env = lambda: {}
        raise SystemExit(cli.main(sys.argv[1:]))
    """)
    first = run_cli(
        tmp_path,
        "fetch",
        "--query",
        "10.1000/example",
        "--output-dir",
        str(tmp_path / "paper"),
        script=seed,
    )
    assert first.returncode == 0, first.stderr
    paper = json.loads(first.stdout)
    path = Path(paper["object_index_path"])
    index = json.loads(path.read_text())
    left, right = list(descriptors(index))
    assert left["asset_id"] != right["asset_id"]
    url = left["url"]
    assert right["url"] == url

    def select(*args, setup=SETUP, code=0):
        process = run_cli(
            tmp_path,
            "fetch-assets",
            "--manifest",
            paper["manifest_path"],
            *args,
            script=setup + CLI_ENTRY,
        )
        assert process.returncode == code, process.stderr
        payload = json.loads(process.stdout)
        assert payload["source_manifest_path"] == paper["manifest_path"]
        assert (
            payload["object_index_sha256"]
            == hashlib.sha256(path.read_bytes()).hexdigest()
        )
        return payload["results"]

    (one,) = select("--asset-id", right["asset_id"])
    assert one["anchor_key"] == "#f2" and one["body_positions"][0]["line"] == 5
    both = select("--asset-url", url)
    assert [row["asset_id"] for row in both] == [left["asset_id"], right["asset_id"]]
    assert [row["body_positions"][0]["line"] for row in both] == [3, 5]
    assert both[0]["path"] == both[1]["path"]

    # A verified local representation for one object cannot supply a different original.
    saved = path.parent / "historical.png"
    saved.write_bytes(Path(both[0]["path"]).read_bytes())
    left["path"] = saved.relative_to(tmp_path / "paper").as_posix()
    left["scope"] = "archive"
    right["full_size_url"] = SOURCE + "/original.png"
    index["objects"][0]["representations"][0].update(
        media_id="media-test", acquisition_status="available", binding_status="verified"
    )
    index["objects"][0]["representations"][0]["source_locator"]["download_url"] = url
    index["media_files"].append(
        dict(
            media_id="media-test",
            path=left["path"],
            scope="archive",
            sha256=hashlib.sha256(saved.read_bytes()).hexdigest(),
            byte_count=saved.stat().st_size,
            verification_status="verified",
        )
    )
    index["objects"][1]["representations"][0]["source_locator"]["full_size_url"] = (
        right["full_size_url"]
    )
    path.write_text(json.dumps(index))
    rejected = run_cli(
        tmp_path,
        "fetch-assets",
        "--manifest",
        paper["manifest_path"],
        "--asset-id",
        left["asset_id"],
    )
    assert rejected.returncode == 1 and "Unverified JSON artifact" in rejected.stderr
    manifest = Path(paper["manifest_path"])
    record = json.loads(manifest.read_bytes())
    artifact = next(
        a for a in record["output_artifacts"] if a["kind"] == "object_index"
    )
    artifact.update(
        size=path.stat().st_size, sha256=hashlib.sha256(path.read_bytes()).hexdigest()
    )
    record["output_artifacts"].append(
        dict(
            artifact,
            path=left["path"],
            kind="local_asset",
            size=saved.stat().st_size,
            sha256=hashlib.sha256(saved.read_bytes()).hexdigest(),
        )
    )
    manifest.write_text(json.dumps(record))
    (old,) = select("--asset-id", left["asset_id"])
    data = Path(old["path"]).read_bytes()
    assert (old["size"], old["sha256"]) == (len(data), hashlib.sha256(data).hexdigest())
    assert old["caption"] == left["caption"] and old["status"] == "ok"
    failure_setup = (
        SETUP + f"transport.fail.update({[url, right['full_size_url']]!r})\n"
    )
    success, failure = select("--asset-url", url, setup=failure_setup, code=1)
    assert [
        (r["status"], r["caption"], r["body_positions"][0]["line"])
        for r in (success, failure)
    ] == [
        ("ok", "Figure 1. First observation.", 3),
        ("failed", "Figure 2. Second observation.", 5),
    ]
    assert failure["failures"][0]["anchor_key"] == "#f2"

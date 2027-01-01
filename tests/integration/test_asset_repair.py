"""Pinned CLI reads, repair deliveries and rechecks with controlled network boundaries."""

import json
from pathlib import Path

import pytest

from paper_fetch import cli, targeted_assets
from paper_fetch.cli import fetch_runner
from paper_fetch.tracing import trace_event
from tests.support.fetch_fixtures import plos_envelope, sample_envelope

DOI = "10.1073/pnas.2513381122"


def invoke(capsys, *args, code=0):
    assert cli.main(list(map(str, args))) == code
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def test_missing_rechecks_hashes_and_never_reuses_a_different_snapshot(
    tmp_path, monkeypatch, capsys
):
    calls = []

    def fetch(query, *, modes, context, **kwargs):
        path = context.download_dir / "file.png"
        from tests.support.wiley_page_assets import png_bytes

        path.write_bytes(png_bytes())
        return plos_envelope(modes=modes, doi=query, figure=path)

    def download(state, items, output, runtime):
        assert len(items) == 1 and "path" not in items[0]
        calls.append(state.source_manifest_path)
        path = output / "new.png"
        from tests.support.wiley_page_assets import png_bytes

        path.write_bytes(png_bytes(width=1200))
        return {
            "assets": [{**items[0], "path": str(path), "download_tier": "full_size"}]
        }

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    monkeypatch.setattr(targeted_assets, "_download_selected", download)
    output = tmp_path / "repairs"
    snapshots = []
    for number in ("first", "other"):
        [receipt] = invoke(
            capsys,
            "fetch",
            DOI,
            "--asset-profile",
            "body",
            "--output-dir",
            tmp_path / number,
        )
        manifest = Path(receipt["manifest_path"])
        snapshots.append(str(manifest))
        original = manifest.read_bytes()
        local = (
            tmp_path
            / number
            / Path(
                json.loads(Path(receipt["object_index_path"]).read_bytes())[
                    "media_files"
                ][0]["path"]
            )
        )
        local.write_bytes(b"corrupt!")
        args = (
            "fetch-assets",
            "--missing",
            "--manifest",
            manifest,
            "--output-dir",
            output,
        )
        [done] = invoke(capsys, *args)
        assert done["before"]["figure"]["corrupt"] == 1
        assert done["after"]["figure"]["verified"] == 1
        [again] = invoke(capsys, *args, "--compact")
        assert "items" not in again["after"]["figure"]
        assert json.loads(Path(again["receipt_path"]).read_bytes())["after"]["figure"][
            "items"
        ]
        assert again["receipt_path"] != done["receipt_path"] and not again["executed"]
        assert local.read_bytes() == b"corrupt!" and original == manifest.read_bytes()
        [checked] = invoke(
            capsys,
            "lookup",
            "--doi",
            DOI,
            "--manifest",
            manifest,
            "--verify-assets",
            "--evidence-dir",
            output,
        )
        assert (
            checked["lookup"]["asset_audit"]["satisfied"]
            and checked["lookup"]["assets"][0]["status"] == "corrupt"
        )
    assert calls == snapshots
    Path(done["after"]["figure"]["items"][0]["path"]).write_bytes(b"corrupt")
    listing = tmp_path / "list"
    listing.write_text("\n".join(snapshots))
    summary = tmp_path / "summary.json"
    batch = invoke(
        capsys,
        "fetch-assets",
        "--missing",
        "--manifest-list",
        listing,
        "--output-dir",
        output,
        "--batch-summary",
        summary,
    )
    assert [r["executed"] for r in batch] == [False, True]
    assert json.loads(summary.read_text())["executed"] == 1
    assert calls == [*snapshots, snapshots[-1]]
    Path(receipt["object_index_path"]).write_bytes(b"{}")
    [bad] = invoke(capsys, *args, code=1)
    assert bad["failures"][0]["reason"] == "snapshot_verification_failed"
    assert len(calls) == 3


def test_repair_only_supplements_and_preserve_read_only_intent(
    tmp_path, monkeypatch, capsys
):
    from paper_fetch.providers.plos import PlosClient
    from paper_fetch.workflow import supplementary
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
    from tests.support.fetch_fixtures import sample_resolved_query
    from tests.support.supplementary import DOI as doi
    from tests.support.supplementary import META, XML_URL

    calls = []
    attachment = "https://journals.plos.org/plosone/supp.csv"
    contents = b"trial,rate\n1,42\n"
    xml = f"""<article xmlns:xlink="http://www.w3.org/1999/xlink"><front><article-meta>
        <article-id pub-id-type="doi">{doi}</article-id>
        </article-meta></front><body>
        <supplementary-material id="S1" xlink:href="{attachment}">
        <label>Supplementary data</label>
        </supplementary-material></body></article>""".encode()
    monkeypatch.setattr(
        supplementary,
        "resolve_query_with_session_cache",
        lambda query, **_: sample_resolved_query(query),
    )
    monkeypatch.setattr(
        supplementary,
        "fetch_metadata_for_resolved_query",
        lambda *args, **kwargs: (META, "plos", []),
    )

    def fetch(query, *, target, modes, context, strategy, render, **kwargs):
        calls.append(target)
        if target == "paper":
            return plos_envelope(modes=modes, doi=query, render=render)
        transport = FixtureHtmlTransport(
            {
                XML_URL: http_response(XML_URL, xml, "application/xml"),
                attachment: http_response(attachment, contents, "text/csv"),
            }
        )
        client = PlosClient(transport, {})
        monkeypatch.setattr(context, "get_clients", lambda: {"plos": client})
        return supplementary.fetch_supplementary(
            query, strategy=strategy, context=context, modes=modes
        )

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    [receipt] = invoke(capsys, "fetch", doi, "--output-dir", tmp_path / "paper")
    args = (
        "fetch-assets",
        "--missing",
        "--manifest",
        receipt["manifest_path"],
        "--output-dir",
        tmp_path / "repairs",
    )
    [first] = invoke(capsys, *args)
    assert not first["executed"]
    [done] = invoke(capsys, *args, "--asset-profile", "all")
    assert done["after"]["supplementary"]["verified"] == 1
    material = json.loads(Path(done["supplementary_manifest_path"]).read_bytes())
    assert material["acceptance"]["overall"] == "complete"
    assert material["acceptance"]["fidelity"]["delivery_issue_codes"] == []
    [again] = invoke(capsys, *args, "--asset-profile", "all")
    assert not again["executed"]
    assert calls == ["paper", "supplementary"]
    # A second valid independent delivery disagrees on the same source key.
    contents = b"trial,rate\n1,47\n"
    other = tmp_path / "other"
    invoke(capsys, *args[:-1], other, "--asset-profile", "all")
    [conflict] = invoke(
        capsys, *args, "--asset-profile", "all", "--evidence-dir", other, code=1
    )
    assert conflict["after"]["supplementary"]["unverified"] == 1
    assert conflict["remaining"][0]["reason"] == "inventory_conflict"
    assert not conflict["executed"]


def test_provider_denials_batch_summary_and_resume(tmp_path, monkeypatch, capsys):
    calls = []

    def fetch(query, *, modes, render, **kwargs):
        calls.append(query)
        env = plos_envelope(modes=modes, doi=query, render=render)
        if query.startswith("10.1073/"):
            env.quality.has_fulltext = False
            env.quality.content_kind = "abstract_only"
            env.trace = [
                trace_event(
                    "fulltext",
                    "pnas_html",
                    "fail",
                    provider="pnas",
                    route="browser_html",
                    code="publisher_access_denied",
                )
            ]
        return env

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    dois = [f"10.1073/pnas.{n}" for n in range(101, 111)]
    other = "10.1126/science.example"
    queries = tmp_path / "queries"
    queries.write_text("\n".join([dois[0], *dois, other]))
    summary = tmp_path / "summary.json"
    args = ("fetch", "--query-file", queries, "--output-dir", tmp_path / "out")
    results = invoke(
        capsys, *args, "--stop-after-denials", 2, "--batch-summary", summary, code=1
    )
    assert calls == [*dois[:2], other]
    results.sort(key=lambda row: row["index"])
    assert all(
        r["status"] == "aborted" and r["error"]["code"] == "provider_access_paused"
        for r in results[3:-1]
    )
    counts = json.loads(summary.read_text())
    assert [
        counts[k]
        for k in (
            "inputs",
            "distinct_dois",
            "executed",
            "reused",
            "not_scheduled",
            "paused",
            "cancelled",
        )
    ] == [12, 11, 3, 1, 8, 8, 0]
    run = Path(results[0]["manifest_path"]).parents[1].name
    calls.clear()
    invoke(capsys, *args, "--resume-run", run, code=1)
    assert calls == dois


@pytest.mark.parametrize(
    "args",
    [
        ["fetch-assets", "--manifest", "x", "--missing"],
        ["fetch-assets", "--query", DOI, "--missing", "--output-dir", "out"],
        ["fetch-assets", "--manifest", "x", "--missing", "--kind", "figure"],
        ["fetch", "--query-file", "x", "--stop-after-denials", "0"],
    ],
)
def test_invalid_repair_or_threshold(args):
    with pytest.raises(SystemExit) as error:
        cli.main(args)
    assert error.value.code == 2


def test_repair_cancel_stops_dispatch_and_persists_each_receipt(
    tmp_path, monkeypatch, capsys
):
    from paper_fetch.http import RequestCancelledError

    def fetch(query, *, modes, **kwargs):
        return plos_envelope(
            modes=modes,
            doi=query,
            blocks='<fig id="f1"><label>Figure 1</label><graphic href="https://example.org/fig.png"/></fig>',
        )

    def cancel(*args):
        raise RequestCancelledError("cancelled")

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    monkeypatch.setattr(targeted_assets, "_download_selected", cancel)
    [receipt] = invoke(capsys, "fetch", DOI, "--output-dir", tmp_path / "paper")
    listing = tmp_path / "list"
    listing.write_text((receipt["manifest_path"] + "\n") * 2)
    summary = tmp_path / "summary.json"
    rows = invoke(
        capsys,
        "fetch-assets",
        "--missing",
        "--manifest-list",
        listing,
        "--output-dir",
        tmp_path / "repairs",
        "--asset-profile",
        "body",
        "--batch-summary",
        summary,
        code=1,
    )
    assert [r["stage"] for r in rows] == ["cancelled", "not_scheduled"]
    assert all(Path(r["receipt_path"]).is_file() for r in rows)
    counts = json.loads(summary.read_bytes())
    assert counts["cancelled"] == counts["not_scheduled"] == 1
    assert counts["unavailable"] == 0


def test_non_denials_reset_the_publisher_counter(tmp_path, monkeypatch, capsys):
    outcomes = [
        "denied",
        "abstract",
        "denied",
        "timeout",
        "denied",
        "pdf",
        "denied",
        "denied",
        "paused",
    ]
    calls = []

    def fetch(query, *, modes, **kwargs):
        value = outcomes[len(calls)]
        calls.append(query)
        env = sample_envelope(modes=modes, doi=query)
        if value != "pdf":
            env.quality.has_fulltext = False
            env.quality.content_kind = "abstract_only"
        if value != "abstract":
            env.trace = [
                trace_event(
                    "fulltext",
                    "pnas_html",
                    "fail",
                    provider="pnas",
                    route="browser_html",
                    code="publisher_access_denied" if value != "timeout" else "timeout",
                    retryable=value == "timeout",
                    error_category="timeout" if value == "timeout" else None,
                )
            ]
        return env

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    queries = tmp_path / "dois"
    queries.write_text("\n".join(f"10.1073/pnas.{k}" for k in range(len(outcomes))))
    summary = tmp_path / "summary.json"
    invoke(
        capsys,
        "fetch",
        "--query-file",
        queries,
        "--output-dir",
        tmp_path / "out",
        "--stop-after-denials",
        2,
        "--batch-summary",
        summary,
        code=1,
    )
    counts = json.loads(summary.read_bytes())
    assert counts["executed"] == len(calls) == 8 and counts["not_scheduled"] == 1
    assert counts["retryable_transport"] == 1 and counts["access_denied"] == 5


def test_pnas_indexed_single_rendition_and_unconfirmed_preview(
    tmp_path, monkeypatch, capsys
):
    from paper_fetch.providers.pnas import PnasClient
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.workflow.acceptance.source_audit import audit_source
    from paper_fetch.workflow.rendering import build_fetch_envelope
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
    from tests.support.silverchair import build_html_payload
    from tests.support.wiley_page_assets import png_bytes

    page = f"https://www.pnas.org/doi/full/{DOI}"
    url = f"https://www.pnas.org/cms/{DOI}/asset/key/assets/images/medium/table.png"
    prose = "The protocol recorded each observation before releasing the data. " * 20
    html = f"""<article><h1>Measurements</h1><section id="bodymatter">
        <h2>Results</h2><p>{prose}</p>
        <figure class="table preview" id="old"><img src="{url}"></figure>
        <figure class="table" id="t1"><img src="{url}"></figure>
    </section></article>"""

    def fetch(query, *, modes, render, **kwargs):
        publisher = PnasClient(FixtureHtmlTransport({}), {})
        meta = {"doi": query, "title": "Measurements"}
        raw = build_html_payload(publisher, html, page, meta)
        article = publisher.to_article_model(meta, raw)
        article.source_evidence = audit_source(raw.content, article)
        assert not article.source_evidence["checks"]["issues"]
        return build_fetch_envelope(article, modes=modes, render=render)

    monkeypatch.setattr(fetch_runner, "fetch_paper", fetch)
    [receipt] = invoke(capsys, "fetch", DOI, "--output-dir", tmp_path / "paper")
    transport = FixtureHtmlTransport(
        {url: http_response(url, png_bytes(), "image/png")}
    )
    client = PnasClient(transport, {})
    monkeypatch.setattr(RuntimeContext, "get_clients", lambda self: {"pnas": client})
    [result] = invoke(
        capsys,
        "fetch-assets",
        "--manifest",
        receipt["manifest_path"],
        "--missing",
        "--asset-profile",
        "body",
        "--output-dir",
        tmp_path / "repairs",
        code=1,
    )
    assert result["status"] == "partial"
    assert result["after"]["table"]["verified"] == 1
    assert result["after"]["table"]["items"][1]["download_tier"] == "preview"
    [failure] = result["failures"]
    assert failure["reason"] == "no_download_candidate"
    assert failure["candidate_reason"] == "original_or_single_rendition_unconfirmed"
    assert [c["url"] for c in transport.calls] == [url]

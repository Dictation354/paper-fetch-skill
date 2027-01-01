"""Fixed HTTP responses exercise Nature resolution and per-paper CLI delivery."""

import json
from pathlib import Path

import pytest

from paper_fetch import cli, runtime
from paper_fetch.cli import fetch_runner
from paper_fetch.providers import _springer_dom
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response

DOI = "10.1038/s41586-026-12345-x"
URL = "https://www.nature.com/articles/s41586-026-12345-x"
CROSSREF_URL = "https://api.crossref.org/works/10.1038%2Fs41586-026-12345-x"
TITLE = "Café measurements across independent samples"
INTRO = "The café experiment compared independent samples under controlled conditions."


def test_nature_url_and_doi_share_one_fetch_and_deliver_timed_sections(
    tmp_path, capsys, monkeypatch
):
    calibration = " ".join(["Metrics quantify the calibration drift."] * 40)
    html = f"""
    <html><head>
    <meta name="citation_doi" content="{DOI}">
    <meta name="citation_title" content="{TITLE}">
    </head><body><article><h1>{TITLE}</h1>
    <div class="c-article-body main-content">
    <section data-title="Main"><h2>Main</h2><p>{(INTRO + " ") * 30}</p></section>
    <section data-title="Results"><h2>Results</h2>
    <p>{"The measurements showed consistent differences among samples. " * 30}</p>
    </section>
    <section><h2>Permissions</h2>
    <section><h3>Metrics</h3><div class="c-article-metrics-bar__wrapper">
    <ul class="c-article-metrics-bar"><li data-test="access-count"><p class="c-article-metrics-bar__count">Toolbar access count</p><p id="metrics-calibration">{calibration}</p></li></ul>
    <p aria-hidden="true" id="evaluation-metrics">Metrics determine the sample size.</p>
    <figure><img src="/diagram.png" alt="Diagram"></figure></div></section>
    <p>Parent continuation after measurements.</p>
    <section><h3>Metrics</h3><p class="share-metrics">Permissions vary by group.</p></section>
    </section><section><h2>A nonstandard conclusion</h2><p>Final observation.</p></section>
    </div></article></body></html>
    """
    message = {"DOI": DOI, "URL": URL, "title": [TITLE], "publisher": "Springer Nature"}
    transport = FixtureHtmlTransport(
        {
            URL: http_response(
                URL, html.encode("cp1252"), "text/html; charset=windows-1252"
            ),
            CROSSREF_URL: http_response(
                CROSSREF_URL,
                json.dumps({"message": message}).encode(),
                "application/json",
            ),
        }
    )
    monkeypatch.setattr(fetch_runner, "build_runtime_env", lambda: {})
    monkeypatch.setattr(
        runtime, "build_http_transport_for_context", lambda *a, **k: transport
    )
    parsed = []
    parse_metadata = _springer_dom.parse_html_metadata

    def record_parse(text, url, original):
        assert original.h1.get_text(strip=True) == TITLE
        parsed.append(url)
        return parse_metadata(text, url, original)

    monkeypatch.setattr(_springer_dom, "parse_html_metadata", record_parse)

    assert cli.main(["resolve", "--query", URL]) == 0
    assert json.loads(capsys.readouterr().out)["doi"] == DOI
    assert transport.calls == []

    queries = tmp_path / "queries.txt"
    queries.write_text(f"{URL}\n{DOI}\n", encoding="utf-8")
    assert (
        cli.main(
            [
                "fetch",
                "--progress",
                "text",
                "--query-file",
                str(queries),
                "--batch-concurrency",
                "2",
                "--save-source-snapshot",
                "--output-dir",
                str(tmp_path / "papers"),
            ]
        )
        == 0
    )
    captured = capsys.readouterr()
    assert "fetching" in captured.err and "scope=fulltext" in captured.err
    receipts = [json.loads(line) for line in captured.out.splitlines()]
    assert [receipt["query"] for receipt in receipts] == [URL, DOI]
    assert [call["url"] for call in transport.calls] == [CROSSREF_URL, URL]
    assert parsed == [URL]

    for receipt in receipts:
        assert receipt["doi"] == DOI and receipt["source"] == "springer_html"
        diagnostics = json.loads(
            Path(receipt["diagnostic_paths"][-1]).read_text(encoding="utf-8")
        )
        identity = diagnostics["diagnostics"]["identity"]
        assert (identity["status"], identity["method"], identity["observed_doi"]) == (
            "match",
            "doi",
            DOI,
        )
        section_path = Path(receipt["section_index_path"])
        sections = json.loads(section_path.read_text(encoding="utf-8"))["sections"]
        lines = Path(receipt["body_path"]).read_text(encoding="utf-8").splitlines()
        main = next(section for section in sections if section["title"] == "Main")
        selected = lines[main["start_line"] - 1 : main["end_line"]]
        assert selected[0] == "## Main"
        assert INTRO in "\n".join(selected)
        assert "## Results" not in selected
        full = "\n".join(lines)
        expected = [
            "## Permissions",
            "### Metrics",
            "Metrics determine the sample size.",
            "](" + URL.rsplit("/articles/", 1)[0] + "/diagram.png)",
            "Parent continuation after measurements.",
            "### Metrics",
            "Permissions vary by group.",
            "## A nonstandard conclusion",
            "Final observation.",
        ]
        pos = 0
        for fragment in expected:
            pos = full.index(fragment, pos) + len(fragment)
        assert full.count("### Metrics") == 2
        assert full.count(calibration) == 1
        assert "Toolbar access count" not in full
        manifest = json.loads(
            Path(receipt["manifest_path"]).read_text(encoding="utf-8")
        )
        assert manifest["schema_version"] == 7
        section_artifact = next(
            a for a in manifest["output_artifacts"] if a["kind"] == "section_index"
        )
        assert tmp_path / "papers" / section_artifact["path"] == section_path
        assert section_artifact["verification_status"] == "verified"
        timed = {
            event["component"]: event["duration_ms"]
            for event in manifest["trace"]
            if event["duration_ms"] is not None
        }
        assert {
            "url",
            "crossref",
            "springer_html_http",
            "springer_html_parse",
            "springer_html_extract",
        } <= timed.keys()
        assert all(duration >= 0 for duration in timed.values())
        snapshot_path = Path(receipt["source_snapshot_path"])
        snapshot = json.loads(snapshot_path.read_bytes())
        assert snapshot["representation"] == "html"
        assert snapshot["charset"] == "windows-1252"
        assert (
            snapshot_path.parent / "primary/article.html"
        ).read_bytes() == html.encode("cp1252")

    assert (
        cli.main(
            [
                "reextract",
                "--manifest",
                receipts[0]["manifest_path"],
                "--output-dir",
                str(tmp_path / "papers"),
            ]
        )
        == 0
    )
    replay = json.loads(capsys.readouterr().out)
    original = json.loads(Path(receipts[0]["manifest_path"]).read_bytes())
    current = json.loads(Path(replay["manifest_path"]).read_bytes())
    assert current["run_id"] != original["run_id"]
    assert current["acquired_at"] == original["acquired_at"]
    assert current["reextracted_from"]["record_id"] == original["record_id"]
    assert (
        Path(replay["body_path"]).read_bytes()
        == Path(receipts[0]["body_path"]).read_bytes()
    )
    assert (
        Path(replay["section_index_path"]).read_bytes()
        == Path(receipts[0]["section_index_path"]).read_bytes()
    )
    assert [call["url"] for call in transport.calls] == [CROSSREF_URL, URL]


@pytest.mark.parametrize(
    ("route", "abstract"),
    [
        ("pdf_failure", ""),
        ("pdf_failure", "Public abstract."),
        ("pdf_success", "Public abstract."),
        ("confirmed_paywall", "Public abstract."),
    ],
)
def test_nature_cli_after_insufficient_html(
    tmp_path, capsys, monkeypatch, route, abstract
):
    from paper_fetch.providers._pdf_common import PdfFetchFailure, PdfFetchResult

    abstract_html = (
        (
            f'<section aria-labelledby="Abs1"><h2 id="Abs1">Abstract</h2>'
            f"<p>{abstract}</p></section>"
        )
        if abstract
        else ""
    )
    fragment = "A short calibration observation."
    html = f"""<meta name="citation_doi" content="{DOI}"><meta name="citation_title" content="{TITLE}">
    <article><div class="c-article-body">{abstract_html}
    <div class="main-content"><h2 id="measure">Metrics</h2><p>{fragment}</p></div>
    <section aria-labelledby="appendices"><h2 id="appendices">Appendix</h2><p>Public appendix.</p></section>
    </div></article>"""
    if route == "confirmed_paywall":
        html += '<p data-test="institution-access-preview">This is a preview of subscription content</p>'
    message = {"DOI": DOI, "URL": URL, "title": [TITLE], "publisher": "Springer Nature"}
    transport = FixtureHtmlTransport(
        {
            URL: http_response(URL, html.encode(), "text/html"),
            CROSSREF_URL: http_response(
                CROSSREF_URL,
                json.dumps({"message": message}).encode(),
                "application/json",
            ),
        }
    )

    def fetch_pdf(transport, urls, **kwargs):
        assert route != "confirmed_paywall"
        if route == "pdf_success":
            return PdfFetchResult(
                source_url=URL + ".pdf",
                final_url=URL + ".pdf",
                pdf_bytes=b"%PDF-1.4",
                markdown_text="Recovered PDF observation.",
                suggested_filename="paper.pdf",
            )
        raise PdfFetchFailure("pdf_download_failed", "PDF unavailable.")

    monkeypatch.setattr("paper_fetch.providers.springer.fetch_pdf_over_http", fetch_pdf)
    monkeypatch.setattr(fetch_runner, "build_runtime_env", lambda: {})
    monkeypatch.setattr(
        runtime, "build_http_transport_for_context", lambda *a, **k: transport
    )
    arguments = [
        "fetch",
        "--query",
        URL,
        "--output-dir",
        str(tmp_path),
        "--max-tokens",
        "full_text",
        "--artifact-mode",
        "all",
    ]
    assert cli.main(arguments) == (0 if route == "pdf_success" else 1)
    receipt = json.loads(capsys.readouterr().out)
    markdown = Path(receipt["body_path"]).read_text()
    if route == "pdf_success":
        assert (
            receipt["source"] == "springer_pdf"
            and receipt["acceptance"]["has_fulltext"]
        )
        assert "Recovered PDF observation." in markdown and fragment not in markdown
        snapshot_path = Path(receipt["source_snapshot_path"])
        snapshot = json.loads(snapshot_path.read_bytes())
        assert snapshot["representation"] == "pdf"
        assert snapshot["parameters"]["html_failure"]
        assert (
            snapshot_path.parent / "primary/article.pdf"
        ).read_bytes() == b"%PDF-1.4"
        assert not (snapshot_path.parent / "primary/article.html").exists()
        return
    assert "source_snapshot_path" not in receipt
    assert receipt["source"] == "springer_html"
    if route == "confirmed_paywall":
        assert (
            not receipt["target_satisfied"]
            and not receipt["acceptance"]["has_fulltext"]
        )
        assert fragment not in markdown and "Public appendix." not in markdown
        return
    assert receipt["content_kind"] == ("abstract_only" if abstract else "metadata_only")
    assert not receipt["target_satisfied"] and not receipt["acceptance"]["has_fulltext"]
    assert markdown.count(fragment) == markdown.count("Public appendix.") == 1
    assert markdown.index(fragment) < markdown.index("Public appendix.")
    calls = sum(call["url"] == URL for call in transport.calls)
    assert cli.main(arguments) == 1
    assert sum(call["url"] == URL for call in transport.calls) == calls + 1

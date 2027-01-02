"""Read arXiv through the normal browser adapter with a frozen LaTeXML response."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from paper_fetch import cli, runtime
from paper_fetch.arxiv_id import canonical_arxiv_abs_url, canonical_arxiv_html_url
from paper_fetch.providers import _arxiv_html
from paper_fetch.providers.arxiv import ArxivClient
from tests.support._paper_fetch_support import (
    FixtureHtmlTransport,
    RecordingTransport,
    http_response,
)
from tests.support.arxiv_browser_replay import abstract_html, replay_client
from tests.support.formula_runtime import captured_formula_environment
from tests.support.jats_delivery import PADDING, history, lookup
from tests.support.verification.comparisons import comparison as comparison

VERSION = "2401.01234v1"
LAYOUT = """<table class="ltx_eqn_table" id="S1.E9"><tbody>
<tr class="ltx_equation"><td><math class="ltx_Math" display="block" alttext="x+3"><mi>x</mi><mo>+</mo><mn>3</mn></math></td>
<td class="ltx_eqn_eqno"><span class="ltx_tag ltx_tag_equation">(9a)</span></td></tr>
</tbody></table>"""


@pytest.mark.parametrize(
    ("change", "gate", "code"),
    [
        (None, None, None),
        ("removed", "G4", "block_boundary_lost"),
        ("data", "G3", "object_binding_unresolved"),
        ("number", "G4", "formula_label_mismatch"),
        ("membership", "G4", "attribution_mismatch"),
    ],
)
def test_f04_f08_latexml_byline_and_equation_layout(
    comparison, change, gate, code, tmp_path, capsys, monkeypatch
):
    url = canonical_arxiv_abs_url(VERSION)
    html_url = canonical_arxiv_html_url(VERSION)
    title = "An independent result"
    authors = ["A. Alpha", "B. Beta"]
    record = abstract_html(VERSION, title=title, authors=authors)
    html = f"""<article class="ltx_document">
    <h1 class="ltx_title ltx_title_document">{title}</h1>
    <div class="ltx_authors"><span class="ltx_creator ltx_role_author">
      <span class="ltx_personname">A. Alpha<sup>a</sup>, B. Beta<sup>b</sup></span>
      <span class="ltx_author_notes"><span class="ltx_contact ltx_role_affiliation">
      <sup>a</sup>First laboratory<br><sup>b</sup>Second laboratory</span></span>
    </span></div>
    <section class="ltx_section" id="S1"><h2 class="ltx_title ltx_title_section">Methods</h2>
    <div class="ltx_para"><p class="ltx_p">{PADDING * 3}</p></div>
    {LAYOUT}<p class="ltx_p">The resulting estimate is constant.</p></section></article>""".encode()
    doi = "10.48550/arxiv." + VERSION
    crossref = "https://api.crossref.org/works/" + doi.replace("/", "%2F")
    body = json.dumps({"message": {"DOI": doi, "title": [title]}}).encode()
    http = FixtureHtmlTransport(
        {crossref: http_response(crossref, body, "application/json")}
    )
    monkeypatch.setattr(http, "close", lambda: None)
    monkeypatch.setattr(
        runtime, "build_http_transport_for_context", lambda *a, **k: http
    )
    pages = RecordingTransport(
        {
            ("GET", url): http_response(url, record, "text/html"),
            ("GET", html_url): http_response(html_url, html, "text/html"),
        }
    )
    client = replay_client(pages, {})
    monkeypatch.setattr(ArxivClient, "browser", client.browser)
    for key, value in captured_formula_environment().items():
        monkeypatch.setenv(key, value)
    read = _arxiv_html._read_article

    def wrong_page(markup, origin, metadata, sources, *, catalogue, bitmap):
        assert sources.resources["primary"].body == html
        assert catalogue["arxiv_id"] == VERSION
        if change == "removed":
            markup = markup.replace(LAYOUT, "")
        if change == "data":
            markup = markup.replace("ltx_eqn_table", "ltx_tabular")
        if change == "number":
            markup = markup.replace("(9a)", "(1)")
        return read(
            markup, origin, metadata, sources, catalogue=catalogue, bitmap=bitmap
        )

    if change == "membership":
        assemble = ArxivClient.to_article_model

        def swapped(*args, **kwargs):
            article = assemble(*args, **kwargs)
            a, b = article.metadata.author_records
            a.affiliation_ids, b.affiliation_ids = b.affiliation_ids, a.affiliation_ids
            return article

        monkeypatch.setattr(ArxivClient, "to_article_model", swapped)
    elif change:
        monkeypatch.setattr(_arxiv_html, "_read_article", wrong_page)
    rc = cli.main(
        [
            "fetch",
            "--query",
            url,
            "--format",
            "both",
            "--max-tokens",
            "full_text",
            "--asset-profile",
            "none",
            "--output-dir",
            str(tmp_path),
            "--save-source-snapshot",
        ]
    )
    output = capsys.readouterr()
    assert rc == 0, output
    receipt = json.loads(output.out)
    acceptance = history(receipt)["acceptance"]
    fidelity = acceptance["fidelity"]
    assert receipt["target_satisfied"]
    assert (
        lookup(receipt, capsys, doi="10.48550/arxiv." + VERSION)["acceptance"][
            "fidelity"
        ]
        == receipt["acceptance"]["fidelity"]
    )
    assert (
        Path(receipt["source_snapshot_path"]).parent / "primary/article.html"
    ).read_bytes() == html
    companion = (
        Path(receipt["source_snapshot_path"]).parent
        / "subresources/arxiv-abstract.html"
    )
    assert companion.read_bytes() == record
    if code:
        assert code in comparison.codes(gate)
    else:
        assert acceptance["overall"] == "complete", fidelity["issue_codes"]
        assert fidelity["status"] == "passed"
        assert {row["template"] for row in comparison.source["templates"]} >= {
            "arxiv-abstract",
            "latexml",
        }
        first = next(
            f
            for f in history(receipt)["output_artifacts"]
            if f["kind"] == "primary_both"
        )
        metadata = json.loads((tmp_path / first["path"]).read_bytes())["article"][
            "metadata"
        ]
        assert metadata["authors"] == authors
        assert [u["text"] for u in metadata["affiliations"]] == [
            "First laboratory",
            "Second laboratory",
        ]
        assert [a["affiliation_ids"] for a in metadata["author_records"]] == [
            [u["affiliation_id"]] for u in metadata["affiliations"]
        ]
        calls = list(pages.calls)
        assert (
            cli.main(
                [
                    "reextract",
                    "--manifest",
                    receipt["manifest_path"],
                    "--output-dir",
                    str(tmp_path / "new"),
                ]
            )
            == 0
        )
        replay = json.loads(capsys.readouterr().out)
        assert pages.calls == calls and companion.read_bytes() == record
        assert history(replay)["acceptance"]["fidelity"]["status"] == "passed"
        assert (
            Path(replay["body_path"]).read_bytes()
            == Path(receipt["body_path"]).read_bytes()
        )
    body = Path(receipt["body_path"]).read_text()
    assert body.count("x+3") == int(change != "removed")
    assert (r"\tag{9a}" in body) == (change in {None, "membership"})
    assert ("<td>(9a)</td>" in body) == (change == "data")
    assert (r"\tag{1}" in body) == (change == "number")
    assert "The resulting estimate is constant." in body
    assert json.loads(Path(receipt["section_index_path"]).read_bytes())["sections"]
    tables = [
        o
        for o in json.loads(Path(receipt["object_index_path"]).read_bytes())["objects"]
        if o["kind"] == "table"
    ]
    assert len(tables) == int(change == "data")

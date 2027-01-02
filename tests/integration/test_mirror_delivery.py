"""Check Silverchair viewer identity and note ownership through the public CLI."""

import json
from pathlib import Path

import pytest

from paper_fetch import cli, runtime
from paper_fetch.cli import fetch_runner
from paper_fetch.providers import _oxfordacademic_html
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
from tests.support.jats_delivery import PADDING, history, lookup
from tests.support.verification.comparisons import comparison as comparison

DOI = "10.1093/bioinformatics/btaa161"
URL = "https://academic.oup.com/bioinformatics/article/36/11/3409/5802463"


@pytest.mark.parametrize(
    "case", ["mirror", "lost", "different", "viewer_only", "two_grids"]
)
def test_f08_modal_notes_and_grids_survive_delivery_and_lookup(
    comparison, case, monkeypatch, tmp_path, capsys
):
    grid = """<table><thead><tr><th>Sites</th></tr></thead>
    <tbody><tr><td>Site A</td></tr></tbody></table>"""
    second = grid.replace("Site A", "Site B")
    modal = second if case == "different" else grid
    if case in {"mirror", "two_grids"}:
        caption = "Observations" if case == "mirror" else "Viewed <em>caption</em>."
        modal = modal.replace("<table>", f"<table><caption>{caption}</caption>")
    page = f'<div class="table-overflow">{grid}</div>' if case != "viewer_only" else ""
    title = "Observation of light at dawn"
    html = f"""<html><head><title>{title}</title><meta name="citation_doi" content="{DOI}">
    <meta name="citation_title" content="{title}"></head><body><article>
    <div class="article-body"><h2 class="section-title">Results</h2>
    <p class="chapter-para">{PADDING}</p>
    <div class="table-wrap"><div class="table-wrap-title" id="table1">
    <span class="label">Table 1.</span><span class="caption">Observations</span></div>
    {page}<div class="table-modal">{modal}
    <div class="table-note">Independent <em>metric</em> note.</div>
    {second if case == "two_grids" else ""}</div>
    <div class="table-wrap-foot"><p>Shared footnote.</p></div></div>
    <p class="chapter-para">Measured in full sunlight.</p></div></article></body></html>""".encode()
    crossref = "https://api.crossref.org/works/" + DOI.replace("/", "%2F")
    record = {
        "DOI": DOI,
        "URL": URL,
        "title": [title],
        "publisher": "Oxford University Press",
    }
    source = http_response(URL, html, "text/html")
    transport = FixtureHtmlTransport(
        {
            URL: source,
            "https://doi.org/" + DOI: source,
            crossref: http_response(
                crossref, json.dumps({"message": record}).encode(), "application/json"
            ),
        }
    )
    monkeypatch.setattr(
        runtime, "build_http_transport_for_context", lambda *a, **k: transport
    )
    monkeypatch.setattr(fetch_runner, "build_runtime_env", lambda: {})
    if case == "lost":
        reconcile = _oxfordacademic_html.reconcile_table_viewers

        def drop_note(body, source_url, *, viewer_cell_key):
            reconcile(body, source_url, viewer_cell_key=viewer_cell_key)
            body.select_one(".table-modal > .table-note").decompose()

        monkeypatch.setattr(_oxfordacademic_html, "reconcile_table_viewers", drop_note)

    assert (
        cli.main(
            [
                "fetch",
                DOI,
                "--asset-profile",
                "none",
                "--save-source-snapshot",
                "--output-dir",
                str(tmp_path),
            ]
        )
        == 0
    )
    row = json.loads(capsys.readouterr().out)
    assert (
        Path(row["source_snapshot_path"]).parent / "primary/article.html"
    ).read_bytes() == html
    full = history(row)["acceptance"]
    compact = row["acceptance"]
    saved = lookup(row, capsys, doi=DOI)["acceptance"]
    assert saved["fidelity"] == compact["fidelity"]
    assert full["overall"] == compact["overall"]
    fidelity = full["fidelity"]
    assert fidelity["status"] == compact["fidelity"]["status"]
    assert not fidelity["delivery_issue_codes"]
    (modal_scope,) = (
        s
        for s in comparison.source["templates"]
        if s["template"] == "silverchair-modal"
    )
    assert modal_scope["checked"] and not modal_scope["missing"]
    assert bool(modal_scope["issue_count"]) == (case == "lost")
    if case == "lost":
        for gate, code in (
            ("G1", "source_unclaimed"),
            ("G2", "inline_semantics_lost"),
            ("G4", "object_binding_unresolved"),
        ):
            assert code in comparison.codes(gate)
    else:
        assert not fidelity["issue_codes"]

    body = Path(row["body_path"]).read_bytes()
    (table,) = json.loads(Path(row["object_index_path"]).read_bytes())["objects"]
    assert table["kind"] == "table"
    occurrences = table["occurrences"]
    grids = [o for o in occurrences if o["role"] == "table_body"]
    two_parts = case in {"different", "two_grids"}
    assert [g["part_id"] for g in grids] == (
        ["part-1", "part-2"] if two_parts else ["part-1"]
    )
    assert body.count(b"Site A") == 1 and body.count(b"Site B") == int(two_parts)
    labels = [b"Site A", b"Site B"] if two_parts else [b"Site A"]
    for o, label in zip(grids, labels, strict=True):
        assert label in body[o["start_byte"] : o["end_byte"]]
    captions = [
        body[o["start_byte"] : o["end_byte"]]
        for o in occurrences
        if o["role"] == "description"
    ]
    assert captions == (
        [b"Observations", b"Viewed *caption*."]
        if case == "two_grids"
        else [b"Observations"]
    )
    assert body.count(b"Observations") == 1
    if case == "two_grids":
        assert (
            grids[0]["end_byte"]
            < body.index(b"Viewed *caption*.")
            < body.index(b"Independent")
            < grids[1]["start_byte"]
        )
    notes = [
        body[o["start_byte"] : o["end_byte"]]
        for o in occurrences
        if o["role"] == "note"
    ]
    expected = (
        [b"Shared footnote."]
        if case == "lost"
        else [b"Independent *metric* note.", b"Shared footnote."]
    )
    assert notes == expected
    assert body.count(b"Independent *metric* note.") == int(case != "lost")

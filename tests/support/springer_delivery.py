"""Fetch a controlled Nature publication with the ordinary HTTP and CLI interfaces."""

import json

import pytest

from paper_fetch import cli, runtime
from paper_fetch.cli import fetch_runner
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
from tests.support.jats_delivery import history, lookup
from tests.support.wiley_page_assets import png_bytes

DOI = "10.1038/series"
URL = "https://www.nature.com/articles/series"
BASE = (
    "https://static-content.springer-cdn.net/esm/art%3A10.1038%2Fseries/MediaObjects/"
)
FILES = {
    **{
        f"data-{n}.csv": (f"id,reading\n{n},{n * 3}\n".encode(), "text/csv")
        for n in range(1, 5)
    },
    "movie.mp4": (b"\x00\x00\x00\x18ftypmp42supplementary-video", "video/mp4"),
}
TABLE_URL = URL + "/tables/2"
CELL_IMAGE_URL = (
    "https://media.springernature.com/full/springer-static/image/"
    "art%3A10.1038%2Fseries/MediaObjects/Diagram.png"
)
TABLE_HTML = """<div class="c-article-table" id="table-2" data-test="inline-table">
<figure><figcaption><b id="Tab2" data-test="table-caption">Table 1 Observations</b></figcaption>
<a data-test="table-link" href="/articles/series/tables/2">Full size table</a></figure></div>"""
GRID = b"""<div class="c-article-table-container"><figure><figcaption>Table 1 Observations</figcaption>
<table><thead><tr><th>Station</th><th>Count</th></tr></thead>
<tbody><tr><td>A</td><td>19</td></tr></tbody></table></figure></div>"""


def material_control(index, name, label):
    return f"""<div class="c-article-supplementary__item" data-test="supp-item" id="MOESM{index}">
    <h3 class="c-article-supplementary__title"><a href="{BASE + name}" data-test="supp-info-link"
    data-track-action="view supplementary info">{label}</a></h3>
    <p>Measurements from station {index}.</p></div>"""


def cell_material(nature, *, status=200, field="table_cell"):
    """Two material controls, with one image inside a field of the table."""
    control = TABLE_HTML.replace("Table 1", "Extended Data Table 1")
    grid = GRID.decode().replace("Table 1", "Extended Data Table 1")
    image = f'<img alt="Point" src="{CELL_IMAGE_URL}"/>'
    if field == "title":
        control = control.replace("Observations</b>", f"Observations {image}</b>")
    elif field == "caption":
        grid = grid.replace(
            "Observations</figcaption>", f"Observations {image}</figcaption>"
        )
    elif field == "table_note":
        footer = f'<div class="c-article-table-footer">Legend: {image}</div>'
        grid = grid.replace("</figure>", footer + "</figure>")
    else:
        assert field == "table_cell"
        grid = grid.replace("19</td>", f"19 {image}</td>")
    nature.http.responses[TABLE_URL] = http_response(
        TABLE_URL, grid.encode(), "text/html"
    )
    nature.http.responses[CELL_IMAGE_URL] = http_response(
        CELL_IMAGE_URL,
        png_bytes() if status == 200 else b"Bad Gateway",
        "image/png" if status == 200 else "text/plain",
        status_code=status,
    )
    return (
        f'<div data-test="supp-item" class="c-article-supplementary__item">{control}</div>'
        + material_control(1, "data-1.csv", "Source Data 1")
    )


MATERIALS = "".join(
    material_control(
        n, name, f"Source Data {n}" if name.endswith(".csv") else "Movie 1"
    )
    for n, name in enumerate(FILES, 1)
)


@pytest.fixture
def nature(tmp_path, monkeypatch, capsys):
    crossref = "https://api.crossref.org/works/" + DOI.replace("/", "%2F")
    info = {
        "DOI": DOI,
        "URL": URL,
        "title": ["Station series"],
        "publisher": "Springer Nature",
    }
    http = FixtureHtmlTransport(
        {
            crossref: http_response(
                crossref, json.dumps({"message": info}).encode(), "application/json"
            ),
            TABLE_URL: http_response(TABLE_URL, GRID, "text/html"),
            **{
                BASE + name: http_response(BASE + name, body, mime)
                for name, (body, mime) in FILES.items()
            },
        }
    )
    monkeypatch.setattr(http, "close", lambda: None)
    monkeypatch.setattr(fetch_runner, "build_runtime_env", dict)
    monkeypatch.setattr(
        runtime, "build_http_transport_for_context", lambda *a, **k: http
    )

    def invoke(
        target="paper",
        *,
        operation="download",
        materials=MATERIALS,
        blocks="",
        extra=(),
        code=0,
    ):
        http.calls.clear()
        content = f"""<html><head><meta name="citation_doi" content="{DOI}"><meta name="citation_title" content="Station series"></head>
        <body><article><h1 class="c-article-title" data-test="article-title">Station series</h1><div class="c-article-body"><div class="main-content">
        <section data-title="Results"><h2>Results</h2><p>{"We measured the temperature of the different stations using the same logging technique. " * 25}</p>{blocks}</section>
        <section data-title="Source data"><h2>Source data</h2><div data-test="supplementary-info">{materials}</div></section></div></div></article></body></html>"""
        http.responses[URL] = http_response(URL, content.encode(), "text/html")
        cmd = [
            "fetch",
            DOI,
            "--output-dir",
            str(tmp_path),
            "--target",
            target,
            "--asset-profile",
            "all",
            "--artifact-mode",
            "none" if operation == "index" else "markdown-assets",
            *extra,
        ]
        status = cli.main(cmd)
        captured = capsys.readouterr()
        assert status == code, captured
        row = json.loads(captured.out)
        assert row["target_satisfied"] == (code == 0)
        assert [call["url"] for call in http.calls].count(URL) == 1
        return row

    invoke.http = http
    return invoke


def report_for(row, capsys, *, unavailable=False, doi=DOI):
    report = history(row)["acceptance"]
    compact = row["acceptance"]["fidelity"]
    assert report["fidelity"]["status"] == compact["status"]
    result = lookup(row, capsys, code=int(unavailable), doi=doi)
    if unavailable:
        assert (
            result["status"] == "not_found"
            and result["lookup"]["miss_reason"] == "verification_failed"
        )
    else:
        assert result["acceptance"]["fidelity"] == compact
    return report

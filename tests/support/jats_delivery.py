"""Exercise the CLI with a captured HTTP boundary and a small PLOS response."""

import json
from pathlib import Path

import pytest

from paper_fetch import cli, runtime
from paper_fetch.cli import fetch_runner
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response

DOI = "10.1371/journal.pone.0012345"
URL = "https://journals.plos.org/plosone/article/file?id=" + DOI + "&type=manuscript"
CROSSREF = "https://api.crossref.org/works/" + DOI.replace("/", "%2F")
PADDING = "An independent sample carries the measured signal. " * 26


@pytest.fixture
def paper(monkeypatch, tmp_path, capsys):
    """Only the HTTP transport is substituted. The fetched XML is authoritative."""
    crossref = json.dumps({"message": {"DOI": DOI, "title": ["Plot A"]}}).encode()
    http = FixtureHtmlTransport(
        {CROSSREF: http_response(CROSSREF, crossref, "application/json")}
    )
    monkeypatch.setattr(http, "close", lambda: None)
    monkeypatch.setattr(
        runtime, "build_http_transport_for_context", lambda *a, **k: http
    )
    monkeypatch.setattr(fetch_runner, "build_runtime_env", dict)

    def invoke(
        *options,
        text="Measured α.",
        blocks="",
        title="Plot A",
        title_extra="",
        abstract="Each independent result is included in this test study.",
        front="",
        back="",
        image=None,
        code=0,
        receipt=True,
    ):
        xml = f"""<article xmlns:xlink="http://www.w3.org/1999/xlink"><front><article-meta><article-id pub-id-type="doi">{DOI}</article-id>
        <title-group><article-title>{title}</article-title>{title_extra}</title-group>
        <abstract><p>{abstract}</p></abstract>
        {front}</article-meta></front><body><sec id="s"><title>Introduction</title>
        <p>{text}</p>{blocks}<p>{PADDING}</p></sec>
        <sec id="r"><title>Results</title><p>Last observation.</p></sec></body>{back}</article>""".encode()
        if title != "Plot A":
            from xml.etree import ElementTree

            value = "".join(
                ElementTree.fromstring(xml).find(".//article-title").itertext()
            )
            data = json.dumps({"message": {"DOI": DOI, "title": [value]}}).encode()
            http.responses[CROSSREF] = http_response(CROSSREF, data, "application/json")
        invoke.original = xml
        http.responses[URL] = http_response(URL, xml, "application/xml")
        if image:
            for index, payload in enumerate(
                image if isinstance(image, tuple) else (image,), 1
            ):
                url = f"https://journals.plos.org/plosone/article/figure/image?size=large&id={DOI}.g{index:03}"
                http.responses[url] = http_response(url, payload, "image/png")
        command = [
            "fetch",
            DOI,
            "--output-dir",
            str(tmp_path),
            "--asset-profile",
            "body" if image else "none",
            *options,
        ]
        assert cli.main(command) == code
        captured = capsys.readouterr()
        output = captured.out
        assert "FAKE_PRIVATE" not in output + captured.err
        return json.loads(output) if receipt else output

    invoke.http = http
    return invoke


def history(receipt):
    return json.loads(Path(receipt["manifest_path"]).read_bytes())


def lookup(receipt, capsys, code=0, *, doi=DOI):
    assert (
        cli.main(["lookup", "--manifest", receipt["manifest_path"], "--doi", doi])
        == code
    )
    return json.loads(capsys.readouterr().out)

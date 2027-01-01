"""F01 and F03 use ordinary browser and HTTP acquisition with local responses."""

import json
from pathlib import Path

import pytest

from paper_fetch import cli
from paper_fetch.providers.science import ScienceClient
from tests.support._browser_workflow_deps import mock_browser_article
from tests.support.jats_delivery import history
from tests.support.jats_delivery import paper as paper
from tests.support.springer_delivery import nature as nature
from tests.support.springer_delivery import report_for
from tests.support.verification.comparisons import comparison as comparison

DOI = "10.1126/science.river"
URL = "https://www.science.org/doi/" + DOI
TITLE = "Temperature records"
PAGE = f"""<html><head><meta name="citation_title" content="{TITLE}"><meta name="citation_doi" content="{DOI}"></head>
<body><nav><ul><li><a href="/">Site menu</a></li></ul></nav>
<article><h1>{TITLE}</h1><div data-core-wrapper="content">
 <div id="abstracts">
 <section id="editor-abstract" property="abstract" role="doc-abstract">
 <h2>Editor’s summary</h2><div role="paragraph">An editorial perspective.</div></section>
 <section id="structured-abstract" property="abstract" role="doc-abstract">
 <h2>Structured Abstract</h2>
 <section id="abs-sec-1"><h3>INTRODUCTION</h3><div role="paragraph">Long records are scarce.</div></section>
 <section id="abs-sec-2"><h3>RATIONALE</h3><div role="paragraph">We used the river network.</div></section>
 </section>
 <section id="abstract" role="doc-abstract" lang="en"><h2>Abstract</h2><p>Regional estimates were stable.</p></section>
 </div><section id="bodymatter" property="articleBody"><div class="core-container">
 <section id="measurements"><h2>Measurements</h2><p>Site menu</p>
 <p>{"Daily measurements were collected at fixed times from matched stations along the river. " * 25}</p>
 </section><section id="results"><h2>Results</h2><p>Observed differences persisted.</p></section>
 </div></section>
 <section id="backmatter"><div class="core-container"><section id="acknowledgments">
 <h2>Acknowledgments</h2><p>We thank observers.</p>
 <section id="funding"><h3>Funding</h3><p>A grant supported fieldwork.</p></section>
 <p>Data stewards reviewed the release.</p></section></div></section>
</div></article></body></html>"""


@pytest.mark.parametrize(
    "fault", [None, "structured", "editor", "brief", "nested", "continuation"]
)
def test_f03_abstract_roles_and_acknowledgment_ranges(
    comparison, monkeypatch, tmp_path, capsys, fault
):
    mock_browser_article(
        monkeypatch,
        tmp_path,
        provider="science",
        doi=DOI,
        url=URL,
        title=TITLE,
        publisher="American Association for the Advancement of Science",
        html=PAGE,
    )
    build = ScienceClient.to_article_model

    def damaged(*args, **kwargs):
        article = build(*args, **kwargs)
        sections = {s.heading: s for s in article.sections}
        if fault == "structured":
            for heading in ("Structured Abstract", "INTRODUCTION", "RATIONALE"):
                sections[heading].kind = sections[heading].region = "back_matter"
        elif fault == "editor":
            editor = sections["Editor’s summary"]
            editor.kind = editor.region = "abstract"
        elif fault == "brief":
            sections["Abstract"].parent_id = sections["Structured Abstract"].section_id
        elif fault == "nested":
            sections["Funding"].parent_id = sections["Measurements"].section_id
        else:
            tail = next(s for s in article.sections if s.continuation_of)
            tail.continuation_of = sections["Results"].section_id
        return article

    if fault:
        monkeypatch.setattr(ScienceClient, "to_article_model", damaged)
    assert (
        cli.main(
            [
                "fetch",
                DOI,
                "--output-dir",
                str(tmp_path),
                "--asset-profile",
                "none",
                "--max-tokens",
                "full_text",
                "--save-source-snapshot",
            ]
        )
        == 0
    )
    receipt = json.loads(capsys.readouterr().out)
    report = report_for(receipt, capsys, doi=DOI)
    assert receipt["target_satisfied"]
    root = Path(receipt["manifest_path"]).parent
    assert (root / "source_snapshot/primary/article.html").read_text() == PAGE
    body = Path(receipt["body_path"]).read_bytes()
    assert PAGE.count("Site menu") == 2
    assert body.count(b"Site menu") == 1 and b"## Measurements\n\nSite menu" in body
    assert not comparison.codes("G1")
    if fault:
        assert "section_owner_mismatch" in comparison.codes("G4")
        return
    assert report["overall"] == "complete"
    sections = json.loads(Path(receipt["section_index_path"]).read_bytes())["sections"]
    by_title = {row["title"]: row for row in sections}
    assert list(by_title)[1:6] == [
        "Editor’s summary",
        "Structured Abstract",
        "INTRODUCTION",
        "RATIONALE",
        "Abstract",
    ]
    assert by_title["Editor’s summary"]["region"] == "back_matter"
    assert by_title["Abstract"]["parent_id"] is None
    for title in ("Structured Abstract", "INTRODUCTION", "RATIONALE", "Abstract"):
        assert by_title[title]["kind"] == "abstract"
    for title in ("INTRODUCTION", "RATIONALE"):
        assert (
            by_title[title]["parent_id"]
            == by_title["Structured Abstract"]["section_id"]
        )
    acknowledgments = by_title["Acknowledgments"]
    funding = by_title["Funding"]
    assert funding["parent_id"] == acknowledgments["section_id"]
    first, tail = acknowledgments["content_ranges"]
    [nested] = funding["content_ranges"]
    assert (
        first["end_byte"]
        == nested["start_byte"]
        < nested["end_byte"]
        == tail["start_byte"]
    )
    assert b"We thank observers." in body[first["start_byte"] : first["end_byte"]]
    assert (
        b"A grant supported fieldwork."
        in body[nested["start_byte"] : nested["end_byte"]]
    )
    assert (
        body[tail["start_byte"] : tail["end_byte"]].strip()
        == b"Data stewards reviewed the release."
    )


def test_f01_nature_section_navigation_is_separate_from_prose(nature, capsys):
    receipt = nature(
        blocks="""<nav><ul><li><a href="/">Station index</a></li></ul></nav>
        <p>Station index</p>
        <ul><li><a href="/measurements">Observed counts</a> by station.</li></ul>""",
        materials="",
    )
    report = report_for(receipt, capsys)
    assert report["overall"] == "complete"
    body = Path(receipt["body_path"]).read_text()
    assert body.count("Station index") == 1 and "\n\nStation index\n" in body
    assert "[Observed counts](https://www.nature.com/measurements) by station." in body


@pytest.mark.parametrize("tag", ["monospace", "code"])
def test_abstract_preserves_image_syntax_inside_code(paper, tmp_path, tag):
    literal = "![x](https://example.org/x.png)"
    source = f"We observed <{tag}>{literal}</{tag}> in the input."
    expected = f"We observed `{literal}` in the input."
    receipt = paper("--format", "both", abstract=source)
    record = history(receipt)
    assert source.encode() in paper.original
    assert record["acceptance"]["overall"] == "complete"
    assert expected in Path(receipt["body_path"]).read_text().splitlines()
    export = next(a for a in record["output_artifacts"] if a["kind"] == "primary_both")
    saved = json.loads((tmp_path / export["path"]).read_bytes())
    assert saved["article"]["metadata"]["abstract"] == expected
    assert expected in saved["markdown"].splitlines()
    assert not saved["article"]["assets"]

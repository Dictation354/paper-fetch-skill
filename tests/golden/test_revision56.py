"""Source fragments from the revision 56 audit, replayed without network access."""

import json
import os
import subprocess
from xml.etree import ElementTree as ET

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.rich_text import read_inline
from paper_fetch.extraction.source_ledger import html_document
from paper_fetch.formula.validation import formula_diagnostics
from paper_fetch.models.codec import article_from_payload
from paper_fetch.models.segments import Styled, Text, walk_content
from paper_fetch.providers.plos import PlosClient
from tests.paths import REPO_ROOT
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
from tests.support.oxford_html import build_oxford_html_article

SOURCES = REPO_ROOT / "tests/fixtures/golden_criteria/_scenarios/revision56"


def test_plos_sequence_cell_styles_and_stop_codons_survive_roundtrip():
    raw = (SOURCES / "pgen.1005445.xml").read_bytes()
    root = ET.fromstring(raw)
    sequences = root.findall(".//tbody/tr/td/monospace")
    assert len(sequences) == 25
    assert sum(s.find("bold") is not None for s in sequences) == 10
    doi = "10.1371/journal.pgen.1005445"
    url = (
        f"https://journals.plos.org/plosgenetics/article/file?id={doi}&type=manuscript"
    )
    client = PlosClient(
        FixtureHtmlTransport({url: http_response(url, raw, "application/xml")}), {}
    )
    payload = client.fetch_raw_fulltext(doi, {"doi": doi})
    article = client.to_article_model({"doi": doi}, payload)
    restored = article_from_payload(json.loads(article.to_json()))
    assert restored.object_registry == article.object_registry
    [table] = restored.object_registry.objects.values()
    codes = [
        v
        for key, items in table.content_fields()
        if key == "table_cell"
        for v in walk_content(items)
        if isinstance(v, Styled) and v.style == "code"
    ]
    for s, code in zip(sequences, codes, strict=True):
        if (native := s.find("bold")) is None:
            [plain] = code.children
            assert isinstance(plain, Text) and plain.value == s.text
        else:
            prefix, emphasis, stop = code.children
            assert prefix.value == s.text
            assert (
                emphasis.style == "strong" and emphasis.children[0].value == native.text
            )
            assert stop.value == native.tail == "*"
    markdown = restored.to_ai_markdown(max_tokens="full_text")
    assert markdown == article.to_ai_markdown(max_tokens="full_text")
    assert markdown.count("<code>") == 10
    assert len(table.notes) == 4

    reader = os.environ.get("PAPER_FETCH_REVIEW_READER_ROOT")
    if not reader:
        pytest.skip("requires the installed LitRoot reader")
    script = """
import {readFileSync} from 'node:fs'
import {createElement} from 'react'
import {renderToStaticMarkup} from 'react-dom/server'
import {runnerImport} from 'vite'
const {module:{MarkdownReader}}=await runnerImport('./src/renderer/src/MarkdownReader.tsx')
process.stdout.write(renderToStaticMarkup(createElement(MarkdownReader, {
  projectId:'review',paperId:'pgen',title:'Sample',markdown:readFileSync(0,'utf8')
})))
"""
    page = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=reader,
        input=markdown,
        text=True,
        capture_output=True,
        check=True,
    )
    doc = BeautifulSoup(page.stdout, "lxml")
    for note in root.findall(".//table-wrap-foot/fn/p"):
        assert "".join(note.itertext()) in doc.get_text()
    cells = doc.select("article.markdown-reader td code")
    for s, cell in zip(sequences, cells, strict=True):
        assert cell.get_text() == "".join(s.itertext())
        assert [t.get_text() for t in cell.select("strong")] == [
            t.text for t in s.findall("bold")
        ]


def test_oxford_joint_first_statement_keeps_source_without_guessing_people():
    html = (SOURCES / "gky828.html").read_text()
    original = BeautifulSoup(html, "lxml")
    statement = original.select_one(".footnote-content > p").get_text()
    article = build_oxford_html_article(
        html, "https://academic.oup.com/nar/", "10.1093/nar/gky828"
    )
    restored = article_from_payload(json.loads(article.to_json()))
    [record] = restored.metadata.contributions
    assert record.source_text == statement
    assert original.select_one(record.source_selector).get_text() == statement
    assert not record.author_ids
    assert restored.to_ai_markdown(max_tokens="full_text").count(statement) == 1


@pytest.mark.parametrize(
    "version,count", [("2502.10341v3", 6), ("2503.06823v1", 1), ("2504.06792v3", 6)]
)
def test_arxiv_converted_nodes_retain_mathml_tokens(version, count):
    html = (SOURCES / (version + ".html")).read_text()
    nodes = BeautifulSoup(html, "lxml").select("math")
    assert len(nodes) == count
    with html_document("arxiv", html, "https://arxiv.org/html/" + version):
        for node in nodes:
            [result] = read_inline(node)
            assert not result.degraded
            entry = formula_diagnostics()[-1]
            assert entry["node_id"] == node["id"]
            assert entry["source_tex"] == node["alttext"]
            assert entry["validation_errors"] and entry["backend"]
            assert entry["equivalence"]["status"] == "equivalent"
            assert result.latex == entry["final_latex"]
            assert result.latex.count("\u2061") == node.get_text().count("\u2061")
            if node.find("mi", string="…"):
                assert (
                    result.latex.count(r'\mmlToken{mi}[mathvariant="normal"]{…}') == 2
                )
            else:
                assert r"\boldsymbol" in result.latex


def test_copernicus_notation_restarts_columns_in_each_tgroup():
    from paper_fetch.models.render import render_provider_preview
    from paper_fetch.providers._article_markdown_copernicus import parse_copernicus_xml

    raw = (SOURCES / "gmd-9-3975-2016.xml").read_bytes()
    table = ET.fromstring(raw).find(".//{*}table")
    extraction = parse_copernicus_xml(
        raw,
        source_url="https://gmd.copernicus.org/articles/9/3975/2016/gmd-9-3975-2016.xml",
    )
    [obj] = extraction.sources.registry.objects.values()
    assert obj.source_anchor == "App1.Ch1.T1"
    assert [(len(p.grid), len(p.grid[0])) for p in obj.parts] == [(10, 4), (17, 2)]
    for group, part in zip(table.findall("{*}tgroup"), obj.parts, strict=True):
        assert part.status == "exact"
        assert part.declared_cols == group.get("cols")
        assert [(c.colname, c.colnum) for c in part.columns] == [
            (c.get("colname"), c.get("colnum")) for c in group.findall("{*}colspec")
        ]
        physical = [row for g in part.groups for row in g.rows]
        for native, row in zip(group.findall(".//{*}row"), physical, strict=True):
            assert [c.colname for c in row] == [n.get("colname") for n in native]
    text = render_provider_preview(extraction.body_sections)
    assert (
        text.index("minimum surface area for the SUs")
        < text.index("Acronym")
        < text.index("Terrain unit, a subdivision of the terrain")
    )


@pytest.mark.parametrize(
    "paper,anchor,label",
    [("tc-15-1215-2021", "Ch1.E2", "2"), ("gmd-8-3071-2015", "Ch1.E1", "Ch1.E1")],
)
def test_copernicus_xref_can_point_to_a_mathml_row(paper, anchor, label):
    from paper_fetch.models.render import render_provider_preview
    from paper_fetch.models.segments import Link
    from paper_fetch.providers._article_markdown_copernicus import parse_copernicus_xml

    raw = (SOURCES / (paper + ".xml")).read_bytes()
    root = ET.fromstring(raw)
    row = root.find(".//{*}mlabeledtr")
    assert row.get("id") == root.find(".//xref").get("rid") == anchor
    assert ("".join(row[0].itertext()) or anchor) == label
    extraction = parse_copernicus_xml(
        raw, source_url=f"https://{paper.split('-')[0]}.copernicus.org/{paper}.xml"
    )
    [link] = [
        v
        for v in walk_content(extraction.body_sections[0].segments)
        if isinstance(v, Link)
    ]
    assert link.target_ids == (anchor,)
    assert link.children[0].value == label
    assert f"({label})" in render_provider_preview(extraction.body_sections)


def test_oxford_footnote_owners_follow_the_matching_card_notes():
    source = (SOURCES / "gku359.html").read_text()
    doc = BeautifulSoup(source, "lxml")
    text = doc.select_one(".footnote-content p").get_text()
    # The second pass moves one source card out of the initial group.
    for expected in ([0, 1, 2], [0, 2, 3]):
        result = build_oxford_html_article(
            str(doc), "https://academic.oup.com/nar/", "10.1093/nar/gku359"
        )
        article = article_from_payload(json.loads(result.to_json()))
        authors = article.metadata.author_records
        [record] = article.metadata.contributions
        assert (
            record.source_text
            == text
            == doc.select_one(record.source_selector).get_text()
        )
        assert record.author_ids == [authors[i].author_id for i in expected]
        assert [i for i, a in enumerate(authors) if a.equal_contribution] == expected
        assert article.to_ai_markdown(max_tokens="full_text").count(text) == 1
        cards = doc.select(".info-card-author")
        if expected == [0, 1, 2]:
            cards[3].append(cards[1].select_one(".info-card-note").extract())


def test_copernicus_table_citation_preserves_distinct_ftp_label_and_target():
    from paper_fetch.models.render import render_provider_preview
    from paper_fetch.models.segments import Link
    from paper_fetch.providers._article_markdown_copernicus import parse_copernicus_xml

    raw = (SOURCES / "gmd-10-2057-2017.xml").read_bytes()
    [native] = ET.fromstring(raw).findall(".//ext-link")
    destination = native.get("{http://www.w3.org/1999/xlink}href")
    assert native.text != destination
    result = parse_copernicus_xml(
        raw,
        source_url="https://gmd.copernicus.org/articles/10/2057/2017/gmd-10-2057-2017.xml",
    )
    [table] = result.sources.registry.objects.values()
    cell = table.parts[0].groups[-1].rows[3][1]
    [citation] = [v for v in walk_content(cell.content) if isinstance(v, Link)]
    assert citation.destination == destination
    assert citation.children[0].value == native.text
    assert f"[{native.text}]({destination})," in render_provider_preview(
        result.body_sections
    )


def test_copernicus_numbers_from_paired_page_are_absent_in_original_xml():
    from paper_fetch.models.render import render_provider_preview
    from paper_fetch.providers._article_markdown_copernicus import parse_copernicus_xml
    from tests.support.verification.source_coverage import copernicus_panel_labels

    raw = (SOURCES / "nhess-18-2161-2018.xml").read_bytes()
    page = (SOURCES / "nhess-18-2161-2018.html").read_text()
    original = ET.fromstring(raw)
    assert original.findall(".//label") == []
    expected = {"Ch1.T1": "Table 1", "Ch1.F1": "Figure 1"}
    assert copernicus_panel_labels(original, BeautifulSoup(page, "lxml")) == expected
    result = parse_copernicus_xml(
        raw,
        source_url="https://nhess.copernicus.org/articles/18/2161/2018/nhess-18-2161-2018.xml",
        landing_html=page,
    )
    assert {
        o.source_anchor: o.label for o in result.sources.registry.objects.values()
    } == expected
    body = render_provider_preview(result.body_sections)
    assert (
        body.index("**Table 1**")
        < body.index("Landslide trigger classification.")
        < body.index("**Figure 1**")
        < body.index("The location of non-seismically")
    )


def test_copernicus_equation_five_keeps_the_fences_open_across_lines():
    from paper_fetch.models.render import render_provider_preview
    from paper_fetch.providers._article_markdown_copernicus import parse_copernicus_xml

    raw = (SOURCES / "gmd-16-3809-2023.xml").read_bytes()
    row = ET.fromstring(raw).find(".//{*}mlabeledtr")
    assert row.get("id") == "Ch1.E5"
    assert [(n.get("open"), n.get("close")) for n in row.iterfind(".//{*}mfenced")] == [
        ("(", ")"),
        ("(", ""),
        ("", ")"),
    ]
    result = parse_copernicus_xml(
        raw,
        source_url="https://gmd.copernicus.org/articles/16/3809/2023/gmd-16-3809-2023.xml",
    )
    body = render_provider_preview(result.body_sections)
    before, after = body.split(r"\\")
    assert "**5**" in before and "10^{5}" in before
    assert before.split("/")[-1].count(r"\right.") == 2
    assert after.split("8.314")[0].count(r"\left.") == 2
    assert body.count("273.16") == 2 and "^{- 1}" in after


def test_copernicus_aligned_equation_keeps_one_number_for_both_rows():
    from paper_fetch.models.render import render_provider_preview
    from paper_fetch.providers._article_markdown_copernicus import parse_copernicus_xml

    raw = (SOURCES / "ascmo-5-37-2019.xml").read_bytes()
    table = ET.fromstring(raw).find(".//{*}mtable")
    assert [r.tag.split("}")[-1] for r in table] == ["mtr", "mlabeledtr"]
    assert "".join(table[1][0].itertext()) == "2"
    result = parse_copernicus_xml(
        raw,
        source_url="https://ascmo.copernicus.org/articles/5/37/2019/ascmo-5-37-2019.xml",
    )
    body = render_provider_preview(result.body_sections)
    assert body.count("**2**") == 1
    assert body.index("**2**") < body.index(r"\hat{X}") < body.index("m_{x}")
    assert body.count("$$") == 2

"""Problem-list regressions checked against captured originals."""

import re
from copy import deepcopy
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from paper_fetch.providers._arxiv_graphics import (
    INLINE_SVG_PREFIX,
    save_arxiv_inline_svgs,
)
from paper_fetch.providers._arxiv_html import _extract_arxiv_html_markdown
from paper_fetch.runtime import RuntimeContext
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.golden_criteria import golden_criteria_asset
from tests.support.replay import build_article_from_fixture
from tests.support.scientific_content import preserve_dom_scripts, scientific_text_key


def source_article(doi, *, historical=False):
    fixture = golden_corpus_fixture_for_doi(doi, historical=historical)
    soup = BeautifulSoup(
        fixture.raw_path.read_text(),
        "xml" if fixture.raw_path.suffix == ".xml" else "lxml",
    )
    article = build_article_from_fixture(fixture)
    return (
        fixture,
        soup,
        article,
        article.to_ai_markdown(asset_profile="all", include_refs="all"),
    )


def test_pnas_original_integral_nodes_keep_variables_outside_control_words():
    _, soup, _, markdown = source_article("10.1073/pnas.2322622121")
    integral = soup.find("math", id="i182")
    assert integral is not None
    assert [n.get_text() for n in integral.select("mo, mi")] == ["∫", "S", "M", "B"]
    assert r"\int SMB" in markdown
    assert not re.search(r"\\int(?:SMB|D)", markdown)


def test_acs_original_table_note_supplement_link_keeps_publisher_origin():
    _, soup, _, markdown = source_article("10.1021/acsomega.3c06992")
    href = "/acsodf/article-supplement/341563/pdf/ao3c06992_si_001/"
    link = soup.select_one(f'.table-wrap-foot a[href="{href}"]')
    assert link is not None and link.get_text() == "Table S1"
    assert f"[Table S1](https://pubs.acs.org{href})" in markdown


@pytest.mark.parametrize(
    "doi",
    [
        "10.48550/arxiv.2605.06653v1",
        "10.48550/arxiv.2605.06663v1",
        "10.48550/arxiv.2605.06665v1",
        "10.5194/gmd-17-1-2024",
    ],
)
def test_original_footnotes_render_once_in_notes_before_references(doi):
    _, soup, _, markdown = source_article(doi)
    nodes = (
        soup.select(".ltx_note.ltx_role_footnote")
        if "arxiv" in doi
        else soup.select("body p fn")
    )
    assert nodes
    assert "## Notes" in markdown
    body, notes = markdown.split("## Notes", 1)
    notes = notes.split("## References", 1)[0]
    for node in nodes:
        note = deepcopy(node.select_one(".ltx_note_content") or node)
        for marker in list(note.select(".ltx_note_mark, .ltx_tag_note, label")):
            marker.decompose()
        for string in note.strings:
            if string.find_parent(["math", "annotation"]):
                continue
            expected = scientific_text_key(str(string))
            if expected:
                assert expected in scientific_text_key(notes)
        first_prose = next(
            (
                scientific_text_key(str(s))
                for s in note.strings
                if not s.find_parent(["math", "annotation"])
                and len(scientific_text_key(str(s))) > 30
            ),
            "",
        )
        if first_prose:
            assert first_prose not in scientific_text_key(body)
    if "gmd" in doi:
        assert "21 February 2020<sup>1</sup> with the release" in body
        for label in ("2", "3"):
            assert markdown.count(f"\n**{label}**\n\n$$\n") == 1


def test_original_arxiv_appendix_vectors_are_saved_with_their_text(tmp_path):
    fixture = golden_corpus_fixture_for_doi("10.48550/arxiv.2605.06663v1")
    original = fixture.raw_path.read_text()
    source = BeautifulSoup(original, "lxml").select("svg.ltx_picture")
    assert len(source) == 21
    extraction = _extract_arxiv_html_markdown(
        original, fixture.source_url, metadata={"doi": fixture.doi}
    )
    assets = [
        a for a in extraction.extracted_assets if a["url"].startswith(INLINE_SVG_PREFIX)
    ]
    assert len(assets) == len(source)
    result = save_arxiv_inline_svgs(
        assets,
        output_dir=tmp_path,
        article_id=fixture.doi,
        source_url=fixture.source_url,
        context=RuntimeContext(),
    )
    assert not result["asset_failures"]
    for asset, svg in zip(result["assets"], source, strict=True):
        saved = Path(asset["path"]).read_text()
        assert asset["image_id"] == svg["id"]
        assert svg.select_one("foreignobject").get_text(
            " ", strip=True
        ) in BeautifulSoup(saved, "xml").get_text(" ", strip=True)
        assert asset["url"] in extraction.markdown_text


def test_original_science_model_statistics_and_covariate_order():
    _, soup, article, markdown = source_article("10.1126/sciadv.adm9732")
    table = soup.find("table")
    assert table is not None
    model_rows = [r for r in table.select("tbody > tr") if r.find("th", rowspan=True)]
    assert [r.th.get_text() for r in model_rows] == [
        "Composition + Disturbance",
        "Composition",
        "Disturbance",
    ]
    rendered = BeautifulSoup(markdown, "lxml").find("table")
    assert rendered is not None
    source_rows = table.select("tbody > tr")
    output_rows = rendered.select("tbody > tr")
    assert len(source_rows) == len(output_rows) == 14
    obj = next(o for o in article.object_registry.objects.values() if o.kind == "table")
    group = next(g for g in obj.parts[0].groups if g.role == "tbody")
    assert [int(row.th["rowspan"]) for row in model_rows] == [8, 3, 4]
    for index, (original, model, actual) in enumerate(
        zip(source_rows, group.rows, output_rows, strict=True)
    ):
        for cell, field, delivered in zip(
            original.find_all(["td", "th"], recursive=False),
            model,
            actual.find_all(["td", "th"], recursive=False),
            strict=True,
        ):
            assert field.declared_rowspan == cell.get("rowspan")
            assert field.tag == cell.name == delivered.name
            assert field.scope == cell.get("scope") == delivered.get("scope")
            # The final group declares four rows but only three physical rows exist.
            assert int(delivered.get("rowspan", 1)) == min(
                int(cell.get("rowspan", 1)), len(source_rows) - index
            )
            assert delivered.get_text(strip=True) == cell.get_text(strip=True)
    assert [int(r.th["rowspan"]) for r in output_rows if r.th] == [8, 3, 3]
    assert rendered.get_text().count("0.624") == 1


def test_captured_springer_independent_tables_use_full_acquisition_path():
    for doi in ("10.1007/s10584-011-0143-4", "10.1038/s43247-024-01295-w"):
        fixture, _, _, markdown = source_article(doi)
        page = BeautifulSoup(
            golden_criteria_asset(fixture.doi, "table1.html").read_text(), "lxml"
        )
        table = page.find("table")
        assert table is not None
        for row in table.select("tbody tr"):
            for cell in row.find_all(["th", "td"], recursive=False):
                preserve_dom_scripts(cell)
                expected = scientific_text_key(cell.get_text(" ", strip=True))
                if expected:
                    assert expected in scientific_text_key(markdown)
        assert "Missing fixture response" not in markdown


def test_original_mdpi_cell_image_and_list_boundaries():
    _, soup, _, markdown = source_article("10.3390/w15040758", historical=True)
    image = soup.select_one("table img")
    assert image is not None
    assert image["data-lsrc"] in markdown
    _, soup, _, markdown = source_article("10.3390/s23010001", historical=True)
    pairs = soup.select_one("ul.html-bullet > li > dl.html-simple")
    labels = pairs.find_all("dt", recursive=False)
    definitions = pairs.find_all("dd", recursive=False)
    assert len(labels) == len(definitions) == 3
    start = markdown.index("#### 4.4.8.")
    for label, definition in zip(labels, definitions, strict=True):
        item = f"  - {label.get_text(strip=True)} {definition.get_text(strip=True)}"
        start = markdown.index(item, start) + len(item)
    assert not re.search(r"(?m)^–$", markdown)
    assert "## Abbreviations" in markdown


def test_original_xml_lists_keep_equations_inside_their_source_items():
    _, soup, _, markdown = source_article("10.1371/journal.pone.0126635")
    formulas = soup.select("list-item disp-formula")
    assert len(formulas) >= 16
    for formula in formulas:
        label = formula.find("label")
        if label is not None:
            assert label.get_text(strip=True) in markdown
    assert "   $$" in markdown or "  $$" in markdown
    assert not re.search(r"\\(?:mkern|mspace)\{?(?:3480|720|\d{5,})mu", markdown)

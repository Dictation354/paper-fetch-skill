"""Existing full papers promoted only after source structure/content review."""

import re
from urllib.parse import urlsplit

import pytest
from bs4 import BeautifulSoup

from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.support.markdown_presentation import markdown_soup
from tests.support.replay import build_article_from_fixture
from tests.support.reviewed_html_publisher_content import _table_cell
from tests.support.reviewed_publisher_content import _words
from tests.support.variant_content_scenarios import VARIANTS


@pytest.mark.parametrize("doi,headings,anchors,references", VARIANTS)
def test_reviewed_variant_structure_and_content(doi, headings, anchors, references):
    fixture = golden_corpus_fixture_for_doi(
        doi,
        historical=doi
        in {"10.48550/arxiv.2605.06556v1", "10.48550/arxiv.2605.06665v1"},
    )
    soup = BeautifulSoup(fixture.raw_path.read_text(), "html.parser")
    article = build_article_from_fixture(fixture)
    rendered = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )
    assert article.quality.has_fulltext
    assert article.doi == doi
    assert len(article.references) == references
    cursor = 0
    for heading in headings:
        assert _words(heading) in _words(soup.get_text(" ", strip=True))
        normalized = _words(
            "\n".join(line for line in rendered.splitlines() if line.startswith("#"))
        )
        cursor = normalized.index(_words(heading), cursor) + len(_words(heading))
    for anchor in anchors:
        assert _words(anchor) in _words(soup.get_text(" ", strip=True))
        assert _words(anchor) in _words(rendered)
    if fixture.provider == "arxiv":
        # Check the complete visible bibliography, not only its count.
        nodes = soup.select(".ltx_bibitem")
        assert len(nodes) == references
        for node, reference in zip(nodes, article.references, strict=True):
            for label in node.select(".ltx_tag"):
                label.decompose()
            for run in node.strings:
                if len(_words(run)) > 40:
                    assert _words(run) in _words(reference.raw)
        # A real in-body citation must refer to an existing bibliography entry.
        callouts = soup.select(".ltx_cite a[href]")
        assert callouts
        assert any(
            soup.find(id=urlsplit(a["href"]).fragment) is not None
            for a in callouts
            if urlsplit(a["href"]).fragment
        )


@pytest.mark.parametrize(
    "doi,rows", [("10.1093/beheco/arag047", 8), ("10.1093/molehr/gaaf013", 20)]
)
def test_oup_metric_tables_are_not_manuscript_tables(doi, rows):
    fixture = golden_corpus_fixture_for_doi(doi)
    soup = BeautifulSoup(fixture.raw_path.read_text(), "html.parser")
    # The only table in each capture is the site's hidden monthly view counter.
    table = soup.select_one("#MetricsModalContents table")
    assert table is not None
    assert len(table.select("tbody tr")) == rows
    assert len(soup.select("table")) == 1
    article = build_article_from_fixture(fixture)
    rendered = article.to_ai_markdown(
        include_refs="none", asset_profile="body", max_tokens="full_text"
    )
    assert [h.get_text(strip=True) for h in table.select("th")] == [
        "Month:",
        "Total Views:",
    ]
    assert all(
        row.td.get_text(strip=True) not in rendered for row in table.select("tbody tr")
    )
    assert "Total Views:" not in rendered
    assert not [a for a in article.assets if a.kind == "table"]


def test_arxiv_unipool_full_data_table_and_kubo_methods_after_bibliography():
    # These variants exercise data tables and a Methods section after the
    # source bibliography; existing mechanism tests cover panel/list rendering.
    doi = "10.48550/arxiv.2605.06665v1"
    fixture = golden_corpus_fixture_for_doi(doi)
    soup = BeautifulSoup(fixture.raw_path.read_text(), "html.parser")
    markdown = build_article_from_fixture(fixture).to_ai_markdown(
        max_tokens="full_text"
    )
    table = soup.select_one("figure.ltx_table table")
    assert table is not None
    for math_node in table.select("math[alttext]"):
        math_node.replace_with(math_node["alttext"])
    actual = markdown_soup(markdown).table
    for row, output in zip(table.select("tr"), actual.select("tr"), strict=True):
        for source, saved in zip(
            row.find_all(["td", "th"], recursive=False),
            output.find_all(["td", "th"], recursive=False),
            strict=True,
        ):
            assert _table_cell(source.get_text(" ", strip=True)) == _table_cell(
                saved.get_text(" ", strip=True)
            ).replace("$", "")
            for span in ("rowspan", "colspan"):
                assert source.get(span, "1") == saved.get(span, "1")
    fixture = golden_corpus_fixture_for_doi("10.48550/arxiv.2605.06666v1")
    soup = BeautifulSoup(fixture.raw_path.read_text(), "html.parser")
    source_nodes = list(soup.find_all(True))
    methods = next(
        h for h in soup.select("h3") if "Preparation of highly imbalanced" in h.text
    )
    assert source_nodes.index(
        soup.select_one(".ltx_bibliography")
    ) < source_nodes.index(methods)

    markdown = build_article_from_fixture(fixture).to_ai_markdown(
        include_refs="all", max_tokens="full_text"
    )
    assert markdown.index("Preparation of highly imbalanced") < markdown.index(
        "## References"
    )
    # Native TeX source in this variant supplies the actual equation identity.
    math = soup.select_one("math[alttext]")
    assert math is not None
    assert re.sub(r"\s+", "", math["alttext"]) in re.sub(r"\s+", "", markdown)


@pytest.mark.parametrize("historical,count", [(True, 36), (False, 66)])
def test_unipool_reference_order_by_capture(historical, count):
    from tests.support.canonical_content import source_reference_text

    fixture = golden_corpus_fixture_for_doi(
        "10.48550/arxiv.2605.06665v1", historical=historical
    )
    soup = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    refs = build_article_from_fixture(fixture).references
    originals = soup.select(".ltx_bibitem")
    assert len(originals) == len(refs) == count
    for node, ref in zip(originals, refs, strict=True):
        expected = source_reference_text(fixture, node)
        assert _words(re.sub(r"^\\?\[\d+\\?\]\s*", "", ref.raw)) == _words(expected)

from __future__ import annotations

import re
import unittest

from tests.golden_corpus import (
    build_article_from_fixture,
    golden_corpus_fixture_for_doi,
)

DOI = "10.5194/acp-24-1-2024"
LANDING_URL = "https://acp.copernicus.org/articles/24/1/2024/"
XML_URL = "https://acp.copernicus.org/articles/24/1/2024/acp-24-1-2024.xml"
PDF_URL = "https://acp.copernicus.org/articles/24/1/2024/acp-24-1-2024.pdf"
MARKDOWN_REVIEWED_FIXTURES = {
    "structure": "10.5194_acp-24-1-2024",
    "figure": "10.5194_acp-24-1-2024",
    "references": "10.5194_acp-24-1-2024",
    "pdf_fallback": "10.5194_acp-1-1-2001",
}


if __name__ == "__main__":
    unittest.main()


def test_real_acp_figure_and_numbered_equations() -> None:
    article = build_article_from_fixture(golden_corpus_fixture_for_doi(DOI))
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )
    # original.xml Ch1.F1, Ch1.E6 and Ch1.E8; MathML mfrac/msub/msubsup.
    url = "https://acp.copernicus.org/articles/24/1/2024/acp-24-1-2024-f01.png"
    figure = next(
        a for a in article.assets if a.kind == "figure" and a.download_url == url
    )
    assert "DOC-normalized mass absorption coefficients" in figure.caption
    image = f"![Figure 1]({url})"
    assert markdown.count(image) == 1
    assert (
        markdown.index("**Figure 1**")
        < markdown.index("DOC-normalized mass absorption coefficients")
        < markdown.index(image)
    )
    from tests.support.canonical_content import comparable_cell

    for number, expected in [
        (6, r"\mathrm{\Phi}_{\mathrm{Ox}} = \frac{P_{\mathrm{Ox}}}{R_{\mathrm{abs}}},"),
        (8, r"[\mathrm{Ox}] = \frac{P_{\mathrm{Ox}}}{k_{\mathrm{Ox}}^{′}},"),
    ]:
        equation = re.search(r"\n" + str(number) + r"\s*\$\$(.*?)\$\$", markdown, re.S)
        assert equation and comparable_cell(expected) == comparable_cell(equation[1])


def test_real_bg_table_preserves_cals_column_associations() -> None:
    article = build_article_from_fixture(
        golden_corpus_fixture_for_doi("10.5194/bg-21-1-2024")
    )
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )
    # original.xml Ch1.T1: col2-col6 saline soils; col7 cottonseed meal.
    assert "Soil samples and cottonseed meal properties." in markdown
    compact = re.sub(r"\s+", " ", markdown)
    assert (
        "| | Salinity 1 | Salinity 2 | Salinity 3 | Salinity 4 | Salinity 5 | Cottonseed / meal |"
        in compact
    )
    assert "| Total C (%) | 3.38b | 3.18c | 3.16c | 3.57a | 3.35b | 42.98 |" in compact
    assert "| Total N (%) | 0.18d | 0.19d | 0.20c | 0.22b | 0.26a | 5.84 |" in compact
    assert "| Salinity (%) | 0.25e | 0.58d | 0.75c | 1.00b | 2.64a | ND |" in compact


def test_original_gmd_footnote_ownership_and_continuation():
    from paper_fetch.xml_security import parse_xml

    fixture = golden_corpus_fixture_for_doi("10.5194/gmd-17-1-2024")
    root = parse_xml(fixture.raw_path.read_bytes(), allow_external_doctype=True)
    source = root.find("./body//fn[@id='Ch1.Footn1']")
    assert source is not None
    note_text = " ".join("".join(source.itertext()).split())
    following = " ".join(source.tail.split()).split(".")[0]
    article = build_article_from_fixture(fixture)
    (notes,) = (s for s in article.sections if s.heading == "Notes")
    assert notes.source_selector == "./body//fn" and notes.kind == "back_matter"
    assert note_text in " ".join(notes.text.split())
    assert any(s.kind == "body" and following in s.text for s in article.sections)
    markdown = " ".join(
        article.to_ai_markdown(
            include_refs="all", max_tokens="full_text", asset_profile="all"
        ).split()
    )
    assert markdown.count(note_text) == 1
    assert markdown.index(following) < markdown.index(note_text)


def test_original_jats_correspondence_keeps_source_names_addresses_and_location():
    from bs4 import BeautifulSoup
    from markdown_it import MarkdownIt

    from paper_fetch.xml_security import parse_xml
    from tests.golden_corpus import iter_golden_corpus_fixtures

    for fixture in iter_golden_corpus_fixtures():
        if fixture.provider != "copernicus" or fixture.route_kind != "xml":
            continue
        root = parse_xml(fixture.raw_path.read_bytes(), allow_external_doctype=True)
        source = root.find("./front/article-meta/author-notes/corresp")
        assert source is not None
        expected = " ".join("".join(source.itertext()).split())
        article = build_article_from_fixture(fixture)
        (notes,) = (s for s in article.sections if s.heading == "Correspondence")
        assert notes.kind == "back_matter"
        assert (
            notes.source_selector == "./front/article-meta/author-notes[1]/corresp[1]"
        )
        visible = BeautifulSoup(
            MarkdownIt().render(notes.text), "html.parser"
        ).get_text()
        assert " ".join(visible.split()) == expected
        markdown = " ".join(
            article.to_ai_markdown(
                include_refs="all", max_tokens="full_text", asset_profile="all"
            ).split()
        )
        assert markdown.count(" ".join(notes.text.split())) == 1
        assert "\\floatpos" not in markdown and "\\runningtitle" not in markdown

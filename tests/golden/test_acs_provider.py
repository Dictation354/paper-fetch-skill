from __future__ import annotations

from unittest import mock
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from paper_fetch.providers import _acs_html
from paper_fetch.providers.atypon_browser_workflow import (
    extract_atypon_browser_workflow_markdown,
)
from paper_fetch.providers.atypon_browser_workflow.asset_scopes import (
    extract_browser_workflow_asset_html_scopes,
)
from paper_fetch.providers.browser_workflow.assets import (
    _discover_browser_workflow_figure_original_url,
)
from tests.golden_criteria import golden_criteria_asset

ACS_SAMPLE_DOI = "10.1021/acsomega.4c03987"
ACS_SAMPLE_LANDING = f"https://pubs.acs.org/doi/{ACS_SAMPLE_DOI}"
ACS_FORMULA_DOI = "10.1021/acsomega.3c06992"


def test_acs_paired_figure_retains_viewer_only_caption_paragraph(tmp_path):
    from dataclasses import replace

    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import (
        build_article_from_fixture,
        golden_corpus_fixture_for_doi,
    )
    from tests.support.markdown_presentation import visible_markdown

    fixture = golden_corpus_fixture_for_doi(ACS_SAMPLE_DOI)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    figure = source.select_one(".fig-section[data-id]")
    viewer = source.find(class_="fig-modal", attrs={"content-id": figure["data-id"]})
    if viewer is None:
        viewer = source.find(class_="fig-modal", id=figure["data-id"])
    caption = figure.select_one(".graphic-bottom .caption")
    alternate = viewer.select_one(".graphic-bottom .caption")
    assert alternate == caption
    # Insert a paragraph on each side of the caption's repeated source text.
    note = source.new_tag("p")
    note.string = "Panel annotations follow the order of the labeled molecules."
    alternate.append(note)
    first_note = source.new_tag("p")
    first_note.string = "The inset uses the scale of the first panel."
    alternate.insert(0, first_note)
    path = tmp_path / "original.html"
    path.write_text(str(source))
    binding = dict(fixture.baseline_input, path=str(path))
    article = build_article_from_fixture(
        replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
    )
    restored = article_from_payload(article.to_dict())
    original_text = " ".join(caption.stripped_strings)
    sections = [
        s for s in restored.sections if original_text in visible_markdown(s.text)
    ]
    assert len(sections) == 1
    assert note.string in sections[0].text
    output = visible_markdown(
        restored.to_ai_markdown(
            include_refs="all", asset_profile="body", max_tokens="full_text"
        )
    )
    cursor = 0
    for text in (first_note.string, original_text, note.string):
        assert output.count(text) == 1
        cursor = output.index(text, cursor) + len(text)


def test_acs_silverchair_structure_fixture_extracts_complete_current_article() -> None:

    html = golden_criteria_asset(ACS_SAMPLE_DOI, "original.html").read_text(
        encoding="utf-8"
    )
    # The original already contains a loaded nested Figshare article. Verify
    # this positive template separately from the oversized injected viewer.
    soup = BeautifulSoup(html, "lxml")
    viewer = soup.select_one("figshare-widget article")
    assert viewer is not None
    assert "Skip to fig share navigation" in viewer.get_text(" ", strip=True)

    markdown, extraction = extract_atypon_browser_workflow_markdown(
        html,
        ACS_SAMPLE_LANDING,
        "acs",
        metadata={
            "doi": ACS_SAMPLE_DOI,
            "title": (
                "Functionalized Metal-Free Carbon Nanosphere Catalyst for the "
                "Selective C–N Bond Formation under Open-Air Conditions"
            ),
        },
    )
    body_html, supplementary_html = extract_browser_workflow_asset_html_scopes(
        html,
        ACS_SAMPLE_LANDING,
        "acs",
    )
    assets = _acs_html.scoped_asset_extractor(
        body_html,
        ACS_SAMPLE_LANDING,
        asset_profile="all",
        supplementary_html_text=supplementary_html,
    )

    assert len(markdown) > 30_000
    assert "## 1. Introduction" in markdown
    assert "## 5. Conclusions" in markdown
    assert "Open figure viewer" not in markdown
    assert "Close modal" not in markdown
    assert "View Large" not in markdown
    assert "Skip to fig share navigation" not in markdown
    assert len(extraction["references"]) == 45
    assert extraction["references"][0]["year"] == "2018"
    graphic = soup.select_one(".graphical-abstract .fig-graphic img")
    assert [a["url"] for a in assets if a["heading"] == "Visual Abstract"] == [
        graphic.get("data-src") or graphic["src"]
    ]
    assert sum(asset["kind"] == "figure" for asset in assets) == 11
    figures = [asset for asset in assets if asset.get("dom_id", "").startswith("fig")]
    table_graphics = [
        asset for asset in assets if asset.get("dom_id") in {"gr8", "gr9"}
    ]
    assert len(table_graphics) == 2
    assert all("Expires=" in asset["url"] for asset in table_graphics)
    assert all(not asset.get("full_size_url") for asset in table_graphics)
    assert all(
        urlparse(figure["full_size_url"]).hostname == "acs.silverchair-cdn.com"
        for figure in figures
    )
    assert [
        urlparse(figure["full_size_url"]).path.rsplit("/", 1)[-1] for figure in figures
    ] == [f"ao4c03987_{index:04d}.png" for index in range(1, 9)]
    assert [asset["url"] for asset in assets if asset["kind"] == "supplementary"] == [
        "https://pubs.acs.org/acsodf/article-supplement/358560/pdf/ao4c03987_si_001/"
    ]

    figure_page_fetcher = mock.Mock()
    assert (
        _discover_browser_workflow_figure_original_url(
            figures[0],
            figure_page_fetcher=figure_page_fetcher,
            direct_original_first=True,
        )
        == ""
    )
    figure_page_fetcher.assert_not_called()


def test_acs_silverchair_formula_fixture_preserves_mathml_and_tables() -> None:
    html = golden_criteria_asset(ACS_FORMULA_DOI, "original.html").read_text(
        encoding="utf-8"
    )

    markdown, extraction = extract_atypon_browser_workflow_markdown(
        html,
        f"https://pubs.acs.org/doi/{ACS_FORMULA_DOI}",
        "acs",
        metadata={
            "doi": ACS_FORMULA_DOI,
            "title": (
                "General Equation to Estimate the Physicochemical Properties "
                "of Aliphatic Amines"
            ),
        },
    )

    assert len(markdown) > 45_000
    assert markdown.count("$$") == 42
    assert r"S_{\mathrm{CNE}}" in markdown
    first_table = BeautifulSoup(html, "lxml").select_one(".table-overflow table")
    expected_headers = [
        cell.get_text(" ", strip=True)
        for cell in first_table.select("thead tr:first-child th")
    ]
    output_header = next(
        line for line in markdown.splitlines() if line.startswith("| *n*")
    )
    assert (
        [value.strip().strip("*") for value in output_header.strip("|").split("|")][:2]
        == expected_headers[:2]
        == ["n", "PEI"]
    )
    assert "## 3. Conclusions" in markdown
    assert len(extraction["references"]) == 20
    assert extraction["references"][0]["year"] == "2015"


def test_acs_archived_source_positions_notes_and_bibliography(subtests):
    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import iter_golden_corpus_fixtures
    from tests.support.markdown_presentation import visible_markdown
    from tests.support.replay import (
        build_article_from_fixture,
        persisted_fixture_markdown,
    )
    from tests.support.scientific_content import scientific_text_key

    for fixture in iter_golden_corpus_fixtures():
        if fixture.provider != "acs" or fixture.route_kind == "pdf_fallback":
            continue
        with subtests.test(doi=fixture.doi):
            soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
            article = build_article_from_fixture(fixture)
            restored = article_from_payload(article.to_dict())
            assert restored is not None
            output = persisted_fixture_markdown(fixture, restored)
            assert output == persisted_fixture_markdown(fixture, article)
            body = soup.select_one(".article-body")
            for viewer in body.select("figshare-widget"):
                viewer.decompose()
            source_headings = [
                h
                for h in body.select("h2,h3,h4,h5,h6")
                if "backreferences-title" not in h.get("class", ())
            ]
            assert [
                "".join(visible_markdown("## " + s.heading).split())
                for s in restored.sections
                if s.heading
            ] == [
                "".join(h.stripped_strings).replace(" ", "").replace("\n", "")
                for h in source_headings
            ]
            assert all(s.source_selector for s in restored.sections)
            assert [s.heading for s in restored.sections if s.kind == "abstract"] == [
                "Abstract",
                "Visual Abstract",
            ]
            assert len(restored.references) == len(body.select(".ref-list .ref"))
            front = " ".join(
                s.text for s in restored.sections if s.kind == "front_matter"
            )
            notes = soup.select(
                ".widget-ArticleTopInfo .wi-footnotes .article-footnote"
            )
            for note in notes:
                for string in note.stripped_strings:
                    key = scientific_text_key(string)
                    if key:
                        assert key in scientific_text_key(front)
                for email in note.select('a[href^="mailto:"]'):
                    assert email["href"] in output
            for subject in body.select(
                ".content-metadata-taxonomies .article-metadata > a[href]"
            ):
                assert subject.get_text(" ", strip=True) in front
            for label in (
                "Open figure viewer",
                "Close modal",
                "View Large",
                "Download to Slide",
                "Skip to fig share navigation",
            ):
                assert label not in output
            for label in body.select(".formula-wrap > .label"):
                number = label.get_text(strip=True)
                assert output.count(f"**Equation {number[1:-1]}.**") == 1
                assert f"\n{number}\n" not in output
            for ref, original in zip(
                restored.references, body.select(".ref-list .ref"), strict=True
            ):
                for link in original.select(".pub-id-doi a[href]"):
                    assert link["href"] in ref.raw
                assert all(
                    value not in ref.raw
                    for value in ("Google Scholar", "OpenURL", "Search ADS")
                )

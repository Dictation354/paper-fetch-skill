"""Replay both publisher responses and compare delivery to the untouched DOM."""

import json
from unittest.mock import Mock

import pytest
from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from paper_fetch.delivery.receipts import save_reading_artifacts
from paper_fetch.models.codec import article_from_payload
from paper_fetch.models.schema import FetchEnvelope
from paper_fetch.providers.innovation import InnovationClient
from tests.golden_criteria import golden_criteria_asset
from tests.support.scientific_content import scientific_text_key

DOIS = ("10.59717/j.xinn-geo.2023.100034", "10.59717/j.xinn-energy.2025.100120")


def response(doi, filename):
    return {
        "url": "https://www.the-innovation.org/article/doi/" + doi,
        "headers": {},
        "body": golden_criteria_asset(doi, filename).read_bytes(),
    }


@pytest.mark.parametrize("doi", DOIS)
def test_unloaded_landing_page_is_limited(doi):
    landing = response(doi, "landing.html")
    page = BeautifulSoup(landing["body"], "lxml")
    shell = page.select_one("#FullText")
    assert (
        shell.select_one("img")
        and not shell.select_one("p")
        and page.select_one("#References tr")
    )
    # Replay the page's actual unloaded target as the empty body variant.
    body = {
        "url": landing["url"],
        "body": json.dumps({"htmlContent": shell.decode_contents()}).encode(),
    }
    transport = Mock()
    transport.request.side_effect = [landing, body]
    result = InnovationClient(transport, {}).fetch_result(doi, {}, None)
    assert result.trace[-1].outcome == "fail"
    for model in (
        result.article,
        article_from_payload(json.loads(result.article.to_json())),
    ):
        assert not model.quality.has_fulltext and not model.sections
        assert len(model.references) == len(page.select("#References tr.document-box"))


@pytest.mark.parametrize("doi", DOIS)
def test_source_order_references_and_reading_files(doi, tmp_path):
    landing, body = response(doi, "landing.html"), response(doi, "response.json")
    page = BeautifulSoup(landing["body"], "lxml")
    fragment = BeautifulSoup(json.loads(body["body"])["htmlContent"], "lxml")
    transport = Mock()
    transport.request.side_effect = [landing, body]
    result = InnovationClient(transport, {}).fetch_result(doi, {}, None)
    article = article_from_payload(json.loads(result.article.to_json()))
    assert article.quality.has_fulltext and article.source == "innovation_html"
    renderer = MarkdownIt("commonmark", {"html": True})
    first_paragraph = fragment.select_one("section > p").get_text()
    actual = BeautifulSoup(
        renderer.render(article.sections[0].text), "lxml"
    ).p.get_text()
    assert " ".join(actual.split()) == " ".join(first_paragraph.split())
    expected_sections = fragment.body.find_all("section", recursive=False)
    for section, original in zip(article.sections, expected_sections, strict=True):
        heading = original.find(["h3", "h4"], recursive=False)
        if heading:
            assert section.heading.strip("*") == heading.get_text(" ", strip=True)
            assert section.level == int(heading.name[1]) - 1
        else:
            assert section.heading == ""
        # Each image/table belongs between the surrounding paragraphs of its own section.
        for obj in original.select(":scope > .figure"):
            before = obj.find_previous_sibling("p").get_text()[:40]
            after = obj.find_next_sibling("p").get_text()[:40]
            marker = (
                obj.img["src"]
                if obj.select_one("img.figure_img")
                else obj.select_one(".tableTitle").get_text(" ", strip=True)
            )
            key = scientific_text_key(section.text) if obj.select_one("table") else None
            if key is not None:
                position = key.index(scientific_text_key(marker))
                assert (
                    key.index(scientific_text_key(before))
                    < position
                    < key.index(scientific_text_key(after))
                )
            else:
                preceding, following = section.text.split(marker)
                assert scientific_text_key(before) in scientific_text_key(preceding)
                assert scientific_text_key(after) in scientific_text_key(following)
        first = original.find("p")
        if first is not None:
            assert scientific_text_key(first.get_text()[:70]) in scientific_text_key(
                section.text
            )

    expected_refs = page.select("#References tr.document-box")
    for ref, row in zip(article.references, expected_refs, strict=True):
        cell = row.select_one("td.td2")
        crossref = cell.select_one(".ref-btn a[href^='https://doi.org/']")
        if crossref:
            assert ref.doi == crossref["href"].removeprefix("https://doi.org/").lower()
        assert ref.raw.startswith(row.select_one("td.td1").get_text(strip=True))
        cell.select_one(".ref-btn").decompose()
        assert scientific_text_key(cell.get_text()) in scientific_text_key(ref.raw)
    markdown = article.to_ai_markdown(
        include_refs="all", max_tokens="full_text", asset_profile="body"
    )
    assert "View in Article" not in markdown and "Google Scholar" not in markdown
    assert "DownLoad:" not in markdown and "PowerPoint" not in markdown
    envelope = FetchEnvelope(
        doi=doi,
        article=article,
        source=article.source,
        quality=article.quality,
        markdown=markdown,
    )
    save_reading_artifacts(tmp_path, envelope=envelope)
    delivered = (tmp_path / "body.md").read_text()
    lines = delivered.splitlines()
    index = json.loads((tmp_path / "sections.json").read_text())["sections"]
    for section in article.sections:
        if section.heading:
            item = next(s for s in index if s["title"] == section.heading)
            assert (
                lines[item["start_line"] - 1]
                == "#" * section.level + " " + section.heading
            )
    figure_images = fragment.select("._figclass img.figure_img")
    from paper_fetch.models.objects import descriptors

    images = list(descriptors(json.loads((tmp_path / "objects.json").read_text())))
    for original, asset in zip(figure_images, images, strict=True):
        (position,) = asset["body_positions"]
        assert original["src"] in lines[position["line"] - 1]
        caption = original.find_parent(class_="_figclass").select_one(".figure_caption")
        assert scientific_text_key(caption.get_text()) in scientific_text_key(delivered)
    assert f"References ({len(expected_refs)} total" in delivered
    if fragment.select_one("table"):
        results = next(s for s in index if s["title"] == "RESULTS")
        children = [
            s
            for s in index
            if results["start_line"] < s["start_line"] <= results["subtree_end_line"]
        ]
        assert [s["title"] for s in children] == [
            h.get_text(" ", strip=True) for h in fragment.select("h4")
        ]
        section = article.sections[5].text
        marks = [
            "![Figure]",
            "**Table 1.",
            "-0.62 (3)",
            "Note: December-January-February",
            "![Figure]",
        ]
        cursor = 0
        for mark in marks:
            cursor = section.index(mark, cursor) + len(mark)
    else:
        opening = fragment.select_one("section > p").get_text()
        assert opening in article.sections[0].text and delivered.count(opening) == 1

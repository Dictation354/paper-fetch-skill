"""P08/P26 source-object identities, occurrence counts, content and positions."""

import re
from collections import Counter
from types import SimpleNamespace
from urllib.parse import unquote, urljoin

import pytest
from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from paper_fetch.models.markdown import iter_markdown_images
from tests.golden_criteria import golden_criteria_sample_for_doi, source_selections
from tests.paths import REPO_ROOT
from tests.support.canonical_content import source_prose_blocks
from tests.support.object_content import (
    assert_image_occurrences,
    assert_object_position,
    assert_source_tables,
    rendered_tables,
)
from tests.support.reviewed_publisher_content import _words
from tests.support.test_evidence import evidence_cache
from tests.support.verified_source_inputs import (
    build_verified_source_article,
    inspect_original,
)

CONTROL = "10.1146/annurev-control-090419-075625"
CASES = {
    "10.1146/annurev-control-030123-013355": (
        ["t1", "t2", "t3"],
        "TERMS AND DEFINITIONS",
    ),
    CONTROL: (["t1"], None),
    "10.1146/annurev-environ-102511-084654": ([], "TERMS AND DEFINITIONS"),
    "10.1146/annurev-med-120811-171056": (["t1"], "TERMS AND DEFINITIONS"),
    "10.1146/annurev-neuro-062111-150343": ([], "FOOTNOTES"),
}


@evidence_cache
def _source(doi):
    rows = source_selections()
    row = next((r for r in rows if r["doi"] == doi), None)
    if row is None:
        sample = golden_criteria_sample_for_doi(doi)
        row = dict(
            doi=doi,
            provider="annualreviews",
            format="html",
            sample_id=sample["sample_id"],
            source_url=sample["source_url"],
            source="tests/fixtures/golden_criteria/10.1146_annurev-neuro-062111-150343/acquisition/assets-2026-09-15/annualreviews-headed-all-001-browser_dom.html",
        )
    raw = (REPO_ROOT / row["source"]).read_bytes()
    identity = inspect_original(raw, "annualreviews", doi, row["source_url"])
    assert identity and identity["identity"] == "matched"
    article = build_verified_source_article({**row, "identity": identity})
    soup = BeautifulSoup(raw.decode(), "lxml")
    if CASES[doi][0]:
        from paper_fetch.extraction.source_ledger import DocumentSources, Resource
        from tests.support.object_content import table_reading

        sources = DocumentSources()
        sources.add(Resource("primary", "html", raw, row["source_url"]))
        assert_source_tables(sources, table_reading(article))
    markdown = article.to_ai_markdown(include_refs="all", asset_profile="all")
    # Compare source occurrence identities after resolving persistent image
    # paths through the article's recorded original URL.
    if doi == CONTROL:
        formulas = [i for i in iter_markdown_images(markdown) if i.alt == "Formula"]
        original_urls = [
            urljoin(row["source_url"], n["src"])
            for n in soup.select('#itemFullTextId img[src*="/eq-075625-"]')
        ]
        # Equal byte streams can serve distinct equation URLs. Resolve each
        # occurrence against its own source object before comparing positions.
        for image, origin in reversed(list(zip(formulas, original_urls, strict=True))):
            asset = next(
                a
                for a in article.assets
                if origin in {a.url, a.download_url, a.original_url, a.source_url}
            )
            assert image.url in {asset.path, origin}
            markdown = (
                markdown[: image.start]
                + image.text.replace(image.url, origin)
                + markdown[image.end :]
            )
    for asset in article.assets:
        origin = asset.download_url or asset.original_url
        if asset.path and origin:
            markdown = markdown.replace(f"]({asset.path})", f"]({origin})")
    fixture = SimpleNamespace(provider="annualreviews", doi=doi)
    runs = [run for _, group in source_prose_blocks(fixture, soup) for run in group]
    return soup, article, markdown, row["source_url"], runs


def test_control_figure_and_all_formula_objects_render_once_in_source_positions():
    soup, article, markdown, source_url, runs = _source(CONTROL)
    body = soup.select_one("#itemFullTextId")
    formulas = body.select('img[src*="/eq-075625-"]')
    expected = [urljoin(source_url, n["src"]) for n in formulas]
    assert len(expected) == len(set(expected)) == 128
    images = list(iter_markdown_images(markdown))
    actual = [i for i in images if "/eq-075625-" in i.url]
    assert_image_occurrences(markdown, expected)
    for original, rendered in zip(formulas, actual, strict=True):
        checked = assert_object_position(
            original, markdown, rendered.start, rendered.end, runs
        )
        assert checked, ("formula lacks a retained prose boundary", original["src"])
    figures = body.select(".figure[id]")
    expected_figures = [
        urljoin(source_url, f.select_one(".image a.media-link")["href"])
        for f in figures
    ]
    actual_figures = [i for i in images if i.url in set(expected_figures)]
    assert_image_occurrences(markdown, expected_figures)
    assert Counter(i.url for i in actual_figures) == Counter(expected_figures)
    for original, rendered in zip(figures, actual_figures, strict=True):
        assert assert_object_position(
            original, markdown, rendered.start, rendered.end, runs
        )
    for image in [*actual_figures, *actual[-4:]]:
        for damaged in (
            markdown[: image.start] + markdown[image.end :],
            markdown + "\n" + image.text,
        ):
            with pytest.raises(AssertionError):
                assert_image_occurrences(
                    damaged, expected_figures if image in actual_figures else expected
                )
    figure = body.select_one("#f3")
    caption = figure.select_one(".caption")
    caption_formulas = [urljoin(source_url, n["src"]) for n in caption.select("img")]
    assert [u.rsplit("-", 1)[-1] for u in caption_formulas] == [
        "124.gif",
        "125.gif",
        "126.gif",
        "127.gif",
    ]
    label = caption.select_one(".captionLabel").get_text(strip=True)
    assert label == "Figure 3"
    rendered_caption = next(
        line for line in markdown.splitlines() if line.startswith(f"**{label}**")
    )
    figure3_image = actual_figures[2]
    caption_start = markdown.index(rendered_caption)
    assert figure.select_one(".image") in caption.find_next_siblings()
    assert caption_start + len(rendered_caption) < figure3_image.start
    duplicated_block = markdown + "\n" + markdown[caption_start : figure3_image.end]
    with pytest.raises(AssertionError):
        assert_image_occurrences(duplicated_block, expected_figures)
    with pytest.raises(AssertionError):
        assert_image_occurrences(duplicated_block, expected)
    assert [i.url for i in iter_markdown_images(rendered_caption)] == caption_formulas
    assert _words(caption.get_text(" ", strip=True)) in _words(
        re.sub(r"!\[[^\]]*\]\([^)]+\)", "", rendered_caption)
    )
    originals = body.select("li.refbody")
    assert len(originals) == len(article.references) == 138
    cursor = markdown.index("## References")
    for index, (original, reference) in enumerate(
        zip(originals, article.references, strict=True), 1
    ):
        clone = BeautifulSoup(str(original), "lxml")
        for node in clone.select(
            ".citation-label, .js-references, a.externallink, a.js-externallink"
        ):
            node.decompose()
        assert _words(clone.get_text(" ", strip=True)) == _words(
            re.sub(r"^\d+\.\s*", "", reference.raw)
        )
        assert reference.raw.startswith(f"{index}.")
        cursor = markdown.index(reference.raw, cursor) + len(reference.raw)


@pytest.mark.parametrize("doi", CASES)
def test_nine_reviewed_table_and_backmatter_headings_keep_content_and_position(doi):
    soup, article, markdown, _, runs = _source(doi)
    table_ids, back_heading = CASES[doi]
    for table_id in table_ids:
        original = soup.select_one(
            f"#itemFullTextId #{table_id}.table-caption-container"
        )
        label = original.select_one(".table-label").get_text(" ", strip=True)
        assert label == f"Table {table_id[1:]}"
        marker = f"**{label}**"
        assert len(re.findall(r"(?m)^" + re.escape(marker), markdown)) == 1
        assert not re.search(rf"(?m)^#+ {re.escape(label)}\s*$", markdown)
        assert not any(s.heading == label for s in article.sections)
        start = re.search(r"(?m)^" + re.escape(marker), markdown).start()
        # Bound the table to its next retained prose, avoiding another table.
        end = next(
            group.end for group in rendered_tables(markdown) if group.start > start
        )
        assert end > start
        scope = markdown[start:end]
        caption = original.find("p").get_text(" ", strip=True)
        assert _words(caption) in _words(scope)
        assert_object_position(original, markdown, start, end, runs)
    if back_heading:
        popup_id = (
            "viewFootnotePopup" if back_heading == "FOOTNOTES" else "viewGlossaryPopup"
        )
        popup = soup.select_one(f"#itemFullTextId #{popup_id}")
        assert popup.select_one(".modal-title").get_text(strip=True) == back_heading
        marker = f"## {back_heading}\n"
        assert len(re.findall(r"(?m)^" + re.escape(marker), markdown)) == 1
        section = next(s for s in article.sections if s.heading == back_heading)
        assert section.level == 2
        start = markdown.index(marker)
        end_match = re.search(r"(?m)^## ", markdown[start + len(marker) :])
        end = start + len(marker) + end_match.start() if end_match else len(markdown)
        region = _words(markdown[start:end])
        cursor = 0
        items = popup.select(".glossary-item, .modal-body > div[id]")
        assert items
        for item in items:
            text = _words(item.get_text(" ", strip=True))
            cursor = region.index(text, cursor) + len(text)
        assert_object_position(popup, markdown, start, end, runs)


@pytest.mark.parametrize("doi", CASES)
def test_source_notes_links_controls_and_section_locators_survive_roundtrip(doi):
    from paper_fetch.models.codec import article_from_payload
    from tests.support.scientific_content import scientific_text_key

    soup, article, _, _, _ = _source(doi)
    opts = dict(include_refs="all", asset_profile="all", max_tokens="full_text")
    restored = article_from_payload(article.to_dict())
    full = restored.to_ai_markdown(**opts)
    assert full == article.to_ai_markdown(**opts)
    root = soup.select_one("#itemFullTextId")
    assert len(restored.references) == len(root.select("li.refbody"))
    for section in restored.sections:
        assert section.source_selector and soup.select_one(section.source_selector)
    keywords = next(s for s in restored.sections if s.heading == "Keywords")
    assert keywords.kind == "front_matter"
    source_links = root.select(".article-abstract > .keywords li a[href]")
    rendered_links = BeautifulSoup(MarkdownIt().render(keywords.text), "lxml").select(
        "a[href]"
    )
    assert [(a.get_text(strip=True), unquote(a["href"])) for a in rendered_links] == [
        (a.get_text(strip=True), urljoin(article.metadata.landing_page_url, a["href"]))
        for a in source_links
    ]
    for link in root.select(".affiliations a[href]"):
        assert link["href"] in full
    for note in root.select(".author-footnote p"):
        assert scientific_text_key(
            note.get_text(" ", strip=True)
        ) in scientific_text_key(full)
    for player in soup.select("#supplementary_data_contents iframe[src]"):
        assert player["src"] in full
    for control in (
        "Go to section...",
        "Download as PowerPoint",
        "Click to view",
        "Toggle display:",
        "Article metrics loading",
    ):
        assert control not in full

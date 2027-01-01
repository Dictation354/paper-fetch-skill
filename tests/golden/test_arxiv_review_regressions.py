"""Captured HTML object identities, occurrence counts and algorithm positions.

Source download completion is injected; these assertions cover HTML assembly,
not archive acquisition or image byte fidelity.
"""

from collections import Counter
from pathlib import PurePosixPath
from urllib.parse import urljoin, urlsplit

import pytest
from bs4 import BeautifulSoup

from paper_fetch.models.markdown import iter_markdown_images
from paper_fetch.providers._arxiv_source_assets import _arxiv_source_downloaded_asset
from tests.support.arxiv_graphic_replay import (
    graphic_acceptance,
    graphic_article,
    graphic_payload,
    graphic_source,
)

REVIEW_IDS = (
    "1406.2661v1",
    "2006.11239v2",
    "2605.06663v1",
    "2605.06665v1",
    "2605.06666v1",
    "2605.06667v1",
)


@pytest.mark.parametrize(
    "source_asset,separator",
    [
        ("original.html", " "),
        ("acquisition/primary-refresh-2026-11-29/original.html", ", "),
    ],
)
def test_author_affiliation_keeps_institution_and_country_fields(
    source_asset, separator
):
    from tests.golden_criteria import golden_criteria_asset
    from tests.support.arxiv_graphic_replay import arxiv_html_payload

    arxiv_id = "2605.06667v1"
    raw = golden_criteria_asset("10.48550/arxiv." + arxiv_id, source_asset).read_bytes()
    source = BeautifulSoup(raw, "lxml")
    article, rendered = graphic_article(
        *arxiv_html_payload(arxiv_id, f"https://arxiv.org/html/{arxiv_id}", raw)
    )
    authors = source.select(".ltx_authors .ltx_creator")
    notes = [s for s in article.sections if s.heading == "Author notes"]
    assert len(authors) == 9
    for author, note in zip(authors, notes, strict=True):
        name = author.select_one(".ltx_personname").get_text(strip=True)
        institution = author.select_one(".ltx_affiliation_institution").get_text(
            strip=True
        )
        country = author.select_one(".ltx_affiliation_country").get_text(strip=True)
        assert note.text.startswith(name + ":")
        assert note.text.endswith(institution + separator + country)
        assert rendered.count(note.text) == 1


def test_latexml_emphasis_preserves_text_and_stops_at_the_source_font_reset():
    from markdown_it import MarkdownIt

    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import build_article_from_fixture

    fixture = golden_corpus_fixture_for_doi("10.48550/arxiv.2605.06556v1")
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    model = build_article_from_fixture(fixture)
    rendered = BeautifulSoup(
        MarkdownIt().render(model.to_ai_markdown(max_tokens="full_text")), "lxml"
    )
    definitions = source.select("#S1\\.SS1\\.p2 p > span.ltx_font_italic")
    assert [n.get_text() for n in definitions] == ["divisor method", "divisor function"]
    paragraph = next(
        p for p in rendered.select("p") if p.find("em", string="divisor method")
    )
    assert [n.get_text() for n in paragraph.select("em", limit=len(definitions))] == [
        n.get_text() for n in definitions
    ]
    cases = [
        n
        for n in source.select("p > span.ltx_font_bold:has(.ltx_font_medium)")
        if n.get_text(strip=True).startswith("Case")
    ]
    assert len(cases) == 2
    for case in cases:
        intro = case.find(string=True).strip()
        result = next(
            n for n in rendered.select("strong") if n.get_text().startswith(intro)
        )
        continuation = case.select_one(".ltx_font_medium").get_text().split()[:3]
        assert str(result.next_sibling).split()[:3] == continuation


@pytest.mark.parametrize("arxiv_id", REVIEW_IDS)
def test_source_download_aliases_preserve_original_raster_occurrences(arxiv_id):
    soup = BeautifulSoup(graphic_source(arxiv_id).read_bytes(), "lxml")
    client, extracted, payload = graphic_payload(arxiv_id)
    originals = Counter(
        urljoin(payload.content.source_url, node["src"])
        for node in soup.select("article figure img[src]")
        if node["src"]
    )
    downloads = []
    paths = {}
    for asset in extracted.extracted_assets:
        if asset["url"] not in originals:
            continue
        path = paths.setdefault(asset["url"], f"body_assets/image_{len(paths)}.png")
        downloads.append(
            _arxiv_source_downloaded_asset(
                asset,
                arxiv_id=arxiv_id,
                source_archive_url=f"https://arxiv.org/e-print/{arxiv_id}",
                source_path=PurePosixPath(urlsplit(asset["url"]).path).name,
                content_type="image/png",
                saved_path=path,
                output_bytes=100,
                width=100,
                height=100,
            )
        )
    _, original_markdown = graphic_article(client, extracted, payload)
    _, markdown = graphic_article(client, extracted, payload, downloads)
    # Reused files retain the label of each source occurrence, not the first
    # asset's heading (DDPM Figure 13/14 reuse Figure 1/6 files).
    assert Counter(
        (image.alt, image.url) for image in iter_markdown_images(markdown)
    ) == Counter(
        (image.alt, paths.get(image.url, image.url))
        for image in iter_markdown_images(original_markdown)
    )
    actual = Counter(image.url for image in iter_markdown_images(markdown))
    assert paths
    for remote, count in originals.items():
        assert actual[paths.get(remote, remote)] == count, (
            arxiv_id,
            remote,
            count,
            actual,
        )
        if remote in paths:
            assert actual[remote] == 0


@pytest.mark.parametrize("arxiv_id", ["2006.11239v2", "2605.06667v1"])
def test_unlocalized_captured_body_figures_fail_strict_local_acceptance(arxiv_id):
    client, extracted, payload = graphic_payload(arxiv_id)
    article, markdown = graphic_article(client, extracted, payload)
    remote = {
        image.url
        for image in iter_markdown_images(markdown)
        if image.url.startswith("https://")
    }
    assert remote
    registered = {asset.original_url for asset in article.assets}
    assert remote <= registered
    assert not graphic_acceptance(
        article, markdown, require_local=True
    ).asset.local_body_assets_satisfied


def test_ddpm_algorithms_keep_their_source_sections_and_order():
    soup = BeautifulSoup(graphic_source("2006.11239v2").read_bytes(), "lxml")
    client, extracted, payload = graphic_payload("2006.11239v2")
    _, markdown = graphic_article(client, extracted, payload)
    positions = []
    for number, section in (
        (1, "S3.SS2"),
        (2, "S3.SS2"),
        (3, "S4.SS3.SSS0.Px1"),
        (4, "S4.SS3.SSS0.Px1"),
    ):
        node = soup.find(id=f"alg{number}")
        assert node.find_parent("section")["id"] == section
        label = node.find("figcaption").get_text(" ", strip=True)
        assert label.startswith(f"Algorithm {number}")
        position = markdown.index(f"**{label.split(str(number))[0]}{number}**")
        positions.append(position)
    assert positions == sorted(positions)
    assert (
        markdown.index("## 3.2 Reverse process")
        < positions[0]
        < positions[1]
        < markdown.index("## 3.3")
    )
    assert (
        markdown.index("Progressive lossy compression")
        < positions[2]
        < positions[3]
        < markdown.index("When applied to")
    )
    assert (
        extracted.diagnostics["extraction"]["listing_block_count"]
        == len(soup.select("div.ltx_listing"))
        == 4
    )
    from markdown_it import MarkdownIt

    rendered = BeautifulSoup(MarkdownIt().render(markdown), "lxml")
    assert not any("$" in code.get_text() for code in rendered.select("pre code"))


def test_algorithm_keeps_notes_between_its_marked_lines():
    from tests.support.arxiv_graphic_replay import arxiv_html_payload
    from tests.support.markdown_presentation import visible_markdown

    arxiv_id = "2006.11239v2"
    source = BeautifulSoup(graphic_source(arxiv_id).read_bytes(), "lxml")
    listing = source.find(id="alg1").select_one(".ltx_listing")
    first, second = listing.select(".ltx_listingline")[:2]
    note = source.new_tag("p")
    note.string = "Record the sampled noise before the next training step."
    first.insert_after(note)
    second.wrap(source.new_tag("div"))
    client, extracted, payload = arxiv_html_payload(
        arxiv_id, f"https://arxiv.org/html/{arxiv_id}", str(source).encode()
    )
    _, markdown = graphic_article(client, extracted, payload)
    algorithm = visible_markdown(
        markdown.split("**Algorithm 1**", 1)[1].split("**Algorithm 2**", 1)[0]
    )
    assert algorithm.count(note.string) == 1
    assert algorithm.index(first.get_text(" ", strip=True)) < algorithm.index(
        note.string
    )
    assert algorithm.index(note.string) < algorithm.index(
        second.select_one(".ltx_tag_listingline").get_text(strip=True)
    )


@pytest.mark.parametrize(
    "arxiv_id,node_ids",
    [
        ("2006.11239v2", ("S2.F2", "S4.F4.fig1", "S4.F4.fig2", "S4.F6", "S4.F7")),
        ("2605.06667v1", ("S0.F1", "S3.F2")),
    ],
)
def test_seven_reviewed_figures_match_source_members_by_identity(arxiv_id, node_ids):
    from paper_fetch.providers._arxiv_figures import (
        _match_source_figures_to_html_placeholders,
    )

    soup = BeautifulSoup(graphic_source(arxiv_id).read_bytes(), "lxml")
    _, extracted, payload = graphic_payload(arxiv_id)
    placeholders = []
    members = []
    expected = []
    for node_id in node_ids:
        image = soup.find(id=node_id).find("img")
        url = urljoin(payload.content.source_url, image["src"])
        path = url.split(f"/{arxiv_id}/", 1)[1]
        asset = next(a for a in extracted.extracted_assets if a["url"] == url)
        placeholders.append(asset)
        expected.append(path)
        members.append({"source_path": path, "caption": "Unrelated source order"})
    # Reordering and misleading captions must not change which object is bound.
    members.reverse()
    for member, placeholder in zip(members, placeholders, strict=True):
        member["caption"] = placeholder["caption"]
    matches = _match_source_figures_to_html_placeholders(placeholders, members)
    assert [member["source_path"] for _, member in matches] == expected
    for placeholder, path in zip(placeholders, expected, strict=True):
        without_target = [member for member in members if member["source_path"] != path]
        assert (
            _match_source_figures_to_html_placeholders([placeholder], without_target)[
                0
            ][1]
            is None
        )


def test_bibliography_link_panel_preserves_identifiers_and_adjacent_note(tmp_path):
    from dataclasses import replace

    from markdown_it import MarkdownIt

    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import (
        build_article_from_fixture,
        golden_corpus_fixture_for_doi,
    )
    from tests.support.markdown_presentation import visible_markdown

    fixture = golden_corpus_fixture_for_doi("10.48550/arxiv.2605.06556v1")
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    items = source.select("article .ltx_bibitem")
    fields = [
        (i, field.get_text(strip=True))
        for i, item in enumerate(items)
        for field in item.select(".ltx_bib_links > .isbn")
    ]
    assert len(fields) == 4
    index, isbn = fields[0]
    panel = items[index].select_one(".ltx_bib_links")
    target = panel.find("a", href=True)["href"]

    def verify(sample, appended="", icons=()):
        model = article_from_payload(build_article_from_fixture(sample).to_dict())
        markdown = model.to_ai_markdown(include_refs="all", max_tokens="full_text")
        for i, value in fields:
            assert model.references[i].raw.count(value) == markdown.count(value) == 1
        raw = model.references[index].raw
        assert raw.index(isbn) < raw.index(target)
        assert "External Links:" not in raw and "Cited by:" not in raw
        if appended:
            assert raw.index(target) < raw.index(appended)
            assert visible_markdown(markdown).count(appended) == 1
        for item, href, label in icons:
            for text in (model.references[item].raw, markdown):
                output = BeautifulSoup(MarkdownIt().render(text), "lxml")
                anchors = output.find_all("a", href=href)
                assert any(a.get_text(strip=True) == label for a in anchors)

    verify(fixture)
    icons = []
    for (i, _), name in zip(fields[:3], ("aria", "image", "unlabelled"), strict=True):
        link = items[i].select_one(".ltx_bib_links a.ltx_bib_external[href]")
        link.clear()
        href = link["href"]
        if name == "aria":
            label = "Revised edition"
            link["aria-label"] = label
            link.append(source.new_tag("svg"))
        elif name == "image":
            label = "Publication record"
            link.append(source.new_tag("img", src="record.png", alt=label))
        else:
            label = href
            link.append(source.new_tag("svg"))
        icons.append((i, href, label))
    note = source.new_tag("i")
    note.string = "Identifier verified against the revised edition."
    panel.append(" ")
    panel.append(note)
    path = tmp_path / "article.html"
    path.write_text(str(source))
    binding = dict(fixture.baseline_input, path=str(path))
    verify(
        replace(fixture, sample=dict(fixture.sample, baseline_input=binding)),
        str(note.string),
        icons,
    )


def test_theorem_labels_keep_the_original_single_separator(tmp_path):
    import json

    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import (
        build_article_from_fixture,
        freeze_reading_artifacts,
    )

    fixture = golden_corpus_fixture_for_doi("10.48550/arxiv.2605.06556v1")
    original = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    labels = [
        item.previous_sibling.get_text()
        for item in original.select(
            "h6.ltx_title_theorem > .ltx_tag_theorem + .ltx_font_bold"
        )
        if item.get_text() == " " and str(item.next_sibling).startswith("(")
    ]
    assert len(labels) == 7
    article = build_article_from_fixture(fixture)
    restored = article_from_payload(json.loads(article.to_json()))
    assert restored.sections == article.sections
    files, _ = freeze_reading_artifacts(
        restored, tmp_path / "reading", "all", root=tmp_path
    )
    body = files["body.md"]
    index = json.loads(files["sections.json"])["sections"]
    positions = []
    for label in labels:
        prefix = f"**{label}** ("
        (section,) = [s for s in article.sections if s.heading.startswith(prefix)]
        (entry,) = [s for s in index if s["section_id"] == section.section_id]
        assert entry["heading"] == section.heading
        start = entry["start_byte"]
        assert body[start:].startswith(("###### " + prefix).encode())
        positions.append(start)
    assert positions == sorted(positions)

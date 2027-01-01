"""AAAS preserved page components and independent raw-HTML expectations."""

from urllib.parse import urljoin

import pytest
from bs4 import BeautifulSoup

from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.support.markdown_presentation import visible_markdown
from tests.support.replay import build_article_from_fixture


@pytest.mark.parametrize(
    "doi",
    ["10.1126/sciadv.aax6869", "10.1126/sciadv.abf8021", "10.1126/science.abb3021"],
)
def test_file_card_keeps_its_own_description_and_nested_download_list(doi):
    from dataclasses import replace

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import Link, ListBlock, Paragraph
    from tests.support.replay import replay_with_content
    from tests.support.verification.source_audit import audit_source

    fixture = golden_corpus_fixture_for_doi(doi, historical=True)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    card = source.select_one(
        "#supplementary-materials [role=list] > .core-supplementary-material[role=listitem]"
    )
    description = card.select_one(".core-description").get_text(" ", strip=True)
    control, size = card.select(".core-link > ul > li")
    url = urljoin(fixture.source_url, control.a["href"])
    content, original = replay_with_content(fixture)
    article = article_from_payload(original.to_dict())
    section = next(
        s for s in article.sections if s.kind == "supplementary" and url in s.text
    )
    [outer] = [block for block in section.segments if isinstance(block, ListBlock)]
    [(file_name, nested)] = outer.items
    assert isinstance(file_name, Paragraph) and isinstance(nested, ListBlock)
    [(download,), (length,)] = nested.items
    [link] = download.content
    assert isinstance(link, Link) and link.destination == url
    assert article.object_registry.objects[link.target_object_id].kind == "attachment"
    assert length.source.node_path.endswith("/ul[1]/li[2]")
    markdown = article.to_ai_markdown(asset_profile="all", max_tokens="full_text")
    start = markdown.index(section.text)
    assert description in visible_markdown(section.text)
    assert (
        start
        < markdown.index(f"[{control.get_text(strip=True)}]({url})", start)
        < markdown.index(size.get_text(strip=True), start)
    )
    assert not audit_source(content, article)["checks"]["issues"]

    # A flat list keeps every word but destroys the inner list's two source positions.
    flat = replace(outer, items=((file_name, download, length),))
    section.segments = tuple(flat if s is outer else s for s in section.segments)
    assert any(
        item["code"] == "block_missing" and "/ul[1]/li[" in item["source"]
        for item in audit_source(content, article)["checks"]["issues"]
    )


def test_published_eletter_is_separate_from_the_article(tmp_path):
    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.models.codec import envelope_from_payload
    from paper_fetch.models.schema import RenderOptions
    from paper_fetch.workflow.rendering import build_fetch_envelope

    fixture = golden_corpus_fixture_for_doi("10.1126/science.abp8622")
    html = fixture.raw_path.read_text()
    forum = BeautifulSoup(html, "lxml").select_one("#elettersSection")
    title = forum.h6.get_text(strip=True)
    paragraph = forum.select_one(".eletters-comment__description p").get_text(
        strip=True
    )
    article = build_article_from_fixture(fixture)
    envelope = build_fetch_envelope(
        article,
        modes={"article", "markdown"},
        render=RenderOptions(asset_profile="body", max_tokens="full_text"),
    )
    restored = envelope_from_payload(envelope.to_dict())
    artifacts = save_reading_artifacts(tmp_path, envelope=restored)
    assert sum(a.kind == "eletters" for a in artifacts) == 1
    letters = visible_markdown((tmp_path / "eletters.md").read_text())
    paper = visible_markdown((tmp_path / "body.md").read_text())
    for value in [
        title,
        forum.time.get_text(strip=True),
        "Francis Putz",
        "Claudia Romero",
        paragraph,
    ]:
        assert letters.count(value) == 1 and value not in paper
    assert "view more" not in letters and "Submit a Response" not in letters
    assert title not in (tmp_path / "sections.json").read_text()


@pytest.mark.parametrize("doi", ["10.1126/science.abp8622", "10.1126/sciadv.abj3309"])
def test_aaas_copyright_panel_preserves_distinct_open_access_terms(doi):
    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    rights = source.find(id="tab-information").find(class_="core-copyright")
    paragraphs = rights.find_all(attrs={"role": "paragraph"})
    assert len(paragraphs) == 3
    article = build_article_from_fixture(fixture)
    sections = [s for s in article.sections if s.heading == rights.h4.get_text()]
    md = article.to_ai_markdown(max_tokens="full_text")
    if doi == "10.1126/science.abp8622":
        assert not sections
        text = visible_markdown(md)
        for paragraph in paragraphs:
            assert paragraph.get_text().strip() not in text
        assert all(a["href"] not in md for a in rights.find_all("a"))
    else:
        [section] = sections
        assert section.kind == "back_matter" and section.text in md
        text = visible_markdown(section.text)
        assert text == " ".join(p.get_text().strip() for p in paragraphs)
        assert section.text.count(f"]({paragraphs[-1].a['href']})") == 2


def test_article_correction_link_and_notice_survive_separate_source_regions():
    fixture = golden_corpus_fixture_for_doi("10.1126/science.adp0212")
    soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    link = soup.select_one(
        '[data-core-wrapper="content"] > .related .has-correction .related-article-title'
    )
    notice = soup.select_one('#backmatter #ppv-message [role="paragraph"]')
    art = build_article_from_fixture(fixture)
    md = art.to_ai_markdown(
        include_refs="all", max_tokens="full_text", asset_profile="all"
    )
    target = urljoin(fixture.source_url, link["href"])
    assert sum(target in s.text for s in art.sections if s.kind == "back_matter") == 1
    assert md.count(target) == 1
    assert "".join(notice.get_text().split()) in "".join(visible_markdown(md).split())
    assert md.index(target) < md.index("## Main Text") < md.index("## Correction")
    for section in art.sections:
        assert soup.select_one(section.source_selector) is not None
    for title, owner in [
        ("Main Text", soup.select_one("#bodymatter > .core-container")),
        ("Correction", notice.b),
        (
            "Data and materials availability",
            soup.select_one("#acknowledgments").find(
                "b", string="Data and materials availability:"
            ),
        ),
    ]:
        section = next(s for s in art.sections if s.heading == title)
        assert soup.select_one(section.source_selector) is owner
    for node in soup.select(
        ".figure-wrap button.figure-pop-btn span, .collapsible-figure-btn__wrapper button span, .alert-signup__dropzone form h4"
    ):
        text = node.get_text(" ", strip=True)
        if text:
            assert text not in visible_markdown(md)


def test_table_caption_keeps_notes_beside_the_caption_title(tmp_path):
    from dataclasses import replace

    from tests.golden_corpus import build_article_from_fixture as replay

    fixture = golden_corpus_fixture_for_doi("10.1126/sciadv.abj3309")
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    cap = source.select_one("#T4 > figcaption")
    title = cap.select_one(":scope > .caption").get_text(" ", strip=True)
    footnote = cap.select_one(":scope > .notes").get_text(" ", strip=True)
    for variant in (False, True):
        if variant:
            explanation = source.new_tag("p")
            explanation.string = "The spatial column reports the regional estimates."
            cap.select_one(".notes").insert_before(explanation)
            path = tmp_path / "original.html"
            path.write_text(str(source))
            binding = dict(fixture.baseline_input, path=str(path))
            article = replay(
                replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
            )
        else:
            article = build_article_from_fixture(fixture)
        normalized = visible_markdown(
            article.to_ai_markdown(asset_profile="all", max_tokens="full_text")
        )
        assert normalized.count(footnote) == 1
        start = normalized.index(title.split(". ")[-1])
        if variant:
            assert normalized.count(explanation.string) == 1
            start = normalized.index(explanation.string, start)
        assert start < normalized.index(footnote)


def test_joint_contribution_note_identifies_authors_from_its_own_references():
    fixture = golden_corpus_fixture_for_doi("10.1126/science.ady3136")
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    tab = source.select_one("#tab-contributors")
    body = tab.select_one(".core-authors-notes #afn1").get_text(strip=True)
    names = [
        " ".join(
            p.get_text(strip=True)
            for p in a.find_parent(class_="heading").select(
                "[property=givenName],[property=familyName]"
            )
        )
        for a in tab.select('.core-authors a[role=doc-noteref][href="#afn1"]')
    ]
    assert len(names) == 4
    article = build_article_from_fixture(fixture)
    note = next(
        s for s in article.sections if s.kind == "back_matter" and body in s.text
    )
    assert tab.select_one(".core-authors-notes h4") is source.select_one(
        note.source_selector
    )
    expected = ", ".join(names) + " " + body
    assert expected in visible_markdown(note.text)
    assert (
        visible_markdown(article.to_ai_markdown(max_tokens="full_text")).count(expected)
        == 1
    )


@pytest.mark.parametrize(
    "doi,selector",
    [
        ("10.1126/science.ady3136", ".card[role=listitem] > .card-related"),
        (
            "10.1126/science.aeg3511",
            ".card-related__wrapper > .card-related[role=listitem]",
        ),
    ],
)
def test_related_panel_preserves_adjacent_research_notes(tmp_path, doi, selector):
    from dataclasses import replace

    from tests.golden_corpus import build_article_from_fixture as replay

    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    card = source.select_one(f'[data-core-wrapper="content"] > .related {selector}')
    suggested = card.select_one(".card-title a").get_text(" ", strip=True)
    eletter = source.select_one(".related-item.has-eletter .related-item__heading")
    original = build_article_from_fixture(fixture)
    original_md = visible_markdown(original.to_ai_markdown(max_tokens="full_text"))
    assert (
        suggested not in original_md
        and eletter.get_text(" ", strip=True) not in original_md
    )

    notes = [
        "The calibration table accompanies this update.",
        "Only the second series was revised.",
    ]
    for insert, value in zip(
        (card.insert_before, card.insert_after), notes, strict=True
    ):
        paragraph = source.new_tag("p")
        paragraph.string = value
        insert(paragraph)
    path = tmp_path / "original.html"
    path.write_text(str(source))
    binding = dict(fixture.baseline_input, path=str(path))
    article = replay(
        replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
    )
    (retained,) = [s for s in article.sections if notes[0] in s.text]
    assert retained.kind == "back_matter" and notes[1] in retained.text
    md = visible_markdown(article.to_ai_markdown(max_tokens="full_text"))
    assert md.count(notes[0]) == md.count(notes[1]) == 1
    assert md.index(notes[0]) < md.index(notes[1])
    assert suggested not in md and eletter.get_text(" ", strip=True) not in md


def test_named_references_section_keeps_numbered_research_paragraphs(tmp_path):
    from dataclasses import replace

    from tests.golden_corpus import build_article_from_fixture as replay

    fixture = golden_corpus_fixture_for_doi("10.1126/sciadv.abj3309")
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    owner = source.select_one("#sec-2-2")
    paragraphs = owner.select(':scope > [role="paragraph"]')
    expected = [" ".join(p.get_text().split()) for p in paragraphs]
    assert len(expected) == 2
    canonical = build_article_from_fixture(fixture)
    assert canonical.references
    owner["data-title"] = "References"
    owner.h3.string = "References"
    for p in paragraphs:
        p.name = "p"
        p.wrap(source.new_tag("li")).wrap(source.new_tag("ol"))
    path = tmp_path / "original.html"
    path.write_text(str(source))
    article = replay(
        replace(
            fixture,
            sample=dict(
                fixture.sample,
                baseline_input=dict(fixture.baseline_input, path=str(path)),
            ),
        )
    )
    assert article.references == canonical.references
    for item in expected:
        assert any(
            item in visible_markdown(s.text)
            for s in article.sections
            if s.kind == "body"
        )
    for references in ("none", "all"):
        visible = visible_markdown(
            article.to_ai_markdown(include_refs=references, max_tokens="full_text")
        )
        assert all(visible.count(item) == 1 for item in expected)
        assert visible.index(expected[0]) < visible.index(expected[1])


@pytest.mark.parametrize("short_capture", [True, False])
def test_t3_trailing_cell_follows_the_actual_capture(tmp_path, short_capture):
    import json
    from dataclasses import replace

    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.extraction.table_grid import Missing, Occupied
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.schema import RenderOptions
    from paper_fetch.workflow.rendering import build_fetch_envelope
    from tests.golden_corpus import build_article_from_fixture as replay
    from tests.paths import REPO_ROOT

    fixture = golden_corpus_fixture_for_doi("10.1126/sciadv.abj3309")
    if short_capture:
        path = REPO_ROOT / (
            "tests/fixtures/golden_criteria/10.1126_sciadv.abj3309/acquisition/"
            "source-completion-2026-09-18/001-browser_rendered_dom.html"
        )
        binding = dict(fixture.baseline_input, path=str(path))
        fixture = replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    rows = source.select("figure#T3 table tr")
    assert len(rows) == (4 if short_capture else 19)
    cells = rows[3].find_all(["th", "td"], recursive=False)
    assert len(cells) == (2 if short_capture else 3)
    label = cells[0].get_text(strip=True)
    assert label == "Recent deforestation"

    article = article_from_payload(replay(fixture).to_dict())
    (obj,) = [
        o
        for o in article.object_registry.objects.values()
        if o.reference_targets == ("T3",)
    ]
    (part,) = obj.parts
    assert len(part.grid) == len(rows)
    assert [len(row) for group in part.groups for row in group.rows] == [
        len(row.find_all(["th", "td"], recursive=False)) for row in rows
    ]
    assert isinstance(part.grid[3][2], Missing if short_capture else Occupied)
    assert part.reasons == (("source_trailing_cell_missing",) if short_capture else ())
    envelope = build_fetch_envelope(
        article,
        modes={"article", "markdown"},
        render=RenderOptions(asset_profile="body", max_tokens="full_text"),
    )
    save_reading_artifacts(tmp_path, envelope=envelope)
    index = json.loads((tmp_path / "objects.json").read_bytes())
    entry = next(o for o in index["objects"] if o["object_id"] == obj.object_id)
    (span,) = [x for x in entry["occurrences"] if x["role"] == "table_body"]
    assert span["part_id"] == part.part_id and span["section_id"] == obj.section_id
    body = (tmp_path / "body.md").read_bytes()
    lines = body[span["start_byte"] : span["end_byte"]].decode().splitlines()
    (line,) = [row for row in lines if label in row]
    last = line.strip("|").split("|")[-1].strip()
    if short_capture:
        assert last == "" and "deforested at year *t*" not in line
    else:
        assert "deforested at year *t*" in line
        assert (
            "PRODES" in last and urljoin(fixture.source_url, cells[2].a["href"]) in last
        )

    # The short capture ends inside T3. Only T1 and T2 have a caption there.
    targets = ["T1", "T2", "T3", "T4"]
    if short_capture:
        assert not obj.label and not obj.rich_caption
        targets = ["T1", "T2"]
    end = 0
    for target in targets:
        figure = source.find("figure", id=target)
        caption = figure.figcaption
        title = caption.div if target == "T4" else caption
        heading = title.span
        assert heading.next_sibling.startswith(". ")
        label = heading.get_text() + "."
        description = title.decode_contents().removeprefix(str(heading) + ". ")
        (table,) = [
            t
            for t in article.object_registry.objects.values()
            if t.reference_targets == (target,)
        ]
        assert table.label == label
        [origin] = [o.source for o in table.origins if o.role == "label"]
        suffix = "/div[1]/span[1]" if target == "T4" else "/span[1]"
        assert origin.node_path.endswith("/figcaption[1]" + suffix)
        section = next(s for s in article.sections if s.section_id == table.section_id)
        assert source.select_one(section.source_selector).parent is figure.find_parent(
            "section"
        )
        row = next(o for o in index["objects"] if o["object_id"] == table.object_id)
        assert row["label"] == label and row["caption"] == description
        grid, number, text = [
            span
            for span in row["occurrences"]
            if span["role"] in {"table_body", "caption", "description"}
        ]
        assert end < grid["start_byte"] < grid["end_byte"] < number["start_byte"]
        assert number["end_byte"] < text["start_byte"]
        end = text["end_byte"]
        assert (
            body[number["start_byte"] : number["end_byte"]].decode() == f"**{label}**"
        )
        assert body[text["start_byte"] : end].decode() == description
        assert body.count(f"**{label}**\n\n{description}".encode()) == 1

"""AAAS preserved page components and independent raw-HTML expectations."""

from urllib.parse import urljoin

import pytest
from bs4 import BeautifulSoup

from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.support.markdown_presentation import visible_markdown
from tests.support.replay import build_article_from_fixture


def test_published_eletter_is_separate_from_the_article(tmp_path):
    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.http import HttpTransport
    from paper_fetch.models.codec import envelope_from_payload
    from paper_fetch.models.schema import FetchEnvelope
    from paper_fetch.providers.science import ScienceClient

    fixture = golden_corpus_fixture_for_doi("10.1126/science.abp8622")
    html = fixture.raw_path.read_text()
    forum = BeautifulSoup(html, "lxml").select_one("#elettersSection")
    title = forum.h6.get_text(strip=True)
    paragraph = forum.select_one(".eletters-comment__description p").get_text(
        strip=True
    )
    article = build_article_from_fixture(fixture)
    _, extraction = ScienceClient(HttpTransport(), {}).extract_markdown(
        html, fixture.source_url, metadata={"doi": fixture.doi}
    )
    envelope = FetchEnvelope(
        doi=fixture.doi,
        source=article.source,
        article=article,
        markdown=article.to_ai_markdown(),
        diagnostics={"extraction": extraction},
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

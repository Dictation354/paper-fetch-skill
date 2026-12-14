"""Affiliations and credits keep the author who owns the publisher's dialog."""

import re

import pytest
from bs4 import BeautifulSoup

from paper_fetch.models.codec import article_from_payload
from paper_fetch.models.quality import filtered_body_sections
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.support.markdown_presentation import visible_markdown
from tests.support.replay import build_article_from_fixture


def _key(text):
    return re.sub(r"\s+", "", text)


@pytest.mark.parametrize(
    "doi",
    [
        "10.1021/acsomega.3c06992",
        "10.1063/5.0188905",
        "10.1093/nsr/nwae442",
        "10.1098/rsif.2019.0334",
        "10.1039/d5sc03855c",
        "10.1080/15481603.2026.2667034",
    ],
)
def test_author_fields_follow_their_own_header_card(doi):
    fixture = golden_corpus_fixture_for_doi(doi)
    soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    delivered = _key(visible_markdown(article.to_ai_markdown(max_tokens="full_text")))
    cursor = 0
    cards = soup.select(
        ".widget-ArticleTopInfo .wi-authors .al-author-name > .al-author-info-wrap:has(> .info-card-author), "
        ".literatumAuthors .NLM_contrib-group .entryAuthor"
    )
    assert len(cards) == len(article.metadata.authors)
    for card in cards:
        (section,) = (
            s
            for s in article.sections
            if s.source_selector and soup.select_one(s.source_selector) is card
        )
        assert section.kind == "front_matter" and section not in filtered_body_sections(
            article.sections
        )
        owner = card.select_one(".info-card-name, :scope > a.author")
        visible = _key(visible_markdown(section.text))
        assert visible.startswith(_key(owner.get_text()))
        fields = card.select(
            ".info-card-role, .info-card-affilitation > .aff, .overlay"
        )
        assert fields
        pos = 0
        for field in fields:
            expected = _key(field.get_text())
            pos = visible.index(expected, pos) + len(expected)
        for link in card.select(
            ".info-card-location a[href], a.orcid-author, .corr-email a[href]"
        ):
            assert section.text.count(f"]({link['href']})") == 1
        assert "Search for other works" not in section.text
        assert "![" not in section.text
        assert delivered.count(visible) == 1
        cursor = delivered.index(visible, cursor) + len(visible)


def test_correspondence_with_a_different_footnote_id_is_retained(tmp_path):
    from dataclasses import replace

    from tests.golden_corpus import build_article_from_fixture as build_variant

    fixture = golden_corpus_fixture_for_doi("10.1063/5.0188905")
    soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    field = soup.select_one(".wi-authors .info-author-correspondence > [content-id]")
    address = field.select_one('a[href^="mailto:"]')["href"]
    (note,) = (
        n
        for n in soup.select(".wi-footnotes .article-footnote")
        if n.get_text(strip=True) == field.get_text(strip=True)
    )
    original = build_article_from_fixture(fixture)
    note["content-id"] = field["content-id"] + "-editorial-note"
    path = tmp_path / "original.html"
    path.write_text(str(soup))
    sample = dict(
        fixture.sample, baseline_input=dict(fixture.baseline_input, path=str(path))
    )
    changed = build_variant(replace(fixture, sample=sample))
    owner_id = field.find_parent(class_="al-author-info-wrap")["id"]
    for article, count in ((original, 1), (changed, 2)):
        sections = [s for s in article.sections if s.kind == "front_matter"]
        (author,) = (s for s in sections if s.source_selector == "#" + owner_id)
        assert address in author.text
        assert (
            article.to_ai_markdown(max_tokens="full_text").count(f"]({address})")
            == count
        )


@pytest.mark.parametrize(
    "doi,card_selector,link_selector,name_selector",
    [
        (
            "10.1175/jamc-d-24-0048.1",
            "#mainContent .type-index-card:has(h1) .component-content-contributors .contributor-details",
            ":scope > a.orcid[href]",
            ".contributor-details-pop-up-name",
        ),
        (
            "10.1111/gcb.16414",
            ".article-citation .author-info",
            ".sm-account a:has(.icon-orcid)",
            ":scope > .author-name",
        ),
        (
            "10.1073/pnas.1915921117",
            "#tab-contributors .core-authors [property=author]",
            ".heading a[property=identifier]",
            ".heading [property=givenName], .heading [property=familyName]",
        ),
        (
            "10.1126/science.adp0212",
            "#tab-contributors .core-authors [property=author]",
            ".heading a[property=identifier]",
            ".heading [property=givenName], .heading [property=familyName]",
        ),
        (
            "10.48550/arxiv.2605.06667v1",
            ".ltx_creator.ltx_role_author",
            ".ltx_role_orcid > a",
            ".ltx_personname",
        ),
    ],
)
def test_orcid_link_is_delivered_once_with_its_author(
    doi, card_selector, link_selector, name_selector
):
    fixture = golden_corpus_fixture_for_doi(doi)
    soup = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    expected = {}
    for card in soup.select(card_selector):
        if link := card.select_one(link_selector):
            name = " ".join(n.get_text(strip=True) for n in card.select(name_selector))
            expected[name, link["href"]] = card
    assert expected
    md = article.to_ai_markdown(max_tokens="full_text")
    order = []
    for (name, href), card in expected.items():
        target = f"]({href})"
        assert md.count(target) == 1
        (section,) = [s for s in article.sections if target in s.text]
        assert section.kind in {"front_matter", "back_matter"}
        assert name in article.metadata.authors
        assert name in (section.heading + " " + section.text)
        if note := card.select_one(".ltx_author_notes"):
            for link in note.select('a[href^="mailto:"]'):
                assert section.text.count(f"]({link['href']})") == 1
        order.append(md.index(target))
    assert order == sorted(order)

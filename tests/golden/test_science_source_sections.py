"""AAAS preserved page components and independent raw-HTML expectations."""

from urllib.parse import urljoin

from bs4 import BeautifulSoup

from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.support.markdown_presentation import visible_markdown
from tests.support.replay import build_article_from_fixture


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

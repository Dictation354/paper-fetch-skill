"""Research paragraphs outside Nature's main-content and image-table notes."""

from copy import deepcopy
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.golden_criteria import golden_criteria_asset
from tests.support.markdown_presentation import visible_markdown
from tests.support.replay import build_article_from_fixture


def _visible_key(text):
    return "".join(text.split())


def _assert_outside_main(article, rendered):
    # Inventory article paragraphs independently, starting outside the selected
    # main body. The exclusions below were inspected in these three captures.
    article = deepcopy(article)
    for node in article.select(
        "article > header, .c-article-metrics-bar__wrapper, p.c-article-info-details, .main-content, .c-article-recommendations, "
        "#Bib1-section, #rightslink-section, #article-info-section, "
        ".c-article-author-affiliation__list, .c-article-authors-search__text, "
        "[data-test=entitlement-box-main] p[data-test=access-message], #corresponding-author + p"
    ):
        node.extract()
    for p in article.select("p"):
        expected = _visible_key(p.get_text())
        if expected:
            assert expected in rendered, p.get_text(" ", strip=True)


@pytest.mark.parametrize(
    "suffix", ["s41558-022-01584-2", "s41561-022-00983-6", "nature13376"]
)
def test_complete_article_includes_external_scientific_paragraphs(suffix):
    fixture = golden_corpus_fixture_for_doi("10.1038/" + suffix)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    article = build_article_from_fixture(fixture)
    rendered = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    visible = _visible_key(visible_markdown(rendered))
    _assert_outside_main(source.article, visible)
    for card in source.article.select(
        "section.c-article-recommendations .c-article-recommendations-card__heading"
    ):
        assert _visible_key(card.get_text()) not in visible
    # Negative control introduces an unhandled research region outside every
    # extraction selector. An inventory rooted at main-content would miss it.
    extra = source.new_tag("p")
    extra.string = "Independent calibration yielded a second observation."
    source.article.append(extra)
    with pytest.raises(AssertionError, match="Independent calibration"):
        _assert_outside_main(source.article, visible)
    for p in source.select(
        ".main-content figure [data-test='bottom-caption'] p, .c-article-supplementary__description p"
    ):
        expected = _visible_key(p.get_text())
        if p.get_text(strip=True) in {"PowerPoint slide", "Source data", ""}:
            continue
        assert visible.count(expected) == 1, p.get_text(" ", strip=True)
    if suffix == "nature13376":
        refs = source.select(
            "[data-container-section=references] li.c-article-references__item"
        )
        first_ref = refs[0].select_one(".c-article-references__text")
        callout = source.select_one(f".main-content a[href$='#{first_ref['id']}']")
        assert len(article.references) == len(refs)
        assert _visible_key(first_ref.get_text()) in visible
        body_only = article.to_ai_markdown(
            include_refs="none", asset_profile="body", max_tokens="full_text"
        )
        assert _visible_key(first_ref.get_text()) not in _visible_key(
            visible_markdown(body_only)
        )
        assert callout["href"] in body_only
        assert "table1-image-response.bin)" not in body_only
        assert "table1-image-response.bin)" in rendered
        limited = article.to_ai_markdown(
            include_refs="all", asset_profile="all", max_tokens=256
        )
        assert (
            len(limited) < len(rendered) and "table1-image-response.bin)" not in limited
        )
        assert (
            article.to_ai_markdown(
                include_refs="all", asset_profile="all", max_tokens="full_text"
            )
            == rendered
        )
        for number in range(1, 5):
            page = golden_criteria_asset(
                fixture.doi,
                f"acquisition/template-gaps-2026-09-16/table{number}-response.html",
            )
            footer = BeautifulSoup(Path(page).read_bytes(), "lxml").select_one(
                ".c-article-table-footer"
            )
            assert visible.count(_visible_key(footer.get_text())) == 1

"""Research paragraphs outside Nature's main-content and image-table notes."""

from copy import deepcopy
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from tests.golden_corpus import (
    golden_corpus_fixture_for_doi,
    replay_springer_direct_html,
)
from tests.golden_criteria import golden_criteria_asset
from tests.support._paper_fetch_support import http_response
from tests.support.markdown_presentation import visible_markdown
from tests.support.replay import build_article_from_fixture


def _visible_key(text):
    return "".join(text.split())


@pytest.mark.parametrize(
    "doi", ["10.1038/s41586-026-11124-z", "10.1038/s41467-018-07899-z"]
)
def test_rights_paragraph_retains_independent_note_and_link(doi):
    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    control = source.select_one("#rightslink-content > p.c-article-rights")
    statement = control.find_previous_sibling("p")
    rights_action = control.a.get_text(" ", strip=True)
    original = build_article_from_fixture(fixture)
    original_md = original.to_ai_markdown(max_tokens="full_text")
    assert statement.get_text(" ", strip=True)[:58] not in original_md
    assert rights_action not in original_md
    note = source.new_tag("a", href="https://example.org/annotations")
    note.string = "The archived annotations have a separate agreement."
    statement.append(note)
    control.append("The authors retained the annotations from the pilot.")
    variant, _ = replay_springer_direct_html(
        fixture,
        {
            fixture.source_url: http_response(
                fixture.source_url, str(source).encode(), "text/html"
            )
        },
    )
    output = variant.to_ai_markdown(max_tokens="full_text")
    assert output.count(note["href"]) == output.count(control.contents[-1]) == 1
    assert output.index(note["href"]) < output.index(control.contents[-1])
    assert rights_action not in output
    assert any(
        s.kind == "back_matter" and note["href"] in s.text for s in variant.sections
    )


@pytest.mark.parametrize("inside_link", [False, True])
def test_open_access_notice_keeps_prose_inside_the_same_text_node(inside_link):
    fixture = golden_corpus_fixture_for_doi("10.1038/s41467-018-07899-z")
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    link = source.select_one("#rightslink-content > p > a[rel~=license]")
    before = link.previous_sibling
    addition = "The maps in this study use a separate archival source."
    if inside_link:
        link.append(" " + addition)
    else:
        before.replace_with(str(before).replace("To view", addition + " To view"))
    article, _ = replay_springer_direct_html(
        fixture,
        {
            fixture.source_url: http_response(
                fixture.source_url, str(source).encode(), "text/html"
            )
        },
    )
    assert article.to_ai_markdown(max_tokens="full_text").count(addition) == 1
    assert any(s.kind == "back_matter" and addition in s.text for s in article.sections)


def test_graphical_abstract_and_numbered_figures_keep_source_order():
    fixture = golden_corpus_fixture_for_doi("10.1038/s41522-026-01027-2")
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    images = source.select(
        "section[data-title='Abstract'] figure img, .main-content figure img"
    )
    filenames = [node["src"].rsplit("/", 1)[1] for node in images]
    assert len(filenames) == 8
    article = build_article_from_fixture(fixture)
    assert [
        asset.original_url.rsplit("/", 1)[1]
        for asset in article.assets
        if asset.kind == "figure"
    ] == filenames
    abstract = next(
        section for section in article.sections if section.kind == "abstract"
    )
    assert filenames[0] in abstract.text
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert markdown.count(filenames[0]) == 1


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


@pytest.mark.parametrize(
    "suffix",
    [
        "s41467-018-07899-z",
        "s41467-022-32108-3",
        "s41522-026-01027-2",
        "s41419-026-09210-1",
    ],
)
def test_author_notes_keep_their_owner(suffix):
    fixture = golden_corpus_fixture_for_doi("10.1038/" + suffix)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    article = build_article_from_fixture(fixture)
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    info = next(
        s for s in article.sections if s.source_selector == "#author-information"
    )
    notes = source.select(
        "#author-information-content > ol.c-article-author-information__list > li"
    )
    assert notes and info.kind == "back_matter"
    for item in notes:
        note = item.get_text(" ", strip=True)
        assert note in visible_markdown(info.text)
        assert markdown.count(note) == 1
        assert markdown.index(note) < markdown.index("### Contributions")
    assert "View author publications" not in markdown


@pytest.mark.parametrize("suffix", ["s41467-018-07899-z", "s41558-022-01584-2"])
def test_supplement_download_controls_leave_the_file_links(suffix):
    fixture = golden_corpus_fixture_for_doi("10.1038/" + suffix)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    article = build_article_from_fixture(fixture)
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    links = source.select(
        "[data-test='supplementary-info'] a[data-test='supp-info-link']:has(svg)"
    )
    assert links
    for link in links:
        url = link["href"]
        if "peer review" in link["data-track-label"]:
            assert url not in markdown
            continue
        label = link.get_text().rsplit(" (download ", 1)[0]
        assert f"[{label}]({url})" in markdown
        assert link.get_text() not in markdown


@pytest.mark.parametrize("suffix", ["d41586-022-01795-9", "d41586-023-01829-w"])
def test_nature_news_preserves_its_teaser_and_published_corrections(suffix):
    fixture = golden_corpus_fixture_for_doi("10.1038/" + suffix)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    article = build_article_from_fixture(fixture)
    markdown = article.to_ai_markdown(max_tokens="full_text")
    visible = visible_markdown(markdown)
    teaser = source.select_one(".c-article-header .c-article-teaser-text").get_text(
        " ", strip=True
    )
    doi_line = source.select_one(".c-article-body.main-content + p > em").get_text(
        strip=True
    )
    published = next(s for s in article.sections if s.text == f"*{doi_line}*")
    assert published.kind == "back_matter"
    assert source.select_one(published.source_selector).get_text(strip=True) == doi_line
    assert visible.count(doi_line) == 1
    assert visible.count(teaser) == 1
    assert visible.index(teaser) < visible.index("Credit:")
    assert "You have full access to this article" not in visible
    lead = next(s for s in article.sections if s.kind == "lead")
    assert source.select_one(lead.source_selector).get_text(" ", strip=True) == teaser
    card = source.select_one(".c-article-authors-listing__item")
    biography = card.select_one(".c-article-author-affiliation__address")
    if biography:
        note = biography.get_text(" ", strip=True)
        name = card.select_one(".c-article-authors-search__title")
        author_section = next(s for s in article.sections if s.kind == "front_matter")
        assert author_section.heading == name.get_text(strip=True)
        assert source.select_one(author_section.source_selector) is name
        assert visible.count(note) == 1
        assert visible.index(teaser) < visible.index(note) < visible.index("Credit:")
    else:
        assert all(s.kind != "front_matter" for s in article.sections)
    assert "View author publications" not in visible
    if suffix == "d41586-022-01795-9":
        corrections = source.select_one(".c-article-corrections__container")
        heading = corrections.h3.get_text(strip=True)
        section = next(s for s in article.sections if s.heading == heading)
        assert section.kind == "back_matter"
        note = " ".join(corrections.select_one("#correction-0").get_text().split())
        assert note in visible_markdown(section.text)
        assert visible.count(note) == 1
        assert (
            visible.index("Lessons learnt")
            < visible.index(heading)
            < visible.index(note)
        )


@pytest.mark.parametrize(
    "variant",
    [
        "original",
        "wrapper",
        "metrics",
        "open-access",
        "former-fallback",
        "no-corrections",
    ],
)
def test_news_source_paragraphs_survive_provider_render(variant):
    fixture = golden_corpus_fixture_for_doi("10.1038/d41586-022-01795-9")
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    main = source.select_one(".c-article-body.main-content")
    source_blocks = main.select(":scope > p, :scope > h2")
    paragraphs = main.select(":scope > p")
    assert len(paragraphs) == 15
    if variant == "wrapper":
        paragraphs[0].wrap(source.new_tag("div"))
    elif variant == "metrics":
        paragraphs[0]["class"] = ["exposure-metrics"]
    elif variant == "open-access":
        main.h2.name = "h3"
        main.h3.string = "Open Access"
    elif variant == "former-fallback":
        main.wrap(source.new_tag("div"))
        main.h2.name = "h3"
        main.h3.string = "Open Access"
        main.h2.string = "Permissions"
        paragraphs[0]["data-variable"] = "weekly-article-metrics"
        assert not main.css.match(
            ".c-article-main-column > div.c-article-body.main-content"
        )
    elif variant == "no-corrections":
        source.select_one(".c-article-corrections__container").decompose()
    url = fixture.source_url
    article, raw = replay_springer_direct_html(
        fixture,
        {url: http_response(url, str(source).encode(), "text/html; charset=utf-8")},
    )
    assert article.quality.has_fulltext
    rendered = article.to_ai_markdown(max_tokens="full_text", asset_profile="all")
    blocks = [_visible_key(visible_markdown(block)) for block in rendered.split("\n\n")]
    position = -1
    for node in source_blocks:
        key = _visible_key(node.get_text())
        assert blocks.count(key) == 1
        position = blocks.index(key, position + 1)
    body = [s for s in article.sections if s.kind == "body"]
    assert all(source.select_one(s.source_selector) for s in body)
    assert len(body) == 3
    assert "You have full access to this article" not in rendered
    assert ("Updates & Corrections" in rendered) == (variant != "no-corrections")
    if variant == "no-corrections":
        original, original_raw = replay_springer_direct_html(fixture)
        assert body == [s for s in original.sections if s.kind == "body"]
        assert (
            raw.content.diagnostics["availability_diagnostics"]["body_metrics"]
            == (
                original_raw.content.diagnostics["availability_diagnostics"][
                    "body_metrics"
                ]
            )
        )


def test_wrapped_author_notes_and_independent_paragraph_keep_original_owner():
    fixture = golden_corpus_fixture_for_doi("10.1038/s41467-018-07899-z")
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    notes = source.select_one(
        "#author-information-content > ol.c-article-author-information__list"
    )
    expected = [li.get_text(" ", strip=True) for li in notes.select("li")]
    wrapper = notes.wrap(source.new_tag("div"))
    paragraph = source.new_tag("p")
    paragraph.string = "The research teams contributed independent annotations."
    wrapper.insert_before(paragraph)
    article, _ = replay_springer_direct_html(
        fixture,
        {
            fixture.source_url: http_response(
                fixture.source_url, str(source).encode(), "text/html; charset=utf-8"
            )
        },
    )
    owner = next(
        s for s in article.sections if s.source_selector == "#author-information"
    )
    assert owner.kind == "back_matter"
    markdown = visible_markdown(article.to_ai_markdown(max_tokens="full_text"))
    cursor = 0
    for text in [paragraph.string, *expected]:
        assert text in visible_markdown(owner.text) and markdown.count(text) == 1
        cursor = markdown.index(text, cursor) + len(text)
    assert "View author publications" not in markdown


@pytest.mark.parametrize("doi", ["10.1038/nature12915", "10.1038/nature13376"])
def test_article_sidebar_retains_its_editorial_summary(doi):
    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    panel = source.select_one("aside #editorial-summary")
    article = build_article_from_fixture(fixture)
    title = panel.h3.get_text(" ", strip=True)
    summary = next(s for s in article.sections if s.heading == title)
    assert summary.kind == "back_matter"
    assert source.select_one(summary.source_selector) is panel.h3
    output = visible_markdown(article.to_ai_markdown(max_tokens="full_text"))
    for p in panel.select(".c-article-editorial-summary__content > p"):
        expected = _visible_key(p.get_text())
        assert _visible_key(visible_markdown(summary.text)).count(expected) == 1
        assert _visible_key(output).count(expected) == 1
    assert panel.button.get_text(strip=True) not in output


def test_correction_header_preserves_link_to_original_work():
    fixture = golden_corpus_fixture_for_doi("10.1038/s41586-020-1941-5")
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    link = source.select_one(".c-article-header .c-status-message p a.relation-link")
    article = build_article_from_fixture(fixture)
    relation = next(
        s
        for s in article.sections
        if link["href"] in s.text and s.kind == "front_matter"
    )
    assert source.select_one(relation.source_selector) is link.parent
    expected = " ".join(link.parent.get_text().split())
    assert visible_markdown(relation.text) == expected
    assert article.to_ai_markdown(max_tokens="full_text").count(relation.text) == 1

"""Research paragraphs outside Nature's main-content and image-table notes."""

import json
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from urllib.parse import unquote, urljoin

import pytest
from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from paper_fetch.models.codec import article_from_payload
from paper_fetch.models.segments import ObjectEmbed, Paragraph, segment_text
from tests.golden_corpus import (
    golden_corpus_fixture_for_doi,
    replay_springer_direct_html,
)
from tests.golden_criteria import golden_criteria_asset
from tests.support._paper_fetch_support import http_response
from tests.support.markdown_presentation import visible_markdown
from tests.support.replay import build_article_from_fixture
from tests.support.springer_table_pages import captured_table_pages


def _visible_key(text):
    return "".join(text.split())


@pytest.mark.parametrize(
    "doi",
    [
        "10.1038/nature12915",
        "10.1007/s13158-025-00473-x",
        "10.1038/s43247-024-01885-8",
    ],
)
def test_citation_links_keep_source_label_and_destination(doi):
    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    entries = source.select(".c-article-references__item")
    article = build_article_from_fixture(fixture)
    full = article.to_ai_markdown(include_refs="all", max_tokens="full_text")
    references = full.split("\n## References (", 1)[1]
    parser = MarkdownIt("commonmark")

    def links(node):
        return [
            (a.get_text(strip=True), urljoin(fixture.source_url, a["href"]))
            for a in node.select("a[href]")
        ]

    expected = []
    for entry, reference in zip(entries, article.references, strict=True):
        original = links(entry.select_one(".c-article-references__text"))
        assert (
            links(BeautifulSoup(parser.renderInline(reference.raw), "lxml")) == original
        )
        expected.extend(original)
        doi_link = entry.select_one(
            ".c-article-references__links a[data-track-action='article reference'][href]"
        )
        if doi_link and not any("doi.org/" in href for _, href in original):
            target = unquote(doi_link["href"])
            if "/doi/10." in target:
                target = "https://doi.org/" + target.split("/doi/", 1)[1]
            if target.startswith("https://doi.org/"):
                assert reference.raw_identifier == doi_link["href"]
                expected.append(("DOI", target.lower()))
    assert (
        expected and links(BeautifulSoup(parser.render(references), "lxml")) == expected
    )


@pytest.mark.parametrize("doi", ["10.1038/nature12915", "10.1007/s13158-025-00473-x"])
def test_bibliography_retains_citation_fields_and_notes_among_search_controls(doi):
    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    item = source.select_one(".c-article-references__item")
    item["data-counter"] = "1"
    repeated = deepcopy(item)
    repeated.select_one(".c-article-references__text")["id"] = "second-source-record"
    item.insert_after(repeated)
    journal = item.select_one(".c-article-references__text i")
    journal_text = journal.get_text(strip=True)
    journal.wrap(source.new_tag("span", attrs={"aria-hidden": "true"}))
    panel = item.select_one(".c-article-references__links")
    control = panel.select_one("a[data-track-action='google scholar reference']")
    link = source.new_tag("a", href="https://example.org/field-records")
    link.string = "Field records for the cited work"
    control.insert_before(link)
    download = source.select_one(".c-article-references__download > a")
    archive = source.new_tag("a", href="https://example.org/bibliography-notes")
    archive.string = "Bibliographic annotations"
    download.insert_after(archive)
    responses = captured_table_pages(fixture)
    responses[fixture.source_url] = http_response(
        fixture.source_url, str(source).encode(), "text/html"
    )
    article, _ = replay_springer_direct_html(fixture, responses)
    rendered = article.to_ai_markdown(include_refs="all", max_tokens="full_text")
    assert f"*{journal_text}*" in article.references[0].raw
    first, second = article.references[:2]
    assert replace(first, segments=()) == replace(second, segments=())
    assert first.segments[0].source != second.segments[0].source
    assert rendered.count(article.references[0].raw) == 2
    for note in [link, archive]:
        assert rendered.count(note["href"]) == 1
        assert (
            next(s for s in article.sections if note["href"] in s.text).kind
            == "back_matter"
        )
    assert rendered.index(link["href"]) < rendered.index(archive["href"])
    assert control["href"] not in rendered and download["href"] not in rendered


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
        assert not author_section.heading
        assert source.select_one(author_section.source_selector) is card
        assert name.get_text(strip=True) in visible_markdown(author_section.text)
        author = next(
            r
            for r in article.metadata.author_records
            if r.display_name == name.get_text(strip=True)
        )
        byline = source.select_one(author.source_selector)
        assert (
            byline.select_one("[data-test=author-name]").get_text(strip=True)
            == author.display_name
        )
        assert card.select_one(byline.select_one("a[href]")["href"])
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


def test_mixed_main_preserves_direct_paragraphs_and_figure_descriptions_in_order():
    fixture = golden_corpus_fixture_for_doi("10.1038/s41586-020-1941-5")
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    blocks = source.select(".main-content > .c-article-section__content")
    assert [len(block.select("p")) for block in blocks] == [1, 1, 3, 1]
    paragraphs = [p for block in blocks for p in block.select("p")]
    reporting = blocks[-1].find_next_sibling("section")
    expected = [_visible_key(p.get_text()) for p in paragraphs]
    article, _ = replay_springer_direct_html(fixture)
    restored = article_from_payload(json.loads(article.to_json()))
    original = article.to_ai_markdown(max_tokens="full_text")
    assert restored.to_ai_markdown(max_tokens="full_text") == original
    main, following = [s for s in restored.sections if s.kind == "body"]
    assert following.heading == reporting.h2.get_text(strip=True)
    assert not main.heading
    assert len([p for p in main.segments if isinstance(p, Paragraph)]) == 4
    figures = [
        restored.object_registry.objects[part.object_id]
        for part in main.segments
        if isinstance(part, ObjectEmbed) and part.role == "figure"
    ]
    assert [
        _visible_key(
            visible_markdown(segment_text(block, restored.object_registry.resolve))
        )
        for figure in figures
        for block in figure.rich_caption
    ] == expected[3:5]
    before, _ = original.split("\n## " + following.heading + "\n")
    for text in (main.text, before):
        rendered = _visible_key(visible_markdown(text))
        cursor = 0
        for value in expected:
            assert rendered.count(value) == 1
            cursor = rendered.index(value, cursor) + len(value)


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


def test_update_notice_points_to_the_published_change_history():
    fixture = golden_corpus_fixture_for_doi("10.1038/nature12915")
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    link = source.select_one(
        ".c-article-header .c-status-message a[href='#change-history']"
    )
    target = source.select_one(link["href"])
    expected = " ".join(link.parent.get_text().split())
    article = build_article_from_fixture(fixture)
    notice = next(s for s in article.sections if visible_markdown(s.text) == expected)
    assert notice.kind == "front_matter"
    assert source.select_one(notice.source_selector) is link.parent
    assert f"[{link.string}]({fixture.source_url}{link['href']})" in notice.text
    markdown = article.to_ai_markdown(max_tokens="full_text")
    assert markdown.count(notice.text) == 1
    assert markdown.index(notice.text) < markdown.index(
        "## " + target.get_text(strip=True)
    )


@pytest.mark.parametrize("in_sidebar", [False, True])
def test_table_page_keeps_verified_image_inside_its_table(in_sidebar):
    fixture = golden_corpus_fixture_for_doi("10.1038/nature13376")
    pages = captured_table_pages(fixture)
    url = fixture.source_url + "/tables/1"
    source = BeautifulSoup(pages[url]["body"], "lxml")
    image = source.select_one(".c-article-table-container .c-article-table-image img")
    expected_url = urljoin(url, image["src"])
    label = "Extended Data Table 1"
    assert label in source.h1.get_text(" ", strip=True)
    image.parent["id"] = "soil-metrics"
    if in_sidebar:
        source.aside.append(image.parent.extract())
    pages[url]["body"] = str(source).encode()
    article, _ = replay_springer_direct_html(fixture, pages)
    matches = [
        a
        for a in article.assets
        if a.kind == "table" and a.original_url == expected_url
    ]
    full = article.to_ai_markdown(max_tokens="full_text", asset_profile="all")
    if in_sidebar:
        assert not matches and f"![{label}]" not in full
    else:
        assert [a.heading for a in matches] == [label]
        rendered = f"![{label}]({matches[0].path or expected_url})"
        assert full.count(rendered) == 1
        assert any(
            s.kind == "supplementary" and rendered in s.text for s in article.sections
        )


@pytest.mark.parametrize("doi", ["10.1038/nature12915", "10.1007/s13158-025-00473-x"])
def test_independent_material_in_bibliographic_panel(doi):
    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    citation = source.select_one(
        "#article-info-content .c-bibliographic-information__citation"
    )
    download = citation.find_next_sibling("p").a
    share = source.select_one("#article-info-content .c-article-share-box h3")
    note = source.new_tag("p")
    note.string = "The authors deposited a separately annotated edition of the record."
    citation.insert_after(note)
    panel = source.select_one("#article-info-content")
    link = source.new_tag("a", href="https://example.org/annotated-edition")
    link.string = "Read the annotated edition"
    panel.append(link)
    dated_note = "The archive records a second round of field measurements."
    date = panel.select_one("[data-test=publication-history] time")
    date.insert_after(dated_note)
    extra = "The two cohorts used different inclusion criteria."
    keywords = panel.select(
        "ul.c-article-subject-list a[data-track-action='view keyword']"
    )
    if keywords:
        item = source.new_tag("li")
        item.string = extra
        keywords[0].find_parent("ul").append(item)
        citation.append(" This edition includes a revised vocabulary inventory.")
    article, _ = replay_springer_direct_html(
        fixture,
        {
            fixture.source_url: http_response(
                fixture.source_url, str(source).encode(), "text/html"
            )
        },
    )
    full = article.to_ai_markdown(max_tokens="full_text")
    section = next(s for s in article.sections if note.string in s.text)
    assert section.kind == "back_matter"
    assert section.heading == panel.parent.h2.get_text(strip=True)
    expected = [note.string, dated_note]
    if keywords:
        expected.insert(0, citation.contents[-1].strip())
        assert article.metadata.keywords == [a.get_text(strip=True) for a in keywords]
        expected.append(extra)
    expected.append(link["href"])
    offsets = [section.text.index(value) for value in expected]
    assert offsets == sorted(offsets)
    assert all(full.count(value) == 1 for value in expected)
    assert (
        download.get_text(strip=True) not in full
        and share.get_text(strip=True) not in full
    )


def test_caption_keeps_research_link_with_same_label_as_slide_control():
    fixture = golden_corpus_fixture_for_doi("10.1038/nature12915")
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    control = source.select_one(
        "figure .c-article-section__figure-description > p > a[data-track-action='supplementary material anchor']"
    )
    assert source.find(id=control["href"].split("#")[1]).select_one(
        "a[data-track-context='PowerPoint slides']"
    )
    link = source.new_tag("a", href="https://example.org/archived-slide")
    link.string = control.get_text(strip=True)
    paragraph = source.new_tag("p")
    paragraph.append(link)
    control.parent.insert_after(paragraph)
    viewer = control.find_parent("figure").select_one(
        ".c-article-section__figure-link a[data-track-action='view figure']"
    )
    viewer.append(" with annotated transects")
    article, _ = replay_springer_direct_html(
        fixture,
        {
            fixture.source_url: http_response(
                fixture.source_url, str(source).encode(), "text/html"
            )
        },
    )
    full = article.to_ai_markdown(max_tokens="full_text")
    assert full.count(f"[{link.string}]({link['href']})") == 1
    assert control["href"] not in full
    assert full.count(viewer.get_text(" ", strip=True)) == 1
    sections = [s for s in article.sections if link["href"] in s.text]
    assert len(sections) == 1 and sections[0].kind == "body"
    assert sections[0].text.index("Mauna Loa Observatory") < sections[0].text.index(
        link["href"]
    )


@pytest.mark.parametrize(
    "doi", ["10.1038/s41467-022-30729-2", "10.1007/s13158-025-00473-x"]
)
def test_springer_author_list_retains_identifiers_under_their_own_names(doi):
    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    expected = [
        (
            item.select_one("[data-test=author-name]").get_text(" ", strip=True),
            item,
            link,
        )
        for item in source.select(".c-article-header [data-test=authors-list] > li")
        for link in item.select("a.js-orcid[href]")
    ]
    assert expected
    article = build_article_from_fixture(fixture)
    records = article.metadata.author_records
    source_items = source.select(
        ".c-article-header [data-test=authors-list] > li:has([data-test=author-name])"
    )
    observed = []
    for item, record in zip(source_items, records, strict=True):
        name = item.select_one("[data-test=author-name]").get_text(strip=True)
        assert record.display_name == name
        assert source.select_one(record.source_selector) is item
        observed.extend((name, record.source_order, url) for url in record.identifiers)
    assert observed == [
        (name, source_items.index(item), link["href"]) for name, item, link in expected
    ]
    assert not any(
        s.kind == "front_matter" and s.heading in article.metadata.authors
        for s in article.sections
    )


@pytest.mark.parametrize(
    "suffix,source_selector,heading,passage",
    [
        (
            "s41467-021-21079-6",
            "#figure-1-desc > p",
            "Introduction",
            "Polymerization is used to define how living microbes get access to "
            "substrate uptake. A continuous distribution reports the polymerization "
            "level of the C substrate of each biochemical class",
        ),
        (
            "s41586-024-08252-9",
            "#Sec14-content > p",
            "ENS initialization and evaluation times",
            "we validate this approach on 2018 data in which we did get access to "
            "ENS 06/18 UTC initializations, showing that this lead time interpolation "
            "overestimates the performance of ENS, in particular at short lead times.",
        ),
    ],
)
def test_research_access_phrase_keeps_nature_direct_html(
    suffix, source_selector, heading, passage
):
    from paper_fetch.providers.springer import SpringerClient
    from paper_fetch.runtime import RuntimeContext
    from tests.support._paper_fetch_support import FixtureHtmlTransport

    doi = f"10.1038/{suffix}"
    url = f"https://www.nature.com/articles/{suffix}"
    body = golden_criteria_asset(
        doi, "acquisition/access-2026-12-04/original.html"
    ).read_bytes()
    source = BeautifulSoup(body, "lxml")
    paragraph = next(
        node for node in source.select(source_selector) if "get access" in node.text
    )
    assert passage in paragraph.get_text()
    transport = FixtureHtmlTransport({url: http_response(url, body, "text/html")})
    metadata = {"doi": doi, "landing_page_url": url}
    client = SpringerClient(transport, {})
    with RuntimeContext(env={}, asset_profile="none", transport=transport) as context:
        result = client.fetch_result(doi, metadata, None, context=context)

    assert result.content.route_name == "direct_html"
    assert result.content.diagnostics["availability_diagnostics"]["accepted"]
    assert result.article.doi == doi
    assert result.content.diagnostics["identity"]["observed_doi"] == doi
    assert result.article.quality.has_fulltext
    section = next(
        item
        for item in result.article.sections
        if item.heading == heading and "get access" in item.text
    )
    assert passage in visible_markdown(section.text)
    rendered = result.article.to_ai_markdown(include_refs="all", max_tokens="full_text")
    assert passage in visible_markdown(rendered)


def test_nature_subscription_capture_stops_before_pdf_fallback():
    from paper_fetch.providers.base import ProviderFailure
    from paper_fetch.providers.springer import SpringerClient
    from paper_fetch.quality.access_boundary import confirmed_paywall
    from paper_fetch.runtime import RuntimeContext
    from tests.support._paper_fetch_support import FixtureHtmlTransport

    doi = "10.1038/s41586-026-11124-z"
    url = "https://www.nature.com/articles/s41586-026-11124-z"
    body = golden_criteria_asset(
        doi, "acquisition/subscription-2026-09-15/response-001.bin"
    ).read_bytes()
    source = BeautifulSoup(body, "lxml")
    assert source.select_one(".c-article-access-provider")
    transport = FixtureHtmlTransport({url: http_response(url, body, "text/html")})
    client = SpringerClient(transport, {})
    with RuntimeContext(env={}, asset_profile="none", transport=transport) as context:
        with pytest.raises(ProviderFailure) as failure:
            client.fetch_raw_fulltext(
                doi, {"doi": doi, "landing_page_url": url}, context=context
            )
    assert confirmed_paywall(failure.value)
    assert [call["url"] for call in transport.calls] == [url]

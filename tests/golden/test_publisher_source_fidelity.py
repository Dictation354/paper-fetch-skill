"""Check retained source content against the supplying article or its paired viewer."""

import re
from dataclasses import replace
from urllib.parse import urljoin

import pytest
from bs4 import BeautifulSoup

from paper_fetch.models.codec import article_from_payload
from tests.golden_corpus import build_article_from_fixture as replay_variant
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.support.markdown_presentation import markdown_soup, visible_markdown
from tests.support.replay import build_article_from_fixture


def _source(doi):
    fixture = golden_corpus_fixture_for_doi(doi)
    return fixture, BeautifulSoup(fixture.raw_path.read_text(), "lxml")


def _variant(fixture, source, tmp_path):
    path = tmp_path / fixture.raw_path.name
    path.write_text(str(source))
    binding = dict(
        fixture.baseline_input,
        path=str(path),
        source_url=fixture.source_url,
        route_kind=fixture.route_kind,
    )
    sample = dict(fixture.sample, baseline_input=binding)
    article = replay_variant(replace(fixture, sample=sample))
    return article_from_payload(article.to_dict())


def _render(article, refs="none", assets="all"):
    from paper_fetch.models.quality import filtered_body_sections

    for section in filtered_body_sections(article.sections):
        assert not (
            section.source_selector
            and section.kind in {"front_matter", "lead", "back_matter"}
        )
    return article.to_ai_markdown(
        include_refs=refs, asset_profile=assets, max_tokens="full_text"
    )


def _words(value):
    return " ".join(value.split())


@pytest.mark.parametrize(
    "doi",
    ["10.1038/nature12915", "10.1007/s10584-011-0143-4", "10.1038/s41561-022-00912-7"],
)
def test_affiliation_pairs_and_correspondence_follow_source_order(doi):
    fixture, doc = _source(doi)
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    notes = doc.select_one("#author-information-content")
    original = notes.select(".c-article-author-affiliation__list > li > p")
    assert original
    text = visible_markdown(_render(article))
    cursor = 0
    for field in original:
        value = _words(field.get_text(" ", strip=True))
        cursor = text.index(value, cursor) + len(value)
    for mail in notes.select('a[href^="mailto:"]'):
        assert _render(article).count(f"]({mail['href']})") == 1
    assert all(
        s.kind == "back_matter"
        for s in article.sections
        if s.source_selector in {"#affiliations", "#corresponding-author"}
    )
    assert "View author publications" not in text


def test_references_heading_in_main_keeps_conclusions(tmp_path):
    fixture, doc = _source("10.1007/s10584-011-0143-4")
    listing = doc.select_one("#Sec9-content ul")
    items = [_words(n.get_text(" ", strip=True)) for n in listing.select(":scope > li")]
    assert len(items) == 4
    wrapper = doc.new_tag("section")
    listing.wrap(wrapper)
    heading = doc.new_tag("h3", id="research-considerations")
    heading.string = "References"
    wrapper.insert(0, heading)
    article = _variant(fixture, doc, tmp_path)
    assert len(article.references) == 39
    section = next(
        s for s in article.sections if s.source_selector == "#research-considerations"
    )
    assert section.kind == "body"
    for refs in ("none", "all"):
        text = _compact(visible_markdown(_render(article, refs)))
        positions = [text.index(_compact(item)) for item in items]
        assert positions == sorted(positions)
        assert all(text.count(_compact(item)) == 1 for item in items)


@pytest.mark.parametrize(
    "doi,tag",
    [
        ("10.1371/journal.pone.0126635", "list"),
        ("10.5194/acp-24-1-2024", "disp-formula"),
    ],
)
def test_jats_wrapped_paragraph_objects_match_original_delivery(doi, tag, tmp_path):
    import xml.etree.ElementTree as ET

    from paper_fetch.xml_security import parse_xml

    fixture = golden_corpus_fixture_for_doi(doi)
    root = parse_xml(
        fixture.raw_path.read_bytes(), source=doi, allow_external_doctype=True
    )
    paragraph = root.find(f".//body//p[{tag}]")
    assert paragraph is not None
    obj = paragraph.find(tag)
    if tag == "list":
        candidates = [
            (p, n)
            for p in root.findall(".//body//p")
            for n in p.findall("list")
            if len(n.findall("list-item")) == 3
            and len(n.findall(".//disp-formula")) == 5
        ]
        [(paragraph, obj)] = candidates
    index = list(paragraph).index(obj)
    paragraph.remove(obj)
    wrapper = ET.Element("named-content")
    wrapper.tail, obj.tail = obj.tail, None
    wrapper.append(obj)
    paragraph.insert(index, wrapper)
    original = article_from_payload(build_article_from_fixture(fixture).to_dict())
    variant = _variant(fixture, ET.tostring(root, encoding="unicode"), tmp_path)
    source = BeautifulSoup(ET.tostring(obj, encoding="unicode"), "xml")
    if tag == "list":
        rendered = _render(variant)
        entries = source.select("list-item > p > bold")
        assert len(entries) == 3
        begin = rendered.index("**" + entries[0].get_text(strip=True) + "**")
        end = rendered.index("**Case 2**", begin)
        group = rendered[begin:end]
        marks = [group.index("**" + n.get_text(strip=True) + "**") for n in entries]
        assert marks == sorted(marks)
        formulas = source.select("disp-formula")
        assert len(re.findall(r"(?m)^  \$\$$", group)) == 2 * len(formulas) == 10
        labels = [n.get_text(strip=True) for n in source.select("disp-formula > label")]
        assert re.findall(r"(?m)^  \*\*(.+)\*\*\n\n  \$\$$", group) == labels
    else:
        label = source.select_one("disp-formula > label").get_text(strip=True)
        assert f"\n**{label}**\n\n$$" in _render(variant)
    for assets in ("body", "all"):
        assert _render(variant, assets=assets) == _render(original, assets=assets)


@pytest.mark.parametrize(
    "doi",
    [
        "10.1021/acsomega.2c02828",
        "10.1063/5.0188905",
        "10.1093/bioinformatics/btaa161",
        "10.1098/rsif.2019.0334",
    ],
)
def test_paired_popup_owns_moved_caption_and_changed_cell(doi, tmp_path):
    fixture, doc = _source(doi)
    wrap = next(
        w
        for w in doc.select(".table-wrap")
        if w.select_one(".table-wrap-title .caption")
        and w.select_one(".table-modal table td")
    )
    title = wrap.select_one(".table-wrap-title .caption")
    caption = _words(title.get_text(" ", strip=True))
    viewer = wrap.select_one(".table-modal table")
    title.name = "caption"
    viewer.insert(0, title.extract())
    cell = viewer.select_one("td")
    cell.append(" (corrected in viewer)")
    article = _variant(fixture, doc, tmp_path)
    visible = visible_markdown(_render(article))

    def compact(value):
        return re.sub(r"\s+", "", value)

    assert compact(visible).count(compact(caption)) == 1
    assert visible.count("(corrected in viewer)") == 1


def test_historical_arxiv_author_blocks_preserve_affiliations_and_mail(tmp_path):
    for suffix in ("2605.06663v1", "2605.06665v1"):
        fixture = golden_corpus_fixture_for_doi("10.48550/arXiv." + suffix)
        source = fixture.raw_path.parents[2] / "original.html"
        doc = BeautifulSoup(source.read_text(), "lxml")
        name = doc.select_one(".ltx_authors .ltx_personname")
        assert name.select("br")
        article = _variant(fixture, doc, tmp_path)
        [section] = [
            s
            for s in article.sections
            if s.kind == "front_matter" and "University" in s.text
        ]
        text = _compact(visible_markdown(section.text))
        markdown = _compact(visible_markdown(_render(article)))
        fields = [
            _compact(value)
            for value in name.strings
            if not value.find_parent(["math", "sup", "sub"]) and _compact(value)
        ]
        cursor = 0
        for field in fields:
            cursor = text.index(field, cursor) + len(field)
        assert text in markdown
        for marker in name.select("sup"):
            assert f"<sup>{marker.get_text(strip=True)}</sup>" in section.text
        for field in name.select(".ltx_font_typewriter"):
            assert markdown.count(field.get_text(strip=True)) == 1


def test_arxiv_author_notes_pair_each_name_with_its_source_superscript():
    fixture, doc = _source("10.48550/arXiv.0905.2326v2")
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    section = next(s for s in article.sections if s.heading == "Author notes")
    visible = str(markdown_soup(section.text))
    cursor = 0
    for mark in doc.select(".ltx_authors .ltx_personname > sup"):
        name = _words(str(mark.previous_sibling))
        italic = mark.select_one(":scope > .ltx_font_italic")
        assert italic is not None and italic.get_text() == mark.get_text()
        field = name + "<sup><em>" + italic.get_text(strip=True) + "</em></sup>"
        cursor = visible.index(field, cursor) + len(field)
    assert section.text in _render(article)


@pytest.mark.parametrize(
    "doi,selector,role",
    [
        ("10.1126/science.adz3492", "header .core-lede", "lead"),
        ("10.1126/sciadv.abf8021", "#tab-contributors .core-funding", "back_matter"),
        ("10.1126/sciadv.abf8021", "#tab-contributors .core-credits", "back_matter"),
        ("10.1126/science.adp0212", "#tab-contributors .affiliations", "back_matter"),
        ("10.1073/pnas.2406303121", "#tab-contributors .affiliations", "back_matter"),
        ("10.1073/pnas.2607267123", "#tab-contributors .affiliations", "back_matter"),
        ("10.1073/pnas.2310157121", "#tab-contributors .author-notes", "back_matter"),
        (
            "10.1073/pnas.2317456120",
            "#tab-information .core-article-notes",
            "back_matter",
        ),
        ("10.1073/pnas.1915921117", "header .core-editor-notes", "back_matter"),
    ],
)
def test_header_and_contributor_panel_prose_has_source_owner(doi, selector, role):
    fixture, doc = _source(doi)
    nodes = doc.select(selector)
    assert nodes
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    sections = [s for s in article.sections if s.kind == role]
    markdown = _compact(visible_markdown(_render(article)))
    cursor = 0
    for note in nodes:
        fields = (
            note.select('[role="doc-footnote"]')
            or note.select('[role="paragraph"]')
            or [note]
        )
        author = note.find_parent(attrs={"property": "author"})
        name = (
            "".join(
                n.get_text(strip=True)
                for n in author.select(
                    ".heading [property=givenName],.heading [property=familyName]"
                )
            )
            if author
            else ""
        )
        if author and note is author.select_one(
            ".content > .affiliations, .author-notes, .core-credits"
        ):
            name += "".join(
                link.get_text(strip=True)
                for link in author.select(
                    ":scope > .heading a.orcid-id[property=identifier]"
                )
            )
        for field in fields:
            value = _compact(field.get_text(" ", strip=True))
            start = markdown.index(value, cursor)
            if name:
                assert markdown[:start].endswith(_compact(name))
            cursor = start + len(value)
            assert any(value in _compact(visible_markdown(s.text)) for s in sections)


def _compact(value):
    return "".join(value.split())


def test_wiley_correspondence_cards_and_author_contributions_keep_owners():
    fixture, doc = _source("10.1111/gcb.17141")
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    cards = [
        card
        for card in doc.select(".article-citation .author-info")
        if card.select_one(".author-type")
    ]
    assert len(cards) == 4
    for card in cards:
        name = card.select_one(".author-name").get_text(strip=True)
        [section] = [
            s
            for s in article.sections
            if s.kind == "front_matter"
            and not s.heading
            and s.text.startswith(f"**{name}**")
        ]
        for field in card.select(
            ":scope > p:has(a.corr-email), :scope > p.author-type"
        ):
            assert _compact(field.get_text(" ", strip=True)) in _compact(
                visible_markdown(section.text)
            )
        for mail in card.select('a[href^="mailto:"]'):
            assert section.text.count(f"]({mail['href']})") == 1
    assert "Search for more papers by this author" not in _render(article)
    assert any(s.heading.casefold() == "author contributions" for s in article.sections)


@pytest.mark.parametrize(
    "doi",
    [
        "10.1111/gcb.17141",
        "10.1111/cas.16117",
        "10.1111/cas.16395",
        "10.1111/gcb.16998",
    ],
)
def test_wiley_author_card_fields_without_correspondence(doi):
    fixture, doc = _source(doi)
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    cards = [
        card
        for card in doc.select(".article-citation .author-info")
        if not card.select_one(".author-type, a[href^='mailto:']")
    ]
    assert cards
    for card in cards:
        name = card.select_one(".author-name").get_text(strip=True)
        [section] = [
            s
            for s in article.sections
            if s.kind == "front_matter"
            and not s.heading
            and s.text.startswith(f"**{name}**")
        ]
        position = 0
        fields = visible_markdown(section.text)
        for field in card.select(":scope > p:not(.author-name)"):
            if not field.get_text(strip=True).startswith("Contribution:"):
                text = _words(field.get_text(" ", strip=True))
                position = fields.index(text, position) + len(text)


@pytest.mark.parametrize(
    "doi,selector",
    [
        ("10.3389/fmars.2023.1101972", "contract-sponsor"),
        ("10.3389/fpls.2020.01216", "contract-sponsor"),
        ("10.5194/acp-24-1-2024", "award-group"),
    ],
)
def test_front_funders_and_separate_back_funding(doi, selector):
    fixture = golden_corpus_fixture_for_doi(doi)
    doc = BeautifulSoup(fixture.raw_path.read_bytes(), "xml")
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    funding = [
        s
        for s in article.sections
        if s.heading == "Funding" and s.kind == "back_matter"
    ]
    nodes = doc.select("article-meta " + selector)
    assert nodes
    for source, section in zip(nodes, funding[: len(nodes)], strict=True):
        expected = _compact(" ".join(source.stripped_strings))
        assert expected == _compact(visible_markdown(section.text))
        assert expected in _compact(visible_markdown(_render(article)))
    if selector == "contract-sponsor":
        assert funding[-1].text != funding[0].text


@pytest.mark.parametrize(
    "doi",
    ["10.1021/acsomega.2c02828", "10.1021/acsomega.4c03987", "10.1021/jacs.6c10062"],
)
def test_group_citations_keep_all_popup_targets_and_visible_labels(doi):
    from paper_fetch.models.segments import Link, inline_text, walk_content

    fixture, doc = _source(doi)
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    groups = [
        a
        for a in doc.select("a.xref-bibr[ref-data-modal-source-id]")
        if len(a["ref-data-modal-source-id"].split()) > 1
    ]
    assert groups
    actual = [
        item
        for section in article.sections
        for item in walk_content(section.segments)
        if isinstance(item, Link) and len(item.target_ids) > 1
    ]
    for call, link in zip(groups, actual, strict=True):
        # The article opens a single popup. Its data-content-id values do not
        # exist as page anchors, including the intermediate numbers in ranges.
        ids = tuple(call["ref-data-modal-source-id"].split())
        labels = []
        for identity in ids:
            owner = doc.find(attrs={"data-content-id": identity})
            assert owner and doc.find(id=identity) is None
            labels.append(
                owner.select_one(".ref-content .label")
                .get_text(strip=True)
                .strip("().")
            )
        assert call["href"] == "javascript:;" and not link.destination
        assert link.target_ids == ids
        text = call.get_text(strip=True)
        assert inline_text(link.children) == text
        assert all(n in labels for n in re.findall(r"\d+", text))
    for refs in ("none", "all"):
        body = _render(article, refs).split("## References", 1)[0]
        cursor = 0
        for call in groups:
            text = call.get_text(strip=True)
            cursor = body.index(text, cursor) + len(text)


def test_plos_four_table_notes_survive_reference_and_asset_options():
    fixture = golden_corpus_fixture_for_doi("10.1371/journal.pone.0263725")
    doc = BeautifulSoup(fixture.raw_path.read_bytes(), "xml")
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    note = doc.select_one("table-wrap-foot fn#t002fn001")
    table = note.find_parent("table-wrap")
    calls = table.select(f'th xref[rid="{note["id"]}"]')
    assert len(calls) == 4
    for refs, assets in (("none", "body"), ("all", "all")):
        md = _render(article, refs, assets)
        link = f"[<sup>{calls[0].get_text(strip=True)}</sup>]({fixture.source_url}#{note['id']})"
        assert md.count(link) == len(calls)
        assert _compact(note.get_text()) in _compact(visible_markdown(md))


def test_ieee_funding_is_bound_to_the_landing_article():
    import json

    from paper_fetch.providers._ieee_metadata import _merge_ieee_metadata
    from tests.golden_criteria import golden_criteria_asset

    fixture = golden_corpus_fixture_for_doi("10.1109/TIM.2024.3509573")
    landing = golden_criteria_asset(fixture.doi, "landing.html").read_text()
    agencies, _ = json.JSONDecoder().raw_decode(
        landing.split('"fundingAgencies":', 1)[1]
    )
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    [funding] = [
        s for s in article.sections if s.source_selector == "ieee:fundingAgencies"
    ]
    assert funding.kind == "back_matter"
    for row in agencies["fundingAgency"]:
        assert row["fundingName"] in funding.text
        if row.get("grantNumber"):
            assert row["grantNumber"] in funding.text
    other = _merge_ieee_metadata(
        {"doi": "10.1109/other", "fundingAgencies": agencies},
        {"doi": fixture.doi, "articleNumber": "12345", "fundingAgencies": agencies},
        "https://ieeexplore.ieee.org/document/12345/",
    )
    assert not other.get("ieee_verified_funding")


def test_tandf_ad_slot_keeps_neighboring_paper_objects(tmp_path):
    fixture, doc = _source("10.1080/08839514.2024.2375110")
    body = doc.select_one(".hlFld-Fulltext")
    paragraph = next(
        p
        for p in body.select(".NLM_sec > p")
        if not p.find() and p.get_text(strip=True)
    )
    text = _compact(paragraph.get_text(" ", strip=True))
    zone = body.select_one(".pb-dropzone")
    zone.append(doc.select_one(".widget.scholix-links").extract())
    zone.append(paragraph.extract())
    variant = _variant(fixture, doc, tmp_path)
    visible = _compact(visible_markdown(_render(variant)))
    assert visible.count(text) == 1
    algorithm = next(
        th
        for th in body.select("table th")
        if th.get_text(strip=True).startswith("Algorithm:")
    )
    assert visible.count(_compact(algorithm.get_text(strip=True))) == 1
    assert visible.count("RelatedResearchData") == 0


def test_annual_reviews_equal_contributor_marks_remain_attached():
    fixture, doc = _source("10.1146/annurev-neuro-062111-150343")
    names = doc.select_one(".article-title-and-authors > .authors")
    expected = _compact(names.get_text())
    assert expected.count("*") == 2
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    text = _compact(visible_markdown(_render(article)))
    assert text.count(expected) == 1
    note = doc.select_one(".author-footnote p")
    assert text.count(_compact(note.get_text())) == 1
    records = article.metadata.author_records
    (contribution,) = article.metadata.contributions
    assert doc.select_one(contribution.source_selector) is note
    assert contribution.source_text == note.get_text(" ", strip=True)
    selected = []
    for item, author in zip(names.get_text().split(";"), records, strict=True):
        assert item.strip().startswith(author.display_name)
        if item.strip().endswith("*"):
            selected.append(author.author_id)
            assert author.equal_contribution is True
            assert author.contribution_ids == [contribution.record_id]
        else:
            assert author.equal_contribution is None
            assert not author.contribution_ids
    assert contribution.author_ids == selected


@pytest.mark.parametrize(
    "doi,selector,item_selector",
    [
        ("10.1007/s10584-011-0143-4", "#Sec9-content ul", ":scope > li"),
        (
            "10.1073/pnas.2322622121",
            "#bodymatter [role=list]",
            ":scope > [role=listitem]",
        ),
    ],
)
def test_wrapped_source_list_items_keep_siblings_and_continuation(
    doi, selector, item_selector, tmp_path
):
    fixture, doc = _source(doi)
    listing = doc.select_one(selector)
    items = listing.select(item_selector)
    assert len(items) >= 2
    # Compare every rendered item to the same source list before wrapping.
    # The inserted sibling distinguishes list content from list markers.
    original = _render(build_article_from_fixture(fixture))
    wrapper = (
        doc.new_tag("section", role="group")
        if listing.get("role") == "list"
        else doc.new_tag("source-group")
    )
    items[0].wrap(wrapper)
    items[1].extract()
    wrapper.append(items[1])
    variant = _render(_variant(fixture, doc, tmp_path))
    assert variant == original

    for item in items[2:]:
        wrapper.append(item.extract())
    assert _render(_variant(fixture, doc, tmp_path)) == original

    continuation = doc.new_tag("p")
    continuation.string = "Measurements continued between these two entries."
    items[1].insert_before(continuation)
    variant = _render(_variant(fixture, doc, tmp_path))
    assert f"\n\n{continuation.get_text()}\n\n" in variant
    visible = _compact(visible_markdown(variant))
    paragraphs = [
        _compact(item.select_one("p, [role=paragraph]").get_text()) for item in items
    ]
    paragraphs.insert(1, _compact(continuation.get_text()))
    assert all(visible.count(paragraph) == 1 for paragraph in paragraphs)
    positions = [visible.index(paragraph) for paragraph in paragraphs]
    assert positions == sorted(positions)


def test_inner_list_label_belongs_to_its_own_item(tmp_path):
    fixture, doc = _source("10.48550/arXiv.2605.06556v1")
    inner = doc.select_one("ol.ltx_enumerate")
    label = inner.select_one("li > .ltx_tag_item").get_text(strip=True)
    outer = doc.new_tag("ol", start="7")
    inner.wrap(outer)
    item = doc.new_tag("li")
    inner.wrap(item)
    item.insert(0, "Original apportionment procedure")

    markdown = _render(_variant(fixture, doc, tmp_path))
    assert re.search(
        rf"^7\. Original apportionment procedure\n\s*\n   {re.escape(label)} Assign each state",
        markdown,
        flags=re.M,
    )


@pytest.mark.parametrize(
    "doi",
    [
        "10.1021/acsomega.2c02828",
        "10.1093/bioinformatics/btaa161",
        "10.1063/5.0188905",
        "10.1039/c4sc02365j",
    ],
)
def test_silverchair_in_page_grid_owns_its_caption(doi, tmp_path):
    fixture, doc = _source(doi)
    wrap = doc.select_one(".table-wrap")
    title = wrap.select_one(".table-wrap-title .caption")
    title.append(" In-page grid caption.")
    expected = _compact(title.get_text(" ", strip=True))
    title.name = "caption"
    table = wrap.select_one(".table-overflow > table")
    table.insert(0, title.extract())
    cell = table.find("td").get_text(" ", strip=True)
    article = _variant(fixture, doc, tmp_path)
    for assets in ("body", "all"):
        output = _compact(visible_markdown(_render(article, assets=assets)))
        assert output.count(expected) == 1
        assert _compact(cell) in output.split(expected, 1)[1]


@pytest.mark.parametrize("doi", ["10.1021/acsomega.2c02828", "10.1098/rsif.2019.0334"])
def test_silverchair_table_title_preserves_sibling_paragraphs(doi, tmp_path):
    fixture, doc = _source(doi)
    title = doc.select_one(".table-wrap-title")
    caption = title.select_one(".caption")
    expected = _compact(caption.get_text(" ", strip=True))
    for position in ("before", "after"):
        note = doc.new_tag("p")
        note.string = f"Independent {position}-caption measurements."
        getattr(caption, "insert_" + position)(note)
    article = _variant(fixture, doc, tmp_path)
    [section] = [
        s for s in article.sections if expected in _compact(visible_markdown(s.text))
    ]
    assert "Independent before-caption" in section.text
    assert "Independent after-caption" in section.text
    for assets in ("body", "all"):
        text = _compact(visible_markdown(_render(article, assets=assets)))
        fields = [
            _compact("Independent before-caption measurements."),
            expected,
            _compact("Independent after-caption measurements."),
        ]
        assert all(text.count(value) == 1 for value in fields)
        assert [text.index(value) for value in fields] == sorted(
            text.index(value) for value in fields
        )


def test_royal_display_equation_keeps_adjacent_explanation(tmp_path):
    fixture, doc = _source("10.1098/rsif.2019.0334")
    formula = doc.select_one(".formula-wrap .disp-formula")
    label = formula.parent.select_one(".label").get_text(strip=True)
    note = doc.new_tag("p")
    note.string = "Uncertainty was recorded for this equation."
    formula.insert_after(note)
    article = _variant(fixture, doc, tmp_path)
    [section] = [s for s in article.sections if note.string in s.text]
    for text in [section.text, *(_render(article, assets=a) for a in ("body", "all"))]:
        assert text.count(note.string) == 1
        # The note was inserted after the formula and before its label.
        prefix, suffix = text.split(note.string)
        assert prefix.rstrip().endswith("$$")
        assert suffix.lstrip().splitlines()[0] == label


def test_science_mixed_entries_and_multiple_citations_follow_their_number(tmp_path):
    from copy import deepcopy

    fixture, source = _source("10.1126/science.adp0212")
    entries = source.select("#bibliography .biblioentry")
    original = build_article_from_fixture(fixture)
    assert len(entries) == len(original.references) == 61
    first, second, third = [entry.select_one(".citation") for entry in entries[:3]]

    def source_citation(citation):
        content = deepcopy(citation.select_one(".citation-content"))
        for tag, marker in [("em", "*"), ("b", "**")]:
            for inline in content.select(tag):
                inline.replace_with(marker + inline.get_text() + marker)
        return content.get_text(strip=False).strip()

    second_text, third_text = map(source_citation, (second, third))

    # Two effective citations under the first number, and a delayed first
    # paragraph under the second. Both entry templates occur on the same page.
    first.select_one(".citation-content").string = "Initial undated measurement."
    first.select_one(".external-links").decompose()
    continuation = deepcopy(third)
    last_text = continuation.select_one(".citation-content").contents[-1]
    year = re.search(r"\((\d{4})\)", last_text)
    year_span = source.new_tag("span", attrs={"class": "year"})
    year_span.string = year[1]
    last_text.replace_with(
        last_text[: year.start(1)], year_span, last_text[year.end(1) :]
    )
    first.insert_after(continuation)
    second.insert_before(deepcopy(second))
    entries[1].select_one(".citation-content").clear()
    del entries[2]["class"]
    entries[2]["role"] = "listitem"
    note = source.new_tag("p")
    note.string = "The numbered group has an independent editorial note."
    entries[0].append(note)

    article = _variant(fixture, source, tmp_path)
    assert len(article.references) == len(entries)
    primary = article.references[0]
    assert primary.raw == "1. Initial undated measurement.\n\n" + third_text
    assert (primary.doi, primary.year) == (None, None)
    assert article.references[1].raw == "2. " + second_text
    assert article.references[1].year == re.search(r"\((\d{4})\)", second_text)[1]
    assert all(
        "missing cited targets" not in warning for warning in article.quality.warnings
    )
    assert [s.kind for s in article.sections if note.string in s.text] == [
        "back_matter"
    ]
    for mode, copies in [("all", 2), ("top1", 1), ("none", 0)]:
        markdown = _render(article, refs=mode)
        assert markdown.count(note.string) == 1
        assert markdown.count(third_text) == copies
        assert markdown.count(second_text) == (mode == "all")
        assert markdown.count(primary.raw) == (mode != "none")


def test_tandf_one_column_algorithm_keeps_its_source_header():
    from markdown_it import MarkdownIt

    fixture, doc = _source("10.1080/08839514.2024.2375110")
    table = doc.select_one("table[data-paper-fetch-hydrated-table=ut0001]")
    heading = table.select_one("thead th").get_text(strip=True)
    steps = [
        cell.get_text(" ", strip=True).split()[0] for cell in table.select("tbody td")
    ]
    assert steps == ["(1)", "(2)", "(3)", "(4)"]
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    [section] = [s for s in article.sections if heading in s.text]
    for text in (section.text, _render(article)):
        page = BeautifulSoup(MarkdownIt().enable("table").render(text), "lxml")
        [header] = [h for h in page.select("th") if h.get_text(strip=True) == heading]
        cells = header.find_parent("table").select("tbody td")
        assert [c.get_text(" ", strip=True).split()[0] for c in cells] == steps


def test_headerless_irregular_html_table_keeps_each_surviving_cell(tmp_path):
    fixture, doc = _source("10.1080/08839514.2024.2375110")
    table = doc.select_one("table[data-paper-fetch-hydrated-table=t0001]")
    # An in-page table takes precedence over the hydrated viewer copy.
    del table["data-paper-fetch-hydrated-table"]
    table.thead.decompose()
    table.select("tbody tr")[-1].find_all("td")[-1].decompose()
    rows = [
        [c.get_text(" ", strip=True) for c in tr.find_all("td", recursive=False)]
        for tr in table.select("tbody tr")
    ]
    assert len(rows) > 1
    article = _variant(fixture, doc, tmp_path)
    for text in ("\n".join(s.text for s in article.sections), _render(article)):
        page = BeautifulSoup(text, "lxml")
        (grid,) = page.select('table[data-grid-status="unresolved"]')
        assert not grid.select("th")
        assert [
            [c.get_text(" ", strip=True) for c in tr.find_all("td", recursive=False)]
            for tr in grid.select("tr")
        ] == rows


@pytest.mark.parametrize(
    "doi", ["10.1371/journal.pone.0263725", "10.1016/j.agrformet.2024.109975"]
)
def test_xml_tables_keep_header_cells_without_data_rows(doi, tmp_path):
    from markdown_it import MarkdownIt

    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "xml")
    table = source.select_one("table")
    header = table.select_one("thead")
    expected = [cell.get_text(" ", strip=True) for cell in header.select("th, entry")]
    assert len(expected) > 1 and all(expected)
    table.select_one("tbody").decompose()
    article = _variant(fixture, source, tmp_path)
    [section] = [s for s in article.sections if all(t in s.text for t in expected)]
    for text in (section.text, _render(article)):
        page = BeautifulSoup(MarkdownIt().enable("table").render(text), "lxml")
        (match,) = [
            t
            for t in page.select("table")
            if [c.get_text(" ", strip=True) for c in t.select("thead th")] == expected
        ]
        assert not match.select("tbody td")


@pytest.mark.parametrize("ragged", [False, True], ids=["grid", "irregular"])
def test_plos_first_data_row_can_equal_the_column_names(tmp_path, ragged):
    from copy import deepcopy

    fixture = golden_corpus_fixture_for_doi("10.1371/journal.pone.0263725")
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "xml")
    table = source.select_one("table")
    header = table.select_one("thead tr")
    expected = [c.get_text(strip=True) for c in header.select("th")]
    copy = deepcopy(header)
    for cell in copy.select("th"):
        cell.name = "td"
    table.select_one("tbody tr").insert_before(copy)
    if ragged:
        table.select("tbody tr")[-1].select("td")[-1].decompose()
    article = _variant(fixture, source, tmp_path)
    [section] = [s for s in article.sections if all(t in s.text for t in expected)]
    for text in (section.text, _render(article)):
        rendered = markdown_soup(text).table
        assert [c.get_text(strip=True) for c in rendered.thead.select("th")] == expected
        rows = [
            [c.get_text(strip=True) for c in row.select("td")]
            for row in rendered.tbody.select("tr")
        ]
        assert rows[0] == expected and rows.count(expected) == 1
        assert len(rows[-1]) == len(expected) - int(ragged)


def test_rsc_ungrouped_row_between_header_and_body_keeps_its_cells(tmp_path):
    fixture, source = _source("10.1039/c4sc02365j")
    table = source.select(".table-overflow > table")[1]
    rows = table.select("tbody tr")
    assert len(rows) >= 2 and table.select_one("[colspan], img")
    # Move an existing row out of tbody without changing its source order.
    row = rows[0].extract()
    table.tbody.insert_before(row)
    expected = [
        c.get_text(" ", strip=True) for c in row.find_all("td", recursive=False)
    ]
    assert any(expected)
    article = _variant(fixture, source, tmp_path)
    for text in (_render(article), "\n".join(s.text for s in article.sections)):
        page = BeautifulSoup(text, "lxml")
        grids = [
            grid
            for grid in page.select("table")
            if grid.select_one(":scope > thead + tbody + tbody")
        ]
        assert len(grids) == 1
        # A bare tr is a distinct body group. Keep its cells separate from the
        # explicit tbody while emitting valid HTML table groups.
        previous, following = grids[0].select(":scope > tbody")
        assert len(previous.select(":scope > tr")) == 1
        assert len(following.select(":scope > tr")) == len(rows) - 1
        actual = previous.select(":scope > tr > td")
        assert [c.get_text(" ", strip=True) for c in actual] == expected


@pytest.mark.parametrize("doi", ["10.1063/5.0188905", "10.1098/rsos.150470"])
def test_citation_metadata_fallback_keeps_source_fields_and_numbers(doi, tmp_path):
    fixture, source = _source(doi)
    panel = source.select_one(".ref-list")
    assert panel.select(".ref")
    metas = source.select('meta[name="citation_reference"]')
    assert metas
    # Both archives supply the visible list as well as the fallback records.
    # Empty the panel and one metadata slot to exercise the numbered fallback.
    panel.clear()
    metas[1]["content"] = ""
    article = _variant(fixture, source, tmp_path)
    assert len(article.references) == len(metas) - 1
    markdown = _render(article, refs="all")
    for number, (meta, ref) in enumerate(
        zip([metas[0], *metas[2:]], article.references, strict=True)
    ):
        index = 1 if number == 0 else number + 2
        assert ref.raw.startswith(f"{index}. ")
        fields = [
            (key, _words(value))
            for key, value in re.findall(
                r"(citation_\w+)\s*=\s*(.*?)(?=;\s*citation_\w+\s*=|;?$)",
                meta["content"].strip(),
            )
        ]
        if not fields:
            assert _words(ref.raw) == f"{index}. " + _words(meta["content"])
            assert ref.raw in markdown
            continue
        titles = [value for key, value in fields if key == "citation_title"]
        if titles:
            assert _words(ref.title) == titles[0]
        raw = _words(ref.raw)
        position = 0
        for key, value in fields:
            if value and key != "citation_doi":
                position = raw.index(value, position) + len(value)
        assert ref.raw in markdown


@pytest.mark.parametrize(
    "doi,selector",
    [
        ("10.1080/15481603.2026.2667034", ".hlFld-Abstract table.listgroup"),
        ("10.1080/17538947.2022.2137254", "table.listgroup"),
    ],
)
def test_tandf_list_tables_keep_caption_and_explanation(doi, selector, tmp_path):
    fixture, source = _source(doi)
    table = source.select_one(selector)
    rows = table.select("tr")
    entries = [
        _compact(row.select_one("td + td").get_text(" ", strip=True)) for row in rows
    ]
    caption = source.new_tag("caption")
    caption.string = "Conditions for these measurements."
    table.insert(0, caption)
    # The first layout has a single-cell continuation. In the lettered layout
    # a link wraps the bold title, and the label remains outside that link.
    link = None
    if table.find_parent(class_="hlFld-Abstract"):
        continuation = source.new_tag("tr")
        cell = source.new_tag("td", colspan="2")
        continuation.append(cell)
        rows[-1].insert_after(continuation)
    else:
        title = table.select_one("td + td p b")
        link = source.new_tag("a", href="/data/vegetation-records")
        title.wrap(link)
        cell = source.new_tag("p")
        table.insert_after(cell)
    cell.string = "Measurements continued after the listed conditions."
    article = _variant(fixture, source, tmp_path)
    [section] = [s for s in article.sections if caption.string in s.text]
    for text in (section.text, _render(article)):
        visible = _compact(visible_markdown(text))
        start, end = _compact(caption.string), _compact(cell.string)
        assert visible.count(start) == visible.count(end) == 1
        between = visible.split(start, 1)[1].split(end, 1)[0]
        assert all(between.count(value) == 1 for value in entries)
        positions = [between.index(value) for value in entries]
        assert positions == sorted(positions)
        if link is not None:
            from markdown_it import MarkdownIt

            rendered = BeautifulSoup(MarkdownIt().render(text), "lxml")
            [anchor] = rendered.find_all(
                "a", href=urljoin(fixture.source_url, link["href"])
            )
            assert anchor.strong.get_text(strip=True) == link.get_text(strip=True)
            assert anchor.get_text(strip=True) == link.get_text(strip=True)
            assert anchor.find_parent("li").get_text(" ", strip=True).startswith("a) ")


def test_royal_keyword_panel_keeps_research_notes_beside_moved_terms(tmp_path):
    fixture, source = _source("10.1098/rsos.150470")
    group = source.select_one(".widget-SolrResourceMetadata .content-metadata-keywords")
    terms = group.select("a.content-metadata--item")
    note = source.new_tag("p")
    note.append("The authors also used the ")
    link = source.new_tag("a", href="/data/field-records")
    link.string = "field records"
    note.append(link)
    terms[0].insert_after(note)
    article = _variant(fixture, source, tmp_path)
    assert article.metadata.keywords == [a.get_text(strip=True) for a in terms]
    [section] = [
        s for s in article.sections if note.get_text() in visible_markdown(s.text)
    ]
    assert section.kind == "front_matter"
    assert (
        _render(article).count(f"]({urljoin(fixture.source_url, link['href'])})") == 1
    )


@pytest.mark.parametrize(
    "doi,paragraphs,control,wrapper_class",
    [
        (
            "10.1063/5.0129134",
            ".article-section-wrapper > p",
            "a.download-slide",
            "recommendations",
        ),
        (
            "10.1021/acsomega.4c03987",
            ".article-section-wrapper > p",
            "a.download-slide",
            "article-tools",
        ),
        (
            "10.1093/beheco/arag047",
            ".widget-ArticleFulltext p.chapter-para",
            "a.download-slide",
            "toolbar-wrap",
        ),
        (
            "10.1080/17538947.2022.2137254",
            ".NLM_sec > p",
            "button.show-full-size",
            "recommendations",
        ),
    ],
)
def test_publisher_control_classes_on_body_wrappers_preserve_source_prose(
    doi, paragraphs, control, wrapper_class, tmp_path
):
    fixture, source = _source(doi)
    first, second = source.select(paragraphs)[:2]
    sentences = [
        _words(next(t for t in p.strings if len(t.strip()) > 75))
        for p in (first, second)
    ]
    viewer_action = _words(source.select_one(control).get_text(" ", strip=True))
    wrapper = source.new_tag("div", attrs={"class": wrapper_class})
    first.wrap(wrapper)
    for article in (
        build_article_from_fixture(fixture),
        _variant(fixture, source, tmp_path),
    ):
        text = visible_markdown(_render(article))
        assert viewer_action not in text
        assert all(text.count(sentence) == 1 for sentence in sentences)
        assert text.index(sentences[0]) < text.index(sentences[1])


@pytest.mark.parametrize(
    "doi",
    [
        "10.1021/acsomega.2c02828",
        "10.1021/acsomega.3c06992",
        "10.1021/acsomega.4c03987",
        "10.1021/jacs.6c10062",
        "10.1039/c4sc02365j",
        "10.1039/d5gc03562g",
        "10.1039/d5mh02051d",
        "10.1039/d5sc03855c",
    ],
)
def test_graphical_abstract_asset_and_inline_image_share_the_source_section(doi):
    from paper_fetch.models.markdown import iter_markdown_images

    fixture, source = _source(doi)
    owner = source.select_one(".graphical-abstract")
    label = owner.select_one(".graphical-abstract-label").get_text(strip=True)
    image = owner.select_one(".fig-graphic img, .fig-section img")
    from tests.support.silverchair import public_cdn_link

    signed = urljoin(fixture.source_url, image.get("data-src") or image["src"])
    expected = public_cdn_link(signed)
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    (asset,) = [
        a for a in article.assets if a.kind == "figure" and a.section == "abstract"
    ]
    assert expected in {asset.url, asset.source_url, asset.source_href}
    assert "Signature=" not in _render(article)
    assert "Key-Pair-Id=" not in article.to_json()
    assert any(a.kind == "figure" and a.section == "body" for a in article.assets)
    (section,) = [
        s for s in article.sections if s.kind == "abstract" and s.heading == label
    ]
    (inline,) = list(iter_markdown_images(section.text))
    candidates = {
        expected,
        asset.path,
        asset.download_url,
        asset.url,
        asset.original_url,
    }
    assert inline.url in candidates
    assert sum(i.url in candidates for i in iter_markdown_images(_render(article))) == 1


@pytest.mark.parametrize(
    "doi,paragraphs,list_tag,classes,bibliography",
    [
        (
            "10.1063/5.0129134",
            "[id='81943805-content'] > p, [id='81943807-content'] > p",
            "ol",
            ["references"],
            ".ref-list .ref",
        ),
        (
            "10.1080/15481603.2026.2667034",
            "#s0002-s2004 > p",
            "ul",
            ["references", "numeric-ordered-list"],
            "#references-Section1 ul.references > li",
        ),
    ],
)
def test_reference_list_classes_on_main_text_keep_the_source_paragraphs(
    doi, paragraphs, list_tag, classes, bibliography, tmp_path
):
    fixture, doc = _source(doi)
    selected = [p for p in doc.select(paragraphs) if not p.find(True)]
    assert len(selected) == 2
    expected = [_words(p.get_text()) for p in selected]
    reference_count = len(doc.select(bibliography))
    assert reference_count > 1
    for paragraph in selected:
        item = paragraph.wrap(doc.new_tag("li"))
        item.wrap(doc.new_tag(list_tag, attrs={"class": classes}))
    article = _variant(fixture, doc, tmp_path)
    assert len(article.references) == reference_count
    for include_refs in ("all", "none"):
        text = visible_markdown(_render(article, include_refs))
        assert all(text.count(value) == 1 for value in expected)
        assert text.index(expected[0]) < text.index(expected[1])
    for value in expected:
        assert any(
            s.kind == "body" and value in visible_markdown(s.text)
            for s in article.sections
        )


def test_acs_inventory_is_shared_across_article_download_and_image_index(
    monkeypatch, tmp_path
):
    from unittest.mock import Mock

    from paper_fetch.http import HttpTransport
    from paper_fetch.providers import acs
    from paper_fetch.providers.browser_workflow import client as workflow
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.targeted_assets import discover_content_images
    from tests.support.silverchair import build_html_payload

    fixture, doc = _source("10.1021/jacs.6c10062")
    url = fixture.source_url
    expected = [img["src"] for img in doc.select(".fig-section img,.fig-graphic img")]
    assert len(expected) == 6
    link = doc.select_one('a[href*="ja6c10062_si_001"]')
    client = acs.AcsClient(HttpTransport(), {})
    metadata = {"doi": fixture.doi}
    html = fixture.raw_path.read_text()
    scan = Mock(wraps=client.extract_markdown)
    monkeypatch.setattr(client, "extract_markdown", scan)
    raw = build_html_payload(client, html, url, metadata)
    monkeypatch.setattr(client, "_direct_http_asset_mode", lambda seed: True)
    monkeypatch.setattr(
        workflow,
        "download_browser_backed_related_assets",
        lambda plan, *args, **kwargs: plan,
    )
    with RuntimeContext(env={}, asset_profile="all") as context:
        article = client.to_article_model(metadata, raw, context=context)
        article = article_from_payload(article.to_dict())
        from tests.support.silverchair import public_cdn_link

        assert [a.source_href for a in article.assets if a.kind == "figure"] == [
            public_cdn_link(u) for u in expected
        ]
        assert [a.section for a in article.assets if a.kind == "figure"] == [
            "abstract"
        ] + ["body"] * 5
        images = discover_content_images(
            raw.content, provider="acs", client=client, context=context
        )
        assert [a["source_href"] for a in images] == expected
        for profile in ("body", "all"):
            plan = client._download_browser_backed_related_assets(
                fixture.doi,
                metadata,
                raw,
                tmp_path,
                asset_profile=profile,
                context=context,
            )
            assert [a["source_href"] for a in plan.body_assets] == expected
            assert [a["url"] for a in plan.supplementary_assets] == (
                [urljoin(url, link["href"])] if profile == "all" else []
            )
    scan.assert_called_once()


def test_ieee_nested_list_displays_remain_at_their_paragraph_positions():
    from paper_fetch.models.segments import ListBlock, MathInline, walk_content
    from tests.support.replay import replay_with_content
    from tests.support.verification.source_audit import audit_source

    fixture, root = _source("10.1109/TDEI.2024.3373549")
    entry = next(
        li
        for li in root.select("ol > li")
        if li.select_one(":scope > ol .display-formula")
    )
    equations = entry.select("p > disp-formula.display-formula")
    assert (
        len(equations) == 7 and len(entry.select(":scope > ol .display-formula")) == 6
    )
    content, article = replay_with_content(fixture)
    article = article_from_payload(article.to_dict())
    assert not audit_source(content, article)["checks"]["issues"]
    section, outer = next(
        (sec, b)
        for sec in article.sections
        for b in sec.segments
        if isinstance(b, ListBlock)
        and any(isinstance(child, ListBlock) for child in b.items[0])
    )
    displays = [
        item
        for item in walk_content(outer.items[0])
        if isinstance(item, MathInline) and item.display
    ]
    assert len(displays) == len(equations)
    for original, actual in zip(equations, displays, strict=True):
        assert actual.latex in original.get_text()
    # Replace only a display inside the nested item, leaving the link and order alone.
    inner = next(block for block in outer.items[0] if isinstance(block, ListBlock))
    part = next(b for b in inner.items[0] if b.source.role == "formula")
    damaged = replace(part, content=(replace(part.content[0], latex="y"),))
    first = tuple(damaged if b is part else b for b in inner.items[0])
    nested = replace(inner, items=(first, *inner.items[1:]))
    parent = replace(
        outer,
        items=(
            tuple(nested if b is inner else b for b in outer.items[0]),
            *outer.items[1:],
        ),
    )
    section.segments = tuple(parent if b is outer else b for b in section.segments)
    assert any(
        issue["gate"] == "G2" and part.source.node_path in issue["source"]
        for issue in audit_source(content, article)["checks"]["issues"]
    )

"""Paired ScienceDirect/Article API sources independently anchor content checks."""

import hashlib
import json
import re
from copy import deepcopy

import pytest
from bs4 import BeautifulSoup

from paper_fetch.providers import _elsevier_html
from paper_fetch.publisher_identity import extract_doi, normalize_doi
from tests.golden_criteria import golden_criteria_asset, iter_manifest_samples
from tests.support.canonical_content import source_xml_soup
from tests.support.elsevier_structure import assert_numbering_and_list_structure
from tests.support.reviewed_publisher_content import _words

DOIS = [
    sample["doi"]
    for sample in iter_manifest_samples(fixture_family="golden")
    if "sciencedirect.html" in sample.get("assets", {})
]


@pytest.fixture(params=DOIS)
def article(request):
    doi = request.param
    path = golden_criteria_asset(doi, "sciencedirect.html")
    html = path.read_text()
    provenance = json.loads(path.with_name("provenance.json").read_text())
    assert hashlib.sha256(path.read_bytes()).hexdigest() == provenance["sha256"]
    source = BeautifulSoup(html, "lxml")
    xml = source_xml_soup(golden_criteria_asset(doi, "original.xml").read_bytes())
    md, extraction = _elsevier_html.extract_markdown(
        html, provenance["final_url"], metadata={"doi": doi}
    )
    return doi, source, xml, md, extraction, html, provenance["final_url"]


def test_authors_headings_and_paragraph_order_from_source(article, subtests):
    doi, source, xml, markdown, extraction, _, _ = article
    expected_authors = [
        " ".join(
            n.get_text(" ", strip=True) for n in person.select(".given-name, .surname")
        )
        for person in source.select(".author-group .react-xocs-alternative-link")
        if person.select_one(".surname") is not None
    ]
    assert extraction["extracted_authors"] == expected_authors
    xml_names = [
        " ".join(
            n.get_text(" ", strip=True)
            for n in person.find_all(["given-name", "surname"])
        )
        for person in xml.select("article > head > author-group > author")
    ]
    assert expected_authors == xml_names
    from paper_fetch.providers._article_markdown_elsevier_document import (
        extract_article_authors,
    )
    from paper_fetch.xml_security import parse_xml

    assert (
        extract_article_authors(
            parse_xml(golden_criteria_asset(doi, "original.xml").read_bytes())
        )
        == xml_names
    )
    headings = [
        (len(match[1]), _words(match[2]))
        for match in re.finditer(r"(?m)^(#{2,6}) (.+)$", markdown)
    ]
    cursor = 0
    for node in source.select("#body h2, #body h3, #body h4, #body h5, #body h6"):
        with subtests.test(doi=doi, heading=node.get_text(" ", strip=True)):
            target = (int(node.name[1]), _words(node.get_text(" ", strip=True)))
            index = headings.index(target, cursor)
            cursor = index + 1
    text = _words(markdown)
    cursor = 0
    # Equations have an independent structural check below. These locators
    # cover prose paragraphs directly, without using either extractor as oracle.
    for para in source.select('#body div[id^="para"], #body div[id^="p0"], #body p'):
        if (
            para.find_parent("figure") is not None
            or para.find_parent("table") is not None
        ):
            continue
        if (
            para.find(["p", "div", "table", "figure", "mjx-container", "math"])
            is not None
        ):
            continue
        key = _words(para.get_text("", strip=False))
        if len(key) < 80:
            continue
        with subtests.test(doi=doi, paragraph=para.get("id")):
            found = text.find(key, cursor)
            assert found >= 0, para.get_text(" ", strip=True)[:160]
            cursor = found + len(key)


def test_reference_labels_content_doi_and_order_from_source(article, subtests):
    doi, source, _, markdown, extraction, _, _ = article
    entries = source.select("#references ol.references > li")
    assert len(extraction["references"]) == len(entries)
    for index, (entry, actual) in enumerate(
        zip(entries, extraction["references"], strict=True), 1
    ):
        with subtests.test(doi=doi, label=actual["label"]):
            label = entry.select_one(".label")
            assert actual["label"] == (
                " ".join(label.get_text(" ", strip=True).split()) if label else None
            )
            clone = deepcopy(entry.select_one(".reference") or entry)
            for node in clone.select("a.link, svg"):
                node.decompose()
            raw = actual["raw"]
            assert raw.startswith(f"{index}. ")
            body = raw[len(f"{index}. ") :]
            if label and not re.fullmatch(r"[\[\]()\d.\s]+", label.get_text()):
                annotation = (
                    " [" + " ".join(label.get_text(" ", strip=True).split()) + "]"
                )
                assert body.endswith(annotation)
                body = body.removesuffix(annotation)
            body = re.sub(r'<a id="elsevier-[^"]+"></a>', "", body)
            if actual["doi"] and actual["doi"].lower() not in clone.get_text().lower():
                body = body.removesuffix(". " + actual["doi"])
            assert _words(clone.get_text(" ", strip=True)) == _words(body)
            doi_links = [
                a["href"].split("doi.org/", 1)[1].lower()
                for a in entry.select('a[href*="doi.org/"]')
            ]
            if doi_links and not re.search(r"\s", doi_links[0]):
                assert actual["doi"] == doi_links[0]
            assert _words(actual["raw"]) in _words(markdown)


def test_figures_tables_attachments_and_abstract_scopes_from_source(article, subtests):
    doi, source, _, markdown, extraction, html, url = article
    normalized_md = _words(markdown)
    for figure in source.select("#body figure"):
        caption = figure.select_one(".captions")
        if caption is not None:
            with subtests.test(doi=doi, figure=figure.get("id")):
                caption = deepcopy(caption)
                for label in caption.select(".label"):
                    label.decompose()
                for math_node in caption.select("[data-paper-fetch-mathml], math"):
                    math_node.replace_with(" ELSEVIERCAPTIONMATHSPLIT ")
                cursor = 0
                for fragment in caption.get_text("", strip=False).split(
                    "ELSEVIERCAPTIONMATHSPLIT"
                ):
                    key = _words(fragment)
                    if key:
                        found = normalized_md.find(key, cursor)
                        assert found >= 0, fragment
                        cursor = found + len(key)
    for table in source.select("#body table"):
        for cell in table.select("th, td"):
            if cell.find(["mjx-container", "math", "table"]) is not None:
                continue
            cell = deepcopy(cell)
            for hint in cell.select(".screen-reader-only"):
                hint.decompose()
            key = _words(cell.get_text("", strip=False))
            if key:
                with subtests.test(doi=doi, cell=cell.get("id")):
                    assert key in normalized_md
    for note in source.select(".tables .footnotes, .tables .legend"):
        with subtests.test(doi=doi, table_note=note.get_text(" ", strip=True)[:80]):
            assert _words(note.get_text("", strip=False)) in normalized_md
    body = _elsevier_html.extract_assets(html, url, asset_profile="body")
    all_assets = _elsevier_html.extract_assets(html, url, asset_profile="all")
    assert not any(a["kind"] == "supplementary" for a in body)
    for anchor in source.select(".e-component a[download][href]"):
        with subtests.test(doi=doi, attachment=anchor["href"]):
            assert any(
                a["kind"] == "supplementary" and a["url"] == anchor["href"]
                for a in all_assets
            )
    for figure in source.select("#body figure, .graphical figure"):
        high = next(
            (
                a["href"]
                for a in figure.select("a[href]")
                if "high-res" in a.get_text().lower()
            ),
            None,
        )
        if high:
            with subtests.test(doi=doi, high_resolution=high):
                assert any(a["url"] == high for a in body)
    if source.select_one(".graphical img") is not None:
        assert any(a.get("section") == "abstract" for a in body)
    if "edumed" in doi:
        assert [a["heading"] for a in extraction["abstract_sections"]] == [
            "Resumen",
            "Abstract",
        ]
        assert extraction["abstract_sections"][1]["language"] == "en"


@pytest.mark.parametrize(
    "doi,selector,kind",
    [
        ("10.1016/j.agrformet.2024.110321", "#sec0023", "data_availability"),
        ("10.1016/j.rse.2025.114648", "#s0085", "code_availability"),
    ],
)
def test_declaration_role_in_both_archived_representations(doi, selector, kind):
    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import build_article_from_fixture

    html_path = golden_criteria_asset(doi, "sciencedirect.html")
    html = html_path.read_text()
    source = BeautifulSoup(html, "lxml").select_one(selector)
    assert source is not None
    heading = source.h2.get_text(strip=True)
    url = json.loads(html_path.with_name("provenance.json").read_text())["final_url"]
    _, extraction = _elsevier_html.extract_markdown(html, url, metadata={"doi": doi})
    (web,) = (s for s in extraction["body_sections"] if s["heading"] == heading)
    (xml,) = (
        s
        for s in build_article_from_fixture(golden_corpus_fixture_for_doi(doi)).sections
        if s.heading == heading
    )
    assert web["kind"] == xml.kind == kind
    assert web["source_selector"] == "#" + source.h2["id"]
    assert xml.source_selector == selector


def test_original_mathml_structure_and_equation_labels(article, subtests):
    doi, source, xml, markdown, extraction, _, _ = article
    xml_math = xml.find_all("math")
    original_math = [
        BeautifulSoup(n["data-paper-fetch-mathml"], "xml").find("math")
        for n in source.select("[data-paper-fetch-mathml]")
    ]

    def structure(node):
        return (
            node.name,
            tuple(
                (child.name, child.get_text("", strip=True))
                for child in node.find_all()
                if child.name not in {"mrow", "mstyle", "maligngroup", "malignmark"}
            ),
        )

    # MathJax source retains semantic elements; style and namespace serialization
    # differ from XML. Both raw sources independently establish these structures.
    for node in original_math:
        with subtests.test(doi=doi, math=node.get_text()[:50]):
            assert any(
                structure(node) == structure(candidate) for candidate in xml_math
            )
    for label in source.select("#body .formula > .label"):
        with subtests.test(doi=doi, equation=label.get_text()):
            assert label.get_text(strip=True) in markdown
    if original_math:
        from tests.golden_corpus import golden_corpus_fixture_for_doi
        from tests.support.canonical_content import source_formulas
        from tests.support.scientific_content import assert_mathml_formulas

        fixture = golden_corpus_fixture_for_doi(doi)
        nodes = source_formulas(fixture, xml)
        assert_mathml_formulas(nodes, markdown, subtests)
        assert "$" in markdown
        losses = extraction["semantic_losses"]
        assert losses["formula_missing_count"] == 0
        assert losses["formula_fallback_count"] == 0


def test_saved_extraction_snapshots_match_their_existing_render_paths(article):
    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import (
        build_article_from_fixture,
        persisted_fixture_markdown,
    )

    doi, _, _, markdown, _, _, _ = article
    assert (
        golden_criteria_asset(doi, "sciencedirect.extracted.md").read_text() == markdown
    )
    fixture = golden_corpus_fixture_for_doi(doi)
    model = build_article_from_fixture(fixture)
    assert golden_criteria_asset(
        doi, "extracted.md"
    ).read_text() == persisted_fixture_markdown(fixture, model)


def test_final_acquisition_routes_preserve_statements_abstracts_keywords_and_dois(
    article, tmp_path, subtests
):
    from paper_fetch.models.codec import article_from_payload
    from tests.support.elsevier_routes import replay_route

    doi, source, xml, _, html_extraction, html, url = article
    metadata = {
        "doi": doi,
        "title": source.select_one("h1 .title-text").get_text(" ", strip=True),
        "landing_page_url": url,
    }
    results = {
        route: replay_route(
            route=route,
            metadata=metadata,
            html_text=html,
            xml_body=golden_criteria_asset(doi, "original.xml").read_bytes(),
            output_dir=tmp_path / route,
        )
        for route in ("html", "xml")
    }
    rendered = {
        route: result.article.to_ai_markdown(
            max_tokens="full_text", include_refs="all", asset_profile="all"
        )
        for route, result in results.items()
    }
    for route, result in results.items():
        assert result.article.source == f"elsevier_{route}"
        restored = article_from_payload(result.article.to_dict())
        categories = (
            source.select("h1.content-title > .article-dochead")
            if route == "html"
            else xml.select("article > head > dochead")
        )
        sections = [s for s in restored.sections if s.heading == "Article category"]
        assert [s.text for s in sections] == [
            n.get_text(strip=True) for n in categories
        ]
        for section in sections:
            assert section.kind == "front_matter" and section.source_selector
            assert (
                rendered[route].count(f"## Article category\n\n{section.text}\n") == 1
            )
        if route == "html":
            _assert_sciencedirect_author_notes(
                source, doi, url, restored.sections, rendered[route]
            )
        if route == "xml":
            from tests.support.markdown_presentation import visible_markdown

            notes = [
                s
                for s in restored.sections
                if s.kind == "front_matter"
                and s.heading in {"Correspondence", "Article notes"}
            ]
            from paper_fetch.models.quality import apply_quality_assessment

            without_notes = deepcopy(restored)
            without_notes.sections = [
                s for s in without_notes.sections if s.kind != "front_matter"
            ]
            assert (
                apply_quality_assessment(restored).quality.body_metrics
                == apply_quality_assessment(without_notes).quality.body_metrics
            )
            source_notes = xml.select(
                "head > miscellaneous, head author-group > correspondence"
            )
            for note, section in zip(source_notes, notes, strict=True):
                content = note.find("text") if note.name == "correspondence" else note
                expected = "".join(content.get_text().split())
                assert expected in "".join(visible_markdown(section.text).split())
                assert section.text in rendered[route]
                if note.name == "correspondence":
                    for author in note.parent.find_all("author", recursive=False):
                        if any(
                            note.get("id") in ref.get("refid", "").split()
                            for ref in author.find_all("cross-ref")
                        ):
                            assert (
                                author.find("surname").get_text(strip=True)
                                in section.text
                            )
        if doi == "10.1016/j.edumed.2018.09.002":
            node = (
                source.select_one("h1 .article-alt-title")
                if route == "html"
                else xml.find("alt-title")
            )
            translated = next(
                s for s in restored.sections if s.heading == "Translated title"
            )
            assert translated.kind == "front_matter"
            assert (
                translated.language
                == (node.get("lang") or node.get("xml:lang"))
                == "en"
            )
            assert translated.text == node.get_text(strip=True)
            md = restored.to_ai_markdown(
                max_tokens="full_text", include_refs="none", asset_profile="all"
            )
            assert md.count(translated.text) == 1
            assert (
                md.index(translated.text)
                < md.index("## Resumen")
                < md.index("## Abstract")
            )
            assert "*perimortem*," in restored.metadata.title
            assert rendered[route].count("## Resumen\n") == 1
            assert rendered[route].count("## Abstract\n") == 1
        for abstract in source.select("#abstracts > .abstract.author"):
            for paragraph in abstract.select(".u-margin-s-bottom, p"):
                if paragraph.find(["div", "figure", "ul"]) is not None:
                    continue
                key = _words(paragraph.get_text("", strip=False))
                if len(key) < 30:
                    continue
                with subtests.test(doi=doi, route=route, abstract=paragraph.get("id")):
                    assert _words(rendered[route]).count(key) == 1
                    assert all(
                        key not in _words(s.text)
                        for s in result.article.sections
                        if s.kind == "body"
                    )
    highlights = source.select_one("#abstracts > .abstract.author-highlights")
    if highlights is not None:
        model = results["html"].article
        heading = highlights.h2.get_text(strip=True)
        section = next(s for s in model.sections if s.heading == heading)
        assert section.kind == "front_matter"
        assert model.sections.index(section) < next(
            i for i, s in enumerate(model.sections) if s.kind == "abstract"
        )
        assert _words(section.text) != _words(model.metadata.abstract)
        cursor = 0
        highlights_md = (
            rendered["html"].split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0]
        )
        actual = _words(highlights_md)
        expected = _words(highlights.get_text("", strip=False))
        for item in highlights.select("li .list-content"):
            key = _words(item.get_text("", strip=False))
            assert actual.count(key) == expected.count(key)
            cursor = actual.index(key, cursor) + len(key)
    xml_article = results["xml"].article
    expected_keywords = [
        " ".join(n.get_text("", strip=False).split()) for n in xml.find_all("keyword")
    ]
    assert xml_article.metadata.keywords == expected_keywords
    assert results["html"].article.metadata.keywords == expected_keywords
    cursor = 0
    for statement in xml.find_all(
        ["data-availability", "conflict-of-interest", "acknowledgment"]
    ):
        for para in statement.find_all(["para", "simple-para"]):
            if para.find(["para", "simple-para"]) is not None:
                continue
            key = _words(para.get_text("", strip=False))
            with subtests.test(doi=doi, statement=statement.name):
                text = _words(rendered["xml"])
                assert text.count(key) == 1
                cursor = text.index(key, cursor) + len(key)
    body = source.select_one("#body")
    for sibling in body.parent.find_all(recursive=False):
        if (
            sibling.get("id") in {"body", "abstracts", "references"}
            or sibling.find("h2", recursive=False) is None
        ):
            continue
        for para in sibling.find_all("p"):
            key = _words(para.get_text("", strip=False))
            if key:
                assert _words(rendered["html"]).count(key) == 1
    original_refs = xml.find_all("bib-reference")
    web_refs = source.select("#references ol.references > li")
    assert len(xml_article.references) == len(original_refs) == len(web_refs)
    from markdown_it import MarkdownIt

    render_inline = MarkdownIt("commonmark", {"html": True}).renderInline
    for route, entries, selector in (
        (
            "xml",
            original_refs,
            "maintitle :is(inf, sup, italic, bold), textref :is(inf, sup, italic, bold)",
        ),
        ("html", web_refs, ":is(.title, .other-ref) :is(sub, sup, i, em, strong, b)"),
    ):
        for entry, reference in zip(
            entries, results[route].article.references, strict=True
        ):
            styled = entry.select(selector)
            if not styled:
                continue
            actual = BeautifulSoup(render_inline(reference.raw), "lxml")
            for field in styled:
                tag = {
                    "inf": "sub",
                    "italic": "em",
                    "i": "em",
                    "bold": "strong",
                    "b": "strong",
                }.get(field.name, field.name)
                assert any(
                    n.get_text() == field.get_text() for n in actual.find_all(tag)
                )
            assert reference.raw in rendered[route]
    completion = results["xml"].content.diagnostics.get("reference_doi_completion", {})
    # The replay serves empty Crossref records. Each route keeps its own DOIs.
    assert not completion.get("matches")
    assert [ref.doi for ref in results["html"].article.references] == [
        ref["doi"] for ref in html_extraction["references"]
    ]
    for index, (node, actual) in enumerate(
        zip(original_refs, xml_article.references, strict=True)
    ):
        original_doi = node.find("doi")
        source_text = node.find("source-text")
        expected = (
            normalize_doi(original_doi.get_text(strip=True))
            if original_doi
            else extract_doi((source_text or node).get_text(" ", strip=True))
        )
        with subtests.test(doi=doi, reference=index):
            assert actual.doi == (expected or None)
    if source.select_one(".graphical figure") is not None:
        graphical = next(
            asset for asset in xml_article.assets if asset.section == "abstract"
        )
        assert graphical.render_state == "inline"
        assert rendered["xml"].count(graphical.source_url) == 1
        assert "ga1" not in " ".join(
            s.text for s in xml_article.sections if s.kind == "body"
        )
    assert "Empty Cell" not in rendered["html"]
    for route in results:
        assert all(
            ref.raw.startswith(f"{i}. ")
            for i, ref in enumerate(results[route].article.references, 1)
        )
        assert_numbering_and_list_structure(source, xml, rendered[route], route=route)


def test_source_anchored_navigation_and_specific_content_regressions(article, subtests):
    doi, source, xml, markdown, extraction, _, _ = article
    targets = re.findall(r'<a id="(elsevier-[^"]+)"></a>', markdown)
    assert len(targets) == len(set(targets))
    for target in re.findall(r"\]\(#([^\s)]+)\)", markdown):
        assert targets.count(target) == 1
    assert "Equation 10" not in markdown
    title = source.select_one("h1 .title-text").get_text(" ", strip=True)
    assert _words(extraction["title"]) == _words(title)
    assert sum(line.startswith("# ") for line in markdown.splitlines()) == 1
    if doi == "10.1016/j.rse.2026.115369":
        assert len(source.select("#body table br")) == 250
        assert markdown.count("<br>") == 250
    if doi == "10.1016/j.rse.2025.114648":
        # These five source captions were swallowed by .display classification.
        figures = source.select("#f0065, #f0070, #f0075, #f0080, #f0090")
        assert len(figures) == 5
        assert sum(len(n.select("[data-paper-fetch-mathml]")) for n in figures) == 26
        for figure in figures:
            assert f'id="elsevier-{figure["id"]}"' in markdown
    for note in source.select("#footnotes > .footnote .footnote-detail"):
        with subtests.test(article_note=doi):
            assert _words(note.get_text("", strip=False)) in _words(markdown)
            assert markdown.index("## Article notes") < markdown.index("## References")


def test_reference_corpus_membership_from_all_fifteen_sources():
    total = 0
    assert len(DOIS) == 15
    for doi in DOIS:
        source = BeautifulSoup(
            golden_criteria_asset(doi, "sciencedirect.html").read_text(), "lxml"
        )
        xml = BeautifulSoup(
            golden_criteria_asset(doi, "original.xml").read_bytes(), "xml"
        )
        count = len(source.select("#references ol.references > li"))
        assert count == len(xml.find_all("bib-reference"))
        total += count
    assert total == 938


def test_research_content_sharing_sciencedirect_control_classes(tmp_path):
    from tests.support.elsevier_routes import replay_route

    doi = "10.1016/j.envres.2018.12.059"
    path = golden_criteria_asset(doi, "sciencedirect.html")
    source = BeautifulSoup(path.read_text(), "lxml")
    url = json.loads(path.with_name("provenance.json").read_text())["final_url"]
    keywords = [n.get_text(strip=True) for n in source.select(".keywords .keyword")]
    assert (
        keywords
        and source.select_one("td > .screen-reader-only").string == "Empty Cell"
    )

    # Keep the same source words and mark a research paragraph and a populated
    # table cell with classes also used by the metadata panel and reader UI.
    paragraph = source.select_one("#p0030")
    text = paragraph.span.find(string=True).strip()
    paragraph["class"].append("keywords-section")
    paragraph.span["class"] = ["keyword"]
    paragraph.wrap(source.new_tag("div", attrs={"class": "related-content"}))
    source.select_one("#body").parent.wrap(
        source.new_tag("div", attrs={"class": "RecommendedArticles"})
    )
    related_title = source.select_one(
        ".related-content-area .related-article-card a [title]"
    ).get_text(strip=True)
    cell = next(
        c
        for c in source.select("#body td")
        if c.string and c.string.strip() and c.find() is None
    )
    row_values = [c.get_text(strip=True) for c in cell.parent.select(":scope > td")]
    wrapper = source.new_tag("span", attrs={"class": "screen-reader-only"})
    cell.string.wrap(wrapper)
    caption = source.select_one("#body figure .captions p")
    caption_text = str(caption.contents[-1])
    caption_link = source.new_tag(
        "a", href=url + "?figure-data=1", attrs={"class": "download-link"}
    )
    caption.contents[-1].wrap(caption_link)
    article = replay_route(
        route="html",
        metadata={
            "doi": doi,
            "title": source.h1.get_text(strip=True),
            "landing_page_url": url,
        },
        html_text=str(source),
        xml_body=golden_criteria_asset(doi, "original.xml").read_bytes(),
        output_dir=tmp_path,
    ).article
    md = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert article.metadata.keywords == keywords
    assert md.count(text) == 1
    assert related_title not in md
    table_row = next(
        line
        for line in md.splitlines()
        if line.startswith("|") and "Daily all-cause mortality" in line
    )
    assert [
        value.strip() for value in table_row.strip("|").split("|")[1:]
    ] == row_values
    assert _words(caption_text) in _words(md)
    assert md.count(caption_link["href"]) == 1
    assert "Download high-res image" not in md and "Empty Cell" not in md


def test_archived_sciencedirect_articles_take_their_doi_from_the_bound_page():
    import json

    from bs4 import BeautifulSoup

    from tests.golden_criteria import golden_criteria_manifest
    from tests.paths import REPO_ROOT

    checked = 0
    for sample in golden_criteria_manifest()["samples"].values():
        path = sample["assets"].get("sciencedirect.article.json")
        if path:
            article = REPO_ROOT / path
            capture = json.loads(article.with_name("provenance.json").read_text())
            soup = BeautifulSoup(article.with_name("original.html").read_text(), "lxml")
            observed = soup.select_one('meta[name="citation_doi"]')["content"].lower()
            assert observed == sample["doi"].lower() == capture["doi"].lower()
            assert json.loads(article.read_text())["doi"] == observed
            identity = json.loads(article.with_name("acceptance.json").read_text())[
                "identity"
            ]
            assert identity["doi"] == identity["expected_doi"] == observed
            checked += 1
    assert checked == 13


def _assert_sciencedirect_author_notes(source, doi, url, sections, markdown):
    from tests.support.markdown_presentation import visible_markdown

    script = source.find(
        "script", string=re.compile(r"^\s*window\.__PRELOADED_STATE__ =")
    )
    state, _ = json.JSONDecoder().raw_decode(script.string.partition(" = ")[2])
    assert state["article"]["doi"].casefold() == doi.casefold()
    assert state["article"]["pii"] in url

    def text(node):
        return node.get("_", "") + "".join(text(c) for c in node.get("$$", []))

    def field(node, tag):
        return next((text(c) for c in node.get("$$", []) if c["#name"] == tag), "")

    expected = []
    for gi, group in enumerate(state["authors"]["content"]):
        for index, note in enumerate(group["$$"]):
            path = f"window.__PRELOADED_STATE__.authors.content[{gi}].$$[{index}]"
            if note["#name"] == "author" and (
                identifier := note.get("$", {}).get("orcid")
            ):
                person = " ".join(
                    filter(
                        None,
                        (field(note, k) for k in ("given-name", "surname", "suffix")),
                    )
                )
                expected.append((path, f"{person}: ORCID {identifier}"))
                assert markdown.count(f"](https://orcid.org/{identifier})") == 1
                continue
            if note["#name"] not in {"correspondence", "affiliation"}:
                continue
            target = note["$"]["id"]
            people = []
            for author in group["$$"]:
                if author["#name"] == "author" and any(
                    child["#name"] == "cross-ref"
                    and target in child["$"]["refid"].split()
                    for child in author["$$"]
                ):
                    people.append(
                        " ".join(
                            filter(
                                None,
                                (
                                    field(author, k)
                                    for k in ("given-name", "surname", "suffix")
                                ),
                            )
                        )
                    )
            address = field(note, "textfn") or field(note, "text")
            assert address
            value = " ".join(
                filter(None, (", ".join(people), field(note, "label"), address))
            )
            expected.append((path, " ".join(value.split())))
    panel = [
        s
        for s in sections
        if str(s.source_selector).startswith("window.__PRELOADED_STATE__")
    ]
    assert expected and all(s.kind == "front_matter" for s in panel)
    assert [(s.source_selector, visible_markdown(s.text)) for s in panel] == expected
    cursor = 0
    for section in panel:
        cursor = markdown.index(section.text, cursor) + len(section.text)


@pytest.mark.parametrize("change", ["unrelated-field", "groups-type", "doi", "pii"])
def test_author_panel_edits_do_not_disrupt_sciencedirect_body(change):
    doi = "10.1016/j.ecolind.2024.112140"
    path = golden_criteria_asset(doi, "sciencedirect.html")
    url = json.loads(path.with_name("provenance.json").read_text())["final_url"]
    soup = BeautifulSoup(path.read_text(), "lxml")
    tag = soup.find("script", string=re.compile(r"^\s*window\.__PRELOADED_STATE__ ="))
    assignment, _, payload = tag.string.partition(" = ")
    state, _ = json.JSONDecoder().raw_decode(payload)
    groups = state["authors"]["content"]
    address = next(
        f["_"]
        for note in groups[0]["$$"]
        if note["#name"] == "affiliation"
        for f in note["$$"]
        if f["#name"] == "textfn"
    )
    if change == "unrelated-field":
        groups[0]["$$"][0]["$$"].insert(0, {"_": {"unrecognized": 1}})
    elif change == "groups-type":
        state["authors"]["content"] = {"unrecognized": 1}
    else:
        state["article"][change] = "unrelated-article"
    tag.string = assignment + " = " + json.dumps(state) + ";"
    markdown, result = _elsevier_html.extract_markdown(
        str(soup), url, metadata={"doi": doi}
    )
    assert (address in markdown) == (change == "unrelated-field")
    assert (
        any(
            str(s["source_selector"]).startswith("window.__PRELOADED_STATE__")
            for s in result["body_sections"]
        )
    ) == (change == "unrelated-field")
    paragraph = soup.select_one("#body #p0025")
    original_text = [str(t) for t in paragraph.stripped_strings if len(t.split()) >= 8]
    actual = _words(markdown)
    assert original_text and all(_words(text) in actual for text in original_text)


@pytest.mark.parametrize("route", ["xml", "html"])
def test_mixed_display_preserves_source_equation_and_each_surrounding_note(
    route, tmp_path
):
    from xml.etree import ElementTree as ET

    from paper_fetch.models.codec import article_from_payload
    from tests.support.elsevier_routes import replay_route

    doi = "10.1016/j.agrformet.2024.109975"
    path = golden_criteria_asset(doi, "sciencedirect.html")
    source = BeautifulSoup(path.read_text(), "lxml")
    url = json.loads(path.with_name("provenance.json").read_text())["final_url"]
    xml = ET.fromstring(golden_criteria_asset(doi, "original.xml").read_bytes())
    before, after = (
        "Source annotation before the equation.",
        "Source annotation after the equation.",
    )
    if route == "html":
        formula = source.select_one("#para0019 .display > .formula")
        label = formula.select_one(":scope > .label").get_text(strip=True)
        formula.insert_before(before)
        formula.insert_after(after)
    else:
        display = next(
            d
            for d in xml.iterfind(".//{*}display")
            if d.find("{*}formula/{*}label") is not None
        )
        formula = display.find("{*}formula")
        label = formula.findtext("{*}label")
        display.text = before
        formula.tail = after
    assert label == "(26)"
    for bare in (False, True):
        if bare and route == "html":
            formula.unwrap()
        elif bare:
            display.remove(formula)
            display.extend(formula)
            display[-1].tail = after
        result = replay_route(
            route=route,
            metadata={
                "doi": doi,
                "title": source.h1.get_text(strip=True),
                "landing_page_url": url,
            },
            html_text=str(source),
            xml_body=ET.tostring(xml),
            output_dir=tmp_path / ("bare" if bare else "wrapped"),
        )
        article = article_from_payload(result.article.to_dict())
        owner = next(s for s in article.sections if before in s.text)
        assert owner.kind == "body" and after in owner.text
        final = article.to_ai_markdown(
            asset_profile="all", include_refs="all", max_tokens="full_text"
        )
        for output in (owner.text, final):
            assert output.count(before) == output.count(after) == 1
            between = output.split(before, 1)[1].split(after, 1)[0]
            assert between.count(label) == 1
            equation = re.search(r"\$\$\s*([^$]+)\s*\$\$", between)
            assert equation and r"\sum" in equation[1] and "crit" in equation[1]


def test_issue_navigation_preserves_its_adjacent_article_note(tmp_path):
    from tests.support.elsevier_routes import replay_route

    doi = "10.1016/j.envres.2018.12.059"
    path = golden_criteria_asset(doi, "sciencedirect.html")
    source = BeautifulSoup(path.read_text(), "lxml")
    url = json.loads(path.with_name("provenance.json").read_text())["final_url"]
    navigation = source.select_one(
        '.body-area > ul.issue-navigation[data-aa-region="issue-navigation"]'
    )
    controls = [
        a.get_text(" ", strip=True) for a in navigation.select(":scope > li > a")
    ]
    assert len(controls) == 2
    note = source.new_tag("li")
    note.string = "Study note next to the issue links."
    navigation.append(note)
    aside = source.new_tag("aside")
    para = source.new_tag("p", attrs={"class": "issue-navigation"})
    para.string = "Article annotation in its own aside."
    aside.append(para)
    navigation.insert_after(aside)
    sidebar = source.select_one(".body-area ~ .related-content-area")
    sidebar_note = source.new_tag("aside")
    sidebar_note.string = "Recommendation from a different article."
    sidebar.append(sidebar_note)
    article = replay_route(
        route="html",
        metadata={
            "doi": doi,
            "title": source.h1.get_text(strip=True),
            "landing_page_url": url,
        },
        html_text=str(source),
        xml_body=golden_criteria_asset(doi, "original.xml").read_bytes(),
        output_dir=tmp_path,
    ).article
    final = article.to_ai_markdown(
        asset_profile="all", include_refs="all", max_tokens="full_text"
    )
    assert final.count(note.string) == final.count(para.string) == 1
    assert final.index(note.string) < final.index(para.string)
    assert sidebar_note.string not in final
    assert not any(text in final for text in controls)


@pytest.mark.parametrize("route", ["html", "xml"])
def test_article_footnotes_preserve_neighboring_paragraphs(route, tmp_path):
    from xml.etree import ElementTree as ET

    from markdown_it import MarkdownIt

    from paper_fetch.models.codec import article_from_payload
    from tests.support.elsevier_routes import replay_route

    doi = "10.1016/j.uclim.2019.100528"
    path = golden_criteria_asset(doi, "sciencedirect.html")
    html = BeautifulSoup(path.read_bytes(), "lxml")
    xml = ET.fromstring(golden_criteria_asset(doi, "original.xml").read_bytes())
    url = json.loads(path.with_name("provenance.json").read_text())["final_url"]
    before, after = "Site visit before the move.", "Observations after the move."
    if route == "html":
        detail = html.select_one("#footnotes > dl.footnote > dd.footnote-detail")
        original = detail.get_text(strip=True)
        lead = html.new_tag("p")
        lead.string = before
        detail.parent.insert_before(lead)
        follow = html.new_tag("p")
        follow.string = after
        detail.insert_after(follow)
    else:
        note = xml.find(".//{*}author-group/{*}footnote")
        paragraph = note.find("{*}note-para")
        original = "".join(paragraph.itertext()).strip()
        group = ET.Element("wrapper")
        note.insert(list(note).index(paragraph), group)
        note.remove(paragraph)
        group.text = before
        group.append(paragraph)
        ET.SubElement(group, paragraph.tag).text = after
    result = replay_route(
        route=route,
        metadata={
            "doi": doi,
            "title": html.h1.get_text(strip=True),
            "landing_page_url": url,
        },
        html_text=str(html),
        xml_body=ET.tostring(xml),
        output_dir=tmp_path,
    )
    article = article_from_payload(result.article.to_dict())
    note = next(s for s in article.sections if original in s.text)
    assert note.heading == "Article notes" and note.kind == "back_matter"
    final = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    doc = BeautifulSoup(MarkdownIt("commonmark", {"html": True}).render(final), "lxml")
    heading = doc.find("h2", string="Article notes")
    paragraphs = [
        p.get_text(" ", strip=True) for p in heading.find_next_siblings("p", limit=3)
    ]
    assert paragraphs == (
        [before, "1 " + original, after]
        if route == "html"
        else ["1 " + before, original, after]
    )
    assert all(final.count(text) == 1 for text in (before, original, after))

"""Replay Cambridge's article response and the browser DOM after hydration."""

import json
import re
from html import unescape
from time import monotonic
from unittest.mock import Mock
from urllib.parse import unquote

import pytest
from bs4 import BeautifulSoup

from paper_fetch.models.codec import article_from_payload
from paper_fetch.providers.browser_runtime.types import (
    BrowserFetchedHtml,
    BrowserRuntimeConfig,
)
from paper_fetch.providers.cambridge import PROVIDER_BUNDLE, CambridgeClient
from paper_fetch.quality.assets import article_assets_for_audit
from tests.golden_criteria import golden_criteria_asset, golden_criteria_sample_for_doi
from tests.support._browser_workflow_deps import browser_workflow_deps
from tests.support.acquired_publisher_inputs import capture_records, captured_body
from tests.support.replay import freeze_reading_artifacts
from tests.support.scientific_content import preserve_dom_scripts, scientific_text_key
from tests.support.verification.cambridge import matches_display
from tests.support.verification.source_audit import audit_source
from tests.support.verification.source_coverage import source_elements

JFM = "10.1017/jfm.2024.1175"
LANGUAGE = "10.1017/s030500092400045x"
JFM_READY = "10.1017/jfm.2025.248"
MOVIES = {"10.1017/jfm.2025.10637": 1, "10.1017/jfm.2026.11336": 2}
QRD = "10.1017/qrd.2022.16"


def _replay(doi, tmp_path, *, asset_profile="all"):
    sample = golden_criteria_sample_for_doi(doi)
    url = sample["source_url"]
    records = capture_records(doi)
    (dom,) = [r for r in records if r["capture_kind"] == "browser_rendered_dom"]
    html = captured_body(doi, dom).decode()
    responses = [r for r in records if r["capture_kind"] == "http_response_entity"]
    assert len(responses) == int(doi in {JFM, JFM_READY, *MOVIES})
    raw = captured_body(doi, responses[0]) if responses else None
    original = BeautifulSoup(raw.decode() if raw else html, "lxml")

    def capture(*args, **kwargs):
        from paper_fetch.source_snapshot import browser_inputs

        if doi == JFM:
            assert not BeautifulSoup(html, "lxml").select_one(".NLM .tex-math")
        if raw:
            response = Mock(url=url)
            page = Mock()
            response.request.frame = page.main_frame
            response.body.return_value = raw
            inputs = browser_inputs.get()
            inputs.record_html(html, url)
            PROVIDER_BUNDLE.browser_page_policy.capture_document(
                html,
                response=response,
                page=page,
                source_url=url,
                doi=doi,
                deadline=monotonic() + 20,
                inputs=inputs,
            )
            assert (
                inputs.primary == html.encode()
                and inputs.resources["main-document.html"] == raw
            )
        return BrowserFetchedHtml(
            source_url=url,
            final_url=url,
            html=html,
            response_status=dom["status_code"],
            response_headers={},
            title=sample["title"],
            summary="",
            browser_context_seed={},
        )

    client = CambridgeClient(
        None,
        {},
        browser_workflow_deps(
            load_runtime_config=Mock(
                return_value=BrowserRuntimeConfig(
                    "cambridge", doi, tmp_path, True, None
                )
            ),
            ensure_runtime_ready=Mock(),
            fetch_html_with_browser=capture,
            fetch_pdf_with_browser=Mock(
                side_effect=AssertionError("Unexpected PDF fallback")
            ),
        ),
    )
    result = client.fetch_result(
        doi, {"doi": doi, "landing_page_url": url}, None, asset_profile=asset_profile
    )
    article = result.article
    assert article.quality.has_fulltext and article.source == "cambridge_html"
    assert article.acquisition.route == "browser_html"
    assert (
        article.metadata.title
        == original.select_one("meta[name=citation_title]")["content"]
    )
    assert article.metadata.authors == [
        node["content"] for node in original.select("meta[name=citation_author]")
    ]
    assert article.metadata.keywords == [
        term.strip()
        for group in original.select("meta[name=citation_keywords]")
        for term in group["content"].split(";")
        if term.strip()
    ]
    (license_link,) = original.select(
        "#article-tab .article-details .creative-commons__description a[href]"
    )
    assert article.metadata.license_urls == [license_link["href"]]
    restored = article_from_payload(json.loads(article.to_json()))
    markdown = restored.to_ai_markdown(
        include_refs="all", max_tokens="full_text", asset_profile="all"
    )
    assert markdown == article.to_ai_markdown(
        include_refs="all", max_tokens="full_text", asset_profile="all"
    )
    return original, restored, markdown, result.content


@pytest.mark.parametrize("doi", [JFM, LANGUAGE])
def test_article_sections_paragraphs_references_and_assets(doi, tmp_path):
    original, article, markdown, _ = _replay(doi, tmp_path)
    assert "data:image" not in markdown and "Google Scholar" not in markdown
    assert "Show author details" not in markdown
    for node in original.select(
        ".xref.bibr > .show-for-sr, #references-list a.ref-link"
    ):
        node.decompose()
    preserve_dom_scripts(original, include_citations=True)
    headings = original.select(".article-abstract h2, .article.NLM :is(h2,h3,h4)")
    sections = [s for s in article.sections if s.heading]
    assert [(s.level, scientific_text_key(s.heading)) for s in sections] == [
        (int(h.name[1]), scientific_text_key(h.get_text())) for h in headings
    ]
    delivered = scientific_text_key(markdown)
    section_texts = iter(scientific_text_key(s.text) for s in sections)
    at = within = 0
    section_text = ""
    for paragraph in original.select(
        ":is(.article-abstract, .article.NLM) :is(h2,h3,h4,p)"
    ):
        if paragraph.name != "p":
            section_text = next(section_texts)
            within = 0
            continue
        key = scientific_text_key(paragraph.get_text())
        if key:
            within = section_text.index(key, within) + len(key)
            at = delivered.index(key, at) + len(key)
    (note,) = [s for s in sections if s.kind == "supplementary"]
    for link in original.select(".NLM .notes.supplementary-material a[href]"):
        assert f"]({link['href']})" in note.text
        assert f"]({link['href']})" in markdown
    rows = original.select("#references-list .circle-list__item__grouped__content")
    metadata = original.select('meta[name="citation_reference"]')
    for ref, entry, meta in zip(article.references, rows, metadata, strict=True):
        assert scientific_text_key(ref.raw) == scientific_text_key(entry.get_text())
        if "citation_doi=" in meta["content"]:
            expected = meta["content"].split("citation_doi=")[1].lower()
            assert ref.doi == expected
            assert expected in unquote(markdown).lower()
    images = original.select(
        ".article-abstract .abstract-graphical img.graphic, .NLM .figure-thumb > img"
    )
    assets = [a for a in article.assets if a.kind in {"figure", "table"}]
    at = 0
    for asset, image in zip(assets, images, strict=True):
        url = image.get("data-src") or image["src"]
        assert original.select_one(asset.anchor_key) is image
        assert asset.original_url == url
        assert markdown.count(f"]({url})") == 1
        at = markdown.index(f"]({url})", at) + len(url)
    if doi == JFM:
        assert len(images) == 12 and len(rows) == 66
        assert assets[0].section == "abstract"
        assert article.metadata.keywords == [
            "internal waves",
            "ocean processes",
            "quasi-geostrophic flows",
        ]
        assert (
            r"Scott Conn\* [ORCID](https://orcid.org/0000-0003-1404-0196)" in markdown
        )
        assert all(s.kind == "back_matter" for s in sections[-5:])
        assert article.references[2].doi == "10.1029/jc084ic04p01836"
        assert "![Formula]" not in markdown and "[Formula unavailable]" not in markdown
        equations = original.select(".NLM div.disp-formula")
        expressions = re.findall(r"^\$\$\n(.*?)\n\$\$$", markdown, flags=re.M | re.S)
        assert len(expressions) == len(equations) == 83
        assert markdown.count(r"\tag{") == len(equations)
        for equation, expression in zip(equations, expressions, strict=True):
            number = equation.select_one(".label").get_text(strip=True)[1:-1]
            body, tag, actual = expression.rpartition(r"\tag{")
            assert tag and actual == number + "}"
            raw = equation.select_one(".tex-math").get_text().strip().strip("$")
            inner = re.fullmatch(
                r"\\begin\{(equation|gather|align)\}(.*)\\end\{\1\}", raw, re.S
            )
            assert inner
            if inner[1] == "equation":
                assert body.strip() == inner[2].strip()
            else:
                layout = re.fullmatch(
                    r"\\begin\{(aligned|gathered)\}(.*)\\end\{\1\}", body.strip(), re.S
                )
                assert layout and layout[1] == inner[1] + "ed"
                assert layout[2].strip() == inner[2].strip()
        assert r"\frac{\partial{\omega}}{\partial{\boldsymbol{k}}}" in sections[1].text
        assert "$\\zeta$-refraction" in article.references[59].raw
        assert (
            f"]({golden_criteria_sample_for_doi(doi)['source_url']}#fig01)" in markdown
        )
    else:
        assert len(rows) == 84
        assert [a.kind for a in assets] == [
            "table",
            "table",
            "figure",
            *(["table"] * 5),
        ]
        assert "1. 1. To what extent" not in markdown
        table_section = next(s for s in sections if "![Table 3]" in s.text)
        assert table_section.text.index("![Table 3]") < unescape(
            table_section.text
        ).index("p<0.001")
        link = original.select_one("#supplementary-materials-tab a[download]")
        (supplement,) = [a for a in article.assets if a.kind == "supplementary"]
        assert supplement.original_url == link["href"]
        assert supplement.heading == original.select_one(
            ".materials-table__row__title"
        ).get_text(strip=True)


@pytest.mark.parametrize("doi", [JFM, LANGUAGE])
def test_contact_marker_binds_the_visible_card_and_its_affiliations(doi, tmp_path):
    page, article, _, content = _replay(doi, tmp_path)
    metadata = article.metadata
    people = metadata.author_records
    names = page.select("meta[name=citation_author]")
    assert [author.display_name for author in people] == [m["content"] for m in names]
    assert [url.rsplit("/", 1)[-1] for a in people for url in a.identifiers] == [
        m["content"] for m in page.select("meta[name=citation_author_orcid]")
    ]
    addresses = {row.affiliation_id: row.text for row in metadata.affiliations}
    rows = page.select("#authors-details > .row.author")
    (contact,) = metadata.author_notes
    for row, author in zip(rows, people, strict=True):
        assert [addresses[k] for k in author.affiliation_ids] == [
            n.get_text(" ", strip=True) for n in row.select("dd .flex-column > span")
        ]
        marked = row.dt.get_text(strip=True).endswith("*")
        assert (
            bool(author.corresponding)
            == (author.author_id in contact.author_ids)
            == marked
        )
    assert contact.links == [page.select_one("#authors-details .corresp a")["href"]]
    assert not audit_source(content, article)["checks"]["issues"]

    # Alter an explicit edge while leaving the displayed author names intact.
    if doi == JFM:
        people[0].identifiers, people[1].identifiers = (
            people[1].identifiers,
            people[0].identifiers,
        )
    else:
        people[0].affiliation_ids, people[-1].affiliation_ids = (
            people[-1].affiliation_ids,
            people[0].affiliation_ids,
        )
    assert any(
        issue["gate"] == "G4" and issue["code"] == "attribution_mismatch"
        for issue in audit_source(content, article)["checks"]["issues"]
    )


def test_equivalent_tex_at_different_locations_keeps_each_navigation_origin(tmp_path):
    from collections import defaultdict
    from dataclasses import asdict, replace

    from tests.support.verification.source_coverage import _inspect

    original, article, _, content = _replay(JFM, tmp_path)
    native = {
        path: node.get_text(strip=True)
        for path, _, node in _inspect(original, "html")
        if "tex-math" in node.get("class", ())
    }
    body = article_assets_for_audit(article, "body")
    assert len(body) == 12 and all(a.kind == "figure" for a in body)
    occurrences = defaultdict(list)
    for obj in article.object_registry.objects.values():
        if obj.kind != "formula":
            continue
        (origin,) = [o.source for o in obj.origins if o.role == "expression"]
        assert origin.resource_id == "subresources/main-document.html"
        assert obj.representation("structured_markdown").source_locator == asdict(
            origin
        )
        occurrences[native[origin.node_path]].append((obj, origin))
    assert (
        len({ref.node_path for rows in occurrences.values() for _, ref in rows}) == 557
    )
    assert not audit_source(content, article)["checks"]["issues"]

    # Change both model pointers consistently. Neither value nor TeX changes.
    (first, left), (second, right) = next(
        rows[:2] for rows in occurrences.values() if len(rows) > 1
    )
    for obj, replacement in ((first, right), (second, left)):
        obj.origins = tuple(
            replace(o, source=replacement) if o.role == "expression" else o
            for o in obj.origins
        )
        obj.representation("structured_markdown").source_locator = asdict(replacement)
    issues = audit_source(content, article)["checks"]["issues"]
    assert {
        (left.resource_id + left.node_path, first.object_id),
        (right.resource_id + right.node_path, second.object_id),
    } <= {
        (i["source"], i["target"])
        for i in issues
        if i["gate"] == "G4" and i["code"] == "object_binding_unresolved"
    }


def _indexed_article(doi, tmp_path):
    # The archived inputs contain the article and image links, with no media files.
    page, article, _, content = _replay(doi, tmp_path, asset_profile="none")
    assert not audit_source(content, article)["checks"]["issues"]
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "reader", "all", root=tmp_path, operation="index"
    )
    assert not checks.issues and not checks.publication.issues
    return page, article, content, files


def _slice(body, occurrence):
    return body[occurrence["start_byte"] : occurrence["end_byte"]].decode()


def test_ready_dom_binds_tex_bitmaps_and_list_numbers_in_print_order(tmp_path):
    source, article, _, files = _indexed_article(JFM_READY, tmp_path)
    dom = BeautifulSoup(
        golden_criteria_asset(JFM_READY, "original.html").read_text(), "lxml"
    )
    paths = {id(node): path for path, node in source_elements(dom)}
    body = files["body.md"]
    rows = json.loads(files["objects.json"])["objects"]
    sections = json.loads(files["sections.json"])["sections"]
    captions = {
        origin["source"]["node_path"]: row["object_id"]
        for row in rows
        if row["kind"] == "figure"
        for origin in row["origins"]
        if origin["role"] == "caption"
    }
    formulas = {
        next(
            o["source"]["node_path"]
            for o in row["origins"]
            if o["role"] == "definition"
        ): row
        for row in rows
        if row["kind"] == "formula"
    }
    selector = ".inline-formula > .alternatives, .inlineFormula > .alternatives, .disp-formula > .alternatives"
    assert len(formulas) == len(dom.select(selector)) == 650
    assert len(dom.select("#figures-tab .alternatives")) == 76
    assert len(dom.select("#references-list .alternatives")) == 1
    positions = []
    displayed = in_caption = 0
    numbers = []
    for native, group in zip(
        source.select(selector), dom.select(selector), strict=True
    ):
        tex = group.select_one(":scope > .mathjax-tex-wrapper > .tex-math")
        assert tex.get_text(strip=True) == native.select_one(".tex-math").get_text(
            strip=True
        )
        expression = tex.get_text(strip=True).strip("$").strip()
        obj = formulas[paths[id(group.parent)]]
        assert {
            o["role"]: (o["source"]["resource_id"], o["source"]["node_path"])
            for o in obj["origins"]
        } == {
            "definition": ("primary", paths[id(group.parent)]),
            "image": ("primary", paths[id(group.find("img"))]),
        }
        (bitmap,) = [r for r in obj["representations"] if r["role"] == "image"]
        assert not bitmap["selected"] and not bitmap["binary_required"]
        (position,) = [v for v in obj["occurrences"] if v["role"] == "definition"]
        positions.append(position["start_byte"])
        rendered = _slice(body, position).strip()
        if native.parent.name == "div":
            displayed += 1
            assert rendered.startswith("$$") and rendered.endswith("$$")
            assert matches_display(native.parent, expression, rendered[2:-2].strip())
            if label := native.parent.select_one(":scope > .disp-formula-label"):
                assert native.parent.css.match(".app > ol.nomark > li.list-item > div")
                numbers.append(label.get_text(strip=True))
        else:
            assert rendered == "$" + expression + "$"
        caption = group.find_parent(class_="caption")
        assert bool(obj["parent_object_id"]) == bool(caption)
        if caption:
            in_caption += 1
            assert obj["parent_role"] == "caption"
            assert obj["parent_object_id"] == captions[paths[id(caption)]]
    assert (displayed, in_caption) == (127, 76)
    assert positions == sorted(positions)
    assert numbers == ["(B8)", "(B9)", "(B10)", "(B11)"]
    (bibliography_tex,) = dom.select("#references-list .alternatives .tex-math")
    expression = bibliography_tex.get_text(strip=True).strip("$")
    (references,) = [s for s in sections if s["kind"] == "references"]
    wrapper = bibliography_tex.find_parent(class_="alternatives").parent
    reference_formula = formulas[paths[id(wrapper)]]
    assert reference_formula["section_id"] == references["section_id"]
    row = dom.select("#references-list .circle-list__item__grouped__content")[3]
    assert row.select_one(".tex-math") is bibliography_tex
    text = article.references[3].raw.encode()
    start = body.index(text, references["start_byte"])
    assert start <= positions[-1] < start + len(text) <= references["end_byte"]
    assert any(
        d["source_tex"] == expression
        for d in article.quality.semantic_losses.formula_diagnostics
    )
    statement = dom.select_one(".back > .sec.data-availability")
    (entry,) = [s for s in sections if s["kind"] == "data_availability"]
    assert entry["heading"] == statement.h2.get_text(strip=True)
    assert statement.p.get_text(strip=True) in _slice(body, entry)


def test_collapsed_byline_and_captions_keep_their_own_targets(tmp_path):
    page, article, content, files = _indexed_article(QRD, tmp_path)
    body = files["body.md"]
    authors = article.metadata.author_records
    assert (
        len(page.select(".contributors-details .contributor-type__contributor")) == 10
    )
    assert len(authors) == 13
    names = page.select("meta[name=citation_author]")
    details = page.select("#authors-details > .row.author")
    for meta, row, author in zip(names, details, authors, strict=True):
        assert author.display_name == row["data-test-author"] == meta["content"]
        identifier = meta.find_next_sibling()
        assert identifier["name"] == "citation_author_orcid"
        url = "https://orcid.org/" + identifier["content"]
        assert author.identifiers == [url]
        assert body.count(f"]({url})".encode()) == 1

    (abstract, *figures) = json.loads(files["objects.json"])["objects"]
    assert abstract["kind"] == "figure" and len(figures) == 3
    url = golden_criteria_sample_for_doi(QRD)["source_url"]
    captions = page.select(".article.NLM .fig-ada > .caption")
    assert len(page.select("#figures-tab .figures__item")) == len(captions)
    for caption, obj in zip(captions, figures, strict=True):
        (position,) = [v for v in obj["occurrences"] if v["role"] == "description"]
        text = _slice(body, position)
        expected = []
        for link in caption.select("a.xref.bibr"):
            hint = link.select_one(".show-for-sr")
            assert hint.get_text(strip=True) not in text
            year = hint.next_sibling.strip()
            expected.append(f"[{year}]({url}{link['href']})")
        assert re.findall(r"\[\d+\]\([^)]+#r\d+\)", text) == expected
    assert len(page.select(".article.NLM .caption a.xref.bibr")) == 4

    authors[-1].identifiers, authors[-2].identifiers = (
        authors[-2].identifiers,
        authors[-1].identifiers,
    )
    assert any(
        issue["gate"] == "G4" and issue["code"] == "attribution_mismatch"
        for issue in audit_source(content, article)["checks"]["issues"]
    )


@pytest.mark.parametrize("doi", MOVIES)
def test_movie_controls_survive_hydration_once(doi, tmp_path):
    original, article, _, content = _replay(doi, tmp_path)
    rows = original.select("#supplementary-materials-tab .materials-table__item")
    files = [a for a in article.assets if a.kind == "supplementary"]
    objects = [
        o for o in article.object_registry.objects.values() if o.kind == "attachment"
    ]
    assert len(rows) == MOVIES[doi]
    for row, asset, obj in zip(rows, files, objects, strict=True):
        link = row.select_one(".materials-table__row__download-button")
        assert asset.original_url == link["href"] and asset.original_url.endswith(
            ".mp4"
        )
        assert asset.heading == row.select_one(".materials-table__row__title").get_text(
            " ", strip=True
        )
        assert asset.caption == row.select_one(
            ".materials-table__row__description"
        ).get_text(" ", strip=True)
        assert [o.source.resource_id for o in obj.origins] == [
            "primary",
            "subresources/main-document.html",
        ]
    assert not audit_source(content, article)["checks"]["issues"]

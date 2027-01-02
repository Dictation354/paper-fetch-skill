from __future__ import annotations

import re
from pathlib import Path

import pytest

from paper_fetch.http import HttpTransport
from paper_fetch.providers import _oxfordacademic_html
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.oxfordacademic import OxfordAcademicClient
from tests.golden_corpus import (
    build_article_from_fixture,
    golden_corpus_fixture_for_doi,
)
from tests.golden_criteria import golden_criteria_asset
from tests.support.captured_images import download_captured_images
from tests.support.markdown_presentation import visible_markdown

HTML_DOI = "10.1093/bioinformatics/btaa161"
FIGURE_DOI = "10.1093/bioinformatics/btaa823"
PDF_DOI = "10.1093/bioinformatics/btaa153"


def _render_markdown_for_fixture(doi: str, *, historical: bool = False) -> str:
    # Concrete contracts must exercise current HTML/PDF extraction, not a snapshot.
    return build_article_from_fixture(
        golden_corpus_fixture_for_doi(doi, historical=historical)
    ).to_ai_markdown(include_refs="all", asset_profile="all", max_tokens="full_text")


def _extract_html_fixture() -> _oxfordacademic_html.OxfordAcademicExtraction:
    html_text = golden_criteria_asset(HTML_DOI, "original.html").read_text(
        encoding="utf-8",
        errors="ignore",
    )
    return _oxfordacademic_html.extract_markdown(
        html_text,
        "https://academic.oup.com/bioinformatics/article/36/11/3409/5802463",
        metadata={"doi": HTML_DOI},
    )


def test_provider_helper_extracts_markdown_from_html_fixture() -> None:
    extraction = _extract_html_fixture()

    assert "## Abstract" in extraction.markdown_text
    assert "Table 4" in extraction.markdown_text
    assert "Article metrics" not in extraction.markdown_text
    assert extraction.extracted_assets


def test_structured_tables_have_no_download_candidates_to_request(tmp_path):
    from tests.support.oxford_html import build_oxford_html_payload

    source_url = "https://academic.oup.com/bioinformatics/article/36/11/3409/5802463"
    html = golden_criteria_asset(HTML_DOI, "original.html").read_text()
    payload = build_oxford_html_payload(
        html, source_url, HTML_DOI, metadata={"doi": HTML_DOI}
    )
    tables = [a for a in payload.content.extracted_assets if a["kind"] == "table"]
    assert len(tables) == 5 and all(a["no_binary_required"] for a in tables)
    client = OxfordAcademicClient(HttpTransport(), {})
    result = client.download_related_assets(
        HTML_DOI, {"doi": HTML_DOI}, payload, tmp_path, asset_profile="body"
    )
    assert result == {"assets": [], "asset_failures": []}


def test_html_fixture_localizes_all_preview_images_without_duplicates(
    tmp_path: Path,
) -> None:
    source_url = "https://academic.oup.com/bioinformatics/article/37/4/497/5909988"
    html_text = golden_criteria_asset(FIGURE_DOI, "original.html").read_text(
        encoding="utf-8", errors="ignore"
    )
    extraction = _oxfordacademic_html.extract_markdown(
        html_text, source_url, metadata={"doi": FIGURE_DOI}, asset_profile="body"
    )
    figures = [
        asset for asset in extraction.extracted_assets if asset["kind"] == "figure"
    ]
    assert len(figures) == 9
    downloaded_assets = download_captured_images(FIGURE_DOI, figures, tmp_path)
    raw_payload = RawFulltextPayload(
        provider="oxfordacademic",
        content=ProviderContent(
            route_kind="html",
            source_url=source_url,
            content_type="text/html",
            body=html_text.encode("utf-8"),
            markdown_text=extraction.markdown_text,
            merged_metadata=extraction.metadata,
            extracted_assets=extraction.extracted_assets,
            body_sections=extraction.body_sections,
            diagnostics={
                "extraction": {
                    "abstract_sections": extraction.abstract_sections,
                }
            },
        ),
    )

    article = OxfordAcademicClient(HttpTransport(), {}).to_article_model(
        extraction.metadata, raw_payload, downloaded_assets=downloaded_assets
    )
    rendered = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )

    body = rendered.split("## References", 1)[0]
    for number, asset in enumerate(downloaded_assets, 1):
        assert asset["preview_url"] not in rendered
        assert f"![Figure {number}]({asset['path']})" in body
        assert rendered.count(f"]({asset['path']})") == 1


def test_markdown_contract_structure_fixture() -> None:
    # markdown-review: purpose=structure doi=10.1093/bioinformatics/btaa161
    markdown = _render_markdown_for_fixture(HTML_DOI, historical=True)
    assert "## Abstract" in markdown
    assert "## 1 Introduction" in markdown
    assert "Download PDF" not in markdown
    assert "Article metrics" not in markdown


def test_article_html_route_contract_fixture_meets_minimum_body_shape() -> None:
    # route-contract: article_html public article container, metadata and body sections
    html_text = golden_criteria_asset(HTML_DOI, "original.html").read_text(
        encoding="utf-8",
        errors="ignore",
    )
    extraction = _oxfordacademic_html.extract_markdown(
        html_text,
        "https://academic.oup.com/bioinformatics/article/36/11/3409/5802463",
        metadata={"doi": HTML_DOI},
    )
    assert ".article-body" in html_text or "widget-ArticleFulltext" in html_text
    assert extraction.metadata.get("title") or extraction.metadata.get("doi")
    assert len(extraction.markdown_text) >= 1200
    assert any(s.heading and s.source_selector for s in extraction.body_sections)
    for blocked in ("challenge page", "access gate only", "site navigation only"):
        assert blocked not in extraction.markdown_text.lower()


def test_markdown_contract_table_fixture() -> None:
    # markdown-review: purpose=table doi=10.1093/bioinformatics/btaa161
    markdown = _extract_html_fixture().markdown_text
    assert "Table 4" in markdown
    assert "Number of features selected" in markdown
    # Hidden dots in the OUP th spans are not parts of the visible headers.
    # Original btaa161-T4: quantitative and dichotomous feature counts.
    from bs4 import BeautifulSoup

    document = BeautifulSoup(markdown, "lxml")
    (table,) = [
        t for t in document.select("table") if t.th and t.th.text == "Data type"
    ]
    groups, fields = table.select("thead tr")
    assert [(c.text, c.get("colspan")) for c in groups.select("th")] == [
        ("Data type", None),
        ("Quantitative", "2"),
        ("Dichotomous", "2"),
    ]
    chi = r"${\hat{\chi}}_{\text{PO}}^{2}$"
    assert [c.text for c in fields.select("th")] == ["Dataset", chi, "CON", chi, "CON"]
    rows = [[c.text for c in row.select("td")] for row in table.select("tbody tr")]
    assert rows[0] == ["1", "1097", "99", "318", "0"]
    assert rows[4] == ["5", "758", "1473", "4099", "323"]
    assert "Google Scholar" not in markdown
    assert "Download Citation" not in markdown


def test_markdown_contract_formula_fixture() -> None:
    # markdown-review: purpose=formula doi=10.1093/bioinformatics/btaa161
    markdown = _extract_html_fixture().markdown_text
    # original.html jumplink-e1: baseline subscript is the letter o.
    equation = markdown.split("$$", 2)[1]
    from tests.support.canonical_content import comparable_cell

    assert comparable_cell(
        r"λ(t|\mathbf{z}) = {λ}_{o}(t)\ {}\text{exp}(\boldsymbol{\beta}′\mathbf{z})"
    ) in comparable_cell(equation)
    assert comparable_cell(
        r"Λ(t|\mathbf{z}) = {Λ}_{o}(t)\ {}\text{exp}(\boldsymbol{\beta}′\mathbf{z})"
    ) in comparable_cell(equation)
    from tests.support.markdown_presentation import visible_markdown

    assert re.search(r"\(1\)\s*where t\s*>\s*0", visible_markdown(markdown))
    assert "Kullback" in markdown
    assert re.search(r"(?:Equation|\$\$|R\^\{2\}|I _\{YP\})", markdown)
    assert "[Formula unavailable]" not in markdown
    assert "Article metrics" not in markdown


def test_oxford_formula_paragraphs_keep_inline_prose_together() -> None:
    extraction = _extract_html_fixture()
    markdown = extraction.markdown_text

    assert "at time\n\nt\n\nfor covariate" not in markdown
    assert "\n\nz, with\n\n" not in markdown
    assert "\n\nB\n\n-spline" not in markdown
    assert visible_markdown("$$") in visible_markdown(markdown)
    assert visible_markdown("(1)") in visible_markdown(markdown)
    assert visible_markdown(
        "at time t for covariate vector z, with"
    ) in visible_markdown(markdown)
    assert visible_markdown("cubic B-spline approximation") in visible_markdown(
        markdown
    )


def test_markdown_contract_figure_fixture() -> None:
    # markdown-review: purpose=figure doi=10.1093/bioinformatics/btaa823
    markdown = _render_markdown_for_fixture(FIGURE_DOI)
    assert "Fig. 4" in markdown
    assert "Basic TM on abstracts and full-texts" in markdown
    assert re.search(r"(?:!\[Figure|!\[Image|Fig\.\s*4)", markdown)
    assert "![Formula]" not in markdown
    assert "Article Metrics" not in markdown
    assert "Download Citation" not in markdown
    assert "Badal V.D. et al. (2015)" in markdown
    assert "Text mining for protein docking" in markdown
    assert not re.search(r"\bcitation_[A-Za-z0-9_]+=", markdown)


def test_figure_fixture_stage_asset_contract_is_inline_body_image() -> None:
    markdown = _render_markdown_for_fixture(FIGURE_DOI)
    body_before_references = markdown.split("## References", 1)[0]
    image_match = re.search(
        r"!\[(?:Figure|Image)[^\]]*\]\(([^)]+)\)", body_before_references
    )

    assert image_match is not None
    path = Path(image_match.group(1))
    assert path.is_file() and path.stat().st_size > 0
    article = build_article_from_fixture(golden_corpus_fixture_for_doi(FIGURE_DOI))
    asset = next(a for a in article.assets if str(a.path) == str(path))
    assert "oup.silverchair-cdn.com" in asset.original_url
    assert asset.downloaded_bytes == path.stat().st_size


def test_markdown_contract_supplementary_fixture() -> None:
    # markdown-review: purpose=supplementary doi=10.1093/bioinformatics/btaa161
    markdown = _render_markdown_for_fixture(HTML_DOI)
    assert "Supplementary data" in markdown
    assert "btaa161_Supplementary_Materials" in visible_markdown(markdown)
    assert "Download Citation" not in markdown
    assert "Google Scholar" not in markdown


def test_markdown_contract_references_fixture() -> None:
    # markdown-review: purpose=references doi=10.1093/bioinformatics/btaa161
    markdown = _render_markdown_for_fixture(HTML_DOI)
    assert "## References" in markdown
    assert "Allison" in markdown
    assert "Allison P.D. (1995)" in markdown
    assert "Survival Analysis Using SAS" in markdown
    assert "Google Scholar" not in markdown
    assert "Download Citation" not in markdown
    assert "citation_title=" not in markdown
    assert "citation_author=" not in markdown
    assert "citation_journal_title=" not in markdown
    assert "citation_year=" not in markdown
    assert not re.search(r"\bcitation_[A-Za-z0-9_]+=", markdown)


def test_oxford_references_prefer_visible_html_reference_text() -> None:
    extraction = _extract_html_fixture()
    references = extraction.metadata.get("references")

    assert isinstance(references, list)
    assert len(references) == 43
    first = references[0]
    assert first["label"] == "1."
    assert first["raw"].startswith("1. Allison P.D. (1995)")
    assert "Survival Analysis Using SAS" in first["raw"]
    assert "citation_title=" not in str(references)
    assert "citation_author=" not in str(references)
    assert not re.search(r"\bcitation_[A-Za-z0-9_]+=", str(references))


def test_pdf_fallback_fixture_is_captured_pdf() -> None:
    # fixture-capture: purpose=pdf_fallback doi=10.1093/bioinformatics/btaa153
    body = golden_criteria_asset(PDF_DOI, "original.pdf").read_bytes()

    assert body.startswith(b"%PDF-")
    assert len(body) > 100_000


def test_markdown_contract_pdf_fallback_fixture() -> None:
    # markdown-review: purpose=pdf_fallback doi=10.1093/bioinformatics/btaa153
    markdown = _render_markdown_for_fixture(PDF_DOI, historical=True)
    assert "MIXnorm: normalizing RNA-seq data from formalin-fixed" in markdown
    from tests.support.replay import PDF_MARKDOWN

    assert PDF_MARKDOWN in markdown
    assert "# Untitled Article" not in markdown
    assert "Google Scholar" not in markdown
    assert "View Article Abstract" not in markdown


def test_oxford_supplements_exclude_body_pdf_and_dedupe_before_download() -> None:
    from bs4 import BeautifulSoup

    extraction = _extract_html_fixture()
    supplements = [
        a for a in extraction.extracted_assets if a["kind"] == "supplementary"
    ]
    assert len(supplements) == 1
    soup = BeautifulSoup(
        golden_criteria_asset(HTML_DOI, "original.html").read_text(), "lxml"
    )
    assert supplements[0]["url"] == soup.select_one(".dataSuppLink a")["href"]
    assert supplements[0]["heading"] == "btaa161_Supplementary_Materials"


def test_published_editor_credits_keep_their_roles_without_search_flyouts():
    from bs4 import BeautifulSoup

    from paper_fetch.models.codec import article_from_payload
    from tests.support.replay import build_article_from_fixture as replay

    for doi in (HTML_DOI, FIGURE_DOI, PDF_DOI, "10.1093/beheco/arag047"):
        fixture = golden_corpus_fixture_for_doi(doi)
        source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
        widget = source.select_one(".article-body .widget-EditorInformation")
        label = widget.select_one(".editor-tag-label")
        role = label.select_one(".editor-role-name").get_text(strip=True)
        name = label.select_one(".al-author-name > .linked-name").get_text(strip=True)
        search = label.select_one(".info-card-search-label").get_text(strip=True)
        article = article_from_payload(replay(fixture).to_dict())
        credit = f"{role} {name}"
        [section] = [s for s in article.sections if s.text == credit]
        assert (
            section.kind == "back_matter"
            and source.select_one(section.source_selector) is widget
        )
        assert name not in article.metadata.authors
        output = article.to_ai_markdown(
            include_refs="all", asset_profile="all", max_tokens="full_text"
        )
        assert output.count(credit) == 1 and search not in output


def test_funding_owner_follows_original_heading_level_and_parent():
    from bs4 import BeautifulSoup

    for slug in ("btaa153", "btaa823", "btaa161"):
        fixture = golden_corpus_fixture_for_doi("10.1093/bioinformatics/" + slug)
        page = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
        (heading,) = [
            h
            for h in page.select(".widget-ArticleFulltext .section-title")
            if h.get_text(strip=True) == "Funding"
        ]
        p = heading.find_next_sibling("p")
        original = " ".join(p.get_text().split())
        article = build_article_from_fixture(fixture)
        (funding,) = [s for s in article.sections if s.heading == "Funding"]
        if slug == "btaa161":
            parent = heading.find_previous_sibling("h2")
            assert (
                heading.name == "h3" and "backacknowledgements-title" in parent["class"]
            )
            assert funding.kind == "back_matter" and funding.level == 3
            assert next(
                s for s in article.sections if s.section_id == funding.parent_id
            ).heading == parent.get_text(strip=True)
        else:
            assert heading.name == "h2" and funding.level == 2
            assert funding.kind == "body" and funding.parent_id is None
        (record,) = article.metadata.funding
        assert record.source_text == original
        assert page.select_one(record.source_selector) is p
        assert original in visible_markdown(funding.text)
        final = visible_markdown(article.to_ai_markdown(max_tokens="full_text"))
        assert final.count(original) == 1
        assert final.index(original) < final.rindex("References")


def test_backfile_citations_share_only_their_widget_object(tmp_path):
    import json

    from bs4 import BeautifulSoup

    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.schema import RenderOptions
    from paper_fetch.workflow.rendering import build_fetch_envelope
    from tests.support.silverchair import public_cdn_link

    fixture = golden_corpus_fixture_for_doi(HTML_DOI)
    page = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    (control,) = page.select(".dataSuppLink a[href]")
    references = page.select(".content-section.supplementary-material a[href]")
    assert len(references) == 21
    # The widget and the inline controls point to the same file but the
    # publisher issued their credentials at different times. The widget
    # supplies the canonical download target for all of these references.
    target = public_cdn_link(control["href"])
    for ref in references:
        original = public_cdn_link(ref["href"])
        assert original != target
        assert original.partition("?")[0] == target.partition("?")[0]
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    (owner,) = [
        o for o in article.object_registry.objects.values() if o.kind == "attachment"
    ]
    assert len(owner.origins) == 1 + len(references)
    envelope = build_fetch_envelope(
        article,
        modes={"article", "markdown"},
        render=RenderOptions(asset_profile="all", max_tokens="full_text"),
    )
    save_reading_artifacts(tmp_path, envelope=envelope)
    index = json.loads((tmp_path / "objects.json").read_bytes())
    body = (tmp_path / "body.md").read_bytes()
    (row,) = [o for o in index["objects"] if o["kind"] == "attachment"]
    assert row["object_id"] == owner.object_id
    (representation,) = row["representations"]
    assert representation["source_locator"]["url"] == target
    assert [x["role"] for x in row["occurrences"]] == [
        *(["cross_reference"] * len(references)),
        "attachment",
    ]
    previous = 0
    for node, span in zip([*references, control], row["occurrences"], strict=True):
        start, end = span["start_byte"], span["end_byte"]
        assert previous <= start < end
        link = body[start:end].decode()
        assert visible_markdown(link) == node.get_text(strip=True)
        assert link.endswith(f"]({target})")
        previous = end


def _direct_html(doi, url, source):
    """Exercise the public HTML request with its saved response entity."""
    from paper_fetch.artifacts import ArtifactStore
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.runtime import RuntimeContext
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response

    transport = FixtureHtmlTransport({url: http_response(url, source, "text/html")})
    with RuntimeContext(env={}, transport=transport, artifact_mode="none") as context:
        result = OxfordAcademicClient(transport, {}).fetch_result(
            doi,
            {"doi": doi, "landing_page_url": url},
            None,
            asset_profile="all",
            artifact_store=ArtifactStore.from_download_dir(None, artifact_mode="none"),
            context=context,
        )
    assert [call["url"] for call in transport.calls] == [url]
    assert result.content.route_kind == "html" and result.article.quality.has_fulltext
    return result.content, article_from_payload(result.article.to_dict())


@pytest.mark.parametrize(
    "doi,singles,groups",
    [
        ("10.1093/beheco/arag047", 103, 0),
        ("10.1093/bioinformatics/btaa153", 42, 0),
        (HTML_DOI, 70, 0),
        (FIGURE_DOI, 91, 0),
        ("10.1093/molehr/gaaf013", 48, 0),
        ("10.1093/nsr/nwae442", 34, 5),
    ],
)
def test_citation_popups_link_to_their_original_bibliography_entries(
    doi, singles, groups
):
    from collections import Counter

    from bs4 import BeautifulSoup

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import Link, walk_content
    from tests.support.replay import build_article_from_fixture as replay

    fixture = golden_corpus_fixture_for_doi(doi)
    page = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    article = article_from_payload(replay(fixture).to_dict())
    url = fixture.source_url
    refs = page.select(".ref-list .ref-content[data-id][id]")
    targets = {n["data-id"]: url + "#" + n["id"] for n in refs}
    assert len(refs) == len(targets) == len(article.references)
    expected = []
    rendered = []
    for link in page.select(".widget-ArticleFulltext a.xref-bibr[data-open]"):
        ids = tuple(link["data-open"].split())
        assert link["reveal-id"] == link["data-open"]
        assert all(key in targets for key in ids)
        destination = targets[ids[0]] if len(ids) == 1 else ""
        expected.append((ids, destination))
        if destination:
            rendered.append((" ".join(link.get_text().split()), destination))
    assert len(rendered) == singles and len(expected) == singles + groups

    fields = [s.segments for s in article.sections]
    fields.extend(s.rich_heading for s in article.sections)
    for obj in article.object_registry.objects.values():
        fields.extend(content for _, content in obj.content_fields())
    actual = Counter(
        (item.target_ids, item.destination)
        for field in fields
        for item in walk_content(field)
        if isinstance(item, Link) and targets.keys() & set(item.target_ids)
    )
    assert actual == Counter(expected)
    # A limited export still links to the original entry on the article page.
    md = article.to_ai_markdown(include_refs="none", max_tokens="full_text")
    pattern = r"\[([^\[\]\n]*)\]\((" + re.escape(url) + r"#ref-auto-[^)]+)\)"
    assert [
        (visible_markdown(m[1]), m[2]) for m in re.finditer(pattern, md)
    ] == rendered


def test_oxford_table_note_anchors_and_delivery_ranges(tmp_path):
    import json

    from bs4 import BeautifulSoup

    from paper_fetch.models.segments import segment_text
    from tests.support.replay import freeze_reading_artifacts

    fixture = golden_corpus_fixture_for_doi(FIGURE_DOI)
    source = fixture.raw_path.read_bytes()
    page = BeautifulSoup(source, "lxml")
    _, article = _direct_html(FIGURE_DOI, fixture.source_url, source)
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "all", root=tmp_path, operation="index"
    )
    assert not checks.issues
    body = files["body.md"]
    tables = [
        o for o in json.loads(files["objects.json"])["objects"] if o["kind"] == "table"
    ]
    originals = page.select(".widget-ArticleFulltext .table-wrap")
    assert len(tables) == len(originals) == 3
    for native, row, count, note_count in zip(
        originals, tables, (6, 7, 7), (6, 6, 7), strict=True
    ):
        table = article.object_registry.objects[row["object_id"]]
        assert table.section_id == row["section_id"] and len(table.parts) == 1
        foot = native.select_one(":scope > .table-wrap-foot")
        fields = foot.select("span.fn-label, p")
        expected = [" ".join(n.get_text().split()) for n in fields]
        assert [visible_markdown(segment_text(s)) for s in table.notes] == expected
        [grid] = [s for s in row["occurrences"] if s["role"] == "table_body"]
        [notes] = [s for s in row["occurrences"] if s["role"] == "note"]
        assert grid["end_byte"] <= notes["start_byte"]
        saved = body[notes["start_byte"] : notes["end_byte"]].decode()
        assert visible_markdown(saved) == " ".join(expected)
        anchors = {
            n["content-id"]: n.find_previous_sibling()["id"]
            for n in foot.select(".footnote[content-id]")
        }
        assert len(anchors) == len(foot.select(".footnote")) == note_count
        calls = native.select(".table-overflow table a[data-open]")
        assert len(calls) == count
        content = body[grid["start_byte"] : grid["end_byte"]].decode()
        assert re.findall(r"#(fn-tblfn\d+)\)", content) == [
            anchors[call["data-open"]] for call in calls
        ]


def test_nar_graphical_abstract_and_unassigned_author_notes(tmp_path):
    import hashlib
    import json

    from bs4 import BeautifulSoup

    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.source_snapshot import SourceSnapshotBundle
    from tests.support._paper_fetch_support import FixtureHtmlTransport
    from tests.support.replay import freeze_reading_artifacts
    from tests.support.verification.source_audit import audit_source

    doi = "10.1093/nar/gkae1110"
    provenance = golden_criteria_asset(doi, "acquisition/provenance.json")
    [capture] = json.loads(provenance.read_bytes())["records"]
    url = capture["final_url"]
    source = golden_criteria_asset(doi, capture["body_file"]).read_bytes()
    assert hashlib.sha256(source).hexdigest() == capture["sha256"]
    page = BeautifulSoup(source, "lxml")
    assert page.select_one('meta[name="citation_doi"]')["content"] == doi
    raw, article = _direct_html(doi, url, source)
    assert not audit_source(raw, article)["checks"]["issues"]
    metadata = {"doi": doi, "landing_page_url": url}
    saved = SourceSnapshotBundle.capture("oxfordacademic", doi, metadata, raw)
    assert saved.primary == source
    offline = FixtureHtmlTransport({})
    with RuntimeContext(env={}, transport=offline, artifact_mode="none") as context:
        client = OxfordAcademicClient(offline, {})
        payload = extract_source_payload(client, saved, context)
        replay = client.to_article_model(metadata, payload, context=context)
    assert not offline.calls
    assert article.to_ai_markdown(max_tokens="full_text") == replay.to_ai_markdown(
        max_tokens="full_text"
    )

    cards = page.select(".widget-ArticleTopInfo .wi-authors .info-card-author")
    people = article.metadata.author_records
    assert len(people) == len(cards) == 15
    assert len(article.metadata.affiliations) == 16
    assert sum(len(p.identifiers) for p in people) == 2
    for person, card in zip(people, cards, strict=True):
        assert len(person.affiliation_ids) == len(
            card.select(".info-card-affilitation .aff")
        )
        assert bool(person.corresponding) == bool(
            card.select_one(".info-author-correspondence")
        )
        assert not person.equal_contribution
    notes = page.select("#authorNotesSectionTitle ~ .footnote .footnote-content > p")
    contact, credit = [n.get_text(strip=True) for n in notes]
    [record] = article.metadata.contributions
    assert record.source_text == credit and not record.author_ids
    heading = next(
        h
        for h in page.select("h2.backsection-title")
        if h.get_text(strip=True) == "Funding"
    )
    funded = heading.find_next_sibling()
    conflict = funded.find_next_sibling()
    [funding] = article.metadata.funding
    assert page.select_one(funding.source_selector) is funded
    assert funding.source_text == funded.get_text(" ", strip=True)
    assert article.metadata.license_urls == [
        page.select_one(".license .license-p a")["href"]
    ]

    files, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "all", root=tmp_path, operation="index"
    )
    assert not checks.issues
    body = files["body.md"]
    rendered = body.decode()
    assert rendered.count(contact) == rendered.count(credit) == 1
    assert rendered.index(contact) < rendered.index(credit)
    assert visible_markdown(rendered).count(" ".join(conflict.get_text().split())) == 1
    sections = json.loads(files["sections.json"])["sections"]
    text, graphic = [s for s in sections if s["kind"] == "abstract"]
    assert text["heading"] == "Abstract" and not graphic["heading"]
    assert text["end_byte"] <= graphic["start_byte"]
    original = page.select_one("section.abstract.graphicalAbstract")
    label = original.select_one("figure figcaption .fig-label").get_text(strip=True)
    assert rendered.count("## Abstract\n") == rendered.count(label) == 1
    figures = [
        o for o in json.loads(files["objects.json"])["objects"] if o["kind"] == "figure"
    ]
    assert [f["region"] for f in figures] == ["abstract"] + ["body"] * 4
    assert figures[0]["section_id"] == graphic["section_id"]
    media, description = figures[0]["occurrences"]
    assert media["role"] == "inline_media" and description["role"] == "description"
    assert graphic["start_byte"] <= media["start_byte"] < media["end_byte"]
    assert media["end_byte"] <= description["start_byte"] < description["end_byte"]
    assert description["end_byte"] <= graphic["end_byte"]
    assert (
        visible_markdown(
            body[description["start_byte"] : description["end_byte"]].decode()
        )
        == label
    )

    # Only spacing can differ between the transcribed contact line and prose.
    [note] = article.metadata.author_notes
    original_text = note.source_text
    assert "\xa0" in original_text
    for altered in (
        " ".join(reversed(original_text.split())),
        original_text.split("\xa0")[0],
    ):
        note.source_text = altered
        assert any(
            issue["gate"] == "G4"
            and issue["code"] == "attribution_mismatch"
            and issue["target"] == "metadata.author_notes"
            for issue in audit_source(raw, article)["checks"]["issues"]
        )
    note.source_text = original_text

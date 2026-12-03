from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

from paper_fetch.providers import _iop_html
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.iop import IopClient
from paper_fetch.tracing import trace_event
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.support.replay import build_article_from_fixture, persisted_fixture_markdown

IOP_SAMPLE_DOI = "10.1088/1748-9326/ab7d02"
IOP_SAMPLE_LANDING = f"https://iopscience.iop.org/article/{IOP_SAMPLE_DOI}"
IOP_SAMPLE_TITLE = (
    "Quantifying the role of internal variability in the temperature we expect "
    "to observe in the coming decades"
)
IOP_TABLE_FORMULA_DOI = "10.1088/2058-9565/ac3460"
IOP_TABLE_FORMULA_LANDING = (
    f"https://iopscience.iop.org/article/{IOP_TABLE_FORMULA_DOI}"
)
IOP_TABLE_FORMULA_TITLE = "Quantum pattern recognition in photonic circuits"
IOP_PDF_FALLBACK_DOI = "10.1088/1748-9326/aa9f73"
IOP_CURRENT_SUPPLEMENTARY_DOI = "10.1088/2752-5295/ae2d89"
IOP_CURRENT_SUPPLEMENTARY_LANDING = (
    f"https://iopscience.iop.org/article/{IOP_CURRENT_SUPPLEMENTARY_DOI}"
)
IOP_TEST_SIGNED_SUPPLEMENTARY_URL = (
    "https://iop-supplements.example.test/path/erclae2d89supp1.docx"
    "?X-Amz-Signature=test"
)
REPO_ROOT = Path(__file__).resolve().parents[2]


def _golden_fixture_text(doi: str, filename: str) -> str:
    path = (
        REPO_ROOT
        / "tests"
        / "fixtures"
        / "golden_criteria"
        / doi.replace("/", "_")
        / filename
    )
    return path.read_text(encoding="utf-8", errors="ignore")


def _golden_fixture_bytes(doi: str, filename: str) -> bytes:
    path = (
        REPO_ROOT
        / "tests"
        / "fixtures"
        / "golden_criteria"
        / doi.replace("/", "_")
        / filename
    )
    return path.read_bytes()


def test_iop_real_article_replay_does_not_promote_figure_controls_or_qr_to_supplementary() -> (
    None
):
    html = _golden_fixture_text(IOP_SAMPLE_DOI, "original.html")

    assets = _iop_html.extract_scoped_html_assets(
        html,
        IOP_SAMPLE_LANDING,
        asset_profile="all",
    )
    index_urls = _iop_html.extract_supplementary_index_urls(
        html,
        IOP_SAMPLE_LANDING,
        doi=IOP_SAMPLE_DOI,
    )

    assert assets
    assert all(asset["kind"] == "figure" for asset in assets)
    assert index_urls == [f"{IOP_SAMPLE_LANDING}/data"]
    assert not any("wechat" in str(asset).lower() for asset in assets)


def test_iop_real_replay_covers_table_and_formula_purposes() -> None:
    html = _golden_fixture_text(IOP_TABLE_FORMULA_DOI, "original.html")
    client = IopClient(None, {})
    markdown, extraction = client.extract_markdown(
        html,
        IOP_TABLE_FORMULA_LANDING,
        metadata={
            "doi": IOP_TABLE_FORMULA_DOI,
            "title": IOP_TABLE_FORMULA_DOI,
        },
    )

    assert markdown.startswith(f"# {IOP_TABLE_FORMULA_TITLE}\n")
    assert f"# {IOP_TABLE_FORMULA_DOI}" not in markdown
    assert extraction["title"] == IOP_TABLE_FORMULA_TITLE
    assert extraction["availability_diagnostics"]["accepted"] is True

    raw_payload = RawFulltextPayload(
        provider="iop",
        content=replace(
            ProviderContent(
                route_kind="html",
                source_url=IOP_TABLE_FORMULA_LANDING,
                content_type="text/html",
                body=html.encode("utf-8"),
                markdown_text=markdown,
                diagnostics={
                    "extraction": extraction,
                    "availability_diagnostics": extraction.get(
                        "availability_diagnostics"
                    ),
                },
            ),
            source_url=IOP_TABLE_FORMULA_LANDING,
            content_type="text/html",
            body=html.encode("utf-8"),
            merged_metadata={
                "doi": IOP_TABLE_FORMULA_DOI,
                "title": IOP_TABLE_FORMULA_DOI,
            },
        ),
        trace=[trace_event("fulltext", "iop_html", "ok")],
    )
    article = client.to_article_model(
        {"doi": IOP_TABLE_FORMULA_DOI, "title": IOP_TABLE_FORMULA_DOI},
        raw_payload,
    )
    article_markdown = article.to_ai_markdown(
        include_refs="all",
        asset_profile="body",
        max_tokens="full_text",
    )
    assert f'title: "{IOP_TABLE_FORMULA_TITLE}"' in article_markdown
    assert f'title: "{IOP_TABLE_FORMULA_DOI}"' not in article_markdown
    assert f"# {IOP_TABLE_FORMULA_TITLE}" in article_markdown

    # markdown-review: purpose=table doi=10.1088/2058-9565/ac3460
    assert "Table 1" in markdown
    assert "| Mean" in markdown
    assert re.search(r"\*\*Table 1\.\*\*.*Fidelities achieved", markdown)
    assert "Article metrics" not in markdown

    # markdown-review: purpose=formula doi=10.1088/2058-9565/ac3460
    assert "$$" in markdown
    assert r"\begin{equation}" in markdown
    assert r"\vert {\psi }_{\text{in}}\rangle" in markdown
    assert r"initial state $\vert {\psi }_{\text{I}}\rangle" in markdown
    assert r"initial state \vert {\psi }_{\text{I}}\rangle" not in markdown
    assert "![Formula]" not in markdown
    assert "qstac3460eqn1.gif" not in markdown
    assert "Download PDF" not in markdown

    assets = _iop_html.extract_scoped_html_assets(
        html,
        IOP_TABLE_FORMULA_LANDING,
        asset_profile="body",
    )
    asset_urls = [asset.get("url", "") for asset in assets]
    assert [asset["kind"] for asset in assets] == ["figure", "figure"]
    assert all(asset.get("preview_accepted") is True for asset in assets)
    assert any("qstac3460f1_online.jpg" in url for url in asset_urls)
    assert any("qstac3460f2_online.jpg" in url for url in asset_urls)
    assert any(
        str(asset.get("full_size_url", "")).endswith("qstac3460f1_hr.jpg")
        for asset in assets
    )
    assert any(
        str(asset.get("full_size_url", "")).endswith("qstac3460f2_hr.jpg")
        for asset in assets
    )
    assert not any(
        "qstac3460eqn" in url or "qstac3460ieqn" in url for url in asset_urls
    )


def test_iop_real_pdf_fallback_fixture_records_iop_pdf_source() -> None:
    fixture = golden_corpus_fixture_for_doi(IOP_PDF_FALLBACK_DOI, historical=True)
    body = fixture.raw_path.read_bytes()
    markdown = persisted_fixture_markdown(fixture, build_article_from_fixture(fixture))

    assert body.startswith(b"%PDF")

    # markdown-review: purpose=pdf_fallback doi=10.1088/1748-9326/aa9f73
    assert 'source: "iop_pdf"' in markdown
    assert "## **Abstract**" in markdown
    assert "Radware Bot Manager" not in markdown
    assert "hCaptcha" not in markdown


def test_iop_archives_preserve_author_records_and_object_owners():
    from bs4 import BeautifulSoup

    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import iter_golden_corpus_fixtures
    from tests.support.scientific_content import scientific_text_key

    for fixture in iter_golden_corpus_fixtures():
        if fixture.provider != "iop" or fixture.raw_path.suffix != ".html":
            continue
        source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
        column = source.select_one("[itemprop=articleBody]")
        article = build_article_from_fixture(fixture)
        output = article.to_ai_markdown(
            include_refs="all", max_tokens="full_text", asset_profile="all"
        )
        assert output == article_from_payload(article.to_dict()).to_ai_markdown(
            include_refs="all", max_tokens="full_text", asset_profile="all"
        )
        cards = source.select("#nav-dropdown-authors dt.author-list__name")
        front = [s for s in article.sections if s.kind == "front_matter"]
        notices = source.select(".article-head > .linked-articles > p:has(a[href])")
        assert [
            source.select_one(section.source_selector)
            for section in front[: len(notices)]
        ] == notices
        front = front[len(notices) :]
        assert [s.heading for s in front] == [
            n.get_text(" ", strip=True) for n in cards
        ]
        for name, section in zip(cards, front, strict=True):
            details = name.find_next_sibling("dd")
            assert source.select_one(section.source_selector) is details
            for paragraph in details.select("p.mb-05"):
                assert scientific_text_key(
                    paragraph.get_text(" ", strip=True)
                ) in scientific_text_key(section.text)
            for link in details.select("a[href]"):
                assert str(link["href"]) in section.text
        figures = column.select('figure[data-toolbar-type="figure"]')
        tables = [
            owner
            for owner in column.select(".boxout[id]")
            if owner.select_one(":scope > table[data-toolbar-type=table]")
        ]
        assert [a.anchor_key for a in article.assets if a.kind == "figure"] == [
            f"#{n['id']}:image-1" for n in figures
        ]
        assert [a.anchor_key for a in article.assets if a.kind == "table"] == [
            f"#{n['id']}" for n in tables
        ]
        refs = [
            n
            for n in source.select("meta[name=citation_reference]")
            if str(n["content"]).strip()
        ]
        assert len(article.references) == len(refs)
        for node, reference in zip(refs, article.references, strict=True):
            fields = [
                part.strip().partition("=") for part in str(node["content"]).split(";")
            ]
            for key, _, value in fields:
                if key == "citation_title":
                    assert reference.title == value.strip()
                if key == "citation_author" and value.strip():
                    assert value.strip() in reference.raw
        for control in source.select(
            ".export-options, .zoom-tools, .figure-caption ~ .btn-multi-block, #references-wrapper .loading-icon"
        ):
            label = control.get_text(" ", strip=True)
            if label:
                assert label not in output


def test_captured_iop_supplementary_index_and_blocked_article_preserve_public_scope():
    import pytest
    from bs4 import BeautifulSoup

    from paper_fetch.extraction.html.signals import HtmlExtractionFailure

    index_path = (
        REPO_ROOT
        / "tests/fixtures/golden_criteria"
        / IOP_SAMPLE_DOI.replace("/", "_")
        / "acquisition/network-repair/supplementary-index.html"
    )
    source = index_path.read_text()
    anchor = BeautifulSoup(source, "lxml").select_one("#supplementarydata a#supp1")
    entries = _iop_html.extract_supplementary_data_assets(
        source, IOP_SAMPLE_LANDING + "/data", expected_doi=IOP_SAMPLE_DOI
    )
    assert [(a["anchor_key"], a["heading"], a["source_href"]) for a in entries] == [
        (anchor["id"], anchor.get_text(" ", strip=True), anchor["href"])
    ]

    doi = "10.1088/0034-4885/53/3/002"
    html = (
        REPO_ROOT / "tests/fixtures/block" / doi.replace("/", "_") / "raw.html"
    ).read_text()
    soup = BeautifulSoup(html, "lxml")
    assert soup.select_one("#wd-jnl-art-turn-away-panel")
    assert soup.select_one("[itemprop=articleBody]") is None
    with pytest.raises(HtmlExtractionFailure) as failure:
        IopClient(None, {}).extract_markdown(
            html, _iop_html.direct_article_url(doi), metadata={"doi": doi}
        )
    assert failure.value.partial_extraction is not None
    md, data = failure.value.partial_extraction
    assert data["availability_diagnostics"]["accepted"] is False
    assert "From simple micelles" in data["abstract_text"]
    assert "The computer you are using" not in md


def test_iop_research_list_in_references_named_section_stays_in_body(tmp_path):
    from bs4 import BeautifulSoup

    from tests.golden_corpus import build_article_from_fixture as replay_variant
    from tests.support.markdown_presentation import visible_markdown

    fixture = golden_corpus_fixture_for_doi(IOP_SAMPLE_DOI)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    listing = source.select_one(".wd-jnl-art-full-text ul.wd-inline-list")
    items = [
        item.get_text(" ", strip=True)
        for item in listing.find_all("li", recursive=False)
    ]
    assert len(items) > 1 and source.select_one("#references-wrapper .loading-icon")
    scope = source.new_tag(
        "section", attrs={"class": "references", "data-title": "References"}
    )
    listing.wrap(scope)
    heading = source.new_tag("h3", id="research-references")
    heading.string = "References"
    scope.insert(0, heading)
    path = tmp_path / "article.html"
    path.write_text(str(source))
    binding = dict(fixture.baseline_input, path=str(path))
    variant = replay_variant(
        replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
    )
    canonical = build_article_from_fixture(fixture)
    assert variant.references == canonical.references
    section = next(
        s for s in variant.sections if s.source_selector == "#research-references"
    )
    assert section.kind == "body"
    for refs in ("none", "all"):
        output = visible_markdown(
            variant.to_ai_markdown(include_refs=refs, max_tokens="full_text")
        )
        cursor = 0
        for item in items:
            # The source uses a separate span for the parenthesized list marker.
            wording = " ".join(re.sub(r"^\([a-z]\)\s*", "", item).split())
            assert output.count(wording) == 1
            cursor = output.index(wording, cursor) + len(wording)
        assert "Please wait… references are loading." not in output


def test_iop_header_correction_relation_precedes_the_article():
    from urllib.parse import urljoin

    from bs4 import BeautifulSoup

    from tests.support.markdown_presentation import visible_markdown

    fixture = golden_corpus_fixture_for_doi("10.1088/1748-9326/ab7d02")
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    notice = source.select_one("#page-content .article-head > .linked-articles > p")
    article = build_article_from_fixture(fixture)
    target = urljoin(fixture.source_url, notice.a["href"])
    (retained,) = [s for s in article.sections if target in s.text]
    assert (
        retained.kind == "front_matter"
        and source.select_one(retained.source_selector) is notice
    )
    assert visible_markdown(retained.text) == notice.get_text(" ", strip=True)
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert markdown.count(target) == 1
    assert markdown.index(target) < markdown.index("## Abstract")
    for control in source.select(".linked-articles--issue-nav a.linked-articles__btn"):
        assert control.get_text(" ", strip=True) not in markdown


def test_license_panel_retains_independent_notes_in_both_archives(tmp_path):
    from bs4 import BeautifulSoup

    from tests.golden_corpus import build_article_from_fixture as replay

    for doi in (IOP_SAMPLE_DOI, IOP_PDF_FALLBACK_DOI):
        fixture = golden_corpus_fixture_for_doi(doi)
        source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
        panels = source.select(".article-content > .wd-jnl-art-license")
        first = panels[0].select_one(".media-body > p")
        license_link = first.select_one("a.webref")
        last = panels[-1].select_one(".media-body")
        original = build_article_from_fixture(fixture)
        assert license_link.get_text(strip=True) not in original.to_ai_markdown(
            max_tokens="full_text"
        )

        note = source.new_tag("a", href="https://example.org/observation-terms")
        note.string = "The archived observations use a separate agreement."
        first.append(note)
        following = source.new_tag("p")
        following.string = "The authors retain the corresponding maps."
        last.append(following)
        path = tmp_path / "article.html"
        path.write_text(str(source))
        binding = dict(fixture.baseline_input, path=str(path))
        article = replay(
            replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
        )
        output = article.to_ai_markdown(max_tokens="full_text")
        for field in (note.string, following.string):
            assert output.count(field) == 1
            assert any(
                field in s.text for s in article.sections if s.kind == "back_matter"
            )
        assert output.index(note.string) < output.index(following.string)
        assert f"]({note['href']})" in output
        assert license_link.get_text(strip=True) not in output

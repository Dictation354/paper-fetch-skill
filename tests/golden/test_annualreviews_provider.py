from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from unittest import mock

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.html.signals import HtmlExtractionFailure
from paper_fetch.http import RequestFailure
from paper_fetch.providers._pdf_common import pdf_fetch_result_from_bytes
from paper_fetch.providers.annualreviews import AnnualreviewsClient
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.tracing import trace_event
from tests.block_fixtures import block_asset
from tests.golden_criteria import golden_criteria_asset, golden_criteria_sample_for_doi
from tests.support._atypon_browser_workflow_provider_support import (
    AssetTransport,
)
from tests.support._browser_workflow_deps import (
    browser_runtime_config,
    install_browser_workflow_deps,
)
from tests.support.captured_images import download_captured_images
from tests.support.markdown_presentation import visible_markdown
from tests.support.silverchair import build_html_payload, html_inventory

HTML_DOI = "10.1146/annurev-control-030123-013355"
REFERENCES_DOI = "10.1146/annurev-environ-102511-084654"
PDF_FALLBACK_DOI = "10.1146/annurev-med-120811-171056"
FORMULA_DOI = "10.1146/annurev-neuro-062111-150343"
SUPPLEMENTARY_DOI = "10.1146/annurev-neuro-062111-150343"
HTML_SOURCE_URL = f"https://www.annualreviews.org/content/journals/{HTML_DOI}"
EMPTY_SHELL_DOI = "10.1146/annurev.pp.19.060168.001235"


def _fixture_source_url(doi: str) -> str:
    sample = golden_criteria_sample_for_doi(doi)
    return str(sample.get("source_url") or sample.get("landing_url") or "")


def _render_markdown_for_fixture(doi: str, *, asset_profile="none") -> str:
    if doi == PDF_FALLBACK_DOI:
        pdf_path = golden_criteria_asset(doi, "original.pdf")
        pdf_result = pdf_fetch_result_from_bytes(
            artifact_dir=None,
            source_url=_fixture_source_url(doi),
            final_url=_fixture_source_url(doi),
            pdf_bytes=pdf_path.read_bytes(),
        )
        return pdf_result.markdown_text

    html = golden_criteria_asset(doi, "original.html").read_text(
        encoding="utf-8",
        errors="ignore",
    )
    client = AnnualreviewsClient(None, {})
    metadata = {"doi": doi, "title": ""}
    payload = build_html_payload(client, html, _fixture_source_url(doi), metadata)
    return client.to_article_model(metadata, payload).to_ai_markdown(
        include_refs="all", max_tokens="full_text", asset_profile=asset_profile
    )


def test_pdf_fallback_contract_uses_pdf_magic_and_annualreviews_pdf_source() -> None:
    # route-contract: pdf_fallback annualreviews_pdf application/pdf PDF magic bytes reject HTML wrapper not a PDF text/html
    body = golden_criteria_asset(PDF_FALLBACK_DOI, "original.pdf").read_bytes()
    raw_payload = RawFulltextPayload(
        provider="annualreviews",
        content=ProviderContent(
            route_kind="pdf_fallback",
            source_url=f"https://www.annualreviews.org/doi/pdf/{PDF_FALLBACK_DOI}",
            content_type="application/pdf",
            body=body,
            markdown_text="# Annual Reviews PDF\n\nBody text",
        ),
        trace=[trace_event("fulltext", "annualreviews_pdf_fallback", "ok")],
    )

    assert body.startswith(b"%PDF")
    assert (
        AnnualreviewsClient(None, {}).article_source_for_payload(raw_payload)
        == "annualreviews_pdf"
    )


def test_markdown_contract_structure_fixture() -> None:
    # markdown-review: purpose=structure doi=10.1146/annurev-control-030123-013355
    markdown = _render_markdown_for_fixture(HTML_DOI)
    assert "## Abstract" in markdown
    assert "## References" in markdown
    assert re.search(r"(?m)^1\. Shah D, Yang B, Kriegman S", markdown)
    assert not re.search(r"(?m)^- Shah D, Yang B, Kriegman S", markdown)
    assert "Article metrics loading..." not in markdown
    assert "Download as PowerPoint" not in markdown


def test_section_divider_titles_keep_source_case_and_order():
    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import build_article_from_fixture

    fixture = golden_corpus_fixture_for_doi(HTML_DOI)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    titles = [
        title.get_text(" ", strip=True)
        for title in source.select(
            "#itemFullTextId .sectionDivider > .tl-main-part.title"
        )
        if title.get_text(" ", strip=True).casefold()
        in {
            "summary points",
            "future issues",
            "disclosure statement",
            "acknowledgments",
        }
    ]
    assert len(titles) == 4
    article = build_article_from_fixture(fixture)
    assert [
        section.heading for section in article.sections if section.heading in titles
    ] == titles
    markdown = article.to_ai_markdown(max_tokens="full_text")
    assert [
        line[3:]
        for line in markdown.splitlines()
        if line.startswith("## ") and line[3:] in titles
    ] == titles


def test_markdown_contract_table_fixture() -> None:
    # markdown-review: purpose=table doi=10.1146/annurev-control-030123-013355
    markdown = _render_markdown_for_fixture(HTML_DOI)
    assert visible_markdown("**Table 1**") in visible_markdown(markdown)
    assert visible_markdown("**Table 2**") in visible_markdown(markdown)
    assert (
        visible_markdown(
            "| Reference | Soft, rigid, or hybrid?<sup>a</sup> | DOFs for SC<sup>b</sup> | "
            "Open-loop control<sup>c</sup> | Closed-loop control<sup>d</sup> |"
        )
    ) in visible_markdown(markdown)
    assert visible_markdown(
        "| Hwang et al. (31)<sup>e</sup> | Hybrid | 1 | Shape and gait<sup>f</sup> | NA |"
    ) in visible_markdown(markdown)
    assert "Reference\nSoft, rigid, or hybrid?" not in markdown
    assert "Download as PowerPoint" not in markdown
    assert "Article metrics loading..." not in markdown


def test_neuroscience_fixture_preserves_text_and_ion_formatting() -> None:
    # Original neuroscience HTML is text/format evidence, not a numbered equation.
    markdown = _render_markdown_for_fixture(FORMULA_DOI)
    assert (
        "The NMDA spike as a hallmark of electrogenesis in thin dendrites." in markdown
    )
    assert "I-V curve" in markdown
    assert "g<sub>max</sub>" in markdown
    assert "Na<sup>+</sup>" in markdown
    assert "Download as PowerPoint" not in markdown
    assert "Article metrics loading..." not in markdown


def test_markdown_contract_supplementary_fixture() -> None:
    from urllib.parse import urljoin

    # markdown-review: purpose=supplementary doi=10.1146/annurev-neuro-062111-150343
    markdown = _render_markdown_for_fixture(SUPPLEMENTARY_DOI)
    assert "Supplemental Figure 1" in markdown
    assert "Supplemental Videos 1\u20134" in markdown
    original = BeautifulSoup(
        golden_criteria_asset(SUPPLEMENTARY_DOI, "original.html").read_bytes(), "lxml"
    )
    records = original.select("#abstract_content .metaDataBlock__Item > a[href]")
    assert len(records) == 4
    with_supplements = _render_markdown_for_fixture(
        SUPPLEMENTARY_DOI, asset_profile="all"
    )
    offset = 0
    for link in records:
        href = urljoin(_fixture_source_url(SUPPLEMENTARY_DOI), link["href"])
        assert href not in markdown
        assert with_supplements.count(href) == 1
        title = " ".join(link.get_text().split())
        offset = with_supplements.index(f"[{title}]({href})", offset) + len(title)
    assert "Download as PowerPoint" not in markdown
    assert "Article metrics loading..." not in markdown


def test_markdown_contract_figure_fixture() -> None:
    # markdown-review: purpose=figure doi=10.1146/annurev-control-030123-013355
    markdown = _render_markdown_for_fixture(HTML_DOI)
    assert "Figure" in markdown
    assert "Download as PowerPoint" not in markdown
    assert "Article metrics loading..." not in markdown
    assert re.search(r"(?:!\[Figure|\*\*Figure|Figure\s+\d+)", markdown)


def test_markdown_contract_references_fixture() -> None:
    # markdown-review: purpose=references doi=10.1146/annurev-environ-102511-084654
    markdown = _render_markdown_for_fixture(REFERENCES_DOI)
    assert "## References" in markdown
    assert re.search(r"(?m)^1\. Gladwell M\. 2000\.", markdown)
    assert re.search(r"(?m)^2\. Grodzins M\. 1957\.", markdown)
    assert "Gladwell M. 1. 2000" not in markdown
    assert not re.search(r"(?m)^- Gladwell M\.", markdown)
    assert "Reference" in markdown
    assert "Google Scholar" not in markdown
    assert "Related Articles from Annual Reviews" not in markdown


def test_markdown_contract_pdf_fallback_fixture() -> None:
    # markdown-review: purpose=pdf_fallback doi=10.1146/annurev-med-120811-171056
    markdown = _render_markdown_for_fixture(PDF_FALLBACK_DOI)
    from tests.support.replay import PDF_MARKDOWN

    assert markdown == PDF_MARKDOWN


def test_extracts_authors_references_and_body_figure_assets() -> None:
    html = golden_criteria_asset(HTML_DOI, "original.html").read_text(
        encoding="utf-8",
        errors="ignore",
    )
    markdown, extraction = AnnualreviewsClient(None, {}).extract_markdown(
        html,
        HTML_SOURCE_URL,
        metadata={"doi": HTML_DOI, "title": ""},
    )

    assert extraction["extracted_authors"] == [
        "Stephanie J. Woodman",
        "Rebecca Kramer-Bottiglio",
    ]
    assert len(extraction["references"]) >= 100
    assert len(extraction["extracted_assets"]) >= 5
    assert "![Figure" in markdown


def test_article_model_uses_extracted_html_title_instead_of_doi_placeholder() -> None:
    html = golden_criteria_asset(HTML_DOI, "original.html").read_text(
        encoding="utf-8",
        errors="ignore",
    )
    client = AnnualreviewsClient(None, {})
    metadata = {"doi": HTML_DOI, "title": HTML_DOI, "authors": []}
    raw_payload = build_html_payload(client, html, HTML_SOURCE_URL, metadata)
    article = client.to_article_model(metadata, raw_payload)
    rendered = article.to_ai_markdown(
        include_refs="all",
        asset_profile="body",
        max_tokens="full_text",
    )

    title = (
        "Stretchable Shape Sensing and Computation for General Shape-Changing Robots"
    )
    assert article.metadata.title == title
    assert f'title: "{title}"' in rendered
    assert f"# {title}" in rendered
    assert f"## {title}" not in rendered


def test_golden_replay_rewrites_downloaded_figure_assets_to_local_paths(
    tmp_path,
) -> None:
    html = golden_criteria_asset(HTML_DOI, "original.html").read_text()
    client = AnnualreviewsClient(None, {})
    metadata = {"doi": HTML_DOI}
    raw = build_html_payload(client, html, HTML_SOURCE_URL, metadata)
    assets = client.inventory_for_profile(raw.content, "body")
    figures = [a for a in assets if a["kind"] == "figure"]
    assert len(figures) == 5
    downloaded = download_captured_images(HTML_DOI, figures, tmp_path)
    article = client.to_article_model(metadata, raw, downloaded_assets=downloaded)
    rendered = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )
    for asset in downloaded:
        assert Path(asset["path"]).is_file()
        assert rendered.count(f"]({asset['path']})") == 1
        assert f"]({asset['url']})" not in rendered


def test_supplementary_fixture_discovers_five_official_files_and_filters_scope():
    html = golden_criteria_asset(SUPPLEMENTARY_DOI, "original.html").read_text()
    source_url = _fixture_source_url(SUPPLEMENTARY_DOI)
    soup = BeautifulSoup(html, "lxml")
    section = soup.select_one("#supplementary_data")
    original = section.select_one("a[href]")
    import copy

    section.append(copy.copy(original))
    for href in (
        original["href"].replace(SUPPLEMENTARY_DOI, "10.1146/wrong-doi"),
        "https://evil.test" + original["href"],
        original["href"].replace(".pdf?", ".ppt?"),
        "/content/journals/multimedia/" + SUPPLEMENTARY_DOI,
    ):
        link = copy.copy(original)
        link["href"] = href
        section.append(link)
    outside = copy.copy(original)
    outside["href"] = outside["href"].replace("supmat.pdf", "outside.pdf")
    soup.body.append(outside)
    assets = html_inventory(
        AnnualreviewsClient(None, {}), str(soup), source_url, asset_profile="all"
    )
    supplements = [a for a in assets if a["kind"] == "supplementary"]
    assert len(supplements) == 5
    assert len({a["url"] for a in supplements}) == 5
    assert sum(".pdf?" in a["url"] for a in supplements) == 1
    assert sum(".mpg?" in a["url"] for a in supplements) == 4
    assert supplements[1]["heading"] == "Supplemental Video 1"
    assert "subthreshold" in supplements[1]["caption"]
    for profile in ("body", "none"):
        assert not [
            a
            for a in html_inventory(
                AnnualreviewsClient(None, {}),
                str(soup),
                source_url,
                asset_profile=profile,
            )
            if a["kind"] == "supplementary"
        ]


@pytest.mark.parametrize("failed_index", [None, 2])
def test_supplementary_files_download_and_render_with_partial_failures(
    tmp_path, failed_index
):
    html = golden_criteria_asset(SUPPLEMENTARY_DOI, "original.html").read_text()
    source_url = _fixture_source_url(SUPPLEMENTARY_DOI)
    # Keep the real supplementary region; body image downloading has separate coverage.
    soup = BeautifulSoup(html, "lxml")
    for image in soup.select("img"):
        image.decompose()
    html = str(soup)
    assets = html_inventory(
        AnnualreviewsClient(None, {}), html, source_url, asset_profile="all"
    )
    supplements = [a for a in assets if a["kind"] == "supplementary"]
    assert len(supplements) == 5
    responses = {}
    for index, asset in enumerate(supplements):
        url = asset["url"]
        responses[("GET", url)] = (
            RequestFailure(404, "Missing supplement", url=url)
            if index == failed_index
            else {
                "status_code": 200,
                "headers": {
                    "content-type": "application/pdf" if index == 0 else "video/mpeg"
                },
                "body": b"%PDF-1.7 supplemental PDF"
                if index == 0
                else b"\x00\x00\x01\xba" + b"video" * 30,
                "url": url,
            }
        )

    def click_response(url, _asset):
        response = responses[("GET", url)]
        return None if isinstance(response, RequestFailure) else response

    click_fetcher = mock.Mock(side_effect=click_response, requires_caller_thread=True)
    click_fetcher.failure_for.side_effect = lambda url: {
        "reason": "missing_supplement",
        "status": 404,
        "source_url": url,
        "click_page_url": source_url,
    }
    file_builder = mock.Mock(return_value=click_fetcher)
    transport = AssetTransport(responses)
    client = AnnualreviewsClient(transport=transport, env={})
    install_browser_workflow_deps(
        client,
        load_runtime_config=mock.Mock(
            return_value=browser_runtime_config(
                str(tmp_path), "annualreviews", SUPPLEMENTARY_DOI
            )
        ),
        ensure_runtime_ready=mock.Mock(),
        image_fetcher_factory=mock.Mock(return_value=None),
        file_fetcher_factory=file_builder,
    )
    raw = build_html_payload(client, html, source_url, {"doi": SUPPLEMENTARY_DOI})
    result = client.download_related_assets(
        SUPPLEMENTARY_DOI,
        {"doi": SUPPLEMENTARY_DOI},
        raw,
        tmp_path,
        asset_profile="all",
    )
    assert (
        file_builder.call_args.kwargs["browser_options"].file_fetch_mode
        == "direct_then_click"
    )
    assert click_fetcher.call_count == len(supplements)
    assert not transport.calls
    assert len(result["assets"]) == (5 if failed_index is None else 4)
    assert len(result["asset_failures"]) == int(failed_index is not None)
    if failed_index is not None:
        assert (
            result["asset_failures"][0]["source_url"]
            == supplements[failed_index]["url"]
        )
    article = client.to_article_model(
        {"doi": SUPPLEMENTARY_DOI},
        raw,
        downloaded_assets=result["assets"],
        asset_failures=result["asset_failures"],
    )
    rendered = article.to_ai_markdown(asset_profile="all", max_tokens="full_text")
    for downloaded in result["assets"]:
        path = Path(downloaded["path"])
        assert path.read_bytes() == responses[("GET", downloaded["source_url"])]["body"]
        matching = [
            a
            for a in article.assets
            if a.kind == "supplementary" and a.path == str(path)
        ]
        assert len(matching) == 1
        assert str(path) in rendered
    transport.calls.clear()
    for profile in ("body", "none"):
        scoped = client.download_related_assets(
            SUPPLEMENTARY_DOI,
            {"doi": SUPPLEMENTARY_DOI},
            raw,
            tmp_path,
            asset_profile=profile,
        )
        assert not scoped["assets"]
    assert not transport.calls


def test_real_numbered_equation_images_preserve_identity_and_position() -> None:
    # m0001/m0002 in sec2-1; the GIFs were visually reviewed, see reviewed-equations.json.
    doi = "10.1146/annurev-control-090419-075625"
    markdown = _render_markdown_for_fixture(doi)
    base = "https://www.annualreviews.org/docserver/ahah/fulltext/control/3/1/"
    for label, asset in (("1.", "eq-075625-001.gif"), ("2.", "eq-075625-007.gif")):
        marker = f"![Formula]({base}{asset})"
        assert f"**{label}**\n\n{marker}" in markdown
        assert markdown.count(marker) == 1
    assert (
        markdown.index("We formulate the system dynamics in discrete time as")
        < markdown.index("eq-075625-001.gif")
        < markdown.index("is the system state")
    )
    assert (
        markdown.index("eq-075625-001.gif")
        < markdown.index("eq-075625-007.gif")
        < markdown.index("where the expected value is taken")
    )
    import hashlib
    import json

    source = json.loads(golden_criteria_asset(doi, "source.json").read_text())
    for name, record in source["assets"].items():
        # source.json describes the retained original capture, not the newer
        # canonical full-page entity selected by the manifest.
        role = "historical-original.html" if name == "original.html" else name
        assert (
            hashlib.sha256(golden_criteria_asset(doi, role).read_bytes()).hexdigest()
            == record["sha256"]
        )


def test_real_empty_shell_does_not_promote_page_chrome_to_fulltext() -> None:
    html = block_asset(EMPTY_SHELL_DOI, "raw.html").read_text(
        encoding="utf-8", errors="ignore"
    )
    source_url = f"https://www.annualreviews.org/content/journals/{EMPTY_SHELL_DOI}"

    soup = BeautifulSoup(html, "lxml")
    assert soup.select_one("#html_fulltext .itemFullTextLoading") is not None
    assert soup.select_one("#itemFullTextId") is None
    try:
        AnnualreviewsClient(None, {}).extract_markdown(
            html,
            source_url,
            metadata={"doi": EMPTY_SHELL_DOI},
        )
    except HtmlExtractionFailure as exc:
        assert exc.reason == "insufficient_body"
        assert exc.partial_extraction is None
    else:
        raise AssertionError("Annual Reviews empty shell was accepted as full text")


def test_same_language_abstract_preview_needs_a_matching_source_copy(tmp_path):
    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import (
        build_article_from_fixture,
        golden_corpus_fixture_for_doi,
    )
    from tests.support.replay import build_article_from_fixture as replay

    fixture = golden_corpus_fixture_for_doi(HTML_DOI)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    preview = source.select_one("#abstract_content .articleabstract .description > p")
    embedded = source.select_one(".article-abstract > p")
    assert preview == embedded
    wording = " ".join(embedded.get_text(" ", strip=True).split())

    def render(article):
        return visible_markdown(
            article.to_ai_markdown(include_refs="none", max_tokens="full_text")
        )

    assert render(replay(fixture)).count(wording) == 1
    preview.string = "Shape sensing is the subject of the publisher’s shorter abstract."
    path = tmp_path / "article.html"
    path.write_text(str(source))
    binding = dict(fixture.baseline_input, path=str(path))
    model = build_article_from_fixture(
        replace(fixture, sample=dict(fixture.sample, baseline_input=binding))
    )
    article = article_from_payload(model.to_dict())
    output = render(article)
    assert output.count(preview.string) == output.count(wording) == 1
    assert output.index(preview.string) < output.index(wording)
    assert [s.text for s in article.sections if s.kind == "abstract"] == [
        preview.string,
        wording,
    ]


def _review_delivery(client, metadata, raw, tmp_path):
    from paper_fetch.models.codec import article_from_payload
    from tests.support.replay import freeze_reading_artifacts
    from tests.support.verification.source_audit import audit_source

    original = client.to_article_model(metadata, raw)
    article = article_from_payload(json.loads(original.to_json()))
    assert original.sections == article.sections
    assert original.metadata.contributions == article.metadata.contributions
    assert original.metadata.license_urls == article.metadata.license_urls
    assert original.metadata.relations == article.metadata.relations
    assert not audit_source(raw.content, article)["checks"]["issues"]
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "all", root=tmp_path, operation="index"
    )
    assert not checks.issues and not checks.publication.issues
    return article, files


def _original_review(doi, tmp_path):
    url = _fixture_source_url(doi)
    html = golden_criteria_asset(doi, "acquisition/original.html").read_text()
    source = BeautifulSoup(html, "lxml")
    client = AnnualreviewsClient(None, {})
    metadata = {"doi": doi, "landing_page_url": url}
    raw = build_html_payload(client, html, url, metadata)
    article, files = _review_delivery(client, metadata, raw, tmp_path)
    return source, article, files


@pytest.mark.parametrize(
    "doi, count",
    [
        ("10.1146/annurev-neuro-112723-024516", 12),
        ("10.1146/annurev-control-062322-100607", 31),
    ],
)
def test_numbered_subsections_keep_one_separator_in_model_and_index(
    tmp_path, doi, count
):
    source, article, files = _original_review(doi, tmp_path)
    numbered = source.select(
        "#html-body span.label + :is(.tl-lowest-section, .tl-third-level-section)"
    )
    assert len(numbered) == count
    rows = {s["section_id"]: s for s in json.loads(files["sections.json"])["sections"]}
    for node in numbered:
        label = node.find_previous_sibling().get_text()
        assert label[-1].isspace()
        expected = label.rstrip() + " " + node.get_text()
        (section,) = [s for s in article.sections if s.heading == expected]
        assert source.select_one(section.source_selector) is node
        row = rows[section.section_id]
        assert section.rendered_heading == row["title"] == row["heading"] == expected
        block = files["body.md"][row["start_byte"] : row["end_byte"]]
        level = 3 if "tl-lowest-section" in node["class"] else 4
        assert block.decode().splitlines()[0] == "#" * level + " " + expected


def test_article_license_precedes_unassigned_equal_contribution(tmp_path):
    source, article, files = _original_review(
        "10.1146/annurev-control-062322-100607", tmp_path
    )
    notice, empty, note = source.select(
        "#html-body .article-title-and-authors > .author-footnote > p"
    )
    assert not empty.get_text(strip=True)
    badge = empty.select_one("span.capture-id > img.inline-formula")
    logo = "/docserver/ahah/fulltext/control/6/1/combined_OA_CC_logo_XML.png"
    assert badge["src"].split("?")[0] == logo
    assert all(logo.encode() not in files[name] for name in ("body.md", "objects.json"))
    assert "This work is licensed under a" in notice.get_text()
    assert notice.a["href"] == "http://creativecommons.org/licenses/by/4.0/"
    assert article.metadata.license_urls == [notice.a["href"]]
    assert note.select_one(".fn-label + sup").get_text(strip=True) == "*"
    authors = source.select("li.item-meta-data__author a.nonDisambigAuthorLink")
    markers = [a.find_next_sibling("sup").get_text(strip=True) for a in authors]
    assert markers == ["1"] * 7
    assert "*" not in source.select_one(".article-title-and-authors .flat.authors").text
    equal, statement = article.metadata.contributions
    assert equal.role == "equal_contribution" and not equal.author_ids
    assert source.select_one(equal.source_selector) is note
    assert equal.source_text == note.get_text(" ", strip=True)
    assert all(a.equal_contribution is None for a in article.metadata.author_records)
    assert statement.role == "contribution" and not statement.author_ids
    body = files["body.md"]
    sections = json.loads(files["sections.json"])["sections"]
    front = [
        body[span["start_byte"] : span["end_byte"]].decode()
        for row in sections
        if row["kind"] == "front_matter"
        for span in row["content_ranges"]
    ]
    visible = visible_markdown("\n".join(front))
    grant = " ".join(notice.get_text().split())
    declaration = " ".join(note.get_text().split())
    assert visible.count(grant) == visible.count(declaration) == 1
    assert visible.index(grant) < visible.index(declaration)
    assert body.decode().count(notice.a["href"]) == 1


def test_erratum_card_and_author_contribution_links_use_the_original_page(tmp_path):
    from urllib.parse import urljoin

    from tests.support.verification.source_audit import audit_source

    doi = "10.1146/annurev-environ-120920-100056"
    html = golden_criteria_asset(doi, "acquisition/original.html").read_text()
    source = BeautifulSoup(html, "lxml")
    url = source.select_one('meta[property="og:url"]')["content"]
    client = AnnualreviewsClient(None, {})
    metadata = {"doi": doi}
    raw = build_html_payload(client, html, url, metadata)
    article, files = _review_delivery(client, metadata, raw, tmp_path)

    card = source.select_one("#abstract_content .metaDataBlock__Item")
    title, blurb, anchor = card.find_all(recursive=False)
    assert title.get_text(strip=True) == "Erratum"
    (relation,) = article.metadata.relations
    assert relation["kind"] == "erratum"
    assert relation["doi"] == anchor["href"].removeprefix("/content/journals/")
    assert source.select_one(relation["source"]) is anchor
    target = urljoin(url, anchor["href"])
    link = f"[{anchor.get_text(strip=True)}]({target})"
    rows = json.loads(files["sections.json"])["sections"]
    (notice,) = [row for row in rows if row["title"] == "Erratum"]
    assert notice["kind"] == "front_matter" and notice["parent_id"] is None
    assert source.select_one(notice["source_selector"]) is title
    body = files["body.md"]
    block = body[notice["start_byte"] : notice["end_byte"]].decode()
    assert block.index(blurb.get_text(strip=True)) < block.index(link)
    assert body.decode().count(target) == 1
    assert (
        article.to_ai_markdown(max_tokens="full_text", asset_profile="body").count(link)
        == 1
    )

    (statement,) = article.metadata.contributions
    paragraph = source.select_one(statement.source_selector)
    fragments = [a["href"] for a in paragraph.select(".xref > a[href]")]
    assert fragments == ["#f1", "#f2", "#f3", "#f4", "#f5", "#t3"]
    assert statement.links == [urljoin(url, ref) for ref in fragments]
    statement.links.reverse()
    assert "attribution_mismatch" in {
        issue["code"]
        for issue in audit_source(raw.content, article)["checks"]["issues"]
    }


def test_review_binds_explicit_contributions_and_keeps_figure_credit_local(tmp_path):
    source, article, files = _original_review(
        "10.1146/annurev-neuro-112723-024516", tmp_path
    )

    names = source.select("li.item-meta-data__author a.nonDisambigAuthorLink")
    assert [n.find_next_sibling("sup").get_text(strip=True) for n in names] == [
        "1,2,*",
        "1,2,*",
        "1,2",
    ]
    authors = article.metadata.author_records
    assert [a.display_name for a in authors] == [a.get_text(strip=True) for a in names]
    units = article.metadata.affiliations
    assert [unit.source_label for unit in units] == ["1", "2"]
    assert all(
        a.affiliation_ids == [unit.affiliation_id for unit in units] for a in authors
    )
    assert [a.equal_contribution for a in authors] == [True, True, None]
    note = source.select_one(".article-title-and-authors .author-footnote > p")
    statement = next(
        section.p
        for section in source.select("#article-level-0-back > .articleSection")
        if section.select_one(".sectionDivider .title").get_text(strip=True)
        == "author contributions"
    )
    equal, contributions = article.metadata.contributions
    assert equal.role == "equal_contribution" and equal.author_ids == [
        a.author_id for a in authors[:2]
    ]
    assert contributions.role == "contribution" and not contributions.author_ids
    body = files["body.md"]
    sections = json.loads(files["sections.json"])["sections"]
    for node, record, kind in (
        (note, equal, "front_matter"),
        (statement, contributions, "back_matter"),
    ):
        assert source.select_one(record.source_selector) is node
        assert record.source_text == node.get_text(" ", strip=True)
        wording = " ".join(node.get_text().split())
        assert visible_markdown(body.decode()).count(wording) == 1
        (owner,) = [
            s
            for s in sections
            if s["kind"] == kind
            and wording
            in visible_markdown(body[s["start_byte"] : s["end_byte"]].decode())
        ]
        if node is statement:
            assert owner["title"] == "author contributions"

    license_text = source.select_one(
        ".item-meta-data__article .article-licence-description"
    )
    assert (
        "Creative Commons Attribution 4.0 International License"
        in license_text.get_text()
    )
    assert not license_text.select("a[href]") and not article.metadata.license_urls
    (credit,) = source.select(".figure .caption a[href*='creativecommons.org']")
    assert credit.get_text(strip=True) == "CC BY-SA 3.0"
    objects = json.loads(files["objects.json"])["objects"]
    first, second = [obj for obj in objects if obj["kind"] == "figure"]
    assert (
        credit["href"] not in first["caption"] and credit["href"] in second["caption"]
    )
    assert body.decode().count(credit["href"]) == 1
    assert len([obj for obj in objects if obj["kind"] == "table"]) == 1
    assert len(article.references) == len(source.select("#html-body li.refbody")) == 156


@pytest.mark.parametrize(
    "doi,positions",
    [(SUPPLEMENTARY_DOI, [2, 7, 9, 13, 15]), (PDF_FALLBACK_DOI, [2])],
)
def test_original_file_tabs_share_anchors_and_fields_with_independent_index(
    tmp_path, doi, positions
):
    from urllib.parse import urljoin

    from paper_fetch.providers.browser_runtime.types import BrowserFetchedHtml
    from paper_fetch.providers.supplementary import (
        attached_supplementary,
        fetch_provider_supplementary,
    )
    from paper_fetch.runtime import RuntimeContext
    from tests.golden_corpus import golden_corpus_fixture_for_doi

    fixture = golden_corpus_fixture_for_doi(doi)
    html = fixture.raw_path.read_text()
    source = BeautifulSoup(html, "lxml")
    url = source.select_one('meta[property="og:url"]')["content"]
    assert (
        url
        == fixture.source_url
        == "https://www.annualreviews.org/content/journals/" + doi
    )
    metadata = {"doi": doi, "landing_page_url": url}
    client = AnnualreviewsClient(None, {})
    response = BrowserFetchedHtml(url, url, html, 200, {}, None, "", {})
    deps = install_browser_workflow_deps(
        client,
        load_runtime_config=mock.Mock(
            return_value=browser_runtime_config(str(tmp_path), "annualreviews", doi)
        ),
        ensure_runtime_ready=mock.Mock(),
        fetch_html_with_browser=mock.Mock(return_value=response),
    )
    raw = build_html_payload(client, html, url, metadata)
    article, files = _review_delivery(client, metadata, raw, tmp_path)
    with RuntimeContext(env={}, asset_profile="none") as context:
        attached = attached_supplementary(client, doi, metadata, raw, None, context)
        separate, _ = fetch_provider_supplementary(
            client, doi, metadata, None, context=context
        )
    deps.fetch_html_with_browser.assert_called_once()
    assert attached.discovery_complete and separate.discovery_complete
    assert attached.identity_verified and separate.identity_verified

    paragraphs = source.select("#supplementary_data_contents li > p")
    files_in_source = [paragraphs[n - 1] for n in positions]
    objects = json.loads(files["objects.json"])["objects"]
    attachments = [obj for obj in objects if obj["kind"] == "attachment"]
    body = files["body.md"]
    cursor = 0
    for para, obj, first, second in zip(
        files_in_source, attachments, attached.assets, separate.assets, strict=True
    ):
        (link,) = para.select('a[href^="/deliver/fulltext/"]')
        href = urljoin(url, link["href"])
        heading = (para.find("b") or link).get_text(" ", strip=True)
        caption = " ".join(para.get_text(" ", strip=True).split())
        assert first["object_id"] == second["object_id"] == obj["object_id"]
        assert obj["region"] == "supplementary"
        assert article.object_registry.objects[obj["object_id"]].label == heading
        for asset in (first, second):
            assert asset["heading"] == heading and asset["caption"] == caption
            assert asset["url"] == href and asset["source_href"] == link["href"]
            assert source.select_one(asset["source_control_selector"]) is link
        (location,) = [o for o in obj["occurrences"] if o["role"] == "attachment"]
        assert location["start_byte"] >= cursor
        cursor = location["end_byte"]
        span = body[location["start_byte"] : cursor].decode()
        assert href in span and body.decode().count(href) == 1

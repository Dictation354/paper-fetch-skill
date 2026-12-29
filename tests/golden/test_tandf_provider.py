from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin
from zipfile import ZipFile

import pytest
from bs4 import BeautifulSoup, NavigableString, Tag

from paper_fetch.models.codec import article_from_payload
from paper_fetch.models.schema import FetchEnvelope
from paper_fetch.providers import _tandf_dom, _tandf_html
from paper_fetch.providers._pdf_common import pdf_fetch_result_from_bytes
from paper_fetch.providers._registry import browser_page_policy
from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
from paper_fetch.providers.tandf import TandfClient
from paper_fetch.runtime import RuntimeContext
from paper_fetch.tracing import trace_event
from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance
from tests.support._paper_fetch_support import RecordingTransport, http_response
from tests.support.markdown_presentation import visible_markdown
from tests.support.test_evidence import evidence_cache as cache

STRUCTURE_DOI = "10.1080/15481603.2026.2667034"
TABLE_DOI = "10.1080/10942912.2019.1597882"
FORMULA_DOI = "10.1080/08839514.2024.2375110"
MULTILINGUAL_DOI = "10.1080/19455224.2025.2547671"
REPO_ROOT = Path(__file__).resolve().parents[2]


def _fixture_path(doi: str, filename: str = "original.html") -> Path:
    return (
        REPO_ROOT
        / "tests"
        / "fixtures"
        / "golden_criteria"
        / doi.replace("/", "_", 1)
        / filename
    )


@cache
def _extract_fixture(doi: str) -> tuple[str, dict]:
    source_url = f"https://www.tandfonline.com/doi/full/{doi}"
    html_text = _fixture_path(doi).read_text(encoding="utf-8")
    return TandfClient(None, {}).extract_markdown(
        html_text,
        source_url,
        metadata={"doi": doi},
    )


@cache
def _render_article_markdown(doi: str) -> str:
    source_url = f"https://www.tandfonline.com/doi/full/{doi}"
    html_text = _fixture_path(doi).read_text(encoding="utf-8")
    metadata = {
        "doi": doi,
        "authors": [],
        "references": [],
        "fulltext_links": [],
        "landing_page_url": source_url,
    }
    markdown, extraction = TandfClient(None, {}).extract_markdown(
        html_text,
        source_url,
        metadata=metadata,
    )
    payload = RawFulltextPayload(
        provider="tandf",
        content=ProviderContent(
            route_kind="html",
            source_url=source_url,
            content_type="text/html",
            body=html_text.encode("utf-8"),
            markdown_text=markdown,
            diagnostics={
                "extraction": extraction,
                "availability_diagnostics": extraction["availability_diagnostics"],
            },
        ),
        trace=[trace_event("fulltext", "tandf_html", "ok")],
    )
    article = TandfClient(None, {}).to_article_model(metadata, payload)
    return article.to_ai_markdown(include_refs="all", max_tokens="full_text")


def test_tandf_article_assets_keep_body_figures_and_scope_supplement() -> None:
    html_text = _fixture_path(STRUCTURE_DOI).read_text(encoding="utf-8")
    source_url = f"https://www.tandfonline.com/doi/full/{STRUCTURE_DOI}"
    body_html, supplementary_html = TandfClient.extract_asset_html_scopes(
        html_text, source_url
    )
    extractor = browser_page_policy("tandf").scoped_asset_extractor
    assert extractor is not None

    body_assets = extractor(
        body_html,
        source_url,
        asset_profile="body",
        supplementary_html_text=supplementary_html,
    )
    all_assets = extractor(
        body_html,
        source_url,
        asset_profile="all",
        supplementary_html_text=supplementary_html,
    )

    figures = [asset for asset in body_assets if asset["kind"] == "figure"]
    assert len(figures) == 9
    assert all(asset.get("preview_accepted") == "true" for asset in figures)
    assert all(asset.get("full_size_url") != asset["preview_url"] for asset in figures)
    assert all(
        "official_full_size_not_exposed" not in asset.get("provenance", [])
        for asset in figures
    )
    assert figures[0]["full_size_url"] == (
        "https://www.tandfonline.com/cms/asset/2330a6f2-d28c-421f-bbdd-f618a6fd564c/"
        "tgrs_a_2667034_f0001_c.jpg"
    )
    assert any("_f0006_c.jpg" in asset["preview_url"] for asset in figures)
    assert not [asset for asset in body_assets if asset["kind"] == "supplementary"]
    supplementary = [asset for asset in all_assets if asset["kind"] == "supplementary"]
    assert len(supplementary) == 1
    assert supplementary[0]["heading"] == "supplementary materials round2"
    assert supplementary[0]["caption"] == "supplementary materials round2."
    assert "preview_accepted" not in supplementary[0]
    assert supplementary[0]["url"].startswith(
        "https://www.tandfonline.com/action/downloadSupplement?"
    )
    assert supplementary[0]["url"].endswith("tgrs_a_2667034_sm1980.docx")
    assert supplementary[0]["filename_hint"] == "tgrs_a_2667034_sm1980.docx"


def test_markdown_contract_structure_fixture() -> None:
    # markdown-review: purpose=structure doi=10.1080/15481603.2026.2667034
    markdown, extraction = _extract_fixture(STRUCTURE_DOI)

    assert visible_markdown("## Abstract") in visible_markdown(markdown)
    assert visible_markdown("## 1. Introduction") in visible_markdown(markdown)
    assert visible_markdown(
        "### 4.1 Modeling approaches and comparative performance"
    ) in visible_markdown(markdown)
    assert visible_markdown(
        "a 95.1% improvement over traditional Poisson regression"
    ) in visible_markdown(markdown)
    assert re.search(
        r"(?m)^\|\s*Variable abbreviation\s*\|\s*Description\s*\|", markdown
    )
    assert re.search(
        r"(?m)^\|\s*D\\_LST\s*\|\s*Current weekly daytime maximum LST \(°C\)",
        markdown,
    )
    assert visible_markdown("Sexes / Both sexes") in visible_markdown(markdown)
    assert visible_markdown("4340.046") in visible_markdown(markdown)
    # Original listgroup paragraphs retain both italic X and scientific scripts.
    assert visible_markdown("*X*<sup>2</sup>*D_LST_AT2") in visible_markdown(markdown)
    assert visible_markdown("*X*<sup>3</sup>*D_LST_AT3") in visible_markdown(markdown)
    assert visible_markdown("R<sup>2</sup>generally") in visible_markdown(markdown)
    assert visible_markdown("R<sup>2</sup>(below 0.30)") in visible_markdown(markdown)
    assert visible_markdown("### Funding") in visible_markdown(markdown)
    assert visible_markdown(
        "National Natural Science Foundation of China"
    ) in visible_markdown(markdown)
    assert "Download Citation" not in markdown
    assert "Article Metrics" not in markdown
    assert visible_markdown("## Article highlights") in visible_markdown(markdown)
    assert "Citation" not in markdown
    assert "()" not in markdown
    assert visible_markdown("(Figure 1a)") in visible_markdown(markdown)
    assert extraction["availability_diagnostics"]["accepted"] is True


def test_markdown_contract_table_fixture() -> None:
    # markdown-review: purpose=table doi=10.1080/10942912.2019.1597882
    markdown, _ = _extract_fixture(TABLE_DOI)

    assert "**Table 1.**" in markdown
    assert "| Materials used | Sample tube (µL) | Control tube (µL) |" in markdown
    assert "| Total volume" in markdown
    assert re.search(r"\| Compounds\s+\| AChE / IC<sub>50</sub> \(nM\)", markdown)
    assert "AChE / r<sup>2</sup>" in markdown
    assert "α-Amylase<sup>a</sup> / IC<sub>50</sub> (nM)" in markdown
    assert "α-Glycosidase / K<sub>i</sub> (nM)" in markdown
    assert "Ki values could not be determined for α-amylase enzyme." in markdown
    assert "determined as µM levels, which taken from literatures" in markdown
    assert (
        "Tacrine was used as a positive control for acetylcholinesterase (AChE) enzyme."
        in markdown
    )
    assert "- Compounds: IC50 (nM); AChE: r2" not in markdown
    assert "Google Scholar" not in markdown
    assert "Display Table" not in markdown
    assert "Citation" not in markdown
    assert re.search(r"(?m)^\|.+\|$", markdown)


def test_markdown_contract_formula_fixture() -> None:
    # markdown-review: purpose=formula doi=10.1080/08839514.2024.2375110
    markdown, _ = _extract_fixture(FORMULA_DOI)

    assert "## Introduction" in markdown
    assert "[Formula unavailable]" not in markdown
    assert "![Formula](//:0)" not in markdown
    assert "MathJax Logo" not in markdown
    assert "Citation" not in markdown
    assert re.search(r"(?s)\$\$.+?\$\$|\\\(.+?\\\)", markdown)
    assert re.search(
        r"(?s)\\begin\{(?:p)?matrix\}.{0,200}"
        r"\{?0\.88\}?\^\{0\.37\}.{0,100}\{?0\.82\}?\^\{0\.21\}",
        markdown,
    )
    assert "Θ˜(ℏ˜ 1)=" not in markdown
    assert "A D 2 N˜ 2=" not in markdown
    assert "(0.24)}0.76" in markdown
    assert "(0.30)}0.85" in markdown
    assert "0.2415.(2) Score matrix" not in markdown
    assert "(2) Score matrix" in markdown


def test_tandf_formula_containers_preserve_source_mathml_and_punctuation() -> None:
    soup = BeautifulSoup(
        _fixture_path(FORMULA_DOI).read_text(encoding="utf-8"),
        _tandf_html.choose_parser(),
    )
    container = soup.select_one(".hlFld-Fulltext")
    complex_inline = [
        node
        for node in container.select(".NLM_disp-formula.inline-formula")
        if node.find("mtable") is not None
    ]

    def expression_and_tail(node):
        following = node.next_sibling
        while isinstance(following, Tag) and "NLM_disp-formula-image" in following.get(
            "class", ()
        ):
            following = following.next_sibling
        return str(node.math), str(following) if isinstance(
            following, NavigableString
        ) else ""

    originals = [expression_and_tail(node) for node in complex_inline]
    assert len(originals) == 11
    _tandf_dom.tandf_before_block_normalization(container)
    assert all("disp-formula" in node["class"] for node in complex_inline)
    assert [expression_and_tail(node) for node in complex_inline] == originals


def test_markdown_contract_figure_fixture() -> None:
    # markdown-review: purpose=figure doi=10.1080/15481603.2026.2667034
    markdown, _ = _extract_fixture(STRUCTURE_DOI)

    assert "Figure 1" in markdown
    assert re.search(
        r"!\[Figure 1\]\(https://www\.tandfonline\.com/cms/asset/", markdown
    )
    assert "Open figure viewer" not in markdown
    assert "View large" not in markdown
    assert "Article Metrics" not in markdown

    baseline = _fixture_path(STRUCTURE_DOI, "extracted.md").read_text(encoding="utf-8")
    local_links = re.findall(
        r"!\[Figure \d+\]\(((?:body_assets|acquisition)/[^)]+)\)",
        baseline,
    )
    assert len(local_links) == 9
    assert "![Figure 1](https://www.tandfonline.com/" not in baseline
    for relative_path in local_links:
        asset_path = _fixture_path(STRUCTURE_DOI, "extracted.md").parent / relative_path
        assert asset_path.is_file()
        assert asset_path.stat().st_size > 100_000


def test_markdown_contract_supplementary_fixture() -> None:
    # markdown-review: purpose=supplementary doi=10.1080/15481603.2026.2667034
    markdown, _ = _extract_fixture(STRUCTURE_DOI)

    source = BeautifulSoup(_fixture_path(STRUCTURE_DOI).read_bytes(), "lxml")
    headings = [
        h
        for h in source.select("h2,h3")
        if h.get_text(strip=True).casefold() == "supplemental material"
    ]
    assert len(headings) == markdown.count("## Supplemental material") == 2
    assert "Supplemental data for this article can be accessed" in markdown
    assert "Download Citation" not in markdown
    assert "Article Metrics" not in markdown


@pytest.mark.parametrize(
    "repeated_control", [False, True], ids=["archive", "shared-url"]
)
def test_tandf_downloads_merge_by_original_supplement_control(
    monkeypatch, tmp_path, repeated_control
):
    url = f"https://www.tandfonline.com/doi/full/{STRUCTURE_DOI}"
    html = _fixture_path(STRUCTURE_DOI).read_text(encoding="utf-8")
    source = BeautifulSoup(html, "lxml")
    region = "#supplemental-material-section"
    selector = f"{region} > div:nth-of-type(2) > a:nth-of-type(1)"
    control = source.select_one(selector)
    assert control is source.select_one(
        f'{region} a[href^="/action/downloadSupplement"]'
    )
    supplement_url = urljoin(url, control["href"])
    filename = "tgrs_a_2667034_sm1980.docx"
    expected = [(selector, "supplementary materials round2")]
    if repeated_control:
        box = deepcopy(control.parent)
        box.find(["h3", "h4"], recursive=False).string = "Second source control"
        control.parent.insert_after(box)
        expected.append(
            (
                f"{region} > div:nth-of-type(3) > a:nth-of-type(1)",
                "Second source control",
            )
        )
        html = str(source)

    # The archived HTML is the identity oracle. The download response is a
    # minimal DOCX stand-in, paired with the article's archived figure bytes.
    document = BytesIO()
    with ZipFile(document, "w") as package:
        package.writestr("word/document.xml", "<document/>")
    responses = {
        ("GET", supplement_url): http_response(
            supplement_url,
            document.getvalue(),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
    }
    _, extraction = _extract_fixture(STRUCTURE_DOI)
    for figure in extraction["extracted_assets"]:
        if figure["kind"] == "figure":
            figure_url = figure["full_size_url"]
            body = _fixture_path(
                STRUCTURE_DOI, f"body_assets/{figure_url.rsplit('/', 1)[-1]}"
            ).read_bytes()
            responses["GET", figure_url] = http_response(figure_url, body, "image/jpeg")
    transport = RecordingTransport(responses)
    client = TandfClient(transport, {})
    monkeypatch.setattr(client, "_direct_http_asset_mode", lambda _: True)
    payload = RawFulltextPayload(
        provider="tandf",
        content=ProviderContent(
            route_kind="html",
            route_name="browser_html",
            source_url=url,
            content_type="text/html",
            body=html.encode(),
        ),
        trace=[trace_event("fulltext", "tandf_html", "ok")],
    )
    monkeypatch.setattr(client, "fetch_raw_fulltext", lambda *a, **kw: payload)
    with RuntimeContext(env={}, transport=transport, download_dir=tmp_path) as context:
        result = client.fetch_result(
            STRUCTURE_DOI,
            {"doi": STRUCTURE_DOI, "landing_page_url": url},
            tmp_path,
            asset_profile="all",
            context=context,
        )

    article = article_from_payload(result.article.to_dict())
    assert article is not None
    supplements = [asset for asset in article.assets if asset.kind == "supplementary"]
    assert [(asset.anchor_key, asset.heading) for asset in supplements] == expected
    expected_filenames = {filename}
    if repeated_control:
        expected_filenames.add("tgrs_a_2667034_sm1980_2.docx")
    assert {Path(asset.path).name for asset in supplements} == expected_filenames
    for asset in supplements:
        assert asset.source_href == supplement_url
        assert asset.caption == "supplementary materials round2."
        assert Path(asset.path).read_bytes() == document.getvalue()
    assert not article.quality.asset_failures
    markdown = article.to_ai_markdown(
        asset_profile="all", include_refs="all", max_tokens="full_text"
    )
    if not repeated_control:
        assert supplement_url not in markdown
    for path in {asset.path for asset in supplements}:
        assert f"]({path})" in markdown
    acceptance = evaluate_fetch_acceptance(
        FetchEnvelope(
            doi=STRUCTURE_DOI,
            source=article.source,
            article=article,
            markdown=markdown,
            trace=article.trace,
        ),
        asset_profile="all",
        expected_doi=STRUCTURE_DOI,
    )
    assert acceptance.asset.status == "complete", acceptance.asset
    assert acceptance.asset.local == acceptance.asset.discovered == 9 + len(expected)


def test_markdown_contract_references_fixture() -> None:
    # markdown-review: purpose=references doi=10.1080/15481603.2026.2667034
    markdown = _render_article_markdown(STRUCTURE_DOI)

    assert "## References (103 total, showing 103)" in markdown
    assert "1. Aldrich, C. 2020." in markdown
    assert "Google Scholar" not in markdown
    assert "Article Metrics" not in markdown


def test_markdown_contract_pdf_fallback_fixture() -> None:
    # markdown-review: purpose=pdf_fallback doi=10.1080/15481603.2026.2667034
    pdf_path = _fixture_path(STRUCTURE_DOI, "original.pdf")
    source_url = f"https://www.tandfonline.com/doi/pdf/{STRUCTURE_DOI}"
    result = pdf_fetch_result_from_bytes(
        artifact_dir=None,
        source_url=source_url,
        final_url=source_url,
        pdf_bytes=pdf_path.read_bytes(),
    )

    assert "Quantifying cumulative heat effects" in result.markdown_text
    assert "Just a moment" not in result.markdown_text
    assert "Access Denied" not in result.markdown_text


def test_tandf_multilingual_fixture_is_authentic_and_keeps_parallel_abstracts() -> None:
    markdown, extraction = _extract_fixture(MULTILINGUAL_DOI)

    assert visible_markdown(
        "The affective turn and the management of conservation"
    ) in visible_markdown(markdown)
    assert "Learning analytics summaries across two languages" not in markdown
    assert [section["heading"] for section in extraction["abstract_sections"]] == [
        "Abstract",
        "Resumen",
        "الملخص",
        "Resumo",
        "摘要",
    ]
    assert "Footnote" not in markdown
    assert re.search(r"care\s*1", visible_markdown(markdown))
    assert visible_markdown("‘networks of care’3") in visible_markdown(markdown)
    assert visible_markdown("was also cited by the majority") in visible_markdown(
        markdown
    )
    repeated = "They are people who also contribute to the senior leadership of their institutions."
    # The publisher repeats this sentence in one visible paragraph. Removing
    # editorial repetition is not interface cleanup.
    assert _fixture_path(MULTILINGUAL_DOI).read_text().count(repeated) == 2
    assert markdown.count(repeated) == 2
    assert visible_markdown("## Conclusion") in visible_markdown(markdown)
    assert visible_markdown("### Acknowledgements") in visible_markdown(markdown)
    assert visible_markdown("## Additional information") in visible_markdown(markdown)
    assert visible_markdown("### Notes on contributors") in visible_markdown(markdown)
    assert visible_markdown("#### Pip Laurenson") in visible_markdown(markdown)
    assert visible_markdown("is Professor of Conservation, UCL") in visible_markdown(
        markdown
    )

    rendered = _render_article_markdown(MULTILINGUAL_DOI)
    assert visible_markdown("### Acknowledgements") in visible_markdown(rendered)
    assert visible_markdown("### Notes on contributors") in visible_markdown(rendered)
    assert visible_markdown("#### Pip Laurenson") in visible_markdown(rendered)
    assert visible_markdown("I would like to thank Jill Sterrett") in visible_markdown(
        rendered
    )
    assert "## References" not in rendered
    assert "## Notes" in rendered
    soup = BeautifulSoup(_fixture_path(MULTILINGUAL_DOI).read_text(), "lxml")
    assert len(soup.select("#inline_frontnotes + .summation-section > [id^=FN]")) == 87
    assert visible_markdown(
        "1 The first quotation in the abstract comes from"
    ) in visible_markdown(rendered)


@pytest.mark.parametrize(
    "doi,identifier",
    [
        ("10.1080/10942912.2019.1597882", "e_1_3_1_10_1:ISI"),
        ("10.1080/17538947.2022.2137254", "e_1_3_3_26_1:ISI"),
    ],
)
def test_original_isi_linkout_is_not_a_cited_work_doi(doi, identifier):
    from urllib.parse import unquote

    from bs4 import BeautifulSoup

    from tests.golden_criteria import golden_criteria_asset

    raw = golden_criteria_asset(doi, "original.html").read_text()
    soup = BeautifulSoup(raw, "lxml")
    nodes = soup.select("ul.references.numeric-ordered-list > li")
    _, extraction = TandfClient(None, {}).extract_markdown(
        raw, f"https://www.tandfonline.com/doi/full/{doi}", metadata={"doi": doi}
    )
    references = extraction["references"]
    assert len(nodes) == len(references)
    found = []
    for node, reference in zip(nodes, references, strict=True):
        if any(identifier in unquote(a["href"]) for a in node.select("a[href]")):
            found.append(reference)
    assert len(found) == 1
    assert found[0]["doi"] is None


@pytest.mark.parametrize("doi", [STRUCTURE_DOI, MULTILINGUAL_DOI])
def test_parallel_titles_captions_keywords_and_notes_match_original_after_roundtrip(
    doi,
):
    from paper_fetch.models.codec import article_from_payload
    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import (
        build_article_from_fixture,
        persisted_fixture_markdown,
    )

    fixture = golden_corpus_fixture_for_doi(doi)
    soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    cached = article_from_payload(build_article_from_fixture(fixture).to_dict())
    assert cached
    markdown = persisted_fixture_markdown(fixture, cached)
    visible = visible_markdown(markdown)
    assert cached.metadata.keywords == [
        a.get_text(strip=True) for a in soup.select(".hlFld-KeywordText a.kwd-btn")
    ]
    assert [
        (s.heading, s.language) for s in cached.sections if s.kind == "abstract"
    ] == [
        (
            a.find(["h2", "h3"]).get_text(strip=True),
            a.get("lang") or soup.html.get("lang"),
        )
        for a in soup.select(".hlFld-Abstract")
    ]
    for source in soup.select(".long-desc-content, .NLM_trans-title-group > h1"):
        assert visible.count(visible_markdown(source.get_text(" ", strip=True))) == 1
    if doi == STRUCTURE_DOI:
        assert len(soup.select(".long-desc-content")) == 9
        assert "Show detailed figure description" not in markdown
        for button in soup.select(
            "button.ref.show-table-fig-ref[data-popup-event-type=fig]"
        ):
            image = soup.select_one(
                f'.figureView a.thumbnail[data-id="{button["data-id"]}"] img[id]'
            )
            assert (
                f"[{button.get_text(strip=True)}]({fixture.source_url}#{image['id']})"
                in markdown
            )
    else:
        expected = [
            h.get_text(strip=True) for h in soup.select(".NLM_trans-title-group > h1")
        ]
        assert len(expected) == 4
        assert [
            visible_markdown(s.text)
            for s in cached.sections
            if s.kind == "front_matter" and s.language
        ] == expected
        notes = soup.select("#inline_frontnotes + .summation-section > div")
        assert len(notes) == 87
        section = next(s for s in cached.sections if s.heading == "Notes")
        assert section.kind == "back_matter"
        remaining = visible_markdown(section.text)
        for note in notes:
            # Word boundaries can meet an italic span or a link in this layout.
            key = "".join(visible_markdown(note.get_text()).split())
            remaining = "".join(remaining.split())
            start = remaining.find(key)
            assert start >= 0, note["id"]
            remaining = remaining[start + len(key) :]


def test_hydrated_table_keeps_additional_popup_caption_note(tmp_path):
    import json

    from tests.golden_corpus import (
        build_article_from_fixture,
        golden_corpus_fixture_for_doi,
    )

    fixture = golden_corpus_fixture_for_doi(TABLE_DOI)
    soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    table = soup.select_one(".tableView")
    caption = table.select_one(".captionText").get_text(" ", strip=True)
    viewer = next(
        s for s in soup.find_all("script") if "tandf.tfviewerdata" in (s.string or "")
    )
    _, value = viewer.string.split("tandf.tfviewerdata", 1)
    data, end = json.JSONDecoder().raw_decode(value.lstrip(" ="))
    first = data["tables"][0]
    fragment = BeautifulSoup(first["content"], "lxml")
    assert (
        fragment.caption.select_one(".captionText").get_text(" ", strip=True) == caption
    )
    note = soup.new_tag("p")
    note.string = "Samples were assayed in duplicate."
    fragment.caption.append(note)
    first["content"] = str(fragment.body)
    viewer.string = (
        "tandf.tfviewerdata = " + json.dumps(data) + value.lstrip(" =")[end:]
    )
    path = tmp_path / "original.html"
    path.write_text(str(soup))
    sample = dict(
        fixture.sample, baseline_input=dict(fixture.baseline_input, path=str(path))
    )
    article = build_article_from_fixture(replace(fixture, sample=sample))
    markdown = article.to_ai_markdown(asset_profile="all", max_tokens="full_text")
    (section,) = (s for s in article.sections if note.string in s.text)
    text = visible_markdown(section.text)
    assert section.kind == "body"
    assert text.count(caption) == 1 and text.index(caption) < text.index(note.string)
    assert markdown.count(note.string) == 1


@pytest.mark.parametrize(
    ("doi", "scope", "expected_count"),
    [(FORMULA_DOI, "td", 6), (TABLE_DOI, ".NLM_table-wrap-foot p", 2)],
)
def test_embedded_table_citations_keep_source_record_targets(
    doi, scope, expected_count
):
    import json

    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.replay import build_article_from_fixture

    fixture = golden_corpus_fixture_for_doi(doi)
    soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    script = next(
        node.string
        for node in soup.find_all("script")
        if "tandf.tfviewerdata" in (node.string or "")
    )
    payload, _ = json.JSONDecoder().raw_decode(
        script.split("tandf.tfviewerdata", 1)[1].lstrip(" =")
    )
    article = build_article_from_fixture(fixture)
    markdown = article.to_ai_markdown(
        max_tokens="full_text", asset_profile="all", include_refs="none"
    )
    count = 0
    for entry in payload["tables"]:
        popup = BeautifulSoup(entry["content"], "lxml")
        for label in popup.select(".ref-lnk .off-screen"):
            label.decompose()
        for cell in popup.select(scope):
            anchors = cell.select("a[data-label=reference][data-rid]")
            if not anchors:
                continue
            visible = cell.get_text(" ", strip=True)
            for anchor in anchors:
                target = anchor["data-rid"]
                assert soup.find(id=target)
                link = f"[{anchor.get_text(strip=True)}]({fixture.source_url}#{target})"
                assert any(
                    link in line
                    and re.sub(r"\W", "", visible)
                    in re.sub(r"\W", "", visible_markdown(line))
                    for line in markdown.splitlines()
                )
                count += 1
    assert count == expected_count


def test_large_viewer_table_delivers_all_rows_and_columns_in_order(tmp_path):
    """Constructed boundary variant of the archived T&F table viewer."""
    import json

    from tests.golden_corpus import (
        build_article_from_fixture,
        golden_corpus_fixture_for_doi,
    )

    fixture = golden_corpus_fixture_for_doi(TABLE_DOI)
    soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    viewer = next(
        s for s in soup.find_all("script") if "tandf.tfviewerdata" in (s.string or "")
    )
    _, value = viewer.string.split("tandf.tfviewerdata", 1)
    data, end = json.JSONDecoder().raw_decode(value.lstrip(" ="))
    rows = [f"Sample{i:04d}" for i in range(1001)]
    columns = [f"Result{i:03d}" for i in range(101)]
    content = "".join(
        f"<tr><td>{label}</td><td>{'data ' * 400}</td></tr>" for label in rows
    )
    content += "<tr>" + "".join(f"<td>{label}</td>" for label in columns) + "</tr>"
    data["tables"][0]["content"] = "<table>" + content + "</table>"
    viewer.string = (
        "tandf.tfviewerdata = " + json.dumps(data) + value.lstrip(" =")[end:]
    )
    path = tmp_path / "original.html"
    path.write_text(str(soup))
    sample = dict(
        fixture.sample, baseline_input=dict(fixture.baseline_input, path=str(path))
    )
    article = build_article_from_fixture(replace(fixture, sample=sample))
    markdown = article.to_ai_markdown(asset_profile="all", max_tokens="full_text")
    for text in ("\n".join(s.text for s in article.sections), markdown):
        assert re.findall(r"Sample\d{4}|Result\d{3}", text) == rows + columns

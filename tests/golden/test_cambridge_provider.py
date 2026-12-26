"""Replay Cambridge's article response and the browser DOM after hydration."""

import json
from time import monotonic
from unittest.mock import Mock

import pytest
from bs4 import BeautifulSoup

from paper_fetch.models.codec import article_from_payload
from paper_fetch.providers.browser_runtime.types import (
    BrowserFetchedHtml,
    BrowserRuntimeConfig,
)
from paper_fetch.providers.cambridge import PROVIDER_BUNDLE, CambridgeClient
from tests.golden_criteria import golden_criteria_asset, golden_criteria_sample_for_doi
from tests.support._browser_workflow_deps import browser_workflow_deps
from tests.support.scientific_content import preserve_dom_scripts, scientific_text_key

JFM = "10.1017/jfm.2024.1175"
LANGUAGE = "10.1017/s030500092400045x"


def _replay(doi, tmp_path):
    sample = golden_criteria_sample_for_doi(doi)
    url = sample["source_url"]
    raw = golden_criteria_asset(doi, "original.html").read_bytes()
    original = BeautifulSoup(raw, "lxml")
    html = raw.decode()
    if doi == JFM:
        html = golden_criteria_asset(doi, "acquisition/browser.dom.html").read_text()
        assert not BeautifulSoup(html, "lxml").select_one(".NLM .tex-math")
        response = Mock(url=url)
        page = Mock()
        response.request.frame = page.main_frame
        response.body.return_value = raw
        html = PROVIDER_BUNDLE.browser_page_policy.restore_document(
            html,
            response=response,
            page=page,
            source_url=url,
            doi=doi,
            deadline=monotonic() + 20,
        )
    fetched = BrowserFetchedHtml(
        source_url=url,
        final_url=url,
        html=html,
        response_status=200,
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
            fetch_html_with_browser=Mock(return_value=fetched),
            fetch_pdf_with_browser=Mock(
                side_effect=AssertionError("Unexpected PDF fallback")
            ),
        ),
    )
    article = client.fetch_result(
        doi, {"doi": doi, "landing_page_url": url}, None, asset_profile="all"
    ).article
    assert article.quality.has_fulltext and article.source == "cambridge_html"
    assert article.acquisition.route == "browser_html"
    assert (
        article.metadata.title
        == original.select_one("meta[name=citation_title]")["content"]
    )
    assert article.metadata.authors == [
        node["content"] for node in original.select("meta[name=citation_author]")
    ]
    restored = article_from_payload(json.loads(article.to_json()))
    markdown = restored.to_ai_markdown(
        include_refs="all", max_tokens="full_text", asset_profile="all"
    )
    assert markdown == article.to_ai_markdown(
        include_refs="all", max_tokens="full_text", asset_profile="all"
    )
    return original, restored, markdown


@pytest.mark.parametrize("doi", [JFM, LANGUAGE])
def test_article_sections_paragraphs_references_and_assets(doi, tmp_path):
    original, article, markdown = _replay(doi, tmp_path)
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
            assert expected in markdown.lower()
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
        assert "Scott Conn* [ORCID](https://orcid.org/0000-0003-1404-0196)" in markdown
        assert all(s.kind == "back_matter" for s in sections[-5:])
        assert article.references[2].doi == "10.1029/jc084ic04p01836"
        assert "![Formula]" not in markdown and "[Formula unavailable]" not in markdown
        equations = original.select(".NLM div.disp-formula")
        assert markdown.count(r"\tag{") == len(equations) == 83
        at = 0
        for equation in equations:
            label = equation.select_one(".label").get_text(strip=True)[1:-1]
            tag = rf"\tag{{{label}}}"
            at = markdown.index(tag, at) + len(tag)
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
        assert table_section.text.index("![Table 3]") < table_section.text.index(
            "p<0.001"
        )
        link = original.select_one("#supplementary-materials-tab a[download]")
        (supplement,) = [a for a in article.assets if a.kind == "supplementary"]
        assert supplement.original_url == link["href"]
        assert supplement.heading == original.select_one(
            ".materials-table__row__title"
        ).get_text(strip=True)

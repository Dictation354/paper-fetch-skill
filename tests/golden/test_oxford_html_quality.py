"""Replay the captured warming article and existing Oxford HTML samples."""

import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.image_payloads import image_dimensions_from_bytes
from paper_fetch.providers import _oxfordacademic_html
from paper_fetch.providers.oxfordacademic import OxfordAcademicClient
from paper_fetch.quality.assets import build_asset_quality_summary
from tests.golden_criteria import golden_criteria_asset, golden_criteria_sample_for_doi
from tests.paths import FIXTURE_DIR
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
from tests.support.markdown_presentation import visible_markdown
from tests.support.oxford_html import (
    build_oxford_html_article,
    build_oxford_html_payload,
)
from tests.support.verified_source_inputs import inspect_original


def _assert_nwae442_inventory(article, soup, markdown):
    figures = [asset for asset in article.assets if asset.kind == "figure"]
    (supplement,) = [asset for asset in article.assets if asset.kind == "supplementary"]
    assert len(figures) == len(soup.select(".fig-section")) == markdown.count("![") == 6
    assert len(article.assets) == len(figures) + 1
    (link,) = soup.select(".widget-ArticleDataSupplements .dataSuppLink a[href]")
    original, public = urlsplit(link["href"]), urlsplit(supplement.original_url)
    assert public._replace(query="") == original._replace(query="")
    assert parse_qsl(public.query) == [
        pair
        for pair in parse_qsl(original.query)
        if pair[0] not in {"Signature", "Key-Pair-Id"}
    ]
    assert not supplement.path


def test_nwae442_source_and_final_markdown_contract():
    folder = FIXTURE_DIR / "golden_criteria/_scenarios/oxford_nwae442"
    source = json.loads((folder / "source.json").read_text())
    body = (folder / source["file"]).read_bytes()
    assert hashlib.sha256(body).hexdigest() == source["sha256"]
    assert len(body) == source["size"]
    assert (
        inspect_original(body, source["provider"], source["doi"], source["source_url"])[
            "identity"
        ]
        == "matched"
    )
    html = body.decode()
    soup = BeautifulSoup(html, "lxml")
    article = build_oxford_html_article(html, source["source_url"], source["doi"])
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert article.quality.has_fulltext
    assert article.doi == source["doi"]
    assert "CO<sub>2</sub>-increasing scenario" in markdown
    for noise in (
        "Split View",
        "Select Format",
        "OpenURL Placeholder",
        "Share Icon",
        "PDF\n",
        "citationLinks",
        "<!--",
    ):
        assert noise not in markdown
    captions = re.findall(r"(?m)^\*\*Figure (\d)\.\*\*\n\n(.+)$", markdown)
    assert [number for number, _ in captions] == [str(i) for i in range(1, 7)]
    _assert_nwae442_inventory(article, soup, markdown)
    assert not re.search(r"(?m)^- Figure \d", markdown)
    for _, caption in captions:
        assert markdown.count(caption) == 1
    file = soup.select_one(".dataSuppLink a[href]")["href"].split("?")[0]
    source_links = [
        a
        for a in soup.select(".widget-ArticleFulltext a[href], .dataSuppLink a[href]")
        if a["href"].split("?")[0] == file
    ]
    assert len(source_links) > 1
    assert markdown.count(file) == len(source_links)
    assert "Equally contributed to this work." in markdown
    assert not re.search(r"[^\n]+: Equally contributed to this work\.", markdown)
    references = article.references
    source_references = soup.select(".ref-list .ref")
    assert len(references) == len(source_references) == 50
    for index, (reference, node) in enumerate(
        zip(references, source_references, strict=True), 1
    ):
        assert reference.raw.startswith(f"{index}.")
        title = node.select_one(".article-title")
        if title:
            assert re.sub(r"\s+", "", title.get_text()) in re.sub(
                r"\s+", "", reference.raw
            )
    assert references[20].raw.count("10.1029/2023GL105796") == 1
    assert "10. 1029" not in references[20].raw
    assert "\\mathop" in markdown
    assert "\\begin{equation}" in markdown
    assert "|$" not in markdown and "$|" not in markdown
    assert len(re.findall(r"(?m)^\$\$$", markdown)) == 8


def test_nwae442_downloads_six_originals_once_inline(tmp_path, record_property):
    folder = FIXTURE_DIR / "golden_criteria/_scenarios/oxford_nwae442"
    source = json.loads((folder / "source.json").read_text())
    captures = json.loads((folder / "acquisition/provenance.json").read_text())[
        "records"
    ]
    html = (folder / source["file"]).read_text()
    payload = build_oxford_html_payload(
        html,
        source["source_url"],
        source["doi"],
        asset_profile="body",
    )
    figures = payload.content.extracted_assets
    assert len(figures) == len(captures) == 6
    responses = {}
    for asset, capture in zip(figures, captures, strict=True):
        body = (folder / capture["body_file"]).read_bytes()
        assert len(body) == capture["size"]
        assert hashlib.sha256(body).hexdigest() == capture["sha256"]
        assert image_dimensions_from_bytes(body) == (
            capture["width"],
            capture["height"],
        )
        assert asset["full_size_url"] == capture["requested_url"]
        assert asset["preview_url"] != capture["requested_url"]
        responses[capture["requested_url"]] = http_response(
            capture["requested_url"], body, "image/jpeg"
        )
    transport = FixtureHtmlTransport(responses)
    client = OxfordAcademicClient(transport, {})
    started = time.monotonic()
    result = client.download_related_assets(
        source["doi"], {}, payload, tmp_path, asset_profile="body"
    )
    record_property("asset_replay_seconds", time.monotonic() - started)
    assert not result["asset_failures"]
    assert len(transport.calls) == 6
    assert sorted(call["url"] for call in transport.calls) == sorted(responses)
    assert sum(asset["downloaded_bytes"] for asset in result["assets"]) == 2_191_549
    article = client.to_article_model({}, payload, downloaded_assets=result["assets"])
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )
    _assert_nwae442_inventory(article, BeautifulSoup(html, "lxml"), markdown)
    assert "## Figures" not in markdown
    captions = re.findall(r"(?m)^\*\*Figure (\d)\.\*\*\n\n(.+)$", markdown)
    assert [number for number, _ in captions] == [str(n) for n in range(1, 7)]
    for _, caption in captions:
        assert markdown.count(caption) == 1
    for asset, capture in zip(result["assets"], captures, strict=True):
        assert asset["download_tier"] == "full_size"
        assert markdown.count(f"]({asset['path']})") == 1
        assert asset["preview_url"] not in markdown
        assert (
            Path(asset["path"]).read_bytes()
            == (folder / capture["body_file"]).read_bytes()
        )
        assert (asset["width"], asset["height"]) == (
            capture["width"],
            capture["height"],
        )
    summary = build_asset_quality_summary(
        article.assets, asset_profile="body", archive_enabled=True
    )
    assert summary.full_size == summary.local == 6
    assert summary.preview == summary.failed == 0
    assert not summary.issue_codes


@pytest.mark.parametrize(
    "doi",
    [
        "10.1093/bioinformatics/btaa161",
        "10.1093/bioinformatics/btaa823",
        "10.1093/bioinformatics/btaa153",
        "10.1093/beheco/arag047",
        "10.1093/molehr/gaaf013",
    ],
)
def test_existing_oxford_html_samples_preserve_identity_abstract_and_reference_order(
    doi,
):
    sample = golden_criteria_sample_for_doi(doi)
    filename = (
        "acquisition/source-completion-2026-09-18/001-http_response_entity.html"
        if doi.endswith("btaa153")
        else "original.html"
    )
    html = golden_criteria_asset(doi, filename).read_text()
    soup = BeautifulSoup(html, "lxml")
    assert visible_markdown(
        inspect_original(html.encode(), "oxfordacademic", doi, sample["source_url"])[
            "identity"
        ]
    ) == visible_markdown("matched")
    extraction = _oxfordacademic_html.extract_markdown(
        html, sample["source_url"], metadata={"doi": doi}, asset_profile="none"
    )
    article = build_oxford_html_article(html, sample["source_url"], doi)
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert article.quality.has_fulltext
    assert article.doi == doi
    assert extraction.abstract_sections
    assert all(
        visible_markdown(block.text) in visible_markdown(markdown)
        for block in extraction.abstract_sections
    )
    nodes = soup.select(".ref-list .ref")
    assert len(article.references) == len(nodes)
    for index, (reference, node) in enumerate(
        zip(article.references, nodes, strict=True), 1
    ):
        label = node.select_one(".label")
        expected = label.get_text(strip=True) if label else f"{index}."
        assert visible_markdown(
            extraction.metadata["references"][index - 1]["label"]
        ) == visible_markdown(expected)
        # Source authors/titles independently bind each reference to its order.
        title = node.select_one(".article-title")
        if title:
            assert visible_markdown(
                re.sub(r"\s+", "", title.get_text())
            ) in visible_markdown(re.sub(r"\s+", "", reference.raw))
    assert "<!--" not in markdown and "citationLinks" not in markdown


@pytest.mark.parametrize("suffix", ["btaa153", "btaa161", "btaa823"])
def test_structured_abstract_owns_each_source_paragraph_and_link(suffix):
    from urllib.parse import urljoin, urlsplit

    from markdown_it import MarkdownIt

    from paper_fetch.models.segments import Link, walk_content
    from tests.golden_corpus import golden_corpus_fixture_for_doi
    from tests.support.silverchair import public_cdn_link

    fixture = golden_corpus_fixture_for_doi("10.1093/bioinformatics/" + suffix)
    html = fixture.raw_path.read_text()
    page = BeautifulSoup(html, "lxml")
    source = page.select_one("section.abstract")
    cards = page.select(".widget-ArticleTopInfo .al-author-info-wrap")
    assert cards
    article = build_oxford_html_article(html, fixture.source_url, fixture.doi)
    assert article.quality.has_abstract
    for card, section in zip(cards, article.sections[: len(cards)], strict=True):
        assert section.kind == "front_matter"
        assert section.source_selector == "#" + card["id"]
        assert section.text.splitlines()[0].strip() == card.select_one(
            ".info-card-name"
        ).get_text(strip=True)
    subtitles = source.select(".sec > .title")
    abstract = article.sections[len(cards)]
    start = len(cards) + 1
    for section, subtitle in zip(
        article.sections[start : start + len(subtitles)], subtitles, strict=True
    ):
        assert section.kind == "abstract" and section.heading == subtitle.get_text(
            strip=True
        )
    introduction = article.sections[start + len(subtitles)]
    assert (abstract.kind, abstract.heading) == ("abstract", "Abstract")
    assert introduction.kind == "body" and introduction.heading.endswith("Introduction")
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert markdown.splitlines().count("## Abstract") == 1
    text = markdown.split("## Abstract\n", 1)[1].split("\n## ", 1)[0]
    rendered = BeautifulSoup(
        MarkdownIt("commonmark", {"html": True}).render(text), "lxml"
    )
    assert [h.get_text(strip=True) for h in rendered.select("h3")] == [
        h.get_text(strip=True) for h in source.select(".sec > .title")
    ]
    for protected in page.select("[data-cfemail]"):
        encoded = bytes.fromhex(protected["data-cfemail"])
        protected.string = bytes(value ^ encoded[0] for value in encoded[1:]).decode()

    def words(node):
        return re.sub(r"\s+", "", node.get_text())

    assert [words(p) for p in rendered.select("p")] == [
        words(p) for p in source.select("p")
    ]
    source_urls = [
        urljoin(fixture.source_url, a["href"]) for a in source.select("p a[href]")
    ]
    links = [
        item
        for section in article.sections
        if section.kind == "abstract"
        for item in walk_content(section.segments)
        if isinstance(item, Link)
    ]
    # The two signatures belong to separate source controls for the same file.
    # Verify each path and its own expiry through the appropriate public view.
    assert [item.destination for item in links] == [
        *source_urls[:-1],
        public_cdn_link(source_urls[-1]),
    ]
    (control,) = page.select(".widget-ArticleDataSupplements .dataSuppLink a[href]")
    signed_url = urljoin(fixture.source_url, control["href"])
    assert (
        article.object_registry.objects[links[-1].target_object_id].kind == "attachment"
    )
    assert [a["href"] for a in rendered.select("a")] == [
        *source_urls[:-1],
        public_cdn_link(signed_url),
    ]
    source_file, signed_file = urlsplit(source_urls[-1]), urlsplit(signed_url)
    assert source_file._replace(query="") == signed_file._replace(query="")
    assert "Signature=" not in markdown and "Key-Pair-Id=" not in markdown
    body = BeautifulSoup(
        MarkdownIt("commonmark", {"html": True}).render(markdown.split("---", 2)[-1]),
        "lxml",
    )
    contacts = page.select(
        ".widget-ArticleTopInfo .info-card-author .info-author-correspondence"
    )
    for p in source.select("p"):
        # An abstract contact paragraph and the author's correspondence card
        # can independently publish the same email address.
        paragraph = words(p)
        assert words(body).count(paragraph) == 1 + sum(
            words(contact).count(paragraph) for contact in contacts
        )


@pytest.mark.parametrize("suffix", ["btaa161", "btaa823"])
def test_saved_browser_dom_and_public_article_payload_agree_on_visible_objects(suffix):
    from paper_fetch.providers.oxfordacademic import OxfordAcademicArticleAttempt

    doi = f"10.1093/bioinformatics/{suffix}"
    source_url = golden_criteria_sample_for_doi(doi)["source_url"]
    folder = golden_criteria_asset(doi, "acquisition/assets-2026-09-15")
    html = next(folder.glob("*browser_dom.html")).read_text()
    soup = BeautifulSoup(html, "lxml")
    source = soup.select_one(".widget-ArticleFulltext .widget-items")
    meta = _oxfordacademic_html.merge_metadata_with_html({"doi": doi}, html, source_url)
    client = OxfordAcademicClient(FixtureHtmlTransport({}), {})
    raw = client._fetch_article_html_payload(
        OxfordAcademicArticleAttempt(doi, source_url, source_url, html, None, {}, meta),
        asset_profile="all",
    )
    article = client.to_article_model(meta, raw)
    rendered = article.to_ai_markdown(
        max_tokens="full_text", include_refs="all", asset_profile="all"
    )
    assert raw.content.route_kind == "html"
    for selector in (
        ".toolbar-wrap",
        ".downloadImagesppt",
        ".ref-list .citation-links",
    ):
        text = next(
            n.get_text(" ", strip=True)
            for n in soup.select(selector)
            if n.get_text(strip=True)
        )
        assert text not in rendered
    assert "Open in new tab" not in rendered and "Download slide" not in rendered
    from tests.support.canonical_content import source_caption_runs
    from tests.support.scientific_content import scientific_text_key

    for table in source.select(".table-wrap"):
        assert len(table.select(":scope > .table-overflow > table")) == 1
        assert len(table.select(":scope > .table-modal > table")) == 1
        label = table.select_one(".table-wrap-title .label").get_text(strip=True)
        marker = f"**{label}**\n\n"
        assert rendered.count(marker) == 1
        caption = rendered.split(marker, 1)[1].split("\n\n", 1)[0]
        normalized = scientific_text_key(caption)
        pos = 0
        for run in source_caption_runs(table.select_one(".caption")):
            needle = scientific_text_key(run)
            pos = normalized.index(needle, pos) + len(needle)
    headings = source.select("h2.section-title, h3.section-title, h4.section-title")
    source_ids = {id(h) for h in headings}
    actual = [
        (s.level, id(soup.select_one(s.source_selector)))
        for s in article.sections
        if s.heading and s.source_selector
    ]
    assert [(level, node) for level, node in actual if node in source_ids] == [
        (int(h.name[1]), id(h)) for h in headings
    ]
    assert len(article.references) == len(source.select(".ref-list .ref"))

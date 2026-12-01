"""SpringerLink source ownership through the provider, renderer and CLI."""

import json
import re
from pathlib import Path
from urllib.parse import quote, urljoin

import pytest
from bs4 import BeautifulSoup

from paper_fetch import cli, runtime
from paper_fetch.providers.springer import SpringerClient
from paper_fetch.runtime import RuntimeContext
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
from tests.support.markdown_presentation import visible_markdown
from tests.support.replay import build_article_from_fixture
from tests.support.springer_table_pages import captured_table_pages
from tests.support.wiley_page_assets import png_bytes

CLASSIC = "10.1007/s10584-011-0143-4"
MODERN = "10.1007/s13158-025-00473-x"
OBSERVATION = "Permissions metrics quantify variation across samples."
CONTINUATION = "Calibration continued after the first subgroup."
NOTE = "Uncertainty was estimated independently for this table."


@pytest.mark.parametrize(
    "doi,count", [(CLASSIC, 5), (MODERN, 5), ("10.1186/s40359-026-04991-8", 4)]
)
def test_keywords_match_published_list(doi, count):
    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    heading = source.find("h3", string="Keywords")
    expected = [
        item.get_text(" ", strip=True)
        for item in heading.find_next_sibling("ul").select("li")
    ]
    assert len(expected) == count
    assert build_article_from_fixture(fixture).metadata.keywords == expected


def _capture(doi):
    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    fragment = BeautifulSoup(
        f"<section><h3>Metrics</h3><p class='permissions-metrics'>{OBSERVATION}</p></section>"
        f"<p>{CONTINUATION}</p><section><h3>Metrics</h3><p>{OBSERVATION}</p></section>",
        "html.parser",
    )
    source.select_one("#Sec1-content").extend(list(fragment.contents))
    note = source.new_tag("p")
    note.string = NOTE
    source.select_one(".c-article-table figcaption").append(note)
    url = fixture.source_url
    responses = captured_table_pages(fixture)
    responses[url] = http_response(
        url, str(source).encode(), "text/html; charset=utf-8"
    )
    return fixture, source, responses


@pytest.mark.parametrize("doi,ref_count", [(CLASSIC, 39), (MODERN, 18)])
def test_source_sections_survive_assembly_and_render(doi, ref_count):
    fixture, source, responses = _capture(doi)
    metadata = {
        "doi": doi,
        "title": fixture.title,
        "landing_page_url": fixture.source_url,
    }
    transport = FixtureHtmlTransport(responses)
    client = SpringerClient(transport, {})
    with RuntimeContext(env={}, transport=transport) as context:
        raw = client.fetch_raw_fulltext(doi, metadata, context=context)
        figure = next(a for a in raw.content.extracted_assets if a["kind"] == "figure")
        article = client.to_article_model(
            metadata,
            raw,
            downloaded_assets=[{**figure, "path": "assets/first.png"}],
            context=context,
        )
    full = article.to_ai_markdown(
        include_refs="all", max_tokens="full_text", asset_profile="all"
    )
    body = article.to_ai_markdown(
        include_refs="none", max_tokens="full_text", asset_profile="body"
    )
    sections = article.sections
    index = next(i for i, s in enumerate(sections) if s.heading == "Metrics")
    first, continuation, second = sections[index : index + 3]
    assert (first.heading, continuation.heading, second.heading) == (
        "Metrics",
        "",
        "Metrics",
    )
    assert first.level == second.level == 3 and continuation.level == 2
    assert continuation.source_selector == "#Sec1"
    assert first.source_selector != second.source_selector
    assert all(source.select_one(s.source_selector) for s in sections)
    assert first.text == second.text == OBSERVATION
    assert continuation.text == CONTINUATION
    assert full.count(OBSERVATION) == 2
    assert full.index(OBSERVATION) < full.index(CONTINUATION) < full.rindex(OBSERVATION)
    assert full.count(NOTE) == 1 and full.index("**Table 1.**") < full.index(NOTE)
    assert "assets/first.png)" in full and "assets/first.png)" in body
    assert len(article.references) == ref_count
    reference = visible_markdown(article.references[0].raw)
    assert reference in visible_markdown(full) and reference not in visible_markdown(
        body
    )
    assert source.select_one(".main-content a[data-test=citation-ref]")["href"] in body
    for selector in (
        "a[data-track-action='submit manuscript']",
        ".c-article-recommendations-title",
    ):
        assert source.select_one(selector).get_text(" ", strip=True) not in full
    assert "Save article" not in full
    limited = article.to_ai_markdown(
        include_refs="all", max_tokens=256, asset_profile="all"
    )
    assert len(limited) < len(full) and NOTE not in limited
    assert article.quality.has_fulltext
    if doi == CLASSIC:
        assert "## 1 Introduction" in full and "### 3.1 Glaciers" in full
        assert (
            len(source.select(".main-content [data-test=figure]"))
            == full.count("![Figure ")
            == 10
        )
        assert "Equilibrium shear stress" in full and "N m<sup>-2</sup>" in full
        funding = source.select_one("#Ack1-content > p").get_text()
        assert visible_markdown(
            next(s.text for s in sections if s.heading == "Acknowledgements")
        ) == " ".join(funding.split())
    else:
        abstracts = raw.content.diagnostics["extraction"]["abstract_sections"]
        originals = source.select("section[aria-labelledby^=Abs]")
        assert [(b["heading"], b["language"]) for b in abstracts] == [
            (s.h2.get_text(), s["lang"]) for s in originals
        ]
        assert len(abstracts) == 3
        for s in originals:
            assert full.count("## " + s.h2.get_text() + "\n") == 1
        assert full.count("**Table 2.**") == 1
        thesis = source.select_one(
            "#additional-information-content > p:last-child"
        ).get_text()
        owners = [
            source.select_one(s.source_selector).find_parent("section")["data-title"]
            for s in sections
            if thesis in s.text
        ]
        assert (
            owners == ["Acknowledgements", "Additional information"]
            and full.count(thesis) == 2
        )
        for selector in (
            "#data-availability",
            "#code-availability",
            "#contributions",
            "#FPar7",
            "#FPar8",
            "#FPar9",
        ):
            assert any(s.source_selector == selector and s.text for s in sections)


def test_modern_cli_persists_source_order(tmp_path, capsys, monkeypatch):
    fixture, source, responses = _capture(MODERN)
    url = fixture.source_url
    # The archived article identifies the image. Only its transport bytes are
    # substituted to verify the relative path written by the real CLI.
    picture = source.select_one(".main-content [data-test=figure] img")
    preview = urljoin(url, picture["src"])
    full_image = preview.replace("/lw685/", "/full/")
    bitmap = png_bytes(685, 230)
    responses[full_image] = http_response(full_image, bitmap, "image/png")
    api = "https://api.crossref.org/works/" + quote(MODERN, safe="")
    message = {
        "DOI": MODERN,
        "URL": url,
        "title": [fixture.title],
        "publisher": "Springer Nature",
    }
    responses[api] = http_response(
        api, json.dumps({"message": message}).encode(), "application/json"
    )
    transport = FixtureHtmlTransport(responses)
    monkeypatch.setattr(cli, "build_runtime_env", lambda: {})
    monkeypatch.setattr(
        runtime, "build_http_transport_for_context", lambda *a, **k: transport
    )
    assert (
        cli.main(
            [
                "fetch",
                "--query",
                url,
                "--output-dir",
                str(tmp_path),
                "--artifact-mode",
                "markdown-assets",
                "--asset-profile",
                "body",
                "--include-refs",
                "all",
                "--max-tokens",
                "full_text",
            ]
        )
        == 0
    )
    receipt = json.loads(capsys.readouterr().out)
    body_path = Path(receipt["body_path"])
    markdown = body_path.read_text()
    local_image = re.search(r"^!\[Figure 1\]\(([^)]+)\)$", markdown, re.M)[1]
    assert not Path(local_image).is_absolute()
    assert (body_path.parent / local_image).read_bytes() == bitmap
    indexed = json.loads(Path(receipt["section_index_path"]).read_text())["sections"]
    metrics = [s for s in indexed if s["title"] == "Metrics"]
    assert len(metrics) == 2
    for item in metrics:
        assert markdown.splitlines()[item["start_line"] - 1] == "### Metrics"
    assert markdown.count(OBSERVATION) == 2
    assert (
        markdown.index(OBSERVATION)
        < markdown.index(CONTINUATION)
        < markdown.rindex(OBSERVATION)
    )
    assert NOTE in markdown and "## References (18 total" in markdown


def test_wrapped_main_and_adjacent_prose_keep_source_order():
    from tests.golden_corpus import replay_springer_direct_html

    fixture = golden_corpus_fixture_for_doi(MODERN)
    source = BeautifulSoup(fixture.raw_path.read_text(), "lxml")
    original, _ = replay_springer_direct_html(fixture)
    originals = [s for s in original.sections if s.kind == "body"]
    assert len(originals) == 12
    main = source.select_one(".c-article-body .main-content")
    wrapper = main.wrap(source.new_tag("div"))
    sibling = source.new_tag("p", id="independent-observation")
    sibling.string = OBSERVATION
    wrapper.insert_after(sibling)
    responses = captured_table_pages(fixture)
    responses[fixture.source_url] = http_response(
        fixture.source_url, str(source).encode(), "text/html; charset=utf-8"
    )
    article, _ = replay_springer_direct_html(fixture, responses)
    blocks = [s for s in article.sections if s.kind == "body"]
    assert blocks[:-1] == originals
    assert blocks[-1].source_selector == "#independent-observation"
    assert all(source.select_one(s.source_selector) for s in blocks)
    full = article.to_ai_markdown(max_tokens="full_text")
    assert full.count(OBSERVATION) == 1 and full.index(OBSERVATION) > full.index(
        originals[-1].heading
    )

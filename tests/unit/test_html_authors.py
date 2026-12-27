from __future__ import annotations

from paper_fetch.providers import _html_authors as html_authors
from paper_fetch.providers._html_authors import (
    AuthorExtractionPipeline,
    AuthorStep,
)


def test_author_extraction_pipeline_short_circuits_named_steps() -> None:
    calls: list[str] = []

    def empty_step(html_text: str) -> list[str]:
        calls.append("empty")
        assert html_text == "<html></html>"
        return []

    def author_step(html_text: str) -> list[str]:
        calls.append("authors")
        assert html_text == "<html></html>"
        return ["Ada Lovelace", "Ada Lovelace", "Grace Hopper"]

    def late_step(_: str) -> list[str]:
        calls.append("late")
        return ["Ignored Author"]

    pipeline = AuthorExtractionPipeline(
        AuthorStep("empty_step", empty_step),
        AuthorStep("author-step", author_step),
        AuthorStep("late-step", late_step),
    )

    assert [step.name for step in pipeline.steps] == [
        "empty_step",
        "author-step",
        "late-step",
    ]
    assert pipeline("<html></html>") == ["Ada Lovelace", "Grace Hopper"]
    assert calls == ["empty", "authors"]


def test_author_extraction_pipeline_returns_empty_when_all_steps_miss() -> None:
    pipeline = AuthorExtractionPipeline(
        AuthorStep("empty", lambda _: []),
        AuthorStep("also-empty", lambda _: []),
    )

    assert pipeline("<html></html>") == []


def test_author_extraction_pipeline_reuses_soup_between_html_steps(monkeypatch) -> None:
    html_text = """
<html>
  <head><meta name="citation_author" content=""></head>
  <body><span class="author-name">Ada Lovelace</span></body>
</html>
"""
    real_beautiful_soup = html_authors.BeautifulSoup
    parse_count = 0

    def counting_beautiful_soup(*args, **kwargs):
        nonlocal parse_count
        parse_count += 1
        return real_beautiful_soup(*args, **kwargs)

    monkeypatch.setattr(html_authors, "BeautifulSoup", counting_beautiful_soup)

    pipeline = AuthorExtractionPipeline(
        AuthorStep(
            "meta",
            lambda html: html_authors.extract_meta_authors(
                html,
                keys={"citation_author"},
            ),
        ),
        AuthorStep(
            "selector",
            lambda html: html_authors.extract_selector_authors(
                html,
                selectors=(".author-name",),
                ignored_text=set(),
                node_text=lambda node: node.get_text(" ", strip=True),
            ),
        ),
    )

    assert pipeline(html_text) == ["Ada Lovelace"]
    assert parse_count == 1


def test_jsonld_fallback_reuses_meta_dom(monkeypatch):
    from bs4 import BeautifulSoup

    parses = []
    original = BeautifulSoup.__init__

    def count_parse(self, *args, **kwargs):
        parses.append(self)
        original(self, *args, **kwargs)

    monkeypatch.setattr(BeautifulSoup, "__init__", count_parse)
    pipeline = html_authors.meta_jsonld_author_pipeline({"article"})
    html = '<script type="application/ld+json">{"@type":"Article","author":"Ada Lovelace"}</script>'
    assert pipeline(html) == ["Ada Lovelace"]
    assert len(parses) == 1


def test_mixed_script_authors_retain_source_spelling_order_and_identity():
    from paper_fetch.extraction.html._metadata import (
        merge_html_metadata,
        parse_html_metadata,
    )
    from paper_fetch.resolve.query import _candidate_author_keys

    names = ["王芳", "张伟", "Αθηνά", "García, Ana", "Ana García", "王芳", "محمد علي"]
    html = "".join(f'<meta name="citation_author" content="{name}">' for name in names)
    parsed = parse_html_metadata(html, "https://example.test/")
    result = merge_html_metadata({"authors": ["王芳"]}, parsed)
    assert result["authors"] == [names[i] for i in (0, 1, 2, 3, 6)]
    assert _candidate_author_keys(result) == {
        "王芳",
        "张伟",
        "αθηνά",
        "ana garcía",
        "محمد علي",
    }


def test_acs_completed_empty_extraction_skips_fallback_and_old_payload_can_rescan():
    from paper_fetch.http import HttpTransport
    from paper_fetch.providers.acs import AcsClient
    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
    from paper_fetch.providers.browser_workflow.article import (
        merge_provider_owned_authors,
    )

    client = AcsClient(HttpTransport(), {})
    extraction = {"extracted_authors": [], "extracted_assets": []}
    content = ProviderContent(
        route_kind="html",
        source_url="https://pubs.acs.org/",
        content_type="text/html",
        body='<meta name="citation_author" content="张伟">'.encode(),
        diagnostics={"extraction": extraction},
    )
    raw = RawFulltextPayload(provider="acs", content=content)
    assert merge_provider_owned_authors({}, raw, client) == {}
    assert client.inventory_for_profile(extraction, "all") == []
    from paper_fetch.providers.wiley import WileyClient

    wiley = WileyClient(HttpTransport(), {})
    assert merge_provider_owned_authors({}, raw, wiley) == {}
    assert wiley.inventory_for_profile(extraction, "all") is None
    extraction["extracted_authors"] = None
    assert merge_provider_owned_authors({}, raw, client)["authors"] == ["张伟"]
    extraction.clear()
    assert client.inventory_for_profile(extraction, "all") is None
    assert merge_provider_owned_authors({}, raw, client)["authors"] == ["张伟"]

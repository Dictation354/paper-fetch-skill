"""Compare list items with their own paragraphs in publisher XML."""

import json
from xml.etree import ElementTree as ET

from paper_fetch.models.codec import article_from_payload
from paper_fetch.models.segments import ListBlock
from paper_fetch.providers.frontiers import FrontiersClient
from tests.golden_corpus import (
    build_article_from_fixture,
    golden_corpus_fixture_for_doi,
)
from tests.paths import REPO_ROOT
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
from tests.support.markdown_presentation import markdown_soup


def test_frontiers_roadmap_preserves_explicit_bullets_only_as_list_markers():
    doi = "10.3389/fmars.2019.00430"
    base = "https://www.frontiersin.org/journals/marine-science/articles/" + doi
    url = base + "/xml"
    raw = (
        REPO_ROOT
        / "tests/fixtures/golden_criteria/_scenarios/revision59/xml/fmars.2019.00430.xml"
    ).read_bytes()
    section = ET.fromstring(raw).find("body/sec[@id='S5']/sec[@id='S5.SS2']")
    items = section.findall("list[@id='S5.I1']/list-item")
    assert len(items) == 6
    client = FrontiersClient(
        FixtureHtmlTransport({url: http_response(url, raw, "application/xml")}), {}
    )
    meta = {"doi": doi, "landing_page_url": base + "/full"}
    payload = client.fetch_raw_fulltext(doi, meta)
    article = client.to_article_model(meta, payload)
    restored = article_from_payload(json.loads(article.to_json()))
    [parent, owner] = restored.sections
    assert owner.parent_id == parent.section_id
    assert owner.heading == section.findtext("title")
    [listing] = owner.segments
    assert listing.explicit_markers == tuple(item.findtext("label") for item in items)
    body = restored.to_ai_markdown(max_tokens="full_text")
    assert body == article.to_ai_markdown(max_tokens="full_text")
    for text in (owner.text, body):
        rows = markdown_soup(text).select("ul > li")
        for item, row in zip(items, rows, strict=True):
            assert row.get_text() == "".join(item.find("p").itertext())
            assert [n.text for n in row.select("em")] == [
                n.text for n in item.findall("p/italic")
            ]


def test_elsevier_waterbody_filters_have_no_second_bullet():
    fixture = golden_corpus_fixture_for_doi("10.1016/j.rse.2024.114346")
    items = ET.parse(fixture.raw_path).findall(".//{*}list[@id='l0010']/{*}list-item")
    assert len(items) == 3
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    [owner] = [
        s
        for s in article.sections
        if s.heading == "3.1 Determination of examined rivers"
    ]
    [listing] = [b for b in owner.segments if isinstance(b, ListBlock)]
    assert listing.explicit_markers == tuple(
        item.findtext("{*}label") for item in items
    )
    rows = markdown_soup(owner.text).select("ul > li")
    for item, row in zip(items, rows, strict=True):
        assert row.get_text().split() == item.findtext("{*}para").split()

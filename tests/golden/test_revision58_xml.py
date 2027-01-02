"""Check XML excerpts against their source relationships."""

import json
from xml.etree import ElementTree as ET

from paper_fetch.cli.reextract import _rediscover_materials
from paper_fetch.models.codec import article_from_payload
from paper_fetch.providers._replay import extract_source_payload
from paper_fetch.providers.copernicus import CopernicusClient
from paper_fetch.providers.frontiers import FrontiersClient
from paper_fetch.providers.supplementary import fetch_provider_supplementary
from paper_fetch.runtime import RuntimeContext
from paper_fetch.source_snapshot import SourceSnapshotBundle
from tests.paths import REPO_ROOT
from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
from tests.support.markdown_presentation import markdown_soup

SOURCES = REPO_ROOT / "tests/fixtures/golden_criteria/_scenarios/revision58/xml"


def test_notes_belong_to_their_own_availability_and_appendix_sections():
    doi = "10.5194/gmd-11-3659-2018"
    raw = (SOURCES / "gmd-11-3659-2018.xml").read_bytes()
    page = "https://gmd.copernicus.org/articles/11/3659/2018/"
    url = page + "gmd-11-3659-2018.xml"
    transport = FixtureHtmlTransport(
        {
            page: http_response(page, b"", "text/html", status_code=404),
            url: http_response(url, raw, "application/xml"),
        }
    )
    client = CopernicusClient(transport, {})
    meta = {"doi": doi, "landing_page_url": page}
    payload = client.fetch_raw_fulltext(doi, meta)
    article = client.to_article_model(meta, payload)
    restored = article_from_payload(json.loads(article.to_json()))
    body = restored.to_ai_markdown(max_tokens="full_text")
    assert body == article.to_ai_markdown(max_tokens="full_text")
    source = ET.fromstring(raw)
    for kind, path, count in (
        ("code_availability", "back/notes", 2),
        ("appendix", "back/app-group/app", 10),
    ):
        [owner] = [s for s in restored.sections if s.kind == kind]
        [notes] = [s for s in restored.sections if s.parent_id == owner.section_id]
        assert notes.heading == "Notes" and notes.kind == "back_matter"
        printed = markdown_soup(owner.text)
        assert [s.text for s in printed.select("sup")] == [
            str(i + 1) for i in range(count)
        ]
        originals = source.findall(path + "//fn")
        paragraphs = markdown_soup(notes.text).select("p")
        assert len(originals) == len(notes.segments) == len(paragraphs) == count
        for number, (fn, block) in enumerate(
            zip(originals, notes.segments, strict=True), 1
        ):
            link = fn.findtext("p/uri")
            assert link in paragraphs[number - 1].get_text()
            assert link not in printed.get_text()
            assert block.content[0].children[0].value == str(number)
            assert block.source.node_path.endswith("/fn[1]")
    [reference] = restored.references
    assert reference.label is None and reference.year == "2017"
    assert reference.raw.startswith("Stockhause, M. and Lautenschlager, M.")
    assert reference.doi == "10.5334/dsj-2017-030"
    assert "Stockhause and\nLautenschlager(2017)" not in body
    assert "website<sup>1</sup>, courtesy of Garrett Wright." in body
    assert "CDNOT Terms of Reference<sup>1</sup>: a charter" in body
    assert [len(ul.select("li")) for ul in printed.select("ul")] == [5, 5]


def test_explicit_footnote_references_keep_both_definitions_of_the_same_url():
    doi = "10.5194/gmd-9-2809-2016"
    raw = (SOURCES / "gmd-9-2809-2016.xml").read_bytes()
    page = "https://gmd.copernicus.org/articles/9/2809/2016/"
    url = page + "gmd-9-2809-2016.xml"
    client = CopernicusClient(
        FixtureHtmlTransport(
            {
                page: http_response(page, b"", "text/html", status_code=404),
                url: http_response(url, raw, "application/xml"),
            }
        ),
        {},
    )
    meta = {"doi": doi, "landing_page_url": page}
    payload = client.fetch_raw_fulltext(doi, meta)
    article = client.to_article_model(meta, payload)
    restored = article_from_payload(json.loads(article.to_json()))
    body = restored.to_ai_markdown(max_tokens="full_text")
    assert body == article.to_ai_markdown(max_tokens="full_text")
    first, second = ET.fromstring(raw).findall("body//fn")
    assert first.findtext("p/uri") == second.findtext("p/uri")
    assert body.count(first.findtext("p/uri")) == 2
    assert "Global Consequences”<sup>10</sup>. ESM-SnowMIP" in body
    assert "ESM-SnowMIP<sup>16</sup> initiative" in body
    assert [s.text for s in markdown_soup(body).select("sup")] == [
        "10",
        "16",
        "10",
        "16",
    ]
    [notes] = [s for s in restored.sections if s.heading == "Notes"]
    assert [s.text for s in markdown_soup(notes.text).select("sup")] == ["10", "16"]


def test_shifted_file_series_keeps_xml_anchors_without_assigning_the_wrong_docx():
    doi = "10.3389/fpubh.2021.682341"
    base = "https://www.frontiersin.org/journals/public-health/articles/" + doi
    url = base + "/xml"
    api = "https://www.frontiersin.org/api/v4/articles/682341/supplemental-data"
    raw = (SOURCES / "fpubh.2021.682341.xml").read_bytes()
    data = (SOURCES / "supplemental-data.json").read_bytes()
    transport = FixtureHtmlTransport(
        {
            url: http_response(url, raw, "application/xml"),
            api: http_response(api, data, "application/json"),
        }
    )
    meta = {"doi": doi, "landing_page_url": base + "/full"}
    client = FrontiersClient(transport, {})
    with RuntimeContext(env={}, transport=transport, asset_profile="all") as ctx:
        payload = client.fetch_raw_fulltext(doi, meta, context=ctx)
        assets, failures, _, _ = client.attached_materials(
            doi, meta, payload, ctx, True
        )
        bundle = SourceSnapshotBundle.capture("frontiers", doi, meta, payload.content)
        independent, _ = fetch_provider_supplementary(
            client, doi, meta, None, context=ctx
        )
    offline = FixtureHtmlTransport({})
    with RuntimeContext(env={}, transport=offline) as ctx:
        adapter = FrontiersClient(offline, {})
        replay = extract_source_payload(adapter, bundle, ctx)
        index = _rediscover_materials(bundle, adapter, replay, "index")
        article = article_from_payload(
            adapter.to_article_model(meta, replay, context=ctx).to_dict()
        )
    assert not offline.calls
    controls = ET.fromstring(raw).findall(".//supplementary-material")
    assert len(controls) == 9
    assert not independent.discovery_complete and not index.discovery_complete
    assert [f["source_href"] for f in failures] == ["Table_1.docx", "Table_2.docx"]
    entries = json.loads(data)
    assert [e["name"] for e in entries[:2]] == ["Table 2.DOCX", "Table 3.DOCX"]
    for group in (assets, independent.assets, index.assets):
        assert [a["anchor_key"] for a in group] == [n.get("id") for n in controls]
        assert [a["download_url"] for a in group[:7]] == [
            e["downloadUrl"] for e in entries[2:]
        ]
        assert all(
            a["archive_state"] == "not_archived" and not a.get("download_url")
            for a in group[-2:]
        )
    body = article.to_ai_markdown(max_tokens="full_text", asset_profile="all")
    assert all(e["downloadUrl"] not in body for e in entries[:2])
    assert (
        "Description correlation matrix" in body
        and "Baseline urbanization level" in body
    )


def test_grazing_equations_distinguish_literal_underscores_from_subscripts():
    doi = "10.5194/essd-9-927-2017"
    raw = (SOURCES / "essd-9-927-2017.xml").read_bytes()
    page = "https://essd.copernicus.org/articles/9/927/2017/"
    url = page + "essd-9-927-2017.xml"
    transport = FixtureHtmlTransport(
        {
            page: http_response(page, b"", "text/html", status_code=404),
            url: http_response(url, raw, "application/xml"),
        }
    )
    client = CopernicusClient(transport, {})
    meta = {"doi": doi, "landing_page_url": page}
    payload = client.fetch_raw_fulltext(doi, meta)
    article = client.to_article_model(meta, payload)
    restored = article_from_payload(json.loads(article.to_json()))
    body = restored.to_ai_markdown(max_tokens="full_text")
    assert body == article.to_ai_markdown(max_tokens="full_text")
    source = ET.fromstring(raw).find(".//*[@id='M55']")
    assert source.findtext(".//{*}msub/{*}mi") == "t"
    assert source.findall(".//{*}mtext")[-1].text == "Wtemp_grazing"
    equation = (
        r"\text{Wgrazing}_{t} = \text{Wpopd}_{t} \cdot \text{Wbiome}"
        r" \cdot \text{Wnpp} \cdot \text{Wtemp\_grazing}."
    )
    [owner] = [s for s in restored.sections if s.heading == "Grazing land"]
    assert equation in owner.text and body.count(equation) == 1
    assert body.index(r"\text{Wgrazing}_{2010}") < body.index(equation)
    assert body.index(equation) < body.index("See Table")


def test_frontiers_grants_retain_the_printed_identifiers_and_separate_acknowledgment():
    doi = "10.3389/fgene.2015.00197"
    base = "https://www.frontiersin.org/journals/genetics/articles/" + doi
    url = base + "/xml"
    raw = (SOURCES / "fgene.2015.00197.xml").read_bytes()
    source = ET.fromstring(raw)
    sponsors = source.findall("front/article-meta/grant-sponsor")
    numbers = source.findall("front/article-meta/grant-num")
    acknowledgment = source.findtext("back/ack/p")
    assert len(sponsors) == 7 and len(numbers) == 6
    assert numbers[1].text == "EXPL/BBBBEP/1356/2013"
    assert "EXPL/BBB-BEP/1356/2013" in acknowledgment
    client = FrontiersClient(
        FixtureHtmlTransport({url: http_response(url, raw, "application/xml")}), {}
    )
    meta = {"doi": doi, "landing_page_url": base + "/full"}
    payload = client.fetch_raw_fulltext(doi, meta)
    article = client.to_article_model(meta, payload)
    restored = article_from_payload(json.loads(article.to_json()))
    assert restored.metadata.funding == article.metadata.funding
    for index, (row, sponsor) in enumerate(
        zip(restored.metadata.funding, sponsors, strict=True), 1
    ):
        assert row.funding_id == sponsor.get("id")
        assert row.source_selector == (
            f"/article[1]/front[1]/article-meta[1]/grant-sponsor[{index}]"
        )
        assert row.agency == row.source_text == sponsor.text
        assert row.award_numbers == [
            n.text for n in numbers if n.get("rid") == sponsor.get("id")
        ]
        assert row.recipient_ids == []
    [ack] = [s for s in restored.sections if s.source_selector == "./back/ack[1]"]
    assert ack.segments[0].content[0].value == acknowledgment
    body = restored.to_ai_markdown(max_tokens="full_text")
    assert body == article.to_ai_markdown(max_tokens="full_text")
    assert markdown_soup(body).get_text().count(acknowledgment) == 1

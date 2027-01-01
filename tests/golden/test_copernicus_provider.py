from __future__ import annotations

import re

from tests.golden_corpus import (
    build_article_from_fixture,
    golden_corpus_fixture_for_doi,
)
from tests.support.markdown_presentation import markdown_soup

DOI = "10.5194/acp-24-1-2024"


def test_real_acp_figure_and_numbered_equations() -> None:
    article = build_article_from_fixture(golden_corpus_fixture_for_doi(DOI))
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )
    # original.xml Ch1.F1, Ch1.E6 and Ch1.E8; MathML mfrac/msub/msubsup.
    url = "https://acp.copernicus.org/articles/24/1/2024/acp-24-1-2024-f01.png"
    figure = next(
        a for a in article.assets if a.kind == "figure" and a.download_url == url
    )
    assert "DOC-normalized mass absorption coefficients" in figure.caption
    image = f"![Figure 1]({url})"
    assert markdown.count(image) == 1
    assert (
        markdown.index("**Figure 1**")
        < markdown.index("DOC-normalized mass absorption coefficients")
        < markdown.index(image)
    )
    from tests.support.canonical_content import comparable_cell

    for number, expected in [
        (6, r"\mathrm{\Phi}_{\mathrm{Ox}} = \frac{P_{\mathrm{Ox}}}{R_{\mathrm{abs}}},"),
        (8, r"[\mathrm{Ox}] = \frac{P_{\mathrm{Ox}}}{k_{\mathrm{Ox}}^{′}},"),
    ]:
        equation = re.search(rf"\n\*\*{number}\*\*\s*\$\$(.*?)\$\$", markdown, re.S)
        assert equation and comparable_cell(expected) == comparable_cell(equation[1])


def test_real_bg_table_preserves_cals_column_associations() -> None:
    article = build_article_from_fixture(
        golden_corpus_fixture_for_doi("10.5194/bg-21-1-2024")
    )
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )
    # original.xml Ch1.T1: col2-col6 saline soils; col7 cottonseed meal.
    assert "Soil samples and cottonseed meal properties." in markdown
    table = markdown_soup(markdown).table
    headers = [[c.text for c in tr.select("th")] for tr in table.select("thead tr")]
    assert headers == [
        [
            "",
            "Salinity 1",
            "Salinity 2",
            "Salinity 3",
            "Salinity 4",
            "Salinity 5",
            "Cottonseed",
        ],
        [""] * 6 + ["meal"],
    ]
    rows = [[c.text for c in tr.select("td")] for tr in table.select("tbody tr")]
    assert rows[0] == [
        "Total C (%)",
        "3.38b",
        "3.18c",
        "3.16c",
        "3.57a",
        "3.35b",
        "42.98",
    ]
    assert rows[1] == [
        "Total N (%)",
        "0.18d",
        "0.19d",
        "0.20c",
        "0.22b",
        "0.26a",
        "5.84",
    ]
    assert ["Salinity (%)", "0.25e", "0.58d", "0.75c", "1.00b", "2.64a", "ND"] in rows


def test_original_gmd_footnote_ownership_and_continuation():
    from paper_fetch.xml_security import parse_xml

    fixture = golden_corpus_fixture_for_doi("10.5194/gmd-17-1-2024")
    root = parse_xml(fixture.raw_path.read_bytes(), allow_external_doctype=True)
    source = root.find("./body//fn[@id='Ch1.Footn1']")
    assert source is not None
    note_text = " ".join("".join(source.itertext()).split())
    following = " ".join(source.tail.split()).split(".")[0]
    article = build_article_from_fixture(fixture)
    (notes,) = (s for s in article.sections if s.heading == "Notes")
    assert notes.source_selector == "./body//fn" and notes.kind == "back_matter"
    assert note_text in " ".join(notes.text.split())
    assert any(s.kind == "body" and following in s.text for s in article.sections)
    markdown = " ".join(
        article.to_ai_markdown(
            include_refs="all", max_tokens="full_text", asset_profile="all"
        ).split()
    )
    assert markdown.count(note_text) == 1
    assert markdown.index(following) < markdown.index(note_text)


def test_original_jats_correspondence_keeps_source_names_addresses_and_location():
    from bs4 import BeautifulSoup
    from markdown_it import MarkdownIt

    from paper_fetch.xml_security import parse_xml
    from tests.golden_corpus import iter_golden_corpus_fixtures

    for fixture in iter_golden_corpus_fixtures():
        if fixture.provider != "copernicus" or fixture.route_kind != "xml":
            continue
        root = parse_xml(fixture.raw_path.read_bytes(), allow_external_doctype=True)
        source = root.find("./front/article-meta/author-notes/corresp")
        assert source is not None
        expected = " ".join("".join(source.itertext()).split())
        article = build_article_from_fixture(fixture)
        (notes,) = (s for s in article.sections if s.heading == "Correspondence")
        assert notes.kind == "back_matter"
        assert (
            notes.source_selector == "./front/article-meta/author-notes[1]/corresp[1]"
        )
        visible = BeautifulSoup(
            MarkdownIt().render(notes.text), "html.parser"
        ).get_text()
        assert " ".join(visible.split()) == expected
        markdown = " ".join(
            article.to_ai_markdown(
                include_refs="all", max_tokens="full_text", asset_profile="all"
            ).split()
        )
        assert markdown.count(" ".join(notes.text.split())) == 1
        assert "\\floatpos" not in markdown and "\\runningtitle" not in markdown


def test_gmd_both_rows_of_the_same_labeled_mathml_table_keep_their_numbers():
    import pytest

    from tests.support.canonical_content import source_formulas, source_soup
    from tests.support.scientific_content import assert_mathml_formulas

    fixture = golden_corpus_fixture_for_doi("10.5194/gmd-17-1-2024")
    (node,) = (
        n
        for n in source_formulas(fixture, source_soup(fixture))
        if n.get("id") == "M269"
    )
    rows = node.find_all("mlabeledtr")
    assert [(r["id"], r.mtd.get_text(strip=True)) for r in rows] == [
        ("Ch1.E2", "2"),
        ("Ch1.E3", "3"),
    ]
    assert [len(r.find_all("mfrac")) for r in rows] == [1, 2]
    article = build_article_from_fixture(fixture)
    ids = [row["id"] for row in rows]
    diagnoses = article.quality.semantic_losses.formula_diagnostics
    assert [d["node_id"] for d in diagnoses if d.get("node_id") in ids] == ids
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="all", max_tokens="full_text"
    )
    assert assert_mathml_formulas([node], markdown) == 1
    for label in ("2", "3"):
        marker = f"**{label}**\n\n$$\n"
        assert markdown.count(marker) == 1
        with pytest.raises(AssertionError):
            assert_mathml_formulas([node], markdown.replace(marker, "**1**\n\n$$\n"))


def test_hess_many_reference_targets_share_the_original_citation():
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import Link, walk_content
    from paper_fetch.xml_security import parse_xml
    from tests.support.verification.source_coverage import _inspect

    fixture = golden_corpus_fixture_for_doi("10.5194/hess-28-1-2024")
    root = parse_xml(fixture.raw_path.read_bytes(), allow_external_doctype=True)
    expected = {
        p: n.get("rid").split()
        for p, _, n in _inspect(root, "xml")
        if n.tag == "xref"
        and n.get("ref-type") == "bibr"
        and len(n.get("rid", "").split()) > 1
    }
    assert expected
    article = article_from_payload(build_article_from_fixture(fixture).to_dict())
    links = [
        item
        for s in article.sections
        for item in walk_content(s.segments)
        if isinstance(item, Link)
    ]
    markdown = article.to_ai_markdown(
        include_refs="all", max_tokens="full_text", asset_profile="all"
    )
    for path, rids in expected.items():
        matches = [t for t in links if t.source.node_path == path]
        assert [
            (link.source.resource_id, link.source.ordinal, link.target_ids)
            for link in matches
        ] == [("primary", j, (rid,)) for j, rid in enumerate(rids)]
        assert all(link.destination in markdown for link in matches)


def test_native_mixed_citations_and_embedded_objects_follow_the_original_order():
    import xml.etree.ElementTree as ET

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import ObjectEmbed, walk_content
    from tests.golden_corpus import iter_golden_corpus_fixtures
    from tests.support.replay import build_article_from_fixture as replay

    for fixture in iter_golden_corpus_fixtures():
        if fixture.provider != "copernicus" or fixture.route_kind != "xml":
            continue
        root = ET.fromstring(fixture.raw_path.read_bytes())
        article = article_from_payload(replay(fixture).to_dict())
        # The printed date is independently visible at the end of each citation,
        # including natbib labels that also carry the year and author expansion.
        refs = root.findall(".//ref-list/ref")
        for ref, actual in zip(refs, article.references, strict=True):
            label = ref.findtext("label")
            native = "".join(ref.find("mixed-citation").itertext())
            slot = native.rsplit(",", 1)[1].strip().rstrip(".")
            if slot.startswith("last access:"):
                assert actual.year is None
            else:
                year = slot.split()[-1][:4]
                assert year.isdecimal() and actual.year == year, (
                    fixture.doi,
                    ref.get("id"),
                )
            if label.isdecimal():
                assert actual.label == label and actual.raw.startswith(label + ". ")
            else:
                assert actual.label is None and label not in actual.raw
                assert "(" + actual.year in label
        expected = [
            node.get("id") for node in root.iter() if node.tag in {"fig", "table-wrap"}
        ]
        actual_ids = [
            article.object_registry.objects[item.object_id].source_anchor
            for section in article.sections
            for item in walk_content(section.segments)
            if isinstance(item, ObjectEmbed) and item.role in {"figure", "table_body"}
        ]
        assert actual_ids == expected, fixture.doi


def _captured_xml(doi, tmp_path):
    import json

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers.copernicus import CopernicusClient
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.xml_security import parse_xml
    from tests.golden_criteria import golden_criteria_sample_for_doi
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
    from tests.support.acquired_publisher_inputs import _record
    from tests.support.replay import freeze_reading_artifacts
    from tests.support.verification.source_audit import audit_source

    sample = golden_criteria_sample_for_doi(doi)
    record, xml = _record(doi, "acquisition/original.xml")
    url = record["final_url"]
    landing = sample["landing_url"]
    if "acquisition/landing.html" in sample["assets"]:
        _, page = _record(doi, "acquisition/landing.html")
        response = http_response(landing, page, "text/html")
    else:
        # Exercise the DOI-derived XML candidate with a simulated landing failure.
        response = http_response(landing, b"", "text/html", status_code=404)
    transport = FixtureHtmlTransport(
        {landing: response, url: http_response(url, xml, "application/xml")}
    )
    with RuntimeContext(env={}, transport=transport, asset_profile="none") as context:
        result = CopernicusClient(transport, {}).fetch_result(
            doi, {"doi": doi, "landing_page_url": landing}, None, context=context
        )
    assert [r["url"] for r in transport.calls] == [landing, url]
    assert result.content.body == xml
    article = article_from_payload(json.loads(result.article.to_json()))
    assert article.doi == doi and article.quality.has_fulltext
    assert not audit_source(result.content, article)["checks"]["issues"]
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "read", "all", root=tmp_path, operation="index"
    )
    assert not checks.issues
    source = parse_xml(xml, allow_external_doctype=True, retain_instructions=True)
    return source, result.content, article, files


def test_acp_annotated_citations_and_section_links_include_figure_captions(tmp_path):
    from paper_fetch.models.segments import Link, walk_content
    from tests.support.verification.source_coverage import _inspect

    root, content, article, files = _captured_xml("10.5194/acp-26-16047-2026", tmp_path)
    streams = [s.segments for s in article.sections]
    streams.extend(
        o.rich_caption
        for o in article.object_registry.objects.values()
        if o.kind == "figure"
    )
    links = [n for items in streams for n in walk_content(items) if isinstance(n, Link)]
    expected = []
    counts = {"bibr": 0, "sec": 0}
    for path, _, node in _inspect(root, "xml"):
        kind = node.get("ref-type")
        if node.tag != "xref" or kind not in counts:
            continue
        counts[kind] += 1
        ids = node.get("rid").split()
        matches = [i for i in links if i.source.node_path == path]
        assert [(i.source.ordinal, i.target_ids, i.destination) for i in matches] == [
            (j, (rid,), content.source_url + "#" + rid) for j, rid in enumerate(ids)
        ]
        expected.extend(i.destination for i in matches)
    assert counts == {"bibr": 82, "sec": 11} and len(expected) == 155
    soup = markdown_soup(files["body.md"].decode())
    assert [
        a["href"] for a in soup.select("a[href]") if a["href"] in expected
    ] == expected
    visible = " ".join(soup.get_text().split())
    # paren.31, paren.38 and the three consecutive empty xrefs in Results.
    assert "(von der Weiden et al., 2009, Sect. S2)" in visible
    assert "(McFarquhar and Cober, 2004; Moser et al., 2023, see Sect. S3)" in visible
    assert "Sects. 3.2, 3.3, 3.4, and S5." in visible
    assert r"\gtrapprox 200\hspace{0.125em}\mathrm{m}" in visible


def test_acp_landing_panels_need_the_native_identity_label_and_order(tmp_path):
    from copy import deepcopy

    from tests.support.verification.fidelity import Checks
    from tests.support.verification.source_coverage import _copernicus_landing

    _, content, article, _ = _captured_xml("10.5194/acp-26-16047-2026", tmp_path)
    sources = content.source_inputs.sources
    key = "subresources/landing.html"
    original = sources.roots[key]
    assert len(original.select("div.fig[id]")) == 13
    assert len(original.select("div.table-wrap[id]")) == 1
    # Mutations of the captured page, keeping the original XML and article.
    for damage in ("doi", "missing", "relabelled", "swapped"):
        page = deepcopy(original)
        sources.roots[key] = page
        first, second = page.select("div.fig[id]")[:2]
        if damage == "doi":
            page.select_one('meta[name="citation_doi"]')["content"] = DOI
        elif damage == "missing":
            first.extract()
        elif damage == "relabelled":
            first.select_one(".caption-number").string = "Figure 2"
        else:
            first["id"], second["id"] = second["id"], first["id"]
        checks = Checks()
        _copernicus_landing(
            checks, sources, sources.resources[key], article.object_registry
        )
        assert checks.codes("G1") == ("source_unclaimed",)


def test_copernicus_independent_download_boxes_match_the_xml_supplement(tmp_path):
    import json

    from bs4 import BeautifulSoup

    from paper_fetch.models.schema import FetchEnvelope, RenderOptions
    from paper_fetch.providers.copernicus import CopernicusClient
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.workflow.acceptance.delivery_fidelity import DeliveryInput
    from paper_fetch.workflow.supplementary import render_supplementary_index
    from paper_fetch.xml_security import parse_xml
    from tests.golden_corpus import iter_golden_corpus_fixtures
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
    from tests.support.acquired_publisher_inputs import _record, capture_records
    from tests.support.replay import freeze_request_artifacts
    from tests.support.verification.source_audit import audit_supplementary

    originals = {
        f.doi: f.raw_path.read_bytes()
        for f in iter_golden_corpus_fixtures()
        if f.provider == "copernicus" and f.route_kind == "xml"
    }
    assert len(originals) == 8
    acp = "10.5194/acp-26-16047-2026"
    _, originals[acp] = _record(acp, "acquisition/original.xml")
    found = []
    for doi, xml in originals.items():
        (record,) = [
            r for r in capture_records(doi) if r["body_file"].endswith(".html")
        ]
        _, page = _record(doi, record["body_file"])
        landing = record["final_url"]
        transport = FixtureHtmlTransport(
            {landing: http_response(landing, page, "text/html")}
        )
        with RuntimeContext(env={}, transport=transport, asset_profile="none") as ctx:
            client = CopernicusClient(transport, {})
            index, acquisition = client.fetch_supplementary(
                doi,
                {"doi": doi, "landing_page_url": landing},
                None,
                context=ctx,
            )
        assert [r["url"] for r in transport.calls] == [landing]
        assert not audit_supplementary(index, "copernicus")["checks"]["issues"]
        assert index.discovery_complete and not index.asset_failures
        envelope = FetchEnvelope(
            doi=doi,
            source="copernicus",
            target="supplementary",
            supplementary=index,
            acquisition=acquisition,
            markdown=render_supplementary_index(index),
        )
        files, checks = freeze_request_artifacts(
            DeliveryInput(
                envelope, RenderOptions(asset_profile="none"), operation="index"
            ),
            tmp_path / doi.replace("/", "_"),
            root=tmp_path,
        )
        assert not checks.issues
        rows = json.loads(files["objects.json"])["objects"]
        root = parse_xml(xml, allow_external_doctype=True)
        materials = list(root.iter("inline-supplementary-material"))
        assert len(rows) == len(index.assets) == len(materials)
        if not materials:
            continue
        (material,) = materials
        (asset,) = index.assets
        ns = "{http://www.w3.org/1999/xlink}"
        assert material.get(ns + "href") == f"https://doi.org/{doi}-supplement"
        suffix = material.get(ns + "title")
        found.append(suffix)
        expected = landing + doi.split("/")[1] + "-supplement." + suffix
        page_root = BeautifulSoup(page, "lxml")
        controls = page_root.select(f'ul.additional_info a[href="{expected}"]')
        assert len(controls) == 3
        assert asset["url"] == expected and asset["archive_state"] == "not_archived"
        (span,) = rows[0]["occurrences"]
        item = files["supplementary.md"][span["start_byte"] : span["end_byte"]]
        assert markdown_soup(item.decode()).a["href"] == expected
        assert [o["role"] for o in asset["origins"]] == [
            "definition",
            "reference",
            "reference",
        ]
        assert asset["caption"] == controls[-1].parent.nobr.get_text(strip=True)
        if doi == acp:
            entries = index._sources.attachments["primary"]
            index._sources.attachments["primary"] = entries[1:]
            issues = audit_supplementary(index, "copernicus")["checks"]["issues"]
            assert any(i["code"] == "source_entry_missing" for i in issues)
    assert sorted(found) == ["pdf"] * 5 + ["zip"]


def test_essd_appendix_figure_locations_and_download_scope(tmp_path, monkeypatch):
    import json

    from paper_fetch.providers import copernicus
    from paper_fetch.providers.base import RawFulltextPayload
    from paper_fetch.runtime import RuntimeContext
    from tests.support._paper_fetch_support import FixtureHtmlTransport

    doi = "10.5194/essd-18-8865-2026"
    root, content, article, files = _captured_xml(doi, tmp_path)
    href = "{http://www.w3.org/1999/xlink}href"
    app = root.find("./back/app-group/app")
    main = root.findall("./body//fig")
    figures = app.findall("fig")
    assert (len(main), len(figures)) == (6, 11)
    body = [(n.get("id"), "body", n.find("graphic").get(href)) for n in main]
    extra = [(n.get("id"), "appendix", n.find("graphic").get(href)) for n in figures]
    planned = []

    def record_plan(kind, transport, *, assets, **kwargs):
        planned.extend((a["anchor_key"], a["section"], a["url"]) for a in assets)
        return copernicus.empty_asset_results()

    monkeypatch.setattr(copernicus, "download_assets", record_plan)
    transport = FixtureHtmlTransport({})
    client = copernicus.CopernicusClient(transport, {})
    payload = RawFulltextPayload(provider="copernicus", content=content)
    with RuntimeContext(env={}, transport=transport) as context:
        for profile, expected in [("none", []), ("body", body), ("all", body + extra)]:
            planned.clear()
            client.download_related_assets(
                doi,
                {"doi": doi},
                payload,
                tmp_path,
                asset_profile=profile,
                context=context,
            )
            assert planned == expected
    assert not transport.calls

    (section,) = (s for s in article.sections if s.kind == "appendix")
    assert section.heading == " ".join(app.findtext("label").split()) == "Appendix A"
    rows = [
        o
        for o in json.loads(files["objects.json"])["objects"]
        if o["region"] == "appendix"
    ]
    native = [n for n in app if n.tag in {"table-wrap", "fig"}]
    assert [n.get("id") for n in native] == [
        "TA1",
        *(f"FA{i}" for i in range(1, 12)),
    ]
    end = 0
    for node, row in zip(native, rows, strict=True):
        obj = article.object_registry.objects[row["object_id"]]
        assert obj.region == "appendix"
        assert obj.source_anchor == row["source_anchor"] == node.get("id")
        assert obj.section_id == row["section_id"] == section.section_id
        role = "table_body" if node.tag == "table-wrap" else "inline_media"
        (span,) = (x for x in row["occurrences"] if x["role"] == role)
        assert span["section_id"] == section.section_id
        assert end <= span["start_byte"] < span["end_byte"]
        end = span["end_byte"]
        piece = markdown_soup(files["body.md"][span["start_byte"] : end].decode())
        if role == "table_body":
            assert len(piece.select("tr")) == 25
            assert [cell.text for cell in piece.select("th")] == [
                "Model",
                "Reference",
            ]
        else:
            assert piece.img["src"] == node.find("graphic").get(href)


def test_gmd_appendix_table_stays_between_paragraphs_in_its_subsection(tmp_path):
    import json

    root, _, article, files = _captured_xml("10.5194/gmd-9-1937-2016", tmp_path)
    app, empty = root.findall("./back/app-group/app")
    assert not "".join(empty.itertext()).strip()
    source = app.find("sec[@id='App1.Ch1.S1.SS2']")
    table = source.find("table-wrap[@id='App1.Ch1.T1']")
    appendix = [s for s in article.sections if s.kind == "appendix"]
    assert len(appendix) == 1 + len(app.findall(".//sec"))
    assert all(s.region == "appendix" for s in appendix)
    parent, child = appendix[0], appendix[-1]
    assert parent.heading == app.findtext("title")
    assert child.heading == source.findtext("title")
    assert child.parent_id == parent.section_id
    (obj,) = (
        o for o in article.object_registry.objects.values() if o.region == "appendix"
    )
    assert obj.source_anchor == table.get("id") and obj.section_id == child.section_id
    objects = json.loads(files["objects.json"])["objects"]
    (row,) = (o for o in objects if o["object_id"] == obj.object_id)
    (origin,) = row["origins"]
    assert origin["region"] == row["region"] == "appendix"
    assert origin["source"]["node_path"] == (
        "/article[1]/back[1]/app-group[1]/app[1]/sec[2]/table-wrap[1]"
    )
    caption, grid = row["occurrences"]
    assert (caption["role"], grid["role"]) == ("description", "table_body")
    assert caption["section_id"] == grid["section_id"] == child.section_id
    sections = json.loads(files["sections.json"])["sections"]
    (scope,) = (s for s in sections if s["section_id"] == child.section_id)
    assert scope["kind"] == scope["region"] == "appendix"
    assert scope["parent_id"] == parent.section_id
    body = files["body.md"]
    assert body[caption["start_byte"] : caption["end_byte"]].decode() == table.findtext(
        "caption/p"
    )
    rows = markdown_soup(body[grid["start_byte"] : grid["end_byte"]].decode()).select(
        "tr"
    )
    assert len(rows) == 8 and all(len(r.select("th, td")) == 4 for r in rows)
    before = body[scope["start_byte"] : caption["start_byte"]].decode()
    after = body[grid["end_byte"] : scope["end_byte"]].decode()
    assert before.rstrip().endswith(
        "could cause a discontinuity in land carbon at the branch point."
    )
    assert after.lstrip().startswith(
        "As described in Sect. A1.2, the 1850 *esm-piControl*"
    )


def test_gmd_abstract_and_body_lists_notes_and_table_breaks(tmp_path):
    import json
    from dataclasses import replace

    from paper_fetch.models.segments import ListBlock, Paragraph
    from tests.support.verification.source_audit import audit_source

    root, content, article, files = _captured_xml("10.5194/gmd-9-1937-2016", tmp_path)
    body = files["body.md"]
    soup = markdown_soup(body.decode())
    visible = " ".join(soup.get_text().split())
    (abstract,) = (s for s in article.sections if s.kind == "abstract")
    lead, bullets, resumed = abstract.segments
    assert isinstance(lead, Paragraph) and isinstance(resumed, Paragraph)
    assert isinstance(bullets, ListBlock) and len(bullets.items) == 3
    source = root.find("./front/article-meta/abstract/p/list")
    questions = [" ".join("".join(n.itertext()).split()) for n in source]
    assert [
        li.get_text(strip=True) for li in soup.select("ul")[0].select("li")
    ] == questions
    continuation = " ".join(source.tail.split())[:72]
    assert visible.index(questions[-1]) < visible.index(continuation)
    (notes,) = (s for s in article.sections if s.heading == "Notes")
    assert notes.source_selector == "./body//fn"
    note = root.find("./body//fn[@id='Ch1.Footn1']")
    original = " ".join("".join(note.itertext()).split())
    following = " ".join(note.tail.split())[:80]
    assert visible.count(original) == 1
    assert visible.index(following) < visible.index(original)
    assert "forcing<sup>1</sup> " + following in body.decode()
    assert [len(n.select("li")) for n in soup.select("ul")] == [3, 8, 2, 8]

    tables = [
        o for o in json.loads(files["objects.json"])["objects"] if o["kind"] == "table"
    ]
    assert len(tables) == 5
    breaks = []
    for raw, obj in zip(root.iter("table-wrap"), tables, strict=True):
        assert obj["source_anchor"] == raw.get("id")
        (part,) = [o for o in obj["occurrences"] if o["role"] == "table_body"]
        span = body[part["start_byte"] : part["end_byte"]].decode()
        expected = [
            n
            for n in raw.iter("{urn:paper-fetch:xml}instruction")
            if n.get("data") == r"\hack{\hfill\break}"
        ]
        assert len(markdown_soup(span).select("table br")) == len(expected)
        breaks.append(len(expected))
    assert breaks == [3, 27, 28, 19, 17]
    assert "other <br>CMIP6 experiments." in body.decode()
    assert r"\hack{" not in visible

    short = replace(
        bullets,
        items=bullets.items[:-1],
        explicit_markers=bullets.explicit_markers[:-1],
    )
    for damaged in (
        (lead, short, resumed),
        (lead, bullets),
    ):
        abstract.segments = damaged
        issues = audit_source(content, article)["checks"]["issues"]
        assert any(
            i["code"] == "inline_semantics_lost" and "/abstract[" in i["source"]
            for i in issues
        )
    abstract.segments = (lead, bullets, resumed)
    (section,) = (
        s
        for s in article.sections
        if s.kind == "body"
        and any(isinstance(block, ListBlock) for block in s.segments)
    )
    continuation = next(
        p
        for p in section.segments
        if isinstance(p, Paragraph)
        and p.source.node_path.endswith("/sec[3]/p[6]")
        and p.content[0].source.role == "tail"
    )
    intact = section.segments
    for damaged in (continuation.content[:2], continuation.content[::2]):
        section.segments = tuple(
            replace(p, content=damaged) if p is continuation else p for p in intact
        )
        issues = audit_source(content, article)["checks"]["issues"]
        assert any(i["code"] == "inline_semantics_lost" for i in issues)
    section.segments = intact
    notes.segments = notes.segments[1:]
    issues = audit_source(content, article)["checks"]["issues"]
    assert any(i["code"] == "footnote_marker_mismatch" for i in issues)

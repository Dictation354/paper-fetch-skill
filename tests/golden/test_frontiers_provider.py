from __future__ import annotations

import re
from itertools import pairwise

from tests.golden_corpus import (
    build_article_from_fixture,
    golden_corpus_fixture_for_doi,
)
from tests.support.markdown_presentation import markdown_soup

DOI = "10.3389/fmars.2023.1101972"
IMAGE_URL = "https://www.frontiersin.org/files/Articles/1101972/xml-images/fmars-10-1101972-g001.webp"
TARGET_DOI = "10.3389/fpls.2020.01216"


def test_real_fmars_figure_and_scoc_equation() -> None:
    # Read the registered original.xml, not the constructed _frontiers_xml().
    article = build_article_from_fixture(golden_corpus_fixture_for_doi(DOI))
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )
    figure = next(
        a for a in article.assets if a.kind == "figure" and a.download_url == IMAGE_URL
    )
    assert "Effects of temperature and pH on the survival rate" in figure.caption
    assert "6-week incubation period" in figure.caption
    image = f"![Figure 1]({IMAGE_URL})"
    assert markdown.count(image) == 1
    assert (
        markdown.index("**Figure 1**")
        < markdown.index("Effects of temperature and pH on the survival rate")
        < markdown.index(image)
    )
    # M1 consists of the product of two fractions, dC/dt and V/A.
    from tests.support.canonical_content import comparable_cell

    equation = re.search(r"\*\*\(1\)\*\*\s*\$\$(.*?)\$\$", markdown, re.S)
    assert equation and comparable_cell(
        r"\text{SCOC =}\frac{dC}{dt}\frac{V}{A}"
    ) == comparable_cell(equation[1])
    assert "V is the volume of the overlying water" in markdown
    assert "A is the sediment surface area" in markdown


def test_real_fmars_treatment_table_preserves_species_and_cells() -> None:
    article = build_article_from_fixture(golden_corpus_fixture_for_doi(DOI))
    markdown = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )
    rows = markdown_soup(markdown).table.select("tr")
    assert rows[0].th["colspan"] == "5"
    assert rows[0].em.text == "Lanice conchilega"
    assert [c.text for c in rows[1].select("th")] == [
        "Treatment",
        "Control",
        "Acidification",
        "Temperature",
        "Climate Change",
    ]
    assert rows[11].td["colspan"] == "5" and rows[11].em.text == "Abra alba"
    for row, measurements in [
        (rows[2], ["18.3 ± 0.8", "19.4 ± 0.9", "21.1 ± 0.9", "21.9 ± 1.4"]),
        (rows[12], ["19.3 ± 0.5", "19.4 ± 0.4", "22.1 ± 0.8", "22.4 ± 0.7"]),
    ]:
        assert row.td.strong.text == "Temperature (° C)"
        assert [c.text for c in row.select("td")[1:]] == measurements
    assert rows[5].td.strong.find("sub").text == "2"
    assert [c.text for c in rows[5].select("td")] == [
        "pCO2 (μatm)",
        "496.3 ± 65.0",
        "1515.7 ± 420.5",
        "488.4 ± 67.8",
        "1297.2 ± 195.2",
    ]


def test_fpls_table_notes_keep_original_paragraph_boundaries():
    import xml.etree.ElementTree as ET

    fixture = golden_corpus_fixture_for_doi(TARGET_DOI)
    source = ET.parse(fixture.raw_path)
    tables = source.findall(".//table-wrap")
    markdown = build_article_from_fixture(fixture).to_ai_markdown(
        max_tokens="full_text"
    )
    for table, next_table in pairwise(tables):
        paragraphs = table.findall("./table-wrap-foot/p")
        assert len(paragraphs) == 2
        before = "".join(paragraphs[0].itertext()).strip().rsplit(". ", 1)[-1]
        marker = paragraphs[1].find("sup")
        assert marker is not None
        content = markdown.split(f"\n**{table.findtext('label')}**\n")[1].split(
            f"\n**{next_table.findtext('label')}**\n"
        )[0]
        assert content.count(f"{before}\n\n<sup>{marker.text}</sup>{marker.tail}") == 1
    assert len(tables) == 3


def test_frontiers_float_owners_and_api_attachments_from_archived_inputs(tmp_path):
    import json
    import xml.etree.ElementTree as ET

    from paper_fetch.models.codec import article_from_payload
    from tests.support.replay import freeze_reading_artifacts

    for doi in (DOI, TARGET_DOI):
        fixture = golden_corpus_fixture_for_doi(doi)
        xml = ET.parse(fixture.raw_path)
        original = build_article_from_fixture(fixture)
        article = article_from_payload(original.to_dict())
        assert article is not None
        files, checks = freeze_reading_artifacts(
            article,
            tmp_path / doi.split("/")[1],
            "all",
            root=tmp_path,
            operation="index",
        )
        assert not checks.issues
        objects = json.loads(files["objects.json"])["objects"]
        sections = {s.section_id: s for s in article.sections}
        indexed = {
            s["section_id"]: s for s in json.loads(files["sections.json"])["sections"]
        }
        for sponsor in xml.findall("front/article-meta/contract-sponsor"):
            [funding] = [
                f for f in article.metadata.funding if f.funding_id == sponsor.get("id")
            ]
            [term] = sponsor.findall("named-content[@content-type='fundref-id']")
            assert sponsor.text and term.text
            assert funding.source_text == "".join(sponsor.itertext()).strip()
            assert funding.agency == sponsor.text
            [part] = [
                s
                for s in article.sections
                if s.source_selector and xml.find(s.source_selector) is sponsor
            ]
            assert (
                part.kind == "back_matter"
                and part.text == sponsor.text + " " + term.text
            )
            span = indexed[part.section_id]
            assert (
                files["body.md"][span["start_byte"] : span["end_byte"]].decode().strip()
                == "## Funding\n\n" + part.text
            )
        owners = {
            node: section
            for section in xml.findall("./body//sec")
            for node in section
            if node.tag in {"fig", "table-wrap"} and node.get("position") == "float"
        }
        floats = [o for o in objects if o["kind"] in {"figure", "table"}]
        position = 0
        for node, obj in zip(owners, floats, strict=True):
            assert obj["source_anchor"] == node.get("id")
            raw_label = node.findtext("label")
            assert raw_label
            label = raw_label.replace("\xa0", " ")
            assert obj["label"] == label
            section = sections[obj["section_id"]]
            assert section.source_selector
            assert xml.find(section.source_selector) is owners[node]
            role = "table_body" if node.tag == "table-wrap" else "inline_media"
            [mark] = [r for r in obj["occurrences"] if r["role"] == role]
            assert mark["section_id"] == section.section_id
            assert position <= mark["start_byte"] < mark["end_byte"]
            fragment = files["body.md"][mark["start_byte"] : mark["end_byte"]].decode()
            if node.tag == "fig":
                assert fragment.startswith(f"![{label}](")
            else:
                assert len(markdown_soup(fragment).select("tr")) == len(
                    node.findall("table//tr")
                )
            position = mark["end_byte"]

        for ref, entry in zip(
            xml.findall(".//ref-list/ref"), article.references, strict=True
        ):
            identifier = ref.findtext('.//pub-id[@pub-id-type="doi"]')
            if identifier:
                assert entry.canonical_doi == identifier.lower()

        attachments = [o for o in objects if o["kind"] == "attachment"]
        if doi == DOI:
            api = fixture.raw_path.parent / "acquisition/supplemental-data.json"
            [record] = json.loads(api.read_text())
            assert record["name"] == "Table 1.DOCX"
            target = record["downloadUrl"]
        else:
            target = fixture.landing_url + "#supplementary-material"
        for node, obj in zip(
            xml.findall(".//supplementary-material"), attachments, strict=True
        ):
            assert obj["source_anchor"] == node.get("id")
            child = indexed[obj["section_id"]]
            parent = indexed[child["parent_id"]]
            source_parent = xml.find(parent["source_selector"])
            assert source_parent is not None and node in source_parent
            assert (
                parent["subtree_start_byte"]
                <= child["start_byte"]
                < child["end_byte"]
                <= parent["subtree_end_byte"]
            )
            [representation] = obj["representations"]
            assert representation["source_locator"]["url"] == target
            [mark] = [r for r in obj["occurrences"] if r["role"] == "attachment"]
            saved = files["body.md"][mark["start_byte"] : mark["end_byte"]].decode()
            [link] = markdown_soup(saved).select("a[href]")
            assert link["href"] == target
            assert link.text == node.get("{http://www.w3.org/1999/xlink}href")


def _read_frontiers_index(doi, tmp_path):
    """Replay the exact public XML and the separate published file index."""
    import json
    import xml.etree.ElementTree as ET

    from paper_fetch.artifacts import ArtifactStore
    from paper_fetch.cli.reextract import _rediscover_materials
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.providers.frontiers import FrontiersClient
    from paper_fetch.providers.supplementary import fetch_provider_supplementary
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.source_snapshot import SourceSnapshotBundle
    from paper_fetch.workflow.acceptance.source_audit import (
        audit_source as audit_runtime,
    )
    from tests.golden_criteria import golden_criteria_asset
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
    from tests.support.replay import freeze_reading_artifacts
    from tests.support.verification.source_audit import audit_source

    provenance = golden_criteria_asset(doi, "acquisition/provenance.json")
    primary, api = json.loads(provenance.read_bytes())["records"]
    url = primary["requested_url"]
    api_url = api["requested_url"]
    source = golden_criteria_asset(doi, primary["body_file"]).read_bytes()
    data = golden_criteria_asset(doi, api["body_file"]).read_bytes()
    xml = ET.fromstring(source)
    assert xml.findtext("front/article-meta/article-id[@pub-id-type='doi']") == doi
    transport = FixtureHtmlTransport(
        {
            url: http_response(url, source, "text/xml"),
            api_url: http_response(api_url, data, "application/json"),
        }
    )
    metadata = {"doi": doi, "landing_page_url": url.removesuffix("/xml") + "/full"}
    client = FrontiersClient(transport, {})
    result = client.fetch_result(
        doi,
        metadata,
        None,
        asset_profile="all",
        artifact_store=ArtifactStore.from_download_dir(None, artifact_mode="none"),
    )
    article = article_from_payload(result.article.to_dict())
    assert article is not None and result.content is not None
    bundle = SourceSnapshotBundle.capture("frontiers", doi, metadata, result.content)
    assert (
        bundle.primary == source and bundle.resources["supplemental-data.json"] == data
    )
    offline = FixtureHtmlTransport({})
    with RuntimeContext(env={}, transport=offline, artifact_mode="none") as context:
        adapter = FrontiersClient(offline, {})
        payload = extract_source_payload(adapter, bundle, context)
        replayed = _rediscover_materials(bundle, adapter, payload, "index")
        replay = adapter.to_article_model(metadata, payload, context=context)
    assert not offline.calls
    assert article.to_ai_markdown(
        asset_profile="all", include_refs="all", max_tokens="full_text"
    ) == replay.to_ai_markdown(
        asset_profile="all", include_refs="all", max_tokens="full_text"
    )

    with RuntimeContext(env={}, transport=transport, artifact_mode="none") as context:
        index, _ = fetch_provider_supplementary(
            client, doi, metadata, None, context=context
        )
    assert [c["url"] for c in transport.calls] == [
        url,
        metadata["landing_page_url"],
        api_url,
    ] * 2
    entries = json.loads(data)
    expected = (
        entries[0]["downloadUrl"]
        if entries
        else metadata["landing_page_url"] + "#supplementary-material"
    )
    attached = article.diagnostics["attached_supplementary"]
    assert attached["discovery_complete"] is index.discovery_complete is bool(entries)
    [file_control] = [
        n
        for n in xml.iter("supplementary-material")
        if n.get("{http://www.w3.org/1999/xlink}href")
    ]
    assert replayed.discovery_complete is bool(entries)
    assert replayed.discovery_status == index.discovery_status
    assert [f["reason"] for f in replayed.discovery_failures] == (
        [] if entries else ["supplementary_url_unresolved"]
    )
    for controls in (attached["assets"], index.assets, replayed.assets):
        [control] = controls
        assert (
            control["anchor_key"] == file_control.get("id")
            and control["url"] == expected
        )
    for model in (article, replay):
        assert model.object_registry is not None
        [file] = [
            o for o in model.object_registry.objects.values() if o.kind == "attachment"
        ]
        assert file.representations[0].source_locator["url"] == expected

    files, checks = freeze_reading_artifacts(
        article, tmp_path / "index", "all", root=tmp_path, operation="index"
    )
    assert [issue.code for issue in checks.issues] == (
        [] if entries else ["discovery_incomplete"]
    )
    assert markdown_soup(files["supplementary.md"].decode()).a["href"] == expected
    sections = json.loads(files["sections.json"])["sections"]
    objects = json.loads(files["objects.json"])["objects"]
    materials = [o for o in objects if o["region"] == "supplementary"]
    [owner] = [s for s in sections if s["kind"] == "supplementary" and s["heading"]]
    children = [s for s in sections if s["parent_id"] == owner["section_id"]]
    assert [s["section_id"] for s in children] == [o["section_id"] for o in materials]
    assert owner["subtree_end_byte"] == children[-1]["end_byte"]
    assert [xml.find(s["source_selector"]) for s in children] == xml.findall(
        ".//supplementary-material"
    )
    missing = [
        material.get("id")
        for material in xml.iter("supplementary-material")
        if material.find("table-wrap") is not None
        and material.find("table-wrap/table") is None
    ]
    runtime = audit_runtime(result.content, article)["checks"]["issues"]
    assert article.object_registry is not None
    assert [
        article.object_registry.objects[i["target"]].source_anchor
        for i in runtime
        if i["code"] == "table_body_missing"
    ] == missing
    issues = audit_source(result.content, article)["checks"]["issues"]
    return xml, article, files["body.md"], sections, objects, issues


def test_frontiers_jats13_role_links_graphic_descriptions_and_files(tmp_path):
    from urllib.parse import unquote

    xml, article, body, sections, objects, issues = _read_frontiers_index(
        "10.3389/feart.2026.1804039", tmp_path
    )
    assert not issues and xml.get("dtd-version") == "1.3"
    final_child = xml.find("body/sec[@id='s6']/sec[@id='s6-1']")
    [section] = [s for s in sections if s["source_selector"] == "./body/sec[6]/sec[1]"]
    assert xml.find(section["source_selector"]) is final_child
    assert (
        section["kind"] == "body"
        and section["heading"] == "6.1 Limitations and future research"
    )
    roles = [s for s in sections if "/role[" in (s["source_selector"] or "")]
    assert len(roles) == 3
    for source, author, record, span in zip(
        xml.findall("front/article-meta/contrib-group/contrib/role"),
        article.metadata.author_records,
        article.metadata.contributions,
        roles,
        strict=True,
    ):
        assert xml.find(span["source_selector"]) is source
        uri = source.get("vocab-term-identifier")
        assert record.links == [uri] and record.author_ids == [author.author_id]
        assert author.contribution_ids == [record.record_id]
        saved = markdown_soup(body[span["start_byte"] : span["end_byte"]].decode())
        assert author.display_name in saved.text
        assert saved.a.text == source.text == record.source_text
        assert unquote(saved.a["href"]) == uri

    figures = [o for o in objects if o["kind"] == "figure"]
    assert len(figures) == 11
    for source, obj in zip(xml.iter("fig"), figures, strict=True):
        assert obj["source_anchor"] == source.get("id")
        assert obj["label"] == source.findtext("label")
        alt = source.findtext("graphic/alt-text")
        assert alt and obj["source_alt"] == " ".join(alt.split())
        [caption] = [u for u in obj["occurrences"] if u["role"] == "description"]
        [image] = [u for u in obj["occurrences"] if u["role"] == "inline_media"]
        assert caption["section_id"] == image["section_id"] == obj["section_id"]
        assert caption["end_byte"] <= image["start_byte"]
        assert (
            body[: caption["start_byte"]]
            .rstrip()
            .endswith(f"**{obj['label']}**".encode())
        )
        printed = body[caption["start_byte"] : caption["end_byte"]].decode()
        assert (
            markdown_soup(printed).text.strip()
            == "".join(source.find("caption").itertext()).strip()
        )
    assert (
        len(xml.findall(".//ref-list/ref/mixed-citation"))
        == len(article.references)
        == 97
    )


def test_frontiers_nlm_material_table_captions_and_printed_reference_ids(tmp_path):
    xml, article, body, sections, objects, issues = _read_frontiers_index(
        "10.3389/fmicb.2011.00094", tmp_path
    )
    assert not xml.get("dtd-version")
    [declaration] = [s for s in sections if s["source_selector"] == "./body/sec[5]"]
    assert declaration["kind"] == "back_matter"
    assert (
        declaration["heading"]
        == xml.findtext("body/sec[5]/title")
        == "Conflict of Interest Statement"
    )
    tables = [
        o for o in objects if o["kind"] == "table" and o["region"] == "supplementary"
    ]
    assert [t["source_anchor"] for t in tables] == ["TS1", "TS2", "TS3"]
    assert {i["code"] for i in issues} == {"table_body_missing"}
    assert {i["target"] for i in issues} == {t["object_id"] for t in tables}
    assert article.quality.semantic_losses.table_semantic_loss_count == 3
    for obj in tables:
        wrapper = xml.find(f".//supplementary-material[@id='{obj['source_anchor']}']")
        source = wrapper.find("table-wrap")
        assert source.get("id") is None and source.find("table") is None
        assert obj["label"] == source.findtext("label")
        assert obj["table_body_status"] == "missing" and not obj["parts"]
        assert not obj["representations"]
        [mark] = [u for u in obj["occurrences"] if u["role"] == "description"]
        saved = body[mark["start_byte"] : mark["end_byte"]].decode()
        assert (
            markdown_soup(saved).text.strip()
            == "".join(source.find("caption").itertext()).strip()
        )
        # One source mention prints S3 but explicitly points at TS1.
        labels = [
            markdown_soup(body[u["start_byte"] : u["end_byte"]].decode()).a.text
            for u in obj["occurrences"]
            if u["role"] == "cross_reference"
        ]
        assert labels == [
            n.text for n in xml.findall(f".//xref[@rid='{wrapper.get('id')}']")
        ]

    visible = markdown_soup(body.decode()).text
    paged = paired = 0
    for source, ref in zip(
        xml.findall("back/ref-list/ref/citation"), article.references, strict=True
    ):
        for left, right in pairwise(source):
            if right.tag != "pub-id":
                continue
            if left.tag == "pub-id":
                assert left.tail is None
                paired += 1
            else:
                assert left.tag in {"fpage", "lpage"} and left.tail == "."
                paged += 1
            printed = left.text + (left.tail or "") + " " + right.text
            assert printed in markdown_soup(ref.raw).text and printed in visible
    assert (paged, paired) == (77, 52)


def test_frontiers_legacy_file_number_and_original_empty_index(tmp_path):
    """The XML, page and both file indexes are real. Only the 302 is simulated."""
    import hashlib
    import json
    import xml.etree.ElementTree as ET
    from dataclasses import asdict, replace
    from pathlib import PurePosixPath

    from bs4 import BeautifulSoup

    from paper_fetch.artifacts import ArtifactStore
    from paper_fetch.cli.reextract import _rediscover_materials
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.providers.frontiers import FrontiersClient
    from paper_fetch.providers.supplementary import fetch_provider_supplementary
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.source_snapshot import SourceSnapshotBundle
    from tests.golden_criteria import golden_criteria_asset
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response
    from tests.support.replay import freeze_reading_artifacts
    from tests.support.verification.source_audit import audit_source

    doi = "10.3389/fmars.2019.00227"
    catalog = golden_criteria_asset(doi, "acquisition/provenance.json")
    primary, page, old, new = json.loads(catalog.read_bytes())["records"]
    url, landing, suffix_api, page_api = (
        r["requested_url"] for r in (primary, page, old, new)
    )
    source, html, empty, full = (
        golden_criteria_asset(doi, r["body_file"]).read_bytes()
        for r in (primary, page, old, new)
    )
    xml = ET.fromstring(source)
    soup = BeautifulSoup(html, "html.parser")
    assert xml.findtext('front/article-meta/article-id[@pub-id-type="doi"]') == doi
    assert soup.select_one('meta[name="citation_doi"]')["content"] == doi
    assert soup.select_one('link[rel="canonical"]')["href"] == landing
    assert soup.find("a", href=url)
    assert soup.select_one('meta[name="citation_firstpage"]')["content"] == "440991"
    assert suffix_api.endswith("/00227/supplemental-data") and json.loads(empty) == []
    assert page_api.endswith("/440991/supplemental-data")
    [entry] = json.loads(full)
    [control] = xml.findall(".//supplementary-material")
    href = "{http://www.w3.org/1999/xlink}href"
    filename = control.get(href)
    assert filename == entry["name"].replace(" ", "_") == "Data_Sheet_1.docx"
    assert f"/articles/440991/file/{filename}/" in entry["downloadUrl"]
    legacy = f"https://www.frontiersin.org/articles/{doi}/full"
    observations = []
    for mode in ("historical", "discovered", "xml_first"):
        numbered = mode != "historical"
        api, data = (page_api, full) if numbered else (suffix_api, empty)
        target = (
            entry["downloadUrl"] if numbered else landing + "#supplementary-material"
        )
        metadata = (
            {"doi": doi}
            if mode == "discovered"
            else {"doi": doi, "landing_page_url": landing}
        )
        transport = FixtureHtmlTransport(
            {
                legacy: http_response(
                    legacy,
                    b"",
                    "text/html",
                    status_code=302,
                    headers={"location": landing},
                ),
                **(
                    {landing: http_response(landing, html, "text/html")}
                    if numbered
                    else {}
                ),
                url: http_response(url, source, "text/xml"),
                api: http_response(api, data, "application/json"),
            }
        )
        client = FrontiersClient(transport, {})
        result = client.fetch_result(
            doi,
            metadata,
            None,
            asset_profile="all",
            artifact_store=ArtifactStore.from_download_dir(None, artifact_mode="none"),
        )
        with RuntimeContext(env={}, transport=transport, artifact_mode="none") as ctx:
            separate, _ = fetch_provider_supplementary(
                client, doi, metadata, None, context=ctx
            )
        calls = (
            [legacy, landing, url, page_api]
            if mode == "discovered"
            else [url, landing, api]
        )
        assert [c["url"] for c in transport.calls] == calls * 2
        bundle = SourceSnapshotBundle.capture(
            "frontiers", doi, metadata, result.content
        )
        assert (
            bundle.primary == source
            and bundle.resources["supplemental-data.json"] == data
        )
        if numbered:
            assert bundle.info["parameters"]["frontiers_article_id"] == "440991"
            assert bundle.resources["landing.html"] == html
        else:
            # The earlier snapshot retained this page and used the DOI suffix.
            assert "frontiers_article_id" not in bundle.info["parameters"]
            bundle = replace(
                bundle, resources={**bundle.resources, "landing.html": html}
            )
        offline = FixtureHtmlTransport({})
        with RuntimeContext(env={}, transport=offline, artifact_mode="none") as ctx:
            adapter = FrontiersClient(offline, {})
            raw = extract_source_payload(adapter, bundle, ctx)
            inputs = raw.content.source_inputs.sources.resources
            assert inputs["subresources/supplemental-data.json"].url == api
            replayed = _rediscover_materials(bundle, adapter, raw, "index")
            model = adapter.to_article_model(metadata, raw, context=ctx)
        assert not offline.calls
        attached = result.article.diagnostics["attached_supplementary"]
        assert (
            attached["discovery_complete"]
            is separate.discovery_complete
            is replayed.discovery_complete
            is numbered
        )
        for assets in (attached["assets"], separate.assets, replayed.assets):
            [file] = assets
            assert file["anchor_key"] == control.get("id") == "SM1"
            assert file["source_href"] == filename and file["url"] == target
        model.diagnostics["attached_supplementary"] = asdict(replayed)
        article = article_from_payload(json.loads(model.to_json()))
        assert article.object_registry == model.object_registry
        issues = audit_source(raw.content, article, materials=replayed)["checks"][
            "issues"
        ]
        assert [i["code"] for i in issues] == (
            [] if numbered else ["discovery_incomplete"]
        )
        files, checks = freeze_reading_artifacts(
            article, tmp_path / mode, "all", root=tmp_path, operation="index"
        )
        assert [i.code for i in checks.issues] == (
            [] if numbered else ["discovery_incomplete"]
        )
        body = files["body.md"]
        refs = xml.findall(".//xref[@rid='SM1']")
        assert body.count(target.encode()) == len(refs) + 1 == 6
        assert files["supplementary.md"] == f"- [{filename}](<{target}>)\n".encode()
        objects = json.loads(files["objects.json"])["objects"]
        [material] = [o for o in objects if o["kind"] == "attachment"]
        assert (
            material["source_anchor"] == "SM1" and material["region"] == "supplementary"
        )
        assert (
            material["supplementary"]["source_url_sha256"]
            == hashlib.sha256(target.encode()).hexdigest()
        )
        floats = [o for o in objects if o["kind"] in {"table", "figure"}]
        originals = [n for n in xml.iter() if n.tag in {"table-wrap", "fig"}]
        assert len(originals) == 10
        observed = []
        for node, obj in zip(originals, floats, strict=True):
            anchor = node.get("id")
            assert obj["source_anchor"] == anchor
            role = "inline_media" if node.tag == "fig" else "table_body"
            [mark] = [v for v in obj["occurrences"] if v["role"] == role]
            fragment = body[mark["start_byte"] : mark["end_byte"]]
            if node.tag == "fig":
                src = soup.find(id=anchor, class_="ArticleFigure").select_one(
                    "picture > img"
                )["src"]
                stem = PurePosixPath(node.find("graphic").get(href)).stem
                assert (
                    src
                    == f"https://www.frontiersin.org/files/Articles/440991/xml-images/{stem}.webp"
                )
                assert src.encode() in fragment
            else:
                rendered = markdown_soup(fragment.decode()).select("tr")
                for row, saved in zip(node.findall("table//tr"), rendered, strict=True):
                    assert [" ".join("".join(c.itertext()).split()) for c in row] == [
                        " ".join(c.get_text().split()) for c in saved.select("td,th")
                    ]
            observed.append((obj["object_id"], obj["section_id"], fragment))
        observations.append(observed)
    assert observations[0] == observations[1] == observations[2]

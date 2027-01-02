"""Reviewed NLM 2.3 Frontiers article with an internal id unlike its DOI suffix."""

import re

from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.support.canonical_content import source_reference_text
from tests.support.markdown_presentation import markdown_soup
from tests.support.replay import build_article_from_fixture
from tests.support.reviewed_html_publisher_content import _table_cell
from tests.support.reviewed_publisher_content import _words

DOI = "10.3389/fpls.2020.01216"


def test_real_frontiers_nlm23_structure_prose_references_and_tables():
    fixture = golden_corpus_fixture_for_doi(DOI)
    raw = fixture.raw_path.read_text()
    soup = BeautifulSoup(raw, "xml")
    assert soup.article["dtd-version"] == "2.3"
    assert soup.select_one('article-id[pub-id-type="doi"]').text == DOI
    article = build_article_from_fixture(fixture)
    rendered = article.to_ai_markdown(
        include_refs="all", asset_profile="body", max_tokens="full_text"
    )
    headings = [
        "Introduction",
        "Materials and Methods",
        "Results",
        "Discussion",
        "Conclusion",
        "Data Availability Statement",
        "Author Contributions",
        "Funding",
        "Conflict of Interest",
    ]
    assert [
        n.title.text for n in soup.body.find_all("sec", recursive=False)
    ] == headings
    cursor = 0
    for title in headings[:7]:
        cursor = rendered.index("## " + title, cursor) + len(title)
    for anchor in [
        "Leaf temperature changes with incident light",
        "Chazdon and Pearcy (1986a)",
        "we proposed an empirical method to sequentially correct",
        "concurrent increases in leaf temperature with light",
    ]:
        assert _words(anchor) in _words(rendered)
    refs = soup.select("ref-list ref")
    assert len(refs) == len(article.references) == 56
    for node, ref in zip(refs, article.references, strict=True):
        for label in node.select("label"):
            label.decompose()
        assert _words(source_reference_text(fixture, node)) == _words(
            re.sub(r"^\d+\.\s*", "", ref.raw)
        )
    # All body rows of all three tables, including the complete last table.
    assert len(soup.select("table-wrap")) == 3
    for table, actual in zip(
        soup.select("table-wrap"), markdown_soup(rendered).select("table"), strict=True
    ):
        for row, output in zip(
            table.select("tbody tr"), actual.select("tbody tr"), strict=True
        ):
            cells = row.find_all(["td", "th"], recursive=False)
            saved = output.find_all(["td", "th"], recursive=False)
            for source, target in zip(cells, saved, strict=True):
                if source.find("math"):
                    assert "$" in target.text
                else:
                    assert _table_cell(source.get_text(" ", strip=True)) == _table_cell(
                        target.get_text(" ", strip=True)
                    )
    # Independently transcribed from the actual MathML (not the mechanism XML).
    assert len(soup.select("disp-formula")) == 8
    equations = re.sub(
        r"\s+", "", rendered.replace("∗", r"\ast").replace(r"\exp", "exp")
    )
    assert (
        re.sub(
            r"\s+",
            "",
            r"A(t) = \frac{a_{1} - a_{2}}{1 + e^{(t - t_{0})}/\Delta t_{A}} + a_{2}",
        )
        in equations
    )
    assert (
        re.sub(
            r"\s+",
            "",
            r"V_{c}(t) = V_{\text{c,f}} - (V_{\text{c,f}} - V_{\text{c,ini}}) \ast exp(- t/\tau_{\text{Rubisco}})",
        )
        in equations
    ), re.findall(r"\$\$(.*?)\$\$", rendered, re.S)[-1]


def test_frontiers_article_front_notes_and_attachment_owners_survive_model_roundtrip():
    from paper_fetch.models.codec import article_from_payload
    from tests.support.markdown_presentation import visible_markdown

    for doi in (DOI, "10.3389/fmars.2023.1101972"):
        fixture = golden_corpus_fixture_for_doi(doi)
        xml = BeautifulSoup(fixture.raw_path.read_bytes(), "xml")
        article = article_from_payload(build_article_from_fixture(fixture).to_dict())
        assert article is not None
        md = article.to_ai_markdown(
            include_refs="all", max_tokens="full_text", asset_profile="all"
        )
        notes = xml.select("article-meta > author-notes > fn")
        assert len(notes) == 4
        last = 0
        for index, note in enumerate(notes, 1):
            matches = [
                s
                for s in article.sections
                if s.source_selector
                == f"./front/article-meta/author-notes[1]/fn[{index}]"
            ]
            assert len(matches) == 1 and matches[0].kind == "back_matter"
            assert visible_markdown(matches[0].text) == " ".join(note.stripped_strings)
            last = md.index(matches[0].text, last) + len(matches[0].text)
        assert last < md.index("## Abstract")
        email = xml.select_one("article-meta author-notes email")
        email_href = email.get("xlink:href") or email.get("href")
        if email_href:
            assert email_href in md
        assert article.metadata.keywords == [
            k.get_text(strip=True) for k in xml.select("article-meta > kwd-group > kwd")
        ]
        owner = xml.select_one('back > sec[sec-type="supplementary-material"]')
        section = next(
            s for s in article.sections if s.heading == owner.title.get_text(strip=True)
        )
        assert section.kind == "supplementary"
        last = md.index(section.text)
        rendered_links = BeautifulSoup(MarkdownIt().render(md), "lxml").select(
            "a[href]"
        )
        for index, attachment in enumerate(
            owner.find_all("supplementary-material", recursive=False), 1
        ):
            asset = next(a for a in article.assets if a.anchor_key == attachment["id"])
            assert asset.source_href == (
                attachment.get("xlink:href") or attachment["href"]
            )
            block = next(
                s
                for s in article.sections
                if s.source_selector
                == f"{section.source_selector}/supplementary-material[{index}]"
            )
            assert block.kind == "supplementary"
            (link,) = markdown_soup(block.text).select("a[href]")
            assert link["href"] == asset.original_url and link.text == asset.source_href
            assert md.count(block.text) == 1
            assert [
                a.get_text(strip=True)
                for a in rendered_links
                if a["href"] == asset.original_url
                and asset.source_href in a.get_text(strip=True)
            ] == [asset.source_href]
            last = md.index(block.text, last) + len(block.text)
        if doi == DOI:
            html_path = (
                fixture.raw_path.parent
                / "acquisition/regression-2026-09-16/landing-response.bin"
            )
            landing = BeautifulSoup(html_path.read_bytes(), "lxml")
            controls = landing.select_one("nav.Toolbar").get_text(" ", strip=True)
            assert "Download other format" in controls and "ReadCube" in controls
            assert "Download other format" not in md and "ReadCube" not in md
        else:
            note = xml.select_one('back sec[sec-type="disclaimer"]')
            declaration = next(
                s
                for s in article.sections
                if s.heading == note.title.get_text(strip=True)
            )
            assert declaration.kind == "back_matter"
            assert visible_markdown(declaration.text) == note.p.get_text(
                " ", strip=True
            )


def test_frontiers_author_group_punctuation_appears_once_after_roundtrip():
    from dataclasses import replace

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import Paragraph, Text
    from paper_fetch.xml_security import parse_xml
    from tests.support.replay import replay_with_content
    from tests.support.verification.source_audit import audit_source

    for doi, count in ((DOI, 10), ("10.3389/fmars.2023.1101972", 21)):
        fixture = golden_corpus_fixture_for_doi(doi)
        refs = parse_xml(
            fixture.raw_path.read_bytes(), allow_external_doctype=True
        ).findall(".//ref-list/ref")
        content, original = replay_with_content(fixture)
        article = article_from_payload(original.to_dict())
        assert article is not None
        assert not audit_source(content, article)["checks"]["issues"]
        groups = []
        for index, (ref, model) in enumerate(
            zip(refs, article.references, strict=True)
        ):
            names = ref.find(".//person-group[etal]")
            if names is None:
                continue
            assert names[-1].tag == "etal" and names.tail == ". ("
            year = ref.find(".//year")
            assert year is not None and year.text and year.tail
            printed = year.text + year.tail.split(")", 1)[0]
            assert model.raw.count(f"et al. ({printed})") == 1
            groups.append(index)
        assert len(groups) == count

        # Keep the original XML and put the duplicate stop back into the model.
        index = groups[0]
        reference = article.references[index]
        (block,) = reference.segments
        assert isinstance(block, Paragraph)
        reference.segments = (
            replace(
                block,
                content=tuple(
                    replace(item, value="et al.")
                    if isinstance(item, Text)
                    and item.source.role == "etal"
                    and item.value == "et al"
                    else item
                    for item in block.content
                ),
            ),
        )
        issues = audit_source(content, article)["checks"]["issues"]
        assert any(
            i["gate"] == "G2"
            and i["code"] == "inline_semantics_lost"
            and i["target"] == f"references[{index}]"
            for i in issues
        )


def test_frontiers_saved_landing_renditions_follow_the_xml_objects(tmp_path):
    import json

    from paper_fetch.cli.reextract import _rediscover_materials, offline_context
    from paper_fetch.delivery.contracts import FetchExecutionOptions
    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.providers._replay import extract_source_payload
    from paper_fetch.source_snapshot import SourceSnapshotBundle
    from tests.support.acquired_publisher_inputs import _record
    from tests.support.replay import freeze_reading_artifacts, replay_with_content
    from tests.support.verification.source_audit import audit_source

    fixture = golden_corpus_fixture_for_doi(DOI)
    content, original = replay_with_content(fixture)
    record, page = _record(
        DOI, "acquisition/regression-2026-09-16/landing-response.bin"
    )
    assert record["final_url"] == fixture.landing_url
    content.source_inputs.add_resource(
        "landing.html", page, fixture.landing_url, "html"
    )
    assert not audit_source(content, original)["checks"]["issues"]

    metadata = {"doi": DOI, "landing_page_url": fixture.landing_url}
    bundle = SourceSnapshotBundle.capture("frontiers", DOI, metadata, content)
    before = bundle.digest()
    with offline_context(tmp_path, FetchExecutionOptions(asset_profile="all")) as ctx:
        client = ctx.get_clients()["frontiers"]
        payload = extract_source_payload(client, bundle, ctx)
        index = _rediscover_materials(bundle, client, payload, "index")
        model = client.to_article_model(metadata, payload, context=ctx)
        restored = article_from_payload(json.loads(model.to_json()))
        assert not ctx.transport.attempted
    assert bundle.digest() == before
    # This archived capture has six XML controls and no published API response.
    assert "supplemental-data.json" not in bundle.resources
    assert not index.discovery_complete and index.discovery_status == "incomplete"
    controls = BeautifulSoup(bundle.primary, "xml").select("supplementary-material")
    assert len(controls) == 6
    assert [a["anchor_key"] for a in index.assets] == [n["id"] for n in controls]
    assert [(f["reason"], f["source_href"]) for f in index.discovery_failures] == [
        ("source_entry_missing", n["xlink:href"]) for n in controls
    ]
    assert restored is not None and restored.object_registry == original.object_registry
    audit = audit_source(payload.content, restored)
    assert (
        "subresources/landing.html" in payload.content.source_inputs.sources.resources
    )
    assert not audit["checks"]["issues"]

    files, checks = freeze_reading_artifacts(
        restored, tmp_path / "read", "all", root=tmp_path, operation="index"
    )
    assert checks.publication.delivery_verified and not checks.issues
    objects = json.loads(files["objects.json"])["objects"]
    landing = BeautifulSoup(page, "html.parser")
    figures = landing.select(".ArticleContent .ArticleFigure")
    assert len(figures) == 5
    for panel, obj in zip(
        figures, [o for o in objects if o["kind"] == "figure"], strict=True
    ):
        url = panel.select_one("picture img")["src"]
        assert obj["source_anchor"] == panel["id"]
        assert "/files/Articles/569407/xml-images/" in url
        assert obj["representations"][0]["source_locator"]["url"] == url
        [mark] = [m for m in obj["occurrences"] if m["role"] == "inline_media"]
        assert url.encode() in files["body.md"][mark["start_byte"] : mark["end_byte"]]

    # The three empty HTML slots have MathML in the XML, at im7, im8 and im12.
    formulas = {}
    for obj in objects:
        if obj["kind"] == "table":
            [mark] = [m for m in obj["occurrences"] if m["role"] == "table_body"]
            body = files["body.md"][mark["start_byte"] : mark["end_byte"]].decode()
            formulas[obj["source_anchor"]] = body.split("$")[1::2]
    assert formulas == {
        "T1": [r"\frac{dA}{dt}_{\max }", r"\frac{dg}{dt}_{\max }"],
        "T2": [],
        "T3": [r"\frac{dA}{dt}_{\max }"],
    }

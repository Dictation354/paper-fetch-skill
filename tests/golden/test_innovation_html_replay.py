"""Replay both publisher responses and compare delivery to the untouched DOM."""

import hashlib
import json
import os
import re
from dataclasses import asdict
from unittest.mock import Mock

import pytest
from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from paper_fetch.delivery.receipts import save_reading_artifacts
from paper_fetch.models.codec import article_from_payload
from paper_fetch.models.schema import RenderOptions
from paper_fetch.models.segments import ListBlock, MathInline, walk_content
from paper_fetch.providers._replay import extract_source_payload
from paper_fetch.providers.innovation import InnovationClient
from paper_fetch.runtime import RuntimeContext
from paper_fetch.source_snapshot import SourceSnapshotBundle
from paper_fetch.workflow.acceptance.source_audit import (
    audit_source as production_audit,
)
from paper_fetch.workflow.rendering import build_fetch_envelope
from tests.golden_criteria import golden_criteria_asset
from tests.support.acquired_publisher_inputs import capture_records, captured_body
from tests.support.replay import freeze_reading_artifacts
from tests.support.scientific_content import scientific_text_key
from tests.support.verification.source_audit import audit_source

DOIS = ("10.59717/j.xinn-geo.2023.100034", "10.59717/j.xinn-energy.2025.100120")


def response(doi, filename):
    return {
        "url": (
            "https://www.the-innovation.org/article/doi/" + doi
            if filename == "landing.html"
            else "https://www.the-innovation.org/data/article/html-content"
        ),
        "headers": {},
        "body": golden_criteria_asset(doi, filename).read_bytes(),
    }


@pytest.mark.parametrize("doi", DOIS)
def test_unloaded_landing_page_is_limited(doi):
    landing = response(doi, "landing.html")
    page = BeautifulSoup(landing["body"], "lxml")
    shell = page.select_one("#FullText")
    assert (
        shell.select_one("img")
        and not shell.select_one("p")
        and page.select_one("#References tr")
    )
    # Replay the page's actual unloaded target as the empty body variant.
    body = {
        "url": landing["url"],
        "body": json.dumps({"htmlContent": shell.decode_contents()}).encode(),
    }
    transport = Mock()
    transport.request.side_effect = [landing, body]
    result = InnovationClient(transport, {}).fetch_result(doi, {}, None)
    assert result.trace[-1].outcome == "fail"
    for model in (
        result.article,
        article_from_payload(json.loads(result.article.to_json())),
    ):
        assert not model.quality.has_fulltext and not model.sections
        assert len(model.references) == len(page.select("#References tr.document-box"))


@pytest.mark.parametrize("doi", DOIS)
def test_source_order_references_and_reading_files(doi, tmp_path, monkeypatch):
    landing, body = response(doi, "landing.html"), response(doi, "response.json")
    page = BeautifulSoup(landing["body"], "lxml")
    fragment = BeautifulSoup(json.loads(body["body"])["htmlContent"], "lxml")
    transport = Mock()
    transport.request.side_effect = [landing, body]
    result = InnovationClient(transport, {}).fetch_result(doi, {}, None)
    article = article_from_payload(json.loads(result.article.to_json()))
    assert article.quality.has_fulltext and article.source == "innovation_html"
    renderer = MarkdownIt("commonmark", {"html": True})
    fields = page.select(
        "#myTabContent > :is(#graphicalAbstractInfoEn,#summaryInfo,#Abstract):has(> h3.navTitle)"
    )
    front = article.sections[: len(fields)]
    sections = article.sections[len(fields) :]
    assert [s.heading for s in front] == [
        panel.select_one("h3.navTitle").get_text(strip=True) for panel in fields
    ]
    for section, panel in zip(front, fields, strict=True):
        assert section.segments[0].source.resource_id == "landing.html"
        if bullets := panel.select("list[list-type=bullet] > p"):
            summary = BeautifulSoup(renderer.render(section.text), "lxml")
            assert [i.get_text(strip=True) for i in summary.select("ul > li")] == [
                p.get_text(strip=True) for p in bullets
            ]
    if abstract := page.select_one("#Abstract .article-abstract"):
        assert front[-1].kind == "abstract"
        assert scientific_text_key(front[-1].text) == scientific_text_key(
            abstract.get_text()
        )
    first_paragraph = fragment.select_one("section > p").get_text()
    actual = BeautifulSoup(renderer.render(sections[0].text), "lxml").p.get_text()
    assert " ".join(actual.split()) == " ".join(first_paragraph.split())
    expected_sections = fragment.body.find_all("section", recursive=False)
    for section, original in zip(sections, expected_sections, strict=True):
        heading = original.find(["h3", "h4"], recursive=False)
        if heading:
            assert section.heading.strip("*") == heading.get_text(" ", strip=True)
            assert section.level == int(heading.name[1]) - 1
        else:
            assert section.heading == ""
        # Each image/table belongs between the surrounding paragraphs of its own section.
        for obj in original.select(":scope > .figure"):
            before = obj.find_previous_sibling("p").get_text()[:40]
            after = obj.find_next_sibling("p").get_text()[:40]
            marker = (
                obj.img["src"]
                if obj.select_one("img.figure_img")
                else obj.select_one(".tableTitle").get_text(" ", strip=True)
            )
            key = scientific_text_key(section.text) if obj.select_one("table") else None
            if key is not None:
                position = key.index(scientific_text_key(marker))
                assert (
                    key.index(scientific_text_key(before))
                    < position
                    < key.index(scientific_text_key(after))
                )
            else:
                preceding, following = section.text.split(marker)
                assert scientific_text_key(before) in scientific_text_key(preceding)
                assert scientific_text_key(after) in scientific_text_key(following)
        first = original.find("p")
        if first is not None:
            assert scientific_text_key(first.get_text()[:70]) in scientific_text_key(
                section.text
            )

    expected_refs = page.select("#References tr.document-box")
    for ref, row in zip(article.references, expected_refs, strict=True):
        cell = row.select_one("td.td2")
        crossref = cell.select_one(".ref-btn a[href^='https://doi.org/']")
        if crossref:
            assert ref.doi == crossref["href"].removeprefix("https://doi.org/").lower()
        label = row.select_one("td.td1").get_text(strip=True)
        assert ref.label == label
        assert ref.segments[0].source.resource_id == "landing.html"
        assert (
            BeautifulSoup(renderer.render(ref.raw), "lxml").get_text().startswith(label)
        )
        cell.select_one(".ref-btn").decompose()
        assert scientific_text_key(cell.get_text()) in scientific_text_key(ref.raw)
    markdown = article.to_ai_markdown(
        include_refs="all", max_tokens="full_text", asset_profile="body"
    )
    assert "View in Article" not in markdown and "Google Scholar" not in markdown
    assert "DownLoad:" not in markdown and "PowerPoint" not in markdown
    envelope = build_fetch_envelope(
        article,
        modes={"article", "markdown"},
        render=RenderOptions(include_refs="all", asset_profile="body"),
    )
    assert envelope.markdown == markdown
    save_reading_artifacts(tmp_path, envelope=envelope)
    delivered = (tmp_path / "body.md").read_text()
    lines = delivered.splitlines()
    index = json.loads((tmp_path / "sections.json").read_text())["sections"]
    for section in article.sections:
        if section.heading:
            item = next(s for s in index if s["title"] == section.heading)
            assert (
                lines[item["start_line"] - 1]
                == "#" * section.level + " " + section.heading
            )
    front_images = page.select(
        "#graphicalAbstractInfoEn .graphicalAbstractBorder > img.figure_img"
    )
    figure_images = [*front_images, *fragment.select("._figclass img.figure_img")]
    from paper_fetch.models.objects import descriptors

    objects = list(descriptors(json.loads((tmp_path / "objects.json").read_text())))
    images = [o for o in objects if o["kind"] == "figure"]
    assert len(objects) == len(figure_images) + len(fragment.select("table"))

    from types import SimpleNamespace

    from paper_fetch import service
    from paper_fetch.targeted_assets import context_from_query

    resolved = SimpleNamespace(
        doi=doi, provider_hint="innovation", landing_url=landing["url"], title=""
    )
    monkeypatch.setattr(service, "resolve_paper", lambda *a, **kw: resolved)
    transport.reset_mock()
    transport.request.side_effect = [landing, body]
    with RuntimeContext(env={}, transport=transport) as context:
        state = context_from_query(doi, context)
    assert [c.args[1] for c in transport.request.call_args_list] == [
        landing["url"],
        body["url"],
    ]
    assert [a["object_id"] for a in state.assets] == [o["object_id"] for o in objects]
    assert [a["url"] for a in state.assets if a["kind"] == "figure"] == [
        img["src"] for img in figure_images
    ]
    for original, asset in zip(figure_images, images, strict=True):
        (position,) = asset["body_positions"]
        assert original["src"] in lines[position["line"] - 1]
        if original in front_images:
            heading = page.select_one("#graphicalAbstractInfoEn h3.navTitle").get_text(
                strip=True
            )
            entry = next(s for s in index if s["title"] == heading)
            assert entry["kind"] == "front_matter"
            assert entry["start_line"] < position["line"] <= entry["end_line"]
            continue
        caption = original.find_parent(class_="_figclass").select_one(".figure_caption")
        assert scientific_text_key(caption.get_text()) in scientific_text_key(delivered)
    assert f"References ({len(expected_refs)} total" in delivered
    if fragment.select_one("table"):
        results = next(s for s in index if s["title"] == "RESULTS")
        children = [
            s
            for s in index
            if results["start_line"] < s["start_line"] <= results["subtree_end_line"]
        ]
        assert [s["title"] for s in children] == [
            h.get_text(" ", strip=True) for h in fragment.select("h4")
        ]
        section = sections[5].text
        marks = [
            "![Figure 4]",
            "**"
            + fragment.select_one(".table_new .FigText b").get_text(strip=True)
            + "**",
            "-0.62 (3)",
            "Note: December-January-February",
            "![Figure 5]",
        ]
        cursor = 0
        for mark in marks:
            cursor = section.index(mark, cursor) + len(mark)
    else:
        opening = fragment.select_one("section > p").get_text()
        assert opening in sections[0].text and delivered.count(opening) == 1


@pytest.mark.parametrize("doi", DOIS)
def test_landing_contact_and_numbered_affiliations_remain_linked(doi):
    landing = response(doi, "landing.html")
    page = BeautifulSoup(landing["body"], "lxml")
    transport = Mock()
    transport.request.side_effect = [landing, response(doi, "response.json")]
    result = InnovationClient(transport, {}).fetch_result(doi, {}, None)
    article = article_from_payload(result.article.to_dict())
    metadata = article.metadata
    stated = page.select_one(".articleType span.op-color > a.cc-link")["href"]
    alternative = page.select_one("head meta[name='dc.rights']")["content"]
    assert metadata.license_urls == [stated]
    assert metadata.field_conflicts == [
        {
            "field": "license_urls",
            "selected": stated,
            "selected_source": ".articleEn > .articleType > .op-color",
            "alternative": alternative,
            "alternative_source": "meta[dc.rights]",
            "reason": "article_license_statement",
        }
    ]
    people = metadata.author_records
    (note,) = metadata.author_notes
    addresses = {
        a.affiliation_id: a.source_label.rstrip(".") for a in metadata.affiliations
    }
    assert [a.text for a in metadata.affiliations] == [
        item.get_text(" ", strip=True) for item in page.select(".addresswrap li > p")
    ]
    for row, person in zip(page.select(".article-author > li"), people, strict=True):
        assert person.display_name == row.a.get_text(strip=True)
        assert [addresses[k] for k in person.affiliation_ids] == row.select_one(
            ".com-num"
        ).get_text(strip=True).split(",")
        marked = bool(row.select_one(".com-mail"))
        assert (
            bool(person.corresponding)
            == (person.author_id in note.author_ids)
            == marked
        )
    assert note.links == [a["href"] for a in page.select(".article-author a.com-mail")]
    assert not audit_source(result.content, article)["checks"]["issues"]

    # Move both ends of one contact relation to an author with no such link.
    marked = next(a for a in people if a.corresponding)
    first = people[0]
    assert first.note_ids == []
    note.author_ids[note.author_ids.index(marked.author_id)] = first.author_id
    marked.note_ids, first.note_ids = [], marked.note_ids
    marked.corresponding, first.corresponding = None, True
    assert any(
        issue["gate"] == "G4" and issue["code"] == "attribution_mismatch"
        for issue in audit_source(result.content, article)["checks"]["issues"]
    )


def _paired_snapshot(doi):
    """The safety filter removes hidden request inputs, leaving both source entities."""
    landing, post = capture_records(doi)
    assert (landing["method"], post["method"]) == ("GET", "POST")
    assert landing["doi"] == post["doi"] == doi
    assert post["parent_resource_id"] == landing["resource_id"] == "landing.html"
    resources = {r["resource_id"]: captured_body(doi, r) for r in (landing, post)}
    primary = json.loads(resources["response.json"])["htmlContent"].encode()
    assert hashlib.sha256(primary).hexdigest() == post["primary_sha256"]
    page = BeautifulSoup(resources["landing.html"].decode(), "lxml")
    assert page.select_one('meta[name="citation_doi"]')["content"] == doi
    assert page.select_one("#FullText img") and not page.select_one("#FullText p")
    bundle = SourceSnapshotBundle(
        {
            "doi": doi,
            "provider": "innovation",
            "route_kind": "html",
            "route_name": "official_html",
            "representation": "html",
            "source_url": landing["final_url"],
            "parameters": {"body_url": post["final_url"]},
        },
        {"doi": doi},
        primary,
        resources,
    )
    transport = Mock()
    transport.request.side_effect = AssertionError("snapshot replay must be offline")
    keys = ("PAPER_FETCH_FORMULA_TOOLS_DIR", "MATHML_TO_LATEX_NODE_BIN")
    env = {key: os.environ[key] for key in keys if key in os.environ}
    client = InnovationClient(transport, env)
    with RuntimeContext(env=env, transport=transport, asset_profile="none") as ctx:
        raw = extract_source_payload(client, bundle, ctx)
        client.validate_raw_payload_identity(doi, bundle.metadata, raw)
        model = client.to_article_model(bundle.metadata, raw, context=ctx)
    transport.request.assert_not_called()
    assert raw.content.source_inputs.resources == resources
    assert raw.content.source_inputs.primary == primary
    model.source_evidence = production_audit(raw.content, model)
    article = article_from_payload(json.loads(model.to_json()))
    assert article.quality.has_fulltext and article.doi == doi
    return page, BeautifulSoup(primary.decode(), "lxml"), raw.content, article


@pytest.mark.parametrize(
    ("doi", "tex_count"),
    [
        ("10.59717/j.xinn-energy.2025.100124", 18),
        ("10.59717/j.xinn-geo.2023.100035", 0),
        ("10.59717/j.xinn-geo.2023.100046", 0),
        ("10.59717/j.xinn-geo.2026.100199", 1),
        ("10.59717/j.xinn-geo.2026.100215", 12),
    ],
)
def test_offline_article_boundaries_and_reading_indexes(doi, tex_count, tmp_path):
    page, fragment, content, article = _paired_snapshot(doi)
    controls = page.select(".right-sup > ul > li > a.download_supplementary")
    for report in (article.source_evidence, audit_source(content, article)):
        issues = report["checks"]["issues"]
        assert not issues
    if controls:
        entries = content.source_inputs.sources.attachments["landing.html"]
        files = [r for r in content.extracted_assets if r["kind"] == "supplementary"]
        for pos, (control, entry, item) in enumerate(
            zip(controls, entries, files, strict=True), 1
        ):
            expected = (
                "https://www.the-innovation.org/data/article/export-supplementary?id="
                + control["data"]
            )
            assert not control.has_attr("href") and entry.targets == (expected,)
            assert entry.source.node_path.endswith(f"/ul[1]/li[{pos}]/a[1]")
            assert item["url"] == expected and item[
                "heading"
            ] == control.parent.select_one(".sup-mark").get_text(strip=True)
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "delivery", "none", root=tmp_path
    )
    assert not checks.issues and not checks.publication.issues
    body, exported = files["body.md"], json.loads(files["objects.json"])
    index = json.loads(files["sections.json"])
    assert index["total_bytes"] == len(body)
    positions = {i["section_id"]: i for i in index["sections"]}

    def read(entry):
        return body[entry["start_byte"] : entry["end_byte"]].decode()

    metadata = article.metadata
    for key in (
        "keywords",
        "author_records",
        "author_notes",
        "affiliations",
        "field_conflicts",
    ):
        assert exported["metadata"][key] == asdict(metadata)[key]
    assert metadata.keywords == [
        term.get_text(" ", strip=True)
        for term in page.select("#Abstract .article-keyword li a")
    ]
    assert [a.display_name for a in metadata.author_records] == [
        a.get_text(strip=True)
        for a in page.select(".article-author > li > a.mainColor")
    ]
    (contact,) = [n for n in metadata.author_notes if n.role == "correspondence"]
    assert contact.links == [
        a["href"] for a in page.select('.about-author1 a[href^="mailto:"]')
    ]
    assert len(set(contact.links)) == len(contact.author_ids)
    for person, card in zip(
        metadata.author_records, page.select(".article-author > li"), strict=True
    ):
        assert (person.author_id in contact.author_ids) == bool(
            card.select_one("a.com-mail")
        )
    if note := page.select_one(".about-author1 li > p"):
        (shared,) = [n for n in metadata.author_notes if n.role == "author_note"]
        assert shared.source_text == note.get_text(" ", strip=True)
        marker = note.sup.get_text(strip=True) if note.sup else None
        expected = []
        for person, card in zip(
            metadata.author_records, page.select(".article-author > li"), strict=True
        ):
            labels = card.select_one(".com-num").get_text(strip=True).split(",")
            if marker in labels:
                expected.append(person.author_id)
            assert bool(person.equal_contribution) == (marker in labels)
            assert (shared.record_id in person.note_ids) == (marker in labels)
        assert shared.author_ids == expected

    sections = fragment.body.find_all("section", recursive=False)
    total = 0
    parents = {}
    renderer = MarkdownIt()
    for source, section in zip(
        sections, article.sections[-len(sections) :], strict=True
    ):
        entry = positions[section.section_id]
        delivered = read(entry)
        if heading := source.find(["h3", "h4", "h5"]):
            depth = int(heading.span["level"])
            assert section.level == entry["level"] == depth + 1
            assert heading.name == f"h{depth + 2}"
            expected_parent = parents[depth - 1] if depth > 1 else None
            assert entry["parent_id"] == section.parent_id == expected_parent
            if expected_parent:
                assert (
                    entry["start_line"]
                    <= positions[expected_parent]["subtree_end_line"]
                )
            if depth in parents:
                assert (
                    entry["start_line"] > positions[parents[depth]]["subtree_end_line"]
                )
            parents[depth] = section.section_id
            title = BeautifulSoup(renderer.render(entry["title"]), "lxml")
            assert title.get_text().strip() == heading.get_text().strip()
        if source.get("id") == "ack1-a":
            assert section.kind == entry["kind"] == "back_matter"
            assert section.level == 2 and section.heading.strip(
                "*"
            ) == source.h3.get_text(strip=True)
            (listing,) = section.segments
            assert isinstance(listing, ListBlock) and len(listing.items) == 1
            rendered = BeautifulSoup(renderer.render(delivered), "lxml")
            assert rendered.li.get_text() == source.li.get_text().strip()
        original = [
            s.strip() for t in source.strings for s in re.findall(r"\$([^$\n]+)\$", t)
        ]
        formulas = [
            v for v in walk_content(section.segments) if isinstance(v, MathInline)
        ]
        assert [v.latex for v in formulas] == original
        assert sum(v.display for v in formulas) == len(source.select("table.formula"))
        total += len(original)
        cursor = 0
        for formula in formulas:
            assert not formula.degraded
            token = formula.latex if formula.display else "$" + formula.latex + "$"
            cursor = delivered.index(token, cursor) + len(token)
        for layout, display in zip(
            source.select("table.formula"),
            [v for v in formulas if v.display],
            strict=True,
        ):
            label = layout.select_one("td.order-number")
            suffix = (
                r"\tag{" + label.get_text(strip=True).strip("()") + "}" if label else ""
            )
            expected_math = "\n".join(
                (
                    "$$",
                    r"\begin{aligned}",
                    display.latex,
                    r"\end{aligned}" + suffix,
                    "$$",
                )
            )
            assert delivered.count(expected_math) == 1
    assert total == tex_count
    objects = exported["objects"]
    attachments = [obj for obj in objects if obj["kind"] == "attachment"]
    assert len(attachments) == len(controls)
    assert len({obj["object_id"] for obj in attachments}) == len(controls)
    objects = [obj for obj in objects if obj["kind"] != "attachment"]
    assert len(objects) == len(fragment.select("section > .figure")) + len(
        page.select(
            "#graphicalAbstractInfoEn .graphicalAbstractBorder > img.figure_img"
        )
    )
    if box := fragment.select_one('a[href="#Figurebox"]'):
        image = fragment.select_one("#Figurebox")
        (record,) = [o for o in objects if image["id"] in o["reference_targets"]]
        assert not record["title"] and not record["caption"]
        link, occurrence = record["occurrences"]
        assert link["role"] == "cross_reference" and box["href"] in read(link)
        assert occurrence["role"] == "inline_media" and image["src"] in read(occurrence)
        assert link["section_id"] == occurrence["section_id"] == record["section_id"]
        assert link["end_byte"] < occurrence["start_byte"]
    if source_table := fragment.select_one(".article_table_fullText table"):
        (table,) = [o for o in objects if o["kind"] == "table"]
        (region,) = [o for o in table["occurrences"] if o["role"] == "table_body"]
        actual = BeautifulSoup(read(region), "lxml").table
        for original, row in zip(
            source_table.select("tr"), actual.select("tr"), strict=True
        ):
            for before, after in zip(
                original.select("th,td"), row.select("th,td"), strict=True
            ):
                assert before.name == after.name
                assert scientific_text_key(before.get_text()) == scientific_text_key(
                    after.get_text()
                )
                for attr in ("colspan", "rowspan"):
                    assert int(before.get(attr, 1)) == int(after.get(attr, 1))

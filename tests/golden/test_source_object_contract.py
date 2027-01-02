"""Check source relationships against canonical, unmodified publisher captures."""

import json
from collections import Counter

import pytest
from bs4 import BeautifulSoup

from paper_fetch.delivery.receipts import save_reading_artifacts
from paper_fetch.models.codec import envelope_from_payload
from paper_fetch.models.schema import RenderOptions
from paper_fetch.workflow.rendering import build_fetch_envelope
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.support.replay import build_article_from_fixture


@pytest.mark.parametrize(
    "doi,role,counts",
    [
        ("10.1039/c4sc02365j", "table_cell", [2, 19, 37]),
        ("10.48550/arxiv.1406.2661v1", "panel", [4, 4, 2]),
        ("10.1146/annurev-control-090419-075625", "caption", [4]),
    ],
)
def test_nested_source_media_survive_roundtrip(doi, role, counts, tmp_path):
    fixture = golden_corpus_fixture_for_doi(doi)
    soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    if role == "table_cell":
        tables = soup.select(".table-wrap .table-overflow > table")
        assert [len(t.select("td img,th img")) for t in tables] == counts
        assert len(tables[1].select("th img")) == 1
    elif role == "panel":
        assert [
            len(f.select("img, object")) for f in soup.select("figure.ltx_figure")
        ] == counts
    else:
        assert len(soup.select("#f3 .caption img")) == 4
    article = build_article_from_fixture(fixture)
    envelope = build_fetch_envelope(
        article,
        modes={"article", "markdown"},
        render=RenderOptions(asset_profile="body"),
    )
    restored = envelope_from_payload(envelope.to_dict())
    save_reading_artifacts(tmp_path, envelope=restored)
    body = (tmp_path / "body.md").read_bytes()
    data = json.loads((tmp_path / "objects.json").read_bytes())
    children = [o for o in data["objects"] if o["parent_role"] == role]
    assert list(Counter(o["parent_object_id"] for o in children).values()) == counts
    parents = {o["object_id"]: o for o in data["objects"]}
    for child in children:
        parent = parents[child["parent_object_id"]]
        assert parent["kind"] == ("table" if role == "table_cell" else "figure")
        assert (
            child["kind"]
            == {
                "caption": "formula",
                "panel": "figure_panel",
                "table_cell": "table_graphic",
            }[role]
        )
        [occ] = [p for p in child["occurrences"] if p["role"] == "inline_media"]
        assert body[occ["start_byte"] : occ["end_byte"]].startswith((b"![", b"<img"))
        if role == "table_cell":
            [table] = [p for p in parent["occurrences"] if p["role"] == "table_body"]
            assert (
                table["start_byte"]
                <= occ["start_byte"]
                < occ["end_byte"]
                <= table["end_byte"]
            )


@pytest.mark.parametrize(
    "doi,parent,children",
    [
        ("10.1038/s41467-018-07899-z", "#Sec10", ["#Sec181"]),
        ("10.1038/s41467-022-32108-3", "#Sec1", ["#Sec2", "#Sec3"]),
        ("10.1073/pnas.2310157121", "#acknowledgments", ["#sec-5", "#sec-6"]),
    ],
)
def test_source_parents_and_non_body_descendants(doi, parent, children, tmp_path):
    fixture = golden_corpus_fixture_for_doi(doi)
    soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    root = soup.select_one(parent)
    container = root if root.name == "section" else root.find_parent("section")
    assert all(container.select_one(child) for child in children)
    article = build_article_from_fixture(fixture)
    envelope = build_fetch_envelope(
        article, modes={"article", "markdown"}, render=RenderOptions()
    )
    save_reading_artifacts(tmp_path, envelope=envelope_from_payload(envelope.to_dict()))
    sections = json.loads((tmp_path / "sections.json").read_bytes())
    assert sections["index_source"] == "render_map"
    rows = {
        (s["source_selector"] or "").split(" > ")[0]: s
        for s in sections["sections"]
        if s["heading"]
    }
    for key in children:
        row = rows[key]
        assert row["parent_id"] == rows[parent]["section_id"]
        assert row["region"] != "body"
    if doi.startswith("10.1073"):
        assert all(
            s["parent_id"] is None
            for s in sections["sections"]
            if s["heading"] in {"Classifications", "Notes"}
        )


@pytest.mark.parametrize(
    "doi",
    [
        "10.1038/s41467-022-32108-3",
        "10.1126/science.ady3136",
        "10.1073/pnas.2310157121",
    ],
)
def test_contributor_links_only_follow_source_references(doi):
    fixture = golden_corpus_fixture_for_doi(doi)
    soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    article = build_article_from_fixture(fixture)
    envelope = build_fetch_envelope(
        article, modes={"article", "markdown"}, render=RenderOptions()
    )
    restored = envelope_from_payload(envelope.to_dict())
    m = restored.article.metadata
    assert m.author_records == article.metadata.author_records
    [contribution] = [c for c in m.contributions if not c.author_ids]
    assert contribution.source_text == soup.select_one(contribution.record_id).get_text(
        " ", strip=True
    )
    if doi.startswith("10.1038"):
        assert (
            len(m.author_records)
            == len(
                soup.select(
                    ".c-article-header [data-test=authors-list] > li > [data-test=author-name]"
                )
            )
            == 10
        )
        [note] = [n for n in m.author_notes if n.role == "correspondence"]
        groups = [n for n in m.author_notes if n.role == "group_members"]
        assert (
            len(groups)
            == len(soup.select(".c-article-author-institutional-author"))
            == 2
        )
        for group in groups:
            name = soup.select_one(f'a[href="{group.record_id}"]').get_text(strip=True)
            [owner] = [a for a in m.author_records if a.display_name == name]
            assert group.author_ids == [owner.author_id]
            assert group.source_text == soup.select_one(group.record_id).get_text(
                " ", strip=True
            )
        [notice] = [n for n in m.author_notes if n.record_id == "#na2"]
        assert not notice.author_ids
        assert notice.source_text == soup.select_one("#na2").get_text(" ", strip=True)
        assert note.author_ids == [m.author_records[-1].author_id]
        assert note.record_id in m.author_records[-1].note_ids
        assert (
            m.author_records[0].affiliation_ids
            == m.author_records[-1].affiliation_ids
            == ["#Aff1"]
        )
        assert contribution.source_text == soup.select_one(
            "#contributions + p"
        ).get_text(" ", strip=True)
    else:
        cards = soup.select("#tab-contributors .core-authors [property=author]")
        assert [len(a.affiliation_ids) for a in m.author_records] == [
            len(card.select(".affiliations > [property=affiliation]")) for card in cards
        ]
        assert contribution.source_text in restored.markdown
        if doi.startswith("10.1126"):
            credits = [c for c in m.contributions if c.author_ids]
            assert (
                len(credits)
                == len(soup.select("#tab-contributors .core-credits"))
                == len(cards)
            )
            for card, author, credit in zip(
                cards, m.author_records, credits, strict=True
            ):
                detail = card.select_one(".core-credits")
                assert soup.select_one(credit.record_id) is detail
                assert credit.author_ids == [author.author_id]
                assert credit.source_text == detail.get_text(" ", strip=True)
            assert (
                len(m.funding)
                == len(soup.select(".core-funding > [role=paragraph]")) + 1
            )
            assert not any(row.recipient_ids for row in m.funding)
            note = next(n for n in m.author_notes if n.record_id == "#afn1")
            assert note.author_ids == [
                m.author_records[i].author_id for i in (1, 2, 14, 15)
            ]
        else:
            assert m.author_notes[0].author_ids == [m.author_records[0].author_id]


def test_science_caption_titles_and_unnumbered_summary_survive_delivery(tmp_path):
    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
    from paper_fetch.providers.science import ScienceClient
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.targeted_assets import capture_asset_context

    doi = "10.1126/science.ady3136"
    fixture = golden_corpus_fixture_for_doi(doi)
    content = ProviderContent(
        route_kind="html",
        source_url=fixture.baseline_input["source_url"],
        content_type="text/html",
        body=fixture.raw_path.read_bytes(),
    )
    source = BeautifulSoup(content.body, "lxml")
    with RuntimeContext(env={}, asset_profile="body") as context:
        client = ScienceClient(context.transport, {})
        payload = client.ensure_html_markdown(
            RawFulltextPayload(provider="science", content=content),
            {"doi": doi},
            context=context,
        )
        article = client.to_article_model({"doi": doi}, payload, context=context)
        capture_asset_context(article, payload.content, provider="science")
        envelope = build_fetch_envelope(
            article,
            modes={"article", "markdown"},
            render=RenderOptions(asset_profile="body"),
        )
        restored = envelope_from_payload(envelope.to_dict())
        save_reading_artifacts(
            tmp_path,
            envelope=build_fetch_envelope(
                restored.article,
                modes={"article", "markdown"},
                render=RenderOptions(asset_profile="body"),
            ),
        )
    body = (tmp_path / "body.md").read_bytes()
    objects = json.loads((tmp_path / "objects.json").read_bytes())["objects"]
    figures = {o["source_anchor"]: o for o in objects if o["kind"] == "figure"}
    assert figures["#Fa"]["label"] is None
    assert figures["#F1"]["label"] == "Fig. 1."
    for anchor in ("#Fa", "#F1"):
        figure = figures[anchor]
        title = source.select_one(f"{anchor} figcaption > .caption")
        if label := title.select_one(".heading"):
            label.decompose()
        assert figure["title"] == title.get_text(strip=True).lstrip(". ")
        [caption] = [o for o in figure["occurrences"] if o["role"] == "caption"]
        passage = body[caption["start_byte"] : caption["end_byte"]].decode()
        assert figure["title"] in passage
        notes = source.select(f"{anchor} figcaption > .notes > div")
        descriptions = [o for o in figure["occurrences"] if o["role"] == "description"]
        assert len(descriptions) == len(notes) > 0
        for note, occurrence in zip(notes, descriptions, strict=True):
            from tests.support.markdown_presentation import visible_markdown

            paragraph = body[occurrence["start_byte"] : occurrence["end_byte"]].decode()
            assert "".join(visible_markdown(paragraph).split()) == "".join(
                note.get_text().split()
            )
            assert occurrence["start_byte"] >= caption["end_byte"]
        assert figure["title"] not in figure["caption"]


@pytest.mark.parametrize("doi", ["10.1038/s43247-024-01295-w", "10.1038/nature13376"])
def test_nature_object_ranges_follow_source_containers(doi, tmp_path):
    from urllib.parse import urljoin

    from paper_fetch.models.schema import TRUNCATION_WARNING
    from paper_fetch.targeted_assets import capture_asset_context
    from tests.golden_corpus import replay_springer_direct_html
    from tests.golden_criteria import golden_criteria_asset
    from tests.support.markdown_presentation import visible_markdown
    from tests.support.springer_table_pages import captured_table_pages

    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    article, payload = replay_springer_direct_html(fixture)
    capture_asset_context(article, payload.content, provider="springer")
    envelope = build_fetch_envelope(
        article,
        modes={"article", "markdown"},
        render=RenderOptions(asset_profile="all"),
    )
    for folder, value in (
        ("direct", envelope),
        ("restored", envelope_from_payload(envelope.to_dict())),
    ):
        save_reading_artifacts(tmp_path / folder, envelope=value)
    for name in ("body.md", "objects.json", "sections.json"):
        assert (tmp_path / "direct" / name).read_bytes() == (
            tmp_path / "restored" / name
        ).read_bytes()
    root = tmp_path / "restored"
    body = (root / "body.md").read_bytes()
    objects = {
        o["label"]: o
        for o in json.loads((root / "objects.json").read_bytes())["objects"]
    }

    def spans(obj, role):
        result = []
        for occ in obj["occurrences"]:
            if occ["artifact"] == "body.md" and occ["role"] == role:
                if role != "cross_reference":
                    assert occ["section_id"] == obj["section_id"]
                start, end = occ["start_byte"], occ["end_byte"]
                assert body[:start].count(b"\n") + 1 == occ["start_line"]
                result.append(body[start:end].decode())
        return result

    def check_links(obj, target, viewer=None):
        anchors = source.select(f'a[href$="#{target}"]')
        assert anchors
        links = spans(obj, "cross_reference")
        if viewer:
            link = links.pop()
            assert link.endswith(f"]({urljoin(fixture.source_url, viewer['href'])})")
            assert visible_markdown(link) == viewer.get_text()
        assert links == [
            f"[{a.get_text()}]({fixture.source_url}#{target})" for a in anchors
        ]

    def check_description(obj, node):
        [description] = spans(obj, "description")
        assert description == obj["caption"]
        assert "".join(visible_markdown(description).split()) == "".join(
            node.get_text().split()
        )

    [figure] = [o for o in objects.values() if "Fig1" in o["reference_targets"]]
    label = source.select_one("#Fig1")
    assert figure["label"] == label.select("span")[0].get_text() + ":"
    assert visible_markdown(figure["title"]) == label.select("span")[
        1
    ].get_text().removeprefix(": ")
    [caption] = spans(figure, "caption")
    assert visible_markdown(caption) == label.get_text()
    description = label.find_parent("figure").select_one(
        ".c-article-section__figure-description"
    )
    if doi.endswith("nature13376"):
        control = description.select_one("a[href$='#MOESM95']")
        assert control.get_text() == "PowerPoint slide"
        control.decompose()
    check_description(figure, description)
    check_links(figure, "Fig1")
    if doi.endswith("nature13376"):
        extended = objects["Extended Data Figure 2"]
        item = source.select_one("#Fig6")
        assert visible_markdown(extended["title"]) == (
            item.h3.get_text(strip=False)
            .strip()
            .removeprefix("Extended Data Figure 2 ")
        )
        assert item.h3.i.get_text() == "z" and "*z*" in extended["title"]
        check_description(
            extended, item.select_one(".c-article-supplementary__description")
        )
        check_links(extended, "Fig6", item.select_one("h3 > a"))
        table = objects["Extended Data Table 1"]
        assert table["section_id"] != objects["Extended Data Figure 6"]["section_id"]
        [image] = spans(table, "inline_media")
        assert image.startswith("![Extended Data Table 1]")
        page = captured_table_pages(fixture)[fixture.source_url + "/tables/1"]["body"]
    else:
        table = objects["Table 1"]
        assert table["representations"][0]["acquisition_status"] == "no_binary_required"
        assert (
            figure["source_order"]
            < table["source_order"]
            < objects["Fig. 2:"]["source_order"]
        )
        page = golden_criteria_asset(doi, "table1.html").read_bytes()
        [grid] = spans(table, "table_body")

        def rows(html):
            return [
                [
                    (
                        cell.name,
                        cell.get("rowspan"),
                        cell.get("colspan"),
                        cell.get_text(strip=True),
                    )
                    for cell in row.find_all(["th", "td"], recursive=False)
                ]
                for row in BeautifulSoup(html, "lxml").select("thead tr, tbody tr")
            ]

        assert rows(page) and rows(grid) == rows(page)
    check_links(table, "Tab1")
    assert table["title"] == source.select_one("#Tab1").get_text().removeprefix(
        table["label"] + " "
    )
    [title] = spans(table, "caption")
    assert visible_markdown(title) == source.select_one("#Tab1").get_text()
    [note] = spans(table, "note")
    footer = BeautifulSoup(page, "lxml").select_one(".c-article-table-footer")
    assert "".join(visible_markdown(note).split()) == "".join(footer.get_text().split())

    if doi.endswith("01295-w"):
        for budget, complete in ((3500, False), (4100, True)):
            clipped = build_fetch_envelope(
                article,
                modes={"article", "markdown"},
                render=RenderOptions(asset_profile="all", max_tokens=budget),
            )
            assert TRUNCATION_WARNING in clipped.article.quality.warnings
            dest = tmp_path / str(budget)
            save_reading_artifacts(dest, envelope=clipped)
            body = (dest / "body.md").read_bytes()
            trimmed = {
                o["label"]: o
                for o in json.loads((dest / "objects.json").read_bytes())["objects"]
            }
            assert trimmed["Table 1"]["object_id"] == table["object_id"]
            assert spans(trimmed["Table 1"], "table_body") == (
                [grid] if complete else []
            )
            assert body.count(b"<table>") == body.count(b"</table>") == int(complete)
            assert not trimmed["Fig. 2:"]["occurrences"]
            if complete:
                assert spans(trimmed["Table 1"], "caption") == [title]
                assert spans(trimmed["Table 1"], "note") == [note]


@pytest.mark.parametrize(
    "doi,heading,region",
    [
        ("10.1021/acsomega.2c02828", "Acknowledgements", "back_matter"),
        ("10.1063/5.0129134", "AUTHOR DECLARATIONS", "back_matter"),
        ("10.1146/annurev-control-030123-013355", "Keywords", "front_matter"),
        ("10.1088/1681-7575/ae1dfc", "Funding", "back_matter"),
        ("10.1093/beheco/arag047", "Data availability", "availability"),
        ("10.1098/rsif.2019.0334", "Data accessibility", "availability"),
        ("10.1126/science.abb3021", "Acknowledgments", "back_matter"),
    ],
)
def test_independent_source_regions_are_not_children_of_the_last_heading(
    doi, heading, region, tmp_path
):
    fixture = golden_corpus_fixture_for_doi(doi)
    soup = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    article = build_article_from_fixture(fixture)
    envelope = build_fetch_envelope(
        article, modes={"article", "markdown"}, render=RenderOptions()
    )
    save_reading_artifacts(tmp_path, envelope=envelope_from_payload(envelope.to_dict()))
    rows = json.loads((tmp_path / "sections.json").read_bytes())["sections"]
    [item] = [
        row for row in rows if row["heading"] == heading and row["region"] == region
    ]
    node = soup.select_one(item["source_selector"])
    assert node and heading.casefold() in node.get_text(" ", strip=True).casefold()
    assert item["parent_id"] is None
    if doi == "10.1126/science.abb3021":
        assert node.find_parent(id="acknowledgments") is not None
        for child in rows:
            if child["region"] == "availability" and child[
                "source_selector"
            ].startswith("#acknowledgments >"):
                assert child["parent_id"] == item["section_id"]


def test_unheaded_arxiv_body_owns_its_inline_note(tmp_path):
    fixture = golden_corpus_fixture_for_doi("10.48550/arxiv.0905.2326v2")
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    note = source.select_one("article > #p4 > p > #footnote1")
    assert note is not None
    article = build_article_from_fixture(fixture)
    env = build_fetch_envelope(
        article,
        modes={"article", "markdown"},
        render=RenderOptions(max_tokens="full_text"),
    )
    save_reading_artifacts(tmp_path, envelope=envelope_from_payload(env.to_dict()))
    rows = json.loads((tmp_path / "sections.json").read_bytes())["sections"]
    [child] = [r for r in rows if r["source_selector"] == "#footnote1"]
    [parent] = [r for r in rows if r["section_id"] == child["parent_id"]]
    assert parent["region"] == "body" and not parent["heading"]
    assert note.find_parent("article") is source.select_one(parent["source_selector"])
    assert child["heading"] == "Notes"


@pytest.mark.parametrize(
    "doi",
    [
        "10.1126/science.abp8622",
        "10.1146/annurev-med-120811-171056",
        "10.1146/annurev-control-090419-075625",
        "10.1146/annurev-neuro-062111-150343",
    ],
)
def test_named_box_is_a_section_with_a_definition_not_an_image(doi, tmp_path):
    from tests.support.replay import freeze_reading_artifacts, replay_with_content
    from tests.support.verification.source_audit import audit_source

    fixture = golden_corpus_fixture_for_doi(doi)
    root = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    (raw,) = root.select(".figure-wrap > figure.boxed-text, .articleSection table.body")
    heading = raw.select_one("figcaption > .heading, .tl-lowest-section")
    title = heading.get_text(" ", strip=True)
    content, article = replay_with_content(fixture, asset_profile="none")
    assert not audit_source(content, article)["checks"]["issues"]
    artifacts, checks = freeze_reading_artifacts(
        article, tmp_path / "run", "none", root=tmp_path
    )
    assert not checks.issues
    (box,) = [
        entry
        for entry in json.loads(artifacts["objects.json"])["objects"]
        if entry["source_anchor"] == "#" + raw["id"]
    ]
    assert (box["kind"], box["region"], box["visibility"]) == (
        "box",
        "floating_box",
        "fully_rendered",
    )
    (rep,) = box["representations"]
    assert rep["role"] == "structured_markdown" and not rep["binary_required"]
    (use,) = [u for u in box["occurrences"] if u["role"] == "definition"]
    assert use["representation_id"] == rep["representation_id"]
    assert use["section_id"] == box["section_id"] and box["section_id"]
    text = artifacts["body.md"][use["start_byte"] : use["end_byte"]].decode()
    assert text.lstrip("# ") == title == box["label"]
    if fixture.provider == "science":
        assert box["title"] == heading.find_next_sibling().get_text(strip=True)
        assert any(u["role"] == "cross_reference" for u in box["occurrences"])
    # Keeping the same title and position cannot justify a figure declaration.
    article.object_registry.objects[box["object_id"]].kind = "figure"
    issues = audit_source(content, article)["checks"]["issues"]
    assert any(i["gate"] == "G3" and i["code"] == "object_missing" for i in issues)


def test_separate_numbers_in_one_latexml_float_keep_native_targets(tmp_path):
    from urllib.parse import urljoin

    from tests.support.replay import freeze_reading_artifacts, replay_with_content
    from tests.support.verification.source_audit import audit_source

    fixture = golden_corpus_fixture_for_doi("10.48550/arxiv.2605.06667v1")
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    content, article = replay_with_content(fixture, asset_profile="none")
    issues = audit_source(content, article)["checks"]["issues"]
    assert [issue["code"] for issue in issues] == ["formula_degraded"]
    files, checked = freeze_reading_artifacts(
        article, tmp_path / "run", "none", root=tmp_path
    )
    assert not checked.issues
    figures = [
        o for o in json.loads(files["objects.json"])["objects"] if o["kind"] == "figure"
    ]
    assert [o["label"] for o in figures] == [f"Figure {n}" for n in range(1, 14)]
    body = files["body.md"]
    for fragment, start, end in (("S5.F10", 9, 10), ("S5.F13", 11, 13)):
        layout = source.find(id=fragment)
        captions = [
            x.get_text(strip=True).rstrip(".")
            for x in layout.select("figcaption .ltx_tag_figure")
        ]
        definitions = figures[start - 1 : end]
        assert [o["label"] for o in definitions] == captions
        for obj, img in zip(definitions, layout.select("img"), strict=True):
            assert obj["parent_object_id"] is None
            (image,) = obj["representations"]
            assert image["source_locator"]["url"] == urljoin(
                fixture.source_url, img["src"]
            )
            uses = [
                body[u["start_byte"] : u["end_byte"]].decode()
                for u in obj["occurrences"]
                if u["role"] == "cross_reference"
            ]
            expected = (
                source.select(f'article a[href="#{fragment}"]')
                if obj is definitions[-1]
                else []
            )
            assert len(uses) == len(expected)
            assert all("#" + fragment in text for text in uses)
    registry = article.object_registry.objects
    # Shift the native alias and every bound reference together.
    before = registry[figures[8]["object_id"]]
    after = registry[figures[9]["object_id"]]
    before.reference_targets, after.reference_targets = (
        after.reference_targets,
        before.reference_targets,
    )
    article.object_registry._bind_links(article.sections)
    issues = audit_source(content, article)["checks"]["issues"]
    assert (
        sum(
            i["gate"] == "G4" and i["code"] == "reference_target_mismatch"
            for i in issues
        )
        == 2
    )


@pytest.mark.parametrize(
    ("identifier", "parent_id", "child_id", "resumed_id", "formula_issues"),
    [
        ("0811.2625v2", "S3", "S3.Thmtheorem1", "S3.p5", 185),
        ("2605.06556v1", "S5.SS2", "S5.SS2.3", "S5.SS2.p13", 0),
    ],
)
def test_latexml_text_resumes_its_source_container_after_a_theorem_or_proof(
    tmp_path, identifier, parent_id, child_id, resumed_id, formula_issues
):
    from tests.support.replay import freeze_reading_artifacts, replay_with_content
    from tests.support.verification.source_audit import audit_source

    fixture = golden_corpus_fixture_for_doi("10.48550/arxiv." + identifier)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    parent = source.find(id=parent_id)
    theorem = parent.find(id=child_id, recursive=False)
    resumed = theorem.find_next_sibling()
    assert resumed["id"] == resumed_id
    phrase = " ".join(resumed.get_text(" ", strip=True).split()[:4])
    nested = resumed.find_next_sibling("section")
    assert nested.parent is parent
    content, article = replay_with_content(fixture, asset_profile="none")
    issues = audit_source(content, article)["checks"]["issues"]
    assert Counter(i["code"] for i in issues) == Counter(
        formula_degraded=formula_issues
    )
    files, checked = freeze_reading_artifacts(
        article, tmp_path / "run", "none", root=tmp_path
    )
    if identifier == "2605.06556v1":
        # Six original nodes use bold tau. Earlier nodes also use bold italic
        # tau, or a different token for the ellipsis in their longer formula.
        tau = r"\mathbf{τ}"
        sub = "x_{" + tau + "}"
        expected = {
            "S4.Thmtheorem12.p1.m2": tau,
            "S4.Thmtheorem13.p1.m5": tau,
            "S4.Thmtheorem14.p1.m1": tau,
            "S4.Thmtheorem14.p1.m2": sub,
            "S4.Thmtheorem14.p1.m3": r"x \geq " + sub,
            "S4.Thmtheorem14.p3.m2": tau,
        }
        italic = r"\boldsymbol{τ}"
        dots = r'\mmlToken{mi}[mathvariant="normal"]{…}'
        sequence = r" = {(\tau_{1}," + dots + r",\tau_{n - 2})}"
        expected.update(
            {
                "S4.Thmtheorem10.p1.m2": italic,
                "S4.Ex26.m1": "{{"
                + italic
                + "}"
                + sequence
                + r" = \left(\frac{\frac{1 + x + y_{1}}{3} - x}{y_{1}},"
                + dots
                + r",\frac{\frac{1 + x + y_{n - 2}}{3} - x}{y_{n - 2}} \right)}.",
                "S4.Thmtheorem11.p1.m1": "{" + tau + "}" + sequence,
                "S4.Thmtheorem12.p1.m1": "{" + tau + "}" + sequence,
                "S4.Thmtheorem13.p1.m2": "{" + tau + "}" + sequence,
            }
        )
        diagnostics = article.quality.semantic_losses.formula_diagnostics
        assert {
            d["node_id"]: d["final_latex"]
            for d in diagnostics
            if d.get("equivalence", {}).get("status") == "equivalent"
        } == expected
        for node_id, expression in expected.items():
            tokens = [n.text for n in source.find(id=node_id).select("mi")]
            assert ("𝝉" if italic in expression else "𝛕") in tokens
            assert tokens.count("…") == expression.count(dots)
            assert expression in files["body.md"].decode()
    assert not checked.issues
    rows = json.loads(files["sections.json"])["sections"]

    def section(node):
        [row] = [
            r
            for r in rows
            if r["source_selector"]
            and source.select_one(r["source_selector"])
            is node.select_one(":scope > .ltx_title")
        ]
        return row

    def text(row, key):
        return [
            files["body.md"][r["start_byte"] : r["end_byte"]].decode() for r in row[key]
        ]

    outer, child, peer = map(section, (parent, theorem, nested))
    assert child["parent_id"] == peer["parent_id"] == outer["section_id"]
    assert any(phrase in part for part in text(outer, "content_ranges")[1:])
    assert all(phrase not in part for part in text(child, "subtree_ranges"))
    next(
        s for s in article.sections if s.section_id == peer["section_id"]
    ).parent_id = child["section_id"]
    assert any(
        i["gate"] == "G4"
        and i["code"] == "section_owner_mismatch"
        and i["target"] == peer["section_id"]
        for i in audit_source(content, article)["checks"]["issues"]
    )


@pytest.mark.parametrize(
    ("identifier", "funded_id", "recipient"),
    [
        ("2605.06663v1", "Sx1.p2.1", "Ryan Wang"),
        ("2006.11239v2", "Sx2.p1.1", None),
        ("2606.00587v2", "Sx1.I1.i1.p1.1", None),
    ],
)
def test_latexml_declarations_and_independent_chapters(
    tmp_path, identifier, funded_id, recipient
):
    from paper_fetch.models.codec import article_from_payload
    from tests.support.replay import freeze_reading_artifacts, replay_with_content
    from tests.support.verification.source_audit import audit_source

    fixture = golden_corpus_fixture_for_doi("10.48550/arxiv." + identifier)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    content, article = replay_with_content(fixture, asset_profile="none")
    restored = article_from_payload(article.to_dict())
    assert not [
        i
        for i in audit_source(content, restored)["checks"]["issues"]
        if i["code"] != "formula_degraded"
    ]
    files, checked = freeze_reading_artifacts(
        restored, tmp_path / "run", "none", root=tmp_path
    )
    assert not checked.issues
    rows = json.loads(files["sections.json"])["sections"]
    original = source.select("article > .ltx_section > .ltx_title")
    top = [
        r
        for r in rows
        if r["source_selector"] and source.select_one(r["source_selector"]) in original
    ]
    assert [source.select_one(r["source_selector"]) for r in top] == original
    assert all(r["parent_id"] is None for r in top)
    assert top[-1]["region"] == top[-1]["kind"] == "back_matter"
    [funding] = restored.metadata.funding
    raw = source.find(id=funded_id)
    assert source.select_one(funding.source_selector) is raw
    assert funding.source_text == " ".join(raw.get_text().split())
    assert " ".join(funding.source_text.split()) in " ".join(
        files["body.md"].decode().split()
    )
    assert [
        a.display_name
        for a in restored.metadata.author_records
        if a.author_id in funding.recipient_ids
    ] == ([recipient] if recipient else [])
    if identifier == "2606.00587v2":
        [credit] = restored.metadata.contributions
        raw = source.find(id="Sx1.I1.i8.p1.1")
        assert credit.source_text == " ".join(raw.get_text().split())
        assert not credit.author_ids and "S.M." in credit.source_text
        [ack] = [r for r in rows if r["heading"] == "Acknowledgements"]
        assert ack["parent_id"] and ack["region"] == "back_matter"
    else:
        first = next(
            s for s in restored.sections if s.section_id == top[0]["section_id"]
        )
        first.parent_id = next(
            s.section_id
            for s in restored.sections
            if s.kind == "body" and s.source_order < first.source_order
        )
    restored.metadata.funding.clear()
    codes = {
        i["code"]
        for i in audit_source(content, restored)["checks"]["issues"]
        if i["gate"] == "G4"
    }
    assert "attribution_mismatch" in codes
    if identifier != "2606.00587v2":
        assert "section_owner_mismatch" in codes


@pytest.mark.parametrize(
    "identifier,selector,previous,anchor",
    [
        ("0905.2326v2", "p22.1", "p21.1", "PHY-0608114"),
        ("2605.06666v1", "p19.1", "p18.1", "W911NF-25-1-0285"),
        ("1406.2661v1", "S7.SS0.SSSx1.p1.1", "S7.p1.2", "2013 Google Fellowship"),
    ],
)
def test_latexml_grants_in_unlabelled_or_nested_end_statements(
    identifier, selector, previous, anchor, tmp_path
):
    from tests.support.replay import freeze_reading_artifacts, replay_with_content
    from tests.support.verification.source_audit import audit_source

    fixture = golden_corpus_fixture_for_doi("10.48550/arxiv." + identifier)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    paragraph = source.find(id=selector)
    assert source.find(id=previous).find_next("p", class_="ltx_p") is paragraph
    assert anchor in paragraph.get_text()
    content, article = replay_with_content(fixture, asset_profile="none")
    assert not [
        i
        for i in audit_source(content, article)["checks"]["issues"]
        if i["code"] != "formula_degraded"
    ]
    [statement] = article.metadata.funding
    assert source.select_one(statement.source_selector) is paragraph
    assert statement.source_text == " ".join(paragraph.get_text().split())
    assert not statement.recipient_ids
    files, checked = freeze_reading_artifacts(
        article, tmp_path / "run", "none", root=tmp_path
    )
    assert not checked.issues
    body = files["body.md"]
    assert body.count(anchor.encode()) == 1
    rows = json.loads(files["sections.json"])["sections"]
    [owner] = [
        row
        for row in rows
        if any(
            anchor.encode() in body[r["start_byte"] : r["end_byte"]]
            for r in row["content_ranges"]
        )
    ]
    assert owner["kind"] == owner["region"] == "back_matter"
    parent = paragraph.find_parent("section")
    if parent:
        assert source.select_one(owner["source_selector"]).parent is parent
        [outer] = [r for r in rows if r["section_id"] == owner["parent_id"]]
        assert source.select_one(outer["source_selector"]).parent is parent.parent
    else:
        assert paragraph.parent.find_next_sibling()["id"] == "bib"
        assert source.select_one(owner["source_selector"]) is paragraph.parent
        assert not owner["parent_id"]
    statement.recipient_ids.append(article.metadata.author_records[0].author_id)
    assert any(
        i["gate"] == "G4"
        and i["code"] == "attribution_mismatch"
        and i["target"] == "metadata.funding"
        for i in audit_source(content, article)["checks"]["issues"]
    )


@pytest.mark.parametrize(
    "doi,mentions",
    [
        ("10.1175/aies-d-23-0093.1", 11),
        ("10.1175/jcli-d-23-0738.1", 10),
        ("10.1175/jhm-d-23-0228.1", 3),
        ("10.1175/waf-d-24-0019.1", 11),
    ],
)
def test_ams_attachment_control_and_prose_references_have_separate_positions(
    doi, mentions, tmp_path
):
    from urllib.parse import urljoin, urlsplit

    fixture = golden_corpus_fixture_for_doi(doi)
    root = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    (control,) = root.select('a[data-datatype="other"][href*="/supplemental/"]')
    links = root.select("a.inline-supplement")
    assert len(links) == mentions
    # The independent control prints file type and size. Its transport query
    # and extra slash differ from the in-text references to that same file.
    target = urljoin(fixture.source_url, links[0]["href"])
    assert {urljoin(fixture.source_url, link["href"]) for link in links} == {target}
    assert urlsplit(control["href"]).path == urlsplit(target).path.replace("//", "/")
    options = RenderOptions(asset_profile="all", max_tokens="full_text")
    article = build_article_from_fixture(fixture)
    envelope = build_fetch_envelope(
        article, modes={"article", "markdown"}, render=options
    )
    save_reading_artifacts(tmp_path, envelope=envelope_from_payload(envelope.to_dict()))
    body = (tmp_path / "body.md").read_bytes()
    index = json.loads((tmp_path / "objects.json").read_bytes())
    (obj,) = [o for o in index["objects"] if o["kind"] == "attachment"]
    occurrences = obj["occurrences"]
    assert [item["role"] for item in occurrences] == ["cross_reference"] * mentions + [
        "attachment"
    ]
    assert occurrences[-1]["section_id"] == "generated-supplementary"
    start = 0
    for anchor, use in zip([*links, control], occurrences, strict=True):
        assert start <= use["start_byte"] < use["end_byte"]
        start = use["end_byte"]
        assert (
            body[use["start_byte"] : start].decode()
            == f"[{anchor.get_text(' ', strip=True)}]({target})"
        )
    assert body.count(target.encode()) == mentions + 1


def test_springer_supplementary_heading_is_the_only_definition(tmp_path):
    fixture = golden_corpus_fixture_for_doi("10.1038/s41467-018-07899-z")
    root = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    controls = [
        root.select_one(f'#MOESM{n} h3 a[data-test="supp-info-link"]')
        for n in (1, 3, 4, 5, 6)
    ]
    peer = root.select_one('#MOESM2 h3 a[data-test="supp-info-link"]')
    assert "Peer Review File" in peer.get_text()
    article = build_article_from_fixture(fixture)
    envelope = build_fetch_envelope(
        article,
        modes={"article", "markdown"},
        render=RenderOptions(asset_profile="all", max_tokens="full_text"),
    )
    save_reading_artifacts(tmp_path, envelope=envelope_from_payload(envelope.to_dict()))
    body = (tmp_path / "body.md").read_bytes()
    assert peer["href"].encode() not in body
    index = json.loads((tmp_path / "objects.json").read_bytes())
    materials = [
        o for o in index["objects"] if o["kind"] in {"attachment", "source_data"}
    ]
    assert [o["kind"] for o in materials] == ["attachment"] * 3 + [
        "source_data",
        "attachment",
    ]
    for link, obj in zip(controls, materials, strict=True):
        (use,) = obj["occurrences"]
        assert use["role"] == "attachment"
        href = link["href"]
        assert body.count(href.encode()) == 1
        label = link.get_text(" ", strip=True).split(" (download")[0]
        assert (
            body[use["start_byte"] - 4 : use["end_byte"]].decode()
            == f"### [{label}]({href})"
        )
        assert use["section_id"] == obj["section_id"]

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
    [contribution] = m.contributions
    assert not contribution.author_ids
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
        [note] = m.author_notes
        assert note.role == "correspondence"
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
        capture_asset_context(
            article, payload.content, provider="science", client=client, context=context
        )
        envelope = build_fetch_envelope(
            article,
            modes={"article", "markdown"},
            render=RenderOptions(asset_profile="body"),
        )
        save_reading_artifacts(
            tmp_path, envelope=envelope_from_payload(envelope.to_dict())
        )
    body = (tmp_path / "body.md").read_bytes()
    objects = json.loads((tmp_path / "objects.json").read_bytes())["objects"]
    figures = {o["source_anchor"]: o for o in objects if o["kind"] == "figure"}
    assert figures["#Fa"]["label"] is None
    assert figures["#F1"]["label"] == "Figure 1"
    for anchor in ("#Fa", "#F1"):
        figure = figures[anchor]
        title = source.select_one(f"{anchor} figcaption > .caption")
        if label := title.select_one(".heading"):
            label.decompose()
        assert figure["title"] == title.get_text(strip=True).lstrip(". ")
        [caption] = [o for o in figure["occurrences"] if o["role"] == "caption"]
        passage = body[caption["start_byte"] : caption["end_byte"]].decode()
        assert figure["title"] in passage and len(passage) > len(figure["title"])


@pytest.mark.parametrize("doi", ["10.1038/s43247-024-01295-w", "10.1038/nature13376"])
def test_nature_object_ranges_follow_source_containers(doi, tmp_path):
    from paper_fetch.runtime import RuntimeContext
    from paper_fetch.targeted_assets import capture_asset_context
    from tests.golden_corpus import replay_springer_direct_html
    from tests.golden_criteria import golden_criteria_asset
    from tests.support.markdown_presentation import visible_markdown
    from tests.support.springer_table_pages import captured_table_pages

    fixture = golden_corpus_fixture_for_doi(doi)
    source = BeautifulSoup(fixture.raw_path.read_bytes(), "lxml")
    article, payload = replay_springer_direct_html(fixture)
    with RuntimeContext(env={}, asset_profile="all") as context:
        capture_asset_context(
            article, payload.content, provider="springer", client=None, context=context
        )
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

    def check_links(obj, target):
        anchors = source.select(f'a[href$="#{target}"]')
        assert anchors
        assert spans(obj, "cross_reference") == [
            f"[{a.get_text()}]({fixture.source_url}#{target})" for a in anchors
        ]

    def check_caption(obj, node):
        title, description = spans(obj, "caption")
        assert description == obj["caption"]
        assert "".join(visible_markdown(description).split()) == "".join(
            node.get_text().split()
        )
        assert obj["title"] in visible_markdown(title)

    figure = objects["Figure 1"]
    label = source.select_one("#Fig1")
    assert figure["title"] == label.select("span")[1].get_text().removeprefix(": ")
    description = label.find_parent("figure").select_one(
        ".c-article-section__figure-description"
    )
    if doi.endswith("nature13376"):
        control = description.select_one("a[href$='#MOESM95']")
        assert control.get_text() == "PowerPoint slide"
        control.decompose()
    check_caption(figure, description)
    check_links(figure, "Fig1")
    if doi.endswith("nature13376"):
        extended = objects["Extended Data Figure 2"]
        item = source.select_one("#Fig6")
        assert extended["title"] == item.h3.get_text(strip=False).strip().removeprefix(
            "Extended Data Figure 2 "
        )
        check_caption(
            extended, item.select_one(".c-article-supplementary__description")
        )
        check_links(extended, "Fig6")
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
            < objects["Figure 2"]["source_order"]
        )
        page = golden_criteria_asset(doi, "table1.html").read_bytes()
        [grid] = spans(table, "table_body")
        rows = [
            [cell.get_text(strip=True) for cell in row.select("td")]
            for row in BeautifulSoup(page, "lxml").select("tbody tr")
        ]
        assert [
            [cell.strip(" *") for cell in row.split("|")[1:-1]]
            for row in grid.splitlines()[2:]
        ] == rows
    check_links(table, "Tab1")
    assert table["title"] == source.select_one("#Tab1").get_text().removeprefix(
        table["label"] + " "
    )
    check_caption(
        table, BeautifulSoup(page, "lxml").select_one(".c-article-table-footer")
    )

    if doi.endswith("01295-w"):
        clipped = build_fetch_envelope(
            article,
            modes={"article", "markdown"},
            render=RenderOptions(asset_profile="all", max_tokens=3500),
        )
        save_reading_artifacts(
            tmp_path, envelope=envelope_from_payload(clipped.to_dict())
        )
        body = (tmp_path / "body.md").read_bytes()
        trimmed = {
            o["label"]: o
            for o in json.loads((tmp_path / "objects.json").read_bytes())["objects"]
        }
        assert trimmed["Table 1"]["object_id"] == table["object_id"]
        [partial] = spans(trimmed["Table 1"], "table_body")
        assert partial.endswith("...") and grid.startswith(partial[:-3])
        assert not trimmed["Figure 2"]["occurrences"]
        assert len(spans(trimmed["Table 1"], "caption")) == 1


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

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

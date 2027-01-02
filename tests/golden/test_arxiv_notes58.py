"""原始 LaTeXML 节选，按原位核对标题脚注、图内绘图、表格和分图。"""

import base64
import json
import re
from xml.etree import ElementTree

import pytest
from bs4 import BeautifulSoup

from tests.paths import FIXTURE_DIR
from tests.support.arxiv_graphic_replay import arxiv_html_payload, graphic_article
from tests.support.replay import freeze_reading_artifacts
from tests.support.verification.source_audit import audit_source
from tests.support.verification.source_coverage import source_elements

FIXTURES = FIXTURE_DIR / "golden_criteria/_scenarios/revision58/notes"


def _read(tmp_path, name, *, direct=False):
    version = name.split("-")[0]
    source = FIXTURES / f"{name}.html"
    raw = source.read_text()
    fragment = raw if direct else f"<section>{raw}</section>"
    html = f'<article class="ltx_document">{fragment}</article>'
    client, extracted, payload = arxiv_html_payload(
        version, f"https://arxiv.org/html/{version}", html.encode()
    )
    article, _ = graphic_article(client, extracted, payload)
    issues = audit_source(extracted, article)["checks"]["issues"]
    assert not [issue for issue in issues if "/figure[" in issue["source"]]
    saved, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "none", root=tmp_path
    )
    assert not checks.issues and not checks.publication.issues
    entries = json.loads(saved["objects.json"])["objects"]
    return BeautifulSoup(raw, "lxml"), article, saved["body.md"].decode(), entries


def test_note_follows_heading_and_body_continues_its_section(tmp_path):
    source, article, body, _ = _read(tmp_path, "2402.19173v1")
    title, notes, continuation = article.sections
    native = source.h3.select_one(".ltx_note").extract()
    note = native.select_one(".ltx_note_content").find_all(string=True, recursive=False)
    text = "".join(note).strip()
    assert title.heading == source.h3.get_text() + f"<sup>{native.sup.get_text()}</sup>"
    assert notes.source_selector == "#" + native["id"]
    assert notes.kind == "back_matter"
    assert notes.parent_id == title.section_id == continuation.continuation_of
    assert body.count(text) == 1
    assert (
        body.index(title.heading)
        < body.index(text)
        < body.index(source.p.get_text().strip())
    )


@pytest.mark.parametrize(
    ("version", "count"), [("2501.08197v1", 4), ("2504.21318v1", 2)]
)
def test_xhtml_drawing_restores_svg_namespace_in_saved_vector(tmp_path, version, count):
    source, _, body, entries = _read(tmp_path, version)
    [figure] = entries
    [image] = figure["representations"]
    url = image["source_locator"]["url"]
    assert body.count(url) == 1
    svg = ElementTree.fromstring(base64.b64decode(url.split(",", 1)[1], validate=True))
    children = source.svg.select("foreignobject svg")
    assert len(children) == count
    assert [
        (child.get("id"), "".join(child.itertext()))
        for child in svg.findall(".//{http://www.w3.org/2000/svg}svg")
    ] == [(node.get("id"), node.get_text()) for node in children]


@pytest.mark.parametrize(
    ("version", "labels", "counts"),
    [
        ("2402.09906v3", ["Table 6:"], [12]),
        ("2402.12550v4", ["Table 10:"], [2]),
        ("2407.21783v3", ["Table 14:", "Table 15:"], [1, 1]),
        ("2505.24864v1", ["Table 1:", "Table 2:", "Table 3:"], [1, 1, 1]),
    ],
)
def test_printed_numbers_and_lettered_panels_own_each_grid_once(
    tmp_path, version, labels, counts
):
    source, _, body, entries = _read(tmp_path, version)
    assert [obj["label"] for obj in entries] == labels
    assert [len(obj["parts"]) for obj in entries] == counts
    expected = []
    for node in source.select("figcaption, table.ltx_tabular"):
        if node.name == "table":
            expected.append("table_body")
        else:
            label = node.select_one(".ltx_tag_table").get_text(strip=True)
            expected.append(
                "description" if re.fullmatch(r"\([a-z]\)", label) else "caption"
            )
            assert (
                sum(
                    line.removeprefix("**").startswith(label)
                    for line in body.splitlines()
                )
                == 1
            )
    occurrences = [r for obj in entries for r in obj["occurrences"]]
    assert [r["role"] for r in occurrences] == expected
    assert all(
        a["end_byte"] <= b["start_byte"]
        for a, b in zip(occurrences, occurrences[1:], strict=False)
    )
    for node in source.select("figure.ltx_figure_panel[id]"):
        assert node["id"] in entries[0]["reference_targets"]


def test_numbered_figure_owns_table_and_labelled_children(tmp_path):
    source, _, body, entries = _read(tmp_path, "2505.24864v1-figures")
    targets = {key: obj for obj in entries for key in obj["reference_targets"]}
    numbered = source.select("figure.ltx_figure:not(.ltx_figure_panel)")
    assert [item["id"] for item in numbered] == ["S4.F4", "S4.F7"]
    for native in numbered:
        parent = targets[native["id"]]
        assert parent["kind"] == "figure"
        assert body.count(f"**{parent['label']}:**") == 1
        for node in native.select("table, figure, object"):
            owner = node.find_parent(["table", "figure"])
            child = targets[node["id"]]
            assert child["parent_object_id"] == targets[owner["id"]]["object_id"]
            if node.name == "object":
                assert child["kind"] == "table_graphic"
                assert body.count(node["data"]) == 1


def test_unnumbered_drawing_after_abstract_keeps_its_external_image(tmp_path):
    from urllib.parse import urljoin

    version = "2401.00788v2"
    source, article, body, entries = _read(tmp_path, version, direct=True)
    [figure] = entries
    [image] = figure["representations"]
    url = image["source_locator"]["url"]
    assert body.count(url) == 1
    svg = ElementTree.fromstring(base64.b64decode(url.split(",", 1)[1], validate=True))
    native = source.svg.img
    assert svg.find(".//{*}img").get("src") == urljoin(
        f"https://arxiv.org/html/{version}", native["src"]
    )
    assert article.sections[-1].kind == "body"


def _authors(tmp_path, version, *, catalogue=False):
    from paper_fetch.providers.arxiv import ArxivClient
    from tests.support._paper_fetch_support import FixtureHtmlTransport

    fragment = (FIXTURES / f"{version}-authors.html").read_text()
    raw = f'<article class="ltx_document">{fragment}</article>'
    derived = {"arxiv_id": version, "doi": "10.48550/arxiv." + version}
    metadata = dict(derived)
    if catalogue:
        listing = BeautifulSoup(
            (FIXTURES / f"{version}-catalogue.html").read_text(), "lxml"
        )
        if listing.h1:
            metadata["title"] = listing.h1.get_text(strip=True).removeprefix("Title:")
        metadata["authors"] = [
            a.get_text(strip=True) for a in listing.select(".authors a")
        ]
    client = ArxivClient(FixtureHtmlTransport({}), {})
    payload = client._extract_html_payload(
        derived,
        raw.encode(),
        f"https://arxiv.org/html/{version}",
        "text/html",
        catalogue=metadata if catalogue else None,
    )
    if catalogue:
        payload = client._payload_with_abstract_metadata(
            payload,
            derived_metadata=derived,
            abstract_metadata=metadata,
            metadata_warnings=[],
            abstract_page=(
                listing,
                (FIXTURES / f"{version}-catalogue.html").read_bytes(),
            ),
        )
    article, _ = graphic_article(client, payload.content, payload)
    saved, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "none", root=tmp_path
    )
    assert not checks.issues and not checks.publication.issues
    data = json.loads(saved["objects.json"])["metadata"]
    if catalogue:
        assert data["authors"] == metadata["authors"]
    return BeautifulSoup(fragment, "lxml"), data, saved["body.md"].decode()


def test_contact_key_distinguishes_roles_on_shared_byline(tmp_path):
    native, data, _ = _authors(tmp_path, "2412.10302v1", catalogue=True)
    members = data["author_records"]
    core, lead = data["contributions"]
    [contact] = data["author_notes"]
    keys = native.select(".ltx_role_correspondent sup")
    for record, marker in zip([core, lead, contact], keys, strict=True):
        assert record["source_text"] == marker.next_sibling.strip().removeprefix(": ")
        assert record["source_selector"] == "#" + marker["id"].replace(".", r"\.")
    assert core["author_ids"] == [a["author_id"] for a in members[:5]]
    assert lead["author_ids"] == [members[4]["author_id"]]
    assert members[4]["contribution_ids"] == [core["record_id"], lead["record_id"]]
    assert contact["author_ids"] == [members[-1]["author_id"]]
    assert [a for a in members if a["corresponding"]] == [members[-1]]
    assert not any(a["equal_contribution"] for a in members)


@pytest.mark.parametrize("version", ["2503.04697v2", "2504.01943v2"])
def test_shared_mailbox_is_not_a_personal_affiliation(tmp_path, version):
    native, data, body = _authors(tmp_path, version, catalogue=True)
    mailbox = native.select_one("span.ltx_font_typewriter").get_text(strip=True)
    [address] = [n for n in data["author_notes"] if n["role"] == "email"]
    assert address["source_text"] == mailbox and not address["author_ids"]
    assert mailbox in body
    assert not any(a["affiliation_ids"] for a in data["author_records"])
    if link := native.select_one("a.ltx_url"):
        assert [u["text"] for u in data["affiliations"]] == [
            "NVIDIA",
            "Santa Clara, CA 95051, USA",
        ]
        [pointer] = [n for n in data["author_notes"] if n["links"]]
        assert pointer["role"] == "author_note" and pointer["links"] == [link["href"]]
    else:
        assert [u["text"] for u in data["affiliations"]] == [
            "Carnegie Mellon University"
        ]


@pytest.mark.parametrize("version", ["2503.19786v1", "2407.21783v3", "2410.12881v2"])
def test_every_standalone_creator_keeps_its_full_name(tmp_path, version):
    native, data, body = _authors(tmp_path, version)
    if marker := native.select_one(".ltx_personname .ltx_ERROR"):
        note = native.find("p")
        assert note.get_text().startswith(marker.next_sibling.strip())
        assert note.find(string=True).strip() in body
        marker.next_sibling.extract()
        marker.extract()
    assert data["authors"] == [
        n.get_text(strip=True) for n in native.select(".ltx_personname")
    ]


def test_article_level_notes_keep_their_markers_without_assigning_unmarked_names(
    tmp_path,
):
    raw, article, body, _ = _read(tmp_path, "2412.04139v4", direct=True)
    notes = [s for s in article.sections if s.heading == "Notes"]
    native = raw.select("span.ltx_role_footnotetext")
    assert len(notes) == len(native) == 2
    for section, node in zip(notes, native, strict=True):
        assert section.kind == "back_matter" and not section.parent_id
        assert section.source_selector == "#" + node["id"]
        assert (
            body.count(
                f"<sup>{node.sup.get_text()}</sup> " + "$" + node.math["alttext"] + "$"
            )
            == 1
        )
    assert not article.metadata.contributions


def test_pretitle_legend_applies_only_to_starred_people(tmp_path):
    source, data, body = _authors(tmp_path, "2506.04178v2", catalogue=True)
    names = source.select_one(".ltx_personname").get_text(" ", strip=True).split(",")
    printed = [name.strip() for name in names if name.strip().endswith("*")]
    credited = [a for a in data["author_records"] if a["equal_contribution"]]
    assert [a["display_name"] + "*" for a in credited] == printed
    assert len(credited) == 5
    [statement] = data["contributions"]
    assert statement["author_ids"] == [a["author_id"] for a in credited]
    assert body.count("<sup>0</sup>") == body.count("denote equal contribution.") == 1
    assert (
        "Stanford University" in body and "Stanford University" not in data["authors"]
    )


def test_two_distinct_support_paragraphs_remain_separate(tmp_path):
    native, article, body, _ = _read(tmp_path, "2506.04178v2-funding", direct=True)
    second, third = native.find(id="Sx1.p2.1"), native.find(id="Sx1.p3.1")
    assert [f.source_selector for f in article.metadata.funding] == [
        "#" + p["id"].replace(".", r"\.") for p in (second, third)
    ]
    assert all(not f.recipient_ids for f in article.metadata.funding)
    assert body.count("This research is also supported by NSF Grants") == 1


@pytest.mark.parametrize(
    ("name", "labels"),
    [
        ("2402.19173v1-tables", ["Table 21:", "Table 22:"]),
        ("2402.00838v4", ["Table 4:"]),
        ("2402.00838v4-header", ["Table 8:"]),
        ("2404.14219v4", [None]),
        ("2404.14219v4-table", ["Table 3:"]),
    ],
)
def test_scaled_tables_keep_row_groups_headers_and_cell_notes(tmp_path, name, labels):
    source, article, body, entries = _read(tmp_path, name)
    tables = [o for o in article.object_registry.objects.values() if o.kind == "table"]
    assert [e["label"] for e in entries if e["kind"] == "table"] == labels
    grids = source.select("span.ltx_tabular:not(.ltx_tabular *)")
    for grid, table in zip(grids, tables, strict=True):
        [part] = table.parts
        groups = grid.select(":scope > .ltx_thead,:scope > .ltx_tbody") or [grid]
        for native, actual in zip(groups, part.groups, strict=True):
            assert actual.role == (
                "thead" if "ltx_thead" in native["class"] else "tbody"
            )
            for raw, row in zip(
                native.select(":scope > .ltx_tr"), actual.rows, strict=True
            ):
                assert [c.tag for c in row] == [
                    "th" if "ltx_th" in c["class"] else "td"
                    for c in raw.select(":scope > .ltx_td")
                ]
        if note := grid.select_one(".ltx_role_footnote"):
            [definition] = table.notes
            content = note.select_one(".ltx_note_content")
            native_paths = {id(node): path for path, node in source_elements(source)}
            relative = native_paths[id(content)].removeprefix(native_paths[id(grid)])
            assert definition.source.node_path == part.source.node_path + relative
            assert body.count(f"<sup>{note.sup.get_text()}</sup>") == 2
            assert body.count("we do not report Tülu 2 TruthfulQA") == 1
        if table.label:
            assert body.count("**" + table.label + "**") == 1


@pytest.mark.parametrize(
    ("version", "count"),
    [("2402.00159v2", 36), ("2402.00838v4", 43), ("2411.04905v3", 19)],
)
def test_complete_printed_name_rows_match_the_same_version(tmp_path, version, count):
    source, data, _ = _authors(tmp_path, version, catalogue=True)
    people = source.select(".ltx_personname")
    printed = "".join(
        text
        for person in people
        for text in person.strings
        if not text.find_parent("sup")
    )
    assert len(data["author_records"]) == count
    assert "".join(printed.split()).replace("\u200b", "") == "".join(
        "".join(data["authors"]).split()
    )
    assert len({card["source_selector"] for card in data["author_records"]}) == len(
        people
    )


def test_numbered_units_follow_names_in_identical_creator_containers(tmp_path):
    source, data, _ = _authors(tmp_path, "2504.21798v2", catalogue=True)
    people = source.select(".ltx_personname")
    units = data["affiliations"]
    assert len(units) == 4
    assert [u["text"] for u in units] == [
        p.sup.next_sibling.strip() for p in people[-4:]
    ]
    keys = {u["source_label"]: u["affiliation_id"] for u in units}
    for person, card in zip(people[:-4], data["author_records"], strict=True):
        assert card["display_name"] == person.sup.previous_sibling.strip()
        assert card["affiliation_ids"] == [keys[person.sup.get_text(strip=True)]]


@pytest.mark.parametrize("name", ["2504.21798v2-notes", "2402.00159v2-notes"])
def test_nested_list_notes_follow_the_outer_list_in_source_order(tmp_path, name):
    source, article, body, _ = _read(tmp_path, name)
    [notes] = [s for s in article.sections if s.heading == "Notes"]
    assert notes.kind == "back_matter"
    native = source.select("span.ltx_role_footnote")
    assert len(native) > 0
    assert notes.source_selector == "#" + native[0]["id"]
    before, after = body.split("## Notes")
    offset = 0
    for item in native:
        label = f"<sup>{item.sup.get_text()}</sup>"
        assert label in before
        assert after.count(label) == 1
        offset = after.index(label, offset) + len(label)

"""CC BY LaTeXML articles and their independently captured arXiv catalogue pages."""

import base64
import json
import os
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from paper_fetch.models.segments import Link, ObjectEmbed, Text, walk_content
from paper_fetch.providers._replay import extract_source_payload
from paper_fetch.runtime import RuntimeContext
from paper_fetch.source_snapshot import SourceSnapshotBundle
from tests.support._paper_fetch_support import RecordingTransport, http_response
from tests.support.acquired_publisher_inputs import _record
from tests.support.arxiv_browser_replay import replay_client
from tests.support.object_content import assert_svg_content, svg_content_signature
from tests.support.replay import freeze_reading_artifacts
from tests.support.verification.source_audit import audit_source
from tests.support.verification.source_coverage import source_elements, source_selector


def _replay(version, tmp_path):
    doi = "10.48550/arxiv." + version
    primary, original = _record(doi, "acquisition/original.html")
    additional, abstract = _record(doi, "acquisition/arxiv-abstract.html")
    tree = BeautifulSoup(original.decode(), "lxml")
    catalogue = BeautifulSoup(abstract.decode(), "lxml")
    # The unversioned catalogue explicitly points to the edition being replayed.
    landing = catalogue.select_one("#abs .arxividv a[href]")["href"]
    assert landing == additional["versioned_url"] == "https://arxiv.org/abs/" + version
    assert primary["final_url"] == "https://arxiv.org/html/" + version
    assert additional["parent_resource_id"] == primary["resource_id"] == "primary"
    transport = RecordingTransport(
        {
            ("GET", url): http_response(url, content, "text/html; charset=UTF-8")
            for url, content in ((landing, abstract), (primary["final_url"], original))
        }
    )
    env = {
        k: os.environ[k]
        for k in ("MATHML_TO_LATEX_NODE_BIN", "PAPER_FETCH_FORMULA_TOOLS_DIR")
        if k in os.environ
    }
    client = replay_client(transport, env)
    metadata = {"doi": doi, "arxiv_id": version}
    with RuntimeContext(env=env, asset_profile="none") as ctx:
        payload = client.fetch_raw_fulltext(doi, metadata, context=ctx)
        client.validate_raw_payload_identity(doi, metadata, payload)
        model = client.to_article_model(metadata, payload, context=ctx)
        snapshot = SourceSnapshotBundle.capture("arxiv", doi, metadata, payload.content)
        assert snapshot.primary == original
        assert snapshot.resources["arxiv-abstract.html"] == abstract
        offline = extract_source_payload(client, snapshot, ctx)
        replay = client.to_article_model(metadata, offline, context=ctx)
    assert [call["url"] for call in transport.calls] == [landing, primary["final_url"]]
    assert model.quality.has_fulltext and model.doi == doi
    assert model.object_registry == replay.object_registry
    assert model.sections == replay.sections and model.references == replay.references
    assert len(model.references) == len(tree.select("article .ltx_bibitem"))
    assert model.metadata.authors == [
        " ".join(a.get_text().split()) for a in catalogue.select("#abs .authors a")
    ]
    licence = catalogue.select_one("#abs-outer .full-text > .abs-license > a[href]")
    assert model.metadata.license_urls == [licence["href"]] == [primary["license"]]
    source_report = audit_source(payload.content, model)
    assert {issue["code"] for issue in source_report["checks"]["issues"]} <= {
        "formula_degraded"
    }
    saved, checks = freeze_reading_artifacts(
        replay, tmp_path / "reading", "all", root=tmp_path, operation="index"
    )
    assert not checks.issues and not checks.publication.issues
    objects = json.loads(saved["objects.json"])["objects"]
    assert list(model.object_registry.objects) == [o["object_id"] for o in objects]
    origins = {
        (origin.source.node_path, origin.role): obj
        for obj in model.object_registry.objects.values()
        for origin in obj.origins
        if origin.role in {"image", "definition"}
    }
    paths = {id(node): path for path, node in source_elements(tree)}
    return (
        tree.article,
        paths,
        origins,
        model,
        saved["body.md"],
        {o["object_id"]: o for o in objects},
    )


def _delivery(body, entry, role):
    (use,) = (use for use in entry["occurrences"] if use["role"] == role)
    return body[use["start_byte"] : use["end_byte"]].decode()


def test_scaled_grids_and_illustrations_keep_their_printed_owners(tmp_path):
    raw, paths, origins, model, body, objects = _replay("2512.13961v2", tmp_path)
    preamble = raw.h1.find_previous_siblings(class_="ltx_para")[::-1]
    assert len(preamble) == 4
    assert [(s.kind, s.source_selector) for s in model.sections[:4]] == [
        ("front_matter", source_selector(p)) for p in preamble
    ]
    grids = [
        node
        for node in raw.select(
            "figure.ltx_table .ltx_transformed_inner span.ltx_tabular"
        )
        if not node.find_parent(class_="ltx_tabular")
    ]
    assert len(grids) == 16
    for grid in grids:
        figure = grid.find_parent("figure")
        obj = origins[paths[id(figure)], "definition"]
        (part,) = obj.parts
        assert part.source.node_path == paths[id(grid)] and part.status == "exact"
        rendered = _delivery(body, objects[obj.object_id], "table_body")
        rows = BeautifulSoup(rendered, "lxml").select("tr")
        actual = [row for group in part.groups for row in group.rows]
        for row, cells, shown in zip(
            grid.select(":scope > span.ltx_tr"), actual, rows, strict=True
        ):
            for src, cell, td in zip(
                row.find_all(recursive=False),
                cells,
                shown.select(":scope > td"),
                strict=True,
            ):
                assert cell.source.node_path == paths[id(src)]
                assert cell.native_id == src.get("id")
                col = next(
                    (
                        c.removeprefix("ltx_colspan_")
                        for c in src["class"]
                        if c.startswith("ltx_colspan_")
                    ),
                    None,
                )
                assert cell.declared_colspan == col
                assert int(td.get("colspan", 1)) == int(col or 1)
                if not src.find(["math", "a"]) and not src.find(class_="ltx_note"):
                    text = "".join(
                        t.value
                        for t in walk_content(cell.content)
                        if isinstance(t, Text)
                    )
                    assert (
                        "".join(src.get_text().split())
                        == "".join(text.split())
                        == "".join(td.get_text().split())
                    )

    first, second = [
        origins[paths[id(n)], "definition"]
        for n in raw.find(id="Ax2.T39").find_all("figure")
    ]
    assert first.label == "Table 38:" and "Ax2.T39" not in first.reference_targets
    assert second.label == "Table 39:" and "Ax2.T39" in second.reference_targets
    links = raw.select('a[href="#Ax2.T39"]')
    assert len(links) == 3 and all(a.get_text(strip=True) == "39" for a in links)
    assert [use["role"] for use in objects[second.object_id]["occurrences"]].count(
        "cross_reference"
    ) == 3

    markers = raw.find(id="Ax2.I11").select("li > .ltx_tag_item img")
    assert len(markers) == 3
    for marker in markers:
        obj = origins[paths[id(marker)], "image"]
        assert any(
            isinstance(item, ObjectEmbed) and item.object_id == obj.object_id
            for section in model.sections
            for item in walk_content(section.segments)
        )
        assert marker["src"].split("/")[-1] in _delivery(
            body, objects[obj.object_id], "inline_media"
        )
    vectors = raw.select("svg.ltx_picture:has(foreignobject)")
    assert len(vectors) == 4
    for svg in vectors:
        obj = origins[paths[id(svg)], "image"]
        (rep,) = (r for r in obj.representations if r.role == "image")
        uri = rep.source_locator["url"]
        assert uri.startswith("data:image/svg+xml;base64,")
        assert_svg_content(
            svg_content_signature(svg),
            base64.b64decode(uri.split(",", 1)[1], validate=True),
        )


def test_title_page_note_badges_shared_figure_and_appendix_grid(tmp_path):
    raw, paths, origins, model, body, objects = _replay("2507.07024v4", tmp_path)
    note = raw.find(id="footnotex1")
    content = note.select_one(".ltx_note_content")
    (section,) = [
        s
        for s in model.sections
        if any(block.source.node_path == paths[id(content)] for block in s.segments)
    ]
    assert section.kind == "back_matter" and not section.parent_id
    marker = note.select_one(":scope > .ltx_note_mark").get_text()
    text = content.find(class_="ltx_note_type").next_sibling.strip()
    assert body.count(f"<sup>{marker}</sup> {text}".encode()) == 1

    rows = raw.find(id="p1").select("tr")
    assert [len(row.select("object")) for row in rows] == [1, 1, 0]
    for row in rows:
        label = row.select_one(".ltx_font_bold").get_text(strip=True)
        anchor = row.select_one("a[href]")
        assert label.encode() in body
        assert any(
            isinstance(t, Link)
            and t.source.node_path == paths[id(anchor)]
            and t.destination
            == urljoin(model.object_registry.source_url, anchor["href"])
            for s in model.sections
            for t in walk_content(s.segments)
        )
        if icon := row.find("object"):
            assert (paths[id(icon)], "image") not in origins
    shared = raw.find(id="S5.F4")
    assert (paths[id(shared)], "definition") not in origins
    panels = [origins[paths[id(sub)], "definition"] for sub in shared.select("figure")]
    assert [(p.label, "S5.F4" in p.reference_targets) for p in panels] == [
        ("Figure 3", False),
        ("Figure 4", True),
    ]
    figure = raw.find(id="A1.F5")
    obj = origins[paths[id(figure)], "definition"]
    assert obj.kind == "table" and obj.label == figure.select_one(
        ".ltx_tag_figure"
    ).get_text(strip=True)
    assert obj.parts[0].source.node_path == paths[id(figure.table)]
    assert _delivery(body, objects[obj.object_id], "table_body")

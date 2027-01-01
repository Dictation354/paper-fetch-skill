"""Original publisher evidence and shared table extraction after JSON round-trip."""

import json
from collections import Counter
from copy import deepcopy
from dataclasses import asdict
from functools import partial

import pytest
from bs4 import BeautifulSoup

from paper_fetch.extraction.rich_text import read_blocks, source_ref
from paper_fetch.extraction.source_ledger import (
    DocumentSources,
    Resource,
    local_name,
)
from paper_fetch.extraction.table_grid import (
    Covered,
    Missing,
    table_parts,
)
from paper_fetch.extraction.table_parts import render_table_warning, table_fragment
from paper_fetch.extraction.xml_tables import read_xml_table
from paper_fetch.models.objects import registry_from_payload
from paper_fetch.models.segments import ObjectEmbed, segment_text
from tests.golden_corpus import golden_corpus_fixture_for_doi
from tests.paths import REPO_ROOT
from tests.support.fidelity_sources import check_objects
from tests.support.replay import replay_with_content
from tests.support.table_evidence import (
    TableEvidence,
    table_sources,
    viewer_tables,
    xml_tables,
)
from tests.support.verification.fidelity import Checks
from tests.support.verification.inline_fidelity import xml_targets
from tests.support.verification.observations import observe
from tests.support.verification.source_coverage import source_elements
from tests.support.verification.table_fidelity import (
    check_rendered_table,
    check_table_part,
    check_xml_table,
    observe_table,
)

SOURCES = tuple(table_sources())


def test_table_regression_corpus_is_accounted_for():
    for source in SOURCES:
        source.read()
    xml = [s for s in SOURCES if s.is_xml]
    assert len(xml) == 22
    assert Counter(s.provider for s in xml for _ in s.roles) == {
        "copernicus": 45,
        "elsevier": 23,
        "frontiers": 6,
        "plos": 24,
    }
    assert sum(len(r.rows) for s in xml for r in s.roles) == 102
    html = [s for s in SOURCES if not s.is_xml]
    assert len({s.doi for s in html if s.pipe_bodies_52}) == 51
    assert len({s.doi for s in html if s.equations}) == 13
    assert sum(s.equations for s in html) == 549
    assert Counter(r.role for s in html for r in s.roles) == {
        "table": 122,
        "inline": 4,
        "mirror": 20,
        "algorithm": 1,
        "list": 5,
        "box": 3,
        "figure": 2,
        "note": 7,
        "glossary": 3,
        "attachments": 9,
        "authors": 1,
        "resources": 1,
        "metrics": 6,
        "spacer": 1,
    }


def _check_file(path, part, body, registry=None):
    path.write_bytes(body.encode("utf-8"))
    checks = Checks()
    check_rendered_table(
        checks,
        part,
        path.read_bytes().decode("utf-8"),
        target=path.name,
        registry=registry,
    )
    assert checks.checked["G5"] and not checks.issues


@pytest.mark.parametrize(
    "source", [s for s in SOURCES if s.is_xml], ids=lambda s: s.doi
)
def test_xml_table_parts_and_graphic_roles_by_native_anchor(source, tmp_path):
    raw = source.read()
    resource = Resource("primary", "xml", raw, "https://doi.org/" + source.doi)
    original = resource.parse()
    expected = [e for e in observe(resource, original).objects if e.kind == "table"]
    assert [e.anchor for e in expected] == [r.anchor for r in source.roles]
    originals = dict(source_elements(original))

    inputs = DocumentSources()
    inputs.add(resource)
    with inputs.extract(source.provider, source.doi, source.route) as registry:
        blocks = [
            read_xml_table(node, source_url=resource.url)
            for path, node in source_elements(inputs.roots["primary"])
            if local_name(node) == "table-wrap"
            or (
                local_name(node) == "table"
                and "/table-wrap[" not in path
                and path.count("/table[") == 1
            )
        ]
        restored = registry_from_payload(json.loads(json.dumps(asdict(registry))))
        assert restored == registry
        tables = [t for t in restored.objects.values() if t.kind == "table"]
        checks = Checks()
        check_objects(checks, expected, [asdict(t) for t in tables])
        assert not checks.issues
        raw_tables = xml_tables(raw)
        for i, (native, fact, record, obj, items) in enumerate(
            zip(raw_tables, expected, source.roles, tables, blocks, strict=True)
        ):
            anchor, graphic, parts = native
            rows = tuple(
                len(p.findall(".//{*}row") or p.findall(".//{*}tr")) for p in parts
            )
            assert (
                TableEvidence("dual" if graphic is not None else "table", anchor, rows)
                == record
            )
            assert tuple(len(p.grid) for p in obj.parts) == rows
            assert all(p.status == "exact" for p in obj.parts)
            check_xml_table(
                checks,
                originals[fact.source.node_path],
                obj,
                source=fact.source,
                source_url=resource.url,
                blocks=items,
            )
            assert not checks.issues
            rendered = [segment_text(item, restored.resolve) for item in items]
            assert rendered == [segment_text(item, registry.resolve) for item in items]
            bodies = [
                (item.part_id, text)
                for item, text in zip(items, rendered, strict=True)
                if isinstance(item, ObjectEmbed) and item.role == "table_body"
            ]
            for part, (part_id, body) in zip(obj.parts, bodies, strict=True):
                assert part_id == part.part_id
                _check_file(tmp_path / f"{i}-{part_id}.md", part, body)
            images = [r for r in obj.representations if r.role == "image"]
            assert len(images) == int(graphic is not None)
            if graphic is not None:
                assert images[0].acquisition_status == "not_requested"
                assert images[0].source_locator["original_url"] == graphic.get(
                    "{http://www.w3.org/1999/xlink}href"
                )


def _check_part(node, source, part, resource, nodes, path, registry=None):
    (evidence,) = observe_table(
        node, source=part.source, source_url=resource.url, provider=source
    )
    checks = Checks()
    check_table_part(checks, evidence, part, targets=xml_targets(nodes))
    assert not checks.issues
    resolve = registry._cell_object if registry else None
    _check_file(path, part, table_fragment(part, resolve=resolve).text, registry)


def _silverchair_grid(table):
    table = deepcopy(table)
    # Oxford's hidden punctuation is absent from the matching modal headers.
    for span in table.select("th span[aria-hidden=true]"):
        if span.get_text(strip=True) == "." and span.get("style") == "display: none;":
            span.decompose()
    return [
        [
            (
                c.name,
                c.get("rowspan"),
                c.get("colspan"),
                " ".join(c.get_text().replace("\u2060", "").split()),
                [(n.name, n.get_text()) for n in c.select("sup, sub, math")],
                [a["href"] for a in c.select("a[href]") if a["href"] != "javascript:;"],
            )
            for c in row.select("th,td")
        ]
        for row in table.select("tr")
    ]


@pytest.mark.parametrize(
    "source", [s for s in SOURCES if not s.is_xml], ids=lambda s: s.doi
)
def test_html_original_grids_have_the_reviewed_roles_and_order(source, tmp_path):
    soup = BeautifulSoup(source.read().decode("utf-8"), "lxml")
    equations = soup.select("table.ltx_eqn_table")
    assert len(equations) == source.equations
    assert all(e.get("id") and e.math for e in equations)
    tables = soup.select("table:not(.ltx_eqn_table)")
    viewer = viewer_tables(soup) if source.provider == "tandf" else {}
    if source.provider == "springer" and not tables:
        anchors = [
            link.find_parent(class_="c-article-table")["id"]
            for link in soup.select('.c-article-table a[href*="/tables/"]')
        ]
        assert anchors == [
            r.anchor for s in SOURCES if s.doi == source.doi for r in s.roles
        ]
    fixture = golden_corpus_fixture_for_doi(source.doi)
    payload, article = replay_with_content(fixture, asset_profile="none")
    resources = payload.source_inputs.sources.resources
    (rid,) = (key for key, res in resources.items() if res.sha256 == source.sha256)
    registry = registry_from_payload(
        json.loads(json.dumps(asdict(article.object_registry)))
    )
    assert registry == article.object_registry
    parts = {
        (p.source.resource_id, p.source.node_path): p
        for obj in registry.objects.values()
        for p in obj.parts
    }
    originals = dict(source_elements(soup))
    positions = {id(n): path for path, n in originals.items()}
    for i, (table, record) in enumerate(zip(tables, source.roles, strict=True)):
        role, anchor = record.role, record.anchor
        assert (len(table.select("tr")),) == record.rows
        if role in {"table", "inline", "algorithm"}:
            if viewer:
                resource = resources[f"subresources/table-{anchor}.html"]
                page = resource.parse()
                nodes = dict(source_elements(page))
                raw = page.table
                assert raw == viewer[anchor]
                position = next(k for k, n in nodes.items() if n is raw)
            else:
                resource, nodes = resources[rid], originals
                raw, position = table, positions[id(table)]
            part = parts.pop((resource.resource_id, position))
            _check_part(
                raw,
                source.provider,
                part,
                resource,
                nodes,
                tmp_path / f"{i}.md",
                registry,
            )
            assert len(part.grid) == len(raw.select("tr")) == record.rows[0]
            assert not any(isinstance(s, Missing) for row in part.grid for s in row)
            assert part.status == (
                "normalized" if source.doi == "10.1126/sciadv.adm9732" else "exact"
            )
            if source.doi == "10.1126/sciadv.adm9732":
                rows = raw.select("tbody > tr")
                assert len(rows) == 14
                assert len(raw.select("thead > tr")) == 1
                assert len(raw.select("thead > tr > th")) == 7
                assert rows[-3].select_one('[rowspan="4"]')
                assert {len(row) for row in part.grid} == {7}
                assert part.reasons == ("rowspan_clamped_to_row_group",)
                assert part.format == "semantic_html"
                assert isinstance(part.grid[-1][0], Covered)
                assert 'rowspan="3"' in (tmp_path / f"{i}.md").read_text()
        if role == "mirror":
            main = table.parent.find_previous_sibling(class_="table-overflow").table
            assert (
                table.find_parent(class_="table-wrap").select_one(".table-wrap-title")[
                    "id"
                ]
                == anchor
            )
            assert _silverchair_grid(main) == _silverchair_grid(table)
        elif source.provider == "tandf" and role != "list":
            assert table["data-paper-fetch-hydrated-table"] == anchor
            assert len(viewer[anchor].select("tr")) == record.rows[0]
        elif role == "list":
            assert table.parent["id"] == anchor and "listgroup" in table["class"]
        elif role == "box":
            assert table["id"] == anchor and table.select_one("td p")
        elif role == "figure":
            assert table.find_parent("figure")["id"] == anchor
            assert table.select_one("object, img")
        elif role == "spacer":
            assert table.select_one(".ltx_rule") and not table.get_text(strip=True)
        elif role == "authors":
            assert table.select('a[href^="mailto:"]')
        elif role == "resources":
            assert all(
                row.a and row.select_one("img,object") for row in table.select("tr")
            )
        elif role == "attachments":
            assert "support-info__table" in table["class"] and table.select("a[href]")
        elif role == "metrics":
            assert table.find_parent(class_="artmet-table")
        elif role == "note":
            assert table.find_parent(class_=anchor)
        elif role == "glossary":
            assert table.find_parent(id=anchor)
        elif source.provider == "springer":
            assert table.find_parent(class_="c-article-table-container")
        else:
            assert role in {"inline", "table"} and soup.find(id=anchor) is not None


def test_science_short_capture_last_slot_is_missing(tmp_path):
    path = REPO_ROOT / (
        "tests/fixtures/golden_criteria/10.1126_sciadv.abj3309/acquisition/"
        "source-completion-2026-09-18/001-browser_rendered_dom.html"
    )
    table = BeautifulSoup(path.read_text(encoding="utf-8"), "lxml").select("table")[2]
    resource = Resource(
        "primary",
        "html",
        path.read_bytes(),
        "https://www.science.org/doi/10.1126/sciadv.abj3309",
    )
    (part,) = table_parts(
        table,
        source=source_ref(table, "table"),
        read_cell=partial(read_blocks, source_url=resource.url),
        provider="science",
    )
    _check_part(table, "science", part, resource, {}, tmp_path / "T3.md")
    assert part.format == "pipe_markdown"
    assert part.status == "normalized" and part.reasons == (
        "source_trailing_cell_missing",
    )
    assert part.grid[-1][-1] == Missing()
    assert "data row 3 supplies 2 of 3 cells" in render_table_warning(part)
    assert (tmp_path / "T3.md").read_text().splitlines()[-1].split("|")[
        -2
    ].strip() == ""
    rows = table.select("tr")
    assert [len(r.select("th,td")) for r in rows] == [3, 3, 3, 2]
    assert not table.select("[rowspan],[colspan]")

"""Reviewed table occurrences in the original publisher responses.

The TSV records the source order (including non-data roles), each native anchor
and physical row counts per part. Equation tables are counted separately.
The stage and pipe counts refer to the archived revision 52 reading files only.
"""

import csv
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from bs4 import BeautifulSoup
from defusedxml import ElementTree

from tests.paths import REPO_ROOT


@dataclass(frozen=True)
class TableEvidence:
    role: str
    anchor: str
    rows: tuple[int, ...]


@dataclass(frozen=True)
class TableSource:
    provider: str
    route: str
    doi: str
    template: str
    stage_52: str
    source: Path
    sha256: str
    equations: int
    roles: tuple[TableEvidence, ...]
    pipe_bodies_52: int

    def read(self):
        raw = self.source.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == self.sha256
        return raw

    @property
    def is_xml(self):
        return self.source.suffix == ".xml"


def table_sources():
    with (REPO_ROOT / "tests/fixtures/table-evidence.tsv").open(encoding="utf-8") as f:
        lines = csv.reader(f, delimiter="\t")
        next(lines)
        for (
            provider,
            route,
            doi,
            template,
            stage,
            path,
            sha,
            eqs,
            roles,
            pipes,
        ) in lines:
            observations = []
            for value in roles.split():
                role, descriptor = value.split(":")
                anchor, rows = descriptor.split("=")
                observations.append(
                    TableEvidence(role, anchor, tuple(map(int, rows.split(","))))
                )
            yield TableSource(
                provider,
                route,
                doi,
                template,
                stage,
                REPO_ROOT / path,
                sha,
                int(eqs),
                tuple(observations),
                int(pipes),
            )


def xml_tables(raw):
    """Read original JATS definitions, dual alternatives and CALS groups only."""
    root = ElementTree.fromstring(raw)
    wraps = root.findall(".//{*}table-wrap") or root.findall(".//{*}table")
    for wrap in wraps:
        parts = wrap.findall(".//{*}tgroup") or wrap.findall(".//{*}table")
        graphic = wrap.find("./{*}alternatives/{*}graphic")
        if graphic is not None:
            assert graphic.get("{http://www.w3.org/1999/xlink}href")
        yield wrap.get("id"), graphic, parts


def viewer_tables(soup):
    """Keep T&F viewer fragments distinct from the browser's flat row matrix."""
    script = next(
        s.string
        for s in soup.find_all("script")
        if "tandf.tfviewerdata" in (s.string or "")
    )
    payload, _ = json.JSONDecoder().raw_decode(
        script.split("tandf.tfviewerdata", 1)[1].lstrip(" =")
    )
    return {
        e["id"]: BeautifulSoup(e["content"], "lxml").table for e in payload["tables"]
    }


def simple_part(source, header, row, *, part_id="p1"):
    """A two-row, unspanned IR fixture with explicit cells, independent of parsing."""
    from paper_fetch.extraction.table_grid import (
        ExplicitEmpty,
        Occupied,
        RowGroup,
        SourceCell,
        TablePart,
    )
    from paper_fetch.models.segments import Paragraph, SourceRef, Text

    groups = []
    slots = []
    for role, tag, values in (("thead", "th", header), ("tbody", "td", row)):
        path = f"{source}/{role}[1]"
        cells = []
        positions = []
        for index, value in enumerate(values, 1):
            key = f"{role}-{index}"
            ref = SourceRef("primary", f"{path}/tr[1]/{tag}[{index}]", "table_cell")
            content = (Paragraph(ref, (Text(ref, value),)),) if value else ()
            cells.append(SourceCell(key, ref, tag, content))
            positions.append(Occupied(key) if value else ExplicitEmpty(key))
        groups.append(
            RowGroup(SourceRef("primary", path, "row_group"), role, (tuple(cells),))
        )
        slots.append(tuple(positions))
    return TablePart(
        part_id,
        SourceRef("primary", source, "table_body"),
        tuple(groups),
        tuple(slots),
        "exact",
        (),
        "pipe_markdown",
    )


def xml_table_case(xml, *, provider="example", url="https://journal.example/papers/1"):
    """Exercise the XML definition entry point and render the JSON-restored model."""
    from dataclasses import asdict

    from paper_fetch.extraction.source_ledger import DocumentSources, Resource
    from paper_fetch.extraction.xml_tables import read_xml_table
    from paper_fetch.models.objects import registry_from_payload
    from paper_fetch.models.segments import segment_text

    sources = DocumentSources()
    sources.add(Resource("primary", "xml", xml.encode(), url))
    with sources.extract(provider, "10.0000/test", "direct_xml") as registry:
        blocks = read_xml_table(sources.roots["primary"], source_url=url)
        restored = registry_from_payload(json.loads(json.dumps(asdict(registry))))
        assert restored == registry
        body = "\n\n".join(segment_text(b, restored.resolve) for b in blocks)
        assert body == "\n\n".join(segment_text(b, registry.resolve) for b in blocks)
    return sources, restored, body

"""Small manually verified source and frozen-file controls. No project renderer."""

import json
from dataclasses import asdict
from hashlib import sha256

from bs4 import BeautifulSoup

from paper_fetch.models.objects import (
    MediaFile,
    ObjectRegistry,
    PaperObject,
    Representation,
)
from paper_fetch.models.render_map import RenderDecision, RenderMap
from paper_fetch.models.schema import (
    FetchEnvelope,
    RenderOptions,
    Section,
    SupplementaryResult,
)
from paper_fetch.models.segments import (
    CodeBlock,
    Link,
    ObjectEmbed,
    Paragraph,
    SourceRef,
    Styled,
    Text,
)
from paper_fetch.workflow.acceptance.delivery_fidelity import DeliveryInput
from tests.support.table_evidence import simple_part

SOURCE = SourceRef("primary", "/article[1]/body[1]/sec[2]", "body")
FIRST_TABLE = "| Plot | μg |\n| --- | --- |\n| β | 10 |"
SECOND_TABLE = "| Plot | μg |\n| --- | --- |\n| Ω | 20 |"
REFERENCE = "[表一](#t1)"
EXTERNAL = "[other](https://other.example/paper#t1)"
CODE = "```python\n# References\n[表一](#t1)\n\n" + FIRST_TABLE + "\n```"
TABLES_SOURCE = """<article><body><sec id="s1"><title>Results</title>
<p>See <xref rid="t1">表一</xref> and <ext-link href="https://other.example/paper#t1">other</ext-link>.</p>
<table-wrap id="t1"><label>Table 1</label><table>
<thead><tr><th>Plot</th><th>μg</th></tr></thead><tbody><tr><td>β</td><td>10</td></tr></tbody>
</table></table-wrap>
<table-wrap id="t2"><label>Table 2</label><table>
<thead><tr><th>Plot</th><th>μg</th></tr></thead><tbody><tr><td>Ω</td><td>20</td></tr></tbody>
</table></table-wrap>
<code language="python"># References
[表一](#t1)

| Plot | μg |
| --- | --- |
| β | 10 |</code></sec></body></article>"""
TABLES_MARKDOWN = (
    "## Results\n\n"
    f"See {REFERENCE} and {EXTERNAL}.\n\n"
    f"**Table 1**\n\n{FIRST_TABLE}\n\n"
    f"**Table 2**\n\n{SECOND_TABLE}\n\n"
    f"{CODE}\n"
)
SICI = "10.1175/1520-0493(1950)078&lt;0001:VOFEIT&gt;2.0.CO;2"
MATERIAL_URLS = tuple(f"https://example.test/data/{n}.csv" for n in range(1, 5))
MATERIALS_SOURCE = (
    '<article><section id="supplementary">'
    + "".join(
        f'<a id="data-{n}" href="{url}">Source Data Fig. {n}</a>'
        for n, url in enumerate(MATERIAL_URLS, 1)
    )
    + '<a href="https://example.test/movie.mp4">Movie S1</a></section></article>'
)


def encoded(data):
    return json.dumps(data, ensure_ascii=False).encode()


def byte_range(before, value):
    return {
        "start_byte": len(before.encode()),
        "end_byte": len((before + value).encode()),
        "start_line": before.count("\n") + 1,
        "end_line": (before + value).count("\n") + int(not value.endswith("\n")),
    }


HEADER = (
    '---\ntitle: "Plot \\"A\\""\nauthors: "Li, Fu"\ndoi: "10.1000/plot"\n'
    'source: "plos_xml"\nhas_fulltext: true\ncontent_kind: "fulltext"\n'
    'has_abstract: false\ntoken_estimate: 42\n---\n\n# Plot "A"'
)


def article():
    from paper_fetch.models.schema import ArticleModel, Metadata, Quality, Section

    return ArticleModel(
        doi="10.1000/plot",
        source="plos_xml",
        metadata=Metadata(title='Plot "A"', authors=["Li", "Fu"]),
        sections=[Section("Results", 2, "body", "Test", section_id="s")],
        quality=Quality(has_fulltext=True, token_estimate=42),
    )


def controlled_document(*, example=False):
    """Typed content from the two original tables and annotated example."""
    source = article()
    raw = BeautifulSoup(TABLES_SOURCE, "html.parser")
    part_registry = ObjectRegistry(
        source.doi, "plos", "https://example.test/paper", "xml", True
    )
    blocks = [
        Paragraph(
            SOURCE,
            (
                Text(SOURCE, "See "),
                Link(SOURCE, "#t1", (Text(SOURCE, "表一"),), "t1"),
                Text(SOURCE, " and "),
                Link(
                    SOURCE, "https://other.example/paper#t1", (Text(SOURCE, "other"),)
                ),
                Text(SOURCE, "."),
            ),
        ),
    ]
    for n, wrap in enumerate(raw.find_all("table-wrap"), 1):
        key = wrap["id"]
        part = simple_part(
            key,
            [cell.text for cell in wrap.thead.find_all("th")],
            [cell.text for cell in wrap.tbody.find_all("td")],
        )
        part_registry.objects[key] = PaperObject(
            key,
            "table",
            "body",
            "#" + key,
            n - 1,
            wrap.label.text,
            None,
            None,
            False,
            section_id="s1",
            parts=(part,),
            representations=[
                Representation(
                    f"r{n}",
                    "structured_markdown",
                    {},
                    "not_applicable",
                    None,
                    "no_binary_required",
                    part_id="p1",
                )
            ],
        )
        blocks.extend(
            (
                ObjectEmbed(SOURCE, key, "table"),
                ObjectEmbed(SOURCE, key, "table_body", "p1"),
            )
        )
    if example:
        blocks.insert(
            1,
            Paragraph(
                SOURCE, (Styled(SOURCE, "code", (Text(SOURCE, "**Table 1**"),)),)
            ),
        )
    blocks.append(CodeBlock(SOURCE, raw.code.text, "python"))
    source.sections = [
        Section(
            "Results",
            2,
            "body",
            section_id="s1",
            region="body",
            source_scope_id="s1",
            segments=blocks,
        )
    ]
    source.bind_registry(part_registry)
    display = [
        (18, TABLES_MARKDOWN.split("\n\n")[1]),
        (3, "**Table 1**"),
        (10, FIRST_TABLE),
        (3, "**Table 2**"),
        (10, SECOND_TABLE),
        (20, CODE),
    ]
    output = TABLES_MARKDOWN
    if example:
        display.insert(1, (4, "`**Table 1**`"))
        output = output.replace("**Table 1**", "`**Table 1**`\n\n**Table 1**", 1)
    decisions = [
        RenderDecision("header", "article", 45, True, "selected", HEADER),
        *(
            RenderDecision("s1", f"s1/{i}", cost, True, "selected", text)
            for i, (cost, text) in enumerate(display)
        ),
    ]
    return source, decisions, HEADER + "\n\n" + output


DOCUMENT = HEADER + "\n\n" + TABLES_MARKDOWN


def paper_request(source, decisions, text):
    envelope = FetchEnvelope(
        doi=source.doi,
        source=source.source,
        article=source,
        markdown=text,
        quality=source.quality,
    )
    envelope.__dict__["_render_map"] = RenderMap(decisions=decisions)
    return DeliveryInput(envelope, RenderOptions())


def table_delivery(*, example=False):
    source, decisions, text = controlled_document(example=example)
    before, title = text.split("# Plot", 1)
    front = "# Plot" + title.split("## Results", 1)[0]
    body = text[len(before + front) :]
    rows = []
    for sid, heading, level, kind, region, interval in (
        ("article", 'Plot "A"', 1, "title", "front_matter", byte_range(before, front)),
        ("s1", "Results", 2, "body", "body", byte_range(before + front, body)),
    ):
        rows.append(
            dict(
                section_id=sid,
                title=heading,
                heading=heading,
                level=level,
                heading_level=level,
                kind=kind,
                region=region,
                source_scope_id=sid,
                source_selector=None,
                source_order=0,
                source_heading_level=None,
                language=None,
                parent_id=None,
                continuation_of=None,
                content_ranges=[interval],
                subtree_ranges=[interval],
                **interval,
                **{f"subtree_{k}": v for k, v in interval.items()},
            )
        )
    sections = dict(
        schema_version=3,
        index_source="render_map",
        total_bytes=len(text.encode()),
        total_lines=text.count("\n"),
        sections=rows,
    )
    objects = []
    for n, table in enumerate((FIRST_TABLE, SECOND_TABLE), 1):
        oid = f"t{n}"
        rid = f"r{n}"
        part = source.object_registry.objects[oid].parts[0]
        expected = [
            ("caption", f"**Table {n}**", None, None),
            ("table_body", table, rid, "p1"),
        ]
        if n == 1:
            expected.insert(0, ("cross_reference", REFERENCE, None, None))
        occurrences = []
        for role, value, rep_id, part_id in expected:
            start = text.index(value)
            if example and n == 1 and role == "caption":
                start = text.index(value, start + 1)
            prefix = text[:start]
            occurrences.append(
                dict(
                    artifact="body.md",
                    role=role,
                    section_id="s1",
                    representation_id=rep_id,
                    part_id=part_id,
                    column=len(prefix.rpartition("\n")[2]) + 1,
                    **byte_range(prefix, value),
                )
            )
        objects.append(
            dict(
                object_id=oid,
                source_anchor="#" + oid,
                kind="table",
                section_id="s1",
                region="body",
                source_order=n - 1,
                label=f"Table {n}",
                title=None,
                caption=None,
                parent_object_id=None,
                parent_role=None,
                caption_bound=False,
                table_body_status=None,
                source_alt=None,
                export_order=None,
                formula_source=None,
                formula_local=None,
                binding_issue=None,
                origins=[],
                visibility="fully_rendered",
                parts=[
                    dict(
                        part_id="p1",
                        source=asdict(part.source),
                        format="pipe_markdown",
                        status="exact",
                        reasons=[],
                        rows=2,
                        columns=2,
                        visibility="fully_rendered",
                    )
                ],
                representations=[
                    dict(
                        representation_id=rid,
                        role="structured_markdown",
                        part_id="p1",
                        selected=True,
                        binary_required=False,
                        media_id=None,
                        binding_status="not_applicable",
                        preview_accepted=None,
                        suspected_reasons=[],
                        source_locator={},
                        download_tier=None,
                        source_kind=None,
                        capture_kind=None,
                        evidence={},
                        visibility="fully_rendered",
                        acquisition_status="no_binary_required",
                    )
                ],
                occurrences=occurrences,
            )
        )
    index = dict(
        schema_version=2,
        provider="plos",
        route_kind="xml",
        source_url="https://example.test/paper",
        discovery_complete=True,
        asset_profile="none",
        doi=source.doi,
        metadata=asdict(source.metadata),
        inventory_scope="paper",
        objects=objects,
        media_files=[],
    )
    request = paper_request(source, decisions, text)
    request.envelope._render_map.definitions = {
        (oid, part): {"selected"} for oid in ("t1", "t2") for part in (None, "p1")
    }
    return request, {
        "body.md": text.encode(),
        "sections.json": encoded(sections),
        "objects.json": encoded(index),
    }


def local_evidence(mid, path, payload, mime):
    return dict(
        media_id=mid,
        scope="archive",
        path=path,
        byte_count=len(payload),
        sha256=sha256(payload).hexdigest(),
        real_mime=mime,
        verification_status="verified",
    )


def material_delivery(
    root, *, operation="download", status="complete", shared=False, document_link=None
):
    """Four CSV controls or a single document response with an explicit source link."""
    source = BeautifulSoup(MATERIALS_SOURCE, "html.parser")
    registry = ObjectRegistry(
        "10.1000/plot", "plos", "https://example.test/paper", "xml", True
    )
    index = dict(
        schema_version=2,
        provider="plos",
        route_kind="xml",
        source_url="https://example.test/paper",
        discovery_complete=True,
        asset_profile="all" if operation == "download" else "none",
        doi="10.1000/plot",
        inventory_scope="supplementary",
        metadata={},
        objects=[],
        supplementary=dict(
            discovery_status=status,
            operation=operation,
            identity_verified=True,
            discovery_complete=True,
        ),
    )
    assets = []
    files = {}
    text = ""
    download = operation == "download"
    entries = (
        BeautifulSoup(document_link, "html.parser").find_all("a")
        if document_link
        else source.find_all("a", href=lambda url: url.endswith(".csv"))
    )
    if status in {"empty", "peer_review_only"}:
        entries = []
    index["supplementary"]["discovered"] = len(entries)
    for n, anchor in enumerate(entries):
        oid, rid = anchor["id"], f"material{n}"
        url = anchor["href"]
        role = "attachment" if document_link else "source_data"
        asset = dict(
            object_id=oid,
            source_order=n,
            url=url,
            heading=anchor.text,
            kind=role,
        )
        assets.append(asset)
        detail = dict(
            name=anchor.text,
            object_id=oid,
            source_order=n,
            source_url_sha256=sha256(url.encode()).hexdigest(),
            status="not_archived",
        )
        mid = None
        line = f"- [{anchor.text}](<{url}>)"
        if download:
            name = "shared" if shared else f"m{n}"
            payload = f"a,b\n1,{0 if shared else n}\n".encode()
            if document_link:
                payload = b"%PDF-1.7\n%%EOF"
                path = root / "article.pdf"
            else:
                path = root / f"{name}.csv"
            mid = "media_" + sha256(path.name.encode()).hexdigest()[:24]
            path.write_bytes(payload)
            asset["path"] = str(path)
            file = files[mid] = local_evidence(
                mid,
                path.name,
                payload,
                "application/pdf" if document_link else "text/csv",
            )
            detail.update(
                path=path.name,
                scope="archive",
                sha256=sha256(payload).hexdigest(),
                size=len(payload),
                status="verified",
            )
            registry.media_files[mid] = MediaFile(
                **{**file, "path": str(path)}, width=None, height=None
            )
            line += f" — [local](<{path.name}>)"
        line += "\n"
        occurrence = dict(
            artifact="supplementary.md",
            role="definition",
            representation_id=rid,
            **byte_range(text, line),
        )
        text += line
        rep = Representation(
            rid,
            "attachment_file",
            {"url": url},
            "verified" if download else "not_applicable",
            None,
            "available" if download else "not_requested",
            media_id=mid,
            binary_required=download,
        )
        registry.objects[oid] = PaperObject(
            oid,
            role,
            "supplementary",
            "#" + oid,
            n,
            anchor.text,
            None,
            None,
            False,
            representations=[rep],
            supplementary=dict(source_order=n),
        )
        index["objects"].append(
            dict(
                object_id=oid,
                source_anchor="#" + oid,
                source_order=n,
                region="supplementary",
                kind=role,
                label=anchor.text,
                title=None,
                caption=None,
                parent_object_id=None,
                parent_role=None,
                caption_bound=False,
                table_body_status=None,
                source_alt=None,
                export_order=None,
                formula_source=None,
                formula_local=None,
                binding_issue=None,
                origins=[],
                supplementary=detail,
                visibility="fully_rendered",
                representations=[{**asdict(rep), "visibility": "fully_rendered"}],
                occurrences=[occurrence],
            )
        )
    index["media_files"] = list(files.values())
    result = SupplementaryResult(
        assets=assets,
        operation=operation,
        discovery_status=status,
        discovery_complete=True,
        identity_verified=True,
        object_registry=registry,
    )
    envelope = FetchEnvelope(
        doi="10.1000/plot",
        source="plos_xml",
        target="supplementary",
        supplementary=result,
    )
    return DeliveryInput(envelope, RenderOptions(), operation), {
        "objects.json": encoded(index),
        "supplementary.md": text.encode(),
    }

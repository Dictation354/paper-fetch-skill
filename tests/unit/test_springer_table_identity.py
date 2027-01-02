"""F10. One viewer request can serve multiple independent table definitions."""

import json
from types import SimpleNamespace

import pytest

from paper_fetch.delivery.receipts import save_reading_artifacts
from paper_fetch.extraction.source_ledger import Resource
from paper_fetch.models.codec import envelope_from_payload
from paper_fetch.models.objects import identity, source_objects
from paper_fetch.models.schema import FetchEnvelope, RenderOptions, SupplementaryResult
from paper_fetch.providers._springer_assets import (
    download_assets_for_springer,
)
from paper_fetch.providers._springer_markdown import extract_html_payload
from paper_fetch.providers._springer_tables import (
    apply_table_responses,
    discover_table_requests,
)
from paper_fetch.providers.base import ProviderFailure
from paper_fetch.providers.springer import SpringerClient
from paper_fetch.source_snapshot import SourceInputs
from paper_fetch.targeted_assets import AssetContext
from paper_fetch.workflow.acceptance.delivery_fidelity import (
    DeliveryInput,
    check_delivery,
)
from paper_fetch.workflow.acceptance.fidelity import Checks
from tests.support.springer_table_pages import TablePageTransport

DOI = "10.1038/example"
BASE = "https://www.nature.com/articles/example"
VIEW = BASE + "/tables/2"
SOURCE = """<article><div class="c-article-body"><div class="main-content">
<section data-title="Extended data figures and tables">
<div class="c-article-supplementary__item" data-test="supp-item">
<div class="c-article-table" data-test="inline-table" id="table-2">
<figure><figcaption><b data-test="table-caption" id="Tab2">Extended Data Table 1 Observed results</b></figcaption>
<a data-test="table-link" href="/articles/example/tables/2">Full size table</a>
</figure></div></div></section></div></div></article>"""
BODY = b"""<figure><figcaption>Extended Data Table 1 Observed results</figcaption>
<table><tr><th>Value</th></tr><tr><td>12</td></tr></table></figure>"""


@pytest.mark.parametrize(
    "viewer_label",
    ["Extended Data Table. 1", "Extended Data Table 1", "Extended Data Table 10"],
)
def test_table_title_separates_only_its_own_initial_label(viewer_label):
    from paper_fetch.models.segments import segment_text

    source = SOURCE.replace("Table 1 Observed", "Table. 1 Observed")
    viewer = BODY.replace(b"Extended Data Table 1", viewer_label.encode())
    inputs = SourceInputs(primary=source.encode())
    inputs.sources.add(Resource("primary", "html", inputs.primary, BASE))
    inputs.parameters["tables"] = [
        {"url": VIEW, "status": "acquired", "name": "table-001.html"}
    ]
    soup, requests = discover_table_requests(source, BASE, "all")
    responses = {
        VIEW: ({"body": viewer, "headers": {"content-type": "text/html"}}, VIEW)
    }
    with inputs.sources.extract("springer", DOI, "direct_html") as registry:
        prepared, warnings, tables = apply_table_responses(
            SpringerClient(TablePageTransport({}), {}),
            soup,
            requests,
            responses,
            inputs=inputs,
        )
        row = extract_html_payload(source, BASE, prepared=prepared, tables=tables)
    assert not warnings
    (table,) = registry.objects.values()
    assert table.label == "Extended Data Table 1"
    assert table.title == "Observed results"
    assert row["markdown_text"].count("**Extended Data Table 1** Observed results") == 1
    if viewer_label == "Extended Data Table 10":
        (extra,) = table.rich_caption
        assert segment_text(extra) == "Extended Data Table 10 Observed results"
        assert "Extended Data Table 10 Observed results" in row["markdown_text"]
    else:
        assert not table.rich_caption


@pytest.mark.parametrize(
    "state,profile",
    [
        ("acquired", "all"),
        ("acquired", "none"),
        ("failed", "all"),
        ("not_requested", "body"),
    ],
)
def test_f10_supplementary_index_and_article_resolve_to_same_source_before_fetch(
    state, profile, tmp_path
):
    transport = TablePageTransport({})
    client = SpringerClient(transport, {})
    soup, requests = discover_table_requests(SOURCE, BASE, profile)
    [request] = requests
    assert request.requested == (profile == "all")
    [independent] = extract_html_payload(SOURCE, BASE)["extracted_assets"]
    assert independent["anchor_key"] == request.declaration["anchor_key"] == "#table-2"
    assert independent["kind"] == "table"
    assert independent["figure_page_url"] == VIEW
    assert not independent.get("url")  # The HTML entry is not a binary attachment.
    assert independent["origins"] == request.declaration["origins"]
    assert [o["role"] for o in independent["origins"]] == ["definition", "viewer_entry"]
    assert [
        o["source"]["node_path"].split("/")[-1] for o in independent["origins"]
    ] == ["div[1]", "a[1]"]
    assert all(o["region"] == "supplementary" for o in independent["origins"])
    responses = {}
    if state == "acquired":
        responses[VIEW] = (
            {"body": BODY, "headers": {"content-type": "text/html"}},
            VIEW,
        )
    elif state == "failed":
        responses[VIEW] = ProviderFailure("error", "HTTP 502")
    inputs = SourceInputs(primary=SOURCE.encode())
    inputs.sources.add(Resource("primary", "html", inputs.primary, BASE))
    if state == "acquired":
        inputs.parameters["tables"] = [
            {"url": VIEW, "status": "acquired", "name": "table-001.html"}
        ]
    with inputs.sources.extract("springer", DOI, "direct_html") as registry:
        prepared, warnings, assets = apply_table_responses(
            client, soup, requests, responses, inputs=inputs
        )
        assert (
            prepared.select_one("[data-paper-fetch-table-key]")[
                "data-paper-fetch-table-key"
            ]
            == "#table-2"
        )
        assert not prepared.select_one("[data-paper-fetch-markdown]")
        payload = extract_html_payload(SOURCE, BASE, prepared=prepared, tables=assets)
        html = payload["markdown_text"]
    [obj] = [o for o in registry.objects.values() if o.kind == "table"]
    assert len(obj.parts) == int(state == "acquired")
    assert obj.object_id == identity(DOI, "springer", "table", "#table-2")
    if state == "acquired":
        assert obj.parts[0].source.resource_id == "subresources/table-001.html"
        assert "| Value" in html and "| 12" in html
        child = inputs.sources.resources["subresources/table-001.html"]
        assert (
            child.parent.node_path == independent["origins"][1]["source"]["node_path"]
        )
        assert child.request_url == VIEW
    else:
        assert VIEW in html
    assets = payload["materials"]
    [attached] = assets
    assert attached["source_anchor"] == "#table-2"
    assert attached["object_id"] == attached["asset_id"] == obj.object_id
    if state == "acquired":
        grid = obj.representation("structured_markdown", obj.parts[0].part_id)
        assert attached["representation_id"] == grid.representation_id
        assert not payload["extracted_assets"]
    else:
        assert "representation_id" not in attached
        assert payload["extracted_assets"] == [attached]
    assert attached["viewer_status"] == state
    assert attached["anchor_key"] == independent["anchor_key"]
    assert attached["origins"] == independent["origins"]
    assert attached["reference_targets"] == ["table-2", "Tab2"]
    assert bool(warnings) == (state == "failed")
    assert bool(attached.get("no_binary_required")) == (state == "acquired")
    assert ("Table body unavailable" in html) == (state == "failed")
    context = AssetContext(DOI, "springer", BASE, assets=assets)
    envelope = SimpleNamespace(
        target="paper", supplementary=SupplementaryResult(assets=[attached])
    )
    [row] = source_objects(envelope, context)
    expected = identity(DOI, "springer", "table", "#table-2")
    assert row["object_id"] == expected
    envelope = SimpleNamespace(
        target="supplementary", supplementary=SupplementaryResult(assets=[independent])
    )
    [indexed] = source_objects(envelope, context)
    assert indexed["object_id"] == expected
    result = download_assets_for_springer(
        transport,
        article_id=DOI,
        assets=assets,
        output_dir=tmp_path,
        user_agent="test",
        asset_profile=profile,
    )
    assert not result["assets"]
    assert len(result["asset_failures"]) == int(state == "failed")
    if state == "failed":
        [failure] = result["asset_failures"]
        assert (failure["kind"], failure["anchor_key"]) == ("table", "#table-2")


@pytest.mark.parametrize("distinct_ids", [True, False])
def test_f10_same_viewer_does_not_merge_independent_source_containers(distinct_ids):
    first = SOURCE[
        SOURCE.index('<div class="c-article-table"') : SOURCE.index("</figure></div>")
        + len("</figure></div>")
    ]
    second = first.replace('id="Tab2"', 'id="Tab3"')
    if distinct_ids:
        second = second.replace('id="table-2"', 'id="table-3"')
    html = SOURCE.replace(first, first + second)
    soup, requests = discover_table_requests(html, BASE, "all")
    assert len(requests) == 2
    assert len({r.declaration["anchor_key"] for r in requests}) == 2
    assert len({r.url for r in requests}) == 1
    assets = extract_html_payload(html, BASE)["extracted_assets"]
    assert [a["anchor_key"] for a in assets] == [
        r.declaration["anchor_key"] for r in requests
    ]
    context = AssetContext(DOI, "springer", BASE, assets=assets)
    envelope = SimpleNamespace(
        target="paper", supplementary=SupplementaryResult(assets=assets)
    )
    rows = source_objects(envelope, context)
    assert len(rows) == len({r["object_id"] for r in rows}) == 2


def _check_frozen_table(result, tmp_path, *, download):
    raw = FetchEnvelope(
        doi=DOI, source="springer", target="supplementary", supplementary=result
    )
    restored = envelope_from_payload(json.loads(raw.to_json()))
    destination = tmp_path / "reading"
    frozen = Checks()
    save_reading_artifacts(
        destination, envelope=restored, output_dir=tmp_path, checks=frozen
    )
    files = {f.name: f.read_bytes() for f in destination.iterdir() if f.is_file()}
    request = DeliveryInput(restored, RenderOptions(), result.operation)

    def check():
        checks = Checks(
            positions=frozen.positions, reading_digests=frozen.reading_digests
        )
        check_delivery(
            checks,
            request=request,
            artifacts=files,
            root=tmp_path,
            destination=destination,
        )
        return checks

    assert not check().issues
    index = json.loads(files["objects.json"])
    [obj] = index["objects"]
    assert obj["object_id"] == result.assets[0]["object_id"]
    assert "body.md" not in files and not index["media_files"]
    if download:
        [part] = obj["parts"]
        assert obj["supplementary"]["status"] == "no_binary_required"
        assert "Value" in json.dumps(part["payload"])
        del part["payload"]
        files["objects.json"] = json.dumps(index).encode()
        assert check().codes("delivery")
    else:
        assert not obj["parts"]


@pytest.mark.parametrize("download", [False, True])
def test_springer_independent_table_uses_the_typed_viewer_without_requesting_body_tables(
    tmp_path, download
):
    from paper_fetch.models.segments import segment_text
    from paper_fetch.runtime import RuntimeContext
    from tests.support.verification.source_audit import audit_supplementary

    first = (
        '<div class="c-article-table" id="main-table">'
        "<figure><figcaption>Table 1. In body</figcaption>"
        '<a href="/articles/example/tables/1">Full size table</a></figure></div>'
    )
    raw = f'<meta name="citation_doi" content="{DOI}">' + SOURCE.replace(
        '<section data-title="Extended', first + '<section data-title="Extended'
    )
    table = b'<div class="c-article-table-container">' + BODY + b"</div>"
    bodies = {BASE: raw.encode()}
    if download:
        bodies[VIEW] = table
    responses = {
        url: {
            "url": url,
            "body": body,
            "status_code": 200,
            "headers": {"Content-Type": "text/html"},
        }
        for url, body in bodies.items()
    }
    client = SpringerClient(TablePageTransport(responses), {})
    with RuntimeContext(env={}, asset_profile="all" if download else "none") as context:
        result, _ = client.fetch_supplementary(
            DOI,
            {"doi": DOI, "landing_page_url": BASE},
            tmp_path if download else None,
            context=context,
        )
    [asset] = result.assets
    [obj] = list(result.object_registry.objects.values())
    assert (
        asset["object_id"]
        == obj.object_id
        == identity(DOI, "springer", "table", "#table-2")
    )
    assert not asset.get("path") and not asset.get("url")
    assert asset["source_anchor"] == "#table-2"
    if download:
        grid = obj.representation("structured_markdown", obj.parts[0].part_id)
        assert asset["representation_id"] == grid.representation_id
    else:
        assert "representation_id" not in asset
    assert not result.asset_failures
    report = audit_supplementary(result, "springer")
    assert not report["checks"]["issues"]
    _check_frozen_table(result, tmp_path, download=download)
    if download:
        [part] = obj.parts
        assert part.source.resource_id == "subresources/table-001.html"
        assert result.structured_tables() == {obj.object_id}
        assert [
            segment_text(segment)
            for group in part.groups
            for row in group.rows
            for cell in row
            for segment in cell.content
        ] == ["Value", "12"]
        obj.parts = ()
        altered = audit_supplementary(result, "springer")
        assert any(issue["gate"] == "G3" for issue in altered["checks"]["issues"])
    else:
        assert not result.structured_tables()
        assert obj.representation("viewer_entry").acquisition_status == "not_requested"


@pytest.mark.parametrize("slug, role", [("example", "formula"), ("other", "image")])
def test_table_page_formula_image_belongs_to_its_article(slug, role):
    from tests.support.verification.fidelity import Checks as IndependentChecks
    from tests.support.verification.table_fidelity import check_rendered_table

    url = f"//media.springernature.com/lw618/springer-static/image/art%3A10.1038%2F{slug}/MediaObjects/x_IEq401_HTML.gif"
    link = url.replace("/lw618/", "/original/")
    page = f'<table><tbody><tr><td colspan="2"><p><a href="{link}"><img src="{url}" alt="View full size image"></a></p></td></tr></tbody></table>'
    inputs = SourceInputs(primary=SOURCE.encode())
    inputs.sources.add(Resource("primary", "html", inputs.primary, BASE))
    inputs.parameters["tables"] = [
        {"url": VIEW, "status": "acquired", "name": "table-001.html"}
    ]
    soup, requests = discover_table_requests(SOURCE, BASE, "all")
    responses = {
        VIEW: ({"body": page.encode(), "headers": {"content-type": "text/html"}}, VIEW)
    }
    with inputs.sources.extract("springer", DOI, "direct_html") as registry:
        prepared, warnings, assets = apply_table_responses(
            SpringerClient(TablePageTransport({}), {}),
            soup,
            requests,
            responses,
            inputs=inputs,
        )
        payload = extract_html_payload(SOURCE, BASE, prepared=prepared, tables=assets)
    assert not warnings
    [table] = [obj for obj in registry.objects.values() if obj.kind == "table"]
    [part] = table.parts
    [anchor] = part.groups[0].rows[0][0].content[0].content
    [image] = anchor.children
    assert image.role == role
    assert anchor.destination == "https:" + link
    rendered = payload["markdown_text"]
    assert "https:" + url in rendered
    visible = rendered[rendered.index("<table>") : rendered.index("</table>") + 8]
    for value, valid in ((visible, True), (visible.replace("<img ", "<span "), False)):
        checks = IndependentChecks()
        check_rendered_table(checks, part, value, target="body.md", registry=registry)
        assert (not checks.issues) == valid

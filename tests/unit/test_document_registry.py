"""F09, F10 and F16. Independently supplied source definitions and codec controls."""

import json

import pytest

from paper_fetch.acquisition import AcquisitionProvenance
from paper_fetch.models.codec import article_from_payload, envelope_from_payload
from paper_fetch.models.objects import ObjectOrigin, ObjectRegistry
from paper_fetch.models.schema import ArticleModel, Metadata, RenderOptions, Section
from paper_fetch.models.segments import (
    CodeBlock,
    Link,
    ObjectEmbed,
    Paragraph,
    SourceRef,
    Styled,
    Text,
)
from paper_fetch.targeted_assets import context_from_envelope
from paper_fetch.workflow.rendering import build_fetch_envelope
from tests.support.fidelity_sources import ARTICLE_URL, SICI
from tests.support.table_evidence import simple_part

DOI = "10.1000/definitions"


def test_code_colour_positions_survive_source_and_article_roundtrip():
    from bs4 import BeautifulSoup

    from paper_fetch.extraction.rich_text import read_blocks
    from paper_fetch.models.segments import render_segment

    root = BeautifulSoup(
        '<article><pre>π = <span data-paper-fetch-path="/l[1]/s[2]" '
        'data-paper-fetch-color="#FF0000">a &lt; b</span>\n\n'
        '  <span data-paper-fetch-path="/l[3]/s[1]" '
        'data-paper-fetch-color="#FF0000">a &lt; b</span></pre>'
        '<pre language="python">  a &lt; b</pre></article>',
        "html.parser",
    )
    marked, plain = read_blocks(root.article)
    assert isinstance(marked, CodeBlock)
    assert marked.text == "π = a < b\n\n  a < b"
    assert [(c.source.node_path, c.start, c.end, c.color) for c in marked.colors] == [
        ("/l[1]/s[2]", 4, 9, "#FF0000"),
        ("/l[3]/s[1]", 13, 18, "#FF0000"),
    ]
    assert type(plain) is CodeBlock
    article = document("html")
    section = article.sections[0]
    section.segments += (marked, plain)
    payload = json.loads(article.to_json())
    assert "colors" not in payload["sections"][0]["segments"][-1]
    restored = article_from_payload(payload)
    assert restored.sections[0].segments[-2:] == (marked, plain)
    assert render_segment(marked).text == (
        '<pre><code>π = <span style="color:#FF0000">a &lt; b</span>\n\n'
        '  <span style="color:#FF0000">a &lt; b</span></code></pre>'
    )
    assert render_segment(plain).text == "```python\n  a < b\n```"
    assert article.to_ai_markdown() == restored.to_ai_markdown()
    for field, bad in [("start", 8), ("end", 19), ("color", "#FF0000;background:red")]:
        position = payload["sections"][0]["segments"][-2]["colors"][1]
        saved = position[field]
        position[field] = bad
        with pytest.raises(ValueError):
            article_from_payload(payload)
        position[field] = saved


def definition(index, image=True):
    path = f"/article[1]/body[1]/table-wrap[{index}]"
    source = SourceRef("primary", path, "definition")
    return {
        "kind": "table",
        "heading": f"Table {index}",
        "anchor_key": "#T",
        "origins": (ObjectOrigin(source, "body", "sec", "definition"),),
        "parts": (simple_part(path + "/table[1]", ["Year", "Count"], ["2020", "42"]),),
        "rich_title": (
            Text(source, "Area km"),
            Styled(source, "sup", (Text(source, "2"),)),
        ),
        "notes": (Paragraph(source, (Text(source, "Observed."),)),),
        **({"url": ARTICLE_URL + "/table.png"} if image else {}),
    }


def document(kind="xml"):
    provider, route, source = (
        ("plos", "xml", "plos_xml")
        if kind == "xml"
        else ("springer", "direct_html", "springer_html")
    )
    registry = ObjectRegistry(DOI, provider, ARTICLE_URL, kind, True)
    row = definition(1)
    registry.declare([row])
    registry.record_acquisition([row], "none")
    (obj,) = registry.objects.values()
    ref = obj.origins[0].source
    blocks = (
        Paragraph(ref, (Link(ref, "https://doi.org/" + SICI, (Text(ref, "Study"),)),)),
        ObjectEmbed(ref, obj.object_id, "table"),
        ObjectEmbed(ref, obj.object_id, "table_body", "p1"),
        ObjectEmbed(ref, obj.object_id, "note"),
        CodeBlock(ref, "# References\n  n = 42", "python"),
    )
    section = Section(
        "R2",
        2,
        "body",
        section_id="sec",
        source_selector="#T",
        segments=blocks,
        rich_heading=(Text(ref, "R"), Styled(ref, "sup", (Text(ref, "2"),))),
    )
    return ArticleModel(
        doi=DOI,
        source=source,
        metadata=Metadata(title="Test"),
        sections=[section],
        object_registry=registry,
        acquisition=AcquisitionProvenance(provider, route, kind, "http"),
    )


@pytest.mark.parametrize("kind", ["html", "xml"])
@pytest.mark.parametrize("budget", ["full_text", 64])
def test_source_model_roundtrip_and_render_obligations(kind, budget):
    article = document(kind)
    opts = RenderOptions(max_tokens=budget, asset_profile="none", include_refs="all")
    before = build_fetch_envelope(article, modes={"article", "markdown"}, render=opts)
    data = json.loads(before.to_json())
    assert "text" not in data["article"]["sections"][0]
    after = envelope_from_payload(data)
    assert article.sections == after.article.sections
    assert article.object_registry == after.article.object_registry
    assert (
        after.markdown
        == build_fetch_envelope(
            after.article, modes={"article", "markdown"}, render=opts
        ).markdown
    )
    state = context_from_envelope(after)
    assert state.route_kind == kind
    [row] = state.assets
    assert row["url"] == ARTICLE_URL + "/table.png"
    assert not row["no_binary_required"]
    table = after.article.object_registry.objects[row["object_id"]]
    assert [
        (r.role, r.part_id, r.acquisition_status, r.binary_required)
        for r in table.representations
    ] == [
        ("structured_markdown", "p1", "no_binary_required", False),
        ("image", None, "not_requested", False),
    ]
    if budget == "full_text":
        md = after.markdown
        assert "R<sup>2</sup>" in md and "Area km<sup>2</sup>" in md
        assert (
            md.index("Year")
            < md.index("42")
            < md.index("Observed.")
            < md.index("# References")
        )
        assert "078%3C0001:VOFEIT%3E2.0.CO;2" in md
    with pytest.raises(AttributeError):
        article.sections[0].text = "changed"


@pytest.mark.parametrize("image", [True, False])
def test_duplicate_anchor_and_shared_url_preserve_independent_definitions(image):
    rows = [definition(n, image) for n in [1, 2]]
    registry = ObjectRegistry(DOI, "plos", ARTICLE_URL, "xml", True)
    registry.declare(rows)
    assert len(registry.objects) == 2
    for i, obj in enumerate(registry.objects.values(), 1):
        assert obj.origins[0].source.node_path.endswith(f"table-wrap[{i}]")
        assert [x.role for x in obj.representations] == (
            ["structured_markdown", "image"] if image else ["structured_markdown"]
        )


@pytest.mark.parametrize(
    "corruption",
    [
        "route",
        "parts",
        "origin",
        "table_status",
        "representation",
        "media",
        "parent",
        "section",
        "cell",
        "object",
        "doi",
        "legacy",
    ],
)
def test_corrupt_document_is_not_a_current_model(corruption):
    data = json.loads(document().to_json())
    [obj] = data["object_registry"]["objects"].values()
    section = data["sections"][0]
    if corruption == "route":
        data["route_kind"] = "html"
    if corruption == "parts":
        obj["parts"] = []
    if corruption == "table_status":
        del obj["table_body_status"]
    if corruption == "origin":
        obj["origins"] = []
    if corruption == "representation":
        obj["representations"][0]["part_id"] = "another"
    if corruption == "media":
        obj["representations"][1]["media_id"] = "absent"
    if corruption == "parent":
        section["parent_id"] = "sec"
    if corruption == "section":
        data["sections"].append(section)
    if corruption == "cell":
        obj["parts"][0]["grid"][0][0]["cell_id"] = "missing"
    if corruption == "object":
        section["segments"][2]["object_id"] = "absent"
    if corruption == "doi":
        data["doi"] = "10.1000/other"
    if corruption == "legacy":
        del data["source_evidence"]
    with pytest.raises(ValueError):
        article_from_payload(data)


def test_video_placeholder_keeps_its_origin_without_inventing_an_image():
    article = document("html")
    registry = article.object_registry
    source = SourceRef("primary", "/article[1]/div[1]", "video_placeholder")
    player = {
        "kind": "video",
        "anchor_key": "#v1",
        "reference_targets": ["v1"],
        "origins": (ObjectOrigin(source, "body", None, "definition"),),
    }
    registry.declare([player])
    oid = player["object_id"]
    assert not registry.objects[oid].representations
    for profile in ("none", "body", "all"):
        registry.record_acquisition([player], profile)
        payload = json.loads(article.to_json())
        restored = article_from_payload(payload).object_registry.objects[oid]
        assert restored.origins[0].source == source
        assert restored.reference_targets == ("v1",)
        assert not restored.representations
        (transfer,) = [r for r in registry.transfer_rows() if r["object_id"] == oid]
        assert transfer["no_binary_required"] and "representation_id" not in transfer
        row = payload["object_registry"]["objects"][oid]
        row["origins"][0]["source"]["role"] = "image"
        with pytest.raises(ValueError, match="Missing object source or representation"):
            article_from_payload(payload)


def test_refresh_does_not_reuse_previously_available_media():
    registry = document().object_registry
    [row] = registry.asset_rows()
    [obj] = registry.objects.values()
    image = obj.representation("image")
    registry.record_acquisition([{**row, "path": "asset.png"}], "body")
    assert image.acquisition_status == "available"
    assert registry.image_url(obj) == "asset.png"
    registry.record_acquisition([{**row, "failures": [{"status": 502}]}], "body")
    assert image.acquisition_status == "failed"
    assert registry.image_url(obj) == row["url"]
    assert not image.media_id and not registry.media_files
    registry.record_acquisition([row], "none")
    assert image.acquisition_status == "not_requested" and not image.binary_required


@pytest.mark.parametrize("fault", ["role", "order", "id", "selected", "acquisition"])
def test_representation_contract_cannot_be_changed_by_decoding(fault):
    value = json.loads(document().to_json())
    [record] = value["object_registry"]["objects"].values()
    part, image = record["representations"]
    if fault == "role":
        part["binary_required"] = True
    if fault == "order":
        record["source_order"] = "two"
    if fault == "id":
        image["representation_id"] = "other_object"
    if fault == "selected":
        del image["selected"]
    if fault == "acquisition":
        image["acquisition_status"] = "available"
    with pytest.raises(ValueError):
        article_from_payload(value)


@pytest.mark.parametrize(
    ("page", "owners", "bound"),
    [
        (ARTICLE_URL, 1, True),
        (ARTICLE_URL + "-other", 1, False),
        (ARTICLE_URL, 2, False),
    ],
)
def test_table_note_binds_an_absolute_link_only_to_a_unique_article_fragment(
    page, owners, bound
):
    registry = ObjectRegistry(DOI, "springer", ARTICLE_URL, "html", True)
    source = SourceRef("subresources/table-001.html", "/p[1]/a[1]", "link")
    note = Paragraph(source, (Link(source, page + "#Fig%33", (Text(source, "3"),)),))
    table = definition(1)
    table["notes"] = (note,)
    registry.declare(
        [
            table,
            *[
                {
                    "kind": "figure",
                    "anchor_key": f"#panel-{i}",
                    "reference_targets": ["Fig3"],
                    "url": ARTICLE_URL + f"/figure-{i}.png",
                }
                for i in range(owners)
            ],
        ]
    )
    result = registry.for_article([], [], [], "none")
    first, fig, *_ = result.objects.values()
    link = first.notes[0].content[0]
    assert link.destination == page + "#Fig%33"
    assert link.target_object_id == (fig.object_id if bound else None)


def test_only_generated_links_depend_on_an_anchor_in_the_current_reading():
    from bs4 import BeautifulSoup

    from paper_fetch.extraction.html.object_links import prepare_retained_object_links
    from paper_fetch.extraction.rich_text import read_inline
    from paper_fetch.models.render_map import RenderMap
    from paper_fetch.models.segments import render_inline

    page = ARTICLE_URL + "/tables/1"
    soup = BeautifulSoup(
        '<i id="note">A</i><p><a href="#note">Source</a> and '
        '<a href="#generated" data-paper-fetch-target-id="note">Local</a></p>',
        "lxml",
    )
    prepare_retained_object_links(soup, page)
    native, space, local = read_inline(soup.p, source_url=page)
    assert native.destination == page + "#note"
    assert local.destination == "#generated"
    assert native.target_ids == local.target_ids == ("note",)
    fragment = render_inline((native, space, local))
    assert [item.key for item in fragment.navigation] == ["#generated"]
    assert (
        RenderMap().keep_local_targets(fragment) == f"[Source]({page}#note) and Local"
    )


@pytest.mark.parametrize("reason", ["selected", "omitted_by_budget"])
def test_table_viewer_and_bitmap_visibility_do_not_follow_the_caption(reason):
    from paper_fetch.models.render_map import RenderMap
    from paper_fetch.models.segments import render_inline

    source = definition(1)
    viewer = ARTICLE_URL + "/tables/1"
    source.update(figure_page_url=viewer, reference_targets=["T"])
    inventory = ObjectRegistry(DOI, "springer", ARTICLE_URL, "html", True)
    inventory.declare([source])
    ref = SourceRef("primary", "/article[1]/p[1]/a[1]", "link")
    links = (
        Link(ref, ARTICLE_URL + "#T", (Text(ref, "Table"),)),
        Link(ref, viewer, (Text(ref, "Open"),)),
    )
    section = Section("Results", 2, "body", segments=(Paragraph(ref, links),))
    registry = inventory.for_article([section], [], [], "none")
    (obj,) = registry.objects.values()
    oid = obj.object_id
    image = obj.representation("image").representation_id
    page = obj.representation("viewer_entry").representation_id
    fragment, direct = section.segments[0].content
    in_text = render_inline((fragment,), registry.render)
    visit = render_inline((direct,), registry.render)
    assert in_text.components[0].object_id == visit.components[0].object_id == oid
    assert in_text.components[0].representation_id is None
    assert visit.components[0].representation_id == page
    assert visit.components[0].role == "cross_reference"
    assert visit.text == f"[Open]({viewer})"
    cursors = RenderMap()
    cursors.record_definition(in_text, "selected")
    cursors.record_definition(visit, reason)
    assert (oid, None) not in cursors.definitions
    cursors.record_definition(
        registry.render(ObjectEmbed(ref, oid, "table")), "selected"
    )
    cursors.record_definition(registry.render(ObjectEmbed(ref, oid, "image")), reason)
    assert cursors.visibility(oid) == (
        "fully_rendered" if reason == "selected" else "partially_rendered"
    )
    assert (
        cursors.visibility(oid, image)
        == cursors.visibility(oid, page)
        == ("fully_rendered" if reason == "selected" else reason)
    )


@pytest.mark.parametrize(
    "fault", ["valid", "object", "anchor", "representation", "kind", "unbound"]
)
@pytest.mark.parametrize("failure", [False, True])
def test_media_evidence_cannot_change_an_objects_registered_identity(fault, failure):
    registry = ObjectRegistry(DOI, "plos", ARTICLE_URL, "xml", True)
    rows = [definition(i) for i in (1, 2)]
    registry.declare(rows)
    a, b = registry.asset_rows()
    assert a["url"] == b["url"]
    record = {
        k: a[k]
        for k in ("kind", "source_anchor", "object_id", "representation_id", "url")
    }
    if failure:
        record.update(reason="not_found")
    else:
        record.update(path="result.png", downloaded_bytes=23)
    if fault == "object":
        record["object_id"] = "obj_different"
    if fault == "anchor":
        record["source_anchor"] = "#wrong"
    if fault == "representation":
        record["representation_id"] = b["representation_id"]
    if fault == "kind":
        record["kind"] = "figure"
    if fault == "unbound":
        record = {
            "kind": "table",
            "url": a["url"],
            **({"reason": "not_found"} if failure else {"path": "result.png"}),
        }
    result = registry.for_article(
        [], [] if failure else [record], [record] if failure else [], "body"
    )
    one, two = result.objects.values()
    original = one.representation("image")
    assert (
        original.source_locator
        == registry.objects[one.object_id].representation("image").source_locator
    )
    assert two.representation("image").acquisition_status == "not_archived"
    if fault == "valid":
        assert original.acquisition_status == ("failed" if failure else "available")
        assert not one.binding_issue
    else:
        assert original.acquisition_status == "not_archived" and not result.media_files
        if fault != "unbound":
            assert one.binding_issue == "object_binding_unresolved"


def test_recording_a_download_cannot_replace_the_source_target():
    registry = ObjectRegistry(DOI, "plos", ARTICLE_URL, "xml", True)
    registry.declare([definition(1)])
    (row,) = registry.asset_rows()
    original = ARTICLE_URL + "/table.png"
    assert row["url"] == original
    redirected = "https://cdn.example.net/display"
    record = dict(
        row, link=redirected, url=redirected, download_url=redirected, path="a.png"
    )
    result = registry.for_article([], [record], [], "body")
    image = result.objects[row["object_id"]].representation("image")
    assert image.source_locator["url"] == original
    assert image.evidence["download_url"] == redirected
    assert image.media_id and result.media_files[image.media_id].path == "a.png"

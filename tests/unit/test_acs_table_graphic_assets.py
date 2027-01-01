"""ACS table graphic discovery preserves publisher URLs and scope."""

from paper_fetch.providers.acs import AcsClient
from tests.support.silverchair import html_inventory


def test_table_graphic_is_discovered_without_inventing_original_or_signature():
    url = "https://acs.silverchair-cdn.com/article/m_chemical.png?Expires=1&Signature=old&Key-Pair-Id=key"
    markup = f'''<div class="table-wrap"><div class="fig-graphic" id="gr8">
    <img src="{url}" path-from-xml="chemical.tif" alt="Graphic" />
    </div><div class="table-modal"><img src="{url}" /></div></div>'''
    assets = html_inventory(
        AcsClient(None, {}),
        f'<div class="article-body">{markup}</div>',
        "https://pubs.acs.org/article",
        asset_profile="body",
    )
    assert len(assets) == 1
    assert assets[0]["dom_id"] == "gr8"
    assert assets[0]["preview_url"] == url
    assert not assets[0].get("full_size_url")
    assert assets[0]["section"] == "body"


def test_navigation_graphic_is_not_promoted_to_a_body_asset():
    markup = '<div class="fig-graphic" id="logo"><img src="/logo.png" /></div><div class="article-body"><p>Body</p></div>'
    assert (
        html_inventory(
            AcsClient(None, {}),
            markup,
            "https://pubs.acs.org/article",
            asset_profile="body",
        )
        == []
    )


def test_old_table_graphic_markdown_binds_to_captured_current_rendition(tmp_path):
    from paper_fetch.providers.acs import AcsClient
    from paper_fetch.providers.base import ProviderContent, RawFulltextPayload
    from tests.support._paper_fetch_support import FixtureHtmlTransport

    old_url = (
        "https://acs.silverchair-cdn.com/article/m_chemical.png?Expires=1&Signature=old"
    )
    new_url = (
        "https://acs.silverchair-cdn.com/article/m_chemical.png?Expires=2&Signature=new"
    )
    markup = f'<div class="table-wrap"><div class="fig-graphic" id="gr8"><img src="{new_url}" alt="Graphic" /></div></div>'
    from tests.support.silverchair import build_html_payload

    metadata = {"doi": "10.1021/example", "title": "Chemical study"}
    body = f'<div class="article-body"><h2>Results</h2><p>{"Measured result. " * 100}</p>{markup}</div>'
    client = AcsClient(FixtureHtmlTransport({}), {})
    current = build_html_payload(client, body, "https://pubs.acs.org/article", metadata)
    (asset,) = client.inventory_for_profile(current.content, "body")
    assert asset["url"] == new_url
    asset["path"] = str(tmp_path / "chemical.png")
    payload = RawFulltextPayload(
        provider="acs",
        content=ProviderContent(
            route_kind="html",
            source_url="https://pubs.acs.org/article",
            content_type="text/html",
            body=body.encode(),
            markdown_text=f"# Chemical study\n\n## Results\n\n{'Measured result. ' * 100}\n\n![Graphic]({old_url})",
            merged_metadata=metadata,
        ),
    )
    article = client.to_article_model(metadata, payload, downloaded_assets=[asset])
    assert article.assets[0].object_id == asset["object_id"]
    rendered = article.to_ai_markdown(asset_profile="body", max_tokens="full_text")
    assert asset["path"] in rendered
    assert old_url not in rendered


def test_acs_table_reaction_diagram_and_grid_share_a_table_in_source_order(tmp_path):
    """Constructed ACS table with a diagram, a grid and two viewer copies."""
    import json

    from paper_fetch.models.codec import article_from_payload
    from paper_fetch.models.segments import ObjectEmbed, walk_content
    from tests.support.replay import freeze_reading_artifacts
    from tests.support.silverchair import build_html_payload
    from tests.support.verification.source_audit import audit_source

    url = "https://pubs.acs.org/article"
    image = '<img src="/reaction.png" path-from-xml="reaction.tif" alt="Reaction" />'
    grid = "<table><thead><tr><th>Yield</th></tr></thead><tbody><tr><td>81%</td></tr></tbody></table>"
    html = f"""<div class="article-body"><h2>Results</h2>
    <p>{"The products were isolated and weighed. " * 30}
    <a data-open="tbl1" reveal-id="tbl1">Table 1</a></p>
    <div class="table-wrap">
      <div class="table-wrap-title" id="tbl1"><span class="label">Table 1.</span>
      <div class="caption">Product yields</div></div>
      <div class="fig-graphic" id="fx1"><a class="jumplink-placeholder">{image}</a></div>
      <div class="table-modal">{image}</div>
      <div class="table-overflow">{grid}</div>
      <div class="table-modal">{grid}</div>
      <div class="table-wrap-foot"><p>Reported as isolated yield.</p></div>
    </div></div>"""
    metadata = {"doi": "10.1021/example", "title": "Product distribution"}
    client = AcsClient(None, {})
    payload = build_html_payload(client, html, url, metadata)
    (asset,) = client.inventory_for_profile(payload.content, "body")
    assert asset["kind"] == "table" and asset["dom_id"] == "fx1"
    assert asset["url"] == "https://pubs.acs.org/reaction.png" and not asset.get(
        "no_binary_required"
    )
    article = article_from_payload(client.to_article_model(metadata, payload).to_dict())
    (table,) = article.object_registry.objects.values()
    assert table.reference_targets == ("tbl1",) and table.source_anchor != "#fx1"
    assert table.kind == "table" and table.label == "Table 1." and len(table.parts) == 1
    assert [r.role for r in table.representations] == ["structured_markdown", "image"]
    assert asset["representation_id"] == table.representations[1].representation_id
    components = [
        (embed.role, embed.object_id)
        for section in article.sections
        for embed in walk_content(section.segments)
        if isinstance(embed, ObjectEmbed)
    ]
    assert components == [
        (kind, table.object_id)
        for kind in ("table", "caption", "image", "table_body", "note")
    ]
    files, checks = freeze_reading_artifacts(
        article, tmp_path / "reading", "all", root=tmp_path, operation="index"
    )
    assert not checks.publication.issues and not checks.issues
    (entry,) = json.loads(files["objects.json"])["objects"]
    assert entry["object_id"] == table.object_id
    body = files["body.md"]
    spans = entry["occurrences"]
    assert [item["role"] for item in spans] == [
        "cross_reference",
        "caption",
        "description",
        "inline_media",
        "table_body",
        "note",
    ]
    for span, expected in zip(
        spans,
        (
            "#tbl1",
            "Table 1.",
            "Product yields",
            "/reaction.png",
            "81%",
            "Reported as isolated yield.",
        ),
        strict=True,
    ):
        assert expected.encode() in body[span["start_byte"] : span["end_byte"]]
        assert body.count(expected.encode()) == 1
    assert not audit_source(payload.content, article)["checks"]["issues"]
    table.representations.pop()
    assert any(
        issue["code"] == "representation_missing" and issue["target"] == table.object_id
        for issue in audit_source(payload.content, article)["checks"]["issues"]
    )

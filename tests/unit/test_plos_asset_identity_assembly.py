"""Minimal PLOS query-identity, partial download and binary denominator contract."""

from pathlib import Path

import pytest

from paper_fetch.models.markdown import iter_markdown_images
from paper_fetch.models.schema import FetchEnvelope, Quality, RenderOptions
from paper_fetch.providers.plos import PlosClient
from paper_fetch.quality.assets import build_asset_quality_summary
from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance
from paper_fetch.workflow.rendering import (
    build_fetch_envelope,
    rewrite_markdown_asset_links,
)
from tests.support._paper_fetch_support import FixtureHtmlTransport

DOI = "10.1371/journal.pcbi.1234567"


@pytest.mark.parametrize("downloaded_count", [0, 1, 2])
def test_plos_same_endpoint_formulas_keep_exact_identity_with_partial_download(
    downloaded_count,
    tmp_path,
):
    urls = [
        f"https://journals.plos.org/ploscompbiol/article/file?id={DOI}.e00{i}&type=thumbnail"
        for i in (1, 2)
    ]
    xml = f"""<article xmlns:xlink="http://www.w3.org/1999/xlink">
    <front><article-meta><article-id pub-id-type="doi">{DOI}</article-id>
    <title-group><article-title>Identity example</article-title></title-group></article-meta></front>
    <body><sec><title>Results</title>
    <p>Before <inline-formula><inline-graphic xlink:href="info:doi/{DOI}.e001"/></inline-formula>
    middle <inline-formula><inline-graphic xlink:href="info:doi/{DOI}.e002"/></inline-formula> after.</p>
    <p>{"More results were reported for both groups. " * 25}</p>
    </sec></body></article>""".encode()
    client = PlosClient(FixtureHtmlTransport({}), {})
    payload = client._extract_xml_payload(
        DOI,
        {"doi": DOI},
        xml,
        "https://journals.plos.org/ploscompbiol/article?id=" + DOI,
        "text/xml",
        "ploscompbiol",
        "versioned_mapping",
    )
    assets = payload.content.extracted_assets
    assert [a["url"] for a in assets] == urls
    downloaded = [
        {**asset, "path": str(tmp_path / f"e00{i}.png"), "download_url": asset["url"]}
        for i, asset in enumerate(assets[:downloaded_count], 1)
    ]
    for asset in downloaded:
        Path(asset["path"]).write_bytes(b"local asset boundary")
    article = PlosClient(FixtureHtmlTransport({}), {}).to_article_model(
        {}, payload, downloaded_assets=downloaded
    )
    expected = [
        str(tmp_path / f"e00{i}.png") if i <= downloaded_count else url
        for i, url in enumerate(urls, 1)
    ]
    for profile in ("body", "all"):
        markdown = article.to_ai_markdown(asset_profile=profile, max_tokens="full_text")
        assert [i.url for i in iter_markdown_images(markdown)] == expected
        assert (
            article.to_ai_markdown(asset_profile=profile, max_tokens="full_text")
            == markdown
        )
        assert "info:doi/" not in markdown
        envelope = build_fetch_envelope(
            article,
            modes={"article", "markdown"},
            render=RenderOptions(asset_profile=profile, max_tokens="full_text"),
        )
        assert envelope.markdown == markdown
        saved = rewrite_markdown_asset_links(
            envelope.markdown,
            envelope,
            target_path=tmp_path / "article.md",
        )
        assert [i.url for i in iter_markdown_images(saved)] == [
            f"e00{i}.png" if i <= downloaded_count else url
            for i, url in enumerate(urls, 1)
        ]
    # Profile none preserves formula fallbacks already present in body text.
    assert [
        i.url
        for i in iter_markdown_images(article.to_ai_markdown(asset_profile="none"))
    ] == expected
    assert all("info:doi/" not in section.text for section in article.sections)
    assert [asset.source_url for asset in article.assets] == urls
    assert [asset.original_url for asset in article.assets] == [
        f"info:doi/{DOI}.e001",
        f"info:doi/{DOI}.e002",
    ]
    if downloaded_count == 0:
        article.quality.asset_summary = build_asset_quality_summary(
            article.assets, asset_profile="body", archive_enabled=True
        )
        acceptance = evaluate_fetch_acceptance(
            FetchEnvelope(
                doi=DOI,
                source=article.source,
                article=article,
                quality=Quality(has_fulltext=False),
            ),
            asset_profile="body",
            require_local_body_assets=True,
        )
        assert acceptance.asset.discovered == 2
        assert acceptance.asset.local == 0
        assert not acceptance.asset.local_body_assets_satisfied


def test_download_updates_the_matching_source_attachment_when_urls_are_shared():
    from paper_fetch.models.objects import ObjectRegistry

    url = "https://journals.plos.org/article/files"
    source = [
        {
            "kind": "supplementary",
            "anchor_key": key,
            "url": url,
            "heading": key,
        }
        for key in ("s1", "s2")
    ]
    registry = ObjectRegistry(DOI, "plos", url, "xml", True)
    registry.declare(source)
    first, second = registry.asset_rows()
    assert first["object_id"] != second["object_id"]
    merged = registry.for_article(
        [], [dict(first, path="assets/first.tif")], [], "all"
    ).asset_rows()
    assert [item["anchor_key"] for item in merged] == ["s1", "s2"]
    assert [item.get("path") for item in merged] == ["assets/first.tif", None]


def test_plos_xml_sections_bind_only_downloaded_formula(tmp_path):
    from tests.support._paper_fetch_support import http_response

    endpoint = "https://journals.plos.org/ploscompbiol/article/file"
    source = f"{endpoint}?id={DOI}&type=manuscript"
    xml = f"""<article xmlns:xlink="http://www.w3.org/1999/xlink"><front><article-meta>
    <article-id pub-id-type="doi">{DOI}</article-id></article-meta></front>
    <body><sec><title>Results</title><p>{"An observed equilibrium. " * 32}
    Before <inline-formula><inline-graphic xlink:href="info:doi/{DOI}.e001"/></inline-formula>
    middle <inline-formula><inline-graphic xlink:href="info:doi/{DOI}.e002"/></inline-formula> after.</p></sec>
    </body></article>""".encode()
    client = PlosClient(
        FixtureHtmlTransport({source: http_response(source, xml, "application/xml")}),
        {},
    )
    payload = client.fetch_raw_fulltext(DOI, {"doi": DOI})
    assert payload.content.body_sections
    first, second = payload.content.extracted_assets
    local = tmp_path / "second.png"
    local.write_bytes(b"local asset boundary")
    article = client.to_article_model(
        {"doi": DOI},
        payload,
        downloaded_assets=[
            {**second, "path": str(local), "download_url": second["link"]}
        ],
    )
    remote = f"{endpoint}?id={DOI}.e001&type=thumbnail"
    assert first["link"] == remote
    section = next(s for s in article.sections if s.heading == "Results")
    markdown = article.to_ai_markdown(asset_profile="body")
    for text in (section.text, markdown):
        assert [i.url for i in iter_markdown_images(text)] == [remote, str(local)]
    envelope = build_fetch_envelope(
        article,
        modes={"article", "markdown"},
        render=RenderOptions(asset_profile="body"),
    )
    assert envelope.markdown == markdown
    saved = rewrite_markdown_asset_links(
        envelope.markdown,
        envelope,
        target_path=tmp_path / "article.md",
    )
    assert [i.url for i in iter_markdown_images(saved)] == [remote, "second.png"]

    # Both images share the endpoint. A lost projection cannot be repaired
    # by guessing an identity from that URL or a filename.
    del envelope._render_map
    with pytest.raises(ValueError, match="structured document"):
        rewrite_markdown_asset_links(
            markdown, envelope, target_path=tmp_path / "article.md"
        )

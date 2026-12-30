"""Only selected, safe source evidence crosses the offline replay boundary."""

import json

from paper_fetch.cli.reextract import offline_context
from paper_fetch.delivery.contracts import FetchExecutionOptions
from paper_fetch.providers import _ieee_metadata, _pdf_common
from paper_fetch.providers._replay import extract_source_payload
from paper_fetch.providers.base import ProviderContent
from paper_fetch.providers.ieee import IeeeClient
from paper_fetch.runtime import RuntimeContext
from paper_fetch.source_snapshot import SourceInputs, SourceSnapshotBundle
from tests.support._ieee_provider_support import _dynamic_html, _landing_html
from tests.support._paper_fetch_support import RecordingTransport


def test_snapshot_projects_public_metadata_and_prepared_source():
    url = "https://login:PRIVATE@example.org/article?x=1&X-Amz-Signature=PRIVATE"
    page = b"""<article data-account="PRIVATE" data-state='{"session":"PRIVATE"}'>
        <meta name="csrf-token" content="PRIVATE">
        <input type="hidden" value="PRIVATE"><input type="password" value="PRIVATE">
        <script nonce="PRIVATE">window.currentUser = {"email": "PRIVATE"}</script>
        <script type="application/ld+json">{"account":{"id":"PRIVATE"},"headline":"Research"}</script>
        <script type="math/tex">a + b</script>
        <p>Tokens in a sentence.</p>
        <img src="https://example.org/a.png?f=5&amp;X-Amz-Signature=PRIVATE">
        <a href="page?id=3&#38;AWSAccessKeyId=PRIVATE">Temporary link</a>
        <a href="page?access_key=PRIVATE" data-api-key="PRIVATE">Session</a>
        <a href="page?id=41">Reference</a></article>"""
    metadata = {
        "doi": "10.1000/example",
        "title": "Research",
        "landing_page_url": url,
        "fulltext_links": [{"url": url, "redacted": "PRIVATE"}],
        "raw_meta": {"x": "PRIVATE"},
        "storage_state": {"cookies": ["PRIVATE"]},
        "headers": {"unrecognized": "PRIVATE"},
    }
    content = ProviderContent(
        route_kind="html",
        route_name="browser_html",
        source_url=url,
        content_type="text/html; charset=utf-8",
        body=b"PRIVATE",
        source_inputs=SourceInputs(
            primary=page,
            parameters={"landing_url": url, "headers": {"unrecognized": "PRIVATE"}},
            resources={"main-document.html": page},
        ),
        browser_context_seed={"browser_cookies": ["PRIVATE"]},
        merged_metadata={"title": "PRIVATE"},
        markdown_text="PRIVATE",
        diagnostics={"extraction": {"text": "PRIVATE"}, "other": "PRIVATE"},
    )
    snapshot = SourceSnapshotBundle.capture("wiley", metadata["doi"], metadata, content)
    assert snapshot.info["replay_capabilities"] == {"body": True, "level": 2}
    assert "PRIVATE" not in repr(snapshot)
    assert (
        snapshot.info["source_url"]
        == snapshot.metadata["landing_page_url"]
        == "https://example.org/article"
    )
    assert snapshot.primary == snapshot.resources["main-document.html"]
    assert b'<script type="math/tex">a + b</script>' in snapshot.primary
    assert b"Tokens in a sentence." in snapshot.primary
    assert b'<img src="https://example.org/a.png">' in snapshot.primary
    assert b'<a href="page?id=41">Reference</a>' in snapshot.primary
    assert b"Research" in snapshot.primary


def test_unsafe_dom_cannot_be_replayed():
    content = ProviderContent(
        route_kind="html",
        source_url="https://example.org",
        content_type="text/html",
        body=b"<article>Authorization: Bearer PRIVATE</article>",
    )
    snapshot = SourceSnapshotBundle.capture("science", "10.1000/example", {}, content)
    assert not snapshot.info["replay_capabilities"]["body"]
    assert snapshot.primary is None and not snapshot.resources
    assert "PRIVATE" not in repr(snapshot)


def test_pdf_replay_uses_only_selected_bytes_and_converter_result(
    tmp_path, monkeypatch
):
    raw = b"%PDF-original"
    markdown = "  # Title\n\nHeader\n1\n\n[a] text-\ncontinued\n"

    def convert(path, **kwargs):
        assert path.read_bytes() == raw
        return _pdf_common.PdfMarkdownRenderResult(markdown)

    monkeypatch.setattr(_pdf_common, "render_pdf_markdown_result", convert)
    content = ProviderContent(
        route_kind="pdf_fallback",
        source_url="https://example.org/paper.pdf",
        content_type="application/pdf",
        body=raw,
        markdown_text="Old result",
        diagnostics={"html_failure": {"reason": "abstract_only", "cookies": "PRIVATE"}},
    )
    snapshot = SourceSnapshotBundle.capture("aip", "10.1063/1.39658", {}, content)
    assert "PRIVATE" not in repr(snapshot)
    with offline_context(tmp_path, FetchExecutionOptions()) as context:
        result = extract_source_payload(context.get_clients()["aip"], snapshot, context)
    assert result.content.markdown_text == markdown
    assert result.content.body == raw
    assert result.content.diagnostics["html_failure"] == {"reason": "abstract_only"}


def test_ieee_replay_uses_rest_and_separate_reference_and_multimedia_evidence(tmp_path):
    doi = "10.1109/ACCESS.2024.3352924"
    number = "10388355"
    client = IeeeClient(None, {})
    landing = client._document_url(number)
    metadata = {"doi": doi, "landing_page_url": landing}
    routes = {
        landing: _landing_html().replace(
            b'"isDynamicHtml": true',
            b'"isDynamicHtml":true,"referenceCount":1,"hasMultimedia":true,"user":{"email":"PRIVATE"}',
        ),
        client._rest_url(number): _dynamic_html(),
        _ieee_metadata._references_url(number): json.dumps(
            {
                "references": [
                    {"text": "An article citation", "order": "1", "cookie": "PRIVATE"}
                ]
            }
        ).encode(),
        client._multimedia_url(number): json.dumps(
            {
                "multimedia": [
                    {
                        "filePath": "/media/file.zip?token=PRIVATE",
                        "fileName": "file.zip",
                        "account": "PRIVATE",
                    }
                ]
            }
        ).encode(),
    }
    transport = RecordingTransport(
        {
            ("GET", url): {
                "url": url,
                "status_code": 200,
                "headers": {
                    "content-type": "application/json"
                    if body.startswith(b"{")
                    else "text/html",
                    "set-cookie": "PRIVATE",
                },
                "body": body,
            }
            for url, body in routes.items()
        }
    )
    client = IeeeClient(transport, {})
    with RuntimeContext(
        env={}, transport=transport, save_source_snapshot=True
    ) as runtime:
        payload = client.fetch_raw_fulltext(doi, metadata, context=runtime)
    snapshot = SourceSnapshotBundle.capture("ieee", doi, metadata, payload.content)
    assert {call["url"] for call in transport.calls} == set(routes)
    assert b"<response><accessType>Open Access</accessType>" in snapshot.primary
    assert set(snapshot.resources) == {
        "landing.json",
        "references.json",
        "multimedia.json",
    }
    assert "PRIVATE" not in repr(snapshot)
    with offline_context(tmp_path, FetchExecutionOptions()) as context:
        client = context.get_clients()["ieee"]
        current = extract_source_payload(client, snapshot, context)
        article = client.to_article_model(metadata, current, context=context)
    assert (
        article.quality.has_fulltext
        and article.metadata.title == "IEEE Dynamic Article"
    )
    assert [ref.raw for ref in article.references] == ["1. An article citation"]
    assert any(
        item["url"].endswith("/media/file.zip")
        for item in current.content.extracted_assets
    )


def test_only_explicit_snapshot_policies_retain_sources(tmp_path):
    from paper_fetch.cli.parser import parse_cli_command

    def options(*flags):
        return parse_cli_command(
            ["fetch", "10.1000/example", "--output-dir", str(tmp_path), *flags]
        ).options

    for flags in (
        (),
        ("--preset", "archive"),
        ("--asset-profile", "body"),
        ("--asset-profile", "all"),
    ):
        assert not options(*flags).save_source_snapshot
    assert options("--artifact-mode", "all").save_source_snapshot
    source_only = options("--save-source-snapshot")
    assert source_only.save_source_snapshot
    assert source_only.asset_profile == options().asset_profile == "none"
    assert source_only.artifact_mode == options().artifact_mode


def test_viewer_members_have_no_reusable_signatures_or_session_state():
    content = ProviderContent(
        route_kind="html",
        source_url="https://example.org/paper",
        content_type="text/html",
        body=b"<article>Body</article>",
    )
    url = "https://example.org/figures/3?X-Amz-Signature=PRIVATE"
    html = '<script>const secret="PRIVATE"</script><figure><img src="/F3.png?X-Amz-Signature=PRIVATE"></figure>'
    bundle = SourceSnapshotBundle.capture(
        "springer", "10.1000/example", {}, content, viewer_pages={url: (url, html)}
    )
    [viewer] = bundle.info["parameters"]["viewer_pages"]
    assert (
        viewer["requested_url"]
        == viewer["final_url"]
        == "https://example.org/figures/3"
    )
    assert b"/F3.png" in bundle.resources[viewer["name"]]
    assert "PRIVATE" not in repr(bundle)


def test_signed_pnas_player_paths_are_redacted_without_removing_captions():
    from paper_fetch.source_snapshot import sanitized_source

    page = b"""<figure><div data-video-src="https://videodelivery.net/eyJabc.PRIVATE.xyz/manifest/video.m3u8">
    <img src="https://videodelivery.net/eyJabc.PRIVATE.xyz/thumbnails/thumbnail.jpg"></div>
    <figcaption>Observations. <a href="https://videodelivery.net/public/watch">Movie</a></figcaption></figure>"""
    saved = sanitized_source(page, "html")
    assert b"PRIVATE" not in saved
    assert saved.count(b"videodelivery.net/[redacted]/") == 2
    assert b'Observations. <a href="https://videodelivery.net/public/watch">' in saved

"""Only selected, safe source evidence crosses the offline replay boundary."""

import json

import pytest

from paper_fetch.cli.reextract import offline_context
from paper_fetch.delivery.contracts import FetchExecutionOptions
from paper_fetch.extraction.source_ledger import Resource
from paper_fetch.providers import _ieee_metadata, _pdf_common
from paper_fetch.providers._replay import extract_source_payload
from paper_fetch.providers.base import ProviderContent
from paper_fetch.providers.ieee import IeeeClient
from paper_fetch.runtime import RuntimeContext
from paper_fetch.source_snapshot import (
    SourceInputs,
    SourceSnapshotBundle,
    snapshot_status,
)
from paper_fetch.workflow.acceptance.source_coverage import audit_snapshot
from tests.support._ieee_provider_support import _dynamic_html, _landing_html
from tests.support._paper_fetch_support import RecordingTransport


def test_public_article_fields_must_survive_until_snapshot_binding():
    from dataclasses import replace

    inputs = SourceInputs()
    url = "https://www.tandfonline.com/doi/full/10.1080/example"
    inputs.record_html(
        """<article><button data-popup-event-type="table" data-id="t1">Table</button>
        <script>tandf.tfviewerdata={"account":"PRIVATE","tables":[{"id":"t1",
        "content":"<table><tr><td>3</td></tr></table>"}]};</script></article>""",
        url,
    )
    content = ProviderContent(
        route_kind="html",
        route_name="browser_html",
        source_url=url,
        content_type="text/html",
        body=inputs.primary,
        source_inputs=inputs,
    )
    saved = SourceSnapshotBundle.capture("tandf", "10.1080/example", {}, content)
    raw = saved.resources["viewer.json"]
    assert json.loads(raw) == {
        "tables": [{"id": "t1", "content": "<table><tr><td>3</td></tr></table>"}]
    }
    assert b"PRIVATE" not in saved.primary
    assert not inputs.resources
    assert not audit_snapshot(content, saved).issues
    assert snapshot_status(saved, supplementary_requested=False) == "replayable"
    for resources, code in (
        ({}, "requested_snapshot_unavailable"),
        ({"viewer.json": raw.replace(b">3<", b">8<")}, "snapshot_redaction_mismatch"),
    ):
        damaged = replace(saved, resources=resources)
        assert audit_snapshot(content, damaged).codes("projection") == (code,)
        assert snapshot_status(damaged, supplementary_requested=False) == "partial"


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
        "relations": [
            {
                "kind": "has-review",
                "doi": "10.1000/review",
                "source": "crossref:relation",
                "unrecognized": "PRIVATE",
            }
        ],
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
        == "https://example.org/article?x=1"
    )
    assert snapshot.primary == snapshot.resources["main-document.html"]
    assert b'<script type="math/tex">a + b</script>' in snapshot.primary
    assert b"Tokens in a sentence." in snapshot.primary
    assert b"PRIVATE" not in snapshot.primary
    assert "PRIVATE" not in json.dumps(snapshot.metadata)
    assert snapshot.metadata["relations"] == [
        {"kind": "has-review", "doi": "10.1000/review", "source": "crossref:relation"}
    ]
    assert b'<img src="https://example.org/a.png?f=5">' in snapshot.primary
    assert b'<a href="page?id=3">Temporary link</a>' in snapshot.primary
    assert b'<a href="page?id=41">Reference</a>' in snapshot.primary
    assert b"Research" in snapshot.primary
    assert not audit_snapshot(content, snapshot).issues


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (b"A<sub>i</sub>B", b"AB<sub>i</sub>"),
        (b'colspan="2"', b'colspan="1"'),
        (b'headers="q"', b'headers="z"'),
        (b' type="math/tex">x', b' type="math/tex">y'),
        (b'alttext="x"', b'alttext="y"'),
    ],
)
def test_snapshot_preserves_scientific_slots(old, new):
    from dataclasses import replace

    page = b"""<article><p>A<sub>i</sub>B<math alttext="x"></math><script type="math/tex">x</script></p>
<table><tr><th id="q" colspan="2">Input</th></tr><tr><td headers="q">10</td></tr></table></article>"""
    inputs = SourceInputs(primary=page)
    inputs.sources.add(Resource("primary", "html", page))
    content = ProviderContent(
        route_kind="html",
        source_url="https://example.org",
        content_type="text/html",
        body=page,
        source_inputs=inputs,
    )
    saved = SourceSnapshotBundle.capture("springer", "10.1000/example", {}, content)
    assert saved.primary == page
    assert not audit_snapshot(content, saved).issues
    damaged = replace(saved, primary=page.replace(old, new))
    assert audit_snapshot(content, damaged).codes("projection") == (
        "snapshot_redaction_mismatch",
    )


def test_f17_player_access_removed_without_removing_player_identity():
    from dataclasses import replace

    page = b"""<article><p>Video access in the supplement.</p>
<div class="js-cadmore-data" DATA-videoaccess='{"v1":"PRIVATE"}' data-videoaccess-note="public"></div>
<div class="js-cadmore-embed-placeholder" data-cadmoreid="v1" data-delayedaccesscode="PRIVATE"></div></article>"""
    inputs = SourceInputs(primary=page, resources={"main-document.html": page})
    inputs.sources.add(Resource("primary", "html", page))
    content = ProviderContent(
        route_kind="html",
        route_name="browser_html",
        source_url="https://pubs.aip.org/aip/test",
        content_type="text/html",
        body=page,
        source_inputs=inputs,
    )
    saved = SourceSnapshotBundle.capture("aip", "10.1063/example", {}, content)
    expected = page.replace(b""" DATA-videoaccess='{"v1":"PRIVATE"}'""", b"")
    expected = expected.replace(b' data-delayedaccesscode="PRIVATE"', b"")
    assert saved.primary == saved.resources["main-document.html"] == expected
    assert inputs.primary == inputs.resources["main-document.html"] == page
    assert "PRIVATE" not in repr(saved)
    assert [
        (r["resource_id"], r["line"]) for r in saved.info["security_redactions"]
    ] == [
        ("primary", 2),
        ("primary", 3),
        ("subresources/main-document.html", 2),
        ("subresources/main-document.html", 3),
    ]
    assert snapshot_status(saved, supplementary_requested=False) == "replayable"
    assert not audit_snapshot(content, saved).issues
    assert audit_snapshot(content, replace(saved, primary=page)).codes(
        "projection"
    ) == ("snapshot_redaction_mismatch",)


@pytest.mark.parametrize("kind", ["html", "xml"])
def test_bounded_f17_fields_are_replayable_and_recorded(kind):
    page = b"""<article><p>Discuss "token": and "user": "".</p>
<p><a href="https://data.test/d;jsessionid=PRIVATE;lang=en/a?a=1&amp;token=PRIVATE">https://data.test/d;token=PRIVATE/part</a></p>
<p>10.1175/A&lt;1&gt;2.0.CO;2</p><p>Access Password: PRIVATE. Data.</p>
<math data-sessionid="PRIVATE" displayStyle="true"><mi>x</mi></math></article>"""
    expected = (
        page.replace(b";jsessionid=PRIVATE", b"")
        .replace(b"&amp;token=PRIVATE", b"")
        .replace(b";token=PRIVATE", b"")
        .replace(b"Password: PRIVATE", b"Password: [REDACTED]")
        .replace(b' data-sessionid="PRIVATE"', b"")
    )
    inputs = SourceInputs(primary=page)
    inputs.sources.add(Resource("primary", kind, page))
    content = ProviderContent(
        route_kind=kind,
        source_url="https://example.org",
        content_type="text/" + kind,
        body=page,
        source_inputs=inputs,
    )
    saved = SourceSnapshotBundle.capture("springer", "10.1000/example", {}, content)
    assert saved.primary == expected
    assert snapshot_status(saved, supplementary_requested=False) == "replayable"
    records = saved.info["security_redactions"]
    assert [row["line"] for row in records] == [2, 2, 2, 3]
    assert "PRIVATE" not in json.dumps(saved.info)
    assert len(inputs.sources.ledgers["primary"].security_redactions) == 4
    assert not audit_snapshot(content, saved).issues
    from dataclasses import replace

    damaged = replace(saved, primary=expected.replace(b"2.0.CO;2", b"2.0.CO"))
    assert audit_snapshot(content, damaged).codes("projection") == (
        "snapshot_redaction_mismatch",
    )
    missing = replace(saved, info={**saved.info, "security_redactions": []})
    assert audit_snapshot(content, missing).codes("projection") == (
        "snapshot_redaction_mismatch",
    )


@pytest.mark.parametrize(
    "secret",
    [
        b"Password: private words",
        b"Bearer PRIVATE",
        b'{"session": "PRIVATE"}',
        b"signing_key=PRIVATE",
    ],
)
def test_f17_unbounded_or_high_risk_state_is_never_saved(secret):
    page = b"<article><p>" + secret + b"</p></article>"
    content = ProviderContent(
        route_kind="html",
        source_url="https://example.org",
        content_type="text/html",
        body=page,
    )
    rejected = SourceSnapshotBundle.capture(
        "springer", "10.1000/example", {"title": secret.decode()}, content
    )
    assert rejected.primary is None
    assert not rejected.metadata["title"]
    assert "PRIVATE" not in json.dumps(rejected.info)
    assert audit_snapshot(content, rejected).codes("projection") == (
        "requested_snapshot_unavailable",
    )
    assert snapshot_status(rejected, supplementary_requested=False) == "unavailable"
    content = ProviderContent(
        route_kind="html",
        source_url="https://example.org",
        content_type="text/html",
        body=b"<article><p>Retained</p></article>",
        source_inputs=SourceInputs(resources={"table-001.html": page}),
    )
    partial = SourceSnapshotBundle.capture("springer", "10.1000/example", {}, content)
    assert partial.primary == content.body and partial.resources == {}
    assert snapshot_status(partial, supplementary_requested=False) == "partial"
    assert audit_snapshot(content, partial).codes("projection") == (
        "requested_snapshot_unavailable",
    )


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
    [attachment] = [
        item
        for item in current.content.extracted_assets
        if item["kind"] == "supplementary"
    ]
    assert attachment["url"].endswith("/media/file.zip")


def test_f17_multimedia_json_keeps_original_members_and_reports_the_affected_fields():
    from dataclasses import replace

    url = "https://ieeexplore.ieee.org/document/123/"
    body = b"<article><p>Field observations</p></article>"
    inputs = SourceInputs(primary=body)
    inputs.sources.add(Resource("primary", "html", body, url))
    original = {
        "articleNumber": "123",
        "multimedia": [
            {
                "title": "Signature of the change in token distribution",
                "filePath": "/data.csv?set=1&access_token=PRIVATE&part=2",
                "account": {"name": "PRIVATE"},
            },
            {"filePath": "/movie.mp4", "duration": None},
        ],
    }
    api = "https://ieeexplore.ieee.org/rest/document/123/multimedia"
    inputs.add_resource("multimedia.json", json.dumps(original).encode(), api, "json")
    content = ProviderContent(
        route_kind="html",
        source_url=url,
        content_type="text/html",
        body=body,
        source_inputs=inputs,
    )
    snapshot = SourceSnapshotBundle.capture("ieee", "10.1109/123", {}, content)
    assert inputs.sources.roots["subresources/multimedia.json"] == original
    kept = json.loads(snapshot.resources["multimedia.json"])
    assert kept["multimedia"] == [
        {
            "title": original["multimedia"][0]["title"],
            "filePath": "/data.csv?set=1&part=2",
        },
        original["multimedia"][1],
    ]
    assert "PRIVATE" not in json.dumps([kept, snapshot.info])
    assert [r["node_path"] for r in snapshot.info["security_redactions"]] == [
        "/multimedia/0/filePath",
        "/multimedia/0/account",
    ]
    assert not audit_snapshot(content, snapshot).issues
    for changed in (
        {"multimedia": kept["multimedia"][:1]},
        {**kept, "multimedia": [kept["multimedia"][0], {"filePath": "/movie.mp4"}]},
        original,
    ):
        bad = replace(
            snapshot, resources={"multimedia.json": json.dumps(changed).encode()}
        )
        assert audit_snapshot(content, bad).codes("projection") == (
            "snapshot_redaction_mismatch",
        )
    inputs.resources["multimedia.json"] = b'{"title":"Bearer PRIVATE"}'
    rejected = SourceSnapshotBundle.capture("ieee", "10.1109/123", {}, content)
    assert "multimedia.json" not in rejected.resources
    assert audit_snapshot(content, rejected).codes("projection") == (
        "requested_snapshot_unavailable",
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


@pytest.mark.parametrize("kind", ["xml", "html"])
def test_f17_read_only_access_keys_are_removed_from_citation_text_and_target(kind):
    from dataclasses import replace

    from paper_fetch.http.cache import redact_url_for_cache
    from paper_fetch.redaction import redact_prose
    from paper_fetch.source_snapshot import public_data, public_diagnostics
    from paper_fetch.workflow.acceptance.source_coverage import has_private_text

    base = "https://osf.io/example/"
    private = base + "?view_only=PRIVATE"
    page = (
        "<article><p>view_only_group "
        f'<a href="{base}?part=1&amp;view%5Fonly=PRIVATE&amp;phase=2">{private}</a>'
        " (data).</p></article>"
    ).encode()
    expected = (
        "<article><p>view_only_group "
        f'<a href="{base}?part=1&amp;phase=2">{base}</a> (data).</p></article>'
    ).encode()
    inputs = SourceInputs(primary=page)
    inputs.sources.add(Resource("primary", kind, page))
    content = ProviderContent(
        route_kind=kind,
        source_url="https://example.org/paper",
        content_type="text/" + kind,
        body=page,
        source_inputs=inputs,
    )
    saved = SourceSnapshotBundle.capture("elsevier", "10.1000/example", {}, content)
    assert saved.primary == expected
    assert inputs.sources.resources["primary"].body == page
    assert len(saved.info["security_redactions"]) == 2
    assert not audit_snapshot(content, saved).issues
    assert "snapshot_redaction_mismatch" in audit_snapshot(
        content, replace(saved, primary=page)
    ).codes("projection")
    assert has_private_text(private) and not has_private_text(expected.decode())
    assert redact_prose(private) == base
    assert "PRIVATE" not in redact_url_for_cache(private)
    fields = {"view_only": "PRIVATE", "view_only_group": "2", "url": private}
    assert public_data(fields) == {"view_only_group": "2", "url": base}
    assert "PRIVATE" not in json.dumps(public_diagnostics(fields))


def test_xml_comment_preserves_scientific_signature_but_screens_credential_fields():
    from paper_fetch.source_snapshot import sanitized_source

    article = b"""<article><title>Signature of thermal inversion</title></article>
<!--<div class="references"><a href="https://doi.org/10.1234/a">Spectral Signature of Aerosols</a></div>-->"""
    private = b"""
<!--{"signature": "PRIVATE"}--><!-- token=PRIVATE --><!--authorization: Bearer PRIVATE-->
<!--<meta name="csrf-token" content="PRIVATE">--><!--X-Amz-Signature&#61;PRIVATE-->"""
    assert sanitized_source(article, "xml") == article
    assert sanitized_source(article + private, "xml").strip() == article


def test_f17_innovation_response_keeps_the_filtered_html_and_untouched_metadata():
    from dataclasses import replace

    url = "https://www.the-innovation.org/article/doi/10.1000/example"
    body = b'<section><p>Energy <a href="javascript:void(0)">figure</a> 1</p></section>'
    original = {
        "account": "PRIVATE",
        "access": True,
        "htmlContent": body.decode(),
        "doi": "10.1000/example",
    }
    response = json.dumps(original).encode()
    inputs = SourceInputs(primary=body, resources={"response.json": response})
    inputs.sources.add(Resource("primary", "html", body, url))
    inputs.sources.add(Resource("response.json", "json", response, url))
    content = ProviderContent(
        route_kind="html",
        route_name="official_html",
        source_url=url,
        content_type="text/html",
        body=body,
        source_inputs=inputs,
    )
    snapshot = SourceSnapshotBundle.capture("innovation", original["doi"], {}, content)
    assert inputs.sources.roots["response.json"] == original
    kept = json.loads(snapshot.resources["response.json"])
    assert kept == {
        "access": True,
        "htmlContent": "<section><p>Energy <a>figure</a> 1</p></section>",
        "doi": original["doi"],
    }
    assert snapshot.primary == kept["htmlContent"].encode()
    assert [
        field.node_path
        for field in inputs.sources.ledgers["response.json"].security_redactions
    ] == ["/account", "/htmlContent"]
    assert not audit_snapshot(content, snapshot).issues
    for fragment in (body.decode(), kept["htmlContent"].replace("1", "2")):
        changed = json.dumps({**kept, "htmlContent": fragment}).encode()
        broken = replace(snapshot, resources={"response.json": changed})
        assert "snapshot_redaction_mismatch" in audit_snapshot(content, broken).codes(
            "projection"
        )
        both = replace(broken, primary=fragment.encode())
        assert "snapshot_redaction_mismatch" in audit_snapshot(content, both).codes(
            "projection"
        )


def test_f17_inline_redaction_retains_independent_link_and_password_boundaries():
    from bs4 import BeautifulSoup

    from paper_fetch.models.segments import Link, SourceRef, Text
    from tests.support.verification.fidelity import Checks
    from tests.support.verification.inline_fidelity import (
        check_content,
        model_events,
        source_events,
    )

    signed = "https://example.org/file?sample=A%26token%3DB&signature=PRIVATE&phase=gas"
    public = "https://example.org/file?sample=A%26token%3DB&phase=gas"
    raw = BeautifulSoup(
        f'<p>Password: PRIVATE. Access <a href="{signed}">dataset</a></p>',
        "html.parser",
    )
    ref = SourceRef("primary", "/p[1]", "paragraph")
    safe = "Password: [REDACTED]. Access"

    def check(text, address):
        link = Link(ref, public, (Text(ref, "dataset"),))
        # Introduce the fault after the production Link constructor protects
        # its public destination, without touching the original HTML control.
        object.__setattr__(link, "destination", address)
        actual = (Text(ref, text), link)
        checks = Checks()
        check_content(
            checks, "source", "result", source_events(raw.p), model_events(actual)
        )
        return checks

    assert not check(safe, public).issues
    for unsafe in ("Password: PRIVATE. Access", "[REDACTED]", safe + " extra"):
        assert "inline_semantics_lost" in check(unsafe, public).codes("G2")
    for wrong in (
        signed,
        public.replace("%26token%3DB", ""),
        public.replace("gas", "liquid"),
    ):
        assert "reference_target_mismatch" in check(safe, wrong).codes("G4")


def test_f17_public_deposition_link_is_distinct_from_session_queries():
    from paper_fetch.redaction import redact_url_parameters
    from paper_fetch.workflow.acceptance.source_coverage import (
        has_private_text,
        security_edit_matches,
    )

    url = (
        "https://www.ccdc.cam.ac.uk/structures/search"
        "?pid=ccdc:12345&issn=1234-567X&id=doi:10.1039/example&sid=RSCJ"
    )
    for visible in (url, f"[12345]({url})", f'<a href="{url.replace("&", "&amp;")}">'):
        assert redact_url_parameters(visible) == visible
        assert not has_private_text(visible)
        assert security_edit_matches(visible, visible)
        assert not security_edit_matches(visible, visible.replace("sid=RSCJ", ""))
    for other in (
        url.replace("RSCJ", "PRIVATE"),
        url.replace("https:", "http:"),
        url.replace("ac.uk", "ac.uk.example"),
        url.replace("/search?", "/search/other?"),
        url.replace("ccdc:12345", "other:12345"),
        url.replace("&issn=1234-567X", ""),
        url.replace("10.1039/", "10.1234/"),
        url + "&sid=PRIVATE",
        url + "&token=PRIVATE",
    ):
        assert has_private_text(other)
        saved = redact_url_parameters(other)
        assert "sid=" not in saved and "PRIVATE" not in saved
        assert security_edit_matches(other, saved)
        assert not security_edit_matches(other, other)


def test_cli_diagnostics_encode_abstract_and_reference_segments():
    from paper_fetch.models.schema import Section
    from paper_fetch.source_snapshot import public_diagnostics

    section = Section("Abstract", 1, "abstract", "Measured values.")
    extraction = {
        "abstract_sections": [section],
        "metadata": {"references": [{"segments": section.segments}]},
    }
    result = json.loads(json.dumps(public_diagnostics(extraction)))
    abstract = result["abstract_sections"][0]
    assert abstract["heading"] == "Abstract"
    assert abstract["segments"] == result["metadata"]["references"][0]["segments"]
    assert "Measured values." in json.dumps(abstract)


def test_sciencedirect_keeps_public_author_fields_at_original_positions():
    doi = "10.1016/example"
    pii = "S016819232400090X"
    state = {
        "article": {"doi": doi, "pii": pii, "token": "PRIVATE"},
        "authors": {
            "content": [
                {
                    "#name": "author-group",
                    "$$": [
                        {
                            "#name": "author",
                            "$": {"id": "au1", "account": "PRIVATE"},
                            "$$": [
                                {"#name": "encoded-e-address", "_": "PRIVATE"},
                                {"#name": "surname", "_": "Yang"},
                                {"#name": "cross-ref", "$": {"refid": "af1"}},
                            ],
                        },
                    ],
                }
            ]
        },
    }
    page = f'<meta name="citation_doi" content="{doi}"><script>window.__PRELOADED_STATE__ = {json.dumps(state)};</script>'
    content = ProviderContent(
        route_kind="html",
        route_name="browser_html",
        source_url=f"https://www.sciencedirect.com/science/article/pii/{pii}",
        content_type="text/html",
        body=page.encode(),
    )
    bundle = SourceSnapshotBundle.capture("elsevier", doi, {}, content)
    raw = bundle.resources["author-panel.json"]
    assert b"PRIVATE" not in raw + bundle.primary
    [author] = json.loads(raw)["groups"][0]["$$"]
    assert author == {
        "#name": "author",
        "$": {"id": "au1"},
        "$$": [
            None,
            {"#name": "surname", "_": "Yang"},
            {"#name": "cross-ref", "$": {"refid": "af1"}},
        ],
    }
    assert not audit_snapshot(content, bundle).issues
    bundle.resources.clear()
    assert snapshot_status(bundle, supplementary_requested=False) == "partial"

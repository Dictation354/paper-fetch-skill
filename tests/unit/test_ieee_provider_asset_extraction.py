from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pytest

from paper_fetch.extraction.html import assets as html_assets
from paper_fetch.providers import (
    _ieee_html,
    _ieee_metadata,
    _ieee_supplementary,
)
from paper_fetch.providers import ieee as ieee_provider
from paper_fetch.providers._asset_retry import (
    merge_asset_retry_results,
)
from paper_fetch.providers._ieee_html_payload import build_ieee_html_payload
from paper_fetch.providers.ieee import IeeeClient
from paper_fetch.runtime import RuntimeContext
from paper_fetch.source_snapshot import SourceInputs
from tests.support._ieee_provider_support import (
    _dynamic_html,
    _dynamic_html_with_ieee_equation_alt_table_asset,
    _dynamic_html_with_ieee_media_assets,
    _landing_html,
    _raw_ieee_html_payload,
)
from tests.support._paper_fetch_support import RecordingTransport


def test_ieee_landing_flags_trigger_an_index_without_becoming_file_controls():
    """Construct each supported landing flag next to an acquired empty index."""
    document = "https://ieeexplore.ieee.org/document/123/"
    endpoint = "https://ieeexplore.ieee.org/rest/document/123/multimedia"
    for flag, path in (
        ({"sections": {"multimedia": "true"}}, "/sections/multimedia"),
        ({"hasMultimedia": True}, "/hasMultimedia"),
        ({"multimedia": True}, "/multimedia"),
    ):
        inputs = SourceInputs()
        inputs.record_html("<div id='article'></div>", document)
        inputs.add_json("landing.json", flag, url=document)
        assert (
            inputs.sources.attachment_entries("ieee", "subresources/landing.json") == ()
        )
        assert _ieee_metadata._landing_metadata_has_multimedia_scope(flag)
        raw = b'{"multimedia": []}'
        assert not _ieee_supplementary.register_multimedia(
            json.loads(raw), endpoint, inputs=inputs, raw_body=raw
        )
        response = inputs.sources.resources["subresources/multimedia.json"]
        assert response.parent.node_path == path
        assert inputs.sources.requests[response.parent] == endpoint
        assert not inputs.sources.discovery_losses


def test_ieee_support_icon_does_not_claim_an_attachment_slot():
    """Construct the historical link form beside ordinary supplementary controls."""
    source = """<div id="article"><div class="section"><h2>Overview</h2>
        <p>See <a href="/data/map.gif">the map</a>.</p>
        <div id="multimedia">
        <a href="/assets/img/icon.support.gif">Support</a>
        <a href="/data/icon.support.gif">Diagram</a>
        <a download href="/data/record">Recording</a></div></div></div>"""
    extracted = _ieee_html._extract_ieee_html(
        source, "https://ieeexplore.ieee.org/document/123/", metadata={}
    )
    controls = extracted.source_inputs.sources.attachments["primary"]
    assert [e.control.get_text() for e in controls] == ["Diagram", "Recording"]
    assert [a["url"] for a in extracted.extracted_assets] == [
        "https://ieeexplore.ieee.org/data/icon.support.gif",
        "https://ieeexplore.ieee.org/data/record",
    ]
    assert "the map" in extracted.markdown_text


def test_ieee_license_link_belongs_to_the_article_header_only():
    """Construct an identical badge in the paper's research discussion."""
    doi = "10.1109/example"
    url = "https://ieeexplore.ieee.org/document/123/"
    article_license = "https://creativecommons.org/licenses/by/4.0/"
    data_license = "https://creativecommons.org/licenses/by-sa/3.0/"
    html = (
        '<xpl-document-header><div class="document-main-subheader">'
        f'<div class="ccby-indicator"><a href="{article_license}">Article license</a></div>'
        "</div></xpl-document-header>"
        + _dynamic_html("123")
        .decode()
        .split("?>", 1)[1]
        .replace(
            "<h2>Introduction</h2>",
            '<h2>Introduction</h2><p class="ccby-indicator">'
            f'<a href="{data_license}">Data license</a></p>',
        )
    )
    attempt = _ieee_metadata.IeeeLandingAttempt(
        doi, url, url, "", {"doi": doi, "article_number": "123"}, "123", {}
    )
    payload = build_ieee_html_payload(
        provider_name="ieee",
        landing_attempt=attempt,
        context=None,
        html_text=html,
        source_url=url,
        requested_url=url,
        response_status=200,
        response_headers={},
        browser_context_seed={},
        browser_diagnostics={},
        reason="Constructed browser DOM",
    )
    assert payload.content.merged_metadata["license_urls"] == [article_license]
    assert "license_urls" not in attempt.merged_metadata
    assert payload.content.markdown_text.count(data_license) == 1
    assert "Article license" not in payload.content.markdown_text


class IeeeProviderAssetExtractionTests(unittest.TestCase):
    def test_ieee_download_controls_keep_data_documents_and_compound_suffixes(
        self,
    ) -> None:
        names = ("supplement.csv", "supplement.docx", "archive.tar.gz")
        html = (
            _dynamic_html_with_ieee_media_assets()
            .decode()
            .replace(
                '<a href="/documents/supplementary.pdf">Supplementary PDF</a>',
                "".join(f'<a href="/documents/{name}">{name}</a>' for name in names),
            )
        )
        extraction = _ieee_html._extract_ieee_html(
            html,
            "https://ieeexplore.ieee.org/rest/document/10388355/?logAccess=true",
            metadata={"title": "IEEE Dynamic Article"},
        )
        self.assertEqual(
            [
                item["url"]
                for item in extraction.extracted_assets
                if item.get("kind") == "supplementary"
            ],
            [
                f"https://ieeexplore.ieee.org/documents/{name}"
                for name in (*names, "multimedia.mp4")
            ],
        )

    def test_ieee_figure_full_media_assets_are_body_assets(self) -> None:
        article_number = "10388355"
        rest_url = f"https://ieeexplore.ieee.org/rest/document/{article_number}/?logAccess=true"

        extraction = _ieee_html._extract_ieee_html(
            _dynamic_html_with_ieee_media_assets(article_number).decode("utf-8"),
            rest_url,
            metadata={"title": "IEEE Dynamic Article"},
        )

        body_assets = [
            item
            for item in extraction.extracted_assets
            if item.get("kind") in {"figure", "table"} and item.get("section") == "body"
        ]
        self.assertEqual(len(body_assets), 2)
        figure = next(item for item in body_assets if item["kind"] == "figure")
        table = next(item for item in body_assets if item["kind"] == "table")
        self.assertEqual(
            figure["url"],
            f"https://ieeexplore.ieee.org/mediastore/IEEE/content/media/{article_number}/{article_number}-fig-1-large.gif",
        )
        self.assertEqual(
            figure["preview_url"],
            f"https://ieeexplore.ieee.org/mediastore/IEEE/content/media/{article_number}/{article_number}-fig-1-small.gif",
        )
        self.assertEqual(figure["full_size_url"], figure["url"])
        self.assertEqual(figure["heading"], "Fig. 1.")
        self.assertIn("Example system overview", figure["caption"])
        self.assertEqual(
            table["url"],
            f"https://ieeexplore.ieee.org/mediastore/IEEE/content/media/{article_number}/{article_number}-table-1-large.gif",
        )
        self.assertEqual(table["full_size_url"], table["url"])
        self.assertEqual(table["heading"], "Table I.")
        self.assertIn("Comparison of methods", table["caption"])
        supplementary_assets = [
            item
            for item in extraction.extracted_assets
            if item.get("kind") == "supplementary"
            and item.get("section") == "supplementary"
        ]
        self.assertEqual(
            [item["url"] for item in supplementary_assets],
            [
                "https://ieeexplore.ieee.org/documents/supplementary.pdf",
                "https://ieeexplore.ieee.org/documents/multimedia.mp4",
            ],
        )
        self.assertNotIn(
            "/assets/img/icon.support.gif", json.dumps(extraction.extracted_assets)
        )
        self.assertNotIn("/assets/img/icon.support.gif", extraction.markdown_text)

    def test_ieee_supplementary_assets_ignore_unscoped_body_data_code_media_links(
        self,
    ) -> None:
        article_number = "10388355"
        rest_url = f"https://ieeexplore.ieee.org/rest/document/{article_number}/?logAccess=true"
        paragraph = (
            "This IEEE body paragraph describes data, code, media, methods, "
            "and results across several experiments. "
        )
        html = (
            '<?xml version="1.0" encoding="UTF-8"?><response><accessType>Open Access</accessType>'
            '<div id="BodyWrapper"><div id="article">'
            '<div class="section" id="sec1"><h2>Data and Code Availability</h2><p>'
            + paragraph
            * 25
            + "</p><p>Project resources include "
            '<a href="/documents/data.csv">data</a>, '
            '<a href="/documents/code.zip">code</a>, and '
            '<a href="/documents/media.mp4">media</a> links in the body.</p></div>'
            '<div class="section" id="supplementary-materials"><h2>Supplementary Materials</h2>'
            '<a href="/documents/appendix.pdf">Supplementary appendix</a></div>'
            "</div></div></response>"
        )

        extraction = _ieee_html._extract_ieee_html(
            html,
            rest_url,
            metadata={"title": "IEEE Dynamic Article"},
        )

        supplementary_assets = [
            item
            for item in extraction.extracted_assets
            if item.get("kind") == "supplementary"
        ]
        self.assertEqual(
            [item["url"] for item in supplementary_assets],
            ["https://ieeexplore.ieee.org/documents/appendix.pdf"],
        )

    def test_ieee_support_icon_filter_uses_structure_and_section_marker_variants(
        self,
    ) -> None:
        rest_url = "https://ieeexplore.ieee.org/rest/document/10388355/?logAccess=true"
        paragraph = "This IEEE body paragraph has enough article words for extraction. "
        html = (
            '<?xml version="1.0" encoding="UTF-8"?><response><accessType>Open Access</accessType>'
            '<div id="BodyWrapper"><div id="article">'
            '<div class="section" id="sec1">'
            '<span class="kicker">Section 1</span><h2>Introduction</h2><p>'
            + paragraph
            * 20
            + '</p><figure><img src="/assets/img/icon.support-new.gif" alt="Support icon" width="16" height="16"></figure>'
            '</div><div id="supplementary-materials"><h2>Supplementary Materials</h2>'
            '<a href="/documents/extra.png">Supplementary image</a></div>'
            "</div></div></response>"
        )

        extraction = _ieee_html._extract_ieee_html(
            html, rest_url, metadata={"title": "IEEE Dynamic Article"}
        )

        self.assertNotIn("Section 1", extraction.markdown_text)
        self.assertNotIn(
            "icon.support-new.gif", json.dumps(extraction.extracted_assets)
        )
        self.assertIn(
            "https://ieeexplore.ieee.org/documents/extra.png",
            json.dumps(extraction.extracted_assets),
        )

    def test_ieee_multimedia_discovery_memoizes_redacted_url_per_runtime(
        self,
    ) -> None:
        article_number = "10388355"
        document_url = f"https://ieeexplore.ieee.org/document/{article_number}/"
        first_url = (
            f"https://ieeexplore.ieee.org/rest/document/{article_number}/multimedia"
            "?token=first-secret"
        )
        rotated_url = (
            f"https://ieeexplore.ieee.org/rest/document/{article_number}/multimedia"
            "?token=rotated-secret"
        )
        payload = json.dumps(
            {
                "multimedia": [
                    {
                        "filePath": "/documents/supplement.zip",
                        "fileName": "supplement.zip",
                        "title": "Supplementary archive",
                    }
                ]
            }
        ).encode("utf-8")
        transport = RecordingTransport(
            {
                ("GET", first_url): {
                    "status_code": 200,
                    "headers": {"content-type": "application/json"},
                    "body": payload,
                    "url": first_url,
                }
            }
        )
        attempt = _ieee_metadata.IeeeLandingAttempt(
            normalized_doi="10.1109/ACCESS.2024.3352924",
            landing_url=document_url,
            response_url=document_url,
            html_text="",
            merged_metadata={"article_number": article_number},
            article_number=article_number,
            landing_metadata={"hasMultimedia": True},
        )

        with RuntimeContext(env={}, transport=transport) as runtime_context:
            first = _ieee_supplementary.fetch_ieee_multimedia_assets(
                transport,
                attempt,
                multimedia_url=first_url,
                headers={"Referer": document_url},
                runtime_context=runtime_context,
            )
            second = _ieee_supplementary.fetch_ieee_multimedia_assets(
                transport,
                attempt,
                multimedia_url=rotated_url,
                headers={"Referer": document_url},
                runtime_context=runtime_context,
            )
            cache_dump = repr(runtime_context.session_cache)

        self.assertEqual(first, second)
        self.assertEqual(len(transport.calls), 1)
        self.assertNotIn("first-secret", cache_dump)
        self.assertNotIn("rotated-secret", cache_dump)

    def test_ieee_table_asset_wins_over_shared_formula_candidate(self) -> None:
        article_number = "10388355"
        rest_url = f"https://ieeexplore.ieee.org/rest/document/{article_number}/?logAccess=true"

        extraction = _ieee_html._extract_ieee_html(
            _dynamic_html_with_ieee_equation_alt_table_asset(article_number).decode(
                "utf-8"
            ),
            rest_url,
            metadata={"title": "IEEE Dynamic Article"},
        )

        body_assets = [
            item
            for item in extraction.extracted_assets
            if item.get("section") == "body"
            and item.get("kind") in {"figure", "table", "formula"}
        ]
        self.assertEqual(len(body_assets), 1)
        table = body_assets[0]
        self.assertEqual(table["kind"], "table")
        self.assertEqual(table["heading"], "Table I.")
        self.assertEqual(
            table["url"],
            f"https://ieeexplore.ieee.org/mediastore/IEEE/content/media/{article_number}/{article_number}-table-1-large.gif",
        )
        self.assertEqual(
            table["preview_url"],
            f"https://ieeexplore.ieee.org/mediastore/IEEE/content/media/{article_number}/{article_number}-table-1-small.gif",
        )
        self.assertNotIn("Formula 1", json.dumps(extraction.extracted_assets))

    def test_ieee_retries_preserve_independent_table_and_formula_sharing_preview_url(
        self,
    ) -> None:
        article_number = "10388355"
        large_url = f"https://ieeexplore.ieee.org/mediastore/IEEE/content/media/{article_number}/{article_number}-table-1-large.gif"
        small_url = f"https://ieeexplore.ieee.org/mediastore/IEEE/content/media/{article_number}/{article_number}-table-1-small.gif"
        extracted_assets = [
            {
                "kind": "table",
                "heading": "Table I.",
                "caption": "Equation comparison table.",
                "url": large_url,
                "full_size_url": large_url,
                "preview_url": small_url,
                "section": "body",
            },
            {
                "kind": "formula",
                "heading": "Formula 1",
                "caption": "",
                "url": small_url,
                "preview_url": small_url,
                "section": "body",
            },
        ]
        downloaded_assets = [
            {
                "kind": "table",
                "heading": "Table I.",
                "caption": "Equation comparison table.",
                "original_url": small_url,
                "download_url": large_url,
                "source_url": large_url,
                "path": "/tmp/ieee-table.gif",
                "content_type": "image/gif",
                "download_tier": "full_size",
                "section": "body",
            },
            {
                "kind": "formula",
                "heading": "Formula 1",
                "caption": "",
                "original_url": small_url,
                "download_url": small_url,
                "source_url": small_url,
                "path": "/tmp/ieee-formula.gif",
                "content_type": "image/gif",
                "download_tier": "preview",
                "section": "body",
            },
        ]

        for source, download, oid in zip(
            extracted_assets,
            downloaded_assets,
            ("obj_table", "obj_formula"),
            strict=True,
        ):
            source["object_id"] = download["object_id"] = oid
            source["representation_id"] = download["representation_id"] = oid + "_image"
        merged = merge_asset_retry_results(
            extracted_assets,
            list(reversed(downloaded_assets)),
        )
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[1]["kind"], "formula")
        self.assertEqual(merged[1]["path"], "/tmp/ieee-formula.gif")
        self.assertEqual(merged[0]["kind"], "table")
        self.assertEqual(merged[0]["heading"], "Table I.")
        self.assertEqual(merged[0]["caption"], "Equation comparison table.")
        self.assertEqual(merged[0]["path"], "/tmp/ieee-table.gif")
        self.assertEqual(merged[0]["download_url"], large_url)
        self.assertEqual(merged[0]["download_tier"], "full_size")
        self.assertNotEqual(merged[0]["path"], "/tmp/ieee-formula.gif")

    def test_ieee_relative_rest_response_url_is_canonicalized_for_asset_urls(
        self,
    ) -> None:
        doi = "10.1109/ACCESS.2024.3352924"
        article_number = "10388355"
        landing_url = f"https://ieeexplore.ieee.org/document/{article_number}/"
        rest_url = f"https://ieeexplore.ieee.org/rest/document/{article_number}/?logAccess=true"
        relative_rest_url = f"/rest/document/{article_number}/?logAccess=true"
        transport = RecordingTransport(
            {
                ("GET", landing_url): {
                    "status_code": 200,
                    "headers": {"content-type": "text/html; charset=utf-8"},
                    "body": _landing_html(doi=doi, article_number=article_number),
                    "url": landing_url,
                },
                ("GET", rest_url): {
                    "status_code": 200,
                    "headers": {"content-type": "text/html; charset=utf-8"},
                    "body": _dynamic_html_with_ieee_media_assets(
                        article_number
                    ).replace(
                        b"This IEEE body paragraph",
                        b"Our study of purchase access and institutional sign in",
                    ),
                    "url": relative_rest_url,
                },
            }
        )
        client = IeeeClient(transport, {})

        raw_payload = client.fetch_raw_fulltext(
            doi, {"doi": doi, "landing_page_url": landing_url}
        )

        self.assertEqual(raw_payload.content.source_url, rest_url)
        article = client.to_article_model({"doi": doi}, raw_payload)
        self.assertTrue(article.quality.has_fulltext)
        self.assertIn(
            "Our study of purchase access and institutional sign in",
            article.to_ai_markdown(max_tokens="full_text"),
        )
        body_assets = [
            item
            for item in raw_payload.content.extracted_assets
            if item.get("kind") in {"figure", "table"} and item.get("section") == "body"
        ]
        self.assertEqual(len(body_assets), 2)
        for asset in body_assets:
            self.assertTrue(
                str(asset["url"]).startswith("https://ieeexplore.ieee.org/mediastore/")
            )
            self.assertTrue(
                str(asset["full_size_url"]).startswith(
                    "https://ieeexplore.ieee.org/mediastore/"
                )
            )
            self.assertTrue(
                str(asset["preview_url"]).startswith(
                    "https://ieeexplore.ieee.org/mediastore/"
                )
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch(
                "paper_fetch.extraction.html.assets.download_assets",
                return_value={"assets": [], "asset_failures": []},
            ) as mocked_download:
                client.download_related_assets(
                    doi,
                    {"doi": doi, "landing_page_url": landing_url},
                    raw_payload,
                    Path(tmpdir),
                    asset_profile="body",
                )

        self.assertIs(mocked_download.call_args.args[0], html_assets.FIGURE_KIND)
        passed_assets = mocked_download.call_args.kwargs["assets"]
        self.assertTrue(
            all(str(item["url"]).startswith("https://") for item in passed_assets)
        )
        self.assertTrue(
            all(
                str(item["full_size_url"]).startswith("https://")
                for item in passed_assets
            )
        )
        self.assertTrue(
            all(
                str(item["preview_url"]).startswith("https://")
                for item in passed_assets
            )
        )


def test_ieee_source_order_repeated_objects_and_scoped_controls():
    from paper_fetch.models.codec import article_from_payload

    image_url = "/mediastore/IEEE/content/media/111/picture-large.gif"
    caption = "Download PDF"
    paragraph = (
        "We measured how access to the same materials affected the observations. " * 8
    )

    def figure(number):
        return f'''<div id="fig{number}" class="figure figure-full"><div class="img-wrap">
        <a href="{image_url}"><img src="{image_url}" /></a>
        <div class="zoom-container"><button>Enlarge object</button></div></div>
        <div class="figcaption"><b class="title">Fig. {number}.</b><fig><p>{caption}</p></fig></div>
        <p class="links"><button class="all" ref-type="fig-link">Show All</button>Adjacent figure note.</p></div>'''

    html = f"""<div id="article"><section class="abstract" lang="en"><h2>Abstract</h2><p>A summary.</p></section>
    <section class="abstract" lang="de"><h2>Abstract</h2><p>A summary.</p></section>
    <p>Opening passage.</p><div id="sec1" class="section"><h2>Permissions</h2>
    <div><p>Download PDF</p><span>SECTION II.</span><p><a href="javascript:open()">View references</a></p></div>
    {figure(1)}<div class="section_2"><h3>Metrics</h3><p>Repeated text.</p></div>
    <div id="data-availability"><h3>Deposit</h3><p>Study deposition.</p></div>
    <p>Repeated text.</p>{figure(2)}<p>{paragraph}</p></div><p>Closing passage.</p></div>"""
    doi = "10.1109/example"
    raw = _raw_ieee_html_payload(
        doi=doi,
        article_number="123",
        html_text=html,
        source_url="https://ieeexplore.ieee.org/rest/document/123/",
    )
    article = IeeeClient(RecordingTransport({}), {}).to_article_model({"doi": doi}, raw)
    restored = article_from_payload(article.to_dict())
    md = restored.to_ai_markdown(
        max_tokens="full_text", include_refs="all", asset_profile="all"
    )
    assert [
        (s.heading, s.language) for s in restored.sections if s.kind == "abstract"
    ] == [("Abstract", "en"), ("Abstract", "de")]
    assert [
        asset.anchor_key for asset in restored.assets if asset.kind == "figure"
    ] == ["#fig1", "#fig2"]
    assert md.count("Download PDF") == 3 and md.count("Adjacent figure note.") == 2
    assert md.count("Repeated text.") == 2 and md.count(image_url) == 2
    assert "SECTION II." in md and "View references" in md
    assert "Show All" not in md and "Enlarge object" not in md
    assert (
        md.index("Opening passage.")
        < md.index("## Permissions")
        < md.index("### Metrics")
        < md.index("### Deposit")
        < md.rindex("Repeated text.")
        < md.index("Closing passage.")
    )
    parent = next(s for s in restored.sections if s.heading == "Permissions")
    resumed = next(
        s for s in restored.sections if not s.heading and "Repeated text." in s.text
    )
    assert resumed.kind == "body" and parent.source_selector == resumed.source_selector


def test_ieee_partial_main_text_runs_pdf_once_and_keeps_source_appendix():
    doi = "10.1109/ACCESS.2024.3352924"
    number = "10388355"
    doc = f"https://ieeexplore.ieee.org/document/{number}/"
    rest = f"https://ieeexplore.ieee.org/rest/document/{number}/?logAccess=true"
    note = "The appendix documents assumptions used in the comparison. " * 100
    html = f'<div id="article"><section class="abstract" lang="es"><h2>Resumen</h2><p>Resumen breve.</p></section><div class="section" id="app1"><h2>Appendix</h2><p>{note}</p></div></div>'
    client = IeeeClient(
        RecordingTransport(
            {
                ("GET", doc): {
                    "status_code": 200,
                    "headers": {"content-type": "text/html"},
                    "body": _landing_html(doi=doi, article_number=number),
                    "url": doc,
                },
                ("GET", rest): {
                    "status_code": 200,
                    "headers": {"content-type": "text/html"},
                    "body": html.encode(),
                    "url": rest,
                },
            }
        ),
        {},
    )
    failure = ieee_provider.ProviderFailure("no_result", "No further representation.")
    with (
        mock.patch.object(client, "_fetch_browser_html_payload", side_effect=failure),
        mock.patch.object(client, "_fetch_pdf_payload", side_effect=failure) as pdf,
    ):
        raw = client.fetch_raw_fulltext(doi, {"doi": doi, "landing_page_url": doc})
    article = client.to_article_model({"doi": doi}, raw)
    pdf.assert_called_once()
    assert (
        not article.quality.has_fulltext
        and article.quality.content_kind == "abstract_only"
    )
    assert [(s.kind, s.heading, s.language) for s in article.sections] == [
        ("abstract", "Resumen", "es"),
        ("back_matter", "Appendix", None),
    ]
    assert note.strip() in article.to_ai_markdown(max_tokens="full_text")


def test_ieee_multimedia_entries_with_reused_file_are_distinct_from_prose_link():
    doi = "10.1109/example"
    url = "https://ieeexplore.ieee.org/ielx8/shared.pdf"
    html = (
        '<div id="article"><div class="section"><h2>Resources</h2><p>Refer to the <a href="'
        + url
        + '">comparison</a>.</p></div></div>'
    )
    raw = _raw_ieee_html_payload(
        doi=doi,
        article_number="123",
        html_text=html,
        source_url="https://ieeexplore.ieee.org/rest/document/123/",
    )
    from paper_fetch.providers._ieee_html_payload import apply_multimedia

    apply_multimedia(
        raw,
        _ieee_supplementary._supplementary_assets_from_ieee_multimedia_payload(
            {
                "multimedia": [
                    {
                        "filePath": url,
                        "title": "Complete transcript",
                        "description": "First account.",
                    },
                    {
                        "filePath": url,
                        "title": "Translated transcript",
                        "description": "Second account.",
                    },
                ]
            },
            "https://ieeexplore.ieee.org/rest/document/123/multimedia",
            inputs=raw.content.source_inputs,
        ),
    )
    article = IeeeClient(RecordingTransport({}), {}).to_article_model({"doi": doi}, raw)
    assert [a.anchor_key for a in article.assets] == ["multimedia[0]", "multimedia[1]"]
    md = article.to_ai_markdown(asset_profile="all", max_tokens="full_text")
    assert (
        md.count(url) == 3
        and md.count("Complete transcript") == md.count("Translated transcript") == 1
    )
    assert (
        md.index("comparison")
        < md.index("First account.")
        < md.index("Second account.")
    )


def test_ieee_shared_file_download_reaches_each_source_object():
    url = "https://ieeexplore.ieee.org/mediastore/IEEE/content/media/123/plot.gif"
    assets = [
        {
            "kind": "figure",
            "anchor_key": f"#fig{i}",
            "url": url,
            "caption": f"Panel {i}",
        }
        for i in (1, 2)
    ]
    from paper_fetch.models.objects import ObjectRegistry

    registry = ObjectRegistry("10.1109/example", "ieee", url, "html", True)
    registry.declare(assets)
    acquired = [dict(row, path="/tmp/plot.gif") for row in registry.asset_rows()]
    delivered = registry.for_article([], list(reversed(acquired)), [], "body")
    assert len(delivered.media_files) == 1
    merged = delivered.asset_rows()
    assert [(a["anchor_key"], a["caption"], a["path"]) for a in merged] == [
        ("#fig1", "Panel 1", "/tmp/plot.gif"),
        ("#fig2", "Panel 2", "/tmp/plot.gif"),
    ]


def test_ieee_formula_diagnostics_survive_the_article_boundary():
    from paper_fetch.models.codec import article_from_payload, model_to_payload
    from tests.support.verification.source_audit import audit_source

    raw = _raw_ieee_html_payload(
        doi="10.1109/example",
        article_number="10388355",
        html_text=_dynamic_html().decode(),
        source_url="https://ieeexplore.ieee.org/document/10388355/",
    )
    client = IeeeClient(RecordingTransport({}), {})
    article = client.to_article_model(raw.content.merged_metadata, raw)
    restored = article_from_payload(model_to_payload(article))
    diagnostics = restored.quality.semantic_losses.formula_diagnostics
    assert [d["source_tex"] for d in diagnostics] == [r"\alpha + \beta"]
    assert not any(
        i["code"] == "formula_diagnostic_missing"
        for i in audit_source(raw.content, restored)["checks"]["issues"]
    )
    diagnostics.clear()
    assert any(
        i["code"] == "formula_diagnostic_missing"
        for i in audit_source(raw.content, restored)["checks"]["issues"]
    )


def test_ieee_initials_require_a_complete_ordered_byline_for_the_same_doi():
    doi = "10.1109/example"
    names = ["Jörg Example", "Mina Van Ho", "Robert Reader"]

    def merged(base, identifier=doi):
        return _ieee_metadata._merge_ieee_metadata(
            {"doi": identifier, "authors": base},
            {"doi": doi, "authors": [{"name": name} for name in names]},
            "https://ieeexplore.ieee.org/document/123/",
        )

    abbreviated = ["J Example", names[1], "R Reader"]
    metadata = merged(abbreviated)
    assert metadata["authors"] == names
    assert [a.display_name for a in metadata["author_records"]] == names
    for fallback in (abbreviated[:1], abbreviated[::-1], ["Jim Example", *names[1:]]):
        assert merged(fallback)["authors"] == names + [
            n for n in fallback if n not in names
        ]
    assert merged(abbreviated, "10.1109/other")["authors"] == names + [
        "J Example",
        "R Reader",
    ]


def test_ieee_ascii_byline_keeps_publisher_accents_without_merging_other_names():
    doi = "10.1109/example"
    names = ["Alberto Garcés-Jiménez", "José Antonio Example"]

    def merged(base):
        return _ieee_metadata._merge_ieee_metadata(
            {"doi": doi, "authors": base},
            {"doi": doi, "authors": [{"name": name} for name in names]},
            "https://ieeexplore.ieee.org/document/123/",
        )["authors"]

    plain = ["Alberto Garces-Jimenez", "Jose Antonio Example"]
    assert merged(plain) == names
    for other in (
        "Alberto Garcia-Jimenez",
        "Alberto Garcès-Jiménez",
        "Albert Garces-Jimenez",
    ):
        base = [other, plain[1]]
        assert merged(base) == names + base


def test_ieee_numbered_appendix_headings_stay_with_their_printed_titles():
    from paper_fetch.models.codec import article_from_payload, model_to_payload
    from tests.support.verification.source_audit import audit_source

    html = """<div id="article">
    <div class="section" id="sec1"><div class="header article-hdr">
    <div class="kicker">SECTION 1</div><h2>Main</h2></div><p>Main paragraph.</p></div>
    <h3>ACKNOWLEDGMENTS</h3><p>We thank our reviewers.</p>
    <h1>Appendix A Examples</h1>
    <div class="section" id="app1A"><h2><div class="header article-hdr">
    <div class="kicker">A.1.</div><h2>First</h2></div></h2><p>First text.</p></div>
    <div class="section" id="app1B"><h2><div class="header article-hdr">
    <div class="kicker">A.2.</div><h2>Second</h2></div></h2><p>Second text.</p></div>
    </div>"""
    raw = _raw_ieee_html_payload(
        doi="10.1109/example",
        article_number="123",
        html_text=html,
        source_url="https://ieeexplore.ieee.org/rest/document/123/",
    )
    client = IeeeClient(RecordingTransport({}), {})
    article = client.to_article_model(raw.content.merged_metadata, raw)
    restored = article_from_payload(model_to_payload(article))
    main, thanks, appendix, first, second = restored.sections[-5:]
    assert main.heading == "1. Main" and main.kind == "body"
    assert thanks.kind == appendix.kind == first.kind == second.kind == "back_matter"
    assert first.parent_id == second.parent_id == appendix.section_id
    assert first.heading == "A.1. First" and second.heading == "A.2. Second"
    output = restored.to_ai_markdown(max_tokens="full_text")
    for label in ("## 1. Main", "## A.1. First", "## A.2. Second"):
        assert output.count(label) == 1

    def issues():
        return {
            i["code"] for i in audit_source(raw.content, restored)["checks"]["issues"]
        }

    assert not issues()
    first.rich_heading, second.rich_heading = second.rich_heading, first.rich_heading
    assert "section_owner_mismatch" in issues()
    first.rich_heading, second.rich_heading = second.rich_heading, first.rich_heading
    second.rich_heading = second.rich_heading[1:]
    assert "inline_semantics_lost" in issues()
    restored.sections.remove(second)
    assert "block_missing" in issues()


@pytest.mark.parametrize(
    ("title", "prefix"),
    [("<h1>Glossary</h1>", "KeyMeaning"), ("", "AbbreviationExpansion")],
)
def test_ieee_table_prefix_stays_before_the_rows_without_invented_cells(title, prefix):
    from tests.support.verification.source_audit import audit_source

    html = f"""<div id="article"><table>{title}{prefix}
    <tr><td>AE</td><td>Autoencoder</td></tr></table></div>"""
    raw = _raw_ieee_html_payload(
        doi="10.1109/example",
        article_number="123",
        html_text=html,
        source_url="https://ieeexplore.ieee.org/rest/document/123/",
    )
    article = IeeeClient(RecordingTransport({}), {}).to_article_model(
        raw.content.merged_metadata, raw
    )
    section = article.sections[-1]
    leading, grid = section.segments
    assert section.heading == ("Glossary" if title else "")
    assert leading.source.node_path == grid.source.node_path
    output = article.to_ai_markdown(max_tokens="full_text")
    assert output.count(prefix) == 1 and output.index(prefix) < output.index("<table>")
    assert output.count("<td>") == 2
    if title:
        assert output.index("# Glossary") < output.index(prefix)

    def issues():
        return {
            i["code"] for i in audit_source(raw.content, article)["checks"]["issues"]
        }

    assert not issues()
    section.segments = (grid, leading)
    assert "inline_semantics_lost" in issues()
    section.segments = (grid,)
    assert "inline_semantics_lost" in issues()
    if title:
        section.source_selector = "#article"
        assert "section_owner_mismatch" in issues()


def test_ieee_explicit_table_header_remains_a_row():
    result = _ieee_html._extract_ieee_html(
        """<div id="article"><table><!--not a label--><tr><th>Key</th><th>Meaning</th></tr>
        <tr><td>AE</td><td>Autoencoder</td></tr></table></div>""",
        "https://ieeexplore.ieee.org/document/123/",
        metadata={},
    )
    assert "not a label" not in result.markdown_text
    assert (
        result.markdown_text.count("Key") == result.markdown_text.count("Meaning") == 1
    )
    assert result.markdown_text.splitlines()[0].split() == [
        "|",
        "Key",
        "|",
        "Meaning",
        "|",
    ]

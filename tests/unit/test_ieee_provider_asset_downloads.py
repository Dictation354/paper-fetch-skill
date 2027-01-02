from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pytest

from paper_fetch.extraction.html import assets as html_assets
from paper_fetch.http import RequestFailure
from paper_fetch.models.objects import ObjectRegistry
from paper_fetch.providers import (
    _ieee_asset_recovery,
)
from paper_fetch.providers.browser_runtime import html_page
from paper_fetch.providers.browser_workflow.asset_download import (
    BrowserAssetDownloadPlan,
    BrowserAssetRecoveryContext,
    run_browser_asset_download_attempt,
)
from paper_fetch.providers.ieee import IeeeClient
from paper_fetch.runtime import RuntimeContext
from tests.support._atypon_browser_workflow_provider_support import png_header
from tests.support._browser_workflow_deps import browser_workflow_deps
from tests.support._ieee_provider_support import (
    _dynamic_html_with_ieee_media_assets,
    _landing_html,
)
from tests.support._paper_fetch_support import RecordingTransport
from tests.support.transport import configure_stream_transport


class IeeeProviderAssetDownloadTests(unittest.TestCase):
    def test_ieee_clicked_supplement_overlays_tracking_query_on_original(self):
        url = "https://ieeexplore.ieee.org/ielx8/1/2/3/supp1.pdf"
        other = "https://ieeexplore.ieee.org/ielx8/1/2/4/supp1.pdf"
        extracted = [
            {
                "kind": "supplementary",
                "url": url,
                "source_href": url,
                "anchor_key": "#s1",
            },
            {"kind": "supplementary", "url": other, "anchor_key": "#s2"},
        ]
        registry = ObjectRegistry("10.1109/example", "ieee", url, "html", True)
        registry.declare(extracted)
        downloaded = [
            {
                **registry.asset_rows()[0],
                "download_url": url,
                "source_url": url + "?arnumber=3",
                "original_url": url + "?arnumber=3",
                "path": "/tmp/supp1.pdf",
                "downloaded_bytes": 123,
                "recovery_attempts": [{"stage": "page_click"}],
            }
        ]
        result = registry.for_article([], downloaded, [], "all").asset_rows()
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["path"], "/tmp/supp1.pdf")
        self.assertEqual(result[0]["source_href"], url)
        self.assertEqual(result[0]["source_url"], url + "?arnumber=3")
        self.assertNotIn("path", result[1])

    def test_ieee_reconciliation_overlays_large_recovery_on_one_logical_figure(
        self,
    ) -> None:
        small = (
            "https://ieeexplore.ieee.org/mediastore/IEEE/content/media/"
            "19/10764799/10772041/gu1-3509573-small.gif?token=small"
        )
        large = (
            "https://ieeexplore.ieee.org/mediastore/IEEE/content/media/"
            "19/10764799/10772041/gu1-3509573-large.gif?token=large"
        )
        extracted = [
            {
                "kind": "figure",
                "heading": "Fig. 1",
                "caption": "Original logical caption.",
                "anchor_key": "fig1",
                "url": large,
                "preview_url": small,
                "full_size_url": large,
            },
        ]
        registry = ObjectRegistry("10.1109/example", "ieee", large, "html", True)
        registry.declare(extracted)
        downloaded = [
            {
                **registry.asset_rows()[0],
                "heading": "Fig. 1",
                "source_url": small,
                "original_url": large,
                "download_url": small,
                "path": "/tmp/gu1-3509573-small.gif",
                "content_type": "image/gif",
                "width": 640,
                "height": 480,
                "download_tier": "preview",
                "downloaded_bytes": 4096,
                "preview_accepted": True,
                "browser_backend": "solverr",
                "final_fetcher": "solverr",
                "recovery_attempts": [
                    {"stage": "direct", "status": 403},
                    {"stage": "preview_fallback", "reason": "recovered"},
                ],
                "provenance": ["ieee_browser_recovery"],
                "asset_route": {
                    "host": "ieeexplore.ieee.org",
                    "route": "browser",
                    "probe": True,
                },
                "asset_timing": {
                    "candidate_resolution_ms": 1.25,
                    "browser_recovery_ms": 12.5,
                    "total_ms": 14.0,
                    "status": "downloaded",
                },
            }
        ]

        reconciled = registry.for_article([], downloaded, [], "body").asset_rows()

        self.assertEqual(len(reconciled), 1)
        figure = reconciled[0]
        self.assertEqual(figure["caption"], "Original logical caption.")
        self.assertEqual(figure["anchor_key"], "fig1")
        self.assertEqual(figure["path"], "/tmp/gu1-3509573-small.gif")
        self.assertEqual(figure["original_url"], large.split("?")[0])
        self.assertEqual(downloaded[0]["original_url"], large)
        self.assertTrue(figure["preview_accepted"])
        self.assertEqual(figure["browser_backend"], "solverr")
        self.assertEqual(figure["final_fetcher"], "solverr")
        self.assertEqual(figure["recovery_attempts"][0]["status"], 403)
        self.assertEqual(figure["asset_route"]["route"], "browser")
        self.assertEqual(figure["asset_timing"]["candidate_resolution_ms"], 1.25)
        self.assertEqual(figure["object_id"], downloaded[0]["object_id"])
        tiers = {
            rep.download_tier: rep.representation_id
            for rep in registry.objects[figure["object_id"]].representations
            if rep.role == "image"
        }
        self.assertEqual(set(tiers), {"preview", "full_size"})
        self.assertEqual(downloaded[0]["representation_id"], tiers["full_size"])
        self.assertEqual(figure["representation_id"], tiers["preview"])
        self.assertEqual(figure["download_url"], small.split("?")[0])

    def test_ieee_article_seed_waits_for_matching_article_dom(self) -> None:
        class Page:
            def __init__(self) -> None:
                self.polls = 0

            def title(self) -> str:
                return "IEEE article" if self.polls >= 2 else ""

            def content(self) -> str:
                if self.polls == 1:
                    return '<article id="article">10772041</article><div>Verify you are human</div>'
                if self.polls == 0:
                    return (
                        "<html><head><script src='https://example.token.awswaf.com/"
                        "challenge.js'></script></head><body>"
                        "<div id='challenge-container'></div>"
                        "<noscript>JavaScript is disabled. Verify you're not a robot."
                        "</noscript></body></html>"
                    )
                return (
                    '<html><body><article id="article">10772041</article></body></html>'
                )

            def evaluate(self, _script, article_number):
                # Matching article markup can appear before the challenge clears.
                return f'id="article">{article_number}' in self.content()

            def wait_for_timeout(self, _milliseconds: int) -> None:
                self.polls += 1

        class Context:
            pass

        page = Page()
        self.assertTrue(
            _ieee_asset_recovery._ieee_article_seed_page_is_ready(
                page,
                Context(),
                "https://ieeexplore.ieee.org/document/10772041/",
            )
        )
        self.assertEqual(page.polls, 2)

    def test_ieee_large_browser_recovery_fetches_only_original(self) -> None:
        preview_url = "https://ieeexplore.ieee.org/figure-small.png"
        large_url = "https://ieeexplore.ieee.org/figure-large.png"
        calls: list[str] = []

        class BrowserFetcher:
            browser_backend = "solverr"
            requires_caller_thread = True

            def __call__(self, url, _asset):
                calls.append(url)
                return {
                    "status_code": 200,
                    "headers": {"content-type": "image/png"},
                    "body": png_header(640, 480),
                    "url": url,
                    "dimensions": {"width": 640, "height": 480},
                }

            def failure_for(self, _url):
                return None

            def close(self):
                return None

        fetcher = _ieee_asset_recovery._IeeeArticleImageFetcher(
            _ieee_asset_recovery._MemoizedImageDocumentFetcher(BrowserFetcher())
        )
        transport = mock.Mock()
        configure_stream_transport(transport)
        transport.request.side_effect = RequestFailure(
            403,
            "forbidden",
            headers={"content-type": "text/html"},
            url=large_url,
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            result = html_assets.download_assets(
                html_assets.FIGURE_KIND,
                transport,
                article_id="10.1109/example",
                assets=[
                    {
                        "kind": "figure",
                        "heading": "Figure 1",
                        "url": preview_url,
                        "preview_url": preview_url,
                        "full_size_url": large_url,
                        "section": "body",
                    }
                ],
                output_dir=Path(tmpdir),
                user_agent="test-agent",
                asset_profile="body",
                options=html_assets.AssetDownloadOptions(
                    candidate_builder=lambda *_args, **_kwargs: [large_url],
                    document_fetcher=fetcher,
                    fetch_policy="direct_then_browser",
                ),
            )

        self.assertEqual(calls, [large_url])
        self.assertEqual(result["asset_failures"], [])
        self.assertEqual(len(result["assets"]), 1)
        self.assertEqual(result["assets"][0]["download_tier"], "full_size")
        self.assertEqual(
            [attempt["stage"] for attempt in result["assets"][0]["recovery_attempts"]],
            ["direct", "browser"],
        )

    def test_ieee_preview_http_failure_recovers_with_full_trace(
        self,
    ) -> None:
        preview_url = "https://ieeexplore.ieee.org/figure-small.png"
        large_url = "https://ieeexplore.ieee.org/figure-large.png"
        calls: list[str] = []

        class BrowserFetcher:
            browser_backend = "solverr"
            requires_caller_thread = True

            def __call__(self, url, _asset):
                calls.append(url)
                if url == large_url:
                    return None
                return {
                    "status_code": 200,
                    "headers": {"content-type": "image/png"},
                    "body": png_header(640, 480),
                    "url": url,
                    "dimensions": {"width": 640, "height": 480},
                }

            def failure_for(self, url):
                if url != large_url:
                    return None
                return {
                    "source_url": url,
                    "status": 403,
                    "content_type": "text/html",
                    "reason": "image_fetch_error",
                }

            def close(self):
                return None

        image_fetcher = _ieee_asset_recovery._IeeeArticleImageFetcher(
            _ieee_asset_recovery._MemoizedImageDocumentFetcher(BrowserFetcher())
        )
        transport = mock.Mock()
        configure_stream_transport(transport)
        transport.request.side_effect = RequestFailure(
            403,
            "forbidden",
            headers={"content-type": "text/html"},
            url=large_url,
        )
        asset = {
            "kind": "figure",
            "heading": "Figure 1",
            "url": preview_url,
            "object_id": "obj_1",
            "representation_id": "rep_1",
            "preview_url": preview_url,
            "full_size_url": large_url,
            "section": "body",
        }
        recovery = BrowserAssetRecoveryContext(
            transport=transport,
            runtime=mock.Mock(backend="solverr", headless=True),
            provider="ieee",
            user_agent="test-agent",
            browser_context_seed={},
            active_seed_urls=["https://ieeexplore.ieee.org/document/123/"],
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            plan = BrowserAssetDownloadPlan(
                article_id="10.1109/example",
                output_dir=Path(tmpdir),
                asset_profile="body",
                body_assets=[asset],
                supplementary_assets=[],
                candidate_builder=lambda *_args, **_kwargs: [
                    large_url,
                    preview_url,
                ],
            )
            result = run_browser_asset_download_attempt(
                plan,
                recovery,
                deps=browser_workflow_deps(
                    image_fetcher_factory=mock.Mock(return_value=image_fetcher),
                ),
            )

        self.assertEqual(
            [call.args[1] for call in transport.request.call_args_list],
            [large_url, preview_url],
        )
        self.assertEqual(calls, [large_url, preview_url])
        self.assertEqual(result["asset_failures"], [])
        self.assertEqual(len(result["assets"]), 1)
        downloaded = result["assets"][0]
        self.assertEqual(downloaded["download_tier"], "preview")
        self.assertEqual(downloaded["browser_backend"], "solverr")
        self.assertEqual(downloaded["final_fetcher"], "solverr")
        self.assertEqual(
            [attempt["stage"] for attempt in downloaded["recovery_attempts"]],
            ["direct", "browser", "direct", "browser", "preview_fallback"],
        )
        self.assertEqual(downloaded["recovery_attempts"][0]["status"], 403)
        self.assertEqual(downloaded["recovery_attempts"][1]["status"], 403)

    def test_ieee_article_seed_rejects_challenge_even_with_article_dom(self) -> None:
        page = mock.Mock()
        page.title.return_value = "Just a moment..."
        page.content.return_value = (
            '<html><body><article id="article">10772041</article>'
            "Checking your browser before accessing IEEE Xplore.</body></html>"
        )
        page.locator.return_value.count.return_value = 1
        page.evaluate.return_value = False

        self.assertFalse(
            _ieee_asset_recovery._ieee_article_seed_page_is_ready(
                page,
                mock.Mock(),
                "https://ieeexplore.ieee.org/document/10772041/",
            )
        )

    def test_ieee_download_related_assets_body_profile_passes_figure_table_and_formula(
        self,
    ) -> None:
        doi = "10.1109/ACCESS.2024.3352924"
        article_number = "10388355"
        landing_url = f"https://ieeexplore.ieee.org/document/{article_number}/"
        rest_url = f"https://ieeexplore.ieee.org/rest/document/{article_number}/?logAccess=true"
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
                    "body": _dynamic_html_with_ieee_media_assets(article_number),
                    "url": rest_url,
                },
            }
        )
        client = IeeeClient(transport, {})
        raw_payload = client.fetch_raw_fulltext(
            doi, {"doi": doi, "landing_page_url": landing_url}
        )
        assert raw_payload.content is not None
        raw_payload.content.extracted_assets.append(
            {
                "kind": "formula",
                "heading": "Formula 1",
                "url": f"https://ieeexplore.ieee.org/mediastore/IEEE/content/media/{article_number}/{article_number}-formula-1.gif",
                "section": "body",
            }
        )
        raw_payload.content.merged_metadata["landing_page_url"] = (
            f"https://doi.org/{doi}"
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch(
                "paper_fetch.extraction.html.assets.download_assets",
                return_value={"assets": [], "asset_failures": []},
            ) as mocked_download:
                result = client.download_related_assets(
                    doi,
                    {"doi": doi, "landing_page_url": landing_url},
                    raw_payload,
                    Path(tmpdir),
                    asset_profile="body",
                )

        self.assertEqual(result, {"assets": [], "asset_failures": []})
        self.assertEqual(mocked_download.call_count, 1)
        self.assertIs(
            mocked_download.call_args.args[0],
            html_assets.FIGURE_KIND,
        )
        self.assertEqual(
            mocked_download.call_args.kwargs["options"].headers["Referer"],
            landing_url,
        )
        passed_assets = list(mocked_download.call_args.kwargs["assets"])
        self.assertEqual(
            [item["kind"] for item in passed_assets],
            ["figure", "table", "formula"],
        )
        self.assertTrue(all(item["section"] == "body" for item in passed_assets))
        self.assertNotIn("supplementary", {item.get("kind") for item in passed_assets})

    def test_ieee_download_related_assets_all_profile_downloads_supplementary_files(
        self,
    ) -> None:
        doi = "10.1109/ACCESS.2024.3352924"
        article_number = "10388355"
        landing_url = f"https://ieeexplore.ieee.org/document/{article_number}/"
        rest_url = f"https://ieeexplore.ieee.org/rest/document/{article_number}/?logAccess=true"
        figure_large_url = f"https://ieeexplore.ieee.org/mediastore/IEEE/content/media/{article_number}/{article_number}-fig-1-large.gif"
        table_large_url = f"https://ieeexplore.ieee.org/mediastore/IEEE/content/media/{article_number}/{article_number}-table-1-large.gif"
        supplementary_pdf_url = (
            "https://ieeexplore.ieee.org/documents/supplementary.pdf"
        )
        supplementary_mp4_url = "https://ieeexplore.ieee.org/documents/multimedia.mp4"
        gif_payload = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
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
                    "body": _dynamic_html_with_ieee_media_assets(article_number),
                    "url": rest_url,
                },
                ("GET", figure_large_url): {
                    "status_code": 200,
                    "headers": {"content-type": "image/gif"},
                    "body": gif_payload,
                    "url": figure_large_url,
                },
                ("GET", table_large_url): {
                    "status_code": 200,
                    "headers": {"content-type": "image/gif"},
                    "body": gif_payload,
                    "url": table_large_url,
                },
                ("GET", supplementary_pdf_url): {
                    "status_code": 200,
                    "headers": {"content-type": "application/pdf"},
                    "body": b"%PDF-1.7 supplementary",
                    "url": supplementary_pdf_url,
                },
                ("GET", supplementary_mp4_url): {
                    "status_code": 200,
                    "headers": {"content-type": "video/mp4"},
                    "body": b"\x00\x00\x00\x18ftypmp42supplementary-video",
                    "url": supplementary_mp4_url,
                },
            }
        )
        client = IeeeClient(transport, {})
        raw_payload = client.fetch_raw_fulltext(
            doi, {"doi": doi, "landing_page_url": landing_url}
        )
        self.assertEqual(
            raw_payload.content.markdown_text.count(
                f"{article_number}-fig-1-large.gif"
            ),
            1,
        )
        self.assertNotIn(
            f"{article_number}-fig-1-small.gif",
            raw_payload.content.markdown_text,
        )

        def opener_requester(opener, url, **kwargs):
            del opener
            headers = kwargs["headers"]
            self.assertEqual(headers["User-Agent"], client.user_agent)
            if url in {figure_large_url, table_large_url}:
                return {
                    "status_code": 200,
                    "headers": {"content-type": "image/gif"},
                    "body": gif_payload,
                    "url": url,
                }
            self.assertEqual(headers["Referer"], landing_url)
            if url == supplementary_pdf_url:
                return {
                    "status_code": 200,
                    "headers": {"content-type": "application/pdf"},
                    "body": b"%PDF-1.7 supplementary",
                    "url": url,
                }
            if url == supplementary_mp4_url:
                return {
                    "status_code": 200,
                    "headers": {"content-type": "video/mp4"},
                    "body": b"\x00\x00\x00\x18ftypmp42supplementary-video",
                    "url": url,
                }
            raise AssertionError(f"Unexpected supplementary request: {url}")

        with (
            tempfile.TemporaryDirectory() as tmpdir,
            mock.patch(
                "paper_fetch.providers.browser_workflow.fetchers.file.capture_browser_attachment",
                side_effect=lambda _fetcher, url, _asset, **_: transport.responses[
                    ("GET", url)
                ],
            ),
            mock.patch(
                "paper_fetch.providers.browser_workflow.fetchers.file._SharedBrowserFileDocumentFetcher._ensure_context",
                return_value=mock.Mock(),
            ),
        ):
            result = client.download_related_assets(
                doi,
                {"doi": doi, "landing_page_url": landing_url},
                raw_payload,
                Path(tmpdir),
                asset_profile="all",
            )
            downloaded_paths_exist = all(
                Path(item["path"]).is_file() for item in result["assets"]
            )

        self.assertEqual(result["asset_failures"], [])
        self.assertEqual(
            [item["kind"] for item in result["assets"]],
            ["figure", "table", "supplementary", "supplementary"],
        )
        self.assertEqual(result["assets"][2]["section"], "supplementary")
        self.assertEqual(result["assets"][2]["download_tier"], "supplementary_file")
        self.assertEqual(result["assets"][2]["content_type"], "application/pdf")
        self.assertEqual(result["assets"][3]["download_tier"], "supplementary_file")
        self.assertEqual(result["assets"][3]["content_type"], "video/mp4")
        self.assertTrue(downloaded_paths_exist)

    def test_ieee_download_related_assets_downloads_mediastore_gifs_without_support_icon_failure(
        self,
    ) -> None:
        """asset-download-contract: provider=ieee"""

        doi = "10.1109/ACCESS.2024.3352924"
        article_number = "10388355"
        landing_url = f"https://ieeexplore.ieee.org/document/{article_number}/"
        rest_url = f"https://ieeexplore.ieee.org/rest/document/{article_number}/?logAccess=true"
        figure_large_url = f"https://ieeexplore.ieee.org/mediastore/IEEE/content/media/{article_number}/{article_number}-fig-1-large.gif"
        table_large_url = f"https://ieeexplore.ieee.org/mediastore/IEEE/content/media/{article_number}/{article_number}-table-1-large.gif"
        gif_payload = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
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
                    "body": _dynamic_html_with_ieee_media_assets(article_number),
                    "url": rest_url,
                },
                ("GET", figure_large_url): {
                    "status_code": 200,
                    "headers": {"content-type": "image/gif"},
                    "body": gif_payload,
                    "url": figure_large_url,
                },
                ("GET", table_large_url): {
                    "status_code": 200,
                    "headers": {"content-type": "image/gif"},
                    "body": gif_payload,
                    "url": table_large_url,
                },
            }
        )
        client = IeeeClient(transport, {})
        raw_payload = client.fetch_raw_fulltext(
            doi, {"doi": doi, "landing_page_url": landing_url}
        )

        def opener_requester(opener, url, **kwargs):
            del opener, kwargs
            if url in {figure_large_url, table_large_url}:
                return {
                    "status_code": 200,
                    "headers": {"content-type": "image/gif"},
                    "body": gif_payload,
                    "url": url,
                }
            raise AssertionError(f"Unexpected asset request: {url}")

        with tempfile.TemporaryDirectory() as tmpdir:
            result = client.download_related_assets(
                doi,
                {"doi": doi, "landing_page_url": landing_url},
                raw_payload,
                Path(tmpdir),
                asset_profile="body",
                context=RuntimeContext(
                    env={"PAPER_FETCH_ASSET_DOWNLOAD_CONCURRENCY": "1"}
                ),
            )
            self.assertTrue(
                all(Path(item["path"]).is_file() for item in result["assets"])
            )

        self.assertEqual(result["asset_failures"], [])
        self.assertEqual(len(result["assets"]), 2)
        self.assertEqual(
            {item["kind"] for item in result["assets"]}, {"figure", "table"}
        )
        self.assertTrue(
            all(item["download_tier"] == "full_size" for item in result["assets"])
        )
        self.assertFalse(
            any(
                "/assets/img/icon.support.gif" in str(call["url"])
                for call in transport.calls
            )
        )
        article = client.to_article_model(
            {"doi": doi},
            raw_payload,
            downloaded_assets=result["assets"],
            asset_failures=result["asset_failures"],
        )
        body_article_assets = [
            asset for asset in article.assets if asset.kind in {"figure", "table"}
        ]
        self.assertEqual(len(body_article_assets), 2)
        self.assertTrue(all(asset.path for asset in body_article_assets))
        self.assertTrue(
            all(asset.download_tier == "full_size" for asset in body_article_assets)
        )

    @mock.patch.object(
        html_page,
        "open_browser_context",
        side_effect=RuntimeError("Mock browser unavailable"),
    )
    def test_ieee_supplementary_download_failure_does_not_discard_body_assets(
        self,
        _browser,
    ) -> None:
        doi = "10.1109/ACCESS.2024.3352924"
        article_number = "10388355"
        landing_url = f"https://ieeexplore.ieee.org/document/{article_number}/"
        rest_url = f"https://ieeexplore.ieee.org/rest/document/{article_number}/?logAccess=true"
        figure_large_url = f"https://ieeexplore.ieee.org/mediastore/IEEE/content/media/{article_number}/{article_number}-fig-1-large.gif"
        table_large_url = f"https://ieeexplore.ieee.org/mediastore/IEEE/content/media/{article_number}/{article_number}-table-1-large.gif"
        supplementary_pdf_url = (
            "https://ieeexplore.ieee.org/documents/supplementary.pdf"
        )
        supplementary_mp4_url = "https://ieeexplore.ieee.org/documents/multimedia.mp4"
        gif_payload = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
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
                    "body": _dynamic_html_with_ieee_media_assets(article_number),
                    "url": rest_url,
                },
                ("GET", figure_large_url): {
                    "status_code": 200,
                    "headers": {"content-type": "image/gif"},
                    "body": gif_payload,
                    "url": figure_large_url,
                },
                ("GET", table_large_url): {
                    "status_code": 200,
                    "headers": {"content-type": "image/gif"},
                    "body": gif_payload,
                    "url": table_large_url,
                },
                ("GET", supplementary_pdf_url): RequestFailure(
                    403,
                    "HTTP 403 for IEEE supplementary PDF",
                    body=b"<html>Access denied</html>",
                    headers={"content-type": "text/html; charset=utf-8"},
                    url=supplementary_pdf_url,
                ),
                ("GET", supplementary_mp4_url): RequestFailure(
                    403,
                    "HTTP 403 for IEEE supplementary video",
                    body=b"<html>Access denied</html>",
                    headers={"content-type": "text/html; charset=utf-8"},
                    url=supplementary_mp4_url,
                ),
            }
        )
        client = IeeeClient(transport, {})
        raw_payload = client.fetch_raw_fulltext(
            doi, {"doi": doi, "landing_page_url": landing_url}
        )

        challenge_html = {
            "status_code": 403,
            "headers": {"content-type": "text/html; charset=utf-8"},
            "body": (
                b"<html><head><title>Access denied</title></head>"
                b"<body>Please sign in to download this file.</body></html>"
            ),
            "url": "https://ieeexplore.ieee.org/documents/supplementary.pdf",
        }

        def opener_requester(opener, url, **kwargs):
            del opener, kwargs
            if url in {figure_large_url, table_large_url}:
                return {
                    "status_code": 200,
                    "headers": {"content-type": "image/gif"},
                    "body": gif_payload,
                    "url": url,
                }
            return {**challenge_html, "url": url}

        runtime_context = RuntimeContext(
            env={"PAPER_FETCH_ASSET_DOWNLOAD_CONCURRENCY": "1"}
        )
        runtime_context.new_browser_context_for_runtime_config = mock.Mock(
            side_effect=RuntimeError("browser unavailable in unit test")
        )
        self.addCleanup(runtime_context.close)
        with tempfile.TemporaryDirectory() as tmpdir:
            result = client.download_related_assets(
                doi,
                {"doi": doi, "landing_page_url": landing_url},
                raw_payload,
                Path(tmpdir),
                asset_profile="all",
                context=runtime_context,
            )

        self.assertEqual(
            [item["kind"] for item in result["assets"]], ["figure", "table"]
        )
        self.assertEqual(len(result["asset_failures"]), 2)
        self.assertTrue(
            all(item["kind"] == "supplementary" for item in result["asset_failures"])
        )
        self.assertTrue(all(item["reason"] for item in result["asset_failures"]))
        self.assertTrue(
            all(
                item["reason"] == "browser_context_error"
                and item["error_type"] == "RuntimeError"
                for item in result["asset_failures"]
            )
        )
        self.assertTrue(
            all("content_type" not in item for item in result["asset_failures"])
        )
        self.assertFalse(
            any(
                "/assets/img/icon.support.gif" in json.dumps(item)
                for item in result["asset_failures"]
            )
        )
        article = client.to_article_model(
            {"doi": doi},
            raw_payload,
            downloaded_assets=result["assets"],
            asset_failures=result["asset_failures"],
        )
        self.assertEqual(len(article.quality.asset_failures), 2)


class IeeeArticleOriginalTests(unittest.TestCase):
    def test_article_links_recover_figures_and_tables_without_reloading_seed(self):
        page = mock.MagicMock()
        context = mock.MagicMock()
        session = _ieee_asset_recovery._SharedBrowserPageSession(
            preserve_seed_page=True
        )
        session.bind(manager=None, context=context, page=page)
        wrapped = mock.Mock(browser_backend="solverr", requires_caller_thread=True)
        fetcher = _ieee_asset_recovery._IeeeArticleImageFetcher(wrapped, session)
        original = "https://ieeexplore.ieee.org/mediastore/fig-large.gif"
        preview = original.replace("large", "small")
        for figure in (True, False, True):
            with self.subTest(figure=figure):
                page.locator.return_value.evaluate_all.return_value = [
                    {
                        "url": original,
                        "href": "/mediastore/fig-large.gif",
                        "figure": figure,
                    }
                ]
                session.mark_navigation()
                response = mock.Mock(url=original, status=200)
                response.all_headers.return_value = {"content-type": "image/png"}
                response.body.return_value = png_header(820, 219)
                response.request.resource_type = "image" if figure else "document"
                context.expect_event.return_value.__enter__.return_value.value = (
                    response
                )
                result = fetcher(original, {"url": preview})
                self.assertEqual(result["body"], response.body.return_value)
                predicate = context.expect_event.call_args.kwargs["predicate"]
                self.assertTrue(predicate(response))
                self.assertFalse(predicate(mock.Mock(url=original + "other")))
        wrapped.assert_not_called()
        page.goto.assert_not_called()
        page.expect_popup.return_value.__enter__.return_value.value.close.assert_called_once()
        self.assertTrue(session.preserve_seed_page)

    def test_missing_entry_and_invalid_original_keep_fallback_and_diagnostics(self):
        for entry, body in (
            (None, b""),
            ({"href": "/large.gif", "figure": True}, b"<html>Error</html>"),
            ({"href": "/large.gif", "figure": False}, None),
        ):
            with self.subTest(entry=entry):
                page = mock.MagicMock()
                context = mock.MagicMock()
                session = _ieee_asset_recovery._SharedBrowserPageSession(
                    preserve_seed_page=True
                )
                session.bind(manager=None, context=context, page=page)
                page.locator.return_value.evaluate_all.return_value = (
                    [{**entry, "url": "https://ieeexplore.ieee.org/large.gif"}]
                    if entry
                    else []
                )
                response = mock.Mock(
                    url="https://ieeexplore.ieee.org/large.gif", status=200
                )
                response.all_headers.return_value = {"content-type": "image/gif"}
                response.body.return_value = body
                if body is None:
                    response.body.side_effect = TimeoutError("original response failed")
                context.expect_event.return_value.__enter__.return_value.value = (
                    response
                )
                wrapped = mock.Mock(
                    return_value=None,
                    browser_backend="solverr",
                    requires_caller_thread=True,
                )
                wrapped.failure_for.return_value = {"reason": "non_image_response"}
                fetcher = _ieee_asset_recovery._IeeeArticleImageFetcher(
                    wrapped, session
                )
                self.assertIsNone(
                    fetcher(
                        response.url, {"url": "https://ieeexplore.ieee.org/small.gif"}
                    )
                )
                wrapped.assert_called_with(
                    response.url, {"url": "https://ieeexplore.ieee.org/small.gif"}
                )
                self.assertEqual(
                    fetcher.failure_for(response.url)["recovery_attempts"][0]["stage"],
                    "article_original",
                )
                page.goto.assert_not_called()
                if entry and not entry["figure"]:
                    page.expect_popup.return_value.__enter__.return_value.value.close.assert_called_once()


pytestmark = pytest.mark.usefixtures("service_side_policies")

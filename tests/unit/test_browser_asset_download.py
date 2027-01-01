from __future__ import annotations

import base64
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, mock

import pytest

from paper_fetch.extraction.html.assets import (
    FIGURE_KIND,
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    browser_asset_recovery_allowed,
    download_assets,
)
from paper_fetch.http import RequestCancelledError, RequestFailure
from paper_fetch.providers.browser_runtime.types import (
    BrowserRuntimeConfig,
    BrowserWarmResult,
)
from paper_fetch.providers.browser_workflow import assets as browser_workflow_assets
from paper_fetch.providers.browser_workflow.asset_download import (
    BrowserAssetDownloadPlan,
    BrowserAssetRecoveryContext,
    plan_browser_asset_download,
    retry_failed_browser_assets,
    run_browser_asset_download_attempt,
)
from paper_fetch.providers.browser_workflow.fetchers import (
    image as browser_image_fetcher,
)
from paper_fetch.runtime import RuntimeContext
from tests.support._atypon_browser_workflow_provider_support import png_header
from tests.support._browser_workflow_deps import browser_workflow_deps
from tests.support.transport import configure_stream_transport


class BrowserWorkflowAssetDownloadTests(TestCase):
    def test_cancellation_supports_runtime_owner_and_cancel_check_protocol(
        self,
    ) -> None:
        plan = BrowserAssetDownloadPlan(
            article_id="10.5555/example",
            output_dir=Path("/tmp/browser-assets"),
            asset_profile="none",
            body_assets=[],
            supplementary_assets=[],
        )
        with RuntimeContext(env={}) as context:
            context.fence_commits()
            runtime_contexts = (
                context,
                SimpleNamespace(cancel_check=lambda: True),
            )
            for runtime_context in runtime_contexts:
                with self.subTest(runtime_context=type(runtime_context).__name__):
                    recovery = BrowserAssetRecoveryContext(
                        transport=object(),
                        runtime=None,
                        provider="science",
                        user_agent="test-agent",
                        browser_context_seed={},
                        active_seed_urls=[],
                        runtime_context=runtime_context,
                    )
                    with self.assertRaises(RequestCancelledError):
                        run_browser_asset_download_attempt(
                            plan,
                            recovery,
                            deps=browser_workflow_deps(
                                image_fetcher_factory=mock.Mock(),
                                file_fetcher_factory=mock.Mock(),
                            ),
                        )

    def test_direct_then_browser_uses_direct_success_without_browser(self) -> None:
        url = "https://example.test/figure.png"
        transport = mock.Mock()
        configure_stream_transport(transport)
        transport.request.return_value = {
            "status_code": 200,
            "headers": {"content-type": "image/png"},
            "body": png_header(640, 480),
            "url": url,
        }
        browser_fetcher = mock.Mock()

        with tempfile.TemporaryDirectory() as tmpdir:
            result = download_assets(
                FIGURE_KIND,
                transport,
                article_id="10.1109/example",
                assets=[{"kind": "figure", "url": url, "heading": "Figure 1"}],
                output_dir=Path(tmpdir),
                user_agent="test-agent",
                asset_profile="body",
                options=AssetDownloadOptions(
                    document_fetcher=browser_fetcher,
                    fetch_policy="direct_then_browser",
                ),
            )

        self.assertEqual(len(result["assets"]), 1)
        self.assertEqual(result["asset_failures"], [])
        self.assertEqual(result["assets"][0]["final_fetcher"], "direct_http")
        transport.request.assert_called_once()
        browser_fetcher.assert_not_called()

    def test_acs_and_aip_direct_asset_probe_use_twenty_second_zero_retry_policy(
        self,
    ) -> None:
        for provider in ("acs", "aip"):
            with self.subTest(provider=provider):
                url = f"https://assets.example.test/{provider}-figure.png"
                transport = mock.Mock()
                configure_stream_transport(transport)
                transport.request.return_value = {
                    "status_code": 200,
                    "headers": {"content-type": "image/png"},
                    "body": png_header(640, 480),
                    "url": url,
                }

                with tempfile.TemporaryDirectory() as tmpdir:
                    result = download_assets(
                        FIGURE_KIND,
                        transport,
                        article_id=f"10.1000/{provider}",
                        assets=[{"kind": "figure", "url": url, "heading": "Figure 1"}],
                        output_dir=Path(tmpdir),
                        user_agent="test-agent",
                        asset_profile="body",
                        options=AssetDownloadOptions(
                            document_fetcher=mock.Mock(),
                            fetch_policy="direct_then_browser",
                            provider_name=provider,
                        ),
                    )

                self.assertEqual(result["asset_failures"], [])
                request = transport.request.call_args.kwargs
                policy = request["request_policy"]
                self.assertEqual(policy.timeout_seconds, 20)
                self.assertEqual(policy.transient_retries, 0)

    def test_direct_then_browser_recovers_401_403_and_html_challenge(self) -> None:
        url = "https://example.test/figure.png"
        for direct_response in (
            RequestFailure(
                401,
                "unauthorized",
                headers={"content-type": "text/html"},
                url=url,
            ),
            RequestFailure(
                403,
                "forbidden",
                headers={"content-type": "text/html"},
                url=url,
            ),
            {
                "status_code": 200,
                "headers": {"content-type": "text/html"},
                "body": b"<html><title>Access denied</title></html>",
                "url": url,
            },
        ):
            with self.subTest(direct_response=type(direct_response).__name__):
                transport = mock.Mock()
                configure_stream_transport(transport)
                if isinstance(direct_response, Exception):
                    transport.request.side_effect = direct_response
                else:
                    transport.request.return_value = direct_response
                browser_fetcher = mock.Mock(
                    return_value={
                        "status_code": 200,
                        "headers": {"content-type": "image/png"},
                        "body": png_header(640, 480),
                        "url": url,
                    }
                )
                browser_fetcher.browser_backend = "scrapling"

                with tempfile.TemporaryDirectory() as tmpdir:
                    result = download_assets(
                        FIGURE_KIND,
                        transport,
                        article_id="10.1109/example",
                        assets=[{"kind": "figure", "url": url, "heading": "Figure 1"}],
                        output_dir=Path(tmpdir),
                        user_agent="test-agent",
                        asset_profile="body",
                        options=AssetDownloadOptions(
                            document_fetcher=browser_fetcher,
                            fetch_policy="direct_then_browser",
                        ),
                    )

                self.assertEqual(len(result["assets"]), 1)
                self.assertEqual(result["asset_failures"], [])
                self.assertEqual(
                    [
                        attempt["stage"]
                        for attempt in result["assets"][0]["recovery_attempts"]
                    ],
                    ["direct", "browser"],
                )
                self.assertEqual(result["assets"][0]["browser_backend"], "scrapling")
                self.assertEqual(result["assets"][0]["final_fetcher"], "scrapling")
                transport.request.assert_called_once()
                browser_fetcher.assert_called_once()

    def test_browser_recovery_circuit_is_host_scoped_concurrent_and_article_local(
        self,
    ) -> None:
        blocked_host = "https://cdn.example.test"
        direct_host = "https://public.example.test"
        transport = mock.Mock()
        configure_stream_transport(transport)
        direct_urls: list[str] = []
        direct_lock = threading.Lock()

        def direct_request(_method, url, **_kwargs):
            with direct_lock:
                direct_urls.append(url)
            if url.startswith(blocked_host):
                raise RequestFailure(
                    403,
                    "forbidden",
                    headers={"content-type": "text/html"},
                    url=url,
                )
            return {
                "status_code": 200,
                "headers": {"content-type": "image/png"},
                "body": png_header(800, 600),
                "url": url,
            }

        transport.request.side_effect = direct_request

        def browser_request(url, _asset):
            return {
                "status_code": 200,
                "headers": {"content-type": "image/png"},
                "body": png_header(1600, 1200),
                "url": url,
            }

        browser_fetcher = mock.Mock(side_effect=browser_request)
        browser_fetcher.browser_backend = "scrapling"
        context = RuntimeContext()

        def fetch(article_id: str, names: list[str]):
            return download_assets(
                FIGURE_KIND,
                transport,
                article_id=article_id,
                assets=[
                    {
                        "kind": "figure",
                        "heading": f"Figure {index}",
                        "url": name,
                    }
                    for index, name in enumerate(names, start=1)
                ],
                output_dir=Path(tmpdir),
                user_agent="test-agent",
                asset_profile="body",
                options=AssetDownloadOptions(
                    candidate_builder=lambda *_args, **kwargs: [kwargs["asset"]["url"]],
                    document_fetcher=browser_fetcher,
                    asset_download_concurrency=3,
                    fetch_policy="direct_then_browser",
                    provider_name="mdpi",
                    runtime_context=context,
                ),
            )

        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                first = fetch(
                    "paper-1",
                    [
                        f"{blocked_host}/one.png",
                        f"{blocked_host}/two.png",
                        f"{direct_host}/three.png",
                    ],
                )
                same_article = fetch("paper-1", [f"{blocked_host}/four.png"])
                other_article = fetch("paper-2", [f"{blocked_host}/five.png"])
        finally:
            context.close()

        self.assertEqual(first["asset_failures"], [])
        self.assertEqual(same_article["asset_failures"], [])
        self.assertEqual(other_article["asset_failures"], [])
        blocked_direct_urls = [
            url for url in direct_urls if url.startswith(blocked_host)
        ]
        self.assertEqual(len(blocked_direct_urls), 2)
        self.assertEqual(
            [url for url in direct_urls if url.startswith(direct_host)],
            [f"{direct_host}/three.png"],
        )
        self.assertEqual(browser_fetcher.call_count, 4)
        blocked_routes = [
            asset["asset_route"]
            for asset in first["assets"]
            if asset["download_url"].startswith(blocked_host)
        ]
        self.assertEqual({route["route"] for route in blocked_routes}, {"browser"})
        self.assertEqual(sum(bool(route["probe"]) for route in blocked_routes), 1)
        direct_asset = next(
            asset
            for asset in first["assets"]
            if asset["download_url"].startswith(direct_host)
        )
        self.assertEqual(direct_asset["asset_route"]["route"], "direct")
        self.assertGreaterEqual(
            direct_asset["asset_timing"]["candidate_resolution_ms"], 0
        )

    def test_direct_then_browser_does_not_recover_404_410_or_429(self) -> None:
        for status in (404, 410, 429):
            with self.subTest(status=status):
                url = f"https://example.test/figure-{status}.png"
                transport = mock.Mock()
                configure_stream_transport(transport)
                transport.request.side_effect = RequestFailure(
                    status,
                    f"HTTP {status}",
                    headers={"content-type": "text/html"},
                    url=url,
                )
                browser_fetcher = mock.Mock()

                with tempfile.TemporaryDirectory() as tmpdir:
                    result = download_assets(
                        FIGURE_KIND,
                        transport,
                        article_id="10.1109/example",
                        assets=[{"kind": "figure", "url": url, "heading": "Figure 1"}],
                        output_dir=Path(tmpdir),
                        user_agent="test-agent",
                        asset_profile="body",
                        options=AssetDownloadOptions(
                            document_fetcher=browser_fetcher,
                            fetch_policy="direct_then_browser",
                        ),
                    )

                self.assertEqual(result["assets"], [])
                self.assertEqual(len(result["asset_failures"]), 1)
                browser_fetcher.assert_not_called()

    def test_direct_then_browser_does_not_recover_invalid_scheme(self) -> None:
        browser_fetcher = mock.Mock()

        with tempfile.TemporaryDirectory() as tmpdir:
            result = download_assets(
                FIGURE_KIND,
                mock.Mock(),
                article_id="10.1109/example",
                assets=[
                    {
                        "kind": "figure",
                        "url": "file:///tmp/not-an-http-asset.png",
                        "heading": "Figure 1",
                    }
                ],
                output_dir=Path(tmpdir),
                user_agent="test-agent",
                asset_profile="body",
                options=AssetDownloadOptions(
                    document_fetcher=browser_fetcher,
                    fetch_policy="direct_then_browser",
                ),
            )

        self.assertEqual(result["assets"], [])
        self.assertEqual(len(result["asset_failures"]), 1)
        browser_fetcher.assert_not_called()

    def test_direct_then_browser_falls_back_to_direct_preview_after_browser_failure(
        self,
    ) -> None:
        full_url = "https://example.test/figure-large.png"
        preview_url = "https://example.test/figure-preview.png"
        transport = mock.Mock()
        configure_stream_transport(transport)

        def direct_request(_method, url, **_kwargs):
            if url == full_url:
                raise RequestFailure(
                    403,
                    "forbidden",
                    headers={"content-type": "text/html"},
                    url=url,
                )
            self.assertEqual(url, preview_url)
            return {
                "status_code": 200,
                "headers": {"content-type": "image/png"},
                "body": png_header(320, 240),
                "url": url,
            }

        transport.request.side_effect = direct_request
        browser_fetcher = mock.Mock(return_value=None)

        with tempfile.TemporaryDirectory() as tmpdir:
            result = download_assets(
                FIGURE_KIND,
                transport,
                article_id="10.1109/example",
                assets=[
                    {
                        "kind": "figure",
                        "url": preview_url,
                        "full_size_url": full_url,
                        "preview_url": preview_url,
                        "heading": "Figure 1",
                    }
                ],
                output_dir=Path(tmpdir),
                user_agent="test-agent",
                asset_profile="body",
                options=AssetDownloadOptions(
                    candidate_builder=lambda *_args, **_kwargs: [
                        full_url,
                        preview_url,
                    ],
                    document_fetcher=browser_fetcher,
                    fetch_policy="direct_then_browser",
                ),
            )

        self.assertEqual(result["asset_failures"], [])
        self.assertEqual(result["assets"][0]["download_tier"], "preview")
        self.assertEqual(result["assets"][0]["final_fetcher"], "direct_http")
        self.assertIn(
            "official_full_size_access_restricted",
            result["assets"][0]["provenance"],
        )
        browser_fetcher.assert_called_once_with(full_url, mock.ANY)

    def test_direct_then_browser_uses_file_fetcher_for_supplementary(self) -> None:
        url = "https://example.test/supplement.mp4"
        transport = mock.Mock()
        configure_stream_transport(transport)
        transport.request.side_effect = RequestFailure(
            403,
            "forbidden",
            headers={"content-type": "text/html"},
            url=url,
        )
        file_fetcher = mock.Mock(
            return_value={
                "status_code": 200,
                "headers": {"content-type": "video/mp4"},
                "body": b"\x00\x00\x00\x18ftypmp42supplementary-video",
                "url": url,
            }
        )
        file_fetcher.browser_backend = "scrapling"

        with tempfile.TemporaryDirectory() as tmpdir:
            result = download_assets(
                SUPPLEMENTARY_KIND,
                transport,
                article_id="10.1109/example",
                assets=[
                    {
                        "kind": "supplementary",
                        "source_url": url,
                        "heading": "Supplementary video",
                        "section": "supplementary",
                    }
                ],
                output_dir=Path(tmpdir),
                user_agent="test-agent",
                asset_profile="all",
                options=AssetDownloadOptions(
                    document_fetcher=file_fetcher,
                    fetch_policy="direct_then_browser",
                ),
            )

        self.assertEqual(result["asset_failures"], [])
        self.assertEqual(result["assets"][0]["content_type"], "video/mp4")
        self.assertEqual(result["assets"][0]["browser_backend"], "scrapling")
        file_fetcher.assert_called_once_with(url, mock.ANY)

    def test_browser_recovery_predicate_rejects_local_failures(self) -> None:
        for reason in (
            "Unsupported asset URL scheme for file:///tmp/asset.png",
            "image_conversion_failed: missing ghostscript",
            "invalid asset URL",
        ):
            with self.subTest(reason=reason):
                self.assertFalse(
                    browser_asset_recovery_allowed(status=None, reason=reason)
                )

        for error_category in (
            "network_error",
            "timeout",
            "tls_error",
            "dns_error",
            "connection_reset",
            "connection_closed",
        ):
            with self.subTest(error_category=error_category):
                self.assertTrue(
                    browser_asset_recovery_allowed(
                        status=None,
                        error_category=error_category,
                    )
                )

    def test_browser_workflow_image_candidates_prefer_download_url(self) -> None:
        download_url = "https://example.test/images/full-figure-from-download-url.jpg"
        full_size_url = "https://example.test/images/full-figure.jpg"
        preview_url = "https://example.test/skin/site/img/Blank.svg"
        figure_page_fetcher = mock.Mock()

        candidates = (
            browser_workflow_assets._browser_workflow_image_download_candidates(
                None,
                asset={
                    "kind": "figure",
                    "download_url": download_url,
                    "full_size_url": full_size_url,
                    "url": preview_url,
                    "preview_url": preview_url,
                    "figure_page_url": "https://example.test/figures/1",
                },
                user_agent="test-agent",
                figure_page_fetcher=figure_page_fetcher,
            )
        )

        self.assertEqual(candidates, [download_url, full_size_url, preview_url])
        figure_page_fetcher.assert_not_called()

    def test_direct_first_figure_policy_skips_viewer_when_download_url_exists(
        self,
    ) -> None:
        download_url = "https://example.test/images/download-original.jpg"
        preview_url = "https://example.test/images/preview.jpg"
        figure_page_url = "https://example.test/figures/1"
        discovered_url = "https://example.test/images/viewer-original.jpg"
        figure_page_fetcher = mock.Mock(
            return_value=(
                f'<figure id="fig1"><img src="{discovered_url}"></figure>',
                figure_page_url,
            )
        )
        asset = {
            "kind": "figure",
            "dom_id": "fig1",
            "download_url": download_url,
            "url": preview_url,
            "preview_url": preview_url,
            "figure_page_url": figure_page_url,
        }

        direct_first = (
            browser_workflow_assets._browser_workflow_image_download_candidates(
                None,
                asset=asset,
                user_agent="test-agent",
                figure_page_fetcher=figure_page_fetcher,
                direct_original_first=True,
            )
        )

        self.assertEqual(direct_first, [download_url, preview_url])
        figure_page_fetcher.assert_not_called()

        legacy = browser_workflow_assets._browser_workflow_image_download_candidates(
            None,
            asset=asset,
            user_agent="test-agent",
            figure_page_fetcher=figure_page_fetcher,
        )
        self.assertEqual(legacy, [download_url, preview_url])
        figure_page_fetcher.assert_called_once_with(figure_page_url)

    def test_browser_image_payload_rejects_blank_placeholder_url(self) -> None:
        body = png_header(640, 480)
        payload = {
            "status": 200,
            "contentType": "image/png",
            "bodyB64": base64.b64encode(body).decode("ascii"),
            "url": "https://journals.ametsoc.org/skin/site/img/Blank.svg",
            "width": 2387,
            "height": 1153,
        }

        result = browser_image_fetcher._payload_from_browser_image_payload(
            payload,
            fallback_url="https://journals.ametsoc.org/view/journals/hydr/20/1/images/full-jhm-d-18-0159_1-f1.jpg",
        )

        self.assertIsNone(result)

    def test_plan_browser_asset_download_splits_assets(self) -> None:
        figure_asset = {
            "kind": "figure",
            "heading": "Figure 1",
            "url": "https://example.test/figure.png",
            "section": "body",
        }
        supplementary_asset = {
            "kind": "supplementary",
            "heading": "Supplement",
            "source_url": "https://example.test/supplement.pdf",
            "section": "supplementary",
        }

        from paper_fetch.providers.science import ScienceClient

        plan = plan_browser_asset_download(
            article_id="10.5555/example",
            output_dir=Path("/tmp/browser-assets"),
            client=ScienceClient(None, {}),
            asset_profile="all",
            assets=[figure_asset, supplementary_asset],
        )

        self.assertIsInstance(plan, BrowserAssetDownloadPlan)
        self.assertEqual(plan.article_id, "10.5555/example")
        self.assertEqual(plan.asset_profile, "all")
        self.assertEqual(plan.body_assets, [figure_asset])
        self.assertEqual(plan.supplementary_assets, [supplementary_asset])

    def test_run_browser_asset_download_attempt_injects_fetchers_and_patch_points(
        self,
    ) -> None:
        plan = BrowserAssetDownloadPlan(
            article_id="10.5555/example",
            output_dir=Path("/tmp/browser-assets"),
            asset_profile="all",
            body_assets=[
                {
                    "kind": "figure",
                    "heading": "Figure 1",
                    "url": "https://example.test/figure.png",
                    "section": "body",
                }
            ],
            supplementary_assets=[
                {
                    "kind": "supplementary",
                    "heading": "Supplement",
                    "source_url": "https://example.test/supplement.pdf",
                    "section": "supplementary",
                }
            ],
        )
        recovery = BrowserAssetRecoveryContext(
            transport=object(),
            concurrency=3,
            runtime=SimpleNamespace(
                backend="scrapling",
                headless=False,
            ),
            provider="science",
            user_agent="test-agent",
            browser_context_seed={
                "browser_cookies": [{"name": "sid", "value": "one"}],
                "browser_user_agent": "seed-agent",
                "browser_final_url": "https://example.test/final",
            },
            active_seed_urls=["https://example.test/article"],
        )
        image_fetcher = mock.Mock()
        image_fetcher.close = mock.Mock()
        file_fetcher = mock.Mock()
        file_fetcher.close = mock.Mock()
        image_fetcher_factory = mock.Mock(return_value=image_fetcher)
        file_fetcher_factory = mock.Mock(return_value=file_fetcher)
        body_result = {
            "assets": [{"kind": "figure", "download_url": "figure.png"}],
            "asset_failures": [{"kind": "figure", "reason": "preview_failed"}],
        }
        supplementary_result = {
            "assets": [{"kind": "supplementary", "download_url": "supplement.pdf"}],
            "asset_failures": [{"kind": "supplementary", "reason": "no_access"}],
        }

        mocked_download_assets = mock.Mock(
            side_effect=lambda kind, *_args, **_kwargs: (
                body_result if kind is FIGURE_KIND else supplementary_result
            )
        )
        deps = browser_workflow_deps(
            download_assets=mocked_download_assets,
            image_fetcher_factory=image_fetcher_factory,
            file_fetcher_factory=file_fetcher_factory,
        )

        result = run_browser_asset_download_attempt(
            plan,
            recovery,
            deps=deps,
        )

        self.assertEqual(
            result["assets"], body_result["assets"] + supplementary_result["assets"]
        )
        self.assertEqual(
            result["asset_failures"],
            body_result["asset_failures"] + supplementary_result["asset_failures"],
        )
        image_fetcher_factory.assert_called_once()
        file_fetcher_factory.assert_called_once()
        self.assertFalse(image_fetcher_factory.call_args.kwargs["headless"])
        self.assertIs(
            file_fetcher_factory.call_args.kwargs["browser_options"].runtime_config,
            recovery.runtime,
        )
        self.assertEqual(mocked_download_assets.call_count, 2)
        calls_by_kind = {
            call.args[0]: call for call in mocked_download_assets.call_args_list
        }
        figure_call = calls_by_kind[FIGURE_KIND]
        supplementary_call = calls_by_kind[SUPPLEMENTARY_KIND]
        figure_options = figure_call.kwargs["options"]
        supplementary_options = supplementary_call.kwargs["options"]
        self.assertIs(figure_call.args[0], FIGURE_KIND)
        self.assertIs(figure_options.document_fetcher._fetcher, image_fetcher)
        # Science reserves one of the three slots for the supplementary click.
        self.assertEqual(figure_options.asset_download_concurrency, 2)
        self.assertTrue(callable(figure_options.during_direct_workers))
        self.assertEqual(figure_options.fetch_policy, "direct_then_browser")
        self.assertEqual(
            figure_options.browser_context_seed,
            {
                "browser_cookies": [
                    {
                        "name": "sid",
                        "value": "one",
                        "url": "https://example.test/final",
                    }
                ],
                "browser_user_agent": "seed-agent",
                "browser_final_url": "https://example.test/final",
            },
        )
        self.assertEqual(
            figure_options.headers,
            {"Referer": "https://example.test/final"},
        )
        self.assertEqual(figure_call.kwargs["user_agent"], "seed-agent")
        self.assertIs(supplementary_call.args[0], SUPPLEMENTARY_KIND)
        self.assertIs(
            supplementary_options.document_fetcher,
            file_fetcher,
        )
        self.assertEqual(
            supplementary_options.headers,
            {"Referer": "https://example.test/final"},
        )
        image_fetcher.close.assert_called_once()
        file_fetcher.close.assert_called_once()

    def test_chromium_http_assets_reuse_generated_chromium_user_agent(self) -> None:
        plan = BrowserAssetDownloadPlan(
            article_id="10.5555/example",
            output_dir=Path("/tmp/browser-assets"),
            asset_profile="body",
            body_assets=[
                {
                    "kind": "figure",
                    "url": "https://example.test/figure.png",
                    "section": "body",
                }
            ],
            supplementary_assets=[],
        )
        recovery = BrowserAssetRecoveryContext(
            transport=object(),
            runtime=SimpleNamespace(backend="scrapling", headless=True),
            provider="annualreviews",
            user_agent="Chrome fallback",
            browser_context_seed={
                "browser_user_agent": "Mozilla/5.0 Chrome/152.0",
                "browser_final_url": "https://example.test/article",
            },
            active_seed_urls=["https://example.test/article"],
        )
        download_assets = mock.Mock(return_value={"assets": [], "asset_failures": []})

        run_browser_asset_download_attempt(
            plan,
            recovery,
            deps=browser_workflow_deps(download_assets=download_assets),
        )

        self.assertEqual(
            download_assets.call_args.kwargs["user_agent"],
            "Mozilla/5.0 Chrome/152.0",
        )

    def test_run_browser_asset_download_attempt_parallelizes_body_and_supplementary(
        self,
    ) -> None:
        plan = BrowserAssetDownloadPlan(
            article_id="10.5555/example",
            output_dir=Path("/tmp/browser-assets"),
            asset_profile="all",
            body_assets=[
                {
                    "kind": "figure",
                    "heading": "Figure 1",
                    "url": "https://example.test/figure.png",
                    "section": "body",
                }
            ],
            supplementary_assets=[
                {
                    "kind": "supplementary",
                    "heading": "Supplement",
                    "source_url": "https://example.test/supplement.pdf",
                    "section": "supplementary",
                }
            ],
        )
        recovery = BrowserAssetRecoveryContext(
            transport=object(),
            runtime=None,
            provider="science",
            user_agent="test-agent",
            browser_context_seed={"browser_final_url": "https://example.test/final"},
            active_seed_urls=["https://example.test/article"],
        )
        body_started = threading.Event()
        supplementary_started = threading.Event()

        def download_assets(kind, *_args, **_kwargs):
            if kind is FIGURE_KIND:
                body_started.set()
                self.assertTrue(supplementary_started.wait(1))
                return {
                    "assets": [{"kind": "figure", "download_url": "figure.png"}],
                    "asset_failures": [],
                }
            supplementary_started.set()
            self.assertTrue(body_started.wait(1))
            return {
                "assets": [{"kind": "supplementary", "download_url": "supplement.pdf"}],
                "asset_failures": [],
            }

        result = run_browser_asset_download_attempt(
            plan,
            recovery,
            deps=browser_workflow_deps(download_assets=download_assets),
        )

        self.assertEqual(
            result["assets"],
            [
                {"kind": "figure", "download_url": "figure.png"},
                {"kind": "supplementary", "download_url": "supplement.pdf"},
            ],
        )

    def test_run_browser_asset_download_attempt_serializes_browser_assets_when_requested(
        self,
    ) -> None:
        plan = BrowserAssetDownloadPlan(
            article_id="10.5555/example",
            output_dir=Path("/tmp/browser-assets"),
            asset_profile="all",
            body_assets=[
                {
                    "kind": "figure",
                    "heading": "Figure 1",
                    "url": "https://example.test/figure.png",
                    "section": "body",
                }
            ],
            supplementary_assets=[
                {
                    "kind": "supplementary",
                    "heading": "Supplement",
                    "source_url": "https://example.test/supplement.pdf",
                    "section": "supplementary",
                }
            ],
        )
        recovery = BrowserAssetRecoveryContext(
            transport=object(),
            runtime=SimpleNamespace(backend="scrapling", headless=True),
            provider="science",
            user_agent="test-agent",
            browser_context_seed={"browser_final_url": "https://example.test/final"},
            active_seed_urls=["https://example.test/article"],
        )
        call_order: list[object] = []

        def download_assets(kind, *_args, **_kwargs):
            call_order.append(kind)
            if kind is FIGURE_KIND:
                return {
                    "assets": [{"kind": "figure", "download_url": "figure.png"}],
                    "asset_failures": [],
                }
            self.assertEqual(call_order, [FIGURE_KIND, SUPPLEMENTARY_KIND])
            return {
                "assets": [{"kind": "supplementary", "download_url": "supplement.pdf"}],
                "asset_failures": [],
            }

        result = run_browser_asset_download_attempt(
            plan,
            recovery,
            deps=browser_workflow_deps(download_assets=download_assets),
        )

        self.assertEqual(call_order, [FIGURE_KIND, SUPPLEMENTARY_KIND])
        self.assertEqual(
            result["assets"],
            [
                {"kind": "figure", "download_url": "figure.png"},
                {"kind": "supplementary", "download_url": "supplement.pdf"},
            ],
        )

    def test_run_browser_asset_download_attempt_serializes_caller_thread_fetchers(
        self,
    ) -> None:
        plan = BrowserAssetDownloadPlan(
            article_id="10.5555/example",
            output_dir=Path("/tmp/browser-assets"),
            asset_profile="all",
            body_assets=[
                {
                    "kind": "figure",
                    "heading": "Figure 1",
                    "url": "https://example.test/figure.png",
                    "section": "body",
                }
            ],
            supplementary_assets=[
                {
                    "kind": "supplementary",
                    "heading": "Supplement",
                    "source_url": "https://example.test/supplement.pdf",
                    "section": "supplementary",
                }
            ],
        )
        recovery = BrowserAssetRecoveryContext(
            transport=object(),
            runtime=SimpleNamespace(backend="scrapling", headless=True),
            provider="science",
            user_agent="test-agent",
            browser_context_seed={"browser_final_url": "https://example.test/final"},
            active_seed_urls=["https://example.test/article"],
        )
        main_thread_id = threading.get_ident()
        call_order: list[object] = []
        image_fetcher = mock.Mock()
        image_fetcher.requires_caller_thread = True

        def download_assets(kind, *_args, **_kwargs):
            self.assertEqual(threading.get_ident(), main_thread_id)
            call_order.append(kind)
            if kind is FIGURE_KIND:
                return {
                    "assets": [{"kind": "figure", "download_url": "figure.png"}],
                    "asset_failures": [],
                }
            self.assertEqual(call_order, [FIGURE_KIND, SUPPLEMENTARY_KIND])
            return {
                "assets": [{"kind": "supplementary", "download_url": "supplement.pdf"}],
                "asset_failures": [],
            }

        result = run_browser_asset_download_attempt(
            plan,
            recovery,
            deps=browser_workflow_deps(
                image_fetcher_factory=mock.Mock(return_value=image_fetcher),
                download_assets=download_assets,
            ),
        )

        self.assertEqual(call_order, [FIGURE_KIND, SUPPLEMENTARY_KIND])
        self.assertEqual(
            result["assets"],
            [
                {"kind": "figure", "download_url": "figure.png"},
                {"kind": "supplementary", "download_url": "supplement.pdf"},
            ],
        )

    def test_each_ieee_image_attempts_http_before_caller_thread_recovery(
        self,
    ) -> None:
        figure_url = "https://example.test/figure.png"
        second_url = "https://example.test/figure-2.png"
        direct_url = "https://public.example.test/figure-3.png"
        figure = {
            "kind": "figure",
            "heading": "Figure 1",
            "url": figure_url,
            "section": "body",
        }
        second_figure = {
            **figure,
            "heading": "Figure 2",
            "url": second_url,
        }
        direct_figure = {
            **figure,
            "heading": "Figure 3",
            "url": direct_url,
        }
        main_thread_id = threading.get_ident()
        http_threads: list[int] = []
        http_urls: list[str] = []
        http_lock = threading.Lock()
        transport = mock.Mock()
        configure_stream_transport(transport)

        def direct_request(_method, url, **_kwargs):
            with http_lock:
                http_threads.append(threading.get_ident())
                http_urls.append(url)
            if url.startswith("https://example.test/"):
                raise RequestFailure(
                    403,
                    "forbidden",
                    headers={"content-type": "text/html"},
                    url=url,
                )
            return {
                "status_code": 200,
                "headers": {"content-type": "image/png"},
                "body": png_header(640, 480),
                "url": url,
            }

        transport.request.side_effect = direct_request
        browser_threads: list[int] = []

        class CallerThreadBrowserFetcher:
            browser_backend = "scrapling"
            requires_caller_thread = True

            def __init__(self) -> None:
                self.calls: list[str] = []
                self.close = mock.Mock()

            def __call__(self, url: str, _asset):
                browser_threads.append(threading.get_ident())
                self.calls.append(url)
                return {
                    "status_code": 200,
                    "headers": {"content-type": "image/png"},
                    "body": png_header(640, 480),
                    "url": url,
                }

        image_fetcher = CallerThreadBrowserFetcher()
        recovery = BrowserAssetRecoveryContext(
            transport=transport,
            runtime=SimpleNamespace(backend="scrapling", headless=True),
            provider="ieee",
            user_agent="test-agent",
            browser_context_seed={},
            active_seed_urls=["https://example.test/article"],
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            plan = BrowserAssetDownloadPlan(
                article_id="10.1109/example",
                output_dir=Path(tmpdir),
                asset_profile="body",
                body_assets=[figure, second_figure, direct_figure],
                supplementary_assets=[],
                candidate_builder=lambda *_args, **kwargs: [kwargs["asset"]["url"]],
            )
            result = run_browser_asset_download_attempt(
                plan,
                recovery,
                deps=browser_workflow_deps(
                    image_fetcher_factory=mock.Mock(return_value=image_fetcher),
                ),
            )

        self.assertTrue(all(tid != main_thread_id for tid in http_threads))
        self.assertEqual(browser_threads, [main_thread_id, main_thread_id])
        self.assertCountEqual(http_urls, [figure_url, second_url, direct_url])
        self.assertEqual(image_fetcher.calls, [figure_url, second_url])
        self.assertEqual(result["asset_failures"], [])
        self.assertEqual(
            [item["download_url"] for item in result["assets"]],
            [figure_url, second_url, direct_url],
        )
        for recovered in result["assets"][:2]:
            self.assertEqual(
                [a["stage"] for a in recovered["recovery_attempts"]],
                ["direct", "browser"],
            )
        self.assertEqual(result["assets"][2]["final_fetcher"], "direct_http")
        image_fetcher.close.assert_called_once()

    def test_annualreviews_figure_page_resolution_stays_on_chromium_owner_thread(
        self,
    ) -> None:
        discovered_url = "https://example.test/images/original/fig1.jpg"

        def direct_first_candidates(*args, **kwargs):
            return browser_workflow_assets._browser_workflow_image_download_candidates(
                *args,
                **kwargs,
                direct_original_first=True,
            )

        plan = BrowserAssetDownloadPlan(
            article_id="10.1146/example",
            output_dir=Path("/tmp/browser-assets"),
            asset_profile="body",
            body_assets=[
                {
                    "kind": "figure",
                    "dom_id": "fig1",
                    "preview_url": "https://example.test/images/preview/fig1.jpg",
                    "heading": "Figure 1",
                    "figure_page_url": "https://example.test/figure-page",
                    "section": "body",
                }
            ],
            supplementary_assets=[],
            candidate_builder=direct_first_candidates,
        )
        recovery = BrowserAssetRecoveryContext(
            transport=object(),
            runtime=BrowserRuntimeConfig(
                provider="annualreviews",
                doi=plan.article_id,
                artifact_dir=plan.output_dir,
                headless=True,
                user_agent="test-agent",
            ),
            provider="annualreviews",
            user_agent="test-agent",
            browser_context_seed={},
            active_seed_urls=["https://example.test/article"],
        )
        calls: list[dict[str, object]] = []
        main_thread_id = threading.get_ident()

        def figure_page_fetcher(_url, **options):
            self.assertEqual(threading.get_ident(), main_thread_id)
            return SimpleNamespace(
                html=f'<figure id="fig1"><img src="{discovered_url}"></figure>',
                final_url="https://example.test/figure-page",
                browser_context_seed={},
            )

        def mocked_download_assets(_kind, *_args, **kwargs):
            calls.append(kwargs)
            return {"assets": [], "asset_failures": []}

        run_browser_asset_download_attempt(
            plan,
            recovery,
            deps=browser_workflow_deps(
                download_assets=mocked_download_assets,
                fetch_html_with_browser=figure_page_fetcher,
            ),
        )

        self.assertEqual(calls[0]["options"].asset_download_concurrency, 4)
        self.assertIsNone(calls[0]["options"].figure_page_fetcher)
        self.assertEqual(calls[0]["assets"][0]["full_size_url"], discovered_url)

    def test_browser_workflow_asset_retry_policy_skips_deterministic_failures(
        self,
    ) -> None:
        asset = {
            "kind": "figure",
            "heading": "Figure 1",
            "object_id": "obj_1",
            "representation_id": "rep_1",
            "url": "https://example.test/figure.png",
            "section": "body",
        }

        self.assertEqual(
            browser_workflow_assets._assets_matching_download_failures(
                [asset],
                [
                    {
                        "kind": "figure",
                        "heading": "Figure 1",
                        "object_id": "obj_1",
                        "representation_id": "rep_1",
                        "source_url": "https://example.test/figure.png",
                        "section": "body",
                        "status": 404,
                        "reason": "not_found",
                    }
                ],
                retry_scope="body",
            ),
            [],
        )
        self.assertEqual(
            browser_workflow_assets._assets_matching_download_failures(
                [asset],
                [
                    {
                        "kind": "figure",
                        "heading": "Figure 1",
                        "object_id": "obj_1",
                        "representation_id": "rep_1",
                        "source_url": "https://example.test/figure.png",
                        "section": "body",
                        "status": 404,
                        "reason": "image_fetch_error",
                    }
                ],
                retry_scope="body",
            ),
            [],
        )
        self.assertEqual(
            browser_workflow_assets._assets_matching_download_failures(
                [asset],
                [
                    {
                        "kind": "figure",
                        "heading": "Figure 1",
                        "object_id": "obj_1",
                        "representation_id": "rep_1",
                        "source_url": "https://example.test/figure.png",
                        "section": "body",
                        "reason": "non_image_response",
                    }
                ],
                retry_scope="body",
            ),
            [],
        )

    def test_browser_workflow_asset_retry_policy_keeps_transient_failures(
        self,
    ) -> None:
        asset = {
            "kind": "figure",
            "heading": "Figure 1",
            "object_id": "obj_1",
            "representation_id": "rep_1",
            "url": "https://example.test/figure.png",
            "section": "body",
        }

        self.assertEqual(
            browser_workflow_assets._assets_matching_download_failures(
                [asset],
                [
                    {
                        "kind": "figure",
                        "heading": "Figure 1",
                        "object_id": "obj_1",
                        "representation_id": "rep_1",
                        "source_url": "https://example.test/figure.png",
                        "section": "body",
                        "reason": "image_fetch_timeout",
                    }
                ],
                retry_scope="body",
            ),
            [asset],
        )
        self.assertEqual(
            browser_workflow_assets._assets_matching_download_failures(
                [asset],
                [
                    {
                        "kind": "figure",
                        "heading": "Figure 1",
                        "object_id": "obj_1",
                        "representation_id": "rep_1",
                        "source_url": "https://example.test/figure.png",
                        "section": "body",
                        "status": 403,
                        "reason": "cloudflare_challenge",
                    }
                ],
                retry_scope="body",
            ),
            [asset],
        )
        self.assertEqual(
            browser_workflow_assets._assets_matching_download_failures(
                [asset],
                [
                    {
                        "kind": "figure",
                        "heading": "Figure 1",
                        "object_id": "obj_1",
                        "representation_id": "rep_1",
                        "source_url": "https://example.test/figure.png",
                        "section": "body",
                        "status": 403,
                        "content_type": "text/html",
                        "reason": (
                            "Asset candidate did not return image content "
                            "(content-type: text/html)."
                        ),
                    }
                ],
                retry_scope="body",
            ),
            [asset],
        )

    def test_retry_failed_browser_assets_retries_matching_failures_and_merges(
        self,
    ) -> None:
        failed_figure = {
            "kind": "figure",
            "heading": "Figure 1",
            "object_id": "obj_1",
            "representation_id": "rep_1",
            "url": "https://example.test/figure1.png",
            "section": "body",
        }
        saved_figure = {
            "kind": "figure",
            "heading": "Figure 2",
            "object_id": "obj_2",
            "representation_id": "rep_2",
            "url": "https://example.test/figure2.png",
            "section": "body",
        }
        supplementary_asset = {
            "kind": "supplementary",
            "heading": "Supplement",
            "object_id": "obj_3",
            "representation_id": "rep_3",
            "source_url": "https://example.test/supplement.pdf",
            "section": "supplementary",
        }
        plan = BrowserAssetDownloadPlan(
            article_id="10.5555/example",
            output_dir=Path("/tmp/browser-assets"),
            asset_profile="all",
            body_assets=[failed_figure, saved_figure],
            supplementary_assets=[supplementary_asset],
        )
        previous = {
            "assets": [
                {
                    "kind": "figure",
                    "heading": "Figure 2",
                    "object_id": "obj_2",
                    "representation_id": "rep_2",
                    "download_url": "https://example.test/figure2.png",
                    "section": "body",
                },
                {
                    "kind": "supplementary",
                    "heading": "Supplement",
                    "object_id": "obj_3",
                    "representation_id": "rep_3",
                    "download_url": "https://example.test/supplement.pdf",
                    "section": "supplementary",
                },
            ],
            "asset_failures": [
                {
                    "kind": "figure",
                    "heading": "Figure 1",
                    "object_id": "obj_1",
                    "representation_id": "rep_1",
                    "source_url": "https://example.test/figure1.png",
                    "section": "body",
                    "reason": "cloudflare_challenge",
                }
            ],
        }
        recovery = BrowserAssetRecoveryContext(
            transport=object(),
            runtime=SimpleNamespace(backend="scrapling", headless=True),
            provider="pnas",
            user_agent="test-agent",
            browser_context_seed={
                "browser_final_url": "https://example.test/article",
                "browser_cookies": [
                    {
                        "name": "sid",
                        "value": "old",
                        "domain": "example.test",
                        "path": "/",
                    },
                    {
                        "name": "keep",
                        "value": "unchanged",
                        "domain": "example.test",
                        "path": "/",
                    },
                ],
            },
            active_seed_urls=["https://example.test/article"],
        )
        retry_body_result = {
            "assets": [
                {
                    "kind": "figure",
                    "heading": "Figure 1",
                    "object_id": "obj_1",
                    "representation_id": "rep_1",
                    "download_url": "https://example.test/figure1.png",
                    "section": "body",
                }
            ],
            "asset_failures": [],
        }

        mocked_warm = mock.Mock(
            return_value=BrowserWarmResult(
                seed={
                    "browser_final_url": "https://example.test/refreshed",
                    "browser_cookies": [
                        {
                            "name": "sid",
                            "value": "new",
                            "domain": "example.test",
                            "path": "/",
                        }
                    ],
                },
                changed=True,
                accepted=True,
            )
        )
        mocked_download_assets = mock.Mock(return_value=retry_body_result)
        deps = browser_workflow_deps(
            warm_browser_context=mocked_warm,
            download_assets=mocked_download_assets,
        )

        result = retry_failed_browser_assets(
            plan,
            previous,
            recovery,
            deps=deps,
        )

        mocked_warm.assert_called_once()
        mocked_download_assets.assert_called_once()
        retry_seed = mocked_download_assets.call_args.kwargs[
            "options"
        ].browser_context_seed
        assert retry_seed["browser_cookies"] == [
            {"name": "sid", "value": "new", "domain": "example.test", "path": "/"},
            {
                "name": "keep",
                "value": "unchanged",
                "domain": "example.test",
                "path": "/",
            },
        ]
        assert recovery.browser_context_seed["browser_cookies"][0]["value"] == "old"
        self.assertIs(mocked_download_assets.call_args.args[0], FIGURE_KIND)
        self.assertEqual(
            mocked_download_assets.call_args.kwargs["assets"], [failed_figure]
        )
        self.assertEqual(
            sorted(
                asset["download_url"]
                for asset in result["assets"]
                if asset["kind"] == "figure"
            ),
            [
                "https://example.test/figure1.png",
                "https://example.test/figure2.png",
            ],
        )
        self.assertEqual(
            [
                asset["download_url"]
                for asset in result["assets"]
                if asset["kind"] == "supplementary"
            ],
            ["https://example.test/supplement.pdf"],
        )
        self.assertEqual(result["asset_failures"], [])

    def test_retry_failed_browser_assets_skips_refresh_without_runtime(self) -> None:
        failed_figure = {
            "kind": "figure",
            "heading": "Figure 1",
            "url": "https://example.test/figure1.png",
            "section": "body",
        }
        plan = BrowserAssetDownloadPlan(
            article_id="10.5555/example",
            output_dir=Path("/tmp/browser-assets"),
            asset_profile="all",
            body_assets=[failed_figure],
            supplementary_assets=[],
        )
        previous = {
            "assets": [],
            "asset_failures": [
                {
                    "kind": "figure",
                    "heading": "Figure 1",
                    "source_url": "https://example.test/figure1.png",
                    "section": "body",
                    "reason": "image_conversion_failed: missing ghostscript",
                }
            ],
        }
        recovery = BrowserAssetRecoveryContext(
            transport=object(),
            runtime=None,
            provider="ams",
            user_agent="test-agent",
            browser_context_seed={
                "browser_final_url": "https://example.test/article",
                "paper_fetch_html_fetcher": "direct_http",
            },
            active_seed_urls=["https://example.test/article"],
        )
        mocked_warm = mock.Mock(
            return_value=BrowserWarmResult(
                seed={},
                changed=False,
                accepted=False,
            )
        )
        mocked_download_assets = mock.Mock()
        deps = browser_workflow_deps(
            warm_browser_context=mocked_warm,
            download_assets=mocked_download_assets,
        )

        result = retry_failed_browser_assets(
            plan,
            previous,
            recovery,
            deps=deps,
        )

        self.assertIs(result, previous)
        mocked_warm.assert_not_called()
        mocked_download_assets.assert_not_called()


def test_wiley_split_preview_preserves_fidelity_and_full_failure(tmp_path):
    from paper_fetch.models.builders import _asset_from_entry
    from paper_fetch.quality.assets import build_asset_quality_summary
    from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance
    from tests.support.workflow_acceptance import _envelope

    full = "https://example.test/full.png"
    preview = "https://example.test/preview.png"
    redirected = "https://example.test/preview.png?Signature=fresh"
    figure = {
        "object_id": "obj_1",
        "representation_id": "rep_1",
        "kind": "figure",
        "heading": "Figure 1",
        "url": preview,
        "preview_url": preview,
        "full_size_url": full,
        "section": "body",
    }
    for status in (403, 404):
        for preview_ok in (True, False):
            transport = mock.Mock()
            configure_stream_transport(transport)
            calls = []

            def request(
                method,
                url,
                *,
                calls=calls,
                preview_ok=preview_ok,
                status=status,
                **kwargs,
            ):
                calls.append(url)
                if url == preview and preview_ok:
                    return {
                        "status_code": 200,
                        "headers": {"content-type": "image/png"},
                        "body": png_header(1200, 900),
                        "url": redirected,
                    }
                return {
                    "status_code": status,
                    "headers": {"content-type": "text/html"},
                    "body": b"<html>Access denied</html>",
                    "url": url,
                }

            transport.request.side_effect = request
            image_fetcher = mock.Mock(return_value=None)
            image_fetcher.requires_caller_thread = True
            image_fetcher.failure_for.return_value = {
                "status": status,
                "reason": "http_error",
            }
            plan = BrowserAssetDownloadPlan(
                article_id="10.1029/test",
                output_dir=tmp_path,
                asset_profile="body",
                body_assets=[figure],
                supplementary_assets=[],
                candidate_builder=lambda *args, **kwargs: [full, preview],
            )
            recovery = BrowserAssetRecoveryContext(
                transport=transport,
                runtime=SimpleNamespace(headless=True, backend="scrapling"),
                provider="wiley",
                user_agent="test-agent",
                browser_context_seed={},
                active_seed_urls=[],
            )
            result = run_browser_asset_download_attempt(
                plan,
                recovery,
                deps=browser_workflow_deps(
                    image_fetcher_factory=lambda image_fetcher=image_fetcher, **kw: (
                        image_fetcher
                    ),
                ),
            )
            assert calls.index(full) < calls.index(preview)
            if not preview_ok:
                assert result["assets"] == []
                assert len(result["asset_failures"]) == 1
                assert (
                    result["asset_failures"][0]["recovery_attempts"][-1]["stage"]
                    == "preview_fallback"
                )
                continue
            assert result["asset_failures"] == []
            downloaded = result["assets"][0]
            assert downloaded["download_tier"] == "preview"
            assert downloaded["preview_accepted"] is False
            assert downloaded["source_url"] == redirected
            assert downloaded["download_url"] == preview
            assert (downloaded["width"], downloaded["height"]) == (1200, 900)
            assert any(
                a.get("status") == status for a in downloaded["recovery_attempts"][:-1]
            )
            asset = _asset_from_entry(
                downloaded, kind="figure", heading_fallback="Figure"
            )
            assert asset.preview_accepted is False
            envelope = _envelope(assets=[asset])
            summary = build_asset_quality_summary(
                [asset], asset_profile="body", archive_enabled=True
            )
            assert summary.fallback_preview == 1
            assert summary.accepted_preview == 0
            envelope.quality.asset_summary = summary
            report = evaluate_fetch_acceptance(envelope, asset_profile="body")
            assert report.overall.value == "degraded"
            assert "asset_fidelity_degraded" in report.asset.issue_codes


def test_asset_progress_counts_identity_once_across_candidates_and_resets_scope(
    tmp_path,
):
    bad = "https://example.test/preview.png"
    good = "https://example.test/full.png"
    transport = mock.Mock()
    configure_stream_transport(transport)
    transport.request.side_effect = [
        {"status_code": 404, "headers": {}, "body": b"missing", "url": bad},
        {
            "status_code": 200,
            "headers": {"content-type": "image/png"},
            "body": png_header(640, 480),
            "url": good,
        },
        {
            "status_code": 200,
            "headers": {"content-type": "image/png"},
            "body": png_header(640, 480),
            "url": good,
        },
    ]
    events = []
    with RuntimeContext(
        env={},
        download_dir=tmp_path,
        progress_callback=lambda event, data: events.append((event, data)),
    ) as context:
        for pass_index in range(2):
            result = download_assets(
                FIGURE_KIND,
                transport,
                article_id="paper",
                assets=[{"kind": "formula", "url": good, "heading": "Equation 1"}],
                output_dir=tmp_path,
                user_agent="test",
                asset_profile="body",
                options=AssetDownloadOptions(
                    runtime_context=context,
                    candidate_builder=lambda *_args, pass_index=pass_index, **_kwargs: (
                        [bad, good] if pass_index == 0 else [good]
                    ),
                ),
            )
            assert len(result["assets"]) == 1
    assets = [data for event, data in events if event == "assets"]
    assert [data["counts"][0]["completed"] for data in assets] == [0, 1, 0, 1]
    assert all(
        data["counts"]
        == [
            {
                "kind": "formula",
                "total": 1,
                "completed": data["counts"][0]["completed"],
                "failed": 0,
            }
        ]
        for data in assets
    )
    assert assets[0]["scope"] == assets[1]["scope"]
    assert assets[0]["scope"] != assets[2]["scope"]
    assert transport.request.call_count == 3


@pytest.mark.parametrize("provider", ["royalsocietypublishing", "annualreviews"])
@pytest.mark.parametrize("discovery", ["original", "empty", "failure"])
def test_silverchair_later_figure_discovery_precedes_parallel_http(
    tmp_path, provider, discovery
):
    from paper_fetch.providers.acs import AcsClient
    from paper_fetch.providers.annualreviews import AnnualreviewsClient
    from paper_fetch.providers.browser_runtime.types import BrowserRuntimeFailure
    from paper_fetch.providers.royalsocietypublishing import (
        RoyalsocietypublishingClient,
    )
    from tests.support._atypon_browser_workflow_provider_support import (
        AssetTransport,
        _typed_raw_payload,
    )
    from tests.support._browser_workflow_deps import install_browser_workflow_deps

    owner = threading.get_ident()
    browser_threads = []
    page_url = "https://example.test/view-large/figure/2"
    original_url = "https://example.test/images/original/figure2.jpg"
    preview_url = "https://example.test/images/preview/figure2.jpg"
    direct_url = "https://example.test/figure1.jpg"
    assets = [
        {
            "kind": "figure",
            "heading": "Figure 1",
            "url": direct_url,
            "full_size_url": direct_url,
            "figure_page_url": "https://example.test/view-large/figure/1",
            "section": "body",
        },
        {
            "kind": "figure",
            "heading": "Figure 2",
            "url": preview_url,
            "preview_url": preview_url,
            "figure_page_url": page_url,
            "section": "body",
        },
        {
            "kind": "figure",
            "heading": "Figure 3",
            "url": preview_url,
            "preview_url": preview_url,
            "figure_page_url": page_url,
            "section": "body",
        },
    ]

    def fetch_page(urls, **kwargs):
        url = urls[0]
        browser_threads.append(threading.get_ident())
        assert url == page_url
        if discovery == "failure":
            raise BrowserRuntimeFailure("no_result", "figure unavailable")
        return SimpleNamespace(
            html=f'<figure><img src="{original_url}"></figure>'
            if discovery == "original"
            else "<html></html>",
            final_url=url,
            browser_context_seed={},
        )

    transport = AssetTransport(
        {
            ("GET", url): {
                "status_code": 200,
                "headers": {"content-type": "image/png"},
                "body": png_header(640, 480),
                "url": url,
            }
            for url in (direct_url, original_url, preview_url)
        }
    )
    batches = []

    def record_download(*args, **kwargs):
        batches.append(
            (len(kwargs["assets"]), kwargs["options"].asset_download_concurrency)
        )
        return download_assets(*args, **kwargs)

    client = {
        "acs": AcsClient,
        "annualreviews": AnnualreviewsClient,
        "royalsocietypublishing": RoyalsocietypublishingClient,
    }[provider](transport=transport, env={})
    doi = "10.1098/test"
    runtime = BrowserRuntimeConfig(
        provider=provider,
        doi=doi,
        artifact_dir=tmp_path,
        headless=True,
        user_agent="test",
    )
    install_browser_workflow_deps(
        client,
        load_runtime_config=mock.Mock(return_value=runtime),
        ensure_runtime_ready=mock.Mock(),
        image_fetcher_factory=mock.Mock(return_value=None),
        fetch_html_with_browser=fetch_page,
        download_assets=record_download,
    )
    raw = _typed_raw_payload(
        provider=provider,
        source_url="https://example.test/article",
        content_type="text/html",
        body=b"<article>Body</article>",
        route="html",
        markdown_text="Body",
        browser_context_seed={},
    )
    with RuntimeContext(env={"PAPER_FETCH_ASSET_DOWNLOAD_CONCURRENCY": "4"}) as context:
        result = client._download_browser_backed_related_assets(
            doi,
            {"doi": doi},
            raw,
            tmp_path,
            asset_profile="body",
            context=context,
            assets=assets,
        )
    assert browser_threads == [owner]
    assert batches == [(3, 4)]
    assert len(result["assets"]) == 3
    assert not result["asset_failures"]
    expected_url = original_url if discovery == "original" else preview_url
    assert {call["url"] for call in transport.calls} == {direct_url, expected_url}
    assert all(
        Path(a["path"]).read_bytes() == png_header(640, 480) for a in result["assets"]
    )


@pytest.mark.parametrize("fetcher", ["direct_http", "scrapling"])
def test_ieee_probe_merge_preserves_same_caption_figures(tmp_path, fetcher):
    assets = [
        {
            "kind": "figure",
            "heading": "-",
            "caption": "-",
            "section": "body",
            "url": f"https://ieeexplore.ieee.org/mediastore/IEEE/content/media/1/2/3/figure{i}-large.gif",
        }
        for i in range(3)
    ]
    plan = BrowserAssetDownloadPlan(
        article_id="10.1109/example",
        output_dir=tmp_path,
        asset_profile="body",
        body_assets=assets,
        supplementary_assets=[],
    )
    recovery = BrowserAssetRecoveryContext(
        transport=object(),
        runtime=SimpleNamespace(backend="scrapling", headless=True),
        provider="ieee",
        user_agent="test",
        browser_context_seed={},
        active_seed_urls=[],
    )
    image_fetcher = mock.Mock(requires_caller_thread=True)
    calls = []

    def download(_kind, *_args, **kwargs):
        calls.append(kwargs["assets"])
        return {
            "assets": [
                {
                    **a,
                    "source_url": a["url"],
                    "path": str(tmp_path / f"{assets.index(a)}.gif"),
                    "final_fetcher": fetcher,
                }
                for a in kwargs["assets"]
            ],
            "asset_failures": [],
        }

    result = run_browser_asset_download_attempt(
        plan,
        recovery,
        deps=browser_workflow_deps(
            image_fetcher_factory=lambda **kwargs: image_fetcher,
            download_assets=download,
        ),
    )
    assert [len(batch) for batch in calls] == [3]
    assert [a["url"] for a in result["assets"]] == [a["url"] for a in assets]
    assert [a["path"] for a in result["assets"]] == [
        str(tmp_path / f"{i}.gif") for i in range(3)
    ]
    assert result["asset_failures"] == []


def test_ieee_merge_resolves_only_matching_image_failure():
    first = {
        "object_id": "obj_1",
        "representation_id": "rep_1",
        "kind": "figure",
        "heading": "-",
        "caption": "-",
        "url": "https://ieeexplore.ieee.org/mediastore/IEEE/content/media/1/2/3/fig1-small.gif",
    }
    second = {
        **first,
        "object_id": "obj_2",
        "representation_id": "rep_2",
        "url": first["url"].replace("fig1", "fig2"),
    }
    result = browser_workflow_assets._merge_download_attempt_results(
        {"assets": [], "asset_failures": [first, second]},
        {
            "assets": [
                {
                    **first,
                    "url": first["url"].replace("-small", "-large"),
                    "path": "fig1.gif",
                }
            ]
        },
    )
    assert result["asset_failures"] == [second]


@pytest.mark.parametrize("backend", [None, "", "scrapling"])
def test_browser_recovery_preserves_optional_backend_without_stringifying_none(backend):
    from paper_fetch.extraction.html.assets.recovery import (
        fetch_document_fallback,
        with_browser_recovery_diagnostics,
    )

    url = "https://example.test/figure.png"
    fetcher = mock.Mock(
        return_value={
            "status_code": 200,
            "headers": {"content-type": "image/png"},
            "body": png_header(640, 480),
            "url": url,
        }
    )
    fetcher.browser_backend = backend
    response = fetch_document_fallback(FIGURE_KIND, fetcher, url, {"kind": "figure"})
    assert response is not None
    result = with_browser_recovery_diagnostics(response, None)
    assert result.browser_backend == (backend or "")
    assert result.final_fetcher == (backend or "selected_browser")
    assert result.recovery_attempts[-1].get("browser_backend") == (backend or None)


@pytest.mark.parametrize(
    "provider",
    [
        "science",
        "wiley",
        "pnas",
        "ieee",
        "ams",
        "mdpi",
        "royalsocietypublishing",
        "annualreviews",
        "acs",
        "iop",
        "aip",
        "tandf",
    ],
)
def test_browser_supplement_failure_has_no_direct_fallback(provider, tmp_path):
    class ClickFailure:
        requires_caller_thread = True

        def __init__(self):
            self.calls = []

        def __call__(self, url, asset):
            self.calls.append((url, asset))
            return None

        def failure_for(self, url):
            return {
                "source_url": url,
                "reason": "supplement_click_link_missing",
                "click_page_url": "https://example.test/article",
                "original_href": "/si.zip",
            }

        def close(self):
            pass

    fetcher = ClickFailure()
    transport = mock.Mock()
    configure_stream_transport(transport)
    plan = BrowserAssetDownloadPlan(
        article_id="10.5555/click",
        output_dir=tmp_path,
        asset_profile="all",
        body_assets=[],
        supplementary_assets=[
            {"kind": "supplementary", "url": "https://example.test/si.zip"}
        ],
    )
    recovery = BrowserAssetRecoveryContext(
        transport=transport,
        runtime=SimpleNamespace(headless=True),
        provider=provider,
        user_agent="test",
        browser_context_seed={},
        active_seed_urls=[],
    )
    result = run_browser_asset_download_attempt(
        plan,
        recovery,
        deps=browser_workflow_deps(
            file_fetcher_factory=lambda **_: fetcher,
        ),
    )
    assert not result["assets"]
    assert len(result["asset_failures"]) == 1
    assert result["asset_failures"][0]["reason"] == "supplement_click_link_missing"
    assert len(fetcher.calls) == 1
    transport.request.assert_not_called()
    assert not list(tmp_path.rglob("*.zip"))


@pytest.mark.parametrize("status", [403, 429])
def test_ieee_same_heading_only_failed_original_enters_preview_and_refresh(
    tmp_path, status
):
    base = "https://ieeexplore.ieee.org/mediastore/ieee/content/media"
    figures = [
        {
            "kind": "figure",
            "heading": "Figure 1",
            "url": f"{base}/{i}-small.png",
            "object_id": f"obj_{i}",
            "representation_id": f"rep_{i}",
            "full_size_url": f"{base}/{i}-large.png",
        }
        for i in range(3)
    ]
    plan = BrowserAssetDownloadPlan("10.1109/example", tmp_path, "body", figures, [])
    recovery = BrowserAssetRecoveryContext(
        transport=object(),
        runtime=mock.Mock(headless=True),
        provider="ieee",
        user_agent="test",
        browser_context_seed={},
        active_seed_urls=[],
    )
    failure = {**figures[2], "status": status, "asset_timing": {"direct_ms": 4}}
    download = mock.Mock(
        side_effect=[
            {
                "assets": [{**a, "download_tier": "full"} for a in figures[:2]],
                "asset_failures": [failure],
            },
            {
                "assets": [
                    {
                        **figures[2],
                        "download_tier": "preview",
                        "asset_timing": {"direct_ms": 1},
                    }
                ],
                "asset_failures": [],
            },
        ]
    )
    warm = mock.Mock(return_value=SimpleNamespace(accepted=True, changed=True, seed={}))
    deps = browser_workflow_deps(
        download_assets=download,
        warm_browser_context=warm,
        image_fetcher_factory=mock.Mock(),
    )
    result = run_browser_asset_download_attempt(plan, recovery, deps=deps)
    assert download.call_args.kwargs["assets"] == figures[2:]
    assert [a["download_tier"] for a in result["assets"]] == ["full", "full", "preview"]
    assert result["assets"][2]["asset_timing"]["direct_ms"] == 5
    assert result["assets"][2]["recovery_attempts"][0]["status"] == status
    download.side_effect = None
    download.return_value = {"assets": [figures[2]], "asset_failures": []}
    download.reset_mock()
    retry_failed_browser_assets(
        plan, {"assets": figures[:2], "asset_failures": [failure]}, recovery, deps=deps
    )
    if status == 403:
        warm.assert_called_once()
        assert download.call_args.kwargs["assets"] == figures[2:]
    else:
        warm.assert_not_called()
        download.assert_not_called()


def test_viewer_original_rejects_redirect_to_different_media(tmp_path):
    url = "https://journal.test/images/original/figure1.png"
    transport = mock.Mock()
    configure_stream_transport(transport)
    transport.request.return_value = {
        "status_code": 200,
        "headers": {"content-type": "image/png"},
        "body": png_header(1200, 800),
        "url": "https://journal.test/images/original/figure2.png",
    }
    result = download_assets(
        FIGURE_KIND,
        transport,
        article_id="10.1109/example",
        assets=[
            dict(
                kind="figure",
                url=url,
                full_size_url=url,
                figure_page_url="https://journal.test/figures/1",
            )
        ],
        output_dir=tmp_path,
        user_agent="test-agent",
        asset_profile="body",
        options=AssetDownloadOptions(candidate_builder=lambda *_args, **_kwargs: [url]),
    )
    assert not result["assets"]
    [failure] = result["asset_failures"]
    assert failure["reason"] == "media_identity_mismatch"
    assert not list(tmp_path.rglob("*.png"))


def test_redirect_mismatch_discards_first_response_and_attempts_next_candidate(
    tmp_path,
):
    url = "https://journal.test/articles/a/full/figure1.png"
    preview = url.replace("/full/", "/lw640/")
    transport = mock.Mock()
    configure_stream_transport(transport)
    transport.request.side_effect = [
        dict(
            status_code=200,
            headers={"content-type": "image/png"},
            body=png_header(width, 800),
            url=final,
        )
        for width, final in [(1600, url.replace("/a/", "/b/")), (640, preview)]
    ]
    result = download_assets(
        FIGURE_KIND,
        transport,
        article_id="10.1000/a",
        assets=[
            dict(
                kind="figure",
                url=preview,
                preview_url=preview,
                full_size_url=url,
                dom_id="fig1",
            )
        ],
        output_dir=tmp_path,
        user_agent="test",
        asset_profile="body",
        options=AssetDownloadOptions(
            candidate_builder=lambda *_args, **_kwargs: [url, preview]
        ),
    )
    [image] = result["assets"]
    assert image["download_tier"] == "preview"
    assert image["download_url"] == preview
    assert [p.read_bytes() for p in tmp_path.rglob("*.png")] == [png_header(640, 800)]

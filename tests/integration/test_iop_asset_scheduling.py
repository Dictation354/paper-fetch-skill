"""IOP download owner: parallel HTTP and browser operations on its caller thread."""

import threading
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from paper_fetch.asset_budget import AssetBudget
from paper_fetch.http import RequestCancelledError, RequestFailure
from paper_fetch.providers.browser_workflow.asset_download import (
    BrowserAssetDownloadPlan,
    BrowserAssetRecoveryContext,
    run_browser_asset_download_attempt,
)
from paper_fetch.runtime import RuntimeContext
from tests.support._atypon_browser_workflow_provider_support import png_header
from tests.support._browser_workflow_deps import browser_workflow_deps
from tests.support._paper_fetch_support import RecordingTransport, http_response


@pytest.mark.parametrize(
    "mode", ["http", "recover", "multihost", "browser_failure", "cancel"]
)
def test_iop_completes_four_way_http_before_serial_browser_recovery(tmp_path, mode):
    owner = threading.get_ident()
    barrier = threading.Barrier(4, timeout=5)
    active = 0
    peak = 0
    finished = []
    browser_active = threading.Event()
    cancelled = threading.Event()
    calls = []
    browser_calls = []
    lock = threading.Lock()
    image = png_header(640, 480)

    urls = [f"https://cdn.example.test/figure{n}_hr.png" for n in range(5)]
    if mode == "multihost":
        urls[2] = "https://other.example.test/figure2_hr.png"

    class Transport(RecordingTransport):
        def request(self, method, url, **kwargs):
            nonlocal active, peak
            assert threading.get_ident() != owner
            with lock:
                active += 1
                peak = max(peak, active)
                calls.append(url)
                if url == urls[4]:
                    assert finished
            try:
                if url in urls[:4]:
                    barrier.wait()
                if mode == "cancel":
                    cancelled.set()
                    raise RequestCancelledError("cancelled")
                if mode != "http" and url in urls[:2]:
                    raise RequestFailure(403, "Forbidden", url=url)
                return http_response(url, body=image, content_type="image/png")
            finally:
                with lock:
                    active -= 1
                    finished.append(url)

    def fetch_image(url, _asset):
        assert threading.get_ident() == owner
        assert sorted(finished) == sorted(urls)
        assert not browser_active.is_set()
        assert len(list(tmp_path.rglob("*.png"))) == len(urls) - 2 + (
            len(browser_calls) if mode != "browser_failure" else 0
        )
        browser_active.set()
        try:
            browser_calls.append(url)
            assert mode not in {"http", "cancel"}
            if mode == "browser_failure":
                return {
                    "status_code": 403,
                    "body": b"Forbidden",
                    "headers": {"content-type": "text/html"},
                    "url": url,
                }
            return http_response(url, body=image, content_type="image/png")
        finally:
            browser_active.clear()

    fetch_image.requires_caller_thread = True
    fetch_image.close = mock.Mock()
    assets = [
        dict(
            kind="figure",
            heading=f"Figure {n}",
            source_ref=f"f{n}",
            url=url,
            original_url=url,
            full_size_url=url,
            section="body",
        )
        for n, url in enumerate(urls)
    ]
    plan = BrowserAssetDownloadPlan(
        article_id="10.1088/test",
        output_dir=tmp_path,
        asset_profile="body",
        body_assets=assets,
        supplementary_assets=[],
        candidate_builder=lambda *_a, asset, **_k: [asset["original_url"]],
        figure_page_discovery=False,
        preview_fallback=False,
    )
    with RuntimeContext(env={}, cancel_check=cancelled.is_set) as context:
        recovery = BrowserAssetRecoveryContext(
            runtime=SimpleNamespace(backend="scrapling", headless=True),
            provider="iop",
            user_agent="test",
            browser_context_seed={},
            browser_cookies=[],
            active_seed_urls=[],
            runtime_context=context,
        )

        def run():
            return run_browser_asset_download_attempt(
                plan,
                recovery,
                image_fetcher_factory=lambda **_k: fetch_image,
                file_fetcher_factory=lambda **_k: None,
                download_settings={
                    "transport": Transport({}),
                    "asset_download_concurrency": 4,
                    "serial_browser_assets": True,
                },
                deps=browser_workflow_deps(),
            )

        if mode == "cancel":
            with pytest.raises(RequestCancelledError):
                run()
            assert not list(tmp_path.rglob("*.png"))
            assert not list(tmp_path.rglob("*.part"))
            assert context.asset_budget.cancelled
        else:
            result = run()
            assert peak == 4
            assert sorted(calls) == sorted(urls)
            assert browser_calls == ([] if mode == "http" else urls[:2])
            if mode == "browser_failure":
                assert len(result.failures) == 2
                assert all(
                    [attempt["stage"] for attempt in failure["recovery_attempts"]]
                    == ["direct", "browser"]
                    for failure in result.failures
                )
                assert len(result.body_results) == 3
                assert set(calls) == set(urls)
            else:
                assert not result.failures
                assert [a["source_ref"] for a in result.body_results] == [
                    f"f{n}" for n in range(5)
                ]
                for asset in result.body_results:
                    assert Path(asset["path"]).read_bytes() == image
                    assert asset["width"] == 640 and asset["height"] == 480
                if mode == "http":
                    assert set(calls) == set(urls) and not browser_calls
                else:
                    assert (
                        result.body_results[0]["recovery_attempts"][0]["stage"]
                        == "direct"
                    )
                    assert result.body_results[3]["asset_timing"]["queue_ms"] > 0
    fetch_image.close.assert_called_once()


@pytest.mark.parametrize("max_files", [1, None])
def test_iop_scheduler_respects_budget_and_route_caps(tmp_path, max_files):
    active = 0
    peak = 0
    lock = threading.Lock()
    calls = []
    image = png_header(640, 480)
    budget = AssetBudget(max_files=max_files, max_concurrency=1)

    class Transport(RecordingTransport):
        def request(self, method, url, **kwargs):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
                calls.append(url)
            try:
                return http_response(url, body=image, content_type="image/png")
            finally:
                with lock:
                    active -= 1

    assets = [
        dict(
            kind="figure",
            source_ref=f"f{i}",
            heading=f"Figure {i}",
            url=f"https://cdn.example.test/{i}.png",
            section="body",
        )
        for i in range(4)
    ]
    plan = BrowserAssetDownloadPlan(
        article_id="10.1088/test",
        output_dir=tmp_path,
        asset_profile="body",
        body_assets=assets,
        supplementary_assets=[],
        candidate_builder=lambda *_a, asset, **_k: [asset["url"]],
        figure_page_discovery=False,
        preview_fallback=False,
    )
    with RuntimeContext(env={}, asset_budget=budget) as context:
        result = run_browser_asset_download_attempt(
            plan,
            BrowserAssetRecoveryContext(
                runtime=None,
                provider="iop",
                user_agent="test",
                browser_context_seed={},
                browser_cookies=[],
                active_seed_urls=[],
                runtime_context=context,
            ),
            image_fetcher_factory=lambda **_k: None,
            file_fetcher_factory=lambda **_k: None,
            download_settings={
                "transport": Transport({}),
                "asset_download_concurrency": 4,
            },
            deps=browser_workflow_deps(),
        )
    assert peak == 1
    assert len(result.body_results) == (1 if max_files == 1 else 4)
    assert len(calls) == len(result.body_results)
    if max_files == 1:
        assert result.body_results[0]["source_ref"] == "f0"
        assert [failure["source_ref"] for failure in result.failures] == [
            "f1",
            "f2",
            "f3",
        ]
        assert all(
            failure["reason"] == "asset_file_limit_exceeded"
            for failure in result.failures
        )
    assert budget.snapshot()["reserved_files"] == 0


@pytest.mark.parametrize("concurrency", [1, 4])
@pytest.mark.parametrize("second_original_status", [403, 404])
def test_next_candidate_round_uses_http_pool_after_serial_recovery(
    tmp_path, concurrency, second_original_status
):
    from paper_fetch.extraction.html.assets import (
        FIGURE_KIND,
        AssetDownloadOptions,
        download_assets,
    )

    owner = threading.get_ident()
    events = []
    image = png_header(640, 480)
    figures = [
        {
            "kind": "figure",
            "full_size_url": f"https://cdn.example.test/full-{n}.png",
            "preview_url": f"https://cdn.example.test/preview-{n}.png",
            "heading": f"Figure {n}",
        }
        for n in range(2)
    ]
    # The higher setting must overlap requests within each candidate round.
    barrier = threading.Barrier(min(concurrency, len(figures)), timeout=5)

    class Transport(RecordingTransport):
        def request(self, method, url, **kwargs):
            assert threading.get_ident() != owner
            events.append(("http", url))
            barrier.wait()
            if url == figures[0]["preview_url"]:
                return http_response(url, body=image, content_type="image/png")
            status = (
                second_original_status if url == figures[1]["full_size_url"] else 403
            )
            raise RequestFailure(status, f"HTTP {status}", url=url)

    def browser(url, asset):
        assert threading.get_ident() == owner
        events.append(("browser", url))
        if url == asset["preview_url"]:
            return http_response(url, body=image, content_type="image/png")
        return None

    result = download_assets(
        FIGURE_KIND,
        Transport({}),
        article_id="10.1088/example",
        assets=figures,
        output_dir=tmp_path,
        user_agent="test",
        asset_profile="body",
        options=AssetDownloadOptions(
            fetch_policy="direct_then_browser",
            batch_browser_recovery=True,
            image_document_fetcher=browser,
            asset_download_concurrency=concurrency,
        ),
    )
    assert not result["asset_failures"]
    original_browsers = [figures[0]["full_size_url"]]
    if second_original_status == 403:
        original_browsers.append(figures[1]["full_size_url"])
    assert sorted(events[:2]) == sorted(("http", f["full_size_url"]) for f in figures)
    start_preview = 2 + len(original_browsers)
    assert events[2:start_preview] == [("browser", url) for url in original_browsers]
    assert sorted(events[start_preview:-1]) == sorted(
        ("http", f["preview_url"]) for f in figures
    )
    assert events[-1] == ("browser", figures[1]["preview_url"])
    for index, figure in enumerate(figures):
        saved = result["assets"][index]
        assert saved["download_tier"] == "preview"
        attempts = ["direct"]
        if figure["full_size_url"] in original_browsers:
            attempts.append("browser")
        if index == 1:
            attempts.extend(["direct", "browser"])
        assert [attempt["stage"] for attempt in saved["recovery_attempts"]] == attempts
        assert saved["final_fetcher"] == (
            "direct_http" if index == 0 else "selected_browser"
        )
        if index == 0:
            assert "browser_backend" not in saved
        assert saved["asset_timing"]["browser_recovery_ms"] > 0
        assert Path(saved["path"]).read_bytes() == image

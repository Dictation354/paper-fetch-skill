from __future__ import annotations

import base64
from unittest import mock

import pytest

from paper_fetch.providers.browser_workflow.fetchers import (
    _MemoizedImageDocumentFetcher,
    _SharedBrowserFileDocumentFetcher,
    _SharedBrowserImageDocumentFetcher,
)
from paper_fetch.providers.browser_workflow.fetchers import context as fetcher_context
from paper_fetch.providers.browser_workflow.fetchers import file as file_fetchers
from paper_fetch.providers.browser_workflow.fetchers import image as image_fetchers
from paper_fetch.providers.browser_workflow.fetchers.memo import (
    _MemoizedFigurePageFetcher,
)
from paper_fetch.providers.browser_workflow.fetchers.readiness import (
    BodyDomReadinessResult,
)
from paper_fetch.runtime import RuntimeContext


class _BrowserResponse:
    def __init__(
        self,
        url: str,
        body: bytes,
        content_type: str,
        *,
        status: int = 200,
    ) -> None:
        self.url = url
        self.status = status
        self.headers = {"content-type": content_type}
        self._body = body

    def all_headers(self) -> dict[str, str]:
        return dict(self.headers)

    def body(self) -> bytes:
        return self._body


def test_figure_page_memo_uses_canonical_http_url_and_caches_failures() -> None:
    underlying = mock.Mock(return_value=None)
    fetcher = _MemoizedFigurePageFetcher(underlying)

    assert (
        fetcher("HTTPS://Example.Test:443/view-large/figure/1?mode=full#viewer") is None
    )
    assert fetcher("https://example.test/view-large/figure/1?mode=full") is None

    underlying.assert_called_once_with(
        "https://example.test/view-large/figure/1?mode=full"
    )


def test_credentialed_browser_asset_cross_origin_uses_native_context_without_route() -> (
    None
):
    article_url = "https://publisher.example.test/article"
    asset_url = "https://assets.other.test/supplement.pdf"
    page = mock.Mock()
    context = mock.Mock()
    context.new_page.return_value = page
    context.cookies.return_value = []
    context.request.get.return_value = _BrowserResponse(
        asset_url,
        b"%PDF-1.7 browser-owned",
        "application/pdf",
    )
    fetcher = file_fetchers._SharedBrowserFileDocumentFetcher(
        browser_context_seed_getter=lambda: {
            "browser_final_url": article_url,
            "browser_cookies": [
                {
                    "name": "session",
                    "value": "secret",
                    "domain": "publisher.example.test",
                    "path": "/",
                }
            ],
        },
        seed_urls_getter=lambda: [article_url],
    )
    with mock.patch.object(
        fetcher_context,
        "_new_browser_context",
        return_value=(None, context),
    ):
        result = fetcher(asset_url, {"kind": "supplementary"})

    assert result is not None
    assert result["body"] == b"%PDF-1.7 browser-owned"
    assert result["url"] == asset_url
    context.route.assert_not_called()
    page.goto.assert_called_once_with(
        article_url,
        wait_until="domcontentloaded",
        timeout=30000,
    )
    context.request.get.assert_called_once()


def test_browser_file_fetcher_returns_browser_owned_bytes() -> None:
    first_url = "https://publisher.example.test/supplement"

    request_client = mock.Mock()
    request_client.get.return_value = _BrowserResponse(
        first_url,
        b"%PDF-1.7 browser-owned",
        "application/pdf",
    )
    fetcher = file_fetchers._SharedBrowserFileDocumentFetcher(
        browser_context_seed_getter=lambda: {},
        seed_urls_getter=lambda: [first_url],
    )
    fetcher._context = mock.Mock(request=request_client)

    result = fetcher._fetch_with_context_request(first_url, {})

    assert result is not None
    assert result["url"] == first_url
    assert result["body"] == b"%PDF-1.7 browser-owned"
    request_client.get.assert_called_once()


def test_image_fetcher_records_browser_context_exception_diagnostic() -> None:
    image_url = "https://example.test/figure.png"
    fetcher = _SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: {"browser_user_agent": "UnitTestAgent/1.0"},
        seed_urls_getter=lambda: [],
    )

    try:
        with mock.patch.object(
            fetcher_context,
            "_new_browser_context",
            side_effect=RuntimeError("browser context already active"),
        ):
            result = fetcher(image_url, {"kind": "figure"})
    finally:
        fetcher.close()

    failure = fetcher.failure_for(image_url)
    assert result is None
    assert failure is not None
    assert failure["reason"] == "browser_context_error"
    assert failure["error_type"] == "RuntimeError"
    assert failure["error_message"] == "browser context already active"


def test_image_budget_is_shared_by_both_attempts_and_reset_per_image():
    fetcher = image_fetchers._SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: {}, seed_urls_getter=lambda: []
    )
    fetcher._page = mock.Mock()
    with mock.patch.object(fetcher, "_fetch_with_page", return_value=None) as fetch:
        for name in ("one", "two"):
            assert fetcher(f"https://example.test/{name}.png", {}) is None
    first, retry, second, second_retry = [
        call.kwargs["budget"] for call in fetch.call_args_list
    ]
    assert first is retry and second is second_retry and first is not second


def test_browser_image_fetcher_limits_warmup_and_request_to_image_budget() -> None:
    image_url = "https://example.test/figure.png"
    seed_urls = ["https://example.test/article", "https://example.test/extra"]

    class Budget:
        def exhausted(self) -> bool:
            return False

        def timeout_ms(self, requested_ms: int) -> int:
            return min(requested_ms, 1234)

        def loop_deadline(self, _max_seconds: float) -> float:
            return image_fetchers.time.monotonic()

    class RequestClient:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def get(self, url: str, **kwargs):
            self.calls.append({"url": url, **kwargs})
            return _BrowserResponse(
                url,
                b"\x89PNG\r\n\x1a\nbudget-image",
                "image/png",
            )

    class Context:
        def __init__(self) -> None:
            self.request = RequestClient()

        def route(self, pattern: str, handler) -> None:
            assert pattern == "**/*"
            self.route_handler = handler

        def add_cookies(self, _cookies) -> None:
            return None

    class Page:
        def __init__(self) -> None:
            self.url = ""
            self.goto_calls: list[dict[str, object]] = []
            self.fetch_timeouts: list[int] = []

        def goto(self, url: str, **kwargs):
            self.url = url
            self.goto_calls.append({"url": url, **kwargs})
            return None

        def evaluate(self, script, args):
            del script, args
            raise RuntimeError("article page has no matching image")

    page = Page()
    context = Context()
    fetcher = image_fetchers._SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: {},
        seed_urls_getter=lambda: seed_urls,
    )
    fetcher._page = page
    fetcher._context = context

    with mock.patch.object(image_fetchers, "_ImageFetchBudget", return_value=Budget()):
        result = fetcher(image_url, {"kind": "figure"})

    assert result is not None
    assert result["url"] == image_url
    assert result["body"] == b"\x89PNG\r\n\x1a\nbudget-image"
    assert [call["url"] for call in page.goto_calls] == [seed_urls[0]]
    assert all(call["timeout"] == 1234 for call in page.goto_calls)
    assert page.fetch_timeouts == []
    assert [call["url"] for call in context.request.calls] == [image_url]
    assert context.request.calls[0]["timeout"] == 1234


def test_serial_image_and_file_fetchers_share_ready_article_page_until_owner_closes() -> (
    None
):
    article_url = "https://example.test/article"
    image_url = "https://example.test/figure-large.gif"
    file_url = "https://example.test/supplement.pdf"

    class RequestClient:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def get(self, url: str, **kwargs):
            self.calls.append({"url": url, **kwargs})
            return _BrowserResponse(
                url,
                b"%PDF-1.7 shared-browser-file",
                "application/pdf",
            )

    class Page:
        def __init__(self) -> None:
            self.url = "about:blank"
            self.goto_calls: list[str] = []
            self.close_calls = 0

        def goto(self, url: str, **_kwargs):
            self.url = url
            self.goto_calls.append(url)
            return None

        def close(self) -> None:
            self.close_calls += 1

    class Context:
        def __init__(self) -> None:
            self.request = RequestClient()
            self.page = Page()
            self.new_page_calls = 0
            self.close_calls = 0
            self.added_cookies: list[dict[str, str]] = []
            self.route_handler = None

        def route(self, pattern: str, handler) -> None:
            assert pattern == "**/*"
            self.route_handler = handler

        def add_cookies(self, cookies) -> None:
            self.added_cookies.extend(list(cookies))

        def new_page(self) -> Page:
            self.new_page_calls += 1
            return self.page

        def close(self) -> None:
            self.close_calls += 1

    context = Context()
    manager = mock.Mock()
    ready_calls: list[tuple[object, object, str]] = []
    shared_session = fetcher_context._SharedBrowserPageSession(
        preserve_seed_page=True,
        seed_page_ready_waiter=lambda page, active_context, seed_url: (
            ready_calls.append((page, active_context, seed_url)) or True
        ),
    )
    runtime_context = RuntimeContext(env={})
    previous_session = fetcher_context._replace_runtime_shared_page_session(
        runtime_context,
        shared_session,
    )
    seed = {
        "browser_cookies": [
            {
                "name": "session",
                "value": "latest",
                "domain": ".example.test",
                "path": "/",
            }
        ],
        "browser_final_url": article_url,
    }
    image_fetcher = image_fetchers._SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: seed,
        seed_urls_getter=lambda: [article_url],
        runtime_context=runtime_context,
    )
    image_fetcher._fetch_with_page = mock.Mock(
        return_value={
            "status_code": 200,
            "headers": {"content-type": "image/gif"},
            "body": b"GIF89a-browser-owned",
            "url": image_url,
            "dimensions": {"width": 1, "height": 1},
        }
    )
    file_fetcher = file_fetchers._SharedBrowserFileDocumentFetcher(
        browser_context_seed_getter=lambda: seed,
        seed_urls_getter=lambda: [article_url],
        runtime_context=runtime_context,
    )

    with mock.patch.object(
        fetcher_context,
        "_new_browser_context",
        return_value=(manager, context),
    ) as new_context:
        assert (
            image_fetcher.requires_caller_thread and file_fetcher.requires_caller_thread
        )
        assert context.new_page_calls == 0
        image_result = image_fetcher(image_url, {"kind": "figure"})
        file_result = file_fetcher(
            file_url,
            {"kind": "supplementary", "referer_url": article_url},
        )
        image_fetcher.close()
        file_fetcher.close()

    assert image_result is not None
    assert file_result is not None
    new_context.assert_called_once()
    assert context.new_page_calls == 1
    assert context.page.goto_calls == [article_url]
    assert ready_calls == [(context.page, context, article_url)]
    assert context.added_cookies == seed["browser_cookies"]
    assert [call["url"] for call in context.request.calls] == [file_url]
    assert context.request.calls[0]["headers"]["Referer"] == article_url
    assert file_result["body"] == b"%PDF-1.7 shared-browser-file"
    assert context.page.close_calls == 0
    assert context.close_calls == 0
    manager.close.assert_not_called()

    fetcher_context._restore_runtime_shared_page_session(
        runtime_context,
        shared_session,
        previous_session,
    )
    shared_session.close()
    shared_session.close()
    runtime_context.close()
    assert context.page.close_calls == 1
    assert context.close_calls == 0
    manager.close.assert_called_once()


def test_image_fetcher_does_not_navigate_shared_article_page_to_failed_asset() -> None:
    article_url = "https://example.test/article"
    image_url = "https://example.test/figure-large.gif"
    page = mock.Mock()
    page.url = article_url
    context = mock.Mock()
    shared_session = fetcher_context._SharedBrowserPageSession(preserve_seed_page=True)
    shared_session.bind(manager=None, context=context, page=page)
    shared_session.mark_seed_ready(article_url)
    runtime_context = RuntimeContext(env={})
    previous_session = fetcher_context._replace_runtime_shared_page_session(
        runtime_context,
        shared_session,
    )
    fetcher = image_fetchers._SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: {"browser_final_url": article_url},
        seed_urls_getter=lambda: [article_url],
        runtime_context=runtime_context,
    )
    fetcher._context = context
    fetcher._page = page

    with (
        mock.patch.object(
            fetcher, "_payload_from_warmed_article_image", return_value=None
        ),
        mock.patch.object(fetcher, "_payload_from_page_fetch_url", return_value=None),
        mock.patch.object(fetcher, "_payload_from_context_request", return_value=None),
    ):
        result = fetcher._fetch_with_page(
            page, image_url, budget=image_fetchers._ImageFetchBudget()
        )

    assert result is None
    page.goto.assert_not_called()
    fetcher_context._restore_runtime_shared_page_session(
        runtime_context,
        shared_session,
        previous_session,
    )
    shared_session.close()
    runtime_context.close()


def test_shared_page_session_closes_partial_context_when_page_creation_fails() -> None:
    image_url = "https://example.test/figure-large.gif"
    context = mock.Mock()
    context.new_page.side_effect = RuntimeError("page creation failed")
    manager = mock.Mock()
    shared_session = fetcher_context._SharedBrowserPageSession(preserve_seed_page=True)
    runtime_context = RuntimeContext(env={})
    previous_session = fetcher_context._replace_runtime_shared_page_session(
        runtime_context,
        shared_session,
    )
    fetcher = image_fetchers._SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: {},
        seed_urls_getter=lambda: ["https://example.test/article"],
        runtime_context=runtime_context,
    )

    with mock.patch.object(
        fetcher_context,
        "_new_browser_context",
        return_value=(manager, context),
    ):
        result = fetcher(image_url, {"kind": "figure"})

    assert result is None
    context.close.assert_not_called()
    manager.close.assert_called_once()
    fetcher_context._restore_runtime_shared_page_session(
        runtime_context,
        shared_session,
        previous_session,
    )
    shared_session.close()
    runtime_context.close()


def test_memoized_image_fetcher_preserves_caller_thread_requirement() -> None:
    inner_fetcher = mock.Mock()
    inner_fetcher.requires_caller_thread = True
    inner_fetcher.browser_backend = "scrapling"
    fetcher = _MemoizedImageDocumentFetcher(inner_fetcher)

    assert fetcher.requires_caller_thread is True


def test_file_fetcher_forwards_explicit_asset_referer() -> None:
    file_url = "https://assets.example.test/supplement.docx"
    referer_url = "https://publisher.example.test/article/10.1000/example/data"
    request_client = mock.Mock()
    request_client.get.return_value = _BrowserResponse(
        file_url,
        b"PK\x03\x04browser-owned-docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    fetcher = _SharedBrowserFileDocumentFetcher(
        browser_context_seed_getter=lambda: {},
        seed_urls_getter=lambda: [],
    )
    fetcher._context = mock.Mock(request=request_client)

    result = fetcher._fetch_with_context_request(
        file_url,
        {"kind": "supplementary", "referer_url": referer_url},
    )

    assert result is not None
    assert result["url"] == file_url
    assert result["body"] == b"PK\x03\x04browser-owned-docx"
    request_client.get.assert_called_once_with(
        file_url,
        headers={
            "Accept": "*/*",
            "Referer": referer_url,
        },
        timeout=60000,
    )


@pytest.mark.parametrize("provider", ["wiley", "pnas", "science", None])
@pytest.mark.parametrize("size", [(22, 15), (11, 17), (519, 112)])
def test_wiley_formula_policy_is_per_call(provider, size, tmp_path) -> None:
    from paper_fetch.providers.browser_runtime.types import BrowserRuntimeConfig

    config = (
        BrowserRuntimeConfig(provider, "10.1029/test", tmp_path, True, None)
        if provider
        else None
    )
    fetcher = image_fetchers._SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: {},
        seed_urls_getter=lambda: [],
        browser_options=fetcher_context.BrowserDocumentFetcherOptions(
            runtime_config=config
        ),
    )
    page = mock.Mock()
    url = "https://example.test/image.png"
    calls = []

    def evaluate(script, args):
        calls.append(args)
        width, height = size
        accepted = args[3] or (width >= args[1] and height >= args[2])
        return {
            "found": True,
            "ok": accepted,
            "reason": "target_image_not_loaded",
            "url": url,
            "contentType": "image/png",
            "bodyB64": base64.b64encode(b"\x89PNG\r\n\x1a\nimage").decode(),
            "width": width,
            "height": height,
        }

    page.goto.return_value = None
    page.evaluate.side_effect = evaluate
    # End unsuccessful polling without spending the real download budget.
    page.wait_for_timeout.side_effect = RuntimeError("stop test polling")
    fetcher._page = page
    with (
        mock.patch.object(fetcher, "_ensure_page", return_value=page),
        mock.patch.object(fetcher, "_sync_context_cookies"),
        mock.patch.object(fetcher, "_warm_seed_urls"),
        mock.patch.object(fetcher, "_payload_from_page_fetch_url", return_value=None),
        mock.patch.object(fetcher, "_payload_from_context_request", return_value=None),
        mock.patch.object(fetcher, "_wait_for_primary_image", return_value=None),
    ):
        for asset in ({"kind": "formula"}, {"kind": "figure"}, {}):
            calls.clear()
            page.wait_for_timeout.reset_mock()
            result = fetcher(url, asset)
            small = provider in {"wiley", "pnas"} and asset.get("kind") == "formula"
            target_match = provider == "pnas" or (
                provider == "wiley" and asset.get("kind") == "figure"
            )
            assert all(
                args == [url, 80, 80, small, target_match, 64_000_000] for args in calls
            )
            assert (result is not None) == (small or size == (519, 112))
            if result is not None:
                assert result["dimensions"] == {"width": size[0], "height": size[1]}
                page.wait_for_timeout.assert_not_called()
            assert (fetcher._min_width, fetcher._min_height) == (80, 80)


@pytest.mark.parametrize("size", [(22, 15), (11, 17), (519, 112)])
def test_small_formula_policy_reaches_readiness_and_canvas(size) -> None:
    fetcher = image_fetchers._SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: {},
        seed_urls_getter=lambda: [],
    )
    page = mock.Mock()
    fetcher._page = page
    url = "https://example.test/formula.png"
    width, height = size
    info = {"ready": True, "src": url, "width": width, "height": height}
    page.evaluate.side_effect = [
        info,
        {
            "ok": True,
            "url": url,
            "width": width,
            "height": height,
            "bodyB64": base64.b64encode(b"\x89PNG\r\n\x1a\nformula").decode(),
        },
    ]
    with (
        mock.patch.object(
            fetcher, "_payload_from_warmed_article_image", return_value=None
        ) as warm,
        mock.patch.object(fetcher, "_payload_from_page_fetch_url", return_value=None),
        mock.patch.object(fetcher, "_payload_from_context_request", return_value=None),
        mock.patch.object(page, "goto", return_value=None) as navigate,
    ):
        result = fetcher._fetch_with_page(
            page,
            url,
            budget=image_fetchers._ImageFetchBudget(),
            allow_small_formula=True,
        )
    assert result["dimensions"] == {"width": width, "height": height}
    assert navigate.call_args.kwargs["wait_until"] == "commit"
    assert warm.call_args.kwargs["allow_small_formula"] is True
    assert page.evaluate.call_args_list[0].args[1] == [80, 80, url, True, False]
    assert page.evaluate.call_args_list[1].args[1] == [
        url,
        80,
        80,
        True,
        False,
        64_000_000,
    ]
    page.wait_for_timeout.assert_not_called()


@pytest.mark.parametrize("path", ["article", "canvas"])
@pytest.mark.parametrize("invalid", ["placeholder", "non_image"])
@pytest.mark.parametrize(
    "policy", [{"allow_small_formula": True}, {"require_target_match": True}]
)
def test_small_formula_keeps_payload_validation(path, invalid, policy) -> None:
    fetcher = image_fetchers._SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: {},
        seed_urls_getter=lambda: [],
    )
    url = "https://example.test/formula.png"
    page = mock.Mock()
    page.evaluate.return_value = {
        "ok": True,
        "found": True,
        "url": "https://example.test/blank.gif" if invalid == "placeholder" else url,
        "contentType": "image/png",
        "width": 22,
        "height": 15,
        "bodyB64": base64.b64encode(
            b"<html>Access denied</html>"
            if invalid == "non_image"
            else b"\x89PNG\r\n\x1a\nimage"
        ).decode(),
    }
    if path == "article":
        result = fetcher._payload_from_warmed_article_image(
            page, url, budget=image_fetchers._ImageFetchBudget(), **policy
        )
    else:
        result = fetcher._payload_from_loaded_image(page, {"src": url}, **policy)
    assert result is None


@pytest.mark.parametrize("path", ["article", "canvas", "readiness"])
@pytest.mark.parametrize(
    "reason,found,width,height",
    [
        ("target_image_not_loaded", True, 22, 15),
        ("target_image_not_loaded", True, 0, 15),
        ("target_image_not_loaded", True, 22, 0),
        ("target_image_not_found", False, 640, 480),
    ],
)
def test_small_formula_rejects_unready_or_missing_target(
    path, reason, found, width, height
) -> None:
    fetcher = image_fetchers._SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: {},
        seed_urls_getter=lambda: [],
    )
    url = "https://example.test/formula.png"
    page = mock.Mock()
    page.url = "https://example.test/article"
    page.evaluate.return_value = {
        "ok": False,
        "ready": False,
        "found": found,
        "reason": reason,
        "width": width,
        "height": height,
        "url": url,
        "imageCount": 2,
    }
    page.wait_for_timeout.side_effect = RuntimeError("stop test polling")
    with mock.patch.object(fetcher, "_payload_from_page_fetch_url", return_value=None):
        if path == "article":
            result = fetcher._payload_from_warmed_article_image(
                page,
                url,
                budget=image_fetchers._ImageFetchBudget(),
                allow_small_formula=True,
            )
        elif path == "canvas":
            result = fetcher._payload_from_loaded_image(
                page, {"src": url}, allow_small_formula=True
            )
        else:
            result = fetcher._wait_for_primary_image(
                page,
                url,
                budget=image_fetchers._ImageFetchBudget(),
                allow_small_formula=True,
            )
    assert result is None
    if path == "article" and not found:
        page.wait_for_timeout.assert_not_called()


@pytest.mark.parametrize("provider", ["wiley", "pnas", "science", None])
def test_formula_navigation_policy_is_per_call(provider, tmp_path) -> None:
    from paper_fetch.providers.browser_runtime.types import BrowserRuntimeConfig

    config = (
        BrowserRuntimeConfig(provider, "10.1029/test", tmp_path, True, None)
        if provider
        else None
    )
    fetcher = image_fetchers._SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: {},
        seed_urls_getter=lambda: [],
        browser_options=fetcher_context.BrowserDocumentFetcherOptions(
            runtime_config=config
        ),
    )
    url = "https://example.test/formula.png"
    page = mock.Mock()
    fetcher._page = page
    body = b"\x89PNG\r\n\x1a\nformula"
    response = _BrowserResponse(url, body, "image/png")
    page.goto.return_value = response
    with (
        mock.patch.object(fetcher, "_ensure_page", return_value=page),
        mock.patch.object(fetcher, "_sync_context_cookies"),
        mock.patch.object(fetcher, "_warm_seed_urls"),
        mock.patch.object(
            fetcher, "_payload_from_warmed_article_image", return_value=None
        ),
        mock.patch.object(fetcher, "_payload_from_page_fetch_url", return_value=None),
        mock.patch.object(fetcher, "_payload_from_context_request", return_value=None),
        mock.patch.object(
            fetcher,
            "_wait_for_primary_image",
            return_value={"ready": True, "src": url, "width": 22, "height": 15},
        ) as readiness,
        mock.patch.object(response, "body", wraps=response.body) as response_body,
    ):
        order = mock.Mock()
        order.attach_mock(page.goto, "goto")
        order.attach_mock(readiness, "readiness")
        order.attach_mock(response_body, "body")
        for asset in ({"kind": "formula"}, {"kind": "figure"}, {}, {"kind": "formula"}):
            order.reset_mock()
            result = fetcher(url, asset)
            small = provider in {"wiley", "pnas"} and asset.get("kind") == "formula"
            assert result["body"] == body
            figure = provider == "wiley" and asset.get("kind") == "figure"
            assert page.goto.call_args.kwargs["wait_until"] == (
                "commit" if small or figure else "domcontentloaded"
            )
            assert 0 < page.goto.call_args.kwargs["timeout"] <= 10000
            assert [call[0] for call in order.mock_calls] == (
                ["goto", "readiness", "body"] if small or figure else ["goto", "body"]
            )
            if small:
                assert readiness.call_args.kwargs["allow_small_formula"] is True
                assert readiness.call_args.kwargs["require_target_match"] is (
                    provider == "pnas"
                )
            if figure:
                assert readiness.call_args.kwargs["allow_small_formula"] is False
                assert readiness.call_args.kwargs["require_target_match"] is True
                assert (fetcher._min_width, fetcher._min_height) == (80, 80)


@pytest.mark.parametrize("ready", [False, True])
@pytest.mark.parametrize("navigation", ["image", "non_image", "placeholder"])
@pytest.mark.parametrize("figure", [False, True])
def test_formula_navigation_requires_readiness_and_valid_response(
    ready, navigation, figure
) -> None:
    fetcher = image_fetchers._SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: {},
        seed_urls_getter=lambda: [],
    )
    if figure:
        from types import SimpleNamespace

        fetcher._browser_config = SimpleNamespace(provider="wiley")
    url = "https://example.test/formula.png"
    page = mock.Mock()
    fetcher._page = page
    response = _BrowserResponse(
        "https://example.test/blank.gif" if navigation == "placeholder" else url,
        b"<html>Access denied</html>"
        if navigation == "non_image"
        else b"\x89PNG\r\n\x1a\nformula",
        "text/html" if navigation == "non_image" else "image/png",
    )
    page.goto.return_value = response
    page.evaluate.return_value = {
        "ready": ready,
        "src": url,
        "width": 1200 if figure else 22,
        "height": 900 if figure else 15,
    }
    page.wait_for_timeout.side_effect = RuntimeError("stop test polling")
    with (
        mock.patch.object(
            fetcher, "_payload_from_warmed_article_image", return_value=None
        ),
        mock.patch.object(fetcher, "_payload_from_page_fetch_url", return_value=None),
        mock.patch.object(fetcher, "_payload_from_context_request", return_value=None),
        mock.patch.object(
            fetcher, "_payload_from_page_fetch", return_value=None
        ) as export,
        mock.patch.object(response, "body", wraps=response.body) as response_body,
    ):
        result = fetcher._fetch_with_page(
            page,
            url,
            budget=image_fetchers._ImageFetchBudget(),
            allow_small_formula=not figure,
            require_target_match=figure,
        )
    assert (result is not None) == (ready and navigation == "image")
    if not ready:
        response_body.assert_not_called()
        export.assert_not_called()
    else:
        response_body.assert_called_once()
        assert export.call_count == (navigation != "image")


@pytest.mark.parametrize(
    "recovery", ["article", "fetch", "request", "navigation", "canvas"]
)
def test_wiley_figure_target_match_recovery_order(recovery) -> None:
    url = "https://example.test/full.png"
    body = b"\x89PNG\r\n\x1a\nfull"
    fetcher = image_fetchers._SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: {}, seed_urls_getter=lambda: []
    )
    page = mock.Mock()
    fetcher._page = page
    rendered = {
        "ok": True,
        "found": True,
        "url": url,
        "contentType": "image/png",
        "bodyB64": base64.b64encode(body).decode(),
        "width": 1200,
        "height": 900,
    }
    info = {"ready": True, "src": url, "width": 1200, "height": 900}
    page.evaluate.side_effect = [
        rendered if recovery == "article" else {"found": False},
        info,
        rendered,
    ]
    payload = {"body": body, "url": url}
    page.goto.return_value = (
        _BrowserResponse("https://example.test/redirected-full.png", body, "image/png")
        if recovery == "navigation"
        else None
    )
    with (
        mock.patch.object(
            fetcher,
            "_payload_from_page_fetch_url",
            return_value=payload if recovery == "fetch" else None,
        ) as fetch,
        mock.patch.object(
            fetcher,
            "_payload_from_context_request",
            return_value=payload if recovery == "request" else None,
        ) as request,
    ):
        result = fetcher._fetch_with_page(
            page,
            url,
            budget=image_fetchers._ImageFetchBudget(),
            require_target_match=True,
        )
    assert result["body"] == body
    assert fetch.call_count == (
        0 if recovery == "article" else 2 if recovery == "canvas" else 1
    )
    assert request.call_count == (recovery not in {"article", "fetch"})
    assert page.goto.call_count == (recovery in {"navigation", "canvas"})
    assert page.evaluate.call_args_list[0].args[1] == [
        url,
        80,
        80,
        False,
        True,
        64_000_000,
    ]
    if recovery == "canvas":
        assert page.evaluate.call_args_list[1].args[1] == [80, 80, url, False, True]
        assert page.evaluate.call_args_list[2].args[1] == [
            url,
            80,
            80,
            False,
            True,
            64_000_000,
        ]
    if recovery == "navigation":
        assert result["url"] == "https://example.test/redirected-full.png"
    page.wait_for_timeout.assert_not_called()


@pytest.mark.parametrize("provider", ["wiley", "science", "iop", "ieee"])
def test_file_download_mode_is_explicit_and_isolated_from_discovery(provider):
    from types import SimpleNamespace

    for mode in ("context_request", "page_click"):
        fetcher = file_fetchers._SharedBrowserFileDocumentFetcher(
            browser_context_seed_getter=lambda: {},
            seed_urls_getter=lambda: [],
            browser_options=fetcher_context.BrowserDocumentFetcherOptions(
                runtime_config=SimpleNamespace(provider=provider),
                file_fetch_mode=mode,
            ),
        )
        fetcher._context = mock.Mock()
        fetcher._page = mock.Mock()
        with (
            mock.patch.object(
                file_fetchers, "capture_browser_attachment", return_value=None
            ) as click,
            mock.patch.object(
                fetcher, "_fetch_with_context_request", return_value=None
            ) as request,
        ):
            assert fetcher("https://example.test/file", {}) is None
        assert click.call_count == int(mode == "page_click")
        assert request.call_count == int(mode == "context_request")


def test_click_failure_keeps_original_target_and_never_requests_directly():
    from types import SimpleNamespace

    fetcher = file_fetchers._SharedBrowserFileDocumentFetcher(
        browser_context_seed_getter=lambda: {
            "browser_final_url": "https://example.test/article"
        },
        seed_urls_getter=lambda: [],
        browser_options=fetcher_context.BrowserDocumentFetcherOptions(
            runtime_config=SimpleNamespace(provider="science"),
            file_fetch_mode="page_click",
        ),
    )
    fetcher._context = mock.Mock()
    fetcher._page = mock.Mock(url="https://example.test/article")
    fetcher._page.locator.return_value.evaluate_all.return_value = None
    fetcher._page.wait_for_timeout.side_effect = TimeoutError("link missing")
    url = "https://example.test/si.pdf"
    assert fetcher(url, {"source_href": "/si.pdf"}) is None
    diagnostic = fetcher.failure_for(url)
    assert diagnostic["reason"] == "supplement_click_link_missing"
    assert diagnostic["click_page_url"] == "https://example.test/article"
    assert diagnostic["original_href"] == "/si.pdf"
    fetcher._context.request.get.assert_not_called()


@pytest.mark.parametrize(
    ("remaining_ms", "readiness_seconds"), [(2_000, 2.0), (300_000, 60.0)]
)
def test_wiley_panel_re_resolves_control_after_redraw(remaining_ms, readiness_seconds):
    from paper_fetch.providers import _wiley_asset_policy as wiley_asset_policy

    page = mock.Mock()
    link = page.locator.return_value.first.locator.return_value.first
    link.is_visible.return_value = False
    link.wait_for.side_effect = [None, TimeoutError("redraw"), None]
    control = link.locator.return_value.locator.return_value.first
    control.get_attribute.return_value = "false"
    with mock.patch.object(
        wiley_asset_policy,
        "wait_for_atypon_body_dom_ready",
        return_value=BodyDomReadinessResult(
            provider="wiley", attempted=True, ready=True
        ),
    ) as wait_for_body:
        assert (
            wiley_asset_policy._wiley_link(
                page,
                ["https://example.test/si.zip"],
                lambda: remaining_ms,
                lambda _: None,
            )
            is link
        )
    wait_for_body.assert_called_once_with(
        page, "wiley", timeout_seconds=readiness_seconds
    )
    assert control.click.call_count == 2
    assert all(
        call.kwargs["timeout"] <= min(5000, remaining_ms)
        for call in control.click.call_args_list
    )


def test_image_fetcher_memo_preserves_actual_chromium_backend():
    fetcher = image_fetchers._SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: {}, seed_urls_getter=lambda: []
    )
    memo = _MemoizedImageDocumentFetcher(fetcher)
    assert memo.browser_backend == "scrapling"
    memo.close()


@pytest.mark.parametrize(
    "recovery", ["context", "article", "fetch", "navigation", "failed"]
)
def test_pnas_requests_original_bytes_before_page_image_recovery(tmp_path, recovery):
    from paper_fetch.providers.browser_runtime.types import BrowserRuntimeConfig

    url = "https://www.pnas.org/cms/asset/full.png"
    referer = "https://www.pnas.org/doi/full/10.1073/test"
    body = b"\x89PNG\r\n\x1a\noriginal"
    payload = {"body": body, "url": url}
    fetcher = image_fetchers._SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: {"browser_final_url": referer},
        seed_urls_getter=lambda: [referer],
        browser_options=fetcher_context.BrowserDocumentFetcherOptions(
            runtime_config=BrowserRuntimeConfig(
                "pnas", "10.1073/test", tmp_path, True, None
            )
        ),
    )
    page = mock.Mock(url=referer)
    context = mock.Mock()
    context.request.get.return_value = _BrowserResponse(
        url,
        body if recovery == "context" else b"<html>Denied</html>",
        "image/png" if recovery == "context" else "text/html",
        status=200 if recovery == "context" else 403,
    )
    fetcher._context = context
    fetcher._page = page
    with (
        mock.patch.object(
            fetcher,
            "_payload_from_warmed_article_image",
            return_value=payload if recovery == "article" else None,
        ) as warmed,
        mock.patch.object(
            fetcher,
            "_payload_from_page_fetch_url",
            return_value=payload if recovery == "fetch" else None,
        ) as fetched,
        mock.patch.object(
            fetcher, "_wait_for_primary_image", return_value=None
        ) as poll,
    ):
        page.goto.return_value = (
            _BrowserResponse(url, body, "image/png")
            if recovery == "navigation"
            else None
        )
        result = fetcher._fetch_with_page(
            page,
            url,
            budget=image_fetchers._ImageFetchBudget(),
            require_target_match=True,
        )
    assert (result is not None) == (recovery != "failed")
    if result:
        assert result["body"] == body
    context.request.get.assert_called_once()
    assert context.request.get.call_args.kwargs["headers"]["Referer"] == referer
    assert 0 < context.request.get.call_args.kwargs["timeout"] <= 10000
    assert warmed.call_count == int(recovery != "context")
    assert fetched.call_count == int(recovery not in {"context", "article"})
    assert poll.call_count == int(recovery == "failed")
    assert page.goto.call_count == int(recovery in {"navigation", "failed"})


@pytest.mark.parametrize("provider", ["pnas", "annualreviews", "science"])
@pytest.mark.parametrize("download", [False, True])
@pytest.mark.parametrize("explicit", [False, True])
def test_supplementary_browser_budget_does_not_change_html_operation_cap(
    provider, download, explicit, tmp_path
):
    from paper_fetch.providers.browser_runtime.types import BrowserRuntimeConfig
    from paper_fetch.providers.browser_workflow.profile import (
        supplementary_browser_budget,
    )

    env = {"PAPER_FETCH_BROWSER_TIMEOUT_MS": "90000"} if explicit else {}
    timeout_ms = 90_000 if explicit else 120_000
    config = BrowserRuntimeConfig(
        provider, "10.5555/budget", tmp_path, True, None, timeout_ms=timeout_ms
    )
    expected = 180_000 if download and not explicit and provider != "science" else None
    with RuntimeContext(env=env) as context:
        context.start_browser_budget(timeout_ms / 1000)
        active = supplementary_browser_budget(
            config, env, download=download, context=context
        )
        assert active.timeout_ms == timeout_ms
        assert active.browser_budget_ms == expected
        assert context.browser_deadline_monotonic == (
            context.browser_execution_started_at + (expected or timeout_ms) / 1000
        )


def test_oversize_article_canvas_keeps_raw_recovery_and_terminal_canvas_diagnostics():
    from types import SimpleNamespace

    from paper_fetch.asset_budget import AssetBudget, AssetBudgetExceeded

    url = "https://example.test/source.png"
    fetcher = image_fetchers._SharedBrowserImageDocumentFetcher(
        browser_context_seed_getter=lambda: {}, seed_urls_getter=lambda: []
    )
    page = mock.Mock()
    page.evaluate.return_value = {
        "found": True,
        "reason": "asset_pixel_limit_exceeded",
        "width": 8001,
        "height": 8000,
    }
    raw = {"body": b"original", "url": url}
    budget = AssetBudget()
    token = image_fetchers.browser_asset_request.set(
        SimpleNamespace(asset_budget=budget)
    )
    try:
        with mock.patch.object(
            fetcher, "_payload_from_page_fetch_url", return_value=raw
        ):
            assert (
                fetcher._fetch_with_page(
                    page, url, budget=image_fetchers._ImageFetchBudget()
                )
                == raw
            )
        with pytest.raises(AssetBudgetExceeded) as raised:
            fetcher._payload_from_loaded_image(page, {"src": url})
        assert raised.value.diagnostic["pixels"] == 64_008_000
        assert not budget.cancelled
    finally:
        image_fetchers.browser_asset_request.reset(token)

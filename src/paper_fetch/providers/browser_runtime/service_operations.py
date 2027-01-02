"""Async browser business entrypoints; publisher policies remain shared."""

from __future__ import annotations

import asyncio
import time
from dataclasses import asdict, replace
from typing import Any

from .async_policy import run_policy
from .service_transfer import source_inputs_result
from .types import BrowserHtmlFetchOptions, BrowserHtmlReadiness


async def fetch_html(owner, args):
    from ...source_snapshot import SourceInputs, browser_inputs
    from .html_fetcher import fetch_browser_html

    config = replace(owner.config, **args.pop("config"))
    inputs = SourceInputs()
    token = browser_inputs.set(inputs if args.pop("retain_inputs", False) else None)
    owner.runtime.asset_profile = args.pop("asset_profile", None)
    args["readiness"] = BrowserHtmlReadiness(**args["readiness"])
    args["options"] = BrowserHtmlFetchOptions(**args["options"])
    try:
        result = await run_policy(
            fetch_browser_html,
            **args,
            config=config,
            runtime_context=owner.runtime,
        )
        result.diagnostics["browser_runtime_trace"]["engine"] = owner.pages.engine
        return {"html": asdict(result), "inputs": source_inputs_result(inputs)}
    finally:
        browser_inputs.reset(token)


async def fetch_asset(owner, args):
    from ...asset_budget import AssetBudget
    from ...extraction.html.assets.state import AssetFetchResponse
    from ...extraction.html.assets.streaming import (
        AssetRequestContext,
        browser_asset_request,
    )
    from ..browser_workflow.fetchers.context import (
        BrowserDocumentFetcherOptions,
        _BaseBrowserDocumentFetcher,
    )
    from ..browser_workflow.fetchers.file import _SharedBrowserFileDocumentFetcher
    from ..browser_workflow.fetchers.image import _SharedBrowserImageDocumentFetcher

    budget = AssetBudget(**args.get("limits", {}))
    owner.runtime.asset_budget = budget
    options = BrowserDocumentFetcherOptions(
        runtime_config=owner.config,
        file_fetch_mode=args.get("file_fetch_mode", "context_request"),
    )
    fetcher_type = (
        _SharedBrowserFileDocumentFetcher
        if args["kind"] == "file"
        else _SharedBrowserImageDocumentFetcher
    )
    fetcher: _BaseBrowserDocumentFetcher = fetcher_type(
        browser_context_seed_getter=lambda: args.get("seed", {}),
        seed_urls_getter=lambda: args.get("seed_urls", []),
        headless=owner.config.headless,
        runtime_context=owner.runtime,
        browser_options=options,
        **(
            {"min_width": args["min_width"], "min_height": args["min_height"]}
            if args["kind"] == "image"
            else {}
        ),
    )
    if args["kind"] == "wiley_image":
        from .._wiley_page_assets import WileyPageAssetFetcher

        fetcher = WileyPageAssetFetcher(
            assets=[{"url": url} for url in args["allowed_urls"]],
            browser_context_seed_getter=lambda: args.get("seed", {}),
            seed_urls_getter=lambda: args.get("seed_urls", []),
            runtime_context=owner.runtime,
            browser_options=options,
        )
    asset_request = AssetRequestContext(
        headers=None,
        user_agent="",
        browser_context_seed=args.get("seed"),
        browser_cookies=(),
        fetch_policy="browser_only",
        asset_budget=budget,
        staging_dir=owner.root / "business" / "assets",
        provider_name=owner.config.provider,
    )
    token = browser_asset_request.set(asset_request)
    try:
        response = await run_policy(fetcher, args["url"], args["asset"])
        if response is None:
            return {"response": None, "failure": fetcher.failure_for(args["url"])}
        response = AssetFetchResponse.from_mapping(response)
        return {
            "navigation_count": getattr(fetcher, "navigation_count", 0),
            "response": {
                "fields": dict(response),
                "browser_backend": "solverr",
                "final_fetcher": response.final_fetcher,
                "recovery_attempts": response.recovery_attempts,
                "route_diagnostics": response.route_diagnostics,
                "timing": response.timing,
                "filename_hint": response.filename_hint,
            },
        }
    finally:
        browser_asset_request.reset(token)
        await run_policy(fetcher.close)


async def observe_ieee(owner, args):
    import time

    from .._ieee_browser_html import (
        IEEE_BROWSER_HTML_POLL_INTERVAL_MS,
        IEEE_BROWSER_HTML_REST_WAIT_TIMEOUT_MS,
    )
    from .._ieee_browser_readiness import _page_has_article, _RestNotices
    from .._ieee_url import _is_ieee_rest_document_url
    from ..browser_workflow.fetchers.context import runtime_article_page_session

    page = await owner.new_page()
    if args.get("cookies"):
        await page._value.context.add_cookies(args["cookies"])
    notices = _RestNotices()

    def remember(response):
        if _is_ieee_rest_document_url(response.url, args["article_number"]):
            notices.record(response, args["rest_url"])

    page.on("response", remember)
    try:
        await owner.navigate_async(
            page, args["url"], owner.config.timeout_ms, mode="html"
        )
        deadline = min(
            owner.deadline,
            time.monotonic() + IEEE_BROWSER_HTML_REST_WAIT_TIMEOUT_MS / 1000,
        )
        ready = await run_policy(_page_has_article, page, args["article_number"])
        while not ready and time.monotonic() < deadline:
            await asyncio.sleep(
                min(
                    IEEE_BROWSER_HTML_POLL_INTERVAL_MS / 1000,
                    deadline - time.monotonic(),
                )
            )
            ready = await run_policy(_page_has_article, page, args["article_number"])
        snapshot = await owner.snapshot(page)
        snapshot.update(ready=ready, notices=asdict(notices))
        session = runtime_article_page_session(
            owner.runtime, owner.config.provider, create=True
        )
        assert session is not None
        await run_policy(session.close)
        session.bind(manager=None, context=owner.context, page=page)
        await run_policy(session.stage_article, snapshot["url"])
        return snapshot
    finally:
        page.remove_listener("response", remember)


async def read_source(owner, args):
    """Read an arXiv document or file through the native navigation chain."""
    page = await owner.new_page()
    before = len(owner.pages.downloads)
    try:
        response = await owner.navigate_async(
            page,
            args["url"],
            owner.config.timeout_ms,
            mode="file" if args.get("file") else "html",
        )
        if not args.get("file"):
            return await owner.snapshot(page)
        downloads = [
            item
            for item in owner.pages.downloads[before:]
            if item["page"] in page.pages.values()
        ]
        if downloads:
            selected = downloads[-1]
            path = selected["path"]
            result = {
                "path": str(path),
                "url": selected["url"],
                "filename": selected["filename"],
            }
        elif response is not None:
            from uuid import uuid4

            path = owner.root / "downloads" / uuid4().hex
            path.write_bytes(await response._value.body())
            result = {"path": str(path), "url": response.url, "filename": ""}
        else:
            raise RuntimeError(
                "The native session returned no file response or download"
            )
        size = path.stat().st_size
        if args.get("limit") is not None and size > args["limit"]:
            raise RuntimeError(f"Response exceeds {args['limit']} bytes")
        result.update(
            status_code=response.status if response else None,
            headers=response.headers if response else {},
            downloaded_bytes=size,
        )
        return result
    finally:
        await run_policy(page.close)


async def download_pdf(owner, args):
    from uuid import uuid4

    from playwright.async_api import TimeoutError

    from .._ieee_pdf import navigate_stamp_pdf, stamp_article_number
    from .._pdf_browser import _seed_pdf_browser_page
    from .._pdf_request import PdfRequestContext

    page = await owner.new_page()
    if args.get("cookies"):
        await page._value.context.add_cookies(args["cookies"])
    request = PdfRequestContext(
        runtime=owner.runtime,
        provider_name=owner.config.provider,
        expected_identity=args.get("expected_identity"),
        deadline_monotonic=owner.deadline,
    )
    try:
        await run_policy(_seed_pdf_browser_page, page, args.get("seed_urls"), request)
        kwargs = {
            "timeout": max(1, int((owner.deadline - time.monotonic()) * 1000)),
            "wait_until": "domcontentloaded",
        }
        extra: dict[str, Any] = {}
        if stamp_article_number(args["url"]):
            initial, response, download = await run_policy(
                navigate_stamp_pdf,
                page,
                args["url"],
                goto_kwargs=kwargs,
                timeout_ms=kwargs["timeout"],
                expected_identity=args.get("expected_identity"),
                check_cancelled=owner.runtime.raise_if_cancelled,
                diagnostics=extra,
            )
        else:
            before = len(owner.pages.downloads)
            response = await owner.navigate_async(
                page, args["url"], kwargs["timeout"], mode="file"
            )
            download = None
            while time.monotonic() < owner.deadline:
                related = [
                    item
                    for item in owner.pages.downloads[before:]
                    if item["page"] in page.pages.values()
                ]
                if related:
                    download = owner.pages.objects.wrap(related[-1]["download"])
                    extra["browser_download_engine"] = related[-1]["engine"]
                    break
                for candidate in owner.pages.pdf_responses:
                    if any(
                        candidate.frame.parent_frame == native_page.main_frame
                        for native_page in page.pages.values()
                    ):
                        response = owner.pages.objects.wrap(candidate)
                        break
                if response is not None and "application/pdf" in response.headers.get(
                    "content-type", ""
                ):
                    break
                owner.runtime.raise_if_cancelled()
                await asyncio.sleep(min(0.05, owner.deadline - time.monotonic()))
        path = owner.root / "downloads" / uuid4().hex
        if download is not None:
            await run_policy(download.save_as, str(path))
            result = {
                "path": str(path),
                "url": download.url,
                "filename": download.suggested_filename,
            }
        elif response is not None and "application/pdf" in response.headers.get(
            "content-type", ""
        ):

            def read_response():
                from playwright.async_api import Error

                from .navigation import refetch_browser_response

                try:
                    return response.body()
                except Error as error:
                    if "Network.getResponseBody" not in str(error):
                        raise
                    with refetch_browser_response(
                        owner.context, response, timeout_ms=kwargs["timeout"]
                    ) as refreshed:
                        extra["browser_pdf_refetched"] = True
                        return refreshed.body()

            path.write_bytes(await run_policy(read_response))
            result = {"path": str(path), "url": response.url, "filename": ""}
        else:
            raise TimeoutError("The browser returned no PDF download or PDF response")
        result["extra"] = extra
        return result
    finally:
        await run_policy(page.close)

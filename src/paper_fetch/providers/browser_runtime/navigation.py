"""Unified managed navigation and bounded challenge recovery in one context."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import re
import time

from .byparr_adapter import supported_challenge


def navigator_for(page):
    return getattr(getattr(page, "context", None), "__dict__", {}).get(
        "_paper_fetch_navigator"
    )


def navigate_page(
    page, url: str, *, timeout_ms: int | None = None, mode="html", **kwargs
):
    timeout_ms = timeout_ms if timeout_ms is not None else kwargs.pop("timeout", 30000)
    navigator = navigator_for(page)
    if navigator is not None:
        return navigator.navigate(page, url, timeout_ms, mode=mode, **kwargs)
    return page.goto(url, timeout=timeout_ms, **kwargs)


def settle_page_navigation(page, *, timeout_ms):
    navigator = navigator_for(page)
    if navigator is not None:
        navigator.settle(page, timeout_ms=timeout_ms)


@contextlib.contextmanager
def managed_action(page, *, timeout_ms, mode="file"):
    navigator = navigator_for(page)
    if navigator is None:
        yield
    else:
        with navigator.action(page, timeout_ms=timeout_ms, mode=mode):
            yield


def call_browser_operation(target, method, *args, deadline, cancel_check=None):
    """Bound a Playwright call on its thread even when the renderer stalls."""
    if cancel_check is not None:
        cancel_check()
    if time.monotonic() >= deadline:
        raise TimeoutError(f"Browser {method} deadline exceeded.")

    # The pinned Playwright variants expose the async operation under the
    # generated sync facade. Its dispatcher stays on the caller's thread.
    async_method = getattr(getattr(target, "_impl_obj", None), method, None)
    sync = getattr(target, "_sync", None)
    if not callable(sync) or not inspect.iscoroutinefunction(async_method):
        return getattr(target, method)(*args)

    # Match the generated facade defaults. Invisible's content() has no
    # shadow-DOM argument, while Playwright and Patchright pass None.
    if method == "content" and not args and inspect.signature(async_method).parameters:
        args = (None,)
    elif method == "evaluate" and len(args) == 1:
        args = (*args, None)

    async def wait():
        task = asyncio.create_task(async_method(*args))
        try:
            while True:
                if cancel_check is not None:
                    cancel_check()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"Browser {method} deadline exceeded.")
                finished, _ = await asyncio.wait({task}, timeout=min(0.1, remaining))
                if finished:
                    if cancel_check is not None:
                        cancel_check()
                    return task.result()
        finally:
            if not task.done():
                task.cancel()

    return sync(wait())


def _challenge_payload(navigator, *, body=b"", headers=None, title=""):
    html = (
        body.decode("utf-8", errors="replace") if isinstance(body, bytes) else str(body)
    )
    if navigator.diagnostics.get("backend") == "byparr":
        if not title:
            match = re.search(r"<title\b[^>]*>(.*?)</title>", html, re.I | re.S)
            title = match[1] if match else ""
        return supported_challenge(title=title, html=html, headers=headers)
    if (headers or {}).get("cf-mitigated", "").lower() == "challenge":
        return True
    from scrapling.engines._browsers._base import StealthySessionMixin

    return bool(StealthySessionMixin._detect_cloudflare(html))


def _recover(context, url, *, deadline, page=None):
    navigator = getattr(context, "__dict__", {}).get("_paper_fetch_navigator")
    if navigator is None:
        return False
    remaining_ms = int((deadline - time.monotonic()) * 1000)
    if remaining_ms <= 0:
        return False
    # Preserve an article/seed page used by the caller. The recovery page shares
    # its context, cookies and original request budget; no context is launched.
    recovery = context.new_page()
    try:
        navigate_page(
            recovery, url, timeout_ms=remaining_ms, wait_until="commit", mode="file"
        )
        return True
    finally:
        recovery.close()


def context_get(
    context, url, *, timeout=30000, page=None, recover_challenge=True, **kwargs
):
    deadline = time.monotonic() + timeout / 1000
    navigator = getattr(context, "__dict__", {}).get("_paper_fetch_navigator")
    get = (
        navigator.context_request_get
        if navigator is not None
        and getattr(navigator, "_invisible_session", None) is not None
        else context.request.get
    )
    response = get(url, timeout=timeout, **kwargs)
    if navigator is None or not recover_challenge:
        return response
    headers = response.headers
    if (
        "html" not in headers.get("content-type", "").lower()
        and (headers or {}).get("cf-mitigated", "").lower() != "challenge"
    ):
        return response
    if _challenge_payload(
        navigator, body=response.body(), headers=headers
    ) and _recover(context, url, deadline=deadline, page=page):
        remaining = int((deadline - time.monotonic()) * 1000)
        if remaining > 0:
            response = get(url, timeout=remaining, **kwargs)
    return response


@contextlib.contextmanager
def refetch_browser_response(context, response, *, timeout_ms):
    """Read the original bytes of an already matched, successful browser GET."""
    if response.status != 200 or response.request.method != "GET":
        raise ValueError("Only a complete browser GET can be read again.")
    referer = response.request.header_value("referer")
    refreshed = context.request.get(
        response.url,
        headers={"Referer": referer} if referer else {},
        timeout=timeout_ms,
        max_redirects=0,
    )
    try:
        if refreshed.status != 200:
            raise ValueError(
                f"Browser response refetch returned HTTP {refreshed.status}."
            )
        yield refreshed
    finally:
        refreshed.dispose()


def recover_get_result(page, url, result, *, deadline):
    navigator = navigator_for(page)
    if not isinstance(result, dict) or navigator is None:
        return False
    if not _challenge_payload(
        navigator,
        body=result.get("bodySnippet", result.get("text", "")),
        title=result.get("title", ""),
        headers=result.get("headers"),
    ):
        return False
    return _recover(page.context, url, deadline=deadline, page=page)


def evaluate_get(page, expression, args):
    """Keep the successful browser fetch path and retry one challenged GET."""
    deadline = time.monotonic() + args[1] / 1000
    result = page.evaluate(expression, args)
    if recover_get_result(page, args[0], result, deadline=deadline):
        remaining = int((deadline - time.monotonic()) * 1000)
        if remaining > 0:
            result = page.evaluate(expression, [args[0], remaining, *args[2:]])
    return result


def evaluate_main_world(page, expression: str):
    """Read JavaScript state in the browser page world."""
    return page.evaluate(expression)

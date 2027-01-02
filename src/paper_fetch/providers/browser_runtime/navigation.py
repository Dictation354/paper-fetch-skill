"""Managed navigation and single-attempt browser business reads."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import time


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
    settle = getattr(navigator_for(page), "settle", None)
    if settle is not None:
        settle(page, timeout_ms=timeout_ms)


@contextlib.contextmanager
def managed_action(page, *, timeout_ms, mode="file"):
    action = getattr(navigator_for(page), "action", None)
    if action is None:
        yield
    else:
        with action(page, timeout_ms=timeout_ms, mode=mode):
            yield


def call_browser_operation(
    target, method, *args, deadline, cancel_check=None, **kwargs
):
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
        return getattr(target, method)(*args, **kwargs)

    # Match the generated Playwright facade defaults.
    if method == "content" and not args and inspect.signature(async_method).parameters:
        args = (None,)
    elif method == "evaluate" and len(args) == 1:
        args = (*args, None)

    async def wait():
        task = asyncio.create_task(async_method(*args, **kwargs))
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


def context_get(context, url, *, timeout=30000, recover_challenge=True, **kwargs):
    navigator = getattr(context, "__dict__", {}).get("_paper_fetch_navigator")
    context_request_get = getattr(navigator, "context_request_get", None)
    if context_request_get is not None:
        return context_request_get(url, timeout=timeout, **kwargs)
    return context.request.get(url, timeout=timeout, **kwargs)


@contextlib.contextmanager
def refetch_browser_response(context, response, *, timeout_ms):
    """Read the original bytes of an already matched, successful browser GET."""
    if response.status != 200 or response.request.method != "GET":
        raise ValueError("Only a complete browser GET can be read again.")
    referer = response.request.header_value("referer")
    refreshed = context_get(
        context,
        response.url,
        headers={"Referer": referer} if referer else {},
        timeout=timeout_ms,
        max_redirects=0,
        recover_challenge=False,
    )
    try:
        if refreshed.status != 200:
            raise ValueError(
                f"Browser response refetch returned HTTP {refreshed.status}."
            )
        yield refreshed
    finally:
        refreshed.dispose()


def evaluate_get(page, expression, args):
    """Read a business asset once; challenges never replay the request."""
    return page.evaluate(expression, args)

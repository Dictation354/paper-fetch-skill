"""Cancellation at the Byparr HTTP boundary, without a browser or network."""

import asyncio
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, Mock

import pytest

from paper_fetch.http import RequestCancelledError
from paper_fetch.providers.browser_runtime.api import load_runtime_config
from paper_fetch.providers.browser_runtime.backends.byparr import ByparrManager
from paper_fetch.runtime import RuntimeContext


@pytest.fixture
def manager(tmp_path):
    env = {"XDG_DATA_HOME": str(tmp_path)}
    config = load_runtime_config(env, provider="ams", doi="10.1175/local")
    with RuntimeContext(env=env) as runtime, asyncio.Runner() as runner:
        owner = ByparrManager(config, native_profile=tmp_path, runtime_context=runtime)
        owner.context = Mock(_sync=runner.run)
        owner.context.cookies.return_value = []
        yield owner


def test_cancelled_request_does_not_start_playwright(manager, monkeypatch):
    start = Mock()
    monkeypatch.setattr("playwright.async_api.async_playwright", start)
    manager.runtime_context.fence_commits()
    with pytest.raises(RequestCancelledError):
        manager.context_request_get("https://example.test/", timeout=10000)
    start.assert_not_called()


def test_cancel_waits_for_get_disposal_and_driver_shutdown(manager, monkeypatch):
    events = []

    async def get(*args, **kwargs):
        manager.runtime_context.fence_commits()
        try:
            await asyncio.Event().wait()
        finally:
            events.append("get stopped")

    async def dispose():
        await asyncio.sleep(0)
        events.append("disposed")

    @asynccontextmanager
    async def driver():
        playwright = AsyncMock()
        http = playwright.request.new_context.return_value
        http.get.side_effect = get
        http.dispose.side_effect = dispose
        try:
            yield playwright
        finally:
            await asyncio.sleep(0)
            events.append("driver stopped")

    monkeypatch.setattr("playwright.async_api.async_playwright", driver)
    with pytest.raises(RequestCancelledError):
        manager.context_request_get("https://example.test/", timeout=10000)
    assert events == ["get stopped", "disposed", "driver stopped"]
    manager.context.add_cookies.assert_not_called()

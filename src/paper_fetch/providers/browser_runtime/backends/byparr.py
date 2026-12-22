"""The Byparr native Invisible context used by AMS."""

from __future__ import annotations

import asyncio
import contextlib
import os
import threading
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Any

from ....browser_runtime_policy import BYPARR_PACKAGE_PINS, package_versions
from ....reason_codes import NOT_CONFIGURED
from ...base import ProviderFailure
from ..navigation import call_browser_operation
from ..preparation import PreparationBudget
from ..types import BrowserRuntimeConfig, BrowserRuntimeFailure


def verify_packages() -> None:
    versions = package_versions(backend="byparr")
    if versions != BYPARR_PACKAGE_PINS:
        raise ProviderFailure(
            NOT_CONFIGURED,
            f"Install paper-fetch-skill[browser] for the pinned Byparr packages. Expected {BYPARR_PACKAGE_PINS}, found {versions}.",
        )
    try:
        for name in BYPARR_PACKAGE_PINS:
            import_module(name.replace("-", "_"))
    except (ImportError, OSError) as exc:
        raise ProviderFailure(
            NOT_CONFIGURED, f"Byparr dependency failed to load: {exc}"
        ) from exc


def prepare_executable(config: BrowserRuntimeConfig) -> Path:
    verify_packages()
    from invisible_playwright._engine import resolve_executable

    try:
        return resolve_executable(config.binary_path)
    except Exception as exc:
        raise ProviderFailure(
            NOT_CONFIGURED, f"Invisible executable is unavailable: {exc}"
        ) from exc


def inspect_executable() -> tuple[Path, str, bool]:
    from invisible_core.download import cache_dir_for_seal, engine_status
    from invisible_core.seal import active_seal

    seal = active_seal()
    installed, _ = engine_status(seal)
    return cache_dir_for_seal(seal), seal.tag, installed


def _cookie_parameters(cookies):
    fields = {
        "name",
        "value",
        "url",
        "domain",
        "path",
        "expires",
        "httpOnly",
        "secure",
        "sameSite",
    }
    result = []
    for cookie in cookies:
        item = {key: value for key, value in cookie.items() if key in fields}
        if item.get("sameSite") == "None" and not item.get("secure"):
            item.pop("sameSite")
        result.append(item)
    return result


@dataclass(frozen=True)
class _HttpResponse:
    status: int
    headers: dict[str, str]
    url: str
    content: bytes

    def body(self) -> bytes:
        return self.content

    def dispose(self) -> None:
        # The Playwright request context has already been disposed.
        pass


async def _request_get(url, cookies, timeout, budget: PreparationBudget, **kwargs):
    from playwright.async_api import async_playwright

    in_flight = False

    async def request():
        nonlocal in_flight
        async with async_playwright() as playwright:
            budget.check()
            http = await playwright.request.new_context(
                storage_state={"cookies": cookies, "origins": []}
            )
            try:
                budget.check()
                in_flight = True
                response = await http.get(url, timeout=timeout, **kwargs)
                return (
                    _HttpResponse(
                        response.status,
                        response.headers,
                        response.url,
                        await response.body(),
                    ),
                    (await http.storage_state())["cookies"],
                )
            finally:
                in_flight = False
                await http.dispose()

    task = asyncio.create_task(request())
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=min(0.05, budget.remaining()))
        budget.check()
    except BaseException:
        # Let driver startup finish so __aexit__ can stop it. Only interrupt
        # the HTTP operation, never disposal or driver shutdown.
        if in_flight:
            task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await asyncio.wait_for(task, timeout=5)
        raise
    return task.result()


class ByparrManager:
    def __init__(
        self,
        config: BrowserRuntimeConfig,
        *,
        native_profile: Path,
        runtime_context: Any = None,
    ) -> None:
        self.config = config
        self.native_profile = native_profile
        self.runtime_context = runtime_context
        self.owner_thread = threading.get_ident()
        self.session: Any = None
        self.context: Any = None
        self.diagnostics: dict[str, Any] = {
            "provider": config.provider,
            "doi": config.doi,
            "backend": config.backend,
            "engine": "invisible",
            "headless": config.headless,
            "context_reused": False,
            "navigations": [],
        }

    def _check_owner(self) -> None:
        if threading.get_ident() != self.owner_thread:
            raise RuntimeError("Byparr must be used on its owning thread.")

    def _budget(self, timeout_ms: int) -> PreparationBudget:
        return PreparationBudget(
            timeout_ms / 1000, self.runtime_context, backend="byparr"
        )

    def new_context(self) -> Any:
        self._check_owner()
        if self.context is not None:
            return self.context
        budget = self._budget(self.config.timeout_ms)
        budget.check()
        executable = prepare_executable(self.config)
        from invisible_playwright import InvisiblePlaywright

        budget.check()
        env = (
            self.runtime_context.env if self.runtime_context is not None else os.environ
        )
        self.session = InvisiblePlaywright(
            binary_path=str(executable),
            profile_dir=self.native_profile,
            headless=self.config.headless,
            humanize=False,
            timezone=env.get("BROWSER_TIMEZONE", "auto"),
            locale=env.get("BROWSER_LOCALE", "auto"),
            extra_prefs={"pdfjs.disabled": True, "devtools.jsonview.enabled": False},
        )
        try:
            self.context = self.session.__enter__()
            self.context._paper_fetch_navigator = self
            original_add_cookies = self.context.add_cookies
            self.context.add_cookies = lambda cookies: original_add_cookies(
                _cookie_parameters(cookies)
            )
            original_storage_state = self.context.storage_state

            def storage_state():
                state = original_storage_state()
                # The pinned transport reports cookies only. Include the open
                # origins in paper-fetch's state digest as the old profile did.
                origins = {}
                for page in self.context.pages:
                    if page.url.startswith(("http://", "https://")):
                        with contextlib.suppress(Exception):
                            origin = page.evaluate(
                                "() => ({origin: location.origin, localStorage: Object.entries(localStorage).map(([name, value]) => ({name, value}))})"
                            )
                            origins[origin["origin"]] = origin
                state["origins"] = list(origins.values())
                return state

            self.context.storage_state = storage_state
            budget.check()
            return self.context
        except BaseException:
            self.close()
            raise

    def navigate(
        self,
        page,
        url: str,
        timeout_ms: int,
        *,
        mode="html",
        wait_until=None,
        referer=None,
    ):
        self._check_owner()
        from invisible_playwright._pw._impl._sync_base import mapping
        from invisible_playwright.sync_api import Error, TimeoutError

        budget = self._budget(timeout_ms)
        record = {"url": url, "mode": mode, "stage": "navigation"}
        self.diagnostics["navigations"].append(record)

        def download_started(download):
            record.update(download_started=True, download_url=download.url)

        page.on("download", download_started)
        try:
            response = mapping.from_maybe_impl(
                call_browser_operation(
                    page,
                    "goto",
                    url,
                    deadline=budget.deadline,
                    cancel_check=budget.check,
                    timeout=max(1, int(budget.remaining() * 1000)),
                    waitUntil=wait_until,
                    referer=referer,
                )
            )
            if response is not None:
                record.update(response_status=response.status, final_url=response.url)
            return response
        except TimeoutError as exc:
            raise BrowserRuntimeFailure("byparr_timeout", str(exc)) from exc
        except Error as exc:
            if "Download is starting" in str(exc) or record.get("download_started"):
                record["download_started"] = True
                return None
            raise
        finally:
            page.remove_listener("download", download_started)

    def context_request_get(self, url: str, *, timeout: int, **kwargs):
        """Use the shared Playwright HTTP lane with a snapshot of native cookies."""
        self._check_owner()
        budget = self._budget(timeout)
        budget.check()
        cookies = _cookie_parameters(self.context.cookies())
        for cookie in cookies:
            cookie.setdefault("sameSite", "Lax")
        timeout = max(1, int(budget.remaining() * 1000))

        response, cookies = self.context._sync(
            _request_get(url, cookies, timeout, budget, **kwargs)
        )
        budget.check()
        if cookies:
            self.context.add_cookies(cookies)
        return response

    def close(self) -> None:
        self._check_owner()
        if self.session is not None:
            try:
                self.session.__exit__(None, None, None)
                self.diagnostics["session_closed"] = True
            finally:
                self.session = self.context = None

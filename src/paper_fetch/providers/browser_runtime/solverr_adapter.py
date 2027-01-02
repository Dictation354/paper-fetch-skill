"""Version-locked runtime and passive observation hooks for Solverr 1.11.0.

Installed only in the private service interpreter. The verified source cache
is never edited. Engine selection, request validation and solving remain in
Solverr's /v1 controller.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from playwright.async_api import Browser, Playwright, Response

    from .native_service import PageSlot

from .async_policy import PolicyObjects


class NativePages:
    def __init__(self, root: Path):
        self.root = root
        self.objects = PolicyObjects()
        self.contexts: dict[str, Any] = {}
        self.browsers: dict[str, Browser] = {}
        self.drivers: dict[str, Any] = {}
        self.slots: dict[str, PageSlot] = {}
        self.active_slot: PageSlot | None = None
        self.engine: str | None = None
        self.response: dict[int, Response] = {}
        self.documents: list[dict[str, Any]] = []
        self.pdf_responses: list[Response] = []
        self.downloads: list[dict[str, Any]] = []
        self.saved_downloads: set[asyncio.Task[None]] = set()
        self.playwright: Playwright | None = None
        self.actual_timeout_ms: int | None = None
        self.attempts: list[dict[str, Any]] = []

    async def attach_chrome(self, driver):
        from playwright.async_api import async_playwright

        if self.playwright is None:
            self.playwright = await async_playwright().start()
        address = driver.options.debugger_address
        if not address.startswith("127.0.0.1:"):
            raise RuntimeError("Solverr CDP must listen on loopback")
        browser = await self.playwright.chromium.connect_over_cdp(
            "http://" + address, is_local=True, artifacts_dir=self.root / "downloads"
        )
        self.browsers["chrome"] = browser
        self.drivers["chrome"] = driver
        await self.attach("chrome", browser.contexts[0])

    async def attach(self, engine, context):
        self.contexts[engine] = context
        context.on("response", lambda response: self.observe_response(engine, response))
        context.on("page", lambda page: self.watch_page(engine, page))
        for page in context.pages:
            self.watch_page(engine, page)
        if self.active_slot is not None:
            await self.select(engine)

    def observe_response(self, engine, response):
        if not response.request.is_navigation_request():
            return
        with contextlib.suppress(Exception):
            page = response.frame.page
            if "application/pdf" in response.headers.get("content-type", ""):
                self.pdf_responses.append(response)
            main = response.frame == page.main_frame
            self.documents.append(
                {
                    "engine": engine,
                    "url": response.url,
                    "status": response.status,
                    "main_frame": main,
                }
            )
            if main:
                self.response[id(page)] = response

    def watch_page(self, engine, page):
        def downloaded(download):
            path = self.root / "downloads" / f"file-{len(self.downloads)}"
            record = {
                "engine": engine,
                "page": page,
                "download": download,
                "path": path,
                "url": download.url,
                "filename": download.suggested_filename,
            }
            self.downloads.append(record)
            task = asyncio.create_task(download.save_as(path))
            self.saved_downloads.add(task)
            original_delete = download.delete

            async def saved_path():
                await asyncio.shield(task)
                return str(path)

            async def saved_copy(destination):
                await asyncio.shield(task)
                await asyncio.to_thread(shutil.copyfile, path, destination)

            async def delete_after_capture():
                # Stealth deletes its own downloaded copy at the end of /v1.
                # Finish preserving the browser's bytes before that cleanup.
                await asyncio.shield(task)
                await original_delete()

            download.delete = delete_after_capture
            download.path = saved_path
            download.save_as = saved_copy

        page.on("download", downloaded)

    async def select(self, engine):
        slot = self.active_slot
        assert slot is not None
        context = self.contexts[engine]
        page = slot.pages.get(engine)
        if page is None or page.is_closed():
            page = await context.new_page()
            slot.pages[engine] = page
        slot.bind(engine, page)
        await self.activate(engine, page)

    async def close_business_page(self, engine, page):
        context = self.contexts[engine]
        remaining = [
            item for item in context.pages if item is not page and not item.is_closed()
        ]
        parked = remaining[0] if remaining else await context.new_page()
        # Leave the native session pointing to a live tab before its next borrow.
        await self.activate(engine, parked)
        await page.close()

    async def activate(self, engine, page):
        context = self.contexts[engine]
        if engine == "chrome":
            cdp = await context.new_cdp_session(page)
            try:
                target = (await cdp.send("Target.getTargetInfo"))["targetInfo"][
                    "targetId"
                ]
            finally:
                await cdp.detach()
            await asyncio.to_thread(self.drivers[engine].switch_to.window, target)
        else:
            import flaresolverr_service as service

            session = service.STEALTH_ENGINE.session_store.sessions.get("paper-fetch")
            if session is not None:
                session.payload.page = page

    async def finish(self):
        await self.objects.drain()
        if self.saved_downloads:
            pending = tuple(self.saved_downloads)
            self.saved_downloads.difference_update(pending)
            await asyncio.gather(*pending)


def install(settings: dict, pages: NativePages):
    """Configure paths/profiles, attach observers, and observe the chosen result."""
    import undetected_chromedriver as uc
    import utils
    from async_runtime import get_runtime

    runtime = get_runtime()
    root = pages.root
    (root / "downloads").mkdir(mode=0o700)
    import json

    from .paths import _atomic_write_json

    preferences = Path(settings["profile"]) / "Default" / "Preferences"
    stored = (
        json.loads(preferences.read_text(encoding="utf-8"))
        if preferences.exists()
        else {}
    )
    stored.setdefault("plugins", {})["always_open_pdf_externally"] = True
    stored.setdefault("session", {})["restore_on_startup"] = 5
    _atomic_write_json(preferences, stored)
    driver = root / ("chromedriver.exe" if os.name == "nt" else "chromedriver")
    shutil.copyfile(settings["driver"], driver)
    driver.chmod(0o700)
    utils.PATCHED_DRIVER_PATH = str(driver)
    utils.get_chrome_exe_path = lambda: settings["chrome"]
    utils.get_chrome_major_version = lambda: settings["version"].split(".")[0]
    uc.Patcher.data_path = str(root)
    if sys.platform == "darwin" or (
        sys.platform == "linux" and os.environ.get("DISPLAY")
    ):
        # Native Chrome's headless flag works on macOS; Linux's virtual display
        # is neither available nor needed there. A Linux host can already own
        # the display (including a read-only mounted /tmp/.X11-unix); that
        # display belongs to the host and must not be started/stopped here.
        utils.start_xvfb_display = lambda: None

    if os.name != "nt":
        # Native uc launches Chrome detached. Record its actual process group at
        # that native launch boundary; ancestry alone cannot find it afterwards.
        original_detached = uc.start_detached
        owned_groups = set()

        def detached(*args, **kwargs):
            pid = original_detached(*args, **kwargs)
            if os.getpgid(pid) != pid:
                raise RuntimeError(
                    "Native detached Chrome did not own its process group"
                )
            owned_groups.add(pid)
            _atomic_write_json(root / "owned-process-groups.json", sorted(owned_groups))
            return pid

        uc.start_detached = detached

    profile = None

    class ProfileChrome(uc.Chrome):
        def __init__(self, *args, **kwargs):
            options = kwargs["options"]
            for argument in ("--ignore-certificate-errors", "--ignore-ssl-errors"):
                options.arguments.remove(argument)
            options.accept_insecure_certs = False
            kwargs["user_data_dir"] = profile
            super().__init__(*args, **kwargs)
            if self.capabilities["acceptInsecureCerts"]:
                self.quit()
                raise RuntimeError("Solverr must verify server certificates")

    uc.Chrome = ProfileChrome
    original_build = utils.get_webdriver

    def build(proxy=None):
        browser = original_build(proxy)
        if profile is None:
            return browser
        try:
            runtime.run(pages.attach_chrome(browser))
        except BaseException:
            browser.quit()
            raise
        return browser

    utils.get_webdriver = build

    if settings["stealth"]:
        from engines import stealth_engine

        class PersistentInvisible(stealth_engine.InvisiblePlaywright):
            def __init__(self, **kwargs):
                kwargs["extra_prefs"] = {
                    **kwargs.get("extra_prefs", {}),
                    "pdfjs.disabled": True,
                }
                super().__init__(
                    profile_dir=settings["stealth_profile"],
                    binary_path=settings["stealth_executable"],
                    **kwargs,
                )

            async def __aenter__(self):
                context = await super().__aenter__()
                await pages.attach("stealth", context)

                class PersistentBrowser:
                    async def new_context(self):
                        return context

                return PersistentBrowser()

        stealth_engine.InvisiblePlaywright = PersistentInvisible
        original_start = stealth_engine.StealthContext.start

        async def start(context):
            await original_start(context)
            if pages.active_slot is not None:
                context.page = pages.active_slot.pages["stealth"]

        stealth_engine.StealthContext.start = start

    # SessionStore captures build at import. Only the native startup probe
    # uses a temporary profile without business pages.
    import flaresolverr_service as service

    utils.get_current_platform()
    service.test_browser_installation()
    profile = settings["profile"]

    for engine in service._available_engines().values():
        original_solve = engine.solve
        original_borrow = engine._sessions.borrow

        def borrow(*args, _borrow=original_borrow, _engine=engine, **kwargs):
            session, fresh = _borrow(*args, **kwargs)
            try:
                if pages.active_slot is not None:
                    runtime.run(pages.select(_engine.name))
                    pages.engine = _engine.name
            except BaseException:
                _engine._sessions.give_back(session)
                raise
            return session, fresh

        engine._sessions.borrow = borrow

        def observed_solve(
            req, method, timeout, *, _solve=original_solve, _engine=engine
        ):
            pages.actual_timeout_ms = req.maxTimeout
            pages.attempts.append({"engine": _engine.name, "timeout_seconds": timeout})
            result = _solve(req, method, timeout)
            result._paper_fetch_engine = _engine.name
            return result

        engine.solve = observed_solve

    original_resolution = service._to_challenge_resolution

    def resolution(result):
        pages.engine = result._paper_fetch_engine
        if pages.active_slot is not None:
            runtime.run(pages.select(pages.engine))
        return original_resolution(result)

    service._to_challenge_resolution = resolution
    return runtime, service

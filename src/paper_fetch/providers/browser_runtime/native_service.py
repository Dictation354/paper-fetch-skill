"""Finite paper-fetch business operations in native Solverr-owned sessions."""

from __future__ import annotations

import asyncio
import contextlib
import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .async_policy import PolicyObject, await_browser, run_policy
from .paths import _atomic_write_json
from .solverr_adapter import NativePages, install
from .types import BrowserRuntimeConfig, BrowserRuntimeFailure


class PageSlot(PolicyObject):
    def __init__(self, owner, key):
        self.owner = owner
        self.key = key
        self.pages = {}
        super().__init__(owner.pages.objects, None)

    def bind(self, engine, page):
        if self._value is None:
            self._value = page
            self._objects.objects[id(page)] = self
        elif self._value is not page:
            self.rebind(page)
        self.owner.context.bind(engine)

    def close(self):
        for engine, page in self.pages.items():
            if not page.is_closed():
                await_browser(self.owner.pages.close_business_page(engine, page))
        self.owner.pages.slots.pop(self.key, None)
        if self.owner.pages.active_slot is self:
            self.owner.pages.active_slot = None

    def goto(self, url, **kwargs):
        return self.owner.navigate(self, url, kwargs.pop("timeout", 30000), **kwargs)


class LocalContext(PolicyObject):
    def __init__(self, owner):
        self.owner = owner
        super().__init__(owner.pages.objects, None)
        self._paper_fetch_navigator = owner

    def bind(self, engine):
        value = self.owner.pages.contexts[engine]
        if self._value is None:
            self._value = value
            self._objects.objects[id(value)] = self
        elif self._value is not value:
            self.rebind(value)

    def new_page(self):
        return await_browser(self.owner.new_page())


class BusinessSession:
    def __init__(self, root, settings, pages, native):
        from ...runtime import RuntimeContext

        self.root, self.settings, self.pages, self.native = (
            root,
            settings,
            pages,
            native,
        )
        self.context = LocalContext(self)
        self.diagnostics = {
            "backend": "solverr",
            "browser_backend": "solverr",
            "chromium_version": settings["version"],
            "solverr_version": "1.11.0",
            "navigations": [],
        }
        self.endpoint = ""
        self.config = BrowserRuntimeConfig(
            **{
                **settings["config"],
                **{
                    key: Path(value)
                    for key, value in settings["config"].items()
                    if value is not None
                    and key
                    in {
                        "artifact_dir",
                        "profile_dir",
                        "user_data_dir",
                        "browser_cache_dir",
                    }
                },
            }
        )

        class ServiceRuntime(RuntimeContext):
            _solverr_service = True

            def new_browser_context_for_runtime_config(runtime, config):
                return self.context

            def browser_profile_diagnostics(runtime, context):
                return dict(self.diagnostics)

        self.runtime = ServiceRuntime(
            download_dir=root / "business", artifact_mode="all"
        )
        self.lease = None
        self.next_slot = 0
        self.deadline = float("inf")
        self.runtime.cancel_check = lambda: time.monotonic() >= self.deadline
        self.runtime._commit_guard.cancel_check = self.runtime.cancel_check

    def request(self, payload):
        request = urllib.request.Request(
            self.endpoint + "/v1",
            data=json.dumps(payload).encode(),
            headers={
                "Content-Type": "application/json",
                "Authorization": self.settings["token"],
            },
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(
                request, timeout=max(1, self.deadline - time.monotonic())
            ) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            return json.load(error)

    async def acquire_business(self):
        if self.lease is not None or self.pages.engine is None:
            return
        store = self.native._available_engines()[self.pages.engine]._sessions
        session, _ = await asyncio.to_thread(
            store.borrow,
            "paper-fetch",
            None,
            None,
            lambda: max(0.001, self.deadline - time.monotonic()),
        )
        self.lease = store, session
        self.context.bind(self.pages.engine)

    async def release_business(self):
        if self.lease is not None:
            store, session = self.lease
            self.lease = None
            await asyncio.to_thread(store.give_back, session)

    async def initialize(self):
        result = await asyncio.to_thread(
            self.request, {"cmd": "sessions.create", "session": "paper-fetch"}
        )
        if result["status"] != "ok":
            raise BrowserRuntimeFailure(
                "browser_context_create_failed", result["message"]
            )
        holders = list(self.pages.contexts)
        self.pages.engine = holders[0]
        self.context.bind(holders[0])
        self.diagnostics.update(
            engine=holders[0], available_engines=list(self.native._available_engines())
        )
        return self.diagnostics

    async def new_page(self):
        key = str(self.next_slot)
        self.next_slot += 1
        slot = PageSlot(self, key)
        self.pages.slots[key] = slot
        previous = self.pages.active_slot
        self.pages.active_slot = slot
        try:
            await self.pages.select(self.pages.engine)
        finally:
            self.pages.active_slot = previous
        return slot

    async def navigate_async(self, slot, url, timeout_ms, **kwargs):
        self.pages.active_slot = slot
        self.pages.documents.clear()
        self.pages.pdf_responses.clear()
        self.pages.attempts.clear()
        for native_page in slot.pages.values():
            self.pages.response.pop(id(native_page), None)
        record = {
            "url": url,
            "mode": kwargs.get("mode", "html"),
            "response_status": None,
        }
        self.diagnostics["navigations"].append(record)
        payload = {
            "cmd": "request.get",
            "session": "paper-fetch",
            "url": url,
            "returnOnlyCookies": True,
        }
        if self.config.solverr_timeout_ms is not None:
            payload["maxTimeout"] = self.config.solverr_timeout_ms
        before_downloads = len(self.pages.downloads)
        await self.release_business()
        result = await asyncio.to_thread(self.request, payload)
        if result.get("status") == "ok":
            await self.acquire_business()
        await self.pages.finish()
        self.diagnostics.update(engine=self.pages.engine)
        record.update(
            engine=self.pages.engine,
            native_status=result.get("status"),
            native_message=result.get("message"),
            actual_timeout_ms=self.pages.actual_timeout_ms,
            engine_attempts=list(self.pages.attempts),
            documents=list(self.pages.documents),
            download_started=len(self.pages.downloads) > before_downloads,
        )
        response = self.pages.response.get(id(slot._value))
        if response is not None:
            record.update(response_status=response.status, final_url=response.url)
        if result.get("status") != "ok":
            downloads = [
                item
                for item in self.pages.downloads[before_downloads:]
                if item["page"] in slot.pages.values()
            ]
            if kwargs.get("mode") != "file" or not downloads:
                raise BrowserRuntimeFailure(
                    "solverr_navigation_failed",
                    result.get("message", "Native request failed"),
                    details={"solverr": record},
                )
        return self.pages.objects.wrap(response)

    def navigate(self, page, url, timeout_ms, **kwargs):
        return await_browser(self.navigate_async(page, url, timeout_ms, **kwargs))

    @contextlib.contextmanager
    def action(self, page, *, timeout_ms, mode="file"):
        # An action is never sent through the solver again. Publisher clicks and
        # POSTs run once; their response/download events are observed passively.
        yield

    def context_request_get(self, url, **kwargs):
        # These are business asset reads, not challenge recovery/navigation.
        return self.context.request.get(url, **kwargs)

    async def snapshot(self, slot):
        page = slot._value
        response = self.pages.response.get(id(page))
        return {
            "html": await page.content(),
            "title": await page.title(),
            "url": page.url,
            "status": response.status if response else None,
            "headers": response.headers if response else {},
            "cookies": await page.context.cookies(),
            "user_agent": await page.evaluate("() => navigator.userAgent"),
        }

    async def storage(self):
        result = {}
        for engine, context in self.pages.contexts.items():
            state = await context.storage_state()
            if "origins" not in state:
                origins = {}
                for page in context.pages:
                    if page.url.startswith(("http://", "https://")):
                        origin = await page.evaluate(
                            "() => ({origin:location.origin,localStorage:Object.entries(localStorage).map(([name,value])=>({name,value}))})"
                        )
                        origins[origin["origin"]] = origin
                state["origins"] = list(origins.values())
            result[engine] = state
        return {"engine": self.pages.engine, "engines": result}

    async def dispatch(self, command):
        self.deadline = command["deadline"]
        try:
            if command["operation"] != "initialize":
                await self.acquire_business()
            return await self.execute(command)
        finally:
            await self.release_business()

    async def execute(self, command):
        self.deadline = command["deadline"]
        self.runtime.browser_deadline_monotonic = self.deadline
        operation = command["operation"]
        args = command.get("arguments", {})
        if operation == "initialize":
            return await self.initialize()
        if operation == "open":
            return (await self.new_page()).key
        if operation == "navigate":
            slot = self.pages.slots[args["page"]]
            await self.navigate_async(
                slot, args["url"], args["timeout_ms"], mode=args.get("mode", "html")
            )
            return await self.snapshot(slot)
        if operation == "snapshot":
            return await self.snapshot(self.pages.slots[args["page"]])
        if operation == "close_page":
            await run_policy(self.pages.slots[args["page"]].close)
            return None
        if operation == "storage":
            return await self.storage()
        if operation == "cookies":
            if "cookies" in args:
                await self.context._value.add_cookies(args["cookies"])
            return await self.context._value.cookies()
        if operation == "article_confirm":
            from ..browser_workflow.fetchers.context import runtime_article_page_session

            session = runtime_article_page_session(self.runtime, self.config.provider)
            if session is not None:
                await run_policy(session.confirm_article, args["url"])
            return None
        if operation == "html":
            from .service_operations import fetch_html

            return await fetch_html(self, args)
        if operation == "asset":
            from .service_operations import fetch_asset

            return await fetch_asset(self, args)
        if operation == "ieee_page":
            from .service_operations import observe_ieee

            return await observe_ieee(self, args)
        if operation == "source":
            from .service_operations import read_source

            return await read_source(self, args)
        if operation == "pdf":
            from .service_operations import download_pdf

            return await download_pdf(self, args)
        if operation == "asset_request":
            response = await self.context._value.request.get(**args)
            try:
                return {
                    "url": response.url,
                    "status": response.status,
                    "headers": response.headers,
                    "body": await response.body(),
                }
            finally:
                await response.dispose()
        raise ValueError(f"Unknown paper-fetch business operation: {operation}")


def serve(root, settings, shutdown):
    import utils
    from bottle import abort, request
    from waitress import create_server

    if utils.get_flaresolverr_version() != "1.11.0":
        raise RuntimeError("The native adapter requires Solverr 1.11.0")
    pages = NativePages(root)
    runtime, native = install(settings, pages)
    import flaresolverr

    app = flaresolverr.app
    owner = BusinessSession(root, settings, pages, native)
    lock = threading.Lock()

    @app.hook("before_request")
    def private_request():
        if request.get_header("Authorization") != settings["token"]:
            abort(403)

    @app.post("/paper-fetch")
    def business():
        from .service_transfer import decode, encode

        with lock:
            try:
                value = runtime.run(owner.dispatch(decode(request.json, root)))
                return encode({"value": value, "diagnostics": owner.diagnostics}, root)
            except Exception as error:
                from .service_transfer import failure_result

                return encode(
                    {"error": failure_result(error), "diagnostics": owner.diagnostics},
                    root,
                )

    server = create_server(app, host="127.0.0.1", port=0, threads=4)
    owner.endpoint = f"http://127.0.0.1:{server.effective_port}"
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    _atomic_write_json(root / "ready.json", {"endpoint": owner.endpoint})
    try:
        while not shutdown.wait(0.05) and not (root / "shutdown").exists():
            pass
    finally:
        native.controller_v1_endpoint(
            __import__("dtos").V1RequestBase(
                {"cmd": "sessions.destroy", "session": "paper-fetch"}
            )
        )
        if pages.playwright is not None:
            runtime.run(pages.playwright.stop())
        if utils.XVFB_DISPLAY is not None:
            utils.XVFB_DISPLAY.stop()
        server.close()

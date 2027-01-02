"""Own a private native Solverr service; expose only paper-fetch operations."""

from __future__ import annotations

import contextlib
import json
import os
import platform
import secrets
import signal
import sys
import tempfile
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ....http import RequestCancelledError
from ....logging_utils import redact_log_value
from ....utils import sanitize_filename
from ..managed_process import ManagedProcess
from ..preparation import PreparationBudget, prepare_solverr
from ..types import BrowserRuntimeFailure


@dataclass
class ServiceResponse:
    url: str
    status: int | None
    headers: dict
    content: bytes = b""

    def body(self):
        return self.content

    def dispose(self):
        pass


class ServicePage:
    """Snapshot/navigation surface used by authentication and runtime probes."""

    def __init__(self, context, key):
        self.context, self.key = context, key
        self.url = "about:blank"
        self.closed = False

    def snapshot(self):
        result = self.context.manager.call("snapshot", {"page": self.key})
        self.url = result["url"]
        return result

    def content(self):
        return self.snapshot()["html"]

    def title(self):
        return self.snapshot()["title"]

    def is_closed(self):
        return self.closed

    def close(self):
        if not self.closed:
            self.context.manager.call("close_page", {"page": self.key})
            self.closed = True


class ServiceContext:
    def __init__(self, manager):
        self.manager = manager
        self._paper_fetch_navigator = manager
        self.pages = []

    def new_page(self):
        page = ServicePage(self, self.manager.call("open"))
        self.pages.append(page)
        return page

    def storage_states(self):
        return self.manager.call("storage")

    def storage_state(self):
        state = self.storage_states()
        return state["engines"][state["engine"]]

    def cookies(self, *args):
        return self.manager.call("cookies")

    def add_cookies(self, cookies):
        self.manager.call("cookies", {"cookies": cookies})


class SolverrManager:
    def __init__(self, config, *, native_profile: Path, runtime_context: Any = None):
        self.config, self.native_profile = config, native_profile
        self.runtime_context = runtime_context
        self.owner_thread = threading.get_ident()
        self.work_dir: tempfile.TemporaryDirectory[str] | None = None
        self.process: ManagedProcess | None = None
        self.context: ServiceContext | None = None
        self.endpoint = ""
        self.token = secrets.token_urlsafe(32)
        self.executor: ThreadPoolExecutor | None = None
        self.diagnostics = {
            "provider": config.provider,
            "doi": config.doi,
            "backend": "solverr",
            "solverr_version": "1.11.0",
            "headless": config.headless,
            "navigations": [],
        }

    def _check_owner(self):
        if threading.get_ident() != self.owner_thread:
            raise RuntimeError("Solverr must be used on its owning thread.")

    def new_context(self):
        self._check_owner()
        if self.context is not None:
            self.diagnostics["context_reused"] = True
            return self.context
        budget = PreparationBudget(self.config.timeout_ms / 1000, self.runtime_context)
        try:
            runtime = prepare_solverr(
                self.config, runtime_context=self.runtime_context, budget=budget
            )
            self.work_dir = tempfile.TemporaryDirectory(prefix="paper-fetch-solverr-")
            root = Path(self.work_dir.name)
            stealth = sys.platform in {
                "linux",
                "win32",
            } and platform.machine().lower() in {"x86_64", "amd64"}
            settings = {
                "source": str(runtime.source),
                "dependencies": str(runtime.dependencies),
                "stealth_executable": str(runtime.stealth_executable)
                if runtime.stealth_executable
                else None,
                "chrome": str(runtime.chrome),
                "driver": str(runtime.driver),
                "version": runtime.chrome_version,
                "profile": str(self.native_profile),
                "stealth_profile": str(
                    self.native_profile.with_name(self.native_profile.name + "-stealth")
                ),
                "stealth": stealth,
                "headless": self.config.headless,
                "token": self.token,
                "config": {
                    key: str(value) if isinstance(value, Path) else value
                    for key, value in asdict(self.config).items()
                },
            }
            self.process = ManagedProcess(
                root, settings, dict(os.environ), launcher="service_launcher.py"
            )
            ready = root / "ready.json"
            while not ready.is_file():
                if (exit_code := self.process.process.poll()) is not None:
                    raise BrowserRuntimeFailure(
                        "browser_context_create_failed",
                        self.process.log.read_text(encoding="utf-8", errors="replace")[
                            -4000:
                        ],
                        details={
                            "exit_code": exit_code,
                            "exit_signal": signal.Signals(-exit_code).name
                            if exit_code < 0
                            else None,
                            "stage": "native_service_launch",
                            "provider": self.config.provider,
                        },
                    )
                time.sleep(min(0.02, budget.remaining()))
            self.endpoint = json.loads(ready.read_text(encoding="utf-8"))["endpoint"]
            self.executor = ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="solverr-client"
            )
            self.call("initialize", budget=budget)
            self.process.track_process_groups()
            self.context = ServiceContext(self)
            return self.context
        except BaseException:
            self.close()
            raise

    def _request(self, payload, timeout):
        from ..service_transfer import encode

        assert self.work_dir is not None

        request = urllib.request.Request(
            self.endpoint + "/paper-fetch",
            data=json.dumps(encode(payload, Path(self.work_dir.name))).encode(),
            headers={"Content-Type": "application/json", "Authorization": self.token},
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=timeout) as response:
            return json.load(response)

    def call(self, operation, arguments=None, *, timeout_ms=None, budget=None):
        self._check_owner()
        limit = budget or PreparationBudget(
            (timeout_ms or self.config.timeout_ms) / 1000, self.runtime_context
        )
        remaining = limit.remaining()
        assert self.executor is not None
        future = self.executor.submit(
            self._request,
            {
                "operation": operation,
                "arguments": arguments or {},
                "deadline": time.monotonic() + remaining,
            },
            remaining + 1,
        )
        try:
            while not future.done():
                time.sleep(min(0.02, limit.remaining()))
            limit.check()
            result = future.result()
        except BaseException:
            # Cancelling the owner also stops an in-flight native solve, rather
            # than returning its browser to a later request while it still runs.
            self.close(graceful=False)
            raise
        self.diagnostics.update(result.get("diagnostics", {}))
        from ..service_transfer import decode, restore_failure

        assert self.work_dir is not None

        if error := result.get("error"):
            raise restore_failure(decode(error, Path(self.work_dir.name)))

        return decode(result["value"], Path(self.work_dir.name))

    def navigate(self, page, url, timeout_ms, *, mode="html", **kwargs):
        value = self.call(
            "navigate",
            {"page": page.key, "url": url, "timeout_ms": timeout_ms, "mode": mode},
            timeout_ms=timeout_ms,
        )
        page.url = value["url"]
        return ServiceResponse(value["url"], value["status"], value["headers"])

    def context_request_get(self, url, *, timeout=30000, **kwargs):
        value = self.call(
            "asset_request",
            {"url": url, "timeout": timeout, **kwargs},
            timeout_ms=timeout,
        )
        return ServiceResponse(
            value["url"], value["status"], value["headers"], value["body"]
        )

    def close(self, *, graceful=True):
        self._check_owner()
        try:
            if self.process is not None:
                self.process.close(graceful=graceful)
                self.diagnostics["session_closed"] = True
        finally:
            if self.executor is not None:
                self.executor.shutdown(wait=True, cancel_futures=True)
            self.executor = self.process = self.context = None
            if self.work_dir is not None:
                self.work_dir.cleanup()
                self.work_dir = None
            self._write_diagnostics()

    def _write_diagnostics(self):
        runtime = self.runtime_context
        store = getattr(runtime, "artifact_store", None)
        if store is None or not store.allows_auxiliary_artifacts or runtime.cancelled:
            return
        path = (
            store.download_dir
            / "diagnostics"
            / self.config.provider
            / sanitize_filename(self.config.doi)
            / "solverr.json"
        )
        with contextlib.suppress(OSError, RequestCancelledError):
            store.write_json_file(
                path, redact_log_value(self.diagnostics), overwrite=True
            )
            artifact = {
                "path": str(path),
                "kind": "diagnostic",
                "route": "browser_html",
            }
            if artifact not in runtime.diagnostic_artifacts:
                runtime.diagnostic_artifacts.append(artifact)

"""Request-owned platform engine/Byparr lifecycle and accepted JSON state."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from ...config import resolve_user_data_dir
from ...http import RequestCancelledError
from ...logging_utils import redact_log_value
from ...utils import sanitize_filename
from . import byparr_engine
from .byparr_preparation import prepare_components
from .preparation import PreparationBudget
from .types import BrowserRuntimeConfig, BrowserRuntimeFailure


class ByparrManager:
    def __init__(
        self,
        config: BrowserRuntimeConfig,
        *,
        runtime_context: Any = None,
        local_check: bool = False,
        native_profile: Path | None = None,
    ):
        self.config = config
        self.runtime_context = runtime_context
        self.local_check = local_check
        self.native_profile = native_profile
        self.budget = PreparationBudget(
            config.timeout_ms / 1000, runtime_context, backend="byparr"
        )
        self.context: Any = None
        self.browser: Any = None
        self._invisible_session: Any = None
        self.work_dir: Path | None = None
        self.diagnostics: dict[str, Any] = {
            "provider": config.provider,
            "doi": config.doi,
            "backend": "byparr",
            "engine": "invisible",
            "context_reused": False,
            "navigation_count": 0,
        }
        self.owner_thread = threading.get_ident()
        self._sync_operations: list[Any] = []

    def reset_request_diagnostics(self) -> None:
        self.diagnostics.update(doi=self.config.doi, navigation_count=0)

    def _check_owner(self):
        if threading.get_ident() != self.owner_thread:
            raise RuntimeError(
                "Publisher Byparr context must be used on its owning thread"
            )

    def new_context(self, *, prepared: Path | None = None):
        self._check_owner()
        if self.context is not None:
            self.diagnostics["context_reused"] = True
            return self.context
        try:
            env = (
                self.runtime_context.env
                if self.runtime_context is not None
                else os.environ
            )
            binary = byparr_engine.prepare_executable(self.config.binary_path)
            self.budget.check()
            cache = (
                self.config.component_cache_dir or resolve_user_data_dir(env) / "byparr"
            )
            runtime = prepared or prepare_components(cache, self.budget)
            self.work_dir = Path(
                tempfile.mkdtemp(prefix=f"paper-fetch-{self.config.provider}-byparr-")
            )
            from .byparr_invisible import start

            return start(self, binary, runtime)
        except BaseException as exc:
            if self.work_dir is not None:
                (self.work_dir / "service.log").write_text(
                    getattr(exc, "stack", None) or traceback.format_exc()
                )
            with contextlib.suppress(Exception):
                self.close()
            if isinstance(exc, Exception) and not isinstance(
                exc, (BrowserRuntimeFailure, RequestCancelledError)
            ):
                raise BrowserRuntimeFailure(
                    "byparr_preparation_failed",
                    f"Publisher browser preparation failed: {exc}",
                ) from exc
            raise

    @staticmethod
    def _cookie_parameters(cookies):
        # Invisible returns diagnostic size/session fields which are not cookie
        # input parameters in either browser protocol.
        allowed = {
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
            item = {k: v for k, v in cookie.items() if k in allowed}
            # APIRequestContext exports its unspecified SameSite as None even
            # for HTTP cookies; omit that invalid explicit override on import.
            if item.get("sameSite") == "None" and not item.get("secure", False):
                item.pop("sameSite")
            result.append(item)
        return result

    def context_request_get(self, url, **kwargs):
        """Keep the host HTTP lane without moving browser objects off-owner."""
        from .byparr_invisible import HttpResponse

        self._check_owner()
        state = self.context.storage_state()
        state["cookies"] = self._cookie_parameters(state.get("cookies", []))
        for cookie in state["cookies"]:
            cookie.setdefault("sameSite", "Lax")

        def request():
            from playwright.sync_api import sync_playwright

            with sync_playwright() as pw:
                context = pw.request.new_context(storage_state=state)
                try:
                    response = context.get(url, **kwargs)
                    return (
                        HttpResponse(
                            response.status,
                            response.headers,
                            response.url,
                            response.body(),
                        ),
                        context.storage_state().get("cookies", []),
                    )
                finally:
                    context.dispose()

        pool = ThreadPoolExecutor(max_workers=1)
        future = pool.submit(request)
        try:
            while not future.done():
                if self.runtime_context is not None:
                    self.runtime_context.raise_if_cancelled()
                time.sleep(0.01)
            response, cookies = future.result()
            if cookies:
                self.context.add_cookies(self._cookie_parameters(cookies))
            return response
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    def navigate(
        self,
        page,
        url: str,
        timeout_ms: int,
        *,
        mode="html",
        wait_until="load",
        **kwargs,
    ):
        from .byparr_invisible import Operation

        self._check_owner()
        operation = Operation(self, page, timeout_ms, mode)
        try:
            response = operation.navigate(url, wait_until, kwargs)
            operation.finish()
            self.diagnostics["navigation_count"] = (
                self.diagnostics.get("navigation_count", 0) + 1
            )
            return next(
                (
                    r
                    for r in reversed(operation.responses)
                    if r.frame == page.main_frame
                ),
                response,
            )
        finally:
            operation.close()

    def settle(self, page, *, timeout_ms):
        # Invisible completes pending navigation in navigate().
        pass

    @contextlib.contextmanager
    def action(self, page, *, timeout_ms, mode="file"):
        from .byparr_invisible import Operation

        self._check_owner()
        operation = Operation(self, page, timeout_ms, mode, "click")
        try:
            yield
            while not operation.responses and not operation.downloads:
                operation.wait(0.02)
            operation.finish()
        finally:
            operation.close()

    def _save_service_evidence(self):
        store = getattr(self.runtime_context, "artifact_store", None)
        if (
            self.work_dir is None
            or store is None
            or not store.allows_auxiliary_artifacts
        ):
            return

        documents = []
        path = self.work_dir / "operations.jsonl"
        if path.exists():
            for line in path.read_text().splitlines():
                with contextlib.suppress(ValueError):
                    documents.append(json.loads(line))
        documents = list({item["operation"]: item for item in documents}.values())
        log = self.work_dir / "service.log"
        events = (
            [{"message": line} for line in log.read_text(errors="replace").splitlines()]
            if log.exists()
            else []
        )
        destination = (
            store.download_dir
            / "diagnostics"
            / self.config.provider
            / sanitize_filename(self.config.doi)
            / "byparr-service.json"
        )
        with contextlib.suppress(OSError, RequestCancelledError):
            store.write_json_file(
                destination,
                redact_log_value(
                    {
                        "provider": self.config.provider,
                        "doi": self.config.doi,
                        "browser_backend": "byparr",
                        "operations": documents,
                        "documents": [
                            doc
                            for operation in documents
                            for doc in operation.get("documents", [])
                        ],
                        "events": [
                            event
                            for operation in documents
                            for event in operation.get("events", [])
                        ],
                        "service_log": events,
                    }
                ),
                overwrite=True,
            )
            self.runtime_context.diagnostic_artifacts.append(
                {
                    "path": str(destination),
                    "kind": "diagnostic",
                    "route": "browser_html",
                }
            )

    def close(self):
        self._check_owner()
        try:
            if self._invisible_session is not None:
                for operation in self._sync_operations[:]:
                    operation.close()
                self._invisible_session.__exit__(None, None, None)
        finally:
            self._invisible_session = None
            self.context = self.browser = None
            try:
                self._save_service_evidence()
            finally:
                if self.work_dir is not None:
                    shutil.rmtree(self.work_dir, ignore_errors=True)
                    self.work_dir = None

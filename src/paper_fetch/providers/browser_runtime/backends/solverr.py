"""Own a Solverr Chrome subprocess and attach Playwright on the caller thread."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from ....browser_runtime_policy import SOLVERR_VERSION
from ....http import RequestCancelledError
from ....logging_utils import redact_log_value
from ....utils import sanitize_filename
from ..managed_process import ManagedProcess
from ..navigation import call_browser_operation
from ..preparation import PreparationBudget, package_versions, prepare_solverr
from ..types import BrowserRuntimeConfig, BrowserRuntimeFailure


class SolverrManager:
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
        self.work_dir: tempfile.TemporaryDirectory[str] | None = None
        self.process: ManagedProcess | None = None
        self.context: Any = None
        self.browser: Any = None
        self.playwright: Any = None
        self.active_navigation: dict[Any, dict] = {}
        self.active_actions: dict[Any, tuple[PreparationBudget, dict]] = {}
        self.diagnostics: dict[str, Any] = {
            "provider": config.provider,
            "doi": config.doi,
            "backend": config.backend,
            "browser_backend": config.backend,
            "engine": "chrome",
            "solverr_version": SOLVERR_VERSION,
            "headless": config.headless,
            "context_reused": False,
            "navigations": [],
        }

    def _check_owner(self) -> None:
        if threading.get_ident() != self.owner_thread:
            raise RuntimeError("Chromium must be used on its owning thread.")

    def _budget(self, timeout_ms: float) -> PreparationBudget:
        return PreparationBudget(timeout_ms / 1000, self.runtime_context)

    def new_context(self) -> Any:
        self._check_owner()
        if self.context is not None:
            self.diagnostics["context_reused"] = True
            return self.context

        stage = "chromium_preparation"
        budget = self._budget(self.config.timeout_ms)
        try:
            runtime = prepare_solverr(
                self.config, runtime_context=self.runtime_context, budget=budget
            )
            self.diagnostics.update(
                {
                    f"{name}_version": version
                    for name, version in package_versions().items()
                }
            )
            stage = "chromium_launch"
            self.work_dir = tempfile.TemporaryDirectory(prefix="paper-fetch-chromium-")
            root = Path(self.work_dir.name)
            self.process = ManagedProcess(
                root,
                {
                    "profile": str(self.native_profile),
                    "headless": self.config.headless,
                    "source": str(runtime.source),
                    "driver": str(runtime.driver),
                    "chrome": str(runtime.chrome),
                    "version": runtime.chrome_version,
                },
                dict(os.environ),
            )
            self.diagnostics["chromedriver_version"] = runtime.driver_version
            ready = root / "ready.json"
            self._wait_for(ready, budget)
            self.process.track_process_groups()
            stage = "cdp_connect"
            from playwright.sync_api import sync_playwright

            self.playwright = sync_playwright().start()
            downloads = root / "downloads"
            downloads.mkdir()
            self.browser = self.playwright.chromium.connect_over_cdp(
                json.loads(ready.read_text(encoding="utf-8"))["endpoint"],
                timeout=max(1, int(budget.remaining() * 1000)),
                is_local=True,
                artifacts_dir=downloads,
            )
            budget.check()
            self.context = self.browser.contexts[0]
            self.context._paper_fetch_navigator = self
            self.context.on("response", self._response)
            self.context.on("page", self._watch_page)
            for page in self.context.pages:
                self._watch_page(page)
            self.diagnostics["chromium_version"] = self.browser.version
            if self.browser.version != runtime.chrome_version:
                raise BrowserRuntimeFailure(
                    "browser_context_create_failed", "Unexpected CDP browser version."
                )
            return self.context
        except BaseException as exc:
            if isinstance(exc, BrowserRuntimeFailure) and exc.details.get(
                "exit_signal"
            ):
                self.diagnostics["exit_signal"] = exc.details["exit_signal"]
            self.diagnostics.update(failure_stage=stage, error=str(exc))
            self.close()
            if not isinstance(exc, Exception) or isinstance(exc, RequestCancelledError):
                raise
            if isinstance(exc, BrowserRuntimeFailure):
                kind = exc.kind
            else:
                kind = "browser_context_create_failed"
            raise BrowserRuntimeFailure(
                kind,
                str(exc),
                details={
                    "stage": stage,
                    "provider": self.config.provider,
                    "solverr": dict(self.diagnostics),
                    **(
                        {"exit_signal": self.diagnostics["exit_signal"]}
                        if "exit_signal" in self.diagnostics
                        else {}
                    ),
                },
            ) from exc

    def _watch_page(self, page: Any) -> None:
        def closed() -> None:
            self.active_navigation.pop(page, None)
            self.active_actions.pop(page, None)

        page.on("close", closed)
        page.on("download", lambda download: self._download(page, download))

    def _record_for(self, page: Any) -> dict | None:
        entry = self.active_navigation.get(page)
        if entry is not None:
            return entry
        if not self.active_actions:
            return None
        owner = page
        while owner is not None:
            action = self.active_actions.get(owner)
            if action is not None:
                budget, record = action
                if time.monotonic() < budget.deadline:
                    return record
                self.active_actions.pop(owner, None)
                return None
            if owner.is_closed():
                break
            owner = owner.opener()
        return None

    def _response(self, response: Any) -> None:
        if not response.request.is_navigation_request():
            return
        try:
            frame = response.frame
        except Exception:
            # Chromium may report a popup navigation before assigning its frame.
            return
        page = frame.page
        record = self._record_for(page)
        if record is None:
            return
        main_frame = frame == page.main_frame
        record.setdefault("documents", []).append(
            {"url": response.url, "status": response.status, "main_frame": main_frame}
        )
        if main_frame:
            record.update(response_status=response.status, final_url=response.url)

    def _download(self, page: Any, download: Any) -> None:
        record = self._record_for(page)
        if record is not None:
            record.update(download_started=True, download_url=download.url)

    def _wait_for(self, path: Path, budget: PreparationBudget) -> None:
        assert self.process is not None
        while not path.is_file():
            wait = min(0.02, budget.remaining())
            if (returncode := self.process.process.poll()) is not None:
                signum = None
                if returncode < 0:
                    with contextlib.suppress(ValueError):
                        signum = signal.Signals(-returncode).name
                raise BrowserRuntimeFailure(
                    "browser_context_create_failed",
                    f"Solverr Chrome subprocess exited ({signum or returncode}).",
                    details={"exit_signal": signum} if signum else {},
                )
            time.sleep(wait)
        budget.check()

    def navigate(
        self,
        page: Any,
        url: str,
        timeout_ms: int,
        *,
        mode: str = "html",
        wait_until: str | None = None,
        referer: str | None = None,
    ) -> Any:
        from playwright._impl._sync_base import mapping
        from playwright.sync_api import Error
        from playwright.sync_api import TimeoutError as PlaywrightTimeout

        self._check_owner()
        budget = self._budget(timeout_ms)
        record: dict[str, Any] = {
            "url": url,
            "mode": mode,
            "stage": "navigation",
            "response_status": None,
        }
        self.diagnostics["navigations"].append(record)
        self.active_actions.pop(page, None)
        self.active_navigation[page] = record
        try:
            response = mapping.from_impl_nullable(
                call_browser_operation(
                    page,
                    "goto",
                    url,
                    deadline=budget.deadline,
                    cancel_check=budget.check,
                    timeout=max(1, int(budget.remaining() * 1000)),
                    wait_until=wait_until,
                    referer=referer,
                )
            )
            if response is not None:
                record.update(response_status=response.status, final_url=response.url)
                if response.headers.get("cf-mitigated") == "challenge":
                    record["stage"] = "cloudflare_challenge"
                    self.settle(page, timeout_ms=int(budget.remaining() * 1000))
            return response
        except RequestCancelledError as exc:
            record.update(failure_stage=record["stage"], error=str(exc))
            raise
        except (Error, TimeoutError, BrowserRuntimeFailure) as exc:
            if mode == "file" and (
                "Download is starting" in str(exc) or record.get("download_started")
            ):
                record["download_started"] = True
                return None
            record.update(failure_stage=record["stage"], error=str(exc))
            kind = (
                "solverr_timeout"
                if isinstance(
                    exc, (PlaywrightTimeout, TimeoutError, BrowserRuntimeFailure)
                )
                else "solverr_navigation_failed"
            )
            raise BrowserRuntimeFailure(
                kind,
                str(exc),
                details={"stage": record["stage"], "solverr": dict(record)},
            ) from exc

    def settle(self, page: Any, *, timeout_ms: int) -> None:
        self._check_owner()
        record = self._record_for(page)
        if not record or record.get("stage") != "cloudflare_challenge":
            return
        # Let a publisher's automatic redirect or download finish. Never
        # interact with authorization prompts or submit a verification form.
        budget = self._budget(min(5000, timeout_ms))
        while (
            not page.is_closed()
            and not record.get("download_started")
            and record.get("response_status") == 403
        ):
            if time.monotonic() >= budget.deadline:
                break
            page.wait_for_timeout(min(50, budget.remaining() * 1000))

    @contextlib.contextmanager
    def action(self, page: Any, *, timeout_ms: int, mode: str = "file"):
        budget = self._budget(timeout_ms)
        record = {
            "mode": mode,
            "stage": "click",
            "url": page.url,
            "response_status": None,
        }
        self.diagnostics["navigations"].append(record)
        self.active_navigation.pop(page, None)
        self.active_actions[page] = (budget, record)
        try:
            yield
            budget.check()
        except BaseException as exc:
            record.update(failure_stage="click", error=str(exc))
            self.active_actions.pop(page, None)
            raise

    def close(self) -> None:
        self._check_owner()
        if self.work_dir is None:
            if "failure_stage" in self.diagnostics:
                self._write_diagnostics()
            return
        try:
            if self.process is not None:
                self.process.close(graceful=True)
                self.diagnostics["session_closed"] = True
        finally:
            if self.browser is not None:
                with contextlib.suppress(Exception):
                    self.browser.close()
            if self.playwright is not None:
                with contextlib.suppress(Exception):
                    self.playwright.stop()
            self.context = self.browser = self.playwright = self.process = None
            self.active_navigation.clear()
            self.active_actions.clear()
            self.work_dir.cleanup()
            self.work_dir = None
            self._write_diagnostics()

    def _write_diagnostics(self) -> None:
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

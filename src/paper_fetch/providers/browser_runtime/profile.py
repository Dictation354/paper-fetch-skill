"""Exclusive, publisher-owned native profiles and credential-free state summaries."""

from __future__ import annotations

import contextlib
import errno
import hashlib
import importlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from filelock import FileLock
from filelock import Timeout as FileLockTimeout

from ...browser_runtime_policy import selected_backend
from ...http import RequestCancelledError
from ...http.transport import request_cancel_check
from ...reason_codes import BROWSER_PROFILE_EXTERNAL_OCCUPANCY
from ..base import ProviderFailure
from .backends.byparr import ByparrManager
from .backends.scrapling import ScraplingManager
from .paths import _atomic_write_json, default_provider_user_data_dir
from .types import BrowserRuntimeConfig, BrowserRuntimeFailure

METADATA_FILENAME = "paper-fetch-profile.json"
PROFILE_LOCK_FILENAME = ".paper-fetch-profile.lock"


def profile_path(config: BrowserRuntimeConfig) -> Path:
    path = config.profile_dir or config.user_data_dir
    if path is None:
        path = default_provider_user_data_dir(
            os.environ, provider=config.provider, backend=config.backend
        )
    return Path(os.path.normcase(str(Path(path).expanduser().resolve())))


def browser_launch_key(config: BrowserRuntimeConfig) -> tuple[Any, ...]:
    return (
        config.provider,
        config.backend,
        profile_path(config),
        config.headless,
        config.binary_path,
        config.browser_cache_dir,
        config.user_agent,
    )


def _metadata(path: Path) -> dict[str, Any]:
    file = path / METADATA_FILENAME
    if not file.exists():
        return {}
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("expected an object")
        return data
    except (OSError, ValueError) as exc:
        raise BrowserRuntimeFailure(
            "browser_profile_metadata_invalid",
            f"Invalid native profile metadata: {file}: {exc}",
        ) from exc


def _native_stamp(path: Path, backend: str | None = None) -> str:
    """Detect native state changes made outside the context that produced a summary."""
    facts = []
    backend = backend or selected_backend({}, provider="")
    firefox = (
        "cookies.sqlite",
        "cookies.sqlite-wal",
        "storage.sqlite",
        "storage",
        "webappsstore.sqlite",
        "sessionstore.jsonlz4",
        "sessionstore-backups",
    )
    chromium = (
        "Default/Cookies",
        "Default/Cookies-journal",
        "Default/Network/Cookies",
        "Default/Network/Cookies-journal",
        "Default/Local Storage",
        "Default/IndexedDB",
    )
    for name in firefox if backend == "byparr" else chromium:
        root = path / name
        candidates = [root, *root.rglob("*")] if root.is_dir() else [root]
        for candidate in candidates:
            try:
                stat = candidate.stat()
            except FileNotFoundError:
                continue
            facts.append(
                (str(candidate.relative_to(path)), stat.st_size, stat.st_mtime_ns)
            )
    return hashlib.sha256(json.dumps(sorted(facts)).encode()).hexdigest()


def _firefox_profile_occupied(path: Path) -> bool:
    """Probe the native OS lock without unlinking Firefox's persistent lock files."""
    filename = path / ("parent.lock" if os.name == "nt" else ".parentlock")
    if not filename.exists():
        return False
    try:
        with filename.open("r+b") as handle:
            if os.name == "nt":
                msvcrt = importlib.import_module("msvcrt")
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.lockf(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.lockf(handle.fileno(), fcntl.LOCK_UN)
    except OSError as exc:
        if exc.errno in {errno.EACCES, errno.EAGAIN, errno.EPERM}:
            return True
        raise
    return False


def _native_profile_occupied(path: Path, backend: str) -> bool:
    """Check the engine's native lock without modifying it."""
    if backend == "byparr":
        return _firefox_profile_occupied(path)

    if os.name == "nt":
        try:
            with (path / "lockfile").open("r+b"):
                return False
        except FileNotFoundError:
            return False
        except OSError as exc:
            if exc.errno in {errno.EACCES, errno.EPERM}:
                return True
            raise
    import socket

    native_socket = path / "SingletonSocket"
    if not native_socket.exists():
        return False
    try:
        # Chromium can bind through a shorter macOS filesystem alias.
        target = (
            native_socket.parent / native_socket.readlink()
            if native_socket.is_symlink()
            else native_socket
        )
        with socket.socket(socket.AF_UNIX) as connection:
            connection.settimeout(0.1)
            connection.connect(str(target))
        return True
    except (FileNotFoundError, ConnectionRefusedError):
        return False


def profile_backend_matches(
    data: dict[str, Any],
    path: Path,
    backend: str,
    *,
    require_current_stamp: bool = False,
) -> bool:
    recorded = data.get("backend")
    if recorded is not None and recorded != backend:
        return False
    # Older summaries already recorded the backend-specific native file stamp.
    if recorded is None or require_current_stamp:
        return data.get("native_stamp") == _native_stamp(path, backend)
    return True


def trusted_profile_digest(
    path: Path,
    provider: str,
    *,
    backend: str | None = None,
    locked: bool = False,
) -> str | None:
    """Read only an idle, unchanged profile summary, or our own locked profile."""
    backend = backend or selected_backend({}, provider=provider)
    path = path.expanduser().resolve()
    if not path.is_dir():
        return None
    lock = FileLock(str(path / PROFILE_LOCK_FILENAME), thread_local=False)
    try:
        if not locked:
            lock.acquire(timeout=0)
        if not locked and _native_profile_occupied(path, backend):
            return None
        data = _metadata(path)
        if data.get("provider") != provider or not data.get("state_sha256"):
            return None
        if not profile_backend_matches(
            data, path, backend, require_current_stamp=not locked
        ):
            return None
        return str(data["state_sha256"])
    except (FileLockTimeout, OSError, BrowserRuntimeFailure):
        return None
    finally:
        if not locked and lock.is_locked:
            lock.release()


class PublisherProfileManager:
    """Hold the directory lease until its native context has been closed."""

    def __init__(
        self, config: BrowserRuntimeConfig, *, runtime_context: Any = None
    ) -> None:
        self.config = config
        self.path = profile_path(config)
        self.runtime_context = runtime_context
        self.owner_thread = threading.get_ident()
        self.lock = FileLock(str(self.path / PROFILE_LOCK_FILENAME), thread_local=False)
        self.manager: ScraplingManager | ByparrManager | None = None
        self.context: Any = None
        self.execution_started_at: float | None = None
        self.metadata: dict[str, Any] = {}
        self.diagnostics: dict[str, Any] = {
            "path": str(self.path),
            "provider": config.provider,
            "backend": config.backend,
            "native_profile_loaded": False,
            "context_reused": False,
        }

    def _assert_owner(self) -> None:
        if threading.get_ident() != self.owner_thread:
            raise RuntimeError(
                "Publisher browser profile must be used and closed on its owning thread."
            )

    def _acquire(self) -> None:
        self.path.mkdir(parents=True, exist_ok=True, mode=0o700)
        from ...workflow.execution_slots import profile_wait

        started = time.monotonic()
        if self.runtime_context is not None:
            self.runtime_context.report_progress(
                "stage", stage="waiting_profile", profile=str(self.path)
            )
        acquired_at = None
        try:
            with profile_wait(
                self.runtime_context.raise_if_cancelled
                if self.runtime_context is not None
                else None
            ):
                try:
                    while True:
                        if self.runtime_context is not None:
                            self.runtime_context.raise_if_cancelled()
                        else:
                            cancelled = request_cancel_check.get()
                            if cancelled is not None and cancelled():
                                raise RequestCancelledError(
                                    "Request cancelled while waiting for profile."
                                )
                        try:
                            self.lock.acquire(timeout=0)
                            break
                        except FileLockTimeout:
                            time.sleep(0.05)
                finally:
                    acquired_at = time.monotonic()
        except BaseException:
            if self.runtime_context is not None and acquired_at is not None:
                self.runtime_context.report_progress(
                    "stage",
                    stage="profile_wait_finished",
                    queue_seconds=acquired_at - started,
                    slot_queue_seconds=time.monotonic() - acquired_at,
                )
            raise
        assert acquired_at is not None
        waited = acquired_at - started
        self.diagnostics["profile_queue_seconds"] = waited
        self.execution_started_at = time.monotonic()
        if self.runtime_context is not None:
            if self.runtime_context.browser_deadline_monotonic is not None:
                self.runtime_context.browser_deadline_monotonic += (
                    self.execution_started_at - started
                )
            self.runtime_context.start_browser_budget(
                (self.config.browser_budget_ms or self.config.timeout_ms) / 1000
            )
            self.runtime_context.report_progress(
                "stage",
                stage="executing_browser",
                profile=str(self.path),
                queue_seconds=waited,
                slot_queue_seconds=self.execution_started_at - acquired_at,
            )

    def new_context(self) -> Any:
        self._assert_owner()
        if self.context is not None:
            assert self.manager is not None
            self.diagnostics.update(context_reused=True, native_profile_loaded=False)
            self.manager.diagnostics["context_reused"] = True
            self.refresh()
            return self.context
        try:
            self._acquire()
            if self.runtime_context is not None:
                self.runtime_context.raise_if_cancelled()
            self.metadata = _metadata(self.path)
            owner = self.metadata.get("provider")
            if owner is not None and owner != self.config.provider:
                raise BrowserRuntimeFailure(
                    "browser_profile_provider_conflict",
                    f"Publisher profile {self.path} belongs to {owner}; cannot use it for {self.config.provider}.",
                )
            backend = self.config.backend
            recorded = self.metadata.get("backend")
            if recorded is not None and recorded != backend:
                raise BrowserRuntimeFailure(
                    "browser_profile_backend_conflict",
                    f"Native profile {self.path} belongs to {recorded}; cannot use it for {backend}.",
                )
            if self.metadata.get("state_sha256") and not profile_backend_matches(
                self.metadata, self.path, backend
            ):
                self.metadata.pop("state_sha256", None)
                self.metadata.pop("auth", None)
            if _native_profile_occupied(self.path, backend):
                engine = "Firefox" if backend == "byparr" else "Chromium"
                raise BrowserRuntimeFailure(
                    BROWSER_PROFILE_EXTERNAL_OCCUPANCY,
                    f"Native {engine} profile is externally occupied (or has a native lock): {self.path}",
                )
            self.diagnostics["native_profile_reopened"] = self.metadata.get(
                "native_initialized",
                any(
                    (self.path / name).exists()
                    for name in (
                        ("prefs.js", "cookies.sqlite", "storage", "compatibility.ini")
                        if backend == "byparr"
                        else ("Local State", "Default/Preferences")
                    )
                ),
            )
            self.metadata.setdefault(
                "native_initialized", self.diagnostics["native_profile_reopened"]
            )
            self.metadata.update(provider=self.config.provider, backend=backend)
            _atomic_write_json(self.path / METADATA_FILENAME, self.metadata)
            manager_type = ByparrManager if backend == "byparr" else ScraplingManager
            self.manager = manager_type(
                self.config,
                runtime_context=self.runtime_context,
                native_profile=self.path,
            )
            try:
                self.context = self.manager.new_context()
            except Exception as exc:
                if isinstance(
                    exc, (BrowserRuntimeFailure, ProviderFailure, RequestCancelledError)
                ):
                    raise
                raise BrowserRuntimeFailure(
                    "browser_profile_load_failed",
                    f"Failed to load native publisher profile {self.path}: {exc}",
                    details={
                        "stage": "native_profile_load",
                        "profile_dir": str(self.path),
                        "provider": self.config.provider,
                    },
                ) from exc
            assert self.execution_started_at is not None
            self.diagnostics["browser_startup_seconds"] = (
                time.monotonic() - self.execution_started_at
            )
            self.diagnostics["native_profile_loaded"] = True
            self.metadata["native_initialized"] = True
            self.refresh()
            return self.context
        except BaseException:
            self.close()
            raise

    def refresh(self) -> str | None:
        self._assert_owner()
        if self.manager is not None:
            self.diagnostics.update(
                {
                    key: value
                    for key, value in getattr(self.manager, "diagnostics", {}).items()
                    if key != "context_reused"
                }
            )
        if self.context is None:
            return None
        try:
            if not self.metadata.get("native_initialized"):
                raise ValueError("native profile initialization did not complete")
            state = self.context.storage_state()
            if (
                not isinstance(state, dict)
                or not isinstance(state.get("cookies"), list)
                or not isinstance(state.get("origins"), list)
            ):
                raise ValueError("context did not expose a storage-state summary")
            # Canonical ordering avoids cache churn from cookie enumeration order.
            state = dict(state)
            state["cookies"] = sorted(
                state["cookies"], key=lambda item: json.dumps(item, sort_keys=True)
            )
            state["origins"] = sorted(
                state["origins"], key=lambda item: json.dumps(item, sort_keys=True)
            )
            digest = hashlib.sha256(
                json.dumps(state, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            self.metadata["state_sha256"] = digest
            self.metadata["native_stamp"] = _native_stamp(
                self.path, self.config.backend
            )
            _atomic_write_json(self.path / METADATA_FILENAME, self.metadata)
        except Exception:
            digest = None
            self.metadata.pop("state_sha256", None)
            with contextlib.suppress(OSError):
                _atomic_write_json(self.path / METADATA_FILENAME, self.metadata)
        if self.runtime_context is not None:
            self.runtime_context.record_browser_state_capability_use(
                provider=self.config.provider,
                backend=self.config.backend,
                profile_dir=self.path,
                content_sha256=digest,
            )
        return digest

    def detach_request(self) -> None:
        """Retain the native profile lease after finishing the item's pages."""
        self._assert_owner()
        self.refresh()
        # Keep the native context open while closing this item's pages.
        blank = self.context.new_page()
        for page in self.context.pages:
            if page is not blank:
                page.close()
        self._finish_execution()
        self.runtime_context = None
        assert self.manager is not None
        self.manager.runtime_context = None

    def attach_request(
        self, config: BrowserRuntimeConfig, runtime_context: Any
    ) -> None:
        self._assert_owner()
        self.config = config
        self.runtime_context = runtime_context
        assert self.manager is not None
        self.manager.config = config
        self.manager.runtime_context = runtime_context
        self.diagnostics.update(
            profile_queue_seconds=0.0, browser_startup_seconds=0.0, context_reused=True
        )
        self.diagnostics.pop("browser_execution_seconds", None)
        self.manager.reset_request_diagnostics()
        self.execution_started_at = time.monotonic()
        runtime_context.start_browser_budget(
            (config.browser_budget_ms or config.timeout_ms) / 1000
        )
        runtime_context.report_progress(
            "stage",
            stage="executing_browser",
            profile=str(self.path),
            queue_seconds=0.0,
            slot_queue_seconds=0.0,
            context_reused=True,
        )

    def _finish_execution(self) -> None:
        if self.execution_started_at is None:
            return
        elapsed = time.monotonic() - self.execution_started_at
        self.diagnostics["browser_execution_seconds"] = elapsed
        if self.runtime_context is not None:
            self.runtime_context.report_progress(
                "stage",
                stage="browser_finished",
                execution_seconds=elapsed,
                queue_seconds=self.diagnostics.get("profile_queue_seconds", 0),
                **(
                    {
                        "browser_startup_seconds": self.diagnostics[
                            "browser_startup_seconds"
                        ]
                    }
                    if "browser_startup_seconds" in self.diagnostics
                    else {}
                ),
            )
        self.execution_started_at = None

    def close(self) -> None:
        self._assert_owner()
        try:
            try:
                if self.context is not None:
                    self.refresh()
            finally:
                if self.manager is not None:
                    self.manager.close()
            if self.context is not None:
                self.metadata["native_stamp"] = _native_stamp(
                    self.path, self.config.backend
                )
                _atomic_write_json(self.path / METADATA_FILENAME, self.metadata)
        finally:
            try:
                self._finish_execution()
            finally:
                self.manager = None
                self.context = None
                self.lock.release()

"""Prepare the pinned Solverr source, Chrome and ChromeDriver on demand."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from collections.abc import Callable, Mapping
from concurrent.futures import Future
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from filelock import FileLock, Timeout

from ...browser_runtime_policy import CHROME_VERSION, SOLVERR_VERSION, chrome_platform
from ...browser_runtime_policy import CHROMIUM_PACKAGE_PINS as BROWSER_PACKAGE_PINS
from ...browser_runtime_policy import package_versions as installed_package_versions
from ...http import RequestCancelledError
from ...http.transport import request_cancel_check
from ...reason_codes import NOT_CONFIGURED
from ..base import ProviderFailure
from .types import BrowserRuntimeConfig, BrowserRuntimeFailure


def package_versions(site_packages: str | Path | None = None) -> dict[str, str]:
    return installed_package_versions(site_packages, backend="solverr")


# A file transfer starts its own clock after article discovery.
attachment_deadline: ContextVar[float | None] = ContextVar(
    "attachment_deadline", default=None
)


class PreparationBudget:
    def __init__(
        self,
        seconds: float,
        runtime_context: Any = None,
        *,
        backend: str = "solverr",
    ):
        self.deadline = time.monotonic() + seconds
        self.attachment_deadline = attachment_deadline.get()
        self.context = runtime_context
        self.cancel_check = preparation_cancel_check.get()
        self.backend = backend

    def remaining(self) -> float:
        if self.context is not None:
            self.context.raise_if_cancelled()
        else:
            self.cancel_check()
            cancelled = request_cancel_check.get()
            if cancelled is not None and cancelled():
                raise RequestCancelledError("Browser preparation or access cancelled.")
        remaining = self.deadline - time.monotonic()
        if self.attachment_deadline is not None:
            remaining = min(remaining, self.attachment_deadline - time.monotonic())
        elif self.context is not None:
            remaining = min(
                remaining, self.context.browser_remaining_seconds(remaining)
            )
        if remaining <= 0:
            raise BrowserRuntimeFailure(
                f"{self.backend}_timeout",
                "Browser preparation or access deadline exhausted."
                if self.backend == "byparr"
                else "Solverr preparation or access deadline exhausted.",
            )
        return remaining

    def check(self) -> None:
        self.remaining()


class FetchBrowserPreparation:
    """Share in-flight work and successful preparation across request/batch users."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._results: dict[str, Future[Any]] = {}

    def run(
        self,
        component: str,
        prepare: Callable[[], Any],
        cancel_check: Callable[[], None] = lambda: None,
        *,
        valid: Callable[[Any], bool] | None = None,
    ) -> Any:
        cancel_check()
        with self._lock:
            future = self._results.get(component)
            if (
                future is not None
                and future.done()
                and valid is not None
                and not valid(future.result())
            ):
                self._results.pop(component, None)
                future = None
            owner = future is None
            if future is None:
                future = Future()
                self._results[component] = future
        if owner:
            try:
                token = preparation_cancel_check.set(cancel_check)
                try:
                    result = prepare()
                    cancel_check()
                finally:
                    preparation_cancel_check.reset(token)
            except BaseException as exc:
                with self._lock:
                    self._results.pop(component, None)
                future.set_exception(exc)
                raise
            else:
                future.set_result(result)
        while not future.done():
            cancel_check()
            try:
                return future.result(timeout=0.05)
            except TimeoutError:
                if future.done():
                    raise
        cancel_check()
        return future.result()


fetch_browser_preparation: ContextVar[FetchBrowserPreparation | None] = ContextVar(
    "fetch_browser_preparation", default=None
)


preparation_cancel_check: ContextVar[Callable[[], None]] = ContextVar(
    "preparation_cancel_check", default=lambda: None
)


def verify_package_installation() -> None:
    versions = package_versions()
    if versions != BROWSER_PACKAGE_PINS:
        raise ProviderFailure(
            NOT_CONFIGURED,
            f"Install paper-fetch-skill[browser] for the pinned browser packages. Expected {BROWSER_PACKAGE_PINS}, found {versions}.",
        )


def browser_cache_dir(env: Mapping[str, str]) -> Path:
    from platformdirs import user_cache_path

    configured = env.get("PLAYWRIGHT_BROWSERS_PATH", "").strip()
    if configured and configured != "0":
        return Path(configured).expanduser().resolve()
    if sys.platform == "linux":
        return (
            Path(env.get("XDG_CACHE_HOME") or Path.home() / ".cache")
            .expanduser()
            .resolve()
            / "paper-fetch"
        )
    return user_cache_path("paper-fetch", appauthor=False)


@dataclass(frozen=True)
class Component:
    key: str
    root: Path
    entry: Path

    def ready(self) -> bool:
        marker = self.root / "INSTALLATION_COMPLETE"
        return (
            not self.root.is_symlink()
            and marker.is_file()
            and marker.read_bytes() == MANIFEST[self.key]["sha256"].encode("ascii")
            and self.entry.is_file()
            and (
                all(
                    (self.entry.parent / source).is_file()
                    for source in (
                        "undetected_chromedriver/__init__.py",
                        "engines/chrome_engine.py",
                        "utils.py",
                    )
                )
                if self.key == "solverr"
                else os.access(self.entry, os.X_OK)
            )
        )


MANIFEST = json.loads(
    Path(__file__).with_name("solverr-manifest.json").read_text(encoding="utf-8")
)


def components(
    cache: Path, binary: str | None = None, driver: str | None = None
) -> list[Component]:
    source = cache / f"solverr-{SOLVERR_VERSION}"
    result = [Component("solverr", source, source / "src/sessions.py")]
    target = chrome_platform(sys.platform, platform.machine())
    if not target and not (binary and driver):
        raise ProviderFailure(
            NOT_CONFIGURED,
            "No matching Chrome for Testing bundle. Set PAPER_FETCH_BROWSER_BINARY_PATH and PAPER_FETCH_BROWSER_DRIVER_PATH.",
        )
    for name, override in (("chrome", binary), ("chromedriver", driver)):
        if override:
            continue
        key = f"{name}-{target}"
        root = cache / f"{key}-{CHROME_VERSION}"
        executable = name + (".exe" if sys.platform == "win32" else "")
        if name == "chrome" and sys.platform == "darwin":
            executable = (
                "Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"
            )
        result.append(Component(key, root, root / executable))
    return result


def inspect_chromium(
    cache: Path, binary: str | None = None, driver: str | None = None
) -> tuple[Path, str | None, bool]:
    items = components(cache, binary, driver)
    path = Path(binary) if binary else items[1].entry
    return path, None if binary else CHROME_VERSION, all(item.ready() for item in items)


def _unpack(archive: Path, staging: Path, budget: PreparationBudget) -> None:
    # CfT's macOS frameworks require internal relative symlinks. Create them
    # last so no extracted file can be written through one.
    links = {}
    with zipfile.ZipFile(archive) as source:
        for info in source.infolist():
            budget.check()
            if info.is_dir():
                continue
            relative = info.filename.split("/", 1)[1]
            path = staging / relative
            if "\\" in relative or not path.resolve().is_relative_to(staging.resolve()):
                raise ValueError("Unsafe browser archive path")
            path.parent.mkdir(parents=True, exist_ok=True)
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                target = source.read(info).decode()
                if Path(target).is_absolute() or not (
                    path.parent / target
                ).resolve().is_relative_to(staging.resolve()):
                    raise ValueError("Unsafe browser archive link")
                links[path] = target
                continue
            with source.open(info) as src, path.open("xb") as dest:
                while block := src.read(1024 * 1024):
                    budget.check()
                    dest.write(block)
            if mode & 0o111:
                path.chmod(0o755)
    for path, target in links.items():
        path.symlink_to(target)


def _install(item: Component, budget: PreparationBudget) -> None:
    pin = MANIFEST[item.key]
    with tempfile.TemporaryDirectory(dir=item.root.parent) as temporary:
        archive = Path(temporary) / "download.zip"
        digest = hashlib.sha256()
        with (
            urllib.request.urlopen(
                pin["url"], timeout=min(15, budget.remaining())
            ) as response,
            archive.open("wb") as out,
        ):
            while block := response.read(256 * 1024):
                budget.check()
                digest.update(block)
                out.write(block)
        if digest.hexdigest() != pin["sha256"]:
            raise ValueError(f"SHA-256 mismatch for {item.key}")
        staging = Path(temporary) / "verified"
        _unpack(archive, staging, budget)
        entry = staging / item.entry.relative_to(item.root)
        (staging / "INSTALLATION_COMPLETE").write_text(
            digest.hexdigest(), encoding="ascii"
        )
        if not Component(item.key, staging, entry).ready():
            raise ValueError(f"Missing executable or source for {item.key}")
        if (
            item.key != "solverr"
            and _version(entry, budget, chrome=item.key.startswith("chrome-"))
            != CHROME_VERSION
        ):
            raise ValueError(f"Unexpected version for {item.key}")
        budget.check()
        if item.root.is_symlink():
            raise ValueError("Refusing a linked browser cache entry")
        if item.root.exists():
            item.root.rename(Path(temporary) / "incomplete")
        staging.rename(item.root)


@dataclass(frozen=True)
class SolverrRuntime:
    source: Path
    chrome: Path
    driver: Path
    chrome_version: str
    driver_version: str
    dependencies: Path | None = None
    stealth_executable: Path | None = None


def _version(path: Path, budget: PreparationBudget, *, chrome: bool) -> str:
    command = [str(path), "--version"]
    if sys.platform == "win32" and chrome:
        command = [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "(Get-Item -LiteralPath $env:PF_VERSION_FILE).VersionInfo.ProductVersion",
        ]
    output = subprocess.check_output(
        command,
        env={**os.environ, "PF_VERSION_FILE": str(path)},
        text=True,
        stderr=subprocess.STDOUT,
        timeout=min(5, budget.remaining()),
    )
    match = re.search(r"\b\d+\.\d+\.\d+\.\d+\b", output)
    if not match:
        raise ValueError(f"Cannot determine version of {path.name}")
    return match[0]


def prepare_solverr(
    config: BrowserRuntimeConfig,
    *,
    runtime_context: Any = None,
    budget: PreparationBudget | None = None,
) -> SolverrRuntime:
    verify_package_installation()
    limit = budget or PreparationBudget(config.timeout_ms / 1000, runtime_context)
    env = runtime_context.env if runtime_context is not None else os.environ
    cache = config.browser_cache_dir or browser_cache_dir(env)
    items = components(cache, config.binary_path, config.driver_path)

    def prepare() -> SolverrRuntime:
        try:
            if not all(item.ready() for item in items):
                cache.mkdir(parents=True, exist_ok=True)
                lease = FileLock(str(cache / ".paper-fetch-solverr.lock"))
                while True:
                    try:
                        lease.acquire(timeout=min(0.05, limit.remaining()))
                        break
                    except Timeout:
                        pass
                try:
                    for item in items:
                        if not item.ready():
                            _install(item, limit)
                finally:
                    lease.release()
            chrome = Path(config.binary_path) if config.binary_path else items[1].entry
            driver = Path(config.driver_path) if config.driver_path else items[-1].entry
            cv = _version(chrome, limit, chrome=True)
            dv = _version(driver, limit, chrome=False)
            if (
                not config.binary_path
                and cv != CHROME_VERSION
                or not config.driver_path
                and dv != CHROME_VERSION
                or cv.rsplit(".", 1)[0] != dv.rsplit(".", 1)[0]
            ):
                raise ValueError(
                    f"Incompatible Chrome {cv} and ChromeDriver {dv}. Configure matching binaries."
                )
            from .service_dependencies import prepare_dependencies, prepare_stealth

            dependencies = prepare_dependencies(cache, limit)
            stealth_executable = prepare_stealth(dependencies, limit, cache=cache)
            return SolverrRuntime(
                items[0].entry.parent,
                chrome,
                driver,
                cv,
                dv,
                dependencies,
                stealth_executable,
            )
        except (
            OSError,
            ValueError,
            RuntimeError,
            subprocess.SubprocessError,
            zipfile.BadZipFile,
        ) as exc:
            raise BrowserRuntimeFailure(
                "solverr_preparation_failed", f"Solverr preparation failed: {exc}"
            ) from exc

    scope = fetch_browser_preparation.get()
    if scope is None:
        return prepare()
    return scope.run(
        str((cache, config.binary_path, config.driver_path)),
        prepare,
        limit.check,
        valid=lambda runtime: (
            all(item.ready() for item in items)
            and runtime.chrome.is_file()
            and runtime.driver.is_file()
        ),
    )


def prepare_chromium(
    config: BrowserRuntimeConfig, *, runtime_context: Any = None
) -> Path:
    return prepare_solverr(config, runtime_context=runtime_context).chrome

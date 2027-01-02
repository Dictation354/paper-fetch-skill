"""Read-only browser selection facts shared by static discovery and runtime."""

from __future__ import annotations

import contextlib
import platform
import sys
from importlib import metadata
from pathlib import Path

CHROMIUM_PROFILE_SUBDIRECTORY = "solverr"
CHROMIUM_EXECUTABLE_ENV = "PAPER_FETCH_BROWSER_BINARY_PATH"
CHROMIUM_DRIVER_ENV = "PAPER_FETCH_BROWSER_DRIVER_PATH"
SOLVERR_VERSION = "1.11.0"
CHROME_VERSION = "159.0.8154.112"

CHROMIUM_PACKAGE_PINS = {
    "selenium": "4.55.0",
    "func-timeout": "4.3.5",
    "requests": "2.34.2",
    "websockets": "17.4",
    "packaging": "26.4",
    "playwright": "1.66.1",
}
BYPARR_PACKAGE_PINS = {
    "invisible-core": "79.93.0",
    "invisible-playwright": "79.67.0",
    "playwright": CHROMIUM_PACKAGE_PINS["playwright"],
}


def selected_backend(*, provider: str) -> str:
    return platform_backend(sys.platform, platform.machine(), provider=provider)


def platform_backend(system: str, machine: str, *, provider: str) -> str:
    if (
        provider == "ams"
        and system in {"linux", "win32"}
        and machine.lower() in {"amd64", "x86_64"}
    ):
        return "byparr"
    return "solverr"


def engine_name(backend: str | None = None) -> str:
    return "invisible" if backend == "byparr" else "chrome"


def supported_platform() -> bool:
    machine = platform.machine().lower()
    return (
        sys.platform in {"win32", "linux"}
        and machine in {"amd64", "x86_64", "aarch64", "arm64"}
    ) or (sys.platform == "darwin" and machine in {"x86_64", "arm64", "aarch64"})


def browser_package_pins(backend: str | None = None) -> dict[str, str]:
    if backend == "byparr":
        return BYPARR_PACKAGE_PINS
    return CHROMIUM_PACKAGE_PINS


def package_versions(
    site_packages: str | Path | None = None, *, backend: str | None = None
) -> dict[str, str]:
    pins = browser_package_pins(backend)
    if site_packages is not None:
        return {
            name: distribution.version
            for distribution in metadata.distributions(path=[str(site_packages)])
            if (name := distribution.metadata["Name"].lower().replace("_", "-")) in pins
        }
    versions = {}
    for name in pins:
        with contextlib.suppress(metadata.PackageNotFoundError):
            versions[name] = metadata.version(name)
    return versions


def verify_browser_package_versions(
    site_packages: str | Path | None = None,
) -> dict[str, str]:
    pins = browser_package_pins()
    versions = package_versions(site_packages)
    if selected_backend(provider="ams") == "byparr":
        pins = pins | BYPARR_PACKAGE_PINS
        versions = versions | package_versions(site_packages, backend="byparr")
    if versions != pins:
        raise RuntimeError(
            f"Expected pinned browser packages {pins}; found {versions}."
        )
    return versions


def browser_label(backend: str | None = None) -> str:
    return "Byparr (Invisible)" if backend == "byparr" else "Solverr Chrome"


def chrome_platform(system: str, machine: str) -> str | None:
    machine = machine.lower()
    if machine in {"arm64", "aarch64"}:
        return {"darwin": "mac-arm64", "linux": "linux-arm64"}.get(system)
    if machine in {"x86_64", "amd64"}:
        return {"darwin": "mac-x64", "linux": "linux64", "win32": "win64"}.get(system)
    return None

"""Read-only browser selection facts shared by static discovery and runtime."""

from __future__ import annotations

import contextlib
import platform
import sys
from collections.abc import Mapping
from importlib import metadata
from pathlib import Path

CHROMIUM_PROFILE_SUBDIRECTORY = "chromium"
CHROMIUM_EXECUTABLE_ENV = "SCRAPLING_EXECUTABLE_PATH"

CHROMIUM_PACKAGE_PINS = {
    "scrapling": "0.5.2",
    "patchright": "1.64.4",
    "playwright": "1.65.3",
}
BYPARR_PACKAGE_PINS = {
    "invisible-core": "71.85.0",
    "invisible-playwright": "0.61.0",
    "playwright": CHROMIUM_PACKAGE_PINS["playwright"],
}


def selected_backend(env: Mapping[str, str], *, provider: str) -> str:
    return platform_backend(sys.platform, platform.machine(), provider=provider)


def platform_backend(system: str, machine: str, *, provider: str) -> str:
    if (
        provider == "ams"
        and system in {"linux", "win32"}
        and machine.lower() in {"amd64", "x86_64"}
    ):
        return "byparr"
    return "scrapling"


def engine_name(backend: str | None = None) -> str:
    return "invisible" if backend == "byparr" else "chromium"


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
    if selected_backend({}, provider="ams") == "byparr":
        pins = pins | BYPARR_PACKAGE_PINS
        versions = versions | package_versions(site_packages, backend="byparr")
    if versions != pins:
        raise RuntimeError(
            f"Expected pinned browser packages {pins}; found {versions}."
        )
    return versions


def browser_label(backend: str | None = None) -> str:
    return "Byparr (Invisible)" if backend == "byparr" else "Scrapling Chromium"

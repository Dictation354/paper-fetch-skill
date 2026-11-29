"""Read-only browser selection facts shared by static discovery and runtime."""

from __future__ import annotations

import contextlib
import platform
import sys
from collections.abc import Mapping
from importlib import metadata
from pathlib import Path

BYPARR_MANIFEST_PATH = (
    Path(__file__).parent / "providers" / "browser_runtime" / "byparr-manifest.json"
)

CHROMIUM_PROFILE_SUBDIRECTORY = "chromium"

CHROMIUM_PACKAGE_PINS = {
    "scrapling": "0.5.1",
    "patchright": "1.64.4",
    "playwright": "1.65.2",
}
BYPARR_PACKAGE_PINS = {
    "invisible-playwright": "0.59.0",
    "invisible-core": "69.82.0",
    "playwright": "1.65.2",
}


def platform_backend(platform_name: str, machine: str) -> str:
    if platform_name in {"linux", "win32"} and machine.lower() in {"amd64", "x86_64"}:
        return "byparr"
    return "scrapling"


def selected_backend(env: Mapping[str, str], *, provider: str) -> str:
    del env, provider
    return platform_backend(sys.platform, platform.machine())


def engine_name(backend: str | None = None) -> str:
    return (
        "invisible"
        if (backend or selected_backend({}, provider="")) == "byparr"
        else "chromium"
    )


def supported_platform() -> bool:
    machine = platform.machine().lower()
    return (
        sys.platform in {"win32", "linux"}
        and machine in {"amd64", "x86_64", "aarch64", "arm64"}
    ) or (sys.platform == "darwin" and machine in {"x86_64", "arm64", "aarch64"})


def browser_package_pins(backend: str | None = None) -> dict[str, str]:
    return (
        BYPARR_PACKAGE_PINS
        if (backend or selected_backend({}, provider="")) == "byparr"
        else CHROMIUM_PACKAGE_PINS
    )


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
    backend = selected_backend({}, provider="")
    pins = browser_package_pins(backend)
    versions = package_versions(site_packages, backend=backend)
    if versions != pins:
        raise RuntimeError(
            f"Expected pinned {backend} packages {pins}; found {versions}."
        )
    if site_packages is not None:
        other = "scrapling" if backend == "byparr" else "byparr"
        extras = package_versions(site_packages, backend=other).keys() - pins.keys()
        if extras:
            raise RuntimeError(f"Unexpected packages for {backend}: {sorted(extras)}")
    return versions


def browser_label(backend: str | None = None) -> str:
    return (
        "Byparr + Invisible"
        if engine_name(backend) == "invisible"
        else "Scrapling Chromium"
    )

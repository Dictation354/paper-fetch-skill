"""Shared post-install preparation for supported browser backends."""

from __future__ import annotations

import shlex
import sys
import tempfile
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from . import offline_setup as wizard
from .browser_runtime_policy import selected_backend

if TYPE_CHECKING:
    from .offline_setup import Setup


def preparation_targets() -> dict[str, str]:
    targets = {"Solverr Chrome": "pnas"}
    if selected_backend(provider="ams") == "byparr":
        targets["Byparr"] = "ams"
    return targets


def prepare(setup: Setup, *, interactive: bool) -> None:
    if sys.platform == "linux":
        missing = {
            name: packages
            for name, packages in wizard.BROWSER_LIBRARIES.items()
            if wizard.library_status(name) == "missing"
        }
        for name in missing:
            setup.report(name, "missing")
        if missing and wizard.apt_supported():
            packages = [
                wizard.apt_package(candidates) for candidates in missing.values()
            ]
            command = [
                "sudo",
                "apt-get",
                "install",
                "--",
                *sorted({p for p in packages if p}),
            ]
            setup.report(
                "Browser libraries", "installation available", shlex.join(command)
            )
            if (
                len(command) > 4
                and interactive
                and wizard.confirm(
                    "Install browser system libraries? Network, system directories; sudo alone receives your password.\n"
                    + shlex.join(command)
                )
            ):
                setup.install_packages("Browser libraries", command)
        elif missing:
            setup.report(
                "Browser libraries",
                "missing",
                "Use your distribution's package manager to provide: "
                + ", ".join(missing),
            )
        if missing:
            for name in missing:
                setup.report(name, wizard.library_status(name))
            if all(wizard.library_status(name) == "ready" for name in missing):
                setup.report(
                    "Browser libraries", "ready", "System dependencies rechecked"
                )

    for name, provider in preparation_targets().items():
        setup.step(name, partial(prepare_browser, setup, name=name, provider=provider))


def prepare_browser(setup: Setup, *, name: str, provider: str) -> None:
    from .browser_runtime_policy import browser_label
    from .providers.browser_runtime.api import (
        create_runtime_manager,
        load_runtime_config,
        prepare_runtime,
    )
    from .runtime import RuntimeContext

    config = load_runtime_config(
        setup.env, provider=provider, doi="probe://browser/installation"
    )
    label = browser_label(config.backend)
    setup.report(name, "preparing", f"Preparing the pinned {label} executable")
    executable = prepare_runtime(replace(config, timeout_ms=600_000))
    local_env = {**setup.env, "BROWSER_TIMEZONE": "UTC", "BROWSER_LOCALE": "en-US"}
    with tempfile.TemporaryDirectory(prefix="paper-fetch-browser-check-") as directory:
        manager = create_runtime_manager(
            replace(
                config,
                profile_dir=Path(directory),
                headless=True,
                binary_path=str(executable),
            ),
            runtime_context=RuntimeContext(env=local_env),
        )
        try:
            context = manager.new_context()
            page = context.new_page()
            assert page.url == "about:blank"
            page.title()
        finally:
            manager.close()
    setup.report(name, "ready", f"{label} launched: {executable}")

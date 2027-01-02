"""Use the locally prepared browser in publisher integration contracts."""

import json
import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

import pytest

from paper_fetch.providers.browser_runtime.preparation import (
    BROWSER_PACKAGE_PINS,
    browser_cache_dir,
    inspect_chromium,
    package_versions,
)


def prepared_executable() -> Path:
    if package_versions() != BROWSER_PACKAGE_PINS:
        pytest.skip("requires the pinned Chromium browser packages")
    path, _, installed = inspect_chromium(browser_cache_dir(os.environ))
    if not installed:
        pytest.skip("requires a prepared Chromium executable")
    return path


@contextmanager
def prepared_browser(monkeypatch=None, *, headless=True, main_world_eval=False):
    del monkeypatch, main_world_eval
    if (
        sys.platform == "linux"
        and not headless
        and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    ):
        pytest.skip("headed Linux browser requires a display")
    # DOM-policy contracts use a local browser directly. Native ownership,
    # navigation and engine handoff have their own service integration contracts.
    from playwright.sync_api import sync_playwright

    with (
        tempfile.TemporaryDirectory(prefix="paper-fetch-dom-") as directory,
        sync_playwright() as playwright,
    ):
        default = Path(directory) / "Default"
        default.mkdir()
        (default / "Preferences").write_text(
            json.dumps({"plugins": {"always_open_pdf_externally": True}})
        )
        context = playwright.chromium.launch_persistent_context(
            directory,
            executable_path=str(prepared_executable()),
            headless=headless,
        )
        try:
            yield context.browser
        finally:
            context.close()

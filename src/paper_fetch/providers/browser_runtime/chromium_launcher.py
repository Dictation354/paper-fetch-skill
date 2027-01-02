"""Own one Solverr Chrome session and publish only its loopback CDP endpoint."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

SHUTDOWN_GRACE_SECONDS = 5


def descendant_process_groups(root_pid: int, *, timeout: float = 1) -> set[int]:
    # ChromeDriver starts Chromium as a separate process-group leader on POSIX.
    try:
        table = subprocess.check_output(
            ["/bin/ps", "-axo", "pid=,ppid=,pgid="], text=True, timeout=timeout
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    children: dict[int, list[tuple[int, int]]] = {}
    for row in table.strip().splitlines():
        pid, parent, group = map(int, row.split())
        children.setdefault(parent, []).append((pid, group))
    pending = [root_pid]
    groups = set()
    while pending:
        for pid, group in children.get(pending.pop(), ()):
            if pid == group:
                groups.add(group)
            pending.append(pid)
    return groups


def _watch_controller(fd: int, shutdown: threading.Event) -> None:
    with os.fdopen(fd, "rb") as pipe:
        pipe.read()
    deadline = time.monotonic() + SHUTDOWN_GRACE_SECONDS
    pid = os.getpid()
    groups = descendant_process_groups(pid)
    shutdown.set()
    # Keep tracking during startup cancellation, when ChromeDriver may still
    # spawn Chromium. The daemon thread exits with a cleanly stopped launcher.
    while (remaining := deadline - time.monotonic()) > 0.1:
        time.sleep(0.1)
        remaining = deadline - time.monotonic()
        if remaining > 0:
            groups.update(descendant_process_groups(pid, timeout=min(1, remaining)))
    time.sleep(max(0.0, deadline - time.monotonic()))
    for group in groups - {pid}:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(group, signal.SIGKILL)
    if os.getpgrp() == pid:
        os.killpg(pid, signal.SIGKILL)
    else:
        os.kill(pid, signal.SIGKILL)


def _serve(root: Path, settings: dict, shutdown: threading.Event) -> None:
    from paper_fetch.providers.browser_runtime.paths import _atomic_write_json

    # Solverr uses top-level imports. Only this isolated interpreter sees them.
    sys.path.insert(0, settings["source"])
    import undetected_chromedriver as uc
    from sessions import SessionStore

    profile = Path(settings["profile"])
    preferences = profile / "Default" / "Preferences"
    stored = (
        json.loads(preferences.read_text(encoding="utf-8"))
        if preferences.is_file()
        else {}
    )
    stored.setdefault("plugins", {})["always_open_pdf_externally"] = True
    stored.setdefault("session", {})["restore_on_startup"] = (
        5  # Open a new tab without revisiting old papers.
    )
    _atomic_write_json(preferences, stored)

    # Solverr modifies its driver in place. Never hand it a shared executable.
    driver = root / ("chromedriver.exe" if os.name == "nt" else "chromedriver")
    shutil.copyfile(settings["driver"], driver)
    driver.chmod(0o700)
    uc.Patcher.data_path = str(root)
    os.environ.pop("SE_CHROMEDRIVER", None)
    os.environ["SE_OFFLINE"] = "true"
    os.environ["NO_PROXY"] = "localhost,127.0.0.1"

    def build(_proxy: Any) -> Any:
        options = uc.ChromeOptions()
        options.add_argument("--remote-debugging-address=127.0.0.1")
        options.add_argument("--no-first-run")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-component-update")
        options.add_argument("--disable-background-networking")
        options.accept_insecure_certs = False
        return uc.Chrome(
            options=options,
            user_data_dir=str(profile),
            browser_executable_path=settings["chrome"],
            driver_executable_path=str(driver),
            version_main=int(settings["version"].split(".")[0]),
            headless=settings["headless"],
            use_subprocess=True,
        )

    store = SessionStore(build, lambda browser: browser.quit())
    session, _ = store.create()
    try:
        browser = session.payload
        host, port = browser.options.debugger_address.split(":")
        if host != "127.0.0.1" or browser.capabilities["acceptInsecureCerts"]:
            raise RuntimeError("Unsafe Solverr session")
        _atomic_write_json(
            root / "ready.json", {"endpoint": f"http://127.0.0.1:{int(port)}"}
        )
        while not shutdown.wait(0.05) and not (root / "shutdown").exists():
            if browser.service.process.poll() is not None:
                raise RuntimeError("ChromeDriver stopped")
    finally:
        store.destroy(session.session_id)


def main() -> None:
    shutdown = threading.Event()
    if len(sys.argv) > 2:
        fd = int(sys.argv[2])
        os.set_inheritable(fd, False)
        threading.Thread(
            target=_watch_controller, args=(fd, shutdown), daemon=True
        ).start()
    config = Path(sys.argv[1])
    root = config.parent
    settings = json.loads(config.read_text(encoding="utf-8"))
    while not (root / "start").exists():
        if shutdown.wait(0.01):
            return
    if shutdown.is_set():
        return
    sys.path[:0] = settings["site_paths"]
    sys.dont_write_bytecode = True
    _serve(root, settings, shutdown)


if __name__ == "__main__":
    main()

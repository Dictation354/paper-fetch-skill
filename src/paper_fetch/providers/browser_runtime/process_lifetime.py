"""Process-tree ownership shared by the native service and its controller."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import threading
import time
from pathlib import Path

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


def recorded_process_groups(root: Path) -> set[int]:
    path = root / "owned-process-groups.json"
    if not path.exists():
        return set()
    return set(json.loads(path.read_text(encoding="utf-8")))


def _watch_controller(fd: int, shutdown: threading.Event, root: Path) -> None:
    with os.fdopen(fd, "rb") as pipe:
        pipe.read()
    deadline = time.monotonic() + SHUTDOWN_GRACE_SECONDS
    pid = os.getpid()
    groups = descendant_process_groups(pid) | recorded_process_groups(root)
    shutdown.set()
    # Keep tracking during startup cancellation, when ChromeDriver may still
    # spawn Chromium. The daemon thread exits with a cleanly stopped launcher.
    while (remaining := deadline - time.monotonic()) > 0.1:
        time.sleep(0.1)
        groups.update(recorded_process_groups(root))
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

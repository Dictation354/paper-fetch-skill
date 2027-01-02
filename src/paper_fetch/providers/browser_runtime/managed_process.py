"""Own a browser subprocess and all of its drivers and browser children."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any, BinaryIO, cast

from .paths import _atomic_write_json
from .process_lifetime import (
    SHUTDOWN_GRACE_SECONDS,
    descendant_process_groups,
    recorded_process_groups,
)


class ManagedProcess:
    def __init__(
        self,
        root: Path,
        settings: dict[str, Any],
        env: dict[str, str],
        *,
        launcher: str = "service_launcher.py",
    ):
        self.root = root
        self.log = root / "service.log"
        self.job = None
        self.lifetime_pipe: BinaryIO | None = None
        self.groups: set[int] = set()
        config = root / "config.json"
        _atomic_write_json(
            config,
            {
                **settings,
                "site_paths": [
                    str(Path(__file__).resolve().parents[3]),
                    *(
                        str(Path(path).resolve())
                        for path in sys.path
                        if Path(path).name in {"site-packages", "dist-packages"}
                    ),
                ],
            },
        )
        launcher_path = Path(__file__).with_name(launcher)
        command = [sys.executable, "-I", "-S", str(launcher_path), str(config)]
        options: dict[str, Any] = {}
        with contextlib.ExitStack() as stack:
            if os.name != "nt":
                reader, writer = os.pipe()
                stack.callback(os.close, reader)
                command.append(str(reader))
                options["pass_fds"] = (reader,)
                self.lifetime_pipe = os.fdopen(writer, "wb")
            try:
                with self.log.open("wb") as stream:
                    self.process = subprocess.Popen(
                        command,
                        stdout=stream,
                        stderr=stream,
                        env=env,
                        start_new_session=os.name != "nt",
                        creationflags=(
                            cast(Any, subprocess).CREATE_NO_WINDOW
                            if os.name == "nt"
                            else 0
                        ),
                        **options,
                    )
            except BaseException:
                if self.lifetime_pipe is not None:
                    self.lifetime_pipe.close()
                raise
        try:
            if os.name == "nt":
                from .windows_job import WindowsProcessJob

                self.job = WindowsProcessJob(self.process)
            (root / "start").touch()
        except BaseException:
            self.close()
            raise

    def track_process_groups(self) -> None:
        if os.name == "nt":
            return
        self.groups.update(recorded_process_groups(self.root))
        if self.process.poll() is not None:
            return
        # Chrome can spawn helpers as a detached process-group
        # leader. Retain its group while the controller still owns the tree.
        self.groups.update(descendant_process_groups(self.process.pid))

    def close(self, *, graceful: bool = False) -> None:
        self.track_process_groups()
        try:
            if self.lifetime_pipe is not None:
                self.lifetime_pipe.close()
                self.lifetime_pipe = None
            if graceful and self.process.poll() is None:
                if os.name == "nt":
                    (self.root / "shutdown").touch()
                with contextlib.suppress(subprocess.TimeoutExpired):
                    self.process.wait(
                        timeout=SHUTDOWN_GRACE_SECONDS
                        if os.name == "nt"
                        else SHUTDOWN_GRACE_SECONDS + 1
                    )
        finally:
            if self.job is not None:
                self.job.close()
            elif os.name != "nt":
                # The group can still contain a browser/driver after the leader exits.
                for group in self.groups | {self.process.pid}:
                    with contextlib.suppress(ProcessLookupError, PermissionError):
                        os.killpg(group, signal.SIGKILL)
            elif self.process.poll() is None:
                self.process.kill()
            self.process.wait(timeout=5)

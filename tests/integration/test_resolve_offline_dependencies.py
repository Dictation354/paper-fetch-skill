from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from tests.support.offline_dependencies import _fragment, _merge

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_verify_cli_runs_without_resolver_site_packages(tmp_path: Path) -> None:
    snapshot_root = tmp_path / "snapshot"
    (snapshot_root / "runtime-wheels").mkdir(parents=True)
    (snapshot_root / "support-wheels").mkdir()
    fragment = _fragment("linux-x86_64-cp311")
    fragment["dependencies"] = []
    fragment["support_wheels"] = []
    manifest = _merge(tmp_path / "manifest", fragment)

    completed = subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            str(REPO_ROOT / "scripts" / "resolve_offline_dependencies.py"),
            "verify",
            "--manifest",
            str(manifest),
            "--target",
            "linux-x86_64-cp311",
            "--snapshot-root",
            str(snapshot_root),
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 0, completed.stderr

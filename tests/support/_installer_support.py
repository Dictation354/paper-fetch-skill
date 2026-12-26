from __future__ import annotations

import csv
import stat
import subprocess
import textwrap
from pathlib import Path


def write_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(content).lstrip(), encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def write_posix_command_wrappers(staging: Path) -> None:
    """Generate the actual release launchers for installer process contracts."""
    builder = Path(__file__).resolve().parents[2] / "scripts/build-offline-package.sh"
    script = builder.read_text(encoding="utf-8")
    function = script.split("write_cmd_wrappers() {", 1)[1].split(
        "write_offline_readme()", 1
    )[0]
    subprocess.run(
        [
            "bash",
            "-c",
            "set -eu\nlog() { :; }\nwrite_cmd_wrappers() {"
            + function
            + '\nwrite_cmd_wrappers "$1"',
            "test-launchers",
            str(staging),
        ],
        check=True,
    )


def _install_fake_distribution(site_packages: Path, name: str, version: str) -> None:
    package_name = name.replace("-", "_")
    package = site_packages / package_name
    metadata = site_packages / f"{package_name}-{version}.dist-info"
    package.mkdir(parents=True)
    metadata.mkdir()
    (package / "__init__.py").write_text(
        f"__version__ = {version!r}\n", encoding="utf-8"
    )
    (metadata / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n",
        encoding="utf-8",
    )
    with (metadata / "RECORD").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([f"{package_name}/__init__.py", "", ""])
        writer.writerow([f"{metadata.name}/METADATA", "", ""])
        writer.writerow([f"{metadata.name}/RECORD", "", ""])


def _shell_function(script: str, name: str, next_name: str) -> str:
    start = script.index(f"{name}()")
    end = script.index(f"{next_name}()", start)
    return script[start:end]

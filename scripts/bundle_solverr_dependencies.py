#!/usr/bin/env python3
"""Build and install the private, hash-locked native Solverr dependency set."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def build_wheelhouse(lock: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="paper-fetch-solverr-sources-") as tmp:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "download",
                "--no-deps",
                "--require-hashes",
                "--dest",
                tmp,
                "-r",
                str(lock),
            ],
            check=True,
        )
        # Source-only func-timeout is built from the hash-verified source archive.
        # Freeze the resulting wheel hash in the offline dependency manifest.
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "wheel",
                "--no-deps",
                "--wheel-dir",
                str(destination),
                *(str(path) for path in sorted(Path(tmp).iterdir())),
            ],
            check=True,
        )


def install(wheelhouse: Path, destination: Path) -> None:
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-index",
            "--no-deps",
            "--target",
            str(destination),
            *(str(path) for path in sorted(wheelhouse.glob("*.whl"))),
        ],
        check=True,
    )
    from paper_fetch.providers.browser_runtime.service_dependencies import (
        dependency_versions,
        required_versions,
    )

    if dependency_versions(destination) != required_versions():
        raise RuntimeError(
            "Bundled Solverr dependencies do not match the complete lock"
        )
    (destination / "INSTALLATION_COMPLETE").write_text("1\n", encoding="ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheelhouse", required=True, type=Path)
    parser.add_argument("--destination", type=Path)
    parser.add_argument("--lock", type=Path)
    args = parser.parse_args()
    frozen = os.environ.get("PAPER_FETCH_FROZEN_SOLVERR_WHEELS")
    if frozen:
        # The release workflow has verified this target's wheel hashes.
        args.wheelhouse = Path(frozen)
    elif args.lock is not None:
        build_wheelhouse(args.lock, args.wheelhouse)
    if args.destination is not None:
        install(args.wheelhouse, args.destination)


if __name__ == "__main__":
    main()

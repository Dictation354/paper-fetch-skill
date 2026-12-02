"""Install formula conversion backends and the offline MathJax validator."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path

from .paths import (
    FORMULA_NODE_SCRIPT_NAME,
    FORMULA_NODE_WORKER_SCRIPT_NAME,
    TEXMATH_EXECUTABLE_NAMES,
    bundled_formula_resources,
    default_user_formula_tools_dir,
)

TEXMATH_VERSION = "0.13.3.5"
_TEXMATH_VERSION_PATTERN = re.compile(r"(?m)^Version ([0-9]+(?:\.[0-9]+)+)\s*$")
_CABAL_UPDATE_ATTEMPTS = 3
MINIMUM_NODE_VERSION = (22, 12, 0)


def log(message: str) -> None:
    print(f"\033[1;34m==>\033[0m {message}")


def warn(message: str) -> None:
    print(f"\033[1;33m!!\033[0m {message}", file=sys.stderr)


def _temporary_log_path(log_prefix: str) -> Path:
    fd, log_path = tempfile.mkstemp(prefix=log_prefix, suffix=".log")
    os.close(fd)
    return Path(log_path)


def _remove_log_file(log_file: Path) -> None:
    try:
        log_file.unlink(missing_ok=True)
    except OSError as exc:
        warn(f"Could not remove build log {log_file}: {exc}")


def _warn_log_tail(log_file: Path) -> None:
    try:
        with log_file.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - 8192))
            tail = handle.read().decode("utf-8", errors="replace")
        warn("Build log tail:\n" + "\n".join(tail.splitlines()[-40:]))
    except OSError as exc:
        warn(f"Could not read build log {log_file}: {exc}")


def _run_with_log(log_prefix: str, args: list[str], *, cwd: Path | None = None) -> bool:
    log_file = _temporary_log_path(log_prefix)
    try:
        with log_file.open("w", encoding="utf-8") as handle:
            process = subprocess.run(
                args,
                cwd=str(cwd) if cwd else None,
                stdout=handle,
                stderr=subprocess.STDOUT,
                text=True,
                check=False,
            )
        if process.returncode == 0:
            _remove_log_file(log_file)
            return True
        warn(f"{' '.join(args[:2])} failed. Build log: {log_file}")
        _warn_log_tail(log_file)
        return False
    except OSError as exc:
        warn(f"Could not run {' '.join(args)}: {exc}")
        _remove_log_file(log_file)
        return False


def texmath_version(path: Path) -> str | None:
    if not path.exists() or not os.access(path, os.X_OK):
        return None
    try:
        process = subprocess.run(
            [str(path), "--version"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    if process.returncode != 0:
        return None
    match = _TEXMATH_VERSION_PATTERN.search(
        f"{process.stdout or ''}\n{process.stderr or ''}"
    )
    return match.group(1) if match else None


def have_working_texmath(path: Path) -> bool:
    return texmath_version(path) == TEXMATH_VERSION


def texmath_target_path(target_dir: Path) -> Path:
    name = "texmath.exe" if os.name == "nt" else "texmath"
    return target_dir / "bin" / name


def stage_bundled_node_workspace(target_dir: Path) -> Path:
    target_dir.mkdir(parents=True, exist_ok=True)
    resource_root = bundled_formula_resources()
    for name in (
        FORMULA_NODE_SCRIPT_NAME,
        FORMULA_NODE_WORKER_SCRIPT_NAME,
        "tex_validation_worker.mjs",
        "mathjax_engine.mjs",
        "package.json",
        "package-lock.json",
    ):
        resource = resource_root.joinpath(name)
        payload = resource.read_bytes()
        destination = target_dir / name
        if destination.exists() and destination.read_bytes() == payload:
            continue
        destination.write_bytes(payload)
    return target_dir


def reuse_texmath_from_path(target_dir: Path) -> bool:
    system_texmath = next(
        (
            candidate
            for name in TEXMATH_EXECUTABLE_NAMES
            if (candidate := shutil.which(name))
        ),
        None,
    )
    if not system_texmath:
        return False
    source = Path(system_texmath)
    if not have_working_texmath(source):
        return False
    target = texmath_target_path(target_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target != source:
        target.unlink(missing_ok=True)
        shutil.copy2(source, target)
    log(f"Using existing texmath {TEXMATH_VERSION} at {source}")
    return True


def install_texmath_with_cabal(target_dir: Path) -> bool:
    cabal = shutil.which("cabal")
    if not cabal:
        return False
    log(f"Attempting to install texmath {TEXMATH_VERSION} with cabal")
    for attempt in range(1, _CABAL_UPDATE_ATTEMPTS + 1):
        if _run_with_log("texmath-cabal-update-", [cabal, "update"]):
            break
        if attempt == _CABAL_UPDATE_ATTEMPTS:
            return False
        delay = 2**attempt
        warn(
            f"cabal update attempt {attempt}/{_CABAL_UPDATE_ATTEMPTS} failed; "
            f"retrying in {delay} seconds."
        )
        time.sleep(delay)
    return _run_with_log(
        "texmath-cabal-",
        [
            cabal,
            "install",
            f"texmath-{TEXMATH_VERSION}",
            "-fexecutable",
            f"--installdir={target_dir / 'bin'}",
            "--install-method=copy",
            "--overwrite-policy=always",
            "--package-env=none",
        ],
    )


def install_texmath_with_stack(target_dir: Path) -> bool:
    stack = shutil.which("stack")
    if not stack:
        return False
    log(f"Attempting to install texmath {TEXMATH_VERSION} with stack")
    return _run_with_log(
        "texmath-stack-",
        [
            stack,
            "install",
            f"texmath-{TEXMATH_VERSION}",
            "--flag",
            "texmath:executable",
            "--local-bin-path",
            str(target_dir / "bin"),
        ],
    )


def ensure_texmath(target_dir: Path) -> bool:
    target = texmath_target_path(target_dir)
    if have_working_texmath(target):
        log(f"Formula backend ready: texmath {TEXMATH_VERSION} ({target})")
        return True
    if reuse_texmath_from_path(target_dir):
        return True
    if install_texmath_with_cabal(target_dir) or install_texmath_with_stack(target_dir):
        if have_working_texmath(target):
            log(f"Formula backend ready: texmath {TEXMATH_VERSION} ({target})")
            return True
        warn(
            "texmath build reported success but the installed binary could not be executed."
        )
    return False


def ensure_mathml_to_latex(target_dir: Path, *, install_node: bool) -> bool:
    if not install_node:
        warn(
            "Skipping Node formula conversion and validation because --no-node was set."
        )
        return False
    node = shutil.which("node")
    npm = shutil.which("npm")
    if not node:
        warn("node not found; mathml-to-latex fallback is unavailable.")
        return False
    if not npm:
        warn("npm not found; mathml-to-latex fallback is unavailable.")
        return False

    try:
        probe = subprocess.run(
            [node, "--version"], capture_output=True, text=True, check=False
        )
        version = tuple(
            int(part) for part in probe.stdout.strip().removeprefix("v").split(".")
        )
        if probe.returncode != 0 or version < MINIMUM_NODE_VERSION:
            warn(
                "Formula Node dependencies require Node.js >=22.12.0; upgrade Node.js and retry."
            )
            return False
    except (OSError, ValueError):
        warn(
            "Could not determine Node.js version; formula Node dependencies require >=22.12.0."
        )
        return False

    workspace = stage_bundled_node_workspace(target_dir)
    if node_dependencies_ready(workspace):
        log(f"Using existing formula Node dependencies in {workspace}")
        return True

    log(f"Installing Node dependencies for mathml-to-latex fallback in {workspace}")
    if _run_with_log(
        "mathml-to-latex-", [npm, "ci", "--omit=dev", "--silent"], cwd=workspace
    ):
        log("Formula backend ready: mathml-to-latex")
        return True
    return False


def node_dependencies_ready(workspace: Path) -> bool:
    packages = json.loads(
        (workspace / "package-lock.json").read_text(encoding="utf-8")
    )["packages"]
    for path, locked in packages.items():
        if not path or locked.get("dev"):
            continue
        manifest = workspace / path / "package.json"
        try:
            installed = json.loads(manifest.read_text(encoding="utf-8"))["version"]
        except (OSError, ValueError, KeyError):
            return False
        if installed != locked["version"]:
            return False
    return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Install optional external formula backends for paper-fetch."
    )
    parser.add_argument(
        "--target-dir",
        help="Directory that should store formula backend assets. Defaults to the paper-fetch user data directory.",
    )
    parser.add_argument(
        "--no-node",
        action="store_true",
        help="Skip Node formula conversion and MathJax validation dependencies.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    target_dir = (
        Path(args.target_dir).expanduser()
        if args.target_dir
        else default_user_formula_tools_dir()
    )
    target_dir.mkdir(parents=True, exist_ok=True)

    have_texmath = ensure_texmath(target_dir)
    have_node = ensure_mathml_to_latex(target_dir, install_node=not args.no_node)
    if have_texmath and have_node:
        return 0
    if not have_texmath and not have_node:
        warn(
            "No external MathML-to-LaTeX backend is available. The built-in Python renderer will be used."
        )
    if not have_node:
        warn(
            "MathJax TeX validation is unavailable; source TeX will be retained with a diagnostic."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

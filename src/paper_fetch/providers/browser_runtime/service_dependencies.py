"""Install Solverr's locked dependencies separately from the host and AMS."""

from __future__ import annotations

import contextlib
import hashlib
import platform
import subprocess
import sys
import tempfile
from importlib.metadata import distributions
from pathlib import Path

from filelock import FileLock, Timeout
from packaging.requirements import Requirement

LOCK = Path(__file__).with_name("solverr-requirements.lock")


def stealth_supported() -> bool:
    return sys.platform in {"linux", "win32"} and platform.machine().lower() in {
        "x86_64",
        "amd64",
    }


def prepare_stealth(
    directory: Path, budget, *, cache: Path | None = None
) -> Path | None:
    if not stealth_supported():
        return None
    cache = cache or directory.parent
    cache.mkdir(parents=True, exist_ok=True)
    marker = cache / "solverr-stealth-executable"
    if marker.is_file():
        executable = Path(marker.read_text(encoding="utf-8"))
        if executable.is_file():
            return executable
    code = (
        "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
        "from invisible_playwright._engine import resolve_executable; "
        "Path(sys.argv[2]).write_text(str(resolve_executable(None)), encoding='utf-8')"
    )
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        result = Path(tmp) / "executable"
        log = Path(tmp) / "engine.log"
        with log.open("wb") as stream:
            process = subprocess.Popen(
                [sys.executable, "-I", "-S", "-c", code, str(directory), str(result)],
                stdout=stream,
                stderr=stream,
            )
            try:
                while process.poll() is None:
                    with contextlib.suppress(subprocess.TimeoutExpired):
                        process.wait(timeout=min(0.1, budget.remaining()))
                if process.returncode:
                    raise RuntimeError(
                        "Solverr Stealth preparation failed: "
                        + log.read_text(encoding="utf-8", errors="replace")[-4000:]
                    )
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait()
        executable = Path(result.read_text(encoding="utf-8"))
        result.replace(marker)
        return executable


def dependency_versions(directory: Path) -> dict[str, str]:
    return {
        item.metadata["Name"].lower().replace("_", "-"): item.version
        for item in distributions(path=[str(directory)])
    }


def required_versions() -> dict[str, str]:
    result = {}
    for line in LOCK.read_text(encoding="utf-8").splitlines():
        if not line or line[0].isspace() or line.startswith("#"):
            continue
        requirement = Requirement(line.rstrip(" \\"))
        if requirement.marker is None or requirement.marker.evaluate():
            result[requirement.name.lower().replace("_", "-")] = next(
                iter(requirement.specifier)
            ).version
    return result


def dependency_directory(cache: Path) -> Path:
    digest = hashlib.sha256(LOCK.read_bytes()).hexdigest()[:16]
    return cache / f"solverr-dependencies-{sys.implementation.cache_tag}-{digest}"


def dependencies_ready(directory: Path) -> bool:
    return (directory / "INSTALLATION_COMPLETE").is_file() and dependency_versions(
        directory
    ) == required_versions()


def prepare_dependencies(
    cache: Path, budget, *, wheelhouse: Path | None = None
) -> Path:
    bundled = Path(__file__).resolve().parents[2] / "_solverr_dependencies"
    if dependencies_ready(bundled):
        return bundled
    directory = dependency_directory(cache)
    if dependencies_ready(directory):
        return directory
    cache.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(directory) + ".lock")
    while True:
        try:
            lock.acquire(timeout=min(0.05, budget.remaining()))
            break
        except Timeout:
            pass
    try:
        if dependencies_ready(directory):
            return directory
        with tempfile.TemporaryDirectory(
            dir=cache, prefix="solverr-dependencies-"
        ) as tmp:
            staging = Path(tmp) / "packages"
            command = [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "--no-deps",
                "--require-hashes",
                "--target",
                str(staging),
                "-r",
                str(LOCK),
            ]
            if wheelhouse is not None:
                command.extend(["--no-index", "--find-links", str(wheelhouse)])
            log = Path(tmp) / "install.log"
            with log.open("wb") as stream:
                process = subprocess.Popen(command, stdout=stream, stderr=stream)
                try:
                    while process.poll() is None:
                        with contextlib.suppress(subprocess.TimeoutExpired):
                            process.wait(timeout=min(0.1, budget.remaining()))
                    if process.returncode:
                        raise RuntimeError(
                            "Solverr private dependency installation failed: "
                            + log.read_text(encoding="utf-8", errors="replace")[-4000:]
                        )
                finally:
                    if process.poll() is None:
                        process.kill()
                    process.wait()
            if dependency_versions(staging) != required_versions():
                raise RuntimeError(
                    "Solverr private dependency versions do not match the lock."
                )
            (staging / "INSTALLATION_COMPLETE").write_text("1\n", encoding="ascii")
            budget.check()
            if directory.is_symlink():
                raise ValueError("Refusing a linked Solverr dependency directory")
            if directory.exists():
                directory.rename(Path(tmp) / "incomplete")
            staging.rename(directory)
    finally:
        lock.release()
    return directory

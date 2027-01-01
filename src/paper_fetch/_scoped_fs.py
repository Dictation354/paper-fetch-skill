"""Scope-bounded regular file reads."""

from __future__ import annotations

import hashlib
import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

if TYPE_CHECKING:
    from .artifacts import ArtifactStore

from .archive_paths import archive_path


def _scoped_file_stat(
    download_dir: Path, path_text: str
) -> tuple[Path, os.stat_result] | None:
    root_alias = download_dir.expanduser().absolute()
    try:
        root = root_alias.resolve(strict=True)
    except OSError:
        return None
    path = Path(path_text)
    if ".." in path.parts:
        return None
    if not path.is_absolute():
        try:
            path = root_alias / archive_path(path_text)
        except ValueError:
            return None
    try:
        absolute = path.absolute()
        for candidate_root in (root_alias, root):
            try:
                relative = absolute.relative_to(candidate_root)
            except ValueError:
                continue
            lexical_root = candidate_root
            break
        else:
            return None
        current = lexical_root
        for part in relative.parts:
            current = current / part
            if current.is_symlink():
                return None
        resolved = absolute.resolve(strict=True)
        if resolved != root / relative:
            return None
        info = resolved.lstat()
    except (OSError, ValueError):
        return None
    if not stat.S_ISREG(info.st_mode):
        return None
    return resolved, info


def _scoped_file(download_dir: Path, path_text: str) -> Path | None:
    scoped = _scoped_file_stat(download_dir, path_text)
    return scoped[0] if scoped else None


def _open_regular(root: Path, resolved: Path) -> int:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    if os.open not in os.supports_dir_fd or not hasattr(os, "O_NOFOLLOW"):
        return os.open(resolved, flags)
    root = root.resolve(strict=True)
    relative = resolved.relative_to(root)
    directory = os.open(root, flags | os.O_DIRECTORY)
    try:
        for part in relative.parts[:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
        return os.open(relative.name, flags, dir_fd=directory)
    finally:
        os.close(directory)


@dataclass(frozen=True)
class ScopedFile:
    path: Path
    stat: os.stat_result
    sha256: str
    body: bytes


def inspect_scoped_file(
    download_dir: Path,
    path_text: str,
    *,
    expected_size: int | None = None,
    expected_sha256: str | None = None,
    collect: bool = False,
    sample_bytes: int = 0,
    sample_offset: int = 0,
    sink: BinaryIO | None = None,
) -> ScopedFile | None:
    """Bind the bytes, digest and metadata to one regular file descriptor."""

    resolved = _scoped_file(download_dir, path_text)
    if resolved is None:
        return None
    try:
        descriptor = _open_regular(download_dir, resolved)
    except (OSError, ValueError):
        return None
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode):
            return None
        size = int(before.st_size)
        if expected_size is not None and size != int(expected_size):
            return None
        chunks: list[bytes] = []
        digest = hashlib.sha256()
        remaining = size
        while remaining > 0:
            chunk = os.read(descriptor, min(64 * 1024, remaining))
            if not chunk:
                return None
            digest.update(chunk)
            if collect:
                chunks.append(chunk)
            elif sample_bytes > 0:
                offset = min(len(chunk), sample_offset)
                sample_offset -= offset
                sample = chunk[offset : offset + sample_bytes]
                if sample:
                    chunks.append(sample)
                    sample_bytes -= len(sample)
            if sink is not None:
                sink.write(chunk)
            remaining -= len(chunk)
        after = os.fstat(descriptor)
        if (
            before.st_dev != after.st_dev
            or before.st_ino != after.st_ino
            or before.st_size != after.st_size
            or before.st_mtime_ns != after.st_mtime_ns
        ):
            return None
        payload = b"".join(chunks)
        normalized_hash = str(expected_sha256 or "").strip().lower()
        if expected_sha256 is not None and digest.hexdigest() != normalized_hash:
            return None
        return ScopedFile(resolved, after, digest.hexdigest(), payload)
    except OSError:
        return None
    finally:
        os.close(descriptor)


def read_scoped_file(
    download_dir: Path,
    path_text: str,
    *,
    expected_size: int | None = None,
    expected_sha256: str | None = None,
    verify_only: bool = False,
) -> tuple[Path, bytes] | None:
    result = inspect_scoped_file(
        download_dir,
        path_text,
        expected_size=expected_size,
        expected_sha256=expected_sha256,
        collect=not verify_only,
    )
    return (result.path, result.body) if result else None


def copy_verified_file(
    root: Path,
    path: str,
    destination: Path,
    *,
    size: int | None,
    sha256: str,
    store: ArtifactStore,
) -> Path | None:
    """Only publish a staged copy after checking the entire source stream."""
    if destination.is_symlink():
        return None
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(dir=destination.parent, suffix=".part")
    staged = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            result = inspect_scoped_file(
                root, path, expected_size=size, expected_sha256=sha256, sink=stream
            )
            if result is None:
                return None
            stream.flush()
            os.fsync(stream.fileno())
        return store.publish_staged_file(staged, destination, overwrite=False)
    finally:
        staged.unlink(missing_ok=True)


__all__ = [
    "_scoped_file",
    "copy_verified_file",
    "inspect_scoped_file",
    "read_scoped_file",
]

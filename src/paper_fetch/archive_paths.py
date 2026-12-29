"""Wire paths for portable archives and legacy prefix translation."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Literal

Scope = Literal["archive", "external"]


def archive_path(value: str) -> str:
    path = PurePosixPath(value)
    if (
        not path.parts
        or path.is_absolute()
        or path.as_posix() != value
        or ".." in path.parts
        or "\\" in value
        or "\0" in value
        or any(PureWindowsPath(part).drive for part in path.parts)
        or value.startswith("~")
    ):
        raise ValueError("Expected a canonical archive-relative POSIX path")
    return value


def stored_path(root: Path, value: str | Path) -> tuple[str, Scope]:
    path = Path(os.path.abspath(value))
    root = Path(os.path.abspath(root))
    if path.is_relative_to(root):
        return archive_path(path.relative_to(root).as_posix()), "archive"
    return str(path), "external"


def legacy_path(value: str, prefix: str | None) -> tuple[str, Scope]:
    """Translate only paths whose archive membership follows from the old root."""
    path = (
        PureWindowsPath(value) if PureWindowsPath(value).drive else PurePosixPath(value)
    )
    if path.is_absolute():
        if not prefix or not path.is_relative_to(prefix):
            return value, "external"
        path = path.relative_to(prefix)
    return archive_path(path.as_posix()), "archive"


def map_file_fields(
    value: Any, *, root: Path | None = None, legacy_root: str | None = None
) -> Any:
    """Encode local file fields, or normalize nested legacy evidence after verification."""
    if isinstance(value, list):
        return [map_file_fields(v, root=root, legacy_root=legacy_root) for v in value]
    if not isinstance(value, dict):
        return value
    result = {
        k: map_file_fields(v, root=root, legacy_root=legacy_root)
        for k, v in value.items()
    }
    for key in ("path", "body_path", "manifest_path"):
        path = result.get(key)
        if not isinstance(path, str) or not path or "://" in path:
            continue
        if root is not None:
            path, scope = stored_path(root, path)
        elif legacy_root:
            path, scope = legacy_path(path, legacy_root)
        else:
            scope = result.get("scope", "archive")
            if scope == "archive":
                archive_path(path)
            elif scope != "external":
                raise ValueError("Unknown artifact scope")
        result[key] = path
        result["scope"] = scope
    return result

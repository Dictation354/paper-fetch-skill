"""Native profile paths and atomic JSON writes."""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...browser_runtime_policy import CHROMIUM_PROFILE_SUBDIRECTORY, selected_backend
from ...config import (
    BROWSER_PROFILE_DIR_ENV_VAR,
    BROWSER_USER_DATA_DIR_ENV_VAR,
    resolve_user_data_dir,
)
from ...utils import normalize_text, sanitize_filename


def backend_profile_dir(root: Path, backend: str) -> Path:
    path = root.expanduser()
    return path / CHROMIUM_PROFILE_SUBDIRECTORY if backend == "solverr" else path


def default_provider_user_data_dir(
    env: Mapping[str, str], *, provider: str, backend: str | None = None
) -> Path:
    provider_key = sanitize_filename(normalize_text(provider).lower() or "browser")
    root = resolve_user_data_dir(env) / "publisher-browser-profiles" / provider_key
    return backend_profile_dir(root, backend or selected_backend(provider=provider))


def configured_user_data_dir(
    env: Mapping[str, str], *, backend: str | None = None
) -> Path | None:
    value = str(env.get(BROWSER_USER_DATA_DIR_ENV_VAR, "")).strip()
    return (
        backend_profile_dir(Path(value), backend or selected_backend(provider=""))
        if value
        else None
    )


def configured_profile_dir(
    env: Mapping[str, str], *, provider: str | None = None, backend: str | None = None
) -> Path | None:
    value = str(env.get(BROWSER_PROFILE_DIR_ENV_VAR, "")).strip()
    return (
        backend_profile_dir(
            Path(value), backend or selected_backend(provider=provider or "")
        )
        if value
        else None
    )


def _atomic_write_json(path: Path, payload: Mapping[str, Any] | list[int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
        text=True,
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        tmp_path.replace(path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        finally:
            raise

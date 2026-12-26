"""Path helpers for optional external formula backends."""

from __future__ import annotations

import os
from collections.abc import Mapping
from contextvars import ContextVar
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path

from ..config import normalize_optional_path, resolve_user_data_dir

FORMULA_TOOLS_DIR_ENV_VAR = "PAPER_FETCH_FORMULA_TOOLS_DIR"
TEXMATH_EXECUTABLE_NAMES = ("texmath", "texmath.exe")
FORMULA_NODE_SCRIPT_NAME = "mathml_to_latex_cli.mjs"
FORMULA_NODE_WORKER_SCRIPT_NAME = "mathml_to_latex_worker.mjs"
BUNDLED_FORMULA_RESOURCES_PACKAGE = "paper_fetch.resources.formula"


_FORMULA_RUNTIME_ENV: ContextVar[Mapping[str, str] | None] = ContextVar(
    "paper_fetch_formula_runtime_env", default=None
)


def formula_env(env: Mapping[str, str] | None = None) -> Mapping[str, str]:
    if env is None:
        env = _FORMULA_RUNTIME_ENV.get()
    return os.environ if env is None else env


def repo_root() -> Path | None:
    candidate = Path(__file__).resolve().parents[3]
    if (candidate / "install-formula-tools.sh").exists() and (
        candidate / "src" / "paper_fetch"
    ).exists():
        return candidate
    return None


def repo_formula_tools_dir() -> Path | None:
    root = repo_root()
    return root / ".formula-tools" if root is not None else None


def default_user_formula_tools_dir(env: Mapping[str, str] | None = None) -> Path:
    active_env = formula_env(env)
    configured = normalize_optional_path(active_env.get(FORMULA_TOOLS_DIR_ENV_VAR))
    if configured is not None:
        return configured
    return resolve_user_data_dir(active_env) / "formula-tools"


def formula_tools_search_dirs(env: Mapping[str, str] | None = None) -> list[Path]:
    active_env = formula_env(env)
    candidates: list[Path] = []

    explicit = normalize_optional_path(active_env.get(FORMULA_TOOLS_DIR_ENV_VAR))
    if explicit is not None:
        candidates.append(explicit)

    repo_dir = repo_formula_tools_dir()
    if repo_dir is not None and repo_dir not in candidates:
        candidates.append(repo_dir)

    user_dir = resolve_user_data_dir(active_env) / "formula-tools"
    if user_dir not in candidates:
        candidates.append(user_dir)

    return candidates


def formula_tools_subpaths(
    relative_path: str | Path, env: Mapping[str, str] | None = None
) -> list[Path]:
    relative = Path(relative_path)
    return [root / relative for root in formula_tools_search_dirs(env)]


def texmath_binary_candidates(env: Mapping[str, str] | None = None) -> list[Path]:
    candidates: list[Path] = []
    for name in TEXMATH_EXECUTABLE_NAMES:
        for candidate in formula_tools_subpaths(Path("bin") / name, env):
            if candidate not in candidates:
                candidates.append(candidate)
    return candidates


def mathml_to_latex_script_candidates(
    env: Mapping[str, str] | None = None,
) -> list[Path]:
    active_env = formula_env(env)
    candidates: list[Path] = []

    configured = normalize_optional_path(active_env.get("MATHML_TO_LATEX_SCRIPT"))
    if configured is not None:
        candidates.append(configured)

    for candidate in formula_tools_subpaths(FORMULA_NODE_SCRIPT_NAME, active_env):
        if candidate not in candidates:
            candidates.append(candidate)

    root = repo_root()
    if root is not None:
        repo_script = (
            root
            / "src"
            / "paper_fetch"
            / "resources"
            / "formula"
            / FORMULA_NODE_SCRIPT_NAME
        )
        if repo_script not in candidates:
            candidates.append(repo_script)

    return candidates


def mathml_to_latex_worker_script_candidates(
    env: Mapping[str, str] | None = None,
) -> list[Path]:
    active_env = formula_env(env)
    candidates: list[Path] = []

    configured = normalize_optional_path(
        active_env.get("MATHML_TO_LATEX_WORKER_SCRIPT")
    )
    if configured is not None:
        candidates.append(configured)

    for candidate in formula_tools_subpaths(
        FORMULA_NODE_WORKER_SCRIPT_NAME, active_env
    ):
        if candidate not in candidates:
            candidates.append(candidate)

    root = repo_root()
    if root is not None:
        repo_script = (
            root
            / "src"
            / "paper_fetch"
            / "resources"
            / "formula"
            / FORMULA_NODE_WORKER_SCRIPT_NAME
        )
        if repo_script not in candidates:
            candidates.append(repo_script)

    return candidates


def bundled_formula_resources() -> Traversable:
    return files(BUNDLED_FORMULA_RESOURCES_PACKAGE)

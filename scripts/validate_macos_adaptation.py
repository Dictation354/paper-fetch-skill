#!/usr/bin/env python3
"""Validate the compact macOS support and evidence contract against its owners."""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import runpy
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yaml
from packaging.requirements import Requirement

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = REPO_ROOT / "docs" / "macos-adaptation-contract.toml"


def load_contract(path: Path = CONTRACT_PATH) -> dict[str, Any]:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _load_module(path: Path, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot load module from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _workflow(name: str, *, repo_root: Path) -> dict[str, Any]:
    payload = yaml.safe_load(
        (repo_root / ".github" / "workflows" / name).read_text(encoding="utf-8")
    )
    return payload if isinstance(payload, dict) else {}


def _offline_matrix_is_connected(workflow: dict[str, Any]) -> bool:
    jobs = workflow.get("jobs", {})
    plan = jobs.get("plan", {})
    posix = jobs.get("posix", {})
    script = next(
        (
            step.get("run", "")
            for step in plan.get("steps", [])
            if step.get("id") == "matrix"
        ),
        "",
    )
    lines = [line.strip() for line in script.splitlines() if line.strip()]
    return (
        len(lines) == 2
        and re.fullmatch(
            r'matrix="\$\(\s*python3\s+scripts/prepare_release_assets\.py\s+matrix\s+--posix\s*\)"',
            lines[0],
        )
        is not None
        and re.fullmatch(
            r'echo\s+"posix_matrix=\$matrix"\s*>>\s*"\$GITHUB_OUTPUT"', lines[1]
        )
        is not None
        and plan.get("outputs", {}).get("posix_matrix")
        == "${{ steps.matrix.outputs.posix_matrix }}"
        and posix.get("needs") == "plan"
        and posix.get("strategy", {}).get("matrix")
        == "${{ fromJSON(needs.plan.outputs.posix_matrix) }}"
        and posix.get("runs-on") == "${{ matrix.os }}"
    )


def locked_extra_requirements(lock: dict[str, Any], extra: str) -> list[Requirement]:
    """Read the resolved dependency edges, including platform markers, from uv.lock."""
    packages = {package["name"]: package for package in lock["package"]}
    edges = packages["paper-fetch-skill"]["optional-dependencies"][extra]
    requirements = []
    for edge in edges:
        name = edge["name"]
        extras = "[" + ",".join(edge["extra"]) + "]" if edge.get("extra") else ""
        marker = "; " + edge["marker"] if edge.get("marker") else ""
        version = packages[name]["version"]
        requirements.append(Requirement(f"{name}{extras}=={version}{marker}"))
    return requirements


def _validate_darwin_requirements(
    requirements: list[Requirement],
    *,
    source_label: str,
    expected: set[Requirement],
    errors: list[str],
) -> None:
    for machine in ("arm64", "aarch64", "x86_64"):
        env = {"sys_platform": "darwin", "platform_machine": machine}
        active = {
            Requirement(str(req).split(";")[0])
            for req in requirements
            if not req.marker or req.marker.evaluate(env)
        }
        if not expected <= active or {req.name for req in active} & {
            "camoufox",
            "invisible-playwright",
            "invisible-core",
        }:
            errors.append(
                f"browser.python_requirements must match {source_label} on {machine}"
            )


def validate_contract(
    contract: dict[str, Any], *, repo_root: Path = REPO_ROOT
) -> list[str]:
    errors: list[str] = []
    if contract.get("schema_version") != 3:
        errors.append("schema_version must be 3")
    if contract.get("contract_id") != "paper-fetch/macos":
        errors.append("contract_id must be paper-fetch/macos")
    if contract.get("platform") != "macos":
        errors.append("platform must be macos")

    project = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))
    project_python = project.get("project", {}).get("requires-python")
    online = contract.get("support", {}).get("online", {})
    if online.get("python_spec") != project_python:
        errors.append(
            "support.online.python_spec must match project.requires-python "
            f"({project_python!r})"
        )

    offline = contract.get("support", {}).get("offline", {})
    for key, expected in {
        "python_default": "python3 on PATH",
        "python_override_option": "--python",
        "python_override_env": "PAPER_FETCH_OFFLINE_PYTHON_BIN",
    }.items():
        if offline.get(key) != expected:
            errors.append(f"support.offline.{key} must be {expected!r}")
    if not _offline_matrix_is_connected(_workflow("offline.yml", repo_root=repo_root)):
        errors.append(
            "offline.yml must pass the release matrix excluding only Windows to the POSIX job"
        )
    owner = runpy.run_path(str(repo_root / "scripts" / "prepare_release_assets.py"))
    full = owner["release_matrix"]()["include"]
    posix = owner["release_matrix"](posix=True)["include"]
    if [row["target"] for row in full] != [
        target for target, _, _ in owner["TARGET_ARTIFACTS"]
    ] or posix != [row for row in full if not row["target"].startswith("windows-")]:
        errors.append(
            "release matrix must include all targets, excluding only Windows for POSIX"
        )
    matrix = [item for item in posix if item["target"].startswith("macos-")]
    matrix_versions = [item["python-version"] for item in matrix]
    matrix_runners = sorted({item["os"] for item in matrix})
    owner_architectures = sorted({item["target"].split("-")[1] for item in matrix})
    owner_installers = [
        installer
        for target, _, installer in owner["TARGET_ARTIFACTS"]
        if target.startswith("macos-")
    ]
    if offline.get("status") != "supported":
        errors.append("support.offline.status must be supported")
    if offline.get("minimum_os_version") != "15.0":
        errors.append("support.offline.minimum_os_version must be '15.0'")
    if offline.get("python_implementation") != "CPython":
        errors.append("support.offline.python_implementation must be CPython")
    if offline.get("python_versions") != matrix_versions:
        errors.append(
            "support.offline.python_versions must match the offline workflow and release asset owner"
        )
    if offline.get("architectures") != owner_architectures:
        errors.append(
            "support.offline.architectures must match the release asset owner"
        )
    if matrix_runners != [offline.get("runner")]:
        errors.append("support.offline.runner must match the offline workflow")

    installer = json.loads(
        (repo_root / "installer" / "manifest.json").read_text(encoding="utf-8")
    )
    node = contract.get("node_runtime", {})
    expected_node: dict[str, object] = {
        "installer_manifest_key": "macos_node_arm64",
        "executable": "runtime/node/bin/node",
        "license": "runtime/node/LICENSE",
        "architecture_check": True,
        "ad_hoc_signature": True,
        "environment": ["MATHML_TO_LATEX_NODE_BIN", "PLAYWRIGHT_NODEJS_PATH"],
    }
    for key, expected_obj in expected_node.items():
        if node.get(key) != expected_obj:
            errors.append(f"node_runtime.{key} must be {expected_obj!r}")
    node_pin = installer.get("embedded_runtimes", {}).get(
        node.get("installer_manifest_key"), {}
    )
    if (
        node_pin.get("architecture") != "arm64"
        or node_pin.get("executable") != "bin/node"
    ):
        errors.append("node_runtime must reference the official macOS arm64 Node pin")
    if any(
        key not in installer.get("runtime", {}).get("env_keys", [])
        for key in node.get("environment", [])
    ):
        errors.append(
            "node_runtime.environment must be in installer runtime environment"
        )
    prefix = installer.get("packages", {}).get("macos_offline_name_prefix")
    if not isinstance(prefix, str) or any(
        not name.startswith(f"{prefix}-") for name in owner_installers
    ):
        errors.append(
            "release asset owner macOS filenames must use installer manifest prefix"
        )

    verify = _workflow("verify.yml", repo_root=repo_root).get("jobs", {})
    native = verify.get("macos-native", {})
    native_contract = contract.get("evidence", {}).get("native", {})
    if native_contract.get("runner") != native.get("runs-on"):
        errors.append("evidence.native.runner must match verify workflow")
    lifecycle_workers = [
        step.get("env", {}).get("PYTEST_XDIST_AUTO_NUM_WORKERS")
        for step in native.get("steps", [])
        if "tests/integration/test_chromium_runtime.py" in step.get("run", "")
    ]
    if lifecycle_workers != [str(native_contract.get("browser_lifecycle_workers"))]:
        errors.append(
            "evidence.native.browser_lifecycle_workers must match verify workflow"
        )
    native_versions = [
        step.get("with", {}).get("python-version")
        for step in native.get("steps", [])
        if step.get("uses") == "./.github/actions/setup-python-deps"
    ]
    expected_version = native_contract.get("python_version")
    if not expected_version or native_versions != [expected_version]:
        errors.append("evidence.native.python_version must match verify workflow")
    release_workflow = native_contract.get("release_matrix_workflow")
    if (
        not isinstance(release_workflow, str)
        or release_workflow != ".github/workflows/offline.yml"
        or not (repo_root / release_workflow).is_file()
    ):
        errors.append(
            "evidence.native.release_matrix_workflow must point to .github/workflows/offline.yml"
        )

    safety = contract.get("safety", {})
    for key, enabled in safety.items():
        if enabled is not True:
            errors.append(f"safety.{key} must be true")
    required_safety = {
        "standard_gil_cpython",
        "target_architecture_match",
        "owned_staging_cleanup",
        "atomic_release_publish",
        "quarantine_fail_closed",
        "exact_payload_inventory",
        "tar_regular_files_and_directories_only",
        "reject_symlinks",
        "validated_purge_paths",
    }
    missing_safety = required_safety - set(safety)
    if missing_safety:
        errors.append(f"safety is missing: {sorted(missing_safety)!r}")

    codex = contract.get("skills", {}).get("codex", {})
    expected_codex: dict[str, object] = {
        "user_directory": "~/.agents/skills/paper-fetch-skill",
        "project_directory": ".agents/skills/paper-fetch-skill",
        "current_skill_path_only": True,
        "check_is_read_only": True,
    }
    for key, expected_obj in expected_codex.items():
        if codex.get(key) != expected_obj:
            errors.append(f"skills.codex.{key} must be {expected_obj!r}")

    policy = _load_module(
        repo_root / "src" / "paper_fetch" / "browser_runtime_policy.py",
        "_paper_fetch_browser_runtime_policy",
    )
    browser = contract.get("browser", {})
    launcher = _load_module(
        repo_root / "src/paper_fetch/providers/browser_runtime/process_lifetime.py",
        "_paper_fetch_process_lifetime",
    )
    for key, expected in {
        "profile_subdirectory": policy.CHROMIUM_PROFILE_SUBDIRECTORY,
        "stealth_profile_subdirectory": "solverr-stealth",
        "service_transport": "private_loopback",
        "service_dependencies": "private_hash_locked",
        "executable_env": policy.CHROMIUM_EXECUTABLE_ENV,
        "driver_env": policy.CHROMIUM_DRIVER_ENV,
        "controller_lifetime": "private_pipe",
        "article_page_handoff": "native_service_loop",
        "article_navigation": "solverr_native_v1",
        "batch_context_lifetime": "per_request_owner_thread",
        "fulltext_default_seconds": runpy.run_path(
            str(repo_root / "src" / "paper_fetch" / "timeouts.py")
        )["DEFAULT_FULLTEXT_TIMEOUT_SECONDS"],
        "supplement_navigation": "same_context_new_page",
        "supplement_direct_result": "wait_in_same_tab_until_final_response_or_download",
        "supplement_attempt_seconds": 300,
        "shutdown_grace_seconds": launcher.SHUTDOWN_GRACE_SECONDS,
        "forced_cleanup_scope": "owned_process_groups",
    }.items():
        if browser.get(key) != expected:
            errors.append(f"browser.{key} must be {expected!r}")
    for key in ("system_chrome_required", "runtime_bundle_built_in"):
        if browser.get(key) is not False:
            errors.append(f"browser.{key} must be false")
    expected_backend = policy.selected_backend(provider="pnas")
    if browser.get("default_backend") != expected_backend:
        errors.append(f"browser.default_backend must be {expected_backend}")
    original_sys = policy.sys
    original_platform = policy.platform
    try:
        policy.sys = SimpleNamespace(platform="darwin")
        darwin_engines = set()
        darwin_ams_backends = set()
        darwin_supported = True
        for machine in ("arm64", "aarch64", "x86_64"):
            policy.platform = SimpleNamespace(machine=lambda m=machine: m)
            darwin_engines.add(policy.engine_name())
            darwin_ams_backends.add(policy.selected_backend(provider="ams"))
            darwin_supported = darwin_supported and bool(policy.supported_platform())
    finally:
        policy.sys = original_sys
        policy.platform = original_platform
    if not darwin_supported or darwin_engines != {browser.get("native_engine")}:
        errors.append(
            "browser.native_engine must match browser_runtime_policy on darwin"
        )
    if darwin_ams_backends != {browser.get("ams_backend")}:
        errors.append("browser.ams_backend must match browser_runtime_policy on darwin")
    pinned = {
        Requirement(f"{name}=={version}")
        for name, version in policy.browser_package_pins(expected_backend).items()
    }
    try:
        declared = {
            Requirement(value) for value in browser.get("python_requirements", [])
        }
    except (TypeError, ValueError):
        declared = set()
    if declared != pinned:
        errors.append(
            "browser.python_requirements must match the pinned Solverr Chrome dependency versions"
        )
    browser_extra = project["project"]["optional-dependencies"]["browser"]
    lock = tomllib.loads((repo_root / "uv.lock").read_text(encoding="utf-8"))
    for label, requirements in (
        ("project browser extra", [Requirement(value) for value in browser_extra]),
        ("resolved full extra", locked_extra_requirements(lock, "full")),
    ):
        _validate_darwin_requirements(
            requirements, source_label=label, expected=pinned, errors=errors
        )

    release = contract.get("release", {})
    installer_manifest = release.get("installer_manifest")
    if (
        installer_manifest != "installer/manifest.json"
        or not (repo_root / installer_manifest).is_file()
    ):
        errors.append("release.installer_manifest must identify the installer owner")
    asset_owner = release.get("asset_owner")
    if (
        asset_owner != "scripts/prepare_release_assets.py"
        or not (repo_root / asset_owner).is_file()
    ):
        errors.append("release.asset_owner must identify the release asset owner")
    if release.get("single_source_revision") is not True:
        errors.append("release.single_source_revision must be true")
    if release.get("public_assets_are_installers_only") is not True:
        errors.append("release.public_assets_are_installers_only must be true")
    if release.get("build_evidence_is_not_public") is not True:
        errors.append("release.build_evidence_is_not_public must be true")

    update_source = (repo_root / "src" / "paper_fetch" / "update.py").read_text(
        encoding="utf-8"
    )
    repo_match = re.search(r'^REPOSITORY\s*=\s*"([^"]+)"', update_source, re.MULTILINE)
    if not repo_match:
        errors.append("Cannot read REPOSITORY from src/paper_fetch/update.py")
        return errors
    update = contract.get("update", {})
    expected_update: dict[str, object] = {
        "command": "paper-fetch update",
        "repository": repo_match.group(1),
        "official_installation_only": True,
        "stable_release_only": True,
        "sha256_before_execute": True,
    }
    for key, expected_obj in expected_update.items():
        if update.get(key) != expected_obj:
            errors.append(f"update.{key} must be {expected_obj!r}")
    return errors


def validate_repository(
    *, contract_path: Path = CONTRACT_PATH, repo_root: Path = REPO_ROOT
) -> list[str]:
    try:
        contract = load_contract(contract_path)
        return validate_contract(contract, repo_root=repo_root)
    except (OSError, ValueError, KeyError, yaml.YAMLError) as exc:
        return [f"cannot validate macOS adaptation contract: {exc}"]


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(
        description="Validate the machine-readable macOS adaptation contract."
    ).parse_args(argv)
    errors = validate_repository()
    if errors:
        print("macOS adaptation contract validation failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1
    contract = load_contract()
    versions = contract["support"]["offline"]["python_versions"]
    print(
        f"macOS adaptation contract OK: {contract['contract_id']}; "
        f"{len(versions)} native package targets"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

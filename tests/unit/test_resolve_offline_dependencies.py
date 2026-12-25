from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest
from scripts import resolve_offline_dependencies as module

from paper_fetch.browser_runtime_policy import CHROMIUM_PACKAGE_PINS
from tests.support.offline_dependencies import _fragment, _merge, _record

REPO_ROOT = Path(__file__).resolve().parents[2]


def _compare(
    tmp_path: Path,
    candidate: Path,
    baseline: Path,
    *,
    force: bool = False,
) -> dict:
    tmp_path.mkdir(parents=True, exist_ok=True)
    github_output = tmp_path / "github-output.txt"
    assert (
        module.compare_snapshots(
            argparse.Namespace(
                candidate=candidate,
                baseline=baseline,
                github_output=github_output,
                force=force,
            )
        )
        == 0
    )
    return dict(
        line.split("=", 1)
        for line in github_output.read_text(encoding="utf-8").splitlines()
    )


def test_manifest_digest_is_stable_across_generation_and_support_wheel_changes(
    tmp_path: Path,
) -> None:
    first = _merge(tmp_path / "first", _fragment("linux-x86_64-cp311"))
    changed_fragment = _fragment("linux-x86_64-cp311")
    changed_fragment["generated_at_utc"] = "2026-07-20T00:00:00Z"
    changed_fragment["support_wheels"] = [_record("pip", "26.2", "c" * 64)]
    second = _merge(tmp_path / "second", changed_fragment)

    result = _compare(tmp_path, second, first)

    assert result["changed"] == "false"
    assert result["reason"] == "unchanged"


@pytest.mark.parametrize(
    ("fragment", "expected_reason"),
    [
        (_fragment("linux-x86_64-cp311", version="1.1"), "dependency_set_changed"),
        (_fragment("linux-x86_64-cp311", digest="d" * 64), "dependency_set_changed"),
        (
            _fragment("linux-x86_64-cp311", source_sha="2" * 40),
            "dependency_set_changed",
        ),
    ],
)
def test_compare_detects_runtime_or_source_changes(
    tmp_path: Path, fragment: dict, expected_reason: str
) -> None:
    baseline = _merge(tmp_path / "baseline", _fragment("linux-x86_64-cp311"))
    candidate = _merge(tmp_path / "candidate", fragment)

    result = _compare(tmp_path, candidate, baseline)

    assert result["changed"] == "true"
    assert result["reason"] == expected_reason


def test_compare_treats_missing_baseline_as_changed(tmp_path: Path) -> None:
    candidate = _merge(tmp_path / "candidate", _fragment("linux-x86_64-cp311"))

    result = _compare(tmp_path, candidate, tmp_path / "missing.json")

    assert result["changed"] == "true"
    assert result["reason"] == "baseline_missing"


def test_compare_force_refresh_overrides_unchanged_baseline(tmp_path: Path) -> None:
    baseline = _merge(tmp_path / "baseline", _fragment("linux-x86_64-cp311"))
    candidate = _merge(tmp_path / "candidate", _fragment("linux-x86_64-cp311"))

    result = _compare(tmp_path, candidate, baseline, force=True)

    assert result["changed"] == "true"
    assert result["reason"] == "forced_refresh"


def test_compare_repairs_invalid_baseline_and_force_bypasses_it(tmp_path: Path) -> None:
    candidate = _merge(tmp_path / "candidate", _fragment("linux-x86_64-cp311"))
    baseline = tmp_path / "corrupted.json"
    baseline.write_text("not json", encoding="utf-8")

    automatic = _compare(tmp_path / "automatic", candidate, baseline)
    forced = _compare(tmp_path / "forced", candidate, baseline, force=True)

    assert automatic["changed"] == "true"
    assert automatic["reason"] == "baseline_invalid"
    assert forced["changed"] == "true"
    assert forced["reason"] == "forced_refresh"


def test_merge_rejects_incomplete_target_matrix(tmp_path: Path) -> None:
    fragment = _fragment("linux-x86_64-cp311")
    path = tmp_path / "fragment.json"
    path.write_text(json.dumps(fragment), encoding="utf-8")

    with pytest.raises(module.SnapshotError, match="target set mismatch"):
        module.merge_snapshots(
            argparse.Namespace(
                fragment=[path],
                expected_target=["linux-x86_64-cp311", "linux-x86_64-cp312"],
                output=tmp_path / "manifest.json",
            )
        )


def test_verify_snapshot_rejects_hash_and_extra_wheel_drift(tmp_path: Path) -> None:
    snapshot_root = tmp_path / "snapshot"
    runtime_wheels = snapshot_root / "runtime-wheels"
    support_wheels = snapshot_root / "support-wheels"
    runtime_wheels.mkdir(parents=True)
    support_wheels.mkdir()
    runtime_path = runtime_wheels / "example-1.0-py3-none-any.whl"
    support_path = support_wheels / "pip-26.1-py3-none-any.whl"
    runtime_path.write_bytes(b"runtime")
    support_path.write_bytes(b"support")

    fragment = _fragment(
        "linux-x86_64-cp311",
        digest=module._sha256(runtime_path),
    )
    fragment["support_wheels"] = [_record("pip", "26.1", module._sha256(support_path))]
    manifest = _merge(tmp_path / "manifest", fragment)
    args = argparse.Namespace(
        manifest=manifest,
        target="linux-x86_64-cp311",
        snapshot_root=snapshot_root,
    )

    assert module.verify_snapshot(args) == 0

    runtime_path.write_bytes(b"tampered")
    with pytest.raises(module.SnapshotError, match="hash mismatch"):
        module.verify_snapshot(args)

    runtime_path.write_bytes(b"runtime")
    (runtime_wheels / "extra-1.0-py3-none-any.whl").write_bytes(b"extra")
    with pytest.raises(module.SnapshotError, match="wheel set mismatch"):
        module.verify_snapshot(args)


def test_resolve_rejects_target_mismatch_before_running_pip(tmp_path: Path) -> None:
    requested = "windows-x86_64-cp399"
    args = argparse.Namespace(
        project_root=REPO_ROOT,
        output_dir=tmp_path / "snapshot",
        target=requested,
        source_tag="v3.1.3",
        source_sha="1" * 40,
    )

    with pytest.raises(module.SnapshotError, match="Resolver target mismatch"):
        module.resolve_snapshot(args)


def test_resolve_downloads_full_runtime_extra(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands: list[list[str]] = []
    _project_name, project_version = module._project_metadata(REPO_ROOT)
    project_wheel = f"paper_fetch_skill-{project_version}-py3-none-any.whl"

    def fake_run(command: list[str], *, cwd: Path | None = None) -> None:
        commands.append(command)
        if "wheel" in command and "--no-deps" in command:
            destination = Path(command[command.index("--wheel-dir") + 1])
            destination.mkdir(parents=True, exist_ok=True)
            (destination / project_wheel).write_bytes(b"project")
            return
        destination = Path(command[command.index("--dest") + 1])
        destination.mkdir(parents=True, exist_ok=True)
        if destination.name == "support-wheels":
            (destination / "pip-26.1.2-py3-none-any.whl").write_bytes(b"pip")
            (destination / "setuptools-80.9.0-py3-none-any.whl").write_bytes(
                b"setuptools"
            )
            (destination / "wheel-0.46.1-py3-none-any.whl").write_bytes(b"wheel")
        else:
            (destination / project_wheel).write_bytes(b"project")
            (
                destination
                / f"scrapling-{CHROMIUM_PACKAGE_PINS['scrapling']}-py3-none-any.whl"
            ).write_bytes(b"scrapling")

    monkeypatch.setattr(module, "_run", fake_run)
    target = f"{module._host_platform()}-{module._host_arch()}-{module._python_tag()}"

    assert (
        module.resolve_snapshot(
            argparse.Namespace(
                project_root=REPO_ROOT,
                output_dir=tmp_path / "snapshot",
                target=target,
                source_tag=f"v{project_version}",
                source_sha="1" * 40,
            )
        )
        == 0
    )

    runtime_download = next(
        command
        for command in commands
        if "download" in command and command[-1].endswith("[full]")
    )
    assert runtime_download[-1].endswith(f"{project_wheel}[full]")

    fragment = json.loads((tmp_path / "snapshot/fragment.json").read_text())
    assert "browser_components" not in fragment
    assert not any("-c" in command or "install" in command for command in commands)

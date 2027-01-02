"""Shared wheel records and dependency snapshots for offline resolver tests."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts import resolve_offline_dependencies as module


def _record(name: str, version: str, digest: str) -> dict[str, str]:
    normalized = name.replace("-", "_")
    return {
        "name": name,
        "version": version,
        "filename": f"{normalized}-{version}-py3-none-any.whl",
        "sha256": digest,
    }


def _fragment(
    target: str,
    *,
    version: str = "1.0",
    digest: str = "a" * 64,
    source_sha: str = "1" * 40,
) -> dict:
    platform_name, arch, python_tag = target.rsplit("-", 2)
    return {
        "schema_version": module.SCHEMA_VERSION,
        "generated_at_utc": "2026-07-19T00:00:00Z",
        "source": {
            "tag": "v3.1.3",
            "commit": source_sha,
            "project_name": "paper-fetch-skill",
            "project_version": "3.1.3",
        },
        "target": {
            "key": target,
            "platform": platform_name,
            "arch": arch,
            "python_tag": python_tag,
        },
        "dependencies": [_record("example", version, digest)],
        "solverr_dependencies": [],
        "support_wheels": [_record("pip", "26.1", "b" * 64)],
    }


def _merge(tmp_path: Path, *fragments: dict) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    paths = []
    targets = []
    for index, fragment in enumerate(fragments):
        path = tmp_path / f"fragment-{index}.json"
        path.write_text(json.dumps(fragment), encoding="utf-8")
        paths.append(path)
        targets.append(fragment["target"]["key"])
    output = tmp_path / "dependency-manifest.json"
    result = module.merge_snapshots(
        argparse.Namespace(
            fragment=paths,
            expected_target=targets,
            output=output,
        )
    )
    assert result == 0
    return output

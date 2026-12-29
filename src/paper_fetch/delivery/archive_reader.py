"""Load manifest authorities and verify the artifacts required by each operation."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from ..archive_paths import archive_path, map_file_fields
from ..manifest import ManifestOutputArtifact, ManifestRecord, parse_manifest_record
from ._scoped_fs import read_scoped_file

RESULTS = ".paper-fetch-results"
READING_FILES = {
    "reading_markdown": "body.md",
    "section_index": "sections.json",
    "image_index": "images.json",
    "supplementary_index": "supplementary.md",
    "eletters": "eletters.md",
    "diagnostic": "diagnostics.json",
}


def owner_directory(record: ManifestRecord) -> Path:
    return Path(RESULTS) / str(record.run_id) / str(record.index)


def _is_reading_file(artifact: ManifestOutputArtifact) -> bool:
    return artifact.kind in READING_FILES and (
        artifact.kind != "diagnostic" or Path(artifact.path).name == "diagnostics.json"
    )


def bound_record(root: Path, manifest: Path, data: dict[str, Any]) -> ManifestRecord:
    record = parse_manifest_record(data, archive_root=root)
    own = owner_directory(record)
    if manifest.absolute() != root.absolute() / own / "manifest.json":
        raise ValueError("Manifest location does not match run and index")
    files = [a for a in record.output_artifacts if _is_reading_file(a)]
    owner = Path(files[0].path).parent if files else own
    if len({a.kind for a in files}) != len(files) or any(
        a.scope != "archive" or Path(a.path) != owner / READING_FILES[a.kind]
        for a in files
    ):
        raise ValueError("Invalid reading artifact ownership")
    if any(
        a.scope != "archive"
        or not Path(a.path).is_relative_to(owner / "source_snapshot")
        for a in record.output_artifacts
        if a.kind.startswith("source_")
    ):
        raise ValueError("Invalid source snapshot ownership")
    if owner != own:
        if owner.parent.parent != Path(RESULTS):
            raise ValueError("Invalid source directory")
        source = record.archive_fallback
        if source:
            if Path(
                source.source_manifest_path
            ) != owner / "manifest.json" or owner.parent.name != str(
                source.source_run_id
            ):
                raise ValueError("Invalid fallback authority")
        elif record.resumed_from is None and not record.reused_from_manifest:
            raise ValueError("Reading artifacts belong to another record")
        origin = read_scoped_file(root, (owner / "manifest.json").as_posix())
        if origin is None:
            raise ValueError("Missing reading authority")
        previous = parse_manifest_record(json.loads(origin[1]), archive_root=root)
        proofs = set(previous.output_artifacts)
        has_local = any(a.kind == "local_asset" for a in proofs)
        if (
            owner != owner_directory(previous)
            or previous.acceptance.identity.doi != record.acceptance.identity.doi
            or (source and source.source_record_id != previous.record_id)
            or any(
                a not in proofs
                for a in record.output_artifacts
                if _is_reading_file(a)
                or a.kind.startswith("source_")
                or a.kind == "diagnostic"
                or (has_local and a.kind == "local_asset")
            )
        ):
            raise ValueError("Reading artifact source mismatch")
        # Reuse may change the input index. Exact batch resumes preserve it,
        # including when the resumed record was itself a reference.
        link = record.resumed_from
        if link and not source:
            seen = {record.run_id}
            while link.run_id != previous.run_id:
                if link.run_id in seen:
                    raise ValueError("Cyclic resume authority")
                seen.add(link.run_id)
                alias = (
                    Path(RESULTS)
                    / str(link.run_id)
                    / str(record.index)
                    / "manifest.json"
                )
                saved = read_scoped_file(root, alias.as_posix())
                if not saved:
                    raise ValueError("Missing resume authority")
                intermediate = parse_manifest_record(
                    json.loads(saved[1]), archive_root=root
                )
                if (
                    intermediate.run_id != link.run_id
                    or intermediate.record_id != link.record_id
                    or intermediate.index != record.index
                    or not intermediate.resumed_from
                    or any(a not in intermediate.output_artifacts for a in files)
                ):
                    raise ValueError("Resume authority mismatch")
                link = intermediate.resumed_from
            if link.record_id != previous.record_id:
                raise ValueError("Resume source mismatch")
    return record


def load_manifest(path: Path) -> tuple[Path, ManifestRecord]:
    path = Path(os.path.abspath(path.expanduser()))
    canonical = path.parent.parent.parent.name == RESULTS
    root = path.parents[3] if canonical else path.parent
    opened = read_scoped_file(root, str(path))
    if opened is None:
        raise ValueError("Cannot open manifest in archive")
    data = json.loads(opened[1])
    if not isinstance(data, dict):
        raise ValueError("Invalid manifest")
    if canonical:
        return root, bound_record(root, path, data)
    record = parse_manifest_record(data, archive_root=root)
    # A standalone library record may own co-located files. A CLI manifest
    # copy must agree with the authority in the specified run directory.
    if not record.delivery_binding:
        if any(
            _is_reading_file(a) and a.path != READING_FILES[a.kind]
            for a in record.output_artifacts
        ):
            raise ValueError("Standalone artifact verification failed")
        return root, record
    relative = record.delivery_binding.get("manifest_path")
    recorded = record.delivery_binding.get("output_dir")
    if isinstance(relative, str):
        location = Path(archive_path(relative))
        if path.parts[-len(location.parts) :] != location.parts:
            raise ValueError("Manifest copy location mismatch")
        root = path.parents[len(location.parts) - 1]
    elif (
        isinstance(recorded, str)
        and not (root / owner_directory(record) / "manifest.json").exists()
    ):
        root = Path(recorded)
    authority = root / owner_directory(record) / "manifest.json"
    saved = read_scoped_file(root, str(authority))
    if saved is None:
        raise ValueError("Missing archive authority for manifest copy")
    original = bound_record(root, authority, json.loads(saved[1]))
    exclude = {"delivery_binding": {"output_dir", "manifest_path"}}
    if original.model_dump(exclude=exclude) != record.model_dump(exclude=exclude):
        raise ValueError("Manifest copy differs from its archive")
    return root, original


def reading_owner(root: Path, record: ManifestRecord) -> ManifestRecord:
    """Resolve a verified reference to the record that wrote the reading files."""
    if not (
        record.resumed_from or record.archive_fallback or record.reused_from_manifest
    ):
        return record
    body = next(
        (a for a in record.output_artifacts if a.kind == "reading_markdown"), None
    )
    if not body:
        raise ValueError("Missing reading authority.")
    return load_manifest(root / Path(body.path).parent / "manifest.json")[1]


def read_artifact(
    root: Path, artifact: ManifestOutputArtifact, *, verify_only: bool = False
) -> tuple[Path, bytes] | None:
    if artifact.scope != "archive" or artifact.verification_status != "verified":
        return None
    return read_scoped_file(
        root,
        artifact.path,
        expected_size=artifact.size,
        expected_sha256=artifact.sha256,
        verify_only=verify_only,
    )


def local_asset_audit(root: Path, record: ManifestRecord, item: dict) -> dict | None:
    """A relocated legacy file needs both historical size and hash for remapping."""
    digest = item.get("sha256")
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        return None
    size = item.get("byte_count", item.get("downloaded_bytes", item.get("size")))
    if size is None:
        prefix = record.delivery_binding.get("legacy_root")
        if prefix and Path(str(prefix)) != root.absolute():
            return None
    elif type(size) is not int or size <= 0:
        return None
    return {**item, "size": size}


def verified_json(
    root: Path, record: ManifestRecord, artifact: ManifestOutputArtifact
) -> dict:
    opened = read_artifact(root, artifact)
    if opened is None:
        raise ValueError("Unverified JSON artifact")
    data = json.loads(opened[1])
    if not isinstance(data, dict):
        raise ValueError("Invalid JSON artifact")
    prefix = record.delivery_binding.get("legacy_root")
    return map_file_fields(
        data, legacy_root=prefix if isinstance(prefix, str) else None
    )


def legacy_asset_evidence(
    root: Path, record: ManifestRecord
) -> tuple[set[str], dict[str, dict]]:
    paths: set[str] = set()
    audits: dict[str, dict] = {}
    for artifact in record.output_artifacts:
        if artifact.scope != "archive":
            continue
        if artifact.kind in {"primary_json", "primary_both"}:
            payload = verified_json(root, record, artifact)
            if record.acceptance.target == "supplementary":
                materials = payload.get("supplementary", {}).get("assets", [])
                paths.update(
                    asset["path"]
                    for asset in materials
                    if asset.get("scope") != "external" and asset.get("path")
                )
                audits.update(
                    (asset["path"], asset)
                    for asset in materials
                    if asset.get("scope") != "external"
                    and asset.get("path")
                    and asset.get("sha256")
                )
            else:
                article = payload.get("article", payload)
                paths.update(
                    asset["path"]
                    for asset in article.get("assets", [])
                    if asset.get("scope") != "external" and asset.get("path")
                )
                audits.update(
                    (asset["path"], asset)
                    for asset in article.get("quality", {})
                    .get("asset_summary", {})
                    .get("diagnostics", [])
                    if asset.get("scope") != "external"
                    and asset.get("path")
                    and asset.get("sha256")
                )
        elif artifact.kind == "image_index":
            paths.update(
                asset["path"]
                for asset in verified_json(root, record, artifact).get("assets", [])
                if asset.get("scope") != "external" and asset.get("path")
            )
        elif (
            artifact.kind == "diagnostic"
            and Path(artifact.path).name == "diagnostics.json"
        ):
            for asset in (
                verified_json(root, record, artifact)
                .get("diagnostics", {})
                .get("supplementary_files", [])
            ):
                if (
                    asset.get("scope") != "external"
                    and asset.get("path")
                    and asset.get("sha256")
                ):
                    paths.add(asset["path"])
                    audits.setdefault(asset["path"], asset)

    return paths, {
        path: detail
        for path, audit in audits.items()
        if (detail := local_asset_audit(root, record, audit))
    }


def asset_file_evidence(
    root: Path, record: ManifestRecord
) -> dict[str, tuple[int | None, str | None]] | None:
    """Prefer explicit local proofs, using verified JSON for historical records."""
    evidence = {
        a.path: (
            a.size,
            a.sha256 if a.verification_status == "verified" else None,
        )
        for a in record.output_artifacts
        if a.kind == "local_asset" and a.scope == "archive"
    }
    asset = record.acceptance.asset
    expected = asset.local + (asset.supplementary.local if asset.supplementary else 0)
    if not evidence or len(evidence) < expected:
        try:
            paths, audits = legacy_asset_evidence(root, record)
        except (ValueError, TypeError, AttributeError, KeyError):
            return evidence or None
        for path_text in sorted(paths):
            if path_text in evidence:
                continue
            audit = audits.get(path_text, {})
            evidence[path_text] = (audit.get("size"), audit.get("sha256"))
    return evidence

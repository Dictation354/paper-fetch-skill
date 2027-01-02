"""Load manifest authorities and verify the artifacts required by each operation."""

from __future__ import annotations

import json
import os
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .._scoped_fs import _scoped_file, read_scoped_file
from ..archive_paths import archive_path, map_file_fields
from ..manifest import (
    ManifestArchiveFallback,
    ManifestOutputArtifact,
    ManifestRecord,
    ManifestRequest,
    ManifestResumeSource,
    ManifestTraceEvent,
    build_manifest_request_fingerprint,
    parse_manifest_record,
)
from ..models.schema import AssetProfile
from ..quality.media import verified_media
from ..workflow.acceptance import (
    IdentityAcceptanceFacet,
    OverallAcceptanceStatus,
    ProvenanceAcceptanceFacet,
)

RESULTS = ".paper-fetch-results"
READING_FILES = {
    "reading_markdown": "body.md",
    "section_index": "sections.json",
    "object_index": "objects.json",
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


class _SnapshotAssets(BaseModel):
    model_config = ConfigDict(frozen=True)

    profile: AssetProfile
    require_local_body_assets: bool
    require_full_size_body_assets: bool


class _SnapshotReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    schema_version: Literal[3, 4]
    target: Literal["paper"]
    identity: IdentityAcceptanceFacet
    asset: _SnapshotAssets
    provenance: ProvenanceAcceptanceFacet
    overall: OverallAcceptanceStatus


class _SnapshotRecord(BaseModel):
    """Only the source reader can import these fields. No derived delivery is valid."""

    model_config = ConfigDict(frozen=True)

    schema_version: Literal[5, 6]
    run_id: UUID
    record_id: UUID
    index: int = Field(ge=1)
    acquired_at: AwareDatetime
    extraction_revision: int | None
    request: ManifestRequest
    request_fingerprint: str
    trace: tuple[ManifestTraceEvent, ...]
    delivery_binding: dict[str, Any]
    output_artifacts: tuple[ManifestOutputArtifact, ...]
    acceptance: _SnapshotReport
    resumed_from: ManifestResumeSource | None = None
    archive_fallback: ManifestArchiveFallback | None = None
    reused_from_manifest: str | None = None


def _source_record(payload, *, archive_root):
    if (
        payload.get("schema_version"),
        payload.get("acceptance", {}).get("schema_version"),
    ) in {(5, 3), (6, 4)}:
        record = _SnapshotRecord.model_validate(payload)
        if record.request_fingerprint != build_manifest_request_fingerprint(
            record.request
        ):
            raise ValueError("Snapshot request fingerprint mismatch")
        return record
    return parse_manifest_record(payload, archive_root=archive_root)


def _current_record(payload, *, archive_root):
    from ..models.schema import EXTRACTION_REVISION

    record = parse_manifest_record(payload, archive_root=archive_root)
    provenance = record.acceptance.provenance
    pdf = (
        provenance.acquisition.representation == "pdf"
        if provenance.acquisition
        else (provenance.source or "").endswith("_pdf")
    )
    if (
        not pdf
        and record.extraction_revision != EXTRACTION_REVISION
        and (
            record.acceptance.fidelity.scope != "not_applicable"
            or any(a.kind == "object_index" for a in record.output_artifacts)
        )
    ):
        raise ValueError("Extraction revision mismatch")
    return record


def bound_record(
    root: Path, manifest: Path, data: dict[str, Any], *, source_only: bool = False
) -> ManifestRecord:
    parse = _source_record if source_only else _current_record
    record = parse(data, archive_root=root)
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
        elif record.resumed_from is None and not (
            isinstance(record, _SnapshotRecord) and record.reused_from_manifest
        ):
            raise ValueError("Reading artifacts belong to another record")
        origin = read_scoped_file(root, (owner / "manifest.json").as_posix())
        if origin is None:
            raise ValueError("Missing reading authority")
        previous = parse(json.loads(origin[1]), archive_root=root)
        proofs = set(previous.output_artifacts)
        if not source_only:
            now = record.fidelity_binding
            old = previous.fidelity_binding
            if (
                (now is None) != (old is None)
                or (
                    now
                    and old
                    and (
                        now.source_digest,
                        now.route,
                        now.provider,
                        now.revision,
                    )
                    != (
                        old.source_digest,
                        old.route,
                        old.provider,
                        old.revision,
                    )
                )
                or record.acceptance.fidelity != previous.acceptance.fidelity
            ):
                raise ValueError("Reading fidelity evidence does not match the owner")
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
                or a.kind == "local_asset"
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
                intermediate = parse(json.loads(saved[1]), archive_root=root)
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
    if not source_only and record.error is None:
        verify_reading_contract(root, record)
    return record


def _verify_diagnostics(
    root: Path, record: ManifestRecord, artifact: ManifestOutputArtifact
) -> None:
    """Confirm retained source identity and executed checks, without re-extracting."""
    from ..workflow.acceptance.fidelity import Checks, summarize_evidence

    evidence = verified_json(root, record, artifact)["fidelity"]
    binding = record.fidelity_binding
    if binding is None:
        raise ValueError("Missing fidelity binding")
    source = evidence["source"]
    fidelity = record.acceptance.fidelity
    if not source:
        if (
            binding.source_digest
            or "source_evidence_missing" not in fidelity.issue_codes
        ):
            raise ValueError("Missing source evidence")
    elif any(
        source.get(key, 0 if key == "revision" else "") != getattr(binding, key)
        for key in ("source_digest", "provider", "route", "revision")
    ):
        raise ValueError("Source evidence differs from the retained report")
    retained = summarize_evidence(
        source,
        scope=binding.scope,
        acquisition=record.acceptance.provenance.acquisition,
        delivery_checks=Checks.from_summary(evidence["delivery"]),
        snapshot_status=fidelity.snapshot_status,
    )
    if retained != fidelity:
        raise ValueError("Delivery evidence differs from the retained report")


def verify_reading_contract(root: Path, record: ManifestRecord) -> None:
    files = {a.kind: a for a in record.output_artifacts if _is_reading_file(a)}
    target = record.acceptance.target
    if target == "supplementary":
        required = {"supplementary_index", "object_index"}
    elif (
        record.fidelity_binding is not None
        or "reading_markdown" in files
        or (
            record.acceptance.content.has_fulltext
            and "markdown" in record.delivery_binding.get("modes", [])
        )
    ):
        required = {"reading_markdown", "section_index", "object_index"}
    else:
        return
    if target == "paper" and record.acceptance.asset.supplementary is not None:
        required.add("supplementary_index")
    if not required <= files.keys():
        raise ValueError("Missing reading artifacts")
    if record.fidelity_binding is not None:
        if "diagnostic" not in files:
            raise ValueError("Missing reading diagnostics")
        _verify_diagnostics(root, record, files["diagnostic"])
    for kind in required:
        artifact = files[kind]
        if kind in {"reading_markdown", "supplementary_index"}:
            if not read_artifact(root, artifact, verify_only=True):
                raise ValueError("Reading file verification failed")
            continue
        data = verified_json(root, record, artifact)
        if kind == "section_index":
            if (
                data.get("schema_version") != 3
                or not isinstance(data.get("sections"), list)
                or any(
                    not s.get("source_scope_id")
                    or not s.get("region")
                    or "parent_id" not in s
                    or "subtree_ranges" not in s
                    for s in data["sections"]
                )
            ):
                raise ValueError("Invalid sections v3")
        else:
            from ..models.objects import descriptors

            binding = record.fidelity_binding
            acquisition = record.acceptance.provenance.acquisition
            if (
                data.get("inventory_scope") != target
                or data.get("doi") != record.acceptance.identity.doi
                or (
                    binding
                    and binding.provider
                    and data.get("provider") != binding.provider
                )
                or (
                    target == "paper"
                    and acquisition
                    and data.get("route_kind") != acquisition.representation
                )
            ):
                raise ValueError("Unexpected object inventory identity")
            list(descriptors(data))
            ids = {o["object_id"] for o in data["objects"]}
            if len(ids) != len(data["objects"]) or any(
                o["parent_object_id"] and o["parent_object_id"] not in ids
                for o in data["objects"]
            ):
                raise ValueError("Invalid object ownership")


def load_manifest(
    path: Path, *, source_only: bool = False
) -> tuple[Path, ManifestRecord]:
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
        return root, bound_record(root, path, data, source_only=source_only)
    parse = _source_record if source_only else _current_record
    record = parse(data, archive_root=root)
    # A standalone library record may own co-located files. A CLI manifest
    # copy must agree with the authority in the specified run directory.
    if not record.delivery_binding:
        if any(
            _is_reading_file(a) and a.path != READING_FILES[a.kind]
            for a in record.output_artifacts
        ):
            raise ValueError("Standalone artifact verification failed")
        if not source_only and record.error is None:
            verify_reading_contract(root, record)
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
    original = bound_record(
        root, authority, json.loads(saved[1]), source_only=source_only
    )
    exclude = {"delivery_binding": {"output_dir", "manifest_path"}}
    if original.model_dump(exclude=exclude) != record.model_dump(exclude=exclude):
        raise ValueError("Manifest copy differs from its archive")
    return root, original


def reading_owner(
    root: Path, record: ManifestRecord, *, source_only: bool = False
) -> ManifestRecord:
    """Resolve a verified reference to the record that wrote the reading files."""
    if not (
        record.resumed_from
        or record.archive_fallback
        or (isinstance(record, _SnapshotRecord) and record.reused_from_manifest)
    ):
        return record
    body = next(
        (a for a in record.output_artifacts if a.kind == "reading_markdown"), None
    )
    if not body:
        raise ValueError("Missing reading authority.")
    return load_manifest(
        root / Path(body.path).parent / "manifest.json", source_only=source_only
    )[1]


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


def verified_json(
    root: Path, record: ManifestRecord, artifact: ManifestOutputArtifact
) -> dict:
    opened = read_artifact(root, artifact)
    if opened is None:
        raise ValueError("Unverified JSON artifact")
    data = json.loads(opened[1])
    if not isinstance(data, dict):
        raise ValueError("Invalid JSON artifact")
    return map_file_fields(data)


def rejected_bindings(root: Path, record: ManifestRecord, inventory: dict) -> set[str]:
    """Keep a failed object-to-file binding out of all selective asset consumers."""
    if not record.acceptance.fidelity.delivery_issue_codes:
        return set()
    objects = {obj["object_id"]: obj for obj in inventory["objects"]}
    diagnostic = next(
        (
            a
            for a in record.output_artifacts
            if a.kind == "diagnostic" and _is_reading_file(a)
        ),
        None,
    )
    if diagnostic is None:
        return set(objects)
    issues = verified_json(root, record, diagnostic)["fidelity"]["delivery"]["issues"]
    rejected = set()
    for issue in issues:
        if issue["stage"] != "delivery":
            continue
        oid, target = issue["source"], issue["target"]
        if oid in {"source", "registry"} and target in {"objects.json", "media_files"}:
            return set(objects)
        if oid not in objects:
            continue
        obj = objects[oid]
        if target in {"objects.json", "representations"}:
            rejected.add(oid)
        if target == "supplementary" and (obj.get("supplementary") or {}).get("path"):
            rejected.add(oid)
        for rep in obj["representations"]:
            if rep["representation_id"] != target:
                continue
            # Missing downloads may be requested anew. A rejected source or an
            # existing file assigned to the wrong representation cannot be used.
            if issue["code"] != "media_evidence_missing" or rep.get("media_id"):
                rejected.add(oid)
    return rejected


def asset_file_evidence(
    record: ManifestRecord, data: dict
) -> dict[str, tuple[int | None, str | None]]:
    """Files require matching local proofs and object-index media bindings."""
    media = [m for m in data["media_files"] if m["scope"] == "archive"]
    if len({m["path"] for m in media}) != len(media) or any(
        m["media_id"] != "media_" + sha256(m["path"].encode()).hexdigest()[:24]
        for m in media
    ):
        raise ValueError("Inconsistent archive media identity")
    proofs = {
        a.path: (a.size, a.sha256)
        for a in record.output_artifacts
        if a.kind == "local_asset"
        and a.scope == "archive"
        and a.verification_status == "verified"
    }
    return {
        m["path"]: (
            m["byte_count"],
            m["sha256"]
            if proofs.get(m["path"]) == (m["byte_count"], m["sha256"])
            and m["verification_status"] == "verified"
            else None,
        )
        for m in media
    }


def asset_checks(
    root: Path, record: ManifestRecord, *, inventory: dict | None = None
) -> list[dict[str, Any]]:
    """Compare archive bytes to the manifest and each selected media binding."""
    if inventory is None:
        index = next(
            (a for a in record.output_artifacts if a.kind == "object_index"), None
        )
        if index is None:
            return [{"status": "unverified"}]
        inventory = verified_json(root, record, index)
    evidence = asset_file_evidence(record, inventory)
    by_path = {
        m["path"]: m for m in inventory["media_files"] if m["scope"] == "archive"
    }
    rejected = rejected_bindings(root, record, inventory)
    sources = defaultdict(list)
    for obj in inventory["objects"]:
        for rep in obj["representations"]:
            if rep["acquisition_status"] == "available":
                sources[rep["media_id"]].append(
                    {
                        "source_url": rep["evidence"].get("source_url"),
                        **rep["source_locator"],
                        "source_kind": rep.get("source_kind"),
                        "kind": obj["kind"],
                        "binding_status": "rejected"
                        if obj["object_id"] in rejected
                        else rep["binding_status"],
                        "suspected_reasons": rep["suspected_reasons"],
                    }
                )
    checks: list[dict[str, Any]] = []
    for path_text, (size, digest) in evidence.items():
        file = by_path[path_text]
        bindings = sources.get(file["media_id"])
        if _scoped_file(root, path_text) is None:
            status = "missing"
        elif (
            not bindings
            or not digest
            or not size
            or any(
                source["kind"] != "pdf_extracted_image"
                and (
                    source["binding_status"] != "verified" or not file.get("real_mime")
                )
                for source in bindings
            )
        ):
            status = "unverified"
        else:
            verified = all(
                read_scoped_file(
                    root,
                    path_text,
                    expected_size=size,
                    expected_sha256=digest,
                    verify_only=True,
                )
                if source["kind"] == "pdf_extracted_image"
                else verified_media(root, {**source, **file}, article=inventory["doi"])
                for source in bindings
            )
            status = "verified" if verified else "corrupt"
        checks.append({"path": str(root / path_text), "status": status})
    for mid in sources.keys() - {m["media_id"] for m in by_path.values()}:
        checks.append({"media_id": mid, "status": "unverified"})
    return checks

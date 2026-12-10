"""Selection and file ownership for retained paper deliveries."""

from __future__ import annotations

from pathlib import Path

from ..manifest import (
    ManifestBuilderDependencies,
    ManifestRecord,
    parse_manifest_record,
)
from ..publisher_identity import normalize_doi
from ..workflow.acceptance import (
    FetchAcceptanceReport,
    IdentityAcceptanceStatus,
    OverallAcceptanceStatus,
)
from .batch_resume import verify_artifact, verify_record_outputs
from .lookup import _manifest_files, original_acquisition_time, reading_candidates
from .receipts import reading_body_artifact, target_satisfied


def paper_grade(acceptance: FetchAcceptanceReport) -> int:
    if not acceptance.content.has_fulltext:
        return 0
    if acceptance.overall == OverallAcceptanceStatus.COMPLETE:
        return 2
    return 1


def find_archive_paper(
    root: Path,
    doi: str,
    parameters: dict,
    *,
    above_grade: int,
    deps: ManifestBuilderDependencies,
) -> tuple[ManifestRecord, Path] | None:
    candidates = []
    for record, _, path in reading_candidates({normalize_doi(doi)}, root):
        grade = paper_grade(record.acceptance)
        previous = record.request.parameters
        if (
            grade <= above_grade
            or not target_satisfied(record)
            or any(
                previous.get(key) != parameters[key]
                for key in ("format", "render", "artifact_mode")
            )
            or record.acceptance.asset.profile
            != parameters["strategy"]["asset_profile"]
        ):
            continue
        if reading_body_artifact(record) is not None:
            candidates.append((grade, original_acquisition_time(record), record, path))
    for _, _, record, path in sorted(
        candidates, key=lambda candidate: candidate[:2], reverse=True
    ):
        if verified := verify_record_outputs(root, record, parameters, deps):
            return verified, path
    return None


def owns_primary_file(
    root: Path, path: Path, doi: str, deps: ManifestBuilderDependencies
) -> bool:
    """Called with the destination's artifact file lock held."""
    for _, data in _manifest_files(root):
        try:
            record = parse_manifest_record(data)
        except ValueError:
            continue
        identity = record.acceptance.identity
        if (
            record.reused_from_manifest is not None
            or record.archive_fallback is not None
            or record.acceptance.target != "paper"
            or identity.status != IdentityAcceptanceStatus.RESOLVED
            or normalize_doi(identity.doi) != doi
        ):
            continue
        for artifact in record.output_artifacts:
            if (
                (
                    artifact.kind.startswith("primary_")
                    or artifact.kind == "saved_markdown"
                )
                and Path(artifact.path).name == path.name
                and verify_artifact(root, artifact, deps) == path
            ):
                return True
    return False

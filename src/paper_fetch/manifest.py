"""Versioned manifest records shared by CLI file delivery."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal, Protocol
from uuid import UUID, uuid4

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    field_validator,
    model_validator,
)

from .archive_paths import Scope, archive_path, stored_path
from .models.schema import AssetProfile, FetchEnvelope
from .reason_codes import OUTPUT_CONFLICT
from .source_snapshot import public_diagnostics
from .tracing import TraceEvent
from .utils import normalize_text
from .workflow.acceptance import (
    AcceptanceOutputKind,
    AssetAcceptanceSummary,
    ContentAcceptanceStatus,
    FetchAcceptanceReport,
    FetchAcceptanceStatus,
    OutputAcceptanceStatus,
    OverallAcceptanceStatus,
    evaluate_fetch_acceptance,
)
from .workflow.acceptance.delivery_fidelity import (
    EvidenceBinding,
    check_history,
    eligible_fidelity,
)
from .workflow.acceptance.fidelity import (
    Checks,
    SnapshotStatus,
    source_evidence,
)

MANIFEST_RECORD_SCHEMA_VERSION = 7
MANIFEST_RECORD_SCHEMA_RESOURCE = "manifest-record-v7.schema.json"
MANIFEST_RECORD_SCHEMA_ID = (
    "https://paper-fetch.local/schema/manifest-record-v7.schema.json"
)


class ManifestRecordStatus(StrEnum):
    """Lifecycle of one immutable attempt record."""

    COMPLETED = "completed"
    FAILED = "failed"
    ABORTED = "aborted"


class ArtifactVerificationStatus(StrEnum):
    """File state observed while the immutable record was built."""

    VERIFIED = "verified"
    MISSING = "missing"
    UNREADABLE = "unreadable"


class ArtifactStat(Protocol):
    """The stat attributes needed by the artifact snapshot builder."""

    @property
    def st_size(self) -> int: ...

    @property
    def st_mtime(self) -> float: ...


Clock = Callable[[], datetime]
UuidFactory = Callable[[], UUID]
ArtifactStatReader = Callable[[Path], ArtifactStat]
ArtifactHasher = Callable[[Path], str]


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _uuid4() -> UUID:
    return uuid4()


def _stat_artifact(path: Path) -> ArtifactStat:
    return path.stat()


def _sha256_artifact(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


@dataclass(frozen=True)
class ManifestBuilderDependencies:
    """Injectable nondeterminism and filesystem reads for record construction."""

    clock: Clock = _utc_now
    uuid_factory: UuidFactory = _uuid4
    stat: ArtifactStatReader = _stat_artifact
    sha256: ArtifactHasher = _sha256_artifact

    def for_snapshot(self) -> ManifestBuilderDependencies:
        """Share file reads across roles for one record build or verification."""
        return replace(self, stat=cache(self.stat), sha256=cache(self.sha256))


DEFAULT_MANIFEST_BUILDER_DEPENDENCIES = ManifestBuilderDependencies()


class _ManifestModel(BaseModel):
    # Within a schema version, readers ignore additive fields they do not understand.
    model_config = ConfigDict(
        extra="ignore", frozen=True, from_attributes=True, hide_input_in_errors=True
    )


class ManifestRequest(_ManifestModel):
    """Original query plus JSON request semantics covered by the fingerprint."""

    query: str
    parameters: dict[str, JsonValue] = Field(default_factory=dict)

    @property
    def supplementary_operation(self) -> Literal["index", "download"] | None:
        if "supplementary_operation" in self.parameters:
            operation = self.parameters["supplementary_operation"]
            if operation in ("index", "download"):
                return operation
            return None
        artifact_mode = self.parameters.get("artifact_mode")
        strategy = self.parameters.get("strategy")
        if artifact_mode == "none" or (
            isinstance(strategy, Mapping) and strategy.get("asset_profile") == "none"
        ):
            return "index"
        return "download" if artifact_mode else None

    @field_validator("query")
    @classmethod
    def validate_query(cls, value: str) -> str:
        if not normalize_text(value):
            raise ValueError("query must not be blank")
        # Preserve the exact caller text; only the blank check is normalized.
        return value


class ManifestTraceEvent(_ManifestModel):
    """Pydantic wire representation of the canonical TraceEvent."""

    stage: str = Field(min_length=1)
    component: str = Field(min_length=1)
    outcome: str = Field(default="info", min_length=1)
    code: str | None = None
    message: str | None = None
    provider: str | None = None
    route: str | None = None
    attempt_id: str | None = None
    attempt: int | None = Field(default=None, ge=1)
    http_status: int | None = None
    error_category: str | None = None
    retryable: bool | None = None
    retry_after_seconds: int | None = None
    target: str | None = None
    target_sha256: str | None = None
    started_at: float | None = None
    finished_at: float | None = None
    duration_ms: float | None = None


class ManifestError(_ManifestModel):
    """Structured failure with transport-specific additive facts preserved."""

    model_config = ConfigDict(extra="allow", frozen=True, from_attributes=True)

    status: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class ManifestOutputArtifactSpec(_ManifestModel):
    """Adapter input for an output file that should be snapshotted."""

    path: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    route: str | None = None
    failure_code: str | None = None
    completed_at: AwareDatetime | None = None
    expected_sha256: str | None = None

    @field_validator("path", mode="before")
    @classmethod
    def coerce_path(cls, value: Any) -> str:
        return str(value)


class ManifestOutputArtifact(_ManifestModel):
    """Immutable file facts observed at record completion."""

    path: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    route: str | None = None
    failure_code: str | None = None
    size: int | None = Field(default=None, ge=0)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    mtime: AwareDatetime | None = None
    completed_at: AwareDatetime
    verification_status: ArtifactVerificationStatus
    scope: Scope

    @model_validator(mode="after")
    def validate_verification_facts(self) -> ManifestOutputArtifact:
        if self.scope == "archive":
            archive_path(self.path)
        if self.verification_status == ArtifactVerificationStatus.VERIFIED and (
            self.size is None or self.sha256 is None or self.mtime is None
        ):
            raise ValueError("verified artifacts require size, sha256, and mtime")
        if self.verification_status == ArtifactVerificationStatus.MISSING and any(
            value is not None for value in (self.size, self.sha256, self.mtime)
        ):
            raise ValueError("missing artifacts cannot contain observed file facts")
        return self


class ManifestResumeSource(_ManifestModel):
    run_id: UUID
    record_id: UUID


class ManifestReextractedFrom(ManifestResumeSource):
    snapshot_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    extraction_revision: int | None
    overall: OverallAcceptanceStatus


class ManifestArchiveFallback(_ManifestModel):
    scope: Literal["archive"] = "archive"

    @field_validator("source_manifest_path", "attempt_manifest_path")
    @classmethod
    def validate_path(cls, value: str) -> str:
        return archive_path(value)

    source_manifest_path: str
    source_run_id: UUID
    source_record_id: UUID
    acquired_at: AwareDatetime
    attempt_manifest_path: str
    attempt_content_kind: ContentAcceptanceStatus
    attempt_overall: OverallAcceptanceStatus
    attempt_error: ManifestError | None


class ManifestRecord(_ManifestModel):
    """One versioned fetch result record."""

    schema_version: Literal[7]
    delivery_binding: dict[str, JsonValue]
    extraction_revision: int | None
    acquired_at: AwareDatetime
    tool_version: str = Field(min_length=1)
    run_id: UUID
    record_id: UUID
    index: int = Field(ge=1)
    attempt: int = Field(ge=1)
    request: ManifestRequest
    request_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    record_status: ManifestRecordStatus
    started_at: AwareDatetime
    completed_at: AwareDatetime
    acceptance: FetchAcceptanceReport
    fidelity_binding: EvidenceBinding | None
    trace: tuple[ManifestTraceEvent, ...]
    warnings: tuple[str, ...]
    error: ManifestError | None
    output_artifacts: tuple[ManifestOutputArtifact, ...]
    resumed_from: ManifestResumeSource | None = None
    reextracted_from: ManifestReextractedFrom | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    archive_fallback: ManifestArchiveFallback | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_derived_fields(self) -> ManifestRecord:
        if self.completed_at < self.started_at:
            raise ValueError("completed_at must not precede started_at")
        if self.request_fingerprint != build_manifest_request_fingerprint(self.request):
            raise ValueError("request_fingerprint does not match request")

        fetch_completed = self.acceptance.fetch.status == FetchAcceptanceStatus.OK
        if self.record_status == ManifestRecordStatus.COMPLETED:
            if self.error is not None:
                raise ValueError("completed records cannot contain an error")
            if not fetch_completed:
                raise ValueError("completed records require completed fetch acceptance")
        else:
            if self.error is None:
                raise ValueError(
                    "failed/aborted records require their structured error"
                )
            if fetch_completed and not (
                self.record_status == ManifestRecordStatus.FAILED
                and self.error.status == OUTPUT_CONFLICT
            ):
                raise ValueError("failed/aborted records cannot have completed fetch")

        fidelity = self.acceptance.fidelity
        acquisition = self.acceptance.provenance.acquisition
        if (
            fidelity.scope == "fulltext"
            and fidelity.status == "passed"
            and self.fidelity_binding
            and acquisition
            and (self.fidelity_binding.provider, self.fidelity_binding.route)
            != (acquisition.provider, acquisition.route)
        ):
            raise ValueError("fidelity_evidence_incompatible")
        required = fidelity.scope != "not_applicable"
        if required != (self.fidelity_binding is not None) or (
            self.fidelity_binding != _bound_evidence(self)
        ):
            raise ValueError("fidelity_evidence_incompatible")
        return self

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def to_json(self) -> str:
        return self.model_dump_json(indent=2)


def build_manifest_request_fingerprint(
    request: ManifestRequest | Mapping[str, Any],
) -> str:
    """Hash canonical JSON request semantics for cache comparisons."""

    model = (
        request
        if isinstance(request, ManifestRequest)
        else ManifestRequest.model_validate(request)
    )
    return _digest(model.model_dump(mode="json"))


def _digest(payload: object) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _binding(
    report: FetchAcceptanceReport,
    request: ManifestRequest,
    delivery: Mapping[str, Any],
    artifacts: Sequence[ManifestOutputArtifact],
    *,
    source_digest: str,
    provider: str,
    route: str,
    revision: int,
    acquired_at: datetime,
    extraction_revision: int | None,
    warnings: Sequence[str],
) -> EvidenceBinding | None:
    """Bind source, request, report and actual delivered bytes independently of mtime."""
    fidelity = report.fidelity
    scope = fidelity.scope
    if scope == "not_applicable":
        return None
    options = {
        k: v for k, v in delivery.items() if k not in {"manifest_path", "output_dir"}
    }
    files = [
        (a.kind, a.scope, a.path, a.size, a.sha256, a.verification_status)
        for a in artifacts
    ]
    identity = (report.identity.doi or "", source_digest, provider, route, revision)
    return EvidenceBinding(
        article_id=identity[0],
        source_digest=source_digest,
        provider=provider,
        route=route,
        revision=revision,
        request_digest=_digest([request.model_dump(mode="json"), options]),
        artifact_digest=_digest(files),
        report_digest=_digest(
            [
                identity,
                acquired_at.isoformat(),
                extraction_revision,
                warnings,
                report.model_dump(mode="json"),
            ]
        ),
        scope=scope,
    )


def _bound_evidence(record: ManifestRecord) -> EvidenceBinding | None:
    retained = record.fidelity_binding
    if retained is None:
        return None
    return _binding(
        record.acceptance,
        record.request,
        record.delivery_binding,
        record.output_artifacts,
        source_digest=retained.source_digest,
        provider=retained.provider,
        route=retained.route,
        revision=retained.revision,
        acquired_at=record.acquired_at,
        extraction_revision=record.extraction_revision,
        warnings=record.warnings,
    )


def update_delivery(record: ManifestRecord, **changes: Any) -> ManifestRecord:
    """Bind a publication once. Reassessment cannot certify replacement files."""
    current = record.model_copy(update=changes)
    evidence = _bound_evidence(current)
    if evidence and current.fidelity_binding and record.output_artifacts:
        # A resume can omit external exports. Every retained file must then
        # match its original proof, including its exact path, scope and hash.
        archived = tuple(a for a in record.output_artifacts if a.scope == "archive")
        if archived == record.output_artifacts or current.output_artifacts != archived:
            evidence = replace(
                evidence, artifact_digest=current.fidelity_binding.artifact_digest
            )
    return current.model_copy(update={"fidelity_binding": evidence})


def eligible_record(record: ManifestRecord) -> bool:
    """Only retained, source-verified reports are candidates for automatic delivery."""
    report = record.acceptance
    fidelity = report.fidelity
    scope = fidelity.scope
    if not eligible_fidelity(fidelity, scope=scope):
        return False
    acquisition = report.provenance.acquisition
    if scope == "not_applicable":
        return (
            record.fidelity_binding is None
            and report.target == "paper"
            and (
                not report.content.has_fulltext
                or (acquisition is not None and acquisition.representation == "pdf")
            )
        )
    from .models.schema import EXTRACTION_REVISION

    expected = _bound_evidence(record)
    if (
        expected is None
        or expected.revision != record.extraction_revision
        or expected.revision != EXTRACTION_REVISION
        or (acquisition is not None and expected.provider != acquisition.provider)
        or (scope == "fulltext") != (report.target == "paper")
        or (
            record.request.parameters.get("save_source_snapshot")
            and fidelity.snapshot_status != "replayable"
        )
    ):
        return False
    checks = Checks()
    check_history(checks, expected=expected, actual=record.fidelity_binding)
    if checks.issues or not re.fullmatch(r"[a-f0-9]{64}", expected.source_digest):
        return False
    if scope == "fulltext":
        from .provider_catalog import provider_route

        route = provider_route(expected.provider, expected.route)
        if (
            not route
            or route.kind not in {"html", "xml"}
            or (
                acquisition
                and (
                    acquisition.representation != route.kind
                    or acquisition.route != expected.route
                )
            )
        ):
            return False
    return True


def _error_extra_sequence(error: ManifestError, field: str) -> Sequence[Any]:
    value = (error.model_extra or {}).get(field)
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return value
    return ()


def _trace_for_record(
    envelope: FetchEnvelope | None,
    error: ManifestError | None,
    explicit_trace: Sequence[TraceEvent | ManifestTraceEvent] | None,
) -> tuple[ManifestTraceEvent, ...]:
    if explicit_trace is not None:
        raw_trace: Sequence[TraceEvent | ManifestTraceEvent] = explicit_trace
    elif envelope is not None:
        raw_trace = envelope.trace
    elif error is not None:
        raw_trace = _error_extra_sequence(error, "trace")
    else:
        raw_trace = ()

    events = []
    for value in raw_trace:
        event = ManifestTraceEvent.model_validate(value)
        events.append(
            event.model_copy(
                update={
                    "message": public_diagnostics(event.message),
                    "target": public_diagnostics(event.target),
                }
            )
        )
    return tuple(events)


def _warnings_for_record(
    envelope: FetchEnvelope | None,
    error: ManifestError | None,
    explicit_warnings: Sequence[str] | None,
) -> tuple[str, ...]:
    if explicit_warnings is not None:
        values: Sequence[Any] = explicit_warnings
    elif envelope is not None:
        values = envelope.quality.warnings
    elif error is not None:
        values = _error_extra_sequence(error, "warnings")
    else:
        values = ()
    return tuple(dict.fromkeys(public_diagnostics(str(item)) for item in values))


def _failure_code(error: ManifestError) -> str:
    extra = error.model_extra or {}
    for field in ("code", "error_category"):
        value = normalize_text(extra.get(field)).lower()
        if value:
            return value
    return normalize_text(error.status).lower()


def snapshot_output_artifact(
    spec: ManifestOutputArtifactSpec,
    *,
    completed_at: datetime,
    deps: ManifestBuilderDependencies,
    archive_root: Path | None = None,
) -> ManifestOutputArtifact:
    path = Path(spec.path)
    wire_path, scope = (
        stored_path(archive_root, path) if archive_root else (spec.path, "external")
    )
    artifact_completed_at = spec.completed_at or completed_at
    try:
        stat = deps.stat(path)
    except FileNotFoundError:
        return ManifestOutputArtifact(
            path=wire_path,
            scope=scope,
            kind=spec.kind,
            route=spec.route,
            failure_code=spec.failure_code,
            completed_at=artifact_completed_at,
            verification_status=ArtifactVerificationStatus.MISSING,
        )
    except OSError:
        return ManifestOutputArtifact(
            path=wire_path,
            scope=scope,
            kind=spec.kind,
            route=spec.route,
            failure_code=spec.failure_code,
            completed_at=artifact_completed_at,
            verification_status=ArtifactVerificationStatus.UNREADABLE,
        )

    size = int(stat.st_size)
    mtime = datetime.fromtimestamp(float(stat.st_mtime), tz=UTC)
    try:
        sha256 = normalize_text(deps.sha256(path)).lower()
    except OSError:
        return ManifestOutputArtifact(
            path=wire_path,
            scope=scope,
            kind=spec.kind,
            route=spec.route,
            failure_code=spec.failure_code,
            size=size,
            mtime=mtime,
            completed_at=artifact_completed_at,
            verification_status=ArtifactVerificationStatus.UNREADABLE,
        )
    return ManifestOutputArtifact(
        path=wire_path,
        scope=scope,
        kind=spec.kind,
        route=spec.route,
        failure_code=spec.failure_code,
        size=size,
        sha256=sha256,
        mtime=mtime,
        completed_at=artifact_completed_at,
        verification_status=(
            ArtifactVerificationStatus.VERIFIED
            if spec.expected_sha256 is None or spec.expected_sha256 == sha256
            else ArtifactVerificationStatus.UNREADABLE
        ),
    )


def snapshot_outputs(
    specs: Sequence[ManifestOutputArtifactSpec],
    *,
    completed_at: datetime,
    deps: ManifestBuilderDependencies,
    archive_root: Path | None,
) -> tuple[ManifestOutputArtifact, ...]:
    snapshot_deps = deps.for_snapshot()
    if archive_root is None:
        archive_root = next(
            (
                Path(spec.path).parent
                for spec in specs
                if spec.kind == "reading_markdown"
            ),
            None,
        )
    return tuple(
        snapshot_output_artifact(
            ManifestOutputArtifactSpec.model_validate(spec),
            completed_at=completed_at,
            deps=snapshot_deps,
            archive_root=archive_root,
        )
        for spec in specs
    )


def build_manifest_record(
    *,
    tool_version: str,
    index: int,
    attempt: int,
    query: str,
    request_parameters: Mapping[str, JsonValue] | None,
    asset_profile: AssetProfile,
    archive_root: Path | None = None,
    delivery_binding: Mapping[str, JsonValue] | None = None,
    envelope: FetchEnvelope | None = None,
    error: ManifestError | Mapping[str, Any] | None = None,
    aborted: bool = False,
    candidate_count: int = 0,
    expected_doi: str | None = None,
    title: str | None = None,
    source: str | None = None,
    output_artifacts: Sequence[ManifestOutputArtifactSpec] = (),
    trace: Sequence[TraceEvent | ManifestTraceEvent] | None = None,
    warnings: Sequence[str] | None = None,
    run_id: UUID | str | None = None,
    record_id: UUID | str | None = None,
    started_at: datetime | None = None,
    completed_at: datetime | None = None,
    deps: ManifestBuilderDependencies = DEFAULT_MANIFEST_BUILDER_DEPENDENCIES,
    requested_outputs: Collection[AcceptanceOutputKind | str] | None = None,
    asset_summary: AssetAcceptanceSummary | None = None,
    require_local_body_assets: bool | None = None,
    require_full_size_body_assets: bool | None = None,
    delivery_checks: Checks | None = None,
    snapshot_status: SnapshotStatus = "not_requested",
) -> ManifestRecord:
    """Build one immutable record without writing any file or manifest."""

    if envelope is None and error is None:
        raise ValueError("a completed envelope or structured error is required")
    if aborted and envelope is not None:
        raise ValueError("aborted records cannot contain a completed envelope")

    request = ManifestRequest(
        query=query,
        parameters=dict(request_parameters or {}),
    )
    manifest_error = None
    if error is not None:
        details = (
            error.model_dump() if isinstance(error, ManifestError) else dict(error)
        )
        manifest_error = ManifestError.model_validate(public_diagnostics(details))
    output_conflict = (
        envelope is not None
        and manifest_error is not None
        and manifest_error.status == OUTPUT_CONFLICT
    )
    if envelope is not None and manifest_error is not None and not output_conflict:
        raise ValueError(
            "envelope and error are mutually exclusive except for an output conflict"
        )
    failure_code = (
        _failure_code(manifest_error)
        if manifest_error is not None and not output_conflict
        else None
    )
    strategy_parameters = request.parameters.get("strategy")
    strategy_parameters = (
        strategy_parameters if isinstance(strategy_parameters, Mapping) else {}
    )
    effective_require_local = bool(
        strategy_parameters.get("require_local_body_assets", False)
        if require_local_body_assets is None
        else require_local_body_assets
    )
    effective_require_full_size = bool(
        strategy_parameters.get("require_full_size_body_assets", False)
        if require_full_size_body_assets is None
        else require_full_size_body_assets
    )
    supplementary_error = (
        manifest_error if request.parameters.get("target") == "supplementary" else None
    )
    acceptance = evaluate_fetch_acceptance(
        envelope,
        delivery_checks=delivery_checks,
        snapshot_status=snapshot_status,
        asset_profile=asset_profile,
        target="supplementary"
        if request.parameters.get("target") == "supplementary"
        else "paper",
        requested_outputs=requested_outputs,
        asset_summary=asset_summary,
        require_local_body_assets=effective_require_local,
        require_full_size_body_assets=effective_require_full_size,
        failure_code=failure_code,
        candidate_count=candidate_count,
        doi=getattr(manifest_error, "doi", None),
        expected_doi=expected_doi,
        title=title,
        source=source or getattr(supplementary_error, "provider", None),
        supplementary_operation=request.supplementary_operation,
    )
    effective_started_at = started_at or deps.clock()
    effective_completed_at = completed_at or deps.clock()
    artifacts = snapshot_outputs(
        output_artifacts,
        completed_at=effective_completed_at,
        deps=deps,
        archive_root=archive_root,
    )
    if output_conflict:
        record_status = ManifestRecordStatus.FAILED
        output_status = (
            OutputAcceptanceStatus.PARTIAL
            if any(
                spec.kind.startswith("primary_") or spec.kind == "saved_markdown"
                for spec in artifacts
            )
            else OutputAcceptanceStatus.MISSING
        )
        acceptance = acceptance.model_copy(
            update={
                "overall": OverallAcceptanceStatus.FAILED,
                "output": acceptance.output.model_copy(
                    update={"status": output_status}
                ),
            }
        )
    elif (
        envelope is not None
        and envelope.target == "supplementary"
        and acceptance.fetch.status != FetchAcceptanceStatus.OK
    ):
        record_status = ManifestRecordStatus.FAILED
        failure = (
            envelope.supplementary.discovery_failures[0]
            if envelope.supplementary and envelope.supplementary.discovery_failures
            else {}
        )
        manifest_error = ManifestError(
            status=acceptance.fetch.code or "error",
            reason=(
                "No supplementary materials were found after complete discovery."
                if acceptance.fetch.code == "no_result"
                else public_diagnostics(
                    failure.get("message")
                    or failure.get("reason")
                    or "Supplementary acquisition failed; see individual material failures."
                )
            ),
        )
    elif envelope is not None:
        record_status = ManifestRecordStatus.COMPLETED
    elif aborted:
        record_status = ManifestRecordStatus.ABORTED
        assert manifest_error is not None
    else:
        record_status = ManifestRecordStatus.FAILED
        assert manifest_error is not None

    evidence = source_evidence(envelope) if envelope else {}
    delivery = dict(delivery_binding or {})
    revision = (
        envelope.quality.extraction_revision
        if envelope and (envelope.article or envelope.supplementary)
        else None
    )
    retained_warnings = _warnings_for_record(envelope, manifest_error, warnings)
    return ManifestRecord(
        schema_version=MANIFEST_RECORD_SCHEMA_VERSION,
        fidelity_binding=_binding(
            acceptance,
            request,
            delivery,
            artifacts,
            source_digest=evidence.get("source_digest", ""),
            provider=evidence.get("provider", ""),
            route=evidence.get("route", ""),
            revision=evidence.get("revision", 0),
            acquired_at=effective_completed_at,
            extraction_revision=revision,
            warnings=retained_warnings,
        ),
        acquired_at=effective_completed_at,
        extraction_revision=revision,
        delivery_binding=delivery,
        tool_version=tool_version,
        run_id=(
            run_id
            if isinstance(run_id, UUID)
            else UUID(run_id)
            if run_id is not None
            else deps.uuid_factory()
        ),
        record_id=(
            record_id
            if isinstance(record_id, UUID)
            else UUID(record_id)
            if record_id is not None
            else deps.uuid_factory()
        ),
        index=index,
        attempt=attempt,
        request=request,
        request_fingerprint=build_manifest_request_fingerprint(request),
        record_status=record_status,
        started_at=effective_started_at,
        completed_at=effective_completed_at,
        acceptance=acceptance,
        trace=_trace_for_record(envelope, manifest_error, trace),
        warnings=retained_warnings,
        error=manifest_error,
        output_artifacts=artifacts,
    )


def parse_manifest_record(
    payload: Mapping[str, Any], *, archive_root: Path | None = None
) -> ManifestRecord:
    if (
        isinstance(payload, Mapping)
        and "schema_version" in payload
        and payload.get("schema_version") != MANIFEST_RECORD_SCHEMA_VERSION
    ):
        raise ValueError(
            "Unsupported manifest version. Only reextract accepts legacy source snapshots."
        )
    if isinstance(payload, Mapping) and payload.get("reused_from_manifest") is not None:
        raise ValueError("Legacy manifest aliases cannot authorize delivery")
    return ManifestRecord.model_validate(payload)


def generated_manifest_record_json_schema() -> dict[str, Any]:
    """Generate the model schema used to verify the packaged stable resource."""

    schema = ManifestRecord.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = MANIFEST_RECORD_SCHEMA_ID
    return schema


def manifest_record_json_schema() -> dict[str, Any]:
    """Load the packaged, release-stable Draft 2020-12 JSON Schema."""

    resource = files("paper_fetch.resources.manifest").joinpath(
        MANIFEST_RECORD_SCHEMA_RESOURCE
    )
    return json.loads(resource.read_text(encoding="utf-8"))


__all__ = [
    "DEFAULT_MANIFEST_BUILDER_DEPENDENCIES",
    "MANIFEST_RECORD_SCHEMA_ID",
    "MANIFEST_RECORD_SCHEMA_RESOURCE",
    "MANIFEST_RECORD_SCHEMA_VERSION",
    "ArtifactStat",
    "ArtifactVerificationStatus",
    "ManifestBuilderDependencies",
    "ManifestError",
    "ManifestOutputArtifact",
    "ManifestOutputArtifactSpec",
    "ManifestRecord",
    "ManifestRecordStatus",
    "ManifestRequest",
    "ManifestTraceEvent",
    "build_manifest_record",
    "build_manifest_request_fingerprint",
    "generated_manifest_record_json_schema",
    "manifest_record_json_schema",
    "parse_manifest_record",
    "public_diagnostics",
    "snapshot_output_artifact",
]

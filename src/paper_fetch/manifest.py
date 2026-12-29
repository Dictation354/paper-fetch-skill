"""Versioned manifest records shared by CLI file delivery."""

from __future__ import annotations

import hashlib
import json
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

from .archive_paths import Scope, archive_path, legacy_path, stored_path
from .models.schema import AssetProfile, FetchEnvelope
from .reason_codes import OUTPUT_CONFLICT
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

MANIFEST_RECORD_SCHEMA_VERSION = 5
MANIFEST_RECORD_SCHEMA_RESOURCE = "manifest-record-v5.schema.json"
MANIFEST_RECORD_SCHEMA_ID = (
    "https://paper-fetch.local/schema/manifest-record-v5.schema.json"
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
    model_config = ConfigDict(extra="ignore", frozen=True, from_attributes=True)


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


class _V3TraceEvent(ManifestTraceEvent):
    span_id: str | None = None
    parent_span_id: str | None = None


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

    schema_version: Literal[5]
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
    trace: tuple[ManifestTraceEvent, ...]
    warnings: tuple[str, ...]
    error: ManifestError | None
    output_artifacts: tuple[ManifestOutputArtifact, ...]
    resumed_from: ManifestResumeSource | None = None
    reextracted_from: ManifestReextractedFrom | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    reused_from_manifest: str | None = None  # Historical v3 alias records.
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
    encoded = json.dumps(
        model.model_dump(mode="json"),
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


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

    return tuple(ManifestTraceEvent.model_validate(value) for value in raw_trace)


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
    return tuple(dict.fromkeys(str(item) for item in values))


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
    preflight: FetchAcceptanceReport | None = None,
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
    manifest_error = (
        error
        if isinstance(error, ManifestError)
        else ManifestError.model_validate(error)
        if error is not None
        else None
    )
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
    acceptance = preflight or evaluate_fetch_acceptance(
        envelope,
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
    snapshot_deps = deps.for_snapshot()
    if archive_root is None:
        archive_root = next(
            (
                Path(spec.path).parent
                for spec in output_artifacts
                if spec.kind == "reading_markdown"
            ),
            None,
        )
    artifacts = tuple(
        snapshot_output_artifact(
            ManifestOutputArtifactSpec.model_validate(spec),
            completed_at=effective_completed_at,
            deps=snapshot_deps,
            archive_root=archive_root,
        )
        for spec in output_artifacts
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
        manifest_error = ManifestError(
            status=acceptance.fetch.code or "error",
            reason=(
                "No supplementary materials were found after complete discovery."
                if acceptance.fetch.code == "no_result"
                else envelope.supplementary.discovery_failures[0]["message"]
                if envelope.supplementary is not None
                and envelope.supplementary.discovery_failures
                else "Supplementary acquisition failed; see individual material failures."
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

    return ManifestRecord(
        schema_version=MANIFEST_RECORD_SCHEMA_VERSION,
        acquired_at=effective_completed_at,
        extraction_revision=envelope.quality.extraction_revision
        if envelope and envelope.article
        else None,
        delivery_binding=dict(delivery_binding or {}),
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
        warnings=_warnings_for_record(envelope, manifest_error, warnings),
        error=manifest_error,
        output_artifacts=artifacts,
    )


def _upgrade_legacy(payload: Mapping[str, Any], root: Path | None) -> dict[str, Any]:
    original = payload.get("request", {}).get("parameters", {})
    recorded = original.get("output_dir")
    prefix = recorded or (str(root) if root else None)
    artifacts = []
    for item in payload.get("output_artifacts", ()):
        path, scope = legacy_path(item["path"], prefix)
        artifacts.append(dict(item, path=path, scope=scope))
    fallback = payload.get("archive_fallback")
    acquired = payload.get("acquired_at") or payload.get("completed_at")
    if fallback:
        fallback = dict(fallback)
        for key in ("source_manifest_path", "attempt_manifest_path"):
            fallback[key] = legacy_path(fallback[key], prefix)[0]
        acquired = fallback["acquired_at"]
    elif payload.get("resumed_from"):
        acquired = next(
            (a["completed_at"] for a in artifacts if a["kind"] == "reading_markdown"),
            acquired,
        )
    return dict(
        payload,
        schema_version=5,
        output_artifacts=artifacts,
        archive_fallback=fallback,
        acquired_at=acquired,
        extraction_revision=payload.get("extraction_revision"),
        delivery_binding=payload.get("delivery_binding")
        or {
            "legacy_root": prefix,
            **{
                k: original[k]
                for k in (
                    "format",
                    "artifact_mode",
                    "modes",
                    "save_markdown",
                    "output",
                    "output_dir",
                    "save_output_copy",
                    "primary_output_to_output_dir",
                )
                if k in original
            },
        },
    )


def parse_manifest_record(
    payload: Mapping[str, Any], *, archive_root: Path | None = None
) -> ManifestRecord:
    """Validate historical trace fields before applying the shared record checks."""
    if isinstance(payload, Mapping) and payload.get("schema_version") == 3:
        payload = dict(payload, schema_version=4)
        if isinstance(payload.get("trace"), (list, tuple)):
            events = []
            for entry in payload["trace"]:
                old = _V3TraceEvent.model_validate(entry)
                event = old.model_dump(exclude={"span_id", "parent_span_id"})
                if old.attempt_id is None:
                    event["attempt_id"] = old.span_id
                events.append(event)
            payload["trace"] = events

    if isinstance(payload, Mapping) and payload.get("schema_version") == 4:
        payload = _upgrade_legacy(payload, archive_root)
        # Validate the original fingerprint before adapting the old CLI request.
        record = ManifestRecord.model_validate(payload)
        original = record.request.parameters
        if "output_dir" in original:
            render = dict(original.get("render") or {})
            render.pop("asset_profile", None)
            request = ManifestRequest(
                query=record.request.query,
                parameters={
                    "target": original.get("target", "paper"),
                    "strategy": original.get("strategy", {}),
                    "render": render,
                    "supplementary_operation": None
                    if record.acceptance.target == "paper"
                    and record.acceptance.asset.profile == "none"
                    else record.request.supplementary_operation,
                    "save_source_snapshot": False,
                },
            )
            return record.model_copy(
                update={
                    "request": request,
                    "request_fingerprint": build_manifest_request_fingerprint(request),
                }
            )
        return record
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
    "snapshot_output_artifact",
]

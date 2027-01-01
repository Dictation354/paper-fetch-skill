"""Models."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ...acquisition import AcquisitionProvenance
from ...models.schema import SemanticLosses, SupplementaryDiscoveryStatus
from ...provider_catalog import (
    accepts_attached_supplementary,
)
from .fidelity import Fidelity

FETCH_ACCEPTANCE_SCHEMA_VERSION = 5


class OverallAcceptanceStatus(StrEnum):
    """Stable top-level acceptance outcomes."""

    COMPLETE = "complete"
    DEGRADED = "degraded"
    LIMITED = "limited"
    FAILED = "failed"
    ACTION_REQUIRED = "action_required"


class IdentityAcceptanceStatus(StrEnum):
    RESOLVED = "resolved"
    AMBIGUOUS = "ambiguous"
    MISMATCH = "mismatch"
    UNAVAILABLE = "unavailable"


class FetchAcceptanceStatus(StrEnum):
    OK = "ok"
    FAILED = "failed"
    ACTION_REQUIRED = "action_required"


class ContentAcceptanceStatus(StrEnum):
    FULLTEXT = "fulltext"
    ABSTRACT_ONLY = "abstract_only"
    METADATA_ONLY = "metadata_only"
    UNAVAILABLE = "unavailable"


class AssetAcceptanceStatus(StrEnum):
    COMPLETE = "complete"
    DEGRADED = "degraded"
    FAILED = "failed"
    UNAVAILABLE = "unavailable"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"
    NOT_REQUESTED = "not_requested"


class OutputAcceptanceStatus(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    MISSING = "missing"
    NOT_REQUESTED = "not_requested"


class ProvenanceAcceptanceStatus(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    MISSING = "missing"


class AcceptanceOutputKind(StrEnum):
    ARTICLE = "article"
    MARKDOWN = "markdown"
    METADATA = "metadata"


AcceptanceAssetProfile = Literal["none", "body", "all", "unknown"]


class _AcceptanceModel(BaseModel):
    # Schema-version-compatible readers ignore additive fields they do not know.
    model_config = ConfigDict(extra="ignore", frozen=True, from_attributes=True)


class IdentityAcceptanceFacet(_AcceptanceModel):
    status: IdentityAcceptanceStatus
    doi: str | None = None
    expected_doi: str | None = None
    title: str | None = None
    candidate_count: int = Field(default=0, ge=0)
    canonical_landing_url: str | None = None
    canonical_landing_verified: bool = False
    canonical_landing_unique: bool = False
    codes: tuple[str, ...] = ()


class FetchAcceptanceFacet(_AcceptanceModel):
    status: FetchAcceptanceStatus
    code: str | None = None


class FormulaSummary(_AcceptanceModel):
    native_image: int = Field(ge=0)
    native_image_local: int = Field(ge=0)
    conversion_fallback: int = Field(ge=0)
    unknown_image: int = Field(ge=0)


class ContentAcceptanceFacet(_AcceptanceModel):
    requested: bool = True
    status: ContentAcceptanceStatus
    has_fulltext: bool
    has_abstract: bool
    token_estimate: int = Field(default=0, ge=0)
    semantic_losses: SemanticLosses = Field(default_factory=SemanticLosses)
    formula_summary: FormulaSummary | None = None

    @model_validator(mode="after")
    def validate_content_status(self) -> ContentAcceptanceFacet:
        if self.has_fulltext != (self.status == ContentAcceptanceStatus.FULLTEXT):
            raise ValueError("has_fulltext must match content status")
        if (
            self.status == ContentAcceptanceStatus.ABSTRACT_ONLY
            and not self.has_abstract
        ):
            raise ValueError("abstract_only content must have an abstract")
        if self.status == ContentAcceptanceStatus.UNAVAILABLE and (
            self.has_fulltext or self.has_abstract
        ):
            raise ValueError("unavailable content cannot contain accepted text")
        return self


class BodyAssetCounts(_AcceptanceModel):
    """Body file counts retained for CLI receipts and strict-asset acceptance."""

    discovered: int = Field(default=0, ge=0)
    attempted: int = Field(default=0, ge=0)
    local: int = Field(default=0, ge=0)
    full_size: int = Field(default=0, ge=0)
    preview: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    not_archived: int = Field(default=0, ge=0)
    remote_only_count: int = Field(default=0, ge=0)

    @property
    def all_local(self) -> bool:
        return self.discovered == 0 or (
            self.local >= self.discovered
            and self.failed == 0
            and self.not_archived == 0
            and self.remote_only_count == 0
        )

    @property
    def all_full_size(self) -> bool:
        return (
            self.all_local and self.preview == 0 and self.full_size >= self.discovered
        )


class SupplementaryAcceptance(_AcceptanceModel):
    operation: Literal["index", "download"]
    discovery_status: SupplementaryDiscoveryStatus
    discovery_complete: bool
    identity_verified: bool
    discovered: int = Field(ge=0)
    local: int = Field(ge=0)
    structured: int = Field(default=0, ge=0)
    failed: int = Field(ge=0)
    not_archived: int = Field(ge=0)

    placeholder_suspected: int = Field(default=0, ge=0)

    def satisfies(self, *, allow_empty: bool) -> bool:
        return (
            self.identity_verified
            and self.discovery_complete
            and self.discovery_status != "incomplete"
            and (allow_empty or self.discovered > 0)
            and (
                self.operation == "index"
                or (
                    self.placeholder_suspected == 0
                    and self.failed == 0
                    and self.not_archived == 0
                    and self.local + self.structured == self.discovered
                )
            )
        )


class AssetAcceptanceSummary(_AcceptanceModel):
    """Structured asset facts accepted by the evaluator and asset audits."""

    requested: bool
    profile: AcceptanceAssetProfile = "unknown"
    observations: tuple[str, ...] = ()
    object_counts: dict[str, dict[str, int]] = Field(default_factory=dict)
    media_obligations: dict[str, int] = Field(default_factory=dict)
    media_files: int = Field(default=0, ge=0)
    pdf_exports: dict[str, int] = Field(default_factory=dict)
    audited: bool = False
    discovery_status: SupplementaryDiscoveryStatus | None = None
    supplementary: SupplementaryAcceptance | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    expected: int | None = Field(default=None, ge=0)
    discovered: int = Field(default=0, ge=0)
    attempted: int = Field(default=0, ge=0)
    local: int = Field(default=0, ge=0)
    full_size: int = Field(default=0, ge=0)
    accepted_preview: int = Field(default=0, ge=0)
    fallback_preview: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    placeholder_suspected: int = Field(default=0, ge=0)
    not_archived: int = Field(default=0, ge=0)
    remote_link_count: int = Field(default=0, ge=0)
    remote_only_count: int = Field(default=0, ge=0)
    # Older summaries only carried aggregate counts. Materialize that fallback
    # once so an explicit zero and a missing field stay distinct on round-trip.
    body_assets: BodyAssetCounts = Field(
        default_factory=lambda data: BodyAssetCounts.model_validate(
            {**data, "preview": data["accepted_preview"] + data["fallback_preview"]}
        )
    )
    require_local_body_assets: bool = False
    require_full_size_body_assets: bool = False
    local_body_assets_satisfied: bool = True
    full_size_body_assets_satisfied: bool = True
    failure_codes: tuple[str, ...] = ()
    issue_codes: tuple[str, ...] = ()

    @property
    def preview(self) -> int:
        return self.accepted_preview + self.fallback_preview


class AssetAcceptanceFacet(AssetAcceptanceSummary):
    status: AssetAcceptanceStatus

    @model_validator(mode="after")
    def validate_request_status(self) -> AssetAcceptanceFacet:
        if not self.requested and self.status != AssetAcceptanceStatus.NOT_REQUESTED:
            raise ValueError("unrequested assets must use not_requested status")
        if self.requested and self.status == AssetAcceptanceStatus.NOT_REQUESTED:
            raise ValueError("requested assets cannot use not_requested status")
        if self.profile == "none" and self.requested:
            raise ValueError("asset profile none cannot be requested")
        if self.attempted > self.discovered:
            raise ValueError("attempted cannot exceed discovered")
        return self


class OutputAcceptanceFacet(_AcceptanceModel):
    status: OutputAcceptanceStatus


class ProvenanceAcceptanceFacet(_AcceptanceModel):
    status: ProvenanceAcceptanceStatus
    source: str | None = None
    acquisition: AcquisitionProvenance | None = None
    fallback_codes: tuple[str, ...] = ()
    warning_codes: tuple[str, ...] = ()
    failure_codes: tuple[str, ...] = ()


class FetchAcceptanceReport(_AcceptanceModel):
    """Canonical acceptance report shared by all external adapters."""

    schema_version: Literal[5]
    fidelity: Fidelity
    overall: OverallAcceptanceStatus
    target: Literal["paper", "supplementary"] = "paper"
    identity: IdentityAcceptanceFacet
    fetch: FetchAcceptanceFacet
    content: ContentAcceptanceFacet
    asset: AssetAcceptanceFacet
    output: OutputAcceptanceFacet
    provenance: ProvenanceAcceptanceFacet

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def to_json(self) -> str:
        return self.model_dump_json(indent=2)

    @model_validator(mode="after")
    def check_fidelity(self) -> FetchAcceptanceReport:
        scope = self.fidelity.scope
        if self.target == "supplementary":
            if scope != "supplementary":
                raise ValueError("Missing supplementary checks")
        elif self.content.has_fulltext and self.provenance.acquisition:
            structured = self.provenance.acquisition.representation in {"html", "xml"}
            if scope != ("fulltext" if structured else "not_applicable"):
                raise ValueError("Fidelity scope and source disagree")
        elif scope == "supplementary" or (
            not self.content.has_fulltext and scope == "fulltext"
        ):
            raise ValueError("Fidelity scope and content disagree")
        if (
            self.overall == OverallAcceptanceStatus.COMPLETE
            and self.fidelity.status == "degraded"
        ):
            raise ValueError("Unverified content cannot be complete")
        return self

    def supplementary_goal_satisfied(
        self, operation: Literal["index", "download"] | None = None
    ) -> bool:
        attached = self.target == "paper"
        if attached and not (
            self.asset.profile == "all"
            and accepts_attached_supplementary(self.provenance.source)
        ):
            return True
        summary = self.asset.supplementary
        if summary is not None:
            return (
                operation is None or summary.operation == operation
            ) and summary.satisfies(allow_empty=attached)
        return False


def parse_fetch_acceptance_report(
    payload: Mapping[str, Any],
) -> FetchAcceptanceReport:
    """Load the public v5 acceptance contract."""

    return FetchAcceptanceReport.model_validate(dict(payload))


def fetch_acceptance_json_schema() -> dict[str, Any]:
    """Return the canonical Draft 2020-12-compatible Pydantic JSON Schema."""

    return FetchAcceptanceReport.model_json_schema()

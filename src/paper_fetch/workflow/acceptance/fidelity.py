"""Aggregate extraction and publication facts without reading publisher content."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, model_validator

if TYPE_CHECKING:
    from ...acquisition import AcquisitionProvenance
    from ...extraction.source_ledger import DocumentSources
    from ...models.schema import FetchEnvelope

Scope = Literal["fulltext", "supplementary", "not_applicable"]
SnapshotStatus = Literal["not_requested", "replayable", "partial", "unavailable"]


def source_evidence(envelope: FetchEnvelope) -> dict[str, Any]:
    if envelope.article is not None:
        return envelope.article.source_evidence or {}
    if envelope.supplementary is not None:
        return envelope.supplementary.source_evidence or {}
    return envelope.diagnostics.get("source_evidence") or {}


def _source_digest(digests: Mapping[str, str]) -> str:
    return hashlib.sha256(json.dumps(digests, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class Issue:
    stage: str
    code: str
    source: str = ""
    target: str = ""


@dataclass
class Checks:
    """Collect losses at their origin. Only completed delivery verifies staged bytes."""

    issues: list[Issue] = field(default_factory=list)
    delivery_verified: bool = False
    displayed_fields: dict[str, dict[str, Any]] = field(
        default_factory=dict, repr=False
    )
    positions: dict[str, list[dict[str, Any]]] = field(default_factory=dict, repr=False)
    reading_digests: dict[str, bytes] = field(default_factory=dict, repr=False)

    def check(
        self, stage: str, condition: bool, code: str, source: str = "", target: str = ""
    ) -> None:
        if not condition:
            self.issue(stage, code, source, target)

    def issue(self, stage: str, code: str, source: str = "", target: str = "") -> None:
        self.issues.append(Issue(stage, code, source, target))

    def codes(self, stage: str) -> tuple[str, ...]:
        return tuple(sorted({i.code for i in self.issues if i.stage == stage}))

    def summary(self) -> dict[str, Any]:
        return {
            "issues": [asdict(i) for i in self.issues],
            "delivery_verified": self.delivery_verified,
        }

    @classmethod
    def from_summary(cls, summary: Mapping[str, Any]) -> Checks:
        return cls(
            [Issue(**row) for row in summary["issues"]],
            summary["delivery_verified"] is True,
        )

    def append_to(self, evidence: dict[str, Any]) -> None:
        evidence["checks"]["issues"].extend(asdict(i) for i in self.issues)


def pack_evidence(
    checks: Checks, *, sources: DocumentSources, provider: str
) -> dict[str, Any]:
    from ...models.schema import EXTRACTION_REVISION

    digests = {key: resource.sha256 for key, resource in sources.resources.items()}
    primary = sources.resources.get("primary")
    return {
        "source_digest": _source_digest(digests),
        "resource_digests": digests,
        "provider": provider,
        "route": sources.route,
        "representation": primary.kind if primary else None,
        "revision": EXTRACTION_REVISION,
        "checks": {"issues": [asdict(i) for i in checks.issues]},
    }


class Fidelity(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    scope: Scope
    status: Literal["passed", "degraded", "not_applicable"]
    source_issue_codes: tuple[str, ...]
    delivery_issue_codes: tuple[str, ...]
    issue_codes: tuple[str, ...]
    snapshot_status: SnapshotStatus

    @model_validator(mode="after")
    def consistent(self) -> Fidelity:
        codes = tuple(sorted(set(self.source_issue_codes + self.delivery_issue_codes)))
        if codes != self.issue_codes:
            raise ValueError("Inconsistent fidelity issues")
        if self.scope == "not_applicable":
            if self.status != "not_applicable" or codes:
                raise ValueError("Unexpected fidelity evidence")
        elif self.status != ("degraded" if codes else "passed"):
            raise ValueError("Contradictory fidelity status")
        elif (self.snapshot_status in {"partial", "unavailable"}) != (
            "requested_snapshot_unavailable" in codes
        ):
            raise ValueError("Snapshot evidence does not match request")
        return self


def check_source_binding(
    checks: Checks, evidence: Mapping[str, Any], scope: Scope
) -> None:
    from ...models.schema import EXTRACTION_REVISION
    from ...provider_catalog import provider_route

    digests = evidence.get("resource_digests")
    if not digests or not digests.get("primary") or not evidence.get("source_digest"):
        checks.issue("source", "source_evidence_missing", "primary", "source_digest")
    elif evidence["source_digest"] != _source_digest(digests):
        checks.issue(
            "source", "fidelity_evidence_incompatible", "primary", "source_digest"
        )
    if not evidence:
        return
    provider, route = evidence.get("provider"), evidence.get("route")
    if scope == "fulltext":
        spec = provider_route(provider, route)
        if not evidence.get("representation"):
            checks.issue(
                "source",
                "source_evidence_missing",
                "primary",
                "source_evidence.representation",
            )
        valid = (
            spec
            and spec.kind in {"xml", "html"}
            and spec.kind == evidence.get("representation")
        )
    else:
        valid = bool(provider and route)
    if not valid or evidence.get("revision") != EXTRACTION_REVISION:
        checks.issue("source", "fidelity_evidence_incompatible", "primary", "route")
    if not isinstance(evidence.get("checks", {}).get("issues"), list):
        checks.issue("source", "source_evidence_missing", "primary", "checks")
    if "templates" in evidence or "checked" in evidence.get("checks", {}):
        checks.issue("source", "fidelity_evidence_incompatible", "primary", "checks")


def summarize_evidence(
    evidence: Mapping[str, Any],
    *,
    scope: Scope,
    delivery_checks: Checks | None,
    snapshot_status: SnapshotStatus,
    acquisition: AcquisitionProvenance | None = None,
) -> Fidelity:
    source: set[str] = set()
    delivery: set[str] = set()
    if scope != "not_applicable":
        binding = Checks()
        check_source_binding(binding, evidence, scope)
        if (
            scope == "fulltext"
            and acquisition
            and evidence
            and any(
                evidence.get(key) != getattr(acquisition, key)
                for key in ("provider", "route", "representation")
            )
        ):
            source.add("fidelity_evidence_incompatible")
        source.update(i.code for i in binding.issues)
        source.update(i["code"] for i in evidence.get("checks", {}).get("issues", ()))
        if delivery_checks:
            delivery.update(i.code for i in delivery_checks.issues)
        if not delivery_checks or not delivery_checks.delivery_verified:
            delivery.update(("delivery_not_verified", "projection_not_verified"))
        if snapshot_status in {"partial", "unavailable"}:
            delivery.add("requested_snapshot_unavailable")
    codes = tuple(sorted(source | delivery))
    return Fidelity(
        scope=scope,
        status="not_applicable"
        if scope == "not_applicable"
        else "degraded"
        if codes
        else "passed",
        source_issue_codes=tuple(sorted(source)),
        delivery_issue_codes=tuple(sorted(delivery)),
        issue_codes=codes,
        snapshot_status=snapshot_status,
    )


def assess_fidelity(
    envelope: FetchEnvelope | None,
    *,
    target: str,
    delivery_checks: Checks | None,
    snapshot_status: SnapshotStatus,
) -> Fidelity:
    from ...acquisition import is_pdf_article

    scope: Scope = "not_applicable"
    if target == "supplementary":
        scope = "supplementary"
    elif (
        envelope
        and envelope.article
        and envelope.quality.has_fulltext
        and not is_pdf_article(envelope.article)
    ):
        scope = "fulltext"
    return summarize_evidence(
        source_evidence(envelope) if envelope else {},
        scope=scope,
        acquisition=envelope.acquisition if envelope else None,
        delivery_checks=delivery_checks,
        snapshot_status=snapshot_status,
    )

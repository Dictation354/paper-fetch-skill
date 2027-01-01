"""Evaluate."""

from __future__ import annotations

from collections.abc import Collection
from typing import Literal

from ...models.schema import (
    AssetProfile,
    FetchEnvelope,
    Quality,
)
from ...provider_catalog import (
    accepts_attached_supplementary,
)
from ...reason_codes import (
    ERROR,
)
from ...utils import normalize_text
from .assets import REQUEST_ASSET_CODES, _asset_facet, _collect_asset_summary
from .content import _content_facet, _fetch_facet, _output_facet
from .fidelity import Checks, Fidelity, SnapshotStatus, assess_fidelity
from .identity import _identity_facet
from .models import (
    FETCH_ACCEPTANCE_SCHEMA_VERSION,
    AcceptanceOutputKind,
    AssetAcceptanceFacet,
    AssetAcceptanceStatus,
    AssetAcceptanceSummary,
    ContentAcceptanceFacet,
    ContentAcceptanceStatus,
    FetchAcceptanceFacet,
    FetchAcceptanceReport,
    FetchAcceptanceStatus,
    IdentityAcceptanceFacet,
    IdentityAcceptanceStatus,
    OutputAcceptanceFacet,
    OutputAcceptanceStatus,
    OverallAcceptanceStatus,
    ProvenanceAcceptanceFacet,
    ProvenanceAcceptanceStatus,
)
from .provenance import _provenance_facet
from .supplementary import _evaluate_supplementary_acceptance, _summarize_supplementary


def _overall_status(
    *,
    fidelity: Fidelity,
    identity: IdentityAcceptanceFacet,
    fetch: FetchAcceptanceFacet,
    content: ContentAcceptanceFacet,
    asset: AssetAcceptanceFacet,
    output: OutputAcceptanceFacet,
    provenance: ProvenanceAcceptanceFacet,
) -> OverallAcceptanceStatus:
    if fetch.status == FetchAcceptanceStatus.ACTION_REQUIRED:
        return OverallAcceptanceStatus.ACTION_REQUIRED
    if fetch.status == FetchAcceptanceStatus.FAILED:
        return OverallAcceptanceStatus.FAILED
    if identity.status in {
        IdentityAcceptanceStatus.AMBIGUOUS,
        IdentityAcceptanceStatus.MISMATCH,
        IdentityAcceptanceStatus.UNAVAILABLE,
    }:
        return OverallAcceptanceStatus.ACTION_REQUIRED
    if content.status == ContentAcceptanceStatus.UNAVAILABLE or output.status in {
        OutputAcceptanceStatus.PARTIAL,
        OutputAcceptanceStatus.MISSING,
    }:
        return OverallAcceptanceStatus.FAILED
    if content.status in {
        ContentAcceptanceStatus.ABSTRACT_ONLY,
        ContentAcceptanceStatus.METADATA_ONLY,
    }:
        return OverallAcceptanceStatus.LIMITED
    if (
        asset.status
        in {
            AssetAcceptanceStatus.DEGRADED,
            AssetAcceptanceStatus.FAILED,
            AssetAcceptanceStatus.UNKNOWN,
            AssetAcceptanceStatus.UNAVAILABLE,
        }
        or fidelity.status == "degraded"
        or provenance.status != ProvenanceAcceptanceStatus.COMPLETE
        or provenance.fallback_codes
        or provenance.warning_codes
        or provenance.failure_codes
    ):
        return OverallAcceptanceStatus.DEGRADED
    return OverallAcceptanceStatus.COMPLETE


def reassess_body_requirements(
    report: FetchAcceptanceReport, *, require_local: bool, require_full_size: bool
) -> FetchAcceptanceReport:
    """Apply current constraints to retained counts without losing extraction warnings."""
    asset = _asset_facet(
        report.asset,
        fetch_ok=report.fetch.status == FetchAcceptanceStatus.OK,
        require_local_body_assets=require_local,
        require_full_size_body_assets=require_full_size,
        materials=report.asset.supplementary,
    )
    warnings = set(report.provenance.warning_codes) - REQUEST_ASSET_CODES
    warnings.update(asset.issue_codes)
    provenance = report.provenance.model_copy(
        update={"warning_codes": tuple(sorted(warnings))}
    )
    overall = _overall_status(
        fidelity=report.fidelity,
        identity=report.identity,
        fetch=report.fetch,
        content=report.content,
        asset=asset,
        output=report.output,
        provenance=provenance,
    )
    return report.model_copy(
        update={"asset": asset, "provenance": provenance, "overall": overall}
    )


def evaluate_fetch_acceptance(
    envelope: FetchEnvelope | None,
    *,
    asset_profile: AssetProfile,
    target: Literal["paper", "supplementary"] = "paper",
    requested_outputs: Collection[AcceptanceOutputKind | str] | None = None,
    asset_summary: AssetAcceptanceSummary | None = None,
    failure_code: str | None = None,
    identity_status: IdentityAcceptanceStatus | None = None,
    candidate_count: int = 0,
    doi: str | None = None,
    expected_doi: str | None = None,
    require_local_body_assets: bool = False,
    require_full_size_body_assets: bool = False,
    title: str | None = None,
    source: str | None = None,
    canonical_landing_url: str | None = None,
    canonical_landing_verified: bool = False,
    canonical_landing_unique: bool = False,
    supplementary_operation: Literal["index", "download"] | None = None,
    delivery_checks: Checks | None = None,
    snapshot_status: SnapshotStatus = "not_requested",
) -> FetchAcceptanceReport:
    """Collect local file facts and evaluate the request without network access."""

    if candidate_count < 0:
        raise ValueError("candidate_count must not be negative")
    normalized_failure = normalize_text(failure_code).lower() or None
    if envelope is not None and normalized_failure is not None:
        raise ValueError("failure_code cannot be combined with a completed envelope")
    effective_failure = normalized_failure or (ERROR if envelope is None else None)
    target = envelope.target if envelope is not None else target
    fidelity = assess_fidelity(
        envelope,
        target=target,
        delivery_checks=delivery_checks,
        snapshot_status=snapshot_status,
    )
    if target == "supplementary":
        if envelope is not None:
            return _evaluate_supplementary_acceptance(
                envelope,
                expected_doi=expected_doi,
                fidelity=fidelity,
                requested_outputs=requested_outputs,
                materials=_summarize_supplementary(
                    envelope.supplementary, supplementary_operation, envelope=envelope
                ),
            )
        supplementary_operation = supplementary_operation or (
            "index" if asset_profile == "none" else "download"
        )
        asset_profile = "all"
        require_local_body_assets = require_full_size_body_assets = False
        if requested_outputs is not None:
            requested_outputs = [
                item for item in requested_outputs if item != "article"
            ]
    quality = envelope.quality if envelope is not None else Quality()
    trace = list(envelope.trace) if envelope is not None else []
    resolved_source = (
        normalize_text(source or (envelope.source if envelope is not None else None))
        or None
    )

    summary = _collect_asset_summary(
        envelope,
        profile=asset_profile,
        explicit_summary=asset_summary,
        supplementary_operation=supplementary_operation,
    )
    # Only a checked inventory distinguishes zero required binaries from a
    # provider returning no candidates. A structured table needs no download.
    if (
        asset_summary is None
        and summary.requested
        and summary.audited
        and summary.expected is None
        and summary.discovered == 0
        and not any(summary.media_obligations.values())
        and fidelity.scope == "fulltext"
        and fidelity.status == "passed"
        and envelope is not None
        and envelope.article is not None
        and envelope.article.object_registry is not None
        and envelope.article.object_registry.discovery_complete
    ):
        summary = summary.model_copy(update={"expected": 0})
    materials = None
    if target == "supplementary" or (
        envelope is not None
        and envelope.supplementary is not None
        and asset_profile == "all"
        and accepts_attached_supplementary(resolved_source)
    ):
        materials = _summarize_supplementary(
            envelope.supplementary if envelope is not None else None,
            supplementary_operation,
            envelope=envelope,
        )

    identity = _identity_facet(
        envelope,
        identity_status=identity_status,
        failure_code=effective_failure,
        candidate_count=candidate_count,
        doi=doi,
        expected_doi=expected_doi,
        title=title,
        canonical_landing_url=canonical_landing_url,
        canonical_landing_verified=canonical_landing_verified,
        canonical_landing_unique=canonical_landing_unique,
    )
    fetch = _fetch_facet(envelope, effective_failure)
    content = (
        ContentAcceptanceFacet(
            status=ContentAcceptanceStatus.UNAVAILABLE,
            requested=False,
            has_fulltext=False,
            has_abstract=False,
        )
        if target == "supplementary"
        else _content_facet(envelope, quality)
    )
    asset = _asset_facet(
        summary,
        fetch_ok=fetch.status == FetchAcceptanceStatus.OK,
        require_local_body_assets=require_local_body_assets,
        require_full_size_body_assets=require_full_size_body_assets,
        materials=materials,
    )
    output = _output_facet(envelope, requested_outputs)
    provenance = _provenance_facet(
        source=resolved_source,
        acquisition=envelope.acquisition if envelope is not None else None,
        trace=trace,
        quality=quality,
        identity=identity,
        asset=asset,
        content=content,
        failure_code=effective_failure,
    )
    overall = _overall_status(
        fidelity=fidelity,
        identity=identity,
        fetch=fetch,
        content=content,
        asset=asset,
        output=output,
        provenance=provenance,
    )
    return FetchAcceptanceReport(
        fidelity=fidelity,
        schema_version=FETCH_ACCEPTANCE_SCHEMA_VERSION,
        overall=overall,
        target=target,
        identity=identity,
        fetch=fetch,
        content=content,
        asset=asset,
        output=output,
        provenance=provenance,
    )

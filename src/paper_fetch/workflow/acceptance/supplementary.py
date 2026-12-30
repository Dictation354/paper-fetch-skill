"""Supplementary."""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path
from stat import S_ISREG
from typing import Literal

from ...models.schema import (
    FetchEnvelope,
    SupplementaryResult,
)
from .identity import _identity_facet
from .models import (
    FETCH_ACCEPTANCE_SCHEMA_VERSION,
    AcceptanceOutputKind,
    AssetAcceptanceFacet,
    AssetAcceptanceStatus,
    BodyAssetCounts,
    ContentAcceptanceFacet,
    ContentAcceptanceStatus,
    FetchAcceptanceFacet,
    FetchAcceptanceReport,
    FetchAcceptanceStatus,
    IdentityAcceptanceStatus,
    OutputAcceptanceFacet,
    OutputAcceptanceStatus,
    OverallAcceptanceStatus,
    ProvenanceAcceptanceFacet,
    ProvenanceAcceptanceStatus,
    SupplementaryAcceptance,
)
from .provenance import _normalized_codes


def _local_material(asset):
    path = asset.get("path")
    if not path:
        return False
    try:
        info = Path(path).stat()
        return (
            S_ISREG(info.st_mode)
            and info.st_size > 0
            and asset.get("downloaded_bytes", info.st_size) == info.st_size
        )
    except OSError:
        return False


def _summarize_supplementary(
    result: SupplementaryResult | None,
    operation: Literal["index", "download"] | None,
    *,
    attached: bool = False,
    envelope: FetchEnvelope | None = None,
) -> SupplementaryAcceptance:
    if result is None:
        result = SupplementaryResult()
    local = sum(
        _local_material(asset) if attached else bool(asset.get("path"))
        for asset in result.assets
    )
    suspected = 0
    operation = operation or result.operation or "download"
    if envelope and operation == "download":
        from ...models.objects import audit_objects
        from ...targeted_assets import context_from_envelope

        rows, audit = audit_objects(envelope, context_from_envelope(envelope), "all")
        for row in rows:
            if "material_order" not in row or not row.get("path"):
                continue
            d = audit[row["object_id"]]
            if (
                d.kind in {"figure", "table"}
                or (d.real_mime or "").startswith("image/")
            ) and (
                d.status in {"placeholder_suspected", "failed"}
                or row.get("binding_status") in {"rejected", "ambiguous"}
            ):
                suspected += 1
    return SupplementaryAcceptance(
        placeholder_suspected=suspected,
        operation=operation or result.operation or "download",
        discovery_status=result.discovery_status
        or (
            ("complete" if result.assets else "empty")
            if result.discovery_complete
            else "incomplete"
        ),
        discovery_complete=result.discovery_complete,
        identity_verified=result.identity_verified,
        discovered=len(result.assets),
        local=local,
        failed=len(result.asset_failures),
        not_archived=len(result.assets) - local,
    )


def _evaluate_supplementary_acceptance(
    envelope: FetchEnvelope,
    *,
    expected_doi: str | None,
    requested_outputs: Collection[AcceptanceOutputKind | str] | None,
    materials: SupplementaryAcceptance,
) -> FetchAcceptanceReport:
    result = envelope.supplementary
    assert result is not None
    local, failed, unarchived = (
        materials.local,
        materials.failed,
        materials.not_archived,
    )
    codes = tuple(
        dict.fromkeys(
            str(item.get("reason") or "asset_download_failure")
            for item in [*result.asset_failures, *result.discovery_failures]
        )
    )
    identity = _identity_facet(
        envelope,
        identity_status=(
            None if result.identity_verified else IdentityAcceptanceStatus.UNAVAILABLE
        ),
        failure_code=None,
        candidate_count=0,
        doi=envelope.doi,
        expected_doi=expected_doi,
        title=None,
        canonical_landing_url=result.source_urls[0] if result.source_urls else None,
        canonical_landing_verified=result.identity_verified,
        canonical_landing_unique=True,
    )
    status = result.status
    completed = status in {"complete", "degraded"}
    satisfied = materials.satisfies(allow_empty=False)
    asset_status = (
        AssetAcceptanceStatus.NOT_APPLICABLE
        if status == "no_result"
        else AssetAcceptanceStatus.COMPLETE
        if satisfied
        else AssetAcceptanceStatus.DEGRADED
        if completed
        else AssetAcceptanceStatus.FAILED
    )
    from ...models.objects import object_totals

    assets = AssetAcceptanceFacet(
        **object_totals(
            envelope, "all" if materials.operation == "download" else "none"
        ),
        placeholder_suspected=materials.placeholder_suspected,
        requested=True,
        profile="all",
        audited=result.discovery_complete,
        discovery_status=result.discovery_status,
        supplementary=materials,
        body_assets=BodyAssetCounts(),
        expected=len(result.assets) if result.discovery_complete else None,
        discovered=len(result.assets),
        attempted=min(len(result.assets), local + failed),
        local=local,
        failed=failed,
        not_archived=unarchived,
        remote_only_count=unarchived,
        failure_codes=codes,
        issue_codes=_normalized_codes(
            [
                *codes,
                "asset_placeholder_suspected"
                if materials.placeholder_suspected
                else None,
                "asset_not_archived" if unarchived else None,
            ]
        ),
        status=asset_status,
    )
    requested = tuple(
        AcceptanceOutputKind(item)
        for item in sorted(set(requested_outputs or ()))
        if item != "article"
    )
    available = tuple(
        item
        for item in requested
        if (item == AcceptanceOutputKind.MARKDOWN and envelope.markdown is not None)
        or (item == AcceptanceOutputKind.METADATA and envelope.metadata is not None)
    )
    missing = tuple(item for item in requested if item not in available)
    provenance_complete = bool(
        result.source_urls
        and envelope.acquisition
        and envelope.trace
        and envelope.acquisition.provider == envelope.source
        and envelope.acquisition.route in {"supplementary", "source_assets"}
        and envelope.acquisition.representation in {"html", "xml"}
    )
    overall = (
        OverallAcceptanceStatus.ACTION_REQUIRED
        if identity.status != IdentityAcceptanceStatus.RESOLVED
        else OverallAcceptanceStatus.FAILED
        if not completed or missing
        else OverallAcceptanceStatus.COMPLETE
        if satisfied and provenance_complete
        else OverallAcceptanceStatus.DEGRADED
    )
    return FetchAcceptanceReport(
        schema_version=FETCH_ACCEPTANCE_SCHEMA_VERSION,
        target="supplementary",
        overall=overall,
        identity=identity,
        fetch=FetchAcceptanceFacet(
            status=(
                FetchAcceptanceStatus.OK if completed else FetchAcceptanceStatus.FAILED
            ),
            code=None if completed else status,
        ),
        content=ContentAcceptanceFacet(
            status=ContentAcceptanceStatus.UNAVAILABLE,
            requested=False,
            has_fulltext=False,
            has_abstract=False,
        ),
        asset=assets,
        output=OutputAcceptanceFacet(
            status=(
                OutputAcceptanceStatus.COMPLETE
                if not missing
                else OutputAcceptanceStatus.MISSING
            ),
        ),
        provenance=ProvenanceAcceptanceFacet(
            status=(
                ProvenanceAcceptanceStatus.COMPLETE
                if provenance_complete
                else ProvenanceAcceptanceStatus.PARTIAL
            ),
            source=envelope.source,
            acquisition=envelope.acquisition,
            warning_codes=assets.issue_codes,
            failure_codes=codes,
        ),
    )

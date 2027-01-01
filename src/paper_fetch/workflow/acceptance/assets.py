"""Assets."""

from __future__ import annotations

from typing import Any, Literal

from ...models.schema import (
    AssetProfile,
    AssetQualitySummary,
    FetchEnvelope,
)
from ...quality.assets import (
    article_assets_for_audit,
    build_asset_quality_summary,
    is_full_size,
)
from ...utils import normalize_text
from .models import (
    AssetAcceptanceFacet,
    AssetAcceptanceStatus,
    AssetAcceptanceSummary,
    BodyAssetCounts,
    SupplementaryAcceptance,
)
from .provenance import _normalized_codes

_BODY_ASSET_KINDS: tuple[Literal["figure", "formula", "table"], ...] = (
    "figure",
    "formula",
    "table",
)


def _audited_body_counts(q_summary: AssetQualitySummary) -> BodyAssetCounts:
    if q_summary.diagnostics:
        body_diagnostics = [
            item
            for item in q_summary.diagnostics
            if item.kind in _BODY_ASSET_KINDS
            and item.region not in {"supplementary", "pdf"}
            and item.status != "not_requested"
            # Inline semantic tables/formulas/figures without a separate binary
            # payload are not strict-local file obligations.
            and not (
                not item.path and not item.download_tier and item.status == "available"
            )
        ]
        local = [
            item
            for item in body_diagnostics
            if item.path and item.status == "available"
        ]
        preview = sum(
            normalize_text(item.download_tier).lower() == "preview" for item in local
        )
        return BodyAssetCounts(
            discovered=len(body_diagnostics),
            attempted=len(body_diagnostics),
            local=len(local),
            full_size=sum(is_full_size(item.download_tier) for item in local),
            preview=preview,
            failed=sum(item.status == "failed" for item in body_diagnostics),
            not_archived=sum(
                item.status == "not_archived" for item in body_diagnostics
            ),
            remote_only_count=sum(
                item.status == "not_archived" or item.failure_code == "missing_path"
                for item in body_diagnostics
            ),
        )

    kinds = [q_summary.by_kind[kind] for kind in _BODY_ASSET_KINDS]
    discovered = sum(kind.requested for kind in kinds)
    full_size = sum(kind.full_size for kind in kinds)
    preview = sum(kind.preview for kind in kinds)
    failed = sum(kind.failed for kind in kinds)
    not_archived = sum(kind.not_archived for kind in kinds)
    return BodyAssetCounts(
        discovered=discovered,
        attempted=min(discovered, full_size + preview + failed + not_archived),
        local=full_size + preview,
        full_size=full_size,
        preview=preview,
        failed=failed,
        not_archived=not_archived,
        remote_only_count=not_archived,
    )


def _collect_asset_summary(
    envelope: FetchEnvelope | None,
    *,
    profile: AssetProfile,
    explicit_summary: AssetAcceptanceSummary | None,
    supplementary_operation: Literal["index", "download"] | None = None,
) -> AssetAcceptanceSummary:
    if explicit_summary is not None:
        requested = profile != "none" and explicit_summary.requested
        updates: dict[str, Any] = {"profile": profile, "requested": requested}
        if not requested:
            updates.update(
                accepted_preview=0,
                fallback_preview=0,
                failed=0,
                placeholder_suspected=0,
                not_archived=0,
                failure_codes=(),
                issue_codes=(),
            )
        return explicit_summary.model_copy(update=updates)
    if envelope is None:
        return AssetAcceptanceSummary(requested=profile != "none", profile=profile)

    from ...models.objects import object_totals

    quality = envelope.quality
    audit = quality.asset_summary
    audited = audit.audited and audit.profile == profile
    if not audited:
        audit = build_asset_quality_summary(
            article_assets_for_audit(envelope.article, profile)
            if envelope.article is not None
            else (),
            asset_failures=quality.asset_failures,
            asset_profile=profile,
            archive_enabled=bool(quality.asset_failures),
        )
    # The article summary predates attached downloads. Check the combined
    # inventory before counting a local image towards strict requirements.
    if profile != "none" and envelope.article:
        from ...extraction.html.assets import filter_assets_for_profile
        from ...models.objects import bound_assets
        from ...targeted_assets import context_from_envelope

        # Rechecking a preview must not expand a body-only file request to
        # every discovered supplement. Keep missing in-scope files in rows.
        rows = filter_assets_for_profile(
            bound_assets(envelope, context_from_envelope(envelope)),
            asset_profile=profile,
        )
        if any(
            row.get("path")
            and (
                row.get("binding_status") == "rejected"
                or row.get("binding_status") == "ambiguous"
                and row.get("download_tier")
                or row.get("download_tier") == "unknown"
                or row.get("section") == "supplementary"
                and profile == "all"
                or row.get("download_tier") == "preview"
                and row.get("binding_status") == "verified"
            )
            for row in rows
        ):
            audit = build_asset_quality_summary(
                rows,
                asset_failures=quality.asset_failures,
                asset_profile=profile,
                archive_enabled=True,
            )
    issues = list(audit.issue_codes)
    if not audited and audit.requested and audit.remote_only_count:
        issues.append("asset_remote_only")
    return AssetAcceptanceSummary.model_validate(
        {
            **vars(audit),
            # An index request still discovers media and keeps the selected
            # profile and strict body checks. No binary must be archived.
            **object_totals(
                envelope, "none" if supplementary_operation == "index" else profile
            ),
            "audited": audited,
            "observations": ["tier_unknown"]
            if any(
                d.download_tier == "unknown" and d.status == "available"
                for d in audit.diagnostics
            )
            else [],
            "body_assets": _audited_body_counts(audit),
            "failure_codes": _normalized_codes(audit.failure_codes),
            "issue_codes": _normalized_codes(issues),
        }
    )


REQUEST_ASSET_CODES = frozenset(
    {"local_body_assets_required", "full_size_body_assets_required"}
)


def _asset_facet(
    summary: AssetAcceptanceSummary,
    *,
    fetch_ok: bool,
    require_local_body_assets: bool,
    require_full_size_body_assets: bool,
    materials: SupplementaryAcceptance | None,
) -> AssetAcceptanceFacet:
    require_local = require_local_body_assets or require_full_size_body_assets
    applicable = summary.profile in {"body", "all"} and summary.requested
    local_satisfied = (
        not applicable or not require_local or summary.body_assets.all_local
    )
    full_size_satisfied = (
        not applicable
        or not require_full_size_body_assets
        or summary.body_assets.all_full_size
    )
    attempted = min(
        summary.discovered,
        summary.attempted or (summary.local + summary.failed + summary.not_archived),
    )
    issue_codes = [
        code for code in summary.issue_codes if code not in REQUEST_ASSET_CODES
    ]
    if summary.requested and not issue_codes:
        if summary.failed:
            issue_codes.append("asset_download_failure")
        if summary.fallback_preview:
            issue_codes.append("asset_fidelity_degraded")
        if summary.placeholder_suspected:
            issue_codes.append("asset_placeholder_suspected")
        if summary.remote_only_count and not summary.audited:
            issue_codes.append("asset_remote_only")
    if materials and materials.placeholder_suspected:
        issue_codes.append("asset_placeholder_suspected")
    if not local_satisfied:
        issue_codes.append("local_body_assets_required")
    if not full_size_satisfied:
        issue_codes.append("full_size_body_assets_required")
    if not summary.requested:
        status = AssetAcceptanceStatus.NOT_REQUESTED
    elif not fetch_ok:
        status = AssetAcceptanceStatus.UNAVAILABLE
    elif materials is not None and not materials.satisfies(allow_empty=True):
        status = AssetAcceptanceStatus.DEGRADED
    elif summary.audited and summary.expected == 0:
        status = AssetAcceptanceStatus.NOT_APPLICABLE
    elif summary.discovered == 0:
        status = AssetAcceptanceStatus.UNKNOWN
    elif not local_satisfied or not full_size_satisfied:
        status = AssetAcceptanceStatus.DEGRADED
    elif summary.failed and summary.local == 0:
        status = AssetAcceptanceStatus.FAILED
    elif issue_codes:
        status = AssetAcceptanceStatus.DEGRADED
    else:
        status = AssetAcceptanceStatus.COMPLETE
    return AssetAcceptanceFacet.model_validate(
        {
            **summary.model_dump(),
            "attempted": attempted,
            "require_local_body_assets": require_local,
            "require_full_size_body_assets": require_full_size_body_assets,
            "local_body_assets_satisfied": local_satisfied,
            "full_size_body_assets_satisfied": full_size_satisfied,
            "issue_codes": tuple(dict.fromkeys(issue_codes)),
            "supplementary": materials or summary.supplementary,
            "status": status,
        }
    )

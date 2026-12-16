"""Assets."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from ...models.schema import (
    Asset,
    AssetProfile,
    AssetQualitySummary,
    FetchEnvelope,
    Quality,
)
from ...quality.assets import (
    asset_has_remote_link,
    build_asset_quality_summary,
    logical_asset_kind,
)
from ...utils import normalize_text
from .models import (
    AssetAcceptanceFacet,
    AssetAcceptanceStatus,
    AssetAcceptanceSummary,
    BodyAssetCounts,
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
            if item.path and item.status not in {"failed", "not_archived"}
        ]
        preview = sum(
            normalize_text(item.download_tier).lower() == "preview" for item in local
        )
        return BodyAssetCounts(
            discovered=len(body_diagnostics),
            attempted=len(body_diagnostics),
            local=len(local),
            full_size=len(local) - preview,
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


def _unaudited_body_counts(
    assets: Sequence[Asset], failures: Sequence[Mapping[str, Any]]
) -> BodyAssetCounts:
    body_assets = [
        asset for asset in assets if logical_asset_kind(asset) in _BODY_ASSET_KINDS
    ]
    local = [asset for asset in body_assets if normalize_text(asset.path)]
    preview = sum(
        normalize_text(asset.download_tier).lower() == "preview" for asset in local
    )
    failed = sum(logical_asset_kind(item) in _BODY_ASSET_KINDS for item in failures)
    remote_only = sum(
        not normalize_text(asset.path) and asset_has_remote_link(asset)
        for asset in body_assets
    )
    discovered = len(body_assets) + failed
    return BodyAssetCounts(
        discovered=discovered,
        attempted=min(discovered, len(local) + failed + remote_only),
        local=len(local),
        full_size=len(local) - preview,
        preview=preview,
        failed=failed,
        not_archived=remote_only,
        remote_only_count=remote_only,
    )


def _evaluate_asset_summary(
    envelope: FetchEnvelope | None,
    *,
    profile: AssetProfile,
    quality: Quality,
    explicit_summary: AssetAcceptanceSummary | None,
    require_local_body_assets: bool,
    require_full_size_body_assets: bool,
) -> AssetAcceptanceSummary:
    if explicit_summary is not None:
        requested = False if profile == "none" else explicit_summary.requested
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
        summary = explicit_summary.model_copy(update=updates)
        all_local = summary.discovered == 0 or (
            summary.local >= summary.discovered
            and summary.failed == 0
            and summary.not_archived == 0
            and summary.remote_only_count == 0
        )
        all_full_size = (
            all_local
            and summary.preview == 0
            and (summary.discovered == 0 or summary.full_size >= summary.discovered)
        )
    elif envelope is None:
        summary = AssetAcceptanceSummary(
            requested=profile != "none",
            profile=profile,
        )
        all_local = True
        all_full_size = True
    else:
        q_summary = quality.asset_summary
        if q_summary.audited and q_summary.profile == profile:
            audited = True
            body_counts = _audited_body_counts(q_summary)
        else:
            audited = False
            assets = envelope.article.assets if envelope.article is not None else ()
            failures = quality.asset_failures if profile != "none" else ()
            q_summary = build_asset_quality_summary(
                assets,
                asset_failures=failures,
                asset_profile=profile,
                archive_enabled=bool(failures),
            )
            body_counts = _unaudited_body_counts(assets, failures)
        all_local = body_counts.all_local
        all_full_size = body_counts.all_full_size

        issue_codes = list(q_summary.issue_codes)
        if not audited and profile != "none" and q_summary.remote_only_count:
            issue_codes.append("asset_remote_only")
        summary = AssetAcceptanceSummary(
            requested=q_summary.requested,
            profile=profile,
            audited=audited,
            expected=q_summary.expected,
            discovered=q_summary.discovered,
            attempted=min(
                q_summary.discovered,
                q_summary.attempted
                or (q_summary.local + q_summary.failed + q_summary.not_archived),
            ),
            local=q_summary.local,
            full_size=q_summary.full_size,
            accepted_preview=q_summary.accepted_preview,
            fallback_preview=q_summary.fallback_preview,
            failed=q_summary.failed,
            placeholder_suspected=q_summary.placeholder_suspected,
            not_archived=q_summary.not_archived,
            remote_link_count=q_summary.remote_link_count,
            remote_only_count=q_summary.remote_only_count,
            body_assets=body_counts,
            failure_codes=_normalized_codes(q_summary.failure_codes),
            issue_codes=_normalized_codes(issue_codes),
        )

    require_full_size = bool(require_full_size_body_assets)
    require_local = bool(require_local_body_assets or require_full_size)
    applicable = summary.profile in {"body", "all"} and summary.requested
    local_satisfied = not applicable or not require_local or all_local
    full_size_satisfied = not applicable or not require_full_size or all_full_size
    final_issues = list(summary.issue_codes)
    if not local_satisfied:
        final_issues.append("local_body_assets_required")
    if not full_size_satisfied:
        final_issues.append("full_size_body_assets_required")
    return summary.model_copy(
        update={
            "require_local_body_assets": require_local,
            "require_full_size_body_assets": require_full_size,
            "local_body_assets_satisfied": local_satisfied,
            "full_size_body_assets_satisfied": full_size_satisfied,
            "issue_codes": tuple(dict.fromkeys(final_issues)),
        }
    )


def _asset_facet(
    summary: AssetAcceptanceSummary, *, fetch_ok: bool
) -> AssetAcceptanceFacet:
    attempted = summary.attempted or min(
        summary.discovered,
        summary.local + summary.failed + summary.not_archived,
    )
    issue_codes = list(summary.issue_codes)
    if summary.requested and not issue_codes:
        if summary.failed:
            issue_codes.append("asset_download_failure")
        if summary.fallback_preview:
            issue_codes.append("asset_fidelity_degraded")
        if summary.placeholder_suspected:
            issue_codes.append("asset_placeholder_suspected")
        if summary.remote_only_count and not summary.audited:
            issue_codes.append("asset_remote_only")
    normalized_summary = summary.model_copy(
        update={
            "attempted": attempted,
            "issue_codes": tuple(dict.fromkeys(issue_codes)),
        }
    )
    if not normalized_summary.requested:
        status = AssetAcceptanceStatus.NOT_REQUESTED
    elif not fetch_ok:
        status = AssetAcceptanceStatus.UNAVAILABLE
    elif normalized_summary.audited and normalized_summary.expected == 0:
        status = AssetAcceptanceStatus.NOT_APPLICABLE
    elif normalized_summary.discovered == 0:
        status = AssetAcceptanceStatus.UNKNOWN
    elif (
        normalized_summary.require_local_body_assets
        and not normalized_summary.local_body_assets_satisfied
    ) or (
        normalized_summary.require_full_size_body_assets
        and not normalized_summary.full_size_body_assets_satisfied
    ):
        status = AssetAcceptanceStatus.DEGRADED
    elif normalized_summary.failed and normalized_summary.local == 0:
        status = AssetAcceptanceStatus.FAILED
    elif normalized_summary.issue_codes:
        status = AssetAcceptanceStatus.DEGRADED
    else:
        status = AssetAcceptanceStatus.COMPLETE
    return AssetAcceptanceFacet(
        **normalized_summary.model_dump(),
        status=status,
    )

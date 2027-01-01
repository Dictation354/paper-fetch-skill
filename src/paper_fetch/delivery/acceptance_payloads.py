"""Shared compact acceptance projections for fetch responses."""

from __future__ import annotations

from typing import Any

from ..workflow.acceptance import FetchAcceptanceReport

__all__ = ["compact_acceptance_payload"]


def compact_acceptance_payload(
    report: FetchAcceptanceReport,
) -> dict[str, Any]:
    """Project the canonical report into the CLI receipt v3 contract."""

    asset = report.asset
    return {
        **(
            {"target": report.target, "content_requested": report.content.requested}
            if report.target != "paper"
            else {}
        ),
        "overall": report.overall.value,
        "fidelity": report.fidelity.model_dump(
            mode="json",
            include={"status", "scope", "issue_codes", "snapshot_status"},
        ),
        "identity": report.identity.status.value,
        "fetch": report.fetch.status.value,
        "content": report.content.status.value,
        "asset": report.asset.status.value,
        "output": report.output.status.value,
        "provenance": report.provenance.status.value,
        "has_fulltext": report.content.has_fulltext,
        "has_abstract": report.content.has_abstract,
        "formula_fallback_count": report.content.semantic_losses.formula_fallback_count,
        "formula_missing_count": report.content.semantic_losses.formula_missing_count,
        **(
            {"formula_summary": report.content.formula_summary.model_dump()}
            if report.content.formula_summary is not None
            else {}
        ),
        "token_estimate": report.content.token_estimate,
        "asset_summary": (
            {
                "requested": True,
                "object_counts": asset.object_counts,
                "media_obligations": asset.media_obligations,
                "media_files": asset.media_files,
                "pdf_exports": asset.pdf_exports,
                "observations": list(asset.observations),
                "placeholder_suspected": asset.placeholder_suspected,
                "profile": asset.profile,
                **(
                    {"discovery_status": asset.discovery_status}
                    if asset.discovery_status is not None
                    else {}
                ),
                "discovered": asset.discovered,
                "local": asset.local,
                "full_size": asset.full_size,
                "accepted_preview": asset.accepted_preview,
                "fallback_preview": asset.fallback_preview,
                "failed": asset.failed,
                "not_archived": asset.not_archived,
                **(
                    {"supplementary": asset.supplementary.model_dump(mode="json")}
                    if asset.supplementary is not None
                    else {}
                ),
                "issue_codes": list(asset.issue_codes),
            }
            if asset.requested
            else {
                "requested": False,
                "profile": asset.profile,
            }
        ),
    }

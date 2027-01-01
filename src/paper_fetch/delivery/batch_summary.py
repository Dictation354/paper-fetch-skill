"""Independent execution, content, asset and goal counts for ordered CLI results."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from ..artifacts import ArtifactStore
from ..provider_catalog import accepts_attached_supplementary
from ..reason_codes import PUBLISHER_ACCESS_DENIED, PUBLISHER_PAYWALL
from ..workflow.batch_routing import expected_doi_from_query
from .contracts import OutputDirectoryError
from .receipts import run_receipt_directory, target_satisfied

DENIAL_CODES = {PUBLISHER_ACCESS_DENIED, PUBLISHER_PAYWALL}


def fetch_rows(records, root, duplicates, resolved):
    for record in records:
        report = record.acceptance
        error = record.error
        code = getattr(error, "code", None) or getattr(error, "status", None)
        aborted = record.record_status == "aborted"
        unscheduled = aborted and getattr(error, "stage", None) == "not_scheduled"
        reused = bool(record.resumed_from or record.index in duplicates)
        asset = report.asset
        body = asset.body_assets
        si = asset.supplementary
        full = report.content.has_fulltext
        reasons = []
        requested = (
            asset.requested and record.request.supplementary_operation == "download"
        )
        if (
            requested
            and full
            and (
                body.failed
                or body.not_archived
                or body.local < body.discovered
                or not asset.full_size_body_assets_satisfied
            )
        ):
            reasons.append("images_missing")
        elif requested and full and (not asset.audited or asset.status == "unknown"):
            reasons.append("images_unverified")
        if requested and (
            report.target == "supplementary"
            or (
                full
                and asset.profile == "all"
                and accepts_attached_supplementary(report.provenance.source)
            )
        ):
            if not si or not si.identity_verified or not si.discovery_complete:
                reasons.append("supplementary_unverified")
            elif si.local < si.discovered or si.failed:
                reasons.append("supplementary_missing")
        denied = (
            not full
            and not aborted
            and bool(
                DENIAL_CODES.intersection((*report.provenance.failure_codes, code))
            )
        )
        retryable = (
            not full
            and not aborted
            and not denied
            and any(
                getattr(e, "retryable", None) is True
                and (
                    getattr(e, "error_category", None)
                    or getattr(e, "http_status", None)
                )
                for e in (*record.trace, error)
            )
        )
        yield dict(
            doi=report.identity.doi
            or resolved.get(record.index)
            or expected_doi_from_query(record.request.query),
            execution="not_scheduled"
            if unscheduled
            else "reused"
            if reused
            else "executed",
            content=(
                "degraded_fulltext"
                if report.overall == "degraded"
                else "complete_fulltext"
            )
            if full
            else report.content.status.value,
            goal=target_satisfied(record),
            fidelity_status=report.fidelity.status,
            fidelity_scope=report.fidelity.scope,
            snapshot_status=report.fidelity.snapshot_status,
            requested=requested and (full or report.target == "supplementary"),
            reasons=reasons,
            manifest_path=str(
                run_receipt_directory(root, record.run_id)
                / str(record.index)
                / "manifest.json"
            )
            if full
            else None,
            aborted=aborted,
            access_denied=denied,
            retryable_transport=retryable,
            paused=code in {"batch_paused", "provider_access_paused"},
            cancelled=aborted and not unscheduled and code == "request_cancelled",
        )


def write_summary(path: Path, rows, *, overwrite=False):
    counts = Counter(
        dict.fromkeys(
            (
                "inputs",
                "executed",
                "reused",
                "not_scheduled",
                "complete_fulltext",
                "degraded_fulltext",
                "abstract_only",
                "metadata_only",
                "unavailable",
                "assets_complete",
                "assets_incomplete",
                "assets_not_requested",
                "images_missing",
                "images_unverified",
                "supplementary_missing",
                "supplementary_unverified",
                "access_denied",
                "retryable_transport",
                "paused",
                "cancelled",
                "target_satisfied",
            ),
            0,
        )
    )
    fidelity = {
        "fidelity_status": Counter(
            dict.fromkeys(("passed", "degraded", "not_applicable"), 0)
        ),
        "fidelity_scope": Counter(
            dict.fromkeys(("fulltext", "supplementary", "not_applicable"), 0)
        ),
        "snapshot_status": Counter(
            dict.fromkeys(("replayable", "partial", "unavailable", "not_requested"), 0)
        ),
    }
    dois = set()
    repairs = {}
    for row in rows:
        counts["inputs"] += 1
        for field, totals in fidelity.items():
            if field in row:
                totals[row[field]] += 1
        if row["doi"]:
            dois.add(row["doi"])
        counts[row["execution"]] += 1
        if not row.get("aborted"):
            counts[row["content"]] += 1
        counts["target_satisfied"] += int(row["goal"])
        for field in ("access_denied", "retryable_transport", "paused", "cancelled"):
            counts[field] += int(row.get(field, False))
        if row.get("aborted"):
            continue
        reasons = row["reasons"]
        counts.update(reasons)
        if row["requested"]:
            counts["assets_incomplete" if reasons else "assets_complete"] += 1
        else:
            counts["assets_not_requested"] += 1
        if reasons and row["manifest_path"]:
            repairs[row["manifest_path"]] = dict(
                doi=row["doi"], manifest_path=row["manifest_path"], reasons=reasons
            )
    counts["distinct_dois"] = len(dois)
    try:
        ArtifactStore.from_download_dir(path.parent).write_json_file(
            path,
            {**counts, **fidelity, "repairs": list(repairs.values())},
            overwrite=overwrite,
        )
    except OSError as exc:
        raise OutputDirectoryError(f"Could not write batch summary: {exc}") from exc

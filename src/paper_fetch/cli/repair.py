"""Verify and repair one pinned reading at a time, without rerunning body acquisition."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

from .. import targeted_assets
from ..artifacts import ArtifactStore
from ..delivery.asset_audit import AssetAudit, audit_assets
from ..delivery.batch_summary import DENIAL_CODES, write_summary
from ..delivery.contracts import (
    FetchExecutionOptions,
    FetchOutputPlan,
    OutputDirectoryError,
)
from ..delivery.lookup import verified_snapshot
from ..delivery.manifest_io import (
    CliManifestAttempt,
    CliManifestBuildContext,
    _build_cli_manifest_record,
    _error_payload,
)
from ..delivery.receipts import public_diagnostics, run_receipt_directory
from ..http import RequestCancelledError
from ..manifest import DEFAULT_MANIFEST_BUILDER_DEPENDENCIES
from ..runtime import RuntimeContext
from ..version import package_version
from .commands import FetchAssetsCommand
from .fetch_runner import _ensure_cli_ams_auth, run_single_fetch


class _VerifiedSupplements:
    def __init__(self, archives):
        self.archives = archives

    def select(self, assets, output_dir, store):
        reused = []
        for archive in self.archives:
            assets, files = archive.select(assets, output_dir, store)
            reused.extend(files)
        return assets, reused


def _repair_supplements(doi, audit: AssetAudit, directory, context):
    options = FetchExecutionOptions(
        target="supplementary",
        asset_profile="all",
        artifact_mode="markdown-assets",
        output_plan=FetchOutputPlan(output_dir=directory, output_format="json"),
    )
    context.set_session_cache(
        ("supplementary-reuse", doi.lower()),
        _VerifiedSupplements(audit.reuse),
        copy_value=False,
    )
    deps = DEFAULT_MANIFEST_BUILDER_DEPENDENCIES
    delivery = CliManifestBuildContext(
        options, directory, uuid4(), package_version(), deps
    )
    started = deps.clock()
    context.reset_request_deadline()
    with context.fetch_browser_preparation():
        result = run_single_fetch(
            options, query=doi, output_dir=directory, context=context
        )
    _build_cli_manifest_record(
        delivery, CliManifestAttempt(1, doi, started, deps.clock()), result=result
    )
    return str(
        run_receipt_directory(directory, delivery.run_id) / "1" / "manifest.json"
    )


def _repair_one(command, path, output, directory):
    from .subcommands import _compact_asset_receipt

    snapshot = verified_snapshot(None, path)
    if snapshot is None:
        raise ValueError("snapshot_verification_failed")
    record, path = snapshot
    doi = record.acceptance.identity.doi
    roots = (*command.evidence_dirs, output)
    before = audit_assets(record, path, roots, profile=command.asset_profile)
    state = before.context
    result: dict[str, Any] = {
        "doi": doi,
        "before": before.report,
        "executed": False,
        "failures": [],
    }
    errors = result["failures"]
    if state is None:
        errors.append({"reason": "image_index_verification_failed"})
    elif before.report.get("reason"):
        errors.append({"reason": before.report["reason"]})
    elif not before.report["satisfied"]:
        with RuntimeContext(
            download_dir=directory, artifact_mode="markdown-assets", asset_profile="all"
        ) as runtime:
            if before.pending:
                # Never read a failing path or another unverified same-URL copy.
                state.cleanup_temporary = True
                for image in state.assets:
                    image.pop("path", None)
                    if (
                        record.acceptance.asset.require_full_size_body_assets
                        and image.get("download_tier") == "preview"
                    ):
                        image.pop("download_url", None)
                try:
                    result["executed"] = True
                    payload = targeted_assets.fetch_selected_assets(
                        state,
                        asset_ids=before.pending,
                        output_dir=str(directory),
                        runtime=runtime,
                        before_network=(lambda: _ensure_cli_ams_auth(False, runtime))
                        if state.provider == "ams"
                        else None,
                    )
                    result["images"] = _compact_asset_receipt(
                        payload, output_dir=str(directory), state=state
                    )
                    errors.extend(
                        i for i in result["images"]["results"] if i["status"] != "ok"
                    )
                except RequestCancelledError:
                    raise
                except Exception as exc:
                    errors.append(public_diagnostics(_error_payload(exc)))
                finally:
                    state.close()
            supplements = before.report["supplementary"]
            if not supplements["satisfied"] and not supplements.get("reason"):
                try:
                    result["executed"] = True
                    result["supplementary_manifest_path"] = _repair_supplements(
                        doi, before, directory, runtime
                    )
                except RequestCancelledError:
                    raise
                except Exception as exc:
                    errors.append(public_diagnostics(_error_payload(exc)))
    after = (
        audit_assets(record, path, roots, profile=command.asset_profile)
        if result["executed"]
        else before
    )
    result["after"] = after.report
    reasons = []
    failures_by_id = {e["asset_id"]: e for e in errors if e.get("asset_id")}
    remaining: list[dict[str, Any]] = []
    for kind in ("figure", "table", "formula", "supplementary"):
        group = after.report[kind]
        if not group["satisfied"]:
            for item in group["items"]:
                if item["status"] in {"verified", "not_requested"}:
                    continue
                if failure := failures_by_id.get(item.get("asset_id")):
                    item["reason"] = failure["reason"]
                remaining.append({"kind": kind, **item})
            if group["discovery_status"] == "unknown":
                errors.append(
                    {
                        "kind": kind,
                        "reason": group.get("reason", "discovery_unverified"),
                    }
                )
            reason = ("supplementary" if kind == "supplementary" else "images") + (
                "_missing" if group["missing"] or group["corrupt"] else "_unverified"
            )
            if reason not in reasons:
                reasons.append(reason)
    ok = state is not None and after.report["satisfied"] and not errors
    result.update(
        status="ok"
        if ok
        else "partial"
        if any(
            after.report[k]["verified"]
            for k in ("figure", "table", "formula", "supplementary")
        )
        else "error",
        reasons=reasons,
        remaining=remaining,
        target_satisfied=ok,
        content="degraded_fulltext"
        if record.acceptance.overall == "degraded"
        else "complete_fulltext",
    )
    return result


def run_repairs(command: FetchAssetsCommand) -> int:
    assert command.output_dir
    output = Path(command.output_dir).expanduser().resolve()
    run = output / ".paper-fetch-repairs" / str(uuid4())
    rows = []
    cancelled = False
    for index, manifest in enumerate(command.manifests or (command.manifest,), 1):
        assert manifest
        path = manifest.expanduser().absolute()
        directory = run / str(index)
        result: dict[str, Any] = dict(
            contract="paper-fetch/asset-repair",
            schema_version=1,
            index=index,
            manifest_path=str(path),
            status="error",
            target_satisfied=False,
        )
        if cancelled:
            result.update(
                status="aborted",
                stage="not_scheduled",
                executed=False,
                failures=[{"reason": "request_cancelled"}],
            )
        else:
            try:
                directory.mkdir(parents=True)
                result.update(_repair_one(command, path, output, directory))
            except RequestCancelledError:
                cancelled = True
                result.update(
                    status="aborted",
                    stage="cancelled",
                    executed=True,
                    failures=[{"reason": "request_cancelled"}],
                )
            except Exception as exc:
                result.update(failures=[public_diagnostics(_error_payload(exc))])
        try:
            result["receipt_path"] = str(directory / "repair.json")
            ArtifactStore.from_download_dir(directory).write_json_file(
                directory / "repair.json", result, overwrite=False
            )
        except OSError as exc:
            result.pop("receipt_path", None)
            result.update(status="error", target_satisfied=False)
            result.setdefault("failures", []).append(
                public_diagnostics(_error_payload(exc))
            )
        if command.compact and "receipt_path" in result:
            for phase in ("before", "after"):
                for group in result.get(phase, {}).values():
                    if isinstance(group, dict):
                        group.pop("items", None)
        print(json.dumps(result, ensure_ascii=False), flush=True)
        failures = result.get("failures", [])
        rows.append(
            dict(
                doi=result.get("doi"),
                execution="not_scheduled"
                if result.get("stage") == "not_scheduled"
                else "executed"
                if result.get("executed", True)
                else "reused",
                content=result.get("content", "unavailable"),
                goal=result["target_satisfied"],
                requested=any(
                    isinstance(g, dict) and g.get("requested")
                    for g in result.get("after", {}).values()
                ),
                reasons=result.get("reasons", []),
                manifest_path=str(path),
                aborted=result["status"] == "aborted",
                cancelled=result.get("stage") == "cancelled",
                access_denied=any(
                    e.get("status") in DENIAL_CODES or e.get("reason") in DENIAL_CODES
                    for e in failures
                ),
                retryable_transport=any(
                    e.get("retryable")
                    and (e.get("error_category") or e.get("http_status"))
                    for e in failures
                ),
            )
        )
    if command.batch_summary:
        try:
            write_summary(command.batch_summary, rows)
        except OutputDirectoryError as exc:
            print(exc, file=sys.stderr)
            return 1
    return int(any(not row["goal"] for row in rows))

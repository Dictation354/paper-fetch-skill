"""Build, resume and publish batch delivery records."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from ..artifacts import ArtifactStore
from ..auth import (
    AuthCancelledError,
)
from ..delivery.receipts import run_receipt_directory
from ..manifest import (
    ManifestRecord,
    ManifestResumeSource,
    build_manifest_request_fingerprint,
)
from ..manifest_writer import (
    deterministic_manifest_record_id,
    serialize_manifest_record,
)
from ..reason_codes import ERROR
from ..workflow.batch_routing import CliBatchItem
from ..workflow.batch_runner import (
    BatchFailure,
    BatchItemResult,
    BatchItemStatus,
)
from .archive import reuse_order
from .archive_index import publish_run_index
from .batch_resume import (
    evaluate_reuse_eligibility,
    load_resumable_record,
    verify_record_outputs,
)
from .contracts import (
    OutputDirectoryError,
    OutputOverwriteRequired,
)
from .lookup import reading_candidates
from .manifest_io import (
    CliManifestAttempt,
    CliManifestBuildContext,
    SingleFetchResult,
    _aborted_error_payload,
    _build_cli_manifest_record,
    _manifest_request_parameters,
    _write_cli_receipt,
    delivery_binding,
)


@dataclass(frozen=True, slots=True)
class CliFetchOutcome:
    """Wall-clock attempt facts retained when a batch worker fails."""

    started_at: datetime
    completed_at: datetime
    result: SingleFetchResult | None = None
    error: Exception | None = None
    diagnostic_artifacts: tuple[dict[str, Any], ...] = ()
    archive_source: tuple[ManifestRecord, Path] | None = None


def build_batch_record(
    build_context: CliManifestBuildContext,
    item: CliBatchItem,
    *,
    cancelled: bool,
    result: BatchItemResult[CliBatchItem, CliFetchOutcome] | None = None,
    previous: ManifestRecord | None = None,
) -> ManifestRecord:
    if not cancelled and previous is not None:
        return resume_record(item, previous, build_context)
    outcome = result.value if result and not cancelled else None
    completed_at = outcome.completed_at if outcome else build_context.deps.clock()
    attempt = CliManifestAttempt(
        index=item.index,
        query=item.query,
        started_at=outcome.started_at if outcome else completed_at,
        completed_at=completed_at,
        attempt=item.attempt,
        record_id=deterministic_manifest_record_id(
            build_context.run_id, index=item.index, attempt=item.attempt
        ),
    )
    if outcome is not None:
        return _build_cli_manifest_record(
            build_context,
            attempt,
            result=outcome.result,
            error=outcome.error,
            diagnostic_artifacts=outcome.diagnostic_artifacts,
            archive_source=outcome.archive_source,
            aborted=(result is not None and result.status is BatchItemStatus.CANCELLED)
            or isinstance(outcome.error, AuthCancelledError),
        )

    failure = result.failure if result else None
    if cancelled:
        failure = BatchFailure(
            reason_code="request_cancelled",
            message="Request cancelled.",
            cancelled=True,
        )
    error_payload = _aborted_error_payload(
        reason=failure.message
        if failure
        else "Item was not scheduled by the batch runner.",
        code=failure.reason_code if failure else ERROR,
        retry_after_seconds=failure.retry_after_seconds if failure else None,
    )
    error_payload["stage"] = (
        "not_scheduled"
        if result is None or result.submitted_at is None
        else "cancelled"
    )
    return _build_cli_manifest_record(
        build_context,
        attempt,
        error_payload=error_payload,
        aborted=True,
    )


def resume_record(
    item: CliBatchItem,
    previous: ManifestRecord,
    context: CliManifestBuildContext,
) -> ManifestRecord:
    completed_at = context.deps.clock()
    # A retained DOI can be requested again via a URL or different casing.
    request = previous.request.model_copy(update={"query": item.query})
    record = previous.model_copy(
        update={
            "request": request,
            "delivery_binding": delivery_binding(
                context.options, context.output_dir, source=previous
            ),
            "request_fingerprint": build_manifest_request_fingerprint(request),
            "tool_version": context.tool_version,
            "run_id": context.run_id,
            "record_id": deterministic_manifest_record_id(
                context.run_id,
                index=item.index,
                attempt=item.attempt,
            ),
            "index": item.index,
            "attempt": item.attempt,
            "started_at": completed_at,
            "completed_at": completed_at,
            "resumed_from": ManifestResumeSource(
                run_id=previous.run_id, record_id=previous.record_id
            ),
        }
    )
    _write_cli_receipt(
        record,
        run_receipt_directory(context.output_dir, context.run_id) / str(item.index),
        emit=context.emit_receipt,
        batch=context.batch,
    )
    return record


def reusable_papers(
    context: CliManifestBuildContext, dois: set[str]
) -> dict[str, ManifestRecord]:
    """Check matching deliveries once per DOI before scheduling any network work."""
    if not dois:
        return {}
    parameters = _manifest_request_parameters(
        context.options, output_dir=context.output_dir
    )
    candidates = [
        (candidate, matches)
        for record, matches, _ in reading_candidates(dois, context.output_dir)
        if record.resumed_from is None
        and (
            candidate := evaluate_reuse_eligibility(
                record,
                parameters,
                output_format=context.options.output_plan.output_format,
            )
        )
    ]
    candidates.sort(key=lambda pair: reuse_order(pair[0]))
    results: dict[str, ManifestRecord] = {}
    for record, matches in candidates:
        missing = matches - results.keys()
        if missing and (
            verified := verify_record_outputs(
                context.output_dir, record, parameters, context.deps
            )
        ):
            results.update(dict.fromkeys(missing, verified))
    return results


def resumable_record(
    context: CliManifestBuildContext, run: UUID, item: CliBatchItem
) -> ManifestRecord | None:
    parameters = _manifest_request_parameters(
        context.options, output_dir=context.output_dir
    )
    return load_resumable_record(
        context.output_dir,
        run,
        item.index,
        build_manifest_request_fingerprint(
            {"query": item.query, "parameters": parameters}
        ),
        context.deps,
    )


def publish_batch(
    context: CliManifestBuildContext,
    requested_results_path: Path,
    records: dict[int, ManifestRecord],
    count: int,
) -> list[ManifestRecord]:
    if len(records) != count:
        raise OutputDirectoryError("batch runner did not produce one result per input")
    ordered_records = [records[index] for index in sorted(records)]
    publish_run_index(
        run_receipt_directory(context.output_dir, context.run_id), ordered_records
    )
    body = "".join(
        f"{serialize_manifest_record(record)}\n" for record in ordered_records
    )
    try:
        ArtifactStore.from_download_dir(context.output_dir).write_text_file(
            requested_results_path,
            body,
            overwrite=context.options.output_plan.overwrite,
        )
    except FileExistsError as exc:
        raise OutputOverwriteRequired(
            f"refusing to overwrite existing batch results: {requested_results_path}; "
            "pass a new --batch-results path or rerun with --overwrite"
        ) from exc
    return ordered_records

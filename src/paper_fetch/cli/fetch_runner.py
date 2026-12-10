"""Single and batch paper fetch runners and interactive AMS authentication."""

from __future__ import annotations

import json
import os
import select
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from typing import Any
from uuid import UUID

from ..artifacts import ArtifactStore
from ..auth import (
    AuthCancelledError,
    ams_auth_coordination,
    ams_profile_path,
    authenticate_provider_profile,
    require_ams_auth,
    verified_ams_auth_digest,
)
from ..config import build_runtime_env, resolve_cli_download_dir
from ..delivery.archive import find_archive_paper, owns_primary_file, paper_grade
from ..delivery.batch_resume import load_resumable_record
from ..delivery.receipts import run_receipt_directory, target_satisfied
from ..delivery.supplementary_reuse import SupplementaryArchive
from ..http import RequestCancelledError
from ..http.transport import request_cancel_check
from ..manifest import (
    DEFAULT_MANIFEST_BUILDER_DEPENDENCIES,
    ManifestBuilderDependencies,
    ManifestRecord,
    ManifestResumeSource,
    build_manifest_request_fingerprint,
)
from ..manifest_writer import (
    deterministic_manifest_record_id,
    serialize_manifest_record,
)
from ..providers.base import ProviderFailure
from ..publisher_identity import doi_matches_expected, normalize_doi
from ..reason_codes import AUTH_REQUIRED, ERROR, RATE_LIMITED
from ..runtime import RuntimeContext
from ..service import FetchStrategy, PaperFetchFailure, fetch_paper, resolve_paper
from ..version import package_version
from ..workflow.acceptance import IdentityAcceptanceStatus, evaluate_fetch_acceptance
from ..workflow.batch_routing import (
    expected_doi_from_query,
    fanout_batch_items,
    initial_provider_lane,
    provider_lane_from_resolved,
    provider_lane_limit,
    resolve_batch_item_routing,
)
from ..workflow.batch_runner import (
    BatchCompletionEvent,
    BatchFailure,
    BatchItemResult,
    BatchItemStatus,
    run_batch,
)
from ..workflow.batch_session import BatchExecutionSession
from ..workflow.execution_slots import profile_wait
from ..workflow.pipeline import FetchPipeline, FetchPipelineRequest
from ..workflow.rendering import rewrite_markdown_asset_links
from ..workflow.rendering import (
    save_markdown_to_disk as save_markdown_to_disk_for_target,
)
from ..workflow.routing import resolve_query_with_session_cache
from .commands import (
    BatchFetchCommand,
    CliUsageError,
    FetchExecutionOptions,
    FetchOutputConflict,
    OutputDirectoryError,
    OutputOverwriteRequired,
    SingleFetchCommand,
    SupportsControlStdin,
    compute_output_modes,
)
from .manifest_io import (
    CliManifestAttempt,
    CliManifestBuildContext,
    SingleFetchResult,
    _aborted_error_payload,
    _build_cli_manifest_record,
    _error_payload,
    _formatted_output_filename,
    _manifest_request_parameters,
    _same_output_path,
    _validate_single_manifest_target,
    _write_cli_receipt,
    _write_single_failure_manifest,
    exit_code_for_batch_results,
    prepare_output_dir,
    save_formatted_output_copy,
    serialize_envelope,
    write_output,
)
from .progress import FetchProgress, _cooperative_batch_cancel


@dataclass(frozen=True, slots=True)
class CliBatchItem:
    """One 1-based CLI input plus its statically inferred scheduling lane."""

    index: int
    query: str
    lane_key: str
    attempt: int = 1
    canonical_doi: str | None = None


@dataclass(frozen=True, slots=True)
class CliFetchOutcome:
    """Wall-clock attempt facts retained when a batch worker fails."""

    started_at: datetime
    completed_at: datetime
    result: SingleFetchResult | None = None
    error: Exception | None = None
    diagnostic_artifacts: tuple[dict[str, Any], ...] = ()
    archive_source: tuple[ManifestRecord, Path] | None = None


def _persistent_paper(options: FetchExecutionOptions) -> bool:
    plan = options.output_plan
    return (
        options.target == "paper"
        and plan.deliver_files
        and (
            plan.output_dir is not None
            or options.preset in {"cacheable_read", "archive"}
        )
    )


def _archive_after_fetch_failure(
    options: FetchExecutionOptions,
    output_dir: Path,
    doi: str | None,
    error: Exception,
    deps: ManifestBuilderDependencies,
) -> tuple[ManifestRecord, Path] | None:
    if (
        not _persistent_paper(options)
        or options.output_plan.output_is_explicit
        or not isinstance(error, (PaperFetchFailure, ProviderFailure))
    ):
        return None
    status = error.status if isinstance(error, PaperFetchFailure) else error.code
    observed = normalize_doi(error.doi) if isinstance(error, PaperFetchFailure) else ""
    if (
        status in {"identity_mismatch", "ambiguous", "request_cancelled"}
        or (doi and observed and not doi_matches_expected(doi, observed))
        or not (confirmed := observed or doi)
    ):
        return None
    return find_archive_paper(
        output_dir,
        confirmed,
        _manifest_request_parameters(options, output_dir=output_dir),
        above_grade=0,
        deps=deps,
    )


def _confirm_auth_on_stderr(prompt: str, context: RuntimeContext) -> None:
    sys.stderr.write(prompt)
    sys.stderr.flush()
    # Keep Ctrl-C cooperative while waiting for a human on the terminal. The
    # control-stdin protocol never reaches this prompt.
    if os.name == "nt":
        msvcrt: Any = import_module("msvcrt")
        while True:
            context.raise_if_cancelled()
            if msvcrt.kbhit() and msvcrt.getwch() in {"\r", "\n"}:
                break
            time.sleep(0.05)
        return

    while True:
        context.raise_if_cancelled()
        if select.select([sys.stdin], [], [], 0.05)[0]:
            break
    if not sys.stdin.readline():
        raise EOFError


def _ensure_cli_ams_auth(
    options: SupportsControlStdin,
    context: RuntimeContext,
    *,
    site_failure: PaperFetchFailure | None = None,
    auth_failures: dict[Path, Exception] | None = None,
) -> None:
    context.raise_if_cancelled()
    env = context.env or {}
    interactive = not options.control_stdin and sys.stdin.isatty()
    previous_digest = None
    if site_failure is None:
        try:
            require_ams_auth(env, provider="ams")
        except ProviderFailure as exc:
            if exc.code != AUTH_REQUIRED or not interactive:
                raise
        else:
            return
    else:
        if not interactive:
            raise site_failure
        previous_digest = verified_ams_auth_digest(env)
        # Authentication reopens this directory in a headed browser.
        context.close_browser_for_current_thread()
    path = ams_profile_path(env)
    with (
        profile_wait(context.raise_if_cancelled),
        ams_auth_coordination(env, cancel=context.raise_if_cancelled),
    ):
        # A marker from before the block cannot establish that access is restored.
        current_digest = verified_ams_auth_digest(env)
        if current_digest and current_digest != previous_digest:
            return
        if (
            auth_failures is not None
            and (failure := auth_failures.get(path)) is not None
        ):
            raise failure
        context.report_progress("stage", stage="authenticating")
        sys.stderr.write("AMS requires authentication to continue acquisition.\n")
        auth_url = (
            site_failure.diagnostics.details.get("auth_url") if site_failure else None
        )
        try:
            authenticate_provider_profile(
                provider="ams",
                env=context.env,
                confirm=lambda prompt: _confirm_auth_on_stderr(prompt, context),
                target_url=auth_url,
            )
            context.raise_if_cancelled()
            require_ams_auth(env, provider="ams")
        except (KeyboardInterrupt, RequestCancelledError, ProviderFailure) as exc:
            if isinstance(exc, AuthCancelledError) or not isinstance(
                exc, (KeyboardInterrupt, RequestCancelledError)
            ):
                auth_failure = exc
            else:
                auth_failure = AuthCancelledError(
                    str(exc) or "AMS authentication cancelled.",
                    provider="ams",
                    stage="auth_manual_check",
                )
            if auth_failures is not None:
                auth_failures[path] = auth_failure
            if auth_failure is exc:
                raise
            raise auth_failure from exc


def _ensure_cli_query_auth(
    options: FetchExecutionOptions, *, query: str, context: RuntimeContext
) -> None:
    if context.get_session_cache(("cli", "auth-checked", query)):
        return
    lane = initial_provider_lane(query)
    if lane in {"ams", "generic"}:
        resolved = resolve_query_with_session_cache(
            query, resolver=resolve_paper, context=context
        )
        if provider_lane_from_resolved(resolved) == "ams":
            _ensure_cli_ams_auth(options, context)
    context.set_session_cache(("cli", "auth-checked", query), True)


def run_single_fetch(
    options: FetchExecutionOptions,
    *,
    query: str,
    output_dir: Path,
    runtime_env: Mapping[str, str],
    transport: Any = None,
    cancel_check: Callable[[], bool] | None = None,
    context: RuntimeContext | None = None,
    auth_failures: dict[Path, Exception] | None = None,
    delivery_dir: Path | None = None,
    deps: ManifestBuilderDependencies = DEFAULT_MANIFEST_BUILDER_DEPENDENCIES,
) -> SingleFetchResult:
    """Run one complete fetch/output transaction in one runtime context."""

    owns_context = context is None
    active_context = context or RuntimeContext(
        env=runtime_env,
        transport=transport,
        download_dir=output_dir,
        artifact_mode=options.artifact_mode,
        asset_profile=options.asset_profile,
        cancel_check=cancel_check,
    )
    token = request_cancel_check.set(active_context.cancel_check)
    try:
        with active_context.fetch_browser_preparation():
            active_context.raise_if_cancelled()
            if delivery_dir is not None and options.artifact_mode != "none":
                delivery_dir.mkdir(parents=True, exist_ok=True)
            return _run_single_fetch_with_context(
                options,
                query=query,
                output_dir=output_dir,
                context=active_context,
                auth_failures=auth_failures,
                delivery_dir=delivery_dir,
                deps=deps,
            )
    finally:
        request_cancel_check.reset(token)
        if owns_context:
            active_context.close()


def _run_single_fetch_with_context(
    options: FetchExecutionOptions,
    *,
    query: str,
    output_dir: Path,
    context: RuntimeContext,
    auth_failures: dict[Path, Exception] | None = None,
    delivery_dir: Path | None = None,
    deps: ManifestBuilderDependencies = DEFAULT_MANIFEST_BUILDER_DEPENDENCIES,
) -> SingleFetchResult:
    plan = options.output_plan
    modes = compute_output_modes(plan)
    if plan.deliver_files:
        modes.update({"article", "markdown"})
    render_options = options.render_options()
    if options.target == "supplementary":
        _ensure_cli_query_auth(options, query=query, context=context)
    pipeline = FetchPipeline(fetch_paper)
    request = FetchPipelineRequest(
        query=query,
        target=options.target,
        modes=modes,
        strategy=FetchStrategy(
            allow_metadata_only_fallback=True,
            asset_profile=options.asset_profile,
            require_local_body_assets=options.require_local_body_assets,
            require_full_size_body_assets=options.require_full_size_body_assets,
        ),
        render=render_options,
    )
    try:
        envelope = pipeline.run(request, context=context)
    except PaperFetchFailure as exc:
        if (
            options.target != "paper"
            or exc.status != AUTH_REQUIRED
            or exc.diagnostics.provider != "ams"
        ):
            raise
        _ensure_cli_ams_auth(
            options, context, site_failure=exc, auth_failures=auth_failures
        )
        context.reset_request_deadline()
        context.browser_deadline_monotonic = None
        envelope = pipeline.run(request, context=context)
    context.raise_if_cancelled()
    context.report_progress("stage", stage="writing")

    archive_source = None
    output_hashes: dict[Path, str] = {}
    output_copy_dir = output_dir
    write_text = None
    if delivery_dir is not None and not plan.output_is_explicit:
        acceptance = evaluate_fetch_acceptance(
            envelope,
            expected_doi=expected_doi_from_query(query),
            asset_profile=options.asset_profile,
            requested_outputs=compute_output_modes(plan),
            require_local_body_assets=options.require_local_body_assets,
            require_full_size_body_assets=options.require_full_size_body_assets,
        )
        doi = normalize_doi(acceptance.identity.doi)
        grade = paper_grade(acceptance)
        has_identity = (
            doi and acceptance.identity.status == IdentityAcceptanceStatus.RESOLVED
        )
        if has_identity and grade < 2:
            archive_source = find_archive_paper(
                output_dir,
                doi,
                _manifest_request_parameters(options, output_dir=output_dir),
                above_grade=grade,
                deps=deps,
            )
        limited = not acceptance.content.has_fulltext
        primary_name = _formatted_output_filename(
            envelope, output_format=plan.output_format, fallback_query=query
        )
        if archive_source is not None:
            output_copy_dir = delivery_dir / "attempt-output"

        store = ArtifactStore.from_download_dir(output_copy_dir)

        def write_archive_text(path: Path, body: str, **kwargs: Any) -> Path:
            if not limited and has_identity and output_copy_dir == output_dir:
                kwargs["replace_existing"] = lambda path: owns_primary_file(
                    output_dir, path, doi, deps
                )
            if limited and output_copy_dir == output_dir:
                # Preserve any published primary, including one written by a
                # concurrent fetch after this request selected its destination.
                kwargs["overwrite"] = False
                try:
                    if path.exists() or path.is_symlink():
                        raise FileExistsError(path)
                    written = store.write_text_file(path, body, **kwargs)
                except FileExistsError:
                    target = delivery_dir / "attempt-output" / primary_name
                    rewritten = serialize_envelope(
                        envelope,
                        output_format=plan.output_format,
                        markdown_override=rewrite_markdown_asset_links(
                            envelope.markdown or "",
                            envelope,
                            target_path=target,
                            render=render_options,
                        ),
                    )
                    written = store.write_text_file(target, rewritten, **kwargs)
                    body = rewritten
            else:
                written = store.write_text_file(path, body, **kwargs)
            output_hashes[written] = sha256(body.encode("utf-8")).hexdigest()
            return written

        write_text = write_archive_text

    saved_markdown_path = output_path = None
    conflict = None
    try:
        if plan.save_markdown_to_disk:
            context.raise_if_cancelled()
            saved_markdown_path = save_markdown_to_disk_for_target(
                envelope,
                output_dir=output_copy_dir,
                render=render_options,
                request_label="--save-markdown",
                overwrite=plan.overwrite,
                commit_guard=context.commit_guard,
                write_text=write_text,
            )

        context.raise_if_cancelled()
        if plan.primary_output_to_output_dir or plan.save_output_copy:
            target = output_copy_dir / _formatted_output_filename(
                envelope, output_format=plan.output_format, fallback_query=query
            )
            if plan.output_format == "markdown" and _same_output_path(
                saved_markdown_path, target
            ):
                output_path = target
            else:
                output_path = save_formatted_output_copy(
                    envelope,
                    output_dir=output_copy_dir,
                    output_format=plan.output_format,
                    render=render_options,
                    overwrite=plan.overwrite,
                    fallback_query=query,
                    commit_guard=context.commit_guard,
                    write_text=write_text,
                )

        if not plan.primary_output_to_output_dir:
            explicit_target = Path(plan.output)
            if not (
                plan.output != "-"
                and plan.output_format == "markdown"
                and _same_output_path(saved_markdown_path, explicit_target)
            ):
                markdown_override = (
                    rewrite_markdown_asset_links(
                        envelope.markdown or "",
                        envelope,
                        target_path=explicit_target,
                        render=render_options,
                    )
                    if plan.output != "-" and plan.output_format in {"markdown", "both"}
                    else None
                )
                serialized = serialize_envelope(
                    envelope,
                    output_format=plan.output_format,
                    markdown_override=markdown_override,
                )
                write_output(
                    serialized,
                    plan.output,
                    overwrite=plan.overwrite,
                    commit_guard=context.commit_guard,
                )
            if plan.output != "-":
                output_path = explicit_target
    except FileExistsError as exc:
        conflict = FetchOutputConflict(
            f"{exc}; rerun with --overwrite after reviewing the existing output"
        )
    return SingleFetchResult(
        envelope=envelope,
        output_path=output_path,
        saved_markdown_path=saved_markdown_path,
        conflict=conflict,
        output_hashes=output_hashes,
        archive_source=archive_source if conflict is None else None,
    )


def _resolve_cli_batch_item_lane(
    item: CliBatchItem,
    *,
    context: RuntimeContext,
) -> CliBatchItem:
    token = request_cancel_check.set(context.cancel_check)
    try:
        context.raise_if_cancelled()
        context.report_progress("stage", stage="identity")
        resolved = resolve_batch_item_routing(
            item, context=context, resolver=resolve_paper
        )
        context.raise_if_cancelled()
        return resolved
    finally:
        context.close_browser_for_current_thread()
        request_cancel_check.reset(token)


def _run_batch_item(
    item: CliBatchItem,
    *,
    options: FetchExecutionOptions,
    output_dir: Path,
    runtime_env: Mapping[str, str],
    context: RuntimeContext,
    deps: ManifestBuilderDependencies,
    auth_failures: dict[Path, Exception],
    delivery_dir: Path | None,
) -> CliFetchOutcome:
    started_at = deps.clock()
    token = request_cancel_check.set(context.cancel_check)
    try:
        if item.lane_key == "ams" and options.target == "supplementary":
            context.raise_if_cancelled()
            path = ams_profile_path(context.env or {})
            if (failure := auth_failures.get(path)) is not None:
                raise failure
            try:
                _ensure_cli_ams_auth(options, context)
            except Exception as exc:
                if not isinstance(exc, RequestCancelledError) or isinstance(
                    exc, AuthCancelledError
                ):
                    auth_failures[path] = exc
                raise
            context.set_session_cache(("cli", "auth-checked", item.query), True)
        context.reset_request_deadline()
        result = run_single_fetch(
            options,
            query=item.query,
            output_dir=output_dir,
            runtime_env=runtime_env,
            context=context,
            auth_failures=auth_failures,
            delivery_dir=delivery_dir,
            deps=deps,
        )
    except Exception as exc:  # noqa: BLE001 - every batch input gets a terminal record.
        return CliFetchOutcome(
            started_at=started_at,
            completed_at=deps.clock(),
            error=exc,
            archive_source=_archive_after_fetch_failure(
                options, output_dir, item.canonical_doi, exc, deps
            ),
            diagnostic_artifacts=tuple(
                dict(entry) for entry in context.diagnostic_artifacts
            ),
        )
    else:
        return CliFetchOutcome(
            started_at=started_at,
            completed_at=deps.clock(),
            result=result,
            error=result.conflict,
            diagnostic_artifacts=tuple(
                dict(entry) for entry in context.diagnostic_artifacts
            ),
        )
    finally:
        request_cancel_check.reset(token)
        context.close()


def _classify_batch_outcome(outcome: CliFetchOutcome) -> BatchFailure | None:
    if outcome.archive_source is not None:
        return None
    error = outcome.error
    if error is None:
        envelope = outcome.result.envelope if outcome.result is not None else None
        if (
            envelope is not None
            and envelope.target == "supplementary"
            and envelope.supplementary is not None
        ):
            status = envelope.supplementary.status
            if status not in {"complete", "degraded"}:
                return BatchFailure(
                    reason_code=status,
                    message="Supplementary acquisition returned " + status,
                    rate_limited=status == RATE_LIMITED,
                )
        return None
    payload = _error_payload(error)
    status = str(payload.get("status") or ERROR)
    retry_after_value = (
        error.retry_after_seconds
        if isinstance(error, (PaperFetchFailure, ProviderFailure))
        else None
    )
    retry_after_seconds = (
        float(retry_after_value)
        if isinstance(retry_after_value, (int, float))
        and not isinstance(retry_after_value, bool)
        else None
    )
    # Cancelling an auth attempt ends the AMS acquisition, while the batch
    # scheduler's ordinary request cancellation keeps its existing semantics.
    cancelled = isinstance(error, RequestCancelledError) and not isinstance(
        error, AuthCancelledError
    )
    return BatchFailure(
        reason_code="request_cancelled" if cancelled else status,
        message=str(payload.get("reason") or error),
        retry_after_seconds=retry_after_seconds,
        rate_limited=status == RATE_LIMITED,
        cancelled=cancelled,
        details=payload,
    )


def _record_from_batch_result(
    options: FetchExecutionOptions,
    batch_result: BatchItemResult[CliBatchItem, CliFetchOutcome],
    *,
    output_dir: Path,
    run_id: UUID,
    tool_version: str,
    deps: ManifestBuilderDependencies,
) -> ManifestRecord:
    item = batch_result.item
    outcome = batch_result.value
    build_context = CliManifestBuildContext(
        options=options,
        output_dir=output_dir,
        run_id=run_id,
        tool_version=tool_version,
        deps=deps,
    )
    if outcome is not None:
        return _build_cli_manifest_record(
            build_context,
            CliManifestAttempt(
                index=item.index,
                query=item.query,
                started_at=outcome.started_at,
                completed_at=outcome.completed_at,
                attempt=item.attempt,
                record_id=deterministic_manifest_record_id(
                    run_id, index=item.index, attempt=item.attempt
                ),
            ),
            result=outcome.result,
            error=outcome.error,
            diagnostic_artifacts=outcome.diagnostic_artifacts,
            archive_source=outcome.archive_source,
            aborted=batch_result.status is BatchItemStatus.CANCELLED
            or isinstance(outcome.error, AuthCancelledError),
        )

    completed_at = deps.clock()
    failure = batch_result.failure
    error_payload = _aborted_error_payload(
        reason=(
            failure.message
            if failure is not None
            else "Item was not scheduled by the batch runner."
        ),
        code=failure.reason_code if failure is not None else ERROR,
        retry_after_seconds=(
            failure.retry_after_seconds if failure is not None else None
        ),
    )
    return _build_cli_manifest_record(
        build_context,
        CliManifestAttempt(
            index=item.index,
            query=item.query,
            started_at=completed_at,
            completed_at=completed_at,
            attempt=item.attempt,
            record_id=deterministic_manifest_record_id(
                run_id, index=item.index, attempt=item.attempt
            ),
        ),
        error_payload=error_payload,
        aborted=True,
    )


def run_batch_fetch(
    command: BatchFetchCommand,
    *,
    output_dir: Path,
    runtime_env: Mapping[str, str],
    manifest_deps: ManifestBuilderDependencies | None = None,
    run_id: UUID | None = None,
    tool_version: str | None = None,
) -> int:
    options = command.options
    plan = options.output_plan
    queries = list(command.queries)
    deps = manifest_deps or DEFAULT_MANIFEST_BUILDER_DEPENDENCIES
    active_run_id = run_id or deps.uuid_factory()
    requested_results_path = (
        Path(command.batch_results)
        if command.batch_results
        else output_dir / f"batch-results.{active_run_id}.jsonl"
    )
    effective_tool_version = tool_version or package_version()
    overwrite = plan.overwrite
    if requested_results_path.exists() and not overwrite:
        raise OutputOverwriteRequired(
            f"refusing to overwrite existing batch results: {requested_results_path}; "
            "pass a new --batch-results path or rerun with --overwrite"
        )

    progress = FetchProgress(
        options.progress,
        active_run_id,
        len(queries),
        receipt_dir=run_receipt_directory(output_dir, active_run_id)
        if plan.deliver_files
        else None,
        batch=True,
    )
    controlled = options.control_stdin
    items = [
        CliBatchItem(
            index=index,
            query=query,
            lane_key=initial_provider_lane(query),
            canonical_doi=expected_doi_from_query(query),
        )
        for index, query in enumerate(queries, start=1)
    ]
    records: dict[int, ManifestRecord] = {}
    records_lock = threading.Lock()
    cancel_event = progress.cancel_all
    pause_event = progress.pause_event
    assert pause_event is not None
    profile_queue_seconds = 0.0
    browser_execution_seconds = 0.0
    browser_startup_seconds = 0.0
    slot_queue_seconds = 0.0
    duplicates_by_owner: dict[int, tuple[CliBatchItem, ...]] = {}
    archive_run_dir = (
        run_receipt_directory(output_dir, active_run_id)
        if _persistent_paper(options)
        else None
    )

    def observe_browser_timing(data: Mapping[str, Any]) -> None:
        nonlocal profile_queue_seconds, browser_execution_seconds, slot_queue_seconds
        nonlocal browser_startup_seconds
        with records_lock:
            if data.get("stage") in {"executing_browser", "profile_wait_finished"}:
                profile_queue_seconds += data["queue_seconds"]
                slot_queue_seconds += data.get("slot_queue_seconds", 0.0)
            elif data.get("stage") == "browser_finished":
                browser_execution_seconds += data["execution_seconds"]
                browser_startup_seconds += data.get("browser_startup_seconds", 0.0)

    with (
        RuntimeContext(
            env=runtime_env,
            download_dir=output_dir,
            artifact_mode=options.artifact_mode,
            cancel_check=cancel_event.is_set,
        ) as batch_context,
        batch_context.fetch_browser_preparation(prepare=False),
    ):
        session = BatchExecutionSession(
            batch_context,
            items,
            asset_profile=options.asset_profile,
            cancelled=progress.is_cancelled,
            download_dir_for_item=(
                (lambda item: archive_run_dir / str(item.index))
                if archive_run_dir is not None and options.artifact_mode != "none"
                else None
            ),
        )
        item_contexts = session.contexts
        if options.target == "paper" and options.asset_profile == "none":
            navigation_timeouts: dict[tuple[Path, str], float] = {}
            for item_context in item_contexts.values():
                item_context.wiley_navigation_timeouts = navigation_timeouts

        for item in items:

            def report_identity(event, data, index=item.index):
                observe_browser_timing(data)
                progress.emit(event, index, **data)

            item_contexts[item.index].progress_callback = report_identity

        def close_active_contexts() -> None:
            session.close()

        def fence_active_contexts() -> None:
            session.fence()

        try:
            with _cooperative_batch_cancel(
                cancel_event, close_active_contexts, pause_event=pause_event
            ):
                progress.start()
                if controlled:
                    progress.start_control()

                parameters = _manifest_request_parameters(
                    options, output_dir=output_dir
                )

                def complete_resumed(
                    item: CliBatchItem, previous: ManifestRecord
                ) -> None:
                    with progress.lock:
                        if progress.is_cancelled(item.index) or pause_event.is_set():
                            return
                        completed_at = deps.clock()
                        record = previous.model_copy(
                            update={
                                "tool_version": effective_tool_version,
                                "run_id": active_run_id,
                                "record_id": deterministic_manifest_record_id(
                                    active_run_id,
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
                            run_receipt_directory(output_dir, active_run_id)
                            / str(item.index),
                        )
                        records[item.index] = progress.complete(
                            item.index, lambda _: record
                        )

                if command.resume_run is not None:
                    for item in items:
                        if cancel_event.is_set() or pause_event.is_set():
                            break
                        previous = load_resumable_record(
                            output_dir,
                            command.resume_run,
                            item.index,
                            build_manifest_request_fingerprint(
                                {"query": item.query, "parameters": parameters}
                            ),
                            deps,
                        )
                        if previous is not None:
                            complete_resumed(item, previous)

                def on_identity_completion(
                    event: BatchCompletionEvent[CliBatchItem, CliBatchItem],
                ) -> None:
                    if event.result.status is not BatchItemStatus.CANCELLED:
                        return
                    cancelled_item = event.result.item
                    cancelled_outcome = BatchItemResult[CliBatchItem, CliFetchOutcome](
                        index=event.result.index,
                        item=cancelled_item,
                        lane_key=event.result.lane_key,
                        status=BatchItemStatus.CANCELLED,
                        value=None,
                        failure=event.result.failure,
                        error=event.result.error,
                        submitted_at=event.result.submitted_at,
                        finished_at=event.result.finished_at,
                    )
                    record = progress.complete(
                        cancelled_item.index,
                        lambda _cancelled: _record_from_batch_result(
                            options,
                            cancelled_outcome,
                            output_dir=output_dir,
                            run_id=active_run_id,
                            tool_version=effective_tool_version,
                            deps=deps,
                        ),
                    )
                    records[cancelled_item.index] = record

                identity_queued_at = time.monotonic()
                prepared_lanes = session.resolve_all(
                    [item for item in items if item.index not in records],
                    lambda item: _resolve_cli_batch_item_lane(
                        item,
                        context=item_contexts[item.index],
                    ),
                    max_workers=command.batch_concurrency,
                    completion_callback=on_identity_completion,
                    cancel_event=cancel_event,
                    pause_event=pause_event,
                    item_cancel_check=(
                        (lambda item: progress.is_cancelled(item.index))
                        if controlled
                        else None
                    ),
                    cancel_escalation_callback=fence_active_contexts,
                )
                logical_items = [
                    result.value if result.value is not None else result.item
                    for result in prepared_lanes.results
                    if result.item.index not in records
                ]
                scheduled_items, duplicates_by_owner = session.group(logical_items)

                # The AMS lane serializes access to this batch's profile failures.
                auth_failures: dict[Path, Exception] = {}

                for owner in scheduled_items:
                    group = fanout_batch_items(owner, duplicates_by_owner)
                    indexes = tuple(entry.index for entry in group)
                    active_context = item_contexts[owner.index]

                    def report(
                        event: str,
                        data: Mapping[str, Any],
                        indexes: tuple[int, ...] = indexes,
                    ) -> None:
                        observe_browser_timing(data)
                        for index in indexes:
                            if not progress.is_cancelled(index):
                                progress.emit(event, index, **data)

                    active_context.progress_callback = report
                    for index in indexes:
                        progress.emit("stage", index, stage="queued")

                def on_completion(
                    event: BatchCompletionEvent[CliBatchItem, CliFetchOutcome],
                ) -> None:
                    for fanout_result in session.fanout(event.result):
                        fanout_item = fanout_result.item

                        def build(
                            cancelled: bool,
                            selected: BatchItemResult[
                                CliBatchItem, CliFetchOutcome
                            ] = fanout_result,
                        ) -> ManifestRecord:
                            if cancelled:
                                selected = replace(
                                    selected,
                                    status=BatchItemStatus.CANCELLED,
                                    value=None,
                                    failure=BatchFailure(
                                        reason_code="request_cancelled",
                                        message="Request cancelled.",
                                        cancelled=True,
                                    ),
                                )
                            return _record_from_batch_result(
                                options,
                                selected,
                                output_dir=output_dir,
                                run_id=active_run_id,
                                tool_version=effective_tool_version,
                                deps=deps,
                            )

                        record = progress.complete(fanout_item.index, build)
                        with records_lock:
                            records[fanout_item.index] = record

                fetch_queued_at = time.monotonic()
                run_result = run_batch(
                    scheduled_items,
                    lambda item: _run_batch_item(
                        item,
                        options=options,
                        output_dir=output_dir,
                        runtime_env=runtime_env,
                        context=item_contexts[item.index],
                        deps=deps,
                        auth_failures=auth_failures,
                        delivery_dir=archive_run_dir / str(item.index)
                        if archive_run_dir is not None
                        else None,
                    ),
                    max_workers=command.batch_concurrency,
                    lane_key=lambda item: item.lane_key,
                    lane_limits=lambda lane: provider_lane_limit(
                        lane,
                        global_limit=command.batch_concurrency,
                    ),
                    completion_callback=on_completion,
                    result_classifier=_classify_batch_outcome,
                    cancel_event=cancel_event,
                    pause_event=pause_event,
                    item_cancel_check=(
                        (lambda item: item_contexts[item.index].cancelled)
                        if controlled
                        else None
                    ),
                    cancel_escalation_callback=fence_active_contexts,
                )
        finally:
            close_active_contexts()

    if run_result.callback_failures:
        details = "; ".join(
            f"index {scheduled_items[failure.source_index].index}: {failure.message}"
            for failure in run_result.callback_failures
        )
        raise OutputDirectoryError(f"could not build complete batch results: {details}")
    if len(records) != len(queries):
        raise OutputDirectoryError("batch runner did not produce one result per input")
    ordered_records = [records[index] for index in sorted(records)]
    body = "".join(
        f"{serialize_manifest_record(record)}\n" for record in ordered_records
    )
    try:
        ArtifactStore.from_download_dir(output_dir).write_text_file(
            requested_results_path,
            body,
            overwrite=overwrite,
        )
    except FileExistsError as exc:
        raise OutputOverwriteRequired(
            f"refusing to overwrite existing batch results: {requested_results_path}; "
            "pass a new --batch-results path or rerun with --overwrite"
        ) from exc
    fanout_indexes = {
        item.index for duplicates in duplicates_by_owner.values() for item in duplicates
    }
    scheduler_queue_seconds = sum(
        result.submitted_at - queued_at
        for batch, queued_at in (
            (prepared_lanes, identity_queued_at),
            (run_result, fetch_queued_at),
        )
        for result in batch.results
        if result.submitted_at is not None and result.item.index not in fanout_indexes
    )
    progress.emit(
        "run_finished",
        0,
        scheduler_queue_seconds=scheduler_queue_seconds + slot_queue_seconds,
        profile_queue_seconds=profile_queue_seconds,
        browser_execution_seconds=browser_execution_seconds,
        browser_startup_seconds=browser_startup_seconds,
        batch_results_path=str(requested_results_path.resolve()),
    )
    return exit_code_for_batch_results(ordered_records)


def _resolve_fetch_output_dir(
    options: FetchExecutionOptions, runtime_env: Mapping[str, str]
) -> Path:
    configured = options.output_plan.output_dir
    if configured is not None:
        base_dir = configured
    elif options.preset in {"cacheable_read", "archive"}:
        base_dir = resolve_cli_download_dir(runtime_env)
    else:
        base_dir = Path(tempfile.mkdtemp(prefix="paper-fetch-read-"))
    return base_dir.expanduser().resolve()


def run_single_fetch_command(command: SingleFetchCommand) -> int:
    """Execute a validated single-paper CLI fetch command."""

    options = command.options
    archive = None
    if options.reuse_manifest:
        try:
            archive = SupplementaryArchive.load(options.reuse_manifest, command.query)
        except (OSError, ValueError) as exc:
            raise CliUsageError(f"--reuse-manifest: {exc}", command="fetch") from exc
    manifest_deps = DEFAULT_MANIFEST_BUILDER_DEPENDENCIES
    manifest_run_id = manifest_deps.uuid_factory()
    manifest_tool_version = package_version()
    manifest_started_at = manifest_deps.clock()
    progress: FetchProgress | None = None
    output_dir: Path | None = None
    context: RuntimeContext | None = None
    try:
        runtime_env = build_runtime_env()
        output_dir = _resolve_fetch_output_dir(options, runtime_env)
        prepare_output_dir(output_dir)
        delivery_dir = (
            run_receipt_directory(output_dir, manifest_run_id) / "1"
            if _persistent_paper(options)
            else None
        )
        progress = FetchProgress(
            options.progress,
            manifest_run_id,
            1,
            receipt_dir=run_receipt_directory(output_dir, manifest_run_id)
            if options.output_plan.deliver_files
            else None,
        )
        progress.start()
        if options.control_stdin:
            progress.start_control()
        with RuntimeContext(
            env=runtime_env,
            download_dir=(
                delivery_dir
                if delivery_dir is not None and options.artifact_mode != "none"
                else output_dir
            ),
            artifact_mode=options.artifact_mode,
            asset_profile=options.asset_profile,
            cancel_check=lambda: progress.is_cancelled(1),
            progress_callback=lambda event, data: progress.emit(event, 1, **data),
        ) as context:
            if archive is not None:
                context.set_session_cache(
                    ("supplementary-reuse", expected_doi_from_query(command.query)),
                    archive,
                    copy_value=False,
                )
            with _cooperative_batch_cancel(progress.cancel_all, context.close):
                result = run_single_fetch(
                    options,
                    query=command.query,
                    output_dir=output_dir,
                    runtime_env=runtime_env,
                    context=context,
                    delivery_dir=delivery_dir,
                    deps=manifest_deps,
                )
        with progress.lock:
            if progress.is_cancelled(1):
                raise RequestCancelledError("Request cancelled.")
            if command.manifest and result.conflict is None:
                _validate_single_manifest_target(command.manifest, result)
            record = _build_cli_manifest_record(
                CliManifestBuildContext(
                    options=options,
                    output_dir=output_dir,
                    run_id=manifest_run_id,
                    tool_version=manifest_tool_version,
                    deps=manifest_deps,
                ),
                CliManifestAttempt(
                    index=1,
                    query=command.query,
                    started_at=manifest_started_at,
                    completed_at=manifest_deps.clock(),
                ),
                result=result,
                requested_manifest=command.manifest
                if result.conflict is None
                else None,
            )
            progress.complete(1, lambda _cancelled: record)
        if result.conflict is not None:
            sys.stderr.write(
                json.dumps(_error_payload(result.conflict), ensure_ascii=False) + "\n"
            )
        return int(not target_satisfied(record))
    except Exception as exc:
        if output_dir is not None:
            record = _write_single_failure_manifest(
                command,
                exc,
                output_dir=output_dir,
                run_id=manifest_run_id,
                tool_version=manifest_tool_version,
                started_at=manifest_started_at,
                deps=manifest_deps,
                progress=progress,
                archive_source=_archive_after_fetch_failure(
                    options,
                    output_dir,
                    expected_doi_from_query(command.query),
                    exc,
                    manifest_deps,
                ),
                diagnostic_artifacts=context.diagnostic_artifacts if context else (),
            )
            if record.archive_fallback is not None:
                return 0
        if isinstance(exc, (OutputDirectoryError, PaperFetchFailure, ProviderFailure)):
            sys.stderr.write(json.dumps(_error_payload(exc), ensure_ascii=False) + "\n")
            return 1
        if isinstance(exc, RequestCancelledError):
            return 1
        raise


def run_batch_fetch_command(command: BatchFetchCommand) -> int:
    """Execute a validated batch CLI fetch command."""

    manifest_deps = DEFAULT_MANIFEST_BUILDER_DEPENDENCIES
    try:
        runtime_env = build_runtime_env()
        output_dir = _resolve_fetch_output_dir(command.options, runtime_env)
        prepare_output_dir(output_dir)
        return run_batch_fetch(
            command,
            output_dir=output_dir,
            runtime_env=runtime_env,
            manifest_deps=manifest_deps,
        )
    except (OutputDirectoryError, PaperFetchFailure, ProviderFailure) as exc:
        sys.stderr.write(json.dumps(_error_payload(exc), ensure_ascii=False) + "\n")
        return 1
    except RequestCancelledError:
        return 1

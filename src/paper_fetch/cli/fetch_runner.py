"""Single and batch paper fetch runners and interactive AMS authentication."""

from __future__ import annotations

import json
import os
import select
import sys
import tempfile
import time
from collections.abc import Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from importlib import import_module
from pathlib import Path
from typing import Any
from uuid import UUID

from ..auth import (
    AuthCancelledError,
    ams_auth_coordination,
    ams_profile_path,
    authenticate_provider_profile,
    require_ams_auth,
    verified_ams_auth_digest,
)
from ..config import build_runtime_env, resolve_cli_download_dir
from ..delivery.archive import (
    ArchiveIndex,
)
from ..delivery.batch import (
    CliFetchOutcome,
    build_batch_record,
    publish_batch,
    resumable_record,
    reusable_papers,
)
from ..delivery.batch_summary import DENIAL_CODES, fetch_rows, write_summary
from ..delivery.contracts import (
    FetchExecutionOptions,
    OutputDirectoryError,
    OutputOverwriteRequired,
)
from ..delivery.manifest_io import (
    CliManifestAttempt,
    CliManifestBuildContext,
    SingleFetchResult,
    _build_cli_manifest_record,
    _error_payload,
    _validate_single_manifest_target,
    prepare_output_dir,
)
from ..delivery.output import (
    _archive_after_fetch_failure,
    _persistent_paper,
    deliver_output,
)
from ..delivery.receipts import run_receipt_directory, target_satisfied
from ..delivery.supplementary_reuse import SupplementaryArchive
from ..http import RequestCancelledError
from ..http.transport import request_cancel_check
from ..manifest import (
    DEFAULT_MANIFEST_BUILDER_DEPENDENCIES,
    ManifestBuilderDependencies,
    ManifestRecord,
)
from ..models.schema import FetchEnvelope
from ..providers.base import ProviderFailure
from ..reason_codes import AUTH_REQUIRED, ERROR, RATE_LIMITED
from ..runtime import RuntimeContext
from ..service import fetch_paper
from ..version import package_version
from ..workflow.batch_routing import (
    CliBatchItem,
    expected_doi_from_query,
    initial_provider_lane,
    provider_lane_from_resolved,
)
from ..workflow.batch_runner import (
    BatchFailure,
    BatchItemResult,
)
from ..workflow.batch_session import BatchExecutionSession
from ..workflow.execution_slots import profile_wait
from ..workflow.resolution import resolve_query_with_session_cache
from ..workflow.types import PaperFetchFailure
from .commands import (
    BatchFetchCommand,
    CliUsageError,
    SingleFetchCommand,
)
from .manifest_io import (
    _write_single_failure_manifest,
    emit_receipt,
)
from .progress import FetchProgress, _cooperative_batch_cancel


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
    control_stdin: bool,
    context: RuntimeContext,
    *,
    site_failure: PaperFetchFailure | None = None,
    auth_failures: dict[Path, Exception] | None = None,
) -> None:
    context.raise_if_cancelled()
    env = context.env or {}
    interactive = not control_stdin and sys.stdin.isatty()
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
    lane = initial_provider_lane(query, expected_doi_from_query(query))
    if lane in {"ams", "generic"}:
        resolved = resolve_query_with_session_cache(query, context=context)
        if provider_lane_from_resolved(resolved) == "ams":
            _ensure_cli_ams_auth(options.control_stdin, context)
    context.set_session_cache(("cli", "auth-checked", query), True)


def run_single_fetch(
    options: FetchExecutionOptions,
    *,
    query: str,
    output_dir: Path,
    context: RuntimeContext,
    auth_failures: dict[Path, Exception] | None = None,
    delivery_dir: Path | None = None,
    archive_index: ArchiveIndex | None = None,
    deps: ManifestBuilderDependencies = DEFAULT_MANIFEST_BUILDER_DEPENDENCIES,
) -> SingleFetchResult:
    context.raise_if_cancelled()
    context.save_source_snapshot = options.save_source_snapshot
    if delivery_dir is not None and options.artifact_mode != "none":
        delivery_dir.mkdir(parents=True, exist_ok=True)
    if options.target == "supplementary":
        _ensure_cli_query_auth(options, query=query, context=context)
    if (
        options.reuse_existing
        and options.target == "paper"
        and options.asset_profile != "none"
        and options.artifact_mode != "none"
        and delivery_dir is not None
    ):
        from ..delivery.image_reuse import ImageReuse

        context.set_session_cache(
            ("image-reuse",),
            ImageReuse(
                archive_index or ArchiveIndex(output_dir),
                options.require_full_size_body_assets,
            ),
            copy_value=False,
        )

    def fetch() -> FetchEnvelope:
        return fetch_paper(
            query,
            target=options.target,
            modes={"article", "markdown"},
            strategy=options.strategy,
            render=options.render,
            context=context,
        )

    try:
        envelope = fetch()
    except PaperFetchFailure as exc:
        if (
            options.target != "paper"
            or exc.status != AUTH_REQUIRED
            or exc.diagnostics.provider != "ams"
        ):
            raise
        _ensure_cli_ams_auth(
            options.control_stdin,
            context,
            site_failure=exc,
            auth_failures=auth_failures,
        )
        context.reset_request_deadline()
        context.browser_deadline_monotonic = None
        envelope = fetch()
    context.raise_if_cancelled()
    context.report_progress("stage", stage="writing")
    return deliver_output(
        options,
        envelope,
        emit=sys.stdout.write,
        query=query,
        output_dir=output_dir,
        context=context,
        delivery_dir=delivery_dir,
        deps=deps,
        archive_index=archive_index,
    )


def _run_batch_item(
    item: CliBatchItem,
    *,
    options: FetchExecutionOptions,
    output_dir: Path,
    context: RuntimeContext,
    deps: ManifestBuilderDependencies,
    auth_failures: dict[Path, Exception],
    delivery_dir: Path | None,
    archive_index: ArchiveIndex | None,
) -> CliFetchOutcome:
    started_at = deps.clock()
    token = request_cancel_check.set(context.cancel_check)
    try:
        if item.resolution_failure is not None:
            context.raise_if_cancelled()
            raise item.resolution_failure
        if item.lane_key == "ams" and options.target == "supplementary":
            context.raise_if_cancelled()
            path = ams_profile_path(context.env or {})
            if (failure := auth_failures.get(path)) is not None:
                raise failure
            try:
                _ensure_cli_ams_auth(options.control_stdin, context)
            except Exception as exc:
                if not isinstance(exc, RequestCancelledError) or isinstance(
                    exc, AuthCancelledError
                ):
                    auth_failures[path] = exc
                raise
            context.set_session_cache(("cli", "auth-checked", item.query), True)
        context.reset_request_deadline()
        with context.fetch_browser_preparation():
            result = run_single_fetch(
                options,
                query=item.query,
                output_dir=output_dir,
                context=context,
                auth_failures=auth_failures,
                delivery_dir=delivery_dir,
                archive_index=archive_index,
                deps=deps,
            )
    except Exception as exc:  # noqa: BLE001 - every batch input gets a terminal record.
        return CliFetchOutcome(
            started_at=started_at,
            completed_at=deps.clock(),
            error=exc,
            archive_source=_archive_after_fetch_failure(
                options, output_dir, item.canonical_doi, exc, deps, archive_index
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
    )


def _denial_guard(threshold: int):
    consecutive: dict[str, int] = {}

    def observe(
        result: BatchItemResult[CliBatchItem, CliFetchOutcome],
    ) -> BatchFailure | None:
        item, outcome = result.item, result.value
        lane = item.lane_key
        if (
            lane == "generic"
            or not item.canonical_doi
            or not outcome
            or outcome.archive_source
        ):
            consecutive[lane] = 0
            return None
        envelope = outcome.result.envelope if outcome.result else None
        events = envelope.trace if envelope else getattr(outcome.error, "trace", ())
        error = outcome.error
        denied = not (
            envelope and (envelope.quality.has_fulltext or envelope.target != "paper")
        ) and (
            getattr(error, "code", None) in DENIAL_CODES
            or getattr(error, "status", None) in DENIAL_CODES
            or any(
                e.code in DENIAL_CODES and e.provider in (None, lane) for e in events
            )
        )
        consecutive[lane] = consecutive.get(lane, 0) + 1 if denied else 0
        if consecutive[lane] >= threshold:
            return BatchFailure(
                "provider_access_paused",
                f"Paused {lane} after {threshold} consecutive access denials.",
            )
        return None

    return observe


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
    queries = command.queries
    deps = manifest_deps or DEFAULT_MANIFEST_BUILDER_DEPENDENCIES
    active_run_id = run_id or deps.uuid_factory()
    requested_results_path = (
        Path(command.batch_results)
        if command.batch_results
        else output_dir / f"batch-results.{active_run_id}.jsonl"
    )
    effective_tool_version = tool_version or package_version()
    if (
        command.batch_summary
        and command.batch_summary.exists()
        and not options.output_plan.overwrite
    ):
        raise OutputOverwriteRequired(
            f"Batch summary already exists: {command.batch_summary}"
        )
    resolved_dois = {}
    if requested_results_path.exists() and not options.output_plan.overwrite:
        raise OutputOverwriteRequired(
            f"refusing to overwrite existing batch results: {requested_results_path}; "
            "pass a new --batch-results path or rerun with --overwrite"
        )

    progress = FetchProgress(
        options.progress,
        active_run_id,
        len(queries),
        receipt_dir=run_receipt_directory(output_dir, active_run_id),
        batch=True,
    )
    controlled = options.control_stdin
    items = []
    for index, query in enumerate(queries, start=1):
        doi = expected_doi_from_query(query)
        items.append(
            CliBatchItem(
                index, query, initial_provider_lane(query, doi), canonical_doi=doi
            )
        )
    cancel_event = progress.cancel_all
    pause_event = progress.pause_event
    assert pause_event is not None
    archive_run_dir = (
        run_receipt_directory(output_dir, active_run_id)
        if _persistent_paper(options)
        else None
    )
    archive_index = ArchiveIndex(output_dir) if archive_run_dir is not None else None

    with (
        RuntimeContext(
            env=runtime_env,
            download_dir=output_dir,
            artifact_mode=options.artifact_mode,
            cancel_check=cancel_event.is_set,
        ) as batch_context,
        batch_context.fetch_browser_preparation(),
    ):
        session = BatchExecutionSession(
            batch_context,
            asset_profile=options.asset_profile,
            cancelled=progress.is_cancelled,
            report=progress.emit,
            share_navigation=options.target == "paper"
            and options.asset_profile == "none",
            download_dir_for_item=(
                (lambda item: archive_run_dir / str(item.index))
                if archive_run_dir is not None and options.artifact_mode != "none"
                else None
            ),
        )
        pending: dict[int, Future[ManifestRecord]] = {}
        try:
            with (
                _cooperative_batch_cancel(
                    cancel_event, session.close, pause_event=pause_event
                ),
                ThreadPoolExecutor(
                    max_workers=1, thread_name_prefix="paper-delivery"
                ) as executor,
            ):
                progress.start()
                if controlled:
                    progress.start_control()

                delivery = CliManifestBuildContext(
                    options,
                    output_dir,
                    active_run_id,
                    effective_tool_version,
                    deps,
                    emit_receipt,
                    batch=True,
                )

                def submit(
                    item: CliBatchItem,
                    *,
                    result: BatchItemResult[CliBatchItem, CliFetchOutcome]
                    | None = None,
                    previous: ManifestRecord | None = None,
                ) -> None:
                    def build(cancelled: bool) -> ManifestRecord:
                        return build_batch_record(
                            delivery,
                            item,
                            cancelled=cancelled,
                            result=result,
                            previous=previous,
                        )

                    resolved_dois[item.index] = item.canonical_doi
                    pending[item.index] = executor.submit(
                        progress.complete, item.index, build
                    )

                if command.resume_run is not None or options.reuse_existing:
                    existing = (
                        reusable_papers(
                            delivery,
                            {
                                item.canonical_doi
                                for item in items
                                if item.canonical_doi
                            },
                        )
                        if options.reuse_existing
                        else {}
                    )
                    for item in items:
                        if cancel_event.is_set() or pause_event.is_set():
                            break
                        previous = (
                            resumable_record(delivery, command.resume_run, item)
                            if command.resume_run is not None
                            else existing.get(item.canonical_doi or "")
                        )
                        if previous is not None and not pause_event.is_set():
                            submit(item, previous=previous)

                stats = session.execute(
                    [item for item in items if item.index not in pending],
                    fetch=lambda item, context: _run_batch_item(
                        item,
                        options=options,
                        output_dir=output_dir,
                        context=context,
                        deps=deps,
                        auth_failures=session.auth_failures,
                        archive_index=archive_index,
                        delivery_dir=archive_run_dir / str(item.index)
                        if archive_run_dir is not None
                        else None,
                    ),
                    classify=_classify_batch_outcome,
                    lane_pause=_denial_guard(command.stop_after_denials)
                    if command.stop_after_denials and options.target == "paper"
                    else None,
                    complete=lambda result: submit(result.item, result=result),
                    max_workers=command.batch_concurrency,
                    cancel_event=cancel_event,
                    pause_event=pause_event,
                    controlled=controlled,
                )
                for index, future in pending.items():
                    try:
                        future.result()
                    except Exception as exc:
                        raise OutputDirectoryError(
                            f"could not build complete batch results: index {index}: {exc}"
                        ) from exc
        finally:
            session.close()
    ordered_records = publish_batch(
        delivery, requested_results_path, progress.terminal, len(queries)
    )
    if command.batch_summary:
        duplicates = {
            member.index for group in session.duplicates.values() for member in group
        }
        write_summary(
            command.batch_summary,
            fetch_rows(ordered_records, output_dir, duplicates, resolved_dois),
            overwrite=options.output_plan.overwrite,
        )
    progress.emit(
        "run_finished",
        0,
        **stats,
        batch_results_path=str(requested_results_path.resolve()),
    )
    return int(any(not target_satisfied(record) for record in ordered_records))


def _resolve_fetch_output_dir(
    options: FetchExecutionOptions, runtime_env: Mapping[str, str]
) -> Path:
    configured = options.output_plan.output_dir
    if configured is not None:
        base_dir = configured
    elif options.preset == "archive":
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
    delivery: CliManifestBuildContext | None = None
    context: RuntimeContext | None = None
    try:
        runtime_env = build_runtime_env()
        output_dir = _resolve_fetch_output_dir(options, runtime_env)
        delivery = CliManifestBuildContext(
            options=options,
            emit_receipt=emit_receipt,
            output_dir=output_dir,
            run_id=manifest_run_id,
            tool_version=manifest_tool_version,
            deps=manifest_deps,
        )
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
            receipt_dir=run_receipt_directory(output_dir, manifest_run_id),
        )
        progress.start()
        plan = options.output_plan
        if (
            plan.output_format == "markdown"
            and Path(plan.output).suffix.lower() == ".json"
        ):
            message = (
                "--output writes Markdown to this .json file. Use --format json for "
                "article JSON. To save the receipt, omit --output and redirect stdout "
                "to receipt.json."
            )
            if progress.mode == "jsonl":
                progress.emit("warning", 1, message=message)
            else:
                sys.stderr.write(message + "\n")
        if options.control_stdin:
            progress.start_control()
        if options.reuse_existing and (doi := expected_doi_from_query(command.query)):
            previous = reusable_papers(delivery, {doi}).get(doi)
            if previous is not None:
                item = CliBatchItem(
                    index=1,
                    query=command.query,
                    lane_key=initial_provider_lane(command.query, doi),
                    canonical_doi=doi,
                )
                record = progress.complete(
                    1,
                    lambda cancelled: build_batch_record(
                        delivery, item, cancelled=cancelled, previous=previous
                    ),
                )
                return int(not target_satisfied(record))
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
                token = request_cancel_check.set(context.cancel_check)
                try:
                    with context.fetch_browser_preparation():
                        result = run_single_fetch(
                            options,
                            query=command.query,
                            output_dir=output_dir,
                            context=context,
                            delivery_dir=delivery_dir,
                            deps=manifest_deps,
                        )
                finally:
                    request_cancel_check.reset(token)

        def complete_single(cancelled: bool) -> ManifestRecord:
            if cancelled:
                raise RequestCancelledError("Request cancelled.")
            if command.manifest and result.conflict is None:
                _validate_single_manifest_target(command.manifest, result)
            return _build_cli_manifest_record(
                delivery,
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

        record = progress.complete(1, complete_single)
        if result.conflict is not None:
            sys.stderr.write(
                json.dumps(_error_payload(result.conflict), ensure_ascii=False) + "\n"
            )
        return int(not target_satisfied(record))
    except Exception as exc:
        if delivery is not None:
            record = _write_single_failure_manifest(
                command,
                exc,
                delivery=delivery,
                started_at=manifest_started_at,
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

    try:
        runtime_env = build_runtime_env()
        output_dir = _resolve_fetch_output_dir(command.options, runtime_env)
        prepare_output_dir(output_dir)
        return run_batch_fetch(
            command,
            output_dir=output_dir,
            runtime_env=runtime_env,
        )
    except (OutputDirectoryError, PaperFetchFailure, ProviderFailure) as exc:
        sys.stderr.write(json.dumps(_error_payload(exc), ensure_ascii=False) + "\n")
        return 1
    except RequestCancelledError:
        return 1

"""Envelope serialization, output writing, and CLI manifest construction."""

from __future__ import annotations

import sys
import tempfile
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from ..delivery.manifest_io import CliManifestAttempt as CliManifestAttempt
from ..delivery.manifest_io import CliManifestBuildContext as CliManifestBuildContext
from ..delivery.manifest_io import SingleFetchResult as SingleFetchResult
from ..delivery.manifest_io import _aborted_error_payload as _aborted_error_payload
from ..delivery.manifest_io import (
    _build_cli_manifest_record as _build_cli_manifest_record,
)
from ..delivery.manifest_io import _error_payload as _error_payload
from ..delivery.manifest_io import (
    _formatted_output_filename as _formatted_output_filename,
)
from ..delivery.manifest_io import (
    _manifest_output_artifacts as _manifest_output_artifacts,
)
from ..delivery.manifest_io import (
    _manifest_request_parameters as _manifest_request_parameters,
)
from ..delivery.manifest_io import _same_output_path as _same_output_path
from ..delivery.manifest_io import (
    _validate_single_manifest_target as _validate_single_manifest_target,
)
from ..delivery.manifest_io import _write_cli_receipt as _write_cli_receipt
from ..delivery.manifest_io import (
    _write_single_cli_manifest as _write_single_cli_manifest,
)
from ..delivery.manifest_io import acceptance_request as acceptance_request
from ..delivery.manifest_io import prepare_output_dir as prepare_output_dir
from ..delivery.manifest_io import (
    save_formatted_output_copy as save_formatted_output_copy,
)
from ..delivery.manifest_io import save_markdown_to_disk as save_markdown_to_disk
from ..delivery.manifest_io import serialize_envelope as serialize_envelope
from ..delivery.manifest_io import write_output as write_output
from ..delivery.receipts import (
    run_receipt_directory,
    target_satisfied,
)
from ..http import RequestCancelledError
from ..manifest import (
    ManifestBuilderDependencies,
    ManifestRecord,
)
from .commands import (
    ManifestTargetConflict,
    ManifestWriteError,
    OutputOverwriteRequired,
    SingleFetchCommand,
)
from .progress import FetchProgress


def emit_receipt(line: str) -> None:
    sys.stdout.write(line)
    sys.stdout.flush()


def _write_single_failure_manifest(
    command: SingleFetchCommand,
    error: Exception,
    *,
    output_dir: Path,
    run_id: UUID,
    tool_version: str,
    started_at: datetime,
    deps: ManifestBuilderDependencies,
    progress: FetchProgress | None = None,
    archive_source: tuple[ManifestRecord, Path] | None = None,
    diagnostic_artifacts: Sequence[Mapping[str, Any]] = (),
) -> ManifestRecord:
    if progress is None:
        output_dir = Path(tempfile.mkdtemp(prefix="paper-fetch-failure-"))
        progress = FetchProgress(
            command.options.progress,
            run_id,
            1,
            receipt_dir=run_receipt_directory(output_dir, run_id)
            if command.options.output_plan.deliver_files
            else None,
        )
        progress.start()

    def build(cancelled: bool) -> ManifestRecord:
        failure = RequestCancelledError("Request cancelled.") if cancelled else error
        record = _build_cli_manifest_record(
            CliManifestBuildContext(
                options=command.options,
                emit_receipt=emit_receipt,
                output_dir=output_dir,
                run_id=run_id,
                tool_version=tool_version,
                deps=deps,
            ),
            CliManifestAttempt(
                index=1,
                query=command.query,
                started_at=started_at,
                completed_at=deps.clock(),
            ),
            error=failure,
            aborted=isinstance(failure, RequestCancelledError),
            archive_source=None if cancelled else archive_source,
            diagnostic_artifacts=diagnostic_artifacts,
        )
        if command.manifest and not isinstance(
            failure,
            (ManifestWriteError, ManifestTargetConflict, OutputOverwriteRequired),
        ):
            _write_single_cli_manifest(
                command.manifest,
                record,
                overwrite=command.options.output_plan.overwrite,
            )
        return record

    return progress.complete(1, build)


def exit_code_for_batch_results(results: Sequence[ManifestRecord]) -> int:
    return int(any(not target_satisfied(item) for item in results))

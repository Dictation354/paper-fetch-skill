"""Envelope serialization, output writing, and CLI manifest construction."""

from __future__ import annotations

import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from ..delivery.contracts import (
    ManifestTargetConflict,
    ManifestWriteError,
    OutputOverwriteRequired,
)
from ..delivery.manifest_io import (
    CliManifestAttempt,
    CliManifestBuildContext,
    _build_cli_manifest_record,
    _write_single_cli_manifest,
)
from ..delivery.receipts import run_receipt_directory
from ..http import RequestCancelledError
from ..manifest import ManifestRecord
from .commands import SingleFetchCommand
from .progress import FetchProgress


def emit_receipt(line: str) -> None:
    sys.stdout.write(line)
    sys.stdout.flush()


def _write_single_failure_manifest(
    command: SingleFetchCommand,
    error: Exception,
    *,
    delivery: CliManifestBuildContext,
    started_at: datetime,
    progress: FetchProgress | None = None,
    archive_source: tuple[ManifestRecord, Path] | None = None,
    diagnostic_artifacts: Sequence[Mapping[str, Any]] = (),
) -> ManifestRecord:
    if progress is None:
        delivery = replace(
            delivery, output_dir=Path(tempfile.mkdtemp(prefix="paper-fetch-failure-"))
        )
        progress = FetchProgress(
            command.options.progress,
            delivery.run_id,
            1,
            receipt_dir=run_receipt_directory(delivery.output_dir, delivery.run_id),
        )
        progress.start()

    def build(cancelled: bool) -> ManifestRecord:
        failure = RequestCancelledError("Request cancelled.") if cancelled else error
        record = _build_cli_manifest_record(
            delivery,
            CliManifestAttempt(
                index=1,
                query=command.query,
                started_at=started_at,
                completed_at=delivery.deps.clock(),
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

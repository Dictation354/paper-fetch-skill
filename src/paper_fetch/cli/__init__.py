"""CLI entry point and command dispatcher for paper-fetch."""

from __future__ import annotations

import json
import signal
import sys
import threading
from typing import Any

from ..delivery.manifest_io import _error_payload
from ..providers.base import ProviderFailure
from .commands import (
    AuthCommand,
    BatchFetchCommand,
    BrowserPreflightCommand,
    CliCommand,
    CliUsageError,
    DoctorCommand,
    FetchAssetsCommand,
    LookupCommand,
    ReextractCommand,
    ResolutionCommand,
    SingleFetchCommand,
    UpdateCommand,
)
from .fetch_runner import run_batch_fetch_command, run_single_fetch_command
from .parser import _build_parser_bundle, parse_cli_command
from .subcommands import (
    run_auth_command,
    run_browser_preflight_command,
    run_doctor_command,
    run_fetch_assets_command,
    run_lookup_command,
    run_resolution_command,
    run_update_command,
)


def dispatch_command(command: CliCommand) -> int:
    """Dispatch a strongly typed CLI command to its execution handler."""

    if isinstance(command, SingleFetchCommand):
        return run_single_fetch_command(command)
    if isinstance(command, BatchFetchCommand):
        return run_batch_fetch_command(command)
    if isinstance(command, ReextractCommand):
        from .reextract import run_reextract

        return run_reextract(command)
    if isinstance(command, LookupCommand):
        return run_lookup_command(command)
    if isinstance(command, ResolutionCommand):
        return run_resolution_command(command)
    if isinstance(command, FetchAssetsCommand):
        return run_fetch_assets_command(command)
    if isinstance(command, AuthCommand):
        return run_auth_command(command)
    if isinstance(command, BrowserPreflightCommand):
        return run_browser_preflight_command(command)
    if isinstance(command, DoctorCommand):
        return run_doctor_command(command)
    if isinstance(command, UpdateCommand):
        return run_update_command(command)
    raise AssertionError(f"Unhandled CLI command: {command!r}")


def main(argv: list[str] | None = None) -> int:
    raw_args = sys.argv[1:] if argv is None else list(argv)
    parser, subparsers = _build_parser_bundle()
    try:
        command = parse_cli_command(raw_args, parser=parser)
    except CliUsageError as exc:
        target_parser = subparsers.get(exc.command, parser) if exc.command else parser
        target_parser.error(str(exc))

    previous_termination_handler = None
    install_termination_handler = (
        threading.current_thread() is threading.main_thread()
        and hasattr(signal, "SIGTERM")
    )
    if install_termination_handler:
        previous_termination_handler = signal.getsignal(signal.SIGTERM)

        def terminate(_signum: int, _frame: Any) -> None:
            raise KeyboardInterrupt

        signal.signal(signal.SIGTERM, terminate)
    try:
        return dispatch_command(command)
    except CliUsageError as exc:
        target_parser = subparsers.get(exc.command, parser) if exc.command else parser
        target_parser.error(str(exc))
    except ProviderFailure as exc:
        sys.stderr.write(json.dumps(_error_payload(exc), ensure_ascii=False) + "\n")
        return 1
    except KeyboardInterrupt:
        return 1
    finally:
        if install_termination_handler:
            signal.signal(signal.SIGTERM, previous_termination_handler)


__all__ = ["main"]

"""Strongly typed CLI command models, output planning, and CLI exceptions."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol
from uuid import UUID

from ..delivery.contracts import FetchExecutionOptions as FetchExecutionOptions
from ..delivery.contracts import FetchOutputConflict as FetchOutputConflict
from ..delivery.contracts import FetchOutputPlan as FetchOutputPlan
from ..delivery.contracts import FetchTarget as FetchTarget
from ..delivery.contracts import IncludeRefsMode as IncludeRefsMode
from ..delivery.contracts import ManifestTargetConflict as ManifestTargetConflict
from ..delivery.contracts import ManifestWriteError as ManifestWriteError
from ..delivery.contracts import OutputDirectoryError as OutputDirectoryError
from ..delivery.contracts import OutputFormat as OutputFormat
from ..delivery.contracts import OutputOverwriteRequired as OutputOverwriteRequired
from ..delivery.contracts import PresetName as PresetName
from ..delivery.contracts import ProgressMode as ProgressMode
from ..delivery.contracts import compute_output_modes as compute_output_modes
from ..models.schema import AssetProfile as AssetProfile
from ..models.schema import MaxTokensMode as MaxTokensMode
from ..models.schema import OutputMode as OutputMode
from ..models.schema import RenderOptions as RenderOptions

ResolutionMode = Literal["resolve", "check"]


class CliUsageError(ValueError):
    """Raised when CLI options violate command-specific usage rules."""

    def __init__(self, message: str, *, command: str | None = None) -> None:
        super().__init__(message)
        self.command = command


class SupportsControlStdin(Protocol):
    """Protocol for execution options carrying cooperative stdin control mode."""

    @property
    def control_stdin(self) -> bool: ...


@dataclass(frozen=True, slots=True)
class SingleFetchCommand:
    """CLI request to fetch a single paper or supplementary bundle."""

    query: str
    options: FetchExecutionOptions = FetchExecutionOptions()
    manifest: str | None = None


@dataclass(frozen=True, slots=True)
class BatchFetchCommand:
    """CLI request to fetch a batch of queries from a query file."""

    queries: tuple[str, ...]
    options: FetchExecutionOptions = FetchExecutionOptions()
    batch_concurrency: int = 1
    batch_results: str | None = None
    resume_run: UUID | None = None


@dataclass(frozen=True, slots=True)
class LookupCommand:
    """CLI request to look up a retained accepted receipt by DOI."""

    doi: str | None = None
    output_dirs: tuple[Path, ...] = ()
    queries: tuple[tuple[int, str], ...] = ()


@dataclass(frozen=True, slots=True)
class ResolutionCommand:
    """CLI request to resolve paper identity or probe full-text availability."""

    mode: ResolutionMode
    queries: tuple[str, ...]
    batch_concurrency: int = 4
    progress: ProgressMode = "none"


@dataclass(frozen=True, slots=True)
class FetchAssetsCommand:
    """CLI request to download selected paper assets without full-text fetch."""

    query: str | None = None
    manifest: Path | None = None
    asset_ids: tuple[str, ...] | None = None
    urls: tuple[str, ...] | None = None
    kind: Literal["formula", "figure", "table"] | None = None
    output_dir: str | None = None
    compact: bool = False
    overwrite: bool = False
    control_stdin: bool = False


@dataclass(frozen=True, slots=True)
class AuthCommand:
    """CLI request to run headed manual browser authentication."""

    provider: str
    url: str | None = None
    timeout_ms: int | None = None
    browser_user_agent: str | None = None


@dataclass(frozen=True, slots=True)
class BrowserPreflightCommand:
    """CLI request to run serial browser-backed provider preflight checks."""

    providers: tuple[str, ...] | None = None
    timeout_ms: int | None = None
    browser_user_agent: str | None = None
    download_dir: Path | None = None
    artifact_mode: Literal["none", "all"] = "none"


@dataclass(frozen=True, slots=True)
class DoctorCommand:
    """CLI request to inspect static configuration or provider catalog."""

    catalog: bool = False
    provider: str | None = None
    group: str | None = None
    detail: Literal["full", "compact"] = "full"
    env_file: Path | None = None
    output_json: bool = False


@dataclass(frozen=True, slots=True)
class UpdateCommand:
    """CLI request to upgrade an official installation."""


CliCommand = (
    SingleFetchCommand
    | BatchFetchCommand
    | LookupCommand
    | ResolutionCommand
    | FetchAssetsCommand
    | AuthCommand
    | BrowserPreflightCommand
    | DoctorCommand
    | UpdateCommand
)

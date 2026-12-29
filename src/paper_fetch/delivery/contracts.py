"""Fetch execution and output contracts."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Literal

from ..artifacts import ArtifactMode
from ..models.schema import AssetProfile, MaxTokensMode, OutputMode, RenderOptions
from ..workflow.types import FetchStrategy

FetchTarget = Literal["paper", "supplementary"]
IncludeRefsMode = Literal["none", "top10", "all"]
OutputFormat = Literal["markdown", "json", "both"]
PresetName = Literal["temporary_read", "archive"]
ProgressMode = Literal["auto", "text", "jsonl", "none"]


class OutputDirectoryError(Exception):
    """Raised when the CLI output directory cannot be prepared."""


class ManifestWriteError(OutputDirectoryError):
    """Raised when an explicitly requested CLI manifest cannot be written."""


class ManifestTargetConflict(OutputDirectoryError):
    """Raised when a manifest would overwrite a recorded output artifact."""


class OutputOverwriteRequired(OutputDirectoryError):
    """Raised when replacing an existing final artifact needs permission."""


class FetchOutputConflict(OutputOverwriteRequired):
    """A fetched result could not be written over an existing artifact."""


@dataclass(frozen=True, slots=True)
class FetchOutputPlan:
    """Resolved output destination and artifact writing flags for fetch."""

    output_format: OutputFormat = "markdown"
    output: str = "-"
    output_is_explicit: bool = False
    output_dir: Path | None = None
    save_output_copy: bool = False
    save_markdown_to_disk: bool = False
    overwrite: bool = False

    @property
    def primary_output_to_output_dir(self) -> bool:
        return not self.output_is_explicit


@dataclass(frozen=True)
class FetchExecutionOptions:
    """Resolved shared execution options for single and batch fetch commands."""

    preset: PresetName = "temporary_read"
    target: FetchTarget = "paper"
    artifact_mode: ArtifactMode = "none"
    asset_profile: AssetProfile = "none"
    include_refs: IncludeRefsMode = "all"
    max_tokens: MaxTokensMode = "full_text"
    require_local_body_assets: bool = False
    require_full_size_body_assets: bool = False
    progress: ProgressMode = "auto"
    control_stdin: bool = False
    output_plan: FetchOutputPlan = FetchOutputPlan()
    reuse_manifest: Path | None = None
    reuse_existing: bool = False
    save_source_snapshot: bool = False

    @cached_property
    def strategy(self) -> FetchStrategy:
        return FetchStrategy(
            allow_metadata_only_fallback=True,
            asset_profile=self.asset_profile,
            require_local_body_assets=self.require_local_body_assets,
            require_full_size_body_assets=self.require_full_size_body_assets,
        )

    @cached_property
    def render(self) -> RenderOptions:
        return RenderOptions(
            include_refs=self.include_refs,
            asset_profile=self.asset_profile,
            max_tokens=self.max_tokens,
        )


def compute_output_modes(plan: FetchOutputPlan) -> set[OutputMode]:
    """Compute requested acceptance modes from the resolved output plan."""

    modes: set[OutputMode] = (
        {"markdown"} if plan.output_format == "markdown" else {"article"}
    )
    # Writing Markdown to a file or saving an extra Markdown copy needs the
    # structured article payload so we can rewrite local asset links relative
    # to the target path and decide whether full text was actually usable.
    if plan.output_format == "markdown" and (
        plan.output != "-" or plan.save_output_copy or plan.primary_output_to_output_dir
    ):
        modes.add("article")
    if plan.output_format == "both" or plan.save_markdown_to_disk:
        modes.add("markdown")
    if plan.save_markdown_to_disk:
        modes.add("article")
    return modes

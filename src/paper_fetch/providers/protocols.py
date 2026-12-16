"""Structural provider capability protocols."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from ..artifacts import ArtifactStore
from ..metadata.types import ProviderMetadata
from ..models.schema import AssetProfile
from ..runtime import RuntimeContext
from .base import (
    ProviderFetchResult,
)


class LandingProbeProvider(Protocol):
    def probe_landing(self, doi: str, context: RuntimeContext) -> tuple[str, str]: ...


@runtime_checkable
class MetadataProvider(Protocol):
    def fetch_metadata(self, query: Mapping[str, str | None]) -> ProviderMetadata: ...


@runtime_checkable
class FulltextProvider(Protocol):
    def fetch_result(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        output_dir: Path | None,
        *,
        asset_profile: AssetProfile = "none",
        artifact_store: ArtifactStore | None = None,
        context: RuntimeContext | None = None,
    ) -> ProviderFetchResult: ...

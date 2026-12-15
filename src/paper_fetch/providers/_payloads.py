"""Shared helpers for typed provider payload construction."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..models.schema import Section
from ..reason_codes import PDF_FALLBACK
from ..tracing import TraceEvent, download_event
from ..utils import normalize_text
from .base import (
    ProviderArtifacts,
    ProviderClient,
    ProviderContent,
    ProviderFailure,
    RawFulltextPayload,
)


def provider_failure_diagnostics(
    failure: ProviderFailure | None,
) -> dict[str, Any] | None:
    if failure is None:
        return None
    diagnostics: dict[str, Any] = {"code": failure.code, "message": failure.message}
    return diagnostics


def build_provider_payload(  # noqa: PLR0913 - explicit typed payload boundary
    *,
    provider: str,
    route_kind: str,
    route_name: str | None = None,
    source_url: str,
    content_type: str,
    body: bytes,
    markdown_text: str | None = None,
    body_sections: list[Section] | None = None,
    merged_metadata: Mapping[str, Any] | None = None,
    diagnostics: Mapping[str, Any] | None = None,
    reason: str | None = None,
    fetcher: str | None = None,
    browser_context_seed: Mapping[str, Any] | None = None,
    suggested_filename: str | None = None,
    html_failure_reason: str | None = None,
    html_failure_message: str | None = None,
    extracted_assets: list[dict[str, Any]] | None = None,
    warnings: list[str] | None = None,
    trace_events: list[TraceEvent] | tuple[TraceEvent, ...] | None = None,
    needs_local_copy: bool = False,
) -> RawFulltextPayload:
    content = ProviderContent(
        route_kind=route_kind,
        source_url=source_url,
        content_type=content_type,
        body=body,
        route_name=route_name,
        markdown_text=markdown_text,
        body_sections=body_sections,
        merged_metadata=dict(merged_metadata)
        if isinstance(merged_metadata, Mapping)
        else None,
        diagnostics=dict(diagnostics or {}),
        reason=reason,
        fetcher=fetcher,
        browser_context_seed=dict(browser_context_seed or {}),
        suggested_filename=suggested_filename,
        html_failure_reason=html_failure_reason,
        html_failure_message=html_failure_message,
        extracted_assets=[dict(item) for item in (extracted_assets or [])],
        needs_local_copy=needs_local_copy,
    )
    return RawFulltextPayload(
        provider=provider,
        content=content,
        warnings=list(warnings or []),
        trace=list(trace_events or []),
    )


def pdf_fallback_artifacts(
    self: ProviderClient,
    raw_payload: RawFulltextPayload,
    *,
    downloaded_assets: list[Mapping[str, Any]] | None = None,
    asset_failures: list[Mapping[str, Any]] | None = None,
) -> ProviderArtifacts:
    artifacts = ProviderClient.describe_artifacts(
        self,
        raw_payload,
        downloaded_assets=downloaded_assets,
        asset_failures=asset_failures,
    )
    content = raw_payload.content
    if normalize_text(content.route_kind).lower() != PDF_FALLBACK:
        return artifacts
    pdf_assets = content.extracted_assets
    return ProviderArtifacts(
        assets=[*artifacts.assets, *pdf_assets],
        asset_failures=artifacts.asset_failures,
        allow_related_assets=False,
        text_only=not pdf_assets,
        skip_trace=[]
        if pdf_assets
        else [download_event(f"{self.name}_assets_skipped_text_only")],
    )


__all__ = [
    "build_provider_payload",
    "pdf_fallback_artifacts",
    "provider_failure_diagnostics",
]

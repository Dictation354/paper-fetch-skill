"""Shared helpers for typed provider payload construction."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from ..models.schema import Section, SourceKind
from ..publisher_identity import normalize_doi
from ..reason_codes import PDF_FALLBACK
from ..tracing import TraceEvent, download_event, fulltext_event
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


def xml_article_from_payload(
    metadata: Mapping[str, Any],
    raw_payload: RawFulltextPayload,
    *,
    source: SourceKind,
    provider_label: str,
    empty_warning: str,
    downloaded_assets: list[Mapping[str, Any]] | None,
    asset_failures: list[Mapping[str, Any]] | None,
    prepare_sections: Callable[..., list[Section] | None] | None = None,
):
    """Assemble retained XML sections and extraction evidence without reparsing."""
    from ..extraction.html.assets import merge_extracted_and_downloaded_assets
    from ..models.builders import article_from_markdown, metadata_only_article

    content = raw_payload.content
    merged = content.merged_metadata
    article_metadata = dict(merged if merged is not None else metadata)
    doi = normalize_doi(str(article_metadata.get("doi") or metadata.get("doi") or ""))
    trace = list(raw_payload.trace) or [
        fulltext_event(raw_payload.provider, "ok", route="xml")
    ]
    warnings = list(raw_payload.warnings)
    if asset_failures:
        warnings.append(
            f"{provider_label} related assets were only partially downloaded ({len(asset_failures)} failed)."
        )

    markdown_text = str(content.markdown_text or "")
    if not markdown_text and content.body_sections is None:
        warnings.append(empty_warning)
        return metadata_only_article(
            source=source,
            metadata=article_metadata,
            doi=doi or None,
            warnings=warnings,
            trace=trace,
        )

    extraction = content.diagnostics.get("extraction")
    diagnostics = extraction if isinstance(extraction, Mapping) else {}
    references = diagnostics.get("references")
    if isinstance(references, list) and references:
        article_metadata["references"] = [
            dict(item) if isinstance(item, Mapping) else item for item in references
        ]
    abstract_sections = diagnostics.get("abstract_sections")
    semantic_losses = diagnostics.get("semantic_losses")
    assets = merge_extracted_and_downloaded_assets(
        list(content.extracted_assets),
        list(downloaded_assets or []),
    )
    sections = content.body_sections
    if prepare_sections:
        sections = prepare_sections(content, assets, doi)
    article = article_from_markdown(
        source=source,
        metadata=article_metadata,
        doi=doi or None,
        markdown_text=markdown_text,
        body_sections=sections,
        quality_flags=diagnostics.get("quality_flags"),
        abstract_sections=abstract_sections
        if isinstance(abstract_sections, list)
        else None,
        assets=assets,
        warnings=warnings,
        trace=trace,
        semantic_losses=semantic_losses
        if isinstance(semantic_losses, Mapping)
        else None,
    )
    if asset_failures:
        article.quality.asset_failures = [dict(item) for item in asset_failures]
    return article


__all__ = [
    "build_provider_payload",
    "pdf_fallback_artifacts",
    "provider_failure_diagnostics",
    "xml_article_from_payload",
]

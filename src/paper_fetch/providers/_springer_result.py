"""Springer result."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from ..models.builders import article_from_markdown, metadata_only_article
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..publisher_identity import normalize_doi
from ..reason_codes import (
    ABSTRACT_ONLY,
    PDF_FALLBACK,
)
from ..runtime import RuntimeContext
from ..source_snapshot import public_data
from ..tracing import (
    extend_trace,
    fulltext_event,
)
from ..utils import (
    extend_unique,
    normalize_text,
)
from . import html_springer_nature
from .base import (
    RawFulltextPayload,
)

if TYPE_CHECKING:
    from .springer import SpringerClient


def _finalize_springer_abstract_only_article(
    article, *, warnings: list[str] | None = None
):
    extend_trace(
        article.trace,
        [fulltext_event("springer", ABSTRACT_ONLY)],
    )
    extend_unique(article.quality.warnings, list(warnings or []))
    return article


def finalize_fetch_result_article(
    self: SpringerClient,
    article,
    *,
    raw_payload,
    finalize_warnings=None,
):
    inputs = raw_payload.content.diagnostics
    if "attached_supplementary" in inputs:
        article.diagnostics["attached_supplementary"] = public_data(
            inputs["attached_supplementary"]
        )
    if "pdf_timings" in inputs:
        article.diagnostics["pdf_timings"] = inputs["pdf_timings"]
    return article


def to_article_model(
    self: SpringerClient,
    metadata: Mapping[str, Any],
    raw_payload: RawFulltextPayload,
    *,
    downloaded_assets: list[Mapping[str, Any]] | None = None,
    asset_failures: list[Mapping[str, Any]] | None = None,
    context: RuntimeContext | None = None,
):
    context = self._runtime_context(context)
    content = self.ensure_html_markdown(raw_payload, metadata, context=context).content
    merged_metadata = content.merged_metadata
    article_metadata = (
        merged_metadata if isinstance(merged_metadata, Mapping) else metadata
    )
    doi = normalize_doi(article_metadata.get("doi") or metadata.get("doi"))
    markdown_text = str(content.markdown_text or "")
    route = normalize_text(content.route_kind).lower()
    warnings = list(raw_payload.warnings)
    trace = list(raw_payload.trace or [fulltext_event("springer", "ok", route="html")])
    assets = [*content.extracted_assets, *(downloaded_assets or ())]
    body_sections = content.body_sections
    extraction_payload = content.diagnostics.get("extraction")
    abstract_sections = (
        list(extraction_payload.get("abstract_sections") or [])
        if isinstance(extraction_payload, Mapping)
        else []
    )
    extracted_references = (
        list(extraction_payload.get("references") or [])
        if isinstance(extraction_payload, Mapping)
        else []
    )
    if extracted_references:
        article_metadata = dict(article_metadata)
        article_metadata["references"] = extracted_references
    if isinstance(extraction_payload, Mapping):
        article_metadata = {
            **article_metadata,
            **extraction_payload.get("attribution", {}),
        }
        # Each card is a distinct byline, even if its name is shared with another
        # author. Metadata variants and consortium members are not extra authors.
        if not article_metadata.get("author_records") and (
            extracted_authors := extraction_payload.get("extracted_authors")
        ):
            from ._springer_authors import normalize_display_authors

            # Metadata-only legacy templates have no card ordering to use.
            article_metadata["authors"] = normalize_display_authors(
                [*extracted_authors, *(article_metadata.get("authors") or [])]
            )
    if (
        route == "html"
        and content.source_inputs
        and (root := content.source_inputs.sources.roots.get("primary"))
    ):
        from ..extraction.html._metadata import include_citation_fields

        article_metadata = dict(article_metadata)
        include_citation_fields(
            article_metadata, root, provider=self.name, page=merged_metadata
        )
    if not markdown_text and body_sections is None:
        warnings.append(
            "Springer PDF fallback did not produce usable Markdown."
            if route == PDF_FALLBACK
            else "Springer HTML retrieval did not produce usable Markdown."
        )
        return metadata_only_article(
            source="springer_pdf" if route == PDF_FALLBACK else "springer_html",
            metadata=article_metadata,
            doi=doi or None,
            warnings=warnings,
            trace=trace,
        )
    if asset_failures:
        warnings.append(
            f"Springer related assets were only partially downloaded ({len(asset_failures)} failed)."
        )
    availability_diagnostics = (
        dict(content.diagnostics.get("availability_diagnostics") or {})
        if isinstance(content.diagnostics.get("availability_diagnostics"), Mapping)
        else None
    )
    retained_partial = bool(
        body_sections is not None
        and (body_sections or (abstract_sections and assets))
        and availability_diagnostics
        and availability_diagnostics.get("accepted") is False
        and availability_diagnostics.get("reason")
        in {ABSTRACT_ONLY, "insufficient_body"}
        and not availability_diagnostics.get("confirmed_article_paywall")
        and (
            not availability_diagnostics.get("blocking_fallback_signals")
            or (
                html_springer_nature.is_springerlink_url(content.source_url)
                and not any(s.kind == "body" and s.text for s in body_sections)
            )
        )
        and not availability_diagnostics.get("hard_negative_signals")
    )
    return article_from_markdown(
        source="springer_pdf" if route == PDF_FALLBACK else "springer_html",
        metadata=article_metadata,
        doi=doi or None,
        markdown_text=markdown_text,
        abstract_sections=abstract_sections,
        semantic_losses=extraction_payload.get("semantic_losses")
        if isinstance(extraction_payload, Mapping)
        else None,
        body_sections=body_sections,
        asset_profile=context.download_profile,
        asset_failures=asset_failures,
        registry=content.source_inputs.sources.registry
        if content.source_inputs
        else None,
        assets=assets,
        warnings=warnings,
        trace=trace,
        availability_diagnostics=availability_diagnostics,
        quality_flags=[QUALITY_FLAG_RETAINED_SOURCE_SECTIONS]
        if retained_partial
        else [],
        allow_downgrade_from_diagnostics=True,
    )

"""Springer result."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from ..extraction.html.figure_links import rewrite_inline_figure_links
from ..http import (
    RequestFailure,
)
from ..models import article_from_markdown, metadata_only_article
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..publisher_identity import normalize_doi
from ..reason_codes import (
    ABSTRACT_ONLY,
    PDF_FALLBACK,
)
from ..runtime import RuntimeContext
from ..tracing import (
    extend_trace,
    fulltext_event,
)
from ..utils import (
    dedupe_authors,
    extend_unique,
    normalize_text,
)
from . import _springer_authors, _springer_dom
from ._asset_retry import (
    merge_asset_retry_results,
)
from ._springer_attempt import (
    MARKDOWN_TEXT_KEY,
    _cached_springer_html_payload,
    _decoded_springer_html,
)
from ._springer_downloads import SPRINGER_ASSET_RETRY_POLICY
from .base import (
    ProviderFailure,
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
    provisional_article=None,
    finalize_warnings=None,
):
    for key in ("springer_supplementary", "pdf_timings"):
        if key in raw_payload.content.diagnostics:
            article.diagnostics[key] = raw_payload.content.diagnostics[key]
    return article


def asset_download_failure_warning(
    self: SpringerClient, exc: ProviderFailure | RequestFailure | OSError
) -> str:
    message = exc.message if isinstance(exc, ProviderFailure) else str(exc)
    return f"Springer related assets could not be downloaded: {message}"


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
    content = raw_payload.content
    merged_metadata = (
        content.merged_metadata
        if content is not None
        else raw_payload.content.merged_metadata
    )
    article_metadata = (
        merged_metadata if isinstance(merged_metadata, Mapping) else metadata
    )
    doi = normalize_doi(article_metadata.get("doi") or metadata.get("doi"))
    markdown_text = str((content.markdown_text if content is not None else "") or "")
    route = normalize_text(content.route_kind if content is not None else "").lower()
    warnings = list(raw_payload.warnings)
    trace = list(raw_payload.trace or [fulltext_event("springer", "ok", route="html")])
    extracted_assets = list(content.extracted_assets if content is not None else [])
    assets = merge_asset_retry_results(
        extracted_assets,
        list(downloaded_assets or []),
        policy=SPRINGER_ASSET_RETRY_POLICY,
    )
    extraction_payload = (
        content.diagnostics.get("extraction") if content is not None else None
    )
    if (
        not isinstance(extraction_payload, Mapping)
        and "html" in normalize_text(raw_payload.content.content_type).lower()
    ):
        html_text = _decoded_springer_html(
            context,
            content.body,
            content.source_url,
            content.content_type,
        )
        extraction_payload = _cached_springer_html_payload(
            context,
            html_text,
            raw_payload.content.source_url,
        )
        if not markdown_text:
            markdown_text = str(extraction_payload.get(MARKDOWN_TEXT_KEY) or "").strip()
    if isinstance(extraction_payload, Mapping) and extraction_payload.get(
        "body_markdown"
    ):
        # The explicit abstract blocks below retain their own headings and prose.
        # Parse body sections from the same DOM scope used for HTML acceptance.
        markdown_text = str(extraction_payload["body_markdown"])
    abstract_sections = (
        list(extraction_payload.get("abstract_sections") or [])
        if isinstance(extraction_payload, Mapping)
        else []
    )
    section_hints = (
        list(extraction_payload.get("section_hints") or [])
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
    extracted_authors = (
        [
            normalize_text(str(item))
            for item in (extraction_payload.get("extracted_authors") or [])
            if normalize_text(str(item))
        ]
        if isinstance(extraction_payload, Mapping)
        else []
    )
    extracted_authors = _springer_authors.normalize_display_authors(extracted_authors)
    if (
        not extracted_authors
        and "html" in normalize_text(raw_payload.content.content_type).lower()
    ):
        html_text = _decoded_springer_html(
            context,
            content.body,
            content.source_url,
            content.content_type,
        )
        extracted_authors = _springer_authors.extract_authors(html_text)
    if extracted_authors:
        existing_authors = [
            normalize_text(str(item))
            for item in (article_metadata.get("authors") or [])
            if normalize_text(str(item))
        ]
        article_metadata = dict(article_metadata)
        article_metadata["authors"] = dedupe_authors(
            [*extracted_authors, *existing_authors]
        )
    body_sections = content.body_sections
    if body_sections is None and isinstance(extraction_payload, Mapping):
        body_sections = extraction_payload.get("body_sections")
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
    if route != PDF_FALLBACK and markdown_text and body_sections is None:
        inline_figure_assets = [
            dict(item)
            for item in (downloaded_assets or [])
            if normalize_text(item.get("kind")).lower() == "figure"
            and normalize_text(item.get("section")).lower() != "supplementary"
            and normalize_text(item.get("section")).lower() != "appendix"
            and normalize_text(item.get("path"))
        ]
        if inline_figure_assets:
            markdown_text = rewrite_inline_figure_links(
                markdown_text,
                figure_assets=inline_figure_assets,
                clean_markdown_fn=lambda value: value,
            )
    availability_diagnostics = (
        dict(content.diagnostics.get("availability_diagnostics") or {})
        if content is not None
        and isinstance(content.diagnostics.get("availability_diagnostics"), Mapping)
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
                _springer_dom.is_springerlink_url(content.source_url)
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
        section_hints=section_hints,
        body_sections=body_sections,
        assets=assets,
        warnings=warnings,
        trace=trace,
        availability_diagnostics=availability_diagnostics,
        quality_flags=[QUALITY_FLAG_RETAINED_SOURCE_SECTIONS]
        if retained_partial
        else [],
        allow_downgrade_from_diagnostics=True,
    )

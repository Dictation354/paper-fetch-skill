"""Article assembly helpers for provider browser workflows."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, cast

from ...extraction.html.assets import (
    html_asset_is_supplementary,
)
from ...metadata.types import ProviderMetadata
from ...models.builders import article_from_markdown, metadata_only_article
from ...models.schema import AssetProfile, SourceKind
from ...publisher_identity import normalize_doi
from ...reason_codes import ABSTRACT_ONLY, PDF_FALLBACK
from ...runtime import RuntimeContext
from ...tracing import (
    extend_trace,
    fulltext_event,
)
from ...utils import dedupe_authors, extend_unique, normalize_text
from .._registry import browser_page_policy
from ..base import RawFulltextPayload

if TYPE_CHECKING:
    from .client import BrowserWorkflowClient


def _title_is_doi(title: str | None, doi: str | None) -> bool:
    normalized_title = normalize_text(title)
    normalized_doi = normalize_doi(doi)
    return bool(
        normalized_title
        and normalized_doi
        and normalize_doi(normalized_title) == normalized_doi
    )


def _merge_extracted_title(
    article_metadata: dict[str, Any],
    extraction_payload: Any,
    doi: str | None,
) -> None:
    if not isinstance(extraction_payload, Mapping):
        return
    extracted_title = normalize_text(str(extraction_payload.get("title") or ""))
    if not extracted_title or _title_is_doi(extracted_title, doi):
        return
    current_title = normalize_text(str(article_metadata.get("title") or ""))

    def plain_title(title: str) -> str:
        return re.sub(
            r"</?(?:sub|sup|em|i|strong|b)>|\*", "", title, flags=re.I
        ).casefold()

    if (
        not current_title
        or _title_is_doi(current_title, doi)
        or (
            extracted_title != current_title
            and plain_title(extracted_title) == plain_title(current_title)
            and re.search(r"<(?:sub|sup)>", extracted_title)
        )
    ):
        article_metadata["title"] = extracted_title


def browser_workflow_article_from_payload(
    client: BrowserWorkflowClient,
    metadata: ProviderMetadata,
    raw_payload: RawFulltextPayload,
    *,
    downloaded_assets: list[Mapping[str, Any]] | None = None,
    asset_failures: list[Mapping[str, Any]] | None = None,
    context: RuntimeContext | None = None,
):
    context = client._runtime_context(context)
    content = client.ensure_html_markdown(
        raw_payload, metadata, context=context
    ).content
    warnings = list(raw_payload.warnings)
    trace = list(raw_payload.trace)
    doi = normalize_doi(metadata.get("doi"))
    source = client.article_source_for_payload(raw_payload)
    source_kind = cast(SourceKind, source)
    route = normalize_text(content.route_kind).lower()
    assets: list[Mapping[str, Any]] = (
        list(content.extracted_assets)
        if route == PDF_FALLBACK
        else list(downloaded_assets or [])
    )
    content_type = content.content_type.lower()

    markdown_text = content.markdown_text or ""
    body_sections = content.body_sections

    asset_profile = context.download_profile
    if asset_profile is None and downloaded_assets:
        asset_profile = (
            "all"
            if any(map(html_asset_is_supplementary, downloaded_assets))
            else "body"
        )
    if asset_profile in {"body", "all"} and "html" in content_type:
        extracted_assets = client.inventory_for_profile(
            content, cast(AssetProfile, asset_profile)
        )
        assets = [*extracted_assets, *assets]

    if not markdown_text and body_sections is None:
        warnings.append(f"{client.name} retrieval did not produce usable markdown.")
        return metadata_only_article(
            source=source_kind,
            metadata=metadata,
            doi=doi or None,
            warnings=warnings,
            trace=[
                *trace,
                *[fulltext_event(client.name, "fail", route="parse")],
            ],
        )
    if asset_failures and getattr(client, "article_asset_failure_warning", True):
        warnings.append(
            f"{client.name} related assets were only partially downloaded ({len(asset_failures)} failed)."
        )

    article_metadata: dict[str, Any] = dict(metadata)
    root = (
        content.source_inputs.sources.roots.get("primary")
        if route == "html" and content.source_inputs
        else None
    )
    if route == PDF_FALLBACK:
        pdf_metadata = (content.diagnostics.get("pdf_fallback") or {}).get(
            "metadata"
        ) or {}
        if (
            not article_metadata.get("title")
            or normalize_doi(str(article_metadata["title"])) == doi
        ):
            if pdf_metadata.get("title"):
                article_metadata["title"] = pdf_metadata["title"]
        if not article_metadata.get("authors") and pdf_metadata.get("authors"):
            article_metadata["authors"] = pdf_metadata["authors"]
    extraction_payload = content.diagnostics.get("extraction")
    _merge_extracted_title(article_metadata, extraction_payload, doi)
    if route != PDF_FALLBACK and article_metadata.get("title"):
        article_metadata["title"] = " ".join(str(article_metadata["title"]).split())
    extracted_abstract = normalize_text(
        extraction_payload.get("abstract_text")
        if isinstance(extraction_payload, Mapping)
        else ""
    )
    extracted_references = (
        list(extraction_payload.get("references") or [])
        if isinstance(extraction_payload, Mapping)
        else []
    )
    abstract_sections = (
        list(extraction_payload.get("abstract_sections") or [])
        if isinstance(extraction_payload, Mapping)
        else []
    )
    extracted_keywords = (
        list(extraction_payload.get("keywords") or [])
        if isinstance(extraction_payload, Mapping)
        else []
    )
    if extracted_references:
        article_metadata["references"] = extracted_references
    if route != PDF_FALLBACK and extracted_abstract:
        article_metadata["abstract"] = extracted_abstract
    if isinstance(extraction_payload, Mapping):
        attribution = extraction_payload.get("attribution", {})
        if (
            names := extraction_payload.get("extracted_authors")
        ) and not attribution.get("authors"):
            article_metadata["authors"] = dedupe_authors(
                [*names, *(article_metadata.get("authors") or [])]
            )
        article_metadata.update(attribution)
    if root is not None:
        from ...extraction.html._metadata import include_citation_fields

        # Only the extraction for this response may supply parsed page fields.
        page = (
            extraction_payload.get("metadata")
            if isinstance(extraction_payload, Mapping)
            else None
        )
        include_citation_fields(article_metadata, root, provider=client.name, page=page)
        if include_details := browser_page_policy(client.name).include_article_details:
            include_details(article_metadata, root)
    if extracted_keywords:
        existing_keywords = article_metadata.get("keywords")
        keywords = [
            normalize_text(str(item))
            for item in (
                existing_keywords if isinstance(existing_keywords, list | tuple) else []
            )
            if normalize_text(str(item))
        ]
        supplied = [
            normalize_text(str(item))
            for item in extracted_keywords
            if normalize_text(str(item))
        ]
        extend_unique(keywords, supplied)
        article_metadata["keywords"] = keywords
    availability_diagnostics = (
        dict(content.diagnostics.get("availability_diagnostics") or {})
        if isinstance(content.diagnostics.get("availability_diagnostics"), Mapping)
        else None
    )

    article = article_from_markdown(
        source=source_kind,
        pdf_representation=route == PDF_FALLBACK,
        metadata=article_metadata,
        doi=doi or None,
        markdown_text=markdown_text,
        body_sections=body_sections,
        asset_profile=asset_profile,
        asset_failures=asset_failures,
        registry=content.source_inputs.sources.registry
        if content.source_inputs
        else None,
        abstract_sections=abstract_sections,
        semantic_losses=extraction_payload.get("semantic_losses")
        if isinstance(extraction_payload, Mapping)
        else None,
        assets=assets,
        warnings=[*warnings, *extraction_payload.get("warnings", [])]
        if isinstance(extraction_payload, Mapping)
        else warnings,
        quality_flags=extraction_payload.get("quality_flags")
        if isinstance(extraction_payload, Mapping)
        else None,
        trace=trace,
        availability_diagnostics=availability_diagnostics,
        allow_downgrade_from_diagnostics=True,
    )
    if content.route_name:
        from ...provider_catalog import acquisition_for_provider_route

        article.acquisition = acquisition_for_provider_route(
            client.name, content.route_name
        )
    if isinstance(extraction_payload, Mapping):
        # Published reader letters have their own artifact in both online
        # delivery and snapshot replay, outside the paper's section tree.
        if letters := extraction_payload.get("eletters_markdown"):
            article.diagnostics.setdefault("extraction", {})["eletters_markdown"] = (
                letters
            )
    return article


def _finalize_abstract_only_provider_article(
    provider_name: str,
    article,
    *,
    warnings: list[str] | None = None,
):
    marker = fulltext_event(provider_name, ABSTRACT_ONLY)
    extend_trace(article.trace, [marker])
    extend_unique(article.quality.warnings, list(warnings or []))
    return article

"""Article assembly helpers for provider browser workflows."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any, cast

from ...extraction.html.assets import (
    filter_assets_for_profile,
    html_asset_is_supplementary,
    merge_extracted_and_downloaded_assets,
)
from ...extraction.html.signals import HtmlExtractionFailure
from ...metadata.types import ProviderMetadata
from ...models import (
    Section,
    article_from_markdown,
    coerce_asset_failure_diagnostics,
    metadata_only_article,
)
from ...models.schema import SourceKind
from ...publisher_identity import normalize_doi
from ...quality.access_boundary import propagate_paywall
from ...reason_codes import ABSTRACT_ONLY, PDF_FALLBACK
from ...runtime import RuntimeContext
from ...tracing import (
    extend_trace,
    fulltext_event,
)
from ...utils import dedupe_authors, extend_unique, normalize_text
from ..base import RawFulltextPayload
from .assets import _cached_browser_workflow_assets
from .html_extraction import (
    _cached_browser_workflow_markdown,
    rewrite_inline_figure_links,
)

if TYPE_CHECKING:
    from .client import BrowserWorkflowClient


def _leading_body_after_abstract(
    metadata_abstract: str | None,
    extracted_abstract: str | None,
) -> str | None:
    normalized_metadata = normalize_text(metadata_abstract)
    normalized_abstract = normalize_text(extracted_abstract)
    if (
        not normalized_metadata
        or not normalized_abstract
        or normalized_metadata == normalized_abstract
    ):
        return None
    if not normalized_metadata.startswith(normalized_abstract):
        return None
    remainder = normalized_metadata[len(normalized_abstract) :].strip()
    return remainder or None


def _prepend_leading_body_markdown(markdown_text: str, lead_body: str | None) -> str:
    normalized_lead_body = normalize_text(lead_body)
    if not normalized_lead_body:
        return markdown_text
    if normalized_lead_body in normalize_text(markdown_text):
        return markdown_text

    main_text_block = f"## Main Text\n\n{normalized_lead_body}"
    stripped_markdown = markdown_text.strip()
    if not stripped_markdown:
        return main_text_block
    if stripped_markdown.startswith("# "):
        parts = stripped_markdown.split("\n\n", 1)
        if len(parts) == 2:
            return f"{parts[0]}\n\n{main_text_block}\n\n{parts[1]}".strip()
    return f"{main_text_block}\n\n{stripped_markdown}".strip()


def _normalized_authors(values: Any) -> list[str]:
    return [
        normalize_text(str(item))
        for item in (values or [])
        if normalize_text(str(item))
    ]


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


def merge_provider_owned_authors(
    metadata: Mapping[str, Any],
    raw_payload: RawFulltextPayload,
    *,
    fallback_extractor: Callable[[str], list[str]] | None = None,
) -> dict[str, Any]:
    article_metadata = dict(metadata)
    content = getattr(raw_payload, "content", None)
    extraction = content.diagnostics.get("extraction") if content is not None else None
    extracted_authors = _normalized_authors(
        extraction.get("extracted_authors") if isinstance(extraction, Mapping) else []
    )
    if (
        not extracted_authors
        and fallback_extractor is not None
        and "html" in normalize_text(raw_payload.content.content_type).lower()
    ):
        html_text = bytes(raw_payload.content.body or b"").decode(
            "utf-8", errors="replace"
        )
        extracted_authors = _normalized_authors(fallback_extractor(html_text))
    if not extracted_authors:
        return article_metadata

    existing_authors = _normalized_authors(article_metadata.get("authors") or [])
    article_metadata["authors"] = dedupe_authors(
        [*extracted_authors, *existing_authors]
    )
    return article_metadata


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
    content = raw_payload.content
    markdown_text = str((content.markdown_text if content is not None else "") or "")
    warnings = list(raw_payload.warnings)
    trace = list(raw_payload.trace)
    doi = normalize_doi(metadata.get("doi"))
    source = client.article_source_for_payload(raw_payload)
    source_kind = cast(SourceKind, source)
    route = normalize_text(content.route_kind if content is not None else "").lower()
    assets: list[Mapping[str, Any]] = (
        list(content.extracted_assets if content is not None else [])
        if route == PDF_FALLBACK
        else list(downloaded_assets or [])
    )
    content_type = str(raw_payload.content.content_type or "").lower()

    if not markdown_text and "html" in content_type:
        html_text = (
            bytes(raw_payload.content.body or b"")
            .decode("utf-8", errors="replace")
            .strip()
        )
        if html_text:
            try:
                markdown_text, extraction = _cached_browser_workflow_markdown(
                    client,
                    html_text,
                    raw_payload.content.source_url
                    or str(metadata.get("landing_page_url") or ""),
                    metadata=metadata,
                    context=context,
                )
            except HtmlExtractionFailure as exc:
                propagate_paywall(exc)
                warnings.append(
                    f"{client.name} HTML content was not usable ({exc.message})."
                )
            else:
                diagnostics_payload = (
                    dict(content.diagnostics) if content is not None else {}
                )
                diagnostics_payload["extraction"] = extraction
                diagnostics = extraction.get("availability_diagnostics")
                if diagnostics is not None:
                    diagnostics_payload["availability_diagnostics"] = diagnostics
                if content is not None:
                    raw_payload.content = replace(
                        content,
                        markdown_text=markdown_text,
                        diagnostics=diagnostics_payload,
                    )
                    content = raw_payload.content

    # Older Elsevier HTML payloads stored the body separately to keep nested
    # abstract headings out of Markdown body parsing.
    if client.name == "elsevier" and content is not None and "html" in content_type:
        structured_extraction = content.diagnostics.get("extraction")
        if isinstance(structured_extraction, Mapping) and structured_extraction.get(
            "body_markdown"
        ):
            markdown_text = str(structured_extraction["body_markdown"])

    structured = content.diagnostics.get("extraction") if content else None
    body_sections = (
        content.body_sections if content and "html" in content_type else None
    )
    if (
        body_sections is None
        and "html" in content_type
        and isinstance(structured, Mapping)
    ):
        supplied = structured.get("body_sections")
        if supplied is not None:
            body_sections = [
                s if isinstance(s, Section) else Section(**s) for s in supplied
            ]

    asset_profile = context.asset_profile
    if asset_profile is None and downloaded_assets:
        asset_profile = (
            "all"
            if any(map(html_asset_is_supplementary, downloaded_assets))
            else "body"
        )
    if (
        content
        and asset_profile in {"body", "all"}
        and (
            body_sections is not None
            or ("html" in content_type and client.name in {"wiley", "science", "pnas"})
        )
    ):
        extracted_assets = content.extracted_assets or (
            structured.get("extracted_assets", [])
            if isinstance(structured, Mapping)
            else []
        )
        if (
            not extracted_assets
            and client.name in {"wiley", "science", "pnas"}
            and content.body
        ):
            try:
                extracted_assets = _cached_browser_workflow_assets(
                    client,
                    content.body.decode("utf-8", errors="replace"),
                    content.source_url,
                    asset_profile=asset_profile,
                    context=context,
                )
            except HtmlExtractionFailure as exc:
                # Legacy payloads may carry rendered Markdown and downloaded assets
                # without an extractable HTML article container.
                if exc.reason != "article_container_not_found":
                    raise
        if extracted_assets:
            assets = list(
                merge_extracted_and_downloaded_assets(
                    filter_assets_for_profile(
                        extracted_assets, asset_profile=asset_profile
                    ),
                    downloaded_assets,
                )
            )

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
    if route != PDF_FALLBACK and assets and markdown_text and body_sections is None:
        markdown_text = rewrite_inline_figure_links(
            markdown_text,
            figure_assets=assets,
            publisher=client.name,
        )

    article_metadata = dict(metadata)
    if route == PDF_FALLBACK and content is not None:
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
    extraction_payload = (
        content.diagnostics.get("extraction") if content is not None else None
    )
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
    section_hints = (
        list(extraction_payload.get("section_hints") or [])
        if isinstance(extraction_payload, Mapping)
        else []
    )
    if extracted_references:
        article_metadata["references"] = extracted_references
    if route != PDF_FALLBACK and extracted_abstract:
        lead_body = _leading_body_after_abstract(
            normalize_text(str(article_metadata.get("abstract") or "")) or None,
            extracted_abstract,
        )
        article_metadata["abstract"] = extracted_abstract
        if body_sections is None:
            markdown_text = _prepend_leading_body_markdown(markdown_text, lead_body)
    if extracted_keywords:
        existing_keywords = article_metadata.get("keywords")
        keywords = [
            normalize_text(str(item))
            for item in (
                existing_keywords if isinstance(existing_keywords, list | tuple) else []
            )
            if normalize_text(str(item))
        ]
        extend_unique(
            keywords,
            [
                normalize_text(str(item))
                for item in extracted_keywords
                if normalize_text(str(item))
            ],
        )
        article_metadata["keywords"] = keywords
    availability_diagnostics = (
        dict(content.diagnostics.get("availability_diagnostics") or {})
        if content is not None
        and isinstance(content.diagnostics.get("availability_diagnostics"), Mapping)
        else None
    )

    article = article_from_markdown(
        source=source_kind,
        pdf_representation=route == PDF_FALLBACK,
        metadata=article_metadata,
        doi=doi or None,
        markdown_text=markdown_text,
        body_sections=body_sections,
        abstract_sections=abstract_sections,
        section_hints=section_hints,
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
    article.quality.asset_failures = coerce_asset_failure_diagnostics(asset_failures)
    if client.name == "ams" and route == "html" and asset_failures:
        from .._ams_markdown import mark_unavailable_formulas

        mark_unavailable_formulas(article, asset_failures)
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

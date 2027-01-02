"""Article builder helpers."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from bs4 import BeautifulSoup

from ..markdown.citations import normalize_inline_citation_markdown
from ..metadata.types import update_relation
from ..publication_dates import normalize_publication_dates
from ..quality.access_boundary import confirmed_paywall, paywall_failure
from ..tracing import TraceEvent
from ..utils import normalize_reference_raw, normalize_text, safe_text
from .markdown import (
    NUMBERED_REFERENCE_PATTERN,
    normalize_abstract_text,
    normalize_authors,
    normalize_document_title,
    normalize_inline_html_text,
    normalize_markdown_text,
    strip_leading_markdown_title_heading,
)
from .objects import ObjectRegistry
from .quality import (
    apply_quality_assessment,
    coerce_asset_integer,
    coerce_asset_provenance,
    coerce_asset_timing,
)
from .render import rewrite_markdown_asset_links
from .schema import (
    ArticleModel,
    Asset,
    Metadata,
    Quality,
    Reference,
    Section,
    SemanticLosses,
    SourceKind,
)
from .sections import (
    first_abstract_text,
    plain_text_sections,
    split_leading_inline_abstract,
)


def local_asset_link(value: Any) -> str | None:
    normalized = safe_text(value)
    if not normalized:
        return None
    if normalized.startswith(("http://", "https://", "//")):
        return None
    return normalized


def _asset_provenance(entry: Mapping[str, Any]) -> list[str]:
    values = coerce_asset_provenance(entry.get("provenance"))
    if safe_text(entry.get("conversion_source_format")):
        values.append("source_converted")
    return list(dict.fromkeys(values))


def _asset_from_entry(
    entry: Mapping[str, Any],
    *,
    kind: str,
    heading_fallback: str,
    render_state: str | None = None,
) -> Asset:
    link = entry.get("link")
    url = local_asset_link(
        link if link is not None else entry.get("url") or entry.get("source_url")
    )
    original_url = next(
        (
            safe_text(entry.get(field))
            for field in (
                "original_url",
                "preview_url",
                "source_url",
                "download_url",
                "full_size_url",
                "url",
                "link",
            )
            if safe_text(entry.get(field)) and not local_asset_link(entry.get(field))
        ),
        "",
    )
    source_url = safe_text(entry.get("source_url")) or None
    source_path = safe_text(entry.get("source_path")) or None
    source_href = safe_text(entry.get("source_href")) or None
    preview_accepted = bool(entry.get("preview_accepted"))
    if normalize_text(entry.get("download_tier")).lower() == "preview":
        from ..quality.assets import preview_asset_is_accepted

        preview_accepted = preview_asset_is_accepted(entry)
    return Asset(
        # Source data keeps its distinct object role but is delivered as a supplement.
        kind="supplementary" if kind == "source_data" else kind,
        heading=safe_text(entry.get("heading") or heading_fallback) or heading_fallback,
        caption=safe_text(entry.get("caption")) or None,
        url=url,
        path=safe_text(entry.get("path")) or None,
        section=safe_text(entry.get("section")) or None,
        render_state=safe_text(entry.get("render_state") or render_state) or None,
        anchor_key=safe_text(entry.get("anchor_key") or entry.get("key")) or None,
        download_tier=safe_text(entry.get("download_tier")) or None,
        download_url=safe_text(entry.get("download_url")) or None,
        preview_url=safe_text(entry.get("preview_url")) or None,
        full_size_url=safe_text(entry.get("full_size_url")) or None,
        original_url=safe_text(entry.get("original_url")) or original_url or None,
        source_url=source_url,
        source_path=source_path,
        source_href=source_href,
        content_type=safe_text(entry.get("content_type")) or None,
        downloaded_bytes=coerce_asset_integer(entry.get("downloaded_bytes")),
        width=coerce_asset_integer(entry.get("width")),
        height=coerce_asset_integer(entry.get("height")),
        preview_accepted=preview_accepted,
        browser_backend=safe_text(entry.get("browser_backend")) or None,
        final_fetcher=safe_text(entry.get("final_fetcher")) or None,
        recovery_attempts=[
            dict(attempt)
            for attempt in entry.get("recovery_attempts") or []
            if isinstance(attempt, Mapping)
        ],
        provenance=_asset_provenance(entry),
        asset_timing=coerce_asset_timing(entry.get("asset_timing")),
        object_id=entry.get("object_id"),
        binding_status=entry.get("binding_status"),
        parent_anchor=entry.get("parent_anchor"),
        parent_role=entry.get("parent_role"),
        title=entry.get("title"),
        source_kind=entry.get("source_kind"),
        capture_kind=entry.get("capture_kind"),
        conversion=entry.get("conversion"),
        source_alt=entry.get("source_alt"),
        export_order=entry.get("export_order"),
        caption_bound=bool(entry.get("caption_bound", entry.get("caption"))),
    )


def _plain_metadata_abstract(value: Any) -> str:
    text = safe_text(value)
    if re.search(r"</?[a-z][^>]*>", text, re.I):
        text = BeautifulSoup(text, "html.parser").get_text(" ", strip=True)
    return text


def build_metadata(
    metadata: Mapping[str, Any], *, document_title: bool = False
) -> Metadata:
    from dataclasses import fields, is_dataclass

    from ..redaction import redact_prose
    from .attribution import attribution_fields

    title = normalize_document_title if document_title else normalize_inline_html_text
    # In a typed document the source reader has already decoded character data.
    field = safe_text if document_title else normalize_inline_html_text
    abstract = _plain_metadata_abstract(metadata.get("abstract"))
    result = Metadata(
        **attribution_fields(metadata),
        title=title(metadata.get("title")) or None,
        authors=normalize_authors(metadata.get("authors"), decoded=document_title),
        abstract=(abstract if document_title else normalize_abstract_text(abstract))
        or None,
        journal=field(metadata.get("journal_title") or metadata.get("journal")) or None,
        article_type=field(metadata.get("article_type")) or None,
        publication_dates=normalize_publication_dates(
            metadata.get("publication_dates")
        ),
        # Snapshots sort JSON keys. Keep the live kind/doi/source field order
        # in the object index without inferring a kind for older snapshots.
        relations=[
            {"kind": relation["kind"], **relation} if "kind" in relation else relation
            for relation in metadata.get("relations") or []
        ],
        update_to=[update_relation(item) for item in metadata.get("update_to") or []],
        field_conflicts=list(metadata.get("field_conflicts") or []),
        keywords=[
            value for item in (metadata.get("keywords") or []) if (value := field(item))
        ],
        license_urls=[
            safe_text(item)
            for item in (metadata.get("license_urls") or [])
            if safe_text(item)
        ],
        landing_page_url=safe_text(metadata.get("landing_page_url")) or None,
    )
    if not document_title:
        return result

    def public(value: Any) -> Any:
        # Detach the selected fields from the source and resolver. Attribution
        # records can contain both displayed prose and separate link targets.
        if isinstance(value, str):
            return redact_prose(value)
        if isinstance(value, list):
            return [public(v) for v in value]
        if isinstance(value, dict):
            return {k: public(v) for k, v in value.items()}
        if is_dataclass(value) and not isinstance(value, type):
            return replace(
                value, **{f.name: public(getattr(value, f.name)) for f in fields(value)}
            )
        return value

    return public(result)


def metadata_only_article(
    *,
    source: SourceKind,
    metadata: Mapping[str, Any],
    doi: str | None = None,
    warnings: list[str] | None = None,
    trace: list[TraceEvent] | None = None,
    availability_diagnostics: Mapping[str, Any] | None = None,
) -> ArticleModel:
    article_metadata = build_metadata(metadata)
    references = build_references(metadata.get("references"))
    article = ArticleModel(
        _assess_quality=False,
        doi=doi or safe_text(metadata.get("doi")) or None,
        source=source,
        metadata=article_metadata,
        sections=[],
        references=references,
        assets=[],
        trace=list(trace or []),
        quality=Quality(warnings=list(warnings or [])),
    )
    return apply_quality_assessment(
        article,
        availability_diagnostics=availability_diagnostics,
        recompute_tokens=False,
    )


def build_references(raw_references: Any) -> list[Reference]:
    references: list[Reference] = []
    if not isinstance(raw_references, list):
        return references
    for item in raw_references:
        if isinstance(item, Mapping):
            raw = (
                str(item["raw"])
                if item.get("segments")
                else _normalized_reference_raw(item)
            )
            if not raw:
                continue
            references.append(
                Reference(
                    raw=raw,
                    doi=safe_text(item.get("doi")) or None,
                    label=str(item.get("label") or "").strip() or None,
                    raw_identifier=item.get("raw_identifier"),
                    canonical_doi=item.get("canonical_doi"),
                    rendered_target=item.get("rendered_target"),
                    segments=item.get("segments", ()),
                    title=safe_text(item.get("title")) or None,
                    year=safe_text(item.get("year")) or None,
                    group_intro=str(item.get("group_intro") or "").strip() or None,
                )
            )
        else:
            raw = safe_text(item)
            if raw:
                references.append(Reference(raw=raw))
    return references


def _normalized_reference_raw(item: Mapping[str, Any]) -> str:
    raw = normalize_reference_raw(
        str(item.get("raw") or item.get("unstructured") or item.get("title") or "")
    )
    label = safe_text(item.get("label") or item.get("index") or item.get("number"))
    title = safe_text(item.get("title") or item.get("article-title"))
    author_values = item.get("authors") or item.get("author") or item.get("creators")
    if isinstance(author_values, str):
        authors = [safe_text(author_values)]
    elif isinstance(author_values, Sequence) and not isinstance(
        author_values, (bytes, bytearray)
    ):
        authors = [safe_text(value) for value in author_values if safe_text(value)]
    else:
        authors = []
    author_text = ", ".join(authors[:6])
    if title and author_text and (not raw or raw == title):
        raw = f"{author_text}. {title}"
    if not raw:
        return ""
    if not label or NUMBERED_REFERENCE_PATTERN.match(raw):
        return raw
    if label[-1] in {".", ")"}:
        return f"{label} {raw}"
    if label.isdigit():
        return f"{label}. {raw}"
    return f"[{label}] {raw}"


def _check_access_diagnostics(
    metadata: Mapping[str, Any],
    diagnostics: Mapping[str, Any] | None,
    abstract_sections: Sequence[Section] | None,
) -> None:
    if not diagnostics or not confirmed_paywall(diagnostics):
        return
    received = {**metadata, **dict(diagnostics.get("received_metadata") or {})}
    abstract = first_abstract_text(
        abstract_text=None,
        sections=abstract_sections or (),
    )
    if abstract:
        received["abstract"] = abstract
    raise paywall_failure({**diagnostics, "received_metadata": received})


def article_from_markdown(
    *,
    source: SourceKind,
    metadata: Mapping[str, Any],
    doi: str | None,
    markdown_text: str = "",
    body_sections: Sequence[Section] | None = None,
    abstract_sections: Sequence[Section] | None = None,
    assets: Sequence[Mapping[str, Any]] | None = None,
    warnings: list[str] | None = None,
    trace: list[TraceEvent] | None = None,
    availability_diagnostics: Mapping[str, Any] | None = None,
    semantic_losses: SemanticLosses | Mapping[str, Any] | None = None,
    quality_flags: Sequence[str] | None = None,
    allow_downgrade_from_diagnostics: bool = False,
    pdf_representation: bool = False,
    registry: ObjectRegistry | None = None,
    asset_profile: str | None = None,
    asset_failures: Sequence[Mapping[str, Any]] | None = None,
) -> ArticleModel:
    is_pdf = pdf_representation or source.endswith("_pdf")
    _check_access_diagnostics(metadata, availability_diagnostics, abstract_sections)
    article_metadata = build_metadata(
        metadata, document_title=body_sections is not None and not is_pdf
    )
    if body_sections is not None and not is_pdf:
        sections = [replace(s) for s in body_sections]
        for section in abstract_sections or ():
            sections.insert(section.source_order, replace(section))
        if registry is None:
            registry = next(
                (
                    bound
                    for s in sections
                    if (bound := getattr(s.__dict__["resolver"], "__self__", None))
                    and isinstance(bound, ObjectRegistry)
                ),
                None,
            )
        if registry is not None:
            from .sections import bind_section_scopes

            bind_section_scopes(sections)
            registry = registry.for_article(
                sections, assets or (), asset_failures or (), asset_profile
            )
            for section in sections:
                section.__dict__["resolver"] = registry.resolve
            # Source media remain visible even if discovery or transfer lost a row.
            # Structured-only entries can also be part of the provider inventory.
            included = {row.get("object_id") for row in assets or ()}
            included.update(
                oid
                for oid, obj in registry.objects.items()
                if any(
                    rep.selected and rep.role in {"image", "attachment_file"}
                    for rep in obj.representations
                )
            )
            assets = (
                [row for row in registry.asset_rows() if row["object_id"] in included]
                if included
                else []
            )
        article_metadata.abstract = (
            first_abstract_text(
                abstract_text=article_metadata.abstract, sections=sections
            )
            or None
        )
    normalized_assets = [
        _asset_from_entry(
            item,
            kind=safe_text(item.get("kind") or item.get("asset_type") or "asset")
            or "asset",
            heading_fallback="Asset",
        )
        for item in (assets or [])
    ]
    normalized = markdown_text
    if is_pdf:
        # Converter output is opaque body text, including its own bibliography.
        sections = [Section(heading="", level=2, kind="body", text=normalized)]
        for asset in normalized_assets:
            asset.render_state = "inline"
    elif body_sections is not None:
        from ..redaction import redact_prose
        from ..source_snapshot import public_data
        from ..targeted_assets import URL_FIELDS

        for asset in normalized_assets:
            asset.recovery_attempts = public_data(asset.recovery_attempts)
            for key in (*URL_FIELDS, "source_href", "caption", "title", "heading"):
                if value := getattr(asset, key):
                    setattr(asset, key, redact_prose(value))
    else:
        normalized = normalize_inline_citation_markdown(
            strip_leading_markdown_title_heading(
                markdown_text, title=article_metadata.title
            )
        )
        if normalized_assets and "![" in normalized:
            normalized = rewrite_markdown_asset_links(normalized, normalized_assets)
        normalized = normalize_markdown_text(normalized)
        sections = plain_text_sections(normalized)
        inline_abstract, sections = split_leading_inline_abstract(sections)
        article_metadata.abstract = (
            normalize_inline_citation_markdown(
                inline_abstract
                or first_abstract_text(
                    abstract_text=article_metadata.abstract, sections=sections
                )
            )
            or None
        )
    references = build_references(metadata.get("references"))
    article = ArticleModel(
        _assess_quality=False,
        doi=doi or safe_text(metadata.get("doi")) or None,
        source=source,
        metadata=article_metadata,
        sections=sections,
        references=references,
        object_registry=registry,
        assets=normalized_assets,
        trace=list(trace or []),
        quality=Quality(
            warnings=list(warnings or []),
            asset_failures=[dict(record) for record in asset_failures or ()],
        ),
    )
    if is_pdf and not source.endswith("_pdf"):
        from ..provider_catalog import (
            acquisition_for_provider_route,
            provider_for_source,
        )

        article.acquisition = acquisition_for_provider_route(
            provider_for_source(source), "browser_pdf"
        )
    diagnostics_payload = availability_diagnostics
    has_provider_diagnostics = diagnostics_payload is not None
    if diagnostics_payload is None and body_sections is not None and not is_pdf:
        from ..quality.html_availability import (
            assess_structured_article_fulltext_availability,
        )

        diagnostics_payload = assess_structured_article_fulltext_availability(
            article, title=article_metadata.title
        ).to_dict()
    elif diagnostics_payload is None:
        from ..quality.html_availability import assess_plain_text_fulltext_availability

        diagnostics_payload = assess_plain_text_fulltext_availability(
            normalized,
            article_metadata.__dict__,
            title=article_metadata.title,
        ).to_dict()
    apply_quality_assessment(
        article,
        availability_diagnostics=diagnostics_payload,
        semantic_losses=semantic_losses,
        extra_flags=quality_flags,
        recompute_tokens=False,
        allow_downgrade_from_diagnostics=allow_downgrade_from_diagnostics
        and has_provider_diagnostics,
    )
    if registry is not None:
        from ..quality.formulas import audit_formula_images

        audit_formula_images(article)
    return article


__all__ = [
    "article_from_markdown",
    "build_metadata",
    "build_references",
    "local_asset_link",
    "metadata_only_article",
]

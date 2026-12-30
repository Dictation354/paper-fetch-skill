"""Core structural codecs, independent of CLI requests and cache storage."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, replace
from typing import Any, cast

from ..acquisition import coerce_acquisition_provenance
from ..publication_dates import normalize_publication_dates
from ..tracing import TraceEvent
from ..utils import normalize_reference_raw, normalize_text
from .quality import coerce_asset_integer, coerce_asset_provenance, coerce_asset_timing
from .schema import (
    ArticleModel,
    Asset,
    FetchEnvelope,
    Metadata,
    Quality,
    Reference,
    Section,
    SourceKind,
    SupplementaryResult,
)


def metadata_from_payload(value: Mapping[str, Any] | None) -> Metadata | None:
    if value is None:
        return None
    from .attribution import attribution_fields

    return Metadata(
        **attribution_fields(value),
        title=normalize_text(value.get("title")) or None,
        authors=[
            normalize_text(item)
            for item in value.get("authors") or []
            if normalize_text(item)
        ],
        abstract=normalize_text(value.get("abstract")) or None,
        journal=normalize_text(value.get("journal")) or None,
        article_type=normalize_text(value.get("article_type")) or None,
        publication_dates=normalize_publication_dates(value.get("publication_dates")),
        relations=list(value.get("relations") or []),
        update_to=list(value.get("update_to") or []),
        keywords=[
            normalize_text(item)
            for item in value.get("keywords") or []
            if normalize_text(item)
        ],
        license_urls=[
            normalize_text(item)
            for item in value.get("license_urls") or []
            if normalize_text(item)
        ],
        landing_page_url=normalize_text(value.get("landing_page_url")) or None,
    )


def trace_from_payload(value: Any) -> list[TraceEvent]:
    if not isinstance(value, list) or any(
        not isinstance(entry, Mapping) for entry in value
    ):
        raise ValueError("trace must be a list of structured TraceEvent objects")
    events = []
    for entry in value:
        fields = dict(entry)
        span = fields.pop("span_id", None)
        fields.pop("parent_span_id", None)
        if fields.get("attempt_id") is None:
            fields["attempt_id"] = span
        events.append(TraceEvent(**fields))
    return events


def quality_from_payload(value: Mapping[str, Any] | None) -> Quality:
    if not isinstance(value, Mapping):
        raise ValueError("quality is required")
    fields = dict(value)
    fields.setdefault("extraction_revision", None)
    return Quality(**fields)


def article_from_payload(value: Mapping[str, Any] | None) -> ArticleModel | None:
    if value is None:
        return None
    metadata = metadata_from_payload(value.get("metadata"))
    if metadata is None:
        return None
    if not str(value.get("source", "")).endswith("_pdf") and any(
        not item.get("source_scope_id")
        or not item.get("region")
        or "parent_id" not in item
        for item in value.get("sections") or []
    ):
        raise ValueError("Missing v10 source section ownership")
    sections = [
        Section(
            heading=normalize_text(entry.get("heading")) or "",
            level=int(entry.get("level") or 0),
            kind=normalize_text(entry.get("kind")) or "body",
            text=str(entry.get("text") or ""),
            source_selector=entry.get("source_selector"),
            language=entry.get("language"),
            section_id=entry.get("section_id"),
            parent_id=entry.get("parent_id"),
            continuation_of=entry.get("continuation_of"),
            source_order=entry.get("source_order", 0),
            source_scope_id=entry.get("source_scope_id", ""),
            source_heading_level=entry.get("source_heading_level"),
            region=entry.get("region", ""),
        )
        for entry in value.get("sections") or []
        if isinstance(entry, Mapping)
    ]
    references = [
        Reference(
            raw=normalize_reference_raw(entry.get("raw")) or "",
            doi=normalize_text(entry.get("doi")) or None,
            title=normalize_text(entry.get("title")) or None,
            year=normalize_text(entry.get("year")) or None,
            group_intro=str(entry.get("group_intro") or "").strip() or None,
        )
        for entry in value.get("references") or []
        if isinstance(entry, Mapping) and normalize_text(entry.get("raw"))
    ]
    quality = quality_from_payload(
        value.get("quality") if isinstance(value.get("quality"), Mapping) else None
    )

    return ArticleModel(
        _assess_quality=False,
        doi=normalize_text(value.get("doi")) or None,
        source=cast(SourceKind, normalize_text(value.get("source")) or "crossref_meta"),
        metadata=metadata,
        acquisition=coerce_acquisition_provenance(value.get("acquisition")),
        diagnostics=dict(value.get("diagnostics") or {}),
        sections=sections,
        references=references,
        assets=[
            Asset(
                kind=normalize_text(entry.get("kind")) or "",
                heading=normalize_text(entry.get("heading")) or "",
                caption=normalize_text(entry.get("caption")) or None,
                url=normalize_text(entry.get("url")) or None,
                path=normalize_text(entry.get("path")) or None,
                section=normalize_text(entry.get("section")) or None,
                render_state=normalize_text(entry.get("render_state")) or None,
                anchor_key=normalize_text(entry.get("anchor_key")) or None,
                download_tier=normalize_text(entry.get("download_tier")) or None,
                download_url=normalize_text(entry.get("download_url")) or None,
                preview_url=normalize_text(entry.get("preview_url")) or None,
                full_size_url=normalize_text(entry.get("full_size_url")) or None,
                original_url=normalize_text(entry.get("original_url")) or None,
                source_url=normalize_text(entry.get("source_url")) or None,
                source_path=normalize_text(entry.get("source_path")) or None,
                source_href=normalize_text(entry.get("source_href")) or None,
                content_type=normalize_text(entry.get("content_type")) or None,
                downloaded_bytes=coerce_asset_integer(entry.get("downloaded_bytes")),
                width=coerce_asset_integer(entry.get("width")),
                height=coerce_asset_integer(entry.get("height")),
                preview_accepted=bool(entry["preview_accepted"]),
                browser_backend=normalize_text(entry.get("browser_backend")) or None,
                final_fetcher=normalize_text(entry.get("final_fetcher")) or None,
                recovery_attempts=[
                    dict(attempt)
                    for attempt in entry.get("recovery_attempts") or []
                    if isinstance(attempt, Mapping)
                ],
                provenance=coerce_asset_provenance(entry.get("provenance")),
                asset_timing=coerce_asset_timing(entry.get("asset_timing")),
                object_id=entry.get("object_id"),
                parent_anchor=entry.get("parent_anchor"),
                parent_role=entry.get("parent_role"),
                title=entry.get("title"),
                source_kind=entry.get("source_kind"),
                capture_kind=entry.get("capture_kind"),
                conversion=entry.get("conversion"),
                source_alt=entry.get("source_alt"),
                export_order=entry.get("export_order"),
                caption_bound=bool(entry.get("caption_bound", entry.get("caption"))),
                binding_status=entry.get("binding_status"),
            )
            for entry in value.get("assets") or []
            if isinstance(entry, Mapping)
        ],
        quality=quality,
        trace=trace_from_payload(value["trace"]),
    )


def envelope_from_payload(payload: Mapping[str, Any]) -> FetchEnvelope:
    forbidden = {
        "has_fulltext",
        "content_kind",
        "has_abstract",
        "warnings",
        "source_trail",
        "token_estimate",
        "token_estimate_breakdown",
    }
    if forbidden.intersection(payload) or not isinstance(
        payload.get("quality"), Mapping
    ):
        raise ValueError("Unsupported fetch-envelope structure.")
    article_payload = payload.get("article")
    if isinstance(article_payload, Mapping):
        if {"quality", "acquisition", "trace", "diagnostics"}.intersection(
            article_payload
        ):
            raise ValueError("Envelope article must contain content fields only.")
        article = article_from_payload(
            {
                **article_payload,
                "quality": payload["quality"],
                "acquisition": payload["acquisition"],
                "trace": payload["trace"],
                "diagnostics": payload.get("diagnostics") or {},
            }
        )
    else:
        article = None
    if article is not None:
        quality, acquisition, trace = (
            article.quality,
            article.acquisition,
            article.trace,
        )
    else:
        quality = quality_from_payload(payload["quality"])
        acquisition = coerce_acquisition_provenance(payload["acquisition"])
        trace = trace_from_payload(payload["trace"])
    supplementary = payload.get("supplementary")
    envelope = FetchEnvelope(
        doi=payload["doi"],
        source=payload["source"],
        target=payload["target"],
        supplementary=SupplementaryResult(**supplementary)
        if isinstance(supplementary, Mapping)
        else None,
        quality=quality,
        acquisition=acquisition,
        diagnostics=dict(payload.get("diagnostics") or {}),
        trace=trace,
        article=article,
        markdown=payload["markdown"],
        metadata=metadata_from_payload(payload.get("metadata")),
        diagnostic_artifacts=[dict(item) for item in payload["diagnostic_artifacts"]],
    )

    if "render_sections" in envelope.diagnostics:
        envelope.__dict__["_render_sections"] = [
            (pos, Section(**s))
            for pos, s in envelope.diagnostics.pop("render_sections")
        ]
    return envelope


def model_to_payload(
    model: Metadata | Quality | ArticleModel | FetchEnvelope,
) -> dict[str, Any]:
    """Encode the public model, omitting bibliography group introductions when absent."""
    if isinstance(model, FetchEnvelope) and model.article is not None:
        payload = asdict(replace(model, article=None))
        content = model.article
        payload["article"] = {
            "doi": content.doi,
            "source": content.source,
            "metadata": asdict(content.metadata),
            "sections": [asdict(item) for item in content.sections],
            "references": [asdict(item) for item in content.references],
            "assets": [asdict(item) for item in content.assets],
        }
    else:
        payload = asdict(model)
    if isinstance(model, FetchEnvelope) and hasattr(model, "_render_sections"):
        payload["diagnostics"]["render_sections"] = [
            (pos, {**asdict(section), "text": ""})
            for pos, section in model.__dict__["_render_sections"]
        ]
    article = payload if isinstance(model, ArticleModel) else payload.get("article")
    if article:
        for reference in article["references"]:
            if reference["group_intro"] is None:
                del reference["group_intro"]
    if isinstance(model, FetchEnvelope) and (supplementary := payload["supplementary"]):
        if not supplementary["discovery_failures"]:
            del supplementary["discovery_failures"]
        if supplementary["discovery_status"] is None:
            del supplementary["discovery_status"]
    return payload

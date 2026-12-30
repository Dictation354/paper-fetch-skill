"""Article content classification and quality assessment helpers."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, cast

from ..reason_codes import (
    ABSTRACT_ONLY,
    ACCESS_PAGE_URL,
    CITATION_ABSTRACT_HTML_URL,
    DATA_ARTICLE_ACCESS_ABSTRACT,
    FINAL_URL_MATCHES_CITATION_ABSTRACT_HTML_URL,
    FULLTEXT,
    INSUFFICIENT_BODY,
    METADATA_ONLY,
    NO_ACCESS,
    PUBLISHER_PAYWALL,
    REDIRECTED_TO_ABSTRACT,
    WT_ABSTRACT_PAGE_TYPE,
)
from ..utils import normalize_text
from .markdown import strip_markdown_images
from .schema import (
    EXTRACTION_REVISION,
    ArticleModel,
    AssetDiagnostic,
    AssetDiagnosticStatus,
    AssetKindSummary,
    AssetLogicalKind,
    AssetProfile,
    AssetQualitySummary,
    BodyQualityMetrics,
    ContentKind,
    QualityConfidence,
    Section,
    SemanticLosses,
    TokenEstimateBreakdown,
)
from .sections import (
    _normalized_text_field,
    abstract_sections,
    combine_abstract_text,
    filtered_body_sections,
    first_abstract_text,
    renderable_body_sections,
)
from .tokens import build_token_estimate_breakdown

QUALITY_FLAG_ACCESS_GATE_DETECTED = "access_gate_detected"


QUALITY_FLAG_RETAINED_SOURCE_SECTIONS = "retained_source_sections_insufficient_body"
QUALITY_FLAG_INSUFFICIENT_BODY = INSUFFICIENT_BODY


QUALITY_FLAG_WEAK_BODY_STRUCTURE = "weak_body_structure"


QUALITY_FLAG_TABLE_FALLBACK_PRESENT = "table_fallback_present"


QUALITY_FLAG_TABLE_LAYOUT_DEGRADED = "table_layout_degraded"


QUALITY_FLAG_TABLE_SEMANTIC_LOSS = "table_semantic_loss"


QUALITY_FLAG_FORMULA_FALLBACK_PRESENT = "formula_fallback_present"
FORMULA_FALLBACK_WARNING = "Some formulas required degraded fallback rendering."


QUALITY_FLAG_FORMULA_MISSING_PRESENT = "formula_missing_present"


_ASSET_LOGICAL_KINDS: tuple[AssetLogicalKind, ...] = (
    "figure",
    "formula",
    "table",
    "supplement",
    "decoration",
)


_ASSET_DIAGNOSTIC_STATUSES: frozenset[str] = frozenset(
    {
        "available",
        "not_requested",
        "not_archived",
        "failed",
        "placeholder_suspected",
    }
)


_QUALITY_ACCESS_SIGNAL_TOKENS = frozenset(
    {
        PUBLISHER_PAYWALL,
        "access",
        "redirect",
        NO_ACCESS,
        "abstract_page",
        "citation_abstract",
        "wt_abstract",
        "preview",
        "limited",
        "teaser",
        "denied",
        "subscription",
    }
)


_QUALITY_DOWNGRADE_REASONS = frozenset(
    {
        PUBLISHER_PAYWALL,
        INSUFFICIENT_BODY,
        ABSTRACT_ONLY,
        NO_ACCESS,
        REDIRECTED_TO_ABSTRACT,
        ACCESS_PAGE_URL,
        FINAL_URL_MATCHES_CITATION_ABSTRACT_HTML_URL,
        DATA_ARTICLE_ACCESS_ABSTRACT,
        WT_ABSTRACT_PAGE_TYPE,
        CITATION_ABSTRACT_HTML_URL,
    }
)


def coerce_body_quality_metrics(
    value: BodyQualityMetrics | Mapping[str, Any] | None,
    *,
    figure_count: int | None = None,
) -> BodyQualityMetrics:
    if isinstance(value, BodyQualityMetrics):
        metrics = BodyQualityMetrics(
            char_count=int(value.char_count or 0),
            word_count=int(value.word_count or 0),
            body_block_count=int(value.body_block_count or 0),
            body_heading_count=int(value.body_heading_count or 0),
            body_to_abstract_ratio=float(value.body_to_abstract_ratio or 0.0),
            explicit_body_container=bool(value.explicit_body_container),
            post_abstract_body_run=bool(value.post_abstract_body_run),
            figure_count=int(value.figure_count or 0),
        )
    elif isinstance(value, Mapping):
        metrics = BodyQualityMetrics(
            char_count=int(value.get("char_count") or 0),
            word_count=int(value.get("word_count") or 0),
            body_block_count=int(value.get("body_block_count") or 0),
            body_heading_count=int(value.get("body_heading_count") or 0),
            body_to_abstract_ratio=float(value.get("body_to_abstract_ratio") or 0.0),
            explicit_body_container=bool(value.get("explicit_body_container")),
            post_abstract_body_run=bool(value.get("post_abstract_body_run")),
            figure_count=int(value.get("figure_count") or 0),
        )
    else:
        metrics = BodyQualityMetrics()
    if figure_count is not None:
        metrics.figure_count = int(figure_count or 0)
    return metrics


def coerce_semantic_losses(
    value: SemanticLosses | Mapping[str, Any] | None,
) -> SemanticLosses:
    if isinstance(value, SemanticLosses):
        return SemanticLosses(
            table_fallback_count=int(value.table_fallback_count or 0),
            table_layout_degraded_count=int(value.table_layout_degraded_count or 0),
            table_semantic_loss_count=int(value.table_semantic_loss_count or 0),
            formula_fallback_count=int(value.formula_fallback_count or 0),
            formula_missing_count=int(value.formula_missing_count or 0),
            formula_diagnostics=[dict(item) for item in value.formula_diagnostics],
        )
    if isinstance(value, Mapping):
        if "table_lossy_count" in value:
            raise ValueError("table_lossy_count is not part of the current schema")
        return SemanticLosses(
            table_fallback_count=int(value.get("table_fallback_count") or 0),
            table_layout_degraded_count=int(
                value.get("table_layout_degraded_count") or 0
            ),
            table_semantic_loss_count=int(value.get("table_semantic_loss_count") or 0),
            formula_fallback_count=int(value.get("formula_fallback_count") or 0),
            formula_missing_count=int(value.get("formula_missing_count") or 0),
            formula_diagnostics=[
                dict(item) for item in value.get("formula_diagnostics", [])
            ],
        )
    return SemanticLosses()


def classify_content(
    *,
    sections: Sequence[Section],
    abstract_text: str | None,
    quality_flags: Sequence[str] = (),
) -> ContentKind:
    if (
        QUALITY_FLAG_RETAINED_SOURCE_SECTIONS not in quality_flags
        and filtered_body_sections(sections)
    ):
        return "fulltext"
    if normalize_text(abstract_text) or abstract_sections(sections):
        return "abstract_only"
    return "metadata_only"


def classify_article_content(article: ArticleModel) -> ContentKind:
    metadata = getattr(article, "metadata", None)
    abstract_text = _normalized_text_field(getattr(metadata, "abstract", None))
    sections = list(getattr(article, "sections", []) or [])
    if not abstract_text:
        abstract_text = next(
            (
                _normalized_text_field(getattr(section, "text", None))
                for section in sections
                if _normalized_text_field(getattr(section, "kind", None)).lower()
                == "abstract"
                and _normalized_text_field(getattr(section, "text", None))
            ),
            "",
        )
    return classify_content(
        sections=sections,
        abstract_text=abstract_text,
        quality_flags=article.quality.flags
        if isinstance(article, ArticleModel)
        else (),
    )


def _dedupe_strings(values: Sequence[str] | None) -> list[str]:
    return list(
        dict.fromkeys(
            normalize_text(value) for value in (values or []) if normalize_text(value)
        )
    )


def coerce_asset_integer(value: Any) -> int | None:
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        return None
    try:
        integer = int(value)
    except ValueError:
        return None
    return integer if integer >= 0 else None


def coerce_asset_provenance(value: Any) -> list[str]:
    """Normalize additive asset provenance."""

    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        return []
    return _dedupe_strings([str(item) for item in value])


_ASSET_TIMING_FIELDS = (
    "queue_ms",
    "candidate_resolution_ms",
    "dns_policy_validation_ms",
    "connect_to_headers_ttfb_ms",
    "body_stream_ms",
    "browser_recovery_ms",
    "retry_wait_ms",
    "conversion_ms",
    "save_ms",
    "total_ms",
)


def coerce_asset_timing(value: Any) -> dict[str, Any]:
    """Keep only bounded aggregate timing fields and the terminal status."""

    if not isinstance(value, Mapping):
        return {}
    result: dict[str, Any] = {}
    optional_fields = (
        field
        for field in ("direct_first_attempt_ms", "direct_retry_attempt_ms")
        if field in value
    )
    for field_name in (*_ASSET_TIMING_FIELDS, *optional_fields):
        try:
            elapsed = max(float(value.get(field_name) or 0.0), 0.0)
            result[field_name] = round(elapsed, 3)
        except (TypeError, ValueError):
            result[field_name] = 0.0
    status = normalize_text(str(value.get("status") or "")).lower()
    if status:
        result["status"] = status[:64]
    return result


def _coerce_diagnostic_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, Mapping):
        return {
            normalize_text(str(key)): _coerce_diagnostic_value(item)
            for key, item in value.items()
            if normalize_text(str(key))
        }
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_coerce_diagnostic_value(item) for item in value]
    return normalize_text(str(value))


def coerce_asset_failure_diagnostics(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        return []
    failures: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, Mapping):
            continue
        normalized = _coerce_diagnostic_value(item)
        if isinstance(normalized, dict) and normalized:
            failures.append(normalized)
    return failures


def _nonnegative_int(value: Any) -> int:
    try:
        return max(int(value or 0), 0)
    except (TypeError, ValueError):
        return 0


def _optional_nonnegative_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return None


def _asset_logical_kind(value: Any) -> AssetLogicalKind:
    normalized = normalize_text(str(value or "")).lower()
    return (
        cast(AssetLogicalKind, normalized)
        if normalized in _ASSET_LOGICAL_KINDS
        else "decoration"
    )


def _asset_profile(value: Any) -> AssetProfile:
    normalized = normalize_text(str(value or "")).lower()
    return (
        cast(AssetProfile, normalized)
        if normalized in {"none", "body", "all"}
        else "none"
    )


def _asset_diagnostic_status(value: Any) -> AssetDiagnosticStatus:
    normalized = normalize_text(str(value or "")).lower()
    if normalized in _ASSET_DIAGNOSTIC_STATUSES:
        return cast(AssetDiagnosticStatus, normalized)
    return "not_requested"


def _coerce_asset_kind_summary(value: Any) -> AssetKindSummary:
    if isinstance(value, AssetKindSummary):
        payload: Mapping[str, Any] = {
            "total": value.total,
            "requested": value.requested,
            "full_size": value.full_size,
            "accepted_preview": value.accepted_preview,
            "fallback_preview": value.fallback_preview,
            "failed": value.failed,
            "placeholder_suspected": value.placeholder_suspected,
            "not_requested": value.not_requested,
            "not_archived": value.not_archived,
        }
    elif isinstance(value, Mapping):
        payload = value
    else:
        raise ValueError("Asset kind summary must use the current schema")
    return AssetKindSummary(
        total=_nonnegative_int(payload.get("total")),
        requested=_nonnegative_int(payload.get("requested")),
        full_size=_nonnegative_int(payload.get("full_size")),
        accepted_preview=_nonnegative_int(payload.get("accepted_preview")),
        fallback_preview=_nonnegative_int(payload.get("fallback_preview")),
        failed=_nonnegative_int(payload.get("failed")),
        placeholder_suspected=_nonnegative_int(payload.get("placeholder_suspected")),
        not_requested=_nonnegative_int(payload.get("not_requested")),
        not_archived=_nonnegative_int(payload.get("not_archived")),
    )


def _coerce_asset_diagnostic(value: Any) -> AssetDiagnostic | None:
    if isinstance(value, AssetDiagnostic):
        payload: Mapping[str, Any] = {
            "request_profile": value.request_profile,
            "region": value.region,
            "object_id": value.object_id,
            "kind": value.kind,
            "status": value.status,
            "download_tier": value.download_tier,
            "path": value.path,
            "real_mime": value.real_mime,
            "byte_count": value.byte_count,
            "width": value.width,
            "height": value.height,
            "preview_accepted": value.preview_accepted,
            "sha256": value.sha256,
            "failure_code": value.failure_code,
            "provenance": value.provenance,
            "suspected_reasons": value.suspected_reasons,
        }
    elif isinstance(value, Mapping):
        payload = value
    else:
        return None
    return AssetDiagnostic(
        request_profile=_asset_profile(payload.get("request_profile")),
        region=payload.get("region", "body"),
        object_id=payload.get("object_id"),
        kind=_asset_logical_kind(payload.get("kind")),
        status=_asset_diagnostic_status(payload.get("status")),
        download_tier=normalize_text(payload.get("download_tier")) or None,
        path=normalize_text(payload.get("path")) or None,
        real_mime=normalize_text(payload.get("real_mime")).lower() or None,
        byte_count=_optional_nonnegative_int(payload.get("byte_count")),
        width=_optional_nonnegative_int(payload.get("width")),
        height=_optional_nonnegative_int(payload.get("height")),
        preview_accepted=bool(payload.get("preview_accepted")),
        sha256=normalize_text(payload.get("sha256")).lower() or None,
        failure_code=normalize_text(payload.get("failure_code")).lower() or None,
        provenance=coerce_asset_provenance(payload.get("provenance")),
        suspected_reasons=_dedupe_strings(payload.get("suspected_reasons")),
    )


def coerce_asset_quality_summary(value: Any) -> AssetQualitySummary:
    """Load an asset summary encoded with the current schema."""

    if isinstance(value, AssetQualitySummary):
        payload: Mapping[str, Any] = {
            "audited": value.audited,
            "requested": value.requested,
            "profile": value.profile,
            "expected": value.expected,
            "discovered": value.discovered,
            "attempted": value.attempted,
            "local": value.local,
            "full_size": value.full_size,
            "accepted_preview": value.accepted_preview,
            "fallback_preview": value.fallback_preview,
            "failed": value.failed,
            "placeholder_suspected": value.placeholder_suspected,
            "not_requested": value.not_requested,
            "not_archived": value.not_archived,
            "remote_link_count": value.remote_link_count,
            "remote_only_count": value.remote_only_count,
            "failure_codes": value.failure_codes,
            "issue_codes": value.issue_codes,
            "by_kind": value.by_kind,
            "diagnostics": value.diagnostics,
        }
    elif isinstance(value, Mapping):
        if not value:
            raise ValueError("Asset quality summary must use the current schema")
        payload = value
    else:
        raise ValueError("Asset quality summary must use the current schema")
    raw_by_kind = payload.get("by_kind")
    by_kind = {
        kind: _coerce_asset_kind_summary(
            raw_by_kind.get(kind) if isinstance(raw_by_kind, Mapping) else None
        )
        for kind in _ASSET_LOGICAL_KINDS
    }
    raw_diagnostics = payload.get("diagnostics")
    diagnostics = [
        diagnostic
        for item in (
            raw_diagnostics
            if isinstance(raw_diagnostics, Sequence)
            and not isinstance(raw_diagnostics, (str, bytes, bytearray))
            else []
        )
        if (diagnostic := _coerce_asset_diagnostic(item)) is not None
    ]
    return AssetQualitySummary(
        audited=bool(payload.get("audited")),
        requested=bool(payload.get("requested")),
        profile=_asset_profile(payload.get("profile")),
        expected=(
            _nonnegative_int(payload.get("expected"))
            if payload.get("expected") is not None
            else None
        ),
        discovered=_nonnegative_int(payload.get("discovered", payload.get("total"))),
        attempted=_nonnegative_int(payload.get("attempted")),
        local=_nonnegative_int(payload.get("local")),
        full_size=_nonnegative_int(payload.get("full_size")),
        accepted_preview=_nonnegative_int(payload.get("accepted_preview")),
        fallback_preview=_nonnegative_int(payload.get("fallback_preview")),
        failed=_nonnegative_int(payload.get("failed")),
        placeholder_suspected=_nonnegative_int(payload.get("placeholder_suspected")),
        not_requested=_nonnegative_int(payload.get("not_requested")),
        not_archived=_nonnegative_int(payload.get("not_archived")),
        remote_link_count=_nonnegative_int(payload.get("remote_link_count")),
        remote_only_count=_nonnegative_int(payload.get("remote_only_count")),
        failure_codes=_dedupe_strings(payload.get("failure_codes")),
        issue_codes=_dedupe_strings(payload.get("issue_codes")),
        by_kind=by_kind,
        diagnostics=diagnostics,
    )


def _word_count(text: str) -> int:
    normalized = normalize_text(text)
    if not normalized:
        return 0
    return len(re.findall(r"\w+", normalized, flags=re.UNICODE))


def _article_body_quality_metrics(article: ArticleModel) -> BodyQualityMetrics:
    body_sections = filtered_body_sections(article.sections)
    body_chunks = [
        text
        for section in body_sections
        if (text := strip_markdown_images(section.text))
    ]
    body_text = normalize_text("\n\n".join(body_chunks))
    abstract_text = first_abstract_text(
        abstract_text=article.metadata.abstract, sections=article.sections
    )
    abstract_word_count = _word_count(abstract_text)
    word_count = _word_count(body_text)
    body_to_abstract_ratio = (
        word_count / max(abstract_word_count, 1)
        if abstract_word_count
        else (float(word_count) if word_count else 0.0)
    )
    figure_count = len(
        [
            asset
            for asset in article.assets
            if normalize_text(asset.kind).lower() == "figure"
            and normalize_text(asset.section).lower() != "supplementary"
        ]
    )
    return BodyQualityMetrics(
        char_count=len(body_text),
        word_count=word_count,
        body_block_count=len(body_sections),
        body_heading_count=len(
            [section for section in body_sections if normalize_text(section.heading)]
        ),
        body_to_abstract_ratio=body_to_abstract_ratio,
        explicit_body_container=False,
        post_abstract_body_run=False,
        figure_count=figure_count,
    )


def _quality_body_metrics(
    article: ArticleModel,
    *,
    availability_diagnostics: Mapping[str, Any] | None,
) -> BodyQualityMetrics:
    article_metrics = _article_body_quality_metrics(article)
    if not isinstance(availability_diagnostics, Mapping):
        return article_metrics
    diagnostics_metrics = coerce_body_quality_metrics(
        availability_diagnostics.get("body_metrics")
        if isinstance(availability_diagnostics.get("body_metrics"), Mapping)
        else None,
        figure_count=int(availability_diagnostics.get("figure_count") or 0),
    )
    has_article_metrics = any(
        (
            article_metrics.char_count,
            article_metrics.word_count,
            article_metrics.body_block_count,
            article_metrics.body_heading_count,
            article_metrics.figure_count,
        )
    )
    if not has_article_metrics:
        return diagnostics_metrics
    return BodyQualityMetrics(
        char_count=article_metrics.char_count,
        word_count=article_metrics.word_count,
        body_block_count=article_metrics.body_block_count,
        body_heading_count=article_metrics.body_heading_count,
        body_to_abstract_ratio=article_metrics.body_to_abstract_ratio,
        explicit_body_container=article_metrics.explicit_body_container
        or diagnostics_metrics.explicit_body_container,
        post_abstract_body_run=article_metrics.post_abstract_body_run
        or diagnostics_metrics.post_abstract_body_run,
        figure_count=max(
            article_metrics.figure_count, diagnostics_metrics.figure_count
        ),
    )


def _diagnostic_access_gate_signals(value: Mapping[str, Any] | None) -> list[str]:
    if not isinstance(value, Mapping):
        return []
    signals = [
        normalize_text(value.get("reason")).lower(),
        *[
            normalize_text(item).lower()
            for item in value.get("blocking_fallback_signals") or []
        ],
        *[
            normalize_text(item).lower()
            for item in value.get("hard_negative_signals") or []
        ],
    ]
    if value.get("accepted") is False:
        signals.extend(
            normalize_text(item).lower()
            for item in value.get("soft_positive_signals") or []
        )
    return [signal for signal in signals if signal]


def _diagnostics_access_gate_detected(value: Mapping[str, Any] | None) -> bool:
    if isinstance(value, Mapping) and [
        item
        for item in value.get("blocking_fallback_signals") or []
        if normalize_text(item)
    ]:
        return True
    for signal in _diagnostic_access_gate_signals(value):
        if any(token in signal for token in _QUALITY_ACCESS_SIGNAL_TOKENS):
            return True
    return False


def _has_weak_body_structure(metrics: BodyQualityMetrics) -> bool:
    if metrics.word_count <= 0 and metrics.char_count <= 0:
        return False
    if metrics.explicit_body_container or metrics.post_abstract_body_run:
        return False
    if metrics.body_block_count >= 2 and metrics.body_heading_count >= 1:
        return False
    return True


def _diagnostics_require_downgrade(
    diagnostics: Mapping[str, Any] | None,
) -> bool:
    if not isinstance(diagnostics, Mapping):
        return False
    if [
        item
        for item in diagnostics.get("blocking_fallback_signals") or []
        if normalize_text(item)
    ]:
        return True
    if diagnostics.get("accepted") is not False:
        return False
    reason = normalize_text(diagnostics.get("reason")).lower()
    if reason in _QUALITY_DOWNGRADE_REASONS:
        return True
    return _diagnostics_access_gate_detected(diagnostics)


def _refresh_article_quality(
    article: ArticleModel,
    *,
    explicit_content_kind: ContentKind | None = None,
    recompute_tokens: bool = True,
) -> None:
    abstract_text = first_abstract_text(
        abstract_text=article.metadata.abstract, sections=article.sections
    )
    if abstract_text and not normalize_text(article.metadata.abstract):
        article.metadata.abstract = abstract_text
    if (
        recompute_tokens
        or article.quality.token_estimate_breakdown == TokenEstimateBreakdown()
    ):
        token_estimate_breakdown = build_token_estimate_breakdown(
            abstract_text=article.metadata.abstract,
            sections=article.sections,
            references=article.references,
        )
        article.quality.token_estimate_breakdown = token_estimate_breakdown
    token_estimate_breakdown = article.quality.token_estimate_breakdown
    if recompute_tokens or article.quality.token_estimate <= 0:
        article.quality.token_estimate = (
            token_estimate_breakdown.abstract + token_estimate_breakdown.body
        )
    content_kind: ContentKind = explicit_content_kind or classify_content(
        sections=article.sections,
        abstract_text=article.metadata.abstract,
        quality_flags=article.quality.flags,
    )
    article.quality.content_kind = content_kind
    article.quality.has_abstract = bool(abstract_text)
    article.quality.has_fulltext = content_kind == FULLTEXT


def _downgrade_article(article: ArticleModel, *, target_kind: ContentKind) -> None:
    if target_kind == METADATA_ONLY:
        article.sections = []
        article.assets = []
        _refresh_article_quality(article, explicit_content_kind="metadata_only")
        return
    article.sections = [
        section
        for section in article.sections
        if normalize_text(section.kind).lower() == "abstract"
    ]
    article.assets = []
    if not first_abstract_text(
        abstract_text=article.metadata.abstract, sections=article.sections
    ):
        article.sections = []
        _refresh_article_quality(article, explicit_content_kind="metadata_only")
        return
    _refresh_article_quality(article, explicit_content_kind="abstract_only")


def _semantic_loss_warning_messages(losses: SemanticLosses) -> list[str]:
    warnings: list[str] = []
    if losses.table_fallback_count:
        warnings.append(
            "Some tables could only be retained as original-resource fallbacks; structured table data may be incomplete."
        )
    if losses.table_semantic_loss_count:
        warnings.append("Some tables lost semantic content during Markdown conversion.")
    if losses.table_layout_degraded_count:
        warnings.append(
            "Some tables were flattened lossily for Markdown output; merged-cell structure was not preserved exactly."
        )
    if losses.degraded_formulas:
        warnings.append(FORMULA_FALLBACK_WARNING)
    if losses.formula_missing_count:
        warnings.append(
            "Some formulas could not be converted faithfully and were replaced with explicit placeholders."
        )
    return warnings


def update_formula_fallback_quality(article: ArticleModel) -> None:
    """Apply late formula diagnostics without repeating the body assessment."""
    quality = article.quality
    losses = quality.semantic_losses
    quality.warnings = [w for w in quality.warnings if w != FORMULA_FALLBACK_WARNING]
    quality.flags = [
        f for f in quality.flags if f != QUALITY_FLAG_FORMULA_FALLBACK_PRESENT
    ]
    if losses.degraded_formulas:
        quality.flags.append(QUALITY_FLAG_FORMULA_FALLBACK_PRESENT)
    if (
        losses.formula_missing_count
        and QUALITY_FLAG_FORMULA_MISSING_PRESENT not in quality.flags
    ):
        quality.flags.append(QUALITY_FLAG_FORMULA_MISSING_PRESENT)
    for warning in _semantic_loss_warning_messages(losses):
        if warning not in quality.warnings:
            quality.warnings.append(warning)
    if quality.confidence != "low":
        quality.confidence = _resolve_quality_confidence(
            content_kind=quality.content_kind,
            flags=quality.flags,
            semantic_losses=losses,
            diagnostics=None,
        )


def _resolve_quality_confidence(
    *,
    content_kind: ContentKind,
    flags: Sequence[str],
    semantic_losses: SemanticLosses,
    diagnostics: Mapping[str, Any] | None,
) -> QualityConfidence:
    normalized_flags = set(_dedupe_strings(flags))
    hard_negative = bool(
        isinstance(diagnostics, Mapping)
        and [
            normalize_text(item)
            for item in diagnostics.get("hard_negative_signals") or []
            if normalize_text(item)
        ]
    )
    if (
        content_kind != FULLTEXT
        or hard_negative
        or QUALITY_FLAG_ACCESS_GATE_DETECTED in normalized_flags
        or QUALITY_FLAG_INSUFFICIENT_BODY in normalized_flags
    ):
        return "low"
    if (
        QUALITY_FLAG_WEAK_BODY_STRUCTURE in normalized_flags
        or semantic_losses.table_fallback_count > 0
        or semantic_losses.table_semantic_loss_count > 0
        or semantic_losses.degraded_formulas
        or semantic_losses.formula_missing_count > 0
    ):
        return "medium"
    return "high"


def apply_quality_assessment(
    article: ArticleModel,
    *,
    availability_diagnostics: Mapping[str, Any] | None = None,
    semantic_losses: SemanticLosses | Mapping[str, Any] | None = None,
    extra_flags: Sequence[str] | None = None,
    allow_downgrade_from_diagnostics: bool = False,
    recompute_tokens: bool = True,
) -> ArticleModel:
    losses = coerce_semantic_losses(semantic_losses)
    body_metrics = _quality_body_metrics(
        article, availability_diagnostics=availability_diagnostics
    )
    flags = _dedupe_strings(extra_flags)
    retained = QUALITY_FLAG_RETAINED_SOURCE_SECTIONS in article.quality.flags
    if retained:
        flags.append(QUALITY_FLAG_RETAINED_SOURCE_SECTIONS)
    reason = normalize_text(
        (availability_diagnostics or {}).get("reason")
        if isinstance(availability_diagnostics, Mapping)
        else ""
    ).lower()

    if _diagnostics_access_gate_detected(availability_diagnostics):
        flags.append(QUALITY_FLAG_ACCESS_GATE_DETECTED)
    if reason == INSUFFICIENT_BODY:
        flags.append(QUALITY_FLAG_INSUFFICIENT_BODY)
    if article.quality.content_kind == FULLTEXT and _has_weak_body_structure(
        body_metrics
    ):
        flags.append(QUALITY_FLAG_WEAK_BODY_STRUCTURE)
    if losses.table_fallback_count > 0:
        flags.append(QUALITY_FLAG_TABLE_FALLBACK_PRESENT)
    if losses.table_layout_degraded_count > 0:
        flags.append(QUALITY_FLAG_TABLE_LAYOUT_DEGRADED)
    if losses.table_semantic_loss_count > 0:
        flags.append(QUALITY_FLAG_TABLE_SEMANTIC_LOSS)
    if losses.degraded_formulas:
        flags.append(QUALITY_FLAG_FORMULA_FALLBACK_PRESENT)
    if losses.formula_missing_count > 0:
        flags.append(QUALITY_FLAG_FORMULA_MISSING_PRESENT)

    article.quality.flags = _dedupe_strings(flags)
    if (
        allow_downgrade_from_diagnostics
        and QUALITY_FLAG_RETAINED_SOURCE_SECTIONS not in flags
        and _diagnostics_require_downgrade(availability_diagnostics)
    ):
        raw_target_kind = normalize_text(
            (availability_diagnostics or {}).get("content_kind")
            if isinstance(availability_diagnostics, Mapping)
            else ""
        ).lower()
        if raw_target_kind == METADATA_ONLY:
            target_kind: ContentKind = "metadata_only"
        elif raw_target_kind == ABSTRACT_ONLY:
            target_kind = "abstract_only"
        else:
            target_kind = (
                "abstract_only"
                if first_abstract_text(
                    abstract_text=article.metadata.abstract, sections=article.sections
                )
                else "metadata_only"
            )
        _downgrade_article(article, target_kind=target_kind)
    elif recompute_tokens or (
        not retained and QUALITY_FLAG_RETAINED_SOURCE_SECTIONS in flags
    ):
        _refresh_article_quality(article, recompute_tokens=recompute_tokens)

    article.quality.body_metrics = body_metrics
    article.quality.semantic_losses = losses
    article.quality.extraction_revision = EXTRACTION_REVISION
    article.quality.confidence = _resolve_quality_confidence(
        content_kind=article.quality.content_kind,
        flags=article.quality.flags,
        semantic_losses=losses,
        diagnostics=availability_diagnostics,
    )
    article.quality.warnings = _dedupe_strings(
        [*article.quality.warnings, *_semantic_loss_warning_messages(losses)]
    )
    return article


__all__ = [
    "QUALITY_FLAG_ACCESS_GATE_DETECTED",
    "QUALITY_FLAG_FORMULA_FALLBACK_PRESENT",
    "QUALITY_FLAG_FORMULA_MISSING_PRESENT",
    "QUALITY_FLAG_INSUFFICIENT_BODY",
    "QUALITY_FLAG_TABLE_FALLBACK_PRESENT",
    "QUALITY_FLAG_TABLE_LAYOUT_DEGRADED",
    "QUALITY_FLAG_TABLE_SEMANTIC_LOSS",
    "QUALITY_FLAG_WEAK_BODY_STRUCTURE",
    "_QUALITY_ACCESS_SIGNAL_TOKENS",
    "_QUALITY_DOWNGRADE_REASONS",
    "abstract_sections",
    "apply_quality_assessment",
    "classify_article_content",
    "classify_content",
    "coerce_asset_failure_diagnostics",
    "coerce_asset_integer",
    "coerce_asset_provenance",
    "coerce_asset_quality_summary",
    "coerce_asset_timing",
    "coerce_body_quality_metrics",
    "coerce_semantic_losses",
    "combine_abstract_text",
    "filtered_body_sections",
    "first_abstract_text",
    "renderable_body_sections",
]

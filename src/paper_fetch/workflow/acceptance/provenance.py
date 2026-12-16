"""Provenance."""

from __future__ import annotations

from collections.abc import Sequence

from ...acquisition import AcquisitionProvenance
from ...models.quality import QUALITY_FLAG_CACHED_WITH_CURRENT_REVISION
from ...models.schema import Quality
from ...provider_catalog import (
    acquisition_matches_provider_route,
    compile_route_execution_policy,
    provider_for_source,
)
from ...reason_codes import (
    ABSTRACT_ONLY,
    METADATA_ONLY,
    NOT_CONFIGURED,
    PDF_FALLBACK,
    RATE_LIMITED,
)
from ...tracing import TraceEvent, acquisition_fallback_used
from ...utils import normalize_text
from .models import (
    AssetAcceptanceFacet,
    AssetAcceptanceStatus,
    ContentAcceptanceFacet,
    ContentAcceptanceStatus,
    IdentityAcceptanceFacet,
    IdentityAcceptanceStatus,
    ProvenanceAcceptanceFacet,
    ProvenanceAcceptanceStatus,
)

_TRACE_FAILURE_OUTCOMES = frozenset(
    {"fail", "unavailable", "not_usable", RATE_LIMITED, NOT_CONFIGURED}
)
_TRACE_WARNING_OUTCOMES = frozenset(
    {"partial", "unavailable", "not_usable", "abstract_only"}
)
_TRACE_FALLBACK_CODES = frozenset({ABSTRACT_ONLY, METADATA_ONLY, PDF_FALLBACK})
_NON_DEGRADING_QUALITY_FLAGS = frozenset({QUALITY_FLAG_CACHED_WITH_CURRENT_REVISION})


def _normalized_codes(values: Sequence[str | None]) -> tuple[str, ...]:
    return tuple(
        sorted(
            {normalized for value in values if (normalized := normalize_text(value))}
        )
    )


def _trace_fact_code(event: TraceEvent) -> str:
    code = normalize_text(event.code).lower()
    if code:
        return code
    return ":".join(
        (
            normalize_text(event.stage).lower() or "trace",
            normalize_text(event.component).lower() or "unknown",
            normalize_text(event.outcome).lower() or "info",
        )
    )


def _trace_is_failure(event: TraceEvent) -> bool:
    outcome = normalize_text(event.outcome).lower()
    code = normalize_text(event.code).lower()
    return (
        outcome in _TRACE_FAILURE_OUTCOMES
        or code in {RATE_LIMITED, NOT_CONFIGURED}
        or event.http_status == 429
    )


def _structured_warning_codes(
    quality: Quality, asset: AssetAcceptanceFacet
) -> list[str | None]:
    losses = quality.semantic_losses
    codes: list[str | None] = [
        flag
        for flag in quality.flags
        if normalize_text(flag).lower() not in _NON_DEGRADING_QUALITY_FLAGS
    ]
    if losses.table_fallback_count:
        codes.append("table_fallback")
    if losses.table_layout_degraded_count:
        codes.append("table_layout_degraded")
    if losses.table_semantic_loss_count:
        codes.append("table_semantic_loss")
    if losses.degraded_formulas:
        codes.append("formula_fallback")
    if losses.formula_missing_count:
        codes.append("formula_missing")
    if asset.requested:
        codes.extend(asset.issue_codes)
    return codes


def _route_acceptance_satisfied(
    policy: str | None,
    *,
    acquisition: AcquisitionProvenance,
    identity: IdentityAcceptanceFacet,
    content: ContentAcceptanceFacet,
    asset: AssetAcceptanceFacet,
) -> bool:
    """Evaluate the compiled route contract against the matching facet only."""

    if policy == "metadata_identity":
        return identity.status == IdentityAcceptanceStatus.RESOLVED
    representation = normalize_text(acquisition.representation).lower()
    if policy == "provider_html_body":
        return (
            representation == "html"
            and content.status == ContentAcceptanceStatus.FULLTEXT
        )
    if policy == "structured_xml_body":
        return (
            representation == "xml"
            and content.status == ContentAcceptanceStatus.FULLTEXT
        )
    if policy == "validated_pdf":
        return (
            representation == "pdf"
            and content.status == ContentAcceptanceStatus.FULLTEXT
        )
    if policy == "validated_asset":
        return bool(
            asset.requested
            and (
                (asset.status == AssetAcceptanceStatus.COMPLETE and asset.local > 0)
                or (
                    asset.status == AssetAcceptanceStatus.NOT_APPLICABLE
                    and asset.audited
                    and asset.expected == 0
                )
            )
        )
    # Catalog extensions are fail-closed until this versioned evaluator knows
    # which public facet constitutes sufficient evidence.
    return False


def _provenance_facet(
    *,
    source: str | None,
    acquisition: AcquisitionProvenance | None,
    trace: Sequence[TraceEvent],
    quality: Quality,
    identity: IdentityAcceptanceFacet,
    asset: AssetAcceptanceFacet,
    content: ContentAcceptanceFacet,
    failure_code: str | None,
) -> ProvenanceAcceptanceFacet:
    normalized_source = normalize_text(source) or None
    source_provider = provider_for_source(normalized_source)
    acquisition_consistent = False
    route_acceptance_satisfied = False
    if acquisition_matches_provider_route(acquisition) and acquisition is not None:
        compiled_route = compile_route_execution_policy(
            acquisition.provider, acquisition.route
        )
        route_acceptance_satisfied = _route_acceptance_satisfied(
            compiled_route.acceptance_policy,
            acquisition=acquisition,
            identity=identity,
            content=content,
            asset=asset,
        )
        if source_provider is not None:
            acquisition_consistent = source_provider == acquisition.provider
        elif normalized_source == METADATA_ONLY:
            acquisition_consistent = acquisition.provider == "crossref"
        acquisition_consistent = acquisition_consistent and (
            acquisition.fallback_used == acquisition_fallback_used(trace)
        )
    has_resolve = any(
        normalize_text(event.stage).lower() == "resolve" for event in trace
    )
    has_provider_selection = any(
        normalize_text(event.stage).lower() in {"metadata", "fulltext"}
        and (normalize_text(event.provider) or normalize_text(event.component))
        for event in trace
    )
    has_terminal_route = any(
        normalize_text(event.stage).lower() in {"fulltext", "fallback"}
        and normalize_text(event.outcome).lower() not in {"attempt", "selected"}
        for event in trace
    )
    if (
        normalized_source
        and acquisition_consistent
        and route_acceptance_satisfied
        and has_resolve
        and has_provider_selection
        and has_terminal_route
    ):
        status = ProvenanceAcceptanceStatus.COMPLETE
    elif normalized_source or trace:
        status = ProvenanceAcceptanceStatus.PARTIAL
    else:
        status = ProvenanceAcceptanceStatus.MISSING

    trace_failures = [
        event
        for event in trace
        if _trace_is_failure(event)
        and not (
            content.status == ContentAcceptanceStatus.FULLTEXT
            and normalize_text(event.stage).lower() in {"resolve", "metadata"}
        )
    ]
    fallback_events = [
        event
        for event in trace
        if normalize_text(event.stage).lower() == "fallback"
        or normalize_text(event.code).lower() in _TRACE_FALLBACK_CODES
        or (
            content.status != ContentAcceptanceStatus.UNAVAILABLE
            and normalize_text(event.stage).lower() == "fulltext"
            and _trace_is_failure(event)
        )
    ]
    trace_warnings = [
        event
        for event in trace
        if normalize_text(event.outcome).lower() in _TRACE_WARNING_OUTCOMES
    ]
    return ProvenanceAcceptanceFacet(
        status=status,
        source=normalized_source,
        acquisition=acquisition,
        fallback_codes=_normalized_codes(
            [_trace_fact_code(event) for event in fallback_events]
        ),
        warning_codes=_normalized_codes(
            [
                *_structured_warning_codes(quality, asset),
                *[_trace_fact_code(event) for event in trace_warnings],
            ]
        ),
        failure_codes=_normalized_codes(
            [
                failure_code,
                *(asset.failure_codes if asset.requested else ()),
                *[_trace_fact_code(event) for event in trace_failures],
            ]
        ),
    )

"""Content."""

from __future__ import annotations

from collections.abc import Collection

from ...models.schema import (
    FetchEnvelope,
    Quality,
)
from ...reason_codes import (
    AUTH_REQUIRED,
    ERROR,
    NO_ACCESS,
    NOT_CONFIGURED,
    RATE_LIMITED,
)
from ...utils import normalize_text
from .models import (
    AcceptanceOutputKind,
    ContentAcceptanceFacet,
    ContentAcceptanceStatus,
    FetchAcceptanceFacet,
    FetchAcceptanceStatus,
    FormulaSummary,
    OutputAcceptanceFacet,
    OutputAcceptanceStatus,
)

_ACTION_REQUIRED_CODES = frozenset(
    {"ambiguous", AUTH_REQUIRED, NO_ACCESS, NOT_CONFIGURED, RATE_LIMITED}
)


def _fetch_facet(
    envelope: FetchEnvelope | None, failure_code: str | None
) -> FetchAcceptanceFacet:
    if envelope is not None:
        return FetchAcceptanceFacet(status=FetchAcceptanceStatus.OK, code=None)
    code = normalize_text(failure_code).lower() or ERROR
    status = (
        FetchAcceptanceStatus.ACTION_REQUIRED
        if code in _ACTION_REQUIRED_CODES
        else FetchAcceptanceStatus.FAILED
    )
    return FetchAcceptanceFacet(status=status, code=code)


def _formula_summary(quality: Quality) -> FormulaSummary | None:
    losses = quality.semantic_losses
    images = {
        d["asset_id"]: d
        for d in losses.formula_diagnostics
        if d.get("asset_id") and d.get("formula_source")
    }
    conversions = losses.rejected_tex_count
    if not images and not conversions:
        return None
    native = [d for d in images.values() if d["formula_source"] == "native_image"]
    unknown = sum(d["formula_source"] == "unknown_image" for d in images.values())
    return FormulaSummary(
        native_image=len(native),
        native_image_local=sum(bool(d.get("formula_local")) for d in native),
        unknown_image=unknown,
        conversion_fallback=conversions
        + sum(d["formula_source"] == "conversion_fallback" for d in images.values()),
    )


def _content_facet(
    envelope: FetchEnvelope | None, quality: Quality
) -> ContentAcceptanceFacet:
    if envelope is None:
        status = ContentAcceptanceStatus.UNAVAILABLE
        has_abstract = False
    else:
        status = ContentAcceptanceStatus(envelope.quality.content_kind)
        has_abstract = bool(envelope.quality.has_abstract)
    return ContentAcceptanceFacet(
        status=status,
        has_fulltext=status == ContentAcceptanceStatus.FULLTEXT,
        has_abstract=has_abstract,
        token_estimate=max(int(quality.token_estimate or 0), 0),
        semantic_losses=quality.semantic_losses,
        formula_summary=_formula_summary(quality),
    )


def _requested_output_kinds(
    envelope: FetchEnvelope | None,
    requested_outputs: Collection[AcceptanceOutputKind | str] | None,
) -> tuple[AcceptanceOutputKind, ...]:
    if requested_outputs is not None:
        return tuple(
            sorted(
                {AcceptanceOutputKind(value) for value in requested_outputs},
                key=lambda value: value.value,
            )
        )
    if envelope is None:
        return ()
    inferred: list[AcceptanceOutputKind] = []
    if envelope.article is not None:
        inferred.append(AcceptanceOutputKind.ARTICLE)
    if normalize_text(envelope.markdown):
        inferred.append(AcceptanceOutputKind.MARKDOWN)
    if envelope.metadata is not None:
        inferred.append(AcceptanceOutputKind.METADATA)
    return tuple(inferred)


def _output_facet(
    envelope: FetchEnvelope | None,
    requested_outputs: Collection[AcceptanceOutputKind | str] | None,
) -> OutputAcceptanceFacet:
    requested = _requested_output_kinds(envelope, requested_outputs)
    available_set: set[AcceptanceOutputKind] = set()
    if envelope is not None:
        if envelope.article is not None:
            available_set.add(AcceptanceOutputKind.ARTICLE)
        if normalize_text(envelope.markdown):
            available_set.add(AcceptanceOutputKind.MARKDOWN)
        if envelope.metadata is not None:
            available_set.add(AcceptanceOutputKind.METADATA)
    available = tuple(item for item in requested if item in available_set)
    missing = tuple(item for item in requested if item not in available_set)
    if not requested:
        status = OutputAcceptanceStatus.NOT_REQUESTED
    elif not missing:
        status = OutputAcceptanceStatus.COMPLETE
    elif available:
        status = OutputAcceptanceStatus.PARTIAL
    else:
        status = OutputAcceptanceStatus.MISSING
    return OutputAcceptanceFacet(status=status)

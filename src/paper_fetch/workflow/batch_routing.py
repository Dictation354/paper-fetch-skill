"""Shared provider-lane resolution and production concurrency policy."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from ..arxiv_id import arxiv_id_from_query, canonical_arxiv_doi
from ..errors import ProviderFailure
from ..provider_catalog import provider_batch_concurrency, provider_names
from ..publisher_identity import (
    extract_doi,
    infer_provider_from_doi,
    infer_provider_from_url,
    normalize_doi,
)
from ..reason_codes import NO_RESULT, NOT_SUPPORTED
from ..resolve.query import ResolvedQuery, direct_url_doi
from ..runtime import RuntimeContext
from ..utils import normalize_text
from .resolution import resolve_query_with_session_cache

GENERIC_BATCH_LANE = "generic"


@dataclass(frozen=True, slots=True)
class CliBatchItem:
    """One 1-based CLI input plus its statically inferred scheduling lane."""

    index: int
    query: str
    lane_key: str
    attempt: int = 1
    canonical_doi: str | None = None
    resolution_failure: ProviderFailure | None = None


def expected_doi_from_query(query: str) -> str | None:
    """Return the normalized DOI for a DOI-bearing query or arXiv identifier."""

    return canonical_arxiv_doi(arxiv_id_from_query(query)) or (
        normalize_doi(direct_url_doi(query) or extract_doi(query) or "") or None
    )


def initial_provider_lane(query: str) -> str:
    """Return a no-I/O lane hint for a DOI, URL, or unresolved title."""

    provider = infer_provider_from_url(query)
    if provider:
        return provider
    return infer_provider_from_doi(expected_doi_from_query(query)) or GENERIC_BATCH_LANE


def provider_lane_from_resolved(resolved: ResolvedQuery) -> str | None:
    """Derive the actual provider lane from a resolved-query result."""

    return (
        (resolved.provider_hint or "").strip().lower()
        or infer_provider_from_url(resolved.landing_url)
        or infer_provider_from_doi(resolved.doi)
    )


def resolve_batch_item_routing(
    item: CliBatchItem, *, context: RuntimeContext
) -> CliBatchItem:
    """Resolve generic inputs once for both scheduling and DOI deduplication."""

    if item.lane_key != GENERIC_BATCH_LANE:
        return item
    try:
        resolved = resolve_query_with_session_cache(item.query, context=context)
    except ProviderFailure as exc:
        # Carry a final answer into this attempt's normal error delivery. Keep
        # transient failures eligible for resolution at fetch time.
        retryable = exc.diagnostics.retryable
        if retryable is False or (
            retryable is None and exc.code in {NO_RESULT, NOT_SUPPORTED}
        ):
            return replace(item, resolution_failure=exc.with_updates())
        return item
    except Exception:
        # The fetch attempt remains the owner of resolution errors and diagnostics.
        return item
    return replace(
        item,
        lane_key=provider_lane_from_resolved(resolved) or item.lane_key,
        canonical_doi=normalize_doi(resolved.doi) or item.canonical_doi,
    )


def deduplicate_batch_items(
    items: list[CliBatchItem],
) -> tuple[list[CliBatchItem], dict[int, tuple[CliBatchItem, ...]]]:
    """Keep the first item for each canonical DOI and group its fan-out items."""

    representatives: list[CliBatchItem] = []
    owner_by_doi: dict[str, CliBatchItem] = {}
    duplicates: dict[int, list[CliBatchItem]] = {}
    for item in items:
        doi = normalize_doi(item.canonical_doi or "")
        if not doi:
            representatives.append(item)
            continue
        owner = owner_by_doi.get(doi)
        if owner is None:
            owner_by_doi[doi] = item
            representatives.append(item)
            continue
        duplicates.setdefault(owner.index, []).append(item)
    return representatives, {
        index: tuple(values) for index, values in duplicates.items()
    }


def fanout_batch_items(
    item: CliBatchItem,
    duplicates_by_owner: Mapping[int, tuple[CliBatchItem, ...]],
) -> tuple[CliBatchItem, ...]:
    """Return an executed item followed by its original-order logical duplicates."""

    return (item, *duplicates_by_owner.get(item.index, ()))


def provider_lane_limit(lane: object, *, global_limit: int) -> int:
    """Bound a resolved provider lane by its catalog-declared policy."""

    provider = normalize_text(str(lane)).lower()
    if provider == GENERIC_BATCH_LANE:
        return global_limit
    if provider not in provider_names():
        return 1
    return min(global_limit, provider_batch_concurrency(provider))


__all__ = [
    "GENERIC_BATCH_LANE",
    "CliBatchItem",
    "deduplicate_batch_items",
    "expected_doi_from_query",
    "fanout_batch_items",
    "initial_provider_lane",
    "provider_lane_from_resolved",
    "provider_lane_limit",
    "resolve_batch_item_routing",
]

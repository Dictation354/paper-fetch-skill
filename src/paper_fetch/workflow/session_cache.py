"""Request-local memoization for resolution, metadata and route probes."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar, cast

from ..metadata.types import ProviderMetadata
from ..providers.protocols import MetadataProvider
from ..publisher_identity import normalize_doi
from ..runtime import RuntimeContext

T = TypeVar("T")
_CACHE_MISSING = object()


RESOLVED_QUERY_KEY = "resolved_query"
CROSSREF_METADATA_KEY = "crossref_metadata"
PROVIDER_PROBE_KEY = "provider_metadata_probe"
LANDING_PDF_PROBE_KEY = "landing_citation_pdf_probe"


def cached_call(
    cache_key: tuple[str, ...],
    context: RuntimeContext,
    fn: Callable[[], T],
) -> T:
    cached = context.get_session_cache(cache_key, default=_CACHE_MISSING)
    if cached is not _CACHE_MISSING:
        return cached
    value = fn()
    context.set_session_cache(cache_key, value)
    return value


def fetch_crossref_metadata_with_session_cache(
    doi: str | None,
    *,
    crossref_client: MetadataProvider | None,
    context: RuntimeContext,
) -> ProviderMetadata | None:
    if not doi or crossref_client is None:
        return None
    normalized_doi = normalize_doi(doi) or doi

    def fetch_metadata() -> ProviderMetadata:
        return cast(
            ProviderMetadata,
            dict(crossref_client.fetch_metadata({"doi": normalized_doi})),
        )

    return cached_call(
        (CROSSREF_METADATA_KEY, normalized_doi),
        context,
        fetch_metadata,
    )

"""Tuple keys for workflow-level memoization."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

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

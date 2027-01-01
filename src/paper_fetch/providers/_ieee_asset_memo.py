"""Request-local memoization for IEEE multimedia discovery."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..http import redact_url_for_cache
from ..runtime import RuntimeContext
from ..utils import normalize_text


@dataclass(frozen=True, slots=True)
class MultimediaResponse:
    body: bytes = field(repr=False)
    url: str = field(repr=False)


def cached_multimedia_response(
    runtime_context: RuntimeContext | None,
    *,
    article_number: str,
    multimedia_url: str,
) -> MultimediaResponse | None:
    if runtime_context is None:
        return None
    return runtime_context.get_session_cache(
        _multimedia_cache_key(article_number, multimedia_url)
    )


def cache_multimedia_response(
    runtime_context: RuntimeContext | None,
    *,
    article_number: str,
    multimedia_url: str,
    body: bytes,
    response_url: str,
) -> None:
    if runtime_context is not None:
        runtime_context.set_session_cache(
            _multimedia_cache_key(article_number, multimedia_url),
            MultimediaResponse(body, response_url),
        )


def _multimedia_cache_key(article_number: str, multimedia_url: str) -> tuple[str, ...]:
    return (
        "ieee",
        "multimedia_assets",
        normalize_text(article_number),
        redact_url_for_cache(multimedia_url),
    )


__all__ = [
    "cache_multimedia_response",
    "cached_multimedia_response",
]

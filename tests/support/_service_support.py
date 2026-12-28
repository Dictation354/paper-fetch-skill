from __future__ import annotations

from paper_fetch.providers.base import (
    ProviderContent,
    RawFulltextPayload,
)
from paper_fetch.tracing import TraceEvent


def _typed_payload(
    *,
    provider: str,
    source_url: str,
    content_type: str,
    body: bytes,
    route_kind: str,
    markdown_text: str | None = None,
    reason: str | None = None,
    warnings: list[str] | None = None,
    events: list[TraceEvent] | None = None,
    needs_local_copy: bool = False,
) -> RawFulltextPayload:
    return RawFulltextPayload(
        provider=provider,
        content=ProviderContent(
            route_kind=route_kind,
            source_url=source_url,
            content_type=content_type,
            body=body,
            markdown_text=markdown_text,
            reason=reason,
            needs_local_copy=needs_local_copy,
        ),
        warnings=list(warnings or []),
        trace=list(events or []),
    )

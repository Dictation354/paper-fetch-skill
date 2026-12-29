"""Compile non-authorizing provider-catalog request settings.

Catalog hosts and credential metadata describe provider integrations; they are
not an implicit network allowlist. Callers that need host restrictions must opt
in through :class:`HttpRequestPolicy`.
"""

from __future__ import annotations

from dataclasses import replace

from .body import FULLTEXT_MAX_RESPONSE_BYTES
from .transport import HttpRequestPolicy

ROUTE_RATE_LIMIT_RETRIES = 2
ROUTE_RATE_LIMIT_WAIT_SECONDS = 5.0


def provider_request_policy(
    provider: str,
    route_name: str,
    *,
    base: HttpRequestPolicy | None = None,
) -> HttpRequestPolicy:
    """Build a request policy without turning catalog data into authorization."""

    from ..provider_catalog import compile_route_execution_policy

    compiled = compile_route_execution_policy(provider, route_name)
    active = base or HttpRequestPolicy()
    if compiled.kind in {"html", "xml"} and active.max_response_bytes is None:
        active = replace(active, max_response_bytes=FULLTEXT_MAX_RESPONSE_BYTES)
    return replace(
        active,
        body_access_provider=(
            compiled.provider if compiled.kind in {"html", "xml", "pdf"} else None
        ),
        timeout_seconds=compiled.timeout_seconds,
        retry_on_rate_limit=True,
        rate_limit_retries=ROUTE_RATE_LIMIT_RETRIES,
        max_rate_limit_wait_seconds=ROUTE_RATE_LIMIT_WAIT_SECONDS,
        retry_on_transient=bool(compiled.transient_retries),
        transient_retries=compiled.transient_retries,
        minimum_interval_seconds=compiled.minimum_interval_seconds,
        cooldown_scope=(
            active.cooldown_scope or f"provider:{compiled.provider}:{compiled.route}"
        ),
    )


__all__ = ["provider_request_policy"]

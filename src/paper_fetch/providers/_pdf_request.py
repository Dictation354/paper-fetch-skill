"""PDF request."""

from __future__ import annotations

import math
import time
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from ..http import (
    DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
)
from ..provider_catalog import compile_route_execution_policy_for_kind
from ..runtime import RuntimeContext
from ._pdf_common import (
    PdfFetchFailure,
)


@dataclass(frozen=True)
class PdfRequestContext:
    """Shared deadline, identity, and runtime state for one PDF request."""

    timeout_seconds: int | float = DEFAULT_FULLTEXT_TIMEOUT_SECONDS
    expected_identity: Mapping[str, Any] | None = None
    runtime: RuntimeContext | None = None
    deadline_monotonic: float | None = None
    provider_name: str | None = None
    allowed_hosts: tuple[str, ...] | None = None
    browser_only: bool = False
    http_only: bool = False

    def with_deadline(self, deadline: float) -> PdfRequestContext:
        return replace(self, deadline_monotonic=deadline)

    @classmethod
    def for_http(
        cls,
        provider: str,
        *,
        runtime: RuntimeContext | None,
        expected_identity: Mapping[str, Any] | None,
        deadline_monotonic: float | None = None,
    ) -> PdfRequestContext:
        route = compile_route_execution_policy_for_kind(
            provider, "pdf", prefer_transport="http"
        )
        return cls(
            provider_name=route.provider,
            timeout_seconds=route.timeout_seconds,
            expected_identity=expected_identity,
            runtime=runtime,
            deadline_monotonic=deadline_monotonic,
        )


def _pdf_deadline(
    context: RuntimeContext | None, timeout_seconds: int | float
) -> float:
    timeout_value = max(0.0, float(timeout_seconds))
    return (
        context.initialize_deadline(timeout_value)
        if context is not None
        else time.monotonic() + timeout_value
    )


def _remaining_pdf_timeout_seconds(
    context: RuntimeContext | None, deadline: float, *, maximum: int | float
) -> int:
    if context is not None:
        context.raise_if_cancelled()
    remaining = max(0.0, deadline - time.monotonic())
    if context is not None:
        clock = (
            context.browser_remaining_seconds
            if context.browser_deadline_monotonic == deadline
            else context.remaining_seconds
        )
        remaining = min(remaining, clock(float(maximum)))
    else:
        remaining = min(remaining, max(0.0, float(maximum)))
    if remaining <= 0:
        raise PdfFetchFailure(
            "pdf_fallback_timeout",
            "PDF fallback request deadline was exhausted.",
            details={"remaining_ms": 0},
        )
    return max(1, int(math.ceil(remaining)))


def _pdf_timeout_failure(
    timeout_seconds: int | float,
    started_at: float,
    base_details: Mapping[str, Any] | None = None,
) -> PdfFetchFailure:
    return PdfFetchFailure(
        "pdf_fallback_timeout",
        "PDF fallback request deadline was exhausted.",
        details={
            **dict(base_details or {}),
            "timeout_budget_ms": int(timeout_seconds * 1000),
            "elapsed_ms": round((time.monotonic() - started_at) * 1000, 3),
            "remaining_ms": 0,
        },
    )

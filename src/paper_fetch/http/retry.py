"""Per-request HTTP retry budgets and decisions."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Literal, TypeAlias

from ..logging_utils import emit_structured_log
from .cache import redact_url_for_cache
from .errors import (
    RequestFailure,
    build_http_error_message,
    build_network_error_detail,
    classify_network_error,
    is_retryable_network_error,
)

RETRYABLE_METHODS = frozenset({"GET", "HEAD"})
DEFAULT_TRANSIENT_RETRIES = 2
DEFAULT_TRANSIENT_BACKOFF_BASE_SECONDS = 0.5
TRANSIENT_HTTP_STATUS_CODES = frozenset(range(500, 600))
logger = logging.getLogger("paper_fetch.http")

RetryDecisionKind: TypeAlias = Literal[
    "rate_limit",
    "transient_http",
    "transient_network",
]


@dataclass(frozen=True)
class RetryDecision:
    """Action returned when a failed attempt should be retried."""

    kind: RetryDecisionKind
    wait_seconds: float


@dataclass
class RetryState:
    """Mutable per-request retry budget decoupled from transport locks."""

    rate_limit_remaining: int
    transient_remaining: int
    transient_backoff_base_seconds: float
    max_rate_limit_wait_seconds: int
    body_access_provider: str | None = None
    transient_attempts_made: int = 0
    claim_rate_retry: Callable[[], bool] | None = None

    def _consume_transient(
        self, kind: Literal["transient_http", "transient_network"]
    ) -> RetryDecision:
        wait_seconds = self.transient_backoff_base_seconds * (
            2**self.transient_attempts_made
        )
        self.transient_remaining -= 1
        self.transient_attempts_made += 1
        return RetryDecision(kind=kind, wait_seconds=wait_seconds)

    def decide_network_error(
        self,
        *,
        method: str,
        request_url: str,
        exc: Exception,
        started_at: float,
        attempt: int,
        is_timeout: bool = False,
    ) -> RetryDecision:
        redacted_url = redact_url_for_cache(request_url)
        retryable = method.upper() in RETRYABLE_METHODS and (
            is_timeout or is_retryable_network_error(exc)
        )
        retry = retryable and self.transient_remaining > 0
        emit_structured_log(
            logger,
            logging.DEBUG,
            "http_request_retry" if retry else "http_request_failure",
            method=method.upper(),
            url=redacted_url,
            status=None,
            elapsed_ms=round((time.monotonic() - started_at) * 1000, 3),
            retry_after_seconds=None,
            attempt=attempt,
            **(
                {"reason": "timeout" if is_timeout else "pool_timeout"} if retry else {}
            ),
        )
        if retry:
            return self._consume_transient("transient_network")
        detail = str(exc) if is_timeout else build_network_error_detail(exc)
        raise RequestFailure(
            None,
            f"Network error for {redacted_url}: {detail}",
            url=redacted_url,
            error_category=classify_network_error(exc),
            retryable=retryable,
        ) from exc

    def decide_http_failure(
        self,
        *,
        method: str,
        request_url: str,
        error_url: str,
        status_code: int,
        body: bytes,
        headers_map: Mapping[str, str],
        started_at: float,
        attempt: int,
    ) -> RetryDecision:
        # Only article retrieval routes participate in the access boundary.
        # Asset/metadata failures and unscoped requests retain their retry policy.
        if self.body_access_provider is not None:
            from ..quality.access_boundary import (
                raise_for_api_entitlement,
                raise_for_paywall,
            )

            raise_for_api_entitlement(
                body,
                source_url=request_url,
                provider=self.body_access_provider,
                headers=headers_map,
            )
            raise_for_paywall(
                body,
                source_url=error_url or request_url,
                provider=self.body_access_provider,
            )

        retry_after_seconds = parse_retry_after_seconds(headers_map.get("retry-after"))
        rate_limit_wait_seconds = (
            retry_after_seconds
            if retry_after_seconds is not None
            else self.transient_backoff_base_seconds
        )
        redacted_error_url = redact_url_for_cache(error_url)
        retryable_method = method.upper() in RETRYABLE_METHODS
        if (
            status_code == 429
            and retryable_method
            and self.rate_limit_remaining > 0
            and rate_limit_wait_seconds <= self.max_rate_limit_wait_seconds
            and (self.claim_rate_retry is None or self.claim_rate_retry())
        ):
            self.rate_limit_remaining -= 1
            decision = RetryDecision(
                kind="rate_limit", wait_seconds=rate_limit_wait_seconds
            )
        elif (
            retryable_method
            and is_transient_http_status(status_code)
            and self.transient_remaining > 0
        ):
            decision = self._consume_transient("transient_http")
        else:
            decision = None

        emit_structured_log(
            logger,
            logging.DEBUG,
            "http_request_retry" if decision else "http_request_failure",
            method=method.upper(),
            url=redacted_error_url,
            status=status_code,
            elapsed_ms=round((time.monotonic() - started_at) * 1000, 3),
            retry_after_seconds=retry_after_seconds,
            attempt=attempt,
            **({"reason": decision.kind} if decision else {}),
        )
        if decision:
            return decision
        raise RequestFailure(
            status_code,
            build_http_error_message(
                status_code, request_url, retry_after_seconds=retry_after_seconds
            ),
            body=body,
            headers=headers_map,
            url=redacted_error_url,
            retry_after_seconds=retry_after_seconds,
            retryable=retryable_method
            and (status_code == 429 or is_transient_http_status(status_code)),
        )


def parse_retry_after_seconds(value: str | None) -> int | None:
    if not value:
        return None
    normalized = value.strip()
    if not normalized:
        return None
    try:
        return max(0, int(float(normalized)))
    except ValueError:
        pass
    try:
        parsed = parsedate_to_datetime(normalized)
    except (TypeError, ValueError, IndexError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    delta = (parsed - datetime.now(UTC)).total_seconds()
    return max(0, int(delta))


def is_transient_http_status(status_code: int | None) -> bool:
    return status_code in TRANSIENT_HTTP_STATUS_CODES


__all__ = [
    "DEFAULT_TRANSIENT_BACKOFF_BASE_SECONDS",
    "DEFAULT_TRANSIENT_RETRIES",
    "TRANSIENT_HTTP_STATUS_CODES",
    "RetryDecision",
    "RetryState",
    "is_transient_http_status",
    "parse_retry_after_seconds",
]

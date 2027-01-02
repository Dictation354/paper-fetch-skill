"""Shared asset retry and merge policy helpers."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from ..extraction.html.asset_fields import asset_key
from ..http import RequestErrorCategory
from ..utils import normalize_text

DEFAULT_RETRYABLE_ASSET_ERROR_CATEGORIES = frozenset(
    {
        RequestErrorCategory.NETWORK_ERROR.value,
        RequestErrorCategory.TIMEOUT.value,
        RequestErrorCategory.TLS_ERROR.value,
        RequestErrorCategory.DNS_ERROR.value,
        RequestErrorCategory.CONNECTION_RESET.value,
        RequestErrorCategory.CONNECTION_CLOSED.value,
    }
)
NETWORK_RETRYABLE_REASON_TOKENS = (
    "network error",
    "timeout",
    "timed out",
    "ssl",
    "eof",
    "connection reset",
    "connection aborted",
    "connection broken",
    "remote end closed",
    "temporary failure",
)


def is_retryable_asset_failure(
    failure: Mapping[str, Any],
) -> bool:
    if failure.get("status") is not None:
        return False
    error_category = normalize_text(str(failure.get("error_category") or "")).lower()
    if error_category:
        return error_category in DEFAULT_RETRYABLE_ASSET_ERROR_CATEGORIES
    reason = normalize_text(str(failure.get("reason") or "")).lower()
    if not reason or "unsupported asset url scheme" in reason:
        return False
    return any(token in reason for token in NETWORK_RETRYABLE_REASON_TOKENS)


def _merge_attempts(
    records: Sequence[Mapping[str, Any]],
    *,
    preserve_fields: bool,
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    positions: dict[tuple[str, str], int] = {}
    for record in records:
        key = asset_key(record)
        if key is None or key not in positions:
            if key is not None:
                positions[key] = len(merged)
            merged.append(dict(record))
        elif preserve_fields:
            merged[positions[key]].update(record)
        else:
            merged[positions[key]] = dict(record)
    return merged


def merge_asset_retry_results(
    previous: Sequence[Mapping[str, Any]],
    retry: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Keep the original declaration and overlay the successful transfer."""
    return _merge_attempts([*previous, *retry], preserve_fields=True)


def assets_for_network_retry(
    assets: Sequence[Mapping[str, Any]],
    failures: Sequence[Mapping[str, Any]],
    *,
    retryable: Callable[[Mapping[str, Any]], bool] = is_retryable_asset_failure,
) -> list[dict[str, Any]]:
    """Return each failed representation once, in source order."""
    pending = {key for f in failures if retryable(f) and (key := asset_key(f))}
    retry = []
    for asset in assets:
        if (key := asset_key(asset)) and key in pending:
            retry.append(dict(asset))
            pending.remove(key)
    return retry


def merge_asset_failures(
    previous_failures: Sequence[Mapping[str, Any]],
    retry_failures: Sequence[Mapping[str, Any]],
    *,
    retryable: Callable[[Mapping[str, Any]], bool] = is_retryable_asset_failure,
    retried_assets: Sequence[Mapping[str, Any]] = (),
) -> list[dict[str, Any]]:
    """A retry replaces its previous failure; unbound failures remain visible."""
    retried = {key for asset in retried_assets if (key := asset_key(asset))}
    retained = [
        failure
        for failure in previous_failures
        if asset_key(failure) not in retried or not retryable(failure)
    ]
    return _merge_attempts([*retained, *retry_failures], preserve_fields=False)

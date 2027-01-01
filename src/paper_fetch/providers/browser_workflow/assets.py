"""Asset helpers for provider browser workflows."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from ...extraction.html.asset_fields import asset_key
from ...extraction.html.assets import (
    browser_asset_recovery_allowed,
    extract_full_size_figure_image_url,
    html_asset_is_supplementary,
    looks_like_full_size_asset_url,
)
from ...utils import dedupe_normalized, normalize_text
from .._asset_retry import (
    assets_for_network_retry,
    is_retryable_asset_failure,
    merge_asset_failures,
    merge_asset_retry_results,
)


def _download_asset_retry_scope(asset: Mapping[str, Any]) -> str:
    return "supplementary" if html_asset_is_supplementary(asset) else "body"


_BROWSER_WORKFLOW_RETRYABLE_ASSET_REASON_TOKENS = (
    "aws_waf_challenge",
    "browser_context_error",
    "cloudflare_challenge",
    "file_fetch_error",
    "image_fetch_error",
    "image_fetch_timeout",
)


def _asset_failure_details(failure: Mapping[str, Any]) -> dict[str, Any]:
    diagnostic = failure.get("diagnostic")
    details = diagnostic if isinstance(diagnostic, Mapping) else {}
    status_value = failure.get("status", failure.get("status_code"))
    if status_value is None:
        status_value = details.get("status", details.get("status_code"))
    try:
        status = int(status_value) if status_value is not None else None
    except (TypeError, ValueError):
        status = None
    return {
        "status": status,
        **{
            key: normalize_text(str(failure.get(key) or details.get(key) or ""))
            for key in ("content_type", "reason", "error_category")
        },
    }


def _browser_workflow_retryable_asset_failure(failure: Mapping[str, Any]) -> bool:
    details = _asset_failure_details(failure)
    status = details["status"]
    if status in {404, 410, 429}:
        return False
    if browser_asset_recovery_allowed(**details):
        return True
    if is_retryable_asset_failure(failure):
        return True
    if status is not None and status not in {408, 425} and not 500 <= status < 600:
        return False
    reason = details["reason"].lower()
    return bool(
        reason
        and any(
            token in reason for token in _BROWSER_WORKFLOW_RETRYABLE_ASSET_REASON_TOKENS
        )
    )


def _assets_matching_download_failures(
    assets: list[dict[str, Any]],
    failures: Sequence[Mapping[str, Any]],
    *,
    retry_scope: str,
) -> list[dict[str, Any]]:
    return assets_for_network_retry(
        [
            asset
            for asset in assets
            if _download_asset_retry_scope(asset) == retry_scope
        ],
        [
            failure
            for failure in failures
            if _download_asset_retry_scope(failure) == retry_scope
        ],
        retryable=_browser_workflow_retryable_asset_failure,
    )


def _browser_workflow_image_download_candidates(
    _transport,
    *,
    asset: Mapping[str, Any],
    user_agent: str,
    figure_page_fetcher: Callable[[str], tuple[str, str] | None] | None = None,
    direct_original_first: bool = False,
    allow_figure_page: bool = True,
    allow_preview: bool = True,
) -> list[str]:
    del user_agent
    if asset.get("formula_urls"):
        return list(asset["formula_urls"])
    download_url = normalize_text(str(asset.get("download_url") or ""))
    direct_full_size_url = normalize_text(str(asset.get("full_size_url") or ""))
    primary_url = normalize_text(str(asset.get("url") or ""))
    preview_url = normalize_text(str(asset.get("preview_url") or "")) or primary_url
    candidates: list[str] = []

    if download_url:
        candidates.append(download_url)
    if direct_full_size_url:
        candidates.append(direct_full_size_url)

    discovered_full_size_url = _discover_browser_workflow_figure_original_url(
        asset,
        figure_page_fetcher=figure_page_fetcher if allow_figure_page else None,
        direct_original_first=direct_original_first,
    )
    if discovered_full_size_url:
        candidates.append(discovered_full_size_url)

    if primary_url and looks_like_full_size_asset_url(primary_url):
        candidates.append(primary_url)
    if allow_preview and preview_url:
        candidates.append(preview_url)

    return dedupe_normalized(candidates)


def _discover_browser_workflow_figure_original_url(
    asset: Mapping[str, Any],
    *,
    figure_page_fetcher: Callable[[str], tuple[str, str] | None] | None,
    direct_original_first: bool,
) -> str:
    """Discover one missing original while preserving direct-first semantics."""

    figure_page_url = normalize_text(str(asset.get("figure_page_url") or ""))
    if not figure_page_url or figure_page_fetcher is None:
        return ""
    download_url = normalize_text(str(asset.get("download_url") or ""))
    direct_full_size_url = normalize_text(str(asset.get("full_size_url") or ""))
    primary_url = normalize_text(str(asset.get("url") or ""))
    direct_original_available = bool(
        download_url
        or direct_full_size_url
        or (primary_url and looks_like_full_size_asset_url(primary_url))
    )
    figure_page_needed = (
        not direct_original_available
        if direct_original_first
        else not direct_full_size_url
    )
    if not figure_page_needed:
        return ""
    try:
        page_result = figure_page_fetcher(figure_page_url)
    except Exception:
        page_result = None
    if page_result is None:
        return ""
    page_html, page_url = page_result
    return normalize_text(
        extract_full_size_figure_image_url(page_html, page_url, asset=asset)
    )


def _discover_browser_workflow_figure_originals(
    assets: list[dict[str, Any]],
    *,
    figure_page_fetcher: Callable[[str], tuple[str, str] | None] | None,
) -> list[dict[str, Any]]:
    """Resolve missing figure originals serially before parallel direct downloads."""

    resolved_assets: list[dict[str, Any]] = []
    for raw_asset in assets:
        asset = dict(raw_asset)
        discovered_url = _discover_browser_workflow_figure_original_url(
            asset,
            figure_page_fetcher=figure_page_fetcher,
            direct_original_first=True,
        )
        if discovered_url and discovered_url != asset.get("url"):
            asset["full_size_url"] = discovered_url
        resolved_assets.append(asset)
    return resolved_assets


def _merge_download_attempt_results(
    initial: Mapping[str, Any],
    retry: Mapping[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    merged_downloads = merge_asset_retry_results(
        list(initial.get("assets") or []),
        list(retry.get("assets") or []),
    )
    failure_candidates = merge_asset_failures(
        list(initial.get("asset_failures") or []),
        list(retry.get("asset_failures") or []),
    )
    downloaded = {key for asset in merged_downloads if (key := asset_key(asset))}
    unresolved_failures = [
        failure
        for failure in failure_candidates
        if asset_key(failure) not in downloaded
    ]
    return {
        "assets": merged_downloads,
        "asset_failures": unresolved_failures,
    }

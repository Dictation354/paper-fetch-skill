"""HTML asset download orchestration and two-stage HTTP/browser scheduling."""

from __future__ import annotations

import contextlib
import urllib.parse
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import uuid4

from ....asset_budget import AssetBudget, current_asset_budget
from ....http import HttpTransport
from ....models.schema import AssetProfile
from ....provider_catalog import (
    compile_route_execution_policy,
    compile_route_execution_policy_for_kind,
    effective_route_asset_scope,
)
from ....reason_codes import ASSET_CANCELLED, ASSET_FILE_LIMIT_EXCEEDED
from ....utils import empty_asset_results, normalize_text, sanitize_filename
from ._kind import (
    FIGURE_KIND,
    SUPPLEMENTARY_KIND,
    AssetDownloadKind,
)
from .candidates import AssetDownloadOptions as AssetDownloadOptions
from .candidates import AssetResolutionOptions as AssetResolutionOptions
from .candidates import BrowserRecoveryFilter as BrowserRecoveryFilter
from .candidates import (
    _active_path_converter,
)
from .candidates import _converted_figure_response as _converted_figure_response
from .candidates import _next_candidate_round as _next_candidate_round
from .candidates import _resolve_candidate_loop as _resolve_candidate_loop
from .candidates import resolve_asset_download as resolve_asset_download
from .conversion import (
    save_asset_resolution,
)
from .deferred import (
    _resume_deferred_browser_resolution,
)
from .dom import (
    _CLOUDFLARE_CHALLENGE_TOKENS,
    SUPPLEMENTARY_BLOCKING_BODY_TOKENS,
    SUPPLEMENTARY_BLOCKING_TITLE_TOKENS,
)
from .download_results import _DeferredCandidatePause as _DeferredCandidatePause
from .download_results import (
    _finalize_circuit_route_diagnostics as _finalize_circuit_route_diagnostics,
)
from .download_results import _finish_candidate_loop as _finish_candidate_loop
from .figures import figure_download_candidates
from .identity import (
    concrete_image_file,
    html_asset_identity_key,
    html_asset_is_supplementary,
)
from .recovery import (
    AssetFetchPolicy,
    FileDocumentFetcher,
    ImageDocumentFetcher,
    browser_asset_recovery_allowed,
    requires_caller_thread,
)
from .state import (
    AssetHostRecoveryCircuit,
    empty_asset_timing,
    resolve_and_collect_downloads_as_completed,
)
from .streaming import (
    AssetRequestContext,
)


def _asset_items_for_kind(
    kind: AssetDownloadKind,
    assets: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    items = [dict(asset) for asset in assets]
    if kind.name == "supplementary":
        return [asset for asset in items if html_asset_is_supplementary(asset)]
    return items


def asset_work_key(kind: AssetDownloadKind, asset: Mapping[str, Any]) -> str:
    """Stable logical-file admission key, shared with bounded provider schedulers."""

    return "|".join(
        (
            kind.name,
            normalize_text(str(asset.get("source_ref") or "")),
            normalize_text(
                str(
                    asset.get("original_url")
                    or asset.get("url")
                    or asset.get("link")
                    or asset.get("filename_hint")
                    or ""
                )
            ),
            normalize_text(str(asset.get("heading") or "")),
        )
    )


def _asset_route(active_options: AssetDownloadOptions):
    provider_name = active_options.provider_name
    asset_execution_policy = None
    if provider_name:
        with contextlib.suppress(ValueError):
            asset_execution_policy = (
                compile_route_execution_policy(provider_name, active_options.route_name)
                if active_options.route_name
                else compile_route_execution_policy_for_kind(provider_name, "assets")
            )
    asset_route_name = (
        asset_execution_policy.route if asset_execution_policy is not None else None
    )

    route_concurrency_cap = active_options.route_concurrency_cap
    if route_concurrency_cap is None and asset_execution_policy is not None:
        route_concurrency_cap = asset_execution_policy.asset_concurrency_cap
    return asset_route_name, route_concurrency_cap


def _admit_assets(
    kind: AssetDownloadKind,
    asset_items: list[dict[str, Any]],
    active_budget: AssetBudget,
):
    work_keys = [asset_work_key(kind, asset) for asset in asset_items]
    admitted = active_budget.admit_work(work_keys)
    rejected_failures = [
        {
            **kind.failure_template(
                asset,
                normalize_text(
                    str(asset.get("original_url") or asset.get("url") or "")
                ),
                reason=ASSET_FILE_LIMIT_EXCEEDED,
            ),
            "max_files": active_budget.max_files,
            "asset_timing": empty_asset_timing(status="failed"),
        }
        for asset, is_admitted in zip(asset_items, admitted, strict=True)
        if not is_admitted
    ]
    admitted_pairs = [
        (asset, work_key)
        for asset, work_key, is_admitted in zip(
            asset_items, work_keys, admitted, strict=True
        )
        if is_admitted
    ]
    return admitted_pairs, rejected_failures


def _resolution_options(
    kind: AssetDownloadKind,
    transport: HttpTransport,
    active_options: AssetDownloadOptions,
    *,
    article_id: str,
    asset_dir: Path,
    user_agent: str,
    active_budget: AssetBudget,
    asset_route_name: str | None,
) -> tuple[AssetResolutionOptions, bool]:
    figure_page_fetcher = (
        None
        if active_options.fetch_policy == "browser_only"
        else active_options.figure_page_fetcher
    )
    provider_name = active_options.provider_name
    runtime_context = active_options.runtime_context
    browser_cookies = tuple(
        dict(cookie)
        for cookie in (
            (active_options.browser_context_seed or {}).get("browser_cookies") or []
        )
        if isinstance(cookie, Mapping)
    )
    normalized_allowed_hosts = tuple(active_options.allowed_hosts or ()) or None
    active_document_fetcher = active_options.document_fetcher
    if active_document_fetcher is None:
        active_document_fetcher = (
            active_options.image_document_fetcher
            if kind.file_document_fetcher_kind == "image"
            else active_options.file_document_fetcher
        )
    caller_thread_browser = requires_caller_thread(active_document_fetcher) or (
        active_options.batch_browser_recovery and active_document_fetcher is not None
    )
    two_stage_caller_thread_recovery = (
        caller_thread_browser and active_options.fetch_policy == "direct_then_browser"
    )

    active_host_recovery_circuit = active_options.host_recovery_circuit
    if (
        not active_options.batch_browser_recovery
        and active_host_recovery_circuit is None
        and active_document_fetcher is not None
    ):
        cache_key = (
            "asset_download",
            "host_recovery",
            normalize_text(str(provider_name or "")),
            normalize_text(article_id),
        )
        get_or_set_session_cache = getattr(
            runtime_context, "get_or_set_session_cache", None
        )
        if callable(get_or_set_session_cache):
            active_host_recovery_circuit = get_or_set_session_cache(
                cache_key,
                AssetHostRecoveryCircuit,
                copy_value=False,
            )
        else:
            active_host_recovery_circuit = AssetHostRecoveryCircuit()

    active_candidate_builder = (
        active_options.candidate_builder or figure_download_candidates
    )

    def candidate_url_resolver(asset: Mapping[str, Any]) -> list[str]:
        if kind.name != "figure":
            candidates = kind.candidate_url_resolver(asset)
            if (
                active_options.fetch_policy == "browser_only"
                and kind.name == "supplementary"
            ):
                # Aliases identify one control. Its two browser attempts exhaust
                # this attachment, including when only its source page is known.
                source = asset.get("source_page_url") or asset.get("referer_url")
                for url in candidates:
                    if urllib.parse.urlsplit(url).scheme in {"http", "https"}:
                        return [url]
                if source and asset.get("filename_hint"):
                    return [str(source)]
            return candidates
        if active_options.fetch_policy == "browser_only":
            asset = {
                key: value for key, value in asset.items() if key != "figure_page_url"
            }
        return active_candidate_builder(
            transport,
            asset=asset,
            user_agent=user_agent,
            figure_page_fetcher=figure_page_fetcher,
        )

    def fallback_candidate_url_resolver(asset: Mapping[str, Any]) -> list[str]:
        builder = active_options.fallback_candidate_builder
        return (
            builder(
                transport,
                asset=asset,
                user_agent=user_agent,
                figure_page_fetcher=figure_page_fetcher,
            )
            if builder is not None
            else []
        )

    request_context = AssetRequestContext(
        headers=active_options.headers,
        candidate_headers_filter=active_options.candidate_headers_filter,
        sensitive_headers=active_options.sensitive_headers,
        user_agent=user_agent,
        browser_context_seed=active_options.browser_context_seed,
        browser_cookies=browser_cookies,
        fetch_policy=active_options.fetch_policy,
        asset_budget=active_budget,
        staging_dir=asset_dir,
        allowed_hosts=normalized_allowed_hosts,
        provider_name=provider_name,
        route_name=asset_route_name,
        path_converter=_active_path_converter,
        range_downloads=active_options.range_downloads,
        transfer_report=runtime_context.report_progress
        if runtime_context is not None
        and active_options.transfer_diagnostics is not None
        else None,
        transfer_diagnostics=active_options.transfer_diagnostics,
    )
    resolution_options = AssetResolutionOptions(
        transport=transport,
        request=request_context,
        document_fetcher=active_document_fetcher,
        candidate_url_resolver=candidate_url_resolver,
        fallback_candidate_url_resolver=(
            fallback_candidate_url_resolver
            if kind.name == "figure"
            and active_options.fallback_candidate_builder is not None
            else None
        ),
        host_recovery_circuit=active_host_recovery_circuit,
        defer_browser_to_caller_thread=two_stage_caller_thread_recovery,
        browser_recovery_filter=active_options.browser_recovery_filter,
    )
    return resolution_options, caller_thread_browser


def _group_assets(
    kind: AssetDownloadKind, asset_items: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[list[int]]]:
    # Several source objects can point directly at one concrete file. Viewer
    # pages and attachment controls can resolve differently for each object.
    representatives: list[dict[str, Any]] = []
    source_indices: list[list[int]] = []
    file_indices: dict[tuple[str, str], int] = {}
    objects = [(item.get("kind"), item.get("anchor_key")) for item in asset_items]
    can_share_files = (
        kind.name == "figure"
        and all(key for _, key in objects)
        and len(set(objects)) == len(objects)
    )
    for i, asset in enumerate(asset_items):
        index = None
        if can_share_files and (file_key := concrete_image_file(asset)):
            index = file_indices.setdefault(file_key, len(representatives))
        if index is None or index == len(representatives):
            index = len(representatives)
            representatives.append(asset)
            source_indices.append([])
        source_indices[index].append(i)

    return representatives, source_indices


def _restore_group_results(
    collected: dict[str, list[dict[str, Any]]],
    asset_items: list[dict[str, Any]],
    representatives: list[dict[str, Any]],
    source_indices: list[list[int]],
) -> None:
    for field in ("assets", "asset_failures"):
        by_object = {
            (r.get("kind"), r.get("anchor_key")): r
            for r in collected[field]
            if r.get("anchor_key")
        }
        by_index: dict[int, dict[str, Any]] = {}
        for representative, indices in zip(
            representatives, source_indices, strict=True
        ):
            record = by_object.get(
                (representative.get("kind"), representative.get("anchor_key"))
            )
            if record is None:
                continue
            for i in indices:
                copy = dict(record)
                for key in (
                    "asset_id",
                    "anchor_key",
                    "heading",
                    "caption",
                    "section",
                    "dom_id",
                    "image_id",
                    "asset_order",
                    "source_order",
                    "source_href",
                ):
                    if key in asset_items[i]:
                        copy[key] = asset_items[i][key]
                    elif key in representative:
                        copy.pop(key, None)
                by_index[i] = copy
        collected[field] = [by_index[i] for i in sorted(by_index)]


def _asset_reporter(kind, article_id, asset_items, admitted_work_keys, runtime_context):
    # Each discovery/download pass has its own scope; source retries do not
    # accumulate totals from a previous pass. Identity is independent of attempts.
    scope = f"{article_id}:{kind.name}:{uuid4()}"
    identities = [
        asset.get("anchor_key")
        or html_asset_identity_key(asset)
        or admitted_work_keys[index]
        for index, asset in enumerate(asset_items)
    ]
    categories = [
        value
        if (value := str(asset.get("kind") or kind.name))
        in {"figure", "formula", "table", "supplementary"}
        else kind.name
        for asset in asset_items
    ]
    finished: dict[str, bool] = {}

    def report_assets(index: int | None = None, succeeded: bool = False) -> None:
        if index is not None:
            finished[identities[index]] = succeeded
        if runtime_context is None:
            return
        counts = []
        for category in dict.fromkeys(categories):
            keys = {
                key
                for key, group in zip(identities, categories, strict=True)
                if group == category
            }
            counts.append(
                {
                    "kind": category,
                    "total": len(keys),
                    "completed": len(keys & finished.keys()),
                    "failed": sum(not finished[key] for key in keys & finished.keys()),
                }
            )
        runtime_context.report_progress("assets", scope=scope, counts=counts)

    if runtime_context is not None:
        runtime_context.raise_if_cancelled()
        runtime_context.report_progress("stage", stage="assets")
    report_assets()
    return report_assets


def download_assets(
    kind: AssetDownloadKind,
    transport: HttpTransport,
    *,
    article_id: str,
    assets: Sequence[Mapping[str, Any]],
    output_dir: Path | None,
    user_agent: str,
    asset_profile: AssetProfile | None = "all",
    options: AssetDownloadOptions | None = None,
) -> dict[str, list[dict[str, Any]]]:
    if output_dir is None or not assets:
        return empty_asset_results()
    active_options = options or AssetDownloadOptions()
    provider_name = active_options.provider_name
    runtime_context = active_options.runtime_context

    asset_route_name, route_concurrency_cap = _asset_route(active_options)
    active_asset_profile = effective_route_asset_scope(
        asset_profile,
        provider_name=provider_name,
        route_name=asset_route_name,
    )
    if kind.name == "figure" and active_asset_profile == "none":
        return empty_asset_results()
    if kind.name == "supplementary" and active_asset_profile != "all":
        return empty_asset_results()

    asset_items = _asset_items_for_kind(kind, assets)
    if not asset_items:
        return empty_asset_results()

    asset_dir = output_dir / f"{sanitize_filename(article_id)}_assets"
    asset_dir.mkdir(parents=True, exist_ok=True)
    restored = []
    if kind.name == "figure" and runtime_context is not None and provider_name:
        reuse = runtime_context.get_session_cache(("image-reuse",), copy_value=False)
        if reuse is not None:
            asset_items, restored = reuse.select(
                provider_name,
                article_id,
                asset_items,
                asset_dir,
                runtime_context.artifact_store,
            )
            if not asset_items:
                return {"assets": restored, "asset_failures": []}
    runtime_budget = (
        getattr(runtime_context, "asset_budget", None)
        if runtime_context is not None
        else None
    )
    active_budget = (
        active_options.asset_budget
        or runtime_budget
        or current_asset_budget()
        or AssetBudget(route_concurrency_cap=route_concurrency_cap)
    )
    artifact_store = active_options.artifact_store
    if artifact_store is None and runtime_context is not None:
        artifact_store = getattr(runtime_context, "artifact_store", None)

    admitted_pairs, rejected_failures = _admit_assets(kind, asset_items, active_budget)
    if not admitted_pairs:
        return {"assets": restored, "asset_failures": rejected_failures}
    asset_items = [pair[0] for pair in admitted_pairs]
    admitted_work_keys = [pair[1] for pair in admitted_pairs]

    used_names_by_dir: dict[Path, set[str]] = {}
    resolution_options, caller_thread_browser = _resolution_options(
        kind,
        transport,
        active_options,
        article_id=article_id,
        asset_dir=asset_dir,
        user_agent=user_agent,
        active_budget=active_budget,
        asset_route_name=asset_route_name,
    )
    two_stage_caller_thread_recovery = resolution_options.defer_browser_to_caller_thread
    report_assets = _asset_reporter(
        kind, article_id, asset_items, admitted_work_keys, runtime_context
    )
    effective_concurrency = (
        1
        if caller_thread_browser and not two_stage_caller_thread_recovery
        else active_options.asset_download_concurrency
    )

    representatives, source_indices = _group_assets(kind, asset_items)

    def report_group(index, succeeded):
        if active_options.range_downloads is not None:
            active_options.range_downloads.file_finished()
        for source_index in source_indices[index]:
            report_assets(source_index, succeeded)

    if (
        active_options.batch_browser_recovery
        and active_options.fetch_policy != "browser_only"
        and active_options.figure_page_fetcher is not None
    ):
        candidate_url_resolver = resolution_options.candidate_url_resolver
        assert candidate_url_resolver is not None
        # Figure-page navigation belongs to the browser owner. Resolve only
        # these candidates here; direct image transfers still run in the pool.
        page_candidates = {
            id(asset): candidate_url_resolver(asset)
            for asset in representatives
            if asset.get("figure_page_url")
        }
        resolution_options = replace(
            resolution_options,
            candidate_url_resolver=lambda asset: (
                page_candidates[id(asset)]
                if id(asset) in page_candidates
                else candidate_url_resolver(asset)
            ),
        )
    collected = resolve_and_collect_downloads_as_completed(
        representatives,
        completion_callback=report_group,
        resolver=lambda asset: resolve_asset_download(
            kind,
            asset,
            options=resolution_options,
        ),
        caller_thread_resolver=(
            (
                lambda deferred_res: _resume_deferred_browser_resolution(
                    kind,
                    deferred_res,
                    options=resolution_options,
                )
            )
            if two_stage_caller_thread_recovery
            else None
        ),
        asset_download_concurrency=effective_concurrency,
        during_workers=(
            active_options.during_direct_workers
            if not caller_thread_browser or two_stage_caller_thread_recovery
            else None
        ),
        force_worker_thread=(
            kind.name == "figure"
            and resolution_options.document_fetcher is not None
            and (not caller_thread_browser or active_options.batch_browser_recovery)
        ),
        saver=lambda resolved: save_asset_resolution(
            kind,
            resolved,
            asset_dir=asset_dir,
            used_names_by_dir=used_names_by_dir,
            artifact_store=artifact_store,
        ),
        asset_budget=active_budget,
        route_concurrency_cap=route_concurrency_cap,
        terminal_failure_factory=lambda asset, diagnostic: {
            **kind.failure_template(
                asset,
                normalize_text(
                    str(asset.get("original_url") or asset.get("url") or "")
                ),
                reason=normalize_text(str(diagnostic.get("reason") or ""))
                or ASSET_CANCELLED,
            ),
            **dict(diagnostic),
        },
    )
    if len(representatives) < len(asset_items):
        _restore_group_results(collected, asset_items, representatives, source_indices)
    collected["assets"].extend(restored)
    collected["asset_failures"].extend(rejected_failures)
    return collected


__all__ = [
    "FIGURE_KIND",
    "SUPPLEMENTARY_BLOCKING_BODY_TOKENS",
    "SUPPLEMENTARY_BLOCKING_TITLE_TOKENS",
    "SUPPLEMENTARY_KIND",
    "_CLOUDFLARE_CHALLENGE_TOKENS",
    "AssetDownloadOptions",
    "AssetFetchPolicy",
    "AssetResolutionOptions",
    "FileDocumentFetcher",
    "ImageDocumentFetcher",
    "asset_work_key",
    "browser_asset_recovery_allowed",
    "download_assets",
    "resolve_asset_download",
    "save_asset_resolution",
]

"""Browser workflow asset download planning and retry helpers."""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass, replace
from functools import cached_property, partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...asset_budget import AssetBudget, current_asset_budget
from ...config import DEFAULT_ASSET_DOWNLOAD_CONCURRENCY
from ...extraction.html.assets import (
    FIGURE_KIND,
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    browser_asset_recovery_allowed,
    split_body_and_supplementary_assets,
)
from ...http import RequestCancelledError
from ...models.schema import AssetProfile
from ...provider_catalog import compile_route_execution_policy_for_kind
from ...utils import (
    combine_asset_results,
    dedupe_normalized,
    empty_asset_results,
    normalize_text,
)
from .._asset_retry import matches_asset_failure
from .._registry import BrowserAssetPolicy, browser_asset_policy
from ..browser_runtime.seed import merge_browser_context_seeds
from ..browser_runtime.types import (
    BrowserHtmlFetchOptions,
    BrowserHtmlReadiness,
    BrowserRuntimeConfig,
    BrowserRuntimeFailure,
)
from .assets import (
    BROWSER_WORKFLOW_ASSET_RETRY_POLICY,
    _asset_failure_details,
    _assets_matching_download_failures,
    _browser_workflow_image_download_candidates,
    _cached_browser_workflow_assets,
    _discover_browser_workflow_figure_originals,
    _merge_download_attempt_results,
)
from .fetchers import (
    BrowserDocumentFetcherOptions,
    _MemoizedFigurePageFetcher,
    _MemoizedImageDocumentFetcher,
)
from .shared import BrowserWorkflowDeps

if TYPE_CHECKING:
    from ...runtime import RuntimeContext
    from .client import BrowserWorkflowClient


@dataclass(frozen=True)
class BrowserAssetDownloadPlan:
    article_id: str
    output_dir: Path
    asset_profile: AssetProfile
    body_assets: list[dict[str, Any]]
    supplementary_assets: list[dict[str, Any]]
    candidate_builder: Any | None = None


@dataclass(frozen=True)
class BrowserAssetRecoveryContext:
    runtime: BrowserRuntimeConfig | None
    transport: Any
    provider: str
    user_agent: str
    browser_context_seed: Mapping[str, Any]
    active_seed_urls: list[str]
    runtime_context: RuntimeContext | None = None
    concurrency: int = DEFAULT_ASSET_DOWNLOAD_CONCURRENCY
    image_fetcher_factory: Callable[..., Any] | None = None

    @cached_property
    def policy(self) -> BrowserAssetPolicy:
        return browser_asset_policy(self.provider)

    @cached_property
    def body_retry(self):
        policy = self.policy.retry_for("body", BROWSER_WORKFLOW_ASSET_RETRY_POLICY)
        assert policy is not None
        return policy


def plan_browser_asset_download(
    *,
    article_id: str,
    output_dir: Path,
    html_text: str,
    source_url: str,
    client: BrowserWorkflowClient,
    context: RuntimeContext,
    asset_profile: AssetProfile,
    assets: Sequence[Mapping[str, Any]] | None = None,
) -> BrowserAssetDownloadPlan:
    if assets is None:
        assets = _cached_browser_workflow_assets(
            client, html_text, source_url, asset_profile=asset_profile, context=context
        )
    body_assets, supplementary_assets = split_body_and_supplementary_assets(assets)
    policy = browser_asset_policy(client.name)
    candidate_builder = (
        partial(
            _browser_workflow_image_download_candidates,
            direct_original_first=True,
        )
        if policy.preload_figure_selector
        else None
    )
    return BrowserAssetDownloadPlan(
        article_id=normalize_text(str(article_id or "")),
        output_dir=Path(output_dir),
        asset_profile=asset_profile,
        body_assets=body_assets,
        supplementary_assets=supplementary_assets,
        candidate_builder=candidate_builder,
    )


def retry_failed_browser_assets(
    plan: BrowserAssetDownloadPlan,
    previous: dict[str, list[dict[str, Any]]],
    recovery: BrowserAssetRecoveryContext,
    *,
    deps: BrowserWorkflowDeps,
) -> dict[str, list[dict[str, Any]]]:
    _raise_if_cancelled(recovery.runtime_context)
    if recovery.runtime is None:
        return previous
    policy = recovery.policy
    failed_body_assets = _assets_matching_download_failures(
        plan.body_assets,
        previous["asset_failures"],
        retry_scope="body",
        policy=recovery.body_retry,
    )
    failed_supplementary_assets = []
    if supplementary_policy := policy.retry_for(
        "supplementary", BROWSER_WORKFLOW_ASSET_RETRY_POLICY
    ):
        failed_supplementary_assets = _assets_matching_download_failures(
            plan.supplementary_assets,
            [
                failure
                for failure in previous["asset_failures"]
                if not any(
                    attempt.get("stage") == "page_click"
                    for attempt in failure.get("recovery_attempts") or ()
                )
            ],
            retry_scope="supplementary",
            policy=supplementary_policy,
        )
    if not failed_body_assets and not failed_supplementary_assets:
        return previous

    _raise_if_cancelled(recovery.runtime_context)
    refreshed_seed = deps.warm_browser_context(
        _seed_urls_for(recovery, recovery.browser_context_seed),
        publisher=recovery.provider,
        config=recovery.runtime,
        browser_context_seed=recovery.browser_context_seed,
        runtime_context=recovery.runtime_context,
    )
    if not refreshed_seed.accepted or not refreshed_seed.changed:
        return previous
    retry_result = run_browser_asset_download_attempt(
        replace(
            plan,
            body_assets=failed_body_assets,
            supplementary_assets=failed_supplementary_assets,
        ),
        replace(
            recovery,
            browser_context_seed=merge_browser_context_seeds(
                recovery.browser_context_seed,
                refreshed_seed.seed,
            ),
        ),
        deps=deps,
    )
    return _merge_download_attempt_results(
        previous, retry_result, policy=recovery.body_retry
    )


def download_browser_backed_related_assets(
    plan: BrowserAssetDownloadPlan,
    recovery: BrowserAssetRecoveryContext,
    *,
    deps: BrowserWorkflowDeps,
) -> dict[str, list[dict[str, Any]]]:
    """Run one bounded browser-aware asset attempt and one optional seed refresh."""

    result = run_browser_asset_download_attempt(plan, recovery, deps=deps)
    if result["asset_failures"]:
        result = retry_failed_browser_assets(plan, result, recovery, deps=deps)
    key = recovery.body_retry.key_fn
    source_order: dict[tuple[Any, ...], int] = {}
    for index, asset in enumerate([*plan.body_assets, *plan.supplementary_assets]):
        source_order.setdefault(key(asset), index)

    def position(asset: Mapping[str, Any]) -> int:
        return source_order.get(
            key(asset), len(plan.body_assets) + len(plan.supplementary_assets)
        )

    result["assets"].sort(key=position)
    result["asset_failures"].sort(key=position)
    return result


def _tier_candidate_builder(
    base_builder: Any, *, preview: bool
) -> Callable[..., list[str]]:
    def build(*args: Any, **kwargs: Any) -> list[str]:
        asset = kwargs.get("asset")
        candidates = list(base_builder(*args, **kwargs))
        if not isinstance(asset, Mapping):
            return candidates
        preview_url = normalize_text(
            str(asset.get("preview_url") or asset.get("url") or "")
        )
        full_size_url = normalize_text(
            str(
                asset.get("download_url")
                or asset.get("full_size_url")
                or asset.get("original_url")
                or ""
            )
        )
        if (
            not preview_url
            or preview_url == full_size_url
            or candidates == [preview_url]
        ):
            return [] if preview else candidates
        if preview:
            return [candidate for candidate in candidates if candidate == preview_url]
        full_candidates = [
            candidate for candidate in candidates if candidate != preview_url
        ]
        return full_candidates or candidates

    return build


def _attempt_from_failure(
    stage: str,
    failure: Mapping[str, Any],
    *,
    browser_backend: str = "",
) -> dict[str, Any]:
    return {
        key: value
        for key, value in {
            "stage": stage,
            "browser_backend": browser_backend or None,
            **_asset_failure_details(failure),
        }.items()
        if value not in (None, "")
    }


def record_preview_attempt(
    outcome: dict[str, Any],
    attempts: list[dict[str, Any]],
    *,
    recovered: bool,
    browser_backend: str,
    provider: str | None = None,
) -> None:
    attempts.extend(outcome.get("recovery_attempts") or [])
    if recovered:
        final_fetcher = normalize_text(
            str(outcome.get("final_fetcher") or browser_backend or "selected_browser")
        )
        attempts.append(
            {
                key: value
                for key, value in {
                    "stage": "preview_fallback",
                    "provider": provider,
                    "browser_backend": browser_backend or None,
                    "content_type": outcome.get("content_type"),
                    "reason": "recovered",
                    "final_fetcher": final_fetcher,
                }.items()
                if value not in (None, "")
            }
        )
    else:
        attempts.append(
            _attempt_from_failure(
                "preview_fallback", outcome, browser_backend=browser_backend
            )
        )
    outcome["recovery_attempts"] = attempts


def _build_attempt_figure_page_fetcher(
    recovery: BrowserAssetRecoveryContext,
    deps: BrowserWorkflowDeps,
    attempt_seed: dict[str, Any],
    attempt_seed_lock: threading.Lock,
) -> Callable[[str], tuple[str, str] | None]:
    wait_for_selector = recovery.policy.preload_figure_selector

    def fetch(figure_page_url: str) -> tuple[str, str] | None:
        if recovery.runtime is None:
            return None
        try:
            html_result = deps.fetch_html_with_browser(
                [figure_page_url],
                publisher=recovery.provider,
                config=recovery.runtime,
                readiness=BrowserHtmlReadiness(
                    wait_for_article_body=False,
                    selector=wait_for_selector,
                ),
                wait_seconds=2,
                runtime_context=recovery.runtime_context,
                options=BrowserHtmlFetchOptions(
                    reuse_runtime_page=bool(wait_for_selector)
                ),
            )
        except BrowserRuntimeFailure:
            return None
        with attempt_seed_lock:
            attempt_seed.update(
                merge_browser_context_seeds(
                    attempt_seed, html_result.browser_context_seed
                )
            )
        context = recovery.runtime_context
        if context and context.retain_source_snapshot:
            context.viewer_pages[figure_page_url] = (
                html_result.final_url,
                html_result.html,
            )
        return html_result.html, html_result.final_url

    return _MemoizedFigurePageFetcher(fetch)


def _seeded_asset_headers(
    recovery: BrowserAssetRecoveryContext,
    seed_snapshot: Mapping[str, Any],
) -> dict[str, str]:
    seed_urls = _seed_urls_for(recovery, seed_snapshot)
    referer = normalize_text(str(seed_snapshot.get("browser_final_url") or ""))
    if not referer and seed_urls:
        referer = seed_urls[-1]
    return {"Referer": referer} if referer else {}


def _seeded_asset_user_agent(
    recovery: BrowserAssetRecoveryContext,
    seed_snapshot: Mapping[str, Any],
) -> str:
    if recovery.runtime is not None:
        return normalize_text(
            str(seed_snapshot.get("browser_user_agent") or "")
        ) or normalize_text(recovery.user_agent)
    return recovery.user_agent


def _download_body_assets(
    plan: BrowserAssetDownloadPlan,
    recovery: BrowserAssetRecoveryContext,
    *,
    attempt_seed_snapshot: Callable[[], dict[str, Any]],
    figure_page_fetcher: Callable[[str], tuple[str, str] | None] | None,
    document_fetcher: Any,
    options: AssetDownloadOptions,
    deps: BrowserWorkflowDeps,
) -> Mapping[str, Any]:
    _raise_if_cancelled(recovery.runtime_context)
    if not plan.body_assets:
        return empty_asset_results()

    policy = recovery.policy
    body_assets = plan.body_assets
    active_figure_page_fetcher = figure_page_fetcher
    if recovery.runtime is not None and policy.preload_figure_selector:
        # Resolve missing originals on the owning thread before launching the
        # concurrent HTTP worker pool.
        body_assets = _discover_browser_workflow_figure_originals(
            body_assets,
            figure_page_fetcher=figure_page_fetcher,
        )
        active_figure_page_fetcher = None

    seed_snapshot = attempt_seed_snapshot()
    base_candidate_builder = (
        plan.candidate_builder or _browser_workflow_image_download_candidates
    )
    if not policy.figure_page_discovery or not policy.preview_fallback:
        base_candidate_builder = partial(
            base_candidate_builder,
            allow_figure_page=policy.figure_page_discovery,
            allow_preview=policy.preview_fallback,
        )

    download = partial(
        deps.download_assets,
        FIGURE_KIND,
        recovery.transport,
        article_id=plan.article_id,
        output_dir=plan.output_dir,
        user_agent=_seeded_asset_user_agent(recovery, seed_snapshot),
        asset_profile=plan.asset_profile,
    )
    options = replace(
        options,
        headers=_seeded_asset_headers(recovery, seed_snapshot),
        browser_context_seed=seed_snapshot,
        figure_page_fetcher=active_figure_page_fetcher,
        document_fetcher=document_fetcher,
        batch_browser_recovery=True,
    )
    full_candidate_builder = (
        _tier_candidate_builder(base_candidate_builder, preview=False)
        if policy.annotate_preview
        else base_candidate_builder
    )
    merged_result = download(
        assets=body_assets,
        options=replace(
            options,
            candidate_builder=full_candidate_builder,
        ),
    )
    if policy.annotate_preview is None:
        return merged_result
    for saved in merged_result["assets"]:
        if saved.get("download_tier") == "preview":
            policy.annotate_preview(
                saved, None, recovered=True, browser_attempted=False
            )
    if not policy.preview_fallback:
        return merged_result
    full_failures = merged_result["asset_failures"]
    if not full_failures:
        return merged_result
    retry_policy = recovery.body_retry

    def original_failure(asset):
        return next(
            (
                failure
                for failure in full_failures
                if matches_asset_failure(asset, failure, policy=retry_policy)
            ),
            None,
        )

    preview_assets = [
        asset
        for asset in body_assets
        if normalize_text(str(asset.get("preview_url") or asset.get("url") or ""))
        and original_failure(asset) is not None
    ]
    if not preview_assets:
        return merged_result

    preview_result = download(
        assets=preview_assets,
        options=replace(
            options,
            candidate_builder=_tier_candidate_builder(
                base_candidate_builder, preview=True
            ),
        ),
    )
    for key in ("assets", "asset_failures"):
        for record in preview_result[key]:
            original = original_failure(record)
            if original and (timing := record.get("asset_timing")):
                for phase, elapsed in (original.get("asset_timing") or {}).items():
                    if phase.endswith("_ms"):
                        timing[phase] = round(timing.get(phase, 0) + elapsed, 3)
            policy.annotate_preview(
                record,
                original,
                recovered=key == "assets",
                browser_attempted=document_fetcher is not None
                and original is not None
                and browser_asset_recovery_allowed(**_asset_failure_details(original)),
            )
    return _merge_download_attempt_results(
        merged_result, preview_result, policy=recovery.body_retry
    )


def _download_supplementary_assets(
    plan: BrowserAssetDownloadPlan,
    recovery: BrowserAssetRecoveryContext,
    *,
    attempt_seed_snapshot: Callable[[], dict[str, Any]],
    document_fetcher: Any,
    options: AssetDownloadOptions,
    deps: BrowserWorkflowDeps,
) -> Mapping[str, Any]:
    _raise_if_cancelled(recovery.runtime_context)
    if not plan.supplementary_assets:
        return empty_asset_results()

    seed_snapshot = attempt_seed_snapshot()
    click = recovery.runtime is not None and bool(recovery.policy.click_supplements)
    if click and document_fetcher is None:
        return {
            "assets": [],
            "asset_failures": [
                {**asset, "reason": "supplement_page_unavailable"}
                for asset in plan.supplementary_assets
            ],
        }
    return deps.download_assets(
        SUPPLEMENTARY_KIND,
        recovery.transport,
        article_id=plan.article_id,
        output_dir=plan.output_dir,
        user_agent=_seeded_asset_user_agent(recovery, seed_snapshot),
        asset_profile=plan.asset_profile,
        assets=plan.supplementary_assets,
        options=replace(
            options,
            headers=_seeded_asset_headers(recovery, seed_snapshot),
            browser_context_seed=seed_snapshot,
            document_fetcher=document_fetcher,
            asset_download_concurrency=1 if click else min(2, recovery.concurrency),
            fetch_policy="browser_only" if click else "direct_then_browser",
        ),
    )


def run_browser_asset_download_attempt(
    plan: BrowserAssetDownloadPlan,
    recovery: BrowserAssetRecoveryContext,
    *,
    deps: BrowserWorkflowDeps,
) -> dict[str, list[dict[str, Any]]]:
    policy = recovery.policy
    _raise_if_cancelled(recovery.runtime_context)
    attempt_seed = merge_browser_context_seeds(recovery.browser_context_seed)
    attempt_seed_lock = threading.Lock()

    def attempt_seed_snapshot() -> dict[str, Any]:
        with attempt_seed_lock:
            return merge_browser_context_seeds(attempt_seed)

    figure_page_fetcher = (
        _build_attempt_figure_page_fetcher(
            recovery,
            deps,
            attempt_seed,
            attempt_seed_lock,
        )
        if policy.figure_page_discovery
        else None
    )

    def seed_urls_getter() -> list[str]:
        return _seed_urls_for(recovery, attempt_seed_snapshot())

    runtime = recovery.runtime
    image_document_fetcher = file_document_fetcher = None
    if runtime is not None:
        if plan.body_assets:
            factory = recovery.image_fetcher_factory
            create_image = (
                partial(factory, assets=plan.body_assets)
                if factory
                else deps.image_fetcher_factory
            )
            image_document_fetcher = create_image(
                browser_context_seed_getter=attempt_seed_snapshot,
                seed_urls_getter=seed_urls_getter,
                headless=runtime.headless,
                runtime_context=recovery.runtime_context,
                browser_options=BrowserDocumentFetcherOptions(runtime_config=runtime),
            )
            if factory is None:
                image_document_fetcher = _MemoizedImageDocumentFetcher(
                    image_document_fetcher
                )
        if plan.supplementary_assets:
            file_document_fetcher = deps.file_fetcher_factory(
                browser_context_seed_getter=attempt_seed_snapshot,
                seed_urls_getter=seed_urls_getter,
                headless=runtime.headless,
                runtime_context=recovery.runtime_context,
                browser_options=BrowserDocumentFetcherOptions(
                    runtime_config=runtime, file_fetch_mode="direct_then_click"
                ),
            )

    asset_route = compile_route_execution_policy_for_kind(
        recovery.provider, "assets", prefer_transport="browser"
    )
    options = AssetDownloadOptions(
        asset_budget=getattr(recovery.runtime_context, "asset_budget", None),
        artifact_store=getattr(recovery.runtime_context, "artifact_store", None),
        provider_name=recovery.provider,
        route_name=asset_route.route,
        runtime_context=recovery.runtime_context,
        asset_download_concurrency=recovery.concurrency,
        fetch_policy="direct_then_browser",
    )
    body_options = options
    supplementary_result = None

    def download_supplements_during_body() -> None:
        nonlocal supplementary_result
        if supplementary_result is None:
            supplementary_result = run_supplementary()

    if (
        recovery.runtime is not None
        and policy.click_supplements == "during_body"
        and plan.body_assets
        and plan.supplementary_assets
    ):
        route_cap = asset_route.concurrency
        budget = (
            options.asset_budget
            or current_asset_budget()
            or AssetBudget(route_concurrency_cap=route_cap)
        )
        concurrency = budget.effective_concurrency(
            recovery.concurrency,
            route_concurrency_cap=route_cap,
        )
        if concurrency > 1:
            options = replace(options, asset_budget=budget)
            body_options = replace(
                options,
                asset_download_concurrency=concurrency - 1,
                during_direct_workers=download_supplements_during_body,
            )

    run_supplementary = partial(
        _download_supplementary_assets,
        plan,
        recovery,
        attempt_seed_snapshot=attempt_seed_snapshot,
        document_fetcher=file_document_fetcher,
        options=options,
        deps=deps,
    )
    run_body = partial(
        _download_body_assets,
        plan,
        recovery,
        attempt_seed_snapshot=attempt_seed_snapshot,
        figure_page_fetcher=figure_page_fetcher,
        document_fetcher=image_document_fetcher,
        options=body_options,
        deps=deps,
    )
    try:
        if plan.body_assets and plan.supplementary_assets and runtime is None:
            with ThreadPoolExecutor(max_workers=2) as executor:
                body_future = executor.submit(copy_context().run, run_body)
                supplementary_future = executor.submit(
                    copy_context().run,
                    run_supplementary,
                )
                body_result = body_future.result()
                supplementary_result = supplementary_future.result()
        else:
            body_result = run_body()
            download_supplements_during_body()
        assert supplementary_result is not None
        return combine_asset_results(body_result, supplementary_result)
    finally:
        for fetcher in (image_document_fetcher, file_document_fetcher):
            close_fetcher = getattr(fetcher, "close", None)
            if callable(close_fetcher):
                close_fetcher()


def _raise_if_cancelled(runtime_context: Any | None) -> None:
    raise_if_cancelled = getattr(runtime_context, "raise_if_cancelled", None)
    if callable(raise_if_cancelled):
        raise_if_cancelled()
        return
    cancel_check = getattr(runtime_context, "cancel_check", None)
    if callable(cancel_check) and cancel_check() is True:
        raise RequestCancelledError("Request cancelled.")


def _seed_urls_for(
    recovery: BrowserAssetRecoveryContext,
    current_seed: Mapping[str, Any],
) -> list[str]:
    return dedupe_normalized(
        [
            *recovery.active_seed_urls,
            normalize_text(str(current_seed.get("browser_final_url") or "")),
        ]
    )

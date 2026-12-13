"""Candidates."""

from __future__ import annotations

import time
import urllib.parse
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from ....asset_budget import AssetBudget, AssetBudgetExceeded
from ....http import HttpTransport, RequestFailure
from ....http.headers import header_value
from ....http.ranges import RangeDownloads
from ....image_tools import (
    ImageConversionFailure,
    convert_source_image_path_to_png,
)
from ....utils import normalize_text
from ...image_payloads import image_mime_type_from_bytes
from ._kind import (
    AssetDownloadKind,
)
from ._kind import (
    is_preview_candidate as _is_preview_candidate,
)
from ._kind import (
    requires_image_payload as _requires_image_payload,
)
from ._kind import (
    resolved_full_size_url as _resolved_full_size_url,
)
from .conversion import (
    conversion_failure_attempt,
)
from .conversion import (
    converted_figure_response as _converted_figure_response_with_converter,
)
from .download_results import _DeferredCandidatePause, _finish_candidate_loop
from .figures import FigurePageFetcher
from .recovery import (
    AssetFetchPolicy,
    CandidateResolutionLoopState,
    FileDocumentFetcher,
    ImageDocumentFetcher,
    blocked_response_attempt,
    browser_asset_recovery_allowed,
    browser_first_candidate_recovery,
    browser_preview_upgrade,
    budget_failure_resolution,
    preview_fallback_provenance,
    recover_failed_candidate,
    request_failure_attempt,
    should_use_document_fetcher_for_candidate,
    unsupported_scheme_failure,
)
from .state import (
    AssetDeferredBrowserWork,
    AssetDownloadAttempt,
    AssetDownloadCandidate,
    AssetDownloadResolution,
    AssetFetchResponse,
    AssetHostRecoveryCircuit,
    AssetHostRouteDecision,
    asset_failure,
    resolution_from_attempt,
)
from .streaming import (
    AssetRequestContext,
    request_asset_candidate,
    rollback_response_reservation,
)


def _active_path_converter(*args: Any, **kwargs: Any) -> Any:
    return convert_source_image_path_to_png(*args, **kwargs)


def _converted_figure_response(
    response: AssetFetchResponse,
    *,
    source_url: str,
    asset_budget: AssetBudget | None = None,
) -> tuple[AssetFetchResponse, str]:
    return _converted_figure_response_with_converter(
        response,
        source_url=source_url,
        asset_budget=asset_budget,
        path_converter=_active_path_converter,
    )


BrowserRecoveryFilter = Callable[[int | None, Mapping[str, Any] | None, bytes], bool]


@dataclass(frozen=True)
class AssetResolutionOptions:
    """Dependencies and runtime state for resolving one HTML asset."""

    transport: HttpTransport
    request: AssetRequestContext
    document_fetcher: ImageDocumentFetcher | FileDocumentFetcher | None = None
    candidate_url_resolver: Callable[[Mapping[str, Any]], list[str]] | None = None
    fallback_candidate_url_resolver: Callable[[Mapping[str, Any]], list[str]] | None = (
        None
    )
    host_recovery_circuit: AssetHostRecoveryCircuit | None = None
    defer_browser_to_caller_thread: bool = False
    browser_recovery_filter: BrowserRecoveryFilter | None = None


@dataclass(frozen=True)
class AssetDownloadOptions:
    """Optional fetch, safety, and execution controls for ``download_assets``."""

    headers: Mapping[str, str] | None = None
    candidate_headers_filter: (
        Callable[[str, Mapping[str, str]], Mapping[str, str]] | None
    ) = None
    sensitive_headers: tuple[str, ...] = ()
    browser_context_seed: Mapping[str, Any] | None = None
    figure_page_fetcher: FigurePageFetcher | None = None
    candidate_builder: Callable[..., list[str]] | None = None
    fallback_candidate_builder: Callable[..., list[str]] | None = None
    document_fetcher: ImageDocumentFetcher | FileDocumentFetcher | None = None
    image_document_fetcher: ImageDocumentFetcher | None = None
    file_document_fetcher: FileDocumentFetcher | None = None
    asset_download_concurrency: int | None = None
    range_downloads: RangeDownloads | None = None
    transfer_diagnostics: list[dict[str, Any]] | None = None
    fetch_policy: AssetFetchPolicy = "browser_first"
    asset_budget: AssetBudget | None = None
    route_concurrency_cap: int | None = None
    allowed_hosts: Sequence[str] | None = None
    provider_name: str | None = None
    route_name: str | None = None
    artifact_store: Any | None = None
    runtime_context: Any | None = None
    host_recovery_circuit: AssetHostRecoveryCircuit | None = None
    batch_browser_recovery: bool = False
    browser_recovery_filter: BrowserRecoveryFilter | None = None
    during_direct_workers: Callable[[], None] | None = None
    _fallback_candidate_builder: Callable[..., list[str]] | None = None

    def __post_init__(self) -> None:
        if (
            self.fallback_candidate_builder is None
            and self._fallback_candidate_builder is not None
        ):
            object.__setattr__(
                self,
                "fallback_candidate_builder",
                self._fallback_candidate_builder,
            )


def _resolution_preview_fields(
    kind: AssetDownloadKind,
    asset: Mapping[str, Any],
    candidate_urls: list[str],
) -> tuple[str, str]:
    if kind.name != "figure":
        return "", ""
    preview_url = normalize_text(
        str(
            asset.get("preview_url")
            or asset.get("url")
            or asset.get("original_url")
            or asset.get("link")
            or ""
        )
    )
    full_size_url = _resolved_full_size_url(
        asset, preview_url=preview_url, candidate_urls=candidate_urls
    )
    return preview_url, full_size_url


def _iter_staged_candidates(
    kind: AssetDownloadKind,
    asset: Mapping[str, Any],
    *,
    initial_candidates: list[str],
    start_index: int,
    fetch_policy: AssetFetchPolicy,
    fallback_resolver: Callable[[Mapping[str, Any]], list[str]] | None,
    asset_budget: AssetBudget,
    loop_state: CandidateResolutionLoopState,
    materialized_candidates: list[str],
) -> Iterator[tuple[int, str]]:
    for index in range(start_index, len(initial_candidates)):
        yield index, initial_candidates[index]

    if fetch_policy == "browser_only" or fallback_resolver is None:
        return
    if asset_budget.internally_cancelled:
        return
    asset_budget.raise_if_cancelled()
    remaining = list(dict.fromkeys(fallback_resolver(asset)))
    _, loop_state.full_size_url = _resolution_preview_fields(
        kind, asset, [*initial_candidates, *remaining]
    )
    seen = set(initial_candidates)
    for url in remaining:
        if url not in seen:
            seen.add(url)
            next_index = len(materialized_candidates)
            materialized_candidates.append(url)
            yield next_index, url


def _next_candidate_round(
    kind: AssetDownloadKind,
    asset: Mapping[str, Any],
    candidate_urls: list[str],
    index: int,
    options: AssetResolutionOptions,
    loop_state: CandidateResolutionLoopState,
) -> AssetDownloadResolution:
    assert loop_state.last_attempt is not None
    failure = loop_state.last_attempt.failure
    assert failure is not None

    def resolve_next() -> AssetDownloadResolution:
        outcome = _resolve_candidate_loop(
            kind,
            asset,
            initial_candidates=candidate_urls,
            start_index=index,
            options=options,
            loop_state=loop_state,
        )
        return _finish_candidate_loop(outcome, loop_state, None, None, 0.0)

    return AssetDownloadResolution(
        asset=dict(asset),
        failure=failure,
        next_direct=resolve_next,
    )


def _resolve_candidate_loop(
    kind: AssetDownloadKind,
    asset: Mapping[str, Any],
    *,
    initial_candidates: list[str],
    start_index: int = 0,
    options: AssetResolutionOptions,
    loop_state: CandidateResolutionLoopState,
) -> AssetDownloadResolution | _DeferredCandidatePause:
    transport = options.transport
    request_context = options.request.for_asset(kind, asset)
    active_budget = request_context.asset_budget
    document_fetcher = options.document_fetcher
    fetch_policy = request_context.fetch_policy

    if not initial_candidates and options.fallback_candidate_url_resolver is None:
        failure = (
            kind.failure_template(
                asset,
                "",
                reason="Supplementary asset did not include a downloadable URL.",
            )
            if kind.name == "supplementary"
            else None
        )
        return resolution_from_attempt(
            asset=asset,
            attempt=(
                AssetDownloadAttempt(
                    candidate=AssetDownloadCandidate(""),
                    failure=asset_failure(failure),
                )
                if failure is not None
                else None
            ),
            preview_url=loop_state.preview_url,
            full_size_url=loop_state.full_size_url,
        )

    def record_formula_candidates(attempt):
        if request_context.provider_name != "ams" or asset.get("kind") != "formula":
            return
        diagnostic = attempt.failure.diagnostic
        diagnostic["formula_urls"] = asset.get("formula_urls") or [asset["url"]]
        previous = loop_state.last_attempt
        if previous and previous.failure:
            prior = previous.failure.diagnostic
            diagnostic["candidate_failures"] = [
                *prior.get("candidate_failures", []),
                {
                    k: prior[k]
                    for k in ("source_url", "reason", "status", "recovery_attempts")
                    if k in prior
                },
            ]

    materialized_candidates = list(initial_candidates)
    for candidate_index, candidate_url in _iter_staged_candidates(
        kind,
        asset,
        initial_candidates=initial_candidates,
        start_index=start_index,
        fetch_policy=fetch_policy,
        fallback_resolver=options.fallback_candidate_url_resolver,
        asset_budget=active_budget,
        loop_state=loop_state,
        materialized_candidates=materialized_candidates,
    ):
        if (
            candidate_index > start_index
            and options.defer_browser_to_caller_thread
            and options.host_recovery_circuit is None
        ):
            return _next_candidate_round(
                kind,
                asset,
                materialized_candidates,
                candidate_index,
                options,
                loop_state,
            )
        candidate = AssetDownloadCandidate(candidate_url)
        parsed = urllib.parse.urlparse(candidate_url)
        if parsed.scheme not in {"http", "https"}:
            loop_state.last_attempt = AssetDownloadAttempt(
                candidate=candidate,
                failure=asset_failure(
                    unsupported_scheme_failure(kind, asset, candidate_url)
                ),
            )
            continue

        if fetch_policy == "browser_only" or (
            fetch_policy == "browser_first"
            and should_use_document_fetcher_for_candidate(
                kind,
                candidate_url,
                document_fetcher,
            )
        ):
            recovery = browser_first_candidate_recovery(
                kind,
                asset,
                candidate,
                transport=transport,
                request_context=request_context,
                document_fetcher=document_fetcher,
                preview_url=loop_state.preview_url,
                full_size_url=loop_state.full_size_url,
            )
            if (resolved := loop_state.apply(recovery, candidate)) is not None:
                return resolved
            continue

        try:
            response = request_asset_candidate(
                kind,
                transport,
                candidate_url,
                request_context=request_context,
            )
        except AssetBudgetExceeded as exc:
            return budget_failure_resolution(
                kind,
                asset,
                exc,
                candidate,
                preview_url=loop_state.preview_url,
                full_size_url=loop_state.full_size_url,
            )
        except RequestFailure as exc:
            failed_attempt = request_failure_attempt(kind, asset, candidate, exc)
            record_formula_candidates(failed_attempt)
            recovery_allowed = browser_asset_recovery_allowed(
                status=exc.status_code,
                content_type=header_value(exc.headers, "content-type"),
                reason=str(exc),
                error_category=str(getattr(exc, "error_category", "") or ""),
            )
            if recovery_allowed and options.browser_recovery_filter is not None:
                recovery_allowed = options.browser_recovery_filter(
                    exc.status_code, exc.headers, bytes(exc.body or b"")
                )
            if (
                options.defer_browser_to_caller_thread
                and recovery_allowed
                and (
                    options.host_recovery_circuit is None
                    or should_use_document_fetcher_for_candidate(
                        kind, candidate_url, document_fetcher
                    )
                )
            ):
                return _DeferredCandidatePause(
                    candidate_urls=tuple(materialized_candidates),
                    candidate_index=candidate_index,
                    direct_attempt=failed_attempt,
                    conversion_degraded=loop_state.conversion_degraded,
                    full_size_access_failed=loop_state.full_size_access_failed,
                )
            recovery = recover_failed_candidate(
                kind,
                asset,
                candidate,
                transport=transport,
                request_context=request_context,
                document_fetcher=document_fetcher,
                last_attempt=failed_attempt,
                preview_url=loop_state.preview_url,
                full_size_url=loop_state.full_size_url,
                recovery_allowed=recovery_allowed,
            )
            if (resolved := loop_state.apply(recovery, candidate)) is not None:
                return resolved
            continue

        body = response.get("body", b"")
        if not isinstance(body, bytes | bytearray):
            body = b""
        content_type = header_value(response.get("headers"), "content-type")
        block_reason = kind.response_block_reason(content_type, bytes(body))
        if request_context.provider_name == "wiley" and kind.name == "figure":
            image_type = image_mime_type_from_bytes(body)
            if image_type and response.get("dimensions"):
                if image_type != content_type:
                    headers = {
                        key: value
                        for key, value in (response.get("headers") or {}).items()
                        if key.lower() != "content-type"
                    }
                    response["headers"] = {**headers, "content-type": image_type}
            elif not block_reason:
                block_reason = (
                    "Wiley image has no measurable dimensions or image signature."
                )
        if block_reason:
            rollback_response_reservation(response)
            failed_attempt = blocked_response_attempt(
                kind,
                asset,
                candidate,
                response,
                candidate_url,
                block_reason,
            )
            record_formula_candidates(failed_attempt)
            recovery_allowed = browser_asset_recovery_allowed(
                status=int(response.get("status_code") or 0) or None,
                content_type=content_type,
                reason=block_reason,
            )
            if recovery_allowed and options.browser_recovery_filter is not None:
                recovery_allowed = options.browser_recovery_filter(
                    response.get("status_code"), response.get("headers"), bytes(body)
                )
            if (
                options.defer_browser_to_caller_thread
                and recovery_allowed
                and (
                    options.host_recovery_circuit is None
                    or should_use_document_fetcher_for_candidate(
                        kind, candidate_url, document_fetcher
                    )
                )
            ):
                return _DeferredCandidatePause(
                    candidate_urls=tuple(materialized_candidates),
                    candidate_index=candidate_index,
                    direct_attempt=failed_attempt,
                    conversion_degraded=loop_state.conversion_degraded,
                    full_size_access_failed=loop_state.full_size_access_failed,
                )
            recovery = recover_failed_candidate(
                kind,
                asset,
                candidate,
                transport=transport,
                request_context=request_context,
                document_fetcher=document_fetcher,
                last_attempt=failed_attempt,
                preview_url=loop_state.preview_url,
                full_size_url=loop_state.full_size_url,
                recovery_allowed=recovery_allowed,
            )
            if (resolved := loop_state.apply(recovery, candidate)) is not None:
                return resolved
            continue

        if (
            fetch_policy == "browser_first"
            and kind.upgrade_targets is not None
            and document_fetcher is not None
            and _requires_image_payload(asset)
            and _is_preview_candidate(
                candidate_url,
                preview_url=loop_state.preview_url,
                full_size_url=loop_state.full_size_url,
            )
        ):
            upgrade = browser_preview_upgrade(
                kind,
                asset,
                candidate_url=candidate_url,
                response=response,
                transport=transport,
                request_context=request_context,
                document_fetcher=document_fetcher,
                preview_url=loop_state.preview_url,
                full_size_url=loop_state.full_size_url,
            )
            if (
                resolved := loop_state.apply(
                    upgrade,
                    candidate,
                    preserve_last_attempt=True,
                )
            ) is not None:
                return resolved

        try:
            if fetch_policy == "direct_then_browser":
                response = response.copy()
                response.final_fetcher = "direct_http"
            response, _ = (
                _converted_figure_response(
                    response,
                    source_url=candidate_url,
                    asset_budget=active_budget,
                )
                if kind.name == "figure"
                else (response.copy(), "")
            )
        except ImageConversionFailure as exc:
            loop_state.conversion_degraded = True
            loop_state.mark_non_preview_failure(candidate_url)
            loop_state.last_attempt = conversion_failure_attempt(
                kind,
                asset,
                candidate,
                response,
                exc,
            )
            continue
        except AssetBudgetExceeded as exc:
            return budget_failure_resolution(
                kind,
                asset,
                exc,
                candidate,
                preview_url=loop_state.preview_url,
                full_size_url=loop_state.full_size_url,
                response=response,
            )

        return resolution_from_attempt(
            asset=asset,
            attempt=AssetDownloadAttempt(
                candidate=candidate,
                response=response,
                source_url=candidate_url,
            ),
            preview_url=loop_state.preview_url,
            full_size_url=loop_state.full_size_url,
            provenance=tuple(
                dict.fromkeys(
                    [
                        *(
                            ["conversion_degraded"]
                            if loop_state.conversion_degraded
                            else []
                        ),
                        *preview_fallback_provenance(
                            candidate_url,
                            preview_url=loop_state.preview_url,
                            full_size_url=loop_state.full_size_url,
                            full_size_access_failed=loop_state.full_size_access_failed,
                        ),
                    ]
                )
            ),
        )

    return resolution_from_attempt(
        asset=asset,
        attempt=loop_state.last_attempt,
        preview_url=loop_state.preview_url,
        full_size_url=loop_state.full_size_url,
        provenance=(("conversion_degraded",) if loop_state.conversion_degraded else ()),
    )


def resolve_asset_download(
    kind: AssetDownloadKind,
    asset: Mapping[str, Any],
    *,
    options: AssetResolutionOptions,
) -> AssetDownloadResolution:
    """Resolve one asset with timed candidates and article-local host routing."""

    candidate_resolver = options.candidate_url_resolver or kind.candidate_url_resolver
    candidate_started_at = time.monotonic()
    candidate_urls = list(candidate_resolver(asset))
    candidate_seconds = time.monotonic() - candidate_started_at
    fallback_resolver = options.fallback_candidate_url_resolver

    def timed_fallback(current_asset: Mapping[str, Any]) -> list[str]:
        nonlocal candidate_seconds
        started = time.monotonic()
        try:
            return list(fallback_resolver(current_asset)) if fallback_resolver else []
        finally:
            candidate_seconds += time.monotonic() - started

    prepared_options = replace(
        options,
        candidate_url_resolver=lambda _asset: list(candidate_urls),
        fallback_candidate_url_resolver=timed_fallback if fallback_resolver else None,
    )
    preview_url, full_size_url = _resolution_preview_fields(kind, asset, candidate_urls)

    decision: AssetHostRouteDecision | None = None
    circuit = options.host_recovery_circuit
    if (
        circuit is not None
        and options.request.fetch_policy == "direct_then_browser"
        and options.document_fetcher is not None
    ):
        circuit_candidate = next(
            (
                candidate
                for candidate in candidate_urls
                if urllib.parse.urlparse(candidate).scheme in {"http", "https"}
                and should_use_document_fetcher_for_candidate(
                    kind,
                    candidate,
                    options.document_fetcher,
                )
            ),
            "",
        )
        if circuit_candidate:
            decision = circuit.begin(circuit_candidate)
            if decision.route in {"browser", "pending_browser"}:
                if options.defer_browser_to_caller_thread:
                    return AssetDownloadResolution(
                        asset=dict(asset),
                        preview_url=preview_url,
                        full_size_url=full_size_url,
                        deferred_browser=AssetDeferredBrowserWork(
                            candidate_urls=tuple(candidate_urls),
                            candidate_index=0,
                            candidate_seconds=candidate_seconds,
                            decision=decision,
                        ),
                    )
                if decision.route == "browser":
                    prepared_options = replace(
                        prepared_options,
                        request=replace(
                            prepared_options.request,
                            fetch_policy="browser_first",
                        ),
                    )

    loop_state = CandidateResolutionLoopState(
        kind=kind,
        asset=asset,
        preview_url=preview_url,
        full_size_url=full_size_url,
    )
    try:
        outcome = _resolve_candidate_loop(
            kind,
            asset,
            initial_candidates=candidate_urls,
            options=prepared_options,
            loop_state=loop_state,
        )
    except BaseException:
        if circuit is not None and decision is not None:
            circuit.abandon(decision)
        raise

    return _finish_candidate_loop(
        outcome, loop_state, circuit, decision, candidate_seconds
    )

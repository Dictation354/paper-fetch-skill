"""Download results."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from ....utils import normalize_text
from .recovery import (
    CandidateResolutionLoopState,
)
from .state import (
    AssetDeferredBrowserWork,
    AssetDownloadAttempt,
    AssetDownloadResolution,
    AssetHostRecoveryCircuit,
    AssetHostRouteDecision,
)
from .streaming import (
    with_asset_timing,
)


@dataclass(frozen=True)
class _DeferredCandidatePause:
    candidate_urls: tuple[str, ...]
    candidate_index: int
    direct_attempt: AssetDownloadAttempt
    conversion_degraded: bool
    full_size_access_failed: bool


def _resolution_with_diagnostics(
    resolved: AssetDownloadResolution,
    *,
    candidate_resolution_seconds: float,
    route_diagnostics: Mapping[str, Any] | None = None,
) -> AssetDownloadResolution:
    if resolved.response is not None:
        timed = with_asset_timing(
            resolved.response, "candidate_resolution", candidate_resolution_seconds
        )
        if route_diagnostics:
            timed.route_diagnostics = {
                **timed.route_diagnostics,
                **dict(route_diagnostics),
            }
        return replace(resolved, response=timed)
    if resolved.failure is not None:
        failure_timing = dict(resolved.failure.timing)
        failure_timing["candidate_resolution"] = max(
            0.0, float(failure_timing.get("candidate_resolution", 0.0))
        ) + max(0.0, candidate_resolution_seconds)
        merged_route = (
            {**resolved.failure.route_diagnostics, **dict(route_diagnostics)}
            if route_diagnostics
            else dict(resolved.failure.route_diagnostics)
        )
        return replace(
            resolved,
            failure=replace(
                resolved.failure,
                timing=failure_timing,
                route_diagnostics=merged_route,
            ),
        )
    return resolved


def _browser_resolution_succeeded(
    resolved: AssetDownloadResolution,
    decision: AssetHostRouteDecision,
) -> bool:
    if resolved.response is None:
        return False
    if decision.route == "browser":
        return True
    final_fetcher = normalize_text(resolved.response.final_fetcher)
    browser_backend = normalize_text(resolved.response.browser_backend)
    return bool(browser_backend or (final_fetcher and final_fetcher != "direct_http"))


def _finalize_circuit_route_diagnostics(
    resolved: AssetDownloadResolution,
    *,
    circuit: AssetHostRecoveryCircuit | None,
    decision: AssetHostRouteDecision | None,
    candidate_seconds: float,
) -> AssetDownloadResolution:
    route_diagnostics: dict[str, Any] | None = None
    if circuit is not None and decision is not None:
        browser_succeeded = _browser_resolution_succeeded(resolved, decision)
        circuit.observe(
            decision,
            browser_recovery_succeeded=browser_succeeded,
        )
        route_diagnostics = {
            "host": decision.host,
            "route": "browser" if browser_succeeded else "direct",
            "probe": decision.probe,
            "reason": (
                "verified_browser_recovery_reused"
                if decision.route == "browser"
                else "direct_failure_browser_recovery_succeeded"
                if browser_succeeded
                else "first_asset_probe"
                if decision.probe
                else "direct_route_reused"
            ),
        }
        if browser_succeeded and resolved.response is not None:
            response = resolved.response.copy()
            if not normalize_text(response.final_fetcher):
                response.final_fetcher = (
                    normalize_text(response.browser_backend) or "selected_browser"
                )
            resolved = replace(resolved, response=response)

    return _resolution_with_diagnostics(
        resolved,
        candidate_resolution_seconds=candidate_seconds,
        route_diagnostics=route_diagnostics,
    )


def _finish_candidate_loop(
    outcome: AssetDownloadResolution | _DeferredCandidatePause,
    loop_state: CandidateResolutionLoopState,
    circuit: AssetHostRecoveryCircuit | None,
    decision: AssetHostRouteDecision | None,
    candidate_seconds: float,
) -> AssetDownloadResolution:
    if isinstance(outcome, _DeferredCandidatePause):
        if circuit is not None and decision is not None:
            circuit.defer_to_browser(decision)
        return AssetDownloadResolution(
            asset=dict(loop_state.asset),
            preview_url=loop_state.preview_url,
            full_size_url=loop_state.full_size_url,
            deferred_browser=AssetDeferredBrowserWork(
                candidate_urls=outcome.candidate_urls,
                candidate_index=outcome.candidate_index,
                candidate_seconds=candidate_seconds,
                direct_attempt=outcome.direct_attempt,
                decision=decision,
                conversion_degraded=outcome.conversion_degraded,
                full_size_access_failed=outcome.full_size_access_failed,
            ),
        )

    return _finalize_circuit_route_diagnostics(
        outcome,
        circuit=circuit,
        decision=decision,
        candidate_seconds=candidate_seconds,
    )

"""Deferred."""

from __future__ import annotations

from dataclasses import replace

from ._kind import (
    AssetDownloadKind,
)
from .candidates import (
    AssetResolutionOptions,
    _next_candidate_round,
    _resolve_candidate_loop,
)
from .download_results import (
    _finalize_circuit_route_diagnostics,
    _finish_candidate_loop,
)
from .recovery import (
    CandidateResolutionLoopState,
    recover_failed_candidate,
)
from .state import (
    AssetDownloadResolution,
    AssetHostRouteDecision,
)


def _resume_deferred_browser_resolution(
    kind: AssetDownloadKind,
    deferred_resolution: AssetDownloadResolution,
    *,
    options: AssetResolutionOptions,
) -> AssetDownloadResolution:
    """Execute Stage 2 caller-thread browser recovery for a deferred Stage 1 item."""

    deferred = deferred_resolution.deferred_browser
    assert deferred is not None
    asset = deferred_resolution.asset
    candidate_urls = list(deferred.candidate_urls)
    caller_options = replace(
        options,
        defer_browser_to_caller_thread=False,
        fallback_candidate_url_resolver=(
            options.fallback_candidate_url_resolver
            if deferred.candidate_index < len(candidate_urls)
            else None
        ),
    )
    circuit = caller_options.host_recovery_circuit
    decision = deferred.decision

    try:
        if deferred.direct_attempt is not None:
            loop_state = CandidateResolutionLoopState(
                kind=kind,
                asset=asset,
                preview_url=deferred_resolution.preview_url,
                full_size_url=deferred_resolution.full_size_url,
                last_attempt=deferred.direct_attempt,
                candidate_seconds=deferred.candidate_seconds,
                conversion_degraded=deferred.conversion_degraded,
                full_size_access_failed=deferred.full_size_access_failed,
            )
            current_url = candidate_urls[deferred.candidate_index]
            recovery = recover_failed_candidate(
                kind,
                asset,
                current_url,
                request_context=caller_options.request.for_asset(kind, asset),
                document_fetcher=caller_options.document_fetcher,
                last_attempt=deferred.direct_attempt,
                preview_url=loop_state.preview_url,
                full_size_url=loop_state.full_size_url,
                recovery_allowed=True,
            )
            resolved = loop_state.apply(recovery, current_url)
            if resolved is None:
                next_index = deferred.candidate_index + 1
                if circuit is None and next_index < len(candidate_urls):
                    return _next_candidate_round(
                        kind, asset, candidate_urls, next_index, options, loop_state
                    )
                outcome = _resolve_candidate_loop(
                    kind,
                    asset,
                    initial_candidates=candidate_urls,
                    start_index=next_index,
                    options=caller_options,
                    loop_state=loop_state,
                )
                return _finish_candidate_loop(outcome, loop_state, circuit, decision)
            return _finalize_circuit_route_diagnostics(
                resolved,
                circuit=circuit,
                decision=decision,
                candidate_seconds=loop_state.candidate_seconds,
            )

        verified_browser = bool(
            decision is not None
            and (
                decision.route == "browser"
                or (
                    circuit is not None
                    and circuit.route_for_url(f"https://{decision.host}/") == "browser"
                )
            )
        )
        effective_decision = (
            AssetHostRouteDecision(
                host=decision.host,
                route="browser" if verified_browser else "direct",
                probe=False,
            )
            if decision is not None
            else None
        )
        effective_options = (
            replace(
                caller_options,
                request=replace(
                    caller_options.request,
                    fetch_policy="browser_first",
                ),
            )
            if verified_browser
            else caller_options
        )
        loop_state = CandidateResolutionLoopState(
            kind=kind,
            asset=asset,
            preview_url=deferred_resolution.preview_url,
            full_size_url=deferred_resolution.full_size_url,
            candidate_seconds=deferred.candidate_seconds,
            conversion_degraded=deferred.conversion_degraded,
            full_size_access_failed=deferred.full_size_access_failed,
        )
        outcome = _resolve_candidate_loop(
            kind,
            asset,
            initial_candidates=candidate_urls,
            start_index=deferred.candidate_index,
            options=effective_options,
            loop_state=loop_state,
        )
        assert isinstance(outcome, AssetDownloadResolution)
        return _finalize_circuit_route_diagnostics(
            outcome,
            circuit=circuit,
            decision=effective_decision,
            candidate_seconds=loop_state.candidate_seconds,
        )
    except BaseException:
        if circuit is not None and decision is not None:
            circuit.abandon(decision)
        raise

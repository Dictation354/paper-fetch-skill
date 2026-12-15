"""Small runner for provider-owned full-text fallback sequences."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from ..quality.access_boundary import propagate_paywall
from ..reason_codes import (
    ERROR,
    IDENTITY_MISMATCH,
    NO_ACCESS,
    NO_RESULT,
    NOT_CONFIGURED,
    NOT_SUPPORTED,
    RATE_LIMITED,
)
from ..tracing import (
    TraceContext,
    TraceEvent,
    extend_trace,
    merge_trace,
    trace_event,
)
from .base import ProviderFailure, RawFulltextPayload, combine_provider_failures

DEFAULT_WATERFALL_CONTINUE_CODES = (
    NO_RESULT,
    NO_ACCESS,
    RATE_LIMITED,
    ERROR,
    NOT_CONFIGURED,
    NOT_SUPPORTED,
    IDENTITY_MISMATCH,
)


@dataclass
class ProviderWaterfallState:
    warnings: list[str] = field(default_factory=list)
    failures: list[tuple[str, ProviderFailure]] = field(default_factory=list)
    initial_events: list[TraceEvent] = field(default_factory=list)
    failure_events: list[TraceEvent] = field(default_factory=list)

    @property
    def events(self) -> list[TraceEvent]:
        return [*self.initial_events, *self.failure_events]

    def failure(self, label: str) -> ProviderFailure | None:
        for failure_label, failure in reversed(self.failures):
            if failure_label == label:
                return failure
        return None

    def last_failure(self) -> ProviderFailure | None:
        return self.failures[-1][1] if self.failures else None


WarningFactory = Callable[[ProviderFailure, ProviderWaterfallState], str | None]
StepRunner = Callable[[ProviderWaterfallState], RawFulltextPayload]
FinalFailureFactory = Callable[[ProviderWaterfallState], ProviderFailure]
StepCondition = Callable[[ProviderWaterfallState], bool]


@dataclass(frozen=True, kw_only=True)
class WaterfallStep:
    label: str
    run: StepRunner
    failure_event: TraceEvent | None = None
    success_events: tuple[TraceEvent, ...] = ()
    continue_codes: tuple[str, ...] = DEFAULT_WATERFALL_CONTINUE_CODES
    failure_warning: str | WarningFactory | None = None
    success_warning: str | None = None
    condition: StepCondition | None = None
    route_name: str | None = None


def _append_unique_text(target: list[str], values: list[str] | tuple[str, ...]) -> None:
    for value in values:
        normalized = str(value or "").strip()
        if normalized and normalized not in target:
            target.append(normalized)


def _failure_with_event(
    failure: ProviderFailure, marker: TraceEvent | None
) -> ProviderFailure:
    if not marker:
        return failure
    events = list(failure.trace)
    if not any(
        (event.stage, event.component, event.outcome)
        == (marker.stage, marker.component, marker.outcome)
        for event in events
    ):
        events.append(marker)
    return failure.with_updates(
        trace=events,
    )


def _failure_with_warning(
    failure: ProviderFailure, warning: str | None
) -> ProviderFailure:
    normalized = str(warning or "").strip()
    if not normalized:
        return failure
    warnings = list(failure.warnings)
    _append_unique_text(warnings, [normalized])
    return failure.with_updates(
        warnings=warnings,
    )


def _resolve_failure_warning(
    warning: str | WarningFactory | None,
    failure: ProviderFailure,
    state: ProviderWaterfallState,
) -> str | None:
    if warning is None:
        return None
    if callable(warning):
        return warning(failure, state)
    return warning


def _failure_with_state(
    failure: ProviderFailure,
    state: ProviderWaterfallState,
) -> ProviderFailure:
    warnings = list(state.warnings)
    _append_unique_text(warnings, failure.warnings)
    missing_env: list[str] = []
    retry_after_values: list[int] = []
    failures = [item for _, item in state.failures]
    failures.append(failure)
    for item in failures:
        _append_unique_text(missing_env, item.missing_env)
        if item.retry_after_seconds is not None:
            retry_after_values.append(item.retry_after_seconds)
    return failure.with_updates(
        retry_after_seconds=max(retry_after_values, default=None),
        missing_env=missing_env,
        warnings=warnings,
        trace=merge_trace(state.initial_events, state.failure_events, failure.trace),
    )


def run_provider_waterfall(
    steps: list[WaterfallStep] | tuple[WaterfallStep, ...],
    doi: str | None = None,
    metadata: Mapping[str, Any] | None = None,
    *,
    client: Any = None,
    initial_warnings: list[str] | tuple[str, ...] | None = None,
    initial_events: list[TraceEvent] | tuple[TraceEvent, ...] | None = None,
    final_failure_factory: FinalFailureFactory | None = None,
) -> RawFulltextPayload:
    state = ProviderWaterfallState()
    _append_unique_text(state.warnings, list(initial_warnings or []))
    extend_trace(state.initial_events, list(initial_events or []))

    for attempt_index, step in enumerate(steps, start=1):
        if step.condition is not None and not step.condition(state):
            continue
        attempt_started = time.monotonic()
        attempt_started_epoch = time.time()
        provider_name = str(getattr(client, "name", "") or "") or None
        attempt_id = f"{provider_name or 'provider'}:{step.label}:{attempt_index}"
        span_id = attempt_id
        route_name = step.route_name or step.label
        try:
            payload = step.run(state)
            if client is not None and doi is not None:
                payload = client.validate_raw_payload_identity(
                    doi, metadata or {}, payload
                )
        except ProviderFailure as exc:
            propagate_paywall(exc)
            failure = exc.with_updates(
                provider=exc.diagnostics.provider or provider_name,
                route=exc.diagnostics.route or route_name,
                stage=exc.diagnostics.stage or "fulltext",
                trace=merge_trace(
                    exc.trace,
                    [
                        trace_event(
                            "fulltext",
                            f"{provider_name}_{step.label}"
                            if provider_name
                            else step.label,
                            "fail",
                            code=exc.code,
                            message=exc.message,
                            context=TraceContext(
                                provider=provider_name,
                                route=route_name,
                                span_id=span_id,
                                attempt_id=attempt_id,
                                attempt=attempt_index,
                                http_status=exc.diagnostics.http_status,
                                error_category=exc.diagnostics.error_category,
                                retryable=exc.diagnostics.retryable,
                                retry_after_seconds=exc.retry_after_seconds,
                                started_at=attempt_started_epoch,
                                finished_at=time.time(),
                                duration_ms=round(
                                    (time.monotonic() - attempt_started) * 1000, 3
                                ),
                            ),
                        )
                    ],
                ),
            )
            failure = _failure_with_event(failure, step.failure_event)
            if failure.code not in step.continue_codes:
                raise _failure_with_state(failure, state) from exc
            warning = _resolve_failure_warning(step.failure_warning, failure, state)
            failure = _failure_with_warning(failure, warning)
            state.failures.append((step.label, failure))
            _append_unique_text(state.warnings, failure.warnings)
            extend_trace(state.failure_events, failure.trace)
            continue

        payload_warnings: list[str] = []
        _append_unique_text(payload_warnings, state.warnings)
        _append_unique_text(payload_warnings, payload.warnings)
        if step.success_warning:
            _append_unique_text(payload_warnings, [step.success_warning])
        payload.warnings = payload_warnings
        successful_route_name = payload.content.route_name or route_name
        if not payload.content.route_name:
            payload.content = replace(payload.content, route_name=successful_route_name)

        payload.trace = merge_trace(
            state.initial_events,
            state.failure_events,
            step.success_events,
            payload.trace,
            [
                trace_event(
                    "fulltext",
                    f"{provider_name}_{step.label}" if provider_name else step.label,
                    "ok",
                    context=TraceContext(
                        provider=provider_name,
                        route=successful_route_name,
                        span_id=span_id,
                        attempt_id=attempt_id,
                        attempt=attempt_index,
                        started_at=attempt_started_epoch,
                        finished_at=time.time(),
                        duration_ms=round(
                            (time.monotonic() - attempt_started) * 1000, 3
                        ),
                    ),
                )
            ],
        )
        return payload

    if not state.failures:
        raise ProviderFailure(
            NO_RESULT, "Provider waterfall did not run any retrieval steps."
        )
    if final_failure_factory is not None:
        raise _failure_with_state(final_failure_factory(state), state)
    combined = combine_provider_failures(state.failures)
    raise combined.with_updates(
        warnings=state.warnings,
        trace=merge_trace(state.initial_events, combined.trace),
    )

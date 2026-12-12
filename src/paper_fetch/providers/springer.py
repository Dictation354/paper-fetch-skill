"""Springer HTML provider client."""

from __future__ import annotations

import urllib.parse
from collections.abc import Mapping, Sequence
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, cast

from ..config import build_publisher_user_agent
from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.landing import (
    LandingHtmlFetchResult,
)
from ..extraction.html.provider_rules import (
    SPRINGER_NATURE_DISPLAY_FORMULA_SELECTORS,
    SPRINGER_NATURE_FORMULA_CONTAINER_TOKENS,
    SPRINGER_NATURE_MARKDOWN_PROMO_TOKENS,
    SPRINGER_NATURE_SUPPLEMENTARY_TEXT_TOKENS,
    ProviderAssetRules,
    ProviderCleanupRules,
    ProviderFormulaRules,
    ProviderHeadingRules,
    ProviderHtmlRules,
)
from ..failure import FailureDiagnostics
from ..http import (
    PDF_MIME_TYPE,
    HttpTransport,
    RequestErrorCategory,
    RequestFailure,
)
from ..metadata.types import ProviderMetadata
from ..models import AssetProfile
from ..models.schema import SupplementaryResult
from ..publisher_identity import normalize_doi
from ..quality.access_boundary import propagate_paywall
from ..quality.html_availability import (
    availability_failure_message,
)
from ..quality.html_signals import SPRINGER_AVAILABILITY_OVERRIDES
from ..reason_codes import (
    ABSTRACT_ONLY,
    FULLTEXT,
    NO_ACCESS,
    NO_RESULT,
    NOT_SUPPORTED,
    OK,
    PDF_FALLBACK,
)
from ..runtime import RuntimeContext
from ..timeouts import DEFAULT_ARTICLE_AUXILIARY_TIMEOUT_SECONDS
from ..tracing import (
    TraceContext,
    TraceEvent,
    download_event,
    fulltext_event,
    merge_trace,
    trace_event,
)
from ..utils import (
    choose_public_landing_page_url,
    extend_unique,
    normalize_text,
)
from ._definitions import PROVIDER_DEFINITIONS
from ._payloads import build_provider_payload
from ._pdf_candidates import build_springer_pdf_candidates
from ._pdf_common import (
    pdf_asset_output_dir,
    pdf_asset_profile_from_context,
    pdf_fetch_result_assets,
    pdf_fetch_result_timings,
    pdf_fetch_result_warnings,
)
from ._pdf_fallback import PdfFallbackStrategy, PdfFetchFailure, fetch_pdf_over_http
from ._registry import ProviderBundle
from ._springer_attempt import MARKDOWN_TEXT_KEY as MARKDOWN_TEXT_KEY
from ._springer_attempt import (
    SPRINGER_ACCESS_BOUNDARY_REASON_CODES as SPRINGER_ACCESS_BOUNDARY_REASON_CODES,
)
from ._springer_attempt import (
    SPRINGER_FETCH_RESULT_WARNINGS_KEY as SPRINGER_FETCH_RESULT_WARNINGS_KEY,
)
from ._springer_attempt import (
    SPRINGER_SITE_FAMILY_PROFILES as SPRINGER_SITE_FAMILY_PROFILES,
)
from ._springer_attempt import (
    UNKNOWN_SPRINGER_SITE_FAMILY as UNKNOWN_SPRINGER_SITE_FAMILY,
)
from ._springer_attempt import SpringerHtmlAttempt as SpringerHtmlAttempt
from ._springer_attempt import SpringerSiteFamilyProfile as SpringerSiteFamilyProfile
from ._springer_attempt import (
    _cached_springer_html_payload as _cached_springer_html_payload,
)
from ._springer_attempt import (
    _cached_springer_scoped_assets as _cached_springer_scoped_assets,
)
from ._springer_attempt import _decoded_springer_html as _decoded_springer_html
from ._springer_attempt import (
    _raise_for_springer_paywall as _raise_for_springer_paywall,
)
from ._springer_attempt import (
    _springer_accepted_html_not_fulltext_message,
    _springer_fallback_attempt,
    _springer_fetch_result_recovery_warnings,
    _springer_fulltext_failure_message,
    _springer_html_failure_code,
    _springer_html_payload_from_attempt,
    _springer_html_unusable_warning,
)
from ._springer_attempt import _springer_html_timing as _springer_html_timing
from ._springer_attempt import (
    _springer_response_content_type as _springer_response_content_type,
)
from ._springer_attempt import springer_cookie_error as springer_cookie_error
from ._springer_attempt import (
    springer_site_family_profile as springer_site_family_profile,
)
from ._springer_downloads import (
    SPRINGER_ASSET_RETRY_POLICY as SPRINGER_ASSET_RETRY_POLICY,
)
from ._springer_downloads import (
    _filter_springer_assets_for_profile,
    _supplementary_from_attempt,
    download_related_assets,
)
from ._springer_html import (
    _fetch_html_landing,
    _fetch_html_response,
    _headers,
    _html_failure_diagnostics,
    _prepare_html_attempt,
)
from ._springer_result import (
    _finalize_springer_abstract_only_article,
    asset_download_failure_warning,
    finalize_fetch_result_article,
    to_article_model,
)
from ._springer_tables import SPRINGER_IMAGE_URL_PATTERN as SPRINGER_IMAGE_URL_PATTERN
from ._springer_tables import (
    SPRINGER_INLINE_TABLE_SELECTORS as SPRINGER_INLINE_TABLE_SELECTORS,
)
from ._springer_tables import (
    SPRINGER_TABLE_CAPTION_SELECTORS as SPRINGER_TABLE_CAPTION_SELECTORS,
)
from ._springer_tables import (
    SPRINGER_TABLE_LABEL_PATTERN as SPRINGER_TABLE_LABEL_PATTERN,
)
from ._springer_tables import (
    SPRINGER_TABLE_LINK_SELECTORS as SPRINGER_TABLE_LINK_SELECTORS,
)
from ._springer_tables import (
    _fetch_table_page,
    _prepare_html_with_inline_tables,
    _render_table_page_markdown,
)
from ._waterfall import (
    DEFAULT_WATERFALL_CONTINUE_CODES,
    ProviderWaterfallState,
    ProviderWaterfallStep,
    run_provider_waterfall,
)
from .base import (
    PreparedFetchResultPayload,
    ProviderArtifacts,
    ProviderClient,
    ProviderContent,
    ProviderFailure,
    ProviderStatusResult,
    RawFulltextPayload,
    build_provider_status_check,
    combine_provider_failures,
    summarize_capability_status,
)
from .html_springer_nature import springer_article_roots

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["springer"]


class SpringerClient(ProviderClient):
    name = "springer"

    def __init__(self, transport: HttpTransport, env: Mapping[str, str]) -> None:
        self.transport = transport
        self.env = dict(env)
        self.user_agent = build_publisher_user_agent(env)

    def probe_status(self) -> ProviderStatusResult:
        return summarize_capability_status(
            self.name,
            official_provider=self.official_provider,
            checks=[
                build_provider_status_check(
                    "html_route",
                    OK,
                    "Springer direct HTML route is available.",
                    details={"mode": "direct_html"},
                ),
            ],
        )

    def _headers(self) -> dict[str, str]:
        return _headers(
            self,
        )

    def _html_failure_diagnostics(
        self,
        attempt: SpringerHtmlAttempt,
        *,
        context: RuntimeContext,
        failure_code: str,
        stage: str,
    ) -> FailureDiagnostics:
        return _html_failure_diagnostics(
            self, attempt, context=context, failure_code=failure_code, stage=stage
        )

    def _fetch_html_landing(
        self,
        landing_url: str,
        *,
        context: RuntimeContext,
        trace: list[TraceEvent] | None = None,
    ) -> LandingHtmlFetchResult:
        return _fetch_html_landing(self, landing_url, context=context, trace=trace)

    def _fetch_html_response(
        self,
        landing_url: str,
        *,
        context: RuntimeContext,
        discovery_deadline: float | None = None,
        table_page: bool = False,
    ) -> tuple[Mapping[str, Any], str]:
        return _fetch_html_response(
            self,
            landing_url,
            context=context,
            discovery_deadline=discovery_deadline,
            table_page=table_page,
        )

    def _fetch_table_page(
        self, table_url: str, context: RuntimeContext
    ) -> tuple[tuple[Mapping[str, Any], str] | ProviderFailure, TraceEvent]:
        return _fetch_table_page(self, table_url, context)

    def _render_table_page_markdown(
        self,
        table_url: str,
        *,
        fallback_label: str,
        fallback_caption: str,
        allow_image_asset: bool,
        fetched: tuple[Mapping[str, Any], str] | ProviderFailure,
    ) -> tuple[str, str | None, dict[str, Any] | None]:
        return _render_table_page_markdown(
            self,
            table_url,
            fallback_label=fallback_label,
            fallback_caption=fallback_caption,
            allow_image_asset=allow_image_asset,
            fetched=fetched,
        )

    def _prepare_html_with_inline_tables(
        self,
        html_text: str,
        source_url: str,
        *,
        context: RuntimeContext,
        asset_profile: AssetProfile = "all",
        trace: list[TraceEvent] | None = None,
    ) -> tuple[str, list[str], list[dict[str, Any]]]:
        return _prepare_html_with_inline_tables(
            self,
            html_text,
            source_url,
            context=context,
            asset_profile=asset_profile,
            trace=trace,
        )

    def fetch_metadata(self, query: Mapping[str, str | None]) -> ProviderMetadata:
        raise ProviderFailure(
            NOT_SUPPORTED,
            "Springer publisher metadata is taken from Crossref; the runtime does not use Springer publisher endpoints.",
        )

    def _prepare_html_attempt(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        context: RuntimeContext,
        asset_profile: AssetProfile = "all",
    ) -> SpringerHtmlAttempt:
        return _prepare_html_attempt(
            self, doi, metadata, context=context, asset_profile=asset_profile
        )

    def _fetch_pdf_payload_from_html_attempt(
        self,
        attempt: SpringerHtmlAttempt,
        *,
        html_failure_message: str,
        warnings: list[str],
        asset_profile: AssetProfile = "none",
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        pdf_candidates = build_springer_pdf_candidates(
            attempt.normalized_doi,
            attempt.merged_metadata,
            html_text=attempt.html_text,
            source_url=attempt.response_url,
        )
        effective_asset_profile = asset_profile or pdf_asset_profile_from_context(
            context
        )
        pdf_result = PdfFallbackStrategy(
            transport=self.transport,
            provider_name="springer",
            headers={
                "User-Agent": self.user_agent,
                "Referer": attempt.response_url,
            },
            timeout=DEFAULT_ARTICLE_AUXILIARY_TIMEOUT_SECONDS,
            seed_urls=[attempt.response_url] if attempt.response_url else None,
            asset_profile=effective_asset_profile,
            asset_output_dir=pdf_asset_output_dir(
                context,
                asset_profile=effective_asset_profile,
                doi=attempt.normalized_doi,
            ),
            expected_identity={
                "doi": attempt.normalized_doi,
                "title": attempt.merged_metadata.get("title"),
            },
            context=context,
            fetcher=fetch_pdf_over_http,
        ).fetch(pdf_candidates)
        supplementary = (
            self._supplementary_from_attempt(attempt, context)
            if effective_asset_profile == "all" and context is not None
            else None
        )
        timings = pdf_fetch_result_timings(pdf_result)
        pdf_diagnostics = getattr(pdf_result, "diagnostics", None)
        if (
            isinstance(pdf_diagnostics, Mapping)
            and "candidate_transfers" in pdf_diagnostics
        ):
            timings["candidate_transfers"] = pdf_diagnostics["candidate_transfers"]
        return build_provider_payload(
            provider="springer",
            route_kind=PDF_FALLBACK,
            route_name="direct_pdf",
            source_url=pdf_result.final_url,
            content_type=PDF_MIME_TYPE,
            body=pdf_result.pdf_bytes,
            markdown_text=pdf_result.markdown_text,
            merged_metadata=attempt.merged_metadata,
            diagnostics={
                "pdf_timings": timings,
                **(
                    {"springer_supplementary": asdict(supplementary)}
                    if supplementary is not None
                    else {}
                ),
                "site_family": attempt.site_family,
                "route_profile": {
                    "provider": "springer",
                    "site_family": attempt.site_family,
                    "route": PDF_FALLBACK,
                },
            },
            reason="Downloaded full text from the Springer direct PDF fallback route.",
            suggested_filename=pdf_result.suggested_filename,
            extracted_assets=pdf_fetch_result_assets(pdf_result),
            html_failure_message=html_failure_message,
            needs_local_copy=True,
            warnings=[
                *warnings,
                *pdf_fetch_result_warnings(pdf_result),
                "Full text was extracted from PDF fallback after the Springer HTML path was not usable.",
            ],
            trace_events=[
                fulltext_event("springer", "fail", route="html"),
                fulltext_event("springer", "ok", route=PDF_FALLBACK),
            ],
        )

    def _supplementary_from_attempt(
        self,
        attempt: SpringerHtmlAttempt,
        context: RuntimeContext,
        *,
        html_assets: Sequence[Mapping[str, Any]] | None = None,
    ) -> SupplementaryResult:
        return _supplementary_from_attempt(
            self, attempt, context, html_assets=html_assets
        )

    def download_related_assets(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        raw_payload: RawFulltextPayload,
        output_dir: Path | None,
        *,
        asset_profile: AssetProfile = "all",
        context: RuntimeContext | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        return download_related_assets(
            self,
            doi,
            metadata,
            raw_payload,
            output_dir,
            asset_profile=asset_profile,
            context=context,
        )

    def fetch_raw_fulltext(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        runtime_context = self._runtime_context(context)
        asset_profile = cast(AssetProfile, runtime_context.asset_profile or "all")
        normalized_doi = normalize_doi(doi)
        if not normalized_doi:
            raise ProviderFailure(
                NOT_SUPPORTED, "Springer direct HTML retrieval requires a DOI."
            )

        landing_url = (
            choose_public_landing_page_url(
                metadata.get("landing_page_url"),
                f"https://doi.org/{urllib.parse.quote(normalized_doi, safe='')}",
            )
            or f"https://doi.org/{urllib.parse.quote(normalized_doi, safe='')}"
        )
        attempt_context: dict[str, Any] = {
            "landing_url": landing_url,
            "response_url": landing_url,
            "html_text": "",
            "merged_metadata": dict(metadata),
            "attempt": None,
        }

        def run_html(_state: ProviderWaterfallState) -> RawFulltextPayload:
            attempt = self._prepare_html_attempt(
                doi,
                metadata,
                context=runtime_context,
                asset_profile=asset_profile,
            )
            attempt_context["attempt"] = attempt
            attempt_context["response_url"] = attempt.response_url
            attempt_context["html_text"] = attempt.html_text
            attempt_context["merged_metadata"] = dict(attempt.merged_metadata)
            if attempt.diagnostics.accepted:
                extracted_assets = _filter_springer_assets_for_profile(
                    [
                        *_cached_springer_scoped_assets(
                            runtime_context,
                            attempt.asset_body_html,
                            attempt.response_url,
                            asset_profile="all",
                            supplementary_html_text=attempt.asset_supplementary_html,
                            source_data_html_text=attempt.asset_source_data_html,
                        ),
                        *[dict(item) for item in attempt.inline_table_assets],
                    ],
                    asset_profile=asset_profile,
                )
                return _springer_html_payload_from_attempt(
                    attempt,
                    trace_events=[fulltext_event("springer", "ok", route="html")],
                    reason="Downloaded full text from the Springer landing page HTML.",
                    extracted_assets=extracted_assets,
                    supplementary=self._supplementary_from_attempt(
                        attempt, runtime_context, html_assets=extracted_assets
                    )
                    if asset_profile == "all"
                    else None,
                )
            raise ProviderFailure(
                _springer_html_failure_code(attempt.diagnostics.reason),
                availability_failure_message(attempt.diagnostics),
                warnings=attempt.warnings,
                trace=attempt.trace,
                diagnostics=self._html_failure_diagnostics(
                    attempt,
                    context=runtime_context,
                    failure_code=attempt.diagnostics.reason,
                    stage="availability",
                ),
            )

        def run_pdf(state: ProviderWaterfallState) -> RawFulltextPayload:
            html_failure = state.last_failure() or ProviderFailure(
                NO_RESULT, "Springer HTML route failed."
            )
            attempt = _springer_fallback_attempt(
                normalized_doi=normalized_doi,
                landing_url=landing_url,
                response_url=str(attempt_context.get("response_url") or landing_url),
                html_text=str(attempt_context.get("html_text") or ""),
                merged_metadata=dict(
                    attempt_context.get("merged_metadata") or metadata
                ),
                attempt=attempt_context["attempt"]
                if isinstance(attempt_context["attempt"], SpringerHtmlAttempt)
                else None,
            )
            try:
                return self._fetch_pdf_payload_from_html_attempt(
                    attempt,
                    html_failure_message=html_failure.message,
                    warnings=[],
                    asset_profile=pdf_asset_profile_from_context(runtime_context),
                    context=runtime_context,
                )
            except PdfFetchFailure as exc:
                propagate_paywall(exc)
                raise ProviderFailure(
                    NO_RESULT,
                    _springer_fulltext_failure_message(
                        html_message=html_failure.message,
                        pdf_message=exc.message,
                    ),
                    diagnostics=FailureDiagnostics(
                        provider="springer", route="direct_pdf", details=exc.details
                    ),
                ) from exc

        return run_provider_waterfall(
            [
                ProviderWaterfallStep(
                    label="html",
                    route_name="direct_html",
                    run=run_html,
                    failure_event=fulltext_event("springer", "fail", route="html"),
                    failure_warning=lambda failure, _state: (
                        _springer_html_unusable_warning(failure)
                    ),
                ),
                ProviderWaterfallStep(
                    label="pdf",
                    route_name="direct_pdf",
                    run=run_pdf,
                    success_events=(
                        fulltext_event("springer", "ok", route=PDF_FALLBACK),
                    ),
                ),
            ],
        )

    def html_to_markdown(
        self,
        html_text: str,
        source_url: str,
        *,
        metadata: Mapping[str, Any],
        context: RuntimeContext,
    ) -> tuple[str, Mapping[str, Any]]:
        extraction_payload = _cached_springer_html_payload(
            context,
            html_text,
            source_url,
        )
        return str(extraction_payload.get(MARKDOWN_TEXT_KEY) or ""), extraction_payload

    def prepare_fetch_result_payload(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        asset_profile: AssetProfile = "none",
        context: RuntimeContext | None = None,
    ) -> PreparedFetchResultPayload:
        context = self._runtime_context(context)
        normalized_doi = normalize_doi(doi)
        if not normalized_doi:
            raise ProviderFailure(
                NOT_SUPPORTED, "Springer direct HTML retrieval requires a DOI."
            )

        landing_url = (
            choose_public_landing_page_url(
                metadata.get("landing_page_url"),
                f"https://doi.org/{urllib.parse.quote(normalized_doi, safe='')}",
            )
            or f"https://doi.org/{urllib.parse.quote(normalized_doi, safe='')}"
        )
        attempt_context: dict[str, Any] = {
            "response_url": landing_url,
            "html_text": "",
            "merged_metadata": dict(metadata),
            "attempt": None,
            "provisional_payload": None,
            "provisional_article": None,
        }

        def run_html(_state: ProviderWaterfallState) -> RawFulltextPayload:
            attempt = self._prepare_html_attempt(
                doi,
                metadata,
                context=context,
                asset_profile=asset_profile,
            )
            attempt_context["attempt"] = attempt
            attempt_context["response_url"] = attempt.response_url
            attempt_context["html_text"] = attempt.html_text
            attempt_context["merged_metadata"] = dict(attempt.merged_metadata)
            extracted_assets = _filter_springer_assets_for_profile(
                [
                    *_cached_springer_scoped_assets(
                        context,
                        attempt.asset_body_html,
                        attempt.response_url,
                        asset_profile="all",
                        supplementary_html_text=attempt.asset_supplementary_html,
                        source_data_html_text=attempt.asset_source_data_html,
                    ),
                    *[dict(item) for item in attempt.inline_table_assets],
                ],
                asset_profile=asset_profile,
            )
            if attempt.diagnostics.accepted:
                html_payload = _springer_html_payload_from_attempt(
                    attempt,
                    trace_events=[fulltext_event("springer", "ok", route="html")],
                    reason="Downloaded full text from the Springer landing page HTML.",
                    extracted_assets=extracted_assets,
                    supplementary=self._supplementary_from_attempt(
                        attempt, context, html_assets=extracted_assets
                    )
                    if asset_profile == "all"
                    else None,
                )
                provisional_article = self.to_article_model(
                    metadata,
                    html_payload,
                    context=context,
                )
                if provisional_article.quality.content_kind == FULLTEXT:
                    return html_payload
                fallback_payload = _springer_html_payload_from_attempt(
                    attempt,
                    trace_events=[fulltext_event("springer", "fail", route="html")],
                    reason=_springer_accepted_html_not_fulltext_message(
                        provisional_article.quality.content_kind
                    ),
                    extracted_assets=extracted_assets,
                )
                attempt_context["provisional_payload"] = fallback_payload
                attempt_context["provisional_article"] = self.to_article_model(
                    metadata,
                    fallback_payload,
                    context=context,
                )
                raise ProviderFailure(
                    NO_RESULT,
                    _springer_accepted_html_not_fulltext_message(
                        provisional_article.quality.content_kind
                    ),
                    warnings=attempt.warnings,
                    trace=attempt.trace,
                    diagnostics=self._html_failure_diagnostics(
                        attempt,
                        context=context,
                        failure_code=NO_RESULT,
                        stage="quality",
                    ),
                )

            failure_code = _springer_html_failure_code(attempt.diagnostics.reason)
            if failure_code != NO_ACCESS:
                provisional_payload = _springer_html_payload_from_attempt(
                    attempt,
                    trace_events=[fulltext_event("springer", "fail", route="html")],
                    reason=availability_failure_message(attempt.diagnostics),
                    extracted_assets=extracted_assets,
                )
                attempt_context["provisional_payload"] = provisional_payload
                attempt_context["provisional_article"] = self.to_article_model(
                    metadata,
                    provisional_payload,
                    context=context,
                )
            raise ProviderFailure(
                failure_code,
                availability_failure_message(attempt.diagnostics),
                warnings=attempt.warnings,
                trace=attempt.trace,
                diagnostics=self._html_failure_diagnostics(
                    attempt,
                    context=context,
                    failure_code=attempt.diagnostics.reason,
                    stage="availability",
                ),
            )

        def final_html_failure(state: ProviderWaterfallState) -> ProviderFailure:
            return (
                state.failure("html")
                or state.last_failure()
                or ProviderFailure(NO_RESULT, "Springer HTML route failed.")
            )

        try:
            raw_payload = run_provider_waterfall(
                [
                    ProviderWaterfallStep(
                        label="html",
                        route_name="direct_html",
                        run=run_html,
                        failure_event=fulltext_event("springer", "fail", route="html"),
                        success_events=(
                            fulltext_event("springer", "ok", route="html"),
                        ),
                        continue_codes=DEFAULT_WATERFALL_CONTINUE_CODES,
                    ),
                ],
                doi=doi,
                metadata=metadata,
                context=context,
                client=self,
                final_failure_factory=final_html_failure,
            )
            return PreparedFetchResultPayload(raw_payload=raw_payload)
        except ProviderFailure as exc:
            propagate_paywall(exc)
            html_failure = exc

        details = html_failure.diagnostics.details
        html_failure_event = trace_event(
            "fulltext",
            "springer_html",
            "fail",
            code=details.get("failure_code") or html_failure.code,
            message=html_failure.message,
            context=TraceContext(
                provider="springer",
                route="html",
                http_status=html_failure.diagnostics.http_status,
                error_category=html_failure.diagnostics.error_category,
                retryable=html_failure.diagnostics.retryable,
                target=details.get("diagnostic_path"),
            ),
        )
        html_failure.trace = [
            replace(
                event,
                code=html_failure_event.code,
                message=html_failure_event.message,
                http_status=html_failure_event.http_status,
                error_category=html_failure_event.error_category,
                retryable=html_failure_event.retryable,
                target=html_failure_event.target,
            )
            if (event.stage, event.component, event.outcome)
            == (
                html_failure_event.stage,
                html_failure_event.component,
                html_failure_event.outcome,
            )
            else event
            for event in html_failure.trace
        ]
        if not any(
            (event.stage, event.component, event.outcome)
            == (
                html_failure_event.stage,
                html_failure_event.component,
                html_failure_event.outcome,
            )
            for event in html_failure.trace
        ):
            html_failure.trace.append(html_failure_event)

        fallback_attempt = _springer_fallback_attempt(
            normalized_doi=normalized_doi,
            landing_url=landing_url,
            response_url=str(attempt_context.get("response_url") or landing_url),
            html_text=str(attempt_context.get("html_text") or ""),
            merged_metadata=dict(attempt_context.get("merged_metadata") or metadata),
            attempt=attempt_context["attempt"]
            if isinstance(attempt_context["attempt"], SpringerHtmlAttempt)
            else None,
        )
        response_url = fallback_attempt.response_url
        html_text = fallback_attempt.html_text
        merged_metadata = dict(fallback_attempt.merged_metadata)
        provisional_payload = attempt_context.get("provisional_payload")
        if isinstance(provisional_payload, RawFulltextPayload):
            provisional_payload.trace = list(html_failure.trace)
        return PreparedFetchResultPayload(
            raw_payload=provisional_payload
            or RawFulltextPayload(
                provider="springer",
                content=ProviderContent(
                    route_kind="html",
                    source_url=response_url,
                    content_type="text/html",
                    body=html_text.encode("utf-8"),
                    route_name="direct_html",
                    merged_metadata=dict(merged_metadata),
                    reason="Springer HTML route was not usable.",
                ),
                trace=list(html_failure.trace),
            ),
            provisional_article=attempt_context.get("provisional_article"),
            context={
                "html_failure": html_failure,
                SPRINGER_FETCH_RESULT_WARNINGS_KEY: list(html_failure.warnings),
                "pdf_attempt": fallback_attempt,
            },
        )

    def maybe_recover_fetch_result_payload(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        prepared: PreparedFetchResultPayload,
        *,
        asset_profile: AssetProfile = "none",
        context: RuntimeContext | None = None,
    ) -> PreparedFetchResultPayload:
        context = self._runtime_context(context)
        html_failure = prepared.context.get("html_failure")
        if not isinstance(html_failure, ProviderFailure):
            return prepared

        warnings = _springer_fetch_result_recovery_warnings(prepared, html_failure)
        pdf_attempt = prepared.context.get("pdf_attempt")
        if not isinstance(pdf_attempt, SpringerHtmlAttempt):
            return prepared

        def run_pdf(_state: ProviderWaterfallState) -> RawFulltextPayload:
            try:
                return self._fetch_pdf_payload_from_html_attempt(
                    pdf_attempt,
                    html_failure_message=html_failure.message,
                    warnings=[],
                    asset_profile=asset_profile,
                    context=context,
                )
            except PdfFetchFailure as exc:
                propagate_paywall(exc)
                raise ProviderFailure(
                    NO_RESULT,
                    _springer_fulltext_failure_message(
                        html_message=html_failure.message,
                        pdf_message=exc.message,
                    ),
                    diagnostics=FailureDiagnostics(
                        provider="springer", route="direct_pdf", details=exc.details
                    ),
                    trace=[
                        trace_event(
                            "fulltext",
                            "springer_pdf_transport",
                            "fail",
                            code=exc.kind,
                            message=exc.message,
                        )
                    ],
                ) from exc

        def final_pdf_failure(state: ProviderWaterfallState) -> ProviderFailure:
            failure = state.failure("pdf") or state.last_failure()
            if failure is None:
                return ProviderFailure(
                    NO_RESULT,
                    "Springer PDF fallback did not run.",
                    warnings=state.warnings,
                )
            return ProviderFailure(
                failure.code,
                failure.message,
                retry_after_seconds=failure.retry_after_seconds,
                missing_env=failure.missing_env,
                warnings=state.warnings,
                trace=state.events,
                diagnostics=failure.diagnostics,
            )

        html_events = list(html_failure.trace)

        try:
            recovered_payload = run_provider_waterfall(
                [
                    ProviderWaterfallStep(
                        label="pdf",
                        route_name="direct_pdf",
                        run=run_pdf,
                        success_events=(
                            fulltext_event("springer", "ok", route=PDF_FALLBACK),
                        ),
                    ),
                ],
                doi=doi,
                metadata=metadata,
                context=context,
                client=self,
                initial_warnings=warnings,
                initial_events=html_events,
                final_failure_factory=final_pdf_failure,
            )
        except ProviderFailure as exc:
            propagate_paywall(exc)
            warnings = list(exc.warnings or warnings)
            extend_unique(warnings, [exc.message])
            if prepared.provisional_article is not None:
                provisional_article = prepared.provisional_article
                if exc.diagnostics.details:
                    provisional_article.diagnostics["pdf_failure"] = (
                        exc.diagnostics.details
                    )
                if provisional_article.quality.content_kind == ABSTRACT_ONLY:
                    provisional_article = _finalize_springer_abstract_only_article(
                        provisional_article,
                        warnings=[
                            *warnings,
                            (
                                "Springer HTML had insufficient main-body evidence, "
                                "and PDF fallback did not return usable full text; returning abstract-only content."
                            ),
                        ],
                    )
                else:
                    extend_unique(provisional_article.quality.warnings, warnings)
                return PreparedFetchResultPayload(
                    raw_payload=prepared.raw_payload,
                    provisional_article=provisional_article,
                    result_warnings=list(provisional_article.quality.warnings),
                    result_trace=merge_trace(
                        prepared.raw_payload.trace,
                        exc.trace,
                        [
                            fulltext_event(
                                "springer", provisional_article.quality.content_kind
                            )
                        ],
                    ),
                )
            combined = combine_provider_failures([("html", html_failure), ("pdf", exc)])
            if (
                exc.code == NO_RESULT
                and html_failure.diagnostics.error_category
                == RequestErrorCategory.CONNECTION_CLOSED
            ):
                combined = combined.with_updates(
                    code=html_failure.code, diagnostics=html_failure.diagnostics
                )
            raise combined from exc

        recovered_payload.trace = merge_trace(
            html_failure.trace,
            [
                event
                for event in recovered_payload.trace
                if event not in html_failure.trace
            ],
        )
        if recovered_payload.content is not None:
            recovered_payload.content.diagnostics["html_failure"] = dict(
                html_failure.diagnostics.details
            )
        return PreparedFetchResultPayload(raw_payload=recovered_payload)

    def should_download_related_assets_for_result(
        self,
        raw_payload: RawFulltextPayload,
        *,
        provisional_article=None,
    ) -> bool:
        return (
            provisional_article is None
            or provisional_article.quality.content_kind == FULLTEXT
        )

    def finalize_fetch_result_article(
        self,
        article,
        *,
        raw_payload,
        provisional_article=None,
        finalize_warnings=None,
    ):
        return finalize_fetch_result_article(
            self,
            article,
            raw_payload=raw_payload,
            provisional_article=provisional_article,
            finalize_warnings=finalize_warnings,
        )

    def asset_download_failure_warning(
        self, exc: ProviderFailure | RequestFailure | OSError
    ) -> str:
        return asset_download_failure_warning(self, exc)

    def to_article_model(
        self,
        metadata: Mapping[str, Any],
        raw_payload: RawFulltextPayload,
        *,
        downloaded_assets: list[Mapping[str, Any]] | None = None,
        asset_failures: list[Mapping[str, Any]] | None = None,
        context: RuntimeContext | None = None,
    ):
        return to_article_model(
            self,
            metadata,
            raw_payload,
            downloaded_assets=downloaded_assets,
            asset_failures=asset_failures,
            context=context,
        )

    def describe_artifacts(
        self,
        raw_payload: RawFulltextPayload,
        *,
        downloaded_assets: list[Mapping[str, Any]] | None = None,
        asset_failures: list[Mapping[str, Any]] | None = None,
    ) -> ProviderArtifacts:
        artifacts = super().describe_artifacts(
            raw_payload,
            downloaded_assets=downloaded_assets,
            asset_failures=asset_failures,
        )
        content = raw_payload.content
        if (
            normalize_text(content.route_kind if content is not None else "").lower()
            != PDF_FALLBACK
        ):
            return artifacts
        pdf_assets = list(content.extracted_assets if content is not None else [])
        return ProviderArtifacts(
            assets=[*list(artifacts.assets), *pdf_assets],
            asset_failures=list(artifacts.asset_failures),
            allow_related_assets="springer_supplementary" in content.diagnostics,
            text_only=not pdf_assets
            and "springer_supplementary" not in content.diagnostics,
            skip_trace=[download_event("springer_assets_skipped_text_only")]
            if not pdf_assets
            else [],
        )


def _empty_body_root(soup: Any) -> bool:
    roots = springer_article_roots(soup)
    return bool(roots and roots[1] and roots[1].css.match(":empty"))


PROVIDER_BUNDLE = ProviderBundle(
    client_factory=SpringerClient,
    catalog=_PROVIDER_DEFINITION.catalog,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        aliases=_PROVIDER_DEFINITION.rules_aliases,
        noise_profile=_PROVIDER_DEFINITION.noise_profile,
        cleanup=ProviderCleanupRules(
            markdown_promo_tokens=SPRINGER_NATURE_MARKDOWN_PROMO_TOKENS,
        ),
        formula=ProviderFormulaRules(
            container_tokens=SPRINGER_NATURE_FORMULA_CONTAINER_TOKENS,
            display_selectors=SPRINGER_NATURE_DISPLAY_FORMULA_SELECTORS,
        ),
        assets=ProviderAssetRules(
            supplementary_text_tokens=SPRINGER_NATURE_SUPPLEMENTARY_TEXT_TOKENS,
        ),
        heading=ProviderHeadingRules(normalizations={"online methods": "Methods"}),
        availability=AvailabilityPolicy(
            empty_body_root=_empty_body_root,
            paywall_gate_selectors=(
                ".c-article-paywall, .c-article-access-provider, "
                ".c-notes:has(.c-preview-message__link)"
            ),
            name="springer_nature",
            overrides=SPRINGER_AVAILABILITY_OVERRIDES,
        ),
    ),
    sources=_PROVIDER_DEFINITION.sources,
)

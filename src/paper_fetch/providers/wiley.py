"""Wiley provider client with browser HTML and official TDM PDF fallbacks."""

from __future__ import annotations

import contextlib
import math
import time
import urllib.parse
from collections.abc import Mapping
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any, cast

from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.landing import REDIRECT_STATUS_CODES
from ..extraction.html.provider_rules import (
    ATYPON_FRONT_MATTER_EXACT_TEXTS,
    ProviderFormulaRules,
    ProviderFrontMatterRules,
    ProviderHtmlRules,
)
from ..failure import FailureDiagnostics
from ..http import (
    PDF_ACCEPT_HEADER,
    PDF_MIME_TYPE,
    HttpRequestPolicy,
    RequestFailure,
    diagnostic_url_payload,
    provider_request_policy,
)
from ..pdf_limits import pdf_max_bytes
from ..provider_catalog import provider_api_url_template
from ..publisher_identity import normalize_doi
from ..quality.access_boundary import propagate_paywall
from ..quality.html_signals import WILEY_SIGNAL_SET
from ..reason_codes import NO_RESULT, NOT_CONFIGURED, OK, PDF_FALLBACK
from ..runtime import RuntimeContext
from ..tracing import fulltext_event, trace_event
from ..utils import normalize_text
from . import _wiley_html
from ._definitions import PROVIDER_DEFINITIONS
from ._pdf_common import (
    PdfFetchFailure,
    PdfFetchResult,
    pdf_asset_output_dir,
    pdf_asset_profile_from_context,
    pdf_fetch_result_assets,
    pdf_fetch_result_from_response,
    pdf_fetch_result_timings,
    pdf_fetch_result_warnings,
)
from ._pdf_http import fetch_pdf_over_http
from ._pdf_request import PdfRequestContext
from ._registry import BrowserAssetPolicy, BrowserPagePolicy, ProviderBundle
from ._waterfall import (
    ProviderWaterfallState,
    WaterfallStep,
    run_provider_waterfall,
)
from ._wiley_asset_policy import (
    _wiley_control,
    activate_wiley_supplement,
    annotate_wiley_preview,
)
from ._wiley_http_review import (
    finish_http_review,
    review_http_status,
)
from ._wiley_page_assets import WileyPageAssetFetcher
from ._wiley_readiness import WILEY_ABSTRACT_PROBE, wiley_abstract_fingerprint
from .base import (
    ProviderContent,
    ProviderFailure,
    ProviderStatusResult,
    RawFulltextPayload,
    build_provider_status_check,
    summarize_capability_status,
)
from .browser_runtime.profile import profile_path
from .browser_runtime.types import BrowserRuntimeConfig
from .browser_workflow import bootstrap as browser_bootstrap
from .browser_workflow import mathjax
from .browser_workflow import pdf_fallback as browser_pdf_fallback
from .browser_workflow.client import BrowserWorkflowClient
from .browser_workflow.fetchers.click import page_link
from .browser_workflow.profile import (
    BrowserWorkflowBootstrapResult,
    ProviderBrowserProfile,
)
from .browser_workflow.shared import BrowserWorkflowDeps

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["wiley"]

_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog

WILEY_TDM_CLIENT_TOKEN_ENV_VAR = "WILEY_TDM_CLIENT_TOKEN"
WILEY_TDM_API_TEMPLATE_NAME = "tdm_pdf"

WILEY_SITE_RULE_OVERRIDES: dict[str, Any] = {
    "candidate_selectors": [
        ".article-section__content",
        ".issue-item__body",
        ".epub-section",
        ".doi-access",
    ],
    "remove_selectors": [
        ".citation-tools",
        ".epub-reference",
        ".article-section__tableofcontents",
        ".publicationHistory",
    ],
    "drop_text": {"Recommended articles"},
}

WILEY_BROWSER_PROFILE = ProviderBrowserProfile(
    catalog=_PROVIDER_SPEC,
)
_NAVIGATION_TIMEOUT_TTL_SECONDS = 60


def _first_candidate_timed_out(bootstrap: BrowserWorkflowBootstrapResult) -> bool:
    if not bootstrap.html_candidates:
        return False
    first = diagnostic_url_payload(bootstrap.html_candidates[0]).get("url_sha256")
    details = bootstrap.html_failure_diagnostics or {}
    for key in ("trace", "browser_runtime_trace"):
        trace = details.get(key)
        if isinstance(trace, Mapping) and any(
            candidate.get("navigation_timed_out")
            and candidate.get("url_sha256") == first
            for candidate in trace.get("candidates", ())
        ):
            return True
    return False


def _fetch_wiley_tdm_pdf_result(
    transport,
    *,
    api_url: str,
    headers: Mapping[str, str],
    artifact_dir=None,
    asset_profile="none",
    asset_output_dir=None,
    expected_identity: Mapping[str, Any] | None = None,
    context: RuntimeContext | None = None,
) -> PdfFetchResult:
    maximum_pdf_bytes = pdf_max_bytes(context.env if context else None)
    route_policy = provider_request_policy(
        "wiley",
        "tdm_pdf",
        base=HttpRequestPolicy(
            max_response_bytes=maximum_pdf_bytes,
            max_compressed_response_bytes=maximum_pdf_bytes,
            stream_pdf=True,
        ),
    )
    active_timeout = int(route_policy.timeout_seconds or 1)
    if context is not None:
        context.initialize_deadline(active_timeout)
        active_timeout = max(
            1,
            int(math.ceil(context.remaining_seconds(active_timeout))),
        )
    request_headers = {"Accept": PDF_ACCEPT_HEADER, **dict(headers)}
    download_started_at = time.perf_counter_ns()
    try:
        response = transport.request(
            "GET",
            api_url,
            headers=request_headers,
            timeout=active_timeout,
            request_policy=route_policy,
        )
    except RequestFailure as exc:
        raise PdfFetchFailure(
            "pdf_download_failed",
            f"Failed to download Wiley API PDF fallback candidate: {exc}",
            details={
                "source_url": api_url,
                "status": exc.status_code,
                "error_category": str(exc.error_category or "") or None,
                "retry_after_seconds": exc.retry_after_seconds,
            },
        ) from exc

    download_ms = (time.perf_counter_ns() - download_started_at) / 1_000_000
    response_headers = {
        str(key).lower(): str(value)
        for key, value in (response.get("headers") or {}).items()
    }
    final_url = str(response.get("url") or api_url)
    location = normalize_text(response_headers.get("location"))
    if int(response.get("status_code") or 0) in REDIRECT_STATUS_CODES and location:
        redirected_url = urllib.parse.urljoin(api_url, location)
        result = fetch_pdf_over_http(
            transport,
            [redirected_url],
            headers=request_headers,
            artifact_dir=artifact_dir,
            asset_profile=asset_profile,
            asset_output_dir=asset_output_dir,
            allow_pdf_only=True,
            request=PdfRequestContext.for_http(
                "wiley", runtime=context, expected_identity=expected_identity
            ),
        )
        download_ms += result.diagnostics["download_ms"]
    else:
        result = pdf_fetch_result_from_response(
            response,
            context=context,
            artifact_dir=artifact_dir,
            asset_profile=asset_profile,
            asset_output_dir=asset_output_dir,
            source_url=api_url,
            final_url=final_url,
            not_pdf_message="Wiley API PDF fallback did not return a PDF file.",
            allow_pdf_only=True,
            expected_identity=expected_identity,
        )

    return replace(
        result, diagnostics={**result.diagnostics, "download_ms": round(download_ms, 3)}
    )


class WileyClient(BrowserWorkflowClient):
    separate_discovery_failures = True
    name = _PROVIDER_SPEC.name
    profile = WILEY_BROWSER_PROFILE

    def __init__(
        self,
        transport,
        env: Mapping[str, str],
        deps: BrowserWorkflowDeps | None = None,
    ) -> None:
        super().__init__(transport, env, deps=deps)
        self.tdm_client_token = str(
            self.env.get(WILEY_TDM_CLIENT_TOKEN_ENV_VAR, "")
        ).strip()

    def _tdm_api_url(self, doi: str) -> str:
        template = provider_api_url_template(self.name, WILEY_TDM_API_TEMPLATE_NAME)
        if template is None:
            raise ProviderFailure(
                NOT_CONFIGURED,
                "Wiley TDM API URL template is not declared in provider catalog.",
            )
        return template.format(doi=urllib.parse.quote(doi, safe=""))

    _browser_asset_image_fetcher = WileyPageAssetFetcher

    def _tdm_api_headers(self) -> dict[str, str]:
        return {
            "Wiley-TDM-Client-Token": self.tdm_client_token,
            "User-Agent": self.user_agent,
        }

    def probe_status(self) -> ProviderStatusResult:
        browser_status = self.deps.probe_runtime_status(self.env, provider=self.name)
        token_configured = bool(self.tdm_client_token)
        browser_ready = bool(browser_status.checks) and all(
            check.status == OK for check in browser_status.checks
        )
        return summarize_capability_status(
            self.name,
            official_provider=self.official_provider,
            checks=[
                *browser_status.checks,
                build_provider_status_check(
                    "tdm_api_token",
                    OK if token_configured or browser_ready else NOT_CONFIGURED,
                    (
                        "Wiley TDM API client token is configured."
                        if token_configured
                        else (
                            "Wiley TDM API client token is optional when the browser workflow runtime is ready."
                            if browser_ready
                            else (
                                f"{WILEY_TDM_CLIENT_TOKEN_ENV_VAR} enables the official Wiley PDF lane when browser PDF fallback "
                                "is unavailable."
                            )
                        )
                    ),
                    missing_env=[]
                    if token_configured or browser_ready
                    else [WILEY_TDM_CLIENT_TOKEN_ENV_VAR],
                    details={"env_var": WILEY_TDM_CLIENT_TOKEN_ENV_VAR},
                ),
            ],
        )

    def _fetch_html(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        context: RuntimeContext,
        runtime_config: BrowserRuntimeConfig | None,
        timeout_key: tuple[Path, str] | None,
    ) -> BrowserWorkflowBootstrapResult:
        timeouts = (
            context.batch_providers.wiley_navigation_timeouts
            if context.batch_providers
            else None
        )
        result = browser_bootstrap.bootstrap_browser_workflow(
            self,
            doi,
            metadata,
            allow_runtime_failure=True,
            context=context,
            **(
                {"runtime_config": runtime_config} if runtime_config is not None else {}
            ),
        )
        if (
            timeout_key is not None
            and timeouts is not None
            and result.html_payload is None
            and _first_candidate_timed_out(result)
        ):
            timeouts[timeout_key] = time.monotonic() + _NAVIGATION_TIMEOUT_TTL_SECONDS
        return result

    def _fetch_tdm_pdf(
        self,
        bootstrap: BrowserWorkflowBootstrapResult,
        metadata: Mapping[str, Any],
        context: RuntimeContext,
    ) -> RawFulltextPayload:
        if not self.tdm_client_token:
            raise ProviderFailure(
                NOT_CONFIGURED,
                f"Wiley TDM API PDF fallback is not configured because {WILEY_TDM_CLIENT_TOKEN_ENV_VAR} is missing.",
                missing_env=[WILEY_TDM_CLIENT_TOKEN_ENV_VAR],
            )

        api_url = self._tdm_api_url(bootstrap.normalized_doi)
        try:
            effective_asset_profile = pdf_asset_profile_from_context(context)
            pdf_result = _fetch_wiley_tdm_pdf_result(
                self.transport,
                api_url=api_url,
                headers=self._tdm_api_headers(),
                artifact_dir=(bootstrap.runtime.artifact_dir / "pdf_api_fallback")
                if bootstrap.runtime is not None
                else None,
                asset_profile=effective_asset_profile,
                asset_output_dir=pdf_asset_output_dir(
                    context,
                    asset_profile=effective_asset_profile,
                    doi=bootstrap.normalized_doi,
                ),
                expected_identity={
                    "doi": bootstrap.normalized_doi,
                    "title": metadata.get("title"),
                },
                context=context,
            )
        except PdfFetchFailure as exc:
            propagate_paywall(exc)
            raise ProviderFailure(
                NO_RESULT,
                exc.message,
                diagnostics=FailureDiagnostics(
                    route="pdf_api",
                    stage="download",
                    http_status=exc.details.get("status"),
                    error_category=exc.kind,
                    retryable=True,
                    details=exc.details,
                ),
            ) from exc

        return RawFulltextPayload(
            provider=self.name,
            content=ProviderContent(
                route_kind=PDF_FALLBACK,
                source_url=pdf_result.final_url,
                content_type=PDF_MIME_TYPE,
                body=pdf_result.pdf_source,
                markdown_text=pdf_result.markdown_text,
                diagnostics={
                    PDF_FALLBACK: pdf_fetch_result_timings(pdf_result),
                    **(
                        {"html_failure": dict(bootstrap.html_failure_diagnostics)}
                        if bootstrap.html_failure_diagnostics
                        else {}
                    ),
                },
                extracted_assets=pdf_fetch_result_assets(pdf_result),
                needs_local_copy=True,
            ),
            warnings=pdf_fetch_result_warnings(pdf_result),
            trace=(
                [
                    trace_event(
                        "fulltext",
                        f"{self.name}_html",
                        "fail",
                        code=bootstrap.html_failure_reason,
                        message=bootstrap.html_failure_message,
                    )
                ]
                if bootstrap.html_failure_reason
                else []
            ),
        )

    def _fetch_browser_pdf(
        self,
        bootstrap: BrowserWorkflowBootstrapResult,
        metadata: Mapping[str, Any],
        context: RuntimeContext,
    ) -> RawFulltextPayload:
        if bootstrap.runtime is None:
            raise ProviderFailure(
                NOT_CONFIGURED,
                bootstrap.runtime_failure.message
                if bootstrap.runtime_failure is not None
                else "Wiley browser runtime is not configured.",
                missing_env=bootstrap.runtime_failure.missing_env
                if bootstrap.runtime_failure is not None
                else [],
            )
        try:
            return browser_pdf_fallback.fetch_seeded_browser_pdf_payload(
                provider=self.name,
                doi=bootstrap.normalized_doi,
                expected_title=metadata.get("title"),
                runtime=bootstrap.runtime,
                pdf_candidates=bootstrap.pdf_candidates,
                html_candidates=bootstrap.html_candidates,
                landing_page_url=bootstrap.landing_page_url,
                browser_context_seed=bootstrap.browser_context_seed,
                html_failure_reason=bootstrap.html_failure_reason,
                html_failure_message=bootstrap.html_failure_message,
                html_failure_diagnostics=bootstrap.html_failure_diagnostics,
                warnings=[],
                success_events=[],
                success_warning=(
                    "Full text was extracted from the Wiley publisher PDF/ePDF fallback after the HTML path was not usable."
                ),
                artifact_subdir="browser_pdf_fallback",
                context=context,
                deps=self.deps,
            )
        except PdfFetchFailure as exc:
            propagate_paywall(exc)
            raise ProviderFailure(
                NO_RESULT,
                exc.message,
                trace=[
                    trace_event(
                        "fulltext",
                        "wiley_pdf_transport",
                        "fail",
                        code=exc.kind,
                        message=exc.message,
                    )
                ],
            ) from exc

    def _final_failure(
        self, bootstrap: BrowserWorkflowBootstrapResult, state: ProviderWaterfallState
    ) -> ProviderFailure:
        api_failure = state.failure("pdf_api")
        browser_failure = state.failure("browser_pdf")
        failure_parts = [
            f"HTML failure: {bootstrap.html_failure_message or 'wiley HTML route failed.'}"
        ]
        if browser_failure is not None:
            failure_parts.append(
                f"Wiley browser PDF failure: {browser_failure.message}"
            )
        elif bootstrap.runtime is None and bootstrap.runtime_failure is not None:
            failure_parts.append(
                f"Wiley browser PDF failure: {bootstrap.runtime_failure.message}"
            )
        if api_failure is not None:
            failure_parts.append(f"Wiley API PDF failure: {api_failure.message}")

        missing_env: list[str] = []
        if bootstrap.runtime is None and bootstrap.runtime_failure is not None:
            missing_env.extend(bootstrap.runtime_failure.missing_env)
        if (
            bootstrap.runtime is None
            and not self.tdm_client_token
            and WILEY_TDM_CLIENT_TOKEN_ENV_VAR not in missing_env
        ):
            missing_env.append(WILEY_TDM_CLIENT_TOKEN_ENV_VAR)

        return ProviderFailure(
            NOT_CONFIGURED
            if bootstrap.runtime is None and not self.tdm_client_token
            else self._html_failure_code(bootstrap.html_failure_reason),
            f"{self.name} full text could not be retrieved. " + " ".join(failure_parts),
            missing_env=missing_env,
            warnings=state.warnings,
            trace=(
                [
                    *(state.events or []),
                    *(
                        [
                            trace_event(
                                "fulltext",
                                f"{self.name}_html",
                                "fail",
                                code=bootstrap.html_failure_reason,
                                message=bootstrap.html_failure_message,
                            )
                        ]
                        if bootstrap.html_failure_reason
                        else []
                    ),
                ]
            ),
        )

    def fetch_raw_fulltext(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        context = self._runtime_context(context)
        timeouts = (
            context.batch_providers.wiley_navigation_timeouts
            if context.batch_providers
            else None
        )
        timeout_key = None
        runtime_config: BrowserRuntimeConfig | None = None
        tdm_first = False
        normalized_doi = normalize_doi(doi) or ""
        if (
            timeouts is not None
            and self.tdm_client_token
            and context.asset_profile == "none"
            and normalized_doi
        ):
            candidates = self.html_candidates(normalized_doi, metadata)
            host = urllib.parse.urlsplit(candidates[0]).hostname if candidates else None
            if host:
                # The normal bootstrap records configuration failures.
                with contextlib.suppress(ProviderFailure):
                    runtime_config = self.deps.load_runtime_config(
                        self.env, provider=self.name, doi=normalized_doi
                    )
                if runtime_config is not None:
                    timeout_key = (profile_path(runtime_config), host)
                    tdm_first = timeouts.get(timeout_key, 0.0) > time.monotonic()

        bootstrap = (
            BrowserWorkflowBootstrapResult(
                normalized_doi=normalized_doi,
                runtime=runtime_config,
                landing_page_url=None,
                html_candidates=[],
                pdf_candidates=[],
            )
            if tdm_first
            else self._fetch_html(doi, metadata, context, runtime_config, timeout_key)
        )
        if bootstrap.html_payload is not None:
            return bootstrap.html_payload

        initial_warnings: list[str] = []
        if not tdm_first:
            if self.tdm_client_token:
                next_route = "Wiley TDM API PDF fallback first"
            elif bootstrap.runtime is not None:
                next_route = "Wiley publisher PDF/ePDF fallback"
            else:
                next_route = "Wiley TDM API PDF fallback"
            initial_warnings.append(
                f"{self.name} HTML route was not usable "
                f"({bootstrap.html_failure_reason or 'html_failed'}); attempting {next_route}."
            )
        if bootstrap.runtime is None and bootstrap.runtime_failure is not None:
            initial_warnings.append(
                f"Wiley browser PDF/ePDF fallback was not attempted because {bootstrap.runtime_failure.message}"
            )

        def browser_failure_warning(
            failure: ProviderFailure, _state: ProviderWaterfallState
        ) -> str:
            return (
                f"Wiley publisher PDF/ePDF fallback was not usable ({failure.message})."
            )

        def tdm_failure_warning(
            failure: ProviderFailure, _state: ProviderWaterfallState
        ) -> str:
            if tdm_first:
                return f"Wiley TDM API PDF was not usable ({failure.message}); attempting browser HTML."
            if failure.code == NOT_CONFIGURED:
                return failure.message
            suffix = (
                "; attempting Wiley browser PDF/ePDF fallback."
                if bootstrap.runtime is not None
                else "."
            )
            return (
                f"Wiley TDM API PDF fallback was not usable ({failure.message}){suffix}"
            )

        def run_html(_state: ProviderWaterfallState) -> RawFulltextPayload:
            nonlocal bootstrap
            bootstrap = self._fetch_html(
                doi, metadata, context, runtime_config, timeout_key
            )
            if bootstrap.html_payload is not None:
                return bootstrap.html_payload
            raise ProviderFailure(
                self._html_failure_code(bootstrap.html_failure_reason),
                bootstrap.html_failure_message or "Wiley browser HTML was not usable.",
                trace=[
                    trace_event(
                        "fulltext",
                        f"{self.name}_html",
                        "fail",
                        code=bootstrap.html_failure_reason,
                        message=bootstrap.html_failure_message,
                    )
                ],
            )

        browser_step = WaterfallStep(
            label="browser_pdf",
            route_name="browser_pdf",
            run=lambda _: self._fetch_browser_pdf(bootstrap, metadata, context),
            failure_event=fulltext_event(self.name, "fail", route="pdf_browser"),
            success_events=(
                fulltext_event(self.name, "ok", route="pdf_browser"),
                fulltext_event(self.name, "ok", route=PDF_FALLBACK),
            ),
            failure_warning=browser_failure_warning,
            condition=lambda _state: bootstrap.runtime is not None,
        )
        api_step = WaterfallStep(
            label="pdf_api",
            route_name="tdm_pdf",
            run=lambda _: self._fetch_tdm_pdf(bootstrap, metadata, context),
            failure_event=fulltext_event(self.name, "fail", route="pdf_api"),
            success_events=(
                fulltext_event(self.name, "ok", route="pdf_api"),
                fulltext_event(self.name, "ok", route=PDF_FALLBACK),
            ),
            continue_codes=(NO_RESULT, NOT_CONFIGURED),
            failure_warning=tdm_failure_warning,
            success_warning=(
                "Full text was extracted from the Wiley TDM API PDF."
                if tdm_first
                else "Full text was extracted from the Wiley TDM API PDF fallback after the HTML path was not usable."
            ),
        )
        if tdm_first:
            steps = [
                api_step,
                WaterfallStep(
                    label="html",
                    route_name="browser_html",
                    run=run_html,
                    failure_event=fulltext_event(self.name, "fail", route="html"),
                ),
                browser_step,
            ]
        elif bootstrap.runtime is None:
            steps = [api_step]
        elif self.tdm_client_token:
            steps = [api_step, browser_step]
        else:
            steps = [browser_step, api_step]

        # Recover only source-confirmed public material when every permitted PDF
        # route has failed. The waterfall keeps failure traces and validates DOI.
        steps.append(
            WaterfallStep(
                label="retained_html",
                route_name="browser_html",
                condition=lambda _state: bootstrap.partial_html_payload is not None,
                run=lambda _state: cast(
                    RawFulltextPayload, bootstrap.partial_html_payload
                ),
            )
        )
        return run_provider_waterfall(
            steps,
            doi=doi,
            metadata=metadata,
            client=self,
            initial_warnings=initial_warnings,
            initial_events=[]
            if tdm_first
            else [fulltext_event(self.name, "fail", route="html")],
            final_failure_factory=lambda state: self._final_failure(bootstrap, state),
        )


class _WileyPagePolicy(BrowserPagePolicy):
    def readiness_probe(self, args, doi, response_url):
        normalized = normalize_doi(doi)
        if not normalized:
            return None
        args["doi"] = normalized
        previous = None

        def stable(payload):
            nonlocal previous
            current = (
                wiley_abstract_fingerprint(
                    payload, doi=normalized, response_url=response_url
                )
                if isinstance(payload, Mapping)
                else None
            )
            matched = current is not None and current == previous
            previous = current
            return matched

        return stable

    finish_body = staticmethod(_wiley_html.complete_article)
    review_status = staticmethod(review_http_status)

    def record_failure(self, details, trace):
        details.setdefault("trace", trace)


class _WileyAssetPolicy(BrowserAssetPolicy):
    def review_figure_response(self, response, content_type, body, block_reason):
        from ..extraction.image_payloads import image_mime_type_from_bytes

        image_type = image_mime_type_from_bytes(body)
        if image_type and response.get("dimensions"):
            if image_type != content_type:
                headers = {
                    key: value
                    for key, value in (response.get("headers") or {}).items()
                    if key.lower() != "content-type"
                }
                response.diagnostics["headers"] = {
                    **headers,
                    "content-type": image_type,
                }
        elif not block_reason:
            block_reason = (
                "Wiley image has no measurable dimensions or image signature."
            )
        return block_reason

    click_failure_prefix = "wiley_supplement"
    retry_supplements = False


PROVIDER_BUNDLE = ProviderBundle(
    owns_attachment_inventory=True,
    attachment_role=_wiley_html.attachment_role,
    unavailable_material=_wiley_html.unavailable_material,
    material_fields=_wiley_html.material_fields,
    browser_page_policy=_WileyPagePolicy(
        prepare_article_links=_wiley_html.prepare_article_links,
        include_article_details=_wiley_html.include_details,
        extract_source_markdown=_wiley_html.extract_source_markdown,
        prepare_browser_page=mathjax.prepare_browser_page,
        body_selectors=(
            ".article-section__content.en.main",
            "section.article-section__content",
            ".article-section__content",
        ),
        snapshot="main",
        body_probe=WILEY_ABSTRACT_PROBE,
        capture_document=_wiley_html.capture_document,
        finish_http_review=finish_http_review,
    ),
    browser_asset_policy=_WileyAssetPolicy(
        degrade_figure_preview_fallback=True,
        figure_page_discovery=False,
        supplement_link=partial(page_link, select=_wiley_control),
        supplement_activate=activate_wiley_supplement,
        click_supplements="serial",
        annotate_preview=annotate_wiley_preview,
        small_formula_images=True,
        target_match_kinds=("figure",),
        image_navigation="wait_target",
    ),
    client_factory=WileyClient,
    catalog=_PROVIDER_SPEC,
    html_rules=ProviderHtmlRules(
        figure_captions="figcaption, .figure__caption-text",
        license_scope=".article-citation .doi-access-wrapper",
        name=_PROVIDER_DEFINITION.rules_name,
        formula=ProviderFormulaRules(
            container_tokens=("fallback__mathequation",),
        ),
        availability=AvailabilityPolicy(
            paywall_entitlement_signals=("wiley_access_no",),
            site_rule_overrides=WILEY_SITE_RULE_OVERRIDES,
            datalayer_signal_set=WILEY_SIGNAL_SET,
        ),
        front_matter=ProviderFrontMatterRules(
            exact_texts=ATYPON_FRONT_MATTER_EXACT_TEXTS,
        ),
    ),
)

"""IEEE Xplore direct HTML provider client."""

from __future__ import annotations

import re
import tempfile
from collections.abc import Mapping
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

from ..browser_runtime_policy import selected_backend
from ..config import build_browser_user_agent, build_publisher_user_agent
from ..extraction.html import decode_html
from ..extraction.html.availability_policy import AvailabilityPolicy, LandingIdentity
from ..extraction.html.provider_rules import ProviderHtmlRules
from ..extraction.html.signals import summarize_visible_html
from ..http import (
    DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
    PDF_MIME_TYPE,
    HttpRequestPolicy,
    HttpTransport,
    RequestFailure,
    redact_url_for_diagnostics,
)
from ..http.body import FULLTEXT_MAX_RESPONSE_BYTES
from ..http.headers import header_value
from ..metadata.types import ProviderMetadata
from ..models.schema import AssetProfile
from ..publisher_identity import normalize_doi
from ..quality.access_boundary import propagate_paywall, raise_for_paywall
from ..quality.html_signals import (
    IEEE_AVAILABILITY_OVERRIDES,
    IEEE_TEXT_MARKER_SIGNAL_SET,
)
from ..reason_codes import (
    ABSTRACT_ONLY,
    NO_RESULT,
    NOT_SUPPORTED,
    OK,
    PDF_FALLBACK,
)
from ..runtime import RuntimeContext
from ..timeouts import DEFAULT_ARTICLE_AUXILIARY_TIMEOUT_SECONDS
from ..tracing import TraceEvent, fulltext_event
from ..utils import dedupe_normalized, empty_asset_results, normalize_text
from . import _ieee_browser_html as ieee_browser_html
from . import _ieee_html as ieee_html
from . import _ieee_landing as ieee_landing
from . import _ieee_metadata as ieee_metadata
from . import _ieee_recovery_policy as ieee_recovery_policy
from . import _ieee_supplementary as ieee_supplementary
from . import _ieee_url as ieee_url
from ._definitions import PROVIDER_DEFINITIONS
from ._ieee_asset_recovery import annotate_ieee_preview
from ._ieee_html_payload import build_ieee_html_payload
from ._ieee_html_rules import IEEE_SITE_RULE_OVERRIDES
from ._ieee_metadata import _parse_landing_metadata
from ._ieee_pdf import handle_stamp_pdf
from ._ieee_routes import landing_route_name
from ._ieee_supplement_click import find_ieee_missing_link, media_control_matches
from ._payloads import (
    build_provider_payload,
    pdf_fallback_artifacts,
)
from ._payloads import (
    provider_failure_diagnostics as _provider_failure_diagnostics,
)
from ._pdf_browser import fetch_pdf_with_browser
from ._pdf_common import (
    PdfFetchFailure,
    pdf_asset_output_dir,
    pdf_asset_profile_from_context,
    pdf_fetch_result_assets,
    pdf_fetch_result_warnings,
)
from ._pdf_http import fetch_pdf_over_http
from ._pdf_request import PdfRequestContext
from ._registry import BrowserAssetPolicy, BrowserPagePolicy, ProviderBundle
from ._waterfall import (
    DEFAULT_WATERFALL_CONTINUE_CODES,
    ProviderWaterfallState,
    WaterfallStep,
    run_provider_waterfall,
)
from .base import (
    ProviderClient,
    ProviderContent,
    ProviderFailure,
    ProviderStatusResult,
    build_provider_status_check,
    combine_provider_failures,
    map_request_failure,
    summarize_capability_status,
)
from .base import (
    RawFulltextPayload as _RawFulltextPayload,
)
from .browser_runtime import api as browser_api
from .browser_runtime.seed import merge_browser_context_seeds
from .browser_runtime.types import fulltext_browser_config
from .browser_workflow.fetchers.click import page_link, visible_control

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["ieee"]

__all__ = ["IeeeClient"]


def _pdf_failure_diagnostics(failure: PdfFetchFailure | None) -> dict[str, Any] | None:
    if failure is None:
        return None
    diagnostics: dict[str, Any] = {"kind": failure.kind, "message": failure.message}
    if failure.details:
        diagnostics["details"] = dict(failure.details)
    return diagnostics


_ieee_pdf_browser_recovery_allowed = ieee_recovery_policy.pdf_browser_recovery_allowed
_ieee_html_browser_recovery_allowed = ieee_recovery_policy.html_browser_recovery_allowed


class IeeeClient(ProviderClient):
    name = "ieee"

    def replay_source(self, bundle, context):
        import json

        if bundle.info["representation"] != "html":
            return super().replay_source(bundle, context)
        from ..source_snapshot import SourceInputs
        from ._ieee_html_payload import apply_multimedia, build_ieee_html_payload
        from ._ieee_metadata import (
            IeeeLandingAttempt,
            _merge_ieee_metadata,
            replay_references,
        )
        from ._ieee_supplementary import register_multimedia

        info = bundle.info
        assert bundle.primary is not None
        params = info["parameters"]
        landing = json.loads(bundle.resources["landing.json"])
        url = params["landing_url"]
        metadata = _merge_ieee_metadata(bundle.metadata, landing, url)
        metadata["doi"] = metadata.get("doi") or info["doi"]
        metadata["article_number"] = metadata["articleNumber"] = params[
            "article_number"
        ]
        if pages := bundle.resources.get("references.json"):
            if references := replay_references(
                json.loads(pages), params["reference_count"]
            ):
                metadata["references"] = references
        attempt = IeeeLandingAttempt(
            normalized_doi=info["doi"],
            landing_url=url,
            response_url=url,
            html_text="",
            merged_metadata=metadata,
            article_number=params["article_number"],
            landing_metadata=landing,
            source_inputs=SourceInputs(
                parameters=dict(params),
                resources={
                    name: body
                    for name, body in bundle.resources.items()
                    if name in {"landing.json", "references.json", "multimedia.json"}
                },
            ),
        )
        payload = build_ieee_html_payload(
            provider_name="ieee",
            landing_attempt=attempt,
            context=context,
            html_text=bundle.primary.decode(info["charset"]),
            source_url=info["source_url"],
            requested_url=params["requested_url"],
            response_status=200,
            response_headers={},
            browser_context_seed={},
            reason="Re-extracted IEEE source.",
            source_bytes=bundle.primary,
            browser_diagnostics={} if info["route_name"] == "browser_html" else None,
        )
        if multimedia := bundle.resources.get("multimedia.json"):
            apply_multimedia(
                payload,
                register_multimedia(
                    json.loads(multimedia),
                    params["multimedia_url"],
                    raw_body=multimedia,
                    inputs=payload.content.source_inputs,
                ),
            )
        return payload

    def cached_material_index(self, doi, context):
        return context.get_session_cache(("ieee-supplementary", doi), copy_value=False)

    def supplementary_index(self, doi, metadata, context, *, download):
        from ._ieee_supplementary import _ieee_index

        return _ieee_index(self, doi, metadata, context, download=download)

    def resolve_retained_materials(self, bundle, result):
        if bundle.info["parameters"].get("multimedia_url") and not bundle.resources.get(
            "multimedia.json"
        ):
            result.discovery_failures.append(
                {"kind": "supplementary", "reason": "source_entry_missing"}
            )

    def __init__(self, transport: HttpTransport, env: Mapping[str, str]) -> None:
        self.transport = transport
        self.env = dict(env)
        self.user_agent = build_publisher_user_agent(env)
        self.browser_user_agent = build_browser_user_agent(env)

    def probe_status(self) -> ProviderStatusResult:
        browser_status = browser_api.probe_runtime_status(
            self.env,
            provider=self.name,
        )
        return summarize_capability_status(
            self.name,
            official_provider=self.official_provider,
            checks=[
                build_provider_status_check(
                    "html_route",
                    OK,
                    "IEEE Xplore direct REST HTML and selected-browser HTML fallback routes are available when the article exposes ml_html/full HTML.",
                    details={"mode": "direct_rest_html_or_selected_browser_html"},
                ),
                build_provider_status_check(
                    "browser_fallback",
                    OK,
                    (
                        "IEEE direct routes remain available; selected-browser recovery "
                        f"is {browser_status.status}."
                    ),
                    details={
                        "backend": selected_backend(provider=self.name),
                        "fallback_status": browser_status.status,
                        "fallback_available": browser_status.available,
                        "notes": list(browser_status.notes),
                        "checks": [check.to_dict() for check in browser_status.checks],
                    },
                ),
                build_provider_status_check(
                    PDF_FALLBACK,
                    OK,
                    "IEEE Xplore PDF fallback is available when direct HTTP or a seeded browser returns a real PDF payload; body/all asset requests can save exported PDF images when artifacts are enabled.",
                    details={"mode": "direct_http_pdf_or_seeded_browser_pdf"},
                ),
            ],
        )

    def _landing_headers(self) -> dict[str, str]:
        return {
            "Accept": "text/html,application/xhtml+xml",
            "User-Agent": self.user_agent,
        }

    def _rest_headers(self, document_url: str) -> dict[str, str]:
        return {
            "Accept": "application/json, text/plain, */*",
            "Referer": document_url,
            "User-Agent": self.user_agent,
            "x-security-request": "required",
        }

    def _document_url(self, article_number: str) -> str:
        return ieee_url.IEEE_DOCUMENT_URL_TEMPLATE.format(article_number=article_number)

    def _rest_url(self, article_number: str) -> str:
        return ieee_url.IEEE_REST_URL_TEMPLATE.format(article_number=article_number)

    def _multimedia_url(self, article_number: str) -> str:
        return ieee_url.IEEE_MULTIMEDIA_URL_TEMPLATE.format(
            article_number=article_number
        )

    def _multimedia_headers(self, document_url: str) -> dict[str, str]:
        headers = self._rest_headers(document_url)
        headers.update(
            {
                "Origin": ieee_url.IEEE_BASE_URL,
                "X-Requested-With": "XMLHttpRequest",
                "cache-http-response": "true",
                "Pragma": "no-cache",
                "Cache-Control": "no-store",
            }
        )
        return headers

    def _fetch_reference_metadata(
        self,
        article_number: str,
        document_url: str,
        *,
        expected_count: int = 0,
        pages=None,
    ) -> list[dict[str, str | None]]:
        return ieee_metadata.fetch_ieee_reference_metadata(
            self.transport,
            article_number,
            headers=self._rest_headers(document_url),
            timeout=DEFAULT_ARTICLE_AUXILIARY_TIMEOUT_SECONDS,
            decode_body=decode_html,
            expected_count=expected_count,
            pages=pages,
        )

    def _fetch_multimedia_assets(
        self, landing_attempt: ieee_metadata.IeeeLandingAttempt
    ) -> list[dict[str, str]]:
        if not landing_attempt.article_number:
            return []
        document_url = self._document_url(landing_attempt.article_number)
        return ieee_supplementary.fetch_ieee_multimedia_assets(
            self.transport,
            landing_attempt,
            multimedia_url=self._multimedia_url(landing_attempt.article_number),
            headers=self._multimedia_headers(document_url),
            timeout=DEFAULT_ARTICLE_AUXILIARY_TIMEOUT_SECONDS,
        )

    def fetch_metadata(self, query: Mapping[str, str | None]) -> ProviderMetadata:
        raise ProviderFailure(
            NOT_SUPPORTED,
            "IEEE publisher metadata is read from the Xplore landing page during full-text retrieval; routing relies on Crossref metadata.",
        )

    def _fetch_landing_attempt(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        context: RuntimeContext | None = None,
    ) -> ieee_metadata.IeeeLandingAttempt:
        return ieee_landing.fetch_ieee_landing_attempt(
            self,
            doi,
            metadata,
            context=context,
        )

    def _fetch_dynamic_html_payload(
        self,
        landing_attempt: ieee_metadata.IeeeLandingAttempt,
        *,
        context: RuntimeContext | None = None,
    ) -> _RawFulltextPayload:
        article_number = landing_attempt.article_number
        document_url = self._document_url(article_number)
        rest_url = self._rest_url(article_number)
        try:
            response = self.transport.request(
                "GET",
                rest_url,
                headers=self._rest_headers(document_url),
                timeout=DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
                retry_on_transient=True,
                request_policy=HttpRequestPolicy(
                    max_response_bytes=FULLTEXT_MAX_RESPONSE_BYTES,
                    cooldown_scope="provider:ieee:rest_html",
                    body_access_provider="ieee",
                ),
            )
        except RequestFailure as exc:
            raise_for_paywall(
                exc.body,
                metadata=landing_attempt.merged_metadata,
                source_url=str(exc.url or rest_url),
                provider=self.name,
            )
            raise map_request_failure(exc) from exc
        response_url = ieee_url._absolute_ieee_url(
            str(response.get("url") or rest_url), rest_url
        )
        body = bytes(response.get("body") or b"")
        html_text = decode_html(
            body,
            content_type=header_value(response.get("headers"), "content-type"),
        )
        raise_for_paywall(
            html_text,
            metadata=landing_attempt.merged_metadata,
            source_url=response_url,
            provider=self.name,
        )
        return build_ieee_html_payload(
            provider_name=self.name,
            landing_attempt=landing_attempt,
            context=context,
            html_text=html_text,
            source_bytes=body,
            source_url=response_url,
            requested_url=rest_url,
            response_status=int(response.get("status_code") or 0) or None,
            response_headers=response.get("headers"),
            browser_context_seed=landing_attempt.browser_context_seed,
            reason="Downloaded full text from the IEEE Xplore dynamic HTML route.",
        )

    def _fetch_browser_html_payload(
        self,
        landing_attempt: ieee_metadata.IeeeLandingAttempt,
        *,
        direct_html_failure: ProviderFailure | None,
        context: RuntimeContext,
    ) -> _RawFulltextPayload:
        article_number = landing_attempt.article_number
        runtime_config = browser_api.load_runtime_config(
            context.env if context.env is not None else self.env,
            provider=self.name,
            doi=landing_attempt.normalized_doi,
        )
        return ieee_browser_html.fetch_ieee_browser_html_payload(
            provider_name=self.name,
            browser_user_agent=self.browser_user_agent,
            landing_attempt=landing_attempt,
            document_url=self._document_url(article_number),
            rest_url=self._rest_url(article_number),
            direct_html_failure=direct_html_failure,
            context=context,
            runtime_config=fulltext_browser_config(runtime_config),
        )

    def _fetch_pdf_payload(
        self,
        landing_attempt: ieee_metadata.IeeeLandingAttempt,
        *,
        warnings: list[str],
        context: RuntimeContext,
        html_trace_events: list[TraceEvent] | None = None,
    ) -> _RawFulltextPayload:
        document_url = self._document_url(landing_attempt.article_number)
        candidates = ieee_url._pdf_candidates(landing_attempt)
        headers = {
            "User-Agent": self.user_agent,
            "Referer": document_url,
        }
        artifact_dir = (
            context.download_dir / "ieee_pdf_fallback"
            if context.download_dir is not None
            and context.artifact_store is not None
            and context.artifact_store.allows_auxiliary_artifacts
            else None
        )
        effective_asset_profile = pdf_asset_profile_from_context(context)
        asset_output_dir = pdf_asset_output_dir(
            context,
            asset_profile=effective_asset_profile,
            doi=landing_attempt.normalized_doi,
        )
        direct_failure: PdfFetchFailure | None = None
        try:
            pdf_result = fetch_pdf_over_http(
                self.transport,
                candidates,
                headers=headers,
                artifact_dir=artifact_dir,
                asset_profile=effective_asset_profile,
                asset_output_dir=asset_output_dir,
                allow_pdf_only=True,
                request=PdfRequestContext.for_http(
                    "ieee",
                    runtime=context,
                    expected_identity={"doi": landing_attempt.normalized_doi},
                ),
            )
            fetcher = "direct_http"
        except PdfFetchFailure as exc:
            propagate_paywall(exc)
            direct_failure = exc
            if not _ieee_pdf_browser_recovery_allowed(exc):
                raise
            runtime_config = browser_api.load_runtime_config(
                context.env if context.env is not None else self.env,
                provider=self.name,
                doi=landing_attempt.normalized_doi,
            )
            browser_seed = merge_browser_context_seeds(
                landing_attempt.browser_context_seed
            )
            browser_seed_urls = dedupe_normalized(
                [
                    str(browser_seed.get("browser_final_url") or ""),
                    landing_attempt.response_url,
                    document_url,
                ]
            )

            def run_browser_pdf(active_artifact_dir: Path):
                return fetch_pdf_with_browser(
                    candidates,
                    artifact_dir=active_artifact_dir,
                    asset_profile=effective_asset_profile,
                    asset_output_dir=asset_output_dir,
                    browser_user_agent=normalize_text(
                        str(browser_seed.get("browser_user_agent") or "")
                    )
                    or self.browser_user_agent,
                    browser_cookies=list(browser_seed.get("browser_cookies") or []),
                    referer=document_url,
                    seed_urls=browser_seed_urls,
                    allow_pdf_only=True,
                    request=PdfRequestContext(
                        expected_identity={"doi": landing_attempt.normalized_doi},
                        runtime=context,
                        provider_name="ieee",
                    ),
                    browser_config=runtime_config,
                )

            try:
                if artifact_dir is None:
                    with tempfile.TemporaryDirectory(
                        prefix="paper_fetch_ieee_pdf_"
                    ) as tempdir:
                        pdf_result = run_browser_pdf(Path(tempdir))
                else:
                    pdf_result = run_browser_pdf(artifact_dir)
                fetcher = f"{runtime_config.backend}_browser"
            except PdfFetchFailure as browser_exc:
                propagate_paywall(browser_exc)
                raise PdfFetchFailure(
                    browser_exc.kind,
                    (
                        "IEEE PDF fallback failed. "
                        f"Direct HTTP failure: {direct_failure.message} "
                        f"Browser fallback failure: {browser_exc.message}"
                    ),
                    details={
                        "candidates": [
                            redact_url_for_diagnostics(item) for item in candidates
                        ],
                        "direct_failure": _pdf_failure_diagnostics(direct_failure),
                        "browser_failure": _pdf_failure_diagnostics(browser_exc),
                    },
                ) from browser_exc
        pdf_diagnostics = {
            **dict(pdf_result.diagnostics),
            "fetcher": fetcher,
            "candidates": [redact_url_for_diagnostics(item) for item in candidates],
            "direct_failure": _pdf_failure_diagnostics(direct_failure),
        }
        payload_warnings = list(warnings)
        if direct_failure is not None:
            payload_warnings.append(
                f"IEEE direct PDF fallback was not usable ({direct_failure.message}); browser PDF fallback succeeded."
            )
        payload_warnings.append(
            "Full text was extracted from IEEE PDF fallback after the IEEE HTML paths were not usable."
        )
        return build_provider_payload(
            provider=self.name,
            route_kind=PDF_FALLBACK,
            route_name=("browser_pdf" if direct_failure is not None else "direct_pdf"),
            source_url=pdf_result.final_url,
            content_type=PDF_MIME_TYPE,
            body=pdf_result.pdf_source,
            markdown_text=pdf_result.markdown_text,
            merged_metadata=landing_attempt.merged_metadata,
            diagnostics={PDF_FALLBACK: pdf_diagnostics},
            extracted_assets=pdf_fetch_result_assets(pdf_result),
            reason=(
                f"Downloaded full text from the IEEE Xplore {fetcher} PDF fallback route."
                if fetcher != "direct_http"
                else "Downloaded full text from the IEEE Xplore direct PDF fallback route."
            ),
            needs_local_copy=True,
            warnings=[*payload_warnings, *pdf_fetch_result_warnings(pdf_result)],
            trace_events=[
                *list(
                    html_trace_events or [fulltext_event("ieee", "fail", route="html")]
                ),
                fulltext_event("ieee", "ok", route=PDF_FALLBACK),
            ],
        )

    def _abstract_only_payload(
        self,
        landing_attempt: ieee_metadata.IeeeLandingAttempt,
        *,
        warnings: list[str],
        trace_events: list[TraceEvent],
        diagnostics: Mapping[str, Any] | None = None,
    ) -> _RawFulltextPayload:
        markdown_text = ieee_metadata._abstract_markdown(
            landing_attempt.merged_metadata
        )
        if not markdown_text:
            raise ProviderFailure(
                NO_RESULT,
                "IEEE landing metadata did not include provider abstract content.",
            )
        return build_provider_payload(
            provider=self.name,
            route_kind=ABSTRACT_ONLY,
            route_name=landing_route_name(landing_attempt.acquisition_source),
            source_url=landing_attempt.response_url,
            content_type="text/markdown",
            body=markdown_text.encode("utf-8"),
            markdown_text=markdown_text,
            merged_metadata=landing_attempt.merged_metadata,
            diagnostics=diagnostics,
            reason="IEEE provider route only exposed abstract-level content.",
            warnings=warnings,
            trace_events=[*trace_events, fulltext_event("ieee", ABSTRACT_ONLY)],
        )

    def fetch_raw_fulltext(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        context: RuntimeContext | None = None,
    ) -> _RawFulltextPayload:
        return self._fetch_document(
            doi, metadata, self._runtime_context(context), images_only=False
        )

    def fetch_image_source(self, doi, metadata, *, context):
        return self._fetch_document(doi, metadata, context, images_only=True)

    def _fetch_document(
        self, doi, metadata, runtime_context, *, images_only: bool
    ) -> _RawFulltextPayload:
        landing_attempt = self._fetch_landing_attempt(
            doi, metadata, context=runtime_context
        )
        pdf_failure_diagnostics: dict[str, Any] | None = None

        def run_browser_html(state: ProviderWaterfallState) -> _RawFulltextPayload:
            return self._fetch_browser_html_payload(
                landing_attempt,
                direct_html_failure=state.failure("html"),
                context=runtime_context,
            )

        def run_pdf(state: ProviderWaterfallState) -> _RawFulltextPayload:
            nonlocal pdf_failure_diagnostics
            try:
                return self._fetch_pdf_payload(
                    landing_attempt,
                    warnings=[],
                    context=runtime_context,
                    html_trace_events=state.events,
                )
            except PdfFetchFailure as exc:
                propagate_paywall(exc)
                pdf_failure_diagnostics = _pdf_failure_diagnostics(exc)
                raise ProviderFailure(NO_RESULT, exc.message) from exc

        def run_abstract(state: ProviderWaterfallState) -> _RawFulltextPayload:
            if landing_attempt.partial_html:
                retained = landing_attempt.partial_html[-1]
                retained.trace = [*state.events, fulltext_event("ieee", ABSTRACT_ONLY)]
                return retained
            return self._abstract_only_payload(
                landing_attempt,
                warnings=[],
                trace_events=state.events,
                diagnostics={
                    "html_failure": _provider_failure_diagnostics(
                        state.failure("html")
                    ),
                    "browser_html_failure": _provider_failure_diagnostics(
                        state.failure("browser_html")
                    ),
                    PDF_FALLBACK: pdf_failure_diagnostics
                    or _provider_failure_diagnostics(state.failure("pdf")),
                },
            )

        def final_failure(state: ProviderWaterfallState) -> ProviderFailure:
            if images_only:
                return (
                    state.failure("browser_html")
                    or state.failure("html")
                    or ProviderFailure(NO_RESULT, "No IEEE HTML source.")
                )
            failures = [
                (
                    "html",
                    state.failure("html")
                    or ProviderFailure(NO_RESULT, "IEEE dynamic HTML route failed."),
                ),
                (
                    "pdf",
                    state.failure("pdf")
                    or ProviderFailure(NO_RESULT, "IEEE PDF fallback failed."),
                ),
                (
                    "abstract",
                    state.failure("abstract")
                    or ProviderFailure(NO_RESULT, "IEEE abstract fallback failed."),
                ),
            ]
            browser_html_failure = state.failure("browser_html")
            if browser_html_failure is not None:
                failures.insert(1, ("browser_html", browser_html_failure))
            combined = combine_provider_failures(failures)
            return ProviderFailure(
                combined.code,
                "IEEE full text could not be retrieved. " + combined.message,
                warnings=state.warnings,
                trace=[
                    fulltext_event("ieee", "fail", route="html"),
                    fulltext_event("ieee", "fail", route="browser_html"),
                    fulltext_event("ieee", "fail", route="pdf"),
                ],
            )

        payload = run_provider_waterfall(
            [
                WaterfallStep(
                    label="html",
                    route_name="rest_html",
                    run=lambda _state: self._fetch_dynamic_html_payload(
                        landing_attempt, context=runtime_context
                    ),
                    failure_event=fulltext_event("ieee", "fail", route="html"),
                    continue_codes=DEFAULT_WATERFALL_CONTINUE_CODES,
                    failure_warning=lambda failure, _state: (
                        f"IEEE dynamic HTML route was not usable ({failure.message}); "
                        + (
                            "attempting selected-browser HTML fallback."
                            if _ieee_html_browser_recovery_allowed(failure)
                            else "browser recovery is not eligible; continuing to PDF fallback."
                        )
                    ),
                ),
                WaterfallStep(
                    label="browser_html",
                    run=run_browser_html,
                    condition=lambda state: _ieee_html_browser_recovery_allowed(
                        state.failure("html")
                    ),
                    failure_event=fulltext_event("ieee", "fail", route="browser_html"),
                    continue_codes=DEFAULT_WATERFALL_CONTINUE_CODES,
                    failure_warning=lambda failure, _state: (
                        f"IEEE browser HTML fallback was not usable ({failure.message}); attempting PDF fallback."
                    ),
                ),
                WaterfallStep(
                    label="pdf",
                    route_name="direct_pdf",
                    run=run_pdf,
                    condition=lambda state: not images_only,
                    failure_event=fulltext_event("ieee", "fail", route="pdf"),
                    continue_codes=DEFAULT_WATERFALL_CONTINUE_CODES,
                    failure_warning=lambda failure, _state: (
                        f"IEEE PDF fallback was not usable ({failure.message})."
                    ),
                ),
                WaterfallStep(
                    label="abstract",
                    route_name="direct_landing",
                    run=run_abstract,
                    condition=lambda state: not images_only,
                    continue_codes=DEFAULT_WATERFALL_CONTINUE_CODES,
                ),
            ],
            doi=landing_attempt.normalized_doi,
            metadata=metadata,
            client=self,
            final_failure_factory=final_failure,
        )
        if images_only:
            return payload
        html = payload.content.route_kind == "html"
        if html:
            landing_attempt = replace(
                landing_attempt,
                source_inputs=payload.content.source_inputs,
                browser_context_seed=payload.content.browser_context_seed
                or landing_attempt.browser_context_seed,
            )
        if runtime_context.asset_profile == "all":
            from ._ieee_supplementary import _ieee_index

            # Only the selected HTML response owns the discovery ledger. A PDF
            # fallback must not inherit the primary of a rejected REST response.
            store = runtime_context.artifact_store
            try:
                index = _ieee_index(
                    self,
                    doi,
                    metadata,
                    runtime_context,
                    landing_attempt
                    if html
                    else replace(landing_attempt, source_inputs=None),
                    download=bool(store and store.asset_download_dir is not None),
                )
            except ProviderFailure as exc:
                index = _RawFulltextPayload(
                    provider=self.name,
                    content=ProviderContent(
                        route_kind="html",
                        source_url=landing_attempt.response_url,
                        content_type="text/html",
                        body=b"",
                        diagnostics={
                            "supplementary_identity_verified": False,
                            "supplementary_discovery_failures": [
                                {
                                    "kind": "supplementary",
                                    "reason": exc.code,
                                    "message": exc.message,
                                }
                            ],
                        },
                    ),
                )
            runtime_context.set_session_cache(
                ("ieee-supplementary", doi), index, copy_value=False
            )
            materials = index.content.extracted_assets
        elif html:
            materials = self._fetch_multimedia_assets(landing_attempt)
        if html:
            from ._ieee_html_payload import apply_multimedia

            apply_multimedia(payload, materials)
        return payload

    def html_to_markdown(
        self,
        html_text: str,
        source_url: str,
        *,
        metadata: Mapping[str, Any],
        context: RuntimeContext,
    ) -> tuple[str, Mapping[str, Any]]:
        extraction = ieee_html._extract_ieee_html(
            html_text, source_url, metadata=metadata, context=context
        )
        return extraction.markdown_text, {
            "body_sections": extraction.body_sections,
            "abstract_sections": extraction.abstract_sections,
            "semantic_losses": extraction.semantic_losses,
            "marker_counts": extraction.marker_counts,
        }

    def download_related_assets(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        raw_payload: _RawFulltextPayload,
        output_dir: Path | None,
        *,
        asset_profile: AssetProfile = "all",
        context: RuntimeContext | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        context = self._runtime_context(context, output_dir=output_dir)
        content = raw_payload.content
        if (
            output_dir is None
            or asset_profile == "none"
            or normalize_text(content.route_kind).lower() != "html"
        ):
            return empty_asset_results()
        browser_runtime_config = browser_api.load_runtime_config(
            context.env if context.env is not None else self.env,
            provider=self.name,
            doi=normalize_doi(doi) or doi,
        )
        return ieee_supplementary.download_ieee_related_assets(
            self.transport,
            doi,
            metadata,
            raw_payload,
            output_dir,
            user_agent=self.user_agent,
            env=context.env if context.env is not None else self.env,
            asset_profile=asset_profile,
            browser_runtime_config=browser_runtime_config,
            runtime_context=context,
        )

    def asset_download_failure_warning(
        self, exc: ProviderFailure | RequestFailure | OSError
    ) -> str:
        message = exc.message if isinstance(exc, ProviderFailure) else str(exc)
        return f"IEEE related assets could not be downloaded: {message}"

    def to_article_model(
        self,
        metadata: Mapping[str, Any],
        raw_payload: _RawFulltextPayload,
        *,
        downloaded_assets: list[Mapping[str, Any]] | None = None,
        asset_failures: list[Mapping[str, Any]] | None = None,
        context: RuntimeContext | None = None,
    ):
        return ieee_metadata.build_ieee_article_model(
            metadata,
            raw_payload,
            downloaded_assets=downloaded_assets,
            asset_failures=asset_failures,
            asset_profile=context.download_profile if context else None,
        )

    describe_artifacts = pdf_fallback_artifacts


def _landing_identity(html: str, url: str, number: str) -> LandingIdentity:
    matches = bool(
        number
        and re.search(r"/(?:rest/)?document/" + re.escape(number) + r"(?:/|$|\?)", url)
    )
    return LandingIdentity(_parse_landing_metadata(html), matches)


class _IeeePagePolicy(BrowserPagePolicy):
    summarize = staticmethod(summarize_visible_html)

    def missing_title(self, html):
        return ""


class _IeeeAssetPolicy(BrowserAssetPolicy):
    accepts_control_alias = staticmethod(media_control_matches)


def _required_resources(params, supplementary):
    names = []
    if params.get("reference_count"):
        names.append("references.json")
    if supplementary and params.get("multimedia_url"):
        names.append("multimedia.json")
    return names


PROVIDER_BUNDLE = ProviderBundle(
    required_resources=_required_resources,
    snapshot_parameters=(
        "landing_url",
        "article_number",
        "reference_count",
        "requested_url",
        "multimedia_url",
    ),
    attachment_role=ieee_supplementary.attachment_role,
    json_attachments=ieee_supplementary.multimedia_entries,
    navigate_pdf=handle_stamp_pdf,
    browser_page_policy=_IeeePagePolicy(),
    browser_asset_policy=_IeeeAssetPolicy(
        supplement_link=partial(page_link, missing_link=find_ieee_missing_link),
        prepare_control=visible_control,
        click_supplements="serial",
        annotate_preview=annotate_ieee_preview,
    ),
    client_factory=IeeeClient,
    catalog=_PROVIDER_DEFINITION.catalog,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        noise_profile=_PROVIDER_DEFINITION.noise_profile,
        license_scope="xpl-document-header .document-main-subheader > .ccby-indicator",
        availability=AvailabilityPolicy(
            landing_identity=_landing_identity,
            trust_confirmed_sections=True,
            paywall_remove_selectors=(
                "xpl-navbar .navbar-container xpl-login-modal-trigger > a.inst-sign-in"
            ),
            paywall_gate_selectors=".stats-document-banner-purchaseOrSignIn",
            site_rule_overrides=IEEE_SITE_RULE_OVERRIDES,
            text_marker_signal_set=IEEE_TEXT_MARKER_SIGNAL_SET,
            overrides=IEEE_AVAILABILITY_OVERRIDES,
        ),
    ),
)

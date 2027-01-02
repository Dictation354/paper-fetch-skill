"""Springer HTML provider client."""

from __future__ import annotations

import urllib.parse
from collections.abc import Mapping
from dataclasses import asdict, replace
from typing import Any, cast

from ..config import build_publisher_user_agent
from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import (
    ProviderCleanupRules,
    ProviderFormulaRules,
    ProviderHtmlRules,
)
from ..failure import FailureDiagnostics
from ..http import (
    PDF_MIME_TYPE,
    HttpTransport,
    RequestErrorCategory,
)
from ..metadata.types import ProviderMetadata
from ..models.schema import ArticleModel, AssetProfile
from ..publisher_identity import normalize_doi
from ..quality.access_boundary import propagate_paywall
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
from ..tracing import (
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
from . import _springer_downloads, _springer_html, _springer_result, _springer_tables
from ._definitions import PROVIDER_DEFINITIONS
from ._payloads import build_provider_payload
from ._pdf_common import (
    PdfFetchFailure,
    pdf_asset_output_dir,
    pdf_asset_profile_from_context,
    pdf_fetch_result_assets,
    pdf_fetch_result_timings,
    pdf_fetch_result_warnings,
)
from ._pdf_http import fetch_pdf_over_http
from ._pdf_request import PdfRequestContext
from ._registry import BrowserAssetPolicy, ProviderBundle
from ._springer_assets import springer_attachment_role
from ._springer_attempt import (
    MARKDOWN_TEXT_KEY,
    SpringerHtmlAttempt,
    _springer_accepted_html_not_fulltext_message,
    _springer_fallback_attempt,
    _springer_fulltext_failure_message,
    _springer_html_payload_from_attempt,
    _springer_html_unusable_warning,
)
from ._springer_dom import promote_springer_media_url_to_full_size
from ._springer_downloads import (
    _filter_springer_assets_for_profile,
)
from ._springer_pdf import build_springer_pdf_candidates, download_pdf
from ._springer_result import (
    _finalize_springer_abstract_only_article,
)
from ._waterfall import (
    ProviderWaterfallState,
    WaterfallStep,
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
    fulltext_assets_allowed,
    summarize_capability_status,
)
from .html_springer_nature import springer_article_roots

# SITE_UI_COPY_REGRESSION_MARKER: site-owned UI copy; rerun extraction rules
# when publisher text changes.
SPRINGER_NATURE_MARKDOWN_PROMO_TOKENS = (
    "sign up for alerts",
    "download citation",
    "reprints and permissions",
    "similar content being viewed by others",
)
SPRINGER_NATURE_FORMULA_CONTAINER_TOKENS = (
    "c-article-equation",
    "c-article-equation__content",
)

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["springer"]


def _springer_request(doi: str, metadata: Mapping[str, Any]) -> tuple[str, str]:
    normalized = normalize_doi(doi)
    if not normalized:
        raise ProviderFailure(
            NOT_SUPPORTED, "Springer direct HTML retrieval requires a DOI."
        )
    doi_url = f"https://doi.org/{urllib.parse.quote(normalized, safe='')}"
    return normalized, choose_public_landing_page_url(
        metadata.get("landing_page_url"), doi_url
    ) or doi_url


class SpringerClient(ProviderClient):
    name = "springer"
    time_material_discovery = True
    reuse_material_registry = True
    separate_discovery_failures = True

    def replay_source(self, bundle, context):
        if bundle.info["representation"] != "html":
            return super().replay_source(bundle, context)
        from ._springer_html import replay_springer_html

        return replay_springer_html(self, bundle, context)

    def download_materials(
        self, doi, metadata, raw, assets, output_dir, result, context
    ):
        from ._springer_assets import download_assets_for_springer

        return download_assets_for_springer(
            self.transport,
            article_id=doi,
            assets=assets,
            output_dir=output_dir,
            user_agent=self.user_agent,
            runtime_context=context,
            transfer_diagnostics=result.transfers,
        )

    def separate_material_index(self, raw):
        return True

    def material_declarations(self, assets, sources):
        if not sources:
            return assets
        tables = {r["anchor_key"]: r for r in sources.objects if r["kind"] == "table"}
        return [tables.get(a.get("anchor_key"), a) for a in assets]

    def project_materials(self, registry, assets, sources):
        from ._springer_assets import project_material_fields

        rows = (
            sources.ordered_asset_rows()
            if sources and sources.registry is registry
            else registry.asset_rows()
        )
        project_material_fields(assets, rows)
        owners = {r["object_id"] for r in assets}
        embedded = [
            row
            for row in rows
            if row.get("parent_object_id") in owners
            and not row.get("no_binary_required")
        ]

        return embedded

    def supplementary_index(self, doi, metadata, context, *, download):
        from ._springer_supplementary import _springer_index

        context.report_progress("stage", stage="supplementary_discovery")
        return _springer_index(
            self,
            doi,
            metadata,
            context,
            self.supplementary_landing_url(doi, metadata),
            download=download,
        )

    def resolve_retained_materials(self, bundle, result):
        for row in result.assets:
            if (
                row["kind"] == "table"
                and row.get("figure_page_url")
                and not row.get("url")
            ):
                row["source_url"] = row["figure_page_url"]

    _supplementary_from_attempt = _springer_downloads._supplementary_from_attempt
    download_related_assets = _springer_downloads.download_related_assets
    _fetch_html_landing = _springer_html._fetch_html_landing
    _fetch_html_response = _springer_html._fetch_html_response
    _headers = _springer_html._headers
    _html_failure = _springer_html._html_failure
    _prepare_html_attempt = _springer_html._prepare_html_attempt
    finalize_fetch_result_article = _springer_result.finalize_fetch_result_article
    to_article_model = _springer_result.to_article_model
    _fetch_table_page = _springer_tables._fetch_table_page
    _prepare_html_with_inline_tables = _springer_tables._prepare_html_with_inline_tables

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

    def fetch_metadata(self, query: Mapping[str, str | None]) -> ProviderMetadata:
        raise ProviderFailure(
            NOT_SUPPORTED,
            "Springer publisher metadata is taken from Crossref; the runtime does not use Springer publisher endpoints.",
        )

    def _fetch_pdf_payload_from_html_attempt(
        self,
        attempt: SpringerHtmlAttempt,
        *,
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
        pdf_result = fetch_pdf_over_http(
            self.transport,
            pdf_candidates,
            headers={
                "User-Agent": self.user_agent,
                "Referer": attempt.response_url,
            },
            asset_profile=effective_asset_profile,
            asset_output_dir=pdf_asset_output_dir(
                context,
                asset_profile=effective_asset_profile,
                doi=attempt.normalized_doi,
            ),
            allow_pdf_only=True,
            request=PdfRequestContext.for_http(
                "springer",
                runtime=context,
                expected_identity={
                    "doi": attempt.normalized_doi,
                    "title": attempt.merged_metadata.get("title"),
                },
            ),
        )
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
            body=pdf_result.pdf_source,
            markdown_text=pdf_result.markdown_text,
            merged_metadata=attempt.merged_metadata,
            diagnostics={
                "pdf_timings": timings,
                **(
                    {"attached_supplementary": asdict(supplementary)}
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
            extracted_assets=pdf_fetch_result_assets(pdf_result),
            needs_local_copy=True,
            warnings=[
                *pdf_fetch_result_warnings(pdf_result),
                "Full text was extracted from PDF fallback after the Springer HTML path was not usable.",
            ],
            trace_events=[
                fulltext_event("springer", "fail", route="html"),
                fulltext_event("springer", "ok", route=PDF_FALLBACK),
            ],
        )

    def _accepted_html_payload(
        self,
        attempt: SpringerHtmlAttempt,
        context: RuntimeContext,
        asset_profile: AssetProfile,
        assets: list[dict[str, Any]],
    ) -> RawFulltextPayload:
        return _springer_html_payload_from_attempt(
            attempt,
            trace_events=[fulltext_event("springer", "ok", route="html")],
            reason="Downloaded full text from the Springer landing page HTML.",
            extracted_assets=assets,
            supplementary=self._supplementary_from_attempt(
                attempt, context, html_assets=assets
            )
            if asset_profile == "all"
            else None,
        )

    def _pdf_fallback(
        self,
        attempt: SpringerHtmlAttempt,
        html_failure: ProviderFailure,
        *,
        asset_profile: AssetProfile,
        context: RuntimeContext,
        record_transport: bool,
    ) -> RawFulltextPayload:
        try:
            return self._fetch_pdf_payload_from_html_attempt(
                attempt,
                asset_profile=asset_profile,
                context=context,
            )
        except PdfFetchFailure as exc:
            propagate_paywall(exc)
            raise ProviderFailure(
                NO_RESULT,
                _springer_fulltext_failure_message(
                    html_message=html_failure.message, pdf_message=exc.message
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
                ]
                if record_transport
                else [],
            ) from exc

    def fetch_raw_fulltext(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        runtime_context = self._runtime_context(context)
        asset_profile = cast(AssetProfile, runtime_context.asset_profile or "all")
        normalized_doi, landing_url = _springer_request(doi, metadata)
        attempt: SpringerHtmlAttempt | None = None

        def run_html(_state: ProviderWaterfallState) -> RawFulltextPayload:
            nonlocal attempt
            attempt = self._prepare_html_attempt(
                normalized_doi,
                metadata,
                landing_url=landing_url,
                context=runtime_context,
                asset_profile=asset_profile,
            )
            if attempt.diagnostics.accepted:
                assets = _filter_springer_assets_for_profile(
                    attempt.extracted_assets, asset_profile=asset_profile
                )
                return self._accepted_html_payload(
                    attempt, runtime_context, asset_profile, assets
                )
            raise self._html_failure(attempt, context=runtime_context)

        def run_pdf(state: ProviderWaterfallState) -> RawFulltextPayload:
            html_failure = state.last_failure()
            assert html_failure is not None
            return self._pdf_fallback(
                attempt
                or _springer_fallback_attempt(
                    normalized_doi=normalized_doi,
                    landing_url=landing_url,
                    metadata=metadata,
                ),
                html_failure,
                asset_profile=pdf_asset_profile_from_context(runtime_context),
                context=runtime_context,
                record_transport=False,
            )

        return run_provider_waterfall(
            [
                WaterfallStep(
                    label="html",
                    route_name="direct_html",
                    run=run_html,
                    failure_event=fulltext_event("springer", "fail", route="html"),
                    failure_warning=lambda failure, _state: (
                        _springer_html_unusable_warning(failure)
                    ),
                ),
                WaterfallStep(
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
        from ._springer_markdown import extract_html_payload

        payload = extract_html_payload(html_text, source_url)
        payload.pop("structure_dom", None)
        payload.pop("confirmed_body_sections")
        return payload.pop(MARKDOWN_TEXT_KEY), payload

    def prepare_fetch_result_payload(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        asset_profile: AssetProfile = "none",
        context: RuntimeContext | None = None,
    ) -> PreparedFetchResultPayload:
        context = self._runtime_context(context)
        normalized_doi, landing_url = _springer_request(doi, metadata)
        attempt: SpringerHtmlAttempt | None = None
        provisional_payload: RawFulltextPayload | None = None
        provisional_article: ArticleModel | None = None

        def run_html(_state: ProviderWaterfallState) -> RawFulltextPayload:
            nonlocal attempt, provisional_payload, provisional_article
            attempt = self._prepare_html_attempt(
                normalized_doi,
                metadata,
                landing_url=landing_url,
                context=context,
                asset_profile=asset_profile,
            )
            assets = _filter_springer_assets_for_profile(
                attempt.extracted_assets, asset_profile=asset_profile
            )
            if attempt.diagnostics.accepted:
                html_payload = self._accepted_html_payload(
                    attempt, context, asset_profile, assets
                )
                article = self.to_article_model(metadata, html_payload, context=context)
                if article.quality.content_kind == FULLTEXT:
                    provisional_article = article
                    return html_payload
                failure = self._html_failure(
                    attempt,
                    context=context,
                    quality_message=_springer_accepted_html_not_fulltext_message(
                        article.quality.content_kind
                    ),
                )
            else:
                failure = self._html_failure(attempt, context=context)

            if failure.code != NO_ACCESS:
                provisional_payload = _springer_html_payload_from_attempt(
                    attempt,
                    trace_events=[fulltext_event("springer", "fail", route="html")],
                    reason=failure.message,
                    extracted_assets=assets,
                )
                provisional_article = self.to_article_model(
                    metadata, provisional_payload, context=context
                )
            raise failure

        try:
            raw_payload = run_provider_waterfall(
                [
                    WaterfallStep(
                        label="html",
                        route_name="direct_html",
                        run=run_html,
                        success_events=(
                            fulltext_event("springer", "ok", route="html"),
                        ),
                        continue_codes=(),
                    ),
                ],
                doi=doi,
                metadata=metadata,
                client=self,
            )
            assert provisional_article is not None
            provisional_article.trace = list(raw_payload.trace)
            return PreparedFetchResultPayload(
                raw_payload=raw_payload, provisional_article=provisional_article
            )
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
            provider="springer",
            route="html",
            http_status=html_failure.diagnostics.http_status,
            error_category=html_failure.diagnostics.error_category,
            retryable=html_failure.diagnostics.retryable,
            target=details.get("diagnostic_path"),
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

        if provisional_payload is None:
            # A rejected candidate must not supply content to the final result.
            provisional_article = None
        else:
            provisional_payload.trace = list(html_failure.trace)
        fallback_attempt = attempt or _springer_fallback_attempt(
            normalized_doi=normalized_doi,
            landing_url=landing_url,
            metadata=metadata,
        )
        return PreparedFetchResultPayload(
            raw_payload=provisional_payload
            or RawFulltextPayload(
                provider="springer",
                content=ProviderContent(
                    route_kind="html",
                    source_url=fallback_attempt.response_url,
                    content_type="text/html",
                    body=fallback_attempt.html_text.encode("utf-8"),
                    route_name="direct_html",
                    merged_metadata=fallback_attempt.merged_metadata,
                    reason="Springer HTML route was not usable.",
                ),
                trace=list(html_failure.trace),
            ),
            provisional_article=provisional_article,
            context={
                "html_failure": html_failure,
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

        warnings = list(html_failure.warnings)
        extend_unique(warnings, [_springer_html_unusable_warning(html_failure)])
        pdf_attempt = prepared.context.get("pdf_attempt")
        if not isinstance(pdf_attempt, SpringerHtmlAttempt):
            return prepared

        def run_pdf(_state: ProviderWaterfallState) -> RawFulltextPayload:
            return self._pdf_fallback(
                pdf_attempt,
                html_failure,
                asset_profile=asset_profile,
                context=context,
                record_transport=True,
            )

        try:
            recovered_payload = run_provider_waterfall(
                [
                    WaterfallStep(
                        label="pdf",
                        route_name="direct_pdf",
                        run=run_pdf,
                        continue_codes=(),
                        success_events=(
                            fulltext_event("springer", "ok", route=PDF_FALLBACK),
                        ),
                    ),
                ],
                doi=doi,
                metadata=metadata,
                client=self,
                initial_warnings=warnings,
                initial_events=html_failure.trace,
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

        recovered_payload.content.diagnostics["html_failure"] = dict(
            html_failure.diagnostics.details
        )
        return PreparedFetchResultPayload(raw_payload=recovered_payload)

    should_download_related_assets_for_result = staticmethod(fulltext_assets_allowed)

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
        if normalize_text(content.route_kind).lower() != PDF_FALLBACK:
            return artifacts
        pdf_assets = list(content.extracted_assets)
        return ProviderArtifacts(
            assets=[*list(artifacts.assets), *pdf_assets],
            asset_failures=list(artifacts.asset_failures),
            allow_related_assets="attached_supplementary" in content.diagnostics,
            text_only=not pdf_assets
            and "attached_supplementary" not in content.diagnostics,
            skip_trace=[download_event("springer_assets_skipped_text_only")]
            if not pdf_assets
            else [],
        )


def _empty_body_root(soup: Any) -> bool:
    roots = springer_article_roots(soup)
    return bool(roots and roots[1] and roots[1].css.match(":empty"))


class _SpringerAssetPolicy(BrowserAssetPolicy):
    def viewer_conflict(self, page, url):
        import re
        from urllib.parse import urlsplit

        viewer = re.search(r"/figures/(\d+)/?$", urlsplit(page).path)
        main = re.search(r"_Fig(\d+)_HTML[.]", urlsplit(url).path, re.I)
        return bool(viewer and main and int(viewer[1]) != int(main[1]))

    def media_article(self, url, path):
        import re
        from urllib.parse import urlsplit

        match = re.search(r"/articles/([^/]+)(?:/(?:figures|tables)/|$)", path)
        if match and urlsplit(url).hostname in {"www.nature.com", "nature.com"}:
            return "10.1038/" + match[1].lower()
        return ""


def _required_resources(params, supplementary):
    return [
        page.get("name") if page.get("status") == "acquired" else None
        for page in params.get("tables", ())
        if supplementary or page.get("status") != "excluded_by_profile"
    ]


PROVIDER_BUNDLE = ProviderBundle(
    required_resources=_required_resources,
    snapshot_parameters=("landing_url", "tables"),
    browser_asset_policy=_SpringerAssetPolicy(
        viewer_targets=lambda soup: (
            soup.select(".c-article-section__figure-picture, .c-article-table-image")
            or soup.select("figure")
        ),
        promote_viewer_image=promote_springer_media_url_to_full_size,
    ),
    download_pdf=download_pdf,
    client_factory=SpringerClient,
    attachment_role=springer_attachment_role,
    owns_attachment_inventory=True,
    catalog=_PROVIDER_DEFINITION.catalog,
    html_rules=ProviderHtmlRules(
        figure_captions="figcaption, .c-article-section__figure-description",
        license_scope="#rightslink-content p",
        name=_PROVIDER_DEFINITION.rules_name,
        aliases=_PROVIDER_DEFINITION.rules_aliases,
        noise_profile=_PROVIDER_DEFINITION.noise_profile,
        cleanup=ProviderCleanupRules(
            markdown_promo_tokens=SPRINGER_NATURE_MARKDOWN_PROMO_TOKENS,
        ),
        formula=ProviderFormulaRules(
            container_tokens=SPRINGER_NATURE_FORMULA_CONTAINER_TOKENS,
        ),
        availability=AvailabilityPolicy(
            empty_body_root=_empty_body_root,
            paywall_gate_selectors=(
                ".c-article-paywall, .c-article-access-provider, "
                ".c-notes:has(.c-preview-message__link)"
            ),
            overrides=SPRINGER_AVAILABILITY_OVERRIDES,
        ),
    ),
)

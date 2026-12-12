"""Elsevier provider client and XML asset helpers."""

from __future__ import annotations

import urllib.parse
import uuid
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

from ..config import build_user_agent
from ..elsevier_identifiers import extract_elsevier_pii_from_url
from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import ProviderHtmlRules
from ..failure import FailureDiagnostics
from ..http import (
    HttpTransport,
    is_xml_content_type,
)
from ..metadata.types import ProviderMetadata
from ..models import (
    AssetProfile,
    article_from_markdown,
    article_from_structure,
    metadata_only_article,
)
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..publisher_identity import normalize_doi, validate_extracted_identity
from ..quality.access_boundary import (
    propagate_paywall,
)
from ..quality.html_signals import ELSEVIER_AVAILABILITY_OVERRIDES
from ..reason_codes import (
    ERROR,
    IDENTITY_MISMATCH,
    NO_ACCESS,
    NO_RESULT,
    NOT_CONFIGURED,
    NOT_SUPPORTED,
    OK,
    PDF_FALLBACK,
    RATE_LIMITED,
)
from ..runtime import RuntimeContext
from ..tracing import download_event, fulltext_event
from ..utils import (
    dedupe_authors,
    normalize_text,
    sanitize_filename,
)
from . import _elsevier_html, browser_workflow
from ._article_markdown_elsevier_document import build_article_structure
from ._definitions import PROVIDER_DEFINITIONS
from ._elsevier_api import (
    _fetch_official_pdf_payload,
    _fetch_official_pii_xml_payload,
    _fetch_official_xml_payload,
    _fetch_official_xml_payload_from_url,
    _official_abstract_pii_url,
    _official_abstract_url,
    _official_article_pii_url,
    _official_article_url,
    _official_payload_is_usable,
    fetch_metadata,
)
from ._elsevier_assets import ELSEVIER_ASSET_RETRY_POLICY as ELSEVIER_ASSET_RETRY_POLICY
from ._elsevier_assets import _object_request_headers as _object_request_headers
from ._elsevier_assets import build_elsevier_object_url as build_elsevier_object_url
from ._elsevier_assets import (
    download_elsevier_related_assets as download_elsevier_related_assets,
)
from ._elsevier_assets import (
    download_related_assets,
)
from ._elsevier_assets import elsevier_asset_result_kind as elsevier_asset_result_kind
from ._elsevier_assets import (
    elsevier_asset_result_section as elsevier_asset_result_section,
)
from ._elsevier_assets import (
    extract_elsevier_asset_references as extract_elsevier_asset_references,
)
from ._elsevier_assets import (
    filter_elsevier_asset_references as filter_elsevier_asset_references,
)
from ._elsevier_navigation import finalize_markdown as _finalize_elsevier_markdown
from ._elsevier_xml import (
    elsevier_pii_candidates_from_metadata as elsevier_pii_candidates_from_metadata,
)
from ._elsevier_xml import (
    elsevier_xml_root_from_payload as elsevier_xml_root_from_payload,
)
from ._elsevier_xml import extract_elsevier_keywords as extract_elsevier_keywords
from ._elsevier_xml import (
    extract_elsevier_xml_identity as extract_elsevier_xml_identity,
)
from ._elsevier_xml import first_xml_child_text as first_xml_child_text
from ._pdf_common import (
    PdfFetchFailure,
    pdf_asset_profile_from_context,
)
from ._registry import (
    BrowserAssetPolicy,
    BrowserPagePolicy,
    ProviderBundle,
    ProviderRenderPolicy,
)
from ._waterfall import (
    ProviderWaterfallState,
    ProviderWaterfallStep,
    run_provider_waterfall,
)
from .base import (
    ProviderArtifacts,
    ProviderClient,
    ProviderFailure,
    ProviderStatusResult,
    RawFulltextPayload,
    build_provider_status_check,
    summarize_capability_status,
)
from .browser_runtime import BrowserHtmlReadiness, BrowserRuntimeFailure
from .browser_workflow.fetchers import BrowserDocumentFetcherOptions

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["elsevier"]

_ELSEVIER_PII_RETRYABLE_CODES = frozenset({ERROR, RATE_LIMITED, IDENTITY_MISMATCH})


_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog


ELSEVIER_BROWSER_PROFILE = browser_workflow.make_browser_profile(
    "elsevier",
    catalog=_PROVIDER_SPEC,
    fallback_author_extractor=_elsevier_html.extract_authors,
    html_readiness=BrowserHtmlReadiness(wait_for_article_body=True),
    policy=browser_workflow.BrowserWorkflowPolicy(
        preview_fallback=False,
        figure_page_discovery=False,
        supplementary_index_wait_seconds=8.0,
        blocked_resource_types=(),
    ),
)


class ElsevierClient(browser_workflow.BrowserWorkflowClient):
    name = "elsevier"
    profile = ELSEVIER_BROWSER_PROFILE

    def __init__(self, transport: HttpTransport, env: Mapping[str, str]) -> None:
        super().__init__(transport, env)
        self.api_key = env.get("ELSEVIER_API_KEY", "").strip()
        self.user_agent = build_user_agent(env)

    def _base_headers(self, accept: str) -> dict[str, str]:
        if not self.api_key:
            raise ProviderFailure(
                NOT_CONFIGURED,
                "ELSEVIER_API_KEY is not configured.",
                missing_env=["ELSEVIER_API_KEY"],
            )
        headers = {
            "Accept": accept,
            "X-ELS-APIKey": self.api_key,
            "User-Agent": self.user_agent,
            "X-ELS-ReqId": str(uuid.uuid4()),
        }
        return headers

    def probe_status(self) -> ProviderStatusResult:
        check_status = OK if self.api_key else NOT_CONFIGURED
        message = (
            "Elsevier full-text API credentials are configured."
            if self.api_key
            else "ELSEVIER_API_KEY is required for Elsevier API routes; browser routes remain available."
        )
        missing_env = [] if self.api_key else ["ELSEVIER_API_KEY"]
        return summarize_capability_status(
            self.name,
            official_provider=self.official_provider,
            checks=[
                *self.browser_status_checks(),
                build_provider_status_check(
                    "fulltext_api",
                    check_status,
                    message,
                    missing_env=missing_env,
                ),
            ],
        )

    def browser_status_checks(self):
        from .browser_runtime import probe_runtime_status

        try:
            return list(probe_runtime_status(self.env, provider=self.name).checks)
        except ProviderFailure as exc:
            return [
                build_provider_status_check("browser_runtime", exc.code, exc.message)
            ]

    def extract_markdown(self, html_text, final_url, *, metadata):
        return _elsevier_html.extract_markdown(html_text, final_url, metadata=metadata)

    def html_candidates(self, doi, metadata):
        candidates = [
            f"https://www.sciencedirect.com/science/article/pii/{pii}"
            for pii in elsevier_pii_candidates_from_metadata(metadata)
        ]
        landing = str(metadata.get("landing_page_url") or "")
        if landing and urllib.parse.urlsplit(landing).hostname in {
            "sciencedirect.com",
            "www.sciencedirect.com",
            "linkinghub.elsevier.com",
        }:
            candidates.append(landing)
        if normalize_doi(doi):
            candidates.append(f"https://doi.org/{normalize_doi(doi)}")
        return list(dict.fromkeys(candidates))

    def pdf_candidates(self, doi, metadata):
        return [
            f"https://www.sciencedirect.com/science/article/pii/{pii}/pdfft?isDTMRedir=true&download=true"
            for pii in elsevier_pii_candidates_from_metadata(metadata)
        ]

    def _browser_asset_file_fetcher(self, context, **request):
        if not request["attempt_supplementary_assets"]:
            return None
        return self.deps._build_shared_browser_file_fetcher(
            browser_context_seed_getter=request["browser_context_seed_getter"],
            seed_urls_getter=request["seed_urls_getter"],
            browser_user_agent=request["browser_user_agent"],
            headless=request["headless"],
            runtime_context=context,
            use_runtime_shared_browser=True,
            thread_local=True,
            browser_options=BrowserDocumentFetcherOptions(
                runtime_config=request.get("browser_config"),
                file_fetch_mode="direct_then_click",
            ),
        )

    def _official_article_url(self, doi: str) -> str:
        return _official_article_url(self, doi)

    def _official_article_pii_url(self, pii: str) -> str:
        return _official_article_pii_url(self, pii)

    def _official_abstract_url(self, doi: str) -> str:
        return _official_abstract_url(self, doi)

    def _official_abstract_pii_url(self, pii: str) -> str:
        return _official_abstract_pii_url(self, pii)

    def _fetch_official_xml_payload_from_url(
        self,
        url: str,
        *,
        reason: str,
        trace_route: str,
    ) -> RawFulltextPayload:
        return _fetch_official_xml_payload_from_url(
            self, url, reason=reason, trace_route=trace_route
        )

    def _fetch_official_xml_payload(self, doi: str) -> RawFulltextPayload:
        return _fetch_official_xml_payload(self, doi)

    def _fetch_official_pii_xml_payload(self, pii: str) -> RawFulltextPayload:
        return _fetch_official_pii_xml_payload(self, pii)

    def _fetch_official_pdf_payload(
        self,
        doi: str,
        *,
        asset_profile: AssetProfile = "none",
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        return _fetch_official_pdf_payload(
            self, doi, asset_profile=asset_profile, context=context
        )

    def _official_payload_is_usable(
        self,
        metadata: Mapping[str, Any],
        raw_payload: RawFulltextPayload,
        *,
        context: RuntimeContext | None = None,
    ) -> bool:
        return _official_payload_is_usable(self, metadata, raw_payload, context=context)

    def fetch_metadata(self, query: Mapping[str, str | None]) -> ProviderMetadata:
        return fetch_metadata(self, query)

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
        context = self._runtime_context(context)
        normalized_doi = normalize_doi(doi)
        if not normalized_doi:
            raise ProviderFailure(
                NOT_SUPPORTED, "Elsevier full-text retrieval requires a DOI."
            )
        pii_candidates = elsevier_pii_candidates_from_metadata(metadata)
        bootstrap = None
        retained_xml: RawFulltextPayload | None = None
        retained_html: RawFulltextPayload | None = None

        def run_html(_state):
            nonlocal bootstrap, retained_html
            bootstrap = self.deps.bootstrap_browser_workflow(
                self,
                normalized_doi,
                metadata,
                context=context,
                deps=self.deps,
                allow_runtime_failure=True,
            )
            retained_html = bootstrap.partial_html_payload
            if bootstrap.html_payload is not None:
                return bootstrap.html_payload
            if bootstrap.runtime_failure is not None:
                raise bootstrap.runtime_failure
            raise ProviderFailure(
                self._html_failure_code(bootstrap.html_failure_reason),
                bootstrap.html_failure_message
                or "Elsevier browser HTML was not usable.",
                diagnostics=FailureDiagnostics(
                    details=dict(bootstrap.html_failure_diagnostics or {})
                ),
            )

        def run_browser_pdf(_state):
            if bootstrap is None or bootstrap.runtime is None:
                raise ProviderFailure(
                    NOT_SUPPORTED, "Elsevier browser runtime was unavailable."
                )
            try:
                return self.deps.fetch_seeded_browser_pdf_payload(
                    provider=self.name,
                    doi=normalized_doi,
                    expected_title=metadata.get("title"),
                    runtime=bootstrap.runtime,
                    pdf_candidates=bootstrap.pdf_candidates,
                    html_candidates=bootstrap.html_candidates,
                    landing_page_url=bootstrap.landing_page_url,
                    user_agent=self.user_agent,
                    browser_context_seed=bootstrap.browser_context_seed,
                    html_failure_reason=bootstrap.html_failure_reason,
                    html_failure_message=bootstrap.html_failure_message,
                    html_failure_diagnostics=bootstrap.html_failure_diagnostics,
                    context=context,
                    deps=self.deps,
                )
            except BrowserRuntimeFailure as exc:
                raise ProviderFailure(
                    self._html_failure_code(exc.kind),
                    exc.message,
                    diagnostics=FailureDiagnostics(details=exc.details),
                ) from exc
            except PdfFetchFailure as exc:
                propagate_paywall(exc)
                raise ProviderFailure(
                    IDENTITY_MISMATCH if exc.kind == IDENTITY_MISMATCH else NO_RESULT,
                    exc.message,
                    diagnostics=FailureDiagnostics(details=exc.details),
                ) from exc

        def keep_partial_xml(payload):
            nonlocal retained_xml
            if retained_xml is None and payload.content.diagnostics.get(
                "retained_source_sections"
            ):
                retained_xml = payload

        def run_xml(_state: ProviderWaterfallState) -> RawFulltextPayload:
            xml_payload = self._fetch_official_xml_payload(normalized_doi)
            if self._official_payload_is_usable(metadata, xml_payload, context=context):
                return xml_payload
            keep_partial_xml(xml_payload)
            raise ProviderFailure(
                NO_RESULT,
                "Elsevier official XML response did not produce enough article body text.",
            )

        def xml_failure_warning(
            failure: ProviderFailure, _state: ProviderWaterfallState
        ) -> str:
            if (
                failure.message
                == "Elsevier official XML response did not produce enough article body text."
            ):
                return "Elsevier official XML response did not produce enough article body text; attempting browser HTML fallback."
            if pii_candidates and failure.code in _ELSEVIER_PII_RETRYABLE_CODES:
                return f"Elsevier official XML route was not usable ({failure.message}); attempting Elsevier PII XML fallback."
            return f"Elsevier official XML route was not usable ({failure.message}); attempting browser HTML fallback."

        def pii_xml_condition(state: ProviderWaterfallState) -> bool:
            xml_failure = state.failure("xml")
            return bool(
                pii_candidates
                and xml_failure is not None
                and xml_failure.code in _ELSEVIER_PII_RETRYABLE_CODES
            )

        def run_pii_xml(_state: ProviderWaterfallState) -> RawFulltextPayload:
            last_failure: ProviderFailure | None = None
            for pii in pii_candidates:
                try:
                    xml_payload = self._fetch_official_pii_xml_payload(pii)
                except ProviderFailure as exc:
                    propagate_paywall(exc)
                    last_failure = exc
                    continue
                if self._official_payload_is_usable(
                    metadata, xml_payload, context=context
                ):
                    return xml_payload
                keep_partial_xml(xml_payload)
                last_failure = ProviderFailure(
                    NO_RESULT,
                    "Elsevier official PII XML response did not produce enough article body text.",
                )
            if last_failure is not None:
                raise last_failure
            raise ProviderFailure(
                NO_RESULT,
                "Elsevier PII XML fallback did not have a usable PII candidate.",
            )

        steps = [
            ProviderWaterfallStep(
                label="xml",
                condition=lambda _state: bool(self.api_key),
                route_name="xml_api",
                run=run_xml,
                failure_event=fulltext_event("elsevier", "fail", route="xml"),
                failure_warning=xml_failure_warning,
                continue_codes=(
                    NO_RESULT,
                    NO_ACCESS,
                    ERROR,
                    RATE_LIMITED,
                    IDENTITY_MISMATCH,
                ),
            ),
            ProviderWaterfallStep(
                label="pii_xml",
                route_name="xml_api",
                run=run_pii_xml,
                condition=pii_xml_condition,
                failure_event=fulltext_event("elsevier", "fail", route="xml_pii"),
                success_events=(fulltext_event("elsevier", "ok", route="xml_pii"),),
                failure_warning=lambda failure, _state: (
                    f"Elsevier PII XML fallback was not usable ({failure.message}); attempting browser HTML fallback."
                ),
                continue_codes=(
                    NO_RESULT,
                    NO_ACCESS,
                    ERROR,
                    RATE_LIMITED,
                    IDENTITY_MISMATCH,
                ),
            ),
            ProviderWaterfallStep(
                label="html",
                route_name="browser_html",
                run=run_html,
                failure_event=fulltext_event("elsevier", "fail", route="html"),
                failure_warning=lambda failure, _state: (
                    f"Elsevier browser HTML was not usable ({failure.message}); attempting API PDF fallback."
                ),
            ),
            ProviderWaterfallStep(
                label="pdf",
                condition=lambda _state: bool(self.api_key),
                route_name="pdf_api",
                run=lambda _state: self._fetch_official_pdf_payload(
                    normalized_doi,
                    asset_profile=pdf_asset_profile_from_context(context),
                    context=context,
                ),
                failure_event=fulltext_event("elsevier", "fail", route="pdf_api"),
                success_events=(
                    fulltext_event("elsevier", "ok", route="pdf_api"),
                    fulltext_event("elsevier", "ok", route=PDF_FALLBACK),
                ),
                success_warning="Full text was extracted from the Elsevier API PDF fallback.",
                failure_warning=lambda failure, _state: (
                    f"Elsevier API PDF was not usable ({failure.message}); attempting browser PDF fallback."
                ),
            ),
            ProviderWaterfallStep(
                label="browser_pdf",
                route_name="browser_pdf",
                condition=lambda _state: (
                    bootstrap is not None
                    and bootstrap.runtime is not None
                    and bootstrap.runtime_failure is None
                ),
                run=run_browser_pdf,
                failure_event=fulltext_event("elsevier", "fail", route="browser_pdf"),
                success_events=(fulltext_event("elsevier", "ok", route="browser_pdf"),),
            ),
        ]
        steps.extend(
            [
                ProviderWaterfallStep(
                    label="retained_xml",
                    route_name="xml_api",
                    condition=lambda _: retained_xml is not None,
                    run=lambda _: cast(RawFulltextPayload, retained_xml),
                ),
                ProviderWaterfallStep(
                    label="retained_html",
                    route_name="browser_html",
                    condition=lambda _: retained_html is not None,
                    run=lambda _: cast(RawFulltextPayload, retained_html),
                ),
            ]
        )
        payload = run_provider_waterfall(
            steps,
            doi=normalized_doi,
            metadata=metadata,
            context=context,
            client=self,
        )
        if is_xml_content_type(
            payload.content.content_type
        ) and payload.content.diagnostics.get("availability_diagnostics", {}).get(
            "accepted"
        ):
            from ._elsevier_reference_completion import complete_reference_dois

            payload = complete_reference_dois(normalized_doi, payload, context)
        return payload

    def maybe_recover_fetch_result_payload(self, doi, metadata, prepared, **kwargs):
        raw = prepared.raw_payload
        if QUALITY_FLAG_RETAINED_SOURCE_SECTIONS in raw.content.diagnostics.get(
            "extraction", {}
        ).get("quality_flags", ()):
            # The waterfall already exhausted both PDF routes.
            prepared.provisional_article = self.to_article_model(
                metadata, raw, context=kwargs.get("context")
            )
            return prepared
        return super().maybe_recover_fetch_result_payload(
            doi, metadata, prepared, **kwargs
        )

    def to_article_model(
        self,
        metadata: Mapping[str, Any],
        raw_payload: RawFulltextPayload,
        *,
        downloaded_assets: list[Mapping[str, Any]] | None = None,
        asset_failures: list[Mapping[str, Any]] | None = None,
        context: RuntimeContext | None = None,
    ):
        context = self._runtime_context(context)
        if "html" in raw_payload.content.content_type.lower():
            from ._elsevier_html import extract_title

            html = raw_payload.content.body.decode("utf-8", errors="replace")
            title = extract_title(html)
            updates = {"title": title} if title else {}
            observed = normalize_doi(
                (raw_payload.content.diagnostics.get("extraction") or {}).get(
                    "page_doi"
                )
            )
            page_url = raw_payload.content.source_url
            if not observed:
                from ..extraction.html._metadata import parse_html_metadata

                observed = normalize_doi(parse_html_metadata(html, page_url).get("doi"))
            if (
                observed
                and urllib.parse.urlsplit(page_url).hostname
                in {"www.sciencedirect.com", "sciencedirect.com"}
                and extract_elsevier_pii_from_url(page_url)
            ):
                known = metadata.get("doi") or (
                    raw_payload.content.merged_metadata or {}
                ).get("doi")
                identity = validate_extracted_identity(
                    {"doi": known}, None, {"doi": observed}
                )
                if identity.mismatch:
                    raise ProviderFailure(
                        IDENTITY_MISMATCH,
                        identity.reason or "ScienceDirect DOI mismatch.",
                        diagnostics=FailureDiagnostics(
                            details={"identity": identity.to_dict()}
                        ),
                    )
                updates["doi"] = observed
            if updates:
                metadata = {**metadata, **updates}
                raw_payload = replace(
                    raw_payload,
                    content=replace(
                        raw_payload.content,
                        merged_metadata={
                            **(raw_payload.content.merged_metadata or metadata),
                            **updates,
                        },
                    ),
                )
            return super().to_article_model(
                metadata,
                raw_payload,
                downloaded_assets=downloaded_assets,
                asset_failures=asset_failures,
                context=context,
            )
        content = raw_payload.content
        route = normalize_text(
            content.route_kind if content is not None else ""
        ).lower()
        merged_metadata = (
            content.merged_metadata
            if content is not None
            else raw_payload.content.merged_metadata
        )
        article_metadata = (
            merged_metadata if isinstance(merged_metadata, Mapping) else metadata
        )
        doi = normalize_doi(article_metadata.get("doi") or metadata.get("doi"))
        warnings = list(raw_payload.warnings)
        trace = list(raw_payload.trace)

        if route == PDF_FALLBACK:
            markdown_text = str(
                (content.markdown_text if content is not None else "") or ""
            )
            if not markdown_text:
                warnings.append(
                    "Elsevier official PDF fallback did not produce usable Markdown."
                )
                return metadata_only_article(
                    source="elsevier_pdf",
                    metadata=article_metadata,
                    doi=doi or None,
                    warnings=warnings,
                    trace=[
                        *trace,
                        *[fulltext_event("elsevier", "fail", route="parse")],
                    ],
                )
            return article_from_markdown(
                source="elsevier_pdf",
                metadata=article_metadata,
                doi=doi or None,
                markdown_text=markdown_text,
                assets=list(content.extracted_assets if content is not None else []),
                warnings=warnings,
                trace=trace,
            )

        if is_xml_content_type(raw_payload.content.content_type):
            xml_root = elsevier_xml_root_from_payload(
                raw_payload.content.body,
                context=context,
                source_url=raw_payload.content.source_url,
            )
            pseudo_assets = (
                downloaded_assets
                if downloaded_assets
                else extract_elsevier_asset_references(
                    raw_payload.content.body,
                    context=context,
                    source_url=raw_payload.content.source_url,
                    xml_root=xml_root,
                )
            )
            xml_path = Path(
                f"{sanitize_filename(doi or str(metadata.get('title') or 'article'))}.xml"
            )
            structure = build_article_structure(
                provider="elsevier",
                metadata=metadata,
                xml_body=raw_payload.content.body,
                xml_path=xml_path,
                assets=[dict(item) for item in pseudo_assets],
                xml_root=xml_root,
            )
            if structure is not None:
                completion = (
                    content.diagnostics.get("reference_doi_completion", {})
                    if content is not None
                    else {}
                )
                for match in completion.get("matches", []):
                    index = match["index"]
                    if 0 <= index < len(structure.references):
                        reference = structure.references[index]
                        if not reference.doi:
                            reference.doi = match["doi"]
                            from ._elsevier_xml_rules import (
                                complete_elsevier_reference_doi,
                            )

                            reference.raw = complete_elsevier_reference_doi(
                                reference.raw, match["doi"]
                            )
                xml_article_metadata = dict(article_metadata)
                xml_article_metadata["title"] = structure.title
                xml_article_metadata["keywords"] = list(
                    dict.fromkeys(
                        [
                            *(article_metadata.get("keywords") or []),
                            *structure.keywords,
                        ]
                    )
                )
                if structure.authors:
                    existing_authors = [
                        normalize_text(str(item))
                        for item in (article_metadata.get("authors") or [])
                        if normalize_text(str(item))
                    ]
                    xml_article_metadata["authors"] = dedupe_authors(
                        [*structure.authors, *existing_authors]
                    )
                return article_from_structure(
                    source="elsevier_xml",
                    metadata=xml_article_metadata,
                    doi=doi or None,
                    abstract_lines=structure.abstract_lines,
                    abstract_sections=structure.abstract_sections,
                    body_lines=[],
                    body_sections=structure.body_sections,
                    quality_flags=[QUALITY_FLAG_RETAINED_SOURCE_SECTIONS]
                    if content.diagnostics.get("retained_source_sections")
                    else [],
                    figure_entries=structure.figure_entries,
                    table_entries=structure.table_entries,
                    supplement_entries=structure.supplement_entries,
                    conversion_notes=structure.conversion_notes,
                    references=structure.references,
                    semantic_losses=structure.semantic_losses,
                    warnings=warnings,
                    trace=trace,
                    inline_figure_keys=sorted(structure.used_figure_keys),
                    inline_table_keys=sorted(structure.used_table_keys),
                )
        if raw_payload.content.content_type.startswith("text/"):
            try:
                text = raw_payload.content.body.decode("utf-8", errors="replace")
            except Exception:
                text = ""
            if text.strip():
                warnings.append(
                    "Official full text was not available in XML format; returned plain text instead."
                )
            return article_from_markdown(
                source="elsevier_xml",
                metadata=article_metadata,
                doi=doi or None,
                markdown_text=text,
                warnings=warnings,
                trace=trace,
            )
        warnings.append(
            "Official full text was not convertible to AI-friendly Markdown."
        )
        return metadata_only_article(
            source="elsevier_xml",
            metadata=article_metadata,
            doi=doi or None,
            warnings=warnings,
            trace=trace,
        )

    def describe_artifacts(
        self,
        raw_payload: RawFulltextPayload,
        *,
        downloaded_assets: list[Mapping[str, Any]] | None = None,
        asset_failures: list[Mapping[str, Any]] | None = None,
    ) -> ProviderArtifacts:
        artifacts = ProviderClient.describe_artifacts(
            self,
            raw_payload,
            downloaded_assets=downloaded_assets,
            asset_failures=asset_failures,
        )
        content = raw_payload.content
        route = normalize_text(
            content.route_kind if content is not None else ""
        ).lower()
        if route != PDF_FALLBACK:
            return artifacts
        pdf_assets = list(content.extracted_assets if content is not None else [])
        return ProviderArtifacts(
            assets=[*list(artifacts.assets), *pdf_assets],
            asset_failures=list(artifacts.asset_failures),
            allow_related_assets=False,
            text_only=not pdf_assets,
            skip_trace=[download_event("elsevier_assets_skipped_text_only")]
            if not pdf_assets
            else [],
        )


PROVIDER_BUNDLE = ProviderBundle(
    browser_asset_policy=BrowserAssetPolicy(
        click_supplements=True, target_match_kinds=("*",)
    ),
    browser_page_policy=BrowserPagePolicy(
        document_hosts=("sciencedirect.com", "www.sciencedirect.com"),
        document_matches=_elsevier_html.main_document_matches,
    ),
    render_policy=ProviderRenderPolicy(finalize_markdown=_finalize_elsevier_markdown),
    client_factory=ElsevierClient,
    catalog=_PROVIDER_SPEC,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        availability=AvailabilityPolicy(
            name="elsevier",
            overrides=ELSEVIER_AVAILABILITY_OVERRIDES,
            paywall_gate_selectors=".access-options, #access-options, .accessbar, .purchase-options, .preview",
            paywall_gate_pattern=r"purchase (?:pdf|full text|access)|get access|access through your (?:institution|organization)",
            paywall_body_selector="#body",
            paywall_paragraph_selector="p, .para, div[id^='para'], div[id^='spara']",
        ),
    ),
    sources=_PROVIDER_DEFINITION.sources,
)

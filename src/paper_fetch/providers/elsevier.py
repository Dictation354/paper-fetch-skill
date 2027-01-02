"""Elsevier provider client and XML asset helpers."""

from __future__ import annotations

import urllib.parse
import uuid
from collections.abc import Mapping
from dataclasses import asdict, replace
from types import SimpleNamespace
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
from ..models.builders import (
    article_from_markdown,
    build_metadata,
    metadata_only_article,
)
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..models.schema import AssetProfile
from ..models.sections import first_abstract_text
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
from ..tracing import fulltext_event
from ..utils import (
    normalize_text,
)
from . import _elsevier_api, _elsevier_assets, _elsevier_html
from ._article_markdown_elsevier_document import (
    build_article_structure,
    completed_references,
)
from ._definitions import PROVIDER_DEFINITIONS
from ._elsevier_navigation import PREFIX
from ._elsevier_xml import (
    elsevier_pii_candidates_from_metadata,
    elsevier_xml_root_from_payload,
)
from ._payloads import article_from_provider_payload
from ._pdf_common import (
    PdfFetchFailure,
    pdf_asset_profile_from_context,
)
from ._registry import (
    BrowserAssetPolicy,
    BrowserPagePolicy,
    ProviderBundle,
)
from ._waterfall import (
    ProviderWaterfallState,
    WaterfallStep,
    run_provider_waterfall,
)
from .base import (
    PreparedFetchResultPayload,
    ProviderFailure,
    ProviderStatusResult,
    RawFulltextPayload,
    build_provider_status_check,
    summarize_capability_status,
)
from .browser_runtime.types import BrowserHtmlReadiness, BrowserRuntimeFailure
from .browser_workflow import bootstrap as browser_bootstrap
from .browser_workflow import mathjax
from .browser_workflow import pdf_fallback as browser_pdf_fallback
from .browser_workflow.client import BrowserWorkflowClient
from .browser_workflow.profile import ProviderBrowserProfile

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["elsevier"]

_ELSEVIER_PII_RETRYABLE_CODES = frozenset({ERROR, RATE_LIMITED, IDENTITY_MISMATCH})


_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog


ELSEVIER_BROWSER_PROFILE = ProviderBrowserProfile(
    catalog=_PROVIDER_SPEC,
    html_readiness=BrowserHtmlReadiness(wait_for_article_body=True),
    supplementary_index_wait_seconds=8.0,
)


class ElsevierClient(BrowserWorkflowClient):
    name = _PROVIDER_SPEC.name

    def replay_source(self, bundle, context):
        if bundle.info["representation"] != "xml":
            return super().replay_source(bundle, context)
        info = bundle.info
        doi, url, mime = info["doi"], info["source_url"], info["content_type"]
        import json

        from ..source_snapshot import SourceInputs
        from ._payloads import build_provider_payload

        body = bundle.primary
        assert body is not None
        from ._elsevier_reference_completion import replay_reference_dois
        from ._elsevier_xml import (
            elsevier_xml_root_from_payload,
            extract_elsevier_xml_identity,
        )
        from .base import PreparedFetchResultPayload

        root = elsevier_xml_root_from_payload(body, context=context, source_url=url)
        diagnostics = extract_elsevier_xml_identity(
            body, xml_root=root, context=context, source_url=url
        )
        inputs = SourceInputs()
        if evidence := bundle.resources.get("reference_completion.json"):
            retained = json.loads(evidence)
            for match in retained:
                name = match.get("source_name")
                if name and name in bundle.resources and name not in inputs.resources:
                    inputs.add_resource(
                        name, bundle.resources[name], match["source_url"], "json"
                    )
            inputs.add_resource(
                "reference_completion.json", evidence, url, "json", root=retained
            )
            diagnostics["reference_doi_completion"] = replay_reference_dois(
                doi, root, retained
            )
        payload = build_provider_payload(
            provider=self.name,
            route_kind=info["route_kind"],
            route_name=info["route_name"],
            source_url=url,
            content_type=mime,
            body=body,
            diagnostics=diagnostics,
            source_inputs=inputs,
        )
        self._official_payload_is_usable(
            bundle.metadata,
            PreparedFetchResultPayload(raw_payload=payload),
            context=context,
        )
        return payload

    def download_materials(
        self, doi, metadata, raw, assets, output_dir, result, context
    ):
        from ._elsevier_assets import _object_request_headers
        from .supplementary import download_material_files

        return download_material_files(
            self,
            doi,
            assets,
            output_dir,
            context,
            headers=self._base_headers("*/*"),
            candidate_headers_filter=_object_request_headers,
            sensitive_headers=("x-els-apikey",),
        )

    def attached_materials(self, doi, metadata, raw, context, verified):
        assets, failures, verified, url = super().attached_materials(
            doi, metadata, raw, context, verified
        )
        if "html" not in raw.content.content_type.lower():
            assets = [
                row for row in assets if row.get("source_kind") != "accepted_manuscript"
            ]
        return assets, failures, verified, url

    def supplementary_xml_assets(self, doi, metadata, inputs, context):
        from .supplementary import _verify_identity

        root = inputs.sources.roots["primary"]
        body = inputs.primary
        from ._elsevier_xml import (
            extract_elsevier_xml_identity,
            first_xml_child_text,
        )

        identity = extract_elsevier_xml_identity(body, xml_root=root)
        evidence = identity.get("identity_evidence", {})
        _verify_identity(
            metadata,
            {
                **evidence,
                "doi": evidence.get("doi") or first_xml_child_text(root, "doi"),
            },
        )
        from ._elsevier_assets import elsevier_materials

        assets = elsevier_materials(inputs)
        return assets, {}

    def supplementary_xml_response(self, url):
        return self.transport.request(
            "GET",
            url,
            headers=self._base_headers("text/xml"),
            timeout=60,
            retry_on_transient=True,
            query={"view": "FULL"},
        )

    def supplementary_xml_urls(self, doi, metadata, context):
        yield self._official_article_url(doi)

    def supplementary_index(self, doi, metadata, context, *, download):
        from .supplementary import _http_index, _xml_index

        return _xml_index(self, doi, metadata, context=context) or _http_index(
            self, doi, metadata, context, download=download
        )

    profile = ELSEVIER_BROWSER_PROFILE

    _fetch_official_pdf_payload = _elsevier_api._fetch_official_pdf_payload
    _fetch_official_pii_xml_payload = _elsevier_api._fetch_official_pii_xml_payload
    _fetch_official_xml_payload = _elsevier_api._fetch_official_xml_payload
    _fetch_official_xml_payload_from_url = (
        _elsevier_api._fetch_official_xml_payload_from_url
    )
    _official_abstract_pii_url = _elsevier_api._official_abstract_pii_url
    _official_abstract_url = _elsevier_api._official_abstract_url
    _official_article_pii_url = _elsevier_api._official_article_pii_url
    _official_article_url = _elsevier_api._official_article_url
    _official_payload_is_usable = _elsevier_api._official_payload_is_usable
    fetch_metadata = _elsevier_api.fetch_metadata
    download_related_assets = _elsevier_assets.download_related_assets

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
        from .browser_runtime.api import probe_runtime_status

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

    def pdf_candidates_from_html(
        self, html_text: str, source_url: str, *, doi: str
    ) -> list[str]:
        from ._elsevier_html import browser_pdf_candidates

        return browser_pdf_candidates(html_text, source_url, expected_doi=doi)

    def pdf_candidates(self, doi, metadata):
        return [
            f"https://www.sciencedirect.com/science/article/pii/{pii}/pdfft?isDTMRedir=true&download=true"
            for pii in elsevier_pii_candidates_from_metadata(metadata)
        ]

    def _download_browser_backed_related_assets(self, *args, assets=None, **kwargs):
        if assets is not None:
            from ..extraction.html.assets.identity import html_asset_is_supplementary

            # Older ScienceDirect selections may only carry the primary CDN URL.
            assets = [
                asset
                if html_asset_is_supplementary(asset)
                else {
                    **asset,
                    "download_url": asset.get("download_url")
                    or asset.get("full_size_url")
                    or asset.get("url"),
                }
                for asset in assets
            ]
        return super()._download_browser_backed_related_assets(
            *args, assets=assets, **kwargs
        )

    def fetch_raw_fulltext(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        return self.prepare_fetch_result_payload(
            doi, metadata, context=context
        ).raw_payload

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
                NOT_SUPPORTED, "Elsevier full-text retrieval requires a DOI."
            )
        pii_candidates = elsevier_pii_candidates_from_metadata(metadata)
        bootstrap = None
        retained_xml: RawFulltextPayload | None = None
        retained_html: RawFulltextPayload | None = None

        def run_html(_state):
            nonlocal bootstrap, retained_html
            bootstrap = browser_bootstrap.bootstrap_browser_workflow(
                self,
                normalized_doi,
                metadata,
                context=context,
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
                return browser_pdf_fallback.fetch_seeded_browser_pdf_payload(
                    provider=self.name,
                    doi=normalized_doi,
                    expected_title=metadata.get("title"),
                    runtime=bootstrap.runtime,
                    pdf_candidates=bootstrap.pdf_candidates,
                    html_candidates=bootstrap.html_candidates,
                    landing_page_url=bootstrap.landing_page_url,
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

        prepared: PreparedFetchResultPayload | None = None

        def usable_xml(payload: RawFulltextPayload) -> bool:
            nonlocal prepared
            prepared = PreparedFetchResultPayload(raw_payload=payload)
            return self._official_payload_is_usable(metadata, prepared, context=context)

        def keep_partial_xml(payload):
            nonlocal retained_xml
            if retained_xml is None and payload.content.diagnostics.get(
                "retained_source_sections"
            ):
                retained_xml = payload

        def run_xml(_state: ProviderWaterfallState) -> RawFulltextPayload:
            xml_payload = self._fetch_official_xml_payload(
                normalized_doi, context=context
            )
            if usable_xml(xml_payload):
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
                    xml_payload = self._fetch_official_pii_xml_payload(
                        pii, context=context
                    )
                except ProviderFailure as exc:
                    propagate_paywall(exc)
                    last_failure = exc
                    continue
                if usable_xml(xml_payload):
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
            WaterfallStep(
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
            WaterfallStep(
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
            WaterfallStep(
                label="html",
                route_name="browser_html",
                run=run_html,
                failure_event=fulltext_event("elsevier", "fail", route="html"),
                failure_warning=lambda failure, _state: (
                    f"Elsevier browser HTML was not usable ({failure.message}); attempting API PDF fallback."
                ),
            ),
            WaterfallStep(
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
            WaterfallStep(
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
                WaterfallStep(
                    label="retained_xml",
                    route_name="xml_api",
                    condition=lambda _: retained_xml is not None,
                    run=lambda _: cast(RawFulltextPayload, retained_xml),
                ),
                WaterfallStep(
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
            client=self,
        )
        if is_xml_content_type(
            payload.content.content_type
        ) and payload.content.diagnostics.get("availability_diagnostics", {}).get(
            "accepted"
        ):
            from ._elsevier_reference_completion import complete_reference_dois

            payload = complete_reference_dois(normalized_doi, payload, context)
            if (
                prepared is not None
                and prepared.raw_payload is payload
                and prepared.provisional_article is not None
                and not payload.content.diagnostics.get(
                    "reference_doi_completion", {}
                ).get("matches")
            ):
                article = prepared.provisional_article
                article.trace = list(payload.trace)
                article.quality.warnings = list(
                    dict.fromkeys([*payload.warnings, *article.quality.warnings])
                )
                return prepared
        return PreparedFetchResultPayload(raw_payload=payload)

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
            content = self.ensure_html_markdown(
                raw_payload, metadata, context=context
            ).content
            extraction = content.diagnostics.get("extraction") or {}
            title = extraction.get("title")
            updates = {"title": title} if title else {}
            observed = normalize_doi(extraction.get("page_doi"))
            page_url = content.source_url
            if "page_doi" not in extraction:
                from ..extraction.html._metadata import parse_html_metadata

                html = content.body.decode("utf-8", errors="replace")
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
        article, _ = self._build_official_article(
            metadata,
            raw_payload,
            context=context,
            downloaded_assets=downloaded_assets,
            asset_failures=asset_failures,
        )
        return article

    def _ensure_xml_structure(self, article_metadata, raw_payload, context):
        content = raw_payload.content
        if content.body_sections is None:
            root = elsevier_xml_root_from_payload(
                content.body, context=context, source_url=content.source_url
            )
            if root is not None:
                extracted = build_article_structure(
                    metadata=article_metadata,
                    xml_body=content.body,
                    source_url=content.source_url,
                    xml_root=root,
                )
                assert extracted is not None
                if content.source_inputs:
                    extracted.inputs.merge_children(content.source_inputs)
                observed = build_metadata(extracted.metadata)
                observed.abstract = (
                    first_abstract_text(
                        abstract_text=observed.abstract,
                        sections=extracted.abstract_sections,
                    )
                    or None
                )
                structured = SimpleNamespace(
                    sections=extracted.body_sections, metadata=observed
                )
                availability = (
                    _elsevier_api.assess_structured_article_fulltext_availability(
                        structured, title=observed.title
                    )
                )
                content = replace(
                    content,
                    source_inputs=extracted.inputs,
                    merged_metadata=extracted.metadata,
                    body_sections=extracted.body_sections,
                    extracted_assets=extracted.assets,
                    diagnostics={
                        **content.diagnostics,
                        "availability_diagnostics": availability.to_dict(),
                        "extraction": {
                            "abstract_sections": extracted.abstract_sections,
                            "references": extracted.references,
                            "references_count": len(extracted.references),
                            "assets_count": len(extracted.assets),
                            "conversion_notes": extracted.conversion_notes,
                            "semantic_losses": asdict(extracted.semantic_losses),
                        },
                    },
                )
                raw_payload.content = content
        return content

    def _build_official_article(
        self,
        metadata,
        raw_payload,
        *,
        context,
        downloaded_assets=None,
        asset_failures=None,
    ):
        content = raw_payload.content
        route = normalize_text(content.route_kind).lower()
        merged_metadata = content.merged_metadata
        article_metadata = (
            merged_metadata if isinstance(merged_metadata, Mapping) else metadata
        )
        doi = normalize_doi(article_metadata.get("doi") or metadata.get("doi"))
        warnings = list(raw_payload.warnings)
        trace = list(raw_payload.trace)

        if route == PDF_FALLBACK:
            markdown_text = str(content.markdown_text or "")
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
                ), None
            return article_from_markdown(
                source="elsevier_pdf",
                metadata=article_metadata,
                doi=doi or None,
                markdown_text=markdown_text,
                assets=list(content.extracted_assets),
                warnings=warnings,
                trace=trace,
            ), None

        if is_xml_content_type(content.content_type):
            content = self._ensure_xml_structure(article_metadata, raw_payload, context)
            if content.body_sections is not None:
                diagnostics = content.diagnostics
                extraction = diagnostics["extraction"]
                matches = diagnostics.get("reference_doi_completion", {}).get(
                    "matches", ()
                )
                if matches or diagnostics.get("retained_source_sections"):
                    extraction = dict(extraction)
                    if matches:
                        extraction["references"] = completed_references(
                            extraction["references"], matches
                        )
                    if diagnostics.get("retained_source_sections"):
                        extraction["quality_flags"] = [
                            QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
                        ]
                    raw_payload.content = replace(
                        content, diagnostics={**diagnostics, "extraction": extraction}
                    )
                article = article_from_provider_payload(
                    article_metadata,
                    raw_payload,
                    source="elsevier_xml",
                    provider_label="Elsevier",
                    empty_warning="Official XML contained no article sections.",
                    asset_profile=context.download_profile if context else None,
                    downloaded_assets=downloaded_assets,
                    asset_failures=asset_failures,
                )
                return article, diagnostics.get("availability_diagnostics")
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
            ), None
        warnings.append(
            "Official full text was not convertible to AI-friendly Markdown."
        )
        return metadata_only_article(
            source="elsevier_xml",
            metadata=article_metadata,
            doi=doi or None,
            warnings=warnings,
            trace=trace,
        ), None


class _ElsevierPagePolicy(BrowserPagePolicy):
    accepts_document = staticmethod(_elsevier_html.main_document_matches)


PROVIDER_BUNDLE = ProviderBundle(
    plain_text_source=True,
    attachment_role=_elsevier_html.attachment_role,
    xml_attachments=_elsevier_assets.xml_attachments,
    xml_cross_ref_prefix="#" + PREFIX,
    browser_pdf_mode="seeded_browser",
    browser_asset_policy=BrowserAssetPolicy(
        preview_fallback=False,
        figure_page_discovery=False,
        click_supplements="serial",
        target_match_kinds=("*",),
    ),
    browser_page_policy=_ElsevierPagePolicy(
        prepare_browser_page=mathjax.prepare_browser_page,
        public_article_fields=_elsevier_html.public_article_fields,
        register_article_inputs=_elsevier_html.register_article_inputs,
        body_selectors=("#body",),
        snapshot="main",
        document_hosts=("sciencedirect.com", "www.sciencedirect.com"),
    ),
    client_factory=ElsevierClient,
    catalog=_PROVIDER_SPEC,
    html_rules=ProviderHtmlRules(
        license_scope="#article .content-meta-title-authors > .content-meta > .content-meta-license",
        name=_PROVIDER_DEFINITION.rules_name,
        availability=AvailabilityPolicy(
            overrides=ELSEVIER_AVAILABILITY_OVERRIDES,
            paywall_gate_selectors=".access-options, #access-options, .accessbar, .purchase-options, .preview",
            paywall_gate_pattern=r"purchase (?:pdf|full text|access)|get access|access through your (?:institution|organization)",
            paywall_body_selector="#body",
            paywall_paragraph_selector="p, .para, div[id^='para'], div[id^='spara']",
        ),
    ),
)

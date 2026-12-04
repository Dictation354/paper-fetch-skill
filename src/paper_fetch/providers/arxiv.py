"""arXiv provider client orchestration."""

from __future__ import annotations

import re
import time
import urllib.parse
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from ..arxiv_id import (
    arxiv_id_from_query,
    arxiv_id_from_url,
    canonical_arxiv_abs_url,
    canonical_arxiv_doi,
    canonical_arxiv_html_url,
    canonical_arxiv_pdf_url,
    normalize_arxiv_id,
)
from ..config import build_publisher_user_agent
from ..extraction.html import assets as html_assets
from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import ProviderHtmlRules
from ..failure import FailureDiagnostics
from ..http import (
    PDF_MIME_TYPE,
    HttpTransport,
    RequestFailure,
)
from ..metadata.types import ProviderMetadata
from ..models import (
    AssetProfile,
    SourceKind,
    article_from_markdown,
    metadata_only_article,
)
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..quality.access_boundary import propagate_paywall, raise_for_paywall
from ..reason_codes import NO_ACCESS, NO_RESULT, NOT_SUPPORTED, OK, PDF_FALLBACK
from ..runtime import RuntimeContext
from ..tracing import download_event, fulltext_event
from ..utils import empty_asset_results, normalize_text
from ._arxiv_asset_strategy import (
    ArxivHtmlAssetDownloadPlan,
    download_arxiv_html_figure_assets,
)
from ._arxiv_assets import (
    ARXIV_IMAGE_ACCEPT,
    discover_arxiv_ancillary_assets,
    inline_arxiv_source_assets_in_markdown,
    reconcile_arxiv_body_assets,
)
from ._arxiv_browser import ArxivBrowser
from ._arxiv_html import _extract_arxiv_html_markdown, _looks_like_html
from ._arxiv_metadata import (
    _arxiv_id_from_metadata_or_doi,
    _first_header_value,
    _merge_arxiv_metadata_layers,
    _minimal_arxiv_metadata,
    arxiv_metadata_probe_short_circuit,
    metadata_from_abstract,
)
from ._definitions import PROVIDER_DEFINITIONS
from ._payloads import build_provider_payload
from ._pdf_common import (
    PdfFetchFailure,
    filename_from_headers,
    looks_like_pdf_payload,
    pdf_asset_output_dir,
    pdf_asset_profile_from_context,
    pdf_fetch_result_assets,
    pdf_fetch_result_from_bytes,
    pdf_fetch_result_warnings,
    pdf_max_bytes,
)
from ._registry import ProviderBundle
from ._waterfall import (
    DEFAULT_WATERFALL_CONTINUE_CODES,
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
    map_request_failure,
)

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["arxiv"]
_CONTINUE_CODES = tuple(
    code
    for code in DEFAULT_WATERFALL_CONTINUE_CODES
    if code not in {NO_ACCESS, "identity_mismatch"}
)


def _verify_document_url(final_url: str, requested_id: str) -> None:
    observed = arxiv_id_from_query(final_url)
    if not observed:
        raise ProviderFailure(
            NO_RESULT, f"arXiv did not return a paper document at {final_url}."
        )
    if requested_id not in {observed, re.sub(r"v\d+$", "", observed)}:
        raise ProviderFailure(
            "identity_mismatch",
            "arXiv document redirected to a different paper or version.",
        )


def _arxiv_request_failure(exc):
    if exc.status_code == 402:
        return ProviderFailure(
            NO_ACCESS, str(exc), diagnostics=FailureDiagnostics(http_status=402)
        )
    return map_request_failure(exc)


class ArxivClient(ProviderClient):
    name = "arxiv"

    def __init__(
        self,
        transport: HttpTransport,
        env: Mapping[str, str],
    ) -> None:
        self.transport = transport
        self.env = dict(env)
        self.user_agent = build_publisher_user_agent(env)

    def browser(self, context, arxiv_id, *, fulltext=False):
        return ArxivBrowser(context, arxiv_id, fulltext=fulltext)

    def probe_status(self) -> ProviderStatusResult:
        from .browser_runtime.api import probe_runtime_status

        status = probe_runtime_status(self.env, provider=self.name)
        for route in _PROVIDER_DEFINITION.catalog.routes:
            status.checks.append(
                build_provider_status_check(
                    route.name,
                    OK if status.available else status.status,
                    "arXiv body assets via HTTP with browser recovery; ancillary files via the browser."
                    if route.kind == "assets"
                    else f"arXiv {route.kind} via the platform browser.",
                    details={
                        "mode": route.name,
                        "transport": "direct_then_browser"
                        if route.kind == "assets"
                        else "browser",
                    },
                )
            )
        return status

    def _image_headers(self) -> dict[str, str]:
        return {
            "Accept": ARXIV_IMAGE_ACCEPT,
            "User-Agent": self.user_agent,
        }

    def _read_abstract(self, browser, arxiv_id):
        url = canonical_arxiv_abs_url(arxiv_id)
        try:
            response = browser.read_page(url)
        except RequestFailure as exc:
            raise _arxiv_request_failure(exc) from exc
        abstract = BeautifulSoup(response["body"].decode("utf-8"), "lxml")
        metadata = metadata_from_abstract(abstract, arxiv_id)
        if response["url"] not in {url, metadata["landing_page_url"]}:
            raise ProviderFailure(
                "identity_mismatch",
                "arXiv abstract page redirected to a different paper or version.",
            )
        return metadata, abstract

    def fetch_metadata(self, query: Mapping[str, str | None]) -> ProviderMetadata:
        arxiv_id = _arxiv_id_from_metadata_or_doi(query.get("doi"), query)
        if not arxiv_id:
            raise ProviderFailure(
                NOT_SUPPORTED,
                "arXiv metadata retrieval requires an arXiv ID or arXiv DOI.",
            )
        with self._runtime_context(None) as context:
            return self._read_abstract(self.browser(context, arxiv_id), arxiv_id)[0]

    def _ensure_derived_metadata(
        self, doi: str, metadata: Mapping[str, Any]
    ) -> ProviderMetadata:
        arxiv_id = _arxiv_id_from_metadata_or_doi(doi, metadata)
        if not arxiv_id:
            raise ProviderFailure(
                NOT_SUPPORTED,
                "arXiv full-text retrieval requires an arXiv ID or arXiv DOI.",
            )
        return _minimal_arxiv_metadata(arxiv_id, doi=doi, metadata=metadata)

    def _payload_with_abstract_metadata(
        self,
        payload: RawFulltextPayload,
        *,
        derived_metadata: Mapping[str, Any],
        abstract_metadata: Mapping[str, Any] | None,
        metadata_warnings: Sequence[str],
    ) -> RawFulltextPayload:
        warnings = [*list(payload.warnings), *list(metadata_warnings)]
        if not abstract_metadata:
            payload.warnings = warnings
            return payload
        content = payload.content
        content_metadata = content.merged_metadata
        references = (
            list(content_metadata.get("references") or [])
            if isinstance(content_metadata, Mapping)
            else []
        )
        merged_metadata = _merge_arxiv_metadata_layers(
            derived_metadata,
            html_metadata=content_metadata
            if isinstance(content_metadata, Mapping)
            else None,
            abstract_metadata=abstract_metadata,
            references=references,
        )
        fixed_id = str(derived_metadata.get("arxiv_id") or "")
        if re.search(r"v\d+$", fixed_id):
            merged_metadata = _minimal_arxiv_metadata(
                fixed_id, doi=None, metadata=merged_metadata
            )
        payload.content = replace(payload.content, merged_metadata=merged_metadata)
        payload.warnings = warnings
        return payload

    def _fetch_html_payload(
        self, abstract_metadata: Mapping[str, Any], browser
    ) -> RawFulltextPayload:
        arxiv_id = normalize_arxiv_id(str(abstract_metadata.get("arxiv_id") or ""))
        html_url = normalize_text(
            str(abstract_metadata.get("html_url") or "")
        ) or canonical_arxiv_html_url(arxiv_id)
        if not html_url:
            raise ProviderFailure(
                NO_RESULT, "arXiv metadata did not expose an HTML candidate."
            )
        try:
            response = browser.read_page(html_url)
        except RequestFailure as exc:
            raise _arxiv_request_failure(exc) from exc

        body = bytes(response.get("body") or b"")
        final_url = urllib.parse.urljoin(
            html_url, normalize_text(str(response.get("url") or "")) or html_url
        )
        _verify_document_url(final_url, arxiv_id)
        content_type = _first_header_value(
            response.get("headers"), "content-type", "text/html"
        )
        if not _looks_like_html(content_type, body):
            raise ProviderFailure(
                NO_RESULT, "arXiv official HTML candidate did not return HTML."
            )
        html_text = body.decode("utf-8", errors="replace")
        extraction = _extract_arxiv_html_markdown(
            html_text, final_url, metadata=abstract_metadata
        )
        return build_provider_payload(
            provider=self.name,
            route_kind="html",
            route_name="browser_html",
            source_url=final_url,
            content_type=content_type,
            body=body,
            fetcher=browser.config.backend,
            markdown_text=extraction.markdown_text,
            body_sections=extraction.body_sections,
            merged_metadata=extraction.merged_metadata,
            diagnostics={
                "availability_diagnostics": extraction.diagnostics,
                "extraction": extraction.diagnostics.get("extraction"),
                "body_image_urls": sorted(extraction.body_image_urls),
                "semantic_losses": extraction.diagnostics.get("semantic_losses"),
            },
            reason="Downloaded full text from arXiv official HTML.",
            extracted_assets=extraction.extracted_assets,
            warnings=extraction.warnings,
            trace_events=[fulltext_event(self.name, "ok", route="html")],
        )

    def _fetch_pdf_payload(
        self,
        abstract_metadata: Mapping[str, Any],
        *,
        previous_failure_message: str,
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        arxiv_id = normalize_arxiv_id(str(abstract_metadata.get("arxiv_id") or ""))
        url = canonical_arxiv_pdf_url(arxiv_id)
        effective_asset_profile = pdf_asset_profile_from_context(context)
        try:
            browser = self.browser(context, arxiv_id)
            response = browser.read_file(url, limit=pdf_max_bytes())
        except RequestFailure as exc:
            raise _arxiv_request_failure(exc) from exc
        body, final_url = response["body"], response["url"]
        _verify_document_url(final_url, arxiv_id)
        headers = response["headers"]
        if not looks_like_pdf_payload(
            _first_header_value(headers, "content-type"), body, final_url
        ):
            raise_for_paywall(
                body,
                provider=self.name,
                source_url=final_url,
                metadata=abstract_metadata,
            )
            raise ProviderFailure(
                NO_RESULT, "arXiv PDF candidate did not return a PDF."
            )
        try:
            pdf_result = pdf_fetch_result_from_bytes(
                artifact_dir=None,
                source_url=url,
                final_url=final_url,
                pdf_bytes=body,
                bytes_transport="browser_response",
                suggested_filename=filename_from_headers(headers),
                asset_profile=effective_asset_profile,
                asset_output_dir=pdf_asset_output_dir(
                    context,
                    asset_profile=effective_asset_profile,
                    doi=abstract_metadata["doi"],
                ),
                expected_identity=abstract_metadata,
            )
        except PdfFetchFailure as exc:
            propagate_paywall(exc)
            raise ProviderFailure(NO_RESULT, exc.message) from exc
        return build_provider_payload(
            provider=self.name,
            route_kind=PDF_FALLBACK,
            route_name="browser_pdf",
            source_url=final_url,
            content_type=PDF_MIME_TYPE,
            body=pdf_result.pdf_bytes,
            fetcher=browser.config.backend,
            markdown_text=pdf_result.markdown_text,
            merged_metadata=abstract_metadata,
            diagnostics={
                PDF_FALLBACK: {
                    "candidates": [url],
                    "bytes_transport": "browser_response",
                    "previous_failure_message": previous_failure_message,
                }
            },
            reason="Downloaded full text from arXiv PDF fallback after arXiv official HTML was not usable.",
            suggested_filename=pdf_result.suggested_filename,
            extracted_assets=pdf_fetch_result_assets(pdf_result),
            html_failure_message=previous_failure_message,
            warnings=[
                *pdf_fetch_result_warnings(pdf_result),
                "Full text was extracted from arXiv PDF fallback after arXiv official HTML was not usable.",
            ],
            needs_local_copy=True,
        )

    def fetch_raw_fulltext(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        if context is None:
            with self._runtime_context(None) as owned:
                return self.fetch_raw_fulltext(doi, metadata, context=owned)
        derived_metadata = self._ensure_derived_metadata(doi, metadata)
        arxiv_id = str(derived_metadata.get("arxiv_id") or "")
        browser = self.browser(context, arxiv_id, fulltext=True)
        started = time.monotonic()
        metadata_warnings = []
        ancillary = None
        want_ancillary = (
            context.asset_profile == "all"
            and context.artifact_store is not None
            and context.artifact_store.asset_download_dir is not None
        )
        try:
            abstract_metadata, abstract = self._read_abstract(browser, arxiv_id)
        except ProviderFailure as exc:
            propagate_paywall(exc)
            if exc.code in {
                NO_ACCESS,
                "publisher_access_denied",
                "identity_mismatch",
                "not_configured",
            }:
                raise
            abstract_metadata = None
            metadata_warnings.append(
                f"arXiv abstract metadata unavailable for {arxiv_id}: {exc.message}"
            )
            if want_ancillary:
                ancillary = {
                    "assets": [],
                    "asset_failures": [
                        {
                            "kind": "supplementary",
                            "section": "supplementary",
                            "source_url": canonical_arxiv_abs_url(arxiv_id),
                            "reason": "arxiv_ancillary_discovery_failed",
                            "message": exc.message,
                        }
                    ],
                }
        elapsed = time.monotonic() - started
        if abstract_metadata:
            arxiv_id = abstract_metadata["arxiv_id"]
            derived_metadata = _minimal_arxiv_metadata(
                arxiv_id, doi=doi, metadata=derived_metadata
            )
            if want_ancillary:
                _, ancillary = discover_arxiv_ancillary_assets(
                    browser,
                    arxiv_id,
                    user_agent=self.user_agent,
                    context=context,
                    abstract=abstract,
                )

        partial: RawFulltextPayload | None = None

        def run_html(_state: ProviderWaterfallState) -> RawFulltextPayload:
            nonlocal partial
            result = self._fetch_html_payload(derived_metadata, browser)
            verdict = result.content.diagnostics["availability_diagnostics"]
            if not verdict["accepted"]:
                if (
                    result.content.body_sections
                    or (result.content.merged_metadata or {}).get("abstract")
                    or (result.content.merged_metadata or {}).get("references")
                ):
                    result.trace = []
                    partial = result
                raise ProviderFailure(
                    NO_RESULT, "arXiv official HTML did not expose enough body text."
                )
            return result

        def retain_partial(_state: ProviderWaterfallState) -> RawFulltextPayload:
            assert partial is not None
            return partial

        def run_pdf(state: ProviderWaterfallState) -> RawFulltextPayload:
            failure_messages = [
                f"{label}: {failure.message}"
                for label in ("html",)
                if (failure := state.failure(label)) is not None
            ]
            previous_failure_message = (
                "; ".join(failure_messages) or "arXiv official HTML route failed."
            )
            return self._fetch_pdf_payload(
                {**derived_metadata, **(abstract_metadata or {})},
                previous_failure_message=previous_failure_message,
                context=context,
            )

        payload = run_provider_waterfall(
            [
                ProviderWaterfallStep(
                    label="html",
                    route_name="browser_html",
                    run=run_html,
                    failure_event=fulltext_event(self.name, "fail", route="html"),
                    success_events=(fulltext_event(self.name, "ok", route="html"),),
                    continue_codes=_CONTINUE_CODES,
                    failure_warning=lambda failure, _state: (
                        "arXiv official HTML route was not usable "
                        f"({failure.message}); attempting PDF fallback."
                    ),
                ),
                ProviderWaterfallStep(
                    label="pdf",
                    route_name="browser_pdf",
                    run=run_pdf,
                    failure_event=fulltext_event(self.name, "fail", route="pdf"),
                    success_events=(
                        fulltext_event(self.name, "ok", route=PDF_FALLBACK),
                    ),
                    continue_codes=_CONTINUE_CODES,
                    failure_warning=lambda failure, _state: (
                        f"arXiv PDF fallback was not usable ({failure.message})."
                    ),
                ),
                ProviderWaterfallStep(
                    label="partial_html",
                    route_name="browser_html",
                    run=retain_partial,
                    condition=lambda _: partial is not None,
                ),
            ],
            doi=doi,
            metadata=derived_metadata,
            context=context,
            client=self,
            initial_warnings=[],
        )
        if ancillary is not None:
            payload.content = replace(
                payload.content,
                diagnostics={
                    **payload.content.diagnostics,
                    "arxiv_ancillary": ancillary,
                },
            )
        payload.content = replace(
            payload.content,
            diagnostics={
                **payload.content.diagnostics,
                "arxiv_optional_metadata": {
                    "elapsed_seconds": round(elapsed, 3),
                    "route": "browser_abstract",
                    "browser_backend": browser.config.backend,
                    "request_attempts": 1,
                    "result": "merged" if abstract_metadata else "fallback",
                    "fallback_reason": metadata_warnings[0]
                    if metadata_warnings
                    else None,
                },
            },
        )
        return self._payload_with_abstract_metadata(
            payload,
            derived_metadata=derived_metadata,
            abstract_metadata=abstract_metadata,
            metadata_warnings=metadata_warnings,
        )

    def download_ancillary_files(self, arxiv_id, assets, output_dir, *, context):
        browser = self.browser(context, arxiv_id)
        result = html_assets.download_assets(
            html_assets.SUPPLEMENTARY_KIND,
            browser,
            article_id=arxiv_id,
            assets=assets,
            output_dir=output_dir,
            user_agent=self.user_agent,
            asset_profile="all",
            options=html_assets.AssetDownloadOptions(
                allowed_hosts=("arxiv.org",),
                provider_name=self.name,
                runtime_context=context,
                asset_download_concurrency=1,
            ),
        )
        paths = {item["url"]: item["source_path"] for item in assets}
        for item in result["assets"]:
            item.update(
                source_path=paths[item["download_url"]],
                browser_backend=browser.config.backend,
                final_fetcher=browser.config.backend,
            )
        return result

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
        del metadata
        if context is None:
            with self._runtime_context(None, output_dir=output_dir) as owned:
                return self.download_related_assets(
                    doi,
                    {},
                    raw_payload,
                    output_dir,
                    asset_profile=asset_profile,
                    context=owned,
                )
        if output_dir is None or asset_profile == "none":
            return empty_asset_results()
        content = raw_payload.content
        route_kind = normalize_text(
            content.route_kind if content is not None else ""
        ).lower()
        merged_metadata = (
            content.merged_metadata
            if content is not None
            else raw_payload.content.merged_metadata
        )
        arxiv_id = normalize_arxiv_id(
            str((merged_metadata or {}).get("arxiv_id") or "")
        ) or _arxiv_id_from_metadata_or_doi(doi, merged_metadata or {})
        if not re.search(r"v\d+$", arxiv_id):
            arxiv_id = arxiv_id_from_url(content.source_url) or arxiv_id
        article_id = arxiv_id or normalize_text(doi) or raw_payload.content.source_url
        article_html = bytes(
            content.body if content is not None else raw_payload.content.body or b""
        ).decode("utf-8", errors="replace")
        browser = self.browser(context, arxiv_id)
        result = (
            download_arxiv_html_figure_assets(
                self.transport,
                ArxivHtmlAssetDownloadPlan(
                    arxiv_id=arxiv_id,
                    article_id=article_id,
                    article_html=article_html,
                    source_url=normalize_text(
                        content.source_url
                        if content is not None
                        else raw_payload.content.source_url
                    ),
                    extracted_assets=(
                        content.extracted_assets if content is not None else []
                    ),
                    output_dir=output_dir,
                    user_agent=self.user_agent,
                    asset_profile=asset_profile,
                    runtime_context=context,
                    image_headers=self._image_headers(),
                    browser=browser,
                ),
            )
            if route_kind == "html"
            else empty_asset_results()
        )
        ancillary = content.diagnostics.get("arxiv_ancillary") if content else None
        if asset_profile == "all" and ancillary is not None:
            supplementary = self.download_ancillary_files(
                arxiv_id, ancillary["assets"], output_dir, context=context
            )
            result["assets"].extend(supplementary["assets"])
            result["asset_failures"].extend(ancillary["asset_failures"])
            result["asset_failures"].extend(supplementary["asset_failures"])
        return result

    def to_article_model(
        self,
        metadata: Mapping[str, Any],
        raw_payload: RawFulltextPayload,
        *,
        downloaded_assets: list[Mapping[str, Any]] | None = None,
        asset_failures: list[Mapping[str, Any]] | None = None,
        context: RuntimeContext | None = None,
    ):
        del context
        content = raw_payload.content
        merged_metadata = (
            content.merged_metadata
            if content is not None
            else raw_payload.content.merged_metadata
        )
        article_metadata = dict(
            merged_metadata if isinstance(merged_metadata, Mapping) else metadata
        )
        arxiv_id = normalize_arxiv_id(str(article_metadata.get("arxiv_id") or ""))
        doi = canonical_arxiv_doi(arxiv_id) or str(
            article_metadata.get("doi") or metadata.get("doi") or ""
        )
        route = normalize_text(
            content.route_kind if content is not None else ""
        ).lower()
        source: SourceKind = "arxiv_pdf" if route == PDF_FALLBACK else "arxiv_html"
        markdown_text = str(
            (content.markdown_text if content is not None else "") or ""
        )
        body_sections = content.body_sections
        if route != PDF_FALLBACK:
            extracted = content.diagnostics.get("extraction") or {}
            recovered = [
                a
                for a in downloaded_assets or ()
                if a.get("download_tier") == "arxiv_source"
            ]
            if (
                body_sections is not None
                and recovered
                and extracted.get("missing_figure_sources")
            ):
                # Unresolved HTML image elements have no Markdown destination.
                # Rejoin downloaded source members using the image/figure DOM ID.
                refreshed = _extract_arxiv_html_markdown(
                    content.body.decode("utf-8", errors="replace"),
                    content.source_url,
                    metadata=article_metadata,
                    recovered_images=recovered,
                )
                markdown_text, body_sections = (
                    refreshed.markdown_text,
                    refreshed.body_sections,
                )
            elif body_sections is None:
                markdown_text = inline_arxiv_source_assets_in_markdown(
                    markdown_text, downloaded_assets
                )
            body_urls = content.diagnostics.get("body_image_urls") if content else None
            downloaded_assets = list(
                reconcile_arxiv_body_assets(
                    markdown_text,
                    content.extracted_assets if content is not None else [],
                    downloaded_assets or [],
                    article_html=content.body.decode("utf-8", errors="replace")
                    if content and body_urls is None
                    else "",
                    source_url=content.source_url if content else "",
                    body_image_urls=set(body_urls)
                    if isinstance(body_urls, list)
                    else None,
                )
            )
        default_route = PDF_FALLBACK if route == PDF_FALLBACK else "html"
        trace = list(
            raw_payload.trace or [fulltext_event(self.name, "ok", route=default_route)]
        )
        warnings = list(raw_payload.warnings)
        if asset_failures:
            warnings.append(
                f"arXiv related assets were only partially downloaded ({len(asset_failures)} failed)."
            )
        if not markdown_text and content.body_sections is None:
            warnings.append("arXiv retrieval did not produce usable Markdown.")
            return metadata_only_article(
                source=source,
                metadata=article_metadata,
                doi=doi or None,
                warnings=warnings,
                trace=trace,
            )
        availability_diagnostics = (
            dict(content.diagnostics.get("availability_diagnostics") or {})
            if content is not None
            and isinstance(content.diagnostics.get("availability_diagnostics"), Mapping)
            else None
        )
        semantic_losses = (
            dict(content.diagnostics.get("semantic_losses") or {})
            if content is not None
            and isinstance(content.diagnostics.get("semantic_losses"), Mapping)
            else (
                dict(availability_diagnostics.get("semantic_losses") or {})
                if isinstance(availability_diagnostics, Mapping)
                and isinstance(availability_diagnostics.get("semantic_losses"), Mapping)
                else None
            )
        )
        extraction_payload = (
            content.diagnostics.get("extraction")
            if content is not None
            and isinstance(content.diagnostics.get("extraction"), Mapping)
            else {}
        )
        section_hints = (
            list(extraction_payload.get("section_hints") or [])
            if isinstance(extraction_payload, Mapping)
            else []
        )
        article = article_from_markdown(
            source=source,
            metadata=article_metadata,
            doi=doi or None,
            markdown_text=markdown_text,
            body_sections=body_sections,
            abstract_sections=(extraction_payload or {}).get("abstract_sections"),
            quality_flags=[QUALITY_FLAG_RETAINED_SOURCE_SECTIONS]
            if availability_diagnostics
            and availability_diagnostics.get("accepted") is False
            else None,
            section_hints=section_hints,
            assets=[
                dict(item)
                for item in (
                    [
                        *list(content.extracted_assets if content is not None else []),
                        *list(downloaded_assets or []),
                    ]
                    if route == PDF_FALLBACK
                    else list(downloaded_assets or [])
                )
            ],
            warnings=warnings,
            trace=trace,
            availability_diagnostics=availability_diagnostics,
            semantic_losses=semantic_losses,
            allow_downgrade_from_diagnostics=True,
        )
        if asset_failures:
            article.quality.asset_failures = [dict(item) for item in asset_failures]
        return article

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
        ancillary = content.diagnostics.get("arxiv_ancillary") if content else None
        all_assets = [*list(artifacts.assets), *pdf_assets]
        return ProviderArtifacts(
            assets=all_assets,
            asset_failures=list(artifacts.asset_failures),
            allow_related_assets=ancillary is not None,
            text_only=not all_assets,
            skip_trace=[download_event("arxiv_assets_skipped_text_only")]
            if not all_assets
            else [],
        )


__all__ = [
    "ArxivClient",
]


PROVIDER_BUNDLE = ProviderBundle(
    client_factory=ArxivClient,
    metadata_probe_short_circuit=arxiv_metadata_probe_short_circuit,
    catalog=_PROVIDER_DEFINITION.catalog,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        availability=AvailabilityPolicy(name="arxiv"),
    ),
    sources=_PROVIDER_DEFINITION.sources,
)

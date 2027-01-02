"""arXiv provider client orchestration."""

from __future__ import annotations

import hashlib
import re
import time
import urllib.parse
from collections.abc import Mapping, Sequence
from dataclasses import replace
from functools import cache
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup, Tag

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
from ..extraction.html.provider_rules import ProviderHtmlRules
from ..failure import FailureDiagnostics
from ..http import (
    PDF_MIME_TYPE,
    HttpTransport,
    RequestFailure,
)
from ..metadata.types import ProviderMetadata
from ..models.builders import article_from_markdown, metadata_only_article
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..models.schema import AssetProfile, SourceKind
from ..quality.access_boundary import propagate_paywall, raise_for_paywall
from ..reason_codes import NO_ACCESS, NO_RESULT, NOT_SUPPORTED, OK, PDF_FALLBACK
from ..runtime import RuntimeContext
from ..tracing import download_event, fulltext_event
from ..utils import empty_asset_results, normalize_text
from ._arxiv_ancillary import (
    abstract_ancillary_files,
    arxiv_attachment_role,
    discover_arxiv_ancillary_assets,
)
from ._arxiv_asset_strategy import (
    ArxivHtmlAssetDownloadPlan,
    download_arxiv_html_figure_assets,
)
from ._arxiv_browser import ArxivBrowser
from ._arxiv_html import _extract_arxiv_html_markdown, _looks_like_html, arxiv_equation
from ._arxiv_math import reconcile_mathml
from ._arxiv_metadata import (
    _arxiv_id_from_metadata_or_doi,
    _first_header_value,
    _merge_arxiv_metadata_layers,
    _minimal_arxiv_metadata,
    arxiv_metadata_probe_short_circuit,
    bind_byline_footnotes,
    metadata_from_abstract,
)
from ._arxiv_source_assets import replay_graphic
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
from ._registry import BrowserAssetPolicy, ProviderBundle
from ._waterfall import (
    DEFAULT_WATERFALL_CONTINUE_CODES,
    ProviderWaterfallState,
    WaterfallStep,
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

ARXIV_IMAGE_ACCEPT = "image/avif,image/webp,image/*,*/*;q=0.8"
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
    browser_material_index = True
    retained_graphics = {
        "arxiv_source": replay_graphic,
        "arxiv_inline_svg": replay_graphic,
    }

    def regenerate_graphic(self, source, bundle, context):
        from ._arxiv_graphics import save_arxiv_inline_svgs

        if source.get("source_kind") == "arxiv_inline_svg" and source.get(
            "download_url"
        ):
            # The fresh extraction embedded the verified same-version PNG.
            # A previous run may only have archived the clipped SVG.
            return save_arxiv_inline_svgs(
                [source],
                output_dir=context.download_dir,
                article_id=bundle.info["parameters"]["arxiv_id"],
                source_url=bundle.info["source_url"],
                context=context,
            )
        return None

    def replay_source(self, bundle, context):
        import json

        from ._replay import _pdf_payload

        info = bundle.info
        from ._arxiv_metadata import _minimal_arxiv_metadata

        derived = _minimal_arxiv_metadata(
            info["parameters"]["arxiv_id"], doi=info["doi"], metadata=bundle.metadata
        )
        payload = (
            _pdf_payload(bundle, context) if info["representation"] == "pdf" else None
        )
        page = None
        metadata: dict[str, Any] | None
        if info["representation"] == "html" and (
            raw := bundle.resources.get("arxiv-abstract.html")
        ):
            from bs4 import BeautifulSoup

            from ._arxiv_metadata import metadata_from_abstract

            root = BeautifulSoup(raw.decode("utf-8"), "lxml")
            metadata = dict(
                metadata_from_abstract(root, info["parameters"]["arxiv_id"])
            )
            page = root, raw
        else:
            retained = bundle.resources.get("abstract.json")
            metadata = json.loads(retained) if retained else None
        if payload is None:
            payload = self._extract_html_payload(
                derived,
                bundle.primary,
                info["source_url"],
                info["content_type"],
                catalogue=metadata if page else None,
                retained=bundle.resources,
            )
        return self._payload_with_abstract_metadata(
            payload,
            derived_metadata=derived,
            abstract_metadata=metadata,
            metadata_warnings=[],
            abstract_page=page,
        )

    def supplementary_index(self, doi, metadata, context, *, download):
        from ..arxiv_id import arxiv_id_from_query, canonical_arxiv_abs_url
        from ..source_snapshot import SourceInputs
        from ._arxiv_ancillary import discover_arxiv_ancillary_assets
        from ._errors import ProviderContent, RawFulltextPayload

        arxiv_id = arxiv_id_from_query(str(metadata.get("arxiv_id") or doi))
        inputs = SourceInputs()
        arxiv_id, discovery = discover_arxiv_ancillary_assets(
            self.browser(context, arxiv_id),
            arxiv_id,
            user_agent=self.user_agent,
            context=context,
            inputs=inputs,
        )
        source_url = canonical_arxiv_abs_url(arxiv_id)
        assets = discovery["assets"]

        return RawFulltextPayload(
            provider=self.name,
            content=ProviderContent(
                route_kind="html",
                route_name="source_assets",
                source_url=source_url,
                content_type="text/html",
                body=inputs.primary or b"",
                source_inputs=inputs,
                extracted_assets=assets,
                merged_metadata={"arxiv_id": arxiv_id},
                diagnostics={
                    "supplementary_discovery_failures": discovery["asset_failures"],
                    "supplementary_identity_verified": not discovery["asset_failures"],
                    "supplementary_index_urls": [
                        f"https://arxiv.org/src/{arxiv_id}/anc"
                    ]
                    if assets
                    else [],
                },
            ),
        )

    def download_materials(
        self, doi, metadata, raw, assets, output_dir, result, context
    ):
        return self.download_ancillary_files(
            raw.content.merged_metadata["arxiv_id"], assets, output_dir, context=context
        )

    def separate_material_index(self, raw):
        return False

    def attached_materials(self, doi, metadata, raw, context, verified):
        from ..arxiv_id import arxiv_id_from_query, canonical_arxiv_abs_url
        from ..models.objects import ObjectRegistry

        content = raw.content
        discovery = content.diagnostics["arxiv_ancillary"]
        assets = discovery["assets"]
        failures = discovery["asset_failures"]
        verified = not failures
        url = canonical_arxiv_abs_url(
            arxiv_id_from_query(
                str((content.merged_metadata or {}).get("arxiv_id") or doi)
            )
        )
        if assets and "pdf" in content.content_type.lower():
            # The ancillary files are declared on the abstract and listing pages.
            index = ObjectRegistry(doi, self.name, url, "html", verified)
            index.declare(assets)

        return assets, failures, verified, url

    def restore_material_controls(self, bundle, inputs, result):
        from ._arxiv_ancillary import discover_arxiv_ancillary_assets

        _, discovery = discover_arxiv_ancillary_assets(
            None,
            bundle.info["parameters"]["arxiv_id"],
            user_agent="",
            context=None,
            inputs=inputs,
            abstract=inputs.sources.roots.get("subresources/arxiv-abstract.html"),
            retained=bundle.resources,
        )
        result.discovery_failures.extend(discovery["asset_failures"])
        if inputs.sources.registry:
            inputs.sources.registry.declare(discovery["assets"])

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
        return metadata, abstract, response["body"]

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
        abstract_page: tuple[BeautifulSoup, bytes] | None = None,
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
        from ..source_snapshot import SourceInputs, source_metadata

        inputs = payload.content.source_inputs or SourceInputs(
            parameters={"arxiv_id": fixed_id}
        )
        url = canonical_arxiv_abs_url(fixed_id)
        if abstract_page is not None and content.route_kind == "html":
            # The source of the ordered authors and of the ancillary index
            # is one versioned page. Keep its bytes and its original tree.
            if "arxiv-abstract.html" not in inputs.resources:
                root, body = abstract_page
                inputs.add_resource("arxiv-abstract.html", body, url, "html", root=root)
            primary = inputs.sources.roots.get("primary")
            if isinstance(primary, Tag):
                bind_byline_footnotes(primary, merged_metadata, abstract_metadata)
            if "arxiv_ancillary" not in content.diagnostics:
                # An article-only request sees the abstract's explicit files
                # without requesting or declaring a complete ancillary index.
                listed = abstract_ancillary_files(
                    inputs.sources,
                    str(abstract_metadata["arxiv_id"]),
                    "subresources/arxiv-abstract.html",
                )
                if listed and inputs.sources.registry:
                    inputs.sources.registry.declare([row for _, row in listed.values()])
        else:
            inputs.add_json(
                "abstract.json", source_metadata(abstract_metadata), url=url
            )
        if abstract_metadata.get("authors"):
            inputs.sources.resolver_metadata["authors"] = list(
                abstract_metadata["authors"]
            )
        payload.content = replace(
            payload.content, merged_metadata=merged_metadata, source_inputs=inputs
        )
        payload.warnings = warnings
        return payload

    def fetch_image_source(self, doi, metadata, *, context):
        derived = self._ensure_derived_metadata(doi, metadata)
        browser = self.browser(
            context, str(derived.get("arxiv_id") or ""), fulltext=True
        )
        return self._fetch_html_payload(derived, browser)

    def _fetch_html_payload(
        self,
        abstract_metadata: Mapping[str, Any],
        browser,
        *,
        catalogue: Mapping[str, Any] | None = None,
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
        return self._extract_html_payload(
            abstract_metadata,
            body,
            final_url,
            content_type,
            catalogue=catalogue,
            browser=browser,
        )

    def _extract_html_payload(
        self,
        abstract_metadata,
        body,
        final_url,
        content_type,
        *,
        catalogue=None,
        browser=None,
        retained=None,
    ):
        from ..asset_budget import DEFAULT_ASSET_MAX_PIXELS
        from ..source_snapshot import SourceInputs
        from ._arxiv_graphics import verified_bitmap

        images = {}

        @cache
        def bitmap(url):
            name = "arxiv-" + hashlib.sha256(url.encode()).hexdigest() + ".image"
            if browser is None:
                data = (retained or {}).get(name)
                limit = DEFAULT_ASSET_MAX_PIXELS
            else:
                data = browser.read_bitmap(url)
                if not data:
                    return None
                limit = browser.runtime.asset_budget.max_pixels
            if data and verified_bitmap(data, limit):
                images[name] = url, data
                return data
            return None

        html_text = body.decode("utf-8", errors="replace")
        extraction = _extract_arxiv_html_markdown(
            html_text,
            final_url,
            metadata=abstract_metadata,
            raw=body,
            catalogue=catalogue,
            bitmap=bitmap,
        )
        inputs = SourceInputs(
            parameters={"arxiv_id": abstract_metadata["arxiv_id"]},
            sources=extraction.sources,
        )
        for name, (url, data) in images.items():
            inputs.add_resource(name, data, url, "image")
        return build_provider_payload(
            provider=self.name,
            route_kind="html",
            route_name="browser_html",
            source_url=final_url,
            content_type=content_type,
            body=body,
            source_inputs=inputs,
            markdown_text=extraction.markdown_text,
            body_sections=extraction.body_sections,
            merged_metadata=extraction.merged_metadata,
            diagnostics={
                "availability_diagnostics": extraction.diagnostics,
                "extraction": extraction.diagnostics.get("extraction"),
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
            response = browser.read_file(
                url, limit=pdf_max_bytes(context.env if context else self.env)
            )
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
                pdf_bytes=response.get("pdf_file") or body,
                context=context,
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
        from ..source_snapshot import SourceInputs

        return build_provider_payload(
            provider=self.name,
            route_kind=PDF_FALLBACK,
            source_inputs=SourceInputs(parameters={"arxiv_id": arxiv_id}),
            route_name="browser_pdf",
            source_url=final_url,
            content_type=PDF_MIME_TYPE,
            body=pdf_result.pdf_source,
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
            extracted_assets=pdf_fetch_result_assets(pdf_result),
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
        ancillary_inputs = None
        want_ancillary = context.asset_profile == "all"
        try:
            abstract_metadata, abstract, abstract_bytes = self._read_abstract(
                browser, arxiv_id
            )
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
                from ..source_snapshot import SourceInputs

                ancillary_inputs = SourceInputs()
                ancillary_inputs.add_resource(
                    "arxiv-abstract.html",
                    abstract_bytes,
                    canonical_arxiv_abs_url(arxiv_id),
                    "html",
                    root=abstract,
                )
                _, ancillary = discover_arxiv_ancillary_assets(
                    browser,
                    arxiv_id,
                    user_agent=self.user_agent,
                    context=context,
                    abstract=abstract,
                    inputs=ancillary_inputs,
                )

        partial: RawFulltextPayload | None = None

        def run_html(_state: ProviderWaterfallState) -> RawFulltextPayload:
            nonlocal partial
            result = self._fetch_html_payload(
                derived_metadata, browser, catalogue=abstract_metadata
            )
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
                WaterfallStep(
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
                WaterfallStep(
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
                WaterfallStep(
                    label="partial_html",
                    route_name="browser_html",
                    run=retain_partial,
                    condition=lambda _: partial is not None,
                ),
            ],
            doi=doi,
            metadata=derived_metadata,
            client=self,
            initial_warnings=[],
        )
        if ancillary is not None:
            inputs = payload.content.source_inputs
            if ancillary_inputs and inputs:
                inputs.merge_children(ancillary_inputs)
                if inputs.sources.registry is not None:
                    inputs.sources.registry.declare(ancillary["assets"])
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
            abstract_page=(abstract, abstract_bytes) if abstract_metadata else None,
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
        for item in result["assets"]:
            item.update(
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
        route_kind = normalize_text(content.route_kind).lower()
        merged_metadata = content.merged_metadata
        arxiv_id = normalize_arxiv_id(
            str((merged_metadata or {}).get("arxiv_id") or "")
        ) or _arxiv_id_from_metadata_or_doi(doi, merged_metadata or {})
        if not re.search(r"v\d+$", arxiv_id):
            arxiv_id = arxiv_id_from_url(content.source_url) or arxiv_id
        article_id = arxiv_id or normalize_text(doi) or content.source_url
        browser = self.browser(context, arxiv_id)
        result = (
            download_arxiv_html_figure_assets(
                self.transport,
                ArxivHtmlAssetDownloadPlan(
                    arxiv_id=arxiv_id,
                    article_id=article_id,
                    source_url=normalize_text(content.source_url),
                    extracted_assets=content.extracted_assets,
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
        ancillary = content.diagnostics.get("arxiv_ancillary")
        if asset_profile == "all" and ancillary is not None:
            supplementary = self.download_ancillary_files(
                arxiv_id, ancillary["assets"], output_dir, context=context
            )
            result["assets"].extend(supplementary["assets"])
            result["asset_failures"].extend(supplementary["asset_failures"])
        if ancillary and (
            asset_profile == "all" or "attached_supplementary" in content.diagnostics
        ):
            result["asset_failures"].extend(ancillary["asset_failures"])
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
        content = raw_payload.content
        merged_metadata = content.merged_metadata
        article_metadata = dict(
            merged_metadata if isinstance(merged_metadata, Mapping) else metadata
        )
        arxiv_id = normalize_arxiv_id(str(article_metadata.get("arxiv_id") or ""))
        doi = canonical_arxiv_doi(arxiv_id) or str(
            article_metadata.get("doi") or metadata.get("doi") or ""
        )
        route = normalize_text(content.route_kind).lower()
        source: SourceKind = "arxiv_pdf" if route == PDF_FALLBACK else "arxiv_html"
        markdown_text = str(content.markdown_text or "")
        body_sections = content.body_sections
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
            if isinstance(content.diagnostics.get("availability_diagnostics"), Mapping)
            else None
        )
        semantic_losses = (
            dict(content.diagnostics.get("semantic_losses") or {})
            if isinstance(content.diagnostics.get("semantic_losses"), Mapping)
            else (
                dict(availability_diagnostics.get("semantic_losses") or {})
                if isinstance(availability_diagnostics, Mapping)
                and isinstance(availability_diagnostics.get("semantic_losses"), Mapping)
                else None
            )
        )
        extraction_payload = (
            content.diagnostics.get("extraction")
            if isinstance(content.diagnostics.get("extraction"), Mapping)
            else {}
        )
        registry = (
            content.source_inputs.sources.registry
            if content.source_inputs and route != PDF_FALLBACK
            else None
        )
        assets = [*content.extracted_assets, *(downloaded_assets or ())]
        return article_from_markdown(
            source=source,
            metadata=article_metadata,
            doi=doi or None,
            markdown_text=markdown_text,
            body_sections=body_sections,
            registry=registry,
            asset_profile=context.download_profile if context else None,
            asset_failures=asset_failures,
            abstract_sections=(extraction_payload or {}).get("abstract_sections"),
            quality_flags=[QUALITY_FLAG_RETAINED_SOURCE_SECTIONS]
            if availability_diagnostics
            and availability_diagnostics.get("accepted") is False
            else None,
            assets=assets,
            warnings=warnings,
            trace=trace,
            availability_diagnostics=availability_diagnostics,
            semantic_losses=semantic_losses,
            allow_downgrade_from_diagnostics=True,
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
        if normalize_text(content.route_kind).lower() != PDF_FALLBACK:
            return artifacts
        pdf_assets = list(content.extracted_assets)
        ancillary = content.diagnostics.get("arxiv_ancillary")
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


class _ArxivAssetPolicy(BrowserAssetPolicy):
    def source_binding(self, asset, article):
        from ._arxiv_graphics import svg_origin

        if asset.get("source_kind") == "arxiv_inline_svg":
            return "verified" if svg_origin(asset, article) else "rejected"
        return (
            "verified"
            if asset.get("source_path") or asset.get("source_href")
            else "ambiguous"
        )

    def file_issue(self, asset, digest, article=""):
        from ._arxiv_graphics import inline_svg_matches

        if asset.get("source_kind") == "arxiv_inline_svg" and not inline_svg_matches(
            asset, digest, article=article
        ):
            return "inline_svg_mismatch"
        return None


PROVIDER_BUNDLE = ProviderBundle(
    browser_asset_policy=_ArxivAssetPolicy(recovered_source="arxiv_source"),
    snapshot_parameters=("arxiv_id",),
    client_factory=ArxivClient,
    attachment_role=arxiv_attachment_role,
    html_equation=arxiv_equation,
    reconcile_mathml=reconcile_mathml,
    metadata_probe_short_circuit=arxiv_metadata_probe_short_circuit,
    catalog=_PROVIDER_DEFINITION.catalog,
    html_rules=ProviderHtmlRules(
        inline_styles={"ltx_font_bold": "strong", "ltx_font_italic": "em"},
        name=_PROVIDER_DEFINITION.rules_name,
    ),
)

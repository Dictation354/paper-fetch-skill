"""Frontiers public JATS XML provider client."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..config import build_publisher_user_agent
from ..extraction.html.assets import (
    merge_extracted_and_downloaded_assets,
)
from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import ProviderFrontMatterRules, ProviderHtmlRules
from ..http import (
    DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
    PDF_MIME_TYPE,
    HttpTransport,
)
from ..models import (
    AssetProfile,
    SourceKind,
    article_from_markdown,
    metadata_only_article,
)
from ..publisher_identity import normalize_doi
from ..quality.access_boundary import propagate_paywall
from ..reason_codes import NO_RESULT, OK, PDF_FALLBACK
from ..runtime import RuntimeContext
from ..tracing import download_event, fulltext_event
from ..utils import normalize_text
from ._definitions import PROVIDER_DEFINITIONS
from ._frontiers_assets import (
    _asset_headers,
    _landing_original_graphics,
    _resolve_supplementary_urls,
    download_related_assets,
)
from ._frontiers_assets import _attachment_targets as _attachment_targets
from ._frontiers_assets import (
    _normalize_frontiers_extracted_assets as _normalize_frontiers_extracted_assets,
)
from ._frontiers_assets import (
    _promote_frontiers_original_graphics as _promote_frontiers_original_graphics,
)
from ._frontiers_assets import _rewrite_section_links as _rewrite_section_links
from ._frontiers_routes import (
    FRONTIERS_ARTICLE_ID_PATTERN as FRONTIERS_ARTICLE_ID_PATTERN,
)
from ._frontiers_routes import (
    FRONTIERS_CANONICAL_ARTICLE_PATTERN as FRONTIERS_CANONICAL_ARTICLE_PATTERN,
)
from ._frontiers_routes import (
    FRONTIERS_GRAPHIC_FILENAME_PATTERN as FRONTIERS_GRAPHIC_FILENAME_PATTERN,
)
from ._frontiers_routes import FRONTIERS_HOST as FRONTIERS_HOST
from ._frontiers_routes import (
    FRONTIERS_ORIGINAL_GRAPHIC_PATH_PATTERN as FRONTIERS_ORIGINAL_GRAPHIC_PATH_PATTERN,
)
from ._frontiers_routes import (
    FRONTIERS_ORIGINAL_GRAPHIC_URL_PATTERN as FRONTIERS_ORIGINAL_GRAPHIC_URL_PATTERN,
)
from ._frontiers_routes import FrontiersArticleRoutes as FrontiersArticleRoutes
from ._frontiers_routes import _article_id_from_doi as _article_id_from_doi
from ._frontiers_routes import _frontiers_graphic_stem as _frontiers_graphic_stem
from ._frontiers_routes import _frontiers_graphic_url as _frontiers_graphic_url
from ._frontiers_routes import (
    _frontiers_original_graphics_from_landing as _frontiers_original_graphics_from_landing,
)
from ._frontiers_routes import (
    _is_frontiers_original_graphic_url as _is_frontiers_original_graphic_url,
)
from ._frontiers_routes import _is_frontiers_url as _is_frontiers_url
from ._frontiers_routes import (
    _landing_headers,
    _xml_headers,
    landing_candidates,
    route_candidates,
)
from ._frontiers_routes import _looks_like_html as _looks_like_html
from ._frontiers_routes import _response_body as _response_body
from ._frontiers_xml import _fetch_xml_payload
from ._frontiers_xml import _replace_markdown_urls as _replace_markdown_urls
from ._frontiers_xml import parse_frontiers_xml as parse_frontiers_xml
from ._payloads import build_provider_payload
from ._pdf_common import (
    default_pdf_headers,
    pdf_asset_output_dir,
    pdf_asset_profile_from_context,
    pdf_fetch_result_assets,
    pdf_fetch_result_warnings,
)
from ._pdf_fallback import PdfFallbackStrategy, PdfFetchFailure, fetch_pdf_over_http
from ._registry import ProviderBundle
from .base import (
    ProviderArtifacts,
    ProviderClient,
    ProviderFailure,
    ProviderStatusResult,
    RawFulltextPayload,
    build_provider_status_check,
    combine_provider_failures,
    summarize_capability_status,
)

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["frontiers"]


class FrontiersClient(ProviderClient):
    name = "frontiers"
    landing_max_redirects = 8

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
                    "xml_route",
                    OK,
                    "Frontiers article landing pages expose public JATS XML routes without provider credentials.",
                    details={"mode": "direct_http_xml"},
                ),
                build_provider_status_check(
                    PDF_FALLBACK,
                    OK,
                    "Frontiers PDF fallback is available from the same canonical article route when XML is not usable.",
                    details={"mode": "direct_http_pdf"},
                ),
            ],
        )

    def _landing_headers(self) -> dict[str, str]:
        return _landing_headers(
            self,
        )

    def _xml_headers(self) -> dict[str, str]:
        return _xml_headers(
            self,
        )

    def _asset_headers(self) -> dict[str, str]:
        return _asset_headers(
            self,
        )

    def _landing_original_graphics(self, landing_url: str) -> dict[str, str]:
        return _landing_original_graphics(self, landing_url)

    def landing_candidates(self, doi: str, metadata: Mapping[str, Any]) -> list[str]:
        return landing_candidates(self, doi, metadata)

    def route_candidates(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        discover_landing: bool = True,
        context: RuntimeContext | None = None,
    ) -> list[FrontiersArticleRoutes]:
        return route_candidates(
            self, doi, metadata, discover_landing=discover_landing, context=context
        )

    def _fetch_xml_payload(
        self,
        route: FrontiersArticleRoutes,
        doi: str,
        metadata: Mapping[str, Any],
    ) -> RawFulltextPayload:
        return _fetch_xml_payload(self, route, doi, metadata)

    def _fetch_pdf_payload(
        self,
        route: FrontiersArticleRoutes,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        xml_failure_message: str,
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        effective_asset_profile = pdf_asset_profile_from_context(context)
        try:
            pdf_result = PdfFallbackStrategy(
                transport=self.transport,
                provider_name="frontiers",
                headers=default_pdf_headers(self.user_agent, referer=route.landing_url),
                timeout=DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
                asset_profile=effective_asset_profile,
                asset_output_dir=pdf_asset_output_dir(
                    context, asset_profile=effective_asset_profile, doi=doi
                ),
                expected_identity={
                    "doi": doi,
                    "title": metadata.get("title"),
                },
                context=context,
                fetcher=fetch_pdf_over_http,
            ).fetch([route.pdf_url])
        except PdfFetchFailure as exc:
            propagate_paywall(exc)
            raise ProviderFailure(NO_RESULT, exc.message) from exc

        article_metadata = dict(metadata)
        article_metadata.setdefault("doi", normalize_doi(doi) or doi)
        article_metadata.setdefault("landing_page_url", route.landing_url)
        return build_provider_payload(
            provider=self.name,
            route_kind=PDF_FALLBACK,
            route_name="direct_pdf",
            source_url=pdf_result.final_url or pdf_result.source_url or route.pdf_url,
            content_type=PDF_MIME_TYPE,
            body=pdf_result.pdf_bytes,
            markdown_text=pdf_result.markdown_text,
            merged_metadata=article_metadata,
            diagnostics={
                "route_discovery": {
                    "reason": route.discovery_reason,
                    "landing_requested": route.discovery_reason.startswith("landing_"),
                },
                PDF_FALLBACK: {"candidates": [route.pdf_url]},
            },
            reason="Downloaded full text from the Frontiers PDF fallback after XML was not usable.",
            suggested_filename=pdf_result.suggested_filename,
            extracted_assets=pdf_fetch_result_assets(pdf_result),
            html_failure_message=xml_failure_message,
            warnings=[
                *pdf_fetch_result_warnings(pdf_result),
                f"Frontiers XML route was not usable ({xml_failure_message}); used PDF fallback.",
            ],
            trace_events=[
                fulltext_event(self.name, "fail", route="xml"),
                fulltext_event(self.name, "ok", route=PDF_FALLBACK),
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
        context = self._runtime_context(context)
        failures: list[tuple[str, ProviderFailure]] = []

        partial = None

        def fetch_xml(route: FrontiersArticleRoutes) -> RawFulltextPayload:
            nonlocal partial
            payload = self.validate_raw_payload_identity(
                doi, metadata, self._fetch_xml_payload(route, doi, metadata)
            )
            if (
                payload.content.diagnostics.get("availability_diagnostics", {}).get(
                    "accepted"
                )
                is False
            ):
                partial = payload
                raise ProviderFailure(
                    NO_RESULT,
                    "Frontiers XML response did not contain sufficient JATS body prose.",
                )
            return payload

        direct_routes = self.route_candidates(
            doi,
            metadata,
            discover_landing=False,
        )
        for route in direct_routes:
            try:
                return fetch_xml(route)
            except ProviderFailure as exc:
                propagate_paywall(exc)
                failures.append(("xml", exc))

            xml_failure_message = combine_provider_failures(failures).message
            try:
                return self.validate_raw_payload_identity(
                    doi,
                    metadata,
                    self._fetch_pdf_payload(
                        route,
                        doi,
                        metadata,
                        xml_failure_message=xml_failure_message,
                        context=context,
                    ),
                )
            except ProviderFailure as exc:
                propagate_paywall(exc)
                failures.append(("pdf", exc))

        discovered_routes = self.route_candidates(
            doi,
            metadata,
            discover_landing=True,
            context=context,
        )
        direct_keys = {(route.xml_url, route.pdf_url) for route in direct_routes}
        routes = [
            route
            for route in discovered_routes
            if (route.xml_url, route.pdf_url) not in direct_keys
        ]
        for route in routes:
            try:
                return fetch_xml(route)
            except ProviderFailure as exc:
                propagate_paywall(exc)
                failures.append(("xml", exc))

        xml_failure_message = (
            combine_provider_failures(failures).message
            if failures
            else "No XML candidates were available."
        )
        for route in routes:
            try:
                return self.validate_raw_payload_identity(
                    doi,
                    metadata,
                    self._fetch_pdf_payload(
                        route,
                        doi,
                        metadata,
                        xml_failure_message=xml_failure_message,
                        context=context,
                    ),
                )
            except ProviderFailure as exc:
                propagate_paywall(exc)
                failures.append(("pdf", exc))

        combined = combine_provider_failures(failures)
        if partial is not None:
            partial.trace.append(fulltext_event(self.name, "fail", route="pdf"))
            partial.warnings.append(combined.message)
            return partial
        raise ProviderFailure(
            combined.code,
            "Frontiers full-text routes were not usable. " + combined.message,
            warnings=combined.warnings,
            trace=[
                fulltext_event(self.name, "fail", route="xml"),
                fulltext_event(self.name, "fail", route="pdf"),
                *combined.trace,
            ],
        )

    def should_download_related_assets_for_result(
        self,
        raw_payload: RawFulltextPayload,
        *,
        provisional_article=None,
    ) -> bool:
        del provisional_article
        content = raw_payload.content
        return (
            normalize_text(content.route_kind if content is not None else "").lower()
            != PDF_FALLBACK
        )

    def _resolve_supplementary_urls(
        self,
        assets: Sequence[Mapping[str, Any]],
        doi: str,
    ) -> list[dict[str, Any]]:
        return _resolve_supplementary_urls(self, assets, doi)

    def download_related_assets(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        raw_payload: RawFulltextPayload,
        output_dir,
        *,
        asset_profile: AssetProfile = "all",
        context: RuntimeContext | None = None,
        discover_originals: bool = True,
    ) -> dict[str, list[dict[str, Any]]]:
        return download_related_assets(
            self,
            doi,
            metadata,
            raw_payload,
            output_dir,
            asset_profile=asset_profile,
            context=context,
            discover_originals=discover_originals,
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
        doi = normalize_doi(
            str(article_metadata.get("doi") or metadata.get("doi") or "")
        )
        route = normalize_text(
            content.route_kind if content is not None else ""
        ).lower()
        trace = list(
            raw_payload.trace or [fulltext_event(self.name, "ok", route="xml")]
        )
        warnings = list(raw_payload.warnings)
        if asset_failures:
            warnings.append(
                f"Frontiers related assets were only partially downloaded ({len(asset_failures)} failed)."
            )

        source: SourceKind = (
            "frontiers_pdf" if route == PDF_FALLBACK else "frontiers_xml"
        )
        markdown_text = str(
            (content.markdown_text if content is not None else "") or ""
        )
        if not markdown_text and content.body_sections is None:
            warnings.append("Frontiers retrieval did not produce usable Markdown.")
            return metadata_only_article(
                source=source,
                metadata=article_metadata,
                doi=doi or None,
                warnings=warnings,
                trace=trace,
            )

        diagnostics = (
            dict(content.diagnostics.get("extraction") or {})
            if content is not None
            else {}
        )
        references = diagnostics.get("references")
        if isinstance(references, list) and references:
            article_metadata["references"] = [
                dict(item) if isinstance(item, Mapping) else item for item in references
            ]
        abstract_sections = diagnostics.get("abstract_sections")
        semantic_losses = diagnostics.get("semantic_losses")
        assets = merge_extracted_and_downloaded_assets(
            list(content.extracted_assets if content is not None else []),
            list(downloaded_assets or []),
        )
        article = article_from_markdown(
            source=source,
            metadata=article_metadata,
            doi=normalize_doi(str(article_metadata.get("doi") or doi)) or None,
            markdown_text=markdown_text,
            abstract_sections=abstract_sections
            if isinstance(abstract_sections, list)
            else None,
            body_sections=_rewrite_section_links(
                content.body_sections, _attachment_targets(assets, content.source_url)
            ),
            quality_flags=diagnostics.get("quality_flags"),
            assets=assets,
            warnings=warnings,
            trace=trace,
            semantic_losses=semantic_losses
            if isinstance(semantic_losses, Mapping)
            else None,
        )
        if asset_failures:
            article.quality.asset_failures = [dict(item) for item in asset_failures]
        for asset in article.assets:
            if asset.kind == "supplementary" and not asset.path:
                asset.url = asset.original_url or asset.source_url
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
        return ProviderArtifacts(
            assets=[*list(artifacts.assets), *pdf_assets],
            asset_failures=list(artifacts.asset_failures),
            allow_related_assets=False,
            text_only=not pdf_assets,
            skip_trace=[download_event("frontiers_assets_skipped_text_only")]
            if not pdf_assets
            else [],
        )


__all__ = ["FrontiersClient"]


PROVIDER_BUNDLE = ProviderBundle(
    client_factory=FrontiersClient,
    catalog=_PROVIDER_DEFINITION.catalog,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        front_matter=ProviderFrontMatterRules(
            exact_texts=(),
            publication_keywords=("frontiers", "frontiers media"),
        ),
        availability=AvailabilityPolicy(name="frontiers"),
    ),
    sources=_PROVIDER_DEFINITION.sources,
)

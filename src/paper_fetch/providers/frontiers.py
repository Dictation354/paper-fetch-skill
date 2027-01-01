"""Frontiers public JATS XML provider client."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..config import build_publisher_user_agent
from ..extraction.attachment_ledger import jats_attachments
from ..extraction.html.provider_rules import ProviderFrontMatterRules, ProviderHtmlRules
from ..http import HttpTransport
from ..models.schema import SourceKind
from ..quality.access_boundary import propagate_paywall
from ..reason_codes import NO_RESULT, PDF_FALLBACK
from ..runtime import RuntimeContext
from ..tracing import fulltext_event
from ..utils import normalize_text
from ._definitions import PROVIDER_DEFINITIONS
from ._errors import direct_route_status
from ._frontiers_assets import (
    _asset_headers,
    _landing_original_graphics,
    _resolve_supplementary_urls,
    download_related_assets,
)
from ._frontiers_routes import (
    FrontiersArticleRoutes,
    _landing_headers,
    _xml_headers,
    landing_candidates,
    route_candidates,
)
from ._frontiers_xml import _fetch_xml_payload
from ._payloads import (
    article_from_provider_payload,
    fetch_jats_pdf_fallback,
    pdf_fallback_artifacts,
)
from ._registry import ProviderBundle
from .base import (
    ProviderClient,
    ProviderFailure,
    ProviderStatusResult,
    RawFulltextPayload,
    combine_provider_failures,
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
        return direct_route_status(
            self.name,
            official_provider=self.official_provider,
            check_name="xml_route",
            mode="direct_http_xml",
            message="Frontiers article landing pages expose public JATS XML routes without provider credentials.",
            pdf_message="Frontiers PDF fallback is available from the same canonical article route when XML is not usable.",
        )

    _landing_headers = _landing_headers
    _xml_headers = _xml_headers
    _asset_headers = _asset_headers
    _landing_original_graphics = _landing_original_graphics
    landing_candidates = landing_candidates
    route_candidates = route_candidates
    _fetch_xml_payload = _fetch_xml_payload
    _resolve_supplementary_urls = _resolve_supplementary_urls
    download_related_assets = download_related_assets

    def _fetch_pdf_payload(
        self,
        route: FrontiersArticleRoutes,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        xml_failure_message: str,
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        article_metadata = dict(metadata)
        article_metadata.setdefault("landing_page_url", route.landing_url)
        return fetch_jats_pdf_fallback(
            self,
            doi,
            article_metadata,
            candidate=route.pdf_url,
            referer=route.landing_url,
            discovery={
                "reason": route.discovery_reason,
                "landing_requested": route.discovery_reason.startswith("landing_"),
            },
            xml_failure_message=xml_failure_message,
            pdf_label="PDF fallback",
            context=context,
        )

    def fetch_raw_fulltext(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        return self._fetch_document(
            doi, metadata, self._runtime_context(context), images_only=False
        )

    def fetch_image_source(self, doi, metadata, *, context):
        return self._fetch_document(doi, metadata, context, images_only=True)

    def _fetch_document(
        self, doi, metadata, context, *, images_only: bool
    ) -> RawFulltextPayload:
        failures: list[tuple[str, ProviderFailure]] = []

        partial = None

        def fetch_xml(route: FrontiersArticleRoutes) -> RawFulltextPayload:
            nonlocal partial
            payload = self.validate_raw_payload_identity(
                doi, metadata, self._fetch_xml_payload(route, doi, metadata)
            )
            if not images_only and (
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

        def fetch_pdf(
            route: FrontiersArticleRoutes, xml_failure_message: str
        ) -> RawFulltextPayload | None:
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
                return None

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

            if images_only:
                continue
            xml_failure_message = combine_provider_failures(failures).message
            pdf = fetch_pdf(route, xml_failure_message)
            if pdf is not None:
                return pdf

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

        if images_only:
            if failures:
                raise combine_provider_failures(failures)
            raise ProviderFailure(NO_RESULT, "No XML candidates were available.")
        xml_failure_message = (
            combine_provider_failures(failures).message
            if failures
            else "No XML candidates were available."
        )
        for route in routes:
            pdf = fetch_pdf(route, xml_failure_message)
            if pdf is not None:
                return pdf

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

    def to_article_model(
        self,
        metadata: Mapping[str, Any],
        raw_payload: RawFulltextPayload,
        *,
        downloaded_assets: list[Mapping[str, Any]] | None = None,
        asset_failures: list[Mapping[str, Any]] | None = None,
        context: RuntimeContext | None = None,
    ):
        route = normalize_text(raw_payload.content.route_kind).lower()
        source: SourceKind = (
            "frontiers_pdf" if route == PDF_FALLBACK else "frontiers_xml"
        )
        article = article_from_provider_payload(
            metadata,
            raw_payload,
            source=source,
            provider_label="Frontiers",
            empty_warning="Frontiers retrieval did not produce usable Markdown.",
            downloaded_assets=downloaded_assets,
            asset_failures=asset_failures,
            asset_profile=context.download_profile if context else None,
        )
        for asset in article.assets:
            if asset.kind == "supplementary" and not asset.path:
                asset.url = asset.original_url or asset.source_url
        return article

    describe_artifacts = pdf_fallback_artifacts


__all__ = ["FrontiersClient"]


PROVIDER_BUNDLE = ProviderBundle(
    client_factory=FrontiersClient,
    xml_attachments=jats_attachments,
    catalog=_PROVIDER_DEFINITION.catalog,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        front_matter=ProviderFrontMatterRules(
            exact_texts=(),
            publication_keywords=("frontiers", "frontiers media"),
        ),
    ),
)

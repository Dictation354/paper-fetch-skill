"""Provider interfaces, diagnostics, and shared error types."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from ..http import RequestFailure
from ..provider_catalog import PROVIDER_CATALOG
from ..publisher_identity import normalize_doi, validate_extracted_identity
from ..quality.access_boundary import CONFIRMED_PAYWALL
from ..reason_codes import (
    FULLTEXT,
    IDENTITY_MISMATCH,
    NOT_SUPPORTED,
)
from ..tracing import TraceEvent, trace_event
from ..utils import empty_asset_results, provider_display_name
from ._errors import (
    PreparedFetchResultPayload,
    ProviderArtifacts,
    ProviderContent,
    ProviderFailure,
    ProviderFetchResult,
    ProviderStatusResult,
    RawFulltextPayload,
    build_provider_status_check,
    combine_provider_failures,
    map_request_failure,
    provider_status_check_from_failure,
    summarize_capability_status,
)

if TYPE_CHECKING:
    from ..artifacts import ArtifactStore
    from ..metadata.types import ProviderMetadata
    from ..models.schema import ArticleModel, AssetProfile
    from ..runtime import RuntimeContext


def restricted_provider_result(
    provider: str, metadata: Mapping[str, Any], failure: Any
) -> ProviderFetchResult:
    from ..models.builders import metadata_only_article
    from ..models.schema import SourceKind

    details = dict(failure.diagnostics.details)
    received_html = str(details.pop("received_html", "") or "")
    merged = dict(metadata)
    merged.update(
        {
            key: value
            for key, value in details.get("received_metadata", {}).items()
            if value
        }
    )
    spec = PROVIDER_CATALOG.get(provider)
    sources = sorted(spec.sources) if spec else ["crossref_meta"]
    source = next(
        (candidate for candidate in sources if not candidate.endswith("_pdf")),
        sources[0],
    )
    trace = [
        *failure.trace,
        trace_event(
            "fulltext", provider, "fail", code="no_access", message=failure.message
        ),
    ]
    article = metadata_only_article(
        source=cast(SourceKind, source),
        metadata=merged,
        doi=merged.get("doi"),
        warnings=[*failure.warnings, failure.message],
        trace=trace,
        availability_diagnostics=details,
    )
    article.trace.append(
        trace_event("fulltext", provider, "fail", code=CONFIRMED_PAYWALL)
    )
    evidence = details[CONFIRMED_PAYWALL]
    content = ProviderContent(
        route_kind="html" if received_html else "metadata",
        source_url=evidence.get("source_url") or "",
        content_type="text/html" if received_html else "application/json",
        body=received_html.encode("utf-8"),
        merged_metadata=merged,
        diagnostics=details,
    )
    return ProviderFetchResult(
        provider=provider,
        article=article,
        content=content,
        warnings=list(article.quality.warnings),
        trace=trace,
        artifacts=ProviderArtifacts(allow_related_assets=False),
    )


def fulltext_assets_allowed(article: ArticleModel) -> bool:
    return article.quality.content_kind == FULLTEXT


class ProviderClient:
    """Provider interface used by the fetch workflow."""

    name = "provider"
    official_provider = True
    browser_material_index = False
    separate_discovery_failures = False
    time_material_discovery = False
    reuse_material_registry = False
    retained_graphics: Mapping[str, Callable[..., dict | None]] = {}

    def fetch_metadata(self, query: Mapping[str, str | None]) -> ProviderMetadata:
        raise ProviderFailure(
            NOT_SUPPORTED, f"{self.name} metadata retrieval is not available."
        )

    def regenerate_graphic(self, source, bundle, context):
        """Publish a current representation from verified source resources, if available."""
        return None

    def restore_material_controls(self, bundle, inputs, result) -> None:
        """Declare controls that require retained subpages before reading the registry."""

    def resolve_retained_materials(self, bundle, result) -> None:
        """Apply retained file responses to the article's material declarations."""

    def matches_retained_kind(self, expected, item) -> bool:
        return False

    def supplementary_landing_url(self, doi, metadata):
        return str(metadata.get("landing_page_url") or f"https://doi.org/{doi}")

    def supplementary_index(self, doi, metadata, context, *, download):
        from .supplementary import _http_index

        return _http_index(self, doi, metadata, context, download=download)

    def replay_source(self, bundle, context):
        from ._replay import replay_document

        return replay_document(self, bundle, context)

    def material_declarations(self, assets, sources):
        return assets

    def project_materials(self, registry, assets, sources):
        return []

    def material_page_links(self, doi, raw, html, context):
        from .supplementary import _html_assets

        return _html_assets(raw.content.source_inputs, self.name)

    def attached_materials(self, doi, metadata, raw, context, verified):
        from .supplementary import article_materials

        return article_materials(self, doi, metadata, raw, context, verified)

    def separate_material_index(self, raw):
        return "pdf" in raw.content.content_type.lower()

    def cached_material_index(self, doi, context):
        return None

    def public_materials(self, rows):
        return rows

    def download_materials(
        self, doi, metadata, raw, assets, output_dir, result, context
    ):
        raw.content = replace(raw.content, extracted_assets=assets)
        return self.download_related_assets(
            doi, metadata, raw, output_dir, asset_profile="all", context=context
        )

    def fetch_supplementary(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        output_dir: Path | None,
        *,
        context: RuntimeContext,
    ):
        from .supplementary import fetch_provider_supplementary

        return fetch_provider_supplementary(
            self, doi, metadata, output_dir, context=context
        )

    def fetch_result(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        output_dir: Path | None,
        *,
        asset_profile: AssetProfile = "none",
        artifact_store: ArtifactStore | None = None,
        context: RuntimeContext | None = None,
    ) -> ProviderFetchResult:
        from ._result import assemble_provider_result

        return assemble_provider_result(
            self,
            doi,
            metadata,
            output_dir,
            asset_profile=asset_profile,
            artifact_store=artifact_store,
            context=context,
        )

    def _runtime_context(
        self, context: RuntimeContext | None, *, output_dir: Path | None = None
    ) -> RuntimeContext:
        if context is not None:
            return context
        from ..runtime import RuntimeContext

        return RuntimeContext(
            env=getattr(self, "env", {}) or {},
            transport=getattr(self, "transport", None),
            download_dir=output_dir,
        )

    def html_to_markdown(
        self,
        html_text: str,
        source_url: str,
        *,
        metadata: Mapping[str, Any],
        context: RuntimeContext,
    ) -> tuple[str, Mapping[str, Any]]:
        raise ProviderFailure(
            NOT_SUPPORTED, f"{self.name} HTML extraction is not available."
        )

    def ensure_html_markdown(
        self,
        raw_payload: RawFulltextPayload,
        metadata: Mapping[str, Any],
        *,
        context: RuntimeContext,
    ) -> RawFulltextPayload:
        content = raw_payload.content
        if "html" not in content.content_type.lower():
            return raw_payload
        if (
            content.body_sections is not None
            or raw_payload._markdown_attempted is content
        ):
            return raw_payload

        # A pre-rendered preview cannot supply source owners or object identities.
        if content.markdown_text or "extraction" in content.diagnostics:
            diagnostics = dict(content.diagnostics)
            diagnostics.pop("extraction", None)
            diagnostics.pop("availability_diagnostics", None)
            content = raw_payload.content = replace(
                content, markdown_text=None, diagnostics=diagnostics
            )

        from ..extraction.html import decode_html
        from ..quality.access_boundary import propagate_paywall

        html_text = decode_html(
            bytes(content.body or b""),
            content_type=content.content_type,
        )
        if not html_text.strip():
            raw_payload._markdown_attempted = content
            return raw_payload

        try:
            from ..extraction.source_ledger import Resource
            from ..source_snapshot import SourceInputs

            inputs = content.source_inputs or SourceInputs()
            if "primary" not in inputs.sources.resources:
                from bs4 import BeautifulSoup

                from ..extraction.html.parsing import choose_parser

                inputs.sources.add(
                    Resource(
                        "primary",
                        "html",
                        inputs.primary or bytes(content.body),
                        content.source_url,
                    ),
                    root=BeautifulSoup(html_text, choose_parser()),
                )
            with inputs.sources.extract(
                self.name,
                str(metadata.get("doi") or ""),
                content.route_name or content.route_kind,
            ):
                markdown_text, extraction = self.html_to_markdown(
                    html_text,
                    content.source_url or str(metadata.get("landing_page_url") or ""),
                    metadata=metadata,
                    context=context,
                )
        except Exception as exc:
            propagate_paywall(exc)
            raw_payload._markdown_attempted = content
            raw_payload.warnings.append(
                f"{self.name} HTML-to-Markdown conversion failed after full-text retrieval: {exc}"
            )
            return raw_payload

        extraction_payload = dict(extraction)
        sections = extraction_payload.pop("body_sections", None)
        markdown_text = str(markdown_text or "").strip()
        if sections is None:
            raw_payload._markdown_attempted = content
            raw_payload.warnings.append(
                f"{self.name} HTML-to-Markdown conversion did not produce structured sections."
            )
            return raw_payload

        assets = extraction_payload.pop("extracted_assets", content.extracted_assets)
        diagnostics = dict(content.diagnostics)
        if extraction_payload:
            diagnostics["extraction"] = extraction_payload
            availability = extraction_payload.get("availability_diagnostics")
            if isinstance(availability, Mapping):
                diagnostics["availability_diagnostics"] = dict(availability)
        diagnostics.setdefault(
            "html_to_markdown",
            {
                "provider": self.name,
                "automatic": True,
            },
        )
        raw_payload.content = replace(
            content,
            markdown_text=markdown_text,
            body_sections=sections,
            extracted_assets=assets,
            source_inputs=inputs,
            diagnostics=diagnostics,
        )
        return raw_payload

    def prepare_fetch_result_payload(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        asset_profile: AssetProfile = "none",
        context: RuntimeContext | None = None,
    ) -> PreparedFetchResultPayload:
        context = self._runtime_context(context)
        return PreparedFetchResultPayload(
            raw_payload=self.fetch_raw_fulltext(doi, metadata, context=context)
        )

    def validate_raw_payload_identity(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        raw_payload: RawFulltextPayload,
    ) -> RawFulltextPayload:
        content = raw_payload.content
        merged = dict(content.merged_metadata or {})
        evidence: dict[str, Any] = (
            dict(merged.get("identity_evidence") or {})
            if isinstance(merged.get("identity_evidence"), Mapping)
            else {}
        )
        content_diagnostics = content.diagnostics
        diagnostic_evidence = content_diagnostics.get("identity_evidence")
        if isinstance(diagnostic_evidence, Mapping):
            evidence.update(diagnostic_evidence)
        for key in ("response_doi", "response_arxiv_id", "response_title"):
            if key in content_diagnostics and key not in merged:
                merged[key] = content_diagnostics[key]
        expected = dict(metadata)
        expected["doi"] = normalize_doi(doi) or normalize_doi(
            str(metadata.get("doi") or "")
        )
        result = validate_extracted_identity(expected, merged, evidence)
        diagnostics = dict(content.diagnostics)
        diagnostics["identity"] = result.to_dict()
        raw_payload.content = replace(content, diagnostics=diagnostics)
        if result.mismatch:
            raise ProviderFailure(
                IDENTITY_MISMATCH,
                result.reason or "Provider response identity mismatch.",
                trace=[
                    TraceEvent(
                        stage="identity",
                        component=self.name,
                        outcome="fail",
                        code=IDENTITY_MISMATCH,
                        message=result.reason,
                    )
                ],
            )
        return raw_payload

    def maybe_recover_fetch_result_payload(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        prepared: PreparedFetchResultPayload,
        *,
        asset_profile: AssetProfile = "none",
        context: RuntimeContext | None = None,
    ) -> PreparedFetchResultPayload:
        del context
        return prepared

    @staticmethod
    def should_download_related_assets_for_result(article: ArticleModel) -> bool:
        return True

    def finalize_fetch_result_article(
        self,
        article: ArticleModel,
        *,
        raw_payload: RawFulltextPayload,
        finalize_warnings: list[str] | None = None,
    ) -> ArticleModel:
        return article

    def asset_download_failure_warning(
        self, exc: ProviderFailure | RequestFailure | OSError
    ) -> str:
        message = exc.message if isinstance(exc, ProviderFailure) else str(exc)
        return f"{provider_display_name(self.name)} related assets could not be downloaded: {message}"

    def describe_artifacts(
        self,
        raw_payload: RawFulltextPayload,
        *,
        downloaded_assets: list[Mapping[str, Any]] | None = None,
        asset_failures: list[Mapping[str, Any]] | None = None,
    ) -> ProviderArtifacts:
        return ProviderArtifacts(
            assets=[dict(item) for item in (downloaded_assets or [])],
            asset_failures=[dict(item) for item in (asset_failures or [])],
        )

    def fetch_raw_fulltext(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        raise NotImplementedError(
            f"{type(self).__name__} must override fetch_raw_fulltext()."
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
        raise ProviderFailure(
            NOT_SUPPORTED, f"{self.name} article conversion is not available."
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
        del context
        return empty_asset_results()

    def probe_status(self) -> ProviderStatusResult:
        raise NotImplementedError(f"{self.name} must implement probe_status()")


__all__ = [
    "PreparedFetchResultPayload",
    "ProviderArtifacts",
    "ProviderClient",
    "ProviderContent",
    "ProviderFailure",
    "ProviderFetchResult",
    "ProviderStatusResult",
    "RawFulltextPayload",
    "build_provider_status_check",
    "combine_provider_failures",
    "map_request_failure",
    "provider_status_check_from_failure",
    "restricted_provider_result",
    "summarize_capability_status",
]

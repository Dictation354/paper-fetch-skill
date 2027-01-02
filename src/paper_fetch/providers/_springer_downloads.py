"""Springer downloads."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Any, Literal

from ..extraction.html.assets.identity import html_asset_is_supplementary
from ..http import (
    redact_url_for_diagnostics,
)
from ..models.schema import AssetProfile, SupplementaryResult
from ..publisher_identity import normalize_doi
from ..reason_codes import (
    NO_RESULT,
    PDF_FALLBACK,
)
from ..runtime import RuntimeContext
from ..utils import (
    empty_asset_results,
    normalize_text,
)
from . import _springer_assets
from ._springer_attempt import (
    SpringerHtmlAttempt,
)
from ._springer_supplementary import inspect_springer_landing
from .base import (
    ProviderFailure,
    RawFulltextPayload,
)
from .supplementary import (
    _declare_materials,
    finalize_supplementary_archive,
    supplementary_result_from_index,
)

if TYPE_CHECKING:
    from .springer import SpringerClient


def _filter_springer_assets_for_profile(
    assets: Sequence[Mapping[str, Any]] | None,
    *,
    asset_profile: AssetProfile,
) -> list[dict[str, Any]]:
    if asset_profile == "none":
        return []

    filtered: list[dict[str, Any]] = []
    for item in assets or []:
        asset = dict(item)
        if asset_profile != "all":
            kind = normalize_text(str(asset.get("kind") or "")).lower()
            section = normalize_text(str(asset.get("section") or "")).lower()
            if kind == "supplementary" or section in {"supplementary", "appendix"}:
                continue
        filtered.append(asset)
    return filtered


def _supplementary_from_attempt(
    self: SpringerClient,
    attempt: SpringerHtmlAttempt,
    context: RuntimeContext,
    *,
    html_assets: Sequence[Mapping[str, Any]] | None = None,
) -> SupplementaryResult:
    context.raise_if_cancelled()
    started = perf_counter()
    context.report_progress("stage", stage="supplementary_discovery")
    assert context.artifact_store is not None
    operation: Literal["index", "download"] = (
        "download" if context.artifact_store.asset_download_dir else "index"
    )
    try:
        if attempt.landing is None:
            raise ProviderFailure(
                NO_RESULT,
                "No Springer landing page was available for material discovery.",
            )
        index = inspect_springer_landing(
            self,
            {**attempt.merged_metadata, "doi": attempt.normalized_doi},
            attempt.landing,
            context,
            inputs=attempt.source_inputs,
            materials=attempt.materials if html_assets is not None else None,
        )
        result = supplementary_result_from_index(index, separate_discovery=True)
        if html_assets is None and result.assets:
            inputs = index.content.source_inputs
            assert inputs is not None
            sources = inputs.sources
            _declare_materials(self, sources.registry, result.assets, sources)
        if result.discovery_status == "empty" and html_assets is None:
            # An abstract-only page can omit the material inventory.
            result.discovery_complete = False
            result.discovery_status = "incomplete"
    except ProviderFailure as exc:
        result = SupplementaryResult(
            discovery_status="incomplete",
            discovery_failures=[{"reason": exc.code, "message": exc.message}],
            source_urls=[redact_url_for_diagnostics(attempt.response_url)],
        )
    result.operation = operation
    result.discovery_ms = round((perf_counter() - started) * 1000, 3)
    finalize_supplementary_archive(result, {})
    return result


def download_related_assets(
    self: SpringerClient,
    doi: str,
    metadata: Mapping[str, Any],
    raw_payload: RawFulltextPayload,
    output_dir: Path | None,
    *,
    asset_profile: AssetProfile = "all",
    context: RuntimeContext | None = None,
) -> dict[str, list[dict[str, Any]]]:
    context = self._runtime_context(context, output_dir=output_dir)
    if output_dir is None or asset_profile == "none":
        return empty_asset_results()
    content = raw_payload.content
    if not content.extracted_assets:
        content = self.ensure_html_markdown(
            raw_payload, metadata, context=context
        ).content
    pdf = content.route_kind == PDF_FALLBACK
    inventory = content.diagnostics.get("attached_supplementary")
    supplementary = (
        SupplementaryResult(**inventory)
        if inventory is not None and asset_profile == "all"
        else None
    )
    if pdf and supplementary is None:
        return empty_asset_results()
    article_assets = (
        []
        if pdf
        else _filter_springer_assets_for_profile(
            list(content.extracted_assets),
            asset_profile=asset_profile,
        )
    )
    if supplementary is not None:
        existing = {
            asset["object_id"] for asset in article_assets if asset.get("object_id")
        }
        article_assets.extend(
            asset
            for asset in supplementary.assets
            if asset.get("object_id") not in existing
        )
    if not article_assets:
        return empty_asset_results()
    merged_metadata = content.merged_metadata
    article_id = (
        normalize_doi(str((merged_metadata or {}).get("doi") or doi or ""))
        or normalize_doi(doi)
        or normalize_doi(str(metadata.get("doi") or ""))
        or normalize_text(str(metadata.get("title") or ""))
        or content.source_url
    )
    result = _springer_assets.download_assets_for_springer(
        self.transport,
        article_id=article_id,
        assets=article_assets,
        output_dir=output_dir,
        user_agent=self.user_agent,
        asset_profile=asset_profile,
        runtime_context=context,
        **(
            {"transfer_diagnostics": supplementary.transfers}
            if supplementary is not None
            else {}
        ),
    )
    if supplementary is not None:
        material_results = (
            {
                key: [item for item in result[key] if html_asset_is_supplementary(item)]
                for key in ("assets", "asset_failures")
            }
            if not pdf
            else result
        )
        finalize_supplementary_archive(supplementary, material_results)
        content.diagnostics["attached_supplementary"] = asdict(supplementary)
    return (
        result
        if not pdf
        else {"assets": [], "asset_failures": result["asset_failures"]}
    )

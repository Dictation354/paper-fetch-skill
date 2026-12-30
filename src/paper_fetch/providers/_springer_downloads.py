"""Springer downloads."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Any, Literal

from ..extraction.html.assets import html_asset_identity_key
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
from ._asset_retry import (
    AssetRetryPolicy,
    is_retryable_asset_failure,
)
from ._springer_attempt import (
    SpringerHtmlAttempt,
    _cached_springer_html_payload,
    _cached_springer_scoped_assets,
    _decoded_springer_html,
)
from ._springer_dom import promote_springer_media_url_to_full_size
from .base import (
    ProviderFailure,
    RawFulltextPayload,
)
from .supplementary import (
    finalize_supplementary_archive,
    inspect_springer_landing,
    supplementary_result_from_index,
)

if TYPE_CHECKING:
    from .springer import SpringerClient


def _springer_asset_retry_key(asset: Mapping[str, Any]) -> tuple[Any, ...]:
    if asset.get("anchor_key"):
        return (asset.get("kind"), asset["anchor_key"])
    identity = normalize_text(html_asset_identity_key(asset))
    canonical_identity = promote_springer_media_url_to_full_size(identity)
    return (normalize_text(canonical_identity or identity),)


SPRINGER_ASSET_RETRY_POLICY = AssetRetryPolicy(
    key_fn=_springer_asset_retry_key,
    retryable_failure=is_retryable_asset_failure,
)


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
        )
        result = supplementary_result_from_index(index)

        if html_assets is not None:
            # Use the prepared HTML's validated visual assets alongside the
            # publisher's file controls in their discovered order.
            visual_assets = [
                {**a, "source_page_url": attempt.response_url}
                for a in html_assets
                if a.get("kind") != "supplementary" and html_asset_is_supplementary(a)
            ]
            materials = []
            for asset in result.assets:
                match = next(
                    (
                        v
                        for v in visual_assets
                        if (
                            v.get("figure_page_url")
                            and v["figure_page_url"]
                            in (asset.get("url"), asset.get("figure_page_url"))
                            or html_asset_identity_key(v)
                            == html_asset_identity_key(asset)
                        )
                    ),
                    None,
                )
                if match is not None:
                    materials.append(match)
                    visual_assets.remove(match)
                elif asset.get("kind") == "supplementary":
                    materials.append(asset)
            result.assets = [*materials, *visual_assets]
            if result.discovery_complete:
                if result.assets:
                    result.discovery_status = "complete"
                elif result.discovery_status == "complete":
                    result.discovery_status = "empty"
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
    pdf = content.route_kind == PDF_FALLBACK
    inventory = content.diagnostics.get("springer_supplementary")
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
    if not article_assets and not pdf:
        html_text = _decoded_springer_html(
            context,
            content.body,
            content.source_url,
            content.content_type,
        )
        asset_body_html, asset_supplementary_html, asset_source_data_html = (
            _cached_springer_html_payload(
                context,
                html_text,
                content.source_url,
            )["asset_scopes"]
        )
        article_assets = _filter_springer_assets_for_profile(
            _cached_springer_scoped_assets(
                context,
                asset_body_html,
                content.source_url,
                asset_profile="all",
                supplementary_html_text=asset_supplementary_html,
                source_data_html_text=asset_source_data_html,
            ),
            asset_profile=asset_profile,
        )
    if supplementary is not None:
        existing = {html_asset_identity_key(asset) for asset in article_assets}
        article_assets.extend(
            asset
            for asset in supplementary.assets
            if html_asset_identity_key(asset) not in existing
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
        content.diagnostics["springer_supplementary"] = asdict(supplementary)
    return (
        result
        if not pdf
        else {"assets": [], "asset_failures": result["asset_failures"]}
    )

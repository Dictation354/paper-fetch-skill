"""Frontiers assets."""

from __future__ import annotations

import json
import re
import urllib.parse
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from ..config import resolve_asset_download_concurrency
from ..extraction.html.assets import (
    FIGURE_KIND,
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    download_assets,
    filter_assets_for_profile,
    split_body_and_supplementary_assets,
)
from ..extraction.html.landing import fetch_landing_html
from ..http import (
    RequestFailure,
)
from ..http.headers import header_value
from ..models import (
    AssetProfile,
    Section,
)
from ..models.render import (
    _rewrite_supplementary_destinations as _replace_markdown_urls,
)
from ..publisher_identity import normalize_doi
from ..reason_codes import PDF_FALLBACK
from ..runtime import RuntimeContext
from ..timeouts import DEFAULT_ARTICLE_AUXILIARY_TIMEOUT_SECONDS
from ..utils import empty_asset_results, extend_unique, normalize_text
from ._frontiers_routes import (
    FRONTIERS_HOST,
    _article_id_from_doi,
    _frontiers_graphic_stem,
    _frontiers_graphic_url,
    _frontiers_original_graphics_from_landing,
    _is_frontiers_original_graphic_url,
    _is_frontiers_url,
    _response_body,
)
from .base import (
    RawFulltextPayload,
)

if TYPE_CHECKING:
    from .frontiers import FrontiersClient


def _frontiers_asset_graphic_stems(asset: Mapping[str, Any]) -> list[str]:
    stems: list[str] = []
    for key in (
        "download_url",
        "full_size_url",
        "url",
        "original_url",
        "link",
        "preview_url",
    ):
        extend_unique(stems, [_frontiers_graphic_stem(str(asset.get(key) or ""))])
    alternatives = asset.get("alternatives")
    if isinstance(alternatives, Sequence) and not isinstance(
        alternatives, (bytes, bytearray, str)
    ):
        for alternative in alternatives:
            if not isinstance(alternative, Mapping):
                continue
            for key in ("url", "original_url"):
                extend_unique(
                    stems,
                    [_frontiers_graphic_stem(str(alternative.get(key) or ""))],
                )
    return stems


def _promote_frontiers_original_graphics(
    assets: Sequence[Mapping[str, Any]],
    *,
    original_graphics: Mapping[str, str],
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    promoted_assets: list[dict[str, Any]] = []
    replacements: dict[str, str] = {}
    for item in assets:
        asset = dict(item)
        kind = normalize_text(
            str(asset.get("kind") or asset.get("asset_type") or "")
        ).lower()
        matched_url = ""
        if kind in {"figure", "formula"}:
            matched_url = next(
                (
                    normalize_text(original_graphics.get(stem))
                    for stem in _frontiers_asset_graphic_stems(asset)
                    if normalize_text(original_graphics.get(stem))
                ),
                "",
            )
        if matched_url:
            for key in (
                "download_url",
                "full_size_url",
                "url",
                "original_url",
                "link",
                "preview_url",
            ):
                previous = normalize_text(str(asset.get(key) or ""))
                if previous and previous != matched_url:
                    replacements[previous] = matched_url
            asset["link"] = matched_url
            asset["original_url"] = matched_url
            asset["download_url"] = matched_url
            asset["full_size_url"] = matched_url
        promoted_assets.append(asset)
    return promoted_assets, replacements


def _frontiers_supplementary_anchor(landing_url: str) -> str:
    return f"{landing_url}#supplementary-material" if landing_url else ""


def _rewrite_section_links(
    sections: list[Section] | None, replacements: Mapping[str, str]
) -> list[Section] | None:
    if sections is None:
        return None
    return [
        replace(s, text=_replace_markdown_urls(s.text, replacements)) for s in sections
    ]


def _normalize_frontiers_extracted_assets(
    assets: Sequence[Mapping[str, Any]],
    *,
    doi: str,
    landing_url: str,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    normalized_assets: list[dict[str, Any]] = []
    replacements: dict[str, str] = {}
    supplementary_anchor = _frontiers_supplementary_anchor(landing_url)
    for item in assets:
        asset = dict(item)
        kind = normalize_text(
            str(asset.get("kind") or asset.get("asset_type") or "")
        ).lower()
        if kind in {"figure", "formula"}:
            for key in (
                "download_url",
                "full_size_url",
                "url",
                "original_url",
                "link",
                "preview_url",
            ):
                value = normalize_text(str(asset.get(key) or ""))
                candidate = _frontiers_graphic_url(doi=doi, href=value)
                if candidate:
                    replacements[value] = candidate
                    asset["link"] = candidate
                    asset["original_url"] = candidate
                    asset["download_url"] = candidate
                    asset["full_size_url"] = candidate
                    break
        elif kind == "supplementary":
            source_href = normalize_text(str(asset.get("source_href") or ""))
            original_value = next(
                (
                    normalize_text(str(asset.get(key) or ""))
                    for key in (
                        "download_url",
                        "full_size_url",
                        "url",
                        "original_url",
                        "link",
                    )
                    if normalize_text(str(asset.get(key) or ""))
                ),
                "",
            )
            source_value = source_href or original_value
            parsed = urllib.parse.urlparse(source_value)
            downloadable = parsed.scheme in {"http", "https"} and bool(parsed.netloc)
            if downloadable:
                asset["download_url"] = original_value
                asset["original_url"] = original_value
                asset["link"] = original_value
                asset["archive_state"] = "downloadable"
            elif supplementary_anchor:
                asset["link"] = supplementary_anchor
                asset["original_url"] = supplementary_anchor
                if source_href and asset.get("heading") == "Supplementary material":
                    asset["heading"] = source_href
                asset["archive_state"] = "not_archived"
                asset["not_archived_reason"] = (
                    "Frontiers supplementary entry did not expose a downloadable URL."
                )
            if source_value:
                asset["source_url"] = source_value
            elif supplementary_anchor:
                asset["source_url"] = supplementary_anchor
        normalized_assets.append(asset)
    return normalized_assets, replacements


def _attachment_targets(
    assets: Sequence[Mapping[str, Any]], source_url: str
) -> dict[str, str]:
    targets = {}
    for asset in assets:
        if asset.get("kind") != "supplementary" or not asset.get("source_href"):
            continue
        target = (
            asset.get("path")
            or asset.get("download_url")
            or asset.get("link")
            or asset.get("original_url")
        )
        if target:
            targets[urllib.parse.urljoin(source_url, str(asset["source_href"]))] = str(
                target
            )
    return targets


def _frontiers_figure_candidates(
    _transport, *, asset, user_agent, figure_page_fetcher=None
) -> list[str]:
    del _transport, user_agent, figure_page_fetcher
    candidates: list[str] = []
    doi = normalize_text(str(asset.get("doi") or ""))
    keys = (
        "download_url",
        "full_size_url",
        "url",
        "original_url",
        "link",
        "preview_url",
    )
    values = [normalize_text(str(asset.get(key) or "")) for key in keys]
    extend_unique(
        candidates,
        [value for value in values if _is_frontiers_original_graphic_url(value)],
    )
    for value in values:
        derived = _frontiers_graphic_url(doi=doi, href=value)
        if derived:
            extend_unique(candidates, [derived])
    extend_unique(
        candidates,
        [value for value in values if value.startswith(("http://", "https://"))],
    )
    return candidates


def _asset_headers(self) -> dict[str, str]:
    return {"User-Agent": self.user_agent}


def _landing_original_graphics(
    self: FrontiersClient, landing_url: str
) -> dict[str, str]:
    if not _is_frontiers_url(landing_url):
        return {}
    try:
        landing = fetch_landing_html(
            landing_url,
            transport=self.transport,
            headers=self._landing_headers(),
            timeout=DEFAULT_ARTICLE_AUXILIARY_TIMEOUT_SECONDS,
            retry_on_transient=True,
            max_redirects=self.landing_max_redirects,
        )
    except (OSError, RequestFailure):
        return {}
    if int(landing.status_code or 200) >= 400:
        return {}
    content_type = header_value(landing.headers, "content-type", "text/html")
    if "html" not in normalize_text(content_type).lower():
        return {}
    return _frontiers_original_graphics_from_landing(landing.html_text)


def _resolve_supplementary_urls(
    self: FrontiersClient,
    assets: Sequence[Mapping[str, Any]],
    doi: str,
) -> list[dict[str, Any]]:
    resolved = [dict(asset) for asset in assets]
    pending = [
        asset
        for asset in resolved
        if asset.get("archive_state") == "not_archived"
        and asset.get("source_href")
        and PurePosixPath(str(asset["source_href"])).name == asset["source_href"]
        and not urllib.parse.urlparse(str(asset["source_href"])).scheme
    ]
    article_id = _article_id_from_doi(doi)
    if not pending or not article_id:
        return resolved
    api_url = f"{FRONTIERS_HOST}/api/v4/articles/{article_id}/supplemental-data"
    try:
        response = self.transport.request(
            "GET",
            api_url,
            headers={"Accept": "application/json", "User-Agent": self.user_agent},
            timeout=DEFAULT_ARTICLE_AUXILIARY_TIMEOUT_SECONDS,
        )
        status = int(response.get("status_code") or 200)
        if status >= 400:
            raise ValueError(f"HTTP {status}")
        entries = json.loads(_response_body(response))
        if not isinstance(entries, list):
            raise ValueError("invalid attachment list")
    except (RequestFailure, ValueError) as exc:
        for asset in pending:
            asset["not_archived_reason"] = (
                f"Frontiers supplemental-data lookup failed: {exc}"
            )
        return resolved
    for asset in pending:
        name = re.sub(r"[\s_]+", "", str(asset["source_href"])).casefold()
        matches = [
            entry
            for entry in entries
            if isinstance(entry, Mapping)
            and re.sub(r"[\s_]+", "", str(entry.get("name") or "")).casefold() == name
        ]
        if len(matches) != 1:
            continue
        url = str(matches[0].get("downloadUrl") or "")
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            continue
        asset.update(
            download_url=url,
            original_url=url,
            link=url,
            archive_state="downloadable",
            source_page_url=api_url,
            filename_hint=str(matches[0]["name"]),
        )
        asset.pop("not_archived_reason", None)
    return resolved


def download_related_assets(
    self: FrontiersClient,
    doi: str,
    metadata: Mapping[str, Any],
    raw_payload: RawFulltextPayload,
    output_dir,
    *,
    asset_profile: AssetProfile = "all",
    context: RuntimeContext | None = None,
    discover_originals: bool = True,
) -> dict[str, list[dict[str, Any]]]:
    context = self._runtime_context(context, output_dir=output_dir)
    if output_dir is None or asset_profile == "none":
        return empty_asset_results()
    content = raw_payload.content
    route = normalize_text(content.route_kind if content is not None else "").lower()
    if route == PDF_FALLBACK:
        return empty_asset_results()
    extracted_assets = filter_assets_for_profile(
        list(content.extracted_assets if content is not None else []),
        asset_profile=asset_profile,
    )
    if not extracted_assets:
        return empty_asset_results()

    body_assets, supplementary_assets = split_body_and_supplementary_assets(
        extracted_assets
    )
    body_image_assets = [
        dict(item)
        for item in body_assets
        if normalize_text(str(item.get("kind") or item.get("asset_type") or "")).lower()
        in {"figure", "formula", "table"}
    ]
    if discover_originals and body_image_assets and content is not None:
        landing_metadata = content.merged_metadata or {}
        landing_url = normalize_text(
            str(
                landing_metadata.get("landing_page_url")
                or metadata.get("landing_page_url")
                or ""
            )
        )
        key = ("frontiers_original_graphics", normalize_doi(doi), landing_url)
        original_graphics = context.get_session_cache(key)
        if original_graphics is None:
            original_graphics = self._landing_original_graphics(landing_url)
        if original_graphics:
            promoted_assets, replacements = _promote_frontiers_original_graphics(
                content.extracted_assets,
                original_graphics=original_graphics,
            )
            content = replace(
                content,
                extracted_assets=promoted_assets,
                body_sections=_rewrite_section_links(
                    content.body_sections, replacements
                ),
                markdown_text=_replace_markdown_urls(
                    content.markdown_text or "", replacements
                ),
            )
            raw_payload.content = content
            extracted_assets = filter_assets_for_profile(
                promoted_assets,
                asset_profile=asset_profile,
            )
            body_assets, supplementary_assets = split_body_and_supplementary_assets(
                extracted_assets
            )
            body_image_assets = [
                dict(item)
                for item in body_assets
                if normalize_text(
                    str(item.get("kind") or item.get("asset_type") or "")
                ).lower()
                in {"figure", "formula", "table"}
            ]
    merged_metadata = content.merged_metadata if content is not None else None
    article_id = (
        normalize_doi(str((merged_metadata or {}).get("doi") or doi or ""))
        or normalize_doi(doi)
        or normalize_text(str(metadata.get("title") or ""))
        or raw_payload.content.source_url
    )
    concurrency = resolve_asset_download_concurrency(context.env)
    results: list[Mapping[str, Any]] = []
    if body_image_assets:
        results.append(
            download_assets(
                FIGURE_KIND,
                self.transport,
                article_id=article_id,
                assets=body_image_assets,
                output_dir=output_dir,
                user_agent=self.user_agent,
                asset_profile=asset_profile,
                options=AssetDownloadOptions(
                    headers=self._asset_headers(),
                    candidate_builder=_frontiers_figure_candidates,
                    asset_download_concurrency=concurrency,
                    fetch_policy="direct_then_browser",
                    provider_name="frontiers",
                    runtime_context=context,
                ),
            )
        )
    if asset_profile == "all" and supplementary_assets:
        inventory = content.diagnostics.get("attached_supplementary")
        supplementary_assets = (
            inventory["assets"]
            if inventory is not None
            else self._resolve_supplementary_urls(supplementary_assets, doi)
        )
        if content is not None:
            content = replace(
                content, extracted_assets=[*body_assets, *supplementary_assets]
            )
            raw_payload.content = content
        downloadable = [
            dict(asset)
            for asset in supplementary_assets
            if normalize_text(str(asset.get("archive_state") or "")) != "not_archived"
        ]
        if downloadable:
            results.append(
                download_assets(
                    SUPPLEMENTARY_KIND,
                    self.transport,
                    article_id=article_id,
                    assets=downloadable,
                    output_dir=output_dir,
                    user_agent=self.user_agent,
                    asset_profile=asset_profile,
                    options=AssetDownloadOptions(
                        headers=self._asset_headers(),
                        asset_download_concurrency=concurrency,
                        fetch_policy="direct_then_browser",
                        provider_name="frontiers",
                        runtime_context=context,
                    ),
                )
            )
        unresolved_failures = [
            {
                "kind": "supplementary",
                "heading": (
                    f"Supplementary material ({asset['source_href']})"
                    if asset.get("source_href")
                    and asset.get("heading") == asset["source_href"]
                    else asset.get("heading") or "Supplementary material"
                ),
                "source_url": asset.get("source_url") or asset.get("link") or "",
                "section": "supplementary",
                "reason": asset.get("not_archived_reason")
                or "Frontiers supplementary entry was not archived.",
                "archive_state": "not_archived",
            }
            for asset in supplementary_assets
            if normalize_text(str(asset.get("archive_state") or "")) == "not_archived"
        ]
        if unresolved_failures:
            results.append({"assets": [], "asset_failures": unresolved_failures})
    return {
        "assets": [
            dict(asset)
            for result in results
            for asset in list(result.get("assets") or [])
        ],
        "asset_failures": [
            dict(failure)
            for result in results
            for failure in list(result.get("asset_failures") or [])
        ],
    }

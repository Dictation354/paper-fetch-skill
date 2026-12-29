"""Frontiers assets."""

from __future__ import annotations

import json
import re
import urllib.parse
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from ..config import resolve_asset_download_concurrency
from ..extraction.html.assets import (
    FIGURE_KIND,
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    download_assets,
    html_asset_is_supplementary,
    split_body_and_supplementary_assets,
)
from ..extraction.html.landing import fetch_landing_html
from ..http import (
    RequestFailure,
)
from ..http.body import response_body_bytes
from ..http.headers import header_value
from ..models.render import (
    _rewrite_supplementary_destinations as _replace_markdown_urls,
)
from ..models.schema import (
    AssetProfile,
    Section,
)
from ..publisher_identity import normalize_doi
from ..reason_codes import PDF_FALLBACK
from ..runtime import RuntimeContext
from ..timeouts import DEFAULT_ARTICLE_AUXILIARY_TIMEOUT_SECONDS
from ..utils import (
    combine_asset_results,
    empty_asset_results,
    extend_unique,
    normalize_text,
)
from ._frontiers_routes import (
    FRONTIERS_HOST,
    _article_id_from_doi,
    _frontiers_graphic_stem,
    _frontiers_graphic_url,
    _frontiers_original_graphics_from_landing,
    _is_frontiers_original_graphic_url,
    _is_frontiers_url,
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
    self: FrontiersClient, landing_url: str, *, inputs=None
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
    if inputs is not None:
        inputs.resources["landing.html"] = landing.html_text.encode()
    return _frontiers_original_graphics_from_landing(landing.html_text)


def _pending_supplementary(assets, doi):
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
        return resolved, [], ""
    api_url = f"{FRONTIERS_HOST}/api/v4/articles/{article_id}/supplemental-data"
    return resolved, pending, api_url


def apply_supplementary_urls(assets, doi, entries):
    resolved, pending, api_url = _pending_supplementary(assets, doi)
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


def _resolve_supplementary_urls(
    self: FrontiersClient,
    assets: Sequence[Mapping[str, Any]],
    doi: str,
    *,
    inputs=None,
) -> list[dict[str, Any]]:
    resolved, pending, api_url = _pending_supplementary(assets, doi)
    if not pending:
        return resolved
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
        entries = json.loads(response_body_bytes(response))
        if not isinstance(entries, list):
            raise ValueError("invalid attachment list")
    except (RequestFailure, ValueError) as exc:
        for asset in pending:
            asset["not_archived_reason"] = (
                f"Frontiers supplemental-data lookup failed: {exc}"
            )
        return resolved
    if inputs is not None:
        inputs.add_json(
            "supplemental-data.json",
            [
                {key: entry.get(key) for key in ("name", "downloadUrl")}
                for entry in entries
                if isinstance(entry, Mapping)
            ],
        )
    return apply_supplementary_urls(assets, doi, entries)


def discover_frontiers_supplementary(client, assets, doi, *, inputs=None):
    resolved = client._resolve_supplementary_urls(assets, doi, inputs=inputs)
    failures = [
        {
            "kind": "supplementary",
            "reason": "supplementary_url_unresolved",
            "source_href": asset.get("source_href"),
            "source_url": asset.get("source_url") or asset.get("link"),
            "message": asset["not_archived_reason"],
        }
        for asset in resolved
        if asset.get("archive_state") == "not_archived"
    ]
    return resolved, failures


def apply_original_graphics(content, original_graphics):
    promoted_assets, replacements = _promote_frontiers_original_graphics(
        content.extracted_assets,
        original_graphics=original_graphics,
    )
    return replace(
        content,
        extracted_assets=promoted_assets,
        body_sections=_rewrite_section_links(content.body_sections, replacements),
        markdown_text=_replace_markdown_urls(content.markdown_text or "", replacements),
    )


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
    route = normalize_text(content.route_kind).lower()
    if route == PDF_FALLBACK:
        return empty_asset_results()

    def body_image(item: Mapping[str, Any]) -> bool:
        return normalize_text(
            str(item.get("kind") or item.get("asset_type") or "")
        ).lower() in {"figure", "formula", "table"}

    if discover_originals and any(
        body_image(item) and not html_asset_is_supplementary(item)
        for item in content.extracted_assets
    ):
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
        inputs = content.source_inputs if context.retain_source_snapshot else None
        if original_graphics is None:
            original_graphics = self._landing_original_graphics(
                landing_url, inputs=inputs
            )
        elif inputs is not None and (
            landing := context.get_session_cache(
                ("frontiers_landing_source", landing_url)
            )
        ):
            inputs.resources["landing.html"] = landing.encode()
        if original_graphics:
            content = apply_original_graphics(content, original_graphics)
            raw_payload.content = content
    body_assets, supplementary_assets = split_body_and_supplementary_assets(
        content.extracted_assets, asset_profile=asset_profile
    )
    if not body_assets and not supplementary_assets:
        return empty_asset_results()
    body_image_assets = [item for item in body_assets if body_image(item)]
    merged_metadata = content.merged_metadata
    article_id = (
        normalize_doi(str((merged_metadata or {}).get("doi") or doi or ""))
        or normalize_doi(doi)
        or normalize_text(str(metadata.get("title") or ""))
        or content.source_url
    )
    concurrency = resolve_asset_download_concurrency(context.env)
    body_result = empty_asset_results()
    if body_image_assets:
        body_result = download_assets(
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
    if supplementary_assets:
        inventory = content.diagnostics.get("attached_supplementary")
        if inventory is None:
            supplementary_assets, failures = discover_frontiers_supplementary(
                self, supplementary_assets, doi
            )
            body_result["asset_failures"].extend(failures)
        else:
            supplementary_assets = inventory["assets"]
        content = replace(
            content, extracted_assets=[*body_assets, *supplementary_assets]
        )
        raw_payload.content = content
        return combine_asset_results(
            body_result,
            archive_frontiers_supplementary(
                self, article_id, supplementary_assets, output_dir, context=context
            ),
        )
    return body_result


def archive_frontiers_supplementary(
    client: FrontiersClient,
    article_id: str,
    supplementary_assets: Sequence[Mapping[str, Any]],
    output_dir: Path,
    *,
    context: RuntimeContext,
) -> dict[str, list[dict[str, Any]]]:
    downloadable = [
        asset
        for asset in supplementary_assets
        if asset.get("archive_state") != "not_archived"
    ]
    result = empty_asset_results()
    if downloadable:
        result = download_assets(
            SUPPLEMENTARY_KIND,
            client.transport,
            article_id=article_id,
            assets=downloadable,
            output_dir=output_dir,
            user_agent=client.user_agent,
            asset_profile="all",
            options=AssetDownloadOptions(
                headers=client._asset_headers(),
                asset_download_concurrency=resolve_asset_download_concurrency(
                    context.env
                ),
                fetch_policy="direct_then_browser",
                provider_name="frontiers",
                runtime_context=context,
            ),
        )
    return result

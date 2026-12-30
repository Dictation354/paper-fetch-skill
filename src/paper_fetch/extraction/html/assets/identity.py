"""Asset identity and scope helpers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit

from ....utils import normalize_text
from .dom import looks_like_full_size_asset_url


def html_asset_identity_key(asset: Mapping[str, Any]) -> str:
    for field in (
        "figure_page_url",
        "original_url",
        "download_url",
        "full_size_url",
        "preview_url",
        "url",
        "source_url",
        "path",
    ):
        candidate = normalize_text(str(asset.get(field) or ""))
        if candidate:
            return candidate
    return ""


def html_asset_is_supplementary(asset: Mapping[str, Any]) -> bool:
    kind = normalize_text(
        str(asset.get("kind") or asset.get("asset_type") or "")
    ).lower()
    section = normalize_text(str(asset.get("section") or "")).lower()
    return kind == "supplementary" or section == "supplementary"


def concrete_image_file(
    asset: Mapping[str, Any], *, provider: str | None = None
) -> tuple[str, str] | None:
    """Identify a direct image shared by source objects, including its query string."""
    kind = str(asset.get("kind") or "")
    if (
        kind not in {"figure", "table", "formula"}
        or not asset.get("anchor_key")
        or asset.get("figure_page_url")
        or asset.get("source_control_selector")
    ):
        return None
    urls = {
        asset[field]
        for field in (
            "url",
            "download_url",
            "original_url",
            "preview_url",
            "full_size_url",
        )
        if asset.get(field)
    }
    if len(urls) != 1:
        return None
    url = urls.pop()
    # A PNAS preview and a confirmed single rendition can share a URL.
    # Neither success nor failure is transferable between these objects.
    if provider == "pnas" and not (
        asset.get("download_url")
        or asset.get("full_size_url")
        or looks_like_full_size_asset_url(url)
    ):
        return None
    if (
        urlsplit(url)
        .path.lower()
        .endswith((".gif", ".png", ".jpg", ".jpeg", ".svg", ".webp", ".tif", ".tiff"))
    ):
        return kind, url
    return None


def _asset_urls(asset: Mapping[str, Any]) -> set[str]:
    return {
        asset[key]
        for key in (
            "original_url",
            "url",
            "download_url",
            "full_size_url",
            "preview_url",
            "figure_page_url",
            "link",
            "path",
            "source_url",
        )
        if asset.get(key)
    }


def merge_extracted_and_downloaded_assets(
    extracted_assets: Sequence[Mapping[str, Any]] | None,
    downloaded_assets: Sequence[Mapping[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Merge by identity while letting downloaded fields override extraction."""

    merged = [dict(item) for item in extracted_assets or ()]
    by_source: dict[tuple[str, str], list[dict[str, Any]]] = {}
    by_url: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for existing in merged:
        kind = existing.get("kind", "")
        if anchor := existing.get("anchor_key"):
            by_source.setdefault((kind, anchor), []).append(existing)
        for url in _asset_urls(existing):
            by_url.setdefault((kind, url), []).append(existing)
    for item in downloaded_assets or ():
        asset = dict(item)
        kind = asset.get("kind", "")
        anchor = asset.get("anchor_key")
        matches = by_source.get((kind, anchor), []) if anchor else []
        if not matches:
            matches = list(
                {
                    id(existing): existing
                    for url in _asset_urls(asset)
                    for existing in by_url.get((kind, url), [])
                    if not anchor or not existing.get("anchor_key")
                }.values()
            )
        if len(matches) == 1:
            existing = matches[0]
            for field in (
                "source_href",
                "anchor_key",
                "heading",
                "caption",
                "title",
                "parent_anchor",
                "parent_role",
                "source_order",
                "section",
                "dom_id",
                "image_id",
            ):
                if field in existing:
                    asset[field] = existing[field]
            existing.update(asset)
        elif not matches:
            merged.append(asset)
    return merged


def filter_assets_for_profile(
    assets: Sequence[Mapping[str, Any]] | None,
    *,
    asset_profile: str,
) -> list[dict[str, Any]]:
    if asset_profile == "none":
        return []
    return [
        dict(item)
        for item in assets or ()
        if asset_profile == "all" or not html_asset_is_supplementary(item)
    ]


def split_body_and_supplementary_assets(
    assets: Sequence[Mapping[str, Any]],
    *,
    asset_profile: str = "all",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if asset_profile == "none":
        return [], []
    body_assets: list[dict[str, Any]] = []
    supplementary_assets: list[dict[str, Any]] = []
    for item in assets:
        if html_asset_is_supplementary(item):
            if asset_profile == "all":
                supplementary_assets.append(dict(item))
        else:
            body_assets.append(dict(item))
    return body_assets, supplementary_assets


__all__ = [
    "filter_assets_for_profile",
    "html_asset_identity_key",
    "html_asset_is_supplementary",
    "merge_extracted_and_downloaded_assets",
    "split_body_and_supplementary_assets",
]


def merge_assets_by_identity(
    assets: list[dict[str, str]],
) -> list[dict[str, str]]:
    merged: list[dict[str, str]] = []
    by_key: dict[str | tuple[Any, str], int] = {}
    for asset in assets:
        key = (
            (asset.get("kind"), asset["anchor_key"])
            if asset.get("anchor_key")
            else html_asset_identity_key(asset)
        )
        if not key:
            merged.append(dict(asset))
            continue
        existing_index = by_key.get(key)
        if existing_index is None:
            by_key[key] = len(merged)
            merged.append(dict(asset))
            continue
        existing = merged[existing_index]
        for field, value in asset.items():
            if value and not existing.get(field):
                existing[field] = value
    return merged

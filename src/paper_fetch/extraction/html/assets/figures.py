"""Shared viewer and image download targets."""

from __future__ import annotations

import urllib.parse
from collections.abc import Callable, Mapping
from typing import Any

from bs4 import BeautifulSoup

from ....http import DEFAULT_FULLTEXT_TIMEOUT_SECONDS, HttpTransport, RequestFailure
from ....http.headers import header_value
from ....utils import dedupe_normalized, normalize_text
from ..parsing import choose_parser, decode_html
from .dom import (
    FULL_SIZE_IMAGE_ATTRS,
    NOISY_IMAGE_ALT_TEXTS,
    _soup_attr_url,
    clean_noisy_image_alt_text,
    looks_like_full_size_asset_url,
)
from .media import (
    limited_image,
    media_article,
    media_conflict,
    same_locator,
    same_media,
)

FigurePageFetcher = Callable[[str], tuple[str, str] | None]


def _direct_image_link(url: str) -> bool:
    return (
        urllib.parse.urlsplit(url)
        .path.lower()
        .endswith((".gif", ".png", ".jpeg", ".jpg", ".tif", ".tiff", ".webp", ".svg"))
    )


def extract_full_size_figure_image_url(
    html_text: str,
    source_url: str,
    *,
    asset: Mapping[str, Any] | None = None,
    promote: Callable[[str], str | None] | None = None,
) -> str | None:
    """A viewer link identifies a page, not every image on that page."""
    asset = asset or {}
    requested = str(asset.get("figure_page_url") or source_url)
    if not same_locator(requested, source_url):
        return None
    soup = BeautifulSoup(html_text, choose_parser())
    article = asset.get("doi") or media_article(requested)
    if article and any(
        str(meta["content"]).strip().lower() != article.lower()
        for meta in soup.select('meta[name="citation_doi"][content]')
    ):
        return None
    from ....providers._registry import browser_asset_policy
    from ....publisher_identity import infer_provider_from_url

    policy = browser_asset_policy(infer_provider_from_url(source_url))
    targets = (
        policy.viewer_targets(soup) if policy.viewer_targets else soup.select("figure")
    )
    expected = [
        str(asset[k])
        for k in ("url", "preview_url", "full_size_url", "original_url")
        if asset.get(k)
    ]
    dom_id = asset.get("dom_id")
    candidates: set[str] = set()
    for target in targets:
        for tag in target.select("img") or target.select("source"):
            value = _soup_attr_url(
                tag,
                *FULL_SIZE_IMAGE_ATTRS,
                "data-src",
                "src",
                "data-lazy-src",
                "srcset",
                "data-srcset",
            )
            if not value:
                continue
            url = urllib.parse.urljoin(source_url, value)
            if media_conflict(asset, url, article):
                continue
            owner = tag.find_parent(["figure", "div"], attrs={"data-id": True})
            figure_node = tag.find_parent("figure", id=True)
            if dom_id and (
                (owner and owner.get("data-id") != dom_id)
                or (figure_node and figure_node.get("id") != dom_id)
            ):
                continue
            if (
                asset.get("image_id")
                and tag.get("id")
                and tag.get("id") != asset["image_id"]
            ):
                continue
            matched = (
                policy.viewer_match(source_url, url, target, asset, expected)
                if policy.viewer_match
                else None
            )
            if matched is None:
                matched = any(same_media(url, ref) for ref in expected)
            if matched:
                candidates.add(url)
    if len(candidates) != 1:
        return None
    selected = candidates.pop()
    original = (promote(selected) if promote else None) or selected
    if limited_image(original) or (
        same_locator(original, asset.get("preview_url") or "")
        and not looks_like_full_size_asset_url(original)
    ):
        return None
    return original


def figure_download_candidates(
    transport: HttpTransport,
    *,
    asset: Mapping[str, Any],
    user_agent: str,
    figure_page_fetcher: FigurePageFetcher | None = None,
) -> list[str]:
    download_url = normalize_text(str(asset.get("download_url") or ""))
    direct_full_size_url = normalize_text(str(asset.get("full_size_url") or ""))
    primary_url = normalize_text(
        str(asset.get("url") or asset.get("original_url") or asset.get("link") or "")
    )
    preview_url = normalize_text(str(asset.get("preview_url") or "")) or primary_url
    candidates: list[str] = []

    if download_url:
        candidates.append(download_url)
    if direct_full_size_url:
        candidates.append(direct_full_size_url)
    if primary_url and looks_like_full_size_asset_url(primary_url):
        candidates.append(primary_url)

    figure_page_url = normalize_text(str(asset.get("figure_page_url") or ""))
    if figure_page_url:
        try:
            if figure_page_fetcher is not None:
                page_result = figure_page_fetcher(figure_page_url)
                if page_result is None:
                    raise RequestFailure(
                        None,
                        f"Missing figure-page HTML for {figure_page_url}",
                        url=figure_page_url,
                    )
                page_html, page_url = page_result
            else:
                response = transport.request(
                    "GET",
                    figure_page_url,
                    headers={
                        "User-Agent": user_agent,
                        "Accept": "text/html,application/xhtml+xml",
                    },
                    timeout=DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
                    retry_on_rate_limit=True,
                    retry_on_transient=True,
                )
                page_html = decode_html(
                    response["body"],
                    content_type=header_value(response.get("headers"), "content-type"),
                )
                page_url = str(response["url"] or figure_page_url)
            full_size_url = extract_full_size_figure_image_url(
                page_html, page_url, asset=asset
            )
            if full_size_url:
                candidates.append(full_size_url)
        except RequestFailure:
            pass

    if preview_url:
        candidates.append(preview_url)

    return dedupe_normalized(candidates)


__all__ = [
    "NOISY_IMAGE_ALT_TEXTS",
    "FigurePageFetcher",
    "clean_noisy_image_alt_text",
    "extract_full_size_figure_image_url",
    "figure_download_candidates",
]

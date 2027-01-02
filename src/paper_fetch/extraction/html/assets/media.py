"""Compare publisher media locators without altering signed request URLs."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

from ....providers._registry import (
    browser_asset_policy,
    image_source_policy,
    image_url_policy,
)
from ....publisher_identity import infer_provider_from_url
from .dom import PREVIEW_URL_TOKENS, looks_like_full_size_asset_url
from .silverchair import rendition_path, silverchair_image

_SIGNATURE = {"expires", "signature", "key-pair-id", "policy", "token", "sig"}
_SIZE = re.compile(r"/(?:lw|w|m|h)\d+(?:h\d+)?/", re.I)
_IMAGE_EXT = re.compile(r"\.(?:jpe?g|png|webp|gif|tiff?|avif)$", re.I)


def media_article(url: str) -> str:
    path = unquote(urlsplit(url).path)
    match = re.search(
        r"/(?:art:|cms/)(10\.\d+/.+?)/(?:MediaObjects|asset)/", path, re.I
    )
    if match:
        return match[1].lower()
    if owner := browser_asset_policy(infer_provider_from_url(url)).media_article(
        url, path
    ):
        return owner
    match = re.search(r"/article/(10\.\d+/.+?)/(?:figures|tables)/", path)
    return match[1].lower() if match else ""


def _locator(url: str, *, rendition: bool) -> tuple:
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    path = unquote(parsed.path).rstrip("/")
    policy = image_url_policy(url)
    host, path, ignored = policy.image_locator(host, path, parsed.query, rendition)
    ignored |= _SIGNATURE
    if rendition:
        path = rendition_path(host, path)
        path = _SIZE.sub("/full/", path)
        path = re.sub(
            r"/(?:preview|original|large|medium|thumb|thumbnail|small|fullsize)/",
            "/full/",
            path,
        )
        path = _IMAGE_EXT.sub("", path)
        ignored = ignored | {"as", "format", "width", "height", "w", "h"}
        if parsed.query:
            ignored |= policy.rendition_parameters(host)
    query = tuple(
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if key.lower() not in ignored and not key.lower().startswith("x-amz-")
    )
    return host, parsed.port, path, query


def same_locator(left: str, right: str) -> bool:
    return bool(left and right) and (
        left == right
        or _locator(left, rendition=False) == _locator(right, rendition=False)
    )


def same_media(left: str, right: str) -> bool:
    if not left or not right:
        return False
    if left == right:
        return True
    a, b = (_locator(url, rendition=True) for url in (left, right))
    if a == b or any(
        browser_asset_policy(infer_provider_from_url(request)).matches_media_redirect(
            request, target
        )
        for request, target in ((left, right), (right, left))
    ):
        return True
    # Publisher and CDN may serve the same article-qualified path.
    return bool(a[2] and a[1:] == b[1:] and media_article(left))


def limited_image(url: str) -> bool:
    parsed = urlsplit(url)
    path = parsed.path.lower()
    return bool(
        _SIZE.search(path)
        or any(token in path for token in PREVIEW_URL_TOKENS)
        or "/images/medium/" in path
        or rendition_path(parsed.hostname or "", path) != path
        or any(
            k.lower() in {"width", "height", "w", "h"} and v.isdigit()
            for k, v in parse_qsl(parsed.query)
        )
    )


def image_tier(asset: Mapping[str, Any], requested: str, final: str) -> str:
    full = asset.get("full_size_url") or ""
    preview = asset.get("preview_url") or ""
    if limited_image(final) or (
        same_locator(final, preview)
        and not same_locator(final, full)
        and not looks_like_full_size_asset_url(final)
    ):
        return "preview"
    if (
        same_locator(requested, full)
        or image_url_policy(requested).original_image_match(asset, requested)
        or looks_like_full_size_asset_url(final)
        or looks_like_full_size_asset_url(requested)
    ):
        return "full_size"
    return "unknown"


def media_conflict(asset: Mapping[str, Any], url: str, article: str = "") -> bool:
    """Explicit publisher identifiers take precedence over a matching container."""
    if image_url_policy(url).original_image_match(asset, url) is False:
        return True
    owner = media_article(url)
    page = asset.get("figure_page_url") or ""
    doi = (article or asset.get("doi") or "").lower()
    if owner and doi.startswith("10.") and owner != doi:
        return True
    page_owner = media_article(page)
    if page_owner and (
        owner and page_owner != owner or doi.startswith("10.") and doi != page_owner
    ):
        return True
    if page_owner and asset.get("parent_role") != "panel":
        if image_url_policy(page).viewer_conflict(page, url):
            return True
    path = unquote(urlsplit(url).path)
    dom_id = asset.get("dom_id") or asset.get("anchor_key") or ""
    number = re.fullmatch(r"#?(?:fig(?:ure)?|f)[-_]?0*(\d+)", dom_id, re.I)
    if (
        number
        and asset.get("parent_role") != "panel"
        and "/MediaObjects/" not in path
        and (page or "/cms/" in path or silverchair_image(urlsplit(url).hostname or ""))
    ):
        figure = re.search(r"(?:fig(?:ure)?|f)[-_]?0*(\d+)\.[a-z]+$", path, re.I)
        if figure and int(number[1]) != int(figure[1]):
            return True
    return False


def image_binding(asset: Mapping[str, Any], article: str = "") -> str:
    """Resolve binding independently of file integrity and resolution."""
    status = asset.get("binding_status")
    if status in {"ambiguous", "rejected"}:
        return str(status)
    if asset.get("no_binary_required") or asset.get("kind") == "pdf_extracted_image":
        return "not_applicable"
    if policy := image_source_policy(asset.get("source_kind")):
        return policy.source_binding(asset, article) or "ambiguous"
    refs = [
        asset[k]
        for k in ("url", "full_size_url", "preview_url", "link")
        if asset.get(k) and str(asset[k]).startswith(("https://", "http://"))
    ]
    if not refs and asset.get("original_url"):
        refs.append(asset["original_url"])
    requested = asset.get("download_url") or asset.get("source_url")
    final = asset.get("source_url") or requested
    if not requested or not final:
        return "ambiguous"
    if (
        not same_media(requested, final)
        or media_conflict(asset, requested, article)
        or media_conflict(asset, final, article)
    ):
        return "rejected"
    if image_url_policy(requested).original_image_match(asset, requested) or any(
        same_media(ref, requested) for ref in refs
    ):
        return "verified"
    return "rejected" if refs else "ambiguous"


def verify_image_record(asset: dict[str, Any], article: str) -> None:
    """Use the same evidence on initial indexing and when reading a saved object."""
    asset["binding_status"] = image_binding(asset, article)
    if asset.get("download_tier") == "full_size" and not image_source_policy(
        asset.get("source_kind")
    ):
        requested = asset.get("download_url") or asset.get("source_url") or ""
        asset["download_tier"] = image_tier(
            asset, requested, asset.get("source_url") or requested
        )

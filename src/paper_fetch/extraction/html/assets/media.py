"""Compare publisher media locators without altering signed request URLs."""

from __future__ import annotations

import base64
import hashlib
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

from ....arxiv_id import arxiv_id_from_url, canonical_arxiv_doi
from ....publisher_identity import doi_matches_expected
from ....xml_security import parse_xml
from .dom import PREVIEW_URL_TOKENS, looks_like_full_size_asset_url

_SVG_DATA = "data:image/svg+xml;base64,"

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
    if urlsplit(url).hostname == "journals.plos.org":
        for key, value in parse_qsl(urlsplit(url).query):
            if key == "id" and value.startswith("10.1371/"):
                return re.sub(r"\.(?:[gest]|ex)\d+$", "", value.lower())
    match = re.search(r"/articles/([^/]+)(?:/(?:figures|tables)/|$)", path)
    if match and urlsplit(url).hostname in {"www.nature.com", "nature.com"}:
        return "10.1038/" + match[1].lower()
    match = re.search(r"/article/(10\.\d+/.+?)/(?:figures|tables)/", path)
    return match[1].lower() if match else ""


def _locator(url: str, *, rendition: bool) -> tuple:
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    path = unquote(parsed.path).rstrip("/")
    ignored = _SIGNATURE
    if (
        host in {"mdpi.com", "www.mdpi.com", "pub.mdpi-res.com"}
        and "/article_deploy/html/images/" in path
    ):
        host = "www.mdpi.com"
        timestamp = parsed.query.removesuffix("=")
        if timestamp.isdigit():
            ignored = ignored | {timestamp}
    if rendition:
        if host.endswith(".silverchair-cdn.com"):
            folder, _, name = path.rpartition("/")
            path = folder + "/" + name.removeprefix("m_")
        path = _SIZE.sub("/full/", path)
        path = re.sub(
            r"/(?:preview|original|large|medium|thumb|thumbnail|small|fullsize)/",
            "/full/",
            path,
        )
        path = _IMAGE_EXT.sub("", path)
        ignored = ignored | {"as", "format", "width", "height", "w", "h"}
        if host in {"www.pnas.org", "pnas.org"}:
            ignored |= {"source"}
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


def _plos_redirect(requested: str, final: str) -> bool:
    # PLOS signs a Google Storage object under the parent DOI and a version.
    # Require both the directory and the full JATS object suffix.
    page = urlsplit(requested)
    target = urlsplit(final)
    if (
        page.hostname != "journals.plos.org"
        or target.hostname != "storage.googleapis.com"
    ):
        return False
    identifiers = [v for k, v in parse_qsl(page.query) if k == "id"]
    if len(identifiers) != 1:
        return False
    match = re.fullmatch(
        r"(10\.1371/journal\.([a-z]+\.\d+))\.((?:g|s|t|ex?)\d+)", identifiers[0]
    )
    if not match:
        return False
    doi, article, graphic = match.groups()
    return bool(
        re.fullmatch(
            rf"/plos-corpus-prod/{re.escape(doi)}/\d+/{re.escape(article)}\.{graphic}\.(?:PNG(?:_L)?|tif)",
            unquote(target.path),
        )
    )


def same_media(left: str, right: str) -> bool:
    if not left or not right:
        return False
    if left == right:
        return True
    a, b = (_locator(url, rendition=True) for url in (left, right))
    if a == b or _plos_redirect(left, right) or _plos_redirect(right, left):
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
        or (parsed.hostname or "").endswith(".silverchair-cdn.com")
        and path.rsplit("/", 1)[-1].startswith("m_")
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
        or looks_like_full_size_asset_url(final)
        or looks_like_full_size_asset_url(requested)
    ):
        return "full_size"
    return "unknown"


def media_conflict(asset: Mapping[str, Any], url: str, article: str = "") -> bool:
    """Explicit publisher identifiers take precedence over a matching container."""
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
        viewer = re.search(r"/figures/(\d+)/?$", urlsplit(page).path)
        main = re.search(r"_Fig(\d+)_HTML[.]", urlsplit(url).path, re.I)
        if viewer and main and int(viewer[1]) != int(main[1]):
            return True
    path = unquote(urlsplit(url).path)
    dom_id = asset.get("dom_id") or asset.get("anchor_key") or ""
    number = re.fullmatch(r"#?(?:fig(?:ure)?|f)[-_]?0*(\d+)", dom_id, re.I)
    if (
        number
        and asset.get("parent_role") != "panel"
        and "/MediaObjects/" not in path
        and (
            page
            or "/cms/" in path
            or (urlsplit(url).hostname or "").endswith(".silverchair-cdn.com")
        )
    ):
        figure = re.search(r"(?:fig(?:ure)?|f)[-_]?0*(\d+)\.[a-z]+$", path, re.I)
        if figure and int(number[1]) != int(figure[1]):
            return True
    return False


def _svg_origin(asset: Mapping[str, Any], article: str = "") -> str | None:
    """The vector comes from an identified HTML element, not a separate download."""
    page = asset.get("source_url") or ""
    address = urlsplit(page)
    image_id = asset.get("image_id") or asset.get("source_alt")
    doi = canonical_arxiv_doi(arxiv_id_from_url(page))
    if (
        doi
        and address.path.startswith("/html/")
        and (not article or doi_matches_expected(canonical_arxiv_doi(article), doi))
        and image_id
        and unquote(address.fragment) == image_id
        and (asset.get("url") or "").startswith(_SVG_DATA)
    ):
        return image_id
    return None


def inline_svg_matches(
    asset: Mapping[str, Any], digest: str, *, article: str = ""
) -> bool:
    """Check the original data URI against the file's digest and the element ID."""
    if not (image_id := _svg_origin(asset, article)):
        return False
    try:
        data = base64.b64decode(asset["url"][len(_SVG_DATA) :], validate=True)
        if hashlib.sha256(data).hexdigest() != digest:
            return False
        root = parse_xml(data, source="arXiv inline SVG")
    except ValueError:
        return False
    return root.tag == "{http://www.w3.org/2000/svg}svg" and root.get("id") == image_id


def image_binding(asset: Mapping[str, Any], article: str = "") -> str:
    """Resolve binding independently of file integrity and resolution."""
    status = asset.get("binding_status")
    if status in {"ambiguous", "rejected"}:
        return str(status)
    if asset.get("no_binary_required") or asset.get("kind") == "pdf_extracted_image":
        return "not_applicable"
    if asset.get("source_kind") == "arxiv_inline_svg":
        return "verified" if _svg_origin(asset, article) else "rejected"
    if asset.get("source_kind") == "arxiv_source":
        return (
            "verified"
            if asset.get("source_path") or asset.get("source_href")
            else "ambiguous"
        )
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
    if any(same_media(ref, requested) for ref in refs):
        return "verified"
    return "rejected" if refs else "ambiguous"


def verify_image_record(asset: dict[str, Any], article: str) -> None:
    """Use the same evidence on initial indexing and when reading a saved object."""
    asset["binding_status"] = image_binding(asset, article)
    if asset.get("download_tier") == "full_size" and asset.get("source_kind") not in {
        "arxiv_source",
        "arxiv_inline_svg",
    }:
        requested = asset.get("download_url") or asset.get("source_url") or ""
        asset["download_tier"] = image_tier(
            asset, requested, asset.get("source_url") or requested
        )

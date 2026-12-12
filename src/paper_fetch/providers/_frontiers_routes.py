"""Frontiers routes."""

from __future__ import annotations

import html
import re
import urllib.parse
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from ..extraction.html.landing import fetch_landing_html
from ..http import (
    DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
    RequestFailure,
)
from ..http.headers import header_value
from ..publisher_identity import normalize_doi
from ..reason_codes import NO_RESULT
from ..runtime import RuntimeContext
from ..utils import extend_unique, normalize_text
from .base import (
    ProviderFailure,
    map_request_failure,
)

if TYPE_CHECKING:
    from .frontiers import FrontiersClient


FRONTIERS_HOST = "https://www.frontiersin.org"
FRONTIERS_CANONICAL_ARTICLE_PATTERN = re.compile(
    r"^/journals/(?P<journal_slug>[^/]+)/articles/(?P<doi>10\.3389/[^/?#]+)"
    r"(?:/(?P<kind>full|xml|pdf|epub))?/?$",
    flags=re.IGNORECASE,
)
FRONTIERS_LEGACY_ARTICLE_PATTERN = re.compile(
    r"^/articles/(?P<doi>10\.3389/[^/?#]+)(?:/(?P<kind>full|xml|pdf|epub))?/?$",
    flags=re.IGNORECASE,
)
FRONTIERS_ARTICLE_ID_PATTERN = re.compile(
    r"^10\.3389/[^.]+\.\d{4}\.(?P<article_id>[^/?#]+)$"
)
FRONTIERS_GRAPHIC_FILENAME_PATTERN = re.compile(
    r"(?P<article_id>\d+)-g\d+",
    flags=re.IGNORECASE,
)
FRONTIERS_ORIGINAL_GRAPHIC_URL_PATTERN = re.compile(
    r"https?://(?:www\.)?frontiersin\.org/files/Articles/"
    r"\d+/xml-images/[^\"'<>?&#\s]+",
    flags=re.IGNORECASE,
)
FRONTIERS_ORIGINAL_GRAPHIC_PATH_PATTERN = re.compile(
    r"^/files/Articles/\d+/xml-images/[^/]+$",
    flags=re.IGNORECASE,
)


@dataclass(frozen=True)
class FrontiersArticleRoutes:
    landing_url: str
    xml_url: str | None
    pdf_url: str
    discovery_reason: str = "metadata_canonical"


def _response_body(response: Mapping[str, Any]) -> bytes:
    body = response.get("body", b"")
    if isinstance(body, bytes):
        return body
    if isinstance(body, bytearray):
        return bytes(body)
    if isinstance(body, str):
        return body.encode("utf-8")
    return b""


def _looks_like_html(body: bytes, content_type: str) -> bool:
    lowered_type = normalize_text(content_type).lower()
    if "html" in lowered_type:
        return True
    prefix = body[:1024].lstrip().lower()
    return (
        prefix.startswith(b"<!doctype html")
        or prefix.startswith(b"<html")
        or b"<html" in prefix
    )


def _is_frontiers_url(value: str | None) -> bool:
    parsed = urllib.parse.urlparse(normalize_text(value))
    host = normalize_text(parsed.hostname or "").lower()
    return host == "frontiersin.org" or host == "www.frontiersin.org"


def _frontiers_legacy_landing_url(doi: str) -> str:
    normalized = normalize_doi(doi)
    return f"{FRONTIERS_HOST}/articles/{normalized}/full"


def _frontiers_legacy_pdf_url(doi: str) -> str:
    normalized = normalize_doi(doi)
    return f"{FRONTIERS_HOST}/articles/{normalized}/pdf"


def _canonical_routes_from_url(
    value: str | None,
    *,
    discovery_reason: str = "metadata_canonical",
) -> FrontiersArticleRoutes | None:
    if not _is_frontiers_url(value):
        return None
    parsed = urllib.parse.urlparse(normalize_text(value))
    match = FRONTIERS_CANONICAL_ARTICLE_PATTERN.match(parsed.path)
    if not match:
        return None
    journal_slug = match.group("journal_slug")
    doi = normalize_doi(match.group("doi"))
    if not journal_slug or not doi:
        return None
    base = f"{FRONTIERS_HOST}/journals/{journal_slug}/articles/{doi}"
    return FrontiersArticleRoutes(
        landing_url=f"{base}/full",
        xml_url=f"{base}/xml",
        pdf_url=f"{base}/pdf",
        discovery_reason=discovery_reason,
    )


def _legacy_routes_from_doi(doi: str) -> FrontiersArticleRoutes:
    normalized = normalize_doi(doi)
    landing_url = _frontiers_legacy_landing_url(normalized)
    return FrontiersArticleRoutes(
        landing_url=landing_url,
        xml_url=None,
        pdf_url=_frontiers_legacy_pdf_url(normalized),
        discovery_reason="legacy_doi_fallback",
    )


def _raw_meta_values(raw_meta: Mapping[str, Any], name: str) -> list[str]:
    value = raw_meta.get(name)
    if isinstance(value, str):
        return [value]
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray, str)):
        return [str(item) for item in value if normalize_text(str(item))]
    return []


def _routes_from_landing_metadata(
    *,
    final_url: str,
    raw_meta: Mapping[str, Any],
) -> FrontiersArticleRoutes | None:
    routes = _canonical_routes_from_url(
        final_url,
        discovery_reason="landing_redirect",
    )
    if routes is not None:
        return routes
    for key in ("citation_pdf_url", "citation_fulltext_html_url", "og:url"):
        for value in _raw_meta_values(raw_meta, key):
            routes = _canonical_routes_from_url(
                urllib.parse.urljoin(final_url, value),
                discovery_reason="landing_metadata",
            )
            if routes is not None:
                return routes
    return None


def _metadata_frontiers_urls(metadata: Mapping[str, Any]) -> list[str]:
    urls: list[str] = []
    for key in ("landing_page_url", "source_url", "url"):
        value = normalize_text(str(metadata.get(key) or ""))
        if _is_frontiers_url(value):
            extend_unique(urls, [value])
    for item in metadata.get("fulltext_links") or ():
        if not isinstance(item, Mapping):
            continue
        value = normalize_text(str(item.get("url") or ""))
        if _is_frontiers_url(value):
            extend_unique(urls, [value])
    return urls


def _article_id_from_doi(doi: str | None) -> str:
    match = FRONTIERS_ARTICLE_ID_PATTERN.match(normalize_doi(doi))
    return normalize_text(match.group("article_id")) if match else ""


def _frontiers_graphic_url(*, doi: str | None, href: str | None) -> str:
    normalized_href = normalize_text(href)
    if not normalized_href:
        return ""
    parsed = urllib.parse.urlparse(normalized_href)
    filename = PurePosixPath(parsed.path).name if parsed.path else normalized_href
    if not filename:
        return ""
    stem = filename.rsplit(".", 1)[0]
    article_id = _article_id_from_doi(doi)
    if not article_id:
        match = FRONTIERS_GRAPHIC_FILENAME_PATTERN.search(stem)
        article_id = normalize_text(match.group("article_id")) if match else ""
    if not article_id:
        return ""
    return f"{FRONTIERS_HOST}/files/Articles/{article_id}/xml-images/{stem}.webp"


def _frontiers_graphic_stem(value: str | None) -> str:
    normalized = normalize_text(value)
    if not normalized:
        return ""
    parsed = urllib.parse.urlparse(normalized)
    filename = PurePosixPath(urllib.parse.unquote(parsed.path)).name
    return filename.rsplit(".", 1)[0] if filename else ""


def _is_frontiers_original_graphic_url(value: str | None) -> bool:
    normalized = normalize_text(value)
    if not normalized:
        return False
    parsed = urllib.parse.urlparse(normalized)
    return (
        parsed.scheme.lower() in {"http", "https"}
        and _is_frontiers_url(normalized)
        and bool(FRONTIERS_ORIGINAL_GRAPHIC_PATH_PATTERN.fullmatch(parsed.path))
    )


def _frontiers_original_graphics_from_landing(html_text: str) -> dict[str, str]:
    original_graphics: dict[str, str] = {}
    for match in FRONTIERS_ORIGINAL_GRAPHIC_URL_PATTERN.finditer(
        html.unescape(str(html_text or ""))
    ):
        candidate = normalize_text(match.group(0))
        stem = _frontiers_graphic_stem(candidate)
        if stem and _is_frontiers_original_graphic_url(candidate):
            original_graphics.setdefault(stem, candidate)
    return original_graphics


def _landing_headers(self) -> dict[str, str]:
    return {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "User-Agent": self.user_agent,
    }


def _xml_headers(self) -> dict[str, str]:
    return {
        "Accept": "application/xml,text/xml,application/xhtml+xml;q=0.9,*/*;q=0.8",
        "User-Agent": self.user_agent,
    }


def landing_candidates(
    self: FrontiersClient, doi: str, metadata: Mapping[str, Any]
) -> list[str]:
    candidates: list[str] = []
    for value in _metadata_frontiers_urls(metadata):
        routes = _canonical_routes_from_url(value)
        extend_unique(candidates, [routes.landing_url if routes is not None else value])
    normalized_doi = normalize_doi(doi)
    if normalized_doi:
        extend_unique(candidates, [_frontiers_legacy_landing_url(normalized_doi)])
    return candidates


def route_candidates(
    self: FrontiersClient,
    doi: str,
    metadata: Mapping[str, Any],
    *,
    discover_landing: bool = True,
    context: RuntimeContext | None = None,
) -> list[FrontiersArticleRoutes]:
    routes: list[FrontiersArticleRoutes] = []
    seen: set[tuple[str | None, str]] = set()

    def append_route(route: FrontiersArticleRoutes | None) -> None:
        if route is None:
            return
        key = (route.xml_url, route.pdf_url)
        if key not in seen:
            seen.add(key)
            routes.append(route)

    for value in _metadata_frontiers_urls(metadata):
        append_route(_canonical_routes_from_url(value))

    if not discover_landing:
        return routes

    last_failure: ProviderFailure | None = None
    for landing_url in self.landing_candidates(doi, metadata):
        try:
            landing = fetch_landing_html(
                landing_url,
                transport=self.transport,
                headers=self._landing_headers(),
                timeout=DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
                retry_on_transient=True,
                max_redirects=self.landing_max_redirects,
            )
        except RequestFailure as exc:
            last_failure = map_request_failure(exc)
            continue
        status_code = int(landing.status_code or 200)
        if status_code >= 400:
            last_failure = ProviderFailure(
                NO_RESULT, f"Frontiers landing page returned HTTP {status_code}."
            )
            continue
        content_type = header_value(landing.headers, "content-type", "text/html")
        if "html" not in normalize_text(content_type).lower():
            last_failure = ProviderFailure(
                NO_RESULT,
                f"Frontiers landing page returned non-HTML content: {content_type or 'unknown'}.",
            )
            continue
        raw_meta = (
            landing.metadata.get("raw_meta")
            if isinstance(landing.metadata, Mapping)
            else {}
        )
        route = _routes_from_landing_metadata(
            final_url=landing.final_url,
            raw_meta=raw_meta if isinstance(raw_meta, Mapping) else {},
        )
        append_route(route)
        if context is not None and route is not None:
            observed_doi = normalize_doi(landing.metadata.get("doi"))
            expected_doi = normalize_doi(doi)
            canonical = _canonical_routes_from_url(landing.final_url)
            canonical_matches = bool(
                canonical and canonical.landing_url == route.landing_url
            )
            route_matches = route.landing_url.endswith(f"/{expected_doi}/full")
            if (
                expected_doi
                and route_matches
                and (
                    observed_doi == expected_doi
                    or (not observed_doi and canonical_matches)
                )
            ):
                key = (
                    "frontiers_original_graphics",
                    expected_doi,
                    route.landing_url,
                )
                context.set_session_cache(
                    key,
                    _frontiers_original_graphics_from_landing(landing.html_text),
                )

    append_route(_legacy_routes_from_doi(doi))
    if routes:
        return routes
    if last_failure is not None:
        raise last_failure
    raise ProviderFailure(NO_RESULT, "No Frontiers route candidates were available.")

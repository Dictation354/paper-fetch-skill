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
from ..extraction.source_ledger import Resource
from ..http import (
    RequestFailure,
)
from ..http.body import response_body_bytes
from ..http.headers import header_value
from ..models.objects import missing_table_body
from ..models.schema import (
    AssetProfile,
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
    _canonical_routes_from_url,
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
) -> list[dict[str, Any]]:
    promoted_assets: list[dict[str, Any]] = []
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
            asset["url"] = matched_url
            asset["link"] = matched_url
            asset["original_url"] = matched_url
            asset["download_url"] = matched_url
            asset["full_size_url"] = matched_url
        promoted_assets.append(asset)
    return promoted_assets


def _frontiers_supplementary_anchor(landing_url: str) -> str:
    return f"{landing_url}#supplementary-material" if landing_url else ""


def _normalize_frontiers_extracted_assets(
    assets: Sequence[Mapping[str, Any]],
    *,
    doi: str,
    landing_url: str,
) -> list[dict[str, Any]]:
    normalized_assets: list[dict[str, Any]] = []
    supplementary_anchor = _frontiers_supplementary_anchor(landing_url)
    for item in assets:
        # A caption-only supplementary table remains in the registry with a
        # missing-body diagnostic. It does not supply a file to the downloader.
        if item.get("section") == "supplementary" and missing_table_body(item):
            continue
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
                asset["archive_state"] = "not_archived"
                asset["not_archived_reason"] = (
                    "Frontiers supplementary entry did not expose a downloadable URL."
                )
            if source_value:
                asset["source_url"] = source_value
            elif supplementary_anchor:
                asset["source_url"] = supplementary_anchor
        if asset.get("link"):
            asset["url"] = asset["link"]
        normalized_assets.append(asset)
    return normalized_assets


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


def _read_article_page(self: FrontiersClient, landing_url: str):
    if not _is_frontiers_url(landing_url):
        return None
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
        return None
    if int(landing.status_code or 200) >= 400:
        return None
    content_type = header_value(landing.headers, "content-type", "text/html")
    if "html" not in normalize_text(content_type).lower():
        return None
    return landing


def _landing_original_graphics(
    self: FrontiersClient, landing_url: str, *, inputs=None
) -> dict[str, str]:
    landing = _read_article_page(self, landing_url)
    if not landing:
        return {}
    if inputs is not None:
        inputs.add_resource(
            "landing.html",
            landing.html_text.encode(),
            landing.final_url,
            "html",
            request_url=landing_url,
        )
    return _frontiers_original_graphics_from_landing(landing.html_text)


def _landing_article_id(inputs, doi: str, context=None, *, client=None) -> str | None:
    """Older papers have an internal file number unrelated to the DOI suffix."""
    xml = inputs.sources.roots["primary"]
    route = _canonical_routes_from_url(inputs.sources.resources["primary"].url)
    if not route or not route.landing_url.endswith(f"/{normalize_doi(doi)}/full"):
        return None
    page = inputs.sources.roots.get("subresources/landing.html")
    cached = None
    if page is None:
        if not context:
            return None
        html = context.get_session_cache(
            ("frontiers_landing_source", route.landing_url)
        )
        if html is None and client and xml.find(".//fig/graphic") is not None:
            # An XML-first request may never have visited the article page.
            # Request it once, only while resolving actual file controls.
            landing = _read_article_page(client, route.landing_url)
            html = (
                landing.html_text
                if landing and landing.final_url == route.landing_url
                else ""
            )
            context.set_session_cache(
                ("frontiers_landing_source", route.landing_url), html
            )
            context.set_session_cache(
                ("frontiers_original_graphics", normalize_doi(doi), route.landing_url),
                _frontiers_original_graphics_from_landing(html) if html else {},
            )
        if not html:
            return None
        cached = Resource(
            "subresources/landing.html", "html", html.encode(), route.landing_url
        )
        page = cached.parse()
    elif inputs.sources.resources["subresources/landing.html"].url != route.landing_url:
        return None

    identifiers = page.select('head > meta[name="citation_doi"]')
    numbers = page.select('head > meta[name="citation_firstpage"]')
    if (
        len(identifiers) != 1
        or normalize_doi(identifiers[0].get("content")) != normalize_doi(doi)
        or normalize_doi(
            xml.findtext('front/article-meta/article-id[@pub-id-type="doi"]')
        )
        != normalize_doi(doi)
        or len(numbers) != 1
    ):
        return None
    number = numbers[0].get("content", "")
    if not re.fullmatch(r"[0-9]+", number) or number == _article_id_from_doi(doi):
        return None

    # A bibliographic page number alone is not a file identifier. Match the
    # page's original figures to the XML IDs and filenames in source order.
    figures = xml.findall(".//fig")
    images = page.select(".ArticleFigure picture img[src]")
    if not figures or len(figures) != len(images):
        return None
    for figure, image in zip(figures, images, strict=True):
        graphic = figure.find("graphic")
        url = image["src"]
        if (
            graphic is None
            or not figure.get("id")
            or image.find_parent(class_="ArticleFigure").get("id") != figure.get("id")
            or not _is_frontiers_original_graphic_url(url)
            or not urllib.parse.urlsplit(url).path.startswith(
                f"/files/Articles/{number}/"
            )
            or _frontiers_graphic_stem(url)
            != _frontiers_graphic_stem(
                graphic.get("{http://www.w3.org/1999/xlink}href")
            )
        ):
            return None
    if cached is not None:
        inputs.add_resource("landing.html", cached.body, cached.url, "html", root=page)
    return number


def _supplementary_api_url(article_id: str) -> str:
    return f"{FRONTIERS_HOST}/api/v4/articles/{article_id}/supplemental-data"


def _pending_supplementary(assets, doi, *, article_id=None):
    resolved = [dict(asset) for asset in assets]
    pending = [
        asset
        for asset in resolved
        if asset.get("archive_state") == "not_archived"
        and asset.get("source_href")
        and PurePosixPath(str(asset["source_href"])).name == asset["source_href"]
        and not urllib.parse.urlparse(str(asset["source_href"])).scheme
    ]
    article_id = article_id or _article_id_from_doi(doi)
    if not pending or not article_id:
        return resolved, [], ""
    return resolved, pending, _supplementary_api_url(article_id)


def apply_supplementary_urls(pending, api_url, entries, inputs) -> None:
    """Bind the publisher response to the XML controls before any transfer."""

    def filename(value: str) -> str:
        return re.sub(r"[\s_]+", "", value).casefold()

    files: dict[str, list[Mapping[str, Any]]] = {}
    for entry in entries:
        if isinstance(entry, Mapping):
            files.setdefault(filename(str(entry.get("name") or "")), []).append(entry)

    # A shifted numbered series can have a unique filename in common while
    # referring to different files. Do not assign it to either XML control.
    requested = {filename(str(a["source_href"])) for a in pending}

    def series(name: str) -> str:
        return re.sub(r"\d+(?=\.[^.]+$)", "#", name)

    conflicts = {series(n) for n in requested - files.keys()} & {
        series(n) for n in files.keys() - requested
    }
    for asset in pending:
        name = filename(str(asset["source_href"]))
        matches = files.get(name, [])
        if series(name) in conflicts:
            asset["not_archived_reason"] = (
                "The numbered file series differs between the XML and the Frontiers index."
            )
            continue
        if len(matches) != 1:
            continue
        url = str(matches[0].get("downloadUrl") or "")
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            continue
        number = re.match(r"/(?:files/Articles|articles)/(\d+)/", parsed.path, re.I)
        if number and _supplementary_api_url(number[1]) != api_url:
            continue
        asset.update(
            url=url,
            download_url=url,
            original_url=url,
            link=url,
            archive_state="downloadable",
            source_page_url=api_url,
            filename_hint=str(matches[0]["name"]),
        )
        asset.pop("not_archived_reason", None)
    if inputs and inputs.sources.registry:
        inputs.sources.registry.set_media_targets(pending)


def _resolve_supplementary_urls(
    self: FrontiersClient,
    assets: Sequence[Mapping[str, Any]],
    doi: str,
    *,
    inputs=None,
    context=None,
) -> list[dict[str, Any]]:
    resolved, pending, api_url = _pending_supplementary(assets, doi)
    if not pending:
        return resolved
    article_id = (
        _landing_article_id(inputs, doi, context, client=self) if inputs else None
    )
    if article_id:
        api_url = _supplementary_api_url(article_id)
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
        body = response_body_bytes(response)
        entries = json.loads(body)
        if not isinstance(entries, list):
            raise ValueError("invalid attachment list")
    except (RequestFailure, ValueError) as exc:
        for asset in pending:
            asset["not_archived_reason"] = (
                f"Frontiers supplemental-data lookup failed: {exc}"
            )
        return resolved
    if inputs is not None:
        inputs.add_resource(
            "supplemental-data.json",
            body,
            response.get("url") or api_url,
            "json",
            request_url=api_url,
            root=entries,
        )
        if article_id:
            inputs.parameters["frontiers_article_id"] = article_id
    apply_supplementary_urls(pending, api_url, entries, inputs)
    return resolved


def _supplementary_failures(assets):
    return [
        {
            "kind": "supplementary",
            "reason": "supplementary_url_unresolved",
            "source_href": asset.get("source_href"),
            "source_url": asset.get("source_url") or asset.get("link"),
            "message": asset["not_archived_reason"],
        }
        for asset in assets
        if asset.get("archive_state") == "not_archived"
    ]


def discover_frontiers_supplementary(client, assets, doi, *, inputs=None, context=None):
    resolved = client._resolve_supplementary_urls(
        assets, doi, inputs=inputs, context=context
    )
    return resolved, _supplementary_failures(resolved)


def replay_frontiers_supplementary(assets, doi, resources):
    """The XML replay already applied any captured supplemental-data response."""
    files = [asset for asset in assets if not missing_table_body(asset)]
    failures = _supplementary_failures(files)
    if failures and not resources.get("supplemental-data.json"):
        _, pending, _ = _pending_supplementary(files, doi)
        missing = {asset["source_href"] for asset in pending}
        for failure in failures:
            if failure["source_href"] in missing:
                failure.update(
                    reason="source_entry_missing",
                    message="The snapshot lacks the Frontiers supplemental-data response.",
                )
    return files, failures


def apply_original_graphics(content, original_graphics):
    promoted_assets = _promote_frontiers_original_graphics(
        content.extracted_assets,
        original_graphics=original_graphics,
    )
    if content.source_inputs and (registry := content.source_inputs.sources.registry):
        registry.set_media_targets(promoted_assets)
    return replace(content, extracted_assets=promoted_assets)


def _retained_original_graphics(inputs):
    if inputs.parameters.get("frontiers_article_id"):
        # Keep the evidence from the matched article figures. Other page
        # widgets can mention a different article with the same filename.
        page = inputs.sources.roots["subresources/landing.html"]
        return {
            _frontiers_graphic_stem(image["src"]): image["src"]
            for image in page.select(".ArticleFigure picture img[src]")
        }
    return _frontiers_original_graphics_from_landing(
        inputs.resources["landing.html"].decode()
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
        return not item.get("no_binary_required") and normalize_text(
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
        inputs = content.source_inputs
        if inputs and "landing.html" in inputs.resources:
            original_graphics = _retained_original_graphics(inputs)
        elif (original_graphics := context.get_session_cache(key)) is None:
            original_graphics = self._landing_original_graphics(
                landing_url, inputs=inputs
            )
            if inputs and "landing.html" not in inputs.resources:
                context.set_session_cache(("frontiers_landing_source", landing_url), "")
        elif (
            original_graphics
            and inputs is not None
            and (
                landing := context.get_session_cache(
                    ("frontiers_landing_source", landing_url)
                )
            )
        ):
            inputs.add_resource("landing.html", landing.encode(), landing_url, "html")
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
                self,
                supplementary_assets,
                doi,
                inputs=content.source_inputs,
                context=context,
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

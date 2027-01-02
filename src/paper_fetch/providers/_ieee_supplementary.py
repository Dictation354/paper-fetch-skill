"""IEEE supplementary asset discovery and download helpers."""

from __future__ import annotations

import html as html_lib
import json
from collections.abc import Callable, Iterator, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import Tag

from ..config import resolve_asset_download_concurrency
from ..extraction.attachment_ledger import (
    AttachmentEntry,
    discover_attachments,
    material_section_role,
)
from ..extraction.html import decode_html
from ..extraction.html.assets import (
    split_body_and_supplementary_assets,
)
from ..extraction.source_ledger import Resource, SourceRef
from ..http import RequestFailure, redact_url_for_cache
from ..http.headers import header_value
from ..models.objects import ObjectOrigin
from ..models.schema import AssetProfile
from ..publisher_identity import normalize_doi
from ..runtime import RuntimeContext
from ..source_snapshot import SourceInputs
from ..timeouts import DEFAULT_ARTICLE_AUXILIARY_TIMEOUT_SECONDS
from ..utils import normalize_text, strip_html_tags
from ._errors import RawFulltextPayload
from ._ieee_metadata import (
    IeeeLandingAttempt,
    _landing_metadata_has_multimedia_scope,
    multimedia_request_path,
)
from ._ieee_url import (
    IEEE_BASE_URL,
    IEEE_DOCUMENT_URL_TEMPLATE,
    IEEE_SUPPORT_ICON_PATH,
    _absolute_ieee_asset_url,
    _absolute_ieee_url,
    _article_number_from_metadata,
    _article_number_from_url,
    _is_ignored_ieee_asset_url,
)
from .browser_runtime.types import BrowserRuntimeConfig

IEEE_SUPPLEMENTARY_SCOPE = (
    "#supplementary-materials, .supplementary-materials, #multimedia, .multimedia-files"
)
IEEE_ASSET_URL_ATTRS = tuple(
    "href src data-src data-original data-full-src data-url".split()
)
_MULTIMEDIA_RESOURCE = "subresources/multimedia.json"


def attachment_role(link: Tag, source_url: str) -> tuple[str, str] | None:
    href = str(link.get("href") or "").strip()
    if (
        unquote(urlsplit(urljoin(source_url, href)).path).casefold()
        == IEEE_SUPPORT_ICON_PATH
    ):
        return None
    return material_section_role(link, source_url)


def _small_html_dimension(value: Any) -> bool:
    normalized = normalize_text(str(value or "")).lower().rstrip("px")
    if not normalized:
        return False
    try:
        return 0 < int(float(normalized)) <= 32
    except (TypeError, ValueError):
        return False


def _ieee_support_icon_text(value: str) -> bool:
    normalized = normalize_text(value).lower()
    if not normalized:
        return False
    tokens = set(normalized.replace("-", " ").replace("_", " ").split())
    return "icon" in tokens and ("support" in tokens or "help" in tokens)


def _looks_like_ieee_support_icon_node(node: Tag) -> bool:
    if node.name != "img":
        return False
    if set(node.get("class", [])) >= {"qtooltip", "moreInfo"} and node.find_parent(
        class_="formula"
    ):
        return True
    # A separately hosted Xplore support icon is an interface thumbnail.
    return bool(
        _absolute_ieee_asset_url(str(node.get("src") or ""), IEEE_BASE_URL).startswith(
            IEEE_BASE_URL + "/assets/img/"
        )
        and _ieee_support_icon_text(str(node.get("alt") or node.get("title") or ""))
        and _small_html_dimension(node.get("width"))
        and _small_html_dimension(node.get("height"))
    )


def _ieee_tag_has_ignored_asset_url(node: Tag) -> bool:
    if _looks_like_ieee_support_icon_node(node):
        return True
    for attr_name in IEEE_ASSET_URL_ATTRS:
        value = normalize_text(str(node.get(attr_name) or ""))
        if value and _is_ignored_ieee_asset_url(
            _absolute_ieee_asset_url(value, IEEE_BASE_URL)
        ):
            return True
    return False


def multimedia_entries(
    payload: Mapping[str, Any], source_url: str, resource_id: str
) -> Iterator[AttachmentEntry]:
    """Keep each Xplore multimedia item, even if it has no download address."""
    records = payload.get("multimedia")
    if not isinstance(records, list):
        return
    for i, record in enumerate(records):
        if not isinstance(record, Mapping):
            continue
        href = next(
            (
                record[k]
                for k in ("filePath", "fileUrl", "downloadUrl", "url")
                if record.get(k)
            ),
            "",
        )
        absolute = urljoin(source_url, href)
        yield AttachmentEntry(
            SourceRef(resource_id, f"/multimedia/{i}", "attachment"),
            "ieee.multimedia",
            (absolute, href)
            if href
            and not href.startswith("#")
            and urlsplit(absolute).scheme in {"https", "http"}
            else (),
            control=record,
        )


def _supplementary_assets_from_ieee_multimedia_payload(
    payload: Mapping[str, Any],
    source_url: str,
    *,
    inputs: SourceInputs | None = None,
    raw_body: bytes | None = None,
    request_url: str = "",
) -> list[dict[str, Any]]:
    if not isinstance(payload.get("multimedia"), list):
        return []
    key = _MULTIMEDIA_RESOURCE
    if inputs is not None:
        if key not in inputs.sources.resources:
            landing = "subresources/landing.json"
            info = inputs.sources.roots.get(landing, {})
            parent = inputs.sources.request(
                "multimedia.json",
                request_url or source_url,
                origin=landing if landing in inputs.sources.resources else "primary",
                path=multimedia_request_path(info),
            )
            inputs.parameters["multimedia_url"] = source_url
            inputs.add_resource(
                "multimedia.json",
                raw_body if raw_body is not None else json.dumps(payload).encode(),
                source_url,
                "json",
                parent=parent,
                request_url=request_url,
                root=payload,
            )
        entries = inputs.sources.attachment_entries("ieee", key)
    else:
        entries = discover_attachments(
            payload, provider="ieee", source_url=source_url, resource_id=key
        )
    assets: list[dict[str, Any]] = []
    for entry in entries:
        item = entry.control
        if not isinstance(item, Mapping) or not entry.targets:
            continue
        index = entry.source.node_path.rsplit("/", 1)[-1]
        url = entry.targets[0]
        if not url or _is_ignored_ieee_asset_url(url):
            continue
        filename = normalize_text(str(item.get("fileName") or ""))
        title = normalize_text(str(item.get("title") or ""))
        description = normalize_text(
            html_lib.unescape(strip_html_tags(str(item.get("description") or "")) or "")
        )
        asset: dict[str, Any] = {
            "kind": "supplementary",
            "binding_status": "bound",
            "origins": [
                asdict(ObjectOrigin(entry.source, "supplementary", None, "definition"))
            ],
            "heading": title or filename or "Supplementary Material",
            "anchor_key": f"multimedia[{index}]",
            "caption": description,
            "url": url,
            "section": "supplementary",
        }
        asset["source_href"] = url
        article_number = _article_number_from_url(source_url)
        if article_number:
            asset["source_page_url"] = IEEE_DOCUMENT_URL_TEMPLATE.format(
                article_number=article_number
            )
        if filename:
            asset["filename_hint"] = filename
        media_type = normalize_text(str(item.get("mediaType") or ""))
        if media_type:
            asset["media_type"] = media_type
        media_doi = normalize_doi(str(item.get("doi") or ""))
        if media_doi:
            asset["doi"] = media_doi
        assets.append(asset)
    return assets


def register_multimedia(
    payload: Mapping[str, Any],
    source_url: str,
    *,
    inputs: SourceInputs | None,
    raw_body: bytes,
    request_url: str = "",
) -> list[dict[str, Any]]:
    """Account for the response and each original item before download selection."""
    assets = _supplementary_assets_from_ieee_multimedia_payload(
        payload, source_url, inputs=inputs, raw_body=raw_body, request_url=request_url
    )
    if inputs is None:
        return assets
    sources = inputs.sources
    key = _MULTIMEDIA_RESOURCE
    response = sources.resources.get(key)
    if response is None or response.body != raw_body:
        sources.discovery_losses.append(("source_entry_missing", key))
        return assets
    paths = set(sources.ledgers[key].paths)
    controls = {entry.source.node_path for entry in sources.attachments.get(key, ())}
    for index, item in enumerate(payload["multimedia"]):
        if not isinstance(item, Mapping):
            continue
        path = f"/multimedia/{index}"
        if path not in paths:
            sources.discovery_losses.append(("source_region_missing", key + path))
        if path not in controls:
            sources.discovery_losses.append(("source_entry_missing", key + path))
    return assets


@dataclass(frozen=True, slots=True)
class MultimediaResponse:
    body: bytes = field(repr=False)
    url: str = field(repr=False)


def cached_multimedia_response(
    runtime_context: RuntimeContext | None,
    *,
    article_number: str,
    multimedia_url: str,
) -> MultimediaResponse | None:
    if runtime_context is None:
        return None
    return runtime_context.get_session_cache(
        _multimedia_cache_key(article_number, multimedia_url)
    )


def cache_multimedia_response(
    runtime_context: RuntimeContext | None,
    *,
    article_number: str,
    multimedia_url: str,
    body: bytes,
    response_url: str,
) -> None:
    if runtime_context is not None:
        runtime_context.set_session_cache(
            _multimedia_cache_key(article_number, multimedia_url),
            MultimediaResponse(body, response_url),
        )


def _multimedia_cache_key(article_number: str, multimedia_url: str) -> tuple[str, ...]:
    return (
        "ieee",
        "multimedia_assets",
        normalize_text(article_number),
        redact_url_for_cache(multimedia_url),
    )


def _read_multimedia_index(
    response: Mapping[str, Any] | None, endpoint: str
) -> tuple[Mapping[str, Any], bytes, str]:
    if (
        not response
        or int(response.get("status_code") or response.get("status") or 200) >= 400
    ):
        raise ValueError("IEEE multimedia index request failed.")
    body = bytes(response.get("body") or b"")
    payload = json.loads(
        decode_html(
            body,
            content_type=header_value(response.get("headers"), "content-type"),
        )
    )
    if not isinstance(payload, Mapping) or not isinstance(
        payload.get("multimedia"), list
    ):
        raise ValueError("IEEE multimedia index is incomplete.")
    url = _absolute_ieee_url(str(response.get("url") or endpoint), endpoint)
    return payload, body, url


def fetch_ieee_multimedia_assets(
    transport: Any,
    landing_attempt: IeeeLandingAttempt,
    *,
    multimedia_url: str,
    headers: Mapping[str, str],
    timeout: float = DEFAULT_ARTICLE_AUXILIARY_TIMEOUT_SECONDS,
    runtime_context: RuntimeContext | None = None,
    strict: bool = False,
    recover: Callable[[], Mapping[str, Any] | None] | None = None,
) -> list[dict[str, Any]]:
    if not landing_attempt.article_number or not _landing_metadata_has_multimedia_scope(
        landing_attempt.landing_metadata
    ):
        return []
    cached = cached_multimedia_response(
        runtime_context,
        article_number=landing_attempt.article_number,
        multimedia_url=multimedia_url,
    )
    if cached is not None:
        body, response_url = cached.body, cached.url
        inputs = landing_attempt.source_inputs
        root = inputs.sources.roots.get(_MULTIMEDIA_RESOURCE) if inputs else None
        payload = root if isinstance(root, Mapping) else json.loads(body)
    else:
        try:
            response = transport.request(
                "GET",
                multimedia_url,
                headers=headers,
                timeout=timeout,
                retry_on_transient=True,
            )
            payload, body, response_url = _read_multimedia_index(
                response, multimedia_url
            )
        except (RequestFailure, TypeError, ValueError):
            if recover is not None:
                payload, body, response_url = _read_multimedia_index(
                    recover(), multimedia_url
                )
            elif strict:
                raise
            else:
                return []
    if any(
        number and number != landing_attempt.article_number
        for number in (
            _article_number_from_metadata(payload),
            _article_number_from_url(response_url),
        )
    ):
        if strict:
            raise ValueError("IEEE multimedia index belongs to a different article.")
        return []
    assets = register_multimedia(
        payload,
        response_url,
        inputs=landing_attempt.source_inputs,
        raw_body=body,
        request_url=multimedia_url,
    )
    if cached is None:
        cache_multimedia_response(
            runtime_context,
            article_number=landing_attempt.article_number,
            multimedia_url=multimedia_url,
            body=body,
            response_url=response_url,
        )
    return assets


def download_ieee_related_assets(
    transport: Any,
    doi: str,
    metadata: Mapping[str, Any],
    raw_payload: RawFulltextPayload,
    output_dir: Path,
    *,
    user_agent: str,
    env: Mapping[str, str],
    asset_profile: AssetProfile,
    browser_runtime_config: BrowserRuntimeConfig,
    runtime_context: RuntimeContext,
) -> dict[str, list[dict[str, Any]]]:
    content = raw_payload.content
    body_assets, supplementary_assets = split_body_and_supplementary_assets(
        content.extracted_assets, asset_profile=asset_profile
    )
    body_assets = [
        item
        for item in body_assets
        if normalize_text(str(item.get("kind") or "")).lower()
        in {"figure", "table", "formula"}
        and normalize_text(str(item.get("section") or "")).lower() != "supplementary"
    ]
    merged_metadata = content.merged_metadata
    article_id = (
        normalize_doi(str((merged_metadata or {}).get("doi") or doi or ""))
        or normalize_doi(doi)
        or normalize_text(str(metadata.get("title") or ""))
        or content.source_url
    )
    landing_or_source_url = normalize_text(
        str((merged_metadata or {}).get("landing_page_url") or content.source_url or "")
    )
    article_number = (
        _article_number_from_metadata(merged_metadata)
        or _article_number_from_metadata(metadata)
        or _article_number_from_url(content.source_url)
        or _article_number_from_url(landing_or_source_url)
    )
    canonical_landing_url = (
        IEEE_DOCUMENT_URL_TEMPLATE.format(article_number=article_number)
        if article_number
        else landing_or_source_url
    )
    seed_urls = [canonical_landing_url] if canonical_landing_url else []
    concurrency = resolve_asset_download_concurrency(env)
    from ._ieee_asset_recovery import download_ieee_assets_with_browser

    return download_ieee_assets_with_browser(
        transport=transport,
        article_id=article_id,
        output_dir=output_dir,
        asset_profile=asset_profile,
        body_assets=body_assets,
        supplementary_assets=supplementary_assets,
        canonical_landing_url=canonical_landing_url,
        seed_urls=seed_urls,
        concurrency=concurrency,
        user_agent=user_agent,
        content=content,
        browser_runtime_config=browser_runtime_config,
        runtime_context=runtime_context,
    )


def _ieee_index(client, doi, metadata, context, attempt=None, *, download=False):
    from dataclasses import replace

    from ..extraction.html._metadata import parse_html_metadata
    from ..reason_codes import IDENTITY_MISMATCH
    from ._errors import ProviderContent, ProviderFailure
    from ._ieee_metadata import index_landing_responses, landing_input
    from ._ieee_url import _article_number_from_metadata, _article_number_from_url
    from .supplementary import _html_assets, _material_inputs, _verify_identity

    if attempt is None:
        attempt = client._fetch_landing_attempt(doi, metadata, context=context)
    observed = (
        {}
        if attempt.landing_metadata.get("doi") and attempt.landing_metadata.get("title")
        else parse_html_metadata(attempt.html_text, attempt.response_url)
    )
    _verify_identity(
        metadata,
        {
            "doi": attempt.landing_metadata.get("doi") or observed.get("doi"),
            "title": attempt.landing_metadata.get("title") or observed.get("title"),
        },
    )
    observed_numbers = {
        number
        for number in (
            _article_number_from_metadata(attempt.landing_metadata),
            _article_number_from_url(attempt.response_url),
        )
        if number
    }
    expected_numbers = {
        number
        for number in (
            _article_number_from_metadata(metadata),
            _article_number_from_url(attempt.landing_url),
        )
        if number
    }
    if (
        observed_numbers != {attempt.article_number}
        or expected_numbers - observed_numbers
    ):
        raise ProviderFailure(
            IDENTITY_MISMATCH, "IEEE landing article number mismatch."
        )
    inputs = attempt.source_inputs or _material_inputs(
        attempt.html_text, attempt.response_url
    )
    if not attempt.source_inputs:
        attempt = replace(attempt, source_inputs=inputs)
    if "primary" not in inputs.sources.resources:
        inputs.sources.add(
            Resource(
                "primary", "html", attempt.html_text.encode(), attempt.response_url
            )
        )
    if "landing.json" not in inputs.resources:
        inputs.add_json("landing.json", landing_input(attempt.landing_metadata))
    index_landing_responses(inputs, attempt.response_url)
    assets, failures = _html_assets(inputs, client.name)
    multimedia_url = client._multimedia_url(attempt.article_number)
    diagnostic: dict[str, Any] = {}

    def recover():
        from ._ieee_asset_recovery import recover_multimedia_response
        from .browser_runtime import api as browser_api

        config = browser_api.load_runtime_config(
            context.env if context.env is not None else client.env,
            provider=client.name,
            doi=attempt.normalized_doi,
        )
        return recover_multimedia_response(
            attempt, multimedia_url, context, config, diagnostic
        )

    try:
        assets.extend(
            fetch_ieee_multimedia_assets(
                client.transport,
                attempt,
                multimedia_url=multimedia_url,
                headers=client._multimedia_headers(attempt.response_url),
                recover=recover if download else None,
                runtime_context=context,
                strict=True,
            )
        )
    except (ProviderFailure, RequestFailure, ValueError, TypeError) as exc:
        failures.append(
            {
                "kind": "supplementary",
                "heading": "Multimedia index",
                "source_url": multimedia_url,
                "reason": "ieee_multimedia_discovery_failed",
                **({"diagnostic": diagnostic} if diagnostic else {}),
                "message": str(exc),
            }
        )
    return RawFulltextPayload(
        provider=client.name,
        content=ProviderContent(
            route_kind="html",
            source_url=attempt.response_url,
            content_type="text/html",
            body=attempt.html_text.encode(),
            source_inputs=inputs,
            merged_metadata=attempt.merged_metadata,
            extracted_assets=assets,
            browser_context_seed=dict(attempt.browser_context_seed or {}),
            diagnostics={
                "supplementary_discovery_failures": failures,
                "supplementary_index_urls": [multimedia_url],
            },
        ),
    )

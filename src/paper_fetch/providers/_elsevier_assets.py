"""Elsevier assets."""

from __future__ import annotations

import mimetypes
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..config import resolve_asset_download_concurrency
from ..extraction.html.assets import (
    FIGURE_KIND,
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    download_assets,
)
from ..extraction.html.signals import ASSET_BLOCKING_REASON_TOKENS
from ..extraction.xml_nodes import xml_local_name
from ..http import (
    HttpTransport,
    is_xml_content_type,
)
from ..models.schema import (
    AssetProfile,
)
from ..publisher_identity import normalize_doi
from ..runtime import RuntimeContext
from ..utils import (
    empty_asset_results,
    normalize_text,
)
from . import _elsevier_html
from ._asset_retry import (
    AssetRetryPolicy,
    assets_for_network_retry,
    merge_asset_failures,
    merge_asset_retry_results,
)
from ._elsevier_objects import (
    elsevier_asset_priority,
    extract_elsevier_object_references,
    resolve_elsevier_formula_locator,
)
from ._elsevier_xml import elsevier_xml_root_from_payload, first_xml_child_text
from ._elsevier_xml_rules import (
    classify_elsevier_asset_kind,
    infer_elsevier_asset_group_key,
)
from ._retry_categories import (
    DEFAULT_RETRYABLE_ASSET_ERROR_CATEGORIES,
    NETWORK_RETRYABLE_REASON_TOKENS,
)
from .base import (
    RawFulltextPayload,
)

if TYPE_CHECKING:
    from .elsevier import ElsevierClient


_ELSEVIER_RETRYABLE_BODY_ASSET_TYPES = frozenset({"image", "table_asset"})
_ELSEVIER_RETRYABLE_ASSET_ERROR_CATEGORIES = DEFAULT_RETRYABLE_ASSET_ERROR_CATEGORIES
_ELSEVIER_NON_RETRYABLE_ASSET_REASON_TOKENS = (
    "unsupported asset url scheme",
    "non-http",
    "non http",
    *ASSET_BLOCKING_REASON_TOKENS,
)
_ELSEVIER_RETRYABLE_ASSET_REASON_TOKENS = NETWORK_RETRYABLE_REASON_TOKENS


def build_elsevier_object_url(attachment_eid: str) -> str:
    encoded_eid = urllib.parse.quote(attachment_eid.strip(), safe="")
    return f"https://api.elsevier.com/content/object/eid/{encoded_eid}?httpAccept=%2A%2F%2A"


def extract_elsevier_asset_references(
    xml_body: bytes,
    *,
    context: RuntimeContext | None = None,
    source_url: str | None = None,
    xml_root: ET.Element | None = None,
) -> list[dict[str, Any]]:
    root = (
        xml_root
        if xml_root is not None
        else elsevier_xml_root_from_payload(
            xml_body,
            context=context,
            source_url=source_url,
        )
    )
    if root is None:
        return []

    from ..extraction.xml_formulas import xml_formula_image_source

    formula_sources = {
        key: xml_formula_image_source(node)
        for node in root.iter()
        if isinstance(node.tag, str)
        and xml_local_name(node.tag) in {"formula", "inline-formula"}
        and (key := resolve_elsevier_formula_locator(node))
    }
    mathml_alt_images = {
        infer_elsevier_asset_group_key(str(element.get("altimg")))
        for element in root.iter()
        if element.tag == "{http://www.w3.org/1998/Math/MathML}math"
        and element.get("altimg")
    }
    references_by_key: dict[tuple[str, str], tuple[int, dict[str, Any]]] = {}

    def register(
        reference: dict[str, Any], *, key: tuple[str, str], priority: int
    ) -> None:
        # MathML already supplies these formula images' semantic content.
        # Apply this to both object and attachment representations; the object
        # index used by formula fallback remains intact.
        if key[1] in mathml_alt_images:
            return
        if key[1] in formula_sources:
            # Attachments may classify the same fx object as appendix artwork.
            key = ("image", key[1])
            reference.update(
                asset_type="image",
                kind="formula",
                anchor_key=key[1],
                formula_source=formula_sources[key[1]],
            )
        existing = references_by_key.get(key)
        if existing is None or priority < existing[0]:
            references_by_key[key] = (priority, reference)

    for reference in extract_elsevier_object_references(root, formula_sources.keys()):
        asset_kind = str(reference.get("asset_type") or "")
        ref = str(reference.get("source_ref") or "")
        register(
            reference,
            key=(asset_kind, infer_elsevier_asset_group_key(ref)),
            priority=elsevier_asset_priority(
                asset_kind,
                str(reference.get("object_type") or ""),
                str(reference.get("category") or ""),
            ),
        )

    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        if xml_local_name(element.tag) != "attachment":
            continue

        attachment_type = (
            first_xml_child_text(element, "attachment-type") or ""
        ).strip()
        attachment_eid = (first_xml_child_text(element, "attachment-eid") or "").strip()
        filename = (first_xml_child_text(element, "filename") or "").strip()
        attachment_mimetype: str | None = None
        extension = (first_xml_child_text(element, "extension") or "").strip().lower()
        if extension:
            clean_extension = extension.lstrip(".")
            filename_for_guess = (
                filename
                if filename.lower().endswith(f".{clean_extension}")
                else f"attachment.{clean_extension}"
            )
            attachment_mimetype = mimetypes.guess_type(filename_for_guess)[0]

        if not attachment_eid:
            continue
        asset_kind = classify_elsevier_asset_kind(attachment_eid, attachment_type)

        reference = {
            "asset_type": asset_kind,
            "source_kind": "attachment",
            "source_ref": attachment_eid,
            "source_url": build_elsevier_object_url(attachment_eid),
            "content_type": attachment_mimetype,
            "filename_hint": filename or attachment_eid,
            "attachment_type": attachment_type or None,
        }
        register(
            reference,
            key=(asset_kind, infer_elsevier_asset_group_key(attachment_eid)),
            priority=elsevier_asset_priority(asset_kind, attachment_type),
        )

    return [item[1] for item in references_by_key.values()]


def filter_elsevier_asset_references(
    references: list[dict[str, Any]],
    *,
    asset_profile: AssetProfile,
) -> list[dict[str, Any]]:
    if asset_profile == "none":
        return []
    if asset_profile == "body":
        allowed_asset_types = {"image", "table_asset"}
        return [
            reference
            for reference in references
            if str(reference.get("asset_type") or "") in allowed_asset_types
        ]
    return list(references)


def elsevier_asset_result_kind(asset_type: str | None) -> str:
    normalized = normalize_text(asset_type).lower()
    if normalized == "table_asset":
        return "table"
    if normalized == "supplementary":
        return "supplementary"
    return "figure"


def elsevier_asset_result_section(asset_type: str | None) -> str:
    normalized = normalize_text(asset_type).lower()
    if normalized == "supplementary":
        return "supplementary"
    if normalized == "appendix_image":
        return "appendix"
    return "body"


def _elsevier_asset_heading(reference: Mapping[str, Any]) -> str:
    return str(reference.get("filename_hint") or reference.get("source_ref") or "Asset")


def _elsevier_asset_retry_key(item: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        normalize_text(str(item.get("asset_type") or "")).lower(),
        normalize_text(str(item.get("source_ref") or "")),
        normalize_text(
            str(
                item.get("source_url")
                or item.get("download_url")
                or item.get("url")
                or ""
            )
        ),
    )


def _elsevier_retryable_body_asset_failure(failure: Mapping[str, Any]) -> bool:
    if failure.get("status") is not None:
        return False
    asset_type = normalize_text(str(failure.get("asset_type") or "")).lower()
    if asset_type not in _ELSEVIER_RETRYABLE_BODY_ASSET_TYPES:
        return False
    if normalize_text(str(failure.get("section") or "")).lower() not in {"", "body"}:
        return False

    failure_url = normalize_text(
        str(
            failure.get("source_url")
            or failure.get("url")
            or failure.get("download_url")
            or ""
        )
    )
    if failure_url:
        parsed_url = urllib.parse.urlparse(failure_url)
        if parsed_url.scheme and parsed_url.scheme.lower() not in {"http", "https"}:
            return False

    reason = normalize_text(str(failure.get("reason") or "")).lower()
    if reason and any(
        token in reason for token in _ELSEVIER_NON_RETRYABLE_ASSET_REASON_TOKENS
    ):
        return False

    error_category = normalize_text(str(failure.get("error_category") or "")).lower()
    if error_category:
        return error_category in _ELSEVIER_RETRYABLE_ASSET_ERROR_CATEGORIES

    if not reason:
        return False
    return any(token in reason for token in _ELSEVIER_RETRYABLE_ASSET_REASON_TOKENS)


def _elsevier_body_asset_matches_failure(
    reference: Mapping[str, Any], failure: Mapping[str, Any]
) -> bool:
    if (
        normalize_text(str(reference.get("asset_type") or "")).lower()
        not in _ELSEVIER_RETRYABLE_BODY_ASSET_TYPES
    ):
        return False
    reference_url = normalize_text(str(reference.get("source_url") or ""))
    failure_url = normalize_text(
        str(
            failure.get("source_url")
            or failure.get("url")
            or failure.get("download_url")
            or ""
        )
    )
    if reference_url and reference_url == failure_url:
        return True

    reference_ref = normalize_text(str(reference.get("source_ref") or ""))
    failure_ref = normalize_text(str(failure.get("source_ref") or ""))
    if reference_ref and reference_ref == failure_ref:
        return True

    reference_heading = normalize_text(_elsevier_asset_heading(reference))
    failure_heading = normalize_text(str(failure.get("heading") or ""))
    return bool(reference_heading and reference_heading == failure_heading)


ELSEVIER_ASSET_RETRY_POLICY = AssetRetryPolicy(
    name="elsevier",
    key_fn=_elsevier_asset_retry_key,
    retryable_failure=_elsevier_retryable_body_asset_failure,
    failure_match=_elsevier_body_asset_matches_failure,
)


def download_elsevier_related_assets(
    transport: HttpTransport,
    *,
    doi: str,
    xml_body: bytes,
    output_dir: Path | None,
    headers: Mapping[str, str],
    asset_profile: AssetProfile = "all",
    context: RuntimeContext | None = None,
    source_url: str | None = None,
    asset_download_concurrency: int | None = None,
    selected_references: list[dict[str, Any]] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    if output_dir is None:
        return empty_asset_results()

    references = filter_elsevier_asset_references(
        selected_references
        if selected_references is not None
        else extract_elsevier_asset_references(
            xml_body, context=context, source_url=source_url
        ),
        asset_profile=asset_profile,
    )
    if not references:
        return empty_asset_results()
    body_references = [
        reference
        for reference in references
        if reference.get("asset_type") != "supplementary"
    ]
    supplementary_references = [
        reference
        for reference in references
        if reference.get("asset_type") == "supplementary"
    ]
    if asset_download_concurrency is not None:
        try:
            active_asset_download_concurrency = max(1, int(asset_download_concurrency))
        except (TypeError, ValueError):
            active_asset_download_concurrency = resolve_asset_download_concurrency(
                context.env if context is not None else None
            )
    else:
        active_asset_download_concurrency = resolve_asset_download_concurrency(
            context.env if context is not None else None
        )

    downloads: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []

    def download_body_references(
        references_to_download: Sequence[Mapping[str, Any]],
        *,
        concurrency: int,
    ) -> dict[str, list[dict[str, Any]]]:
        if not references_to_download:
            return empty_asset_results()
        normalized_assets = [
            {
                **dict(reference),
                "kind": reference.get("kind")
                or elsevier_asset_result_kind(reference.get("asset_type")),
                "heading": _elsevier_asset_heading(reference),
                "caption": "",
                "section": elsevier_asset_result_section(reference.get("asset_type")),
                "url": reference.get("source_url"),
                "download_url": reference.get("source_url"),
            }
            for reference in references_to_download
        ]
        result = download_assets(
            FIGURE_KIND,
            transport,
            article_id=doi,
            assets=normalized_assets,
            output_dir=output_dir,
            user_agent=headers.get("User-Agent", ""),
            asset_profile=asset_profile,
            options=AssetDownloadOptions(
                headers=headers,
                candidate_headers_filter=_object_request_headers,
                sensitive_headers=("X-ELS-APIKey",),
                candidate_builder=lambda _transport, *, asset, **_kwargs: [
                    normalize_text(str(asset.get("source_url") or ""))
                ],
                asset_download_concurrency=concurrency,
                fetch_policy="direct_then_browser",
                provider_name="elsevier",
                route_name="object_assets",
                runtime_context=context,
            ),
        )
        for asset in result.get("assets") or []:
            asset["download_tier"] = "object_reference"
        return result

    body_result = download_body_references(
        body_references, concurrency=active_asset_download_concurrency
    )
    retry_references = assets_for_network_retry(
        body_references,
        body_result.get("asset_failures") or [],
        policy=ELSEVIER_ASSET_RETRY_POLICY,
    )
    if retry_references:
        retry_result = download_body_references(retry_references, concurrency=1)
        body_result = {
            "assets": merge_asset_retry_results(
                body_result.get("assets") or [],
                retry_result.get("assets") or [],
                policy=ELSEVIER_ASSET_RETRY_POLICY,
            ),
            "asset_failures": merge_asset_failures(
                body_result.get("asset_failures") or [],
                retry_result.get("asset_failures") or [],
                policy=ELSEVIER_ASSET_RETRY_POLICY,
                retried_assets=retry_references,
            ),
        }
    downloads.extend(list(body_result.get("assets") or []))
    failures.extend(list(body_result.get("asset_failures") or []))

    supplementary_result = download_assets(
        SUPPLEMENTARY_KIND,
        transport,
        article_id=doi,
        assets=[
            {
                "kind": "supplementary",
                "heading": reference.get("filename_hint")
                or reference.get("source_ref")
                or "Supplementary Material",
                "caption": "",
                "section": "supplementary",
                "url": reference.get("source_url"),
                "download_url": reference.get("source_url"),
                "source_url": reference.get("source_url"),
                "content_type": reference.get("content_type"),
                "filename_hint": reference.get("filename_hint"),
                "asset_type": reference.get("asset_type"),
                "source_kind": reference.get("source_kind"),
                "source_ref": reference.get("source_ref"),
                "attachment_type": reference.get("attachment_type"),
                "object_type": reference.get("object_type"),
                "category": reference.get("category"),
            }
            for reference in supplementary_references
        ],
        output_dir=output_dir,
        user_agent=headers.get("User-Agent", ""),
        asset_profile=asset_profile,
        options=AssetDownloadOptions(
            headers=headers,
            asset_download_concurrency=active_asset_download_concurrency,
            provider_name="elsevier",
            runtime_context=context,
        ),
    )
    downloads.extend(list(supplementary_result.get("assets") or []))
    failures.extend(list(supplementary_result.get("asset_failures") or []))

    return {
        "assets": downloads,
        "asset_failures": failures,
    }


def _object_request_headers(url: str, headers: Mapping[str, str]) -> dict[str, str]:
    """Scope Object Retrieval credentials to the official HTTPS endpoint."""
    try:
        parsed = urllib.parse.urlsplit(url)
        official = (
            parsed.scheme == "https"
            and parsed.hostname == "api.elsevier.com"
            and parsed.port in {None, 443}
            and parsed.username is None
            and parsed.password is None
            and parsed.path.startswith("/content/object/")
        )
    except ValueError:
        official = False
    return {
        key: value
        for key, value in headers.items()
        if official or key.lower() != "x-els-apikey"
    }


def download_related_assets(
    self: ElsevierClient,
    doi: str,
    metadata: Mapping[str, Any],
    raw_payload: RawFulltextPayload,
    output_dir: Path | None,
    *,
    asset_profile: AssetProfile = "all",
    context: RuntimeContext | None = None,
) -> dict[str, list[dict[str, Any]]]:
    context = self._runtime_context(context, output_dir=output_dir)
    if "html" in raw_payload.content.content_type.lower():
        return self._download_browser_backed_related_assets(
            doi,
            metadata,
            raw_payload,
            output_dir,
            asset_profile=asset_profile,
            context=context,
            assets=_elsevier_html.extract_assets(
                raw_payload.content.body.decode("utf-8", errors="replace"),
                raw_payload.content.source_url,
                asset_profile=asset_profile,
            ),
        )
    normalized_doi = normalize_doi(doi)
    if not normalized_doi or not is_xml_content_type(raw_payload.content.content_type):
        return empty_asset_results()
    return download_elsevier_related_assets(
        self.transport,
        doi=normalized_doi,
        xml_body=raw_payload.content.body,
        output_dir=output_dir,
        headers=self._base_headers("*/*"),
        asset_profile=asset_profile,
        context=context,
        source_url=raw_payload.content.source_url,
    )

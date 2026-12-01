"""Elsevier provider client and XML asset helpers."""

from __future__ import annotations

import mimetypes
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

from ..config import build_user_agent, resolve_asset_download_concurrency
from ..elsevier_identifiers import extract_elsevier_pii_from_url, normalize_elsevier_pii
from ..extraction.html.assets import (
    FIGURE_KIND,
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    download_assets,
)
from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import ProviderHtmlRules
from ..extraction.html.signals import ASSET_BLOCKING_REASON_TOKENS
from ..failure import FailureDiagnostics
from ..http import (
    PDF_MIME_TYPE,
    HttpRequestPolicy,
    HttpTransport,
    RequestFailure,
    decode_json_object_response,
    is_xml_content_type,
    provider_request_policy,
)
from ..http.headers import header_value
from ..metadata.types import ProviderMetadata
from ..models import (
    AssetProfile,
    article_from_markdown,
    article_from_structure,
    metadata_only_article,
)
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..pdf_limits import pdf_max_bytes
from ..publication_dates import publication_date
from ..publisher_identity import extract_doi, normalize_doi, validate_extracted_identity
from ..quality.access_boundary import (
    propagate_paywall,
    raise_for_api_entitlement,
    raise_for_paywall,
)
from ..quality.html_availability import (
    assess_plain_text_fulltext_availability,
    assess_structured_article_fulltext_availability,
)
from ..quality.html_signals import ELSEVIER_AVAILABILITY_OVERRIDES
from ..reason_codes import (
    ERROR,
    IDENTITY_MISMATCH,
    NO_ACCESS,
    NO_RESULT,
    NOT_CONFIGURED,
    NOT_SUPPORTED,
    OK,
    PDF_FALLBACK,
    RATE_LIMITED,
)
from ..runtime import RuntimeContext
from ..tracing import download_event, fulltext_event
from ..utils import (
    choose_public_landing_page_url,
    dedupe_authors,
    empty_asset_results,
    first_non_empty,
    normalize_text,
    sanitize_filename,
    strip_html_tags,
)
from ..xml_security import XmlParseFailure, parse_xml
from . import _elsevier_html, browser_workflow
from ._article_markdown_elsevier_document import build_article_structure
from ._article_markdown_xml import xml_local_name
from ._asset_retry import (
    AssetRetryPolicy,
    assets_for_network_retry,
    merge_asset_failures,
    merge_asset_retry_results,
)
from ._definitions import PROVIDER_DEFINITIONS
from ._elsevier_navigation import finalize_markdown as _finalize_elsevier_markdown
from ._elsevier_objects import (
    elsevier_asset_priority,
    extract_elsevier_object_references,
)
from ._elsevier_xml_rules import (
    classify_elsevier_asset_kind,
    infer_elsevier_asset_group_key,
)
from ._payloads import build_provider_payload
from ._pdf_common import (
    PdfFetchFailure,
    pdf_asset_output_dir,
    pdf_asset_profile_from_context,
    pdf_fetch_result_assets,
    pdf_fetch_result_from_response,
    pdf_fetch_result_warnings,
)
from ._registry import (
    BrowserAssetPolicy,
    BrowserPagePolicy,
    ProviderBundle,
    ProviderRenderPolicy,
)
from ._retry_categories import (
    DEFAULT_RETRYABLE_ASSET_ERROR_CATEGORIES,
    NETWORK_RETRYABLE_REASON_TOKENS,
)
from ._waterfall import (
    ProviderWaterfallState,
    ProviderWaterfallStep,
    run_provider_waterfall,
)
from .base import (
    ProviderArtifacts,
    ProviderClient,
    ProviderFailure,
    ProviderStatusResult,
    RawFulltextPayload,
    build_provider_status_check,
    map_request_failure,
    summarize_capability_status,
)
from .browser_runtime import BrowserHtmlReadiness, BrowserRuntimeFailure
from .browser_workflow.fetchers import BrowserDocumentFetcherOptions

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["elsevier"]

_ELSEVIER_RETRYABLE_BODY_ASSET_TYPES = frozenset({"image", "table_asset"})
_ELSEVIER_RETRYABLE_ASSET_ERROR_CATEGORIES = DEFAULT_RETRYABLE_ASSET_ERROR_CATEGORIES
_ELSEVIER_NON_RETRYABLE_ASSET_REASON_TOKENS = (
    "unsupported asset url scheme",
    "non-http",
    "non http",
    *ASSET_BLOCKING_REASON_TOKENS,
)
_ELSEVIER_RETRYABLE_ASSET_REASON_TOKENS = NETWORK_RETRYABLE_REASON_TOKENS
_ELSEVIER_PII_RETRYABLE_CODES = frozenset({ERROR, RATE_LIMITED, IDENTITY_MISMATCH})


def _raise_for_elsevier_api_entitlement(
    body, *, source_url, provider, headers=None, status=None
):
    try:
        raise_for_api_entitlement(
            body, source_url=source_url, provider=provider, headers=headers
        )
    except ProviderFailure as exc:
        raise ProviderFailure(
            NO_ACCESS,
            "Elsevier API route is not entitled to this article's full text.",
            diagnostics=FailureDiagnostics(
                http_status=status,
                details={"api_entitlement": dict(exc.diagnostics.details or {})},
            ),
        ) from exc


def first_xml_child_text(element: ET.Element, child_local_name: str) -> str | None:
    for child in list(element):
        if not isinstance(child.tag, str):
            continue
        if xml_local_name(child.tag) != child_local_name:
            continue
        text = (child.text or "").strip()
        if text:
            return text
    return None


def extract_elsevier_keywords(root: Mapping[str, Any]) -> list[str]:
    """Extract author keywords from an Elsevier abstract-retrieval response.

    The Elsevier Abstract API returns keywords under several possible shapes
    depending on the view; this helper walks the common ones defensively.
    """
    if not isinstance(root, Mapping):
        return []
    keywords: list[str] = []
    seen: set[str] = set()

    def add(value: Any) -> None:
        if isinstance(value, str):
            text = value.strip()
            if text and text not in seen:
                seen.add(text)
                keywords.append(text)
        elif isinstance(value, Mapping):
            add(value.get("$"))

    container = root.get("authkeywords")
    if isinstance(container, Mapping):
        items = container.get("author-keyword")
    elif isinstance(container, list):
        items = container
    else:
        items = None
    if isinstance(items, list):
        for item in items:
            add(item)
    elif items is not None:
        add(items)

    return keywords


def build_elsevier_object_url(attachment_eid: str) -> str:
    encoded_eid = urllib.parse.quote(attachment_eid.strip(), safe="")
    return f"https://api.elsevier.com/content/object/eid/{encoded_eid}?httpAccept=%2A%2F%2A"


def elsevier_pii_candidates_from_metadata(metadata: Mapping[str, Any]) -> list[str]:
    candidates: list[str] = []

    def add_pii(value: Any) -> None:
        if not isinstance(value, str):
            return
        pii = normalize_elsevier_pii(value)
        if pii and pii not in candidates:
            candidates.append(pii)

    def add_url(value: Any) -> None:
        if not isinstance(value, str):
            return
        pii = extract_elsevier_pii_from_url(value)
        if pii and pii not in candidates:
            candidates.append(pii)

    add_pii(metadata.get("pii"))
    identifiers = metadata.get("provider_identifiers")
    if isinstance(identifiers, Mapping):
        add_pii(identifiers.get("pii"))
    add_url(metadata.get("landing_page_url"))
    add_url(metadata.get("source_url"))
    for item in metadata.get("fulltext_links") or []:
        if isinstance(item, Mapping):
            add_url(item.get("url"))
            add_url(item.get("URL"))
        else:
            add_url(item)
    return candidates


def elsevier_xml_root_from_payload(
    xml_body: bytes,
    *,
    context: RuntimeContext | None = None,
    source_url: str | None = None,
) -> ET.Element | None:
    if context is None:
        try:
            return parse_xml(xml_body, source="Elsevier XML payload")
        except XmlParseFailure:
            return None

    key = context.build_parse_cache_key(
        provider="elsevier",
        role="xml_root",
        source=source_url,
        body=xml_body,
        parser="paper_fetch.xml_security",
    )

    def parse_root() -> ET.Element | None:
        try:
            return parse_xml(xml_body, source="Elsevier XML payload")
        except XmlParseFailure:
            return None

    # Reuse the parsed XML tree as read-only state; callers must not mutate it.
    return context.get_or_set_parse_cache(key, parse_root, copy_value=False)


def extract_elsevier_xml_identity(xml_body: bytes) -> dict[str, Any]:
    """Extract independent article identity only from Elsevier coredata."""

    root = elsevier_xml_root_from_payload(xml_body)
    if root is None:
        return {}
    coredata = next(
        (
            node
            for node in root.iter()
            if isinstance(node.tag, str) and xml_local_name(node.tag) == "coredata"
        ),
        None,
    )
    if coredata is None:
        return {}
    values: dict[str, str] = {}
    for child in list(coredata):
        if not isinstance(child.tag, str):
            continue
        local_name = xml_local_name(child.tag)
        if local_name in {"doi", "identifier", "title", "pii", "eid"}:
            text = normalize_text("".join(child.itertext()))
            if text and local_name not in values:
                values[local_name] = text
    response_doi = normalize_doi(values.get("doi")) or extract_doi(
        values.get("identifier")
    )
    title = normalize_text(values.get("title"))
    evidence = {
        key: value
        for key, value in {
            "doi": response_doi or None,
            "title": title or None,
            "pii": normalize_elsevier_pii(values.get("pii")) or None,
            "eid": values.get("eid") or None,
        }.items()
        if value
    }
    return {
        "response_doi": response_doi or None,
        "response_title": title or None,
        "identity_evidence": evidence,
    }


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
        existing = references_by_key.get(key)
        if existing is None or priority < existing[0]:
            references_by_key[key] = (priority, reference)

    for reference in extract_elsevier_object_references(root):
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
                "kind": elsevier_asset_result_kind(reference.get("asset_type")),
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


_PROVIDER_SPEC = _PROVIDER_DEFINITION.catalog


ELSEVIER_BROWSER_PROFILE = browser_workflow.make_browser_profile(
    "elsevier",
    catalog=_PROVIDER_SPEC,
    fallback_author_extractor=_elsevier_html.extract_authors,
    html_readiness=BrowserHtmlReadiness(wait_for_article_body=True),
    policy=browser_workflow.BrowserWorkflowPolicy(
        fast_html_attempt=False,
        preview_fallback=False,
        figure_page_discovery=False,
        html_readiness_budget_seconds=8.0,
        blocked_resource_types=(),
    ),
)


class ElsevierClient(browser_workflow.BrowserWorkflowClient):
    name = "elsevier"
    profile = ELSEVIER_BROWSER_PROFILE

    def __init__(self, transport: HttpTransport, env: Mapping[str, str]) -> None:
        super().__init__(transport, env)
        self.api_key = env.get("ELSEVIER_API_KEY", "").strip()
        self.user_agent = build_user_agent(env)

    def _base_headers(self, accept: str) -> dict[str, str]:
        if not self.api_key:
            raise ProviderFailure(
                NOT_CONFIGURED,
                "ELSEVIER_API_KEY is not configured.",
                missing_env=["ELSEVIER_API_KEY"],
            )
        headers = {
            "Accept": accept,
            "X-ELS-APIKey": self.api_key,
            "User-Agent": self.user_agent,
            "X-ELS-ReqId": str(uuid.uuid4()),
        }
        return headers

    def probe_status(self) -> ProviderStatusResult:
        check_status = OK if self.api_key else NOT_CONFIGURED
        message = (
            "Elsevier full-text API credentials are configured."
            if self.api_key
            else "ELSEVIER_API_KEY is required for Elsevier API routes; browser routes remain available."
        )
        missing_env = [] if self.api_key else ["ELSEVIER_API_KEY"]
        return summarize_capability_status(
            self.name,
            official_provider=self.official_provider,
            checks=[
                *self.browser_status_checks(),
                build_provider_status_check(
                    "fulltext_api",
                    check_status,
                    message,
                    missing_env=missing_env,
                ),
            ],
        )

    def browser_status_checks(self):
        from .browser_runtime import probe_runtime_status

        try:
            return list(probe_runtime_status(self.env, provider=self.name).checks)
        except ProviderFailure as exc:
            return [
                build_provider_status_check("browser_runtime", exc.code, exc.message)
            ]

    def extract_markdown(self, html_text, final_url, *, metadata):
        return _elsevier_html.extract_markdown(html_text, final_url, metadata=metadata)

    def html_candidates(self, doi, metadata):
        candidates = [
            f"https://www.sciencedirect.com/science/article/pii/{pii}"
            for pii in elsevier_pii_candidates_from_metadata(metadata)
        ]
        landing = str(metadata.get("landing_page_url") or "")
        if landing and urllib.parse.urlsplit(landing).hostname in {
            "sciencedirect.com",
            "www.sciencedirect.com",
            "linkinghub.elsevier.com",
        }:
            candidates.append(landing)
        if normalize_doi(doi):
            candidates.append(f"https://doi.org/{normalize_doi(doi)}")
        return list(dict.fromkeys(candidates))

    def pdf_candidates(self, doi, metadata):
        return [
            f"https://www.sciencedirect.com/science/article/pii/{pii}/pdfft?isDTMRedir=true&download=true"
            for pii in elsevier_pii_candidates_from_metadata(metadata)
        ]

    def _browser_asset_file_fetcher(self, context, **request):
        if not request["attempt_supplementary_assets"]:
            return None
        return self.deps._build_shared_browser_file_fetcher(
            browser_context_seed_getter=request["browser_context_seed_getter"],
            seed_urls_getter=request["seed_urls_getter"],
            browser_user_agent=request["browser_user_agent"],
            headless=request["headless"],
            runtime_context=context,
            use_runtime_shared_browser=True,
            thread_local=True,
            browser_options=BrowserDocumentFetcherOptions(
                runtime_config=request.get("browser_config"),
                file_fetch_mode="direct_then_click",
            ),
        )

    def _official_article_url(self, doi: str) -> str:
        return f"https://api.elsevier.com/content/article/doi/{urllib.parse.quote(doi, safe='')}"

    def _official_article_pii_url(self, pii: str) -> str:
        return f"https://api.elsevier.com/content/article/pii/{urllib.parse.quote(pii, safe='')}"

    def _official_abstract_url(self, doi: str) -> str:
        return f"https://api.elsevier.com/content/abstract/doi/{urllib.parse.quote(doi, safe='')}"

    def _official_abstract_pii_url(self, pii: str) -> str:
        return f"https://api.elsevier.com/content/abstract/pii/{urllib.parse.quote(pii, safe='')}"

    def _fetch_official_xml_payload_from_url(
        self,
        url: str,
        *,
        reason: str,
        trace_route: str,
    ) -> RawFulltextPayload:
        try:
            response = self.transport.request(
                "GET",
                url,
                headers=self._base_headers("text/xml"),
                query={"view": "FULL"},
                request_policy=provider_request_policy("elsevier", "xml_api"),
            )
        except RequestFailure as exc:
            _raise_for_elsevier_api_entitlement(
                exc.body,
                source_url=str(exc.url or url),
                provider=self.name,
                headers=exc.headers,
                status=exc.status_code,
            )
            raise map_request_failure(
                exc,
                no_result_status_codes=frozenset({404, 406, 415}),
                no_result_messages={
                    406: "Elsevier official XML representation is not available for this article.",
                    415: "Elsevier official XML representation is not available for this article.",
                },
            ) from exc

        _raise_for_elsevier_api_entitlement(
            response["body"],
            source_url=url,
            provider=self.name,
            headers=response.get("headers"),
            status=response.get("status"),
        )
        raise_for_paywall(response["body"], source_url=url, provider=self.name)
        content_type = str(
            (response.get("headers") or {}).get("content-type") or "text/xml"
        )
        if not is_xml_content_type(content_type):
            raise ProviderFailure(
                NO_RESULT,
                f"Elsevier official XML route returned unsupported content type: {content_type}",
            )
        body = bytes(response["body"])
        return build_provider_payload(
            provider="elsevier",
            route_kind="official",
            route_name="xml_api",
            source_url=response["url"],
            content_type=content_type,
            body=body,
            diagnostics=extract_elsevier_xml_identity(body),
            reason=reason,
            trace_events=[fulltext_event("elsevier", "ok", route=trace_route)],
            needs_local_copy=False,
        )

    def _fetch_official_xml_payload(self, doi: str) -> RawFulltextPayload:
        return self._fetch_official_xml_payload_from_url(
            self._official_article_url(doi),
            reason="Downloaded full text from the official Elsevier API.",
            trace_route="xml",
        )

    def _fetch_official_pii_xml_payload(self, pii: str) -> RawFulltextPayload:
        return self._fetch_official_xml_payload_from_url(
            self._official_article_pii_url(pii),
            reason="Downloaded full text from the official Elsevier API PII route.",
            trace_route="xml_pii",
        )

    def _fetch_official_pdf_payload(
        self,
        doi: str,
        *,
        asset_profile: AssetProfile = "none",
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        url = self._official_article_url(doi)
        effective_asset_profile = asset_profile or pdf_asset_profile_from_context(
            context
        )
        maximum_pdf_bytes = pdf_max_bytes()
        try:
            response = self.transport.request(
                "GET",
                url,
                headers=self._base_headers(PDF_MIME_TYPE),
                query={"view": "FULL"},
                request_policy=provider_request_policy(
                    "elsevier",
                    "pdf_api",
                    base=HttpRequestPolicy(
                        max_response_bytes=maximum_pdf_bytes,
                        max_compressed_response_bytes=maximum_pdf_bytes,
                    ),
                ),
            )
        except RequestFailure as exc:
            _raise_for_elsevier_api_entitlement(
                exc.body,
                source_url=str(exc.url or url),
                provider=self.name,
                headers=exc.headers,
                status=exc.status_code,
            )
            raise map_request_failure(
                exc,
                no_result_status_codes=frozenset({404, 406, 415}),
                no_result_messages={
                    406: "Elsevier official PDF representation is not available for this article.",
                    415: "Elsevier official PDF representation is not available for this article.",
                },
            ) from exc

        _raise_for_elsevier_api_entitlement(
            response["body"],
            source_url=url,
            provider=self.name,
            headers=response.get("headers"),
            status=response.get("status"),
        )
        access_status = header_value(response.get("headers"), "x-els-status", "")
        if "limited to first page" in access_status.casefold():
            raise ProviderFailure(
                NO_ACCESS,
                "Elsevier official PDF response is limited to the first page; full-text entitlement is required.",
            )

        final_url = str(response.get("url") or url)
        try:
            pdf_result = pdf_fetch_result_from_response(
                response,
                artifact_dir=None,
                asset_profile=effective_asset_profile,
                asset_output_dir=pdf_asset_output_dir(
                    context, asset_profile=effective_asset_profile, doi=doi
                ),
                source_url=url,
                final_url=final_url,
                not_pdf_message="Elsevier official PDF fallback did not return a PDF file.",
                allow_pdf_only=True,
                expected_identity={"doi": doi},
            )
        except PdfFetchFailure as exc:
            propagate_paywall(exc)
            message = (
                str(exc)
                if str(exc).strip()
                else "Elsevier official PDF fallback was not usable."
            )
            raise ProviderFailure(
                IDENTITY_MISMATCH if exc.kind == IDENTITY_MISMATCH else NO_RESULT,
                message,
                diagnostics=FailureDiagnostics(details=exc.details),
            ) from exc

        return build_provider_payload(
            provider="elsevier",
            route_kind=PDF_FALLBACK,
            route_name="pdf_api",
            source_url=pdf_result.final_url,
            content_type=PDF_MIME_TYPE,
            body=pdf_result.pdf_bytes,
            markdown_text=pdf_result.markdown_text,
            reason="Downloaded full text from the official Elsevier API PDF fallback.",
            suggested_filename=pdf_result.suggested_filename,
            extracted_assets=pdf_fetch_result_assets(pdf_result),
            warnings=pdf_fetch_result_warnings(pdf_result),
            trace_events=[
                fulltext_event("elsevier", "ok", route="pdf_api"),
                fulltext_event("elsevier", "ok", route=PDF_FALLBACK),
            ],
            needs_local_copy=True,
        )

    def _official_payload_is_usable(
        self,
        metadata: Mapping[str, Any],
        raw_payload: RawFulltextPayload,
        *,
        context: RuntimeContext | None = None,
    ) -> bool:
        context = self._runtime_context(context)
        article = self.to_article_model(metadata, raw_payload, context=context)
        title = normalize_text(
            str(
                metadata.get("title")
                or getattr(getattr(article, "metadata", None), "title", None)
                or ""
            )
        )
        if is_xml_content_type(raw_payload.content.content_type):
            diagnostics = assess_structured_article_fulltext_availability(
                article, title=title or None
            )
            if raw_payload.content is not None:
                diagnostics_payload = dict(raw_payload.content.diagnostics)
                diagnostics_payload["availability_diagnostics"] = diagnostics.to_dict()
                if not diagnostics.accepted and (
                    article.references
                    or any(s.source_selector and s.text for s in article.sections)
                ):
                    diagnostics_payload["retained_source_sections"] = True
                raw_payload.content = replace(
                    raw_payload.content, diagnostics=diagnostics_payload
                )
            return diagnostics.accepted
        if raw_payload.content.content_type.startswith(
            "text/"
        ) and not is_xml_content_type(raw_payload.content.content_type):
            try:
                markdown_text = raw_payload.content.body.decode(
                    "utf-8", errors="replace"
                )
            except Exception:
                return False
            diagnostics = assess_plain_text_fulltext_availability(
                markdown_text, metadata, title=title or None
            )
            if raw_payload.content is not None:
                diagnostics_payload = dict(raw_payload.content.diagnostics)
                diagnostics_payload["availability_diagnostics"] = diagnostics.to_dict()
                raw_payload.content = replace(
                    raw_payload.content, diagnostics=diagnostics_payload
                )
            return diagnostics.accepted
        if raw_payload.content is not None:
            diagnostics_payload = dict(raw_payload.content.diagnostics)
            diagnostics_payload["availability_diagnostics"] = (
                assess_structured_article_fulltext_availability(
                    article,
                    title=title or None,
                ).to_dict()
            )
            raw_payload.content = replace(
                raw_payload.content, diagnostics=diagnostics_payload
            )
        return False

    def fetch_metadata(self, query: Mapping[str, str | None]) -> ProviderMetadata:
        doi = normalize_doi(query.get("doi"))
        pii = normalize_elsevier_pii(query.get("pii"))
        if not doi and not pii:
            raise ProviderFailure(
                NOT_SUPPORTED,
                "Elsevier official metadata retrieval needs a DOI or PII in this implementation.",
            )

        url = (
            self._official_abstract_url(doi)
            if doi
            else self._official_abstract_pii_url(pii or "")
        )
        try:
            response = self.transport.request(
                "GET",
                url,
                headers=self._base_headers("application/json"),
                query={"view": "META_ABS"},
                request_policy=provider_request_policy("elsevier", "metadata_api"),
            )
        except RequestFailure as exc:
            _raise_for_elsevier_api_entitlement(
                exc.body,
                source_url=str(exc.url or url),
                provider=self.name,
                headers=exc.headers,
                status=exc.status_code,
            )
            raise map_request_failure(exc) from exc

        try:
            payload = decode_json_object_response(
                response,
                label="Elsevier abstract API",
                required_keys=("abstracts-retrieval-response",),
            )
            root = payload["abstracts-retrieval-response"]
            if not isinstance(root, Mapping):
                raise RequestFailure(
                    int(response.get("status_code") or 200),
                    "Elsevier abstract API response root must be an object.",
                    url=str(response.get("url") or ""),
                    error_category="response_schema_mismatch",
                )
            core = root.get("coredata")
            if not isinstance(core, Mapping):
                raise RequestFailure(
                    int(response.get("status_code") or 200),
                    "Elsevier abstract API response is missing coredata.",
                    url=str(response.get("url") or ""),
                    error_category="response_schema_mismatch",
                )
        except RequestFailure as exc:
            _raise_for_elsevier_api_entitlement(
                exc.body,
                source_url=str(exc.url or url),
                provider=self.name,
                headers=exc.headers,
                status=exc.status_code,
            )
            raise map_request_failure(exc) from exc
        metadata: ProviderMetadata = {
            "status": "ok",
            "provider": "elsevier",
            "official_provider": True,
            "source_url": response["url"],
            "doi": first_non_empty(core.get("prism:doi"), doi),
            "pii": first_non_empty(core.get("pii"), pii),
            "title": first_non_empty(core.get("dc:title"), core.get("title")),
            "journal_title": first_non_empty(
                core.get("prism:publicationName"), core.get("publicationName")
            ),
            "publisher": first_non_empty(core.get("dc:publisher"), "Elsevier"),
            "abstract": strip_html_tags(
                first_non_empty(
                    core.get("dc:description"),
                    root.get("item", {})
                    .get("bibrecord", {})
                    .get("head", {})
                    .get("abstracts"),
                )
            ),
            "publication_dates": publication_date(
                "unspecified",
                first_non_empty(
                    core.get("prism:coverDate"), core.get("prism:coverDisplayDate")
                ),
                "elsevier:prism:coverDate",
            ),
            "landing_page_url": choose_public_landing_page_url(
                core.get("link"), core.get("prism:url")
            ),
            "license_urls": [],
            "fulltext_links": [],
            "keywords": extract_elsevier_keywords(root),
        }
        if not metadata["title"]:
            raise ProviderFailure(
                NO_RESULT, "Elsevier metadata payload did not contain a title."
            )
        return metadata

    def download_related_assets(
        self,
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
                body_fetch_policy="browser_only",
                assets=_elsevier_html.extract_assets(
                    raw_payload.content.body.decode("utf-8", errors="replace"),
                    raw_payload.content.source_url,
                    asset_profile=asset_profile,
                ),
            )
        normalized_doi = normalize_doi(doi)
        if not normalized_doi or not is_xml_content_type(
            raw_payload.content.content_type
        ):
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

    def fetch_raw_fulltext(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        context = self._runtime_context(context)
        normalized_doi = normalize_doi(doi)
        if not normalized_doi:
            raise ProviderFailure(
                NOT_SUPPORTED, "Elsevier full-text retrieval requires a DOI."
            )
        pii_candidates = elsevier_pii_candidates_from_metadata(metadata)
        bootstrap = None
        retained_xml: RawFulltextPayload | None = None
        retained_html: RawFulltextPayload | None = None

        def run_html(_state):
            nonlocal bootstrap, retained_html
            bootstrap = self.deps.bootstrap_browser_workflow(
                self,
                normalized_doi,
                metadata,
                context=context,
                deps=self.deps,
                allow_runtime_failure=True,
            )
            retained_html = bootstrap.partial_html_payload
            if bootstrap.html_payload is not None:
                return bootstrap.html_payload
            if bootstrap.runtime_failure is not None:
                raise bootstrap.runtime_failure
            raise ProviderFailure(
                self._html_failure_code(bootstrap.html_failure_reason),
                bootstrap.html_failure_message
                or "Elsevier browser HTML was not usable.",
                diagnostics=FailureDiagnostics(
                    details=dict(bootstrap.html_failure_diagnostics or {})
                ),
            )

        def run_browser_pdf(_state):
            if bootstrap is None or bootstrap.runtime is None:
                raise ProviderFailure(
                    NOT_SUPPORTED, "Elsevier browser runtime was unavailable."
                )
            try:
                return self.deps.fetch_seeded_browser_pdf_payload(
                    provider=self.name,
                    doi=normalized_doi,
                    expected_title=metadata.get("title"),
                    runtime=bootstrap.runtime,
                    pdf_candidates=bootstrap.pdf_candidates,
                    html_candidates=bootstrap.html_candidates,
                    landing_page_url=bootstrap.landing_page_url,
                    user_agent=self.user_agent,
                    browser_context_seed=bootstrap.browser_context_seed,
                    html_failure_reason=bootstrap.html_failure_reason,
                    html_failure_message=bootstrap.html_failure_message,
                    html_failure_diagnostics=bootstrap.html_failure_diagnostics,
                    context=context,
                    deps=self.deps,
                )
            except BrowserRuntimeFailure as exc:
                raise ProviderFailure(
                    self._html_failure_code(exc.kind),
                    exc.message,
                    diagnostics=FailureDiagnostics(details=exc.details),
                ) from exc
            except PdfFetchFailure as exc:
                propagate_paywall(exc)
                raise ProviderFailure(
                    IDENTITY_MISMATCH if exc.kind == IDENTITY_MISMATCH else NO_RESULT,
                    exc.message,
                    diagnostics=FailureDiagnostics(details=exc.details),
                ) from exc

        def keep_partial_xml(payload):
            nonlocal retained_xml
            if retained_xml is None and payload.content.diagnostics.get(
                "retained_source_sections"
            ):
                retained_xml = payload

        def run_xml(_state: ProviderWaterfallState) -> RawFulltextPayload:
            xml_payload = self._fetch_official_xml_payload(normalized_doi)
            if self._official_payload_is_usable(metadata, xml_payload, context=context):
                return xml_payload
            keep_partial_xml(xml_payload)
            raise ProviderFailure(
                NO_RESULT,
                "Elsevier official XML response did not produce enough article body text.",
            )

        def xml_failure_warning(
            failure: ProviderFailure, _state: ProviderWaterfallState
        ) -> str:
            if (
                failure.message
                == "Elsevier official XML response did not produce enough article body text."
            ):
                return "Elsevier official XML response did not produce enough article body text; attempting browser HTML fallback."
            if pii_candidates and failure.code in _ELSEVIER_PII_RETRYABLE_CODES:
                return f"Elsevier official XML route was not usable ({failure.message}); attempting Elsevier PII XML fallback."
            return f"Elsevier official XML route was not usable ({failure.message}); attempting browser HTML fallback."

        def pii_xml_condition(state: ProviderWaterfallState) -> bool:
            xml_failure = state.failure("xml")
            return bool(
                pii_candidates
                and xml_failure is not None
                and xml_failure.code in _ELSEVIER_PII_RETRYABLE_CODES
            )

        def run_pii_xml(_state: ProviderWaterfallState) -> RawFulltextPayload:
            last_failure: ProviderFailure | None = None
            for pii in pii_candidates:
                try:
                    xml_payload = self._fetch_official_pii_xml_payload(pii)
                except ProviderFailure as exc:
                    propagate_paywall(exc)
                    last_failure = exc
                    continue
                if self._official_payload_is_usable(
                    metadata, xml_payload, context=context
                ):
                    return xml_payload
                keep_partial_xml(xml_payload)
                last_failure = ProviderFailure(
                    NO_RESULT,
                    "Elsevier official PII XML response did not produce enough article body text.",
                )
            if last_failure is not None:
                raise last_failure
            raise ProviderFailure(
                NO_RESULT,
                "Elsevier PII XML fallback did not have a usable PII candidate.",
            )

        steps = [
            ProviderWaterfallStep(
                label="xml",
                condition=lambda _state: bool(self.api_key),
                route_name="xml_api",
                run=run_xml,
                failure_event=fulltext_event("elsevier", "fail", route="xml"),
                failure_warning=xml_failure_warning,
                continue_codes=(
                    NO_RESULT,
                    NO_ACCESS,
                    ERROR,
                    RATE_LIMITED,
                    IDENTITY_MISMATCH,
                ),
            ),
            ProviderWaterfallStep(
                label="pii_xml",
                route_name="xml_api",
                run=run_pii_xml,
                condition=pii_xml_condition,
                failure_event=fulltext_event("elsevier", "fail", route="xml_pii"),
                success_events=(fulltext_event("elsevier", "ok", route="xml_pii"),),
                failure_warning=lambda failure, _state: (
                    f"Elsevier PII XML fallback was not usable ({failure.message}); attempting browser HTML fallback."
                ),
                continue_codes=(
                    NO_RESULT,
                    NO_ACCESS,
                    ERROR,
                    RATE_LIMITED,
                    IDENTITY_MISMATCH,
                ),
            ),
            ProviderWaterfallStep(
                label="html",
                route_name="browser_html",
                run=run_html,
                failure_event=fulltext_event("elsevier", "fail", route="html"),
                failure_warning=lambda failure, _state: (
                    f"Elsevier browser HTML was not usable ({failure.message}); attempting API PDF fallback."
                ),
            ),
            ProviderWaterfallStep(
                label="pdf",
                condition=lambda _state: bool(self.api_key),
                route_name="pdf_api",
                run=lambda _state: self._fetch_official_pdf_payload(
                    normalized_doi,
                    asset_profile=pdf_asset_profile_from_context(context),
                    context=context,
                ),
                failure_event=fulltext_event("elsevier", "fail", route="pdf_api"),
                success_events=(
                    fulltext_event("elsevier", "ok", route="pdf_api"),
                    fulltext_event("elsevier", "ok", route=PDF_FALLBACK),
                ),
                success_warning="Full text was extracted from the Elsevier API PDF fallback.",
                failure_warning=lambda failure, _state: (
                    f"Elsevier API PDF was not usable ({failure.message}); attempting browser PDF fallback."
                ),
            ),
            ProviderWaterfallStep(
                label="browser_pdf",
                route_name="browser_pdf",
                condition=lambda _state: (
                    bootstrap is not None
                    and bootstrap.runtime is not None
                    and bootstrap.runtime_failure is None
                ),
                run=run_browser_pdf,
                failure_event=fulltext_event("elsevier", "fail", route="browser_pdf"),
                success_events=(fulltext_event("elsevier", "ok", route="browser_pdf"),),
            ),
        ]
        steps.extend(
            [
                ProviderWaterfallStep(
                    label="retained_xml",
                    route_name="xml_api",
                    condition=lambda _: retained_xml is not None,
                    run=lambda _: cast(RawFulltextPayload, retained_xml),
                ),
                ProviderWaterfallStep(
                    label="retained_html",
                    route_name="browser_html",
                    condition=lambda _: retained_html is not None,
                    run=lambda _: cast(RawFulltextPayload, retained_html),
                ),
            ]
        )
        payload = run_provider_waterfall(
            steps,
            doi=normalized_doi,
            metadata=metadata,
            context=context,
            client=self,
        )
        if is_xml_content_type(
            payload.content.content_type
        ) and payload.content.diagnostics.get("availability_diagnostics", {}).get(
            "accepted"
        ):
            from ._elsevier_reference_completion import complete_reference_dois

            payload = complete_reference_dois(normalized_doi, payload, context)
        return payload

    def maybe_recover_fetch_result_payload(self, doi, metadata, prepared, **kwargs):
        raw = prepared.raw_payload
        if QUALITY_FLAG_RETAINED_SOURCE_SECTIONS in raw.content.diagnostics.get(
            "extraction", {}
        ).get("quality_flags", ()):
            # The waterfall already exhausted both PDF routes.
            prepared.provisional_article = self.to_article_model(
                metadata, raw, context=kwargs.get("context")
            )
            return prepared
        return super().maybe_recover_fetch_result_payload(
            doi, metadata, prepared, **kwargs
        )

    def to_article_model(
        self,
        metadata: Mapping[str, Any],
        raw_payload: RawFulltextPayload,
        *,
        downloaded_assets: list[Mapping[str, Any]] | None = None,
        asset_failures: list[Mapping[str, Any]] | None = None,
        context: RuntimeContext | None = None,
    ):
        context = self._runtime_context(context)
        if "html" in raw_payload.content.content_type.lower():
            from ._elsevier_html import extract_title

            html = raw_payload.content.body.decode("utf-8", errors="replace")
            title = extract_title(html)
            updates = {"title": title} if title else {}
            observed = normalize_doi(
                (raw_payload.content.diagnostics.get("extraction") or {}).get(
                    "page_doi"
                )
            )
            page_url = raw_payload.content.source_url
            if not observed:
                from ..extraction.html._metadata import parse_html_metadata

                observed = normalize_doi(parse_html_metadata(html, page_url).get("doi"))
            if (
                observed
                and urllib.parse.urlsplit(page_url).hostname
                in {"www.sciencedirect.com", "sciencedirect.com"}
                and extract_elsevier_pii_from_url(page_url)
            ):
                known = metadata.get("doi") or (
                    raw_payload.content.merged_metadata or {}
                ).get("doi")
                identity = validate_extracted_identity(
                    {"doi": known}, None, {"doi": observed}
                )
                if identity.mismatch:
                    raise ProviderFailure(
                        IDENTITY_MISMATCH,
                        identity.reason or "ScienceDirect DOI mismatch.",
                        diagnostics=FailureDiagnostics(
                            details={"identity": identity.to_dict()}
                        ),
                    )
                updates["doi"] = observed
            if updates:
                metadata = {**metadata, **updates}
                raw_payload = replace(
                    raw_payload,
                    content=replace(
                        raw_payload.content,
                        merged_metadata={
                            **(raw_payload.content.merged_metadata or metadata),
                            **updates,
                        },
                    ),
                )
            return super().to_article_model(
                metadata,
                raw_payload,
                downloaded_assets=downloaded_assets,
                asset_failures=asset_failures,
                context=context,
            )
        content = raw_payload.content
        route = normalize_text(
            content.route_kind if content is not None else ""
        ).lower()
        merged_metadata = (
            content.merged_metadata
            if content is not None
            else raw_payload.content.merged_metadata
        )
        article_metadata = (
            merged_metadata if isinstance(merged_metadata, Mapping) else metadata
        )
        doi = normalize_doi(article_metadata.get("doi") or metadata.get("doi"))
        warnings = list(raw_payload.warnings)
        trace = list(raw_payload.trace)

        if route == PDF_FALLBACK:
            markdown_text = str(
                (content.markdown_text if content is not None else "") or ""
            )
            if not markdown_text:
                warnings.append(
                    "Elsevier official PDF fallback did not produce usable Markdown."
                )
                return metadata_only_article(
                    source="elsevier_pdf",
                    metadata=article_metadata,
                    doi=doi or None,
                    warnings=warnings,
                    trace=[
                        *trace,
                        *[fulltext_event("elsevier", "fail", route="parse")],
                    ],
                )
            return article_from_markdown(
                source="elsevier_pdf",
                metadata=article_metadata,
                doi=doi or None,
                markdown_text=markdown_text,
                assets=list(content.extracted_assets if content is not None else []),
                warnings=warnings,
                trace=trace,
            )

        if is_xml_content_type(raw_payload.content.content_type):
            xml_root = elsevier_xml_root_from_payload(
                raw_payload.content.body,
                context=context,
                source_url=raw_payload.content.source_url,
            )
            pseudo_assets = (
                downloaded_assets
                if downloaded_assets
                else extract_elsevier_asset_references(
                    raw_payload.content.body,
                    context=context,
                    source_url=raw_payload.content.source_url,
                    xml_root=xml_root,
                )
            )
            xml_path = Path(
                f"{sanitize_filename(doi or str(metadata.get('title') or 'article'))}.xml"
            )
            structure = build_article_structure(
                provider="elsevier",
                metadata=metadata,
                xml_body=raw_payload.content.body,
                xml_path=xml_path,
                assets=[dict(item) for item in pseudo_assets],
                xml_root=xml_root,
            )
            if structure is not None:
                completion = (
                    content.diagnostics.get("reference_doi_completion", {})
                    if content is not None
                    else {}
                )
                for match in completion.get("matches", []):
                    index = match["index"]
                    if 0 <= index < len(structure.references):
                        reference = structure.references[index]
                        if not reference.doi:
                            reference.doi = match["doi"]
                            from ._elsevier_xml_rules import (
                                complete_elsevier_reference_doi,
                            )

                            reference.raw = complete_elsevier_reference_doi(
                                reference.raw, match["doi"]
                            )
                xml_article_metadata = dict(article_metadata)
                xml_article_metadata["title"] = structure.title
                xml_article_metadata["keywords"] = list(
                    dict.fromkeys(
                        [
                            *(article_metadata.get("keywords") or []),
                            *structure.keywords,
                        ]
                    )
                )
                if structure.authors:
                    existing_authors = [
                        normalize_text(str(item))
                        for item in (article_metadata.get("authors") or [])
                        if normalize_text(str(item))
                    ]
                    xml_article_metadata["authors"] = dedupe_authors(
                        [*structure.authors, *existing_authors]
                    )
                return article_from_structure(
                    source="elsevier_xml",
                    metadata=xml_article_metadata,
                    doi=doi or None,
                    abstract_lines=structure.abstract_lines,
                    abstract_sections=structure.abstract_sections,
                    body_lines=structure.body_lines,
                    body_sections=structure.body_sections,
                    quality_flags=[QUALITY_FLAG_RETAINED_SOURCE_SECTIONS]
                    if content.diagnostics.get("retained_source_sections")
                    else [],
                    figure_entries=structure.figure_entries,
                    table_entries=structure.table_entries,
                    supplement_entries=structure.supplement_entries,
                    conversion_notes=structure.conversion_notes,
                    references=structure.references,
                    semantic_losses=structure.semantic_losses,
                    warnings=warnings,
                    trace=trace,
                    inline_figure_keys=sorted(structure.used_figure_keys),
                    inline_table_keys=sorted(structure.used_table_keys),
                )
        if raw_payload.content.content_type.startswith("text/"):
            try:
                text = raw_payload.content.body.decode("utf-8", errors="replace")
            except Exception:
                text = ""
            if text.strip():
                warnings.append(
                    "Official full text was not available in XML format; returned plain text instead."
                )
            return article_from_markdown(
                source="elsevier_xml",
                metadata=article_metadata,
                doi=doi or None,
                markdown_text=text,
                warnings=warnings,
                trace=trace,
            )
        warnings.append(
            "Official full text was not convertible to AI-friendly Markdown."
        )
        return metadata_only_article(
            source="elsevier_xml",
            metadata=article_metadata,
            doi=doi or None,
            warnings=warnings,
            trace=trace,
        )

    def describe_artifacts(
        self,
        raw_payload: RawFulltextPayload,
        *,
        downloaded_assets: list[Mapping[str, Any]] | None = None,
        asset_failures: list[Mapping[str, Any]] | None = None,
    ) -> ProviderArtifacts:
        artifacts = ProviderClient.describe_artifacts(
            self,
            raw_payload,
            downloaded_assets=downloaded_assets,
            asset_failures=asset_failures,
        )
        content = raw_payload.content
        route = normalize_text(
            content.route_kind if content is not None else ""
        ).lower()
        if route != PDF_FALLBACK:
            return artifacts
        pdf_assets = list(content.extracted_assets if content is not None else [])
        return ProviderArtifacts(
            assets=[*list(artifacts.assets), *pdf_assets],
            asset_failures=list(artifacts.asset_failures),
            allow_related_assets=False,
            text_only=not pdf_assets,
            skip_trace=[download_event("elsevier_assets_skipped_text_only")]
            if not pdf_assets
            else [],
        )


PROVIDER_BUNDLE = ProviderBundle(
    browser_asset_policy=BrowserAssetPolicy(
        click_supplements=True, target_match_kinds=("*",)
    ),
    browser_page_policy=BrowserPagePolicy(
        document_hosts=("sciencedirect.com", "www.sciencedirect.com"),
        document_matches=_elsevier_html.main_document_matches,
    ),
    render_policy=ProviderRenderPolicy(finalize_markdown=_finalize_elsevier_markdown),
    client_factory=ElsevierClient,
    catalog=_PROVIDER_SPEC,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        availability=AvailabilityPolicy(
            name="elsevier",
            overrides=ELSEVIER_AVAILABILITY_OVERRIDES,
            paywall_gate_selectors=".access-options, #access-options, .accessbar, .purchase-options, .preview",
            paywall_gate_pattern=r"purchase (?:pdf|full text|access)|get access|access through your (?:institution|organization)",
            paywall_body_selector="#body",
            paywall_paragraph_selector="p, .para, div[id^='para'], div[id^='spara']",
        ),
    ),
    sources=_PROVIDER_DEFINITION.sources,
)

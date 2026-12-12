"""Elsevier API."""

from __future__ import annotations

import urllib.parse
from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from ..elsevier_identifiers import normalize_elsevier_pii
from ..failure import FailureDiagnostics
from ..http import (
    PDF_MIME_TYPE,
    HttpRequestPolicy,
    RequestFailure,
    decode_json_object_response,
    is_xml_content_type,
    provider_request_policy,
)
from ..http.headers import header_value
from ..metadata.types import ProviderMetadata
from ..models import (
    AssetProfile,
)
from ..pdf_limits import pdf_max_bytes
from ..publication_dates import publication_date
from ..publisher_identity import normalize_doi
from ..quality.access_boundary import (
    propagate_paywall,
    raise_for_api_entitlement,
    raise_for_paywall,
)
from ..quality.html_availability import (
    assess_plain_text_fulltext_availability,
    assess_structured_article_fulltext_availability,
)
from ..reason_codes import (
    IDENTITY_MISMATCH,
    NO_ACCESS,
    NO_RESULT,
    NOT_SUPPORTED,
    PDF_FALLBACK,
)
from ..runtime import RuntimeContext
from ..tracing import fulltext_event
from ..utils import (
    choose_public_landing_page_url,
    first_non_empty,
    normalize_text,
    strip_html_tags,
)
from ._elsevier_xml import extract_elsevier_keywords, extract_elsevier_xml_identity
from ._payloads import build_provider_payload
from ._pdf_common import (
    PdfFetchFailure,
    pdf_asset_output_dir,
    pdf_asset_profile_from_context,
    pdf_fetch_result_assets,
    pdf_fetch_result_from_response,
    pdf_fetch_result_warnings,
)
from .base import (
    ProviderFailure,
    RawFulltextPayload,
    map_request_failure,
)

if TYPE_CHECKING:
    from .elsevier import ElsevierClient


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


def _official_article_url(self: ElsevierClient, doi: str) -> str:
    return f"https://api.elsevier.com/content/article/doi/{urllib.parse.quote(doi, safe='')}"


def _official_article_pii_url(self: ElsevierClient, pii: str) -> str:
    return f"https://api.elsevier.com/content/article/pii/{urllib.parse.quote(pii, safe='')}"


def _official_abstract_url(self: ElsevierClient, doi: str) -> str:
    return f"https://api.elsevier.com/content/abstract/doi/{urllib.parse.quote(doi, safe='')}"


def _official_abstract_pii_url(self: ElsevierClient, pii: str) -> str:
    return f"https://api.elsevier.com/content/abstract/pii/{urllib.parse.quote(pii, safe='')}"


def _fetch_official_xml_payload_from_url(
    self: ElsevierClient,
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


def _fetch_official_xml_payload(self: ElsevierClient, doi: str) -> RawFulltextPayload:
    return self._fetch_official_xml_payload_from_url(
        self._official_article_url(doi),
        reason="Downloaded full text from the official Elsevier API.",
        trace_route="xml",
    )


def _fetch_official_pii_xml_payload(
    self: ElsevierClient, pii: str
) -> RawFulltextPayload:
    return self._fetch_official_xml_payload_from_url(
        self._official_article_pii_url(pii),
        reason="Downloaded full text from the official Elsevier API PII route.",
        trace_route="xml_pii",
    )


def _fetch_official_pdf_payload(
    self: ElsevierClient,
    doi: str,
    *,
    asset_profile: AssetProfile = "none",
    context: RuntimeContext | None = None,
) -> RawFulltextPayload:
    url = self._official_article_url(doi)
    effective_asset_profile = asset_profile or pdf_asset_profile_from_context(context)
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
    self: ElsevierClient,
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
    if raw_payload.content.content_type.startswith("text/") and not is_xml_content_type(
        raw_payload.content.content_type
    ):
        try:
            markdown_text = raw_payload.content.body.decode("utf-8", errors="replace")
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


def fetch_metadata(
    self: ElsevierClient, query: Mapping[str, str | None]
) -> ProviderMetadata:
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

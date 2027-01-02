"""Copernicus Publications XML-first provider client."""

from __future__ import annotations

import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup, Tag

from ..asset_budget import AssetBudget, current_asset_budget
from ..config import build_publisher_user_agent, resolve_asset_download_concurrency
from ..extraction.attachment_ledger import AttachmentEntry, jats_attachments
from ..extraction.html._metadata import merge_html_metadata
from ..extraction.html.assets import (
    FIGURE_KIND,
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    download_assets,
    split_body_and_supplementary_assets,
)
from ..extraction.html.landing import (
    LandingHtmlFetchResult,
    LandingRedirectLimitExceeded,
    fetch_landing_html,
)
from ..failure import FailureDiagnostics
from ..http import (
    DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
    PDF_MIME_TYPE,
    HttpRequestPolicy,
    HttpTransport,
    RequestFailure,
)
from ..http.body import FULLTEXT_MAX_RESPONSE_BYTES
from ..http.headers import header_value
from ..http.transport import request_timeout_limit
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..models.schema import AssetProfile
from ..provider_catalog import (
    compile_route_execution_policy_for_kind,
    provider_domains,
    provider_landing_path_templates,
    provider_pdf_path_templates,
    provider_xml_path_templates,
)
from ..publisher_identity import normalize_doi
from ..quality.access_boundary import propagate_paywall
from ..reason_codes import (
    ERROR,
    NO_RESULT,
    NOT_SUPPORTED,
    PDF_FALLBACK,
    XML_MALFORMED,
)
from ..runtime import RuntimeContext
from ..source_snapshot import SourceInputs
from ..tracing import (
    TraceEvent,
    fulltext_event,
    trace_event,
)
from ..utils import (
    choose_public_landing_page_url,
    combine_asset_results,
    empty_asset_results,
    extend_unique,
    normalize_text,
    strip_html_tags,
)
from ..xml_security import XmlParseFailure, parse_xml
from ._article_markdown_common import (
    first_child,
    first_descendant,
    xml_local_name,
)
from ._article_markdown_copernicus import (
    CopernicusExtraction,
    mixed_citation_label,
    natbib_label,
    parse_copernicus_xml,
)
from ._definitions import PROVIDER_DEFINITIONS
from ._errors import direct_route_status
from ._payloads import (
    article_from_provider_payload,
    build_provider_payload,
    pdf_fallback_artifacts,
)
from ._pdf_common import (
    PdfFetchFailure,
    default_pdf_headers,
    pdf_asset_output_dir,
    pdf_asset_profile_from_context,
    pdf_fetch_result_assets,
    pdf_fetch_result_timings,
    pdf_fetch_result_warnings,
)
from ._pdf_http import fetch_pdf_over_http
from ._pdf_request import PdfRequestContext
from ._registry import ProviderBundle
from ._waterfall import (
    DEFAULT_WATERFALL_CONTINUE_CODES,
    ProviderWaterfallState,
    WaterfallStep,
    run_provider_waterfall,
)
from .base import (
    ProviderClient,
    ProviderContent,
    ProviderFailure,
    ProviderStatusResult,
    RawFulltextPayload,
    combine_provider_failures,
    map_request_failure,
)

_FULLTEXT_BUDGET_SECONDS = DEFAULT_FULLTEXT_TIMEOUT_SECONDS

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["copernicus"]

MIN_BODY_CHARS = 500
COPERNICUS_XML_DOI_PATTERN = re.compile(
    r"^10\.5194/(?P<journal>[a-z0-9]+)-(?P<volume>\d+)-(?P<page>.+)-(?P<year>\d{4})$",
    flags=re.IGNORECASE,
)


@dataclass(frozen=True)
class CopernicusLandingAttempt:
    normalized_doi: str
    landing_url: str
    response_url: str
    html_text: str
    response: Mapping[str, Any]
    merged_metadata: dict[str, Any]
    xml_candidates: list[str]
    pdf_candidates: list[str]
    warnings: list[str] | None = None
    events: list[TraceEvent] | None = None


def _transport_failure(exc: RequestFailure) -> ProviderFailure:
    failure = map_request_failure(exc)
    if exc.status_code is None and exc.retryable is None:
        return failure.with_updates(retryable=None)
    return failure


def _failure_event(
    route: str, failure: ProviderFailure, *, attempt: int | None = None
) -> TraceEvent:
    facts = failure.diagnostics
    return trace_event(
        "fulltext",
        f"copernicus_{route}",
        "fail",
        code=failure.code if route == "xml" else None,
        provider="copernicus",
        route=route,
        attempt=attempt,
        http_status=facts.http_status,
        error_category=facts.error_category,
        retryable=facts.retryable,
        retry_after_seconds=failure.retry_after_seconds,
    )


def _candidate_urls(doi: str, *, templates: tuple[str, ...]) -> list[str]:
    match = COPERNICUS_XML_DOI_PATTERN.match(normalize_doi(doi))
    if not match:
        return []
    normalized_doi = normalize_doi(doi)
    journal = match.group("journal").lower()
    fields = {
        "doi": normalized_doi,
        "journal": journal,
        "volume": match.group("volume"),
        "page": match.group("page"),
        "year": match.group("year"),
        "suffix": normalized_doi.split("/", 1)[1],
    }
    urls: list[str] = []
    for host in provider_domains("copernicus"):
        candidate_host = (
            f"{journal}.{host}" if host == "copernicus.org" else host.format(**fields)
        )
        for template in templates:
            url = f"https://{candidate_host}{template.format(**fields)}"
            if url not in urls:
                urls.append(url)
    return urls


def _first_candidate_url(doi: str, *, templates: tuple[str, ...]) -> str:
    candidates = _candidate_urls(doi, templates=templates)
    return candidates[0] if candidates else ""


def _attachment_role(link: Tag, source_url: str) -> tuple[str, str] | None:
    """The article download list also carries the paper, XML and citation files."""
    if not link.css.match(".widget ul.additional_info > li > a.triangle[href]"):
        return None
    page = urllib.parse.urlsplit(source_url)
    target = urllib.parse.urlsplit(urllib.parse.urljoin(source_url, str(link["href"])))
    directory, _, filename = target.path.rpartition("/")
    if target.netloc != page.netloc or directory != page.path.rstrip("/"):
        return None
    match = re.fullmatch(r"(.+)-supplement\.(?:pdf|zip)", filename)
    if match and page._replace(query="", fragment="").geturl() in _candidate_urls(
        "10.5194/" + match[1], templates=provider_landing_path_templates("copernicus")
    ):
        return "attachment", "copernicus.supplement"
    return None


def _download_row(link: Tag) -> str:
    row = link.find_parent("li")
    assert row is not None
    return normalize_text(row.get_text(" ", strip=True))


def _attachment_alias(link: Tag, absolute: str, _rule: str) -> tuple[str, bool] | None:
    box = link.find_parent(
        id=["oldMobileDownloadBox", "downloadBoxOneColumn", "leftColumnExtras"]
    )
    if not box:
        return None
    key = absolute + "\n" + _download_row(link)
    return key, box["id"] != "leftColumnExtras"


def _material_fields(entry: AttachmentEntry, asset: dict[str, Any]) -> None:
    assert isinstance(entry.control, Tag)
    text = _download_row(entry.control)
    asset["caption"] = text.removeprefix(asset["heading"]).strip()


def _raw_meta_urls(metadata: Mapping[str, Any], key: str, base_url: str) -> list[str]:
    raw_meta = metadata.get("raw_meta")
    if not isinstance(raw_meta, Mapping):
        return []
    values = raw_meta.get(key) or raw_meta.get(key.lower()) or []
    if isinstance(values, str):
        values = [values]
    return [
        urllib.parse.urljoin(base_url, normalized)
        for normalized in [normalize_text(str(item or "")) for item in values]
        if normalized
    ]


def _discover_link_urls(html_text: str, base_url: str, *, suffix: str) -> list[str]:
    soup = BeautifulSoup(html_text, "html.parser")
    urls: list[str] = []
    for node in soup.select("a[href], link[href], meta[content]"):
        if not isinstance(node, Tag):
            continue
        value = normalize_text(str(node.get("href") or node.get("content") or ""))
        if not value:
            continue
        path = urllib.parse.urlparse(value).path.lower()
        if path.endswith(suffix):
            urls.append(urllib.parse.urljoin(base_url, value))
    deduped: list[str] = []
    extend_unique(deduped, urls)
    return deduped


class CopernicusClient(ProviderClient):
    name = "copernicus"

    def replay_source(self, bundle, context):
        if bundle.info["representation"] != "xml":
            return super().replay_source(bundle, context)
        info = bundle.info
        doi, url, mime = info["doi"], info["source_url"], info["content_type"]
        parameters = info["parameters"]
        body = bundle.primary
        assert body is not None
        from ..extraction.html._metadata import merge_html_metadata, parse_html_metadata
        from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS

        metadata = dict(bundle.metadata)
        landing_url = parameters["landing_url"]
        if landing := bundle.resources.get("landing.html"):
            metadata = dict(
                merge_html_metadata(
                    metadata, parse_html_metadata(landing.decode(), landing_url)
                )
            )
        metadata.setdefault("doi", doi)
        metadata.setdefault("landing_page_url", landing_url)
        payload, rejection = self._extract_xml_payload(
            doi,
            metadata,
            body,
            url,
            mime,
            landing_html=landing.decode() if landing else None,
        )
        if landing is not None:
            assert payload.content.source_inputs is not None
            payload.content.source_inputs.add_resource(
                "landing.html", landing, landing_url, "html"
            )
        if rejection:
            payload.content.diagnostics["extraction"]["quality_flags"] = [
                QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
            ]
        return payload

    def download_materials(
        self, doi, metadata, raw, assets, output_dir, result, context
    ):
        from .supplementary import download_material_files

        return download_material_files(self, doi, assets, output_dir, context)

    def supplementary_landing_url(self, doi, metadata):
        return self._resolve_landing_url(doi, metadata)

    landing_max_redirects = 4

    def __init__(self, transport: HttpTransport, env: Mapping[str, str]) -> None:
        self.transport = transport
        self.env = dict(env)
        self.user_agent = build_publisher_user_agent(env)

    def probe_status(self) -> ProviderStatusResult:
        return direct_route_status(
            self.name,
            official_provider=self.official_provider,
            check_name="xml_route",
            mode="direct_xml",
            message="Copernicus direct NLM/JATS XML route is available without provider credentials.",
            pdf_message="Copernicus PDF fallback is available when XML is not usable; body/all asset requests can save exported PDF images when artifacts are enabled.",
        )

    def _html_headers(self) -> dict[str, str]:
        return {
            "Accept": "text/html,application/xhtml+xml",
            "User-Agent": self.user_agent,
        }

    def _xml_headers(self, *, referer: str | None = None) -> dict[str, str]:
        headers = {
            "Accept": "application/xml,text/xml,*/*;q=0.5",
            "User-Agent": self.user_agent,
        }
        if referer:
            headers["Referer"] = referer
        return headers

    def _pdf_headers(self, *, referer: str | None = None) -> dict[str, str]:
        return default_pdf_headers(self.user_agent, referer=referer)

    def _resolve_landing_url(self, doi: str, metadata: Mapping[str, Any]) -> str:
        normalized_doi = normalize_doi(doi)
        doi_url = f"https://doi.org/{urllib.parse.quote(normalized_doi, safe='/')}"
        return (
            choose_public_landing_page_url(
                metadata.get("landing_page_url"),
                _first_candidate_url(
                    normalized_doi,
                    templates=provider_landing_path_templates("copernicus"),
                ),
                doi_url,
            )
            or doi_url
        )

    def _fetch_landing(self, landing_url: str) -> LandingHtmlFetchResult:
        try:
            return fetch_landing_html(
                landing_url,
                transport=self.transport,
                headers=self._html_headers(),
                timeout=DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
                max_redirects=self.landing_max_redirects,
                raise_on_redirect_limit=True,
                retry_on_transient=True,
            )
        except LandingRedirectLimitExceeded as exc:
            raise ProviderFailure(
                ERROR,
                f"Copernicus landing retrieval exceeded {self.landing_max_redirects} redirects.",
            ) from exc
        except RequestFailure as exc:
            raise _transport_failure(exc) from exc

    def _doi_derived_landing_attempt(
        self,
        normalized_doi: str,
        metadata: Mapping[str, Any],
        *,
        landing_url: str,
        landing_failure: ProviderFailure,
    ) -> CopernicusLandingAttempt:
        response_url = (
            _first_candidate_url(
                normalized_doi,
                templates=provider_landing_path_templates("copernicus"),
            )
            or landing_url
        )
        merged_metadata = dict(metadata)
        if not merged_metadata.get("doi"):
            merged_metadata["doi"] = normalized_doi
        if not merged_metadata.get("landing_page_url"):
            merged_metadata["landing_page_url"] = response_url
        warning = (
            f"Copernicus landing page was not usable ({landing_failure.message}); "
            "continuing with DOI-derived XML/PDF candidates."
        )
        return CopernicusLandingAttempt(
            normalized_doi=normalized_doi,
            landing_url=landing_url,
            response_url=response_url,
            html_text="",
            response={},
            merged_metadata=merged_metadata,
            xml_candidates=_candidate_urls(
                normalized_doi,
                templates=provider_xml_path_templates("copernicus"),
            ),
            pdf_candidates=_candidate_urls(
                normalized_doi,
                templates=provider_pdf_path_templates("copernicus"),
            ),
            warnings=[warning, *landing_failure.warnings],
            events=[
                _failure_event("landing", landing_failure),
                *landing_failure.trace,
            ],
        )

    def _prepare_landing_attempt(
        self, doi: str, metadata: Mapping[str, Any]
    ) -> CopernicusLandingAttempt:
        normalized_doi = normalize_doi(doi)
        if not normalized_doi:
            raise ProviderFailure(
                NOT_SUPPORTED, "Copernicus full-text retrieval requires a DOI."
            )
        landing_url = self._resolve_landing_url(normalized_doi, metadata)
        try:
            landing = self._fetch_landing(landing_url)
        except ProviderFailure as exc:
            propagate_paywall(exc)
            return self._doi_derived_landing_attempt(
                normalized_doi,
                metadata,
                landing_url=landing_url,
                landing_failure=exc,
            )
        merged_metadata = merge_html_metadata(dict(metadata), landing.metadata)
        if not merged_metadata.get("doi"):
            merged_metadata["doi"] = normalized_doi
        if not merged_metadata.get("landing_page_url"):
            merged_metadata["landing_page_url"] = landing.final_url
        xml_candidates: list[str] = []
        extend_unique(
            xml_candidates,
            _raw_meta_urls(merged_metadata, "citation_xml_url", landing.final_url),
        )
        extend_unique(
            xml_candidates,
            _discover_link_urls(landing.html_text, landing.final_url, suffix=".xml"),
        )
        extend_unique(
            xml_candidates,
            _candidate_urls(
                normalized_doi,
                templates=provider_xml_path_templates("copernicus"),
            ),
        )
        pdf_candidates: list[str] = []
        extend_unique(
            pdf_candidates,
            _raw_meta_urls(merged_metadata, "citation_pdf_url", landing.final_url),
        )
        extend_unique(
            pdf_candidates,
            _discover_link_urls(landing.html_text, landing.final_url, suffix=".pdf"),
        )
        extend_unique(
            pdf_candidates,
            _candidate_urls(
                normalized_doi,
                templates=provider_pdf_path_templates("copernicus"),
            ),
        )
        return CopernicusLandingAttempt(
            normalized_doi=normalized_doi,
            landing_url=landing_url,
            response_url=landing.final_url,
            html_text=landing.html_text,
            response=landing.response,
            merged_metadata=dict(merged_metadata),
            xml_candidates=xml_candidates,
            pdf_candidates=pdf_candidates,
            warnings=[],
            events=[],
        )

    def _fetch_xml_response(self, url: str, *, referer: str) -> tuple[bytes, str, str]:
        try:
            response = self.transport.request(
                "GET",
                url,
                request_policy=HttpRequestPolicy(
                    max_response_bytes=FULLTEXT_MAX_RESPONSE_BYTES
                ),
                headers=self._xml_headers(referer=referer),
                timeout=DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
                retry_on_transient=True,
            )
        except RequestFailure as exc:
            raise _transport_failure(exc) from exc
        body = bytes(response.get("body") or b"")
        response_url = urllib.parse.urljoin(
            url, normalize_text(str(response.get("url") or "")) or url
        )
        content_type = header_value(
            response.get("headers"), "content-type", "application/xml"
        )
        return body, response_url, content_type

    def _validate_xml_extraction(
        self,
        extraction: CopernicusExtraction | None,
        xml_root: ET.Element,
    ) -> CopernicusExtraction:
        root = xml_root
        if xml_local_name(root.tag) != "article":
            raise ProviderFailure(
                NO_RESULT, "Copernicus XML payload root is not a JATS article."
            )
        if extraction is None:
            raise ProviderFailure(
                NO_RESULT,
                "Copernicus XML payload is not parseable NLM/JATS article XML.",
            )
        article_meta = first_descendant(first_child(root, "front"), "article-meta")
        body = first_child(root, "body")
        abstract_text = normalize_text(str(extraction.metadata.get("abstract") or ""))
        if (
            article_meta is None
            or body is None
            or not (extraction.body_section_count or extraction.body_paragraph_count)
        ):
            raise ProviderFailure(
                NO_RESULT,
                "Copernicus XML payload is missing article metadata or body sections.",
            )
        if not abstract_text:
            raise ProviderFailure(
                NO_RESULT, "Copernicus XML payload did not expose a non-empty abstract."
            )
        if extraction.body_paragraph_count == 0:
            raise ProviderFailure(
                NO_RESULT, "Copernicus XML payload did not expose body paragraphs."
            )
        if extraction.body_char_count < MIN_BODY_CHARS:
            raise ProviderFailure(
                NO_RESULT, "Copernicus XML payload did not expose enough body text."
            )
        return extraction

    def fetch_image_source(self, doi, metadata, *, context):
        attempt = self._prepare_landing_attempt(doi, metadata)
        return self._fetch_xml_payload(attempt, [])

    def _fetch_xml_payload(
        self, attempt: CopernicusLandingAttempt, partial: list[RawFulltextPayload]
    ) -> RawFulltextPayload:
        if not attempt.xml_candidates:
            raise ProviderFailure(
                NO_RESULT,
                "Copernicus landing page did not expose an XML candidate.",
                warnings=list(attempt.warnings or []),
                trace=list(attempt.events or []),
            )
        failures: list[tuple[str, ProviderFailure]] = []
        for candidate in attempt.xml_candidates:
            try:
                body, response_url, content_type = self._fetch_xml_response(
                    candidate, referer=attempt.response_url
                )
                inputs = SourceInputs(parameters={"landing_url": attempt.response_url})
                payload, rejection = self._extract_xml_payload(
                    attempt.normalized_doi,
                    attempt.merged_metadata,
                    body,
                    response_url,
                    content_type,
                    inputs,
                    landing_html=attempt.html_text,
                )
                if attempt.html_text:
                    assert payload.content.source_inputs is not None
                    payload.content.source_inputs.add_resource(
                        "landing.html",
                        attempt.html_text.encode(),
                        attempt.response_url,
                        "html",
                    )
                payload.warnings.extend(attempt.warnings or [])
                if rejection and partial:
                    raise rejection
                if rejection:
                    payload.content.diagnostics["extraction"]["quality_flags"] = [
                        QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
                    ]
                    partial.append(payload)
                    raise rejection
                return payload
            except ProviderFailure as exc:
                propagate_paywall(exc)
                failures.append((candidate, exc))
                continue
        if failures:
            combined = combine_provider_failures(
                [(label, failure) for label, failure in failures]
            )
            raise combined.with_updates(
                message="Copernicus XML route was not usable. " + combined.message,
                provider=self.name,
                route="xml",
                stage="fulltext",
                warnings=[*list(attempt.warnings or []), *combined.warnings],
                trace=[
                    *list(attempt.events or []),
                    *combined.trace,
                    *(
                        _failure_event("xml", failure, attempt=i)
                        for i, (_, failure) in enumerate(failures, 1)
                    ),
                ],
            )
        raise ProviderFailure(NO_RESULT, "Copernicus XML route did not run.")

    def _extract_xml_payload(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        body: bytes,
        response_url: str,
        content_type: str,
        inputs: SourceInputs | None = None,
        *,
        landing_html: str | None = None,
    ) -> tuple[RawFulltextPayload, ProviderFailure | None]:
        try:
            xml_root = parse_xml(
                body,
                source="Copernicus XML payload",
                retain_instructions=True,
                allow_external_doctype=True,
            )
        except XmlParseFailure as exc:
            raise ProviderFailure(
                exc.code, "Copernicus XML payload could not be parsed."
            ) from exc
        extraction = parse_copernicus_xml(
            body,
            source_url=response_url,
            base_metadata=metadata,
            xml_root=xml_root,
            landing_html=landing_html,
        )
        rejection = None
        try:
            extraction = self._validate_xml_extraction(extraction, xml_root)
        except ProviderFailure as exc:
            if extraction is None:
                raise
            identity = extraction.metadata.get("identity_evidence") or {}
            if normalize_doi(identity.get("doi")) != doi:
                raise
            if not (
                extraction.abstract_sections
                or extraction.body_sections
                or extraction.references
            ):
                raise
            rejection = exc
        payload = build_provider_payload(
            provider=self.name,
            route_kind="xml",
            route_name="xml",
            source_url=response_url,
            content_type=content_type,
            body=body,
            body_sections=extraction.body_sections,
            merged_metadata=extraction.metadata,
            diagnostics={
                "extraction": {
                    "abstract_sections": extraction.abstract_sections,
                    "references": extraction.references,
                    "references_count": len(extraction.references),
                    "assets_count": len(extraction.assets),
                    "semantic_losses": asdict(extraction.semantic_losses),
                }
            },
            reason=(
                "Retained partial Copernicus NLM/JATS XML."
                if rejection
                else "Downloaded full text from Copernicus NLM/JATS XML."
            ),
            extracted_assets=extraction.assets,
            source_inputs=replace(inputs, sources=extraction.sources)
            if inputs
            else SourceInputs(sources=extraction.sources),
        )
        return payload, rejection

    def _fetch_pdf_payload(
        self,
        attempt: CopernicusLandingAttempt,
        *,
        warnings: list[str],
        deadline: float,
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        if not attempt.pdf_candidates:
            raise ProviderFailure(
                NO_RESULT, "Copernicus landing page did not expose a PDF candidate."
            )
        effective_asset_profile = pdf_asset_profile_from_context(context)
        try:
            pdf_result = fetch_pdf_over_http(
                self.transport,
                attempt.pdf_candidates,
                headers=self._pdf_headers(referer=attempt.response_url),
                asset_profile=effective_asset_profile,
                asset_output_dir=pdf_asset_output_dir(
                    context,
                    asset_profile=effective_asset_profile,
                    doi=attempt.normalized_doi,
                ),
                allow_pdf_only=True,
                request=PdfRequestContext.for_http(
                    "copernicus",
                    runtime=context,
                    expected_identity={
                        "doi": attempt.normalized_doi,
                        "title": strip_html_tags(attempt.merged_metadata.get("title")),
                    },
                    deadline_monotonic=deadline,
                ),
            )
        except PdfFetchFailure as exc:
            propagate_paywall(exc)
            facts = FailureDiagnostics(
                provider=self.name,
                stage="fulltext",
                route="direct_pdf",
                http_status=exc.details.get("status"),
                error_category=exc.details.get("error_category"),
                retryable=exc.details.get("retryable"),
            )
            raise ProviderFailure(
                NO_RESULT,
                exc.message,
                diagnostics=facts,
                retry_after_seconds=exc.details.get("retry_after_seconds"),
                trace=[
                    trace_event(
                        "fulltext",
                        "copernicus_pdf_transport",
                        "fail",
                        code=details.get("code", exc.kind),
                        message=exc.message if details is exc.details else None,
                        provider=self.name,
                        route="direct_pdf",
                        attempt=i,
                        http_status=details.get("status"),
                        error_category=details.get("error_category"),
                        retryable=details.get("retryable"),
                        retry_after_seconds=details.get("retry_after_seconds"),
                        duration_ms=details.get("download_ms"),
                    )
                    for i, details in enumerate(
                        [*exc.details.get("candidate_transfers", []), exc.details], 1
                    )
                ],
            ) from exc
        final_url = urllib.parse.urljoin(
            pdf_result.source_url or attempt.response_url, pdf_result.final_url
        )
        return build_provider_payload(
            provider=self.name,
            route_kind=PDF_FALLBACK,
            route_name="direct_pdf",
            source_url=final_url,
            content_type=PDF_MIME_TYPE,
            body=pdf_result.pdf_source,
            markdown_text=pdf_result.markdown_text,
            merged_metadata=attempt.merged_metadata,
            diagnostics={
                PDF_FALLBACK: {
                    "candidates": list(attempt.pdf_candidates),
                    **pdf_fetch_result_timings(pdf_result),
                }
            },
            reason="Downloaded full text from Copernicus PDF fallback after XML was not usable.",
            extracted_assets=pdf_fetch_result_assets(pdf_result),
            warnings=[
                *warnings,
                *pdf_fetch_result_warnings(pdf_result),
                "Full text was extracted from Copernicus PDF fallback after the XML route was not usable.",
            ],
            needs_local_copy=True,
        )

    def fetch_raw_fulltext(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        context = self._runtime_context(context)
        deadline = time.monotonic() + _FULLTEXT_BUDGET_SECONDS
        if context.deadline_monotonic is not None:
            deadline = min(deadline, context.deadline_monotonic)
        upstream_limit = request_timeout_limit.get()

        def remaining() -> float:
            available = deadline - time.monotonic()
            return min(available, upstream_limit()) if upstream_limit else available

        landing_context: dict[str, Any] = {"attempt": None}

        def landing_attempt() -> CopernicusLandingAttempt:
            attempt = landing_context.get("attempt")
            if isinstance(attempt, CopernicusLandingAttempt):
                return attempt
            attempt = self._prepare_landing_attempt(doi, metadata)
            landing_context["attempt"] = attempt
            return attempt

        partial_xml: list[RawFulltextPayload] = []

        def run_xml(_state: ProviderWaterfallState) -> RawFulltextPayload:
            attempt = landing_attempt()
            for marker in attempt.events or []:
                if marker not in _state.initial_events:
                    _state.initial_events.append(marker)
            return self._fetch_xml_payload(attempt, partial_xml)

        def run_pdf(state: ProviderWaterfallState) -> RawFulltextPayload:
            attempt = landing_attempt()
            for marker in attempt.events or []:
                if marker not in state.initial_events:
                    state.initial_events.append(marker)
            return self._fetch_pdf_payload(
                attempt,
                warnings=[],
                deadline=deadline,
                context=context,
            )

        steps = [
            WaterfallStep(
                label="xml",
                route_name="xml",
                run=run_xml,
                failure_event=fulltext_event(self.name, "fail", route="xml"),
                success_events=(fulltext_event(self.name, "ok", route="xml"),),
                continue_codes=(*DEFAULT_WATERFALL_CONTINUE_CODES, XML_MALFORMED),
                failure_warning=lambda failure, _state: (
                    f"Copernicus XML route was not usable ({failure.message}); attempting PDF fallback."
                ),
            ),
            WaterfallStep(
                label="pdf",
                route_name="direct_pdf",
                run=run_pdf,
                failure_event=fulltext_event(self.name, "fail", route="pdf"),
                success_events=(fulltext_event(self.name, "ok", route=PDF_FALLBACK),),
                continue_codes=DEFAULT_WATERFALL_CONTINUE_CODES,
                failure_warning=lambda failure, _state: (
                    f"Copernicus PDF fallback was not usable ({failure.message})."
                ),
            ),
            WaterfallStep(
                label="retained_xml",
                route_name="xml",
                condition=lambda _state: bool(partial_xml),
                run=lambda _state: partial_xml[0],
            ),
        ]
        token = request_timeout_limit.set(remaining)
        try:
            return run_provider_waterfall(steps)
        finally:
            request_timeout_limit.reset(token)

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
        if output_dir is None or asset_profile == "none":
            return empty_asset_results()
        content = raw_payload.content
        route = normalize_text(content.route_kind).lower()
        if route == PDF_FALLBACK:
            return empty_asset_results()
        body_assets, supplementary_assets = split_body_and_supplementary_assets(
            content.extracted_assets, asset_profile=asset_profile
        )
        if not body_assets and not supplementary_assets:
            return empty_asset_results()
        downloadable_body_assets = [
            item
            for item in body_assets
            if normalize_text(
                str(
                    item.get("url")
                    or item.get("full_size_url")
                    or item.get("download_url")
                    or item.get("original_url")
                    or item.get("link")
                    or ""
                )
            )
        ]
        merged_metadata = content.merged_metadata
        article_id = (
            normalize_doi(str((merged_metadata or {}).get("doi") or doi or ""))
            or normalize_doi(doi)
            or normalize_text(str(metadata.get("title") or ""))
            or content.source_url
        )
        concurrency = resolve_asset_download_concurrency(context.env)
        route_cap = compile_route_execution_policy_for_kind(
            self.name, "assets"
        ).concurrency
        budget = (
            context.asset_budget
            or current_asset_budget()
            or AssetBudget(route_concurrency_cap=route_cap)
        )
        concurrency = budget.effective_concurrency(
            concurrency, route_concurrency_cap=route_cap
        )

        def run_supplementary(workers):
            if not supplementary_assets:
                return empty_asset_results()
            return download_assets(
                SUPPLEMENTARY_KIND,
                self.transport,
                article_id=article_id,
                assets=supplementary_assets,
                output_dir=output_dir,
                user_agent=self.user_agent,
                asset_profile=asset_profile,
                options=AssetDownloadOptions(
                    headers=self._html_headers(),
                    asset_download_concurrency=workers,
                    asset_budget=budget,
                    provider_name=self.name,
                    runtime_context=context,
                ),
            )

        def run_body(workers, *, during_workers=None):
            if not downloadable_body_assets:
                return empty_asset_results()
            return download_assets(
                FIGURE_KIND,
                self.transport,
                article_id=article_id,
                assets=downloadable_body_assets,
                output_dir=output_dir,
                user_agent=self.user_agent,
                asset_profile=asset_profile,
                options=AssetDownloadOptions(
                    headers=self._html_headers(),
                    asset_download_concurrency=workers,
                    asset_budget=budget,
                    during_direct_workers=during_workers,
                    provider_name=self.name,
                    runtime_context=context,
                ),
            )

        if downloadable_body_assets and supplementary_assets and concurrency > 1:
            with ThreadPoolExecutor(max_workers=1) as executor:
                supplements: Future[dict[str, list[dict[str, Any]]]] | None = None

                def start_supplementary() -> None:
                    nonlocal supplements
                    supplements = executor.submit(
                        copy_context().run, run_supplementary, 1
                    )

                body_result = run_body(
                    concurrency - 1, during_workers=start_supplementary
                )
                supplementary_result = (
                    supplements.result()
                    if supplements is not None
                    else run_supplementary(concurrency)
                )
        else:
            body_result = run_body(concurrency)
            supplementary_result = run_supplementary(concurrency)
        return combine_asset_results(body_result, supplementary_result)

    def to_article_model(
        self,
        metadata: Mapping[str, Any],
        raw_payload: RawFulltextPayload,
        *,
        downloaded_assets: list[Mapping[str, Any]] | None = None,
        asset_failures: list[Mapping[str, Any]] | None = None,
        context: RuntimeContext | None = None,
    ):
        route = normalize_text(raw_payload.content.route_kind).lower()
        return article_from_provider_payload(
            metadata,
            raw_payload,
            source="copernicus_pdf" if route == PDF_FALLBACK else "copernicus_xml",
            provider_label="Copernicus",
            empty_warning="Copernicus XML retrieval did not produce usable Markdown."
            if route == "xml"
            else "Copernicus retrieval did not produce usable Markdown.",
            downloaded_assets=downloaded_assets,
            asset_failures=asset_failures,
            asset_profile=context.download_profile if context else None,
        )

    describe_artifacts = pdf_fallback_artifacts


__all__ = ["CopernicusClient", "ProviderContent", "RawFulltextPayload"]


def _pdf_failure_details(failure: RequestFailure | PdfFetchFailure) -> dict[str, Any]:
    if isinstance(failure, RequestFailure):
        return {
            key: value
            for key, value in (
                ("retryable", failure.retryable),
                ("retry_after_seconds", failure.retry_after_seconds),
            )
            if value is not None
        }
    return {
        "code": failure.kind,
        **{
            key: failure.details[key]
            for key in ("status", "error_category", "retryable", "retry_after_seconds")
            if key in failure.details
        },
    }


def _publication_year(item: ET.Element, label: str) -> str | None:
    """Use natbib's printed label or the final publication slot after a comma."""
    if printed := natbib_label(label):
        return printed[1][:4]
    end = (item[-1].tail if len(item) else item.text) or ""
    match = re.search(
        r",\s+(?:(?:January|February|March|April|May|June|July|August|"
        r"September|October|November|December)\s+)?(\d{4})[a-z]?\.{0,2}\s*$",
        end,
    )
    return match[1] if match else None


PROVIDER_BUNDLE = ProviderBundle(
    snapshot_parameters=("landing_url",),
    attachment_role=_attachment_role,
    attachment_alias=_attachment_alias,
    material_fields=_material_fields,
    xml_attachments=jats_attachments,
    jats_publication_year=_publication_year,
    jats_mixed_citation_label=mixed_citation_label,
    pdf_failure_details=_pdf_failure_details,
    client_factory=CopernicusClient,
    catalog=_PROVIDER_DEFINITION.catalog,
)

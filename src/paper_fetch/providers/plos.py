"""PLOS public JATS XML provider client."""

from __future__ import annotations

import re
import threading
import urllib.parse
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from ..config import build_publisher_user_agent, resolve_asset_download_concurrency
from ..extraction.html.assets import (
    FIGURE_KIND,
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    download_assets,
    filter_assets_for_profile,
    merge_extracted_and_downloaded_assets,
    split_body_and_supplementary_assets,
)
from ..extraction.html.availability_policy import AvailabilityPolicy
from ..extraction.html.provider_rules import ProviderFrontMatterRules, ProviderHtmlRules
from ..failure import FailureDiagnostics
from ..http import (
    PDF_MIME_TYPE,
    HttpRequestPolicy,
    HttpTransport,
    RequestFailure,
    redact_url_for_cache,
)
from ..http.headers import header_value
from ..http.provider_policy import provider_request_policy
from ..journal_routes import provider_journal_mapping
from ..models import (
    AssetProfile,
    SourceKind,
    article_from_markdown,
    metadata_only_article,
)
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..provider_catalog import (
    provider_body_text_thresholds,
    provider_pdf_path_templates,
    provider_xml_path_templates,
)
from ..publisher_identity import normalize_doi
from ..quality.access_boundary import propagate_paywall
from ..reason_codes import NO_RESULT, OK, PDF_FALLBACK
from ..runtime import RuntimeContext
from ..tracing import download_event, fulltext_event
from ..utils import empty_asset_results, normalize_text
from ..xml_security import XmlParseFailure, parse_xml
from ._article_markdown_common import XLINK_HREF, iter_descendants, xml_local_name
from ._article_markdown_jats import (
    JatsExtraction,
    assess_jats_body_availability,
    parse_jats_xml,
)
from ._definitions import PROVIDER_DEFINITIONS
from ._payloads import build_provider_payload
from ._pdf_common import (
    default_pdf_headers,
    pdf_asset_output_dir,
    pdf_asset_profile_from_context,
    pdf_fetch_result_assets,
    pdf_fetch_result_warnings,
)
from ._pdf_fallback import PdfFallbackStrategy, PdfFetchFailure, fetch_pdf_over_http
from ._registry import ProviderBundle, ProviderRenderPolicy
from .base import (
    ProviderArtifacts,
    ProviderClient,
    ProviderFailure,
    ProviderStatusResult,
    RawFulltextPayload,
    build_provider_status_check,
    combine_provider_failures,
    map_request_failure,
    summarize_capability_status,
)

_PROVIDER_DEFINITION = PROVIDER_DEFINITIONS["plos"]

PLOS_JOURNAL_PATHS = provider_journal_mapping("plos", "journal_paths")
PLOS_DOI_JOURNAL_PATTERN = re.compile(
    r"^10\.1371/journal\.(?P<code>[a-z0-9]+)\.", flags=re.IGNORECASE
)
PLOS_HOST = "https://journals.plos.org"
PLOS_REDIRECT_STATUSES = {301, 302, 303, 307, 308}
PLOS_MAX_REDIRECTS = 4
PLOS_JOURNAL_PATH_PATTERN = re.compile(r"^[a-z0-9-]+$")


def _plos_journal_path(doi_or_asset_id: str) -> str:
    normalized = normalize_doi(doi_or_asset_id)
    match = PLOS_DOI_JOURNAL_PATTERN.match(normalized)
    if not match:
        raise ProviderFailure(
            NO_RESULT,
            f"PLOS DOI is not in a supported journal.* form: {doi_or_asset_id}",
        )
    code = match.group("code").lower()
    journal_path = PLOS_JOURNAL_PATHS.get(code)
    if not journal_path:
        raise ProviderFailure(
            NO_RESULT, f"PLOS journal code is not supported yet: {code}"
        )
    return journal_path


def _candidate_url(
    doi: str,
    *,
    templates: tuple[str, ...],
    journal_path: str | None = None,
) -> str:
    normalized_doi = normalize_doi(doi)
    resolved_journal_path = journal_path or _plos_journal_path(normalized_doi)
    template = templates[0]
    return (
        f"{PLOS_HOST}"
        f"{template.format(doi=normalized_doi, journal_path=resolved_journal_path)}"
    )


def _plos_journal_path_from_url(value: str | None) -> str | None:
    parsed = urllib.parse.urlsplit(normalize_text(value))
    host = normalize_text(parsed.hostname or "").lower()
    if host != "journals.plos.org":
        return None
    parts = [
        urllib.parse.unquote(part).strip().lower()
        for part in parsed.path.split("/")
        if part.strip()
    ]
    if len(parts) < 2 or parts[1] != "article":
        return None
    journal_path = parts[0]
    if not PLOS_JOURNAL_PATH_PATTERN.fullmatch(journal_path):
        return None
    return journal_path


def _metadata_plos_urls(metadata: Mapping[str, Any]) -> list[str]:
    values: list[str] = []
    for key in ("landing_page_url", "source_url", "url"):
        value = normalize_text(str(metadata.get(key) or ""))
        if value:
            values.append(value)
    for item in metadata.get("fulltext_links") or ():
        if isinstance(item, Mapping):
            value = normalize_text(str(item.get("url") or ""))
            if value:
                values.append(value)
    return list(dict.fromkeys(values))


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


def _doi_asset_id(value: str) -> str:
    normalized = normalize_text(value)
    if normalized.startswith("info:doi/"):
        return normalize_text(normalized.removeprefix("info:doi/"))
    if normalized.startswith(("https://", "http://")):
        identifiers = urllib.parse.parse_qs(
            urllib.parse.urlparse(normalized).query
        ).get("id")
        if identifiers and identifiers[0].startswith("10.1371/journal."):
            return identifiers[0]
    if "10.1371/journal." in normalized:
        return normalized[normalized.find("10.1371/journal.") :]
    return ""


def _plos_figure_image_url(asset_id: str) -> str:
    journal_path = _plos_journal_path(asset_id)
    return f"{PLOS_HOST}/{journal_path}/article/figure/image?size=large&id={asset_id}"


def _plos_formula_image_url(asset_id: str) -> str:
    if not re.search(r"\.ex?\d+\Z", asset_id, re.IGNORECASE):
        return f"https://doi.org/{asset_id}"
    journal_path = _plos_journal_path(asset_id)
    return f"{PLOS_HOST}/{journal_path}/article/file?id={asset_id}&type=thumbnail"


def _normalize_plos_asset_links(assets, doi):
    """Retain both the exact JATS identity and official remote obligation."""
    for asset in assets:
        if asset.get("kind") not in {"figure", "formula", "table"}:
            continue
        asset_id = next(
            (
                identifier
                for key in ("original_url", "url", "link")
                if (identifier := _doi_asset_id(str(asset.get(key) or "")))
                and identifier.startswith(doi + ".")
            ),
            "",
        )
        if not asset_id:
            continue
        asset["original_url"] = "info:doi/" + asset_id
        asset["url"] = (
            _plos_formula_image_url(asset_id)
            if _is_plos_formula_asset(asset, asset_id)
            else _plos_figure_image_url(asset_id)
        )
        asset["link"] = asset["url"]
        if not asset.get("source_url"):
            asset["source_url"] = asset["url"]


def _rewrite_plos_asset_links(markdown_text, assets, doi):
    """Bind by paper DOI and object ID; shared endpoint names are not identities."""
    from ..markdown.images import render_markdown_image
    from ..models.markdown import replace_markdown_images

    identities = {}
    for asset in assets:
        asset_id = _doi_asset_id(asset.original_url or "")
        if doi and asset_id.startswith(doi + "."):
            identities[asset_id] = asset

    def bind(image):
        asset = identities.get(_doi_asset_id(image.url))
        if asset is None:
            return image.text
        destination = asset.path or (
            _plos_formula_image_url(_doi_asset_id(image.url))
            if asset.kind == "formula"
            else _plos_figure_image_url(_doi_asset_id(image.url))
        )
        return render_markdown_image(asset.kind, image.alt, destination)

    return replace_markdown_images(markdown_text, bind)


def parse_plos_xml(
    body: bytes,
    *,
    source_url: str,
    base_metadata: Mapping[str, Any] | None = None,
) -> JatsExtraction | None:
    """Bind JATS graphic identifiers and retain source-ordered PLOS sections."""
    try:
        root = parse_xml(body, source="PLOS JATS XML", allow_external_doctype=True)
    except XmlParseFailure:
        return None
    doi = next(
        (
            normalize_doi(node.text or "")
            for node in iter_descendants(root, "article-id")
            if node.get("pub-id-type") == "doi"
        ),
        "",
    )
    journal = _plos_journal_path_from_url(source_url)
    if not journal and (match := PLOS_DOI_JOURNAL_PATTERN.match(doi)):
        journal = PLOS_JOURNAL_PATHS.get(match.group("code"))
    ref_ids = {ref.get("id") for ref in iter_descendants(root, "ref") if ref.get("id")}
    for owner in root.iter():
        owner_tag = xml_local_name(owner.tag)
        if owner_tag not in {"inline-formula", "disp-formula", "fig", "table-wrap"}:
            continue
        if owner_tag in {"fig", "table-wrap"}:
            for xref in iter_descendants(owner, "xref"):
                rid = xref.get("rid")
                if (
                    xref.get("ref-type") == "bibr"
                    and rid in ref_ids
                    and doi
                    and journal
                ):
                    xref.tag = "ext-link"
                    xref.set(
                        XLINK_HREF,
                        f"{PLOS_HOST}/{journal}/article?id={doi}#{rid}",
                    )
        for graphic in owner.iter():
            if xml_local_name(graphic.tag) not in {"graphic", "inline-graphic"}:
                continue
            key = XLINK_HREF if graphic.get(XLINK_HREF) else "href"
            href = graphic.get(key, "")
            if not href.startswith("info:doi/"):
                continue
            asset_id = _doi_asset_id(href)
            if owner_tag in {"inline-formula", "disp-formula"}:
                if doi and asset_id.startswith(doi + ".") and asset_id != doi + ".":
                    graphic.set(key, _plos_formula_image_url(asset_id))
                elif owner_tag == "inline-formula":
                    # Only this article's equation IDs resolve on the formula route.
                    graphic.attrib.pop(key, None)
            elif doi and re.fullmatch(
                re.escape(doi) + r"\.[gt]\d+", asset_id, re.IGNORECASE
            ):
                graphic.set(key, _plos_figure_image_url(asset_id))
    for ref in iter_descendants(root, "ref"):
        # Mixed citations put names directly under mixed-citation, whereas
        # element citations usually wrap them in person-group.
        for group in ref.iter():
            children = list(group)
            for index, name in enumerate(children):
                if xml_local_name(name.tag) != "name":
                    continue
                # Element-citation names have semantic boundaries even when
                # the XML contains no whitespace between its child nodes.
                text = " ".join(
                    normalize_text("".join(part.itertext())) for part in name
                ).strip()
                if text:
                    tail = name.tail
                    name.clear()
                    name.text = text
                    name.tail = tail
                if (
                    index + 1 < len(children)
                    and xml_local_name(children[index + 1].tag) == "name"
                    and not normalize_text(name.tail)
                ):
                    name.tail = ", "
    # Older PLOS XML leaves the enclosing section untyped. An attachment-only
    # section has a role regardless of its translated/display heading.
    for section in iter_descendants(root, "sec"):
        if not section.get("sec-type") and {
            xml_local_name(node.tag) for node in section
        } - {"label", "title"} == {"supplementary-material"}:
            section.set("sec-type", "supplementary-material")
    return parse_jats_xml(
        body,
        source_url=source_url,
        base_metadata=base_metadata,
        xml_root=root,
    )


def _plos_supplementary_file_url(asset_id: str) -> str:
    journal_path = _plos_journal_path(asset_id)
    return f"{PLOS_HOST}/{journal_path}/article/file?type=supplementary&id={asset_id}"


def _is_plos_formula_asset(asset: Mapping[str, Any], asset_id: str) -> bool:
    kind = normalize_text(
        str(asset.get("kind") or asset.get("asset_type") or "")
    ).lower()
    return kind == "formula" or bool(
        re.search(r"\.e\d+\Z", normalize_text(asset_id), flags=re.IGNORECASE)
    )


def _plos_figure_candidates(
    _transport, *, asset, user_agent, figure_page_fetcher=None
) -> list[str]:
    del _transport, user_agent, figure_page_fetcher
    candidates: list[str] = []
    for key in ("url", "full_size_url", "download_url", "original_url", "link"):
        value = normalize_text(str(asset.get(key) or ""))
        asset_id = _doi_asset_id(value)
        if asset_id:
            candidates.append(
                _plos_formula_image_url(asset_id)
                if _is_plos_formula_asset(asset, asset_id)
                else _plos_figure_image_url(asset_id)
            )
        elif value.startswith("http://") or value.startswith("https://"):
            candidates.append(value)
    return list(dict.fromkeys(candidates))


def _fetch_plos_redirected_response(
    transport: HttpTransport,
    candidate_url: str,
    *,
    headers: Mapping[str, str],
    route_name: str = "xml",
) -> dict[str, Any] | None:
    request_policy = provider_request_policy(
        "plos",
        route_name,
        base=HttpRequestPolicy(follow_redirects=False),
    )
    current_url = candidate_url
    visited_urls: set[str] = set()
    for _ in range(PLOS_MAX_REDIRECTS + 1):
        parsed = urllib.parse.urlsplit(current_url)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            return None
        if current_url in visited_urls:
            return None
        visited_urls.add(current_url)
        response = transport.request(
            "GET",
            current_url,
            headers=headers,
            request_policy=request_policy,
        )
        status_code = int(response.get("status_code") or 200)
        if status_code not in PLOS_REDIRECT_STATUSES:
            final_response = dict(response)
            response_url = (
                normalize_text(str(response.get("url") or current_url)) or current_url
            )
            final_response["url"] = redact_url_for_cache(
                urllib.parse.urljoin(current_url, response_url)
            )
            return final_response
        response_headers = (
            response.get("headers")
            if isinstance(response.get("headers"), Mapping)
            else {}
        )
        location = normalize_text(header_value(response_headers, "location"))
        if not location:
            return None
        current_url = urllib.parse.urljoin(current_url, location)
    return None


def _normalize_plos_supplementary_assets(
    assets: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    normalized_assets: list[dict[str, Any]] = []
    for item in assets:
        asset = dict(item)
        for key in ("url", "download_url", "original_url", "link"):
            asset_id = _doi_asset_id(str(asset.get(key) or ""))
            if not asset_id:
                continue
            url = _plos_supplementary_file_url(asset_id)
            asset["link"] = url
            asset["original_url"] = url
            asset["download_url"] = url
            break
        normalized_assets.append(asset)
    return normalized_assets


class PlosClient(ProviderClient):
    name = "plos"

    def __init__(self, transport: HttpTransport, env: Mapping[str, str]) -> None:
        self.transport = transport
        self.env = dict(env)
        self.user_agent = build_publisher_user_agent(env)
        self._discovered_journal_paths: dict[str, str] = {}
        self._journal_path_lock = threading.RLock()

    def probe_status(self) -> ProviderStatusResult:
        return summarize_capability_status(
            self.name,
            official_provider=self.official_provider,
            checks=[
                build_provider_status_check(
                    "xml_route",
                    OK,
                    "PLOS public JATS XML route is available without provider credentials.",
                    details={"mode": "direct_http_xml"},
                ),
                build_provider_status_check(
                    PDF_FALLBACK,
                    OK,
                    "PLOS printable PDF fallback is available when XML is not usable; body/all asset requests can save exported PDF images when artifacts are enabled.",
                    details={"mode": "direct_http_pdf"},
                ),
            ],
        )

    def _xml_headers(self) -> dict[str, str]:
        return {
            "Accept": "application/xml,text/xml,application/xhtml+xml;q=0.9,*/*;q=0.8",
            "User-Agent": self.user_agent,
        }

    def _asset_headers(self) -> dict[str, str]:
        return {"User-Agent": self.user_agent}

    def _resolve_journal_path(
        self,
        doi: str,
        metadata: Mapping[str, Any],
    ) -> tuple[str, str]:
        normalized_doi = normalize_doi(doi)
        match = PLOS_DOI_JOURNAL_PATTERN.match(normalized_doi)
        if not match:
            raise ProviderFailure(
                NO_RESULT,
                f"PLOS DOI is not in a supported journal.* form: {doi}",
            )
        code = match.group("code").lower()
        configured = PLOS_JOURNAL_PATHS.get(code)
        if configured:
            return configured, "versioned_mapping"
        with self._journal_path_lock:
            discovered = self._discovered_journal_paths.get(normalized_doi)
        if discovered:
            return discovered, "request_cache"

        for value in _metadata_plos_urls(metadata):
            discovered = _plos_journal_path_from_url(value)
            if discovered:
                break
        discovery_reason = "metadata_landing"
        if not discovered:
            resolver_url = (
                f"https://doi.org/{urllib.parse.quote(normalized_doi, safe='/')}"
            )
            try:
                response = self.transport.request(
                    "GET",
                    resolver_url,
                    headers={
                        "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
                        "User-Agent": self.user_agent,
                    },
                    request_policy=provider_request_policy(
                        "plos",
                        "xml",
                        base=HttpRequestPolicy(max_redirects=PLOS_MAX_REDIRECTS),
                    ),
                )
            except RequestFailure as exc:
                raise map_request_failure(exc) from exc
            status_code = int(response.get("status_code") or 200)
            final_url = normalize_text(str(response.get("url") or ""))
            discovered = (
                _plos_journal_path_from_url(final_url) if status_code < 400 else None
            )
            discovery_reason = "doi_resolver"
        if not discovered:
            raise ProviderFailure(
                NO_RESULT,
                (
                    f"PLOS journal code is not configured and canonical landing "
                    f"discovery did not identify a safe journal route: {code}"
                ),
            )
        with self._journal_path_lock:
            self._discovered_journal_paths[normalized_doi] = discovered
        return discovered, discovery_reason

    def _fetch_xml_payload(
        self, doi: str, metadata: Mapping[str, Any]
    ) -> RawFulltextPayload:
        journal_path, discovery_reason = self._resolve_journal_path(doi, metadata)
        candidate = _candidate_url(
            doi,
            templates=provider_xml_path_templates("plos"),
            journal_path=journal_path,
        )
        try:
            response = _fetch_plos_redirected_response(
                self.transport,
                candidate,
                headers=self._xml_headers(),
            )
        except RequestFailure as exc:
            raise map_request_failure(exc) from exc
        if response is None:
            raise ProviderFailure(NO_RESULT, "PLOS XML redirect chain was not usable.")

        status_code = int(response.get("status_code") or 200)
        if status_code >= 400:
            raise ProviderFailure(
                NO_RESULT, f"PLOS XML endpoint returned HTTP {status_code}."
            )
        headers = (
            response.get("headers")
            if isinstance(response.get("headers"), Mapping)
            else {}
        )
        content_type = header_value(headers, "content-type", "application/xml")
        body = _response_body(response)
        if not body:
            raise ProviderFailure(
                NO_RESULT, "PLOS XML endpoint returned an empty body."
            )
        if _looks_like_html(body, content_type):
            raise ProviderFailure(
                NO_RESULT, "PLOS XML endpoint returned HTML instead of JATS XML."
            )

        final_url = normalize_text(str(response.get("url") or candidate)) or candidate
        extraction = parse_plos_xml(body, source_url=final_url, base_metadata=metadata)
        if extraction is None:
            raise ProviderFailure(
                NO_RESULT, "PLOS XML response did not parse as a JATS article."
            )
        availability = assess_jats_body_availability(
            extraction,
            min_body_chars=provider_body_text_thresholds(self.name).min_chars,
        )
        if not availability.accepted and (
            normalize_doi(
                (extraction.metadata.get("identity_evidence") or {}).get("doi")
            )
            != normalize_doi(doi)
        ):
            raise ProviderFailure(
                NO_RESULT,
                "PLOS XML response did not contain sufficient JATS body prose.",
                diagnostics=FailureDiagnostics(
                    details={"availability_diagnostics": availability.to_dict()}
                ),
            )

        journal_match = PLOS_DOI_JOURNAL_PATTERN.match(normalize_doi(doi))
        journal_code = journal_match.group("code") if journal_match else ""
        return build_provider_payload(
            provider=self.name,
            route_kind="xml",
            route_name="xml",
            source_url=final_url,
            content_type=content_type,
            body=body,
            markdown_text=extraction.markdown_text,
            body_sections=extraction.body_sections,
            merged_metadata=extraction.metadata,
            diagnostics={
                "route_discovery": {
                    "reason": discovery_reason,
                    "journal_path": journal_path,
                    "mapping_suggestion": (
                        {
                            "provider": "plos",
                            "journal_code": journal_code,
                            "journal_path": journal_path,
                        }
                        if discovery_reason
                        not in {"versioned_mapping", "request_cache"}
                        else None
                    ),
                },
                "extraction": {
                    "abstract_sections": extraction.abstract_sections,
                    "references": extraction.references,
                    "references_count": len(extraction.references),
                    "assets_count": len(extraction.assets),
                    "conversion_notes": list(extraction.conversion_notes),
                    "semantic_losses": asdict(extraction.semantic_losses),
                    "quality_flags": []
                    if availability.accepted
                    else [QUALITY_FLAG_RETAINED_SOURCE_SECTIONS],
                },
                "availability_diagnostics": availability.to_dict(),
            },
            reason=(
                "Downloaded full text from the PLOS public JATS XML route."
                if availability.accepted
                else "Retained partial PLOS JATS XML."
            ),
            extracted_assets=extraction.assets,
            trace_events=[
                fulltext_event(
                    self.name, "ok" if availability.accepted else "fail", route="xml"
                )
            ],
        )

    def _fetch_pdf_payload(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        *,
        xml_failure_message: str,
        context: RuntimeContext | None = None,
    ) -> RawFulltextPayload:
        journal_path, discovery_reason = self._resolve_journal_path(doi, metadata)
        candidate = _candidate_url(
            doi,
            templates=provider_pdf_path_templates("plos"),
            journal_path=journal_path,
        )
        effective_asset_profile = pdf_asset_profile_from_context(context)
        try:
            pdf_result = PdfFallbackStrategy(
                transport=self.transport,
                provider_name="plos",
                headers=default_pdf_headers(self.user_agent, referer=candidate),
                asset_profile=effective_asset_profile,
                asset_output_dir=pdf_asset_output_dir(
                    context, asset_profile=effective_asset_profile, doi=doi
                ),
                expected_identity={
                    "doi": doi,
                    "title": metadata.get("title"),
                },
                context=context,
                fetcher=fetch_pdf_over_http,
            ).fetch([candidate])
        except PdfFetchFailure as exc:
            propagate_paywall(exc)
            raise ProviderFailure(NO_RESULT, exc.message) from exc

        article_metadata = dict(metadata)
        article_metadata.setdefault("doi", normalize_doi(doi) or doi)
        return build_provider_payload(
            provider=self.name,
            route_kind=PDF_FALLBACK,
            route_name="direct_pdf",
            source_url=pdf_result.final_url or pdf_result.source_url or candidate,
            content_type=PDF_MIME_TYPE,
            body=pdf_result.pdf_bytes,
            markdown_text=pdf_result.markdown_text,
            merged_metadata=article_metadata,
            diagnostics={
                "route_discovery": {
                    "reason": discovery_reason,
                    "journal_path": journal_path,
                },
                PDF_FALLBACK: {"candidates": [candidate]},
            },
            reason="Downloaded full text from the PLOS printable PDF fallback after XML was not usable.",
            suggested_filename=pdf_result.suggested_filename,
            extracted_assets=pdf_fetch_result_assets(pdf_result),
            html_failure_message=xml_failure_message,
            warnings=[
                *pdf_fetch_result_warnings(pdf_result),
                f"PLOS XML route was not usable ({xml_failure_message}); used printable PDF fallback.",
            ],
            trace_events=[
                fulltext_event(self.name, "fail", route="xml"),
                fulltext_event(self.name, "ok", route=PDF_FALLBACK),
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
        failures: list[tuple[str, ProviderFailure]] = []
        partial = None
        try:
            payload = self.validate_raw_payload_identity(
                doi,
                metadata,
                self._fetch_xml_payload(doi, metadata),
            )
            availability = payload.content.diagnostics.get(
                "availability_diagnostics", {}
            )
            if availability.get("accepted") is not False:
                return payload
            partial = payload
            failures.append(
                (
                    "xml",
                    ProviderFailure(
                        NO_RESULT,
                        "PLOS XML response did not contain sufficient JATS body prose.",
                    ),
                )
            )
        except ProviderFailure as exc:
            propagate_paywall(exc)
            failures.append(("xml", exc))

        xml_failure = failures[-1][1]
        try:
            return self.validate_raw_payload_identity(
                doi,
                metadata,
                self._fetch_pdf_payload(
                    doi,
                    metadata,
                    xml_failure_message=xml_failure.message,
                    context=context,
                ),
            )
        except ProviderFailure as exc:
            propagate_paywall(exc)
            failures.append(("pdf", exc))
            if partial is not None:
                partial.trace.append(fulltext_event(self.name, "fail", route="pdf"))
                partial.warnings.append(exc.message)
                return partial

        combined = combine_provider_failures(failures)
        raise ProviderFailure(
            combined.code,
            "PLOS full-text routes were not usable. " + combined.message,
            warnings=combined.warnings,
            trace=[
                fulltext_event(self.name, "fail", route="xml"),
                fulltext_event(self.name, "fail", route="pdf"),
                *combined.trace,
            ],
        )

    def should_download_related_assets_for_result(
        self,
        raw_payload: RawFulltextPayload,
        *,
        provisional_article=None,
    ) -> bool:
        del provisional_article
        content = raw_payload.content
        return (
            normalize_text(content.route_kind if content is not None else "").lower()
            != PDF_FALLBACK
        )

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
        route = normalize_text(
            content.route_kind if content is not None else ""
        ).lower()
        if route == PDF_FALLBACK:
            return empty_asset_results()
        extracted_assets = filter_assets_for_profile(
            list(content.extracted_assets if content is not None else []),
            asset_profile=asset_profile,
        )
        if not extracted_assets:
            return empty_asset_results()

        body_assets, supplementary_assets = split_body_and_supplementary_assets(
            extracted_assets
        )
        body_image_assets = [
            dict(item)
            for item in body_assets
            if (
                normalize_text(
                    str(item.get("kind") or item.get("asset_type") or "")
                ).lower()
                in {"figure", "formula", "table"}
                and _plos_figure_candidates(
                    self.transport, asset=item, user_agent=self.user_agent
                )
            )
        ]
        merged_metadata = content.merged_metadata if content is not None else None
        article_id = (
            normalize_doi(str((merged_metadata or {}).get("doi") or doi or ""))
            or normalize_doi(doi)
            or normalize_text(str(metadata.get("title") or ""))
            or raw_payload.content.source_url
        )

        body_result = (
            download_assets(
                FIGURE_KIND,
                self.transport,
                article_id=article_id,
                assets=body_image_assets,
                output_dir=output_dir,
                user_agent=self.user_agent,
                asset_profile=asset_profile,
                options=AssetDownloadOptions(
                    headers=self._asset_headers(),
                    candidate_builder=_plos_figure_candidates,
                    document_fetcher=lambda url, _asset: (
                        _fetch_plos_redirected_response(
                            self.transport,
                            url,
                            headers=self._asset_headers(),
                            route_name="assets",
                        )
                    ),
                    asset_download_concurrency=resolve_asset_download_concurrency(
                        context.env
                    ),
                    provider_name="plos",
                    runtime_context=context,
                ),
            )
            if body_image_assets
            else empty_asset_results()
        )
        # Keep the JATS reference as the article-link identity. The download
        # endpoint (and its signed redirect) identifies the transferred bytes,
        # but replacing info:doi/...e001 with that endpoint loses formula links
        # when extracted and downloaded assets are assembled.
        source_assets_by_url = {
            url: item
            for item in body_image_assets
            for url in _plos_figure_candidates(
                self.transport, asset=item, user_agent=self.user_agent
            )
        }
        for downloaded in body_result.get("assets") or []:
            original = source_assets_by_url.get(
                str(downloaded.get("download_url") or "")
            )
            if original is None:
                continue
            for key in ("original_url", "link", "anchor_key"):
                if original.get(key):
                    downloaded[key] = original[key]
        normalized_supplementary = _normalize_plos_supplementary_assets(
            supplementary_assets
        )
        supplementary_result = (
            download_assets(
                SUPPLEMENTARY_KIND,
                self.transport,
                article_id=article_id,
                assets=normalized_supplementary,
                output_dir=output_dir,
                user_agent=self.user_agent,
                asset_profile=asset_profile,
                options=AssetDownloadOptions(
                    headers=self._asset_headers(),
                    asset_download_concurrency=resolve_asset_download_concurrency(
                        context.env
                    ),
                    provider_name="plos",
                    runtime_context=context,
                ),
            )
            if normalized_supplementary and asset_profile == "all"
            else empty_asset_results()
        )
        return {
            "assets": [
                *list(body_result.get("assets") or []),
                *list(supplementary_result.get("assets") or []),
            ],
            "asset_failures": [
                *list(body_result.get("asset_failures") or []),
                *list(supplementary_result.get("asset_failures") or []),
            ],
        }

    def to_article_model(
        self,
        metadata: Mapping[str, Any],
        raw_payload: RawFulltextPayload,
        *,
        downloaded_assets: list[Mapping[str, Any]] | None = None,
        asset_failures: list[Mapping[str, Any]] | None = None,
        context: RuntimeContext | None = None,
    ):
        del context
        content = raw_payload.content
        merged_metadata = (
            content.merged_metadata
            if content is not None
            else raw_payload.content.merged_metadata
        )
        article_metadata = dict(
            merged_metadata if isinstance(merged_metadata, Mapping) else metadata
        )
        doi = normalize_doi(
            str(article_metadata.get("doi") or metadata.get("doi") or "")
        )
        route = normalize_text(
            content.route_kind if content is not None else ""
        ).lower()
        trace = list(
            raw_payload.trace or [fulltext_event(self.name, "ok", route="xml")]
        )
        warnings = list(raw_payload.warnings)
        if asset_failures:
            warnings.append(
                f"PLOS related assets were only partially downloaded ({len(asset_failures)} failed)."
            )

        source: SourceKind = "plos_pdf" if route == PDF_FALLBACK else "plos_xml"
        markdown_text = str(
            (content.markdown_text if content is not None else "") or ""
        )
        if not markdown_text and (content is None or content.body_sections is None):
            warnings.append("PLOS retrieval did not produce usable Markdown.")
            return metadata_only_article(
                source=source,
                metadata=article_metadata,
                doi=doi or None,
                warnings=warnings,
                trace=trace,
            )

        diagnostics = (
            dict(content.diagnostics.get("extraction") or {})
            if content is not None
            else {}
        )
        references = diagnostics.get("references")
        if isinstance(references, list) and references:
            article_metadata["references"] = [
                dict(item) if isinstance(item, Mapping) else item for item in references
            ]
        abstract_sections = diagnostics.get("abstract_sections")
        semantic_losses = diagnostics.get("semantic_losses")
        assets = merge_extracted_and_downloaded_assets(
            list(content.extracted_assets if content is not None else []),
            list(downloaded_assets or []),
        )
        if route != PDF_FALLBACK:
            _normalize_plos_asset_links(assets, doi)
        for asset in assets:
            if (
                asset.get("kind") == "table"
                and asset.get("table_render_kind") == "structured"
                and asset.get("path")
            ):
                # The text table is already inline; expose its separately
                # downloaded publisher bitmap through the existing appendix.
                asset["render_state"] = "appendix"
        article = article_from_markdown(
            source=source,
            metadata=article_metadata,
            doi=normalize_doi(str(article_metadata.get("doi") or doi)) or None,
            markdown_text=markdown_text,
            body_sections=content.body_sections if content is not None else None,
            quality_flags=diagnostics.get("quality_flags"),
            abstract_sections=abstract_sections
            if isinstance(abstract_sections, list)
            else None,
            assets=assets,
            warnings=warnings,
            trace=trace,
            semantic_losses=semantic_losses
            if isinstance(semantic_losses, Mapping)
            else None,
        )
        if asset_failures:
            article.quality.asset_failures = [dict(item) for item in asset_failures]
        return article

    def describe_artifacts(
        self,
        raw_payload: RawFulltextPayload,
        *,
        downloaded_assets: list[Mapping[str, Any]] | None = None,
        asset_failures: list[Mapping[str, Any]] | None = None,
    ) -> ProviderArtifacts:
        artifacts = super().describe_artifacts(
            raw_payload,
            downloaded_assets=downloaded_assets,
            asset_failures=asset_failures,
        )
        content = raw_payload.content
        if (
            normalize_text(content.route_kind if content is not None else "").lower()
            != PDF_FALLBACK
        ):
            return artifacts
        pdf_assets = list(content.extracted_assets if content is not None else [])
        return ProviderArtifacts(
            assets=[*list(artifacts.assets), *pdf_assets],
            asset_failures=list(artifacts.asset_failures),
            allow_related_assets=False,
            text_only=not pdf_assets,
            skip_trace=[download_event("plos_assets_skipped_text_only")]
            if not pdf_assets
            else [],
        )


__all__ = ["PlosClient"]


PROVIDER_BUNDLE = ProviderBundle(
    client_factory=PlosClient,
    catalog=_PROVIDER_DEFINITION.catalog,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        front_matter=ProviderFrontMatterRules(
            exact_texts=(),
            publication_keywords=("plos", "public library of science"),
        ),
        availability=AvailabilityPolicy(name="plos"),
    ),
    sources=_PROVIDER_DEFINITION.sources,
    render_policy=ProviderRenderPolicy(rewrite_asset_links=_rewrite_plos_asset_links),
)

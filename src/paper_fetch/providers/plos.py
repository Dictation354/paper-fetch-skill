"""PLOS public JATS XML provider client."""

from __future__ import annotations

import re
import threading
import urllib.parse
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit
from xml.etree.ElementTree import Element

from ..config import build_publisher_user_agent, resolve_asset_download_concurrency
from ..extraction.attachment_ledger import AttachmentEntry, jats_attachments
from ..extraction.html.assets import (
    FIGURE_KIND,
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    download_assets,
    split_body_and_supplementary_assets,
)
from ..extraction.html.provider_rules import ProviderFrontMatterRules, ProviderHtmlRules
from ..extraction.source_ledger import DocumentSources
from ..failure import FailureDiagnostics
from ..http import (
    HttpRequestPolicy,
    HttpTransport,
    RequestFailure,
    redact_url_for_cache,
)
from ..http.body import looks_like_html, response_body_bytes
from ..http.headers import header_value
from ..http.provider_policy import provider_request_policy
from ..journal_routes import provider_journal_mapping
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..models.schema import AssetProfile, SourceKind
from ..provider_catalog import (
    provider_body_text_thresholds,
    provider_pdf_path_templates,
    provider_xml_path_templates,
)
from ..publisher_identity import normalize_doi
from ..quality.access_boundary import propagate_paywall
from ..reason_codes import NO_RESULT, PDF_FALLBACK
from ..runtime import RuntimeContext
from ..source_snapshot import SourceInputs
from ..tracing import fulltext_event
from ..utils import combine_asset_results, empty_asset_results, normalize_text
from ..xml_security import XmlParseFailure, parse_xml
from ._article_markdown_common import (
    XLINK_HREF,
    first_child,
    iter_children,
    iter_descendants,
    xml_local_name,
)
from ._article_markdown_jats import parse_jats_xml
from ._definitions import PROVIDER_DEFINITIONS
from ._errors import direct_route_status
from ._jats_body import JatsExtraction, assess_jats_body_availability
from ._jats_metadata import _article_id, _article_meta
from ._payloads import (
    article_from_provider_payload,
    build_provider_payload,
    fetch_jats_pdf_fallback,
    pdf_fallback_artifacts,
)
from ._registry import BrowserAssetPolicy, ProviderBundle
from .base import (
    ProviderClient,
    ProviderFailure,
    ProviderStatusResult,
    RawFulltextPayload,
    combine_provider_failures,
    map_request_failure,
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


def _plos_publication_year(item: Element, label: str) -> str | None:
    """Read a printed publication slot without mistaking a study period for it."""
    start = item.text or ""
    end = (item[-1].tail if len(item) else item.text) or ""
    match = (
        re.match(r"^[^.;()]+\s+\((\d{4})\)\s", start)
        or re.search(
            r";\s+(\d{4})(?=:|\s+\[Available from:|\.(?:\s+Available from:|\s*$))",
            start,
        )
        or re.search(r"\.\s+(\d{4})\s+\[cited\s", start)
        or re.search(r"(?:\.\s+|\)\.)(\d{4})\.?\s*$", end)
    )
    if match:
        return match[1]
    if len(item) and xml_local_name(item[0].tag) == "etal":
        if match := re.match(r"^\.*\s*\((\d{4})\)\s", item[0].tail or ""):
            return match[1]
    if item.get("publication-type") != "other":
        return None
    # A corporate author may have a parenthesised abbreviation. The year is
    # still in the leading author field, before the title and any date range.
    match = re.match(r"^[^.;()]+\s+(?:\([A-Z]+\)\s+)?\((\d{4})\)\.?\s", start)
    if match:
        return match[1]
    for i, child in enumerate(item):
        tag = xml_local_name(child.tag)
        if tag == "ext-link" or (
            tag == "comment" and iter_descendants(child, "ext-link")
        ):
            # A URL can follow the final publication field, or precede a
            # publisher and another URL. Do not search inside either link.
            field = start if not i else item[i - 1].tail or ""
            match = re.search(
                r";\s*(\d{4})(?:\.\s*Available from:|\s+\[Available from:)\s*$",
                field,
            ) or re.search(r"\.\s+(\d{4})\.\s*$", field)
            if match:
                return match[1]
    return None


def _plos_native_mathml_latex(math: Element, latex: str, backend: str) -> str:
    """Keep literal MathML tokens that texmath turns into unrelated operations."""
    if backend != "texmath":
        return latex
    for glyph, command in (
        ("⌀", r"\\varnothing(?![A-Za-z])"),
        ("√", r"\\sqrt\{\}"),
        ("∊", r"\\in(?![A-Za-z])"),
    ):
        if not re.search(command, latex):
            continue
        alternative = {"⌀": "∅", "∊": "∈"}.get(glyph)
        if alternative and any(node.text == alternative for node in math.iter()):
            continue
        roles = [
            xml_local_name(node.tag)
            for node in math.iter()
            if node.text == glyph and not len(node)
        ]
        if (
            roles
            and len(set(roles)) == 1
            and roles[0] in {"mi", "mo"}
            and len(re.findall(command, latex)) == len(roles)
        ):
            latex = re.sub(command, rf"\\mmlToken{{{roles[0]}}}{{{glyph}}}", latex)
    return latex


def _review_documents(root: Element, doi: str) -> Iterator[Element]:
    """PLOS publishes separately identified review letters alongside the article."""
    if not doi:
        return
    for child in iter_children(root, "sub-article"):
        stub = first_child(child, "front-stub")
        identifier = normalize_doi(_article_id(stub, "doi"))
        if not PLOS_DOI_JOURNAL_PATTERN.match(identifier) or identifier == doi:
            continue
        if any(
            link.get("link-type")
            in {"peer-reviewed-article", "rebutted-decision-letter"}
            and link.get("document-id-type") == "doi"
            and normalize_doi(link.get("document-id")) == doi
            for link in iter_children(stub, "related-object")
        ):
            yield child


def _plos_attachments(
    root: Element, url: str, resource: str
) -> Iterator[AttachmentEntry]:
    doi = normalize_doi(_article_id(_article_meta(root), "doi"))
    excluded = {
        node for review in _review_documents(root, doi) for node in review.iter()
    }
    for entry in jats_attachments(root, url, resource):
        if entry.control not in excluded:
            yield entry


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
    sources = DocumentSources.xml(body, source_url, root)
    doi = normalize_doi(_article_id(_article_meta(root), "doi"))
    for review in _review_documents(root, doi):
        root.remove(review)
    journal = _plos_journal_path_from_url(source_url)
    if not journal and (match := PLOS_DOI_JOURNAL_PATTERN.match(doi)):
        journal = PLOS_JOURNAL_PATHS.get(match.group("code"))
    ref_ids = {ref.get("id") for ref in iter_descendants(root, "ref") if ref.get("id")}
    for owner in root.iter():
        owner_tag = xml_local_name(owner.tag)
        if owner_tag not in {"inline-formula", "disp-formula", "fig", "table-wrap"}:
            continue
        # Early PLOS articles use this wrapper for underlined prose. Keep the
        # original elements and tails so both source paths survive projection.
        if (
            owner_tag == "inline-formula"
            and len(owner)
            and not (owner.text or "").strip()
            and all(
                xml_local_name(child.tag) == "underline"
                and not len(child)
                and (child.text or "").strip()
                and not (child.tail or "").strip()
                for child in owner
            )
        ):
            owner.tag = "named-content"
            sources.xml_underlines.update(owner)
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
            continue
        for graphic in owner.iter():
            if xml_local_name(graphic.tag) not in {"graphic", "inline-graphic"}:
                continue
            key = XLINK_HREF if graphic.get(XLINK_HREF) else "href"
            href = graphic.get(key, "")
            if not href.startswith("info:doi/"):
                continue
            asset_id = _doi_asset_id(href)
            if doi and asset_id.startswith(doi + ".") and asset_id != doi + ".":
                graphic.set(key, _plos_formula_image_url(asset_id))
            elif owner_tag == "inline-formula":
                # Only this article's equation IDs resolve on the formula route.
                graphic.attrib.pop(key, None)
    # Older PLOS XML leaves the enclosing section untyped. An attachment-only
    # section has a role regardless of its translated/display heading.
    for section in iter_descendants(root, "sec"):
        if not section.get("sec-type") and {
            xml_local_name(node.tag) for node in section
        } - {"label", "title"} == {"supplementary-material"}:
            section.set("sec-type", "supplementary-material")
    extraction = parse_jats_xml(
        body,
        source_url=source_url,
        base_metadata=base_metadata,
        sources=sources,
        provider="plos",
        xml_root=root,
    )
    if extraction is not None:
        _normalize_plos_asset_links(extraction.assets, doi)
        assert sources.registry is not None
        sources.registry.set_media_targets(extraction.assets)
    return extraction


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

    def replay_source(self, bundle, context):
        if bundle.info["representation"] != "xml":
            return super().replay_source(bundle, context)
        info = bundle.info
        doi, url, mime = info["doi"], info["source_url"], info["content_type"]
        parameters = info["parameters"]
        body = bundle.primary
        assert body is not None
        return self._extract_xml_payload(
            doi,
            bundle.metadata,
            body,
            url,
            mime,
            parameters["journal_path"],
            parameters["discovery_reason"],
        )

    def attached_materials(self, doi, metadata, raw, context, verified):
        assets, failures, verified, url = super().attached_materials(
            doi, metadata, raw, context, verified
        )
        return _normalize_plos_supplementary_assets(assets), failures, verified, url

    def supplementary_xml_assets(self, doi, metadata, inputs, context):
        from .supplementary import jats_materials

        return _normalize_plos_supplementary_assets(
            jats_materials(self, doi, metadata, inputs)
        ), {}

    def supplementary_xml_response(self, url):
        return _fetch_plos_redirected_response(
            self.transport, url, headers=self._xml_headers()
        )

    def supplementary_xml_urls(self, doi, metadata, context):
        from ..provider_catalog import provider_xml_path_templates

        journal_path, _ = self._resolve_journal_path(doi, metadata)
        yield _candidate_url(
            doi,
            templates=provider_xml_path_templates("plos"),
            journal_path=journal_path,
        )

    def supplementary_index(self, doi, metadata, context, *, download):
        from .supplementary import _http_index, _xml_index

        return _xml_index(self, doi, metadata, context=context) or _http_index(
            self, doi, metadata, context, download=download
        )

    def __init__(self, transport: HttpTransport, env: Mapping[str, str]) -> None:
        self.transport = transport
        self.env = dict(env)
        self.user_agent = build_publisher_user_agent(env)
        self._discovered_journal_paths: dict[str, str] = {}
        self._journal_path_lock = threading.RLock()

    def probe_status(self) -> ProviderStatusResult:
        return direct_route_status(
            self.name,
            official_provider=self.official_provider,
            check_name="xml_route",
            mode="direct_http_xml",
            message="PLOS public JATS XML route is available without provider credentials.",
            pdf_message="PLOS printable PDF fallback is available when XML is not usable; body/all asset requests can save exported PDF images when artifacts are enabled.",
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

    def fetch_image_source(self, doi, metadata, *, context):
        return self._fetch_xml_payload(doi, metadata)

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
        body = response_body_bytes(response)
        if not body:
            raise ProviderFailure(
                NO_RESULT, "PLOS XML endpoint returned an empty body."
            )
        if looks_like_html(body, content_type):
            raise ProviderFailure(
                NO_RESULT, "PLOS XML endpoint returned HTML instead of JATS XML."
            )

        final_url = normalize_text(str(response.get("url") or candidate)) or candidate
        return self._extract_xml_payload(
            doi, metadata, body, final_url, content_type, journal_path, discovery_reason
        )

    def _extract_xml_payload(
        self,
        doi: str,
        metadata: Mapping[str, Any],
        body: bytes,
        final_url: str,
        content_type: str,
        journal_path: str,
        discovery_reason: str,
    ) -> RawFulltextPayload:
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
            source_inputs=SourceInputs(
                sources=extraction.sources,
                parameters=dict(
                    journal_path=journal_path, discovery_reason=discovery_reason
                ),
            ),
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
        return fetch_jats_pdf_fallback(
            self,
            doi,
            metadata,
            candidate=candidate,
            referer=candidate,
            discovery={"reason": discovery_reason, "journal_path": journal_path},
            xml_failure_message=xml_failure_message,
            pdf_label="printable PDF fallback",
            context=context,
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
        body_image_assets = [
            item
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
        merged_metadata = content.merged_metadata
        article_id = (
            normalize_doi(str((merged_metadata or {}).get("doi") or doi or ""))
            or normalize_doi(doi)
            or normalize_text(str(metadata.get("title") or ""))
            or content.source_url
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
            (url, item.get("anchor_key")): item
            for item in body_image_assets
            for url in _plos_figure_candidates(
                self.transport, asset=item, user_agent=self.user_agent
            )
        }
        for downloaded in body_result.get("assets") or []:
            original = source_assets_by_url.get(
                (
                    str(downloaded.get("download_url") or ""),
                    downloaded.get("anchor_key"),
                )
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
            if normalized_supplementary
            else empty_asset_results()
        )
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
        source: SourceKind = "plos_pdf" if route == PDF_FALLBACK else "plos_xml"
        return article_from_provider_payload(
            metadata,
            raw_payload,
            source=source,
            provider_label="PLOS",
            empty_warning="PLOS retrieval did not produce usable Markdown.",
            downloaded_assets=downloaded_assets,
            asset_failures=asset_failures,
            asset_profile=context.download_profile if context else None,
        )

    describe_artifacts = pdf_fallback_artifacts


__all__ = ["PlosClient"]


def _plos_redirect(requested: str, final: str) -> bool:
    # The Google bucket is a path component. The R2 bucket is in the host.
    # Both must identify the parent DOI, version and complete JATS object.
    page = urlsplit(requested)
    target = urlsplit(final)
    if page.hostname != "journals.plos.org":
        return False
    if target.hostname == "storage.googleapis.com":
        bucket = "/plos-corpus-prod"
    elif (
        target.netloc
        == "corpus-prod.f505aadad1e46610c8f8563037eb3c4b.r2.cloudflarestorage.com"
        and target.scheme == "https"
    ):
        bucket = ""
    else:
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
            rf"{bucket}/{re.escape(doi)}/\d+/{re.escape(article)}\.{graphic}\.(?:PNG(?:_L)?|tif)",
            unquote(target.path),
        )
    )


class _PlosAssetPolicy(BrowserAssetPolicy):
    matches_media_redirect = staticmethod(_plos_redirect)

    def media_article(self, url, path):
        if urlsplit(url).hostname == "journals.plos.org":
            for key, value in parse_qsl(urlsplit(url).query):
                if key == "id" and value.startswith("10.1371/"):
                    return re.sub(r"\.(?:[gest]|ex)\d+$", "", value.lower())
        return ""


PROVIDER_BUNDLE = ProviderBundle(
    snapshot_parameters=("journal_path", "discovery_reason"),
    browser_asset_policy=_PlosAssetPolicy(),
    xml_attachments=_plos_attachments,
    jats_publication_year=_plos_publication_year,
    native_mathml_latex=_plos_native_mathml_latex,
    client_factory=PlosClient,
    catalog=_PROVIDER_DEFINITION.catalog,
    html_rules=ProviderHtmlRules(
        name=_PROVIDER_DEFINITION.rules_name,
        front_matter=ProviderFrontMatterRules(
            exact_texts=(),
            publication_keywords=("plos", "public library of science"),
        ),
    ),
)

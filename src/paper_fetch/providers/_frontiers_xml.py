"""Frontiers XML."""

from __future__ import annotations

import urllib.parse
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from ..failure import FailureDiagnostics
from ..http import (
    DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
    HttpRequestPolicy,
    RequestFailure,
)
from ..http.body import (
    FULLTEXT_MAX_RESPONSE_BYTES,
    looks_like_html,
    response_body_bytes,
)
from ..http.headers import header_value
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..models.render import (
    _rewrite_supplementary_destinations as _replace_markdown_urls,
)
from ..provider_catalog import (
    provider_body_text_thresholds,
)
from ..publisher_identity import normalize_doi
from ..reason_codes import NO_RESULT
from ..source_snapshot import SourceInputs
from ..tracing import fulltext_event
from ..utils import normalize_text
from ..xml_security import XmlParseFailure, parse_xml
from ._article_markdown_common import XLINK_HREF, XLINK_TITLE, child_text
from ._article_markdown_jats import parse_jats_xml
from ._frontiers_assets import (
    _attachment_targets,
    _normalize_frontiers_extracted_assets,
    _rewrite_section_links,
)
from ._frontiers_routes import FrontiersArticleRoutes
from ._jats_body import JatsExtraction, assess_jats_body_availability
from ._payloads import build_provider_payload
from .base import (
    ProviderFailure,
    RawFulltextPayload,
    map_request_failure,
)

if TYPE_CHECKING:
    from .frontiers import FrontiersClient


def parse_frontiers_xml(
    xml_body: bytes, *, source_url: str, base_metadata: Mapping[str, Any] | None = None
) -> JatsExtraction | None:
    try:
        root = parse_xml(
            xml_body, source="Frontiers JATS XML", allow_external_doctype=True
        )
    except XmlParseFailure:
        return None

    # The untyped NLM 2.3 layout ends the body with a consecutive group of
    # four declaration sections. Headings elsewhere keep their source role.
    declarations = (
        ("Data Availability Statement", "data-availability"),
        ("Author Contributions", "author-contributions"),
        ("Funding", "funding-information"),
        ("Conflict of Interest", "COI-statement"),
    )
    body = root.find("body")
    if root.get("dtd-version") == "2.3" and body is not None:
        tail = list(body)[-len(declarations) :]
        if len(tail) == len(declarations) and all(
            node.tag == "sec"
            and not node.get("sec-type")
            and child_text(node, "title") == heading
            for node, (heading, _) in zip(tail, declarations, strict=True)
        ):
            for node, (_, role) in zip(tail, declarations, strict=True):
                node.set("sec-type", role)

    for attachment in root.iter("supplementary-material"):
        href = attachment.get(XLINK_HREF)
        if (
            href
            and not len(attachment)
            and not attachment.get(XLINK_TITLE)
            and not (attachment.text or "").strip()
        ):
            attachment.set(
                XLINK_TITLE,
                PurePosixPath(urllib.parse.urlsplit(href).path).name or href,
            )
    return parse_jats_xml(
        xml_body,
        source_url=source_url,
        base_metadata=base_metadata,
        xml_root=root,
    )


def _fetch_xml_payload(
    self: FrontiersClient,
    route: FrontiersArticleRoutes,
    doi: str,
    metadata: Mapping[str, Any],
) -> RawFulltextPayload:
    if not route.xml_url:
        raise ProviderFailure(
            NO_RESULT, "Frontiers canonical XML URL was not available."
        )
    try:
        response = self.transport.request(
            "GET",
            route.xml_url,
            request_policy=HttpRequestPolicy(
                max_response_bytes=FULLTEXT_MAX_RESPONSE_BYTES
            ),
            headers=self._xml_headers(),
            timeout=DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
            retry_on_transient=True,
        )
    except RequestFailure as exc:
        raise map_request_failure(exc) from exc

    status_code = int(response.get("status_code") or 200)
    if status_code >= 400:
        raise ProviderFailure(
            NO_RESULT, f"Frontiers XML endpoint returned HTTP {status_code}."
        )
    headers = (
        response.get("headers") if isinstance(response.get("headers"), Mapping) else {}
    )
    content_type = header_value(headers, "content-type", "application/xml")
    body = response_body_bytes(response)
    if not body:
        raise ProviderFailure(
            NO_RESULT, "Frontiers XML endpoint returned an empty body."
        )
    if looks_like_html(body, content_type):
        raise ProviderFailure(
            NO_RESULT, "Frontiers XML endpoint returned HTML instead of JATS XML."
        )

    final_url = (
        normalize_text(str(response.get("url") or route.xml_url)) or route.xml_url
    )
    return extract_xml_payload(
        self,
        doi,
        metadata,
        body,
        final_url,
        content_type,
        route.landing_url,
        route.discovery_reason,
    )


def extract_xml_payload(
    self: FrontiersClient,
    doi: str,
    metadata: Mapping[str, Any],
    body: bytes,
    final_url: str,
    content_type: str,
    landing_url: str,
    discovery_reason: str,
) -> RawFulltextPayload:
    extraction = parse_frontiers_xml(body, source_url=final_url, base_metadata=metadata)
    if extraction is None:
        raise ProviderFailure(
            NO_RESULT, "Frontiers XML response did not parse as a JATS article."
        )
    availability = assess_jats_body_availability(
        extraction,
        min_body_chars=provider_body_text_thresholds(self.name).min_chars,
    )
    if not availability.accepted and (
        normalize_doi((extraction.metadata.get("identity_evidence") or {}).get("doi"))
        != normalize_doi(doi)
        or not (
            extraction.abstract_sections
            or extraction.body_sections
            or extraction.references
        )
    ):
        raise ProviderFailure(
            NO_RESULT,
            "Frontiers XML response did not contain sufficient JATS body prose.",
            diagnostics=FailureDiagnostics(
                details={"availability_diagnostics": availability.to_dict()}
            ),
        )

    merged_metadata = dict(extraction.metadata)
    merged_metadata["landing_page_url"] = landing_url
    normalized_assets, replacements = _normalize_frontiers_extracted_assets(
        extraction.assets,
        doi=normalize_doi(str(merged_metadata.get("doi") or doi or "")),
        landing_url=landing_url,
    )
    markdown_text = _replace_markdown_urls(
        extraction.markdown_text,
        {**replacements, **_attachment_targets(normalized_assets, final_url)},
    )
    return build_provider_payload(
        provider=self.name,
        route_kind="xml",
        route_name="xml",
        source_url=final_url,
        content_type=content_type,
        body=body,
        source_inputs=SourceInputs(
            parameters=dict(landing_url=landing_url, discovery_reason=discovery_reason)
        ),
        markdown_text=markdown_text,
        body_sections=_rewrite_section_links(extraction.body_sections, replacements),
        merged_metadata=merged_metadata,
        diagnostics={
            "route_discovery": {
                "reason": discovery_reason,
                "landing_requested": discovery_reason.startswith("landing_"),
            },
            "extraction": {
                "abstract_sections": [
                    {
                        **block,
                        "text": _replace_markdown_urls(block["text"], replacements),
                    }
                    for block in extraction.abstract_sections
                ],
                "quality_flags": []
                if availability.accepted
                else [QUALITY_FLAG_RETAINED_SOURCE_SECTIONS],
                "references": extraction.references,
                "references_count": len(extraction.references),
                "assets_count": len(normalized_assets),
                "conversion_notes": list(extraction.conversion_notes),
                "semantic_losses": asdict(extraction.semantic_losses),
            },
            "availability_diagnostics": availability.to_dict(),
        },
        reason="Downloaded full text from the Frontiers public JATS XML route."
        if availability.accepted
        else "Retained confirmed Frontiers JATS XML.",
        extracted_assets=normalized_assets,
        trace_events=[
            fulltext_event(
                self.name, "ok" if availability.accepted else "fail", route="xml"
            )
        ],
    )

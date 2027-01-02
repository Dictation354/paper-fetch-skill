"""Frontiers XML."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict
from itertools import pairwise
from typing import TYPE_CHECKING, Any
from xml.etree.ElementTree import Element

from ..extraction.source_ledger import DocumentSources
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
from ..models.attribution import FundingRecord
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..provider_catalog import (
    provider_body_text_thresholds,
)
from ..publisher_identity import normalize_doi
from ..reason_codes import NO_RESULT
from ..source_snapshot import SourceInputs
from ..tracing import fulltext_event
from ..utils import normalize_text
from ..xml_security import XmlParseFailure, parse_xml
from ._article_markdown_common import child_text
from ._article_markdown_jats import parse_jats_xml
from ._article_markdown_jats_blocks import _element_id, _href
from ._frontiers_assets import (
    _normalize_frontiers_extracted_assets,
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


def _untyped_section(node: Element, heading: str) -> bool:
    return (
        node.tag == "sec"
        and not node.get("sec-type")
        and child_text(node, "title").casefold() == heading
    )


def _mark_declarations(root: Element) -> None:
    body = root.find("body")
    if body is None or not len(body):
        return
    # The untyped NLM 2.3 layout ends the body with a consecutive group of
    # four declaration sections. Headings elsewhere keep their source role.
    declarations = (
        ("Data Availability Statement", "data-availability"),
        ("Author Contributions", "author-contributions"),
        ("Funding", "funding-information"),
        ("Conflict of Interest", "COI-statement"),
    )
    if root.get("dtd-version") == "2.3":
        # Another NLM layout has the declaration and material section in
        # back. Confirm the explicit link to a section owning actual files.
        sections = root.findall("back/sec")
        if len(sections) >= 2:
            statement, material = sections[0], sections[-1]
            if (
                not statement.get("sec-type")
                and child_text(statement, "title") == "Data Availability Statement"
                and not material.get("sec-type")
                and child_text(material, "title") == "Supplementary Material"
                and (target := _element_id(material))
                and any(
                    ref.get("rid") == target
                    for ref in statement.findall("p/xref[@ref-type='sec']")
                )
                and any(_href(n) for n in material.findall("supplementary-material"))
            ):
                statement.set("sec-type", "data-availability")
                material.set("sec-type", "supplementary-material")
        tail = list(body)[-len(declarations) :]
        if len(tail) == len(declarations) and all(
            node.tag == "sec"
            and not node.get("sec-type")
            and child_text(node, "title") == heading
            for node, (heading, _) in zip(tail, declarations, strict=True)
        ):
            for node, (_, role) in zip(tail, declarations, strict=True):
                node.set("sec-type", role)
    if root.get("dtd-version"):
        return

    # Credits can appear between two typed declarations.
    for before, node, after in zip(body, body[1:], body[2:], strict=False):
        if (
            before.get("sec-type") == "data-availability"
            and after.get("sec-type") == "funding-information"
            and _untyped_section(node, "author contributions")
        ):
            node.set("sec-type", "author-contributions")

    # Early issues place the final disclosure before acknowledgments. Credits
    # can be its preceding sibling or its parent. A conclusion stays in body.
    if root.find("back/ack") is None:
        return
    last = body[-1]
    if (
        last.get("sec-type") == "COI-statement"
        and len(body) > 1
        and _untyped_section(body[-2], "author contributions")
    ):
        body[-2].set("sec-type", "author-contributions")
    if last.get("sec-type") == "supplementary-material" and len(body) > 1:
        last = body[-2]
    if _untyped_section(last, "conflict of interest statement"):
        last.set("sec-type", "COI-statement")
    elif len(last) and _untyped_section(last[-1], "conflict of interest statement"):
        if _untyped_section(last, "author contributions"):
            last.set("sec-type", "author-contributions")
        if last.get("sec-type") in {"conclusion", "author-contributions"}:
            last[-1].set("sec-type", "COI-statement")


def parse_frontiers_xml(
    xml_body: bytes, *, source_url: str, base_metadata: Mapping[str, Any] | None = None
) -> JatsExtraction | None:
    try:
        root = parse_xml(
            xml_body, source="Frontiers JATS XML", allow_external_doctype=True
        )
    except XmlParseFailure:
        return None

    sources = DocumentSources.xml(xml_body, source_url, root)
    _mark_declarations(root)

    # Early NLM citations print the page range, DOI and PMID without delimiters.
    for citation in root.findall("back/ref-list/ref/citation"):
        for field, identifier in pairwise(citation):
            if identifier.tag == "pub-id" and (
                (field.tag == "pub-id" and not field.tail)
                or (field.tag in {"fpage", "lpage"} and field.tail == ".")
            ):
                field.tail = (field.tail or "") + " "

    for attachment in root.iter("supplementary-material"):
        # A wrapper with just one anonymous table is its cross-reference target.
        if (
            not _href(attachment)
            and len(attachment) == 1
            and attachment[0].tag == "table-wrap"
            and not _element_id(attachment[0])
            and not any(_element_id(table) for table in attachment[0].iter("table"))
            and (key := _element_id(attachment))
        ):
            attachment[0].set("id", key)
    parsed = parse_jats_xml(
        xml_body,
        source_url=source_url,
        base_metadata=base_metadata,
        sources=sources,
        provider="frontiers",
        xml_root=root,
    )
    meta = root.find("front/article-meta")
    if parsed is None or meta is None:
        return parsed
    # Early Frontiers NLM puts grant numbers before their sponsors. Only a
    # direct sibling's rid binds a number, independently of prose in back/ack.
    for sponsor in meta.findall("grant-sponsor"):
        path = sources.xml_paths[sponsor]
        key = sponsor.get("id") or path
        agency = normalize_text("".join(sponsor.itertext()))
        numbers = [
            normalize_text("".join(n.itertext()))
            for n in meta.findall("grant-num")
            if key in n.get("rid", "").split()
        ]
        parsed.metadata.setdefault("funding", []).append(
            asdict(FundingRecord(key, agency, numbers, [], agency, path))
        )
    return parsed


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
    normalized_assets = _normalize_frontiers_extracted_assets(
        extraction.assets,
        doi=normalize_doi(str(merged_metadata.get("doi") or doi or "")),
        landing_url=landing_url,
    )
    registry = extraction.sources.registry
    assert registry is not None
    registry.set_media_targets(normalized_assets)
    return build_provider_payload(
        provider=self.name,
        route_kind="xml",
        route_name="xml",
        source_url=final_url,
        content_type=content_type,
        body=body,
        source_inputs=SourceInputs(
            sources=extraction.sources,
            parameters=dict(landing_url=landing_url, discovery_reason=discovery_reason),
        ),
        body_sections=extraction.body_sections,
        merged_metadata=merged_metadata,
        diagnostics={
            "route_discovery": {
                "reason": discovery_reason,
                "landing_requested": discovery_reason.startswith("landing_"),
            },
            "extraction": {
                "abstract_sections": extraction.abstract_sections,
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

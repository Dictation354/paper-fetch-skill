"""Elsevier XML."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Mapping
from typing import Any

from ..elsevier_identifiers import extract_elsevier_pii_from_url, normalize_elsevier_pii
from ..extraction.xml_nodes import xml_local_name
from ..publisher_identity import extract_doi, normalize_doi
from ..runtime import RuntimeContext
from ..utils import (
    normalize_text,
)
from ..xml_security import XmlParseFailure, parse_xml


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


def extract_elsevier_xml_identity(
    xml_body: bytes,
    *,
    xml_root: ET.Element | None = None,
    context: RuntimeContext | None = None,
    source_url: str | None = None,
) -> dict[str, Any]:
    """Extract independent article identity only from Elsevier coredata."""

    root = (
        xml_root
        if xml_root is not None
        else elsevier_xml_root_from_payload(
            xml_body, context=context, source_url=source_url
        )
    )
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

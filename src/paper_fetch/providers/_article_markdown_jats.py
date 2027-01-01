"""Generic NLM/JATS XML extraction helpers."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Mapping
from typing import Any

from ..extraction.source_ledger import DocumentSources
from ..utils import normalize_text
from ..xml_security import XmlParseFailure, parse_xml
from ._article_markdown_common import (
    iter_children,
    render_inline_text,
    xml_conversion_diagnostics,
    xml_local_name,
)
from ._jats_body import (
    JatsExtraction,
    _source_sections,
)
from ._jats_metadata import (
    _article_id,
    _article_meta,
    _attribution,
    extract_jats_metadata,
)
from ._jats_references import extract_jats_references


def parse_jats_xml(
    xml_body: bytes,
    *,
    source_url: str = "",
    base_metadata: Mapping[str, Any] | None = None,
    xml_root: ET.Element | None = None,
    sources: DocumentSources | None = None,
    provider: str = "jats",
) -> JatsExtraction | None:
    try:
        root = (
            xml_root
            if xml_root is not None
            else parse_xml(
                xml_body,
                source="JATS XML payload",
                allow_external_doctype=True,
            )
        )
    except XmlParseFailure:
        return None
    if not isinstance(root.tag, str) or xml_local_name(root.tag) != "article":
        return None

    sources = sources or DocumentSources.xml(xml_body, source_url, root)
    sources.remember_metadata(base_metadata or {})
    from ..publisher_identity import normalize_doi

    article_meta = _article_meta(root)
    doi = normalize_doi(
        _article_id(article_meta, "doi") or str((base_metadata or {}).get("doi") or "")
    )
    with sources.extract(provider, doi or source_url, "xml"):
        metadata = extract_jats_metadata(
            root, base_metadata=base_metadata, source_url=source_url
        )
        attribution, labels = _attribution(article_meta)
        metadata.update(attribution)
        if authors := attribution.get("author_records"):
            metadata["authors"] = [record["display_name"] for record in authors]
        retained, abstract_sections, body_paragraphs, body_section_count = (
            _source_sections(root, sources, labels)
        )
        references = extract_jats_references(
            root, provider=provider, source_url=source_url
        )
        if abstract_sections:
            metadata["abstract"] = normalize_text(abstract_sections[0].text)
        keywords = [
            render_inline_text(word)
            for group in iter_children(article_meta, "kwd-group")
            for word in iter_children(group, "kwd")
        ]
        if keywords:
            metadata["keywords"] = list(
                dict.fromkeys([*keywords, *(metadata.get("keywords") or [])])
            )
        semantic_losses, conversion_notes = xml_conversion_diagnostics(sources)
    assets = sources.ordered_asset_rows()
    body_paragraph_count = len(body_paragraphs)
    body_char_count = sum(map(len, body_paragraphs))
    if references:
        metadata["references"] = references

    return JatsExtraction(
        sources=sources,
        metadata=metadata,
        abstract_sections=abstract_sections,
        assets=assets,
        references=references,
        semantic_losses=semantic_losses,
        conversion_notes=conversion_notes,
        article_type=normalize_text(str(metadata.get("article_type") or "")) or None,
        body_section_count=body_section_count,
        body_sections=retained,
        body_paragraph_count=body_paragraph_count,
        body_char_count=body_char_count,
    )


__all__ = ["parse_jats_xml"]

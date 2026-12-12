"""Generic NLM/JATS XML extraction helpers."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Mapping
from typing import Any

from ..extraction.xml_formulas import FormulaRenderResult
from ..formula.validation import formula_document
from ..models.render import render_section
from ..utils import normalize_text
from ..xml_security import XmlParseFailure, parse_xml
from ._article_markdown_common import (
    iter_children,
    iter_descendants,
    render_inline_text,
    xml_conversion_diagnostics,
    xml_local_name,
)
from ._article_markdown_jats_blocks import (
    _element_id,
    _supplementary_entries,
)
from ._jats_blocks import _render_blocks as _render_blocks
from ._jats_blocks import _source_children as _source_children
from ._jats_body import JatsBodyAvailability as JatsBodyAvailability
from ._jats_body import JatsExtraction as JatsExtraction
from ._jats_body import (
    _source_sections,
)
from ._jats_body import assess_jats_body_availability as assess_jats_body_availability
from ._jats_front import _front_sections as _front_sections
from ._jats_front import _note_heading as _note_heading
from ._jats_metadata import _article_meta as _article_meta
from ._jats_metadata import _extract_contrib_name as _extract_contrib_name
from ._jats_metadata import _text_from_first_descendant as _text_from_first_descendant
from ._jats_metadata import extract_jats_authors as extract_jats_authors
from ._jats_metadata import extract_jats_metadata as extract_jats_metadata
from ._jats_references import _reference_doi as _reference_doi
from ._jats_references import _reference_year as _reference_year
from ._jats_references import extract_jats_references as extract_jats_references


@formula_document(new_document=True)
def parse_jats_xml(
    xml_body: bytes,
    *,
    source_url: str = "",
    base_metadata: Mapping[str, Any] | None = None,
    xml_root: ET.Element | None = None,
    mixed_citation_only: bool = False,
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

    metadata = extract_jats_metadata(
        root, base_metadata=base_metadata, source_url=source_url
    )
    article_meta = _article_meta(root)
    assets: list[dict[str, Any]] = []
    table_entries: list[dict[str, Any]] = []
    formula_renders: list[FormulaRenderResult] = []
    for number, figure in enumerate(iter_descendants(root, "fig"), 1):
        if not _element_id(figure):
            figure.set("data-paper-fetch-figure-key", f"jats:fig:{number}")
    retained, abstract_sections, body_paragraphs, body_section_count = _source_sections(
        root,
        source_url=source_url,
        assets=assets,
        table_entries=table_entries,
        formula_renders=formula_renders,
    )
    body_paragraph_count = len(body_paragraphs)
    body_char_count = sum(map(len, body_paragraphs))
    keywords = [
        render_inline_text(word)
        for group in iter_children(article_meta, "kwd-group")
        for word in iter_children(group, "kwd")
    ]
    if keywords:
        metadata["keywords"] = list(
            dict.fromkeys([*keywords, *(metadata.get("keywords") or [])])
        )
    markdown_text = "\n\n".join(render_section(section) for section in retained)
    assets.extend(_supplementary_entries(root, source_url))
    references = extract_jats_references(
        root, mixed_citation_only=mixed_citation_only, source_url=source_url
    )
    if references:
        metadata["references"] = references

    semantic_losses, conversion_notes = xml_conversion_diagnostics(
        table_entries, formula_renders
    )
    return JatsExtraction(
        metadata=metadata,
        abstract_sections=abstract_sections,
        markdown_text=markdown_text,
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


__all__ = [
    "JatsBodyAvailability",
    "JatsExtraction",
    "assess_jats_body_availability",
    "extract_jats_authors",
    "extract_jats_metadata",
    "extract_jats_references",
    "parse_jats_xml",
]

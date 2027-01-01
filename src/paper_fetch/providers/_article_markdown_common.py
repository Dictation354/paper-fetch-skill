"""Shared XML/text/path helpers for article Markdown rendering."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import TYPE_CHECKING

from ..extraction.xml_nodes import (
    child_text,
    first_child,
    first_descendant,
    normalize_compact_text,
    xml_local_name,
)
from ..utils import normalize_text

if TYPE_CHECKING:
    from ..extraction.source_ledger import DocumentSources
    from ..models.schema import SemanticLosses


XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
XLINK_TITLE = "{http://www.w3.org/1999/xlink}title"

__all__ = [
    "XLINK_HREF",
    "XLINK_TITLE",
    "child_text",
    "first_child",
    "first_descendant",
    "iter_children",
    "iter_descendants",
    "normalize_compact_text",
    "normalize_text",
    "orcid_identity",
    "render_inline_text",
    "xml_conversion_diagnostics",
    "xml_local_name",
]


def iter_children(
    element: ET.Element | None, local_name: str | None = None
) -> list[ET.Element]:
    if element is None:
        return []
    return [
        child
        for child in list(element)
        if isinstance(child.tag, str)
        and (local_name is None or xml_local_name(child.tag) == local_name)
    ]


def iter_descendants(element: ET.Element | None, local_name: str) -> list[ET.Element]:
    if element is None:
        return []
    return [
        node
        for node in element.iter()
        if isinstance(node.tag, str) and xml_local_name(node.tag) == local_name
    ]


def orcid_identity(value: str) -> tuple[str, str] | None:
    match = re.fullmatch(
        r"(?:https?://orcid\.org/)?(\d{4}-\d{4}-\d{4}-\d{3}[\dX])", value
    )
    if not match:
        return None
    url = value if value.startswith("http") else f"https://orcid.org/{value}"
    return url, match[1]


def render_inline_text(
    element: ET.Element | None,
    *,
    skip_local_names: set[str] | None = None,
    source_url: str = "",
) -> str:
    """Plain metadata fields use the same inline reader as their article."""
    if element is None:
        return ""
    from ..extraction.rich_text import read_inline
    from ..extraction.source_ledger import current_sources
    from ..models.segments import inline_text

    inputs = current_sources.get()
    resolve = inputs.registry.resolve if inputs and inputs.registry else None
    fields = read_inline(element, source_url=source_url, skip_children=skip_local_names)
    return inline_text(fields, resolve)


def xml_conversion_diagnostics(
    sources: DocumentSources,
) -> tuple[SemanticLosses, list[str]]:
    """Report each table part and formula once, including formulas inside cells."""
    from ..extraction.table_parts import render_table_warning
    from ..formula.validation import capture_formula_diagnostics
    from ..models.schema import SemanticLosses

    assert sources.registry is not None
    losses = SemanticLosses()
    notes: list[str] = []
    for obj in sources.registry.objects.values():
        if obj.kind != "table":
            continue
        if not obj.parts and obj.table_body_status == "missing":
            losses.table_semantic_loss_count += 1
        for part in obj.parts:
            if part.status == "unresolved":
                losses.table_layout_degraded_count += 1
            elif part.status == "missing":
                losses.table_semantic_loss_count += 1
            else:
                continue
            notes.append(
                f"- {obj.label or obj.source_anchor} {render_table_warning(part)}"
            )
    for status, note in sources.formula_diagnostics:
        losses.formula_fallback_count += int(status == "fallback")
        losses.formula_missing_count += int(status == "missing")
        if message := normalize_text(note):
            notes.append(f"- {message}")
    capture_formula_diagnostics(losses)
    return losses, list(dict.fromkeys(notes))

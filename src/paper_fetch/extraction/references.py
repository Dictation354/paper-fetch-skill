"""Create a bibliography item at its source, keeping visible labels separate from DOI targets."""

from __future__ import annotations

from dataclasses import replace
from typing import Any
from urllib.parse import quote

from ..markdown.inline_tokens import link_destination
from ..models.segments import Paragraph, Segment, SourceRef, Text, segment_text
from ..publisher_identity import doi_field_path, normalize_doi
from ..redaction import redact_prose, redact_url_parameters
from .source_ledger import current_sources


def reference_entry(
    blocks: tuple[Segment, ...],
    *,
    source: SourceRef,
    label: str = "",
    doi: str | None = None,
    raw_identifier: str | None = None,
    title: str | None = None,
    year: str | None = None,
) -> dict[str, Any]:
    # DOI controls can carry a signed resolver URL in an attribute. The
    # public raw field keeps its spelling minus transfer credentials.
    if raw_identifier:
        raw_identifier = redact_url_parameters(raw_identifier)
    if doi:
        doi = redact_url_parameters(doi)
    if label and blocks:
        label = redact_prose(label)
        marker = label + "." if label.isdecimal() else label
        prefix = Text(replace(source, role="reference_label"), marker + " ")
        first = blocks[0]
        if isinstance(first, Paragraph):
            blocks = (replace(first, content=(prefix, *first.content)), *blocks[1:])
        else:
            blocks = (Paragraph(source, (prefix,)), *blocks)
    inputs = current_sources.get()
    resolve = inputs.registry.resolve if inputs and inputs.registry else None
    target = doi
    if doi and raw_identifier:
        field = doi_field_path(raw_identifier)
        if ("#" in field or any(c.isspace() for c in field)) and normalize_doi(
            field
        ) == doi:
            # A hash decoded from the DOI path belongs to the identifier,
            # even when it spells part of a literal character reference.
            target = quote(field, safe="/()") if "#" in field else field
    return dict(
        raw="\n\n".join(segment_text(s, resolve) for s in blocks),
        segments=blocks,
        label=label or None,
        raw_identifier=raw_identifier or doi or None,
        canonical_doi=doi or None,
        rendered_target=link_destination("https://doi.org/" + target)
        if target
        else None,
        doi=doi or None,
        title=redact_prose(title) if title else None,
        year=year or None,
    )

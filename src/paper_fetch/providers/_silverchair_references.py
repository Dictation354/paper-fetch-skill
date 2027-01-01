"""Read formatted Silverchair bibliography items before removing their DOM controls."""

from typing import Any

from bs4 import Tag

from ..extraction.references import reference_entry
from ..extraction.rich_text import read_blocks, read_inline, source_ref
from ..models.segments import Paragraph, Text
from ._html_references import _reference_year
from ._reference_doi import reference_doi, reference_doi_match


def citation_identifier(citation: Tag) -> str:
    """Read the publisher's DOI before removing bibliography search controls."""
    for raw in [
        str(citation.get("data-doi") or ""),
        *(str(a["href"]) for a in citation.select("a[href]")),
    ]:
        if "(issn)" not in raw.casefold() and reference_doi(raw, structured=True):
            return raw
    return ""


def citation_entry(
    citation: Tag, source_url: str, *, raw_id: str, label: str | None = None
) -> dict[str, Any] | None:
    ref = source_ref(citation, "reference")
    plain = citation.get_text(" ", strip=True)
    doi = reference_doi(raw_id, structured=True)
    if doi is None and (match := reference_doi_match(plain)):
        raw_id = match[0]
        doi = reference_doi(plain)
    year = citation.select_one(".year")
    title = citation.select_one(".article-title")
    # The HTML parser closes the publisher's compatibility paragraph at
    # the first block-form citation field, sometimes just before the year.
    for wrapper in citation.select(":scope > p.mixed-citation-compatibility"):
        if following := wrapper.find_next_sibling():
            if following.name == "div" and following.get("class"):
                wrapper.name = "span"
    for field in citation.select("div"):
        field.name = "span"
    if citation.find(["p", "ol", "ul", "pre", "table"]):
        blocks = read_blocks(citation, ref, source_url=source_url)
    else:
        fields = read_inline(citation, ref, source_url=source_url)
        blocks = (Paragraph(ref, fields),) if fields else ()
    if not blocks:
        return None
    return reference_entry(
        blocks,
        source=ref,
        label=label or "",
        doi=doi,
        raw_identifier=raw_id or None,
        title=title.get_text(" ", strip=True) if title else None,
        year=year.get_text(strip=True) if year else _reference_year(citation, plain),
    )


def meta_reference(meta: Tag, fields: dict[str, Any]) -> dict[str, Any]:
    ref = source_ref(meta, "reference")
    identifier = fields.get("doi")
    return reference_entry(
        (Paragraph(ref, (Text(ref, fields["raw"]),)),),
        source=ref,
        label=fields.get("label") or "",
        doi=reference_doi(identifier, structured=True) if identifier else None,
        raw_identifier=identifier,
        title=fields.get("title"),
        year=fields.get("year"),
    )

"""Bibliography fields on AMS full-text pages."""

from __future__ import annotations

from ..extraction.markdown_render.sections import render_retained_text_from_html
from ..utils import normalize_text
from ._html_references import _reference_doi, _reference_label, _reference_year
from ._reference_doi import reference_doi

_REFERENCE_REGION = ".refSection, section[role=doc-bibliography], #bibliography"


def take_references(scope, *, source_url: str) -> list[dict[str, str | None]]:
    references: list[dict[str, str | None]] = []
    for bib in scope.select(f"{_REFERENCE_REGION}, section[data-title=References]"):
        if not bib.css.match(_REFERENCE_REGION) and not bib.select_one(
            ".refList .reference, .biblioentry .citation-content"
        ):
            # The plain article template also exposes a direct, numbered
            # bibliography. In the research body the same title can head a list.
            if not (
                scope.name == "article"
                and bib.parent is scope
                and bib.select_one(":scope > ol > li")
            ):
                continue
        bib["data-paper-fetch-section-kind"] = "back_matter"
        for entry in bib.select(
            ".refList .reference > p.citationText, :scope > ol > li, "
            ".biblioentry .citation-content"
        ):
            for action in entry.select(".citationActions"):
                action.decompose()
            # JATS citation titles can be rendered as literal spans (mi, mo,
            # mover). Retain that source text when no MathML tree is supplied.
            for expression in entry.select("span.inline-formula:has(> span.math)"):
                if not expression.find("math"):
                    expression.replace_with(expression.get_text(" ", strip=True))
            raw = render_retained_text_from_html(entry, source_url=source_url)
            if raw:
                reference = {
                    "raw": raw,
                    "doi": _reference_doi(entry, include_text=False)
                    or reference_doi(entry.get_text(" ", strip=True)),
                    "year": _reference_year(entry, raw),
                }
                if entry.name == "li":
                    reference["label"] = _reference_label(
                        entry, fallback_index=len(references) + 1
                    )
                references.append(reference)
                entry.decompose()
        for action in bib.select(".reference > .citationActions"):
            action.decompose()
        for listing in bib.select(".refList li, :scope > ol, ul.refList"):
            if not listing.get_text(strip=True):
                listing.decompose()
        h = bib.find(["h2", "h3"], recursive=False)
        if h and bib.get_text(strip=True) == h.get_text(strip=True):
            h.decompose()
    return references


def meta_references(soup) -> list[dict[str, str | None]]:
    return [
        {"raw": raw}
        for node in soup.select("meta[name=citation_reference]")
        if (raw := normalize_text(node.get("content")))
    ]

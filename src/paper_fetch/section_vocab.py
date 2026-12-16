"""Shared section-heading vocabularies without extraction/runtime imports."""

from __future__ import annotations

MARKDOWN_ABSTRACT_HEADINGS = frozenset(
    {
        "abstract",
        "structured abstract",
        "summary",
        "resumo",
        "resumen",
        "resume",
        "résumé",
        "zusammenfassung",
    }
)
SIGNIFICANCE_ABSTRACT_HEADINGS = frozenset({"significance", "significance statement"})


__all__ = [
    "MARKDOWN_ABSTRACT_HEADINGS",
    "SIGNIFICANCE_ABSTRACT_HEADINGS",
]

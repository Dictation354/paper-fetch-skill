"""Normalize journal titles for deterministic list matching."""

from __future__ import annotations

import re
import unicodedata

PUNCT_TRANSLATION = str.maketrans(
    {
        "-": " ",
        "_": " ",
        "/": " ",
        "\\": " ",
        ":": " ",
        ";": " ",
        ",": " ",
        ".": " ",
        "(": " ",
        ")": " ",
        "[": " ",
        "]": " ",
        "{": " ",
        "}": " ",
        "'": " ",
        '"': " ",
        "’": " ",
        "“": " ",
        "”": " ",
    }
)


def normalize_journal_name(value: str | None) -> str:
    """Return a lowercase, punctuation-light journal title."""
    if not value:
        return ""

    normalized = unicodedata.normalize("NFKC", value)
    normalized = normalized.lower()
    normalized = normalized.replace("&", " and ")
    normalized = normalized.translate(PUNCT_TRANSLATION)
    normalized = re.sub(r"[^a-z0-9\s]+", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized.strip()

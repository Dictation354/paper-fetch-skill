"""Language hints from explicit HTML attributes."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from ...utils import normalize_text

EXPLICIT_LANGUAGE_ATTRS = (
    "lang",
    "xml:lang",
    "data-lang",
    "data-lang-of",
    "hreflang",
    "lang-name",
)
LANGUAGE_CODE_PATTERN = re.compile(r"^[a-z]{2,3}(?:[-_][a-z0-9]{2,8})*$")
LANGUAGE_TOKENS = {
    "de": "de",
    "deutsch": "de",
    "en": "en",
    "eng": "en",
    "english": "en",
    "es": "es",
    "espanol": "es",
    "español": "es",
    "fr": "fr",
    "francais": "fr",
    "français": "fr",
    "it": "it",
    "italiano": "it",
    "ja": "ja",
    "jp": "ja",
    "japanese": "ja",
    "ko": "ko",
    "korean": "ko",
    "pt": "pt",
    "portugues": "pt",
    "portuguese": "pt",
    "português": "pt",
    "ru": "ru",
    "russian": "ru",
    "zh": "zh",
    "chinese": "zh",
}


def _fold_language_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    return "".join(
        char for char in normalized if not unicodedata.combining(char)
    ).lower()


def html_node_language_hint(node: Any) -> str | None:
    attrs = getattr(node, "attrs", None) or {}
    for key in EXPLICIT_LANGUAGE_ATTRS:
        if key not in attrs:
            continue
        value = attrs[key]
        items = value if isinstance(value, (list, tuple, set)) else (value,)
        for item in items:
            folded = _fold_language_text(normalize_text(str(item or ""))).replace(
                "_", "-"
            )
            if hint := LANGUAGE_TOKENS.get(folded):
                return hint
            if LANGUAGE_CODE_PATTERN.fullmatch(folded):
                return folded.split("-", 1)[0]
    return None

"""Token estimation and budget helpers."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from ..utils import normalize_text
from .markdown import normalize_markdown_text
from .schema import (
    TRUNCATION_WARNING,
    MaxTokensMode,
    Reference,
    Section,
    TokenEstimateBreakdown,
)
from .sections import BODY_SECTION_EXCLUDED_KINDS, combine_abstract_text


def estimate_tokens(text: str) -> int:
    normalized = normalize_markdown_text(text)
    return estimate_normalized_tokens(normalized)


def estimate_normalized_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4))


def truncate_text_to_tokens(text: str, token_budget: int) -> str:
    if token_budget <= 0:
        return ""
    normalized = normalize_markdown_text(text)
    if estimate_normalized_tokens(normalized) <= token_budget:
        return normalized
    max_chars = max(32, token_budget * 4)
    truncated = normalized[:max_chars].rstrip(" ,;:\n")
    if len(truncated) < len(normalized):
        truncated += "..."
    return truncated


def normalize_token_budget(max_tokens: MaxTokensMode) -> tuple[float, bool]:
    if max_tokens == "full_text":
        return math.inf, True
    return float(max_tokens), False


def coerce_token_estimate_breakdown(
    value: TokenEstimateBreakdown | Mapping[str, Any] | None,
) -> TokenEstimateBreakdown:
    if isinstance(value, TokenEstimateBreakdown):
        return value
    if isinstance(value, Mapping):
        return TokenEstimateBreakdown(
            abstract=int(value.get("abstract") or 0),
            body=int(value.get("body") or 0),
            refs=int(value.get("refs") or 0),
        )
    return TokenEstimateBreakdown()


def build_token_estimate_breakdown(
    *,
    abstract_text: str | None,
    sections: Sequence[Section],
    references: Sequence[Reference],
) -> TokenEstimateBreakdown:
    estimate = (
        estimate_normalized_tokens
        if any(s.structured for s in sections)
        else estimate_tokens
    )
    abstract = estimate(
        combine_abstract_text(abstract_text=abstract_text, sections=sections) or ""
    )
    body = estimate(
        "\n\n".join(
            text
            for section in sections
            if section.kind not in BODY_SECTION_EXCLUDED_KINDS
            and (text := section.prose)
        )
    )
    refs = estimate(
        "\n".join(
            text
            for reference in references
            for text in (reference.group_intro, normalize_text(reference.raw))
            if text
        )
    )
    return TokenEstimateBreakdown(abstract=abstract, body=body, refs=refs)


__all__ = [
    "TRUNCATION_WARNING",
    "build_token_estimate_breakdown",
    "coerce_token_estimate_breakdown",
    "estimate_normalized_tokens",
    "estimate_tokens",
    "normalize_token_budget",
    "truncate_text_to_tokens",
]

"""Classify page controls and notices for access assessment."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ...utils import normalize_text
from .availability_policy import AvailabilityContainerRules
from .semantics import (
    node_identity_text,
)
from .signals import (
    MARKDOWN_ACCESS_NOISE_LABELS,
    MARKDOWN_SHORT_ACCESS_GATE_TOKENS,
    contains_access_gate_text,
)

MARKDOWN_PREFIX_NOISE_TEXTS = (
    "skip to main content",
    "subscribe",
    *MARKDOWN_ACCESS_NOISE_LABELS,
)
MARKDOWN_SHORT_NOISE_TOKENS = MARKDOWN_SHORT_ACCESS_GATE_TOKENS
MARKDOWN_PROMO_MAX_WORDS = 16
MARKDOWN_PROMO_INTRO_PREFIXES = ("to ",)
MARKDOWN_PROMO_TERMINAL_CHARS = ",.:;!?([{)]}"


@dataclass(frozen=True)
class CleanupPolicy:
    name: str
    markdown_prefix_texts: tuple[str, ...] = MARKDOWN_PREFIX_NOISE_TEXTS
    markdown_short_tokens: tuple[str, ...] = MARKDOWN_SHORT_NOISE_TOKENS
    markdown_contains_tokens: tuple[str, ...] = ()


def count_words(text: str) -> int:
    return len(re.findall(r"\b\w+\b", text, flags=re.UNICODE))


def _count_sentences(text: str) -> int:
    return len(re.findall(r"[.!?]+(?:\s|$)", text))


def _strip_terminal_punctuation(text: str) -> str:
    return text.strip().strip(MARKDOWN_PROMO_TERMINAL_CHARS).strip()


def _has_terminal_promo_boundary(text: str, prefix_length: int) -> bool:
    remainder = text[prefix_length:].strip()
    if not remainder:
        return True
    return remainder[0] in MARKDOWN_PROMO_TERMINAL_CHARS


def looks_like_markdown_promo_line(line: str, *, policy: CleanupPolicy) -> bool:
    normalized = normalize_text(re.sub(r"^#+\s*", "", line)).lower()
    if not normalized or count_words(normalized) > MARKDOWN_PROMO_MAX_WORDS:
        return False
    if _count_sentences(normalized) > 1:
        return False
    stripped = _strip_terminal_punctuation(normalized)
    for token in policy.markdown_contains_tokens:
        if stripped == token:
            return True
        if normalized.startswith(token) and _has_terminal_promo_boundary(
            normalized,
            len(token),
        ):
            return True
        for intro_prefix in MARKDOWN_PROMO_INTRO_PREFIXES:
            introduced_token = f"{intro_prefix}{token}"
            if normalized.startswith(introduced_token) and _has_terminal_promo_boundary(
                normalized,
                len(introduced_token),
            ):
                return True
    return False


def _element_text(element: Any) -> str:
    return normalize_text(element.get_text(separator=" ", strip=True))


def _element_name(element: Any) -> str:
    return normalize_text(getattr(element, "name", "")).lower()


def should_drop_availability_node(
    element: Any,
    rules: AvailabilityContainerRules,
    *,
    browser_workflow: bool = False,
    matched_selector: str | None = None,
    is_mathml_script: bool = False,
) -> bool:
    if is_mathml_script:
        return False
    if matched_selector:
        return True

    element_name = _element_name(element)
    normalized_text = _element_text(element)
    node_identity = normalize_text(node_identity_text(element)).lower()

    if browser_workflow:
        if element_name in rules.browser_workflow_drop_tags:
            return True
        if contains_access_gate_text(normalized_text):
            return False
        if len(normalized_text) > 200:
            return False
        lowered = normalized_text.lower()
        return (
            any(token in node_identity for token in rules.drop_keywords)
            or normalized_text in rules.drop_texts
            or any(
                pattern in lowered
                for pattern in rules.browser_workflow_short_text_patterns
            )
        )

    return (
        any(token in node_identity for token in rules.drop_keywords)
        or normalized_text in rules.drop_texts
        or element_name in rules.drop_tags
    )

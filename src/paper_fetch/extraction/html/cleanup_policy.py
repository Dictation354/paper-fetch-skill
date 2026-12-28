"""Shared ownership and classification helpers for HTML cleanup rules."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ...utils import normalize_text
from .availability_policy import AvailabilityContainerRules
from .semantics import (
    looks_like_reference_anchor,
    node_identity_text,
)
from .signals import (
    MARKDOWN_ACCESS_NOISE_LABELS,
    MARKDOWN_SHORT_ACCESS_GATE_TOKENS,
    contains_access_gate_text,
)
from .ui_tokens import DOWNLOAD_PDF_LABEL

HTML_DROP_SELECTORS = (
    "nav",
    '[role="navigation"]',
    "button",
    "input",
    "select",
    "textarea",
)
HTML_EXACT_NOISE_TEXTS = frozenset(
    {
        "advertisement",
        "aims and scope",
        DOWNLOAD_PDF_LABEL,
        "rights and permissions",
        "save article",
        "submit manuscript",
        "view all journals",
        "view author publications",
        "view saved research",
        "search author on:",
        "search author on: pubmed google scholar",
        "get shareable link",
        "copy shareable link to clipboard",
    }
)
HTML_PREFIX_NOISE_TEXTS = ("skip to main content",)
HTML_NOISE_ATTR_TOKENS = (
    "advert",
    "cookie",
    "newsletter",
    "share",
    "toolbar",
    "related",
    "recommend",
    "metrics",
    "banner",
    "promo",
)
HTML_SEMANTIC_ATTRS = frozenset(
    {
        "alt",
        "aria-describedby",
        "aria-label",
        "aria-labelledby",
        "data-title",
        "title",
    }
)
MARKDOWN_EXACT_NOISE_TEXTS = frozenset(
    {
        *HTML_EXACT_NOISE_TEXTS,
        "menu",
        "home",
        "similar content being viewed by others",
    }
)
MARKDOWN_PREFIX_NOISE_TEXTS = HTML_PREFIX_NOISE_TEXTS + (
    "subscribe",
    *MARKDOWN_ACCESS_NOISE_LABELS,
)
MARKDOWN_SHORT_NOISE_TOKENS = MARKDOWN_SHORT_ACCESS_GATE_TOKENS
MARKDOWN_PROMO_MAX_WORDS = 16
MARKDOWN_PROMO_INTRO_PREFIXES = ("to ",)
MARKDOWN_PROMO_TERMINAL_CHARS = ",.:;!?([{)]}"

_HEADING_TAG_RE = re.compile(r"^h[1-6]$")


@dataclass(frozen=True)
class CleanupPolicy:
    name: str
    dom_drop_selectors: tuple[str, ...] = HTML_DROP_SELECTORS
    dom_exact_texts: frozenset[str] = HTML_EXACT_NOISE_TEXTS
    dom_prefix_texts: tuple[str, ...] = HTML_PREFIX_NOISE_TEXTS
    dom_attr_tokens: tuple[str, ...] = HTML_NOISE_ATTR_TOKENS
    extraction_cleanup_selectors: tuple[str, ...] = ()
    markdown_exact_texts: frozenset[str] = MARKDOWN_EXACT_NOISE_TEXTS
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


def _attr_tokens(element: Any) -> list[str]:
    tokens: list[str] = []
    for key, value in (getattr(element, "attrs", None) or {}).items():
        key_name = str(key).lower()
        if key_name in {"href", "src", "srcset"} or key_name in HTML_SEMANTIC_ATTRS:
            continue
        if isinstance(value, str):
            tokens.append(value.lower())
        elif isinstance(value, list):
            tokens.extend(str(item).lower() for item in value)
    return tokens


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


def should_drop_html_element(
    element: Any,
    *,
    policy: CleanupPolicy,
) -> bool:
    # Text and attribute hints can refine a known action control. Neither
    # identifies article prose, an object or its ancestors as page chrome.
    if element.get("role") != "button" and not (
        element.name == "a"
        and str(element.get("href") or "").lower().startswith("javascript:")
    ):
        return False
    element_name = _element_name(element)
    normalized_text = _element_text(element)

    if (
        not normalized_text
        or _HEADING_TAG_RE.match(element_name)
        or looks_like_reference_anchor(element)
    ):
        return False

    has_heading_descendant = bool(element.find(_HEADING_TAG_RE))
    lowered = normalized_text.lower()
    if lowered in policy.dom_exact_texts:
        return True
    if any(lowered.startswith(prefix) for prefix in policy.dom_prefix_texts):
        if has_heading_descendant:
            return False
        if count_words(normalized_text) <= 40:
            return True
    attr_tokens = _attr_tokens(element)
    if attr_tokens:
        joined = " ".join(attr_tokens)
        return (
            any(token in joined for token in policy.dom_attr_tokens)
            and count_words(normalized_text) <= 80
        )
    return False


def should_drop_markdown_line(
    line: str,
    *,
    policy: CleanupPolicy,
) -> bool:
    normalized = normalize_text(re.sub(r"^#+\s*", "", line)).lower()
    if not normalized:
        return False
    if normalized in policy.markdown_exact_texts:
        return True
    if any(normalized.startswith(prefix) for prefix in policy.markdown_prefix_texts):
        return True
    if looks_like_markdown_promo_line(normalized, policy=policy):
        return True
    return (
        any(token in normalized for token in policy.markdown_short_tokens)
        and count_words(normalized) <= 16
    )

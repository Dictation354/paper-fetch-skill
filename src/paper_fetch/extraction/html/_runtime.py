"""Text metrics for full-text availability."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from ...extraction.html.cleanup_policy import (
    CleanupPolicy,
    count_words,
    looks_like_markdown_promo_line,
)
from ...extraction.html.front_matter import (
    ARTICLE_TYPE_FRONT_MATTER_PREFIXES,
    COMMON_FRONT_MATTER_LINE_PATTERNS,
)
from ...extraction.html.section_scan import SectionScanState
from ...extraction.html.semantics import (
    coerce_html_section_hints,
    markdown_heading_category,
    match_next_html_section_hint,
    parse_markdown_heading,
)
from ...extraction.html.signals import (
    standalone_access_notice,
)
from ...models.markdown import normalize_markdown_text
from ...publisher_identity import extract_doi as extract_doi_from_text
from ...publisher_identity import normalize_doi
from ...utils import normalize_text
from .provider_rules import (
    COMMON_FRONT_MATTER_FOOTER_PREFIXES,
    cleanup_policy_for_profile,
    provider_html_rules,
)

# Publication-watermark heuristic only: these English masthead nouns are used
# after short/title-like guards and are not a general language or NER list.
FRONT_MATTER_PUBLICATION_KEYWORDS = {
    "advances",
    "bulletin",
    "communications",
    "journal",
    "journals",
    "letters",
    "proceedings",
    "reports",
    "review",
    "reviews",
    "sciences",
    "transactions",
}
PUBLICATION_WATERMARK_PUNCTUATION = ".:;!?。！？"
PUBLICATION_WATERMARK_CONNECTORS = {"and", "of", "the", "&"}
PUBLICATION_WATERMARK_MAX_LENGTH = 64
PUBLICATION_WATERMARK_MAX_TOKENS = 5
FRONT_MATTER_BYLINE_CONNECTORS = {
    "and",
    "&",
    "et",
    "al",
    "the",
    "de",
    "del",
    "van",
    "von",
}
FRONT_MATTER_BYLINE_MAX_LENGTH = 96
FRONT_MATTER_BYLINE_MAX_WORDS = 10


def _canonical_text(value: str) -> str:
    return re.sub(r"[\W_]+", "", normalize_text(value).lower(), flags=re.UNICODE)


def _split_markdown_blocks(markdown_text: str) -> list[str]:
    return [
        block.strip("\r\n")
        for block in re.split(r"\n\s*\n", markdown_text)
        if normalize_text(block)
    ]


def _heading_text(block: str) -> str | None:
    heading_info = parse_markdown_heading(block)
    return heading_info[1] if heading_info is not None else None


def _strip_title_heading(markdown_text: str, title: str) -> str:
    normalized_title = normalize_text(title)
    if not normalized_title:
        return markdown_text
    return re.sub(
        rf"^#\s*{re.escape(normalized_title)}\s*(?:\n+|$)",
        "",
        markdown_text,
        count=1,
        flags=re.IGNORECASE,
    )


def _looks_like_access_block(
    text: str,
    *,
    rules: CleanupPolicy | None = None,
) -> bool:
    lowered = normalize_text(text).lower()
    if not lowered:
        return False
    cleanup_rules = rules or cleanup_policy_for_profile()
    if standalone_access_notice(lowered):
        return True
    if any(prefix in lowered for prefix in cleanup_rules.markdown_prefix_texts):
        return True
    return lowered.rstrip(".") in cleanup_rules.markdown_short_tokens


def _looks_like_promo_block(text: str, *, rules: CleanupPolicy) -> bool:
    lowered = normalize_text(text).lower()
    if not lowered:
        return False
    return looks_like_markdown_promo_line(lowered, policy=rules)


def _looks_like_caption_block(text: str) -> bool:
    lowered = normalize_text(text).lower()
    return lowered.startswith("**figure") or lowered.startswith("**table")


def _looks_like_markdown_image_block(text: str) -> bool:
    return bool(re.match(r"^!\[[^\]]*\]\([^)]+\)$", normalize_text(text)))


def _looks_like_equation_label_block(text: str) -> bool:
    return normalize_text(text).lower().startswith("**equation")


def _front_matter_publication_keywords(noise_profile: str | None) -> set[str]:
    return {
        *FRONT_MATTER_PUBLICATION_KEYWORDS,
        *provider_html_rules(noise_profile).front_matter.publication_keywords,
    }


def _publication_watermark_label_tokens(text: str) -> tuple[str, ...]:
    """Return tokens only for short publication masthead labels, not prose."""
    normalized = normalize_text(text)
    if not normalized or len(normalized) > PUBLICATION_WATERMARK_MAX_LENGTH:
        return ()
    if any(character in normalized for character in PUBLICATION_WATERMARK_PUNCTUATION):
        return ()
    tokens = tuple(normalized.split())
    if not tokens or len(tokens) > PUBLICATION_WATERMARK_MAX_TOKENS:
        return ()
    if normalized.upper() == normalized:
        return tokens
    if all(
        token[:1].isupper() or token.lower() in PUBLICATION_WATERMARK_CONNECTORS
        for token in tokens
    ):
        return tokens
    return ()


def _looks_like_publication_watermark(
    text: str,
    *,
    noise_profile: str | None = None,
) -> bool:
    normalized = normalize_text(text)
    tokens = _publication_watermark_label_tokens(normalized)
    if not tokens:
        return False
    lowered_tokens = [token.lower().strip("&") for token in tokens]
    publication_keywords = _front_matter_publication_keywords(noise_profile)
    return any(token in publication_keywords for token in lowered_tokens)


def _is_author_name_token(token: str) -> bool:
    cleaned = token.strip(" ,;:()[]{}")
    if not cleaned:
        return True
    lowered = cleaned.rstrip(".").lower()
    if lowered in FRONT_MATTER_BYLINE_CONNECTORS:
        return True
    if re.fullmatch(r"(?:[A-Z]\.)+", cleaned):
        return True
    return cleaned[:1].isupper()


def _looks_like_front_matter_byline(text: str) -> bool:
    normalized = normalize_text(text)
    if not normalized.lower().startswith("by "):
        return False
    byline = normalized[3:].strip()
    if not byline or len(normalized) > FRONT_MATTER_BYLINE_MAX_LENGTH:
        return False
    if count_words(byline) > FRONT_MATTER_BYLINE_MAX_WORDS:
        return False
    sentence_text = re.sub(r"\b[A-Z]\.", "A", byline)
    if len(re.findall(r"[.!?。！？]", sentence_text)) > 1:
        return False
    if re.search(r"[.!?。！？]\s+\S", sentence_text):
        return False
    tokens = [part for token in byline.split() for part in token.split("-")]
    return any(_is_author_name_token(token) for token in tokens) and all(
        _is_author_name_token(token) for token in tokens
    )


def _looks_like_front_matter_block(
    text: str,
    *,
    title: str | None = None,
    noise_profile: str | None = None,
    allow_byline: bool = False,
) -> bool:
    normalized = normalize_text(text)
    lowered = normalized.lower()
    if not normalized:
        return True
    if title and lowered == normalize_text(title).lower():
        return True
    if title:
        compact_text = re.sub(r"\s+", "", lowered)
        compact_title = re.sub(r"\s+", "", normalize_text(title).lower())
        if compact_title and compact_text.endswith(compact_title):
            for prefix in ARTICLE_TYPE_FRONT_MATTER_PREFIXES:
                if compact_text.startswith(re.sub(r"\s+", "", prefix)):
                    return True
    if any(
        lowered.startswith(prefix) for prefix in COMMON_FRONT_MATTER_FOOTER_PREFIXES
    ):
        return True
    if allow_byline and _looks_like_front_matter_byline(normalized):
        return True
    if any(pattern.match(normalized) for pattern in COMMON_FRONT_MATTER_LINE_PATTERNS):
        return True
    return lowered in provider_html_rules(
        noise_profile
    ).front_matter.exact_texts or _looks_like_publication_watermark(
        normalized,
        noise_profile=noise_profile,
    )


def _filtered_body_blocks(
    markdown_text: str,
    metadata: Mapping[str, Any],
    *,
    section_hints: Any = None,
    noise_profile: str | None = None,
) -> dict[str, Any]:
    candidate = normalize_markdown_text(markdown_text)
    title = normalize_text(str(metadata.get("title") or ""))
    if title:
        candidate = _strip_title_heading(candidate, title)
    abstract = normalize_text(str(metadata.get("abstract") or ""))
    abstract_canonical = _canonical_text(abstract)
    blocks = _split_markdown_blocks(candidate)
    coerced_section_hints = coerce_html_section_hints(section_hints)
    cleanup_rules = cleanup_policy_for_profile(noise_profile)
    filtered_blocks: list[str] = []
    abstract_blocks: list[str] = []
    body_heading_count = 0
    body_block_count = 0
    state = SectionScanState(
        enabled_states=frozenset(
            {
                "body",
                "abstract",
                "back_matter",
                "front_matter",
                "data_availability",
                "auxiliary",
            }
        )
    )
    in_formula = False
    section_hint_index = 0

    for block in blocks:
        heading = _heading_text(block)
        if heading is not None:
            normalized_heading = normalize_text(heading).lower().strip(" :")
            if title and normalized_heading == normalize_text(title).lower():
                continue
            matched_hint, next_hint_index = match_next_html_section_hint(
                coerced_section_hints, section_hint_index, heading
            )
            if matched_hint is not None:
                section_hint_index = next_hint_index
            category = markdown_heading_category(
                heading,
                title=title or None,
                section_hint_kind=matched_hint["kind"]
                if matched_hint is not None
                else None,
            )
            if category in {
                "abstract",
                "auxiliary",
                "front_matter",
                "references_or_back_matter",
                "data_availability",
                "code_availability",
            }:
                state.transition(category, is_heading=True)
                continue
            state.transition("body_heading", is_heading=True)
            filtered_blocks.append(block)
            body_heading_count += 1
            continue

        normalized_block = normalize_text(block)
        block_canonical = _canonical_text(normalized_block)
        if normalized_block == "$$":
            in_formula = not in_formula
            continue
        if state.in_abstract:
            if normalized_block:
                abstract_blocks.append(normalized_block)
            continue
        if state.in_skipped_section() or in_formula:
            continue
        if (
            _looks_like_access_block(normalized_block, rules=cleanup_rules)
            or _looks_like_promo_block(normalized_block, rules=cleanup_rules)
            or _looks_like_markdown_image_block(normalized_block)
            or _looks_like_caption_block(normalized_block)
            or _looks_like_equation_label_block(normalized_block)
            or _looks_like_front_matter_block(
                normalized_block,
                title=title or None,
                noise_profile=noise_profile,
                allow_byline=(body_heading_count == 0 and body_block_count == 0),
            )
        ):
            continue
        if (
            abstract_canonical
            and block_canonical
            and block_canonical == abstract_canonical
        ):
            abstract_blocks.append(normalized_block)
            continue
        filtered_blocks.append(block)
        body_block_count += 1

    body_text = normalize_markdown_text("\n\n".join(filtered_blocks))
    abstract_text = normalize_markdown_text("\n\n".join(abstract_blocks)) or abstract
    return {
        "body_text": body_text,
        "abstract_text": abstract_text,
        "body_heading_count": body_heading_count,
        "body_block_count": body_block_count,
        "has_abstract": bool(state.abstract_seen or abstract_text),
    }


def body_metrics(
    markdown_text: str,
    metadata: Mapping[str, Any],
    *,
    section_hints: Any = None,
    noise_profile: str | None = None,
) -> dict[str, Any]:
    filtered = _filtered_body_blocks(
        markdown_text,
        metadata,
        section_hints=section_hints,
        noise_profile=noise_profile,
    )
    return _body_metrics_from_blocks(filtered, metadata)


def _body_metrics_from_blocks(
    filtered: Mapping[str, Any], metadata: Mapping[str, Any]
) -> dict[str, Any]:
    candidate = filtered["body_text"]
    char_count = len(candidate)
    word_count = count_words(candidate)
    cjk_chars = sum(1 for char in candidate if "\u4e00" <= char <= "\u9fff")
    cjk_ratio = (cjk_chars / char_count) if char_count else 0.0
    has_doi = bool(
        normalize_doi(str(metadata.get("doi") or ""))
        or extract_doi_from_text(candidate)
    )
    abstract_text = normalize_text(filtered["abstract_text"])
    abstract_word_count = count_words(abstract_text)
    abstract_char_count = len(abstract_text)
    body_to_abstract_ratio = (
        word_count / max(abstract_word_count, 1)
        if abstract_word_count
        else (float(word_count) if word_count else 0.0)
    )
    return {
        "text": candidate,
        "char_count": char_count,
        "word_count": word_count,
        "cjk_chars": cjk_chars,
        "cjk_ratio": cjk_ratio,
        "has_doi": has_doi,
        "body_block_count": int(filtered["body_block_count"]),
        "body_heading_count": int(filtered["body_heading_count"]),
        "abstract_text": abstract_text,
        "abstract_word_count": abstract_word_count,
        "abstract_char_count": abstract_char_count,
        "has_abstract": bool(filtered["has_abstract"]),
        "body_to_abstract_ratio": body_to_abstract_ratio,
    }


def body_metrics_are_sufficient(
    metrics: Mapping[str, Any], provider: str | None
) -> bool:
    from ...provider_catalog import provider_body_text_thresholds

    thresholds = provider_body_text_thresholds(provider)
    if metrics["char_count"] < thresholds.short_body_min_chars:
        return False
    has_body_structure = (
        metrics["body_block_count"] >= 2 or metrics["body_heading_count"] >= 1
    )
    if (
        metrics["cjk_chars"] >= thresholds.cjk_min_chars
        and metrics["cjk_ratio"] >= thresholds.cjk_min_ratio
    ):
        if has_body_structure:
            return True
        return (
            metrics["body_block_count"] == 1
            and (
                not metrics["has_abstract"]
                or float(metrics.get("body_to_abstract_ratio") or 0.0) >= 1.5
            )
            and metrics["cjk_chars"] >= thresholds.single_block_min_cjk_chars
        )
    if metrics["word_count"] < thresholds.short_body_min_words:
        return False
    if has_body_structure:
        return True
    return (
        metrics["body_block_count"] == 1
        and metrics["word_count"] >= thresholds.single_block_min_words
        and (
            not metrics["has_abstract"]
            or float(metrics.get("body_to_abstract_ratio") or 0.0) >= 1.5
        )
    )

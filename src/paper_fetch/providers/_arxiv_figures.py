"""arXiv figures."""

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ..common_patterns import EXTENDED_DATA_FIGURE_LABEL
from ..utils import normalize_text

_ARXIV_FIGURE_CAPTION_LABEL_PATTERN = re.compile(
    rf"^(?P<label>(?:Figure|Fig\.?|{re.escape(EXTENDED_DATA_FIGURE_LABEL)}\.?)\s+\d+[A-Za-z]?)[.:]?\s*(?P<caption>.*)$",
    flags=re.IGNORECASE,
)
_ARXIV_FIGURE_ID_PATTERN = re.compile(
    r"(?:^|[.])F(?P<number>\d+[A-Za-z]?(?:\.\d+[A-Za-z]?)?)(?=$|[.])",
    flags=re.IGNORECASE,
)


def _asset_candidate_urls(asset: Mapping[str, Any]) -> set[str]:
    return {
        normalized
        for normalized in (
            normalize_text(str(asset.get(field) or ""))
            for field in (
                "url",
                "full_size_url",
                "preview_url",
                "download_url",
                "original_url",
                "link",
            )
        )
        if normalized
    }


def _arxiv_figure_label_from_text(text: str) -> str:
    normalized = normalize_text(str(text or "").replace("\n", " "))
    match = _ARXIV_FIGURE_CAPTION_LABEL_PATTERN.match(normalized)
    if match is None:
        return ""
    raw_label = normalize_text(match.group("label"))
    number_match = re.search(r"(\d+[A-Za-z]?)$", raw_label)
    if number_match is None:
        return raw_label.rstrip(".:")
    if raw_label.lower().startswith(EXTENDED_DATA_FIGURE_LABEL.lower()):
        return f"{EXTENDED_DATA_FIGURE_LABEL}. {number_match.group(1)}"
    return f"Figure {number_match.group(1)}"


def _arxiv_figure_label_from_dom_id(dom_id: Any) -> str:
    normalized = normalize_text(str(dom_id or ""))
    match = _ARXIV_FIGURE_ID_PATTERN.search(normalized)
    if match is None:
        return ""
    return f"Figure {match.group('number')}"


def _caption_match_text(value: Any) -> str:
    normalized = normalize_text(str(value or "")).lower()
    normalized = re.sub(r"^\*\*([^*]+)\*\*", r"\1", normalized)
    match = _ARXIV_FIGURE_CAPTION_LABEL_PATTERN.match(normalized)
    if match is not None:
        normalized = normalize_text(match.group("caption")).lower()
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized)
    return normalize_text(normalized)


def _caption_similarity(left: Any, right: Any) -> int:
    left_text = _caption_match_text(left)
    right_text = _caption_match_text(right)
    if not left_text or not right_text:
        return 0
    from rapidfuzz import fuzz

    # A short generic caption contained in a longer one is not object identity.
    return int(fuzz.token_sort_ratio(left_text, right_text))


def _match_source_figures_to_html_placeholders(
    placeholders: Sequence[Mapping[str, Any]],
    source_figures: Sequence[Mapping[str, Any]],
) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
    matches: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    for placeholder in placeholders:
        # A member may legitimately occur in several HTML figures. Match identity,
        # not the position in a source archive (whose TeX order can differ).
        paths = {
            urllib.parse.unquote(urllib.parse.urlsplit(url).path).lstrip("/")
            for url in _asset_candidate_urls(placeholder)
        }
        candidates = [
            figure
            for figure in source_figures
            if (path := str(figure.get("source_path") or "").lstrip("./"))
            and any(value == path or value.endswith("/" + path) for value in paths)
        ]
        if not candidates:
            # Caption-only recovery is reserved for missing/generated HTML URLs.
            # A known filename must never be reassigned to an unrelated member.
            named_image = any(
                not re.fullmatch(r"x\d+", Path(path).stem) for path in paths
            )
            if not named_image:
                candidates = [
                    figure
                    for figure in source_figures
                    if _caption_similarity(
                        placeholder.get("caption"), figure.get("caption")
                    )
                    >= 90
                ]
        by_path = {str(figure.get("source_path")): figure for figure in candidates}
        matched = next(iter(by_path.values())) if len(by_path) == 1 else None
        matches.append((dict(placeholder), dict(matched) if matched else None))
    return matches

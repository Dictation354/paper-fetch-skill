"""arXiv figures."""

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ..common_patterns import EXTENDED_DATA_FIGURE_LABEL
from ..extraction.html import assets as html_assets
from ..extraction.html.shared import source_selector
from ..utils import normalize_text
from ._arxiv_html import BeautifulSoup
from ._arxiv_parsing import ARXIV_HTML_PARSER
from ._asset_retry import AssetRetryPolicy, is_retryable_asset_failure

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


def _arxiv_asset_retry_key(asset: Mapping[str, Any]) -> tuple[Any, ...]:
    if key := asset.get("anchor_key"):
        return (key,)
    return (
        tuple(sorted(_asset_candidate_urls(asset))),
        normalize_text(str(asset.get("heading") or "")),
        normalize_text(str(asset.get("caption") or "")),
    )


def _arxiv_asset_matches_failure(
    asset: Mapping[str, Any], failure: Mapping[str, Any]
) -> bool:
    if asset.get("anchor_key") and failure.get("anchor_key"):
        return asset["anchor_key"] == failure["anchor_key"]
    failure_url = normalize_text(
        str(failure.get("source_url") or failure.get("url") or "")
    )
    if failure_url and failure_url in _asset_candidate_urls(asset):
        return True
    failure_heading = normalize_text(str(failure.get("heading") or ""))
    asset_heading = normalize_text(str(asset.get("heading") or ""))
    failure_caption = normalize_text(str(failure.get("caption") or ""))
    asset_caption = normalize_text(str(asset.get("caption") or ""))
    return bool(
        failure_heading
        and failure_heading == asset_heading
        and failure_caption == asset_caption
    )


ARXIV_ASSET_RETRY_POLICY = AssetRetryPolicy(
    key_fn=_arxiv_asset_retry_key,
    retryable_failure=is_retryable_asset_failure,
    failure_match=_arxiv_asset_matches_failure,
)


def _asset_has_download_candidate(asset: Mapping[str, Any]) -> bool:
    return bool(
        normalize_text(
            str(
                asset.get("url")
                or asset.get("full_size_url")
                or asset.get("preview_url")
                or asset.get("download_url")
                or asset.get("original_url")
                or asset.get("link")
                or ""
            )
        )
    )


def _extract_arxiv_html_assets(
    article_html: str, source_url: str
) -> list[dict[str, Any]]:
    soup = BeautifulSoup(article_html, ARXIV_HTML_PARSER)
    graphics = soup.select("img[data-arxiv-graphic]")
    if graphics or soup.select_one("figure img"):
        for index, image in enumerate(soup.find_all("img")):
            image["data-paper-fetch-order"] = str(index)
        article_html = str(soup)
    assets = [
        _postprocess_arxiv_html_asset(item)
        for item in html_assets.extract_figure_assets(article_html, source_url)
        if item.get("kind") == "figure" and _asset_has_download_candidate(item)
    ]
    by_order = {item["source_order"]: item for item in assets if "source_order" in item}
    for figure in soup.select("figure"):
        panels = [
            img
            for img in figure.select("img")
            if not img.find_parent("figcaption")
            and (
                img.find_parent("figure") is figure
                or (
                    "ltx_figure_panel" in img.find_parent("figure").get("class", [])
                    and img.find_parent("figure").find_parent("figure") is figure
                )
            )
        ]
        if len(panels) > 1:
            for img in panels:
                if child := by_order.get(str(img.get("data-paper-fetch-order"))):
                    child.update(
                        parent_anchor=source_selector(figure), parent_role="panel"
                    )
    for image in graphics:
        order = str(image["data-paper-fetch-order"])
        asset = by_order.get(order)
        if asset is None:
            # LaTeXML also places graphs directly inside a paragraph.
            asset = {
                "kind": "figure",
                "section": "body",
                "url": image["src"],
                "anchor_key": source_selector(image),
                "image_id": image.get("id"),
                "dom_id": image.get("id"),
                "heading": str(image.get("alt") or "Figure"),
                "caption": "",
                "source_order": order,
            }
            assets.append(asset)
        asset["source_kind"] = image["data-arxiv-graphic"]
        asset["full_size_url"] = image["src"]
    if graphics:
        assets.sort(key=lambda item: int(item["source_order"]))
    return assets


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


def _clean_arxiv_asset_caption(text: Any) -> str:
    return html_assets.clean_noisy_image_alt_text(str(text or "").replace("\n", " "))


def _postprocess_arxiv_html_asset(asset: Mapping[str, Any]) -> dict[str, Any]:
    result = dict(asset)
    caption = _clean_arxiv_asset_caption(result.get("caption"))
    heading = _clean_arxiv_asset_caption(result.get("heading")) or "Figure"
    short_heading = _arxiv_figure_label_from_text(
        caption
    ) or _arxiv_figure_label_from_text(heading)
    if not short_heading:
        short_heading = _arxiv_figure_label_from_dom_id(
            result.get("dom_id")
        ) or _arxiv_figure_label_from_dom_id(result.get("image_id"))
    result["heading"] = short_heading or heading
    result["caption"] = caption
    return result


def _caption_match_text(value: Any) -> str:
    normalized = normalize_text(str(value or "")).lower()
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

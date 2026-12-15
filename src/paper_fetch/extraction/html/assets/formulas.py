"""Formula image asset discovery helpers."""

from __future__ import annotations

import urllib.parse
from typing import Any

from bs4 import BeautifulSoup, Tag

from ..formula_rules import (
    FORMULA_IMAGE_ATTRS,
    FORMULA_IMAGE_SRCSET_ATTRS,
    FORMULA_IMAGE_URL_PATTERN,
    display_formula_nodes,
    formula_heading_for_image,
    formula_image_url_from_node,
    html_node_is_figure_asset_context,
    is_formula_container,
    looks_like_formula_image,
)
from ..parsing import choose_parser
from ..shared import source_selector
from .dom import _soup_attr_url


def formula_image_source(media: Tag, noise_profile: str | None = None) -> str:
    """Only an explicit formula object can establish a native bitmap."""
    owner = (
        next(
            (
                parent
                for parent in media.parents
                if is_formula_container(parent, noise_profile=noise_profile)
            ),
            media,
        )
        if media.name == "img"
        else media
    )
    expressions = (
        [owner]
        if owner.name == "math"
        else owner.select(
            "math, tex-math, script[type^='math/'], .mathjax-tex, [data-paper-fetch-mathml]"
        )
    )
    if expressions:
        populated = any(
            n.get_text(strip=True)
            or n.get("alttext")
            or n.get("data-paper-fetch-mathml")
            for n in expressions
        )
        return "structured" if populated else "unknown_image"
    if (
        media.name == "img"
        and is_formula_container(owner, noise_profile=noise_profile)
        and not owner.select_one("mjx-container, .MathJax")
        and not media.get("data-formula-source")
    ):
        return "native_image"
    return "unknown_image"


def _looks_like_formula_image(
    tag: Any,
    url: str,
    *,
    noise_profile: str | None = None,
) -> bool:
    if looks_like_formula_image(tag, url, noise_profile=noise_profile):
        return True
    if html_node_is_figure_asset_context(tag, noise_profile=noise_profile):
        return False
    if FORMULA_IMAGE_URL_PATTERN.search(url):
        return True
    if not isinstance(tag, Tag):
        return False
    return any(
        is_formula_container(node, noise_profile=noise_profile)
        for node in [tag, *list(tag.parents)[:5]]
    )


def _formula_heading_for_image(
    tag: Any,
    index: int,
    *,
    noise_profile: str | None = None,
) -> str:
    return formula_heading_for_image(tag, index, noise_profile=noise_profile)


def _formula_asset_candidate_nodes(
    soup: Any,
    *,
    noise_profile: str | None = None,
) -> list[Any]:
    candidates: list[Any] = []
    seen_nodes: set[int] = set()

    def add(node: Any) -> None:
        if not isinstance(node, Tag):
            return
        node_id = id(node)
        if node_id in seen_nodes:
            return
        seen_nodes.add(node_id)
        candidates.append(node)

    for image in soup.find_all("img"):
        add(image)
    for node in soup.find_all(True):
        if is_formula_container(node, noise_profile=noise_profile):
            add(node)
    for node in display_formula_nodes(soup, noise_profile=noise_profile):
        add(node)
    for node in soup.find_all(True):
        if not isinstance(node, Tag):
            continue
        if any(
            node.has_attr(attr)
            for attr in (*FORMULA_IMAGE_ATTRS, *FORMULA_IMAGE_SRCSET_ATTRS)
        ):
            add(node)
    return candidates


def extract_formula_assets(
    html_text: str,
    source_url: str,
    *,
    noise_profile: str | None = None,
) -> list[dict[str, str]]:

    soup = BeautifulSoup(html_text, choose_parser())
    assets: list[dict[str, str]] = []
    seen: set[str] = set()
    for node in _formula_asset_candidate_nodes(soup, noise_profile=noise_profile):
        if not isinstance(node, Tag):
            continue
        url = formula_image_url_from_node(node) or _soup_attr_url(
            node,
            *FORMULA_IMAGE_ATTRS,
            *FORMULA_IMAGE_SRCSET_ATTRS,
        )
        if not url or not _looks_like_formula_image(
            node,
            url,
            noise_profile=noise_profile,
        ):
            continue
        absolute_url = urllib.parse.urljoin(source_url, url)
        # A formula wrapper and its nested image describe one source object.
        media = next(
            (
                child
                for child in (node, *node.find_all(True))
                if _soup_attr_url(
                    child, *FORMULA_IMAGE_ATTRS, *FORMULA_IMAGE_SRCSET_ATTRS
                )
                == url
            ),
            None,
        )
        if media is None:
            continue
        key = source_selector(media)
        if key in seen:
            continue
        seen.add(key)
        heading = _formula_heading_for_image(
            node,
            len(assets) + 1,
            noise_profile=noise_profile,
        )
        assets.append(
            {
                "kind": "formula",
                "anchor_key": key,
                "formula_source": formula_image_source(media, noise_profile),
                **(
                    {"source_order": media["data-paper-fetch-order"]}
                    if media.has_attr("data-paper-fetch-order")
                    else {}
                ),
                "heading": heading,
                "caption": "",
                "url": absolute_url,
                "preview_url": absolute_url,
                "preview_accepted": "true",
                "section": "body",
            }
        )
    return assets


__all__ = [
    "extract_formula_assets",
]

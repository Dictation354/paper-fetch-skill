"""Associate Oxford figure renditions by their owning DOM image."""

from __future__ import annotations

from copy import deepcopy
from typing import Any
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from ..extraction.html.asset_fields import PREVIEW_IMAGE_ATTRS
from ..extraction.html.assets.figures import (
    SILVERCHAIR_FIGURE_CONTAINER_SELECTORS,
    _figure_assets_from_soup_node,
    _figure_full_size_url_from_soup,
    _figure_page_url_from_soup,
    _image_is_formula_asset,
    _is_silverchair_figure_node,
)
from ..extraction.html.formula_rules import (
    formula_heading_for_image,
    formula_image_url_from_node,
    looks_like_formula_image,
)
from ..extraction.markdown_render.sections import source_selector


def extract_inline_figures(body: Tag, source_url: str) -> list[dict[str, Any]]:
    """Discover each image once across nested figure/graphic containers.

    Reuse the Silverchair URL and signature parser in every owning scope, so
    sibling download controls can supply an original without equating distinct
    URL renditions or different subpanels.
    """
    by_image: dict[int, dict[str, Any]] = {}
    caption_only: list[dict[str, Any]] = []
    caption_owners: set[int] = set()
    for node in body.select(
        ", ".join(("figure", *SILVERCHAIR_FIGURE_CONTAINER_SELECTORS))
    ):
        if node.name != "figure" and not _is_silverchair_figure_node(node):
            continue
        images = [
            img for img in node.find_all("img") if not _image_is_formula_asset(img)
        ]
        if not images and not node.find("img"):
            scope = deepcopy(node)
            viewer = _figure_page_url_from_soup(scope, source_url)
            page = urlsplit(viewer)
            original = _figure_full_size_url_from_soup(scope, source_url)
            if (
                page.hostname == "academic.oup.com"
                and any(
                    part in page.path
                    for part in ("/view-large/figure/", "/article/figure/")
                )
                and original in {"", viewer}
            ):
                # A viewer without a captured rendition remains a navigable
                # page. Keep the source label even when the reader drops UI.
                label = node.select_one(".fig-label, .label")
                text = label.get_text(" ", strip=True) if label else "Figure page"
                link = BeautifulSoup("", "html.parser").new_tag("a", href=viewer)
                link.string = text
                paragraph = Tag(name="p")
                paragraph.append(link)
                for control in list(node.select("a[href]")):
                    if urljoin(source_url, str(control["href"])) == viewer:
                        control.decompose()
                node.insert_after(paragraph)
                caption_only.append(
                    {
                        "kind": "figure",
                        "anchor_key": source_selector(node),
                        "heading": text,
                        "section": "body",
                        "figure_page_url": viewer,
                        "render_state": "inline",
                    }
                )
                continue
        # The shared single-image helper may inspect its parent. Enclosing
        # scopes are visited separately here; isolate this scope so one panel
        # cannot borrow a sibling panel's full-size attribute or link.
        for asset in _figure_assets_from_soup_node(deepcopy(node), body, source_url):
            if not images:
                owner = (
                    node.find_parent(class_="fig") or node.find_parent("figure") or node
                )
                if id(owner) not in caption_owners:
                    caption_owners.add(id(owner))
                    asset["anchor_key"] = source_selector(owner)
                    caption_only.append(asset)
                continue
            image = images[int(asset["asset_order"])]
            existing = by_image.get(id(image))
            if existing is None:
                by_image[id(image)] = asset
                continue
            # Outer scopes carry figure labels and controls; inner scopes can
            # add an image-specific original. Never replace one with a preview.
            for field, value in asset.items():
                if value and not existing.get(field):
                    existing[field] = value
            existing["url"] = existing.get("full_size_url") or existing["url"]

    figures = []
    for image in body.find_all("img"):
        figure = by_image.get(id(image))
        if figure is None:
            continue
        figure["anchor_key"] = source_selector(image)
        target = figure.get("full_size_url") or figure["url"]
        if target:
            figure["original_url"] = target
            image["src"] = target
            for attr in PREVIEW_IMAGE_ATTRS:
                if image.has_attr(attr):
                    image[attr] = target
        figures.append(figure)
    return [*figures, *caption_only]


def extract_formula_images(body: Tag, source_url: str) -> list[dict[str, Any]]:
    assets: list[dict[str, Any]] = []
    for node in body.select("img, .disp-formula[data-src], .inline-formula[data-src]"):
        if node.name != "img" and node.find("img"):
            continue
        source = formula_image_url_from_node(node)
        if not source or (
            node.name == "img" and not looks_like_formula_image(node, source)
        ):
            continue
        url = urljoin(source_url, source)
        assets.append(
            {
                "kind": "formula",
                "section": "body",
                "heading": formula_heading_for_image(node, len(assets) + 1),
                "url": url,
                "preview_url": url,
                "preview_accepted": "true",
                "anchor_key": source_selector(node),
            }
        )
    return assets

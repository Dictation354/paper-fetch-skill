"""MDPI nodes."""

from __future__ import annotations

import json
import urllib.parse
from typing import Any

from bs4 import Tag

from ..extraction.html.shared import class_tokens
from ..extraction.source_ledger import current_sources
from ..utils import normalize_text

_MDPI_INLINE_IMAGE_ATTRS = (
    "data-original",
    "data-large",
    "data-full-size",
    "data-fullsize",
    "data-lg-src",
    "data-hi-res-src",
    "data-lsrc",
    "data-src",
    "src",
)


def _has_class(node: Tag, class_name: str) -> bool:
    return class_name.lower() in class_tokens(node)


def _mdpi_preview_images(wrapper: Tag) -> list[Tag]:
    surrounding_table = wrapper.find_parent("table")
    return [
        image
        for image in wrapper.select(".html-figpopup img, .html-tablepopup img")
        if image.find_parent("table") is surrounding_table
    ]


ARTICLE_FIELDS = "article-fields.json"


def saved_fields() -> dict[str, Any]:
    sources = current_sources.get()
    return sources.roots.get("subresources/" + ARTICLE_FIELDS, {}) if sources else {}


def _nuxt_article_field(soup: Tag, field: str, *, guest: bool = False):
    payload = soup.select_one('script#__NUXT_DATA__[type="application/json"]')
    canonical = soup.select_one("link[rel=canonical][href]")
    doi = soup.select_one('meta[name="citation_doi"][content]')
    if payload is None or canonical is None or doi is None:
        return None
    article_key = (
        urllib.parse.urlsplit(canonical["href"]).path.strip("/").replace("/", "-")
    )
    try:
        state = json.loads(payload.string or "")
        # Both the direct page object and its Nuxt wrapper occur on MDPI.
        nuxt = state[0] if isinstance(state[0], dict) else state[state[0][1]]
        data = state[nuxt["data"]]
        records = state[data[1]]
        guest_record = state[records[f"article-{article_key}-guest"]]
        if state[state[guest_record["reference"]]["doi"]] != doi["content"]:
            return None
        article_record = guest_record if guest else state[records[article_key]]
        value = state[article_record[field]]
        if field == "affiliations":
            return [
                (state[state[index]["identifier"]], state[state[index]["name"]], index)
                for index in value
            ]
        return value
    except (ValueError, IndexError, KeyError, TypeError):
        return None


def _mdpi_image_url(image: Tag, source_url: str) -> str:
    for attr in _MDPI_INLINE_IMAGE_ATTRS:
        candidate = normalize_text(str(image.get(attr) or ""))
        if candidate:
            return urllib.parse.urljoin(source_url, candidate)
    return ""

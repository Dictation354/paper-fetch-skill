"""MDPI nodes."""

from __future__ import annotations

import json
import urllib.parse

from bs4 import BeautifulSoup, Tag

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


def _class_tokens(node: Tag) -> set[str]:
    raw_classes = node.get("class") or []
    if isinstance(raw_classes, str):
        return {
            normalize_text(item).lower()
            for item in raw_classes.split()
            if normalize_text(item)
        }
    return {
        normalize_text(str(item)).lower()
        for item in raw_classes
        if normalize_text(str(item))
    }


def _has_class(node: Tag, class_name: str) -> bool:
    return class_name.lower() in _class_tokens(node)


def _mdpi_preview_images(wrapper: Tag) -> list[Tag]:
    surrounding_table = wrapper.find_parent("table")
    return [
        image
        for image in wrapper.select(".html-figpopup img, .html-tablepopup img")
        if image.find_parent("table") is surrounding_table
    ]


def _nuxt_article_field(soup: BeautifulSoup, field: str, *, guest: bool = False):
    payload = soup.select_one("script#__NUXT_DATA__")
    canonical = soup.select_one("link[rel=canonical][href]")
    if payload is None or canonical is None:
        return None
    article_key = (
        urllib.parse.urlsplit(canonical["href"]).path.strip("/").replace("/", "-")
    )
    if guest:
        article_key = f"article-{article_key}-guest"
    try:
        state = json.loads(payload.string or "")
        nuxt = state[state[0][1]]
        data = state[nuxt["data"]]
        records = state[data[1]]
        article_record = state[records[article_key]]
        value = state[article_record[field]]
        if field == "affiliations":
            return [
                (state[state[index]["identifier"]], state[state[index]["name"]])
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

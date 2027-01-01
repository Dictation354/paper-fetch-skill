"""HTML extraction interfaces used outside provider modules."""

from __future__ import annotations

from ...publisher_identity import extract_doi as extract_doi_from_text
from ._metadata import merge_html_metadata, parse_html_metadata
from .assets import FIGURE_KIND, download_assets
from .landing import LandingHtmlFetchResult, fetch_landing_html
from .parsing import decode_html
from .shared import (
    attr_text,
    class_tokens,
    direct_child_tags,
    html_text_snippet,
    html_title_snippet,
    image_magic_type,
    short_text,
    soup_root,
)

__all__ = [
    "FIGURE_KIND",
    "LandingHtmlFetchResult",
    "attr_text",
    "class_tokens",
    "decode_html",
    "direct_child_tags",
    "download_assets",
    "extract_doi_from_text",
    "fetch_landing_html",
    "html_text_snippet",
    "html_title_snippet",
    "image_magic_type",
    "merge_html_metadata",
    "parse_html_metadata",
    "short_text",
    "soup_root",
]

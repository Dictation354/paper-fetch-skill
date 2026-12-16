"""Shared publisher UI labels that appear in multiple rule layers."""

from __future__ import annotations

DOWNLOAD_PDF_LABEL = "download pdf"
COMMON_NOISE_TOKENS = (
    "related",
    "recommend",
    "metric",
    "metrics",
    "share",
    "social",
    "toolbar",
    "breadcrumb",
    "cookie",
    "promo",
    "banner",
    "rightslink",
)
CITATION_TOOL_CHROME_TOKENS = ("export citation",)
RELATED_CONTENT_CHROME_TOKENS = ("related articles",)
FIGURE_FULL_SIZE_IMAGE_LABEL = "full size image"
FIGURE_POWERPOINT_SLIDE_LABEL = "PowerPoint slide"
SPRINGER_FULL_SIZE_IMAGE_LABEL = FIGURE_FULL_SIZE_IMAGE_LABEL
SPRINGER_NATURE_SOURCE_DATA_LABEL = "source data"
SPRINGER_PREVIEW_PHRASE = "this is a preview of subscription content"


__all__ = [
    "CITATION_TOOL_CHROME_TOKENS",
    "COMMON_NOISE_TOKENS",
    "DOWNLOAD_PDF_LABEL",
    "FIGURE_FULL_SIZE_IMAGE_LABEL",
    "FIGURE_POWERPOINT_SLIDE_LABEL",
    "RELATED_CONTENT_CHROME_TOKENS",
    "SPRINGER_FULL_SIZE_IMAGE_LABEL",
    "SPRINGER_NATURE_SOURCE_DATA_LABEL",
    "SPRINGER_PREVIEW_PHRASE",
]

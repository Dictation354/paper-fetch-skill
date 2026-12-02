"""Markdown postprocess helpers for Atypon browser workflows."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ...extraction.html._runtime import clean_markdown
from ...extraction.html.figure_links import (
    rewrite_inline_figure_links as _rewrite_inline_figure_links,
)
from .._atypon_browser_workflow_profiles import noise_profile_for_publisher


def rewrite_inline_figure_links(
    markdown_text: str,
    *,
    figure_assets: list[Mapping[str, Any]] | None,
    publisher: str,
) -> str:
    return _rewrite_inline_figure_links(
        markdown_text,
        figure_assets=figure_assets,
        clean_markdown_fn=lambda value: clean_markdown(
            value,
            noise_profile=noise_profile_for_publisher(publisher),
        ),
    )


__all__ = [
    "rewrite_inline_figure_links",
]

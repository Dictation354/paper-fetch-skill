"""Shared HTML-to-Markdown rendering pipeline helpers."""

from __future__ import annotations

from typing import Any

from bs4 import BeautifulSoup

from ...models.markdown import normalize_markdown_text
from ._runtime import (
    _USE_MODULE_TRAFILATURA,
    extract_article_markdown,
    render_retained_html_markdown,
)
from .parsing import choose_parser


def render_html_markdown(
    html_text: str,
    source_url: str,
    *,
    noise_profile: str | None = None,
    trafilatura_backend: Any = _USE_MODULE_TRAFILATURA,
    cleaned_html: bool = False,
) -> str:
    from .object_links import (
        prepare_retained_object_links,
        resolve_retained_object_links,
    )

    soup = BeautifulSoup(str(html_text or ""), choose_parser())
    prepare_retained_object_links(soup, source_url)
    if cleaned_html:
        raw_markdown = render_retained_html_markdown(soup.body or soup, source_url)
    else:
        raw_markdown = extract_article_markdown(
            str(soup),
            source_url,
            trafilatura_backend=trafilatura_backend,
            noise_profile=noise_profile,
        )
    raw_markdown = resolve_retained_object_links(
        raw_markdown,
        source_url,
        {str(n["id"]): str(n["id"]) for n in soup.select("[id]")},
    )
    return normalize_markdown_text(raw_markdown)


__all__ = ["render_html_markdown"]

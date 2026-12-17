"""Shared HTML-to-Markdown rendering pipeline helpers."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from bs4 import BeautifulSoup

from ...models.markdown import normalize_markdown_text
from ._runtime import (
    clean_markdown,
    extract_article_markdown,
    render_retained_html_markdown,
)
from .parsing import choose_parser

HtmlMarkdownRenderFn = Callable[[str, str], str]
MarkdownPostprocessor = Callable[[str], str]

_DEFAULT_TRAFILATURA = object()


def clean_rendered_markdown(
    markdown_text: str,
    *,
    noise_profile: str | None = None,
    postprocessors: tuple[MarkdownPostprocessor, ...] = (),
    retained: bool = False,
) -> str:
    cleaned = (
        normalize_markdown_text(markdown_text)
        if retained
        else clean_markdown(str(markdown_text or ""), noise_profile=noise_profile)
    )
    for postprocess in postprocessors:
        cleaned = str(postprocess(cleaned) or "")
    return cleaned


def render_html_markdown(
    html_text: str,
    source_url: str,
    *,
    noise_profile: str | None = None,
    trafilatura_backend: Any = _DEFAULT_TRAFILATURA,
    cleaned_html: bool = False,
    renderer: HtmlMarkdownRenderFn | None = None,
    postprocessors: tuple[MarkdownPostprocessor, ...] = (),
) -> str:
    from .object_links import (
        prepare_retained_object_links,
        resolve_retained_object_links,
    )

    soup = BeautifulSoup(str(html_text or ""), choose_parser())
    prepare_retained_object_links(soup, source_url)
    if cleaned_html and renderer is None:
        raw_markdown = render_retained_html_markdown(soup.body or soup, source_url)
    elif renderer is not None:
        raw_markdown = str(renderer(str(soup), source_url) or "")
    else:
        kwargs = {}
        if trafilatura_backend is not _DEFAULT_TRAFILATURA:
            kwargs["trafilatura_backend"] = trafilatura_backend
        if noise_profile is not None:
            kwargs["noise_profile"] = noise_profile
        raw_markdown = extract_article_markdown(str(soup), source_url, **kwargs)
    raw_markdown = resolve_retained_object_links(
        raw_markdown,
        source_url,
        {str(n["id"]): str(n["id"]) for n in soup.select("[id]")},
    )
    return clean_rendered_markdown(
        raw_markdown,
        noise_profile=noise_profile,
        postprocessors=postprocessors,
        # The built-in raw extractor already cleaned its trafilatura result
        # or rendered the retained DOM when the backend returned no text.
        retained=cleaned_html or renderer is None,
    )


__all__ = [
    "HtmlMarkdownRenderFn",
    "MarkdownPostprocessor",
    "clean_rendered_markdown",
    "render_html_markdown",
]

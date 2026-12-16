"""Shared HTML-to-Markdown rendering pipeline helpers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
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


@dataclass(frozen=True)
class HtmlMarkdownRenderer:
    """Render raw or provider-cleaned HTML through a shared cleanup pipeline."""

    noise_profile: str | None = None
    trafilatura_backend: Any = _DEFAULT_TRAFILATURA
    cleaned_html: bool = False
    renderer: HtmlMarkdownRenderFn | None = None
    postprocessors: tuple[MarkdownPostprocessor, ...] = field(default_factory=tuple)

    def render(self, html_text: str, source_url: str) -> str:
        from .object_links import (
            prepare_retained_object_links,
            resolve_retained_object_links,
        )

        soup = BeautifulSoup(str(html_text or ""), choose_parser())
        prepare_retained_object_links(soup, source_url)
        if self.cleaned_html and self.renderer is None:
            raw_markdown = render_retained_html_markdown(soup.body or soup, source_url)
        else:
            raw_markdown = self._render_raw(str(soup), source_url)
        raw_markdown = resolve_retained_object_links(
            raw_markdown,
            source_url,
            {str(n["id"]): str(n["id"]) for n in soup.select("[id]")},
        )
        return clean_rendered_markdown(
            raw_markdown,
            noise_profile=self.noise_profile,
            postprocessors=self.postprocessors,
            # The built-in raw extractor already cleaned its trafilatura result
            # or rendered the retained DOM when the backend returned no text.
            retained=self.cleaned_html or self.renderer is None,
        )

    def _render_raw(self, html_text: str, source_url: str) -> str:
        if self.renderer is not None:
            return str(self.renderer(html_text, source_url) or "")
        kwargs = {}
        if self.trafilatura_backend is not _DEFAULT_TRAFILATURA:
            kwargs["trafilatura_backend"] = self.trafilatura_backend
        if self.noise_profile is not None:
            kwargs["noise_profile"] = self.noise_profile
        return extract_article_markdown(html_text, source_url, **kwargs)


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
    return HtmlMarkdownRenderer(
        noise_profile=noise_profile,
        trafilatura_backend=trafilatura_backend,
        cleaned_html=cleaned_html,
        renderer=renderer,
        postprocessors=postprocessors,
    ).render(html_text, source_url)


__all__ = [
    "HtmlMarkdownRenderFn",
    "HtmlMarkdownRenderer",
    "MarkdownPostprocessor",
    "clean_rendered_markdown",
    "render_html_markdown",
]

"""MDPI structured browser HTML extraction."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from bs4 import BeautifulSoup, Tag

from ..extraction.html.parsing import choose_parser
from ..extraction.html.shared import short_text
from ..extraction.markdown_render.figures import (
    INLINE_FIGURE_ALT_ATTR,
    INLINE_FIGURE_SRC_ATTR,
)
from ..extraction.markdown_render.sections import (
    render_source_sections,
    source_section_payload,
)
from ..models.schema import Section
from ..quality.html_availability import (
    assess_html_fulltext_availability,
    require_source_html_fulltext,
)
from ..utils import normalize_text
from ._mdpi_authors import extract_authors
from ._mdpi_dom import _extract_title, article_dom
from ._mdpi_nodes import _mdpi_image_url


def _inject_mdpi_inline_figure_sources(container: Tag, source_url: str) -> None:
    for figure in container.find_all("figure"):
        if not isinstance(figure, Tag):
            continue
        caption_node = figure.find("figcaption")
        caption = short_text(caption_node) if isinstance(caption_node, Tag) else ""
        for image in figure.find_all("img"):
            if not isinstance(image, Tag):
                continue
            image_url = _mdpi_image_url(image, source_url)
            if not image_url:
                continue
            image[INLINE_FIGURE_SRC_ATTR] = image_url
            image[INLINE_FIGURE_ALT_ATTR] = (
                caption or normalize_text(str(image.get("alt") or "Figure")) or "Figure"
            )


def extract_markdown(
    html_text: str,
    source_url: str,
    *,
    metadata: Mapping[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    soup = BeautifulSoup(html_text, choose_parser())
    title = _extract_title(soup, metadata)
    article, references, keywords = article_dom(soup, source_url)
    _inject_mdpi_inline_figure_sources(article, source_url)
    evidence: list[Section] = []
    sections = render_source_sections(article, source_url=source_url, evidence=evidence)
    markdown, payload = source_section_payload(sections, title=title)
    quality_metadata = dict(metadata or {})
    if payload["abstract_text"]:
        quality_metadata["abstract"] = payload["abstract_text"]
    length = len(article.get_text(" ", strip=True))
    diagnostics = assess_html_fulltext_availability(
        markdown,
        quality_metadata,
        provider="mdpi",
        html_text=html_text,
        title=title,
        final_url=source_url,
        container_tag="article",
        container_text_length=length,
        confirmed_body_sections=evidence,
    )
    payload.update(
        semantic_losses={
            "formula_missing_count": markdown.count("[Formula unavailable]")
        },
        container_tag="article",
        container_text_length=length,
        availability_diagnostics=diagnostics.to_dict(),
        extracted_authors=extract_authors(html_text),
        keywords=keywords,
        references=references,
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload

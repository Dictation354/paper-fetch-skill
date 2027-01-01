"""MDPI structured browser HTML extraction."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from bs4 import Tag

from ..extraction.html.shared import short_text
from ..extraction.markdown_render.figures import (
    INLINE_FIGURE_ALT_ATTR,
    INLINE_FIGURE_SRC_ATTR,
)
from ..extraction.markdown_render.sections import (
    BodyEvidence,
    render_source_sections,
    source_section_payload,
)
from ..extraction.source_ledger import editable_html, html_document
from ..quality.html_availability import (
    assess_html_fulltext_availability,
    require_source_html_fulltext,
)
from ..utils import normalize_text
from ._mdpi_authors import extract_authors
from ._mdpi_dom import _extract_title, article_dom
from ._mdpi_nodes import _mdpi_image_url


def _inject_mdpi_inline_figure_sources(
    container: Tag, source_url: str, cdn: dict[str, str]
) -> None:
    from urllib.parse import urlparse

    from ..mdpi_url import is_mdpi_url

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
            image["data-paper-fetch-preview-url"] = image_url
            if is_mdpi_url(image_url) and (
                download := cdn.get(urlparse(image_url).path)
            ):
                image["data-paper-fetch-download-url"] = download
            image[INLINE_FIGURE_ALT_ATTR] = (
                caption or normalize_text(str(image.get("alt") or "Figure")) or "Figure"
            )


def extract_markdown(
    html_text: str,
    source_url: str,
    *,
    metadata: Mapping[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    with html_document(
        "mdpi", html_text, source_url, article_id=str((metadata or {}).get("doi") or "")
    ) as sources:
        markdown, payload = _extract(html_text, source_url, metadata)
        payload["extracted_assets"] = sources.ordered_asset_rows()
        return markdown, payload


def _extract(
    html_text: str, source_url: str, metadata: Mapping[str, Any] | None
) -> tuple[str, dict[str, Any]]:
    soup = editable_html(html_text)
    from ._mdpi_assets import cdn_targets

    authors = extract_authors(html_text, soup)
    cdn = cdn_targets(soup)
    title = _extract_title(soup, metadata)
    article, references, keywords, byline = article_dom(soup, source_url)
    _inject_mdpi_inline_figure_sources(article, source_url, cdn)
    evidence: list[BodyEvidence] = []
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
    payload["semantic_losses"]["formula_missing_count"] = markdown.count(
        "[Formula unavailable]"
    )
    payload.update(
        container_tag="article",
        container_text_length=length,
        availability_diagnostics=diagnostics.to_dict(),
        extracted_authors=authors,
        attribution=byline,
        keywords=keywords,
        references=references,
    )
    require_source_html_fulltext(diagnostics, markdown, payload)
    return markdown, payload

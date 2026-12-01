"""Springer Markdown extraction helpers."""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from ..extraction.html._runtime import clean_markdown
from ..extraction.html.figure_links import inject_inline_figure_links
from ..extraction.html.parsing import choose_parser
from ..extraction.html.renderer import render_html_markdown
from ._html_references import (
    _reference_doi,
    _reference_text,
    _reference_year,
    extract_numbered_references_from_soup,
)
from ._springer_assets import extract_figure_assets
from ._springer_authors import extract_authors
from ._springer_dom import (
    _clean_springer_preview_markdown,
    extract_html_extraction_sidecars,
)
from ._springer_dom import (
    _remove_springer_ai_alt_disclaimers as _remove_springer_ai_alt_disclaimers,
)
from ._springer_sections import extract_structured_sections
from .html_springer_nature import (
    extract_springer_nature_markdown,
    is_springerlink_url,
    structured_article_roots,
)


def extract_article_markdown(cleaned_html: str, source_url: str) -> str:
    def render_springer_html(html_text: str, active_source_url: str) -> str:
        return extract_springer_nature_markdown(html_text, active_source_url) or ""

    custom_markdown = render_html_markdown(
        cleaned_html,
        source_url,
        cleaned_html=True,
        renderer=render_springer_html,
    )
    markdown_text = custom_markdown or render_html_markdown(
        cleaned_html,
        source_url,
        cleaned_html=True,
    )
    return _inject_remote_figure_links(markdown_text, cleaned_html, source_url)


def _inject_remote_figure_links(
    markdown_text: str,
    cleaned_html: str,
    source_url: str,
) -> str:
    if not markdown_text:
        return markdown_text
    figure_assets = extract_figure_assets(cleaned_html, source_url)
    if not figure_assets:
        return markdown_text
    # The DOM renderer already emits the owning figure; URL aliases replace
    # only its rendition. Do not inject a second size for the same source ID.
    from ..models.markdown import replace_markdown_images

    aliases = {}
    for asset in figure_assets:
        preferred = asset.get("full_size_url") or asset.get("url")
        if not preferred:
            continue
        for field in ("url", "preview_url", "original_url", "full_size_url"):
            if asset.get(field):
                aliases[asset[field]] = preferred
    markdown_text = replace_markdown_images(
        markdown_text,
        lambda image: image.text.replace(
            image.url, aliases.get(image.url, image.url), 1
        ),
    )
    return inject_inline_figure_links(
        markdown_text,
        figure_assets=figure_assets,
        # Bare box/inline images have independent URLs and must not consume
        # the next numbered figure merely because they have no figure label.
        match_unlabeled_images_by_order=False,
        clean_markdown_fn=lambda value: clean_markdown(
            value,
            noise_profile="springer_nature",
        ),
    )


def _extract_references(reference_soup: Tag, source_url: str) -> list[dict]:
    for anchor in reference_soup.select("a[href]"):
        href = str(anchor["href"])
        if href.startswith(("/", "./", "../")):
            anchor["href"] = urljoin(source_url, href)
    extracted_references = extract_numbered_references_from_soup(reference_soup)
    if not extracted_references:
        # Springer Classic uses an unnumbered author-date bibliography. Preserve
        # that list without inventing numeric callouts for its author-year cites.
        for node in reference_soup.select(".c-article-references__item"):
            raw = _reference_text(node)
            if raw:
                extracted_references.append(
                    {
                        "label": None,
                        "raw": raw,
                        "doi": _reference_doi(node),
                        "year": _reference_year(node, raw),
                    }
                )
    return extracted_references


def extract_html_payload(
    html_text: str,
    source_url: str,
    *,
    title: str | None = None,
) -> dict[str, Any]:
    parsed_url = urlsplit(source_url)
    if (
        parsed_url.hostname in {"nature.com", "www.nature.com"}
        and "error=cookies_not_supported" in parsed_url.query
    ):
        canonical = BeautifulSoup(html_text, choose_parser()).select_one(
            "link[rel~=canonical][href]"
        )
        if canonical:
            target = urlsplit(urljoin(source_url, str(canonical["href"])))
            if (
                target.hostname == parsed_url.hostname
                and target.path == parsed_url.path
            ):
                source_url = target.geturl()
    soup = BeautifulSoup(html_text, choose_parser())
    roots = structured_article_roots(soup, source_url)
    if roots:
        article, main = roots
        if is_springerlink_url(source_url):
            reference_regions = article.select(
                ".c-article-body section > .c-article-section > .c-article-section__content > [data-container-section=references]"
            )
        else:
            reference_regions = [article]
        extracted_references = [
            ref
            for region in reference_regions
            for ref in _extract_references(region, source_url)
        ]
        payload = extract_structured_sections(soup, source_url, article, main)
    else:
        extracted_references = _extract_references(soup, source_url)
        extraction_sidecars = extract_html_extraction_sidecars(
            html_text, source_url, title=title
        )
        markdown_text = _clean_springer_preview_markdown(
            extract_article_markdown(extraction_sidecars["cleaned_html"], source_url)
        )
        body_html = extraction_sidecars.get("body_html")
        body_markdown = (
            _clean_springer_preview_markdown(
                extract_article_markdown(body_html, source_url)
            )
            if body_html is not None
            else None
        )
        payload = {
            "markdown_text": markdown_text,
            "body_html": body_html,
            "body_markdown": body_markdown,
            "abstract_sections": list(extraction_sidecars["abstract_sections"]),
            "section_hints": list(extraction_sidecars["section_hints"]),
            "cleaned_html": extraction_sidecars["cleaned_html"],
        }
    extracted_authors = extract_authors(html_text)
    return {
        **payload,
        "extracted_authors": extracted_authors,
        "references": extracted_references,
    }


__all__ = [
    "_remove_springer_ai_alt_disclaimers",
    "clean_markdown",
    "extract_article_markdown",
    "extract_html_payload",
]

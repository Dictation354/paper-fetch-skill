"""Shared Springer Nature HTML extraction helpers."""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

from bs4 import NavigableString, Tag

from ..common_patterns import EXTENDED_DATA_PREFIX_PATTERN
from ..extraction.html._runtime import clean_markdown
from ..extraction.html.ui_tokens import SPRINGER_NATURE_SOURCE_DATA_LABEL
from ..markdown.citations import (
    COMMON_FIGURE_LINE_PATTERN,
    COMMON_LABEL_PATTERN,
    clean_citation_markers,
    normalize_inline_citation_markdown,
)
from ..models import normalize_text
from ..provider_catalog import matching_provider_domain, provider_domain_matches

NATURE_NEWS_BODY = ".c-article-main-column div.c-article-body.main-content"
SPRINGER_NATURE_INLINE_ARTICLE_LINK_PATTERN = re.compile(
    r"\[([^\]]+)\]\((?:/(?:article|articles)/[^)]+|#[^)]+)\)"
)
SPRINGER_NATURE_INLINE_LINK_UNWRAP_PATTERNS = (
    SPRINGER_NATURE_INLINE_ARTICLE_LINK_PATTERN,
)
# Springer/Nature citation cleanup accepts abbreviated Extended Data figure and
# table labels, so it keeps a provider-owned regex derived from the shared prefix.
SPRINGER_NATURE_EXTENDED_DATA_LABEL_PATTERN = re.compile(
    rf"\b((?:{EXTENDED_DATA_PREFIX_PATTERN}\s+(?:Fig|Figs|Tab|Tabs)|{EXTENDED_DATA_PREFIX_PATTERN}))"
    r"\.?\s+(\d+[A-Za-z]?)\b",
    flags=re.IGNORECASE,
)
SPRINGER_NATURE_CITATION_LABEL_PATTERNS = (
    SPRINGER_NATURE_EXTENDED_DATA_LABEL_PATTERN,
    COMMON_LABEL_PATTERN,
)
SPRINGER_NATURE_EXTENDED_DATA_FIGURE_LINE_PATTERN = re.compile(
    rf"(?im)^{EXTENDED_DATA_PREFIX_PATTERN}\s+fig\.\s*[a-z0-9.-]+:.*$"
)
SPRINGER_NATURE_SOURCE_DATA_LINE_PATTERN = re.compile(
    rf"(?im)^\s*{re.escape(SPRINGER_NATURE_SOURCE_DATA_LABEL)}\s*$"
)
SPRINGER_NATURE_FIGURE_LINE_PATTERNS = (
    COMMON_FIGURE_LINE_PATTERN,
    SPRINGER_NATURE_EXTENDED_DATA_FIGURE_LINE_PATTERN,
    SPRINGER_NATURE_SOURCE_DATA_LINE_PATTERN,
)


def is_springer_nature_url(url: str) -> bool:
    hostname = urllib.parse.urlparse(url).hostname
    return provider_domain_matches("springer", hostname)


def is_nature_url(url: str) -> bool:
    hostname = urllib.parse.urlparse(url).hostname
    return matching_provider_domain("springer", hostname) == "nature.com"


def is_springerlink_url(url: str) -> bool:
    return urllib.parse.urlsplit(url).hostname == "link.springer.com"


def strip_supplement_download_controls(article: Tag) -> None:
    for icon in article.select(
        "[data-test='supplementary-info'] .c-article-supplementary__title > "
        "a[data-test='supp-info-link'][href] > svg[aria-hidden='true']:last-of-type"
    ):
        use = icon.find("use", recursive=False)
        if use is None or use.get("xlink:href") != "#icon-eds-i-download-medium":
            continue
        label, closing = icon.previous_sibling, icon.next_sibling
        path = urllib.parse.urlsplit(icon.parent["href"]).path
        suffix = f" (download {path.rpartition('.')[2].upper()} "
        if (
            isinstance(label, NavigableString)
            and label.endswith(suffix)
            and closing == ")"
            and closing.next_sibling is None
        ):
            label.replace_with(label.removesuffix(suffix))
            icon.decompose()
            closing.extract()


def prepare_nature_news_content(article: Tag) -> None:
    for link in article.select(
        f"{NATURE_NEWS_BODY} article.recommended > a[data-track-action='view recommended article']"
    ):
        link.decompose()
    # The published magazine caption uses a CSS margin before the credit.
    for caption in article.select("figcaption .figure__caption > .u-mr-8"):
        following = caption.next_sibling
        if (
            following is not None
            and not str(following).startswith((" ", "\n", "\t"))
            and not caption.get_text().endswith((" ", "\n", "\t"))
        ):
            caption.insert_after(" ")


def structured_article_roots(
    soup: Tag, source_url: str
) -> tuple[Tag, Tag | None] | None:
    """An article template may be recognized even when its main body is absent."""
    if not is_springer_nature_url(source_url):
        return None
    candidates = soup.select(
        "article:not(article article, .c-article-recommendations-card, "
        ".recommended:has(> a[data-track-action='view recommended article']))"
    )
    if len(candidates) == 1:
        article = candidates[0]
        scope = (
            article.select_one(".c-article-body, [data-test='article-body']") or article
        )
    else:
        bodies = soup.select(
            ":is(.c-article-body, [data-test='article-body']):not("
            ".c-article-recommendations-card *, "
            "article.recommended:has(> a[data-track-action='view recommended article']) *)"
        )
        if len(bodies) != 1:
            return None
        scope = bodies[0]
        article = scope.find_parent("article") or scope
    main = (
        scope
        if "main-content" in scope.get("class", [])
        else scope.select_one(".main-content")
    )
    return article, main


def clean_springer_nature_text_fragment(text: str) -> str:
    cleaned = clean_citation_markers(normalize_text(text))
    return normalize_text(cleaned)


def _normalize_springer_nature_inline_mathjax(root: Any) -> None:
    if not isinstance(root, Tag):
        return
    for node in root.select(".mathjax-tex"):
        if not isinstance(node, Tag):
            continue
        value = node.get_text("", strip=False).strip()
        if value.startswith("$$") and value.endswith("$$"):
            node["class"] = [*node.get("class", []), "display-equation"]
        if value.startswith(r"\(") and value.endswith(r"\)") and len(value) > 4:
            node.string = f"${value[2:-2]}$"


def extract_springer_nature_markdown(html_text: str, source_url: str) -> str:
    from ._springer_markdown import extract_html_payload

    return extract_html_payload(html_text, source_url, resolve_relative_images=False)[
        "markdown_text"
    ]


def postprocess_springer_nature_markdown(markdown_text: str) -> str:
    if not markdown_text:
        return ""
    cleaned = clean_citation_markers(
        markdown_text,
        unwrap_inline_links=True,
        inline_link_patterns=SPRINGER_NATURE_INLINE_LINK_UNWRAP_PATTERNS,
        normalize_labels=False,
        label_patterns=SPRINGER_NATURE_CITATION_LABEL_PATTERNS,
        drop_figure_lines=False,
    )
    cleaned = re.sub(r"(?m)^\s*[-*]\s*$", "", cleaned)
    cleaned = normalize_inline_citation_markdown(cleaned)
    return clean_markdown(cleaned, noise_profile="springer_nature")

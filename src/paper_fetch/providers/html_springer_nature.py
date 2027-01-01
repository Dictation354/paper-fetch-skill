"""Shared Springer Nature HTML extraction helpers."""

from __future__ import annotations

import urllib.parse
from typing import Any

from bs4 import NavigableString, Tag

from ..markdown.citations import clean_citation_markers
from ..provider_catalog import matching_provider_domain, provider_domain_matches
from ..utils import normalize_text

NATURE_NEWS_BODY = ".c-article-main-column div.c-article-body.main-content"


def is_springer_nature_url(url: str) -> bool:
    hostname = urllib.parse.urlparse(url).hostname
    return provider_domain_matches("springer", hostname)


def is_nature_url(url: str) -> bool:
    hostname = urllib.parse.urlparse(url).hostname
    return matching_provider_domain("springer", hostname) == "nature.com"


def is_springerlink_url(url: str) -> bool:
    return urllib.parse.urlsplit(url).hostname == "link.springer.com"


def supplement_download_suffix(link: Tag) -> str:
    """Identify the complete trailing download control on this source title."""
    if not link.css.match(
        "[data-test='supplementary-info'] .c-article-supplementary__title > "
        "a[data-test='supp-info-link'][href]"
    ):
        return ""
    icon = link.select_one(":scope > svg[aria-hidden='true']:last-of-type")
    if not icon:
        return ""
    use = icon.find("use", recursive=False)
    if use is None or use.get("xlink:href") != "#icon-eds-i-download-medium":
        return ""
    label, closing = icon.previous_sibling, icon.next_sibling
    path = urllib.parse.urlsplit(link["href"]).path
    suffix = f" (download {path.rpartition('.')[2].upper()} "
    if (
        isinstance(label, NavigableString)
        and label.endswith(suffix)
        and closing == ")"
        and closing.next_sibling is None
    ):
        return suffix
    return ""


def strip_supplement_download_controls(article: Tag) -> None:
    for link in article.select("a[data-test='supp-info-link'][href]"):
        if suffix := supplement_download_suffix(link):
            icon = link.contents[-2]
            label = icon.previous_sibling
            label.replace_with(label.removesuffix(suffix))
            icon.next_sibling.extract()
            icon.decompose()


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
    return springer_article_roots(soup)


def springer_article_roots(soup: Tag) -> tuple[Tag, Tag | None] | None:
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

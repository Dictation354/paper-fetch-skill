"""Springer author extraction helpers."""

from __future__ import annotations

from typing import Any

from bs4 import Tag

from ..utils import dedupe_authors, normalize_text
from ._attribution import declaration_role, linked_attribution
from ._html_authors import (
    GENERIC_AUTHOR_NOISE_TEXT,
    AuthorExtractionPipeline,
    AuthorStep,
    looks_like_author_name,
    looks_like_collective_author_text,
)
from ._html_authors import (
    extract_jsonld_authors as extract_common_jsonld_authors,
)
from ._html_authors import (
    extract_meta_authors as extract_common_meta_authors,
)
from ._html_authors import (
    extract_selector_authors as extract_common_selector_authors,
)

SPRINGER_ARTICLE_JSONLD_TYPES = frozenset(
    {
        "article",
        "newsarticle",
        "medicalscholarlyarticle",
        "scholarlyarticle",
        "webpage",
    }
)
SPRINGER_IGNORED_AUTHOR_TEXT = {
    *GENERIC_AUTHOR_NOISE_TEXT,
    "authors and affiliations",
    "view author information",
}


def _looks_like_collective_author_text(text: str) -> bool:
    return looks_like_collective_author_text(text)


def _normalize_display_author_name(name: str) -> str:
    normalized = normalize_text(name)
    if not normalized or normalized.count(",") != 1:
        return normalized
    left, right = [part.strip() for part in normalized.split(",", 1)]
    if not left or not right:
        return normalized
    if not (looks_like_author_name(left) and looks_like_author_name(right)):
        return normalized
    if _looks_like_collective_author_text(left) or _looks_like_collective_author_text(
        right
    ):
        return normalized
    return normalize_text(f"{right} {left}")


def normalize_display_authors(authors: list[str]) -> list[str]:
    return dedupe_authors(
        [
            _normalize_display_author_name(author)
            for author in authors
            if normalize_text(author)
        ]
    )


def _extract_meta_authors(html_text: str) -> list[str]:
    return normalize_display_authors(
        extract_common_meta_authors(html_text, keys={"citation_author"})
    )


def _extract_jsonld_authors(html_text: str) -> list[str]:
    return normalize_display_authors(
        extract_common_jsonld_authors(
            html_text,
            article_types=SPRINGER_ARTICLE_JSONLD_TYPES,
            author_paths=("mainEntity.author",),
        )
    )


def _node_author_text(node: Any) -> str:
    if not isinstance(node, Tag):
        return ""
    # The outer author li repeats the name and adds affiliation markers.
    # Reuse its name node so selector overlap deduplicates the same author.
    name_node = (
        node.select_one("[data-test='author-name'], [itemprop='name']")
        if node.name == "li"
        else None
    )
    return normalize_text(
        (name_node if name_node is not None else node).get_text(" ", strip=True)
    )


def _extract_dom_authors(html_text: str) -> list[str]:
    return normalize_display_authors(
        extract_common_selector_authors(
            html_text,
            selectors=(
                "[data-test='author-name']",
                ".c-article-author-list [itemprop='name']",
                ".c-article-author-list li",
                ".authors__name",
            ),
            ignored_text=SPRINGER_IGNORED_AUTHOR_TEXT,
            node_text=_node_author_text,
            reject_email=True,
            reject_affiliation_prefixes=("author information",),
        )
    )


_AUTHOR_PIPELINE = AuthorExtractionPipeline(
    AuthorStep("meta", _extract_meta_authors),
    AuthorStep("jsonld", _extract_jsonld_authors),
    AuthorStep("dom", _extract_dom_authors),
)


def extract_authors(html_text: str) -> list[str]:
    return _AUTHOR_PIPELINE(html_text)


def _byline(article: Tag):
    for card in article.select(
        ".c-article-header [data-test=authors-list] > li:has(> [data-test=author-name])"
    ):
        name = card.select_one(":scope > [data-test=author-name]")
        targets = []
        if name.get("href", "").startswith("#"):
            targets.append(name["href"])
        targets.extend(
            "#corresp-" + marker["data-corresp-id"]
            for marker in card.select("[data-corresp-id]")
        )
        yield card, card, name.get_text(" ", strip=True), targets


def _author_fields(article: Tag):
    for node in article.select(
        ".c-article-author-affiliation__list > li, "
        ".c-article-author-information__list > li, .c-article-author-institutional-author[id], "
        "#author-information-content > p, #corresponding-author-list, "
        "[data-test=author-contribution], section[data-title=Funding] p"
    ):
        if node.name == "li":
            if address := node.find(class_="c-article-author-affiliation__address"):
                yield "affiliation", node, address
            else:
                yield "author_note", node, node
        elif "c-article-author-institutional-author" in node.get("class", []):
            yield "group_members", node, node
        elif node.get("id") == "corresponding-author-list":
            yield "correspondence", node, node
        elif node.get("data-test") == "author-contribution":
            yield "contribution", node, node
        elif node.find_parent("section", attrs={"data-title": "Funding"}):
            yield "funding", node, node
        elif role := declaration_role(node):
            yield role, node, node


def springer_attribution(article: Tag, url: str) -> dict:
    return linked_attribution(url, _byline(article), _author_fields(article))


__all__ = [
    "_AUTHOR_PIPELINE",
    "extract_authors",
    "normalize_display_authors",
    "springer_attribution",
]

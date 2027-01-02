"""HTML container evidence, availability scoring, and destructive cleanup."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

import soupsieve
from bs4 import BeautifulSoup, Tag

from ..extraction.html.cleanup_policy import should_drop_availability_node
from ..extraction.html.container_selectors import ARTICLE_BODY_SELECTORS
from ..extraction.html.formula_rules import is_formula_script_node
from ..extraction.html.provider_rules import availability_rules_for_provider
from ..extraction.html.semantics import (
    BACK_MATTER_TOKENS,
    looks_like_explicit_body_container,
    node_identity_text,
    node_source_selector,
)
from ..utils import normalize_text

HtmlContainerScope = Literal["explicit_body", "article", "page"]
HTML_CONTAINER_SCOPE_EXPLICIT_BODY: HtmlContainerScope = "explicit_body"
HTML_CONTAINER_SCOPE_ARTICLE: HtmlContainerScope = "article"
HTML_CONTAINER_SCOPE_PAGE: HtmlContainerScope = "page"

_ARTICLE_TOKEN_RE = re.compile(r"(?:^|[\s_-])article(?:$|[\s_-])")
_HEADING_RE = re.compile(r"^h[1-6]$")


@dataclass(frozen=True)
class HtmlContainerEvidence:
    """Origin evidence for a selected HTML container.

    Provider extractors sometimes normalize a selected node into a synthetic
    ``<article>`` before quality assessment. Keeping the original scope here
    prevents that normalization from upgrading a page-level shell into an
    article-level full-text signal.
    """

    tag: str | None
    selector: str | None
    scope: HtmlContainerScope
    synthetic: bool = False


def extract_page_title(soup: BeautifulSoup) -> str | None:
    for selector in ("h1", "meta[property='og:title']", "title"):
        node = soup.select_one(selector)
        if node is None:
            continue
        if node.name == "meta":
            title = normalize_text(
                (getattr(node, "attrs", None) or {}).get("content", "")
            )
        else:
            title = normalize_text(node.get_text(" ", strip=True))
        if title:
            return title
    return None


def _matches_selector(node: Tag, selector: str) -> bool:
    try:
        return bool(node.css.match(selector))
    except Exception:
        return False


def html_container_evidence(node: Tag) -> HtmlContainerEvidence:
    """Describe the original trust scope of a selected container."""
    node_name = normalize_text(node.name or "").lower() or None
    scope: HtmlContainerScope
    if looks_like_explicit_body_container(node) or any(
        _matches_selector(node, candidate) for candidate in ARTICLE_BODY_SELECTORS
    ):
        scope = HTML_CONTAINER_SCOPE_EXPLICIT_BODY
    elif node_name == "article" or _ARTICLE_TOKEN_RE.search(node_identity_text(node)):
        scope = HTML_CONTAINER_SCOPE_ARTICLE
    else:
        scope = HTML_CONTAINER_SCOPE_PAGE
    return HtmlContainerEvidence(
        tag=node_name,
        selector=normalize_text(node_source_selector(node)) or None,
        scope=scope,
    )


def score_availability_container(node: Tag) -> float:
    text_length = len(normalize_text(node.get_text(" ", strip=True)))
    heading_count = len(node.find_all(_HEADING_RE))
    paragraph_count = sum(
        1
        for child in node.find_all(["p", "div", "section", "article"])
        if normalize_text(child.get_text(" ", strip=True))
    )
    figure_count = len(node.find_all(["figure", "table"]))
    identity = node_identity_text(node)
    identity_bonus = 0.0
    if looks_like_explicit_body_container(node):
        identity_bonus += 400.0
    if normalize_text(node.name or "").lower() == "article" or _ARTICLE_TOKEN_RE.search(
        identity
    ):
        identity_bonus += 200.0
    if any(token in identity for token in BACK_MATTER_TOKENS):
        identity_bonus -= 120.0
    return float(
        text_length
        + heading_count * 200
        + paragraph_count * 40
        + figure_count * 20
        + identity_bonus
    )


@lru_cache(maxsize=128)
def _grouped_selectors(selectors: tuple[str, ...]):
    # Complex selectors retain their own query and error handling.
    simple = []
    individual = []
    for index, selector in enumerate(selectors):
        if any(character in selector for character in ",:>+~\\"):
            individual.append((index, selector))
            continue
        try:
            simple.append((index, selector, soupsieve.compile(selector)))
        except soupsieve.SelectorSyntaxError:
            continue
    joined = ", ".join(selector for _, selector, _ in simple)
    return joined, tuple(simple), tuple(individual)


def ordered_selector_candidates(
    root: Tag,
    selectors: tuple[str, ...],
) -> list[Tag]:
    grouped, simple, individual = _grouped_selectors(selectors)
    matches_by_priority: dict[int, list[Tag]] = {}
    if grouped:
        for node in root.select(grouped):
            for index, _, matcher in simple:
                if matcher.match(node):
                    matches_by_priority.setdefault(index, []).append(node)
                    break
    for index, selector in individual:
        try:
            matches_by_priority[index] = root.select(selector)
        except Exception:
            continue
    seen: set[int] = set()
    candidates = []
    for index in sorted(matches_by_priority):
        for node in matches_by_priority[index]:
            if id(node) not in seen:
                seen.add(id(node))
                candidates.append(node)
    return candidates


def select_container(soup: BeautifulSoup, publisher: str | None) -> Tag | None:
    rules = availability_rules_for_provider(publisher).container_rules
    candidates = ordered_selector_candidates(soup, rules.candidate_selectors)
    if candidates:
        return max(candidates, key=score_availability_container)
    body = soup.body
    return body if isinstance(body, Tag) else None


def clean_container(container: Tag, publisher: str | None) -> Tag:
    rules = availability_rules_for_provider(publisher).container_rules
    for selector in rules.remove_selectors:
        try:
            matched_nodes = list(container.select(selector))
        except Exception:
            continue
        for node in matched_nodes:
            if isinstance(node, Tag) and should_drop_availability_node(
                node,
                rules,
                matched_selector=selector,
                is_mathml_script=is_formula_script_node(node),
            ):
                node.decompose()
    for node in list(container.find_all(True)):
        if should_drop_availability_node(
            node, rules, is_mathml_script=is_formula_script_node(node)
        ):
            node.decompose()
    return container

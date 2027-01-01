"""Shared author extraction helpers for provider-owned HTML pages."""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from functools import partial
from re import Pattern
from typing import Any

from bs4 import BeautifulSoup, Tag

from ..extraction.html.parsing import choose_parser
from ..extraction.source_ledger import primary_html
from ..utils import dedupe_authors, normalize_text
from ._script_json import extract_script_json

COMMON_COLLECTIVE_AUTHOR_TOKENS = frozenset(
    {
        "collaboration",
        "committee",
        "consortium",
        "group",
        "initiative",
        "network",
        "project",
        "society",
        "team",
    }
)
ATYPON_VIEW_ALL_ARTICLES_LABEL = "view all articles by this author"
GENERIC_AUTHOR_NOISE_TEXT = frozenset({"authors", "author information"})
ATYPON_AUTHOR_NOISE_TEXT = frozenset(
    {
        "authors info & affiliations",
        "orcid",
        ATYPON_VIEW_ALL_ARTICLES_LABEL,
    }
)
ATYPON_AUTHOR_COLLAPSE_UI_TEXT = frozenset({"expand all", "collapse all", "fewer"})
ATYPON_AUTHOR_COUNT_PATTERN = re.compile(r"^\+\s*\d+\s+authors?$", flags=re.IGNORECASE)
_AUTHOR_PIPELINE_CONTEXT: ContextVar[dict[str, Any] | None] = ContextVar(
    "_AUTHOR_PIPELINE_CONTEXT",
    default=None,
)


@dataclass(frozen=True)
class AuthorStep:
    name: str
    extractor: Callable[[str], list[str]]


class AuthorExtractionPipeline:
    def __init__(self, *steps: AuthorStep) -> None:
        self.steps = steps

    def __call__(self, html_text: str) -> list[str]:
        token = _AUTHOR_PIPELINE_CONTEXT.set({"html_text": html_text, "soup": None})
        try:
            for step in self.steps:
                authors = dedupe_authors(step.extractor(html_text))
                if authors:
                    return authors
            return []
        finally:
            _AUTHOR_PIPELINE_CONTEXT.reset(token)


def meta_jsonld_author_pipeline(
    article_types: set[str] | frozenset[str],
) -> AuthorExtractionPipeline:
    return AuthorExtractionPipeline(
        AuthorStep(
            "meta",
            partial(extract_meta_authors, keys={"citation_author", "dc.creator"}),
        ),
        AuthorStep(
            "jsonld", partial(extract_jsonld_authors, article_types=article_types)
        ),
    )


def normalized_author_tokens(value: str | None) -> list[str]:
    return [
        normalize_text(token)
        for token in str(value or "").split("|")
        if normalize_text(token)
    ]


def looks_like_author_name(text: str) -> bool:
    normalized = normalize_text(text)
    return bool(normalized) and any(character.isalpha() for character in normalized)


def looks_like_collective_author_text(text: str) -> bool:
    normalized = normalize_text(text).lower()
    if not normalized:
        return False
    if "et al" in normalized:
        return True
    return any(token in normalized.split() for token in COMMON_COLLECTIVE_AUTHOR_TOKENS)


AFFILIATION_TEXT_PATTERN = re.compile(
    r"(\bacademy\b|\bcenter\b|\bcentre\b|\bclinic\b|\bcollege\b|\bdepartment\b|\bdivision\b|"
    r"\bfaculty\b|\bfoundation\b|\bhospital\b|\binstitute\b|\blaborator(?:y|ies)\b|\blab\b|"
    r"\bmedical center\b|\bschool\b|\buniversit(?:y|é|a|à)\b|"
    r"大学|学院|研究所|研究院|研究中心|医院|病院|大学院"
    r")",
    flags=re.IGNORECASE,
)
CONTRIBUTION_TEXT_PATTERN = re.compile(r"\bcontributions?\s*:", flags=re.IGNORECASE)


def looks_like_affiliation_text(text: str) -> bool:
    normalized = normalize_text(text)
    if not normalized:
        return False
    if CONTRIBUTION_TEXT_PATTERN.search(normalized):
        return True
    if AFFILIATION_TEXT_PATTERN.search(normalized):
        return True
    return False


def is_ignored_author_text(
    text: str,
    *,
    ignored_text: Collection[str],
    count_pattern: Pattern[str] | None = None,
    reject_email: bool = False,
    reject_affiliation: bool = False,
    reject_affiliation_prefixes: tuple[str, ...] = (),
) -> bool:
    normalized = normalize_text(text).lower()
    if not normalized:
        return True
    if normalized in ignored_text:
        return True
    if normalized.startswith(("http://", "https://")) or "orcid.org" in normalized:
        return True
    if count_pattern is not None and count_pattern.fullmatch(normalized):
        return True
    if reject_email and ("@" in normalized or normalized.startswith("mailto:")):
        return True
    if any(normalized.startswith(prefix) for prefix in reject_affiliation_prefixes):
        return True
    return reject_affiliation and looks_like_affiliation_text(text)


def jsonld_types(node: Mapping[str, Any]) -> set[str]:
    raw_types = node.get("@type")
    if isinstance(raw_types, str):
        values = [raw_types]
    elif isinstance(raw_types, list):
        values = [item for item in raw_types if isinstance(item, str)]
    else:
        values = []
    return {normalize_text(value).lower() for value in values if normalize_text(value)}


def iter_jsonld_nodes(payload: Any) -> list[Mapping[str, Any]]:
    nodes: list[Mapping[str, Any]] = []
    queue: list[Any] = [payload]
    while queue:
        current = queue.pop(0)
        if isinstance(current, list):
            queue.extend(current)
            continue
        if not isinstance(current, Mapping):
            continue
        nodes.append(current)
        graph = current.get("@graph")
        if isinstance(graph, list):
            queue.extend(graph)
        elif isinstance(graph, Mapping):
            queue.append(graph)
    return nodes


def _schema_name_from_mapping(value: Mapping[str, Any]) -> str:
    direct_name = normalize_text(str(value.get("name") or ""))
    if direct_name:
        return direct_name
    return normalize_text(
        " ".join(
            part
            for part in (
                normalize_text(str(value.get("givenName") or "")),
                normalize_text(str(value.get("familyName") or "")),
            )
            if part
        )
    )


def _schema_author_names(value: Any) -> list[str]:
    if isinstance(value, list):
        authors: list[str] = []
        for item in value:
            authors.extend(_schema_author_names(item))
        return authors
    if isinstance(value, Mapping):
        candidate = _schema_name_from_mapping(value)
    else:
        candidate = normalize_text(str(value or ""))
    return [candidate] if looks_like_author_name(candidate) else []


def _expand_path_value(value: Any) -> list[Any]:
    if isinstance(value, list):
        return list(value)
    if value is None:
        return []
    return [value]


def _values_at_schema_path(node: Mapping[str, Any], path: str) -> list[Any]:
    values: list[Any] = [node]
    for key in path.split("."):
        next_values: list[Any] = []
        for value in values:
            if isinstance(value, Mapping):
                next_values.extend(_expand_path_value(value.get(key)))
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, Mapping):
                        next_values.extend(_expand_path_value(item.get(key)))
        values = next_values
    return values


def extract_schema_author_names(
    node: Mapping[str, Any],
    *,
    author_paths: tuple[str, ...] = ("author",),
) -> list[str]:
    authors: list[str] = []
    for path in author_paths:
        for value in _values_at_schema_path(node, path):
            authors.extend(_schema_author_names(value))
    return authors


def _step_authors(authors: list[str]) -> list[str]:
    # Pipelines deduplicate the winning step. Standalone callers need the same result.
    return (
        authors
        if _AUTHOR_PIPELINE_CONTEXT.get() is not None
        else dedupe_authors(authors)
    )


def extract_jsonld_authors(
    html_text: str,
    *,
    article_types: set[str] | frozenset[str],
    author_paths: tuple[str, ...] = ("author",),
) -> list[str]:
    authors: list[str] = []
    for payload in extract_script_json(
        _pipeline_soup_for_html(html_text), type_pattern="ld+json"
    ):
        for node in iter_jsonld_nodes(payload):
            if not (jsonld_types(node) & article_types):
                continue
            authors.extend(extract_schema_author_names(node, author_paths=author_paths))
    return _step_authors(authors)


def extract_meta_authors(html_text: str, *, keys: set[str]) -> list[str]:
    soup = _pipeline_soup_for_html(html_text)
    authors: list[str] = []
    for meta in soup.find_all("meta"):
        if not isinstance(meta, Tag):
            continue
        key = normalize_text(
            str(meta.get("name") or meta.get("property") or "")
        ).lower()
        if key not in keys:
            continue
        candidate = normalize_text(str(meta.get("content") or ""))
        if looks_like_author_name(candidate):
            authors.append(candidate)
    return _step_authors(authors)


def extract_property_authors(
    html_text: str,
    *,
    selectors: str,
    ignored_text: Collection[str],
    count_pattern: Pattern[str] | None = None,
    reject_email: bool = False,
) -> list[str]:
    soup = _pipeline_soup_for_html(html_text)
    authors: list[str] = []
    for node in soup.select(selectors):
        if not isinstance(node, Tag):
            continue
        given_node = node.select_one("[property='givenName']")
        family_node = node.select_one("[property='familyName']")
        name = normalize_text(
            " ".join(
                part
                for part in (
                    given_node.get_text(" ", strip=True)
                    if isinstance(given_node, Tag)
                    else "",
                    family_node.get_text(" ", strip=True)
                    if isinstance(family_node, Tag)
                    else "",
                )
                if normalize_text(part)
            )
        )
        if not name:
            name_node = node.select_one("[property='name']")
            if isinstance(name_node, Tag):
                name = normalize_text(name_node.get_text(" ", strip=True))
        if not name:
            fragments = [
                fragment
                for fragment in (normalize_text(item) for item in node.stripped_strings)
                if fragment
                and not is_ignored_author_text(
                    fragment,
                    ignored_text=ignored_text,
                    count_pattern=count_pattern,
                    reject_email=reject_email,
                )
            ]
            name = normalize_text(" ".join(fragments))
        if looks_like_author_name(name):
            authors.append(name)
    return _step_authors(authors)


def extract_selector_authors(
    html_text: str,
    *,
    selectors: tuple[str, ...],
    ignored_text: Collection[str],
    node_text: Callable[[Any], str],
    count_pattern: Pattern[str] | None = None,
    reject_email: bool = False,
    reject_affiliation: bool = False,
    reject_affiliation_prefixes: tuple[str, ...] = (),
) -> list[str]:
    soup = _pipeline_soup_for_html(html_text)
    authors: list[str] = []
    seen_nodes: set[int] = set()
    for selector in selectors:
        for node in soup.select(selector):
            if not isinstance(node, Tag):
                continue
            if id(node) in seen_nodes:
                continue
            seen_nodes.add(id(node))
            candidate = node_text(node)
            if is_ignored_author_text(
                candidate,
                ignored_text=ignored_text,
                count_pattern=count_pattern,
                reject_email=reject_email,
                reject_affiliation=reject_affiliation,
                reject_affiliation_prefixes=reject_affiliation_prefixes,
            ):
                continue
            if looks_like_author_name(candidate):
                authors.append(candidate)
    return _step_authors(authors)


def _pipeline_soup_for_html(html_text: str) -> BeautifulSoup:
    context = _AUTHOR_PIPELINE_CONTEXT.get()
    if context is not None and context["html_text"] != html_text:
        context = None
    if context is not None and context["soup"] is not None:
        return context["soup"]
    soup = primary_html(html_text) or BeautifulSoup(html_text, choose_parser())
    if context is not None:
        context["soup"] = soup
    return soup

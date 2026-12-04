"""Source context for article access evidence."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlsplit

from bs4 import BeautifulSoup, Tag
from soupsieve import SoupSieve
from soupsieve import compile as compile_selector

from ..publisher_identity import extract_doi, extract_doi_from_url, normalize_doi
from ..utils import normalize_text

if TYPE_CHECKING:
    from ..extraction.html.availability_policy import AvailabilityPolicy

HIDDEN_SELECTOR = (
    "template, noscript, [hidden], [aria-hidden='true'], .hidden, .d-none, "
    ".is-hidden, .u-hide, .modal:not(.show, [aria-modal='true']), "
    "[id^='core-collateral-'][data-active-pane='false']"
)
_HIDDEN_STYLE = re.compile(
    r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b", re.I
)

ABSTRACT_SELECTOR = (
    "#abstract, #abstracts, [role='doc-abstract'], .abstract, .abstractSection, "
    ".abstractInFull, .abstractInHTML, .hlFld-Abstract, .article-abstract, "
    "[data-title='Abstract'], #Abs1, .c-article-section__content[id^='Abs']"
)
NON_ACCESS_CONTENT_SELECTOR = (
    "figure, figcaption, .figure, .fig, .caption, table, .table-wrap, .tableWrap, "
    "blockquote, q, cite, pre, code, aside, footer, "
    ".data-availability, [data-title='data availability' i], "
    ".references, #references, .ref-list, .bibliography, [role='doc-bibliography'], "
    ".recommended, .recommendations, .related, .related-articles, "
    "[data-title='References'], .c-article-references, .c-article-supplementary__item, "
    "[data-title='Acknowledgements'], #author-information-section, #article-info-section, "
    ".citation-details, .articleMetadata, .supplementary-material, .snippet-text, "
    "#core-collateral-fulltext-options:not([data-active-pane='true'])"
)

_ACCESS_ATTRIBUTE_SELECTOR = "[data-article-access], [data-article-access-type]"
DENIAL_WIDGET_SELECTOR = ".accessDenialWidget, #accessDenialWidget"
_GATE_SELECTOR = (
    "#no-access-message, .access-denial, .access-denied, .article-access, "
    ".paywall, #paywall, [data-test='paywall'], .access-options, .access-widget, "
    + DENIAL_WIDGET_SELECTOR
)
ABSTRACT_ACCESS_VALUES = frozenset(
    {"abstract", "summary", "preview", "teaser", "limited"}
)
DENIED_ACCESS_VALUES = frozenset({"denied", "subscription", "restricted", "paywall"})

_DOI_PATH_START = re.compile(r"(?:^|/)10\.\d{4,9}/")


def article_route_path(url: str | None) -> str:
    path = unquote(urlsplit(url or "").path).lower()
    match = _DOI_PATH_START.search(path)
    return path[: match.start() + 1] if match else path


def url_article_location(url: str) -> tuple[str, str, str]:
    parts = urlsplit(url)
    return parts.scheme.lower(), parts.netloc.lower(), unquote(parts.path)


def observed_article_doi(soup: BeautifulSoup, source_url: str = "") -> str:
    node = soup.select_one(
        "head meta[name='citation_doi' i], head meta[name='publication_doi' i], "
        "head meta[name='dc.identifier' i], meta[name='citation_doi' i], "
        "meta[name='publication_doi' i]"
    )
    return (
        extract_doi(str(node.get("content") or "")) if node else ""
    ) or normalize_doi(extract_doi_from_url(source_url))


_HIDDEN_NODE = compile_selector(HIDDEN_SELECTOR)


def _node_is_hidden(node: Tag) -> bool:
    return _HIDDEN_NODE.match(node) or bool(
        _HIDDEN_STYLE.search(str(node.get("style") or ""))
    )


def _in_access_scope(node: Tag, doi: str, exclude: SoupSieve | None) -> bool:
    for parent in (node, *node.parents):
        if _node_is_hidden(parent) or (exclude is not None and exclude.match(parent)):
            return False
        owner = parent.get("data-article-doi") or parent.get("data-doi")
        if doi and owner and normalize_doi(str(owner)) != doi:
            return False
    return True


def iter_access_nodes(
    soup: BeautifulSoup, selector: str, doi: str, *, exclude: str = ""
) -> Iterator[Tag]:
    excluded = compile_selector(exclude) if exclude else None
    return (
        node for node in soup.select(selector) if _in_access_scope(node, doi, excluded)
    )


def article_access_values(node: Tag) -> set[str]:
    return {
        str(node.get(attr) or "").strip().lower()
        for attr in ("data-article-access", "data-article-access-type")
    }


def iter_article_access_markers(soup: BeautifulSoup, doi: str) -> Iterator[Tag]:
    return iter_access_nodes(
        soup,
        f"{DENIAL_WIDGET_SELECTOR}, {_ACCESS_ATTRIBUTE_SELECTOR}",
        doi,
        exclude=NON_ACCESS_CONTENT_SELECTOR,
    )


def iter_access_gates(
    soup: BeautifulSoup, doi: str, provider_selectors: str = ""
) -> Iterator[Tag]:
    selectors = (
        f"{_GATE_SELECTOR}, {provider_selectors}"
        if provider_selectors
        else _GATE_SELECTOR
    )
    return iter_access_nodes(soup, selectors, doi, exclude=NON_ACCESS_CONTENT_SELECTOR)


@dataclass(frozen=True)
class AccessTextEvidence:
    node: Tag
    basis: str
    standalone: bool
    in_gate: bool


def access_text_evidence(
    soup: BeautifulSoup, doi: str, rules: AvailabilityPolicy
) -> list[AccessTextEvidence]:
    """Find complete notices and labels backed by visible access controls."""
    from ..extraction.html.signals import (
        ARTICLE_ACCESS_DENIAL,
        matched_access_gate_patterns,
        standalone_access_notice,
    )

    excluded = compile_selector(
        ", ".join(
            filter(
                None,
                (
                    NON_ACCESS_CONTENT_SELECTOR,
                    ABSTRACT_SELECTOR,
                    rules.paywall_remove_selectors,
                ),
            )
        )
    )
    gate_pattern = re.compile(
        r"purchase options|buy online access|sign in\s+or purchase"
        + ("|" + rules.paywall_gate_pattern if rules.paywall_gate_pattern else ""),
        re.I,
    )
    generic_gate = compile_selector(_GATE_SELECTOR)
    gates = {
        id(node): node
        for node in iter_access_gates(soup, doi, rules.paywall_gate_selectors)
        if not rules.paywall_gate_text
        or generic_gate.match(node)
        or normalize_text(node.get_text(" ", strip=True)) == rules.paywall_gate_text
    }
    controls = compile_selector(
        "button, input[type='submit'], [role='button'], a[href]"
    )
    enclosing_text = compile_selector(
        "p, li, a, button, h1, h2, h3, h4, h5, h6, [role='paragraph']"
    )
    notice_tags = ("p", "h2", "h3", "h4", "h5", "h6", "div", "section", "span")
    nested_scope = compile_selector(
        f"{excluded.pattern}, {HIDDEN_SELECTOR}, [data-doi], [data-article-doi], [style]"
    )
    access_vocabulary = re.compile(
        r"access|subscri|purchas|entitl|buy|rent|(?:sign|log)[ -]?in", re.I
    )
    # Gate roots can be custom elements. The remaining candidates are controls
    # and individual text blocks, so the page's aggregate text is never evidence.
    candidates = dict(gates)
    candidates.update(
        (id(node), node)
        for node in soup.find_all([*notice_tags, "button", "input", "a"])
    )
    evidence: list[AccessTextEvidence] = []
    for node in candidates.values():
        if (
            node.name in {"div", "section"}
            and id(node) not in gates
            and node.find(["p", "h2", "h3", "div", "section"])
        ):
            continue
        raw_text = (
            (node.get("value") or "")
            if node.name == "input"
            else node.get_text(" ", strip=True)
        )
        if not access_vocabulary.search(raw_text):
            continue
        text = normalize_text(raw_text)
        notice = standalone_access_notice(text)
        in_gate = any(id(parent) in gates for parent in (node, *node.parents))
        is_control = controls.match(node) and (
            node.name != "a" or not node.find_parent(["p", "li", "h2", "h3"])
        )
        basis = notice
        if not notice and (in_gate or is_control):
            denial = ARTICLE_ACCESS_DENIAL.search(text) if in_gate else None
            gate_label = gate_pattern.search(text)
            labels = matched_access_gate_patterns(text)
            if denial:
                basis = denial.group(0)
            elif gate_label and (
                in_gate or gate_label.group(0).lower() == text.lower()
            ):
                basis = gate_label.group(0)
            else:
                basis = next(
                    (label for label in labels if in_gate or label == text.lower()),
                    basis,
                )
        if not basis or not _in_access_scope(node, doi, excluded):
            continue
        if any(
            child.get_text(strip=True) and not _in_access_scope(child, doi, excluded)
            for child in nested_scope.select(node)
        ):
            continue
        standalone = (
            bool(notice)
            and not is_control
            and not any(enclosing_text.match(parent) for parent in node.parents)
        )
        if in_gate or is_control or standalone:
            evidence.append(AccessTextEvidence(node, basis, standalone, in_gate))
    return evidence

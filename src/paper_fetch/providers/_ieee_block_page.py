"""IEEE access/block page detection."""

from __future__ import annotations

import re

from bs4 import BeautifulSoup, Tag

from ..extraction.html.html_tags import HTML_DROP_TAGS
from ..extraction.html.parsing import choose_parser
from ..extraction.html.provider_rules import (
    COMMON_ACCESS_BLOCK_TOKENS,
    availability_rules_for_provider,
)
from ..quality._access_dom import access_text_evidence, observed_article_doi
from ..runtime import RuntimeContext
from ..utils import normalize_text
from ._ieee_html_rules import IEEE_ACCESS_BLOCK_TEXT_TOKENS

IEEE_BLOCK_PAGE_SCANNER_VERSION = "article-access-controls-v5"


def _contains_ieee_block_page_token(text: str) -> bool:
    lowered = normalize_text(text).lower()
    return any(token in lowered for token in IEEE_ACCESS_BLOCK_TEXT_TOKENS)


def isolate_ieee_access_text(article: Tag) -> None:
    """Leave access notices in a diagnostic DOM without scanning authored prose."""
    gates = [
        gate.extract()
        for gate in article.select(
            ".stats-document-banner-purchaseOrSignIn, .challenge, #challenge-container, "
            ".paywall, #paywall, [data-test=paywall], [aria-modal=true]"
        )
    ]
    for node in article.select(
        ".section, .section_2, section, p, h1, h2, h3, h4, h5, h6, "
        "li, blockquote, figure, table, .figure-full, .algorithm"
    ):
        for value in list(node.strings):
            value.extract()
    article.extend(gates)


def _scan_ieee_block_page_tokens(html_text: str, doi: str = "") -> bool:
    if not _contains_ieee_block_page_token(html_text):
        return False

    html_for_parse = re.sub(r"^\s*<\?xml[^>]*>\s*", "", html_text)
    soup = BeautifulSoup(html_for_parse, choose_parser())
    if access_text_evidence(
        soup, doi or observed_article_doi(soup), availability_rules_for_provider("ieee")
    ):
        return True
    for node in list(soup.find_all(HTML_DROP_TAGS)):
        node.decompose()
    article = soup.select_one("#article")
    if article is not None:
        isolate_ieee_access_text(article)
    visible_text = normalize_text(soup.get_text(" ", strip=True)).lower()
    return any(token in visible_text for token in COMMON_ACCESS_BLOCK_TOKENS)


def _looks_like_ieee_block_page(
    html_text: str,
    *,
    context: RuntimeContext | None = None,
    source_url: str | None = None,
    doi: str = "",
) -> bool:
    if not isinstance(context, RuntimeContext):
        return _scan_ieee_block_page_tokens(html_text, doi)
    key = context.build_parse_cache_key(
        provider="ieee",
        role="access_block_page",
        source=source_url,
        body=html_text,
        parser=f"BeautifulSoup:{choose_parser()}",
        config={
            "scanner_version": IEEE_BLOCK_PAGE_SCANNER_VERSION,
            "doi": doi,
            "tokens": IEEE_ACCESS_BLOCK_TEXT_TOKENS,
            "drop_tags": HTML_DROP_TAGS,
        },
    )
    return bool(
        context.get_or_set_parse_cache(
            key, lambda: _scan_ieee_block_page_tokens(html_text, doi)
        )
    )

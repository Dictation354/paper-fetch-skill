"""Helpers for extracting and constructing publisher PDF fallback candidates."""

from __future__ import annotations

import html
import re
import urllib.parse
from collections.abc import Mapping
from typing import Any

from bs4 import BeautifulSoup

from ..extraction.html._metadata import raw_html_meta_values
from ..extraction.html.parsing import choose_parser
from ..extraction.html.ui_tokens import DOWNLOAD_PDF_LABEL
from ..http import is_pdf_content_type
from ..utils import normalize_text
from ._pdf_document import non_article_pdf_reason

PDF_LINK_TEXT_TOKENS = ("pdf", DOWNLOAD_PDF_LABEL, "full text pdf", "view pdf")
PDF_URL_COMMON_TOKENS = (".pdf", "download=true")
HTML_DISCOVERY_PDF_URL_TOKENS = ("/pdf", "/epdf", "/pdfdirect", "/pdfft")
BROWSER_WORKFLOW_PDF_URL_PREFIX_TOKENS = (
    "/doi/pdf/",
    "/doi/pdfdirect/",
    "/doi/epdf/",
    "/downloadpdf/",
    "/fullpdf",
)
# HTML discovery accepts broad href shapes because labels/content types can
# disambiguate; browser workflow Crossref links stay limited to known PDF lanes.
PDF_HREF_TOKENS = (*PDF_URL_COMMON_TOKENS, *HTML_DISCOVERY_PDF_URL_TOKENS)
BROWSER_WORKFLOW_PDF_URL_TOKENS = (
    *PDF_URL_COMMON_TOKENS,
    *BROWSER_WORKFLOW_PDF_URL_PREFIX_TOKENS,
)
PDF_JS_DEFAULT_URL_RE = re.compile(
    r"PDFViewerApplicationOptions\.set\(\s*['\"]defaultUrl['\"]\s*,\s*['\"]([^'\"]+)['\"]",
    flags=re.IGNORECASE,
)


def _append_candidate(
    candidates: list[str], candidate: str | None, *, source_url: str | None = None
) -> None:
    normalized = normalize_text(candidate)
    if not normalized:
        return
    if source_url:
        normalized = urllib.parse.urljoin(source_url, normalized)
    parsed = urllib.parse.urlparse(normalized)
    if parsed.scheme not in {"http", "https"} or not normalize_text(parsed.netloc):
        return
    if non_article_pdf_reason(normalized):
        return
    if normalized not in candidates:
        candidates.append(normalized)


def _append_html_candidates(
    candidates: list[str],
    candidate: str | None,
    *,
    source_url: str | None = None,
) -> None:
    normalized = normalize_text(candidate)
    if not normalized:
        return
    _append_candidate(candidates, normalized, source_url=source_url)
    absolute = urllib.parse.urljoin(source_url or "", normalized)
    parsed = urllib.parse.urlparse(absolute)
    for key, values in urllib.parse.parse_qs(
        parsed.query, keep_blank_values=True
    ).items():
        if normalize_text(key).lower() not in {"file", "pdf", "src", "url"}:
            continue
        for value in values:
            lowered_value = normalize_text(value).lower()
            if any(token in lowered_value for token in PDF_HREF_TOKENS):
                _append_candidate(candidates, value, source_url=absolute)


def _fulltext_links(metadata: Mapping[str, Any]):
    for item in metadata.get("fulltext_links") or ():
        if isinstance(item, Mapping) and (
            url := normalize_text(str(item.get("url") or ""))
        ):
            yield url, normalize_text(str(item.get("content_type") or "")).lower()


def extract_pdf_url_from_metadata_links(
    metadata: Mapping[str, Any], *, tokens: tuple[str, ...] = PDF_HREF_TOKENS
) -> str | None:
    return next(
        (
            url
            for url, content_type in _fulltext_links(metadata)
            if any(token in url.lower() for token in tokens)
            or is_pdf_content_type(content_type)
        ),
        None,
    )


def build_direct_pdf_candidates(
    metadata: Mapping[str, Any],
    *,
    source_url: str,
    direct_pdf_url: str,
) -> list[str]:
    candidates: list[str] = []
    for value in raw_html_meta_values(metadata, "citation_pdf_url"):
        candidates.append(urllib.parse.urljoin(source_url, value))
    for url, content_type in _fulltext_links(metadata):
        if "pdf" in content_type or "pdf" in url.lower():
            candidates.append(urllib.parse.urljoin(source_url, url))
    candidates.append(direct_pdf_url)
    return list(dict.fromkeys(candidate for candidate in candidates if candidate))


def looks_like_browser_workflow_pdf_url(url: str | None) -> bool:
    normalized = normalize_text(url).lower()
    return bool(normalized) and any(
        token in normalized for token in BROWSER_WORKFLOW_PDF_URL_TOKENS
    )


def extract_pdf_url_from_crossref(metadata: Mapping[str, Any]) -> str | None:
    return extract_pdf_url_from_metadata_links(
        metadata, tokens=BROWSER_WORKFLOW_PDF_URL_TOKENS
    )


def extract_pdf_candidate_urls_from_html(html_text: str, source_url: str) -> list[str]:
    candidates: list[str] = []

    soup = BeautifulSoup(html_text, choose_parser())

    for meta in soup.find_all("meta"):
        content = normalize_text(meta.get("content"))
        if not content:
            continue
        meta_key = normalize_text(
            meta.get("name") or meta.get("property") or meta.get("itemprop")
        ).lower()
        if (
            "citation_pdf_url" in meta_key
            or meta_key.endswith("pdf_url")
            or meta_key == "pdf_url"
        ):
            _append_html_candidates(candidates, content, source_url=source_url)

    for node in soup.find_all(["a", "link", "iframe", "embed", "object"]):
        # References and site footers can link to other papers or user manuals.
        if any(
            ancestor.name == "footer"
            or ancestor.get("role") in {"doc-bibliography", "contentinfo"}
            or set(ancestor.get("class") or ())
            & {
                "ref-list",
                "ref-body",
                "ref-content",
                "mixed-citation",
                "references",
                "theme-footer",
                "footer-nav",
            }
            for ancestor in node.parents
            if getattr(ancestor, "attrs", None)
        ):
            continue
        target = normalize_text(node.get("href") or node.get("src") or node.get("data"))
        if not target:
            continue
        lowered_href = target.lower()
        content_type = normalize_text(node.get("type")).lower()
        label = normalize_text(
            " ".join(
                filter(
                    None,
                    [
                        node.get_text(" ", strip=True),
                        node.get("title"),
                        node.get("aria-label"),
                    ],
                )
            )
        ).lower()
        if non_article_pdf_reason(target, label=label):
            continue
        if (
            any(token in lowered_href for token in PDF_HREF_TOKENS)
            or any(token in label for token in PDF_LINK_TEXT_TOKENS)
            or "pdf" in content_type
        ):
            _append_html_candidates(candidates, target, source_url=source_url)

    for script in soup.find_all("script"):
        script_text = (
            script.string
            if script.string is not None
            else script.get_text(" ", strip=False)
        )
        for match in PDF_JS_DEFAULT_URL_RE.finditer(str(script_text or "")):
            target = html.unescape(match.group(1))
            lowered_target = normalize_text(target).lower()
            if any(token in lowered_target for token in PDF_HREF_TOKENS):
                _append_html_candidates(candidates, target, source_url=source_url)

    return candidates

"""arXiv metadata derivation and official HTML frontmatter helpers."""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, cast
from urllib.parse import urljoin

from ..arxiv_id import (
    arxiv_id_from_doi,
    arxiv_id_from_query,
    canonical_arxiv_abs_url,
    canonical_arxiv_doi,
    canonical_arxiv_html_url,
    canonical_arxiv_pdf_url,
    normalize_arxiv_id,
)
from ..extraction.html.semantics import SECTION_HEADING_PATTERN
from ..http import PDF_MIME_TYPE
from ..metadata.types import MetadataMergeRule, ProviderMetadata, merge_metadata_layers
from ..publication_dates import normalize_publication_dates, publication_date
from ..publisher_identity import normalize_doi
from ..reason_codes import IDENTITY_MISMATCH, NO_RESULT, NOT_SUPPORTED
from ..utils import dedupe_authors, normalize_text
from ._arxiv_authors import extract_arxiv_authors
from ._arxiv_html import (
    Tag,
    _arxiv_ar5iv_selectors,
    _arxiv_select_one,
    _clean_arxiv_frontmatter_text,
)
from .base import ProviderFailure

_ARXIV_WATERMARK_PATTERN = re.compile(
    r"arxiv:\s*(?P<arxiv_id>[^\s\[]+)(?:\s+\[(?P<category>[^\]]+)\])?(?:\s+(?P<date>\d{1,2}\s+[A-Za-z]{3}\s+\d{4}))?",
    flags=re.IGNORECASE,
)
_ARXIV_LIST_KEYS = frozenset(
    {
        "authors",
        "keywords",
        "license_urls",
        "fulltext_links",
        "categories",
    }
)
_ARXIV_SKIP_KEYS = frozenset({"source_url", "references"})
_ARXIV_SCALAR_KEYS = (
    "provider",
    "official_provider",
    "doi",
    "external_doi",
    "title",
    "abstract",
    "updated",
    "journal_title",
    "publisher",
    "landing_page_url",
    "arxiv_id",
    "primary_category",
    "pdf_url",
    "html_url",
)
_ARXIV_APPEND_MERGE_RULE = MetadataMergeRule(
    overwrite=_ARXIV_SCALAR_KEYS,
    concat_unique=tuple(_ARXIV_LIST_KEYS),
)
_ARXIV_ABSTRACT_MERGE_RULE = MetadataMergeRule(
    overwrite=(*_ARXIV_SCALAR_KEYS, *_ARXIV_LIST_KEYS),
)
_ARXIV_TEXT_LIST_RULE = MetadataMergeRule(concat_unique=("values",))


def _mergeable_arxiv_layer(layer: Mapping[str, Any] | None) -> dict[str, Any]:
    if not isinstance(layer, Mapping):
        return {}
    return {
        key: value
        for key, value in layer.items()
        if key not in _ARXIV_SKIP_KEYS and value not in (None, "", [])
    }


def _first_header_value(
    headers: Mapping[str, Any] | None, key: str, default: str = ""
) -> str:
    lowered = key.lower()
    for raw_key, value in (headers or {}).items():
        if str(raw_key).lower() == lowered:
            return str(value or default)
    return default


def _dedupe_metadata_text_values(values: Sequence[Any]) -> list[str]:
    merged = merge_metadata_layers(
        [{"values": list(values)}],
        rule=_ARXIV_TEXT_LIST_RULE,
    )
    return list(merged.get("values") or [])


def abstract_page_version(abstract, requested_id: str) -> str:
    citation = abstract.select_one('meta[name="citation_arxiv_id"]')
    link = abstract.select_one("#abs .arxividv a[href]")
    observed = normalize_arxiv_id(citation.get("content")) if citation else ""
    version_url = (
        urljoin(canonical_arxiv_abs_url(requested_id), link["href"]) if link else ""
    )
    version = arxiv_id_from_query(version_url)
    if (
        not abstract.select_one("#abs h1.title")
        or not observed
        or not re.search(r"v\d+$", version)
    ):
        raise ProviderFailure(
            NO_RESULT, "arXiv abstract page has no verifiable paper/version."
        )
    base = re.sub(r"v\d+$", "", version)
    if (
        version_url != canonical_arxiv_abs_url(version)
        or re.sub(r"v\d+$", "", observed) != base
        or requested_id not in {version, base}
        or observed not in {base, version}
    ):
        raise ProviderFailure(
            IDENTITY_MISMATCH,
            "arXiv abstract page identifier does not match requested paper/version.",
        )
    return version


def metadata_from_abstract(abstract, requested_id: str) -> ProviderMetadata:
    version = abstract_page_version(abstract, requested_id)

    def meta(name):
        tag = abstract.find("meta", attrs={"name": name})
        return normalize_text(tag.get("content")) if tag else ""

    def field(selector):
        node = abstract.select_one(selector)
        if not node:
            return ""
        return normalize_text(
            " ".join(
                str(text)
                for text in node.find_all(string=True)
                if not text.find_parent(class_="descriptor")
            )
        )

    subjects = field("#abs .subjects")
    categories = re.findall(r"\(([^()]+)\)(?=\s*(?:;|$))", subjects)
    dates = {}
    for label in abstract.select(".submission-history strong"):
        date = re.search(r"\d{1,2} [A-Za-z]+ \d{4}", str(label.next_sibling))
        if date:
            dates[label.get_text(strip=True).strip("[]")] = _arxiv_date_to_iso(date[0])
    issued = dates.get("v1") or meta("citation_date").replace("/", "-")
    doi_link = abstract.select_one("#abs .doi a[href], #abs #doi-link")
    external = meta("citation_doi") or (doi_link.get("href") if doi_link else "")
    external = normalize_doi(external)
    return _minimal_arxiv_metadata(
        version,
        doi=None,
        metadata={
            "title": meta("citation_title") or field("#abs h1.title"),
            "authors": [
                node.get_text(" ", strip=True)
                for node in abstract.select("#abs .authors a")
            ],
            "abstract": meta("citation_abstract") or field("#abs blockquote.abstract"),
            "primary_category": categories[0] if categories else None,
            "categories": categories,
            "keywords": categories,
            "publication_dates": publication_date("issued", issued, "arxiv:published"),
            "citation_pdf_url": canonical_arxiv_pdf_url(version)
            if arxiv_id_from_query(meta("citation_pdf_url"))
            in {version, version.rsplit("v", 1)[0]}
            else None,
            "updated": dates.get("v" + version.rsplit("v", 1)[1]),
            "external_doi": external
            if external and not arxiv_id_from_doi(external)
            else None,
        },
    )


def _arxiv_id_from_metadata_or_doi(doi: str | None, metadata: Mapping[str, Any]) -> str:
    requested = arxiv_id_from_doi(doi)
    if re.search(r"v\d+$", requested):
        return requested
    return (
        normalize_arxiv_id(str(metadata.get("arxiv_id") or ""))
        or arxiv_id_from_doi(str(metadata.get("doi") or ""))
        or requested
        or arxiv_id_from_query(str(metadata.get("landing_page_url") or ""))
        or arxiv_id_from_query(str(metadata.get("html_url") or ""))
        or arxiv_id_from_query(str(metadata.get("pdf_url") or ""))
        or arxiv_id_from_query(str(metadata.get("url") or ""))
        or arxiv_id_from_query(str(metadata.get("entry_id") or ""))
    )


def _default_arxiv_fulltext_links(arxiv_id: str, pdf_url: str) -> list[dict[str, Any]]:
    return [
        {
            "url": canonical_arxiv_html_url(arxiv_id),
            "content_type": "text/html",
            "content_version": arxiv_id,
            "intended_application": "full_text",
        },
        {
            "url": pdf_url,
            "content_type": PDF_MIME_TYPE,
            "content_version": arxiv_id,
            "intended_application": "full_text",
        },
    ]


def _minimal_arxiv_metadata(
    arxiv_id: str,
    *,
    doi: str | None,
    metadata: Mapping[str, Any],
) -> ProviderMetadata:
    pdf_url = canonical_arxiv_pdf_url(arxiv_id)
    merged: dict[str, Any] = dict(metadata or {})
    merged.pop("source_url", None)
    merged.update(
        {
            "provider": "arxiv",
            "official_provider": True,
            "doi": canonical_arxiv_doi(arxiv_id)
            or normalize_text(doi)
            or normalize_text(metadata.get("doi"))
            or None,
            "journal_title": normalize_text(metadata.get("journal_title")) or "arXiv",
            "publisher": normalize_text(metadata.get("publisher")) or "arXiv",
            "landing_page_url": canonical_arxiv_abs_url(arxiv_id),
            "arxiv_id": arxiv_id,
            "pdf_url": pdf_url,
            "html_url": canonical_arxiv_html_url(arxiv_id),
        }
    )
    merged.setdefault("title", normalize_text(metadata.get("title")) or None)
    merged.setdefault("abstract", normalize_text(metadata.get("abstract")) or None)
    merged.setdefault("authors", list(metadata.get("authors") or []))
    merged.setdefault("keywords", list(metadata.get("keywords") or []))
    merged.setdefault("license_urls", list(metadata.get("license_urls") or []))
    merged.setdefault("references", list(metadata.get("references") or []))
    merged["fulltext_links"] = _default_arxiv_fulltext_links(arxiv_id, pdf_url)
    return cast(ProviderMetadata, merged)


def minimal_arxiv_metadata(
    arxiv_id: str,
    *,
    doi: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> ProviderMetadata:
    """Build route metadata that is sufficient to fetch arXiv HTML/PDF."""

    normalized = normalize_arxiv_id(arxiv_id)
    if not normalized:
        raise ProviderFailure(NOT_SUPPORTED, "A valid arXiv ID is required.")
    return _minimal_arxiv_metadata(normalized, doi=doi, metadata=metadata or {})


def arxiv_metadata_probe_short_circuit(doi: str) -> ProviderMetadata | None:
    arxiv_id = arxiv_id_from_doi(doi)
    if not arxiv_id:
        return None
    return minimal_arxiv_metadata(arxiv_id, doi=doi, metadata={})


def _arxiv_date_to_iso(value: str | None) -> str | None:
    normalized = normalize_text(value)
    if not normalized:
        return None
    for fmt in ("%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(normalized, fmt).date().isoformat()
        except ValueError:
            continue
    return normalized


def _extract_arxiv_watermark_metadata(root: Any) -> dict[str, Any]:
    if not isinstance(root, Tag):
        return {}
    candidates = []
    for selector in _arxiv_ar5iv_selectors("watermark"):
        candidates.extend(root.select(selector))
    for node in candidates:
        text = normalize_text(
            node.get_text(" ", strip=True) if isinstance(node, Tag) else ""
        )
        match = _ARXIV_WATERMARK_PATTERN.search(text)
        if match is None:
            continue
        arxiv_id = normalize_arxiv_id(match.group("arxiv_id"))
        if not arxiv_id:
            continue
        primary_category = normalize_text(match.group("category"))
        return {
            "arxiv_id": arxiv_id,
            "primary_category": primary_category or None,
            "publication_dates": publication_date(
                "unspecified",
                _arxiv_date_to_iso(match.group("date")),
                "arxiv:watermark",
            ),
        }
    return {}


def _extract_arxiv_html_frontmatter(
    soup: Any,
    article: Any,
    source_url: str,
    *,
    metadata: Mapping[str, Any],
) -> dict[str, Any]:
    if not isinstance(article, Tag):
        return {}
    arxiv_id = _arxiv_id_from_metadata_or_doi(
        str(metadata.get("doi") or ""), metadata
    ) or arxiv_id_from_query(source_url)
    watermark_metadata = _extract_arxiv_watermark_metadata(soup)
    arxiv_id = normalize_arxiv_id(watermark_metadata.get("arxiv_id")) or arxiv_id

    title_node = _arxiv_select_one(article, "document_title")
    title = (
        _clean_arxiv_frontmatter_text(title_node) if isinstance(title_node, Tag) else ""
    )
    abstract_node = _arxiv_select_one(article, "abstract")
    abstract = ""
    if isinstance(abstract_node, Tag):
        abstract_clone = copy.deepcopy(abstract_node)
        if isinstance(abstract_clone, Tag):
            for heading_selector in _arxiv_ar5iv_selectors("abstract_heading"):
                for heading in abstract_clone.select(heading_selector):
                    heading.decompose()
            for heading in abstract_clone.find_all(SECTION_HEADING_PATTERN):
                heading.decompose()
            abstract = _clean_arxiv_frontmatter_text(abstract_clone)

    html_metadata: dict[str, Any] = {
        "provider": "arxiv",
        "official_provider": True,
        "journal_title": "arXiv",
        "publisher": "arXiv",
    }
    if arxiv_id:
        html_metadata.update(
            {
                "doi": canonical_arxiv_doi(arxiv_id),
                "arxiv_id": arxiv_id,
                "landing_page_url": canonical_arxiv_abs_url(arxiv_id),
                "html_url": canonical_arxiv_html_url(arxiv_id),
                "pdf_url": canonical_arxiv_pdf_url(arxiv_id),
                "fulltext_links": _default_arxiv_fulltext_links(
                    arxiv_id, canonical_arxiv_pdf_url(arxiv_id)
                ),
            }
        )
    if title:
        html_metadata["title"] = title
    authors = extract_arxiv_authors(article)
    if authors:
        html_metadata["authors"] = authors
    if abstract:
        html_metadata["abstract"] = abstract
    if watermark_metadata.get("publication_dates"):
        html_metadata["publication_dates"] = normalize_publication_dates(
            [
                *(html_metadata.get("publication_dates") or []),
                *watermark_metadata["publication_dates"],
            ]
        )
    if watermark_metadata.get("primary_category"):
        html_metadata["primary_category"] = watermark_metadata["primary_category"]
        html_metadata["categories"] = [watermark_metadata["primary_category"]]
        html_metadata["keywords"] = [watermark_metadata["primary_category"]]
    html_metadata.pop("source_url", None)
    return html_metadata


def _merge_arxiv_metadata_layers(
    derived_metadata: Mapping[str, Any],
    *,
    html_metadata: Mapping[str, Any] | None = None,
    abstract_metadata: Mapping[str, Any] | None = None,
    references: Sequence[Mapping[str, Any]] | None = None,
) -> ProviderMetadata:
    merged = merge_metadata_layers(
        [
            _mergeable_arxiv_layer(derived_metadata),
            _mergeable_arxiv_layer(html_metadata),
        ],
        rule=_ARXIV_APPEND_MERGE_RULE,
    )
    merged = merge_metadata_layers(
        [merged, _mergeable_arxiv_layer(abstract_metadata)],
        rule=_ARXIV_ABSTRACT_MERGE_RULE,
    )

    arxiv_id = normalize_arxiv_id(str(merged.get("arxiv_id") or ""))
    if arxiv_id:
        merged["doi"] = canonical_arxiv_doi(arxiv_id)
        merged["landing_page_url"] = canonical_arxiv_abs_url(arxiv_id)
        merged["html_url"] = canonical_arxiv_html_url(arxiv_id)
        merged["pdf_url"] = normalize_text(
            merged.get("pdf_url")
        ) or canonical_arxiv_pdf_url(arxiv_id)
        merged["fulltext_links"] = _default_arxiv_fulltext_links(
            arxiv_id, normalize_text(merged.get("pdf_url"))
        )
    merged["provider"] = "arxiv"
    merged["official_provider"] = True
    merged["journal_title"] = normalize_text(merged.get("journal_title")) or "arXiv"
    merged["publisher"] = normalize_text(merged.get("publisher")) or "arXiv"
    # A versioned HTML author list is an ordered list, not additive metadata.
    # Appending alternate spellings creates duplicate people when initials or spelling
    # differ from the paper (observed in the Wunder and MoE-Prism originals).
    html_authors = dedupe_authors(
        [str(item) for item in (html_metadata or {}).get("authors") or []]
    )
    abstract_authors = dedupe_authors(
        [str(item) for item in (abstract_metadata or {}).get("authors") or []]
    )
    # LaTeXML can put coauthors in affiliation nodes (GAN). Keep the complete
    # abstract-page list in that case, without concatenating alternate name spellings.
    merged["authors"] = (
        abstract_authors
        if len(abstract_authors) > len(html_authors)
        else html_authors or dedupe_authors(list(merged.get("authors") or []))
    )
    merged["keywords"] = _dedupe_metadata_text_values(
        [
            *((html_metadata or {}).get("keywords") or []),
            *(merged.get("keywords") or []),
        ]
    )
    merged["license_urls"] = _dedupe_metadata_text_values(
        list(merged.get("license_urls") or [])
    )
    if references:
        merged["references"] = [dict(item) for item in references]
    else:
        merged["references"] = list(merged.get("references") or [])
    merged.pop("source_url", None)
    return cast(ProviderMetadata, merged)

"""arXiv metadata derivation and official HTML frontmatter helpers."""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import datetime
from typing import Any, cast
from urllib.parse import urljoin

from bs4 import Tag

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
from ..extraction.html.shared import source_selector
from ..http import PDF_MIME_TYPE
from ..metadata.types import MetadataMergeRule, ProviderMetadata, merge_metadata_layers
from ..models.attribution import AuthorRecord
from ..publication_dates import normalize_publication_dates, publication_date
from ..publisher_identity import normalize_doi
from ..reason_codes import IDENTITY_MISMATCH, NO_RESULT, NOT_SUPPORTED
from ..utils import dedupe_authors, normalize_text
from ._arxiv_authors import arxiv_byline
from ._arxiv_html import (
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
            "license_urls": _dedupe_metadata_text_values(
                [
                    href
                    for link in abstract.select(
                        "#abs-outer .full-text > .abs-license > a[href]"
                    )
                    if (href := str(link["href"]).strip()).startswith(
                        ("http://", "https://")
                    )
                ]
            ),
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


def _same_version(source_url: str, metadata: Mapping[str, Any], version: str) -> bool:
    return (
        bool(re.search(r"v\d+$", version))
        and metadata.get("arxiv_id") == version
        and source_url == canonical_arxiv_html_url(version)
    )


def watermarked_title(
    soup: Tag, source_url: str, metadata: Mapping[str, Any]
) -> str | None:
    """The HTML-only route can verify a second printed title on the same version."""
    title = soup.select_one("head > title")
    stamp = soup.select_one("#infobox > #watermark-tr")
    if not title or not stamp or stamp.find_parent("article"):
        return None
    match = _ARXIV_WATERMARK_PATTERN.fullmatch(normalize_text(stamp.get_text()))
    if not match or not _same_version(source_url, metadata, match["arxiv_id"]):
        return None
    return normalize_text(title.get_text())


def verified_catalogue(
    source_url: str,
    metadata: Mapping[str, Any],
    catalogue: Mapping[str, Any] | None,
) -> Mapping[str, Any] | None:
    if not catalogue:
        return None
    version = str(catalogue.get("arxiv_id") or "")
    if not _same_version(source_url, metadata, version):
        return None
    return catalogue


def mark_catalogue_frontmatter(
    article: Tag, catalogue: Mapping[str, Any] | None
) -> None:
    """Bind an unlabelled title page to the independently read, versioned abstract."""
    if not catalogue or article.select_one("h1, .ltx_abstract"):
        return
    lead = article.select_one(":scope > div.ltx_logical-block:first-child")
    if not lead:
        return
    summary = lead.find_next_sibling()
    if not summary or not summary.css.match("div.ltx_para.ltx_noindent"):
        return
    page_break = summary.find_next_sibling()
    if not page_break or not page_break.css.match(".ltx_pagination:has(+ nav.ltx_TOC)"):
        return
    lines = lead.select(":scope > div.ltx_para > p.ltx_p.ltx_align_center")
    paragraph = summary.select_one(":scope > p.ltx_p:only-child")
    if len(lines) < 3 or not paragraph:
        return
    title, byline, *units = lines
    if (
        title.select_one(":not(span.ltx_text, br.ltx_break)")
        or normalize_text(" ".join(title.stripped_strings)) != catalogue.get("title")
        or not all(
            line.select_one(":scope > sup.ltx_sup + span.ltx_font_italic")
            for line in units
        )
    ):
        return
    marks = byline.select(":scope > span.ltx_text > sup.ltx_sup")
    if not marks or [
        normalize_text(str(m.previous_sibling)).lstrip(", ") for m in marks
    ] != catalogue.get("authors"):
        return

    # The catalogue may spell a one-letter blackboard-bold argument without
    # braces. Restrict this equivalence to delimited formulae in the abstract.
    def literal(match: re.Match[str]) -> str:
        tex = re.sub(r"\\mathbb\s+([A-Za-z])", r"\\mathbb{\1}", match[1])
        return "$" + re.sub(r"\s*/\s*", "/", tex) + "$"

    content = copy.deepcopy(paragraph)
    for math in content.find_all("math"):
        tex = math.get("alttext")
        if not tex or not math.annotation or math.annotation.get_text() != tex:
            return
        math.replace_with(f"${tex}$")
    expected = re.sub(r"\$([^$]+)\$", literal, str(catalogue.get("abstract") or ""))
    if not expected or normalize_text(content.get_text()) != expected:
        return
    title.name = "h1"
    title["class"] = ["ltx_title_document"]
    lead["data-paper-fetch-section-kind"] = "front_matter"
    lead["data-paper-fetch-source"] = source_selector(lead)
    summary["class"] = [*summary.get("class", ()), "ltx_abstract"]


def _extract_arxiv_html_frontmatter(
    soup: Any,
    article: Any,
    source_url: str,
    *,
    metadata: Mapping[str, Any],
    catalogue: Mapping[str, Any] | None = None,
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
    html_metadata.update(
        arxiv_byline(
            article,
            source_url,
            catalogue_authors=catalogue.get("authors", ()) if catalogue else (),
        )
    )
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


def _merge_byline(merged, html, companion):
    """An ordered author list is not additive across representations."""
    names = list(html["authors"])
    cited = list(companion.get("authors") or ())
    merged["authors"] = names
    if not cited or names == cited:
        return
    # LaTeXML sometimes classifies the last row of names as an affiliation.
    # Require exact agreement on both the ordered prefix and the whole row.
    extra = cited[len(names) :]
    if extra and cited[: len(names)] == names:
        for unit in html.get("affiliations", ()):
            if unit["text"] != ", ".join(extra):
                continue
            uid = unit["affiliation_id"]
            merged["affiliations"] = [
                u for u in html["affiliations"] if u["affiliation_id"] != uid
            ]
            cards = copy.deepcopy(html["author_records"])
            notes = copy.deepcopy(html.get("author_notes", []))
            for card in cards:
                if uid in card["affiliation_ids"]:
                    card["affiliation_ids"].remove(uid)
            for i, name in enumerate(extra, len(names)):
                author = AuthorRecord(
                    f"author-{i + 1}", name, i, source_selector=unit["source_selector"]
                )
                for note in notes:
                    if not note["author_ids"] and note["source_text"].startswith(
                        name + " "
                    ):
                        note["author_ids"] = [author.author_id]
                        author.note_ids.append(note["record_id"])
                cards.append(asdict(author))
            merged.update(authors=cited, author_records=cards, author_notes=notes)
            return
    # Keep the spelling and order of the versioned paper, with a trace of
    # discrepancies in the catalogue, rather than appending alternate names.
    merged["field_conflicts"] = [
        {
            "field": "authors",
            "selected": names,
            "selected_source": ".ltx_authors",
            "alternative": cited,
            "alternative_source": "resolver.authors",
            "reason": "versioned_html_byline",
        }
    ]


def bind_byline_footnotes(
    root: Tag, merged: Mapping[str, Any], companion: Mapping[str, Any]
) -> None:
    """Resolve a footnote in a second row only after the entire byline agrees."""
    if not companion.get("authors") or companion["authors"] != merged.get("authors"):
        return
    for row in root.select(
        ".ltx_authors .ltx_role_affiliation:has(.ltx_role_footnote)"
    ):
        selector = source_selector(row)
        authors = [
            card
            for card in merged.get("author_records", ())
            if card["source_selector"] == selector
        ]
        for mark in row.select(".ltx_role_footnote"):
            before = mark.previous_sibling
            content = mark.select_one(".ltx_note_content")
            if not isinstance(before, str) or content is None:
                continue
            name = normalize_text(before).rsplit(", ", 1)[-1]
            matches = [a for a in authors if a["display_name"] == name]
            if len(matches) != 1:
                continue
            owner = matches[0]
            for note in merged.get("author_notes", ()):
                if (
                    note["source_selector"] == source_selector(content)
                    and not note["author_ids"]
                ):
                    note["author_ids"] = [owner["author_id"]]
                    owner["note_ids"].append(note["record_id"])
                    if note["role"] == "correspondence":
                        owner["corresponding"] = True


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
    if html_metadata and html_metadata.get("author_records"):
        _merge_byline(merged, html_metadata, abstract_metadata or derived_metadata)
    else:
        # Metadata-only callers have lists, without HTML ownership records.
        # Keep the longer list intact, preferring HTML spelling on ties.
        names = dedupe_authors(list((html_metadata or {}).get("authors") or []))
        cited = dedupe_authors(list((abstract_metadata or {}).get("authors") or []))
        merged["authors"] = (
            cited
            if len(cited) > len(names)
            else names or dedupe_authors(list(merged.get("authors") or []))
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

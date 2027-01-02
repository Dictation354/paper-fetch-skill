"""IEEE Xplore landing metadata parsing and merging."""

from __future__ import annotations

import json
import re
import time
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from bs4 import BeautifulSoup

from ..extraction.references import reference_entry
from ..extraction.rich_text import read_blocks
from ..metadata.types import MetadataMergeRule, merge_metadata_layers
from ..models.attribution import AffiliationRecord, AuthorRecord, FundingRecord
from ..models.builders import article_from_markdown, metadata_only_article
from ..models.quality import QUALITY_FLAG_RETAINED_SOURCE_SECTIONS
from ..models.schema import SourceKind
from ..models.segments import Segment, SourceRef, segment_text
from ..publication_dates import publication_date
from ..publisher_identity import normalize_doi
from ..reason_codes import PDF_FALLBACK
from ..source_snapshot import SourceInputs
from ..timeouts import DEFAULT_ARTICLE_AUXILIARY_TIMEOUT_SECONDS
from ..tracing import fulltext_event
from ..utils import canonical_author_key, dedupe_authors, normalize_text
from ._errors import RawFulltextPayload
from ._ieee_url import (
    IEEE_REFERENCES_URL_TEMPLATE,
    _article_number_from_metadata,
    _article_number_from_url,
)
from ._reference_doi import reference_doi
from ._script_json import extract_assignment_json

if TYPE_CHECKING:
    from .base import RawFulltextPayload

IEEE_METADATA_ASSIGNMENT = "xplGlobal.document.metadata"
IEEE_SCRIPT_VALUE_PATTERN_TEMPLATE = r"""["']?{key}["']?\s*:\s*(?P<value>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|true|false|null|\d+)"""
IEEE_REFERENCE_PAGE_SIZE = 30


def landing_input(metadata: Mapping[str, Any]) -> dict[str, Any]:
    """Retain publisher fields used by the local Xplore parser, never account state."""
    fields = {
        "articleNumber",
        "articleId",
        "doi",
        "title",
        "displayDocTitle",
        "formulaStrippedArticleTitle",
        "publicationTitle",
        "publicationDate",
        "onlineDate",
        "publicationYear",
        "abstract",
        "authors",
        "authorsList",
        "author",
        "name",
        "preferredName",
        "affiliation",
        "orcid",
        "fundingId",
        "fullName",
        "authorName",
        "firstName",
        "lastName",
        "keywords",
        "kwd",
        "terms",
        "value",
        "text",
        "authorKeywords",
        "author_terms",
        "authorTerms",
        "indexTerms",
        "ieeeTerms",
        "controlledTerms",
        "meshTerms",
        "pubTopics",
        "fundingAgencies",
        "fundingAgency",
        "fundingName",
        "grantNumber",
        "sections",
        "references",
        "referenceCount",
        "multimedia",
        "hasMultimedia",
        "isDynamicHtml",
        "html_flag",
        "ml_html_flag",
        "pdfUrl",
        "pdfPath",
    }

    def project(value):
        if isinstance(value, Mapping):
            return {k: project(v) for k, v in value.items() if k in fields}
        if isinstance(value, list):
            return [project(v) for v in value]
        return value

    return project(metadata)


def index_landing_responses(inputs: SourceInputs, url: str) -> None:
    """Attach captured Xplore landing and reference fields to this document."""
    sources = inputs.sources
    landing_key = "subresources/landing.json"
    if landing_key not in sources.resources and (
        body := inputs.resources.get("landing.json")
    ):
        inputs.add_resource(
            "landing.json", body, inputs.parameters.get("landing_url") or url, "json"
        )
    if "subresources/references.json" not in sources.resources and (
        pages := inputs.resources.get("references.json")
    ):
        metadata = sources.roots.get(landing_key, {})
        number = str(
            inputs.parameters.get("article_number")
            or _article_number_from_metadata(metadata)
        )
        endpoint = _references_url(number) if number else url
        parent = sources.request(
            "references.json",
            endpoint,
            origin=landing_key if metadata else "primary",
            path="/referenceCount" if "referenceCount" in metadata else "",
        )
        inputs.add_resource("references.json", pages, endpoint, "json", parent=parent)


@dataclass(frozen=True)
class IeeeLandingAttempt:
    normalized_doi: str
    landing_url: str
    response_url: str
    html_text: str
    merged_metadata: dict[str, Any]
    article_number: str
    landing_metadata: dict[str, Any]
    source_inputs: SourceInputs | None = field(default=None, repr=False, compare=False)
    acquisition_source: str = "direct_http"
    browser_context_seed: Mapping[str, Any] = field(default_factory=dict)
    diagnostics: Mapping[str, Any] = field(default_factory=dict)
    partial_html: list[RawFulltextPayload] = field(
        default_factory=list, repr=False, compare=False
    )


def _boolish(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    normalized = normalize_text(str(value or "")).lower()
    return normalized in {"1", "true", "yes", "y"}


def multimedia_request_path(metadata: Mapping[str, Any]) -> str:
    sections = metadata.get("sections")
    if isinstance(sections, Mapping) and _boolish(sections.get("multimedia")):
        return "/sections/multimedia"
    for key in ("hasMultimedia", "multimedia"):
        if _boolish(metadata.get(key)):
            return "/" + key
    return ""


def _landing_metadata_has_multimedia_scope(metadata: Mapping[str, Any] | None) -> bool:
    return bool(multimedia_request_path(metadata or {}))


def _script_value(text: str, key: str) -> Any:
    pattern = re.compile(
        IEEE_SCRIPT_VALUE_PATTERN_TEMPLATE.format(key=re.escape(key)),
        flags=re.IGNORECASE,
    )
    match = pattern.search(text)
    if not match:
        return None
    value = match.group("value")
    if value[:1] in {"'", '"'} and value[-1:] == value[:1]:
        return value[1:-1].encode("utf-8").decode("unicode_escape", errors="replace")
    if value.lower() == "true":
        return True
    if value.lower() == "false":
        return False
    if value.lower() == "null":
        return None
    return value


def _first_metadata_text(metadata: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        value = metadata.get(key)
        if isinstance(value, list):
            value = value[0] if value else ""
        if isinstance(value, Mapping):
            value = value.get("value") or value.get("text")
        text = normalize_text(str(value or ""))
        if text:
            return text
    return ""


def _ieee_author_name(author: Any) -> str:
    if not isinstance(author, Mapping):
        return normalize_text(str(author or ""))
    for key in ("name", "preferredName", "fullName", "authorName"):
        text = normalize_text(str(author.get(key) or ""))
        if text:
            if canonical_author_key(text):
                return text
            break
    return normalize_text(
        f"{author.get('firstName') or ''} {author.get('lastName') or ''}"
    )


def _ieee_byline(
    metadata: Mapping[str, Any],
) -> tuple[list[AuthorRecord], list[AffiliationRecord]]:
    authors = []
    affiliations: list[AffiliationRecord] = []
    for key in ("authors", "authorsList"):
        items = metadata.get(key)
        location = "subresources/landing.json#/" + key
        if isinstance(items, Mapping):
            key = "authors" if items.get("authors") else "author"
            items = items.get(key)
            location += "/" + key
        if not isinstance(items, list):
            continue
        for index, item in enumerate(items):
            if not (name := _ieee_author_name(item)):
                continue
            path = f"{location}/{index}"
            record = AuthorRecord(
                f"author-{index + 1}", name, index, source_selector=path
            )
            authors.append(record)
            if not isinstance(item, Mapping):
                continue
            if value := item.get("orcid"):
                record.identifiers.append(str(value))
            addresses = item.get("affiliation") or []
            if isinstance(addresses, str):
                addresses = [addresses]
            for i, address in enumerate(addresses):
                if not isinstance(address, str) or not address.strip():
                    continue
                key = f"affiliation-{len(affiliations) + 1}"
                affiliations.append(
                    AffiliationRecord(key, None, address, f"{path}/affiliation/{i}")
                )
                record.affiliation_ids.append(key)
        if authors:
            break
    return authors, affiliations


_IEEE_METADATA_SCALAR_KEYS = (
    "provider",
    "official_provider",
    "publisher",
    "doi",
    "title",
    "abstract",
    "journal_title",
    "landing_page_url",
    "article_number",
    "articleNumber",
    "articleId",
    "isDynamicHtml",
    "html_flag",
    "ml_html_flag",
    "pdfUrl",
    "pdfPath",
    "raw_ieee_metadata",
)
_IEEE_METADATA_TEXT_KEYS = (
    "publisher",
    "title",
    "abstract",
    "journal_title",
    "landing_page_url",
    "article_number",
    "articleNumber",
    "articleId",
    "pdfUrl",
    "pdfPath",
)
_IEEE_METADATA_MERGE_RULE = MetadataMergeRule(
    overwrite=_IEEE_METADATA_SCALAR_KEYS,
    concat_unique=("keywords",),
)
_IEEE_AUTHOR_MERGE_RULE = MetadataMergeRule(concat_unique=("authors",))
_IEEE_KEYWORD_MERGE_RULE = MetadataMergeRule(concat_unique=("keywords",))


def _merge_ieee_keywords(*values: list[str]) -> list[str]:
    merged = merge_metadata_layers(
        [{"keywords": value} for value in values if value],
        rule=_IEEE_KEYWORD_MERGE_RULE,
    )
    return list(merged.get("keywords") or [])


def _keyword_text_parts(value: str) -> list[str]:
    return [part.strip() for part in re.split(r"[;,]", value)]


def _keyword_values(value: Any) -> list[str]:
    if isinstance(value, str):
        return _keyword_text_parts(value)
    if isinstance(value, list):
        return [str(item) for item in value]
    return [str(value)] if value not in (None, "") else []


def _keywords_from_ieee_metadata(metadata: Mapping[str, Any]) -> list[str]:
    keyword_groups: list[list[str]] = []
    raw_keywords = metadata.get("keywords")
    if isinstance(raw_keywords, list):
        for item in raw_keywords:
            if isinstance(item, Mapping):
                values = (
                    item.get("kwd")
                    or item.get("keywords")
                    or item.get("terms")
                    or item.get("value")
                )
                if isinstance(values, str):
                    keyword_groups.append([values])
                elif isinstance(values, list):
                    keyword_groups.append([str(value) for value in values])
                continue
            keyword_groups.append([str(item)])
    elif isinstance(raw_keywords, str):
        keyword_groups.append(_keyword_text_parts(raw_keywords))
    for key in (
        "authorKeywords",
        "author_terms",
        "authorTerms",
        "indexTerms",
        "ieeeTerms",
        "controlledTerms",
        "meshTerms",
        "pubTopics",
    ):
        value = metadata.get(key)
        if isinstance(value, list):
            keyword_groups.append([str(item) for item in value])
        elif isinstance(value, str):
            keyword_groups.append(_keyword_text_parts(value))
    return _merge_ieee_keywords(*keyword_groups)


def _parse_landing_metadata(html_text: str) -> dict[str, Any]:
    parsed = extract_assignment_json(html_text, IEEE_METADATA_ASSIGNMENT)
    metadata = dict(parsed) if isinstance(parsed, Mapping) else {}
    for key in (
        "articleNumber",
        "articleId",
        "isDynamicHtml",
        "html_flag",
        "ml_html_flag",
        "pdfUrl",
        "pdfPath",
        "doi",
        "title",
        "displayDocTitle",
        "formulaStrippedArticleTitle",
        "publicationTitle",
        "publicationDate",
        "abstract",
    ):
        if key not in metadata:
            value = _script_value(html_text, key)
            if value not in (None, ""):
                metadata[key] = value
    return metadata


def _reference_identifier(item: Mapping[str, Any]) -> tuple[str | None, str | None]:
    links = item.get("links")
    if isinstance(links, Mapping):
        for key in ("crossRefLink", "doiLink"):
            value = normalize_text(str(links.get(key) or ""))
            if doi := reference_doi(value, structured=True):
                return value, doi
    for key in (
        "doi",
        "googleScholarStructredQuery",
        "googleScholarStructuredQuery",
        "text",
    ):
        value = normalize_text(str(item.get(key) or ""))
        if doi := reference_doi(value, structured=key == "doi"):
            return value if key == "doi" else doi, doi
    return None, None


def _ieee_inline_metadata(fragment: str, source: SourceRef) -> tuple[Segment, ...]:
    # Xplore can open <italic> and close </i> in the same landing abstract.
    fragment = re.sub(r"<(/?)italic(?=[\s>])", r"<\1i", fragment, flags=re.I)
    soup = BeautifulSoup(fragment, "html.parser")
    for uri in soup.find_all("uri"):
        target = uri.get("xlink:href") or uri.get_text(strip=True)
        if target.startswith(("https://", "http://")):
            uri.name = "a"
            uri["href"] = target
    return read_blocks(soup, source)


def _ieee_title_text(fragment: str) -> str:
    return normalize_text(BeautifulSoup(fragment, "html.parser").get_text())


def _references_from_ieee_reference_payload(
    payload: Mapping[str, Any], *, page: int = 0
) -> list[dict[str, Any]]:
    raw_references = payload.get("references")
    if not isinstance(raw_references, list):
        return []
    references: list[dict[str, Any]] = []
    for index, item in enumerate(raw_references, start=1):
        if not isinstance(item, Mapping):
            continue
        ref = SourceRef(
            "subresources/references.json",
            f"/{page}/references/{index - 1}/text",
            "reference",
        )
        blocks = _ieee_inline_metadata(str(item.get("text") or ""), ref)
        if not blocks:
            continue
        label = normalize_text(str(item.get("order") or ""))
        raw_identifier, doi = _reference_identifier(item)
        references.append(
            reference_entry(
                blocks,
                source=ref,
                label=label,
                doi=doi,
                raw_identifier=raw_identifier,
                title=_ieee_title_text(str(item.get("title") or "")) or None,
            )
        )
    return references


def _same_ieee_byline(landing: list[str], base: list[str]) -> bool:
    """Match an entire ordered fallback byline, never isolated surname hits."""
    if len(landing) < 2 or len(landing) != len(base):
        return False
    for name, fallback in zip(landing, base, strict=True):
        full = canonical_author_key(name)
        short = canonical_author_key(fallback)
        # A plain ASCII fallback can omit Latin accents. Preserve the spelling
        # printed by Xplore and compare every component in the same position.
        if short.isascii() and not full.isascii():
            full = "".join(
                c
                for c in unicodedata.normalize("NFD", full)
                if not unicodedata.combining(c)
            )
        if full == short:
            continue
        given, _, family = full.partition(" ")
        if not family or short != f"{given[0]} {family}":
            return False
    return True


def _merge_ieee_metadata(
    base_metadata: Mapping[str, Any],
    landing_metadata: Mapping[str, Any],
    response_url: str,
) -> dict[str, Any]:
    base_layer = dict(base_metadata or {})
    base_layer["journal_title"] = base_layer.get("journal_title") or base_layer.get(
        "journal"
    )
    base_layer["keywords"] = _keyword_values(base_layer.get("keywords"))
    for key in _IEEE_METADATA_TEXT_KEYS:
        if key in base_layer:
            base_layer[key] = normalize_text(str(base_layer.get(key) or "")) or None
    if base_layer.get("doi"):
        base_layer["doi"] = normalize_doi(str(base_layer.get("doi") or "")) or None
    base_layer.pop("authors", None)
    title = _ieee_title_text(
        _first_metadata_text(
            landing_metadata, "formulaStrippedArticleTitle", "displayDocTitle", "title"
        )
    ) or normalize_text(str(base_layer.get("title") or ""))
    raw_abstract = _first_metadata_text(landing_metadata, "abstract")
    abstract_blocks = (
        _ieee_inline_metadata(
            raw_abstract,
            SourceRef("subresources/landing.json", "/abstract", "abstract"),
        )
        if raw_abstract
        else ()
    )
    abstract = "\n\n".join(segment_text(b) for b in abstract_blocks) or normalize_text(
        str(base_layer.get("abstract") or "")
    )
    records, affiliations = _ieee_byline(landing_metadata)
    landing_authors = dedupe_authors([author.display_name for author in records])
    base_authors = [
        normalize_text(str(item))
        for item in (base_metadata or {}).get("authors") or []
        if normalize_text(str(item))
    ]
    article_number = _article_number_from_metadata(
        landing_metadata
    ) or _article_number_from_url(response_url)
    landing_layer = {
        "provider": "ieee",
        "official_provider": True,
        "doi": normalize_doi(_first_metadata_text(landing_metadata, "doi")) or None,
        "title": title or None,
        "abstract": abstract or None,
        "journal_title": _first_metadata_text(landing_metadata, "publicationTitle"),
        "publication_dates": [
            date
            for key, kind in (
                ("publicationDate", "unspecified"),
                ("onlineDate", "online"),
                ("publicationYear", "unspecified"),
            )
            for date in publication_date(
                kind, _first_metadata_text(landing_metadata, key), "ieee:" + key
            )
        ],
        "keywords": _keywords_from_ieee_metadata(landing_metadata),
        "landing_page_url": response_url,
        "article_number": article_number or None,
        "articleNumber": article_number or None,
        "articleId": _first_metadata_text(landing_metadata, "articleId")
        or article_number
        or None,
        "isDynamicHtml": _boolish(landing_metadata.get("isDynamicHtml")),
        "html_flag": _boolish(landing_metadata.get("html_flag")),
        "ml_html_flag": _boolish(landing_metadata.get("ml_html_flag")),
        "pdfUrl": _first_metadata_text(landing_metadata, "pdfUrl") or None,
        "pdfPath": _first_metadata_text(landing_metadata, "pdfPath") or None,
        "raw_ieee_metadata": dict(landing_metadata),
    }
    merged = merge_metadata_layers(
        [base_layer, landing_layer], rule=_IEEE_METADATA_MERGE_RULE
    )
    if (
        landing_layer["doi"]
        and landing_layer["doi"] == base_layer.get("doi")
        and _same_ieee_byline(landing_authors, base_authors)
    ):
        base_authors = []
    authors_layer = merge_metadata_layers(
        [{"authors": landing_authors}, {"authors": base_authors}],
        rule=_IEEE_AUTHOR_MERGE_RULE,
    )
    landing_number = _article_number_from_metadata(landing_metadata)
    if records:
        merged.update(author_records=records, affiliations=affiliations)
    if abstract_blocks:
        merged["ieee_abstract_blocks"] = abstract_blocks
    if (
        landing_number
        and landing_number == _article_number_from_url(response_url)
        and base_layer.get("doi")
        and landing_layer["doi"] == base_layer["doi"]
        and landing_metadata.get("fundingAgencies")
    ):
        merged["funding"] = []
        for i, row in enumerate(
            landing_metadata["fundingAgencies"].get("fundingAgency", ())
        ):
            if not (agency := row.get("fundingName")):
                continue
            award = row.get("grantNumber")
            merged["funding"].append(
                FundingRecord(
                    f"funding-{i + 1}",
                    agency,
                    [award] if award else [],
                    [],
                    " ".join(filter(None, (agency, award))),
                    f"subresources/landing.json#/fundingAgencies/fundingAgency/{i}",
                )
            )

    merged["publisher"] = merged.get("publisher") or "IEEE"
    merged["keywords"] = list(merged.get("keywords") or [])
    merged["authors"] = dedupe_authors(
        [str(item) for item in (authors_layer.get("authors") or [])]
    )
    return merged


def _references_url(article_number: str, *, start: int = 0) -> str:
    url = IEEE_REFERENCES_URL_TEMPLATE.format(article_number=article_number)
    if start > 0:
        return f"{url}?start={start}&rowsPerPage={IEEE_REFERENCE_PAGE_SIZE}"
    return url


def _append_references(references, seen, page_references, max_expected):
    previous_pages = seen.copy()
    added = 0
    for reference in page_references:
        if max_expected and len(references) >= max_expected:
            break
        key = (
            normalize_text(str(reference.get("label") or "")),
            normalize_text(str(reference.get("raw") or "")),
        )
        if key in previous_pages:
            continue
        seen.add(key)
        references.append(reference)
        added += 1
    return added


def replay_references(pages, max_expected):
    references: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for page_index, page in enumerate(pages):
        _append_references(
            references,
            seen,
            _references_from_ieee_reference_payload(page, page=page_index),
            max_expected,
        )
    return references


def fetch_ieee_reference_metadata(
    transport: Any,
    article_number: str,
    *,
    headers: Mapping[str, str],
    timeout: float = DEFAULT_ARTICLE_AUXILIARY_TIMEOUT_SECONDS,
    decode_body: Callable[[bytes], str],
    expected_count: int = 0,
    pages: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    if not article_number:
        return []
    references: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    max_expected = max(0, expected_count)
    deadline = time.monotonic() + max(0.0, float(timeout))
    page_index = 0
    while True:
        if time.monotonic() >= deadline:
            break
        start = page_index * IEEE_REFERENCE_PAGE_SIZE
        if max_expected and len(references) >= max_expected:
            break
        response = transport.request(
            "GET",
            _references_url(article_number, start=start),
            headers=headers,
            timeout=timeout,
            retry_on_transient=True,
        )
        body = bytes(response.get("body") or b"")
        if not body:
            break
        try:
            payload = json.loads(decode_body(body))
        except (TypeError, ValueError):
            break
        if not isinstance(payload, Mapping):
            break
        if pages is not None:
            pages.append(dict(payload))
        page_references = _references_from_ieee_reference_payload(
            payload, page=page_index
        )
        added = _append_references(references, seen, page_references, max_expected)
        if (
            (max_expected and len(references) >= max_expected)
            or added == 0
            or len(page_references) < IEEE_REFERENCE_PAGE_SIZE
        ):
            break
        page_index += 1
    return references


def _abstract_markdown(metadata: Mapping[str, Any]) -> str:
    title = normalize_text(str(metadata.get("title") or ""))
    abstract = normalize_text(str(metadata.get("abstract") or ""))
    lines: list[str] = []
    if title:
        lines.extend([f"# {title}", ""])
    if abstract:
        lines.extend(["## Abstract", "", abstract])
    return "\n".join(lines).strip()


def build_ieee_article_model(
    metadata: Mapping[str, Any],
    raw_payload: RawFulltextPayload,
    *,
    downloaded_assets: list[Mapping[str, Any]] | None = None,
    asset_failures: list[Mapping[str, Any]] | None = None,
    asset_profile: str | None = None,
):

    content = raw_payload.content
    merged_metadata = content.merged_metadata
    article_metadata = (
        merged_metadata if isinstance(merged_metadata, Mapping) else metadata
    )
    doi = normalize_doi(str(article_metadata.get("doi") or metadata.get("doi") or ""))
    route = normalize_text(content.route_kind).lower()
    markdown_text = str(content.markdown_text or "")
    if route != PDF_FALLBACK:
        markdown_text = markdown_text.strip()
    source: SourceKind = "ieee_pdf" if route == PDF_FALLBACK else "ieee_html"
    trace = list(raw_payload.trace or [fulltext_event("ieee", "ok", route="html")])
    warnings = list(raw_payload.warnings)
    if asset_failures:
        if downloaded_assets:
            warnings.append(
                f"IEEE related assets were only partially downloaded ({len(asset_failures)} failed)."
            )
        else:
            warnings.append(
                f"IEEE related assets could not be downloaded ({len(asset_failures)} failed)."
            )
    if not markdown_text and content.body_sections is None:
        warnings.append("IEEE retrieval did not produce usable Markdown.")
        return metadata_only_article(
            source=source,
            metadata=article_metadata,
            doi=doi or None,
            warnings=warnings,
            trace=trace,
        )
    extraction_payload = content.diagnostics.get("extraction")
    abstract_sections = (
        list(extraction_payload.get("abstract_sections") or [])
        if isinstance(extraction_payload, Mapping)
        else []
    )
    registry = content.source_inputs.sources.registry if content.source_inputs else None
    inventory = registry.asset_rows() if registry else content.extracted_assets
    assets = [*inventory, *(downloaded_assets or ())]
    availability_diagnostics = (
        dict(content.diagnostics.get("availability_diagnostics") or {})
        if isinstance(content.diagnostics.get("availability_diagnostics"), Mapping)
        else None
    )
    body_sections = content.body_sections
    return article_from_markdown(
        source=source,
        metadata=article_metadata,
        doi=doi or None,
        markdown_text=markdown_text,
        body_sections=body_sections,
        abstract_sections=abstract_sections,
        assets=assets,
        registry=registry,
        asset_profile=asset_profile,
        asset_failures=asset_failures,
        warnings=warnings,
        trace=trace,
        availability_diagnostics=availability_diagnostics,
        semantic_losses=extraction_payload.get("semantic_losses")
        if isinstance(extraction_payload, Mapping)
        else None,
        quality_flags=[QUALITY_FLAG_RETAINED_SOURCE_SECTIONS]
        if body_sections is not None and route == "abstract_only"
        else None,
        allow_downgrade_from_diagnostics=True,
    )

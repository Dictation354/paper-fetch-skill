"""Provider-neutral HTML metadata parsing helpers."""

from __future__ import annotations

import html
import re
import urllib.parse
from collections.abc import Mapping
from html.parser import HTMLParser
from typing import Any, cast

from bs4 import BeautifulSoup

from ...html_lookup import (
    is_html_lookup_challenge_title,
    is_html_redirect_title,
    is_usable_html_lookup_title,
)
from ...markdown.inline_tokens import protect_literal_entities
from ...metadata.types import HtmlLookupHints, HtmlMetadata
from ...publication_dates import (
    PublicationDate,
    normalize_publication_dates,
    publication_date,
)
from ...publisher_identity import extract_doi as extract_doi_from_text
from ...publisher_identity import normalize_doi
from ...utils import dedupe_authors, normalize_text
from ..source_ledger import primary_html

INPUT_TAG_PATTERN = re.compile(r"<input\b[^>]*>", flags=re.IGNORECASE)
HTML_ATTRIBUTE_PATTERN = re.compile(
    r'([A-Za-z_:][-A-Za-z0-9_:.]*)\s*=\s*("([^"]*)"|\'([^\']*)\')'
)
HTML_REFRESH_URL_PATTERN = re.compile(
    r"url\s*=\s*(?P<quote>['\"]?)(?P<url>[^'\";>]+)(?P=quote)", flags=re.IGNORECASE
)
HTML_SCRIPT_ARTICLE_NAME_PATTERN = re.compile(
    r"\barticleName\s*:\s*(['\"])(?P<value>.*?)(?<!\\)\1",
    flags=re.IGNORECASE | re.DOTALL,
)
HTML_SCRIPT_IDENTIFIER_PATTERN = re.compile(
    r"\bidentifierValue\s*:\s*(['\"])(?P<value>.*?)(?<!\\)\1",
    flags=re.IGNORECASE | re.DOTALL,
)
TITLE_META_KEYS = ("citation_title", "dc.title", "og:title")
JOURNAL_META_KEYS = ("citation_journal_title", "prism.publicationname")
EXPLICIT_ABSTRACT_META_KEYS = (
    "citation_abstract",
    "dc.abstract",
    "dc.description.abstract",
    "eprints.abstract",
    "prism.abstract",
    "article:abstract",
    "og:article:abstract",
)


def meta_key(attributes: Mapping[str, Any]) -> str:
    return str(
        attributes.get("name")
        or attributes.get("property")
        or attributes.get("http-equiv")
        or ""
    ).lower()


class _MetaParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, list[str]] = {}
        self.title: list[str] = []
        self.canonical_url: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._tag(tag.lower(), {key.lower(): (value or "") for key, value in attrs})

    def _tag(self, tag: str, attributes: Mapping[str, Any]) -> None:
        if tag == "meta":
            key = meta_key(attributes)
            content = attributes.get("content", "").strip()
            if key and content:
                self.meta.setdefault(key, []).append(content)
        elif tag == "link":
            rel = str(attributes.get("rel", "")).lower()
            href = attributes.get("href", "").strip()
            if "canonical" in rel and href:
                self.canonical_url = href
        elif tag == "title":
            self.title = []

    def read_page(self, page: BeautifulSoup) -> None:
        for node in page.find_all(("meta", "link", "title")):
            self._tag(node.name, node.attrs)
            if node.name == "title":
                self.title.append(node.get_text())

    def handle_data(self, data: str) -> None:
        if data and self.lasttag == "title":
            self.title.append(data)


def extract_html_input_values(html_text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for match in INPUT_TAG_PATTERN.finditer(html_text):
        attributes: dict[str, str] = {}
        for name, _, double_quoted, single_quoted in HTML_ATTRIBUTE_PATTERN.findall(
            match.group(0)
        ):
            attributes[name.lower()] = html.unescape(
                double_quoted or single_quoted or ""
            )
        key = normalize_text(attributes.get("name") or "").lower()
        if key:
            values[key] = attributes.get("value", "")
    return values


def extract_script_value(pattern: re.Pattern[str], html_text: str) -> str | None:
    match = pattern.search(html_text)
    if not match:
        return None
    return normalize_text(html.unescape(match.group("value")))


def normalize_lookup_url(value: str | None, source_url: str) -> str | None:
    raw = (value or "").strip()
    if not raw:
        return None
    unquoted = urllib.parse.unquote(raw)
    return urllib.parse.urljoin(source_url, unquoted)


def raw_html_meta_values(metadata: Mapping[str, Any], key: str) -> list[str]:
    raw_meta = metadata.get("raw_meta")
    if not isinstance(raw_meta, Mapping):
        return []
    values = raw_meta.get(key) or raw_meta.get(key.lower()) or []
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        return []
    return [
        normalize_text(str(item or ""))
        for item in values
        if normalize_text(str(item or ""))
    ]


def extract_refresh_redirect_url(refresh_value: str, source_url: str) -> str | None:
    match = HTML_REFRESH_URL_PATTERN.search(refresh_value or "")
    if not match:
        return None
    return normalize_lookup_url(match.group("url"), source_url)


def extract_doi_from_meta(meta: Mapping[str, list[str]]) -> str | None:
    for key in ("citation_doi", "dc.identifier", "dc.identifier.doi", "prism.doi"):
        for value in meta.get(key, []):
            doi = extract_doi_from_text(value)
            if doi:
                return doi
    return None


def extract_html_lookup_hints(
    html_text: str,
    source_url: str,
    *,
    meta: Mapping[str, list[str]] | None = None,
) -> HtmlLookupHints:
    input_values = extract_html_input_values(html_text)
    hidden_redirect = normalize_lookup_url(input_values.get("redirecturl"), source_url)
    refresh_redirect = None
    for refresh_value in (meta or {}).get("refresh", []):
        refresh_redirect = extract_refresh_redirect_url(refresh_value, source_url)
        if refresh_redirect:
            break

    lookup_title = (
        extract_script_value(HTML_SCRIPT_ARTICLE_NAME_PATTERN, html_text)
        or normalize_text(input_values.get("articletitle") or "")
        or None
    )
    identifier_value = (
        extract_script_value(HTML_SCRIPT_IDENTIFIER_PATTERN, html_text)
        or normalize_text(input_values.get("id") or "")
        or None
    )

    return {
        "lookup_title": lookup_title
        if is_usable_html_lookup_title(lookup_title)
        else None,
        "redirect_url": hidden_redirect or refresh_redirect,
        "identifier_value": identifier_value,
    }


def _dates(meta: Mapping[str, list[str]]) -> list[PublicationDate]:
    return [
        date
        for key, kind in (
            ("citation_publication_date", "unspecified"),
            ("citation_online_date", "online"),
            ("citation_date", "unspecified"),
            ("dc.date.issued", "issued"),
            ("dc.date.created", "created"),
            ("dc.date", "unspecified"),
            ("prism.publicationdate", "unspecified"),
            ("publish_date", "unspecified"),
            ("article:published_time", "published"),
            ("citation_cover_date", "cover"),
        )
        for value in meta.get(key, [])
        for date in publication_date(kind, value, key)
    ]


def _keywords(fields: Mapping[str, list[str]]) -> list[str]:
    terms = [*fields.get("citation_keywords", []), *fields.get("citation_keyword", [])]
    for value in fields.get("keywords", []):
        terms.extend(value.split(","))
    return list(dict.fromkeys(term for s in terms if (term := normalize_text(s))))


def _article_type(fields: Mapping[str, list[str]]) -> tuple[str, str] | None:
    # The generic DCMI resource type "Text" does not identify a genre.
    # Section names can be the journal title itself, as on AMS pages.
    for key in ("citation_article_type", "dc.type"):
        for raw in fields.get(key, ()):
            value = normalize_text(raw)
            if value and not (key == "dc.type" and value.casefold() == "text"):
                return key, value
    return None


def _add_metadata_record(metadata: dict, field: str, record: dict[str, str]) -> None:
    # Lists inherited from the resolver can also back another article or cached parse.
    existing = metadata.get(field) or ()
    if record not in existing:
        metadata[field] = [*existing, record]


def include_licenses(
    metadata: dict, root: BeautifulSoup, fields: Mapping[str, list[str]], provider: str
) -> None:
    from .provider_rules import provider_html_rules

    rules = provider_html_rules(provider)
    urls = list(metadata.get("license_urls") or ())
    stated = None
    if rules.license_scope:
        selector = (
            f":is({rules.license_scope}) a[href*='creativecommons.org/licenses/']"
        )
        for anchor in root.select(selector):
            href = str(anchor["href"]).strip()
            if urllib.parse.urlsplit(href).hostname == "creativecommons.org":
                urls.append(href)
                if rules.prefer_stated_license:
                    stated = href
    for rights in fields.get("dc.rights", []):
        if not rights.startswith(("https://", "http://")):
            continue
        if stated and rights != stated:
            _add_metadata_record(
                metadata,
                "field_conflicts",
                {
                    "field": "license_urls",
                    "selected": stated,
                    "selected_source": rules.license_scope,
                    "alternative": rights,
                    "alternative_source": "meta[dc.rights]",
                    "reason": "article_license_statement",
                },
            )
        else:
            urls.append(rights)
    if urls:
        metadata["license_urls"] = list(dict.fromkeys(urls))


def include_citation_fields(
    metadata: dict,
    root: BeautifulSoup,
    *,
    provider: str,
    page: Mapping[str, Any] | None = None,
) -> None:
    """Keep each source's own dated fields and explicit article relationships."""
    if page is not None and "raw_meta" in page:
        fields = page["raw_meta"]
        dates = page.get("publication_dates")
        keywords = page.get("keywords")
    else:
        parser = _MetaParser()
        parser.read_page(root)
        fields = parser.meta
        dates = _dates(fields)
        keywords = _keywords(fields)
    # Both meta attributes and the document title have passed through the HTML
    # parser once. Mark literal entity spellings just as the inline writer does.
    title = metadata.get("title")
    if (
        title
        and "&" in title
        and (
            any(
                title == normalize_text(v)
                for key in TITLE_META_KEYS
                for v in fields.get(key, ())
            )
            or (
                (heading := root.find("title"))
                and title == normalize_text(heading.get_text())
            )
        )
    ):
        metadata["title"] = protect_literal_entities(title)
    for key in JOURNAL_META_KEYS:
        if fields.get(key):
            journal = normalize_text(fields[key][0])
            # Accept an escaped resolver spelling only against the parsed page.
            if not metadata.get("journal_title") or metadata[
                "journal_title"
            ] == journal.replace("&", "&amp;"):
                metadata["journal_title"] = journal
            break
    if "citation_author" in fields and not metadata.get("authors"):
        metadata["authors"] = dedupe_authors(fields["citation_author"])
    if declaration := _article_type(fields):
        key, original = declaration
        if not metadata.get("article_type"):
            metadata["article_type"] = original
        elif metadata["article_type"] != original:
            _add_metadata_record(
                metadata,
                "field_conflicts",
                {
                    "field": "article_type",
                    "selected": metadata["article_type"],
                    "selected_source": "resolver.article_type",
                    "alternative": original,
                    "alternative_source": f"meta[{key}]",
                    "reason": "resolver_priority",
                },
            )
    if dates and dates != metadata.get("publication_dates"):
        metadata["publication_dates"] = normalize_publication_dates(
            [*(metadata.get("publication_dates") or ()), *dates]
        )
    if keywords and keywords != metadata.get("keywords"):
        metadata["keywords"] = list(
            dict.fromkeys([*(metadata.get("keywords") or ()), *keywords])
        )
    for target in fields.get("dc.relation", []):
        if not (doi := extract_doi_from_text(target)) or doi == normalize_doi(
            metadata.get("doi")
        ):
            continue
        relation = {"kind": "unspecified", "doi": doi, "source": "dc.relation"}
        _add_metadata_record(metadata, "relations", relation)
    include_licenses(metadata, root, fields, provider)


def parse_html_metadata(
    html_text: str, source_url: str, *, original: BeautifulSoup | None = None
) -> HtmlMetadata:
    parser = _MetaParser()
    # Use a captured DOM only for the matching response. Lookup snippets and
    # redirects need only the streaming parser, even for incomplete documents.
    if original is None:
        original = primary_html(html_text)
    if original is not None:
        parser.read_page(original)
    else:
        parser.feed(html_text)
        parser.close()
    lookup_hints = extract_html_lookup_hints(html_text, source_url, meta=parser.meta)

    def first(*keys: str) -> str | None:
        for key in keys:
            values = parser.meta.get(key.lower())
            if values:
                value = normalize_text(values[0])
                if value:
                    return value
        return None

    authors = dedupe_authors(parser.meta.get("citation_author", []))
    doi = extract_doi_from_meta(parser.meta) or extract_doi_from_text(
        parser.canonical_url or ""
    )
    html_title = normalize_text("".join(parser.title)) or None
    lookup_title = lookup_hints.get("lookup_title")
    challenge_title = is_html_lookup_challenge_title(html_title)
    if lookup_title and lookup_hints.get("redirect_url"):
        challenge_title = challenge_title or is_html_redirect_title(html_title)
    if not html_title or challenge_title:
        html_title = lookup_title
    title = first(*TITLE_META_KEYS) or html_title or None
    abstract = first(*EXPLICIT_ABSTRACT_META_KEYS)
    journal_title = first(*JOURNAL_META_KEYS, "dc.source")
    declaration = _article_type(parser.meta)
    dates = _dates(parser.meta)
    citation_fulltext_html_url = normalize_lookup_url(
        first("citation_fulltext_html_url"), source_url
    )
    citation_abstract_html_url = normalize_lookup_url(
        first("citation_abstract_html_url"), source_url
    )
    return {
        "title": title,
        "authors": authors,
        "abstract": abstract,
        "journal_title": journal_title,
        "article_type": declaration[1] if declaration else None,
        "publication_dates": dates,
        "landing_page_url": parser.canonical_url or source_url,
        "citation_fulltext_html_url": citation_fulltext_html_url,
        "citation_abstract_html_url": citation_abstract_html_url,
        "doi": doi,
        "keywords": _keywords(parser.meta),
        "raw_meta": parser.meta,
        "lookup_title": lookup_title,
        **({"lookup_challenge_title": True} if challenge_title else {}),
        "lookup_redirect_url": lookup_hints.get("redirect_url"),
        "identifier_value": lookup_hints.get("identifier_value"),
    }


def merge_html_metadata(
    base_metadata: Mapping[str, Any] | None,
    html_metadata: Mapping[str, Any],
) -> HtmlMetadata:
    base = dict(base_metadata or {})
    merged = dict(base)
    for key in (
        "title",
        "journal_title",
        "landing_page_url",
        "doi",
        "article_type",
        "citation_fulltext_html_url",
        "citation_abstract_html_url",
    ):
        merged[key] = (
            normalize_text(str(base.get(key) or html_metadata.get(key) or "")) or None
        )
    merged["publication_dates"] = normalize_publication_dates(
        [
            *(base.get("publication_dates") or []),
            *(html_metadata.get("publication_dates") or []),
        ]
    )
    merged["abstract"] = (
        normalize_text(str(html_metadata.get("abstract") or base.get("abstract") or ""))
        or None
    )
    merged["authors"] = dedupe_authors(
        [
            str(item)
            for layer in (base, html_metadata)
            for item in layer.get("authors") or []
        ]
    )
    merged["keywords"] = list(
        dict.fromkeys(
            normalize_text(str(item))
            for item in (base.get("keywords") or [])
            + (html_metadata.get("keywords") or [])
            if normalize_text(str(item))
        )
    )
    merged["license_urls"] = list(base.get("license_urls") or [])
    merged["fulltext_links"] = list(base.get("fulltext_links") or [])
    merged["raw_meta"] = html_metadata.get("raw_meta", {})
    if html_metadata.get("lookup_title"):
        merged["lookup_title"] = html_metadata.get("lookup_title")
    if html_metadata.get("lookup_redirect_url"):
        merged["lookup_redirect_url"] = html_metadata.get("lookup_redirect_url")
    if html_metadata.get("identifier_value"):
        merged["identifier_value"] = html_metadata.get("identifier_value")
    if not merged.get("doi"):
        merged["doi"] = normalize_doi(str(html_metadata.get("doi") or ""))
    return cast(HtmlMetadata, merged)

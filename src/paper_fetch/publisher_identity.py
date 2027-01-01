"""Shared DOI and publisher identity helpers for the skill runtime."""

from __future__ import annotations

import functools
import html
import importlib
import re
import unicodedata
import urllib.parse
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

from rapidfuzz.fuzz import ratio

from .arxiv_id import arxiv_base_id, arxiv_id_from_doi
from .normalize_journal_name import normalize_journal_name
from .rsc_url import is_rsc_journal_url, rsc_legacy_doi
from .utils import normalize_text

DOI_CORE_PATTERN = r"10\.\d{4,9}/[^\s\"'<>]+"
DOI_PATTERN = re.compile(DOI_CORE_PATTERN, flags=re.IGNORECASE)
SICI_DOI_PATTERN = re.compile(
    r"10\.\d{4,9}/"
    r"[^\s\"'<>]+"
    r"<[^>\s\"']+>"
    r"\d+\.\d+\.co;[^\s\"'<>]+",
    flags=re.IGNORECASE,
)
DOI_DASH_TRANSLATION = str.maketrans(
    {
        "‐": "-",
        "‑": "-",
        "‒": "-",
        "–": "-",
        "—": "-",
        "−": "-",
        "﹣": "-",
        "－": "-",
    }
)
URL_DOI_ROUTE_SUFFIX_OVERRIDES: dict[str, frozenset[str]] = {
    "frontiers": frozenset({"epub"}),
}
URL_DOI_TEMPLATE_MARKERS = ("{doi}", "{doi_quoted}")
_AMS_ARTICLE_PATH_PATTERN = re.compile(
    r"/(?:view|downloadpdf(?:/view)?)/journals/[a-z0-9]+/"
    r"(?:[0-9]+/[0-9]+|aop/(?P<aop_id>[a-z][a-z0-9]*-d-[0-9]{2}-[0-9]+\.[0-9]+))/"
    r"(?P<article_id>[a-z][a-z0-9]*-d-[0-9]{2}-[0-9]+\.[0-9]+)\.(?:xml|pdf)",
    flags=re.IGNORECASE,
)
_AMS_LEGACY_ARTICLE_PATH_PATTERN = re.compile(
    r"/(?:view|downloadpdf(?:/view)?)/journals/(?P<journal>[a-z]+)/[0-9]+/[0-9]+/"
    r"(?P<article_id>(?:[0-9]{4})?(?P<code>[a-z]+)-?[0-9]+[._][0-9]+)\.(?:xml|pdf)",
    flags=re.IGNORECASE,
)
_AMS_LEGACY_JOURNAL_CODES = {
    "clim": "jcli",
    "atsc": "jas",
    "hydr": "jhm",
    "mwre": "mwr",
    "eint": "ei",
}
_NATURE_ARTICLE_PATH_PATTERN = re.compile(
    r"/articles/(s[0-9]{5}-[0-9]{3}-[0-9]{4,5}-[a-zA-Z0-9])"
)


@functools.lru_cache(maxsize=1)
def _idutils_module():
    try:
        return importlib.import_module("idutils")
    except ImportError:  # pragma: no cover - exercised by degraded installs
        return None


def doi_resolver_target(value: str) -> str:
    """Correct resolver wrappers and trailing path spaces in publisher links."""
    value = re.sub(
        r"^(https?://(?:dx\.)?doi\.org/[^?#]*?)(?:%20)+(?=[?#]|$)",
        r"\1",
        value,
        flags=re.I,
    )
    return re.sub(
        r"^https?://(?:dx\.)?doi\.org/(?:https?://(?:dx\.)?doi\.org/|doi:)(?=10\.\d{4,9}/)",
        "https://doi.org/",
        value,
        flags=re.I,
    )


def doi_field_path(value: str) -> str:
    """A publisher DOI field ends at its element or resolver path boundary."""
    value = html.unescape(value.strip())
    if re.match(r"^https?://(?:dx\.)?doi\.org/", value, re.I):
        value = urllib.parse.urlsplit(doi_resolver_target(value)).path.lstrip("/")
    value = re.sub(r"^doi:\s*", "", value, flags=re.I)
    return urllib.parse.unquote(value).strip()


def _clean_doi_value(doi: str) -> str:
    value = (
        unicodedata.normalize("NFKC", doi)
        .strip()
        .lower()
        .translate(DOI_DASH_TRANSLATION)
    )
    if re.match(r"^https?://(dx\.)?doi\.org/", value):
        value = urllib.parse.urlsplit(doi_resolver_target(value)).path.lstrip("/")
    value = re.sub(r"^doi:\s*", "", value)
    value = urllib.parse.unquote(value)
    value = re.sub(r"\s+", "", value)
    return value


def _idutils_normalized_doi(value: str) -> str:
    if not value:
        return ""
    idutils = _idutils_module()
    if idutils is None:
        return ""
    try:
        if not idutils.is_doi(value):
            return ""
        normalized = idutils.normalize_doi(value)
    except Exception:
        return ""
    return _clean_doi_value(str(normalized or ""))


def normalize_doi(doi: str | None) -> str:
    if not doi:
        return ""
    value = _clean_doi_value(doi)
    return _idutils_normalized_doi(value) or value


def doi_matches_expected(expected: str, observed: str) -> bool:
    """Match normalized DOIs, allowing a version only for an unversioned arXiv request."""
    if expected == observed:
        return True
    expected_id = arxiv_id_from_doi(expected)
    return bool(
        expected_id and expected_id == arxiv_base_id(arxiv_id_from_doi(observed))
    )


def doi_in_text(value: str) -> str:
    """Remove sentence punctuation and external closing delimiters only."""
    stack: list[str] = []
    pairs = {")": "(", "]": "[", "}": "{"}
    outside = set()
    for i, c in enumerate(value):
        if c in pairs.values():
            stack.append(c)
        elif c in pairs:
            if stack and stack[-1] == pairs[c]:
                stack.pop()
            else:
                outside.add(i)
    end = len(value)
    while end and (value[end - 1] in ".,;" or end - 1 in outside):
        end -= 1
    return value[:end]


def extract_doi(text: str | None) -> str | None:
    if not text:
        return None
    searchable_text = urllib.parse.unquote(html.unescape(text))
    match = SICI_DOI_PATTERN.search(searchable_text) or DOI_PATTERN.search(
        searchable_text
    )
    return normalize_doi(doi_in_text(match[0])) if match else None


def _path_text_from_parsed_url(parsed: urllib.parse.ParseResult) -> str:
    path = parsed.path
    if parsed.params:
        path = f"{path};{parsed.params}"
    return urllib.parse.unquote(html.unescape(path))


def _tail_after_doi_template_marker(template: str) -> str:
    for marker in URL_DOI_TEMPLATE_MARKERS:
        if marker in template:
            return template.split(marker, 1)[1]
    return ""


@functools.cache
def _provider_url_doi_suffixes(provider: str) -> tuple[frozenset[str], tuple[str, ...]]:
    from .provider_catalog import PROVIDER_CATALOG

    spec = PROVIDER_CATALOG.get(provider)
    if spec is None:
        return frozenset(), ()
    routes = set(URL_DOI_ROUTE_SUFFIX_OVERRIDES.get(provider, ()))
    extensions: set[str] = set()
    for template in (
        *spec.html_path_templates,
        *spec.landing_path_templates,
        *spec.xml_path_templates,
        *spec.pdf_path_templates,
    ):
        tail = _tail_after_doi_template_marker(template)
        if not tail.startswith(("/", ".")):
            continue
        suffix = re.split(r"[/#?]", tail.lstrip("/"), maxsplit=1)[0].strip().lower()
        if suffix and "{" not in suffix and "}" not in suffix:
            if tail.startswith("/"):
                routes.add(suffix)
            else:
                extensions.add(suffix)
    return frozenset(routes), tuple(sorted(extensions, key=len, reverse=True))


def _strip_url_doi_route_suffixes(doi: str, provider: str | None) -> str:
    value = normalize_doi(doi)
    if not value:
        return ""
    route_suffixes, extensions = _provider_url_doi_suffixes(
        (provider or "").strip().lower()
    )
    if route_suffixes:
        candidate = value.rstrip("/")
        head, separator, tail = candidate.rpartition("/")
        if separator and tail.lower() in route_suffixes:
            value = head
    for extension in extensions:
        if value.lower().endswith(extension):
            value = value[: -len(extension)]
            break
    return normalize_doi(value)


def nature_doi_from_article_url(url: str) -> str | None:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in {"http", "https"} or parsed.hostname not in {
        "nature.com",
        "www.nature.com",
    }:
        return None
    match = _NATURE_ARTICLE_PATH_PATTERN.fullmatch(parsed.path)
    return f"10.1038/{match[1].lower()}" if match else None


def extract_doi_from_url(url: str | None) -> str | None:
    if not url:
        return None
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return extract_doi(url)
    if parsed.hostname in {"doi.org", "dx.doi.org"}:
        path = _path_text_from_parsed_url(parsed).lstrip("/")
        if DOI_PATTERN.fullmatch(path) or SICI_DOI_PATTERN.fullmatch(path):
            return normalize_doi(path)
    if doi := nature_doi_from_article_url(url):
        return doi
    if is_rsc_journal_url(url):
        doi = rsc_legacy_doi(url) or extract_doi(_path_text_from_parsed_url(parsed))
        return doi if doi and doi.startswith("10.1039/") else None
    provider = infer_provider_from_url(url)
    for _, value in urllib.parse.parse_qsl(parsed.query, keep_blank_values=False):
        query_doi = extract_doi(value)
        if query_doi:
            return _strip_url_doi_route_suffixes(query_doi, provider) or query_doi
    path_doi = extract_doi(_path_text_from_parsed_url(parsed))
    if path_doi:
        return _strip_url_doi_route_suffixes(path_doi, provider) or path_doi
    hostname = (parsed.hostname or "").lower()
    if hostname == "journals.ametsoc.org" or hostname.endswith(".journals.ametsoc.org"):
        path = _path_text_from_parsed_url(parsed)
        match = _AMS_ARTICLE_PATH_PATTERN.fullmatch(path)
        if match:
            article_id = match.group("article_id").lower()
            aop_id = match.group("aop_id")
            if aop_id is None or aop_id.lower() == article_id:
                return normalize_doi(f"10.1175/{article_id}")
        legacy = _AMS_LEGACY_ARTICLE_PATH_PATTERN.fullmatch(path)
        if (
            legacy
            and _AMS_LEGACY_JOURNAL_CODES.get(legacy.group("journal").lower())
            == legacy.group("code").lower()
        ):
            article_id = legacy.group("article_id").replace("_", ".")
            return normalize_doi(f"10.1175/{article_id}")
    return None


def infer_provider_from_doi(doi: str | None) -> str | None:
    from .provider_catalog import ordered_provider_specs

    normalized = normalize_doi(doi)
    matches = [
        (len(prefix), -spec.status_order, spec.name)
        for spec in ordered_provider_specs()
        for raw_prefix in spec.doi_prefixes
        if (prefix := str(raw_prefix or "").strip().lower())
        and normalized.startswith(prefix)
    ]
    if matches:
        return max(matches)[-1]
    return None


def infer_provider_from_publisher(publisher: str | None) -> str | None:
    from .provider_catalog import PUBLISHER_PROVIDER_MAP

    return PUBLISHER_PROVIDER_MAP.get(normalize_journal_name(publisher))


def infer_provider_from_url(url: str | None) -> str | None:
    from .provider_catalog import (
        ordered_provider_specs,
        provider_domain_matches,
    )

    if not url:
        return None
    parsed = urllib.parse.urlparse(url)
    hostname = (parsed.hostname or "").lower()
    for spec in ordered_provider_specs():
        if provider_domain_matches(spec.name, hostname):
            if spec.name == "innovation":
                # This publisher also links articles served by Elsevier.
                path_doi = extract_doi(_path_text_from_parsed_url(parsed))
                if infer_provider_from_doi(path_doi) == "elsevier":
                    return "elsevier"
            return spec.name
    return None


def _ordered_provider_signals(
    *,
    landing_urls: list[str | None] | None = None,
    publishers: list[str | None] | None = None,
    doi: str | None = None,
) -> list[tuple[str, str]]:
    signals: list[tuple[str, str]] = []
    for url in landing_urls or []:
        if provider := infer_provider_from_url(url):
            signals.append((provider, "domain"))
    for publisher in publishers or []:
        if provider := infer_provider_from_publisher(publisher):
            signals.append((provider, "publisher"))
    if provider := infer_provider_from_doi(doi):
        signals.append((provider, "doi"))
        if provider == "elsevier":
            # The Innovation also publishes Elsevier-assigned journal DOIs.
            signals = [item for item in signals if item[0] != "innovation"]
    if any(
        provider == "essoar" and signal in {"doi", "domain"}
        for provider, signal in signals
    ):
        signals = [item for item in signals if item != ("wiley", "publisher")]
    return signals


@dataclass(frozen=True)
class ProviderIdentityCandidate:
    """Provider routing evidence with explicit access-boundary strength."""

    provider: str
    signal: str
    strength: str


def ordered_provider_candidate_evidence(
    *,
    landing_urls: list[str | None] | None = None,
    publishers: list[str | None] | None = None,
    doi: str | None = None,
) -> list[ProviderIdentityCandidate]:
    """Return ordered candidates without discarding contradictory signals.

    A DOI-prefix match is strong.  Without one, two independent catalog
    signals agreeing on the same provider are strong; a domain or publisher
    signal alone remains weak and therefore cannot turn ``no_access`` into a
    global waterfall stop.
    """

    ordered = _ordered_provider_signals(
        landing_urls=landing_urls,
        publishers=publishers,
        doi=doi,
    )
    signals_by_provider: dict[str, dict[str, None]] = {}
    for provider, signal in ordered:
        signals_by_provider.setdefault(provider, {})[signal] = None

    result: list[ProviderIdentityCandidate] = []
    for provider, signals in signals_by_provider.items():
        signal = next(iter(signals))
        strong = "doi" in signals or len(signals) >= 2
        result.append(
            ProviderIdentityCandidate(
                provider=provider,
                signal=signal,
                strength="strong" if strong else "weak",
            )
        )
    return result


def infer_provider_from_signals(
    *,
    landing_urls: list[str | None] | None = None,
    publishers: list[str | None] | None = None,
    doi: str | None = None,
) -> str | None:
    candidates = ordered_provider_candidate_evidence(
        landing_urls=landing_urls,
        publishers=publishers,
        doi=doi,
    )
    return candidates[0].provider if candidates else None


@dataclass(frozen=True)
class IdentityValidationResult:
    status: str
    method: str
    confidence: str
    expected_doi: str | None = None
    observed_doi: str | None = None
    expected_arxiv_id: str | None = None
    observed_arxiv_id: str | None = None
    title_score: float | None = None
    reason: str | None = None

    @property
    def mismatch(self) -> bool:
        return self.status == "mismatch"

    def to_dict(self) -> dict[str, Any]:
        return {
            key: value for key, value in asdict(self).items() if value not in (None, "")
        }


def _arxiv_identity(value: str | None) -> tuple[str, str | None]:
    from .arxiv_id import normalize_arxiv_id

    candidate = normalize_arxiv_id(value) or normalize_arxiv_id(normalize_doi(value))
    identifier, _, version = candidate.lower().rpartition("v")
    return (
        (identifier, "v" + version)
        if identifier and version.isdigit()
        else (candidate.lower(), None)
    )


def _identity_value(mapping: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        value = mapping.get(key)
        if value not in (None, ""):
            return str(value)
    return ""


def validate_extracted_identity(
    expected: Mapping[str, Any],
    observed: Mapping[str, Any] | None,
    evidence: Mapping[str, Any] | None = None,
) -> IdentityValidationResult:
    """Compare independent response identity before related assets are fetched."""

    observed_mapping = observed or {}
    evidence_mapping = evidence or {}
    expected_doi = normalize_doi(_identity_value(expected, "doi")) or None
    observed_doi = (
        normalize_doi(
            _identity_value(evidence_mapping, "doi", "response_doi")
            or _identity_value(observed_mapping, "response_doi")
        )
        or None
    )

    expected_arxiv, expected_version = _arxiv_identity(
        _identity_value(expected, "arxiv_id", "doi")
    )
    observed_arxiv, observed_version = _arxiv_identity(
        _identity_value(evidence_mapping, "arxiv_id", "doi")
        or _identity_value(observed_mapping, "response_arxiv_id")
    )
    if expected_arxiv and observed_arxiv:
        if expected_arxiv != observed_arxiv or (
            expected_version
            and observed_version
            and expected_version != observed_version
        ):
            return IdentityValidationResult(
                status="mismatch",
                method="arxiv_id",
                confidence="high",
                expected_doi=expected_doi,
                observed_doi=observed_doi,
                expected_arxiv_id=expected_arxiv + (expected_version or ""),
                observed_arxiv_id=observed_arxiv + (observed_version or ""),
                reason="The response arXiv identifier does not match the request.",
            )
        return IdentityValidationResult(
            status="match",
            method="arxiv_id",
            confidence="high",
            expected_doi=expected_doi,
            observed_doi=observed_doi,
            expected_arxiv_id=expected_arxiv + (expected_version or ""),
            observed_arxiv_id=observed_arxiv + (observed_version or ""),
        )

    if expected_doi and observed_doi:
        if expected_doi != observed_doi:
            return IdentityValidationResult(
                status="mismatch",
                method="doi",
                confidence="high",
                expected_doi=expected_doi,
                observed_doi=observed_doi,
                reason="The response DOI does not match the requested DOI.",
            )
        return IdentityValidationResult(
            status="match",
            method="doi",
            confidence="high",
            expected_doi=expected_doi,
            observed_doi=observed_doi,
        )

    expected_title = normalize_text(_identity_value(expected, "title"))
    observed_title = normalize_text(
        _identity_value(evidence_mapping, "title")
        or _identity_value(observed_mapping, "response_title")
    )
    if expected_title and observed_title:
        title_score = round(
            ratio(expected_title.casefold(), observed_title.casefold()), 2
        )
        return IdentityValidationResult(
            status="match" if title_score >= 92.0 else "insufficient",
            method="title",
            confidence="medium" if title_score >= 92.0 else "low",
            expected_doi=expected_doi,
            observed_doi=observed_doi,
            title_score=title_score,
            reason=(
                None
                if title_score >= 92.0
                else "Response title evidence is not strong enough to prove identity."
            ),
        )

    return IdentityValidationResult(
        status="insufficient",
        method="none",
        confidence="none",
        expected_doi=expected_doi,
        observed_doi=observed_doi,
        reason="The response did not expose an independent identity signal.",
    )

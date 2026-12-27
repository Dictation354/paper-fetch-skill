"""Resolve DOI, URL, or title queries into a single normalized lookup object."""

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from typing import TYPE_CHECKING, Any

from rapidfuzz import fuzz

from ..arxiv_id import (
    arxiv_id_from_doi,
    arxiv_id_from_query,
    arxiv_id_from_url,
    canonical_arxiv_abs_url,
    canonical_arxiv_doi,
)
from ..config import build_publisher_user_agent, build_runtime_env
from ..elsevier_identifiers import extract_elsevier_pii_from_url
from ..extraction.html.landing import LandingHtmlFetchResult, fetch_landing_html
from ..html_lookup import is_html_lookup_challenge_title, is_usable_html_lookup_title
from ..http import HttpTransport, RequestFailure, decode_json_object_response
from ..mdpi_url import mdpi_doi_from_landing_url
from ..metadata.crossref import CrossrefLookupClient
from ..metadata.types import CrossrefMetadata
from ..providers.base import ProviderFailure, map_request_failure
from ..publication_dates import publication_years
from ..publisher_identity import (
    DOI_PATTERN,
    SICI_DOI_PATTERN,
    extract_doi,
    extract_doi_from_url,
    infer_provider_from_signals,
    normalize_doi,
)
from ..reason_codes import ERROR, NO_RESULT, NOT_SUPPORTED
from ..rsc_url import is_rsc_silverchair_article
from ..utils import canonical_author_key, normalize_text

if TYPE_CHECKING:
    from ..runtime import RuntimeContext

CONFIDENT_SCORE_MIN = 0.90
CONFIDENT_MARGIN_MIN = 0.05
MIN_HTML_TITLE_LOOKUP_CHARS = 24
MAX_URL_REDIRECTS = 3
_PMC_ID_CONVERTER = "https://pmc.ncbi.nlm.nih.gov/tools/idconv/api/v1/articles/"
_NCBI_ESUMMARY = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
FORMAL_PUBLICATION_RELAXED_SCORE_MIN = 0.84
FORMAL_PUBLICATION_FORMAL_MARGIN_MIN = 0.10
FORMAL_PUBLICATION_PREPRINT_SCORE_GAP_MAX = 0.20
PREPRINT_DOI_PREFIXES = (
    "10.1101/",
    "10.21203/",
    "10.22541/au.",
)
PREPRINT_HOST_TOKENS = (
    "authorea.com",
    "biorxiv.org",
    "medrxiv.org",
    "researchsquare.com",
)
AMS_OLD_STYLE_SLUG_PATTERN = re.compile(
    r"^(?P<issn>\d{4}-\d{4})_"
    r"(?P<year>\d{4})_"
    r"(?P<volume>\d{3})_"
    r"(?P<page>\d{4})_"
    r"(?P<code>[A-Za-z0-9]+)_2_0_co_2$",
    flags=re.IGNORECASE,
)


@dataclass
class StructuredResolveRequest:
    query: str | None = None
    title: str | None = None
    authors: tuple[str, ...] = ()
    year: int | None = None

    @classmethod
    def from_value(
        cls, value: str | StructuredResolveRequest
    ) -> StructuredResolveRequest:
        if isinstance(value, StructuredResolveRequest):
            return value
        return cls(query=str(value or "").strip() or None)

    @property
    def lookup_query(self) -> str:
        return str(self.query or self.title or "").strip()

    @property
    def is_structured(self) -> bool:
        return self.query is None and self.title is not None


@dataclass
class ResolvedQuery:
    query: str
    query_kind: str
    doi: str | None = None
    landing_url: str | None = None
    provider_hint: str | None = None
    confidence: float = 0.0
    candidates: list[dict[str, Any]] = field(default_factory=list)
    title: str | None = None
    provider_identifiers: dict[str, str] = field(default_factory=dict)
    duration_ms: float | None = field(default=None, repr=False, compare=False)
    access_details: Mapping[str, Any] | None = field(
        default=None, repr=False, compare=False
    )

    @property
    def access_failure(self) -> ProviderFailure | None:
        if self.access_details is None:
            return None
        from ..quality.access_boundary import paywall_failure

        details = dict(self.access_details)
        return paywall_failure(details, body=details.pop("received_html", ""))

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(replace(self, access_details=None))
        del payload["duration_ms"]
        del payload["access_details"]
        return payload


def is_url(value: str) -> bool:
    parsed = urllib.parse.urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _ncbi_article_id(url: str) -> tuple[str, str] | None:
    parsed = urllib.parse.urlsplit(url)
    if parsed.hostname == "pubmed.ncbi.nlm.nih.gov":
        match = re.fullmatch(r"/([0-9]+)/?", parsed.path)
        return ("pubmed", match[1]) if match else None
    if parsed.hostname == "pmc.ncbi.nlm.nih.gov":
        prefix = r"/(?:pmc/)?articles/"
    elif parsed.hostname in {"ncbi.nlm.nih.gov", "www.ncbi.nlm.nih.gov"}:
        prefix = "/pmc/articles/"
    else:
        return None
    match = re.fullmatch(
        rf"{prefix}(PMC[0-9]+)(?:/(?:pdf(?:/[^/]*)?)?)?", parsed.path, re.IGNORECASE
    )
    return ("pmc", match[1].upper()) if match else None


def _ncbi_timeout(context: RuntimeContext | None) -> float:
    if context is None:
        return 15.0
    context.raise_if_cancelled()
    remaining = context.remaining_seconds(15.0)
    if remaining <= 0:
        raise ProviderFailure(
            ERROR, "Request deadline exceeded during NCBI resolution."
        ).with_updates(
            provider="resolver",
            stage="identity",
            error_category="timeout",
            retryable=False,
        )
    return remaining


def _ncbi_doi(
    database: str,
    article_id: str,
    *,
    transport: HttpTransport,
    context: RuntimeContext | None,
) -> str | None:
    def fetch(url: str, query: dict[str, str]) -> dict[str, Any]:
        timeout = _ncbi_timeout(context)
        try:
            response = transport.request(
                "GET",
                url,
                query={**query, "tool": "paper-fetch"},
                timeout=timeout,
                retry_on_transient=True,
            )
            result = decode_json_object_response(response, label="NCBI")
        except RequestFailure:
            result = {}
        _ncbi_timeout(context)
        return result

    def canonical(value: Any) -> str | None:
        doi = normalize_doi(value) if isinstance(value, str) else ""
        return (
            doi
            if DOI_PATTERN.fullmatch(doi) or SICI_DOI_PATTERN.fullmatch(doi)
            else None
        )

    records = fetch(_PMC_ID_CONVERTER, {"ids": article_id, "format": "json"}).get(
        "records"
    )
    if isinstance(records, list):
        for record in records:
            if (
                isinstance(record, Mapping)
                and str(record.get("status", "")).casefold() != "error"
                and any(
                    str(record.get(key, "")).casefold() == article_id.casefold()
                    for key in ("pmcid", "pmid", "requested-id")
                )
                and (doi := canonical(record.get("doi")))
            ):
                return doi

    uid = article_id.removeprefix("PMC")
    result = fetch(_NCBI_ESUMMARY, {"db": database, "id": uid, "retmode": "json"}).get(
        "result"
    )
    summary = result.get(uid) if isinstance(result, Mapping) else None
    article_ids = summary.get("articleids") if isinstance(summary, Mapping) else None
    if isinstance(article_ids, list):
        for item in article_ids:
            if isinstance(item, Mapping) and item.get("idtype") == "doi":
                if doi := canonical(item.get("value")):
                    return doi
    return None


def direct_url_doi(value: str) -> str | None:
    """Resolve a publisher URL without making a landing-page request."""
    return (
        mdpi_doi_from_landing_url(value)
        or extract_doi_from_url(value)
        or _ams_sici_doi_from_url(value)
    )


def _ams_sici_doi_from_url(value: str) -> str | None:
    parsed = urllib.parse.urlparse(value)
    hostname = (parsed.hostname or "").lower()
    if hostname != "journals.ametsoc.org" and not hostname.endswith(
        ".journals.ametsoc.org"
    ):
        return None
    stem = urllib.parse.unquote(parsed.path.rsplit("/", 1)[-1]).rsplit(".", 1)[0]
    match = AMS_OLD_STYLE_SLUG_PATTERN.match(stem)
    if not match:
        return None
    return normalize_doi(
        "10.1175/"
        f"{match.group('issn')}({match.group('year')})"
        f"{match.group('volume')}<{match.group('page')}:{match.group('code').upper()}>2.0.CO;2"
    )


def normalize_title(value: str) -> str:
    lowered = re.sub(r"[^a-z0-9]+", " ", value.lower())
    return re.sub(r"\s+", " ", lowered).strip()


def token_jaccard_score(left: str, right: str) -> float:
    left_tokens = set(normalize_title(left).split())
    right_tokens = set(normalize_title(right).split())
    if not left_tokens or not right_tokens:
        return 0.0
    return len(left_tokens & right_tokens) / len(left_tokens | right_tokens)


def sequence_ratio(left: str, right: str) -> float:
    return fuzz.ratio(normalize_title(left), normalize_title(right)) / 100


def candidate_score(query: str, candidate_title: str) -> float:
    jaccard = token_jaccard_score(query, candidate_title)
    ratio = sequence_ratio(query, candidate_title)
    return round((0.7 * jaccard) + (0.3 * ratio), 6)


def _candidate_author_keys(candidate: Mapping[str, Any]) -> set[str]:
    return {
        key
        for key in (
            canonical_author_key(str(author))
            for author in candidate.get("authors") or []
            if normalize_text(author)
        )
        if key
    }


def _author_name_parts(value: str) -> tuple[str, list[str]]:
    parts = value.casefold().split(",", 1)

    def tokens(text: str) -> list[str]:
        return re.findall(r"[^\W\d_]+", text, re.UNICODE)

    if len(parts) == 2:
        return " ".join(tokens(parts[0])), tokens(parts[1])
    words = tokens(value.casefold())
    return (words[-1], words[:-1]) if words else ("", [])


def _author_evidence(left: str, right: str) -> float:
    surname, given = _author_name_parts(left)
    other_surname, other_given = _author_name_parts(right)
    if not surname or surname != other_surname:
        return 0.0
    if not given or not other_given:
        return 0.5
    for first, second in zip(given, other_given, strict=False):
        if first != second and not (
            first[0] == second[0] and min(len(first), len(second)) == 1
        ):
            return 0.0
    if given == other_given and all(len(part) > 1 for part in given):
        return 1.0
    return 0.8


def _author_match_score(
    requested_authors: tuple[str, ...], candidate: Mapping[str, Any]
) -> float:
    requested = [author for author in requested_authors if normalize_text(author)]
    authors = [
        str(author)
        for author in candidate.get("authors") or []
        if normalize_text(author)
    ]
    if not requested or not authors:
        return 0.0
    # Rectangular Hungarian assignment with dummy authors: each candidate can
    # support only one requested name, and unmatched names contribute zero.
    n, m = len(requested), max(len(requested), len(authors))
    costs = [
        [-_author_evidence(name, author) for author in authors]
        + [0.0] * (m - len(authors))
        for name in requested
    ]
    u, v, assignment = [0.0] * (n + 1), [0.0] * (m + 1), [0] * (m + 1)
    for row in range(1, n + 1):
        assignment[0] = row
        column, minimum, used, previous = (
            0,
            [float("inf")] * (m + 1),
            [False] * (m + 1),
            [0] * (m + 1),
        )
        while True:
            used[column] = True
            active = assignment[column]
            delta, next_column = float("inf"), 0
            for j in range(1, m + 1):
                if used[j]:
                    continue
                cost = costs[active - 1][j - 1] - u[active] - v[j]
                if cost < minimum[j]:
                    minimum[j], previous[j] = cost, column
                if minimum[j] < delta:
                    delta, next_column = minimum[j], j
            for j in range(m + 1):
                if used[j]:
                    u[assignment[j]] += delta
                    v[j] -= delta
                else:
                    minimum[j] -= delta
            column = next_column
            if assignment[column] == 0:
                break
        while column:
            previous_column = previous[column]
            assignment[column] = assignment[previous_column]
            column = previous_column
    return round(
        sum(-costs[row - 1][j - 1] for j, row in enumerate(assignment[1:], 1) if row)
        / n,
        6,
    )


def _year_match_score(year: int | None, candidate: Mapping[str, Any]) -> float:
    if year is None:
        return 0.0
    years = publication_years(candidate.get("publication_dates"))
    return max(
        (
            1.0 if value == year else 0.5 if abs(value - year) == 1 else 0.0
            for value in years
        ),
        default=0.0,
    )


def is_preprint_candidate(candidate: Mapping[str, Any]) -> bool:
    doi = normalize_doi(str(candidate.get("doi") or "")) or ""
    landing_url = str(candidate.get("landing_page_url") or "").lower()
    if any(doi.startswith(prefix) for prefix in PREPRINT_DOI_PREFIXES):
        return True
    return any(token in landing_url for token in PREPRINT_HOST_TOKENS)


def is_formal_publication_candidate(candidate: Mapping[str, Any]) -> bool:
    return bool(
        str(candidate.get("journal_title") or "").strip()
    ) and not is_preprint_candidate(candidate)


def score_candidates(
    query: str | StructuredResolveRequest, candidates: list[CrossrefMetadata]
) -> list[dict[str, Any]]:
    request = StructuredResolveRequest.from_value(query)
    lookup_query = request.lookup_query
    use_author_score = bool(request.authors) and any(
        _candidate_author_keys(item) for item in candidates
    )
    use_year_score = request.year is not None and any(
        bool(publication_years(item.get("publication_dates"))) for item in candidates
    )
    author_weight = 0.12 if use_author_score else 0.0
    year_weight = 0.06 if use_year_score else 0.0
    title_weight = 1.0 - author_weight - year_weight
    scored: list[dict[str, Any]] = []
    for item in candidates:
        title = str(item.get("title") or "")
        title_score = candidate_score(lookup_query, title)
        author_score = _author_match_score(request.authors, item)
        year_score = _year_match_score(request.year, item)
        score = round(
            (title_weight * title_score)
            + (author_weight * author_score)
            + (year_weight * year_score),
            6,
        )
        provider_hint = infer_provider_from_signals(
            landing_urls=[str(item.get("landing_page_url") or "")],
            publishers=[str(item.get("publisher") or "")],
            doi=str(item.get("doi") or ""),
        )
        scored.append(
            {
                "doi": item.get("doi"),
                "title": item.get("title"),
                "authors": item.get("authors") or [],
                "journal_title": item.get("journal_title"),
                "publication_dates": item.get("publication_dates") or [],
                "article_type": item.get("article_type"),
                "relations": item.get("relations") or [],
                "update_to": item.get("update_to") or [],
                "landing_page_url": item.get("landing_page_url"),
                "provider_hint": provider_hint,
                "score": score,
                "title_score": title_score,
                "author_score": author_score,
                "year_score": year_score,
                "is_preprint": is_preprint_candidate(item),
                "is_formal_publication": is_formal_publication_candidate(item),
            }
        )
    return sorted(
        scored,
        key=lambda item: (
            item["score"],
            item["title_score"],
            item["author_score"],
            item["year_score"],
            bool(item["is_formal_publication"]),
            not bool(item["is_preprint"]),
        ),
        reverse=True,
    )


def select_formal_publication_candidate(
    candidates: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if not candidates:
        return None
    formal_candidates = [
        item for item in candidates if item.get("is_formal_publication")
    ]
    if not formal_candidates:
        return None
    formal_candidates.sort(key=lambda item: item["score"], reverse=True)
    selected = formal_candidates[0]
    if selected["score"] < FORMAL_PUBLICATION_RELAXED_SCORE_MIN:
        return None
    runner_up_score = (
        formal_candidates[1]["score"] if len(formal_candidates) > 1 else 0.0
    )
    if selected["score"] - runner_up_score < FORMAL_PUBLICATION_FORMAL_MARGIN_MIN:
        return None
    if not any(item.get("is_preprint") for item in candidates):
        return selected if selected is candidates[0] else None
    if (
        candidates[0]["score"] - selected["score"]
        <= FORMAL_PUBLICATION_PREPRINT_SCORE_GAP_MAX
    ):
        return selected
    return None


def should_defer_preprint_for_formal_publication(
    candidates: list[dict[str, Any]],
) -> bool:
    if not candidates or not candidates[0].get("is_preprint"):
        return False
    top_score = candidates[0]["score"]
    return any(
        item.get("is_formal_publication")
        and item["score"] >= FORMAL_PUBLICATION_RELAXED_SCORE_MIN
        and top_score - item["score"] <= FORMAL_PUBLICATION_PREPRINT_SCORE_GAP_MAX
        for item in candidates
    )


def is_confident_top_candidate(candidates: list[dict[str, Any]]) -> bool:
    if not candidates:
        return False
    if should_defer_preprint_for_formal_publication(candidates):
        return False
    top_one = candidates[0]
    top_two_score = candidates[1]["score"] if len(candidates) > 1 else 0.0
    return (
        top_one["score"] >= CONFIDENT_SCORE_MIN
        and (top_one["score"] - top_two_score) >= CONFIDENT_MARGIN_MIN
    )


def _resolve_arxiv(normalized_query: str) -> ResolvedQuery | None:
    direct_arxiv_id = arxiv_id_from_query(normalized_query)
    if not direct_arxiv_id:
        return None
    if arxiv_id_from_url(normalized_query) or normalized_query.lower().startswith(
        "arxiv:"
    ):
        kind = "url" if is_url(normalized_query) else "arxiv_id"
    elif not is_url(normalized_query):
        kind = "doi" if arxiv_id_from_doi(normalized_query) else "arxiv_id"
    else:
        return None
    return ResolvedQuery(
        query=normalized_query,
        query_kind=kind,
        doi=canonical_arxiv_doi(direct_arxiv_id),
        landing_url=canonical_arxiv_abs_url(direct_arxiv_id),
        provider_hint="arxiv",
        confidence=1.0,
    )


def _resolve_doi(
    normalized_query: str,
    direct_doi: str,
    crossref: CrossrefLookupClient,
    context: RuntimeContext | None,
) -> ResolvedQuery:
    provider_hint = infer_provider_from_signals(doi=direct_doi)
    if provider_hint is None:
        from ..providers.registry import LazyProviderClients
        from ..workflow.session_cache import fetch_crossref_metadata_with_session_cache

        try:
            # Injected providers own their metadata, independently of resolver lookups.
            if context is not None and (
                context.clients is None
                or isinstance(context.clients, LazyProviderClients)
            ):
                crossref_metadata = fetch_crossref_metadata_with_session_cache(
                    direct_doi, crossref_client=crossref, context=context
                )
            else:
                crossref_metadata = crossref.fetch_metadata({"doi": direct_doi})
        except ProviderFailure:
            crossref_metadata = None
        provider_hint = infer_provider_from_signals(
            landing_urls=[str((crossref_metadata or {}).get("landing_page_url") or "")],
            publishers=[str((crossref_metadata or {}).get("publisher") or "")],
            doi=direct_doi,
        )
    return ResolvedQuery(
        query=normalized_query,
        query_kind="doi",
        doi=direct_doi,
        landing_url=None,
        provider_hint=provider_hint,
        confidence=1.0,
    )


def _resolve_title(
    request: StructuredResolveRequest,
    crossref: CrossrefLookupClient,
    context: RuntimeContext | None,
) -> ResolvedQuery:
    normalized_query = request.lookup_query
    mixed = None
    if not request.is_structured:
        match = re.fullmatch(
            r"(.+?)\s+([^\W\d_][^\W\d_'-]*(?:[-'][^\W\d_]+)*)\s+((?:19|20)\d{2})",
            normalized_query,
        )
        if match:
            mixed = StructuredResolveRequest(
                title=match[1], authors=(match[2],), year=int(match[3])
            )

    candidates: list[CrossrefMetadata] = []
    seen_dois: set[str] = set()
    for title_only, rows in ((False, 5), (True, 20)):
        if context is not None:
            context.raise_if_cancelled()
        try:
            results = crossref.search_bibliographic_candidates(
                mixed.lookup_query if mixed and title_only else normalized_query,
                rows=rows,
                title_only=title_only,
            )
        except ProviderFailure:
            if not candidates:
                raise
            break
        for item in results:
            doi = normalize_doi(item.get("doi"))
            if doi and doi in seen_dois:
                continue
            seen_dois.add(doi)
            candidates.append(item)
        scored = score_candidates(request, candidates)
        selected = select_formal_publication_candidate(scored)
        if mixed and scored:
            ranked = score_candidates(mixed, candidates)
            best = select_formal_publication_candidate(ranked) or ranked[0]
            if (
                best["title_score"] >= CONFIDENT_SCORE_MIN
                and best["title_score"] > scored[0]["title_score"]
            ):
                if not best["author_score"] or best["year_score"] != 1:
                    continue
                scored = ranked
                selected = select_formal_publication_candidate(scored)
        if selected is not None or is_confident_top_candidate(scored):
            top_one = selected or scored[0]
            return ResolvedQuery(
                query=normalized_query,
                query_kind="title",
                doi=normalize_doi(str(top_one.get("doi") or "")) or None,
                landing_url=top_one.get("landing_page_url"),
                provider_hint=top_one.get("provider_hint"),
                confidence=top_one["score"],
                title=top_one.get("title"),
            )

    if not scored:
        raise ProviderFailure(
            NO_RESULT, "Crossref returned no metadata results for the title query."
        )
    top_one = scored[0]
    return ResolvedQuery(
        query=normalized_query,
        query_kind="title",
        landing_url=top_one.get("landing_page_url"),
        provider_hint=top_one.get("provider_hint"),
        confidence=top_one["score"],
        candidates=scored[:5],
        title=top_one.get("title"),
    )


def _resolve_landing_metadata(
    normalized_query: str,
    landing_fetch: LandingHtmlFetchResult,
    direct_doi: str | None,
    crossref: CrossrefLookupClient,
) -> ResolvedQuery:
    response_url = landing_fetch.final_url
    html_metadata = landing_fetch.metadata
    landing_url = urllib.parse.urljoin(
        response_url,
        str(html_metadata.get("landing_page_url") or response_url).strip()
        or response_url,
    )
    resolved_doi = (
        normalize_doi(str(html_metadata.get("doi") or direct_doi or "")) or None
    )
    provider_hint = infer_provider_from_signals(
        landing_urls=[response_url, landing_url],
        doi=resolved_doi,
    )
    html_title = str(html_metadata.get("title") or "").strip() or None
    lookup_title = str(html_metadata.get("lookup_title") or "").strip() or None
    title_for_lookup = (
        html_title
        if is_usable_html_lookup_title(
            html_title, min_normalized_chars=MIN_HTML_TITLE_LOOKUP_CHARS
        )
        else None
    )
    if title_for_lookup is None and is_usable_html_lookup_title(
        lookup_title,
        min_normalized_chars=MIN_HTML_TITLE_LOOKUP_CHARS,
    ):
        title_for_lookup = lookup_title
    selected_title = (
        html_title if is_usable_html_lookup_title(html_title) else title_for_lookup
    )
    challenge_title = html_metadata.get(
        "lookup_challenge_title"
    ) or is_html_lookup_challenge_title(html_title)
    url_candidates: list[dict[str, Any]] = []
    confidence = 1.0 if direct_doi else (0.95 if resolved_doi else 0.0)
    if title_for_lookup and (not resolved_doi or provider_hint is None):
        url_candidates = score_candidates(
            title_for_lookup,
            crossref.search_bibliographic_candidates(title_for_lookup, rows=5),
        )
        selected_candidate = select_formal_publication_candidate(url_candidates)
        if selected_candidate is not None or is_confident_top_candidate(url_candidates):
            top_one = selected_candidate or url_candidates[0]
            if not resolved_doi:
                resolved_doi = normalize_doi(str(top_one.get("doi") or "")) or None
                confidence = top_one["score"]
                selected_title = str(top_one.get("title") or "") or title_for_lookup
                url_candidates = []
            if provider_hint is None:
                provider_hint = top_one.get("provider_hint") or provider_hint
    return ResolvedQuery(
        query=normalized_query,
        query_kind="url",
        doi=resolved_doi,
        landing_url=None
        if challenge_title and not resolved_doi and not selected_title
        else landing_url,
        provider_hint=provider_hint,
        confidence=confidence,
        candidates=url_candidates,
        title=selected_title,
    )


def _resolve_url(
    normalized_query: str,
    active_transport: HttpTransport,
    active_env: Mapping[str, str],
    crossref: CrossrefLookupClient,
    context: RuntimeContext | None,
) -> ResolvedQuery:
    ncbi_id = _ncbi_article_id(normalized_query)
    if ncbi_id is not None and (
        doi := _ncbi_doi(*ncbi_id, transport=active_transport, context=context)
    ):
        timeout = _ncbi_timeout(context)
        ncbi_crossref = CrossrefLookupClient(
            active_transport,
            {
                key: value
                for key, value in active_env.items()
                if key != "CROSSREF_MAILTO"
            },
        )
        try:
            ncbi_metadata = ncbi_crossref.fetch_metadata({"doi": doi}, timeout=timeout)
        except (ProviderFailure, RequestFailure):
            ncbi_metadata = None
        _ncbi_timeout(context)
        landing_url = (ncbi_metadata or {}).get("landing_page_url")
        if landing_url and _ncbi_article_id(landing_url) is not None:
            landing_url = None
        provider_hint = infer_provider_from_signals(
            doi=doi
        ) or infer_provider_from_signals(
            landing_urls=[landing_url],
            publishers=[(ncbi_metadata or {}).get("publisher")],
        )
        return ResolvedQuery(
            query=normalized_query,
            query_kind="url",
            doi=doi,
            title=(ncbi_metadata or {}).get("title"),
            landing_url=landing_url,
            provider_hint=provider_hint,
            confidence=1.0,
        )

    direct_doi = direct_url_doi(normalized_query)
    if direct_doi:
        direct_provider_hint = infer_provider_from_signals(
            landing_urls=[normalized_query],
            doi=direct_doi,
        )
        if direct_provider_hint is not None:
            return ResolvedQuery(
                query=normalized_query,
                query_kind="url",
                doi=direct_doi,
                landing_url=normalized_query,
                provider_hint=direct_provider_hint,
                confidence=1.0,
            )
    direct_provider_hint = infer_provider_from_signals(landing_urls=[normalized_query])
    if direct_provider_hint == "elsevier":
        elsevier_pii = extract_elsevier_pii_from_url(normalized_query)
        if elsevier_pii:
            return ResolvedQuery(
                query=normalized_query,
                query_kind="url",
                landing_url=normalized_query,
                provider_hint="elsevier",
                confidence=1.0,
                provider_identifiers={"pii": elsevier_pii},
            )
    request_headers = {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "User-Agent": build_publisher_user_agent(active_env),
    }
    current_url = normalized_query
    rsc_article = is_rsc_silverchair_article(current_url)
    landing_fetch = None
    landing_failure = None
    try:
        landing_fetch = fetch_landing_html(
            current_url,
            transport=active_transport,
            headers=request_headers,
            max_redirects=MAX_URL_REDIRECTS,
            retry_on_transient=True,
        )
    except RequestFailure as exc:
        if direct_doi:
            provider_hint = infer_provider_from_signals(
                landing_urls=[normalized_query],
                doi=direct_doi,
            )
            return ResolvedQuery(
                query=normalized_query,
                query_kind="url",
                doi=direct_doi,
                landing_url=normalized_query,
                provider_hint=provider_hint,
                confidence=1.0,
            )
        landing_failure = exc
    if rsc_article:
        from ..providers.rsc import resolve_article_page

        identity = resolve_article_page(
            current_url, landing=landing_fetch, env=active_env, context=context
        )
        if identity is not None:
            return ResolvedQuery(
                query=normalized_query,
                query_kind="url",
                doi=identity.doi,
                landing_url=identity.url,
                provider_hint="rsc",
                confidence=0.95,
                title=identity.title,
                access_details=identity.access_failure.diagnostics.details
                if identity.access_failure is not None
                else None,
            )
        if landing_fetch is not None and not landing_fetch.metadata.get(
            "lookup_challenge_title"
        ):
            return ResolvedQuery(
                query=normalized_query,
                query_kind="url",
                landing_url=normalized_query,
                provider_hint="rsc",
            )
    if landing_fetch is None:
        if landing_failure is not None:
            raise map_request_failure(
                landing_failure, provider="resolver", stage="identity"
            ).with_updates(
                code=ERROR,
                message=f"Failed to fetch landing page: {landing_failure}",
            ) from landing_failure
        raise ProviderFailure(
            ERROR, f"Failed to fetch landing page: {landing_failure}"
        ) from landing_failure
    return _resolve_landing_metadata(
        normalized_query, landing_fetch, direct_doi, crossref
    )


def resolve_query(
    query: str | StructuredResolveRequest,
    *,
    transport: HttpTransport | None = None,
    env: Mapping[str, str] | None = None,
    context: RuntimeContext | None = None,
) -> ResolvedQuery:
    request = StructuredResolveRequest.from_value(query)
    normalized_query = request.lookup_query
    if not normalized_query:
        raise ProviderFailure(NOT_SUPPORTED, "Query must not be empty.")

    if arxiv := _resolve_arxiv(normalized_query):
        return arxiv

    active_transport = (
        transport
        or (context.transport if context is not None else None)
        or HttpTransport()
    )
    if env is None and context is not None:
        env = context.env
    active_env = build_runtime_env() if env is None else env
    crossref = CrossrefLookupClient(active_transport, active_env)

    if is_url(normalized_query):
        return _resolve_url(
            normalized_query, active_transport, active_env, crossref, context
        )
    if doi := extract_doi(normalized_query):
        return _resolve_doi(
            normalized_query,
            doi,
            crossref,
            context
            if context
            and active_transport is context.transport
            and active_env is context.env
            else None,
        )
    return _resolve_title(request, crossref, context)

"""Identity."""

from __future__ import annotations

from ...models.schema import (
    FetchEnvelope,
)
from ...publisher_identity import doi_matches_expected, normalize_doi
from ...utils import normalize_text
from .models import IdentityAcceptanceFacet, IdentityAcceptanceStatus
from .provenance import _normalized_codes


def _title_for(
    envelope: FetchEnvelope | None, explicit_title: str | None
) -> str | None:
    title = normalize_text(explicit_title)
    if title:
        return title
    if envelope is None:
        return None
    metadata = (
        envelope.article.metadata if envelope.article is not None else envelope.metadata
    )
    return normalize_text(metadata.title if metadata is not None else None) or None


def _identity_facet(
    envelope: FetchEnvelope | None,
    *,
    identity_status: IdentityAcceptanceStatus | None,
    failure_code: str | None,
    candidate_count: int,
    doi: str | None,
    expected_doi: str | None,
    title: str | None,
    canonical_landing_url: str | None,
    canonical_landing_verified: bool,
    canonical_landing_unique: bool,
) -> IdentityAcceptanceFacet:
    raw_doi = normalize_text(doi or (envelope.doi if envelope is not None else None))
    resolved_doi = normalize_doi(raw_doi) or raw_doi
    normalized_expected_doi = normalize_doi(expected_doi) or normalize_text(
        expected_doi
    )
    resolved_title = _title_for(envelope, title)
    resolved_landing_url = normalize_text(canonical_landing_url) or None
    has_verified_landing_identity = bool(
        resolved_landing_url and canonical_landing_verified and canonical_landing_unique
    )
    if identity_status is None:
        if failure_code == "ambiguous":
            status = IdentityAcceptanceStatus.AMBIGUOUS
        elif failure_code == "identity_mismatch" or (
            normalized_expected_doi
            and resolved_doi
            and not doi_matches_expected(normalized_expected_doi, resolved_doi)
        ):
            status = IdentityAcceptanceStatus.MISMATCH
        elif resolved_doi or has_verified_landing_identity:
            status = IdentityAcceptanceStatus.RESOLVED
        else:
            status = IdentityAcceptanceStatus.UNAVAILABLE
    else:
        status = identity_status
    identity_code: str | None = None
    if status == IdentityAcceptanceStatus.MISMATCH:
        identity_code = "identity_mismatch"
    elif status != IdentityAcceptanceStatus.RESOLVED:
        identity_code = failure_code or (
            "canonical_landing_identity_unverified"
            if resolved_title and not resolved_doi
            else None
        )
    return IdentityAcceptanceFacet(
        status=status,
        doi=resolved_doi or None,
        expected_doi=normalized_expected_doi or None,
        title=resolved_title,
        candidate_count=candidate_count,
        canonical_landing_url=resolved_landing_url,
        canonical_landing_verified=canonical_landing_verified,
        canonical_landing_unique=canonical_landing_unique,
        codes=_normalized_codes([identity_code]),
    )

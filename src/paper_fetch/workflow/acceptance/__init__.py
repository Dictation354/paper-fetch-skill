"""Pure, versioned acceptance evaluation for fetch results."""

from __future__ import annotations

from .evaluate import evaluate_fetch_acceptance
from .models import (
    FETCH_ACCEPTANCE_SCHEMA_VERSION,
    AcceptanceOutputKind,
    AssetAcceptanceFacet,
    AssetAcceptanceStatus,
    AssetAcceptanceSummary,
    ContentAcceptanceFacet,
    ContentAcceptanceStatus,
    FetchAcceptanceFacet,
    FetchAcceptanceReport,
    FetchAcceptanceStatus,
    IdentityAcceptanceFacet,
    IdentityAcceptanceStatus,
    OutputAcceptanceFacet,
    OutputAcceptanceStatus,
    OverallAcceptanceStatus,
    ProvenanceAcceptanceFacet,
    ProvenanceAcceptanceStatus,
    fetch_acceptance_json_schema,
    parse_fetch_acceptance_report,
)
from .models import (
    AcceptanceAssetProfile as AcceptanceAssetProfile,
)
from .models import (
    BodyAssetCounts as BodyAssetCounts,
)
from .models import (
    SupplementaryAcceptance as SupplementaryAcceptance,
)
from .provenance import _route_acceptance_satisfied as _route_acceptance_satisfied

__all__ = [
    "FETCH_ACCEPTANCE_SCHEMA_VERSION",
    "AcceptanceOutputKind",
    "AssetAcceptanceFacet",
    "AssetAcceptanceStatus",
    "AssetAcceptanceSummary",
    "ContentAcceptanceFacet",
    "ContentAcceptanceStatus",
    "FetchAcceptanceFacet",
    "FetchAcceptanceReport",
    "FetchAcceptanceStatus",
    "IdentityAcceptanceFacet",
    "IdentityAcceptanceStatus",
    "OutputAcceptanceFacet",
    "OutputAcceptanceStatus",
    "OverallAcceptanceStatus",
    "ProvenanceAcceptanceFacet",
    "ProvenanceAcceptanceStatus",
    "evaluate_fetch_acceptance",
    "fetch_acceptance_json_schema",
    "parse_fetch_acceptance_report",
]

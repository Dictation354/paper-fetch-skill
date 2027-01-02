from __future__ import annotations

import json
from dataclasses import replace

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

import paper_fetch.provider_catalog as provider_catalog_module
from paper_fetch.acquisition import AcquisitionProvenance
from paper_fetch.artifacts import ArtifactStore
from paper_fetch.delivery.receipts import receipt_from_record
from paper_fetch.manifest import build_manifest_record, parse_manifest_record
from paper_fetch.models.codec import article_from_payload, envelope_from_payload
from paper_fetch.models.schema import (
    Asset,
    AssetDiagnostic,
    AssetQualitySummary,
    SemanticLosses,
    SupplementaryResult,
)
from paper_fetch.reason_codes import METADATA_ONLY, NO_ACCESS, RATE_LIMITED
from paper_fetch.tracing import trace_event
from paper_fetch.workflow.acceptance import (
    FETCH_ACCEPTANCE_SCHEMA_VERSION,
    AssetAcceptanceStatus,
    AssetAcceptanceSummary,
    ContentAcceptanceStatus,
    FetchAcceptanceStatus,
    IdentityAcceptanceStatus,
    OutputAcceptanceStatus,
    OverallAcceptanceStatus,
    ProvenanceAcceptanceStatus,
    evaluate_fetch_acceptance,
    fetch_acceptance_json_schema,
    parse_fetch_acceptance_report,
)
from tests.support.wiley_page_assets import png_bytes
from tests.support.workflow_acceptance import _envelope, checked_export


def test_missing_freeze_evidence_cannot_report_complete():
    report = evaluate_fetch_acceptance(_envelope(), asset_profile="none")
    assert report.fetch.status == FetchAcceptanceStatus.OK
    assert report.overall == OverallAcceptanceStatus.DEGRADED
    assert "delivery_not_verified" in report.fidelity.delivery_issue_codes
    assert "delivery_not_verified" in report.fidelity.issue_codes


def test_complete_fulltext_has_separate_fetch_content_and_overall_statuses() -> None:
    report = checked_export(
        _envelope(),
        asset_profile="none",
        requested_outputs={"article", "markdown"},
    )

    assert report.schema_version == FETCH_ACCEPTANCE_SCHEMA_VERSION == 5
    assert report.overall == OverallAcceptanceStatus.COMPLETE
    assert report.fetch.status == FetchAcceptanceStatus.OK
    assert report.content.status == ContentAcceptanceStatus.FULLTEXT
    assert report.content.has_fulltext is True
    assert report.output.status == OutputAcceptanceStatus.COMPLETE
    assert report.provenance.status == ProvenanceAcceptanceStatus.COMPLETE


def test_catalog_acceptance_policy_mutation_changes_runtime_decision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_catalog = dict(provider_catalog_module.PROVIDER_CATALOG)
    elsevier = original_catalog["elsevier"]
    mutated_routes = tuple(
        replace(route, acceptance_policy="validated_pdf")
        if route.name == "xml_api"
        else route
        for route in elsevier.routes
    )
    monkeypatch.setattr(
        provider_catalog_module,
        "PROVIDER_CATALOG",
        {**original_catalog, "elsevier": replace(elsevier, routes=mutated_routes)},
    )

    report = evaluate_fetch_acceptance(_envelope(), asset_profile="none")

    assert report.provenance.status == ProvenanceAcceptanceStatus.PARTIAL
    assert report.overall == OverallAcceptanceStatus.DEGRADED


@pytest.mark.parametrize(
    ("provider", "route", "source"),
    [
        ("crossref", "metadata", "crossref_meta"),
        ("wiley", "browser_html", "wiley_browser"),
        ("elsevier", "xml_api", "elsevier_xml"),
        ("elsevier", "pdf_api", "elsevier_pdf"),
    ],
)
def test_route_acceptance_uses_catalog_evidence(provider, route, source):
    envelope = _envelope("metadata_only" if provider == "crossref" else "fulltext")
    envelope.source = envelope.article.source = source
    envelope.acquisition = envelope.article.acquisition = (
        provider_catalog_module.acquisition_for_provider_route(provider, route)
    )
    report = evaluate_fetch_acceptance(envelope, asset_profile="none")
    assert report.provenance.status == ProvenanceAcceptanceStatus.COMPLETE


def test_asset_facet_is_independent_of_source_acceptance() -> None:
    no_local = evaluate_fetch_acceptance(
        _envelope(),
        asset_profile="body",
        require_local_body_assets=True,
        asset_summary=AssetAcceptanceSummary(
            requested=True,
            profile="body",
            audited=True,
            expected=1,
            discovered=1,
            attempted=1,
            remote_link_count=1,
            remote_only_count=1,
        ),
    )
    not_applicable = evaluate_fetch_acceptance(
        _envelope(),
        asset_profile="body",
        asset_summary=AssetAcceptanceSummary(
            requested=True,
            profile="body",
            audited=True,
            expected=0,
        ),
    )
    assert no_local.asset.status != AssetAcceptanceStatus.COMPLETE
    assert not_applicable.asset.status == AssetAcceptanceStatus.NOT_APPLICABLE
    for report in (no_local, not_applicable):
        assert report.provenance.status == ProvenanceAcceptanceStatus.COMPLETE


@pytest.mark.parametrize(
    ("content_kind", "expected_status"),
    [
        ("abstract_only", ContentAcceptanceStatus.ABSTRACT_ONLY),
        ("metadata_only", ContentAcceptanceStatus.METADATA_ONLY),
    ],
)
def test_limited_content_can_still_have_fetch_ok(
    content_kind: str, expected_status: ContentAcceptanceStatus
) -> None:
    report = evaluate_fetch_acceptance(
        _envelope(content_kind),
        asset_profile="none",
        requested_outputs={"article"},
    )

    assert report.fetch.status == FetchAcceptanceStatus.OK
    assert report.content.status == expected_status
    assert report.overall == OverallAcceptanceStatus.LIMITED


@pytest.mark.parametrize("failure_code", ["ambiguous", NO_ACCESS])
def test_ambiguity_and_no_access_require_action(failure_code: str) -> None:
    report = evaluate_fetch_acceptance(
        None,
        asset_profile="none",
        failure_code=failure_code,
        candidate_count=2 if failure_code == "ambiguous" else 0,
    )

    assert report.overall == OverallAcceptanceStatus.ACTION_REQUIRED
    assert report.fetch.status == FetchAcceptanceStatus.ACTION_REQUIRED
    assert report.content.status == ContentAcceptanceStatus.UNAVAILABLE
    if failure_code == "ambiguous":
        assert report.identity.status == IdentityAcceptanceStatus.AMBIGUOUS


def test_unhandled_fetch_error_is_failed() -> None:
    report = evaluate_fetch_acceptance(
        None, asset_profile="none", failure_code="provider_error"
    )

    assert report.overall == OverallAcceptanceStatus.FAILED
    assert report.fetch.status == FetchAcceptanceStatus.FAILED
    assert report.provenance.failure_codes == ("provider_error",)


@pytest.mark.parametrize(
    ("profile", "operation"), [("none", "index"), ("all", "download")]
)
def test_supplementary_failure_before_discovery_preserves_the_request(
    profile, operation
):
    report = evaluate_fetch_acceptance(
        None,
        target="supplementary",
        asset_profile=profile,
        failure_code="provider_error",
    )
    assert report.target == "supplementary"
    assert report.overall == OverallAcceptanceStatus.FAILED
    assert report.fetch.code == "provider_error"
    assert report.asset.status == AssetAcceptanceStatus.UNAVAILABLE
    materials = report.asset.supplementary
    assert materials.operation == operation
    assert not materials.discovery_complete
    assert materials.discovery_status == "incomplete"


def test_requested_assets_are_unavailable_when_fetch_did_not_complete() -> None:
    report = evaluate_fetch_acceptance(
        None,
        asset_profile="body",
        failure_code=NO_ACCESS,
        doi="https://doi.org/10.1000/acceptance",
    )

    assert report.identity.status == IdentityAcceptanceStatus.RESOLVED
    assert report.fetch.status == FetchAcceptanceStatus.ACTION_REQUIRED
    assert report.asset.requested is True
    assert report.asset.status == AssetAcceptanceStatus.UNAVAILABLE
    assert report.provenance.failure_codes == (NO_ACCESS,)
    assert report.overall == OverallAcceptanceStatus.ACTION_REQUIRED


def test_expected_doi_is_normalized_and_mismatch_requires_action() -> None:
    matching = evaluate_fetch_acceptance(
        _envelope(),
        asset_profile="none",
        expected_doi="https://doi.org/10.1000/ACCEPTANCE",
    )
    mismatch = evaluate_fetch_acceptance(
        _envelope(),
        asset_profile="none",
        expected_doi="10.1000/different",
    )

    assert matching.identity.status == IdentityAcceptanceStatus.RESOLVED
    assert matching.identity.doi == "10.1000/acceptance"
    assert matching.identity.expected_doi == "10.1000/acceptance"
    assert mismatch.identity.status == IdentityAcceptanceStatus.MISMATCH
    assert mismatch.identity.codes == ("identity_mismatch",)
    assert mismatch.overall == OverallAcceptanceStatus.ACTION_REQUIRED


def test_doi_less_title_alone_does_not_resolve_identity() -> None:
    envelope = _envelope()
    envelope.doi = None
    assert envelope.article is not None
    envelope.article.doi = None

    report = evaluate_fetch_acceptance(envelope, asset_profile="none")

    assert report.identity.status == IdentityAcceptanceStatus.UNAVAILABLE
    assert report.identity.codes == ("canonical_landing_identity_unverified",)
    assert report.overall == OverallAcceptanceStatus.ACTION_REQUIRED


def test_doi_less_verified_unique_canonical_landing_resolves_identity() -> None:
    envelope = _envelope()
    envelope.doi = None
    assert envelope.article is not None
    envelope.article.doi = None

    report = evaluate_fetch_acceptance(
        envelope,
        asset_profile="none",
        canonical_landing_url="https://publisher.example/article/unique-id",
        canonical_landing_verified=True,
        canonical_landing_unique=True,
    )

    assert report.identity.status == IdentityAcceptanceStatus.RESOLVED
    assert report.identity.doi is None


def test_asset_profile_none_is_not_requested_and_tracks_remote_links() -> None:
    envelope = _envelope(
        assets=[
            Asset(
                kind="figure",
                heading="Figure 1",
                url="https://example.test/figure-1.png",
            )
        ],
        asset_failures=[
            {
                "kind": "figure",
                "reason": "must_not_count_for_unrequested_assets",
            }
        ],
    )

    report = checked_export(envelope, asset_profile="none")

    assert report.asset.requested is False
    assert report.asset.status == AssetAcceptanceStatus.NOT_REQUESTED
    assert report.asset.remote_link_count == 1
    assert report.asset.remote_only_count == 1
    assert report.asset.failed == 0
    assert report.asset.failure_codes == ()
    assert report.provenance.failure_codes == ()
    assert report.overall == OverallAcceptanceStatus.COMPLETE


def test_requested_asset_failure_degrades_assets_without_failing_text() -> None:
    envelope = _envelope(
        asset_failures=[
            {
                "kind": "figure",
                "reason": "cloudflare_challenge",
                "source_url": "https://example.test/figure-1.png",
            }
        ]
    )

    report = evaluate_fetch_acceptance(envelope, asset_profile="body")

    assert report.asset.requested is True
    assert report.asset.status == AssetAcceptanceStatus.FAILED
    assert report.asset.failure_codes == ("cloudflare_challenge",)
    assert report.content.status == ContentAcceptanceStatus.FULLTEXT
    assert report.overall == OverallAcceptanceStatus.DEGRADED


def test_requested_assets_with_no_discovery_are_unknown_not_complete() -> None:
    report = evaluate_fetch_acceptance(_envelope(), asset_profile="body")

    assert report.asset.requested is True
    assert report.asset.discovered == 0
    assert report.asset.status == AssetAcceptanceStatus.UNKNOWN
    assert report.overall == OverallAcceptanceStatus.DEGRADED


def test_audited_zero_expected_assets_are_not_applicable() -> None:
    envelope = _envelope()
    envelope.quality.asset_summary = AssetQualitySummary(
        audited=True,
        requested=True,
        profile="body",
        expected=0,
    )

    report = evaluate_fetch_acceptance(envelope, asset_profile="body")

    assert report.asset.status == AssetAcceptanceStatus.NOT_APPLICABLE
    assert report.asset.expected == 0


def test_asset_summary_extension_preserves_preview_placeholder_and_archive_facts() -> (
    None
):
    summary = AssetAcceptanceSummary(
        requested=True,
        profile="body",
        discovered=3,
        local=2,
        full_size=1,
        accepted_preview=1,
        placeholder_suspected=1,
        not_archived=1,
        remote_link_count=2,
        remote_only_count=1,
    )

    report = evaluate_fetch_acceptance(
        _envelope(), asset_profile="body", asset_summary=summary
    )

    assert report.asset.status == AssetAcceptanceStatus.DEGRADED
    assert report.asset.preview == 1
    assert report.asset.accepted_preview == 1
    assert report.asset.placeholder_suspected == 1
    assert report.asset.not_archived == 1
    assert set(report.provenance.warning_codes) >= {
        "asset_placeholder_suspected",
        "asset_remote_only",
    }
    assert "asset_fidelity_degraded" not in report.provenance.warning_codes


@pytest.mark.parametrize(
    ("losses", "field", "code"),
    [
        (
            SemanticLosses(table_layout_degraded_count=2),
            "table_layout_degraded_count",
            "table_layout_degraded",
        ),
        (
            SemanticLosses(table_semantic_loss_count=1),
            "table_semantic_loss_count",
            "table_semantic_loss",
        ),
    ],
)
def test_table_layout_and_semantic_loss_remain_separate(
    losses: SemanticLosses, field: str, code: str
) -> None:
    report = evaluate_fetch_acceptance(_envelope(losses=losses), asset_profile="none")

    assert getattr(report.content.semantic_losses, field) > 0
    other = (
        "table_semantic_loss_count"
        if field == "table_layout_degraded_count"
        else "table_layout_degraded_count"
    )
    assert getattr(report.content.semantic_losses, other) == 0
    assert code in report.provenance.warning_codes
    assert report.overall == OverallAcceptanceStatus.DEGRADED


def test_formula_fallback_and_missing_are_separate_structured_counts() -> None:
    report = evaluate_fetch_acceptance(
        _envelope(
            losses=SemanticLosses(
                formula_fallback_count=2,
                formula_missing_count=1,
            )
        ),
        asset_profile="none",
    )

    assert report.content.semantic_losses.formula_fallback_count == 2
    assert report.content.semantic_losses.formula_missing_count == 1
    assert set(report.provenance.warning_codes) >= {
        "formula_fallback",
        "formula_missing",
    }
    assert report.overall == OverallAcceptanceStatus.DEGRADED


def test_trace_fallback_is_classified_from_structured_event_not_message() -> None:
    report = evaluate_fetch_acceptance(
        _envelope(
            trace=[
                trace_event(
                    "fallback",
                    "metadata",
                    "ok",
                    code=METADATA_ONLY,
                    message="arbitrary human text",
                )
            ]
        ),
        asset_profile="none",
    )

    assert report.provenance.fallback_codes == (METADATA_ONLY,)
    assert report.overall == OverallAcceptanceStatus.DEGRADED


def test_asset_trace_failure_is_not_misclassified_as_fetch_fallback() -> None:
    report = evaluate_fetch_acceptance(
        _envelope(
            trace=[
                trace_event(
                    "download",
                    "figure",
                    "fail",
                    code="asset_download_failed",
                )
            ]
        ),
        asset_profile="body",
    )

    assert report.provenance.fallback_codes == ()
    assert report.provenance.failure_codes == ("asset_download_failed",)
    assert report.overall == OverallAcceptanceStatus.DEGRADED


def test_audited_body_assets_ignore_remote_only_unrequested_supplements() -> None:
    summary = AssetAcceptanceSummary(
        requested=True,
        profile="body",
        audited=True,
        discovered=1,
        remote_link_count=1,
        remote_only_count=1,
        issue_codes=(),
    )

    report = checked_export(
        _envelope(),
        asset_profile="body",
        asset_summary=summary,
    )

    assert report.asset.status == AssetAcceptanceStatus.COMPLETE
    assert report.asset.issue_codes == ()
    assert report.overall == OverallAcceptanceStatus.COMPLETE


def test_default_asset_acceptance_remains_compatible_with_audited_remote_only_rows() -> (
    None
):
    summary = AssetAcceptanceSummary(
        requested=True,
        profile="body",
        audited=True,
        discovered=1,
        attempted=1,
        not_archived=1,
        remote_link_count=1,
        remote_only_count=1,
        issue_codes=(),
    )

    report = checked_export(
        _envelope(),
        asset_profile="body",
        asset_summary=summary,
    )

    assert report.asset.status == AssetAcceptanceStatus.COMPLETE
    assert report.asset.require_local_body_assets is False
    assert report.asset.local_body_assets_satisfied is True
    assert report.fetch.status == FetchAcceptanceStatus.OK
    assert report.overall == OverallAcceptanceStatus.COMPLETE


def test_strict_local_assets_degrade_acceptance_without_failing_fulltext() -> None:
    summary = AssetAcceptanceSummary(
        requested=True,
        profile="body",
        audited=True,
        discovered=1,
        attempted=1,
        not_archived=1,
        remote_link_count=1,
        remote_only_count=1,
        issue_codes=(),
    )

    report = evaluate_fetch_acceptance(
        _envelope(),
        asset_profile="body",
        asset_summary=summary,
        require_local_body_assets=True,
    )

    assert report.asset.status == AssetAcceptanceStatus.DEGRADED
    assert report.asset.require_local_body_assets is True
    assert report.asset.local_body_assets_satisfied is False
    assert "local_body_assets_required" in report.asset.issue_codes
    assert report.fetch.status == FetchAcceptanceStatus.OK
    assert report.content.status == ContentAcceptanceStatus.FULLTEXT
    assert report.overall == OverallAcceptanceStatus.DEGRADED


def test_strict_full_size_implies_local_and_rejects_accepted_preview() -> None:
    summary = AssetAcceptanceSummary(
        requested=True,
        profile="body",
        audited=True,
        discovered=1,
        attempted=1,
        local=1,
        accepted_preview=1,
        issue_codes=(),
    )

    report = evaluate_fetch_acceptance(
        _envelope(),
        asset_profile="body",
        asset_summary=summary,
        require_full_size_body_assets=True,
    )

    assert report.asset.require_local_body_assets is True
    assert report.asset.require_full_size_body_assets is True
    assert report.asset.local_body_assets_satisfied is True
    assert report.asset.full_size_body_assets_satisfied is False
    assert "full_size_body_assets_required" in report.asset.issue_codes
    assert report.asset.status == AssetAcceptanceStatus.DEGRADED
    assert report.fetch.status == FetchAcceptanceStatus.OK


def test_strict_full_size_accepts_all_local_full_size_body_assets() -> None:
    summary = AssetAcceptanceSummary(
        requested=True,
        profile="all",
        audited=True,
        discovered=2,
        attempted=2,
        local=2,
        full_size=2,
        issue_codes=(),
    )

    report = checked_export(
        _envelope(),
        asset_profile="all",
        asset_summary=summary,
        require_full_size_body_assets=True,
    )

    assert report.asset.status == AssetAcceptanceStatus.COMPLETE
    assert report.asset.local_body_assets_satisfied is True
    assert report.asset.full_size_body_assets_satisfied is True
    assert report.overall == OverallAcceptanceStatus.COMPLETE


def test_strict_local_ignores_inline_semantics_without_binary_payloads() -> None:
    envelope = _envelope()
    envelope.quality.asset_summary = AssetQualitySummary(
        audited=True,
        requested=True,
        profile="body",
        discovered=3,
        attempted=3,
        local=1,
        full_size=1,
        diagnostics=[
            AssetDiagnostic(
                request_profile="body",
                kind="table",
                status="available",
            ),
            AssetDiagnostic(
                request_profile="body",
                kind="figure",
                status="available",
            ),
            AssetDiagnostic(
                request_profile="body",
                kind="figure",
                status="available",
                path="body_assets/figure.png",
                download_tier="full_size",
            ),
        ],
    )

    report = evaluate_fetch_acceptance(
        envelope,
        asset_profile="body",
        require_local_body_assets=True,
    )

    assert report.asset.local_body_assets_satisfied is True
    assert report.asset.status == AssetAcceptanceStatus.COMPLETE


def test_strict_local_keeps_body_remote_only_failure_in_file_denominator() -> None:
    envelope = _envelope()
    envelope.quality.asset_summary = AssetQualitySummary(
        audited=True,
        requested=True,
        profile="body",
        discovered=2,
        attempted=2,
        remote_link_count=1,
        remote_only_count=1,
        diagnostics=[
            AssetDiagnostic(
                request_profile="body",
                kind="table",
                status="available",
            ),
            AssetDiagnostic(
                request_profile="body",
                kind="figure",
                status="failed",
                failure_code="missing_path",
            ),
        ],
    )

    report = evaluate_fetch_acceptance(
        envelope,
        asset_profile="body",
        require_local_body_assets=True,
    )

    assert report.asset.local_body_assets_satisfied is False
    assert report.asset.status == AssetAcceptanceStatus.DEGRADED


def test_strict_asset_requirements_are_not_applicable_to_profile_none() -> None:
    report = checked_export(
        _envelope(),
        asset_profile="none",
        require_local_body_assets=True,
        require_full_size_body_assets=True,
    )

    assert report.asset.status == AssetAcceptanceStatus.NOT_REQUESTED
    assert report.asset.local_body_assets_satisfied is True
    assert report.asset.full_size_body_assets_satisfied is True
    assert report.fetch.status == FetchAcceptanceStatus.OK
    assert report.overall == OverallAcceptanceStatus.COMPLETE


def test_warning_message_text_is_never_used_as_a_classifier() -> None:
    report = checked_export(
        _envelope(
            warnings=[
                "HTML route was unavailable.",
                "PDF fallback succeeded.",
                "PDF artifact was saved.",
                "formula missing table failed no_access",
            ]
        ),
        asset_profile="none",
    )

    assert report.provenance.warning_codes == ()
    assert report.provenance.failure_codes == ()
    assert report.overall == OverallAcceptanceStatus.COMPLETE


def test_current_revision_cache_flag_is_provenance_not_degradation() -> None:
    report = checked_export(
        _envelope(flags=["cached_with_current_revision"]),
        asset_profile="none",
    )

    assert "cached_with_current_revision" not in report.provenance.warning_codes
    assert report.overall == OverallAcceptanceStatus.COMPLETE


def test_missing_requested_output_fails_acceptance() -> None:
    report = evaluate_fetch_acceptance(
        _envelope(include_markdown=False),
        asset_profile="none",
        requested_outputs={"markdown"},
    )

    assert report.output.status == OutputAcceptanceStatus.MISSING
    assert report.overall == OverallAcceptanceStatus.FAILED


def test_incomplete_provenance_is_reported_separately() -> None:
    report = evaluate_fetch_acceptance(
        _envelope(trace=[]),
        asset_profile="none",
    )

    assert report.provenance.status == ProvenanceAcceptanceStatus.PARTIAL
    assert report.overall == OverallAcceptanceStatus.DEGRADED


def test_missing_acquisition_is_partial_without_guessing_from_source() -> None:
    envelope = _envelope()
    envelope.acquisition = None
    assert envelope.article is not None
    envelope.article.acquisition = None

    report = evaluate_fetch_acceptance(envelope, asset_profile="none")

    assert report.provenance.source == "elsevier_xml"
    assert report.provenance.acquisition is None
    assert report.provenance.status == ProvenanceAcceptanceStatus.PARTIAL
    assert report.overall == OverallAcceptanceStatus.DEGRADED


def test_catalog_inconsistent_acquisition_is_partial() -> None:
    envelope = _envelope()
    inconsistent = AcquisitionProvenance(
        provider="elsevier",
        route="xml_api",
        representation="pdf",
        transport="api",
    )
    envelope.acquisition = inconsistent
    assert envelope.article is not None
    envelope.article.acquisition = inconsistent

    report = evaluate_fetch_acceptance(envelope, asset_profile="none")

    assert report.provenance.acquisition == inconsistent
    assert report.provenance.status == ProvenanceAcceptanceStatus.PARTIAL


def test_fallback_flag_must_match_structured_trace() -> None:
    events = [
        trace_event("resolve", "doi_selected", "ok"),
        trace_event(
            "fulltext",
            "elsevier_xml",
            "fail",
            provider="elsevier",
            route="xml_api",
        ),
        trace_event(
            "fulltext",
            "elsevier_pdf",
            "ok",
            provider="elsevier",
            route="pdf_api",
        ),
    ]
    envelope = _envelope(trace=events)
    mismatched = AcquisitionProvenance(
        provider="elsevier",
        route="pdf_api",
        representation="pdf",
        transport="api",
        fallback_used=False,
    )
    envelope.acquisition = mismatched
    assert envelope.article is not None
    envelope.article.acquisition = mismatched

    report = evaluate_fetch_acceptance(envelope, asset_profile="none")

    assert report.provenance.status == ProvenanceAcceptanceStatus.PARTIAL


def test_recovered_rate_limit_remains_structured_degradation() -> None:
    report = evaluate_fetch_acceptance(
        _envelope(
            trace=[
                trace_event("resolve", "doi_selected", "ok"),
                trace_event(
                    "fulltext",
                    "elsevier_api",
                    RATE_LIMITED,
                    code=RATE_LIMITED,
                    provider="elsevier",
                    route="api",
                    http_status=429,
                    retry_after_seconds=7,
                ),
                trace_event(
                    "fulltext",
                    "elsevier_pdf",
                    "ok",
                    provider="elsevier",
                    route="pdf",
                ),
            ]
        ),
        asset_profile="none",
    )

    assert report.fetch.status == FetchAcceptanceStatus.OK
    assert report.provenance.failure_codes == (RATE_LIMITED,)
    assert report.overall == OverallAcceptanceStatus.DEGRADED


def test_recovered_metadata_lookup_failure_does_not_degrade_fulltext() -> None:
    report = checked_export(
        _envelope(
            trace=[
                trace_event("resolve", "doi_selected", "ok"),
                trace_event(
                    "metadata",
                    "crossref",
                    "fail",
                    code="crossref_not_found",
                    provider="crossref",
                    route="api",
                ),
                trace_event(
                    "fulltext",
                    "arxiv_html",
                    "ok",
                    provider="arxiv",
                    route="html",
                ),
            ]
        ),
        asset_profile="none",
    )

    assert report.provenance.failure_codes == ()
    assert report.overall == OverallAcceptanceStatus.COMPLETE


def test_same_envelope_has_identical_acceptance_after_existing_payload_adapters() -> (
    None
):
    envelope = _envelope(
        losses=SemanticLosses(table_layout_degraded_count=1),
        include_metadata=True,
    )
    audited_assets = AssetQualitySummary(
        audited=True,
        requested=True,
        profile="body",
        discovered=2,
        local=1,
        full_size=1,
        failed=1,
        placeholder_suspected=1,
        failure_codes=["image_fetch_error"],
    )
    envelope.quality.asset_summary = audited_assets
    assert envelope.article is not None
    envelope.article.quality.asset_summary = audited_assets
    requested_outputs = {"article", "markdown", "metadata"}
    round_tripped = envelope_from_payload(envelope.to_dict())
    direct = evaluate_fetch_acceptance(
        envelope,
        asset_profile="body",
        requested_outputs=requested_outputs,
    )
    adapted = evaluate_fetch_acceptance(
        round_tripped,
        asset_profile="body",
        requested_outputs=requested_outputs,
    )

    assert round_tripped.quality.asset_summary == audited_assets
    assert direct.asset.status == AssetAcceptanceStatus.DEGRADED
    assert adapted == direct


def test_report_round_trip_schema_and_additive_v3_compatibility() -> None:
    report = evaluate_fetch_acceptance(_envelope(), asset_profile="none")
    payload = json.loads(report.to_json())
    schema = fetch_acceptance_json_schema()

    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(payload)
    assert payload["schema_version"] == 5
    assert "minimum_reader_schema_version" not in payload
    assert parse_fetch_acceptance_report(payload) == report

    payload["future_additive_field"] = {"accepted_by_v3_reader": True}
    assert parse_fetch_acceptance_report(payload) == report


@pytest.mark.parametrize("schema_version", [None, 1, 2, 3, 4])
def test_missing_or_incompatible_schema_version_is_rejected(
    schema_version: int | None,
) -> None:
    payload = evaluate_fetch_acceptance(_envelope(), asset_profile="none").to_dict()
    if schema_version is None:
        payload.pop("schema_version")
    else:
        payload["schema_version"] = schema_version

    with pytest.raises(ValidationError):
        parse_fetch_acceptance_report(payload)


def test_overall_enum_values_are_stable_contract() -> None:
    assert {item.value for item in OverallAcceptanceStatus} == {
        "complete",
        "degraded",
        "limited",
        "failed",
        "action_required",
    }


@pytest.mark.parametrize(
    ("doi", "expected_doi", "failure", "explicit", "expected"),
    [
        (None, "10.1000/expected", "not_supported", None, "unavailable"),
        ("10.1000/expected", "10.1000/expected", "not_supported", None, "resolved"),
        ("10.1000/other", "10.1000/expected", "not_supported", None, "mismatch"),
        (None, "10.1000/expected", "identity_mismatch", None, "mismatch"),
        (None, "10.1000/expected", "ambiguous", None, "ambiguous"),
        (
            "10.1000/other",
            "10.1000/expected",
            "not_supported",
            IdentityAcceptanceStatus.UNAVAILABLE,
            "unavailable",
        ),
    ],
)
def test_identity_failure_requires_evidence_of_mismatch(
    doi, expected_doi, failure, explicit, expected
):
    report = evaluate_fetch_acceptance(
        None,
        asset_profile="none",
        failure_code=failure,
        doi=doi,
        expected_doi=expected_doi,
        identity_status=explicit,
    )
    assert report.identity.status == expected


def _formula_article(root, source, state):
    from paper_fetch.providers.plos import PlosClient
    from tests.support._paper_fetch_support import FixtureHtmlTransport, http_response

    doi = "10.1371/journal.pone.0012345"
    url = f"https://journals.plos.org/plosone/article/file?id={doi}&type=manuscript"
    expression = {
        "native_image": "",
        "conversion_fallback": '<math alttext="publisher formula"/>',
        "unknown_image": "<tex-math/>",
    }[source]
    xml = f"""<article><front><article-meta><article-id pub-id-type="doi">{doi}</article-id>
    <title-group><article-title>Formula evidence</article-title></title-group>
    <abstract><p>A formula in a paragraph.</p></abstract></article-meta></front><body>
    <sec><title>Introduction</title><p>{"A complete observed result. " * 54}</p></sec>
    <sec><title>Results</title><p>Result <inline-formula>{expression}
    <inline-graphic href="info:doi/{doi}.e001"/></inline-formula> confirmed. Additional observations stayed consistent.</p></sec>
    </body></article>""".encode()
    client = PlosClient(
        FixtureHtmlTransport({url: http_response(url, xml, "application/xml")}), {}
    )
    raw = client.fetch_raw_fulltext(doi, {"doi": doi})
    (row,) = raw.content.extracted_assets
    transfers = []
    if state != "remote":
        path = root / "eq.png"
        if state != "absent":
            path.write_bytes(b"bad" if state == "placeholder" else png_bytes())
        transfers.append(
            dict(
                row,
                path=str(path),
                download_url=row["url"],
                source_url=row["url"],
                download_tier="preview" if state == "preview" else "full_size",
                preview_accepted=state == "preview",
            )
        )
    article = client.to_article_model({"doi": doi}, raw, downloaded_assets=transfers)
    article.acquisition = AcquisitionProvenance("plos", "xml", "xml", "http")
    article.trace = [
        trace_event("resolve", "doi_selected", "ok"),
        trace_event("fulltext", "plos", "ok", provider="plos", route="xml"),
    ]
    return raw.content, article


@pytest.mark.parametrize(
    "source", ["native_image", "conversion_fallback", "unknown_image"]
)
@pytest.mark.parametrize(
    "state", ["local", "preview", "absent", "placeholder", "remote"]
)
def test_formula_image_acceptance_round_trip(tmp_path, source, state, monkeypatch):
    from paper_fetch.delivery.receipts import save_reading_artifacts
    from paper_fetch.formula import convert
    from paper_fetch.models.schema import RenderOptions
    from paper_fetch.workflow.acceptance.delivery_fidelity import (
        DeliveryInput,
        check_delivery,
    )
    from paper_fetch.workflow.acceptance.fidelity import Checks
    from paper_fetch.workflow.rendering import build_fetch_envelope
    from tests.support.verification.source_audit import audit_source

    def unavailable(mathml, *, backend, display_mode):
        return convert.FormulaConversionResult(
            backend, "error", "", "", "unavailable", 0, display_mode
        )

    monkeypatch.setattr(convert, "convert_mathml_element_to_latex", unavailable)
    content, article = _formula_article(tmp_path, source, state)
    profile = "none" if state == "remote" else "body"
    store = ArtifactStore.from_download_dir(tmp_path)
    for _ in range(2):
        store.audit_article_assets(article, asset_profile=profile)
    restored = article_from_payload(article.to_dict())
    from paper_fetch.workflow.acceptance.source_audit import (
        audit_source as source_facts,
    )

    restored.source_evidence = source_facts(content, restored)
    issues = audit_source(content, restored)["checks"]["issues"]
    if source == "conversion_fallback":
        assert "formula_evidence_missing" in {i["code"] for i in issues}
    else:
        assert not issues
    (obj,) = restored.object_registry.objects.values()
    assert obj.formula_source == source
    assert obj.formula_local == (state in {"local", "preview"})
    accepted = source == "native_image" and obj.formula_local
    assert ("formula_fallback_present" not in restored.quality.flags) == accepted
    assert (restored.quality.confidence == "high") == accepted
    evidence = restored.quality.semantic_losses.formula_diagnostics
    assert [d["asset_id"] for d in evidence if "asset_id" in d] == [obj.object_id]
    if source == "conversion_fallback":
        assert any(
            not d["valid"] and d["validation_errors"] for d in evidence if "valid" in d
        )
    options = RenderOptions(asset_profile=profile, max_tokens="full_text")
    envelope = build_fetch_envelope(
        restored, modes={"article", "markdown"}, render=options
    )
    checks = Checks()
    dest = tmp_path / "run"
    save_reading_artifacts(
        dest,
        envelope=envelope,
        asset_profile=profile,
        output_dir=tmp_path,
        checks=checks,
    )
    artifacts = {p.name: p.read_bytes() for p in dest.glob("*") if p.is_file()}
    check_delivery(
        checks,
        request=DeliveryInput(envelope, options),
        artifacts=artifacts,
        root=tmp_path,
        destination=dest,
    )
    assert bool(checks.issues) == (state in {"absent", "placeholder"})
    for strict in [False, True]:
        record = build_manifest_record(
            tool_version="8.5.2",
            index=1,
            attempt=1,
            query=article.doi,
            request_parameters={},
            asset_profile=profile,
            delivery_checks=checks,
            envelope=envelope,
            require_full_size_body_assets=strict,
        )
        receipt = receipt_from_record(
            parse_manifest_record(record.model_dump(mode="json")),
            tmp_path / "manifest.json",
        )
        result = receipt["acceptance"]
        assert result["formula_fallback_count"] == 1
        assert result["formula_summary"] == dict(
            native_image=int(source == "native_image"),
            native_image_local=int(accepted),
            conversion_fallback=int(source == "conversion_fallback"),
            unknown_image=int(source == "unknown_image"),
        )
        assert ("formula_fallback" not in receipt["warning_codes"]) == accepted
        assert (result["overall"] == "complete") == (
            accepted and (not strict or state != "preview")
        )


def test_old_formula_loss_without_evidence_stays_degraded(tmp_path):
    envelope = _envelope(losses=SemanticLosses(formula_fallback_count=1))
    record = build_manifest_record(
        tool_version="8.5.2",
        index=1,
        attempt=1,
        query=envelope.doi,
        request_parameters={},
        asset_profile="none",
        envelope=envelope,
    )
    payload = record.model_dump(mode="json")
    payload["acceptance"]["content"].pop("formula_summary")
    receipt = receipt_from_record(
        parse_manifest_record(payload), tmp_path / "manifest.json"
    )
    assert "formula_summary" not in receipt["acceptance"]
    assert receipt["acceptance"]["overall"] == "degraded"


@pytest.mark.parametrize("content", ["abstract_only", "metadata_only", "fulltext"])
def test_receipt_reports_only_failed_routes_before_limited_results(tmp_path, content):
    trace = [
        trace_event(
            "metadata",
            "crossref",
            "fail",
            provider="crossref",
            http_status=404,
        ),
        trace_event(
            "fulltext",
            "ams_html",
            "fail",
            code="empty_html_attempts",
            message="private",
            provider="ams",
            route="browser_html",
        ),
        trace_event(
            "fulltext",
            "ams_pdf_transport",
            "fail",
            code="empty_pdf_attempts",
            provider="ams",
            route="browser_pdf",
        ),
        trace_event(
            "fulltext",
            "ams",
            "fail",
            provider="ams",
            http_status=404,
        ),
    ]
    envelope = _envelope(content, trace=trace)
    record = build_manifest_record(
        tool_version="8.5.2",
        index=1,
        attempt=1,
        query=envelope.doi,
        request_parameters={},
        asset_profile="none",
        envelope=envelope,
    )
    receipt = receipt_from_record(record, tmp_path / "manifest.json")
    if content == "fulltext":
        assert "failure_details" not in receipt
    else:
        assert receipt["failure_details"] == [
            dict(stage="metadata", provider="crossref", http_status=404),
            dict(
                stage="fulltext",
                provider="ams",
                route="browser_html",
                code="empty_html_attempts",
            ),
            dict(
                stage="fulltext",
                provider="ams",
                route="browser_pdf",
                code="empty_pdf_attempts",
            ),
        ]


@pytest.mark.parametrize(
    "body, satisfied",
    [({}, True), ({"discovered": 1, "local": 1, "full_size": 1}, True), (None, False)],
)
def test_strict_explicit_body_counts_and_legacy_summary(body, satisfied):
    data = dict(requested=True, discovered=2, local=1, full_size=1, not_archived=1)
    if body is not None:
        data["body_assets"] = body
    summary = AssetAcceptanceSummary.model_validate(data)
    for facts in (
        summary,
        AssetAcceptanceSummary.model_validate_json(summary.model_dump_json()),
    ):
        report = evaluate_fetch_acceptance(
            _envelope(),
            asset_profile="all",
            asset_summary=facts,
            require_full_size_body_assets=True,
        )
        assert report.asset.local_body_assets_satisfied is satisfied
        assert report.asset.full_size_body_assets_satisfied is satisfied
        assert report.asset.body_assets.discovered == (
            2 if body is None else body.get("discovered", 0)
        )


def test_strict_unreviewed_assets_use_file_diagnostics(tmp_path):
    path = tmp_path / "figure.png"
    envelope = _envelope(
        assets=[
            Asset(kind="figure", heading="Figure", path=str(path)),
            Asset(kind="table", heading="Inline"),
        ]
    )
    path.write_bytes(png_bytes())

    def review():
        return evaluate_fetch_acceptance(
            envelope, asset_profile="body", require_full_size_body_assets=True
        ).asset

    present = review()
    assert not present.audited
    assert present.body_assets.discovered == present.body_assets.local == 1
    assert present.body_assets.full_size == 0
    assert not present.full_size_body_assets_satisfied
    path.unlink()
    missing = review()
    assert missing.body_assets.local == 0
    assert missing.body_assets.failed == 1
    assert not missing.local_body_assets_satisfied


def test_strict_failure_for_known_asset_counts_once():
    url = "https://example.test/fig.png"
    envelope = _envelope(
        assets=[Asset(kind="figure", heading="Figure", url=url)],
        asset_failures=[{"kind": "figure", "source_url": url, "reason": "no_access"}],
    )
    report = evaluate_fetch_acceptance(
        envelope, asset_profile="body", require_local_body_assets=True
    )
    assert report.asset.body_assets.discovered == report.asset.body_assets.failed == 1
    assert not report.asset.local_body_assets_satisfied


@pytest.mark.parametrize("profile, calls", [("body", 0), ("all", 1)])
def test_acceptance_reuses_only_matching_audit(monkeypatch, profile, calls):
    from unittest.mock import Mock

    from paper_fetch.workflow.acceptance import assets

    envelope = _envelope()
    envelope.quality.asset_summary = AssetQualitySummary(
        audited=True, requested=True, profile="body", expected=0
    )
    audit = Mock(wraps=assets.build_asset_quality_summary)
    monkeypatch.setattr(assets, "build_asset_quality_summary", audit)
    result = evaluate_fetch_acceptance(envelope, asset_profile=profile)
    assert audit.call_count == calls
    assert result.asset.audited == (profile == "body")


def test_attached_files_are_checked_again_on_each_acceptance(tmp_path):
    from tests.support.supplementary import envelope as materials

    path = tmp_path / "data.csv"
    envelope = _envelope()
    envelope.supplementary = materials(
        [{"path": str(path), "downloaded_bytes": 3}]
    ).supplementary

    def local():
        return evaluate_fetch_acceptance(
            envelope, asset_profile="all"
        ).asset.supplementary.local

    path.write_bytes(b"abc")
    assert local() == 1
    path.write_bytes(b"a")
    assert local() == 0
    path.unlink()
    assert local() == 0
    path.mkdir()
    assert local() == 0


def test_pdf_receipt_keeps_html_launch_signal_and_success(tmp_path):
    event = trace_event(
        "chromium_launch",
        "pnas_html",
        "fail",
        provider="pnas",
        route="browser_html",
        code="browser_context_create_failed",
        error_category="SIGTRAP",
        message="--user-data-dir=private",
    )
    envelope = _envelope(
        trace=[
            event,
            trace_event(
                "fulltext", "pnas", "ok", route="pdf_fallback", provider="pnas"
            ),
        ]
    )
    envelope.acquisition = envelope.article.acquisition = AcquisitionProvenance(
        "pnas", "pdf_fallback", "pdf", "browser", True
    )
    envelope.source = envelope.article.source = "pnas"
    record = build_manifest_record(
        tool_version="9.0.2",
        index=1,
        attempt=1,
        query=envelope.doi,
        request_parameters={},
        asset_profile="none",
        envelope=envelope,
    )
    receipt = receipt_from_record(record, tmp_path / "manifest.json")
    assert receipt["target_satisfied"] and receipt["acceptance"]["has_fulltext"]
    assert receipt["failure_details"][0]["exit_signal"] == "SIGTRAP"
    assert receipt["failure_details"][0]["stage"] == "chromium_launch"
    assert "--user-data-dir" not in json.dumps(receipt)


@pytest.mark.parametrize("binding", ["ambiguous", "rejected"])
def test_wrong_object_cannot_meet_local_delivery_even_with_intact_file(
    tmp_path, binding
):
    path = tmp_path / "figure.png"
    path.write_bytes(png_bytes())
    envelope = _envelope()
    registry = envelope.article.object_registry
    row = dict(
        kind="figure",
        heading="Figure",
        anchor_key="#fig",
        url="https://example.test/figure.png",
    )
    registry.declare([row])
    transferred = dict(
        row,
        path=str(path),
        binding_status=binding,
        download_tier="full_size",
        download_url=row["url"],
    )
    registry.record_acquisition([transferred], "body")
    envelope.article.assets = [
        Asset(
            kind="figure",
            heading="Figure",
            url=row["url"],
            path=str(path),
            binding_status=binding,
            download_tier="full_size",
            object_id=row["object_id"],
            anchor_key=row["anchor_key"],
        )
    ]
    report = evaluate_fetch_acceptance(
        envelope, asset_profile="body", require_local_body_assets=True
    )
    assert report.asset.body_assets.local == 0
    assert report.asset.body_assets.failed == 1
    assert report.asset.media_files == 1
    assert not report.asset.local_body_assets_satisfied


def test_missing_supplementary_figure_is_not_a_suspect_download() -> None:
    env = _envelope()
    env.article.source = env.source = "springer_html"
    env.supplementary = SupplementaryResult(
        assets=[
            dict(kind="figure", anchor_key="f1", url="https://example.test/f1.png")
        ],
        discovery_complete=True,
        identity_verified=True,
        operation="download",
    )
    report = evaluate_fetch_acceptance(env, asset_profile="all")
    assert report.asset.supplementary.not_archived == 1
    assert report.asset.supplementary.placeholder_suspected == 0
    assert not report.supplementary_goal_satisfied("download")


def test_supplementary_image_bytes_require_matching_download_evidence(tmp_path) -> None:
    env = _envelope()
    env.article.source = env.source = "springer_html"
    path = tmp_path / "extra.png"
    path.write_bytes(png_bytes())
    url = "https://example.test/extra.png"
    asset = dict(
        kind="supplementary",
        original_url=url,
        download_url=url,
        source_url="https://example.test/header.png",
        path=str(path),
    )
    registry = env.article.object_registry
    source = dict(
        kind="supplementary",
        anchor_key="#supp",
        section="supplementary",
        url=url,
        binding_status="bound",
    )
    registry.declare([source])
    asset.update(source)
    registry.record_acquisition([asset], "all")
    env.supplementary = SupplementaryResult(
        assets=[asset],
        discovery_complete=True,
        identity_verified=True,
        operation="download",
    )
    report = evaluate_fetch_acceptance(env, asset_profile="all")
    assert report.asset.supplementary.placeholder_suspected == 1
    assert not report.supplementary_goal_satisfied("download")
    asset["source_url"] = url
    registry.record_acquisition([asset], "all")
    assert evaluate_fetch_acceptance(
        env, asset_profile="all"
    ).supplementary_goal_satisfied("download")


@pytest.mark.parametrize(
    "route,other", [("browser_html", "rest_html"), ("rest_html", "browser_html")]
)
def test_ieee_source_must_match_exact_acquisition_route(route, other):
    from paper_fetch.acquisition import AcquisitionProvenance
    from paper_fetch.workflow.acceptance.fidelity import Checks, assess_fidelity
    from tests.support.workflow_acceptance import _envelope

    envelope = _envelope()
    envelope.article.acquisition = envelope.acquisition = AcquisitionProvenance(
        "ieee", route, "html", "browser" if route == "browser_html" else "http"
    )
    evidence = envelope.article.source_evidence
    evidence.update(provider="ieee", route=route, representation="html")

    def assess():
        return assess_fidelity(
            envelope,
            target="paper",
            delivery_checks=Checks(delivery_verified=True),
            snapshot_status="not_requested",
        )

    assert assess().status == "passed"
    evidence["route"] = other
    assert assess().source_issue_codes == ("fidelity_evidence_incompatible",)

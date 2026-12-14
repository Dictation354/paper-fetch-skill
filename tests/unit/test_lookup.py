"""Batch lookup scans each distinct output directory once."""

from pathlib import Path

from paper_fetch.delivery.lookup import lookup_receipts


def test_batch_scans_each_input_directory_once(tmp_path, monkeypatch):
    original_glob = Path.glob
    scans = []

    def glob(path, pattern, **kwargs):
        scans.append((path, pattern))
        return original_glob(path, pattern, **kwargs)

    monkeypatch.setattr(Path, "glob", glob)
    dois = ["10.1000/example", "10.1000/second", "10.1000/example"]
    assert lookup_receipts(dois, [tmp_path, tmp_path]) == {}
    assert scans == [(tmp_path / ".paper-fetch-results", "*/*/manifest.json")]


def test_verified_receipt_distinguishes_missing_and_failed_supplements(tmp_path):
    from paper_fetch.delivery.lookup import _verified_receipt
    from paper_fetch.delivery.receipts import receipt_from_record
    from paper_fetch.manifest import build_manifest_record
    from paper_fetch.workflow.acceptance.models import (
        AssetAcceptanceSummary,
        SupplementaryAcceptance,
    )
    from tests.support.workflow_acceptance import _envelope

    path = tmp_path / "manifest.json"
    for failed in (None, 1, 0):
        supplementary = (
            None
            if failed is None
            else SupplementaryAcceptance(
                operation="download",
                discovery_status="complete",
                discovery_complete=True,
                identity_verified=True,
                discovered=1,
                local=1 - failed,
                failed=failed,
                not_archived=0,
            )
        )
        record = build_manifest_record(
            tool_version="8.5.2",
            index=1,
            attempt=1,
            query="10.1000/acceptance",
            request_parameters={},
            asset_profile="all",
            envelope=_envelope(),
            asset_summary=AssetAcceptanceSummary(
                requested=True, profile="all", audited=True, supplementary=supplementary
            ),
        )
        receipt = _verified_receipt(record, path)
        assert receipt["target_satisfied"] is (failed == 0)
        if failed is None:
            assert receipt.pop("lookup") == {
                "fulltext_verified": True,
                "target_reason": "supplementary_evidence_missing",
            }
        elif failed:
            assert receipt.pop("lookup") == {"fulltext_verified": True}
        assert receipt == receipt_from_record(record, path)

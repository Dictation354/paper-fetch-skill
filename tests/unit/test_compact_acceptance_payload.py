from paper_fetch.delivery.acceptance_payloads import compact_acceptance_payload
from paper_fetch.workflow.acceptance import evaluate_fetch_acceptance
from tests.support.workflow_acceptance import _envelope


def test_compact_acceptance_payload_projects_unrequested_asset_summary() -> None:
    unrequested = evaluate_fetch_acceptance(_envelope(), asset_profile="none")
    assert compact_acceptance_payload(unrequested)["asset_summary"] == {
        "requested": False,
        "profile": "none",
    }

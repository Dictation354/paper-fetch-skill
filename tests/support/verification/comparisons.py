"""Observe the actual assembly and final bytes without changing the CLI report."""

from dataclasses import dataclass, field

import pytest

from paper_fetch.delivery import manifest_io
from paper_fetch.workflow.acceptance import source_audit

from .delivery_fidelity import check_delivery
from .fidelity import Checks
from .source_audit import audit_source


@dataclass
class Comparison:
    source: dict = field(default_factory=dict)
    delivery: Checks = field(default_factory=Checks)

    def codes(self, category):
        return {
            row["code"]
            for row in self.source["checks"]["issues"]
            if row["gate"] == category
        }


@pytest.fixture
def comparison(monkeypatch):
    """Run independent content comparisons in tests, including deliberately corrupted copies."""
    captured = Comparison()
    collect = source_audit.audit_source
    verify = manifest_io.check_delivery

    def inspect_source(*args, **kwargs):
        evidence = collect(*args, **kwargs)
        captured.source = audit_source(*args, **kwargs)
        return evidence

    def inspect_delivery(checks, *, snapshot_status, **kwargs):
        verify(checks, snapshot_status=snapshot_status, **kwargs)
        captured.delivery = Checks()
        check_delivery(captured.delivery, **kwargs)

    monkeypatch.setattr(source_audit, "audit_source", inspect_source)
    monkeypatch.setattr(manifest_io, "check_delivery", inspect_delivery)
    return captured

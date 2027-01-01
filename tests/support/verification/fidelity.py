"""Independent source and delivery checks. A later pass can only add evidence."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from paper_fetch.extraction.source_ledger import DocumentSources
    from paper_fetch.formula.validation import TexResponses
    from paper_fetch.models.schema import FetchEnvelope

    from .fidelity_templates import Template

from pydantic import BaseModel, ConfigDict, Field, model_validator

GATES = ("G1", "G2", "G3", "G4", "G5", "G6")
# Historical comparisons use the F01–F18 categories, including for shared operations.
_CATEGORY = dict(
    zip(
        ("source", "content", "objects", "relations", "delivery", "projection"),
        GATES,
        strict=True,
    )
)
RULE_VERSION = "1"
Scope = Literal["fulltext", "supplementary", "not_applicable"]
GateStatus = Literal["passed", "degraded", "failed_to_run", "not_applicable"]
Depth = Literal["passed", "degraded", "failed_to_run", "not_enabled", "not_applicable"]
SnapshotStatus = Literal["not_requested", "replayable", "partial", "unavailable"]


def source_evidence(envelope: FetchEnvelope) -> dict[str, Any]:
    if envelope.article is not None:
        return envelope.article.source_evidence or {}
    if envelope.supplementary is not None:
        return envelope.supplementary.source_evidence or {}
    return envelope.diagnostics.get("source_evidence") or {}


def _source_digest(digests: Mapping[str, str]) -> str:
    return hashlib.sha256(json.dumps(digests, sort_keys=True).encode()).hexdigest()


def pack_evidence(
    checks: Checks,
    *,
    sources: DocumentSources,
    provider: str,
    required: Iterable[Template] = (),
    templates: tuple[TemplateCheck, ...] = (),
) -> dict[str, Any]:
    from paper_fetch.models.schema import EXTRACTION_REVISION

    digests = {key: resource.sha256 for key, resource in sources.resources.items()}
    primary = sources.resources.get("primary")
    return {
        "source_digest": _source_digest(digests),
        "resource_digests": digests,
        # Signatures observed on the unselected inputs, before running the checks.
        "required_templates": [
            [item.resource_id, item.name, item.version] for item in required
        ],
        "provider": provider,
        "route": sources.route,
        "representation": primary.kind if primary else None,
        "revision": EXTRACTION_REVISION,
        "templates": [t.model_dump(mode="json") for t in templates],
        "checks": checks.summary(),
    }


@dataclass(frozen=True, slots=True)
class Issue:
    gate: str
    code: str
    source: str = ""
    target: str = ""


@dataclass
class Checks:
    """Count actual comparisons, never infer success from an empty issue list."""

    publication: Any = field(default=None, repr=False)
    issues: list[Issue] = field(default_factory=list)
    checked: Counter[str] = field(default_factory=Counter)
    missing: Counter[str] = field(default_factory=Counter)
    formula_diagnostics: list[dict[str, Any]] = field(default_factory=list)
    tex_validations: TexResponses | None = field(default=None, repr=False)
    recovered_math: dict[int, Any] = field(default_factory=dict, repr=False)

    def check(
        self, gate: str, condition: bool, code: str, source: str = "", target: str = ""
    ) -> None:
        gate = _CATEGORY.get(gate, gate)
        if condition:
            self.checked[gate] += 1
        else:
            self.issue(gate, code, source, target)

    def issue(self, gate: str, code: str, source: str = "", target: str = "") -> None:
        gate = _CATEGORY.get(gate, gate)
        self.checked[gate] += 1
        self.issues.append(Issue(gate, code, source, target))

    def fail(self, gate: str, code: str, source: str = "", target: str = "") -> None:
        self.missing[gate] += 1
        self.issues.append(Issue(gate, code, source, target))

    def codes(self, gate: str) -> tuple[str, ...]:
        return tuple(sorted({i.code for i in self.issues if i.gate == gate}))

    def summary(self) -> dict[str, Any]:
        return {
            "checked": dict(self.checked),
            "missing": dict(self.missing),
            "issues": [asdict(i) for i in self.issues],
        }

    @classmethod
    def from_summary(cls, summary: Mapping[str, Any]) -> Checks:
        issues = [Issue(**row) for row in summary["issues"]]
        if any(item.gate not in GATES for item in issues):
            raise ValueError("Unknown fidelity issue")
        return cls(
            checked=Counter(summary["checked"]),
            missing=Counter(summary["missing"]),
            issues=issues,
        )

    def append_to(self, evidence: dict[str, Any]) -> None:
        original = self.from_summary(evidence["checks"])
        original.extend(self)
        evidence["checks"] = original.summary()

    def extend(self, other: Checks) -> None:
        self.checked.update(other.checked)
        self.missing.update(other.missing)
        self.issues.extend(other.issues)


class _Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Gate(_Evidence):
    scope: Scope
    status: GateStatus
    expected: int = Field(ge=0)
    checked: int = Field(ge=0)
    issue_codes: tuple[str, ...]
    reason: str | None = None

    @model_validator(mode="after")
    def consistent(self) -> Gate:
        if self.status == "not_applicable":
            if not self.reason or self.expected or self.checked or self.issue_codes:
                raise ValueError("Inapplicable checks need an exclusion reason")
        elif self.checked > self.expected or self.expected == 0:
            raise ValueError("Missing fidelity comparisons")
        elif (self.status == "failed_to_run") != (self.checked < self.expected):
            raise ValueError("Incomplete fidelity checks")
        elif (self.status == "passed") == bool(self.issue_codes):
            raise ValueError("Contradictory fidelity issues")
        return self


class TemplateCheck(_Evidence):
    provider: str = Field(min_length=1)
    route: str = Field(min_length=1)
    template: str = Field(min_length=1)
    resource_id: str = Field(min_length=1)
    rule_version: str | None
    status: Literal["passed", "degraded", "failed_to_run", "not_enabled"]
    issue_codes: tuple[str, ...]

    @model_validator(mode="after")
    def consistent(self) -> TemplateCheck:
        if (self.status == "not_enabled") == bool(self.rule_version):
            raise ValueError("Inconsistent template version")
        if (self.status == "passed") == bool(self.issue_codes):
            raise ValueError("Inconsistent template issues")
        return self


def _depth(templates: tuple[TemplateCheck, ...]) -> Depth:
    if not templates:
        return "not_applicable"
    states = {t.status for t in templates}
    if "failed_to_run" in states:
        return "failed_to_run"
    if "degraded" in states:
        return "degraded"
    return "not_enabled" if "not_enabled" in states else "passed"


class DeepScope(_Evidence):
    status: Depth
    templates: tuple[TemplateCheck, ...]

    @model_validator(mode="after")
    def consistent(self) -> DeepScope:
        keys = {
            (t.resource_id, t.provider, t.route, t.template) for t in self.templates
        }
        if self.status != _depth(self.templates) or len(keys) != len(self.templates):
            raise ValueError("Inconsistent template coverage")
        return self


def _applicable(scope: Scope, name: str) -> bool:
    return scope == "fulltext" or (
        scope == "supplementary" and name not in ("G2", "G4")
    )


def _summary(
    gates: Mapping[str, Gate], deep: DeepScope
) -> tuple[str, str, str, tuple[str, ...]]:
    if set(gates) != set(GATES) or len({g.scope for g in gates.values()}) != 1:
        raise ValueError("Expected all six gates for the same request scope")
    scope = gates["G1"].scope
    for name, gate in gates.items():
        if (gate.status != "not_applicable") != _applicable(scope, name):
            raise ValueError("Incorrect gate applicability")
    if (scope == "fulltext") != bool(deep.templates):
        raise ValueError("Incorrect template applicability")
    if scope == "not_applicable":
        return ("not_applicable", "not_applicable", "not_applicable", ())
    states = {g.status for g in gates.values()}
    overall = next(s for s in ("failed_to_run", "degraded", "passed") if s in states)
    issues = tuple(
        sorted(
            {code for x in (*gates.values(), *deep.templates) for code in x.issue_codes}
        )
    )
    complete = overall == "passed" and deep.status in ("passed", "not_applicable")
    enabled = sum(t.status != "not_enabled" for t in deep.templates)
    if "failed_to_run" in (overall, deep.status):
        coverage = "partial"
    elif not enabled:
        coverage = "global_only"
    elif enabled < len(deep.templates):
        coverage = "partial"
    else:
        coverage = "deep"
    return ("passed" if complete else "degraded", coverage, overall, issues)


class Fidelity(_Evidence):
    status: Literal["passed", "degraded", "not_applicable"]
    coverage_level: Literal["deep", "partial", "global_only", "not_applicable"]
    global_gate: GateStatus
    gates: dict[str, Gate] = Field(
        json_schema_extra={"required": list(GATES), "maxProperties": len(GATES)}
    )
    deep_scope: DeepScope
    issue_codes: tuple[str, ...]
    snapshot_status: SnapshotStatus

    @model_validator(mode="after")
    def consistent(self) -> Fidelity:
        if _summary(self.gates, self.deep_scope) != (
            self.status,
            self.coverage_level,
            self.global_gate,
            self.issue_codes,
        ):
            raise ValueError("Contradictory fidelity summary")
        if self.status != "not_applicable" and (
            (self.snapshot_status in ("partial", "unavailable"))
            != ("requested_snapshot_unavailable" in self.gates["G6"].issue_codes)
        ):
            raise ValueError("Snapshot evidence does not match G6")
        return self


def summarize(
    checks: Checks,
    *,
    scope: Scope,
    templates: Iterable[TemplateCheck] = (),
    snapshot_status: SnapshotStatus = "not_requested",
) -> Fidelity:
    if set(checks.checked.keys() | checks.missing.keys()) - set(GATES):
        raise ValueError("Unknown fidelity gate")
    gates = {}
    for name in GATES:
        if not _applicable(scope, name):
            gates[name] = Gate(
                scope=scope,
                status="not_applicable",
                expected=0,
                checked=0,
                issue_codes=(),
                reason="no_structured_fulltext"
                if scope == "not_applicable"
                else "attachments_only",
            )
            continue
        n, missing = checks.checked[name], checks.missing[name]
        codes = set(checks.codes(name))
        if not (n or missing):
            missing = 1
            codes.add("gate_not_run")
        if name == "G6" and snapshot_status in ("partial", "unavailable"):
            codes.add("requested_snapshot_unavailable")
        gates[name] = Gate(
            scope=scope,
            status="failed_to_run" if missing else "degraded" if codes else "passed",
            expected=n + missing,
            checked=n,
            issue_codes=tuple(sorted(codes)),
        )
    rules = tuple(templates)
    if scope == "fulltext" and not rules:
        rules = (
            TemplateCheck(
                provider="unknown",
                route="unknown",
                template="unknown",
                resource_id="primary",
                rule_version=RULE_VERSION,
                status="failed_to_run",
                issue_codes=("deep_scope_missing",),
            ),
        )
    deep = DeepScope(status=_depth(rules), templates=rules)
    status, coverage, overall, all_codes = _summary(gates, deep)
    return Fidelity.model_validate(
        dict(
            status=status,
            coverage_level=coverage,
            global_gate=overall,
            issue_codes=all_codes,
            gates=gates,
            deep_scope=deep,
            snapshot_status=snapshot_status,
        )
    )

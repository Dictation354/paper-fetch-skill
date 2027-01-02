"""Independent source and delivery checks. A later pass can only add evidence."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from paper_fetch.formula.validation import TexResponses

# Historical replay locations use the F01–F18 categories.
_CATEGORY = {
    "source": "G1",
    "content": "G2",
    "objects": "G3",
    "relations": "G4",
    "delivery": "G5",
    "projection": "G6",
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

    def extend(self, other: Checks) -> None:
        self.checked.update(other.checked)
        self.missing.update(other.missing)
        self.issues.extend(other.issues)

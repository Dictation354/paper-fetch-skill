"""Compare source instances with independently addressed model components.

These observations contain original values for the duration of a comparison.
Diagnostics retain only resource paths, field names and target coordinates.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html import unescape
from urllib.parse import unquote

from paper_fetch.extraction.source_ledger import SourceRef

from .fidelity import Checks


@dataclass(frozen=True, slots=True)
class Fact:
    source: SourceRef
    value: str = field(repr=False)
    owner: str = ""
    relations: tuple[str, ...] = field(default=(), repr=False)

    @property
    def location(self) -> str:
        ref = self.source
        return f"{ref.resource_id}{ref.node_path}:{ref.role}[{ref.ordinal}]"


@dataclass(frozen=True, slots=True)
class ExpectedObject:
    source: SourceRef
    kind: str
    anchor: str
    roles: tuple[str, ...]
    parts: tuple[str, ...] = ()
    parent: str = ""
    # Source-only alternate entry points for this same object.
    aliases: tuple[str, ...] = ()
    part_sources: tuple[SourceRef, ...] = ()
    origins: tuple[SourceRef, ...] = ()


def visible_key(value: str | None, *, literal_entities: bool = False) -> str:
    visible = re.sub(r"</?(?:sub|sup|i|b|em|strong)>", "", value or "", flags=re.I)
    visible = re.sub(r"(?<!\\)(\*{1,2})(\S.*?)(?<!\\)\1", r"\2", visible)
    visible = re.sub(r"\\([\\`*_{}\[\]$])", r"\1", visible)
    if literal_entities:
        visible = re.sub(r"\\([<>])", r"\1", visible)
    else:
        visible = unescape(visible)
    return " ".join(visible.split()).casefold()


def check_identifier(
    checks: Checks,
    expected: Fact,
    *,
    canonical: str | None,
    destination: str | None,
    visible: str | None,
    target: str,
    visible_required: bool = False,
) -> None:
    """A button can carry a DOI without spelling it out. Its target still matters."""
    from urllib.parse import urlsplit

    def identifier(value: str) -> str:
        parsed = urlsplit(value)
        if parsed.hostname in {"doi.org", "dx.doi.org"}:
            value = parsed.path.removeprefix("/")
            if urlsplit(value).hostname in {"doi.org", "dx.doi.org"}:
                value = urlsplit(value).path.removeprefix("/")
            value = value.removeprefix("doi:")
        return re.sub(
            r"^doi:\s*", "", unquote(unescape(value)).strip(), flags=re.I
        ).casefold()

    original = identifier(expected.value)
    checks.check(
        "G4",
        # The model already stores the decoded DOI, not resolver or HTML syntax.
        bool(canonical) and (canonical or "").casefold() == "".join(original.split()),
        "reference_target_mismatch",
        expected.location,
        target,
    )
    for is_text, value in ((False, destination), (True, visible)):
        if is_text and value is None and not visible_required:
            continue
        if not value:
            checks.issue("G2", "inline_semantics_lost", expected.location, target)
            if not is_text:
                checks.issue(
                    "G4", "reference_target_mismatch", expected.location, target
                )
            continue
        wrapped = not is_text and value.startswith("<") and value.endswith(">")
        raw = value[1:-1] if wrapped else value
        matched = identifier(raw) == original
        if not is_text:
            checks.check(
                "G4", matched, "reference_target_mismatch", expected.location, target
            )
        if is_text:
            matched &= ("&lt;" in value) == ("&gt;" in value)
        elif not wrapped:
            depth = 0
            for symbol in raw:
                depth += (symbol == "(") - (symbol == ")")
                if depth < 0 or symbol in "<>" or symbol.isspace():
                    matched = False
                    break
            matched &= depth == 0
        checks.check("G2", matched, "inline_semantics_lost", expected.location, target)

"""Article-local contributor links. Only explicit source references create edges."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AuthorRecord:
    author_id: str
    display_name: str
    source_order: int
    identifiers: list[str] = field(default_factory=list)
    affiliation_ids: list[str] = field(default_factory=list)
    note_ids: list[str] = field(default_factory=list)
    contribution_ids: list[str] = field(default_factory=list)
    source_selector: str | None = None
    corresponding: bool | None = None
    equal_contribution: bool | None = None


@dataclass
class AffiliationRecord:
    affiliation_id: str
    source_label: str | None
    text: str
    source_selector: str | None


@dataclass
class AuthorNoteRecord:
    record_id: str
    role: str
    author_ids: list[str]
    source_text: str
    links: list[str]
    source_selector: str | None


@dataclass
class ContributionRecord(AuthorNoteRecord):
    pass


@dataclass
class FundingRecord:
    funding_id: str
    agency: str | None
    award_numbers: list[str]
    recipient_ids: list[str]
    source_text: str
    source_selector: str | None


def attribution_fields(data) -> dict[str, Any]:
    return {
        key: [cls(**row) if isinstance(row, dict) else row for row in data.get(key, [])]
        for key, cls in (
            ("author_records", AuthorRecord),
            ("affiliations", AffiliationRecord),
            ("author_notes", AuthorNoteRecord),
            ("contributions", ContributionRecord),
            ("funding", FundingRecord),
        )
    }

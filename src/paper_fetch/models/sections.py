"""Section selection and plain-text section parsing."""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from typing import Any

from ..markdown.math import protect_markdown_math, restore_markdown_math
from ..section_vocab import SIGNIFICANCE_ABSTRACT_HEADINGS
from ..utils import normalize_text
from .markdown import (
    INLINE_MARKDOWN_ABSTRACT_PREFIX_PATTERN,
    normalize_abstract_text,
    normalize_authors,
    normalize_markdown_text,
    strip_markdown_images,
)
from .schema import Section

BODY_SECTION_EXCLUDED_KINDS = frozenset(
    {
        "abstract",
        "references",
        "supplementary",
        "diagnostics",
        "data_availability",
        "code_availability",
    }
)


RETAINED_NON_BODY_SECTION_KINDS = frozenset({"data_availability", "code_availability"})


SECTION_PRIORITY = {
    "significance": -1,
    "significance statement": -1,
    "abstract": 0,
    "introduction": 1,
    "background": 1,
    "methods": 2,
    "materials and methods": 2,
    "methodology": 2,
    "results": 3,
    "findings": 3,
    "discussion": 4,
    "conclusion": 5,
    "conclusions": 5,
    "abbreviations": 6,
    "data availability": 6,
    "data availability statement": 6,
    "data, materials, and software availability": 6,
    "data, code, and materials availability": 6,
    "availability of data and materials": 6,
    "code availability": 6,
    "code availability statement": 6,
    "software availability": 6,
    "software availability statement": 6,
    "references": 6,
}


LEADING_ABSTRACT_CONTEXT_HEADINGS = SIGNIFICANCE_ABSTRACT_HEADINGS


def source_region(kind: str) -> str:
    if kind in RETAINED_NON_BODY_SECTION_KINDS:
        return "availability"
    if kind in {"title", "front_matter"}:
        return "front_matter"
    if kind in {
        "abstract",
        "lead",
        "appendix",
        "floating_box",
        "footnotes",
        "supplementary",
        "references",
        "diagnostics",
        "back_matter",
    }:
        return kind
    return "body"


def bind_section_scopes(sections: Sequence[Section]) -> None:
    """Finalize provider identities. Only consecutive source headings share a stack."""
    stack: list[Section] = []
    used = {s.section_id for s in sections if s.section_id}
    bound: dict[str, Section] = {}
    next_id = 1
    for order, section in enumerate(sections):
        section.source_order = order
        if not section.section_id:
            while f"s{next_id}" in used:
                next_id += 1
            section.section_id = f"s{next_id}"
            next_id += 1
        section.source_scope_id = section.source_scope_id or section.section_id
        section.region = section.region or source_region(section.kind)
        if section.continuation_of and (first := bound.get(section.continuation_of)):
            # A flat heading may have acquired a parent while the earlier
            # section was bound. Its continuation shares that same parent.
            section.parent_id = first.parent_id
        bound[section.section_id] = section
        level = section.source_heading_level
        if not level or not section.heading or section.continuation_of:
            stack.clear()
            continue
        if stack and (
            stack[-1].source_scope_id != section.source_scope_id
            or stack[-1].region != section.region
        ):
            stack.clear()
        while stack and (stack[-1].source_heading_level or 0) >= level:
            stack.pop()
        if stack and section.parent_id in {None, stack[-1].parent_id}:
            section.parent_id = stack[-1].section_id
        stack.append(section)


def section_kind_for_heading(heading: str) -> str:
    normalized = normalize_text(heading).lower()
    if not normalized:
        return "body"
    if normalized in {"notes", "authors’ roles", "authors' roles"}:
        return "body"
    if normalized in {"references", "bibliography"}:
        return "references"
    normalized = re.sub(r"^appendix [a-z0-9]+[.:]?\s+(?=supplement)", "", normalized)
    if normalized.startswith("extended data") or normalized in {
        "supplementary files",
        "supplementary data",
        "electronic supplementary material",
        "supplemental material",
        "supplemental materials",
        "supplemental data",
        "supplementary materials",
        "supplementary material",
        "supplementary information",
        "supporting information",
    }:
        return "supplementary"
    if normalized in {"conversion notes"}:
        return "diagnostics"
    from ..extraction.html.semantics import heading_category as html_heading_category

    category = html_heading_category("h2", heading)
    if category in {"data_availability", "code_availability"}:
        return category
    if category == "references_or_back_matter":
        return "body"
    if category == "abstract":
        return "abstract"
    if category == "ancillary":
        return "diagnostics"
    return "body"


def _should_preserve_empty_parent_section(
    heading: str, current_level: int, next_level: int
) -> bool:
    if next_level <= current_level:
        return False
    normalized = normalize_text(heading)
    if not normalized:
        return False
    return section_kind_for_heading(normalized) in {"body", "supplementary"}


def section_priority(section: Section) -> int:
    normalized = normalize_text(section.heading).lower()
    if normalized in SECTION_PRIORITY:
        return SECTION_PRIORITY[normalized]
    for key, priority in SECTION_PRIORITY.items():
        if key in normalized:
            return priority
    return 4


def _normalized_text_field(value: Any) -> str:
    return normalize_text(value) if isinstance(value, str) else ""


def iter_body_text(
    sections: Sequence[Section],
) -> Iterator[tuple[Section, str]]:
    """Yield eligible sections with their prose without images."""
    for section in sections:
        kind = _normalized_text_field(section.kind).lower()
        if kind in BODY_SECTION_EXCLUDED_KINDS or (
            kind in {"front_matter", "lead", "back_matter"} and section.source_selector
        ):
            continue
        if prose := section.prose:
            yield section, prose


def filtered_body_sections(sections: Sequence[Section]) -> list[Section]:
    return [s for s, _ in iter_body_text(sections)]


def renderable_body_sections(sections: Sequence[Section]) -> list[Section]:
    renderable: list[Section] = []
    section_list = list(sections)
    for index, section in enumerate(section_list):
        kind = _normalized_text_field(getattr(section, "kind", None)).lower()
        if kind in BODY_SECTION_EXCLUDED_KINDS:
            continue
        if section.source_selector and (section.segments or section.heading):
            renderable.append(section)
            continue
        if section.prose:
            renderable.append(section)
            continue
        if kind != "body" or not _normalized_text_field(
            getattr(section, "heading", None)
        ):
            continue
        for follower in section_list[index + 1 :]:
            follower_kind = _normalized_text_field(
                getattr(follower, "kind", None)
            ).lower()
            if follower_kind in BODY_SECTION_EXCLUDED_KINDS:
                continue
            if not follower.prose:
                continue
            if int(getattr(follower, "level", 0) or 0) > int(
                getattr(section, "level", 0) or 0
            ):
                renderable.append(section)
            break
    return renderable


def abstract_sections(sections: Sequence[Section]) -> list[Section]:
    return [
        section
        for section in sections
        if _normalized_text_field(getattr(section, "kind", None)).lower() == "abstract"
        and section.prose
    ]


def _abstract_versions(sections: Sequence[Section]) -> list[str]:
    """Group only explicit descendants and continuations of the same abstract."""
    owners: dict[str, list[str]] = {}
    versions: list[list[str]] = []
    for section in sections:
        if section.kind != "abstract":
            continue
        parent = section.continuation_of or section.parent_id
        group = owners.get(parent) if parent else None
        if group is None:
            group = []
            versions.append(group)
        elif not section.continuation_of and section.heading:
            group.append(section.rendered_heading)
        if section.section_id:
            owners[section.section_id] = group
        if value := section.prose:
            group.append(value)
    return ["\n\n".join(group) for group in versions if group]


def first_abstract_text(
    *, abstract_text: str | None, sections: Sequence[Section]
) -> str:
    versions = _abstract_versions(sections)
    return versions[0] if versions else normalize_text(abstract_text)


def combine_abstract_text(
    *, abstract_text: str | None, sections: Sequence[Section]
) -> str:
    versions = _abstract_versions(sections)
    # Metadata repeats the first version in a full article. Distinct source
    # abstracts retain their own cost, including equal text in different roles.
    if abstract_text and abstract_text not in versions:
        versions.insert(0, abstract_text)
    return "\n\n".join(versions)


def split_leading_abstract_context_sections(
    sections: Sequence[Section],
) -> tuple[tuple[Section, ...], tuple[Section, ...]]:
    lead_sections: list[Section] = []
    remaining_index = 0
    for index, section in enumerate(sections):
        normalized_heading = normalize_text(section.heading).lower()
        if (
            not section.source_selector
            and normalized_heading in LEADING_ABSTRACT_CONTEXT_HEADINGS
        ):
            lead_sections.append(section)
            remaining_index = index + 1
            continue
        break
    return tuple(lead_sections), tuple(sections[remaining_index:])


def plain_text_sections(text: str) -> list[Section]:
    """Split a text-only response. Structured HTML/XML never enters this parser."""
    prose, protected = protect_markdown_math(text)
    sections: list[Section] = []
    heading = ""
    level = 2
    buffer: list[str] = []

    def flush(next_level: int) -> None:
        value = normalize_markdown_text(
            restore_markdown_math("\n".join(buffer), protected)
        )
        if value or _should_preserve_empty_parent_section(heading, level, next_level):
            sections.append(
                Section(heading, level, section_kind_for_heading(heading), value)
            )
        buffer.clear()

    for line in prose.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            next_level = len(stripped) - len(stripped.lstrip("#"))
            flush(next_level)
            level = next_level
            heading = restore_markdown_math(stripped[level:].strip(), protected)
        else:
            buffer.append(line.rstrip())
    flush(0)
    return sections


def split_leading_inline_abstract(
    sections: Sequence[Section],
) -> tuple[str | None, list[Section]]:
    if not sections:
        return None, []

    first = sections[0]
    if normalize_text(first.kind).lower() != "body":
        return None, list(sections)

    paragraphs = [
        paragraph
        for paragraph in re.split(r"\n\s*\n", first.text)
        if normalize_text(paragraph)
    ]
    if not paragraphs:
        return None, list(sections)

    first_paragraph = paragraphs[0].strip()
    if not INLINE_MARKDOWN_ABSTRACT_PREFIX_PATTERN.match(first_paragraph):
        return None, list(sections)

    if len(sections) == 1:
        return normalize_abstract_text(strip_markdown_images(first.text)) or None, []

    abstract_text = (
        normalize_abstract_text(strip_markdown_images(first_paragraph)) or None
    )
    remaining_text = normalize_markdown_text("\n\n".join(paragraphs[1:]))
    remaining_sections = list(sections)
    if remaining_text:
        replacement_heading = (
            "Main Text"
            if first.level <= 1
            or normalize_text(first.heading).lower() in {"", "full text"}
            else first.heading
        )
        remaining_sections[0] = Section(
            heading=replacement_heading,
            level=first.level,
            kind=first.kind,
            text=remaining_text,
        )
    else:
        remaining_sections = remaining_sections[1:]
    return abstract_text, remaining_sections


__all__ = [
    "BODY_SECTION_EXCLUDED_KINDS",
    "LEADING_ABSTRACT_CONTEXT_HEADINGS",
    "RETAINED_NON_BODY_SECTION_KINDS",
    "SECTION_PRIORITY",
    "abstract_sections",
    "combine_abstract_text",
    "filtered_body_sections",
    "first_abstract_text",
    "iter_body_text",
    "normalize_abstract_text",
    "normalize_authors",
    "plain_text_sections",
    "renderable_body_sections",
    "section_kind_for_heading",
    "section_priority",
    "split_leading_abstract_context_sections",
    "split_leading_inline_abstract",
]

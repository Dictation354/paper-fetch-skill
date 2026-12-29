"""JATS body."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from ..extraction.xml_formulas import FormulaRenderResult
from ..models.schema import Section, SemanticLosses
from ..reason_codes import (
    STRUCTURED_ARTICLE_NOT_FULLTEXT,
    STRUCTURED_MISSING_BODY_SECTIONS,
)
from ..utils import normalize_text
from ._article_markdown_common import (
    first_child,
    iter_children,
    normalize_lines,
    render_inline_text,
    xml_local_name,
)
from ._article_markdown_jats_blocks import (
    JATS_BLOCK_LOCAL_NAMES,
    _heading_text,
    _render_supplementary_materials,
)
from ._jats_blocks import _render_blocks, _source_children
from ._jats_front import _front_sections, _note_heading


@dataclass(frozen=True)
class JatsExtraction:
    metadata: dict[str, Any]
    abstract_sections: list[dict[str, Any]]
    markdown_text: str
    assets: list[dict[str, Any]]
    references: list[dict[str, Any]]
    semantic_losses: SemanticLosses
    conversion_notes: list[str] = field(default_factory=list)
    article_type: str | None = None
    body_section_count: int = 0
    body_paragraph_count: int = 0
    body_char_count: int = 0
    body_sections: list[Section] = field(default_factory=list)


@dataclass(frozen=True)
class JatsBodyAvailability:
    accepted: bool
    reason: str
    article_type: str | None
    short_article_policy: bool
    body_section_count: int
    body_paragraph_count: int
    body_char_count: int
    min_body_chars: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "reason": self.reason,
            "article_type": self.article_type,
            "short_article_policy": self.short_article_policy,
            "body_metrics": {
                "body_section_count": self.body_section_count,
                "body_paragraph_count": self.body_paragraph_count,
                "body_char_count": self.body_char_count,
                "min_body_chars": self.min_body_chars,
            },
        }


_SHORT_JATS_ARTICLE_TYPE_TOKENS = frozenset(
    {
        "brief-report",
        "commentary",
        "correction",
        "editorial",
        "letter",
        "news",
        "reply",
    }
)
_SHORT_JATS_MIN_BODY_CHARS = 120


def assess_jats_body_availability(
    extraction: JatsExtraction,
    *,
    min_body_chars: int,
) -> JatsBodyAvailability:
    """Assess only JATS body prose; abstracts and references never satisfy it."""

    article_type = normalize_text(extraction.article_type).lower() or None
    short_policy = bool(
        article_type
        and any(token in article_type for token in _SHORT_JATS_ARTICLE_TYPE_TOKENS)
    )
    effective_min_chars = (
        min(max(1, int(min_body_chars)), _SHORT_JATS_MIN_BODY_CHARS)
        if short_policy
        else max(1, int(min_body_chars))
    )
    accepted = (
        extraction.body_paragraph_count > 0
        and extraction.body_char_count >= effective_min_chars
    )
    if accepted:
        reason = (
            "structured_short_article_body"
            if short_policy
            else "structured_body_sections"
        )
    elif extraction.body_paragraph_count <= 0:
        reason = STRUCTURED_MISSING_BODY_SECTIONS
    else:
        reason = STRUCTURED_ARTICLE_NOT_FULLTEXT
    return JatsBodyAvailability(
        accepted=accepted,
        reason=reason,
        article_type=article_type,
        short_article_policy=short_policy,
        body_section_count=extraction.body_section_count,
        body_paragraph_count=extraction.body_paragraph_count,
        body_char_count=extraction.body_char_count,
        min_body_chars=effective_min_chars,
    )


_SECTION_TYPES = {
    "appendix": "back_matter",
    "supplementary-material": "supplementary",
    "data-availability": "data_availability",
    "code-availability": "code_availability",
    "author-contributions": "back_matter",
    "funding-information": "back_matter",
    "COI-statement": "back_matter",
    "disclaimer": "back_matter",
}


def _main_paragraph_parts(node: ET.Element) -> tuple[str, list[ET.Element]]:
    """Only narrative character data contributes to the JATS main-body threshold."""
    parts: list[str] = []
    lists: list[ET.Element] = []

    def visit(parent: ET.Element) -> None:
        parts.append(parent.text or "")
        for child in iter_children(parent):
            name = xml_local_name(child.tag)
            if name == "list":
                lists.append(child)
            elif (
                name not in JATS_BLOCK_LOCAL_NAMES
                and name
                not in {
                    "inline-supplementary-material",
                    "fn",
                    "ref-list",
                    "app",
                    "ack",
                    "notes",
                }
                and child.get("sec-type") not in _SECTION_TYPES
            ):
                visit(child)
            parts.append(child.tail or "")

    visit(node)
    return normalize_text("".join(parts)), lists


def _narrative_paragraphs(node: ET.Element) -> Iterator[str]:
    if xml_local_name(node.tag) == "p":
        text, embedded_lists = _main_paragraph_parts(node)
        if text:
            yield text
        for listing in embedded_lists:
            yield from _narrative_paragraphs(listing)
        return
    for child in _source_children(node):
        if xml_local_name(child.tag) not in {
            "fig",
            "table",
            "table-wrap",
            "disp-formula",
            "supplementary-material",
            "fn",
            "title",
            "label",
            "term",
            "attrib",
        }:
            yield from _narrative_paragraphs(child)


def _source_sections(
    root: ET.Element,
    *,
    source_url: str,
    assets: list[dict[str, Any]],
    table_entries: list[dict[str, Any]],
    formula_renders: list[FormulaRenderResult],
) -> tuple[list[Section], list[dict[str, Any]], list[str], int]:
    def block_text(children: Iterable[ET.Element], depth: int) -> str:
        return normalize_lines(
            _render_blocks(
                children,
                heading_level=depth,
                source_url=source_url,
                assets=assets,
                table_entries=table_entries,
                formula_renders=formula_renders,
            )
        ).strip()

    sections: list[Section] = []
    abstracts: list[dict[str, Any]] = []
    body_paragraphs: list[str] = []
    body_section_count = 0
    for order, section in enumerate(
        _front_sections(
            root,
            source_url,
            render_front_blocks=lambda n: block_text(_source_children(n), 3),
        )
    ):
        if section.kind == "abstract":
            abstracts.append(dict(asdict(section), order=order))
        else:
            sections.append(section)

    def walk(node: ET.Element, current: Section, path: str, depth: int) -> None:
        nonlocal body_section_count
        run: list[ET.Element] = []

        def flush() -> None:
            nonlocal current
            start = len(assets)
            text = block_text(run, depth)
            if current.kind == "supplementary":
                for obj in assets[start:]:
                    obj["section"] = "supplementary"
            if text or current.heading:
                section_id = f"jats-{len(sections) + 1}"
                sections.append(replace(current, text=text, section_id=section_id))
                current = replace(
                    current,
                    heading="",
                    continuation_of=current.continuation_of or section_id,
                )
            run.clear()

        def visit(parent: ET.Element, parent_path: str) -> None:
            nonlocal body_section_count
            indices: dict[str, int] = {}
            for child in _source_children(parent):
                name = xml_local_name(child.tag)
                indices[name] = indices.get(name, 0) + 1
                child_path = (
                    child.get("data-paper-fetch-source")
                    or f"{parent_path}/{name}[{indices[name]}]"
                )
                if name in {"title", "label", "ref"}:
                    continue
                if name in {
                    "sec",
                    "notes",
                    "ack",
                    "app",
                    "ref-list",
                    "boxed-text",
                    "glossary",
                    "fn-group",
                    "fn",
                }:
                    flush()
                    kind = _SECTION_TYPES.get(child.get("sec-type", ""), current.kind)
                    if name in {"notes", "ack", "app", "ref-list", "fn-group", "fn"}:
                        kind = {
                            "dataavailability": "data_availability",
                            "codeavailability": "code_availability",
                            "codedataavailability": "code_availability",
                        }.get(child.get("notes-type", ""), "back_matter")
                    if name == "sec" and kind == "body":
                        body_section_count += 1
                    heading = _heading_text(child) or _note_heading(child)
                    if name == "ref-list":
                        # Bibliographic entries have a separate output path.
                        # Independent notes share their container.
                        heading = ""
                    walk(
                        child,
                        Section(
                            heading,
                            depth,
                            kind,
                            "",
                            child_path,
                            parent_id=current.continuation_of or current.parent_id,
                        ),
                        child_path,
                        depth + 1,
                    )
                elif name in {
                    "supplementary-material",
                    "inline-supplementary-material",
                }:
                    flush()
                    lines = _render_supplementary_materials(child, source_url)
                    text = (
                        normalize_lines(lines[2:])
                        if lines
                        else render_inline_text(child, source_url=source_url)
                    )
                    if text:
                        sections.append(
                            Section(
                                ""
                                if current.kind == "supplementary"
                                else "Supplementary Materials",
                                depth,
                                "supplementary",
                                text.strip(),
                                child_path,
                            )
                        )
                elif name == "p" and any(
                    xml_local_name(part.tag)
                    in {"supplementary-material", "inline-supplementary-material"}
                    for part in iter_children(child)
                ):
                    visit(child, child_path)
                elif name in {
                    "p",
                    "list",
                    "fig",
                    "table-wrap",
                    "table",
                    "disp-quote",
                    "def-list",
                    "disp-formula",
                }:
                    run.append(child)
                    if current.kind == "body" and name in {
                        "p",
                        "list",
                        "disp-quote",
                        "def-list",
                    }:
                        body_paragraphs.extend(_narrative_paragraphs(child))
                else:
                    visit(child, child_path)

        visit(node, path)
        flush()

    body = first_child(root, "body")
    if body is not None:
        walk(body, Section("", 2, "body", "", "./body"), "./body", 2)
    back = first_child(root, "back")
    if back is not None:
        walk(back, Section("", 2, "back_matter", "", "./back"), "./back", 2)
    return sections, abstracts, body_paragraphs, body_section_count

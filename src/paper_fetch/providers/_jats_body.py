"""JATS body."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace
from typing import Any

from ..extraction.rich_text import read_blocks, read_container, read_inline, source_ref
from ..extraction.source_ledger import DocumentSources, local_name
from ..extraction.xml_tables import read_xml_table
from ..models.schema import Section, SemanticLosses
from ..models.sections import bind_section_scopes
from ..models.segments import (
    CodeBlock,
    Paragraph,
    Segment,
    Styled,
    inline_text,
)
from ..reason_codes import (
    STRUCTURED_ARTICLE_NOT_FULLTEXT,
    STRUCTURED_MISSING_BODY_SECTIONS,
)
from ..utils import normalize_text
from ._article_markdown_common import (
    iter_children,
)
from ._jats_blocks import (
    figure_blocks,
    heading,
    material_blocks,
    section_selector,
    xml_materials,
)
from ._jats_front import _front_sections, _note_heading


@dataclass(frozen=True)
class JatsExtraction:
    metadata: dict[str, Any]
    abstract_sections: list[Section]
    sources: DocumentSources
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


def _source_sections(
    root: ET.Element, sources: DocumentSources, labels: dict[ET.Element, str]
) -> tuple[list[Section], list[Section], list[str], int]:
    registry = sources.registry
    assert registry is not None
    url = registry.source_url
    materials = xml_materials(sources, registry.provider)
    appendices = set(root.findall("{*}back/{*}app-group/{*}app"))
    body_paragraphs: list[str] = []
    body_section_count = 0
    sections: list[Section] = []
    abstracts: list[Section] = []

    def walk(node: ET.Element, current: Section, depth: int) -> None:
        run: list[Segment] = []
        current.source_scope_id = source_ref(node, "section").node_path

        def flush() -> None:
            nonlocal current
            if run or current.heading:
                uid = f"jats-{len(sections) + 1}"
                sections.append(replace(current, segments=tuple(run), section_id=uid))
                current = replace(
                    current,
                    heading="",
                    rich_heading=(),
                    continuation_of=current.continuation_of or uid,
                )
            run.clear()

        def boundary(child: ET.Element, blocks: list[Segment]) -> None:
            nonlocal body_section_count
            name = local_name(child)
            flush()
            path = child.get("data-paper-fetch-source") or section_selector(child)
            if name == "supplementary-material":
                fragments = material_blocks(child, materials, url)
                if fragments:
                    sections.append(
                        Section(
                            ""
                            if current.kind == "supplementary"
                            else "Supplementary Materials",
                            depth,
                            "supplementary",
                            source_selector=path,
                            source_scope_id=source_ref(child, "section").node_path,
                            parent_id=current.continuation_of or current.parent_id,
                            segments=fragments,
                        )
                    )
                return
            kind = _SECTION_TYPES.get(child.get("sec-type", ""), current.kind)
            if child in appendices:
                kind = "appendix"
            elif name in {"notes", "ack", "app", "ref-list", "fn-group", "fn"}:
                kind = {
                    "dataavailability": "data_availability",
                    "codeavailability": "code_availability",
                    "codedataavailability": "code_availability",
                }.get(child.get("notes-type", ""), "back_matter")
            if name == "sec" and kind == "body":
                body_section_count += 1
            rich = heading(child, url) if name != "ref-list" else ()
            title = inline_text(rich, registry.resolve) or _note_heading(child)
            walk(
                child,
                Section(
                    title,
                    depth,
                    kind,
                    source_selector=path,
                    rich_heading=rich,
                    parent_id=current.continuation_of or current.parent_id,
                ),
                depth + 1,
            )

        def block(child: ET.Element, blocks: list[Segment]) -> None:
            name = local_name(child)
            if name == "fig":
                blocks.extend(
                    figure_blocks(
                        child,
                        url,
                        current.kind
                        if current.kind in {"appendix", "supplementary"}
                        else "body",
                        materials,
                    )
                )
            elif name == "table-wrap":
                blocks.extend(read_xml_table(child, source_url=url, region="appendix"))
            elif name == "term":
                ref = source_ref(child, "term")
                blocks.append(
                    Paragraph(
                        ref,
                        (Styled(ref, "strong", read_inline(child, source_url=url)),),
                    )
                )
            elif name == "disp-quote":
                for part in read_blocks(child, source_url=url, xml_blocks=handlers):
                    if isinstance(part, Paragraph):
                        part = replace(part, source=replace(part.source, role="quote"))
                    blocks.append(part)
            elif name == "p":
                if (
                    len(child)
                    and not (child.text or "").strip()
                    and all(
                        local_name(c) in {"monospace", "break"}
                        and not len(c)
                        and not (c.tail or "").strip()
                        for c in child
                    )
                ):
                    code = "".join(
                        "\n" if local_name(c) == "break" else "".join(c.itertext())
                        for c in child
                    )
                    if blocks and isinstance(previous := blocks[-1], CodeBlock):
                        blocks[-1] = replace(
                            previous,
                            text=previous.text + "\n" + code,
                            continuations=(
                                *previous.continuations,
                                source_ref(child, "code"),
                            ),
                        )
                    else:
                        blocks.append(CodeBlock(source_ref(child, "code"), code))
                else:
                    # Only the prose flushed by this p counts. Embedded lists
                    # dispatch their own paragraphs. Object captions never enter here.
                    prose: list[str] = []
                    read_container(
                        child,
                        blocks,
                        source_url=url,
                        xml_blocks=handlers,
                        record_paragraph=prose.append
                        if current.kind == "body"
                        else None,
                    )
                    if value := normalize_text(" ".join(prose)):
                        body_paragraphs.append(value)
            elif name in {"title", "label"} and child not in node:
                blocks.extend(read_blocks(child, source_url=url))

        handlers = dict.fromkeys(
            (
                "sec",
                "notes",
                "ack",
                "app",
                "ref-list",
                "boxed-text",
                "glossary",
                "fn-group",
                "fn",
                "supplementary-material",
            ),
            boundary,
        )
        handlers.update(
            dict.fromkeys(
                ("p", "fig", "disp-quote", "term", "title", "label", "ref"), block
            )
        )
        if current.kind == "appendix":
            handlers["table-wrap"] = block
        read_container(node, run, source_url=url, xml_blocks=handlers)
        flush()

    for order, section in enumerate(_front_sections(root, url, labels)):
        section.source_order = order
        if section.kind == "abstract":
            abstracts.append(section)
        else:
            sections.append(section)
    for part in iter_children(root):
        name = local_name(part)
        if name in {"body", "back", "floats-group"}:
            kind = "back_matter" if name == "back" else "body"
            walk(part, Section("", 2, kind, source_selector=f"./{name}"), 2)
    bind_section_scopes(sections)
    return sections, abstracts, body_paragraphs, body_section_count

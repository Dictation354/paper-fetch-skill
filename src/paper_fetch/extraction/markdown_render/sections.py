"""Shared section-aware HTML-to-Markdown helpers."""

from __future__ import annotations

import hashlib
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from typing import Any
from urllib.parse import quote, urljoin

from bs4 import BeautifulSoup, Tag

from ...formula.validation import capture_formula_diagnostics
from ...models.render import render_provider_preview
from ...models.schema import Section, SemanticLosses
from ...models.sections import first_abstract_text
from ...models.segments import Segment, inline_text
from ..html.language import html_node_language_hint
from ..html.shared import source_selector
from ..rich_text import read_container, read_heading, read_inline, source_ref
from ..source_ledger import DocumentSources, current_sources, mark_paths


@dataclass(frozen=True)
class BodyEvidence:
    """Text of eligible paragraphs collected as the source is read."""

    heading: str
    paragraphs: tuple[str, ...]


def prepend_generated_heading(section: Tag, source: Tag, text: str) -> None:
    """Mark a title supplied for an unlabelled region against its original node."""
    heading = Tag(name="h2")
    heading["data-paper-fetch-generated-heading"] = ""
    heading["data-paper-fetch-source"] = source_selector(source)
    heading["data-paper-fetch-path"] = source_ref(source, "heading").node_path
    heading.string = text
    section.insert(0, heading)


def render_retained_text_from_html(node: Tag, *, source_url: str = "") -> str:
    """Read a publisher-selected inline field with the same rules as prose."""
    inputs = current_sources.get()
    resolve = inputs.registry.resolve if inputs and inputs.registry else None
    return inline_text(read_inline(node, source_url=source_url), resolve)


def mark_source_selectors(root: Tag) -> None:
    if not root.get("data-paper-fetch-path"):
        outer = root
        while outer.parent:
            outer = outer.parent
        mark_paths(outer)
    if not isinstance(root, BeautifulSoup):
        root["data-paper-fetch-source"] = source_selector(root)
    for node in root.select(
        "h1,h2,h3,h4,h5,h6,section,[data-paper-fetch-section-kind]"
    ):
        node["data-paper-fetch-source"] = source_selector(node)


def render_source_sections(
    root: Tag,
    *,
    kind: str = "body",
    source_url: str = "",
    evidence: list[BodyEvidence] | None = None,
) -> list[Section]:
    if current_sources.get() is not None:
        return _source_sections(
            root, kind=kind, source_url=source_url, evidence=evidence
        )
    # Direct fragment callers have no fetch context and cannot certify a document.
    from ...models.objects import ObjectRegistry

    sources = DocumentSources(
        registry=ObjectRegistry(source_url, "", source_url, "html", False)
    )
    token = current_sources.set(sources)
    try:
        return _source_sections(
            root, kind=kind, source_url=source_url, evidence=evidence
        )
    finally:
        current_sources.reset(token)


def _source_sections(
    root: Tag,
    *,
    kind: str = "body",
    source_url: str = "",
    evidence: list[BodyEvidence] | None = None,
) -> list[Section]:
    """Render an identified publisher region, retaining scope across nested sections."""
    current = Section(
        "",
        2,
        str(root.get("data-paper-fetch-section-kind") or kind),
        "",
        source_selector(root),
    )
    if current.kind == "abstract":
        current.language = html_node_language_hint(root)
    prefix = hashlib.sha256(source_selector(root).encode()).hexdigest()[:12]
    current.source_scope_id = f"{prefix}-root"
    scope = current
    stack: list[tuple[Section, Section]] = []
    result: list[Section] = []
    paragraphs: list[str] = []

    def flush(lines: list[Segment]) -> None:
        if lines or current.heading:
            current.section_id = f"{prefix}-{len(result) + 1}"
            result.append(replace(current, segments=tuple(lines)))
        if evidence is not None and paragraphs:
            evidence.append(BodyEvidence(current.heading, tuple(paragraphs)))
        paragraphs.clear()
        lines.clear()

    def record(text: str) -> None:
        if current.kind == "body" and text:
            paragraphs.append(text)

    def boundary(node: Tag, lines: list[Segment], event: str) -> None:
        nonlocal current, scope
        flush(lines)
        if event == "enter":
            role = str(node.get("data-paper-fetch-section-kind") or current.kind)
            # A heading in the flat article stream does not own an independent
            # region. Within a section, keep the enclosing source relationship.
            independent = node.has_attr("data-paper-fetch-independent") or (
                not stack
                and role != scope.kind
                and scope.kind == "body"
                and not node.has_attr("data-paper-fetch-local-note")
            )
            stack.append((scope, current))
            scope = current = Section(
                "",
                current.level,
                role,
                "",
                source_selector(node),
                parent_id=None
                if independent
                else (
                    current.continuation_of or current.section_id or current.parent_id
                ),
                source_scope_id=f"{prefix}-scope-{len(result)}-{len(stack)}",
            )
            if role == "abstract":
                current.language = (
                    html_node_language_hint(node) or stack[-1][1].language
                )
        elif event == "leave":
            scope, parent = stack.pop()
            current = replace(
                parent,
                heading="",
                segments=(),
                rich_heading=(),
                section_id=None,
                source_heading_level=None,
                continuation_of=parent.continuation_of or parent.section_id,
            )
        else:
            heading = read_heading(node, source_url=source_url)
            current = replace(
                scope,
                rich_heading=heading,
                heading=inline_text(heading, scope.__dict__["resolver"]),
                level=int(node.name[1]),
                source_heading_level=int(node.name[1]),
                source_selector=source_selector(node),
            )
            if current.kind == "abstract":
                current.language = html_node_language_hint(node) or scope.language

    lines: list[Segment] = []
    if root.name not in {"article", "main", "section", "div", "body", "[document]"}:
        wrapper = Tag(name="div")
        wrapper.append(deepcopy(root))
        root = wrapper
    read_container(
        root,
        lines,
        source_url=source_url,
        section_boundary=boundary,
        record_paragraph=record if evidence is not None else None,
    )
    flush(lines)
    return result


def _contributor_name(owner: Tag) -> str:
    return " ".join(
        part.get_text(" ", strip=True)
        for part in owner.select(
            ":scope > .heading [property=givenName], :scope > .heading [property=familyName]"
        )
    )


def _prefix_names(note: Tag, authors: list[Tag]) -> None:
    byline = Tag(name="strong")
    for author in authors:
        name = _contributor_name(author)
        if not name:
            continue
        label = Tag(name="span")
        if path := author.get("data-paper-fetch-path"):
            label["data-paper-fetch-path"] = path
            byline.attrs.setdefault("data-paper-fetch-path", path)
        if byline.contents:
            byline.append(", ")
        label.string = name
        byline.append(label)
    if byline.contents:
        note.insert(0, " ")
        note.insert(0, byline)


def contributor_card_fields(article: Tag, field_selector: str) -> list[Tag]:
    """Keep Atypon contributor fields attributed, with the heading's ID shown once."""
    result = []
    for card in article.select("#tab-contributors .core-authors [property=author]"):
        fields = card.select(field_selector)
        identifiers = card.select(
            ":scope > .heading a.orcid-id[property=identifier][href]"
        )
        if identifiers:
            if not fields:
                field = Tag(
                    name="div",
                    attrs={"data-paper-fetch-source": source_selector(identifiers[0])},
                )
                if path := identifiers[0].get("data-paper-fetch-path"):
                    field["data-paper-fetch-path"] = path
                card.append(field)
                fields = [field]
            for link in reversed(identifiers):
                fields[0].insert(0, " ")
                fields[0].insert(0, link.extract())
        for field in fields:
            _prefix_names(field, [card])
            field["data-paper-fetch-section-kind"] = "back_matter"
        result.extend(fields)
    return result


def link_contributor_footnotes(article: Tag, source_url: str) -> None:
    """Carry the author-to-note references from the contributor tab into the note."""
    for panel in article.select("#tab-contributors"):
        notes = {
            urljoin(source_url, "#" + quote(n["id"])): n
            for n in panel.select(".core-authors-notes [id]")
        }
        by_target: dict[str, list[Tag]] = {}
        for author in panel.select(".core-authors [property=author]"):
            targets = {
                a["href"]
                for a in author.select(":scope > .heading a[role=doc-noteref][href]")
            }
            for target in targets & notes.keys():
                by_target.setdefault(target, []).append(author)
        for target, authors in by_target.items():
            _prefix_names(notes[target], authors)


def source_section_payload(
    sections: list[Section], *, title: str | None
) -> tuple[str, dict[str, Any]]:
    payload = source_section_diagnostics(sections, title=title)
    return render_provider_preview(sections, title=title), payload


def source_section_diagnostics(
    sections: list[Section], *, title: str | None
) -> dict[str, Any]:
    """Keep each abstract's position in the complete source sequence through assembly."""
    losses = SemanticLosses()
    capture_formula_diagnostics(losses, count_fallbacks=True)
    abstracts = []
    body = []
    for order, section in enumerate(sections):
        section.source_order = order
        if section.kind == "abstract":
            abstracts.append(section)
        else:
            body.append(section)
    return {
        "title": title,
        "semantic_losses": asdict(losses),
        "abstract_sections": abstracts,
        "abstract_text": first_abstract_text(abstract_text=None, sections=sections)
        or None,
        "body_sections": body,
    }

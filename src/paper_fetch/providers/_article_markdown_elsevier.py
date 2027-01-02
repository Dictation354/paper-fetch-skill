"""Read Elsevier sections and their native display, float and material anchors."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from typing import Any
from xml.etree.ElementTree import Element, SubElement

from ..extraction.rich_text import (
    AfterProse,
    XmlBlock,
    read_blocks,
    read_container,
    read_inline,
    source_ref,
)
from ..extraction.source_ledger import DocumentSources, local_name
from ..extraction.source_objects import _declare, object_blocks
from ..extraction.xml_nodes import child_text, first_child, first_descendant
from ..extraction.xml_tables import read_xml_table
from ..models.objects import ObjectOrigin
from ..models.schema import Section
from ..models.sections import bind_section_scopes
from ..models.segments import (
    Inline,
    ObjectEmbed,
    Paragraph,
    Segment,
    Text,
    inline_text,
)
from ._article_markdown_common import XLINK_HREF, iter_children, iter_descendants
from ._elsevier_navigation import xml_anchor
from ._elsevier_objects import (
    build_elsevier_object_index,
    resolve_elsevier_formula_locator,
)
from ._elsevier_xml_rules import (
    ELSEVIER_DECLARATION_ELEMENTS,
    combine_elsevier_section_title,
    infer_elsevier_asset_group_key,
)

_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
_ARTICLE_CONTAINERS = {"body", "tail", "sections"}


def _link_locator(link: Element | None) -> str:
    if link is None:
        return ""
    return link.get("locator") or infer_elsevier_asset_group_key(
        link.get(XLINK_HREF) or link.get("href") or ""
    )


def _figure(
    node: Element, figures: dict[str, dict[str, Any]], url: str, region: str
) -> tuple[Segment, ...]:
    ref = source_ref(node, "figure")
    label = child_text(node, "label")
    captions = tuple(
        block
        for child in iter_children(node, "caption")
        for block in read_blocks(child, source_url=url)
    )
    anchor = node.get("id") or ref.node_path
    blocks: list[Segment] = []
    # Each direct link has its own locator. Size variants have already been
    # ranked within that locator. The label and caption belong to the figure.
    links = iter_children(node, "link")
    for index, link in enumerate(links or [None]):
        key = _link_locator(link)
        asset = figures.get(key, {})
        dest = asset.get("source_url") or asset.get("url")
        origins = []
        targets = []
        if link is not None:
            href = link.get(XLINK_HREF) or link.get("href") or ""
            if not dest and href.startswith(("http://", "https://")):
                dest = href
            origins.append(
                ObjectOrigin(source_ref(link, "image"), region, None, "image")
            )
            if link_id := link.get("id"):
                targets.append(link_id)
        row: dict[str, Any] = dict(
            asset,
            kind="figure",
            section=region,
            url=dest,
            original_url=dest,
            source_url=dest,
            source_ref=asset.get("source_ref") or key,
            asset_type=asset.get("asset_type") or "image",
            binding_status="bound" if dest or key else "unresolved",
            reference_targets=targets,
        )
        if index:
            row.update(
                parent_anchor=anchor,
                parent_role="panel",
                anchor_key=origins[0].source.node_path,
                origins=tuple(origins),
            )
            blocks.extend(object_blocks(row))
        else:
            if native_id := node.get("id"):
                targets.insert(0, native_id)
            row.update(
                heading=label or None,
                rich_caption=captions,
                caption_bound=bool(captions),
                source_alt=child_text(node, "alt-text") or None,
                anchor_key=anchor,
                origins=(ObjectOrigin(ref, region, None, "definition"), *origins),
            )
            blocks.extend(object_blocks(row, "figure"))
            parent = row
    if label and captions and (marker := first_child(node, "label")) is not None:
        blocks.append(
            ObjectEmbed(
                source_ref(marker, "figure_title"), parent["object_id"], "caption"
            )
        )
    blocks.extend(object_blocks(parent, "caption"))
    return tuple(blocks)


def _heading(node: Element, url: str) -> tuple[Inline, ...]:
    title = first_child(node, "section-title")
    if title is None:
        title = first_child(node, "title")
    items = read_inline(title, source_url=url) if title is not None else ()
    label = first_child(node, "label")
    if label is None:
        return items
    marker = child_text(node, "label")
    text = inline_text(items)
    if text and combine_elsevier_section_title(marker, text) == text:
        return items
    prefix = read_inline(label, source_url=url)
    return (
        (*prefix, Text(source_ref(label, "separator"), " "), *items)
        if items
        else prefix
    )


def _group_display_math(display: Element, sources: DocumentSources) -> None:
    """Group bare MathML with its adjacent number, leaving prose in the display."""
    for index in reversed(range(len(display))):
        math = display[index]
        if local_name(math) != "math":
            continue
        start = index
        if (
            index
            and local_name(display[index - 1]) == "label"
            and not (display[index - 1].tail or "").strip()
        ):
            start -= 1
        formula = Element("formula")
        formula.extend(display[start : index + 1])
        formula.tail, math.tail = math.tail, None
        sources.xml_paths[formula] = sources.xml_paths[math]
        display[start : index + 1] = [formula]


def read_elsevier_sections(
    article: Element,
    sources: DocumentSources,
    assets: list[dict[str, Any]],
    materials: list[dict[str, Any]],
    front: dict[Element, list[Section]],
    statements: dict[Element, str],
) -> list[Section]:
    """Walk publication regions once. Only publisher anchors move float definitions."""
    registry = sources.registry
    assert registry is not None
    url = registry.source_url
    figures = build_elsevier_object_index(assets)
    files = build_elsevier_object_index(materials)
    formula_assets: dict[str, dict[str, Any]] = {}
    for formula in article.iter():
        if local_name(formula) not in {"inline-formula", "formula"}:
            continue
        key = resolve_elsevier_formula_locator(formula)
        if key in figures and first_descendant(formula, "inline-graphic") is None:
            if href := figures[key].get("source_url"):
                # The working tree alone receives the resolved native object URL.
                SubElement(formula, "inline-graphic", href=href)
                formula_assets[sources.xml_paths[formula]] = figures[key]

    floats = [
        node
        for group in iter_descendants(article, "floats")
        for node in group
        if local_name(node) in {"table", "figure"}
    ]
    counts = Counter(node.get("id") for node in floats)
    pending = {
        n.get("id"): n for n in floats if n.get("id") and counts[n.get("id")] == 1
    }
    implicit = pending.keys() - {
        key
        for n in iter_descendants(article, "float-anchor")
        for key in n.get("refid", "").split()
    }
    used: set[Element] = set()
    sections: list[Section] = []

    referenced_ids = {
        key
        for ref in iter_descendants(article, "cross-ref")
        for key in ref.get("refid", "").split()
    }

    def markers(node: Element) -> tuple[Paragraph, ...]:
        if node.get("id") in referenced_ids:
            link = xml_anchor(node)
            return (Paragraph(link.source, (link,)),)
        return ()

    def note(node: Element) -> Section:
        ref = source_ref(node, "note")
        parts = list(
            read_blocks(node, source_url=url, xml_blocks={"label": lambda n, out: None})
        )
        if parts and isinstance(parts[0], Paragraph):
            prefix: list[Inline] = (
                [xml_anchor(node)] if node.get("id") in referenced_ids else []
            )
            if label := child_text(node, "label"):
                prefix.append(Text(ref, label + " "))
            parts[0] = replace(parts[0], content=(*prefix, *parts[0].content))
        return Section(
            "Article notes",
            2,
            "back_matter",
            segments=parts,
            source_selector=ref.node_path,
        )

    def definition(
        node: Element, region: str, anchor: Element | None = None
    ) -> tuple[Segment, ...]:
        if local_name(node) == "table":
            key = _link_locator(first_child(node, "link"))
            asset = figures.get(key, {})
            if not asset and key:
                asset = {"source_ref": key, "asset_type": "table_asset"}
            parts = read_xml_table(
                node,
                source_url=url,
                region=region,
                asset=asset,
                note_anchors={
                    note: xml_anchor(note)
                    for note in iter_children(node, "table-footnote")
                    if note.get("id") in referenced_ids
                },
            )
        else:
            parts = _figure(node, figures, url, region)
        if anchor is not None:
            used.add(node)
            for part in parts:
                if isinstance(part, ObjectEmbed):
                    obj = registry.objects[part.object_id]
                    obj.origins += (
                        ObjectOrigin(
                            source_ref(anchor, "float_anchor"),
                            region,
                            None,
                            "reference",
                        ),
                    )
                    break
        return (*markers(node), *parts)

    def material(node: Element, blocks: list[Segment]) -> None:
        row = files.get(_link_locator(first_child(node, "link")))
        caption = tuple(
            block
            for child in iter_children(node, "caption")
            for block in read_blocks(child, source_url=url)
        )
        alternate = child_text(node, "alt-text")
        label = child_text(node, "label") or alternate
        ref = source_ref(node, "attachment")
        if row is None:
            if label:
                blocks.append(Paragraph(ref, (Text(ref, label),)))
        else:
            row.update(
                heading=label or row.get("heading"),
                source_alt=alternate or None,
                reference_targets=[node.get("id")] if node.get("id") else [],
                rich_caption=caption,
                caption_bound=bool(caption),
            )
            obj = _declare(row)
            blocks.append(
                Paragraph(ref, (ObjectEmbed(ref, obj.object_id, "attachment"),))
            )
        blocks.extend(caption)

    def walk(node: Element, owner: Section, depth: int) -> None:
        run: list[Segment] = list(markers(node))

        def flush() -> None:
            nonlocal owner
            if run or owner.heading:
                uid = f"elsevier-{len(sections) + 1}"
                sections.append(replace(owner, segments=tuple(run), section_id=uid))
                owner = replace(
                    owner,
                    heading="",
                    rich_heading=(),
                    continuation_of=owner.continuation_of or uid,
                    source_scope_id=owner.source_scope_id or uid,
                )
            run.clear()

        def boundary(child: Element, blocks: list[Segment]) -> None:
            name = local_name(child)
            heading = (
                ()
                if name in {"bibliography", "further-reading"}
                else _heading(child, url)
            )
            if name == "abstract-sec" and not heading:
                read_container(child, blocks, source_url=url, xml_blocks=handlers)
                return
            flush()
            # Prose before the first section belongs to the article container.
            # Only a section can make later sections its children.
            parent = owner.parent_id
            if local_name(node) not in _ARTICLE_CONTAINERS:
                parent = owner.continuation_of or parent
            kind = {
                "appendix": "appendix",
                "appendices": "appendix",
                "acknowledgment": "back_matter",
                "conflict-of-interest": "back_matter",
                "data-availability": "data_availability",
                "bibliography": "back_matter",
                "further-reading": "back_matter",
            }.get(name, statements.get(child, owner.kind))
            label = inline_text(heading, registry.resolve)
            if (
                local_name(node) == "acknowledgment"
                and label.casefold() == "data availability"
            ):
                kind = "data_availability"
            if (
                name == "section"
                and first_descendant(child, "e-component") is not None
                and (
                    kind == "appendix"
                    or child_text(child, "section-title")
                    .casefold()
                    .startswith("supplement")
                )
            ):
                kind = "supplementary"
            walk(
                child,
                Section(
                    label,
                    depth,
                    kind,
                    source_selector=source_ref(child, "section").node_path,
                    rich_heading=heading,
                    parent_id=parent,
                    language=child.get(_LANG, owner.language),
                ),
                depth + bool(heading),
            )

        def block(child: Element, blocks: list[Segment]) -> None:
            name = local_name(child)
            region = (
                owner.kind
                if owner.kind in {"abstract", "appendix", "supplementary"}
                else "body"
            )
            if name in {"figure", "table"}:
                blocks.extend(definition(child, region))
            elif name == "label" and child not in node:
                # Only the section's own label was consumed by _heading.
                # A nested enunciation carries its own label before its prose.
                blocks.extend(read_blocks(child, source_url=url))
            elif name == "float-anchor":
                for target in child.get("refid", "").split():
                    if (floating := pending.pop(target, None)) is not None:
                        blocks.extend(definition(floating, region, child))
            elif name == "e-component":
                material(child, blocks)
            elif name in {"para", "simple-para", "display"}:
                if name == "display":
                    _group_display_math(child, sources)
                blocks.extend(markers(child))
                for expr in child:
                    if local_name(expr) in {"formula", "inline-formula"}:
                        blocks.extend(markers(expr))
                read_container(child, blocks, source_url=url, xml_blocks=handlers)
                # A few XML editions supply only a cross-reference, without
                # an explicit float position. Keep the first such citation.
                if implicit:
                    for ref in child:
                        if local_name(ref) not in {"cross-ref", "cross-refs"}:
                            continue
                        for target in ref.get("refid", "").split():
                            if target in implicit:
                                implicit.remove(target)
                                blocks.extend(
                                    definition(pending.pop(target), region, ref)
                                )
            elif name in {"footnote", "article-footnote"}:
                flush()
                sections.append(note(child))

        handlers: dict[str, XmlBlock | AfterProse] = dict.fromkeys(
            {
                "section",
                "appendix",
                "appendices",
                "bibliography",
                "further-reading",
                "abstract-sec",
            }
            | ELSEVIER_DECLARATION_ELEMENTS,
            boundary,
        )
        # Keep the citation and its tail together even for a float inside a list.
        handlers["float-anchor"] = AfterProse(block)
        handlers.update(
            dict.fromkeys(
                (
                    "figure",
                    "display",
                    "table",
                    "e-component",
                    "para",
                    "simple-para",
                    "label",
                    "section-title",
                    "title",
                    "bib-reference",
                    "footnote",
                    "article-footnote",
                    "floats",
                ),
                block,
            )
        )
        read_container(node, run, source_url=url, xml_blocks=handlers)
        flush()

    def region(node: Element) -> None:
        name = local_name(node)
        if name == "head":
            for child in node:
                region(child)
        elif name in {"footnote", "article-footnote"}:
            sections.append(note(node))
        elif node in front:
            sections.extend(front[node])
        elif name == "abstract":
            language = node.get(_LANG, article.get(_LANG))
            if (
                len(node) == 1
                and local_name(node[0]) == "abstract-sec"
                and not (node.text or "").strip()
                and not (node[0].tail or "").strip()
                and first_child(node[0], "section-title") is not None
            ):
                node = node[0]
                language = node.get(_LANG, language)
            heading = _heading(node, url)
            title = inline_text(heading) or {"es": "Resumen", "fr": "Résumé"}.get(
                (language or "").split("-")[0], "Abstract"
            )
            walk(
                node,
                Section(
                    title,
                    2,
                    "abstract",
                    source_selector=source_ref(node, "abstract").node_path,
                    rich_heading=heading,
                    language=language,
                ),
                3,
            )
        elif name in _ARTICLE_CONTAINERS | ELSEVIER_DECLARATION_ELEMENTS:
            kind = {
                "tail": "back_matter",
                "data-availability": "data_availability",
                "conflict-of-interest": "back_matter",
                "acknowledgment": "back_matter",
            }.get(name, "body")
            heading = (
                _heading(node, url) if name in ELSEVIER_DECLARATION_ELEMENTS else ()
            )
            walk(
                node,
                Section(
                    inline_text(heading),
                    2,
                    kind,
                    rich_heading=heading,
                    source_selector=source_ref(node, "section").node_path,
                ),
                2 + bool(heading),
            )

    for item in article:
        region(item)
    for floating in floats:
        if floating in used:
            continue
        sections.append(
            Section(
                "Additional Tables"
                if local_name(floating) == "table"
                else "Additional Figures",
                2,
                "back_matter",
                source_selector=source_ref(floating, "float").node_path,
                segments=definition(floating, "body"),
            )
        )
    for record in materials:
        if not record.get("object_id"):
            obj = _declare(record)
            ref = obj.origins[0].source
            sections.append(
                Section(
                    "Supplementary Materials",
                    2,
                    "supplementary",
                    source_selector=ref.node_path,
                    segments=(ObjectEmbed(ref, obj.object_id, "attachment"),),
                )
            )
    for obj in registry.objects.values():
        if obj.kind == "formula" and (
            media := formula_assets.get(obj.origins[0].source.node_path)
        ):
            for rep in obj.representations:
                if rep.role == "image":
                    rep.source_locator.update(
                        {
                            k: media[k]
                            for k in (
                                "source_ref",
                                "source_url",
                                "content_type",
                                "asset_type",
                                "filename_hint",
                            )
                            if media.get(k)
                        }
                    )
    bind_section_scopes(sections)
    return sections

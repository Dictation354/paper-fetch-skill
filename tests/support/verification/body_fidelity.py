"""Local checks on original article fields, ordered blocks and explicit relationships."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from itertools import groupby
from typing import Any
from xml.etree.ElementTree import Element

from bs4 import Tag

from paper_fetch.extraction.source_ledger import Resource
from paper_fetch.models.schema import ArticleModel, Section
from paper_fetch.models.segments import (
    CodeBlock,
    ListBlock,
    MathInline,
    ObjectEmbed,
    Paragraph,
    Segment,
    SourceRef,
    Text,
    walk_content,
)
from paper_fetch.workflow.acceptance.source_coverage import public_field

from .attribution_fidelity import check_author_names
from .browser_regions import check_layout_list
from .fidelity import Checks
from .formula_fidelity import check_formula, display_units, is_source_display
from .html_facts import (
    check_citations,
    check_html_abstract,
    check_html_publication,
    check_statement,
    contributor_prefix,
    heading_events,
    html_owner,
    panel_copies,
)
from .inline_fidelity import (
    Event,
    XmlTargets,
    arxiv_list_label,
    bind_lazy_displays,
    check_content,
    inside_source,
    list_events,
    markdown_events,
    model_events,
    normalized,
    source_events,
)
from .latexml import check_catalogue_title, title_matches
from .object_fields import check_object_fields
from .observations import Node, Observation, name, text, text_inline
from .publisher_regions import article_title, check_publisher_fields
from .sciencedirect import check_list_objects, check_panel
from .source_facts import Fact
from .source_facts import visible_key as _key
from .wiley_byline import check_wiley_byline
from .xml_attribution import check_xml_metadata
from .xml_objects import check_jats_materials
from .xml_references import check_xml_references

BlockPositions = dict[str, list[tuple[int, int, Section, Segment]]]


def _metadata(
    checks: Checks,
    article: ArticleModel,
    observed: Observation,
    root: Node,
    resolver_metadata: dict[str, Any],
    nodes: dict[str, Node],
    url: str,
    by_path,
    paths,
    targets,
    source_headings,
    arxiv_abstract: Tag | None = None,
) -> None:
    if isinstance(root, Element):
        check_xml_metadata(
            checks,
            article,
            observed,
            root,
            nodes,
            resolver_metadata,
            url,
            by_path,
            paths,
            targets,
            source_headings,
        )
    data = article.metadata
    fields = {
        "title": data.title,
        "journal": data.journal,
        "identifier": article.doi,
    }
    if isinstance(root, Tag):
        if article.object_registry and article.object_registry.provider == "arxiv":
            from .latexml import check_byline

            check_byline(checks, root, article, resolver_metadata, url, arxiv_abstract)
        check_html_publication(checks, root, article, resolver_metadata, observed.facts)
        check_html_abstract(checks, root, article, nodes, by_path, source_headings)
    authors = []
    for fact in observed.facts:
        role = fact.source.role
        if role == "identifier" and fact.owner not in {"", "doi"}:
            continue
        if role in fields:
            value = public_field(fact.value)
            original = (
                " ".join(value.split()).casefold()
                if role == "title" and isinstance(root, Element)
                else _key(value, literal_entities=role in {"title", "journal"})
            )
            checks.check(
                "G2",
                original
                == _key(fields[role], literal_entities=role in {"title", "journal"}),
                "metadata_mismatch",
                fact.location,
                "metadata." + role,
            )
        elif role == "author_name" and fact.value:
            authors.append(fact.value)
    if authors and not (
        isinstance(root, Tag)
        and article.object_registry
        and article.object_registry.provider == "springer"
        and root.select_one(
            ".c-article-header [data-test=authors-list] > li > [data-test=author-name]"
        )
    ):
        check_author_names(checks, authors, data.authors)
    if isinstance(root, Element):
        check_xml_references(
            checks, article, observed.facts, nodes, paths, url, targets
        )


def _jats_region(
    scope: Node,
    heading: Node,
    article: ArticleModel,
    root: Element,
    parent: Section | None,
) -> tuple[str, str]:
    # Unclassified PLOS containers with exclusively supplementary controls
    # and the end sections of Frontiers' untyped template have explicit roles.
    provider = article.object_registry.provider if article.object_registry else ""
    if (
        parent is None
        and isinstance(scope, Element)
        and provider == "plos"
        and {name(n) for n in scope} - {"title", "label"} == {"supplementary-material"}
    ):
        return "supplementary", "supplementary"
    if (
        provider == "frontiers"
        and isinstance(scope, Element)
        and not root.get("dtd-version")
        and not scope.get("sec-type")
    ):
        body = root.find("body")
        sections = list(body) if body is not None else []
        title = text(heading).casefold()
        if title == "author contributions" and scope in sections[1:-1]:
            index = sections.index(scope)
            if (
                scope is sections[-2]
                and sections[-1].get("sec-type") == "COI-statement"
                and root.find("back/ack") is not None
            ):
                return "back_matter", "back_matter"
            if (
                sections[index - 1].get("sec-type") == "data-availability"
                and sections[index + 1].get("sec-type") == "funding-information"
            ):
                return "back_matter", "back_matter"
        if (
            title == "author contributions"
            and scope in sections[-1:]
            and root.find("back/ack") is not None
            and scope[-1].tag == "sec"
            and not scope[-1].get("sec-type")
            and scope[-1].findtext("title", "").lower()
            == "conflict of interest statement"
        ):
            return "back_matter", "back_matter"
        if (
            title == "conflict of interest statement"
            and root.find("back/ack") is not None
        ):
            if sections and sections[-1].get("sec-type") == "supplementary-material":
                sections.pop()
            if sections and (
                scope is sections[-1]
                or sections[-1].get("sec-type") == "conclusion"
                and scope in sections[-1][-1:]
            ):
                return "back_matter", "back_matter"
    if parent:
        return parent.region, parent.kind
    if provider == "frontiers" and root.get("dtd-version") == "2.3":
        body = next((child for child in root if name(child) == "body"), None)
        group = list(body)[-4:] if body is not None else []
        titles = [
            next((text(c).casefold() for c in item if name(c) == "title"), "")
            for item in group
        ]
        if scope not in group or titles != [
            "data availability statement",
            "author contributions",
            "funding",
            "conflict of interest",
        ]:
            return "body", "body"
        title = text(heading).casefold()
        if title in {"author contributions", "funding", "conflict of interest"}:
            return "back_matter", "back_matter"
        if title == "data availability statement":
            return "availability", "data_availability"
    return "body", "body"


def _ancestors(path: str) -> Iterator[str]:
    while path:
        path = path.rpartition("/")[0]
        if path:
            yield path


def _blocks(section: Section) -> Iterator[Segment]:
    for item in walk_content(section.segments):
        if isinstance(item, (CodeBlock, ListBlock, Paragraph)):
            yield item


def _check_display(
    checks: Checks,
    units: Iterator[tuple[Node, str, str]],
    by_path: BlockPositions,
    resource: str,
) -> None:
    previous: tuple[int, int] | None = None
    for unit, path, number in units:
        source = resource + path
        records = by_path[path]
        expressions = [
            (i, n, section, item)
            for i, n, section, block in records
            if isinstance(block, Paragraph) and block.source.role == "formula"
            for item in block.content
            if isinstance(item, (MathInline, ObjectEmbed))
            or isinstance(item, Text)
            and item.source.role == "formula"
        ]
        if len(expressions) != 1:
            checks.issue(
                "G2",
                "block_missing" if not expressions else "block_duplicated",
                source,
                ",".join(f"{s.section_id}/{n}" for _, n, s, _ in expressions)
                or "article.sections",
            )
            continue
        i, n, section, expr = expressions[0]
        target = f"{section.section_id}/{n}"
        check_formula(checks, unit, expr, source=source, target=target)
        if isinstance(expr, MathInline):
            checks.check("G4", expr.display, "block_boundary_lost", source, target)
        labels = [
            (a, b, item.value)
            for a, b, _, part in records
            if isinstance(part, Paragraph) and part.source.role == "formula_label"
            for item in walk_content(part.content)
            if isinstance(item, Text)
        ]
        checks.check(
            "G4",
            labels == ([(i, n - 1, number)] if number else []),
            "formula_label_mismatch",
            source,
            target,
        )
        if previous:
            checks.check(
                "G2",
                (i, n) == (previous[0], previous[1] + 1 + bool(number)),
                "block_order_changed",
                source,
                target,
            )
        previous = i, n


def _paragraph_events(
    blocks: list[Segment],
    nodes: dict[str, Node],
    checks: Checks,
    location: str,
    original: Node,
    slots: tuple[str, ...] = (),
) -> Iterator[Event]:
    """Preserve each original interruption in a paragraph, including unnumbered displays."""
    displays = (
        iter(
            t
            for t in original.find_all(is_source_display)
            if not t.find_parent(["table", "figure"])
        )
        if isinstance(original, Tag)
        else iter(())
    )
    last = ""
    for block in blocks:
        path = block.source.node_path
        if isinstance(original, Element) or isinstance(block, (ObjectEmbed, ListBlock)):
            slot = next(
                (loc for loc in slots if loc == path or path.startswith(loc + "/")), ""
            )
            if slot:
                if last != slot:
                    yield "object_slot", slot
                last = slot
                continue
        last = ""
        if isinstance(block, ListBlock):
            yield from list_events(
                block, lambda children: _list_events(children, nodes, checks, location)
            )
        elif not isinstance(block, Paragraph):
            yield from model_events((block,))
        elif block.source.role != "formula_label":
            element = nodes.get(path)
            if block.source.role == "formula":
                checks.check(
                    "G4",
                    element is not None and element is next(displays, None),
                    "formula_label_mismatch",
                    location,
                    path,
                )
                yield (
                    "display",
                    str(element.get("id", "")) if element is not None else "",
                )
            elif (
                isinstance(element, Tag)
                and element is not original
                and element.name == "p"
            ):
                # A separate paragraph inside a div-based paragraph owns both boundaries.
                yield from model_events((block,))
            elif isinstance(element, Tag) and element.css.match(
                ".formula-wrap, .html-disp-formula-info, .html-disp-formula-info > :is(.l,.html-formula-number)"
            ):
                # A separate printed number has its own paragraph. MDPI also
                # prints equations as literal chemistry with scripts.
                yield from model_events((block,))
            else:
                yield from model_events(block.content)


def _list_events(
    items: tuple[Segment, ...], nodes: dict[str, Node], checks: Checks, location: str
) -> Iterator[Event]:
    # A single source <p> may span three blocks around a display equation.
    def scope(item: Segment) -> str:
        key = item.source.node_path
        if isinstance(node := nodes.get(key), Tag) and node.find_parent(
            class_="html-disp-formula-info"
        ):
            for parent in _ancestors(key):
                if "html-p" in nodes[parent].get("class", ()):
                    return parent
        return (
            key.rpartition("/")[0]
            if item.source.role in {"formula", "formula_label"}
            else key
        )

    for path, group in groupby(items, scope):
        node = nodes.get(path)
        blocks = list(group)
        if (
            isinstance(node, Element)
            and name(node) == "p"
            and any(name(child) == "disp-formula" for child in node)
        ):
            # XML display labels are checked against the original equation.
            # They do not start a new source paragraph.
            yield "p", ""
            for block in blocks:
                if (
                    isinstance(block, Paragraph)
                    and block.source.role != "formula_label"
                ):
                    yield from model_events(block.content)
            yield "/p", ""
        elif (
            isinstance(node, Tag)
            and (node.name == "p" or "html-p" in node.get("class", ()))
            and node.find(is_source_display)
        ):
            yield "p", ""
            yield from _paragraph_events(
                [b for b in blocks if isinstance(b, Paragraph)],
                nodes,
                checks,
                location,
                node,
            )
            yield "/p", ""
        else:
            for block in blocks:
                if isinstance(block, ListBlock):
                    yield from list_events(
                        block,
                        lambda children: _list_events(
                            children, nodes, checks, location
                        ),
                    )
                elif (
                    isinstance(block, ObjectEmbed)
                    and block.role == "figure"
                    and isinstance(node, Tag)
                    and node.css.match(
                        'li.ltx_item figure.ltx_figure object.ltx_graphics[type="image/svg+xml"][data]'
                    )
                ):
                    # The source image occupies the figure's original list
                    # position. Its owner and URL are checked by LaTeXML.
                    yield "image", block
                else:
                    yield from model_events((block,))


def _check_html_text(
    checks: Checks,
    parent: Tag,
    path: str,
    addresses: dict[int, str],
    by_path: BlockPositions,
    positions: dict[int, int],
    resource: Resource,
    targets: XmlTargets,
) -> None:
    """Compare consecutive bare inlines at their actual position between block siblings."""
    siblings = {
        id(child): addresses[id(child)]
        for child in parent.find_all(recursive=False)
        if not text_inline(child)
    }
    actual = [
        (i, positions.get(id(block), n), section, block)
        for i, n, section, block in by_path.get(path, ())
        if isinstance(block, Paragraph)
    ]
    cursor = 0
    previous = (-1, -1)
    where = resource.resource_id + path
    events = source_events(parent, resource.url, targets=targets, slots=siblings)
    for divider, group in groupby(events, lambda pair: pair[0] == "object_slot"):
        if divider:
            for _, key in group:
                # A native block between two runs fixes their relative reading positions.
                for i, _, section, block in by_path.get(key, ()):
                    if id(block) not in positions:
                        continue
                    order = (i, positions[id(block)])
                    if cursor:
                        checks.check(
                            "G2",
                            order > actual[cursor - 1][:2],
                            "block_order_changed",
                            resource.resource_id + key,
                            section.section_id or "",
                        )
                    previous = order
            continue
        raw = list(group)
        if not normalized(raw):
            continue
        source = f"{where}:inline[{cursor}]"
        if cursor == len(actual):
            checks.issue("G1", "source_unclaimed", source)
            checks.issue("G2", "block_missing", source)
            continue
        i, n, section, block = actual[cursor]
        cursor += 1
        target = f"{section.section_id}/{n}"
        checks.check("G2", (i, n) > previous, "block_order_changed", source, target)
        checks.check(
            "G2",
            inside_source(block.source, block.content),
            "inline_source_mismatch",
            source,
            target,
        )
        check_content(
            checks,
            source,
            target,
            raw,
            model_events(block.content),
            source_url=resource.url,
        )
    for _, n, section, _ in actual[cursor:]:
        checks.issue("G2", "block_duplicated", where, f"{section.section_id}/{n}")


_XML_INTERRUPTS = {
    "display",
    "display-equation",
    "formula",
    "table-wrap",
    "fig",
    "list",
    "disp-formula",
    "supplementary-material",
    "table",
    "figure",
}


def _interrupted(node: Node) -> bool:
    if isinstance(node, Element):
        return any(name(child) in _XML_INTERRUPTS for child in node)
    return bool(
        node.find(is_source_display)
        or node.find(["ul", "ol", "dl", "table", "figure", "pre"])
        or node.find(
            class_=["tableWrap", "fig-section", "table-wrap", "html-disp-formula-info"]
        )
    )


def _float_id(path: str, nodes: dict[str, Node]) -> str:
    if "/floats[" in path:
        for p in (path, *_ancestors(path)):
            native = nodes.get(p)
            if native is not None and name(native) in {"table", "figure"}:
                return str(native.get("id", ""))
    return ""


def _check_ce_insertions(
    checks: Checks,
    node: Element,
    fact: Fact,
    pieces: list[tuple[int, int, Section, Segment]],
    resource: Resource,
    targets: XmlTargets,
    addresses: dict[int, str],
    slots: dict[int, str],
) -> None:
    """Read a CE paragraph's text runs around separately labelled notes or statements."""
    inserted = {slots[id(c)]: c for c in node if id(c) in slots}
    events = source_events(node, resource.url, targets=targets, slots=slots)
    expected = []
    for divider, run in groupby(events, lambda pair: pair[0] == "object_slot"):
        if not divider:
            text_run = list(run)
            if normalized(text_run):
                expected.append((fact.source.node_path, None, text_run))
            continue
        for _, path in run:
            element = inserted[path]
            note = path if name(element) == "footnote" else None
            prefix = []
            for child in element:
                if note and name(child) == "label":
                    prefix = [("text", text(child) + " ")]
                    continue
                inline = source_events(child, resource.url, targets=targets)
                expected.append((addresses[id(child)], note, [*prefix, *inline]))
                prefix = []

    scope = pieces[0][2].source_scope_id
    checks.check(
        "G4",
        [p for p, _, _ in expected] == [b.source.node_path for _, _, _, b in pieces],
        "block_boundary_lost",
        fact.location,
        scope,
    )
    for (path, note, original), (_, n, section, block) in zip(
        expected, pieces, strict=False
    ):
        target = f"{section.section_id}/{n}"
        checks.check(
            "G2",
            inside_source(fact.source, (block,)),
            "inline_source_mismatch",
            path,
            target,
        )
        checks.check(
            "G4",
            section.kind == "back_matter" and section.source_selector == note
            if note
            else section.source_scope_id == scope,
            "section_owner_mismatch",
            path,
            target,
        )
        check_content(
            checks,
            path,
            target,
            original,
            model_events(block.content) if isinstance(block, Paragraph) else (),
            source_url=resource.url,
        )


def _check_mixed_paragraph(
    checks: Checks,
    node: Node,
    fact: Fact,
    article: ArticleModel,
    nodes: dict[str, Node],
    resource: Resource,
    targets: XmlTargets,
    addresses: dict[int, str],
    ce_insertions: dict[int, str],
) -> tuple[int, int, Section] | None:
    """Match an interrupted source paragraph, including every block between its text runs."""
    path = fact.source.node_path
    source = fact.location
    slots: dict[int, str] = {}
    note_paths: tuple[str, ...] = ()
    mirrors = []
    if isinstance(node, Element):
        # The callout remains in the paragraph. The separate Notes paragraphs
        # at these same source paths were checked by _check_copernicus_notes.
        note_paths = tuple(
            addresses[id(child)] for child in node if child in targets.note_markers
        )
        slots = {
            id(child): addresses[id(child)]
            for child in node
            if name(child) in _XML_INTERRUPTS
        }
    else:
        for child in node.find_all(recursive=False):
            if child.css.match(".fig-modal"):
                # The figure check compares this copy's components to the
                # adjacent original. The modal is not a second body location.
                if child.find_previous_sibling(class_="fig-section"):
                    mirrors.append(child)
            elif child.css.match(
                "ul, ol, table, figure, .fig-section, .table-wrap, .tableWrap, .html-array_table-scroll"
            ) or child.css.match(".bodyCssRoot div.p > div.figure[id]:has(> figure)"):
                slots[id(child)] = addresses[id(child)]
    pieces = [
        (i, n, section, block)
        for i, section in enumerate(article.sections)
        for n, block in enumerate(section.segments)
        if block.source.resource_id == resource.resource_id
        and not block.source.node_path.startswith(note_paths)
        and (
            block.source.node_path == path
            or block.source.node_path.startswith(path + "/")
        )
    ]
    if not pieces:
        checks.issue("G1", "source_unclaimed", source)
        checks.issue("G2", "block_missing", source)
        return None
    i, n, section, _ = pieces[0]
    target = f"{section.section_id}/{n}"
    if ce_insertions and isinstance(node, Element):
        _check_ce_insertions(
            checks, node, fact, pieces, resource, targets, addresses, ce_insertions
        )
        return i, n, section
    # The original paragraph can own a definition stored in the XML floats
    # section. Only its explicitly named target may interrupt this sequence.
    allowed = (
        {
            key
            for anchor in node
            if name(anchor) == "float-anchor"
            for key in anchor.get("refid", "").split()
        }
        if isinstance(node, Element)
        else set()
    )
    gaps = set(range(n, pieces[-1][1])) - {position for _, position, _, _ in pieces}
    checks.check(
        "G4",
        all(si == i for si, _, _, _ in pieces)
        and all(
            _float_id(section.segments[k].source.node_path, nodes) in allowed
            for k in gaps
        ),
        "block_boundary_lost",
        source,
        target,
    )
    blocks = [b for _, _, _, b in pieces]
    for block in blocks:
        element = nodes.get(block.source.node_path)
        if (
            isinstance(block, ListBlock)
            and element is not None
            and name(element) in {"ul", "ol", "list"}
            and id(element) in slots
        ):
            children = (
                element.find_all(recursive=False)
                if isinstance(element, Tag)
                else element
            )
            checks.check(
                "G4",
                len(block.items)
                == sum(name(c) in {"list-item", "li"} for c in children),
                "block_boundary_lost",
                source,
                target,
            )
            continue
        checks.check(
            "G2",
            inside_source(fact.source, (block,)),
            "inline_source_mismatch",
            source,
            target,
        )
    check_content(
        checks,
        source,
        target,
        source_events(
            node, resource.url, targets=targets, slots=slots, omit=tuple(mirrors)
        ),
        _paragraph_events(blocks, nodes, checks, source, node, tuple(slots.values())),
        source_url=resource.url,
    )
    return i, n, section


def _check_copernicus_notes(
    checks: Checks,
    resource: Resource,
    paths: dict[Element, str],
    targets: XmlTargets,
    by_path: BlockPositions,
) -> None:
    notes = (
        (note, path)
        for note, path in paths.items()
        if name(note) == "fn" and "/body[" in path
    )
    for index, (note, path) in enumerate(notes, 1):
        if "/table-wrap[" in path or "/table[" in path:
            continue
        marker = next(
            (text(n) for n in note if name(n) == "label" and text(n)),
            (note.get("symbol") or "").strip() or str(index),
        )
        targets.note_markers[note] = marker
        destinations = by_path[path]
        checks.check(
            "G4",
            len(destinations) == 1
            and isinstance(destinations[0][-1], Paragraph)
            and list(model_events(destinations[0][-1].content))[:3]
            == [("sup", ""), ("text", marker), ("/sup", "")],
            "footnote_marker_mismatch",
            resource.resource_id + path,
            "notes",
        )
        for paragraph in note:
            if name(paragraph) != "p":
                continue
            note_matches = by_path[paths[paragraph]]
            note_source = resource.resource_id + paths[paragraph]
            if len(note_matches) != 1 or not isinstance(note_matches[0][-1], Paragraph):
                checks.issue("G2", "block_missing", note_source, "notes")
                continue
            checks.check(
                "G4",
                bool(
                    destinations
                    and destinations[0][0] == note_matches[0][0]
                    and destinations[0][1] < note_matches[0][1]
                ),
                "section_owner_mismatch",
                note_source,
                "notes",
            )
            check_content(
                checks,
                note_source,
                "notes",
                source_events(paragraph, resource.url, targets=targets),
                model_events(note_matches[0][-1].content),
                source_url=resource.url,
            )


def _check_jats_hierarchy(
    checks: Checks,
    resource: Resource,
    root: Element,
    nodes: dict[str, Node],
    article: ArticleModel,
    source_headings: dict[str, Section],
    section_scopes: dict[str, Section],
) -> None:
    ranks = {key: idx for idx, key in enumerate(nodes)}
    prev_rank = -1
    for heading_path, title in sorted(
        source_headings.items(), key=lambda item: item[1].source_order
    ):
        if "/body[" not in heading_path or "/fn[" in heading_path:
            continue
        location = resource.resource_id + heading_path
        target = title.section_id or ""
        rank = ranks[heading_path]
        checks.check("G2", rank > prev_rank, "block_order_changed", location, target)
        prev_rank = rank
        scope = heading_path.rpartition("/")[0]
        parent_scope = scope.rpartition("/")[0]
        while parent_scope and parent_scope not in section_scopes:
            parent_scope = parent_scope.rpartition("/")[0]
        expected_parent = section_scopes.get(parent_scope)
        expected_level = 1 + sum(
            name(nodes[ancestor])
            in {
                "sec",
                "fn",
                "app",
                "fn-group",
                "ack",
                "notes",
                "boxed-text",
                "glossary",
            }
            for ancestor in _ancestors(heading_path)
            if ancestor in nodes
        )
        checks.check(
            "G4",
            title.source_scope_id == scope
            and title.parent_id
            == (expected_parent.section_id if expected_parent else None)
            and title.level == expected_level,
            "section_owner_mismatch",
            location,
            target,
        )
        if (
            name(nodes[scope]) == "sec"
            and not nodes[scope].get("sec-type")
            and isinstance(root, Element)
        ):
            checks.check(
                "G4",
                (title.region, title.kind)
                == _jats_region(
                    nodes[scope], nodes[heading_path], article, root, expected_parent
                ),
                "section_owner_mismatch",
                location,
                target,
            )


def _html_prose(
    checks: Checks,
    resource: Resource,
    provider: str,
    node: Tag,
    fact: Fact,
    article: ArticleModel,
    copies: Counter,
    arxiv_abstract: Tag | None,
) -> bool:
    role = fact.source.role
    if (
        provider == "arxiv"
        and role == "paragraph"
        and arxiv_abstract is not None
        and check_catalogue_title(checks, node, arxiv_abstract, article, fact.location)
    ):
        return False
    # The LaTeXML template compares each equation row and each
    # frontmatter layout cell, not a synthetic formula or list.
    if (
        node.name == "table"
        and provider == "arxiv"
        and role in {"list_item", "formula"}
    ):
        return False
    if (
        provider == "arxiv"
        and "ltx_title_classification" in node.get("class", ())
        and node.get_text(strip=True).casefold() in {"keywords", "pacs"}
        and node.find_parent(class_="ltx_classification")
    ):
        return False
    if provider == "wiley" and node.css.match(
        "section.article-section__abstract > h2 + a.lang[hreflang]:not([href])"
    ):
        code = node["hreflang"]
        if (
            code
            == node.parent.get("lang")
            == node.get("data-lang-of")
            == node.get_text(strip=True)
        ):
            return False
    field = html_owner(node, provider, copies, resource.url)
    if field == "article_doi":
        checks.check(
            "G2",
            node.get_text(strip=True).removeprefix("doi: https://doi.org/").casefold()
            == (article.doi or "").casefold(),
            "metadata_mismatch",
            fact.location,
            "doi",
        )
        return False
    if field == "publication_milestone":
        head, _, date = node.get_text(" ", strip=True).partition(":")
        checks.check(
            "G2",
            any(
                d["source"] == "wiley.publication-history"
                and d["kind"].replace("_", " ") == head.strip().casefold()
                and d["value"] == date.strip()
                for d in article.metadata.publication_dates
            ),
            "metadata_mismatch",
            fact.location,
            "metadata.publication_dates",
        )
        return False
    if field == "keyword":
        if provider == "wiley" and (badge := node.select_one("a.badge-type")):
            expected_term = normalized(source_events(badge))
            valid_term = (
                sum(
                    normalized(markdown_events(term)) == expected_term
                    for term in article.metadata.keywords
                )
                == 1
            )
        else:
            valid_term = _key(public_field(text(node)), literal_entities=True) in {
                _key(term, literal_entities=True) for term in article.metadata.keywords
            }
        checks.check(
            "G2",
            valid_term,
            "metadata_mismatch",
            fact.location,
            "metadata.keywords",
        )
        return False
    if field == "article_title":
        if provider == "elsevier":
            node = node.find(class_="title-text") or node
        checks.check(
            "G2",
            title_matches(node, article.metadata.title, arxiv_abstract)
            if provider == "arxiv"
            else public_field(article_title(node)).casefold()
            == _key(article.metadata.title, literal_entities=True),
            "metadata_mismatch",
            fact.location,
            "metadata.title",
        )
        return False
    return field == "prose"


def _list_label(
    node: Node, parent_node: Node, provider: str
) -> tuple[bool, str, Tag | None]:
    ordered = name(parent_node) in {"ol", "ordered-list"} or parent_node.get(
        "list-type"
    ) in {"ordered", "order"}
    printed = None
    if isinstance(node, Element):
        marker = next((text(n) for n in node if name(n) == "label"), "")
    else:
        marker = ""
        if ordered and isinstance(parent_node, Tag):
            nearest = (
                node
                if node.has_attr("value")
                else node.find_previous_sibling("li", value=True)
            )
            first = nearest.get("value") if nearest else parent_node.get("start")
            if first is not None:
                extra = len(node.find_previous_siblings("li")) - (
                    len(nearest.find_previous_siblings("li")) if nearest else 0
                )
                marker = str(int(first) + extra) + "."
        if (
            provider == "springer"
            and ordered
            and "u-list-style-none" in parent_node.get("class", ())
            and (
                printed := node.select_one(
                    ":scope > span.u-custom-list-number:first-child"
                )
            )
        ):
            marker = text(printed)
        if provider == "arxiv" and (
            printed := node.select_one(":scope > .ltx_tag_item")
        ):
            marker = arxiv_list_label(printed, ordered)
            if not marker and printed.select_one(".ltx_graphics"):
                printed = None
        if node.get("role") == "listitem" and isinstance(parent_node, Tag):
            labels = [
                n
                for n in parent_node.select('[role="listitem"] > .label')
                if n.find_parent(attrs={"role": "list"}) is parent_node
            ]
            ordered = len(labels) == sum(
                child.find_parent(attrs={"role": "list"}) is parent_node
                for child in parent_node.select('[role="listitem"]')
            ) and all(re.fullmatch(r"\(?\d+[.)]?", text(label)) for label in labels)
            printed = node.find(class_="label", recursive=False)
            if printed and text(printed) != "•":
                marker = text(printed)
        if provider == "elsevier" and (
            printed := node.find(class_="list-label", recursive=False)
        ):
            marker = text(printed) if text(printed) != "•" else ""
        if provider == "ieee" and node.get("data-list-item-label"):
            marker = str(node["data-list-item-label"])
        if provider == "wiley" and node.css.match(
            ".article-section__abstract > .article-section__content > ul.rlist.hanging > li"
        ):
            label = node.find("span", class_="number", recursive=False)
            if (
                label
                and node.find(True) is label
                and not label.find(True)
                and text(label) == "•"
                and (following := label.find_next_sibling())
                and following.name == "p"
            ):
                printed = label
        if provider == "iop" and "indices-list" in node.get("class", ()):
            if printed := node.select_one(":scope > .indices-id:first-child"):
                marker = text(printed)
        if provider == "royalsocietypublishing":
            if printed := node.select_one(
                ":scope > span.label.title-label:first-child"
            ):
                marker = text(printed)
        if provider == "ams" and "label-provided" in parent_node.get("class", ()):
            if printed := node.select_one(":scope > span.mr-1:first-child"):
                marker = text(printed)
    return ordered, marker, printed


def _check_list_item(
    checks: Checks,
    resource: Resource,
    provider: str,
    article: ArticleModel,
    node: Node,
    fact: Fact,
    nodes: dict[str, Node],
    by_path: BlockPositions,
    targets: XmlTargets,
    addresses: dict[int, str],
    item_ordinals: Counter[str],
) -> None:
    path = fact.source.node_path
    if (
        isinstance(node, Tag)
        and node.name == "table"
        and check_layout_list(checks, node, path, by_path, resource, targets)
    ):
        return
    parent_path = next(
        (
            p
            for p in _ancestors(path)
            if name(nodes[p]) in {"list", "ordered-list", "itemized-list", "ul", "ol"}
            or nodes[p].get("role") == "list"
        ),
        path.rpartition("/")[0],
    )
    item_index = item_ordinals[parent_path]
    item_ordinals[parent_path] += 1
    # A sibling paragraph between two native items splits the rendered list.
    for _, _, section, listing in by_path[parent_path]:
        if not isinstance(listing, ListBlock):
            continue
        if item_index < len(listing.items):
            target = f"{section.section_id}/list[{item_index}]"
            break
        item_index -= len(listing.items)
    else:
        checks.issue("G2", "block_missing", fact.location, parent_path)
        return
    ordered, marker, printed = _list_label(node, nodes[parent_path], provider)
    actual_marker = (
        listing.explicit_markers[item_index] if listing.explicit_markers else ""
    )
    checks.check(
        "G4",
        listing.ordered == ordered and (actual_marker or "") == marker,
        "block_boundary_lost",
        fact.location,
        target,
    )
    items = listing.items[item_index]
    if isinstance(node, Element) and provider == "elsevier":
        # A float may move into this list item only at its own explicit anchor.
        declared = [e.get("refid") for e in node.iter() if name(e) == "float-anchor"]
        if declared:
            moved: list[str] = []
            local = []
            for part in items:
                origin = part.source.node_path
                if "/floats[" not in origin:
                    local.append(part)
                    continue
                key = _float_id(origin, nodes)
                if not moved or moved[-1] != key:
                    moved.append(key)
            checks.check(
                "G4",
                moved == declared,
                "object_binding_unresolved",
                fact.location,
                target,
            )
            items = tuple(local)
    if (
        isinstance(node, Tag)
        and provider == "mdpi"
        and (wrapper := node.select_one(":scope > .html-table-wrap[id]"))
    ):
        # The native list contains the table preview. Its body lives in
        # the corresponding viewer, outside the list's DOM subtree.
        slot = next(
            (
                i
                for i, b in enumerate(items)
                if isinstance(b, ObjectEmbed)
                and nodes.get(b.source.node_path) is wrapper
            ),
            -1,
        )
        table = items[slot] if slot >= 0 else None
        obj = (
            article.object_registry.objects.get(table.object_id)
            if article.object_registry and isinstance(table, ObjectEmbed)
            else None
        )
        parts = tuple((p.part_id, p.source.node_path) for p in obj.parts) if obj else ()
        follows = items[slot + 1 : slot + 1 + len(parts)]
        checks.check(
            "G4",
            bool(
                obj
                and isinstance(table, ObjectEmbed)
                and table.role == "table"
                and parts
                and tuple(
                    (b.part_id, b.source.node_path)
                    for b in follows
                    if isinstance(b, ObjectEmbed)
                    and b.role == "table_body"
                    and b.object_id == table.object_id
                )
                == parts
            ),
            "object_binding_unresolved",
            fact.location,
            target,
        )
        if slot >= 0:
            checks.check(
                "G4",
                slot == len(wrapper.find_previous_siblings()),
                "block_order_changed",
                fact.location,
                target,
            )
            items = items[:slot] + items[slot + 1 + len(parts) :]
            printed = wrapper
    checks.check(
        "G4",
        inside_source(fact.source, items),
        "block_order_changed",
        fact.location,
        target,
    )
    if (
        provider == "plos"
        and isinstance(node, Element)
        and len(node) == 1
        and name(node[0]) == "p"
        and len(node[0]) == 1
        and name(node[0][0]) == "list"
        and not (node[0][0].tail or "").strip()
        and len(items) == 2
        and isinstance(items[0], Paragraph)
        and isinstance(items[1], ListBlock)
        and nodes.get(items[0].source.node_path) is node[0]
        and nodes.get(items[1].source.node_path) is node[0][0]
    ):
        # JATS permits the final list inside the introductory paragraph.
        # The model represents it as a sibling within that same list item.
        check_content(
            checks,
            fact.location,
            target,
            source_events(node, resource.url, targets=targets),
            [
                ("p", ""),
                *model_events(items[0].content),
                *_list_events(items[1:], nodes, checks, fact.location),
                ("/p", ""),
            ],
            source_url=resource.url,
        )
        return
    if (
        provider == "elsevier"
        and isinstance(node, Tag)
        and article.object_registry
        and node.select_one(".list-content :is(figure,.tables)")
    ):
        check_list_objects(
            checks,
            resource,
            fact.location,
            target,
            node,
            addresses,
            article.object_registry,
            items,
            printed,
            targets,
            lambda group: _list_events(group, nodes, checks, fact.location),
        )
        return
    if (
        provider == "arxiv"
        and isinstance(node, Tag)
        and printed
        and (
            paragraph := node.select_one(
                ":scope > .ltx_tag_item:first-child + .ltx_para:last-child"
                " > img.ltx_graphics:first-child + p.ltx_p:last-child"
            )
        )
        and not any(
            t.strip() for t in paragraph.parent.find_all(string=True, recursive=False)
        )
    ):
        # A status image precedes the item's prose inside a common wrapper.
        # These are two blocks and the bullet is a separate native marker.
        group = paragraph.parent
        image = paragraph.find_previous_sibling()
        checks.check(
            "G4",
            len(items) == 2
            and all(isinstance(part, Paragraph) for part in items)
            and items[0].source.node_path == addresses[id(group)]
            and items[1].source.node_path == addresses[id(paragraph)]
            and len(items[0].content) == 1
            and isinstance(items[0].content[0], ObjectEmbed)
            and items[0].content[0].source.node_path == addresses[id(image)],
            "block_boundary_lost",
            fact.location,
            target,
        )
        check_content(
            checks,
            fact.location,
            target,
            [
                ("p", ""),
                *source_events(group, resource.url, targets=targets, omit=paragraph),
                ("/p", ""),
                ("p", ""),
                *source_events(paragraph, resource.url, targets=targets),
                ("/p", ""),
            ],
            _list_events(items, nodes, checks, fact.location),
            source_url=resource.url,
        )
        return
    if (
        provider == "arxiv"
        and isinstance(node, Tag)
        and node.select_one(":scope > figure.ltx_table")
    ):
        from .fidelity_templates import latexml_grid

        slots = {}
        notes = {}
        for table in node.select(":scope > figure.ltx_table"):
            for part in table.find_all(recursive=False):
                if part.name == "figcaption" and part.select_one(".ltx_tag_table"):
                    slots[id(part)] = addresses[id(table)]
                    notes[addresses[id(table)]] = [
                        addresses[id(content)]
                        for content in table.select(
                            ".ltx_td .ltx_role_footnote .ltx_note_content"
                        )
                    ]
                elif (
                    (grid := part.select_one("span.ltx_tabular"))
                    and latexml_grid(grid)
                    and text(part) == text(grid)
                ):
                    slots[id(part)] = addresses[id(grid)]
        if slots:
            # The caption and grid are distinct occurrences of one numbered
            # table. Check each position among the item's other blocks.
            def expected():
                for kind, value in source_events(
                    node, resource.url, targets=targets, omit=printed, slots=slots
                ):
                    yield kind, value
                    if kind == "object_slot":
                        for note in notes.get(value, ()):
                            yield "object_slot", note

            events = (
                ("object_slot", value.source.node_path)
                if isinstance(value, ObjectEmbed)
                and value.role in {"table", "table_body", "note"}
                else (kind, value)
                for kind, value in _list_events(items, nodes, checks, fact.location)
            )
            check_content(
                checks,
                fact.location,
                target,
                expected(),
                events,
                source_url=resource.url,
            )
            return
    check_content(
        checks,
        fact.location,
        target,
        source_events(node, resource.url, targets=targets, omit=printed),
        _list_events(items, nodes, checks, fact.location),
        source_url=resource.url,
    )


def _check_formula_block(
    checks: Checks,
    resource: Resource,
    node: Node,
    fact: Fact,
    paths: dict[Element, str],
    by_path: BlockPositions,
) -> None:
    path = fact.source.node_path
    if (
        isinstance(node, Tag)
        and node.css.match("table.formula")
        and resource.url.startswith("https://www.the-innovation.org/article/doi/")
    ):
        row = path + "/tr[1]"
        records = [
            (section, n, block.content)
            for _, n, section, block in by_path[row]
            if isinstance(block, Paragraph) and block.source.role == "equation"
        ]
        if len(records) != 1:
            checks.issue(
                "G2", "block_duplicated" if records else "block_missing", fact.location
            )
            return
        section, n, content = records[0]
        target = f"{section.section_id}/{n}"
        label = node.select_one("td.order-number")
        if len(content) != (2 if label else 1) or not isinstance(
            content[0], MathInline
        ):
            checks.issue("G2", "inline_semantics_lost", fact.location, target)
            return
        expression = content[0]
        original = Tag(name="tex-math")
        original.string = node.select_one("td > p.disp_formula").get_text(strip=True)
        check_formula(checks, original, expression, source=fact.location, target=target)
        checks.check(
            "G4",
            expression.display
            and expression.source
            == SourceRef(resource.resource_id, row + "/td[1]/p[1]", "formula")
            and (
                not label
                or (
                    isinstance(content[1], Text)
                    and content[1].source
                    == SourceRef(resource.resource_id, row + "/td[2]", "formula_label")
                    and content[1].value == label.get_text(strip=True)
                )
            ),
            "formula_label_mismatch",
            fact.location,
            target,
        )
        return
    if isinstance(node, Tag) and node.name == "tex-math":
        # IEEE also emits a bare TeX element between two section blocks.
        expressions = [
            (section, n, item)
            for key in (path, path.rpartition("/")[0])
            for _, n, section, block in by_path[key]
            if isinstance(block, Paragraph)
            for item in block.content
            if isinstance(item, MathInline) and item.source.node_path == path
        ]
        checks.check(
            "G2",
            len(expressions) == 1,
            "block_duplicated" if expressions else "block_missing",
            fact.location,
        )
        for section, n, expression in expressions:
            check_formula(
                checks,
                node,
                expression,
                source=fact.location,
                target=f"{section.section_id}/{n}",
            )
        return
    units: Iterator[tuple[Node, str, str]]
    if isinstance(node, Element):
        units = ((unit, paths[unit], number) for unit, number in display_units(node))
    else:
        label = node.select_one(
            ":scope > .label, :scope > label, .disp_formula_label_div, .inline-equation__label"
        )
        units = iter(((node, path, text(label) if label else ""),))
    _check_display(checks, units, by_path, resource.resource_id)


def _check_heading(
    checks: Checks,
    resource: Resource,
    provider: str,
    node: Node,
    fact: Fact,
    nodes: dict[str, Node],
    targets: XmlTargets,
    source_headings: dict[str, Section],
    owners: dict[str, Section],
) -> None:
    path = fact.source.node_path
    heading_section = source_headings.get(path)
    if not heading_section:
        if name(node) == "title" and "/ref-list[" in path:
            return
        checks.issue("G2", "block_missing", fact.location, "article.sections")
        return
    section = heading_section
    if (
        provider == "wiley"
        and isinstance(node, Tag)
        and node.css.match(
            "#pane-pcw-details .info-tab-wrapper > :is(.details,.research-funding) > h3.info-header"
        )
    ):
        checks.check(
            "G4",
            (section.parent_id, section.level, section.source_heading_level)
            == (None, 2, 3),
            "section_owner_mismatch",
            fact.location,
            section.section_id or "",
        )
    if (
        provider == "arxiv"
        and isinstance(node, Tag)
        and node.css.match(
            "article.ltx_document > div.ltx_keywords > .ltx_title_keywords"
        )
    ):
        # This heading labels one field, not later unheaded article paragraphs.
        checks.check(
            "G4",
            section.kind == "front_matter" and section.parent_id is None,
            "section_owner_mismatch",
            fact.location,
            section.section_id or "",
        )
        owners[path.rpartition("/")[0]] = section
    else:
        owners[fact.owner] = section
    expected = heading_events(node, resource.url, targets)
    if isinstance(node, Element):
        label = next(
            (
                c
                for c in nodes[path.rpartition("/")[0]]
                if name(c) == "label" and text(c)
            ),
            None,
        )
        if label is not None:
            expected = [
                *source_events(label, resource.url, targets=targets),
                ("text", " "),
                *expected,
            ]
    check_content(
        checks,
        fact.location,
        section.section_id or "",
        expected,
        model_events(section.rich_heading),
        source_url=resource.url,
    )


def _check_code(
    checks: Checks,
    node: Node,
    fact: Fact,
    nodes: dict[str, Node],
    block: CodeBlock,
    target: str,
) -> None:
    sources = (block.source, *block.continuations)
    raw = []
    for source in sources:
        original = nodes.get(source.node_path)
        if isinstance(original, Element) and name(original) == "p":
            raw.append(
                "".join(
                    "\n" if name(child) == "break" else "".join(child.itertext())
                    for child in original
                )
            )
        elif original is node:
            raw.append(fact.value)
    checks.check(
        "G2",
        len(raw) == len(sources) and "\n".join(raw) == block.text,
        "inline_semantics_lost",
        fact.location,
        target,
    )


def _check_xml_mixed(
    checks: Checks,
    resource: Resource,
    node: Element,
    fact: Fact,
    paths: dict[Element, str],
    by_path: BlockPositions,
    raw_text: dict[SourceRef, list[tuple[str, str]]],
    target: str,
) -> None:
    path = fact.source.node_path
    for t in node.iter():
        if name(t) == "display":
            label = ""
            for element in t:
                if name(element) == "math":
                    _check_display(
                        checks,
                        iter([(element, paths[element], label)]),
                        by_path,
                        resource.resource_id,
                    )
                label = (
                    text(element)
                    if name(element) == "label" and not (element.tail or "").strip()
                    else ""
                )
            continue
        if t is node or name(t) not in {
            "disp-formula",
            "display-equation",
            "formula",
        }:
            continue
        _check_display(
            checks,
            ((unit, paths[unit], number) for unit, number in display_units(t)),
            by_path,
            resource.resource_id,
        )
    for member in [node, *node]:
        value = member.text if member is node else member.tail
        if value and value.strip():
            key = path if member is node else paths[member]
            raw_source = SourceRef(
                resource.resource_id,
                key,
                "text" if member is node else "tail",
            )
            values = raw_text.get(raw_source, ())
            checks.check(
                "G2",
                len(values) == 1
                and " ".join(values[0][1].split()) == " ".join(value.split()),
                "inline_semantics_lost",
                fact.location,
                target,
            )


def _check_paragraph(
    checks: Checks,
    resource: Resource,
    provider: str,
    node: Node,
    fact: Fact,
    nodes: dict[str, Node],
    by_path: BlockPositions,
    targets: XmlTargets,
    block: Paragraph,
    i: int,
    n: int,
    target: str,
) -> None:
    embedded_list = (
        node.find(attrs={"role": "list"}, recursive=False)
        if isinstance(node, Tag) and provider == "pnas"
        else None
    )
    if embedded_list:
        # Compare each list item separately and require the list immediately after the introduction.
        following = next(
            (
                b
                for si, bi, _, b in by_path.get(
                    next(
                        (k for k, v in nodes.items() if v is embedded_list),
                        "",
                    ),
                    (),
                )
                if si == i and bi == n + 1
            ),
            None,
        )
        checks.check(
            "G4",
            isinstance(following, ListBlock)
            and len(following.items)
            == len(embedded_list.find_all(attrs={"role": "listitem"}, recursive=False)),
            "block_boundary_lost",
            fact.location,
            target,
        )
    prefix = contributor_prefix(node) if isinstance(node, Tag) else []
    if (
        provider == "ams"
        and isinstance(node, Tag)
        and node.css.match(".footnoteGroup .footnote > :is(.label,label) + p")
        and (marker := node.find_previous_sibling())
    ):
        # The source label precedes its paragraph. Check both halves at
        # their original locations, including the return link.
        checks.check(
            "G2",
            bool(block.content)
            and nodes.get(block.content[0].source.node_path) is marker
            and inside_source(block.content[0].source, block.content[:1])
            and inside_source(fact.source, block.content[1:]),
            "inline_source_mismatch",
            fact.location,
            target,
        )
        prefix = [
            ("sup", ""),
            *source_events(marker, resource.url, targets=targets),
            ("/sup", ""),
        ]
    elif not prefix:
        checks.check(
            "G2",
            inside_source(fact.source, block.content),
            "inline_source_mismatch",
            fact.location,
            target,
        )
    check_content(
        checks,
        fact.location,
        target,
        [
            *prefix,
            *source_events(node, resource.url, targets=targets, omit=embedded_list),
        ],
        model_events(block.content),
        source_url=resource.url,
    )


def _royal_statement_tails(checks, root, addresses, source_headings):
    """Read the explicit section parent of wrappers following a statement."""
    tails = {}
    for statement in root.select(
        ".article-section-wrapper[id][data-section-parent-id] > .statement"
    ):
        wrapper = statement.parent
        title = wrapper.parent.find_previous_sibling()
        if (
            not title
            or not title.css.match("h4.formalstatement-title[id]")
            or wrapper["id"] != f"{title['id']}-content"
        ):
            continue
        parent_id = wrapper["data-section-parent-id"]
        parent = root.find("h3", id=parent_id, class_="section-title")
        if not parent or not (owner := source_headings.get(addresses[id(parent)])):
            continue
        path = addresses[id(title)]
        child = source_headings.get(path)
        checks.check(
            "G4",
            bool(child and child.parent_id == owner.section_id),
            "section_owner_mismatch",
            path,
            owner.section_id,
        )
        for sibling in wrapper.find_next_siblings(
            class_="article-section-wrapper",
            attrs={"data-section-parent-id": parent_id},
        ):
            for paragraph in sibling.find_all("p", recursive=False):
                tails[addresses[id(paragraph)]] = owner
    return tails


def check_document(
    checks: Checks,
    resource: Resource,
    root: Node,
    nodes: dict[str, Node],
    article: ArticleModel,
    observed: Observation,
    *,
    targets: XmlTargets,
    resolver_metadata: dict[str, Any] | None = None,
    arxiv_abstract: Tag | None = None,
) -> None:
    if resource.resource_id != "primary":
        if (
            resource.resource_id == "landing.html"
            and article.object_registry
            and article.object_registry.provider == "innovation"
        ):
            check_publisher_fields(
                checks, "innovation", nodes, article, resource, targets
            )
        return
    from .markdown_evidence import check_reference_fields

    check_reference_fields(checks, article)
    if article.object_registry and article.object_registry.provider == "mdpi":
        bind_lazy_displays(checks, nodes, targets)
    object_fields = check_object_fields(
        checks, resource, nodes, article.object_registry, targets
    )
    addresses = {id(node): path for path, node in nodes.items()}
    paths = {node: path for path, node in nodes.items() if isinstance(node, Element)}
    raw_text = defaultdict(list)
    text_orders = {}
    previous_text: dict[str, tuple[int, int]] = {}
    checked_runs: set[str] = set()
    by_path: BlockPositions = defaultdict(list)
    sections = {s.section_id: s for s in article.sections}
    checks.check(
        "G4",
        len(sections) == len(article.sections) and None not in sections,
        "section_owner_mismatch",
        "primary",
        "sections",
    )
    source_headings: dict[str, Section] = {}
    section_scopes: dict[str, Section] = {}
    jats = isinstance(root, Element) and name(root) == "article"
    seen_refs = set()
    top_positions = {
        id(block): n
        for section in article.sections
        for n, block in enumerate(section.segments)
    }
    # A list item's paragraph and its following top-level paragraph share
    # a reading order, even though only the latter has a top-level index.
    reading_positions: dict[int, int] = {}
    for i, section in enumerate(article.sections):
        target = section.section_id or f"sections[{i}]"
        scope = resource.resource_id + (section.source_scope_id or "")
        checks.check(
            "G4",
            bool(
                section.source_scope_id and section.region and section.source_order == i
            ),
            "section_owner_mismatch",
            source=scope,
            target=target,
        )
        if section.continuation_of:
            parent = sections.get(section.continuation_of)
            checks.check(
                "G4",
                bool(
                    parent
                    and parent.source_order < i
                    and section.kind == parent.kind
                    and section.parent_id == parent.parent_id
                    and section.source_scope_id == parent.source_scope_id
                ),
                "section_owner_mismatch",
                source=scope,
                target=target,
            )
        if section.parent_id:
            parent = sections.get(section.parent_id)
            checks.check(
                "G4",
                bool(parent and parent.source_order < i),
                "section_owner_mismatch",
                source=scope,
                target=target,
            )
        if (
            jats
            and section.source_scope_id.startswith("/article[1]/")
            and not section.continuation_of
        ):
            section_scopes[section.source_scope_id] = section
        for offset, item in enumerate(walk_content(section.segments)):
            if isinstance(item, (CodeBlock, ListBlock, Paragraph, ObjectEmbed)):
                reading_positions[id(item)] = offset
            if isinstance(item, Text):
                raw_text[item.source].append((target, item.value))
                text_orders[item.source] = (i, offset)
        for item in walk_content(section.rich_heading):
            if item.source.role == "generated_heading":
                continue
            key = item.source.node_path
            while key:
                candidate = nodes.get(key)
                if candidate is not None and (
                    name(candidate)
                    in {"title", "section-title", "h1", "h2", "h3", "h4", "h5", "h6"}
                    or (
                        isinstance(candidate, Tag)
                        and article.object_registry
                        and article.object_registry.provider == "oxfordacademic"
                        and candidate.css.match("section.abstract > .sec > div.title")
                    )
                ):
                    if key in source_headings and source_headings[key] is not section:
                        checks.issue(
                            "G2", "block_duplicated", resource.resource_id + key, target
                        )
                    source_headings[key] = section
                    break
                key = key.rpartition("/")[0]
        for n, block in enumerate(_blocks(section)):
            if block.source.resource_id == resource.resource_id:
                path = block.source.node_path
                if block.source in seen_refs:
                    checks.issue(
                        "G2", "block_duplicated", resource.resource_id + path, target
                    )
                seen_refs.add(block.source)
                by_path[path].append((i, n, section, block))
                if isinstance(block, CodeBlock):
                    for continuation in block.continuations:
                        by_path[continuation.node_path].append((i, n, section, block))
    _metadata(
        checks,
        article,
        observed,
        root,
        resolver_metadata or {},
        nodes,
        resource.url,
        by_path,
        paths,
        targets,
        source_headings,
        arxiv_abstract,
    )
    if jats:
        check_jats_materials(checks, article, paths, resource, targets)
    if article.object_registry and article.object_registry.provider == "copernicus":
        _check_copernicus_notes(checks, resource, paths, targets, by_path)
    if jats:
        assert isinstance(root, Element)
        _check_jats_hierarchy(
            checks, resource, root, nodes, article, source_headings, section_scopes
        )
    provider = article.object_registry.provider if article.object_registry else ""
    copies = (
        panel_copies(root)
        if isinstance(root, Tag) and provider in {"science", "pnas"}
        else Counter()
    )
    if isinstance(root, Tag):
        object_fields.update(
            check_publisher_fields(checks, provider, nodes, article, resource, targets)
        )
        if provider == "arxiv":
            from .latexml import check_section_owners

            check_section_owners(checks, root, addresses, source_headings)
        if provider == "wiley":
            object_fields.update(
                check_wiley_byline(checks, nodes, article, resource, targets)
            )
        if provider == "elsevier":
            check_panel(checks, root, resource, article, nodes)
        check_citations(checks, resource, nodes, article, provider, targets)
    statement_tails = (
        _royal_statement_tails(checks, root, addresses, source_headings)
        if provider == "royalsocietypublishing" and isinstance(root, Tag)
        else {}
    )
    if provider == "rsc" and isinstance(root, Tag):
        # Each unheaded biography follows its portrait in the same source group.
        for caption in root.select(
            ".backacknowledgements-title + div > .article-section-wrapper "
            "> .fig-graphic[id] + .caption.graphic-caption"
        ):
            card = caption.parent
            bio = card.find_next_sibling()
            key = card.get("data-section-parent-id")
            if not (
                key
                and key != "0"
                and not root.find(id=key)
                and bio
                and bio.get("data-section-parent-id") == key
                and bio.find("p", recursive=False)
            ):
                continue
            location = addresses[id(caption.find_previous_sibling())]
            portraits = [
                obj
                for obj in article.object_registry.objects.values()
                if obj.kind == "figure"
                and any(o.source.node_path == location for o in obj.origins)
            ]
            owner = (
                sections.get(portraits[0].section_id) if len(portraits) == 1 else None
            )
            checks.check(
                "G4",
                bool(
                    owner
                    and owner.kind == portraits[0].region == "back_matter"
                    and not (owner.heading or owner.parent_id or owner.continuation_of)
                    and owner.source_selector
                    and root.select_one(owner.source_selector) is card
                ),
                "section_owner_mismatch",
                resource.resource_id + location,
                "article.sections",
            )
            if owner:
                for p in bio.find_all("p", recursive=False):
                    statement_tails[addresses[id(p)]] = owner
    owners: dict[str, Section] = {}
    item_ordinals: Counter[str] = Counter()
    previous: dict[str, tuple[int, int]] = {}
    for fact in observed.facts:
        role = fact.source.role
        if role not in {
            "paragraph",
            "code",
            "heading",
            "formula",
            "list_item",
            "text",
            "tail",
        }:
            continue
        path = fact.source.node_path
        if path in object_fields:
            continue
        node = nodes[path]
        if isinstance(node, Tag) and node.find_parent(
            ["nav", "header", "footer", "figure", "table", "figcaption", "form"]
        ):
            continue
        if role != "formula" and isinstance(node, Tag) and node.find_parent("li"):
            continue
        if isinstance(node, Tag) and not _html_prose(
            checks, resource, provider, node, fact, article, copies, arxiv_abstract
        ):
            continue
        if isinstance(node, Element) and any(
            ("/" + tag + "[") in path
            for tag in (
                "fig",
                "caption",
                "ref",
                "table-wrap",
                "table",
                "article-meta",
                "bib-reference",
                "bibliography",
                "further-reading",
            )
        ):
            continue
        if role == "text" and isinstance(node, Tag):
            parent_path = path.rpartition("/")[0] if text_inline(node) else path
            if parent_path not in checked_runs:
                parent_node = nodes[parent_path]
                assert isinstance(parent_node, Tag)
                _check_html_text(
                    checks,
                    parent_node,
                    parent_path,
                    addresses,
                    by_path,
                    top_positions,
                    resource,
                    targets,
                )
                checked_runs.add(parent_path)
            continue
        if role in {"text", "tail"}:
            matches = raw_text.get(fact.source, ())
            if isinstance(node, Element):
                checks.check("G1", bool(matches), "source_unclaimed", fact.location)
                if matches:
                    order = text_orders[fact.source]
                    checks.check(
                        "G2",
                        order > previous_text.get(fact.owner, (-1, -1)),
                        "block_order_changed",
                        fact.location,
                        matches[0][0],
                    )
                    previous_text[fact.owner] = order
                checks.check(
                    "G2",
                    len(matches) == 1
                    and " ".join(matches[0][1].split()) == " ".join(fact.value.split()),
                    "inline_semantics_lost",
                    fact.location,
                    matches[0][0] if matches else "",
                )
            continue
        if role == "list_item":
            _check_list_item(
                checks,
                resource,
                provider,
                article,
                node,
                fact,
                nodes,
                by_path,
                targets,
                addresses,
                item_ordinals,
            )
            continue
        if role == "formula":
            _check_formula_block(checks, resource, node, fact, paths, by_path)
            continue
        if role == "heading":
            _check_heading(
                checks,
                resource,
                provider,
                node,
                fact,
                nodes,
                targets,
                source_headings,
                owners,
            )
            continue
        if (
            provider == "rsc"
            and isinstance(node, Tag)
            and node.css.match(
                ".widget-items > .article-metadata-panel + .article-section-wrapper "
                "> p:first-child"
            )
            and (key := node.parent.get("data-section-parent-id"))
            and key != "0"
            and not root.find(id=key)
            and (
                next_title := node.parent.find_next_sibling(
                    "h2", class_="section-title"
                )
            )
            and (next_section := source_headings.get(addresses[id(next_title)]))
            and by_path.get(path)
        ):
            # The first prose after the graphical abstract has no printed heading.
            opening = by_path[path][0][2]
            checks.check(
                "G4",
                bool(
                    opening.kind == "body"
                    and not (
                        opening.heading or opening.parent_id or opening.continuation_of
                    )
                    and opening.source_selector
                    and root.select_one(opening.source_selector) is node.parent
                    and not next_section.parent_id
                    and opening.level == next_section.level
                ),
                "section_owner_mismatch",
                fact.location,
                opening.section_id,
            )
            owners[fact.owner] = opening
        if (
            isinstance(node, Tag)
            and provider == "science"
            and role == "paragraph"
            and check_statement(
                checks, node, fact.location, by_path[path], targets, resource.url
            )
        ):
            continue
        ce_insertions = {}
        if provider == "elsevier" and role == "paragraph" and isinstance(node, Element):
            ce_insertions = {
                id(child): addresses[id(child)]
                for child in node
                if name(child) in {"enunciation", "footnote"}
            }
        if role == "paragraph" and (ce_insertions or _interrupted(node)):
            first_piece = _check_mixed_paragraph(
                checks,
                node,
                fact,
                article,
                nodes,
                resource,
                targets,
                addresses,
                ce_insertions,
            )
            if isinstance(node, Element):
                _check_xml_mixed(
                    checks, resource, node, fact, paths, by_path, raw_text, path
                )
            if first_piece:
                i, n, section = first_piece
                position = (i, reading_positions[id(section.segments[n])])
                checks.check(
                    "G2",
                    position > previous.get(fact.owner, (-1, -1)),
                    "block_order_changed",
                    fact.location,
                    section.section_id or "",
                )
                previous[fact.owner] = position
                if owner := owners.get(fact.owner):
                    checks.check(
                        "G4",
                        section is owner or section.continuation_of == owner.section_id,
                        "section_owner_mismatch",
                        fact.location,
                        section.section_id or "",
                    )
            continue
        records = by_path[path]
        if not records:
            checks.issue("G1", "source_unclaimed", fact.location, "article.sections")
            checks.issue("G2", "block_missing", fact.location, "article.sections")
            continue
        i, n, section, block = records[0]
        target = f"{section.section_id}/{n}"
        if isinstance(block, CodeBlock) and path != block.source.node_path:
            checks.check(
                "G2", len(records) == 1, "block_duplicated", fact.location, target
            )
            continue
        position = (i, reading_positions[id(block)])
        checks.check(
            "G2",
            position > previous.get(fact.owner, (-1, -1)),
            "block_order_changed",
            fact.location,
            target,
        )
        previous[fact.owner] = position
        if (
            provider == "ams"
            and isinstance(node, Tag)
            and node.name == "p"
            and node.find_parent("app")
            and isinstance(block, Paragraph)
        ):
            first = node.get_text()
            if first.startswith("\u2003"):
                lead = first[: len(first) - len(first.lstrip("\u2003"))]
                checks.check(
                    "G2",
                    bool(block.content)
                    and isinstance(block.content[0], Text)
                    and block.content[0].value.startswith(lead)
                    and not block.content[0].value.startswith(lead + "\u2003"),
                    "inline_semantics_lost",
                    fact.location,
                    target,
                )
        if isinstance(node, Element) and "/supplementary-material[" in fact.owner:
            checks.check(
                "G4",
                section.kind == "supplementary"
                and section.source_scope_id == fact.owner,
                "section_owner_mismatch",
                fact.location,
                target,
            )
        if (
            provider == "tandf"
            and isinstance(node, Tag)
            and node.css.match(".article-relations > .alert-content-other > p[id]")
            and (listing := node.parent.find_next_sibling("ul"))
            and listing.get("aria-labelledby") == node["id"]
        ):
            checks.check(
                "G4",
                section.kind == "front_matter"
                and section.parent_id is None
                and bool(section.source_selector)
                and root.select_one(section.source_selector) is node.parent.parent,
                "section_owner_mismatch",
                fact.location,
                target,
            )
        elif (
            provider == "iop"
            and isinstance(node, Tag)
            and node.css.match(
                ".article-content > .wd-jnl-art-license > .media-body > p"
            )
        ):
            checks.check(
                "G4",
                section.kind == "back_matter"
                and section.parent_id is None
                and bool(section.source_selector)
                and root.select_one(section.source_selector) is node.parent.parent,
                "section_owner_mismatch",
                fact.location,
                target,
            )
        elif (
            provider == "iop"
            and isinstance(node, Tag)
            and node.css.match(
                ".article-content > .wd-jnl-art-info-bottom.article-text > p"
            )
            and (following := node.parent.find_next_sibling())
            and "wd-jnl-art-full-text" in following.get("class", ())
        ):
            # A separate, unheaded publisher notice precedes the full text.
            # The earlier abstract heading belongs to a different panel.
            checks.check(
                "G4",
                bool(
                    section.kind == "front_matter"
                    and section.parent_id is None
                    and section.source_selector
                    and root.select_one(section.source_selector) is node.parent
                ),
                "section_owner_mismatch",
                fact.location,
                target,
            )
        elif owner := statement_tails.get(path) or owners.get(fact.owner):
            checks.check(
                "G4",
                section is owner or section.continuation_of == owner.section_id,
                "section_owner_mismatch",
                fact.location,
                target,
            )
        if isinstance(block, CodeBlock):
            _check_code(checks, node, fact, nodes, block, target)
            continue
        if isinstance(block, Paragraph):
            checks.check(
                "G2", len(records) == 1, "block_duplicated", fact.location, target
            )
            _check_paragraph(
                checks,
                resource,
                provider,
                node,
                fact,
                nodes,
                by_path,
                targets,
                block,
                i,
                n,
                target,
            )

"""JATS front."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from itertools import takewhile

from ..extraction.rich_text import read_blocks, read_inline, source_ref
from ..extraction.source_ledger import local_name
from ..models.schema import Section
from ..models.segments import Inline, Link, Paragraph, Segment, Text, inline_text
from ..publisher_identity import normalize_doi
from ..utils import normalize_text
from ._article_markdown_common import (
    XLINK_TITLE,
    child_text,
    first_child,
    iter_children,
    xml_local_name,
)
from ._article_markdown_jats_blocks import (
    _href,
    _urljoin,
)
from ._jats_blocks import heading as read_title
from ._jats_blocks import section_selector
from ._jats_metadata import _article_meta, _fundref_sponsor, _orcid, _role_uri


def _note_heading(node: ET.Element) -> str:
    if xml_local_name(node.tag) == "ack":
        return "Acknowledgments"
    notes_type = normalize_text(str(node.get("notes-type") or "")).lower()
    known = {
        "dataavailability": "Data availability",
        "codeavailability": "Code availability",
        "authorcontribution": "Author contributions",
        "competinginterests": "Competing interests",
        "financialsupport": "Financial support",
        "reviewstatement": "Review statement",
        "footnotes": "Notes",
    }
    return known.get(notes_type, "")


def _front_sections(
    root: ET.Element, source_url: str, labels: dict[ET.Element, str]
) -> list[Section]:
    meta = _article_meta(root)
    if meta is None:
        return []
    sections: list[Section] = []

    def visit(parent: ET.Element) -> None:
        siblings = iter_children(parent)
        parent_name = local_name(parent)
        for index, node in enumerate(siblings):
            name = local_name(node)
            prev = local_name(siblings[index - 1]) if index else ""
            ref = source_ref(node, "front_matter")
            kind = "front_matter"
            title = ""
            items: list[Inline] = []
            blocks: tuple[Segment, ...] = ()

            def add(field: ET.Element, separator: str = " ", *, items=items) -> None:
                value = read_inline(field, source_url=source_url)
                # A labelled role's content-type can point to the vocabulary
                # itself. Only an explicit term URI identifies that label.
                if (
                    local_name(field) == "role"
                    and (not value or field.get("vocab-term-identifier"))
                    and (uri := _role_uri(field))
                ):
                    role_ref = source_ref(field, "role")
                    value = (Link(role_ref, uri, value or (Text(role_ref, uri),)),)
                if value:
                    if items:
                        items.append(Text(source_ref(field, "separator"), separator))
                    items.extend(value)

            if parent is meta and name in {"abstract", "trans-abstract"}:
                rich = read_title(node, source_url)
                blocks = read_blocks(
                    node,
                    source_url=source_url,
                    xml_blocks={
                        "title": lambda child, out, node=node: (
                            None
                            if child in node
                            else out.extend(read_blocks(child, source_url=source_url))
                        )
                    },
                )
                if blocks:
                    lang = "{http://www.w3.org/XML/1998/namespace}lang"
                    sections.append(
                        Section(
                            inline_text(rich) or "Abstract",
                            2,
                            "abstract",
                            source_selector=section_selector(node),
                            source_scope_id=source_ref(node, "section").node_path,
                            language=node.get(lang)
                            or parent.get(lang)
                            or root.get(lang),
                            segments=blocks,
                            rich_heading=rich,
                        )
                    )
                continue
            if name == "aff" and (parent is meta or parent_name == "contrib-group"):
                title = "" if prev == "aff" else "Affiliations"
                if names := labels.get(node):
                    items.append(Text(ref, names + ":"))
                for part in read_blocks(
                    node,
                    source_url=source_url,
                    xml_blocks={
                        "label": lambda child, out: out.append(
                            Paragraph(source_ref(child, "label"), read_inline(child))
                        )
                    },
                ):
                    if isinstance(part, Paragraph):
                        if items:
                            items.append(Text(ref, " "))
                        items.extend(part.content)
            elif parent_name == "author-notes" and name in {"fn", "corresp"}:
                title = (
                    "Correspondence"
                    if name == "corresp"
                    else {
                        "con": "Author contributions",
                        "conflict": "Competing interests",
                    }.get(node.get("fn-type", ""), "Author notes")
                )
                kind = "back_matter"
                blocks = read_blocks(node, source_url=source_url)
            elif name == "author-comment" and parent_name == "contrib-group":
                title = "Author notes"
                if names := labels.get(node):
                    items.append(Text(ref, names + ":"))
                add(node)
            elif parent_name == "contrib" and name in {
                "role",
                "contrib-id",
                "ext-link",
            }:
                person = labels.get(parent)
                if person:
                    items.append(Text(source_ref(parent, "contributor"), person + ":"))
                if name == "role" and parent.get("contrib-type") == "editor":
                    title = "Editors"
                    add(node)
                elif (
                    name == "role"
                    and parent.get("contrib-type", "author") == "author"
                    and prev != "role"
                ):
                    title = "Author contributions"
                    kind = "back_matter"
                    for i, role in enumerate(
                        takewhile(lambda n: local_name(n) == "role", siblings[index:])
                    ):
                        add(role, ", " if i else " ")
                elif name == "ext-link" or node.get("contrib-id-type") == "orcid":
                    if not (identifier := _orcid(node)):
                        continue
                    dest, bare = identifier
                    if items:
                        items.append(Text(ref, " "))
                    items.append(Link(ref, dest, (Text(ref, "ORCID " + bare),)))
                else:
                    continue
            elif name == "alt-title" and parent_name == "title-group":
                title = (
                    "Running title"
                    if node.get("alt-title-type") == "running-head"
                    else "Alternative title"
                )
                add(node)
            elif parent is meta and name == "related-article":
                title = node.get(XLINK_TITLE) or "Related article"
                add(node)
                if href := _href(node):
                    target = (
                        "https://doi.org/" + normalize_doi(href)
                        if node.get("ext-link-type") == "doi" and href.startswith("10.")
                        else _urljoin(source_url, href)
                    )
                    items = [Link(ref, target, tuple(items) or (Text(ref, href),))]
            elif name == "award-group" and parent_name == "funding-group":
                title = "Funding"
                kind = "back_matter"
                for child in node:
                    add(child)
            elif name == "funding-statement" or (
                parent is meta and name == "contract-sponsor"
            ):
                title = "Funding"
                kind = "back_matter"
                add(node)
                if (
                    name == "contract-sponsor"
                    and node.text
                    and not node.text[-1].isspace()
                    and _fundref_sponsor(node)
                ):
                    items.insert(1, Text(source_ref(node[0], "separator"), " "))
            elif name == "custom-meta" and (
                node.get("id") == "data-availability"
                or child_text(node, "meta-name").casefold() == "data availability"
            ):
                title = "Data availability"
                kind = "data_availability"
                if (value_node := first_child(node, "meta-value")) is not None:
                    add(value_node)
            else:
                visit(node)
                continue
            if items:
                blocks = (Paragraph(ref, tuple(items)),)
            if blocks:
                sections.append(
                    Section(
                        title,
                        2,
                        kind,
                        source_selector=section_selector(node),
                        segments=blocks,
                    )
                )

    visit(meta)
    return sections

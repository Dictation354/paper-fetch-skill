"""JATS front."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Callable
from itertools import takewhile

from ..models.schema import Section
from ..publisher_identity import normalize_doi
from ..utils import normalize_text
from ._article_markdown_common import (
    XLINK_TITLE,
    child_text,
    first_child,
    iter_children,
    iter_descendants,
    render_inline_text,
    render_orcid,
    xml_local_name,
)
from ._article_markdown_jats_blocks import (
    _heading_text,
    _href,
    _urljoin,
)
from ._jats_metadata import _article_meta, _extract_contrib_name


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
    }
    return known.get(notes_type, "")


def _front_sections(
    root: ET.Element,
    source_url: str,
    *,
    render_front_blocks: Callable[[ET.Element], str],
) -> list[Section]:
    meta = _article_meta(root)
    sections: list[Section] = []
    affiliation_names: dict[str, list[str]] = {}
    for contributor in iter_descendants(meta, "contrib"):
        person = _extract_contrib_name(contributor)
        if person:
            targets = contributor.get("rid", "").split()
            for xref in iter_children(contributor, "xref"):
                if xref.get("ref-type") == "aff":
                    targets.extend(xref.get("rid", "").split())
            for target in dict.fromkeys(targets):
                affiliation_names.setdefault(target, []).append(person)

    def visit(parent: ET.Element, path: str) -> None:
        counts: dict[str, int] = {}
        siblings = iter_children(parent)
        for index, child in enumerate(siblings):
            name = xml_local_name(child.tag)
            counts[name] = counts.get(name, 0) + 1
            address = f"{path}/{name}[{counts[name]}]"
            heading, text = "", ""
            if parent is meta and name in {"abstract", "trans-abstract"}:
                text = render_front_blocks(child) or render_inline_text(
                    child,
                    skip_local_names={"title"},
                    source_url=source_url,
                )
                if text:
                    lang = "{http://www.w3.org/XML/1998/namespace}lang"
                    sections.append(
                        Section(
                            _heading_text(child) or "Abstract",
                            2,
                            "abstract",
                            text.strip(),
                            address,
                            child.get(lang) or parent.get(lang) or root.get(lang),
                        )
                    )
                continue
            if name == "aff" and (
                parent is meta or xml_local_name(parent.tag) == "contrib-group"
            ):
                label = child_text(child, "label")
                address_text = render_inline_text(
                    child, skip_local_names={"label"}, source_url=source_url
                )
                text = " ".join(part for part in (label, address_text) if part)
                if text:
                    names = affiliation_names.get(child.get("id", ""), [])
                    sections.append(
                        Section(
                            ""
                            if index
                            and xml_local_name(siblings[index - 1].tag) == "aff"
                            else "Affiliations",
                            2,
                            "front_matter",
                            f"{', '.join(names)}: {text}" if names else text,
                            address,
                        )
                    )
                continue
            if xml_local_name(parent.tag) == "author-notes" and name in {
                "fn",
                "corresp",
            }:
                heading = (
                    "Correspondence"
                    if name == "corresp"
                    else {
                        "con": "Author contributions",
                        "conflict": "Competing interests",
                    }.get(child.get("fn-type", ""), "Author notes")
                )
                text = render_front_blocks(child) or render_inline_text(
                    child, source_url=source_url
                )
            elif (
                name == "author-comment"
                and xml_local_name(parent.tag) == "contrib-group"
            ):
                text = render_front_blocks(child)
                if child.get("content-type") == "econtrib":
                    people = [
                        _extract_contrib_name(person)
                        for person in iter_children(parent, "contrib")
                        if person.get("equal-contrib") == "yes"
                    ]
                    if people and text:
                        text = f"{', '.join(people)}: {text}"
                if text:
                    sections.append(
                        Section("Author notes", 2, "front_matter", text, address)
                    )
                continue
            elif (
                name == "role"
                and xml_local_name(parent.tag) == "contrib"
                and parent.get("contrib-type") == "editor"
            ):
                person = _extract_contrib_name(parent)
                role = render_inline_text(child, source_url=source_url)
                if role:
                    sections.append(
                        Section(
                            "Editors",
                            2,
                            "front_matter",
                            f"{person}: {role}" if person else role,
                            address,
                        )
                    )
                continue
            elif (
                xml_local_name(parent.tag) == "contrib"
                and parent.get("contrib-type") == "author"
            ):
                author = _extract_contrib_name(parent)
                if name == "role" and (
                    not index or xml_local_name(siblings[index - 1].tag) != "role"
                ):
                    roles = takewhile(
                        lambda n: xml_local_name(n.tag) == "role", siblings[index:]
                    )
                    heading = "Author contributions"
                    text = (
                        author
                        + ": "
                        + ", ".join(render_inline_text(role) for role in roles)
                    )
                elif name == "ext-link" or (
                    name == "contrib-id" and child.get("contrib-id-type") == "orcid"
                ):
                    value = _href(child) or normalize_text("".join(child.itertext()))
                    if name == "ext-link" and not value.startswith(
                        ("https://orcid.org/", "http://orcid.org/")
                    ):
                        continue
                    identifier = render_orcid(value)
                    if identifier:
                        sections.append(
                            Section(
                                "",
                                2,
                                "front_matter",
                                f"{author}: {identifier}",
                                address,
                            )
                        )
            elif name == "alt-title" and xml_local_name(parent.tag) == "title-group":
                heading = (
                    "Running title"
                    if child.get("alt-title-type") == "running-head"
                    else "Alternative title"
                )
                text = render_inline_text(child, source_url=source_url)
                if text:
                    sections.append(Section(heading, 2, "front_matter", text, address))
                continue
            elif parent is meta and name == "related-article":
                title = render_inline_text(child, source_url=source_url)
                if title:
                    href = _href(child)
                    if href:
                        url = (
                            "https://doi.org/" + normalize_doi(href)
                            if child.get("ext-link-type") == "doi"
                            and href.startswith("10.")
                            else _urljoin(source_url, href)
                        )
                        title = f"[{title}]({url})"
                    sections.append(
                        Section(
                            child.get(XLINK_TITLE) or "Related article",
                            2,
                            "front_matter",
                            title,
                            address,
                        )
                    )
                continue
            elif parent is meta and name == "contract-sponsor":
                heading = "Funding"
                text = " ".join(
                    part.strip() for part in child.itertext() if part.strip()
                )
            elif (
                name == "award-group" and xml_local_name(parent.tag) == "funding-group"
            ):
                heading = "Funding"
                text = " ".join(
                    render_inline_text(field, source_url=source_url)
                    for field in iter_children(child)
                )
            elif name == "funding-statement":
                heading, text = (
                    "Funding",
                    render_inline_text(child, source_url=source_url),
                )
            elif name == "custom-meta" and (
                child.get("id") == "data-availability"
                or child_text(child, "meta-name").casefold() == "data availability"
            ):
                heading = "Data availability"
                text = render_inline_text(
                    first_child(child, "meta-value"), source_url=source_url
                )
            else:
                visit(child, address)
            if text:
                kind = (
                    "data_availability"
                    if heading == "Data availability"
                    else "back_matter"
                )
                sections.append(Section(heading, 2, kind, text, address))

    if meta is not None:
        visit(meta, "./front/article-meta")
    return sections

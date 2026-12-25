"""Document assembly for Elsevier XML-derived article Markdown."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..extraction.xml_formulas import FormulaRenderResult
from ..formula.validation import formula_document
from ..models.schema import Reference, Section, SemanticLosses
from ..publisher_identity import extract_doi, normalize_doi
from ..utils import dedupe_authors, normalize_author_name
from ..xml_security import XmlParseFailure, parse_xml
from ._article_markdown_common import (
    XLINK_HREF,
    child_text,
    first_child,
    first_descendant,
    iter_children,
    iter_descendants,
    normalize_text,
    render_inline_text,
    render_orcid,
    split_xml_inline_blocks,
    xml_conversion_diagnostics,
    xml_local_name,
)
from ._article_markdown_elsevier import (
    build_elsevier_asset_lookup,
    elsevier_figure_registry,
    elsevier_formula_asset_lookup,
    elsevier_supplement_entries,
    elsevier_table_registry,
    render_elsevier_blocks,
    render_elsevier_source_sections,
)
from ._elsevier_objects import (
    build_elsevier_object_index,
    elsevier_formula_locators,
    extract_elsevier_object_references,
    resolve_elsevier_formula_locator,
)
from ._elsevier_xml_rules import (
    ELSEVIER_DECLARATION_ELEMENTS,
    ELSEVIER_IMAGE_ASSET_TYPES,
    format_elsevier_reference,
)


@dataclass
class ArticleStructure:
    title: str
    authors: list[str]
    abstract_lines: list[str]
    figure_entries: list[dict[str, Any]]
    table_entries: list[dict[str, Any]]
    supplement_entries: list[dict[str, Any]]
    conversion_notes: list[str]
    references: list[Reference]
    semantic_losses: SemanticLosses
    used_figure_keys: set[str]
    used_table_keys: set[str]
    keywords: list[str]
    abstract_sections: list[dict[str, Any]]
    body_sections: list[Section]


def _extract_author_name(author_node: ET.Element) -> str:
    given_name = normalize_text(child_text(author_node, "given-name"))
    surname = normalize_text(child_text(author_node, "surname"))
    if given_name or surname:
        suffix = normalize_text(child_text(author_node, "suffix"))
        return normalize_text(
            " ".join(item for item in (given_name, surname, suffix) if item)
        )
    indexed_name = normalize_text(child_text(author_node, "indexed-name"))
    if indexed_name:
        return indexed_name
    return normalize_text(child_text(author_node, "collaboration"))


def author_group_note(group: ET.Element, node: ET.Element) -> tuple[str, str]:
    """Read the display note and its explicit author references in one group."""
    name = xml_local_name(node.tag)
    if name == "author":
        identifier = render_orcid(node.get("orcid", ""))
        return (
            "",
            f"{_extract_author_name(node)}: {identifier}" if identifier else "",
        )
    if name == "affiliation":
        siblings = list(group)
        position = siblings.index(node)
        heading = (
            ""
            if position and xml_local_name(siblings[position - 1].tag) == name
            else "Affiliations"
        )
        # textfn is the display address; sa:affiliation and source-text
        # are alternate representations of that address.
        detail = render_inline_text(first_child(node, "textfn"))
        if not detail:
            detail = render_inline_text(first_child(node, "source-text"))
    else:
        heading = "Correspondence"
        detail = render_inline_text(first_child(node, "text"))
    detail = detail or render_inline_text(node, skip_local_names={"label"})
    authors_for_note = [
        _extract_author_name(author)
        for author in iter_children(group, "author")
        if any(
            node.get("id") in ref.get("refid", "").split()
            for ref in iter_descendants(author, "cross-ref")
        )
    ]
    text = " ".join(
        filter(
            None,
            (
                ", ".join(authors_for_note),
                child_text(node, "label"),
                detail,
            ),
        )
    )
    return heading, text


def extract_article_authors(root: ET.Element) -> list[str]:
    authors: list[str] = []
    parents = {child: parent for parent in root.iter() for child in parent}
    for author_group in iter_descendants(root, "author-group"):
        ancestor = parents.get(author_group)
        editorial_group = False
        while ancestor is not None:
            if xml_local_name(ancestor.tag) in {
                "editors",
                "title-editors-group",
                "title-editors-groups",
            }:
                editorial_group = True
                break
            ancestor = parents.get(ancestor)
        if editorial_group:
            continue
        for child in list(author_group):
            if not isinstance(child.tag, str):
                continue
            local_name = xml_local_name(child.tag)
            if local_name == "author":
                author_name = _extract_author_name(child)
                if author_name:
                    authors.append(author_name)
            elif local_name == "collaboration":
                collaboration_name = normalize_text("".join(child.itertext()))
                if collaboration_name:
                    authors.append(collaboration_name)
    return dedupe_authors(authors)


def _child_text(element: ET.Element | None, local_name: str) -> str:
    return normalize_text(child_text(element, local_name))


def _first_descendant_text(element: ET.Element | None, local_name: str) -> str:
    node = first_descendant(element, local_name)
    return normalize_text("".join(node.itertext())) if node is not None else ""


def _extract_reference_authors(contribution: ET.Element | None) -> list[str]:
    authors_node = first_child(contribution, "authors")
    if authors_node is None:
        return []

    authors: list[str] = []
    for child in iter_children(authors_node):
        name = xml_local_name(child.tag)
        if name == "author":
            value = _extract_author_name(child)
        elif name == "collaboration":
            value = normalize_text("".join(child.itertext()))
        elif name == "ellipsis":
            value = "…"
        elif name == "et-al":
            value = "et al."
        else:
            continue
        if value:
            authors.append(normalize_author_name(value))
    return authors


def _extract_reference_title(contribution: ET.Element | None) -> str:
    title_node = first_child(contribution, "title")
    return _child_text(title_node, "maintitle") or _first_descendant_text(
        contribution, "maintitle"
    )


def _formatted_reference_text(node: ET.Element | None, plain: str) -> str:
    if node is None:
        return plain
    if first_descendant(node, "inter-ref") is not None:
        node = deepcopy(node)
        for link in iter_descendants(node, "inter-ref"):
            if href := link.get(XLINK_HREF):
                bound = f"[{render_inline_text(link)}]({href})"
                if link is node:
                    return bound
                link.set("data-paper-fetch-markdown", "1")
                link.text = bound
        return render_inline_text(node)
    if any(
        xml_local_name(part.tag) in {"inf", "sub", "sup", "italic", "bold"}
        for part in node.iter()
    ):
        return render_inline_text(node)
    return plain


def _extract_reference_source(host: ET.Element | None) -> str:
    series_node = first_descendant(host, "series")
    title_node = first_child(series_node, "title")
    source = _child_text(title_node, "maintitle") or _first_descendant_text(
        host, "maintitle"
    )
    book = first_descendant(host, "edited-book")
    if book is None:
        book = first_descendant(host, "book")
    if book is not None:
        editors = [
            name
            for editor in iter_descendants(book, "editor")
            if (name := _extract_author_name(editor))
        ]
        if editors:
            source = ", ".join(editors) + " (eds.), " + source
        publisher = first_child(book, "publisher")
        source = ", ".join(
            part
            for part in (
                source,
                _child_text(book, "edition"),
                _child_text(publisher, "name"),
                _child_text(publisher, "location"),
            )
            if part
        )
    return source


def _format_reference_body(
    *,
    authors: list[str],
    title: str,
    source: str,
    volume: str,
    issue: str,
    year: str,
    first_page: str,
    last_page: str,
    doi: str,
    source_text: str,
) -> str:
    parts: list[str] = []
    if authors:
        parts.append(", ".join(authors))
    if year:
        parts.append(year)
    if title:
        parts.append(title)

    publication = source
    if volume:
        publication = f"{publication}, {volume}" if publication else volume
    if issue:
        publication = f"{publication}({issue})" if publication else f"({issue})"
    pages = ""
    if first_page and last_page:
        pages = f"{first_page}-{last_page}"
    elif first_page:
        pages = first_page
    if pages:
        publication = f"{publication}: {pages}" if publication else pages
    if publication:
        parts.append(publication)
    if doi:
        parts.append(doi)

    body = ". ".join(part.rstrip(".") for part in parts if part).strip()
    return body or source_text


def _raw_reference_text(bib_reference: ET.Element, *, label: str) -> str:
    text = _formatted_reference_text(
        bib_reference, normalize_text(" ".join(bib_reference.itertext()))
    )
    if not text:
        return ""
    if label:
        label_text = normalize_text(label).strip("[](). ")
        if label_text:
            text = normalize_text(
                re.sub(rf"^\[?\s*{re.escape(label_text)}\s*\]?\.?\s*", "", text)
            )
    return text


def _reference_body_is_doi_only(body: str, doi: str) -> bool:
    normalized_body = normalize_text(body).lower().rstrip(".,;")
    normalized_doi = normalize_doi(doi).lower().rstrip(".,;")
    if not normalized_body or not normalized_doi:
        return False
    return normalized_body in {
        normalized_doi,
        f"https://doi.org/{normalized_doi}",
        f"doi: {normalized_doi}",
    }


def _xml_reference_source(
    bib_reference: ET.Element,
) -> tuple[ET.Element | None, str, str, str]:
    label = _child_text(bib_reference, "label")
    sb_reference = first_child(bib_reference, "reference")
    if sb_reference is None:
        sb_reference = first_descendant(bib_reference, "reference")
    source_text = _child_text(bib_reference, "source-text")
    textref = first_child(first_child(bib_reference, "other-ref"), "textref")
    if textref is not None and first_descendant(textref, "inter-ref") is not None:
        fallback_text = _formatted_reference_text(textref, "")
    else:
        fallback_text = source_text or _raw_reference_text(bib_reference, label=label)
    doi = normalize_doi(_first_descendant_text(sb_reference, "doi")) or (
        extract_doi(source_text or " ".join(bib_reference.itertext())) or ""
    )
    return sb_reference, label, fallback_text, doi


def extract_elsevier_references(root: ET.Element) -> list[Reference]:
    references: list[Reference] = []
    for index, bib_reference in enumerate(
        iter_descendants(root, "bib-reference"), start=1
    ):
        sb_reference, label, fallback_text, doi = _xml_reference_source(bib_reference)
        contribution = first_child(sb_reference, "contribution")
        host = first_child(sb_reference, "host")
        title_node = first_descendant(contribution, "maintitle")
        title = _extract_reference_title(contribution)
        year = _first_descendant_text(host, "date")
        body = _format_reference_body(
            authors=_extract_reference_authors(contribution),
            title=_formatted_reference_text(title_node, title),
            source=_extract_reference_source(host),
            volume=_first_descendant_text(host, "volume-nr"),
            issue=_first_descendant_text(host, "issue-nr"),
            year=year,
            first_page=_first_descendant_text(host, "first-page")
            or _first_descendant_text(host, "article-number"),
            last_page=_first_descendant_text(host, "last-page"),
            doi=doi,
            source_text=fallback_text,
        )
        if fallback_text and _reference_body_is_doi_only(body, doi):
            body = fallback_text
        # Preserve source annotations and e-locators that are not represented
        # by the formatted author/title/journal fields (including web sources).
        for node in sb_reference.iter() if sb_reference is not None else ():
            if xml_local_name(node.tag) not in {
                "comment",
                "inter-ref",
                "article-number",
            }:
                continue
            note = _formatted_reference_text(
                node, normalize_text("".join(node.itertext()))
            )
            if note and note not in body:
                body = f"{body.rstrip('.')}. {note}"
        if not body:
            body = "[Reference text unavailable]"
        keys = [bib_reference.get("id")]
        raw = format_elsevier_reference(index, body, label, doi=doi, keys=keys)
        references.append(
            Reference(
                raw=raw,
                doi=doi or None,
                title=title or None,
                year=year or None,
            )
        )
    return references


@formula_document(new_document=True)
def build_article_structure(
    *,
    provider: str,
    metadata: Mapping[str, Any],
    xml_body: bytes,
    xml_path: Path,
    assets: list[dict[str, Any]],
    xml_root: ET.Element | None = None,
) -> ArticleStructure | None:
    if provider != "elsevier":
        return None
    if xml_root is None:
        try:
            root = parse_xml(xml_body, source="Elsevier article XML payload")
        except XmlParseFailure:
            return None
    else:
        root = xml_root
    root = deepcopy(root)
    from ._elsevier_navigation import anchor_markup, prepare_xml_navigation

    prepare_xml_navigation(root)

    source_title = first_child(first_descendant(root, "head"), "title")
    title = (
        render_inline_text(source_title)
        or normalize_text(str(metadata.get("title") or ""))
        or "Untitled Article"
    )
    authors = extract_article_authors(root)
    references: list[Reference] = []

    used_figure_keys: set[str] = set()
    used_table_keys: set[str] = set()
    formula_renders: list[FormulaRenderResult] = []
    body_node = first_descendant(root, "body")
    markdown_path = xml_path.with_suffix(".md")
    formula_locators = elsevier_formula_locators(root)
    object_lookup = build_elsevier_object_index(
        extract_elsevier_object_references(root, formula_locators)
    )
    image_assets = build_elsevier_asset_lookup(
        assets, asset_types=ELSEVIER_IMAGE_ASSET_TYPES
    )
    formula_image_lookup = elsevier_formula_asset_lookup(
        formula_locators, image_assets, object_lookup, markdown_path
    )

    for inline in iter_descendants(root, "inline-formula"):
        locator = resolve_elsevier_formula_locator(inline)
        if (
            locator in formula_image_lookup
            and first_descendant(inline, "inline-graphic") is None
        ):
            ET.SubElement(inline, "inline-graphic", href=formula_image_lookup[locator])
    table_lookup, table_entries = elsevier_table_registry(root, assets, markdown_path)
    figure_lookup, figure_entries = elsevier_figure_registry(
        root,
        assets,
        markdown_path,
        image_assets=image_assets,
        formula_locator_keys=formula_locators,
    )
    abstract_lines: list[str] = []
    abstract_sections: list[dict[str, Any]] = []
    abstracts = iter_descendants(root, "abstract")
    parents = {child: parent for parent in root.iter() for child in parent}

    def source_selector(node):
        if node.get("id"):
            return "#" + node.attrib["id"]
        path = []
        while node in parents:
            parent = parents[node]
            name = xml_local_name(node.tag)
            siblings = [child for child in parent if child.tag == node.tag]
            path.append(f"{name}[{siblings.index(node) + 1}]")
            node = parent
        return "/" + "/".join([xml_local_name(node.tag), *reversed(path)])

    front_sections = []
    head = first_descendant(root, "head")
    for node in head.iter() if head is not None else ():
        name = xml_local_name(node.tag)
        if name == "dochead" and parents[node] is head:
            heading, text = "Article category", render_inline_text(node)
        elif name == "alt-title" and parents[node] is head:
            heading, text = "Translated title", render_inline_text(node)
        elif name == "miscellaneous" and parents[node] is head:
            heading, text = "Article notes", render_inline_text(node)
        elif (
            name in {"correspondence", "affiliation", "author"}
            and xml_local_name(parents[node].tag) == "author-group"
        ):
            heading, text = author_group_note(parents[node], node)
        else:
            continue
        if text:
            front_sections.append(
                Section(
                    heading,
                    2,
                    "front_matter",
                    text,
                    source_selector(node),
                    node.get("{http://www.w3.org/XML/1998/namespace}lang"),
                )
            )
    for abstract_node in abstracts:
        ancestor: ET.Element | None = abstract_node
        language = None
        while ancestor is not None and not language:
            language = ancestor.get("{http://www.w3.org/XML/1998/namespace}lang")
            ancestor = parents.get(ancestor)
        abstract_title = child_text(abstract_node, "section-title")
        render_node = abstract_node
        if not abstract_title and abstract_node.get("class") == "graphical":
            subsection = first_child(abstract_node, "abstract-sec")
            if subsection is not None and child_text(subsection, "section-title"):
                abstract_title = child_text(subsection, "section-title")
                render_node = subsection
        abstract_title = abstract_title or {"es": "Resumen", "fr": "Résumé"}.get(
            (language or "").split("-")[0], "Abstract"
        )
        if len(abstracts) > 1:
            abstract_lines.extend(
                [
                    "### " + (abstract_title or "Abstract"),
                    "",
                ]
            )
        rendered_abstract = render_elsevier_blocks(
            render_node,
            heading_level=3,
            formula_image_lookup=formula_image_lookup,
            formula_renders=formula_renders,
            figure_lookup=figure_lookup,
            figure_entries=figure_entries,
            used_figure_keys=used_figure_keys,
            table_lookup=table_lookup,
            used_table_keys=used_table_keys,
        )
        # In the combined XML document translated abstracts sit below the
        # Abstract heading. ArticleModel renders each at the top level.
        abstract_lines.extend(
            "#" + line if len(abstracts) > 1 and re.match(r"^#{2,5} ", line) else line
            for line in rendered_abstract
        )
        if any(line.strip() for line in rendered_abstract):
            abstract_sections.append(
                {
                    "heading": abstract_title or "Abstract",
                    "text": "\n".join(rendered_abstract).strip(),
                    "language": language,
                    "level": 2,
                    "source_selector": source_selector(abstract_node),
                    "order": len(front_sections) + len(abstract_sections),
                }
            )
    if not abstract_lines:
        fallback_abstract = normalize_text(
            str(
                metadata.get("abstract")
                or child_text(first_descendant(root, "coredata"), "description")
            )
        )
        if fallback_abstract:
            abstract_lines = [fallback_abstract, ""]
    # Render the body and declarations in source order. Each selected subtree
    # is traversed once, including declarations nested inside the body.
    selected = ET.Element("sections")
    for node in root.iter():
        if node is body_node:
            selected.extend(list(node))
        elif xml_local_name(node.tag) in ELSEVIER_DECLARATION_ELEMENTS | {
            "bibliography",
            "further-reading",
        }:
            ancestor = parents.get(node)
            covered = False
            while ancestor is not None:
                if (
                    ancestor is body_node
                    or xml_local_name(ancestor.tag) in ELSEVIER_DECLARATION_ELEMENTS
                ):
                    covered = True
                    break
                ancestor = parents.get(ancestor)
            if not covered:
                selected.append(node)
    body_sections = render_elsevier_source_sections(
        selected,
        source_selector=lambda node: source_selector(
            body_node if node is selected and body_node is not None else node
        ),
        heading_level=2,
        figure_lookup=figure_lookup,
        figure_entries=figure_entries,
        used_figure_keys=used_figure_keys,
        table_lookup=table_lookup,
        used_table_keys=used_table_keys,
        formula_image_lookup=formula_image_lookup,
        formula_renders=formula_renders,
    )
    has_notes = False
    for note in root.iter():
        if xml_local_name(note.tag) not in {"footnote", "article-footnote"}:
            continue
        ancestor = parents.get(note)
        while ancestor is not None and xml_local_name(ancestor.tag) != "table":
            ancestor = parents.get(ancestor)
        if ancestor is not None:
            continue
        label = child_text(note, "label")
        paragraphs = set(iter_descendants(note, "note-para"))
        text = "\n\n".join(
            part
            for block in split_xml_inline_blocks(note, paragraphs)
            if (part := render_inline_text(block, skip_local_names={"label"}))
        )
        if note.get("id"):
            anchor = anchor_markup(note.attrib["id"])
            if text.startswith(anchor + "\n\n"):
                text = anchor + " " + text[len(anchor) + 2 :]
        if text:
            body_sections.append(
                Section(
                    "" if has_notes else "Article notes",
                    2,
                    "back_matter",
                    (label + " " if label else "") + text,
                    source_selector(note),
                )
            )
            has_notes = True
    keywords = list(
        dict.fromkeys(
            normalize_text("".join(keyword.itertext()))
            for group in iter_descendants(root, "keywords")
            for keyword in iter_descendants(group, "keyword")
            if normalize_text("".join(keyword.itertext()))
        )
    )
    supplement_entries = elsevier_supplement_entries(
        root, assets, markdown_path, object_lookup=object_lookup
    )
    references = extract_elsevier_references(root)

    semantic_losses, conversion_notes = xml_conversion_diagnostics(
        table_entries, formula_renders
    )
    return ArticleStructure(
        title=title,
        authors=authors,
        abstract_lines=abstract_lines,
        body_sections=[*front_sections, *body_sections],
        figure_entries=figure_entries,
        table_entries=table_entries,
        supplement_entries=supplement_entries,
        conversion_notes=conversion_notes,
        references=references,
        semantic_losses=semantic_losses,
        used_figure_keys=used_figure_keys,
        used_table_keys=used_table_keys,
        keywords=keywords,
        abstract_sections=abstract_sections,
    )

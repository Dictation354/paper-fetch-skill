"""Document assembly for Elsevier XML-derived article Markdown."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..formula.validation import capture_formula_diagnostics, formula_document
from ..models import Reference, Section, SemanticLosses
from ..models.render import render_section
from ..publication_dates import citation_date
from ..publisher_identity import extract_doi, normalize_doi
from ..utils import _extract_year, dedupe_authors
from ..xml_security import XmlParseFailure, parse_xml
from ._article_markdown_common import (
    child_text,
    collect_conversion_notes,
    first_child,
    first_descendant,
    iter_children,
    make_markdown_path,
    normalize_lines,
    normalize_text,
    path_relative_to,
    render_figure_block,
    render_inline_text,
    render_table_block,
    table_entry_semantic_count,
    xml_local_name,
)
from ._article_markdown_elsevier import (
    elsevier_figure_registry,
    elsevier_formula_asset_lookup,
    elsevier_supplement_entries,
    elsevier_table_registry,
    render_elsevier_blocks,
    render_elsevier_source_sections,
)
from ._article_markdown_math import FormulaRenderResult
from ._elsevier_xml_rules import (
    ELSEVIER_DECLARATION_ELEMENTS,
    format_elsevier_reference,
)


@dataclass
class ArticleStructure:
    title: str
    doi: str
    journal_title: str
    published: str
    landing_page: str
    authors: list[str]
    xml_path: Path
    abstract_lines: list[str]
    body_lines: list[str]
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


def _iter_elements_by_local_name(root: ET.Element, local_name: str) -> list[ET.Element]:
    return [
        element
        for element in root.iter()
        if isinstance(element.tag, str) and xml_local_name(element.tag) == local_name
    ]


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


def extract_article_authors(root: ET.Element) -> list[str]:
    authors: list[str] = []
    parents = {child: parent for parent in root.iter() for child in parent}
    for author_group in _iter_elements_by_local_name(root, "author-group"):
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
    for child in list(authors_node):
        if not isinstance(child.tag, str):
            continue
        local_name = xml_local_name(child.tag)
        if local_name == "author":
            author_name = _extract_author_name(child)
            if author_name:
                authors.append(author_name)
            continue
        if local_name == "collaboration":
            collaboration_name = normalize_text("".join(child.itertext()))
            if collaboration_name:
                authors.append(collaboration_name)
    return dedupe_authors(authors)


def _extract_reference_title(contribution: ET.Element | None) -> str:
    title_node = first_child(contribution, "title")
    return _child_text(title_node, "maintitle") or _first_descendant_text(
        contribution, "maintitle"
    )


def _formatted_reference_text(node: ET.Element | None, plain: str) -> str:
    if node is not None and any(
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
            for editor in _iter_elements_by_local_name(book, "editor")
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
    fallback_text = source_text or _raw_reference_text(bib_reference, label=label)
    doi = normalize_doi(_first_descendant_text(sb_reference, "doi")) or (
        extract_doi(fallback_text) or ""
    )
    return sb_reference, label, fallback_text, doi


def extract_elsevier_references(root: ET.Element) -> list[Reference]:
    references: list[Reference] = []
    for index, bib_reference in enumerate(
        _iter_elements_by_local_name(root, "bib-reference"), start=1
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
            note = normalize_text("".join(node.itertext()))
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
def _build_elsevier_article_structure(
    *,
    metadata: Mapping[str, Any],
    xml_body: bytes,
    xml_path: Path,
    assets: list[dict[str, Any]],
    xml_root: ET.Element | None = None,
) -> ArticleStructure | None:
    if xml_root is None:
        try:
            root = parse_xml(xml_body, source="Elsevier article XML payload")
        except XmlParseFailure:
            return None
    else:
        root = xml_root
    root = deepcopy(root)
    from ._elsevier_navigation import prepare_xml_navigation

    prepare_xml_navigation(root)

    source_title = first_child(first_descendant(root, "head"), "title")
    title = (
        render_inline_text(source_title)
        or normalize_text(str(metadata.get("title") or ""))
        or "Untitled Article"
    )
    doi = normalize_text(str(metadata.get("doi") or ""))
    journal_title = normalize_text(str(metadata.get("journal_title") or ""))
    published = citation_date(metadata.get("publication_dates")) or ""
    landing_page = normalize_text(str(metadata.get("landing_page_url") or ""))
    authors = extract_article_authors(root)
    references: list[Reference] = []

    used_figure_keys: set[str] = set()
    used_table_keys: set[str] = set()
    formula_renders: list[FormulaRenderResult] = []
    body_node = first_descendant(root, "body")
    markdown_path = xml_path.with_suffix(".md")
    formula_image_lookup = elsevier_formula_asset_lookup(root, assets, markdown_path)
    table_lookup, table_entries = elsevier_table_registry(root, assets, markdown_path)
    figure_lookup, figure_entries = elsevier_figure_registry(
        root, assets, markdown_path
    )
    abstract_lines: list[str] = []
    abstract_sections: list[dict[str, Any]] = []
    abstracts = _iter_elements_by_local_name(root, "abstract")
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
        if name == "alt-title" and parents[node] is head:
            heading, text = "Translated title", render_inline_text(node)
        elif name == "miscellaneous" and parents[node] is head:
            heading, text = "Article notes", render_inline_text(node)
        elif (
            name == "correspondence"
            and xml_local_name(parents[node].tag) == "author-group"
        ):
            heading = "Correspondence"
            authors_for_note = [
                _extract_author_name(author)
                for author in iter_children(parents[node], "author")
                if any(
                    node.get("id") in ref.get("refid", "").split()
                    for ref in _iter_elements_by_local_name(author, "cross-ref")
                )
            ]
            text = " ".join(
                filter(
                    None,
                    (
                        ", ".join(authors_for_note),
                        child_text(node, "label"),
                        render_inline_text(first_child(node, "text"))
                        or render_inline_text(node, skip_local_names={"label"}),
                    ),
                )
            )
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
        text = render_inline_text(note, skip_local_names={"label"})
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
    body_lines = [
        line
        for section in body_sections
        for line in (*render_section(section, level_shift=-1).splitlines(), "")
    ]
    keywords = list(
        dict.fromkeys(
            normalize_text("".join(keyword.itertext()))
            for group in _iter_elements_by_local_name(root, "keywords")
            for keyword in _iter_elements_by_local_name(group, "keyword")
            if normalize_text("".join(keyword.itertext()))
        )
    )
    supplement_entries = elsevier_supplement_entries(
        root, assets, xml_path.with_suffix(".md")
    )
    references = extract_elsevier_references(root)

    semantic_losses = SemanticLosses(
        table_fallback_count=sum(
            table_entry_semantic_count(
                entry,
                "_table_fallback_count",
            )
            for entry in table_entries
        ),
        table_layout_degraded_count=sum(
            table_entry_semantic_count(
                entry,
                "_table_layout_degraded_count",
            )
            for entry in table_entries
        ),
        formula_fallback_count=sum(
            1
            for result in formula_renders
            if getattr(result, "fallback_kind", None) == "fallback"
        ),
        formula_missing_count=sum(
            1
            for result in formula_renders
            if getattr(result, "fallback_kind", None) == "missing"
        ),
    )
    conversion_notes = collect_conversion_notes(
        table_entries=table_entries,
        formula_notes=[
            str(result.note)
            for result in formula_renders
            if normalize_text(str(result.note or ""))
        ],
    )
    capture_formula_diagnostics(semantic_losses)
    return ArticleStructure(
        title=title,
        doi=doi,
        journal_title=journal_title,
        published=published,
        landing_page=landing_page,
        authors=authors,
        xml_path=xml_path,
        abstract_lines=abstract_lines,
        body_lines=body_lines,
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


_ARTICLE_STRUCTURE_BUILDERS = {
    "elsevier": _build_elsevier_article_structure,
}


def build_article_structure(
    *,
    provider: str,
    metadata: Mapping[str, Any],
    xml_body: bytes,
    xml_path: Path,
    assets: list[dict[str, Any]],
    xml_root: ET.Element | None = None,
) -> ArticleStructure | None:
    builder = _ARTICLE_STRUCTURE_BUILDERS.get(provider)
    if builder is None:
        return None
    return builder(
        metadata=metadata,
        xml_body=xml_body,
        xml_path=xml_path,
        assets=assets,
        xml_root=xml_root,
    )


def build_markdown_document(
    *,
    provider: str,
    metadata: Mapping[str, Any],
    xml_body: bytes,
    xml_path: Path,
    assets: list[dict[str, Any]],
    xml_root: ET.Element | None = None,
) -> str | None:
    structure = build_article_structure(
        provider=provider,
        metadata=metadata,
        xml_body=xml_body,
        xml_path=xml_path,
        assets=assets,
        xml_root=xml_root,
    )
    if structure is None:
        return None

    lines = [f"# {structure.title}", ""]
    if structure.doi:
        lines.append(f"- DOI: `{structure.doi}`")
    lines.append(f"- Provider: `{provider}`")
    if structure.journal_title:
        lines.append(f"- Journal: {structure.journal_title}")
    if structure.published:
        lines.append(f"- Published: {structure.published}")
    lines.append(
        f"- XML: [{structure.xml_path.name}]({path_relative_to(structure.xml_path.parent, structure.xml_path)})"
    )
    if structure.landing_page:
        lines.append(f"- Landing Page: {structure.landing_page}")
    lines.append("")

    for section in structure.body_sections:
        if section.kind == "front_matter":
            lines.extend([render_section(section), ""])

    if structure.abstract_lines:
        lines.extend(["## Abstract", ""])
        lines.extend(structure.abstract_lines)

    if structure.body_lines:
        if lines and normalize_text(lines[-1]):
            lines.append("")
        lines.extend(structure.body_lines)

    remaining_figure_entries = [
        entry
        for entry in structure.figure_entries
        if entry["key"] not in structure.used_figure_keys
        and entry.get("section") == "body"
    ]
    if remaining_figure_entries:
        lines.extend(["## Additional Figures", ""])
        for entry in remaining_figure_entries:
            lines.extend([f"### {entry['heading']}", ""])
            lines.extend(render_figure_block(entry))

    remaining_table_entries = [
        entry
        for entry in structure.table_entries
        if str(entry["key"]) not in structure.used_table_keys
        and entry.get("section") == "body"
    ]
    if remaining_table_entries:
        lines.extend(["## Additional Tables", ""])
        for entry in remaining_table_entries:
            lines.extend(render_table_block(entry))

    if structure.supplement_entries:
        lines.extend(["## Supplementary Materials", ""])
        for entry in structure.supplement_entries:
            bullet = f"- [{entry['heading']}]({entry['link']})"
            if entry["caption"]:
                bullet = f"{bullet}: {entry['caption']}"
            lines.append(bullet)
        lines.append("")

    if structure.conversion_notes:
        lines.extend(["## Conversion Notes", ""])
        lines.extend(structure.conversion_notes)
        lines.append("")

    from ._elsevier_navigation import finalize_markdown

    return finalize_markdown(normalize_lines(lines))


def write_article_markdown(
    *,
    provider: str,
    metadata: Mapping[str, Any],
    xml_body: bytes,
    output_dir: Path | None,
    xml_path: str | None,
    assets: list[dict[str, Any]] | None = None,
    xml_root: ET.Element | None = None,
) -> str | None:
    if output_dir is None or not xml_path:
        return None

    xml_output_path = Path(xml_path)
    markdown_path = make_markdown_path(
        output_dir,
        str(metadata.get("doi") or ""),
        metadata.get("title"),
        authors=metadata.get("authors") or None,
        year=_extract_year(citation_date(metadata.get("publication_dates"))),
    )
    document = build_markdown_document(
        provider=provider,
        metadata=metadata,
        xml_body=xml_body,
        xml_path=xml_output_path,
        assets=list(assets or []),
        xml_root=xml_root,
    )
    if document is None:
        return None
    markdown_path.write_text(document, encoding="utf-8")
    return str(markdown_path)

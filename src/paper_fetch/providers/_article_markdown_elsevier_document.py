"""Acquire source-bound metadata, references and typed sections from Elsevier XML."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from typing import Any

from ..extraction.references import reference_entry
from ..extraction.rich_text import read_blocks, read_container, read_inline, source_ref
from ..extraction.source_ledger import DocumentSources, local_name
from ..models.attribution import (
    AffiliationRecord,
    AuthorNoteRecord,
    AuthorRecord,
    ContributionRecord,
    FundingRecord,
)
from ..models.schema import Section, SemanticLosses
from ..models.segments import (
    CodeBlock,
    Inline,
    Link,
    MathInline,
    Paragraph,
    Segment,
    SourceRef,
    Text,
    inline_text,
    walk_content,
)
from ..publication_dates import publication_date
from ..publisher_identity import doi_in_text, normalize_doi
from ..source_snapshot import SourceInputs
from ..utils import normalize_author_name
from ._article_markdown_common import (
    XLINK_HREF,
    child_text,
    first_child,
    first_descendant,
    iter_children,
    iter_descendants,
    normalize_text,
    orcid_identity,
    xml_conversion_diagnostics,
    xml_local_name,
)
from ._article_markdown_elsevier import read_elsevier_sections
from ._elsevier_assets import elsevier_materials, extract_elsevier_asset_references
from ._elsevier_navigation import xml_anchor
from ._elsevier_xml import elsevier_xml_root_from_payload
from ._reference_doi import reference_doi, reference_doi_match


@dataclass
class ArticleStructure:
    inputs: SourceInputs
    metadata: dict[str, Any]
    abstract_sections: list[Section]
    body_sections: list[Section]
    assets: list[dict[str, Any]]
    references: list[dict[str, Any]]
    semantic_losses: SemanticLosses
    conversion_notes: list[str]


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


def _xml_reference_source(
    node: ET.Element,
) -> tuple[ET.Element | None, str, str, str]:
    """Read the work identifier from the citation body, never its enclosing article."""
    reference = first_descendant(node, "reference")
    label = child_text(node, "label")
    for field in iter_descendants(node, "doi"):
        value = "".join(field.itertext()).strip()
        if doi := reference_doi(value, structured=True):
            return reference, label, value, doi
    for field in iter_descendants(node, "inter-ref"):
        value = field.get(XLINK_HREF) or field.get("href") or ""
        if doi := reference_doi(value, structured=True):
            return reference, label, value, doi
    if match := reference_doi_match(" ".join(node.itertext())):
        value = doi_in_text(match[0])
        return reference, label, value, reference_doi(value) or ""
    return reference, label, "", ""


def _publication(host: ET.Element, source_url: str) -> list[Inline]:
    """Keep styles on the native journal or book title, including partial emphasis."""
    ref = source_ref(host, "publication")
    fields: list[Inline] = []

    def append(value: str, separator: str = ", ") -> None:
        if value:
            fields.append(Text(ref, (separator if fields else "") + value))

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
            append(", ".join(editors) + " (eds.)")
    series = first_descendant(host, "series")
    title = first_child(first_child(series, "title"), "maintitle")
    if title is None:
        title = first_descendant(host, "maintitle")
    if title is not None:
        if fields:
            fields.append(Text(ref, ", "))
        fields.extend(read_inline(title, source_url=source_url))
    else:
        append(_child_text(host, "sourcetitle"))
    if book is not None:
        publisher = first_child(book, "publisher")
        append(_child_text(book, "edition"))
        append(_child_text(publisher, "name"))
        append(_child_text(publisher, "location"))
    append(_first_descendant_text(host, "volume-nr"))
    if issue := _first_descendant_text(host, "issue-nr"):
        append(f"({issue})", "")
    pages = "-".join(
        filter(
            None,
            (
                _first_descendant_text(host, "first-page"),
                _first_descendant_text(host, "last-page"),
            ),
        )
    )
    append(pages, ": ")
    return fields


def extract_elsevier_references(
    root: ET.Element, *, source_url: str = ""
) -> list[dict[str, Any]]:
    """Retain source labels and identifiers, including all hosts and web links."""
    references = []
    for node in iter_descendants(root, "bib-reference"):
        ref, label, raw_id, doi = _xml_reference_source(node)
        source = source_ref(node, "reference")
        contribution = first_child(ref, "contribution")
        title_node = first_descendant(contribution, "maintitle")
        year = _first_descendant_text(ref, "date")
        fields: list[Inline] = []

        def add(*items: Inline, fields=fields, source=source) -> None:
            if not items:
                return
            if fields:
                ends = isinstance(fields[-1], Text) and fields[-1].value.endswith(".")
                fields.append(Text(source, " " if ends else ". "))
            fields.extend(items)

        if authors := _extract_reference_authors(contribution):
            assert contribution is not None
            add(Text(source_ref(contribution, "authors"), ", ".join(authors)))
        if year and ref is not None:
            add(Text(source_ref(ref, "year"), year))
        if title_node is not None:
            add(*read_inline(title_node, source_url=source_url))
        for host in iter_children(ref):
            if local_name(host) == "comment":
                add(*read_inline(host, source_url=source_url))
                continue
            if local_name(host) != "host":
                continue
            add(*_publication(host, source_url))
            for title in iter_descendants(host, "article-number"):
                add(*read_inline(title, source_url=source_url))
            for link in iter_descendants(host, "inter-ref"):
                add(*read_inline(link, source_url=source_url))
        if not fields:
            fallback = first_descendant(node, "textref")
            if fallback is None:
                fallback = first_child(node, "source-text")
            if fallback is not None:
                add(*read_inline(fallback, source_url=source_url))
            else:
                for child in iter_children(node):
                    if local_name(child) != "label":
                        add(*read_inline(child, source_url=source_url))
                if not fields and (node.text or "").strip():
                    add(Text(source, (node.text or "").strip()))
        if doi and doi.casefold() not in inline_text(tuple(fields)).casefold():
            add(Text(source, raw_id))
        if not fields:
            add(Text(source, "[Reference text unavailable]"))
        anchors = tuple(
            xml_anchor(target)
            for target in (node, ref)
            if target is not None and target.get("id")
        )
        references.append(
            reference_entry(
                (Paragraph(source, (*anchors, *fields)),),
                source=source,
                label=label,
                raw_identifier=raw_id,
                doi=doi,
                title=_extract_reference_title(contribution),
                year=year,
            )
        )
    return references


def completed_references(
    references: list[dict[str, Any]], matches: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Append only confirmed, missing DOI fields without re-reading the source XML."""
    result = list(references)
    for match in matches:
        index = match["index"]
        if not (0 <= index < len(result)) or result[index].get("doi"):
            continue
        ref = result[index]
        doi = match["doi"]
        block = ref["segments"][0]
        source = (
            SourceRef(
                "subresources/" + match["source_name"],
                f"/{match['source_index']}/{match['source_field']}",
                "reference_completion",
            )
            if "source_name" in match
            else replace(block.source, role="reference_completion")
        )
        suffix = Text(source, (" " if ref["raw"].endswith(".") else ". ") + doi)
        updated = replace(block, content=(*block.content, suffix))
        entry = reference_entry(
            (updated,),
            source=source,
            doi=doi,
            raw_identifier=match.get("raw_identifier"),
            title=ref.get("title"),
            year=ref.get("year"),
        )
        result[index] = {**entry, "label": ref.get("label")}
    return result


def _note_text(parts: list[Segment]) -> str:
    """Keep paragraph boundaries without imposing spaces around inline marks."""
    words = []
    for item in walk_content(parts):
        match item:
            case Paragraph():
                words.append(" ")
            case Text(value=value) | MathInline(latex=value) | CodeBlock(text=value):
                words.append(value)
    return normalize_text("".join(words))


def _closing_statements(
    article: ET.Element, authors: list[AuthorRecord]
) -> dict[ET.Element, str]:
    """The unnumbered declarations follow numbered sections at the back of the body."""
    body = iter_children(first_child(article, "body"))
    group = next((n for n in body if local_name(n) == "sections"), None)
    sections = iter_children(group)
    if group is None or not any(child_text(n, "label") for n in sections[:-1]):
        return {}
    previous, last = sections[-2:]
    if local_name(last) != "section" or first_child(last, "label") is not None:
        return {}
    following = body[body.index(group) + 1 :]
    title = child_text(last, "section-title").casefold()
    previous_title = (
        child_text(previous, "section-title").casefold()
        if local_name(previous) == "section" and first_child(previous, "label") is None
        else ""
    )
    if not following:
        if (
            previous_title == "funding"
            and first_descendant(previous, "grant-sponsor") is not None
            and title == "declarations of competing interest"
            and first_child(first_child(article, "tail"), "bibliography") is not None
        ):
            return {previous: "back_matter", last: "back_matter"}
        return {}
    if local_name(following[0]) != "conflict-of-interest":
        return {}
    if title == "credit authorship contribution statement":
        credited = {a.display_name for a in authors if a.contribution_ids}
        if not any(
            normalize_text("".join(b.itertext())).removesuffix(":").strip() in credited
            for b in iter_descendants(last, "bold")
        ):
            return {}
    elif (
        title != "funding information"
        or first_descendant(last, "grant-sponsor") is None
    ):
        return {}
    result = {last: "back_matter"}
    if previous_title == "author contributions":
        result[previous] = "back_matter"
    elif (
        previous_title in {"code availability", "data accessibility statement"}
        and first_descendant(previous, "inter-ref") is not None
    ):
        result[previous] = (
            "code_availability"
            if previous_title == "code availability"
            else "data_availability"
        )
    return result


def read_front(
    article: ET.Element, url: str
) -> tuple[dict[ET.Element, list[Section]], dict[str, Any], dict[ET.Element, str]]:
    """Use explicit group references for author, institution and note associations."""
    front: dict[ET.Element, list[Section]] = defaultdict(list)
    authors: list[AuthorRecord] = []
    affiliations: list[AffiliationRecord] = []
    notes: list[AuthorNoteRecord] = []
    roles: list[ContributionRecord] = []
    language = "{http://www.w3.org/XML/1998/namespace}lang"
    head = first_child(article, "head")
    for owner in iter_children(head if head is not None else article):
        name = local_name(owner)
        if name == "author-group":
            bindings: dict[str, list[AuthorRecord]] = defaultdict(list)
            for node in owner:
                if local_name(node) not in {"author", "collaboration"}:
                    continue
                display = (
                    _extract_author_name(node)
                    if local_name(node) == "author"
                    else normalize_text("".join(node.itertext()))
                )
                if not display:
                    continue
                ref = source_ref(node, "author")
                author = AuthorRecord(
                    node.get("id") or ref.node_path,
                    display,
                    len(authors),
                    source_selector=ref.node_path,
                )
                authors.append(author)
                for target in iter_descendants(node, "cross-ref"):
                    for key in target.get("refid", "").split():
                        if author not in bindings[key]:
                            bindings[key].append(author)
                if identifier := node.get("orcid"):
                    author.identifiers.append(identifier)
                    if orcid := orcid_identity(identifier):
                        target_url, bare = orcid
                        line = Paragraph(
                            ref,
                            (
                                Text(ref, display + ": "),
                                Link(ref, target_url, (Text(ref, "ORCID " + bare),)),
                            ),
                        )
                        front[owner].append(
                            Section(
                                "",
                                2,
                                "front_matter",
                                segments=(line,),
                                source_selector=ref.node_path,
                            )
                        )
                for role in iter_children(node, "contributor-role"):
                    loc = source_ref(role, "contribution").node_path
                    key = role.get("id") or loc
                    text = normalize_text("".join(role.itertext()))
                    author.contribution_ids.append(key)
                    roles.append(
                        ContributionRecord(
                            key,
                            "contributor-role",
                            [author.author_id],
                            text,
                            [role.attrib["role"]]
                            if role.get("role", "").startswith(("http://", "https://"))
                            else [],
                            loc,
                        )
                    )
            for node in owner:
                kind = local_name(node)
                if kind not in {"affiliation", "correspondence", "footnote"}:
                    continue
                ref = source_ref(node, kind)
                key = node.get("id") or ref.node_path
                label = child_text(node, "label")
                display_label = label
                associated = bindings[key]
                parts: list[Segment] = []
                if kind == "footnote":
                    title = "Article notes"
                    marker = first_child(node, "label")
                    # Consume the complete note. Only the direct label moves
                    # next to its author names; the label tail stays in place.
                    read_container(
                        node,
                        parts,
                        source_url=url,
                        components={source_ref(marker, "label").node_path: ()}
                        if marker is not None
                        else None,
                    )
                    text = _note_text(parts)
                else:
                    if kind == "affiliation":
                        data = first_child(node, "textfn")
                        if data is None:
                            data = first_child(node, "source-text")
                        title = "Affiliations" if not affiliations else ""
                    else:
                        data = first_child(node, "text")
                        title = "Correspondence"
                    if data is None:
                        data = node
                        display_label = ""
                    contents = read_inline(data, source_url=url)
                    text = normalize_text("".join(data.itertext()))
                    if contents:
                        parts.append(Paragraph(ref, contents))
                if kind == "affiliation":
                    affiliations.append(
                        AffiliationRecord(key, label or None, text, ref.node_path)
                    )
                    for person in associated:
                        person.affiliation_ids.append(key)
                else:
                    notes.append(
                        AuthorNoteRecord(
                            key,
                            kind,
                            [p.author_id for p in associated],
                            text,
                            [
                                item.destination
                                for item in walk_content(parts)
                                if isinstance(item, Link)
                            ],
                            ref.node_path,
                        )
                    )
                    for person in associated:
                        person.note_ids.append(key)
                prefix = " ".join(
                    filter(
                        None,
                        (
                            ", ".join(p.display_name for p in associated),
                            display_label,
                        ),
                    )
                )
                lead: tuple[Inline, ...] = ()
                if node.get("id"):
                    lead = (xml_anchor(node),)
                if prefix:
                    lead = (*lead, Text(ref, prefix + " "))
                if parts and isinstance(parts[0], Paragraph):
                    parts[0] = replace(parts[0], content=lead + parts[0].content)
                elif lead:
                    parts.insert(0, Paragraph(ref, lead))
                if parts:
                    front[owner].append(
                        Section(
                            title,
                            2,
                            "front_matter",
                            segments=tuple(parts),
                            source_selector=ref.node_path,
                        )
                    )
        elif name in {
            "dochead",
            "alt-title",
            "miscellaneous",
        }:
            title = {
                "dochead": "Article category",
                "alt-title": "Translated title",
            }.get(name, "Article notes")
            blocks = read_blocks(owner, source_url=url)
            if blocks:
                front[owner].append(
                    Section(
                        title,
                        2,
                        "front_matter",
                        segments=blocks,
                        language=owner.get(language),
                        source_selector=source_ref(owner, "front").node_path,
                    )
                )
    awards: dict[str, list[str]] = defaultdict(list)
    for grant in iter_descendants(article, "grant-number"):
        for key in (grant.get("refid") or grant.get("rid", "")).split():
            awards[key].append(normalize_text("".join(grant.itertext())))
    funding = []
    for sponsor in iter_descendants(article, "grant-sponsor"):
        ref = source_ref(sponsor, "funding")
        name_text = normalize_text("".join(sponsor.itertext()))
        funding.append(
            FundingRecord(
                sponsor.get("id") or ref.node_path,
                name_text,
                awards[sponsor.get("id", "")],
                [],
                name_text,
                ref.node_path,
            )
        )
    statements = _closing_statements(article, authors)
    for section in statements:
        if child_text(section, "section-title").casefold() != "author contributions":
            continue
        names = Counter(a.display_name for a in authors)
        for paragraph in iter_children(section, "para"):
            path = source_ref(paragraph, "contribution").node_path
            key = paragraph.get("id") or path
            text = normalize_text("".join(paragraph.itertext()))
            links = [
                href
                for n in paragraph.iter()
                if (href := n.get(XLINK_HREF) or n.get("href"))
            ]
            ids = []
            for author in authors:
                name = author.display_name
                if (
                    names[name] == 1
                    and " " in name
                    and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text)
                ):
                    ids.append(author.author_id)
                    author.contribution_ids.append(key)
            roles.append(
                ContributionRecord(key, "contribution", ids, text, links, path)
            )
    attribution: dict[str, list[Any]] = dict(
        author_records=authors,
        affiliations=affiliations,
        author_notes=notes,
        contributions=roles,
        funding=funding,
    )
    return (
        front,
        {k: [asdict(row) for row in rows] for k, rows in attribution.items() if rows},
        statements,
    )


def build_article_structure(
    *,
    metadata: Mapping[str, Any],
    xml_body: bytes,
    source_url: str = "",
    xml_root: ET.Element | None = None,
) -> ArticleStructure | None:
    original = (
        xml_root if xml_root is not None else elsevier_xml_root_from_payload(xml_body)
    )
    if original is None:
        return None
    root = deepcopy(original)
    sources = DocumentSources.xml(xml_body, source_url, root, original=original)
    sources.remember_metadata(metadata)
    inputs = SourceInputs(primary=xml_body, sources=sources)
    refs = extract_elsevier_asset_references(xml_body, xml_root=original)
    article = first_descendant(root, "article")
    if article is None:
        article = root
    head = first_child(article, "head")
    core = first_descendant(root, "coredata")
    title = first_child(head, "title")
    if title is None:
        title = first_child(core, "title")
    merged = dict(metadata)
    doi = normalize_doi(metadata.get("doi") or child_text(core, "doi"))
    if journal := child_text(core, "publicationName"):
        merged["journal_title"] = journal
    if category := child_text(core, "pubType"):
        merged["article_type"] = category
    if date := child_text(core, "coverDate"):
        merged["publication_dates"] = [
            *publication_date("unspecified", date, "elsevier:prism:coverDate"),
            *(metadata.get("publication_dates") or []),
        ]
    if license_url := child_text(core, "openaccessUserLicense"):
        merged["license_urls"] = list(
            dict.fromkeys([*(metadata.get("license_urls") or []), license_url])
        )
    with sources.extract("elsevier", doi or source_url, "xml_api") as registry:
        if title is not None:
            merged["title"] = inline_text(
                read_inline(title, source_url=source_url), registry.resolve
            )
        front, attribution, statements = read_front(article, source_url)
        merged.update(attribution)
        if records := attribution.get("author_records"):
            merged["authors"] = [r["display_name"] for r in records]
        if doi:
            merged["doi"] = doi
        merged["keywords"] = list(
            dict.fromkeys(
                [
                    *(metadata.get("keywords") or []),
                    *(
                        normalize_text("".join(word.itertext()))
                        for group in iter_descendants(article, "keywords")
                        for word in iter_descendants(group, "keyword")
                        if "".join(word.itertext()).strip()
                    ),
                ]
            )
        )
        materials = elsevier_materials(inputs, refs, include_manuscript=True)
        sections = read_elsevier_sections(
            article, sources, refs, materials, front, statements
        )
        references = extract_elsevier_references(article, source_url=source_url)
        semantic_losses, notes = xml_conversion_diagnostics(sources)
    return ArticleStructure(
        inputs,
        merged,
        [s for s in sections if s.kind == "abstract"],
        [s for s in sections if s.kind != "abstract"],
        registry.asset_rows(),
        references,
        semantic_losses,
        notes,
    )

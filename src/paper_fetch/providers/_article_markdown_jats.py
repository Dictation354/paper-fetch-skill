"""Generic NLM/JATS XML extraction helpers."""

from __future__ import annotations

import calendar
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable, Iterator, Mapping
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
from itertools import groupby, takewhile
from typing import Any

from ..extraction.markdown_render import MarkdownList, render_list
from ..formula.validation import formula_document
from ..models import Section, SemanticLosses
from ..models.render import render_section
from ..publication_dates import PublicationDate, publication_date
from ..publisher_identity import extract_doi, normalize_doi
from ..reason_codes import (
    STRUCTURED_ARTICLE_NOT_FULLTEXT,
    STRUCTURED_MISSING_BODY_SECTIONS,
)
from ..utils import dedupe_authors, normalize_text
from ..xml_security import XmlParseFailure, parse_xml
from ._article_markdown_common import (
    XLINK_TITLE,
    _normalize_xml_character_data,
    child_text,
    first_child,
    first_descendant,
    iter_children,
    iter_descendants,
    join_xml_inline_parts,
    normalize_inline_markup_text,
    normalize_lines,
    render_figure_block,
    render_inline_text,
    render_orcid,
    render_table_block,
    split_xml_inline_blocks,
    xml_conversion_diagnostics,
    xml_local_name,
)
from ._article_markdown_jats_blocks import (
    _GRAPHICS,
    JATS_BLOCK_LOCAL_NAMES,
    _element_id,
    _figure_entries,
    _heading_text,
    _href,
    _object_text_nodes,
    _render_paragraph_texts,
    _render_supplementary_materials,
    _representation_key,
    _supplementary_entries,
    _table_entry,
    _table_grid,
    _urljoin,
)
from ._article_markdown_math import FormulaRenderResult, render_display_formula_result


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


def _text_from_first_descendant(element: ET.Element | None, local_name: str) -> str:
    return normalize_text(render_inline_text(first_descendant(element, local_name)))


def _extract_contrib_name(contrib: ET.Element) -> str:
    name = first_child(contrib, "name")
    if name is not None:
        given = normalize_text(
            child_text(name, "given-names") or child_text(name, "given-name")
        )
        surname = normalize_text(child_text(name, "surname"))
        if given or surname:
            return normalize_text(" ".join(item for item in (given, surname) if item))
    return normalize_text(
        child_text(contrib, "collab") or child_text(contrib, "collaboration")
    )


def extract_jats_authors(root: ET.Element) -> list[str]:
    authors: list[str] = []
    for contrib in iter_descendants(root, "contrib"):
        contrib_type = normalize_text(str(contrib.get("contrib-type") or "")).lower()
        if contrib_type and contrib_type != "author":
            continue
        name = _extract_contrib_name(contrib)
        if name:
            authors.append(name)
    return dedupe_authors(authors)


def _article_meta(root: ET.Element) -> ET.Element | None:
    front = first_child(root, "front")
    return first_descendant(front, "article-meta")


def _journal_meta(root: ET.Element) -> ET.Element | None:
    front = first_child(root, "front")
    return first_descendant(front, "journal-meta")


def _article_id(article_meta: ET.Element | None, pub_id_type: str) -> str:
    for node in iter_children(article_meta, "article-id"):
        if normalize_text(str(node.get("pub-id-type") or "")).lower() == pub_id_type:
            return normalize_text("".join(node.itertext()))
    return ""


def _publication_dates(article_meta: ET.Element | None) -> list[PublicationDate]:
    dates = []
    for node in iter_children(article_meta, "pub-date"):
        raw_kind = str(
            node.get("pub-type")
            or node.get("date-type")
            or node.get("publication-format")
            or "unspecified"
        )
        kind = {"epub": "online", "ppub": "print", "electronic": "online"}.get(
            raw_kind, raw_kind
        )
        parts = [
            normalize_text(child_text(node, key)) for key in ("year", "month", "day")
        ]
        year, month, day = parts
        months = {
            name.casefold(): index
            for names in (calendar.month_name, calendar.month_abbr)
            for index, name in enumerate(names)
            if name
        }
        month_number = months.get(month.casefold().rstrip(".")) or (
            int(month) if month.isdecimal() else None
        )
        if year and month_number and 1 <= month_number <= 12:
            parts[1] = f"{month_number:02d}"
            if day.isdecimal():
                parts[2] = day.zfill(2)
        value = "-".join(part for part in parts if part)
        dates.extend(publication_date(kind, value, "jats:pub-date:" + raw_kind))
    return dates


def _license_urls(article_meta: ET.Element | None) -> list[str]:
    urls: list[str] = []
    permissions = first_child(article_meta, "permissions")
    for node in iter_descendants(permissions, "ext-link"):
        href = _href(node)
        if href and href not in urls:
            urls.append(href)
    return urls


def extract_jats_metadata(
    root: ET.Element,
    *,
    base_metadata: Mapping[str, Any] | None = None,
    source_url: str = "",
) -> dict[str, Any]:
    base = dict(base_metadata or {})
    article_meta = _article_meta(root)
    journal_meta = _journal_meta(root)
    title_group = first_child(article_meta, "title-group")
    title = _text_from_first_descendant(title_group, "article-title") or normalize_text(
        render_inline_text(first_child(article_meta, "article-title"))
    )
    response_doi = normalize_doi(_article_id(article_meta, "doi"))
    doi = response_doi or normalize_doi(str(base.get("doi") or ""))
    journal_title = _text_from_first_descendant(journal_meta, "journal-title")
    abstract_node = first_child(article_meta, "abstract")
    abstract_text = normalize_text("\n\n".join(_render_paragraph_texts(abstract_node)))
    article_type = normalize_text(
        str(root.get("article-type") or base.get("article_type") or "")
    )

    metadata = dict(base)
    metadata.update(
        {
            "title": title or normalize_text(str(base.get("title") or "")) or None,
            "doi": doi or normalize_doi(str(base.get("doi") or "")) or None,
            "journal_title": journal_title
            or normalize_text(str(base.get("journal_title") or ""))
            or None,
            "publication_dates": [
                *_publication_dates(article_meta),
                *(base.get("publication_dates") or []),
            ],
            "relations": [
                *(base.get("relations") or []),
                *[
                    {
                        "kind": node.get("related-article-type") or "unspecified",
                        "doi": normalize_doi(_href(node).removeprefix("info:doi/")),
                        "source": "jats:related-article",
                    }
                    for node in iter_descendants(article_meta, "related-article")
                    if _href(node)
                    and (
                        node.get("ext-link-type") == "doi"
                        or _href(node).startswith("info:doi/")
                    )
                ],
            ],
            "authors": extract_jats_authors(root) or list(base.get("authors") or []),
            "abstract": abstract_text
            or normalize_text(str(base.get("abstract") or ""))
            or None,
            "landing_page_url": normalize_text(
                str(base.get("landing_page_url") or source_url or "")
            )
            or None,
            "license_urls": list(
                dict.fromkeys(
                    [
                        *list(base.get("license_urls") or []),
                        *_license_urls(article_meta),
                    ]
                )
            ),
            "references": list(base.get("references") or []),
            "article_type": article_type or None,
            "identity_evidence": {
                key: value
                for key, value in {
                    "doi": response_doi or None,
                    "title": title or None,
                }.items()
                if value
            },
        }
    )
    return metadata


def _flush_paragraph_parts(lines: list[str], parts: list[str]) -> None:
    text = normalize_inline_markup_text(join_xml_inline_parts(parts))
    parts.clear()
    if text:
        lines.extend([text, ""])


def _render_jats_object(
    owner: ET.Element,
    *,
    source_url: str,
    assets: list[dict[str, Any]],
    table_entries: list[dict[str, Any]],
    formula_renders: list[FormulaRenderResult],
) -> list[str]:
    kind = xml_local_name(owner.tag)
    figures = (
        _figure_entries(
            owner,
            source_url,
            fallback_key=owner.get("data-paper-fetch-figure-key", ""),
        )
        if kind == "fig"
        else {}
    )
    table_key = _element_id(owner) or f"jats:table:{len(assets) + 1}"
    grids: list[dict[str, Any]] = []
    captions = []
    notes = []
    lines = []
    doi_node = next(
        (
            node
            for node in iter_children(owner, "object-id")
            if node.get("pub-id-type") == "doi"
        ),
        None,
    )
    object_doi = normalize_doi(doi_node.text) if doi_node is not None else ""
    children = [owner] if kind == "table" else _source_children(owner)
    for child in children:
        name = xml_local_name(child.tag)
        if name == "object-id":
            if child is doi_node and object_doi and first_child(owner, "label") is None:
                lines.extend([f"[{object_doi}](https://doi.org/{object_doi})", ""])
            continue
        if name == "label":
            label = render_inline_text(child, source_url=source_url)
            if label:
                if object_doi:
                    label = f"[{label}](https://doi.org/{object_doi})"
                lines.extend([f"**{label}**" if kind == "fig" else label, ""])
        elif child in figures:
            panel = figures[child]
            assets.append(panel)
            if panel.get("link"):
                lines.extend(render_figure_block(panel))
        elif kind != "fig" and name in {"table", "alternatives", *_GRAPHICS}:
            if not grids and not _element_id(owner):
                table_key = _element_id(_table_grid(child)) or table_key
            key = _representation_key(table_key, child, len(grids) + 1)
            entry = _table_entry(owner, child, source_url, key=key, caption="")
            if entry is not None:
                assets.append(entry)
                grids.append(entry)
                table_entries.append(entry)
                # The owner's label and notes are rendered at their XML positions.
                # The renderer's leading label is still needed as the image alt.
                rendered = render_table_block(entry)
                lines.extend(
                    rendered[2:]
                    if first_child(owner, "label") is not None or len(grids) > 1
                    else rendered
                )
        elif name in JATS_BLOCK_LOCAL_NAMES:
            _append_embedded_block(
                child,
                lines=lines,
                source_url=source_url,
                assets=assets,
                table_entries=table_entries,
                formula_renders=formula_renders,
            )
        else:
            for part in _object_text_nodes(child):
                block = _render_paragraph_block(
                    part,
                    source_url=source_url,
                    assets=assets,
                    table_entries=table_entries,
                    formula_renders=formula_renders,
                )
                lines.extend(block)
                text = normalize_lines(block).strip()
                if name == "caption" and text:
                    captions.append(text)
                elif name in {"table-wrap-foot", "fn"} and text:
                    notes.append(text)

    caption = normalize_text("\n\n".join(captions))
    if figures:
        next(iter(figures.values()))["caption"] = caption
        if None in figures:
            assets.append(figures[None])
    elif not grids and kind != "fig" and caption:
        entry = _table_entry(owner, None, source_url, key=table_key, caption=caption)
        assert entry is not None
        assets.append(entry)
        grids.append(entry)
        table_entries.append(entry)
        lines.extend([entry["fallback_message"], ""])
    if grids:
        grids[0].update(caption=caption, footnotes=notes)
    return lines


def _append_embedded_block(
    node: ET.Element,
    *,
    lines: list[str],
    source_url: str,
    assets: list[dict[str, Any]],
    table_entries: list[dict[str, Any]],
    formula_renders: list[FormulaRenderResult],
) -> bool:
    local_name = xml_local_name(node.tag)
    if local_name in {"fig", "table-wrap", "table"}:
        lines.extend(
            _render_jats_object(
                node,
                source_url=source_url,
                assets=assets,
                table_entries=table_entries,
                formula_renders=formula_renders,
            )
        )
        return True
    if local_name == "supplementary-material":
        content = _render_supplementary_materials(node, source_url)
        lines.extend(
            content[2:] or [render_inline_text(node, source_url=source_url), ""]
        )
        return True
    if local_name == "disp-formula":
        result = render_display_formula_result(node, source_url=source_url)
        if result.lines:
            formula_renders.append(result)
            owner = _element_id(node) or f"jats:formula:{len(assets) + 1}"
            for index, formula in enumerate(result.assets, 1):
                key = owner if len(result.assets) == 1 else f"{owner}:{index}"
                assets.append(dict(formula, key=key, anchor_key=key))
            lines.extend(result.lines)
        return True
    if local_name == "list":
        list_type = normalize_text(str(node.get("list-type") or "")).lower()
        lines.extend(
            _render_list(
                node,
                ordered=list_type in {"order", "ordered", "decimal"},
                source_url=source_url,
                render_contents=lambda item: _render_blocks(
                    _source_children(item),
                    heading_level=2,
                    source_url=source_url,
                    assets=assets,
                    table_entries=table_entries,
                    formula_renders=formula_renders,
                ),
            )
        )
        return True
    return False


def _pure_code_paragraph(paragraph: ET.Element) -> str | None:
    children = list(paragraph)
    if xml_local_name(paragraph.tag) != "p" or not children:
        return None
    if (paragraph.text or "").strip() or not all(
        xml_local_name(child.tag) in {"monospace", "break"}
        and not (child.tail or "").strip()
        for child in children
    ):
        return None
    return "".join(
        "\n" if xml_local_name(child.tag) == "break" else "".join(child.itertext())
        for child in children
    )


def _code_block(code: str) -> list[str]:
    fence = "`" * max(
        3, max((len(m[0]) + 1 for m in re.finditer(r"`+", code)), default=0)
    )
    return [fence, code, fence, ""]


def _render_paragraph_block(
    paragraph: ET.Element,
    *,
    source_url: str,
    assets: list[dict[str, Any]],
    table_entries: list[dict[str, Any]],
    formula_renders: list[FormulaRenderResult],
) -> list[str]:
    code = _pure_code_paragraph(paragraph)
    if code is not None:
        return _code_block(code)

    blocks = {
        n
        for n in paragraph.iter()
        if isinstance(n.tag, str) and xml_local_name(n.tag) in JATS_BLOCK_LOCAL_NAMES
    }

    def render_inline(node: ET.Element) -> str:
        start = len(formula_renders)
        text = render_inline_text(
            node,
            skip_local_names=JATS_BLOCK_LOCAL_NAMES,
            formula_renders=formula_renders,
            source_url=source_url,
        )
        for result in formula_renders[start:]:
            for formula in result.assets:
                key = f"jats:inline-formula:{len(assets) + 1}"
                assets.append(dict(formula, key=key, anchor_key=key))
        return text

    if not blocks:
        text = render_inline(paragraph)
        return [text, ""] if text else []

    lines: list[str] = []
    for piece in split_xml_inline_blocks(paragraph, blocks):
        if piece in blocks:
            _append_embedded_block(
                piece,
                lines=lines,
                source_url=source_url,
                assets=assets,
                table_entries=table_entries,
                formula_renders=formula_renders,
            )
            continue
        paragraph_parts = [_normalize_xml_character_data(piece.text)]
        for child in iter_children(piece):
            wrapper = ET.Element("p")
            tail = child.tail
            child.tail = None
            wrapper.append(child)
            paragraph_parts.append(render_inline(wrapper))
            paragraph_parts.append(_normalize_xml_character_data(tail))
        _flush_paragraph_parts(lines, paragraph_parts)
    return lines


def _render_list(
    node: ET.Element,
    *,
    ordered: bool,
    source_url: str,
    render_contents: Callable[[ET.Element], list[str]],
) -> list[str]:
    def children(parent: ET.Element) -> Iterator[ET.Element]:
        for child in _source_children(parent):
            if (
                xml_local_name(child.tag) != "list-item"
                and first_descendant(child, "list-item") is not None
            ):
                yield from children(child)
            else:
                yield child

    lines = []
    for is_items, group in groupby(
        children(node), lambda n: xml_local_name(n.tag) == "list-item"
    ):
        if not is_items:
            for child in group:
                lines.extend(render_contents(child))
            continue
        items = []
        has_labels = False
        for item in group:
            label = render_inline_text(
                first_child(item, "label"), source_url=source_url
            )
            if label:
                has_labels = True
                label = re.sub(r"^(\d{1,9})([.)])$", r"\1\\\2", label)
            content = "\n".join(render_contents(item)).strip()
            items.append(" ".join(filter(None, (label, content))))
        if node.get("list-type") == "simple":
            lines.extend(line for item in items if item for line in (item, ""))
        else:
            lines.extend(
                render_list(
                    MarkdownList(items=items, ordered=ordered and not has_labels)
                )
            )
    return lines


def _render_blocks(
    children: Iterable[ET.Element],
    *,
    heading_level: int,
    source_url: str,
    assets: list[dict[str, Any]],
    table_entries: list[dict[str, Any]],
    formula_renders: list[FormulaRenderResult],
) -> list[str]:
    lines: list[str] = []
    code_parts: list[str] = []
    for child in children:
        code = _pure_code_paragraph(child)
        if code is not None:
            code_parts.append(code)
            continue
        if code_parts:
            lines.extend(_code_block("\n".join(code_parts)))
            code_parts.clear()
        local_name = xml_local_name(child.tag)
        if local_name in {"title", "label"}:
            continue
        if local_name == "disp-quote":
            quote = _render_blocks(
                _source_children(child),
                heading_level=heading_level,
                source_url=source_url,
                assets=assets,
                table_entries=table_entries,
                formula_renders=formula_renders,
            )
            lines.extend(
                [
                    *(
                        f"> {line}".rstrip()
                        for line in normalize_lines(quote).strip().splitlines()
                    ),
                    "",
                ]
            )
            continue
        if local_name == "term":
            term = render_inline_text(child, source_url=source_url)
            if term:
                lines.extend([f"**{term}**", ""])
            continue
        if local_name == "sec":
            child_lines = _render_blocks(
                _source_children(child),
                heading_level=heading_level + 1,
                source_url=source_url,
                assets=assets,
                table_entries=table_entries,
                formula_renders=formula_renders,
            )
            heading = _heading_text(child)
            if heading and child_lines:
                lines.extend([f"{'#' * heading_level} {heading}", ""])
            lines.extend(child_lines)
            continue
        if local_name == "p":
            lines.extend(
                _render_paragraph_block(
                    child,
                    source_url=source_url,
                    assets=assets,
                    table_entries=table_entries,
                    formula_renders=formula_renders,
                )
            )
            continue
        if local_name in {"fig", "table-wrap", "table", "disp-formula"}:
            _append_embedded_block(
                child,
                lines=lines,
                source_url=source_url,
                assets=assets,
                table_entries=table_entries,
                formula_renders=formula_renders,
            )
            continue
        if local_name in {"supplementary-material", "inline-supplementary-material"}:
            continue
        if local_name == "list":
            list_type = normalize_text(str(child.get("list-type") or "")).lower()
            lines.extend(
                _render_list(
                    child,
                    ordered=list_type in {"order", "ordered", "decimal"},
                    source_url=source_url,
                    render_contents=lambda item: _render_blocks(
                        _source_children(item),
                        heading_level=heading_level,
                        source_url=source_url,
                        assets=assets,
                        table_entries=table_entries,
                        formula_renders=formula_renders,
                    ),
                )
            )
            continue
        if local_name in {"notes", "ack", "app"}:
            heading = normalize_text(child_text(child, "title")) or _note_heading(child)
            child_lines = _render_blocks(
                _source_children(child),
                heading_level=heading_level + 1,
                source_url=source_url,
                assets=assets,
                table_entries=table_entries,
                formula_renders=formula_renders,
            )
            if heading and child_lines:
                lines.extend([f"{'#' * heading_level} {heading}", ""])
            lines.extend(child_lines)
            continue
        lines.extend(
            _render_blocks(
                _source_children(child),
                heading_level=heading_level,
                source_url=source_url,
                assets=assets,
                table_entries=table_entries,
                formula_renders=formula_renders,
            )
        )
    if code_parts:
        lines.extend(_code_block("\n".join(code_parts)))
    return lines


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


def _reference_year(ref: ET.Element) -> str:
    for node in iter_descendants(ref, "year"):
        year = normalize_text("".join(node.itertext()))
        if year:
            return year
    match = re.search(r"\b(19|20)\d{2}\b", normalize_text(" ".join(ref.itertext())))
    return match.group(0) if match else ""


def _reference_title(ref: ET.Element) -> str:
    for local_name in ("article-title", "chapter-title", "source"):
        title = _text_from_first_descendant(ref, local_name)
        if title:
            return title
    return ""


def _reference_doi(ref: ET.Element) -> str:
    for node in iter_descendants(ref, "pub-id"):
        if normalize_text(str(node.get("pub-id-type") or "")).lower() == "doi":
            doi = normalize_doi("".join(node.itertext()))
            if doi:
                return doi
    for node in iter_descendants(ref, "ext-link"):
        for value in (_href(node), "".join(node.itertext())):
            extracted_doi = extract_doi(value)
            if extracted_doi:
                return normalize_doi(extracted_doi) or ""
    fallback_doi = extract_doi(" ".join(ref.itertext()))
    return normalize_doi(fallback_doi) if fallback_doi else ""


_CITATIONS = {"citation", "element-citation", "mixed-citation", "nlm-citation"}


def _reference_parts(ref: ET.Element) -> Iterator[ET.Element]:
    for child in iter_children(ref):
        name = xml_local_name(child.tag)
        if name in _CITATIONS or name == "note":
            yield child
        elif name == "citation-alternatives":
            versions: dict[str, ET.Element] = {}
            for version in iter_children(child):
                tag = xml_local_name(version.tag)
                if tag in _CITATIONS:
                    lang = version.get("{http://www.w3.org/XML/1998/namespace}lang", "")
                    if (
                        lang not in versions
                        or tag == "mixed-citation"
                        and xml_local_name(versions[lang].tag) != tag
                    ):
                        versions[lang] = version
            yield from versions.values()


def extract_jats_references(
    root: ET.Element, *, mixed_citation_only: bool = False, source_url: str = ""
) -> list[dict[str, Any]]:
    references: list[dict[str, Any]] = []
    for index, ref in enumerate(iter_descendants(root, "ref"), start=1):
        label = normalize_text(child_text(ref, "label"))
        parts = list(_reference_parts(ref)) or [ref]
        citation = next(
            (part for part in parts if xml_local_name(part.tag) != "note"), None
        )
        use_mixed_body = (
            mixed_citation_only
            and citation is not None
            and xml_local_name(citation.tag) == "mixed-citation"
        )
        paragraphs = []
        for part in parts:
            nodes = (
                _object_text_nodes(part)
                if xml_local_name(part.tag) == "note"
                else (part,)
            )
            for node in nodes:
                text = render_inline_text(
                    node,
                    source_url=source_url,
                    skip_local_names={"label"} if node is ref else None,
                )
                if text:
                    paragraphs.append(text)
        body = "\n\n".join(paragraphs)
        if not body:
            continue
        raw_label = (
            label.rstrip(".") if label.rstrip(".").isdigit() else label or str(index)
        )
        raw = f"{raw_label}. {body}" if raw_label.isdigit() else f"[{raw_label}] {body}"
        references.append(
            {
                "raw": body
                if use_mixed_body and not label.rstrip(".").isdecimal()
                else raw,
                "doi": (_reference_doi(citation) or None)
                if citation is not None
                else None,
                "title": (_reference_title(citation) or None)
                if citation is not None
                else None,
                "year": (_reference_year(citation) or None)
                if citation is not None
                else None,
            }
        )
    return references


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


def _source_children(parent: ET.Element) -> Iterator[ET.Element]:
    """Keep mixed character data and inline markup around structural children."""
    paragraph = ET.Element("p")
    paragraph.text = parent.text
    for child in iter_children(parent):
        if xml_local_name(child.tag) in {
            "italic",
            "bold",
            "ext-link",
            "xref",
            "sub",
            "sup",
            "inline-formula",
            "monospace",
            "named-content",
            "styled-content",
            "email",
            "break",
        }:
            paragraph.append(deepcopy(child))
            continue
        if len(paragraph) or (paragraph.text or "").strip():
            yield paragraph
        yield child
        paragraph = ET.Element("p")
        paragraph.text = child.tail
    if len(paragraph) or (paragraph.text or "").strip():
        yield paragraph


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
                sections.append(replace(current, text=text))
                current = replace(current, heading="")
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
                        Section(heading, depth, kind, "", child_path),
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


@formula_document(new_document=True)
def parse_jats_xml(
    xml_body: bytes,
    *,
    source_url: str = "",
    base_metadata: Mapping[str, Any] | None = None,
    xml_root: ET.Element | None = None,
    mixed_citation_only: bool = False,
) -> JatsExtraction | None:
    try:
        root = (
            xml_root
            if xml_root is not None
            else parse_xml(
                xml_body,
                source="JATS XML payload",
                allow_external_doctype=True,
            )
        )
    except XmlParseFailure:
        return None
    if not isinstance(root.tag, str) or xml_local_name(root.tag) != "article":
        return None

    metadata = extract_jats_metadata(
        root, base_metadata=base_metadata, source_url=source_url
    )
    article_meta = _article_meta(root)
    assets: list[dict[str, Any]] = []
    table_entries: list[dict[str, Any]] = []
    formula_renders: list[FormulaRenderResult] = []
    for number, figure in enumerate(iter_descendants(root, "fig"), 1):
        if not _element_id(figure):
            figure.set("data-paper-fetch-figure-key", f"jats:fig:{number}")
    retained, abstract_sections, body_paragraphs, body_section_count = _source_sections(
        root,
        source_url=source_url,
        assets=assets,
        table_entries=table_entries,
        formula_renders=formula_renders,
    )
    body_paragraph_count = len(body_paragraphs)
    body_char_count = sum(map(len, body_paragraphs))
    keywords = [
        render_inline_text(word)
        for group in iter_children(article_meta, "kwd-group")
        for word in iter_children(group, "kwd")
    ]
    if keywords:
        metadata["keywords"] = list(
            dict.fromkeys([*keywords, *(metadata.get("keywords") or [])])
        )
    markdown_text = "\n\n".join(render_section(section) for section in retained)
    assets.extend(_supplementary_entries(root, source_url))
    references = extract_jats_references(
        root, mixed_citation_only=mixed_citation_only, source_url=source_url
    )
    if references:
        metadata["references"] = references

    semantic_losses, conversion_notes = xml_conversion_diagnostics(
        table_entries, formula_renders
    )
    return JatsExtraction(
        metadata=metadata,
        abstract_sections=abstract_sections,
        markdown_text=markdown_text,
        assets=assets,
        references=references,
        semantic_losses=semantic_losses,
        conversion_notes=conversion_notes,
        article_type=normalize_text(str(metadata.get("article_type") or "")) or None,
        body_section_count=body_section_count,
        body_sections=retained,
        body_paragraph_count=body_paragraph_count,
        body_char_count=body_char_count,
    )


__all__ = [
    "JatsBodyAvailability",
    "JatsExtraction",
    "assess_jats_body_availability",
    "extract_jats_authors",
    "extract_jats_metadata",
    "extract_jats_references",
    "parse_jats_xml",
]

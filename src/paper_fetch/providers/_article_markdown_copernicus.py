"""Copernicus adapters around the shared NLM/JATS XML renderer."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import replace
from itertools import pairwise
from typing import Any

from bs4 import BeautifulSoup

from ..extraction.source_ledger import DocumentSources
from ..reason_codes import OFFICIAL_FULL_SIZE_NOT_EXPOSED
from ..utils import normalize_text
from ..xml_security import XmlParseFailure, parse_xml
from ._article_markdown_common import (
    child_text,
    first_child,
    iter_children,
    iter_descendants,
    xml_local_name,
)
from ._article_markdown_jats import parse_jats_xml
from ._jats_body import JatsExtraction

CopernicusExtraction = JatsExtraction


def natbib_label(label: str) -> tuple[str, str] | None:
    """The author(year) label can be followed by the entire author list."""
    short = re.match(r"^(.+?)\s*\((\d{4}[a-z]?)\)", label)
    return (short[1], short[2]) if short else None


def mixed_citation_label(label: str) -> str:
    """The printed citation already includes the authors in a natbib label."""
    return "" if natbib_label(label) else label


def _misplaced_copernicus_body_blocks(
    body: ET.Element | None, back: ET.Element | None
) -> list[ET.Element]:
    """Identify the numbered article body emitted at the start of Copernicus back matter."""
    if body is None or len(body) or normalize_text(body.text):
        return []
    blocks = iter_children(back)
    summary = []
    if (
        blocks
        and xml_local_name(blocks[0].tag) == "notes"
        and blocks[0].get("notes-type") == "specialsection"
    ):
        summary.append(blocks.pop(0))
    if not blocks or blocks[0].get("sec-type") != "intro":
        return []

    sections = []
    for number, block in enumerate(blocks, start=1):
        if (
            xml_local_name(block.tag) != "sec"
            or block.get("sec-type") == "appendix"
            or child_text(block, "label") != str(number)
        ):
            break
        sections.append(block)
    if not any(section.get("sec-type") == "conclusions" for section in sections):
        return []
    return [*summary, *sections]


def _restore_embedded_inline_html(root: ET.Element, sources: DocumentSources) -> None:
    """Copernicus encodes a second layer of inline HTML in XML character data."""
    from bs4 import NavigableString, Tag

    inline_tag = re.compile(r"</?(?:sub|sup|i|b|em|strong|br)\s*/?>", re.I)

    def fragment(text: str | None) -> ET.Element | None:
        if not text or not inline_tag.search(text):
            return None
        raw = ET.Element("named-content")
        # Only the observed formatting tags constitute a second markup layer.
        # Every other angle bracket belongs to the XML character data.
        parts = []
        start = 0
        for match in inline_tag.finditer(text):
            parts.extend([text[start : match.start()].replace("<", "&lt;"), match[0]])
            start = match.end()
        parts.append(text[start:].replace("<", "&lt;"))

        def append(container: ET.Element, fragment: Tag) -> None:
            for child in fragment.children:
                if isinstance(child, NavigableString):
                    if len(container):
                        container[-1].tail = (container[-1].tail or "") + str(child)
                    else:
                        container.text = (container.text or "") + str(child)
                elif isinstance(child, Tag):
                    append(ET.SubElement(container, child.name), child)

        append(raw, BeautifulSoup("".join(parts), "html.parser"))
        return raw

    for node in list(root.iter()):
        if node.tag.rsplit("}", 1)[-1] in {
            "tex-math",
            "code",
            "monospace",
            "preformat",
        }:
            continue
        children = list(node)
        first = fragment(node.text)
        if first is not None:
            node.text = None
            sources.xml_paths.update((n, sources.xml_paths[node]) for n in first.iter())
            node.insert(0, first)
        for child in children:
            tail = fragment(child.tail)
            if tail is not None:
                child.tail = None
                sources.xml_paths.update(
                    (n, sources.xml_paths[child]) for n in tail.iter()
                )
                node.insert(list(node).index(child) + 1, tail)


def _restore_empty_bibliography_xrefs(
    root: ET.Element, source_url: str, sources: DocumentSources
) -> None:
    """Restore only empty citations from their explicitly identified bibliography."""
    references = {
        ref.get("id"): ref for ref in iter_descendants(root, "ref") if ref.get("id")
    }
    for node in iter_descendants(root, "xref"):
        if node.get("ref-type") != "bibr":
            continue
        # pre and post annotate a missing citation. A printed label, including
        # one beside such an annotation, is already the publisher's wording.
        if (node.text or "").strip() or any(
            xml_local_name(child.tag) != "named-content"
            or child.get("content-type") not in {"pre", "post"}
            or (child.tail or "").strip()
            for child in node
        ):
            continue
        post = [child for child in node if child.get("content-type") == "post"]
        node[:] = [child for child in node if child.get("content-type") == "pre"]
        ids = (node.get("rid") or "").split()
        parens = (node.get("id") or "").startswith("paren.")
        node.tag = "named-content"
        node.text = "(" if parens else ""
        sequence = node
        if len(node):
            node[-1].tail = " "
            # A pre-note is a sibling of the citation, outside the rid ordinals.
            sequence = ET.SubElement(node, "named-content")
            sources.xml_paths[sequence] = sources.xml_paths[node]
        for idx, rid in enumerate(ids or [""]):
            child = ET.SubElement(sequence, "xref", rid=rid)
            # All projected links belong to the single native rid sequence.
            sources.xml_paths[child] = sources.xml_paths[node]
            child.tail = "; " if idx + 1 < len(ids) else ""
            ref = references.get(rid)
            if ref is None:
                child.text = (
                    f"[Reference unavailable: {rid}]"
                    if rid
                    else "[Reference unavailable]"
                )
                continue
            label = normalize_text(child_text(ref, "label"))
            if short := natbib_label(label):
                author, year = short
                label = f"{author}, {year}" if parens else f"{author} ({year})"
            if source_url:
                child.set("href", source_url + "#" + rid)
            child.text = label or f"Reference {rid}"
        end = sequence[-1]
        if post:
            end.tail = ", "
            node.extend(post)
            end = post[-1]
        if parens:
            end.tail = ")"


def _copernicus_full_size_score(alternative: Mapping[str, Any]) -> tuple[int, int]:
    specific_use = str(alternative.get("specific_use") or "").strip().lower()
    media_type = str(alternative.get("media_type") or "").strip().lower()
    score = 20 if media_type == "graphic" else 0
    if any(token in specific_use for token in ("original", "full", "high", "large")):
        score += 40
    if any(token in specific_use for token in ("preview", "thumb", "small", "low")):
        score -= 40
    try:
        panel_index = int(alternative.get("panel_index") or 0)
    except (TypeError, ValueError):
        panel_index = 0
    return score, -panel_index


def _restore_empty_object_xrefs(root: ET.Element, source_url: str) -> None:
    parents = {child: parent for parent in root.iter() for child in parent}
    kinds = {
        "fig": "fig",
        "table": "table-wrap",
        "disp-formula": "disp-formula",
        "sec": "sec",
    }
    targets = {
        (kind, node.get("id")): normalize_text(child_text(node, "label"))
        for kind, tag in kinds.items()
        for node in iter_descendants(root, tag)
        if node.get("id")
    }
    for node in iter_descendants(root, "xref"):
        kind = node.get("ref-type", "")
        if kind not in kinds or normalize_text("".join(node.itertext())):
            continue
        ids = (node.get("rid") or "").split()
        labels = [targets.get((kind, rid), "") for rid in ids]
        if labels and all(labels):
            if kind == "sec" and len(ids) == 1 and source_url:
                node.set("href", source_url + "#" + ids[0])
            parent = parents[node]
            index = list(parent).index(node)
            preceding = parent[index - 1].tail if index else parent.text
            # Avoid "Fig. Figure 1" when the publisher puts the object type
            # outside an empty xref but includes it in the target's label.
            if re.search(r"(?:Figs?\.?|Figures?|Tables?)\s*$", preceding or "", re.I):
                labels = [
                    re.sub(r"^(?:Figures?|Figs?\.?|Tables?)\s+", "", label, flags=re.I)
                    for label in labels
                ]
            node.text = ", ".join(labels)


def _separate_copernicus_footnotes(
    root: ET.Element, source: str, sources: DocumentSources
) -> None:
    body = next(iter(iter_descendants(root, "body")), None)
    if body is None:
        return
    notes = ET.Element("notes", {"data-paper-fetch-source": source})
    notes.set("notes-type", "footnotes")
    parents = {child: parent for parent in body.iter() for child in parent}
    for index, node in enumerate(iter_descendants(body, "fn"), 1):
        parent = parents[node]
        # Table footnotes retain their own table scope.
        ancestor = parent
        while ancestor in parents and ancestor.tag.rsplit("}", 1)[-1] not in {
            "table-wrap",
            "table",
        }:
            ancestor = parents[ancestor]
        if ancestor.tag.rsplit("}", 1)[-1] in {"table-wrap", "table"}:
            continue
        marker = normalize_text(child_text(node, "label")) or str(index)
        paragraph = ET.SubElement(notes, "p")
        sources.xml_paths[paragraph] = sources.xml_paths[node]
        rendered_marker = ET.SubElement(paragraph, "sup")
        sources.xml_paths[rendered_marker] = sources.xml_paths[node]
        rendered_marker.text = marker
        rendered_marker.tail = node.text
        for child in node:
            if xml_local_name(child.tag) == "label":
                previous = paragraph[-1]
                previous.tail = (previous.tail or "") + (child.tail or "")
            else:
                paragraph.append(child)
        tail = node.tail
        node.clear()
        node.tag = "sup"
        node.text = marker
        node.tail = tail
    if len(notes):
        sources.xml_paths[notes] = sources.xml_paths[notes[0]]
        body.append(notes)


def _group_copernicus_renditions(root: ET.Element) -> None:
    # The older template labels adjacent preview/original renditions explicitly.
    for fig in iter_descendants(root, "fig"):
        for preview, original in pairwise(iter_children(fig)):
            if (
                xml_local_name(preview.tag) == "inline-graphic"
                and preview.get("specific-use") == "preview"
                and not (preview.tail or "").strip()
                and xml_local_name(original.tag) == "graphic"
                and original.get("specific-use") == "original"
            ):
                index = list(fig).index(preview)
                group = ET.Element("alternatives")
                fig.remove(preview)
                fig.remove(original)
                group.extend([original, preview])
                group.tail, original.tail = original.tail, None
                fig.insert(index, group)


def _promote_copernicus_official_graphics(
    extraction: CopernicusExtraction,
) -> CopernicusExtraction:
    promoted: list[dict[str, Any]] = []
    for raw_asset in extraction.assets:
        asset = dict(raw_asset)
        if str(asset.get("kind") or "").strip().lower() != "figure":
            promoted.append(asset)
            continue
        alternatives = [
            dict(item)
            for item in list(asset.get("alternatives") or [])
            if isinstance(item, Mapping) and str(item.get("url") or "").strip()
        ]
        if not alternatives:
            asset["provenance"] = [OFFICIAL_FULL_SIZE_NOT_EXPOSED]
            promoted.append(asset)
            continue
        selected = max(alternatives, key=_copernicus_full_size_score)
        selected_url = str(selected.get("url") or "").strip()
        specific_use = str(selected.get("specific_use") or "").strip().lower()
        official_graphic = str(selected.get("media_type") or "").lower() == "graphic"
        explicitly_preview = any(
            token in specific_use for token in ("preview", "thumb", "small", "low")
        )
        asset.update(
            {
                "link": selected_url,
                "url": selected_url,
                "original_url": selected_url,
            }
        )
        if official_graphic and not explicitly_preview:
            asset["full_size_url"] = selected_url
            asset["download_url"] = selected_url
        else:
            asset["preview_url"] = selected_url
            asset["provenance"] = [OFFICIAL_FULL_SIZE_NOT_EXPOSED]
        promoted.append(asset)
    assert extraction.sources.registry is not None
    extraction.sources.registry.set_media_targets(promoted)
    return replace(extraction, assets=promoted)


def parse_copernicus_xml(
    xml_body: bytes,
    *,
    source_url: str,
    base_metadata: Mapping[str, Any] | None = None,
    xml_root: ET.Element | None = None,
) -> CopernicusExtraction | None:
    try:
        original = (
            xml_root
            if xml_root is not None
            else parse_xml(
                xml_body,
                source="Copernicus JATS XML",
                allow_external_doctype=True,
                retain_instructions=True,
            )
        )
    except XmlParseFailure:
        return None
    root = deepcopy(original)
    sources = DocumentSources.xml(
        xml_body, source_url, root, original=original, retain_instructions=True
    )
    for instruction in root.iter("{urn:paper-fetch:xml}instruction"):
        if instruction.get("target") == "xmltex" and re.search(
            r"\\hack\{(?:\\hfill\\break|\\newline|\\\\)\}", instruction.get("data", "")
        ):
            instruction.tag = "break"
    body = first_child(root, "body")
    back = first_child(root, "back")
    footnote_source = "./body//fn"
    if body is not None and back is not None:
        misplaced = _misplaced_copernicus_body_blocks(body, back)
        if misplaced:
            footnote_source = "./back//fn"
            counts: dict[str, int] = {}
            for block in back:
                name = xml_local_name(block.tag)
                counts[name] = counts.get(name, 0) + 1
                block.set("data-paper-fetch-source", f"./back/{name}[{counts[name]}]")
            for block in misplaced:
                back.remove(block)
                body.append(block)
    _restore_embedded_inline_html(root, sources)
    _restore_empty_bibliography_xrefs(root, source_url, sources)
    _restore_empty_object_xrefs(root, source_url)
    _group_copernicus_renditions(root)
    _separate_copernicus_footnotes(root, footnote_source, sources)
    extraction = parse_jats_xml(
        xml_body,
        source_url=source_url,
        base_metadata=base_metadata,
        sources=sources,
        provider="copernicus",
        xml_root=root,
    )
    return (
        _promote_copernicus_official_graphics(extraction)
        if extraction is not None
        else None
    )


__all__ = [
    "CopernicusExtraction",
    "parse_copernicus_xml",
]

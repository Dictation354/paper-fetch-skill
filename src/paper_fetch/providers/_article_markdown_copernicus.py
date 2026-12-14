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

from ..extraction.html.object_links import resolve_retained_object_links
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


def _restore_embedded_inline_html(root: ET.Element) -> None:
    """Copernicus encodes a second layer of inline HTML in XML character data."""
    from ..extraction.markdown_render.sections import render_clean_text_from_html

    inline_tag = re.compile(r"</?(?:sub|sup|i|b|em|strong|br)\s*/?>", re.I)

    def fragment(text: str | None) -> ET.Element | None:
        if not text or not inline_tag.search(text):
            return None
        raw = ET.Element("named-content", {"data-paper-fetch-markdown": "1"})
        # Only the observed formatting tags constitute a second markup layer.
        # Every other angle bracket belongs to the XML character data.
        parts = []
        start = 0
        for match in inline_tag.finditer(text):
            parts.extend([text[start : match.start()].replace("<", "&lt;"), match[0]])
            start = match.end()
        parts.append(text[start:].replace("<", "&lt;"))
        raw.text = render_clean_text_from_html(
            BeautifulSoup("".join(parts), "html.parser")
        )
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
            node.insert(0, first)
        for child in children:
            tail = fragment(child.tail)
            if tail is not None:
                child.tail = None
                node.insert(list(node).index(child) + 1, tail)


def _restore_empty_bibliography_xrefs(root: ET.Element, source_url: str) -> None:
    """Restore only empty citations from their explicitly identified bibliography."""
    references = {
        ref.get("id"): ref for ref in iter_descendants(root, "ref") if ref.get("id")
    }
    for node in iter_descendants(root, "xref"):
        if node.get("ref-type") != "bibr":
            continue
        prefix_nodes = [
            child
            for child in node
            if child.tag.rsplit("}", 1)[-1] == "named-content"
            and child.get("content-type") == "pre"
        ]
        if normalize_text("".join(node.itertext())) and not prefix_nodes:
            continue
        if normalize_text(node.text or "") or any(
            normalize_text(child.tail or "")
            or (child not in prefix_nodes and normalize_text("".join(child.itertext())))
            for child in node
        ):
            continue
        prefix = "".join("".join(child.itertext()) for child in prefix_nodes)
        for child in prefix_nodes:
            node.remove(child)
        citations = []
        for rid in (node.get("rid") or "").split():
            ref = references.get(rid)
            if ref is None:
                citations.append(f"[Reference unavailable: {rid}]")
                continue
            label = normalize_text(child_text(ref, "label"))
            # Copernicus natbib labels can append the expanded author list
            # after the short author(year) label. Both parts are source data.
            short = re.match(r"^(.*?\(\d{4}[a-z]?\))", label)
            if short:
                label = re.sub(r"\s*\(", " (", short[1], count=1)
            label = label or f"Reference {rid}"
            if (node.get("id") or "").startswith("paren."):
                label = re.sub(r"\s*\((\d{4}[a-z]?)\)", r", \1", label)
            citations.append(
                resolve_retained_object_links(
                    f"[{label}](#{rid})", source_url, {rid: rid}
                )
            )
        node.set("data-paper-fetch-markdown", "1")
        text = (prefix.rstrip() + " " if prefix else "") + (
            "; ".join(citations) or "[Reference unavailable]"
        )
        node.text = (
            "(" + text + ")" if (node.get("id") or "").startswith("paren.") else text
        )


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


def _restore_empty_object_xrefs(root: ET.Element) -> None:
    parents = {child: parent for parent in root.iter() for child in parent}
    targets = {
        node.get("id"): normalize_text(child_text(node, "label"))
        for kind in ("fig", "table-wrap", "disp-formula")
        for node in iter_descendants(root, kind)
        if node.get("id")
    }
    for node in iter_descendants(root, "xref"):
        if node.get("ref-type") not in {
            "fig",
            "table",
            "disp-formula",
        } or normalize_text("".join(node.itertext())):
            continue
        labels = [targets.get(rid, "") for rid in (node.get("rid") or "").split()]
        if labels and all(labels):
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


def _separate_copernicus_footnotes(root: ET.Element, source: str) -> None:
    body = next(iter(iter_descendants(root, "body")), None)
    if body is None:
        return
    notes = ET.Element("notes", {"data-paper-fetch-source": source})
    ET.SubElement(notes, "title").text = "Notes"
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
        rendered_marker = ET.SubElement(paragraph, "sup")
        rendered_marker.text = marker
        rendered_marker.tail = node.text
        for child in node:
            if xml_local_name(child.tag) == "label":
                previous = paragraph[-1]
                previous.tail = (previous.tail or "") + (child.tail or "")
            else:
                paragraph.append(deepcopy(child))
        tail = node.tail
        node.clear()
        node.tag = "sup"
        node.text = marker
        node.tail = tail
    if len(notes) > 1:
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
    return replace(extraction, assets=promoted)


def parse_copernicus_xml(
    xml_body: bytes,
    *,
    source_url: str,
    base_metadata: Mapping[str, Any] | None = None,
    xml_root: ET.Element | None = None,
) -> CopernicusExtraction | None:
    try:
        root = (
            deepcopy(xml_root)
            if xml_root is not None and b"<?xmltex" not in xml_body
            else parse_xml(
                re.sub(
                    rb"<\?xmltex\s+[^?]*\\hack\{(?:\\hfill\\break|\\newline|\\\\)\}[^?]*\?>",
                    b"<break/>",
                    xml_body,
                ),
                source="Copernicus JATS XML",
                allow_external_doctype=True,
            )
        )
    except XmlParseFailure:
        return None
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
    _restore_embedded_inline_html(root)
    _restore_empty_bibliography_xrefs(root, source_url)
    _restore_empty_object_xrefs(root)
    _group_copernicus_renditions(root)
    _separate_copernicus_footnotes(root, footnote_source)
    extraction = parse_jats_xml(
        xml_body,
        source_url=source_url,
        base_metadata=base_metadata,
        xml_root=root,
        mixed_citation_only=True,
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

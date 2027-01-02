"""Copernicus adapters around the shared NLM/JATS XML renderer."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import replace
from itertools import pairwise
from typing import Any

from bs4 import BeautifulSoup

from ..extraction.source_ledger import DocumentSources
from ..models.segments import SourceRef
from ..publisher_identity import normalize_doi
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


def _restore_panel_labels(
    root: ET.Element, landing_html: str, sources: DocumentSources
) -> None:
    """Older XML can omit numbers printed in the matching article panel."""
    kinds = {"fig", "table-wrap"}
    owners = [
        node
        for node in root.iter()
        if xml_local_name(node.tag) in kinds and node.get("id")
    ]
    missing = [node for node in owners if first_child(node, "label") is None]
    if not missing:
        return
    doi = normalize_doi(
        root.findtext("./front/article-meta/article-id[@pub-id-type='doi']")
    )
    page = BeautifulSoup(landing_html, "lxml")
    if not doi or {
        normalize_doi(tag["content"])
        for tag in page.select('meta[name="citation_doi"][content]')
    } != {doi}:
        return
    ids = Counter(node.get("id") for node in root.iter() if node.get("id"))
    for owner in missing:
        key = owner.get("id")
        if ids[key] != 1:
            continue
        panels = page.find_all(id=key)
        if (
            len(panels) != 1
            or panels[0].name != "div"
            or kinds.intersection(panels[0].get("class", ()))
            != {xml_local_name(owner.tag)}
        ):
            continue
        labels = panels[0].select(":scope > .caption > p > .caption-number")
        if len(labels) != 1 or not (value := normalize_text(labels[0].get_text())):
            continue
        # Work on the parsing copy. Keep the original XML owner as the
        # anchor rather than making up an ordinal for an absent XML label.
        label = ET.Element("label")
        label.text = value
        sources.xml_paths[label] = sources.xml_paths[owner]
        owner.insert(0, label)


def _restore_empty_object_xrefs(
    root: ET.Element, source_url: str, sources: DocumentSources
) -> None:
    parents = {child: parent for parent in root.iter() for child in parent}
    kinds = {
        "fig": ("fig",),
        "table": ("table-wrap",),
        "disp-formula": ("disp-formula",),
        # Copernicus also uses ref-type="sec" for top-level appendices.
        "sec": ("sec", "app"),
        "app": ("app",),
    }
    targets = {
        (kind, node.get("id")): (
            normalize_text(child_text(node, "label"))
            or normalize_text(child_text(node, "title"))
            or node.get("id", "")
        )
        for kind, tags in kinds.items()
        for tag in tags
        for node in iter_descendants(root, tag)
        if node.get("id")
    }
    # A multi-line display can put the referenced id on its MathML row.
    # Only the first cell of mlabeledtr is the equation label.
    for display in iter_descendants(root, "disp-formula"):
        for row in iter_descendants(display, "mlabeledtr"):
            if (
                not (rid := row.get("id"))
                or len(row) < 2
                or xml_local_name(row[0].tag) != "mtd"
            ):
                continue
            key = ("disp-formula", rid)
            label = normalize_text("".join(row[0].itertext()))
            targets[key] = "" if key in targets else label or rid
    for node in iter_descendants(root, "xref"):
        kind = node.get("ref-type", "")
        if kind not in kinds or normalize_text("".join(node.itertext())):
            continue
        ids = (node.get("rid") or "").split()
        labels = [targets.get((kind, rid), "") for rid in ids]
        if labels and all(labels):
            if kind in {"sec", "app"} and len(ids) == 1 and source_url:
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
        else:
            sources.unresolved_references.append(
                SourceRef("primary", sources.xml_paths[node], kind)
            )


def _separate_copernicus_footnotes(
    owner: ET.Element, sources: DocumentSources, *, body_source: str = ""
) -> None:
    notes = ET.Element("notes", {"notes-type": "footnotes"})
    if body_source:
        notes.set("data-paper-fetch-source", body_source)
    parents = {child: parent for parent in owner.iter() for child in parent}
    for index, node in enumerate(iter_descendants(owner, "fn"), 1):
        parent = parents[node]
        # A definition embedded in a back-matter paragraph must not split
        # that paragraph or the list containing it. Leave fn-groups intact.
        if not body_source and xml_local_name(parent.tag) != "p":
            continue
        # Table footnotes retain their own table scope.
        ancestor = parent
        while ancestor in parents and ancestor.tag.rsplit("}", 1)[-1] not in {
            "table-wrap",
            "table",
        }:
            ancestor = parents[ancestor]
        if ancestor.tag.rsplit("}", 1)[-1] in {"table-wrap", "table"}:
            continue
        marker = (
            normalize_text(child_text(node, "label"))
            or normalize_text(node.get("symbol"))
            or str(index if body_source else len(notes) + 1)
        )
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
                if (
                    not body_source
                    and xml_local_name(child.tag) == "p"
                    and len(paragraph) == 1
                ):
                    # Keep the marker and the first paragraph together.
                    child.tag = "named-content"
                    rendered_marker.tail = (rendered_marker.tail or "") + " "
                paragraph.append(child)
        tail = node.tail
        # An explicit reference can immediately precede its inline definition.
        # Keep the source xref (including its target) as the only callout.
        if node.get("id") and (position := list(parent).index(node)):
            previous = parent[position - 1]
            if (
                xml_local_name(previous.tag) == "xref"
                and previous.get("ref-type") == "fn"
                and previous.get("rid") == node.get("id")
                and not normalize_text(previous.tail)
                and normalize_text(child_text(previous, "sup")) == marker
            ):
                previous.tail = (previous.tail or "") + (tail or "")
                parent.remove(node)
                continue
        node.clear()
        node.tag = "sup"
        node.text = marker
        node.tail = tail
    if len(notes):
        sources.xml_paths[notes] = sources.xml_paths[notes[0]]
        owner.append(notes)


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


def _restore_aligned_formula_labels(root: ET.Element, sources: DocumentSources) -> None:
    """A single numbered row among continuation rows labels the entire display."""
    for display in iter_descendants(root, "disp-formula"):
        if first_child(display, "label") is not None:
            continue
        math = first_child(display, "math")
        if math is None or len(math) != 1 or xml_local_name(math[0].tag) != "mtable":
            continue
        table = math[0]
        numbered = iter_children(table, "mlabeledtr")
        if len(numbered) != 1 or first_child(table, "mtr") is None:
            continue
        row = numbered[0]
        if len(row) < 2 or xml_local_name(row[0].tag) != "mtd":
            continue
        if value := normalize_text("".join(row[0].itertext())):
            label = ET.Element("label")
            label.text = value
            sources.xml_paths[label] = sources.xml_paths[row[0]]
            display.insert(0, label)


def _unwrap_split_math_fonts(root: ET.Element) -> None:
    """Let texmath see split fences and literal underscores inside text tokens."""
    for math in iter_descendants(root, "math"):
        split_fence = any(
            fence.get("open") == "" or fence.get("close") == ""
            for fence in iter_descendants(math, "mfenced")
        )
        for row in iter_descendants(math, "mrow"):
            controls = [
                child
                for child in row
                if child.tag == "{urn:paper-fetch:xml}instruction"
                and child.get("target") == "xmltex"
            ]
            if not controls or not (
                split_fence
                or any(
                    "_" in (token.text or "")
                    for token in iter_descendants(row, "mtext")
                )
            ):
                continue
            for start, end in pairwise(controls):
                if (
                    re.fullmatch(
                        r"\\hack\{\\hbox\\bgroup\\fontsize\{[\d.]+\}\{[\d.]+\}\\selectfont\$\\displaystyle\}",
                        start.get("data", ""),
                    )
                    and end.get("data") == r"\hack{$\egroup}"
                    and not (start.tail or "").strip()
                    and not (end.tail or "").strip()
                ):
                    row.remove(start)
                    row.remove(end)


def parse_copernicus_xml(
    xml_body: bytes,
    *,
    source_url: str,
    base_metadata: Mapping[str, Any] | None = None,
    xml_root: ET.Element | None = None,
    landing_html: str | None = None,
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
    # Line wrapping in plain XML name fields is not a paragraph boundary.
    # Leave mixed content and explicit break elements intact.
    for path in (
        "{*}front/{*}article-meta/{*}contrib-group/{*}contrib/{*}name/{*}given-names",
        "{*}back/{*}ref-list/{*}ref/{*}label",
    ):
        for field in root.iterfind(path):
            if not len(field) and field.text and "\n" in field.text:
                field.text = " ".join(field.text.split())
    _unwrap_split_math_fonts(root)
    _restore_aligned_formula_labels(root, sources)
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
    if landing_html:
        _restore_panel_labels(root, landing_html, sources)
    _restore_empty_object_xrefs(root, source_url, sources)
    _group_copernicus_renditions(root)
    if body is not None:
        _separate_copernicus_footnotes(body, sources, body_source=footnote_source)
    if back is not None:
        for owner in (
            *back.findall("{*}notes"),
            *back.findall("{*}app-group/{*}app"),
        ):
            _separate_copernicus_footnotes(owner, sources)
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

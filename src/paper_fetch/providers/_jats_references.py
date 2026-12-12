"""JATS references."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from typing import Any

from ..publisher_identity import extract_doi, normalize_doi
from ..utils import normalize_text
from ._article_markdown_common import (
    child_text,
    iter_children,
    iter_descendants,
    render_inline_text,
    xml_local_name,
)
from ._article_markdown_jats_blocks import (
    _href,
    _object_text_nodes,
)
from ._jats_metadata import _text_from_first_descendant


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

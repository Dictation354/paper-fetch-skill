"""Match the MathML stripped from AMS snapshots to its original MathJax frame."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlsplit
from xml.etree.ElementTree import tostring

from bs4 import Tag

from ..extraction.html.formula_rules import mathml_element_from_html_node
from ..extraction.rich_text import source_ref
from ..extraction.source_ledger import current_sources
from ..publisher_identity import extract_doi_from_url, normalize_doi
from ..source_snapshot import SourceInputs, sanitized_source
from ..xml_security import parse_mathml_fragment
from ._ams_dom import ams_formula_frame

_FIELDS = "article-math.json"


def _article_doi(root: Tag, source_url: str) -> str:
    canonical = root.select_one("link[rel=canonical][href]")
    meta = root.select_one('meta[name="citation_doi"][content]')
    if not canonical or not meta:
        return ""
    page = urlsplit(canonical["href"])
    doi = normalize_doi(str(meta["content"]))
    if (
        page.hostname == "journals.ametsoc.org"
        and page[:3] == urlsplit(source_url)[:3]
        and extract_doi_from_url(page.geturl()) == doi
    ):
        return doi
    return ""


def _frames(root: Tag) -> Iterator[tuple[str, Tag, Tag, str]]:
    scope = root.select_one(".container-fulltext-display") or root
    for owner in scope.select("inline-formula[id], div.formula[id]"):
        if pair := ams_formula_frame(owner):
            yield source_ref(owner, "formula").node_path, owner, *pair


def public_article_fields(root: Tag, source_url: str) -> dict[str, Any]:
    if not (doi := _article_doi(root, source_url)):
        return {}
    fields = {}
    for path, owner, frame, math_id in _frames(root):
        display = frame if frame.parent is owner else frame.parent
        script = display.find_next_sibling()
        if (
            not script
            or script.name != "script"
            or script.get("type") != "math/mml"
            or not script.get("id")
            or frame["id"] != script["id"] + "-Frame"
            or (math := mathml_element_from_html_node(owner)) is None
            or math.tag != "math"
            or math.get("id") != math_id
        ):
            continue
        # Serialize only the bounded XML expression, never a script or page state.
        xml = tostring(math, encoding="utf-8")
        if sanitized_source(xml, "xml") == xml:
            fields[path] = [owner["id"], frame["id"], xml.decode()]
    return {_FIELDS: {"doi": doi, "math": fields}} if fields else {}


def register_article_inputs(inputs: SourceInputs) -> None:
    if not (raw := inputs.resources.get(_FIELDS)):
        return
    root = inputs.sources.roots["primary"]
    url = inputs.sources.resources["primary"].url
    data = json.loads(raw)
    doi = _article_doi(root, url)
    if not doi or data.get("doi") != doi:
        raise ValueError("AMS formulae do not match the article")
    slots = {
        path: (owner["id"], frame["id"], math_id)
        for path, owner, frame, math_id in _frames(root)
    }
    for path, (owner, frame, xml) in data["math"].items():
        math = parse_mathml_fragment(xml)
        if math.tag != "math" or slots.get(path) != (owner, frame, math.get("id")):
            raise ValueError("AMS formula does not match its original frame")
    inputs.add_resource(_FIELDS, raw, url, "json", root=data)


def restore_article_math(root: Tag) -> None:
    sources = current_sources.get()
    if not sources or not (data := sources.roots.get("subresources/" + _FIELDS)):
        return
    for owner in root.select("inline-formula[id], div.formula[id]"):
        if row := data["math"].get(owner["data-paper-fetch-path"]):
            script = Tag(name="script", attrs={"type": "application/mathml+xml"})
            script.string = row[-1]
            owner.append(script)

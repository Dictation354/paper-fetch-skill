"""Public fields needed to interpret MDPI controls after scripts are removed."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Tag

from ..extraction.html.parsing import choose_parser
from ..extraction.rich_text import source_ref
from ..mdpi_url import is_mdpi_url
from ..source_snapshot import SourceInputs, sanitized_source
from ._mdpi_dom import (
    _select_article_container,
    affiliation_control,
    collapsed_affiliations,
)
from ._mdpi_math import (
    article_equations,
    equation_slots,
    matching_equation,
    paired_previews,
)
from ._mdpi_nodes import ARTICLE_FIELDS, _nuxt_article_field


def _identity(root: Tag, url: str) -> dict[str, str]:
    link = root.select_one("link[rel=canonical][href]")
    doi = root.select_one('meta[name="citation_doi"][content]')
    if not link or not doi or not is_mdpi_url(url):
        return {}
    canonical = urlsplit(link["href"])
    if canonical[:3] != urlsplit(url)[:3]:
        return {}
    return {"canonical": canonical.path, "doi": str(doi["content"])}


def _public_html(value: str) -> str:
    return sanitized_source(value.encode(), "html").decode()


def public_article_fields(root: Tag, source_url: str) -> dict[str, Any]:
    """Retain matched MathML and the folded panel's numbered rows only."""
    identity = _identity(root, source_url)
    if not identity or (article := _select_article_container(root)) is None:
        return {}
    fields: dict[str, Any] = {}
    equations = {
        source_ref(slot, "formula").node_path: [
            slot["ctxtmenu_counter"],
            _public_html(str(math)),
        ]
        for slot, math in article_equations(root, equation_slots(article))
    }
    if equations:
        fields["math"] = equations
    frames = {}
    for key, frame, preview in paired_previews(article):
        script = frame.find_next_sibling()
        if (
            script
            and script.name == "script"
            and script.get("type") == "math/mml"
            and script.get("id") == key.removesuffix("-Frame")
            and BeautifulSoup(script.string or "", choose_parser()).math == preview
        ):
            frames[key] = _public_html(str(preview))
    if frames:
        fields["frames"] = frames
    panel = root.select_one("[data-testid=article-affiliations-section]:has(> button)")
    if panel and affiliation_control(panel):
        rows = _nuxt_article_field(root, "affiliations", guest=True)
        if collapsed_affiliations(panel, rows):
            fields["affiliations"] = [
                [marker, _public_html(name), index] for marker, name, index in rows
            ]
    return {ARTICLE_FIELDS: {**identity, **fields}} if fields else {}


def register_article_inputs(inputs: SourceInputs) -> None:
    """Check the page and positions before exposing the projection to extraction."""
    if not (raw := inputs.resources.get(ARTICLE_FIELDS)):
        return
    root = inputs.sources.roots["primary"]
    url = inputs.sources.resources["primary"].url
    identity = _identity(root, url)
    fields = json.loads(raw)
    if (
        not identity
        or not isinstance(fields, dict)
        or any(fields.get(k) != v for k, v in identity.items())
    ):
        raise ValueError("MDPI article fields do not match the page")
    slots = {source_ref(n, "formula").node_path: n for n in equation_slots(root)}
    for path, (counter, value) in fields.get("math", {}).items():
        if (
            not (slot := slots.get(path))
            or slot["ctxtmenu_counter"] != counter
            or not isinstance(value, str)
            or not (math := BeautifulSoup(value, choose_parser()).math)
            or not matching_equation(slot, math)
        ):
            raise ValueError("MDPI formula does not match the page")
    if frames := fields.get("frames"):
        previews = {key: str(math) for key, _, math in paired_previews(root)}
        if any(previews.get(key) != value for key, value in frames.items()):
            raise ValueError("MDPI frame does not match the preview")
    if rows := fields.get("affiliations"):
        panel = root.select_one(
            "[data-testid=article-affiliations-section]:has(> button)"
        )
        if (
            not panel
            or not affiliation_control(panel)
            or not collapsed_affiliations(panel, rows)
        ):
            raise ValueError("MDPI affiliations do not match the panel")
    inputs.add_resource(ARTICLE_FIELDS, raw, url, "json", root=fields)

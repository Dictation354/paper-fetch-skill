"""Read one XML expression and its provenance before rich-text assembly."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from copy import deepcopy
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urljoin

from ..formula.convert import normalize_latex
from ..formula.validation import same_node_mathml, select_formula_latex
from .source_ledger import local_name
from .xml_nodes import (
    child_text,
    first_descendant,
    normalize_compact_text,
    render_literal_inline_text,
)

XLINK_HREF = "{http://www.w3.org/1999/xlink}href"


@dataclass(frozen=True, slots=True)
class FormulaRenderResult:
    method: str
    status: Literal["ok", "fallback", "missing"]
    note: str | None = None
    label: str | None = None
    image_url: str | None = None
    expression: str | None = None


def _source_tex(element: ET.Element) -> tuple[str, str] | None:
    """Prefer a TeX element over an annotation, then explicit TeX in alttext."""
    annotation = alternative = ""
    for node in element.iter():
        name = local_name(node)
        if name == "tex-math":
            if expression := normalize_latex("".join(node.itertext())):
                return name, expression
        elif (
            name == "annotation"
            and not annotation
            and node.get("encoding", "").lower()
            in {"application/x-tex", "application/x-latex", "text/tex", "text/x-tex"}
        ):
            annotation = normalize_latex("".join(node.itertext()))
        elif name == "math" and not alternative:
            text = node.get("alttext", "")
            if re.search(r"\\[A-Za-z]+", text):
                alternative = normalize_latex(text)
    if annotation:
        return "annotation", annotation
    return ("alttext-tex", alternative) if alternative else None


def xml_formula_image_source(element: ET.Element) -> str:
    expressions = [n for n in element.iter() if local_name(n) in {"math", "tex-math"}]
    if expressions:
        return (
            "structured"
            if any(
                "".join(n.itertext()).strip() or n.get("alttext") for n in expressions
            )
            else "unknown_image"
        )
    if local_name(element) in {"inline-formula", "disp-formula", "formula"}:
        return "native_image"
    return "unknown_image"


def labelled_formula_rows(element: ET.Element) -> list[tuple[ET.Element, ET.Element]]:
    """An mlabeledtr gives its own equation number in the first cell."""
    table = first_descendant(first_descendant(element, "math"), "mtable")
    if (
        table is None
        or not len(table)
        or not all(local_name(row) == "mlabeledtr" and len(row) >= 2 for row in table)
        or _source_tex(element)
    ):
        return []
    rows = []
    for row in table:
        formula = ET.Element("disp-formula")
        ET.SubElement(formula, "label").text = normalize_compact_text(
            "".join(row[0].itertext())
        )
        math = ET.SubElement(formula, "math")
        if row_id := row.get("id"):
            math.set("id", row_id)
        for cell in row[1:]:
            math.extend(deepcopy(list(cell)))
        rows.append((row, formula))
    return rows


def read_xml_formula(
    element: ET.Element, *, display_mode: bool = False, source_url: str = ""
) -> FormulaRenderResult:
    """Select the expression once. The renderer and asset registry own its output."""
    name = local_name(element)
    label = None
    if name not in {"math", "tex-math"}:
        value = child_text(element, "label")
        if display_mode and not value:
            value = render_literal_inline_text(first_descendant(element, "label"))
        label = normalize_compact_text(value)
    prefix = f"{label}: " if label and display_mode else ""
    if tex := _source_tex(element):
        method, expression = tex
        selected = select_formula_latex(
            expression,
            same_node_mathml(element),
            display_mode=display_mode,
            node_id=element.get("id", ""),
        )
        note = None
        if not selected.valid:
            note = (
                prefix + "Source TeX failed MathJax validation; original TeX retained."
            )
        elif selected.backend:
            note = (
                prefix + "Source TeX failed MathJax validation; used same-node MathML."
            )
        return FormulaRenderResult(
            f"mathml:{selected.backend}" if selected.backend else method,
            "fallback" if note else "ok",
            note=note,
            label=label,
            expression=selected.final_latex,
        )
    if name == "tex-math":
        return FormulaRenderResult(
            "unavailable",
            "missing",
            note="Formula tex-math content was empty.",
            expression="[Formula unavailable]",
        )
    if (math := first_descendant(element, "math")) is not None:
        selected = select_formula_latex(
            "", math, display_mode=display_mode, node_id=math.get("id", "")
        )
        if selected.valid:
            backend = selected.backend
            return FormulaRenderResult(
                "internal_mathml"
                if backend == "internal_mathml"
                else f"mathml:{backend}",
                "ok",
                label=label,
                expression=selected.final_latex,
            )
        if name == "math":
            return FormulaRenderResult(
                "mathml:failed",
                "missing",
                note="Formula MathML conversion failed and exposed no usable fallback.",
            )
    graphic = first_descendant(element, "graphic")
    if graphic is None:
        graphic = first_descendant(element, "inline-graphic")
    if graphic is not None and (
        href := normalize_compact_text(graphic.get(XLINK_HREF) or graphic.get("href"))
    ):
        return FormulaRenderResult(
            "graphic",
            "fallback",
            note=prefix + "Formula used the publisher formula image fallback.",
            label=label,
            image_url=urljoin(source_url, href),
        )
    if text := normalize_compact_text(
        render_literal_inline_text(element, skip_local_names={"label"})
    ):
        return FormulaRenderResult(
            "literal_text",
            "fallback",
            note=prefix + "Formula used normalized literal text fallback.",
            label=label,
            expression=text,
        )
    return FormulaRenderResult(
        "unavailable",
        "missing",
        note=prefix
        + "Formula could not be converted; an explicit placeholder was inserted.",
        label=label,
        expression=f"[Formula unavailable: {label}]"
        if label
        else "[Formula unavailable]",
    )

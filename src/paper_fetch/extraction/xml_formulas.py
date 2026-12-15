"""MathML and formula rendering helpers for article Markdown."""

from __future__ import annotations

import re
import urllib.parse
import xml.etree.ElementTree as ET
from copy import deepcopy
from dataclasses import dataclass, field

from ..formula.convert import normalize_latex
from ..formula.validation import same_node_mathml, select_formula_latex
from ..markdown.images import render_markdown_image
from ..markdown.math import render_inline_latex_markdown
from .mathml import render_presentation_mathml
from .xml_nodes import (
    child_text,
    first_descendant,
    normalize_compact_text,
    render_literal_inline_text,
    xml_local_name,
)

XLINK_HREF = "{http://www.w3.org/1999/xlink}href"


@dataclass
class FormulaRenderResult:
    lines: list[str] = field(default_factory=list)
    method: str = "unavailable"
    status: str = "missing"
    fallback_kind: str | None = None
    note: str | None = None
    label: str | None = None
    image_url: str | None = None
    expression: str | None = None
    assets: list[dict[str, str]] = field(default_factory=list)


def render_tex_math(element: ET.Element | None) -> str:
    return normalize_latex("".join(element.itertext()) if element is not None else "")


def _source_tex_result(
    element: ET.Element | None, *, display_mode: bool = False
) -> FormulaRenderResult:
    if element is not None:
        # Explicit source nodes precede TeX annotations, then MathML conversion.
        nodes = list(element.iter())
        # MathML alttext is an accessibility description unless it exposes
        # TeX syntax. Presentation MathML remains authoritative for plain text.
        for node in nodes:
            if isinstance(node.tag, str) and xml_local_name(node.tag) == "math":
                alternative = node.get("alttext", "")
                if re.search(r"\\[A-Za-z]+", alternative):
                    annotation = ET.Element("alttext-tex")
                    annotation.text = alternative
                    nodes.append(annotation)
        for name in ("tex-math", "annotation", "alttext-tex"):
            for node in nodes:
                if not isinstance(node.tag, str) or xml_local_name(node.tag) != name:
                    continue
                if name == "annotation" and (
                    node.get("encoding") or ""
                ).lower() not in {
                    "application/x-tex",
                    "application/x-latex",
                    "text/tex",
                    "text/x-tex",
                }:
                    continue
                expression = render_tex_math(node)
                if expression:
                    selected = select_formula_latex(
                        expression,
                        same_node_mathml(element),
                        display_mode=display_mode,
                        node_id=element.get("id", ""),
                    )
                    fallback = bool(selected.backend) or not selected.valid
                    return FormulaRenderResult(
                        method=f"mathml:{selected.backend}"
                        if selected.backend
                        else name,
                        status="fallback" if fallback else "ok",
                        expression=selected.final_latex,
                        fallback_kind="fallback" if fallback else None,
                        note=(
                            "Source TeX failed MathJax validation; used same-node MathML."
                            if selected.valid
                            else "Source TeX failed MathJax validation; original TeX retained."
                        )
                        if fallback
                        else None,
                    )
    return FormulaRenderResult()


def render_external_mathml_expression(
    element: ET.Element | None, *, display_mode: bool
) -> str:
    if element is None:
        return ""
    source = _source_tex_result(element, display_mode=display_mode)
    if source.expression:
        return source.expression
    return select_formula_latex("", element, display_mode=display_mode).final_latex


def _mathml_formula_result(
    element: ET.Element | None,
    *,
    display_mode: bool,
) -> FormulaRenderResult:
    if element is None:
        return FormulaRenderResult()
    source = _source_tex_result(element, display_mode=display_mode)
    if source.expression:
        return source
    selected = select_formula_latex("", element, display_mode=display_mode)
    if selected.valid:
        internal = selected.backend == "internal_mathml"
        return FormulaRenderResult(
            method="internal_mathml" if internal else f"mathml:{selected.backend}",
            status="ok",
            expression=selected.final_latex,
        )
    return FormulaRenderResult(
        method="mathml:failed",
        status="missing",
        fallback_kind="missing",
        note="Formula MathML conversion failed and exposed no usable fallback.",
    )


def render_mathml_expression(element: ET.Element | None) -> str:
    if element is None:
        return ""
    source = _source_tex_result(element)
    if source.expression:
        return source.expression

    return render_presentation_mathml(element)


def xml_formula_image_source(element: ET.Element) -> str:
    expressions = [
        n
        for n in element.iter()
        if isinstance(n.tag, str) and xml_local_name(n.tag) in {"math", "tex-math"}
    ]
    if expressions:
        return (
            "structured"
            if any(
                "".join(n.itertext()).strip() or n.get("alttext") for n in expressions
            )
            else "unknown_image"
        )
    if xml_local_name(element.tag) in {"inline-formula", "disp-formula", "formula"}:
        return "native_image"
    return "unknown_image"


def _formula_image_asset(
    element: ET.Element, image_url: str, label: str | None
) -> dict[str, str]:
    normalized_label = normalize_compact_text(label)
    heading = f"Formula {normalized_label}" if normalized_label else "Formula"
    return {
        "kind": "formula",
        "formula_source": xml_formula_image_source(element),
        "key": image_url,
        "anchor_key": image_url,
        "heading": heading,
        "caption": "",
        "link": image_url,
        "original_url": image_url,
        "section": "body",
        "render_state": "inline",
    }


def render_inline_formula_result(
    element: ET.Element | None,
    *,
    source_url: str = "",
) -> FormulaRenderResult:
    if element is None:
        return FormulaRenderResult()
    label = child_text(element, "label") or None
    source = _source_tex_result(element)
    if source.expression:
        source.label = normalize_compact_text(label)
        return source
    math_node = first_descendant(element, "math")
    if math_node is not None:
        result = _mathml_formula_result(math_node, display_mode=False)
        result.label = normalize_compact_text(label)
        if result.expression:
            return result
    image_url = formula_graphic_url(element, source_url=source_url)
    if image_url:
        return FormulaRenderResult(
            method="graphic",
            status="fallback",
            fallback_kind="fallback",
            note="Formula used the publisher formula image fallback.",
            label=normalize_compact_text(label),
            image_url=image_url,
            assets=[_formula_image_asset(element, image_url, label)],
        )
    literal = normalize_compact_text(
        render_literal_inline_text(element, skip_local_names={"label"})
    )
    if literal:
        return FormulaRenderResult(
            method="literal_text",
            status="fallback",
            fallback_kind="fallback",
            note="Formula used normalized literal text fallback.",
            label=normalize_compact_text(label),
            expression=literal,
        )
    placeholder = (
        f"[Formula unavailable: {normalize_compact_text(label)}]"
        if normalize_compact_text(label)
        else "[Formula unavailable]"
    )
    return FormulaRenderResult(
        method="unavailable",
        status="missing",
        fallback_kind="missing",
        note="Formula could not be converted; an explicit placeholder was inserted.",
        label=normalize_compact_text(label),
        expression=placeholder,
    )


def formula_inline_markdown(result: FormulaRenderResult) -> str:
    if result.image_url:
        return render_markdown_image(
            "formula",
            result.label or "Formula",
            result.image_url,
        )
    expression = (result.expression or "").strip()
    if not expression:
        return ""

    return (
        expression
        if result.status == "missing"
        else render_inline_latex_markdown(expression)
    )


def formula_graphic_url(element: ET.Element | None, *, source_url: str = "") -> str:
    graphic = first_descendant(element, "graphic")
    if graphic is None:
        graphic = first_descendant(element, "inline-graphic")
    if graphic is None:
        return ""
    href = normalize_compact_text(
        str(graphic.get(XLINK_HREF) or graphic.get("href") or "")
    )
    if not href:
        return ""
    return urllib.parse.urljoin(source_url, href)


def render_display_formula_result(
    element: ET.Element | None,
    *,
    source_url: str = "",
    fallback_image_url: str = "",
) -> FormulaRenderResult:
    if element is None:
        return FormulaRenderResult(lines=[])

    source = _source_tex_result(element, display_mode=True)
    math = first_descendant(element, "math")
    table = first_descendant(math, "mtable")
    if (
        not source.expression
        and table is not None
        and list(table)
        and all(xml_local_name(row.tag) == "mlabeledtr" for row in table)
    ):
        results = []
        for row in table:
            cells = list(row)
            if len(cells) < 2:
                continue
            formula = ET.Element("disp-formula")
            ET.SubElement(formula, "label").text = normalize_compact_text(
                "".join(cells[0].itertext())
            )
            math_expression = ET.SubElement(formula, "math")
            for cell in cells[1:]:
                math_expression.extend(deepcopy(list(cell)))
            results.append(
                render_display_formula_result(formula, source_url=source_url)
            )
        if results:
            return FormulaRenderResult(
                lines=[line for result in results for line in result.lines],
                expression=" ".join(result.expression or "" for result in results),
                label=", ".join(result.label or "" for result in results),
                method=results[0].method,
                status=results[0].status,
                fallback_kind=next(
                    (r.fallback_kind for r in results if r.fallback_kind), None
                ),
                note="; ".join(r.note for r in results if r.note) or None,
                assets=[asset for result in results for asset in result.assets],
            )

    label = child_text(element, "label")
    if not label:
        label = render_literal_inline_text(first_descendant(element, "label"))
    math_node = first_descendant(element, "math")
    result = (
        source
        if source.expression
        else _mathml_formula_result(math_node, display_mode=True)
    )
    expression = result.expression or ""
    method = result.method
    status = result.status
    fallback_kind = result.fallback_kind
    note = result.note
    image_url = ""
    if not expression:
        image_url = formula_graphic_url(
            element, source_url=source_url
        ) or normalize_compact_text(fallback_image_url)
        if image_url:
            fallback_kind = "fallback"
            method = "graphic"
            status = "fallback"
            note = "Formula used the publisher formula image fallback."
    if not expression and not image_url:
        expression = normalize_compact_text(
            render_literal_inline_text(element, skip_local_names={"label"})
        )
        if expression:
            fallback_kind = "fallback"
            method = "literal_text"
            status = "fallback"
            note = "Formula used normalized literal text fallback."

    if not expression and not image_url:
        placeholder_label = normalize_compact_text(label)
        expression = (
            f"[Formula unavailable: {placeholder_label}]"
            if placeholder_label
            else "[Formula unavailable]"
        )
        fallback_kind = "missing"
        method = "unavailable"
        status = "missing"
        note = "Formula could not be converted; an explicit placeholder was inserted."

    lines: list[str] = []
    if label:
        lines.extend([label, ""])
    if image_url:
        lines.extend(
            [render_markdown_image("formula", label or "Formula", image_url), ""]
        )
    elif fallback_kind == "missing":
        lines.extend([expression, ""])
    else:
        lines.extend(["$$", expression, "$$", ""])
    if note and label:
        note = f"{normalize_compact_text(label)}: {note}"
    return FormulaRenderResult(
        lines=lines,
        method=method,
        status=status,
        fallback_kind=fallback_kind,
        note=note,
        label=normalize_compact_text(label),
        image_url=image_url or None,
        expression=expression,
        assets=[_formula_image_asset(element, image_url, label)] if image_url else [],
    )


def render_mathml_formula_result(
    element: ET.Element | None,
    *,
    display_mode: bool = False,
) -> FormulaRenderResult:
    return _mathml_formula_result(element, display_mode=display_mode)


def render_tex_formula_result(element: ET.Element | None) -> FormulaRenderResult:
    expression = render_tex_math(element)
    if expression:
        return _source_tex_result(element)
    return FormulaRenderResult(
        method="unavailable",
        status="missing",
        fallback_kind="missing",
        note="Formula tex-math content was empty.",
        expression="[Formula unavailable]",
    )

"""MathML and formula rendering helpers for article Markdown."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Callable

from .xml_nodes import (
    normalize_compact_text,
    xml_local_name,
)

_MATHML_IDENTIFIER_LATEX = {
    "α": r"\alpha",
    "β": r"\beta",
    "γ": r"\gamma",
    "δ": r"\delta",
    "ϵ": r"\epsilon",
    "ε": r"\varepsilon",
    "ζ": r"\zeta",
    "η": r"\eta",
    "θ": r"\theta",
    "ϑ": r"\vartheta",
    "ι": r"\iota",
    "κ": r"\kappa",
    "λ": r"\lambda",
    "μ": r"\mu",
    "ν": r"\nu",
    "ξ": r"\xi",
    "π": r"\pi",
    "ρ": r"\rho",
    "σ": r"\sigma",
    "τ": r"\tau",
    "υ": r"\upsilon",
    "ϕ": r"\phi",
    "φ": r"\varphi",
    "χ": r"\chi",
    "ψ": r"\psi",
    "ω": r"\omega",
    "Γ": r"\Gamma",
    "Δ": r"\Delta",
    "Θ": r"\Theta",
    "Λ": r"\Lambda",
    "Ξ": r"\Xi",
    "Π": r"\Pi",
    "Σ": r"\Sigma",
    "Φ": r"\Phi",
    "Ψ": r"\Psi",
    "Ω": r"\Omega",
}


def _mathml_sequence_separator(
    previous_name: str,
    current_name: str,
    value: str,
) -> str:
    if current_name == "mtext" and previous_name in {"mi", "mn"}:
        return r"\,"
    if current_name == "mi" and previous_name == "mn":
        return r"\, "
    if current_name == "mo" and previous_name == "mn" and value in {"(", "[", "{"}:
        return r"\,"
    if (
        current_name in {"mfenced", "mrow"}
        and previous_name == "mn"
        and value.startswith(("(", "[", "{"))
    ):
        return r"\,"
    return ""


def _render_mathml_sequence(
    nodes: list[ET.Element],
    render_node: Callable[[ET.Element | None], str],
) -> str:
    rendered: list[str] = []
    previous_name = ""
    previous_value = ""
    for child in nodes:
        value = render_node(child)
        current_name = xml_local_name(child.tag) if isinstance(child.tag, str) else ""
        if value and rendered:
            separator = _mathml_sequence_separator(previous_name, current_name, value)
            # A TeX control word consumes subsequent ASCII letters. Preserve
            # the MathML node boundary before joining, including nested rows;
            # never infer a command prefix from already joined source TeX.
            if not separator and re.search(r"\\[A-Za-z]+$", previous_value):
                if re.match(r"[A-Za-z]", value):
                    separator = " "
            rendered.append(separator)
        rendered.append(value)
        if value:
            previous_name = current_name
            previous_value = value
    return "".join(rendered)


def _render_large_operator_lower_bound(value: str) -> str:
    """Preserve conventional thin spacing for compound index conditions."""

    if any(operator in value for operator in (" = ", " < ", " > ", r" \leq ")):
        return rf"\, {value}"
    return value


def render_presentation_mathml(element: ET.Element | None) -> str:
    if element is None:
        return ""
    from ..formula.semantics import _styled_mathml_text_latex, mathml_token_latex

    inherited_variants = {}

    def variants(node, inherited=None):
        inherited = node.get("mathvariant", inherited)
        inherited_variants[id(node)] = inherited
        for child in node:
            if isinstance(child.tag, str):
                variants(child, inherited)

    variants(element)

    def render_node(node: ET.Element | None) -> str:
        if node is None or not isinstance(node.tag, str):
            return ""

        local_name = xml_local_name(node.tag)
        children = [child for child in list(node) if isinstance(child.tag, str)]

        if local_name in {"math", "mrow", "mstyle", "mpadded", "mphantom", "merror"}:
            return _render_mathml_sequence(children, render_node)
        if local_name == "semantics":
            for child in children:
                child_name = xml_local_name(child.tag)
                if child_name not in {"annotation", "annotation-xml"}:
                    return render_node(child)
            return ""
        if local_name in {"annotation", "annotation-xml"}:
            return ""
        if local_name in {"mi", "mn"}:
            text = normalize_compact_text("".join(node.itertext()))
            expression = _MATHML_IDENTIFIER_LATEX.get(
                text, re.sub(r"(?<!\\)%", r"\\%", text)
            )
            return (
                mathml_token_latex(text, expression, inherited_variants.get(id(node)))
                if local_name == "mi"
                or inherited_variants.get(id(node)) not in {None, "normal"}
                else expression
            )
        if local_name == "mtext":
            text = normalize_compact_text("".join(node.itertext())).rstrip("\\")
            styled = _styled_mathml_text_latex(text, inherited_variants.get(id(node)))
            if styled is not None:
                return styled
            text = re.sub(r"(?<!\\)%", r"\\%", text)
            return rf"\text{{{text}}}" if text else ""
        if local_name == "mo":
            raw_operator = "".join(node.itertext())
            operator = normalize_compact_text(raw_operator)
            if raw_operator and not operator:
                return r"\ {}"
            if operator == "~":
                return r" \sim "
            if operator == "\u2061":
                return ""
            styled = mathml_token_latex(
                operator, operator, inherited_variants.get(id(node)), operator=True
            )
            if styled != operator:
                return styled
            compact = {
                "(": "(",
                ")": ")",
                "[": "[",
                "]": "]",
                "{": r"\{",
                "}": r"\}",
                ",": ",",
                ":": ": ",
                ";": "; ",
            }
            spaced = {
                "=": " = ",
                "+": " + ",
                "-": " - ",
                "−": " - ",
                "±": " ± ",
                "×": r" \times ",
                "·": r" \cdot ",
                "/": " / ",
                "<": " < ",
                ">": " > ",
                "≤": r" \leq ",
                "≥": r" \geq ",
                "∈": r" \in ",
                "≡": r" \equiv ",
                "≠": r" \neq ",
                "≈": r" \approx ",
                "∼": r" \sim ",
                "→": r" \to ",
            }
            large_operators = {
                "∑": r"\sum",
                "∏": r"\prod",
                "∫": r"\int",
                "∬": r"\iint",
                "∭": r"\iiint",
                "∞": r"\infty",
            }
            if operator in compact:
                return compact[operator]
            if operator == "%":
                return r"\%"
            return large_operators.get(operator, spaced.get(operator, operator))
        if local_name == "msub":
            if len(children) >= 2:
                return (
                    f"{render_script_base(children[0])}_{{{render_node(children[1])}}}"
                )
        if local_name == "msup":
            if len(children) >= 2:
                return (
                    f"{render_script_base(children[0])}^{{{render_node(children[1])}}}"
                )
        if local_name == "msubsup":
            if len(children) >= 3:
                return f"{render_script_base(children[0])}_{{{render_node(children[1])}}}^{{{render_node(children[2])}}}"
        if local_name == "mfrac":
            if len(children) >= 2:
                return rf"\frac{{{render_node(children[0])}}}{{{render_node(children[1])}}}"
        if local_name == "msqrt":
            return rf"\sqrt{{{_render_mathml_sequence(children, render_node)}}}"
        if local_name == "mroot":
            if len(children) >= 2:
                return (
                    rf"\sqrt[{render_node(children[1])}]{{{render_node(children[0])}}}"
                )
        if local_name == "mspace":
            width = normalize_compact_text(str(node.get("width") or ""))
            from ..formula.semantics import mathml_space_latex

            return mathml_space_latex(width) or r"\,"
        if local_name == "mfenced":
            open_char = node.get("open", "(")
            close_char = node.get("close", ")")
            open_char = open_char.replace("{", r"\{").replace("}", r"\}")
            close_char = close_char.replace("{", r"\{").replace("}", r"\}")
            separators = list("".join(node.get("separators", ",").split()))
            rendered_children = [render_node(child) for child in children]
            joined = ""
            for index, child_text_value in enumerate(rendered_children):
                if index and separators:
                    separator = separators[min(index - 1, len(separators) - 1)]
                    joined += f"{separator} "
                if (
                    index
                    and not separators
                    and re.search(r"\\[A-Za-z]+$", joined)
                    and re.match(r"[A-Za-z]", child_text_value)
                ):
                    joined += " "
                joined += child_text_value
            return f"{open_char}{joined}{close_char}"
        if local_name == "mover":
            if len(children) >= 2:
                base = render_node(children[0])
                accent = normalize_compact_text("".join(children[1].itertext()))
                if accent in {"^", "ˆ", "̂"}:
                    return rf"\hat{{{base}}}"
                if accent in {"¯", "‾", "̄"}:
                    return rf"\bar{{{base}}}"
                if accent in {".", "˙", "̇"}:
                    return rf"\overset{{\cdot}}{{{base}}}"
                if base.startswith(("\\sum", "\\prod", "\\int")):
                    return rf"{base}\limits^{{{render_node(children[1])}}}"
                return rf"\overset{{{render_node(children[1])}}}{{{render_node(children[0])}}}"
        if local_name == "munder":
            if len(children) >= 2:
                base = render_node(children[0])
                if base.startswith(("\\sum", "\\prod", "\\int")):
                    lower_bound = _render_large_operator_lower_bound(
                        render_node(children[1])
                    )
                    return rf"{base}\limits_{{{lower_bound}}}"
                return rf"\underset{{{render_node(children[1])}}}{{{render_node(children[0])}}}"
        if local_name == "munderover":
            if len(children) >= 3:
                base = render_node(children[0])
                if base.startswith(("\\sum", "\\prod", "\\int")):
                    lower_bound = _render_large_operator_lower_bound(
                        render_node(children[1])
                    )
                    return rf"{base}\limits_{{{lower_bound}}}^{{{render_node(children[2])}}}"
                return rf"\overset{{{render_node(children[2])}}}{{\underset{{{render_node(children[1])}}}{{{render_node(children[0])}}}}}"
        if local_name == "mtable":
            rows = []
            for row in children:
                if xml_local_name(row.tag) not in {"mtr", "mlabeledtr"}:
                    continue
                cells = [
                    render_node(cell) for cell in list(row) if isinstance(cell.tag, str)
                ]
                rows.append(" & ".join(cells))
            return (
                r"\begin{matrix} " + r" \\ ".join(rows) + r" \end{matrix}"
                if rows
                else ""
            )
        if local_name in {"mtr", "mlabeledtr"}:
            return " & ".join(render_node(child) for child in children)
        if local_name == "mtd":
            return _render_mathml_sequence(children, render_node)

        return normalize_compact_text("".join(node.itertext()))

    def render_script_base(node: ET.Element | None) -> str:
        expression = render_node(node)
        if not expression:
            return "{}"
        if node is None or not isinstance(node.tag, str):
            return expression

        if xml_local_name(node.tag) in {"mi", "mn", "mo", "mtext"}:
            return expression
        return f"{{{expression}}}"

    expression = render_node(element)

    expression = re.sub(r"\s+", " ", expression).strip()
    expression = re.sub(r"\(\s+", "(", expression)
    expression = re.sub(r"\s+\)", ")", expression)
    expression = re.sub(r"\[\s+", "[", expression)
    expression = re.sub(r"\s+\]", "]", expression)
    expression = re.sub(r"\{\s+", "{", expression)
    expression = re.sub(r"\s+\}", "}", expression)
    return expression

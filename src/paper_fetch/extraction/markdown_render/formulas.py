"""Formula rendering helpers."""

from __future__ import annotations

import contextlib
import re
from typing import Any

from bs4 import Tag

from ...extraction.html.formula_rules import (
    is_display_formula_node,
    is_formula_container,
    is_tex_formula_script_node,
    mathml_element_from_html_node,
)
from ...formula.convert import normalize_latex
from ...formula.validation import FormulaSelection, select_formula_latex
from ...markdown.math import is_inline_dollar_math
from ...markdown.math import (
    render_inline_latex_markdown as render_inline_latex_markdown,
)
from ...utils import normalize_text


def is_mathjax_tex_node(node: Any) -> bool:
    if not isinstance(node, Tag):
        return False
    name = normalize_text(node.name or "").lower()
    if name == "tex-math":
        return True
    classes = getattr(node, "attrs", {}).get("class") or []
    if isinstance(classes, str):
        class_values = classes.split()
    else:
        class_values = [str(value) for value in classes]
    normalized_classes = {normalize_text(value).lower() for value in class_values}
    if normalized_classes & {"mathjax-tex", "tex", "tex2jax_ignore"}:
        return True
    # A complete TeX run can be the formula itself or a converted child.
    # Literal dollar text outside a formula stays prose.
    return (
        len(node.contents) == 1
        and isinstance(node.contents[0], str)
        and is_inline_dollar_math(node.contents[0].strip())
        and (
            is_formula_container(node)
            or node.get("data-paper-fetch-markdown") == "1"
            and is_formula_container(node.parent)
        )
    )


def normalize_tex_formula_text(value: str | None) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    # Silverchair's pipes delimit the HTML TeX payload, not absolute values.
    wrapper = text.strip("\u2060\u200b\ufeff").strip()
    if wrapper.startswith("|$") and wrapper.endswith("$|"):
        text = wrapper[1:-1]
    delimiter = (
        "$$"
        if text.startswith(("$$", r"\["))
        else "$"
        if text.startswith(("$", r"\("))
        else ""
    )
    latex = normalize_latex(text)
    return f"{delimiter}{latex}{delimiter}" if delimiter and latex else latex


def html_formula_selection(node: Any) -> FormulaSelection | None:
    if not isinstance(node, Tag):
        return None
    candidates: list[Any] = []
    if is_tex_formula_script_node(node):
        candidates.append(node)
    if is_mathjax_tex_node(node):
        candidates.append(node)
    candidates.extend(
        candidate
        for candidate in node.find_all("script")
        if is_tex_formula_script_node(candidate)
    )
    candidates.extend(
        candidate
        for candidate in node.find_all("tex-math")
        if isinstance(candidate, Tag)
    )
    with contextlib.suppress(Exception):
        candidates.extend(
            candidate
            for candidate in node.select(".mathjax-tex, .tex, .tex2jax_ignore")
            if isinstance(candidate, Tag)
        )
    candidates.extend(
        candidate
        for candidate in [node, *node.find_all("annotation")]
        if candidate.name == "annotation"
        and str(candidate.get("encoding") or "").lower()
        in {"application/x-tex", "application/x-latex", "text/tex", "text/x-tex"}
    )
    seen: set[int] = set()
    for candidate in candidates:
        identity = id(candidate)
        if identity in seen or candidate.find(["mjx-container", "math"]) is not None:
            continue
        seen.add(identity)
        latex = normalize_tex_formula_text(candidate.get_text("", strip=False))
        if latex:
            scope = node
            if is_tex_formula_script_node(node) and is_formula_container(node.parent):
                scope = node.parent
            return select_formula_latex(
                normalize_latex(latex),
                mathml_element_from_html_node(scope),
                display_mode=is_display_formula_node(scope),
                node_id=str(scope.get("id") or ""),
            )
    math_node = node if node.name == "math" else node.find("math")
    if (
        isinstance(math_node, Tag)
        and math_node.get("alttext")
        and (
            "ltx_Math" in math_node.get("class", ())
            or "ltx_math_unparsed" in math_node.get("class", ())
            or re.search(r"\\[A-Za-z]+", str(math_node["alttext"]))
            or math_node.find(["mi", "mn", "mo", "mrow", "msup", "msub"]) is None
        )
    ):
        return select_formula_latex(
            normalize_latex(str(math_node["alttext"])),
            mathml_element_from_html_node(node),
            display_mode=is_display_formula_node(node),
            node_id=str(node.get("id") or ""),
        )
    return None


def html_formula_latex_from_node(node: Any) -> str:
    selected = html_formula_selection(node)
    return selected.final_latex if selected else ""

"""Formula normalization helpers for Atypon browser workflow Markdown."""

from __future__ import annotations

import copy
import re
from typing import Any

from bs4 import BeautifulSoup, NavigableString, Tag

from ...extraction.html.formula_rules import (
    display_formula_nodes,
    formula_image_url_from_node,
    is_display_formula_node,
    is_formula_container,
    looks_like_formula_image,
    mathml_element_from_html_node,
)
from ...extraction.html.shared import (
    append_text_block as _append_text_block,
)
from ...extraction.html.shared import (
    short_text as _short_text,
)
from ...extraction.html.shared import (
    soup_root as _soup_root,
)
from ...extraction.markdown_render.formulas import (
    html_formula_latex_from_node,
)
from ...extraction.xml_formulas import render_external_mathml_expression
from ...markdown.images import render_markdown_image
from ...markdown.math import render_inline_latex_markdown
from ...models.schema import SemanticLosses
from ...utils import normalize_text
from .profile import _dedupe_top_level_nodes

EQUATION_NUMBER_PATTERN = re.compile(r"(\d+[A-Za-z]?)")
EQUATION_LABEL_ONLY_PATTERN = re.compile(
    r"^(?:equation\s*)?\(?\s*\d+[A-Za-z]?\s*\)?[.:]?$",
    flags=re.IGNORECASE,
)


def _is_non_table_paragraph_node(node: Tag) -> bool:
    name = normalize_text(node.name or "").lower()
    if name in {"p", "li"}:
        return True
    if (
        name == "div"
        and normalize_text(
            str((getattr(node, "attrs", None) or {}).get("role") or "")
        ).lower()
        == "paragraph"
    ):
        return True
    return False


def _mathml_element_from_node(node: Tag | None):
    return mathml_element_from_html_node(node)


def _structured_latex_from_math_node(node: Tag, *, display_mode: bool) -> str:
    expression = html_formula_latex_from_node(node)
    if expression:
        return expression
    element = _mathml_element_from_node(node)
    if element is not None:
        return render_external_mathml_expression(element, display_mode=display_mode)
    return ""


def _formula_image_url_from_node(node: Tag) -> str:
    return formula_image_url_from_node(node)


def _looks_like_formula_image_node(node: Tag) -> bool:
    return looks_like_formula_image(node, _formula_image_url_from_node(node))


def _formula_image_markdown(node: Tag) -> str:
    url = _formula_image_url_from_node(node)
    return render_markdown_image("formula", "", url)


def _display_formula_text_fallback(node: Tag) -> str:
    text = _short_text(node)
    if not text or EQUATION_LABEL_ONLY_PATTERN.fullmatch(text):
        return ""
    return text


def _display_formula_nodes(container: Tag) -> list[Tag]:
    return _dedupe_top_level_nodes(
        [node for node in display_formula_nodes(container) if isinstance(node, Tag)]
    )


def _equation_label(node: Tag) -> str:
    attrs = getattr(node, "attrs", None) or {}
    explicit_label = normalize_text(str(attrs.get("data-equation-label") or ""))
    if explicit_label:
        return explicit_label
    if normalize_text(str(attrs.get("data-no-equation-label") or "")).lower() in {
        "1",
        "true",
        "yes",
    }:
        return ""

    candidates: list[str] = []
    owner_label = None
    if isinstance(node.parent, Tag) and "formula-wrap" in node.parent.get("class", []):
        formulas = node.parent.select(":scope > .disp-formula")
        if len(formulas) == 1 and formulas[0] is node:
            owner_label = node.parent.select_one(":scope > .label")
    for candidate in (
        node.select_one(".label"),
        node.find("label"),
        node.find_previous_sibling(class_="label"),
        owner_label,
    ):
        if isinstance(candidate, Tag):
            candidates.append(_short_text(candidate))
    node_id = normalize_text(str(attrs.get("id") or ""))
    if node_id:
        id_match = re.search(
            r"(?:^|[-_])(?:disp|eqn?|equation)[-_]?0*([0-9]+[A-Za-z]?)$",
            node_id,
            flags=re.IGNORECASE,
        )
        if id_match:
            return f"Equation {id_match.group(1)}."
    for text in candidates:
        match = EQUATION_NUMBER_PATTERN.search(text)
        if match:
            return f"Equation {match.group(1)}."
    return ""


def _display_formula_replacement(
    node: Tag, soup: BeautifulSoup, losses: SemanticLosses | None = None
) -> Tag | None:
    latex = _structured_latex_from_math_node(node, display_mode=True)
    replacement = soup.new_tag("div", attrs={"data-paper-fetch-markdown": "1"})
    label = _equation_label(node)
    if label:
        _append_text_block(replacement, f"**{label}**", soup=soup)
    if latex:
        for line in ("$$", latex, "$$"):
            _append_text_block(replacement, line, soup=soup)
        return replacement
    image_markdown = _formula_image_markdown(node)
    if image_markdown:
        if losses is not None:
            losses.formula_fallback_count += 1
        _append_text_block(replacement, image_markdown, soup=soup)
        return replacement
    text_fallback = _display_formula_text_fallback(node)
    if text_fallback:
        if losses is not None:
            losses.formula_fallback_count += 1
        for line in ("$$", text_fallback, "$$"):
            _append_text_block(replacement, line, soup=soup)
        return replacement
    if losses is not None:
        losses.formula_missing_count += 1
    _append_text_block(replacement, "[Formula unavailable]", soup=soup)
    return replacement


def _direct_child_with_parent(node: Tag, parent: Tag) -> Tag | None:
    current: Tag | None = node
    while isinstance(current, Tag) and current.parent is not None:
        if current.parent is parent:
            return current
        current = current.parent if isinstance(current.parent, Tag) else None
    return None


def _clone_shallow_tag(node: Tag, soup: BeautifulSoup) -> Tag:
    clone = soup.new_tag(node.name)
    clone.attrs = copy.deepcopy(getattr(node, "attrs", None) or {})
    return clone


def _insert_split_paragraph(
    parent: Tag, children: list[Any], soup: BeautifulSoup
) -> None:
    segment = _clone_shallow_tag(parent, soup)
    for child in children:
        if (
            NavigableString is not None and isinstance(child, NavigableString)
        ) or isinstance(child, Tag):
            segment.append(child.extract())
    if normalize_text(segment.get_text(" ", strip=True)):
        parent.insert_before(segment)
        return
    segment.decompose()


def _split_paragraph_display_formula_blocks(
    parent: Tag, soup: BeautifulSoup, losses: SemanticLosses | None = None
) -> bool:
    formula_nodes: dict[int, Tag] = {}
    for formula_node in _display_formula_nodes(parent):
        direct_child = _direct_child_with_parent(formula_node, parent)
        if isinstance(direct_child, Tag):
            formula_nodes[id(direct_child)] = formula_node
    if not formula_nodes:
        return False

    pending_children: list[Any] = []
    for child in list(parent.contents):
        matched_formula_node = formula_nodes.get(id(child))
        if matched_formula_node is None:
            pending_children.append(child)
            continue
        replacement = _display_formula_replacement(matched_formula_node, soup, losses)
        if pending_children:
            _insert_split_paragraph(parent, pending_children, soup)
            pending_children = []
        if replacement is not None:
            parent.insert_before(replacement)
    if pending_children:
        _insert_split_paragraph(parent, pending_children, soup)
    parent.decompose()
    return True


def _normalize_display_formula_blocks(
    container: Tag, losses: SemanticLosses | None = None
) -> None:
    soup = _soup_root(container)
    if soup is None:
        return
    handled_parents: set[int] = set()
    nodes = _display_formula_nodes(container)
    for node in nodes:
        if not isinstance(node, Tag) or not isinstance(node.parent, Tag):
            continue
        parent = node.parent
        if not _is_non_table_paragraph_node(parent) or id(parent) in handled_parents:
            continue
        if _split_paragraph_display_formula_blocks(parent, soup, losses):
            handled_parents.add(id(parent))

    for node in nodes:
        if not isinstance(node, Tag) or node.parent is None:
            continue
        replacement = _display_formula_replacement(node, soup, losses)
        if replacement is None:
            continue
        node.replace_with(replacement)


def _is_display_formula_math(node: Tag) -> bool:
    return is_display_formula_node(node)


def _inline_math_replacement_target(node: Tag) -> Tag:
    # Native TeX can be a sibling of the presentation MathML. Replace their
    # shared formula wrapper once instead of converting its MathML first.
    for parent in node.parents:
        if parent.name in {"p", "li", "td", "section", "article"}:
            break
        if is_formula_container(parent) and (
            html_formula_latex_from_node(parent)
            or (parent.find("img") and len(parent.find_all("math")) == 1)
        ):
            return parent
    for current in (
        node.find_parent("mjx-container"),
        node.find_parent("mjx-assistive-mml"),
    ):
        if isinstance(current, Tag):
            # A second MathJax render can itself sit in the assistive layer.
            while (
                current.parent
                and current.parent.name == "mjx-assistive-mml"
                and (outer := current.parent.parent) is not None
                and outer.name == "mjx-container"
                and len(outer.find_all("math")) == 1
            ):
                current = outer
            return current
    return node


def _raw_markdown_node(markdown: str) -> Tag:
    replacement = Tag(name="span", attrs={"data-paper-fetch-markdown": "1"})
    replacement.string = markdown
    return replacement


def _normalize_inline_math_nodes(
    container: Tag, losses: SemanticLosses | None = None
) -> None:
    for math_node in list(container.find_all("math")):
        if not isinstance(math_node, Tag) or math_node.parent is None:
            continue
        if _is_display_formula_math(math_node):
            continue
        target = _inline_math_replacement_target(math_node)
        latex = _structured_latex_from_math_node(target, display_mode=False)
        if latex:
            target.replace_with(_raw_markdown_node(render_inline_latex_markdown(latex)))
            continue
        image = _formula_image_markdown(target) or _formula_image_markdown(math_node)
        if losses is not None:
            if image:
                losses.formula_fallback_count += 1
            else:
                losses.formula_missing_count += 1
        target.replace_with(_raw_markdown_node(image or "[Formula unavailable]"))


def _inline_latex_markdown(value: str) -> str:
    return render_inline_latex_markdown(value)


def _normalize_inline_formula_image_nodes(
    container: Tag, losses: SemanticLosses | None = None
) -> None:
    for image in list(container.find_all("img")):
        if not isinstance(image, Tag) or image.parent is None:
            continue
        if not _looks_like_formula_image_node(image):
            continue
        latex = _latex_from_nearest_formula_container(image)
        if latex:
            image.replace_with(_raw_markdown_node(_inline_latex_markdown(latex)))
            continue
        if losses is not None:
            losses.formula_fallback_count += 1
        image.replace_with(_raw_markdown_node(_formula_image_markdown(image)))


def _latex_from_nearest_formula_container(node: Tag) -> str:
    current: Tag | None = node
    while isinstance(current, Tag) and current.name not in {
        "p",
        "li",
        "td",
        "section",
        "article",
    }:
        if is_formula_container(current):
            return html_formula_latex_from_node(current)
        current = current.parent
    return ""

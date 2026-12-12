"""MDPI math."""

from __future__ import annotations

import copy
from typing import Any

from bs4 import BeautifulSoup, NavigableString, Tag

from ..extraction.html.formula_rules import (
    is_formula_script_node,
    is_tex_formula_script_node,
    mathml_element_from_html_node,
)
from ..extraction.html.inline import render_html_inline_node
from ..extraction.html.parsing import choose_parser
from ..extraction.html.shared import append_text_block, short_text, soup_root
from ..extraction.markdown_render.formulas import (
    html_formula_latex_from_node,
    render_html_formula_container,
)
from ..extraction.xml_formulas import (
    render_external_mathml_expression,
)
from ..markdown.math import protect_markdown_math, restore_markdown_math
from ..utils import normalize_text
from ._mdpi_nodes import _has_class, _nuxt_article_field

_MDPI_FORMULA_BLOCK_ATTR = "data-paper-fetch-mdpi-formula-block"


def _restore_mdpi_lazy_math(soup: BeautifulSoup, container: Tag) -> None:
    if container.find("mjx-lazy") is None:
        return
    contents = _nuxt_article_field(soup, "contents")
    if not isinstance(contents, str):
        return
    original = BeautifulSoup(contents, choose_parser())
    owners = {node["id"]: node for node in original.select("[id]") if node["id"]}
    # MathJax replaces a math element in-place. Match its host within the
    # nearest identified formula, paragraph, section or table cell.
    for wrapper in container.select("mjx-container:has(> mjx-lazy)"):
        host = wrapper.parent
        path = []
        while isinstance(host, Tag) and host.get("id") not in owners:
            path.append((host.name, len(host.find_previous_siblings(host.name))))
            host = host.parent
        if not isinstance(host, Tag):
            continue
        peer = owners[host["id"]]
        for tag, index in reversed(path):
            siblings = peer.find_all(tag, recursive=False)
            if index >= len(siblings):
                break
            peer = siblings[index]
        else:
            originals = peer.find_all("math", recursive=False)
            slots = wrapper.parent.find_all(["mjx-container", "math"], recursive=False)
            if len(originals) == len(slots):
                index = next(i for i, slot in enumerate(slots) if slot is wrapper)
                wrapper.replace_with(copy.deepcopy(originals[index]))


def _render_mdpi_inline_text(node: Tag | None) -> str:
    if node is None:
        return ""
    protected, expressions = protect_markdown_math(
        render_html_inline_node(
            node,
            policy="body",
            render_text_styles=False,
            break_render=" ",
        )
    )
    return restore_markdown_math(normalize_text(protected), expressions)


def _render_mdpi_mathml_latex(node: Tag, *, display_mode: bool) -> str:
    source = html_formula_latex_from_node(node)
    if source:
        return source
    element = mathml_element_from_html_node(node)
    if element is None:
        return ""
    return render_external_mathml_expression(element, display_mode=display_mode)


def _mdpi_formula_label(node: Tag) -> str:
    for selector in ("label", ".l", ".html-formula-number"):
        label_node = node.select_one(selector)
        if isinstance(label_node, Tag):
            label = short_text(label_node)
            if label:
                return label
    return ""


def _mdpi_markdown_formula_replacement(
    node: Tag,
    *,
    display_mode: bool,
    label: str = "",
) -> Tag | NavigableString | None:
    latex = _render_mdpi_mathml_latex(node, display_mode=display_mode)
    if not latex:
        return None
    if not display_mode:
        raw = Tag(name="span", attrs={"data-paper-fetch-markdown": "1"})
        raw.string = f"${latex}$"
        return raw

    soup = soup_root(node)
    if soup is None:
        return None
    replacement = soup.new_tag("div")
    replacement[_MDPI_FORMULA_BLOCK_ATTR] = "1"
    replacement["data-paper-fetch-markdown"] = "1"
    replacement.string = f"$$\n{latex}\n$$" + (f"\n\n{label}" if label else "")
    return replacement


def _mdpi_formula_content_node(node: Tag) -> Tag:
    content = node.select_one(".f")
    if isinstance(content, Tag):
        return content
    return node


def _mdpi_html_formula_text(node: Tag) -> str:
    content_node = _mdpi_formula_content_node(node)
    rendered = _render_mdpi_inline_text(content_node)
    if rendered:
        return rendered
    copied = copy.deepcopy(content_node)
    for label_node in list(copied.select("label, .l, .html-formula-number")):
        label_node.decompose()
    return normalize_text(copied.get_text(" ", strip=True))


def _mdpi_formula_text_replacement(node: Tag, *, label: str = "") -> Tag | None:
    formula_text = _mdpi_html_formula_text(node)
    if not formula_text:
        return None
    soup = soup_root(node)
    if soup is None:
        return None
    replacement = soup.new_tag("div")
    replacement[_MDPI_FORMULA_BLOCK_ATTR] = "1"
    replacement["data-paper-fetch-markdown"] = "1"
    append_text_block(replacement, formula_text, soup=soup)
    normalized_label = normalize_text(label)
    if normalized_label:
        append_text_block(replacement, normalized_label, soup=soup)
    return replacement


def _normalize_mdpi_mathjax_groups(container: Tag) -> None:
    """Keep one source representation for an identified MathJax sibling group."""
    for script in list(container.find_all("script")):
        if not is_formula_script_node(script):
            continue
        script_id = str(script.get("id") or "")
        if not script_id.startswith("MathJax-Element-"):
            continue
        frame = script.find_previous_sibling()
        if not isinstance(frame, Tag):
            continue
        frame_node = frame.select_one(".MathJax") or frame
        if str(frame_node.get("id") or "") != f"{script_id}-Frame":
            continue
        preview = frame.find_previous_sibling()
        if not isinstance(preview, Tag) or not _has_class(preview, "MathJax_Preview"):
            preview = None
        display = _has_class(frame, "MathJax_Display") or "mode=display" in str(
            script.get("type") or ""
        )

        math_node = preview.find("math") if preview is not None else None
        if not isinstance(math_node, Tag) or not normalize_text(math_node.get_text()):
            math_node = None
            if not is_tex_formula_script_node(script):
                source = BeautifulSoup(str(script.string or ""), choose_parser())
                math_node = source.find("math")
        if isinstance(math_node, Tag) and normalize_text(math_node.get_text()):
            replacement: Tag | NavigableString = math_node.extract()
            if display:
                replacement["display"] = "block"
        else:
            soup = soup_root(script)
            if soup is None:
                continue
            replacement = soup.new_tag("div" if display else "span")
            replacement["class"] = ["disp-formula" if display else "inline-equation"]
            if is_tex_formula_script_node(script):
                tex = soup.new_tag("tex-math")
                tex.string = str(script.string or "")
                replacement.append(tex)
            rendered = render_html_formula_container(replacement)
            if display:
                replacement.clear()
                replacement.attrs = {
                    _MDPI_FORMULA_BLOCK_ATTR: "1",
                    "data-paper-fetch-markdown": "1",
                }
                replacement.string = rendered.strip()
            else:
                replacement = Tag(name="span", attrs={"data-paper-fetch-markdown": "1"})
                replacement.string = rendered
        frame.replace_with(replacement)
        if preview is not None:
            preview.decompose()
        script.decompose()


def _normalize_mdpi_formula_dom(container: Tag) -> None:
    for formula in list(container.select(".html-disp-formula-info")):
        if not isinstance(formula, Tag) or formula.parent is None:
            continue
        replacement = _mdpi_markdown_formula_replacement(
            formula,
            display_mode=True,
            label=_mdpi_formula_label(formula),
        )
        if replacement is None:
            replacement = _mdpi_formula_text_replacement(
                formula,
                label=_mdpi_formula_label(formula),
            )
        if replacement is not None:
            formula.replace_with(replacement)

    for math_node in list(container.select("math[display='block']")):
        if not isinstance(math_node, Tag) or math_node.parent is None:
            continue
        replacement = _mdpi_markdown_formula_replacement(
            math_node,
            display_mode=True,
        )
        if replacement is not None:
            math_node.replace_with(replacement)

    for math_node in list(container.find_all("math")):
        if not isinstance(math_node, Tag) or math_node.parent is None:
            continue
        replacement = _mdpi_markdown_formula_replacement(
            math_node,
            display_mode=False,
        )
        if replacement is not None:
            math_node.replace_with(replacement)


def _copy_mdpi_paragraph_attrs(node: Tag) -> dict[str, Any]:
    attrs: dict[str, Any] = {}
    for key, value in (getattr(node, "attrs", None) or {}).items():
        if key == "id":
            continue
        attrs[key] = copy.copy(value)
    return attrs


def _mdpi_node_has_renderable_content(node: Tag) -> bool:
    return bool(
        normalize_text(node.get_text(" ", strip=True))
        or node.find("img")
        or node.find("math")
    )


def _new_mdpi_split_paragraph(source: Tag, soup: BeautifulSoup) -> Tag:
    paragraph = soup.new_tag("p")
    paragraph.attrs.update(_copy_mdpi_paragraph_attrs(source))
    return paragraph


def _flush_mdpi_split_paragraph(
    parts: list[Tag],
    paragraph: Tag,
    source: Tag,
    soup: BeautifulSoup,
) -> Tag:
    if _mdpi_node_has_renderable_content(paragraph):
        parts.append(paragraph)
    return _new_mdpi_split_paragraph(source, soup)


def _is_mdpi_formula_block_node(node: Tag) -> bool:
    return bool(node.get(_MDPI_FORMULA_BLOCK_ATTR))


def _split_mdpi_paragraph_display_blocks(container: Tag) -> None:
    soup = soup_root(container)
    if soup is None:
        return
    for paragraph in list(container.select(".html-p, div[role='paragraph'], p")):
        if not isinstance(paragraph, Tag) or paragraph.parent is None:
            continue
        formula_blocks = [
            child
            for child in paragraph.find_all(True, recursive=False)
            if isinstance(child, Tag) and _is_mdpi_formula_block_node(child)
        ]
        if not formula_blocks:
            continue

        parts: list[Tag] = []
        current = _new_mdpi_split_paragraph(paragraph, soup)
        for child in list(paragraph.contents):
            if isinstance(child, Tag) and _is_mdpi_formula_block_node(child):
                current = _flush_mdpi_split_paragraph(parts, current, paragraph, soup)
                parts.append(child.extract())
                continue
            current.append(child.extract())
        _flush_mdpi_split_paragraph(parts, current, paragraph, soup)

        if not parts:
            paragraph.decompose()
            continue
        for part in reversed(parts):
            paragraph.insert_after(part)
        paragraph.decompose()

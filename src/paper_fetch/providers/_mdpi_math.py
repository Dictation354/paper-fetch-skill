"""MDPI math."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterator

from bs4 import BeautifulSoup, Tag

from ..extraction.html.formula_rules import (
    is_formula_script_node,
    is_tex_formula_script_node,
)
from ..extraction.html.parsing import choose_parser
from ..extraction.html.shared import soup_root
from ..extraction.rich_text import source_ref
from ..utils import normalize_text
from ._mdpi_nodes import _has_class, _nuxt_article_field, saved_fields

_SLOTS = (
    "mjx-container[ctxtmenu_counter]:has(> mjx-lazy:only-child), "
    "mjx-container.MathJax[ctxtmenu_counter]:has(> mjx-math:first-child)"
    ":has(> mjx-speech:nth-child(2):last-child)"
)


def matching_equation(wrapper: Tag, math: Tag) -> bool:
    """Do not overwrite an independent visible expression at the same ordinal."""
    if lazy := wrapper.find("mjx-lazy", recursive=False):
        return lazy.get("data-mjx-lazy") == wrapper[
            "ctxtmenu_counter"
        ] and not wrapper.get_text(strip=True)
    # MathJax inserts invisible function application and multiplication marks.
    visible = unicodedata.normalize("NFKC", wrapper.get_text(strip=True))
    return visible.replace("\u2061", "").replace("\u2062", "") == math.get_text(
        strip=True
    )


def article_equations(soup: Tag, slots: list[Tag]) -> Iterator[tuple[Tag, Tag]]:
    """Match lazy and typeset MathJax slots at their original MathML positions."""
    if not slots:
        return
    contents = _nuxt_article_field(soup, "contents")
    if not isinstance(contents, str):
        return
    original = BeautifulSoup(contents, choose_parser())
    owners: dict[str, Tag | None] = {}
    for node in original.select("[id]"):
        if identity := node["id"]:
            owners[identity] = node if identity not in owners else None
    # MathJax replaces a math element in-place. Match its host within the
    # nearest identified formula, paragraph, section or table cell.
    counters = Counter(n["ctxtmenu_counter"] for n in slots)
    for wrapper in slots:
        if counters[wrapper["ctxtmenu_counter"]] != 1:
            continue
        host = wrapper.parent
        path = []
        while isinstance(host, Tag) and not host.get("id"):
            path.append((host.name, len(host.find_previous_siblings(host.name))))
            host = host.parent
        if not isinstance(host, Tag) or (peer := owners.get(host["id"])) is None:
            continue
        for tag, index in reversed(path):
            siblings = peer.find_all(tag, recursive=False)
            if index >= len(siblings):
                break
            peer = siblings[index]
        else:
            originals = peer.find_all("math", recursive=False)
            siblings = wrapper.parent.find_all(
                ["mjx-container", "math"], recursive=False
            )
            if len(originals) == len(siblings):
                index = next(i for i, slot in enumerate(siblings) if slot is wrapper)
                if matching_equation(wrapper, originals[index]):
                    yield wrapper, originals[index]


def equation_slots(container: Tag) -> list[Tag]:
    return list(container.select(_SLOTS))


def _restore_mdpi_math(soup: BeautifulSoup, container: Tag) -> None:
    slots = equation_slots(container)
    if saved := saved_fields().get("math"):
        expressions = {
            path: BeautifulSoup(value, choose_parser()).math
            for path, (_, value) in saved.items()
        }
    else:
        expressions = {
            source_ref(slot, "formula").node_path: math
            for slot, math in article_equations(soup, slots)
        }
    for slot in slots:
        path = slot["data-paper-fetch-path"]
        if expression := expressions.get(path):
            expression["data-paper-fetch-path"] = path
            slot.replace_with(expression)
        elif slot.find("mjx-lazy", recursive=False) and not slot.get_text(strip=True):
            # A pre-projection snapshot may have only the empty lazy control.
            slot.name = "math"
            slot.clear()


def _math_sibling(node: Tag) -> Tag | None:
    for sibling in node.previous_siblings:
        if isinstance(sibling, Tag):
            return sibling
        if sibling.strip():
            break
    return None


def paired_previews(container: Tag) -> Iterator[tuple[str, Tag, Tag]]:
    """A complete preview may precede a processed frame or a pending display."""
    for node in container.select(
        ".MathJax.MathJax_Processed[id], .MathJax_Display.MathJax_Processing > .MathJax[id]"
    ):
        if not re.fullmatch(r"MathJax-Element-\d+-Frame", node["id"]):
            continue
        frame = node if _has_class(node, "MathJax_Processed") else node.parent
        preview = _math_sibling(frame)
        if preview and _has_class(preview, "MathJax_Preview"):
            if math := preview.select_one(":scope > math:only-child"):
                yield node["id"], frame, math


def _normalize_mdpi_mathjax_groups(container: Tag) -> None:
    """Keep one source representation for an identified MathJax sibling group."""
    if frames := saved_fields().get("frames"):
        for key, frame, math in paired_previews(container):
            if key in frames:
                preview = math.parent
                frame.replace_with(math.extract())
                preview.decompose()
    for script in list(container.find_all("script")):
        if not is_formula_script_node(script):
            continue
        script_id = str(script.get("id") or "")
        if (
            not script_id.startswith("MathJax-Element-")
            or not script_id.removeprefix("MathJax-Element-").isdigit()
        ):
            continue
        frame = _math_sibling(script)
        if not isinstance(frame, Tag):
            continue
        if _has_class(frame, "MathJax_Preview") and script.get("type") == "math/mml":
            # A pending formula has its visible preview but no typeset frame.
            # Preserve its original position. The audit compares the script.
            preview_math = frame.select_one(":scope > math:only-child")
            if preview_math and preview_math.get_text(strip=True):
                # A matching typeset caption already exposes the bare math
                # element. Its pending preview has the same source content.
                frame.unwrap()
                script.decompose()
            continue
        frame_node = frame.select_one(".MathJax") or frame
        if str(frame_node.get("id") or "") != f"{script_id}-Frame":
            continue
        preview = _math_sibling(frame)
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
            replacement = math_node.extract()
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
        if not replacement.get("data-paper-fetch-path") and script.get(
            "data-paper-fetch-path"
        ):
            replacement["data-paper-fetch-path"] = script["data-paper-fetch-path"]
        frame.replace_with(replacement)
        if preview is not None:
            preview.decompose()
        script.decompose()


def _normalize_mdpi_formula_dom(container: Tag) -> None:
    # Display equations can contain MathML or literal chemistry with scripts.
    # Keep each label as a separate source paragraph in both cases.
    for formula in container.select(".html-disp-formula-info"):
        for expression in formula.select(":scope > .f > math"):
            expression["display"] = "block"
        for label in formula.select(":scope > .l, :scope > .html-formula-number"):
            label.name = "p"

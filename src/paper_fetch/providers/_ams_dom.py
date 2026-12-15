"""AMS HTML extraction callbacks."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import BeautifulSoup, NavigableString, Tag

from ..extraction.html.formula_rules import (
    FORMULA_IMAGE_ATTRS,
    MATHML_SCRIPT_TYPES,
    _candidate_urls,
    is_display_formula_node,
    is_formula_container,
    mathml_element_from_html_node,
)
from ..extraction.html.inline import render_html_inline_node
from ..extraction.html.parsing import choose_parser
from ..extraction.html.shared import soup_root as _soup_root
from ..extraction.markdown_render.formulas import (
    html_formula_latex_from_node,
)
from ..extraction.markdown_render.sections import source_selector
from ..extraction.xml_formulas import (
    render_external_mathml_expression,
)
from ..markdown.math import render_inline_latex_markdown
from ..utils import normalize_text
from ._ams_markdown import _normalize_ams_label_text

# AMS Atypon XSL emits display equation ids as E1/E02/E2a and unnumbered
# equation ids as UE1/UE02. Keep this provider-owned because it is DOM-source
# naming, not a generic equation label convention.
AMS_EQUATION_ID_PATTERN = re.compile(r"^E0*([0-9]+[A-Za-z]?)$", flags=re.IGNORECASE)
AMS_UNNUMBERED_EQUATION_ID_PATTERN = re.compile(
    r"^UE0*[0-9]+[A-Za-z]?$",
    flags=re.IGNORECASE,
)
AMS_EQUATION_LABEL_PATTERN = re.compile(
    r"\b(?:eq(?:uation)?\.?)\s*[\(\[]?\s*([0-9]+[A-Za-z]?)\s*[\)\]]?\.?",
    flags=re.IGNORECASE,
)
AMS_MATHJAX_RENDERED_SELECTORS = (
    ".MathJax_CHTML",
    ".MathJax_SVG",
    ".MathJax",
    ".mjx-chtml",
    "mjx-container",
)
AMS_INLINE_MARKDOWN_TAGS = (
    "inline-formula",
    "math",
    "i",
    "em",
    "b",
    "strong",
    "sub",
    "sup",
)
AMS_INLINE_SKIP_ANCESTOR_TAGS = {"math", "script", "style", "table"}


def prepare_source_images(container: Any, source_url: str) -> None:
    """Resolve image renditions before formula and object rendering."""
    for node in container.select(
        "img, .tableWrap a[href], .formula, inline-formula, .inline-formula"
    ):
        for attr in (*FORMULA_IMAGE_ATTRS, "href"):
            value = str(node.get(attr) or "")
            if value.startswith("/view/") or (
                value
                and not value.startswith("#")
                and (
                    node.find_parent(class_="tableWrap") is None or _formula_image(node)
                )
            ):
                node[attr] = urljoin(source_url, value)


def _normalize_nested_sup_sub(container: Any) -> None:
    if not isinstance(container, Tag):
        return
    for node in list(container.find_all(["sup", "sub"])):
        if not isinstance(node, Tag):
            continue
        nested = node.find(node.name)
        if not isinstance(nested, Tag):
            continue
        nested_text = normalize_text(nested.get_text(" ", strip=True))
        if (
            not nested_text
            or normalize_text(node.get_text(" ", strip=True)) != nested_text
        ):
            continue
        nested.unwrap()


def _normalize_ams_formula_dom(container: Any) -> None:
    if not isinstance(container, Tag):
        return
    for inline in container.select("inline-formula, .inline-formula"):
        image = inline.find("img")
        if image is not None and (latex := _render_ams_mathml_inline(inline)):
            expression = inline.find("math")
            if expression is not None:
                image.decompose()
            else:
                replacement = Tag(name="span", attrs={"data-paper-fetch-markdown": "1"})
                replacement.string = latex
                image.replace_with(replacement)
    for node in list(container.select("div.formula")):
        if not isinstance(node, Tag):
            continue
        label = _ams_equation_label(node)
        if label:
            node["data-equation-label"] = label
            node.attrs.pop("data-no-equation-label", None)
        elif _is_ams_unnumbered_formula(node):
            node["data-no-equation-label"] = "true"
            node.attrs.pop("data-equation-label", None)
        raw_classes = node.get("class") or []
        classes = (
            raw_classes.split() if isinstance(raw_classes, str) else list(raw_classes)
        )
        if "display-formula" not in classes:
            classes.append("display-formula")
            node["class"] = classes
    for node in list(container.select(", ".join(AMS_MATHJAX_RENDERED_SELECTORS))):
        parent = node.parent
        if not isinstance(parent, Tag):
            continue
        _move_rendered_mathml_source_before_node(node)
        if _has_mathml_outside_node(parent, node):
            node.decompose()
    for script in list(container.find_all("script")):
        if not isinstance(script, Tag):
            continue
        if not _is_mathml_script(script):
            continue
        parent = script.parent if isinstance(script.parent, Tag) else None
        if parent is not None and parent.find("math") is None:
            _insert_mathml_from_script(script)
        if parent is not None and parent.find("math") is not None:
            script.decompose()


def _ams_equation_label(node: Any) -> str:
    if not isinstance(node, Tag):
        return ""
    candidates: list[str] = []
    for attr_name in ("data-label", "aria-label", "title"):
        value = normalize_text(str(node.get(attr_name) or ""))
        if value:
            candidates.append(value)
    for candidate in (
        node.select_one(".label"),
        node.find("label"),
        node.find_previous_sibling(class_="label"),
    ):
        if isinstance(candidate, Tag):
            text = normalize_text(candidate.get_text(" ", strip=True))
            if text:
                candidates.append(text)
    for text in candidates:
        match = AMS_EQUATION_LABEL_PATTERN.search(text) or re.fullmatch(
            r"\(?([0-9]+[A-Za-z]?)\)?", text
        )
        if match:
            return f"Equation {match.group(1)}."

    node_id = normalize_text(str(node.get("id") or ""))
    id_match = AMS_EQUATION_ID_PATTERN.match(node_id)
    if id_match:
        return f"Equation {id_match.group(1)}."
    return ""


def _is_ams_unnumbered_formula(node: Any) -> bool:
    if not isinstance(node, Tag):
        return False
    node_id = normalize_text(str(node.get("id") or ""))
    return bool(AMS_UNNUMBERED_EQUATION_ID_PATTERN.match(node_id))


def _is_mathml_script(node: Any) -> bool:
    if not isinstance(node, Tag):
        return False
    if normalize_text(node.name or "").lower() != "script":
        return False
    script_type = normalize_text(str(node.get("type") or "")).lower()
    return script_type in MATHML_SCRIPT_TYPES


def _math_node_has_payload(node: Any) -> bool:
    if not isinstance(node, Tag):
        return False
    return bool(normalize_text(node.get_text(" ", strip=True)))


def _has_mathml_outside_node(parent: Any, node: Any) -> bool:
    if not isinstance(parent, Tag) or not isinstance(node, Tag):
        return False
    for math_node in parent.find_all("math"):
        if not isinstance(math_node, Tag):
            continue
        if node in getattr(math_node, "parents", ()):
            continue
        if _math_node_has_payload(math_node):
            return True
    for script in parent.find_all("script"):
        if script is node or node in getattr(script, "parents", ()):
            continue
        if _is_mathml_script(script):
            return True
    return False


def _move_rendered_mathml_source_before_node(node: Any) -> None:
    if not isinstance(node, Tag):
        return
    parent = node.parent if isinstance(node.parent, Tag) else None
    if parent is None or _has_mathml_outside_node(parent, node):
        return
    for math_node in node.find_all("math"):
        if isinstance(math_node, Tag) and _math_node_has_payload(math_node):
            node.insert_before(math_node.extract())
            return
    for script in node.find_all("script"):
        if isinstance(script, Tag) and _is_mathml_script(script):
            node.insert_before(script.extract())
            return


def _insert_mathml_from_script(script: Any) -> bool:
    if not isinstance(script, Tag):
        return False
    raw_mathml = (
        script.string if script.string is not None else script.decode_contents()
    )
    if not normalize_text(str(raw_mathml or "")):
        return False
    # MathJax stores raw MathML markup in script text; parse the fragment into DOM.
    fragment = BeautifulSoup(str(raw_mathml or ""), choose_parser())
    math_node = fragment.find("math")
    if not isinstance(math_node, Tag) or not _math_node_has_payload(math_node):
        return False
    script.insert_before(math_node.extract())
    return True


def _render_ams_mathml_inline(node: Any) -> str:
    if not isinstance(node, Tag):
        return ""
    source = html_formula_latex_from_node(node)
    if source:
        return render_inline_latex_markdown(source)
    element = mathml_element_from_html_node(node)
    if element is None:
        return ""
    expression = render_external_mathml_expression(element, display_mode=False)
    return render_inline_latex_markdown(expression)


def _math_node_from_mathml_script(node: Any) -> Any:
    if not isinstance(node, Tag):
        return None
    if not _is_mathml_script(node):
        return None
    raw_mathml = node.string if node.string is not None else node.decode_contents()
    if not normalize_text(str(raw_mathml or "")):
        return None
    # MathJax stores raw MathML markup in script text; parse the fragment into DOM.
    fragment = BeautifulSoup(str(raw_mathml or ""), choose_parser())
    math_node = fragment.find("math")
    return math_node if isinstance(math_node, Tag) else None


def _ams_raw_inline_markdown_from_node(node: Any) -> str | None:
    if not isinstance(node, Tag):
        return None
    name = normalize_text(node.name or "").lower()
    if name == "a" and node.get("href"):
        from ..extraction.markdown_render.sections import _raw_inline_markdown_from_node

        return _raw_inline_markdown_from_node(node)
    if name == "inline-formula" and node.find("img"):
        from ..extraction.markdown_render.formulas import render_html_formula_container

        return render_html_formula_container(node)
    if name == "inline-formula":
        math_node = node.find("math")
        if isinstance(math_node, Tag):
            return _render_ams_mathml_inline(math_node) or None
        for script in node.find_all("script"):
            math_from_script = _math_node_from_mathml_script(script)
            if isinstance(math_from_script, Tag):
                return _render_ams_mathml_inline(math_from_script) or None
        return None
    if name == "math":
        if is_display_formula_node(node):
            return None
        return _render_ams_mathml_inline(node) or None
    if name == "script":
        math_from_script = _math_node_from_mathml_script(node)
        if isinstance(math_from_script, Tag):
            return _render_ams_mathml_inline(math_from_script) or None
    return None


def _first_text_in_ams_subtree(node: Any) -> str | None:
    if NavigableString is not None and isinstance(node, NavigableString):
        return str(node)
    if not isinstance(node, Tag):
        return None
    if normalize_text(node.name or "").lower() in {"math", "script", "style"}:
        return None
    for child in node.descendants:
        if NavigableString is not None and isinstance(child, NavigableString):
            return str(child)
    return None


def _next_ams_text_after_node(node: Any) -> str:
    if not isinstance(node, Tag):
        return ""
    current: Any = node
    while isinstance(getattr(current, "parent", None), Tag):
        pending_space = ""
        for sibling in current.next_siblings:
            text = _first_text_in_ams_subtree(sibling)
            if text is None:
                continue
            if normalize_text(text):
                return f"{pending_space}{text}"
            pending_space += text
        current = current.parent
    return ""


def _restore_ams_supsub_parenthesis_spacing(source_node: Any, text: str) -> str:
    if not isinstance(source_node, Tag) or not text:
        return text
    candidates: list[Any] = []
    if normalize_text(source_node.name or "").lower() in {"sub", "sup"}:
        candidates.append(source_node)
    candidates.extend(source_node.find_all(["sub", "sup"]))
    restored = text
    for candidate in candidates:
        if not isinstance(candidate, Tag):
            continue
        next_text = _next_ams_text_after_node(candidate)
        if not re.match(r"\s+\(", next_text or ""):
            continue
        tag_name = normalize_text(candidate.name or "").lower()
        marker = f"</{tag_name}>("
        replacement = f"</{tag_name}> ("
        if marker in restored:
            restored = restored.replace(marker, replacement, 1)
    return restored


def _normalize_ams_inline_text_spacing(text: str, *, source_node: Any = None) -> str:
    normalized = normalize_text(text)
    normalized = _restore_ams_supsub_parenthesis_spacing(source_node, normalized)
    return normalize_text(normalized)


def _render_ams_inline_text(node: Any) -> str:
    try:
        text = render_html_inline_node(
            node,
            policy="body",
            raw_markdown_from_node=_ams_raw_inline_markdown_from_node,
        )
    except Exception:
        from ..extraction.markdown_render.sections import render_clean_text_from_html

        text = render_clean_text_from_html(node, collapse_prose_line_breaks=True)
    return _normalize_ams_inline_text_spacing(text, source_node=node)


def _caption_paragraph_texts(wrapper: Any) -> list[str]:
    if not isinstance(wrapper, Tag):
        return []
    texts: list[str] = []
    for paragraph in wrapper.find_all("p", recursive=False):
        if not isinstance(paragraph, Tag):
            continue
        if "citation" in paragraph.get("class", []):
            continue
        text = _render_ams_inline_text(paragraph)
        if text:
            texts.append(text)
        paragraph.decompose()
    return texts


def _normalize_ams_figure_captions(container: Any) -> None:
    if not isinstance(container, Tag):
        return
    for wrapper in list(container.select(".figure-text-wrapper")):
        if not isinstance(wrapper, Tag):
            continue
        figcaption = wrapper.find("figcaption")
        if not isinstance(figcaption, Tag):
            continue
        label = _normalize_ams_label_text(
            figcaption.get_text(" ", strip=True),
            kind="figure",
        )
        caption_parts = _caption_paragraph_texts(wrapper)
        if label or caption_parts:
            figcaption.clear()
            figcaption.append(
                " ".join(part for part in [label, *caption_parts] if part)
            )
            figcaption["data-paper-fetch-markdown"] = "1"


def _normalize_ams_table_captions(container: Any) -> None:
    if not isinstance(container, Tag):
        return
    for table_wrap in list(container.select(".tableWrap")):
        if not isinstance(table_wrap, Tag):
            continue
        label_node = table_wrap.select_one(".tableWrapLabel")
        if isinstance(label_node, Tag):
            label = _normalize_ams_label_text(
                label_node.get_text(" ", strip=True),
                kind="table",
            )
            if label:
                label_node.clear()
                label_node.append(label)
        caption_node = table_wrap.select_one(".tableWrapCaption")
        if isinstance(caption_node, Tag):
            for paragraph in caption_node.find_all("p"):
                if not isinstance(paragraph, Tag):
                    continue
                text = _render_ams_inline_text(paragraph)
                if text:
                    paragraph.clear()
                    paragraph.append(text)
                    paragraph["data-paper-fetch-markdown"] = "1"


def _normalize_ams_footnotes(container: Any) -> None:
    if not isinstance(container, Tag):
        return
    soup = _soup_root(container)
    if soup is None:
        return
    for group in list(container.select(".footnoteGroup")):
        if not isinstance(group, Tag):
            continue
        if not group.select_one(":scope > h2") and group.select_one(".footnote"):
            heading = soup.new_tag("h2")
            heading["data-paper-fetch-source"] = source_selector(group)
            heading.string = "Footnotes"
            group.insert(0, heading)
        for note in group.select(".footnote"):
            label = note.select_one(":scope > .label, :scope > label")
            if label is not None:
                label.name = "sup"
                paragraph = label.find_next_sibling()
                if paragraph is not None and paragraph.name == "p":
                    paragraph.insert(0, " ")
                    paragraph.insert(0, label.extract())


def _is_descendant_of_any_ams_node(node: Any, ancestors: list[Any]) -> bool:
    if not isinstance(node, Tag):
        return False
    return any(
        isinstance(ancestor, Tag) and ancestor in getattr(node, "parents", ())
        for ancestor in ancestors
    )


def _has_ams_inline_skip_ancestor(node: Any) -> bool:
    if not isinstance(node, Tag):
        return True
    for parent in getattr(node, "parents", ()):
        if not isinstance(parent, Tag):
            continue
        parent_name = normalize_text(parent.name or "").lower()
        if parent_name in AMS_INLINE_SKIP_ANCESTOR_TAGS:
            return True
    return False


def _should_normalize_ams_inline_node(node: Any) -> bool:
    if not isinstance(node, Tag):
        return False
    name = normalize_text(node.name or "").lower()
    if name not in AMS_INLINE_MARKDOWN_TAGS:
        return False
    if name == "math":
        return not _has_ams_inline_skip_ancestor(node) and not is_display_formula_node(
            node
        )
    if _has_ams_inline_skip_ancestor(node):
        return False
    if is_display_formula_node(node):
        return False
    rendered = _render_ams_inline_text(node)
    if not rendered:
        return False
    source_text = normalize_text(node.get_text(" ", strip=True))
    return rendered != source_text


def _normalize_ams_inline_markup_nodes(container: Any) -> None:
    if not isinstance(container, Tag):
        return
    selected: list[Any] = []
    for node in list(container.find_all(AMS_INLINE_MARKDOWN_TAGS)):
        if not isinstance(node, Tag) or node.parent is None:
            continue
        if _is_descendant_of_any_ams_node(node, selected):
            continue
        if (
            node.name not in {"math", "inline-formula"}
            or node.find_parent(attrs={"data-paper-fetch-markdown": "1"}) is not None
        ):
            continue
        if not _should_normalize_ams_inline_node(node):
            continue
        selected.append(node)
    for node in selected:
        if not isinstance(node, Tag) or node.parent is None:
            continue
        rendered = _render_ams_inline_text(node)
        if not rendered:
            continue
        replacement = Tag(name="span", attrs={"data-paper-fetch-markdown": "1"})
        replacement.string = rendered
        node.replace_with(replacement)


def _remove_ams_popover_rendition(obj: Tag, source_url: str, target: str) -> None:
    url = urljoin(source_url, target)
    aliases = {url}
    # Some AMS popovers attach "/view" directly to the source filename.
    # Only the same figure's explicit download can establish that alias.
    for link in obj.select("li.download-figure a[download][href], a[download][href]"):
        filename = str(link["download"])
        direct = urljoin(source_url, link["href"])
        if filename and urlsplit(direct).path.rsplit("/", 1)[-1] == filename:
            aliases.update((direct, urljoin(source_url, "/view" + filename)))
    for viewer in obj.select(
        ".image-wrapper > [data-popover], pf-box.figure-popover, pf-box.table-popover"
    ):
        viewer.name = "div"
        for rendition in viewer.select("img"):
            src = rendition.get("data-image-src") or rendition.get("src")
            if src and urljoin(source_url, src) in aliases:
                rendition.decompose()
            elif src:
                rendition["src"] = urljoin(source_url, src)


def _normalize_ams_asset_nodes(container: Any, source_url: str) -> None:
    if not isinstance(container, Tag):
        return
    nodes: list[Tag] = []
    for selector in ("figure", ".tableWrap"):
        try:
            nodes.extend(
                node for node in container.select(selector) if isinstance(node, Tag)
            )
        except Exception:
            continue
    for node in nodes:
        full_size_href = _ams_gallery_href(node) or _ams_full_image_src(node)
        inline_image = _ams_inline_image(node)
        if (
            inline_image is None
            and "tableWrap" in node.get("class", ())
            and full_size_href
        ):
            # An image-only table can expose just its gallery rendition.
            inline_image = Tag(name="img", attrs={"src": full_size_href})
            anchor = node.select_one(".gallery-link")
            if anchor is not None:
                anchor.insert_before(inline_image)
            else:
                node.append(inline_image)
        if isinstance(inline_image, Tag):
            lazy_src = normalize_text(str(inline_image.get("data-image-src") or ""))
            if lazy_src:
                inline_image["data-src"] = lazy_src
            if full_size_href:
                inline_image["data-full-size"] = full_size_href
            if full_size_href or node.select_one("a[download][href]"):
                _remove_ams_popover_rendition(node, source_url, full_size_href)
        for image in node.find_all("img"):
            if not isinstance(image, Tag):
                continue
            lazy_src = normalize_text(str(image.get("data-image-src") or ""))
            if lazy_src:
                image["data-src"] = lazy_src


def _drop_ams_chrome(container: Any) -> None:
    if not isinstance(container, Tag):
        return
    for node in container.select(
        "figure .figure-text-wrapper > p.citation, figure .figure-text-wrapper li.download-figure, "
        ".image-wrapper > button[data-popover-anchor], .figure-image-wrapper .gallery-link, "
        ".tableWrap .gallery-link, .reference > .citationActions"
    ):
        node.decompose()


def take_ams_keywords(container: Tag, source_url: str) -> list[str]:
    terms = []
    for panel in container.select("#articleBody > .keywords"):
        panel["data-paper-fetch-section-kind"] = "front_matter"
        for term in panel.select(":scope > a[href]"):
            destination = urlsplit(urljoin(source_url, str(term["href"])))
            if (
                destination.netloc != urlsplit(source_url).netloc
                or destination.path != "/search"
                or not parse_qs(destination.query).get("q")
            ):
                continue
            terms.append(normalize_text(term.get_text()))
            separator = term.next_sibling
            if isinstance(separator, NavigableString) and separator.strip() in {
                ";",
                ",",
            }:
                separator.extract()
            term.decompose()
        label = panel.select_one(":scope > #keywordsLabel")
        if label is not None and label.get_text(strip=True) == "Keywords:":
            label.decompose()
    return terms


def _prepare_ams_dom(container: Any, source_url: str) -> None:
    for paragraph in container.select("div.p"):
        paragraph["role"] = "paragraph"
    for paragraph in container.select("p"):
        first = next(iter(paragraph.children), None)
        if isinstance(first, NavigableString):
            prefix = re.match(r"^([\u2003]+)", str(first))
            if prefix:
                raw = Tag(name="span", attrs={"data-paper-fetch-markdown": "1"})
                raw.string = "&emsp;" * len(prefix[1])
                first.replace_with(raw, str(first)[len(prefix[1]) :])
    # In appendix algorithms the publisher uses one <p> per physical line,
    # including the continuation of the same max-set condition.
    for paragraph in list(container.select("app p")):
        text = paragraph.get_text("", strip=True)
        label = paragraph.find(["b", "strong"], recursive=False)
        continuation = paragraph.find_next_sibling("p")
        if (
            label is None
            or label.get_text(strip=True) != "with"
            or "max{" not in text
            or "}" in text
        ):
            continue
        if continuation is None:
            continue
        tail = continuation.get_text("", strip=True)
        if not tail.startswith(("<", "≤")) or not tail.endswith("}"):
            continue
        factory = BeautifulSoup("", choose_parser())
        paragraph.append(factory.new_tag("br"))
        for child in list(continuation.contents):
            paragraph.append(child.extract())
        continuation.decompose()
    prepare_source_images(container, source_url)
    _normalize_nested_sup_sub(container)
    _normalize_ams_formula_dom(container)
    for formula in container.select(
        "inline-formula, .inline-formula, div.formula, .disp-formula"
    ):
        # The expanded AMS rendition lives inside the same image wrapper.
        for popover in formula.select(".image-wrapper > pf-box.generic-popover"):
            preview = popover.parent.find("img", recursive=False)
            original = popover.select_one("img[data-image-src]")
            if preview and original:
                preview["data-full-size"] = original["data-image-src"]
                popover.decompose()
        for image in formula.select("img"):
            urls = list(
                dict.fromkeys(
                    url
                    for candidate in _candidate_urls(image)
                    if urlsplit(url := urljoin(source_url, candidate)).scheme
                    in {"http", "https"}
                    and not (
                        urlsplit(url).path.startswith("/skin/")
                        and urlsplit(url).path.endswith(
                            ("/img/Blank.svg", "/img/Blank.png")
                        )
                    )
                )
            )
            if not urls:
                image.decompose()
                continue
            if len(urls) > 1:
                image["data-ams-formula-urls"] = " ".join(urls)


def _normalize_ams_dom(
    container: Any, *, source_sections: bool = False, source_url: str = ""
) -> None:
    _prepare_ams_dom(container, source_url)
    _finish_ams_dom(container, source_sections=source_sections, source_url=source_url)


def _finish_ams_dom(container: Tag, *, source_sections: bool, source_url: str) -> None:
    if not source_sections:
        _normalize_ams_figure_captions(container)
    _normalize_ams_table_captions(container)
    _normalize_ams_footnotes(container)
    _normalize_ams_inline_markup_nodes(container)
    _normalize_ams_asset_nodes(container, source_url)
    _drop_ams_chrome(container)


def _ams_gallery_href(node: Any) -> str:
    if not isinstance(node, Tag):
        return ""
    for anchor in node.select(
        "a.gallery-link[href], a[href][title='View in gallery' i], "
        "a[href][aria-label='View in gallery' i]"
    ):
        href = normalize_text(str(anchor.get("href") or ""))
        if href and not href.startswith("#"):
            return href
    return ""


def _formula_image(image: Tag) -> bool:
    return any(
        is_formula_container(n, noise_profile="ams") for n in (image, *image.parents)
    )


def _ams_full_image_src(node: Any) -> str:
    if not isinstance(node, Tag):
        return ""
    for image in node.find_all("img"):
        if _formula_image(image):
            continue
        candidate = normalize_text(str(image.get("data-image-src") or ""))
        if "/full-" in candidate.lower() or "/full/" in candidate.lower():
            return candidate
    return ""


def _ams_inline_image(node: Any) -> Any:
    if not isinstance(node, Tag):
        return None
    for image in node.find_all("img"):
        if not isinstance(image, Tag):
            continue
        if (
            _formula_image(image)
            or image.find_parent("pf-box") is not None
            or image.find_parent(attrs={"data-popover": True}) is not None
        ):
            continue
        return image
    return None


def refine_selected_container(
    node: Any,
    *,
    direct_child_tags,
    class_tokens,
    container_completeness_score,
    score_container,
) -> Any:
    del direct_child_tags, class_tokens, container_completeness_score, score_container
    root = node
    while root.parent is not None:
        root = root.parent
    return (
        root.select_one(".container-fulltext-display")
        or root.select_one("#contentRoot")
        or root.select_one("#articleBody")
        or node
    )

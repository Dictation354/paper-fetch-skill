"""Taylor & Francis dom."""

from __future__ import annotations

import json
import re
from copy import deepcopy
from typing import Any
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, NavigableString, Tag

from ..extraction.html.parsing import choose_parser
from ..extraction.html.shared import ContainerScoreKey
from ..extraction.markdown_render.formulas import (
    html_formula_latex_from_node,
)
from ..extraction.markdown_render.sections import (
    _render_html_list,
)
from ..markdown.math import render_inline_latex_markdown
from ..provider_catalog import host_matches_domain
from ..utils import normalize_text
from ._tandf_page import _hydrate_tandf_figure_originals
from ._tandf_tables import _hydrate_tandf_embedded_tables, _tandf_document_root
from .atypon_browser_workflow.formulas import (
    _structured_latex_from_math_node,
)

TANDF_DOM_CHROME_SELECTORS = (
    "aside.article-metrics",
    ".modal-content-body > h3.download-citation",
    "[data-module-name='relatedArticles']",
    "script",
    "style",
    "#mathJaxToggle",
    "#embedded-pdf-target",
    ".pb-dropzone .widget.scholix-links",
    ".figureView .show-full-size",
    ".figureView .long-desc button.show-more",
    ".tableView .tableDownloadOption",
    ".supplemental-material-container .figshare_widget.share_widget:empty",
    ".needAccess",
)


def _decompose_matching(container: Any) -> None:
    if not isinstance(container, Tag):
        return
    for selector in TANDF_DOM_CHROME_SELECTORS:
        for node in list(container.select(selector)):
            node.decompose()


def prepare_source_images(container: Any, source_url: str) -> None:
    """Recover explicit formula image sources before rendering/asset discovery."""
    if not isinstance(container, Tag):
        return
    for image in list(container.select("img[data-formula-source]")):
        wrapper = image.find_parent(
            class_=lambda value: value in {"NLM_disp-formula", "NLM_disp-formula-image"}
        )
        if wrapper is None:
            continue
        try:
            data = json.loads(str(image["data-formula-source"]))
        except (TypeError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        raw = str(data.get("src") or "") if data.get("type") == "image" else ""
        url = urljoin(source_url, raw) if raw else ""
        parsed = urlparse(url)
        valid = bool(raw) and (
            (
                parsed.scheme in {"http", "https"}
                and host_matches_domain(parsed.hostname or "", "tandfonline.com")
            )
            or (not source_url and raw.startswith("/cms/asset/"))
        )
        if valid:
            image["src"] = url
            image["class"] = [*image.get("class", []), "inline-equation"]
            del image["data-formula-source"]
        elif image.get("src") == "//:0":
            wrapper["data-tandf-formula-placeholder"] = "true"
            image.decompose()
    # Keep actual TeX data through this provider's script/chrome cleanup.
    for wrapper in container.select(".NLM_disp-formula"):
        for script in list(wrapper.select('script[type^="math/tex"]')):
            latex = html_formula_latex_from_node(script)
            if latex:
                source = BeautifulSoup("<tex-math></tex-math>", choose_parser()).find(
                    "tex-math"
                )
                source.string = latex
                script.replace_with(source)


def _prefer_mathml_over_formula_placeholders(container: Any) -> None:
    """Assign each adjacent image/MathJax pair one formula representation."""

    if not isinstance(container, Tag):
        return

    for image_fallback in list(container.select(".NLM_disp-formula-image")):
        sibling = image_fallback.next_sibling
        while isinstance(sibling, NavigableString) and not str(sibling).strip():
            sibling = sibling.next_sibling
        sibling_classes = (
            set(sibling.get("class") or ()) if isinstance(sibling, Tag) else set()
        )
        if isinstance(sibling, Tag) and "NLM_disp-formula" in sibling_classes:
            latex = _structured_latex_from_math_node(
                sibling, display_mode="disp-formula" in sibling_classes
            )
            if not latex:
                image = image_fallback.find("img", src=True)
                # CHTML glyph order is a display implementation, not source
                # MathML/TeX. Use the paired publisher bitmap when available.
                label = sibling.select_one(".disp_formula_label_div")
                if label is not None:
                    label.extract()
                if image is not None and image.get("src") != "//:0":
                    image["data-paper-fetch-formula-source"] = (
                        "structured"
                        if any(
                            n.get_text(strip=True)
                            for n in sibling.select("math, tex-math")
                        )
                        else "unknown_image"
                    )
                    image.extract()
                else:
                    image = BeautifulSoup("<math></math>", choose_parser()).math
                sibling.clear()
                if label is not None:
                    sibling.append(label)
                sibling.append(image)
            else:
                for rendered in list(sibling.select("mjx-container")):
                    if rendered.find("math") is None:
                        rendered.decompose()
                if (
                    "disp-formula" not in sibling_classes
                    and sibling.find("math") is None
                ):
                    sibling.clear()
                    sibling.append(render_inline_latex_markdown(latex))
                    sibling["data-paper-fetch-markdown"] = "1"
                    sibling.attrs.pop("data-tandf-formula-placeholder", None)
            image_fallback.decompose()

    for math_container in container.select(
        ".NLM_disp-formula, .NLM_disp-formula-image"
    ):
        if (
            (
                math_container.find("mjx-container") is not None
                or math_container.get("data-tandf-formula-placeholder")
            )
            and not _structured_latex_from_math_node(math_container, display_mode=False)
            and math_container.find("img", src=True) is None
        ):
            # A visual MathJax tree alone is not recoverable formula source.
            for rendered in list(math_container.select("mjx-container")):
                rendered.decompose()
            if math_container.find("math") is None:
                math_container.append(
                    BeautifulSoup("<math></math>", choose_parser()).math
                )
        # This marker describes the input image, not the rendered formula.
        # Consume it before shared normalization replaces MathML with Markdown.
        math_container.attrs.pop("data-tandf-formula-placeholder", None)
        if math_container.find("math") is None:
            continue
        for placeholder in list(math_container.select('img[src="//:0"]')):
            placeholder.decompose()


def _normalize_tandf_formula_containers(container: Any) -> None:
    """Retain source equation labels and display alignment tables as blocks."""

    if not isinstance(container, Tag):
        return
    for wrapper in container.select(".NLM_disp-formula.disp-formula"):
        label = wrapper.select_one(".disp_formula_label_div")
        if isinstance(label, Tag):
            number = re.fullmatch(r"\((\d+[A-Za-z]?)\)", normalize_text(label.text))
            if number:
                wrapper["data-equation-label"] = f"Equation {number.group(1)}."
    for wrapper in container.select(".NLM_disp-formula"):
        if wrapper.find("mtable") is not None:
            classes = list(wrapper.get("class") or ())
            if "disp-formula" not in classes:
                wrapper["class"] = [c for c in classes if c != "inline-formula"] + [
                    "disp-formula"
                ]


def _normalize_tandf_figure_containers(container: Any) -> None:
    if not isinstance(container, Tag):
        return
    for node in container.select(".figureView"):
        node.name = "figure"
        caption = node.select_one(".short-legend")
        if isinstance(caption, Tag):
            caption.name = "figcaption"
        if description := node.select_one(".long-desc .long-desc-content"):
            description.name = "figcaption"
        if target := node.select_one(
            ':scope > a[data-popup-event-type="fig"][data-id]:has(img)'
        ):
            node["data-id"] = target["data-id"]


def _normalize_tandf_reference_controls(container: Any, source_url: str = "") -> None:
    """Keep visible citation/figure labels and drop screen-reader UI prefixes."""

    for node in list(
        container.select(
            ".ref-lnk .off-screen, "
            "a[data-label='reference'] .off-screen, "
            "a[data-label='footnote'] .off-screen"
        )
    ):
        node.decompose()
    for node in list(container.select("a[data-label='footnote']")):
        label = normalize_text(node.get_text(" ", strip=True))
        if not label:
            node.decompose()
    targets = {}
    for thumbnail in container.select(".figureView a.thumbnail[data-id]"):
        if image := thumbnail.find("img", id=True):
            targets[("fig", thumbnail["data-id"])] = image["id"]
    for viewer in container.select(
        ".tableDownloadOption[id] [data-popup-event-type=table][data-id]"
    ):
        targets[("table", viewer["data-id"])] = viewer.find_parent(
            class_="tableDownloadOption"
        )["id"]
    for node in container.select("button.ref.show-table-fig-ref"):
        target = targets.get((node.get("data-popup-event-type"), node.get("data-id")))
        if target:
            node.name = "a"
            node["href"] = urljoin(source_url, "#" + target)
        else:
            node.unwrap()


def _drop_tandf_formula_previews(container: Tag) -> None:
    def source_image(wrapper):
        image = wrapper.find("img")
        return (image.get("data-formula-source") or image.get("src")) if image else None

    def same_source(left, right):
        # Original locators differ between primary body and popup presentations.
        left, right = deepcopy(left), deepcopy(right)
        left.attrs.pop("data-paper-fetch-source", None)
        right.attrs.pop("data-paper-fetch-source", None)
        return left == right

    displayed: dict[str, list[Tag]] = {}
    for image in container.select(".NLM_disp-formula-image"):
        if not image.find_parent(class_="hidden"):
            key = source_image(image)
            if key and key != "//:0":
                displayed.setdefault(key, []).append(image)
    for reference in container.select('a[data-label="equation"][data-rid]'):
        wrapper = reference.find_parent(class_="ref-lnk")
        preview = wrapper.find_next_sibling() if isinstance(wrapper, Tag) else None
        if not (
            isinstance(preview, Tag)
            and preview.get("id") == reference["data-rid"]
            and "hidden" in (preview.get("class") or [])
        ):
            continue
        for copy_image in preview.select(":scope > .NLM_disp-formula-image"):
            copy_math = copy_image.find_next_sibling()
            for original_image in displayed.get(source_image(copy_image), []):
                original_math = original_image.find_next_sibling()
                if (
                    copy_math
                    and original_math
                    and "NLM_disp-formula" in (copy_math.get("class") or [])
                    and same_source(copy_image, original_image)
                    and same_source(copy_math, original_math)
                ):
                    copy_image.decompose()
                    copy_math.decompose()
                    break


def _normalize_tandf_subitem_headings(container: Tag) -> None:
    for table in list(container.select("table.listgroup")):
        rows = table.find_all("tr")
        if len(rows) != 1:
            continue
        cells = rows[0].find_all("td", recursive=False)
        if (
            len(cells) != 2
            or cells[0].find(True)
            or not re.fullmatch(r"[a-z]\)", normalize_text(cells[0].text))
        ):
            continue
        heading = cells[1].find(["b", "strong"])
        if heading is None:
            continue
        # A formatted title may be wrapped in a paragraph. Anything else in
        # the cell, including an image with no text, belongs to the list item.
        if any(
            child is not heading
            and heading not in child.parents
            and not (
                isinstance(child, Tag)
                and child.name == "p"
                and child in heading.parents
            )
            and (isinstance(child, Tag) or str(child).strip())
            for child in cells[1].descendants
        ):
            continue
        paragraph = BeautifulSoup("<p><b></b></p>", choose_parser()).p
        paragraph.b.append(normalize_text(cells[0].text) + " ")
        for child in list(heading.contents):
            paragraph.b.append(child.extract())
        rows[0].replace_with(paragraph)
        table.name = "div"
    for paragraph in container.find_all("p"):
        bolds = paragraph.find_all(["b", "strong"], recursive=False)
        if len(bolds) == 2 and re.fullmatch(r"[a-z]\)", normalize_text(bolds[0].text)):
            if normalize_text(paragraph.text) == " ".join(
                normalize_text(b.text) for b in bolds
            ):
                bolds[0].append(" ")
                for child in list(bolds[1].contents):
                    bolds[0].append(child.extract())
                bolds[1].decompose()


def tandf_before_block_normalization(container: Any) -> None:
    prepare_source_images(container, "")
    _drop_tandf_formula_previews(container)
    for box in container.select(".supplement-box"):
        link = box.select_one(":scope > a[href]")
        heading = box.select_one(":scope > h3, :scope > h4")
        if (
            link
            and heading
            and urlparse(str(link["href"])).path == "/action/downloadSupplement"
        ):
            # The direct bold title repeats the same file's heading in this widget.
            label = heading.get_text(" ", strip=True)
            if duplicate := box.select_one(":scope > b"):
                if duplicate.get_text(" ", strip=True) == label:
                    duplicate.decompose()
            link.clear()
            for child in list(heading.contents):
                link.append(child.extract())
            heading.replace_with(link.extract())
    _normalize_tandf_subitem_headings(container)
    for table in list(container.select("table.listgroup")):
        factory = BeautifulSoup("", choose_parser())
        rows = [
            row for row in table.find_all("tr") if row.find_parent("table") is table
        ]
        items = []
        for row in rows:
            cells = row.find_all(["td", "th"], recursive=False)
            if len(cells) < 2 or cells[0].find(True):
                row.name = "div"
                for cell in cells:
                    cell.name = "div"
                continue
            items.append((row, cells, cells[0].get_text(strip=True)))
        ordered = bool(items) and all(
            re.fullmatch(r"\(?\d+[.)]?", label) for _, _, label in items
        )
        table.name = "ol" if ordered else "ul"
        for row, cells, label in items:
            row.name = "li"
            if ordered:
                match = re.search(r"\d+", label)
                assert match is not None
                row["value"] = match[0]
            elif label not in {"•", "–", "-", "▪", ""}:
                row["data-list-item-label"] = label
            cells[0].decompose()
            for cell in cells[1:]:
                cell.unwrap()
        if table.find_parent(class_="hlFld-Abstract") is not None:
            block = factory.new_tag("p", attrs={"data-paper-fetch-markdown": "1"})
            block.string = "\n".join(_render_html_list(table, level=2, retained=True))
            table.replace_with(block)
    _normalize_tandf_reference_controls(container)
    _decompose_matching(container)
    _normalize_tandf_formula_containers(container)
    _prefer_mathml_over_formula_placeholders(container)
    _normalize_tandf_figure_containers(container)


def tandf_asset_body_container(container: Any) -> None:
    prepare_source_images(container, "")
    _decompose_matching(container)
    _prefer_mathml_over_formula_placeholders(container)
    _normalize_tandf_figure_containers(container)


def refine_selected_container(node: Tag, _score_key: ContainerScoreKey) -> Tag:
    """Keep T&F extraction inside the full-text fragment, not page-level chrome."""

    root = _tandf_document_root(node)
    if "hlFld-Fulltext" in set(node.get("class") or ()):
        selected = node
    else:
        candidate = node.select_one(".hlFld-Fulltext")
        selected = candidate if isinstance(candidate, Tag) else node
    _hydrate_tandf_embedded_tables(selected, root)
    _hydrate_tandf_figure_originals(selected, root)
    return selected

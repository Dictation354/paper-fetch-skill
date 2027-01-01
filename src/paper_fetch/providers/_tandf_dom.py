"""Taylor & Francis dom."""

from __future__ import annotations

import json
import re
from copy import deepcopy
from typing import Any
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, NavigableString, Tag

from ..extraction.html.parsing import choose_parser
from ..extraction.markdown_render.formulas import (
    html_formula_latex_from_node,
)
from ..provider_catalog import host_matches_domain
from ..utils import normalize_text
from ._tandf_tables import _table_viewer_link

TANDF_DOM_CHROME_SELECTORS = (
    "aside.article-metrics",
    ".modal-content-body > h3.download-citation",
    "[data-module-name='relatedArticles']",
    "script",
    "style",
    # Older recorded pages have the logo and help popup but no input element.
    "article > div#mathJaxToggle:has(> label[for=mathJaxToggle]):has(> span.mathJaxLogo)"
    ":is(:has(input#mathJaxToggleCheck[type=checkbox]),"
    ":has(img[alt='MathJax Logo']):has(.auPopUp[data-tooltip]))"
    " > :is(label[for=mathJaxToggle], span.mathJaxLogo)",
    "#embedded-pdf-target",
    ".pb-dropzone .widget.scholix-links",
    ".figureView .show-full-size",
    ".figureView .long-desc button.show-more",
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


def _source_formula(node: Tag) -> bool:
    # Retain structured sources for the sole shared reader. MathJax CHTML
    # display glyphs are not a substitute for the publisher's expression.
    return any(source.get_text(strip=True) for source in node.select("math, tex-math"))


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
            if not _source_formula(sibling):
                image = image_fallback.find("img", src=True)
                # CHTML glyph order is a display implementation, not source
                # MathML/TeX. Use the paired publisher bitmap when available.
                label = sibling.select_one(".disp_formula_label_div")
                if label is not None:
                    label.extract()
                if image is not None and image.get("src") != "//:0":
                    image["data-paper-fetch-formula-source"] = "unknown_image"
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
            image_fallback.decompose()

    for math_container in container.select(
        ".NLM_disp-formula, .NLM_disp-formula-image"
    ):
        if (
            (
                math_container.find("mjx-container") is not None
                or math_container.get("data-tandf-formula-placeholder")
            )
            and not _source_formula(math_container)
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
        if isinstance(label, Tag) and "equation-label" not in label.get("class", ()):
            label["class"] = [*label.get("class", ()), "equation-label"]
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
            image = target.find("img")
            if preview := image.get("src"):
                image["data-paper-fetch-preview-url"] = preview
                parsed = urlparse(preview)
                trusted = parsed.path.startswith("/cms/asset/") and (
                    not parsed.netloc
                    or host_matches_domain(parsed.hostname, "tandfonline.com")
                )
                if trusted:
                    image["data-paper-fetch-preview-accepted"] = "true"
                if full := image.get("data-full-size"):
                    image["data-paper-fetch-full-size-url"] = full
                elif trusted:
                    image["data-paper-fetch-preview-only"] = "1"
            node["data-paper-fetch-reference-targets"] = " ".join(
                str(value)
                for value in (node.get("id"), target["data-id"], image.get("id"))
                if value
            )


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
    for controls in container.select(".tableView .tableDownloadOption[id]"):
        if viewer := _table_viewer_link(controls):
            targets[("table", viewer["data-id"])] = controls["id"]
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
        for copy in (left, right):
            for node in [copy, *copy.find_all(True)]:
                node.attrs.pop("data-paper-fetch-source", None)
                node.attrs.pop("data-paper-fetch-path", None)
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


def tandf_before_block_normalization(container: Tag, source_url: str = "") -> None:
    prepare_source_images(container, source_url)
    invisible_pair = re.compile(r"(?<= )\u2063\u2063(?=[A-Za-z])")
    for space in container.find_all(string=invisible_pair):
        if space.find_parent("p") and not space.find_parent(
            ["math", "tex-math", "pre", "code"]
        ):
            space.replace_with(invisible_pair.sub("", str(space)))
    _drop_tandf_formula_previews(container)
    for table in list(container.select("table.listgroup")):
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
        for tbody in table.find_all("tbody", recursive=False):
            tbody.unwrap()
        table.name = "ol" if ordered else "ul"
        for row, cells, _ in items:
            row.name = "li"
            marker = cells[0]
            marker.name = "dt"
            row.insert_before(marker.extract())
            for cell in cells[1:]:
                cell.unwrap()
    _decompose_matching(container)
    _normalize_tandf_formula_containers(container)
    _prefer_mathml_over_formula_placeholders(container)
    _normalize_tandf_figure_containers(container)

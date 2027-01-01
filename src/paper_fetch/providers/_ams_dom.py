"""AMS HTML extraction callbacks."""

from __future__ import annotations

from collections import defaultdict
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import NavigableString, Tag

from ..extraction.html.formula_rules import (
    FORMULA_IMAGE_ATTRS,
    MATHML_SCRIPT_TYPES,
    _candidate_urls,
    is_formula_container,
)
from ..extraction.html.shared import ContainerScoreKey
from ..extraction.markdown_render.sections import prepend_generated_heading
from ..image_tools import source_image_format_from_payload
from ..utils import normalize_text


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


def ams_formula_frame(owner: Tag) -> tuple[Tag, str] | None:
    """A processed AMS equation can have either an inline or a display frame."""
    if not owner.get("id") or owner.find(["math", "img"]):
        return None
    frames = owner.select(
        ":scope > .MathJax_CHTML[id], :scope > .MJXc-display > .MathJax_CHTML[id]"
    )
    if len(frames) == 1:
        expressions = frames[0].select(":scope > .mjx-math[id]")
        if len(expressions) == 1:
            return frames[0], str(expressions[0]["id"])
    return None


def _normalize_ams_formula_dom(container: Tag) -> int:
    """MathJax stores the actual expression in a math/mml script. Suppress
    only its paired display copies, never adjacent unrelated expressions."""
    fallback_count = 0
    for formula in container.select(
        "inline-formula, .inline-formula, div.formula, .disp-formula"
    ):
        if formula.name == "div" and "formula" in formula.get("class", ()):
            formula["class"] = [*formula["class"], "display-formula"]
        scripts = [
            node
            for node in formula.select("script[type]")
            if str(node["type"]).lower() in MATHML_SCRIPT_TYPES
            and node.string
            and node.string.strip()
        ]
        if len(scripts) == 1:
            for display in formula.select(
                ":scope > .MathJax_Preview, :scope > .MathJax_CHTML, :scope > .MathJax_SVG, :scope > .MathJax, :scope > .mjx-chtml, :scope > mjx-container"
            ):
                display.decompose()
        elif not scripts and ams_formula_frame(formula):
            # Older snapshots may retain only the flattened MathJax display.
            fallback_count += 1
    return fallback_count


def _normalize_ams_footnotes(container: Any) -> None:
    if not isinstance(container, Tag):
        return
    for group in list(container.select(".footnoteGroup")):
        if not isinstance(group, Tag):
            continue
        if not group.select_one(":scope > h2") and group.select_one(".footnote"):
            prepend_generated_heading(group, group, "Footnotes")
        for note in group.select(".footnote"):
            label = note.select_one(":scope > .label, :scope > label")
            if label is not None:
                label.name = "sup"
                paragraph = label.find_next_sibling()
                if paragraph is not None and paragraph.name == "p":
                    paragraph.insert(0, " ")
                    paragraph.insert(0, label.extract())


def _remove_ams_popover_rendition(
    obj: Tag, source_url: str, targets: list[str]
) -> None:
    aliases = {urljoin(source_url, target) for target in targets if target}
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


AMS_SOURCE_FIGURE_FORMATS = {"eps", "tiff"}
_PANEL_IMAGES = ":scope > .figure-body > .figure-image-wrapper > .image-wrapper > img"


def _blank_skin_image(url: str) -> bool:
    path = urlsplit(url).path
    return path.startswith("/skin/") and path.endswith(
        ("/img/Blank.svg", "/img/Blank.png")
    )


def ams_placeholder(image: Tag) -> bool:
    return not image.get("data-image-src") and _blank_skin_image(
        str(image.get("src") or "")
    )


def remove_ams_license_icon(page: Tag, scope: Tag, source_url: str) -> None:
    if not page.select_one(
        '.accessIcon .license-link a[rel~=license][href="https://creativecommons.org/licenses/by/4.0/"]'
    ):
        return
    expected = urljoin(source_url, "full-creativecommons.gif")
    for icon in scope.select(
        '.contributor-note contributor-notes > div > p > img[alt=""][src]:not([title],[srcset],[data-src])'
    ):
        if urljoin(source_url, str(icon["src"])) == expected:
            icon.decompose()


def recover_ams_gallery(page: Tag, body: Tag, source_url: str) -> None:
    """An archived DOM can lose lazy image attributes but retain its figure gallery."""
    slots = [
        img
        for img in body.select("figure .image-wrapper > img.lazy-load")
        if ams_placeholder(img)
        and not img.find_parent(["pf-box", "button"])
        and not img.find_parent(class_="popover-body")
    ]
    if not slots:
        return
    originals: dict[tuple[str, str], set[str]] = defaultdict(set)
    groups: dict[tuple[str, str], set[tuple[str, ...]]] = defaultdict(set)
    slides: dict[tuple[str, tuple[str, ...]], set[tuple[str, ...]]] = defaultdict(set)
    previews: dict[str, set[str]] = defaultdict(set)
    for panel in page.select('.content-figures-figure[id$="-thumb"]'):
        label = panel.find("figcaption")
        if label:
            key = str(panel["id"]).removesuffix("-thumb"), label.get_text(strip=True)
            for link in panel.select("figure a.gallery-link[href]"):
                originals[key].add(urljoin(source_url, str(link["href"])))
            thumbs = panel.select("figure .figure-link > img[data-image-src]")
            if len(thumbs) > 1:
                groups[key].add(
                    tuple(urljoin(source_url, str(n["data-image-src"])) for n in thumbs)
                )
    for gallery in page.select(".gallery-overlay"):
        full = gallery.select(
            ".full-slider-splide .figure .actions a.ico-image-file[href]"
        )
        thumbs = gallery.select(".thumb-slider-splide .splide__slide > img[src]")
        if len(full) != len(thumbs):
            continue
        figures: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for link, image in zip(full, thumbs, strict=True):
            target = urljoin(source_url, str(link["href"]))
            preview = urljoin(source_url, str(image["src"]))
            if (
                "/inline-" in urlsplit(preview).path
                and preview.replace("/inline-", "/full-") == target
            ):
                previews[target].add(preview)
                if label := link.find_parent(class_="figure").find("b"):
                    figures[label.get_text(strip=True)].append((preview, target))
        for name, images in figures.items():
            if len(images) > 1:
                small, large = zip(*images, strict=True)
                slides[name, small].add(large)
    for img in slots:
        figure = img.find_parent("figure")
        owner = figure.find_parent(class_="figure")
        if not owner or not owner.get("id") or not (label := figure.find("figcaption")):
            continue
        key = str(owner["id"]), label.get_text(strip=True)
        candidates = originals[key]
        panels = figure.select(_PANEL_IMAGES)
        if len(panels) > 1:
            # The gallery button names only the final panel. The ordered
            # thumbnails identify individual panels in the two sliders.
            if len(groups[key]) != 1:
                continue
            (thumbs,) = groups[key]
            matches = slides[key[1], thumbs]
            if len(thumbs) != len(panels) or len(matches) != 1:
                continue
            (targets,) = matches
            candidates = {
                target
                for node, target in zip(panels, targets, strict=True)
                if node is img and targets[-1] in candidates
            }
        if len(candidates) == 1:
            (target,) = candidates
            img["data-full-size"] = target
            if len(previews[target]) == 1:
                img["data-image-src"] = next(iter(previews[target]))


def _bind_figure_download(figure: Tag, image: Tag, source_url: str) -> None:
    for anchor in figure.select("li.download-figure a[href], a[download][href]"):
        href = str(anchor["href"])
        if href == "#" or "export-figure-ppt" in anchor.get("class", []):
            continue
        filename = str(anchor.get("download") or "")
        source_format = next(
            (
                fmt
                for value in (href, filename)
                if (fmt := source_image_format_from_payload(b"", source_url=value))
                in AMS_SOURCE_FIGURE_FORMATS
            ),
            None,
        )
        if not source_format:
            continue
        target = urljoin(source_url, href)
        if figure.has_attr("data-paper-fetch-panel-group"):
            # A repeated TIFF button can point to the first panel twice.
            full = urlsplit(str(image.get("data-paper-fetch-full-size-url") or ""))
            direct = urlsplit(target)
            if (
                direct.path.rsplit("/", 1)[-1] != filename
                or full[:2] != direct[:2]
                or "/full-" not in full.path
                or full.path.replace("/full-", "/", 1).rsplit(".", 1)[0]
                != direct.path.rsplit(".", 1)[0]
            ):
                continue
        image["data-paper-fetch-download-url"] = target
        image["data-paper-fetch-source-asset-format"] = source_format
        if filename:
            image["data-paper-fetch-source-filename"] = filename
        return


def _bind_image(node: Tag, image: Tag, full: str, source_url: str) -> None:
    panel = node.has_attr("data-paper-fetch-panel-group")
    preview = (
        ""
        if ams_placeholder(image)
        else normalize_text(str(image.get("data-image-src") or image.get("src") or ""))
    )
    if preview:
        image["data-paper-fetch-preview-url"] = urljoin(source_url, preview)
    if full:
        image["data-full-size"] = full
        image["data-paper-fetch-full-size-url"] = urljoin(source_url, full)
    if full or preview:
        image["data-paper-fetch-inline-src"] = urljoin(source_url, full or preview)
    elif panel and ams_placeholder(image):
        image.attrs.pop("src", None)
        image["data-paper-fetch-source-placeholder"] = "true"
    if node.name == "figure":
        owner = node.find_parent(class_="figure")
        if native := node.get("id") or (owner and owner.get("id")):
            if not panel:
                image["data-paper-fetch-dom-id"] = native
            node["data-paper-fetch-reference-targets"] = native
        _bind_figure_download(node, image, source_url)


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
        # Legacy sanitization drops data-image-src on the expanded copy.
        for placeholder in node.select("pf-box img, .popover-body img"):
            if ams_placeholder(placeholder):
                placeholder.decompose()
        panels = node.select(_PANEL_IMAGES)
        targets: list[str] = []
        if node.name == "figure" and len(panels) > 1:
            # Each wrapper owns its own preview and expanded copy. The last
            # gallery link belongs to just one panel, not the entire group.
            node["data-paper-fetch-panel-group"] = "true"
            for image in panels:
                preview = str(image.get("data-image-src") or image.get("src") or "")
                full = _ams_full_image_src(image.parent)
                if not ams_placeholder(image) and full != preview.replace(
                    "/inline-", "/full-", 1
                ):
                    full = ""
                _bind_image(node, image, full, source_url)
                if full:
                    targets.append(full)
        else:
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
            if inline_image is not None:
                _bind_image(node, inline_image, full_size_href, source_url)
                if full_size_href:
                    targets.append(full_size_href)
        if targets or node.select_one("a[download][href]"):
            _remove_ams_popover_rendition(node, source_url, targets)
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


def _normalize_ams_dom(container: Tag, *, source_url: str = "") -> int:
    # Algorithm nesting is encoded by leading em spaces in appendix paragraphs.
    for paragraph in container.select("app p"):
        first = next(paragraph.children, None)
        if isinstance(first, NavigableString) and first.startswith("\u2003"):
            paragraph["data-paper-fetch-indent"] = "true"
    for marker in container.select("ol.label-provided > li > span.mr-1:first-child"):
        item = marker.parent
        marker.name = "dt"
        item.insert_before(marker.extract())
    for paragraph in container.select("div.p"):
        paragraph["role"] = "paragraph"
    for node in container.select("table.def-list:has(.def-item)"):
        # AMS uses a two-column layout for labelled What, When and Where fields.
        if node.find_parent(class_="box"):
            node.name = "div"
            for row in node.select(".def-item"):
                row.name = "div"
                for cell in row.select(":scope > td"):
                    cell.name = "div"
    prepare_source_images(container, source_url)
    _normalize_nested_sup_sub(container)
    fallback_count = _normalize_ams_formula_dom(container)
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
                    and not _blank_skin_image(url)
                )
            )
            if not urls:
                image.decompose()
                continue
            image["src"] = urls[0]
            if len(urls) > 1:
                image["data-paper-fetch-formula-urls"] = " ".join(urls)
                image["data-paper-fetch-full-size-url"] = urls[0]
                image["data-paper-fetch-preview-url"] = urls[-1]
                image["data-paper-fetch-preview-accepted"] = "true"

    _normalize_ams_footnotes(container)
    _normalize_ams_asset_nodes(container, source_url)
    _drop_ams_chrome(container)
    return fallback_count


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
        candidate = normalize_text(
            str(image.get("data-full-size") or image.get("data-image-src") or "")
        )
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


def refine_selected_container(node: Tag, _score_key: ContainerScoreKey) -> Tag:
    root = node
    while root.parent is not None:
        root = root.parent
    return (
        root.select_one(".container-fulltext-display")
        or root.select_one("#contentRoot")
        or root.select_one("#articleBody")
        or node
    )

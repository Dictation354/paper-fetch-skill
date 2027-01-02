"""arXiv LaTeXML object and embedded-vector representation boundaries."""

from __future__ import annotations

import base64
import copy
import hashlib
import re
import zlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree.ElementTree import Element

from bs4 import BeautifulSoup, Tag

from ..artifacts import ArtifactStore
from ..arxiv_id import arxiv_id_from_url, canonical_arxiv_doi, canonical_arxiv_html_url
from ..asset_budget import AssetBudget, AssetBudgetExceeded
from ..extraction.html.assets import FIGURE_KIND
from ..extraction.html.shared import source_selector
from ..extraction.rich_text import read_blocks, read_inline, source_ref
from ..extraction.source_ledger import current_sources
from ..extraction.source_objects import mark_component, read_table_fields
from ..models.objects import ObjectOrigin
from ..models.segments import Segment
from ..publisher_identity import doi_matches_expected
from ..redaction import redact_url_parameters
from ..utils import normalize_text, sanitize_filename
from ..xml_security import XmlParseFailure, parse_xml
from ._arxiv_parsing import ARXIV_HTML_PARSER

INLINE_SVG_PREFIX = "data:image/svg+xml;base64,"


def verified_bitmap(data: bytes, max_pixels: int) -> bool:
    """Validate the non-interlaced 8-bit RGBA PNGs used by LaTeXML."""
    if (
        not data.startswith(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR")
        or data[24:29] != b"\x08\x06\0\0\0"
    ):
        return False
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    if not 0 < width * height <= max_pixels:
        return False
    encoded = bytearray()
    pos = 8
    while pos + 12 <= len(data):
        size = int.from_bytes(data[pos : pos + 4], "big")
        chunk = data[pos + 4 : pos + 8 + size]
        pos += size + 12
        if pos > len(data) or zlib.crc32(chunk) != int.from_bytes(
            data[pos - 4 : pos], "big"
        ):
            return False
        if chunk.startswith(b"IDAT"):
            encoded.extend(chunk[4:])
        if chunk == b"IEND":
            break
    else:
        return False
    # The publisher also serves complete PNGs with a literal ".png" after IEND.
    # Preserve the response byte-for-byte and reject any other trailing data.
    if data[pos:] not in (b"", b".png"):
        return False
    stride = width * 4 + 1
    decoder = zlib.decompressobj()
    try:
        pixels = decoder.decompress(encoded, stride * height + 1)
    except zlib.error:
        return False
    return (
        decoder.eof
        and not decoder.unused_data
        and len(pixels) == stride * height
        and max(pixels[::stride]) <= 4
    )


def _clipped_bitmap(svg: Element) -> str | None:
    """Require a single LaTeXML image wholly to the right of the unit canvas."""
    if (
        svg.get("width") != "1"
        or svg.get("height") != "1"
        or svg.get("viewBox") != "0 0 1 1"
        or "transform" in svg.attrib
        or not svg.get("id")
        or any(text.strip() for text in svg.itertext())
    ):
        return None
    # The entire drawing must be one unbranched chain of layout wrappers.
    chain = list(svg.iter())
    if [
        element.tag.rsplit("}", 1)[-1] for element in chain
    ] != "svg g foreignObject span span div span img".split() or any(
        len(element) > 1 for element in chain
    ):
        return None
    _, group, foreign, _, _, _, inner, image = chain
    if (
        not image.get("id")
        or image.tag != "{http://www.w3.org/1999/xhtml}img"
        or "ltx_transformed_inner" not in inner.get("class", "").split()
        or "ltx_graphics" not in image.get("class", "").split()
    ):
        return None
    shift = re.fullmatch(
        r"translate\(0,1\) matrix\(1 0 0 -1 0 0\) matrix\(1\.0 0\.0 0\.0 1\.0 (\d+\.\d+) -?\d+\.\d+\)",
        group.get("transform", ""),
    )
    offset = re.fullmatch(
        r"transform:translate\((-?\d+\.\d+)pt,-?\d+\.\d+pt\) scale\(0\.5,0\.5\)\s*;",
        inner.get("style", ""),
    )
    if (
        not shift
        or not offset
        or "x" in foreign.attrib
        or foreign.get("transform") != f"matrix(1 0 0 -1 0 {foreign.get('height')})"
        or float(shift[1]) + min(0, float(offset[1]) * 96 / 72) <= 1
    ):
        return None
    return image.get("src")


def _standalone_svg(
    node: Tag, source_url: str, bitmap=None
) -> tuple[bytes, str | None]:
    svg = copy.deepcopy(node)
    # XHTML loses its page base when saved. Only inline an identified bitmap
    # inside the exact version's directory, without changing the SVG layout.
    embeds = svg.select("foreignobject img[src]")
    external = False
    original_png = None
    version = arxiv_id_from_url(source_url) if embeds else ""
    official = bool(version and source_url == canonical_arxiv_html_url(version))
    for image in embeds:
        address = str(image["src"])
        if not address or address.startswith(("data:image/", "#")):
            continue
        if official and bitmap and re.search(r"v[1-9]\d*$", version):
            path = (
                address.removeprefix(source_url + "/")
                if address.startswith(source_url + "/")
                else address.removeprefix(version + "/")
            )
            if (
                address in {version + "/" + path, source_url + "/" + path}
                and re.fullmatch(r"(?:[\w-]+/)*[\w.-]+\.png", path, re.ASCII)
                and (data := bitmap(source_url + "/" + path))
            ):
                image["src"] = "data:image/png;base64," + base64.b64encode(data).decode(
                    "ascii"
                )
                # An image translated outside a unit canvas remains clipped.
                if (
                    svg.get("width") == svg.get("height") == "1"
                    and svg.get("viewbox") == "0 0 1 1"
                ):
                    original_png = source_url + "/" + path
                continue
        external = True
        address = redact_url_parameters(address)
        if official and address.startswith(version + "/"):
            target = urljoin(source_url, address)
            if target.startswith(source_url + "/"):
                address = target
        image["src"] = address
    # HTML parsers lowercase SVG's case-sensitive XML names. Restore their
    # serialization spelling, without changing paths, text or layout values.
    names = {"foreignobject": "foreignObject", "clippath": "clipPath"}
    attributes = {
        "viewbox": "viewBox",
        "preserveaspectratio": "preserveAspectRatio",
        "clippathunits": "clipPathUnits",
    }
    for element in [svg, *svg.find_all(True)]:
        for key in list(element.attrs):
            if key.startswith("data-paper-fetch-"):
                del element[key]
        element.name = names.get(element.name, element.name)
        for old, new in attributes.items():
            if old in element.attrs:
                element[new] = element.attrs.pop(old)
        if element.name == "foreignObject":
            for child in element.find_all(recursive=False):
                child["xmlns"] = "http://www.w3.org/1999/xhtml"
        if element.name == "math":
            element["xmlns"] = "http://www.w3.org/1998/Math/MathML"
        # An inner drawing in foreignObject returns from XHTML to SVG.
        if element.name == "svg":
            element["xmlns"] = "http://www.w3.org/2000/svg"
    svg["xmlns:xlink"] = "http://www.w3.org/1999/xlink"
    vector = str(svg).encode("utf-8")
    if original_png:
        try:
            external = external or not _clipped_bitmap(
                parse_xml(vector, source="arXiv inline SVG")
            )
        except XmlParseFailure:
            external = True
    if external:
        if (sources := current_sources.get()) is not None:
            sources.unresolved_media.append(source_ref(node, "embedded_image"))
        original_png = None
    return vector, original_png


def _table_change(node: Tag) -> tuple[str, str] | None:
    """Read a signed table value printed over a pair of identical filled paths."""
    if not node.css.match(
        "figure.ltx_table td > span.ltx_inline-block > svg.ltx_picture"
    ):
        return None
    root = node.select_one(":scope > g:only-child")
    if not root:
        return None
    layers = root.find_all(recursive=False)
    if [layer.name for layer in layers] != ["g", "g", "g"]:
        return None
    base, overlay, text = layers
    background = str(overlay.get("fill") or "")
    first = base.select_one(":scope > path:only-child")
    second = overlay.select_one(":scope > path:only-child")
    if not (
        first
        and second
        and first.get("d")
        and first["d"] == second.get("d")
        and overlay.get("fill-opacity") == "1.0"
        and re.fullmatch(r"#[0-9A-Fa-f]{6}", background)
    ):
        return None
    spans = text.select(
        ":scope > foreignobject:only-child > .ltx_foreignobject_container "
        "> .ltx_foreignobject_content > span.ltx_text"
    )
    if len(spans) != 2:
        return None
    math = spans[0].select_one(":scope > math.ltx_Math:only-child")
    value = spans[1].get_text()
    if (
        not math
        or not math.mo
        or not math.annotation
        or not re.fullmatch(r"\d+\.\d+", value)
    ):
        return None
    arrow = math.mo.get_text()
    command = {"↑": r"\uparrow", "↓": r"\downarrow"}.get(arrow)
    if (
        not command
        or math.get("alttext") != command
        or math.annotation.get_text() != command
    ):
        return None
    visible = [t for t in node.strings if not t.find_parent("annotation")]
    if visible != [arrow, value]:
        return None
    return arrow + value, background


def _resource_badge(cells: list[Tag], *, address_list: bool) -> Tag | None:
    """Separate a frontmatter link's decorative badge from its label."""
    if not 1 <= len(cells) <= 3:
        return None
    lead, link = cells[0], cells[-1]
    badge = lead.select_one("img.ltx_img_square, object.ltx_img_square")
    if not badge and address_list:
        badge = lead.select_one(
            ":scope > span.ltx_text > img.ltx_graphics.ltx_img_landscape"
        )
    if (
        not badge
        or badge.get("alt") not in (None, "", "[Uncaptioned image]")
        or badge.get("title")
        or sum(len(c.select("img, object, svg")) for c in cells) != 1
    ):
        return None
    links = link.select("a[href]")
    if len(links) != 1 or not links[0].get_text(strip=True):
        return None
    if len(cells) == 1:
        return badge if badge.find_parent("a") is links[0] else None
    if lead.get_text(strip=True):
        return None
    if len(cells) == 3 and (
        not cells[1].select_one(".ltx_font_bold")
        or not cells[1].get_text(strip=True)
        or not links[0].css.match(".ltx_ref.ltx_href")
    ):
        return None
    return badge


def _prepare_transformed_tables(article: Tag) -> None:
    """Restore the grid LaTeXML put inside its scaling spans, keeping native paths."""
    for grid in article.select(
        "figure.ltx_table .ltx_transformed_inner span.ltx_tabular, "
        "section > .ltx_para > p.ltx_p .ltx_transformed_inner span.ltx_tabular"
    ):
        if grid.find_parent(class_="ltx_tabular") or grid.find_parent("svg"):
            continue
        figure = grid.find_parent("figure")
        owner = figure or grid.find_parent("section")
        panel = grid.find_parent("p", class_="ltx_figure_panel")
        caption = None
        if panel and panel.css.match(".ltx_flex_table > .ltx_flex_cell > p"):
            caption = grid.parent.select_one(":scope > .ltx_caption > .ltx_tag_block")
            if caption:
                owner = panel
        elif figure:
            caption = figure.select_one(
                ":scope > .ltx_block:only-child > figcaption > .ltx_tag_block"
            )
        if caption:
            if not re.fullmatch(r"Table\s+\d+[:.]?", caption.get_text(strip=True)):
                continue
        elif figure and not figure.select_one(":scope > figcaption .ltx_tag_table"):
            continue
        # Only the wrappers of the grid can be discarded. A sibling paragraph
        # or another independent table remains in the float, in native order.
        wrapper = grid
        while wrapper.parent is not owner:
            parent = wrapper.parent
            if (
                parent.name not in {"div", "p", "span"}
                or any(
                    child is not wrapper and not (caption and child is caption.parent)
                    for child in parent.find_all(recursive=False)
                )
                or any(t.strip() for t in parent.find_all(string=True, recursive=False))
            ):
                break
            wrapper = parent
        if wrapper.parent is not owner:
            continue
        rows = grid.find_all(recursive=False)
        groups = []
        if rows and all(
            item.css.match("span.ltx_thead, span.ltx_tbody") for item in rows
        ):
            groups = rows
            rows = [row for group in groups for row in group.find_all(recursive=False)]
        if not rows or not all(
            row.css.match("span.ltx_tr")
            and (cells := row.find_all(recursive=False))
            and all(cell.css.match("span.ltx_td") for cell in cells)
            for row in rows
        ):
            continue
        if caption:
            sub = caption.parent
            if owner is panel:
                panel.name = "figure"
                caption["class"].append("ltx_tag_figure")
            else:
                caption["class"].append("ltx_tag_table")
            sub.name = "figcaption"
            if sub.find_next("span", class_="ltx_tabular") is grid:
                wrapper.insert_before(sub.extract())
            else:
                wrapper.insert_after(sub.extract())
        wrapper.replace_with(grid.extract())
        grid.name = "table"
        for group in groups:
            group.name = "thead" if "ltx_thead" in group["class"] else "tbody"
        for row in rows:
            row.name = "tr"
            for cell in row.select(":scope > span.ltx_td"):
                cell.name = "th" if "ltx_th" in cell["class"] else "td"
                for token in cell["class"]:
                    if match := re.fullmatch(r"ltx_(rowspan|colspan)_(\d+)", token):
                        cell[match[1]] = match[2]


def _prepare_layout_tables(article: Tag) -> None:
    """Retain the cells of a panel, contact or resource list at their source positions."""
    _prepare_transformed_tables(article)
    # The same single-column cell layout occurs both as a table and as spans.
    # Leave a grid with its own heading or span structure to the table reader.
    for column in article.select(
        ":is(td, th.ltx_th_column, th.ltx_th_row) > table.ltx_tabular"
    ):
        group = column.select_one(":scope > tbody:only-child")
        if not group or column.select_one(
            "caption, th, [scope], [headers], [rowspan], [colspan], table"
        ):
            continue
        lines = group.find_all(recursive=False)
        if not lines or not all(
            line.css.match("tr.ltx_tr")
            and line.select_one(":scope > td.ltx_td:only-child")
            for line in lines
        ):
            continue
        if column.parent.css.match("th.ltx_th_row") and not (
            len(lines) == 2
            and lines[0].select_one(
                ":scope > td > span.ltx_text.ltx_font_bold:only-child"
            )
            and lines[1].select_one(
                ":scope > td > span.ltx_text:only-child:not(.ltx_font_bold)"
            )
        ):
            continue
        group.unwrap()
        column.name = "span"
        for item in column.select("tr, td"):
            item.name = "span"
    # LaTeXML also typesets several lines inside one data cell as a column
    # of spans. The breaks belong to that cell, not to the surrounding grid.
    for column in article.select(
        ":is(td, th.ltx_th_column, th.ltx_th_row) span.ltx_tabular"
    ):
        rows = column.select(":scope > span.ltx_tr")
        if not rows or not all(
            row.select_one(":scope > span.ltx_td:only-child") for row in rows
        ):
            continue
        for wrapper in (column, *rows):
            for space in wrapper.find_all(string=True, recursive=False):
                if not space.strip():
                    space.extract()
        for cell in column.select(":scope > span.ltx_tr > span.ltx_td"):
            first = cell.contents[0] if cell.contents else None
            if isinstance(first, str) and first.startswith(
                ("\u2002", "\u2003", "\u200a")
            ):
                cell["data-paper-fetch-indent"] = "true"
        for row in rows[1:]:
            boundary = Tag(name="br")
            if path := row.get("data-paper-fetch-path"):
                boundary["data-paper-fetch-path"] = path
            row.insert_before(boundary)
    for table in article.select("table"):
        table.attrs.pop("data-paper-fetch-layout", None)
        if "ltx_eqn_table" in table.get("class", ()):
            table["data-paper-fetch-layout"] = "equation"
            continue
        if table.select_one(
            "caption, th, [scope], [headers], table"
        ) or table.find_parent("table"):
            continue
        tabular = "ltx_tabular" in table.get("class", ())
        owner = table.find_parent("figure")
        if owner:
            if not (
                tabular
                and "ltx_figure" in owner.get("class", ())
                and table.find(["img", "object"])
                and not owner.select_one(".ltx_tag_table")
            ):
                continue
        elif table.find_parent("section") or table.find_previous("section"):
            continue
        elif (
            tabular
            and table.select_one(".ltx_rule")
            and not table.get_text(strip=True)
            and not table.find(["img", "object", "svg", "math", "a"])
        ):
            table.decompose()
            continue
        else:
            rows = [row.find_all("td", recursive=False) for row in table.find_all("tr")]
            if (
                not rows
                or table.select_one("math, [colspan], [rowspan]")
                or len({len(r) for r in rows}) != 1
            ):
                continue
            address_list = bool(
                tabular
                and table.find_parent(class_="ltx_para")
                and len(rows[0]) == 2
                and table.select_one("td:first-child .ltx_img_square")
                and all(
                    (
                        link := row[1].select_one(
                            ":scope > a.ltx_ref.ltx_url[href]:only-child"
                        )
                    )
                    and link.get_text(strip=True) == link["href"]
                    for row in rows
                )
            )
            badges = [_resource_badge(row, address_list=address_list) for row in rows]
            if any(badges) and all(
                badge
                or (
                    len(cells) == 3
                    and not cells[0].find(True)
                    and not cells[0].get_text(strip=True)
                    and cells[1].select_one(":scope > .ltx_font_bold:only-child")
                    and cells[1].get_text(strip=True)
                    and cells[2].select_one(
                        ":scope > a.ltx_ref.ltx_href[href]:only-child > span.ltx_path:only-child"
                    )
                    and cells[2].get_text(strip=True)
                    and not any(c.find(["img", "object", "svg"]) for c in cells)
                )
                for badge, cells in zip(badges, rows, strict=True)
            ):
                for badge in badges:
                    if badge:
                        badge.decompose()
            elif not (
                tabular
                and table.find_parent(class_="ltx_para")
                and len(rows[0]) == 1
                and table.select_one('a[href^="mailto:"]')
                and not table.find(["img", "object", "svg"])
            ):
                continue
        table.name = "div"
        for cell in table.select("tbody, tr, td"):
            cell.name = "div"


def _join_split_figure(article: Tag, source_url: str) -> None:
    """A single logical block can put the SVG directly before its numbered caption."""
    from ._arxiv_figures import (
        _arxiv_figure_label_from_dom_id,
        _arxiv_figure_label_from_text,
    )

    for image in article.select(
        ":scope > div.ltx_logical-block > div.ltx_para:first-child"
        ' > object.ltx_graphics[type="image/svg+xml"][data]:only-child'
    ):
        row = image.parent
        figure = row.find_next_sibling()
        if not (
            figure
            and figure.css.match("figure.ltx_figure[id]:last-child")
            and (
                label := figure.select_one(
                    ":scope > figcaption:only-child > .ltx_tag_figure"
                )
            )
            and not any(
                t.strip()
                for n in (row.parent, row, figure)
                for t in n.find_all(string=True, recursive=False)
            )
        ):
            continue
        number = _arxiv_figure_label_from_dom_id(figure["id"])
        if not number or number != _arxiv_figure_label_from_text(label.get_text()):
            continue
        if any(
            node.get("id")
            and article.find("a", href=urljoin(source_url, "#" + node["id"]))
            for node in (row, image)
        ):
            continue
        references = article.find_all("a", href=urljoin(source_url, "#" + figure["id"]))
        if references and all(
            normalize_text(link.get_text()) == number.removeprefix("Figure ")
            for link in references
        ):
            figure.insert(0, image.extract())


def prepare_arxiv_graphics(article: Tag, source_url: str, bitmap=None) -> None:
    """Expose the actual graph at its original DOM position before table capture."""
    factory = BeautifulSoup("", ARXIV_HTML_PARSER)
    _prepare_layout_tables(article)
    _join_split_figure(article, source_url)
    # Only the SVG serialized below is an embedded vector. A supplied image
    # cannot declare itself a source member or override the document order.
    for image in article.find_all(["img", "object", "graphic", "inline-graphic"]):
        for field in (
            "embedded-svg",
            "source-kind",
            "source-placeholder",
            "asset-order",
            "image-id",
            "dom-id",
            "full-size-url",
            "inline-src",
            "inline-alt",
            "background-color",
        ):
            image.attrs.pop("data-paper-fetch-" + field, None)
    for node in list(article.select("object[data], svg.ltx_picture")):
        # A retained abstract table can use an SVG object as a group heading.
        # Title badges and inline mathematical glyphs stay outside this route.
        if node.find_parent(["figure", "section"]) is None and not node.css.match(
            ".ltx_abstract > table.ltx_tabular td object[data], "
            "article > .ltx_abstract + .ltx_para > .ltx_inline-block > svg.ltx_picture"
        ):
            continue
        if node.name == "svg" and node.find_parent("figure") is None:
            if (
                node.find_parent(class_="ltx_inline-block") is None
                or node.find("foreignobject") is None
            ):
                continue
        original_png = None
        if node.name == "object":
            if node.get("type") != "image/svg+xml" and not str(
                node.get("data", "")
            ).split("?", 1)[0].endswith(".svg"):
                continue
            target = urljoin(source_url, str(node["data"]))
            kind = "arxiv_html_object"
        else:
            vector, original_png = _standalone_svg(node, source_url, bitmap)
            target = INLINE_SVG_PREFIX + base64.b64encode(vector).decode("ascii")
            kind = "arxiv_inline_svg"
        image = factory.new_tag("img")
        image.attrs = {
            key: value
            for key, value in node.attrs.items()
            if key
            in {
                "id",
                "class",
                "width",
                "height",
                "style",
                "data-paper-fetch-path",
                "data-paper-fetch-source",
            }
        }
        if kind == "arxiv_inline_svg":
            image["data-paper-fetch-embedded-svg"] = "true"
            if node.get("id"):
                image["alt"] = str(node["id"])
            if change := _table_change(node):
                image["data-paper-fetch-inline-alt"] = change[0]
                image["data-paper-fetch-background-color"] = change[1]
        image["src"] = target
        image["data-paper-fetch-source-kind"] = kind
        image["data-paper-fetch-full-size-url"] = original_png or target
        if original_png:
            image["data-paper-fetch-download-url"] = original_png
        node.replace_with(image)
    # Resolve both Markdown-rendered and table-rendered images in their source
    # context. Do not deduplicate separate legitimate occurrences.
    for index, image in enumerate(article.find_all("img")):
        figure = image.find_parent("figure")
        is_panel = figure is not None and not image.find_parent("figcaption")
        if is_panel or image.has_attr("data-paper-fetch-source-kind"):
            identity = str(image.get("id") or "")
            image["data-paper-fetch-image-id"] = identity
            image["data-paper-fetch-dom-id"] = (
                str(figure["id"]) if is_panel and figure.get("id") else identity
            )
        for attribute in ("src", "data-src", "data-lazy-src"):
            if image.get(attribute):
                image[attribute] = urljoin(source_url, str(image[attribute]))
        if is_panel:
            image["data-paper-fetch-asset-order"] = str(index)
            src = (
                image.get("src") or image.get("data-src") or image.get("data-lazy-src")
            )
            if src:
                image["data-paper-fetch-inline-src"] = src
                # The table ID would merge anonymous cell images. Let each
                # use its own source path, even if several share one URL.
                if not image.get("id") and image.find_parent(
                    "table", class_="ltx_tabular"
                ):
                    del image["data-paper-fetch-dom-id"]
            else:
                image["data-paper-fetch-source-kind"] = "arxiv_source"
                image["data-paper-fetch-source-placeholder"] = "true"


def equation_diagrams(math: Tag, source_url: str) -> tuple[Tag, list[tuple[Tag, str]]]:
    """Keep a diagram identifier where the converter would see an empty mtext."""
    if not math.find("img"):
        return math, []
    annotation = math.select_one(
        ':scope > semantics > annotation[encoding="application/x-tex"]'
    )
    tex = str(math.get("alttext") or "")
    if not annotation or annotation.get_text() != tex:
        return math, []
    names = re.findall(r"\\includegraphics\[[^\[\]]+\]\{([A-Za-z0-9_-]+)\}", tex)
    graphics = math.find_all("img")
    if len(names) != len(graphics) or len(names) != tex.count(r"\includegraphics"):
        return math, []
    diagrams = list(zip(graphics, names, strict=True))
    for image, name in diagrams:
        if not (
            image.css.match(
                'mtext > img.ltx_graphics[data-paper-fetch-source-kind="arxiv_html_object"]'
            )
            and len(image.parent.contents) == 1
            and image["src"] == f"{source_url}/{name}.svg"
        ):
            return math, []
    # Leave both source TeX fields untouched. The normal validation and
    # conversion path can now keep the position of each image in the formula.
    copy_math = copy.deepcopy(math)
    for image, name in zip(copy_math.find_all("img"), names, strict=True):
        image.replace_with(name)
    return copy_math, diagrams


def _prepare_panel_layout(article: Tag, source_url: str) -> None:
    """An unreferenced flex column can sit between a figure and its labelled panels."""
    for column in article.select(
        "figure.ltx_figure_panel > .ltx_flex_figure:only-child"
    ):
        holder = column.parent
        figure = holder.find_parent("figure")
        if not figure or not figure.select_one(":scope > figcaption .ltx_tag_figure"):
            continue
        if holder.get("id") and article.find(
            "a", href=urljoin(source_url, "#" + str(holder["id"]))
        ):
            continue
        panels = column.select(":scope > .ltx_flex_cell > figure.ltx_figure_panel")
        if len(panels) < 2 or any(
            not (tag := panel.select_one(":scope > figcaption .ltx_tag_figure"))
            or not re.fullmatch(r"\([a-z]\)", tag.get_text(strip=True))
            for panel in panels
        ):
            continue
        if all(img.find_parent("figure") in panels for img in column.select("img")):
            holder.name = "div"


def _separate_numbered_tables(article: Tag, source_url: str) -> dict[int, str]:
    """Match a shared table fragment only to its uniquely numbered child."""
    aliases = {}
    for outer in article.select("figure.ltx_table[id]"):
        layout = outer.select_one(":scope > .ltx_flex_table:only-child")
        if layout:
            tables = layout.select(":scope > .ltx_flex_cell > figure.ltx_figure_panel")
            pairs = [
                (table, table.select_one(":scope > figcaption .ltx_tag_figure"))
                for table in tables
            ]
        else:
            # Separate, fully numbered tables can alternate their captions
            # with flex rows in either order inside one LaTeXML float.
            children = outer.find_all(recursive=False)
            if len(children) < 4 or len(children) % 2:
                continue
            first = int(children[0].name == "figcaption")
            tables = children[first::2]
            captions = children[1 - first :: 2]
            if not all(
                table.css.match("div.ltx_flex_figure")
                and len(table.select("table.ltx_tabular")) == 1
                and caption.name == "figcaption"
                for table, caption in zip(tables, captions, strict=True)
            ):
                continue
            pairs = [
                (table, caption.select_one(".ltx_tag_table"))
                for table, caption in zip(tables, captions, strict=True)
            ]
        numbers = []
        for table, label in pairs:
            match = label and re.fullmatch(
                r"Table\s+(\d+)[:.]?", label.get_text(strip=True)
            )
            if match and (not layout or table.select_one(":scope > table.ltx_tabular")):
                numbers.append(match[1])
        if len(numbers) < 2 or len(set(numbers)) != len(tables):
            continue
        native = str(outer["id"])
        number = native.rsplit(".", 1)[-1].removeprefix("T")
        links = article.find_all("a", href=urljoin(source_url, "#" + native))
        if (
            number in numbers
            and links
            and all(
                normalize_text(a.get_text()) in {number, f"Table {number}"}
                for a in links
            )
        ):
            aliases[id(tables[numbers.index(number)])] = native
        if not layout:
            for table, caption in reversed(list(zip(tables, captions, strict=True))):
                table["data-paper-fetch-source"] = source_selector(table)
                table.name = "figure"
                if first:
                    table.insert(0, caption.extract())
                else:
                    table.append(caption.extract())
        outer.name = "div"
    return aliases


def prepare_arxiv_floats(article: Tag, source_url: str) -> None:
    from ._arxiv_figures import (
        _arxiv_figure_label_from_dom_id,
        _arxiv_figure_label_from_text,
    )

    sources = current_sources.get()
    assert sources is not None
    _prepare_panel_layout(article, source_url)
    table_aliases = _separate_numbered_tables(article, source_url)
    # LaTeXML can close the numbered float at its caption and leave the
    # actual grid in the other half of the same, otherwise empty minipage.
    for grid in article.select(
        "div.ltx_logical-block.ltx_minipage > figure.ltx_table[id]:first-child "
        "+ div.ltx_para:last-child > table.ltx_tabular:only-child"
    ):
        holder = grid.parent.find_previous_sibling()
        tag = holder.select_one(":scope > figcaption:only-child .ltx_tag_table")
        if not tag or grid.find("caption") or grid.select_one("table"):
            continue
        if any(t.strip() for t in grid.parent.find_all(string=True, recursive=False)):
            continue
        links = article.find_all("a", href=True)
        if grid.get("id") and any(
            urljoin(source_url, link["href"])
            == urljoin(source_url, "#" + str(grid["id"]))
            for link in links
        ):
            continue
        caption_url = urljoin(source_url, "#" + str(holder["id"]))
        if any(
            urljoin(source_url, link["href"]) == caption_url
            and normalize_text(link.get_text())
            == normalize_text(tag.get_text()).rstrip(":")
            for link in links
        ):
            holder.append(grid.extract())
    grid_selector = "table:not([data-paper-fetch-layout='equation'])"
    for outer in article.select("figure.ltx_figure"):
        # Adjacent, independently numbered panels can share an outer float.
        panels = outer.select(
            ":scope > .ltx_flex_figure + figcaption:has(.ltx_tag_figure)"
        )
        if len(panels) > 1:
            # Changing a wrapper's tag would renumber later source selectors.
            for panel in reversed(panels):
                wrapper = panel.find_previous_sibling()
                wrapper["data-paper-fetch-source"] = source_selector(wrapper)
                wrapper.name = "figure"
                wrapper.append(panel.extract())
        if outer.select_one(grid_selector):
            # A figure can have a grid at the same level as its labelled
            # subfigures, or a header row over plots in the grid itself.
            if (
                (marker := outer.select_one(":scope > figcaption .ltx_tag_figure"))
                and _arxiv_figure_label_from_text(marker.get_text())
                and outer.select_one(
                    ":scope > table.ltx_tabular th, "
                    ":scope > .ltx_flex_figure > .ltx_flex_cell > table.ltx_figure_panel"
                )
                and outer.select_one("img[data-paper-fetch-asset-order]")
                and not outer.select_one(".ltx_tag_table")
            ):
                outer["data-paper-fetch-panel-group"] = "tabular"
                for child in outer.select("figure.ltx_figure_panel"):
                    if child.find_parent("figure") is outer:
                        child["data-paper-fetch-parent-anchor"] = source_selector(outer)
            continue
        # A shared float can be just a layout container. Separate printed
        # figure numbers with their own captions do not make a panel group.
        if not outer.find("figcaption", recursive=False):
            numbered = {}
            for child in outer.select("figure"):
                if child.find_parent("figure") is not outer:
                    continue
                tag = child.select_one(":scope > figcaption .ltx_tag_figure")
                if tag and (number := _arxiv_figure_label_from_text(tag.get_text())):
                    numbered[number] = child
            if len(numbered) > 1:
                native = outer.get("id")
                anchor = _arxiv_figure_label_from_dom_id(native)
                if target := numbered.get(anchor):
                    target["data-paper-fetch-reference-targets"] = " ".join(
                        str(v) for v in (target.get("id"), native) if v
                    )
                outer.name = "div"
                continue
        # A numbered figure can wrap just one captioned subfigure. Its
        # siblings outside this container have no such parent relationship.
        if len(outer.select("img[data-paper-fetch-asset-order]")) > 1 or (
            outer.select_one(":scope > figcaption .ltx_tag_figure")
            and outer.select_one(
                ":scope > figure.ltx_figure > figcaption .ltx_tag_figure"
            )
        ):
            outer["data-paper-fetch-panel-group"] = "true"
            for child in outer.select("figure"):
                if child.find_parent("figure") is outer:
                    child["data-paper-fetch-parent-anchor"] = source_selector(outer)
    for figure in article.select("figure"):
        if figure.name != "figure":  # Already bound to its enclosing table.
            continue
        caption = figure.find("figcaption", recursive=False)
        label = caption.select_one(".ltx_tag_table") if caption else None
        grid = figure.select_one(grid_selector)
        if caption and not label and grid and not figure.find("figure"):
            label = caption.select_one(".ltx_tag_figure")
            # A numbered figure can have tabular panels alongside plots or
            # on their own. The shared caption and target belong to the figure.
            if (
                label
                and _arxiv_figure_label_from_text(label.get_text())
                and figure.css.match("figure.ltx_figure")
                and (
                    figure.get("data-paper-fetch-panel-group") == "tabular"
                    or figure.select_one(
                        ":scope > .ltx_flex_figure > .ltx_flex_cell > table.ltx_figure_panel.ltx_tabular, "
                        ":scope > .ltx_flex_figure > .ltx_flex_cell .ltx_figure_panel table.ltx_tabular"
                    )
                )
            ):
                figure["data-paper-fetch-panel-group"] = "tabular"
                label = None
        if ("ltx_table" in figure.get("class", ()) or label) and grid:
            source = source_ref(figure, "definition")
            key = source_selector(figure)
            row: dict[str, Any] = dict(
                kind="table",
                anchor_key=key,
                origins=(ObjectOrigin(source, "body", None, "definition"),),
            )
            if figure.get("id"):
                row["reference_targets"] = [figure["id"]]
            if alias := table_aliases.get(id(figure)):
                row.setdefault("reference_targets", []).append(alias)
            if caption:
                if label:
                    row["heading"] = normalize_text(label.get_text())
                    label.extract()
                notes = caption.select("p[data-paper-fetch-table-note]")
                if notes:
                    row["notes"] = tuple(
                        block
                        for note in notes
                        for block in read_blocks(note, source_url=source_url)
                    )
                    for index, note in reversed(list(enumerate(notes))):
                        note["data-paper-fetch-object-key"] = key
                        note["data-paper-fetch-object-role"] = "note:" + str(index)
                        caption.insert_after(note.extract())
                row["rich_title"] = read_inline(caption, source_url=source_url)
                mark_component(caption, key, "table")
                # Lettered panels share the numbered table's grids. Keep
                # their captions at the original positions, without declaring
                # the same physical cells again on the child wrappers.
                descriptions: list[Segment] = []
                for panel in figure.select(
                    ":scope > figcaption, :scope > .ltx_flex_table > .ltx_flex_cell > figure.ltx_table.ltx_figure_panel > figcaption"
                ):
                    if panel is caption:
                        continue
                    tag = panel.select_one(".ltx_tag_table")
                    if not tag or not re.fullmatch(
                        r"\([a-z]\)", tag.get_text(strip=True)
                    ):
                        continue
                    owner = panel.parent
                    if owner is not figure:
                        owner.name = "div"
                        if owner.get("id"):
                            row.setdefault("reference_targets", []).append(owner["id"])
                        tag.name = "strong"
                    ref = source_ref(panel, "caption")
                    row["origins"] += (ObjectOrigin(ref, "body", None, "caption"),)
                    start = len(descriptions)
                    descriptions.extend(read_blocks(panel, ref, source_url=source_url))
                    mark_component(panel, key, f"caption:{start}:{len(descriptions)}")
                if descriptions:
                    row["rich_caption"] = tuple(descriptions)
            read_table_fields(figure, source, source_url, row=row)
            grids = [g for g in figure.find_all("table") if not g.find_parent("table")]
            for grid, part in zip(grids, row["parts"], strict=True):
                grid["data-paper-fetch-object-key"] = key
                grid["data-paper-fetch-object-role"] = "table_body:" + part.part_id
            sources.objects.append(row)
        elif marker := caption.select_one(".ltx_tag_figure") if caption else None:
            marker.name = "strong"
            figure["data-paper-fetch-label"] = _arxiv_figure_label_from_text(
                marker.get_text()
            ) or marker.get_text(strip=True)
        elif (
            caption
            and figure.css.match("figure.ltx_float.ltx_lstlisting")
            and figure.select_one(":scope > pre.ltx_lstlisting")
            and (marker := caption.select_one(":scope > .ltx_tag_float"))
        ):
            marker.name = "strong"
            figure["data-paper-fetch-label"] = normalize_text(marker.get_text()).rstrip(
                ":"
            )
        elif "ltx_algorithm" in figure.get("class", ()) or figure.select_one(
            "div.ltx_listing"
        ):
            figure.name = "div"
            if caption and (
                label := caption.select_one(".ltx_tag_float,.ltx_tag_algorithm")
            ):
                if not label.select_one("strong,.ltx_font_bold"):
                    label.name = "strong"
        elif heading := _arxiv_figure_label_from_dom_id(figure.get("id")):
            figure["data-paper-fetch-label"] = heading


def _embedded_png(root: Element) -> bytes:
    prefix = "data:image/png;base64,"
    address = _clipped_bitmap(root)
    if not address or not address.startswith(prefix):
        raise ValueError("Missing original arXiv bitmap")
    return base64.b64decode(address[len(prefix) :], validate=True)


def save_arxiv_inline_svgs(assets, *, output_dir, article_id, source_url, context):
    """Publish the vector or its sole clipped bitmap through the same file budget."""
    result: dict[str, list[dict[str, Any]]] = {"assets": [], "asset_failures": []}
    budget = context.asset_budget or AssetBudget()
    store = context.artifact_store or ArtifactStore.from_download_dir(output_dir)
    folder = Path(output_dir) / f"{sanitize_filename(article_id)}_assets"
    folder.mkdir(parents=True, exist_ok=True)
    for asset in assets:
        context.raise_if_cancelled()
        origin = (
            source_url + "#" + str(asset.get("image_id") or asset.get("dom_id") or "")
        )
        try:
            body = base64.b64decode(
                asset["url"][len(INLINE_SVG_PREFIX) :], validate=True
            )
            suffix = ".svg"
            mime = "image/svg+xml"
            if asset.get("download_url"):
                body = _embedded_png(parse_xml(body, source="arXiv inline SVG"))
                suffix = ".png"
                mime = "image/png"
                asset = dict(
                    asset,
                    conversion={"reason": "svg_bitmap_outside_viewbox"},
                )
            with budget.reserve(declared_bytes=len(body)) as reservation:
                reservation.consume(len(body))
                filename = sanitize_filename(str(asset["image_id"])) + suffix
                with reservation.commit_critical_section():
                    path = store.write_bytes_file(
                        folder / filename, body, commit_guard=context.raise_if_cancelled
                    )
                    reservation.commit()
            result["assets"].append(
                {
                    **asset,
                    "path": str(path),
                    "source_url": origin,
                    "downloaded_bytes": len(body),
                    "download_tier": "full_size",
                    "content_type": mime,
                }
            )
        except (AssetBudgetExceeded, OSError, ValueError) as exc:
            failure = FIGURE_KIND.failure_template(
                asset,
                origin,
                reason=getattr(exc, "reason_code", "arxiv_inline_svg_save_failed"),
            )
            failure["message"] = str(exc)
            result["asset_failures"].append(failure)
    return result


def svg_origin(asset: Mapping[str, Any], article: str = "") -> str | None:
    """The vector comes from an identified HTML element, not a separate download."""
    page = asset.get("source_url") or ""
    address = urlsplit(page)
    image_id = asset.get("image_id") or asset.get("source_alt")
    doi = canonical_arxiv_doi(arxiv_id_from_url(page))
    if (
        doi
        and address.path.startswith("/html/")
        and (not article or doi_matches_expected(canonical_arxiv_doi(article), doi))
        and image_id
        and unquote(address.fragment) == image_id
        and (asset.get("url") or "").startswith(INLINE_SVG_PREFIX)
    ):
        return image_id
    return None


def inline_svg_matches(
    asset: Mapping[str, Any], digest: str, *, article: str = ""
) -> bool:
    """Check the original data URI against the file's digest and the element ID."""
    if not (image_id := svg_origin(asset, article)):
        return False
    try:
        data = base64.b64decode(asset["url"][len(INLINE_SVG_PREFIX) :], validate=True)
        root = parse_xml(data, source="arXiv inline SVG")
        if png := asset.get("download_url"):
            page = asset["source_url"].split("#", 1)[0]
            if png != asset.get("full_size_url") or not png.startswith(page + "/"):
                return False
            data = _embedded_png(root)
        if hashlib.sha256(data).hexdigest() != digest:
            return False
    except ValueError:
        return False
    return root.tag == "{http://www.w3.org/2000/svg}svg" and root.get("id") == image_id

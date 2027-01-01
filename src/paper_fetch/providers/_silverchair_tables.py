"""Reconcile the in-page and viewer renditions owned by one Silverchair table."""

from copy import deepcopy
from typing import Any
from urllib.parse import urljoin

from bs4 import Tag

from ..extraction.source_objects import prepare_table


def _field_signature(source_cell: Tag, source_url: str) -> tuple[str, tuple[str, ...]]:
    """Compare source content without reading a cell or registering its media twice."""
    cell = deepcopy(source_cell)
    # Compare provider-declared TeX in place, without folding whitespace
    # inside an expression or accepting replacement text from an attribute.
    formulas = []
    for tex in cell.select('[data-paper-fetch-table-tex="1"]'):
        if tex.find(True) is None:
            formulas.append(tex.get_text())
            tex.replace_with(f"<tex-{len(formulas)}>")
    for image in cell.select("inline-graphic, img"):
        target = (
            image.get("path-from-xml")
            or image.get("href")
            or image.get("data-src")
            or image.get("src")
            or ""
        )
        label = image.get("data-paper-fetch-inline-alt") or image.get("alt") or ""
        image.replace_with(str((target, label)))
    for math in cell.find_all("math"):
        for tag in (math, *math.find_all(True)):
            for attr in (
                "id",
                "xmlns",
                "display",
                "overflow",
                "data-paper-fetch-path",
            ):
                tag.attrs.pop(attr, None)
        math.replace_with(str(math))
    for link in cell.select("xref, a"):
        link.append(
            str(
                link.get("rid")
                or link.get("ref-data-modal-source-id")
                or link.get("data-modal-source-id")
                or link.get("data-open")
                or (urljoin(source_url, str(link["href"])) if link.get("href") else "")
            )
        )
    for script in cell.select(
        "sup, sub, i, em, b, strong, italic, bold, p, br, break, ol, ul, li, code"
    ):
        style = {
            "i": "em",
            "italic": "em",
            "bold": "strong",
            "b": "strong",
            "break": "br",
        }.get(script.name, script.name)
        script.insert_before(f"<{style}>")
        script.insert_after(f"</{style}>")
    text = " ".join(cell.get_text(" ", strip=True).replace("\u2060", "").split())
    return text, tuple(formulas)


def _table_cells(
    table: Tag, source_url: str, *, field_key=_field_signature
) -> list[tuple]:
    """Compare HTML cells with the XML-like cells in the paired viewer."""
    return [
        tuple(
            (
                cell.name,
                cell.get("colspan"),
                cell.get("rowspan"),
                field_key(cell, source_url),
            )
            for cell in row.find_all(["th", "td"], recursive=False)
        )
        for row in table.find_all("tr")
    ]


def has_duplicate_viewer_grid(
    table: Tag, source_url: str, *, viewer_cell_key=_field_signature
) -> bool:
    if not table.css.match(".table-wrap > .table-modal > table"):
        return False
    viewer = table.parent
    source = viewer.find_previous_sibling()
    if source and source.css.match(".table-overflow"):
        originals = source.find_all("table", recursive=False)
    else:
        originals = viewer.parent.select(":scope > .table-overflow > table")
        if len(originals) != 1:
            return False
    cells = _table_cells(table, source_url, field_key=viewer_cell_key)
    for original in originals:
        if _table_cells(original, source_url) != cells:
            continue
        # A viewer may omit header links. Never merge a conflicting declaration.
        if all(
            not mirror.has_attr(key) or mirror[key] == main.get(key)
            for main, mirror in zip(
                original.select("tr > :is(th,td)"),
                table.select("tr > :is(th,td)"),
                strict=True,
            )
            for key in ("scope", "headers")
        ):
            return True
    return False


def reconcile_table_viewers(
    body: Tag, source_url: str, *, viewer_cell_key=_field_signature
) -> None:
    for wrapper in body.select(".table-wrap"):
        for label in wrapper.select(":scope > .table-modal inline-graphic > alt-text"):
            label.parent["data-paper-fetch-inline-alt"] = label.get_text(
                " ", strip=True
            )
        originals = wrapper.select(":scope > .table-overflow > table")
        if not originals:
            continue
        captions = wrapper.select(
            ":scope > .table-wrap-title .caption, :scope > .table-overflow > table > caption"
        )
        for viewer in wrapper.select(":scope > .table-modal > table"):
            for caption in viewer.find_all("caption", recursive=False):
                signature = _field_signature(caption, source_url)
                if any(_field_signature(c, source_url) == signature for c in captions):
                    caption.decompose()
                else:
                    viewer.insert_before(caption.extract())
            if has_duplicate_viewer_grid(
                viewer, source_url, viewer_cell_key=viewer_cell_key
            ):
                viewer["data-paper-fetch-alternate-table"] = "1"
                for row in viewer.find_all("tr"):
                    row.decompose()
                viewer.name = "div"


def prepare_silverchair_tables(
    body: Tag,
    source_url: str,
    *,
    graphics: dict[int, tuple[Tag, dict[str, Any]]] | None = None,
) -> None:
    for owner in body.select(".table-wrap"):
        if owner.find("table") is None:
            continue
        for grid in owner.select("table"):
            if grid.find_parent("table") is not None:
                continue
            for cap in grid.find_all("caption", recursive=False):
                grid.insert_before(cap.extract())
        captions = [
            node
            for node in owner.select(":scope > .table-wrap-title .caption, caption")
            if node.find_parent("table") is None
            and node.find_parent(class_="table-wrap") is owner
        ]
        for caption in captions:
            if caption.name == "caption":
                caption.name = "div"
        image, asset = (graphics or {}).get(id(owner), (None, None))
        prepare_table(
            owner,
            source_url,
            image=image,
            asset=asset,
            label=owner.select_one(":scope > .table-wrap-title .label"),
            captions=captions,
            notes=owner.select(
                ":scope > .table-wrap-foot, :scope > .table-modal > :is(.table-note,.table-wrap-foot)"
            ),
        )

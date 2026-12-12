"""Reconcile the in-page and viewer renditions owned by one Silverchair table."""

from copy import deepcopy

from bs4 import Tag

from ..extraction.markdown_render.sections import render_retained_text_from_html


def _table_cells(table: Tag) -> list[tuple]:
    """Compare HTML cells with the XML-like cells in the paired viewer."""
    cells = []
    for row in table.find_all("tr"):
        items = []
        for source_cell in row.find_all(["th", "td"], recursive=False):
            cell = deepcopy(source_cell)
            for image in cell.select("inline-graphic, img"):
                image.replace_with(
                    str(
                        image.get("path-from-xml")
                        or image.get("href")
                        or image.get("src")
                        or ""
                    )
                )
            for math in cell.find_all("math"):
                for tag in (math, *math.find_all(True)):
                    for attr in ("id", "xmlns", "display", "overflow"):
                        tag.attrs.pop(attr, None)
                math.replace_with(str(math))
            # ACS puts parentheses outside its base-text bibliography links.
            # The viewer carries the same style and source ID on the XML xref.
            for link in cell.select(
                'xref[ref-type=bibr][specific-use="ref-style=base-text"]'
            ):
                link.insert_before("(")
                link.insert_after(")")
            for link in cell.select("xref, a"):
                link.append(
                    str(
                        link.get("rid")
                        or link.get("ref-data-modal-source-id")
                        or link.get("data-modal-source-id")
                        or link.get("data-open")
                        or link.get("href")
                        or ""
                    )
                )
            for script in cell.select("sup, sub, i, em, b, strong, italic, bold"):
                style = {
                    "i": "em",
                    "italic": "em",
                    "bold": "strong",
                    "b": "strong",
                }.get(script.name, script.name)
                script.insert_before(f"<{style}>")
                script.insert_after(f"</{style}>")
            items.append(
                (
                    cell.name,
                    cell.get("colspan"),
                    cell.get("rowspan"),
                    " ".join(
                        cell.get_text(" ", strip=True).replace("\u2060", "").split()
                    ),
                )
            )
        cells.append(tuple(items))
    return cells


def has_duplicate_viewer_grid(table: Tag) -> bool:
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
    cells = _table_cells(table)
    return any(_table_cells(original) == cells for original in originals)


def reconcile_table_viewers(body: Tag, source_url: str) -> None:
    for wrapper in body.select(".table-wrap"):
        originals = wrapper.select(":scope > .table-overflow > table")
        if not originals:
            continue
        captions = wrapper.select(
            ":scope > .table-wrap-title .caption, :scope > .table-overflow > table > caption"
        )
        for viewer in wrapper.select(":scope > .table-modal > table"):
            for caption in viewer.find_all("caption", recursive=False):
                text = render_retained_text_from_html(caption, source_url=source_url)
                if any(
                    render_retained_text_from_html(c, source_url=source_url) == text
                    for c in captions
                ):
                    caption.decompose()
                else:
                    caption.name = "div"
                    viewer.insert_before(caption.extract())
            if has_duplicate_viewer_grid(viewer):
                for row in viewer.find_all("tr"):
                    row.decompose()
                viewer.name = "div"

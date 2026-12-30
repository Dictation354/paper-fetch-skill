"""Source objects without an independent download, discovered before rendering."""

from urllib.parse import urljoin

from .shared import source_selector


def add_structural_objects(assets, soup, source_url):
    indexed = {a.get("anchor_key") or a.get("key"): a for a in assets}
    for box in soup.select("article .c-article-box__container"):
        heading = box.select_one(".c-article-box__container-title")
        if heading is None:
            continue
        anchor = source_selector(box)
        assets.append(
            dict(
                kind="box",
                section="floating_box",
                heading=heading.get_text(" ", strip=True),
                anchor_key=anchor,
                no_binary_required=True,
            )
        )
        for image in box.select(".c-article-box__content > img[src], figure img[src]"):
            key = source_selector(image.find_parent("figure") or image)
            if key not in indexed:
                indexed[key] = dict(
                    kind="figure",
                    heading=image.get("alt"),
                    url=urljoin(source_url, image["src"]),
                    anchor_key=key,
                )
                assets.append(indexed[key])
            indexed[key].update(
                section="floating_box", parent_anchor=anchor, parent_role="box_content"
            )
    for table in soup.select(
        ".table-wrap .table-overflow > table, article table:has(> caption), .articleSection table.html-fulltext-inline-table, figure.ltx_table table.ltx_tabular, .c-article-table table"
    ):
        if table.find_parent("table") or table.find_parent(class_="table-modal"):
            continue
        owner = table.find_parent("figure", class_="table")
        if owner and source_selector(owner) in indexed:
            continue
        wrapper = (
            table.find_parent(class_=["table-wrap", "c-article-table", "ltx_table"])
            or table
        )
        key = source_selector(wrapper)
        if key in indexed:
            continue
        label = wrapper.select_one(
            ".table-wrap-title .label, .ltx_tag_table, caption .label"
        )
        caption = wrapper.select_one(".table-wrap-title .caption, caption, figcaption")
        row = dict(
            kind="table",
            section="body",
            anchor_key=key,
            no_binary_required=True,
            heading=label.get_text(" ", strip=True) if label else "",
            caption=caption.get_text(" ", strip=True) if caption else "",
        )
        box = wrapper.find_parent(class_="c-article-box__container")
        if box:
            row.update(
                section="floating_box",
                parent_anchor=source_selector(box),
                parent_role="box_content",
            )
        for idx, item in enumerate(assets):
            if item.get("parent_anchor") == key:
                assets.insert(idx, row)
                break
        else:
            assets.append(row)
        indexed[key] = row

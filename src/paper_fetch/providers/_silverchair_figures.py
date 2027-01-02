"""Reconcile the two HTML renditions of an identified Silverchair figure."""

from collections.abc import Callable
from copy import deepcopy
from typing import Any

from bs4 import Tag

from ..extraction.html.asset_fields import best_url_from_srcset
from ..extraction.html.assets.silverchair import (
    _figure_assets_from_soup_node,
    _image_is_formula_asset,
)
from ..extraction.html.shared import source_selector
from ..extraction.html.viewers import _comparison_copy, merge_viewer_children
from ..extraction.rich_text import source_ref
from ..extraction.source_ledger import current_sources
from ..extraction.source_objects import (
    mark_component,
    prepare_table,
    read_figure_caption,
)
from ..models.objects import ObjectOrigin
from ..models.segments import SourceRef
from ..reason_codes import OFFICIAL_FULL_SIZE_NOT_EXPOSED


def mark_viewer(owner: Tag, viewer: Tag) -> None:
    alternate = viewer.find("figure", recursive=False) or viewer
    owner["data-paper-fetch-alternate"] = source_ref(alternate, "reference").node_path


def reconcile_figure_viewers(body: Tag, *, caption_key=_comparison_copy) -> None:
    owners = {str(n["data-id"]): n for n in body.select(".fig-section[data-id]")}
    for viewer in body.select(".fig-modal[content-id], .fig-modal[id]"):
        owner = owners.get(str(viewer.get("content-id") or viewer.get("id")))
        if owner is None:
            continue
        mark_viewer(owner, viewer)
        figure = owner.find("figure", recursive=False) or owner
        for close in viewer.select(":scope > .close-reveal-modal"):
            close.decompose()
        for inner in viewer.select(":scope > figure"):
            inner.unwrap()
        for selector, key in (
            (":scope > .fig-caption", caption_key),
            (":scope > .graphic-wrap", _comparison_copy),
        ):
            primary, alternate = figure.select(selector), viewer.select(selector)
            if len(primary) == len(alternate) == 1 and primary[0] != alternate[0]:
                merge_viewer_children(primary[0], alternate[0], comparison_key=key)
                alternate[0].replace_with(deepcopy(primary[0]))
        merge_viewer_children(figure, viewer)
        viewer.decompose()


def prepare_figures(
    root: Tag,
    source_url: str,
    *,
    figure_key: Callable[[str, int], str] | None = None,
    caption_controls: str = "",
    report_missing_full_size: bool = False,
    single_rendition: Callable[[Tag, dict[str, str], str], None] | None = None,
    missing_rendition: Callable[[Tag, Tag, dict[str, Any]], None] | None = None,
    bind_table_graphic: Callable[[Tag, Tag, dict[str, Any]], bool] | None = None,
) -> None:
    """Read renditions at the source image and captions at the original figure."""
    sources = current_sources.get()
    assert sources is not None and sources.registry is not None
    for image in root.select("img[srcset], img[data-srcset], source[srcset]"):
        if not image.get("data-hi-res-src") and (
            high := best_url_from_srcset(
                str(image.get("data-srcset") or image.get("srcset"))
            )
        ):
            image["data-hi-res-src"] = high
    for owner in root.select(
        ".fig-section, .fig-modal, figure, .graphical-abstract .fig-graphic, .table-wrap > .fig-graphic"
    ):
        if (
            owner.parent is None
            or owner.find_parent(class_=["fig-section", "fig-modal"])
            or owner.find_parent("figure")
        ):
            continue
        if owner.find("table") is not None or owner.find_parent("table") is not None:
            continue
        owner["data-paper-fetch-object-kind"] = "figure"
        images = [
            i
            for i in owner.select("img")
            if not i.find_parent("figcaption") and not _image_is_formula_asset(i)
        ]
        if not images:
            continue
        definitions = _figure_assets_from_soup_node(owner, source_url)
        if not definitions:
            continue
        if (
            bind_table_graphic
            and len(images) == 1
            and bind_table_graphic(owner, images[0], dict(definitions[0]))
        ):
            continue
        if (
            (table := owner.find_parent(class_="table-wrap"))
            and not table.find("table")
            and len(table.select(":scope > .fig-graphic")) == 1
        ):
            prepare_table(
                table,
                source_url,
                label=table.select_one(".table-wrap-title .label"),
                captions=table.select(".table-wrap-title .caption"),
                notes=table.select(".table-wrap-foot"),
                image=images[0],
                asset=dict(definitions[0]),
            )
            continue
        region = owner.get("data-paper-fetch-object-region") or (
            "abstract"
            if owner.find_parent(class_="graphical-abstract")
            or owner.find_parent(attrs={"data-paper-fetch-section-kind": "abstract"})
            else "body"
        )
        definition = owner.find("figure", recursive=False) or owner
        ref = source_ref(definition, "definition")
        native = owner.get("data-id") or owner.get("id")
        targets = str(
            owner.get("data-paper-fetch-reference-targets") or native or ""
        ).split()
        label = owner.select_one(".fig-label")
        label_text = label.get_text(" ", strip=True) if label else ""
        if not label and (visual := owner.find_parent(class_="graphical-abstract")):
            if heading := visual.select_one(":scope > .graphical-abstract-label"):
                label_text = heading.get_text(" ", strip=True)
        caption = owner.select_one("figcaption,.graphic-bottom,.fig-caption,.caption")
        if caption and caption_controls:
            for buttons in caption.select(caption_controls):
                buttons.decompose()
        if caption and label and caption not in label.parents and caption is not label:
            if caption.select_one(".fig-label"):
                label.decompose()
            else:
                label.extract()
                label.name = "strong"
                first = caption.find("p") or caption
                first.insert(0, " ")
                first.insert(0, label)
        if caption and (repeat := caption.select_one(".fig-label")):
            repeat.name = "strong"
            if not str(repeat.next_sibling or "")[:1].isspace():
                repeat.insert_after(" ")
        for inner in owner.select(":scope > figure"):
            inner.name = "div"
        if owner.name == "figure":
            owner.name = "div"
        owner["data-paper-fetch-nonprose"] = "1"
        primary = ""
        for index, fields in enumerate(definitions):
            image = images[int(fields.get("asset_order") or index)]
            location = source_ref(image, "image")
            key = (
                figure_key(str(native or ref.node_path), index + 1)
                if figure_key
                else f"{native or ref.node_path}:image-{index + 1}"
            )
            if single_rendition and len(definitions) == 1:
                key = str(native or source_selector(owner))
                single_rendition(owner, fields, source_url)
            origins = [
                ObjectOrigin(
                    ref if not index else location, region, None, "definition"
                ),
                ObjectOrigin(location, region, None, "image"),
            ]
            if not index and (alternate := owner.get("data-paper-fetch-alternate")):
                origins.append(
                    ObjectOrigin(
                        SourceRef("primary", str(alternate), "reference"),
                        region,
                        None,
                        "reference",
                    )
                )
            row: dict[str, Any] = dict(
                fields,
                anchor_key=key,
                section=region,
                origins=origins,
                reference_targets=targets if not index else [],
                binding_status="bound",
                source_alt=image.get("alt"),
                source_href=image.get("data-src") or image.get("src"),
                caption=None,
            )
            if missing_rendition and len(images) == 1 and not fields.get("url"):
                missing_rendition(owner, image, row)
            if not fields.get("full_size_url") and report_missing_full_size:
                row["provenance"] = [OFFICIAL_FULL_SIZE_NOT_EXPOSED]
            if index:
                row.update(parent_anchor=primary, parent_role="panel")
            else:
                primary = key
                if label_text:
                    row["heading"] = label_text
                if caption:
                    cap = source_ref(caption, "caption")
                    origins.append(ObjectOrigin(cap, region, None, "caption"))
                    label_text_from_caption, row["rich_caption"] = read_figure_caption(
                        caption, cap, source_url
                    )
                    if not label_text and label_text_from_caption:
                        row["heading"] = label_text_from_caption
                    row["caption_bound"] = bool(row["rich_caption"])
                    mark_component(caption, key, "caption")
            target = (
                image.parent
                if image.parent.name == "a" and not image.parent.get_text(strip=True)
                else image
            )
            mark_component(target, key, "image" if index else "figure")
            sources.objects.append(row)

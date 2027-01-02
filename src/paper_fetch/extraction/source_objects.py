"""Bind native definitions to document objects before any download filtering."""

from __future__ import annotations

from dataclasses import replace
from typing import Any
from urllib.parse import urljoin, urlsplit

from bs4 import Tag

from ..models.objects import ObjectOrigin, PaperObject, source_anchor
from ..models.segments import (
    Link,
    ObjectEmbed,
    Paragraph,
    Segment,
    SourceRef,
    Styled,
    Text,
)
from .markdown_render.figures import FIGURE_IMAGE_SRC_ATTRS, FIGURE_LABEL_PATTERN
from .rich_text import Node, attr, read_blocks, read_container, read_inline, source_ref
from .source_ledger import DocumentSources, current_sources
from .table_grid import table_parts
from .table_parts import render_table_warning


def _inputs() -> DocumentSources:
    sources = current_sources.get()
    if sources is None or sources.registry is None:
        raise ValueError("A source object needs a document registry")
    return sources


def _declare(row: dict[str, Any]) -> PaperObject:
    sources = _inputs()
    registry = sources.registry
    assert registry is not None
    if row.get("object_id") not in registry.objects:
        registry.declare([row])
    return registry.objects[row["object_id"]]


def image_targets(node: Tag, base: str) -> dict[str, Any]:
    """Keep the publisher's alternative download locations on this specific image."""
    result: dict[str, Any] = {}
    if kind := attr(node, "data-paper-fetch-source-kind"):
        result["source_kind"] = kind
    if (
        attr(node, "data-paper-fetch-embedded-svg") == "true"
        and attr(node, "data-paper-fetch-inline-alt")
        and (color := attr(node, "data-paper-fetch-background-color"))
    ):
        result["background_color"] = color
    if (order := attr(node, "data-paper-fetch-asset-order")) or kind:
        result.update(
            image_id=attr(node, "data-paper-fetch-image-id"),
            dom_id=attr(node, "data-paper-fetch-dom-id"),
            asset_order=order,
        )
    for key in ("preview_url", "full_size_url", "download_url", "original_url"):
        if candidate := attr(node, "data-paper-fetch-" + key.replace("_", "-")):
            result[key] = urljoin(base, candidate)
    if attr(node, "data-paper-fetch-preview-accepted") == "true":
        result["preview_accepted"] = "true"
    if attr(node, "data-paper-fetch-preview-only"):
        from ..reason_codes import OFFICIAL_FULL_SIZE_NOT_EXPOSED

        result["provenance"] = [OFFICIAL_FULL_SIZE_NOT_EXPOSED]
    return result


def declare_formula_alternative(
    source: SourceRef,
    image: SourceRef,
    url: str | None,
    *,
    source_href: str = "",
    expression_path: str = "",
) -> str:
    """A publisher bitmap paired with a usable structured expression."""
    origins = [
        ObjectOrigin(source, "body", None, "definition"),
        ObjectOrigin(image, "body", None, "image"),
    ]
    if expression_path:
        origin = SourceRef(
            "subresources/main-document.html", expression_path, "expression"
        )
        origins.append(ObjectOrigin(origin, "body", None, "expression"))
    row = dict(
        kind="formula",
        formula_source="structured",
        no_binary_required=True,
        url=url,
        source_href=source_href,
        preview_url=url,
        preview_accepted="true" if url else None,
        binding_status="bound",
        origins=tuple(origins),
    )
    return _declare(row).object_id


def declare_image(
    node: Node, source: SourceRef, url: str, alt: str, *, formula: bool = False
) -> ObjectEmbed:
    ref = replace(source, role="image")
    kind = "formula" if formula else "figure"
    region = attr(node, "data-paper-fetch-object-region") or "body"
    row: dict[str, Any] = dict(
        kind=kind,
        url=url,
        section=region,
        source_alt=alt,
        origins=(ObjectOrigin(ref, region, None, "image"),),
        binding_status="bound",
    )
    if isinstance(node, Tag):
        image = node if node.name == "img" else node.find("img")
        if image:
            row.update(image_targets(image, url))
    if formula and isinstance(node, Tag):
        from .html.formula_rules import formula_image_source

        row.update(
            formula_source=attr(node, "data-paper-fetch-formula-source")
            or (attr(image, "data-paper-fetch-formula-source") if image else "")
            or formula_image_source(image or node),
            heading=attr(node, "data-paper-fetch-label") or None,
        )
        if not row.get("full_size_url"):
            row.update(preview_url=url, preview_accepted="true")
        if image and (urls := attr(image, "data-paper-fetch-formula-urls")):
            row["formula_urls"] = urls.split()
    if formula and not isinstance(node, Tag):
        from .xml_formulas import xml_formula_image_source
        from .xml_nodes import child_text

        row.update(
            formula_source=xml_formula_image_source(node),
            heading=child_text(node, "label") or None,
        )
    if native := attr(node, "id"):
        row.update(anchor_key="#" + native, reference_targets=[native])
    if isinstance(node, Tag) and (
        targets := attr(node, "data-paper-fetch-reference-targets")
    ):
        row["reference_targets"] = targets.split()
    if isinstance(node, Tag) and (cell := node.find_parent(["td", "th"])):
        table = cell.find_parent("table")
        if not (
            formula and table and table.get("data-paper-fetch-layout") == "equation"
        ):
            row.update(parent_role="table_cell")
    obj = _declare(row)
    return ObjectEmbed(ref, obj.object_id, "formula" if formula else "image")


def object_blocks(row: dict[str, Any], role: str = "") -> tuple[Segment, ...]:
    """Reference the original declaration. Never put generated Markdown back in a DOM."""
    obj = _declare(row)
    source = obj.origins[0].source
    role, _, position = role.partition(":")
    if position and role in {"caption", "note"}:
        parts = obj.rich_caption if role == "caption" else obj.notes
        field = "figure_caption" if role == "caption" else "table_note"
        first, _, end = position.partition(":")
        return tuple(
            ObjectEmbed(
                replace(parts[n].source, role=field, ordinal=n),
                obj.object_id,
                "caption" if role == "caption" else "note",
            )
            for n in range(int(first), int(end) if end else int(first) + 1)
        )
    blocks: list[Segment] = []

    def emit(name, ref=source, part_id=None):
        if not role or role == name:
            blocks.append(
                ObjectEmbed(replace(ref, role=name), obj.object_id, name, part_id)
            )

    if obj.kind == "table" and (obj.label or obj.rich_title or obj.title):
        emit("table")
    if obj.kind in {"attachment", "source_data"}:
        emit("attachment")
    if obj.kind == "box":
        emit("box")
    if obj.kind == "table" and (obj.rich_caption or obj.caption):
        emit("caption")
    if obj.kind == "table" and not obj.parts and not row.get("url"):
        ref = replace(source, role="table_warning")
        if row.get("viewer_status") == "failed" or (
            obj.table_body_status == "missing" and role in {"", "image"}
        ):
            blocks.append(Paragraph(ref, (Text(ref, "Table body unavailable."),)))
        if url := row.get("figure_page_url"):
            ref = replace(source, role="viewer_entry")
            blocks.append(
                Paragraph(
                    ref,
                    (Link(ref, url, (Text(ref, "View source table"),), obj.object_id),),
                )
            )
    for part in obj.parts:
        if role and (role != "table_body" or (position and position != part.part_id)):
            continue
        if warning := render_table_warning(part):
            ref = replace(part.source, role="table_warning")
            blocks.append(Paragraph(ref, (Text(ref, warning),)))
        if part.status != "missing":
            emit("table_body", part.source, part.part_id)
    if any(r.role == "image" for r in obj.representations):
        emit("figure" if obj.kind == "figure" else "image")
    if obj.kind != "table" and (
        obj.rich_caption or obj.caption or obj.rich_title or obj.title or obj.label
    ):
        emit("caption")
    if obj.notes:
        emit("note")
    return tuple(blocks)


def object_at(key: str, role: str = "") -> tuple[Segment, ...]:
    row = next(row for row in _inputs().objects if row.get("anchor_key") == key)
    return object_blocks(row, role)


def _definition(node: Tag, source: SourceRef, kind: str) -> dict[str, Any]:
    ref = replace(source, role="definition")
    row: dict[str, Any] = {
        "kind": kind,
        "origins": (ObjectOrigin(ref, "body", None, "definition"),),
    }
    if native := attr(node, "id"):
        row.update(anchor_key="#" + native, reference_targets=[native])
    return row


def declare_box(
    box: Tag, heading: Tag, anchor: str, label: str, title: str | None = None
) -> None:
    """The enclosing box and its visible section have one source anchor."""
    row = _definition(box, source_ref(box, "definition"), "box")
    row.update(
        section="floating_box",
        heading=label,
        title=title,
        anchor_key=anchor,
        no_binary_required=True,
        origins=tuple(replace(o, region="floating_box") for o in row["origins"]),
    )
    _declare(row)
    box["data-paper-fetch-section-kind"] = "floating_box"
    box["data-paper-fetch-source"] = heading["data-paper-fetch-source"] = anchor


def mark_component(node: Tag, key: str, role: str) -> None:
    """Read the component in place through its registered owner."""
    node["data-paper-fetch-object-key"] = key
    node["data-paper-fetch-object-role"] = role


def prepare_table(
    owner: Tag,
    source_url: str,
    *,
    label: Tag | None,
    captions: list[Tag],
    notes: list[Tag],
    image: Tag | None = None,
    asset: dict[str, Any] | None = None,
) -> None:
    """Bind one publisher table, its native grids, caption and notes, in source order."""
    sources = _inputs()
    ref = source_ref(owner, "definition")
    native = owner.get("id") or (label.parent.get("id") if label else None)
    region = attr(owner, "data-paper-fetch-object-region") or (
        "supplementary"
        if owner.find_parent(attrs={"data-paper-fetch-section-kind": "supplementary"})
        else "body"
    )
    key = str((asset or {}).get("anchor_key") or "table:" + ref.node_path)
    origins = [ObjectOrigin(ref, region, None, "definition")]
    row: dict[str, Any] = dict(
        asset or {},
        kind="table",
        section=region,
        anchor_key=key,
        origins=origins,
        reference_targets=[native] if native else [],
    )
    if label is not None:
        row["heading"] = label.get_text(" ", strip=True)
        origins.append(ObjectOrigin(source_ref(label, "label"), region, None, "label"))
        if not any(
            parent is caption for parent in label.parents for caption in captions
        ):
            mark_component(label, key, "table")
    for role, field, items in (
        ("caption", "rich_caption", captions),
        ("note", "notes", notes),
    ):
        parts: list[Segment] = []
        for node in items:
            location = source_ref(node, role)
            origins.append(ObjectOrigin(location, region, None, role))
            first = len(parts)
            parts.extend(read_blocks(node, location, source_url=source_url))
            marker = role if len(items) == 1 else f"{role}:{first}:{len(parts)}"
            mark_component(node, key, marker)
        row[field] = tuple(parts)
    row["caption_bound"] = bool(row["rich_caption"])
    for alternate in owner.select("[data-paper-fetch-alternate-table]"):
        origins.append(
            ObjectOrigin(source_ref(alternate, "alternate"), region, None, "reference")
        )
    if image is not None:
        origins.append(ObjectOrigin(source_ref(image, "image"), region, None, "image"))
        row.update(
            source_alt=image.get("alt"),
            binding_status="bound",
            table_body_status="no_structured_source",
        )
        target = (
            image.parent
            if image.parent.name == "a" and not image.parent.get_text(strip=True)
            else image
        )
        mark_component(target, key, "image")
    # A diagram and a grid can be distinct parts of the same table. Mark
    # each where it occurs so the container reader preserves their order.
    grids = (
        [owner]
        if owner.name == "table"
        else [g for g in owner.find_all("table") if g.find_parent("table") is None]
    )
    if grids:
        read_table_fields(owner, ref, source_url, row=row)
        for grid, part in zip(grids, row["parts"], strict=True):
            mark_component(grid, key, "table_body:" + part.part_id)
    elif image is None:
        return
    owner["data-paper-fetch-nonprose"] = "1"
    sources.objects.append(row)


def read_table_fields(
    node: Node, source: SourceRef, source_url: str, *, row: dict[str, Any]
) -> None:
    inputs = _inputs()
    assert inputs.registry is not None
    parts = table_parts(
        node,
        source=source,
        read_cell=lambda cell, ref: read_blocks(cell, ref, source_url=source_url),
        provider=inputs.registry.provider,
    )
    states = {p.status for p in parts}
    state = next(
        (k for k in ("missing", "unresolved", "normalized", "exact") if k in states),
        "missing",
    )
    row.update(parts=parts, table_body_status=state)
    if parts:
        row["table_render_kind"] = "structured"
        if not row.get("url"):
            row["no_binary_required"] = True


def read_table(
    node: Node, source: SourceRef, source_url: str, *, row: dict[str, Any]
) -> tuple[Segment, ...]:
    read_table_fields(node, source, source_url, row=row)
    return object_blocks(row)


def read_html_object(
    node: Tag, source: SourceRef, source_url: str
) -> tuple[Segment, ...]:
    """Embed a data table or figure. Layout tables keep their own nested content."""
    if node.name == "table":
        if node.get("data-paper-fetch-layout") == "equation":
            return read_blocks(node, source, source_url=source_url)
        row = _definition(node, source, "table")
        parent = node.find_parent(["figure", "table"])
        if parent and parent.get("data-paper-fetch-panel-group") == "tabular":
            from .html.shared import source_selector

            row.update(parent_anchor=source_selector(parent), parent_role="table_body")
        if cap := node.find("caption", recursive=False):
            row["rich_caption"] = read_blocks(
                cap,
                source_ref(cap, "caption", source.resource_id),
                source_url=source_url,
            )
        return read_table(node, source, source_url, row=row)
    if node.get("data-paper-fetch-panel-group") != "tabular" and node.select_one(
        'table:not([data-paper-fetch-layout="equation"]), '
        "[data-paper-fetch-table-key], [data-paper-fetch-object-key]"
    ):
        return read_blocks(node, source, source_url=source_url)
    return _figure(node, source, source_url)


def mark_figure_title(title: Tag, *, label: Tag | None = None) -> None:
    """Separate the printed prefix only in a publisher's explicit title field."""
    if label:
        prefix = label.get_text(strip=True)
        label.decompose()
    else:
        prefix = ""
        first = title.find(string=lambda s: s and s.strip())
        if first is not None and (match := FIGURE_LABEL_PATTERN.match(str(first))):
            prefix = first[: match.start(2)].strip()
            first.replace_with(match[2])
    if prefix and not prefix.endswith((".", ":")):
        tail = title.find(string=lambda s: s and s.strip())
        if tail is not None and tail.lstrip().startswith((".", ":")):
            prefix += tail.lstrip()[0]
            tail.replace_with(tail.lstrip()[1:].lstrip())
    title["data-paper-fetch-figure-title"] = prefix


def read_figure_caption(
    caption: Tag, ref: SourceRef, source_url: str
) -> tuple[str, tuple[Segment, ...]]:
    """Keep a figure's displayed label, punctuation and inline caption contents."""
    parts = read_blocks(caption, ref, source_url=source_url)
    if not parts:
        return "", ()
    original = caption.get_text(" ", strip=True)
    match = FIGURE_LABEL_PATTERN.match(original)
    if not match:
        return "", parts
    label = original[: match.start(2)].rstrip()
    first = parts[0]
    if (
        isinstance(first, Paragraph)
        and first.content
        and isinstance(start := first.content[0], Text)
        and (prefix := FIGURE_LABEL_PATTERN.match(start.value))
    ):
        stop = len(start.value[: prefix.start(2)].rstrip())
        tail = start.value[stop:]
        parts = (
            replace(
                first,
                content=(
                    Styled(
                        start.source,
                        "strong",
                        (replace(start, value=start.value[:stop]),),
                    ),
                    *((replace(start, value=tail),) if tail else ()),
                    *first.content[1:],
                ),
            ),
            *parts[1:],
        )
    return label, parts


def _figure(node: Tag, source: SourceRef, source_url: str) -> tuple[Segment, ...]:
    from .html.formula_rules import looks_like_formula_image
    from .html.shared import source_selector

    row = _definition(
        node, source, attr(node, "data-paper-fetch-object-kind") or "figure"
    )
    scope = node.find_parent(attrs={"data-paper-fetch-section-kind": True})
    region = attr(node, "data-paper-fetch-object-region") or (
        "supplementary"
        if scope and scope.get("data-paper-fetch-section-kind") == "supplementary"
        else "body"
    )
    if region != "body":
        row.update(
            section=region,
            origins=tuple(replace(o, region=region) for o in row["origins"]),
        )
    row.setdefault("anchor_key", source_selector(node))
    group = node.has_attr("data-paper-fetch-panel-group")
    if group or node.has_attr("data-paper-fetch-parent-anchor"):
        row["anchor_key"] = source_selector(node)
    if parent := attr(node, "data-paper-fetch-parent-anchor"):
        row.update(parent_anchor=parent, parent_role="panel")
    if targets := attr(node, "data-paper-fetch-reference-targets"):
        row["reference_targets"] = targets.split()
    viewer = attr(node, "data-paper-fetch-viewer-url")
    path = attr(node, "data-paper-fetch-viewer-path")
    if not viewer:
        # The direct control belongs to this figure, never to its nested panels.
        from .html.assets.dom import FIGURE_PAGE_HINTS
        from .html.assets.figures import _direct_image_link

        controls = [
            a
            for a in node.find_all("a", href=True, recursive=False)
            if a.get_text(" ", strip=True).casefold() in FIGURE_PAGE_HINTS
            and not a.find("img")
            and not _direct_image_link(a["href"])
            and urlsplit(urljoin(source_url, a["href"])).scheme in {"http", "https"}
            and not a["href"].startswith("#")
        ]
        if len(controls) == 1:
            viewer = urljoin(source_url, controls[0]["href"])
            path = source_ref(controls[0], "viewer_entry", source.resource_id).node_path
    if viewer:
        row["figure_page_url"] = viewer
        if path:
            entry = SourceRef(source.resource_id, path, "viewer_entry")
            row["origins"] = (
                *row["origins"],
                ObjectOrigin(entry, region, None, "viewer_entry"),
            )
    if label := attr(node, "data-paper-fetch-label"):
        row["heading"] = label
    if title := attr(node, "data-paper-fetch-title"):
        row["title"] = title
    rules = _inputs().html_rules
    captions = node.select(rules.figure_captions if rules else "figcaption")
    owned = [
        c
        for c in captions
        if c.find_parent("figure") is node
        and not any(any(p is a for a in captions) for p in c.parents)
    ]
    tabular = node.get("data-paper-fetch-panel-group") == "tabular"
    images = [
        i
        for i in node.select("img")
        if i.find_parent(["figure", "table"] if tabular else "figure") is node
        and (
            i.get("data-paper-fetch-inline-src")
            or i.get("data-paper-fetch-source-kind")
            or (
                not looks_like_formula_image(i)
                and i.find_parent(["figure", "li", "td", "th"]) is node
                and (
                    (container := i.find_parent(["figure", "p"])) is node
                    or not container.get_text(strip=True)
                )
            )
        )
        and not any(any(p is c for c in owned) for p in i.parents)
    ]
    if not owned and not images and not row.get("figure_page_url") and not group:
        return read_blocks(node, source, source_url=source_url)
    definitions: list[tuple[SourceRef, dict[str, Any]]] = []
    for image in images:
        src = next((attr(image, k) for k in FIGURE_IMAGE_SRC_ATTRS if image.get(k)), "")
        if not src and attr(image, "data-paper-fetch-source-placeholder") != "true":
            continue
        location = source_ref(image, "image", source.resource_id)
        origin = ObjectOrigin(location, region, None, "image")
        detail: dict[str, Any] = dict(
            url=urljoin(source_url, src) if src else "",
            source_alt=attr(image, "data-paper-fetch-inline-alt") or attr(image, "alt"),
            binding_status="bound",
        )
        detail.update(image_targets(image, source_url))
        for field in ("source_asset_format", "source_filename", "dom_id"):
            if value := attr(image, "data-paper-fetch-" + field.replace("_", "-")):
                detail[field] = value
        if (tabular or len(images) > 1) and (panel := attr(image, "id")):
            aliases = (
                [*row.get("reference_targets", ())]
                if not group and not definitions
                else []
            )
            detail.setdefault("image_id", panel)
            detail.setdefault("dom_id", attr(node, "id"))
            detail.update(
                anchor_key="#" + panel,
                reference_targets=list(dict.fromkeys((*aliases, panel))),
            )
        if group:
            detail.update(heading=row.get("heading"), anchor_key=source_selector(image))
        if not definitions and not group:
            row.update(**detail, origins=(*row["origins"], origin))
            definition = row
        else:
            definition = dict(
                kind="figure",
                section=region,
                origins=(origin,),
                parent_anchor=source_anchor(row),
                parent_role="panel",
                **detail,
            )
        definitions.append((location, definition))
    if not definitions or group:
        row["no_binary_required"] = True
    # Interleaved (image, figcaption) siblings give each panel a caption.
    # A shared caption after a row of images belongs to the whole figure.
    paired = (
        not group
        and len(owned) > 1
        and len(owned) == len(definitions) == len(images)
        and all(
            previous is image
            or (previous is not None and previous.find("img") is image)
            for image, caption in zip(images, owned, strict=True)
            for previous in (caption.find_previous_sibling(),)
        )
    )
    ranges = {}
    for index, caption in enumerate(owned):
        ref = source_ref(caption, "caption", source.resource_id)
        target = definitions[index][1] if paired else row
        title_ref = None
        if title_node := caption.select_one(":scope > [data-paper-fetch-figure-title]"):
            title_ref = source_ref(title_node, "figure_title", source.resource_id)
            if label := attr(title_node, "data-paper-fetch-figure-title"):
                target["heading"] = label
            target["rich_title"] = read_inline(
                title_node, title_ref, source_url=source_url
            )
            title_node.extract()
            parts = read_blocks(caption, ref, source_url=source_url)
        else:
            label, parts = read_figure_caption(caption, ref, source_url)
            if label:
                target.setdefault("heading", label)
        if not parts and not title_ref:
            continue
        existing = target.get("rich_caption", ())
        target.update(rich_caption=(*existing, *parts), caption_bound=True)
        ranges[ref.node_path] = (
            target,
            title_ref,
            range(len(existing), len(existing) + len(parts)),
        )
    _declare(row)
    components: dict[str, tuple[Segment, ...]] = {}
    for path, (target, title_ref, indices) in ranges.items():
        obj = _declare(target)
        embeds: list[Segment] = []
        if title_ref:
            embeds.append(ObjectEmbed(title_ref, obj.object_id, "caption"))
        embeds.extend(
            ObjectEmbed(
                replace(obj.rich_caption[n].source, role="figure_caption", ordinal=n),
                obj.object_id,
                "caption",
            )
            for n in indices
        )
        components[path] = tuple(embeds)
    for location, definition in definitions:
        image_obj = _declare(definition)
        components[location.node_path] = (
            ObjectEmbed(location, image_obj.object_id, "figure"),
        )
    blocks: list[Segment] = []
    read_container(
        node, blocks, source=source, source_url=source_url, components=components
    )
    return tuple(blocks)

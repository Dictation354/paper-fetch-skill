"""Check visible HTML object fields against their original owning elements."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from copy import deepcopy
from urllib.parse import urljoin

from bs4 import Tag

from paper_fetch.extraction.source_ledger import Resource
from paper_fetch.models.objects import ObjectRegistry, PaperObject
from paper_fetch.models.segments import (
    MathInline,
    ObjectEmbed,
    Paragraph,
    Segment,
    walk_content,
)
from paper_fetch.workflow.acceptance.source_coverage import security_edit_matches

from .fidelity import Checks
from .inline_fidelity import (
    Event,
    Node,
    XmlTargets,
    check_content,
    markdown_events,
    model_events,
    normalized,
    source_events,
)
from .mdpi_facts import caption_events


def _caption_image(caption: Tag) -> Tag | None:
    """An interleaved series of image/caption pairs identifies individual panels."""
    siblings = caption.parent.find_all("figcaption", recursive=False)
    if len(siblings) < 2:
        return None
    image = None
    for part in siblings:
        prev = part.find_previous_sibling()
        if prev is None or prev.name == "figcaption":
            return None
        images = [prev] if prev.name == "img" else prev.find_all("img")
        if len(images) != 1:
            return None
        if part is caption:
            image = images[0]
    return image


def _fields(node: Tag, provider: str) -> Iterator[tuple[Tag, str, str, Tag]]:
    """Discriminate components by immediate source owner, including control siblings."""
    classes = set(node.get("class", ()))
    owner = node.parent
    if owner is None:
        return
    if (
        provider == "springer"
        and node.name == "a"
        and node.has_attr("href")
        and (
            node.get("data-test") == "supp-info-link"
            or node.has_attr("data-supp-info-image")
        )
        and node.find_parent(class_="c-article-supplementary__item")
    ):
        yield node, "figure", "title", node
    elif (
        provider == "mdpi"
        and "html-fig_description" in classes
        and owner.css.match(".html-fig-wrap")
    ):
        yield owner, "figure", "caption", node
    elif (
        provider == "mdpi"
        and "html-table_wrap_discription" in classes
        and owner.css.match(".html-table-wrap")
    ):
        yield owner, "table", "title", node
    elif provider == "mdpi" and "html-table_foot" in classes:
        if table := node.find_parent(class_=["html-table_show", "html-table-wrap"]):
            yield table, "table", "notes", node
    elif (
        provider == "springer"
        and owner.css.match(".c-article-supplementary__item")
        and (node.name == "p" or "c-article-supplementary__description" in classes)
        and (
            entry := owner.select_one(
                ":scope > h3 > a:is([data-test=supp-info-link],[data-supp-info-image])[href]"
            )
        )
    ):
        yield entry, "figure", "caption", node
    elif node.name == "caption" and owner.name == "table":
        if owner.css.match(".table-wrap > :is(.table-modal,.table-overflow) > table"):
            owner = owner.find_parent(class_="table-wrap")
        yield owner, "table", "caption", node
    elif (
        "captions" in classes
        and owner.css.match(".tables")
        and owner.select_one(":scope > .groups > table")
    ):
        if label := node.select_one("p > .label:first-child"):
            yield owner, "table", "label", label
        yield owner, "table", "caption", node
    elif (
        provider == "elsevier"
        and "captions" in classes
        and (
            figure := node.find_parent(["figure", "div"], class_="figure")
            or node.find_parent("figure")
        )
    ):
        yield figure, "figure", "caption", node
    elif "legend" in classes and owner.css.match(".tables"):
        yield owner, "table", "notes", node
    elif node.name == "dd" and owner.css.match(".tables > dl.footnotes"):
        yield owner.parent, "table", "notes", node
    elif "figcaption" in classes and owner.css.match(".figure.figure-full"):
        yield (
            owner,
            "table" if "table" in owner.get("class", ()) else "figure",
            "caption",
            node,
        )
    elif "article-table-caption" in classes and owner.css.match(
        ".article-table-content"
    ):
        yield owner, "table", "title", node
    elif "article-section__table-footnotes" in classes and owner.css.match(
        ".article-table-content"
    ):
        yield owner, "table", "notes", node
    elif "tableWrapLabel" in classes and owner.css.match(".tableWrap"):
        yield owner, "table", "label", node
    elif "tableWrapCaption" in classes and owner.css.match(".tableWrap"):
        yield owner, "table", "caption", node
    elif (
        node.name == "p"
        and "citation" not in classes
        and owner.css.match(".figure-text-wrapper")
    ):
        if figure := node.find_parent("figure"):
            yield figure, "figure", "caption", node
    elif "short-legend" in classes and owner.css.match(".figureView"):
        yield owner, "figure", "caption", node
    elif "long-desc-content" in classes and (
        figure := node.find_parent(class_="figureView")
    ):
        yield figure, "figure", "caption", node
    elif (
        "captionText" in classes
        or (
            node.name == "p"
            and "fulltext" in classes
            and not node.find(class_="captionText")
        )
    ) and (table := node.find_parent(class_="tableCaption")):
        if table.parent and table.parent.css.match(".tableView"):
            yield table.parent, "table", "title", node
    elif "table-wrap-title" in classes:
        for part in node.select(":scope > .label, :scope > .caption"):
            yield (
                owner,
                "table",
                "label" if part.css.match(".label") else "caption",
                part,
            )
    elif classes & {"table-note", "table-wrap-foot"} and owner.css.match(
        ".table-wrap > .table-modal"
    ):
        yield owner.parent, "table", "note", node
    elif "table-wrap-foot" in classes:
        yield owner, "table", "note", node
    elif "table-caption-container" in classes:
        if (group := node.find_next_sibling()) and group.find("table"):
            for part in node.find_all(["p", "h5"], recursive=False):
                yield group, "table", "caption" if part.name == "p" else "label", part
    elif "tabFoot" in classes and (group := node.find_parent(class_="table-container")):
        if not group.find("table"):
            group = group.find_previous_sibling(class_="table-container")
        if group:
            yield group, "table", "note", node
    elif "caption" in classes and owner.css.match(".table-wrap-ada, .array"):
        for part in node.select(":scope > .label, :scope > p"):
            yield (
                owner,
                "table",
                "label" if part.css.match(".label") else "caption",
                part,
            )
    elif "boxout" in classes and node.name == "div" and node.get("id"):
        table = node.find("table", recursive=False)
        if table and table.get("data-toolbar-link") == node["id"]:
            if heading := table.find_previous_sibling("p"):
                yield node, "table", "caption", heading
    elif "tableTitle" in classes and owner.css.match(".figure.table_new"):
        yield owner, "table", "caption", node
    elif "figure_caption" in classes and (
        figure := node.find_parent(class_="_figclass")
    ):
        for part in node.find_all("div", recursive=False):
            yield figure, "figure", "caption", part
    elif "fig-caption" in classes and owner.css.match(".graphic-bottom"):
        if figure := owner.find_parent(class_=["fig-section", "fig-modal"]):
            yield figure, "figure", "caption", node
    elif (
        provider == "rsc"
        and "graphic-caption" in classes
        and node.css.match(".article-section-wrapper > .fig-graphic[id] + .caption")
    ):
        yield node.find_previous_sibling(), "figure", "caption", node
    elif "caption" in classes and owner.css.match(
        ".fig-ada, .figure, .fig-section, .fig-modal"
    ):
        yield owner, "figure", "caption", node
    elif (
        provider == "arxiv"
        and "ltx_caption" in classes
        and node.select_one(":scope > .ltx_tag_block")
        and (panel := node.find_parent("p", class_="ltx_figure_panel"))
    ):
        yield panel, "table", "title", node
    elif node.name == "figcaption" and (figure := node.find_parent("figure")):
        if provider == "science" and (field := node.select_one(":scope > .caption")):
            yield figure, "figure", "title", field
            for part in node.select(":scope > .notes > div"):
                yield figure, "figure", "caption", part
        elif provider == "springer" and (
            field := node.select_one(
                ":scope > [data-test=figure-caption-text], :scope > .c-article-section__figure-caption, "
                ":scope > b:first-child, :scope > strong:first-child"
            )
        ):
            yield figure, "figure", "title", field
        elif (
            provider == "arxiv"
            and (marker := node.select_one(":scope > .ltx_tag_table"))
            and re.fullmatch(r"\([a-z]\)", marker.get_text(strip=True))
        ):
            if figure.css.match(".ltx_figure_panel"):
                figure = figure.find_parent("figure", class_="ltx_table") or figure
            yield figure, "table", "caption", node
        elif (
            "ltx_table" in figure.get("class", ())
            or node.select_one(".ltx_tag_table")
            or (
                node.select_one(".ltx_tag_figure")
                and len(figure.select(":scope > table.ltx_tabular")) == 1
                and not (
                    figure.select_one(":scope > table.ltx_tabular th")
                    and figure.select_one(":scope > table.ltx_tabular :is(img, object)")
                )
            )
        ):
            if (
                provider == "arxiv"
                and len(figure.select(":scope > figcaption > .ltx_tag_table")) > 1
            ):
                row = (
                    node.find_next_sibling()
                    if figure.find(recursive=False).name == "figcaption"
                    else node.find_previous_sibling()
                )
                if row and row.css.match(".ltx_flex_figure"):
                    figure = row
            yield figure, "table", "title", node
        elif (
            (panel := node.find_previous_sibling())
            and "ltx_flex_figure" in panel.get("class", ())
            and len(panel.find_all("img")) == 1
            and len(figure.select(":scope > figcaption > .ltx_tag_figure")) > 1
        ):
            yield panel, "figure", "caption", node
        elif (outer := figure.find_parent("figure")) and outer.get("data-toolbar-link"):
            figure = outer
            # The caption ends before the named IOP download controls.
            for part in node.select(":scope > div:has(p)"):
                yield figure, "figure", "caption", part
        elif image := _caption_image(node):
            yield image, "figure", "caption", node
        elif node.select_one(":scope > .caption + .notes"):
            yield figure, "figure", "caption", node.select_one(":scope > .caption")
            for part in node.select(":scope > .notes > div"):
                yield figure, "figure", "caption", part
        else:
            yield figure, "figure", "caption", node


def _inside(path: str, parent: str) -> bool:
    return path == parent or path.startswith(parent + "/")


def _field_uses(obj: PaperObject):
    for role, blocks in (
        ("title", obj.rich_title),
        ("caption", obj.rich_caption),
        ("table_note", obj.notes),
    ):
        if blocks:
            yield role, None, blocks
    for part in obj.parts:
        for group in part.groups:
            for row in group.rows:
                for cell in row:
                    yield "table_cell", cell.source, cell.content


def check_object_media(
    checks: Checks,
    resource: Resource,
    nodes: Mapping[str, Node],
    registry: ObjectRegistry,
) -> set[str]:
    """Bind selected in-field media to individual source occurrences, even for equal URLs."""
    rank = {path: i for i, path in enumerate(nodes)}
    embedded: set[str] = set()
    for parent in registry.objects.values():
        for owner_role, cell, field in _field_uses(parent):
            previous = -1
            for item in walk_content(field):
                if isinstance(item, MathInline) and item.formula_object_id:
                    oid, role = item.formula_object_id, "structured_markdown"
                elif isinstance(item, ObjectEmbed) and item.role in {
                    "image",
                    "figure",
                    "formula",
                }:
                    oid, role = item.object_id, "image"
                elif isinstance(item, ObjectEmbed) and item.role == "table_body":
                    oid, role = item.object_id, "table_body"
                else:
                    continue
                ref = item.source
                if ref.resource_id != resource.resource_id:
                    continue
                path = ref.node_path
                target = registry.objects.get(oid)
                where = resource.resource_id + path
                if target is None:
                    checks.issue("G3", "object_missing", where, parent.object_id)
                    continue
                bound = (
                    target.parent_object_id == parent.object_id
                    and target.parent_role == owner_role
                )
                checks.check(
                    "G4",
                    bound,
                    "object_binding_unresolved",
                    where,
                    parent.object_id,
                )
                if role == "table_body":
                    continue
                same_origin = any(
                    o.source.resource_id == ref.resource_id
                    and o.source.node_path == path
                    for o in target.origins
                )
                index = rank.get(path, -1)
                located = (
                    index >= 0
                    and index > previous
                    and same_origin
                    and (
                        not cell
                        or (
                            ref.resource_id == cell.resource_id
                            and _inside(path, cell.node_path)
                        )
                    )
                )
                checks.check(
                    "G4",
                    located,
                    "object_binding_unresolved",
                    where,
                    parent.object_id,
                )
                previous = index
                selected = [
                    r for r in target.representations if r.selected and r.role == role
                ]
                checks.check(
                    "G3", len(selected) == 1, "representation_missing", where, oid
                )
                if bound and located and len(selected) == 1:
                    embedded.add(oid)
                raw = nodes.get(path)
                if role == "image" and len(selected) == 1 and isinstance(raw, Tag):
                    image = raw if raw.name == "img" else raw.find("img")
                    if image is not None and (
                        src := image.get("data-src") or image.get("src")
                    ):
                        locator = selected[0].source_locator
                        checks.check(
                            "G4",
                            any(
                                security_edit_matches(original, locator[k])
                                for k in ("url", "source_href", "preview_url")
                                if locator.get(k)
                                for original in (
                                    str(src),
                                    urljoin(resource.url, str(src)),
                                )
                            ),
                            "object_binding_unresolved",
                            where,
                            oid,
                        )
    return embedded


def _component_events(
    parts: tuple[Segment, ...], nodes: Mapping[str, Node], path: str
) -> Iterator[Event]:
    last_caption = None
    for part in parts:
        position = part.source.node_path
        if path and not _inside(position, path):
            continue
        raw = nodes.get(position)
        if isinstance(part, ObjectEmbed) and isinstance(raw, Tag):
            if part.role == "figure" and raw.name == "img":
                yield "image", part
                continue
            if part.role == "caption":
                caption = (
                    raw if raw.name == "figcaption" else raw.find_parent("figcaption")
                )
                if caption and caption.find_parent("figcaption"):
                    if caption is not last_caption:
                        yield "caption", id(caption)
                    last_caption = caption
                    continue
        if (
            isinstance(part, Paragraph)
            and isinstance(raw, Tag)
            and (raw.name != "p" or position == path)
        ):
            yield from model_events(part.content)
        else:
            yield from model_events([part])


def _caption_label(owner: Tag, part: Tag) -> Tag | None:
    if "captions" in part.get("class", ()):
        return part.select_one("p > .label:first-child")
    if label := part.select_one(
        ":scope > .fig-label, :scope > .heading, :scope > .label, :scope > .ltx_tag_figure"
    ):
        return label
    if (
        part.name == "figcaption"
        and part.parent is owner
        and owner.css.match("figure.ltx_float.ltx_lstlisting")
    ):
        return part.select_one(":scope > .ltx_tag_float")
    if owner.css.match(".fig-section, .fig-modal"):
        return part.parent.select_one(":scope > .fig-label")
    if part.name == "figcaption":
        return owner.select_one(":scope > .fig-label") or owner.parent.select_one(
            ":scope > header > .label"
        )
    return None


def _labelled_caption(
    checks: Checks,
    location: str,
    target: str,
    owner: Tag,
    part: Tag,
    expected: tuple[Event, ...],
    actual: tuple[Event, ...],
) -> tuple[tuple[Event, ...], tuple[Event, ...]]:
    # A printed number can sit beside the caption, or inside its first
    # paragraph. Compare that number before checking the caption itself.
    label = _caption_label(owner, part)
    start = 1 if actual and actual[0][0] == "p" else 0
    marker = actual[start : start + 3]
    if len(marker) != 3 or [kind for kind, _ in marker] != [
        "strong",
        "text",
        "/strong",
    ]:
        if label and label.parent is not part:
            checks.issue("G4", "figure_label_mismatch", location, target)
        return expected, actual
    printed = 1 if expected and expected[0][0] == "p" else 0
    first = expected[printed] if printed < len(expected) else ("", "")
    if label is not None:
        value = " ".join(label.get_text().split())
    elif first[0] == "text" and (
        number := re.match(
            r"^(?:Figure|Fig\.?)\s+[A-Za-z]?\d+[A-Za-z]?[.:]?(?=\s|$)", first[1], re.I
        )
    ):
        value = number[0]
    else:
        return expected, actual
    checks.check(
        "G4", marker[1] == ("text", value), "figure_label_mismatch", location, target
    )
    actual = normalized((*actual[:start], *actual[start + 3 :]))
    if (label is None or part in label.parents) and first[0] == "text":
        expected = normalized(
            (
                *expected[:printed],
                ("text", first[1].removeprefix(value)),
                *expected[printed + 1 :],
            )
        )
    return expected, actual


def check_object_fields(
    checks: Checks,
    resource: Resource,
    nodes: Mapping[str, Node],
    registry: ObjectRegistry | None,
    targets: XmlTargets,
) -> set[str]:
    """Check each native field and keep its descendants out of the body comparison."""
    if resource.kind != "html" or registry is None:
        return set()
    paths = {id(n): path for path, n in nodes.items()}
    owners: dict[str, PaperObject] = {}
    for entry in registry.objects.values():
        if entry.kind not in {"table", "figure", "figure_panel"}:
            continue
        for origin in entry.origins:
            source = origin.source
            if source.resource_id == resource.resource_id and (
                origin.role in {"definition", "reference", "image"}
                or registry.provider == "mdpi"
                and origin.role == "viewer"
            ):
                owners[source.node_path] = entry
    claimed = set()
    for node in nodes.values():
        if not isinstance(node, Tag):
            continue
        for owner, kind, role, part in _fields(node, registry.provider):
            path = paths.get(id(part))
            if not path or not part:
                continue
            obj = owners.get(paths.get(id(owner), ""))
            if obj is None or (
                obj.kind != kind
                and not (
                    obj.kind == "figure_panel"
                    and owner.name == "img"
                    and kind == "figure"
                )
            ):
                continue
            target = f"{obj.object_id}.{role}"
            claimed.add(path)
            claimed.update(paths[id(n)] for n in part.find_all(True) if id(n) in paths)
            location = resource.resource_id + path
            label = None
            if owner.css.match(".figure.figure-full") and (
                printed := part.select_one(":scope > .title")
            ):
                checks.check(
                    "G4",
                    printed.get_text(" ", strip=True) == (obj.label or ""),
                    "figure_label_mismatch",
                    location,
                    target,
                )
            if kind == "table":
                label = part if role == "label" else part.select_one(".FigText")
                if role == "title":
                    label = part.select_one(
                        ".captionLabel, .table-caption__label, .ltx_tag_table, .ltx_tag_figure, .ltx_tag_block"
                    )
                if role == "title" and owner.css.match(".html-table-wrap"):
                    label = part.select_one(":scope > b:first-child")
                if owner.get("id") and "boxout" in owner.get("class", ()):
                    label = part.find("b", id=owner["id"] + "-label")
                if label:
                    checks.check(
                        "G4",
                        " ".join(label.get_text().split()) == obj.label
                        if set(label.get("class", ()))
                        & {
                            "tableWrapLabel",
                            "table-caption__label",
                            "ltx_tag_table",
                            "ltx_tag_figure",
                            "ltx_tag_block",
                        }
                        else " ".join(label.stripped_strings) == obj.label,
                        "table_label_mismatch",
                        location,
                        target,
                    )
            if role == "label":
                continue
            if role == "title":
                if kind == "figure" and registry.provider in {"science", "springer"}:
                    prefix = part.select_one(":scope > .heading")
                    value = part.get_text().strip()
                    printed_label = ""
                    if prefix is not None:
                        printed_label = prefix.get_text().strip()
                        if value[len(printed_label) :].startswith((".", ":")):
                            printed_label += value[len(printed_label)]
                    elif registry.provider == "springer" and (
                        number := re.match(
                            r"(?:(?:Extended Data|Supplementary)\s+)?Fig(?:ure)?\.?\s*[a-z]?\d+[a-z]?\b[.:]?",
                            value,
                            re.I,
                        )
                    ):
                        printed_label = number[0]
                    checks.check(
                        "G4",
                        printed_label == (obj.label or ""),
                        "figure_label_mismatch",
                        location,
                        target,
                    )
                    if printed_label:
                        part = deepcopy(part)
                        rest = len(printed_label)
                        for chunk in list(part.strings):
                            if not rest:
                                break
                            raw = chunk.lstrip()
                            chunk.replace_with(raw[rest:])
                            rest = max(0, rest - len(raw))
                if notes := part.select(".ltx_role_footnotetext .ltx_note_content"):
                    checks.check(
                        "G4",
                        len(notes) == len(obj.notes),
                        "block_boundary_lost",
                        location,
                        target,
                    )
                    for original, bound_note in zip(notes, obj.notes, strict=False):
                        ref = paths[id(original)]
                        checks.check(
                            "G4",
                            bound_note.source.node_path == ref,
                            "section_owner_mismatch",
                            resource.resource_id + ref,
                            obj.object_id,
                        )
                        clean = deepcopy(original)
                        for control in clean.select(
                            ".ltx_note_mark,.ltx_tag_note,.ltx_note_type"
                        ):
                            control.decompose()
                        check_content(
                            checks,
                            resource.resource_id + ref,
                            obj.object_id + ".notes",
                            source_events(clean, resource.url, targets=targets),
                            model_events(
                                bound_note.content
                                if isinstance(bound_note, Paragraph)
                                else (bound_note,)
                            ),
                            source_url=resource.url,
                        )
                    part = deepcopy(part)
                    for note in part.select(".ltx_role_footnotetext"):
                        note.decompose()
                    label = part.select_one(".ltx_tag_table")
                events = source_events(part, resource.url, omit=label, targets=targets)
                if (
                    kind == "figure"
                    and part.name in {"strong", "b"}
                    and part.get_text(strip=True)
                ):
                    events = iter([("strong", ""), *events, ("/strong", "")])
                if registry.provider == "mdpi" and kind == "table":
                    events = caption_events(
                        checks, part, events, obj.rich_title, paths, target
                    )
                check_content(
                    checks,
                    location,
                    target,
                    events,
                    model_events(obj.rich_title),
                    source_url=resource.url,
                )
                continue
            fields = obj.rich_caption if role == "caption" else obj.notes
            mirror = (
                kind == "figure" and owner.find_parent(class_="fig-modal") is not None
            )
            if owner.css.match(".fig-modal"):
                mirror = True
            # In the earlier Silverchair template the number and caption
            # sit together under graphic-bottom, beside the viewer controls.
            component = path
            if kind == "figure" and part.parent.css.match(".graphic-bottom"):
                component = paths[id(part.parent)]
            if kind == "figure" and owner.css.match(".fig-section, .fig-modal"):
                if (outer := owner.select_one(":scope > .fig-label")) is not None:
                    # ACS displays a label above the graphic and a separate
                    # punctuated number at the start of the caption.
                    checks.check(
                        "G4",
                        obj.label == outer.get_text(" ", strip=True),
                        "figure_label_mismatch",
                        location,
                        target,
                    )
            omit = label
            if (
                registry.provider == "cambridge"
                and kind == "figure"
                and role == "caption"
            ):
                from .cambridge import citation_hints

                omit = citation_hints(part)
            expected = normalized(
                source_events(part, resource.url, omit=omit, targets=targets)
            )
            if (
                kind == "table"
                and role == "caption"
                and part.css.match("figure.ltx_table.ltx_figure_panel > figcaption")
            ):
                panel = deepcopy(part)
                panel.select_one(".ltx_tag_table").name = "strong"
                expected = normalized(
                    source_events(panel, resource.url, targets=targets)
                )
            if part.css.match(".table-wrap > .table-modal > table > caption"):
                # A duplicate caption may use the in-page occurrence only
                # when both unmodified fields have the same inline evidence.
                for original in owner.select(
                    ":scope > .table-wrap-title .caption, :scope > .table-overflow > table > caption"
                ):
                    if expected == normalized(
                        source_events(original, resource.url, targets=targets)
                    ):
                        component = paths[id(original)]
                        break
            actual = normalized(
                _component_events(fields, nodes, "" if mirror else component)
            )
            if role == "notes" and part.name == "dd":
                marker = part.find_previous_sibling()
                if marker and marker.name == "dt":
                    expected = normalized(
                        (
                            *source_events(marker, resource.url, targets=targets),
                            ("text", " "),
                            *expected,
                        )
                    )
            if owner.css.match(".figure.figure-full") and "$" in part.get_text():
                # Xplore embeds raw dollar-delimited TeX in plain caption text.
                expected = normalized(
                    ("caption_tex", text)
                    if event == "math" and isinstance(text, str)
                    else (event, text)
                    for key, value in expected
                    for event, text in (
                        markdown_events(value)
                        if key == "text" and "$" in value
                        else [(key, value)]
                    )
                )
                actual = normalized(
                    ("caption_tex", v.latex)
                    if k == "math"
                    and isinstance(v, MathInline)
                    and v.source.node_path == path
                    else (k, v)
                    for k, v in actual
                )
            if kind == "figure":
                if registry.provider == "oxfordacademic" and role == "caption":
                    # For a missing image the printed number may carry the
                    # publisher's viewer. Verify the link before its label.
                    blank = owner.select(
                        'figure > img.content-image[src=""][data-path-from-xml]'
                    )
                    if len(blank) == 1:
                        links = [
                            urljoin(resource.url, a["href"])
                            for a in owner.select(
                                ".figure-button-wrap a.fig-view-orig[href]"
                            )
                            if a.get("data-path-from-xml")
                            == blank[0]["data-path-from-xml"]
                        ]
                        if len(links) == 1:
                            checks.check(
                                "G4",
                                actual[:1] == (("a", links[0]),)
                                and actual[4:5] == (("/a", ""),),
                                "reference_target_mismatch",
                                location,
                                target,
                            )
                            if (
                                actual
                                and actual[0][0] == "a"
                                and actual[4:5] == (("/a", ""),)
                            ):
                                actual = (*actual[1:4], *actual[5:])
                expected, actual = _labelled_caption(
                    checks, location, target, owner, part, expected, actual
                )
                if registry.provider == "mdpi" and role == "caption":
                    expected = caption_events(
                        checks, part, expected, fields, paths, target
                    )
            check_content(
                checks, location, target, expected, actual, source_url=resource.url
            )
    return claimed

"""Elsevier XML-specific Markdown rendering helpers."""

from __future__ import annotations

import copy
import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from typing import Any

from ..extraction.markdown_render import MarkdownList, render_list
from ..models import Section
from ..models.render import render_section
from ._article_markdown_common import (
    add_figure_once,
    child_text,
    fallback_table_heading,
    first_child,
    first_descendant,
    normalize_text,
    path_relative_to,
    render_inline_text,
    xml_local_name,
)
from ._article_markdown_elsevier_tables import (
    add_elsevier_table_once,
    extract_elsevier_table_footnotes,
    paragraph_mentions_table,
    render_elsevier_table_results,
    resolve_elsevier_table_key,
    resolve_elsevier_table_locator,
    should_render_elsevier_table_entry,
)
from ._article_markdown_math import FormulaRenderResult, render_display_formula_result
from ._elsevier_objects import (
    build_elsevier_object_index,
    elsevier_formula_locators,
    resolve_elsevier_formula_locator,
)
from ._elsevier_xml_rules import (
    ELSEVIER_IMAGE_ASSET_TYPES,
    combine_elsevier_section_title,
    get_elsevier_element_rule,
    infer_elsevier_asset_group_key,
)

ELSEVIER_BLOCK_LOCAL_NAMES = {
    "display",
    "figure",
    "table",
    "e-component",
    "formula",
    "list",
}


def resolve_elsevier_asset_link(
    markdown_path: Path, asset: Mapping[str, Any] | None
) -> str:
    if asset and asset.get("path"):
        return path_relative_to(markdown_path.parent, str(asset["path"]))
    if asset and asset.get("source_url"):
        return normalize_text(str(asset["source_url"]))
    return ""


def classify_elsevier_display_block(element: ET.Element) -> str:
    if first_descendant(element, "figure") is not None:
        return "figure"
    if first_descendant(element, "table") is not None:
        return "table"
    if first_descendant(element, "e-component") is not None:
        return "supplementary"
    if first_descendant(element, "formula") is not None:
        return "formula"
    if (
        first_descendant(element, "math") is not None
        or first_descendant(element, "tex-math") is not None
    ):
        return "formula"
    return "ignore"


def figure_reference_token(heading: str) -> str | None:
    normalized = normalize_text(heading)
    match = re.search(
        r"(?:fig(?:ure)?\.?\s*)([a-z]?\d+)", normalized, flags=re.IGNORECASE
    )
    if match:
        return match.group(1).lower()
    return None


def paragraph_mentions_figure(text: str, heading: str) -> bool:
    token = figure_reference_token(heading)
    if not token:
        return False
    pattern = re.compile(
        rf"\bfig(?:ure)?\.?\s*{re.escape(token)}(?:[a-z](?!\w))?",
        flags=re.IGNORECASE,
    )
    return bool(pattern.search(text))


def should_render_elsevier_figure_entry(
    entry: Mapping[str, str] | None,
    *,
    inside_appendix: bool,
) -> bool:
    if not entry:
        return False
    return inside_appendix or entry.get("section") != "appendix"


def add_elsevier_figure_once(
    lines: list[str],
    entry: Mapping[str, str] | None,
    used_figure_keys: set[str],
    *,
    inside_appendix: bool,
) -> None:
    if not should_render_elsevier_figure_entry(entry, inside_appendix=inside_appendix):
        return
    add_figure_once(lines, entry, used_figure_keys)


def append_text_to_fragment(root: ET.Element, text: str | None) -> None:
    if not text:
        return
    if len(root):
        last_child = root[-1]
        last_child.tail = (last_child.tail or "") + text
        return
    root.text = (root.text or "") + text


def render_elsevier_paragraph_fragments(
    element: ET.Element,
) -> list[tuple[str, ET.Element]]:
    fragments: list[tuple[str, ET.Element]] = []
    current = ET.Element("fragment")
    current.text = element.text or ""

    for child in list(element):
        if not isinstance(child.tag, str):
            append_text_to_fragment(current, child.tail)
            continue

        local_name = xml_local_name(child.tag)
        if local_name in ELSEVIER_BLOCK_LOCAL_NAMES:
            if render_inline_text(current):
                fragments.append(("text", current))
            fragments.append(("block", child))
            current = ET.Element("fragment")
            current.text = child.tail or ""
            continue

        clone = copy.deepcopy(child)
        clone.tail = child.tail or ""
        current.append(clone)

    if render_inline_text(current):
        fragments.append(("text", current))
    return fragments


def extract_elsevier_figure_refs(element: ET.Element) -> list[str]:
    refs: list[str] = []
    seen: set[str] = set()
    for node in element.iter():
        if not isinstance(node.tag, str) or xml_local_name(node.tag) not in {
            "cross-ref",
            "float-anchor",
        }:
            continue
        refid = normalize_text(node.get("refid"))
        if refid and refid not in seen:
            refs.append(refid)
            seen.add(refid)
    return refs


def extract_elsevier_table_refs(element: ET.Element) -> list[str]:
    refs: list[str] = []
    seen: set[str] = set()
    for node in element.iter():
        if not isinstance(node.tag, str):
            continue
        local_name = xml_local_name(node.tag)
        if local_name in {"cross-ref", "float-anchor"}:
            refid = normalize_text(node.get("refid"))
            if refid and refid not in seen:
                refs.append(refid)
                seen.add(refid)
            continue
        if local_name != "table":
            continue
        table_key = resolve_elsevier_table_key(node)
        if table_key and table_key not in seen:
            refs.append(table_key)
            seen.add(table_key)
    return refs


def extract_elsevier_display_figure_refs(element: ET.Element) -> list[str]:
    refs: list[str] = []
    seen: set[str] = set()
    for node in element.iter():
        if not isinstance(node.tag, str) or xml_local_name(node.tag) != "figure":
            continue
        figure_id = normalize_text(node.get("id"))
        if figure_id:
            if figure_id not in seen:
                refs.append(figure_id)
                seen.add(figure_id)
            continue
        for child in list(node):
            if not isinstance(child.tag, str) or xml_local_name(child.tag) != "link":
                continue
            locator = normalize_text(child.get("locator"))
            if locator and locator not in seen:
                refs.append(locator)
                seen.add(locator)
            break
    return refs


def extract_elsevier_display_table_refs(element: ET.Element) -> list[str]:
    refs: list[str] = []
    seen: set[str] = set()
    for node in element.iter():
        if not isinstance(node.tag, str) or xml_local_name(node.tag) != "table":
            continue
        for key in {
            resolve_elsevier_table_key(node),
            normalize_text(node.get("id")),
            resolve_elsevier_table_locator(node),
        }:
            if key and key not in seen:
                refs.append(key)
                seen.add(key)
    return refs


def _render_elsevier_formula_result(
    element: ET.Element,
    formula_image_lookup: Mapping[str, str] | None,
) -> FormulaRenderResult:
    locator = resolve_elsevier_formula_locator(element)
    image_url = (formula_image_lookup or {}).get(locator, "") if locator else ""
    result = render_display_formula_result(element, fallback_image_url=image_url)
    if result.lines:
        anchors = "".join(
            node.get("data-elsevier-anchor", "") for node in element.iter()
        )
        if anchors:
            result.lines = [anchors, "", *result.lines]
    return result


def render_elsevier_display_block(
    element: ET.Element,
    *,
    figure_lookup: Mapping[str, Mapping[str, str]],
    used_figure_keys: set[str],
    table_lookup: Mapping[str, Mapping[str, Any]],
    used_table_keys: set[str],
    formula_image_lookup: Mapping[str, str] | None = None,
    formula_renders: list[FormulaRenderResult] | None = None,
    inside_appendix: bool = False,
) -> list[str]:
    display_kind = classify_elsevier_display_block(element)
    if display_kind == "figure":
        figure_refs = extract_elsevier_display_figure_refs(element)
        lines: list[str] = []
        for figure_ref in figure_refs:
            add_elsevier_figure_once(
                lines,
                figure_lookup.get(figure_ref),
                used_figure_keys,
                inside_appendix=inside_appendix,
            )
        return lines
    if display_kind == "table":
        table_refs = extract_elsevier_display_table_refs(element)
        table_lines: list[str] = []
        for table_ref in table_refs:
            add_elsevier_table_once(
                table_lines,
                table_lookup.get(table_ref),
                used_table_keys,
                inside_appendix=inside_appendix,
            )
        return table_lines
    if display_kind == "supplementary":
        return []
    if display_kind == "formula":
        result = _render_elsevier_formula_result(element, formula_image_lookup)
        if formula_renders is not None and result.lines:
            formula_renders.append(result)
        lines = list(result.lines)
        return lines
    return []


def render_elsevier_source_sections(
    parent, *, heading_level, source_selector, kind="body", **objects
) -> list[Section]:
    """Separate XML section boundaries before rendering their child blocks."""
    sections: list[Section] = []
    objects.setdefault("used_figure_keys", set())
    objects.setdefault("used_table_keys", set())

    # In the untyped XML layout the unnumbered code statement and CRediT
    # form a peer pair following the numbered research sections.
    code_statements = set()
    for group in parent.iter() if parent is not None else ():
        if xml_local_name(group.tag) != "sections":
            continue
        siblings = list(group)
        for item, credit in pairwise(siblings):
            if (
                xml_local_name(item.tag) == xml_local_name(credit.tag) == "section"
                and first_child(item, "label") is None
                and child_text(item, "section-title").casefold() == "code availability"
                and child_text(credit, "section-title").casefold()
                == "credit authorship contribution statement"
            ):
                code_statements.add(item)

    def walk(node, owner, level):
        heading = owner.heading
        anchor = node.get("data-elsevier-anchor")
        lines = [anchor, ""] if anchor else []

        def flush(*, entering=False):
            nonlocal heading
            text = "\n".join(lines).strip()
            only_attachment = (not text or text == anchor) and first_descendant(
                node, "e-component"
            ) is not None
            if (heading or text) and (entering or not only_attachment):
                sections.append(
                    replace(
                        owner,
                        kind="back_matter" if owner.kind == "appendix" else owner.kind,
                        heading=heading,
                        text=text,
                    )
                )
            lines.clear()
            heading = ""

        def visit(child):
            name = xml_local_name(child.tag)
            handler = get_elsevier_element_rule(name).handler
            if handler == "section" or name in {
                "appendix",
                "appendices",
                "bibliography",
                "further-reading",
            }:
                title_node = first_child(child, "section-title")
                if title_node is None:
                    title_node = first_child(child, "title")
                title = combine_elsevier_section_title(
                    child_text(child, "label"), render_inline_text(title_node)
                )
                if name in {"bibliography", "further-reading"}:
                    title = ""
                kind = {
                    "bibliography": "back_matter",
                    "further-reading": "back_matter",
                    "appendix": "appendix",
                    "appendices": "appendix",
                    "data-availability": "data_availability",
                    "acknowledgment": "back_matter",
                    "conflict-of-interest": "back_matter",
                }.get(name, owner.kind)
                if (
                    name == "section"
                    and xml_local_name(node.tag) == "acknowledgment"
                    and title.casefold() == "data availability"
                ):
                    kind = "data_availability"
                if child in code_statements:
                    kind = "code_availability"
                flush(entering=True)
                walk(
                    child,
                    Section(title, level, kind, "", source_selector(child)),
                    level + bool(title),
                )
            elif handler == "container" or (
                handler == "unknown"
                and name
                not in {
                    "list",
                    "floats",
                    "bib-reference",
                    "footnote",
                    "article-footnote",
                    "title",
                }
            ):
                if child.text and child.text.strip():
                    lines.extend([child.text.strip(), ""])
                for nested in child:
                    visit(nested)
                    if nested.tail and nested.tail.strip():
                        lines.extend([nested.tail.strip(), ""])
            else:
                lines.extend(
                    _render_elsevier_block(
                        child,
                        heading_level=level,
                        inside_appendix=owner.kind == "appendix",
                        **objects,
                    )
                )

        for child in node:
            visit(child)
        flush()

    if parent is not None:
        walk(
            parent,
            Section("", heading_level, kind, "", source_selector(parent)),
            heading_level,
        )
    return sections


def render_elsevier_blocks(parent, *, heading_level, inside_appendix=False, **objects):
    sections = render_elsevier_source_sections(
        parent,
        heading_level=heading_level,
        source_selector=lambda node: node.get("id") or xml_local_name(node.tag),
        kind="appendix" if inside_appendix else "body",
        **objects,
    )
    return [
        value
        for section in sections
        for value in (*render_section(section).splitlines(), "")
    ]


def _render_elsevier_block(
    child: ET.Element,
    *,
    heading_level: int,
    figure_lookup: Mapping[str, Mapping[str, str]] | None = None,
    figure_entries: Sequence[Mapping[str, Any]] | None = None,
    used_figure_keys: set[str],
    table_lookup: Mapping[str, Mapping[str, Any]] | None = None,
    used_table_keys: set[str],
    formula_image_lookup: Mapping[str, str] | None = None,
    formula_renders: list[FormulaRenderResult] | None = None,
    inside_appendix: bool = False,
) -> list[str]:
    lines: list[str] = []
    lookup = figure_lookup or {}
    entries = figure_entries or []
    used_keys = used_figure_keys
    table_entries = table_lookup or {}
    used_table_entries = used_table_keys

    def render_list_block(node: ET.Element) -> list[str]:
        items = [item for item in node if xml_local_name(item.tag) == "list-item"]
        ordered = bool(items) and all(
            re.fullmatch(r"\d+[.)]?", child_text(item, "label")) for item in items
        )
        rendered = []
        for item in items:
            content = "\n".join(
                render_elsevier_blocks(
                    item,
                    heading_level=heading_level,
                    figure_lookup=lookup,
                    figure_entries=entries,
                    used_figure_keys=used_keys,
                    table_lookup=table_entries,
                    used_table_keys=used_table_entries,
                    formula_image_lookup=formula_image_lookup,
                    formula_renders=formula_renders,
                    inside_appendix=inside_appendix,
                )
            ).strip()
            label = child_text(item, "label")
            rendered.append(
                (
                    label + " "
                    if label and not ordered and label not in {"•", "–", "-", "▪"}
                    else ""
                )
                + content
            )
        return render_list(
            MarkdownList(items=rendered, ordered=ordered),
            markers=[child_text(item, "label").rstrip(").") + "." for item in items]
            if ordered
            else None,
        )

    local_name = xml_local_name(child.tag)
    rule = get_elsevier_element_rule(local_name)
    if local_name == "list":
        return render_list_block(child)

    if rule.handler == "paragraph":
        for fragment_kind, fragment in render_elsevier_paragraph_fragments(child):
            if fragment_kind == "text":
                text = render_inline_text(fragment)
                if text:
                    lines.extend([text, ""])
                for figure_ref in extract_elsevier_figure_refs(fragment):
                    add_elsevier_figure_once(
                        lines,
                        lookup.get(figure_ref),
                        used_keys,
                        inside_appendix=inside_appendix,
                    )
                for table_ref in extract_elsevier_table_refs(fragment):
                    add_elsevier_table_once(
                        lines,
                        table_entries.get(table_ref),
                        used_table_entries,
                        inside_appendix=inside_appendix,
                    )
                for entry in entries:
                    if entry["key"] in used_keys:
                        continue
                    if not should_render_elsevier_figure_entry(
                        entry, inside_appendix=inside_appendix
                    ):
                        continue
                    if text and paragraph_mentions_figure(text, entry["heading"]):
                        add_figure_once(lines, entry, used_keys)
                seen_table_keys: set[str] = set()
                for entry in table_entries.values():
                    entry_key = str(entry["key"])
                    if entry_key in seen_table_keys:
                        continue
                    seen_table_keys.add(entry_key)
                    if entry_key in used_table_entries:
                        continue
                    if not should_render_elsevier_table_entry(
                        entry, inside_appendix=inside_appendix
                    ):
                        continue
                    if text and paragraph_mentions_table(
                        text, str(entry.get("heading") or "")
                    ):
                        add_elsevier_table_once(
                            lines,
                            entry,
                            used_table_entries,
                            inside_appendix=inside_appendix,
                        )
                continue

            nested = fragment
            nested_name = xml_local_name(nested.tag)
            nested_rule = get_elsevier_element_rule(nested_name)
            if nested_name == "list":
                lines.extend(render_list_block(nested))
            elif nested_rule.handler == "display":
                lines.extend(
                    render_elsevier_display_block(
                        nested,
                        figure_lookup=lookup,
                        used_figure_keys=used_keys,
                        table_lookup=table_entries,
                        used_table_keys=used_table_entries,
                        formula_image_lookup=formula_image_lookup,
                        formula_renders=formula_renders,
                        inside_appendix=inside_appendix,
                    )
                )
            elif nested_rule.handler == "figure":
                for figure_ref in extract_elsevier_display_figure_refs(nested):
                    add_elsevier_figure_once(
                        lines,
                        lookup.get(figure_ref),
                        used_keys,
                        inside_appendix=inside_appendix,
                    )
            elif nested_rule.handler == "table":
                add_elsevier_table_once(
                    lines,
                    table_entries.get(resolve_elsevier_table_key(nested)),
                    used_table_entries,
                    inside_appendix=inside_appendix,
                )
            elif nested_rule.handler == "formula":
                result = _render_elsevier_formula_result(nested, formula_image_lookup)
                if formula_renders is not None and result.lines:
                    formula_renders.append(result)
                lines.extend(result.lines)
        return lines

    if rule.handler == "display":
        lines.extend(
            render_elsevier_display_block(
                child,
                figure_lookup=lookup,
                used_figure_keys=used_keys,
                table_lookup=table_entries,
                used_table_keys=used_table_entries,
                formula_image_lookup=formula_image_lookup,
                formula_renders=formula_renders,
                inside_appendix=inside_appendix,
            )
        )
        return lines

    if rule.handler == "figure":
        for figure_ref in extract_elsevier_display_figure_refs(child):
            add_elsevier_figure_once(
                lines,
                lookup.get(figure_ref),
                used_keys,
                inside_appendix=inside_appendix,
            )
        return lines

    if rule.handler == "table":
        add_elsevier_table_once(
            lines,
            table_entries.get(resolve_elsevier_table_key(child)),
            used_table_entries,
            inside_appendix=inside_appendix,
        )
        return lines

    if rule.handler == "formula":
        result = _render_elsevier_formula_result(child, formula_image_lookup)
        if formula_renders is not None and result.lines:
            formula_renders.append(result)
        result_lines = list(result.lines)
        lines.extend(result_lines)
    return lines


def build_elsevier_asset_lookup(
    assets: list[dict[str, Any]],
    *,
    asset_types: set[str],
) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    for asset in assets:
        asset_type = str(asset.get("asset_type") or "")
        if asset_type not in asset_types:
            continue
        source_ref = normalize_text(str(asset.get("source_ref") or ""))
        if source_ref:
            lookup[source_ref] = asset
        group_key = normalize_text(
            infer_elsevier_asset_group_key(str(asset.get("source_ref") or ""))
        )
        if group_key:
            lookup[group_key] = asset
    return lookup


def elsevier_formula_asset_lookup(
    root: ET.Element,
    assets: list[dict[str, Any]],
    markdown_path: Path,
) -> dict[str, str]:
    """Resolve formula locators to local assets or official remote objects."""

    asset_lookup = build_elsevier_asset_lookup(
        assets,
        asset_types=set(ELSEVIER_IMAGE_ASSET_TYPES),
    )
    object_lookup = build_elsevier_object_index(root)
    resolved: dict[str, str] = {}
    for locator in elsevier_formula_locators(root):
        asset = asset_lookup.get(locator)
        link = resolve_elsevier_asset_link(markdown_path, asset)
        if not link:
            official_object = object_lookup.get(locator)
            link = normalize_text(str((official_object or {}).get("source_url") or ""))
        if link:
            resolved[locator] = link
    return resolved


def elsevier_table_registry(
    root: ET.Element,
    assets: list[dict[str, Any]],
    markdown_path: Path,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    table_assets = build_elsevier_asset_lookup(assets, asset_types={"table_asset"})

    appendix_table_ids: set[str] = set()
    appendix_table_locators: set[str] = set()
    for container in root.iter():
        if not isinstance(container.tag, str) or xml_local_name(container.tag) not in {
            "appendices",
            "appendix",
        }:
            continue
        for table in container.iter():
            if not isinstance(table.tag, str) or xml_local_name(table.tag) != "table":
                continue
            table_id = normalize_text(table.get("id"))
            if table_id:
                appendix_table_ids.add(table_id)
            locator = resolve_elsevier_table_locator(table)
            if locator:
                appendix_table_locators.add(locator)

    lookup: dict[str, dict[str, Any]] = {}
    entries: list[dict[str, Any]] = []
    for table in root.iter():
        if not isinstance(table.tag, str) or xml_local_name(table.tag) != "table":
            continue

        table_id = normalize_text(table.get("id"))
        locator = resolve_elsevier_table_locator(table)
        table_key = resolve_elsevier_table_key(table)
        label = child_text(table, "label") or fallback_table_heading(table_id)
        caption = render_inline_text(first_child(table, "caption"))
        footnotes = extract_elsevier_table_footnotes(table)
        table_results = render_elsevier_table_results(table)
        rendered_groups = [result for result in table_results if result.rows]
        asset = table_assets.get(locator) or table_assets.get(table_id)
        link = resolve_elsevier_asset_link(markdown_path, asset)

        if rendered_groups:
            primary_group = rendered_groups[0]
            fallback_count = sum(
                1
                for result in rendered_groups
                if result.render_kind == "structured_list"
            )
            layout_degraded_count = sum(1 for result in rendered_groups if result.lossy)
            conversion_notes = list(
                dict.fromkeys(
                    result.note
                    for result in rendered_groups
                    if result.lossy and result.note
                )
            )
            entry: dict[str, Any] = {
                "key": table_key or f"table:{len(entries) + 1}",
                "kind": "structured",
                "table_render_kind": (
                    "grouped" if len(rendered_groups) > 1 else primary_group.render_kind
                ),
                "heading": label,
                "caption": caption,
                "headers": primary_group.headers,
                "rows": primary_group.rows,
                "footnotes": footnotes,
                "link": link,
                "_table_fallback_count": fallback_count,
                "_table_layout_degraded_count": layout_degraded_count,
            }
            if len(rendered_groups) > 1:
                entry["_table_groups"] = [
                    {
                        "table_render_kind": result.render_kind,
                        "headers": result.headers,
                        "rows": result.rows,
                        **(
                            {"_table_prefix_rows": result.prefix_rows}
                            if result.prefix_rows
                            else {}
                        ),
                    }
                    for result in rendered_groups
                ]
            elif primary_group.prefix_rows:
                entry["_table_prefix_rows"] = primary_group.prefix_rows
            if conversion_notes:
                entry["lossy_message"] = conversion_notes[0]
                entry["conversion_notes"] = conversion_notes
        elif link:
            entry = {
                "key": table_key or link,
                "kind": "fallback",
                "heading": label,
                "caption": caption,
                "footnotes": footnotes,
                "link": link,
                "fallback_message": "Table content could not be fully converted to Markdown; the original table image is retained below.",
                "conversion_notes": [
                    "Table content could not be fully converted to Markdown; the original table image is retained below."
                ],
                "_table_fallback_count": 1,
                "_table_layout_degraded_count": 0,
            }
        else:
            entry = {
                "key": table_key or f"table:{len(entries) + 1}",
                "kind": "fallback",
                "heading": label,
                "caption": caption,
                "footnotes": footnotes,
                "link": "",
                "fallback_message": "Table content could not be fully converted to Markdown; no original table image was available.",
                "conversion_notes": [
                    "Table content could not be fully converted to Markdown; no original table image was available."
                ],
                "_table_fallback_count": 1,
                "_table_layout_degraded_count": 0,
            }

        # Keep the download owner's timing and provenance through XML assembly.
        if asset and link:
            entry = {**asset, **entry}
        entry["section"] = (
            "appendix"
            if table_id in appendix_table_ids or locator in appendix_table_locators
            else "body"
        )
        entries.append(entry)

        for key in {table_key, table_id, locator}:
            if key:
                lookup[key] = entry

    return lookup, entries


def elsevier_figure_registry(
    root: ET.Element,
    assets: list[dict[str, Any]],
    markdown_path: Path,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    image_assets = build_elsevier_asset_lookup(
        assets,
        asset_types=set(ELSEVIER_IMAGE_ASSET_TYPES),
    )
    formula_locator_keys = elsevier_formula_locators(root)

    lookup: dict[str, dict[str, Any]] = {}
    entries: list[dict[str, Any]] = []
    used_asset_links: set[str] = set()
    appendix_figure_ids: set[str] = set()
    appendix_figure_locators: set[str] = set()
    abstract_figures = {
        id(figure)
        for abstract in root.iter()
        if xml_local_name(abstract.tag) == "abstract"
        for figure in abstract.iter()
        if xml_local_name(figure.tag) == "figure"
    }
    for container in root.iter():
        if not isinstance(container.tag, str) or xml_local_name(container.tag) not in {
            "appendices",
            "appendix",
        }:
            continue
        for figure in container.iter():
            if (
                not isinstance(figure.tag, str)
                or xml_local_name(figure.tag) != "figure"
            ):
                continue
            figure_id = normalize_text(figure.get("id"))
            if figure_id:
                appendix_figure_ids.add(figure_id)
            for node in list(figure):
                if not isinstance(node.tag, str) or xml_local_name(node.tag) != "link":
                    continue
                locator = normalize_text(node.get("locator"))
                if locator:
                    appendix_figure_locators.add(locator)
                break
    for figure in root.iter():
        if not isinstance(figure.tag, str) or xml_local_name(figure.tag) != "figure":
            continue
        label = child_text(figure, "label") or "Figure"
        caption = render_inline_text(first_child(figure, "caption"))
        if re.match(r"^Figura\s+\d", label, re.I) and not caption.startswith(label):
            caption = f"**{label}.** {caption}"
        figure_id = normalize_text(figure.get("id"))
        locator = ""
        for node in list(figure):
            if isinstance(node.tag, str) and xml_local_name(node.tag) == "link":
                locator = (node.get("locator") or "").strip()
                if locator:
                    break
        asset = image_assets.get(locator) or image_assets.get(normalize_text(locator))
        link = resolve_elsevier_asset_link(markdown_path, asset)
        if not asset or not link:
            continue
        used_asset_links.add(link)
        asset_path = str(asset.get("path") or "")
        asset_type = str(asset.get("asset_type") or "")
        entry_key = figure_id or locator
        entry = {
            **asset,
            "key": entry_key,
            "heading": label,
            "caption": caption,
            "link": link,
            "section": (
                "abstract"
                if id(figure) in abstract_figures or asset_type == "graphical_abstract"
                else "appendix"
                if asset_type == "appendix_image"
                or figure_id in appendix_figure_ids
                or normalize_text(locator) in appendix_figure_locators
                else "body"
            ),
        }
        if asset_path:
            entry["path"] = asset_path
        source_url = normalize_text(str(asset.get("source_url") or ""))
        if source_url:
            entry["source_url"] = source_url
            entry["original_url"] = source_url
        entries.append(entry)
        for key in {figure_id, normalize_text(locator)}:
            if key:
                lookup[key] = entry

    for asset in assets:
        if asset.get("asset_type") not in {"image", "appendix_image"} or not asset.get(
            "path"
        ):
            continue
        asset_group_key = normalize_text(
            infer_elsevier_asset_group_key(str(asset.get("source_ref") or ""))
        )
        if asset_group_key in formula_locator_keys:
            continue
        relative_path = path_relative_to(markdown_path.parent, str(asset["path"]))
        if relative_path in used_asset_links:
            continue
        used_asset_links.add(relative_path)
        entries.append(
            {
                **asset,
                "key": str(asset["path"]),
                "heading": Path(asset["path"]).name,
                "caption": "",
                "link": path_relative_to(markdown_path.parent, asset["path"]),
                "path": str(asset["path"]),
                "section": "appendix"
                if asset.get("asset_type") == "appendix_image"
                else "body",
            }
        )
    return lookup, entries


def elsevier_supplement_entries(
    root: ET.Element, assets: list[dict[str, Any]], markdown_path: Path
) -> list[dict[str, Any]]:
    index = build_elsevier_object_index(root)
    appendix_components = {
        id(node)
        for appendix in root.iter()
        if xml_local_name(appendix.tag) in {"appendix", "appendices"}
        for node in appendix.iter()
        if xml_local_name(node.tag) == "e-component"
    }
    supplementary_assets: dict[str, dict[str, Any]] = {}
    for asset in assets:
        if asset.get("asset_type") != "supplementary" or not asset.get("path"):
            continue
        source_ref = (asset.get("source_ref") or "").strip()
        if source_ref:
            supplementary_assets[source_ref] = asset
            supplementary_assets[infer_elsevier_asset_group_key(source_ref)] = asset

    entries: list[dict[str, Any]] = []
    used_paths: set[str] = set()
    for component in root.iter():
        if (
            not isinstance(component.tag, str)
            or xml_local_name(component.tag) != "e-component"
        ):
            continue
        label = child_text(component, "label")
        caption = render_inline_text(first_child(component, "caption"))
        locator = ""
        for node in list(component):
            if isinstance(node.tag, str) and xml_local_name(node.tag) == "link":
                locator = (node.get("locator") or "").strip()
                if locator:
                    break
        matched_asset = supplementary_assets.get(locator) or supplementary_assets.get(
            normalize_text(locator)
        )
        if not matched_asset and id(component) in appendix_components:
            remote = index.get(locator) or {}
            url = remote.get("source_url")
            if url and url not in used_paths:
                used_paths.add(url)
                entries.append(
                    {
                        **remote,
                        "link": url,
                        "heading": label
                        or child_text(component, "alt-text")
                        or locator,
                        "caption": caption,
                        "section": "supplementary",
                    }
                )
        if not matched_asset or matched_asset["path"] in used_paths:
            continue
        used_paths.add(matched_asset["path"])
        entries.append(
            {
                **matched_asset,
                "heading": label or Path(matched_asset["path"]).name,
                "caption": caption,
                "link": path_relative_to(markdown_path.parent, matched_asset["path"]),
                "path": str(matched_asset["path"]),
                "section": "supplementary",
            }
        )

    for asset in assets:
        if (
            asset.get("asset_type") != "supplementary"
            or not asset.get("path")
            or asset["path"] in used_paths
        ):
            continue
        entries.append(
            {
                **asset,
                "heading": Path(asset["path"]).name,
                "caption": "",
                "link": path_relative_to(markdown_path.parent, asset["path"]),
                "path": str(asset["path"]),
                "section": "supplementary",
            }
        )
    return entries

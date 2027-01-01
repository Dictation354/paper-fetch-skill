"""Source-ordered figure and material definitions shared by the JATS routes."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlsplit
from xml.etree.ElementTree import Element

from ..extraction.rich_text import read_blocks, read_container, read_inline, source_ref
from ..extraction.source_ledger import DocumentSources, local_name
from ..extraction.source_objects import _declare
from ..extraction.xml_tables import read_xml_table
from ..models.objects import ObjectOrigin
from ..models.segments import (
    Inline,
    Link,
    ObjectEmbed,
    Paragraph,
    Segment,
    SourceRef,
    Styled,
    Text,
    segment_text,
)
from ..publisher_identity import normalize_doi
from ..utils import normalize_text
from ._article_markdown_common import (
    XLINK_TITLE,
    child_text,
    first_child,
    iter_children,
)
from ._article_markdown_jats_blocks import _element_id, _figure_entries, _graphic_nodes


def section_selector(node: Element) -> str:
    """Keep the public relative selector and the absolute segment path consistent."""
    path = source_ref(node, "section").node_path.removeprefix("/article[1]")
    return "." + re.sub(
        r"^/(front\[1\]/article-meta|body|back)\[1\]/",
        lambda m: "/" + m[1].replace("[1]", "") + "/",
        path,
    )


def xml_materials(sources: DocumentSources, provider: str) -> list[dict[str, Any]]:
    """Use the registered file controls. Captions and their links are descriptive."""
    url = sources.resources["primary"].url
    owners = {
        p: e
        for e, p in sources.xml_paths.items()
        if local_name(e) in {"supplementary-material", "inline-supplementary-material"}
    }
    entries = defaultdict(list)
    for candidate in sources.attachment_entries(provider):
        if candidate.rule != "jats.material":
            continue
        match = re.match(
            r"(.+?/(?:inline-)?supplementary-material\[\d+\])",
            candidate.source.node_path,
        )
        if match:
            entries[match[1]].append(candidate)
    rows = []
    for path, candidates in entries.items():
        owner = owners[path]
        owner_key = _element_id(owner) or path
        label = (
            child_text(owner, "label")
            or owner.get(XLINK_TITLE)
            or owner.get("content-type")
        )
        description = tuple(
            block
            for child in owner
            if local_name(child) == "caption"
            for block in read_blocks(child, source_url=url)
        )
        body = normalize_text(owner.text or "")
        for number, entry in enumerate(candidates, 1):
            control = entry.control
            assert isinstance(control, Element)
            href, target = entry.targets
            title = (
                control.get(XLINK_TITLE)
                or control.get("content-type")
                or label
                or body
                or PurePosixPath(urlsplit(href).path).name
                or "Supplementary material"
            )
            key = _element_id(control) or (
                owner_key if len(candidates) == 1 else f"{owner_key}-{number}"
            )
            # Inline file controls belong to the original sentence. The outer
            # wrapper can also contain independent media controls.
            inline = (
                local_name(control) in {"inline-supplementary-material", "ext-link"}
                and "/p[" in entry.source.node_path
            )
            ref = SourceRef(
                "primary", entry.source.node_path if inline else path, "material"
            )
            origins = (
                ObjectOrigin(ref, "supplementary", None, "definition"),
                ObjectOrigin(entry.source, "supplementary", None, "attachment_file"),
            )
            row: dict[str, Any] = dict(
                kind="supplementary",
                key=key,
                anchor_key=key,
                heading=title,
                section="supplementary",
                link=target,
                url=target,
                original_url=target,
                source_href=href,
                source_control_selector=entry.source.node_path,
                origins=origins,
                binding_status="bound",
                content_type=control.get("mimetype") or control.get("mime-type"),
                attachment_index=number,
                reference_targets=[key],
            )
            if number == 1:
                row["rich_caption"] = description
                row["caption"] = "\n\n".join(
                    segment_text(
                        s, sources.registry.resolve if sources.registry else None
                    )
                    for s in description
                ) or (body if body != title else "")
            rows.append(row)
    assert sources.registry is not None
    sources.registry.declare(rows)
    return rows


def material_blocks(
    node: Element, entries: list[dict[str, Any]], url: str
) -> tuple[Segment, ...]:
    ref = source_ref(node, "material")
    records = [r for r in entries if r["origins"][0].source == ref]
    blocks: list[Segment] = []
    components: dict[str, tuple[Segment, ...]] = {}
    for row in records:
        obj = _declare(row)
        control = obj.origins[-1].source
        link = Paragraph(control, (ObjectEmbed(control, obj.object_id, "attachment"),))
        if control.node_path == ref.node_path:
            blocks.append(link)
        else:
            components[control.node_path] = (link,)
    owner = _declare(records[0]) if records else None
    for child in node:
        name = local_name(child)
        source = source_ref(child, name)
        if name == "label" and owner and owner.label == child_text(node, name):
            components[source.node_path] = ()
        elif name == "caption" and owner:
            components[source.node_path] = tuple(
                ObjectEmbed(
                    replace(part.source, role="figure_caption", ordinal=i),
                    owner.object_id,
                    "caption",
                )
                for i, part in enumerate(owner.rich_caption)
                if part.source.node_path == source.node_path
                or part.source.node_path.startswith(source.node_path + "/")
            )
        elif name in {"label", "long-desc", "alt-text", "attrib", "permissions"}:
            components[source.node_path] = read_blocks(child, source, source_url=url)
        elif name == "table-wrap":
            components[source.node_path] = read_xml_table(
                child, source_url=url, region="supplementary"
            )
    read_container(node, blocks, source=ref, source_url=url, components=components)
    return tuple(blocks)


def heading(node: Element, url: str) -> tuple[Inline, ...]:
    parts: list[Inline] = []
    for name in ("label", "title"):
        part = first_child(node, name)
        if part is None:
            continue
        content = read_inline(part, source_url=url)
        if content:
            if parts:
                parts.append(Text(source_ref(part, "separator"), " "))
            parts.extend(content)
    return tuple(parts)


def figure_blocks(
    node: Element, url: str, region: str, materials: list[dict[str, Any]]
) -> tuple[Segment, ...]:
    ref = source_ref(node, "figure")
    entries = _figure_entries(node, url, fallback_key=ref.node_path)
    first = next(iter(entries.values()))
    key = first["anchor_key"]
    doi_node = next(
        (
            child
            for child in iter_children(node, "object-id")
            if child.get("pub-id-type") == "doi"
        ),
        None,
    )
    identifier = (doi_node.text or "").strip() if doi_node is not None else ""
    doi = normalize_doi(identifier)
    components: dict[str, tuple[Segment, ...]] = {}
    captions: list[Segment] = []
    for child in iter_children(node):
        name = local_name(child)
        location = source_ref(child, name)
        if name == "caption":
            fragments = read_blocks(child, location, source_url=url)
            captions.extend(fragments)
            components[location.node_path] = fragments
        elif name in {"supplementary-material", "inline-supplementary-material"}:
            components[location.node_path] = material_blocks(child, materials, url)
        elif name == "object-id":
            components[location.node_path] = ()
            if child is doi_node and doi and first_child(node, "label") is None:
                source = source_ref(child, "doi")
                link = Link(
                    source, "https://doi.org/" + doi, (Text(source, identifier),)
                )
                components[location.node_path] = (Paragraph(source, (link,)),)
        elif name == "label":
            label = read_inline(child, location, source_url=url)
            if doi:
                label = (Link(location, "https://doi.org/" + doi, label),)
            components[location.node_path] = (
                Paragraph(location, (Styled(location, "strong", label),)),
            )
    first.update(rich_caption=tuple(captions), caption_bound=bool(captions))
    for part, row in entries.items():
        base = ref if part is None or row is first else source_ref(part, "panel")
        origins = [ObjectOrigin(base, region, None, "definition")]
        targets = [_element_id(node)] if row is first else []
        if part is not None:
            row["source_alt"] = child_text(part, "alt-text") or None
            for image in _graphic_nodes(part):
                origins.append(
                    ObjectOrigin(source_ref(image, "image"), region, None, "image")
                )
                targets.append(_element_id(image))
        row.update(
            section=region,
            origins=tuple(origins),
            reference_targets=tuple(dict.fromkeys(x for x in targets if x)),
            binding_status="bound",
        )
        if row is not first:
            row.update(parent_anchor=key, parent_role="panel")
        if row.get("link"):
            row.update(url=row["link"])
        else:
            row.update(no_binary_required=True)
        obj = _declare(row)
        if row is first:
            index = 0
            for path, group in components.items():
                if not group or "/caption[" not in path:
                    continue
                components[path] = tuple(
                    ObjectEmbed(
                        replace(s.source, role="figure_caption", ordinal=index + j),
                        obj.object_id,
                        "caption",
                    )
                    for j, s in enumerate(group)
                )
                index += len(group)
        if part is not None:
            image_source = source_ref(part, "image")
            components[image_source.node_path] = (
                ObjectEmbed(image_source, obj.object_id, "figure"),
            )
    blocks: list[Segment] = []
    read_container(node, blocks, source=ref, source_url=url, components=components)
    return tuple(blocks)

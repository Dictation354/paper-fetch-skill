"""Verify XML object fields and transport identities against original publisher nodes."""

from __future__ import annotations

from collections import defaultdict
from pathlib import PurePosixPath
from urllib.parse import parse_qs, unquote, urljoin, urlsplit
from xml.etree.ElementTree import Element

from paper_fetch.extraction.source_ledger import Resource
from paper_fetch.models.objects import ObjectRegistry, PaperObject
from paper_fetch.models.schema import ArticleModel
from paper_fetch.models.segments import (
    CodeBlock,
    Link,
    ListBlock,
    ObjectEmbed,
    Paragraph,
    Segment,
    walk_content,
)

from .fidelity import Checks
from .inline_fidelity import XmlTargets, check_content, model_events, source_events
from .observations import Node, name, text

_XLINK = "{http://www.w3.org/1999/xlink}href"


def check_float_anchors(
    checks: Checks,
    resource: Resource,
    nodes: dict[str, Node],
    article: ArticleModel,
) -> None:
    """Each explicit Elsevier float follows its original text run, even inside a list."""
    registry = article.object_registry
    assert registry is not None
    declared: dict[str, tuple[int, str]] = {}
    for path, node in nodes.items():
        if name(node) != "float-anchor":
            continue
        for key in node.get("refid", "").split():
            if key in declared:
                checks.issue(
                    "G4", "object_binding_unresolved", resource.resource_id + path, key
                )
            else:
                declared[key] = (len(declared), path)
    if not declared:
        return
    previous = -1
    seen = set()
    for section in article.sections:
        host: Paragraph | None = None
        for block in walk_content(section.segments):
            path = block.source.node_path
            if "/floats[" not in path:
                if isinstance(block, (CodeBlock, ListBlock, Paragraph)):
                    host = block if isinstance(block, Paragraph) else None
                continue
            if not isinstance(block, ObjectEmbed) or block.role not in {
                "figure",
                "table",
            }:
                continue
            native = nodes.get(path)
            key = str(native.get("id", "")) if native is not None else ""
            if key not in declared:
                continue
            order, marker = declared[key]
            owner = marker.rpartition("/")[0]
            obj = registry.objects.get(block.object_id)
            # Links before or after a display in the same para share its path.
            # Check the citation in the actual preceding paragraph as well.
            cited = any(
                key in child.get("refid", "").split()
                for child in nodes[owner]
                if name(child) in {"cross-ref", "cross-refs"}
            )
            checks.check(
                "G4",
                order > previous
                and key not in seen
                and host is not None
                and host.source.node_path == owner
                and (
                    not cited
                    or any(
                        isinstance(t, Link) and key in t.target_ids
                        for t in walk_content(host.content)
                    )
                )
                and obj is not None
                and obj.source_anchor == key
                and any(
                    o.source.resource_id == resource.resource_id
                    and o.source.node_path == marker
                    and o.source.role == "float_anchor"
                    and o.section_id == section.section_id
                    and o.role == "reference"
                    for o in obj.origins
                ),
                "object_binding_unresolved",
                resource.resource_id + marker,
                block.object_id,
            )
            previous = order
            seen.add(key)
    for key, (_, path) in declared.items():
        if key in seen:
            continue
        checks.issue(
            "G4", "object_binding_unresolved", resource.resource_id + path, key
        )


def _media_matches(url: str, href: str, provider: str, base: str) -> bool:
    if not url or not href:
        return False
    if url == urljoin(base, href):
        return True
    target = urlsplit(url)
    if href.startswith("info:doi/"):
        doi = href.removeprefix("info:doi/")
        if target.hostname == "doi.org":
            return unquote(target.path).lstrip("/") == doi
        return (
            provider == "plos"
            and target.scheme == "https"
            and target.hostname == "journals.plos.org"
            and target.path.endswith(("/article/figure/image", "/article/file"))
            and parse_qs(target.query).get("id") == [doi]
        )
    if provider == "frontiers":
        return (
            target.scheme == "https"
            and target.hostname == "www.frontiersin.org"
            and PurePosixPath(unquote(target.path)).stem == PurePosixPath(href).stem
        )
    return False


def check_xml_objects(
    checks: Checks,
    resource: Resource,
    nodes: dict[str, Node],
    registry: ObjectRegistry,
    targets: XmlTargets,
) -> None:
    """Check fields at their definition and each bitmap against its own media slot."""
    paths = {node: path for path, node in nodes.items() if isinstance(node, Element)}
    resources: dict[str, set[str]] = defaultdict(set)
    for n in paths:
        if name(n) == "object" and (key := n.get("ref")):
            resources[key].add((n.text or "").strip())
    for obj in registry.objects.values():
        if not obj.origins or obj.origins[0].source.resource_id != resource.resource_id:
            continue
        ref = obj.origins[0].source
        where = resource.resource_id + ref.node_path
        node = nodes.get(ref.node_path)
        if not isinstance(node, Element):
            checks.issue("G3", "object_binding_unresolved", where, obj.object_id)
            continue
        if obj.kind == "attachment" and registry.provider == "elsevier":
            for origin in obj.origins:
                link = origin.source
                if link.resource_id != resource.resource_id:
                    continue
                path = link.node_path.rpartition("/")[0]
                component = nodes.get(path)
                if (
                    not isinstance(component, Element)
                    or name(component) != "e-component"
                ):
                    continue
                label = next((text(n) for n in component if name(n) == "label"), "")
                alternate = next(
                    (text(n) for n in component if name(n) == "alt-text"), ""
                )
                checks.check(
                    "G4",
                    (not (label or alternate) or obj.label == (label or alternate))
                    and (obj.source_alt or "") == alternate
                    and (
                        not component.get("id")
                        or component.get("id") in obj.reference_targets
                    ),
                    "object_binding_unresolved",
                    resource.resource_id + path,
                    obj.object_id,
                )
            continue
        if obj.kind not in {
            "figure",
            "figure_panel",
            "table",
            "formula",
            "table_graphic",
        }:
            continue
        if obj.kind in {"figure", "table"} and ref.role != "image":
            lineage = [
                part.partition("[")[0] for part in ref.node_path.strip("/").split("/")
            ]
            if (
                lineage[:4] == ["article", "back", "app-group", "app"]
                and "supplementary-material" not in lineage
            ):
                checks.check(
                    "G4",
                    obj.region == "appendix" and obj.origins[0].region == "appendix",
                    "section_owner_mismatch",
                    where,
                    obj.object_id,
                )
            checks.check(
                "G3",
                name(node)
                in (
                    {"figure", "fig"}
                    if obj.kind == "figure"
                    else {"table-wrap", "table"}
                ),
                "object_binding_unresolved",
                where,
                obj.object_id,
            )
            checks.check(
                "G2",
                not obj.title and not obj.caption,
                "block_added",
                where,
                obj.object_id,
            )
        if obj.kind == "figure" and name(node) in {"figure", "fig"}:
            _check_figure(checks, node, obj, resource, targets)
            if registry.provider == "elsevier":
                links = [paths[child] for child in node if name(child) == "link"]
                if len(links) > 1:
                    children = [
                        panel
                        for panel in registry.objects.values()
                        if panel.parent_object_id == obj.object_id
                        and panel.kind == "figure_panel"
                    ]
                    checks.check(
                        "G3",
                        [
                            [
                                o.source.node_path
                                for o in image.origins
                                if o.role == "image"
                            ]
                            for image in [obj, *children]
                        ]
                        == [[path] for path in links],
                        "object_binding_unresolved",
                        where,
                        obj.object_id,
                    )
        image_refs = [o.source for o in obj.origins if o.role == "image"]
        if not image_refs:
            continue
        media = [r for r in obj.representations if r.role == "image"]
        checks.check(
            "G3", len(media) == 1, "representation_missing", where, obj.object_id
        )
        if not media:
            continue
        locator = media[0].source_locator
        bound = locator.get("source", {})
        checks.check(
            "G3",
            bound.get("node_path") == image_refs[0].node_path
            and bound.get("resource_id") == resource.resource_id,
            "object_binding_unresolved",
            where,
            obj.object_id,
        )
        raw: list[str] = []
        for image in image_refs:
            source = nodes.get(image.node_path)
            if not isinstance(source, Element):
                checks.issue("G3", "object_binding_unresolved", where, obj.object_id)
                continue
            if name(source) == "link" and (key := source.get("locator")):
                checks.check(
                    "G4",
                    locator.get("source_ref") == key
                    and locator.get("url") in resources[key],
                    "reference_target_mismatch",
                    resource.resource_id + image.node_path,
                    obj.object_id,
                )
                continue
            raw.extend(
                href
                for n in source.iter()
                if name(n) in {"graphic", "inline-graphic", "media"}
                and (href := n.get(_XLINK) or n.get("href"))
            )
        if raw:
            alternatives = locator.get("alternatives", ())
            if obj.kind in {"figure", "figure_panel", "table"} and ref.role != "image":
                checks.check(
                    "G3",
                    raw == [a.get("original_url") for a in alternatives],
                    "representation_missing",
                    where,
                    obj.object_id,
                )
            checks.check(
                "G4",
                any(
                    _media_matches(
                        locator.get("url", ""), href, registry.provider, resource.url
                    )
                    for href in raw
                ),
                "reference_target_mismatch",
                where,
                obj.object_id,
            )


def _check_figure(
    checks: Checks,
    node: Element,
    obj: PaperObject,
    resource: Resource,
    targets: XmlTargets,
) -> None:
    where = resource.resource_id + obj.origins[0].source.node_path
    label = next((text(n) for n in node if name(n) == "label"), "")
    if label:
        checks.check(
            "G2",
            label == obj.label,
            "block_content_mismatch",
            where,
            obj.object_id + ".label",
        )
    anchor = node.get("id") or node.get("{http://www.w3.org/XML/1998/namespace}id")
    if anchor:
        checks.check(
            "G4",
            obj.source_anchor == anchor and anchor in obj.reference_targets,
            "reference_target_mismatch",
            where,
            obj.object_id,
        )
    original = [
        e
        for n in node
        if name(n) == "caption"
        for e in source_events(n, resource.url, targets=targets)
    ]
    check_content(
        checks,
        where,
        obj.object_id + ".caption",
        original,
        model_events((*obj.rich_title, *obj.rich_caption)),
        source_url=resource.url,
    )


def check_jats_materials(
    checks: Checks,
    article: ArticleModel,
    paths: dict[Element, str],
    resource: Resource,
    targets: XmlTargets,
) -> None:
    """Caption, credit, alternative descriptions and licenses have distinct owners."""
    registry = article.object_registry
    for owner, path in paths.items():
        if name(owner) != "supplementary-material":
            continue
        fields = [
            n
            for n in owner
            if name(n) in {"caption", "attrib", "permissions", "alt-text", "long-desc"}
            and text(n)
        ]
        if not fields:
            continue
        positions = [
            (section, block)
            for section in article.sections
            for block in section.segments
            if block.source.node_path.startswith(path + "/")
        ]
        previous = -1
        for child in fields:
            field = paths[child]
            location = resource.resource_id + field
            blocks: list[Segment] = []
            for i, (section, block) in enumerate(positions):
                source = block.source.node_path
                if source != field and not source.startswith(field + "/"):
                    continue
                target = section.section_id or ""
                checks.check(
                    "G4",
                    i > previous
                    and (section.source_scope_id == path or "/fig[" in path),
                    "section_owner_mismatch",
                    location,
                    target,
                )
                previous = i
                if isinstance(block, ObjectEmbed):
                    obj = registry.objects.get(block.object_id) if registry else None
                    n = block.source.ordinal
                    if not (
                        obj
                        and name(child) == "caption"
                        and block.role == "caption"
                        and any(
                            o.role == "definition" and o.source.node_path == path
                            for o in obj.origins
                        )
                        and 0 <= n < len(obj.rich_caption)
                    ):
                        checks.issue(
                            "G4", "object_binding_unresolved", location, target
                        )
                        continue
                    block = obj.rich_caption[n]
                blocks.append(block)
            if not blocks:
                checks.issue("G1", "source_unclaimed", location)
                checks.issue("G2", "block_missing", location, path)
                continue
            check_content(
                checks,
                location,
                path,
                source_events(child, resource.url, targets=targets),
                (
                    event
                    for block in blocks
                    for event in model_events(
                        block.content
                        if isinstance(block, Paragraph)
                        and block.source.node_path == field
                        else (block,)
                    )
                ),
                source_url=resource.url,
            )

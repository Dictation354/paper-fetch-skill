"""Source identities and the object, rendition and physical file inventory."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urldefrag, urlsplit

from .render_map import Fragment, RenderMap
from .segments import (
    Inline,
    Link,
    MathInline,
    ObjectEmbed,
    Segment,
    SourceRef,
    inline_from_payload,
    inline_text,
    render_inline,
    render_math,
    render_segment,
    segment_from_payload,
    segment_text,
    walk_content,
)

if TYPE_CHECKING:
    from ..extraction.table_grid import TablePart

from ..archive_paths import stored_path
from ..source_snapshot import public_data


def identity(article: str, provider: str, kind: str, anchor: str) -> str:
    key = json.dumps([article.lower(), provider, kind, anchor], ensure_ascii=False)
    return "obj_" + hashlib.sha256(key.encode()).hexdigest()[:24]


@dataclass(frozen=True, slots=True)
class ObjectKey:
    article_id: str
    provider: str
    kind: str
    source_anchor: str

    @property
    def object_id(self) -> str:
        return identity(self.article_id, self.provider, self.kind, self.source_anchor)


@dataclass(frozen=True, slots=True)
class ObjectOrigin:
    source: SourceRef
    region: str
    section_id: str | None
    role: str


def _origin(item: Mapping[str, Any] | ObjectOrigin) -> ObjectOrigin:
    if isinstance(item, ObjectOrigin):
        return item
    return ObjectOrigin(**{**item, "source": SourceRef(**item["source"])})


def _preview_acceptance(locator, status, accepted):
    # A descriptor for a later download still needs the publisher's decision.
    if status == "not_requested":
        return True if locator.get("preview_accepted") in {True, "true"} else None
    return accepted


def source_anchor(asset: Mapping[str, Any]) -> str:
    anchor = (
        asset.get("source_anchor")
        or asset.get("anchor_key")
        or asset.get("key")
        or asset.get("dom_id")
        or asset.get("source_control_selector")
        or asset.get("source_selector")
    )
    if anchor and not str(anchor).startswith(("http://", "https://", "//")):
        return str(anchor)
    if asset.get("origins"):
        ref = _origin(asset["origins"][0]).source
        return f"{ref.resource_id}:{ref.node_path}:{ref.ordinal}"
    if anchor and asset.get("figure_page_url") == anchor:
        return urlsplit(anchor).path
    return ""


def unique_anchors(rows: Sequence[dict[str, Any]]) -> None:
    """Qualify repeated native IDs by the original, unfiltered definition."""
    groups: dict[tuple[str, str], dict[SourceRef, list[dict]]] = {}
    for row in rows:
        if not row.get("origins"):
            continue
        ref = _origin(row["origins"][0]).source
        group = groups.setdefault((source_kind(row), source_anchor(row)), {})
        group.setdefault(ref, []).append(row)
    for origins in groups.values():
        if len(origins) > 1:
            for ref, records in origins.items():
                for row in records:
                    row["source_anchor"] = (
                        f"{ref.resource_id}:{ref.node_path}:{ref.ordinal}"
                    )


def bind_identity(
    row: dict[str, Any], article_id: str, provider: str, unresolved: Counter[str]
) -> None:
    """Resolve origin identity independently of rendition, profile or acquisition."""
    anchor = source_anchor(row)
    if not anchor:
        # A legacy unbound record must remain visible and cannot be certified.
        fields = [
            row.get(k)
            for k in ("kind", "section", "parent_anchor", "heading", "source_order")
        ]
        key = hashlib.sha256(json.dumps(fields).encode()).hexdigest()[:16]
        unresolved[key] += 1
        anchor = f"unresolved:{key}:{unresolved[key]}"
        row["binding_issue"] = "object_binding_unresolved"
    obj = ObjectKey(article_id, provider, source_kind(row), anchor)
    row.update(source_anchor=anchor, object_id=obj.object_id, asset_id=obj.object_id)


@dataclass
class MediaFile:
    media_id: str
    path: str
    scope: str
    sha256: str | None
    byte_count: int | None
    real_mime: str | None
    width: int | None
    height: int | None
    verification_status: str


@dataclass
class Representation:
    representation_id: str
    role: str
    source_locator: dict[str, Any]
    binding_status: str
    download_tier: str | None
    acquisition_status: str
    media_id: str | None = None
    preview_accepted: bool | None = None
    source_kind: str | None = None
    capture_kind: str | None = None
    conversion: dict | None = None
    suspected_reasons: list[str] = field(default_factory=list)
    evidence: dict = field(default_factory=dict)
    part_id: str | None = None
    selected: bool = True
    binary_required: bool = False
    visibility: str = "not_rendered"


@dataclass
class PaperObject:
    object_id: str
    kind: str
    region: str
    source_anchor: str
    source_order: int
    label: str | None
    title: str | None
    caption: str | None
    caption_bound: bool
    parent_object_id: str | None = None
    parent_role: str | None = None
    section_id: str | None = None
    formula_source: str | None = None
    formula_local: bool | None = None
    source_alt: str | None = None
    export_order: int | None = None
    occurrences: list[dict] = field(default_factory=list)
    representations: list[Representation] = field(default_factory=list)
    supplementary: dict | None = None

    origins: tuple[ObjectOrigin, ...] = ()
    reference_targets: tuple[str, ...] = ()
    parts: tuple[TablePart, ...] = ()
    table_body_status: str | None = None
    rich_title: tuple[Inline, ...] = ()
    rich_caption: tuple[Segment, ...] = ()
    notes: tuple[Segment, ...] = ()
    binding_issue: str | None = None

    def structured_formula(self) -> bool:
        return (
            self.kind == "formula"
            and any(
                rep.selected
                and rep.role == "structured_markdown"
                and rep.acquisition_status == "no_binary_required"
                for rep in self.representations
            )
            and not any(
                rep.selected and rep.role == "image" for rep in self.representations
            )
        )

    def content_fields(self):
        yield "title", self.rich_title
        yield "caption", self.rich_caption
        yield "table_note", self.notes
        for part in self.parts:
            for group in part.groups:
                for row in group.rows:
                    for cell in row:
                        yield "table_cell", cell.content

    def embedded_objects(self) -> Iterator[tuple[str, str, ObjectEmbed | MathInline]]:
        """An embedding is a parent edge. A link alone is only a reference."""
        for role, content in self.content_fields():
            for item in walk_content(content):
                if isinstance(item, MathInline):
                    target = item.formula_object_id
                elif isinstance(item, ObjectEmbed):
                    target = item.object_id
                else:
                    continue
                if target and target != self.object_id:
                    yield role, target, item

    def representation(self, role: str, part_id: str | None = None) -> Representation:
        return next(
            r for r in self.representations if r.role == role and r.part_id == part_id
        )


def _new_object(row, order, parents):
    kind = source_kind(row)
    oid = row["object_id"]
    region = row.get("section") or "body"
    origins = tuple(_origin(o) for o in row.get("origins", ()))
    if not origins:
        origin = SourceRef("primary", row["source_anchor"], "definition")
        origins = (ObjectOrigin(origin, region, row.get("section_id"), "definition"),)
    return PaperObject(
        oid,
        kind,
        region,
        row["source_anchor"],
        order,
        None if kind == "pdf_extracted_image" else row.get("heading"),
        row.get("title"),
        row.get("caption") or None,
        bool(
            row.get("caption_bound", row.get("caption"))
            and kind != "pdf_extracted_image"
        ),
        parents.get(row.get("parent_anchor")),
        row.get("parent_role"),
        row.get("section_id"),
        row.get("formula_source"),
        row.get("formula_local"),
        row.get("source_alt"),
        row.get("export_order"),
        origins=origins,
        reference_targets=tuple(row.get("reference_targets", ())),
        parts=tuple(row.get("parts", ())),
        rich_title=tuple(row.get("rich_title", ())),
        rich_caption=tuple(row.get("rich_caption", ())),
        notes=tuple(row.get("notes", ())),
        table_body_status=row.get("table_body_status"),
        binding_issue=row.get("binding_issue"),
    )


def _representation_id(obj: PaperObject, role, source, part_id, tier):
    # The object's anchor already locates its container. Keep the position of
    # the rendition inside it when a refreshed page shifts the whole figure.
    owner = obj.origins[0].source
    path = source["node_path"]
    if source["resource_id"] == owner.resource_id and (
        path == owner.node_path or path.startswith(owner.node_path + "/")
    ):
        source = {**source, "node_path": "." + path[len(owner.node_path) :]}
    # A viewer may supply the primary image later. An independently declared
    # preview has its own slot regardless of which transfer succeeds.
    key = json.dumps(
        [obj.object_id, role, source, part_id, tier == "preview"], sort_keys=True
    )
    return "rep_" + hashlib.sha256(key.encode()).hexdigest()[:24]


def _missing_source_representation(obj: PaperObject) -> bool:
    """Keep a table heading or an empty player without inferring a file."""
    return (obj.kind == "table" and obj.table_body_status == "missing") or (
        obj.kind == "video" and obj.origins[0].source.role == "video_placeholder"
    )


def _declare(obj: PaperObject, row: Mapping[str, Any]) -> None:
    from ..targeted_assets import URL_FIELDS

    locator = {
        k: row[k]
        for k in (
            *URL_FIELDS,
            "source_href",
            "source_ref",
            "content_type",
            "source_control_selector",
            "figure_page_url",
            "image_id",
            "dom_id",
            "filename_hint",
            "asset_order",
            "source_order",
            "alternatives",
            "preview_accepted",
            "provenance",
            "source_page_url",
            "source_path",
            "source_asset_format",
            "source_filename",
            "formula_urls",
            "format",
            "asset_type",
            "background_color",
        )
        if row.get(k)
    }

    def register(role, *, source=None, part_id=None, tier=None, selected=True):
        native = role in {"structured_markdown", "viewer_entry"}
        path = source or obj.origins[0].source
        location = asdict(path)
        if not native:
            location = {**locator, "source": location}
        elif role == "viewer_entry":
            location = {"url": locator.get("figure_page_url"), "source": location}
        rid = _representation_id(obj, role, asdict(path), part_id, tier)
        state = "no_binary_required" if native else "not_requested"
        if role == "viewer_entry":
            state = row.get("viewer_status") or state
        obj.representations.append(
            Representation(
                rid,
                role,
                location,
                "not_applicable"
                if native
                else row.get("binding_status") or "ambiguous",
                tier,
                state,
                part_id=part_id,
                selected=selected,
                binary_required=not native and selected,
                source_kind=row.get("source_kind") if not native else None,
            )
        )

    if obj.parts:
        for part in obj.parts:
            register("structured_markdown", source=part.source, part_id=part.part_id)
    elif row.get("no_binary_required") and obj.kind not in {"table", "video"}:
        expression = next(
            (o.source for o in obj.origins if o.role == "expression"), None
        )
        register("structured_markdown", source=expression)
    media = any(
        locator.get(k)
        for k in (
            "url",
            "download_url",
            "preview_url",
            "full_size_url",
            "source_href",
            "image_id",
        )
    )
    if row.get("no_binary_required") and media and obj.kind == "formula":
        register(
            "image",
            source=next(o.source for o in obj.origins if o.role == "image"),
            selected=False,
        )
    elif not row.get("no_binary_required") and (
        media
        or not obj.parts
        and not row.get("viewer_status")
        and not _missing_source_representation(obj)
    ):
        role = (
            "attachment_file" if obj.kind in {"attachment", "source_data"} else "image"
        )
        tiers = (
            role == "image"
            and locator.get("preview_url")
            and locator.get("full_size_url")
            and locator["preview_url"] != locator["full_size_url"]
        )
        source = next((o.source for o in obj.origins if o.role == role), None)
        if tiers:
            for tier in ("full_size", "preview"):
                register(
                    role,
                    tier=tier,
                    source=source,
                    selected=tier == (row.get("download_tier") or "full_size"),
                )
        else:
            register(role, source=source)
    if locator.get("figure_page_url"):
        viewer = next((o.source for o in obj.origins if o.role == "viewer_entry"), None)
        register("viewer_entry", source=viewer)


@dataclass
class ObjectRegistry:
    article_id: str
    provider: str
    source_url: str
    route_kind: str
    discovery_complete: bool
    objects: dict[str, PaperObject] = field(default_factory=dict)
    media_files: dict[str, MediaFile] = field(default_factory=dict)

    def declare(self, rows: Sequence[dict[str, Any]]) -> None:
        unique_anchors(rows)
        unresolved: Counter[str] = Counter()
        for row in rows:
            bind_identity(row, self.article_id, self.provider, unresolved)
        parents = {o.source_anchor: key for key, o in self.objects.items()}
        parents.update({row["source_anchor"]: row["object_id"] for row in rows})
        for row in rows:
            oid = row["object_id"]
            if oid not in self.objects:
                obj = _new_object(row, len(self.objects), parents)
                _declare(obj, row)
                self.objects[oid] = obj
            elif row.get("origins"):
                known = self.objects[oid]
                additions = tuple(_origin(o) for o in row["origins"])
                if additions[0] != known.origins[0]:
                    known.binding_issue = "object_binding_unresolved"
                known.origins = tuple(dict.fromkeys((*known.origins, *additions)))

        for row in rows:
            owner = self.objects[row["object_id"]]
            for rep in owner.representations:
                if rep.selected and rep.role in {"image", "attachment_file"}:
                    if (
                        row.setdefault("representation_id", rep.representation_id)
                        != rep.representation_id
                    ):
                        owner.binding_issue = "object_binding_unresolved"
                    break
            for role, target, item in owner.embedded_objects():
                child = self.objects[target]
                if not child.parent_object_id:
                    child.parent_object_id = owner.object_id
                    child.parent_role = child.parent_role or role
                    # Inline media are declared while reading a field, before
                    # its enclosing material is registered.
                    if owner.region == "supplementary" and (
                        isinstance(item, MathInline)
                        or item.role in {"image", "figure", "formula", "table_body"}
                    ):
                        child.region = owner.region
                        child.origins = tuple(
                            replace(o, region=owner.region)
                            if o.role != "reference"
                            else o
                            for o in child.origins
                        )

    def set_media_targets(self, rows: Sequence[Mapping[str, Any]]) -> None:
        """Resolve publisher locators by unchanged source object identity."""
        for row in rows:
            obj = self.objects.get(row.get("object_id", ""))
            if not obj:
                continue
            for rep in obj.representations:
                if rep.role in {"image", "attachment_file"} and rep.selected:
                    rep.source_locator = {
                        **rep.source_locator,
                        **{
                            k: row[k]
                            for k in (
                                "download_url",
                                "full_size_url",
                                "preview_url",
                                "source_url",
                                "original_url",
                                "source_href",
                                "url",
                                "archive_state",
                                "not_archived_reason",
                                "filename_hint",
                            )
                            if row.get(k)
                        },
                    }
                    if row.get("link"):
                        rep.source_locator["url"] = row["link"]
                    if row.get("archive_state") == "downloadable":
                        rep.source_locator.pop("not_archived_reason", None)

    def _bind_links(self, sections) -> None:
        """Resolve native targets after the last definition, including forward references."""
        from .segments import ListBlock, Paragraph, Styled

        candidates: dict[str, set[str]] = defaultdict(set)
        attachments: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
        viewers: dict[str, set[str]] = defaultdict(set)
        for obj in self.objects.values():
            if obj.kind in {"attachment", "source_data"}:
                for origin in obj.origins:
                    if origin.role not in {"definition", "reference"}:
                        continue
                    ref = origin.source
                    attachments[ref.resource_id, ref.node_path].append(
                        (obj.object_id, origin.role)
                    )
            for rep in obj.representations:
                if rep.role == "viewer_entry" and (
                    url := rep.source_locator.get("url")
                ):
                    viewers[url].add(obj.object_id)
            for key in obj.reference_targets:
                candidates[key.lstrip("#")].add(obj.object_id)

        page = urldefrag(self.source_url).url

        def bind(item):
            if isinstance(item, Link):
                children = tuple(map(bind, item.children))
                if item.source.role == "anchor":
                    return item
                controls = attachments.get(
                    (item.source.resource_id, item.source.node_path), ()
                )
                if len(controls) == 1:
                    attachment, role = controls[0]
                    source = (
                        replace(item.source, role="attachment")
                        if role == "definition"
                        else item.source
                    )
                    return replace(
                        item,
                        source=source,
                        children=children,
                        target_object_id=attachment,
                    )
                if not item.target_ids:
                    address, fragment = urldefrag(item.destination)
                    matches = (
                        candidates.get(unquote(fragment), set())
                        if fragment and address == page
                        else viewers.get(item.destination, set())
                    )
                    if len(matches) == 1:
                        return replace(
                            item,
                            children=children,
                            target_object_id=next(iter(matches)),
                        )
                    return replace(item, children=children)
                owners = {
                    oid for key in item.target_ids for oid in candidates.get(key, ())
                }
                target = next(iter(owners)) if len(owners) == 1 else None
                href = item.destination
                if not href and target and len(item.target_ids) == 1:
                    href = page + "#" + item.target_ids[0]
                elif href.startswith("#") and item.source.role != "document_link":
                    href = page + href
                return replace(
                    item, target_object_id=target, destination=href, children=children
                )
            if isinstance(item, Styled):
                return replace(item, children=tuple(map(bind, item.children)))
            if isinstance(item, Paragraph):
                return replace(item, content=tuple(map(bind, item.content)))
            if isinstance(item, ListBlock):
                return replace(
                    item, items=tuple(tuple(map(bind, row)) for row in item.items)
                )
            return item

        for section in sections:
            section.segments = tuple(map(bind, section.segments))
            section.rich_heading = tuple(map(bind, section.rich_heading))
        for obj in self.objects.values():
            obj.rich_title = tuple(map(bind, obj.rich_title))
            obj.rich_caption = tuple(map(bind, obj.rich_caption))
            obj.notes = tuple(map(bind, obj.notes))
            obj.parts = tuple(
                replace(
                    part,
                    groups=tuple(
                        replace(
                            group,
                            rows=tuple(
                                tuple(
                                    replace(
                                        cell, content=tuple(map(bind, cell.content))
                                    )
                                    for cell in row
                                )
                                for row in group.rows
                            ),
                        )
                        for group in part.groups
                    ),
                )
                for part in obj.parts
            )

    def for_article(self, sections, assets, failures, profile) -> ObjectRegistry:
        """Materialize acquisition for one request without changing source declarations."""
        objects = {
            oid: replace(
                o,
                representations=[
                    replace(r, evidence=dict(r.evidence)) for r in o.representations
                ],
            )
            for oid, o in self.objects.items()
        }
        result = replace(self, objects=objects, media_files={})
        result._bind_links(sections)
        boxes = {o.source_anchor: o for o in objects.values() if o.kind == "box"}
        for section in sections:
            if (
                section.kind == "floating_box"
                and section.heading
                and (box := boxes.get(section.source_selector))
            ):
                box.section_id = section.section_id
                box.origins = tuple(
                    replace(o, section_id=section.section_id) for o in box.origins
                )
            for item in walk_content((*section.rich_heading, *section.segments)):
                if (
                    isinstance(item, Link)
                    and item.source.role == "attachment"
                    and item.target_object_id
                ):
                    obj = objects[item.target_object_id]
                elif isinstance(item, MathInline) and item.formula_object_id:
                    obj = objects[item.formula_object_id]
                elif isinstance(item, ObjectEmbed):
                    obj = objects[item.object_id]
                else:
                    continue
                if obj.section_id:
                    continue
                obj.section_id = section.section_id
                obj.origins = tuple(
                    replace(o, section_id=o.section_id or section.section_id)
                    for o in obj.origins
                )
        # A nested cell graphic may have been discovered while its parent table was being read.
        # Order definitions by their source container, independently of download order.
        children: dict[str, list[PaperObject]] = defaultdict(list)
        for obj in objects.values():
            if obj.parent_object_id:
                parent = objects[obj.parent_object_id]
                if not parent.section_id and obj.section_id:
                    parent.section_id = obj.section_id
                    parent.origins = tuple(
                        replace(o, section_id=parent.section_id) for o in parent.origins
                    )
                children[obj.parent_object_id].append(obj)
        ordered: dict[str, PaperObject] = {}

        def place(obj):
            obj.source_order = len(ordered)
            ordered[obj.object_id] = obj
            for child in children.get(obj.object_id, ()):
                child.section_id = child.section_id or obj.section_id
                child.origins = tuple(
                    replace(o, section_id=o.section_id or child.section_id)
                    for o in child.origins
                )
                place(child)

        for obj in objects.values():
            if not obj.parent_object_id:
                place(obj)
        if len(ordered) != len(objects):
            raise ValueError("Invalid object owner")
        result.objects = ordered
        rows = result.transfer_rows()
        by_id = {row["object_id"]: row for row in rows}
        by_origin = {(obj.kind, obj.source_anchor): obj for obj in objects.values()}
        # Acquisition may complete a declared representation. It cannot supply a
        # missing source identity, relocate a declaration, or repair a conflicting key.
        for failed, records in ((False, assets), (True, failures)):
            for record in records:
                oid = record.get("object_id")
                anchor = record.get("source_anchor") or record.get("anchor_key")
                by_key = (
                    by_origin.get((source_kind(record), anchor)) if anchor else None
                )
                owner = objects.get(oid) or by_key
                if owner is None:
                    # Discovery failures (e.g. a whole unavailable attachment index)
                    # stay at the request level. Never attach one by URL or title.
                    if not failed or oid:
                        result.discovery_complete = False
                    continue
                row = by_id[owner.object_id]
                if (
                    (oid and oid != owner.object_id)
                    or (anchor and anchor != owner.source_anchor)
                    or (
                        record.get("kind")
                        and record["kind"] != row["kind"]
                        and source_kind(record) != owner.kind
                    )
                    or (
                        record.get("representation_id")
                        and record["representation_id"] != row.get("representation_id")
                    )
                ):
                    owner.binding_issue = "object_binding_unresolved"
                    if by_key is not None:
                        by_key.binding_issue = "object_binding_unresolved"
                    continue
                if failed:
                    row.setdefault("failures", []).append(dict(record))
                else:
                    row.update(record, object_id=owner.object_id, section=owner.region)
        if profile is None:
            attempted = [r for r in rows if r.get("path") or r.get("failures")]
            if any(r["section"] in {"supplementary", "appendix"} for r in attempted):
                profile = "all"
            else:
                profile = "body" if attempted else "none"
        result.record_acquisition(rows, profile)
        # The provider still owns the original URLs for authenticated transfers.
        # Strip expiring parameters only on the detached, article-facing inventory.
        for obj in result.objects.values():
            for rep in obj.representations:
                rep.source_locator = public_data(rep.source_locator)
                rep.evidence = public_data(rep.evidence)
        return result

    def record_acquisition(
        self, rows: Sequence[Mapping[str, Any]], profile: str
    ) -> None:
        """Only media evidence changes here. It cannot create or merge origins."""
        for row in rows:
            obj = self.objects[row["object_id"]]
            requested = profile == "all" or (
                profile == "body" and obj.region not in {"supplementary", "appendix"}
            )
            for rep in obj.representations:
                if rep.role not in {"image", "attachment_file"}:
                    continue
                tier = row.get("download_tier")
                if rep.download_tier and tier in {"preview", "full_size"}:
                    rep.selected = rep.download_tier == tier
                rep.binary_required = requested and rep.selected
                rep.acquisition_status = "not_requested"
                rep.media_id = None
                rep.evidence = {}
                rep.suspected_reasons = []
                rep.preview_accepted = None
                rep.capture_kind = rep.conversion = None
                rep.source_kind = row.get("source_kind") or rep.source_kind
                if not rep.binary_required:
                    continue
                rep.download_tier = rep.download_tier or tier
                rep.capture_kind = row.get("capture_kind")
                rep.conversion = row.get("conversion")
                rep.binding_status = row.get("binding_status") or rep.binding_status
                rep.preview_accepted = (
                    row.get("preview_accepted") is True if tier == "preview" else None
                )
                rep.suspected_reasons = list(row.get("suspected_reasons", ()))
                rep.evidence = {
                    k: row[k]
                    for k in (
                        "failures",
                        "unavailable",
                        "download_url",
                        "source_url",
                        "source_path",
                        "full_size_url",
                        "preview_url",
                        "original_url",
                        "recovery_attempts",
                        "reused_from",
                        "body_positions",
                        "content_type",
                        "provenance",
                        "asset_timing",
                        "asset_route",
                        "final_fetcher",
                        "browser_backend",
                    )
                    if row.get(k)
                }
                if path := row.get("path"):
                    mid = "media_" + hashlib.sha256(str(path).encode()).hexdigest()[:24]
                    self.media_files[mid] = MediaFile(
                        mid,
                        str(path),
                        "local",
                        row.get("sha256"),
                        row.get("downloaded_bytes"),
                        row.get("content_type"),
                        row.get("width"),
                        row.get("height"),
                        "pending",
                    )
                    rep.media_id = mid
                    rep.acquisition_status = "available"
                elif row.get("failures"):
                    rep.acquisition_status = "failed"
                else:
                    rep.acquisition_status = "not_archived"
        bound = {
            r.media_id for obj in self.objects.values() for r in obj.representations
        }
        self.media_files = {k: v for k, v in self.media_files.items() if k in bound}

    def transfer_rows(self) -> list[dict[str, Any]]:
        """Expose request identity and transfer evidence without rendering content."""
        rows = []
        for obj in self.objects.values():
            row: dict[str, Any] = dict(
                object_id=obj.object_id,
                kind={
                    "figure_panel": "figure",
                    "table_graphic": "table",
                    "attachment": "supplementary",
                }.get(obj.kind, obj.kind),
                section=obj.region,
            )
            if obj.kind == "source_data":
                row["asset_kind"] = "source_data"
            if obj.kind == "video" and not obj.representations:
                row["no_binary_required"] = True
            for rep in obj.representations:
                if rep.role == "viewer_entry":
                    row.update(
                        figure_page_url=rep.source_locator.get("url"),
                        viewer_status=rep.acquisition_status,
                    )
                elif rep.role == "structured_markdown":
                    row.setdefault(
                        "no_binary_required",
                        obj.kind != "formula" or obj.structured_formula(),
                    )
                    row.setdefault("representation_id", rep.representation_id)
                    if obj.kind == "table":
                        row["table_render_kind"] = "structured"
                elif (
                    rep.role == "image"
                    and obj.kind == "formula"
                    and not rep.selected
                    and row.get("no_binary_required")
                ):
                    row.update(
                        {k: v for k, v in rep.source_locator.items() if k != "source"}
                    )
                elif rep.selected:
                    row.update(
                        {k: v for k, v in rep.source_locator.items() if k != "source"}
                    )
                    row.update(rep.evidence)
                    row.update(
                        representation_id=rep.representation_id,
                        no_binary_required=False,
                        download_tier=rep.download_tier,
                        binding_status=rep.binding_status,
                        preview_accepted=_preview_acceptance(
                            rep.source_locator,
                            rep.acquisition_status,
                            rep.preview_accepted,
                        ),
                        source_kind=rep.source_kind,
                        capture_kind=rep.capture_kind,
                        conversion=rep.conversion,
                        suspected_reasons=rep.suspected_reasons,
                    )
                    if rep.media_id:
                        media = self.media_files[rep.media_id]
                        row.update(
                            path=media.path,
                            downloaded_bytes=media.byte_count,
                            width=media.width,
                            height=media.height,
                            sha256=media.sha256,
                        )
            if row.get("url"):
                if obj.kind == "table" and not obj.parts:
                    row["table_render_kind"] = "image"
                row["link"] = row["url"]
                row.setdefault("original_url", row["url"])
            rows.append(row)
        return rows

    def asset_rows(self, *, index_root: Path | None = None) -> list[dict[str, Any]]:
        resolve = self.resolve
        if index_root and self.media_files:
            # Only the displayed links are archive-relative. Physical file
            # verification below still needs the original acquisition paths.
            files = {}
            for mid, file in self.media_files.items():
                path, scope = stored_path(index_root, index_root / file.path)
                if scope == "archive":
                    files[mid] = replace(file, path=path)
            resolve = replace(self, media_files=files).resolve
        rows = self.transfer_rows()
        for row in rows:
            obj = self.objects[row["object_id"]]
            parent = self.objects.get(obj.parent_object_id or "")
            row.update(
                asset_id=obj.object_id,
                heading=obj.label,
                title=inline_text(obj.rich_title, resolve)
                if obj.rich_title
                else obj.title,
                caption="\n".join(segment_text(c, resolve) for c in obj.rich_caption)
                if obj.rich_caption
                else obj.caption,
                footnotes=[segment_text(c, resolve) for c in obj.notes],
                render_state="inline" if obj.section_id else None,
                key=obj.source_anchor,
                section_id=obj.section_id,
                source_anchor=obj.source_anchor,
                anchor_key=obj.source_anchor,
                parent_role=obj.parent_role,
                parent_anchor=parent.source_anchor if parent else None,
                parent_object_id=obj.parent_object_id,
                caption_bound=obj.caption_bound,
                source_alt=obj.source_alt,
                export_order=obj.export_order,
                formula_source=obj.formula_source,
                formula_local=obj.formula_local,
                origins=[asdict(o) for o in obj.origins],
                reference_targets=list(obj.reference_targets),
                table_body_status=obj.table_body_status,
                binding_issue=obj.binding_issue,
            )
        return rows

    def validate(self) -> None:
        """Reject dangling model links before any projection or cache reuse."""
        rep_ids: set[str] = set()
        for order, (oid, obj) in enumerate(self.objects.items()):
            if oid != obj.object_id or oid != identity(
                self.article_id, self.provider, obj.kind, obj.source_anchor
            ):
                raise ValueError("Object key does not match its recorded origin")
            if type(obj.source_order) is not int or obj.source_order != order:
                raise ValueError("Invalid object source order")
            if not obj.origins or (
                not obj.representations and not _missing_source_representation(obj)
            ):
                raise ValueError("Missing object source or representation")
            owners = {oid}
            parent = obj.parent_object_id
            while parent:
                if parent not in self.objects or parent in owners:
                    raise ValueError("Invalid object owner")
                owners.add(parent)
                parent = self.objects[parent].parent_object_id
            parts = [p.part_id for p in obj.parts]
            represented = [r.part_id for r in obj.representations if r.part_id]
            if parts != represented or len(parts) != len(set(parts)):
                raise ValueError("Invalid table representation")
            multiple_images = sum(r.role == "image" for r in obj.representations) > 1
            for rep in obj.representations:
                ref = rep.source_locator.get("source", rep.source_locator)
                if not rep.part_id and not any(
                    ref == asdict(o.source) for o in obj.origins
                ):
                    raise ValueError("Invalid representation origin")
                key = _representation_id(
                    obj,
                    rep.role,
                    ref,
                    rep.part_id,
                    rep.download_tier
                    if multiple_images and rep.role == "image"
                    else None,
                )
                if rep.representation_id != key or key in rep_ids:
                    raise ValueError("Invalid representation identity")
                rep_ids.add(rep.representation_id)
                if rep.part_id and (
                    rep.role != "structured_markdown"
                    or rep.acquisition_status != "no_binary_required"
                ):
                    raise ValueError("Invalid structured representation")
                if rep.role in {"structured_markdown", "viewer_entry"}:
                    if rep.binary_required or rep.media_id:
                        raise ValueError("Invalid non-binary representation")
                elif (rep.acquisition_status == "available") != bool(rep.media_id):
                    raise ValueError("Invalid media availability")
                if rep.media_id and rep.media_id not in self.media_files:
                    raise ValueError("Missing representation media")
            for part in obj.parts:
                cells = {
                    c.cell_id
                    for group in part.groups
                    for row in group.rows
                    for c in row
                }
                for line in part.grid:
                    for slot in line:
                        key = getattr(
                            slot, "cell_id", getattr(slot, "owner_cell_id", None)
                        )
                        if key is not None and key not in cells:
                            raise ValueError("Missing physical cell")
                for group in part.groups:
                    for row in group.rows:
                        for cell in row:
                            validate_references(cell.content, self)
            validate_references((*obj.rich_title, *obj.rich_caption, *obj.notes), self)

    def image_url(self, obj: PaperObject) -> str:
        image = next(
            (r for r in obj.representations if r.role == "image" and r.selected), None
        )
        if not image:
            return ""
        local = self.media_files.get(image.media_id or "")
        return (
            local.path
            if local
            else image.source_locator.get("url")
            or image.source_locator.get("source_url", "")
        )

    def _link_target(self, link: Link) -> Fragment:
        obj = self.objects[link.target_object_id or ""]
        for rep in obj.representations:
            if (
                rep.role == "viewer_entry"
                and link.destination == rep.source_locator.get("url")
            ):
                return Fragment(link.destination).mark(
                    obj.object_id, "cross_reference", rep.representation_id
                )
            if rep.selected and rep.role == "attachment_file":
                media = self.media_files.get(rep.media_id or "")
                url = media.path if media else rep.source_locator.get("url")
                if url:
                    target = Fragment.local(url, url) if media else Fragment(url)
                    return target.mark(
                        obj.object_id, "attachment", rep.representation_id
                    )
        return Fragment("")

    def resolve(self, embed: ObjectEmbed | Link | MathInline) -> str:
        return self.render(embed).text

    def _cell_object(self, embed: ObjectEmbed | Link | MathInline) -> Fragment:
        if isinstance(embed, (Link, MathInline)):
            return self.render(embed)
        if embed.role in {"image", "formula"}:
            return self._media(embed, html=True)
        return self.render(embed)

    def _media(self, embed: ObjectEmbed, *, html: bool = False) -> Fragment:
        from html import escape

        from ..markdown.images import short_image_alt
        from ..markdown.inline_tokens import escape_markdown_text, link_destination

        obj = self.objects[embed.object_id]
        attachment = embed.role == "attachment"
        role = "attachment_file" if attachment else "image"
        rep = next(
            (r for r in obj.representations if r.role == role and r.selected), None
        )
        if rep is None:
            return Fragment(obj.label or obj.title or "")
        if obj.kind == "formula" and rep.evidence.get("unavailable"):
            return Fragment("[Formula unavailable]").mark(
                obj.object_id, "definition", rep.representation_id
            )
        file = self.media_files.get(rep.media_id or "")
        url = (
            file.path
            if file
            else rep.source_locator.get("url")
            or rep.source_locator.get("source_url")
            or rep.source_locator.get("source_href")
        )
        if not url:
            return Fragment(obj.label or obj.title or "")
        if (
            html
            and not file
            and obj.kind == "table_graphic"
            and obj.source_alt
            and url.startswith("data:image/svg+xml;base64,")
            and re.fullmatch(
                r"#[0-9a-fA-F]{6}",
                color := rep.source_locator.get("background_color", ""),
            )
        ):
            # Retain the text of a source-labelled vector without emitting a data URL.
            return Fragment(
                f'<span style="background-color:{color}">{escape(obj.source_alt)}</span>'
            ).mark(obj.object_id, "inline_media", rep.representation_id)
        encoded = escape(url) if html else link_destination(url)
        dest = (
            Fragment.local(encoded, file.path, html=html) if file else Fragment(encoded)
        )
        if attachment:
            label = escape_markdown_text(obj.label or "Supplementary material")
            body = dest.wrap(f"[{label}](", ")")
        elif html:
            if urlsplit(url).scheme not in {"", "http", "https"}:
                raise ValueError("Invalid table image reference")
            body = dest.wrap('<img src="', f'" alt="{escape(obj.source_alt or "")}">')
        else:
            kind = "figure" if obj.kind == "figure_panel" else obj.kind
            parent = (
                self.objects.get(obj.parent_object_id or "")
                if obj.kind == "figure_panel"
                else None
            )
            alt = short_image_alt(
                kind, obj.label or obj.source_alt, parent.label if parent else None
            )
            body = dest.wrap(f"![{alt}](", ")")
        return body.mark(
            obj.object_id,
            "attachment" if attachment else "inline_media",
            rep.representation_id,
        )

    def render(self, embed: ObjectEmbed | Link | MathInline) -> Fragment:
        if isinstance(embed, Link):
            return self._link_target(embed)
        if isinstance(embed, MathInline):
            assert embed.formula_object_id
            obj = self.objects[embed.formula_object_id]
            rep = obj.representation("structured_markdown")
            return render_math(embed).mark(
                obj.object_id, "definition", rep.representation_id
            )
        obj = self.objects[embed.object_id]
        if embed.role in {"attachment", "image", "formula", "figure"}:
            return self._media(embed)
        if embed.role == "table_body":
            from ..extraction.table_parts import table_fragment

            part = next(p for p in obj.parts if p.part_id == embed.part_id)
            rep = obj.representation("structured_markdown", part.part_id)
            return table_fragment(part, resolve=self._cell_object).mark(
                obj.object_id, "table_body", rep.representation_id, part.part_id
            )
        if embed.role == "note":
            notes = obj.notes
            if embed.source.role == "table_note":
                notes = (notes[embed.source.ordinal],)
            return Fragment.join(
                "\n\n", (render_segment(s, self.render) for s in notes)
            ).mark(obj.object_id, "note")
        if embed.role == "caption" and embed.source.role == "figure_caption":
            # A composite figure has one shared caption and separately located panels.
            structured = next(
                (
                    r.representation_id
                    for r in obj.representations
                    if r.role == "structured_markdown" and obj.kind == "figure"
                ),
                None,
            )
            return render_segment(
                obj.rich_caption[embed.source.ordinal], self.render
            ).mark(obj.object_id, "description", structured)
        title = (
            render_inline(obj.rich_title, self.render)
            if obj.rich_title
            else Fragment(obj.title or "")
        )
        if embed.role == "table" or (
            embed.role == "caption" and embed.source.role == "figure_title"
        ):
            prefix = (
                f"**{obj.label}**"
                if obj.label and embed.source.role != "table_title"
                else ""
            )
            return Fragment.join(
                " ", [t for t in (Fragment(prefix), title) if t.text]
            ).mark(obj.object_id, "caption")
        if embed.role == "caption":
            body = (
                Fragment.join(
                    "\n\n", (render_segment(s, self.render) for s in obj.rich_caption)
                )
                if obj.rich_caption
                else Fragment(obj.caption or "")
            )
            if obj.kind != "table":
                body = Fragment.join(
                    " ", [t for t in (title, body) if t.text] or [obj.label or ""]
                )
            return body.mark(obj.object_id, "description")
        return Fragment(obj.label or obj.title or "").mark(obj.object_id, "definition")


def validate_references(
    items: Iterable[Inline | Segment], registry: ObjectRegistry | None
) -> None:
    for item in walk_content(items):
        if isinstance(item, ObjectEmbed):
            oid = item.object_id
        elif isinstance(item, Link) and item.target_object_id:
            oid = item.target_object_id
        elif isinstance(item, MathInline) and item.formula_object_id:
            oid = item.formula_object_id
        else:
            continue
        if registry is None or oid not in registry.objects:
            raise ValueError("Missing referenced object")
        if (
            isinstance(item, ObjectEmbed)
            and item.role == "table_body"
            and not any(p.part_id == item.part_id for p in registry.objects[oid].parts)
        ):
            raise ValueError("Missing embedded table part")


def registry_from_payload(value: Mapping[str, Any]) -> ObjectRegistry:
    from ..extraction.table_grid import table_part_from_payload

    records: dict[str, PaperObject] = {}
    for oid, raw in value["objects"].items():
        if raw.get("kind") == "table" and "table_body_status" not in raw:
            raise ValueError("Missing table body status")
        if any(
            type(r.get(k)) is not bool
            for r in raw["representations"]
            for k in ("selected", "binary_required")
        ):
            raise ValueError("Missing representation obligation")
        record = PaperObject(
            **{
                **raw,
                "origins": tuple(_origin(o) for o in raw["origins"]),
                "reference_targets": tuple(raw["reference_targets"]),
                "parts": tuple(table_part_from_payload(p) for p in raw["parts"]),
                "representations": [
                    Representation(**r) for r in raw["representations"]
                ],
                "rich_title": tuple(inline_from_payload(i) for i in raw["rich_title"]),
                "rich_caption": tuple(
                    segment_from_payload(s) for s in raw["rich_caption"]
                ),
                "notes": tuple(segment_from_payload(s) for s in raw["notes"]),
            }
        )
        records[oid] = record
    registry = ObjectRegistry(
        **{
            **value,
            "objects": records,
            "media_files": {
                mid: MediaFile(**raw) for mid, raw in value["media_files"].items()
            },
        }
    )
    registry.validate()
    return registry


def source_kind(a):
    if a.get("asset_kind") == "source_data":
        return "source_data"
    if a.get("parent_role") == "panel":
        return "figure_panel"
    if a.get("parent_role") in {"table_cell", "table_note"} and a["kind"] != "formula":
        return "table_graphic"
    if a.get("kind") in {"supplementary", "attachment", "supplement"}:
        return "attachment"
    return a.get("kind", "attachment")


def _document_objects(envelope):
    if envelope.target == "supplementary":
        return (
            envelope.supplementary.object_registry if envelope.supplementary else None
        )
    return getattr(getattr(envelope, "article", None), "object_registry", None)


def source_objects(envelope, state, *, index_root=None):
    """Resolve attached file ordinals against the original object identities."""
    document = _document_objects(envelope)
    materials = envelope.supplementary.assets if envelope.supplementary else ()
    if document is not None:
        rows = document.asset_rows(index_root=index_root)
        by_id = {row["object_id"]: row for row in rows}
        for n, material in enumerate(materials):
            if row := by_id.get(material.get("object_id")):
                row["material_order"] = n
        return rows
    rows = [dict(a) for a in state.assets] if envelope.target == "paper" else []
    groups = {(source_kind(a), source_anchor(a)): a for a in rows if source_anchor(a)}
    for n, material in enumerate(materials):
        row = groups.get((source_kind(material), source_anchor(material)))
        if row is None or "material_order" in row:
            row = dict(material)
            rows.append(row)
        row.update(section="supplementary", material_order=n)
    unbound: Counter[str] = Counter()
    for row in rows:
        bind_identity(row, state.doi or state.source_url, state.provider, unbound)
    return rows


def bound_assets(envelope, state, *, index_root=None):
    from ..extraction.html.assets.media import verify_image_record

    rows = source_objects(envelope, state, index_root=index_root)
    for row in rows:
        if row.get("path") and source_kind(row) in {
            "figure",
            "figure_panel",
            "table",
            "table_graphic",
        }:
            verify_image_record(row, state.doi or "")
    return rows


def audit_objects(envelope, state, profile, *, index_root=None):
    from ..quality.assets import build_asset_quality_summary

    rows = bound_assets(envelope, state, index_root=index_root)
    audit = build_asset_quality_summary(
        rows, asset_profile=profile, archive_enabled=True
    )
    diagnostics = {d.object_id: d for d in audit.diagnostics}
    for row in rows:
        if source_kind(row) == "attachment" and (
            diagnostics[row["object_id"]].real_mime or ""
        ).startswith("image/"):
            from ..extraction.html.assets.media import verify_image_record

            verify_image_record(row, state.doi or "")
    return rows, diagnostics


def missing_table_body(asset: Mapping[str, Any]) -> bool:
    """A declaration without a grid, downloadable rendition or viewer URL."""
    return (
        asset.get("table_body_status") == "missing"
        and not asset.get("representation_id")
        and not asset.get("figure_page_url")
    )


def object_totals(envelope, profile):
    from ..targeted_assets import context_from_envelope

    state = context_from_envelope(envelope)
    rows = source_objects(envelope, state)
    kinds: dict[str, Counter] = defaultdict(Counter)
    files = set()
    obligations = Counter(body=0, supplementary=0)
    pdf: Counter[str] = Counter()
    for a in rows:
        region = a.get("section") or "body"
        kind = source_kind(a)
        kinds[region][kind] += 1
        if a.get("path") and Path(a["path"]).is_file():
            files.add(Path(a["path"]).resolve())
        if kind == "pdf_extracted_image":
            pdf["discovered"] += 1
            pdf["local"] += int(bool(a.get("path") and Path(a["path"]).is_file()))
        elif (
            a.get("no_binary_required")
            or missing_table_body(a)
            or kind in {"box", "decoration"}
            or (
                a.get("viewer_status")
                and not a.get("url")
                and not a.get("download_url")
            )
        ):
            continue
        elif region == "supplementary":
            if profile == "all":
                obligations["supplementary"] += 1
        elif profile == "all" or (profile == "body" and region != "appendix"):
            obligations["body"] += 1
    return dict(
        object_counts=dict(kinds),
        media_files=len(files),
        media_obligations=dict(obligations),
        pdf_exports=dict(pdf),
    )


OBJECTS_SCHEMA_VERSION = 2


def _part_index(part, visibility, *, include_payload):
    item = dict(
        part_id=part.part_id,
        source=asdict(part.source),
        status=part.status,
        reasons=list(part.reasons),
        format=part.format,
        visibility=visibility,
        rows=sum(len(g.rows) for g in part.groups),
        columns=max((len(row) for row in part.grid), default=0),
    )
    if include_payload:
        item["payload"] = asdict(part)
    return item


def _archive_media(root, row, diagnosis, rep, file):
    from ..quality.media import verified_media

    path, scope = stored_path(root, file.path)
    mid = "media_" + hashlib.sha256(path.encode()).hexdigest()[:24]
    mime = diagnosis.real_mime
    evidence = {**row, "path": path, "scope": scope, "real_mime": mime}
    # PDF bytes are the converter's opaque export. No image-quality judgement.
    if source_kind(row) == "pdf_extracted_image":
        verified = bool(diagnosis.byte_count and diagnosis.sha256)
    else:
        media = verified_media(root, evidence)
        verified = media is not None
        if media:
            mime = media.mime_type
    status = (
        "verified" if verified else "corrupt" if diagnosis.byte_count else "missing"
    )
    archived = MediaFile(
        mid,
        path,
        scope,
        diagnosis.sha256,
        diagnosis.byte_count,
        mime,
        diagnosis.width,
        diagnosis.height,
        status,
    )
    binding = row.get("binding_status") or rep.binding_status
    if (
        binding == "bound"
        and verified
        and source_kind(row) in {"attachment", "source_data", "formula"}
    ):
        binding = "verified"
    if source_kind(row) == "pdf_extracted_image" and verified:
        binding = "verified"
    indexed = replace(
        rep,
        media_id=mid,
        binding_status=binding,
        acquisition_status="available" if verified else "failed",
        suspected_reasons=diagnosis.suspected_reasons,
        preview_accepted=diagnosis.preview_accepted
        if rep.download_tier == "preview"
        else None,
    )
    return archived, indexed


def registry(envelope, state, root, inventory, positions, profile=None):
    """Project source objects and their selected renditions onto one frozen output."""
    profile = profile or envelope.quality.asset_summary.profile
    materials = envelope.supplementary
    independent = envelope.target == "supplementary"
    if independent:
        profile = "all" if materials and materials.operation == "download" else "none"
    rows, diagnostics = audit_objects(envelope, state, profile, index_root=root)
    document = _document_objects(envelope)
    if document is None:
        document = ObjectRegistry(
            state.doi or state.source_url,
            state.provider,
            state.source_url,
            state.route_kind,
            state.discovery_complete,
        )
        document.declare(rows)
        document.record_acquisition(
            rows, "all" if state.route_kind == "pdf" else profile
        )
    cursors = getattr(envelope, "_render_map", RenderMap())
    structured = (
        materials.structured_tables(document)
        if independent and materials and materials.operation == "download"
        else set()
    )
    media: dict[str, MediaFile] = {}
    objects = []
    for n, row in enumerate(rows):
        oid = row["object_id"]
        obj = document.objects[oid]
        occurrences = positions.get(oid, positions.get(n, []))
        visibility = cursors.visibility(oid)
        if (oid, None) not in cursors.definitions and obj.parent_object_id:
            visibility = cursors.visibility(obj.parent_object_id)
        if obj.parent_object_id in structured and obj.parent_role in {
            "table_cell",
            "title",
            "caption",
            "table_note",
        }:
            # An embedded image in a standalone table is part of that
            # material, not an additional supplementary index entry.
            visibility = "fully_rendered"
        if state.route_kind == "pdf":
            visibility = "fully_rendered" if occurrences else "omitted_by_request"
        material = None
        if "material_order" in row:
            pos = row["material_order"]
            material = dict(inventory["items"][pos], object_id=oid, source_order=pos)
            visibility = "fully_rendered"
            if material.get("path"):
                material["path"], material["scope"] = stored_path(
                    root, material["path"]
                )
        definition = next(
            (o for o in occurrences if o["role"] != "cross_reference"), None
        )
        active = definition["section_id"] if definition else obj.section_id
        entry = asdict(
            replace(
                obj,
                representations=[],
                parts=(),
                title=row.get("title") if obj.rich_title else obj.title,
                caption=row.get("caption") if obj.rich_caption else obj.caption,
                rich_title=(),
                rich_caption=(),
                notes=(),
                section_id=active,
                supplementary=material,
                occurrences=occurrences,
            )
        )
        for name in ("rich_title", "rich_caption", "notes"):
            del entry[name]
        if oid in structured and obj.notes:
            entry["notes"] = row["footnotes"]
        entry["visibility"] = visibility
        parts = {}
        for part in obj.parts:
            status = cursors.visibility(oid, part.part_id)
            if independent:
                status = "fully_rendered" if oid in structured else "omitted_by_request"
            parts[part.part_id] = _part_index(
                part, status, include_payload=oid in structured
            )
        entry["parts"] = list(parts.values())
        for rep in obj.representations:
            display = parts[rep.part_id]["visibility"] if rep.part_id else visibility
            if not rep.selected:
                display = "omitted_by_profile"
            elif rep.role in {"image", "viewer_entry"}:
                if (oid, rep.representation_id) in cursors.definitions:
                    display = cursors.visibility(oid, rep.representation_id)
                elif obj.parts or rep.role == "viewer_entry":
                    display = "omitted_by_request"
            if rep.media_id:
                file, rep = _archive_media(
                    root, row, diagnostics[oid], rep, document.media_files[rep.media_id]
                )
                media[file.media_id] = file
                if (
                    material
                    and material.get("status") == "verified"
                    and (
                        file.verification_status != "verified"
                        or rep.binding_status != "verified"
                        or rep.suspected_reasons
                    )
                ):
                    material.update(
                        status="unverified",
                        reason=diagnostics[oid].failure_code
                        or "object_binding_unverified",
                    )
            entry["representations"].append(
                public_data(asdict(replace(rep, visibility=display)))
            )
        objects.append(entry)
    return dict(
        schema_version=OBJECTS_SCHEMA_VERSION,
        inventory_scope=envelope.target,
        asset_profile=profile,
        doi=state.doi,
        provider=state.provider,
        source_url=public_data(state.source_url),
        metadata=public_data(state.metadata),
        route_kind=state.route_kind,
        discovery_complete=state.discovery_complete,
        supplementary={k: v for k, v in inventory.items() if k != "items"},
        objects=objects,
        media_files=[asdict(file) for file in media.values()],
    )


def descriptors(index):
    """Read bound representations and retain declarations of missing table bodies."""
    if index.get("schema_version") != OBJECTS_SCHEMA_VERSION or index.get(
        "inventory_scope"
    ) not in {
        "paper",
        "supplementary",
    }:
        raise ValueError("Unsupported object index")
    media = {m["media_id"]: m for m in index["media_files"]}
    for obj in index["objects"]:
        kind = obj["kind"]
        if kind not in {
            "figure",
            "figure_panel",
            "table",
            "table_graphic",
            "formula",
            "pdf_extracted_image",
        }:
            continue
        rep = next(
            (
                r
                for r in obj["representations"]
                if r["role"] == "image" and r["selected"]
            ),
            None,
        )
        if rep is None:
            rep = next(
                (
                    r
                    for r in obj["representations"]
                    if r["role"] == "structured_markdown"
                ),
                None,
            )
        a = dict(
            rep["source_locator"] if rep else {},
            asset_id=obj["object_id"],
            object_id=obj["object_id"],
            source_anchor=obj["source_anchor"],
            kind=kind,
            heading=obj["label"],
            caption=obj["caption"],
            title=obj["title"],
            anchor_key=obj["source_anchor"],
            section=obj["region"],
            parent_object_id=obj["parent_object_id"],
            parent_role=obj["parent_role"],
            export_order=obj["export_order"],
            source_alt=obj["source_alt"],
            caption_bound=obj["caption_bound"],
        )
        if kind == "table":
            a["table_body_status"] = obj["table_body_status"]
        if rep is None:
            if not obj["representations"] and missing_table_body(a):
                yield a
            continue
        a.update(
            representation_id=rep["representation_id"],
            download_tier=rep["download_tier"],
            preview_accepted=_preview_acceptance(
                rep["source_locator"],
                rep["acquisition_status"],
                rep["preview_accepted"],
            ),
            no_binary_required=rep["acquisition_status"] == "no_binary_required",
            source_kind=rep["source_kind"],
            binding_status=rep["binding_status"],
            suspected_reasons=rep["suspected_reasons"],
        )
        a.update(rep["evidence"])
        if rep["media_id"]:
            file = media[rep["media_id"]]
            a.update(
                path=file["path"],
                scope=file["scope"],
                downloaded_bytes=file["byte_count"],
                sha256=file["sha256"],
            )
            if kind in {"figure", "figure_panel", "table", "table_graphic"}:
                from ..extraction.html.assets.media import verify_image_record

                if a["binding_status"] == "verified":
                    verify_image_record(a, index.get("doi") or "")
        if obj["occurrences"]:
            a["body_positions"] = [
                {"line": o["start_line"], "column": o.get("column", 1)}
                for o in obj["occurrences"]
                if o["artifact"] == "body.md" and o["role"] == "inline_media"
            ]
        yield a

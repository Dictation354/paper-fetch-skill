"""Source identities and the object, rendition and physical file inventory."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..archive_paths import stored_path
from ..source_snapshot import public_data


def identity(article: str, provider: str, kind: str, anchor: str) -> str:
    key = json.dumps([article.lower(), provider, kind, anchor], ensure_ascii=False)
    return "obj_" + hashlib.sha256(key.encode()).hexdigest()[:24]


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


def source_objects(envelope, state):
    """Join attached downloads to their source nodes, consuming each occurrence once."""
    rows = [dict(a) for a in state.assets] if envelope.target == "paper" else []
    if envelope.supplementary:
        used = set()
        for pos, item in enumerate(envelope.supplementary.assets):
            anchor = item.get("anchor_key") or item.get("key")
            matches = [
                i
                for i, a in enumerate(rows)
                if i not in used
                and a.get("section") == "supplementary"
                and source_kind(a) == source_kind(item)
                and (
                    a.get("anchor_key") == anchor
                    if anchor
                    else a.get("url") and a.get("url") == item.get("url")
                )
            ]
            if len(matches) == 1:
                row = rows[matches[0]]
                used.add(matches[0])
                for key, value in item.items():
                    if (
                        key
                        in {
                            "url",
                            "full_size_url",
                            "preview_url",
                            "dom_id",
                            "heading",
                            "title",
                            "caption",
                            "parent_role",
                            "parent_anchor",
                            "source_order",
                            "source_href",
                        }
                        and row.get(key) is not None
                    ):
                        continue
                    row[key] = value
            else:
                row = dict(item)
                rows.append(row)
                used.add(len(rows) - 1)
            row.update(section="supplementary", material_order=pos)
    for i, a in enumerate(rows):
        kind = source_kind(a)
        anchor = (
            a.get("anchor_key")
            or a.get("key")
            or a.get("dom_id")
            or a.get("source_control_selector")
            or a.get("source_anchor")
        )
        if not anchor:
            anchor = (
                f"material-{a['material_order']}"
                if "material_order" in a
                else f"source-{i}"
            )
        a["source_anchor"] = anchor
        a["object_id"] = identity(
            state.doi or state.source_url, state.provider, kind, anchor
        )
    return rows


def bound_assets(envelope, state):
    from ..extraction.html.assets.media import verify_image_record

    rows = source_objects(envelope, state)
    for row in rows:
        if row.get("path") and source_kind(row) in {
            "figure",
            "figure_panel",
            "table",
            "table_graphic",
        }:
            verify_image_record(row, state.doi or "")
    return rows


def audit_objects(envelope, state, profile):
    from ..quality.assets import build_asset_quality_summary

    rows = bound_assets(envelope, state)
    audit = build_asset_quality_summary(
        rows, asset_profile=profile, archive_enabled=True
    )
    diagnostics = {d.object_id: d for d in audit.diagnostics}
    for row in rows:
        diagnostic = diagnostics[row["object_id"]]
        if source_kind(row) == "attachment" and (diagnostic.real_mime or "").startswith(
            "image/"
        ):
            from ..extraction.html.assets.media import verify_image_record

            verify_image_record(row, state.doi or "")
    return rows, diagnostics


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
        elif a.get("no_binary_required") or kind in {"box", "decoration"}:
            continue
        elif region == "supplementary":
            if (
                envelope.supplementary
                and envelope.supplementary.operation == "download"
                and profile != "none"
            ):
                obligations["supplementary"] += 1
        elif profile == "all" or (profile == "body" and region != "appendix"):
            obligations["body"] += 1
    return dict(
        object_counts=dict(kinds),
        media_files=len(files),
        media_obligations=dict(obligations),
        pdf_exports=dict(pdf),
    )


def registry(envelope, state, root, inventory, positions, profile=None):
    from ..targeted_assets import URL_FIELDS

    profile = profile or envelope.quality.asset_summary.profile
    if envelope.target == "supplementary" and envelope.supplementary:
        profile = "all" if envelope.supplementary.operation == "download" else "none"
    rows, diagnostics = audit_objects(envelope, state, profile)
    anchors = {a["source_anchor"]: a["object_id"] for a in rows}
    media: dict[str, MediaFile] = {}
    objects = []
    for i, a in enumerate(rows):
        oid = a["object_id"]
        d = diagnostics[oid]
        kind = source_kind(a)
        label = None if kind == "pdf_extracted_image" else a.get("heading")
        obj = PaperObject(
            oid,
            kind,
            a.get("section") or "body",
            a["source_anchor"],
            i,
            label,
            a.get("title"),
            a.get("caption") or None,
            bool(
                a.get("caption_bound", a.get("caption"))
                and kind != "pdf_extracted_image"
            ),
            anchors.get(a.get("parent_anchor")),
            a.get("parent_role"),
            a.get("section_id"),
            a.get("formula_source"),
            a.get("formula_local"),
            a.get("source_alt"),
            a.get("export_order"),
        )
        obj.occurrences = positions.get(i, [])
        definition = next(
            (o for o in obj.occurrences if o["role"] != "cross_reference"), None
        )
        if definition:
            obj.section_id = definition.get("section_id")
        if "material_order" in a:
            obj.supplementary = inventory["items"][a["material_order"]]
            obj.supplementary["object_id"] = oid
            obj.supplementary["source_order"] = a["material_order"]
            if obj.supplementary.get("path"):
                obj.supplementary["path"], obj.supplementary["scope"] = stored_path(
                    root, obj.supplementary["path"]
                )
            if (
                (
                    kind in {"figure", "table", "figure_panel", "table_graphic"}
                    or (d.real_mime or "").startswith("image/")
                )
                and a.get("path")
                and (
                    d.suspected_reasons
                    or d.status == "failed"
                    or a.get("binding_status") in {"rejected", "ambiguous"}
                )
            ):
                obj.supplementary.update(
                    status="unverified",
                    reason=d.failure_code or "placeholder_suspected",
                )
        mid = None
        status = d.status
        if a.get("path"):
            path, scope = stored_path(root, a["path"])
            mid = "media_" + hashlib.sha256(path.encode()).hexdigest()[:24]
            verification = "verified" if d.sha256 and d.byte_count else "missing"
            if a.get("downloaded_bytes") and a["downloaded_bytes"] != d.byte_count:
                verification = "corrupt"
            media[mid] = MediaFile(
                mid,
                path,
                scope,
                d.sha256,
                d.byte_count,
                d.real_mime,
                d.width,
                d.height,
                verification,
            )
            if verification != "verified":
                status = "failed"
        structured = a.get("no_binary_required")
        if structured:
            status = "no_binary_required"
        elif not mid and status == "available":
            status = "not_requested"
        role = (
            "structured_markdown"
            if structured
            else "attachment_file"
            if kind in {"attachment", "source_data"}
            else "image"
        )
        locator = public_data(
            {
                k: a[k]
                for k in (
                    *URL_FIELDS,
                    "source_href",
                    "source_control_selector",
                    "figure_page_url",
                    "image_id",
                    "dom_id",
                    "filename_hint",
                    "asset_order",
                    "source_order",
                )
                if a.get(k)
            }
        )
        tier = a.get("download_tier")
        if tier not in {"full_size", "preview", "unknown"}:
            tier = "unknown" if mid and role == "image" else None
        binding = a.get("binding_status") or (
            "not_applicable"
            if structured
            else "verified"
            if mid
            and kind in {"attachment", "source_data", "formula", "pdf_extracted_image"}
            else "ambiguous"
        )
        obj.representations.append(
            Representation(
                oid + "-1",
                role,
                locator,
                binding,
                tier,
                status,
                mid,
                d.preview_accepted if tier == "preview" else None,
                a.get("source_kind"),
                a.get("capture_kind"),
                a.get("conversion"),
                d.suspected_reasons,
                public_data(
                    {
                        k: a[k]
                        for k in ("failures", "recovery_attempts", "reused_from")
                        if a.get(k)
                    }
                ),
            )
        )
        if locator.get("figure_page_url"):
            obj.representations.append(
                Representation(
                    oid + "-viewer",
                    "viewer_entry",
                    {"url": locator["figure_page_url"]},
                    "not_applicable",
                    None,
                    "no_binary_required",
                )
            )
        if (
            locator.get("preview_url")
            and locator.get("full_size_url")
            and locator["preview_url"] != locator["full_size_url"]
        ):
            other = "full_size" if tier == "preview" else "preview"
            obj.representations.append(
                Representation(
                    oid + "-alternative",
                    "image",
                    {"url": locator[other + "_url"]},
                    "ambiguous",
                    other,
                    "not_requested",
                )
            )
        objects.append(asdict(obj))
    return dict(
        schema_version=1,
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
        media_files=[asdict(m) for m in media.values()],
    )


def descriptors(index):
    """Reconstruct selective download descriptors from bound representations only."""
    if index.get("schema_version") != 1 or index.get("inventory_scope") not in {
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
        rep = obj["representations"][0]
        a = dict(
            rep["source_locator"],
            asset_id=obj["object_id"],
            object_id=obj["object_id"],
            kind=kind,
            heading=obj["label"],
            caption=obj["caption"],
            title=obj["title"],
            anchor_key=obj["source_anchor"],
            section=obj["region"],
            parent_object_id=obj["parent_object_id"],
            parent_role=obj["parent_role"],
            download_tier=rep["download_tier"],
            preview_accepted=rep["preview_accepted"],
            no_binary_required=rep["acquisition_status"] == "no_binary_required",
            source_kind=rep["source_kind"],
            export_order=obj["export_order"],
            source_alt=obj["source_alt"],
            caption_bound=obj["caption_bound"],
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

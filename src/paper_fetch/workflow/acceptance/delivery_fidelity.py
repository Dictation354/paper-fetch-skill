"""Verify the frozen request, reading files, source bindings and local media."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, fields, is_dataclass, replace
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal

from ...archive_paths import stored_path
from ...http.cache import redact_url_for_cache
from ...models.objects import (
    OBJECTS_SCHEMA_VERSION,
    ObjectRegistry,
    PaperObject,
    Representation,
)
from ...models.render_map import RenderDecision
from ...models.schema import (
    TRUNCATION_WARNING,
    ArticleModel,
    AssetDiagnostic,
    FetchEnvelope,
    Reference,
    RenderOptions,
)
from ...quality.media import local_material, verified_media
from ...source_snapshot import public_data, public_diagnostics
from .fidelity import Checks, Fidelity, Scope, SnapshotStatus


@dataclass(frozen=True, slots=True)
class DeliveryInput:
    """Requested rendering and the uncut, source-checked model."""

    envelope: FetchEnvelope
    render: RenderOptions
    operation: Literal["index", "download"] | None = None
    snapshot_requested: bool = False

    def registries(self) -> list[ObjectRegistry]:
        article = self.envelope.article
        materials = self.envelope.supplementary
        primary = article.object_registry if article else None
        supplementary = getattr(materials, "object_registry", None)
        return [r for r in (primary, supplementary) if r is not None]

    def decisions(self) -> Sequence[RenderDecision]:
        return getattr(getattr(self.envelope, "_render_map", None), "decisions", ())


@dataclass(frozen=True, slots=True)
class EvidenceBinding:
    article_id: str
    source_digest: str
    provider: str
    route: str
    revision: int
    request_digest: str
    artifact_digest: str
    report_digest: str
    scope: Scope = "fulltext"


def eligible_fidelity(report: Fidelity | None, *, scope: Scope) -> bool:
    return bool(
        report
        and report.scope == scope
        and report.status
        == ("not_applicable" if scope == "not_applicable" else "passed")
    )


def check_history(
    checks: Checks, *, expected: EvidenceBinding, actual: EvidenceBinding | None
) -> None:
    """Read-back can verify a report's binding, never reconstruct source facts."""
    if actual is not None:
        checks.check(
            "delivery",
            actual.artifact_digest == expected.artifact_digest,
            "artifact_semantics_mismatch",
            "frozen",
            "manifest.json",
        )
    checks.check(
        "projection",
        actual == expected
        and all(
            (
                expected.article_id,
                expected.source_digest,
                expected.provider,
                expected.route,
                expected.revision,
                expected.request_digest,
                expected.artifact_digest,
                expected.report_digest,
            )
        ),
        "fidelity_evidence_incompatible",
        "retained",
        "manifest.json",
    )


def check_reassessment(checks: Checks, *, old: Fidelity, current: Fidelity) -> None:
    """Asset changes cannot increase the scope of prior source verification."""
    mutable = {"media_evidence_missing", "supplementary_not_archived"}
    checks.check(
        "projection",
        old.scope == current.scope
        and old.source_issue_codes == current.source_issue_codes
        and old.snapshot_status == current.snapshot_status
        and set(old.delivery_issue_codes) - mutable
        <= set(current.delivery_issue_codes),
        "fidelity_evidence_incompatible",
        "retained",
        "source",
    )


def _check_media(
    checks: Checks,
    root: Path,
    registry: ObjectRegistry,
    obj: PaperObject,
    rep: Representation,
    actual: Mapping[str, Any],
    media: Mapping[str, Any],
    *,
    acquired: AssetDiagnostic | None,
    requested: bool,
    supplementary: bool,
) -> None:
    expected = registry.media_files.get(rep.media_id or "")
    required = requested or bool(rep.media_id)
    mid = actual.get("media_id")
    if not required and not mid and actual.get("acquisition_status") != "available":
        return
    path, scope = stored_path(root, expected.path) if expected else ("", None)
    evidence = {
        "source_url": rep.evidence.get("source_url"),
        **rep.source_locator,
        **media,
        "kind": obj.kind,
        "source_kind": rep.source_kind,
    }
    valid = bool(
        expected
        and path
        and scope == "archive"
        and mid == "media_" + sha256(path.encode()).hexdigest()[:24]
        and media.get("media_id") == mid
        and actual.get("acquisition_status") == "available"
        and actual.get("binding_status") == "verified"
        and actual.get("suspected_reasons") == []
        and "preview_accepted" in actual
        and actual["preview_accepted"]
        is (
            acquired.preview_accepted
            if acquired and rep.download_tier == "preview"
            else rep.preview_accepted
        )
        and media.get("path") == path
        and media.get("scope") == "archive"
        and media.get("verification_status") == "verified"
        and media.get("sha256")
        and media.get("byte_count")
        and media.get("real_mime")
        and (not expected.sha256 or expected.sha256 == media["sha256"])
        and (expected.byte_count is None or expected.byte_count == media["byte_count"])
        and (
            not acquired
            or not acquired.sha256
            or (
                (not acquired.real_mime or acquired.real_mime == media["real_mime"])
                and all(
                    media.get(key) == getattr(acquired, key)
                    for key in ("sha256", "byte_count", "width", "height")
                )
            )
        )
        and (
            local_material(evidence, root)
            if obj.kind in {"attachment", "source_data"}
            else verified_media(root, evidence, article=registry.article_id)
        )
    )
    checks.check(
        "delivery",
        valid,
        "media_evidence_missing",
        obj.object_id,
        rep.representation_id,
    )
    if supplementary:
        checks.check(
            "projection",
            valid,
            "supplementary_not_archived",
            obj.object_id,
            rep.representation_id,
        )


def _check_material(
    checks: Checks,
    asset: Mapping[str, Any],
    obj: Mapping[str, Any],
    files: Mapping[str, Mapping[str, Any]],
    *,
    structured: bool,
) -> None:
    """Bind the public attachment claim to the source and its own checked file."""
    oid = asset["object_id"]
    url = (
        asset.get("original_url")
        or asset.get("download_url")
        or asset.get("url")
        or asset.get("source_url")
    )
    key = sha256(redact_url_for_cache(url).encode()).hexdigest() if url else None
    name = (
        asset.get("heading") or asset.get("filename_hint") or "Supplementary Material"
    )
    item = obj.get("supplementary") or {}
    same = (
        item.get("object_id") == oid
        and item.get("source_url_sha256") == key
        and item.get("name") == name
    )
    checks.check("delivery", same, "artifact_semantics_mismatch", oid, "supplementary")
    linked = [
        files[rep["media_id"]]
        for rep in obj["representations"]
        if rep["selected"] and rep.get("media_id") in files
    ]
    if linked:
        media = linked[0]
        valid = (
            len(linked) == 1
            and item.get("status") == "verified"
            and item.get("size") == media["byte_count"]
            and all(item.get(k) == media[k] for k in ("path", "scope", "sha256"))
        )
    else:
        valid = item.get("status") in (
            {"no_binary_required"}
            if structured
            else {"not_archived", "unverified", "failed"}
        ) and not any(k in item for k in ("path", "scope", "sha256", "size"))
    checks.check("delivery", valid, "media_evidence_missing", oid, "supplementary")
    checks.check(
        "projection", valid and same, "projection_mismatch", oid, "supplementary"
    )


def _check_article_assets(checks: Checks, article: ArticleModel) -> None:
    """Bind the public asset subset to individual owners and acquired media."""
    registry = article.object_registry
    if registry is None:
        return
    seen = set()
    for n, asset in enumerate(article.assets):
        target = f"article.assets[{n}]"
        obj = registry.objects.get(asset.object_id or "")
        if obj is None or obj.object_id in seen:
            checks.issue(
                "objects", "object_binding_unresolved", "object_registry", target
            )
            checks.issue(
                "delivery", "artifact_semantics_mismatch", "object_registry", target
            )
            continue
        oid = obj.object_id
        seen.add(oid)
        parent = registry.objects.get(obj.parent_object_id or "")
        kind = {
            "figure_panel": "figure",
            "table_graphic": "table",
            "attachment": "supplementary",
            "source_data": "supplementary",
        }.get(obj.kind, obj.kind)
        bound = (
            asset.kind == kind
            and asset.section == obj.region
            and (not obj.label or asset.heading.split() == obj.label.split())
            and asset.source_alt == obj.source_alt
            and asset.caption_bound == obj.caption_bound
            and asset.export_order == obj.export_order
            and asset.anchor_key == obj.source_anchor
            and asset.parent_role == obj.parent_role
            and asset.parent_anchor == (parent.source_anchor if parent else None)
        )
        checks.check("objects", bound, "object_binding_unresolved", oid, target)
        checks.check("delivery", bound, "artifact_semantics_mismatch", oid, target)
        selected = [
            rep
            for rep in obj.representations
            if rep.selected and rep.role in {"image", "attachment_file"}
        ]
        if not selected:
            checks.check(
                "delivery", not asset.path, "media_evidence_missing", oid, target
            )
            continue
        rep = selected[0]
        media = registry.media_files.get(rep.media_id or "")
        fields = {**rep.source_locator, **rep.evidence}
        urls = (
            "source_url",
            "source_href",
            "source_path",
            "preview_url",
            "full_size_url",
            "download_url",
        )
        original = fields.get("original_url") or fields.get("url")
        same = (
            len(selected) == 1
            and asset.download_tier == rep.download_tier
            and asset.binding_status == rep.binding_status
            and asset.source_kind == rep.source_kind
            and asset.capture_kind == rep.capture_kind
            and all(getattr(asset, key) == fields.get(key) for key in urls)
            and asset.original_url == original
            and (
                asset.url is None
                or asset.url == (fields.get("url") or fields.get("source_url"))
            )
            and asset.path == (media.path if media else None)
            and asset.downloaded_bytes == (media.byte_count if media else None)
            and asset.width == (media.width if media else None)
            and asset.height == (media.height if media else None)
        )
        checks.check(
            "delivery", same, "media_evidence_missing", rep.representation_id, target
        )
    for oid, obj in registry.objects.items():
        if any(r.binary_required or r.media_id for r in obj.representations):
            checks.check(
                "objects",
                oid in seen,
                "object_binding_unresolved",
                oid,
                "article.assets",
            )
            checks.check(
                "delivery", oid in seen, "media_evidence_missing", oid, "article.assets"
            )


def _check_inventory(
    checks: Checks,
    request: DeliveryInput,
    index: Mapping[str, Any],
    root: Path,
) -> None:
    cursors = getattr(request.envelope, "_render_map", None)
    displayed_media = {
        use["representation_id"]
        for positions in checks.positions.values()
        for use in positions
        if use["role"] in {"cross_reference", "inline_media"}
        and use.get("representation_id")
    }
    envelope = request.envelope
    result = envelope.supplementary
    attachment_ids = [a.get("object_id") for a in result.assets] if result else []
    materials_by_id = {a.get("object_id"): a for a in result.assets} if result else {}
    registries = request.registries()
    if envelope.article:
        _check_article_assets(checks, envelope.article)
    if not registries:
        checks.issue("objects", "object_binding_unresolved", "registry", "objects.json")
    profile = request.render.asset_profile or "none"
    if envelope.target == "supplementary":
        profile = "all" if request.operation == "download" else "none"
    # Index requests retain every visible link, but do not ask the provider
    # to archive a binary even when the rendering profile includes all assets.
    download_profile = "none" if request.operation == "index" else profile

    def required_media(obj: PaperObject) -> bool:
        return download_profile == "all" or (
            download_profile == "body"
            and obj.region not in {"supplementary", "appendix"}
        )

    def material_file(obj: PaperObject) -> bool:
        return download_profile == "all" and (
            envelope.target == "supplementary"
            or obj.object_id in attachment_ids
            or obj.region == "supplementary"
        )

    checks.check(
        "projection",
        index.get("asset_profile") == profile,
        "projection_mismatch",
        "request",
        "objects.json",
    )
    if registries:
        primary = registries[0]
        identity = (
            index.get("provider") == primary.provider
            and index.get("route_kind") == primary.route_kind
            and index.get("source_url") == public_data(primary.source_url)
            and index.get("discovery_complete") is primary.discovery_complete
        )
        checks.check(
            "delivery",
            identity,
            "artifact_semantics_mismatch",
            "source",
            "objects.json",
        )
        article = envelope.article
        if article and article.source_evidence:
            # The model, acquisition and index can all agree with an erroneous
            # cache conversion. Compare their representation to the raw resource.
            evidence = article.source_evidence
            identity &= primary.provider == evidence.get("provider")
            if kind := evidence.get("representation"):
                identity &= kind == article.route_kind == primary.route_kind
                if envelope.acquisition:
                    identity &= (
                        kind == envelope.acquisition.representation
                        and primary.provider == envelope.acquisition.provider
                    )
        checks.check(
            "projection",
            identity,
            "fidelity_evidence_incompatible",
            "source",
            "objects.json",
        )
    source = {oid: r for r in registries for oid in r.objects}
    expected = {oid: registry.objects[oid] for oid, registry in source.items()}
    objects = index["objects"]
    ids = [obj["object_id"] for obj in objects]
    metadata = envelope.article.metadata if envelope.article else envelope.metadata
    checks.check(
        "objects", ids == list(expected), "object_missing", "registry", "objects.json"
    )
    checks.check(
        "delivery",
        index.get("schema_version") == OBJECTS_SCHEMA_VERSION
        and index["inventory_scope"] == envelope.target
        and ids == list(expected)
        and index.get("doi") == envelope.doi
        and index.get("metadata") == public_data(asdict(metadata) if metadata else {}),
        "artifact_semantics_mismatch",
        "registry",
        "objects.json",
    )
    files = {file["media_id"]: file for file in index["media_files"]}
    acquired = {
        audit.object_id: audit
        for audit in envelope.quality.asset_summary.diagnostics
        if audit.object_id
    }
    used = set()
    rep_ids = set()
    visibility = (
        {key: cursors.visibility(*key) for key in cursors.definitions}
        if cursors
        else {}
    )
    embedded: set[tuple[str, str, str]] = set()
    for obj in objects:
        oid = obj["object_id"]
        if oid not in expected:
            checks.issue(
                "objects", "object_binding_unresolved", "unexpected", "objects.json"
            )
            continue
        original = expected[oid]
        for name, value in checks.displayed_fields.get(oid, {}).items():
            if name not in obj:
                checks.issue("delivery", "artifact_semantics_mismatch", oid, name)
            elif value != obj[name]:
                # A link in prose does not imply a file. Only a field with an
                # embedded object can lose its associated media on publication.
                field_role = "table_note" if name == "notes" else name
                has_embed = any(
                    role == field_role for role, _, _ in original.embedded_objects()
                )
                checks.issue(
                    "delivery",
                    "media_evidence_missing"
                    if has_embed
                    else "artifact_semantics_mismatch",
                    oid,
                    name,
                )
        if envelope.target == "paper":
            checks.check(
                "relations",
                tuple(obj.get("reference_targets", ())) == original.reference_targets,
                "reference_target_mismatch",
                oid,
                "objects.json",
            )
        same = all(
            field in obj and obj[field] == getattr(original, field)
            for field in (
                "kind",
                "source_anchor",
                "source_order",
                "region",
                "label",
                "parent_object_id",
                "parent_role",
                "caption_bound",
                "table_body_status",
                "source_alt",
                "export_order",
                "formula_source",
                "formula_local",
                "binding_issue",
            )
        ) and obj.get("origins") == [asdict(origin) for origin in original.origins]
        checks.check(
            "delivery", same, "artifact_semantics_mismatch", oid, "objects.json"
        )
        origin = original.origins[0].source if original.origins else None
        checks.check(
            "objects",
            same,
            "object_binding_unresolved",
            origin.resource_id + origin.node_path if origin else oid,
            oid,
        )
        ancestors = {oid}
        owner = original.parent_object_id
        while owner:
            if owner in ancestors or owner not in expected:
                checks.issue(
                    "delivery", "object_binding_unresolved", oid, "objects.json"
                )
                break
            ancestors.add(owner)
            owner = expected[owner].parent_object_id
        attached = oid in materials_by_id
        displayed = visibility.get((oid, None))
        if displayed is None and original.parent_object_id:
            displayed = visibility.get((original.parent_object_id, None))
        if attached:
            displayed = "fully_rendered"
        elif envelope.target == "supplementary" and original.parent_role in {
            "table_cell",
            "title",
            "caption",
            "table_note",
        }:
            parent = original.parent_object_id
            checks.check(
                "delivery",
                parent is not None
                and (parent, original.parent_role, oid) in embedded
                and not obj.get("supplementary"),
                "object_binding_unresolved",
                oid,
                "objects.json",
            )
            displayed = "fully_rendered"
        if displayed:
            checks.check(
                "projection",
                obj.get("visibility") == displayed,
                "projection_mismatch",
                oid,
                "objects.json",
            )
        independent = envelope.target == "supplementary" and attached
        structural = (
            attached
            and original.kind == "table"
            and not any(
                r.role in {"image", "attachment_file"} for r in original.representations
            )
        )
        structured = structural and request.operation == "download"
        if attached:
            _check_material(
                checks,
                materials_by_id[oid],
                obj,
                files,
                structured=structured and bool(original.parts),
            )
            if structured and not original.parts:
                checks.check(
                    "delivery",
                    obj["supplementary"].get("status") == "failed",
                    "artifact_semantics_mismatch",
                    oid,
                    "supplementary",
                )
        include_payload = independent and structured
        if include_payload:
            checks.check(
                "projection",
                bool(original.parts)
                and obj["supplementary"].get("status") == "no_binary_required",
                "supplementary_not_archived",
                oid,
                "objects.json",
            )
        parts = obj.get("parts", [])
        matched = [part["part_id"] for part in parts] == [
            p.part_id for p in original.parts
        ]
        checks.check("objects", matched, "table_part_missing", oid, "objects.json")
        checks.check("delivery", matched, "artifact_semantics_mismatch", oid, "parts")
        delivered_payload = include_payload and matched
        for part, reported in zip(original.parts, parts, strict=False):
            if independent:
                visibility[oid, part.part_id] = (
                    "fully_rendered" if include_payload else "omitted_by_request"
                )
            if include_payload:
                valid = _wire_value(part, reported.get("payload"))
                delivered_payload &= valid
                checks.check(
                    "delivery", valid, "artifact_semantics_mismatch", oid, part.part_id
                )
                checks.check(
                    "projection", valid, "supplementary_not_archived", oid, part.part_id
                )
            else:
                checks.check(
                    "projection",
                    "payload" not in reported,
                    "projection_mismatch",
                    oid,
                    part.part_id,
                )
            facts = dict(
                source=asdict(part.source),
                format=part.format,
                status=part.status,
                reasons=list(part.reasons),
                rows=sum(len(group.rows) for group in part.groups),
                columns=max((len(row) for row in part.grid), default=0),
                visibility=visibility.get((oid, part.part_id), "extraction_failed"),
            )
            checks.check(
                "relations",
                all(
                    reported.get(k) == facts[k]
                    for k in ("status", "reasons", "rows", "columns")
                ),
                "table_column_mapping_unresolved",
                oid,
                part.part_id,
            )
            checks.check(
                "delivery",
                all(reported.get(k) == v for k, v in facts.items()),
                "artifact_semantics_mismatch",
                oid,
                part.part_id,
            )
            if (oid, part.part_id) not in visibility:
                checks.issue("objects", "table_body_missing", oid, part.part_id)
        if independent:
            # The child remains in the field of its owning table. It does
            # not become an extra material or a separate index line.
            for role, child_id, item in original.embedded_objects():
                if not delivered_payload and role in {"table_cell", "table_note"}:
                    continue
                child = expected.get(child_id)
                checks.check(
                    "objects",
                    child is not None
                    and child.parent_object_id == oid
                    and child.parent_role == role,
                    "object_binding_unresolved",
                    item.source.resource_id + item.source.node_path,
                    child_id,
                )
                embedded.add((oid, role, child_id))
        representations = obj["representations"]
        matching = [r["representation_id"] for r in representations] == [
            r.representation_id for r in original.representations
        ]
        checks.check("objects", matching, "representation_missing", oid, "objects.json")
        checks.check(
            "delivery", matching, "artifact_semantics_mismatch", oid, "representations"
        )
        for rep, actual in zip(original.representations, representations, strict=False):
            rid = rep.representation_id
            valid = (
                rid not in rep_ids
                and all(
                    field in actual and actual[field] == getattr(rep, field)
                    for field in (
                        "role",
                        "part_id",
                        "selected",
                        "binary_required",
                        "download_tier",
                        "source_kind",
                        "capture_kind",
                    )
                )
                and actual.get("source_locator") == public_data(rep.source_locator)
                and actual.get("conversion") == public_data(rep.conversion)
                and actual.get("evidence") == public_data(rep.evidence)
                and (
                    rep.media_id is not None
                    or all(
                        field in actual and actual[field] == getattr(rep, field)
                        for field in (
                            "media_id",
                            "acquisition_status",
                            "binding_status",
                            "preview_accepted",
                            "suspected_reasons",
                        )
                    )
                )
            )
            rep_ids.add(rid)
            if rep.role == "structured_markdown":
                valid &= actual.get(
                    "acquisition_status"
                ) == "no_binary_required" and not actual.get("media_id")
            checks.check("objects", valid, "representation_missing", oid, rid)
            checks.check("delivery", valid, "artifact_semantics_mismatch", oid, rid)
            status = visibility.get((oid, rep.part_id), displayed)
            if not rep.selected:
                status = "omitted_by_profile"
            elif rep.role in {"image", "viewer_entry"}:
                # A caption or a fragment link alone cannot show an image or
                # viewer. Independently compare its source and actual link.
                source_state = visibility.get((oid, rid))
                if (
                    source_state
                    or rep.role == "viewer_entry"
                    or original.parts
                    or rid in displayed_media
                ):
                    status = source_state or "omitted_by_request"
                    checks.check(
                        "delivery",
                        (rid in displayed_media)
                        == (
                            actual.get("visibility")
                            in {"fully_rendered", "partially_rendered"}
                        ),
                        "artifact_semantics_mismatch",
                        oid,
                        rid,
                    )
            if status is not None:
                checks.check(
                    "projection",
                    actual.get("visibility") == status,
                    "projection_mismatch",
                    oid,
                    rid,
                )
            if mid := actual.get("media_id"):
                used.add(mid)
            if rep.role in {"attachment_file", "image"}:
                required = required_media(original) and rep.selected
                checks.check(
                    "projection",
                    rep.binary_required == required
                    and actual.get("binary_required") is required,
                    "projection_mismatch",
                    oid,
                    rid,
                )
                _check_media(
                    checks,
                    root,
                    source[oid],
                    original,
                    rep,
                    actual,
                    files.get(actual.get("media_id"), {}),
                    acquired=acquired.get(oid),
                    requested=required,
                    supplementary=material_file(original),
                )
    for oid, original in expected.items():
        for rep in original.representations:
            if (
                rep.binary_required or rep.media_id
            ) and rep.representation_id not in rep_ids:
                checks.issue(
                    "delivery", "media_evidence_missing", oid, rep.representation_id
                )
                if material_file(original):
                    checks.issue(
                        "projection",
                        "supplementary_not_archived",
                        oid,
                        rep.representation_id,
                    )
    checks.check(
        "delivery",
        len(index["media_files"]) == len(files) and used == files.keys(),
        "media_evidence_missing",
        "registry",
        "media_files",
    )
    if result is not None:
        inventory = index["supplementary"]
        materials = sorted(
            (obj["supplementary"]["source_order"], obj["object_id"])
            for obj in objects
            if obj.get("supplementary")
        )
        matching = materials == list(enumerate(attachment_ids))
        checks.check(
            "source", matching, "source_entry_missing", "attachments", "objects.json"
        )
        checks.check(
            "projection",
            matching
            and result.discovery_complete
            and result.identity_verified
            and inventory["discovery_status"] == result.discovery_status
            and inventory.get("identity_verified") is True
            and inventory.get("discovery_complete") is True
            and inventory.get("discovered") == len(materials)
            and inventory["operation"] == result.operation == request.operation
            and result.discovery_status != "incomplete",
            "discovery_incomplete",
            "attachments",
            "objects.json",
        )


def _wire_value(original: Any, actual: Any) -> bool:
    """Compare JSON fields directly, without constructors filling absent values."""
    if is_dataclass(original):
        values = {
            field.name: getattr(original, field.name) for field in fields(original)
        }
        if isinstance(original, Reference) and original.group_intro is None:
            del values["group_intro"]
        return _wire_value(values, actual)
    if isinstance(original, Mapping):
        return (
            isinstance(actual, dict)
            and original.keys() == actual.keys()
            and all(_wire_value(value, actual[key]) for key, value in original.items())
        )
    if isinstance(original, (list, tuple)):
        return (
            isinstance(actual, list)
            and len(original) == len(actual)
            and all(_wire_value(a, b) for a, b in zip(original, actual, strict=True))
        )
    return type(actual) is type(original) and actual == original


def _wire_registry(
    expected: ObjectRegistry | None, actual: Mapping[str, Any] | None, root: Path | None
) -> bool:
    if expected is None or actual is None:
        return expected is actual
    if list(actual["objects"]) != list(expected.objects):
        return False
    media = {}
    for key, source in expected.media_files.items():
        path, scope = (
            stored_path(root, source.path) if root else (source.path, source.scope)
        )
        media[key] = replace(source, path=path, scope=scope)
    return _wire_value(replace(expected, media_files=media), actual)


def _wire_assets(
    expected: Sequence[Mapping[str, Any]],
    actual: Sequence[Mapping[str, Any]],
    root: Path | None,
) -> bool:
    if len(expected) != len(actual):
        return False
    for asset, observed in zip(expected, actual, strict=True):
        if root and asset.get("path"):
            path, scope = stored_path(root, asset["path"])
            if (observed.get("path"), observed.get("scope")) != (path, scope):
                return False
            observed = {**observed, "path": asset["path"]}
            if "scope" in asset:
                observed["scope"] = asset["scope"]
            else:
                del observed["scope"]
        # Attachments may carry typed origins and rich caption tuples. Compare
        # their fields in the JSON domain while preserving order and multiplicity.
        if not _wire_value(asset, observed):
            return False
    return True


def _check_json_fields(
    checks: Checks,
    original: ArticleModel | FetchEnvelope,
    payload: Mapping[str, Any],
    root: Path | None,
    target: str,
) -> None:
    """Read back the wire model. Compare the authoritative IR field by field."""
    keys = (
        ("route_kind", "source_evidence", "sections", "references")
        if isinstance(original, ArticleModel)
        else ("target", "article")
    )
    for key in ("doi", "source", "metadata", "acquisition", *keys):
        same = key in payload and _wire_value(getattr(original, key), payload[key])
        checks.check("delivery", same, "artifact_semantics_mismatch", key, target)
        if key == "metadata":
            checks.check("content", same, "metadata_mismatch", key, target)
    if isinstance(original, ArticleModel):
        checks.check(
            "delivery",
            _wire_registry(original.object_registry, payload["object_registry"], root),
            "artifact_semantics_mismatch",
            "object_registry",
            target,
        )
        checks.check(
            "delivery",
            _wire_assets(
                [asdict(asset) for asset in original.assets], payload["assets"], root
            ),
            "artifact_semantics_mismatch",
            "assets",
            target,
        )
    # Quality normalizes fields when read (e.g. content_kind can override
    # has_fulltext), so the raw wire values must independently agree as well.
    quality = payload["quality"]
    expected = asdict(original.quality)
    for key in (
        "has_fulltext",
        "has_abstract",
        "content_kind",
        "extraction_revision",
        "token_estimate",
        "token_estimate_breakdown",
        "semantic_losses",
        "confidence",
        "flags",
        "body_metrics",
    ):
        checks.check(
            "delivery",
            key in quality and _wire_value(expected[key], quality[key]),
            "artifact_semantics_mismatch",
            "quality." + key,
            target,
        )
    checks.check(
        "delivery",
        _wire_value(public_diagnostics(expected["warnings"]), quality.get("warnings")),
        "artifact_semantics_mismatch",
        "quality.warnings",
        target,
    )
    checks.check(
        "delivery",
        "asset_failures" in quality
        and _wire_assets(
            public_diagnostics(expected["asset_failures"]),
            quality["asset_failures"],
            root,
        ),
        "artifact_semantics_mismatch",
        "quality.asset_failures",
        target,
    )
    source = expected["asset_summary"]
    observed = dict(quality["asset_summary"])
    diagnostics = _wire_assets(
        source.pop("diagnostics"), observed.pop("diagnostics"), root
    )
    checks.check(
        "delivery",
        diagnostics and _wire_value(source, observed),
        "artifact_semantics_mismatch",
        "quality.asset_summary",
        target,
    )


def check_export(
    checks: Checks,
    *,
    request: DeliveryInput,
    payload: bytes,
    output_format: str,
    target: str,
    target_path: Path | None = None,
    archive_root: Path | None = None,
) -> None:
    """Read each destination independently. Reading-file offsets do not apply."""
    envelope = request.envelope
    try:
        text = payload.decode()
        if output_format != "markdown":
            content = json.loads(text)
            if output_format == "both":
                text = content.pop("markdown")
            if envelope.target == "paper":
                if output_format == "both":
                    if set(content) != {"article"}:
                        raise ValueError("Unexpected export fields")
                    content = content["article"]
                if envelope.article is None:
                    raise ValueError("Missing article")
                _check_json_fields(
                    checks, envelope.article, content, archive_root, target
                )
                if output_format == "json":
                    return
            else:
                materials = envelope.supplementary
                if materials is None:
                    raise ValueError("No attachment evidence")
                _check_json_fields(checks, envelope, content, archive_root, target)
                actual = content["supplementary"]
                for field in (
                    "source_urls",
                    "operation",
                    "discovery_complete",
                    "identity_verified",
                    "discovery_ms",
                ):
                    checks.check(
                        "delivery",
                        field in actual
                        and _wire_value(getattr(materials, field), actual[field]),
                        "artifact_semantics_mismatch",
                        "supplementary." + field,
                        target,
                    )
                for field in (
                    "assets",
                    "asset_failures",
                    "transfers",
                    "discovery_failures",
                ):
                    expected = getattr(materials, field)
                    if field == "discovery_failures":
                        if not expected and field not in actual:
                            continue
                        expected = public_diagnostics(expected)
                    checks.check(
                        "delivery",
                        field in actual
                        and _wire_assets(expected, actual[field], archive_root),
                        "artifact_semantics_mismatch",
                        "supplementary." + field,
                        target,
                    )
                checks.check(
                    "delivery",
                    content["status"] == materials.status
                    and actual.get("discovery_status") == materials.discovery_status
                    and _wire_value(
                        materials.source_evidence, actual.get("source_evidence", {})
                    )
                    and _wire_registry(
                        materials.object_registry,
                        actual.get("object_registry"),
                        archive_root,
                    ),
                    "artifact_semantics_mismatch",
                    "attachments",
                    target,
                )
                if output_format == "json":
                    text = content["markdown"]
                    if text is None and envelope.markdown is None:
                        return
        from ..rendering import rewrite_markdown_asset_links

        expected = envelope.markdown or ""
        if target_path:
            expected = rewrite_markdown_asset_links(
                expected, envelope, target_path=target_path, archive_root=archive_root
            )
        elif not expected.endswith("\n"):
            expected += "\n"
        checks.check(
            "delivery",
            text == expected,
            "artifact_semantics_mismatch",
            "markdown",
            target,
        )
        if target == "stdout" and envelope.target == "paper":
            cursors = getattr(envelope, "_render_map", None)
            checks.delivery_verified = bool(
                cursors and cursors.request == request.render and text == expected
            )
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        checks.issue("delivery", "artifact_semantics_mismatch", target=target)


def _check_positions(
    checks: Checks, index: dict, artifacts: Mapping[str, bytes]
) -> None:
    """Positions are frozen at the last path rewrite, before writing the index."""
    for row in index["objects"]:
        oid = row["object_id"]
        positions = row["occurrences"]
        expected = checks.positions.get(oid, [])
        if positions != expected:
            remaining = Counter(
                (o["role"], o.get("part_id"), o.get("representation_id"))
                for o in positions
            )
            for item in expected:
                key = item["role"], item.get("part_id"), item.get("representation_id")
                if not remaining[key]:
                    checks.issue("delivery", "occurrence_missing", oid, item["role"])
                    if item["role"] == "table_body":
                        checks.issue(
                            "objects", "table_body_missing", oid, item["part_id"]
                        )
                else:
                    remaining[key] -= 1
            checks.issue("delivery", "occurrence_invalid", oid, "objects.json")
        for occurrence in positions:
            name = occurrence["artifact"]
            data = artifacts[name]
            start, end = occurrence["start_byte"], occurrence["end_byte"]
            checks.check(
                "delivery",
                0 <= start < end <= len(data) and bool(data[start:end].decode()),
                "occurrence_invalid",
                oid,
                name,
            )


def check_delivery(
    checks: Checks,
    *,
    request: DeliveryInput,
    artifacts: Mapping[str, bytes],
    root: Path,
    destination: Path,
    snapshot_status: SnapshotStatus = "not_requested",
) -> None:
    """Inspect the actual private staging bytes before any publication."""
    envelope = request.envelope
    checks.check(
        "projection",
        request.snapshot_requested == (snapshot_status != "not_requested"),
        "projection_mismatch",
        "request",
        "snapshot",
    )
    if request.snapshot_requested:
        checks.check(
            "projection",
            snapshot_status == "replayable",
            "requested_snapshot_unavailable",
            "request",
            "snapshot",
        )
    checks.check(
        "projection",
        ("supplementary.md" in artifacts) == (envelope.supplementary is not None)
        and ("body.md" in artifacts) == (envelope.target == "paper"),
        "projection_mismatch",
        "target",
        "reading_artifacts",
    )
    try:
        for name, digest in checks.reading_digests.items():
            checks.check(
                "delivery",
                sha256(artifacts[name]).digest() == digest,
                "occurrence_invalid"
                if name == "sections.json"
                else "artifact_semantics_mismatch",
                "reading",
                name,
            )
        if envelope.target == "paper":
            cursors = getattr(envelope, "_render_map", None)
            valid = bool(
                cursors
                and cursors.request
                and cursors.decisions
                and cursors.request == request.render
                and cursors.frozen_decisions == tuple(cursors.decisions)
                and cursors.body_digest
                == sha256((envelope.markdown or "").encode()).digest()
                and any(
                    item.reason == "omitted_by_budget" for item in cursors.decisions
                )
                == (TRUNCATION_WARNING in envelope.quality.warnings)
            )
            checks.check(
                "projection", valid, "projection_mismatch", "request", "decisions"
            )
            sections = json.loads(artifacts["sections.json"])
            body = artifacts["body.md"]
            checks.check(
                "delivery",
                sections["total_bytes"] == len(body)
                and sections["index_source"] == "render_map"
                and all(
                    0 <= item["start_byte"] < item["end_byte"] <= len(body)
                    for row in sections["sections"]
                    for field in ("content_ranges", "subtree_ranges")
                    for item in row[field]
                ),
                "artifact_semantics_mismatch",
                "sections",
                "sections.json",
            )
        index = json.loads(artifacts["objects.json"])
        _check_inventory(checks, request, index, root)
        _check_positions(checks, index, artifacts)
        checks.delivery_verified = True
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        checks.issue(
            "delivery", "artifact_semantics_mismatch", target="reading_artifacts"
        )

"""Verify registered inputs and the assembled article before any request projection."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict
from typing import TYPE_CHECKING, Any
from urllib.parse import urldefrag

from ...extraction.source_ledger import DocumentSources, Resource
from ...models.objects import ObjectRegistry, PaperObject
from ...models.schema import ArticleModel, SupplementaryResult
from ...models.segments import Link, ObjectEmbed, SourceRef, walk_content
from .attachment_fidelity import check_attachments
from .fidelity import Checks, pack_evidence
from .source_coverage import check_resources

if TYPE_CHECKING:
    from ...extraction.attachment_ledger import AttachmentEntry
    from ...providers._errors import ProviderContent


def _check_captures(
    checks: Checks,
    content: ProviderContent,
) -> None:
    """Match original request inputs in both directions, without filename heuristics."""
    inputs = content.source_inputs
    assert inputs is not None
    resources = inputs.sources.resources
    primary = inputs.primary if inputs.primary is not None else content.body
    checks.check(
        "source",
        "primary" in resources and resources["primary"].body == primary,
        "source_region_missing",
        "primary",
        "acquisition",
    )
    captured = {"primary"}
    for filename, body in inputs.resources.items():
        key = filename if filename in resources else "subresources/" + filename
        checks.check(
            "source",
            key not in captured and key in resources and resources[key].body == body,
            "source_entry_missing",
            key,
            "acquisition",
        )
        captured.add(key)
    for key in resources.keys() - captured:
        resource = resources[key]
        if not (resource.embedded and resource.parent is not None):
            checks.issue("source", "source_entry_missing", key, "acquisition")


def _viewer_edges(
    checks: Checks,
    sources: DocumentSources,
    registry: ObjectRegistry,
    parents: dict[SourceRef, Resource],
) -> None:
    """Bind each viewer representation to a control and its verified response."""
    viewers = [
        (obj, rep)
        for obj in registry.objects.values()
        for rep in obj.representations
        if rep.role == "viewer_entry"
    ]
    if not viewers:
        return
    entries: dict[str, list[SourceRef]] = defaultdict(list)
    for ledger in sources.ledgers.values():
        for entry in ledger.entries:
            if entry.source.role in {"table_page", "figure_page", "link"}:
                entries[urldefrag(entry.target).url].append(entry.source)
    for obj, rep in viewers:
        candidates = entries.get(rep.source_locator.get("url", ""), [])
        ok = bool(candidates)
        if rep.acquisition_status == "acquired" and any(
            src.role == "table_page" for src in candidates
        ):
            ok = any(src in parents for src in candidates)
            for src in candidates:
                child = parents.get(src)
                if child and child.kind == "image":
                    checks.check(
                        "objects",
                        any(
                            image.role == "image"
                            and image.source_locator.get("url") == child.url
                            and image.source_locator.get("source", {}).get(
                                "resource_id"
                            )
                            == child.resource_id
                            for image in obj.representations
                        ),
                        "object_binding_unresolved",
                        child.resource_id,
                        obj.object_id,
                    )
        if rep.acquisition_status == "failed":
            origin = obj.origins[0].source
            checks.issue(
                "objects",
                "table_body_missing"
                if obj.kind == "table"
                else "representation_missing",
                source=origin.resource_id + origin.node_path,
                target=obj.object_id,
            )
        checks.check(
            "source",
            ok,
            "source_entry_missing",
            obj.origins[0].source.node_path,
            obj.object_id,
        )
        for part in obj.parts:
            if part.source.resource_id != "primary":
                checks.check(
                    "relations",
                    any(
                        src in parents
                        and parents[src].resource_id == part.source.resource_id
                        for src in candidates
                    ),
                    "object_binding_unresolved",
                    part.source.resource_id,
                    obj.object_id,
                )


def _definitions(
    checks: Checks,
    article: ArticleModel,
    registry: ObjectRegistry,
    sources: DocumentSources,
) -> None:
    occurrences: Counter[tuple[str, str, str | None]] = Counter()
    targets: dict[str, set[str]] = defaultdict(set)
    controls: dict[tuple[str, str], set[str]] = defaultdict(set)
    for obj in registry.objects.values():
        if obj.kind in {"attachment", "source_data"}:
            for origin in obj.origins:
                controls[origin.source.resource_id, origin.source.node_path].add(
                    obj.object_id
                )
        for key in obj.reference_targets:
            targets[key.lstrip("#")].add(obj.object_id)

    # Source positions were assigned on the immutable input before selection.
    locations = {
        key: set(ledger.paths)
        for key, ledger in sources.ledgers.items()
        if key in sources.resources and sources.resources[key].kind in {"xml", "html"}
    }

    def position(ref: SourceRef, target: str) -> None:
        rid = ref.resource_id
        path = ref.node_path
        if "#/" in path and rid == "primary" and sources.projected_script_paths:
            # Only exact positions in the retained fields survive script removal.
            known = path in sources.projected_script_paths
        else:
            known = rid not in locations or path.partition("#/")[0] in locations[rid]
        checks.check(
            "content",
            rid in sources.resources and known,
            "block_added",
            rid + ref.node_path,
            target,
        )

    for i, citation in enumerate(article.references):
        for member in walk_content(citation.segments):
            position(member.source, f"references[{i}]")

    def fields():
        for section in article.sections:
            yield section.section_id, (*section.rich_heading, *section.segments)
        for obj in registry.objects.values():
            for _, content in obj.content_fields():
                yield obj.section_id, content

    for section_id, content in fields():
        for item in walk_content(content):
            position(item.source, section_id or "")
            if isinstance(item, ObjectEmbed):
                occurrences[item.object_id, item.role, item.part_id] += 1
                owner = registry.objects.get(item.object_id)
                checks.check(
                    "objects",
                    owner is not None,
                    "object_missing",
                    item.source.node_path,
                    section_id or "",
                )
                if owner:
                    checks.check(
                        "relations",
                        owner.section_id == section_id,
                        "section_owner_mismatch",
                        item.source.node_path,
                        owner.object_id,
                    )
            if (
                isinstance(item, Link)
                and (
                    item.target_ids
                    or (item.source.resource_id, item.source.node_path) in controls
                )
                and item.source.role != "anchor"
            ):
                candidates = {
                    key for name in item.target_ids for key in targets.get(name, ())
                }
                candidates.update(
                    controls.get((item.source.resource_id, item.source.node_path), ())
                )
                if item.target_object_id or candidates:
                    checks.check(
                        "relations",
                        candidates == {item.target_object_id}
                        if len(candidates) == 1
                        else not item.target_object_id,
                        "reference_target_mismatch",
                        item.source.node_path,
                        section_id or "",
                    )
    checks.check(
        "objects",
        registry.discovery_complete,
        "object_binding_unresolved",
        "primary",
        "object_registry",
    )
    for oid, obj in registry.objects.items():
        checks.check(
            "objects",
            bool(obj.origins and not obj.binding_issue),
            "object_binding_unresolved",
            obj.origins[0].source.node_path if obj.origins else "",
            oid,
        )
        if not obj.representations and obj.origins:
            ref = obj.origins[0].source
            checks.issue(
                "objects",
                "table_body_missing"
                if obj.kind == "table"
                else "representation_missing",
                ref.resource_id + ref.node_path,
                oid,
            )
        elif obj.kind == "table" and obj.table_body_status == "missing":
            checks.issue("objects", "table_body_missing", obj.source_anchor, oid)
        for part in obj.parts:
            if part.status == "missing":
                checks.issue(
                    "objects", "table_body_missing", part.source.node_path, oid
                )
            elif part.status == "unresolved":
                for reason in part.reasons or ("table_column_mapping_unresolved",):
                    checks.issue("relations", reason, part.source.node_path, oid)
            reps = [
                r
                for r in obj.representations
                if r.role == "structured_markdown" and r.part_id == part.part_id
            ]
            checks.check(
                "objects",
                len(reps) == 1
                and not reps[0].binary_required
                and reps[0].source_locator == asdict(part.source),
                "representation_missing",
                part.source.resource_id + part.source.node_path,
                oid,
            )
            checks.check(
                "objects",
                occurrences[oid, "table_body", part.part_id]
                == int(part.status != "missing"),
                "table_part_missing",
                part.source.resource_id + part.source.node_path,
                oid,
            )


def _check_inventory(
    checks: Checks,
    sources: DocumentSources,
    controls: list[AttachmentEntry],
    objects: list[PaperObject],
    *,
    complete: bool,
    materials: SupplementaryResult | None,
) -> None:
    """Every requested index entry must name the object bound to its original control."""
    for code, location in sources.discovery_losses:
        checks.issue("source", code, location, "attachments")
        complete = False
    if materials is not None:
        listed = [item.get("object_id") for item in materials.assets]
        matched = listed == [obj.object_id for obj in objects]
        checks.check("objects", matched, "object_missing", "attachments")
        complete &= matched and materials.discovery_complete
    check_attachments(
        checks,
        controls,
        registered=objects,
        requested=materials is not None,
        discovery_complete=complete,
        discovery_status=materials.discovery_status if materials is not None else None,
        available_indices=[
            r.request_url or r.url
            for key, r in sources.resources.items()
            if key != "primary"
        ],
    )


def verify_article_sources(
    content: ProviderContent,
    article: ArticleModel,
    materials: SupplementaryResult | None = None,
) -> None:
    """Record the source decision before the envelope takes ownership of the index."""
    inventory = article.diagnostics.get("attached_supplementary")
    if materials is None and inventory is not None:
        materials = SupplementaryResult(**inventory)
    evidence = audit_source(content, article, materials=materials)
    article.source_evidence = evidence
    if materials is not None and any(
        issue["code"] == "discovery_incomplete"
        for issue in evidence.get("checks", {}).get("issues", ())
    ):
        materials.discovery_status = "incomplete"
        materials.discovery_complete = False
        if inventory is not None:
            inventory.update(discovery_complete=False, discovery_status="incomplete")


def audit_source(
    content: ProviderContent,
    article: ArticleModel,
    *,
    materials: SupplementaryResult | None = None,
) -> dict[str, Any]:
    """Check captured resources, registered objects and losses after assembly."""
    inputs = content.source_inputs
    if not inputs:
        return {}
    sources = inputs.sources
    registry = article.object_registry
    provider = (
        registry.provider
        if registry
        else article.acquisition.provider
        if article.acquisition
        else sources.registry.provider
        if sources.registry
        else None
    ) or "unknown"
    checks = Checks()
    received = check_resources(checks, sources)
    _check_captures(checks, content)
    for ref in sources.unresolved_references:
        checks.issue(
            "relations",
            "reference_target_mismatch",
            ref.resource_id + ref.node_path,
            ref.role,
        )
    for ref in sources.unresolved_affiliations:
        checks.issue(
            "relations",
            "attribution_mismatch",
            ref.resource_id + ref.node_path,
            "affiliations",
        )
    for ref in sources.unresolved_media:
        checks.issue(
            "objects", "unsupported_media", ref.resource_id + ref.node_path, ref.role
        )
    for ref in sources.unresolved_blocks:
        checks.issue(
            "content", "block_boundary_lost", ref.resource_id + ref.node_path, ref.role
        )
    losses = article.quality.semantic_losses
    if losses.degraded_formulas or losses.formula_missing_count:
        checks.issue("content", "formula_degraded", "primary", "semantic_losses")
    if losses.table_semantic_loss_count:
        checks.issue("content", "table_semantic_loss", "primary", "semantic_losses")
    if not article.sections:
        checks.issue("content", "block_missing", "primary", "sections")
    elif content.body_sections:
        # The assembler may insert abstracts and bind links. It must retain
        # every block handed off by the provider, including repeated origins.
        handed_off = Counter(
            part.source
            for section in content.body_sections
            for part in section.segments
        )
        assembled = Counter(
            part.source for section in article.sections for part in section.segments
        )
        for ref in handed_off - assembled:
            checks.issue(
                "content", "block_missing", ref.resource_id + ref.node_path, "sections"
            )
    if registry is None:
        checks.issue("objects", "object_registry_missing")
    else:
        try:
            registry.validate()
        except ValueError:
            checks.issue(
                "objects", "object_binding_unresolved", "primary", "object_registry"
            )
        primary = sources.resources.get("primary")
        checks.check(
            "objects",
            bool(primary and registry.route_kind == primary.kind),
            "object_binding_unresolved",
            "primary",
            "object_registry.route_kind",
        )
        _definitions(checks, article, registry, sources)
        _viewer_edges(checks, sources, registry, received)
        controls = [e for entries in sources.attachments.values() for e in entries]
        excluded = {
            obj.object_id
            for obj in registry.objects.values()
            if any(o.source.role == "accepted_manuscript" for o in obj.origins)
        }
        controls_by_location = {
            (entry.source.resource_id, entry.source.node_path, entry.source.role)
            for entry in controls
        }
        materials_in_order = [
            obj
            for obj in registry.objects.values()
            if obj.object_id not in excluded
            if obj.kind in {"source_data", "attachment"}
            or obj.kind in {"figure", "table"}
            and obj.region == "supplementary"
            and any(
                (origin.source.resource_id, origin.source.node_path, obj.kind)
                in controls_by_location
                for origin in obj.origins
            )
        ]
        _check_inventory(
            checks,
            sources,
            controls,
            materials_in_order,
            complete=registry.discovery_complete,
            materials=materials,
        )
    return pack_evidence(checks, sources=sources, provider=provider)


def audit_supplementary(result: SupplementaryResult, provider: str) -> dict[str, Any]:
    """Reconcile original publisher controls against registered independent objects."""
    sources: DocumentSources = result.__dict__.get("_sources") or DocumentSources()
    registry = result.object_registry
    checks = Checks()
    if "primary" not in sources.resources:
        checks.issue("source", "source_unavailable", "primary")
    if registry is None:
        checks.issue("objects", "object_missing", "attachments")
    received = check_resources(checks, sources)
    if registry:
        _viewer_edges(checks, sources, registry, received)
    entries = [e for controls in sources.attachments.values() for e in controls]
    complete = bool(
        registry and registry.discovery_complete and "primary" in sources.resources
    )
    objects = list(registry.objects.values()) if registry else []
    for obj in objects:
        origin = obj.origins[0].source if obj.origins else None
        checks.check(
            "objects",
            not obj.binding_issue and origin is not None,
            "object_binding_unresolved",
            f"{origin.resource_id}:{origin.node_path}" if origin else "attachments",
            obj.object_id,
        )
    _check_inventory(
        checks,
        sources,
        entries,
        [obj for obj in objects if not obj.parent_object_id],
        complete=complete,
        materials=result,
    )
    if checks.issues:
        result.discovery_status = "incomplete"
        result.discovery_complete = False
        if registry is not None:
            registry.discovery_complete = False
    if not sources.route:
        sources.route = "supplementary"
    return pack_evidence(checks, sources=sources, provider=provider)

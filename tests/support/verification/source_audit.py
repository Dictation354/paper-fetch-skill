"""Verify registered inputs and the assembled article before any request projection."""

from __future__ import annotations

from collections import Counter, defaultdict
from copy import copy
from dataclasses import asdict
from typing import TYPE_CHECKING, Any
from urllib.parse import urldefrag
from xml.etree.ElementTree import Element

from bs4 import Tag

from paper_fetch.extraction.source_ledger import DocumentSources, Resource
from paper_fetch.models.objects import ObjectRegistry, PaperObject
from paper_fetch.models.schema import ArticleModel, SupplementaryResult
from paper_fetch.models.segments import (
    Link,
    ObjectEmbed,
    Segment,
    SourceRef,
    walk_content,
)

from .attachment_fidelity import check_attachment_sources, check_attachments
from .attribution_fidelity import check_attribution
from .body_fidelity import check_document
from .deep_scope import check_template, reconcile_templates
from .fidelity import Checks, pack_evidence
from .fidelity_templates import Template, identify
from .inline_fidelity import XmlTargets, xml_targets
from .mdpi_facts import check_preview, projected_fields
from .object_fields import check_object_media
from .observations import Node, Observation, name, observe
from .source_coverage import _inspect, check_entry_owners, check_resources
from .table_fidelity import check_table_part, check_xml_table, observe_table
from .xml_objects import check_float_anchors, check_xml_objects

if TYPE_CHECKING:
    from paper_fetch.extraction.attachment_ledger import AttachmentEntry
    from paper_fetch.providers._errors import ProviderContent


def _check_captures(
    checks: Checks,
    content: ProviderContent,
    embedded: set[str],
) -> None:
    """Match original request inputs in both directions, without filename heuristics."""
    inputs = content.source_inputs
    assert inputs is not None
    resources = inputs.sources.resources
    primary = inputs.primary if inputs.primary is not None else content.body
    checks.check(
        "G1",
        "primary" in resources and resources["primary"].body == primary,
        "source_region_missing",
        "primary",
        "acquisition",
    )
    captured = {"primary", *embedded}
    for filename, body in inputs.resources.items():
        key = filename if filename in resources else "subresources/" + filename
        checks.check(
            "G1",
            key not in captured and key in resources and resources[key].body == body,
            "source_entry_missing",
            key,
            "acquisition",
        )
        captured.add(key)
    for key in resources.keys() - captured:
        checks.issue("G1", "source_entry_missing", key, "acquisition")


def _innovation_api(checks: Checks, sources: DocumentSources) -> None:
    """The primary HTML must be the HTML field returned for the landing-page entry."""
    landing = sources.roots.get("landing.html")
    response = sources.resources.get("response.json")
    slots = (
        [
            path
            for path, _, field in _inspect(landing, "html")
            if field.get("id") == "FullText"
        ]
        if isinstance(landing, Tag)
        else []
    )
    checks.check(
        "G1",
        bool(
            response
            and len(slots) == 1
            and response.parent == SourceRef("landing.html", slots[0], "request")
        ),
        "source_entry_missing",
        "landing.html#FullText",
        "response.json",
    )
    data = sources.roots.get("response.json")
    fragment = data.get("htmlContent") if isinstance(data, dict) else None
    primary = sources.resources.get("primary")
    checks.check(
        "G1",
        bool(
            primary and isinstance(fragment, str) and fragment.encode() == primary.body
        ),
        "source_region_missing",
        "response.json/htmlContent",
        "primary",
    )


def _ieee_apis(
    checks: Checks,
    sources: DocumentSources,
    *,
    requested: bool,
    independent: bool,
) -> None:
    """Xplore advertises APIs independently of the responses selected by the client."""
    origin = "subresources/landing.json"
    raw = sources.roots.get(origin)
    if not isinstance(raw, dict):
        if independent:
            checks.issue("G1", "source_entry_missing", "primary", origin)
        return
    sections = raw.get("sections")
    flags = sections if isinstance(sections, dict) else {}

    def enabled(value: Any) -> bool:
        return str(value).strip().casefold() in {"true", "yes", "1", "y"}

    if requested:
        advertised = [
            path
            for path, value in (
                ("/sections/multimedia", flags.get("multimedia")),
                ("/hasMultimedia", raw.get("hasMultimedia")),
                ("/multimedia", raw.get("multimedia")),
            )
            if enabled(value)
        ]
        if advertised:
            key = "subresources/multimedia.json"
            body = sources.roots.get(key)
            edge = sources.resources[key].parent if key in sources.resources else None
            checks.check(
                "G1",
                isinstance(body, dict)
                and isinstance(body.get("multimedia"), list)
                and edge == SourceRef(origin, advertised[0], "request"),
                "source_entry_missing",
                origin + advertised[0],
                key,
            )


def _viewer_edges(
    checks: Checks,
    sources: DocumentSources,
    registry: ObjectRegistry,
    parents: dict[SourceRef, Resource],
) -> None:
    """Bind each viewer representation to a control and its verified response."""
    edges = {e.source: e for ledger in sources.ledgers.values() for e in ledger.entries}
    for obj in registry.objects.values():
        for rep in obj.representations:
            if rep.role != "viewer_entry":
                continue
            url = rep.source_locator.get("url")
            candidates = [
                src
                for src, entry in edges.items()
                if src.role in {"table_page", "figure_page", "link"}
                and urldefrag(entry.target).url == url
            ]
            ok = bool(candidates)
            if rep.acquisition_status == "acquired" and registry.provider == "springer":
                ok = any(src in parents for src in candidates)
                for src in candidates:
                    child = parents.get(src)
                    if child and child.kind == "image":
                        checks.check(
                            "G3",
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
                    "G3",
                    "table_body_missing"
                    if obj.kind == "table"
                    else "representation_missing",
                    source=origin.resource_id + origin.node_path,
                    target=obj.object_id,
                )
            checks.check(
                "G1",
                ok,
                "source_entry_missing",
                obj.origins[0].source.node_path,
                obj.object_id,
            )
            for part in obj.parts:
                if part.source.resource_id != "primary":
                    checks.check(
                        "G4",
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

    # G1 separately verifies every ledger path against the original child
    # sequence. Check the inverse map too, including inlines, not only roots.
    locations = {
        key: set(ledger.paths)
        for key, ledger in sources.ledgers.items()
        if key in sources.resources and sources.resources[key].kind in {"xml", "html"}
    }

    panel = sources.roots.get("subresources/author-panel.json")
    if registry.provider == "elsevier" and panel:
        from .source_coverage import _inspect

        locations["primary"].update(
            panel["origin"] + path
            for path, _, value in _inspect(panel["groups"], "json")
            if isinstance(value, dict) and "#name" in value
        )

    def position(ref: SourceRef, target: str) -> None:
        rid = ref.resource_id
        path = ref.node_path
        if registry.provider in {"mdpi", "elsevier"} and "#/" in path and not panel:
            # The template resolves the JSON field inside the original script.
            path = path.partition("#/")[0]
        checks.check(
            "G2",
            rid in sources.resources
            and (rid not in locations or path in locations[rid]),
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
                    "G3",
                    owner is not None,
                    "object_missing",
                    item.source.node_path,
                    section_id or "",
                )
                if owner:
                    checks.check(
                        "G4",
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
                        "G4",
                        candidates == {item.target_object_id}
                        if len(candidates) == 1
                        else not item.target_object_id,
                        "reference_target_mismatch",
                        item.source.node_path,
                        section_id or "",
                    )
    checks.check(
        "G3",
        registry.discovery_complete,
        "object_binding_unresolved",
        "primary",
        "object_registry",
    )
    for oid, obj in registry.objects.items():
        checks.check(
            "G3",
            bool(obj.origins and not obj.binding_issue),
            "object_binding_unresolved",
            obj.origins[0].source.node_path if obj.origins else "",
            oid,
        )
        if not obj.representations and obj.origins:
            ref = obj.origins[0].source
            checks.issue(
                "G3",
                "table_body_missing"
                if obj.kind == "table"
                else "representation_missing",
                ref.resource_id + ref.node_path,
                oid,
            )
        for part in obj.parts:
            reps = [
                r
                for r in obj.representations
                if r.role == "structured_markdown" and r.part_id == part.part_id
            ]
            checks.check(
                "G3",
                len(reps) == 1
                and not reps[0].binary_required
                and reps[0].source_locator == asdict(part.source),
                "representation_missing",
                part.source.resource_id + part.source.node_path,
                oid,
            )
            checks.check(
                "G3",
                occurrences[oid, "table_body", part.part_id]
                == int(part.status != "missing"),
                "table_part_missing",
                part.source.resource_id + part.source.node_path,
                oid,
            )


def _native_objects(
    checks: Checks,
    resource: Resource,
    nodes: dict[str, Node],
    observed: Observation,
    registry: ObjectRegistry,
    article: ArticleModel | None = None,
    *,
    targets: XmlTargets | None = None,
    arxiv_abstract: Tag | None = None,
) -> set[str]:
    rid = resource.resource_id
    if targets is None:
        targets = xml_targets(nodes)
    embedded = check_object_media(checks, resource, nodes, registry)
    table_blocks: dict[str, list[Segment]] = defaultdict(list)
    if resource.kind == "xml" and article:
        if registry.provider == "elsevier":
            check_float_anchors(checks, resource, nodes, article)
        for section in article.sections:
            for block in section.segments:
                prefix, sep, tail = block.source.node_path.rpartition("/table-wrap[")
                if sep and block.source.resource_id == rid:
                    table_blocks[prefix + sep + tail.partition("/")[0]].append(block)
    if resource.kind == "xml":
        check_xml_objects(checks, resource, nodes, registry, targets)
    if registry.provider == "elsevier" and article is not None:
        from .sciencedirect import check_figure_labels

        check_figure_labels(checks, nodes, resource, article)
    origins: dict[str, list[PaperObject]] = defaultdict(list)
    parts: dict[SourceRef, dict[str, PaperObject]] = defaultdict(dict)
    for obj in registry.objects.values():
        for origin in obj.origins:
            if origin.source.resource_id == rid:
                origins[origin.source.node_path].append(obj)
        for part in obj.parts:
            if part.source.resource_id == rid:
                checks.check(
                    "G3",
                    obj.object_id not in parts[part.source],
                    "object_binding_unresolved",
                    part.source.node_path,
                    obj.object_id,
                )
                parts[part.source][obj.object_id] = obj
    # A single fetched page can serve several distinct table definitions. The
    # original request controls, checked by _viewer_edges, establish membership
    # independently of whether any cells survived in those objects.
    viewers: dict[str, PaperObject] = {}
    if (
        resource.parent
        and registry.provider == "springer"
        and resource.parent.role == "table_page"
    ):
        for control in (resource.parent, *resource.aliases):
            matches = [
                table
                for table in registry.objects.values()
                if table.kind == "table"
                and any(
                    o.role == "viewer_entry"
                    and o.source.resource_id == control.resource_id
                    and o.source.node_path == control.node_path
                    for o in table.origins
                )
            ]
            checks.check(
                "G3",
                len(matches) == 1,
                "object_binding_unresolved",
                control.resource_id + control.node_path,
            )
            for table in matches:
                viewers[table.object_id] = table
    expected: set[SourceRef] = set()
    for fact in observed.objects:
        path = fact.source.node_path
        node = nodes[path]
        owners = {
            o.object_id: o
            for p in fact.origins or (fact.source,)
            for o in origins.get(p.node_path, ())
            if o.kind == fact.kind
        }
        for position in fact.part_sources:
            owners.update(parts.get(position, {}))
        if (
            rid == "subresources/arxiv-abstract.html"
            and arxiv_abstract is not None
            and fact.kind == "table"
            and isinstance(node, Tag)
        ):
            from .latexml import catalogue_table

            if catalogue_table(arxiv_abstract, node):
                checks.check("G3", not owners, "object_binding_unresolved", rid + path)
                continue
        if fact.kind == "table" and viewers:
            owners.update(viewers)
            valid = owners.keys() == viewers.keys()
        else:
            valid = len(owners) == 1
        checks.check(
            "G3", bool(owners), "object_missing", rid + path, "object_registry.objects"
        )
        if not owners:
            for position in fact.part_sources:
                checks.issue(
                    "G3",
                    "table_part_missing",
                    rid + position.node_path,
                    "object_registry.objects",
                )
            continue
        checks.check(
            "G3", valid, "object_binding_unresolved", rid + path, ",".join(owners)
        )
        raw_parts = {}
        if fact.kind == "table" and isinstance(node, Tag):
            for position in fact.part_sources:
                raw = observe_table(
                    nodes[position.node_path],
                    source=position,
                    source_url=resource.url,
                    provider=registry.provider,
                )
                if raw:
                    raw_parts[position] = raw[0]
        for obj in owners.values():
            roles = [rep.role for rep in obj.representations]
            checks.check(
                "G3",
                all(role in roles for role in fact.roles),
                "representation_missing",
                rid + path,
                obj.object_id,
            )
            if fact.kind == "box" and article and isinstance(node, Tag):
                owners_in_body = [
                    section
                    for section in article.sections
                    if section.section_id == obj.section_id
                    and section.kind == "floating_box"
                    and section.source_selector == obj.source_anchor
                ]
                heading = node.select_one(
                    ".tl-lowest-section,.tl-third-level-section, :scope > figcaption > .heading"
                ) or node.parent.select_one(":scope > header .label")
                checks.check(
                    "G4",
                    len(owners_in_body) == 1
                    and heading is not None
                    and "".join(heading.stripped_strings).replace(" ", "")
                    == "".join(owners_in_body[0].heading.split()),
                    "section_owner_mismatch",
                    rid + path,
                    obj.object_id,
                )
            if fact.kind != "table":
                continue
            expected.update(fact.part_sources)
            if isinstance(node, Element):
                check_xml_table(
                    checks,
                    node,
                    obj,
                    source=fact.source,
                    source_url=resource.url,
                    parent=nodes.get(path.rpartition("/")[0]),
                    targets=targets,
                    blocks=table_blocks[path],
                )
                continue
            if fact.part_sources:
                actual = {p.source: p for p in obj.parts if p.source.resource_id == rid}
                positions = set(fact.part_sources)
                checks.check(
                    "G3",
                    actual.keys() <= positions,
                    "object_binding_unresolved",
                    rid + path,
                    obj.object_id,
                )
                checks.check(
                    "G4",
                    [p for p in actual if p in positions]
                    == [p for p in fact.part_sources if p in actual],
                    "block_order_changed",
                    rid + path,
                    obj.object_id,
                )
                for position in fact.part_sources:
                    found = actual.get(position)
                    checks.check(
                        "G3",
                        found is not None,
                        "table_part_missing",
                        rid + position.node_path,
                        obj.object_id,
                    )
                    if found is not None and position in raw_parts:
                        check_table_part(
                            checks, raw_parts[position], found, targets=targets
                        )
    for ref in parts.keys() - expected:
        for oid in parts[ref]:
            checks.issue("G3", "object_binding_unresolved", rid + ref.node_path, oid)
    for region in observed.facts:
        if region.source.role == "unresolved_region":
            checks.issue("G1", "unresolved_region", region.location)
    return embedded


def _templates(
    checks: Checks,
    resource: Resource,
    root: Node,
    nodes: dict[str, Node],
    templates: tuple[Template, ...],
    article: ArticleModel,
    mdpi_rows: list[tuple[int, str, str]],
) -> dict[Template, Checks]:
    runs = {}
    for template in templates:
        if not template.version:
            continue
        run = Checks(
            formula_diagnostics=checks.formula_diagnostics,
            tex_validations=checks.tex_validations,
        )
        check_template(run, resource, root, nodes, article, template)
        if template.name in {
            "nature",
            "springer-link",
            "atypon-science",
            "atypon-pnas",
            "ams",
            "mdpi",
            "taylor-francis",
            "annual-reviews",
            "iop",
            "cambridge-core",
            "innovation-landing",
        }:
            assert isinstance(root, Tag)
            check_attribution(
                run,
                root=root,
                provider=template.provider,
                metadata=article.metadata,
                nodes=nodes,
                sections=article.sections,
                mdpi_rows=mdpi_rows,
            )
        checks.extend(run)
        runs[template] = run
    return runs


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
    if materials is not None:
        listed = [item.get("object_id") for item in materials.assets]
        matched = listed == [obj.object_id for obj in objects]
        checks.check("G3", matched, "object_missing", "attachments")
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


def _plos_manuscript(root: Element) -> Element:
    """Check article ownership after the full resource and its ledger were verified."""
    parent = root.findtext("{*}front/{*}article-meta/{*}article-id[@pub-id-type='doi']")
    if not parent or not parent.strip():
        return root
    parent = parent.strip().casefold()
    # Keep the positions of all other children, including other sub-articles.
    view = copy(root)
    for index, child in enumerate(root):
        if name(child) != "sub-article":
            continue
        doi = child.findtext("{*}front-stub/{*}article-id[@pub-id-type='doi']")
        if not doi or not doi.strip() or doi.strip().casefold() == parent:
            continue
        links = child.findall(
            "{*}front-stub/{*}related-object[@document-id-type='doi']"
        )
        relations = {
            link.get("link-type")
            for link in links
            if link.get("document-id", "").strip().casefold() == parent
        }
        if relations.intersection(
            {"peer-reviewed-article", "rebutted-decision-letter"}
        ):
            view[index] = Element(child.tag)
    return view


def audit_source(
    content: ProviderContent,
    article: ArticleModel,
    *,
    materials: SupplementaryResult | None = None,
) -> dict[str, Any]:
    """Compare untouched publisher inputs to the actual, assembled model."""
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
    checks = Checks(
        formula_diagnostics=article.quality.semantic_losses.formula_diagnostics,
        tex_validations=sources.tex_validations,
    )
    expected: list[Template] = []
    executed: dict[Template, Checks] = {}
    controls: list[AttachmentEntry] = []
    discovery_complete = True
    received = check_resources(checks, sources)
    if registry is None:
        checks.fail("G3", "object_registry_missing")
    else:
        try:
            registry.validate()
        except ValueError:
            checks.issue(
                "G3", "object_binding_unresolved", "primary", "object_registry"
            )
        if "primary" in sources.resources:
            checks.check(
                "G3",
                registry.route_kind == sources.resources["primary"].kind,
                "object_binding_unresolved",
                "primary",
                "object_registry.route_kind",
            )
        _definitions(checks, article, registry, sources)
        _viewer_edges(checks, sources, registry, received)
    embedded: set[str] = set()
    if provider == "innovation":
        _innovation_api(checks, sources)
    if provider == "elsevier" and sources.route == "xml_api":
        from .xml_references import check_completion_sources

        check_completion_sources(checks, sources, article)
    if provider == "ieee":
        from .browser_regions import check_ieee_metadata

        _ieee_apis(checks, sources, requested=materials is not None, independent=False)
        check_ieee_metadata(checks, sources, article)
    arxiv_abstract = None
    if provider == "arxiv":
        from .latexml import check_abstract_fields, verified_abstract

        arxiv_abstract = verified_abstract(sources)
        if arxiv_abstract is not None:
            check_abstract_fields(
                checks, arxiv_abstract, article, content.merged_metadata or {}
            )
    table_mirrors = {}
    if provider == "tandf" and "primary" in sources.roots:
        from .observations import check_tandf_viewers

        table_mirrors = check_tandf_viewers(checks, sources, embedded=embedded)
    _check_captures(checks, content, embedded)
    for key, res in sources.resources.items():
        if key not in sources.ledgers or key not in sources.roots:
            checks.fail("G1", "source_region_missing", key)
            continue
        root = sources.roots[key]
        if provider == "plos" and isinstance(root, Element):
            root = _plos_manuscript(root)
        entries = sources.attachments.get(key, ())
        discovery_complete &= check_attachment_sources(
            checks,
            root=root,
            provider=provider,
            source_url=res.url,
            entries=entries,
            resource_id=key,
            sources=sources,
        )
        if (
            key == "subresources/main-document.html"
            and provider in {"cambridge", "wiley"}
            and isinstance(root, Tag)
        ):
            from .linked_document import check_linked_document

            for template in identify(res, root, provider, sources.route):
                expected.append(template)
                if template.version:
                    run = Checks()
                    check_linked_document(run, sources, root, template, article)
                    checks.extend(run)
                    executed[template] = run
            continue
        controls.extend(entries)
        if not isinstance(root, (Tag, Element)):
            continue
        nodes = {path: node for path, _, node in _inspect(root, res.kind)}
        frontiers_page = (
            provider == "frontiers"
            and sources.route == "xml"
            and key == "subresources/landing.html"
            and isinstance(root, Tag)
        )
        if registry and not frontiers_page:
            table_mirrors.update(
                check_entry_owners(checks, sources, res, nodes, article, received)
            )
        observation = observe(res, root, table_mirrors=table_mirrors)
        targets = xml_targets(nodes)
        if provider == "copernicus" and key == "primary" and isinstance(root, Element):
            from .source_coverage import copernicus_panel_labels

            page = sources.roots.get("subresources/landing.html")
            if isinstance(page, Tag):
                targets.panel_labels.update(copernicus_panel_labels(root, page))
        mdpi_rows = []
        if provider == "mdpi" and key == "primary" and isinstance(root, Tag):
            mdpi_rows = projected_fields(checks, sources, root, nodes, targets)
        for path, script, preview in targets.preview_scripts.values():
            check_preview(checks, key + path, script, preview)
        if registry:
            if frontiers_page:
                from .frontiers import check_landing

                observation = check_landing(
                    checks, sources, res, registry, nodes, observation
                )
            _native_objects(
                checks,
                res,
                nodes,
                observation,
                registry,
                article,
                targets=targets,
                arxiv_abstract=arxiv_abstract,
            )
            if key == "primary" and provider == "wiley" and isinstance(root, Tag):
                from .formula_fidelity import check_wiley_alternatives

                check_wiley_alternatives(checks, sources, root, nodes, article)
            elif key == "primary" and provider == "cambridge" and isinstance(root, Tag):
                from .cambridge import check_cambridge_alternatives

                check_cambridge_alternatives(checks, sources, root, nodes, article)
            elif key == "primary" and provider == "ams" and isinstance(root, Tag):
                from .ams_facts import check_ams_projection

                check_ams_projection(checks, sources, root, nodes, article)
        metadata = sources.resolver_metadata
        if provider == "frontiers" and key == "primary" and isinstance(root, Element):
            from .frontiers import redirected_landing

            original = metadata.get("landing_page_url")
            landing = inputs.parameters.get("landing_url")
            if not original and (
                page := sources.resources.get("subresources/landing.html")
            ):
                # The same page is checked against its canonical link and the XML.
                metadata = {**metadata, "landing_page_url": page.url}
            elif inputs.parameters.get(
                "discovery_reason"
            ) == "landing_redirect" and redirected_landing(
                root, res.url, original, landing
            ):
                metadata = {**metadata, "landing_page_url": landing}
        check_document(
            checks,
            res,
            root,
            nodes,
            article,
            observation,
            targets=targets,
            resolver_metadata=metadata,
            arxiv_abstract=arxiv_abstract,
        )
        applicable = identify(res, root, provider, sources.route)
        expected.extend(applicable)
        executed.update(
            _templates(checks, res, root, nodes, applicable, article, mdpi_rows)
        )
    if registry:
        manuscripts = [
            obj
            for obj in registry.objects.values()
            if any(o.source.role == "accepted_manuscript" for o in obj.origins)
        ]
        if provider == "elsevier" and sources.route == "xml_api":
            primary = sources.roots["primary"]
            declared = [
                path
                for path, _, n in _inspect(primary, "xml")
                if name(n) == "object" and n.get("type") == "AAM-PDF"
            ]
            checks.check(
                "G3",
                declared == [obj.origins[0].source.node_path for obj in manuscripts],
                "object_binding_unresolved",
                "primary",
                "accepted_manuscript",
            )
            for obj in manuscripts:
                checks.check(
                    "G3",
                    any(r.role == "attachment_file" for r in obj.representations),
                    "representation_missing",
                    obj.origins[0].source.node_path,
                    obj.object_id,
                )
        excluded = {obj.object_id for obj in manuscripts}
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
            complete=discovery_complete,
            materials=materials,
        )
    return pack_evidence(
        checks,
        sources=sources,
        provider=provider,
        required=expected,
        templates=reconcile_templates(expected, executed),
    )


def audit_supplementary(result: SupplementaryResult, provider: str) -> dict[str, Any]:
    """Reconcile original publisher controls against registered independent objects."""
    sources: DocumentSources = result.__dict__.get("_sources") or DocumentSources()
    registry = result.object_registry
    checks = Checks()
    if "primary" not in sources.resources:
        checks.fail("G1", "source_unavailable", "primary")
    if registry is None:
        checks.fail("G3", "object_missing", "attachments")
    received = check_resources(checks, sources)
    if registry and provider == "springer":
        _viewer_edges(checks, sources, registry, received)
    if provider == "ieee":
        _ieee_apis(checks, sources, requested=True, independent=True)
    entries: list[AttachmentEntry] = []
    embedded: set[str] = set()
    complete = True
    for key, resource in sources.resources.items():
        if key not in sources.roots or key not in sources.ledgers:
            checks.fail("G1", "source_region_missing", key)
            complete = False
            continue
        root = sources.roots[key]
        if provider == "plos" and isinstance(root, Element):
            root = _plos_manuscript(root)
        if registry and provider == "springer" and isinstance(root, Tag):
            nodes = {path: node for path, _, node in _inspect(root, resource.kind)}
            if key == "primary":
                embedded.update(check_object_media(checks, resource, nodes, registry))
            else:
                embedded.update(
                    _native_objects(
                        checks, resource, nodes, observe(resource, root), registry
                    )
                )
        controls = sources.attachments.get(key, ())
        complete &= check_attachment_sources(
            checks,
            root=root,
            provider=provider,
            resource_id=key,
            source_url=resource.url,
            entries=controls,
            sources=sources,
        )
        entries.extend(controls)
    objects = list(registry.objects.values()) if registry else []
    for obj in objects:
        origin = obj.origins[0].source if obj.origins else None
        checks.check(
            "G3",
            not obj.binding_issue and origin is not None,
            "object_binding_unresolved",
            f"{origin.resource_id}:{origin.node_path}" if origin else "attachments",
            obj.object_id,
        )
    _check_inventory(
        checks,
        sources,
        entries,
        [obj for obj in objects if obj.object_id not in embedded],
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

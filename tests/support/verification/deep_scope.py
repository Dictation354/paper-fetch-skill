"""Account separately for each applicable source template, including secondary pages."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from bs4 import Tag

from paper_fetch.extraction.source_ledger import Resource
from paper_fetch.models.schema import ArticleModel
from paper_fetch.models.segments import ListBlock, Paragraph, walk_content

from .fidelity import Checks, TemplateCheck
from .fidelity_templates import Template
from .inline_fidelity import check_content, model_events, source_events
from .latexml import check_arxiv_page, check_equations, check_latexml
from .observations import Node, name
from .publisher_regions import annual_navigation


def reconcile_templates(
    expected: Iterable[Template], executed: Mapping[Template, Checks]
) -> tuple[TemplateCheck, ...]:
    results = []
    for spec in expected:
        run = executed.get(spec)
        codes: tuple[str, ...] = ()
        if not spec.version:
            status = "not_enabled"
            codes = ("template_not_enabled",)
        elif run is None or not run.checked or run.missing:
            status = "failed_to_run"
            codes = ("template_check_incomplete",)
        elif run.issues:
            status = "degraded"
            codes = tuple(sorted({item.code for item in run.issues}))
        else:
            status = "passed"
        results.append(
            TemplateCheck.model_validate(
                dict(
                    provider=spec.provider,
                    route=spec.route,
                    template=spec.name,
                    resource_id=spec.resource_id,
                    rule_version=spec.version,
                    status=status,
                    issue_codes=codes,
                )
            )
        )
    return tuple(results)


def check_template(
    checks: Checks,
    resource: Resource,
    root: Node,
    nodes: dict[str, Node],
    article: ArticleModel,
    template: Template,
) -> None:
    """A signature alone never counts as a template check."""
    registry = article.object_registry

    paths = {id(n): path for path, n in nodes.items()}

    def position(node: Node) -> str:
        return paths[id(node)]

    matched = (
        root.select(template.selector)
        if isinstance(root, Tag)
        else [n for n in root.iter() if name(n) == template.selector]
    )
    objects = list(registry.objects.values()) if registry else []
    links = [
        (section, item)
        for section in article.sections
        for item in walk_content((*section.rich_heading, *section.segments))
        if item.source.resource_id == resource.resource_id
    ]
    for node in matched:
        path = position(node)
        location = resource.resource_id + path
        key = template.name
        if (
            key in {"nature", "springer-link"}
            and isinstance(node, Tag)
            and "main-content" in node.get("class", ())
            and not node.find()
            and not node.get_text(strip=True)
        ):
            checks.fail("G1", "source_region_missing", location, "article.sections")
        elif key == "latexml":
            assert isinstance(node, Tag)
            check_latexml(checks, node, resource, paths, article)
        elif key in {"arxiv-abstract", "arxiv-ancillary"}:
            assert isinstance(node, Tag)
            check_arxiv_page(checks, key, node, resource, article)
        elif key == "innovation-landing":
            assert isinstance(root, Tag)
            identities = [
                str(field.get("value") or field.get("content") or "").strip().casefold()
                for field in root.select(
                    '#articleDoi[value], meta[name="citation_doi"][content]'
                )
            ]
            checks.check(
                "G2",
                bool(identities)
                and all(
                    value == (article.doi or "").casefold() for value in identities
                ),
                "metadata_mismatch",
                location,
                "doi",
            )
            checks.check(
                "G4",
                len(root.select("#References tr.document-box td.td2"))
                == len(article.references),
                "reference_target_mismatch",
                resource.resource_id + "#References",
                "references",
            )
        elif key in {"tandf-figure", "tandf-table"}:
            from urllib.parse import urljoin

            assert isinstance(node, Tag)
            identity = resource.resource_id.split("-", 1)[1].removesuffix(".html")
            candidates = [
                obj
                for obj in objects
                if obj.kind == key.removeprefix("tandf-")
                and identity in obj.reference_targets
            ]
            if key == "tandf-table":
                bound = any(
                    part.source.resource_id == resource.resource_id
                    and part.source.node_path == path
                    for obj in candidates
                    for part in obj.parts
                )
            else:
                original = urljoin(resource.url, str(node["src"]))
                bound = any(
                    rep.role == "image"
                    and original
                    in (
                        rep.source_locator.get("full_size_url"),
                        rep.source_locator.get("url"),
                    )
                    for obj in candidates
                    for rep in obj.representations
                )
            checks.check(
                "G4",
                len(candidates) == 1 and bound,
                "object_binding_unresolved",
                location,
            )
        elif key == "springer-table":
            parts = [
                part
                for obj in objects
                for part in obj.parts
                if part.source.resource_id == resource.resource_id
                and part.source.node_path.startswith(path + "/")
            ]
            images = [
                o
                for o in objects
                if any(
                    origin.source.resource_id == resource.resource_id
                    and origin.source.node_path.startswith(path + "/")
                    for origin in o.origins
                    if origin.role == "image"
                )
            ]
            checks.check(
                "G3",
                bool(parts or images),
                "table_body_missing",
                location,
                "object_registry.objects",
            )
        elif (
            key == "inline-tables"
            and isinstance(node, Tag)
            and template.provider == "arxiv"
        ):
            from .observations import _table_owner

            role, _ = _table_owner(node, path, resource.url)
            declared = any(
                p.source.node_path == path for obj in objects for p in obj.parts
            )
            checks.check(
                "G3",
                declared == (role == "table"),
                "object_missing" if role == "table" else "object_binding_unresolved",
                location,
            )
            if role == "figure":
                for graphic in node.select("img, object[data], svg.ltx_picture"):
                    checks.check(
                        "G4",
                        any(
                            o.source.node_path == position(graphic)
                            for obj in objects
                            for o in obj.origins
                            if o.role == "image"
                        ),
                        "object_binding_unresolved",
                        resource.resource_id + position(graphic),
                    )
            elif role == "list_item":
                for cell in node.select("td, th"):
                    # The source badges are decorative. The author's link or
                    # affiliation next to each badge belongs to this exact cell.
                    loc = position(cell)
                    visible = [
                        b
                        for _, b in links
                        if isinstance(b, Paragraph)
                        and (
                            b.source.node_path == loc
                            or b.source.node_path.startswith(loc + "/")
                        )
                    ]
                    expected = source_events(
                        cell, resource.url, omit=cell.select_one("img, object")
                    )
                    check_content(
                        checks,
                        resource.resource_id + loc,
                        article.doi or "",
                        expected,
                        model_events(visible),
                        source_url=resource.url,
                    )
        elif key in {"table-wrap", "tgroup", "floats-group", "inline-tables"}:
            checks.check(
                "G3",
                any(
                    o.source.resource_id == resource.resource_id
                    and (
                        o.source.node_path == path
                        or o.source.node_path.startswith(path + "/")
                        or path.startswith(o.source.node_path + "/")
                    )
                    for obj in objects
                    for o in obj.origins
                )
                or any(
                    p.source.resource_id == resource.resource_id
                    and p.source.node_path == path
                    for obj in objects
                    for p in obj.parts
                ),
                "object_missing",
                location,
                "object_registry.objects",
            )
        elif key == "citation-alternatives":
            parent = path.rpartition("/")[0]
            group = [
                ref
                for ref in article.references
                if any(
                    item.source.node_path.startswith(parent + "/")
                    for item in walk_content(ref.segments)
                )
            ]
            checks.check("G4", len(group) == 1, "reference_target_mismatch", location)
        elif key == "silverchair-modal":
            assert isinstance(node, Tag)
            wrapper = node.find_parent(class_="table-wrap")
            owner = next(
                (
                    obj
                    for obj in objects
                    if obj.kind == "table"
                    and (
                        any(
                            part.source.resource_id == resource.resource_id
                            and part.source.node_path == path
                            for part in obj.parts
                        )
                        or wrapper is not None
                        and any(
                            o.role == "definition"
                            and o.source.resource_id == resource.resource_id
                            and o.source.node_path == position(wrapper)
                            for o in obj.origins
                        )
                        and any(
                            o.role == "reference" and o.source.node_path == path
                            for o in obj.origins
                        )
                    )
                ),
                None,
            )
            checks.check("G3", owner is not None, "object_binding_unresolved", location)
            if owner and wrapper and node is node.parent.find("table", recursive=False):
                # A viewer grid may duplicate the in-page grid without
                # duplicating its footnotes. Each footnote has its own origin.
                for note in node.parent.select(
                    ":scope > :is(.table-note,.table-wrap-foot)"
                ):
                    origin = position(note)
                    claims = [
                        obj.object_id
                        for obj in objects
                        for o in obj.origins
                        if o.role == "note"
                        and o.source.resource_id == resource.resource_id
                        and o.source.node_path == origin
                    ]
                    checks.check(
                        "G1",
                        claims == [owner.object_id],
                        "source_unclaimed",
                        resource.resource_id + origin,
                        owner.object_id,
                    )
                    checks.check(
                        "G4",
                        any(
                            block.source.resource_id == resource.resource_id
                            and (
                                block.source.node_path == origin
                                or block.source.node_path.startswith(origin + "/")
                            )
                            for block in owner.notes
                        ),
                        "object_binding_unresolved",
                        resource.resource_id + origin,
                        owner.object_id,
                    )
        elif key in {"extended-data", "source-data"}:
            checks.check(
                "G3",
                any(
                    o.source.node_path.startswith(path + "/")
                    and o.region == "supplementary"
                    for obj in objects
                    for o in obj.origins
                ),
                "object_binding_unresolved",
                location,
            )
        else:
            selected = [
                (s, t)
                for s, t in links
                if t.source.node_path == path
                or t.source.node_path.startswith(path + "/")
            ]
            if key == "structured-abstract":
                checks.check(
                    "G4",
                    bool(selected) and all(s.kind == "abstract" for s, t in selected),
                    "section_owner_mismatch",
                    location,
                    "article.sections",
                )
            elif key == "list-layout":
                checks.check(
                    "G4",
                    any(isinstance(item, ListBlock) for section, item in selected),
                    "block_boundary_lost",
                    location,
                    "article.sections",
                )
            elif key == "equation-layout":
                assert isinstance(node, Tag)
                actual = [(s, b) for s, b in selected if isinstance(b, Paragraph)]
                check_equations(checks, node, resource, paths, actual, objects)
            else:
                checks.check(
                    "G1",
                    bool(selected)
                    or (
                        key == "silverchair-oup"
                        and isinstance(node, Tag)
                        and node.css.match(".widget-items > p.chapter-para")
                        and set(node.attrs) == {"class"}
                        and not node.find()
                        and not node.get_text(strip=True)
                    )
                    or (
                        key == "annual-reviews"
                        and isinstance(node, Tag)
                        and annual_navigation(node)
                    )
                    or any(
                        item.source.resource_id == resource.resource_id
                        and item.source.node_path.startswith(path + "/")
                        for ref in article.references
                        for item in ref.segments
                    )
                    or any(
                        o.source.resource_id == resource.resource_id
                        and (
                            o.source.node_path == path
                            or o.source.node_path.startswith(path + "/")
                        )
                        for obj in objects
                        for o in obj.origins
                    )
                    or any(
                        part.source.resource_id == resource.resource_id
                        and (
                            part.source.node_path == path
                            or part.source.node_path.startswith(path + "/")
                        )
                        for obj in objects
                        for part in walk_content(
                            (*obj.rich_title, *obj.rich_caption, *obj.notes)
                        )
                    ),
                    "source_unclaimed",
                    location,
                )
    if not matched:
        checks.fail("G1", "source_region_missing", template.resource_id)

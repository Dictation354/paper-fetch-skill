"""Independent checks of visible reading content, locations and request decisions.

Expectations come from source checks and the requested projection of the model.
No renderer, output range or object index contributes to them.
"""

from __future__ import annotations

import json
import re
from bisect import bisect_right
from collections import Counter, defaultdict, deque
from collections.abc import Mapping, Sequence
from math import inf
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

from paper_fetch.models.objects import (
    ObjectRegistry,
    PaperObject,
)
from paper_fetch.models.render_map import RenderDecision
from paper_fetch.models.schema import (
    TRUNCATION_WARNING,
    ArticleModel,
    RenderOptions,
)
from paper_fetch.models.sections import SECTION_PRIORITY
from paper_fetch.models.segments import (
    Link,
    MathInline,
    ObjectEmbed,
    Segment,
    walk_content,
)
from paper_fetch.workflow.acceptance.delivery_fidelity import DeliveryInput

from .fidelity import Checks
from .inline_fidelity import attachment_origin
from .markdown_evidence import (
    MarkdownEvidence,
    ObservedUse,
    SectionStart,
    Span,
    additional_materials,
    check_block,
    check_header,
    check_heading,
    check_index_text,
    check_reference,
    component_items,
    inspect_body,
    material_matches,
    only_empty_links,
    quote_owner,
    viewer_representation,
)


def _unit_content(
    article: ArticleModel,
    segment: Segment,
    text: str,
    source: str,
) -> bool:
    """An omitted unit still needs evidence for the cost used to omit it."""
    if not text or only_empty_links(segment):
        return not text and only_empty_links(segment)
    probe = Checks()
    check_block(probe, segment, text, target=source, registry=article.object_registry)
    return not probe.issues


def check_decisions(
    checks: Checks,
    *,
    article: ArticleModel,
    request: RenderOptions,
    decisions: Sequence[RenderDecision],
    truncated: bool,
) -> dict[str, RenderDecision]:
    """Check the complete ledger against the request and the uncut model.

    The caller reads the original decisions when inspecting emitted files. This
    check verifies their order, individual costs, exclusion reasons and balances.
    It does not produce a second set of selected sections.
    """
    if not decisions:
        checks.fail("G6", "projection_mismatch", "request", "decisions")
        return {}
    entries = {entry.source: entry for entry in decisions}
    budget = inf if request.max_tokens == "full_text" else request.max_tokens
    stopped: set[str] = set()
    position = 0

    def verify(
        group: str,
        source: str,
        cost: int,
        equivalent: bool,
        *,
        excluded: str | None = None,
    ) -> None:
        nonlocal budget, position
        item = entries.get(source)
        valid = bool(
            item is not None
            and position < len(decisions)
            and decisions[position] is item
            and item.group == group
            and item.cost == cost
            and equivalent
        )
        if item:
            if excluded:
                valid &= not item.selected and item.reason == excluded
            elif item.selected:
                valid &= (
                    item.reason == "selected"
                    and group not in stopped
                    and (group == "header" or cost <= budget)
                )
                budget -= cost
            else:
                valid &= (
                    group != "header"
                    and item.reason == "omitted_by_budget"
                    and (cost > budget or group in stopped)
                )
                stopped.add(group)
        checks.check(
            "G6",
            valid,
            "projection_mismatch",
            source,
            "decisions",
        )
        position += 1

    def observed(source: str) -> str:
        return entries[source].text if source in entries else ""

    def tokens(size: int) -> int:
        return (size + 3) // 4

    header = observed("article")
    intro = MarkdownEvidence(header.encode())
    probe = Checks()
    check_header(probe, article, intro, target="article")
    verify(
        "header",
        "article",
        tokens(len(header)),
        not probe.issues and b"\n" not in intro.raw[intro.body_start :],
    )
    if article.metadata.abstract and not any(
        s.kind == "abstract" for s in article.sections
    ):
        abstract = observed("abstract/0")
        verify(
            "abstract",
            "abstract/0",
            tokens(len(abstract) + len("## Abstract\n\n")),
            abstract == article.metadata.abstract,
        )

    def priority(section) -> int:
        # SECTION_PRIORITY is the public order. Equal ranks keep source order.
        title = " ".join(section.heading.lower().split())
        if title in SECTION_PRIORITY:
            return SECTION_PRIORITY[title]
        return next(
            (rank for term, rank in SECTION_PRIORITY.items() if term in title), 4
        )

    for section in sorted(article.sections, key=priority):
        sid = section.section_id or ""
        excluded = (
            "omitted_by_profile"
            if section.kind == "supplementary" and request.asset_profile != "all"
            else None
        )
        heading_size = 0
        if section.rich_heading or section.heading:
            if section.rich_heading or not section.segments:
                name = sid + ("/0" if section.segments else "/heading")
                label = (
                    entries[name].heading
                    if section.segments and name in entries
                    else observed(name)
                )
                heading_size = len(label)
                if not excluded:
                    probe = Checks()
                    check_heading(
                        probe, section, label, name, registry=article.object_registry
                    )
                    checks.check(
                        "G6", not probe.issues, "projection_mismatch", name, "heading"
                    )
            else:
                heading_size = len(section.heading) + section.level + 1
            if not section.segments:
                verify(
                    sid,
                    sid + "/heading",
                    0 if excluded else tokens(heading_size),
                    True,
                    excluded=excluded,
                )
        size = 0
        previous_quote = None
        for index, segment in enumerate(section.segments):
            name = f"{sid}/{index}"
            text = observed(name)
            before = tokens(size)
            if not index:
                size += heading_size
            if text:
                owner = quote_owner(segment)
                size += len(text) + (2 if size else 0)
                if owner is not None and owner == previous_quote:
                    size += 1
                previous_quote = owner
            verify(
                sid,
                name,
                0 if excluded else tokens(size) - before,
                bool(excluded) or _unit_content(article, segment, text, name),
                excluded=excluded,
            )
    for index, material in enumerate(additional_materials(article)):
        name = f"supplementary/{index}"
        text = observed(name)
        requested = request.asset_profile == "all"
        if requested and request.max_tokens == "full_text" and name not in entries:
            checks.issue("G5", "occurrence_missing", material.object_id, "body.md")
        cost = tokens(len(text))
        if not index:
            cost += tokens(len("## Supplementary Materials"))
        verify(
            "supplementary",
            name,
            cost if requested else 0,
            not requested or material_matches(text, material, article.object_registry),
            excluded=None if requested else "omitted_by_profile",
        )
    total = len(article.references)
    mode = request.include_refs or (
        "all" if request.max_tokens == "full_text" else "top10"
    )
    limit = 0 if mode == "none" else total if mode == "all" else min(10, total)
    for index, reference in enumerate(article.references):
        name = f"references/{index}"
        text = observed(name)
        cost = tokens(len(text))
        if not index:
            cost += tokens(len(f"## References ({total} total, showing {limit})"))
        probe = Checks()
        if index < limit:
            check_reference(
                probe,
                reference,
                text,
                source=name,
                target="decisions",
                registry=article.object_registry,
            )
        verify(
            "references",
            name,
            cost if index < limit else 0,
            not probe.issues,
            excluded="omitted_by_request" if index >= limit else None,
        )
    checks.check(
        "G6",
        len(entries) == len(decisions) == position and bool(stopped) == truncated,
        "projection_mismatch",
        "request",
        "decisions",
    )
    return entries


def _check_sections(
    checks: Checks,
    starts: list[SectionStart],
    doc: MarkdownEvidence,
    index: Mapping[str, Any],
) -> None:
    """Compare the direct and ancestor intervals observed in the real byte stream."""
    sections = index["sections"]
    expected: dict[str, SectionStart] = {}
    direct: dict[str, list[Span]] = defaultdict(list)
    subtrees: dict[str, list[Span]] = defaultdict(list)
    for i, mark in enumerate(starts):
        end = starts[i + 1].start if i + 1 < len(starts) else len(doc.raw)
        owner = mark.owner
        expected.setdefault(owner, mark)
        direct[owner].append((mark.start, end))
        parent: str | None = owner
        seen = set()
        while parent:
            if parent not in expected or parent in seen:
                checks.issue("G4", "section_owner_mismatch", owner, "sections.json")
                break
            seen.add(parent)
            subtree = subtrees[parent]
            if subtree and subtree[-1][1] == mark.start:
                subtree[-1] = subtree[-1][0], end
            else:
                subtree.append((mark.start, end))
            parent = expected[parent].parent
    checks.check(
        "G5",
        index.get("schema_version") == 3
        and index.get("index_source") == "render_map"
        and index.get("total_bytes") == len(doc.raw)
        and index.get("total_lines")
        == len(doc.starts) - int(doc.raw.endswith(b"\n") or not doc.raw)
        and [row["section_id"] for row in sections] == list(expected),
        "occurrence_invalid",
        "document",
        "sections.json",
    )
    for row in sections:
        owner = row["section_id"]
        if owner not in expected:
            continue
        mark = expected[owner]
        section = mark.section
        identity = dict(
            parent_id=mark.parent,
            kind=section.kind,
            region=section.region,
            source_scope_id=section.source_scope_id or owner,
            title=section.heading,
            heading=section.heading,
            level=section.level,
            heading_level=section.level,
            continuation_of=None,
            source_selector=section.source_selector,
            source_order=section.source_order,
            source_heading_level=section.source_heading_level,
            language=section.language,
        )
        valid = all(k in row and row[k] == v for k, v in identity.items())
        checks.check("G4", valid, "section_owner_mismatch", owner, "sections.json")
        for label, prefix, spans in (
            ("content_ranges", "", direct[owner]),
            ("subtree_ranges", "subtree_", subtrees[owner]),
        ):
            ranges = [doc.range(span) for span in spans]
            valid &= row.get(label) == ranges and all(
                doc.valid(value, with_column=False) for value in row[label]
            )
            for key in ("start_byte", "end_byte", "start_line", "end_line"):
                field = prefix + key
                valid &= (
                    row.get(field) == ranges[0][key]
                    if len(ranges) == 1
                    else field not in row
                )
        checks.check("G5", valid, "occurrence_invalid", owner, "sections.json")


def _material_lines(
    checks: Checks,
    request: DeliveryInput,
    doc: MarkdownEvidence,
    *,
    destination: Path | None,
    target: str,
) -> list[ObservedUse]:
    """Bind each actual index line to the corresponding source attachment."""
    result = request.envelope.supplementary
    if result is None:
        checks.fail("G5", "artifact_semantics_mismatch", "attachments", target)
        return []
    rows = list(re.finditer(rb"[^\n]*\n|[^\n]+$", doc.raw))
    checks.check(
        "G5",
        len(rows) == len(result.assets),
        "occurrence_missing",
        "attachments",
        target,
    )
    sources = {
        oid: obj
        for registry in request.registries()
        for oid, obj in registry.objects.items()
    }
    seen = []
    for n, (asset, row) in enumerate(zip(result.assets, rows, strict=False)):
        key = asset.get("object_id") or ""
        obj = sources.get(key)
        if obj is None:
            checks.fail("G3", "object_binding_unresolved", f"attachments/{n}", target)
            continue
        rep = next(
            (
                r
                for r in obj.representations
                if r.selected and r.role in {"attachment_file", "image"}
            ),
            None,
        )
        if rep is None and not (
            obj.kind == "table"
            and (
                obj.parts or any(r.role == "viewer_entry" for r in obj.representations)
            )
        ):
            checks.issue("G3", "representation_missing", obj.object_id, target)
            continue
        seen.append(
            ObservedUse(
                row.span(),
                obj.object_id,
                "definition",
                None,
                rep.representation_id if rep else None,
                artifact="supplementary.md",
            )
        )
        name = (
            asset.get("heading")
            or asset.get("filename_hint")
            or "Supplementary Material"
        )
        url = next(
            (
                asset[k]
                for k in ("download_url", "original_url", "url", "link", "source_url")
                if asset.get(k)
            ),
            None,
        )
        text = row[0].decode().removesuffix("\n")
        links = list(_links_for_line(doc, row.span()))
        good = text.startswith("- ") and row[0].endswith(b"\n")
        if url:
            first = links[0] if links else (0, 0)
            label = doc.raw[first[0] + 1 : first[1]].decode().split("](<", 1)[0]
            good &= first[0] == row.start() + 2 and doc.links.get(first) == url
            suffix = first[1]
        else:
            label = text[2:].split(" — [local]", 1)[0]
            suffix = row.start() + len(text.split(" — [local]", 1)[0].encode())
        good &= re.sub(r"\\([\[\]])", r"\1", label) == name.replace("\n", " ")
        path = asset.get("path")
        good &= len(links) == int(bool(url)) + int(bool(path))
        if path and links:
            local = links[-1]
            actual = Path(unquote(doc.links[local]))
            good &= doc.raw[suffix : local[0]] == " — ".encode() and doc.raw[
                local[0] : local[1]
            ].startswith(b"[local](<")
            if destination:
                good &= (
                    not actual.is_absolute()
                    and (destination.parent / actual).resolve() == Path(path).resolve()
                )
            else:
                good &= actual == Path(path)
            suffix = local[1]
        good &= suffix + 1 == row.end()
        checks.check(
            "G5", bool(good), "artifact_semantics_mismatch", obj.object_id, target
        )
    return seen


def _links_for_line(doc: MarkdownEvidence, span: Span):
    start = bisect_right(doc.link_spans, (span[0], 0))
    for i in range(start, len(doc.link_spans)):
        a, b = doc.link_spans[i]
        if a >= span[1]:
            break
        yield a, b


def _source_visibility(
    article: ArticleModel | None,
    entries: Mapping[str, RenderDecision],
) -> dict[tuple[str, str | None], str]:
    """Read exclusion reasons for each source definition, excluding references."""
    reasons: dict[tuple[str, str | None], set[str]] = defaultdict(set)
    if article is None:
        return {}

    def observe(source, segment):
        code = entries[source].reason if source in entries else "extraction_failed"
        for item, _ in component_items(article, segment):
            if isinstance(item, ObjectEmbed):
                reasons[item.object_id, None].add(code)
                if article.object_registry:
                    obj = article.object_registry.objects.get(item.object_id)
                    if (
                        obj
                        and obj.parent_role in {"panel", "table_body"}
                        and obj.parent_object_id
                    ):
                        reasons[obj.parent_object_id, None].add(code)
                    if obj and item.role in {"formula", "figure", "image"}:
                        for rep in obj.representations:
                            if rep.role == "image" and rep.selected:
                                reasons[item.object_id, rep.representation_id].add(code)
                if item.part_id:
                    reasons[item.object_id, item.part_id].add(code)
            if isinstance(item, Link) and item.target_object_id:
                origin = attachment_origin(item, article.object_registry)
                if origin and origin[0] == "definition":
                    reasons[item.target_object_id, None].add(code)
                elif viewer := viewer_representation(
                    article.object_registry, item.target_object_id, item.destination
                ):
                    reasons[item.target_object_id, viewer].add(code)
            if isinstance(item, MathInline) and item.formula_object_id:
                reasons[item.formula_object_id, None].add(code)

    for section in article.sections:
        if (
            section.kind == "floating_box"
            and section.heading
            and article.object_registry
        ):
            for box in article.object_registry.objects.values():
                if box.kind == "box" and box.source_anchor == section.source_selector:
                    reasons[box.object_id, None].update(
                        d.reason
                        for d in entries.values()
                        if d.group == section.section_id
                    )
        if section.rich_heading:
            first = "0" if section.segments else "heading"
            observe(f"{section.section_id}/{first}", section.rich_heading)
        for n, segment in enumerate(section.segments):
            observe(f"{section.section_id}/{n}", segment)
    for n, obj in enumerate(additional_materials(article)):
        if choice := entries.get(f"supplementary/{n}"):
            reasons[obj.object_id, None].add(choice.reason)
    for n, ref in enumerate(article.references):
        for segment in ref.segments:
            observe(f"references/{n}", segment)
    result = {}
    for key, states in reasons.items():
        if "selected" in states:
            result[key] = "fully_rendered" if len(states) == 1 else "partially_rendered"
        else:
            result[key] = next(
                (
                    state
                    for state in (
                        "extraction_failed",
                        "omitted_by_budget",
                        "omitted_by_profile",
                        "omitted_by_request",
                    )
                    if state in states
                ),
                "extraction_failed",
            )
    return result


def _check_visible_objects(
    checks: Checks,
    request: DeliveryInput,
    entries: Mapping[str, RenderDecision],
    index: Mapping[str, Any],
    root: Path,
    observed: Sequence[ObservedUse],
) -> dict[str, PaperObject]:
    displayed_media = {
        use.representation_id
        for use in observed
        if use.role in {"cross_reference", "inline_media"} and use.representation_id
    }
    envelope = request.envelope
    result = envelope.supplementary
    attachment_ids = [a.get("object_id") for a in result.assets] if result else []
    source = {oid: r for r in request.registries() for oid in r.objects}
    expected = {oid: registry.objects[oid] for oid, registry in source.items()}
    objects = index["objects"]
    if result is not None:
        # Compare the actual Markdown definitions in file order, including
        # articles whose declared inventory was incomplete at capture time.
        delivered = [
            use.object_id for use in observed if use.artifact == "supplementary.md"
        ]
        checks.check(
            "G6",
            delivered == attachment_ids
            and result.discovery_complete
            and result.identity_verified
            and result.discovery_status != "incomplete",
            "discovery_incomplete",
            "attachments",
            "objects.json",
        )
    visibility = _source_visibility(envelope.article, entries)
    embedded: set[tuple[str, str, str]] = set()
    for obj in objects:
        oid = obj["object_id"]
        if oid not in expected:
            checks.issue(
                "G3", "object_binding_unresolved", "unexpected", "objects.json"
            )
            continue
        original = expected[oid]
        attached = oid in attachment_ids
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
                "G5",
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
                "G6",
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
        include_payload = independent and structured
        check_index_text(
            checks, source[oid], original, obj, root=root, include_notes=include_payload
        )
        parts = obj.get("parts", [])
        for part, reported in zip(original.parts, parts, strict=False):
            if independent:
                visibility[oid, part.part_id] = (
                    "fully_rendered" if include_payload else "omitted_by_request"
                )
            checks.check(
                "G5",
                reported.get("visibility")
                == visibility.get((oid, part.part_id), "extraction_failed"),
                "artifact_semantics_mismatch",
                oid,
                part.part_id,
            )
            if (oid, part.part_id) not in visibility:
                checks.issue("G3", "table_body_missing", oid, part.part_id)
        if independent:
            # The child remains in the field of its owning table. It does
            # not become an extra material or a separate index line.
            for role, content in original.content_fields():
                if not include_payload and role in {"table_cell", "table_note"}:
                    continue
                for item in walk_content(content):
                    child_id = (
                        item.object_id
                        if isinstance(item, ObjectEmbed)
                        else item.formula_object_id
                        if isinstance(item, MathInline)
                        else None
                    )
                    if not child_id:
                        continue
                    child = expected.get(child_id)
                    checks.check(
                        "G3",
                        child is not None
                        and child.parent_object_id == oid
                        and child.parent_role == role,
                        "object_binding_unresolved",
                        item.source.resource_id + item.source.node_path,
                        child_id,
                    )
                    embedded.add((oid, role, child_id))
        representations = obj["representations"]
        for rep, actual in zip(original.representations, representations, strict=False):
            rid = rep.representation_id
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
                        "G5",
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
                    "G6",
                    actual.get("visibility") == status,
                    "projection_mismatch",
                    oid,
                    rid,
                )
    return expected


def _references(doc: MarkdownEvidence, registry: ObjectRegistry) -> dict[Span, str]:
    from paper_fetch.workflow.acceptance.source_coverage import public_field

    page_url = public_field(registry.source_url, presentation=False)
    aliases: dict[str, set[str]] = defaultdict(set)
    viewers: dict[str, set[str]] = defaultdict(set)
    for key, obj in registry.objects.items():
        for alias in obj.reference_targets:
            aliases[alias.lstrip("#")].add(key)
        if obj.source_anchor.startswith("#"):
            aliases[obj.source_anchor[1:]].add(key)
        for rep in obj.representations:
            if rep.role == "viewer_entry" and (url := rep.source_locator.get("url")):
                viewers[urljoin(page_url, url)].add(key)
    page = urlsplit(page_url)
    result = {}
    for span, url in doc.links.items():
        address = urljoin(page_url, url)
        target = urlsplit(address)
        if target.fragment and target[:4] == page[:4]:
            fragment = unquote(target.fragment)
            if registry.provider == "elsevier" and fragment in doc.anchors:
                fragment = fragment.removeprefix("elsevier-")
            candidates = aliases.get(fragment)
        else:
            candidates = viewers.get(address)
        if candidates and len(candidates) == 1:
            result[span] = next(iter(candidates))
    return result


def _check_occurrences(
    checks: Checks,
    documents: Mapping[str, MarkdownEvidence],
    index: Mapping[str, Any],
    observed: list[ObservedUse],
    objects: Mapping[str, PaperObject],
    article: ArticleModel | None,
) -> None:
    positions: list[tuple[str, dict[str, Any]]] = []
    for obj in index["objects"]:
        order = [
            (row["artifact"], row["start_byte"], -row["end_byte"])
            for row in obj["occurrences"]
        ]
        checks.check(
            "G5",
            order == sorted(order),
            "occurrence_invalid",
            obj["object_id"],
            "objects.json",
        )
        positions.extend((obj["object_id"], occ) for occ in obj["occurrences"])
    positions.sort(
        key=lambda pair: (
            pair[1]["artifact"],
            pair[1]["start_byte"],
            -pair[1]["end_byte"],
        )
    )
    observed.sort(key=lambda use: (use.artifact, use.span[0], -use.span[1]))
    actual = [
        (o["artifact"], oid, o["role"], o.get("representation_id"), o.get("part_id"))
        for oid, o in positions
    ]
    keys = [use.key() for use in observed]
    missing = Counter(keys) - Counter(actual)
    checks.check(
        "G5",
        keys == actual,
        "occurrence_missing" if missing else "occurrence_invalid",
        "definitions",
        "objects.json",
    )
    for artifact, oid, role, *_ in missing:
        if role == "table_body":
            checks.issue("G3", "table_body_missing", oid, artifact)
    pending: dict[tuple, deque[ObservedUse]] = defaultdict(deque)
    definitions: dict[str, str | None] = {}
    for use in observed:
        pending[use.key()].append(use)
        if use.artifact == "body.md" and use.role != "cross_reference":
            definitions.setdefault(use.object_id, use.section_id)
    for obj in index["objects"]:
        key = obj["object_id"]
        if key in definitions:
            checks.check(
                "G5",
                obj.get("section_id") == definitions[key],
                "occurrence_invalid",
                key,
                "objects.json",
            )
    nested: list[ObservedUse] = []
    references = {}
    tables = []
    images = []
    for key, (oid, item) in zip(actual, positions, strict=True):
        name = item["artifact"]
        doc = documents.get(name)
        if doc is None or not doc.valid(item, with_column=name == "body.md"):
            checks.issue("G5", "occurrence_invalid", oid, name)
            continue
        lo, hi = span = item["start_byte"], item["end_byte"]
        if name == "body.md":
            if item["role"] == "table_body":
                tables.append(span)
            elif item["role"] == "inline_media":
                images.append(span)
            elif item["role"] == "cross_reference":
                references[span] = oid
        if not pending[key]:
            continue
        expected = pending[key].popleft()
        # Offsets used here came from scanning the visible file. No reported
        # interval is used to discover the expected owner or component.
        valid = span == expected.span and item.get("section_id") == expected.section_id
        if name == "body.md":
            valid &= not doc.inside_code(lo)
            while nested and nested[-1].span[1] <= lo:
                nested.pop()
            if nested:
                parent = nested[-1]
                original = objects.get(oid)
                valid &= (
                    hi <= parent.span[1]
                    and (
                        span != parent.span
                        or (
                            expected.entire_caption
                            and parent.role == "description"
                            and original is not None
                            and original.parent_object_id == parent.object_id
                            and expected.container_id == parent.object_id
                        )
                    )
                    and parent.role
                    in {"table_body", "caption", "definition", "description", "note"}
                    and (
                        parent.object_id == oid
                        or expected.role == "cross_reference"
                        or (
                            original is not None
                            and parent.object_id == expected.container_id
                            and original.parent_object_id in {None, parent.object_id}
                        )
                    )
                )
            nested.append(expected)
            checks.check(
                "G4",
                item.get("section_id") == expected.section_id,
                "section_owner_mismatch",
                oid,
                name,
            )
        checks.check("G5", valid, "occurrence_invalid", oid, name)
    if "body.md" in documents:
        body = documents["body.md"]
        checks.check(
            "G5", tables == body.tables, "occurrence_invalid", "table_body", "body.md"
        )
        checks.check(
            "G5",
            images == body.image_spans,
            "occurrence_invalid",
            "inline_media",
            "body.md",
        )
        if article and article.object_registry:
            targets = _references(body, article.object_registry)
            # A downloaded attachment no longer has an in-page fragment. Its
            # visible destination was checked against the original control above.
            for use in observed:
                if (
                    use.artifact == "body.md"
                    and use.role == "cross_reference"
                    and (obj := objects.get(use.object_id))
                    and obj.kind in {"attachment", "source_data"}
                ):
                    targets.setdefault(use.span, use.object_id)
            bound = references == targets
            checks.check(
                "G4", bound, "reference_target_mismatch", "cross_reference", "body.md"
            )
            checks.check(
                "G5", bound, "occurrence_invalid", "cross_reference", "body.md"
            )


def check_export(
    checks: Checks,
    *,
    request: DeliveryInput,
    payload: bytes,
    output_format: str,
    target: str,
    target_path: Path | None = None,
) -> None:
    """Read each destination independently. Reading-file offsets do not apply."""
    envelope = request.envelope
    try:
        if output_format != "markdown":
            content = json.loads(payload)
            if output_format == "json" and envelope.target == "paper":
                return
            text = content["markdown"]
            if text is None and envelope.markdown is None:
                return
            payload = text.encode()
        doc = MarkdownEvidence(payload)
        if envelope.target == "supplementary":
            _material_lines(
                checks, request, doc, destination=target_path, target=target
            )
        elif envelope.article is not None:
            inspect_body(
                checks,
                envelope.article,
                {d.source: d for d in request.decisions()},
                doc,
                target=target,
                target_path=target_path,
            )
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        checks.fail("G5", "artifact_semantics_mismatch", target=target)


def check_delivery(
    checks: Checks,
    *,
    request: DeliveryInput,
    artifacts: Mapping[str, bytes],
    root: Path,
    destination: Path,
) -> None:
    """Compare the final files with independently observed content and positions."""
    envelope = request.envelope
    try:
        documents: dict[str, MarkdownEvidence] = {}
        entries: dict[str, RenderDecision] = {}
        uses: list[ObservedUse] = []
        article = envelope.article
        if envelope.target == "paper":
            if article is None:
                raise ValueError("Missing article")
            entries = check_decisions(
                checks,
                article=article,
                request=request.render,
                decisions=request.decisions(),
                truncated=TRUNCATION_WARNING in envelope.quality.warnings,
            )
            body = documents["body.md"] = MarkdownEvidence(artifacts["body.md"])
            sections, uses = inspect_body(
                checks,
                article,
                entries,
                body,
                target="body.md",
                target_path=destination / "body.md",
            )
            _check_sections(
                checks, sections, body, json.loads(artifacts["sections.json"])
            )
        if envelope.supplementary is not None:
            doc = documents["supplementary.md"] = MarkdownEvidence(
                artifacts["supplementary.md"]
            )
            uses.extend(
                _material_lines(
                    checks,
                    request,
                    doc,
                    destination=destination / "supplementary.md",
                    target="supplementary.md",
                )
            )
        index = json.loads(artifacts["objects.json"])
        objects = _check_visible_objects(checks, request, entries, index, root, uses)
        _check_occurrences(
            checks,
            documents,
            index,
            uses,
            objects,
            article,
        )
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        checks.fail("G5", "artifact_semantics_mismatch", target="reading_artifacts")

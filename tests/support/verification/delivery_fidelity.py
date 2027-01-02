"""Independent checks of frozen reading files, media and request evidence.

Expectations come from source checks and the requested projection of the model.
No renderer, output range or object index contributes to them.
"""

from __future__ import annotations

import json
import re
from bisect import bisect_right
from collections import Counter, defaultdict, deque
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, fields, is_dataclass, replace
from hashlib import sha256
from math import inf
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

from paper_fetch.archive_paths import stored_path
from paper_fetch.http.cache import redact_url_for_cache
from paper_fetch.models.objects import (
    OBJECTS_SCHEMA_VERSION,
    ObjectRegistry,
    PaperObject,
    Representation,
)
from paper_fetch.models.render_map import RenderDecision
from paper_fetch.models.schema import (
    TRUNCATION_WARNING,
    ArticleModel,
    AssetDiagnostic,
    FetchEnvelope,
    Reference,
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
from paper_fetch.quality.media import local_material, verified_media
from paper_fetch.source_snapshot import public_data, public_diagnostics
from paper_fetch.workflow.acceptance.delivery_fidelity import DeliveryInput

from .fidelity import Checks, Fidelity, Scope, SnapshotStatus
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


@dataclass(frozen=True, slots=True)
class EvidenceBinding:
    article_id: str
    source_digest: str
    provider: str
    route: str
    rules: tuple[tuple[str, str, str], ...]
    revision: int
    request_digest: str
    artifact_digest: str
    report_digest: str
    scope: Scope = "fulltext"


def eligible_fidelity(report: Fidelity | None, *, scope: Scope) -> bool:
    """Eligibility for automatic reuse. Explicit queries can report degradation."""
    if report is None or "G1" not in report.gates or report.gates["G1"].scope != scope:
        return False
    if scope == "not_applicable":
        return report.status == "not_applicable"
    return report.status == "passed" and report.coverage_level == (
        "deep" if scope == "fulltext" else "global_only"
    )


def check_history(
    checks: Checks, *, expected: EvidenceBinding, actual: EvidenceBinding | None
) -> None:
    """Read-back can verify a report's binding, never reconstruct source facts."""
    if actual is not None:
        checks.check(
            "G5",
            actual.artifact_digest == expected.artifact_digest,
            "artifact_semantics_mismatch",
            "frozen",
            "manifest.json",
        )
    checks.check(
        "G6",
        actual == expected
        and (expected.scope != "fulltext" or bool(expected.rules))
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
    fixed = ("G1", "G2", "G3", "G4")
    checks.check(
        "G6",
        old.deep_scope == current.deep_scope
        and old.snapshot_status == current.snapshot_status
        and all(old.gates[k] == current.gates[k] for k in fixed),
        "fidelity_evidence_incompatible",
        "retained",
        "source",
    )
    for name, mutable in (
        ("G5", "media_evidence_missing"),
        ("G6", "supplementary_not_archived"),
    ):
        before, after = old.gates[name], current.gates[name]
        checks.check(
            "G6",
            before.scope == after.scope
            and (set(before.issue_codes) - {mutable}) <= set(after.issue_codes)
            and (before.status != "failed_to_run" or after.status == before.status),
            "fidelity_evidence_incompatible",
            "retained",
            name,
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
        "G5", valid, "media_evidence_missing", obj.object_id, rep.representation_id
    )
    if supplementary:
        checks.check(
            "G6",
            valid,
            "supplementary_not_archived",
            obj.object_id,
            rep.representation_id,
        )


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
    checks.check("G5", same, "artifact_semantics_mismatch", oid, "supplementary")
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
    checks.check("G5", valid, "media_evidence_missing", oid, "supplementary")
    checks.check("G6", valid and same, "projection_mismatch", oid, "supplementary")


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
            checks.issue("G3", "object_binding_unresolved", "object_registry", target)
            checks.issue("G5", "artifact_semantics_mismatch", "object_registry", target)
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
        checks.check("G3", bound, "object_binding_unresolved", oid, target)
        checks.check("G5", bound, "artifact_semantics_mismatch", oid, target)
        selected = [
            rep
            for rep in obj.representations
            if rep.selected and rep.role in {"image", "attachment_file"}
        ]
        if not selected:
            checks.check("G5", not asset.path, "media_evidence_missing", oid, target)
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
            "G5", same, "media_evidence_missing", rep.representation_id, target
        )
    for oid, obj in registry.objects.items():
        if any(r.binary_required or r.media_id for r in obj.representations):
            checks.check(
                "G3", oid in seen, "object_binding_unresolved", oid, "article.assets"
            )
            checks.check(
                "G5", oid in seen, "media_evidence_missing", oid, "article.assets"
            )


def _check_inventory(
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
    materials_by_id = {a.get("object_id"): a for a in result.assets} if result else {}
    registries = request.registries()
    if envelope.article:
        _check_article_assets(checks, envelope.article)
    if not registries:
        checks.fail("G3", "object_binding_unresolved", "registry", "objects.json")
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
        "G6",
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
            "G5", identity, "artifact_semantics_mismatch", "source", "objects.json"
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
            "G6", identity, "fidelity_evidence_incompatible", "source", "objects.json"
        )
    source = {oid: r for r in registries for oid in r.objects}
    expected = {oid: registry.objects[oid] for oid, registry in source.items()}
    objects = index["objects"]
    ids = [obj["object_id"] for obj in objects]
    metadata = envelope.article.metadata if envelope.article else envelope.metadata
    checks.check(
        "G3", ids == list(expected), "object_missing", "registry", "objects.json"
    )
    checks.check(
        "G5",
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
        if envelope.target == "paper":
            checks.check(
                "G4",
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
        checks.check("G5", same, "artifact_semantics_mismatch", oid, "objects.json")
        origin = original.origins[0].source if original.origins else None
        checks.check(
            "G3",
            same,
            "object_binding_unresolved",
            origin.resource_id + origin.node_path if origin else oid,
            oid,
        )
        ancestors = {oid}
        owner = original.parent_object_id
        while owner:
            if owner in ancestors or owner not in expected:
                checks.issue("G5", "object_binding_unresolved", oid, "objects.json")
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
                    "G5",
                    obj["supplementary"].get("status") == "failed",
                    "artifact_semantics_mismatch",
                    oid,
                    "supplementary",
                )
        include_payload = independent and structured
        check_index_text(
            checks, source[oid], original, obj, root=root, include_notes=include_payload
        )
        if include_payload:
            checks.check(
                "G6",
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
        checks.check("G3", matched, "table_part_missing", oid, "objects.json")
        checks.check("G5", matched, "artifact_semantics_mismatch", oid, "parts")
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
                    "G5", valid, "artifact_semantics_mismatch", oid, part.part_id
                )
                checks.check(
                    "G6", valid, "supplementary_not_archived", oid, part.part_id
                )
            else:
                checks.check(
                    "G6",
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
                "G4",
                all(
                    reported.get(k) == facts[k]
                    for k in ("status", "reasons", "rows", "columns")
                ),
                "table_column_mapping_unresolved",
                oid,
                part.part_id,
            )
            checks.check(
                "G5",
                all(reported.get(k) == v for k, v in facts.items()),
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
                if not delivered_payload and role in {"table_cell", "table_note"}:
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
        matching = [r["representation_id"] for r in representations] == [
            r.representation_id for r in original.representations
        ]
        checks.check("G3", matching, "representation_missing", oid, "objects.json")
        checks.check(
            "G5", matching, "artifact_semantics_mismatch", oid, "representations"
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
            checks.check("G3", valid, "representation_missing", oid, rid)
            checks.check("G5", valid, "artifact_semantics_mismatch", oid, rid)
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
            if mid := actual.get("media_id"):
                used.add(mid)
            if rep.role in {"attachment_file", "image"}:
                required = required_media(original) and rep.selected
                checks.check(
                    "G6",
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
                checks.issue("G5", "media_evidence_missing", oid, rep.representation_id)
                if material_file(original):
                    checks.issue(
                        "G6", "supplementary_not_archived", oid, rep.representation_id
                    )
    checks.check(
        "G5",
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
            "G1", matching, "source_entry_missing", "attachments", "objects.json"
        )
        checks.check(
            "G6",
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
        checks.check("G5", same, "artifact_semantics_mismatch", key, target)
        if key == "metadata":
            checks.check("G2", same, "metadata_mismatch", key, target)
    if isinstance(original, ArticleModel):
        checks.check(
            "G5",
            _wire_registry(original.object_registry, payload["object_registry"], root),
            "artifact_semantics_mismatch",
            "object_registry",
            target,
        )
        checks.check(
            "G5",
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
            "G5",
            key in quality and _wire_value(expected[key], quality[key]),
            "artifact_semantics_mismatch",
            "quality." + key,
            target,
        )
    checks.check(
        "G5",
        _wire_value(public_diagnostics(expected["warnings"]), quality.get("warnings")),
        "artifact_semantics_mismatch",
        "quality.warnings",
        target,
    )
    checks.check(
        "G5",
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
        "G5",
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
                        "G5",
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
                        "G5",
                        field in actual
                        and _wire_assets(expected, actual[field], archive_root),
                        "artifact_semantics_mismatch",
                        "supplementary." + field,
                        target,
                    )
                checks.check(
                    "G5",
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
        doc = MarkdownEvidence(text.encode())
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
    snapshot_status: SnapshotStatus = "not_requested",
) -> None:
    """Inspect the actual private staging bytes before any publication."""
    envelope = request.envelope
    checks.check(
        "G6",
        request.snapshot_requested == (snapshot_status != "not_requested"),
        "projection_mismatch",
        "request",
        "snapshot",
    )
    if request.snapshot_requested:
        checks.check(
            "G6",
            snapshot_status == "replayable",
            "requested_snapshot_unavailable",
            "request",
            "snapshot",
        )
    checks.check(
        "G6",
        ("supplementary.md" in artifacts) == (envelope.supplementary is not None)
        and ("body.md" in artifacts) == (envelope.target == "paper"),
        "projection_mismatch",
        "target",
        "reading_artifacts",
    )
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
        objects = _check_inventory(checks, request, entries, index, root, uses)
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

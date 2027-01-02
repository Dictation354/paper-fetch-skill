"""Versioned CLI receipts and durable, per-input reading artifacts."""

from __future__ import annotations

import json
import re
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import UUID

from ..acquisition import is_pdf_article
from ..archive_paths import map_file_fields
from ..artifacts import ArtifactStore
from ..manifest import (
    ManifestError,
    ManifestOutputArtifact,
    ManifestOutputArtifactSpec,
    ManifestRecord,
    ManifestRequest,
    public_diagnostics,
)
from ..models.markdown import markdown_lines
from ..models.render_map import RenderComponent, RenderMap
from ..models.schema import FetchEnvelope, Section
from ..models.tokens import TRUNCATION_WARNING
from ..targeted_assets import context_from_envelope
from ..workflow.acceptance import FetchAcceptanceReport, IdentityAcceptanceStatus
from ..workflow.acceptance.fidelity import Checks
from ..workflow.rendering import rewrite_markdown_asset_links

CLI_RECEIPT_SCHEMA_VERSION = 3
_ATX_HEADING = re.compile(r" {0,3}(#{1,6})(?:[ \t]+(.*)|$)")
_CLOSING_HASHES = re.compile(r"(?:^|[ \t]+)#+[ \t]*$")
_SETEXT_UNDERLINE = re.compile(r" {0,3}(=+|-+)[ \t]*")
_NON_PARAGRAPH = re.compile(r" {0,3}(?:[>#<]|(?:[-+*]|[0-9]{1,9}[.)])(?:[ \t]|$))")


def run_receipt_directory(output_dir: Path, run_id: UUID) -> Path:
    return output_dir / ".paper-fetch-results" / str(run_id)


def _scanned_sections(markdown: str) -> list[tuple[int, Section]]:
    lines = markdown.removesuffix("\n").split("\n") if markdown else []
    body_start = 0
    if lines and lines[0].rstrip() == "---":
        body_start = next(
            (
                index + 1
                for index, line in enumerate(lines[1:], 1)
                if line.rstrip() in {"---", "..."}
            ),
            0,
        )
    sections = []
    starts = [0, *(m.end() for m in re.finditer("\n", markdown))]
    paragraph: list[str] = []
    for line_number, line in markdown_lines(lines[body_start:], offset=body_start):
        if line is None:
            paragraph.clear()
            continue
        heading = _ATX_HEADING.fullmatch(line)
        underline = _SETEXT_UNDERLINE.fullmatch(line)
        start_line = line_number
        if heading:
            level = len(heading[1])
            title = _CLOSING_HASHES.sub("", heading[2] or "").strip()
        elif underline and paragraph:
            start_line -= len(paragraph)
            level = 1 if underline[1].startswith("=") else 2
            title = " ".join(paragraph)
        else:
            if (
                line.strip()
                and not line.startswith(("    ", "\t"))
                and not _NON_PARAGRAPH.match(line)
            ):
                paragraph.append(line.strip())
            else:
                paragraph.clear()
            continue
        paragraph.clear()
        sections.append((starts[start_line - 1], Section(title, level, "body", "")))
    from ..models.sections import bind_section_scopes

    for _, section in sections:
        section.source_scope_id = "markdown"
        section.source_heading_level = section.level
    bind_section_scopes([s for _, s in sections])
    return sections


def section_index(
    markdown: str, blocks: list[tuple[int, Section]] | None = None
) -> dict[str, Any]:
    """Settle direct and subtree ranges only after all body replacements."""
    from ..models.sections import source_region

    index_source = "markdown_scan" if blocks is None else "render_map"
    if blocks is None:
        blocks = _scanned_sections(markdown)
    rows: dict[str, dict[str, Any]] = {}
    total_bytes = 0
    next_line = 1
    previous = 0
    for i, (start, section) in enumerate(blocks):
        end = (
            min(blocks[i + 1][0], len(markdown))
            if i + 1 < len(blocks)
            else len(markdown)
        )
        if start >= end:
            continue
        prefix = markdown[previous:start]
        total_bytes += len(prefix.encode())
        next_line += prefix.count("\n")
        fragment = markdown[start:end]
        start_byte = total_bytes
        start_line = next_line
        total_bytes += len(fragment.encode())
        next_line += fragment.count("\n")
        previous = end
        direct = dict(
            start_byte=start_byte,
            end_byte=total_bytes,
            start_line=start_line,
            end_line=next_line - int(fragment.endswith("\n")),
        )
        owner = section.continuation_of
        if owner not in rows:
            owner = section.section_id or f"block-{i}"
            if owner in rows:
                raise ValueError("Duplicate rendered section ID")
            parent = section.parent_id if section.parent_id in rows else None
            rows[owner] = {
                "section_id": owner,
                "parent_id": parent,
                "kind": section.kind,
                "source_selector": section.source_selector,
                "title": section.heading,
                "level": section.level,
                "source_scope_id": section.source_scope_id or owner,
                "region": section.region or source_region(section.kind),
                "source_order": section.source_order,
                "source_heading_level": section.source_heading_level,
                "heading_level": section.level,
                "heading": section.heading,
                "language": section.language,
                "continuation_of": section.continuation_of,
                "subtree_ranges": [],
                "content_ranges": [],
            }
        row = rows[owner]
        row["content_ranges"].append(direct)
        while True:
            ranges = row["subtree_ranges"]
            if ranges and ranges[-1]["end_byte"] == start_byte:
                ranges[-1].update(end_byte=total_bytes, end_line=direct["end_line"])
            else:
                ranges.append(direct.copy())
            if row["parent_id"] is None:
                break
            row = rows[row["parent_id"]]
    for row in rows.values():
        if len(row["content_ranges"]) == 1:
            row.update(row["content_ranges"][0])
        if len(row["subtree_ranges"]) == 1:
            row.update(
                {
                    f"subtree_{key}": value
                    for key, value in row["subtree_ranges"][0].items()
                }
            )
    return {
        "schema_version": 3,
        "index_source": index_source,
        "total_lines": markdown.count("\n")
        + int(bool(markdown) and not markdown.endswith("\n")),
        "total_bytes": total_bytes + len(markdown[previous:].encode()),
        "sections": list(rows.values()),
    }


def _supplementary_click_diagnostics(envelope: FetchEnvelope) -> list[dict[str, Any]]:
    if envelope.supplementary is not None:
        assets = envelope.supplementary.assets
        failures = envelope.supplementary.asset_failures
    elif envelope.article is not None:
        assets = [
            asdict(asset)
            for asset in envelope.article.assets
            if asset.kind == "supplementary"
        ]
        failures = envelope.quality.asset_failures
    else:
        return []

    clicks = [
        {
            "heading": asset.get("heading"),
            "path": asset.get("path"),
            "asset_timing": asset.get("asset_timing"),
            **attempt,
        }
        for asset in assets
        for attempt in asset.get("recovery_attempts") or ()
        if isinstance(attempt, Mapping)
        and attempt.get("stage") in {"direct_url", "page_click"}
    ]
    for failure in failures:
        attempts = [
            item
            for item in failure.get("recovery_attempts") or ()
            if isinstance(item, Mapping)
            and item.get("stage") in {"direct_url", "page_click"}
        ]
        if attempts:
            clicks.extend(
                {"heading": failure.get("heading"), **attempt} for attempt in attempts
            )
            continue
        route = failure.get("asset_route") or failure
        if not isinstance(route, Mapping) or route.get("mode") != "page_click":
            continue
        clicks.append(
            {
                "heading": failure.get("heading"),
                "reason": failure.get("reason"),
                "asset_timing": failure.get("asset_timing"),
                **{
                    key: value
                    for key, value in route.items()
                    if key
                    in {
                        "mode",
                        "click_page_url",
                        "original_href",
                        "click_target_url",
                        "source_page_reused",
                        "article_page_reused",
                        "click_timings_seconds",
                        "remaining_click_budget_ms",
                        "remaining_browser_budget_ms",
                        "click_timed_out",
                    }
                },
            }
        )
    return clicks


def _pdf_occurrences(markdown: str, cursors: RenderMap):
    result: dict[int, list[dict[str, Any]]] = defaultdict(list)
    starts = [0, *(m.end() for m in re.finditer("\n", markdown))]
    blocks = [start for start, _ in cursors.sections]
    for start, end, index, role in sorted(cursors.occurrences):
        if start >= end or end > len(markdown):
            continue
        line = bisect_right(starts, start)
        owner = bisect_right(blocks, start) - 1
        section = cursors.sections[owner][1] if owner >= 0 else None
        result[index].append(
            dict(
                artifact="body.md",
                role=role,
                section_id=(section.continuation_of or section.section_id)
                if section
                else None,
                start_line=line,
                end_line=bisect_right(starts, end - 1),
                column=start - starts[line - 1] + 1,
                start_byte=len(markdown[:start].encode()),
                end_byte=len(markdown[:end].encode()),
            )
        )
    return result


def component_positions(
    markdown: str, components: Sequence[RenderComponent], checks: Checks
) -> dict[str, list[dict[str, Any]]]:
    """Convert final character positions once, including nested components."""
    valid = []
    for item in components:
        if not (
            type(item.start) is int
            and type(item.end) is int
            and 0 <= item.start < item.end <= len(markdown)
            and item.section_id
            and item.object_id
        ):
            checks.issue("delivery", "occurrence_invalid", item.object_id, "body.md")
            continue
        valid.append(item)
    offsets = {}
    previous = total = 0
    for cursor in sorted({i for c in valid for i in (c.start, c.end)}):
        total += len(markdown[previous:cursor].encode())
        offsets[cursor] = total
        previous = cursor
    starts = [0, *(m.end() for m in re.finditer("\n", markdown))]
    result: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in sorted(valid, key=lambda c: (c.start, -c.end)):
        line = bisect_right(starts, item.start)
        result[item.object_id].append(
            dict(
                artifact="body.md",
                role=item.role,
                section_id=item.section_id,
                representation_id=item.representation_id,
                part_id=item.part_id,
                start_line=line,
                end_line=bisect_right(starts, item.end - 1),
                column=item.start - starts[line - 1] + 1,
                start_byte=offsets[item.start],
                end_byte=offsets[item.end],
            )
        )
    return result


def _material_positions(
    index: dict[str, Any],
    text: str,
    spans: Sequence[tuple[int, int, int]],
    checks: Checks,
) -> None:
    """Resolve render-time attachment ordinals to their unique source representation."""
    rows = {
        obj["supplementary"]["source_order"]: obj
        for obj in index["objects"]
        if obj.get("supplementary")
    }
    previous = offset = 0
    for n, start, end in spans:
        obj = rows.pop(n, None)
        rep = (
            next(
                (
                    r
                    for r in obj["representations"]
                    if r["role"] in {"attachment_file", "image"} and r["selected"]
                ),
                None,
            )
            if obj
            else None
        )
        if (
            not obj
            or (not rep and obj["kind"] != "table")
            or not (previous == start < end <= len(text))
        ):
            checks.issue(
                "delivery", "occurrence_invalid", f"attachments/{n}", "supplementary.md"
            )
            continue
        limit = offset + len(text[start:end].encode())
        obj["occurrences"].append(
            dict(
                artifact="supplementary.md",
                role="definition",
                representation_id=rep["representation_id"] if rep else None,
                start_line=n + 1,
                end_line=n + 1,
                start_byte=offset,
                end_byte=limit,
            )
        )
        previous = end
        offset = limit
    if rows or previous != len(text):
        checks.issue(
            "delivery", "occurrence_missing", "attachments", "supplementary.md"
        )


def save_reading_artifacts(
    directory: Path,
    *,
    envelope: Any = None,
    error: Any = None,
    artifact_mode: str = "none",
    asset_profile: str | None = None,
    output_dir: Path | None = None,
    destination: Path | None = None,
    checks: Checks | None = None,
) -> list[ManifestOutputArtifactSpec]:
    store = ArtifactStore.from_download_dir(directory)
    directory.mkdir(parents=True, exist_ok=True)
    artifacts: list[ManifestOutputArtifactSpec] = []
    eletters_error = None
    destination = destination or directory
    body = directory / "body.md"
    checks = checks if checks is not None else Checks()
    markdown = None
    material_spans: list[tuple[int, int, int]] = []
    material_text = ""
    state = context_from_envelope(envelope) if envelope is not None else None
    if (
        state is not None
        and envelope.target == "paper"
        and envelope.markdown is not None
    ):
        pdf = is_pdf_article(envelope.article or envelope)
        original = getattr(envelope, "_render_map", None)
        cursors = RenderMap(
            sections=list(original.sections) if original else [],
            components=[replace(c) for c in original.components] if original else [],
        )
        markdown = rewrite_markdown_asset_links(
            envelope.markdown,
            envelope,
            target_path=destination / "body.md",
            cursors=cursors,
            indexed_assets=state.assets,
            archive_root=output_dir,
        )
        store.write_text_file(body, markdown)
        section_data = section_index(
            markdown, None if pdf or original is None else cursors.sections
        )
        section_bytes = json.dumps(section_data, ensure_ascii=False, indent=2).encode()
        checks.reading_digests["sections.json"] = sha256(section_bytes).digest()
        sections = store.write_bytes_file(directory / "sections.json", section_bytes)
        artifacts.extend(
            (
                ManifestOutputArtifactSpec(
                    path=str(body.resolve()), kind="reading_markdown"
                ),
                ManifestOutputArtifactSpec(
                    path=str(sections.resolve()), kind="section_index"
                ),
            )
        )
    if state is not None:
        if envelope.target == "paper" and envelope.source == "science":
            extraction = envelope.diagnostics.get("extraction") or {}
            if letters := extraction.get("eletters_markdown"):
                try:
                    path = store.write_text_file(directory / "eletters.md", letters)
                except OSError as exc:
                    eletters_error = str(exc)
                else:
                    artifacts.append(
                        ManifestOutputArtifactSpec(
                            path=str(path.resolve()), kind="eletters"
                        )
                    )
        if envelope.supplementary is not None:
            from ..workflow.supplementary import render_supplementary_index

            material_text = render_supplementary_index(
                envelope.supplementary,
                target_path=destination / "supplementary.md",
                archive_root=output_dir,
                spans=material_spans,
            )
            materials = store.write_text_file(
                directory / "supplementary.md", material_text
            )
            artifacts.append(
                ManifestOutputArtifactSpec(
                    path=str(materials.resolve()),
                    kind="supplementary_index",
                )
            )
    from .supplementary_reuse import supplementary_file_details, supplementary_inventory

    files = (
        supplementary_file_details(envelope, output_dir or directory)
        if envelope is not None
        else []
    )
    if state is not None:
        from ..models.objects import registry

        root = output_dir or directory
        inventory = supplementary_inventory(envelope, files)
        positions: dict[Any, list[dict[str, Any]]] = {}
        if markdown:
            positions = (
                _pdf_occurrences(markdown, cursors)
                if pdf
                else component_positions(markdown, cursors.components, checks)
            )
        data = registry(envelope, state, root, inventory, positions, asset_profile)
        if envelope.supplementary is not None:
            _material_positions(data, material_text, material_spans, checks)
        checks.displayed_fields = {
            o["object_id"]: {
                k: list(o[k]) if k == "notes" else o[k]
                for k in ("title", "caption", "notes")
                if k in o
            }
            for o in data["objects"]
        }
        checks.positions = {
            o["object_id"]: [dict(position) for position in o["occurrences"]]
            for o in data["objects"]
        }
        for name, text in (("body.md", markdown), ("supplementary.md", material_text)):
            if text is not None and (
                name == "body.md" or envelope.supplementary is not None
            ):
                checks.reading_digests[name] = sha256(text.encode()).digest()
        index = store.write_json_file(directory / "objects.json", data)
        artifacts.append(
            ManifestOutputArtifactSpec(path=str(index.resolve()), kind="object_index")
        )
    supplementary_clicks = (
        _supplementary_click_diagnostics(envelope) if envelope is not None else []
    )
    material_failures = (
        [
            *envelope.supplementary.discovery_failures,
            *envelope.supplementary.asset_failures,
        ]
        if envelope is not None and envelope.supplementary is not None
        else []
    )
    diagnostics = store.write_json_file(
        directory / "diagnostics.json",
        map_file_fields(
            public_diagnostics(
                {
                    **(
                        {"body_path": str((destination / "body.md").resolve())}
                        if markdown
                        else {}
                    ),
                    **({"error": error} if error is not None else {}),
                    "diagnostics": {
                        **{
                            k: v
                            for k, v in envelope.diagnostics.items()
                            if k != "object_index"
                        },
                        **(
                            {"eletters_error": eletters_error} if eletters_error else {}
                        ),
                        **({"supplementary_files": files} if files else {}),
                        **(
                            {"supplementary_failures": material_failures}
                            if material_failures
                            else {}
                        ),
                        **(
                            {
                                "supplementary_discovery_ms": envelope.supplementary.discovery_ms
                            }
                            if envelope.supplementary is not None
                            and envelope.supplementary.discovery_ms is not None
                            else {}
                        ),
                        **(
                            {
                                "supplementary_transfers": envelope.supplementary.transfers
                            }
                            if envelope.supplementary is not None
                            and envelope.supplementary.transfers
                            else {}
                        ),
                        **(
                            {"supplementary_clicks": supplementary_clicks}
                            if supplementary_clicks
                            else {}
                        ),
                    },
                    "trace": [asdict(event) for event in envelope.trace],
                    "warnings": envelope.quality.warnings,
                }
                if envelope is not None
                else error or {},
                compact_body_metrics=bool(
                    markdown
                    and envelope.quality.has_fulltext
                    and artifact_mode != "all"
                    and TRUNCATION_WARNING not in envelope.quality.warnings
                    and TRUNCATION_WARNING not in markdown
                ),
            ),
            root=output_dir or directory,
        ),
    )
    artifacts.append(
        ManifestOutputArtifactSpec(path=str(diagnostics.resolve()), kind="diagnostic")
    )
    return artifacts


def reading_body_artifact(record: ManifestRecord) -> ManifestOutputArtifact | None:
    return next(
        (
            artifact
            for artifact in record.output_artifacts
            if artifact.kind == "reading_markdown"
        ),
        None,
    )


def section_index_artifact(record: ManifestRecord) -> ManifestOutputArtifact | None:
    return next(
        (
            artifact
            for artifact in record.output_artifacts
            if artifact.kind == "section_index"
        ),
        None,
    )


def _receipt_error(error: ManifestError | None) -> dict[str, Any] | None:
    if error is None:
        return None
    payload = error.model_dump(mode="json")
    return public_diagnostics(
        {
            name: payload.get(name)
            for name in (
                "status",
                "code",
                "reason",
                "provider",
                "route",
                "stage",
                "http_status",
                "error_category",
                "retryable",
            )
            if name not in {"code", "error_category"} or payload.get(name) is not None
        }
    )


_FAILURE_FIELDS = {
    "stage",
    "provider",
    "route",
    "code",
    "http_status",
    "error_category",
    "retryable",
    "retry_after_seconds",
}


def _failure_details(record: ManifestRecord) -> list[dict[str, Any]]:
    if record.acceptance.target != "paper" or (
        record.acceptance.content.has_fulltext
        and not is_pdf_article(record.acceptance.provenance)
    ):
        return []
    details: list[dict[str, Any]] = []
    for event in record.trace:
        if record.acceptance.content.has_fulltext and "html" not in (
            event.route or event.component
        ):
            continue
        if event.outcome not in {
            "fail",
            "error",
            "not_usable",
            "unavailable",
            "not_configured",
            "rate_limited",
            "abstract_only",
        }:
            continue
        item = event.model_dump(include=_FAILURE_FIELDS, exclude_none=True)
        if event.code == "browser_context_create_failed" and (
            event.error_category or ""
        ).startswith("sig"):
            item["exit_signal"] = str(event.error_category).upper()
        if event.outcome in {"not_configured", "rate_limited", "abstract_only"}:
            item.setdefault("code", event.outcome)
        if not item.keys() - {"stage", "provider", "route"}:
            continue
        # Waterfall and provider summaries follow the original route event.
        if event.attempt_id and any(
            d.get("route") == event.route
            and d["stage"] == event.stage
            and (not event.provider or d.get("provider") == event.provider)
            for d in details
        ):
            continue
        if not event.route and any(
            d.get("provider") == event.provider
            and d["stage"] == event.stage
            and d.get("route")
            for d in details
        ):
            continue
        if item not in details or event.attempt is not None:
            details.append(item)
    if record.error:
        error = record.error.model_dump(include=_FAILURE_FIELDS, exclude_none=True)
        if error.keys() - {"stage", "provider", "route"} and not any(
            all(d.get(k) == v for k, v in error.items()) for d in details
        ):
            details.append(error)
    return details


def compact_acceptance_payload(
    report: FetchAcceptanceReport,
) -> dict[str, Any]:
    """Project the canonical report into the CLI receipt v3 contract."""

    asset = report.asset
    return {
        **(
            {"target": report.target, "content_requested": report.content.requested}
            if report.target != "paper"
            else {}
        ),
        "overall": report.overall.value,
        "fidelity": report.fidelity.model_dump(
            mode="json",
            include={"status", "scope", "issue_codes", "snapshot_status"},
        ),
        "identity": report.identity.status.value,
        "fetch": report.fetch.status.value,
        "content": report.content.status.value,
        "asset": report.asset.status.value,
        "output": report.output.status.value,
        "provenance": report.provenance.status.value,
        "has_fulltext": report.content.has_fulltext,
        "has_abstract": report.content.has_abstract,
        "formula_fallback_count": report.content.semantic_losses.formula_fallback_count,
        "formula_missing_count": report.content.semantic_losses.formula_missing_count,
        **(
            {"formula_summary": report.content.formula_summary.model_dump()}
            if report.content.formula_summary is not None
            else {}
        ),
        "token_estimate": report.content.token_estimate,
        "asset_summary": (
            {
                "requested": True,
                "object_counts": asset.object_counts,
                "media_obligations": asset.media_obligations,
                "media_files": asset.media_files,
                "pdf_exports": asset.pdf_exports,
                "observations": list(asset.observations),
                "placeholder_suspected": asset.placeholder_suspected,
                "profile": asset.profile,
                **(
                    {"discovery_status": asset.discovery_status}
                    if asset.discovery_status is not None
                    else {}
                ),
                "discovered": asset.discovered,
                "local": asset.local,
                "full_size": asset.full_size,
                "accepted_preview": asset.accepted_preview,
                "fallback_preview": asset.fallback_preview,
                "failed": asset.failed,
                "not_archived": asset.not_archived,
                **(
                    {"supplementary": asset.supplementary.model_dump(mode="json")}
                    if asset.supplementary is not None
                    else {}
                ),
                "issue_codes": list(asset.issue_codes),
            }
            if asset.requested
            else {
                "requested": False,
                "profile": asset.profile,
            }
        ),
    }


def receipt_from_record(
    record: ManifestRecord, manifest: Path, *, include_external: bool = True
) -> dict[str, Any]:
    root = (
        manifest.absolute().parents[3]
        if manifest.parent.parent.parent.name == ".paper-fetch-results"
        else manifest.absolute().parent
    )

    def project(path: str) -> str:
        return str(root / path)

    def paths(*kinds: str) -> list[str]:
        return list(
            dict.fromkeys(
                project(a.path)
                for a in record.output_artifacts
                if a.kind in kinds and (include_external or a.scope == "archive")
            )
        )

    body = reading_body_artifact(record)
    sections = section_index_artifact(record)
    truncated = TRUNCATION_WARNING in record.warnings
    provenance = record.acceptance.provenance
    failures = _failure_details(record)
    return {
        "schema_version": CLI_RECEIPT_SCHEMA_VERSION,
        "contract": "paper-fetch/receipt",
        "index": record.index,
        "query": record.request.query,
        "status": record.record_status.value,
        "target_satisfied": target_satisfied(record),
        "error": _receipt_error(record.error),
        "identity": record.acceptance.identity.model_dump(
            mode="json",
            include={
                "status",
                "doi",
                "expected_doi",
                "title",
                "candidate_count",
                "codes",
            },
        ),
        "doi": record.acceptance.identity.doi,
        "acceptance": compact_acceptance_payload(record.acceptance),
        "content_kind": record.acceptance.content.status.value,
        "source": provenance.source,
        "acquisition": (
            asdict(provenance.acquisition) if provenance.acquisition else None
        ),
        "body_path": project(body.path) if body else None,
        "manifest_path": str(manifest.resolve()),
        **(
            {
                "archive_fallback": {
                    **record.archive_fallback.model_dump(
                        mode="json", exclude={"attempt_error"}
                    ),
                    "source_manifest_path": project(
                        record.archive_fallback.source_manifest_path
                    ),
                    "attempt_manifest_path": project(
                        record.archive_fallback.attempt_manifest_path
                    ),
                    "attempt_error": _receipt_error(
                        record.archive_fallback.attempt_error
                    ),
                }
            }
            if record.archive_fallback is not None
            else {}
        ),
        **(
            {"resumed_from": record.resumed_from.model_dump(mode="json")}
            if record.resumed_from is not None
            else {}
        ),
        **(
            {"reextracted_from": record.reextracted_from.model_dump(mode="json")}
            if record.reextracted_from
            else {}
        ),
        **(
            {"source_snapshot_path": snapshot_paths[0]}
            if (snapshot_paths := paths("source_snapshot"))
            else {}
        ),
        "diagnostic_paths": paths("diagnostic"),
        "object_index_path": next(iter(paths("object_index")), None),
        **(
            {"eletters_path": letter_paths[0]}
            if (letter_paths := paths("eletters"))
            else {}
        ),
        **(
            {"supplementary_index_path": material_paths[0]}
            if (material_paths := paths("supplementary_index"))
            else {}
        ),
        "section_index_path": (project(sections.path) if sections else None),
        "output_paths": paths(
            "primary_markdown", "primary_json", "primary_both", "saved_markdown"
        ),
        "truncated": truncated,
        "truncation_reason": "max_tokens" if truncated else None,
        "fallback_codes": list(provenance.fallback_codes),
        "warning_codes": list(provenance.warning_codes),
        "failure_codes": list(provenance.failure_codes),
        **({"failure_details": failures} if failures else {}),
    }


def target_satisfied(record: ManifestRecord) -> bool:
    return evaluate_request_satisfaction(record, record.request)


def evaluate_request_satisfaction(
    record: ManifestRecord, request: ManifestRequest
) -> bool:
    if (
        record.error is not None
        or record.acceptance.identity.status == IdentityAcceptanceStatus.MISMATCH
    ):
        return False
    acceptance = record.acceptance
    if acceptance.target != request.parameters.get(
        "target", "paper"
    ) or not acceptance.supplementary_goal_satisfied(request.supplementary_operation):
        return False
    if acceptance.target == "supplementary":
        return acceptance.fetch.status.value == "ok"
    return acceptance.content.has_fulltext


__all__ = [
    "CLI_RECEIPT_SCHEMA_VERSION",
    "public_diagnostics",
    "reading_body_artifact",
    "receipt_from_record",
    "run_receipt_directory",
    "save_reading_artifacts",
    "section_index",
    "section_index_artifact",
    "target_satisfied",
]

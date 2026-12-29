"""Versioned CLI receipts and durable, per-input reading artifacts."""

from __future__ import annotations

import re
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import asdict, replace
from pathlib import Path
from string import ascii_letters, digits
from typing import Any
from uuid import UUID

from ..acquisition import is_pdf_article
from ..artifacts import ArtifactStore
from ..manifest import (
    ManifestError,
    ManifestOutputArtifact,
    ManifestOutputArtifactSpec,
    ManifestRecord,
)
from ..models.markdown import iter_markdown_images, source_image_matches
from ..models.schema import FetchEnvelope
from ..models.tokens import TRUNCATION_WARNING
from ..redaction import is_sensitive_configuration_name, redact_text_for_diagnostics
from ..targeted_assets import asset_urls, context_from_envelope
from ..workflow.acceptance import IdentityAcceptanceStatus
from ..workflow.rendering import relative_asset_link, rewrite_markdown_asset_links
from .acceptance_payloads import compact_acceptance_payload

CLI_RECEIPT_SCHEMA_VERSION = 2
_ATX_HEADING = re.compile(r" {0,3}(#{1,6})(?:[ \t]+(.*)|$)")
_CLOSING_HASHES = re.compile(r"(?:^|[ \t]+)#+[ \t]*$")
_CODE_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
_SETEXT_UNDERLINE = re.compile(r" {0,3}(=+|-+)[ \t]*")
_NON_PARAGRAPH = re.compile(r" {0,3}(?:[>#<]|(?:[-+*]|[0-9]{1,9}[.)])(?:[ \t]|$))")


def run_receipt_directory(output_dir: Path, run_id: UUID) -> Path:
    return output_dir / ".paper-fetch-results" / str(run_id)


def _markdown_lines(
    lines: list[str], *, offset: int = 0
) -> Iterator[tuple[int, str | None]]:
    fence = ""
    for line_number, raw_line in enumerate(lines, offset + 1):
        line = raw_line.removesuffix("\r")
        marker = _CODE_FENCE.fullmatch(line)
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
            yield line_number, None
        elif marker and (marker[1][0] == "~" or "`" not in marker[2]):
            fence = marker[1]
            yield line_number, None
        else:
            yield line_number, line


def section_index(markdown: str) -> dict[str, Any]:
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
    sections: list[dict[str, Any]] = []
    ancestors: list[dict[str, Any]] = []
    paragraph: list[str] = []
    for line_number, line in _markdown_lines(lines[body_start:], offset=body_start):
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
        if sections:
            sections[-1]["end_line"] = start_line - 1
        while ancestors and ancestors[-1]["level"] >= level:
            ancestors.pop()["subtree_end_line"] = start_line - 1
        sections.append(
            {
                "title": title,
                "level": level,
                "start_line": start_line,
                "end_line": len(lines),
                "subtree_end_line": len(lines),
            }
        )
        ancestors.append(sections[-1])
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line.encode("utf-8")) + 1)
    if markdown and not markdown.endswith("\n"):
        offsets[-1] -= 1
    for section in sections:
        section.update(
            start_byte=offsets[section["start_line"] - 1],
            end_byte=offsets[section["end_line"]],
            subtree_end_byte=offsets[section["subtree_end_line"]],
        )
    return {
        "schema_version": 1,
        "total_lines": len(lines),
        "total_bytes": offsets[-1],
        "sections": sections,
    }


def public_diagnostics(value: Any, *, compact_body_metrics: bool = False) -> Any:
    if isinstance(value, dict):
        return {
            str(k): public_diagnostics(
                {
                    key: item
                    for key, item in v.items()
                    if key not in {"text", "abstract_text"}
                }
                if compact_body_metrics and k == "body_metrics" and isinstance(v, dict)
                else v,
                compact_body_metrics=compact_body_metrics,
            )
            for k, v in value.items()
            if not is_sensitive_configuration_name(str(k))
            and str(k).lower()
            not in {
                "authorization",
                "proxy-authorization",
                "browser_context_seed",
                "storage_state",
                "headers",
                "body",
                "eletters_markdown",
            }
        }
    if isinstance(value, (list, tuple)):
        return [
            public_diagnostics(item, compact_body_metrics=compact_body_metrics)
            for item in value
        ]
    if isinstance(value, str):
        return redact_text_for_diagnostics(value)
    return value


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


_PERCENT_ESCAPE = re.compile(r"%([0-9a-fA-F]{2})")
_UNRESERVED = frozenset(ascii_letters + digits + "-._~")
_ESCAPE_PREFIX = re.compile(r"\\+$")


def _normalized_image_reference(reference: str) -> str:
    def replace_escape(match: re.Match[str]) -> str:
        character = chr(int(match[1], 16))
        return character if character in _UNRESERVED else match[0].upper()

    return _PERCENT_ESCAPE.sub(replace_escape, reference)


def _image_body_positions(
    assets: list[dict[str, Any]], markdown: str, *, body: Path
) -> list[dict[str, Any]]:
    descriptors = []
    for asset in assets:
        references = asset_urls(asset)
        if asset.get("path"):
            references.add(str(asset["path"]))
        if local_link := relative_asset_link(asset.get("path"), target_path=body):
            references.add(local_link)
        descriptors.append(
            (
                asset["kind"],
                asset.get("heading"),
                asset.get("anchor_key"),
                {_normalized_image_reference(ref) for ref in references},
            )
        )
    line_starts = [0, *(match.end() for match in re.finditer("\n", markdown))]
    fenced = {
        line for line, text in _markdown_lines(markdown.split("\n")) if text is None
    }
    positions: dict[int, list[dict[str, int]]] = defaultdict(list)
    images = []
    for image in iter_markdown_images(markdown):
        line = bisect_right(line_starts, image.start)
        if line in fenced:
            continue
        escaped = _ESCAPE_PREFIX.search(markdown, line_starts[line - 1], image.start)
        if escaped is not None and len(escaped[0]) % 2:
            continue
        images.append(replace(image, url=_normalized_image_reference(image.url)))
    for start, index in source_image_matches(images, descriptors).items():
        if index is not None:
            line = bisect_right(line_starts, start)
            positions[index].append(
                {"line": line, "column": start - line_starts[line - 1] + 1}
            )
    return [
        {**asset, "body_positions": positions[index]} if index in positions else asset
        for index, asset in enumerate(assets)
    ]


def save_reading_artifacts(
    directory: Path,
    *,
    envelope: Any = None,
    error: Any = None,
    artifact_mode: str = "none",
    output_dir: Path | None = None,
) -> list[ManifestOutputArtifactSpec]:
    store = ArtifactStore.from_download_dir(directory)
    directory.mkdir(parents=True, exist_ok=True)
    artifacts: list[ManifestOutputArtifactSpec] = []
    eletters_error = None
    body = directory / "body.md"
    markdown = None
    if envelope is not None and envelope.markdown is not None:
        markdown = rewrite_markdown_asset_links(
            envelope.markdown, envelope, target_path=body
        )
        store.write_text_file(body, markdown)
        sections = store.write_json_file(
            directory / "sections.json", section_index(markdown)
        )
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
    if envelope is not None:
        state = context_from_envelope(envelope)
        assets = state.assets
        if markdown:
            assets = _image_body_positions(assets, markdown, body=body)
        # These descriptors are sufficient for selective downloads; never persist browser seeds.
        index = store.write_json_file(
            directory / "images.json",
            {
                "schema_version": 1,
                "doi": state.doi,
                "provider": state.provider,
                "source_url": state.source_url,
                "metadata": state.metadata,
                "route_kind": state.route_kind,
                "discovery_complete": state.discovery_complete,
                "assets": assets,
            },
        )
        artifacts.append(
            ManifestOutputArtifactSpec(path=str(index.resolve()), kind="image_index")
        )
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
        if envelope.target == "paper" and envelope.supplementary is not None:
            from ..workflow.supplementary import render_supplementary_index

            materials = store.write_text_file(
                directory / "supplementary.md",
                render_supplementary_index(envelope.supplementary),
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
        public_diagnostics(
            {
                **({"body_path": str(body.resolve())} if markdown else {}),
                **({"error": error} if error is not None else {}),
                "diagnostics": {
                    **envelope.diagnostics,
                    **({"eletters_error": eletters_error} if eletters_error else {}),
                    **({"supplementary_files": files} if files else {}),
                    "supplementary_inventory": supplementary_inventory(envelope, files),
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
                        {"supplementary_transfers": envelope.supplementary.transfers}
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


def receipt_from_record(record: ManifestRecord, manifest: Path) -> dict[str, Any]:
    def paths(*kinds: str) -> list[str]:
        return list(
            dict.fromkeys(
                str(Path(a.path).expanduser().resolve())
                for a in record.output_artifacts
                if a.kind in kinds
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
        "body_path": str(Path(body.path).expanduser().resolve()) if body else None,
        "manifest_path": str(manifest.resolve()),
        **(
            {
                "archive_fallback": {
                    **record.archive_fallback.model_dump(
                        mode="json", exclude={"attempt_error"}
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
        "diagnostic_paths": paths("diagnostic"),
        "image_index_path": next(iter(paths("image_index")), None),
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
        "section_index_path": (
            str(Path(sections.path).expanduser().resolve()) if sections else None
        ),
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
    if (
        record.error is not None
        or record.acceptance.identity.status == IdentityAcceptanceStatus.MISMATCH
    ):
        return False
    acceptance = record.acceptance
    if not acceptance.supplementary_goal_satisfied(
        record.request.supplementary_operation
    ):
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

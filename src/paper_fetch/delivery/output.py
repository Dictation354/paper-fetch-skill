"""Plan and freeze destination-specific output before ranking or publication."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from copy import copy
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from typing import Any

from ..archive_paths import map_file_fields
from ..artifacts import ArtifactStore, artifact_file_lock
from ..manifest import (
    ManifestBuilderDependencies,
    ManifestRecord,
    eligible_record,
    public_diagnostics,
)
from ..models.schema import FetchEnvelope
from ..providers.base import ProviderFailure
from ..publication_dates import citation_date
from ..publisher_identity import doi_matches_expected, normalize_doi
from ..runtime import RuntimeContext
from ..utils import _extract_year, format_paper_stem, normalize_text
from ..workflow.acceptance import IdentityAcceptanceStatus
from ..workflow.batch_routing import expected_doi_from_query
from ..workflow.rendering import rewrite_markdown_asset_links, save_markdown_to_disk
from ..workflow.types import PaperFetchFailure
from .archive import (
    ArchiveIndex,
    find_archive_paper,
    owns_primary_file,
    paper_grade,
    reuse_order,
)
from .contracts import FetchExecutionOptions, FetchOutputConflict


@dataclass(slots=True)
class SingleFetchResult:
    """Source model and planned destinations. Publishing occurs only on completion."""

    envelope: FetchEnvelope
    output_path: Path | None = None
    saved_markdown_path: Path | None = None
    conflict: FetchOutputConflict | None = None
    emit: Callable[[str], object] | None = None
    archive: bool = False
    reextract: bool = False


@dataclass(frozen=True, slots=True)
class FrozenExport:
    path: Path | None
    kind: str
    output_format: str
    body: bytes
    root: Path | None


def serialize_envelope(
    envelope: FetchEnvelope,
    *,
    output_format: str,
    markdown_override: str | None = None,
    archive_root: Path | None = None,
) -> str:
    def dump(payload: dict[str, Any]) -> str:
        # Restrict diagnostic filtering to the public status fields. Scientific
        # content, source facts, objects and media keep their original types.
        subject = payload.get("article") or payload
        for field in ("diagnostics", "diagnostic_artifacts", "trace"):
            if field in subject:
                subject[field] = public_diagnostics(subject[field])
        quality = subject["quality"]
        for field in ("warnings", "asset_failures"):
            quality[field] = public_diagnostics(quality[field])
        materials = subject.get("supplementary")
        if materials and "discovery_failures" in materials:
            materials["discovery_failures"] = public_diagnostics(
                materials["discovery_failures"]
            )
        if archive_root:
            payload = map_file_fields(payload, root=archive_root)
        return json.dumps(payload, ensure_ascii=False, indent=2)

    if output_format == "markdown":
        return (
            markdown_override
            if markdown_override is not None
            else envelope.markdown or ""
        )
    if envelope.target == "supplementary":
        assert envelope.supplementary is not None
        payload = envelope.to_dict()
        payload["status"] = envelope.supplementary.status
        if markdown_override is not None:
            payload["markdown"] = markdown_override
        return dump(payload)
    if output_format == "json":
        if envelope.article is None:
            raise ValueError("CLI json output requires the article payload.")
        return dump(envelope.article.to_dict())
    if envelope.article is None:
        raise ValueError("CLI both output requires the article payload.")
    markdown = markdown_override if markdown_override is not None else envelope.markdown
    return dump({"article": envelope.article.to_dict(), "markdown": markdown})


def _formatted_output_filename(
    envelope: FetchEnvelope,
    *,
    output_format: str,
    fallback_query: str | None = None,
) -> str:
    meta = (
        envelope.article.metadata if envelope.article is not None else envelope.metadata
    )
    authors = list(meta.authors) if meta and meta.authors else None
    year = _extract_year(citation_date(meta.publication_dates if meta else []))
    title = meta.title if meta else None
    doi = envelope.doi or (
        expected_doi_from_query(fallback_query) if fallback_query else None
    )
    normalized_query = normalize_text(fallback_query)
    if not title and not doi and normalized_query:
        query_digest = sha256(normalized_query.encode("utf-8")).hexdigest()[:16]
        title = f"article_{query_digest}"
    stem = format_paper_stem(authors, year, title, doi=doi)
    if envelope.target == "supplementary":
        stem += "_supplementary"
    suffix = {
        "markdown": ".md",
        "json": ".json",
        "both": ".both.json",
    }[output_format]
    return f"{stem}{suffix}"


def _manifest_request_parameters(
    options: FetchExecutionOptions,
    *,
    output_dir: Path,
) -> dict[str, Any]:
    """Return the CLI request semantics covered by the shared fingerprint."""

    strategy = options.strategy
    return {
        "target": options.target,
        "supplementary_operation": (
            None
            if options.target == "paper" and options.asset_profile == "none"
            else "index"
            if options.artifact_mode == "none" or options.asset_profile == "none"
            else "download"
        ),
        "save_source_snapshot": options.save_source_snapshot,
        "strategy": {
            "allow_metadata_only_fallback": strategy.allow_metadata_only_fallback,
            "asset_profile": strategy.asset_profile,
            "require_local_body_assets": strategy.require_local_body_assets,
            "require_full_size_body_assets": strategy.require_full_size_body_assets,
        },
        "render": {
            "include_refs": options.include_refs,
            "max_tokens": options.max_tokens,
        },
    }


def _persistent_paper(options: FetchExecutionOptions) -> bool:
    plan = options.output_plan
    return options.target == "paper" and (
        plan.output_dir is not None or options.preset == "archive"
    )


def _archive_after_fetch_failure(
    options: FetchExecutionOptions,
    output_dir: Path,
    doi: str | None,
    error: Exception,
    deps: ManifestBuilderDependencies,
    archive_index: ArchiveIndex | None = None,
) -> tuple[ManifestRecord, Path] | None:
    if (
        not _persistent_paper(options)
        or options.output_plan.output_is_explicit
        or not isinstance(error, (PaperFetchFailure, ProviderFailure))
    ):
        return None
    status = error.status if isinstance(error, PaperFetchFailure) else error.code
    observed = normalize_doi(error.doi) if isinstance(error, PaperFetchFailure) else ""
    if (
        status in {"identity_mismatch", "ambiguous", "request_cancelled"}
        or (doi and observed and not doi_matches_expected(doi, observed))
        or not (confirmed := observed or doi)
    ):
        return None
    return find_archive_paper(
        output_dir,
        confirmed,
        _manifest_request_parameters(options, output_dir=output_dir),
        above_grade=0,
        output_format=options.output_plan.output_format,
        index=archive_index,
        deps=deps,
    )


def deliver_output(
    options: FetchExecutionOptions,
    envelope: FetchEnvelope,
    *,
    query: str,
    output_dir: Path,
    context: RuntimeContext,
    delivery_dir: Path | None,
    emit: Callable[[str], object],
    reextract: bool = False,
) -> SingleFetchResult:
    """Delay all output, including stdout, until the completion transaction."""
    context.raise_if_cancelled()
    plan = options.output_plan
    primary = _formatted_output_filename(
        envelope, output_format=plan.output_format, fallback_query=query
    )
    result = SingleFetchResult(
        envelope, emit=emit, archive=delivery_dir is not None, reextract=reextract
    )
    if plan.primary_output_to_output_dir:
        directory = (
            delivery_dir / "output" if reextract and delivery_dir else output_dir
        )
        result.output_path = directory / primary
    elif plan.output != "-":
        result.output_path = Path(plan.output)
        if not result.output_path.parent.is_dir():
            raise FileNotFoundError(result.output_path)
    return result


def freeze_exports(
    result: SingleFetchResult,
    options: FetchExecutionOptions,
    *,
    query: str,
    root: Path,
    directory: Path,
) -> tuple[FetchEnvelope, list[FrozenExport]]:
    """Use each destination's link base and retain the exact bytes to publish."""
    plan = options.output_plan
    envelope = result.envelope
    exports: list[FrozenExport] = []
    if result.emit is None:
        # A library caller may supply paths to files it has already written.
        for path, kind, fmt in (
            (result.output_path, "primary_" + plan.output_format, plan.output_format),
            (result.saved_markdown_path, "saved_markdown", "markdown"),
        ):
            if path:
                exports.append(FrozenExport(path, kind, fmt, path.read_bytes(), root))
        return envelope, exports

    if plan.save_markdown_to_disk:
        # A rerouted attempt gets its own trace and path-specific save warning.
        envelope = copy(envelope)
        envelope.quality = replace(
            envelope.quality, warnings=list(envelope.quality.warnings)
        )
        envelope.trace = list(envelope.trace)
        if envelope.article:
            envelope.article = copy(envelope.article)
            envelope.article.quality = envelope.quality
            envelope.article.trace = envelope.trace

        def capture(path: Path, text: str, **_: Any) -> Path:
            exports.append(
                FrozenExport(path, "saved_markdown", "markdown", text.encode(), root)
            )
            return path

        result.saved_markdown_path = save_markdown_to_disk(
            envelope,
            output_dir=directory,
            request_label="--save-markdown",
            archive_root=root,
            write_text=capture,
        )

    def add(path: Path | None, kind: str) -> None:
        archive_root = (
            root if path and path.absolute().is_relative_to(root.absolute()) else None
        )
        for existing in exports:
            if (
                path
                and existing.path
                and path.resolve() == existing.path.resolve()
                and existing.output_format == plan.output_format
            ):
                exports.insert(0, replace(existing, kind=kind))
                return
        markdown = None
        if path and (
            plan.output_format in {"markdown", "both"}
            or (envelope.target == "supplementary" and envelope.markdown is not None)
        ):
            markdown = rewrite_markdown_asset_links(
                envelope.markdown or "",
                envelope,
                target_path=path,
                archive_root=root,
            )
        value = serialize_envelope(
            envelope,
            output_format=plan.output_format,
            markdown_override=markdown,
            archive_root=archive_root,
        )
        if path is None and not value.endswith("\n"):
            value += "\n"
        exports.insert(
            0,
            FrozenExport(path, kind, plan.output_format, value.encode(), archive_root),
        )

    if plan.primary_output_to_output_dir or plan.save_output_copy:
        primary = directory / _formatted_output_filename(
            envelope, output_format=plan.output_format, fallback_query=query
        )
        add(
            primary,
            "primary_" + plan.output_format
            if plan.primary_output_to_output_dir
            else "saved_output",
        )
        if plan.primary_output_to_output_dir:
            result.output_path = primary
    if not plan.primary_output_to_output_dir:
        add(result.output_path, "primary_" + plan.output_format)
    return envelope, exports


@contextmanager
def lock_outputs(
    exports: list[FrozenExport],
    manifest: str | None,
    *,
    additional: set[Path],
) -> Iterator[set[Path]]:
    """Hold target locks through the final manifest. One order avoids deadlock."""
    paths = additional | {x.path.resolve() for x in exports if x.path is not None}
    if manifest:
        paths.add(Path(manifest).resolve())
    with ExitStack() as stack:
        for path in sorted(paths):
            stack.enter_context(artifact_file_lock(path))
        yield paths


def retained_targets(root: Path, source: ManifestRecord) -> set[Path]:
    """Reading files are immutable. Primary exports and media may be replaced."""
    return {
        (root / a.path).resolve()
        for a in source.output_artifacts
        if a.scope == "archive"
        and (
            a.kind.startswith("primary_")
            or a.kind in {"saved_markdown", "saved_output", "local_asset"}
        )
    }


def select_primary(
    record: ManifestRecord,
    result: SingleFetchResult,
    options: FetchExecutionOptions,
    root: Path,
    deps: ManifestBuilderDependencies,
    exports: list[FrozenExport],
) -> tuple[tuple[ManifestRecord, Path] | None, bool]:
    """Under the target lock, consult the latest disk authority, never a preflight."""
    if not result.archive or result.reextract or options.target != "paper":
        return None, False
    identity = record.acceptance.identity
    doi = normalize_doi(identity.doi)
    resolved = doi and identity.status == IdentityAcceptanceStatus.RESOLVED
    grade = paper_grade(record.acceptance)
    if not eligible_record(record):
        grade = 0
    plan = options.output_plan
    if resolved and not plan.output_is_explicit:
        existing = find_archive_paper(
            root,
            doi,
            record.request.parameters,
            above_grade=grade - 1,
            output_format=plan.output_format,
            deps=deps,
        )
        # Record IDs settle ties among historical records. The same acquisition
        # in two batch rows still needs two independent published deliveries.
        if existing and (
            grade == 0 or reuse_order(existing[0])[:3] < reuse_order(record)[:3]
        ):
            return existing, True
    for item in exports:
        path = item.path
        if path is None or not (path.exists() or path.is_symlink()):
            continue
        if (
            plan.output_is_explicit
            and plan.output != "-"
            and path.resolve() == Path(plan.output).resolve()
        ):
            continue
        if not path.is_symlink() and ArtifactStore._matches_existing(path, item.body):
            continue
        if not record.acceptance.content.has_fulltext:
            return None, True
        if resolved and owns_primary_file(root, path, doi, deps) and grade == 0:
            return None, True
    return None, False


def output_conflict(
    record: ManifestRecord,
    options: FetchExecutionOptions,
    root: Path,
    deps: ManifestBuilderDependencies,
    exports: list[FrozenExport],
) -> FetchOutputConflict | None:
    """Check every replacement before writing the first owned file."""
    plan = options.output_plan
    identity = record.acceptance.identity
    doi = normalize_doi(identity.doi)
    for item in exports:
        path = item.path
        if path is None or (not path.exists() and not path.is_symlink()):
            continue
        if path.is_symlink():
            return FetchOutputConflict(f"Cannot replace symbolic link: {path}")
        if plan.overwrite or ArtifactStore._matches_existing(path, item.body):
            continue
        explicit = (
            plan.output_is_explicit
            and plan.output != "-"
            and path.resolve() == Path(plan.output).resolve()
        )
        if (
            not explicit
            and options.target == "paper"
            and doi
            and identity.status == IdentityAcceptanceStatus.RESOLVED
            and record.acceptance.content.has_fulltext
            and owns_primary_file(root, path, doi, deps)
        ):
            continue
        return FetchOutputConflict(
            f"refusing to overwrite existing artifact without explicit permission because content differs: {path}; "
            "rerun with --overwrite after reviewing the existing output"
        )
    return None

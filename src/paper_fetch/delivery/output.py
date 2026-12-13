"""Primary output planning, archive fallback and guarded file commits."""

from __future__ import annotations

from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from typing import Any

from ..artifacts import ArtifactStore
from ..delivery.archive import (
    ArchiveIndex,
    find_archive_paper,
    owns_primary_file,
    paper_grade,
)
from ..manifest import (
    ManifestBuilderDependencies,
    ManifestRecord,
)
from ..models import FetchEnvelope
from ..providers.base import ProviderFailure
from ..publisher_identity import doi_matches_expected, normalize_doi
from ..runtime import RuntimeContext
from ..service import PaperFetchFailure
from ..workflow.acceptance import IdentityAcceptanceStatus, evaluate_fetch_acceptance
from ..workflow.rendering import rewrite_markdown_asset_links
from ..workflow.rendering import (
    save_markdown_to_disk as save_markdown_to_disk_for_target,
)
from .contracts import (
    FetchExecutionOptions,
    FetchOutputConflict,
)
from .manifest_io import (
    SingleFetchResult,
    _formatted_output_filename,
    _manifest_request_parameters,
    _same_output_path,
    acceptance_request,
    save_formatted_output_copy,
    serialize_envelope,
    write_output,
)


def _persistent_paper(options: FetchExecutionOptions) -> bool:
    plan = options.output_plan
    return (
        options.target == "paper"
        and plan.deliver_files
        and (
            plan.output_dir is not None
            or options.preset in {"cacheable_read", "archive"}
        )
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
    deps: ManifestBuilderDependencies,
    archive_index: ArchiveIndex | None,
    emit: Callable[[str], object],
) -> SingleFetchResult:
    plan = options.output_plan
    render_options = options.render_options()
    archive_source = None
    output_hashes: dict[Path, str] = {}
    output_copy_dir = output_dir
    write_text = None
    if delivery_dir is not None and (
        not plan.output_is_explicit
        or plan.save_markdown_to_disk
        or plan.save_output_copy
    ):
        acceptance = evaluate_fetch_acceptance(
            envelope,
            **acceptance_request(options, query),
        )
        doi = normalize_doi(acceptance.identity.doi)
        grade = paper_grade(acceptance)
        has_identity = (
            doi and acceptance.identity.status == IdentityAcceptanceStatus.RESOLVED
        )
        if not plan.output_is_explicit and has_identity and grade < 2:
            archive_source = find_archive_paper(
                output_dir,
                doi,
                _manifest_request_parameters(options, output_dir=output_dir),
                above_grade=grade,
                index=archive_index,
                deps=deps,
            )
        limited = not acceptance.content.has_fulltext
        primary_name = _formatted_output_filename(
            envelope, output_format=plan.output_format, fallback_query=query
        )
        if archive_source is not None:
            output_copy_dir = delivery_dir / "attempt-output"

        store = ArtifactStore.from_download_dir(output_copy_dir)

        def write_archive_text(path: Path, body: str, **kwargs: Any) -> Path:
            # An explicit export may point to the very same file as the archive copy.
            explicit_target = (
                plan.output_is_explicit
                and plan.output != "-"
                and _same_output_path(path, Path(plan.output))
            )
            if (
                not limited
                and has_identity
                and output_copy_dir == output_dir
                and not explicit_target
            ):
                kwargs["replace_existing"] = lambda path: owns_primary_file(
                    output_dir, path, doi, deps, archive_index
                )
            if limited and output_copy_dir == output_dir:
                # Preserve any published primary, including one written by a
                # concurrent fetch after this request selected its destination.
                kwargs["overwrite"] = False
                try:
                    if path.exists() or path.is_symlink():
                        raise FileExistsError(path)
                    written = store.write_text_file(path, body, **kwargs)
                except FileExistsError:
                    target = delivery_dir / "attempt-output" / primary_name
                    rewritten = serialize_envelope(
                        envelope,
                        output_format=plan.output_format,
                        markdown_override=rewrite_markdown_asset_links(
                            envelope.markdown or "",
                            envelope,
                            target_path=target,
                            render=render_options,
                        ),
                    )
                    written = store.write_text_file(target, rewritten, **kwargs)
                    body = rewritten
            else:
                written = store.write_text_file(path, body, **kwargs)
            output_hashes[written] = sha256(body.encode("utf-8")).hexdigest()
            return written

        write_text = write_archive_text

    saved_markdown_path = output_path = None
    conflict = None
    try:
        if plan.save_markdown_to_disk:
            context.raise_if_cancelled()
            saved_markdown_path = save_markdown_to_disk_for_target(
                envelope,
                output_dir=output_copy_dir,
                render=render_options,
                request_label="--save-markdown",
                overwrite=plan.overwrite,
                commit_guard=context.commit_guard,
                write_text=write_text,
            )

        context.raise_if_cancelled()
        if plan.primary_output_to_output_dir or plan.save_output_copy:
            target = output_copy_dir / _formatted_output_filename(
                envelope, output_format=plan.output_format, fallback_query=query
            )
            if plan.output_format == "markdown" and _same_output_path(
                saved_markdown_path, target
            ):
                output_path = target
            else:
                output_path = save_formatted_output_copy(
                    envelope,
                    output_dir=output_copy_dir,
                    output_format=plan.output_format,
                    render=render_options,
                    overwrite=plan.overwrite,
                    fallback_query=query,
                    commit_guard=context.commit_guard,
                    write_text=write_text,
                )

        if not plan.primary_output_to_output_dir:
            explicit_target = Path(plan.output)
            if not (
                plan.output != "-"
                and plan.output_format == "markdown"
                and _same_output_path(saved_markdown_path, explicit_target)
            ):
                markdown_override = (
                    rewrite_markdown_asset_links(
                        envelope.markdown or "",
                        envelope,
                        target_path=explicit_target,
                        render=render_options,
                    )
                    if plan.output != "-" and plan.output_format in {"markdown", "both"}
                    else None
                )
                serialized = serialize_envelope(
                    envelope,
                    output_format=plan.output_format,
                    markdown_override=markdown_override,
                )
                write_output(
                    serialized,
                    plan.output,
                    emit=emit,
                    overwrite=plan.overwrite,
                    commit_guard=context.commit_guard,
                )
            if plan.output != "-":
                output_path = explicit_target
    except FileExistsError as exc:
        conflict = FetchOutputConflict(
            f"{exc}; rerun with --overwrite after reviewing the existing output"
        )
    return SingleFetchResult(
        envelope=envelope,
        output_path=output_path,
        saved_markdown_path=saved_markdown_path,
        conflict=conflict,
        output_hashes=output_hashes,
        archive_source=archive_source if conflict is None else None,
    )

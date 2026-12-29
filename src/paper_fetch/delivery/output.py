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
    ManifestRequest,
)
from ..models.schema import FetchEnvelope
from ..providers.base import ProviderFailure
from ..publisher_identity import doi_matches_expected, normalize_doi
from ..runtime import RuntimeContext
from ..workflow.acceptance import IdentityAcceptanceStatus, evaluate_fetch_acceptance
from ..workflow.rendering import rewrite_markdown_asset_links, save_markdown_to_disk
from ..workflow.types import PaperFetchFailure
from .contracts import (
    FetchExecutionOptions,
    FetchOutputConflict,
)
from .manifest_io import (
    SingleFetchResult,
    _formatted_output_filename,
    _manifest_request_parameters,
    _same_output_path,
    acceptance_key,
    acceptance_request,
    save_formatted_output_copy,
    serialize_envelope,
    write_output,
)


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
    deps: ManifestBuilderDependencies,
    archive_index: ArchiveIndex | None,
    emit: Callable[[str], object],
    reextract: bool = False,
) -> SingleFetchResult:
    plan = options.output_plan
    primary_name = _formatted_output_filename(
        envelope, output_format=plan.output_format, fallback_query=query
    )
    archive_source = None
    output_hashes: dict[Path, str] = {}
    output_copy_dir = output_dir
    write_text = None
    preflight = key = None
    if delivery_dir is not None and (
        not plan.output_is_explicit
        or plan.save_markdown_to_disk
        or plan.save_output_copy
    ):
        parameters = _manifest_request_parameters(options, output_dir=output_dir)
        key = acceptance_key(envelope, query, parameters)
        acceptance = evaluate_fetch_acceptance(
            envelope,
            supplementary_operation=ManifestRequest(
                query=query, parameters=parameters
            ).supplementary_operation,
            **acceptance_request(parameters, query, options),
        )
        doi = normalize_doi(acceptance.identity.doi)
        grade = paper_grade(acceptance)
        has_identity = (
            doi and acceptance.identity.status == IdentityAcceptanceStatus.RESOLVED
        )
        if (
            key is not None
            and has_identity
            and acceptance.content.has_fulltext
            and acceptance.overall == "complete"
        ):
            preflight = acceptance
        if reextract:
            # Replaying an older source must leave every published version intact.
            output_copy_dir = delivery_dir / "output"
        elif not plan.output_is_explicit and has_identity and grade < 2:
            archive_source = find_archive_paper(
                output_dir,
                doi,
                parameters,
                above_grade=grade,
                output_format=options.output_plan.output_format,
                index=archive_index,
                deps=deps,
            )
        limited = not acceptance.content.has_fulltext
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
                        archive_root=output_dir,
                        markdown_override=rewrite_markdown_asset_links(
                            envelope.markdown or "",
                            envelope,
                            target_path=target,
                            archive_root=output_dir,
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
            saved_markdown_path = save_markdown_to_disk(
                envelope,
                output_dir=output_copy_dir,
                request_label="--save-markdown",
                archive_root=output_dir,
                overwrite=plan.overwrite,
                commit_guard=context.commit_guard,
                write_text=write_text,
            )

        context.raise_if_cancelled()
        if plan.primary_output_to_output_dir or plan.save_output_copy:
            target = output_copy_dir / primary_name
            if plan.output_format == "markdown" and _same_output_path(
                saved_markdown_path, target
            ):
                output_path = saved_markdown_path
            else:
                output_path = save_formatted_output_copy(
                    envelope,
                    target=target,
                    archive_root=output_dir,
                    output_format=plan.output_format,
                    overwrite=plan.overwrite,
                    commit_guard=context.commit_guard,
                    write_text=write_text,
                )

        if not plan.primary_output_to_output_dir:
            explicit_target = Path(plan.output)
            if (
                plan.output != "-"
                and plan.output_format == "markdown"
                and _same_output_path(saved_markdown_path, explicit_target)
            ):
                output_path = saved_markdown_path
            else:
                markdown_override = (
                    rewrite_markdown_asset_links(
                        envelope.markdown or "",
                        envelope,
                        target_path=explicit_target,
                        archive_root=output_dir,
                    )
                    if plan.output != "-" and plan.output_format in {"markdown", "both"}
                    else None
                )
                serialized = serialize_envelope(
                    envelope,
                    output_format=plan.output_format,
                    markdown_override=markdown_override,
                    archive_root=output_dir
                    if plan.output != "-"
                    and explicit_target.absolute().is_relative_to(output_dir.absolute())
                    else None,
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
        preflight=preflight,
        acceptance_key=key,
        archive_source=archive_source if conflict is None else None,
    )

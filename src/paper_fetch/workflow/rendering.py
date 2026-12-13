"""Envelope rendering and article finalization stage."""

from __future__ import annotations

import os
import re
import urllib.parse
from collections.abc import Callable, Mapping
from html import escape, unescape
from pathlib import Path
from typing import Any

from ..acquisition import is_pdf_article
from ..artifacts import ArtifactStore
from ..extraction.html.asset_fields import MARKDOWN_ASSET_REFERENCE_FIELDS
from ..markdown.images import render_markdown_image, short_image_alt
from ..models import ArticleModel, FetchEnvelope, OutputMode, RenderOptions
from ..models.markdown import (
    image_reference_basename,
    image_reference_candidates,
    replace_markdown_image_url,
    replace_markdown_images,
)
from ..models.schema import SupplementaryResult
from ..publication_dates import citation_date
from ..reason_codes import FULLTEXT, METADATA_ONLY
from ..tracing import (
    TraceEvent,
    download_event,
    extend_trace,
    fallback_event,
    merge_trace,
)
from ..utils import (
    _extract_year,
    extend_unique,
    format_paper_stem,
    is_http_url,
    normalize_text,
    sanitize_filename,
)
from .types import effective_asset_profile


def finalize_article(
    article: ArticleModel,
    *,
    warnings: list[str] | None = None,
    trace: list[TraceEvent] | None = None,
) -> ArticleModel:
    extend_unique(article.quality.warnings, list(warnings or []))
    article.trace = merge_trace(article.trace, trace)
    return article


def public_source_for_article(article: ArticleModel) -> str:
    if fallback_event(METADATA_ONLY) in article.trace:
        return METADATA_ONLY
    return article.source


def relative_asset_link(value: str | None, *, target_path: Path) -> str | None:
    original = str(value or "").strip()
    if not original or original.startswith(("http://", "https://", "//")):
        return None
    source_path = Path(original).expanduser()
    if not source_path.is_file():
        return None
    source_path = source_path.resolve()
    target_dir = target_path.parent.resolve()
    relative = Path(os.path.relpath(source_path, start=target_dir))
    return urllib.parse.quote(relative.as_posix(), safe="/._-")


def _local_asset_lookup_by_basename(
    article: ArticleModel | None,
    *,
    target_path: Path,
) -> dict[str, tuple[str, Any]]:
    if article is None:
        return {}

    candidates: dict[str, tuple[str, Any]] = {}
    ambiguous: set[str] = set()
    for asset in article.assets:
        relative_path = relative_asset_link(asset.path, target_path=target_path)
        if relative_path is None:
            continue
        basenames = {Path(str(asset.path or "")).name}
        source_url = str(asset.url or "").strip()
        if source_url:
            basenames.add(
                image_reference_basename(
                    urllib.parse.unquote(urllib.parse.urlparse(source_url).path)
                )
            )
        for basename in basenames:
            if not basename:
                continue
            value = (relative_path, asset)
            existing = candidates.get(basename)
            if existing is None:
                candidates[basename] = value
            elif existing[0] != relative_path:
                ambiguous.add(basename)

    return {
        basename: path
        for basename, path in candidates.items()
        if basename not in ambiguous
    }


def _asset_field(asset: Any, field: str) -> str | None:
    if isinstance(asset, Mapping):
        return normalize_text(asset.get(field)) or None
    return normalize_text(getattr(asset, field, None)) or None


def _local_asset_lookups(
    article: ArticleModel | None,
    *,
    target_path: Path,
) -> tuple[dict[str, tuple[str, Any]], dict[str, tuple[str, Any]]]:
    if article is None:
        return {}, {}

    exact: dict[str, tuple[str, Any]] = {}
    exact_ambiguous: set[str] = set()
    basenames: dict[str, tuple[str, Any]] = {}
    basename_ambiguous: set[str] = set()
    for asset in article.assets:
        relative_path = relative_asset_link(
            _asset_field(asset, "path"), target_path=target_path
        )
        if relative_path is None:
            continue
        candidates: set[str] = set()
        for field in MARKDOWN_ASSET_REFERENCE_FIELDS:
            candidates |= image_reference_candidates(_asset_field(asset, field))
        for candidate in candidates:
            value = (relative_path, asset)
            existing = exact.get(candidate)
            if existing is None:
                exact[candidate] = value
            elif existing[0] != relative_path:
                exact_ambiguous.add(candidate)

            basename = image_reference_basename(candidate)
            if not basename:
                continue
            existing_basename = basenames.get(basename)
            if existing_basename is None:
                basenames[basename] = value
            elif existing_basename[0] != relative_path:
                basename_ambiguous.add(basename)

    return (
        {
            candidate: path
            for candidate, path in exact.items()
            if candidate not in exact_ambiguous
        },
        {
            basename: path
            for basename, path in basenames.items()
            if basename not in basename_ambiguous
        },
    )


def _remote_asset_basename(destination: str) -> str | None:
    if not destination.startswith(("http://", "https://", "//")):
        return None
    parsed = urllib.parse.urlparse(
        destination if not destination.startswith("//") else f"https:{destination}"
    )
    basename = Path(urllib.parse.unquote(parsed.path)).name
    return basename or None


def _publisher_root_relative_asset_link(
    value: str | None,
    *,
    article: ArticleModel | None,
) -> str | None:
    original = str(value or "").strip()
    if not original.lower().startswith("/cms/") or article is None:
        return None
    landing_page_url = normalize_text(article.metadata.landing_page_url)
    if not is_http_url(landing_page_url):
        return None
    return urllib.parse.urljoin(landing_page_url, original)


def _render_asset_markdown_image(
    asset: Any,
    *,
    fallback_alt: str,
    relative_path: str,
    title: str = "",
) -> str:
    kind = _asset_field(asset, "kind") or ""
    heading = short_image_alt(kind, fallback_alt, _asset_field(asset, "heading"))
    destination = f'{relative_path} "{title}"' if title else relative_path
    return render_markdown_image(kind, heading, destination)


def rewrite_markdown_asset_links(
    markdown: str,
    envelope: FetchEnvelope,
    *,
    target_path: Path,
    render: RenderOptions,
) -> str:
    article = envelope.article
    if not markdown or article is None:
        return markdown

    preserve_pdf = is_pdf_article(envelope.article)
    local_assets_by_basename = _local_asset_lookup_by_basename(
        envelope.article, target_path=target_path
    )
    local_assets_by_reference, local_assets_by_candidate_basename = (
        _local_asset_lookups(
            envelope.article,
            target_path=target_path,
        )
    )

    def local_image(destination: str) -> tuple[str | None, Any | None]:
        candidates = image_reference_candidates(destination)
        for candidate in candidates:
            if candidate in local_assets_by_reference:
                return local_assets_by_reference[candidate]
        for candidate in candidates:
            if match := local_assets_by_candidate_basename.get(
                image_reference_basename(candidate)
            ):
                return match
        if match := local_assets_by_basename.get(
            _remote_asset_basename(destination) or ""
        ):
            return match
        return relative_asset_link(destination, target_path=target_path), None

    def rewrite_inline_match(match: re.Match[str]) -> str:
        prefix = match.group(1)
        destination = match.group(2)
        relative_path = relative_asset_link(destination, target_path=target_path)
        if relative_path is None and prefix.startswith("!["):
            destination_candidates = image_reference_candidates(destination)
            for candidate in destination_candidates:
                match_value = local_assets_by_reference.get(candidate)
                if match_value is not None:
                    relative_path = match_value[0]
                    break
            if relative_path is None:
                for candidate in destination_candidates:
                    match_value = local_assets_by_candidate_basename.get(
                        image_reference_basename(candidate)
                    )
                    if match_value is not None:
                        relative_path = match_value[0]
                        break
            if relative_path is None:
                match_value = local_assets_by_basename.get(
                    _remote_asset_basename(destination) or ""
                )
                if match_value is not None:
                    relative_path = match_value[0]
        if relative_path is None:
            if preserve_pdf:
                return match.group(0)
            remote_path = _publisher_root_relative_asset_link(
                destination,
                article=envelope.article,
            )
            if remote_path is None:
                return match.group(0)
            return f"{prefix}{remote_path}{match.group(3)}"
        return f"{prefix}{relative_path}{match.group(3)}"

    from ..models.markdown import iter_markdown_images, source_image_matches

    source_matches = (
        {}
        if preserve_pdf
        else source_image_matches(
            iter_markdown_images(markdown),
            (
                (
                    asset.kind,
                    asset.heading,
                    asset.anchor_key,
                    {
                        value
                        for field in MARKDOWN_ASSET_REFERENCE_FIELDS
                        if (value := _asset_field(asset, field))
                    },
                )
                for asset in article.assets
            ),
        )
    )

    def rewrite_image(image: Any) -> str:
        destination = normalize_text(image.url).strip("<>")
        if image.start in source_matches:
            index = source_matches[image.start]
            if index is None:
                return image.text
            asset = article.assets[index]
            local_path = relative_asset_link(asset.path, target_path=target_path)
            if local_path is not None:
                return _render_asset_markdown_image(
                    asset,
                    fallback_alt=image.alt,
                    relative_path=local_path,
                    title=image.title,
                )
            if is_http_url(destination):
                return image.text
        if article.source == "plos_xml" and is_http_url(destination):
            return image.text
        relative_path, matched_asset = local_image(destination)
        if relative_path is None:
            if preserve_pdf:
                return image.text
            remote_path = _publisher_root_relative_asset_link(
                destination,
                article=envelope.article,
            )
            if remote_path is not None:
                return replace_markdown_image_url(image, remote_path)
            return image.text
        if matched_asset is None or preserve_pdf:
            return replace_markdown_image_url(image, relative_path)
        return _render_asset_markdown_image(
            matched_asset,
            fallback_alt=image.alt,
            relative_path=relative_path,
            title=image.title,
        )

    markdown = replace_markdown_images(markdown, rewrite_image)
    if article.source == "rsc_html":
        # Images in merged table cells use HTML so they render inside the table.
        def rewrite_table_image(match: re.Match[str]) -> str:
            path, _asset = local_image(unescape(match[2]))
            return f'{match[1]}{escape(path, quote=True)}"' if path else match[0]

        markdown = re.sub(
            r'(<img\b[^>]*?\bsrc=")([^"]+)"', rewrite_table_image, markdown
        )
    return re.sub(
        r"((?<!!)\[[^\]]*\]\()([^)]+)(\))",
        rewrite_inline_match,
        markdown,
    )


def _markdown_filename(
    envelope: FetchEnvelope, *, markdown_filename: str | None = None
) -> str:
    requested = normalize_text(markdown_filename)
    if requested:
        requested_path = Path(requested)
        if requested_path.name != requested:
            raise ValueError("markdown_filename must be a file name, not a path.")
        suffix = requested_path.suffix or ".md"
        stem = requested_path.stem if requested_path.suffix else requested_path.name
        return f"{sanitize_filename(stem or 'article')}{suffix}"

    meta = (
        envelope.article.metadata if envelope.article is not None else envelope.metadata
    )
    authors = list(meta.authors) if meta and meta.authors else None
    year = _extract_year(citation_date(meta.publication_dates if meta else []))
    title = meta.title if meta else None
    suffix = "_supplementary" if envelope.target == "supplementary" else ""
    return f"{format_paper_stem(authors, year, title, doi=envelope.doi)}{suffix}.md"


def _extend_envelope_status(
    envelope: FetchEnvelope,
    *,
    warnings: list[str] | None = None,
    events: list[TraceEvent] | None = None,
) -> None:
    extend_unique(envelope.quality.warnings, warnings)
    extend_trace(envelope.trace, events)


def save_markdown_to_disk(
    envelope: FetchEnvelope,
    *,
    output_dir: Path,
    render: RenderOptions,
    markdown_filename: str | None = None,
    request_label: str = "save_markdown",
    overwrite: bool = True,
    commit_guard: Callable[[], None] | None = None,
    write_text: Callable[..., Path] | None = None,
) -> Path | None:
    has_usable_fulltext = bool(
        (
            envelope.target == "supplementary"
            and envelope.supplementary is not None
            and envelope.markdown is not None
        )
        or (
            envelope.quality.content_kind == FULLTEXT
            and envelope.markdown
            and envelope.article
        )
    )
    if not has_usable_fulltext:
        _extend_envelope_status(
            envelope,
            warnings=[
                f"{request_label} was set but full text was not available; nothing written to disk."
            ],
            events=[download_event("markdown_skipped_no_fulltext")],
        )
        return None

    target = output_dir / _markdown_filename(
        envelope, markdown_filename=markdown_filename
    )
    writer = write_text or ArtifactStore.from_download_dir(output_dir).write_text_file
    writer(
        target,
        rewrite_markdown_asset_links(
            envelope.markdown or "", envelope, target_path=target, render=render
        ),
        encoding="utf-8",
        overwrite=overwrite,
        commit_guard=commit_guard,
    )
    label = "supplementary index" if envelope.target == "supplementary" else "full text"
    message = f"Markdown {label} was saved to {target}."
    _extend_envelope_status(
        envelope,
        warnings=[message],
        events=[download_event("markdown", "saved")],
    )
    return target


def build_fetch_envelope(
    article: ArticleModel,
    *,
    modes: set[OutputMode],
    render: RenderOptions,
    trace: list[TraceEvent] | None = None,
    diagnostic_artifacts: list[dict[str, Any]] | None = None,
) -> FetchEnvelope:
    resolved_asset_profile = effective_asset_profile(
        render.asset_profile, source_name=article.source
    )
    markdown = (
        article.to_ai_markdown(
            include_refs=render.include_refs,
            asset_profile=resolved_asset_profile,
            max_tokens=render.max_tokens,
        )
        if "markdown" in modes
        else None
    )
    metadata = article.metadata if "metadata" in modes else None
    diagnostics = dict(article.diagnostics)
    inventory = diagnostics.pop("attached_supplementary", None)
    if inventory is None:
        inventory = diagnostics.pop("springer_supplementary", None)
    envelope = FetchEnvelope(
        doi=article.doi,
        source=public_source_for_article(article),
        acquisition=article.acquisition,
        trace=list(trace or article.trace),
        quality=article.quality,
        diagnostics=diagnostics,
        supplementary=SupplementaryResult(**inventory)
        if inventory is not None
        else None,
        article=article if "article" in modes else None,
        markdown=markdown,
        metadata=metadata,
        diagnostic_artifacts=[dict(item) for item in (diagnostic_artifacts or [])],
    )
    if hasattr(article, "_asset_context"):
        envelope.__dict__["_asset_context"] = article._asset_context
    return envelope

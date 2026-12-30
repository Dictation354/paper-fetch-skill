"""Envelope rendering and article finalization stage."""

from __future__ import annotations

import os
import re
import urllib.parse
from bisect import bisect_right
from collections.abc import Callable, Mapping
from copy import copy
from dataclasses import replace
from html import escape, unescape
from pathlib import Path
from string import ascii_letters, digits
from typing import Any

from ..acquisition import is_pdf_article
from ..artifacts import ArtifactStore
from ..extraction.html.asset_fields import MARKDOWN_ASSET_REFERENCE_FIELDS
from ..formula.validation import capture_formula_diagnostics
from ..markdown.images import render_markdown_image, short_image_alt
from ..models.markdown import (
    MarkdownImageMatch,
    image_reference_basename,
    image_reference_candidates,
    iter_markdown_images,
    markdown_lines,
    replace_markdown_image_url,
    source_image_matches,
)
from ..models.quality import update_formula_fallback_quality
from ..models.render_map import RenderMap
from ..models.schema import (
    TRUNCATION_WARNING,
    ArticleModel,
    Asset,
    FetchEnvelope,
    OutputMode,
    RenderOptions,
)
from ..provider_catalog import default_asset_profile_for_source
from ..publication_dates import citation_date
from ..reason_codes import FULLTEXT, METADATA_ONLY
from ..tracing import (
    TraceEvent,
    download_event,
    extend_trace,
    fallback_event,
)
from ..utils import (
    _extract_year,
    extend_unique,
    format_paper_stem,
    is_http_url,
    normalize_text,
)


def apply_formula_diagnostics(article: ArticleModel) -> None:
    if not is_pdf_article(article):
        losses = article.quality.semantic_losses
        count_before = losses.formula_fallback_count
        capture_formula_diagnostics(losses, count_fallbacks=True)
        if losses.formula_fallback_count > count_before:
            update_formula_fallback_quality(article)


def finalize_article(
    article: ArticleModel,
    *,
    warnings: list[str],
    trace: list[TraceEvent],
) -> ArticleModel:
    extend_unique(article.quality.warnings, warnings)
    article.trace = trace
    return article


def public_source_for_article(article: ArticleModel) -> str:
    if fallback_event(METADATA_ONLY) in article.trace:
        return METADATA_ONLY
    return article.source


def relative_asset_link(
    value: str | None, *, target_path: Path, archive_root: Path | None = None
) -> str | None:
    original = str(value or "").strip()
    if not original or original.startswith(("http://", "https://", "//")):
        return None
    target_dir = target_path.parent.resolve()
    if archive_root is not None:
        source_path = (target_dir / original).resolve()
        if not source_path.is_relative_to(archive_root.resolve()):
            return None
    else:
        source_path = Path(original).expanduser().resolve()
    if not source_path.is_file():
        return None
    relative = Path(os.path.relpath(source_path, start=target_dir))
    return urllib.parse.quote(relative.as_posix(), safe="/._-")


def _asset_field(asset: Any, field: str) -> str | None:
    if isinstance(asset, Mapping):
        return normalize_text(asset.get(field)) or None
    return normalize_text(getattr(asset, field, None)) or None


TABLE_IMAGE = re.compile(r'(<img\b[^>]*?\bsrc=")([^"]+)"')


_AssetLookup = dict[str, tuple[str, Asset] | None]


def _local_asset_lookups(
    article: ArticleModel, *, target_path: Path, archive_root: Path | None
) -> tuple[_AssetLookup, _AssetLookup, _AssetLookup]:
    exact: _AssetLookup = {}
    basenames: _AssetLookup = {}
    original_names: _AssetLookup = {}

    def add(lookup: _AssetLookup, key: str, path: str, asset: Asset) -> None:
        if not key:
            return
        existing = lookup.setdefault(key, (path, asset))
        if existing and existing[0] != path:
            lookup[key] = None  # Ambiguous even if a later asset matches one path.

    for asset in article.assets:
        path = relative_asset_link(
            asset.path, target_path=target_path, archive_root=archive_root
        )
        if path is None:
            continue
        for field in MARKDOWN_ASSET_REFERENCE_FIELDS:
            for candidate in image_reference_candidates(_asset_field(asset, field)):
                add(exact, candidate, path, asset)
                add(basenames, image_reference_basename(candidate), path, asset)

        # Remote links can still match an unambiguous file or original URL
        # when another asset's preview or download alias shares its basename.
        add(original_names, Path(str(asset.path)).name, path, asset)
        if asset.url:
            url_path = urllib.parse.unquote(
                urllib.parse.urlparse(asset.url.strip()).path
            )
            add(original_names, image_reference_basename(url_path), path, asset)

    return exact, basenames, original_names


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


_PERCENT_ESCAPE = re.compile(r"%([0-9a-fA-F]{2})")
_UNRESERVED = frozenset(ascii_letters + digits + "-._~")
_ESCAPE_PREFIX = re.compile(r"\\+$")


def _normalized_image_reference(reference: str) -> str:
    def replace_escape(match: re.Match[str]) -> str:
        character = chr(int(match[1], 16))
        return character if character in _UNRESERVED else match[0].upper()

    return _PERCENT_ESCAPE.sub(replace_escape, reference)


def document_image_matches(
    assets,
    markdown: str,
    *,
    body: Path,
    html_tables: bool,
    archive_root: Path | None = None,
) -> tuple[list[MarkdownImageMatch], dict[int, int | None]]:
    """Disambiguate objects across all sections before changing any destination."""
    descriptors = []
    for asset in assets:
        references = {
            value
            for field in MARKDOWN_ASSET_REFERENCE_FIELDS
            if (value := _asset_field(asset, field))
        }
        if path := relative_asset_link(
            _asset_field(asset, "path"), target_path=body, archive_root=archive_root
        ):
            references.add(path)
        descriptors.append(
            (
                _asset_field(asset, "kind"),
                _asset_field(asset, "heading"),
                _asset_field(asset, "anchor_key"),
                {_normalized_image_reference(ref) for ref in references},
            )
        )
    line_starts = [0, *(match.end() for match in re.finditer("\n", markdown))]
    fenced = {
        line for line, text in markdown_lines(markdown.split("\n")) if text is None
    }
    images = []
    candidates = list(iter_markdown_images(markdown))
    if html_tables:
        candidates.extend(
            MarkdownImageMatch(m.start(), m.end(), "", unescape(m[2]), "", "", m[0])
            for m in TABLE_IMAGE.finditer(markdown)
        )
        candidates.sort(key=lambda image: image.start)
    for image in candidates:
        line = bisect_right(line_starts, image.start)
        if line in fenced:
            continue
        escaped = _ESCAPE_PREFIX.search(markdown, line_starts[line - 1], image.start)
        if escaped is not None and len(escaped[0]) % 2:
            continue
        images.append(image)
    matches = source_image_matches(
        (
            replace(image, url=_normalized_image_reference(image.url))
            for image in images
        ),
        descriptors,
    )
    return images, matches


def rewrite_markdown_asset_links(
    markdown: str,
    envelope: FetchEnvelope,
    *,
    target_path: Path,
    cursors: RenderMap | None = None,
    indexed_assets: list[dict[str, Any]] | None = None,
    archive_root: Path | None = None,
) -> str:
    article = envelope.article
    if envelope.target == "supplementary" and envelope.supplementary is not None:
        from .supplementary import render_supplementary_index

        return render_supplementary_index(
            envelope.supplementary, target_path=target_path, archive_root=archive_root
        )
    if not markdown:
        return markdown
    cursors = cursors or RenderMap()
    assets = (
        indexed_assets
        if indexed_assets is not None
        else (article.assets if article else [])
    )
    images, matches = document_image_matches(
        assets,
        markdown,
        body=target_path,
        html_tables=envelope.source == "rsc_html",
        archive_root=archive_root,
    )
    # Unnumbered summary figures have no bold label to index. Bind the
    # adjacent source caption to the same image before rewriting its URL.
    if indexed_assets and envelope.source in {"science", "pnas"}:
        for image in images:
            if (index := matches.get(image.start)) is None:
                continue
            source = indexed_assets[index]
            caption = source.get("caption")
            if source["kind"] == "figure" and source.get("heading") is None and caption:
                start = image.end
                while start < len(markdown) and markdown[start].isspace():
                    start += 1
                if markdown.startswith(caption, start):
                    cursors.occurrences.append(
                        (start, start + len(caption), index, "caption")
                    )
    if article is None:
        for image in images:
            if (index := matches.get(image.start)) is not None:
                cursors.occurrences.append(
                    (image.start, image.end, index, "inline_media")
                )
        cursors.images = [(start, i) for start, i in matches.items() if i is not None]
        return markdown

    preserve_pdf = is_pdf_article(article)
    exact, basenames, original_names = _local_asset_lookups(
        article, target_path=target_path, archive_root=archive_root
    )
    by_path: dict[str, int | None] = {}
    for i, asset in enumerate(assets):
        if local := _asset_field(asset, "path"):
            by_path[local] = None if local in by_path else i

    def local_image(destination: str) -> tuple[str | None, Asset | None]:
        candidates = image_reference_candidates(destination)
        for candidate in candidates:
            if match := exact.get(candidate):
                return match
        for candidate in candidates:
            if match := basenames.get(image_reference_basename(candidate)):
                return match
        if match := original_names.get(_remote_asset_basename(destination) or ""):
            return match
        return relative_asset_link(
            destination, target_path=target_path, archive_root=archive_root
        ), None

    def rewrite_inline_match(match: re.Match[str]) -> str:
        prefix = match.group(1)
        destination = match.group(2)
        relative_path = relative_asset_link(
            destination, target_path=target_path, archive_root=archive_root
        )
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

    def rewrite_image(image: MarkdownImageMatch) -> str:
        destination = normalize_text(image.url).strip("<>")
        asset = None
        if not preserve_pdf and image.start in matches:
            index = matches[image.start]
            if index is None:
                return image.text
            asset = assets[index]

        path = (
            relative_asset_link(
                _asset_field(asset, "path"),
                target_path=target_path,
                archive_root=archive_root,
            )
            if asset is not None
            else None
        )
        if not path:
            if is_http_url(destination) and (
                asset is not None or article.source == "plos_xml"
            ):
                return image.text
            path, asset = local_image(destination)
            if asset and asset.path and image.start not in matches:
                matches[image.start] = by_path.get(asset.path)
        if image.text.startswith("<img"):
            # Merged table cells retain their HTML and their original alt text.
            if not path:
                return image.text
            prefix = image.text[: image.text.rindex('"', 0, -1) + 1]
            return f'{prefix}{escape(path, quote=True)}"'
        if not path:
            if preserve_pdf:
                return image.text
            remote_path = _publisher_root_relative_asset_link(
                destination, article=article
            )
            return (
                replace_markdown_image_url(image, remote_path)
                if remote_path
                else image.text
            )
        if asset is None or preserve_pdf:
            return replace_markdown_image_url(image, path)
        return _render_asset_markdown_image(
            asset, fallback_alt=image.alt, relative_path=path, title=image.title
        )

    edits: list[tuple[int, int, int]] = []

    parts: list[str] = []
    pos = 0
    for image in images:
        value = rewrite_image(image)
        if (index := matches.get(image.start)) is not None:
            cursors.occurrences.append((image.start, image.end, index, "inline_media"))
        parts.extend((markdown[pos : image.start], value))
        if len(value) != image.end - image.start:
            edits.append((image.start, image.end, len(value)))
        pos = image.end
    parts.append(markdown[pos:])
    markdown = "".join(parts)
    cursors.images = [
        (start, i) for start, i in sorted(matches.items()) if i is not None
    ]
    cursors.apply(edits)
    return cursors.sub(
        re.compile(r"((?<!!)\[[^\]]*\]\()([^)]+)(\))"),
        rewrite_inline_match,
        markdown,
    )


def _markdown_filename(envelope: FetchEnvelope) -> str:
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
    request_label: str = "save_markdown",
    archive_root: Path | None = None,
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

    target = output_dir / _markdown_filename(envelope)
    writer = write_text or ArtifactStore.from_download_dir(output_dir).write_text_file
    writer(
        target,
        rewrite_markdown_asset_links(
            envelope.markdown or "",
            envelope,
            target_path=target,
            archive_root=archive_root,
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
    diagnostic_artifacts: list[dict[str, Any]] | None = None,
) -> FetchEnvelope:
    resolved_asset_profile = render.asset_profile or default_asset_profile_for_source(
        article.source
    )
    markdown = None
    truncated = False
    cursors = RenderMap()
    if "markdown" in modes:
        markdown, truncated = article._render_markdown(
            include_refs=render.include_refs,
            asset_profile=resolved_asset_profile,
            max_tokens=render.max_tokens,
            cursors=cursors,
        )
    if truncated or TRUNCATION_WARNING in article.quality.warnings:
        # The envelope and its article share quality, but the budget belongs to this output.
        warnings = [w for w in article.quality.warnings if w != TRUNCATION_WARNING]
        if truncated:
            warnings.append(TRUNCATION_WARNING)
        article = copy(article)
        article.quality = copy(article.quality)
        article.quality.warnings = warnings
    metadata = article.metadata if "metadata" in modes else None
    envelope = FetchEnvelope(
        doi=article.doi,
        source=public_source_for_article(article),
        acquisition=article.acquisition,
        trace=list(article.trace),
        quality=article.quality,
        diagnostics=article.diagnostics,
        article=article if "article" in modes else None,
        markdown=markdown,
        metadata=metadata,
        diagnostic_artifacts=[dict(item) for item in (diagnostic_artifacts or [])],
    )
    if not is_pdf_article(article):
        envelope.__dict__["_render_sections"] = cursors.sections
    if snapshot := getattr(article, "_source_snapshot", None):
        envelope.__dict__["_source_snapshot"] = snapshot
    if hasattr(article, "_asset_context"):
        envelope.__dict__["_asset_context"] = article._asset_context
    return envelope

"""Envelope rendering and article finalization stage."""

from __future__ import annotations

import os
import re
import urllib.parse
from collections.abc import Callable, Mapping
from copy import copy
from html import escape, unescape
from pathlib import Path
from typing import Any

from ..acquisition import is_pdf_article
from ..artifacts import ArtifactStore
from ..extraction.html.asset_fields import MARKDOWN_ASSET_REFERENCE_FIELDS
from ..markdown.images import render_markdown_image, short_image_alt
from ..models.markdown import (
    image_reference_basename,
    image_reference_candidates,
    replace_markdown_image_url,
    replace_markdown_images,
)
from ..models.schema import (
    TRUNCATION_WARNING,
    ArticleModel,
    Asset,
    FetchEnvelope,
    OutputMode,
    RenderOptions,
    SupplementaryResult,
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


def _asset_field(asset: Any, field: str) -> str | None:
    if isinstance(asset, Mapping):
        return normalize_text(asset.get(field)) or None
    return normalize_text(getattr(asset, field, None)) or None


_AssetLookup = dict[str, tuple[str, Asset] | None]


def _local_asset_lookups(
    article: ArticleModel, *, target_path: Path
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
        path = relative_asset_link(asset.path, target_path=target_path)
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


def rewrite_markdown_asset_links(
    markdown: str,
    envelope: FetchEnvelope,
    *,
    target_path: Path,
) -> str:
    article = envelope.article
    if not markdown or article is None:
        return markdown

    preserve_pdf = is_pdf_article(article)
    exact, basenames, original_names = _local_asset_lookups(
        article, target_path=target_path
    )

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
        return relative_asset_link(destination, target_path=target_path), None

    def rewrite_inline_match(match: re.Match[str]) -> str:
        prefix = match.group(1)
        destination = match.group(2)
        relative_path = relative_asset_link(destination, target_path=target_path)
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
            envelope.markdown or "", envelope, target_path=target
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
    resolved_asset_profile = render.asset_profile or default_asset_profile_for_source(
        article.source
    )
    markdown = None
    truncated = False
    if "markdown" in modes:
        markdown, truncated = article._render_markdown(
            include_refs=render.include_refs,
            asset_profile=resolved_asset_profile,
            max_tokens=render.max_tokens,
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

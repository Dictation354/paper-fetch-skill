"""Shared PDF validation and Markdown conversion helpers."""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.parse
from collections.abc import Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from cachetools import LRUCache
from rapidfuzz.fuzz import partial_ratio

from ..acquisition import PDF_RENDER_REVISION
from ..artifacts import ArtifactStore
from ..common_patterns import WORD_TOKEN_PATTERN
from ..config import optional_resource_limit
from ..http import PDF_ACCEPT_HEADER, RequestCancelledError, is_pdf_content_type
from ..models.markdown import replace_markdown_image_url, replace_markdown_images
from ..pdf_file import PdfFile
from ..pdf_limits import pdf_max_bytes
from ..publisher_identity import extract_doi, validate_extracted_identity
from ..quality.access_boundary import raise_for_paywall
from ..runtime import RuntimeContext
from ..utils import normalize_text, sanitize_filename
from ._pdf_document import non_article_pdf_reason

PdfAssetProfile = Literal["none", "body", "all"]


@dataclass(frozen=True)
class _PdfFetchData:
    source_url: str
    final_url: str
    pdf_source: bytes | PdfFile
    markdown_text: str
    suggested_filename: str | None = None
    assets: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    diagnostics: dict[str, Any] = field(default_factory=dict)


class PdfFetchResult(_PdfFetchData):
    def __init__(self, *args: Any, pdf_bytes: bytes | None = None, **kwargs: Any):
        if pdf_bytes is not None:
            kwargs["pdf_source"] = pdf_bytes
        super().__init__(*args, **kwargs)

    @property
    def pdf_bytes(self) -> bytes:
        if isinstance(self.pdf_source, PdfFile):
            return self.pdf_source.path.read_bytes()
        return self.pdf_source


def pdf_fetch_result_assets(pdf_result: Any) -> list[dict[str, Any]]:
    assets = getattr(pdf_result, "assets", None)
    if assets is None or isinstance(assets, Mapping | str | bytes | bytearray):
        return []
    try:
        return [dict(item) for item in assets if isinstance(item, Mapping)]
    except TypeError:
        return []


def pdf_fetch_result_timings(pdf_result: PdfFetchResult) -> dict[str, Any]:
    diagnostics = getattr(pdf_result, "diagnostics", None)
    if not isinstance(diagnostics, Mapping):
        return {}
    return {
        key: diagnostics[key]
        for key in ("download_ms", "conversion_ms", "pdf_markdown_cache")
        if key in diagnostics
    }


def pdf_fetch_result_warnings(pdf_result: Any) -> list[str]:
    warnings = getattr(pdf_result, "warnings", None)
    if warnings is None or isinstance(warnings, str | bytes | bytearray):
        return []
    if not isinstance(warnings, Sequence):
        return []
    return [str(item) for item in warnings if str(item).strip()]


class PdfFetchFailure(Exception):
    def __init__(
        self, kind: str, message: str, *, details: Mapping[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.details = dict(details or {})


_CONTENT_DISPOSITION_FILENAME_PATTERN = re.compile(
    r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', flags=re.IGNORECASE
)
_PDF_MARKDOWN_WORD_PATTERN = WORD_TOKEN_PATTERN
# IEEE PDF cover/license pages are the common failure mode this guard was
# calibrated against; keep the marker name provider-specific so callers do not
# treat it as a generic publisher-license classifier.
_IEEE_PDF_LICENSE_MARKERS = (
    "authorized licensed use limited to",
    "restrictions apply",
    "downloaded on",
    "from ieee xplore",
    "personal use is permitted",
)
_MIN_USABLE_PDF_MARKDOWN_WORDS = 250
_MIN_TRANSPARENT_TEXT_WORDS = 500
_TRANSPARENT_FALLBACK_WORD_FACTOR = 3
PDF_ONLY_MARKDOWN_WARNING = "PDF was downloaded but Markdown extraction was not usable."
PDF_MAX_PAGES_ENV_VAR = "PAPER_FETCH_PDF_MAX_PAGES"
PDF_MARKDOWN_CACHE_SIZE_ENV_VAR = "PAPER_FETCH_PDF_MARKDOWN_CACHE_SIZE"
DEFAULT_PDF_CONVERSION_TIMEOUT = 240
_conversion_request: ContextVar[tuple[float, RuntimeContext | None] | None] = (
    ContextVar("pdf_conversion_request", default=None)
)
DEFAULT_PDF_MARKDOWN_CACHE_SIZE = 16
_PDF_MARKDOWN_RENDER_CACHE: (
    LRUCache[tuple[str, str], PdfMarkdownRenderResult] | None
) = None
_PDF_MARKDOWN_RENDER_CACHE_LOCK = threading.RLock()


@dataclass(frozen=True)
class _PdfMarkdownQuality:
    word_count: int
    license_word_count: int
    license_only: bool
    has_text: bool

    @property
    def is_usable(self) -> bool:
        return (
            self.word_count >= _MIN_USABLE_PDF_MARKDOWN_WORDS and not self.license_only
        )


@dataclass(frozen=True)
class _PdfTextLayerStats:
    raw_words: int
    visible_words: int
    transparent_words: int


@dataclass(frozen=True)
class PdfMarkdownRenderResult:
    markdown_text: str
    assets: list[dict[str, Any]] = field(default_factory=list)
    conversion_ms: float = 0


def _pdf_markdown_cache_size() -> int:
    value = normalize_text(os.environ.get(PDF_MARKDOWN_CACHE_SIZE_ENV_VAR))
    if not value:
        return DEFAULT_PDF_MARKDOWN_CACHE_SIZE
    try:
        parsed = int(value)
    except ValueError:
        return DEFAULT_PDF_MARKDOWN_CACHE_SIZE
    return max(0, parsed)


def _pdf_markdown_render_cache() -> (
    LRUCache[tuple[str, str], PdfMarkdownRenderResult] | None
):
    size = _pdf_markdown_cache_size()
    if size <= 0:
        return None
    with _PDF_MARKDOWN_RENDER_CACHE_LOCK:
        global _PDF_MARKDOWN_RENDER_CACHE
        if (
            _PDF_MARKDOWN_RENDER_CACHE is None
            or _PDF_MARKDOWN_RENDER_CACHE.maxsize != size
        ):
            _PDF_MARKDOWN_RENDER_CACHE = LRUCache(maxsize=size)
        return _PDF_MARKDOWN_RENDER_CACHE


def _clear_pdf_markdown_render_cache() -> None:
    with _PDF_MARKDOWN_RENDER_CACHE_LOCK:
        global _PDF_MARKDOWN_RENDER_CACHE
        _PDF_MARKDOWN_RENDER_CACHE = None


def _copy_pdf_markdown_render_result(
    result: PdfMarkdownRenderResult,
) -> PdfMarkdownRenderResult:
    return PdfMarkdownRenderResult(
        markdown_text=result.markdown_text,
        assets=[dict(item) for item in result.assets],
    )


def _pdf_page_count(pdf_path: Path) -> int | None:
    try:
        import pymupdf
    except Exception:
        return None
    try:
        with pymupdf.open(str(pdf_path)) as document:
            page_count = getattr(document, "page_count", None)
            if page_count is None:
                page_count = len(document)
            return int(page_count)
    except Exception:
        return None


def _pdf_identity_evidence(pdf_path: Path) -> dict[str, Any]:
    """Read bounded Info/XMP and first-page text identity evidence."""

    try:
        import pymupdf
    except Exception:
        return {}
    try:
        with pymupdf.open(str(pdf_path)) as document:
            metadata = getattr(document, "metadata", None)
            metadata_mapping = metadata if isinstance(metadata, Mapping) else {}
            title = normalize_text(str(metadata_mapping.get("title") or ""))
            metadata_text = "\n".join(
                normalize_text(str(metadata_mapping.get(key) or ""))
                for key in ("title", "subject", "keywords", "author")
            )
            page_texts: list[str] = []
            for page_index in range(min(3, int(getattr(document, "page_count", 0)))):
                page_texts.append(
                    normalize_text(str(document[page_index].get_text("text") or ""))
                )
            first_pages_text = "\n".join(page_texts)[:100_000]
    except Exception:
        return {}
    response_doi = extract_doi(metadata_text) or extract_doi(first_pages_text)
    if not title and first_pages_text:
        title = next(
            (
                line
                for line in first_pages_text.splitlines()
                if 8 <= len(normalize_text(line)) <= 500
            ),
            "",
        )
    return {
        key: value
        for key, value in {
            "doi": response_doi,
            "title": title or None,
            "authors": [
                part.strip()
                for part in re.split(r";|,", str(metadata_mapping.get("author") or ""))
                if part.strip()
            ],
            "opening_text": first_pages_text[:8000],
            "method": (
                "pdf_metadata_or_first_pages"
                if response_doi or title
                else "pdf_no_identity_evidence"
            ),
        }.items()
        if value
    }


def _cacheable_pdf_markdown_key(
    *,
    pdf_sha256: str,
    asset_profile: PdfAssetProfile,
    asset_output_dir: Path | None,
) -> tuple[str, str] | None:
    if _pdf_image_dir(asset_output_dir, asset_profile) is not None:
        return None
    return (f"converter_verbatim_v{PDF_RENDER_REVISION}:no_image_dir", pdf_sha256)


def _render_pdf_markdown_result_with_cache(
    pdf_path: Path,
    *,
    pdf_sha256: str,
    asset_profile: PdfAssetProfile,
    asset_output_dir: Path | None,
    source_url: str | None,
) -> tuple[PdfMarkdownRenderResult, str]:
    cache_key = _cacheable_pdf_markdown_key(
        pdf_sha256=pdf_sha256,
        asset_profile=asset_profile,
        asset_output_dir=asset_output_dir,
    )
    cache = _pdf_markdown_render_cache() if cache_key is not None else None
    if cache is not None and cache_key is not None:
        with _PDF_MARKDOWN_RENDER_CACHE_LOCK:
            cached = cache.get(cache_key)
        if cached is not None:
            return _copy_pdf_markdown_render_result(cached), "hit"

    started_at = time.perf_counter_ns()
    result = render_pdf_markdown_result(
        pdf_path,
        asset_profile=asset_profile,
        asset_output_dir=asset_output_dir,
        source_url=source_url,
    )
    conversion_ms = round((time.perf_counter_ns() - started_at) / 1_000_000, 3)
    if cache is not None and cache_key is not None:
        with _PDF_MARKDOWN_RENDER_CACHE_LOCK:
            cache[cache_key] = _copy_pdf_markdown_render_result(result)
        return replace(result, conversion_ms=conversion_ms), "miss"
    return replace(result, conversion_ms=conversion_ms), "disabled"


def filename_from_headers(headers: Mapping[str, str] | None) -> str | None:
    content_disposition = str((headers or {}).get("content-disposition") or "")
    if not content_disposition:
        return None
    match = _CONTENT_DISPOSITION_FILENAME_PATTERN.search(content_disposition)
    if not match:
        return None
    return normalize_text(match.group(1)) or None


def default_pdf_headers(
    user_agent: str, *, referer: str | None = None
) -> dict[str, str]:
    headers = {
        "Accept": PDF_ACCEPT_HEADER,
        "User-Agent": user_agent,
    }
    if referer:
        headers["Referer"] = referer
    return headers


def pdf_asset_profile_from_context(
    context: Any | None,
    default: PdfAssetProfile = "none",
) -> PdfAssetProfile:
    value = normalize_text(getattr(context, "asset_profile", default)).lower()
    if value in {"body", "all"}:
        return value  # type: ignore[return-value]
    return "none"


def pdf_asset_output_dir(
    context: Any | None,
    *,
    asset_profile: PdfAssetProfile | None = None,
    doi: str | None = None,
) -> Path | None:
    effective_profile = asset_profile or pdf_asset_profile_from_context(context)
    if effective_profile == "none":
        return None
    normalized_doi = normalize_text(doi)
    artifact_store = getattr(context, "artifact_store", None)
    if artifact_store is not None:
        output_dir = getattr(artifact_store, "asset_download_dir", None)
        if output_dir is None:
            return None
        output_path = Path(output_dir)
        if normalized_doi:
            return output_path / f"{sanitize_filename(normalized_doi)}_assets"
        return output_path
    output_dir = getattr(context, "download_dir", None)
    if output_dir is None:
        return None
    output_path = Path(output_dir)
    if normalized_doi:
        return output_path / f"{sanitize_filename(normalized_doi)}_assets"
    return output_path


def _pdf_word_count(text: str) -> int:
    return len(_PDF_MARKDOWN_WORD_PATTERN.findall(normalize_text(text)))


def _pdf_markdown_quality(markdown_text: str) -> _PdfMarkdownQuality:
    normalized = normalize_text(markdown_text)
    word_count = _pdf_word_count(normalized)
    lines = [line for line in normalized.splitlines() if normalize_text(line)]
    license_word_count = 0
    for line in lines:
        normalized_line = normalize_text(line).lower()
        if any(marker in normalized_line for marker in _IEEE_PDF_LICENSE_MARKERS):
            license_word_count += _pdf_word_count(line)
    license_only = license_word_count > 0 and (
        word_count < _MIN_USABLE_PDF_MARKDOWN_WORDS
        or license_word_count >= max(20, int(word_count * 0.6))
    )
    return _PdfMarkdownQuality(
        word_count=word_count,
        license_word_count=license_word_count,
        license_only=license_only,
        has_text=bool(normalized),
    )


@functools.cache
def _prepare_tessdata_environment() -> str | None:
    """Resolve tessdata with a byte-mode subprocess, avoiding global monkeypatches."""

    configured = normalize_text(os.environ.get("TESSDATA_PREFIX"))
    if configured:
        return configured
    try:
        completed = subprocess.run(
            ["tesseract", "--list-langs"],
            capture_output=True,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.SubprocessError):
        return None
    output = "\n".join(
        value
        for value in (completed.stdout, completed.stderr)
        if isinstance(value, str)
    )
    match = re.search(r'List of available languages in "([^"]+)"', output)
    if match is None:
        return None
    tessdata = normalize_text(match.group(1))
    if not tessdata or not Path(tessdata).is_dir():
        return None
    os.environ.setdefault("TESSDATA_PREFIX", tessdata)
    return tessdata


def _call_pdf_renderer_with_tessdata_retry(
    renderer: Any,
    *args: Any,
    **kwargs: Any,
) -> Any:
    """Retry the upstream renderer after safe tessdata discovery when decoding fails."""

    try:
        return renderer(*args, **kwargs)
    except UnicodeDecodeError:
        _prepare_tessdata_environment()
        return renderer(*args, **kwargs)


def _render_default_pdf_markdown_in_process(
    pdf_path: Path, *, image_dir: Path | None = None
) -> str:
    try:
        import pymupdf4llm
    except (
        Exception
    ) as exc:  # pragma: no cover - exercised by missing dependency integration tests
        raise PdfFetchFailure(
            "missing_pymupdf4llm",
            "pymupdf4llm is not installed; cannot use PDF fallback.",
        ) from exc
    kwargs: dict[str, Any] = {}
    if image_dir is not None:
        image_dir.mkdir(parents=True, exist_ok=True)
        kwargs.update(
            {
                "write_images": True,
                "image_path": str(image_dir),
            }
        )
    return str(
        _call_pdf_renderer_with_tessdata_retry(
            pymupdf4llm.to_markdown,
            str(pdf_path),
            **kwargs,
        )
        or ""
    )


def _render_transparent_pdf_markdown_in_process(pdf_path: Path) -> str:
    try:
        from pymupdf4llm.helpers import pymupdf_rag
    except (
        Exception
    ) as exc:  # pragma: no cover - exercised by missing dependency integration tests
        raise PdfFetchFailure(
            "missing_pymupdf4llm",
            "pymupdf4llm is not installed; cannot use PDF fallback.",
        ) from exc
    return str(
        _call_pdf_renderer_with_tessdata_retry(
            pymupdf_rag.to_markdown,
            str(pdf_path),
            ignore_alpha=True,
            hdr_info=False,
        )
        or ""
    )


def _pdf_text_layer_stats(pdf_path: Path) -> _PdfTextLayerStats:
    try:
        import pymupdf
    except Exception:
        return _PdfTextLayerStats(raw_words=0, visible_words=0, transparent_words=0)

    raw_words = 0
    transparent_words = 0
    try:
        with pymupdf.open(str(pdf_path)) as document:
            for page in document:
                text_dict = page.get_text("dict")
                for block in text_dict.get("blocks", []):
                    if block.get("type") != 0:
                        continue
                    for line in block.get("lines", []):
                        for span in line.get("spans", []):
                            span_words = _pdf_word_count(str(span.get("text") or ""))
                            raw_words += span_words
                            alpha_value = span.get("alpha", 255)
                            if alpha_value is None:
                                alpha_value = 255
                            if int(alpha_value) == 0:
                                transparent_words += span_words
    except Exception:
        return _PdfTextLayerStats(raw_words=0, visible_words=0, transparent_words=0)
    return _PdfTextLayerStats(
        raw_words=raw_words,
        visible_words=max(0, raw_words - transparent_words),
        transparent_words=transparent_words,
    )


def _should_try_transparent_pdf_fallback(
    *,
    default_quality: _PdfMarkdownQuality,
    text_layer_stats: _PdfTextLayerStats,
) -> bool:
    if default_quality.is_usable:
        return False
    return (
        text_layer_stats.transparent_words >= _MIN_TRANSPARENT_TEXT_WORDS
        and text_layer_stats.raw_words
        >= default_quality.word_count * _TRANSPARENT_FALLBACK_WORD_FACTOR
    )


def _insufficient_pdf_markdown_failure(
    *,
    default_quality: _PdfMarkdownQuality,
    text_layer_stats: _PdfTextLayerStats,
    legacy_quality: _PdfMarkdownQuality | None = None,
) -> PdfFetchFailure:
    details: dict[str, Any] = {
        "default_words": default_quality.word_count,
        "default_license_words": default_quality.license_word_count,
        "default_license_only": default_quality.license_only,
        "raw_words": text_layer_stats.raw_words,
        "visible_words": text_layer_stats.visible_words,
        "transparent_words": text_layer_stats.transparent_words,
    }
    if legacy_quality is not None:
        details.update(
            {
                "legacy_words": legacy_quality.word_count,
                "legacy_license_words": legacy_quality.license_word_count,
                "legacy_license_only": legacy_quality.license_only,
            }
        )
    return PdfFetchFailure(
        "insufficient_pdf_markdown",
        "PDF fallback produced insufficient Markdown.",
        details=details,
    )


def _pdf_image_dir(
    asset_output_dir: Path | None, asset_profile: PdfAssetProfile
) -> Path | None:
    if asset_profile == "none" or asset_output_dir is None:
        return None
    if asset_output_dir.name == "body_assets" or asset_output_dir.name.endswith(
        "_assets"
    ):
        return asset_output_dir
    return asset_output_dir / "body_assets"


def _pdf_image_relative_url(path: Path, image_dir: Path) -> str:
    prefix = normalize_text(image_dir.name) or "assets"
    return f"{prefix}/{path.name}"


def _resolve_pdf_image_reference(image_url: str, image_dir: Path) -> Path | None:
    normalized = normalize_text(image_url)
    if not normalized:
        return None
    parsed = urllib.parse.urlparse(normalized)
    if parsed.scheme in {"http", "https", "data"}:
        return None
    raw_path = urllib.parse.unquote(parsed.path or normalized)
    candidate = Path(raw_path)
    candidates: list[Path] = []
    if candidate.is_absolute():
        candidates.append(candidate)
    else:
        candidates.extend(
            [
                Path.cwd() / candidate,
                image_dir / candidate.name,
            ]
        )
    image_dir_resolved = image_dir.resolve()
    for item in candidates:
        try:
            resolved = item.resolve()
        except OSError:
            continue
        if not resolved.is_file():
            continue
        try:
            resolved.relative_to(image_dir_resolved)
        except ValueError:
            continue
        return resolved
    return None


def _pdf_image_asset(
    *,
    path: Path,
    image_dir: Path,
    heading: str,
    source_url: str | None,
) -> dict[str, Any]:
    relative_url = _pdf_image_relative_url(path, image_dir)
    asset: dict[str, Any] = {
        "kind": "pdf_extracted_image",
        "heading": heading,
        "caption_bound": False,
        "url": relative_url,
        "path": str(path),
        "section": "body",
        "render_state": "inline",
        "download_tier": "full_size",
        "download_url": relative_url,
        "content_type": _content_type_from_image_path(path),
    }
    if source_url:
        asset["source_url"] = source_url
    with contextlib.suppress(OSError):
        asset["downloaded_bytes"] = path.stat().st_size
    return asset


def _content_type_from_image_path(path: Path) -> str | None:
    suffix = path.suffix.lower()
    if suffix == ".png":
        return "image/png"
    if suffix in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if suffix == ".gif":
        return "image/gif"
    if suffix == ".webp":
        return "image/webp"
    return None


def _normalize_pdf_markdown_image_assets(
    markdown_text: str,
    *,
    image_dir: Path | None,
    source_url: str | None,
) -> PdfMarkdownRenderResult:
    if image_dir is None or not markdown_text:
        return PdfMarkdownRenderResult(markdown_text=markdown_text, assets=[])

    assets: list[dict[str, Any]] = []
    seen_paths: set[Path] = set()

    def replace_image(image) -> str:
        path = _resolve_pdf_image_reference(image.url, image_dir)
        if path is None:
            return image.text
        heading = image.alt
        if path not in seen_paths:
            seen_paths.add(path)
            assets.append(
                _pdf_image_asset(
                    path=path,
                    image_dir=image_dir,
                    heading=heading,
                    source_url=source_url,
                )
            )
            assets[-1].update(source_alt=image.alt, export_order=len(assets))
        return replace_markdown_image_url(
            image, _pdf_image_relative_url(path, image_dir)
        )

    rewritten = replace_markdown_images(markdown_text, replace_image)
    return PdfMarkdownRenderResult(markdown_text=rewritten, assets=assets)


def render_pdf_markdown_result(
    pdf_path: Path,
    *,
    asset_profile: PdfAssetProfile = "none",
    asset_output_dir: Path | None = None,
    source_url: str | None = None,
) -> PdfMarkdownRenderResult:
    image_dir = _pdf_image_dir(asset_output_dir, asset_profile)
    default_markdown = _render_default_pdf_markdown(pdf_path, image_dir=image_dir)
    default_render = _normalize_pdf_markdown_image_assets(
        default_markdown,
        image_dir=image_dir,
        source_url=source_url,
    )
    default_quality = _pdf_markdown_quality(default_markdown)
    if default_quality.is_usable:
        return default_render

    text_layer_stats = _pdf_text_layer_stats(pdf_path)
    if _should_try_transparent_pdf_fallback(
        default_quality=default_quality,
        text_layer_stats=text_layer_stats,
    ):
        legacy_markdown = _render_transparent_pdf_markdown(pdf_path)
        legacy_quality = _pdf_markdown_quality(legacy_markdown)
        min_legacy_words = max(
            _MIN_USABLE_PDF_MARKDOWN_WORDS,
            default_quality.word_count * _TRANSPARENT_FALLBACK_WORD_FACTOR,
        )
        if (
            legacy_quality.word_count >= min_legacy_words
            and not legacy_quality.license_only
        ):
            return PdfMarkdownRenderResult(markdown_text=legacy_markdown, assets=[])
        raise _insufficient_pdf_markdown_failure(
            default_quality=default_quality,
            text_layer_stats=text_layer_stats,
            legacy_quality=legacy_quality,
        )

    if not default_quality.has_text:
        return default_render
    raise _insufficient_pdf_markdown_failure(
        default_quality=default_quality,
        text_layer_stats=text_layer_stats,
    )


def looks_like_pdf_payload(
    content_type: str | None, payload: bytes, final_url: str | None = None
) -> bool:
    normalized_content_type = normalize_text(content_type).lower()
    normalized_final_url = normalize_text(final_url).lower()
    return (
        payload.startswith(b"%PDF-")
        or is_pdf_content_type(normalized_content_type)
        or normalized_final_url.endswith(".pdf")
    )


def _normalized_response_headers(response: Mapping[str, Any]) -> dict[str, str]:
    return {
        str(key).lower(): str(value)
        for key, value in (response.get("headers") or {}).items()
    }


def pdf_fetch_result_from_response(
    response: Mapping[str, Any],
    *,
    artifact_dir: Path | None,
    asset_profile: PdfAssetProfile = "none",
    asset_output_dir: Path | None = None,
    allow_pdf_only: bool = False,
    source_url: str,
    not_pdf_message: str,
    final_url: str | None = None,
    expected_identity: Mapping[str, Any] | None = None,
    context: RuntimeContext | None = None,
    deadline: float | None = None,
) -> PdfFetchResult:
    response_headers = _normalized_response_headers(response)
    resolved_final_url = (
        normalize_text(str(final_url or response.get("url") or source_url))
        or source_url
    )
    try:
        status = int(response.get("status_code") or 0) or None
    except (TypeError, ValueError):
        status = None
    raw_body = response.get("body", b"")
    pdf_bytes = bytes(raw_body) if isinstance(raw_body, (bytes, bytearray)) else b""
    content_type = str(response_headers.get("content-type") or "")
    if not pdf_bytes.startswith(b"%PDF-"):
        raise_for_paywall(
            pdf_bytes, metadata=expected_identity, source_url=resolved_final_url
        )
    if not isinstance(raw_body, (bytes, bytearray)) or not looks_like_pdf_payload(
        content_type,
        pdf_bytes,
        resolved_final_url,
    ):
        raise PdfFetchFailure(
            "downloaded_file_not_pdf",
            not_pdf_message,
            details={
                "source_url": source_url,
                "final_url": resolved_final_url,
                "status": status,
                "content_type": content_type or None,
            },
        )

    return pdf_fetch_result_from_bytes(
        artifact_dir=artifact_dir,
        asset_profile=asset_profile,
        asset_output_dir=asset_output_dir,
        source_url=source_url,
        final_url=resolved_final_url,
        pdf_bytes=response.get("pdf_file") or pdf_bytes,
        context=context,
        deadline=deadline,
        bytes_transport="http",
        suggested_filename=filename_from_headers(response_headers),
        allow_pdf_only=allow_pdf_only,
        expected_identity=expected_identity,
    )


def _stable_pdf_filename(
    *,
    source_url: str,
    final_url: str,
    suggested_filename: str | None,
) -> str:
    candidates = [suggested_filename, final_url, source_url]
    stem = ""
    for candidate in candidates:
        normalized = normalize_text(candidate)
        if not normalized:
            continue
        parsed = urllib.parse.urlparse(normalized)
        raw_name = urllib.parse.unquote(Path(parsed.path or normalized).name)
        raw_stem = Path(raw_name).stem if raw_name else ""
        raw_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_stem).strip("._-")
        if raw_stem:
            stem = raw_stem[:80]
            break
    digest_source = (
        normalize_text(final_url) or normalize_text(source_url) or stem or "pdf"
    )
    digest = hashlib.sha1(digest_source.encode("utf-8", errors="ignore")).hexdigest()[
        :10
    ]
    return f"{stem or 'downloaded'}-{digest}.pdf"


def pdf_fetch_result_from_bytes(
    *,
    artifact_dir: Path | None,
    asset_profile: PdfAssetProfile = "none",
    asset_output_dir: Path | None = None,
    allow_pdf_only: bool = False,
    source_url: str,
    final_url: str,
    pdf_bytes: bytes | PdfFile,
    bytes_transport: Literal["http", "browser_response", "browser_download"]
    | None = None,
    suggested_filename: str | None = None,
    expected_identity: Mapping[str, Any] | None = None,
    context: RuntimeContext | None = None,
    deadline: float | None = None,
) -> PdfFetchResult:
    source = pdf_bytes if isinstance(pdf_bytes, PdfFile) else PdfFile()
    try:
        if context is not None:
            context.raise_if_cancelled()
            if deadline is None:
                deadline = context.deadline_monotonic
        if isinstance(pdf_bytes, PdfFile):
            pdf_size = pdf_bytes.path.stat().st_size
            signature = pdf_bytes.prefix(5)
            digest = hashlib.sha256()
            with pdf_bytes.path.open("rb") as stream:
                while block := stream.read(1024 * 1024):
                    if context is not None:
                        context.raise_if_cancelled()
                    digest.update(block)
            pdf_sha256 = digest.hexdigest()
        else:
            pdf_size = len(pdf_bytes)
            signature = pdf_bytes[:5]
            pdf_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
        document_role = non_article_pdf_reason(source_url) or non_article_pdf_reason(
            final_url
        )
        if document_role:
            raise PdfFetchFailure(
                document_role,
                "PDF fallback returned a preview or supplementary file, not the full article.",
                details={
                    "source_url": source_url,
                    "final_url": final_url,
                    "bytes_transport": bytes_transport,
                    "pdf_sha256": pdf_sha256,
                },
            )
        env = context.env if context is not None else None
        max_bytes = pdf_max_bytes(env)
        if max_bytes is not None and pdf_size > max_bytes:
            raise PdfFetchFailure(
                "pdf_too_large",
                "PDF fallback downloaded a PDF larger than the configured limit.",
                details={
                    "source_url": source_url,
                    "final_url": final_url,
                    "pdf_bytes": pdf_size,
                    "max_pdf_bytes": max_bytes,
                    "pdf_sha256": pdf_sha256,
                },
            )

        pdf_path = source.path.parent / _stable_pdf_filename(
            source_url=source_url,
            final_url=final_url,
            suggested_filename=suggested_filename,
        )
        if isinstance(pdf_bytes, bytes):
            pdf_path.write_bytes(pdf_bytes)
        else:
            source.path.rename(pdf_path)
        source.path = pdf_path
        if signature != b"%PDF-":
            raise PdfFetchFailure(
                "downloaded_file_not_pdf",
                "PDF fallback did not produce a PDF file.",
                details={
                    "source_url": source_url,
                    "suggested_filename": suggested_filename,
                },
            )

        page_count = _pdf_page_count(pdf_path)
        if page_count is None or page_count <= 0:
            raise PdfFetchFailure(
                "invalid_pdf_structure",
                "PDF fallback payload could not be parsed as a non-empty PDF document.",
                details={
                    "source_url": source_url,
                    "final_url": final_url,
                    "pdf_bytes": pdf_size,
                    "pdf_sha256": pdf_sha256,
                },
            )
        max_pages = optional_resource_limit(PDF_MAX_PAGES_ENV_VAR, env)
        if max_pages is not None and page_count > max_pages:
            raise PdfFetchFailure(
                "pdf_too_many_pages",
                "PDF fallback downloaded a PDF with too many pages.",
                details={
                    "source_url": source_url,
                    "final_url": final_url,
                    "pdf_bytes": pdf_size,
                    "pdf_pages": page_count,
                    "max_pdf_pages": max_pages,
                    "pdf_sha256": pdf_sha256,
                },
            )

        identity_evidence = _pdf_identity_evidence(pdf_path)
        opening_lines = str(identity_evidence.get("opening_text") or "").splitlines()[
            :8
        ]
        if any(
            re.fullmatch(
                r"(?:supplementary|supplemental|supporting)\s+(?:information|materials?|data)",
                line.strip(),
                re.IGNORECASE,
            )
            for line in opening_lines
        ):
            raise PdfFetchFailure(
                "pdf_supplement_only",
                "The PDF identifies itself as supplementary material, not the article body.",
                details={"pdf_sha256": pdf_sha256},
            )
        identity_result = None
        if isinstance(expected_identity, Mapping) and expected_identity:
            identity_result = validate_extracted_identity(
                expected_identity,
                {},
                identity_evidence,
            )
            if identity_result.mismatch:
                raise PdfFetchFailure(
                    "identity_mismatch",
                    identity_result.reason
                    or "PDF fallback response identity does not match the request.",
                    details={
                        "identity": identity_result.to_dict(),
                        "pdf_sha256": pdf_sha256,
                    },
                )

            # When a DOI is absent, use the requested title against bounded PDF
            # text. This only validates identity; it never rewrites PDF output.
            expected_title = str(expected_identity.get("title") or "")
            if identity_result.status == "insufficient":

                def identity_key(value: str) -> str:
                    return "".join(
                        char
                        for char in unicodedata.normalize("NFKC", value).casefold()
                        if char.isalnum()
                    )

                title_key = identity_key(expected_title)
                opening_key = identity_key(
                    str(identity_evidence.get("opening_text") or "")
                )
                title_score = (
                    partial_ratio(title_key, opening_key, score_cutoff=92.0)
                    if len(opening_key) >= len(title_key) >= 20
                    else 0.0
                )
                if len(title_key) >= 20 and title_score >= 92.0:
                    identity_result = replace(
                        identity_result,
                        status="match",
                        method="pdf_opening_title",
                        confidence="medium",
                        title_score=round(title_score, 2),
                        reason=None,
                    )
                else:
                    raise PdfFetchFailure(
                        "pdf_identity_unverified",
                        "The PDF does not establish the requested article DOI or title.",
                        details={
                            "identity": identity_result.to_dict(),
                            "pdf_sha256": pdf_sha256,
                        },
                    )

        warnings: list[str] = []
        conversion_started_at = time.perf_counter_ns()
        token = _conversion_request.set(
            (
                deadline
                if deadline is not None
                else time.monotonic() + DEFAULT_PDF_CONVERSION_TIMEOUT,
                context,
            )
        )
        try:
            render_result, render_cache_status = _render_pdf_markdown_result_with_cache(
                pdf_path,
                pdf_sha256=pdf_sha256,
                asset_profile=asset_profile,
                asset_output_dir=asset_output_dir,
                source_url=final_url or source_url,
            )
        except RequestCancelledError:
            raise
        except Exception:
            render_cache_status = "failed"
            if not allow_pdf_only:
                raise
            render_result = PdfMarkdownRenderResult(
                markdown_text="",
                conversion_ms=round(
                    (time.perf_counter_ns() - conversion_started_at) / 1_000_000, 3
                ),
            )
            warnings.append(PDF_ONLY_MARKDOWN_WARNING)
        finally:
            _conversion_request.reset(token)
        markdown_text = render_result.markdown_text
        if not normalize_text(markdown_text):
            if allow_pdf_only:
                if PDF_ONLY_MARKDOWN_WARNING not in warnings:
                    warnings.append(PDF_ONLY_MARKDOWN_WARNING)
            else:
                raise PdfFetchFailure(
                    "empty_pdf_markdown",
                    "PDF fallback produced empty Markdown.",
                    details={"source_url": source_url, "final_url": final_url},
                )

        if context is not None:
            context.raise_if_cancelled()
        if artifact_dir is not None:
            ArtifactStore.from_download_dir(artifact_dir).write_bytes_file(
                artifact_dir / pdf_path.name,
                source,
                commit_guard=context.raise_if_cancelled
                if context is not None
                else None,
            )
        return PdfFetchResult(
            source_url=source_url,
            final_url=final_url,
            pdf_source=source,
            markdown_text=markdown_text,
            suggested_filename=suggested_filename,
            assets=[dict(item) for item in render_result.assets],
            warnings=warnings,
            diagnostics={
                "bytes_transport": bytes_transport,
                "final_url": final_url,
                "pdf_sha256": pdf_sha256,
                "pdf_bytes": pdf_size,
                "pdf_pages": page_count,
                "identity": (
                    identity_result.to_dict()
                    if identity_result is not None
                    else {
                        "status": "not_checked",
                        "method": identity_evidence.get("method", "none"),
                    }
                ),
                "pdf_markdown_cache": {"status": render_cache_status},
                "conversion_ms": render_result.conversion_ms,
                "metadata": {
                    key: identity_evidence[key]
                    for key in ("title", "authors")
                    if identity_evidence.get(key)
                },
            },
        )
    except BaseException:
        source.cleanup()
        raise


def _render_pdf_in_subprocess(
    pdf_path: Path, *, image_dir: Path | None = None, mode: str = "default"
) -> str:
    deadline, context = _conversion_request.get() or (
        time.monotonic() + DEFAULT_PDF_CONVERSION_TIMEOUT,
        None,
    )

    def remaining_time() -> float:
        if context is not None:
            context.raise_if_cancelled()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise PdfFetchFailure("pdf_fallback_timeout", "PDF conversion timed out.")
        return remaining

    remaining_time()
    with tempfile.TemporaryDirectory(prefix="paper-fetch-converter-") as directory:
        result_path = Path(directory) / "result.json"
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "paper_fetch.providers._pdf_worker",
                mode,
                str(pdf_path.resolve()),
                str(image_dir.resolve()) if image_dir is not None else "",
                str(result_path),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            while True:
                remaining = remaining_time()
                try:
                    output = process.communicate(
                        timeout=min(remaining, 0.2) if context else remaining
                    )
                    break
                except subprocess.TimeoutExpired:
                    continue
        except BaseException:
            process.kill()
            process.communicate()
            raise
        logger = logging.getLogger(__name__)
        for stream in output:
            if stream:
                logger.debug(
                    "PDF converter: %s", stream.decode("utf-8", errors="replace")
                )
        if not result_path.is_file():
            raise PdfFetchFailure(
                "pdf_conversion_failed",
                f"PDF converter exited with status {process.returncode}.",
            )
        result = json.loads(result_path.read_text(encoding="utf-8"))
        if "error" in result:
            raise PdfFetchFailure(result["kind"], result["error"])
        return result["markdown"]


def _render_default_pdf_markdown(
    pdf_path: Path, *, image_dir: Path | None = None
) -> str:
    return _render_pdf_in_subprocess(pdf_path, image_dir=image_dir)


def _render_transparent_pdf_markdown(pdf_path: Path) -> str:
    return _render_pdf_in_subprocess(pdf_path, mode="transparent")

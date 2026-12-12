"""arXiv source assets."""

from __future__ import annotations

import contextlib
import io
import math
import os
import time
import urllib.parse
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ..artifacts import ArtifactStore
from ..asset_budget import AssetBudget, AssetBudgetExceeded, AssetReservation
from ..extraction.html import assets as html_assets
from ..extraction.html.assets.state import empty_asset_timing
from ..extraction.html.assets.streaming import AssetStreamTransport
from ..extraction.image_payloads import (
    image_dimensions_from_bytes,
    image_dimensions_from_path,
    image_mime_type_from_bytes,
    payload_mime_type_from_path,
)
from ..extraction.markdown_render.sections import (
    render_clean_text_from_html,
)
from ..http import (
    HttpRequestPolicy,
    HttpStreamOptions,
    HttpTransport,
    RequestFailure,
    provider_request_policy,
)
from ..http.headers import header_value
from ..runtime import RuntimeContext
from ..utils import empty_asset_results, normalize_text, sanitize_filename
from ._arxiv_browser import ArxivBrowser
from ._arxiv_figures import (
    _arxiv_figure_label_from_dom_id,
    _match_source_figures_to_html_placeholders,
    _postprocess_arxiv_html_asset,
)
from ._arxiv_html import BeautifulSoup, Tag, _looks_like_html
from ._arxiv_inline_images import _arxiv_image_url_candidates
from ._arxiv_parsing import ARXIV_HTML_PARSER
from ._arxiv_references import _is_arxiv_inline_figure_container
from ._arxiv_source_archive import (
    _arxiv_source_url,
    _ArxivSourceMember,
    _cleanup_arxiv_source_members,
    _extract_arxiv_source_figure_references,
    _read_arxiv_source_files_from_path,
    _read_bounded_stream,
)

ARXIV_SOURCE_ACCEPT = (
    "application/gzip,application/x-gzip,application/x-tar,application/zip,*/*;q=0.8"
)


def _render_pdf_source_figure_to_png(body: bytes) -> tuple[bytes, int, int] | None:
    try:
        import pymupdf
    except Exception:
        try:
            import fitz as pymupdf
        except Exception:
            return None
    try:
        with pymupdf.open(stream=body, filetype="pdf") as document:
            if len(document) <= 0:
                return None
            page = document.load_page(0)
            rect = page.rect
            projected_width = max(1, math.ceil(float(rect.width) * 2))
            projected_height = max(1, math.ceil(float(rect.height) * 2))
            if projected_width * projected_height > 64_000_000:
                return None
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
            payload = bytes(pixmap.tobytes("png"))
            return payload, int(pixmap.width), int(pixmap.height)
    except Exception:
        return None


def _render_pdf_source_figure_path_to_png(
    source_path: Path,
    destination: Path,
    *,
    reservation: AssetReservation,
) -> tuple[int, int, int]:
    """Render the first PDF page path-to-path after a pre-raster pixel check."""

    try:
        import pymupdf
    except Exception:
        try:
            import fitz as pymupdf
        except Exception as exc:
            raise RuntimeError("PyMuPDF is unavailable") from exc
    reservation.register_staging(destination)
    try:
        with pymupdf.open(str(source_path)) as document:
            if len(document) <= 0:
                raise RuntimeError("PDF source figure has no pages")
            page = document.load_page(0)
            rect = page.rect
            projected_width = max(1, math.ceil(float(rect.width) * 2))
            projected_height = max(1, math.ceil(float(rect.height) * 2))
            reservation.validate_pixels(projected_width, projected_height)
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
            width = int(pixmap.width)
            height = int(pixmap.height)
            reservation.validate_pixels(width, height)
            # The unique staging suffix is deliberately ``.part``; state the
            # encoder explicitly instead of relying on filename inference.
            pixmap.save(str(destination), output="png")
        with destination.open("rb+") as output:
            output.flush()
            os.fsync(output.fileno())
        output_bytes = destination.stat().st_size
        reservation.consume(output_bytes)
        if output_bytes <= 0:
            raise RuntimeError("PDF source figure rendered an empty PNG")
        return width, height, output_bytes
    except BaseException:
        reservation.rollback()
        with contextlib.suppress(OSError):
            destination.unlink(missing_ok=True)
        raise


def _source_figure_image_payload(
    source_path: str, body: bytes
) -> tuple[bytes, str, int | None, int | None] | None:
    suffix = Path(source_path).suffix.lower()
    if suffix == ".pdf":
        rendered = _render_pdf_source_figure_to_png(body)
        if rendered is None:
            return None
        png_body, png_width, png_height = rendered
        return png_body, "image/png", png_width, png_height
    mime_type = image_mime_type_from_bytes(body)
    if not mime_type:
        return None
    dimensions = image_dimensions_from_bytes(body)
    width: int | None
    height: int | None
    width, height = dimensions if dimensions is not None else (None, None)
    return bytes(body), mime_type, width, height


def _unique_source_asset_path(
    asset_dir: Path,
    *,
    source_path: str,
    content_type: str,
    used_names: set[str],
) -> Path:
    source = Path(source_path.replace("\\", "/"))
    stem = sanitize_filename(source.stem or "figure")
    suffix = (
        ".png"
        if content_type == "image/png" and source.suffix.lower() == ".pdf"
        else source.suffix
    )
    if not suffix:
        suffix = ".png" if content_type == "image/png" else ".bin"
    filename = f"{stem}{suffix}"
    counter = 2
    while filename in used_names or (asset_dir / filename).exists():
        filename = f"{stem}_{counter}{suffix}"
        counter += 1
    used_names.add(filename)
    return asset_dir / filename


def _arxiv_source_asset_failure(
    asset: Mapping[str, Any],
    source_url: str,
    *,
    reason: str,
    message: str | None = None,
) -> dict[str, Any]:
    failure = html_assets.FIGURE_KIND.failure_template(asset, source_url, reason=reason)
    if message:
        failure["error_message"] = message
    return failure


def _arxiv_source_downloaded_asset(
    placeholder: Mapping[str, Any],
    *,
    arxiv_id: str,
    source_archive_url: str,
    source_path: str,
    content_type: str,
    saved_path: str,
    output_bytes: int,
    width: int | None,
    height: int | None,
) -> dict[str, Any]:
    source_ref_url = (
        f"{source_archive_url}#{urllib.parse.quote(source_path, safe='/._-')}"
    )
    asset = {
        **dict(placeholder),
        "url": f"arxiv-source://{arxiv_id}/{source_path}",
        "original_url": placeholder.get("url") or source_ref_url,
        "download_url": source_ref_url,
        "source_url": source_archive_url,
        "source_path": source_path,
        "content_type": content_type,
        "path": saved_path,
        "downloaded_bytes": output_bytes,
        "download_tier": "arxiv_source",
        "section": "body",
    }
    if width is not None and height is not None:
        asset["width"] = width
        asset["height"] = height
    return asset


def _extract_arxiv_missing_html_figure_placeholders(
    article_html: str, source_url: str
) -> list[dict[str, Any]]:
    soup = BeautifulSoup(article_html, ARXIV_HTML_PARSER)
    article = soup.find("article") or soup
    placeholders: list[dict[str, Any]] = []
    for figure in article.find_all("figure"):
        if not isinstance(figure, Tag) or not _is_arxiv_inline_figure_container(figure):
            continue
        images = [image for image in figure.find_all("img") if isinstance(image, Tag)]
        missing_images = [
            image
            for image in images
            if not _arxiv_image_url_candidates(image, source_url)
        ]
        if not missing_images or len(missing_images) != len(images):
            continue
        caption_node = figure.find("figcaption")
        caption = (
            render_clean_text_from_html(caption_node)
            if isinstance(caption_node, Tag)
            else ""
        )
        for order, image in enumerate(missing_images):
            placeholders.append(
                _postprocess_arxiv_html_asset(
                    {
                        "kind": "figure",
                        "heading": _arxiv_figure_label_from_dom_id(figure.get("id")),
                        "caption": caption,
                        "dom_id": figure.get("id"),
                        "image_id": image.get("id"),
                        "asset_order": str(order),
                        "section": "body",
                        "source_kind": "arxiv_source",
                    }
                )
            )
    return placeholders


def _admit_arxiv_source_placeholders(
    placeholders: Sequence[Mapping[str, Any]],
    *,
    source_url: str,
    asset_budget: AssetBudget,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    admission = asset_budget.admit_work(
        [
            "|".join(
                (
                    "arxiv_source",
                    normalize_text(str(item.get("dom_id") or "")),
                    normalize_text(str(item.get("image_id") or "")),
                    normalize_text(str(item.get("asset_order") or "")),
                )
            )
            for item in placeholders
        ]
    )
    admitted = [
        dict(item)
        for item, accepted in zip(placeholders, admission, strict=True)
        if accepted
    ]
    rejected = [
        _arxiv_source_asset_failure(
            item,
            source_url,
            reason="asset_file_limit_exceeded",
        )
        for item, accepted in zip(placeholders, admission, strict=True)
        if not accepted
    ]
    return admitted, rejected


def _stage_arxiv_source_archive(
    transport: AssetStreamTransport,
    source_archive_url: str,
    source_staging: Path,
    *,
    user_agent: str,
    asset_budget: AssetBudget,
    reservation: AssetReservation,
) -> None:
    request_policy = provider_request_policy(
        "arxiv",
        "source_assets",
        base=HttpRequestPolicy(
            max_response_bytes=asset_budget.max_bytes_per_asset,
            max_compressed_response_bytes=asset_budget.max_bytes_per_asset,
        ),
    )
    response = transport.stream_to_file(
        "GET",
        source_archive_url,
        source_staging,
        headers={"Accept": ARXIV_SOURCE_ACCEPT, "User-Agent": user_agent},
        options=HttpStreamOptions(
            request_policy=request_policy,
            unlimited_stream_bytes=asset_budget.max_bytes_per_asset is None,
            on_content_length=reservation.declare_content_length,
            on_chunk=reservation.consume,
        ),
    )
    reservation.reconcile_actual()
    content_type = header_value(response.get("headers"), "content-type")
    if _looks_like_html(content_type, response.get("body_preview") or b""):
        raise RequestFailure(
            200,
            "arXiv e-print returned HTML",
            headers=response.get("headers"),
            url=source_archive_url,
        )


def download_arxiv_source_figure_assets(
    transport: HttpTransport,
    *,
    arxiv_id: str,
    article_id: str,
    article_html: str,
    source_url: str,
    output_dir: Path | None,
    user_agent: str,
    runtime_context: RuntimeContext | None = None,
    placeholders: Sequence[Mapping[str, Any]] | None = None,
    admit_placeholders: bool = True,
    browser: ArxivBrowser | None = None,
) -> dict[str, list[dict[str, Any]]]:
    if output_dir is None:
        return empty_asset_results()
    active_placeholders = (
        [dict(item) for item in placeholders]
        if placeholders is not None
        else _extract_arxiv_missing_html_figure_placeholders(article_html, source_url)
    )
    if not active_placeholders:
        return empty_asset_results()

    active_budget = (
        runtime_context.asset_budget
        if runtime_context is not None and runtime_context.asset_budget is not None
        else AssetBudget()
    )
    if admit_placeholders:
        active_placeholders, rejected = _admit_arxiv_source_placeholders(
            active_placeholders,
            source_url=source_url,
            asset_budget=active_budget,
        )
    else:
        rejected = []
    if not active_placeholders:
        return {"assets": [], "asset_failures": rejected}

    source_archive_url = _arxiv_source_url(arxiv_id)
    asset_dir = output_dir / f"{sanitize_filename(article_id)}_assets"
    asset_dir.mkdir(parents=True, exist_ok=True)
    source_staging = asset_dir / f".paper-fetch-arxiv-{uuid.uuid4().hex}.part"

    def read_source(
        source_transport: AssetStreamTransport,
    ) -> dict[str, _ArxivSourceMember]:
        active_budget.raise_if_cancelled()
        with active_budget.reserve_transient() as archive_reservation:
            archive_reservation.register_staging(source_staging)
            _stage_arxiv_source_archive(
                source_transport,
                source_archive_url,
                source_staging,
                user_agent=user_agent,
                asset_budget=active_budget,
                reservation=archive_reservation,
            )
            return _read_arxiv_source_files_from_path(
                source_staging, staging_dir=asset_dir, asset_budget=active_budget
            )

    fetcher = "direct_http"
    attempts: list[dict[str, Any]] = []
    timing = empty_asset_timing(status="saved")
    started = time.monotonic()

    def record_source_attempt(records, *, status):
        for record in records:
            record.update(
                final_fetcher=fetcher, asset_timing={**timing, "status": status}
            )
            if attempts:
                record["recovery_attempts"] = list(attempts)
            if fetcher != "direct_http":
                record["browser_backend"] = fetcher

    try:
        try:
            files = read_source(transport)
        except RequestFailure as exc:
            if browser is None or not html_assets.browser_asset_recovery_allowed(
                status=exc.status_code,
                content_type=header_value(exc.headers, "content-type"),
                reason=str(exc),
                error_category=str(exc.error_category or ""),
            ):
                raise
            attempts.append(
                {"stage": "direct", "status": exc.status_code, "reason": str(exc)}
            )
            fetcher = browser.config.backend
            recovery_started = time.monotonic()
            try:
                files = read_source(browser)
            finally:
                timing["browser_recovery_ms"] = round(
                    (time.monotonic() - recovery_started) * 1000, 3
                )
            attempts.append(
                {"stage": "browser", "reason": "recovered", "final_fetcher": fetcher}
            )
    except (AssetBudgetExceeded, RequestFailure) as exc:
        attempts.append(
            {
                "stage": "browser" if attempts else "direct",
                "reason": str(exc),
                "final_fetcher": fetcher,
            }
        )
        failures = [
            _arxiv_source_asset_failure(
                asset,
                source_archive_url,
                reason=exc.reason_code or "arxiv_source_fetch_failed",
                message=str(exc),
            )
            for asset in active_placeholders
        ]
        timing["total_ms"] = round((time.monotonic() - started) * 1000, 3)
        record_source_attempt(failures, status="failed")
        return {"assets": [], "asset_failures": [*failures, *rejected]}
    timing["total_ms"] = round((time.monotonic() - started) * 1000, 3)
    source_figures = _extract_arxiv_source_figure_references(files)
    if not source_figures:
        _cleanup_arxiv_source_members(files)
        missing = [
            _arxiv_source_asset_failure(
                asset, source_archive_url, reason="arxiv_source_figures_not_found"
            )
            for asset in active_placeholders
        ]
        record_source_attempt(missing, status="failed")
        return {"assets": [], "asset_failures": [*missing, *rejected]}
    referenced_member_ids = {
        id(member)
        for figure in source_figures
        for member in [figure.get("source_member")]
        if isinstance(member, _ArxivSourceMember)
    }
    _cleanup_arxiv_source_members(files, keep_ids=referenced_member_ids)
    used_names = {path.name for path in asset_dir.iterdir() if path.is_file()}
    downloaded_assets: list[dict[str, Any]] = []
    asset_failures: list[dict[str, Any]] = []
    published_members: dict[int, tuple[str, str, int, int | None, int | None]] = {}
    try:
        for placeholder, source_figure in _match_source_figures_to_html_placeholders(
            active_placeholders, source_figures
        ):
            if source_figure is None:
                asset_failures.append(
                    _arxiv_source_asset_failure(
                        placeholder,
                        source_archive_url,
                        reason="arxiv_source_figure_not_matched",
                    )
                )
                continue
            source_path = normalize_text(str(source_figure.get("source_path") or ""))
            source_member = source_figure.get("source_member")
            source_body = source_figure.get("body")
            if not source_path or not (
                isinstance(source_member, _ArxivSourceMember)
                or isinstance(source_body, (bytes, bytearray))
            ):
                asset_failures.append(
                    _arxiv_source_asset_failure(
                        placeholder,
                        source_archive_url,
                        reason="arxiv_source_figure_not_found",
                    )
                )
                continue

            if isinstance(source_member, _ArxivSourceMember):
                cached_publication = published_members.get(id(source_member))
                if cached_publication is not None:
                    (
                        saved_path,
                        content_type,
                        output_bytes,
                        cached_width,
                        cached_height,
                    ) = cached_publication
                    downloaded_assets.append(
                        _arxiv_source_downloaded_asset(
                            placeholder,
                            arxiv_id=arxiv_id,
                            source_archive_url=source_archive_url,
                            source_path=source_path,
                            content_type=content_type,
                            saved_path=saved_path,
                            output_bytes=output_bytes,
                            width=cached_width,
                            height=cached_height,
                        )
                    )
                    continue

            width: int | None = None
            height: int | None = None
            output_bytes = 0
            reservation: AssetReservation
            output_staging: Path | None = None
            suffix = Path(source_path).suffix.lower()
            try:
                if isinstance(source_member, _ArxivSourceMember):
                    if suffix == ".pdf":
                        content_type = "image/png"
                        reservation = active_budget.reserve()
                        output_staging = (
                            asset_dir
                            / f".paper-fetch-arxiv-render-{uuid.uuid4().hex}.part"
                        )
                        width, height, output_bytes = (
                            _render_pdf_source_figure_path_to_png(
                                source_member.path,
                                output_staging,
                                reservation=reservation,
                            )
                        )
                    else:
                        content_type = payload_mime_type_from_path(source_member.path)
                        if not content_type.startswith("image/"):
                            raise ValueError("arXiv source figure is not an image")
                        dimensions = image_dimensions_from_path(source_member.path)
                        width, height = (
                            dimensions if dimensions is not None else (None, None)
                        )
                        if width is not None and height is not None:
                            source_member.reservation.validate_pixels(width, height)
                        source_member.reservation.promote_file()
                        reservation = source_member.reservation
                        output_staging = source_member.path
                        output_bytes = source_member.size
                else:
                    if not isinstance(source_body, (bytes, bytearray)):
                        raise ValueError("arXiv source figure body is unavailable")
                    image_payload = _source_figure_image_payload(
                        source_path, bytes(source_body)
                    )
                    if image_payload is None:
                        raise ValueError("arXiv source figure is not an image")
                    image_body, content_type, width, height = image_payload
                    reservation = active_budget.reserve(declared_bytes=len(image_body))
                    if width is not None and height is not None:
                        reservation.validate_pixels(width, height)
                    output_staging = (
                        asset_dir / f".paper-fetch-arxiv-compat-{uuid.uuid4().hex}.part"
                    )
                    _read_bounded_stream(
                        io.BytesIO(image_body),
                        reservation=reservation,
                        destination=output_staging,
                    )
                    output_bytes = len(image_body)
            except AssetBudgetExceeded as exc:
                failure = _arxiv_source_asset_failure(
                    placeholder,
                    source_archive_url,
                    reason=exc.reason_code,
                )
                failure.update(exc.diagnostic)
                asset_failures.append(failure)
                break
            except (OSError, RuntimeError, ValueError) as exc:
                asset_failures.append(
                    _arxiv_source_asset_failure(
                        placeholder,
                        f"{source_archive_url}#{urllib.parse.quote(source_path, safe='/._-')}",
                        reason="arxiv_source_figure_not_image",
                        message=str(exc),
                    )
                )
                continue

            output_path = _unique_source_asset_path(
                asset_dir,
                source_path=source_path,
                content_type=content_type,
                used_names=used_names,
            )
            store = (
                runtime_context.artifact_store
                if runtime_context is not None
                and isinstance(runtime_context.artifact_store, ArtifactStore)
                else ArtifactStore.from_download_dir(output_dir)
            )
            try:
                assert output_staging is not None
                with reservation.commit_critical_section():
                    saved_path = str(
                        store.publish_staged_file(output_staging, output_path)
                    )
                    reservation.unregister_staging(output_staging)
                    reservation.commit()
            except BaseException:
                reservation.rollback()
                raise
            finally:
                if suffix == ".pdf" and isinstance(source_member, _ArxivSourceMember):
                    source_member.cleanup()
            if isinstance(source_member, _ArxivSourceMember):
                published_members[id(source_member)] = (
                    saved_path,
                    content_type,
                    output_bytes,
                    width,
                    height,
                )
            downloaded_assets.append(
                _arxiv_source_downloaded_asset(
                    placeholder,
                    arxiv_id=arxiv_id,
                    source_archive_url=source_archive_url,
                    source_path=source_path,
                    content_type=content_type,
                    saved_path=saved_path,
                    output_bytes=output_bytes,
                    width=width,
                    height=height,
                )
            )
    finally:
        _cleanup_arxiv_source_members(files)
    record_source_attempt(downloaded_assets, status="saved")
    record_source_attempt(asset_failures, status="failed")
    return {
        "assets": downloaded_assets,
        "asset_failures": [*asset_failures, *rejected],
    }

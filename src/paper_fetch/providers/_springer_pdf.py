"""Springer and Nature PDF candidates and transfer handling."""

from __future__ import annotations

import time
import urllib.parse
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import Any

from ..config import resolve_asset_download_concurrency
from ..http import (
    DEFAULT_TRANSIENT_RETRIES,
    HttpRequestPolicy,
    HttpStreamOptions,
    HttpTransport,
    RequestErrorCategory,
    RequestFailure,
    redact_url_for_diagnostics,
)
from ..http.ranges import RangeDownloads, TransferProgress
from ..http.transport import (
    DEFAULT_RATE_LIMIT_RETRIES,
    buffered_read_progress,
    buffered_retry_control,
    request_cancel_check,
    request_timeout_limit,
)
from ..pdf_file import PdfFile
from ..provider_catalog import (
    host_matches_domain,
    provider_base_domains,
    provider_domain_matches,
    provider_pdf_path_templates,
    provider_pdf_source_path_templates,
)
from ..runtime import RuntimeContext
from ..utils import normalize_text
from ._pdf_candidates import (
    _append_candidate,
    extract_pdf_candidate_urls_from_html,
    extract_pdf_url_from_metadata_links,
)


def _format_pdf_path_template(
    template: str,
    *,
    doi: str,
    source_path: str = "",
) -> str | None:
    normalized_template = normalize_text(template)
    if not normalized_template:
        return None
    try:
        return normalized_template.format(
            doi=doi,
            doi_quoted=urllib.parse.quote(doi, safe=""),
            source_path=source_path,
            source_path_quoted=urllib.parse.quote(source_path, safe="/"),
        )
    except (KeyError, ValueError):
        return None


def _template_host_matches(hostname: str | None) -> bool:
    if provider_domain_matches("springer", hostname):
        return True
    return any(
        host_matches_domain(hostname, domain)
        for domain in provider_base_domains("springer")
    )


def _append_source_path_pdf_candidates(
    candidates: list[str],
    source_url: str | None,
    *,
    doi: str,
) -> None:
    normalized = normalize_text(source_url)
    if not normalized:
        return
    parsed = urllib.parse.urlparse(normalized)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return
    hostname = normalize_text(parsed.hostname).lower()
    source_path = parsed.path.rstrip("/")
    if not source_path or source_path.lower().endswith(".pdf"):
        return

    for template in provider_pdf_source_path_templates("springer"):
        if not host_matches_domain(hostname, template.domain):
            continue
        path_prefix = normalize_text(template.path_prefix)
        if path_prefix and not source_path.startswith(path_prefix):
            continue
        candidate_path = _format_pdf_path_template(
            template.path_template,
            doi=doi,
            source_path=source_path,
        )
        if not candidate_path:
            continue
        parsed_candidate = urllib.parse.urlparse(candidate_path)
        if parsed_candidate.scheme in {"http", "https"}:
            _append_candidate(candidates, candidate_path)
            continue
        if not candidate_path.startswith("/"):
            candidate_path = f"/{candidate_path}"
        _append_candidate(
            candidates,
            urllib.parse.urlunparse(
                (parsed.scheme or "https", parsed.netloc, candidate_path, "", "", "")
            ),
        )


def _append_doi_pdf_candidates(
    candidates: list[str],
    doi: str,
) -> None:
    normalized_doi = normalize_text(doi)
    if not normalized_doi:
        return
    for domain in provider_base_domains("springer"):
        base_url = f"https://{domain}"
        for template in provider_pdf_path_templates("springer"):
            candidate_path = _format_pdf_path_template(template, doi=normalized_doi)
            if candidate_path:
                _append_candidate(
                    candidates, urllib.parse.urljoin(base_url, candidate_path)
                )


def build_springer_pdf_candidates(
    doi: str,
    metadata: Mapping[str, Any],
    *,
    html_text: str | None = None,
    source_url: str | None = None,
) -> list[str]:
    candidates: list[str] = []
    _append_candidate(candidates, extract_pdf_url_from_metadata_links(metadata))
    if html_text and source_url:
        for candidate in extract_pdf_candidate_urls_from_html(html_text, source_url):
            _append_candidate(candidates, candidate)

    for url in (source_url, normalize_text(metadata.get("landing_page_url"))):
        _append_source_path_pdf_candidates(candidates, url, doi=doi)

    landing_url = normalize_text(source_url or metadata.get("landing_page_url"))
    if landing_url:
        hostname = normalize_text(urllib.parse.urlparse(landing_url).hostname).lower()
        if _template_host_matches(hostname):
            _append_doi_pdf_candidates(candidates, doi)
    else:
        _append_doi_pdf_candidates(candidates, doi)

    return candidates


def download_pdf(
    transport: HttpTransport,
    url: str,
    *,
    headers: Mapping[str, str],
    policy: HttpRequestPolicy,
    deadline: float,
    maximum_bytes: int | None,
    context: RuntimeContext,
    diagnostics: dict[str, Any],
) -> Mapping[str, Any]:
    context.report_progress("stage", stage="pdf_download")
    progress = TransferProgress(
        url,
        "pdf_download",
        context.report_progress,
        rate_retries=policy.rate_limit_retries
        if policy.rate_limit_retries is not None
        else DEFAULT_RATE_LIMIT_RETRIES,
        transient_retries=policy.transient_retries
        if policy.transient_retries is not None
        else DEFAULT_TRANSIENT_RETRIES,
    )
    try:
        response = _springer_pdf_response(
            transport,
            url,
            headers=headers,
            policy=policy,
            deadline=deadline,
            maximum_bytes=maximum_bytes,
            context=context,
            progress=progress,
        )
    except RequestFailure as exc:
        progress.diagnostics.update(
            http_status=exc.status_code,
            error_category=str(exc.error_category),
            final_url=redact_url_for_diagnostics(str(exc.url or url)),
        )
        progress.finish("failed")
        raise
    else:
        progress.finish("downloaded")
    finally:
        diagnostics.update(progress.diagnostics)
    # Nature cookie-error parameters must not enter filenames or the durable URL.
    return {
        **response,
        "url": redact_url_for_diagnostics(str(response.get("url") or url)),
    }


def _springer_pdf_response(
    transport: HttpTransport,
    url: str,
    *,
    headers: Mapping[str, str],
    policy: HttpRequestPolicy,
    deadline: float,
    maximum_bytes: int | None,
    context: RuntimeContext,
    progress: TransferProgress,
) -> dict[str, Any]:
    concurrency = resolve_asset_download_concurrency(context.env)
    timeout_token = request_timeout_limit.set(
        lambda: min(deadline - time.monotonic(), context.remaining_seconds())
    )
    parent_cancel = request_cancel_check.get()
    cancel_token = request_cancel_check.set(
        lambda: context.cancelled or bool(parent_cancel and parent_cancel())
    )
    try:
        if concurrency > 1 and isinstance(transport, HttpTransport):

            def check_size(size: int | None) -> None:
                if (
                    maximum_bytes is not None
                    and size is not None
                    and size > maximum_bytes
                ):
                    raise RequestFailure(
                        200,
                        "PDF response exceeded the configured PDF limit.",
                        url=redact_url_for_diagnostics(url),
                        error_category=RequestErrorCategory.RESPONSE_TOO_LARGE,
                    )

            with ThreadPoolExecutor(max_workers=concurrency) as executor:
                source = PdfFile()
                destination = source.path
                ranged = RangeDownloads(executor, concurrency).try_ranges(
                    transport,
                    url,
                    destination,
                    headers=headers,
                    options=HttpStreamOptions(
                        request_policy=policy,
                        on_content_length=check_size,
                        unlimited_stream_bytes=maximum_bytes is None,
                    ),
                    progress=progress,
                )
                if ranged is not None:
                    return {**ranged, "body": source.prefix(8192), "pdf_file": source}
                source.cleanup()
        progress_token = buffered_read_progress.set((progress.headers, progress.chunk))
        retry_token = buffered_retry_control.set(
            (progress.claim_rate_retry, progress.retry)
        )
        try:
            return transport.request(
                "GET",
                url,
                headers=headers,
                timeout=policy.timeout_seconds,
                retry_on_transient=True,
                request_policy=replace(
                    policy, transient_retries=progress.transient_retries_left
                ),
            )
        finally:
            buffered_retry_control.reset(retry_token)
            buffered_read_progress.reset(progress_token)
    finally:
        request_cancel_check.reset(cancel_token)
        request_timeout_limit.reset(timeout_token)

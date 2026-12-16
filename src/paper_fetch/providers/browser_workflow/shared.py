"""Shared URL helpers, dependency container, and default factory for browser workflows."""

from __future__ import annotations

import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ...provider_catalog import host_matches_domain
from ...provider_contracts import ProviderSpec
from ...utils import extend_unique, normalize_text

BROWSER_HTML_BLOCKED_RESOURCE_TYPES = {"image", "font", "stylesheet", "media"}


def normalize_browser_url(value: str | None) -> str:
    raw = normalize_text(value)
    if not raw:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw)
        port = parsed.port
    except ValueError:
        return ""
    scheme = parsed.scheme.lower()
    host = normalize_text(parsed.hostname).lower()
    if scheme not in {"http", "https"} or not host:
        return ""
    default_port = (scheme == "http" and port == 80) or (
        scheme == "https" and port == 443
    )
    netloc_host = f"[{host}]" if ":" in host else host
    netloc = netloc_host if port is None or default_port else f"{netloc_host}:{port}"
    return urllib.parse.urlunsplit(
        (scheme, netloc, parsed.path or "/", parsed.query, "")
    )


@dataclass(frozen=True, kw_only=True)
class BrowserWorkflowDeps:
    load_runtime_config: Callable[..., Any]
    ensure_runtime_ready: Callable[..., Any]
    probe_runtime_status: Callable[..., Any]
    fetch_html_with_browser: Callable[..., Any]
    warm_browser_context: Callable[..., Any]
    fetch_pdf_with_browser: Callable[..., Any]
    download_assets: Callable[..., Any]
    _build_shared_browser_file_fetcher: Callable[..., Any]
    _build_shared_browser_image_fetcher: Callable[..., Any]


def default_browser_workflow_deps() -> BrowserWorkflowDeps:
    """Assemble the default production ``BrowserWorkflowDeps``."""

    from ...extraction.html.assets import (
        download_assets,
    )
    from .._pdf_browser import fetch_pdf_with_browser
    from ..browser_runtime.api import (
        ensure_runtime_ready,
        fetch_html_with_browser,
        load_runtime_config,
        probe_runtime_status,
        warm_browser_context,
    )
    from .fetchers import (
        _build_shared_browser_file_fetcher,
        _build_shared_browser_image_fetcher,
    )

    return BrowserWorkflowDeps(
        load_runtime_config=load_runtime_config,
        ensure_runtime_ready=ensure_runtime_ready,
        probe_runtime_status=probe_runtime_status,
        fetch_html_with_browser=fetch_html_with_browser,
        warm_browser_context=warm_browser_context,
        fetch_pdf_with_browser=fetch_pdf_with_browser,
        download_assets=download_assets,
        _build_shared_browser_file_fetcher=_build_shared_browser_file_fetcher,
        _build_shared_browser_image_fetcher=_build_shared_browser_image_fetcher,
    )


def preferred_html_candidate_from_landing_page(
    doi: str,
    landing_page_url: str | None,
    *,
    hosts: tuple[str, ...],
) -> str | None:
    candidate = normalize_text(landing_page_url)
    if not candidate:
        return None
    parsed = urllib.parse.urlparse(candidate)
    if parsed.scheme not in {"http", "https"} or not any(
        host_matches_domain(parsed.hostname, host) for host in hosts
    ):
        return None
    unquoted_candidate = normalize_text(urllib.parse.unquote(candidate)).lower()
    normalized_doi = normalize_text(doi).lower()
    doi_suffix = normalized_doi.split("/", 1)[1] if "/" in normalized_doi else ""
    if normalized_doi not in unquoted_candidate and (
        not doi_suffix or doi_suffix not in unquoted_candidate
    ):
        return None
    return candidate


def build_base_urls(
    *,
    hosts: tuple[str, ...],
    base_hosts: tuple[str, ...],
    landing_page_url: str | None = None,
) -> list[str]:
    preferred = normalize_text(landing_page_url)
    base_urls: list[str] = []
    if preferred:
        parsed = urllib.parse.urlparse(preferred)
        hostname = normalize_text(parsed.hostname or "").lower()
        if parsed.scheme in {"http", "https"} and hostname:
            if any(host_matches_domain(hostname, host) for host in hosts):
                base_urls.append(f"{parsed.scheme}://{hostname}")
    for host in base_hosts or hosts:
        candidate = f"https://{host}"
        if candidate not in base_urls:
            base_urls.append(candidate)
    return base_urls


def format_doi_path_template(template: str, doi: str) -> str:
    """Format a route template without letting DOI suffixes become URL syntax."""

    normalized = normalize_text(doi)
    return template.format(
        doi=urllib.parse.quote(normalized, safe="/"),
        doi_quoted=urllib.parse.quote(normalized, safe=""),
    )


def build_browser_workflow_html_candidates(
    catalog: ProviderSpec, doi: str, landing_page_url: str | None
) -> list[str]:
    candidates: list[str] = []
    preferred_candidate = preferred_html_candidate_from_landing_page(
        doi,
        landing_page_url,
        hosts=catalog.domains,
    )
    if preferred_candidate:
        extend_unique(candidates, [preferred_candidate])
    for base in build_base_urls(
        hosts=catalog.domains,
        base_hosts=catalog.base_domains,
        landing_page_url=landing_page_url,
    ):
        for template in catalog.html_path_templates:
            extend_unique(
                candidates, [f"{base}{format_doi_path_template(template, doi)}"]
            )
    return candidates


def build_browser_workflow_pdf_candidates(
    catalog: ProviderSpec, doi: str, crossref_pdf_url: str | None
) -> list[str]:
    base_seed_url = crossref_pdf_url if catalog.crossref_pdf_position == 0 else None
    generated_candidates: list[str] = []
    for base in build_base_urls(
        hosts=catalog.domains,
        base_hosts=catalog.base_domains,
        landing_page_url=base_seed_url,
    ):
        for template in catalog.pdf_path_templates:
            extend_unique(
                generated_candidates,
                [f"{base}{format_doi_path_template(template, doi)}"],
            )

    crossref_candidate = normalize_text(crossref_pdf_url)
    if not crossref_candidate:
        return generated_candidates

    candidates: list[str] = []
    inserted = False
    insert_at = max(catalog.crossref_pdf_position, 0)
    for index, candidate in enumerate(generated_candidates):
        if index == insert_at:
            extend_unique(candidates, [crossref_candidate])
            inserted = True
        extend_unique(candidates, [candidate])
    if not inserted:
        extend_unique(candidates, [crossref_candidate])
    return candidates

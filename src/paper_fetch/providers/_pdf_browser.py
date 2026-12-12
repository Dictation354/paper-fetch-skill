"""PDF browser."""

from __future__ import annotations

import contextlib
import time
import urllib.parse
import uuid
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ..extraction.html.signals import detect_html_block, summarize_html
from ..http import (
    DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
    HttpTransport,
    RequestCancelledError,
    diagnostic_url_payload,
    redact_url_for_diagnostics,
)
from ..provider_catalog import compile_route_execution_policy_for_kind
from ..quality.access_boundary import (
    propagate_paywall,
    raise_for_paywall,
)
from ..runtime import RuntimeContext
from ..utils import normalize_text
from ._ieee_pdf import navigate_stamp_pdf, stamp_article_number
from ._pdf_candidates import extract_pdf_candidate_urls_from_html
from ._pdf_common import (
    PdfAssetProfile,
    PdfFetchFailure,
    PdfFetchResult,
    pdf_max_bytes,
)
from ._pdf_diagnostics import (
    _browser_response_metadata,
    _capture_pdf_browser_failure,
    _pdf_failure_details_from_response,
    _with_timing_diagnostics,
)
from ._pdf_http import fetch_pdf_over_http
from ._pdf_request import PdfRequestContext, _remaining_pdf_timeout_seconds
from ._pdf_response import (
    _browser_navigation_pdf_headers,
    _enforce_pdf_byte_limit,
    _finalize_pdf_bytes_result,
    _response_to_pdf_result,
)
from .browser_runtime.context import open_browser_context
from .browser_runtime.navigation import (
    navigate_page,
    refetch_browser_response,
)
from .browser_runtime.seed import filter_browser_cookies_for_url
from .browser_runtime.types import (
    BrowserRuntimeConfig,
    BrowserRuntimeFailure,
    fulltext_browser_config,
)


@dataclass(frozen=True)
class _PdfBrowserRouteRequest:
    provider_name: str
    timeout_seconds: float
    allowed_hosts: tuple[str, ...]
    request: PdfRequestContext
    started_monotonic: float
    deadline_monotonic: float


def _prepare_pdf_browser_route_request(
    request: PdfRequestContext,
    *,
    browser_config: BrowserRuntimeConfig | None,
    provider_name: str | None,
) -> _PdfBrowserRouteRequest:
    active_provider = normalize_text(
        browser_config.provider
        if browser_config is not None
        else provider_name or request.provider_name or ""
    ).lower()
    timeout_seconds = (
        max(0.001, float(browser_config.timeout_ms) / 1000.0)
        if browser_config is not None
        else float(DEFAULT_FULLTEXT_TIMEOUT_SECONDS)
    )
    if active_provider:
        with contextlib.suppress(ValueError):
            compiled = compile_route_execution_policy_for_kind(
                active_provider, "pdf", prefer_transport="browser"
            )
            timeout_seconds = min(timeout_seconds, float(compiled.timeout_seconds))
    started = time.monotonic()
    deadline = (
        (
            request.runtime.browser_deadline_monotonic
            if request.runtime is not None
            else None
        )
        or request.deadline_monotonic
        or (started + timeout_seconds)
    )
    return _PdfBrowserRouteRequest(
        provider_name=active_provider,
        timeout_seconds=timeout_seconds,
        allowed_hosts=tuple(request.allowed_hosts or ()),
        request=request.with_provider(active_provider).with_deadline(deadline),
        started_monotonic=started,
        deadline_monotonic=deadline,
    )


def _open_pdf_browser_context(
    browser_config: BrowserRuntimeConfig, *, runtime: RuntimeContext | None = None
) -> tuple[Any | None, Any]:
    return open_browser_context(replace(browser_config), runtime_context=runtime)


def _seed_pdf_browser_page(
    page: Any, seed_urls: list[str] | None, request: PdfRequestContext
) -> PdfFetchFailure | None:
    deadline = request.deadline_monotonic
    if deadline is None:
        return None
    for seed_url in [
        normalize_text(url) for url in seed_urls or [] if normalize_text(url)
    ]:
        if request.runtime is not None:
            request.runtime.raise_if_cancelled()
        try:
            timeout_ms = (
                _remaining_pdf_timeout_seconds(request.runtime, deadline, maximum=60)
                * 1000
            )
            navigate_page(
                page,
                seed_url,
                wait_until="domcontentloaded",
                timeout_ms=timeout_ms,
                mode="file",
            )
        except RequestCancelledError:
            raise
        except BrowserRuntimeFailure as exc:
            return PdfFetchFailure(exc.kind, exc.message, details=exc.details)
        except PdfFetchFailure as exc:
            return exc
        except Exception:
            continue
    return None


def _download_to_pdf_result(
    download: Any,
    *,
    artifact_dir: Path,
    asset_profile: PdfAssetProfile = "none",
    asset_output_dir: Path | None = None,
    allow_pdf_only: bool = False,
    source_url: str,
    final_url: str,
    expected_identity: Mapping[str, Any] | None = None,
) -> PdfFetchResult:
    download_path = artifact_dir / f".paper-fetch-browser-pdf-{uuid.uuid4().hex}.part"
    maximum_pdf_bytes = pdf_max_bytes()
    too_large_message = "Browser PDF download exceeded the configured PDF limit."
    try:
        download.save_as(str(download_path))
        try:
            downloaded_bytes = download_path.stat().st_size
        except OSError:
            downloaded_bytes = 0
        _enforce_pdf_byte_limit(
            downloaded_bytes,
            maximum_pdf_bytes,
            message=too_large_message,
            source_url=source_url,
            final_url=final_url,
        )
        resolved_final = (
            normalize_text(str(getattr(download, "url", "") or "")) or final_url
        )
        return _finalize_pdf_bytes_result(
            pdf_bytes=download_path.read_bytes(),
            bytes_transport="browser_download",
            artifact_dir=artifact_dir,
            asset_profile=asset_profile,
            asset_output_dir=asset_output_dir,
            source_url=source_url,
            final_url=resolved_final,
            suggested_filename=getattr(download, "suggested_filename", None),
            allow_pdf_only=allow_pdf_only,
            expected_identity=expected_identity,
            too_large_message=too_large_message,
            maximum_pdf_bytes=maximum_pdf_bytes,
        )
    finally:
        download_path.unlink(missing_ok=True)


def _playwright_pdf_error_types() -> tuple[Any, Any]:
    try:
        from playwright.sync_api import (
            Error as PlaywrightError,
        )
        from playwright.sync_api import (
            TimeoutError as PlaywrightTimeoutError,
        )
    except Exception as exc:  # pragma: no cover - missing dependency integration tests
        raise PdfFetchFailure(
            "missing_browser_runtime",
            "browser runtime is not installed; cannot use PDF fallback.",
        ) from exc
    return PlaywrightError, PlaywrightTimeoutError


def _initialize_pdf_browser_page(
    browser_context: Any,
    *,
    browser_cookies: list[dict[str, Any]] | None,
    seed_urls: list[str],
    request: PdfRequestContext,
) -> tuple[Any, PdfFetchFailure | None]:
    if browser_cookies:
        try:
            browser_context.add_cookies(browser_cookies)
        except Exception as exc:
            raise PdfFetchFailure(
                "invalid_browser_context_seed",
                f"Failed to seed browser-context PDF fallback with cookies: {exc}",
            ) from exc
    page = browser_context.new_page()
    try:
        return page, _seed_pdf_browser_page(page, seed_urls, request)
    except BaseException:
        with contextlib.suppress(Exception):
            page.close()
        raise


@dataclass(frozen=True)
class _BrowserPdfRun:
    candidate_urls: tuple[str, ...]
    artifact_dir: Path
    browser_config: BrowserRuntimeConfig
    asset_profile: PdfAssetProfile
    asset_output_dir: Path | None
    browser_cookies: list[dict[str, Any]]
    user_agent: str
    referer: str
    seed_urls: list[str]
    allow_pdf_only: bool
    request: PdfRequestContext
    started_monotonic: float
    budget_seconds: float
    expected_identity: Mapping[str, Any] | None

    @property
    def runtime(self) -> RuntimeContext | None:
        return self.request.runtime

    @property
    def deadline(self) -> float:
        assert self.request.deadline_monotonic is not None
        return self.request.deadline_monotonic

    def transport_or_default(self) -> HttpTransport:
        if self.runtime is not None and self.runtime.transport is not None:
            return self.runtime.transport
        return HttpTransport()

    def with_deadline(self, deadline: float) -> _BrowserPdfRun:
        return replace(self, request=self.request.with_deadline(deadline))


@dataclass(frozen=True)
class _BrowserPdfSession:
    browser_context: Any
    page: Any
    run: _BrowserPdfRun
    seed_failure: PdfFetchFailure | None


@dataclass(frozen=True)
class _IeeeStampOutcome:
    handled: bool = False
    initial_response: Any = None
    result: PdfFetchResult | None = None
    download: Any = None
    diagnostics: dict[str, Any] = field(default_factory=dict)


def _try_seeded_http_pdf_preflight(
    run: _BrowserPdfRun,
) -> tuple[PdfFetchResult | None, PdfFetchFailure | None]:
    """Stage 1: Attempt direct browser-like HTTP PDF fetch before launching browser."""

    if (
        run.request.browser_only
        or not (run.request.http_only or run.browser_cookies or run.seed_urls)
        or run.browser_config.provider == "elsevier"
    ):
        return None, None
    seeded_referer = run.referer or (run.seed_urls[0] if run.seed_urls else "")
    http_headers = _browser_navigation_pdf_headers(
        user_agent=run.user_agent,
        referer=seeded_referer,
        target_url=run.candidate_urls[0] if run.candidate_urls else None,
    )
    try:
        result = fetch_pdf_over_http(
            run.transport_or_default(),
            list(run.candidate_urls),
            headers=http_headers,
            artifact_dir=run.artifact_dir,
            asset_profile=run.asset_profile,
            asset_output_dir=run.asset_output_dir,
            allow_pdf_only=run.allow_pdf_only,
            browser_cookies=list(run.browser_cookies),
            request=replace(
                run.request,
                timeout_seconds=DEFAULT_FULLTEXT_TIMEOUT_SECONDS,
                deadline_monotonic=None,
            ),
        )
        return result, None
    except PdfFetchFailure as exc:
        propagate_paywall(exc)
        return None, exc


@contextlib.contextmanager
def _pdf_browser_session(run: _BrowserPdfRun) -> Iterator[_BrowserPdfSession]:
    """Stage 2: Open browser context, warm ``seed_urls``, and own spawned pages."""

    manager = browser_context = page = None
    initial_pages: list[Any] = []
    try:
        remaining_seconds = _remaining_pdf_timeout_seconds(
            None, run.deadline, maximum=run.budget_seconds
        )
        launch_config = replace(
            run.browser_config,
            timeout_ms=max(1, int(remaining_seconds * 1000)),
            browser_budget_ms=int(run.budget_seconds * 1000),
        )
        manager, browser_context = _open_pdf_browser_context(
            launch_config, runtime=run.runtime
        )
        active_deadline = (
            run.runtime.start_browser_budget(run.budget_seconds)
            if run.runtime is not None
            else time.monotonic() + run.budget_seconds
        )
        active_run = run.with_deadline(active_deadline)
        existing_pages = getattr(browser_context, "pages", None)
        if isinstance(existing_pages, list):
            initial_pages = list(existing_pages)

        page, seed_failure = _initialize_pdf_browser_page(
            browser_context,
            browser_cookies=active_run.browser_cookies,
            seed_urls=active_run.seed_urls,
            request=active_run.request,
        )
        yield _BrowserPdfSession(
            browser_context=browser_context,
            page=page,
            run=active_run,
            seed_failure=seed_failure,
        )
    finally:
        owned_pages = [page] if page is not None else []
        with contextlib.suppress(Exception):
            active_pages = getattr(browser_context, "pages", None)
            if isinstance(active_pages, list):
                owned_pages.extend(
                    candidate
                    for candidate in active_pages
                    if candidate is not page
                    and all(candidate is not previous for previous in initial_pages)
                )
        for owned_page in owned_pages:
            with contextlib.suppress(Exception):
                owned_page.close()
        if manager is not None:
            with contextlib.suppress(Exception):
                manager.close()


def _try_ieee_stamp_pdf_hook(
    run: _BrowserPdfRun,
    page: Any,
    url: str,
    *,
    goto_kwargs: Mapping[str, Any],
    download_timeout_ms: int,
    playwright_timeout_error: Any,
) -> _IeeeStampOutcome:
    """Stage 3: Resolve IEEE ``stamp.jsp`` wrapper iframe when applicable."""

    if run.browser_config.provider != "ieee" or not stamp_article_number(url):
        return _IeeeStampOutcome()

    diagnostics: dict[str, Any] = {}
    initial_response, iframe_response, download = navigate_stamp_pdf(
        page,
        url,
        goto_kwargs=dict(goto_kwargs),
        timeout_ms=download_timeout_ms,
        expected_identity=run.request.expected_identity,
        check_cancelled=(
            run.runtime.raise_if_cancelled if run.runtime is not None else None
        ),
        diagnostics=diagnostics,
    )
    if iframe_response is not None:

        def read_result(candidate: Any) -> PdfFetchResult | None:
            _remaining_pdf_timeout_seconds(
                run.runtime, run.deadline, maximum=run.budget_seconds
            )
            return _response_to_pdf_result(
                candidate,
                artifact_dir=run.artifact_dir,
                asset_profile=run.asset_profile,
                asset_output_dir=run.asset_output_dir,
                allow_pdf_only=run.allow_pdf_only,
                source_url=iframe_response.url,
                final_url=iframe_response.url,
                request=run.request,
            )

        try:
            result = read_result(iframe_response)
        except PdfFetchFailure as failure:
            if "Network.getResponseBody" not in str(failure.__cause__):
                raise
            timeout_ms = (
                _remaining_pdf_timeout_seconds(
                    run.runtime, run.deadline, maximum=run.budget_seconds
                )
                * 1000
            )
            with refetch_browser_response(
                page.context, iframe_response, timeout_ms=timeout_ms
            ) as refreshed:
                result = read_result(refreshed)
            diagnostics["browser_pdf_refetched"] = True
        if result is not None:
            enriched = replace(
                result,
                diagnostics={
                    **dict(result.diagnostics),
                    "browser_pdf_response": (
                        "ieee_stamp_direct"
                        if iframe_response is initial_response
                        else "ieee_stamp_iframe"
                    ),
                    "wrapper_url": redact_url_for_diagnostics(url),
                    "iframe_url": redact_url_for_diagnostics(iframe_response.url),
                    "response_status": iframe_response.status,
                    **diagnostics,
                },
            )
            return _IeeeStampOutcome(
                handled=True,
                initial_response=initial_response,
                result=enriched,
                diagnostics=diagnostics,
            )
    if download is None:
        raise playwright_timeout_error("IEEE stamp iframe did not return a PDF.")
    return _IeeeStampOutcome(
        handled=True,
        initial_response=initial_response,
        download=download,
        diagnostics=diagnostics,
    )


def _await_browser_pdf_download(
    page: Any,
    url: str,
    *,
    goto_kwargs: Mapping[str, Any],
    download_timeout_ms: int,
    playwright_error: Any,
) -> tuple[Any, Any]:
    """Stage 4: Navigate to candidate URL while capturing browser download event."""

    initial_response = None
    with page.expect_download(timeout=download_timeout_ms) as download_info:
        try:
            initial_response = navigate_page(page, url, **goto_kwargs, mode="file")
        except playwright_error as exc:
            if "Download is starting" not in str(exc):
                raise
    return initial_response, download_info.value


def _export_context_cookies_for_url(
    browser_context: Any, base_url: str, fallback_cookies: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    try:
        context_cookies = browser_context.cookies([base_url])
    except TypeError:
        try:
            context_cookies = browser_context.cookies()
        except Exception:
            context_cookies = list(fallback_cookies)
    except Exception:
        context_cookies = list(fallback_cookies)
    return filter_browser_cookies_for_url(list(context_cookies or []), base_url)


def _recover_pdf_after_download_timeout(
    run: _BrowserPdfRun,
    browser_context: Any,
    page: Any,
    url: str,
    *,
    attempt_index: int,
    initial_response: Any,
    goto_kwargs: Mapping[str, Any],
) -> tuple[PdfFetchResult | None, PdfFetchFailure | None, bool]:
    """Stage 5: Recover via inline response/request refetch or exported-cookie HTTP."""

    response = initial_response
    if response is None:
        try:
            retry_timeout = (
                _remaining_pdf_timeout_seconds(
                    run.runtime, run.deadline, maximum=run.budget_seconds
                )
                * 1000
            )
            response = navigate_page(
                page,
                url,
                **{**dict(goto_kwargs), "timeout": retry_timeout},
                mode="file",
            )
        except PdfFetchFailure as exc:
            return None, exc, True
        except RequestCancelledError:
            raise
        except Exception:
            response = None

    if response is not None:
        try:
            pdf_result = _response_to_pdf_result(
                response,
                artifact_dir=run.artifact_dir,
                asset_profile=run.asset_profile,
                asset_output_dir=run.asset_output_dir,
                allow_pdf_only=run.allow_pdf_only,
                source_url=url,
                final_url=page.url,
                page=page,
                request=run.request,
            )
            if pdf_result is not None:
                return pdf_result, None, False
        except PdfFetchFailure as exc:
            propagate_paywall(exc)
            return None, exc, False

    title = normalize_text(page.title())
    html = page.content()
    raise_for_paywall(
        html,
        metadata=run.request.expected_identity,
        source_url=page.url,
        provider=run.request.provider_name,
    )

    current_url = normalize_text(page.url)
    parsed_current = urllib.parse.urlparse(current_url)
    html_base_url = (
        current_url
        if parsed_current.scheme in {"http", "https"}
        and normalize_text(parsed_current.netloc)
        else url
    )
    if not run.request.browser_only and run.browser_config.provider != "elsevier":
        http_retry_candidates = list(
            dict.fromkeys(
                normalized
                for candidate in [
                    urllib.parse.urljoin(html_base_url, url),
                    *extract_pdf_candidate_urls_from_html(html, html_base_url),
                ]
                if (normalized := normalize_text(candidate))
            )
        )
        context_cookies = _export_context_cookies_for_url(
            browser_context, html_base_url, run.browser_cookies
        )
        http_headers = _browser_navigation_pdf_headers(
            user_agent=run.user_agent,
            referer=run.referer or normalize_text(html_base_url),
            target_url=http_retry_candidates[0],
        )
        try:
            recovered = fetch_pdf_over_http(
                run.transport_or_default(),
                http_retry_candidates,
                headers=http_headers,
                artifact_dir=run.artifact_dir,
                asset_profile=run.asset_profile,
                asset_output_dir=run.asset_output_dir,
                allow_pdf_only=run.allow_pdf_only,
                browser_cookies=context_cookies,
                request=replace(
                    run.request, timeout_seconds=DEFAULT_FULLTEXT_TIMEOUT_SECONDS
                ),
            )
            return recovered, None, False
        except PdfFetchFailure as exc:
            propagate_paywall(exc)
            if exc.kind == "pdf_fallback_timeout":
                return None, exc, True

    summary = summarize_html(html)
    response_status, response_headers = _browser_response_metadata(response)
    detected = detect_html_block(title, summary, response_status)
    try:
        _capture_pdf_browser_failure(
            page,
            run.artifact_dir,
            html,
            attempt_index,
            run.request,
            browser_budget_seconds=run.budget_seconds,
        )
    except PdfFetchFailure as exc:
        return None, exc, True

    failure_details = _pdf_failure_details_from_response(
        source_url=url,
        final_url=page.url,
        status=response_status,
        headers=response_headers,
        body=html.encode("utf-8", errors="replace"),
    )
    failure = PdfFetchFailure(
        detected.reason if detected is not None else "pdf_download_not_triggered",
        (
            detected.message
            if detected is not None
            else "Browser context did not trigger a PDF download."
        ),
        details=failure_details
        or {
            "source_url": redact_url_for_diagnostics(url),
            "final_url": redact_url_for_diagnostics(page.url),
        },
    )
    return None, failure, False


def fetch_pdf_with_browser(
    candidate_urls: list[str],
    *,
    artifact_dir: Path,
    browser_config: BrowserRuntimeConfig,
    asset_profile: PdfAssetProfile = "none",
    asset_output_dir: Path | None = None,
    browser_cookies: list[dict[str, Any]] | None = None,
    browser_user_agent: str | None = None,
    referer: str | None = None,
    seed_urls: list[str] | None = None,
    allow_pdf_only: bool = False,
    request: PdfRequestContext = PdfRequestContext(),
) -> PdfFetchResult:
    if request.runtime is not None:
        request.runtime.raise_if_cancelled()
    browser_config = fulltext_browser_config(browser_config)
    route_request = _prepare_pdf_browser_route_request(
        request,
        browser_config=browser_config,
        provider_name=request.provider_name,
    )
    if not candidate_urls:
        raise PdfFetchFailure(
            "empty_pdf_attempts", "No PDF fallback candidates were attempted."
        )

    budget_seconds = route_request.timeout_seconds
    initial_deadline = time.monotonic() + budget_seconds
    _remaining_pdf_timeout_seconds(None, initial_deadline, maximum=budget_seconds)
    artifact_dir.mkdir(parents=True, exist_ok=True)

    run = _BrowserPdfRun(
        candidate_urls=tuple(candidate_urls),
        artifact_dir=artifact_dir,
        browser_config=browser_config,
        asset_profile=asset_profile,
        asset_output_dir=asset_output_dir,
        browser_cookies=list(browser_cookies or []),
        user_agent=normalize_text(browser_user_agent),
        referer=normalize_text(referer),
        seed_urls=[
            normalize_text(url) for url in seed_urls or [] if normalize_text(url)
        ],
        allow_pdf_only=allow_pdf_only,
        request=route_request.request.with_deadline(initial_deadline),
        started_monotonic=route_request.started_monotonic,
        budget_seconds=budget_seconds,
        expected_identity=request.expected_identity,
    )

    preflight_result, last_failure = _try_seeded_http_pdf_preflight(run)
    if preflight_result is not None:
        return preflight_result
    if run.request.http_only:
        assert last_failure is not None
        raise last_failure

    run = run.with_deadline(time.monotonic() + budget_seconds)
    playwright_error, playwright_timeout_error = _playwright_pdf_error_types()

    with _pdf_browser_session(run) as session:
        active_run, page = session.run, session.page
        last_failure = session.seed_failure or last_failure

        for attempt_index, url in enumerate(active_run.candidate_urls):
            if active_run.runtime is not None:
                active_run.runtime.raise_if_cancelled()
            try:
                goto_timeout_ms = (
                    _remaining_pdf_timeout_seconds(
                        active_run.runtime,
                        active_run.deadline,
                        maximum=active_run.budget_seconds,
                    )
                    * 1000
                )
                download_timeout_ms = (
                    _remaining_pdf_timeout_seconds(
                        active_run.runtime, active_run.deadline, maximum=30
                    )
                    * 1000
                )
            except PdfFetchFailure as exc:
                last_failure = exc
                break

            goto_kwargs: dict[str, Any] = {
                "wait_until": "domcontentloaded",
                "timeout": goto_timeout_ms,
                **({"referer": active_run.referer} if active_run.referer else {}),
            }
            initial_response = None
            try:
                stamp_outcome = _try_ieee_stamp_pdf_hook(
                    active_run,
                    page,
                    url,
                    goto_kwargs=goto_kwargs,
                    download_timeout_ms=download_timeout_ms,
                    playwright_timeout_error=playwright_timeout_error,
                )
                if stamp_outcome.result is not None:
                    return stamp_outcome.result
                initial_response = stamp_outcome.initial_response
                if stamp_outcome.handled:
                    download = stamp_outcome.download
                    extra_diagnostics = stamp_outcome.diagnostics
                else:
                    initial_response, download = _await_browser_pdf_download(
                        page,
                        url,
                        goto_kwargs=goto_kwargs,
                        download_timeout_ms=download_timeout_ms,
                        playwright_error=playwright_error,
                    )
                    extra_diagnostics = {}
            except playwright_timeout_error:
                recovered, failure, should_stop = _recover_pdf_after_download_timeout(
                    active_run,
                    session.browser_context,
                    page,
                    url,
                    attempt_index=attempt_index,
                    initial_response=initial_response,
                    goto_kwargs=goto_kwargs,
                )
                if recovered is not None:
                    return recovered
                if failure is not None:
                    last_failure = failure
                if should_stop:
                    break
                continue
            except PdfFetchFailure as exc:
                propagate_paywall(exc)
                last_failure = exc
                if exc.kind == "pdf_fallback_timeout":
                    break
                continue
            except RequestCancelledError:
                raise
            except Exception as exc:
                propagate_paywall(exc)
                last_failure = PdfFetchFailure(
                    "pdf_download_failed",
                    f"Failed to trigger PDF fallback download: {exc}",
                    details={
                        "source_url": redact_url_for_diagnostics(url),
                        "source_url_sha256": diagnostic_url_payload(url).get(
                            "url_sha256"
                        ),
                    },
                )
                continue

            try:
                _remaining_pdf_timeout_seconds(
                    active_run.runtime,
                    active_run.deadline,
                    maximum=active_run.budget_seconds,
                )
                result = _download_to_pdf_result(
                    download,
                    artifact_dir=active_run.artifact_dir,
                    asset_profile=active_run.asset_profile,
                    asset_output_dir=active_run.asset_output_dir,
                    allow_pdf_only=active_run.allow_pdf_only,
                    source_url=download.url if extra_diagnostics else url,
                    final_url=download.url if extra_diagnostics else page.url,
                    expected_identity=active_run.expected_identity,
                )
                return _with_timing_diagnostics(
                    result,
                    budget_seconds=active_run.budget_seconds,
                    started_at=active_run.started_monotonic,
                    deadline=active_run.deadline,
                    extra=extra_diagnostics,
                )
            except PdfFetchFailure as exc:
                propagate_paywall(exc)
                last_failure = exc
                if exc.kind == "pdf_fallback_timeout":
                    break
                continue

    if last_failure is None:
        last_failure = PdfFetchFailure(
            "empty_pdf_attempts", "No PDF fallback candidates were attempted."
        )
    raise last_failure

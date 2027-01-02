"""Host-side handoff of the finite native-service business operations."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

from .context import open_browser_context
from .service_transfer import adopt_source_inputs
from .types import BrowserFetchedHtml


def is_remote(config, runtime):
    return (
        config is not None
        and config.backend == "solverr"
        and not getattr(runtime, "_solverr_service", False)
    )


def fetch_html(
    candidate_urls, *, publisher, config, runtime_context, readiness, options, **kwargs
):
    from ...source_snapshot import browser_inputs

    manager, context = open_browser_context(config, runtime_context=runtime_context)
    try:
        inputs = browser_inputs.get()
        result = context.manager.call(
            "html",
            {
                "candidate_urls": candidate_urls,
                "config": {
                    key: getattr(config, key)
                    for key in (
                        "timeout_ms",
                        "browser_budget_ms",
                        "fulltext_timeout_ms",
                        "solverr_timeout_ms",
                    )
                },
                "publisher": publisher,
                "readiness": asdict(readiness),
                "options": asdict(options),
                "retain_inputs": inputs is not None,
                "asset_profile": getattr(runtime_context, "asset_profile", None),
                **kwargs,
            },
            timeout_ms=config.timeout_ms,
        )
        if inputs is not None:
            adopt_source_inputs(inputs, result["inputs"])
        diagnostics = result["html"]["diagnostics"]
        trace = diagnostics.get("browser_runtime_trace")
        if trace is not None and runtime_context is not None:
            trace["persistent_profile"] = runtime_context.browser_profile_diagnostics(
                context
            )
        return BrowserFetchedHtml(**result["html"])
    finally:
        if manager is not None:
            manager.close()


def confirm_article(runtime, provider, url):
    if runtime is None or getattr(runtime, "_solverr_service", False):
        return
    for manager in runtime._browser_sessions.managers.values():
        if (
            manager.config.provider == provider
            and manager.config.backend == "solverr"
            and manager.context is not None
        ):
            manager.context.manager.call("article_confirm", {"url": url})


def fetch_asset(fetcher, url, asset, *, kind):
    import time

    from ..browser_workflow.fetchers.click import SUPPLEMENT_ATTEMPT_SECONDS
    from .preparation import attachment_deadline

    is_attachment = kind == "file" and fetcher._file_fetch_mode != "context_request"
    timeout_ms = int(SUPPLEMENT_ATTEMPT_SECONDS * 1000) if is_attachment else None
    token = (
        attachment_deadline.set(time.monotonic() + SUPPLEMENT_ATTEMPT_SECONDS)
        if is_attachment
        else None
    )
    try:
        return _fetch_asset(fetcher, url, asset, kind=kind, timeout_ms=timeout_ms)
    finally:
        if token is not None:
            attachment_deadline.reset(token)


def _fetch_asset(fetcher, url, asset, *, kind, timeout_ms):
    from ...extraction.html.assets.state import AssetBinaryPayload, AssetFetchResponse
    from ...extraction.html.assets.streaming import (
        browser_asset_request,
        unique_asset_staging_path,
    )

    runtime = fetcher._runtime_context
    manager, context = open_browser_context(
        fetcher._browser_config, runtime_context=runtime
    )
    request = browser_asset_request.get()
    budget = request.asset_budget if request else getattr(runtime, "asset_budget", None)
    args = {
        "kind": kind,
        "allowed_urls": sorted(getattr(fetcher, "_allowed", [])),
        "url": url,
        "asset": dict(asset),
        "seed": dict(fetcher._current_seed()),
        "seed_urls": fetcher._seed_urls(),
        "file_fetch_mode": getattr(fetcher, "_file_fetch_mode", "context_request"),
        "min_width": getattr(fetcher, "_min_width", 80),
        "min_height": getattr(fetcher, "_min_height", 80),
        "limits": {
            key: getattr(budget, key) for key in ("max_bytes_per_asset", "max_pixels")
        }
        if budget
        else {},
    }
    try:
        result = context.manager.call("asset", args, timeout_ms=timeout_ms)
        if kind == "wiley_image":
            fetcher.navigation_count += result.get("navigation_count", 0)
        if result["response"] is None:
            fetcher._last_failure_by_url[url] = result.get("failure") or {}
            return None
        value = result["response"]
        response = AssetFetchResponse.from_mapping(value.pop("fields"))
        for key, item in value.items():
            setattr(response, key, item)
        if response.payload.staging_path is not None:
            source = response.payload.staging_path
            # Transfer ownership before a locally-owned service is closed.
            target_dir = (
                request.staging_dir if request else fetcher._standalone_download_dir()
            )
            target_dir.mkdir(parents=True, exist_ok=True)
            target = unique_asset_staging_path(target_dir)
            reservation = budget.reserve() if budget else None
            try:
                if reservation:
                    reservation.register_staging(target)
                    reservation.declare_content_length(source.stat().st_size)
                with source.open("rb") as incoming, target.open("xb") as outgoing:
                    while block := incoming.read(256 * 1024):
                        if reservation:
                            reservation.consume(len(block))
                        if runtime:
                            runtime.raise_if_cancelled()
                        outgoing.write(block)
                if reservation:
                    reservation.reconcile_actual()
                response.payload = AssetBinaryPayload(
                    body=response.payload.body,
                    staging_path=target,
                    downloaded_bytes=target.stat().st_size,
                    reservation=reservation,
                )
            except BaseException:
                if reservation:
                    reservation.rollback()
                else:
                    target.unlink(missing_ok=True)
                raise
        return response
    finally:
        if manager is not None:
            manager.close()


class IeeeObservation:
    """Immutable observation used by the existing IEEE payload acceptance path."""

    def __init__(self, value):
        self.url, self.status, self.headers = (
            value["url"],
            value["status"],
            value["headers"],
        )
        self.html, self.page_title = value["html"], value["title"]
        self.ready, self.notices = value["ready"], value["notices"]
        self.seed = {
            "browser_cookies": value["cookies"],
            "browser_user_agent": value["user_agent"],
            "browser_final_url": self.url,
            "paper_fetch_html_fetcher": "solverr_ieee_html",
        }

    def content(self):
        return self.html

    def title(self):
        return self.page_title

    def close(self):
        pass


def observe_ieee(config, runtime, url, rest_url, article_number, cookies):
    manager, context = open_browser_context(config, runtime_context=runtime)
    try:
        return IeeeObservation(
            context.manager.call(
                "ieee_page",
                {
                    "url": url,
                    "rest_url": rest_url,
                    "article_number": article_number,
                    "cookies": cookies,
                },
            )
        )
    finally:
        if manager is not None:
            manager.close()


class SavedDownload:
    def __init__(self, value):
        self.path = Path(value["path"])
        self.url = value["url"]
        self.suggested_filename = value["filename"]

    def save_as(self, destination):
        import shutil

        shutil.copyfile(self.path, destination)


def fetch_pdf(run, last_failure):
    from .._pdf_browser import _download_to_pdf_result
    from .._pdf_common import PdfFetchFailure
    from .._pdf_diagnostics import _with_timing_diagnostics
    from .._pdf_request import _remaining_pdf_timeout_seconds
    from .types import BrowserRuntimeFailure

    manager, context = open_browser_context(
        run.browser_config, runtime_context=run.runtime
    )
    try:
        for url in run.candidate_urls:
            try:
                timeout_ms = (
                    _remaining_pdf_timeout_seconds(
                        run.runtime, run.deadline, maximum=run.budget_seconds
                    )
                    * 1000
                )
                value = context.manager.call(
                    "pdf",
                    {
                        "url": url,
                        "cookies": run.browser_cookies,
                        "seed_urls": run.seed_urls,
                        "expected_identity": run.request.expected_identity,
                    },
                    timeout_ms=timeout_ms,
                )
                download = SavedDownload(value)
                try:
                    result = _download_to_pdf_result(
                        download,
                        request=run.request,
                        artifact_dir=run.artifact_dir,
                        asset_profile=run.asset_profile,
                        asset_output_dir=run.asset_output_dir,
                        allow_pdf_only=run.allow_pdf_only,
                        source_url=url,
                        final_url=value["url"],
                        expected_identity=run.request.expected_identity,
                    )
                finally:
                    download.path.unlink(missing_ok=True)
                return _with_timing_diagnostics(
                    result,
                    budget_seconds=run.budget_seconds,
                    started_at=run.started_monotonic,
                    deadline=run.deadline,
                    extra=value["extra"],
                )
            except BrowserRuntimeFailure as error:
                from .._pdf_browser import propagate_paywall

                propagate_paywall(error)
                last_failure = PdfFetchFailure(
                    error.kind, error.message, details=error.details
                )
            except PdfFetchFailure as error:
                last_failure = error
        raise last_failure or PdfFetchFailure(
            "pdf_download_failed", "Native browser did not return an accepted PDF"
        )
    finally:
        if manager is not None:
            manager.close()

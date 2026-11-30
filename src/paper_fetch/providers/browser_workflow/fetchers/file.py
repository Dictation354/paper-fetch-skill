"""Supplementary file document fetchers for provider browser workflows."""

from __future__ import annotations

import tempfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag, urljoin, urlsplit

from ....extraction.html.assets import supplementary_response_block_reason
from ....extraction.html.shared import (
    html_text_snippet as _html_text_snippet,
)
from ....extraction.html.shared import (
    html_title_snippet as _html_title_snippet,
)
from ....runtime import RuntimeContext
from ....utils import normalize_text
from ...browser_runtime.navigation import context_get
from . import click
from .click import ArticlePageInvalidated, capture_browser_attachment
from .context import (
    BrowserDocumentFetcherOptions,
    _BaseBrowserDocumentFetcher,
    _browser_response_headers,
    _browser_response_status,
    _ThreadLocalSharedDocumentFetcher,
    runtime_article_page_session,
)


class _SharedBrowserFileDocumentFetcher(_BaseBrowserDocumentFetcher):
    def __init__(
        self,
        *,
        browser_context_seed_getter: Callable[[], Mapping[str, Any] | None],
        seed_urls_getter: Callable[[], list[str]],
        browser_user_agent: str | None = None,
        headless: bool = True,
        runtime_context: RuntimeContext | None = None,
        use_runtime_shared_browser: bool = True,
        browser_options: BrowserDocumentFetcherOptions | None = None,
    ) -> None:
        self._standalone_files: tempfile.TemporaryDirectory | None = None
        self._file_fetch_mode = (
            browser_options or BrowserDocumentFetcherOptions()
        ).file_fetch_mode
        super().__init__(
            browser_context_seed_getter=browser_context_seed_getter,
            seed_urls_getter=seed_urls_getter,
            browser_user_agent=browser_user_agent,
            headless=headless,
            runtime_context=runtime_context,
            use_runtime_shared_browser=use_runtime_shared_browser,
            browser_options=browser_options,
        )

    def __call__(
        self, file_url: str, asset: Mapping[str, Any]
    ) -> Mapping[str, Any] | None:
        normalized_url = normalize_text(file_url)
        if not normalized_url:
            return None
        if self._file_fetch_mode != "context_request":
            return self._fetch_attachment(normalized_url, asset)
        if self._ensure_context(normalized_url) is None:
            return None
        self._sync_context_cookies()
        self._warm_seed_urls(force=False)
        return self._fetch_with_context_request(normalized_url, asset)

    def _standalone_download_dir(self) -> Path:
        if self._standalone_files is None:
            self._standalone_files = tempfile.TemporaryDirectory(
                prefix="paper-fetch-attachment-"
            )
        return Path(self._standalone_files.name)

    def close(self) -> None:
        super().close()
        if self._standalone_files is not None:
            self._standalone_files.cleanup()
            self._standalone_files = None

    def _fetch_attachment(self, file_url, asset):
        if self._runtime_context is not None:
            self._runtime_context.raise_if_cancelled()
        session = runtime_article_page_session(
            self._runtime_context, getattr(self._browser_config, "provider", "")
        )
        source = str(
            asset.get("source_page_url")
            or asset.get("referer_url")
            or self._current_seed().get("browser_final_url")
            or next(iter(self._seed_urls()), "")
        )
        if session is None or not session.accepted_at(source):
            session = None
            if self._ensure_context(file_url) is None:
                return None
            self._sync_context_cookies()

        self._last_failure_by_url.pop(file_url, None)
        attempts = []
        target = ""
        for href in (asset.get("source_href"), file_url):
            if not href or str(href).startswith("#"):
                continue
            url = urljoin(source, str(href))
            if (
                urlsplit(url).scheme in {"http", "https"}
                and urldefrag(url).url != urldefrag(source).url
            ):
                target = url
                break
        if self._file_fetch_mode == "direct_then_click" and target:
            response = capture_browser_attachment(
                self, file_url, asset, article_session=session, direct_target=target
            )
            if response is not None:
                return response
            failure = dict(self.failure_for(file_url) or {})
            failure.pop("source_url", None)
            attempts.append(
                {
                    "stage": "direct_url",
                    "result": "failed",
                    **failure,
                }
            )

        deadline = time.monotonic() + click.SUPPLEMENT_ATTEMPT_SECONDS
        try:
            response = capture_browser_attachment(
                self, file_url, asset, article_session=session, deadline=deadline
            )
        except ArticlePageInvalidated:
            if self._ensure_context(file_url) is None:
                return None
            self._sync_context_cookies()
            response = capture_browser_attachment(
                self, file_url, asset, deadline=deadline
            )
        if response is not None:
            response.recovery_attempts[:0] = attempts
        else:
            failure = dict(self.failure_for(file_url) or {})
            failure.pop("source_url", None)
            self._record_failure(
                file_url,
                **failure,
                recovery_attempts=[
                    *attempts,
                    {"stage": "page_click", "result": "failed", **failure},
                ],
            )
        return response

    def _record_response_failure(
        self,
        file_url: str,
        *,
        status: int | None,
        content_type: str,
        final_url: str,
        body: bytes | bytearray | None,
        reason: str,
    ) -> None:
        self._record_failure(
            file_url,
            status=status,
            content_type=content_type,
            final_url=final_url,
            title_snippet=_html_title_snippet(body),
            body_snippet=_html_text_snippet(body),
            reason=reason,
        )

    def _fetch_with_context_request(
        self,
        file_url: str,
        asset: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        if self._context is None:
            return None
        request_headers = {"Accept": "*/*"}
        referer_url = normalize_text(str(asset.get("referer_url") or ""))
        if not referer_url:
            referer_url = normalize_text(str(getattr(self._page, "url", "") or ""))
        if not referer_url:
            referer_url = normalize_text(
                str(self._current_seed().get("browser_final_url") or "")
            )
        if referer_url:
            request_headers["Referer"] = referer_url
        try:
            response = context_get(
                self._context,
                file_url,
                headers=request_headers,
                timeout=60000,
            )
        except Exception as exc:
            self._record_failure(
                file_url,
                reason=normalize_text(str(exc)) or exc.__class__.__name__,
            )
            return None

        headers = _browser_response_headers(response)
        content_type = headers.get("content-type", "")
        final_url = normalize_text(str(getattr(response, "url", "") or "")) or file_url
        status = _browser_response_status(response)
        try:
            body = response.body()
        except Exception:
            body = b""
        if not isinstance(body, bytes | bytearray) or not body:
            self._record_failure(
                file_url,
                status=status,
                content_type=content_type,
                final_url=final_url,
                reason="empty_response_body",
            )
            return None
        block_reason = supplementary_response_block_reason(content_type, body)
        if block_reason:
            self._record_response_failure(
                file_url,
                status=status,
                content_type=content_type,
                final_url=final_url,
                body=body,
                reason=block_reason,
            )
            return None
        return {
            "status_code": int(getattr(response, "status", 200) or 200),
            "headers": headers,
            "body": bytes(body),
            "url": final_url,
        }


class _ThreadLocalSharedBrowserFileDocumentFetcher(_ThreadLocalSharedDocumentFetcher):
    def __init__(
        self,
        *,
        browser_context_seed_getter: Callable[[], Mapping[str, Any] | None],
        seed_urls_getter: Callable[[], list[str]],
        browser_user_agent: str | None = None,
        headless: bool = True,
        runtime_context: RuntimeContext | None = None,
        use_runtime_shared_browser: bool = True,
        browser_options: BrowserDocumentFetcherOptions | None = None,
    ) -> None:
        requires_caller_thread = True
        super().__init__(
            log_event="browser_workflow_file_fetcher_thread_created",
            requires_caller_thread=requires_caller_thread,
            close_after_call=not requires_caller_thread,
            fetcher_factory=lambda: _SharedBrowserFileDocumentFetcher(
                browser_context_seed_getter=browser_context_seed_getter,
                seed_urls_getter=seed_urls_getter,
                browser_user_agent=browser_user_agent,
                headless=headless,
                runtime_context=runtime_context,
                use_runtime_shared_browser=use_runtime_shared_browser,
                browser_options=browser_options,
            ),
        )


def _build_shared_browser_file_fetcher(
    *,
    browser_context_seed_getter: Callable[[], Mapping[str, Any] | None],
    seed_urls_getter: Callable[[], list[str]],
    browser_user_agent: str | None = None,
    headless: bool = True,
    runtime_context: RuntimeContext | None = None,
    use_runtime_shared_browser: bool = True,
    thread_local: bool = False,
    browser_options: BrowserDocumentFetcherOptions | None = None,
) -> _ThreadLocalSharedBrowserFileDocumentFetcher | _SharedBrowserFileDocumentFetcher:
    fetcher_cls: (
        type[_ThreadLocalSharedBrowserFileDocumentFetcher]
        | type[_SharedBrowserFileDocumentFetcher]
    )
    fetcher_cls = (
        _ThreadLocalSharedBrowserFileDocumentFetcher
        if thread_local
        else _SharedBrowserFileDocumentFetcher
    )
    return fetcher_cls(
        browser_context_seed_getter=browser_context_seed_getter,
        seed_urls_getter=seed_urls_getter,
        browser_user_agent=browser_user_agent,
        headless=headless,
        runtime_context=runtime_context,
        use_runtime_shared_browser=use_runtime_shared_browser,
        browser_options=browser_options,
    )

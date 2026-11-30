"""Browser context helpers for browser workflow fetchers."""

from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any, Literal
from urllib.parse import urldefrag

from ....logging_utils import emit_structured_log
from ....runtime import RuntimeContext
from ....utils import dedupe_normalized, normalize_text
from ..._pdf_candidates import BROWSER_WORKFLOW_PDF_URL_TOKENS
from ...browser_runtime.context import open_browser_context
from ...browser_runtime.navigation import navigate_page
from ...browser_runtime.seed import parse_optional_int
from ...browser_runtime.types import BrowserRuntimeConfig
from .diagnostics import (
    _compact_failure_diagnostic,
    _copy_failure_diagnostic,
)
from .diagnostics import (
    _context_failure_diagnostic as _build_context_failure_diagnostic,
)

logger = logging.getLogger("paper_fetch.providers.browser_workflow")
_RUNTIME_SHARED_PAGE_SESSION_KEY = ("browser_workflow", "shared_page_session")
_RUNTIME_FIGURE_PAGE_SESSION_KEY = (
    "browser_workflow",
    "shared_figure_page_session",
)


@dataclass(frozen=True)
class BrowserDocumentFetcherOptions:
    """Browser runtime options shared by document fetchers."""

    runtime_config: BrowserRuntimeConfig | None = None
    file_fetch_mode: Literal["context_request", "page_click", "direct_then_click"] = (
        "context_request"
    )


class _SharedBrowserPageSession:
    """Lazily owned browser context/page shared by serial document fetchers."""

    def __init__(
        self,
        *,
        preserve_seed_page: bool = False,
        seed_page_ready_waiter: Callable[[Any, Any, str], bool] | None = None,
    ) -> None:
        self.preserve_seed_page = bool(preserve_seed_page)
        self.seed_page_ready_waiter = seed_page_ready_waiter
        self.manager: Any | None = None
        self.context: Any | None = None
        self.page: Any | None = None
        self.ready_seed_urls: set[str] = set()
        self.cookies_seeded = False
        self.navigation_count = 0
        self._article_url: str | None = None
        self._article_accepted = False
        self._closed = False

    def bind(
        self,
        *,
        manager: Any | None,
        context: Any,
        page: Any,
    ) -> None:
        self.manager = manager
        self.context = context
        self.page = page
        self._closed = False

    def stage_article(self, url: str) -> None:
        self.invalidate_article()
        page = self.page
        if page is not None and self.is_at(url):
            self._article_url = str(page.url)
            page.on("framenavigated", self._article_navigated)

    def confirm_article(self, url: str) -> None:
        if self._article_url and urldefrag(self._article_url).url == urldefrag(url).url:
            self._article_accepted = self.is_at(url)

    def _article_navigated(self, frame: Any) -> None:
        if self.page is not None and frame == self.page.main_frame:
            url = str(frame.url)
            # Tab controls can change only the fragment of the same document.
            if (
                self._article_url
                and url != self._article_url
                and urldefrag(url).url == urldefrag(self._article_url).url
            ):
                self._article_url = url
            else:
                self.invalidate_article()

    def is_at(self, url: str) -> bool:
        if not url or self.page is None:
            return False
        with contextlib.suppress(Exception):
            closed = getattr(self.page, "is_closed", lambda: False)()
            return (
                not closed and urldefrag(str(self.page.url)).url == urldefrag(url).url
            )
        return False

    def accepted_at(self, url: str) -> bool:
        return self._article_accepted and self.is_at(url)

    def invalidate_article(self) -> None:
        if self._article_url is not None:
            self._article_url = None
            self._article_accepted = False
            if self.page is not None:
                with contextlib.suppress(Exception):
                    self.page.remove_listener("framenavigated", self._article_navigated)

    def mark_seed_ready(self, seed_url: str) -> None:
        normalized_url = normalize_text(seed_url)
        if normalized_url:
            self.ready_seed_urls.add(normalized_url)

    def seed_is_ready(self, seed_url: str) -> bool:
        return normalize_text(seed_url) in self.ready_seed_urls

    def mark_navigation(self) -> int:
        self.navigation_count += 1
        return self.navigation_count

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.invalidate_article()
        for value in (self.page, self.manager):
            if value is not None:
                with contextlib.suppress(Exception):
                    value.close()
        self.page = None
        self.context = None
        self.manager = None
        self.ready_seed_urls.clear()
        self.cookies_seeded = False
        self.navigation_count = 0


def _runtime_shared_page_session(
    runtime_context: RuntimeContext | None,
) -> _SharedBrowserPageSession | None:
    if runtime_context is None:
        return None
    value = runtime_context.get_session_cache(
        _RUNTIME_SHARED_PAGE_SESSION_KEY,
        copy_value=False,
    )
    return value if isinstance(value, _SharedBrowserPageSession) else None


def runtime_article_page_session(
    runtime_context: RuntimeContext | None,
    provider: str,
    *,
    create: bool = False,
) -> _SharedBrowserPageSession | None:
    if runtime_context is None:
        return None
    key = ("browser_workflow", "article_page", provider, threading.get_ident())
    session = runtime_context.get_session_cache(key, copy_value=False)
    if session is None and create:
        session = _SharedBrowserPageSession()
        runtime_context.set_session_cache(key, session, copy_value=False)
    return session


def _runtime_figure_page_session(
    runtime_context: RuntimeContext | None,
    *,
    create: bool = False,
) -> _SharedBrowserPageSession | None:
    if runtime_context is None:
        return None
    value = runtime_context.get_session_cache(
        _RUNTIME_FIGURE_PAGE_SESSION_KEY,
        copy_value=False,
    )
    if isinstance(value, _SharedBrowserPageSession):
        return value
    if not create:
        return None
    session = _SharedBrowserPageSession(preserve_seed_page=True)
    runtime_context.set_session_cache(
        _RUNTIME_FIGURE_PAGE_SESSION_KEY,
        session,
        copy_value=False,
    )
    return session


def _replace_runtime_shared_page_session(
    runtime_context: RuntimeContext | None,
    session: _SharedBrowserPageSession,
) -> Any | None:
    if runtime_context is None:
        return None
    previous = runtime_context.get_session_cache(
        _RUNTIME_SHARED_PAGE_SESSION_KEY,
        copy_value=False,
    )
    runtime_context.set_session_cache(
        _RUNTIME_SHARED_PAGE_SESSION_KEY,
        session,
        copy_value=False,
    )
    return previous


def _restore_runtime_shared_page_session(
    runtime_context: RuntimeContext | None,
    session: _SharedBrowserPageSession,
    previous: Any | None,
) -> None:
    if runtime_context is None:
        return
    current = runtime_context.get_session_cache(
        _RUNTIME_SHARED_PAGE_SESSION_KEY,
        copy_value=False,
    )
    if current is not session:
        return
    runtime_context.set_session_cache(
        _RUNTIME_SHARED_PAGE_SESSION_KEY,
        previous,
        copy_value=False,
    )


def _looks_like_pdf_navigation_url(url: str | None) -> bool:
    normalized = normalize_text(url).lower()
    if not normalized:
        return False
    return any(token in normalized for token in BROWSER_WORKFLOW_PDF_URL_TOKENS)


def _choose_browser_seed_url(*candidates: str | None) -> str | None:
    normalized_candidates = [
        normalize_text(candidate)
        for candidate in candidates
        if normalize_text(candidate)
    ]
    for candidate in normalized_candidates:
        if not _looks_like_pdf_navigation_url(candidate):
            return candidate
    return normalized_candidates[0] if normalized_candidates else None


def _normalized_response_headers(headers: Mapping[str, Any] | None) -> dict[str, str]:
    if not isinstance(headers, Mapping):
        return {}
    return {
        normalize_text(str(key)).lower(): str(value)
        for key, value in headers.items()
        if normalize_text(str(key))
    }


def _browser_response_headers(response: Any | None) -> dict[str, str]:
    if response is None:
        return {}
    try:
        return _normalized_response_headers(response.all_headers())
    except Exception:
        return _normalized_response_headers(getattr(response, "headers", {}) or {})


def _browser_response_status(
    response: Any | None, *, zero_as_none: bool = True
) -> int | None:
    if response is None:
        return None
    try:
        status = parse_optional_int(getattr(response, "status", None))
    except Exception:
        return None
    if zero_as_none and status == 0:
        return None
    return status


def _new_browser_context(
    *,
    runtime_context: RuntimeContext | None,
    headless: bool,
    user_agent: str | None,
    use_runtime_shared_browser: bool = True,
    browser_config: BrowserRuntimeConfig | None = None,
) -> tuple[Any | None, Any | None, Any]:
    if browser_config is None:
        raise RuntimeError("browser asset fetch requires a runtime config")

    active_config = replace(
        browser_config,
        headless=headless,
        user_agent=None,
    )
    manager, browser_context = open_browser_context(
        active_config,
        runtime_context=(
            runtime_context
            if runtime_context is not None and use_runtime_shared_browser
            else None
        ),
    )
    return manager, None, browser_context


class _BaseBrowserDocumentFetcher:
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
        options = browser_options or BrowserDocumentFetcherOptions()
        self._browser_context_seed_getter = browser_context_seed_getter
        self._seed_urls_getter = seed_urls_getter
        self._browser_user_agent = browser_user_agent
        self._headless = headless
        self._runtime_context = runtime_context
        self._use_runtime_shared_browser = use_runtime_shared_browser
        self.requires_caller_thread = True
        self._browser_config = options.runtime_config
        self._shared_page_session = _runtime_shared_page_session(runtime_context)
        self._browser_manager = None
        self._context = None
        self._page = None
        self._warmed_seed_urls: set[str] = set()
        self._last_failure_by_url: dict[str, dict[str, Any]] = {}
        self._last_context_failure: dict[str, Any] = {}

    def failure_for(self, source_url: str) -> dict[str, Any] | None:
        diagnostic = self._last_failure_by_url.get(normalize_text(source_url))
        return dict(diagnostic) if diagnostic else None

    def __call__(
        self, source_url: str, asset: Mapping[str, Any]
    ) -> Mapping[str, Any] | None:
        raise NotImplementedError

    def close(self) -> None:
        if self._shared_page_session is not None:
            self._page = None
            self._context = None
            self._browser_manager = None
            return
        if self._page is not None:
            with contextlib.suppress(Exception):
                self._page.close()
            self._page = None
        self._context = None
        if self._browser_manager is not None:
            with contextlib.suppress(Exception):
                self._browser_manager.close()
            self._browser_manager = None

    def _current_seed(self) -> Mapping[str, Any]:
        seed = self._browser_context_seed_getter()
        return seed if isinstance(seed, Mapping) else {}

    def _ensure_context(self, source_url: str | None = None):
        if self._context is not None:
            return self._context
        shared_session = self._shared_page_session
        if shared_session is not None and shared_session.context is not None:
            self._browser_manager = shared_session.manager
            self._context = shared_session.context
            self._page = shared_session.page
            return self._context

        active_user_agent = normalize_text(
            self._current_seed().get("browser_user_agent")
        ) or normalize_text(self._browser_user_agent)
        try:
            browser_config_kwargs = (
                {"browser_config": self._browser_config}
                if self._browser_config is not None
                else {}
            )
            manager, _unused_browser, active_context = _new_browser_context(
                runtime_context=self._runtime_context,
                headless=self._headless,
                user_agent=active_user_agent,
                use_runtime_shared_browser=self._use_runtime_shared_browser,
                **browser_config_kwargs,
            )
            self._browser_manager = manager
            self._context = active_context
            context = self._context
            if context is None:
                return None
            self._sync_context_cookies()
            self._page = context.new_page()
            if shared_session is not None:
                shared_session.bind(
                    manager=self._browser_manager,
                    context=context,
                    page=self._page,
                )
            self._last_context_failure = {}
        except Exception as exc:
            self._last_context_failure = self._context_failure_diagnostic(exc)
            if source_url:
                self._record_failure(source_url, **self._last_context_failure)
            if shared_session is not None:
                if shared_session.context is not None:
                    shared_session.close()
                else:
                    for value in (
                        self._page,
                        self._browser_manager,
                    ):
                        if value is not None:
                            with contextlib.suppress(Exception):
                                value.close()
                self._page = None
                self._context = None
                self._browser_manager = None
            else:
                self.close()
            return None
        return self._context

    def _ensure_page(self, source_url: str | None = None):
        if self._page is not None:
            return self._page
        if self._ensure_context(source_url) is None:
            return None
        return self._page

    def _sync_context_cookies(self) -> None:
        if self._context is None:
            return
        shared_session = self._shared_page_session
        if shared_session is not None and shared_session.cookies_seeded:
            return
        cookies = list(self._current_seed().get("browser_cookies") or [])
        if not cookies:
            return
        with contextlib.suppress(Exception):
            self._context.add_cookies(cookies)
            if shared_session is not None:
                shared_session.cookies_seeded = True

    def _seed_urls(self) -> list[str]:
        return dedupe_normalized(self._seed_urls_getter())

    def _warm_seed_urls(
        self,
        *,
        force: bool,
        timeout_ms: int = 30000,
        max_urls: int | None = None,
    ) -> None:
        page = self._page
        if page is None:
            return
        if timeout_ms <= 0:
            return
        warmed_count = 0
        for seed_url in self._seed_urls():
            shared_session = self._shared_page_session
            if shared_session is not None and shared_session.seed_is_ready(seed_url):
                self._warmed_seed_urls.add(seed_url)
                continue
            if not force and seed_url in self._warmed_seed_urls:
                continue
            if max_urls is not None and warmed_count >= max_urls:
                break
            try:
                navigate_page(
                    page, seed_url, wait_until="domcontentloaded", timeout_ms=timeout_ms
                )
                if (
                    shared_session is not None
                    and shared_session.seed_page_ready_waiter is not None
                    and not shared_session.seed_page_ready_waiter(
                        page, self._context, seed_url
                    )
                ):
                    warmed_count += 1
                    continue
                self._warmed_seed_urls.add(seed_url)
                if shared_session is not None:
                    shared_session.mark_seed_ready(seed_url)
                warmed_count += 1
            except Exception:
                warmed_count += 1
                continue

    def _record_failure(self, source_url: str, **values: Any) -> None:
        normalized_url = normalize_text(source_url)
        if not normalized_url:
            return
        diagnostic = _compact_failure_diagnostic(
            {"source_url": normalized_url, **values}
        )
        if diagnostic:
            self._last_failure_by_url[normalized_url] = diagnostic

    def _context_failure_diagnostic(self, exc: Exception) -> dict[str, Any]:
        return _build_context_failure_diagnostic(exc)


class _ThreadLocalSharedDocumentFetcher:
    """Per-thread document fetcher with a shared failure cache.

    Browser sync objects must be created and closed on their owning worker
    thread, so each thread lazily builds its own ``_BaseBrowserDocumentFetcher``
    via ``fetcher_factory``. Failures are mirrored into a shared, lock-guarded
    cache so callers on other threads can still report diagnostics.
    """

    def __init__(
        self,
        *,
        fetcher_factory: Callable[[], _BaseBrowserDocumentFetcher],
        log_event: str,
        requires_caller_thread: bool = False,
        close_after_call: bool = True,
    ) -> None:
        self._fetcher_factory = fetcher_factory
        self._log_event = log_event
        self.requires_caller_thread = bool(requires_caller_thread)
        self._close_after_call = bool(close_after_call)
        self._thread_local = threading.local()
        self._lock = threading.Lock()
        self._fetchers: list[_BaseBrowserDocumentFetcher] = []
        self._failure_by_url: dict[str, dict[str, Any]] = {}

    def _get_fetcher(self) -> _BaseBrowserDocumentFetcher:
        fetcher = getattr(self._thread_local, "fetcher", None)
        if isinstance(fetcher, _BaseBrowserDocumentFetcher):
            return fetcher
        fetcher = self._fetcher_factory()
        self._thread_local.fetcher = fetcher
        with self._lock:
            self._fetchers.append(fetcher)
        emit_structured_log(
            logger,
            logging.DEBUG,
            self._log_event,
            thread=threading.current_thread().name,
        )
        return fetcher

    def __call__(
        self, source_url: str, asset: Mapping[str, Any]
    ) -> Mapping[str, Any] | None:
        normalized_url = normalize_text(source_url)
        fetcher = self._get_fetcher()
        try:
            payload = fetcher(source_url, asset)
            if normalized_url:
                if payload is None:
                    failure = fetcher.failure_for(normalized_url)
                    if isinstance(failure, Mapping):
                        with self._lock:
                            self._failure_by_url[normalized_url] = (
                                _copy_failure_diagnostic(failure)
                            )
                else:
                    with self._lock:
                        self._failure_by_url.pop(normalized_url, None)
            return payload
        except Exception as exc:
            if not self._close_after_call and _looks_like_thread_ownership_error(exc):
                self._close_after_call = True
                self._close_fetcher_for_current_thread(fetcher)
            raise
        finally:
            if self._close_after_call:
                # Browser sync objects must be closed from their owning worker
                # thread. Closing these thread-local fetchers later from the caller
                # thread can leave browser subprocesses behind.
                self._close_fetcher_for_current_thread(fetcher)

    def failure_for(self, source_url: str) -> dict[str, Any] | None:
        fetcher = getattr(self._thread_local, "fetcher", None)
        if not isinstance(fetcher, _BaseBrowserDocumentFetcher):
            normalized_url = normalize_text(source_url)
            with self._lock:
                cached_failure = self._failure_by_url.get(normalized_url)
            return _copy_failure_diagnostic(cached_failure) if cached_failure else None
        failure = fetcher.failure_for(source_url)
        return (
            _copy_failure_diagnostic(failure) if isinstance(failure, Mapping) else None
        )

    def _close_fetcher_for_current_thread(
        self, fetcher: _BaseBrowserDocumentFetcher
    ) -> None:
        try:
            fetcher.close()
        finally:
            with self._lock:
                self._fetchers = [
                    item for item in self._fetchers if item is not fetcher
                ]
            if getattr(self._thread_local, "fetcher", None) is fetcher:
                with contextlib.suppress(AttributeError):
                    delattr(self._thread_local, "fetcher")

    def close(self) -> None:
        with self._lock:
            fetchers = list(self._fetchers)
            self._fetchers.clear()
        for fetcher in fetchers:
            fetcher.close()


def _looks_like_thread_ownership_error(exc: Exception) -> bool:
    text = normalize_text(str(exc)).lower()
    return "thread" in text and (
        "owner" in text or "same" in text or "greenlet" in text or "sync" in text
    )

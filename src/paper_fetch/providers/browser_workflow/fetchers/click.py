"""Capture one supplementary transfer from its URL or publisher control."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import time
from collections.abc import Mapping
from typing import Any
from urllib.parse import (
    SplitResult,
    parse_qs,
    parse_qsl,
    unquote,
    urldefrag,
    urljoin,
    urlsplit,
)

from ....asset_budget import AssetBudgetExceeded
from ....extraction.html.assets import (
    SUPPLEMENTARY_KIND,
    supplementary_response_block_reason,
)
from ....extraction.html.assets.state import AssetBinaryPayload, AssetFetchResponse
from ....extraction.html.assets.streaming import (
    browser_asset_request,
    stage_browser_response,
    unique_asset_staging_path,
)
from ....extraction.html.shared import html_text_snippet, html_title_snippet
from ....extraction.html.signals import (
    CHALLENGE_PATTERNS,
    LOGIN_GATE_TOKENS,
    NOT_FOUND_PATTERNS,
)
from ....http import RequestCancelledError
from ....http.cache import redact_url_for_cache
from ....publisher_identity import DOI_PATTERN
from ..._registry import BrowserAssetPolicy, browser_asset_policy
from ...browser_runtime.navigation import (
    call_browser_operation,
    managed_action,
    navigate_page,
    refetch_browser_response,
)
from ...browser_runtime.preparation import attachment_deadline
from .context import _browser_response_headers, _browser_response_status

SUPPLEMENT_ATTEMPT_SECONDS = 300.0


class ArticlePageInvalidated(Exception):
    pass


def _http_origin(url: SplitResult) -> tuple[str, str | None, int]:
    port = url.port
    return (
        url.scheme,
        url.hostname,
        port if port is not None else (443 if url.scheme == "https" else 80),
    )


def _verified_supplement_filename(target: str, download_url: str) -> str:
    try:
        source = urlsplit(target)
        final = urlsplit(download_url)
        if (
            final.path != "/action/downloadSupplement"
            or source.scheme not in {"http", "https"}
            or not source.hostname
            or _http_origin(source) != _http_origin(final)
            or not source.path.startswith("/doi/suppl/")
        ):
            return ""
        doi, separator, filename = source.path.removeprefix("/doi/suppl/").rpartition(
            "/suppl_file/"
        )
        doi, filename = (
            unquote(doi, errors="strict"),
            unquote(filename, errors="strict"),
        )
        if (
            not separator
            or DOI_PATTERN.fullmatch(doi) is None
            or not filename
            or "/" in filename
            or "\\" in filename
        ):
            return ""
        query = parse_qs(final.query, keep_blank_values=True, errors="strict")
        dois = query.get("doi", [])
        if (
            len(dois) == 1
            and dois[0].casefold() == doi.casefold()
            and query.get("file") == [filename]
        ):
            return filename
    except ValueError:
        return ""
    return ""


def _direct_page_is_intermediate(
    status: int | None, headers: Mapping[str, str], body: bytes
) -> bool:
    """Keep ambiguous pages open for a browser-initiated redirect or download."""
    content = body[:8192].decode("utf-8", errors="replace").lower()
    title = html_title_snippet(body).lower()
    if (
        headers.get("cf-mitigated", "").lower() == "challenge"
        or headers.get("x-amzn-waf-action", "").lower() in {"captcha", "challenge"}
        or any(
            token in content for token in CHALLENGE_PATTERNS if token != "cloudflare"
        )
        or "enable javascript and cookies" in content
        or title.startswith("redirecting")
        or re.search(r"""<meta\b[^>]*\bhttp-equiv\s*=\s*["']?refresh\b""", content)
    ):
        return True
    if status in {401, 404, 410} or title in LOGIN_GATE_TOKENS:
        return False
    text = html_text_snippet(body).lower()
    return not any(
        token in text
        for token in (
            *NOT_FOUND_PATTERNS,
            "file not found",
            "file unavailable",
            "withdrawn",
            "file has been removed",
            "login required",
            "please sign in",
            "please log in",
            "sign in to",
            "log in to",
            "access denied",
            "forbidden",
        )
    )


def _page_link(page, urls, asset, policy: BrowserAssetPolicy, remaining_ms):
    # Compare resolved hrefs, retaining the original DOM node. Never create an
    # anchor or assign a generated download URL to a publisher control.
    if asset.get("source_href") and (
        policy.supplement_exact_href or asset.get("source_control_selector")
    ):
        value = json.dumps(asset["source_href"])
        selector = f"a[href={value}]"
        if asset.get("anchor_key") and asset.get("source_control_selector"):
            selector += f":is({asset['source_control_selector']})"
        if policy.supplement_control_scope:
            selector = f"{policy.supplement_control_scope} {selector}:visible"
        # Attribute reads/activation auto-wait on the same exact selector.
        return page.locator(selector).first, False

    selector = "a[href], button[data-url], a[data-url]"
    match = """(nodes, options) => {
        const {urls, preferVisible} = options;
        let node;
        for (const visibleOnly of (preferVisible ? [true, false] : [false])) {
            for (const url of urls) {
                node = nodes.find(node => {
                    if (visibleOnly && (!Array.from(node.getClientRects()).some(
                        rect => rect.width > 0 && rect.height > 0
                    ) || getComputedStyle(node).visibility === 'hidden')) return false;
                    const value = node.getAttribute('href') || node.getAttribute('data-url');
                    try { return url === new URL(value, document.baseURI).href; }
                    catch { return false; }
                });
                if (node) break;
            }
            if (node) break;
        }
        if (!node) return null;
        const attribute = node.getAttribute('href') ? 'href' : 'data-url';
        return {tag: node.tagName.toLowerCase(), attribute,
                value: node.getAttribute(attribute)};
    }"""
    parent = (
        page.locator(policy.supplement_control_scope)
        if policy.supplement_control_scope
        else page
    )
    nodes = parent.locator(selector)

    def find_link():
        try:
            return nodes.evaluate_all(
                match, {"urls": urls, "preferVisible": policy.supplement_prefer_visible}
            )
        except Exception as exc:
            # MDPI can replace its document while its article scripts start.
            # Only this transient navigation error is retried, within the same
            # click deadline; unrelated locator failures remain explicit.
            if "Execution context was destroyed" not in str(exc):
                raise
            return None

    found = find_link()
    tab_opened = False
    # Article links can be populated after DOMContentLoaded (notably MDPI).
    # Wait for the original URL within this request's existing deadline.
    while found is None:
        if policy.supplement_missing_link is not None:
            control, tab_opened = policy.supplement_missing_link(
                page, urls, asset, remaining_ms, tab_opened
            )
            if control is not None:
                return control, True
        page.wait_for_timeout(min(100, remaining_ms()))
        found = find_link()
    # Re-resolve by the original href after a publisher redraws its DOM.
    selector = f"{found['tag']}[{found['attribute']}={json.dumps(found['value'])}]"
    visible = parent.locator(selector + ":visible")
    return (visible if visible.count() else parent.locator(selector)).first, False


def _request_root(request):
    while request.redirected_from is not None:
        request = request.redirected_from
    return request


def _attachment_block_reason(target, headers, body, *, direct_inline):
    reason = supplementary_response_block_reason(headers.get("content-type", ""), body)
    if (
        not reason
        and (
            direct_inline
            or not urlsplit(target).path.lower().endswith((".html", ".htm"))
        )
        and (
            "html" in headers.get("content-type", "").lower()
            or body[:256].lstrip().lower().startswith((b"<!doctype html", b"<html"))
        )
    ):
        reason = "unexpected_html"
    return reason


class _AttachmentCapture:
    """One transfer owns the browser listeners, staging file and byte reservation."""

    def __init__(
        self, fetcher, file_url, asset, article_session, direct_target, deadline
    ):
        self.fetcher = fetcher
        self.file_url = file_url
        self.asset = asset
        self.article_session = article_session
        self.direct_target = direct_target
        self.deadline = deadline
        self.page, self.context = (
            (self.article_session.page, self.article_session.context)
            if self.article_session is not None
            else (self.fetcher._page, self.fetcher._context)
        )
        provider = getattr(self.fetcher._browser_config, "provider", "")
        self.policy = browser_asset_policy(provider)
        self.prefix = (
            "supplement_direct"
            if self.direct_target
            else self.policy.supplement_failure_prefix
        )
        article_url = str(self.fetcher._current_seed().get("browser_final_url") or "")
        if not article_url:
            article_url = next(iter(self.fetcher._seed_urls()), "")
        self.click_page_url = str(
            self.asset.get("source_page_url")
            or self.asset.get("referer_url")
            or article_url
        )
        self.route: dict[str, Any] = {
            "mode": "direct_url" if self.direct_target else "page_click",
            "click_page_url": redact_url_for_cache(self.click_page_url),
            "original_href": redact_url_for_cache(
                str(self.asset.get("source_href") or self.file_url)
            ),
        }
        if self.page is None or self.context is None:
            return
        self.route["article_page_reused"] = self.article_session is not None
        self.timings: dict[str, float] = {}
        self.route[
            "direct_timings_seconds" if self.direct_target else "click_timings_seconds"
        ] = self.timings
        self.phase_started = time.monotonic()
        self.click_started: float | None = None
        self.bytes_started: float | None = None

        self.phase = "article_not_ready"
        self.latest_response = None
        self.response = None
        self.pending_response = None
        self.control_filename = ""
        self.finished = set()
        self.downloads = []
        self.popups: list[Any] = []
        self.listeners = []
        self.armed = False
        self.targets: set[str] = set()
        self.redirect_targets: dict[str, set[Any]] = {}
        self.matched_requests = set()
        self.request_urls = set()

        self.direct_page = None
        self.navigation = None
        self.cancellation_watch = None
        self.staging_path = None
        self.reservation = None
        self.asset_request = browser_asset_request.get()
        self.budget = (
            self.asset_request.asset_budget
            if self.asset_request
            else getattr(self.fetcher._runtime_context, "asset_budget", None)
        )
        self.accepted = False

    def record_elapsed(self, key: str, started: float | None) -> None:
        if started is None:
            return
        self.timings.setdefault(key, round(time.monotonic() - started, 3))

    def record_remaining(self) -> None:
        runtime = self.fetcher._runtime_context
        if self.deadline is None:
            return
        remaining = max(0, self.deadline - time.monotonic())
        self.route[
            "remaining_direct_budget_ms"
            if self.direct_target
            else "remaining_click_budget_ms"
        ] = int(remaining * 1000)
        if runtime is not None:
            with contextlib.suppress(RequestCancelledError):
                remaining_browser = runtime.browser_remaining_seconds()
                if remaining_browser != float("inf"):
                    self.route["remaining_browser_budget_ms"] = int(
                        remaining_browser * 1000
                    )

    def matches_target(self, url):
        if url in self.targets:
            return True
        if not self.policy.supplement_ignore_tracking_query:
            return False
        # IEEE's existing media controls append tracking query parameters.
        # Match the full origin and file path, never a basename or MIME alone.
        parsed = urlsplit(url)
        return any(
            (parsed.scheme, parsed.netloc, parsed.path)
            == (expected.scheme, expected.netloc, expected.path)
            for expected in map(urlsplit, self.targets)
        )

    def remaining_ms(self):
        runtime = self.fetcher._runtime_context
        if runtime is not None:
            runtime.raise_if_cancelled()
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Supplementary attachment deadline exceeded.")
        return max(1, int(remaining * 1000))

    def set_phase(self, value):
        self.phase = value

    def request_page(self, request):
        try:
            owner = request.frame.page
        except Exception:
            return None  # Popup navigation can precede frame creation.
        if owner not in [self.page, *self.popups]:
            self.capture_popup(owner)
        return owner

    def owns_request(self, request):
        return self.request_page(request) in [self.page, *self.popups]

    def clicked_url(self, url):
        if self.control_filename:
            return (
                unquote(urlsplit(url).path.rsplit("/", 1)[-1]) == self.control_filename
            )
        if url in self.targets:
            return True
        parameter = self.policy.supplement_added_query_parameter
        if not parameter:
            return False
        actual = urlsplit(url)
        query = parse_qsl(actual.query, keep_blank_values=True)
        remaining = [(key, value) for key, value in query if key != parameter]
        if len(query) != len(remaining) + 1:
            return False
        return any(
            actual._replace(query="") == expected._replace(query="")
            and remaining == parse_qsl(expected.query, keep_blank_values=True)
            for expected in map(urlsplit, self.targets)
        )

    def capture_request(self, request):
        if not self.armed:
            return
        root = _request_root(request)
        if root not in self.matched_requests and root is request:
            clicked = self.clicked_url(request.url)
            if not clicked and request.url not in self.redirect_targets:
                return
            # Register a candidate before opener() can dispatch nested events.
            # A known unrelated page can never contribute a response.
            if clicked:
                self.matched_requests.add(root)
            owner = self.request_page(request)
            if owner is not None and owner not in [self.page, *self.popups]:
                self.matched_requests.discard(root)
                return
            redirect_owners = self.redirect_targets.get(request.url, set())
            if (owner is not None and owner in redirect_owners) or (
                None in redirect_owners and request.is_navigation_request()
            ):
                self.matched_requests.add(root)
        if root in self.matched_requests:
            self.request_urls.add(request.url)
            if self.direct_target:
                # A reload can deliver a different status and headers at the
                # exact same URL. Retire the previous request's metadata.
                if (
                    self.latest_response is not None
                    and self.latest_response.url == request.url
                ):
                    self.latest_response = None
                if (
                    self.pending_response is not None
                    and self.pending_response.url == request.url
                ):
                    self.pending_response = None

    def capture_response(self, candidate):
        if (
            not self.armed
            or _request_root(candidate.request) not in self.matched_requests
        ):
            return
        owner = self.request_page(candidate.request)
        if owner is not None and owner not in [self.page, *self.popups]:
            return
        if 300 <= candidate.status < 400:
            location = candidate.headers.get("location")
            # The browser can report the popup's entire redirect chain before it
            # has a frame. Keep its Location for the next navigation. A
            # frameless final response still needs an owned page or download.
            if location and (
                owner is not None or candidate.request.is_navigation_request()
            ):
                url = urldefrag(urljoin(candidate.url, location)).url
                self.redirect_targets.setdefault(url, set()).add(owner)
            return
        if owner is not None:
            if self.direct_target and candidate.request.redirected_from is not None:
                self.redirect_targets.setdefault(candidate.url, set()).add(owner)
            if self.click_started is not None:
                self.record_elapsed("click_to_response", self.click_started)
            self.latest_response = candidate
            self.pending_response = None
        elif candidate.request.is_navigation_request():
            self.pending_response = candidate

    def capture_finished(self, request):
        if self.armed and _request_root(request) in self.matched_requests:
            self.finished.add(request)

    def download_match(self, candidate):
        owner = candidate.page
        if owner not in [self.page, *self.popups]:
            return False, ""
        url = candidate.url
        linked = (
            self.clicked_url(url)
            or url in self.request_urls
            or owner in self.redirect_targets.get(url, ())
            or (self.latest_response is not None and url == self.latest_response.url)
        )
        # Chromium's HTML download handoff can expose only the final URL.
        filename = (
            _verified_supplement_filename(self.target, url)
            if self.policy.supplement_download_query_fallback
            else ""
        )
        if (
            self.control_filename
            and candidate.suggested_filename == self.control_filename
        ):
            return True, self.control_filename
        return linked, filename

    def capture_download(self, candidate):
        if self.armed and (any(self.download_match(candidate))):
            self.downloads.append(candidate)
            if (
                self.pending_response is not None
                and self.pending_response.url == candidate.url
            ):
                self.latest_response = self.pending_response
                self.record_elapsed("click_to_response", self.click_started)

    def listen(self, owner, event, callback):
        owner.on(event, callback)
        self.listeners.append((owner, event, callback))

    def capture_owned_popup(self, popup):
        if self.armed and popup not in self.popups:
            self.popups.append(popup)
            self.listen(popup, "download", self.capture_download)
            self.listen(popup, "popup", self.capture_owned_popup)
            if self.pending_response is not None and self.owns_request(
                self.pending_response.request
            ):
                self.latest_response = self.pending_response

    def capture_popup(self, popup):
        if self.armed and popup.opener() in [self.page, *self.popups]:
            self.capture_owned_popup(popup)

    def record_failure(self, reason, *, body=b"", **details):
        self.record_remaining()
        headers = _browser_response_headers(self.response)
        self.fetcher._record_response_failure(
            self.file_url,
            status=_browser_response_status(self.response),
            content_type=headers.get("content-type", ""),
            final_url=str(self.response.url)
            if self.response is not None
            else str(self.page.url),
            body=body,
            reason=reason,
        )
        diagnostic = dict(self.fetcher.failure_for(self.file_url) or {})
        diagnostic.pop("source_url", None)
        self.fetcher._record_failure(
            self.file_url, **{**diagnostic, **self.route, **details}
        )

    def prepare_control(self):
        self.route["source_page_reused"] = bool(
            self.click_page_url
            and urldefrag(str(self.page.url)).url == urldefrag(self.click_page_url).url
        )
        if self.click_page_url and not self.route["source_page_reused"]:
            # A publisher's pending scripts must not prevent use of an already
            # rendered attachment control. Link/body readiness is checked below.
            navigate_page(
                self.page,
                self.click_page_url,
                wait_until="commit",
                timeout=self.remaining_ms(),
            )
        self.record_elapsed("navigation", self.phase_started)
        self.phase_started = time.monotonic()
        self.click_page_url = str(self.page.url)
        self.route["click_page_url"] = redact_url_for_cache(self.click_page_url)
        link, filename_control, urls = self._find_control()
        self.click_page_url = str(self.page.url)
        self.route["click_page_url"] = redact_url_for_cache(self.click_page_url)
        raw_href = link.get_attribute(
            "href", timeout=self.remaining_ms()
        ) or link.get_attribute("data-url", timeout=self.remaining_ms())
        if filename_control:
            if not raw_href or raw_href.startswith(("javascript:", "#")):
                raw_href = self.file_url
            self.route["attachment_label"] = link.inner_text(
                timeout=self.remaining_ms()
            ) or str(self.asset.get("doi") or self.asset.get("filename_hint") or "")
        if not raw_href:
            raise ValueError("Supplementary control has no target URL.")
        self.target = urljoin(self.click_page_url, raw_href)
        self.targets.update(
            urls
            if self.policy.supplement_ignore_tracking_query and filename_control
            else [self.target]
        )
        if self.target not in urls and not (
            self.policy.supplement_ignore_tracking_query
            and filename_control
            and self.matches_target(self.target)
        ):
            raise ValueError("Supplementary control target changed.")
        visible_link = link
        if (
            self.policy.supplement_link is None
            and not filename_control
            and not self.policy.supplement_exact_href
        ):
            value = json.dumps(raw_href)
            visible_link = self.page.locator(
                f"a[href={value}]:visible, a[data-url={value}]:visible, "
                f"button[data-url={value}]:visible"
            ).first
        if self.policy.supplement_reveal is not None:
            self.policy.supplement_reveal(
                self.page, link, visible_link, self.remaining_ms
            )
        link = visible_link
        if self.article_session is not None and not self.article_session.accepted_at(
            self.click_page_url
        ):
            raise ArticlePageInvalidated()
        self.record_elapsed("control_readiness", self.phase_started)
        # Aliases are only used to verify the existing control's identity.
        # Capture exclusively its actual clicked URL and ensuing redirects.
        self.targets.clear()
        self.route.update(
            original_href=redact_url_for_cache(raw_href),
            click_target_url=redact_url_for_cache(self.target),
        )
        return link

    def _find_control(self):
        urls = list(
            dict.fromkeys(
                urljoin(self.click_page_url, str(value))
                for value in (
                    self.asset.get("source_href"),
                    self.asset.get("original_url"),
                    self.file_url,
                    self.asset.get("url"),
                    self.asset.get("download_url"),
                )
                if value
            )
        )
        if urldefrag(self.file_url).url == urldefrag(
            self.click_page_url
        ).url and self.asset.get("filename_hint"):
            self.control_filename = str(self.asset["filename_hint"])
            scope = (
                self.page.locator(self.policy.supplement_control_scope)
                if self.policy.supplement_control_scope
                else self.page
            )
            link = scope.get_by_role(
                "button", name=self.control_filename, exact=True
            ).or_(scope.get_by_role("link", name=self.control_filename, exact=True))
            filename_control = True
        elif self.policy.supplement_link is not None:
            link = self.policy.supplement_link(
                self.page,
                urls,
                self.remaining_ms,
                self.set_phase,
                **(
                    {"control_selector": self.asset["source_control_selector"]}
                    if self.asset.get("source_control_selector")
                    else {}
                ),
                **({"article_ready": True} if self.article_session is not None else {}),
            )
            filename_control = False
        else:
            self.phase = "link_missing"
            link, filename_control = _page_link(
                self.page, urls, self.asset, self.policy, self.remaining_ms
            )
        return link, filename_control, urls

    async def interrupt_control_wait(self):
        # A sync locator can auto-wait for the entire click deadline. Wake it
        # on its owning browser loop when the request is explicitly cancelled.
        while not self.fetcher._runtime_context.cancelled:
            await asyncio.sleep(0.05)
        await self.page._impl_obj.close(False, "Request cancelled")

    def _activate(self, link):
        self.targets.add(self.target)
        # Context listeners capture the popup's first response as well as
        # same-page navigation; install them before activating the link.
        self.listen(self.context, "response", self.capture_response)
        self.listen(self.context, "request", self.capture_request)
        self.listen(self.context, "requestfinished", self.capture_finished)
        self.listen(self.context, "page", self.capture_popup)
        self.listen(self.page, "download", self.capture_download)
        # The owning page's popup event also identifies rel=noopener windows.
        self.listen(self.page, "popup", self.capture_owned_popup)
        self.armed = True
        self.phase = "download_timeout"
        self.click_started = time.monotonic()
        if self.direct_target:
            # Drive navigation on the existing browser loop. The download can
            # finish even when the navigation promise never settles.
            self.navigation = self.page._loop.create_task(
                self.page._impl_obj.goto(
                    self.target,
                    self.remaining_ms(),
                    "commit",
                    self.click_page_url or None,
                )
            )
        else:
            with managed_action(self.page, timeout_ms=self.remaining_ms()):
                if self.policy.supplement_activate is not None:
                    self.policy.supplement_activate(self.page, link, self.remaining_ms)
                else:
                    # A trusted pointer action gives target=_blank its user activation;
                    # a synthetic DOM click can be silently blocked by the browser.
                    link.click(no_wait_after=True, timeout=self.remaining_ms())
            if self.cancellation_watch is not None:
                self.cancellation_watch.cancel()

    def _match_download(self):
        download = None
        verified_filename = ""
        for item in self.downloads:
            if self.response is not None and item.url != self.response.url:
                continue
            linked, filename = self.download_match(item)
            if linked or (filename and download is None):
                download, verified_filename = item, filename
                if linked:
                    break
        return download, verified_filename

    def _save_download(self, download, headers):
        directory = (
            self.asset_request.staging_dir
            if self.asset_request
            else self.fetcher._standalone_download_dir()
        )
        directory.mkdir(parents=True, exist_ok=True)
        self.staging_path = unique_asset_staging_path(directory)
        length = headers.get("content-length", "")
        if self.asset_request is not None:
            self.reservation = self.asset_request.asset_budget.reserve(
                declared_bytes=int(length) if length.isdigit() else None
            )
            self.reservation.register_staging(self.staging_path)
        call_browser_operation(
            download,
            "save_as",
            str(self.staging_path),
            deadline=self.deadline,
            cancel_check=self.remaining_ms,
        )
        size = self.staging_path.stat().st_size
        if self.reservation is not None:
            self.reservation.consume(size)
            self.reservation.reconcile_actual()
        with self.staging_path.open("r+b") as stream:
            body = stream.read(8192)
            os.fsync(stream.fileno())
        self.route["capture_event"] = "download"
        return body, size

    def _read_inline_response(self, headers, status):
        self.route["capture_event"] = "inline_response"
        mime_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if mime_type == "text/plain" and status == 200:
            # Chromium can transcode a binary file served as text.
            with refetch_browser_response(
                self.context, self.response, timeout_ms=self.remaining_ms()
            ) as refreshed:
                headers = _browser_response_headers(refreshed)
                body = call_browser_operation(
                    refreshed,
                    "body",
                    deadline=self.deadline,
                    cancel_check=self.remaining_ms,
                )
            self.route["bytes_transport"] = "browser_request"
        else:
            try:
                body = call_browser_operation(
                    self.response,
                    "body",
                    deadline=self.deadline,
                    cancel_check=self.remaining_ms,
                )
            except Exception:
                if self.direct_target and self.response is not self.latest_response:
                    self.remaining_ms()
                    return None
                raise
        return headers, body

    def _accept_file(
        self,
        verified_filename,
        final_url,
        headers,
        status,
        body,
        size,
        reason,
    ):
        self.record_elapsed("read_bytes", self.bytes_started)
        if (
            reason
            or not body
            or (status is not None and (status >= 400 or status == 206))
        ):
            self.record_failure(
                reason
                or (
                    "empty_response_body"
                    if not body
                    else f"{self.prefix}_download_failed"
                ),
                body=body,
            )
            return None
        if (
            self.asset_request is None
            and self.budget is not None
            and self.budget.max_bytes_per_asset is not None
            and size > self.budget.max_bytes_per_asset
        ):
            self.record_failure("asset_bytes_per_asset_exceeded")
            return None
        length = headers.get("content-length", "")
        if (
            length.isdigit()
            and headers.get("content-encoding", "identity") in ("", "identity")
            and int(length) != size
        ):
            self.record_failure("incomplete_response_body")
            return None
        self.route["final_url"] = redact_url_for_cache(final_url)
        self.fetcher._last_failure_by_url.pop(self.file_url, None)
        result = AssetFetchResponse(
            payload=AssetBinaryPayload(
                body=body,
                downloaded_bytes=size,
                staging_path=self.staging_path,
                reservation=self.reservation,
            ),
            filename_hint=verified_filename,
            recovery_attempts=[
                {"stage": self.route["mode"], "result": "accepted", **self.route}
            ],
            route_diagnostics=dict(self.route),
            diagnostics={
                "status_code": status,
                "headers": headers,
                "url": final_url,
            },
        )
        if self.asset_request is not None and self.staging_path is None:
            result = stage_browser_response(
                SUPPLEMENTARY_KIND, result, request_context=self.asset_request
            )
            self.reservation = result.payload.reservation
        self.remaining_ms()
        self.accepted = True
        return result

    def _wait_for_response(self):
        while True:
            self.remaining_ms()
            self.response = self.latest_response
            if self.navigation is not None and self.navigation.done():
                error = self.navigation.exception()
                self.navigation = None
                if (
                    error
                    and not self.downloads
                    and self.response is None
                    and not any(
                        token in str(error)
                        for token in (
                            "Download is starting",
                            "net::ERR_ABORTED",
                            "NS_BINDING_ABORTED",
                        )
                    )
                ):
                    raise error
            if self.response is None and self.pending_response is not None:
                # A popup navigation request can lack a frame permanently.
                # Its committed URL plus its already verified opener confirms
                # ownership, including a challenge HTML response with no file.
                if any(
                    owner.url == self.pending_response.url
                    and owner.url in self.request_urls
                    for owner in [self.page, *self.popups]
                ):
                    self.response = self.latest_response = self.pending_response
                    self.record_elapsed("click_to_response", self.click_started)
            download, verified_filename = self._match_download()
            # A download manager handoff need not finish the page request.
            # A local path or save_as() supplies the complete file; deadline/cancellation
            # and byte limits are checked before accepting it below.
            if download is not None or (
                self.response is not None and self.response.request in self.finished
            ):
                self.record_elapsed("click_to_response", self.click_started)
                self.bytes_started = time.monotonic()
                headers = (
                    _browser_response_headers(self.response)
                    if self.response is not None
                    else {}
                )
                status = (
                    _browser_response_status(self.response)
                    if self.response is not None
                    else None
                )
                if download is not None:
                    final_url = str(download.url)
                    body, size = self._save_download(download, headers)
                else:
                    assert self.response is not None
                    final_url = str(self.response.url)
                    if "attachment" in headers.get("content-disposition", "").lower():
                        # Wait for the download event within the existing deadline.
                        self.page.wait_for_timeout(min(50, self.remaining_ms()))
                        continue
                    inline = self._read_inline_response(headers, status)
                    if inline is None:
                        continue
                    headers, body = inline
                    size = len(body)
                self.remaining_ms()
                if (
                    self.direct_target
                    and download is None
                    and self.response is not self.latest_response
                ):
                    continue
                self.record_remaining()
                reason = _attachment_block_reason(
                    self.target,
                    headers,
                    body,
                    direct_inline=bool(self.direct_target and download is None),
                )
                if (
                    self.direct_target
                    and download is None
                    and (reason or status in {401, 403, 404, 410})
                    and _direct_page_is_intermediate(status, headers, body)
                ):
                    # Header/body calls pump the browser loop. Consume only
                    # this response, preserving a newer one at the same URL.
                    if self.latest_response is self.response:
                        self.latest_response = None
                    if self.pending_response is self.response:
                        self.pending_response = None
                    self.bytes_started = None
                    continue
                return self._accept_file(
                    verified_filename,
                    final_url,
                    headers,
                    status,
                    body,
                    size,
                    reason,
                )
            self.page.wait_for_timeout(min(50, self.remaining_ms()))

    def run(self):
        if self.page is None or self.context is None:
            self.fetcher._record_failure(
                self.file_url, reason=f"{self.prefix}_page_unavailable", **self.route
            )
            return None
        deadline_token = None
        try:
            link = None
            if self.direct_target:
                self.direct_page = self.context.new_page()
                self.page = self.direct_page
                self.target = self.direct_target
                self.route["target_url"] = redact_url_for_cache(self.target)
            if self.deadline is None:
                self.deadline = time.monotonic() + SUPPLEMENT_ATTEMPT_SECONDS
            deadline_token = attachment_deadline.set(self.deadline)
            if not self.direct_target:
                if self.fetcher._runtime_context is not None and isinstance(
                    getattr(self.page, "_loop", None), asyncio.AbstractEventLoop
                ):
                    self.cancellation_watch = self.page._loop.create_task(
                        self.interrupt_control_wait()
                    )
                link = self.prepare_control()
            self._activate(link)
            return self._wait_for_response()
        except (RequestCancelledError, AssetBudgetExceeded, ArticlePageInvalidated):
            raise
        except Exception as exc:
            if self.fetcher._runtime_context is not None:
                self.fetcher._runtime_context.raise_if_cancelled()
            if (
                not self.direct_target
                and self.article_session is not None
                and self.click_started is None
                and not self.article_session.accepted_at(self.click_page_url)
            ):
                raise ArticlePageInvalidated() from exc
            body = b""
            timed_out = (
                "timeout"
                in (type(exc).__name__ + str(getattr(exc, "kind", ""))).lower()
            )
            if not timed_out and self.response is None and not self.direct_target:
                with contextlib.suppress(Exception):
                    body = self.page.content().encode()[:8192]
            if self.bytes_started is not None:
                self.record_elapsed("read_bytes", self.bytes_started)
            if "navigation" not in self.timings:
                self.record_elapsed("navigation", self.phase_started)
            elif self.click_started is None:
                self.record_elapsed("control_readiness", self.phase_started)
            elif "click_to_response" not in self.timings:
                self.record_elapsed("waiting_for_response", self.click_started)
            self.record_remaining()
            self.route[
                "direct_timed_out" if self.direct_target else "click_timed_out"
            ] = timed_out
            block_reason = (
                supplementary_response_block_reason("text/html", body) if body else None
            )
            self.record_failure(
                block_reason or f"{self.prefix}_{self.phase}",
                body=body,
                error_message=str(exc),
            )
            return None
        finally:
            if deadline_token is not None:
                attachment_deadline.reset(deadline_token)
            self._close()

    def _close(self):
        self.armed = False
        for task in (self.navigation, self.cancellation_watch):
            if task is not None and not task.cancelled():
                if task.done():
                    task.exception()
                else:
                    task.cancel()
        for owner, event, callback in reversed(self.listeners):
            with contextlib.suppress(Exception):
                owner.remove_listener(event, callback)
        for download in self.downloads:
            with contextlib.suppress(Exception):
                download.cancel()
            with contextlib.suppress(Exception):
                download.delete()
        for popup in self.popups:
            with contextlib.suppress(Exception):
                popup.close()
        if self.direct_page is not None:
            with contextlib.suppress(Exception):
                self.direct_page.close()
        if not self.accepted:
            if self.reservation is not None:
                self.reservation.rollback()
            elif self.staging_path is not None:
                self.staging_path.unlink(missing_ok=True)
        # Keep the source directory for the next attachment. A changed
        # document must go through the original navigation and control checks.
        if (
            not self.direct_target
            and self.article_session is not None
            and not self.article_session.is_at(self.click_page_url)
        ):
            self.article_session.invalidate_article()


def capture_browser_attachment(
    fetcher,
    file_url: str,
    asset: Mapping[str, Any],
    *,
    article_session=None,
    direct_target="",
    deadline=None,
):
    return _AttachmentCapture(
        fetcher, file_url, asset, article_session, direct_target, deadline
    ).run()

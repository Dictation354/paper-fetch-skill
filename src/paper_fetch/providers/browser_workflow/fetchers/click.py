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
    navigator_for,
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


def capture_browser_attachment(
    fetcher,
    file_url: str,
    asset: Mapping[str, Any],
    *,
    article_session=None,
    direct_target="",
    deadline=None,
):
    page, context = (
        (article_session.page, article_session.context)
        if article_session is not None
        else (fetcher._page, fetcher._context)
    )
    provider = getattr(fetcher._browser_config, "provider", "")
    policy = browser_asset_policy(provider)
    prefix = "supplement_direct" if direct_target else policy.supplement_failure_prefix
    article_url = str(fetcher._current_seed().get("browser_final_url") or "")
    if not article_url:
        article_url = next(iter(fetcher._seed_urls()), "")
    click_page_url = str(
        asset.get("source_page_url") or asset.get("referer_url") or article_url
    )
    route: dict[str, Any] = {
        "mode": "direct_url" if direct_target else "page_click",
        "click_page_url": redact_url_for_cache(click_page_url),
        "original_href": redact_url_for_cache(
            str(asset.get("source_href") or file_url)
        ),
    }
    if page is None or context is None:
        fetcher._record_failure(file_url, reason=f"{prefix}_page_unavailable", **route)
        return None
    route["article_page_reused"] = article_session is not None
    timings: dict[str, float] = {}
    route["direct_timings_seconds" if direct_target else "click_timings_seconds"] = (
        timings
    )
    phase_started = time.monotonic()
    click_started: float | None = None
    bytes_started: float | None = None

    def record_elapsed(key: str, started: float | None) -> None:
        if started is None:
            return
        timings.setdefault(key, round(time.monotonic() - started, 3))

    def record_remaining() -> None:
        runtime = fetcher._runtime_context
        if deadline is None:
            return
        remaining = max(0, deadline - time.monotonic())
        route[
            "remaining_direct_budget_ms"
            if direct_target
            else "remaining_click_budget_ms"
        ] = int(remaining * 1000)
        if runtime is not None:
            with contextlib.suppress(RequestCancelledError):
                remaining_browser = runtime.browser_remaining_seconds()
                if remaining_browser != float("inf"):
                    route["remaining_browser_budget_ms"] = int(remaining_browser * 1000)

    phase = "article_not_ready"
    latest_response = None
    response = None
    pending_response = None
    detached_response = None
    byparr = (
        getattr(getattr(fetcher, "_browser_config", None), "backend", None) == "byparr"
    )
    control_filename = ""
    finished = set()
    downloads = []
    popups: list[Any] = []
    listeners = []
    armed = False
    targets: set[str] = set()
    redirect_targets: dict[str, set[Any]] = {}
    matched_requests = set()
    request_urls = set()

    def matches_target(url):
        if url in targets:
            return True
        if not policy.supplement_ignore_tracking_query:
            return False
        # IEEE's existing media controls append tracking query parameters.
        # Match the full origin and file path, never a basename or MIME alone.
        parsed = urlsplit(url)
        return any(
            (parsed.scheme, parsed.netloc, parsed.path)
            == (expected.scheme, expected.netloc, expected.path)
            for expected in map(urlsplit, targets)
        )

    def remaining_ms():
        runtime = fetcher._runtime_context
        if runtime is not None:
            runtime.raise_if_cancelled()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Supplementary attachment deadline exceeded.")
        return max(1, int(remaining * 1000))

    def set_phase(value):
        nonlocal phase
        phase = value

    def request_page(request):
        try:
            owner = request.frame.page
        except Exception:
            return None  # Popup navigation can precede frame creation.
        if owner not in [page, *popups]:
            capture_popup(owner)
        return owner

    def owns_request(request):
        return request_page(request) in [page, *popups]

    def request_root(request):
        while request.redirected_from is not None:
            request = request.redirected_from
        return request

    def clicked_url(url):
        if control_filename:
            return unquote(urlsplit(url).path.rsplit("/", 1)[-1]) == control_filename
        if url in targets:
            return True
        parameter = policy.supplement_added_query_parameter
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
            for expected in map(urlsplit, targets)
        )

    def capture_request(request):
        nonlocal latest_response, pending_response
        if not armed:
            return
        root = request_root(request)
        if root not in matched_requests and root is request:
            clicked = clicked_url(request.url)
            if not clicked and request.url not in redirect_targets:
                return
            # Register a candidate before opener() can dispatch nested events.
            # A known unrelated page can never contribute a response.
            if clicked:
                matched_requests.add(root)
            owner = request_page(request)
            if owner is not None and owner not in [page, *popups]:
                matched_requests.discard(root)
                return
            redirect_owners = redirect_targets.get(request.url, set())
            if (owner is not None and owner in redirect_owners) or (
                None in redirect_owners and request.is_navigation_request()
            ):
                matched_requests.add(root)
        if root in matched_requests:
            request_urls.add(request.url)
            if direct_target:
                # A reload can deliver a different status and headers at the
                # exact same URL. Retire the previous request's metadata.
                if latest_response is not None and latest_response.url == request.url:
                    latest_response = None
                if pending_response is not None and pending_response.url == request.url:
                    pending_response = None

    def capture_response(candidate):
        nonlocal latest_response, pending_response
        if not armed or request_root(candidate.request) not in matched_requests:
            return
        owner = request_page(candidate.request)
        if owner is not None and owner not in [page, *popups]:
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
                redirect_targets.setdefault(url, set()).add(owner)
            return
        if owner is not None:
            if direct_target and candidate.request.redirected_from is not None:
                redirect_targets.setdefault(candidate.url, set()).add(owner)
            if click_started is not None:
                record_elapsed("click_to_response", click_started)
            latest_response = candidate
            pending_response = None
        elif candidate.request.is_navigation_request():
            pending_response = candidate

    def capture_finished(request):
        if armed and request_root(request) in matched_requests:
            finished.add(request)

    def download_match(candidate):
        owner = candidate.page
        if owner not in [page, *popups]:
            return False, ""
        url = candidate.url
        linked = (
            clicked_url(url)
            or url in request_urls
            or owner in redirect_targets.get(url, ())
            or (latest_response is not None and url == latest_response.url)
        )
        # Chromium's HTML download handoff can expose only the final URL.
        filename = (
            _verified_supplement_filename(target, url)
            if policy.supplement_download_query_fallback
            else ""
        )
        if control_filename and candidate.suggested_filename == control_filename:
            return True, control_filename
        return linked, filename

    def capture_download(candidate):
        nonlocal latest_response
        if armed and (any(download_match(candidate))):
            downloads.append(candidate)
            if pending_response is not None and pending_response.url == candidate.url:
                latest_response = pending_response
                record_elapsed("click_to_response", click_started)

    def listen(owner, event, callback):
        owner.on(event, callback)
        listeners.append((owner, event, callback))

    def capture_owned_popup(popup):
        nonlocal latest_response
        if armed and popup not in popups:
            popups.append(popup)
            listen(popup, "download", capture_download)
            listen(popup, "popup", capture_owned_popup)
            if pending_response is not None and owns_request(pending_response.request):
                latest_response = pending_response

    def capture_popup(popup):
        if armed and popup.opener() in [page, *popups]:
            capture_owned_popup(popup)

    def record_failure(reason, *, body=b"", **details):
        record_remaining()
        headers = _browser_response_headers(response)
        fetcher._record_response_failure(
            file_url,
            status=_browser_response_status(response),
            content_type=headers.get("content-type", ""),
            final_url=str(response.url) if response is not None else str(page.url),
            body=body,
            reason=reason,
        )
        diagnostic = dict(fetcher.failure_for(file_url) or {})
        diagnostic.pop("source_url", None)
        fetcher._record_failure(file_url, **{**diagnostic, **route, **details})

    def prepare_control():
        nonlocal click_page_url, phase, phase_started, control_filename
        route["source_page_reused"] = bool(
            click_page_url
            and urldefrag(str(page.url)).url == urldefrag(click_page_url).url
        )
        if click_page_url and not route["source_page_reused"]:
            # A publisher's pending scripts must not prevent use of an already
            # rendered attachment control. Link/body readiness is checked below.
            navigate_page(
                page, click_page_url, wait_until="commit", timeout=remaining_ms()
            )
        record_elapsed("navigation", phase_started)
        phase_started = time.monotonic()
        click_page_url = str(page.url)
        route["click_page_url"] = redact_url_for_cache(click_page_url)
        urls = list(
            dict.fromkeys(
                urljoin(click_page_url, str(value))
                for value in (
                    asset.get("source_href"),
                    asset.get("original_url"),
                    file_url,
                    asset.get("url"),
                    asset.get("download_url"),
                )
                if value
            )
        )
        if urldefrag(file_url).url == urldefrag(click_page_url).url and asset.get(
            "filename_hint"
        ):
            control_filename = str(asset["filename_hint"])
            scope = (
                page.locator(policy.supplement_control_scope)
                if policy.supplement_control_scope
                else page
            )
            link = scope.get_by_role("button", name=control_filename, exact=True).or_(
                scope.get_by_role("link", name=control_filename, exact=True)
            )
            filename_control = True
        elif policy.supplement_link is not None:
            link = policy.supplement_link(
                page,
                urls,
                remaining_ms,
                set_phase,
                **(
                    {"control_selector": asset["source_control_selector"]}
                    if asset.get("source_control_selector")
                    else {}
                ),
                **({"article_ready": True} if article_session is not None else {}),
            )
            filename_control = False
        else:
            phase = "link_missing"
            link, filename_control = _page_link(page, urls, asset, policy, remaining_ms)
        click_page_url = str(page.url)
        route["click_page_url"] = redact_url_for_cache(click_page_url)
        raw_href = link.get_attribute(
            "href", timeout=remaining_ms()
        ) or link.get_attribute("data-url", timeout=remaining_ms())
        if filename_control:
            if not raw_href or raw_href.startswith(("javascript:", "#")):
                raw_href = file_url
            route["attachment_label"] = link.inner_text(timeout=remaining_ms()) or str(
                asset.get("doi") or asset.get("filename_hint") or ""
            )
        if not raw_href:
            raise ValueError("Supplementary control has no target URL.")
        target = urljoin(click_page_url, raw_href)
        targets.update(
            urls
            if policy.supplement_ignore_tracking_query and filename_control
            else [target]
        )
        if target not in urls and not (
            policy.supplement_ignore_tracking_query
            and filename_control
            and matches_target(target)
        ):
            raise ValueError("Supplementary control target changed.")
        visible_link = link
        if (
            policy.supplement_link is None
            and not filename_control
            and not policy.supplement_exact_href
        ):
            value = json.dumps(raw_href)
            visible_link = page.locator(
                f"a[href={value}]:visible, a[data-url={value}]:visible, "
                f"button[data-url={value}]:visible"
            ).first
        if policy.supplement_reveal is not None:
            policy.supplement_reveal(page, link, visible_link, remaining_ms)
        link = visible_link
        if article_session is not None and not article_session.accepted_at(
            click_page_url
        ):
            raise ArticlePageInvalidated()
        record_elapsed("control_readiness", phase_started)
        # Aliases are only used to verify the existing control's identity.
        # Capture exclusively its actual clicked URL and ensuing redirects.
        targets.clear()
        route.update(
            original_href=redact_url_for_cache(raw_href),
            click_target_url=redact_url_for_cache(target),
        )
        return link, target

    direct_page = None
    navigation = None
    cancellation_watch = None
    staging_path = None
    reservation = None
    request = browser_asset_request.get()
    budget = (
        request.asset_budget
        if request
        else getattr(fetcher._runtime_context, "asset_budget", None)
    )
    accepted = False

    async def interrupt_control_wait():
        # A sync locator can auto-wait for the entire click deadline. Wake it
        # on its owning browser loop when the request is explicitly cancelled.
        while not fetcher._runtime_context.cancelled:
            await asyncio.sleep(0.05)
        await page._impl_obj.close(False, "Request cancelled")

    deadline_token = None
    try:
        if direct_target:
            direct_page = context.new_page()
            page = direct_page
            target = direct_target
            route["target_url"] = redact_url_for_cache(target)
        if deadline is None:
            deadline = time.monotonic() + SUPPLEMENT_ATTEMPT_SECONDS
        deadline_token = attachment_deadline.set(deadline)
        if not direct_target:
            if fetcher._runtime_context is not None and isinstance(
                getattr(page, "_loop", None), asyncio.AbstractEventLoop
            ):
                cancellation_watch = page._loop.create_task(interrupt_control_wait())
            link, target = prepare_control()
        targets.add(target)
        # Context listeners capture the popup's first response as well as
        # same-page navigation; install them before activating the link.
        listen(context, "response", capture_response)
        listen(context, "request", capture_request)
        listen(context, "requestfinished", capture_finished)
        listen(context, "page", capture_popup)
        listen(page, "download", capture_download)
        # The owning page's popup event also identifies rel=noopener windows.
        listen(page, "popup", capture_owned_popup)
        armed = True
        phase = "download_timeout"
        click_started = time.monotonic()
        if direct_target:
            # Drive navigation on the existing browser loop. The download can
            # finish even when the navigation promise never settles.
            navigation = page._loop.create_task(
                page._impl_obj.goto(
                    target,
                    remaining_ms(),
                    "commit",
                    click_page_url or None,
                )
            )
        else:
            with managed_action(page, timeout_ms=remaining_ms()):
                if policy.supplement_activate is not None:
                    policy.supplement_activate(page, link, remaining_ms)
                else:
                    # A trusted pointer action gives target=_blank its user activation;
                    # a synthetic DOM click can be silently blocked by the browser.
                    link.click(no_wait_after=True, timeout=remaining_ms())
            if cancellation_watch is not None:
                cancellation_watch.cancel()
        while True:
            remaining_ms()
            response = latest_response
            if navigation is not None and navigation.done():
                error = navigation.exception()
                navigation = None
                if (
                    error
                    and not downloads
                    and response is None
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
            if response is None and pending_response is not None:
                # A popup navigation request can lack a frame permanently.
                # Its committed URL plus its already verified opener confirms
                # ownership, including a challenge HTML response with no file.
                if any(
                    owner.url == pending_response.url and owner.url in request_urls
                    for owner in [page, *popups]
                ):
                    response = latest_response = pending_response
                    record_elapsed("click_to_response", click_started)
            download = None
            verified_filename = ""
            for item in downloads:
                if response is not None and item.url != response.url:
                    continue
                linked, filename = download_match(item)
                if linked or (filename and download is None):
                    download, verified_filename = item, filename
                    if linked:
                        break
            # A download manager handoff need not finish the page request.
            # A local path or save_as() supplies the complete file; deadline/cancellation
            # and byte limits are checked before accepting it below.
            if download is not None or (
                response is not None and response.request in finished
            ):
                record_elapsed("click_to_response", click_started)
                bytes_started = time.monotonic()
                headers = (
                    _browser_response_headers(response) if response is not None else {}
                )
                status = (
                    _browser_response_status(response) if response is not None else None
                )
                if download is not None:
                    final_url = str(download.url)
                    directory = (
                        request.staging_dir
                        if request
                        else fetcher._standalone_download_dir()
                    )
                    directory.mkdir(parents=True, exist_ok=True)
                    staging_path = unique_asset_staging_path(directory)
                    length = headers.get("content-length", "")
                    if request is not None:
                        reservation = request.asset_budget.reserve(
                            declared_bytes=int(length) if length.isdigit() else None
                        )
                        reservation.register_staging(staging_path)
                    call_browser_operation(
                        download,
                        "save_as",
                        str(staging_path),
                        deadline=deadline,
                        cancel_check=remaining_ms,
                    )
                    size = staging_path.stat().st_size
                    if reservation is not None:
                        reservation.consume(size)
                        reservation.reconcile_actual()
                    with staging_path.open("r+b") as stream:
                        body = stream.read(8192)
                        os.fsync(stream.fileno())
                    route["capture_event"] = "download"
                else:
                    assert response is not None
                    final_url = str(response.url)
                    if (
                        response is detached_response
                        or "attachment"
                        in headers.get("content-disposition", "").lower()
                    ):
                        # Wait for the download event within the existing deadline.
                        page.wait_for_timeout(min(50, remaining_ms()))
                        continue
                    route["capture_event"] = "inline_response"
                    mime_type = (
                        headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    )
                    if not byparr and mime_type == "text/plain" and status == 200:
                        # Chromium can transcode a binary file served as text.
                        with refetch_browser_response(
                            context, response, timeout_ms=remaining_ms()
                        ) as refreshed:
                            headers = _browser_response_headers(refreshed)
                            body = call_browser_operation(
                                refreshed,
                                "body",
                                deadline=deadline,
                                cancel_check=remaining_ms,
                            )
                        route["bytes_transport"] = "browser_request"
                    else:
                        try:
                            body = call_browser_operation(
                                response,
                                "body",
                                deadline=deadline,
                                cancel_check=remaining_ms,
                            )
                        except Exception as exc:
                            if direct_target and response is not latest_response:
                                remaining_ms()
                                continue
                            if (
                                not byparr
                                or getattr(
                                    navigator_for(page), "_invisible_session", None
                                )
                                is None
                                or not response.request.is_navigation_request()
                                or "Network.getResponseBody: ERROR: cannot find session"
                                not in str(exc)
                            ):
                                raise
                            # The opener can receive the download after its popup detaches.
                            detached_response = response
                            continue
                remaining_ms()
                if (
                    direct_target
                    and download is None
                    and response is not latest_response
                ):
                    continue
                record_remaining()
                reason = supplementary_response_block_reason(
                    headers.get("content-type", ""), body
                )
                if (
                    not reason
                    and (
                        (direct_target and download is None)
                        or not urlsplit(target).path.lower().endswith((".html", ".htm"))
                    )
                    and (
                        "html" in headers.get("content-type", "").lower()
                        or body[:256]
                        .lstrip()
                        .lower()
                        .startswith((b"<!doctype html", b"<html"))
                    )
                ):
                    reason = "unexpected_html"
                if (
                    direct_target
                    and download is None
                    and (reason or status in {401, 403, 404, 410})
                    and _direct_page_is_intermediate(status, headers, body)
                ):
                    # Header/body calls pump the browser loop. Consume only
                    # this response, preserving a newer one at the same URL.
                    if latest_response is response:
                        latest_response = None
                    if pending_response is response:
                        pending_response = None
                    bytes_started = None
                    continue
                record_elapsed("read_bytes", bytes_started)
                if (
                    reason
                    or not body
                    or (status is not None and (status >= 400 or status == 206))
                ):
                    record_failure(
                        reason
                        or (
                            "empty_response_body"
                            if not body
                            else f"{prefix}_download_failed"
                        ),
                        body=body,
                    )
                    return None
                if download is None:
                    size = len(body)
                if (
                    request is None
                    and budget is not None
                    and budget.max_bytes_per_asset is not None
                    and size > budget.max_bytes_per_asset
                ):
                    record_failure("asset_bytes_per_asset_exceeded")
                    return None
                length = headers.get("content-length", "")
                if (
                    length.isdigit()
                    and headers.get("content-encoding", "identity") in ("", "identity")
                    and int(length) != size
                ):
                    record_failure("incomplete_response_body")
                    return None
                route["final_url"] = redact_url_for_cache(final_url)
                fetcher._last_failure_by_url.pop(file_url, None)
                result = AssetFetchResponse(
                    payload=AssetBinaryPayload(
                        body=body,
                        downloaded_bytes=size,
                        staging_path=staging_path,
                        reservation=reservation,
                    ),
                    filename_hint=verified_filename,
                    recovery_attempts=[
                        {"stage": route["mode"], "result": "accepted", **route}
                    ],
                    route_diagnostics=dict(route),
                    diagnostics={
                        "status_code": status,
                        "headers": headers,
                        "url": final_url,
                    },
                )
                if request is not None and staging_path is None:
                    result = stage_browser_response(
                        SUPPLEMENTARY_KIND, result, request_context=request
                    )
                    reservation = result.payload.reservation
                remaining_ms()
                accepted = True
                return result
            page.wait_for_timeout(min(50, remaining_ms()))
    except (RequestCancelledError, AssetBudgetExceeded, ArticlePageInvalidated):
        raise
    except Exception as exc:
        if fetcher._runtime_context is not None:
            fetcher._runtime_context.raise_if_cancelled()
        if (
            not direct_target
            and article_session is not None
            and click_started is None
            and not article_session.accepted_at(click_page_url)
        ):
            raise ArticlePageInvalidated() from exc
        body = b""
        timed_out = (
            "timeout" in (type(exc).__name__ + str(getattr(exc, "kind", ""))).lower()
        )
        if not timed_out and response is None and not direct_target:
            with contextlib.suppress(Exception):
                body = page.content().encode()[:8192]
        if bytes_started is not None:
            record_elapsed("read_bytes", bytes_started)
        if "navigation" not in timings:
            record_elapsed("navigation", phase_started)
        elif click_started is None:
            record_elapsed("control_readiness", phase_started)
        elif "click_to_response" not in timings:
            record_elapsed("waiting_for_response", click_started)
        record_remaining()
        route["direct_timed_out" if direct_target else "click_timed_out"] = timed_out
        block_reason = (
            supplementary_response_block_reason("text/html", body) if body else None
        )
        record_failure(
            block_reason or f"{prefix}_{phase}", body=body, error_message=str(exc)
        )
        return None
    finally:
        if deadline_token is not None:
            attachment_deadline.reset(deadline_token)
        armed = False
        for task in (navigation, cancellation_watch):
            if task is not None and not task.cancelled():
                if task.done():
                    task.exception()
                else:
                    task.cancel()
        for owner, event, callback in reversed(listeners):
            with contextlib.suppress(Exception):
                owner.remove_listener(event, callback)
        for download in downloads:
            with contextlib.suppress(Exception):
                download.cancel()
            with contextlib.suppress(Exception):
                download.delete()
        for popup in popups:
            with contextlib.suppress(Exception):
                popup.close()
        if direct_page is not None:
            with contextlib.suppress(Exception):
                direct_page.close()
        if not accepted:
            if reservation is not None:
                reservation.rollback()
            elif staging_path is not None:
                staging_path.unlink(missing_ok=True)
        # Keep the source directory for the next attachment. A changed
        # document must go through the original navigation and control checks.
        if (
            not direct_target
            and article_session is not None
            and not article_session.is_at(click_page_url)
        ):
            article_session.invalidate_article()

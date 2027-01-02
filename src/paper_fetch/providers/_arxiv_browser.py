"""Page navigation and bounded same-origin file reads in the platform browser."""

from __future__ import annotations

import base64
import time
from contextlib import contextmanager
from dataclasses import replace
from io import BytesIO
from urllib.parse import urljoin, urlsplit

from ..asset_budget import AssetBudgetExceeded
from ..http import RequestCancelledError, RequestFailure
from ..http.provider_policy import provider_request_policy
from ..pdf_file import PdfFile
from ..quality.access_boundary import raise_for_paywall
from .base import ProviderFailure
from .browser_runtime.api import load_runtime_config
from .browser_runtime.context import browser_context
from .browser_runtime.navigation import call_browser_operation, navigate_page
from .browser_runtime.types import fulltext_browser_config

# Use a renderer stream so large e-prints never have to cross Playwright's
# protocol as a single response. Closing the page aborts any pending read.
_OPEN_FILE = """async ([url, accept]) => {
    const response = await fetch(url, {mode: 'same-origin', headers: {Accept: accept}});
    window.fileReader = response.body?.getReader();
    return {url: response.url, status_code: response.status,
            headers: Object.fromEntries(response.headers.entries())};
}"""
_READ_CHUNK = """async () => {
    const {done, value} = await window.fileReader.read();
    if (done) return null;
    let binary = '';
    for (let i = 0; i < value.length; i += 8192)
        binary += String.fromCharCode(...value.subarray(i, i + 8192));
    return btoa(binary);
}"""


class ArxivBrowser:
    def __init__(self, context, arxiv_id, *, fulltext=False):
        self.runtime = context
        self.config = load_runtime_config(context.env, provider="arxiv", doi=arxiv_id)
        if fulltext:
            self.config = replace(
                self.config,
                browser_budget_ms=fulltext_browser_config(
                    self.config
                ).browser_budget_ms,
            )

    def _pace(self, route):
        policy = provider_request_policy("arxiv", route)
        self.runtime.transport._wait_for_rate_slot(
            policy.cooldown_scope, policy.minimum_interval_seconds, None
        )
        self.runtime.raise_if_cancelled()
        return policy.timeout_seconds

    @contextmanager
    def _page(self, url, *, config):
        self.runtime.raise_if_cancelled()
        try:
            with browser_context(config, runtime_context=self.runtime) as session:
                page = session.context.new_page()
                try:
                    yield page
                finally:
                    page.close()
        except (
            ProviderFailure,
            RequestCancelledError,
            AssetBudgetExceeded,
            RequestFailure,
        ):
            raise
        except Exception as exc:
            raise RequestFailure(
                None, f"arXiv browser read failed for {url}: {exc}", url=url
            ) from exc

    def read_page(self, url):
        path = urlsplit(url).path
        config = self.config
        timeout_ms = config.timeout_ms
        if path.startswith(("/abs/", "/src/")):
            route = "browser_abstract" if path.startswith("/abs/") else "source_assets"
            timeout_ms = min(timeout_ms, self._pace(route) * 1000)
        else:
            config = fulltext_browser_config(config)
            timeout_ms = config.timeout_ms
        with self._page(url, config=config) as page:
            # HTML objects and iframes can initiate file transfers just like images.
            # Fetch body assets separately under the selected profile and byte budget.
            page.route(
                "**/*",
                lambda route: (
                    route.fallback()
                    if route.request.resource_type == "script"
                    or (
                        route.request.resource_type == "document"
                        and route.request.frame == page.main_frame
                    )
                    else route.abort()
                ),
            )
            response = navigate_page(
                page,
                url,
                timeout_ms=timeout_ms,
                wait_until="domcontentloaded",
            )
            self.runtime.raise_if_cancelled()
            if response is None:
                raise RequestFailure(None, f"No document response for {url}", url=url)
            body = page.content().encode()
            raise_for_paywall(body, source_url=page.url, provider="arxiv")
            if response.status >= 400:
                raise RequestFailure(
                    response.status,
                    f"HTTP {response.status} for {url}",
                    body=body,
                    headers=response.headers,
                    url=page.url,
                )
            return dict(
                body=body,
                headers=response.headers,
                url=page.url,
                status_code=response.status,
            )

    def _file(self, url, output, *, headers, timeout, limit, config, options=None):
        with self._page(url, config=config) as page:
            # A local empty document at the file's origin permits renderer fetch
            # without navigating a PDF viewer or executing an ancillary HTML file.
            origin_page = urljoin(url, "/.paper-fetch-download")
            page.route(
                origin_page,
                lambda route: route.fulfill(
                    content_type="text/html", body="<html></html>"
                ),
            )
            page.goto(origin_page, wait_until="commit", timeout=config.timeout_ms)
            deadline = time.monotonic() + min(
                timeout or config.timeout_ms / 1000, config.timeout_ms / 1000
            )

            def evaluate(script, argument=None):
                return call_browser_operation(
                    page,
                    "evaluate",
                    script,
                    argument,
                    deadline=deadline,
                    cancel_check=self.runtime.raise_if_cancelled,
                )

            result = evaluate(_OPEN_FILE, [url, (headers or {}).get("Accept", "*/*")])
            if result["status_code"] >= 400:
                raise RequestFailure(
                    result["status_code"],
                    f"HTTP {result['status_code']} for {url}",
                    headers=result["headers"],
                    url=result["url"],
                )
            if "/anc/" in url and result["url"] != url:
                raise RequestFailure(
                    None,
                    "arXiv ancillary file redirected to a different identity or path.",
                    url=result["url"],
                )
            length = result["headers"].get("content-length")
            if length and options and options.on_content_length:
                options.on_content_length(int(length))
            if limit is not None and length and int(length) > limit:
                raise RequestFailure(None, f"Response exceeds {limit} bytes", url=url)
            preview = bytearray()
            while (encoded := evaluate(_READ_CHUNK)) is not None:
                chunk = base64.b64decode(encoded)
                if options and options.on_chunk:
                    options.on_chunk(len(chunk))
                if limit is not None and output.tell() + len(chunk) > limit:
                    raise RequestFailure(
                        None, f"Response exceeds {limit} bytes", url=url
                    )
                output.write(chunk)
                preview.extend(chunk[: 8192 - len(preview)])
            result.update(body_preview=bytes(preview), downloaded_bytes=output.tell())
            return result

    def request(
        self, method, url, *, headers=None, timeout=None, request_policy=None, **kwargs
    ):
        # Candidate page and ancillary index readers use the shared GET interface.
        return self.read_page(url)

    def read_bitmap(self, url):
        if self.runtime.download_profile not in {"body", "all"}:
            return None
        budget = self.runtime.asset_budget
        maximum = 16 * 1024 * 1024
        output = BytesIO()
        try:
            response = self._file(
                url,
                output,
                headers={"Accept": "image/png"},
                timeout=self._pace("source_assets"),
                limit=min(budget.max_bytes_per_asset or maximum, maximum),
                config=self.config,
            )
        except RequestFailure:
            return None
        if (
            response["status_code"] != 200
            or response["url"] != url
            or response["headers"].get("content-type", "").split(";")[0].lower()
            != "image/png"
        ):
            return None
        return output.getvalue()

    def read_file(self, url, *, limit):
        source = PdfFile()
        try:
            with source.path.open("xb") as output:
                result = self._file(
                    url,
                    output,
                    headers={"Accept": "application/pdf"},
                    timeout=None,
                    limit=limit,
                    config=fulltext_browser_config(self.config),
                )
                return {**result, "body": result["body_preview"], "pdf_file": source}
        except BaseException:
            source.cleanup()
            raise

    def stream_to_file(self, method, url, destination, *, headers=None, options):
        timeout = self._pace("source_assets")
        limit = options.request_policy.max_response_bytes
        with destination.open("xb") as output:
            try:
                result = self._file(
                    url,
                    output,
                    headers=headers,
                    timeout=options.timeout or timeout,
                    limit=limit,
                    config=self.config,
                    options=options,
                )
            except BaseException:
                output.close()
                destination.unlink(missing_ok=True)
                raise
        return {**result, "staging_path": str(destination)}

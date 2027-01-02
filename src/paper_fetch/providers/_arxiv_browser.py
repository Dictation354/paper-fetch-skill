"""Page navigation and bounded same-origin file reads in the platform browser."""

from __future__ import annotations

from dataclasses import replace
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

from ..http import RequestFailure
from ..http.provider_policy import provider_request_policy
from ..pdf_file import PdfFile
from ..quality.access_boundary import raise_for_paywall
from .browser_runtime.api import load_runtime_config
from .browser_runtime.context import open_browser_context
from .browser_runtime.types import fulltext_browser_config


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

    def read_page(self, url):
        path = urlsplit(url).path
        config = self.config
        if path.startswith(("/abs/", "/src/")):
            route = "browser_abstract" if path.startswith("/abs/") else "source_assets"
            timeout_ms = min(config.timeout_ms, self._pace(route) * 1000)
        else:
            config = fulltext_browser_config(config)
            timeout_ms = config.timeout_ms
        _, context = open_browser_context(config, runtime_context=self.runtime)
        result = context.manager.call("source", {"url": url}, timeout_ms=timeout_ms)
        body = result["html"].encode()
        raise_for_paywall(body, source_url=result["url"], provider="arxiv")
        if result["status"] is not None and result["status"] >= 400:
            raise RequestFailure(
                result["status"],
                f"HTTP {result['status']} for {url}",
                body=body,
                headers=result["headers"],
                url=result["url"],
            )
        return {
            "body": body,
            "headers": result["headers"],
            "url": result["url"],
            "status_code": result["status"],
        }

    def _file(self, url, output, *, headers, timeout, limit, config, options=None):
        _, context = open_browser_context(config, runtime_context=self.runtime)
        result = context.manager.call(
            "source",
            {"url": url, "file": True, "limit": limit},
            timeout_ms=int(
                min(timeout or config.timeout_ms / 1000, config.timeout_ms / 1000)
                * 1000
            ),
        )
        if result["status_code"] is not None and result["status_code"] >= 400:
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
        preview = bytearray()
        path = Path(result.pop("path"))
        try:
            with path.open("rb") as incoming:
                while chunk := incoming.read(256 * 1024):
                    self.runtime.raise_if_cancelled()
                    if options and options.on_chunk:
                        options.on_chunk(len(chunk))
                        self.runtime.raise_if_cancelled()
                    if limit is not None and output.tell() + len(chunk) > limit:
                        raise RequestFailure(
                            None, f"Response exceeds {limit} bytes", url=url
                        )
                    output.write(chunk)
                    preview.extend(chunk[: 8192 - len(preview)])
        finally:
            path.unlink(missing_ok=True)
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

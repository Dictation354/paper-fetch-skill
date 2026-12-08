"""Exercise Springer attachment transfers through the real HTTP scheduler."""

import hashlib
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from paper_fetch.http import HttpRequestPolicy, HttpStreamOptions, HttpTransport
from paper_fetch.http.errors import RequestCancelledError, RequestFailure
from paper_fetch.http.ranges import RangeDownloads, TransferProgress
from paper_fetch.http.transport import request_cancel_check
from paper_fetch.http.url_policy import SafeRemoteUrlPolicy, ValidatedRemoteUrl
from paper_fetch.providers._springer_assets import download_assets_for_springer
from paper_fetch.runtime import RuntimeContext

BODY = bytes(range(251)) * 18000
LARGE_BODY = BODY * 4
ETAG = '"test-version"'


@pytest.fixture
def range_server(monkeypatch):
    requests = []
    active = peak = 0
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_HEAD(self):
            body = LARGE_BODY if self.path == "/data.xlsx" else BODY
            with lock:
                requests.append(("HEAD", self.path, None))
            self.send_response(200)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header(
                "ETag", 'W/"test-version"' if self.path == "/weak.pdf" else ETAG
            )
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()

        def do_GET(self):
            nonlocal active, peak
            header = self.headers.get("Range")
            body = LARGE_BODY if self.path == "/data.xlsx" else BODY
            measured = self.path in {"/supp.pdf", "/data.xlsx"}
            with lock:
                requests.append(("GET", self.path, header))
                request_count = requests.count(("GET", self.path, header))
                active += int(measured)
                peak = max(peak, active)
            try:
                if header and self.path == "/limited.pdf":
                    self.send_response(429)
                    self.send_header("Retry-After", "0")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if header:
                    assert self.headers["If-Range"] == ETAG
                    assert self.headers["Accept-Encoding"] == "identity"
                    first, last = map(
                        int, re.fullmatch(r"bytes=(\d+)-(\d+)", header).groups()
                    )
                    if self.path != "/changed.pdf":
                        data = body[first : last + 1]
                        self.send_response(206)
                        self.send_header(
                            "Content-Range", f"bytes {first}-{last}/{len(body)}"
                        )
                        self.send_header("ETag", ETAG)
                    else:
                        data = body
                        self.send_response(200)
                        self.send_header("ETag", '"updated"')
                else:
                    self.send_response(200)
                    data = body
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if (
                    header
                    and first == 0
                    and (
                        self.path == "/short.pdf"
                        or (self.path == "/retry.pdf" and request_count == 1)
                    )
                ):
                    self.wfile.write(data[:1024])
                    return
                if header:
                    time.sleep(0.06)
                with suppress(BrokenPipeError, ConnectionResetError):
                    for start in range(0, len(data), 128 * 1024):
                        self.wfile.write(data[start : start + 128 * 1024])
                        if self.path == "/cancel.pdf":
                            time.sleep(0.005)
            finally:
                with lock:
                    active -= int(measured)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    base = f"http://127.0.0.1:{server.server_port}"
    original_validate = SafeRemoteUrlPolicy.validate

    def validate_local(self, url, **kwargs):
        if url.startswith(base + "/"):
            return ValidatedRemoteUrl(
                url=url,
                scheme="http",
                host="127.0.0.1",
                port=server.server_port,
                addresses=("127.0.0.1",),
            )
        return original_validate(self, url, **kwargs)

    monkeypatch.setattr(SafeRemoteUrlPolicy, "validate", validate_local)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield base, requests, lambda: peak
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


def test_attachment_batch_shares_segments_and_publishes_verified_bytes(
    range_server, tmp_path
):
    base, requests, peak = range_server
    assets = [
        {"kind": "supplementary", "url": base + "/supp.pdf"},
        {
            "kind": "supplementary",
            "asset_kind": "source_data",
            "url": base + "/data.xlsx",
        },
        {"kind": "supplementary", "url": base + "/changed.pdf"},
        {"kind": "supplementary", "url": base + "/weak.pdf"},
    ]
    transport = HttpTransport(per_host_concurrency=2)
    diagnostics = []
    with RuntimeContext(env={}, transport=transport, download_dir=tmp_path) as context:
        result = download_assets_for_springer(
            transport,
            article_id="10.1038/test",
            assets=assets,
            output_dir=tmp_path,
            user_agent="test",
            runtime_context=context,
            transfer_diagnostics=diagnostics,
        )
        assert context.asset_budget.snapshot()["retained_files"] == 4
        assert context.asset_budget.snapshot()["retained_bytes"] == len(BODY) * 3 + len(
            LARGE_BODY
        )
    assert not result["asset_failures"]
    for asset, expected in zip(
        result["assets"], (BODY, LARGE_BODY, BODY, BODY), strict=True
    ):
        assert (
            hashlib.sha256(Path(asset["path"]).read_bytes()).digest()
            == hashlib.sha256(expected).digest()
        )
    assert peak() == 2
    assert sum(bool(header) for _, url, header in requests if url == "/supp.pdf") == 4
    data_ranges = [
        header for _, url, header in requests if url == "/data.xlsx" and header
    ]
    assert len(data_ranges) == 18
    assert "bytes=0-1048575" in data_ranges
    assert ("GET", "/changed.pdf", None) in requests
    assert len([entry for entry in requests if entry[1] == "/weak.pdf"]) == 2
    assert (
        next(d for d in diagnostics if d["url"].endswith("changed.pdf"))[
            "range_fallback"
        ]
        == "response_mismatch"
    )
    assert not list(tmp_path.rglob(".paper-fetch-range-*"))
    assert not list(tmp_path.rglob("*.part"))


def test_single_connection_skips_head(range_server, tmp_path):
    base, requests, _ = range_server
    transport = HttpTransport()
    with RuntimeContext(
        env={"PAPER_FETCH_ASSET_DOWNLOAD_CONCURRENCY": "1"},
        transport=transport,
        download_dir=tmp_path,
    ) as context:
        result = download_assets_for_springer(
            transport,
            article_id="10.1038/test",
            assets=[{"kind": "supplementary", "url": base + "/supp.pdf"}],
            output_dir=tmp_path,
            user_agent="test",
            runtime_context=context,
        )
    assert not result["asset_failures"]
    assert requests == [("GET", "/supp.pdf", None)]


def test_retry_keeps_other_valid_segments(range_server, tmp_path):
    base, requests, _ = range_server
    destination = tmp_path / "retry.pdf"
    progress = TransferProgress(
        base + "/retry.pdf",
        "pdf_download",
        lambda *args, **kwargs: None,
        rate_retries=0,
        transient_retries=1,
    )
    with ThreadPoolExecutor(max_workers=4) as executor:
        response = RangeDownloads(executor, 4).try_ranges(
            HttpTransport(),
            base + "/retry.pdf",
            destination,
            headers={},
            options=HttpStreamOptions(
                request_policy=HttpRequestPolicy(transient_backoff_base_seconds=0),
            ),
            progress=progress,
        )
    assert response["downloaded_bytes"] == len(BODY)
    assert (
        hashlib.sha256(destination.read_bytes()).digest()
        == hashlib.sha256(BODY).digest()
    )
    segments = [header for method, _, header in requests if method == "GET"]
    assert len(segments) == 5 and len(set(segments)) == 4
    assert [len(part["attempts"]) for part in progress.diagnostics["segments"]] == [
        2,
        1,
        1,
        1,
    ]
    assert list(tmp_path.iterdir()) == [destination]


@pytest.mark.parametrize("path", ["/short.pdf", "/limited.pdf", "/cancel.pdf"])
def test_range_failures_never_publish_partial_files(range_server, tmp_path, path):
    base, requests, _ = range_server
    transport = HttpTransport()
    cancel = threading.Event()

    def report(event, **fields):
        if path == "/cancel.pdf" and fields["status"] == "transferring":
            cancel.set()

    if path == "/cancel.pdf":
        # Cancel on a byte callback instead of depending on the update cadence.
        class CancelProgress(TransferProgress):
            def chunk(self, count):
                super().chunk(count)
                cancel.set()

        progress = CancelProgress(base + path, "pdf_download", report, rate_retries=1)
    else:
        progress = TransferProgress(base + path, "pdf_download", report, rate_retries=1)

    destination = tmp_path / "download.pdf"
    token = request_cancel_check.set(cancel.is_set)
    try:
        with ThreadPoolExecutor(max_workers=4) as executor:
            with pytest.raises(
                RequestCancelledError if path == "/cancel.pdf" else RequestFailure
            ) as failure:
                RangeDownloads(executor, 4).try_ranges(
                    transport,
                    base + path,
                    destination,
                    headers={},
                    options=HttpStreamOptions(
                        request_policy=HttpRequestPolicy(
                            retry_on_rate_limit=True,
                            rate_limit_retries=1,
                            max_rate_limit_wait_seconds=1,
                        ),
                    ),
                    progress=progress,
                )
            if path == "/limited.pdf":
                assert failure.value.status_code == 429
                assert len(progress.diagnostics.get("retries", [])) <= 1
    finally:
        request_cancel_check.reset(token)
    assert not destination.exists()
    assert not list(tmp_path.iterdir())
    assert all(header for method, _, header in requests if method == "GET")

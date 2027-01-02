"""Contracts at the finite host/native-service boundary."""

import asyncio
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from paper_fetch.asset_budget import AssetBudgetExceeded
from paper_fetch.failure import FailureDiagnostics
from paper_fetch.http import RequestCancelledError, RequestFailure
from paper_fetch.providers._errors import ProviderFailure
from paper_fetch.providers._pdf_common import PdfFetchFailure
from paper_fetch.providers.browser_runtime import service_client
from paper_fetch.providers.browser_runtime.native_service import BusinessSession
from paper_fetch.providers.browser_runtime.service_transfer import (
    decode,
    encode,
    failure_result,
    restore_failure,
)
from paper_fetch.providers.browser_runtime.types import (
    BrowserRuntimeConfig,
    BrowserRuntimeFailure,
)
from paper_fetch.tracing import TraceEvent


@pytest.mark.parametrize(
    "provider",
    [
        "science",
        "pnas",
        "wiley",
        "aip",
        "ieee",
        "arxiv",
        "elsevier",
        "ams",
    ],
)
def test_solverr_routes_to_service_and_service_does_not_recurse(tmp_path, provider):
    config = BrowserRuntimeConfig(provider, "test", tmp_path, True, None)
    assert service_client.is_remote(config, None)
    assert not service_client.is_remote(config, SimpleNamespace(_solverr_service=True))
    assert not service_client.is_remote(
        BrowserRuntimeConfig(provider, "test", tmp_path, True, None, backend="byparr"),
        None,
    )


@pytest.mark.parametrize("status", [None, 201, 403])
@pytest.mark.parametrize("explicit_timeout", [None, 45000])
def test_native_request_defaults_and_real_response_status(
    tmp_path, status, explicit_timeout
):
    owner = BusinessSession.__new__(BusinessSession)
    owner.config = BrowserRuntimeConfig(
        "science", "test", tmp_path, True, None, solverr_timeout_ms=explicit_timeout
    )
    page = object()
    response = (
        None
        if status is None
        else SimpleNamespace(status=status, url="https://example.test/")
    )
    owner.pages = SimpleNamespace(
        active_slot=None,
        documents=[],
        pdf_responses=[],
        attempts=[],
        response={},
        downloads=[],
        finish=AsyncMock(),
        engine="stealth",
        actual_timeout_ms=60000,
        objects=SimpleNamespace(wrap=lambda value: value),
    )
    owner.diagnostics = {"navigations": []}
    owner.acquire_business = AsyncMock()
    owner.release_business = AsyncMock()

    def native(payload):
        if response is not None:
            owner.pages.response[id(page)] = response
        return {
            "status": "ok",
            "message": "Challenge not detected!",
            "solution": {"status": 200},
        }

    owner.request = Mock(side_effect=native)
    observed = asyncio.run(
        owner.navigate_async(
            SimpleNamespace(_value=page, pages={"chrome": page}),
            "https://example.test/",
            90000,
        )
    )
    assert observed is response
    request = owner.request.call_args.args[0]
    assert request == {
        "cmd": "request.get",
        "session": "paper-fetch",
        "url": "https://example.test/",
        "returnOnlyCookies": True,
        **({"maxTimeout": explicit_timeout} if explicit_timeout else {}),
    }
    record = owner.diagnostics["navigations"][0]
    assert record["response_status"] == status
    assert record["engine"] == "stealth"


@pytest.mark.parametrize(
    "error",
    [
        ProviderFailure(
            "no_access",
            "Publisher access boundary",
            diagnostics=FailureDiagnostics(http_status=403),
            trace=[TraceEvent("fetch", "science", http_status=403)],
        ),
        AssetBudgetExceeded(
            "asset_bytes_total_exceeded", diagnostic={"limit": 42}, fatal=True
        ),
        RequestCancelledError("cancelled"),
        RequestFailure(
            403,
            "denied",
            body=b"denied",
            headers={"test": "value"},
            url="https://example.test",
        ),
        PdfFetchFailure("pdf_download_failed", "failed", details={"status": 403}),
        BrowserRuntimeFailure(
            "solverr_timeout", "deadline exhausted", details={"timeout": 60}
        ),
    ],
)
def test_business_failures_preserve_type_and_fields(error):
    restored = restore_failure(failure_result(error))
    assert type(restored) is type(error)
    assert str(restored) == str(error)
    assert vars(restored) == vars(error)


def test_large_binary_transfer_is_a_private_file(tmp_path):
    content = b"original download\0" * (2 * 1024 * 1024)
    encoded = encode({"body": content}, tmp_path)
    assert "paper_fetch_bytes" in encoded["body"]
    assert decode(encoded, tmp_path) == {"body": content}
    assert not list((tmp_path / "transfers").iterdir())


def test_service_html_returns_existing_result_shape(tmp_path, monkeypatch):
    from paper_fetch.providers.browser_runtime.types import (
        BrowserFetchedHtml,
        BrowserHtmlFetchOptions,
        BrowserHtmlReadiness,
    )

    value = BrowserFetchedHtml(
        source_url="https://example.test",
        final_url="https://example.test",
        html="<article>body</article>",
        response_status=201,
        response_headers={},
        title="paper",
        summary={},
        browser_context_seed={},
        diagnostics={},
    )
    call = Mock(return_value={"html": asdict(value)})
    monkeypatch.setattr(
        service_client,
        "open_browser_context",
        lambda *a, **k: (None, SimpleNamespace(manager=SimpleNamespace(call=call))),
    )
    result = service_client.fetch_html(
        [value.source_url],
        publisher="science",
        config=BrowserRuntimeConfig("science", "test", tmp_path, True, None),
        runtime_context=None,
        readiness=BrowserHtmlReadiness(),
        options=BrowserHtmlFetchOptions(),
    )
    assert result == value
    assert call.call_args.args[0] == "html"


@pytest.mark.parametrize("mode", ["page_click", "direct_then_click", "context_request"])
def test_remote_attachments_keep_their_own_budget(mode, monkeypatch):
    from paper_fetch.providers.browser_runtime.preparation import attachment_deadline
    from paper_fetch.providers.browser_workflow.fetchers.click import (
        SUPPLEMENT_ATTEMPT_SECONDS,
    )

    observed = []

    def fetch(*args, timeout_ms, **kwargs):
        observed.append((attachment_deadline.get(), timeout_ms))

    monkeypatch.setattr(service_client, "_fetch_asset", fetch)
    service_client.fetch_asset(
        SimpleNamespace(_file_fetch_mode=mode),
        "https://example.test/file",
        {},
        kind="file",
    )
    deadline, timeout = observed[0]
    assert (deadline is not None) == (mode != "context_request")
    assert timeout == (
        int(SUPPLEMENT_ATTEMPT_SECONDS * 1000) if mode != "context_request" else None
    )
    assert attachment_deadline.get() is None


def test_native_download_timeout_does_not_cancel_byte_preservation(tmp_path):
    from paper_fetch.providers.browser_runtime.solverr_adapter import NativePages

    async def scenario():
        (tmp_path / "downloads").mkdir()
        release = asyncio.Event()

        async def save(path):
            await release.wait()
            path.write_bytes(b"original bytes")

        download = SimpleNamespace(
            url="https://example.test/file",
            suggested_filename="file",
            save_as=save,
            delete=AsyncMock(),
        )
        page = SimpleNamespace(on=Mock())
        pages = NativePages(tmp_path)
        pages.watch_page("stealth", page)
        page.on.call_args.args[1](download)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(download.path(), 0.001)
        release.set()
        await pages.finish()
        assert Path(await download.path()).read_bytes() == b"original bytes"

    asyncio.run(scenario())

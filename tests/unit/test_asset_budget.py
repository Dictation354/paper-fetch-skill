from __future__ import annotations

import gzip
import hashlib
import sys
import tarfile
import threading
import types
import zipfile
import zlib
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pytest

from paper_fetch.asset_budget import (
    DEFAULT_ASSET_MAX_BYTES_PER_ASSET,
    DEFAULT_ASSET_MAX_BYTES_TOTAL,
    DEFAULT_ASSET_MAX_CONCURRENCY,
    DEFAULT_ASSET_MAX_FILES,
    DEFAULT_ASSET_MAX_PIXELS,
    AssetBudget,
    AssetBudgetExceeded,
)
from paper_fetch.extraction.html.assets import (
    FIGURE_KIND,
    SUPPLEMENTARY_KIND,
    AssetDownloadOptions,
    conversion,
    download_assets,
)
from paper_fetch.extraction.html.assets.state import (
    AssetDownloadResolution,
    resolve_and_collect_downloads_as_completed,
)
from paper_fetch.http import HttpRequestPolicy, HttpStreamOptions, HttpTransport
from paper_fetch.http.errors import RequestFailure
from paper_fetch.http.transport import _PoolCallResult
from paper_fetch.image_tools import SourceImagePathConversion
from paper_fetch.providers import (
    _arxiv_source_archive,
    _arxiv_source_assets,
)
from paper_fetch.reason_codes import (
    ASSET_BYTES_PER_ASSET_EXCEEDED,
    ASSET_BYTES_TOTAL_EXCEEDED,
    ASSET_CANCELLED,
    ASSET_CONTENT_ENCODING_UNSUPPORTED,
    ASSET_FILE_LIMIT_EXCEEDED,
    ASSET_PIXEL_LIMIT_EXCEEDED,
)
from paper_fetch.runtime import RuntimeContext
from tests.support.asset_budget import _FakeStreamResponse


def _transport_with_response(
    monkeypatch: pytest.MonkeyPatch,
    response: _FakeStreamResponse,
    *,
    max_response_bytes: int = 1024,
) -> HttpTransport:
    transport = HttpTransport(max_response_bytes=max_response_bytes)
    monkeypatch.setattr(
        transport,
        "_execute_pool_request",
        lambda _request, *, timeout: _PoolCallResult(response, response.url),
    )
    return transport


def test_asset_budget_defaults_and_route_concurrency_cap() -> None:
    budget = AssetBudget(route_concurrency_cap=2)

    assert budget.max_files is DEFAULT_ASSET_MAX_FILES is None
    assert budget.max_bytes_per_asset is DEFAULT_ASSET_MAX_BYTES_PER_ASSET is None
    assert budget.max_bytes_total is DEFAULT_ASSET_MAX_BYTES_TOTAL is None
    assert budget.max_pixels == DEFAULT_ASSET_MAX_PIXELS == 64_000_000
    assert DEFAULT_ASSET_MAX_CONCURRENCY == 4
    assert budget.max_concurrency == 2
    assert budget.effective_concurrency(8) == 2


def test_failed_candidate_rollback_releases_reserved_bytes() -> None:
    budget = AssetBudget(max_files=2, max_bytes_per_asset=10, max_bytes_total=10)
    reservation = budget.reserve(declared_bytes=8)
    reservation.consume(3)
    reservation.rollback()

    replacement = budget.reserve(declared_bytes=10)
    replacement.consume(10)
    replacement.commit()

    assert budget.snapshot()["retained_bytes"] == 10
    assert budget.snapshot()["retained_files"] == 1


def test_transient_reservation_can_promote_to_retained_file() -> None:
    budget = AssetBudget(max_files=1, max_bytes_per_asset=8, max_bytes_total=8)
    reservation = budget.reserve_transient(declared_bytes=5)
    reservation.consume(3)
    reservation.reconcile_actual()

    assert budget.snapshot()["reserved_bytes"] == 3
    reservation.promote_file()
    reservation.commit()

    assert budget.snapshot()["retained_files"] == 1
    assert budget.snapshot()["retained_bytes"] == 3


def test_asset_reservation_noops_and_stale_tokens_fail_closed() -> None:
    budget = AssetBudget(max_files=4, max_bytes_per_asset=8, max_bytes_total=16)
    reservation = budget.reserve()

    reservation.declare_content_length(-1)
    reservation.consume(0)
    reservation.promote_file()
    reservation.commit()
    reservation.commit()

    stale = budget.reserve()
    stale.rollback()
    with pytest.raises(RuntimeError, match="no longer active"):
        stale.consume(1)


def test_rollback_active_removes_every_registered_staging_path(tmp_path: Path) -> None:
    budget = AssetBudget(max_files=2)
    with_staging = budget.reserve()
    without_staging = budget.reserve()
    staging = tmp_path / "pending.part"
    staging.write_bytes(b"pending")
    with_staging.register_staging(staging)

    budget.rollback_active()

    assert not staging.exists()
    assert budget.snapshot()["reserved_files"] == 0
    with pytest.raises(RuntimeError, match="no longer active"):
        without_staging.consume(1)


def test_admission_counts_129_duplicate_urls_as_129_possible_files() -> None:
    budget = AssetBudget(max_files=128)

    admitted = budget.admit_work(["same-url"] * 129)

    assert sum(admitted) == 128
    assert admitted[-1] is False
    # A later retry subset reuses its first admitted occurrence.
    assert budget.admit_work(["same-url"]) == [True]


def test_total_budget_overrun_cancels_and_removes_all_registered_staging(
    tmp_path: Path,
) -> None:
    budget = AssetBudget(max_files=3, max_bytes_per_asset=10, max_bytes_total=5)
    first_path = tmp_path / "first.part"
    second_path = tmp_path / "second.part"
    first_path.write_bytes(b"first")
    second_path.write_bytes(b"second")
    first = budget.reserve()
    second = budget.reserve()
    first.register_staging(first_path)
    second.register_staging(second_path)
    first.consume(4)

    with pytest.raises(AssetBudgetExceeded) as raised:
        second.consume(2)

    assert raised.value.reason_code == ASSET_BYTES_TOTAL_EXCEEDED
    assert raised.value.fatal is True
    assert budget.cancelled is True
    assert not first_path.exists()
    assert not second_path.exists()


def test_pixel_limit_is_fail_closed() -> None:
    budget = AssetBudget(max_pixels=12)
    reservation = budget.reserve()

    with pytest.raises(AssetBudgetExceeded) as raised:
        reservation.validate_pixels(4, 4)

    assert raised.value.reason_code == ASSET_PIXEL_LIMIT_EXCEEDED
    reservation.rollback()


def test_worker_slots_enforce_route_cap() -> None:
    budget = AssetBudget(max_concurrency=4, route_concurrency_cap=2)
    barrier = threading.Barrier(4)
    release = threading.Event()
    two_entered = threading.Event()
    all_three_entered = threading.Event()
    active = 0
    entered = 0
    peak = 0
    lock = threading.Lock()

    def worker() -> None:
        nonlocal active, entered, peak
        barrier.wait()
        with budget.worker_slot():
            with lock:
                active += 1
                entered += 1
                peak = max(peak, active)
                if entered >= 2:
                    two_entered.set()
                if entered >= 3:
                    all_three_entered.set()
            release.wait(1)
            with lock:
                active -= 1

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for thread in threads:
        thread.start()
    barrier.wait()
    assert two_entered.wait(1)
    assert not all_three_entered.wait(0.1)
    assert peak == 2
    release.set()
    for thread in threads:
        thread.join(1)
        assert not thread.is_alive()
    assert entered == 3
    assert peak == 2


def test_external_cancellation_propagates_from_as_completed_workers() -> None:
    external_cancel = threading.Event()
    release = threading.Event()
    barrier = threading.Barrier(3)
    budget = AssetBudget(
        max_files=4,
        max_concurrency=2,
        cancel_check=external_cancel.is_set,
    )
    captured: list[BaseException] = []

    def resolver(item: int) -> AssetDownloadResolution:
        barrier.wait()
        assert release.wait(2)
        budget.raise_if_cancelled()
        return AssetDownloadResolution(asset={"index": item})

    def coordinate() -> None:
        try:
            resolve_and_collect_downloads_as_completed(
                [1, 2],
                resolver=resolver,
                saver=lambda _resolved: None,
                asset_download_concurrency=2,
                asset_budget=budget,
                force_worker_thread=True,
            )
        except BaseException as exc:
            captured.append(exc)

    thread = threading.Thread(target=coordinate)
    thread.start()
    barrier.wait(timeout=2)
    external_cancel.set()
    release.set()
    thread.join(3)

    assert not thread.is_alive()
    assert len(captured) == 1
    captured_error = captured[0]
    assert isinstance(captured_error, AssetBudgetExceeded)
    assert captured_error.reason_code == ASSET_CANCELLED


def test_stream_unknown_length_counts_actual_bytes_and_cleans_partial_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    response = _FakeStreamResponse(b"123456")
    transport = _transport_with_response(monkeypatch, response)
    destination = tmp_path / "asset.part"
    budget = AssetBudget(max_bytes_per_asset=5, max_bytes_total=20)

    with budget.reserve() as reservation:
        reservation.register_staging(destination)
        with pytest.raises(AssetBudgetExceeded) as raised:
            transport.stream_to_file(
                "GET",
                "https://assets.example/file.bin",
                destination,
                options=HttpStreamOptions(
                    on_content_length=reservation.declare_content_length,
                    on_chunk=reservation.consume,
                ),
            )

    assert raised.value.reason_code == ASSET_BYTES_PER_ASSET_EXCEEDED
    assert not destination.exists()


def test_stream_content_length_rejected_before_destination_creation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    response = _FakeStreamResponse(b"payload", headers={"content-length": "7"})
    transport = _transport_with_response(monkeypatch, response)
    destination = tmp_path / "asset.part"
    budget = AssetBudget(max_bytes_per_asset=6, max_bytes_total=20)

    with budget.reserve() as reservation:
        with pytest.raises(AssetBudgetExceeded) as raised:
            transport.stream_to_file(
                "GET",
                "https://assets.example/file.bin",
                destination,
                options=HttpStreamOptions(
                    on_content_length=reservation.declare_content_length,
                    on_chunk=reservation.consume,
                ),
            )

    assert raised.value.reason_code == ASSET_BYTES_PER_ASSET_EXCEEDED
    assert not destination.exists()


def test_stream_gzip_expansion_is_bounded_by_decoded_bytes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    compressor = zlib.compressobj(wbits=16 + zlib.MAX_WBITS)
    compressed = compressor.compress(b"a" * 64) + compressor.flush()
    response = _FakeStreamResponse(
        compressed,
        headers={
            "content-encoding": "gzip",
            "content-length": str(len(compressed)),
        },
    )
    transport = _transport_with_response(monkeypatch, response, max_response_bytes=8)
    destination = tmp_path / "asset.part"

    with pytest.raises(RequestFailure):
        transport.stream_to_file(
            "GET",
            "https://assets.example/file.bin",
            destination,
            options=HttpStreamOptions(
                request_policy=HttpRequestPolicy(
                    max_response_bytes=8,
                    max_compressed_response_bytes=128,
                ),
            ),
        )

    assert not destination.exists()


def _download_one_streamed_supplementary(
    transport: HttpTransport,
    *,
    output_dir: Path,
    budget: AssetBudget,
) -> dict[str, list[dict[str, object]]]:
    return download_assets(
        SUPPLEMENTARY_KIND,
        transport,
        article_id="10.1234/reason",
        assets=[
            {
                "kind": "supplementary",
                "source_url": "https://assets.example/file.bin",
            }
        ],
        output_dir=output_dir,
        user_agent="test",
        asset_profile="all",
        options=AssetDownloadOptions(
            asset_budget=budget,
            allowed_hosts=("assets.example",),
        ),
    )


@pytest.mark.parametrize(
    ("headers", "payload", "reason"),
    [
        (
            {"content-length": "9"},
            b"123456789",
            ASSET_BYTES_PER_ASSET_EXCEEDED,
        ),
        (
            {"content-encoding": "br"},
            b"compressed",
            ASSET_CONTENT_ENCODING_UNSUPPORTED,
        ),
    ],
)
def test_download_assets_preserves_transport_asset_reason_codes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    headers: dict[str, str],
    payload: bytes,
    reason: str,
) -> None:
    response = _FakeStreamResponse(payload, headers=headers)
    transport = _transport_with_response(monkeypatch, response, max_response_bytes=8)
    budget = AssetBudget(max_files=2, max_bytes_per_asset=8, max_bytes_total=16)

    result = _download_one_streamed_supplementary(
        transport,
        output_dir=tmp_path,
        budget=budget,
    )

    assert result["assets"] == []
    assert result["asset_failures"][0]["reason"] == reason
    assert not budget.cancelled
    assert budget.snapshot()["reserved_files"] == 0
    assert not list(tmp_path.rglob("*.part"))


def test_download_assets_reports_total_budget_for_unknown_length(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    response = _FakeStreamResponse(b"12")
    transport = _transport_with_response(monkeypatch, response, max_response_bytes=8)
    budget = AssetBudget(max_files=3, max_bytes_per_asset=8, max_bytes_total=5)
    retained = budget.reserve(declared_bytes=4)
    retained.consume(4)
    retained.commit()

    result = _download_one_streamed_supplementary(
        transport,
        output_dir=tmp_path,
        budget=budget,
    )

    assert result["assets"] == []
    assert result["asset_failures"][0]["reason"] == ASSET_BYTES_TOTAL_EXCEEDED
    assert budget.cancelled is True
    assert not list(tmp_path.rglob("*.part"))


def test_download_assets_reports_decoded_gzip_expansion_reason(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    compressor = zlib.compressobj(wbits=16 + zlib.MAX_WBITS)
    compressed = compressor.compress(b"x" * 64) + compressor.flush()
    response = _FakeStreamResponse(
        compressed,
        headers={
            "content-encoding": "gzip",
            "content-length": str(len(compressed)),
        },
    )
    transport = _transport_with_response(monkeypatch, response, max_response_bytes=128)
    budget = AssetBudget(max_files=2, max_bytes_per_asset=32, max_bytes_total=96)

    result = _download_one_streamed_supplementary(
        transport,
        output_dir=tmp_path,
        budget=budget,
    )

    assert result["assets"] == []
    assert result["asset_failures"][0]["reason"] == ASSET_BYTES_PER_ASSET_EXCEEDED
    assert not budget.cancelled
    assert not list(tmp_path.rglob("*.part"))


def test_compressed_length_budget_failure_is_per_candidate(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    transport = HttpTransport(max_response_bytes=8)
    request_count = 0
    request_lock = threading.Lock()

    def oversized_gzip(_request: object, *, timeout: float) -> _PoolCallResult:
        del timeout
        nonlocal request_count
        with request_lock:
            request_count += 1
        response = _FakeStreamResponse(
            b"123456789",
            headers={
                "content-encoding": "gzip",
                "content-length": "9",
            },
        )
        return _PoolCallResult(response, response.url)

    monkeypatch.setattr(transport, "_execute_pool_request", oversized_gzip)
    budget = AssetBudget(
        max_files=10,
        max_bytes_per_asset=8,
        max_bytes_total=80,
        max_concurrency=2,
    )
    assets = [
        {
            "kind": "supplementary",
            "source_url": f"https://assets.example/file-{index}.gz",
        }
        for index in range(10)
    ]

    result = download_assets(
        SUPPLEMENTARY_KIND,
        transport,
        article_id="10.1234/cancel-pending",
        assets=assets,
        output_dir=tmp_path,
        user_agent="test",
        asset_profile="all",
        options=AssetDownloadOptions(
            asset_budget=budget,
            asset_download_concurrency=2,
            allowed_hosts=("assets.example",),
        ),
    )

    assert result["assets"] == []
    assert len(result["asset_failures"]) == len(assets)
    assert {failure["reason"] for failure in result["asset_failures"]} == {
        ASSET_BYTES_PER_ASSET_EXCEEDED
    }
    assert all(
        failure["asset_timing"]["status"] == "failed"
        for failure in result["asset_failures"]
    )
    assert request_count == len(assets)
    assert not budget.cancelled
    assert budget.snapshot()["reserved_bytes"] == 0
    assert not list(tmp_path.rglob("*.part"))


def test_stream_retry_count_is_not_multiplied_by_transport_layer(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    transport = HttpTransport(max_response_bytes=16)
    attempts = 0

    def fail(_request: object, *, timeout: float) -> _PoolCallResult:
        nonlocal attempts
        attempts += 1
        raise TimeoutError("timed out")

    monkeypatch.setattr(transport, "_execute_pool_request", fail)
    monkeypatch.setattr(
        "paper_fetch.extraction.html.assets.streaming._cancellable_retry_sleep",
        lambda _seconds, **_kwargs: 0.0,
    )

    result = _download_one_streamed_supplementary(
        transport,
        output_dir=tmp_path,
        budget=AssetBudget(max_files=4, max_bytes_per_asset=16),
    )

    assert result["assets"] == []
    assert attempts == 3
    assert not list(tmp_path.rglob("*.part"))


def test_partial_body_retry_uses_fresh_staging_and_rolls_back_bytes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    class PartialResponse(_FakeStreamResponse):
        def __init__(self) -> None:
            super().__init__(b"partial")
            self._reads = 0

        def read(self, amount: int, **kwargs: object) -> bytes:
            del amount, kwargs
            self._reads += 1
            if self._reads == 1:
                self.bytes_read += 4
                return b"part"
            raise TimeoutError("body stalled")

    transport = HttpTransport(max_response_bytes=16)
    responses: list[_FakeStreamResponse] = [
        PartialResponse(),
        _FakeStreamResponse(b"success"),
    ]
    request_count = 0
    staging_paths: list[Path] = []
    original_stream_to_file = transport.stream_to_file

    def perform(_request: object, *, timeout: float) -> _PoolCallResult:
        del timeout
        nonlocal request_count
        request_count += 1
        response = responses.pop(0)
        return _PoolCallResult(response, response.url)

    def record_stream(
        method: str,
        url: str,
        destination: Path,
        **kwargs: object,
    ) -> dict[str, object]:
        staging_paths.append(destination)
        return original_stream_to_file(method, url, destination, **kwargs)

    monkeypatch.setattr(transport, "_execute_pool_request", perform)
    monkeypatch.setattr(transport, "stream_to_file", record_stream)
    monkeypatch.setattr(
        "paper_fetch.extraction.html.assets.streaming._cancellable_retry_sleep",
        lambda _seconds, **_kwargs: 0.0,
    )
    budget = AssetBudget(max_files=2, max_bytes_per_asset=16, max_bytes_total=16)

    result = _download_one_streamed_supplementary(
        transport,
        output_dir=tmp_path,
        budget=budget,
    )

    assert result["asset_failures"] == []
    assert len(result["assets"]) == 1
    assert request_count == 2
    assert len(staging_paths) == 2
    assert staging_paths[0] != staging_paths[1]
    assert all(not path.exists() for path in staging_paths)
    assert budget.snapshot()["retained_bytes"] == len(b"success")


def test_arxiv_gzip_expansion_uses_shared_budget_and_cleans_staging(
    tmp_path: Path,
) -> None:
    archive = tmp_path / "source.gz"
    archive.write_bytes(gzip.compress(rb"\documentclass{article}" + b"x" * 64))
    budget = AssetBudget(max_files=4, max_bytes_per_asset=16, max_bytes_total=64)

    with pytest.raises(AssetBudgetExceeded) as raised:
        _arxiv_source_archive._read_arxiv_source_files_from_path(
            archive,
            placeholders=[],
            staging_dir=tmp_path,
            asset_budget=budget,
        )

    assert raised.value.reason_code == ASSET_BYTES_PER_ASSET_EXCEEDED
    assert not budget.cancelled
    assert not list(tmp_path.glob(".paper-fetch-arxiv-member-*.part"))


def test_arxiv_member_actual_bytes_override_forged_declared_size(
    tmp_path: Path,
) -> None:
    files: dict[str, _arxiv_source_archive._ArxivSourceMember] = {}
    budget = AssetBudget(max_files=4, max_bytes_per_asset=8, max_bytes_total=32)

    with pytest.raises(AssetBudgetExceeded) as raised:
        _arxiv_source_archive._retain_arxiv_source_member(
            files,
            name="figure.bin",
            declared_size=1,
            handle=BytesIO(b"123456789"),
            staging_dir=tmp_path,
            asset_budget=budget,
        )

    assert raised.value.reason_code == ASSET_BYTES_PER_ASSET_EXCEEDED
    assert files == {}
    assert not list(tmp_path.glob(".paper-fetch-arxiv-member-*.part"))


def test_arxiv_member_cumulative_limit_stops_and_cleans_all_staging(
    tmp_path: Path,
) -> None:
    files: dict[str, _arxiv_source_archive._ArxivSourceMember] = {}
    budget = AssetBudget(max_files=4, max_bytes_per_asset=8, max_bytes_total=10)
    _arxiv_source_archive._retain_arxiv_source_member(
        files,
        name="one.bin",
        declared_size=None,
        handle=BytesIO(b"123456"),
        staging_dir=tmp_path,
        asset_budget=budget,
    )

    with pytest.raises(AssetBudgetExceeded) as raised:
        _arxiv_source_archive._retain_arxiv_source_member(
            files,
            name="two.bin",
            declared_size=None,
            handle=BytesIO(b"abcdef"),
            staging_dir=tmp_path,
            asset_budget=budget,
        )
    _arxiv_source_archive._cleanup_arxiv_source_members(files)

    assert raised.value.reason_code == ASSET_BYTES_TOTAL_EXCEEDED
    assert not list(tmp_path.glob(".paper-fetch-arxiv-member-*.part"))


@pytest.mark.parametrize("kind", ["zip", "tar.gz"])
def test_arxiv_stages_only_matched_members_and_counts_expansion(
    tmp_path, monkeypatch, kind
):
    path = tmp_path / ("source." + kind)
    tex = rb"\begin{figure}\includegraphics{fig}\includegraphics{other.png}\end{figure}"
    inputs = {f"extra-{i}.png": b"x" * 200 for i in range(129)}
    inputs.update({"fig.png": _SMALL_PNG, "other.png": b"y" * 200, "main.tex": tex})
    if kind == "zip":
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, body in inputs.items():
                archive.writestr(name, body)
            with pytest.warns(UserWarning, match="Duplicate name"):
                archive.writestr("fig.png", b"wrong")
        expanded = len(tex) + len(_SMALL_PNG)
    else:
        with tarfile.open(path, "w:gz") as archive:
            for name, body in inputs.items():
                info = tarfile.TarInfo(name)
                info.size = len(body)
                archive.addfile(info, BytesIO(body))
        expanded = len(gzip.decompress(path.read_bytes()))
    budget = AssetBudget(max_files=1, max_bytes_per_asset=100)

    def read(limit):
        monkeypatch.setenv("PAPER_FETCH_ARXIV_SOURCE_MAX_EXPANDED_BYTES", str(limit))
        return _arxiv_source_archive._read_arxiv_source_files_from_path(
            path,
            staging_dir=tmp_path,
            asset_budget=budget,
            placeholders=[{"url": "https://arxiv.org/html/v1/fig.png"}] * 2,
        )

    files, matches = read(expanded)
    assert set(files) == {"main.tex", "fig.png"}
    assert files["fig.png"].path.read_bytes() == _SMALL_PNG
    assert len(matches) == 2
    assert all(figure["source_member"] is files["fig.png"] for _, figure in matches)
    _arxiv_source_archive._cleanup_arxiv_source_members(files)
    with pytest.raises(AssetBudgetExceeded) as raised:
        read(expanded - 1)
    assert raised.value.reason_code == "arxiv_source_archive_too_large"
    assert not budget.cancelled and budget.snapshot()["reserved_files"] == 0
    assert not list(tmp_path.glob("*.part"))


def test_arxiv_pdf_render_prechecks_pixels_and_forces_png_encoder(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    save_calls: list[tuple[str, str | None]] = []
    pixmap_calls = 0

    class FakePixmap:
        width = 20
        height = 20

        def save(self, path: str, *, output: str | None = None) -> None:
            save_calls.append((path, output))
            Path(path).write_bytes(_SMALL_PNG)

    class FakePage:
        rect = types.SimpleNamespace(width=10, height=10)

        def get_pixmap(self, **_kwargs: object) -> FakePixmap:
            nonlocal pixmap_calls
            pixmap_calls += 1
            return FakePixmap()

    class FakeDocument:
        def __enter__(self) -> FakeDocument:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def __len__(self) -> int:
            return 1

        def load_page(self, _index: int) -> FakePage:
            return FakePage()

    fake_module = types.SimpleNamespace(
        open=lambda _path: FakeDocument(),
        Matrix=lambda x, y: (x, y),
    )
    monkeypatch.setitem(sys.modules, "pymupdf", fake_module)
    source = tmp_path / "source.pdf"
    source.write_bytes(b"%PDF-fake")
    destination = tmp_path / "render.part"
    budget = AssetBudget(max_files=2, max_bytes_per_asset=128, max_pixels=1000)
    reservation = budget.reserve()

    width, height, output_bytes = (
        _arxiv_source_assets._render_pdf_source_figure_path_to_png(
            source,
            destination,
            reservation=reservation,
        )
    )

    assert (width, height) == (20, 20)
    assert output_bytes == len(_SMALL_PNG)
    assert pixmap_calls == 1
    assert save_calls == [(str(destination), "png")]
    reservation.rollback()
    assert not destination.exists()


def test_arxiv_pdf_render_rejects_pixels_before_pixmap_allocation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    class FakePage:
        rect = types.SimpleNamespace(width=100, height=100)

        def get_pixmap(self, **_kwargs: object) -> object:
            raise AssertionError("pixel preflight must run before raster allocation")

    class FakeDocument:
        def __enter__(self) -> FakeDocument:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def __len__(self) -> int:
            return 1

        def load_page(self, _index: int) -> FakePage:
            return FakePage()

    monkeypatch.setitem(
        sys.modules,
        "pymupdf",
        types.SimpleNamespace(
            open=lambda _path: FakeDocument(),
            Matrix=lambda x, y: (x, y),
        ),
    )
    source = tmp_path / "source.pdf"
    source.write_bytes(b"%PDF-fake")
    destination = tmp_path / "render.part"
    reservation = AssetBudget(max_files=2, max_pixels=100).reserve()

    with pytest.raises(AssetBudgetExceeded) as raised:
        _arxiv_source_assets._render_pdf_source_figure_path_to_png(
            source,
            destination,
            reservation=reservation,
        )

    assert raised.value.reason_code == ASSET_PIXEL_LIMIT_EXCEEDED
    assert not destination.exists()


def test_stream_rejects_truncated_gzip_and_preserves_existing_destination(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    compressor = zlib.compressobj(wbits=16 + zlib.MAX_WBITS)
    compressed = (compressor.compress(b"payload") + compressor.flush())[:-4]
    response = _FakeStreamResponse(
        compressed,
        headers={"content-encoding": "gzip"},
    )
    transport = _transport_with_response(monkeypatch, response)
    destination = tmp_path / "asset.part"

    with pytest.raises(RequestFailure, match="Truncated gzip"):
        transport.stream_to_file(
            "GET",
            "https://assets.example/file.bin",
            destination,
            options=HttpStreamOptions(),
        )
    assert not destination.exists()

    destination.write_bytes(b"existing")
    fresh_response = _FakeStreamResponse(b"new")
    monkeypatch.setattr(
        transport,
        "_execute_pool_request",
        lambda _request, *, timeout: _PoolCallResult(
            fresh_response, fresh_response.url
        ),
    )
    with pytest.raises(FileExistsError):
        transport.stream_to_file(
            "GET",
            "https://assets.example/file.bin",
            destination,
            options=HttpStreamOptions(),
        )
    assert destination.read_bytes() == b"existing"


@pytest.mark.parametrize(
    ("first_result", "retry_kwargs"),
    [
        (
            _FakeStreamResponse(
                b"rate limited",
                headers={"retry-after": "0"},
                status=429,
            ),
            {"retry_on_rate_limit": True},
        ),
        (TimeoutError("first attempt timed out"), {"retry_on_transient": True}),
    ],
)
def test_stream_retries_before_body_with_one_final_budget_accounting(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    first_result: _FakeStreamResponse | TimeoutError,
    retry_kwargs: dict[str, bool],
) -> None:
    transport = HttpTransport(max_response_bytes=64)
    successful = _FakeStreamResponse(b"payload", headers={"content-length": "7"})
    attempts: list[object] = [first_result, successful]

    def perform(_request: object, *, timeout: float) -> _PoolCallResult:
        result = attempts.pop(0)
        if isinstance(result, BaseException):
            raise result
        return _PoolCallResult(result, result.url)

    monkeypatch.setattr(transport, "_execute_pool_request", perform)
    monkeypatch.setattr(transport._rate_gate, "_sleep", lambda _seconds: None)
    budget = AssetBudget(max_bytes_per_asset=8, max_bytes_total=8)
    destination = tmp_path / "retry.part"

    with budget.reserve() as reservation:
        reservation.register_staging(destination)
        result = transport.stream_to_file(
            "GET",
            "https://assets.example/file.bin",
            destination,
            options=HttpStreamOptions(
                on_content_length=reservation.declare_content_length,
                on_chunk=reservation.consume,
                **retry_kwargs,
            ),
        )
        reservation.unregister_staging(destination)
        reservation.commit()

    assert not attempts
    assert result["downloaded_bytes"] == 7
    assert destination.read_bytes() == b"payload"
    assert budget.snapshot()["retained_bytes"] == 7


def test_download_assets_publishes_streamed_file_and_commits_budget(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    png = (
        b"\x89PNG\r\n\x1a\n"
        + b"\x00\x00\x00\rIHDR"
        + (10).to_bytes(4, "big")
        + (10).to_bytes(4, "big")
        + b"\x08\x06\x00\x00\x00"
    )
    response = _FakeStreamResponse(
        png,
        headers={"content-type": "image/png", "content-length": str(len(png))},
    )
    response.url = "https://assets.example/file.png"
    transport = _transport_with_response(
        monkeypatch,
        response,
        max_response_bytes=1024,
    )
    budget = AssetBudget(max_files=1, max_bytes_per_asset=1024, max_bytes_total=1024)

    result = download_assets(
        FIGURE_KIND,
        transport,
        article_id="10.1234/example",
        assets=[{"kind": "figure", "url": "https://assets.example/file.png"}],
        output_dir=tmp_path,
        user_agent="test",
        asset_profile="body",
        options=AssetDownloadOptions(
            asset_budget=budget,
            candidate_builder=lambda *_args, **_kwargs: [
                "https://assets.example/file.png"
            ],
        ),
    )

    assert result["asset_failures"] == []
    assert len(result["assets"]) == 1
    published = Path(result["assets"][0]["path"])
    assert published.read_bytes() == png
    timing = result["assets"][0]["asset_timing"]
    assert set(timing) == {
        "queue_ms",
        "candidate_resolution_ms",
        "dns_policy_validation_ms",
        "connect_to_headers_ttfb_ms",
        "body_stream_ms",
        "browser_recovery_ms",
        "retry_wait_ms",
        "conversion_ms",
        "save_ms",
        "total_ms",
        "status",
    }
    assert timing["status"] == "saved"
    assert all(float(timing[name]) >= 0 for name in timing if name.endswith("_ms"))
    assert "assets.example" not in str(timing)
    assert not list(published.parent.glob("*.part"))
    assert budget.snapshot()["retained_files"] == 1
    assert budget.snapshot()["retained_bytes"] == len(png)


_SMALL_PNG = (
    b"\x89PNG\r\n\x1a\n"
    + b"\x00\x00\x00\rIHDR"
    + (1).to_bytes(4, "big")
    + (1).to_bytes(4, "big")
    + b"\x08\x06\x00\x00\x00"
)


class _SessionReuseTransport:
    def __init__(self) -> None:
        self.cancelled = False
        self.seed_urls: list[str] = []

    def request(self, method: str, url: str, **_kwargs: object) -> dict[str, object]:
        assert method == "GET"
        self.seed_urls.append(url)
        return {
            "status_code": 200,
            "headers": {},
            "body": b"",
            "url": url,
        }

    def stream_to_file(
        self,
        _method: str,
        url: str,
        destination: Path,
        **kwargs: object,
    ) -> dict[str, object]:
        payload = (
            _SMALL_PNG if url.endswith(".png") else url.rsplit("/", 1)[-1].encode()
        )
        options = kwargs["options"]
        assert isinstance(options, HttpStreamOptions)
        content_length = options.on_content_length
        on_chunk = options.on_chunk
        assert callable(content_length)
        assert callable(on_chunk)
        content_length(len(payload))
        on_chunk(len(payload))
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as stream:
            stream.write(payload)
        return {
            "status_code": 200,
            "headers": {
                "content-type": "image/png"
                if url.endswith(".png")
                else "application/octet-stream"
            },
            "url": url,
            "staging_path": str(destination),
            "downloaded_bytes": len(payload),
            "body_preview": payload,
        }


def test_default_budget_downloads_more_than_128_assets(tmp_path: Path) -> None:
    transport = _SessionReuseTransport()
    assets = [
        {
            "kind": "supplementary",
            "source_url": f"https://publisher.example/file-{index}.bin",
        }
        for index in range(129)
    ]

    result = download_assets(
        SUPPLEMENTARY_KIND,
        transport,  # type: ignore[arg-type]
        article_id="10.1234/unbounded-files",
        assets=assets,
        output_dir=tmp_path,
        user_agent="test",
        asset_profile="all",
        options=AssetDownloadOptions(
            asset_download_concurrency=4,
            allowed_hosts=("publisher.example",),
        ),
    )

    assert len(result["assets"]) == 129
    assert result["asset_failures"] == []


def test_explicit_file_budget_still_rejects_excess_assets(tmp_path: Path) -> None:
    result = download_assets(
        SUPPLEMENTARY_KIND,
        _SessionReuseTransport(),  # type: ignore[arg-type]
        article_id="10.1234/finite-files",
        assets=[
            {
                "kind": "supplementary",
                "source_url": f"https://publisher.example/file-{index}.bin",
            }
            for index in range(2)
        ],
        output_dir=tmp_path,
        user_agent="test",
        asset_profile="all",
        options=AssetDownloadOptions(
            asset_budget=AssetBudget(max_files=1),
            allowed_hosts=("publisher.example",),
        ),
    )

    assert len(result["assets"]) == 1
    assert len(result["asset_failures"]) == 1
    assert result["asset_failures"][0]["reason"] == ASSET_FILE_LIMIT_EXCEEDED
    assert result["asset_failures"][0]["asset_timing"]["status"] == "failed"
    assert result["asset_failures"][0]["budget_scope"] == "article"


@pytest.mark.parametrize("workers", [1, 2])
@pytest.mark.parametrize("browser", [False, True])
def test_large_original_survives_neighbor_byte_failure(
    tmp_path, workers, browser, monkeypatch
):
    from tests.support.wiley_page_assets import png_bytes

    original = png_bytes(8001, 8000)
    budget = AssetBudget(max_bytes_per_asset=len(original))
    assets = [
        {"kind": "figure", "url": "https://publisher.example/" + name}
        for name in ("first.png", "bad.png", "last.png")
    ]
    transport = HttpTransport()

    def response(url, *_args):
        return {
            "body": original + (b"x" if url.endswith("bad.png") else b""),
            "url": url,
            "status_code": 200,
            "headers": {"content-type": "image/png"},
        }

    def direct(request, **kwargs):
        url = request.full_url
        if browser:
            return _PoolCallResult(_FakeStreamResponse(b"denied", status=403), url)
        return _PoolCallResult(
            _FakeStreamResponse(
                response(url)["body"], headers={"content-type": "image/png"}
            ),
            url,
        )

    monkeypatch.setattr(transport, "_execute_pool_request", direct)
    result = download_assets(
        FIGURE_KIND,
        transport,
        article_id="10.1234/pixel",
        assets=assets,
        output_dir=tmp_path,
        user_agent="test",
        asset_profile="body",
        options=AssetDownloadOptions(
            asset_budget=budget,
            asset_download_concurrency=workers,
            fetch_policy="direct_then_browser" if browser else "browser_first",
            batch_browser_recovery=browser,
            document_fetcher=response if browser else None,
            allowed_hosts=("publisher.example",),
            candidate_builder=lambda _transport, *, asset, **_kwargs: [asset["url"]],
        ),
    )
    (failure,) = result["asset_failures"]
    assert failure["reason"] == ASSET_BYTES_PER_ASSET_EXCEEDED
    assert [a["url"] for a in result["assets"]] == [assets[i]["url"] for i in (0, 2)]
    for record in result["assets"]:
        assert (record["width"], record["height"]) == (8001, 8000)
        assert (
            hashlib.sha256(Path(record["path"]).read_bytes()).digest()
            == hashlib.sha256(original).digest()
        )
    assert not budget.cancelled and budget.snapshot()["reserved_bytes"] == 0
    assert not list(tmp_path.rglob("*.part"))


def test_streaming_assets_use_transport_without_replaying_article_urls(
    tmp_path: Path,
) -> None:
    transport = _SessionReuseTransport()
    assets = [
        {
            "kind": "supplementary",
            "source_url": f"https://publisher.example/file-{index}.bin",
            "heading": f"File {index}",
        }
        for index in range(3)
    ]

    result = download_assets(
        SUPPLEMENTARY_KIND,
        transport,  # type: ignore[arg-type]
        article_id="10.1234/seeded",
        assets=assets,
        output_dir=tmp_path,
        user_agent="test",
        asset_profile="all",
        options=AssetDownloadOptions(
            asset_download_concurrency=1,
            fetch_policy="browser_first",
            allowed_hosts=("publisher.example",),
        ),
    )

    assert len(result["assets"]) == 3
    assert transport.seed_urls == []


def test_runtime_streaming_does_not_replay_seed_across_asset_kinds(
    tmp_path: Path,
) -> None:
    transport = _SessionReuseTransport()
    runtime_context = RuntimeContext(
        transport=transport,  # type: ignore[arg-type]
        download_dir=tmp_path,
    )
    common = {
        "article_id": "10.1234/cross-kind",
        "output_dir": tmp_path,
        "user_agent": "test",
    }
    common_options = AssetDownloadOptions(
        allowed_hosts=("publisher.example",),
        runtime_context=runtime_context,
        asset_budget=runtime_context.asset_budget,
        asset_download_concurrency=1,
        fetch_policy="browser_first",
    )

    figure = download_assets(
        FIGURE_KIND,
        transport,  # type: ignore[arg-type]
        assets=[{"kind": "figure", "url": "https://publisher.example/file.png"}],
        asset_profile="body",
        options=replace(
            common_options,
            candidate_builder=lambda *_args, **_kwargs: [
                "https://publisher.example/file.png"
            ],
        ),
        **common,
    )
    supplementary = download_assets(
        SUPPLEMENTARY_KIND,
        transport,  # type: ignore[arg-type]
        assets=[
            {
                "kind": "supplementary",
                "source_url": "https://publisher.example/file.bin",
            }
        ],
        asset_profile="all",
        options=common_options,
        **common,
    )

    assert len(figure["assets"]) == 1
    assert len(supplementary["assets"]) == 1
    assert transport.seed_urls == []


def test_shared_budget_spans_figure_and_supplementary_calls(tmp_path: Path) -> None:
    transport = _SessionReuseTransport()
    budget = AssetBudget(
        max_files=3,
        max_bytes_per_asset=64,
        max_bytes_total=len(_SMALL_PNG) + 6,
    )
    first = download_assets(
        FIGURE_KIND,
        transport,  # type: ignore[arg-type]
        article_id="10.1234/shared",
        assets=[{"kind": "figure", "url": "https://assets.example/file.png"}],
        output_dir=tmp_path,
        user_agent="test",
        asset_profile="body",
        options=AssetDownloadOptions(
            asset_budget=budget,
            candidate_builder=lambda *_args, **_kwargs: [
                "https://assets.example/file.png"
            ],
        ),
    )
    second = download_assets(
        SUPPLEMENTARY_KIND,
        transport,  # type: ignore[arg-type]
        article_id="10.1234/shared",
        assets=[
            {
                "kind": "supplementary",
                "source_url": "https://assets.example/7654321",
            }
        ],
        output_dir=tmp_path,
        user_agent="test",
        asset_profile="all",
        options=AssetDownloadOptions(asset_budget=budget),
    )

    assert len(first["assets"]) == 1
    assert second["assets"] == []
    assert second["asset_failures"][0]["reason"] == ASSET_BYTES_TOTAL_EXCEEDED


class _ConcurrentStreamTransport(_SessionReuseTransport):
    def __init__(self) -> None:
        super().__init__()
        self.release = threading.Event()
        self.saturated = threading.Event()
        self.fifth_entered = threading.Event()
        self._active = 0
        self.peak = 0
        self._lock = threading.Lock()

    def stream_to_file(
        self,
        _method: str,
        url: str,
        destination: Path,
        **kwargs: object,
    ) -> dict[str, object]:
        with self._lock:
            self._active += 1
            self.peak = max(self.peak, self._active)
            if self._active >= 4:
                self.saturated.set()
            if self._active >= 5:
                self.fifth_entered.set()
        try:
            assert self.release.wait(2)
            return super().stream_to_file(_method, url, destination, **kwargs)
        finally:
            with self._lock:
                self._active -= 1


def test_parallel_figure_and_supplementary_calls_share_worker_slots(
    tmp_path: Path,
) -> None:
    transport = _ConcurrentStreamTransport()
    runtime = RuntimeContext(
        transport=transport,  # type: ignore[arg-type]
        download_dir=tmp_path,
        asset_budget=AssetBudget(max_files=16, max_concurrency=4),
    )
    assert runtime.asset_budget is not None
    barrier = threading.Barrier(3)
    results: dict[str, dict[str, list[dict[str, object]]]] = {}

    def body() -> None:
        barrier.wait()
        results["body"] = download_assets(
            FIGURE_KIND,
            transport,  # type: ignore[arg-type]
            article_id="10.1234/concurrency",
            assets=[
                {
                    "kind": "figure",
                    "url": f"https://assets.example/figure-{index}.png",
                }
                for index in range(4)
            ],
            output_dir=tmp_path,
            user_agent="test",
            asset_profile="body",
            options=AssetDownloadOptions(
                candidate_builder=lambda _transport, *, asset, **_kwargs: [
                    asset["url"]
                ],
                asset_download_concurrency=4,
                fetch_policy="direct_then_browser",
                runtime_context=runtime,
                allowed_hosts=("assets.example",),
            ),
        )

    def supplementary() -> None:
        barrier.wait()
        results["supplementary"] = download_assets(
            SUPPLEMENTARY_KIND,
            transport,  # type: ignore[arg-type]
            article_id="10.1234/concurrency",
            assets=[
                {
                    "kind": "supplementary",
                    "source_url": f"https://assets.example/supp-{index}.bin",
                }
                for index in range(4)
            ],
            output_dir=tmp_path,
            user_agent="test",
            asset_profile="all",
            options=AssetDownloadOptions(
                asset_download_concurrency=4,
                fetch_policy="direct_then_browser",
                runtime_context=runtime,
                allowed_hosts=("assets.example",),
            ),
        )

    threads = [threading.Thread(target=body), threading.Thread(target=supplementary)]
    for thread in threads:
        thread.start()
    barrier.wait()
    assert transport.saturated.wait(2)
    assert not transport.fifth_entered.wait(0.1)
    transport.release.set()
    for thread in threads:
        thread.join(5)
        assert not thread.is_alive()

    assert transport.peak == 4
    assert len(results["body"]["assets"]) == 4
    assert len(results["supplementary"]["assets"]) == 4


class _EmptyStreamTransport(_SessionReuseTransport):
    def stream_to_file(
        self,
        _method: str,
        url: str,
        destination: Path,
        **kwargs: object,
    ) -> dict[str, object]:
        options = kwargs["options"]
        assert isinstance(options, HttpStreamOptions)
        content_length = options.on_content_length
        assert callable(content_length)
        content_length(0)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.open("xb").close()
        return {
            "status_code": 200,
            "headers": {"content-type": "application/octet-stream"},
            "url": url,
            "staging_path": str(destination),
            "downloaded_bytes": 0,
            "body_preview": b"",
        }


def test_empty_streamed_staging_is_rolled_back(tmp_path: Path) -> None:
    budget = AssetBudget(max_files=2, max_bytes_total=64)
    result = download_assets(
        SUPPLEMENTARY_KIND,
        _EmptyStreamTransport(),  # type: ignore[arg-type]
        article_id="10.1234/empty",
        assets=[
            {
                "kind": "supplementary",
                "source_url": "https://assets.example/empty.bin",
            }
        ],
        output_dir=tmp_path,
        user_agent="test",
        asset_profile="all",
        options=AssetDownloadOptions(
            asset_budget=budget,
            allowed_hosts=("assets.example",),
        ),
    )

    assert result["assets"] == []
    assert result["asset_failures"][0]["reason"] == "empty_response_body"
    assert result["asset_failures"][0]["asset_timing"]["status"] == "failed"
    assert budget.snapshot()["retained_files"] == 0
    assert budget.snapshot()["reserved_files"] == 0
    assert not list(tmp_path.rglob("*.part"))


class _TiffStreamTransport(_SessionReuseTransport):
    source_payload = b"II*\x00source-tiff-on-disk"

    def stream_to_file(
        self,
        _method: str,
        url: str,
        destination: Path,
        **kwargs: object,
    ) -> dict[str, object]:
        options = kwargs["options"]
        assert isinstance(options, HttpStreamOptions)
        content_length = options.on_content_length
        on_chunk = options.on_chunk
        assert callable(content_length)
        assert callable(on_chunk)
        content_length(len(self.source_payload))
        on_chunk(len(self.source_payload))
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as stream:
            stream.write(self.source_payload)
        return {
            "status_code": 200,
            "headers": {"content-type": "image/tiff"},
            "url": url,
            "staging_path": str(destination),
            "downloaded_bytes": len(self.source_payload),
            "body_preview": self.source_payload,
        }


def test_streamed_tiff_conversion_publishes_source_and_png_with_one_budget(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    converted_payload = _SMALL_PNG

    def convert(
        _source: Path,
        output: Path,
        **_kwargs: object,
    ) -> SourceImagePathConversion:
        with output.open("xb") as stream:
            stream.write(converted_payload)
        return SourceImagePathConversion(
            path=output,
            content_type="image/png",
            source_format="tiff",
            tool="fake-vips",
            output_bytes=len(converted_payload),
        )

    monkeypatch.setattr(
        conversion,
        "convert_source_image_path_to_png",
        convert,
    )
    transport = _TiffStreamTransport()
    budget = AssetBudget(max_files=4, max_bytes_per_asset=128, max_bytes_total=256)
    result = download_assets(
        FIGURE_KIND,
        transport,  # type: ignore[arg-type]
        article_id="10.1234/converted",
        assets=[
            {
                "kind": "figure",
                "url": "https://assets.example/source.tif",
            }
        ],
        output_dir=tmp_path,
        user_agent="test",
        asset_profile="body",
        options=AssetDownloadOptions(
            asset_budget=budget,
            allowed_hosts=("assets.example",),
            candidate_builder=lambda *_args, **_kwargs: [
                "https://assets.example/source.tif"
            ],
        ),
    )

    assert result["asset_failures"] == []
    assert len(result["assets"]) == 1
    downloaded = result["assets"][0]
    assert Path(downloaded["path"]).read_bytes() == converted_payload
    assert (
        Path(downloaded["original_source_path"]).read_bytes()
        == transport.source_payload
    )
    assert downloaded["conversion_source_format"] == "tiff"
    assert downloaded["conversion_tool"] == "fake-vips"
    assert budget.snapshot()["retained_files"] == 2
    assert budget.snapshot()["retained_bytes"] == len(converted_payload) + len(
        transport.source_payload
    )


def test_typed_conversion_resources_share_ownership_and_rollback_on_save_error(
    tmp_path,
):
    from paper_fetch.extraction.html.assets.state import (
        AssetBinaryPayload,
        AssetDownloadAttempt,
        AssetFetchResponse,
        resolution_from_attempt,
    )

    budget = AssetBudget(max_files=2, max_bytes_total=20)
    original = tmp_path / "source.part"
    converted = tmp_path / "converted.part"
    original.write_bytes(b"source")
    converted.write_bytes(b"png")
    source_reservation = budget.reserve()
    source_reservation.register_staging(original)
    source_reservation.consume(6)
    converted_reservation = budget.reserve()
    converted_reservation.register_staging(converted)
    converted_reservation.consume(3)
    response = AssetFetchResponse(
        payload=AssetBinaryPayload(
            staging_path=converted,
            downloaded_bytes=3,
            reservation=converted_reservation,
        ),
        original_payload=AssetBinaryPayload(
            staging_path=original, downloaded_bytes=6, reservation=source_reservation
        ),
    )
    attempt = AssetDownloadAttempt(
        candidate_url="https://example.test/a", response=response
    )
    resolution = resolution_from_attempt(asset={"kind": "figure"}, attempt=attempt)
    assert resolution.response.payload is attempt.response.payload
    assert resolution.response.payload.reservation is converted_reservation
    assert resolution.response.original_payload.reservation is source_reservation

    def save(_resolved):
        raise OSError("publish failed")

    with pytest.raises(OSError, match="publish failed"):
        resolve_and_collect_downloads_as_completed(
            [{}],
            resolver=lambda _: resolution,
            saver=save,
            asset_download_concurrency=1,
            asset_budget=budget,
        )
    assert not original.exists() and not converted.exists()
    assert budget.snapshot()["reserved_bytes"] == 0


def test_unstaged_conversion_and_save_require_staged_payload(tmp_path):
    from paper_fetch.extraction.html.assets.state import (
        AssetDownloadFailure,
        AssetFetchResponse,
    )

    source = b"%!PS-Adobe-3.0 EPSF-3.0\nsource"
    response = AssetFetchResponse.from_mapping(
        {"body": source, "headers": {"content-type": "application/postscript"}}
    )
    converted, source_format = conversion.converted_figure_response(
        response, source_url="https://example.test/figure.eps"
    )
    assert source_format == ""
    assert converted.original_payload is None
    saved = conversion.save_asset_resolution(
        FIGURE_KIND,
        AssetDownloadResolution(
            asset={"kind": "figure"},
            response=converted,
            source_url="https://example.test/figure.eps",
        ),
        asset_dir=tmp_path,
        used_names_by_dir={},
    )
    assert isinstance(saved, AssetDownloadFailure)
    assert saved.diagnostic["reason"] == "empty_response_body"


def test_response_mapping_is_read_only_and_memo_preserves_payload():
    from collections.abc import MutableMapping

    from paper_fetch.extraction.html.assets.state import AssetFetchResponse
    from paper_fetch.providers.browser_workflow.fetchers.memo import (
        _MemoizedImageDocumentFetcher,
    )

    response = AssetFetchResponse.from_mapping(
        {"body": b"data", "headers": {"x": "value"}}
    )
    fetch = _MemoizedImageDocumentFetcher(lambda url, asset: response)
    first = fetch("https://example.test/a", {})
    assert not isinstance(first, MutableMapping)
    first["headers"]["x"] = "changed"
    second = fetch("https://example.test/a", {})
    assert second["headers"]["x"] == "value"
    assert second.payload is response.payload


@pytest.mark.parametrize("suffix", ["eps", "tif"])
def test_conversion_prechecks_raster_and_continues_with_original(
    tmp_path, monkeypatch, suffix
):
    from tests.support.transport import RecordedStreamTransport
    from tests.support.wiley_page_assets import png_bytes

    monkeypatch.setenv("PAPER_FETCH_EPS_DPI", "144")
    # 144 DPI on 4,001 x 4,000 points produces 8,002 x 8,000 pixels.
    eps = b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: -1 0 4000 4000\n"
    tiff = bytes.fromhex(
        "49492a000800000002000001040001000000411f00000101040001000000401f000000000000"
    )
    source = eps if suffix == "eps" else tiff
    fallback = png_bytes()

    class Transport(RecordedStreamTransport):
        def request(self, method, url, **kwargs):
            return {
                "url": url,
                "body": source if url.endswith(suffix) else fallback,
                "headers": {"content-type": "image/" + url.split(".")[-1]},
                "status_code": 200,
            }

    monkeypatch.setattr(
        conversion,
        "convert_source_image_path_to_png",
        lambda *a, **k: pytest.fail("oversize conversion launched"),
    )
    budget = AssetBudget()
    base = "https://publisher.example/"
    result = download_assets(
        FIGURE_KIND,
        Transport(),
        article_id="10.1234/check",
        assets=[
            {"kind": "figure", "url": base + name}
            for name in ("bad." + suffix, "recover." + suffix, "next.png")
        ],
        output_dir=tmp_path,
        user_agent="test",
        asset_profile="body",
        options=AssetDownloadOptions(
            asset_budget=budget,
            allowed_hosts=("publisher.example",),
            candidate_builder=lambda _, *, asset, **kw: (
                [asset["url"]]
                + ([base + "recovered.png"] if "recover" in asset["url"] else [])
            ),
        ),
    )
    (failure,) = result["asset_failures"]
    assert failure["reason"] == ASSET_PIXEL_LIMIT_EXCEEDED
    assert [entry["download_url"] for entry in result["assets"]] == [
        base + "recovered.png",
        base + "next.png",
    ]
    assert not budget.cancelled and budget.snapshot()["reserved_files"] == 0
    assert not list(tmp_path.rglob("*.part"))


@pytest.mark.parametrize("browser", [True, False])
def test_pixel_failures_have_own_dimensions_and_do_not_stop_attachments(
    tmp_path, browser, monkeypatch
):
    from tests.support.transport import RecordedStreamTransport
    from tests.support.wiley_page_assets import png_bytes

    base = "https://publisher.example/"
    monkeypatch.setenv("PAPER_FETCH_EPS_DPI", "72")
    images = {"a.eps": (8001, 8000), "b.png": (320, 300), "c.eps": (10000, 7500)}

    def response(url, *args):
        name = url.split("/")[-1]
        if name.endswith(".eps"):
            width, height = images[name]
            if browser:
                from paper_fetch.providers.browser_workflow.fetchers.image import (
                    _check_canvas_limit,
                )

                _check_canvas_limit(
                    {
                        "reason": "asset_pixel_limit_exceeded",
                        "width": width,
                        "height": height,
                    }
                )
            return {
                "body": f"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 {width} {height}\n".encode(),
                "url": url,
                "headers": {"content-type": "application/postscript"},
                "status_code": 200,
            }
        return {
            "body": png_bytes(*images[name]) if name in images else b"workbook",
            "url": url,
            "headers": {
                "content-type": "image/png"
                if name in images
                else "application/octet-stream"
            },
            "status_code": 200,
        }

    class Transport(RecordedStreamTransport):
        def request(self, method, url, **kwargs):
            return response(url)

    budget = AssetBudget()

    def run(kind, assets):
        return download_assets(
            kind,
            Transport(),
            article_id="10.1234/budget",
            assets=assets,
            output_dir=tmp_path,
            user_agent="test",
            asset_profile="all",
            options=AssetDownloadOptions(
                asset_budget=budget,
                asset_download_concurrency=3,
                allowed_hosts=("publisher.example",),
                document_fetcher=response if browser else None,
                fetch_policy="browser_only" if browser else "browser_first",
                candidate_builder=lambda _, *, asset, **kw: [asset["url"]],
            ),
        )

    results = run(
        FIGURE_KIND, [{"kind": "figure", "url": base + name} for name in images]
    )
    assert [a["url"] for a in results["assets"]] == [base + "b.png"]
    for failure in results["asset_failures"]:
        width, height = images[failure["source_url"].split("/")[-1]]
        assert (
            failure["width"],
            failure["height"],
            failure["pixels"],
            failure["max_pixels"],
        ) == (width, height, width * height, 64_000_000)
    assert len(results["asset_failures"]) == 2
    files = run(
        SUPPLEMENTARY_KIND, [{"kind": "supplementary", "url": base + "sheet.xlsx"}]
    )
    assert Path(files["assets"][0]["path"]).read_bytes() == b"workbook"
    assert budget.snapshot()["reserved_files"] == 0 and not budget.cancelled

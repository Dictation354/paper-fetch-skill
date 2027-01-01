from __future__ import annotations

import contextlib
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from filelock import Timeout

from paper_fetch.artifacts import ArtifactStore, artifact_file_lock
from paper_fetch.http import RequestCancelledError
from paper_fetch.runtime import RuntimeContext


def test_delivery_keeps_the_target_lock_after_atomic_replace(tmp_path: Path) -> None:
    target = tmp_path / "article.md"
    store = ArtifactStore.from_download_dir(tmp_path)

    def try_replacing() -> None:
        with artifact_file_lock(target).acquire(blocking=False):
            store.write_bytes_file(target, b"next")

    with ThreadPoolExecutor(max_workers=1) as writers:
        with artifact_file_lock(target):
            store.write_bytes_file(target, b"published")
            with pytest.raises(Timeout):
                writers.submit(try_replacing).result(timeout=2)
            assert target.read_bytes() == b"published"
        writers.submit(try_replacing).result(timeout=2)
    assert target.read_bytes() == b"next"


def test_same_path_thread_writers_commit_only_complete_payloads(
    tmp_path: Path,
) -> None:
    target = tmp_path / "paper.pdf"
    bodies = (b"a" * 100_003, b"b" * 100_019)
    barrier = threading.Barrier(2)

    def write(body: bytes) -> Path:
        barrier.wait(timeout=2)
        return ArtifactStore.from_download_dir(tmp_path).write_bytes_file(target, body)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(write, bodies))

    assert results == [target, target]
    assert target.read_bytes() in bodies
    assert list(tmp_path.glob(f".{target.name}.*.part")) == []


def test_overwrite_false_is_idempotent_only_for_identical_content(
    tmp_path: Path,
) -> None:
    target = tmp_path / "paper.pdf"
    target.write_bytes(b"stable")
    before = target.stat().st_mtime_ns
    store = ArtifactStore.from_download_dir(tmp_path)

    assert store.write_bytes_file(target, b"stable", overwrite=False) == target
    assert target.stat().st_mtime_ns == before
    with pytest.raises(FileExistsError, match="content differs"):
        store.write_bytes_file(target, b"different", overwrite=False)

    assert target.read_bytes() == b"stable"
    assert list(tmp_path.glob(f".{target.name}.*.part")) == []


def test_overwrite_true_allows_complete_atomic_replacement(tmp_path: Path) -> None:
    target = tmp_path / "paper.pdf"
    target.write_bytes(b"previous")

    ArtifactStore.from_download_dir(tmp_path).write_bytes_file(
        target,
        b"replacement",
        overwrite=True,
    )

    assert target.read_bytes() == b"replacement"
    assert list(tmp_path.glob(f".{target.name}.*.part")) == []


def test_commit_guard_rejects_staged_write_after_cancellation(
    tmp_path: Path,
) -> None:
    target = tmp_path / "paper.pdf"
    target.write_bytes(b"previous")
    staged = threading.Event()
    release = threading.Event()
    cancelled = threading.Event()
    guard_calls = 0
    guard_lock = threading.Lock()

    def guard() -> None:
        nonlocal guard_calls
        with guard_lock:
            guard_calls += 1
            call = guard_calls
        if call == 3:
            staged.set()
            assert release.wait(timeout=2)
        if cancelled.is_set():
            raise RequestCancelledError("cancel fence")

    store = ArtifactStore.from_download_dir(tmp_path, commit_guard=guard)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(store.write_bytes_file, target, b"late")
        assert staged.wait(timeout=2)
        cancelled.set()
        release.set()
        with pytest.raises(RequestCancelledError, match="cancel fence"):
            future.result(timeout=2)

    assert target.read_bytes() == b"previous"
    assert list(tmp_path.glob(f".{target.name}.*.part")) == []


def test_runtime_fence_linearizes_before_final_replace(tmp_path: Path) -> None:
    target = tmp_path / "paper.pdf"
    target.write_bytes(b"previous")
    at_final_boundary = threading.Event()
    release_boundary = threading.Event()
    errors: list[Exception] = []
    context = RuntimeContext(env={}, download_dir=tmp_path)

    class BoundaryGuard:
        def __call__(self) -> None:
            context.commit_guard()

        @contextlib.contextmanager
        def critical_section(self):
            at_final_boundary.set()
            assert release_boundary.wait(timeout=2)
            with context.commit_guard.critical_section():
                yield

    assert context.artifact_store is not None
    context.artifact_store.default_commit_guard = BoundaryGuard()

    def write() -> None:
        try:
            context.artifact_store.write_bytes_file(target, b"late")
        except Exception as error:
            errors.append(error)

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(write)
        assert at_final_boundary.wait(timeout=2)
        # This is the linearization point: once it returns, every later critical
        # section observes the permanent fence before os.replace.
        context.fence_commits()
        release_boundary.set()
        future.result(timeout=2)

    context.close()
    assert len(errors) == 1
    assert isinstance(errors[0], RequestCancelledError)
    assert target.read_bytes() == b"previous"
    assert list(tmp_path.glob(f".{target.name}.*.part")) == []

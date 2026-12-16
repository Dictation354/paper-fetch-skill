"""Fetch entrypoint contracts with runtime/download/browser boundaries mocked."""

from __future__ import annotations

from unittest.mock import Mock

import pytest

from paper_fetch import cli, service
from paper_fetch.providers.browser_runtime import api, preparation
from paper_fetch.runtime import RuntimeContext
from paper_fetch.workflow import resolution
from tests.support.fetch_fixtures import sample_article


@pytest.fixture
def prepare(monkeypatch):
    check = Mock(return_value=None)
    monkeypatch.setattr(
        preparation, "package_versions", lambda: preparation.BROWSER_PACKAGE_PINS
    )
    monkeypatch.setattr(api, "prepare_chromium", check)
    return check


def test_batch_children_share_preparation_and_recheck_invalid_results():
    check = Mock(side_effect=["first", "repaired"])
    with RuntimeContext(env={}) as parent, parent.fetch_browser_preparation():
        children = [parent.new_request_context(), parent.new_request_context()]
        for child in children:
            with child, child.fetch_browser_preparation():
                scope = preparation.fetch_browser_preparation.get()
                assert scope.run("browser", check) == "first"
        check.assert_called_once()
        assert scope.run("browser", check, valid=lambda _: False) == "repaired"


@pytest.mark.parametrize("skip", ["core", "custom"])
def test_fetch_skips_managed_update_for_core_and_custom_executable(
    prepare, monkeypatch, skip
):
    monkeypatch.setattr(service, "fetch_article", lambda *_a, **_kw: sample_article())
    if skip == "core":
        monkeypatch.setattr(preparation, "package_versions", lambda: {})
    env = (
        {"PAPER_FETCH_BROWSER_BINARY_PATH": "/custom/chromium"}
        if skip == "custom"
        else {}
    )
    with RuntimeContext(env=env) as context:
        service.fetch_paper("10.1000/example", context=context)
    prepare.assert_not_called()


def test_static_status_resolve_and_help_do_not_prepare(prepare, monkeypatch):
    from paper_fetch.providers.browser_runtime.api import probe_runtime_status

    monkeypatch.setattr(resolution, "resolve_paper", lambda *_a, **_kw: None)
    with RuntimeContext(env={}) as context:
        service.resolve_paper("10.1000/example", context=context)
    probe_runtime_status({}, provider="science")
    with pytest.raises(SystemExit) as result:
        cli.main(["--help"])
    assert result.value.code == 0
    prepare.assert_not_called()


def test_concurrent_fetch_calls_check_separately_even_with_shared_context(
    prepare, monkeypatch
):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    barrier = threading.Barrier(2)

    def article(*_args, **_kwargs):
        barrier.wait(timeout=5)
        return sample_article()

    monkeypatch.setattr(service, "fetch_article", article)
    with RuntimeContext(env={}) as context:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(
                    lambda _: service.fetch_paper("10.1000/example", context=context),
                    range(2),
                )
            )
    assert len(results) == 2
    prepare.assert_not_called()

"""PNAS backend policy, isolated preparation and static probe boundary contracts."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from paper_fetch import browser_runtime_policy as policy
from paper_fetch.providers.browser_runtime.api import load_runtime_config
from paper_fetch.providers.browser_runtime.types import (
    BrowserRuntimeConfig,
    BrowserRuntimeFailure,
)


@pytest.mark.parametrize(
    "system,machine",
    [
        ("linux", "x86_64"),
        ("win32", "AMD64"),
        ("darwin", "arm64"),
        ("darwin", "x86_64"),
        ("linux", "aarch64"),
    ],
)
def test_platform_policy_selects_chromium(monkeypatch, system, machine):
    monkeypatch.setattr(policy, "sys", SimpleNamespace(platform=system))
    monkeypatch.setattr(policy, "platform", SimpleNamespace(machine=lambda: machine))
    assert policy.selected_backend(provider="pnas") == "solverr"
    assert policy.engine_name() == "chrome"
    assert policy.selected_backend(provider="wiley") == "solverr"


def test_configuration_uses_native_profile(tmp_path):
    config = load_runtime_config(
        {"PAPER_FETCH_BROWSER_PROFILE_DIR": str(tmp_path)}, provider="pnas", doi="test"
    )
    assert config.backend == "solverr"
    assert config.profile_dir == tmp_path / "solverr"


def test_solver_error_survives_candidate_deadline():
    from paper_fetch.providers.browser_runtime.html_page import (
        _candidate_deadline_failure,
    )

    failure = BrowserRuntimeFailure(
        "solverr_navigation_failed", "Cloudflare denied the request"
    )
    assert (
        _candidate_deadline_failure(failure, trace={"backend": "solverr"}).kind
        == "browser_connect_timeout"
    )
    assert failure.message == "Cloudflare denied the request"


def test_pnas_attachment_mode(tmp_path):
    from paper_fetch.providers.pnas import PnasClient

    client = PnasClient(object(), {})
    captured = []
    client.deps = replace(
        client.deps,
        file_fetcher_factory=lambda **kwargs: captured.append(kwargs),
    )
    config = BrowserRuntimeConfig(
        "pnas",
        "10.1073/test",
        tmp_path,
        True,
        None,
    )
    from paper_fetch.providers.browser_workflow.asset_download import (
        BrowserAssetDownloadPlan,
        BrowserAssetRecoveryContext,
        run_browser_asset_download_attempt,
    )

    run_browser_asset_download_attempt(
        BrowserAssetDownloadPlan(
            "10.1073/test", tmp_path, "all", [], [{"kind": "supplementary"}]
        ),
        BrowserAssetRecoveryContext(
            runtime=config,
            transport=client.transport,
            provider="pnas",
            user_agent="test",
            browser_context_seed={},
            active_seed_urls=[],
        ),
        deps=client.deps,
    )
    assert captured[0]["browser_options"].file_fetch_mode == "direct_then_click"
    assert captured[0]["browser_options"].runtime_config is config


def test_solverr_cache_requires_verified_source_and_matching_override(
    tmp_path, monkeypatch
):
    from paper_fetch.providers.base import ProviderFailure
    from paper_fetch.providers.browser_runtime import preparation as prep

    binary, driver = tmp_path / "browser", tmp_path / "driver"
    for path in (binary, driver):
        path.touch()
        path.chmod(0o700)
    cache = tmp_path / "cache"
    env = {
        "PLAYWRIGHT_BROWSERS_PATH": str(cache),
        "PAPER_FETCH_BROWSER_BINARY_PATH": str(binary),
        "PAPER_FETCH_BROWSER_DRIVER_PATH": str(driver),
    }
    config = load_runtime_config(env, provider="pnas", doi="test")
    monkeypatch.setattr(prep, "package_versions", lambda: {})
    with pytest.raises(ProviderFailure, match="pinned browser packages"):
        prep.prepare_solverr(config)
    assert not cache.exists()
    monkeypatch.setattr(prep, "package_versions", lambda: policy.CHROMIUM_PACKAGE_PINS)
    monkeypatch.setattr(prep, "chrome_platform", lambda *_: None)
    with pytest.raises(ProviderFailure, match="DRIVER_PATH"):
        prep.prepare_solverr(replace(config, driver_path=None))
    (source,) = prep.components(cache, config.binary_path, config.driver_path)
    monkeypatch.setattr(
        prep.urllib.request,
        "urlopen",
        lambda *a, **kw: (_ for _ in ()).throw(OSError("offline")),
    )
    with pytest.raises(BrowserRuntimeFailure, match="offline"):
        prep.prepare_solverr(config)
    assert not source.root.exists()
    source.entry.parent.mkdir(parents=True)
    source.entry.touch()
    (source.root / "INSTALLATION_COMPLETE").write_text(
        prep.MANIFEST["solverr"]["sha256"], encoding="ascii"
    )
    assert not source.ready()
    uc = source.entry.parent / "undetected_chromedriver"
    uc.mkdir()
    (uc / "__init__.py").touch()
    assert not source.ready()
    (source.entry.parent / "engines").mkdir()
    (source.entry.parent / "engines/chrome_engine.py").touch()
    (source.entry.parent / "utils.py").touch()
    assert source.ready()
    versions = {binary: "159.0.8154.100", driver: "158.0.7000.1"}
    monkeypatch.setattr(prep, "_version", lambda path, *a, **kw: versions[path])
    with pytest.raises(BrowserRuntimeFailure, match="Incompatible"):
        prep.prepare_solverr(config)
    from paper_fetch.providers.browser_runtime import service_dependencies

    monkeypatch.setattr(service_dependencies, "prepare_dependencies", lambda *a: cache)
    monkeypatch.setattr(service_dependencies, "prepare_stealth", lambda *a, **k: None)
    versions[driver] = "159.0.8154.112"
    runtime = prep.prepare_solverr(config)
    assert (runtime.chrome, runtime.driver) == (binary, driver)


def test_solverr_rejects_unverified_archive(tmp_path, monkeypatch):
    from io import BytesIO

    from paper_fetch.providers.browser_runtime import preparation as prep

    (source,) = prep.components(tmp_path, "chrome", "driver")
    monkeypatch.setattr(
        prep.urllib.request, "urlopen", lambda *a, **kw: BytesIO(b"bad")
    )
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        prep._install(source, prep.PreparationBudget(10))
    assert not list(tmp_path.iterdir())
